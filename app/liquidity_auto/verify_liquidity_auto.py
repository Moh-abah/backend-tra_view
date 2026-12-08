# app/liquidity_auto/verify_liquidity_auto.py
"""✅ LIQ-FUTURES-24-7-MASTER — حزمة اختبارات القبول الآلية.

(الباب السابع — خطة التحقق والقبول)

تشغيل مباشر:
    python -m app.liquidity_auto.verify_liquidity_auto
    (أو) python app/liquidity_auto/verify_liquidity_auto.py

البطارية (كلها محلية — بلا أي نداء شبكة خارجي إلا قسم الاختياري LIVE):
  T1  صفر استشراق (Zero-Lookahead): بتر الشموع عند شمعة الدخول يثبت تطابق
      entry_price و is_golden_explosion بنسبة 100% (قبول §2).
  T2  حارس الانزلاق ±2%: إشارة بانزلاق 2.5% تُرفض skipped_slippage —
      وإشارة 1.9% تجتاز الحارس (قبول §3).
  T3  دقة Decimal: تقريب tickSize/stepSize بلا صيغة علمية أبداً (PEPE/XEC)
      (منع -1111) (الباب 9 §2).
  T4  التنفيذ الجاف (Mock Exchange): الخطوات الثماني كاملة — MARKET دخول +
      TAKE_PROFIT_MARKET + STOP_MARKET بمعاملات حرفية (closePosition=true ·
      workingType=MARK_PRICE · priceProtect=true · CROSSED · MAX رافعة)
      + كمية من هامش $1 × الرافعة.
  T5  منع التكرار dedup_key: نفس الإشارة مرتين ⇐ الثانية skipped_duplicate.
  T6  طوارئ -2021: فشل STOP_MARKET ⇐ إغلاق MARKET عكسي فوري (لا مركز بلا وقف).
  T7  التخزين والتشفير: جولات الحساب (Fernet + قناع a8f3••••91cd) + صف
      الإعدادات الافتراضي + جداول منع التكرار UNIQUE.
  T8  العزل واللاإكسار: قاعدة بيانات مستقلة (ملف مستقل) + الراوتر يحمل
      /api/v1/liquidity-auto/* + استيراد آمن (استيراد الوحدة لا يكسر شيئاً).
  T9  منطق 💎 الامتياز: has_initial_liquidity × held_fibo_floor حرفياً.
  T10 معادلات حسم المحاكاة (resolveOutcome/resolveShortOutcome — الباب 10.1).
  T11 مخطط الطلبات (schemas): القوالب الجاهزة + التحقق من المدى.
  T12 عقد نقاط النهاية: تسجيل 12 مجموعة نقاط تحت البادئة الصحيحة.

  LIVE (اختياري — يتطلب مفاتيح Testnet حقيقية في البيئة):
      LIQ_AUTO_TESTNET_KEY + LIQ_AUTO_TESTNET_SECRET ⇐ اختبار اتصال حقيقي
      (جلب الرصيد + عدد رموز الفيوتشر) — لا يفتح أي صفقة.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

_PASS = 0
_FAIL = 0
_FAILURES: List[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print(f"  ✅ {name}" + (f" — {detail}" if detail else ""))
    else:
        _FAIL += 1
        _FAILURES.append(f"{name}: {detail}")
        print(f"  ❌ {name}" + (f" — {detail}" if detail else ""))


# ===========================================================================
# مولّد شموع اصطناعي — نمط STRK كامل قابل للتحكم
# ===========================================================================
def make_candles(
    launch: float,
    n_base: int = 30,
    breakout_gain: float = 0.045,   # إغلاق فوق launch×1.015 (اختراق)
    peak_gain: float = 0.06,        # قمة فوق launch×1.035
    retest_gain: float = 0.015,     # قاع لمس launch×1.025 (إعادة اختبار)
    rebreak_gain: float = 0.03,     # شمعة خضراء فوق launch×1.015 (انفجار ثانٍ)
    tf_ms: int = 3_600_000,
    start_ms: int = 1_700_000_000_000,
    vol_ratio_breakout: float = 2.0,
) -> List[Dict[str, Any]]:
    """شموع اصطناعية: هدوء ← اختراق بحجم ← قمة ← إعادة اختبار ← انفجار ثانٍ."""
    candles: List[Dict[str, Any]] = []
    t = start_ms
    base_vol = 1000.0
    # مرحلة الهدوء (متوسط الحجم قبل الاختراق)
    for i in range(n_base):
        p = launch * 0.99
        candles.append({
            "time": t, "open": p, "high": p * 1.002, "low": p * 0.998,
            "close": p * 1.001, "volume": base_vol,
        })
        t += tf_ms
    # شمعة الاختراق (حجم مضاعف)
    bk_open = launch * 1.001
    bk_close = launch * (1 + breakout_gain)
    candles.append({
        "time": t, "open": bk_open, "high": bk_close * 1.005, "low": bk_open,
        "close": bk_close, "volume": base_vol * vol_ratio_breakout,
    })
    t += tf_ms
    # شمعة القمة
    peak = launch * (1 + peak_gain)
    candles.append({
        "time": t, "open": bk_close, "high": peak, "low": bk_close * 0.999,
        "close": peak * 0.997, "volume": base_vol * 1.2,
    })
    t += tf_ms
    # شمعة إعادة الاختبار (هبوط يلمس launch×(1+retest_gain))
    retest_low = launch * (1 + retest_gain)
    candles.append({
        "time": t, "open": peak * 0.99, "high": peak * 0.995, "low": retest_low,
        "close": retest_low * 1.004, "volume": base_vol * 0.9,
    })
    t += tf_ms
    # شمعة الانفجار الثاني (خضراء فوق launch×1.015)
    rebreak_close = launch * (1 + rebreak_gain)
    candles.append({
        "time": t, "open": retest_low * 1.003, "high": rebreak_close * 1.006,
        "low": retest_low * 1.001, "close": rebreak_close, "volume": base_vol * 1.6,
    })
    t += tf_ms
    # شمعتان بعدها (يجب أن يتجاهلهما قرار الدخول نهائياً)
    candles.append({
        "time": t, "open": rebreak_close, "high": rebreak_close * 1.02,
        "low": rebreak_close * 0.98, "close": rebreak_close * 1.01,
        "volume": base_vol,
    })
    t += tf_ms
    candles.append({
        "time": t, "open": rebreak_close * 1.01, "high": rebreak_close * 1.03,
        "low": rebreak_close * 0.99, "close": rebreak_close * 1.02,
        "volume": base_vol,
    })
    return candles


# ===========================================================================
# عميل بايننس وهمي كامل (لا شبكة) — يسجل كل نداء ويرد ردوداً واقعية
# ===========================================================================
class MockBinanceFuturesClient:
    """محاكي عميل Binance Futures — يسجل الأوامر ويرد كأنه Testnet حقيقي."""

    def __init__(
        self,
        live_price: float = 100.0,
        balance_available: float = 500.0,
        fail_sl_with: Optional[int] = None,   # رمز خطأ يُرمى عند وضع SL
        min_notional: float = 5.0,
        tick_size: str = "0.01",
        step_size: str = "0.001",
        max_leverage: int = 50,
    ):
        self.live_price = live_price
        self.balance_available = balance_available
        self.fail_sl_with = fail_sl_with
        self.calls: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []
        self._oid = 1000
        self.symbol_filters = {
            "TESTUSDT": {
                "status": "TRADING", "tick_size": tick_size, "step_size": step_size,
                "min_qty": "0.001", "min_notional": str(min_notional),
            },
            "ALPHAUSDT": {
                "status": "TRADING", "tick_size": tick_size, "step_size": step_size,
                "min_qty": "0.001", "min_notional": str(min_notional),
            },
            "GAMMAUSDT": {
                "status": "TRADING", "tick_size": tick_size, "step_size": step_size,
                "min_qty": "0.001", "min_notional": str(min_notional),
            },
            "PEPEUSDT": {
                "status": "TRADING", "tick_size": "0.00000001", "step_size": "1",
                "min_qty": "1", "min_notional": "5.0",
            },
        }
        self._max_lev = max_leverage
        self._hedge = False

    def _log(self, method: str, **kw) -> None:
        self.calls.append({"method": method, **kw})

    async def load_exchange_info(self, force: bool = False):
        self._log("exchangeInfo")
        return self.symbol_filters

    def is_futures_symbol(self, symbol: str) -> bool:
        return symbol in self.symbol_filters

    def symbol_info(self, symbol: str):
        return self.symbol_filters.get(symbol)

    async def futures_symbols_count(self) -> int:
        return len(self.symbol_filters)

    async def get_ticker_price(self, symbol: str) -> float:
        self._log("tickerPrice", symbol=symbol)
        return self.live_price

    async def get_mark_price(self, symbol: str) -> float:
        return self.live_price

    async def get_balance(self):
        self._log("balance")
        return {"wallet_usdt": self.balance_available + 100.0,
                "available_usdt": self.balance_available}

    async def is_hedge_mode(self, force: bool = False) -> bool:
        return self._hedge

    async def get_max_leverage(self, symbol: str) -> int:
        self._log("leverageBracket", symbol=symbol)
        return self._max_lev

    async def set_crossed_margin(self, symbol: str) -> None:
        self._log("marginType", symbol=symbol, marginType="CROSSED")

    async def set_leverage(self, symbol: str, leverage: int) -> int:
        self._log("leverage", symbol=symbol, leverage=leverage)
        return leverage

    def _next_oid(self) -> int:
        self._oid += 1
        return self._oid

    async def market_entry(self, symbol, side, quantity, hedge_position_side=None):
        self._log("order.MARKET", symbol=symbol, side=side, quantity=quantity,
                  positionSide=hedge_position_side)
        oid = self._next_oid()
        self.orders.append({"orderId": oid, "type": "MARKET", "side": side,
                            "quantity": quantity})
        return {
            "orderId": oid, "status": "FILLED", "avgPrice": str(self.live_price),
            "executedQty": quantity,
        }

    async def place_close_position_order(self, symbol, close_side, order_type,
                                         trigger_price, hedge_position_side=None):
        """✅ ALGO-V1: محاكاة جيل Testnet الجديد — POST /fapi/v1/algoOrder."""
        from app.liquidity_auto.binance_futures_client import BinanceFuturesError

        self._log(f"algoOrder.{order_type}", symbol=symbol, side=close_side,
                  algoType="CONDITIONAL", triggerPrice=trigger_price,
                  closePosition="true", workingType="MARK_PRICE",
                  priceProtect="TRUE", positionSide=hedge_position_side)
        if order_type == "STOP_MARKET" and self.fail_sl_with is not None:
            raise BinanceFuturesError(400, self.fail_sl_with,
                                      "Order would immediately trigger")
        aid = self._next_oid()
        self.orders.append({"orderId": aid, "algoId": aid, "type": order_type,
                            "triggerPrice": trigger_price, "status": "NEW"})
        return {"algoId": aid, "status": "NEW"}

    async def open_algo_orders(self, symbol=None):
        """✅ ALGO-V1: محاكاة GET /fapi/v1/openAlgoOrders."""
        return [o for o in self.orders if o.get("status") == "NEW"]

    @staticmethod
    def extract_close_order_id(response):
        """✅ ALGO-V1: استخراج algoId (الجيل الجديد) أو orderId (القديم)."""
        if isinstance(response, dict):
            for key in ("algoId", "orderId"):
                v = response.get(key)
                if v is not None:
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        pass
        return None

    async def cancel_close_order(self, symbol, order_or_algo_id):
        """✅ ALGO-V1: محاكاة DELETE /fapi/v1/algoOrder?symbol=&algoId=."""
        self._log("cancelAlgoOrder", symbol=symbol, algoId=order_or_algo_id)
        oid = int(order_or_algo_id)
        for o in self.orders:
            if o.get("algoId") == oid or o.get("orderId") == oid:
                o["status"] = "CANCELED"
        return {"algoId": oid, "status": "CANCELED"}

    async def close_order_state(self, symbol, order_or_algo_id):
        """✅ ALGO-V1: open ⇐ ما زال في openAlgoOrders · gone ⇐ فعّل/أُلغي."""
        oid = int(order_or_algo_id)
        for o in self.orders:
            if o.get("algoId") == oid or o.get("orderId") == oid:
                return "open" if o.get("status") == "NEW" else "gone"
        return "gone"

    async def market_close(self, symbol, close_side, quantity, hedge_position_side=None):
        self._log("order.MARKET.close", symbol=symbol, side=close_side,
                  quantity=quantity, reduceOnly="true")
        oid = self._next_oid()
        self.orders.append({"orderId": oid, "type": "MARKET_CLOSE"})
        return {"orderId": oid, "status": "FILLED",
                "avgPrice": str(self.live_price), "executedQty": quantity}

    async def get_order(self, symbol, order_id):
        for o in self.orders:
            if o["orderId"] == order_id:
                return {"orderId": order_id, "status": "NEW"}
        return {"orderId": order_id, "status": "CANCELED"}

    async def cancel_order(self, symbol, order_id):
        self._log("cancelOrder", symbol=symbol, orderId=order_id)
        return {"orderId": order_id, "status": "CANCELED"}

    async def cancel_all_orders(self, symbol):
        self._log("cancelAllOrders", symbol=symbol)
        return {"code": 200}

    async def open_orders(self, symbol=None):
        return [o for o in self.orders if o.get("status") == "NEW"]

    async def position_risk(self):
        return []

    async def user_trades(self, symbol, start_time_ms=None, limit=1000):
        return [
            {"price": str(self.live_price), "realizedPnl": "0.72",
             "commission": "0.02", "buyer": False},
        ]

    async def force_orders(self, symbol=None):
        return []

    async def close(self):
        pass


# ===========================================================================
# بيئة اختبار معزولة (قاعدة مؤقتة خاصة بالبطارية)
# ===========================================================================
_TEST_DB_DIR: Optional[str] = None


def _setup_isolated_db() -> Path:
    """قاعدة اختبار مؤقتة معزولة تماماً — لا تمس أي قاعدة حقيقية."""
    global _TEST_DB_DIR
    from app.liquidity_auto import storage

    _TEST_DB_DIR = tempfile.mkdtemp(prefix="liq_auto_verify_")
    db_path = Path(_TEST_DB_DIR) / "liquidity_auto.db"
    os.environ["LIQ_AUTO_DB_PATH"] = str(db_path)
    # إعادة تحميل الوحدة بالمسار الجديد
    import importlib

    importlib.reload(storage)
    return db_path


async def _make_session():
    from app.liquidity_auto import storage

    await storage.ensure_db()
    return storage.session_maker()


class _FakeCfg:
    """إعدادات شكلية بخصائص الغربال — نفس أسماء أعمدة LiqAutoConfig."""

    long_enabled = True
    long_auto_execute = True
    long_tp_pct = 15.0
    long_sl_pct = 7.0
    long_timeframe = "15m"
    long_signal_type = "S1"
    long_min_vol_ratio = 1.5
    long_max_vol_ratio = 2.5
    long_min_candle_usd_vol = 500000.0
    long_min_launch_ext_pct = 4.0
    long_max_launch_ext_pct = 65.0
    long_gate_filter = "all"
    long_hide_stables = True
    long_hide_stocks = True

    short_enabled = True
    short_auto_execute = True
    short_tp_pct = 10.0
    short_sl_pct = 6.0
    short_min_vol_ratio = 2.5
    short_min_launch_ext_pct = 8.0
    short_require_no_struct = True

    retest_enabled = True
    retest_auto_execute = False
    retest_timeframe = "1h"
    retest_timeframes = ["1h"]
    retest_scan_interval_min = 15
    retest_entry_mode = "confirmed"
    retest_golden_only = True
    retest_tp_pct = 15.0
    retest_sl_pct = 7.0
    engine_enabled = True
    account_id = None
    sim_side_mode = "both"


def _gs1_row(
    symbol: str = "TESTUSDT",
    signal: str = "S1",
    timeframe: str = "15m",
    signal_price: float = 1.10,
    launch_line: float = 1.00,
    volume: float = 1_000_000.0,
    vol_ratio: float = 2.0,
    structure_ok: bool = False,
    trend_ok: bool = False,
    candle_time: int = 1_700_000_000_000,
) -> Dict[str, Any]:
    return {
        "symbol": symbol, "signal": signal, "timeframe": timeframe,
        "signal_price": signal_price, "launch_line": launch_line,
        "volume": volume, "ref_vol": volume / vol_ratio if vol_ratio else None,
        "vol_ratio": vol_ratio, "candle_time": candle_time,
        "gates": {"structure_ok": structure_ok, "trend_ok": trend_ok,
                  "ema_stack_ok": False},
    }


# ===========================================================================
# T1 — صفر الاستشراق (البتر عند شمعة الدخول)
# ===========================================================================
def t1_zero_lookahead() -> None:
    from app.liquidity_auto.retest_engine import run_retest_scan

    print("\n[T1] صفر الاستشراق — بتر الشموع عند شمعة الدخول (قبول §2)")
    for launch in (1.0, 0.00007, 123.45):
        candles = make_candles(launch=launch, vol_ratio_breakout=2.0)
        full = run_retest_scan(candles, launch_line=launch, vol_ratio_hint=2.0,
                               tf="1h", now_ms=None)
        entry = [p for p in full if p.entry_price is not None]
        check(f"نمط مكتمل بدخول مؤكد (launch={launch})", len(entry) == 1,
              f"أنماط بدخول: {len(entry)}")
        if not entry:
            continue
        p = entry[0]
        # موقع شمعة الانفجار (index 33: 30 هدوء + اختراق + قمة + إعادة اختبار + انفجار)
        rebreak_idx = 33
        truncated = run_retest_scan(candles[: rebreak_idx + 1],
                                    launch_line=launch, vol_ratio_hint=2.0,
                                    tf="1h", now_ms=None)
        t_entry = [q for q in truncated if q.entry_price is not None]
        check(f"البتر يعطي نفس الدخول (launch={launch})",
              len(t_entry) == 1 and t_entry[0].entry_price == p.entry_price,
              f"كامل={p.entry_price} · مبتور={t_entry[0].entry_price if t_entry else None}")
        check(f"البتر يعطي نفس is_golden (launch={launch})",
              len(t_entry) == 1 and t_entry[0].is_golden_explosion == p.is_golden_explosion,
              f"كامل={p.is_golden_explosion} · مبتور={t_entry[0].is_golden_explosion if t_entry else None}")
        check(f"البتر يعطي نفس rebreak_time (launch={launch})",
              len(t_entry) == 1 and t_entry[0].rebreak_time_ms == p.rebreak_time_ms)


# ===========================================================================
# T2 — حارس الانزلاق ±2%
# ===========================================================================
async def t2_slippage_guard() -> None:
    from app.liquidity_auto import executor, storage
    from app.liquidity_auto.sieve_engine import SignalCandidate

    print("\n[T2] حارس الانزلاق ±2% — رفض 2.5% وقبول 1.9% (قبول §3)")
    maker = await _make_session()
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = storage.LiqAutoAccount(
            name="verify", api_key_enc="x", api_secret_enc="y",
            api_key_masked="a8f3••••91cd", enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=2.0,
            max_open_positions=15, auto_bump_min_notional=True,
        )
        session.add(account)
        await session.commit()

        base = dict(symbol="TESTUSDT", side="LONG",
                    signal_price=100.0, signal_time_ms=1_700_000_123_000,
                    tp_pct=15.0, sl_pct=7.0, source="sieve_long",
                    signal_label="G-S1 غربال")

        # إشارة بانزلاق 2.5% (سعر حي 102.5) ⇐ رفض
        client = MockBinanceFuturesClient(live_price=102.5)
        cand = SignalCandidate(**base)
        res = await executor.execute_signal(cand, session, client, account, cfg)
        check("انزلاق 2.5% رُفض skipped_slippage",
              res["status"] == "skipped_slippage", f"status={res['status']}")
        check("سبب الرفض عربي بنسبة الانزلاق",
              "ابتعد السعر" in (res.get("reason_ar") or ""),
              res.get("reason_ar", ""))
        market_calls = [c for c in client.calls if c["method"] == "order.MARKET"]
        check("لا أمر سوق أُرسل عند الرفض", len(market_calls) == 0)

        # إشارة بانزلاق 1.9% (سعر حي 101.9) ⇐ تجتاز وتُنفذ
        client2 = MockBinanceFuturesClient(live_price=101.9)
        cand2 = SignalCandidate(**{**base, "signal_time_ms": 1_700_000_124_000})
        res2 = await executor.execute_signal(cand2, session, client2, account, cfg)
        check("انزلاق 1.9% اجتاز الحارس ونُفذ", res2["status"] == "open",
              f"status={res2['status']}")
        market_calls2 = [c for c in client2.calls if c["method"] == "order.MARKET"]
        check("أمر السوق أُرسل بعد الاجتياز", len(market_calls2) == 1)


# ===========================================================================
# T3 — دقة Decimal (منع -1111 والصيغة العلمية)
# ===========================================================================
def t3_decimal_precision() -> None:
    from app.liquidity_auto.binance_futures_client import (
        dec_floor_qty,
        dec_is_scientific,
        dec_round_price,
        fmt_plain,
    )

    print("\n[T3] دقة Decimal — tickSize/stepSize بلا صيغة علمية أبداً")
    cases_price = [
        (0.000078923, "0.00000001", "0.00007892"),   # PEPE-like
        (1234.567, "0.01", "1234.57"),
        (0.85035, "0.001", "0.850"),                  # شبكة tick الثلاثية
        (6.28318, "0.05", "6.30"),
        (0.0000000123, "0.00000001", "0.00000001"),
    ]
    for price, tick, expected in cases_price:
        got = dec_round_price(price, tick)
        check(f"سعر {price} على tick {tick} ⇐ {expected}",
              got == expected and not dec_is_scientific(got), f"وصل {got!r}")

    cases_qty = [
        (1234.5678, "0.001", "1234.567"),
        (0.000987, "0.001", "0.000"),      # أقل من خطوة ⇐ صفر (حارس المنفّذ)
        (999999.9, "1", "999999"),
        (0.5, "0.1", "0.5"),
    ]
    for qty, step, expected in cases_qty:
        got = dec_floor_qty(qty, step)
        check(f"كمية {qty} على step {step} ⇐ {expected}",
              got == expected and not dec_is_scientific(got), f"وصل {got!r}")

    check("fmt_plain لا ينتج علمياً أبداً",
          not dec_is_scientific(fmt_plain(Decimal("1E-8"))) and
          fmt_plain(Decimal("1E-8")) == "0.00000001",
          fmt_plain(Decimal("1E-8")))


# ===========================================================================
# T4 + T5 + T6 — التنفيذ الجاف + منع التكرار + طوارئ -2021
# ===========================================================================
async def t4_t5_t6_execution() -> None:
    from app.liquidity_auto import executor, storage
    from app.liquidity_auto.sieve_engine import SignalCandidate

    print("\n[T4] التنفيذ الجاف — الخطوات الثماني بمعاملات حرفية (قبول §3)")
    maker = await _make_session()
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = storage.LiqAutoAccount(
            name="verify", api_key_enc="x", api_secret_enc="y",
            api_key_masked="a8f3••••91cd", enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=2.0,
            max_open_positions=15, auto_bump_min_notional=True,
            leverage_mode="MAX", custom_leverage=None,
        )
        session.add(account)
        await session.commit()

        client = MockBinanceFuturesClient(
            live_price=100.0, balance_available=500.0, max_leverage=50,
        )
        cand = SignalCandidate(
            source="sieve_long", symbol="ALPHAUSDT", side="LONG",
            signal_price=100.0, signal_time_ms=1_700_000_200_000,
            tp_pct=15.0, sl_pct=7.0, signal_label="G-S1 غربال",
        )
        res = await executor.execute_signal(cand, session, client, account, cfg)
        check("التنفيذ اكتمل بحالة open", res["status"] == "open", f"status={res['status']}")

        # --- خطوة 5: CROSSED + MAX leverage ---
        margin_calls = [c for c in client.calls if c["method"] == "marginType"]
        check("marginType=CROSSED أُرسل", len(margin_calls) == 1 and
              margin_calls[0].get("marginType") == "CROSSED")
        lev_calls = [c for c in client.calls if c["method"] == "leverage"]
        check("leverage=MAX (50x من الشريحة الأولى)", len(lev_calls) == 1 and
              lev_calls[0].get("leverage") == 50, str(lev_calls))

        # --- خطوة 6: الكمية من $1 × 50x = $50 notional ---
        entry_calls = [c for c in client.calls if c["method"] == "order.MARKET"]
        check("أمر MARKET واحد للدخول", len(entry_calls) == 1)
        if entry_calls:
            qty = entry_calls[0]["quantity"]
            # $50 / $100 = 0.5 → على step 0.001
            check("كمية الدخول = هامش$1 × 50 رافعة ÷ السعر",
                  float(qty) == 0.5, f"qty={qty} (المتوقع 0.5)")

        # --- خطوة 8: TP/SL عبر Algo Order API (ترحيل ALGO-V1 -4120) ---
        tp_calls = [c for c in client.calls if c["method"] == "algoOrder.TAKE_PROFIT_MARKET"]
        sl_calls = [c for c in client.calls if c["method"] == "algoOrder.STOP_MARKET"]
        check("أمر TAKE_PROFIT_MARKET واحد عبر /fapi/v1/algoOrder", len(tp_calls) == 1)
        check("أمر STOP_MARKET واحد عبر /fapi/v1/algoOrder", len(sl_calls) == 1)
        if tp_calls and sl_calls:
            tp = tp_calls[0]
            sl = sl_calls[0]
            check("algoType=CONDITIONAL في TP وSL",
                  tp.get("algoType") == "CONDITIONAL" and sl.get("algoType") == "CONDITIONAL")
            check("closePosition=true في TP وSL",
                  tp.get("closePosition") == "true" and sl.get("closePosition") == "true")
            check("workingType=MARK_PRICE في TP وSL",
                  tp.get("workingType") == "MARK_PRICE" and sl.get("workingType") == "MARK_PRICE")
            check("priceProtect=TRUE في TP وSL",
                  tp.get("priceProtect") == "TRUE" and sl.get("priceProtect") == "TRUE")
            check("TP على حركة السعر +15% بtriggerPrice (وليس بالرافعة)",
                  Decimal(tp["triggerPrice"]) == Decimal("115.00"), tp["triggerPrice"])
            check("SL على حركة السعر -7% بtriggerPrice (وليس بالرافعة)",
                  Decimal(sl["triggerPrice"]) == Decimal("93.00"), sl["triggerPrice"])
            check("side=SELL للخروج من LONG",
                  tp.get("side") == "SELL" and sl.get("side") == "SELL")
            check("لا stopPrice ولا quantity ولا reduceOnly في مسار Algo (قاعدة -1106)",
                  "stopPrice" not in tp and "quantity" not in tp and "reduceOnly" not in tp and
                  "stopPrice" not in sl and "quantity" not in sl and "reduceOnly" not in sl)

        # الصفقة في القاعدة بكل الحقول
        trade = await storage.find_trade_by_dedup(session, cand.dedup_key)
        check("الصفقة محفوظة open بfill_price وleverage",
              trade is not None and trade.status == "open" and
              trade.fill_price == 100.0 and trade.leverage_used == 50,
              f"fill={getattr(trade, 'fill_price', None)} lev={getattr(trade, 'leverage_used', None)}")
        check("algoId مخزّن في tp_order_id وsl_order_id (ترحيل ALGO-V1)",
              trade is not None and bool(trade.tp_order_id) and bool(trade.sl_order_id),
              f"tp={getattr(trade, 'tp_order_id', None)} sl={getattr(trade, 'sl_order_id', None)}")

    # ---------------- T5: منع التكرار ----------------
    print("\n[T5] منع التكرار dedup_key — نفس الإشارة لا تُنفذ مرتين")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        client = MockBinanceFuturesClient(live_price=100.0)
        cand_dup = SignalCandidate(
            source="sieve_long", symbol="ALPHAUSDT", side="LONG",
            signal_price=100.0, signal_time_ms=1_700_000_200_000,  # نفس الوقت!
            tp_pct=15.0, sl_pct=7.0,
        )
        res_dup = await executor.execute_signal(cand_dup, session, client, account, cfg)
        check("الإشارة المكررة رُفضت skipped_duplicate",
              res_dup["status"] == "skipped_duplicate", f"status={res_dup['status']}")
        dup_market = [c for c in client.calls if c["method"] == "order.MARKET"]
        check("لا أمر سوق للإشارة المكررة", len(dup_market) == 0)

    # ---------------- T6: طوارئ -2021 ----------------
    print("\n[T6] طوارئ -2021 — فشل STOP_MARKET ⇐ إغلاق MARKET عكسي فوري")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        client = MockBinanceFuturesClient(live_price=100.0, fail_sl_with=-2021)
        cand3 = SignalCandidate(
            source="sieve_long", symbol="GAMMAUSDT", side="LONG",
            signal_price=100.0, signal_time_ms=1_700_000_300_000,
            tp_pct=15.0, sl_pct=7.0,
        )
        res3 = await executor.execute_signal(cand3, session, client, account, cfg)
        close_calls = [c for c in client.calls if c["method"] == "order.MARKET.close"]
        check("إغلاق طوارئ MARKET عكسي أُرسل", len(close_calls) == 1, str(close_calls))
        check("reduceOnly=true في أمر الطوارئ",
              close_calls and close_calls[0].get("reduceOnly") == "true")
        check("الصفقة أُغلقت (لا مركز بلا وقف أبداً)",
              res3["status"] == "closed_manual", f"status={res3['status']}")


def _select_first_account():
    from sqlalchemy import select

    from app.liquidity_auto import storage

    return select(storage.LiqAutoAccount).order_by(storage.LiqAutoAccount.id)


async def _select_first_account_row(session):
    res = await session.execute(_select_first_account())
    return res.scalars().first()


# ===========================================================================
# T7 — التخزين والتشفير
# ===========================================================================
async def t7_storage_crypto() -> None:
    from app.liquidity_auto import storage
    from app.liquidity_auto.crypto import decrypt_pair, encrypt_pair, mask_key

    print("\n[T7] التخزين المستقل + تشفير Fernet + القناع a8f3••••91cd")
    key_enc, sec_enc = encrypt_pair("a8f3testkey91cd", "supersecret123456")
    check("التشفير ينتج نصاً مشفراً غير المفتاح الأصلي",
          key_enc != "a8f3testkey91cd" and len(key_enc) > 40)
    k, s = decrypt_pair(key_enc, sec_enc)
    check("فك التشفير يعيد المفتاحين حرفياً",
          k == "a8f3testkey91cd" and s == "supersecret123456")
    masked = mask_key("a8f3testkey91cd")
    check("القناع بصيغة a8f3••••91cd", masked == "a8f3••••91cd", masked)

    maker = await _make_session()
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        check("صف الإعدادات الافتراضي مطابق للوثيقة",
              cfg.long_tp_pct == 15.0 and cfg.long_sl_pct == 7.0 and
              cfg.long_min_vol_ratio == 1.5 and cfg.long_max_vol_ratio == 2.5 and
              cfg.long_min_candle_usd_vol == 500000.0 and
              cfg.long_min_launch_ext_pct == 4.0 and
              cfg.long_max_launch_ext_pct == 65.0 and
              cfg.short_tp_pct == 10.0 and cfg.short_sl_pct == 6.0 and
              cfg.short_min_vol_ratio == 2.5 and
              cfg.short_min_launch_ext_pct == 8.0 and
              cfg.retest_timeframe == "1h" and
              cfg.retest_scan_interval_min == 15 and
              cfg.retest_golden_only is True and
              cfg.retest_tp_pct == 15.0 and cfg.retest_sl_pct == 7.0)
        check("القاعدة المستقلة في ملف مستقل تماماً",
              "liq_auto_verify_" in str(storage.DB_PATH), str(storage.DB_PATH))

        # قيد UNIQUE على dedup_key
        import sqlalchemy.exc as sa_exc

        dup = storage.LiqAutoTrade(
            account_id=None, source="sieve_long",
            dedup_key="sieve_long:TESTUSDT:LONG:123", symbol="TESTUSDT",
            side="LONG", status="open", signal_time_ms=123,
        )
        session.add(dup)
        await session.commit()
        dup2 = storage.LiqAutoTrade(
            account_id=None, source="sieve_long",
            dedup_key="sieve_long:TESTUSDT:LONG:123", symbol="TESTUSDT",
            side="LONG", status="open", signal_time_ms=123,
        )
        session.add(dup2)
        try:
            await session.commit()
            check("قيد UNIQUE على dedup_key يُفرض", False, "قبل التكرار!")
        except sa_exc.IntegrityError:
            check("قيد UNIQUE على dedup_key يُفرض (إعادة التشغيل لا تكرر صفقة)", True)
            await session.rollback()


# ===========================================================================
# T8 — العزل واللاإكسار
# ===========================================================================
async def t8_isolation() -> None:
    print("\n[T8] العزل واللاإكسار — راوتر مستقل + بادئة صحيحة + استيراد آمن")
    from app.liquidity_auto import router as liq_router

    paths = {getattr(r, "path", "") for r in liq_router.router.routes}
    expected = {
        "/api/v1/liquidity-auto/status",
        "/api/v1/liquidity-auto/engine/{action}",
        "/api/v1/liquidity-auto/accounts",
        "/api/v1/liquidity-auto/accounts/{account_id}",
        "/api/v1/liquidity-auto/accounts/{account_id}/test",
        "/api/v1/liquidity-auto/config",
        "/api/v1/liquidity-auto/trades",
        "/api/v1/liquidity-auto/positions/live",
        "/api/v1/liquidity-auto/trades/{trade_id}/close",
        "/api/v1/liquidity-auto/trades/close-all",
        "/api/v1/liquidity-auto/retest/snapshot",
        "/api/v1/liquidity-auto/retest/scan-now",
    }
    missing = expected - paths
    check("كل نقاط الباب الخامس مسجلة تحت /api/v1/liquidity-auto/*",
          not missing, f"ناقص: {missing}" if missing else f"{len(expected)} نقطة")

    # لا نقطة خارج البادئة
    outside = [p for p in paths if not p.startswith("/api/v1/liquidity-auto")]
    check("لا نقطة واحدة خارج البادئة المعزولة", not outside, str(outside))

    # الوحدة لا تستورد أي شيء من محركات R70 القديمة (عزل استيرادي)
    import app.liquidity_auto.router as lr
    import app.liquidity_auto.worker as lw
    forbidden = [m for m in sys.modules
                 if m.startswith("app.") and not m.startswith("app.liquidity_auto")
                 and m not in ("app", "app.envelope", "app.config")
                 and any(m == f"app.{p}" or m.startswith(f"app.{p}.")
                         for p in ("routers", "services", "models", "engines",
                                   "exchanges", "backtest", "tasks", "schemas"))]
    check("صفر استيراد من كود المحركات القديمة (فيما عدا envelope/config للعقد)",
          not forbidden, f"مستورد: {forbidden}"[:200])


# ===========================================================================
# T9 — منطق 💎 الامتياز + الإلغاء عند كسر 0.75
# ===========================================================================
def t9_golden_logic() -> None:
    from app.liquidity_auto.retest_engine import run_retest_scan

    print("\n[T9] منطق 💎 امتياز الانفجار + إلغاء كسر 0.75 + درجة score")
    # سيولة أولية موجودة (vol_ratio 2.0) + قاع فوق 0.85 ⇐ 💎
    candles = make_candles(launch=1.0, vol_ratio_breakout=2.0, retest_gain=0.015)
    pats = run_retest_scan(candles, launch_line=1.0, vol_ratio_hint=2.0, tf="1h")
    rebreak = [p for p in pats if p.entry_price is not None]
    check("has_initial_liquidity True (مضاعف 2.0 ≥ 1.4)",
          rebreak and rebreak[0].has_initial_liquidity is True)
    check("held_fibo_floor True (قاع 1.015 ≥ 0.85)",
          rebreak and rebreak[0].held_fibo_floor is True)
    check("is_golden_explosion True 💎",
          rebreak and rebreak[0].is_golden_explosion is True)
    check("score ضمن [65..100] لrebreak",
          rebreak and 65 <= rebreak[0].score() <= 100, str(rebreak[0].score() if rebreak else None))

    # سيولة أولية ضعيفة (0.9) ⇐ ليس ذهبياً
    candles_weak = make_candles(launch=1.0, vol_ratio_breakout=0.9, retest_gain=0.015)
    pats_weak = run_retest_scan(candles_weak, launch_line=1.0, vol_ratio_hint=0.9, tf="1h")
    rb_weak = [p for p in pats_weak if p.entry_price is not None]
    check("سيولة أولية 0.9 ⇐ is_golden_explosion False",
          rb_weak and rb_weak[0].is_golden_explosion is False)

    # كسر خط 0.75 أثناء إعادة الاختبار ⇐ إلغاء النمط
    candles_cancel = make_candles(launch=1.0, vol_ratio_breakout=2.0,
                                  retest_gain=-0.30)   # قاع 0.70 < 0.75
    pats_cancel = run_retest_scan(candles_cancel, launch_line=1.0, vol_ratio_hint=2.0, tf="1h")
    cancelled = [p for p in pats_cancel if p.cancelled]
    no_entry = not any(p.entry_price is not None for p in pats_cancel)
    check("كسر 0.75 ⇐ إلغاء النمط بلا دخول أبداً",
          cancelled and no_entry,
          f"ملغاة={len(cancelled)} دخول={sum(1 for p in pats_cancel if p.entry_price)}")


# ===========================================================================
# T10 — معادلات حسم المحاكاة (الباب 10.1 حرفياً)
# ===========================================================================
def t10_resolve_outcomes() -> None:
    from app.liquidity_auto.sieve_engine import resolve_long_outcome, resolve_short_outcome

    print("\n[T10] معادلات حسم المحاكاة — resolveOutcome/resolveShortOutcome حرفياً")
    check("LONG: هدف فقط ⇐ hit_tp",
          resolve_long_outcome(16, -3, 16, -3, 15, 7, 12) == "hit_tp")
    check("LONG: وقف فقط ⇐ hit_sl",
          resolve_long_outcome(10, -8, 10, -8, 15, 7, -5) == "hit_sl")
    check("LONG: تلامس مع clean_run للهدف ⇐ hit_tp",
          resolve_long_outcome(15.5, -7.5, 15.2, -3, 15, 7, 12) == "hit_tp")
    check("LONG: تلامس مع dd قبل القمة ⇐ hit_sl",
          resolve_long_outcome(15.5, -7.5, 14, -7.2, 15, 7, 10) == "hit_sl")
    check("LONG: بلا هدف ولا وقف ⇐ open",
          resolve_long_outcome(10, -3, 10, -3, 15, 7, 5) == "open")
    check("SHORT: هبوط للهدف ⇐ hit_tp",
          resolve_short_outcome(3, -11, 3, -11, 10, 6, -8) == "hit_tp")
    check("SHORT: صعود ضد الشورت ⇐ hit_sl",
          resolve_short_outcome(6.5, -5, 6.2, -5, 10, 6, 4) == "hit_sl")
    check("SHORT: تلامس مع clean_run ضد الشورت ⇐ hit_sl",
          resolve_short_outcome(6.5, -10.5, 6.1, -9, 10, 6, 5) == "hit_sl")


# ===========================================================================
# T11 — مخطط الطلبات والقوالب الجاهزة
# ===========================================================================
def t11_schemas() -> None:
    from app.liquidity_auto.schemas import SIEVE_PRESETS, ConfigUpdateRequest

    print("\n[T11] مخطط الطلبات — القوالب الجاهزة + التحقق من المدى")
    p1 = SIEVE_PRESETS["sieve_15_7"]
    check("قالب 🏆 sieve_15_7 حرفي",
          p1["long_tp_pct"] == 15 and p1["long_sl_pct"] == 7 and
          p1["long_min_vol_ratio"] == 1.5 and p1["long_max_vol_ratio"] == 2.5 and
          p1["long_min_launch_ext_pct"] == 4 and p1["long_max_launch_ext_pct"] == 65 and
          p1["long_gate_filter"] == "all")
    p2 = SIEVE_PRESETS["sieve_20_10"]
    check("قالب 🎯 sieve_20_10 حرفي",
          p2["long_tp_pct"] == 20 and p2["long_sl_pct"] == 10 and
          p2["long_min_vol_ratio"] == 1.3 and p2["long_max_vol_ratio"] == 6.5 and
          p2["long_min_launch_ext_pct"] == 2 and p2["long_max_launch_ext_pct"] == 35)
    p3 = SIEVE_PRESETS["sieve_10_5"]
    check("قالب ⚡ sieve_10_5 حرفي (بوابة trend)",
          p3["long_tp_pct"] == 10 and p3["long_sl_pct"] == 5 and
          p3["long_gate_filter"] == "trend")

    try:
        ConfigUpdateRequest(long_gate_filter="bogus")
        check("gate_filter غير الصالح يُرفض", False)
    except Exception:
        check("gate_filter غير الصالح يُرفض", True)
    try:
        ConfigUpdateRequest(retest_timeframes=["4h"])
        check("retest_timeframes غير الصالح يُرفض", False)
    except Exception:
        check("retest_timeframes غير الصالح يُرفض", True)
    ok = ConfigUpdateRequest(retest_timeframes=["15m", "1h"])
    check("retest_timeframes=[15m,1h] مقبول (تشغيل الفريمين معاً)",
          sorted(ok.retest_timeframes) == ["15m", "1h"])


# ===========================================================================
# T12 — فرز الغربال (شروط الباب 2.1/2.2 حرفياً)
# ===========================================================================
def t12_sieve_filters() -> None:
    from app.liquidity_auto.sieve_engine import (
        candle_usd_vol,
        evaluate_sieve_long,
        evaluate_sieve_short,
        is_stable,
        is_tokenized_stock,
        launch_ext_pct,
    )

    print("\n[T12] فرز الغربال — شروط LONG/SHORT حرفياً من البابين 2.1/2.2")
    cfg = _FakeCfg()

    # مستقرة وأسهم
    check("USDCUSDT مستقرة", is_stable("USDCUSDT"))
    check("PAXGUSDT مستقرة (ذهب مرجعي)", is_stable("PAXGUSDT"))
    check("BTCUSDT ليست مستقرة", not is_stable("BTCUSDT"))
    check("AAPLBUSDT سهم مرمّز", is_tokenized_stock("AAPLBUSDT"))
    check("BNBUSDT ليست سهماً (استثناء حرفي)", not is_tokenized_stock("BNBUSDT"))

    # غربال LONG — إشارة مؤهلة كاملة
    good = _gs1_row(signal_price=1.10, launch_line=1.00, volume=1_000_000,
                    vol_ratio=2.0)
    cand = evaluate_sieve_long(good, cfg)
    check("إشارة كاملة الشروط تجتاز غربال LONG", cand is not None)
    check("launch_ext_pct = 10%", launch_ext_pct(good) == 10.0)
    check("candle_usd_vol = 1.1M$", candle_usd_vol(good) == 1_100_000.0)

    # فريم خاطئ
    bad_tf = _gs1_row(timeframe="1h")
    check("فريم مخالف يُرفض (timeframe_mismatch)",
          evaluate_sieve_long(bad_tf, cfg) is None)
    # نوع إشارة خاطئ
    bad_sig = _gs1_row(signal="S2")
    check("نوع إشارة مخالف يُرفض", evaluate_sieve_long(bad_sig, cfg) is None)
    # حجم دولار منخفض
    bad_vol = _gs1_row(volume=100_000)
    check("سيولة شمعة < 500K$ تُرفض", evaluate_sieve_long(bad_vol, cfg) is None)
    # مضاعف خارج النطاق
    bad_vr = _gs1_row(vol_ratio=3.0)
    check("vol_ratio 3.0 خارج [1.5..2.5] يُرفض", evaluate_sieve_long(bad_vr, cfg) is None)
    # تمدد خارج النطاق
    bad_ext = _gs1_row(signal_price=1.80)   # 80% > 65%
    check("تمدد 80% خارج [4..65] يُرفض", evaluate_sieve_long(bad_ext, cfg) is None)
    bad_ext2 = _gs1_row(signal_price=1.02)  # 2% < 4%
    check("تمدد 2% تحت 4% يُرفض", evaluate_sieve_long(bad_ext2, cfg) is None)
    # بوابة struct مطلوبة وهيكل سليم ✗
    cfg_gate = _FakeCfg()
    cfg_gate.long_gate_filter = "struct"
    check("بوابة struct مع هيكل مكسور تُرفض",
          evaluate_sieve_long(good, cfg_gate) is None)
    good_struct = _gs1_row(structure_ok=True)
    check("بوابة struct مع هيكل سليم تجتاز",
          evaluate_sieve_long(good_struct, cfg_gate) is not None)

    # غربال SHORT — إشارة فاسدة (هيكل مكسور + vol 2.5 + تمدد 8%+)
    cfg_short_only = _FakeCfg()
    short_row = _gs1_row(signal_price=1.10, launch_line=1.00, vol_ratio=2.6,
                         structure_ok=False)
    short_cand = evaluate_sieve_short(short_row, cfg_short_only)
    check("إشارة فاسدة (هيكل مكسور + 2.6x + 10%) تجتاز غربال SHORT",
          short_cand is not None and short_cand.side == "SHORT")
    check("TP/SL الشورت على السعر: 10%/6%",
          short_cand and short_cand.tp_pct == 10.0 and short_cand.sl_pct == 6.0)
    short_struct_ok = _gs1_row(structure_ok=True, vol_ratio=2.6)
    check("هيكل سليم يُرفض من الشورت (require_no_struct)",
          evaluate_sieve_short(short_struct_ok, cfg_short_only) is None)
    short_low_vr = _gs1_row(vol_ratio=2.0, structure_ok=False)
    check("vol_ratio 2.0 < 2.5 يُرفض من الشورت",
          evaluate_sieve_short(short_low_vr, cfg_short_only) is None)


# ===========================================================================
# T13 — ✅ ترحيل ALGO-V1: Algo Order API (إصلاح -4120) + BOOT-STATUS-V1
# ===========================================================================
async def t13_algo_migration() -> None:
    from app.liquidity_auto import storage
    from app.liquidity_auto.binance_futures_client import (
        BinanceFuturesClient,
        BinanceFuturesError,
    )

    print("\n[T13] ترحيل ALGO-V1 — Algo Order API (إصلاح -4120) + إصلاح إقلاع العامل")

    # ---- 13.1 الواجهة الذكية على العميل الحقيقي (بلا شبكة — اعتراض _signed) ----
    calls: List[Dict[str, Any]] = []

    class _NewGenProbe(BinanceFuturesClient):
        """محاكاة جيل Testnet الجديد: algoOrder يقبل ويعيد algoId."""

        def __init__(self):
            super().__init__("k", "s", "testnet")

        async def _signed(self, method, path, params=None):
            params = dict(params or {})
            calls.append({"method": method, "path": path, **params})
            if path == "/fapi/v1/algoOrder" and method == "POST":
                return {"algoId": 900001, "status": "NEW"}
            if path == "/fapi/v1/openAlgoOrders":
                return [{"algoId": 900001, "symbol": "BTCUSDT", "status": "NEW"}]
            if path == "/fapi/v1/order" and method == "GET":
                return {"orderId": params.get("orderId"), "status": "NEW"}
            return {}

    c = _NewGenProbe()
    res = await c.place_close_position_order("BTCUSDT", "SELL", "STOP_MARKET", "9300.00")
    algo_posts = [x for x in calls if x["path"] == "/fapi/v1/algoOrder" and x["method"] == "POST"]
    check("الجيل الجديد: POST /fapi/v1/algoOrder (لا /fapi/v1/order إطلاقاً)",
          len(algo_posts) == 1 and not any(
              x["path"] == "/fapi/v1/order" and x["method"] == "POST" for x in calls))
    check("معاملات Algo الحرفية: algoType=CONDITIONAL + triggerPrice + closePosition",
          algo_posts and algo_posts[0].get("algoType") == "CONDITIONAL" and
          algo_posts[0].get("triggerPrice") == "9300.00" and
          algo_posts[0].get("closePosition") == "true" and
          algo_posts[0].get("workingType") == "MARK_PRICE" and
          algo_posts[0].get("priceProtect") == "TRUE", str(algo_posts[:1]))
    check("extract_close_order_id يستخرج algoId من رد الجيل الجديد",
          BinanceFuturesClient.extract_close_order_id(res) == 900001)
    check("extract_close_order_id يتعامل مع data.algoId وorderId",
          BinanceFuturesClient.extract_close_order_id({"data": {"algoId": 77}}) == 77 and
          BinanceFuturesClient.extract_close_order_id({"orderId": 55}) == 55)
    check("close_order_state: عضو openAlgoOrders ⇐ open",
          await c.close_order_state("BTCUSDT", 900001) == "open")
    check("close_order_state: غائب عن openAlgoOrders ⇐ gone",
          await c.close_order_state("BTCUSDT", 424242) == "gone")
    check("كاش الجيل: _algo_api_available=True بعد نجاح Algo",
          c._algo_api_available is True)
    del calls[:]  # صفّر السجل
    await c.cancel_close_order("BTCUSDT", 900001)
    check("إلغاء ذكي في الجيل الجديد: DELETE /fapi/v1/algoOrder بalgoId",
          any(x["path"] == "/fapi/v1/algoOrder" and x["method"] == "DELETE" and
              int(x.get("algoId", 0)) == 900001 for x in calls) and not any(
              x["path"] == "/fapi/v1/order" and x["method"] == "DELETE" for x in calls))

    # ---- 13.2 جيل أقدم (كالإنتاج الحي): تراجع تلقائي للمسار القديم ----
    legacy_calls: List[Dict[str, Any]] = []

    class _OldGenProbe(BinanceFuturesClient):
        """محاكاة جيل بلا نقطة Algo (404/-5000) — كالإنتاج الحي."""

        def __init__(self):
            super().__init__("k", "s", "testnet")

        async def _signed(self, method, path, params=None):
            params = dict(params or {})
            legacy_calls.append({"method": method, "path": path, **params})
            if path.startswith("/fapi/v1/algoOrder") or path == "/fapi/v1/openAlgoOrders":
                raise BinanceFuturesError(404, -5000,
                                          "Path is invalid")
            if path == "/fapi/v1/order" and method == "POST":
                return {"orderId": 7001, "status": "NEW"}
            if path == "/fapi/v1/order" and method == "GET":
                return {"orderId": params.get("orderId"), "status": "NEW"}
            return {}

    c2 = _OldGenProbe()
    res2 = await c2.place_close_position_order("BTCUSDT", "SELL", "STOP_MARKET", "9300.00")
    legacy_post = [x for x in legacy_calls if x["path"] == "/fapi/v1/order" and x["method"] == "POST"]
    check("الجيل الأقدم: تراجع تلقائي للمسار القديم POST /fapi/v1/order",
          len(legacy_post) == 1 and BinanceFuturesClient.extract_close_order_id(res2) == 7001)
    check("المسار القديم بمعاملاته الحرفية (stopPrice + priceProtect=true)",
          legacy_post and legacy_post[0].get("stopPrice") == "9300.00" and
          legacy_post[0].get("priceProtect") == "true" and
          "triggerPrice" not in legacy_post[0] and "algoType" not in legacy_post[0])
    check("كاش الجيل: _algo_api_available=False بعد 404 (لا إعادة محاولة)",
          c2._algo_api_available is False)
    del legacy_calls[:]
    await c2.place_close_position_order("BTCUSDT", "SELL", "STOP_MARKET", "9300.00")
    algo_attempts = [x for x in legacy_calls if "algoOrder" in x["path"]]
    check("بعد اكتشاف الجيل القديم: صفر محاولات Algo في النداءات التالية",
          len(algo_attempts) == 0 and len(
              [x for x in legacy_calls if x["path"] == "/fapi/v1/order" and x["method"] == "POST"
               ]) == 1)
    await c2.cancel_close_order("BTCUSDT", 7001)
    check("إلغاء ذكي في الجيل الأقدم: DELETE /fapi/v1/order بorderId",
          any(x["path"] == "/fapi/v1/order" and x["method"] == "DELETE" and
              int(x.get("orderId", 0)) == 7001 for x in legacy_calls))
    check("close_order_state في الجيل الأقدم: NEW ⇐ open عبر get_order",
          await c2.close_order_state("BTCUSDT", 7001) == "open")

    # ---- 13.3 خطأ أعمال حقيقي يُرفع ولا يُبلع (شفافية كاملة) ----
    class _BizErrorProbe(BinanceFuturesClient):
        def __init__(self):
            super().__init__("k", "s", "testnet")

        async def _signed(self, method, path, params=None):
            raise BinanceFuturesError(400, -4509,
                                      "TIF GTE can only be used with open positions")

    c3 = _BizErrorProbe()
    try:
        await c3.place_close_position_order("BTCUSDT", "SELL", "STOP_MARKET", "9300.00")
        check("-4509 (يتطلب مركزاً) يُرفع كما هو — لا تراجع خاطئ", False, "لم يُرفع!")
    except BinanceFuturesError as exc:
        check("-4509 (يتطلب مركزاً) يُرفع كما هو — لا تراجع خاطئ",
              exc.code == -4509, f"code={exc.code}")

    # ---- 13.4 تسوية المطابق (reconciler) عبر close_order_state ----
    from app.liquidity_auto import reconciler

    class _SettleClient(MockBinanceFuturesClient):
        """عميل تسوية قابل للضبط: حالات TP/SL + تصفية + أرباح محققة."""

        def __init__(self, tp_open=True, sl_open=True, force_rows=None, realized="0.72"):
            super().__init__(live_price=100.0)
            self._tp_open = tp_open
            self._sl_open = sl_open
            self._force_rows = force_rows or []
            self._realized = realized
            self.cancelled: List[int] = []

        async def close_order_state(self, symbol, order_or_algo_id):
            oid = int(order_or_algo_id)
            if oid == 111:
                return "open" if self._tp_open else "gone"
            if oid == 222:
                return "open" if self._sl_open else "gone"
            return "unknown"

        async def cancel_close_order(self, symbol, order_or_algo_id):
            self.cancelled.append(int(order_or_algo_id))
            return {"algoId": int(order_or_algo_id), "status": "CANCELED"}

        async def force_orders(self, symbol=None):
            return self._force_rows

        async def user_trades(self, symbol, start_time_ms=None, limit=1000):
            return [{"price": "100.0", "realizedPnl": self._realized,
                     "commission": "0.02", "buyer": False}]

    async def _mk_trade(tp_id=111, sl_id=222):
        return storage.LiqAutoTrade(
            account_id=1, source="sieve_long",
            dedup_key=f"settle:{tp_id}:{sl_id}:{storage.now_ms()}",
            symbol="TESTUSDT", side="LONG", status="open",
            fill_price=100.0, quantity=0.5, leverage_used=50,
            tp_order_id=tp_id, sl_order_id=sl_id,
            entry_time_ms=storage.now_ms() - 60_000,
        )

    maker = await _make_session()
    async with maker() as session:
        # أ) TP فعّل وSL ما زال مفتوحاً ⇐ hit_tp + إلغاء SL الناجي
        t = await _mk_trade()
        session.add(t)
        await session.commit()
        cl1 = _SettleClient(tp_open=False, sl_open=True)
        await reconciler._settle_closed_trade(session, cl1, t)
        check("التسوية أ: TP فعّل ⇐ hit_tp", t.status == "hit_tp", t.status)
        check("التسوية أ: SL الناجي أُلغي (إلغاء ذكي)",
              222 in cl1.cancelled, str(cl1.cancelled))
        # ب) SL فعّل وTP ما زال مفتوحاً ⇐ hit_sl + إلغاء TP الناجي
        t2 = await _mk_trade()
        session.add(t2)
        await session.commit()
        cl2 = _SettleClient(tp_open=True, sl_open=False, realized="-0.40")
        await reconciler._settle_closed_trade(session, cl2, t2)
        check("التسوية ب: SL فعّل ⇐ hit_sl", t2.status == "hit_sl", t2.status)
        check("التسوية ب: TP الناجي أُلغي", 111 in cl2.cancelled, str(cl2.cancelled))
        # ج) كلاهما ما زال مفتوحاً (إغلاق يدوي) ⇐ closed_manual + إلغاء الاثنين
        t3 = await _mk_trade()
        session.add(t3)
        await session.commit()
        cl3 = _SettleClient(tp_open=True, sl_open=True, realized="0.00")
        await reconciler._settle_closed_trade(session, cl3, t3)
        check("التسوية ج: إغلاق يدوي ⇐ closed_manual", t3.status == "closed_manual", t3.status)
        check("التسوية ج: الأمران اليتيمان أُلطيا معاً",
              111 in cl3.cancelled and 222 in cl3.cancelled, str(cl3.cancelled))
        # د) اختفى الأمران معاً + ربح موجب ⇐ hit_tp بحسم إشارة الربح
        t4 = await _mk_trade()
        session.add(t4)
        await session.commit()
        await reconciler._settle_closed_trade(
            session, _SettleClient(tp_open=False, sl_open=False, realized="2.50"), t4)
        check("التسوية د: اختفاء الأمرين + ربح موجب ⇐ hit_tp", t4.status == "hit_tp", t4.status)
        # هـ) اختفى الأمران معاً + خسارة ⇐ hit_sl بحسم إشارة الربح
        t5 = await _mk_trade()
        session.add(t5)
        await session.commit()
        await reconciler._settle_closed_trade(
            session, _SettleClient(tp_open=False, sl_open=False, realized="-1.30"), t5)
        check("التسوية هـ: اختفاء الأمرين + خسارة ⇐ hit_sl", t5.status == "hit_sl", t5.status)
        # و) تصفية قسرية (forceOrders بعد الدخول) ⇐ liquidated أولويةً
        t6 = await _mk_trade()
        session.add(t6)
        await session.commit()
        await reconciler._settle_closed_trade(
            session, _SettleClient(tp_open=False, sl_open=False, realized="-5.00",
                                   force_rows=[{"time": storage.now_ms()}]), t6)
        check("التسوية و: تصفية قسرية ⇐ liquidated (أولوية الحسم)",
              t6.status == "liquidated", t6.status)
        # ز) الأرباح المحققة والعمولة تُحفظان نهائياً
        check("التسوية: realized_pnl_usd (صافي بعد العمولة) محفوظ",
              t2.realized_pnl_usd is not None and t2.commission_usd is not None,
              f"pnl={t2.realized_pnl_usd} comm={t2.commission_usd}")
        check("التسوية: exit_time_ms ويُصفَّر uPnL",
              bool(t2.exit_time_ms) and t2.unrealized_pnl_usd == 0.0)

    # ---- 13.5 BOOT-STATUS-V1: مرآة النبض + الاستنتاج العابر للعمال ----
    from app.liquidity_auto.worker import LiquidityAutoWorker
    from app.liquidity_auto.router import _derive_engine_view
    from datetime import datetime, timedelta, timezone as _tz

    w = LiquidityAutoWorker()
    # محاكاة عامل مُقلع فعلاً (started_at يُضبط عند start() الحقيقي)
    from app.liquidity_auto.worker import _utcnow as _w_utcnow
    w.started_at = _w_utcnow()
    w.status["worker_running"] = True
    w.status["balance"] = {"wallet_usdt": 4999.97, "available_usdt": 4998.97,
                           "at_ms": storage.now_ms()}
    mirror = w._status_mirror()
    check("مرآة النبض: بنية worker{running,started_at,pid} كاملة",
          mirror["worker"].get("running") is True and
          mirror["worker"].get("pid") and mirror["worker"].get("started_at"))
    check("مرآة النبض: balance/today/loops موجودة", all(k in mirror for k in ("balance", "today", "loops")))

    now = datetime.now(_tz.utc).replace(tzinfo=None)

    class _FakeCfgRow:
        engine_last_beat_at = now
        engine_started_at = now
        stats_today = mirror

    class _FakeAccountRow:
        last_balance_usdt = 5000.0
        last_available_usdt = 4998.0
        last_sync_at = now

    class _StaleCfgRow:
        engine_last_beat_at = now - timedelta(seconds=600)
        engine_started_at = None
        stats_today = {}

    # عملية غير مالك + نبض طازج ⇐ المحرك يعمل (الحقيقة عبر القاعدة)
    view = _derive_engine_view(_FakeCfgRow(), {"worker_running": False, "started_at": None,
                                               "balance": None, "today": None, "loops": None},
                               _FakeAccountRow())
    check("BOOT-STATUS: عملية غير مالك + نبض طازج ⇐ worker_running=True",
          view["worker_running"] is True)
    check("BOOT-STATUS: الرصيد من أعمدة الحساب (المطابقة كل ~6ث)",
          view["balance"] and view["balance"].get("wallet_usdt") == 5000.0,
          str(view["balance"]))
    check("BOOT-STATUS: started_at من مرآة النبض + pid مكشوف",
          bool(view["started_at"]) and bool(view["worker_pid"]))
    # نبض متقادم + لا ذاكرة ⇐ المحرك متوقف فعلاً
    view2 = _derive_engine_view(_StaleCfgRow(), {"worker_running": False, "started_at": None,
                                                "balance": None, "today": None, "loops": None}, None)
    check("BOOT-STATUS: نبض متقادم ⇐ worker_running=False (لا كذب)",
          view2["worker_running"] is False)
    # العملية المالكة ⇐ الذاكرة أولاً
    view3 = _derive_engine_view(_FakeCfgRow(), {"worker_running": True,
                                                "started_at": "2026-01-01T00:00:00Z",
                                                "balance": {"wallet_usdt": 123.0},
                                                "today": {"date": "x"}, "loops": {}}, None)
    check("BOOT-STATUS: المالك يرى ذاكرته أولاً",
          view3["worker_running"] is True and view3["balance"] == {"wallet_usdt": 123.0})


    # ---- 13.6 حارس ما بعد التقريب POST-ROUND-V1 (MIN_NOTIONAL بعد floor) ----
    # سيناريو حي حرفي: BTCUSDT بهامش $1 × رافعة 125 ⇐ target 125$ →
    # floor(125/47700, 0.001) = 0.002 → 95.4$ < حد 100$ ⇐ يُرفع إلى 0.003 (143.1$)
    from app.liquidity_auto import executor as _executor_mod
    from app.liquidity_auto.sieve_engine import SignalCandidate as _SignalCand

    print("\n[T13.6] حارس MIN_NOTIONAL بعد التقريب — سيناريو BTCUSDT الحي")
    client_btc = MockBinanceFuturesClient(live_price=47700.0, balance_available=500.0,
                                          max_leverage=125, min_notional=100.0,
                                          tick_size="0.10", step_size="0.001")
    client_btc.symbol_filters["BTCUSDT"] = {
        "status": "TRADING", "tick_size": "0.10", "step_size": "0.001",
        "min_qty": "0.001", "min_notional": "100.0",
    }
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        cand_btc = _SignalCand(
            source="sieve_long", symbol="BTCUSDT", side="LONG",
            signal_price=47700.0, signal_time_ms=1_700_000_400_000,
            tp_pct=15.0, sl_pct=7.0,
        )
        res_btc = await _executor_mod.execute_signal(cand_btc, session, client_btc, account, cfg)
        entry_btc = [c for c in client_btc.calls if c["method"] == "order.MARKET"]
        check("BTCUSDT: التنفيذ نجح بعد رفع الكمية (لا رفض -4164)",
              res_btc["status"] == "open", f"status={res_btc['status']}")
        check("BTCUSDT: الكمية رُفعت إلى 0.003 (143.1$ ≥ 100$ بعد floor)",
              entry_btc and entry_btc[0]["quantity"] == "0.003",
              str(entry_btc[:1]))

    # سيناريو الرفض: رمز غالٍ جداً برافعة منخفضة — الرفع يتجاوز سقف +$3
    client_lux = MockBinanceFuturesClient(live_price=47700.0, balance_available=500.0,
                                          max_leverage=2, min_notional=100.0,
                                          tick_size="0.10", step_size="1")
    client_lux.symbol_filters["LUXUSDT"] = {
        "status": "TRADING", "tick_size": "0.10", "step_size": "1",
        "min_qty": "1", "min_notional": "100.0",
    }
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        cand_lux = _SignalCand(
            source="sieve_long", symbol="LUXUSDT", side="LONG",
            signal_price=47700.0, signal_time_ms=1_700_000_500_000,
            tp_pct=15.0, sl_pct=7.0,
        )
        res_lux = await _executor_mod.execute_signal(cand_lux, session, client_lux, account, cfg)
        check("رمز غالٍ برافعة منخفضة: رفض شفاف skipped_min_notional (لا كسر سقف الأمان)",
              res_lux["status"] == "skipped_min_notional", f"status={res_lux['status']}")
        entry_lux = [c for c in client_lux.calls if c["method"] == "order.MARKET"]
        check("رمز غالٍ: صفر أوامر سوق أُرسلت", len(entry_lux) == 0)

    # ---- 13.7 LOCK-WATCH-V1: التعافي الذاتي بعد سباق إعادة التشغيل ----
    import time as _time

    from app.liquidity_auto import worker as _lw_mod

    print("\n[T13.7] LOCK-WATCH-V1 — تعافٍ ذاتي عند تحرر قفل الإقلاع (سباق إعادة التشغيل)")
    # عزل هرمي: لا نداءات داخلية خارجية أثناء اختبار المراقب
    _lw_mod.INTERNAL_API_BASE = "http://127.0.0.1:9"
    _lw_mod.LOCK_WATCH_POLL_SECONDS = 0.2  # تسريع الدورة للبطارية

    class _FlakyGuard:
        """حارس وهمي: يفشل الاستحواذ أولاً (مالك قديم حي) ثم ينجح (مات)."""

        def __init__(self):
            self.fail = True
            self.acquired = False

        def try_acquire(self):
            if self.fail:
                return False
            self.acquired = True
            return True

        def release(self):
            self.acquired = False

    w2 = _lw_mod.LiquidityAutoWorker()
    w2._boot_guard = _FlakyGuard()
    w2._boot_guard_created = True
    ok_start = w2.start()
    check("start مع قفل مشغول: True (دور API فقط) بلا خيط عامل",
          ok_start is True and w2.running is False and w2._thread is None)
    check("مراقب الاستحواذ الذاتي مسلّح (خيط حي)",
          w2._lock_watchdog is not None and w2._lock_watchdog.is_alive())
    # تحرير القفل (مات المالك القديم) — المراقب يقلع المحرك تلقائياً
    w2._boot_guard.fail = False
    recovered = False
    for _ in range(60):  # حتى ~6 ثوانٍ
        await asyncio.sleep(0.1)
        if w2.running and w2._thread is not None and w2._thread.is_alive():
            recovered = True
            break
    check("تحرر القفل ⇐ إقلاع تلقائي للمحرك خلال ثوانٍ (لا موت صامت)",
          recovered, f"running={w2.running}")
    w2.stop()
    check("إيقاف نظيف بعد التعافي الذاتي", w2.running is False)
    check("الحارس الوهمي تحرر عند الإيقاف", w2._boot_guard.acquired is False)

    # ---- 13.8 DEADLOCK-FIX-V1: لا جمود في عدادات اليوم (اكتُشف حياً بـ py-spy) ----
    import threading as _th

    print("\n[T13.8] DEADLOCK-FIX-V1 — عدادات اليوم بلا جمود (اختبار ضغط متزامن)")
    w3 = _lw_mod.LiquidityAutoWorker()

    def _hammer():
        for _ in range(300):
            w3._bump_today("executed")
            w3._bump_today("sieve_long_evaluated")
            w3._bump_today("skipped")

    tA = _th.Thread(target=_hammer, daemon=True)
    tA.start()
    ok_no_deadlock = True
    for _ in range(100):
        acquired = w3._status_lock.acquire(timeout=0.5)  # كان يعلق للأبد قبل الإصلاح
        if not acquired:
            ok_no_deadlock = False
            break
        w3._status_lock.release()
        _time.sleep(0.005)
    tA.join(timeout=10)
    check("_bump_today المتزامن + قراءة الحالة: صفر جمود (كان يتجمد حياً)",
          ok_no_deadlock and not tA.is_alive(),
          f"acquired={ok_no_deadlock} hammer_alive={tA.is_alive()}")
    check("العدادات تراكمت فعلاً (300×3 تراكم)",
          int(w3.status["today"].get("executed", 0)) >= 300,
          str(w3.status["today"]))


# ===========================================================================
# T-LIVE — (اختياري) اختبار اتصال حقيقي بـ Testnet بمفاتيح البيئة
# ===========================================================================
async def t_live_testnet() -> None:
    key = os.environ.get("LIQ_AUTO_TESTNET_KEY", "").strip()
    secret = os.environ.get("LIQ_AUTO_TESTNET_SECRET", "").strip()
    print("\n[LIVE] اختبار اتصال Binance Futures Testnet (اختياري — يتطلب مفاتيح البيئة)")
    if not key or not secret:
        print("  ⏭ متخطى — عرّف LIQ_AUTO_TESTNET_KEY/LIQ_AUTO_TESTNET_SECRET لتشغيله")
        return
    from app.liquidity_auto.binance_futures_client import BinanceFuturesClient

    client = BinanceFuturesClient(key, secret, "testnet")
    try:
        count = await client.futures_symbols_count()
        balance = await client.get_balance()
        check("اتصال Testnet حقيقي ناجح",
              balance.get("wallet_usdt") is not None,
              f"wallet={balance.get('wallet_usdt')} · symbols={count}")
    finally:
        await client.close()


# ===========================================================================
# المشغّل الرئيسي
# ===========================================================================
async def run_all() -> int:
    print("=" * 78)
    print("✅ LIQ-FUTURES-24-7-MASTER — حزمة اختبارات القبول الآلية")
    print("=" * 78)

    db_path = _setup_isolated_db()
    print(f"قاعدة الاختبار المعزولة: {db_path}")

    t1_zero_lookahead()
    await t2_slippage_guard()
    t3_decimal_precision()
    await t4_t5_t6_execution()
    await t7_storage_crypto()
    await t8_isolation()
    t9_golden_logic()
    t10_resolve_outcomes()
    t11_schemas()
    t12_sieve_filters()
    await t13_algo_migration()
    await t_live_testnet()

    print("\n" + "=" * 78)
    print(f"النتيجة: ✅ {_PASS} نجح · ❌ {_FAIL} فشل")
    if _FAIL:
        print("الإخفاقات:")
        for f in _FAILURES:
            print(f"  - {f}")
    print("=" * 78)
    return 1 if _FAIL else 0


def main() -> None:
    # مسار المشروع في sys.path عند التشغيل المباشر
    project_root = Path(__file__).resolve().parents[2]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    sys.exit(asyncio.run(run_all()))


if __name__ == "__main__":
    main()
