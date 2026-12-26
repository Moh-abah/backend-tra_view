# app/services/radar_gates.py
"""✅ R70 §4.4 — بوابتا التأهيل للحارة (حسابات نقية — لا حالة داخلية).

البوابة 1 — بوابة الهيكل (الزقزاج) على فريم المسح (15m ديفولت):
  نواة الزقزاق الموحدة القائمة (luxalgo_state_machine — نفس نواة أسرة
  الاستراتيجيات) بمحاور مؤكدة فقط. القاعدة الصارمة (شرطان معاً):
    آخر قمة مؤكدة أعلى من قمتها السابقة ∧ آخر قاع مؤكد أعلى من قاعه السابق
  وكسر أحدهما (قاع أدنى أو قمة أدنى — أي واحد وحده) = مغادرة فورية (§4.5).

البوابة 2 — بوابة الرصّة (EMA الصلبة) على شموع الإطار الأعلى (60m الموثق):
  EMA(50) > EMA(100) > EMA(200) > EMA(350) > EMA(500) افتراضياً —
  لا تظهر عملة في HOT أبداً قبلها (قرار المالك الصارم).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence


def _clean(v) -> Optional[float]:
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _extract_arrays(candles: Sequence[Any]):
    """تطبيع الشموع إلى (closes, highs, lows) — يقبل dict/كائنات الصفوف."""
    closes: List[Optional[float]] = []
    highs: List[Optional[float]] = []
    lows: List[Optional[float]] = []
    for cd in candles or []:
        if isinstance(cd, dict):
            closes.append(_clean(cd.get("close")))
            highs.append(_clean(cd.get("high")))
            lows.append(_clean(cd.get("low")))
        else:
            closes.append(_clean(getattr(cd, "close", None)))
            highs.append(_clean(getattr(cd, "high", None)))
            lows.append(_clean(getattr(cd, "low", None)))
    return closes, highs, lows


# ---------------------------------------------------------------------------
# البوابة 1 — الزقزاق (نفس نواة أسرة الاستراتيجيات — محاور مؤكدة فقط)
# ---------------------------------------------------------------------------
def evaluate_gate1(
    candles: Sequence[Any], zigzag_length: int = 226,
    tolerance_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """تقييم بوابة الهيكل على شموع فريم المسح.

    Returns:
        {passed, last_high, prev_high, last_low, prev_low,
         broke_structure, reason, pivots_count}
        broke_structure=True يعني كسر الهيكل (قاع أدنى أو قمة أدنى) —
        مغادرة الحارة فورية (§4.5) حتى لو كانت البوابة مجتازة سابقاً.
    """
    closes, highs, lows = _extract_arrays(candles)
    n = len(closes)
    out = {
        "passed": False, "last_high": None, "prev_high": None,
        "last_low": None, "prev_low": None, "broke_structure": False,
        "reason": "no_data", "pivots_count": 0,
    }
    if n < max(int(zigzag_length) * 3, 60):
        out["reason"] = "insufficient_candles"
        return out
    from app.services.indicators.zigzag_fib_core import luxalgo_state_machine

    confirmed, _ = luxalgo_state_machine(closes, highs, lows, int(zigzag_length))
    out["pivots_count"] = len(confirmed)
    tops = [p for p in confirmed if p.get("kind") == "top" and _clean(p.get("price")) is not None]
    bottoms = [p for p in confirmed if p.get("kind") == "bottom" and _clean(p.get("price")) is not None]
    if len(tops) < 2 or len(bottoms) < 2:
        out["reason"] = "insufficient_pivots"
        return out
    last_high = _clean(tops[-1]["price"])
    prev_high = _clean(tops[-2]["price"])
    last_low = _clean(bottoms[-1]["price"])
    prev_low = _clean(bottoms[-2]["price"])
    out.update({
        "last_high": last_high, "prev_high": prev_high,
        "last_low": last_low, "prev_low": prev_low,
    })
    tol = (tolerance_pct or 0.0) / 100.0

    hh = last_high > prev_high * (1.0 + tol) if (last_high is not None and prev_high is not None) else False
    hl = last_low > prev_low * (1.0 + tol) if (last_low is not None and prev_low is not None) else False
    lower_low = last_low < prev_low * (1.0 - tol) if (last_low is not None and prev_low is not None) else False
    lower_high = last_high < prev_high * (1.0 - tol) if (last_high is not None and prev_high is not None) else False
    # كسر الهيكل: قاع أدنى أو قمة أدنى — أي واحد وحده يكسر (§4.5)
    out["broke_structure"] = bool(lower_low or lower_high)
    out["passed"] = bool(hh and hl)
    if out["passed"]:
        out["reason"] = "hh_and_hl"
    elif lower_low and lower_high:
        out["reason"] = "lower_low_and_lower_high"
    elif lower_low:
        out["reason"] = "lower_low"
    elif lower_high:
        out["reason"] = "lower_high"
    else:
        out["reason"] = "structure_not_confirmed"
    return out


# ---------------------------------------------------------------------------
# البوابة 2 — رصّة EMA على شموع الإطار الأعلى
# ---------------------------------------------------------------------------
def ema_series(values: Sequence[Optional[float]], period: int) -> List[Optional[float]]:
    """EMA قياسية (SPAN=period · adjust=False) — نفس الحساب التقليدي."""
    p = max(1, int(period))
    out: List[Optional[float]] = []
    alpha = 2.0 / (p + 1.0)
    prev: Optional[float] = None
    warmup = 0
    for v in values:
        if v is None:
            out.append(prev)  # ثبات آخر قيمة عند فجوة (لا انقطاع)
            continue
        if prev is None:
            prev = v
            warmup = 1
        else:
            warmup += 1
            prev = alpha * v + (1.0 - alpha) * prev
        out.append(prev if warmup >= p else None)
    return out


def evaluate_gate2(
    candles: Sequence[Any],
    ema_periods: Sequence[int] = (50, 100, 200, 350, 500),
    ordering: str = "strict_full",
    min_seats: Optional[int] = None,
) -> Dict[str, Any]:
    """تقييم بوابة الرصّة على شموع الإطار الأعلى.

    strict_full: رصّة كاملة صاعدة — كل EMA أقصر فوق الأطول بالترتيب الحرفي.
    min_seats: على الأقل min_seats مقعداً متتالياً بترتيبها الصحيح.
    """
    closes, _, _ = _extract_arrays(candles)
    periods = [int(p) for p in (ema_periods or []) if int(p) > 0]
    out: Dict[str, Any] = {
        "passed": False, "ema_values": [], "reason": "no_data",
    }
    if not periods or not closes:
        return out
    max_period = max(periods)
    if len(closes) < max_period:
        out["reason"] = "insufficient_candles"
        return out
    series = {p: ema_series(closes, p) for p in periods}
    last_vals = []
    ok_all = True
    for p in periods:
        v = series[p][-1] if series[p] else None
        if v is None:
            ok_all = False
        last_vals.append({"period": p, "value": v})
    out["ema_values"] = last_vals
    vals = [x["value"] for x in last_vals]
    if any(v is None for v in vals):
        out["reason"] = "ema_warmup_incomplete"
        return out
    if ordering == "min_seats":
        seats_needed = max(2, int(min_seats or 2))
        # عدد المقاعد المتتالية الصحيحة (زوجاً زوجاً بالترتيب المعلن)
        correct_pairs = sum(
            1 for i in range(len(vals) - 1) if vals[i] > vals[i + 1]
        )
        out["passed"] = bool(correct_pairs >= seats_needed - 1)
        out["reason"] = ("min_seats_ok" if out["passed"]
                         else f"only_{correct_pairs}_correct_pairs")
        return out
    # strict_full — الرصّة الكاملة بالترتيب الحرفي
    out["passed"] = all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))
    out["reason"] = "stack_full_bullish" if out["passed"] else "stack_broken"
    return out


__all__ = ["evaluate_gate1", "evaluate_gate2", "ema_series"]


# ===========================================================================
# ✅ RADAR-RM1-2545 — القمع السداسي الحي (كل النوى = محركات الإنتاج بت-بت)
# ===========================================================================
# الوثيقة: ترقية الماسح الحي (RADAR) إلى استراتيجية #10002545.
# المرجع الحرفي: تكوين الاختبار #10002545 (+18.75% · WR 80%).
#
# القمع (كل المؤشرات حية لحظية LIVE1 — لا صيغ معاد اختراعها):
#   COLD  ← البوابة 1: تجاوز قمة أدنى قاع LL (زقزاق 15m طول 100 ·
#                        شمعتان خضراوان · LL-RELOCK1)  [evaluate_rm1_gate1_ll]
#         ← البوابة 2: close > EMA 50 ∧ 100 ∧ 200 على 60m بلا أي ترتيب
#                        (hierarchical · base=999)       [evaluate_rm1_gate2_ema_price]
#   HOT   ← البوابة 3: RSI 1H(14/14/2) > RSI 1D(10/14/2) ∧ كلاهما > 50 ∧
#                        كلاهما > MAه + إمساك RSI-HOLD-ZZ1 حتى محور زقزاق
#                        [lmr_gates · rsi_cross_hold_until_zz_pivot=true]
#         ← البوابة 4: MACD 3D(5/11/4) > إشارته ∧ MACD 1D(12/26/4) > إشارته
#                        ∧ MACD 3D > MACD 1D (بغض النظر عن الصفر)
#         ← البوابة 5: MACD 4h(12/26/4) > إشارته ∧ MACD 1h(12/26/4) > إشارته
#         ← البوابة 6: close > ind_trf_p200_upper على 1m (تُجلب 1m لمن اجتاز
#                        1→5 فقط — توفير الموارد الصارم)
#         ← بوابة التريلينق الشرطية TRAIL-RECLAIM-PERSIST1 (للعملات النشطة
#                        ذات الخروج التريلينقي السابق فقط)
#         ← إشارة الخروج الحية: MACD 4h ∧ 1h سلبيان معاً دقيقتين متتاليتين
#                        (exit_macd_neg_bars=2 ⇒ MACD_4H_1H_NEG_2M)
#
# عزل القديم: evaluate_gate1/evaluate_gate2 (HH ∧ HL + رصة 50>100>200>350>500)
# باقيتان حرفياً بت-بت للوضع legacy_hh_hl_ema — لا حذف ولا تعديل (أمر المالك).
# ===========================================================================

RM1_PROFILE = "rm1_2545"
LEGACY_PROFILE = "legacy_hh_hl_ema"

#: تسمية الاستراتيجية في RadarSignal وعمود strategy (C8)
RM1_STRATEGY_LABEL = "RADAR-RM1-2545"
#: فريم التنفيذ والفحص الحي — إلزامي 1m حرفياً كما في #10002545
RM1_TIMEFRAME = "1m"

#: معاملات البوابة 1 — تجاوز قمة أدنى قاع LL (زقزاق 15m · luxalgo · 100)
RM1_LL_PARAMS: Dict[str, Any] = dict(
    length=100,
    mode="luxalgo",
    zone_mode="ll_high_break",
    structure_resolution="15m",
    ll_break_bars=2,
    ll_break_require_green=True,
)

#: معاملات البوابة 2 — السعر فوق الثلاثة بلا ترتيب (60m = 1h)
RM1_EMA_LENGTHS = (50, 100, 200)
RM1_EMA_MODE = "hierarchical"
RM1_EMA_BASE = 999

#: معاملات البوابة 6 — الترند الفركتالي p200 على فريم الدقيقة
RM1_TRF_PERIODS = (50, 100, 200, 350)
RM1_TRF_WINDOW = 1200

#: بوابة التريلينق — شمعتان خضراوان متتاليتان فوق الخط المرجعي
RM1_TRAILING_RECLAIM_BARS = 2

#: معاملات lmr_gates الحرفية لـ #10002545 (البوابات 3 + 4 + 5 + إشارة الخروج)
RM1_LMR_PARAMS: Dict[str, Any] = dict(
    # البوابة 4 — الماكد الكبرى الحية
    macd_upper_timeframe="3D", macd_upper_fast=5, macd_upper_slow=11,
    macd_upper_signal=4,
    macd_lower_timeframe="1D", macd_lower_fast=12, macd_lower_slow=26,
    macd_lower_signal=4,
    macd_require_above_signal=True,   # فوق خط الإشارة (بغض النظر عن الصفر)
    macd_require_positive=False,
    # RSI البطيء (يستخدمه macd_rsi العائلة القديمة داخل الوحدة نفسها)
    rsi_timeframe="1D", rsi_period=10, rsi_ma_length=14, rsi_bb_std=2.0,
    rsi_level=50.0, rsi_require_above_ma=True,
    # البوابة 3 — RSI 1H/1D الحي + إمساك الإشارة حتى محور زقزاق جديد
    rsi_cross_enabled=True,
    rsi_cross_fast_timeframe="1h", rsi_cross_fast_period=14,
    rsi_cross_fast_ma_length=14, rsi_cross_fast_bb_std=2.0,
    rsi_cross_slow_timeframe="1D", rsi_cross_slow_period=10,
    rsi_cross_slow_ma_length=14, rsi_cross_slow_bb_std=2.0,
    rsi_cross_hold_until_zz_pivot=True,
    htf_mode="live", warmup_days=180,
    # إشارة الخروج الحية — MACD 4h/1h سلبيان دقيقتين متتاليتين
    exit_macd_enabled=True,
    exit_macd_1_timeframe="4h", exit_macd_1_fast=12, exit_macd_1_slow=26,
    exit_macd_1_signal=4,
    exit_macd_2_timeframe="1h", exit_macd_2_fast=12, exit_macd_2_slow=26,
    exit_macd_2_signal=4,
    exit_macd_neg_bars=2,
    # البوابة 5 — ماكدا الدخول السريعان الحيان
    entry_macd_enabled=True,
    entry_macd_1_timeframe="4h", entry_macd_1_fast=12, entry_macd_1_slow=26,
    entry_macd_1_signal=4,
    entry_macd_2_timeframe="1h", entry_macd_2_fast=12, entry_macd_2_slow=26,
    entry_macd_2_signal=4,
)

#: عقد إدارة الصفقة المرفق بكل إشارة (بنسب #10002545 حرفياً)
RM1_RISK_PROFILE: Dict[str, Any] = {
    "trailing_stop_percent": 10.0,
    "trailing_reclaim_gate": True,
    "trailing_reclaim_bars": 2,
    "trailing_reclaim_require_green": True,
    "trailing_reclaim_persist": True,
    "trailing_reclaim_auto_buy": True,
    "take_profit_splits": [
        {"gain_percent": 5.0, "size_percent": 25.0, "name": "TP1 +5% (25%)"},
        {"gain_percent": 10.0, "size_percent": 25.0, "name": "TP2 +10% (25%)"},
        {"gain_percent": 15.0, "size_percent": 25.0, "name": "TP3 +15% (25%)"},
    ],
}

#: خرائط الفريمات للسياقات القانونية في lmr_gates (60/240/1D/3D)
RM1_CONTEXT_LABELS = {"1h": "60", "4h": "240", "1d": "1D", "3d": "3D"}


def _rm1_norm_candles(candles: Sequence[Any]) -> List[Dict[str, Any]]:
    """تطبيع الشموع إلى [{time, open, high, low, close, volume}] (أرقام نقية).

    يقبل: قوائم حلقات الماسح ({open_time, ...}) وصيغ المحركات ({time, ...})
    وأي كائنات لها السمات نفسها — بلا تعديل المصدر.
    """
    out: List[Dict[str, Any]] = []
    for cd in candles or []:
        if isinstance(cd, dict):
            t = cd.get("time")
            if t is None:
                t = cd.get("timestamp")
            if t is None:
                t = cd.get("open_time")
            if t is None:
                t = cd.get("date")
            out.append({
                "time": t,
                "open": _clean(cd.get("open")),
                "high": _clean(cd.get("high")),
                "low": _clean(cd.get("low")),
                "close": _clean(cd.get("close")),
                "volume": _clean(cd.get("volume")),
            })
        else:
            t = getattr(cd, "time", None)
            if t is None:
                t = getattr(cd, "open_time", None)
            out.append({
                "time": t,
                "open": _clean(getattr(cd, "open", None)),
                "high": _clean(getattr(cd, "high", None)),
                "low": _clean(getattr(cd, "low", None)),
                "close": _clean(getattr(cd, "close", None)),
                "volume": _clean(getattr(cd, "volume", None)),
            })
    return [c for c in out if c.get("time") is not None and c.get("close") is not None]


def _rm1_last(series: Optional[Sequence[Any]]) -> Any:
    """آخر قيمة سلسلة (أو None)."""
    if not series:
        return None
    v = series[-1]
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def rm1_trailing_reclaim_defaults() -> Dict[str, Any]:
    """حالة التريلينق المحايدة لعملة بلا خروج تريلينقي سابق (§2.8)."""
    return {
        "active": False, "locked": False, "ref_price": None,
        "consec_green": 0, "ll_level_at_lock": None, "last_exit_at": None,
        "locked_at_ms": None, "line_id": None, "superseded_by": None,
    }


def evaluate_rm1_trailing_reclaim(
    trailing_state: Optional[Dict[str, Any]],
    candles_1m: Sequence[Any],
    ll_level: Optional[float],
    now_ms: Optional[int] = None,
    last_zz_pivot_confirm_ms: Optional[int] = None,
) -> "Tuple[bool, Dict[str, Any], Dict[str, Any]]":
    """بوابة التريلينق الشرطية TRAIL-RECLAIM-PERSIST1 (على شموع الدقيقة).

    تتفعّل فقط للعملات ذات الخروج التريلينقي السابق (active=True):
      · القفل: إغلاق شمعتين خضراوين متتاليتين (close > open ∧ close > ref_price)
        فوق ref_price يفك القفل (consec ≥ RM1_TRAILING_RECLAIM_BARS).
      · الثبات (persist=True): أي إغلاق تحت ref_price يعيد القفل فوراً.
      · الإلغاء النهائي: تكوّن مستوى LL جديد (ll_level ≠ ll_level_at_lock)
        ⇒ superseded_by_ll — أو ولادة خط تريلينق جديد (تُحدّث الحالة
        بالكامل من نقطة API — line_id جديد ⇒ البوابة محايدة).
    العملة الجديدة (active=False): البوابة محايدة (passed=True).

    يعيد: (passed, new_state, detail) — new_state للثبات في
    RadarCoinState.trailing_reclaim_state (إعادة مشي كاملة من لحظة القفل —
    deterministic idempotent بلا حالة متسربة).
    """
    st = dict(trailing_state or {})
    if not st.get("active"):
        d = {"passed": True, "reason": "no_prior_trailing_exit",
             "active": False, "locked": False, "ref_price": None,
             "consec_green": 0, "ll_level_at_lock": st.get("ll_level_at_lock"),
             "last_exit_at": st.get("last_exit_at")}
        return True, {**rm1_trailing_reclaim_defaults(),
                      "ll_level_at_lock": st.get("ll_level_at_lock"),
                      "last_exit_at": st.get("last_exit_at")}, d

    ref = _clean(st.get("ref_price"))
    detail: Dict[str, Any] = {
        "active": True, "ref_price": ref,
        "ll_level_at_lock": _clean(st.get("ll_level_at_lock")),
        "last_exit_at": st.get("last_exit_at"),
    }
    if ref is None:
        ns = {**st, "active": False, "superseded_by": "state_missing_ref"}
        detail.update(passed=True, reason="state_missing_ref_neutral")
        return True, ns, detail

    # (2) الإلغاء عند تكوّن مستوى LL جديد (ll_level المرجعي الحي تغيّر)
    ll_now = _clean(ll_level)
    ll_lock = _clean(st.get("ll_level_at_lock"))
    if ll_now is not None and ll_lock is not None and abs(ll_now - ll_lock) > 1e-12:
        ns = {**st, "active": False, "locked": False, "consec_green": 0,
              "superseded_by": "ll_level_change"}
        detail.update(passed=True, reason="superseded_by_ll",
                      locked=False, consec_green=0)
        return True, ns, detail

    # (2-ب) ✅ TRAIL-RECLAIM-ZZ15M-CANCEL1 (أمر صاحب القرار 2026-12-26):
    # تكوّن أول ضلع زقزاق 15m جديد (قمة أو قاع مؤكد) بعد لحظة قفل التريلينق يُبطل القفل فوراً!
    _zz_now_ms = int(last_zz_pivot_confirm_ms) if last_zz_pivot_confirm_ms is not None else None
    _zz_lock_ms = st.get("zz_pivot_confirm_ms_at_lock")
    _lk_ms_chk = st.get("locked_at_ms") or st.get("last_exit_at")
    if _zz_now_ms is not None and (
        (_zz_lock_ms is not None and _zz_now_ms > int(_zz_lock_ms))
        or (_lk_ms_chk is not None and _zz_now_ms > int(_lk_ms_chk))
    ):
        ns = {**st, "active": False, "locked": False, "consec_green": 0,
              "superseded_by": "zigzag_15m_pivot"}
        detail.update(passed=True, reason="superseded_by_zigzag",
                      locked=False, consec_green=0,
                      zz_pivot_confirm_ms=_zz_now_ms)
        return True, ns, detail

    # مشي آلة الحالة على شموع 1m المغلقة فعلياً بعد لحظة القفل (re-walk deterministic)
    # ✅ TRAIL-RECLAIM-BUGFIX1:
    #   1) عند إعادة المشي من locked_at_ms نبدأ دائماً بـ consec = 0 (كان يحمل consec السابق فيتضاعف 191/377 ويفك القفل بشمعة واحدة!).
    #   2) نستبعد الشمعة الجارية غير المغلقة (t + 60_000 > cur_ms) حتى لا يفك القفل بعد 13–28 ثانية من التريلينق!
    locked_at_ms = st.get("locked_at_ms") or st.get("last_exit_at")
    import time as _time
    cur_ms = int(now_ms) if now_ms is not None else int(_time.time() * 1000)
    bars = _rm1_norm_candles(candles_1m)
    if locked_at_ms is not None:
        bars = [
            c for c in bars
            if (c.get("time") or 0) > int(locked_at_ms)
            and (int(c.get("time") or 0) + 60_000) <= cur_ms
        ]
    locked = True if locked_at_ms is not None else bool(st.get("locked", True))
    consec = 0 if locked_at_ms is not None else (int(st.get("consec_green") or 0) if locked else 0)
    unlock_bar_time: Optional[int] = None
    for c in bars:
        t, o, cl = c.get("time"), c.get("open"), c.get("close")
        if cl is None or t is None:
            continue
        cl = float(cl)
        if cl < float(ref):
            # persist=True — عودة تحت الخط ⇒ إعادة قفل فورية
            locked = True
            consec = 0
        elif locked and o is not None and cl > float(o) and cl > float(ref):
            consec += 1
            if consec >= RM1_TRAILING_RECLAIM_BARS:
                locked = False
                unlock_bar_time = int(t)
        elif locked:
            consec = 0  # شمعة غير خضراء فوق الخط تكسر تتابع الخضرة
    ns = {**st, "locked": bool(locked), "consec_green": int(consec),
          "unlock_bar_time": unlock_bar_time}
    passed = not locked
    reason = ("reclaimed_2_green" if passed
              else "locked_waiting_2_green_above_ref")
    detail.update(passed=passed, locked=bool(locked),
                  consec_green=int(consec), reason=reason,
                  unlock_bar_time=unlock_bar_time)
    return passed, ns, detail


# ---------------------------------------------------------------------------
# البوابة 1 — تجاوز قمة أدنى قاع LL (زقزاق 15m · luxalgo · طول 100)
# ---------------------------------------------------------------------------
def _eval_ll_break_1m(
    candles_1m: Sequence[Any],
    ll_level: Optional[float],
    *,
    break_bars: int = 2,
    require_green: bool = True,
) -> Dict[str, Any]:
    """✅ LL-BREAK-1M-FIX1 — فحص اختراق خط LL (المرسوم من 15m) على شموع الدقيقة 1m بت-بت مع الباك-تست.

    القاعدة الحرفية:
      - أي إغلاق 1m تحت ll_level ⇒ zone_on = False و consec = 0 (LL-RELOCK1).
      - إغلاق 1m >= ll_level (وخضراء close > open إذا require_green=True) ⇒ consec += 1.
      - عند consec >= break_bars (افتراضياً 2) ⇒ zone_on = True (تفتح البوابة خلال دقيقتين لا 30 دقيقة!).
    """
    c1 = _rm1_norm_candles(candles_1m)
    if ll_level is None:
        return {"passed": False, "zone_on": 0.0, "consec_green_1m": 0, "close": (c1[-1].get("close") if c1 else None), "reason": "ll_not_armed"}
    if not c1:
        return {"passed": False, "zone_on": 0.0, "consec_green_1m": 0, "close": None, "reason": "ll_1m_no_candles"}
    lvl = float(ll_level)
    need = max(1, int(break_bars or 2))
    zone_on = False
    consec = 0
    for b in c1:
        cl = float(b.get("close") or 0.0)
        op = float(b.get("open") or 0.0)
        if cl < lvl:
            zone_on = False
            consec = 0
        else:
            is_green = (cl > op)
            if (not require_green) or is_green:
                consec += 1
                if consec >= need:
                    zone_on = True
            else:
                if not zone_on:
                    consec = 0
    last_cl = float(c1[-1].get("close") or 0.0)
    return {
        "passed": bool(zone_on),
        "zone_on": 1.0 if zone_on else 0.0,
        "consec_green_1m": int(consec),
        "close": last_cl,
        "reason": ("ll_1m_break_open" if zone_on else ("ll_1m_waiting_2_green" if last_cl >= lvl else "ll_1m_below_level")),
    }


def evaluate_rm1_gate1_ll(
    candles_15m: Sequence[Any],
    *,
    length: int = 100,
    mode: str = "luxalgo",
    zone_mode: str = "ll_high_break",
    structure_resolution: Optional[str] = "15m",
    ll_break_bars: int = 2,
    ll_break_require_green: bool = True,
    min_candles: Optional[int] = None,
    live_close: Optional[float] = None,
    allow_live_break_promote: bool = False,
    candles_1m: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """بوابة LL على شموع 15m — نواة ll_high_break الإنتاجية بت-بت.

    القاعدة (حرفياً كما في #10002545):
      · زقزاق 15m طول 100 (mode=luxalgo) — محاور مؤكدة فقط.
      · ll_level = قمة الساق التي تحمل أدنى قاع (LL) — مسلّح عند موجات
        الهبوط المؤكدة (LH ∧ LL أو قاع أعمق داخل المنطقة الممنوعة).
      · النجاح: إغلاق شمعتين خضراوين متتاليتين (ll_break_bars=2 ·
        require_green=True) عند مستوى ll_level أو فوقه ⇒ zone_on=1.
      · LL-RELOCK1: أي إغلاق تحت ll_level يعيد قفل البوابة فوراً
        (zone_on=0) — داخل النواة نفسها (LL-PEAK-FIX1 · LL-RELOCK1).

    Returns:
        {passed, zone_on, ll_level, close, reason, pivots,
         pivots_confirmed_bars, window_candles, candles_used, engine}
        — pivots_confirmed_bars = أشرطة تأكيد المحاور بإحداثيات شموع 15m
        (لضخها في سياق إمساك RSI للقمع السريع).
    """
    candles = _rm1_norm_candles(candles_15m)
    n = len(candles)
    out: Dict[str, Any] = {
        "passed": False, "zone_on": 0.0, "ll_level": None, "close": None,
        "reason": "no_candles", "pivots": [], "pivots_confirmed_bars": [],
        "window_candles": n, "candles_used": n, "engine": "zzfetqe",
    }
    need = int(min_candles or max(int(length) * 3, 60))
    if n < need:
        out["reason"] = "insufficient_candles"
        return out
    from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
        zigzag_fib_e2e_trendy_quantum_ema,
    )

    try:
        res = zigzag_fib_e2e_trendy_quantum_ema(
            candles, length=int(length), mode=str(mode),
            zone_mode=str(zone_mode),
            structure_resolution=structure_resolution,
            ll_break_bars=int(ll_break_bars),
            ll_break_require_green=bool(ll_break_require_green),
        )
    except Exception:  # noqa: BLE001 — بوابة: فشل المحرك = بوابات مغلقة
        out["reason"] = "engine_error"
        return out
    series = (res or {}).get("series") or {}
    zone_on = list(series.get("zzfetqe_zone_on") or [])
    llv = list(series.get("zzfetqe_ll_gate_level") or [])
    if not zone_on:
        out["reason"] = "no_series"
        return out
    pivots = list((res or {}).get("pivots") or [])
    conf_bars: List[int] = []
    for p in pivots:
        b = p.get("confirmed_at_bar")
        if b is None:
            continue
        try:
            i = int(b)
        except (TypeError, ValueError):
            continue
        if 0 <= i < n:
            conf_bars.append(i)
    conf_bars = sorted(set(conf_bars))
    zo = _rm1_last(zone_on)
    lvl = _rm1_last(llv)
    _last_zz_confirm_ms: Optional[int] = None
    if conf_bars:
        _lcb = conf_bars[-1]
        _lt_raw = candles[_lcb].get("time")
        if _lt_raw is not None:
            _lt_i = int(_lt_raw)
            _lt_ms = _lt_i * 1000 if 0 < _lt_i < 10_000_000_000 else _lt_i
            _last_zz_confirm_ms = _lt_ms + 15 * 60_000
    out.update({
        "zone_on": float(zo) if zo is not None else 0.0,
        "ll_level": _clean(lvl),
        "close": candles[-1].get("close"),
        "pivots": pivots,
        "pivots_confirmed_bars": conf_bars,
        "last_zz_pivot_confirm_ms": _last_zz_confirm_ms,
    })
    out["passed"] = bool(zo is not None and float(zo) > 0.5)
    if out["passed"]:
        out["reason"] = "ll_break_open"
    elif lvl is not None:
        out["reason"] = "ll_gate_locked"
    else:
        out["reason"] = "ll_not_armed"

    # ✅ LL-BREAK-1M-FIX1:
    # 1) إذا توفرت شموع 1m: الفحص الحاكم لـ 2 شمعة خضراء 1m فوق ll_level (دقيقتان بدل 30 دقيقة!)
    # 2) وإذا كنا في الترقية السريعة COLD→HOT على 15m وكان السعر الحي >= ll_level: نرقّيها لـ HOT فوراً لتُفحص على 1m!
    lvl_clean = out.get("ll_level")
    if candles_1m and lvl_clean is not None:
        br1 = _eval_ll_break_1m(
            candles_1m, lvl_clean,
            break_bars=int(ll_break_bars), require_green=bool(ll_break_require_green),
        )
        out["passed"] = bool(br1["passed"])
        out["zone_on"] = float(br1["zone_on"])
        out["consec_green_1m"] = int(br1["consec_green_1m"])
        out["computed_on"] = "15m_ll_1m_break"
        if br1.get("close") is not None:
            out["close"] = br1["close"]
        out["reason"] = br1["reason"]
    elif allow_live_break_promote and (not out["passed"]) and lvl_clean is not None:
        _lc = _clean(live_close)
        if _lc is not None and _lc >= float(lvl_clean):
            out["passed"] = True
            out["zone_on"] = 1.0
            out["close"] = _lc
            out["computed_on"] = "15m_ll_live_promote"
            out["reason"] = "ll_live_above_level_promote_1m"
    return out


# ---------------------------------------------------------------------------
# البوابة 2 — السعر فوق EMA 50/100/200 على 60m بلا أي ترتيب
# ---------------------------------------------------------------------------
def evaluate_rm1_gate2_ema_price(
    candles_60m: Sequence[Any],
    live_close: Optional[float] = None,
    *,
    ema_lengths: Sequence[int] = RM1_EMA_LENGTHS,
    mode: str = RM1_EMA_MODE,
    base: int = RM1_EMA_BASE,
) -> Dict[str, Any]:
    """بوابة الرصّة السعرية على شموع 60m (1h) — hierarchical · base=999.

    base=999 يعفي الثلاثة 50/100/200 من أي شرط ترتيب بينهم ويُبقي حصراً
    شرط السعر (price_ok): close الحي فوق الثلاثة جميعاً — حرفياً كما في
    #10002545 (ema_stack_mode=hierarchical · ema_stack_base=999).

    الإسقاط الحي (LIVE1): المتوسطات تُحدَّث خطوة واحدة بالشمعة الجارية —
    نُلحق close الحي كشمعة تشكيل ثم نقرأ حكم آخر شريط من النواة القياسية
    compute_ema_stack_gate (إعادة استخدام كامل — لا صيغ معاد اختراعها).
    """
    candles = _rm1_norm_candles(candles_60m)
    closes: List[Optional[float]] = [c.get("close") for c in candles]
    if live_close is None and closes:
        live_close = closes[-1]
    out: Dict[str, Any] = {
        "passed": False, "close": None, "ema_50": None,
        "ema_100": None, "ema_200": None, "reason": "no_candles",
        "ema_values": [],
    }
    if not closes:
        return out
    closes_live = list(closes)
    if live_close is not None:
        closes_live.append(float(live_close))
    periods = [int(p) for p in (ema_lengths or []) if int(p) > 0]
    if not periods:
        out["reason"] = "no_periods"
        return out
    # ✅ EMA-PARTIAL-READY1: عدم اكتمال 200 شمعة ساعة (عدم تكوّن EMA 200 مثلاً)
    # لا يمنع الصفقة — تُفحَص المتوسطات المتكوّنة فعلياً فقط داخل compute_ema_stack_gate.
    from app.services.indicators.ema_stack_gate import compute_ema_stack_gate

    ema_values: Dict[int, List[Optional[float]]] = {
        p: ema_series(closes_live, p) for p in periods
    }
    gate = compute_ema_stack_gate(closes_live, ema_values, mode=mode, base=base)
    ok = list((gate or {}).get("ok") or [])
    ready = list((gate or {}).get("ready") or [])
    price_ok = list((gate or {}).get("price_ok") or [])
    last_vals = [{"period": p, "value": _rm1_last(ema_values[p])} for p in periods]
    out["ema_values"] = last_vals
    out["close"] = closes_live[-1]
    by_p = {int(x["period"]): x["value"] for x in last_vals}
    out.update({
        "ema_50": by_p.get(50), "ema_100": by_p.get(100),
        "ema_200": by_p.get(200),
    })
    if not ok or not ready or _rm1_last(ready) is None or float(_rm1_last(ready)) < 0.5:
        out["reason"] = "ema_warmup_incomplete"
        return out
    if _rm1_last(ok) is not None and float(_rm1_last(ok)) > 0.5:
        out["passed"] = True
        formed_cnt = sum(1 for x in last_vals if x["value"] is not None)
        if formed_cnt == len(last_vals):
            out["reason"] = "price_above_all_emas"
        elif formed_cnt > 0:
            out["reason"] = "price_above_formed_emas"
        else:
            out["reason"] = "no_emas_formed_yet_pass"
        return out
    # تشخيص دقيق: أي المتوسطات كسر السعر إغلاقها تحتها
    cl = float(closes_live[-1])
    below = [str(x["period"]) for x in last_vals
             if x["value"] is not None and cl <= float(x["value"])]
    if _rm1_last(price_ok) is not None and float(_rm1_last(price_ok)) < 0.5:
        out["reason"] = "close_below_ema_" + ("_".join(below) if below else "some")
    else:
        out["reason"] = "stack_ladder_failed"
    return out


# ---------------------------------------------------------------------------
# أدوات القمع: سياقات lmr + تشغيل الوحدة داخل try/finally صارم
# ---------------------------------------------------------------------------
import asyncio
import threading

# ✅ RADAR-RM1-2545 (Anti-Freeze Thread Safety): قفل حول سياقات lmr العامة عند التنفيذ عبر asyncio.to_thread
_LMR_CTX_LOCK = threading.Lock()
# ✅ HOT-SNIPER-TURBO3: كاش RAM لنتيجة البوابة 1 المغلقة (5000 شمعة 15m لا تتغير إلا كل 15 دقيقة!)
_G1_15M_CACHE: Dict[str, Dict[str, Any]] = {}
_G1_15M_CACHE_LOCK = threading.Lock()
_G1_15M_CACHE_MAX = 600


def _rm1_build_contexts(
    candles_1h: Sequence[Any], candles_4h: Sequence[Any],
    candles_1d: Sequence[Any], candles_3d: Sequence[Any],
) -> Dict[str, List[Dict[str, Any]]]:
    """سياقات الإحماء الحقيقية للفريمات الأعلى بتسميات lmr القانونية.

    التسميات: "60" (1h) · "240" (4h) · "1D" · "3D" — وفق _parse_resolution
    داخل overlays_lmr_gates (الشموع: {time: بداية الدلو ms, ...}).
    """
    return {
        "60": _rm1_norm_candles(candles_1h),
        "240": _rm1_norm_candles(candles_4h),
        "1D": _rm1_norm_candles(candles_1d),
        "3D": _rm1_norm_candles(candles_3d),
    }


def _rm1_run_lmr(
    base_candles: List[Dict[str, Any]],
    contexts: Dict[str, List[Dict[str, Any]]],
    pivot_confirmed_bars: Optional[Sequence[int]],
    lmr_params: Dict[str, Any],
) -> Dict[str, Any]:
    """تشغيل lmr_gates بسياقات حقيقية + محاور الزقزاق — مع مسح صارم.

    الإحماء عبر set_lmr_htf_context (شموع فريم أعلى حقيقية مغلقة قبل بداية
    النافذة) + إمساك RSI عبر set_lmr_zz_pivot_context (confirmed_at_bar) —
    كلاهما داخل try/finally بلا حالة متسربة أبداً (نفس نمط المحرك).
    """
    from app.services.indicators.overlays_lmr_gates import (
        clear_lmr_htf_context,
        clear_lmr_zz_pivot_context,
        lmr_gates,
        set_lmr_htf_context,
        set_lmr_zz_pivot_context,
    )

    with _LMR_CTX_LOCK:
        for label, cnds in (contexts or {}).items():
            if cnds:
                set_lmr_htf_context(cnds, str(label))
        if pivot_confirmed_bars is not None:
            set_lmr_zz_pivot_context(
                [int(b) for b in pivot_confirmed_bars], source="zzfetqe_rm1_2545")
        try:
            return lmr_gates(base_candles, **dict(lmr_params or RM1_LMR_PARAMS))
        finally:
            try:
                clear_lmr_htf_context()
            finally:
                clear_lmr_zz_pivot_context()


def _fast_htf_macd_bull_permissive(
    candles: Sequence[Any],
    fast_len: int,
    slow_len: int,
    sig_len: int,
    live_close: Optional[float] = None,
    *,
    grace_if_short: bool = False,
) -> Optional[bool]:
    """✅ HOT-SNIPER-TURBO3: فحص ماكد فائق السرعة (0.05ms · بلا قفل _LMR_CTX_LOCK · صفر جلب 1m).
    يستخدم OR التسامحي بين إشارة EMA وإشارة SMA حتى يستحيل رياضياً أي رفض كاذب (0% False Negative)
    مقابل lmr_gates الحاكم، مع دعم NEW-LISTING-GRACE2 للعملات الحديثة (grace_if_short=True لـ 3d/1d)."""
    closes: List[float] = []
    for c in (candles or ()):
        try:
            v = float(c["close"] if isinstance(c, dict) else getattr(c, "close"))
            if v > 0:
                closes.append(v)
        except Exception:
            continue
    if live_close is not None:
        try:
            lv = float(live_close)
            if lv > 0:
                if not closes or abs(lv - closes[-1]) > 1e-12:
                    closes.append(lv)
        except Exception:
            pass
    if len(closes) < slow_len + sig_len:
        return True if grace_if_short else False
    af = 2.0 / (fast_len + 1.0)
    as_ = 2.0 / (slow_len + 1.0)
    asig = 2.0 / (sig_len + 1.0)
    ef = closes[0]
    es = closes[0]
    macd_vals: List[float] = []
    for px in closes:
        ef = af * px + (1.0 - af) * ef
        es = as_ * px + (1.0 - as_) * es
        macd_vals.append(ef - es)
    sig_ema = macd_vals[0]
    for mv in macd_vals:
        sig_ema = asig * mv + (1.0 - asig) * sig_ema
    sig_sma = sum(macd_vals[-sig_len:]) / float(sig_len)
    last_m = macd_vals[-1]
    return bool((last_m > sig_ema) or (last_m > sig_sma))


def _rm1_series_last(res: Dict[str, Any], key: str) -> Any:
    return _rm1_last(((res or {}).get("series") or {}).get(key))


RM1_C50_RSI1D_MIN: float = 50.0
RM1_C50_RSI1D_MAX: float = 75.0
RM1_ADX_PERIOD: int = 14
RM1_ADX_MIN: float = 20.0
RM1_PPDD_PARAMS: Dict[str, Any] = {
    "timeframe": "4h",
    "pivot_lookup": 1,
    "level_source": "wick_max",
    "break_bars": 1,
    "require_green": True,
    "relock_below": True,
    "initial_open": True,
    "htf_mode": "confirmed",
}

import os

# ===========================================================================
# ✅ سجل الإصدارات المرقّمة لاستراتيجية RADAR-RM1-2545 (قابلة للتبديل بسطر واحد)
# ===========================================================================
# RM1-V1: محفوظة وموقوفة للرجوع لها لاحقاً (C50 + ADX 4h LIVE + PPDD 4h + p200)
# RM1-V2: النشطة الآن على المنظومة بأسرها — 4) بدون RSI + ADX 1h LIVE + PPDD 4h + p200 (#2896–#2900 · +254.77%)
# ✅ PUMP-GUARD1: منع الشراء إذا صعدت شمعة 1m بنسبة >= 15% (مرن عبر RM1_MAX_ENTRY_CANDLE_JUMP_PCT) + حظر 24 ساعة (مرن)
RM1_DEFAULT_MAX_JUMP_PCT: float = float(os.getenv("RM1_MAX_ENTRY_CANDLE_JUMP_PCT", "15.0"))
RM1_DEFAULT_PUMP_COOLDOWN_HOURS: float = float(os.getenv("RM1_PUMP_GUARD_COOLDOWN_HOURS", "24.0"))

RM1_STRATEGY_VERSIONS: Dict[str, Dict[str, Any]] = {
    "RM1-V1": {
        "version": "RM1-V1",
        "number": 1,
        "name": "RADAR-RM1-V1 (C50 + ADX 4h LIVE + PPDD 4h + p200)",
        "status": "paused",
        "use_rsi_gate": True,
        "adx_timeframe": "4h",
        "adx_period": 14,
        "adx_min": 20.0,
        "use_ppdd_4h": True,
        "max_entry_candle_jump_pct": RM1_DEFAULT_MAX_JUMP_PCT,
        "pump_guard_cooldown_hours": RM1_DEFAULT_PUMP_COOLDOWN_HOURS,
        "buy_reason": "ALL_8_GATES_GREEN_RM1_C50_ADX_PPDD",
        "note": "الإصدار المرجعي #1 — C50 + ADX 4h LIVE > 20 + PPDD 4h + p200 (موقوف ومحفوظ للرجوع له لاحقاً)",
    },
    "RM1-V2": {
        "version": "RM1-V2",
        "number": 2,
        "name": "RADAR-RM1-V2 (4: بدون RSI + ADX 1h LIVE + PPDD 4h + p200 + PumpGuard 15%/24h)",
        "status": "active",
        "use_rsi_gate": False,
        "adx_timeframe": "1h",
        "adx_period": 14,
        "adx_min": 20.0,
        "use_ppdd_4h": True,
        "max_entry_candle_jump_pct": RM1_DEFAULT_MAX_JUMP_PCT,
        "pump_guard_cooldown_hours": RM1_DEFAULT_PUMP_COOLDOWN_HOURS,
        "buy_reason": "ALL_GATES_GREEN_RM1_V2_NORSI_ADX1H_PPDD",
        "note": "الإصدار النشط #2 — 4) بدون RSI + ADX 1h LIVE > 20 + PPDD 4h + p200 + حارس البمب 15%/24س (#2896–#2900)",
    },
}

#: الإصدار النشط حالياً في الماسح الحي (للرجوع إلى V1 غيّره فقط إلى "RM1-V1")
RM1_ACTIVE_VERSION: str = "RM1-V2"


def get_active_rm1_version(version: Optional[str] = None) -> Dict[str, Any]:
    """إرجاع تعريف الإصدار المطلوب أو النشط حالياً من سجل RM1_STRATEGY_VERSIONS."""
    key = str(version or RM1_ACTIVE_VERSION).strip().upper()
    return dict(RM1_STRATEGY_VERSIONS.get(key) or RM1_STRATEGY_VERSIONS[RM1_ACTIVE_VERSION])


def _rm1_gate3_detail(res: Optional[Dict[str, Any]], held: bool,
                      computed_on: str) -> Dict[str, Any]:
    """تفاصيل البوابة 3 (RSI + C50 المعتمد: RSI 1H > RSI 1D ∧ 50 < RSI 1D < 75)."""
    if not res:
        return {"passed": None, "computed": False, "computed_on": computed_on,
                "reason": "not_computed",
                "rsi_1h": None, "rsi_1h_ma": None,
                "rsi_1d": None, "rsi_1d_ma": None,
                "rsi_ma_ok": None, "shade_on": None, "held_by_zz": None,
                "c50_spread": None, "c50_live_ok": None, "c50_range_ok": None}
    shade = _rm1_series_last(res, "lmr_rsi_cross_shade_on")
    ma_ok = _rm1_series_last(res, "lmr_rsi_ma_ok")
    fast_v = _rm1_series_last(res, "lmr_rsi_fast_value")
    slow_v = _rm1_series_last(res, "lmr_rsi_slow_value")
    fast_ma = _rm1_series_last(res, "lmr_rsi_fast_ma")
    slow_ma = _rm1_series_last(res, "lmr_rsi_slow_ma")
    cross_ok = _rm1_series_last(res, "lmr_rsi_cross_ok")
    f1h = _clean(fast_v)
    s1d = _clean(slow_v)
    shade_ok = bool(shade is not None and float(shade) > 0.5)
    # ✅ RM1-C50-ADX-PPDD1: C50 المعتمد (منع منطقة الإمساك: RSI 1H > RSI 1D صارم ∧ 50 < RSI 1D < 75 صارم)
    c50_spread = round(f1h - s1d, 4) if (f1h is not None and s1d is not None) else None
    c50_live_ok = bool(f1h is not None and s1d is not None and f1h > s1d)
    c50_range_ok = bool(s1d is not None and RM1_C50_RSI1D_MIN < s1d < RM1_C50_RSI1D_MAX)
    passed = bool(shade_ok and c50_live_ok and c50_range_ok)
    if passed:
        reason = "c50_rsi_ok"
    elif not shade_ok:
        reason = "rsi_shade_off"
    elif not c50_live_ok:
        reason = "c50_rsi1h_not_above_1d"
    elif s1d is not None and s1d <= RM1_C50_RSI1D_MIN:
        reason = "c50_rsi1d_below_50"
    elif s1d is not None and s1d >= RM1_C50_RSI1D_MAX:
        reason = "c50_rsi1d_above_75"
    else:
        reason = "c50_rsi_not_ready"
    return {
        "passed": passed, "computed": True, "computed_on": computed_on,
        "rsi_1h": f1h, "rsi_1h_ma": _clean(fast_ma),
        "rsi_1d": s1d, "rsi_1d_ma": _clean(slow_ma),
        "rsi_ma_ok": bool(ma_ok is not None and float(ma_ok) > 0.5),
        "shade_on": bool(shade_ok), "held_by_zz": bool(shade_ok and held),
        "cross_ok": bool(cross_ok is not None and float(cross_ok) > 0.5),
        "c50_spread": c50_spread,
        "c50_live_ok": c50_live_ok,
        "c50_range_ok": c50_range_ok,
        "reason": reason,
    }


def evaluate_rm1_gate7_adx_live(
    candles_htf: Sequence[Any],
    candles_15m: Optional[Sequence[Any]] = None,
    live_close: Optional[float] = None,
    *,
    timeframe: str = "1h",
    period: int = RM1_ADX_PERIOD,
    min_adx: float = RM1_ADX_MIN,
) -> Dict[str, Any]:
    """✅ RM1-V2/V1 — البوابة 7: Wilder ADX(14) الحي اللحظي > 20 على 1h (V2) أو 4h (V1).

    يبني الشمعة الحية الجارية لفريم HTF من شموع 15m الأحدث + live_close فوق
    الشموع المغلقة ليطابق ADX الحي اللحظي في تريدينق فيو ويتحدّث مع كل دقيقة فوراً!
    يُصدر الحقول الجديدة (adx_timeframe / adx_value / adx_1h) مع إبقاء adx_4h
    كمرادف متوافق عكسياً 100% مع شاشة الرادار الحالية دون الحاجة لتعديل الفرونت.
    """
    tf = "1h" if str(timeframe or "1h").strip().lower() in ("1h", "60", "60m") else "4h"
    step_ms = (3600 * 1000) if tf == "1h" else (4 * 3600 * 1000)
    computed_on = f"{tf}_live"
    c_htf = _rm1_norm_candles(candles_htf)
    if len(c_htf) < period * 2:
        return {
            "passed": False, "computed": True, "computed_on": computed_on,
            "adx_timeframe": tf,
            "adx_value": None, "pdi": None, "mdi": None,
            "adx_1h": None, "pdi_1h": None, "mdi_1h": None,
            "adx_4h": None, "pdi_4h": None, "mdi_4h": None,
            "min_adx": float(min_adx), "reason": f"adx_{tf}_insufficient_candles",
        }
    try:
        from app.services.indicators.overlays_adx_mtf import _wilder_adx_series

        last_t = int(c_htf[-1].get("time") or 0)
        cur_start = last_t + step_ms
        live_bars: List[Dict[str, Any]] = []
        if candles_15m:
            for b in _rm1_norm_candles(candles_15m):
                bt = int(b.get("time") or 0)
                if bt >= cur_start:
                    live_bars.append(b)
        lc = _clean(live_close)
        if live_bars or lc is not None:
            if live_bars:
                o_live = float(live_bars[0]["open"])
                h_live = max(float(b["high"]) for b in live_bars)
                l_live = min(float(b["low"]) for b in live_bars)
                c_live = float(live_bars[-1]["close"])
            else:
                o_live = h_live = l_live = c_live = float(lc)
            if lc is not None:
                h_live = max(h_live, float(lc))
                l_live = min(l_live, float(lc))
                c_live = float(lc)
            c_htf = list(c_htf) + [{
                "time": cur_start,
                "open": o_live, "high": h_live, "low": l_live, "close": c_live,
                "volume": 0.0,
            }]

        highs = [float(x["high"]) for x in c_htf]
        lows = [float(x["low"]) for x in c_htf]
        closes = [float(x["close"]) for x in c_htf]
        adx_s, pdi_s, mdi_s = _wilder_adx_series(highs, lows, closes, period=period)
        adx_v = _clean(_rm1_last(adx_s))
        pdi_v = _clean(_rm1_last(pdi_s))
        mdi_v = _clean(_rm1_last(mdi_s))
        av_r = round(adx_v, 3) if adx_v is not None else None
        pv_r = round(pdi_v, 3) if pdi_v is not None else None
        mv_r = round(mdi_v, 3) if mdi_v is not None else None
        passed = bool(adx_v is not None and adx_v > float(min_adx))
        return {
            "passed": passed, "computed": True, "computed_on": computed_on,
            "adx_timeframe": tf,
            "adx_value": av_r, "pdi": pv_r, "mdi": mv_r,
            "adx_1h": av_r if tf == "1h" else None,
            "pdi_1h": pv_r if tf == "1h" else None,
            "mdi_1h": mv_r if tf == "1h" else None,
            # مرادف متوافق عكسياً مع شاشة الرادار الحالية (يُظهر قيمة ADX النشطة مباشرة)
            "adx_4h": av_r, "pdi_4h": pv_r, "mdi_4h": mv_r,
            "min_adx": float(min_adx),
            "reason": (f"adx_{tf}_live_above_20" if passed else f"adx_{tf}_live_below_or_eq_20"),
        }
    except Exception:  # noqa: BLE001
        return {
            "passed": False, "computed": False, "computed_on": computed_on,
            "adx_timeframe": tf,
            "adx_value": None, "pdi": None, "mdi": None,
            "adx_1h": None, "pdi_1h": None, "mdi_1h": None,
            "adx_4h": None, "pdi_4h": None, "mdi_4h": None,
            "min_adx": float(min_adx), "reason": f"adx_{tf}_engine_error",
        }


def evaluate_rm1_gate7_adx_4h(
    candles_4h: Sequence[Any],
    candles_15m: Optional[Sequence[Any]] = None,
    live_close: Optional[float] = None,
) -> Dict[str, Any]:
    """مرادف متوافق عكسياً للإصدار RM1-V1 (ADX 4h LIVE > 20)."""
    return evaluate_rm1_gate7_adx_live(
        candles_4h, candles_15m=candles_15m, live_close=live_close, timeframe="4h"
    )


def evaluate_rm1_gate9_pump_guard(
    candles_1m: Sequence[Any],
    *,
    max_jump_pct: Optional[float] = None,
    cooldown_hours: float = 24.0,
) -> Dict[str, Any]:
    """✅ PUMP-GUARD1 — البوابة 9: منع الشراء إذا صعدت شمعة 1m بنسبة >= max_jump_pct% وحظر العملة 24س.

    يقيس ارتفاع شمعة الدقيقة الواحدة عبر max((close-open)/open*100, (close-prev_close)/prev_close*100)
    على نافذة الـ 24 ساعة الأخيرة (stateless فوق حلقة 1m — يصمد أمام إعادة التشغيل ويطابق الباك-تست 100%).
    """
    if max_jump_pct is None or float(max_jump_pct) <= 0.0:
        return {
            "passed": True, "computed": True, "enabled": False,
            "max_jump_pct": None, "cooldown_hours": float(cooldown_hours),
            "last_candle_jump_pct": None, "max_24h_jump_pct": None,
            "pump_bar_time": None, "lock_until_ms": None, "remaining_hours": 0.0,
            "reason": "pump_guard_disabled",
        }
    limit_pct = float(max_jump_pct)
    cd_hrs = max(0.0, float(cooldown_hours or 0.0))
    cd_ms = int(round(cd_hrs * 3600.0 * 1000.0))
    c1 = _rm1_norm_candles(candles_1m)
    if not c1:
        return {
            "passed": True, "computed": False, "enabled": True,
            "max_jump_pct": limit_pct, "cooldown_hours": cd_hrs,
            "last_candle_jump_pct": None, "max_24h_jump_pct": None,
            "pump_bar_time": None, "lock_until_ms": None, "remaining_hours": 0.0,
            "reason": "pump_guard_no_1m_candles",
        }
    last_t = int(c1[-1].get("time") or 0)
    cutoff_t = (last_t - cd_ms) if cd_ms > 0 else last_t
    last_jump = 0.0
    max_win_jump = 0.0
    pump_bar_time: Optional[int] = None
    pump_jump_val: Optional[float] = None
    n = len(c1)
    for idx in range(n):
        bt = int(c1[idx].get("time") or 0)
        if bt < cutoff_t and idx < n - 1:
            continue
        o_v = float(c1[idx].get("open") or 0.0)
        c_v = float(c1[idx].get("close") or 0.0)
        j_oc = ((c_v - o_v) / o_v * 100.0) if o_v > 0.0 else 0.0
        if idx > 0:
            pc_v = float(c1[idx - 1].get("close") or 0.0)
            j_cc = ((c_v - pc_v) / pc_v * 100.0) if pc_v > 0.0 else j_oc
        else:
            j_cc = j_oc
        jmp = max(j_oc, j_cc)
        if idx == n - 1:
            last_jump = jmp
        if jmp > max_win_jump:
            max_win_jump = jmp
        if jmp >= limit_pct:
            pump_bar_time = bt
            pump_jump_val = jmp
    locked = False
    lock_until: Optional[int] = None
    rem_hrs = 0.0
    if pump_bar_time is not None:
        if cd_ms <= 0:
            locked = (pump_bar_time == last_t)
            lock_until = last_t if locked else None
        else:
            lock_until = pump_bar_time + cd_ms
            if last_t < lock_until:
                locked = True
                rem_hrs = round((lock_until - last_t) / 3_600_000.0, 2)
    return {
        "passed": (not locked),
        "computed": True,
        "enabled": True,
        "computed_on": "1m_live",
        "max_jump_pct": limit_pct,
        "cooldown_hours": cd_hrs,
        "last_candle_jump_pct": round(last_jump, 3),
        "max_24h_jump_pct": round(max_win_jump, 3),
        "detected_jump_pct": round(pump_jump_val, 3) if pump_jump_val is not None else None,
        "pump_bar_time": pump_bar_time,
        "lock_until_ms": lock_until,
        "remaining_hours": rem_hrs,
        "reason": ("pump_guard_24h_locked" if locked else "pump_guard_ok"),
    }


def _rm1_not_computed(gate: str, why: str) -> Dict[str, Any]:
    return {"passed": None, "computed": False, "reason": why, "gate": gate}


# ---------------------------------------------------------------------------
# القمع الحي الكامل — rm1_2545 (البوابات 3→4→5→6 + تريلينق + خروج)
# ---------------------------------------------------------------------------
async def evaluate_rm1_hot_funnel(
    symbol: str,
    candles_15m: Sequence[Any],
    candles_1h: Sequence[Any],
    candles_4h: Sequence[Any],
    candles_1d: Sequence[Any],
    candles_3d: Sequence[Any],
    candles_1m_fetcher,
    trailing_state: Optional[Dict[str, Any]] = None,
    *,
    live_close: Optional[float] = None,
    now_ms: Optional[int] = None,
    ll_params: Optional[Dict[str, Any]] = None,
    lmr_params: Optional[Dict[str, Any]] = None,
    trf_window: Optional[int] = None,
    fetch_1m_bars: int = 5000,
    exit_watch: bool = False,
    strategy_version: Optional[str] = None,
) -> Dict[str, Any]:
    """القمع الهرمي الحي داخل الحارة HOT — استراتيجية #10002545 حرفياً.

    التسلسل الموفّر للموارد (يتوقف فور أول بوابة غير محققة):
      1) البوابتان 1 + 2 (eager على 15m/60m — قرار الطرد HOT→COLD أيضاً).
      2) مسار سريع للبوابة 3 على شبكة 15m (lmr_gates بأساس 15m + سياقات
         حقيقية + محاور الزقزاق بأحداثيات 15m الأصلية + الإمساك) — بلا أي
         جلب 1m. فشله = توقف (لا ماكد ولا p200 ولا جلب 1m).
      3) مرشّح إشارة الخروج من المسار السريع (neg على شبكة 15m): مرشّح
         ضروري فقط — التحق الحاكم على شبكة 1m.
      4) عند التأهل: جلب نافذة 1m (مرة واحدة) ← التشغيل الحاكم:
         quantum_ema على أساس 1m (محاور بإحداثيات 1m — بت-بت مع المحرك)
         + lmr_gates الحاكم + p200 + مشي التريلينق.
      5) إشارة الشراء BUY: البوابات 1→6 كلها + التريلينق، بشمعة ميلاد
         التتابع الأخضر (dedup حاسم C8). إشارة الخروج SELL: neg_hit الحاكم
         (دقيقتان متتاليتان) بشمعة بداية الاندفاع السلبي.

    Returns:
        {buy_signal, sell_signal, gates_detail, signal_snapshot,
         risk_profile, lane, trailing_state, buy_candle_time,
         sell_candle_time, fetch_1m_used}
    """
    active_ver = get_active_rm1_version(strategy_version)
    use_rsi_gate = bool(active_ver.get("use_rsi_gate", False))
    adx_tf = str(active_ver.get("adx_timeframe") or "1h")
    adx_period = int(active_ver.get("adx_period") or RM1_ADX_PERIOD)
    adx_min = float(active_ver.get("adx_min") or RM1_ADX_MIN)
    pump_max_jump = active_ver.get("max_entry_candle_jump_pct")
    pump_cooldown_hrs = float(active_ver.get("pump_guard_cooldown_hours") or 24.0)

    lmr_params = dict(lmr_params or RM1_LMR_PARAMS)
    ll_params = dict(ll_params or RM1_LL_PARAMS)
    base15 = _rm1_norm_candles(candles_15m)
    if now_ms is None:
        now_ms = int((base15[-1]["time"] if base15 else 0)) + 900_000 or None
    result: Dict[str, Any] = {
        "profile": RM1_PROFILE, "symbol": symbol,
        "strategy_version": active_ver["version"],
        "strategy_number": active_ver["number"],
        "strategy_name": active_ver["name"],
        "buy_signal": False, "sell_signal": False,
        "gates_detail": {}, "signal_snapshot": None,
        "risk_profile": dict(RM1_RISK_PROFILE),
        "buy_candle_time": None, "sell_candle_time": None,
        "fetch_1m_used": False, "now_ms": now_ms,
    }

    # ---- (1) البوابتان 1 + 2 — eager في خيط خلفي (Anti-Freeze) -----------
    # ✅ HOT-SNIPER-TURBO3: نافذة 15m المغلقة (5000 شمعة) لا تتغير إلا كل 15 دقيقة!
    # نكاشي حساب الزقزاق الثقيل بـ (symbol, first_t, last_t, len) ونطبّق فحص live_close في 0.01ms!
    lc = _clean(live_close) or (base15[-1].get("close") if base15 else None)
    _g1_sig = (
        int(base15[0].get("time") or 0),
        int(base15[-1].get("time") or 0),
        len(base15),
        tuple(sorted(ll_params.items())),
    ) if base15 else None
    _g1_base_cached = None
    if _g1_sig is not None:
        with _G1_15M_CACHE_LOCK:
            _ce = _G1_15M_CACHE.get(symbol)
            if _ce is not None and _ce.get("sig") == _g1_sig:
                _g1_base_cached = _ce.get("g1")
    if _g1_base_cached is not None:
        g1 = dict(_g1_base_cached)
        # تطبيق ترقية السعر الحي الفورية فوق ll_level (مطابق 100% لسطور 606-613)
        _lvl_c = g1.get("ll_level")
        if (not g1.get("passed")) and _lvl_c is not None and lc is not None and float(lc) >= float(_lvl_c):
            g1["passed"] = True
            g1["zone_on"] = 1.0
            g1["close"] = float(lc)
            g1["computed_on"] = "15m_ll_live_promote"
            g1["reason"] = "ll_live_above_level_promote_1m"
    else:
        _g1_raw = await asyncio.to_thread(
            evaluate_rm1_gate1_ll, base15, live_close=None, allow_live_break_promote=False, **ll_params
        )
        if _g1_sig is not None and _g1_raw.get("reason") != "engine_error":
            with _G1_15M_CACHE_LOCK:
                if len(_G1_15M_CACHE) >= _G1_15M_CACHE_MAX and symbol not in _G1_15M_CACHE:
                    try:
                        _G1_15M_CACHE.pop(next(iter(_G1_15M_CACHE)))
                    except Exception:
                        pass
                _G1_15M_CACHE[symbol] = {"sig": _g1_sig, "g1": dict(_g1_raw)}
        g1 = dict(_g1_raw)
        _lvl_c = g1.get("ll_level")
        if (not g1.get("passed")) and _lvl_c is not None and lc is not None and float(lc) >= float(_lvl_c):
            g1["passed"] = True
            g1["zone_on"] = 1.0
            g1["close"] = float(lc)
            g1["computed_on"] = "15m_ll_live_promote"
            g1["reason"] = "ll_live_above_level_promote_1m"
    g2 = await asyncio.to_thread(
        evaluate_rm1_gate2_ema_price, _rm1_norm_candles(candles_1h), live_close=lc)
    evict = None
    if not g1["passed"] and not g2["passed"]:
        evict = "broke_both"
    elif not g1["passed"]:
        evict = "broke_ll_gate"
    elif not g2["passed"]:
        evict = "broke_ema_price_gate"
    result["lane"] = {
        "gate1_passed": bool(g1["passed"]),
        "gate2_passed": bool(g2["passed"]),
        "evict": evict,
    }
    detail: Dict[str, Any] = {
        "gate1_ll": {k: g1.get(k) for k in (
            "passed", "zone_on", "ll_level", "close", "reason",
            "window_candles", "candles_used", "last_zz_pivot_confirm_ms")},
        "gate2_ema_price": {k: g2.get(k) for k in (
            "passed", "close", "ema_50", "ema_100", "ema_200", "reason")},
    }

    contexts = _rm1_build_contexts(candles_1h, candles_4h, candles_1d, candles_3d)

    # ---- (1-ب) قاعدة توفير الموارد الصارمة (§2.1/§4): كسر البوابة 1 أو 2
    # ⇒ لا مسار شراء إطلاقاً — لا RSI ولا MACD ولا جلب 1m — إلا لمراقبة
    # الخروج للعملات ذات إشارات حية/قفل تريلينق (§3أ يظل قائماً).
    if evict and not exit_watch:
        for k in ("gate3_rsi_hold", "gate4_macd_3d_1d",
                  "gate5_macd_4h_1h", "gate6_trf_p200",
                  "gate7_adx_4h", "gate8_ppdd_4h"):
            detail[k] = _rm1_not_computed(k, "skipped_gates_12_failed")
        _tr_ev = dict(trailing_state or {})
        if _tr_ev.get("active"):
            _tr_p_ev, _tr_ns_ev, _tr_d_ev = evaluate_rm1_trailing_reclaim(
                _tr_ev, [], ll_level=g1.get("ll_level"), now_ms=now_ms,
                last_zz_pivot_confirm_ms=g1.get("last_zz_pivot_confirm_ms"),
            )
            detail["trailing_reclaim"] = _tr_d_ev
            result["trailing_state"] = _tr_ns_ev
        else:
            detail["trailing_reclaim"] = {
                "passed": True, "reason": "skipped_gates_12_failed_neutral",
                "active": False, "computed": False,
            }
        detail["exit_macd_4h_1h"] = {
            "computed": False, "computed_on": None, "neg": None,
            "neg_hit": None, "neg_run": None,
            "reason": "skipped_gates_12_failed_no_exit_watch",
        }
        result["gates_detail"] = detail
        return result

    # ---- (2) المسار السريع للبوابة 3 (شبكة 15m — بلا جلب 1m) ------------
    # ✅ HOT-SNIPER-TURBO3: في RM1-V2 (use_rsi_gate=False) البوابة 3 مُعطّلة كلياً،
    # فلا نهدر 500ms × 114 عملة على حساب lmr_gates فوق 5000 شمعة 15m تحت القفل العام _LMR_CTX_LOCK!
    # ومسار الخروج (exit_watch=True) يذهب مباشرةً للحكم الحاكم على 1m (auth) بلا أي تفويت!
    fast = None
    if use_rsi_gate:
        base15_fast = list(base15)
        if base15 and lc is not None:
            last15_close = base15[-1].get("close")
            if last15_close is None or abs(float(lc) - float(last15_close)) > 1e-12:
                base15_fast.append({
                    "time": (base15[-1].get("time") or 0) + 900_000,
                    "open": last15_close if last15_close is not None else float(lc),
                    "high": float(lc), "low": float(lc), "close": float(lc),
                    "volume": 0.0,
                })
        try:
            fast = await asyncio.to_thread(
                _rm1_run_lmr, base15_fast, contexts, g1["pivots_confirmed_bars"], lmr_params)
        except Exception:  # noqa: BLE001 — فشل النواة = بوابات مغلقة تحفظاً
            fast = None
        gate3_fast = _rm1_gate3_detail(
            fast, held=True, computed_on="15m_fast_live")
        exit_neg_fast = _rm1_series_last(fast, "lmr_exit_macd_neg") if fast else None
        exit_candidate = bool(
            exit_neg_fast is not None and float(exit_neg_fast) > 0.5)
    else:
        gate3_fast = {
            "passed": True, "bypassed": True, "computed": False,
            "computed_on": "v2_skipped_turbo",
            "strategy_version": active_ver["version"],
            "reason": "v2_no_rsi_bypass",
            "rsi_1h": None, "rsi_1h_ma": None,
            "rsi_1d": None, "rsi_1d_ma": None,
            "rsi_ma_ok": None, "shade_on": None, "held_by_zz": None,
            "c50_spread": None, "c50_live_ok": None, "c50_range_ok": None,
        }
        # عند مراقبة الخروج في V2 نذهب مباشرةً للحكم الحاكم على 1m
        exit_candidate = bool(exit_watch)
    detail["gate3_rsi_hold"] = gate3_fast
    # ✅ RM1-V2 (ADX 1h LIVE > 20) / RM1-V1 (ADX 4h LIVE > 20):
    # تُحسب قبل جلب 1m — فشلها يوفّر جلب 5000 شمعة 1m! (لا تمس مسار الخروج exit_watch أبداً).
    _adx_htf_candles = candles_1h if adx_tf == "1h" else candles_4h
    g7 = await asyncio.to_thread(
        evaluate_rm1_gate7_adx_live, _adx_htf_candles, base15, lc,
        timeframe=adx_tf, period=adx_period, min_adx=adx_min,
    )
    g7_pass = bool(g7.get("passed"))
    detail["gate7_adx_4h"] = g7
    if adx_tf == "1h":
        detail["gate7_adx_1h"] = g7
    detail["strategy_version"] = active_ver["version"]
    detail["strategy_name"] = active_ver["name"]
    detail["exit_macd_4h_1h"] = {
        "computed": bool(fast is not None), "computed_on": "15m_fast",
        "neg": bool(exit_candidate),
        "neg_hit": None, "neg_run": None,
        "reason": ("exit_candidate_needs_1m" if exit_candidate
                   else ("macd_not_both_negative" if fast is not None
                         else "fast_lmr_failed")),
    }

    tr_st = dict(trailing_state or {})
    tr_active = bool(tr_st.get("active"))
    # ✅ HOT-SNIPER-TURBO3 (500-Coin Speed-of-Light):
    # قبل جلب 3500 شمعة 1m والانتظار في القفل العام _LMR_CTX_LOCK، نفحص ماكد 3d/1d/4h/1h
    # من الحلقات الجاهزة بالرام (0.05ms · بلا قفل · OR تسامحي EMA/SMA = 0% تفويت!).
    # إذا فشل ماكد 3d/1d أو 4h/1h في مسار الدخول (وليس خروجاً ولا تريلينق) نختصر 500ms+ فوراً!
    if (not use_rsi_gate) and (not exit_watch) and (not tr_active) and gate3_fast["passed"] and g7_pass:
        _m3d_ok = _fast_htf_macd_bull_permissive(candles_3d, 5, 11, 4, lc, grace_if_short=True)
        _m1d_ok = _fast_htf_macd_bull_permissive(candles_1d, 12, 26, 4, lc, grace_if_short=True)
        _m4h_ok = _fast_htf_macd_bull_permissive(candles_4h, 12, 26, 4, lc, grace_if_short=False)
        _m1h_ok = _fast_htf_macd_bull_permissive(candles_1h, 12, 26, 4, lc, grace_if_short=False)
        _g4_pre = bool(_m3d_ok and _m1d_ok)
        _g5_pre = bool(_m4h_ok and _m1h_ok)
        if not (_g4_pre and _g5_pre):
            detail["gate4_macd_3d_1d"] = {
                "passed": _g4_pre, "computed": True, "computed_on": "htf_fast_lockfree",
                "reason": ("macd_3d_1d_positive" if _g4_pre else "macd_3d_1d_not_ok_fast"),
            }
            detail["gate5_macd_4h_1h"] = {
                "passed": _g5_pre, "computed": True, "computed_on": "htf_fast_lockfree",
                "reason": ("macd_4h_1h_positive" if _g5_pre else "macd_4h_1h_not_ok_fast"),
            }
            detail["gate6_trf_p200"] = _rm1_not_computed("gate6_trf_p200", "skipped_fast_macd_failed")
            detail["gate8_ppdd_4h"] = _rm1_not_computed("gate8_ppdd_4h", "skipped_fast_macd_failed")
            detail["trailing_reclaim"] = {
                "passed": True, "reason": "no_prior_trailing_exit",
                "active": False, "computed": False,
            }
            result["gates_detail"] = detail
            return result

    # ✅ لا نجلب 1m لمسار الدخول إلا عند اجتياز البوابة 3 (C50) + البوابة 7 (ADX 4h > 20)،
    # بينما مسار الخروج (exit_watch=True) يعمل دائماً دون أي تقييد بـ C50/ADX/PPDD!
    need_1m = bool(gate3_fast["passed"] and g7_pass) or (exit_candidate and bool(exit_watch)) or tr_active

    if not need_1m:
        # توفير الموارد الصارم: لا جلب 1m ولا ماكد ولا p200 ولا PPDD
        _skip_why = "skipped_gate3_failed" if not gate3_fast["passed"] else "skipped_gate7_adx_failed"
        detail["gate4_macd_3d_1d"] = _rm1_not_computed("gate4_macd_3d_1d", _skip_why)
        detail["gate5_macd_4h_1h"] = _rm1_not_computed("gate5_macd_4h_1h", _skip_why)
        detail["gate6_trf_p200"] = _rm1_not_computed("gate6_trf_p200", _skip_why)
        detail["gate8_ppdd_4h"] = _rm1_not_computed("gate8_ppdd_4h", _skip_why)
        detail["trailing_reclaim"] = {
            "passed": True, "reason": "no_prior_trailing_exit",
            "active": tr_active, "computed": False,
        }
        result["gates_detail"] = detail
        return result

    # ---- (3) جلب نافذة 1m (مرة واحدة — فقط للمؤهلين) --------------------
    # الجالب قد يكون متزامناً (اختبارات/عدادات) أو غير متزامن (حلقات
    # الإنتاج) — كلاهما مقبول: lazy حقيقي: لا نداء قبل اجتياز المسار
    # السريع (fetch_1m_calls == 0 عند فشل البوابة 3).
    base1m: List[Dict[str, Any]] = []
    try:
        import inspect as _inspect

        _got = candles_1m_fetcher() if candles_1m_fetcher else None
        if _inspect.isawaitable(_got):
            _got = await _got
        base1m = _rm1_norm_candles(_got or [])
        if fetch_1m_bars and len(base1m) > int(fetch_1m_bars):
            base1m = base1m[-int(fetch_1m_bars):]
    except Exception:  # noqa: BLE001
        base1m = []
    result["fetch_1m_used"] = True
    if not base1m:
        for k in ("gate4_macd_3d_1d", "gate5_macd_4h_1h", "gate6_trf_p200", "gate8_ppdd_4h"):
            detail[k] = _rm1_not_computed(k, "no_1m_candles")
        detail["trailing_reclaim"] = {
            "passed": True, "reason": "no_1m_candles_neutral",
            "active": tr_active, "computed": False,
        }
        result["gates_detail"] = detail
        return result
    close_now = base1m[-1].get("close")
    if lc is None:
        lc = close_now

    # ✅ LL-BREAK-1M-FIX1: التحقّق الحاكم للبوابة 1 على شموع 1m (إغلاق شمعتين خضراوين 1m فوق ll_level من 15m)
    g1_1m_pass = bool(g1["passed"])
    if g1.get("ll_level") is not None:
        _br1m = _eval_ll_break_1m(
            base1m, g1.get("ll_level"),
            break_bars=int(ll_params.get("ll_break_bars") or 2),
            require_green=bool(ll_params.get("ll_break_require_green", True)),
        )
        g1_1m_pass = bool(_br1m["passed"])
        detail["gate1_ll"] = {
            **dict(detail.get("gate1_ll") or {}),
            "passed": g1_1m_pass,
            "zone_on": float(_br1m["zone_on"]),
            "close": _br1m.get("close") if _br1m.get("close") is not None else close_now,
            "consec_green_1m": int(_br1m["consec_green_1m"]),
            "computed_on": "15m_ll_1m_break",
            "reason": _br1m["reason"],
        }

    # ---- (4) التشغيل الحاكم: محاور 1m (فقط عند تفعيل RSI-HOLD) + lmr الحاكم ----
    # ✅ HOT-SNIPER-TURBO3: في RM1-V2 (use_rsi_gate=False) محاور الزقزاق على 1m
    # غير مستخدمة إطلاقاً (كانت تُحسب فقط لـ set_lmr_zz_pivot_context لإمساك RSI!) — تخطيها يوفّر ~400ms/عملة!
    qres: Dict[str, Any] = {}
    q_series: Dict[str, Any] = {}
    piv_bars_1m: List[int] = []
    n1 = len(base1m)
    if use_rsi_gate:
        try:
            from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
                zigzag_fib_e2e_trendy_quantum_ema,
            )
            qres = await asyncio.to_thread(
                zigzag_fib_e2e_trendy_quantum_ema,
                base1m, ema_lengths=[50, 100, 200], ema_resolution="60",
                ema_stack_mode="hierarchical", ema_stack_base=999, **ll_params)
        except Exception:  # noqa: BLE001
            qres = {}
        q_series = (qres or {}).get("series") or {}
        q_pivots = list((qres or {}).get("pivots") or [])
        for p in q_pivots:
            b = p.get("confirmed_at_bar")
            try:
                i = int(b)
            except (TypeError, ValueError):
                continue
            if 0 <= i < n1:
                piv_bars_1m.append(i)
        piv_bars_1m = sorted(set(piv_bars_1m))

    auth = None
    try:
        auth = await asyncio.to_thread(
            _rm1_run_lmr, base1m, contexts, piv_bars_1m, lmr_params)
    except Exception:  # noqa: BLE001
        auth = None
    if auth is None:
        detail["gate3_rsi_hold"] = _rm1_gate3_detail(None, False, "1m_auth")
        detail["gate4_macd_3d_1d"] = _rm1_not_computed(
            "gate4_macd_3d_1d", "auth_lmr_failed")
        detail["gate5_macd_4h_1h"] = _rm1_not_computed(
            "gate5_macd_4h_1h", "auth_lmr_failed")
        detail["gate6_trf_p200"] = _rm1_not_computed(
            "gate6_trf_p200", "auth_lmr_failed")
        detail["gate8_ppdd_4h"] = _rm1_not_computed(
            "gate8_ppdd_4h", "auth_lmr_failed")
        detail["trailing_reclaim"] = {
            "passed": True, "reason": "auth_lmr_failed_neutral",
            "active": tr_active, "computed": False,
        }
        result["gates_detail"] = detail
        return result

    # تشغيل 1m الحاكم يخدم البوابات 4/5/الخروج حصراً (البوابة 3 حُسمت
    # فوق شبكة 15m الكبرى — نافذة 1m القصيرة لا تتبع الإمساك تاريخياً).
    s = (auth or {}).get("series") or {}
    g3 = {"passed": gate3_fast["passed"]}
    macd_ok = _rm1_series_last(auth, "lmr_macd_ok")
    entry_ok = _rm1_series_last(auth, "lmr_entry_macd_ok")
    g4_pass = bool(macd_ok is not None and float(macd_ok) > 0.5)
    g5_pass = bool(entry_ok is not None and float(entry_ok) > 0.5)
    detail["gate4_macd_3d_1d"] = {
        "passed": g4_pass, "computed": True, "computed_on": "1m_auth",
        "macd_3d_line": _rm1_series_last(auth, "lmr_macd_upper_line"),
        "macd_3d_signal": _rm1_series_last(auth, "lmr_macd_upper_signal"),
        "macd_1d_line": _rm1_series_last(auth, "lmr_macd_lower_line"),
        "macd_1d_signal": _rm1_series_last(auth, "lmr_macd_lower_signal"),
        "reason": ("macd_3d_1d_positive" if g4_pass else "macd_3d_1d_not_ok"),
    }
    detail["gate5_macd_4h_1h"] = {
        "passed": g5_pass, "computed": True, "computed_on": "1m_auth",
        "macd_4h_line": _rm1_series_last(auth, "lmr_entry_macd_4h_line"),
        "macd_4h_pos": _rm1_series_last(auth, "lmr_entry_macd_4h_pos"),
        "macd_1h_line": _rm1_series_last(auth, "lmr_entry_macd_1h_line"),
        "macd_1h_pos": _rm1_series_last(auth, "lmr_entry_macd_1h_pos"),
        "reason": ("macd_4h_1h_positive" if g5_pass else "macd_4h_1h_not_ok"),
    }

    # ---- (5) البوابة 6 — p200 على فريم الدقيقة ---------------------------
    g6_pass = False
    p200_upper = p200_lower = None
    p200_series: List[Any] = []
    if g3["passed"] and g4_pass and g5_pass:
        try:
            from app.services.indicators.trend_fractals import (
                auto_trendlines_fractal,
            )
            # p200 يحتاج تاريخ المحاور الفركتالية (قمتان متباعدتان ≥ 400
            # شمعة) — يُحسب على كامل النافذة المجلوبة (trf_window=None ⇒
            # كامل الأساس؛ الافتراضي المحدود يبقى متاحاً للفحص الخفيف).
            _trf_in = base1m[-trf_window:] if trf_window else base1m
            # ✅ TV-FRACTAL-CLOSE1: ترند تريدينق فيو المعتمد (#10002618) + اشتراط
            # إغلاق الشمعة فوق p200 (trf_p200_bias > 0.5) ∧ السعر الحي فوقه.
            trf = await asyncio.to_thread(
                auto_trendlines_fractal, _trf_in,
                periods=list(RM1_TRF_PERIODS), pivot_mode="tradingview")
            t_series = (trf or {}).get("series") or {}
            p200_series = list(t_series.get("trf_p200_upper") or [])
            p200_bias_series = list(t_series.get("trf_p200_bias") or [])
            p200_upper = _rm1_last(p200_series)
            p200_lower = _rm1_last(t_series.get("trf_p200_lower"))
            p200_bias_last = _rm1_last(p200_bias_series)
            _closed_above = (p200_bias_last is not None and float(p200_bias_last) > 0.5)
            if p200_upper is None:
                g6_pass = False  # قاعدة الباك-تست: لا خط ⇒ رفض تحفظي
                g6_reason = "p200_line_not_formed_conservative_reject"
            elif _closed_above and close_now is not None and float(close_now) > float(p200_upper):
                g6_pass = True
                g6_reason = "close_above_p200_upper"
            else:
                g6_pass = False
                g6_reason = "close_below_p200_upper"
        except Exception:  # noqa: BLE001
            g6_reason = "trf_engine_error"
    else:
        g6_reason = ("skipped_macd_failed" if (g4_pass and g5_pass)
                     else "skipped_buy_path_gate3_or_macd_failed")
    detail["gate6_trf_p200"] = {
        "passed": g6_pass if g6_reason.startswith("close") or g6_reason.startswith("p200") else None,
        "computed": bool(g3["passed"] and g4_pass and g5_pass),
        "close": close_now, "p200_upper": _clean(p200_upper),
        "p200_lower": _clean(p200_lower), "reason": g6_reason,
    }

    # ---- (5-ب) ✅ RM1-C50-ADX-PPDD1 — البوابة 8: PPDD OB 4h (إغلاق 1m خضراء فوق الخط) ---
    g8_pass = False
    ppdd_level = None
    g8_reason = "skipped_prior_gates_failed"
    if g3["passed"] and g7_pass and g4_pass and g5_pass and g6_pass:
        try:
            from app.services.indicators.overlays_ppdd_ob import ppdd_ob_gate

            c4_norm = _rm1_norm_candles(candles_4h)
            ppdd_res = await asyncio.to_thread(
                ppdd_ob_gate, base1m, htf_candles=c4_norm, **RM1_PPDD_PARAMS
            )
            p_ser = (ppdd_res or {}).get("series") or {}
            ppdd_on_last = _rm1_last(p_ser.get("ppdd_gate_on"))
            ppdd_level = _clean(_rm1_last(p_ser.get("ppdd_level")))
            g8_pass = bool(ppdd_on_last is not None and float(ppdd_on_last) > 0.5)
            # التشديد الصارم المطلوب: إذا وُجد خط فعّال نشترط close > line (وليس ==)
            if g8_pass and ppdd_level is not None and close_now is not None and float(close_now) <= float(ppdd_level):
                g8_pass = False
            g8_reason = (
                "ppdd_4h_open_no_ob" if (g8_pass and ppdd_level is None)
                else ("ppdd_4h_broken_above" if g8_pass else "ppdd_4h_locked_below_ob")
            )
        except Exception:  # noqa: BLE001
            g8_pass = False
            g8_reason = "ppdd_4h_engine_error"
    detail["gate8_ppdd_4h"] = {
        "passed": g8_pass if g8_reason.startswith("ppdd_4h_") else None,
        "computed": bool(g3["passed"] and g7_pass and g4_pass and g5_pass and g6_pass),
        "computed_on": "4h_confirmed_to_1m",
        "close": close_now,
        "ppdd_level": ppdd_level,
        "reason": g8_reason,
    }

    # ---- (5-ج) ✅ PUMP-GUARD1 — البوابة 9: منع الدخول عند شمعة بمب 1m >= 15% وحظر 24 ساعة ---
    g9 = evaluate_rm1_gate9_pump_guard(
        base1m, max_jump_pct=pump_max_jump, cooldown_hours=pump_cooldown_hrs
    )
    g9_pass = bool(g9.get("passed", True))
    detail["gate9_pump_guard"] = g9

    # ---- (6) بوابة التريلينق الشرطية (على شموع 1m + إبطال بأول زقزاق 15m جديد) --
    tr_pass, tr_new_state, tr_detail = evaluate_rm1_trailing_reclaim(
        tr_st, base1m, ll_level=g1["ll_level"], now_ms=now_ms,
        last_zz_pivot_confirm_ms=g1.get("last_zz_pivot_confirm_ms"),
    )
    detail["trailing_reclaim"] = tr_detail

    # ---- (7) إشارة الخروج الحية — الحكم الحاكم على شبكة 1m --------------
    neg_hit = _rm1_series_last(auth, "lmr_exit_macd_neg_hit")
    neg = _rm1_series_last(auth, "lmr_exit_macd_neg")
    sell = bool(neg_hit is not None and float(neg_hit) > 0.5)
    detail["exit_macd_4h_1h"] = {
        "computed": True, "computed_on": "1m_auth",
        "neg": bool(neg is not None and float(neg) > 0.5),
        "neg_hit": bool(sell),
        "neg_run": None,  # أُسقط من العقد الخفيف (MACD-LIGHT1)
        "reason": ("MACD_4H_1H_NEG_2M" if sell else "neg_run_below_2_minutes"),
    }
    # شمعة بداية الاندفاع السلبي (dedup: نفس الاندفاع = نفس الشمعة)
    sell_ct: Optional[int] = None
    if sell:
        neg_arr = list(s.get("lmr_exit_macd_neg") or [])
        bi = n1 - 1
        while bi > 0:
            v = neg_arr[bi - 1] if bi - 1 < len(neg_arr) else None
            if v is None or float(v) <= 0.5:
                break
            bi -= 1
        sell_ct = base1m[bi].get("time")

    # ---- (8) إشارة الشراء — الميلاد الأخضر (البوابات + حارس البمب + تريلينق) --
    buy = bool(g1_1m_pass and g2["passed"] and g3["passed"]
               and g4_pass and g5_pass and g6_pass
               and g7_pass and g8_pass and g9_pass and tr_pass)
    buy_ct: Optional[int] = None
    if buy:
        zone_arr = [float(v or 0.0) for v in (q_series.get("zzfetqe_zone_on") or [])]
        stack_arr = [float(v or 0.0) for v in (q_series.get("zzfetqe_ema_stack_ok") or [])]
        shade_arr = [float(v or 0.0) for v in (s.get("lmr_rsi_cross_shade_on") or [])]
        macd_arr = [float(v or 0.0) for v in (s.get("lmr_macd_ok") or [])]
        entry_arr = [float(v or 0.0) for v in (s.get("lmr_entry_macd_ok") or [])]
        # محاذاة سلسلة p200 (آخر trf_window شمعة) على أساس 1m
        p200_full: List[Any] = [None] * max(0, n1 - len(p200_series)) + list(p200_series)
        unlock_t = tr_detail.get("unlock_bar_time")
        bi = n1 - 1
        while bi >= 0:
            closes_i = base1m[bi].get("close")
            u_i = p200_full[bi] if bi < len(p200_full) else None
            # البوابات 1 (LL 15m) و2 (EMA 60m) و3 (RSI-HOLD 15m) حُسمت حاكمياً على نوافذها الكبرى؛
            # لذا يمشي تتبع شمعة الميلاد على الشروط الدقيقة الحية (MACD 3D/1D + MACD 4h/1h + p200)
            # فتثبت شمعة الميلاد الحقيقية للتتابع ولا تتغير كل دقيقة!
            green = (
                macd_arr[bi] > 0.5 if bi < len(macd_arr) else False
            ) and (
                entry_arr[bi] > 0.5 if bi < len(entry_arr) else False
            ) and (
                u_i is not None and closes_i is not None
                and float(closes_i) > float(u_i)
            )
            if not green:
                break
            if unlock_t is not None and (base1m[bi].get("time") or 0) < int(unlock_t):
                break  # قبل فك قفل التريلينق لا يُعد ميلاداً
            bi -= 1
        birth = bi + 1
        if 0 <= birth < n1:
            buy_ct = base1m[birth].get("time")
        elif n1 > 0:
            # حارس أمان قاطع: لا يجوز أبداً buy=True مع buy_ct=None!
            buy_ct = base1m[-1].get("time")

    result["buy_signal"] = buy
    result["sell_signal"] = sell
    result["buy_candle_time"] = buy_ct
    result["sell_candle_time"] = sell_ct
    result["last_1m_time"] = base1m[-1].get("time") if base1m else None
    result["trailing_state"] = tr_new_state
    result["gates_detail"] = detail

    if buy or sell:
        _g1d = detail.get("gate1_ll") or {}
        _g2d = detail.get("gate2_ema_price") or {}
        _g3d = detail.get("gate3_rsi_hold") or {}
        _g4d = detail.get("gate4_macd_3d_1d") or {}
        _g5d = detail.get("gate5_macd_4h_1h") or {}
        _g6d = detail.get("gate6_trf_p200") or {}
        _g7d = detail.get("gate7_adx_4h") or {}
        _g8d = detail.get("gate8_ppdd_4h") or {}
        result["signal_snapshot"] = {
            "symbol": symbol,
            "strategy": RM1_STRATEGY_LABEL,
            "strategy_version": active_ver["version"],
            "strategy_number": active_ver["number"],
            "strategy_name": active_ver["name"],
            "timeframe": RM1_TIMEFRAME,
            "type": "entry" if buy else "exit",
            "signal_type": "BUY" if buy else "SELL",
            "reason": (active_ver["buy_reason"] if buy
                       else "MACD_4H_1H_NEG_2M"),
            "price": float(close_now) if close_now is not None else None,
            "candle_time": buy_ct if buy else sell_ct,
            "last_1m_time": base1m[-1].get("time") if base1m else None,
            "now_ms": now_ms,
            "profile": RM1_PROFILE,
            # ✅ مفاتيح مسطحة متوافقة 100% مع بطاقة signal_snapshot في الواجهة الأمامية
            "ll_gate_level": _g1d.get("ll_level"),
            "zone_on": 1.0 if _g1d.get("passed") else 0.0,
            "ema_50": _g2d.get("ema_50"),
            "ema_100": _g2d.get("ema_100"),
            "ema_200": _g2d.get("ema_200"),
            "ema_stack_ok": 1.0 if _g2d.get("passed") else 0.0,
            "rsi_1h_value": _g3d.get("rsi_1h"),
            "rsi_1h_ma": _g3d.get("rsi_1h_ma"),
            "rsi_1d_value": _g3d.get("rsi_1d"),
            "rsi_1d_ma": _g3d.get("rsi_1d_ma"),
            "rsi_ma_ok": 1.0 if _g3d.get("rsi_ma_ok") else 0.0,
            "rsi_cross_shade_on": 1.0 if _g3d.get("shade_on") else 0.0,
            "macd_3d_line": _g4d.get("macd_3d_line"),
            "macd_3d_signal": _g4d.get("macd_3d_signal"),
            "macd_1d_line": _g4d.get("macd_1d_line"),
            "macd_1d_signal": _g4d.get("macd_1d_signal"),
            "macd_ok": 1.0 if _g4d.get("passed") else 0.0,
            "macd_4h_line": _g5d.get("macd_4h_line"),
            "macd_4h_pos": _g5d.get("macd_4h_pos"),
            "macd_1h_line": _g5d.get("macd_1h_line"),
            "macd_1h_pos": _g5d.get("macd_1h_pos"),
            "p200_upper": _g6d.get("p200_upper"),
            "p200_lower": _g6d.get("p200_lower"),
            "c50_spread": _g3d.get("c50_spread"),
            "adx_timeframe": _g7d.get("adx_timeframe") or adx_tf,
            "adx_value": _g7d.get("adx_value"),
            "adx_1h": _g7d.get("adx_1h"),
            "pdi_1h": _g7d.get("pdi_1h"),
            "mdi_1h": _g7d.get("mdi_1h"),
            "adx_4h": _g7d.get("adx_4h"),
            "pdi_4h": _g7d.get("pdi_4h"),
            "mdi_4h": _g7d.get("mdi_4h"),
            "ppdd_level": _g8d.get("ppdd_level"),
            "ppdd_gate_on": 1.0 if _g8d.get("passed") else 0.0,
            "pump_guard_passed": bool((detail.get("gate9_pump_guard") or {}).get("passed", True)),
            "pump_guard_max_jump_pct": (detail.get("gate9_pump_guard") or {}).get("max_jump_pct"),
            "pump_guard_cooldown_hours": (detail.get("gate9_pump_guard") or {}).get("cooldown_hours"),
            "pump_guard_last_jump_pct": (detail.get("gate9_pump_guard") or {}).get("last_candle_jump_pct"),
            "gates_detail": detail,
        }
    return result


__all__ += [
    "RM1_PROFILE", "LEGACY_PROFILE", "RM1_STRATEGY_LABEL", "RM1_TIMEFRAME",
    "RM1_STRATEGY_VERSIONS", "RM1_ACTIVE_VERSION", "get_active_rm1_version",
    "RM1_LL_PARAMS", "RM1_EMA_LENGTHS", "RM1_EMA_MODE", "RM1_EMA_BASE",
    "RM1_TRF_PERIODS", "RM1_TRF_WINDOW", "RM1_TRAILING_RECLAIM_BARS",
    "RM1_LMR_PARAMS", "RM1_RISK_PROFILE", "RM1_CONTEXT_LABELS",
    "rm1_trailing_reclaim_defaults",
    "evaluate_rm1_gate1_ll", "evaluate_rm1_gate2_ema_price",
    "evaluate_rm1_gate7_adx_live", "evaluate_rm1_gate7_adx_4h",
    "evaluate_rm1_gate9_pump_guard",
    "evaluate_rm1_trailing_reclaim", "evaluate_rm1_hot_funnel",
]
