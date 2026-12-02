# app/workers/eval_worker.py
"""✅ R70 §1.3/§3.2 — عامل تقييم معزول: باك-تست عملة واحدة كاملة.

عقد التكافؤ C6: النواة المنفِّذة = نفس كود engine1 بنفس نسخته — استدعاءً
وتكيفاً لا إعادة كتابة. التكيف الوحيد: خدمة بيانات تقرأ شموع العملة من
متجر الشموع (النافذة جُلبت سلفاً بواسطة المنسق) بنفس عقد
get_historicallastvirsion ونفس دلالات نافذة المزود (floor للبداية و
إسقاط آخر شمعة من الطرف) — فتخرج نفس الأرقام بت-بت.

العملية مستقلة (spawn) بسقف ذاكرة (2GB افتراضياً — §7.4) — فشلها معزول
لا يُسقط الموجة (C9).
"""
from __future__ import annotations

import asyncio
import logging
import resource
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("r70.eval_worker")


# ---------------------------------------------------------------------------
# خدمة البيانات المدعومة بالمتجر — نفس عقد DataService الذي يستهلكه engine1
# ---------------------------------------------------------------------------
class StoreBackedDataService:
    """يقدّم شموع المتجر بنفس شكل DataFrame المتوقع — بلا أي جلب شبكة.

    دلالات النافذة مطابقة حرفياً لمسار المزود القائم:
      start_ms = floor(start_date إلى حدود الفريم)
      end_ms   = end_date - فريم واحد (إسقاط الشمعة الأخيرة غير المكتملة)
    """

    def __init__(self, frames: Dict[tuple, Any]):
        # frames: {(symbol, timeframe): DataFrame}
        self._frames = frames

    @staticmethod
    def _to_ms(dt) -> int:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    def _window_ms(self, timeframe: str, start_date, end_date):
        from app.services.candle_store import TIMEFRAME_MS

        tf = TIMEFRAME_MS.get(timeframe)
        if tf is None:
            raise ValueError(f"Unsupported timeframe for backtest: {timeframe}")
        start_ms = 0
        if start_date is not None:
            start_ms = (self._to_ms(start_date) // tf) * tf
        end_ms = None
        if end_date is not None:
            end_ms = self._to_ms(end_date) - tf
        return start_ms, end_ms

    def _serve(self, symbol: str, timeframe: str, start_date, end_date):
        import pandas as pd

        frame = self._frames.get((symbol, timeframe))
        if frame is None:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        start_ms, end_ms = self._window_ms(timeframe, start_date, end_date)
        out = frame
        if start_ms:
            out = out[out["open_time"] >= start_ms]
        if end_ms is not None:
            out = out[out["open_time"] <= end_ms]
        out = out.sort_values("open_time").reset_index(drop=True)
        idx = pd.DatetimeIndex(
            pd.to_datetime(out["open_time"], unit="ms", utc=True), name="time"
        )
        return pd.DataFrame(
            {
                "open": out["open"].astype(float).values,
                "high": out["high"].astype(float).values,
                "low": out["low"].astype(float).values,
                "close": out["close"].astype(float).values,
                "volume": out["volume"].astype(float).values,
            },
            index=idx,
        )

    # --- عقد DataService (الاسمان — الصحيح والمرادف التاريخي) -------------
    async def get_historical_last_version(self, symbol, timeframe, market,
                                          start_date, end_date,
                                          use_cache=True, tz_offset_minutes=0):
        return self._serve(symbol, timeframe, start_date, end_date)

    async def get_historicallastvirsion(self, symbol, timeframe, market,
                                        start_date, end_date,
                                        use_cache=True, tz_offset_minutes=0):
        return self._serve(symbol, timeframe, start_date, end_date)


# ---------------------------------------------------------------------------
# تنفيذ مهمة عملة واحدة
# ---------------------------------------------------------------------------
async def execute_coin_task(task: Dict[str, Any]) -> Dict[str, Any]:
    """باك-تست كامل لعملة واحدة بنواة engine1 — يعيد حزمة مقاييس §3.7."""
    from app.backtest.engine1 import BacktestEngine
    from app.backtest.schemas import BacktestConfig
    from app.services import candle_store

    t0 = time.monotonic()
    symbol = task["symbol"]
    timeframe = task["timeframe"]
    config_dict = dict(task["config"])
    from_ms = int(task["from_ms"])
    to_ms = int(task["to_ms"])
    needed_tfs = set(task.get("needed_timeframes") or []) | {timeframe}

    # 1) قراءة الشموع من المتجر (قُدِّمت سلفاً من المنسق — store-first)
    frames = {}
    for tf in needed_tfs:
        rows = await candle_store.read_range(symbol, tf, from_ms, to_ms)
        if not rows:
            continue
        import pandas as pd

        frames[(symbol, tf)] = pd.DataFrame(rows)

    main_rows = frames.get((symbol, timeframe))
    if main_rows is None or main_rows.empty:
        raise RuntimeError(f"no stored candles for {symbol} {timeframe}")
    candles_count = int(len(main_rows))

    # 2) تهيئة النافذة الفعلية على التكوين (C3 — نافذة العملة)
    start_dt = datetime.fromtimestamp(from_ms / 1000, tz=timezone.utc).replace(tzinfo=None)
    end_dt = datetime.fromtimestamp(to_ms / 1000, tz=timezone.utc).replace(tzinfo=None)
    config_dict["start_date"] = start_dt.isoformat()
    config_dict["end_date"] = end_dt.isoformat()
    config_dict["symbols"] = [symbol]
    config = BacktestConfig(**config_dict)

    # 3) التنفيذ بنفس النواة (C6) — عبر خدمة المتجر
    service = StoreBackedDataService(frames)
    engine = BacktestEngine(service)
    result = await engine.run_backtest(config)

    # 4) استخلاص المقاييس (نفس حقول §3.7 — null صريح لا صفر صامت)
    trades = getattr(result, "trades", None) or []
    gross_profit = None
    gross_loss = None
    best_trade = None
    worst_trade = None
    if trades:
        pnls = []
        for t in trades:
            try:
                pnls.append(float(getattr(t, "pnl", 0.0) or 0.0))
            except Exception:  # noqa: BLE001
                continue
        if pnls:
            gross_profit = sum(p for p in pnls if p > 0) or None
            gross_loss = sum(p for p in pnls if p < 0) or None
            best_trade = max(pnls)
            worst_trade = min(pnls)
    eq = getattr(result, "equity_curve", None)
    max_dd_abs = None
    if eq:
        try:
            values = [float(v) for v in eq]
            peak = values[0]
            max_dd_abs = 0.0
            for v in values:
                peak = max(peak, v)
                max_dd_abs = max(max_dd_abs, peak - v)
        except Exception:  # noqa: BLE001
            max_dd_abs = None

    total_trades = int(getattr(result, "total_trades", 0) or 0)
    total_pnl = float(getattr(result, "total_pnl", 0.0) or 0.0)
    win_rate = getattr(result, "win_rate", None)
    duration_ms = int((time.monotonic() - t0) * 1000)

    return {
        "symbol": symbol,
        "status": "done",
        "candles_count": candles_count,
        "initial_capital": float(getattr(result, "initial_capital", 0.0) or 0.0),
        "final_capital": _f(getattr(result, "final_capital", None)),
        "total_pnl": _f(total_pnl),
        "total_pnl_pct": _f(getattr(result, "total_pnl_percent", None)),
        "gross_profit": _f(gross_profit),
        "gross_loss": _f(gross_loss),
        "total_trades": total_trades,
        "winning_trades": _i(getattr(result, "winning_trades", None)),
        "losing_trades": _i(getattr(result, "losing_trades", None)),
        "win_rate_pct": _f(win_rate),
        "loss_rate_pct": _f(100.0 - win_rate if win_rate is not None else None),
        "profit_factor": _f(getattr(result, "profit_factor", None)),
        "expectancy": _f(getattr(result, "expectancy", None)),
        "avg_trade_pnl": _f(total_pnl / total_trades if total_trades else None),
        "best_trade": _f(best_trade),
        "worst_trade": _f(worst_trade),
        "max_drawdown_pct": _f(getattr(result, "max_drawdown_percent", None)),
        "max_drawdown_abs": _f(max_dd_abs),
        "sharpe": _f(getattr(result, "sharpe_ratio", None)),
        "sortino": _f(getattr(result, "sortino_ratio", None)),
        "calmar": _f(getattr(result, "calmar_ratio", None)),
        "duration_ms": duration_ms,
        "data_source": task.get("data_source"),
    }


def _f(v) -> Optional[float]:
    try:
        if v is None:
            return None
        v = float(v)
        if v != v or v in (float("inf"), float("-inf")):  # NaN/Inf → null صريح
            return None
        return v
    except Exception:  # noqa: BLE001
        return None


def _i(v) -> Optional[int]:
    try:
        return None if v is None else int(v)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# حلقة العامل (عملية مستقلة — spawn)
# ---------------------------------------------------------------------------
def _set_memory_cap(memory_cap_mb: int) -> None:
    try:
        cap = int(memory_cap_mb) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    except Exception:  # noqa: BLE001 — حاويات بلا rlimit
        logger.warning("memory cap rlimit لم يُطبَّق (غير مدعوم هنا)")


def _rss_mb() -> float:
    try:
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    except Exception:  # noqa: BLE001
        return 0.0


def worker_main(task_q, result_q, worker_id: int, memory_cap_mb: int) -> None:
    """حلقة العامل: يستلم مهام العملات وينفذها بنواة engine1 ويعيد النتائج."""
    _set_memory_cap(memory_cap_mb)
    tasks_done = 0
    logger.info("R70 عامل تقييم #%d أقلع (سقف الذاكرة %dMB)", worker_id, memory_cap_mb)
    result_q.put({
        "type": "status", "worker_id": worker_id, "state": "idle",
        "current_symbol": None, "memory_mb": _rss_mb(), "tasks_done": 0,
    })
    while True:
        try:
            task = task_q.get(timeout=2.0)
        except Exception:  # noqa: BLE001 — قائمة الانتظار فارغة مؤقتاً
            continue
        if task is None or task.get("__poison__"):
            break
        result_q.put({
            "type": "status", "worker_id": worker_id, "state": "busy",
            "current_symbol": task.get("symbol"), "memory_mb": _rss_mb(),
            "tasks_done": tasks_done,
        })
        try:
            metrics = asyncio.run(execute_coin_task(task))
            tasks_done += 1
            result_q.put({
                "type": "result", "ok": True, "task_id": task["task_id"],
                "run_id": task["run_id"], "symbol": task["symbol"],
                "metrics": metrics, "worker_id": worker_id,
            })
        except Exception as exc:  # noqa: BLE001 — فشل معزول لا يُسقط الموجة
            tasks_done += 1
            result_q.put({
                "type": "result", "ok": False, "task_id": task["task_id"],
                "run_id": task["run_id"], "symbol": task["symbol"],
                "error": f"{type(exc).__name__}: {exc}"[:900], "worker_id": worker_id,
            })
        result_q.put({
            "type": "status", "worker_id": worker_id, "state": "idle",
            "current_symbol": None, "memory_mb": _rss_mb(), "tasks_done": tasks_done,
        })
    logger.info("R70 عامل تقييم #%d انتهى", worker_id)
