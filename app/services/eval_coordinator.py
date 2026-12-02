# app/services/eval_coordinator.py
"""✅ R70 §3.2/§3.3 — المنسّق: دورة حياة تشغيلة التقييم كاملة.

الخط تسع وحدات (§3.2) — هذا الملف هو المنسق (1) الذي يربطها:
  2·ملقِّم السوق (market_catalog + blacklist C2)
  3·مخطِّط النوافذ (C3 — محاذاة المدرجة لاحقاً)
  4·جالب الشموع (fetch_engines.dispatcher — store-first + سدّ فجوات)
  5·بركة العمال (عمليات OS معزولة — workers/eval_worker)
  6·النواة (engine1 داخل العامل — عقد التكافؤ C6)
  7·المجمِّع التدفقي (صف eval_results فور اكتمال العملة)
  8·باني التصنيف (أعمدة عرض فقط — بلا أي قاعدة مفروضة §3.8)
  9·حاكم الميزانية والاستئناف (retry ≤3 شبكة/بيانات · استئناف من آخر موجة)

دورة الحياة (§3.3):
  created → preparing → acquiring → evaluating (موجات) → scoring → ready
      ↘ paused (استئناف من آخر موجة) · ↘ failed (خطأ منهجي فقط) · ↘ cancelled

العزل (C5/C9): المنسق والمحرك كلهما داخل عملية الخدمة لكن طابور العمال
وعماله معزولون تماماً عن مسار الباك-تست التفاعلي القائم (queue مستقلة
بعمليات spawn مستقلة) — عاصفة تقييم لا تجوّع باك-تست المستخدم.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import multiprocessing
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Set

from sqlalchemy import select

from app.envelope import AppError
from app.models.eval_models import EvalResult, EvalRun, EvalRunHeartbeat, EvalSettings
from app.services import blacklist_service, candle_store, market_catalog
from app.services.fetch_engines import dispatcher
from app.services.notifications_service import notify
from app.services.r70_db import r70_session_maker
from app.workers.eval_worker import worker_main

logger = logging.getLogger(__name__)

# ✅ EVAL-FIX1 — مقابض الحماية (بيئة قابلة للضبط بلا تغيير كود)
import os as _os

_TASK_TIMEOUT_S = max(300, int(_os.environ.get("R70_EVAL_TASK_TIMEOUT_S", "1800")))
"""سقف زمن المهلة الواحدة (ثانية) — العملة التي تتجاوزه تُسجل failed وتكمل الموجة."""
_MAX_RESPAWNS = max(0, int(_os.environ.get("R70_EVAL_MAX_RESPAWNS", "8")))
"""سقف إحياء عمال التقييم الموتى داخل التشغيلة الواحدة — بعده تُفشل المهام العالقة."""
_HEARTBEAT_STALE_S = max(30, int(_os.environ.get("R70_EVAL_HEARTBEAT_STALE_S", "120")))
"""عمر النبض الذي يعتبر بعده أن العملية المالكة للتشغيلة ماتت (استشفاء الإقلاع E3)."""
_TICK_EVERY_S = 5.0  # إيقاع النبض الدوري أثناء الانتظار (E2)

# ✅ EVAL-FIX2 — مقابض صيانة الجلب (بيئة قابلة للضبط بلا تغيير كود)
_FETCH_POOL = max(1, min(6, int(_os.environ.get("R70_EVAL_FETCH_POOL", "3"))))
"""F1 — عدد خيوط الجلب المتوازية. كانت 6 ثابتة فتستنزف تجمع اتصالات عامل
uvicorn (فحوصات التغطية/الكتابات المتزامنة) فيتجمد المنسق كلياً بعد أول
دفعة جلب شبكي — النبض والتوزيع والجلب معاً (مقتل التشغيلات 7/8/9).
3 توازن بين سرعة الجلب وصون الاتصالات."""
_SYMBOL_FETCH_TIMEOUT_S = max(120, int(_os.environ.get("R70_EVAL_SYMBOL_FETCH_TIMEOUT_S", "900")))
"""F2 — سقف زمن جلب الرمز الواحد (كل الفريمات). بعده TimeoutError →
إعادة محاولة (≤3) ثم failed معزول — لا تعليق أبدياً على الشبكة/القاعدة."""
_DB_PROBE_TIMEOUT_S = max(30, int(_os.environ.get("R70_EVAL_DB_PROBE_TIMEOUT_S", "120")))
"""F2 — سقف زمن فحص تغطية المتجر للرمز (استعلام LAG على جدول الشموع)."""
_TICK_TIMEOUT_S = max(5, int(_os.environ.get("R70_EVAL_TICK_TIMEOUT_S", "15")))
"""F4 — سقف زمن كتابة النبض نفسها: النبض best-effort لا يعلق حلقة المنسق
أبداً حتى لو كانت الاتصالات مزدحمة (كان علقة فتجمّد كل شيء بعدها)."""

# ✅ EVAL-FIX3 — مقابض الحاصدة المستمرة والجلب المحدود الذاكرة
_ORPHAN_AFTER_S = max(60, int(_os.environ.get("R70_EVAL_ORPHAN_AFTER_S", "180")))
"""G1 — عمر النبض الذي بعده تُعتبر التشغيلة القيد التشغيل يتيمة (مالكها مات)
وتُقلب إلى paused فتصبح قابلة للاستئناف. السيرفر يعيد تدوير أبناء uvicorn
دورياً (نمط موثق: Child process died) — استشفاء الإقلاع وحده (E3) كان يفوته
النافذة لأن البديل يقلع والنبض لا يزال «طازجاً» (<120ث) فتبقى التشغيلة
عالقة في evaluating للأبد (مقتل #9 و#10). الحاصدة تعالجها خلال دقائق."""
_REAPER_INTERVAL_S = max(10, int(_os.environ.get("R70_EVAL_REAPER_INTERVAL_S", "30")))
"""G1 — إيقاع دورة الحاصدة المستمرة (ثانية) في كل عامل uvicorn."""
_AUTO_RESUME = _os.environ.get("R70_EVAL_AUTO_RESUME", "1").strip().lower() not in (
    "0", "false", "no", "off"
)
"""G1 — استئناف تلقائي لليتيمة بعد قلبها paused (يتبنى أي عامل حي التشغيلة
ويكملها من المتجر — بلا تدخل يدوي). عطّله بـ R70_EVAL_AUTO_RESUME=0.
(مقبض الجلب التدريجي R70_EVAL_FETCH_FLUSH_CHUNKS في fetch_engines.py — G4)."""


# ---------------------------------------------------------------------------
# طابع نسخة كود النواة (§1.3 — إسناد فقط، لا تكوين داخل الكود أبداً)
# ---------------------------------------------------------------------------
def compute_engine_core_version() -> str:
    try:
        import app.backtest.engine1 as e1

        with open(e1.__file__, "rb") as f:
            return "engine1:" + hashlib.sha256(f.read()).hexdigest()[:12]
    except Exception:  # noqa: BLE001
        return "engine1:unknown"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _date_str_to_ms(d: str, end_of_day: bool = False) -> int:
    dt = datetime.strptime(str(d)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if end_of_day:
        dt = dt + timedelta(days=1) - timedelta(milliseconds=1)
    return int(dt.timestamp() * 1000)


# ---------------------------------------------------------------------------
# ✅ EVAL-FIX1 (E5) — تطبيق مقاييس النتيجة على صف (قائم أو جديد) بلا تكرار:
# نفس حقول INSERT الأصلي حرفياً، لكن على مسار UPDATE-أو-INSERT سيّد.
# ---------------------------------------------------------------------------
_RESULT_METRIC_FIELDS = (
    "initial_capital", "final_capital", "total_pnl", "total_pnl_pct",
    "gross_profit", "gross_loss", "total_trades", "winning_trades",
    "losing_trades", "win_rate_pct", "loss_rate_pct", "profit_factor",
    "expectancy", "avg_trade_pnl", "best_trade", "worst_trade",
    "max_drawdown_pct", "max_drawdown_abs", "sharpe", "sortino", "calmar",
    "duration_ms",
)


def _apply_result_metrics(row, status: str, flags: List[str],
                          effective_start: str, effective_end: str,
                          window_days: int, candles_count, data_source,
                          data_gaps, metrics: Dict) -> None:
    row.status = status
    row.listing_date = None
    row.effective_start = effective_start
    row.effective_end = effective_end
    row.window_days = window_days
    row.flags = flags
    row.candles_count = candles_count
    row.data_source = data_source
    row.data_gaps = data_gaps
    for f in _RESULT_METRIC_FIELDS:
        setattr(row, f, metrics.get(f))
    row.evaluated_at = _utcnow()
    row.selected = False
    row.error = None


# ---------------------------------------------------------------------------
# سياق التشغيلة الحية (ذاكرة المنسق فقط — الحقيقة الدائمة في الجداول)
# ---------------------------------------------------------------------------
class _CoinTask:
    __slots__ = (
        "task_id", "symbol", "base", "from_ms", "to_ms", "effective_start",
        "flags", "fetch_done", "fetch_error", "data_source", "data_gaps",
        "fetch_attempts", "exec_attempts", "state", "dispatched_mono",
    )

    def __init__(self, task_id: str, symbol: str, base: str,
                 from_ms: int, to_ms: int, effective_start: str, flags: List[str]):
        self.task_id = task_id
        self.symbol = symbol
        self.base = base
        self.from_ms = from_ms
        self.to_ms = to_ms
        self.effective_start = effective_start
        self.flags = flags
        self.fetch_done = False
        self.fetch_error: Optional[str] = None
        self.data_source: Optional[str] = None
        self.data_gaps: List[List[int]] = []
        self.fetch_attempts = 0
        self.exec_attempts = 0
        self.state = "pending"  # pending·fetching·ready·running·done·failed
        # ✅ EVAL-FIX1 (E1) — لحظة التسليم للموجة (مهلة المهمة الواحدة)
        self.dispatched_mono: Optional[float] = None


class _RunContext:
    def __init__(self, run_id: int, config_snapshot: Dict, workers: int,
                 quote_asset: str, memory_cap_mb: int):
        self.run_id = run_id
        self.config_snapshot = config_snapshot
        self.workers_target = workers
        self.quote_asset = quote_asset
        self.memory_cap_mb = memory_cap_mb
        # أعلام التحكم
        self.pause_requested = False
        self.cancel_requested = False
        self.paused = False
        # المهام
        self.tasks: Dict[str, _CoinTask] = {}
        self.fetch_queue: Deque[str] = deque()
        self.eval_pending: Deque[str] = deque()
        # العمال (عمليات OS)
        self.mp_ctx = multiprocessing.get_context("spawn")
        self.task_q: Optional[Any] = None
        self.result_q: Optional[Any] = None
        self.proc_workers: List[Any] = []
        self.worker_states: Dict[int, Dict] = {}
        self.reader_thread: Optional[threading.Thread] = None
        self.result_aq: Optional[asyncio.Queue] = None
        # التقدم
        self.total = 0
        self.done = 0
        self.failed = 0
        self.excluded = 0
        self.current_wave = 0
        self.current_symbol: Optional[str] = None
        self.phase = "created"
        self.started_mono = time.monotonic()
        self.fetch_stats = {"chunks": 0, "candles": 0, "store_hits": 0}
        self.needed_timeframes: List[str] = []
        self.timeframe = "15m"
        self.error: Optional[str] = None
        self.lifecycle_task: Optional[asyncio.Task] = None
        self.store_only = True  # هل جرى أي جلب شبكة؟ (P1 — إعادة من المتجر)
        # ✅ EVAL-FIX1 — حقول الحراسة (E1/E2/E4)
        self.worker_respawns = 0          # عدد مرات إحياء العمال الموتى
        self.last_tick_mono = 0.0         # آخر كتابة نبض (progress + heartbeat)
        self.process_pid = _os.getpid()   # هوية العملية المالكة (للجدول E4)
        self.process_started_at: Optional[datetime] = None
        # ✅ EVAL-FIX2 (F3) — رؤية الجلب الحية في اللوحة
        self.fetch_active = 0             # خيوط الجلب العاملة الآن


# ---------------------------------------------------------------------------
# المنسّق
# ---------------------------------------------------------------------------
class EvalCoordinator:
    """منسق تشغيلات التقييم — مثال وحيد داخل عملية الخدمة."""

    def __init__(self) -> None:
        self._runs: Dict[int, _RunContext] = {}
        self._lock = asyncio.Lock()
        self._seq = 0
        self.engine_core_version = compute_engine_core_version()
        # ✅ R70FIX6 — آخر عدد عمال معروف (خانات E24 عند الخمول)
        self._last_known_workers: int = 4
        # ✅ EVAL-FIX3 (G1) — مهمة الحاصدة المستمرة (خيط خلفي لكل عامل)
        self._reaper_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # إعدادات المحرك (E25/E26)
    # ------------------------------------------------------------------
    async def get_settings(self) -> EvalSettings:
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(EvalSettings, 1)
            if row is None:
                row = EvalSettings(id=1)
                session.add(row)
                await session.commit()
            return row

    async def update_settings(self, **changes) -> EvalSettings:
        allowed = {
            "default_workers", "default_compute", "default_quote_asset",
            "fetch_chunk_size", "prefetch_enabled", "budget_self_cap_pct",
            "store_first_enabled", "task_memory_cap_mb",
            "sources_order", "sources_enabled",
        }
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(EvalSettings, 1)
            if row is None:
                row = EvalSettings(id=1)
                session.add(row)
            for k, v in changes.items():
                if k in allowed and v is not None:
                    setattr(row, k, v)
            await session.commit()
            if "sources_order" in changes or "sources_enabled" in changes:
                dispatcher.configure(
                    order=row.sources_order, enabled=row.sources_enabled
                )
            # إعادة قراءة (الصدى)
            return await self.get_settings()

    # ------------------------------------------------------------------
    # E01 — إنشاء تشغيلة
    # ------------------------------------------------------------------
    async def create_run(
        self, source: Dict[str, Any], quote_asset: str,
        date_from: str, date_to: Optional[str],
        workers: int, compute: str,
    ) -> Dict[str, Any]:
        # 1) استيراد التكوين (C1 — حرفياً بكل مفاتيحه)
        config_snapshot, source_type, source_task_id, source_backtest_id, strategy_name = (
            await self._resolve_source(source)
        )
        # 2) الفريمات المطلوبة (الأساسي + فريمات الخروج الأدق — نفس منطق engine1)
        from app.backtest.engine1 import BacktestEngine
        from app.backtest.schemas import BacktestConfig

        probe = dict(config_snapshot)
        probe.setdefault("symbols", ["PROBE"])
        try:
            probe_cfg = BacktestConfig(**probe)
        except Exception as exc:  # noqa: BLE001
            raise AppError("EVAL_SOURCE_INVALID",
                           f"التكوين المستورد لا يصلح نواة الباك-تست: {exc}")
        timeframe = str(probe_cfg.timeframe)
        if timeframe not in candle_store.TIMEFRAME_MS:
            raise AppError(
                "EVAL_SOURCE_INVALID",
                f"فريم غير مدعوم في متجر الشموع: {timeframe!r} — "
                f"المدعوم: {sorted(candle_store.TIMEFRAME_MS)}",
            )
        needed = list({timeframe, *BacktestEngine._requested_ltf_exit_resolutions(probe_cfg)})

        # 3) الإعدادات + العمال
        settings = await self.get_settings()
        dispatcher.configure(order=settings.sources_order,
                             enabled=settings.sources_enabled)
        w = max(1, int(workers or settings.default_workers))
        self._last_known_workers = w
        quote = (quote_asset or settings.default_quote_asset or "USDT").upper()
        if quote not in ("USDT", "USDC"):
            raise AppError("MALFORMED_REQUEST", f"quote_asset يجب USDT أو USDC — ورد {quote!r}")
        if compute not in ("auto", "cpu", "gpu"):
            raise AppError("MALFORMED_REQUEST", f"compute يجب auto/cpu/gpu — ورد {compute!r}")
        date_to_str = (date_to or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]

        # 4) إنشاء الصف
        maker = r70_session_maker()
        async with maker() as session:
            run = EvalRun(
                source_type=source_type,
                source_task_id=source_task_id,
                source_backtest_id=source_backtest_id,
                strategy_name=strategy_name,
                config_snapshot=config_snapshot,
                quote_asset=quote,
                date_from=str(date_from)[:10],
                date_to=date_to_str,
                workers=w,
                compute_mode=compute,
                engine_core_version=self.engine_core_version,
                state="created",
                progress={"phase": "created", "total": 0, "done": 0,
                          "failed": 0, "excluded": 0},
            )
            session.add(run)
            await session.commit()
            run_id = int(run.id)

        ctx = _RunContext(run_id, config_snapshot, w, quote,
                          int(settings.task_memory_cap_mb))
        ctx.timeframe = timeframe
        ctx.needed_timeframes = needed
        async with self._lock:
            self._runs[run_id] = ctx

        # 5) معاينة الخطة (بلا تشغيلة كاملة — قراءة سريعة من السجل)
        plan = await self._build_plan_preview(quote, str(date_from)[:10], date_to_str)

        # 6) إطلاق دورة الحياة في الخلفية
        ctx.lifecycle_task = asyncio.create_task(
            self._lifecycle(ctx), name=f"r70-eval-run-{run_id}"
        )

        return {
            "run_id": run_id,
            "state": "created",
            "plan": plan,
        }

    # ------------------------------------------------------------------
    # استيراد المصدر (C1)
    # ------------------------------------------------------------------
    async def _resolve_source(self, source: Dict[str, Any]):
        stype = str((source or {}).get("type") or "").strip()
        maker = r70_session_maker()
        if stype == "task_id":
            task_id = source.get("task_id")
            if task_id is None:
                raise AppError("MALFORMED_REQUEST", "source.task_id مطلوب مع type=task_id")
            from app.models.backtest_run import BacktestRun
            from app.models.backtest_task import BacktestTask

            async with maker() as session:
                task = await session.get(BacktestTask, int(task_id))
                if task is None:
                    raise AppError("EVAL_SOURCE_INVALID", f"مهمة باك-تست غير موجودة: {task_id}")
                if task.state != "SUCCESS":
                    raise AppError(
                        "EVAL_SOURCE_INVALID",
                        f"المهمة {task_id} غير منتهية (حالتها {task.state}) — الاستيراد للمكتملة فقط",
                    )
                backtest_id = task.backtest_id
                full_config: Optional[Dict] = None
                if backtest_id:
                    run_row = await session.get(BacktestRun, backtest_id)
                    if run_row is not None and run_row.full_config:
                        full_config = dict(run_row.full_config)
                if full_config is None:
                    raise AppError(
                        "EVAL_SOURCE_INVALID",
                        f"تكوين المهمة {task_id} غير متاح (full_config مفقود)",
                    )
            return (full_config, "backtest_task", int(task_id), backtest_id,
                    full_config.get("name") or task.name)
        if stype == "saved_strategy":
            sid = source.get("saved_strategy_id")
            if sid is None:
                raise AppError("MALFORMED_REQUEST", "source.saved_strategy_id مطلوب مع type=saved_strategy")
            from app.models.strategy import Strategy

            async with maker() as session:
                result = await session.execute(
                    select(Strategy).where(
                        (Strategy.id == int(sid)) if str(sid).isdigit()
                        else (Strategy.name == str(sid))
                    )
                )
                strat = result.scalars().first()
            if strat is None:
                raise AppError("EVAL_SOURCE_INVALID", f"تكوين محفوظ غير موجود: {sid}")
            import json as _json

            try:
                strat_cfg = _json.loads(strat.config)
            except Exception as exc:  # noqa: BLE001
                raise AppError("EVAL_SOURCE_INVALID", f"تكوين الاستراتيجية المحفوظة غير صالح JSON: {exc}")
            full = {
                "name": strat.name,
                "market": "crypto",
                "timeframe": strat.base_timeframe or "1h",
                "symbols": ["IMPORT"],
                "strategy_config": strat_cfg,
            }
            return (full, "strategy_saved", None, None, strat.name)
        if stype == "json":
            raw = source.get("json")
            if not isinstance(raw, dict) or not raw:
                raise AppError("MALFORMED_REQUEST", "source.json يجب كائن تكوين غير فارغ")
            return (dict(raw), "json", None, None, raw.get("name"))
        raise AppError("MALFORMED_REQUEST",
                       f"source.type غير مدعوم: {stype!r} — المتوقع task_id·saved_strategy·json")

    # ------------------------------------------------------------------
    # معاينة الخطة السريعة (E01 response · E31)
    # ------------------------------------------------------------------
    async def _build_plan_preview(self, quote: str, date_from: str, date_to: str) -> Dict:
        await market_catalog.startup_refresh()
        bl = await blacklist_service.active_bases()
        eligible, excluded = await market_catalog.list_eligible_symbols(quote, bl)
        from_ms = _date_str_to_ms(date_from)
        to_ms = _date_str_to_ms(date_to, end_of_day=True)
        clamped = 0
        for e in eligible:
            od = e.get("onboard_date")
            if od and str(od) > date_from:
                clamped += 1
        store_hit = await self._estimate_store_hit(eligible, from_ms, to_ms)
        return {
            "market_total": len(eligible) + len(excluded),
            "eligible_total": len(eligible),
            "excluded": [
                {"symbol": x["symbol"], "reason": x["reason"], "detail": x.get("detail")}
                for x in excluded
            ],
            "clamped_count": clamped,
            "store_hit_pct": store_hit,
        }

    async def _estimate_store_hit(self, eligible: List[dict], from_ms: int, to_ms: int) -> Optional[float]:
        try:
            if not eligible:
                return None
            sample = eligible[: min(12, len(eligible))]
            hits = 0
            for e in sample:
                cov = await candle_store.inspect_coverage(e["symbol"], "15m", from_ms, to_ms)
                if cov["count"]:
                    hits += 1
            return round(100.0 * hits / len(sample), 2)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------
    # دورة الحياة
    # ------------------------------------------------------------------
    async def _lifecycle(self, ctx: _RunContext) -> None:
        run_id = ctx.run_id
        try:
            await self._set_state(ctx, "preparing", started=True)
            await self._phase_preparing(ctx)
            await self._set_state(ctx, "acquiring")
            await self._phase_acquiring_and_evaluating(ctx)
            if ctx.cancel_requested:
                await self._finish(ctx, "cancelled")
                return
            if ctx.paused:
                await self._finish(ctx, "paused")
                return
            await self._set_state(ctx, "scoring")
            await self._phase_scoring(ctx)
            await self._finish(ctx, "ready")
            await notify("eval", "run_ready", "success",
                         f"التشغيلة #{run_id} جاهزة",
                         payload={"target": {"lab": "eval", "tab": "results",
                                             "params": {"run_id": run_id}}})
        except asyncio.CancelledError:
            logger.info("lifecycle %s أُلغيت", run_id)
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("lifecycle %s فشلت", run_id)
            ctx.error = f"{type(exc).__name__}: {exc}"[:900]
            await self._finish(ctx, "failed")
            await notify("eval", "engine_state", "critical",
                         f"التشغيلة #{run_id} فشلت: {ctx.error[:120]}")

    async def _set_state(self, ctx: _RunContext, state: str, started: bool = False) -> None:
        ctx.phase = state
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, ctx.run_id)
            if run is None:
                return
            run.state = state
            if started:
                run.started_at = _utcnow()
            await self._write_progress(session, ctx)
            await session.commit()

    async def _write_progress(self, session, ctx: _RunContext) -> None:
        run = await session.get(EvalRun, ctx.run_id)
        if run is None:
            return
        elapsed = time.monotonic() - ctx.started_mono
        eta = None
        if ctx.done + ctx.failed > 0 and ctx.total:
            per = elapsed / max(ctx.done + ctx.failed, 1)
            eta = int(per * max(ctx.total - ctx.done - ctx.failed - ctx.excluded, 0))
        fetch_info = None
        if ctx.phase == "acquiring":
            fetch_info = {
                "active_engine": dispatcher.active_engines()[0].name if dispatcher.active_engines() else None,
                "chunks_in_flight": 0,
                "store_hit_pct": None,
            }
        busy = sum(1 for w in ctx.worker_states.values() if w.get("state") == "busy")
        # ✅ EVAL-FIX1 (E2) — النبض: طابع زمني حي + عدد العمال الأحياء فعلاً.
        # الواجهة ترى عمر آخر نبضة فتفرق بين «بطيء» و«ميت»، واستشفاء الإقلاع
        # (E3) يعتمد على هذا الحقل للتمييز بين يتيمة ومالك حي.
        alive_procs = sum(1 for p in ctx.proc_workers if p.is_alive())
        run.progress = {
            "phase": ctx.phase,
            "total": ctx.total,
            "done": ctx.done,
            "failed": ctx.failed,
            "excluded": ctx.excluded,
            "current_wave": ctx.current_wave or None,
            "current_symbol": ctx.current_symbol,
            "eta_seconds": eta,
            "workers_busy": busy,
            "fetch": fetch_info,
            "last_heartbeat_at": _utcnow().isoformat(timespec="seconds"),
            "workers_alive": alive_procs,
            "owner_pid": ctx.process_pid,
            # ✅ EVAL-FIX2 (F3) — رؤية الجلب: كم رمزاً ينتظر وكم خيطاً يعمل
            # وكم مقطعاً جُلب حتى الآن — نهاية «الصمت أثناء الجلب الشبكي»:
            # اللوحة ترى أن الجلب حيّ حتى لو لم تكتمل أي موجة بعد.
            "fetch_pending": len(ctx.fetch_queue),
            "fetch_active": getattr(ctx, "fetch_active", 0),
            "fetch_chunks": ctx.fetch_stats.get("chunks", 0),
            "fetch_candles": ctx.fetch_stats.get("candles", 0),
        }

    async def _progress_tick(self, ctx: _RunContext) -> None:
        # ✅ EVAL-FIX2 (F4) — النبض محصون بمهلة قصيرة: كتابة النبض نفسها كانت
        # تعلق على اتصال مزدحم فتسحب معها حلقة المنسق كلها (نبض/توزيع/جلب)
        # إلى التجميد الأبدي. الآن: تجاوزت المهلة؟ تُسجَّل تحذيراً وتُعاد
        # المحاولة في الدورة التالية — الحلقة لا تتوقف أبداً بسبب النبض.
        try:
            await asyncio.wait_for(
                self._progress_tick_inner(ctx), timeout=_TICK_TIMEOUT_S
            )
        except asyncio.TimeoutError:
            logger.warning(
                "progress tick %s تجاوز %ds (اتصال مزدحم) — تخطٍ للمحاولة القادمة",
                ctx.run_id, _TICK_TIMEOUT_S,
            )
        except Exception:  # noqa: BLE001
            logger.exception("progress tick %s فشل (non-fatal)", ctx.run_id)

    async def _progress_tick_inner(self, ctx: _RunContext) -> None:
        try:
            maker = r70_session_maker()
            async with maker() as session:
                await self._write_progress(session, ctx)
                # ✅ EVAL-FIX1 (E4) — صف نبض مستقل في القاعدة: أي عامل uvicorn
                # يقرأه فيرى عمال التشغيلة الحية مهما كان مالك الذاكرة — نهاية
                # «حالة العمال (0)» عند انقسام الطلب بين عمال الخدمة.
                hb = await session.get(EvalRunHeartbeat, ctx.run_id)
                if hb is None:
                    hb = EvalRunHeartbeat(run_id=ctx.run_id)
                    session.add(hb)
                hb.pid = ctx.process_pid
                hb.process_started_at = ctx.process_started_at or _utcnow()
                hb.last_beat_at = _utcnow()
                hb.workers_json = [
                    {
                        "worker_id": wid,
                        "state": st.get("state", "idle"),
                        "current_symbol": st.get("current_symbol"),
                        "memory_mb": st.get("memory_mb"),
                        "tasks_done": st.get("tasks_done", 0),
                    }
                    for wid, st in sorted(ctx.worker_states.items())
                ] or [
                    {"worker_id": i + 1, "state": "idle", "current_symbol": None,
                     "memory_mb": None, "tasks_done": 0}
                    for i in range(max(1, min(ctx.workers_target, 32)))
                ]
                hb.state_summary = {
                    "phase": ctx.phase, "total": ctx.total, "done": ctx.done,
                    "failed": ctx.failed, "excluded": ctx.excluded,
                    "current_wave": ctx.current_wave or None,
                    "current_symbol": ctx.current_symbol,
                }
                await session.commit()
            ctx.last_tick_mono = time.monotonic()
        except Exception:  # noqa: BLE001
            logger.exception("progress tick %s فشل (non-fatal)", ctx.run_id)

    # ------------------------------------------------------------------
    # preparing — الملقِّم + مخطِّط النوافذ (§3.2 وحدتا 2 و3)
    # ------------------------------------------------------------------
    async def _phase_preparing(self, ctx: _RunContext) -> None:
        await market_catalog.startup_refresh()
        bl = await blacklist_service.active_bases()
        eligible, excluded = await market_catalog.list_eligible_symbols(ctx.quote_asset, bl)
        from_ms = _date_str_to_ms((await self._run_field(ctx, "date_from")))
        date_from_str = str(await self._run_field(ctx, "date_from"))[:10]
        date_to = await self._run_field(ctx, "date_to")
        date_to_str = str(date_to)[:10]
        to_ms = _date_str_to_ms(date_to, end_of_day=True)

        maker = r70_session_maker()
        async with maker() as session:
            # ✅ EVAL-FIX1 (E5) — إدراج سيّد للمستبعدات: صف قائم يُتخطى ولا
            # يُدرج نسخة تصطدم بقيد (run_id, symbol) — حاسم عند إعادة التخطيط
            # (استئناف بارد) ودفاع دائم أمام أي إعادة إدراج.
            existing = {r[0] for r in (await session.execute(
                select(EvalResult.symbol).where(EvalResult.run_id == ctx.run_id)
            )).fetchall()}
            added_excluded = 0
            # المستبعدات — صفوف شفافة (لا تختفي عملة بصمت §3.1)
            for x in excluded:
                if x["symbol"] in existing:
                    continue
                session.add(EvalResult(
                    run_id=ctx.run_id, symbol=x["symbol"], status="excluded",
                    excluded_reason=x["reason"],
                ))
                added_excluded += 1
            await session.commit()
        ctx.excluded += added_excluded

        # مخطِّط النوافذ (C3)
        self._seq = 0
        for e in eligible:
            od = str(e.get("onboard_date") or "")[:10]
            onboard_ms = e.get("onboard_ms")
            eff_from_ms = from_ms
            flags: List[str] = []
            eff_start_str = date_from_str
            if od and od > date_to_str:
                # أُدرجت بعد نهاية النافذة → استبعاد no_data_in_window (C3)
                async with maker() as session:
                    # ✅ EVAL-FIX1 (E5) — إدراج سيّد (تخطي الصف القائم)
                    row = (await session.execute(
                        select(EvalResult.id).where(
                            EvalResult.run_id == ctx.run_id,
                            EvalResult.symbol == e["symbol"],
                        )
                    )).scalar_one_or_none()
                    if row is None:
                        session.add(EvalResult(
                            run_id=ctx.run_id, symbol=e["symbol"], status="excluded",
                            excluded_reason="no_data_in_window",
                            listing_date=od or None,
                        ))
                        await session.commit()
                        ctx.excluded += 1
                continue
            if od and (onboard_ms or _date_str_to_ms(od)) > from_ms:
                eff_from_ms = int(onboard_ms or _date_str_to_ms(od))
                flags.append("clamped_to_listing")
                eff_start_str = od
            else:
                flags.append("full_window")
            self._seq += 1
            task = _CoinTask(
                task_id=f"{ctx.run_id}-{self._seq}", symbol=e["symbol"],
                base=e["base"], from_ms=eff_from_ms, to_ms=to_ms,
                effective_start=eff_start_str[:10], flags=flags,
            )
            ctx.tasks[task.task_id] = task
            ctx.fetch_queue.append(task.task_id)
        ctx.total = len(ctx.tasks) + ctx.excluded
        # العملة المصدر أولاً — المرجع الذهبي يُحسم مبكراً (P1: عينة تشمل العملة المصدر)
        source_symbols = set((ctx.config_snapshot.get("symbols") or []))
        if source_symbols:
            first = [tid for tid in ctx.fetch_queue
                     if ctx.tasks[tid].symbol in source_symbols]
            rest = [tid for tid in ctx.fetch_queue
                    if ctx.tasks[tid].symbol not in source_symbols]
            ctx.fetch_queue = deque(first + rest)
        await self._progress_tick(ctx)
        logger.info("R70 تشغيلة #%d: الخطة جاهزة — %d مؤهلة · %d مستبعدة",
                    ctx.run_id, len(ctx.tasks), ctx.excluded)

    async def _run_field(self, ctx: _RunContext, field: str) -> Any:
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, ctx.run_id)
            return getattr(run, field) if run else None

    # ------------------------------------------------------------------
    # acquiring + evaluating — الجلب بالتوازي مع التنفيذ (pipelined)
    # ------------------------------------------------------------------
    async def _phase_acquiring_and_evaluating(self, ctx: _RunContext) -> None:
        # 1) إقلاع بركة العمال
        await self._ensure_workers(ctx)

        # 2) خيط قراءة نتائج العمال → طابور asyncio
        ctx.result_aq = asyncio.Queue()
        ctx.reader_thread = threading.Thread(
            target=self._result_reader, args=(ctx,), daemon=True,
            name=f"r70-eval-reader-{ctx.run_id}",
        )
        ctx.reader_thread.start()

        # 3) مجمّعة الجلب (Fetch pool — prefetch للموجات القادمة §3.2 وحدة 4)
        # ✅ EVAL-FIX2 (F1) — توازي الجلب مضبوط: 6 خيوط ثابتة كانت تستنزف
        # تجمع اتصالات عامل uvicorn (فحوصات تغطية + كتابات شموع متزامنة
        # لرموز متعددة بنوافذ 66k+ صف) فيتجمد المنسق كلياً بعد أول دفعة جلب
        # شبكي — علامته: نبض مجمّد + وزن المصدر صفر + done لا يتحرك، بلا أي
        # خطأ مسجل (مقتل التشغيلات 7/8/9). 3 خيوط (قابلة للضبط) تصون
        # الاتصالات وتبقي الإنتاجية كافية (الجلب تسلسلي أصلاً لكل رمز).
        fetch_pool = [asyncio.create_task(self._fetch_worker(ctx))
                      for _ in range(_FETCH_POOL)]

        # 4) حلقة الموجات
        batch_size = max(1, ctx.workers_target * 2)  # B = W × 2 (§3.5)
        systematic_fail_streak = 0
        systematic_sig: Optional[str] = None
        try:
            while True:
                if ctx.cancel_requested:
                    break
                # تجميع دفعة من المهام الجاهزة (fetch مكتمل)
                wave: List[_CoinTask] = []
                deadline = time.monotonic() + 30.0
                while len(wave) < batch_size:
                    if ctx.cancel_requested:
                        break
                    got = self._pop_ready(ctx)
                    if got is not None:
                        wave.append(got)
                        continue
                    if not ctx.eval_pending and not ctx.fetch_queue and self._all_resolved(ctx):
                        break
                    if self._all_dispatched(ctx) and not wave:
                        # كل شيء سُلِّم — انتظر النتائج فقط
                        if self._all_resolved(ctx):
                            break
                    await asyncio.sleep(0.25)
                    # ✅ EVAL-FIX1 (E2) — نبض دوري أثناء التجميع أيضاً: لا صمت
                    # بصمت أبداً حتى لو كانت الموجة تنتظر الجلب دقائق.
                    if time.monotonic() - ctx.last_tick_mono >= _TICK_EVERY_S:
                        await self._progress_tick(ctx)
                    if time.monotonic() > deadline and wave:
                        break
                if ctx.cancel_requested:
                    break
                if not wave:
                    if self._all_resolved(ctx):
                        break
                    if ctx.paused:
                        break
                    # ✅ EVAL-FIX1 (E1) — لا دوران أبدياً بلا عمال: إن مات كل
                    # العمال وبقيت مهام غير محلولة نحيا العمال (أو نفشلها بعد
                    # السقف) بدل الانتظار الأبدي الذي قتل التشغيلات سابقاً.
                    if (ctx.proc_workers
                            and not any(p.is_alive() for p in ctx.proc_workers)
                            and not self._all_dispatched(ctx)):
                        if ctx.worker_respawns < _MAX_RESPAWNS:
                            await self._revive_or_fail_dead_workers(ctx, set())
                        else:
                            # السقف بلغ — المهام الجاهزة لا يمكن أن تجري قط:
                            # فشلها معزولة حتى تُكمل التشغيلة وتصل نهايتها.
                            ready_tids = {
                                tid for tid, t in ctx.tasks.items()
                                if t.state == "ready"
                            }
                            if ready_tids:
                                await self._revive_or_fail_dead_workers(
                                    ctx, ready_tids)
                    continue
                # إيقاف مؤقت؟ لا نسلّم موجة جديدة
                if ctx.paused:
                    for t in wave:
                        ctx.eval_pending.appendleft(t.task_id)
                    break
                ctx.current_wave += 1
                if ctx.current_wave == 1:
                    await self._set_state(ctx, "evaluating")
                await self._dispatch_wave(ctx, wave)

                # 5) استهلاك نتائج الموجة (والتي قبلها المتأخرة)
                inflight = {t.task_id for t in wave}
                last_watchdog = time.monotonic()
                while inflight:
                    if ctx.cancel_requested:
                        break
                    try:
                        msg = await asyncio.wait_for(ctx.result_aq.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        # العمال لا يزالون يعملون — انتظار دوري بلا انهيار
                        # ✅ EVAL-FIX1 (E1/E2) — كل 5 ثوان: نبض + حارس حياة +
                        # مهلة المهمة. عامل ميت لم يعد تعليقاً أبدياً: نحيا
                        # العمال ونعيد جدولة مهام الموجة العالقة، وبعد سقف
                        # الإحياءات نُسجلها failed ونكمل (فشل معزول §3.5).
                        now = time.monotonic()
                        if now - last_watchdog >= _TICK_EVERY_S:
                            last_watchdog = now
                            await self._progress_tick(ctx)
                            for tid in list(inflight):
                                t = ctx.tasks.get(tid)
                                if (t is not None and t.dispatched_mono is not None
                                        and now - t.dispatched_mono > _TASK_TIMEOUT_S):
                                    inflight.discard(tid)
                                    await self._record_task_timeout(ctx, t)
                            if inflight and not any(p.is_alive() for p in ctx.proc_workers):
                                inflight = await self._revive_or_fail_dead_workers(ctx, inflight)
                        continue
                    if msg.get("type") == "status":
                        ctx.worker_states[msg["worker_id"]] = msg
                        continue
                    tid = msg.get("task_id")
                    if tid not in inflight:
                        continue  # نتيجة متأخرة من موجة سابقة — سُجلت في _handle
                    inflight.discard(tid)
                    systematic = await self._handle_result(ctx, msg)
                    if systematic:
                        sig = systematic[:60]
                        if sig == systematic_sig:
                            systematic_fail_streak += 1
                        else:
                            systematic_sig = sig
                            systematic_fail_streak = 1
                        if systematic_fail_streak >= 3:
                            raise AppError(
                                "EVAL_SOURCE_INVALID",
                                f"خطأ تكوين منهجي يوقف التشغيلة: {systematic[:300]}",
                            )
                    else:
                        systematic_fail_streak = 0
                        systematic_sig = None
                    await self._progress_tick(ctx)
                await self._progress_tick(ctx)
        finally:
            for f in fetch_pool:
                f.cancel()
            await asyncio.gather(*fetch_pool, return_exceptions=True)

        # 6) إيقاف العمال (poison pills)
        if ctx.cancel_requested:
            await self._stop_workers(ctx)

    def _pop_ready(self, ctx: _RunContext) -> Optional[_CoinTask]:
        for _ in range(len(ctx.eval_pending)):
            tid = ctx.eval_pending.popleft()
            t = ctx.tasks.get(tid)
            if t is None:
                continue
            if t is None or t.state in ("done", "failed"):
                continue
            if t.state == "ready":
                return t
            ctx.eval_pending.append(tid)
        return None

    def _all_dispatched(self, ctx: _RunContext) -> bool:
        return not ctx.fetch_queue and not ctx.eval_pending and not any(
            t.state in ("pending", "fetching", "ready", "running")
            for t in ctx.tasks.values()
        )

    def _all_resolved(self, ctx: _RunContext) -> bool:
        return all(t.state in ("done", "failed") for t in ctx.tasks.values())

    async def _dispatch_wave(self, ctx: _RunContext, wave: List[_CoinTask]) -> None:
        ctx.current_symbol = wave[0].symbol
        now_mono = time.monotonic()
        for t in wave:
            t.state = "running"
            # ✅ EVAL-FIX1 (E1) — ختم لحظة التسليم (مهلة المهمة الواحدة)
            t.dispatched_mono = now_mono
            ctx.task_q.put({
                "__task__": True,
                "task_id": t.task_id,
                "run_id": ctx.run_id,
                "symbol": t.symbol,
                "timeframe": ctx.timeframe,
                "config": ctx.config_snapshot,
                "from_ms": t.from_ms,
                "to_ms": t.to_ms,
                "needed_timeframes": ctx.needed_timeframes,
                "data_source": t.data_source,
            })

    async def _handle_result(self, ctx: _RunContext, msg: Dict) -> Optional[str]:
        """تسجيل نتيجة عملة (المجمِّع التدفقي — وحدة 7).

        Returns: نص الخطأ إن كان منهجياً (لكشف إيقاف التشغيلة) وإلا None.

        ✅ EVAL-FIX1 (E5) — الكتابة سيّدة (idempotent): الصف القائم (من
        استبعاد قديم أو محاولة سابقة) يُحدَّث في مكانه بدل إدراج نسخة
        تصطدم بقيد (run_id, symbol) الفريد — هذا تحديداً ما قتل التشغيلة
        #4 على AGIXUSDT (UniqueViolation أثناء استئناف بارد).
        """
        tid = msg.get("task_id")
        t = ctx.tasks.get(tid)
        if t is None:
            return None
        maker = r70_session_maker()
        date_to_str = str(await self._run_field(ctx, "date_to"))[:10]
        if msg.get("ok"):
            metrics: Dict = msg["metrics"]
            # فحص قصر التاريخ (§3.4 — short_history)
            flags = list(t.flags)
            try:
                tf = candle_store.tf_ms(ctx.timeframe)
                expected = (t.to_ms - _date_str_to_ms(t.effective_start)) // tf + 1
            except Exception:  # noqa: BLE001
                expected = None
            if expected is not None and (metrics.get("candles_count") or 0) < expected:
                if "short_history" not in flags:
                    flags.append("short_history")
            async with maker() as session:
                row = (await session.execute(
                    select(EvalResult).where(
                        EvalResult.run_id == ctx.run_id,
                        EvalResult.symbol == t.symbol,
                    )
                )).scalar_one_or_none()
                if row is None:
                    row = EvalResult(run_id=ctx.run_id, symbol=t.symbol)
                    session.add(row)
                _apply_result_metrics(row, status="done", flags=flags,
                                      effective_start=t.effective_start,
                                      effective_end=date_to_str,
                                      window_days=max(0, (t.to_ms - t.from_ms) // 86_400_000),
                                      candles_count=metrics.get("candles_count"),
                                      data_source=metrics.get("data_source") or t.data_source,
                                      data_gaps=t.data_gaps or None,
                                      metrics=metrics)
                await session.commit()
            t.state = "done"
            ctx.done += 1
            return None
        # فشل العملة — صف failed بنص الخطأ (فشل معزول لا يُسقط الموجة §3.5)
        err = str(msg.get("error") or "unknown")
        async with maker() as session:
            row = (await session.execute(
                select(EvalResult).where(
                    EvalResult.run_id == ctx.run_id,
                    EvalResult.symbol == t.symbol,
                )
            )).scalar_one_or_none()
            if row is None:
                row = EvalResult(run_id=ctx.run_id, symbol=t.symbol)
                session.add(row)
            row.status = "failed"
            row.error = err
            row.effective_start = t.effective_start
            row.data_source = t.data_source
            await session.commit()
        t.state = "failed"
        ctx.failed += 1
        ctx.store_only = False
        if "ValidationError" in err or "Unsupported timeframe" in err:
            return err
        return None

    # ------------------------------------------------------------------
    # عمال الجلب — store-first عبر الموزّع (بالتوازي مع التنفيذ)
    # ------------------------------------------------------------------
    async def _fetch_worker(self, ctx: _RunContext) -> None:
        while True:
            await asyncio.sleep(0)
            if ctx.cancel_requested:
                return
            tid: Optional[str] = None
            try:
                tid = ctx.fetch_queue.popleft()
            except IndexError:
                await asyncio.sleep(0.5)
                continue
            t = ctx.tasks.get(tid)
            if t is None:
                continue
            t.state = "fetching"
            # توزيع المصدر: عملة المصدر المرجعية → بايننس حصراً (القفل الذهبي S5)
            source_symbols = set((ctx.config_snapshot.get("symbols") or []))
            # ✅ EVAL-FIX2 (F3) — عداد الخيوط العاملة (رؤية الجلب في اللوحة)
            ctx.fetch_active = getattr(ctx, "fetch_active", 0) + 1
            try:
                results = []
                for tf in ctx.needed_timeframes:
                    # ✅ EVAL-FIX2 (F2) — مهلة جلب الرمز/الفريم: أي علق شبكي
                    # أو قاعدي يتحول TimeoutError → إعادة محاولة ثم failed
                    # معزول. لا تعليق أبدياً لخيط جلب بعد الآن.
                    r = await asyncio.wait_for(
                        dispatcher.fetch_series(
                            t.symbol, tf, t.from_ms, t.to_ms, ctx.quote_asset
                        ),
                        timeout=_SYMBOL_FETCH_TIMEOUT_S,
                    )
                    results.append(r)
                    if r.get("fetched"):
                        ctx.store_only = False
                        ctx.fetch_stats["chunks"] += 1
                        ctx.fetch_stats["candles"] += int(r.get("fetched") or 0)
                t.data_source = results[0].get("source") if results else None
                gaps: List[List[int]] = []
                for r in results:
                    gaps.extend(r.get("unhealable") or [])
                t.data_gaps = gaps
                # هل توجد شموع أساسية فعلاً؟
                # ✅ EVAL-FIX2 (F2) — فحص التغطية بمهلة كذلك (LAG على جدول
                # الشموع قد يمسك اتصالاً دقائق على النوافذ الكاملة).
                main_rows = await asyncio.wait_for(
                    candle_store.inspect_coverage(
                        t.symbol, ctx.timeframe, t.from_ms, t.to_ms
                    ),
                    timeout=_DB_PROBE_TIMEOUT_S,
                )
                if not main_rows["count"]:
                    t.fetch_error = "no candles available for the effective window"
                    t.fetch_done = False
                    t.fetch_attempts += 1
                    if t.fetch_attempts >= 3:
                        t.state = "failed"
                        await self._record_fetch_failure(ctx, t)
                    else:
                        t.state = "pending"
                        ctx.fetch_queue.append(tid)
                    continue
                t.fetch_done = True
                t.fetch_error = None
                t.state = "ready"
                ctx.eval_pending.append(tid)
            except AppError:
                # رفض خياطة S1 — لا يحدث من هذا المسار (الموزّع يحترم القفل)
                t.state = "failed"
                await self._record_fetch_failure(ctx, t)
            except Exception as exc:  # noqa: BLE001 — شبكة/بيانات/مهلة → retry ≤3
                logger.warning("fetch %s فشل: %s", t.symbol, exc)
                t.fetch_error = f"{type(exc).__name__}: {exc}"[:400]
                t.fetch_attempts += 1
                if t.fetch_attempts >= 3:
                    t.state = "failed"
                    await self._record_fetch_failure(ctx, t)
                else:
                    t.state = "pending"
                    await asyncio.sleep(2.0)
                    ctx.fetch_queue.append(tid)
            finally:
                # ✅ EVAL-FIX2 (F3) — تحرير عداد الخيوط مهما كانت النتيجة
                ctx.fetch_active = max(0, getattr(ctx, "fetch_active", 1) - 1)

    async def _record_fetch_failure(self, ctx: _RunContext, t: _CoinTask) -> None:
        maker = r70_session_maker()
        async with maker() as session:
            # ✅ EVAL-FIX1 (E5) — كتابة سيّدة (idempotent): صف قائم يُحدَّث
            # ولا يُدرج نسخة تصطدم بقيد (run_id, symbol) الفريد.
            row = (await session.execute(
                select(EvalResult).where(
                    EvalResult.run_id == ctx.run_id, EvalResult.symbol == t.symbol
                )
            )).scalar_one_or_none()
            if row is None:
                session.add(EvalResult(
                    run_id=ctx.run_id, symbol=t.symbol, status="failed",
                    error=t.fetch_error or "fetch failed",
                    effective_start=t.effective_start,
                ))
            else:
                row.status = "failed"
                row.error = t.fetch_error or "fetch failed"
            await session.commit()
        ctx.failed += 1
        ctx.store_only = False

    # ------------------------------------------------------------------
    # ✅ EVAL-FIX1 (E1) — حارس حياة العمال + مهلة المهمة الواحدة
    # ------------------------------------------------------------------
    async def _record_task_timeout(self, ctx: _RunContext, t: _CoinTask,
                                    reason: Optional[str] = None) -> None:
        """مهمة تجاوزت سقفها الزمني (أو مات حاملها) — صف failed معزول
        لا يُسقط الموجة ولا التشغيلة (فشل معزول §3.5)."""
        why = reason or f"task timeout: exceeded {_TASK_TIMEOUT_S}s cap"
        maker = r70_session_maker()
        async with maker() as session:
            row = (await session.execute(
                select(EvalResult).where(
                    EvalResult.run_id == ctx.run_id, EvalResult.symbol == t.symbol
                )
            )).scalar_one_or_none()
            if row is None:
                session.add(EvalResult(
                    run_id=ctx.run_id, symbol=t.symbol, status="failed",
                    error=why, effective_start=t.effective_start,
                    data_source=t.data_source,
                ))
            else:
                row.status = "failed"
                row.error = why
            await session.commit()
        t.state = "failed"
        t.dispatched_mono = None
        ctx.failed += 1
        ctx.store_only = False
        logger.error("R70-EVALFIX1: مهمة %s (%s) فشلت — %s", t.task_id, t.symbol, why)

    async def _revive_or_fail_dead_workers(self, ctx: _RunContext,
                                            inflight: Set[str]) -> Set[str]:
        """كل عمال التقييم موتى أثناء موجة جارية.

        قبل سقف الإحياءات: تنظيف الموتى، إقلاع بركة جديدة، إعادة تشغيل قارئ
        النتائج إن مات، وإعادة جدولة مهام الموجة العالقة (استُهلكت من طابور
        العمال الميتين) — التشغيلة تكمل من حيث ماتت.
        بعد السقف: تسجيل العالقات failed معزولة والتقدم (لا تعليق أبدي).
        """
        stuck = [ctx.tasks[tid] for tid in inflight if tid in ctx.tasks]
        ctx.proc_workers = [p for p in ctx.proc_workers if p.is_alive()]
        if ctx.worker_respawns < _MAX_RESPAWNS:
            ctx.worker_respawns += 1
            logger.critical(
                "R70-EVALFIX1: كل عمال التقييم ماتوا (تشغيلة #%s) — إحياء تلقائي "
                "%d/%d · مهام معلقة: %d",
                ctx.run_id, ctx.worker_respawns, _MAX_RESPAWNS, len(stuck),
            )
            try:
                await notify(
                    "eval", "engine_state", "warning",
                    f"عمال التقييم ماتوا أثناء التشغيلة #{ctx.run_id} — "
                    f"إحياء تلقائي (محاولة {ctx.worker_respawns}/{_MAX_RESPAWNS})",
                )
            except Exception:  # noqa: BLE001
                pass
            if ctx.result_aq is None:
                ctx.result_aq = asyncio.Queue()
            if ctx.reader_thread is None or not ctx.reader_thread.is_alive():
                ctx.reader_thread = threading.Thread(
                    target=self._result_reader, args=(ctx,), daemon=True,
                    name=f"r70-eval-reader-{ctx.run_id}-r{ctx.worker_respawns}",
                )
                ctx.reader_thread.start()
            await self._ensure_workers(ctx)
            for t in stuck:
                t.state = "ready"          # بياناتها مجلوبة سلفاً — جاهزة فوراً
                t.dispatched_mono = None
                ctx.eval_pending.append(t.task_id)
            await self._progress_tick(ctx)
            return set()
        logger.critical(
            "R70-EVALFIX1: سقف الإحياءات (%d) بلغ — تسجيل %d مهمة عالقة failed",
            _MAX_RESPAWNS, len(stuck),
        )
        try:
            await notify(
                "eval", "engine_state", "critical",
                f"سقف إحياء عمال التقييم بلغ في التشغيلة #{ctx.run_id} — "
                f"تسجيل {len(stuck)} مهمة عالقة كفاشلة",
            )
        except Exception:  # noqa: BLE001
            pass
        for t in stuck:
            await self._record_task_timeout(
                ctx, t, reason="worker process died (respawn cap reached)",
            )
        return set()

    # ------------------------------------------------------------------
    # بركة العمال (§3.5 — 2/4/6/8 + قيمة حرة · يسري على الموجة التالية)
    # ------------------------------------------------------------------
    async def _ensure_workers(self, ctx: _RunContext) -> None:
        if ctx.task_q is None:
            ctx.task_q = ctx.mp_ctx.Queue()
            ctx.result_q = ctx.mp_ctx.Queue()
        current = len(ctx.proc_workers)
        target = ctx.workers_target
        if target > current:
            for i in range(current, target):
                p = ctx.mp_ctx.Process(
                    target=worker_main,
                    args=(ctx.task_q, ctx.result_q, i + 1, ctx.memory_cap_mb),
                    name=f"r70-eval-worker-{ctx.run_id}-{i + 1}",
                    daemon=True,
                )
                p.start()
                ctx.proc_workers.append(p)
        elif target < current:
            # تقليص عند حدود الموجة — poison pills للفارق
            for _ in range(current - target):
                try:
                    ctx.task_q.put({"__poison__": True})
                except Exception:  # noqa: BLE001
                    break
            ctx.proc_workers = ctx.proc_workers[:target]

    async def _stop_workers(self, ctx: _RunContext) -> None:
        if ctx.task_q is None:
            return
        for _ in ctx.proc_workers:
            try:
                ctx.task_q.put({"__poison__": True})
            except Exception:  # noqa: BLE001
                break
        deadline = time.monotonic() + 10.0
        for p in ctx.proc_workers:
            j = max(0.2, (deadline - time.monotonic()) / max(len(ctx.proc_workers), 1))
            p.join(timeout=j)
        for p in ctx.proc_workers:
            if p.is_alive():
                p.terminate()
        ctx.proc_workers = []

    def _result_reader(self, ctx: _RunContext) -> None:
        """خيط قارئ النتائج — يضخ رسائل طابور العمال إلى حلقة asyncio.

        ✅ EVAL-FIX1 (E1) — لا يموت مع موت العمال المؤقت: يبقى حياً ما دامت
        دورة الحياة جارية (الحارس E1 يعيد إقلاع البركة والقارئ يُغذيها). يخرج
        فقط عند الإلغاء أو انتهاء دورة الحياة أو السم القاتل (None).
        """
        while True:
            loop = self._lifecycle_loop(ctx)
            try:
                msg = ctx.result_q.get(timeout=1.0)
            except Exception:  # noqa: BLE001 — فارغ مؤقتاً
                lt = ctx.lifecycle_task
                if ctx.cancel_requested or lt is None or lt.done():
                    if not any(p.is_alive() for p in ctx.proc_workers):
                        break
                    continue
                continue
            if msg is None:
                break
            if loop is not None and not loop.is_closed():
                loop.call_soon_threadsafe(ctx.result_aq.put_nowait, msg)
            else:
                lt = ctx.lifecycle_task
                if lt is None or lt.done():
                    break
                continue

    def _lifecycle_loop(self, ctx: _RunContext) -> Optional[asyncio.AbstractEventLoop]:
        t = ctx.lifecycle_task
        if t is not None:
            return t.get_loop()
        return None

    # ------------------------------------------------------------------
    # scoring — أعمدة العرض فقط (§3.8 — بلا أي قاعدة مفروضة)
    # ------------------------------------------------------------------
    async def _phase_scoring(self, ctx: _RunContext) -> None:
        # verdict/verdict_reason تبقى null (أداة عرضية بيد المالك فقط) —
        # والاختيار selected=false حتى يعتمد المالك يده (§3.9.1).
        await asyncio.sleep(0)

    async def _finish(self, ctx: _RunContext, state: str) -> None:
        await self._stop_workers(ctx)
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, ctx.run_id)
            if run is not None:
                run.state = state
                run.finished_at = _utcnow()
                if state == "failed" and ctx.error:
                    run.error = ctx.error
                await self._write_progress(session, ctx)
                await session.commit()
        ctx.phase = state
        if state in ("ready", "failed", "cancelled"):
            async with self._lock:
                self._runs.pop(ctx.run_id, None)

    # ------------------------------------------------------------------
    # التحكم (E04–E06)
    # ------------------------------------------------------------------
    def _ctx(self, run_id: int) -> _RunContext:
        ctx = self._runs.get(int(run_id))
        if ctx is None:
            return None
        return ctx

    async def pause(self, run_id: int) -> Dict:
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            if run is None:
                raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {run_id}")
            if run.state not in ("preparing", "acquiring", "evaluating", "scoring"):
                raise AppError("EVAL_RUN_STATE_INVALID",
                               f"لا يمكن إيقاف تشغيلة في حالة {run.state}")
        ctx = self._ctx(run_id)
        resume_from = {"wave": ctx.current_wave if ctx else None,
                       "done": ctx.done if ctx else 0}
        if ctx:
            ctx.pause_requested = True
            ctx.paused = True
            # الموجة الجارية تكتمل ثم يتوقف التسليم (لا نقتل العمال)
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            run.state = "paused"
            await session.commit()
        return {"run_id": int(run_id), "state": "paused", "resume_from": resume_from}

    async def resume(self, run_id: int) -> Dict:
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            if run is None:
                raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {run_id}")
            if run.state != "paused":
                # ✅ EVAL-FIX3 (G2) — يتيمة قيد التشغيل بنبض ميت تُستأنف
                # مباشرة: مالكها مات (تدوير أبناء uvicorn) وحالتها ظلت
                # evaluating فلا يستطيع المستخدم فعل شيء سوى الإلغاء (مقتل
                # #7/#8/#9/#10). الآن: نبض متقادم + لا مالك حي في هذه
                # العملية = تُقلب paused هنا ثم تستأنف كأنها متوقفة.
                if run.state in ("preparing", "acquiring", "evaluating", "scoring"):
                    prog = dict(run.progress or {})
                    hb_at = prog.get("last_heartbeat_at")
                    age_s: Optional[float] = None
                    if hb_at:
                        try:
                            age_s = (
                                _utcnow() - datetime.fromisoformat(str(hb_at))
                            ).total_seconds()
                        except Exception:  # noqa: BLE001
                            age_s = None
                    if (age_s is None or age_s > _ORPHAN_AFTER_S) and int(run_id) not in self.active_runs():
                        run.state = "paused"
                        prog["recovered_at"] = _utcnow().isoformat(timespec="seconds")
                        prog["recovery_reason"] = (
                            f"resume-on-orphan: stale heartbeat "
                            f"({int(age_s) if age_s is not None else -1}s) — flipped to paused"
                        )
                        run.progress = prog
                        await session.commit()
                    else:
                        raise AppError(
                            "EVAL_RUN_STATE_INVALID",
                            f"التشغيلة قيد التشغيل ونبضها حي (مالكها يعمل) — "
                            f"الاستئناف لـ paused فقط. حالتها {run.state}",
                        )
                else:
                    raise AppError("EVAL_RUN_STATE_INVALID",
                                   f"الاستئناف لتشغيلة paused فقط — حالتها {run.state}")
        ctx = self._ctx(run_id)
        if ctx is None:
            # ✅ EVAL-FIX3 (G1) — ختم نبض فوري قبل الإقلاع الثقيل: إعادة البناء
            # من السوق تستغرق ثواني لثلاثين ثانية (startup_refresh شبكي) قبل
            # أول نبضة حقيقية من دورة الحياة — كانت تلك نافذة سباق تقلب فيها
            # حاصدةُ العامل الآخر التشغيلةَ المُستأنفة للتو (ثم يتبناها مرتين).
            # الختم الفوري يجعلها «حية» أمام كل الحاصدين من هذه اللحظة.
            async with maker() as session:
                run = await session.get(EvalRun, int(run_id))
                if run is not None:
                    prog = dict(run.progress or {})
                    prog["last_heartbeat_at"] = _utcnow().isoformat(timespec="seconds")
                    prog["owner_pid"] = _os.getpid()
                    run.progress = prog
                    await session.commit()
            # إعادة تشغيل بعد انقطاع — استئناف من آخر موجة غير منتهية (§3.5)
            return await self._cold_resume(int(run_id))
        ctx.pause_requested = False
        ctx.paused = False
        ctx.started_mono = time.monotonic() - 60.0
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            run.state = "evaluating"
            await session.commit()
        ctx.lifecycle_task = asyncio.create_task(
            self._resume_lifecycle(ctx), name=f"r70-eval-resume-{run_id}"
        )
        return {"run_id": int(run_id), "state": "evaluating",
                "resumed": {"wave": ctx.current_wave,
                             "skipped_done": ctx.done}}

    async def _resume_lifecycle(self, ctx: _RunContext) -> None:
        try:
            await self._set_state(ctx, "evaluating")
            # إعادة بناء طوابير الانتظار من حالة المهام
            ctx.eval_pending = deque(
                tid for tid, t in ctx.tasks.items() if t.state == "ready"
            )
            for tid, t in ctx.tasks.items():
                if t.state in ("pending",):
                    ctx.fetch_queue.append(tid)
                elif t.state == "fetching":
                    t.state = "pending"
                    ctx.fetch_queue.append(tid)
            await self._phase_acquiring_and_evaluating(ctx)
            if ctx.cancel_requested:
                await self._finish(ctx, "cancelled")
                return
            if ctx.paused:
                await self._finish(ctx, "paused")
                return
            await self._set_state(ctx, "scoring")
            await self._phase_scoring(ctx)
            await self._finish(ctx, "ready")
        except Exception as exc:  # noqa: BLE001
            logger.exception("resume lifecycle %s فشلت", ctx.run_id)
            ctx.error = f"{type(exc).__name__}: {exc}"[:900]
            await self._finish(ctx, "failed")

    async def _cold_resume(self, run_id: int) -> Dict:
        """استئناف بعد انقطاع العملية — يكمل ولا يعيد ما اكتمل.

        ✅ EVAL-FIX1 (E5) — إعادة بناء كاملة للخطة من السوق الحي (نفس مسار
        _phase_preparing) بدل الاعتماد على صفوف النتائج وحدها. النسخة القديمة
        كانت تعيد جدولة صفوف excluded (تصطدم بالقيد الفريد وتقتل التشغيلة —
        كما ماتت #4 على AGIXUSDT) وتنسى المؤهلات التي لم تكتمل بعد (لا صفوف
        لها أصلاً) فتُكمل التشغيلة ناقصة. الآن:
          · الصفوف القائمة done/failed تُحترم (لا إعادة تقييم المكتمل)
          · صفوف excluded تُترك كما هي (لا تقييم للمستبعد إطلاقاً — لا تلوث)
          · المؤهلات الحية اليوم تُعاد جدولتها إن لم تكن منتهية
          · المؤهلات التي صارت مستبعدة منذ التخطيط الأصلي تُوثق بصف
            excluded سيّد (إدراج فقط إن لم يكن لها صف)
        """
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            if run is None:
                raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {run_id}")
            cfg = dict(run.config_snapshot or {})
            rows = (await session.execute(
                select(EvalResult.symbol, EvalResult.status)
                .where(EvalResult.run_id == run_id)
            )).fetchall()
        done_syms = {r[0] for r in rows if r[1] in ("done", "failed")}
        existing_syms = {r[0] for r in rows}

        # إعادة بناء الأهلية من السوق الحي — نفس مسار التخطيط الأولي
        await market_catalog.startup_refresh()
        bl = await blacklist_service.active_bases()
        eligible, excluded = await market_catalog.list_eligible_symbols(
            run.quote_asset, bl
        )
        from_ms = _date_str_to_ms(run.date_from)
        to_ms = _date_str_to_ms(run.date_to, end_of_day=True)
        date_from_str = str(run.date_from)[:10]
        date_to_str = str(run.date_to)[:10]

        settings = await self.get_settings()
        ctx = _RunContext(run_id, cfg, run.workers or settings.default_workers,
                          run.quote_asset, settings.task_memory_cap_mb)
        from app.backtest.engine1 import BacktestEngine
        from app.backtest.schemas import BacktestConfig

        probe = dict(cfg)
        probe.setdefault("symbols", ["PROBE"])
        pc = BacktestConfig(**probe)
        ctx.timeframe = str(pc.timeframe)
        ctx.needed_timeframes = list(
            {ctx.timeframe, *BacktestEngine._requested_ltf_exit_resolutions(pc)}
        )

        # صفوف المستبعدات الجدد (سيّدة) — السوق تغيّر منذ التخطيط الأصلي
        newly_excluded = 0
        async with maker() as session:
            for x in excluded:
                if x["symbol"] in existing_syms:
                    continue
                session.add(EvalResult(
                    run_id=run_id, symbol=x["symbol"], status="excluded",
                    excluded_reason=x["reason"],
                ))
                newly_excluded += 1
            await session.commit()
        existing_syms |= {x["symbol"] for x in excluded}

        # جدولة المؤهلات غير المنتهية (نفس منطق نوافذ _phase_preparing)
        # ✅ EVAL-FIX1 — لا نُدخل طابور الجلب هنا إطلاقاً: _resume_lifecycle
        # يبني الطوابير من حالة المهام (pending → fetch_queue مرة واحدة) —
        # الإدخال المزدوج كان سيكرر جلب كل عملة. أولوية العملة المصدر (P1)
        # تُحقق بترتيب الإدراج (إدراك المصدر أولاً).
        source_symbols = set((cfg.get("symbols") or []))
        eligible_todo = []
        for e in eligible:
            sym = e["symbol"]
            if sym in done_syms or sym in existing_syms:
                continue  # منتهية أو موثقة مستبعدة — لا تُلمس
            eligible_todo.append(e)
        eligible_todo.sort(key=lambda e: (
            0 if e["symbol"] in source_symbols else 1, e["symbol"]))
        seq = 0
        for e in eligible_todo:
            sym = e["symbol"]
            od = str(e.get("onboard_date") or "")[:10]
            onboard_ms = e.get("onboard_ms")
            if od and od > date_to_str:
                # أُدرجت بعد نهاية النافذة → صف no_data_in_window سيّد
                async with maker() as session:
                    if (await session.execute(
                        select(EvalResult.id).where(
                            EvalResult.run_id == run_id,
                            EvalResult.symbol == sym,
                        )
                    )).scalar_one_or_none() is None:
                        session.add(EvalResult(
                            run_id=run_id, symbol=sym, status="excluded",
                            excluded_reason="no_data_in_window",
                            listing_date=od or None,
                        ))
                        await session.commit()
                        ctx.excluded += 1
                continue
            eff_from = from_ms
            flags: List[str] = []
            eff_start_str = date_from_str
            if od and (onboard_ms or _date_str_to_ms(od)) > from_ms:
                eff_from = int(onboard_ms or _date_str_to_ms(od))
                flags.append("clamped_to_listing")
                eff_start_str = od
            else:
                flags.append("full_window")
            seq += 1
            t = _CoinTask(f"{run_id}-R{seq}", sym,
                          e.get("base") or sym.replace(run.quote_asset, ""),
                          eff_from, to_ms, eff_start_str[:10], flags)
            ctx.tasks[t.task_id] = t

        ctx.done = len([r for r in rows if r[1] == "done"])
        ctx.failed = len([r for r in rows if r[1] == "failed"])
        ctx.excluded += len([r for r in rows if r[1] == "excluded"]) + newly_excluded
        ctx.total = len(ctx.tasks) + ctx.done + ctx.failed + ctx.excluded
        async with self._lock:
            self._runs[run_id] = ctx
        ctx.lifecycle_task = asyncio.create_task(
            self._resume_lifecycle(ctx), name=f"r70-eval-coldresume-{run_id}"
        )
        logger.info(
            "R70-EVALFIX1: استئناف بارد للتشغيلة #%s — مؤهلة متبقية %d · "
            "منتهية %d · فاشلة %d · مستبعدة %d (منها %d جديدة)",
            run_id, len(ctx.tasks), ctx.done, ctx.failed, ctx.excluded,
            newly_excluded,
        )
        return {"run_id": run_id, "state": "evaluating",
                "resumed": {"wave": None, "skipped_done": ctx.done,
                            "replanned_tasks": len(ctx.tasks),
                            "newly_excluded": newly_excluded}}

    async def cancel(self, run_id: int) -> Dict:
        maker = r70_session_maker()
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            if run is None:
                raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {run_id}")
            if run.state in ("ready", "cancelled", "failed"):
                raise AppError("EVAL_RUN_STATE_INVALID",
                               f"التشغيلة منتهية أصلاً (حالتها {run.state})")
        ctx = self._ctx(run_id)
        if ctx:
            ctx.cancel_requested = True
            ctx.paused = False
        async with maker() as session:
            run = await session.get(EvalRun, int(run_id))
            run.state = "cancelled"
            run.finished_at = _utcnow()
            await session.commit()
        if ctx:
            await self._stop_workers(ctx)
            async with self._lock:
                self._runs.pop(int(run_id), None)
        return {"run_id": int(run_id), "state": "cancelled"}

    # ------------------------------------------------------------------
    # ضبط العمال حياً (E27/E28)
    # ------------------------------------------------------------------
    async def set_workers(self, workers: int) -> Dict:
        w = max(1, int(workers))
        current = None
        for ctx in self._runs.values():
            ctx.workers_target = w  # يسري على الموجة التالية فوراً (§3.5)
            current = len(ctx.proc_workers) or w
            # زيادة عامل = يستهل مهام التشغيلات الجارية (§3.5)
            if ctx.phase in ("acquiring", "evaluating"):
                await self._ensure_workers(ctx)
        return {"workers_current": current or w, "workers_next": w}

    # ------------------------------------------------------------------
    # الحالة (E03 · E24)
    # ------------------------------------------------------------------
    def worker_statuses(self) -> List[Dict]:
        out: Dict[int, Dict] = {}
        for ctx in self._runs.values():
            for wid, st in ctx.worker_states.items():
                out[wid] = {
                    "worker_id": wid, "state": st.get("state", "idle"),
                    "current_symbol": st.get("current_symbol"),
                    "memory_mb": st.get("memory_mb"),
                    "tasks_done": st.get("tasks_done", 0),
                }
        if not out:
            # ✅ R70FIX6 — لا نرجع [] صامتاً بلا تشغيلة نشطة: نعرض خانات
            # العمال الخمول بحسب آخر عدد عمال معروف (إعداد W من E25) —
            # الواجهة ترى عدد الخانات الحقيقي بدل «0 عمال» المضلل.
            n = max(1, min(int(self._last_known_workers or 4), 32))
            return [{
                "worker_id": i, "state": "idle",
                "current_symbol": None, "memory_mb": None,
                "tasks_done": 0,
            } for i in range(1, n + 1)]
        return [out[k] for k in sorted(out)]

    def active_runs(self) -> List[int]:
        return list(self._runs.keys())

    def store_only_last(self) -> bool:
        return all(c.store_only for c in self._runs.values()) if self._runs else True

    # ------------------------------------------------------------------
    # ✅ EVAL-FIX1 (E4) — رؤية عمال موحدة عبر عمال uvicorn
    # ------------------------------------------------------------------
    async def run_workers_view(self, run_id: int) -> Dict:
        """عمال التشغيلة كما تراهم أي عملية خدمة.

        الذاكرة أولاً (صاحب السياق الحي)، وإن لم يكن السياق في هذه العملية
        (انقسام uvicorn) نقرأ صف النبض من القاعدة — فترى الواجهة العمال
        الحقيقيين برموزهم الجارية بدل «حالة العمال (0)» المضللة.
        """
        ctx = self._ctx(run_id)
        if ctx is not None:
            workers = [
                {
                    "worker_id": wid, "state": st.get("state", "idle"),
                    "current_symbol": st.get("current_symbol"),
                    "memory_mb": st.get("memory_mb"),
                    "tasks_done": st.get("tasks_done", 0),
                }
                for wid, st in sorted(ctx.worker_states.items())
            ]
            if not workers:
                n = max(1, min(int(ctx.workers_target or 4), 32))
                workers = [{
                    "worker_id": i, "state": "idle",
                    "current_symbol": None, "memory_mb": None,
                    "tasks_done": 0,
                } for i in range(1, n + 1)]
            return {"source": "memory", "workers": workers}
        maker = r70_session_maker()
        async with maker() as session:
            hb = await session.get(EvalRunHeartbeat, int(run_id))
        if hb is None:
            return {"source": "none", "workers": []}
        age_ms = None
        if hb.last_beat_at is not None:
            age_ms = int((_utcnow() - hb.last_beat_at).total_seconds() * 1000)
        return {
            "source": "db",
            "heartbeat_age_ms": age_ms,
            "owner_pid": hb.pid,
            "workers": list(hb.workers_json or []),
            "state_summary": dict(hb.state_summary or {}),
        }

    # ------------------------------------------------------------------
    # ✅ EVAL-FIX1 (E3) — استشفاء الإقلاع: لا يتيمة أبدية بعد إعادة النشر
    # ------------------------------------------------------------------
    async def recover_stale_runs(self) -> Dict:
        """قلب التشغيلات العالقة في حالة تشغيل إلى paused عند إقلاع الخدمة.

        السيناريو المُصلَح (قتل #3 سابقاً): إعادة نشر/إعادة تشغيل تقتل عملية
        uvicorn المالكة لدورة الحياة → تبقى التشغيلة «evaluating» في القاعدة
        للأبد بلا مالك (يتيمة) والاستئناف يرفضها (حالتها ليست paused). الآن:
        عند الإقلاع، كل تشغيلة في حالة تشغيل بنبض متقادم (أو بلا نبض — تشغيلة
        من كود أقدم) تُقلب إلى paused فتصبح قابلة للاستئناف من الواجهة،
        والاستئناف البارد (E5) يكملها بسلام.

        التمييز بين يتيمة ومالك حي: عمر النبض (E2) — المالك الحي يكتب نبضاً
        كل 5 ثوان. تحت قفل إقلاع استشاري (خامس أقفال R70FIX1) حتى ينفذها
        عامل uvicorn واحد فقط مهما تعددت العمال.
        """
        from app.services.r70_boot_lock import (
            EVAL_BOOT_LOCK_KEY,
            catalog_write_lock,
        )

        # ✅ EVAL-FIX3 (G1) — إقلاع الحاصدة أولاً (قبل أي عمل قاعدة قد يفشل):
        # استشفاء الإقلاع وحده يفوته النافذة (البديل يقلع والنبض لا يزال
        # طازجاً) — الحاصدة الدورية هي التي تلتقط اليتيمة خلال دقائق.
        self.start_reaper()

        maker = r70_session_maker()
        recovered: List[int] = []
        checked = 0
        async with maker() as session:
            async with catalog_write_lock(session, key=EVAL_BOOT_LOCK_KEY):
                rows = (await session.execute(
                    select(EvalRun).where(EvalRun.state.in_(
                        ("preparing", "acquiring", "evaluating", "scoring")
                    ))
                )).scalars().all()
                now = _utcnow()
                for run in rows:
                    checked += 1
                    prog = dict(run.progress or {})
                    hb_at = prog.get("last_heartbeat_at")
                    stale = True
                    if hb_at:
                        try:
                            stale = (
                                now - datetime.fromisoformat(str(hb_at))
                            ).total_seconds() > _HEARTBEAT_STALE_S
                        except Exception:  # noqa: BLE001
                            stale = True
                    if not stale:
                        continue  # مالك حي ينبض — لا نلمسها
                    run.state = "paused"
                    prog["recovered_at"] = now.isoformat(timespec="seconds")
                    prog["recovery_reason"] = (
                        "boot recovery: owner process died (stale heartbeat)"
                    )
                    run.progress = prog
                    run.error = None
                    recovered.append(int(run.id))
                await session.commit()
        if recovered:
            logger.info(
                "R70-EVALFIX1: استشفاء الإقلاع — %d تشغيلة يتيمة قُلبت إلى "
                "paused (قابلة للاستئناف): %s",
                len(recovered), recovered,
            )
            try:
                await notify(
                    "eval", "engine_state", "warning",
                    f"استشفاء الإقلاع: {len(recovered)} تشغيلة كانت يتيمة بعد "
                    f"إعادة التشغيل وحُوّلت إلى متوقفة مؤقتاً — استأنفها من "
                    f"الواجهة لتكمل من حيث توقفت",
                )
            except Exception:  # noqa: BLE001
                pass
        # ✅ EVAL-FIX3 (G1) — الحاصدة أُقلعت أعلاه قبل عمل القاعدة (start_reaper
        # idempotent — الاستدعاء هنا تحوطي لو استُدعيت recover_stale_runs خارج الإقلاع).
        self.start_reaper()
        return {"checked": checked, "recovered_to_paused": recovered}

    # ------------------------------------------------------------------
    # ✅ EVAL-FIX3 (G1) — الحاصدة المستمرة: لا يتيمة أبدية بعد الآن
    # ------------------------------------------------------------------
    def start_reaper(self) -> None:
        """إطلاق حلقة الحاصدة مرة واحدة لكل عملية (idempotent)."""
        if self._reaper_task is not None and not self._reaper_task.done():
            return
        try:
            self._reaper_task = asyncio.get_running_loop().create_task(
                self._reaper_loop(), name="r70-eval-orphan-reaper",
            )
        except RuntimeError:  # لا حلقة جارية (استدعاء متزامن) — يقلعها من يأتي بعدها
            self._reaper_task = None

    async def _reaper_loop(self) -> None:
        """دورة الحاصدة: كل _REAPER_INTERVAL_S ثانية تفحص التشغيلات القيد
        التشغيل — أي منها بنبض ميت (مالكها تُوفي مع تدوير أبناء uvicorn)
        تُقلب إلى paused ثم تُستأنف تلقائياً (تبنّي) إن كان الاستئناف مفعلاً.
        fail-open: أي استثناء يُسجَّل ولا يوقف الحاصدة أبداً."""
        while True:
            try:
                await asyncio.sleep(_REAPER_INTERVAL_S)
                await self.reap_orphaned_runs()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("reaper cycle failed (non-fatal)")

    async def reap_orphaned_runs(self) -> Dict:
        """قلب التشغيلات اليتيمة (حالة تشغيل + نبض ميت + لا مالك في ذاكرتنا)
        إلى paused تحت قفل عابر للعمليات، ثم استئنافها تلقائياً إن طُلب.

        الدليل القاطع من #10: owner_pid=7 اختفى (العمال الأحياء 868/1078)
        والنبض متجمد عند 14:26:40 والحالة evaluating — لا مسار آخر يصلحها.
        """
        from app.services.r70_boot_lock import (
            EVAL_BOOT_LOCK_KEY,
            catalog_write_lock,
        )

        maker = r70_session_maker()
        flipped: List[int] = []
        async with maker() as session:
            async with catalog_write_lock(session, key=EVAL_BOOT_LOCK_KEY):
                rows = (await session.execute(
                    select(EvalRun).where(EvalRun.state.in_(
                        ("preparing", "acquiring", "evaluating", "scoring")
                    ))
                )).scalars().all()
                if not rows:
                    return {"flipped_to_paused": [], "auto_resumed": []}
                now = _utcnow()
                mine = set(self.active_runs())
                for run in rows:
                    rid = int(run.id)
                    if rid in mine:
                        continue  # نحن المالك الحي — لا نلمسها
                    prog = dict(run.progress or {})
                    hb_at = prog.get("last_heartbeat_at")
                    age_s: Optional[float] = None
                    if hb_at:
                        try:
                            age_s = (
                                now - datetime.fromisoformat(str(hb_at))
                            ).total_seconds()
                        except Exception:  # noqa: BLE001
                            age_s = None
                    if age_s is not None and age_s <= _ORPHAN_AFTER_S:
                        continue  # نبض طازج = مالك حي في عامل آخر — لا نلمسها
                    # ✅ EVAL-FIX3 (G1) — نافذة حماية التبنّي: recovered_at حديث
                    # يعني عاملاً آخر للتو قلبها paused وبدأ يستأنفها (الإقلاع
                    # البارد يسبق أول نبضة حقيقية) — نمنحها 10 دقائق كاملة.
                    rec_at = prog.get("recovered_at")
                    if rec_at:
                        try:
                            rec_age = (
                                now - datetime.fromisoformat(str(rec_at))
                            ).total_seconds()
                            if 0 <= rec_age < 600:
                                continue  # قيد التبنّي — لا نلمسها
                        except Exception:  # noqa: BLE001
                            pass
                    run.state = "paused"
                    prog["recovered_at"] = now.isoformat(timespec="seconds")
                    prog["recovery_reason"] = (
                        f"orphan reaper: owner died (heartbeat age "
                        f"{int(age_s) if age_s is not None else -1}s > "
                        f"{_ORPHAN_AFTER_S}s)"
                    )
                    run.progress = prog
                    run.error = None
                    flipped.append(rid)
                await session.commit()
        if not flipped:
            return {"flipped_to_paused": [], "auto_resumed": []}
        logger.warning(
            "R70-EVALFIX3: الحاصدة — %d تشغيلة يتيمة قُلبت إلى paused: %s",
            len(flipped), flipped,
        )
        try:
            await notify(
                "eval", "engine_state", "warning",
                f"الحاصدة المستمرة: {len(flipped)} تشغيلة يتيمة (مات مالكها "
                f"مع تدوير عامل uvicorn) حُوّلت إلى متوقفة مؤقتاً: {flipped}",
            )
        except Exception:  # noqa: BLE001
            pass
        resumed: List[int] = []
        if _AUTO_RESUME:
            for rid in flipped:
                try:
                    await self.resume(rid)  # مسار التبنّي: cold-resume من المتجر
                    resumed.append(rid)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("auto-resume %s فشل (تبقى paused يدوياً): %s",
                                   rid, exc)
            if resumed:
                logger.info(
                    "R70-EVALFIX3: تبنّي تلقائي — استؤنفت %s من المتجر",
                    resumed,
                )
                try:
                    await notify(
                        "eval", "engine_state", "success",
                        f"تبنّي تلقائي: {resumed} استؤنفت من المتجر بعد موت "
                        f"مالكها — بلا تدخل يدوي",
                    )
                except Exception:  # noqa: BLE001
                    pass
        return {"flipped_to_paused": flipped, "auto_resumed": resumed}


#: المثال الوحيد للمنسق (داخل عملية الخدمة)
coordinator = EvalCoordinator()
