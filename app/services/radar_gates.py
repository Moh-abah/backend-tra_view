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
