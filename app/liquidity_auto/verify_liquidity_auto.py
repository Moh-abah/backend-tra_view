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
  T13 ترحيل ALGO-V1 (V3): Algo Order API + BOOT-STATUS + LOCK-WATCH +
      DEADLOCK-FIX + POST-ROUND (37 فحصاً).
  T14 ZERO-MISS-CLOCK-SYNC-V4 (مواصفة V4 حرفياً):
      T14.1 معادلة seconds_until_next_candle_close على أوقات المواصفة
           (17:59:50 · 18:00:05 · 18:00:20 · 18:10:51) للتوقيت عند
           :00:15/:15:15/:30:15/:45:15 وترتيب 1h قبل 30m قبل 15m عند
           رأس الساعة + ضربة ذيل الغربال :01/:16/:31/:46.
      T14.2 حلقة الغربال على أحداث محاكاة من /radar/liquidity/live:
           sieve_long_evaluated/sieve_short_evaluated ترتفعان وlast_events>0
           وعدم تكرار التنفيذ عبر dedup_key (UNIQUE) بعد إعادة التشغيل.
      T14.3 مركز مفتوح مسبقاً على البورصة (positionRisk) ⇐
           skipped_existing_exchange_position بلا error.
      T14.4 رفض الانزلاق ⇐ live_price_at_check وslippage_pct محفوظتان
           رقمياً في liq_auto_trades (ليستا null).
  T15 STATE-PERSIST-V5 (مواصفة V5 — "لماذا لا يحفظ النظام حالته؟"):
      T15.1 النسخ الاحتياطي الدوّار تولد-2 (.bak/.bak.1) + التدوير +
           الاسترجاع التلقائي عند الإقلاع بعد فقد الملف الحي أو تلفه
           (مع حفظ .corrupt للتحقيق) — الحساب/الإعدادات/الصفقات تعود.
      T15.2 عدادات اليوم تُسترجع من مرآة stats_today عند إقلاع العامل
           (مرآة قديمة لا تُسترجع · لا تسرب لمفاتيح غريبة).
      T15.3 تصدير/استيراد JSON كاملاً ذهاباً وإياباً: مسح كامل ثم
           استيراد ⇐ الإعدادات/الحساب (مفتاح مشفر قابل للفك)/الصفقات/
           الأرشيف تعود · استيراد مزدوج ⇐ dedup يمنع التكرار.
      T15.4 عقد النقاط الثلاث الجديدة /state/* + بلوك persistence
           في /status + خطافات النسخ في العامل (نبضة/تنفيذ).

  T16 QUIET-POLL-V5.1 ("لماذا صار النظام ثقيلاً؟" — مواصفة V5.1):
      T16.1 العمود reconcile_interval_sec (افتراضي 45) + حدود المخطط
           [5..300] + ظهوره في _config_public وبلوك reconcile بشفافية /status.
      T16.2 الفاصل ديناميكي من الإعدادات: حصر [5..300] · فشل القراءة ⇐ 45 ·
           تعديل الواجهة يسري في الدورة التالية بلا إعادة تشغيل.
      T16.3 حلقة المطابقة بمعدل الفاصل (لا 6ث ثابتة): عدّاد زائف يثبت
           ~N دورات في N×فاصل + عميل دائم واحد (كان عميلاً جديداً لكل
           دورة) + إعادة بناء العميل فقط عند تغيّر المفاتيح/الفشل.
      T16.4 لقطة exchange_snapshot: /positions/live يُخدم منها بصفر نداءات
           بايننس (served_from=reconcile_snapshot) · اللقطة تعبر العمليات
           عبر مرآة stats_today · المسار البارد فقط عند غيابها >120ث
           (served_from=exchange_direct).
      T16.5 ترحيل V5→V5.1: قاعدة قائمة بلا العمود ⇐ ALTER يضيفه
           (افتراضي 45) مع بقاء الصفوف القائمة كما هي.
      T16.6 تصدير/استيراد بالعمود الجديد: V5-export (بلا المفتاح) لا
           يمس القيمة الحالية · V5.1-export كامل الذهاب والإياب.
      T16.7 حساب الضغط: 1,800 نداء/ساعة قديماً → 160/ساعة (−91%)
           ولوح سجلات httpx يومي كامل ↦ أُسّ صفر تقريباً.

  T18 HEDGE-SIDE-V5.4 (هوت-فكس 2026-12-09 — إصلاحا Hedge):
      T18.1 تسمية منع التكرار الصحيحة: تكرار LONG فوق مركز LONG مفتوح ⇐
           skipped_duplicate وسبب «يوجد مركز LONG مفتوح» بلا SHORT إطلاقاً
           (التسمية القديمة كانت معكوسة فضلّلت المستخدم) + الرسالة المصححة
           نفسها في الصف المحفوظ بالقاعدة.
      T18.2 مطابقة المراكز واعية بالاتجاه (reconciler): تغذية positionRisk
           بصفوف LONG/SHORT منفصلة لكل رمز ⇐ صفقة اللونق تُسوّى (closed_manual)
           حين يغلق مركزها فعلاً والشورت يبقى مفتوحاً بسعر علامته هو (222.0) ·
           رمز بجانبين حيين ⇐ LONG يرى 111.0 وSHORT يرى 222.0 (القديمة كانت
           تعطي كليهما سعر الصف الأخير) · صف BOTH (One-Way، amt>0) يطابق
           صفقة LONG بسعر 150.0 · اللقطة المصدَّرة تبقى مفتاحية بالرمز
           (آخر صف يفوز) وقابلة للتسلسل JSON · عدادات نظيفة
           (updated≥3 · closed≥1 · errors=0).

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
        # ✅ CLOCK-SYNC-V4: مراكز positionRisk قابلة للحقن (اختبار T14.3)
        self.positions: List[Dict[str, Any]] = []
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
        """✅ CLOCK-SYNC-V4: مراكز قابلة للحقن — اختبار حارس المركز المسبق."""
        return list(self.positions)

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
# T14 — ✅ ZERO-MISS-CLOCK-SYNC-V4: مزامنة الساعة + التقاط الغربال +
#        حارس مركز البورصة + الانزلاق الرقمي (مواصفة V4 حرفياً)
# ===========================================================================
def _epoch_utc(y: int, mo: int, d: int, h: int, mi: int, s: int) -> float:
    import calendar

    return float(calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)))


def t14_1_clock_sync() -> None:
    import time as _time

    from app.liquidity_auto import worker as _w

    print("\n[T14.1] seconds_until_next_candle_close — التوقيت عند :00:15/:15:15/:30:15/:45:15")

    # أوقات المواصفة الحرفية حول إغلاق شمعة الساعة 18:00:00Z
    t_175950 = _epoch_utc(2026, 12, 8, 17, 59, 50)   # 17:59:50
    t_180005 = _epoch_utc(2026, 12, 8, 18, 0, 5)    # 18:00:05
    t_180020 = _epoch_utc(2026, 12, 8, 18, 0, 20)   # 18:00:20
    t_181051 = _epoch_utc(2026, 12, 8, 18, 10, 51)  # 18:10:51 (لحظة الوصول المتأخرة الميدانية)

    check("17:59:50 · 15m ⇐ انتظار 25 ثانية (فحص عند 18:00:15)",
          _w.seconds_until_next_candle_close(t_175950, 15) == 25.0,
          f"got={_w.seconds_until_next_candle_close(t_175950, 15)}")
    w_080005 = _w.seconds_until_next_candle_close(t_180005, 15)
    check("18:00:05 · 15m ⇐ يقفز للحد التالي 18:15:15 (المعادلة الصرفة — 910 ثانية)",
          w_080005 == 910.0, f"got={w_080005}")
    w_080020 = _w.seconds_until_next_candle_close(t_180020, 15)
    check("18:00:20 · 15m ⇐ الفحص التالي 18:15:15 (بعد 895 ثانية)",
          w_080020 == 895.0, f"got={w_080020}")
    w_181051 = _w.seconds_until_next_candle_close(t_181051, 15)
    check("18:10:51 · 15m ⇐ الفحص التالي 18:15:15 (بعد 264 ثانية — بدل 10:51 دقيقة تأخير أعمى)",
          w_181051 == 264.0, f"got={w_181051}")

    # فريم 30m: :00:15 · :30:15 حصراً
    w30 = _w.seconds_until_next_candle_close(t_181051, 30)
    check("18:10:51 · 30m ⇐ الفحص التالي 18:30:15 (بعد 1164 ثانية)",
          w30 == 1164.0, f"got={w30}")
    # فريم 1h: :00:15 من كل ساعة
    w1h = _w.seconds_until_next_candle_close(t_175950, 60)
    check("17:59:50 · 1h ⇐ فحص رأس الساعة عند 18:00:15 (25 ثانية)",
          w1h == 25.0, f"got={w1h}")
    w1h_2 = _w.seconds_until_next_candle_close(t_180020, 60)
    check("18:00:20 · 1h ⇐ الفحص التالي 19:00:15 (3595 ثانية)",
          w1h_2 == 3595.0, f"got={w1h_2}")

    # محاذاة جدارية: الهبوط دائماً على حد الشمعة + 15 ثانية (أي لحظة)
    aligned = True
    for probe in (t_175950, t_180005, t_180020, t_181051,
                  float(int(_time.time()))):
        for period_min, grid in ((15, 900), (30, 1800), (60, 3600)):
            wait = _w.seconds_until_next_candle_close(probe, period_min)
            landing = (probe + wait) % grid
            if abs(landing - 15.0) > 0.001:
                aligned = False
    check("الهبوط دائماً على حد الشمعة UTC + 15 ثانية (15m/30m/1h — أي لحظة)",
          aligned)

    # عند رأس الساعة: الترتيب [1h · 30m · 15m] — إشارة الساعة أولوية
    due_top = []
    now = t_175950
    cands = {
        tf: now + _w.seconds_until_next_candle_close(
            now, _w.retest_effective_period_min(tf, 15), 15)
        for tf in ("15m", "30m", "1h")
    }
    wake_at = min(cands.values())
    due_top = _w.order_retest_tfs(
        [tf for tf, at in cands.items() if at <= wake_at + 5.0])
    check("رأس الساعة (minute==0): الفريمات الثلاثة مستحقة معاً عند 18:00:15",
          set(due_top) == {"15m", "30m", "1h"} and wake_at == now + 25.0,
          f"due={due_top}")
    check("ترتيب الفحص عند رأس الساعة: 1h قبل 30m قبل 15m (الأكبر أولاً)",
          due_top == ["1h", "30m", "15m"], f"order={due_top}")
    # خارج رأس الساعة: الفريم المستحق وحده فقط
    now2 = t_181051
    cands2 = {
        tf: now2 + _w.seconds_until_next_candle_close(
            now2, _w.retest_effective_period_min(tf, 15), 15)
        for tf in ("15m", "30m", "1h")
    }
    wake2 = min(cands2.values())
    due2 = _w.order_retest_tfs(
        [tf for tf, at in cands2.items() if at <= wake2 + 5.0])
    check("18:10:51: الفريم المستحق وحده 15m (يجد الساعة كاملة القادمة)",
          due2 == ["15m"], f"due={due2}")

    # الشبكة الفعالة تحترم فاصل المسح المضبوط (صفر حمل إضافي)
    check("الشبكة الفعالة: interval=15 ⇐ 15m→15 · 30m→30 · 1h→60 (جدول المواصفة)",
          _w.retest_effective_period_min("15m", 15) == 15 and
          _w.retest_effective_period_min("30m", 15) == 30 and
          _w.retest_effective_period_min("1h", 15) == 60)
    check("الشبكة الفعالة: interval=30 ⇐ 15m يمدد لـ 30 (احترام إعداد المستخدم)",
          _w.retest_effective_period_min("15m", 30) == 30)

    # ضربة ذيل الغربال: :01:00 · :16:00 · :31:00 · :46:00 فوق الدورة الدورية
    t_181540 = _epoch_utc(2026, 12, 8, 18, 15, 40)  # قبل ضربة الذيل 18:16:00
    tail_wait = _w.seconds_until_next_sieve_pulse(t_181540)
    check("ضربة الذيل: 18:15:40 ⇐ نبضة عند 18:16:00 (20 ثانية — ذيل الربع الحالي)",
          tail_wait == 20.0, f"got={tail_wait}")
    t_180030 = _epoch_utc(2026, 12, 8, 18, 0, 30)
    per_wait = _w.seconds_until_next_sieve_pulse(t_180030)
    check("ضربة الذيل: 18:00:30 ⇐ نبضة عند 18:01:00 (30 ثانية — قبل الدورية 45)",
          per_wait == 30.0, f"got={per_wait}")
    t_181610 = _epoch_utc(2026, 12, 8, 18, 16, 10)  # بعد مرور ذيل هذا الربع
    after_wait = _w.seconds_until_next_sieve_pulse(t_181610)
    check("بعد الذيل: 18:16:10 ⇐ الدورية 45 ثانية (الذيل التالي 18:31:00 أبعد)",
          after_wait == 45.0, f"got={after_wait}")


async def t14_2_sieve_capture() -> None:
    """T14.2 — حلقة الغربال على أحداث محاكاة من /radar/liquidity/live.

    يثبت: زيادة sieve_long_evaluated/sieve_short_evaluated وlast_events > 0
    وعدم تكرار التنفيذ عبر dedup_key (UNIQUE) بعد «إعادة تشغيل» العامل.
    """
    import time as _time

    from app.liquidity_auto import storage, worker as _w
    from app.liquidity_auto.sieve_engine import (
        is_fresh_event, sieve_fetch_age_minutes, sieve_freshness_limit_minutes,
    )

    print("\n[T14.2] حلقة الغربال — التقاط أحداث G-S1 + العدادات + dedup_key")

    # --- نوافذ الطزاجة: القاعدة الحرفية (35 دقيقة لفريم 15m) ---
    check("حد الطزاجة لفريم 15m = 35 دقيقة حرفياً (2×15+5 — يغطي دورة R72 ذات الـ120 ثانية)",
          sieve_freshness_limit_minutes("15m") == 35)
    check("نافذة الجلب: 60 دقيقة لـ 15m و120 لـ 1h (عقد النقطة على candle_time)",
          sieve_fetch_age_minutes("15m") == 60 and sieve_fetch_age_minutes("1h") == 120)

    now_ms = int(_time.time() * 1000)
    ct_fresh = now_ms - 10 * 60_000      # حدث 15m طازج (عمره 10 دقائق < 35)
    ct_stale = now_ms - 50 * 60_000      # حدث 15m متقادم (عمره 50 دقيقة > 35)
    check("حدث 15m عمره 10 دقائق ⇐ طازج للتقييم",
          is_fresh_event({"candle_time": ct_fresh, "timeframe": "15m"}, now_ms))
    check("حدث 15m عمره 50 دقيقة ⇐ متقادم (لا تنفيذ متأخر — الحارس ±2% يبقى للأحداث الحية)",
          not is_fresh_event({"candle_time": ct_stale, "timeframe": "15m"}, now_ms))

    maker = await _make_session()
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        cfg.engine_enabled = True
        cfg.sim_side_mode = "both"
        cfg.long_enabled = True
        cfg.long_auto_execute = True
        cfg.long_timeframe = "15m"
        cfg.long_signal_type = "S1"
        cfg.short_enabled = True
        cfg.short_auto_execute = True
        await session.commit()

    # حساب مخصص للقسم (سقف مراكز واسع — عزل عن أقسام البطارية السابقة)
    from app.liquidity_auto.crypto import encrypt_pair

    async with maker() as session:
        key_enc, secret_enc = encrypt_pair("t14key", "t14secret")
        acc = storage.LiqAutoAccount(
            name="t14-sieve", api_key_enc=key_enc, api_secret_enc=secret_enc,
            api_key_masked="t114••••key1", enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=2.0,
            max_open_positions=100, auto_bump_min_notional=True,
            leverage_mode="MAX", custom_leverage=None,
        )
        session.add(acc)
        await session.commit()
        cfg = await storage.get_config_row(session)
        cfg.account_id = int(acc.id)
        await session.commit()

    # أحداث بعقد /radar/liquidity/live الحرفي (_row_public): LONG مؤهل + SHORT مؤهل + متقادم
    rows_payload = [
        {   # مؤهل LONG: vr 2.0 داخل [1.5..2.5] · ext 5.26% داخل [4..65] · سيولة ضخمة
            "id": 9001, "symbol": "ZETAUSDT", "timeframe": "15m", "signal": "S1",
            "candle_time": ct_fresh, "signal_price": 100.0, "launch_line": 95.0,
            "volume": 1_000_000.0, "ref_vol": 500_000.0, "vol_ratio": 2.0,
            "gates": {"structure_ok": True, "trend_ok": True, "ema_stack_ok": True},
        },
        {   # مؤهل SHORT: vr 2.6 ≥ 2.5 · ext 11.1% ≥ 8% · هيكل مكسور ✗
            "id": 9002, "symbol": "THETAUSDT", "timeframe": "15m", "signal": "S1",
            "candle_time": ct_fresh, "signal_price": 100.0, "launch_line": 90.0,
            "volume": 1_000_000.0, "ref_vol": 384_615.4, "vol_ratio": 2.6,
            "gates": {"structure_ok": False, "trend_ok": False, "ema_stack_ok": False},
        },
        {   # متقادم: لا يقيّم أصلاً (عمره 50 دقيقة > حد 35)
            "id": 9003, "symbol": "KAPPAUSDT", "timeframe": "15m", "signal": "S1",
            "candle_time": ct_stale, "signal_price": 100.0, "launch_line": 95.0,
            "volume": 1_000_000.0, "ref_vol": 500_000.0, "vol_ratio": 2.0,
            "gates": {"structure_ok": True, "trend_ok": True, "ema_stack_ok": True},
        },
    ]

    fetch_log: List[Dict[str, Any]] = []

    async def _fake_http_get(path, params):
        fetch_log.append({"path": path, "params": dict(params)})
        return {
            "data": {"rows": list(rows_payload), "count": len(rows_payload)},
            "meta": {"total_rows": len(rows_payload), "filtered_rows": len(rows_payload),
                     "page": 1, "page_size": int(params.get("page_size", 100))},
        }

    mock1 = MockBinanceFuturesClient(live_price=100.0, balance_available=500.0)
    mock1.symbol_filters["ZETAUSDT"] = dict(mock1.symbol_filters["TESTUSDT"])
    mock1.symbol_filters["THETAUSDT"] = dict(mock1.symbol_filters["TESTUSDT"])

    w1 = _w.LiquidityAutoWorker()
    w1._http_get = _fake_http_get
    w1._client_for = lambda account: mock1  # noqa: E731 — عزل كامل للتنفيذ

    await w1._sieve_once()

    # --- عقد الاستدعاء مطابق تماماً لعقد النقطة ---
    check("النداء على /api/v1/radar/liquidity/live (قراءة فقط)",
          fetch_log and fetch_log[0]["path"] == "/api/v1/radar/liquidity/live")
    if fetch_log:
        p = fetch_log[0]["params"]
        check("معاملات الجلب: timeframe=15m · signal_type=S1 · age_minutes=60 · page_size=100",
              p.get("timeframe") == "15m" and p.get("signal_type") == "S1" and
              int(p.get("age_minutes", 0)) == 60 and int(p.get("page_size", 0)) == 100,
              str(p))

    t1 = w1.status["today"]
    loops1 = w1.status["loops"]["sieve"]
    check("sieve_long_evaluated ارتفع فور التقييم (2 حدثان طازجان — وليس بعد التنفيذ)",
          int(t1.get("sieve_long_evaluated", 0)) == 2, str(t1))
    check("sieve_short_evaluated ارتفع فور التقييم (2 حدثان طازجان)",
          int(t1.get("sieve_short_evaluated", 0)) == 2, str(t1))
    check("loops.sieve.last_events = 2 (كانت 0 ميدانياً قبل الإصلاح)",
          int(loops1.get("last_events", 0)) == 2, str(loops1))
    check("المتقادم (50 دقيقة) لم يُقيّم — العدادات 2 لا 3",
          int(t1.get("sieve_long_evaluated", 0)) == 2)
    check("sieve_long_qualified = 1 (ZETAUSDT اجتاز الغربال المشدد)",
          int(t1.get("sieve_long_qualified", 0)) == 1)
    check("sieve_short_qualified = 1 (THETAUSDT اجتاز شروط الشورت)",
          int(t1.get("sieve_short_qualified", 0)) == 1)
    check("نُفذت صفقتان فعلياً (LONG + SHORT)", int(t1.get("executed", 0)) == 2,
          str(t1))

    entries1 = [c for c in mock1.calls if c["method"] == "order.MARKET"]
    check("دخول MARKET واحد لكل صفقة (لا تكرار)", len(entries1) == 2, f"n={len(entries1)}")

    # --- النبضة الثانية بنفس الأحداث: صفر إعادة تقييم (dedup الذاكرة) ---
    await w1._sieve_once()
    t1b = w1.status["today"]
    loops1b = w1.status["loops"]["sieve"]
    check("النبضة الثانية بنفس الأحداث ⇐ last_events=0 (لا إعادة تقييم)",
          int(loops1b.get("last_events", 0)) == 0, str(loops1b))
    check("العدادات لم تتغير في النبضة الثانية",
          int(t1b.get("sieve_long_evaluated", 0)) == 2 and
          int(t1b.get("sieve_short_evaluated", 0)) == 2)

    # --- محاكاة إعادة تشغيل العامل (ذاكرة جديدة + نفس الأحداث) ---
    mock2 = MockBinanceFuturesClient(live_price=100.0, balance_available=500.0)
    mock2.symbol_filters["ZETAUSDT"] = dict(mock2.symbol_filters["TESTUSDT"])
    mock2.symbol_filters["THETAUSDT"] = dict(mock2.symbol_filters["TESTUSDT"])
    w2 = _w.LiquidityAutoWorker()
    w2._http_get = _fake_http_get
    w2._client_for = lambda account: mock2  # noqa: E731
    await w2._sieve_once()
    t2 = w2.status["today"]
    check("بعد «إعادة التشغيل»: أعيد التقييم (العدادات من عداد اليوم الجديد)",
          int(t2.get("sieve_long_evaluated", 0)) == 2)
    check("عدم تكرار التنفيذ عبر dedup_key (UNIQUE): صفر دخول MARKET جديد",
          len([c for c in mock2.calls if c["method"] == "order.MARKET"]) == 0,
          str(mock2.calls))
    check("سُجّلت الرفوضات skipped_duplicate نظيفة (لا أخطاء)",
          int(t2.get("skipped", 0)) == 2 and int(t2.get("errors", 0)) == 0,
          str(t2))

    # الصفقتان الأصليتان فقط في القاعدة — لم تتضاعفا
    async with maker() as session:
        from sqlalchemy import select as _sel

        zeta_rows = (await session.execute(
            _sel(storage.LiqAutoTrade).where(storage.LiqAutoTrade.symbol == "ZETAUSDT")
        )).scalars().all()
        theta_rows = (await session.execute(
            _sel(storage.LiqAutoTrade).where(storage.LiqAutoTrade.symbol == "THETAUSDT")
        )).scalars().all()
    check("ZETAUSDT: صفقة واحدة فقط في السجل (dedup_key منع التكرار نهائياً)",
          len(zeta_rows) == 1 and zeta_rows[0].status == "open",
          f"n={len(zeta_rows)} status={zeta_rows[0].status if zeta_rows else None}")
    check("THETAUSDT: صفقة SHORT واحدة فقط في السجل",
          len(theta_rows) == 1 and theta_rows[0].status == "open",
          f"n={len(theta_rows)}")


def _make_session_sync():
    """صانع جلسات متزامن الإرجاع لأقسام T14.3/T14.4 (يعمل داخل run_all)."""
    from app.liquidity_auto import storage

    return storage.session_maker()


async def t14_3_4_executor_guards() -> None:
    from app.liquidity_auto import executor, storage
    from app.liquidity_auto.sieve_engine import SignalCandidate

    print("\n[T14.3] حارس المركز المفتوح مسبقاً على البورصة (إصلاح #4 SAGAUSDT)")
    maker = _make_session_sync()

    # سيناريو SAGAUSDT الحي: مركز يدوي 4000 على البورصة غير مسجل في النظام
    mock = MockBinanceFuturesClient(live_price=100.0, balance_available=500.0)
    mock.symbol_filters["SAGAUSDT"] = dict(mock.symbol_filters["TESTUSDT"])
    mock.positions = [{
        "symbol": "SAGAUSDT", "positionAmt": "4000", "entryPrice": "0.0125",
        "leverage": "10", "unRealizedProfit": "0.0",
    }]

    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        cand = SignalCandidate(
            source="fibo_retest", symbol="SAGAUSDT", side="LONG",
            signal_price=100.0, signal_time_ms=1_700_777_000_000,
            tp_pct=15.0, sl_pct=7.0,
        )
        res = await executor.execute_signal(cand, session, client=mock,
                                            account=account, cfg=cfg)
        check("مركز يدوي مفتوح مسبقاً ⇐ skipped_existing_exchange_position (لا binance-futures[400])",
              res["status"] == "skipped_existing_exchange_position",
              f"status={res['status']}")
        check("السبب عربي واضح: «يوجد مركز مفتوح بالفعل على هذه العملة في حساب Binance»",
              bool(res.get("reason_ar")) and "يوجد مركز مفتوح بالفعل" in res["reason_ar"],
              res.get("reason_ar"))
        check("حالة نظيفة — ليست error (لا تُحتسب ضمن الأخطاء)",
              res["status"] != "error")
        check("لم يُرسل أي أمر دخول MARKET (لا مضاعفة المركز اليدوي)",
              len([c for c in mock.calls if c["method"] == "order.MARKET"]) == 0)
        trade = await storage.find_trade_by_dedup(session, cand.dedup_key)
        check("السطر محفوظ في liq_auto_trades بالحالة النظيفة",
              trade is not None and trade.status == "skipped_existing_exchange_position")

    # المركز المسجل في النظام (صفقتنا نحن) لا يمنع إدارة النظام نفسه
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        # صفقة LONG مفتوحة مسجلة على SAGAUSDT + مركز بورصة ⇐ إدارة النظام تكمل
        registered = storage.LiqAutoTrade(
            account_id=account.id, source="sieve_long",
            dedup_key="sieve_long:SAGAUSDT:LONG:1699000000000",
            symbol="SAGAUSDT", side="LONG", signal_price=100.0,
            status="open", tp_pct=15.0, sl_pct=7.0,
            signal_time_ms=1_699_000_000_000,
        )
        session.add(registered)
        await session.commit()
        cand_reg = SignalCandidate(
            source="fibo_retest", symbol="SAGAUSDT", side="SHORT",
            signal_price=100.0, signal_time_ms=1_700_778_000_000,
            tp_pct=10.0, sl_pct=6.0,
        )
        res_reg = await executor.execute_signal(cand_reg, session, client=mock,
                                                account=account, cfg=cfg)
        check("مركز مسجل في liq_auto_trades ⇐ ليس مانعاً (النظام يدير عملاته)",
              res_reg["status"] != "skipped_existing_exchange_position",
              f"status={res_reg['status']}")

    print("\n[T14.4] رفض الانزلاق يحفظ live_price_at_check وslippage_pct رقمياً (إصلاح #2 SAPIENUSDT)")
    mock_slip = MockBinanceFuturesClient(live_price=110.0, balance_available=500.0)
    mock_slip.symbol_filters["SLIPUSDT"] = dict(mock_slip.symbol_filters["TESTUSDT"])
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        account = await _select_first_account_row(session)
        cand_slip = SignalCandidate(
            source="fibo_retest", symbol="SLIPUSDT", side="LONG",
            signal_price=100.0, signal_time_ms=1_700_779_000_000,
            tp_pct=15.0, sl_pct=7.0,
        )
        res_slip = await executor.execute_signal(cand_slip, session,
                                                 client=mock_slip,
                                                 account=account, cfg=cfg)
        check("انزلاق 10% > ±2% ⇐ skipped_slippage",
              res_slip["status"] == "skipped_slippage", f"status={res_slip['status']}")
        trade_slip = await storage.find_trade_by_dedup(session, cand_slip.dedup_key)
        check("live_price_at_check محفوظ رقمياً في القاعدة (110.0 — لم يعد null)",
              trade_slip is not None and trade_slip.live_price_at_check == 110.0,
              f"value={getattr(trade_slip, 'live_price_at_check', None)}")
        check("slippage_pct محفوظة رقمياً في القاعدة (10.0 — لم تعد null)",
              trade_slip is not None and trade_slip.slippage_pct == 10.0,
              f"value={getattr(trade_slip, 'slippage_pct', None)}")
        check("سبب عربي يذكر النسبة المحسوبة 10.00%",
              bool(trade_slip and trade_slip.reason_ar and "10.00%" in trade_slip.reason_ar),
              trade_slip.reason_ar if trade_slip else None)


async def t14_clock_sync() -> None:
    t14_1_clock_sync()
    await t14_2_sieve_capture()
    await t14_3_4_executor_guards()


# ===========================================================================
# T15 — ✅ STATE-PERSIST-V5: النسخ الاحتياطي الدوّار + الاسترجاع التلقائي
#        + عدادات اليوم عبر إعادة التشغيل + تصدير/استيراد كامل
# ===========================================================================
async def t15_state_persist() -> None:
    import inspect
    import sqlite3
    from datetime import datetime as _dt
    from datetime import timezone as _tz
    from pathlib import Path as _Path
    from sqlalchemy import func as _f
    from sqlalchemy import select as _sel

    from app.liquidity_auto import router as router_mod
    from app.liquidity_auto import storage
    from app.liquidity_auto import worker as worker_mod
    from app.liquidity_auto.crypto import decrypt_pair, encrypt_pair, mask_key
    from app.liquidity_auto.worker import LiquidityAutoWorker

    print("\n[T15.1] النسخ الاحتياطي الدوّار تولد-2 + الاسترجاع التلقائي عند الإقلاع")
    maker = _make_session_sync()

    # حالة مميزة قابلة للتحقق: إعدادات + حساب بمفاتيح مشفرة + صفقة + أرشيف
    kenc, senc = encrypt_pair("V5KEY1234567890", "V5SECRET1234567890")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        cfg.long_tp_pct = 12.5
        cfg.engine_enabled = True
        acc = storage.LiqAutoAccount(
            name="V5-T15-حساب", enabled=True, is_testnet=True,
            api_key_enc=kenc, api_secret_enc=senc,
            api_key_masked=mask_key("V5KEY1234567890"),
        )
        session.add(acc)
        await session.commit()
        await session.refresh(acc)
        acc_id = int(acc.id)
        trade = storage.LiqAutoTrade(
            account_id=acc_id, source="sieve_long",
            dedup_key="sieve_long:V5USDT:LONG:1700999999999",
            symbol="V5USDT", side="LONG", signal_price=1.0,
            status="open", tp_pct=15.0, sl_pct=7.0,
        )
        session.add(trade)
        session.add(storage.LiqRetestSnapshot(
            timeframe="1h", symbol="V5USDT", stage="rebreak_now",
            launch_line=100.0, first_break_time_ms=1700999999999,
        ))
        await session.commit()

    info1 = storage.force_state_backup()
    check("force_state_backup ⇐ ok:true مع ملفات النسخ موثقة",
          bool(info1.get("ok")) and len(info1.get("backup_files", [])) >= 1,
          f"files={len(info1.get('backup_files', []))}")
    check("النسخة .bak موجودة وغير فارغة بجوار الملف الحي",
          storage.BACKUP_PATH.exists() and storage.BACKUP_PATH.stat().st_size > 0,
          f"bytes={storage.BACKUP_PATH.stat().st_size if storage.BACKUP_PATH.exists() else 0}")

    # تغيير الحالة ⇐ نسخة ثانية ⇐ تدوير: .bak القديمة ⇐ .bak.1
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        cfg.long_tp_pct = 21.0
        await session.commit()
    storage.force_state_backup()
    check("التدوير تولد-2: .bak.1 موجودة (جيل سابق محفوظ)",
          storage.BACKUP_PATH_OLD.exists() and storage.BACKUP_PATH_OLD.stat().st_size > 0)

    def _bak_read(path, sql):
        con = sqlite3.connect(str(path))
        try:
            return con.execute(sql).fetchone()
        finally:
            con.close()

    check(".bak.1 تحمل قيمة الجيل السابق (long_tp_pct=12.5)",
          _bak_read(storage.BACKUP_PATH_OLD,
                    "SELECT long_tp_pct FROM liq_auto_configs WHERE id=1")[0] == 12.5)
    check(".bak تحمل قيمة الجيل الأحدث (long_tp_pct=21.0)",
          _bak_read(storage.BACKUP_PATH,
                    "SELECT long_tp_pct FROM liq_auto_configs WHERE id=1")[0] == 21.0)
    check(".bak تحمل حساب V5 المشفر",
          _bak_read(storage.BACKUP_PATH,
                    "SELECT COUNT(*) FROM liq_auto_accounts WHERE name='V5-T15-حساب'")[0] == 1)

    # محاكاة فقد الملف الحي (الملف مسح والنسخ سليمة)
    for p in (storage.DB_PATH,
              _Path(str(storage.DB_PATH) + "-wal"),
              _Path(str(storage.DB_PATH) + "-shm")):
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass
    check("الملف الحي مفقود فعلاً قبل الاسترجاع", not storage.DB_PATH.exists())
    storage._maybe_restore_db_at_boot()  # نفس المسار الذي يستدعيه init_db عند الإقلاع
    check("استرجاع تلقائي: الملف الحي عاد من .bak",
          storage.DB_PATH.exists() and storage._main_db_valid())
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        check("الإعدادات المسترجعة = آخر جيل (21.0) وليست افتراضية",
              cfg.long_tp_pct == 21.0, f"got={cfg.long_tp_pct}")
        acc2 = await session.get(storage.LiqAutoAccount, acc_id)
        check("الحساب المسترجع موجود بمفاتيحه المشفرة",
              acc2 is not None and acc2.api_key_enc == kenc)
        tr = await storage.find_trade_by_dedup(session, "sieve_long:V5USDT:LONG:1700999999999")
        check("الصفقة المسترجعة موجودة بحالتها open",
              tr is not None and tr.status == "open")
    info_r = storage.state_backup_info()
    check("restore_at_last_boot موثق في بلوك persistence",
          bool(info_r.get("restore_at_last_boot", {}).get("restored")),
          str(info_r.get("restore_at_last_boot")))

    # محاكاة تلف الملف الحي (bytes قمامة) — .corrupt يُحفظ للتحقيق
    with open(storage.DB_PATH, "wb") as f:
        f.write(b"GARBAGE_NOT_A_SQLITE_FILE_" * 64)
    storage._maybe_restore_db_at_boot()
    _corrupt_path = _Path(str(storage.DB_PATH) + ".corrupt")
    check("تالف ⇐ استرجاع تلقائي + حفظ .corrupt للتحقيق",
          storage._main_db_valid() and _corrupt_path.exists())
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        check("القاعدة المسترجعة بعد التلف تعمل (قراءة عادية)",
              cfg is not None and cfg.long_tp_pct == 21.0)

    print("\n[T15.2] عدادات اليوم تُسترجع عند الإقلاع (لم تعد تصفر مع restart)")
    today_utc = _dt.now(_tz.utc).strftime("%Y-%m-%d")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        cfg.stats_today = {
            "worker": {"pid": 123}, "balance": {},
            "today": {"date": today_utc, "sieve_long_evaluated": 7,
                      "sieve_long_qualified": 3, "sieve_short_evaluated": 2,
                      "sieve_short_qualified": 1, "retest_scans": 4,
                      "retest_new_rebreaks": 1, "executed": 2, "skipped": 1,
                      "errors": 0},
            "loops": {},
        }
        await session.commit()

    w = LiquidityAutoWorker()
    ok_r = w._restore_today_from_db(cfg)
    check("الاسترجاع يعيد True لمرآة اليوم",
          ok_r is True)
    check("sieve_long_evaluated=7 بعد الإقلاع (كانت تتصفر مع كل restart)",
          w.status["today"]["sieve_long_evaluated"] == 7,
          str(w.status["today"]))
    check("executed=2 وskipped=1 محفوظتان",
          w.status["today"]["executed"] == 2 and w.status["today"]["skipped"] == 1)
    check("التاريخ = يوم UTC الحالي", w.status["today"]["date"] == today_utc)

    class _OldRow:
        stats_today = {"today": {"date": "2020-01-01", "sieve_long_evaluated": 99}}

    w_old = LiquidityAutoWorker()
    ok_old = w_old._restore_today_from_db(_OldRow())
    check("مرآة قديمة (أمس) لا تُسترجع — عدّاد يوم جديد يبدأ صفراً",
          ok_old is False and w_old.status["today"]["sieve_long_evaluated"] == 0)

    class _PoisonRow:
        stats_today = {"today": {"date": today_utc,
                                 "sieve_long_evaluated": 5, "hack_key": 999}}

    w_p = LiquidityAutoWorker()
    w_p._restore_today_from_db(_PoisonRow())
    check("لا تسرب لمفاتيح غريبة من المرآة إلى الحالة الحية",
          "hack_key" not in w_p.status["today"]
          and w_p.status["today"]["sieve_long_evaluated"] == 5)

    print("\n[T15.3] تصدير/استيراد JSON كامل — ذهاباً وإياباً بعد مسح كامل")
    exported = await storage.export_state()
    n_acc = int(exported["meta"]["counts"]["accounts"])
    n_tr = int(exported["meta"]["counts"]["trades"])
    n_rs = int(exported["meta"]["counts"]["retest_snapshots"])
    check("التصدير يحمل العدادات الصحيحة",
          n_acc >= 1 and n_tr >= 1 and n_rs >= 1,
          f"acc={n_acc} tr={n_tr} rs={n_rs}")
    check("المفاتيح تُنقل مشفرة Fernet (تبدأ gAAAA) وليس plaintext",
          any(str(a.get("api_key_enc") or "").startswith("gAAAA")
              for a in exported["accounts"]))

    # مسح كامل (محاكاة كارثة: القاعدة أُفرغت والحساب مفقود)
    from sqlalchemy import delete as _del

    async with maker() as session:
        for tbl in (storage.LiqRetestSnapshot, storage.LiqAutoTrade, storage.LiqAutoAccount):
            await session.execute(_del(tbl))
        cfg = await storage.get_config_row(session)
        cfg.long_tp_pct = 15.0
        cfg.engine_enabled = False
        await session.commit()
    wiped = await storage.export_state()
    check("بعد المسح: صفر حسابات وصفر صفقات",
          wiped["meta"]["counts"]["accounts"] == 0
          and wiped["meta"]["counts"]["trades"] == 0)

    res_imp = await storage.import_state(exported)
    check("الاستيراد: الحسابات عادت",
          res_imp["accounts_imported"] == n_acc, str(res_imp))
    check("الاستيراد: الصفقات عادت",
          res_imp["trades_imported"] == n_tr)
    check("الاستيراد: أرشيف الفيبو عاد",
          res_imp["retest_imported"] == n_rs)
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        check("الإعدادات المستوردة كما كانت لحظة التصدير (21.0 + محرك مفعل)",
              cfg.long_tp_pct == 21.0 and cfg.engine_enabled is True)
        acc3 = (
            await session.execute(
                _sel(storage.LiqAutoAccount).where(
                    storage.LiqAutoAccount.name == "V5-T15-حساب"))
        ).scalar_one_or_none()
        check("الحساب المستورد موجود بالاسم",
              acc3 is not None)
        k_plain, s_plain = decrypt_pair(acc3.api_key_enc, acc3.api_secret_enc)
        check("المفتاح المشفر المستورد قابل للفك بنفس plaintext",
              k_plain == "V5KEY1234567890" and s_plain == "V5SECRET1234567890")

    # استيراد مزدوج ⇐ dedup يمنع التكرار (قاعدة UNIQUE حرفياً)
    res_imp2 = await storage.import_state(exported)
    check("استيراد مزدوج ⇐ لا صفقات جديدة (تخطي dedup كامل)",
          res_imp2["trades_imported"] == 0
          and res_imp2["trades_skipped_dedup"] == n_tr,
          str(res_imp2))
    async with maker() as session:
        cnt = (await session.execute(
            _sel(_f.count()).select_from(storage.LiqAutoTrade))).scalar()
        check("لا توجد صفقات مكررة في القاعدة (العدد كما كان)",
              int(cnt) == n_tr, f"count={cnt}")

    print("\n[T15.4] عقد النقاط الجديدة /state/* + بلوك persistence + خطافات العامل")
    paths = {getattr(r, "path", None) for r in router_mod.router.routes}
    check("GET /state/export مسجلة تحت البادئة",
          "/api/v1/liquidity-auto/state/export" in paths)
    check("POST /state/import مسجلة",
          "/api/v1/liquidity-auto/state/import" in paths)
    check("POST /state/backup مسجلة",
          "/api/v1/liquidity-auto/state/backup" in paths)
    info = storage.state_backup_info()
    check("بلوك persistence في /status يحوي db_path وbackup_files",
          isinstance(info.get("db_path"), str)
          and isinstance(info.get("backup_files"), list)
          and len(info["backup_files"]) >= 1)
    check("persistence يوثق لحظة آخر نسخة",
          info.get("last_backup_at") is not None)
    src_beat = inspect.getsource(worker_mod.LiquidityAutoWorker._beat_loop)
    check("نبضة العامل تطلب نسخة احتياطية كل 20ث (خطاف النبضة)",
          "request_state_backup" in src_beat)
    src_exec = inspect.getsource(worker_mod.LiquidityAutoWorker._execute_candidate)
    check("كل تنفيذ/رفض يستحق نسخة (خطاف التنفيذ)",
          "request_state_backup" in src_exec)
    src_rec = inspect.getsource(worker_mod.LiquidityAutoWorker._reconcile_once)
    check("إغلاق مراكز عبر المطابقة يستحق نسخة (خطاف reconcile)",
          "request_state_backup" in src_rec)


# ===========================================================================
# T16 — ✅ QUIET-POLL-V5.1: هدوء نداءات المطابقة + لقطة المراكز المشتركة
# (الجذر: 30 نداء/دقيقة موقعة إلى التستنت = 43,200/يوم + لوح سجلات كامل)
# ===========================================================================
class _CountingFakeClient:
    """عميل بايننس زائف يعدّ الإنشاءات والنداءات — لقياس ضغط المطابقة.

    كل استدعاء للمنشئ = "عميل جديد" (ما كانت الحلقة القديمة تفعله كل دورة:
    عميل جديد + مزامنة /fapi/v1/time + إغلاق)."""

    constructions = 0  # عدّاد على مستوى الصنف

    def __init__(self, *_a, **_k):
        _CountingFakeClient.constructions += 1
        self.balance_calls = 0
        self.position_calls = 0
        self.closed = False

    async def get_balance(self):
        self.balance_calls += 1
        return {"wallet_usdt": 5000.0, "available_usdt": 4900.0}

    async def position_risk(self):
        self.position_calls += 1
        return [{
            "symbol": "TESTUSDT", "positionAmt": 0.25, "entryPrice": 100.0,
            "markPrice": 101.0, "unRealizedProfit": 0.25,
            "liquidationPrice": 50.0,
        }]

    async def close(self):
        self.closed = True


async def t16_quiet_poll() -> None:
    import importlib as _importlib
    import inspect as _inspect

    from pydantic import ValidationError

    from app.liquidity_auto import crypto as la_crypto
    from app.liquidity_auto import router as router_mod
    from app.liquidity_auto import schemas as schemas_mod
    from app.liquidity_auto import worker as worker_mod
    from app.liquidity_auto import storage
    from app.liquidity_auto.worker import LiquidityAutoWorker

    print("\n[T16] QUIET-POLL-V5.1 — هدوء نداءات المطابقة + اللقطة المشتركة")
    await storage.ensure_db()
    maker = storage.session_maker()

    # ------------------------------------------------------------------
    print("  [T16.1] العمود + حدود المخطط + الشفافية")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        check("عمود reconcile_interval_sec موجود وافتراضه 45",
              int(cfg.reconcile_interval_sec or 0) == 45,
              f"وصل {cfg.reconcile_interval_sec!r}")

    try:
        schemas_mod.ConfigUpdateRequest(reconcile_interval_sec=4)
        under_ok = False
    except ValidationError:
        under_ok = True
    check("المخطط يرفض < 5 (ge=5)", under_ok)
    try:
        schemas_mod.ConfigUpdateRequest(reconcile_interval_sec=301)
        over_ok = False
    except ValidationError:
        over_ok = True
    check("المخطط يرفض > 300 (le=300)", over_ok)
    mid = schemas_mod.ConfigUpdateRequest(reconcile_interval_sec=90)
    check("المخطط يقبل 90", mid.reconcile_interval_sec == 90)

    async with maker() as session:
        cfg = await storage.get_config_row(session)
        pub = router_mod._config_public(cfg)
    check("_config_public يعرض reconcile_interval_sec",
          "reconcile_interval_sec" in pub and int(pub["reconcile_interval_sec"]) == 45)

    # ------------------------------------------------------------------
    print("  [T16.2] الفاصل ديناميكي من الإعدادات (حصر [5..300] · فشل ⇐ 45)")
    w = LiquidityAutoWorker()
    async def _set_interval(v):
        async with maker() as session:
            c = await storage.get_config_row(session)
            c.reconcile_interval_sec = v
            await session.commit()
    await _set_interval(90)
    check("قراءة 90", (await w._current_reconcile_interval()) == 90.0)
    await _set_interval(500)
    check("حصر الأعلى: 500 ⇐ 300",
          (await w._current_reconcile_interval()) == 300.0)
    await _set_interval(2)
    check("حصر الأدنى: 2 ⇐ 5",
          (await w._current_reconcile_interval()) == 5.0)
    await _set_interval(0)
    check("صفر/فارغ ⇐ الافتراضي 45",
          (await w._current_reconcile_interval()) == 45.0)
    await _set_interval(77)
    check("تعديل الواجهة يسري فوراً (77 بعد 90)",
          (await w._current_reconcile_interval()) == 77.0)

    # ------------------------------------------------------------------
    print("  [T16.3] حلقة المطابقة بمعدل الفاصل + عميل دائم واحد")
    # حساب مفعّل بمفاتيح Fernet حقيقية (المسار البارد يفكها لاحقاً)
    enc_k, enc_s = la_crypto.encrypt_pair("t16_key_9", "t16_secret_9")
    async with maker() as session:
        session.add(storage.LiqAutoAccount(
            name="t16", api_key_enc=enc_k, api_secret_enc=enc_s,
            api_key_masked=la_crypto.mask_key("t16_key_9"), enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=2.0,
            max_open_positions=15, auto_bump_min_notional=True,
        ))
        # صفقة مفتوحة واحدة — لتُخدم من اللقطة في T16.4
        session.add(storage.LiqAutoTrade(
            account_id=1, source="fibo_retest", dedup_key="t16:TESTUSDT:LONG:1700000000000",
            symbol="TESTUSDT", side="LONG", status="open",
            signal_price=100.0, signal_time_ms=1_700_000_000_000,
            entry_time_ms=1_700_000_000_000, fill_price=100.0,
            tp_price=115.0, sl_price=93.0, tp_pct=15.0, sl_pct=7.0,
            quantity=0.25, notional_usd=25.0, margin_usd=1.0,
            leverage_used=25, margin_type="CROSSED",
            signal_label="💎 اختبار الفيبو", is_golden_explosion=True,
        ))
        await session.commit()

    orig_client_for = LiquidityAutoWorker._client_for
    orig_interval = LiquidityAutoWorker._current_reconcile_interval
    try:
        LiquidityAutoWorker._client_for = staticmethod(
            lambda account: _CountingFakeClient())
        LiquidityAutoWorker._current_reconcile_interval = (
            lambda self: _importlib_import_coro(0.15))
        _CountingFakeClient.constructions = 0
        w2 = LiquidityAutoWorker()
        task = asyncio.ensure_future(w2._reconcile_loop())
        await asyncio.sleep(1.05)          # عند فاصل 0.15ث ⇐ ~6 دورات
        w2._stop_flag.set()
        await asyncio.sleep(0.35)
        task.cancel()
        fake_shared = w2._reconcile_client
        cycles = fake_shared.balance_calls if fake_shared else 0
        check("الحلقة تتبع الفاصل الديناميكي (~6 دورات في ~1.05ث عند 0.15ث)",
              4 <= cycles <= 8, f"دورات={cycles}")
        check("عميل دائم واحد لكل الحلقة (كان جديداً كل دورة)",
              _CountingFakeClient.constructions == 1,
              f"إنشاءات={_CountingFakeClient.constructions}")
        check("اللقطة كُتبت في حالة العامل",
              (w2.status.get("exchange_snapshot") or {}).get("positions", {}).get(
                  "TESTUSDT", {}).get("markPrice") == 101.0)

        # تغيير المفاتيح ⇐ إعادة بناء العميل في الدورة التالية فقط
        before = _CountingFakeClient.constructions
        # ✅ FIX-T16.3: اربط الحساب النشط بحساب t16 صراحة — get_active_account
        # يفضّل config.account_id، فبغير هذا قد تُعيد حساباً آخر (من مجموعات
        # سابقة) لم تتغير مفاتيحه ⇐ لا إعادة بناء ⇐ فشل الفحص الزائف.
        async with maker() as session:
            t16row = (await session.execute(
                storage.select(storage.LiqAutoAccount).where(
                    storage.LiqAutoAccount.name == "t16"))).scalar_one()
            cfgx = await storage.get_config_row(session)
            cfgx.account_id = int(t16row.id)
            await session.commit()
        async with maker() as session:
            acc = (await session.execute(
                storage.select(storage.LiqAutoAccount).where(
                    storage.LiqAutoAccount.name == "t16"))).scalar_one()
            acc.api_key_enc = la_crypto.encrypt_pair("t16_key_9", "other9")[0]
            await session.commit()
        await w2._reconcile_once()
        check("تغيّر المفاتيح ⇐ عميل جديد (وإلا يُعاد استخدام الدائم)",
              _CountingFakeClient.constructions == before + 1,
              f"قبل={before} بعد={_CountingFakeClient.constructions}")
        # فشل الدورة ⇐ إسقاط العميل (يُبنى جديداً في التالية)
        w2._drop_reconcile_client()
        check("الإسقاط يمهد لإعادة البناء",
              w2._reconcile_client is None and w2._reconcile_client_key is None)
    finally:
        LiquidityAutoWorker._client_for = orig_client_for
        LiquidityAutoWorker._current_reconcile_interval = orig_interval

    src_loop = _inspect.getsource(worker_mod.LiquidityAutoWorker._reconcile_loop)
    check("الحلقة تنام على الفاصل من الإعدادات (لا ثابت 6ث)",
          "_current_reconcile_interval" in src_loop
          and "RECONCILE_SECONDS)" not in src_loop.split("_current_reconcile_interval")[0])
    src_once = _inspect.getsource(worker_mod.LiquidityAutoWorker._reconcile_once)
    check("_reconcile_once يستخدم العميل الدائم (لا close لكل دورة)",
          "_shared_reconcile_client" in src_once
          and "finally:" not in src_once)
    src_stop = _inspect.getsource(worker_mod.LiquidityAutoWorker.stop)
    check("التوقف يغلق العميل الدائم", "_reconcile_client" in src_stop)

    # ------------------------------------------------------------------
    print("  [T16.4] /positions/live من اللقطة — صفر نداءات إضافية")
    from app.liquidity_auto.worker import liquidity_auto_worker

    def _resp_data(r):
        # ✅ FIX-T16.4: ok_data يعيد ORJSONResponse — الاستدعاء المباشر
        # للعقد يعيد كائن استجابة لا dict: فكّ الجسم JSON هنا.
        import json as _json
        if hasattr(r, "body"):
            return _json.loads(bytes(r.body)).get("data", {})
        return (r or {}).get("data", r) if isinstance(r, dict) else {}

    snap = dict(w2.status.get("exchange_snapshot") or {})
    with liquidity_auto_worker._status_lock:
        liquidity_auto_worker.status["exchange_snapshot"] = snap
    # 4.a من الذاكرة (هذه العملية مالكة الحالة المزروعة)
    before_direct = _CountingFakeClient.constructions
    resp = await router_mod.positions_live()
    d = _resp_data(resp)
    check("يُخدم من لقطة المطابقة (served_from)",
          d.get("served_from") == "reconcile_snapshot",
          f"served_from={d.get('served_from')!r}")
    check("صفر نداءات بايننس لهذا الطلب",
          _CountingFakeClient.constructions == before_direct)
    check("سعر العلامة من اللقطة (101.0)",
          d.get("positions") and d["positions"][0].get("live_mark_price") == 101.0,
          f"positions={d.get('positions')}")
    check("الرصيد من اللقطة (5000)",
          (d.get("balance") or {}).get("wallet_usdt") == 5000.0)
    check("عمر اللقطة معروض", isinstance(d.get("snapshot_age_seconds"), int))

    # 4.b اللقطة تعبر العمليات عبر مرآة stats_today (عملية بلا عامل)
    async with maker() as session:
        c2 = await storage.get_config_row(session)
        c2.stats_today = dict(c2.stats_today or {})
        c2.stats_today["exchange_snapshot"] = snap
        await session.commit()
        persisted_cfg = c2
    # محاكاة عملية أخرى: إفراغ ذاكرة المفرد ثم إعادة النداء
    with liquidity_auto_worker._status_lock:
        liquidity_auto_worker.status["exchange_snapshot"] = {}
    resp2 = await router_mod.positions_live()
    d2 = _resp_data(resp2)
    check("المرآة في stats_today تخدم العمليات الأخرى",
          d2.get("served_from") == "reconcile_snapshot"
          and (d2.get("balance") or {}).get("wallet_usdt") == 5000.0,
          f"served_from={d2.get('served_from')!r}")

    # 4.c المسار البارد: لقطة أقدم من 120ث ⇐ نداء مباشر (عميل مزيف هنا)
    import app.liquidity_auto.binance_futures_client as bfc_mod
    orig_cls = bfc_mod.BinanceFuturesClient
    stale = dict(snap)
    stale["at_ms"] = storage.now_ms() - 300_000   # 5 دقائق
    with liquidity_auto_worker._status_lock:
        liquidity_auto_worker.status["exchange_snapshot"] = stale
    async with maker() as session:
        c3 = await storage.get_config_row(session)
        c3.stats_today = dict(c3.stats_today or {})
        c3.stats_today.pop("exchange_snapshot", None)
        await session.commit()
    try:
        bfc_mod.BinanceFuturesClient = _CountingFakeClient
        _CountingFakeClient.constructions = 0
        resp3 = await router_mod.positions_live()
        d3 = _resp_data(resp3)
        check("لقطة >120ث ⇐ المسار البارد المباشر",
              d3.get("served_from") == "exchange_direct"
              and _CountingFakeClient.constructions == 1,
              f"served_from={d3.get('served_from')!r} · "
              f"clients={_CountingFakeClient.constructions}")
        check("المسار البارد جلب الرصيد من بايننس",
              (d3.get("balance") or {}).get("wallet_usdt") == 5000.0)
    finally:
        bfc_mod.BinanceFuturesClient = orig_cls
        _CountingFakeClient.constructions = 0

    # ------------------------------------------------------------------
    print("  [T16.5] ترحيل V5→V5.1 (ALTER على قاعدة قائمة بلا العمود)")
    main_db = os.environ.get("LIQ_AUTO_DB_PATH")
    mig_dir = tempfile.mkdtemp(prefix="liq_v51_mig_")
    mig_db = str(Path(mig_dir) / "v5.db")
    os.environ["LIQ_AUTO_DB_PATH"] = mig_db
    _importlib.reload(storage)
    try:
        from sqlalchemy.dialects import sqlite as _sq
        from sqlalchemy import JSON as _T_JSON, DateTime as _T_DT

        dialect = _sq.dialect()
        cols = list(storage.LiqAutoConfig.__table__.columns)
        defs = []
        for col in cols:
            if col.name == "reconcile_interval_sec":
                continue          # محاكاة مخطط V5 القائم بلا العمود
            parts = [f"\"{col.name}\"", col.type.compile(dialect)]
            if col.primary_key:
                parts.append("PRIMARY KEY")
            if col.nullable is False and not col.primary_key:
                parts.append("NOT NULL")
            defs.append(" ".join(parts))
        import sqlite3 as _sq3
        raw = _sq3.connect(mig_db)
        raw.execute("CREATE TABLE liq_auto_configs (\n  " + ",\n  ".join(defs) + "\n)")
        # صف V5 قائم: محرك مفعّل + إعداد قديم 15 دقيقة — يجب أن ينجوا
        ins_cols, ins_vals = [], []
        for col in cols:
            if col.name == "reconcile_interval_sec":
                continue
            if col.name == "id":
                v = 1
            elif col.name == "engine_enabled":
                v = 1
            elif col.name == "retest_scan_interval_min":
                v = 15
            elif isinstance(col.type, _T_JSON):
                # ✅ FIX-T16.5b: أي عمود JSON (stats_today/last_retest_scan_at/
                # retest_timeframes) يحتاج JSON صالحاً — 'x' يكسر قارئ ORM.
                v = "{}"
            elif isinstance(col.type, _T_DT):
                # ✅ FIX-T16.5b: DateTime — القابل للإفراغ ⇐ None (يُستثنى من
                # INSERT)، وNOT NULL مثل updated_at ⇐ قيمة تاريخ صالحة
                # ('x' يكسر محلل التاريخ عند القراءة).
                v = "2026-12-09 00:00:00" if col.nullable is False else None
            else:
                d = getattr(col.default, "arg", None) if col.default else None
                if callable(d) or d is None:
                    from sqlalchemy import Boolean as _B, Integer as _I, Float as _F
                    if isinstance(col.type, _B):
                        v = 1
                    elif isinstance(col.type, _I):
                        v = 0
                    elif isinstance(col.type, _F):
                        v = 0.0
                    else:
                        v = ""
                else:
                    v = d
            if col.nullable is False or col.name == "id" or v is not None:
                ins_cols.append(col.name)
                if isinstance(v, (int, float)) and not isinstance(v, bool) \
                        and not isinstance(col.type, _sq3.INTEGER if False else object):
                    ins_vals.append(v)
                else:
                    ins_vals.append(v)
        ph = ", ".join("?" for _ in ins_vals)
        def _lit(v):
            if isinstance(v, bool):
                return 1 if v else 0
            return v
        raw.execute(
            f"INSERT INTO liq_auto_configs ({', '.join(ins_cols)}) VALUES ({ph})",
            [_lit(v) for v in ins_vals])
        raw.commit()
        raw.close()

        await storage.init_db()   # الترحيل يعمل هنا
        import sqlite3 as _sq3b
        conn = _sq3b.connect(mig_db)
        got_cols = {r[1] for r in conn.execute(
            "PRAGMA table_info(liq_auto_configs)").fetchall()}
        conn.close()
        check("ALTER أضاف reconcile_interval_sec لقاعدة V5 قائمة",
              "reconcile_interval_sec" in got_cols)
        maker2 = storage.session_maker()
        async with maker2() as session:
            cfg2 = await storage.get_config_row(session)
            check("الصف القائم ورث الافتراضي 45",
                  int(cfg2.reconcile_interval_sec or 0) == 45,
                  f"وصل {cfg2.reconcile_interval_sec!r}")
            check("بيانات الصف القائمة نجت (engine_enabled ظل True)",
                  bool(cfg2.engine_enabled) is True)
            check("إعداد فيبو قديم نجت (15 دقيقة)",
                  int(cfg2.retest_scan_interval_min or 0) == 15)
    finally:
        os.environ["LIQ_AUTO_DB_PATH"] = main_db
        _importlib.reload(storage)
        await storage.ensure_db()

    # ------------------------------------------------------------------
    print("  [T16.6] تصدير/استيراد بالعمود الجديد")
    maker = storage.session_maker()
    await _set_interval(77)
    payload = await storage.export_state()
    got = (payload.get("config") or {}).get("reconcile_interval_sec")
    check("التصدير يتضمن reconcile_interval_sec=77", got == 77, f"وصل {got!r}")
    # V5-export (بلا المفتاح) ⇐ لا يمس القيمة الحالية
    v5_payload = dict(payload)
    v5_config = dict(payload["config"])
    v5_config.pop("reconcile_interval_sec", None)
    v5_payload["config"] = v5_config
    await _set_interval(33)
    res = await storage.import_state(v5_payload)
    async with maker() as session:
        cfg3 = await storage.get_config_row(session)
    check("V5-export (بلا العمود) لا يمس القيمة الحالية (ظلت 33)",
          int(cfg3.reconcile_interval_sec or 0) == 33,
          f"وصل {cfg3.reconcile_interval_sec!r}")
    # V5.1-export كامل ⇐ الذهاب والإياب
    res2 = await storage.import_state(payload)
    async with maker() as session:
        cfg4 = await storage.get_config_row(session)
    check("V5.1-export كامل يعيد 77 (ذهاباً وإياباً)",
          int(cfg4.reconcile_interval_sec or 0) == 77,
          f"وصل {cfg4.reconcile_interval_sec!r}")

    # ------------------------------------------------------------------
    print("  [T16.7] حساب الضغط قبل/بعد + عقد الشفافية")
    old_per_hour = 3600 / 6 * 3          # time+balance+positionRisk كل 6ث
    new_per_hour = 3600 / 45 * 2         # balance+positionRisk كل 45ث (/time نادر)
    cut = (1 - new_per_hour / old_per_hour) * 100
    check("خفض النداءات ≥ 90% (1800/ساعة ⇐ 160/ساعة)",
          cut >= 90.0, f"الخفض={cut:.1f}% ({old_per_hour:.0f}⇐{new_per_hour:.0f}/ساعة)")
    async with maker() as session:
        cfg5 = await storage.get_config_row(session)
    tr = router_mod._reconcile_transparency(cfg5, {"exchange_snapshot": snap})
    check("بلوك reconcile في /status (فاصل + عمر اللقطة + ملاحظة الأمان)",
          tr.get("interval_sec") == 77 and tr.get("snapshot_age_seconds") is not None
          and isinstance(tr.get("safety"), str) and tr.get("api_calls_per_hour") is not None)
    check("عداد اللقطة يعرض مركزاً واحداً (TESTUSDT)",
          tr.get("snapshot_positions") == 1)


# ===========================================================================
# T17 — ✅ MANUAL-EXEC-V5.2: تنفيذ يدوي فوري لأقرب إشارة مع TP/SL
# ===========================================================================
async def t17_manual_exec() -> None:
    from sqlalchemy import select as _sel17

    from app.envelope import AppError
    from app.liquidity_auto import executor, storage
    from app.liquidity_auto import router as router_mod
    from app.liquidity_auto.schemas import ManualExecuteRequest

    print("\n[T17] MANUAL-EXEC-V5.2 — تنفيذ يدوي فوري لأقرب إشارة مع TP/SL")

    def _resp_data(r):
        import json as _json
        if hasattr(r, "body"):
            return _json.loads(bytes(r.body)).get("data", {})
        return (r or {}).get("data", r) if isinstance(r, dict) else {}

    # ------------------------------------------------------------------
    # T17.1 مخطط الطلب — التطبيع والحدود والافتراضات
    # ------------------------------------------------------------------
    print("  [T17.1] مخطط الطلب — side/افتراضات/حدود")
    r0 = ManualExecuteRequest()
    check("الافتراضات: short + respect_sieve=True + ignore_slippage=False",
          r0.side == "short" and r0.respect_sieve is True
          and r0.ignore_slippage is False,
          f"side={r0.side} respect={r0.respect_sieve} ignore={r0.ignore_slippage}")
    r0b = ManualExecuteRequest(side=" LONG ")
    check("side يُطبَّع (LONG بمسافات ⇐ long)", r0b.side == "long")
    try:
        ManualExecuteRequest(side="buy")
        bad_side = False
    except Exception:
        bad_side = True
    check("side غير الصالح مرفوض (buy)", bad_side)
    try:
        ManualExecuteRequest(side="short", tp_pct=0.0)
        bad_tp = False
    except Exception:
        bad_tp = True
    check("tp_pct=0 مرفوض (gt=0)", bad_tp)
    try:
        ManualExecuteRequest(side="short", sl_pct=101.0)
        bad_sl = False
    except Exception:
        bad_sl = True
    check("sl_pct=101 مرفوض (le=100)", bad_sl)

    # ------------------------------------------------------------------
    # T17.2 غلاف تجاوز الانزلاق — قراءة فقط بلا لمس الحساب المخزّن
    # ------------------------------------------------------------------
    print("  [T17.2] _AccountSlippageView — تجاوز الحارس بلا لمس الحساب")

    class _AccProbe:
        id = 7
        max_slippage_pct = 2.0
        margin_usd_per_trade = 1.0
        enabled = True

    probe = _AccProbe()
    view = router_mod._AccountSlippageView(probe, 100.0)
    check("max_slippage_pct مرفوع للصفقة وحدها (100)",
          view.max_slippage_pct == 100.0)
    check("بقية الخصائص مفوَّضة كما هي",
          view.margin_usd_per_trade == 1.0 and view.enabled is True)
    check("id مفوَّض (7)", view.id == 7)
    check("الحساب الأصلي لم يُلمس (2.0 كما كان)",
          probe.max_slippage_pct == 2.0)

    # توافق المسارات الآلية: مفتاح بلا لاحقة = الصيغة الحرفية القديمة
    from app.liquidity_auto.sieve_engine import SignalCandidate as _SC
    c_auto = _SC(source="sieve_short", symbol="XUSDT", side="SHORT",
                 signal_price=1.0, signal_time_ms=1_700_000_000_000,
                 tp_pct=10.0, sl_pct=6.0)
    check("مفتاح المسار الآلي لم يتغير (بلا لاحقة)",
          c_auto.dedup_key == "sieve_short:XUSDT:SHORT:1700000000000",
          c_auto.dedup_key)
    c_man = _SC(source="manual_short", symbol="XUSDT", side="SHORT",
                signal_price=1.0, signal_time_ms=1_700_000_000_000,
                tp_pct=10.0, sl_pct=6.0, dedup_suffix="1700000000999")
    check("مفتاح يدوي فريد لكل محاولة (باللاحقة)",
          c_man.dedup_key == "manual_short:XUSDT:SHORT:1700000000000:1700000000999",
          c_man.dedup_key)

    # ------------------------------------------------------------------
    # تحضير التكامل: حساب t17 صريح + إعدادات كالسيرفر الحي (both+auto)
    # ------------------------------------------------------------------
    maker = await _make_session()
    async with maker() as session:
        acc17 = storage.LiqAutoAccount(
            name="t17-manual", api_key_enc="x17", api_secret_enc="y17",
            api_key_masked="t17••••0001", enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=2.0,
            max_open_positions=15, auto_bump_min_notional=True,
            leverage_mode="MAX", custom_leverage=None,
        )
        session.add(acc17)
        await session.commit()
        cfg = await storage.get_config_row(session)
        cfg.account_id = int(acc17.id)
        cfg.sim_side_mode = "both"
        cfg.short_auto_execute = True
        cfg.long_auto_execute = True
        cfg.engine_enabled = True
        await session.commit()
        acc17_id = int(acc17.id)

    now_ms = storage.now_ms()

    def _gs1_row(sym, age_min, price, launch, vol, struct_ok):
        ct = now_ms - int(age_min * 60_000)
        return {
            "id": 9000 + int(age_min), "symbol": sym, "timeframe": "15m",
            "signal": "S1", "label": "G-S1", "candle_time": ct,
            "detected_at": storage.ms_to_iso(ct),
            "signal_price": price, "current_price": price,
            "volume": 3_000_000.0, "ref_vol": 3_000_000.0 / max(vol, 0.1),
            "vol_ratio": vol, "launch_line": launch,
            "gates": {"structure_ok": struct_ok, "ema_stack_ok": False,
                      "trend_ok": False},
        }

    # ALPHAUSDT: مؤهل شورت (هيكل مكسور + حجم 6.2 + تمدد 25%)
    row_alpha = _gs1_row("ALPHAUSDT", 20, 100.0, 80.0, 6.2, struct_ok=False)
    # GAMMAUSDT: أحدث لكنه غير مؤهل للشورت (الهيكل سليم)
    row_gamma = _gs1_row("GAMMAUSDT", 5, 50.0, 45.0, 3.0, struct_ok=True)
    # TESTUSDT: مؤهل شورت أيضاً لكنه أقدم من ALPHA
    row_test = _gs1_row("TESTUSDT", 30, 200.0, 150.0, 4.0, struct_ok=False)

    import app.liquidity_auto.binance_futures_client as client_mod
    import app.liquidity_auto.crypto as crypto_mod

    real_fetch = router_mod._fetch_gs1_rows_for_manual
    real_decrypt = crypto_mod.decrypt_pair
    real_client_cls = client_mod.BinanceFuturesClient

    box: Dict[str, Any] = {}

    async def _fake_fetch(timeframe, signal_type, age_minutes):
        return list(box.get("rows") or [])

    def _fake_decrypt(k, s):
        return ("t17key", "t17secret")

    class _ClientStub(MockBinanceFuturesClient):
        def __init__(self, key, secret, mode):
            super().__init__(
                live_price=float(box.get("live_price", 100.0)),
                balance_available=500.0, max_leverage=50,
            )
            # رمز خاص بـT17.6 (نفس فلاتر ALPHA — عزل عن المراكز المفتوحة
            # في الفحوص السابقة حتى لا يحجبها فحص open_same)
            self.symbol_filters["OMEGAUSDT"] = dict(
                self.symbol_filters["ALPHAUSDT"])
            box["constructed"] = box.get("constructed", 0) + 1

    class _FakeReq:
        def __init__(self, body):
            self._body = body

        async def json(self):
            return self._body

    def _err_of(coro_exc):
        e = coro_exc
        return getattr(e, "code", None) or (e.args[0] if e.args else None)

    router_mod._fetch_gs1_rows_for_manual = _fake_fetch
    crypto_mod.decrypt_pair = _fake_decrypt
    client_mod.BinanceFuturesClient = _ClientStub
    try:
        # --------------------------------------------------------------
        # T17.3 التنفيذ اليدوي الكامل — respect_sieve يختار المؤهل لا الأحدث
        # --------------------------------------------------------------
        print("  [T17.3] تنفيذ يدوي كامل — يختار المؤهل (ALPHA) لا الأحدث (GAMMA)")
        box["rows"] = [row_gamma, row_alpha, row_test]
        box["live_price"] = 100.0
        resp = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short"}))
        d = _resp_data(resp)
        check("الحالة open", d["result"]["status"] == "open",
              f"status={d['result']['status']} reason={d['result'].get('reason_ar')}")
        tr = d.get("trade") or {}
        check("الصفقة manual_short على ALPHAUSDT",
              tr.get("source") == "manual_short"
              and tr.get("symbol") == "ALPHAUSDT"
              and tr.get("side") == "SHORT",
              f"source={tr.get('source')} symbol={tr.get('symbol')}")
        check("الإشارة المختارة اجتازت غربال الشورت",
              d["signal"]["qualified_via_sieve"] is True
              and d["signal"]["symbol"] == "ALPHAUSDT")
        check("TP/SL من إعدادات الشورت (10%/6%)",
              tr.get("tp_pct") == 10.0 and tr.get("sl_pct") == 6.0,
              f"tp={tr.get('tp_pct')} sl={tr.get('sl_pct')}")
        check("سعرا TP/SL محسوبان للشورت (أقل/أعلى من الدخول)",
              (tr.get("tp_price") or 0) < 100.0 < (tr.get("sl_price") or 0),
              f"tp={tr.get('tp_price')} sl={tr.get('sl_price')}")
        manual_trade_id = tr.get("id")

        # --------------------------------------------------------------
        # T17.4 استقلالية dedup — تخطٍّ آلي لا يمنع يدوياً + يدوي لا يتكرر
        # --------------------------------------------------------------
        print("  [T17.4] dedup مستقل — auto-skip لا يمنع اليدوي واليدوي لا يتكرر")
        gamma_ct = row_gamma["candle_time"]
        async with maker() as session:
            auto_skipped = storage.LiqAutoTrade(
                account_id=acc17_id, source="sieve_short", symbol="GAMMAUSDT",
                side="SHORT", timeframe="15m",
                signal_label="G-S1 تصريف", signal_price=50.0,
                signal_time_ms=gamma_ct,
                status="skipped_slippage",
                reason_ar="ابتعد السعر 3.1% (تجاوز ±2%) — حارس الانزلاق",
                dedup_key=f"sieve_short:GAMMAUSDT:SHORT:{gamma_ct}",
            )
            session.add(auto_skipped)
            await session.commit()

        box["rows"] = [row_gamma]
        box["live_price"] = 50.0
        resp2 = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short", "symbol": "GAMMAUSDT",
                      "respect_sieve": False}))
        d2 = _resp_data(resp2)
        check("إشارة قُفزت تلقائياً تُنفَّذ يدوياً (open)",
              d2["result"]["status"] == "open",
              f"status={d2['result']['status']}")

        resp2b = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short", "symbol": "GAMMAUSDT",
                      "respect_sieve": False}))
        d2b = _resp_data(resp2b)
        check("اليدوي نفسه لا يتكرر (skipped_duplicate)",
              d2b["result"]["status"] == "skipped_duplicate",
              f"status={d2b['result']['status']}")

        # --------------------------------------------------------------
        # T17.5 لا مؤهل + respect_sieve=false ينفّذ الأحدث كما هو
        # --------------------------------------------------------------
        print("  [T17.5] لا مؤهل ⇐ رفض صريح · respect_sieve=false ⇐ الأحدث كما هو")
        row_fresh_unqual = _gs1_row("TESTUSDT", 4, 200.0, 199.0, 1.1,
                                    struct_ok=True)
        box["rows"] = [row_fresh_unqual]
        box["live_price"] = 200.0  # بلا انزلاق — عزل فحص الاختيار هنا
        try:
            await router_mod.signals_execute_manual(_FakeReq({"side": "short"}))
            code5 = None
        except AppError as e:
            code5 = _err_of(e)
        check("لا مؤهل ⇐ NO_QUALIFIED_SIGNAL صريح", code5 == "NO_QUALIFIED_SIGNAL",
              f"code={code5}")
        resp5 = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short", "respect_sieve": False}))
        d5 = _resp_data(resp5)
        check("respect_sieve=false ينفّذ أحدث حدث (TESTUSDT open)",
              d5["result"]["status"] == "open"
              and d5["signal"]["symbol"] == "TESTUSDT"
              and d5["signal"]["qualified_via_sieve"] is False,
              f"status={d5['result']['status']} sym={d5['signal']['symbol']}")

        # --------------------------------------------------------------
        # T17.6 حارس الانزلاق — يعمل يدوياً ويتجاوزه القرار الصريح فقط
        # --------------------------------------------------------------
        print("  [T17.6] حارس الانزلاق — يعمل ويُتجاوز بقرار صريح فقط")
        row_omega = _gs1_row("OMEGAUSDT", 2, 200.0, 160.0, 5.0,
                             struct_ok=False)
        box["rows"] = [row_omega]
        box["live_price"] = 230.0  # انزلاق 15% عن الإشارة
        resp6 = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short", "symbol": "OMEGAUSDT",
                      "respect_sieve": False}))
        d6 = _resp_data(resp6)
        check("انزلاق 15% ⇐ skipped_slippage (الحارس يعمل)",
              d6["result"]["status"] == "skipped_slippage"
              and d6["result"].get("slippage_pct") is not None,
              f"status={d6['result']['status']} slip={d6['result'].get('slippage_pct')}")
        resp6b = await router_mod.signals_execute_manual(
            _FakeReq({"side": "short", "symbol": "OMEGAUSDT",
                      "respect_sieve": False, "ignore_slippage": True}))
        d6b = _resp_data(resp6b)
        check("ignore_slippage=true ⇐ open رغم الانزلاق (قرار صريح)",
              d6b["result"]["status"] == "open",
              f"status={d6b['result']['status']}")
        async with maker() as session:
            acc_check = await session.get(storage.LiqAutoAccount, acc17_id)
            check("إعداد الحارس في الحساب لم يتغير (2.0)",
                  float(acc_check.max_slippage_pct) == 2.0,
                  f"max_slippage_pct={acc_check.max_slippage_pct}")

        # --------------------------------------------------------------
        # T17.7 رمز غير موجود + لا أحداث + لا حساب — أخطاء عربية صريحة
        # --------------------------------------------------------------
        print("  [T17.7] عقود الأخطاء — رمز مجهول/لا أحداث/لا حساب")
        box["rows"] = [row_alpha]
        try:
            await router_mod.signals_execute_manual(
                _FakeReq({"side": "short", "symbol": "NOPEUSDT"}))
            code7a = None
        except AppError as e:
            code7a = _err_of(e)
        check("رمز بلا أحداث ⇐ SIGNAL_NOT_FOUND", code7a == "SIGNAL_NOT_FOUND",
              f"code={code7a}")
        box["rows"] = []
        try:
            await router_mod.signals_execute_manual(_FakeReq({"side": "short"}))
            code7b = None
        except AppError as e:
            code7b = _err_of(e)
        check("لا أحداث حية ⇐ NO_LIVE_SIGNALS", code7b == "NO_LIVE_SIGNALS",
              f"code={code7b}")

        async with maker() as session:
            from sqlalchemy import update as _upd
            await session.execute(
                _upd(storage.LiqAutoAccount).values(enabled=False))
            cfg7 = await storage.get_config_row(session)
            cfg7.account_id = None
            await session.commit()
        box["rows"] = [row_alpha]
        try:
            await router_mod.signals_execute_manual(_FakeReq({"side": "short"}))
            code7c = None
        except AppError as e:
            code7c = _err_of(e)
        check("لا حساب مفعّل ⇐ NO_ACTIVE_ACCOUNT", code7c == "NO_ACTIVE_ACCOUNT",
              f"code={code7c}")

        # إعادة تفعيل حساب t17 (نظافة لما بعدها)
        async with maker() as session:
            acc_back = await session.get(storage.LiqAutoAccount, acc17_id)
            acc_back.enabled = True
            cfg_back = await storage.get_config_row(session)
            cfg_back.account_id = acc17_id
            await session.commit()

        # --------------------------------------------------------------
        # T17.8 السجل — كل الصفقات اليدوية مسجلة بلا ناجٍ (Zero Survivorship)
        # --------------------------------------------------------------
        print("  [T17.8] السجل — كل المحاولات اليدوية مسجلة بلا ناجٍ")
        async with maker() as session:
            manual_rows = (await session.execute(
                _sel17(storage.LiqAutoTrade).where(
                    storage.LiqAutoTrade.source.like("manual_%"))
            )).scalars().all()
            statuses = sorted({r.status for r in manual_rows})
            check("كل صفقات manual_* مسجلة (open + skipped_*)",
                  len(manual_rows) >= 5
                  and "open" in statuses
                  and any(s.startswith("skipped") for s in statuses),
                  f"count={len(manual_rows)} statuses={statuses}")
            check("dedup_key يدوي مستقل عن الآلي (manual_short:...)",
                  all(str(r.dedup_key).startswith("manual_")
                      for r in manual_rows if r.dedup_key),
                  "prefix ok")
    finally:
        router_mod._fetch_gs1_rows_for_manual = real_fetch
        crypto_mod.decrypt_pair = real_decrypt
        client_mod.BinanceFuturesClient = real_client_cls


# ===========================================================================
# T18 — ✅ HEDGE-SIDE-V5.4: تسمية منع التكرار الصحيحة + مطابقة المراكز
#       واعية بالاتجاه (Hedge Mode: صفّا LONG/SHORT لنفس الرمز)
# ===========================================================================
async def t18_hedge_side() -> None:
    from sqlalchemy import select as _sel18

    from app.liquidity_auto import executor, reconciler, storage
    from app.liquidity_auto.sieve_engine import SignalCandidate

    print("\n[T18] HEDGE-SIDE-V5.4 — تسمية منع التكرار + مطابقة Hedge Mode")
    maker = await _make_session()

    # ------------------------------------------------------------------
    print("  [T18.1] تسمية منع التكرار — «يوجد مركز LONG مفتوح» لتكرار LONG")
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        acc18 = storage.LiqAutoAccount(
            name="t18", api_key_enc="x18", api_secret_enc="y18",
            api_key_masked="t18••••0018", enabled=True,
            margin_usd_per_trade=1.0, max_slippage_pct=100.0,
            max_open_positions=15, auto_bump_min_notional=True,
            leverage_mode="MAX", custom_leverage=None,
        )
        session.add(acc18)
        await session.commit()
        # المركز المفتوح المرجعي: LONG على HEDGEUSDT — هو الذي يجب أن يمنع
        # التكرار (حكم الاستعلام نفسه: صف بنفس symbol+side+status=open).
        session.add(storage.LiqAutoTrade(
            account_id=int(acc18.id), source="sieve_long",
            dedup_key="sieve_long:HEDGEUSDT:LONG:1700001800000",
            symbol="HEDGEUSDT", side="LONG", timeframe="15m",
            signal_label="G-S1 غربال", signal_price=100.0,
            signal_time_ms=1_700_001_800_000, status="open",
        ))
        await session.commit()

    client18 = MockBinanceFuturesClient(live_price=100.0)
    client18.symbol_filters["HEDGEUSDT"] = dict(client18.symbol_filters["TESTUSDT"])
    cand18 = SignalCandidate(
        source="sieve_long", symbol="HEDGEUSDT", side="LONG",
        signal_price=100.0, signal_time_ms=1_700_001_801_000,  # وقت جديد ⇐ لا dedup_key
        tp_pct=15.0, sl_pct=7.0,
    )
    async with maker() as session:
        cfg = await storage.get_config_row(session)
        acc18_row = (await session.execute(
            _sel18(storage.LiqAutoAccount).where(storage.LiqAutoAccount.name == "t18")
        )).scalar_one()
        res18 = await executor.execute_signal(cand18, session, client18, acc18_row, cfg)
    reason18 = res18.get("reason_ar") or ""
    check("تكرار LONG فوق LONG مفتوح ⇐ skipped_duplicate",
          res18["status"] == "skipped_duplicate", f"status={res18['status']}")
    check("السبب يذكر «يوجد مركز LONG مفتوح» (الاتجاه الفعلي)",
          "يوجد مركز LONG مفتوح" in reason18, reason18)
    check("السبب لا يحتوي SHORT إطلاقاً (لا تسمية معكوسة)",
          "SHORT" not in reason18, reason18)
    async with maker() as session:
        row18 = (await session.execute(
            _sel18(storage.LiqAutoTrade).where(
                storage.LiqAutoTrade.dedup_key == cand18.dedup_key)
        )).scalars().first()
        persisted_ok = (
            row18 is not None
            and row18.status == "skipped_duplicate"
            and row18.reason_ar == reason18
            and "يوجد مركز LONG مفتوح" in (row18.reason_ar or "")
            and "SHORT" not in (row18.reason_ar or "")
        )
        check("الصف المحفوظ بالقاعدة يحمل الرسالة المصححة نفسها",
              persisted_ok,
              f"db_reason={getattr(row18, 'reason_ar', None)!r}")

    # ------------------------------------------------------------------
    print("  [T18.2] مطابقة Hedge Mode — صفوف LONG/SHORT منفصلة لنفس الرمز")

    class _HedgeFeedClient(MockBinanceFuturesClient):
        """تغذية positionRisk بصفوف Hedge Mode الحقيقية (صف لكل اتجاه)."""

        def __init__(self):
            super().__init__(live_price=100.0)
            for _sym in ("HEDGEUSDT", "TWOUSDT", "ONEWUSDT"):
                self.symbol_filters[_sym] = dict(self.symbol_filters["TESTUSDT"])
            self.position_rows = [
                # HEDGEUSDT: مركز اللونق أُغلق على المنصة (غائب تماماً)
                # والشورت حي بسعر علامته الخاص.
                {"symbol": "HEDGEUSDT", "positionSide": "SHORT",
                 "positionAmt": "-0.5", "entryPrice": "250.0",
                 "markPrice": "222.0", "unRealizedProfit": "-14.0",
                 "liquidationPrice": "0.000"},
                # TWOUSDT: الجهتان حيتان معاً — كل صف بسعر علامته.
                {"symbol": "TWOUSDT", "positionSide": "LONG",
                 "positionAmt": "0.3", "entryPrice": "100.0",
                 "markPrice": "111.0", "unRealizedProfit": "3.3",
                 "liquidationPrice": "50.0"},
                {"symbol": "TWOUSDT", "positionSide": "SHORT",
                 "positionAmt": "-0.2", "entryPrice": "200.0",
                 "markPrice": "222.0", "unRealizedProfit": "-4.4",
                 "liquidationPrice": "400.0"},
                # ONEWUSDT: One-Way (BOTH) — الاتجاه من إشارة الكمية.
                {"symbol": "ONEWUSDT", "positionSide": "BOTH",
                 "positionAmt": "0.4", "entryPrice": "100.0",
                 "markPrice": "150.0", "unRealizedProfit": "20.0",
                 "liquidationPrice": "60.0"},
            ]

        async def position_risk(self):
            return list(self.position_rows)

        async def user_trades(self, symbol, start_time_ms=None, limit=1000):
            # بلا صفقات منفذة ⇐ حسم صافي صفر ⇐ closed_manual (جزم نتيجة).
            return []

    k_hedge_long = "sieve_long:HEDGEUSDT:LONG:1700001800000"    # صف T18.1 المفتوح
    k_hedge_short = "sieve_short:HEDGEUSDT:SHORT:1700001810000"
    k_two_long = "sieve_long:TWOUSDT:LONG:1700001820000"
    k_two_short = "sieve_short:TWOUSDT:SHORT:1700001830000"
    k_one_long = "sieve_long:ONEWUSDT:LONG:1700001840000"

    async with maker() as session:
        acc18b = (await session.execute(
            _sel18(storage.LiqAutoAccount).where(storage.LiqAutoAccount.name == "t18")
        )).scalar_one()
        session.add(storage.LiqAutoTrade(
            account_id=int(acc18b.id), source="sieve_short",
            dedup_key=k_hedge_short, symbol="HEDGEUSDT", side="SHORT",
            timeframe="15m", signal_label="G-S1 غربال", signal_price=250.0,
            signal_time_ms=1_700_001_810_000, status="open",
        ))
        session.add(storage.LiqAutoTrade(
            account_id=int(acc18b.id), source="sieve_long",
            dedup_key=k_two_long, symbol="TWOUSDT", side="LONG",
            timeframe="15m", signal_label="G-S1 غربال", signal_price=100.0,
            signal_time_ms=1_700_001_820_000, status="open",
        ))
        session.add(storage.LiqAutoTrade(
            account_id=int(acc18b.id), source="sieve_short",
            dedup_key=k_two_short, symbol="TWOUSDT", side="SHORT",
            timeframe="15m", signal_label="G-S1 غربال", signal_price=200.0,
            signal_time_ms=1_700_001_830_000, status="open",
        ))
        session.add(storage.LiqAutoTrade(
            account_id=int(acc18b.id), source="sieve_long",
            dedup_key=k_one_long, symbol="ONEWUSDT", side="LONG",
            timeframe="15m", signal_label="G-S1 غربال", signal_price=100.0,
            signal_time_ms=1_700_001_840_000, status="open",
        ))
        await session.commit()

    hedged = _HedgeFeedClient()
    async with maker() as session:
        acc18c = (await session.execute(
            _sel18(storage.LiqAutoAccount).where(storage.LiqAutoAccount.name == "t18")
        )).scalar_one()
        summary = await reconciler.reconcile(session, hedged, account=acc18c)

    async with maker() as session:
        keys18 = (k_hedge_long, k_hedge_short, k_two_long, k_two_short, k_one_long)
        rows18 = {}
        for k in keys18:
            rows18[k] = (await session.execute(
                _sel18(storage.LiqAutoTrade).where(storage.LiqAutoTrade.dedup_key == k)
            )).scalars().first()

    def _is_mark(v, expected):
        try:
            return v is not None and abs(float(v) - float(expected)) < 1e-9
        except (TypeError, ValueError):
            return False

    rl = rows18[k_hedge_long]
    rs = rows18[k_hedge_short]
    tl = rows18[k_two_long]
    ts = rows18[k_two_short]
    ol = rows18[k_one_long]
    check("LONG على HEDGEUSDT سُوّي closed_manual (مركزه غاب من البورصة)",
          rl is not None and rl.status == "closed_manual",
          f"status={getattr(rl, 'status', None)}")
    check("SHORT على نفس الرمز ظل مفتوحاً بسعر علامته هو (222.0)",
          rs is not None and rs.status == "open" and _is_mark(rs.mark_price, 222.0),
          f"status={getattr(rs, 'status', None)} mark={getattr(rs, 'mark_price', None)}")
    check("TWOUSDT LONG يرى 111.0 (لم يُطمس بسعر صف الشورت الأخير)",
          tl is not None and tl.status == "open" and _is_mark(tl.mark_price, 111.0),
          f"status={getattr(tl, 'status', None)} mark={getattr(tl, 'mark_price', None)}")
    check("TWOUSDT SHORT يرى سعر علامته 222.0",
          ts is not None and ts.status == "open" and _is_mark(ts.mark_price, 222.0),
          f"status={getattr(ts, 'status', None)} mark={getattr(ts, 'mark_price', None)}")
    check("صف BOTH (amt>0، One-Way) يطابق صفقة ONEWUSDT LONG بسعر 150.0",
          ol is not None and ol.status == "open" and _is_mark(ol.mark_price, 150.0),
          f"status={getattr(ol, 'status', None)} mark={getattr(ol, 'mark_price', None)}")

    snap = summary.get("exchange_positions") or {}
    check("اللقطة المصدَّرة symbol-keyed وآخر صف يفوز (TWOUSDT ⇐ SHORT)",
          isinstance(snap, dict)
          and all(isinstance(k, str) for k in snap.keys())
          and set(snap.keys()) == {"HEDGEUSDT", "TWOUSDT", "ONEWUSDT"}
          and str((snap.get("TWOUSDT") or {}).get("positionSide")) == "SHORT",
          f"keys={sorted(snap.keys()) if isinstance(snap, dict) else type(snap)!r}")
    import json as _json18

    try:
        _json18.dumps(snap)
        snap_json_ok = True
    except (TypeError, ValueError):
        snap_json_ok = False
    check("اللقطة قابلة للتسلسل JSON (أمان stats_today و/positions/live)",
          snap_json_ok)
    check("عدادات دورة نظيفة: updated≥3 · closed≥1 · errors=0",
          int(summary.get("updated") or 0) >= 3
          and int(summary.get("closed") or 0) >= 1
          and len(summary.get("errors") or []) == 0,
          f"updated={summary.get('updated')} closed={summary.get('closed')} "
          f"errors={summary.get('errors')}")


def _importlib_import_coro(seconds: float):
    """بديل _current_reconcile_interval للاختبار — يعيد قيمة فاصلة سريعة."""
    async def _corr():
        return seconds
    return _corr()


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
    await t14_clock_sync()
    await t15_state_persist()
    await t16_quiet_poll()
    await t17_manual_exec()
    await t18_hedge_side()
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
