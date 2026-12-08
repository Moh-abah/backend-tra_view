# app/liquidity_auto/retest_engine.py
"""✅ LIQ-FUTURES-24-7-MASTER — محرك اختبار الفيبو السببي 100%
(Breakout → Retest → Rebreak — Zero-Lookahead Bar-by-Bar State Machine).

(الباب 2.3 — راصد «اختراق الفيبو → إعادة الاختبار → الانفجار الثاني»)

آلة الحالة الصارمة على آخر 120 شمعة مغلقة:
  · نحتفظ بـ vol_sum_so_far / vol_count_so_far من الشموع [0..i-1] فقط
    (avg_vol_before = vol_sum_so_far / vol_count_so_far) — الشمعة الحالية
    لا تدخل في متوسطها هي أبداً.
  · idle → first_breakout: عند أول شمعة i تغلق close > launch×1.015:
    first_break_idx=i · first_peak_price=c.high ·
    initial_vol_mult = max(c.volume/avg_vol_before, vol_ratio_hint) ·
    has_initial_liquidity = (initial_vol_mult >= 1.4).
  · first_breakout → retesting_now: عندما first_peak_price >= launch×1.035
    وتأتي شمعة لاحقة i > first_peak_idx بـ low <= launch×1.025:
    إن كان low < launch×0.75 ← يُلغى النمط فوراً، وإلا stage=retesting_now.
  · retesting_now → rebreak_now (الدخول المؤكد 💎): تحديث
    retest_low=min(...) وإن هبط تحت launch×0.75 يُلغى؛ وبمجرد إغلاق أول
    شمعة خضراء (close>open) فوق الخط (close > launch×1.015) يتثبت القرار
    النهائي: entry_price=c.close · entry_time_ms=c.open_time ·
    held_fibo_floor=(retest_low >= launch×0.85) ·
    is_golden_explosion = has_initial_liquidity AND held_fibo_floor.
  · لا يُشترط بقاء السعر فوق الفيبو بعد ذلك (صفر انحياز بقاء — أي صفقة
    دخلت تُحسب نتيجتها بصدق سواء ربحت أو ضربت الوقف).

ضمان صفر الاستشراق (الباب السابع §2):
  كل انتقال يُقيَّم من الشموع [0..i] فقط. الدالة نقية (pure) وحتمية
  (deterministic) — بتر الشموع عند شمعة الدخول يعطي نفس entry_price و
  is_golden_explosion بنسبة 100% (يُثبته verify_liquidity_auto.py).

معادلة الدرجة score من 100 (الباب 10.1 — حرفياً):
  first_breakout: min(60, round(25 + first_peak_pct))
  retesting_now : min(92, round(55 + min(25, first_peak_pct×0.8) +
                     (5 if held_fibo_floor and has_initial_liquidity else 0)))
  rebreak_now   : min(100, round(65 + min(20, first_peak_pct×0.6) +
                     min(15, max(0, bounce_from_retest_pct)×0.5) +
                     (8 if is_golden_explosion else 0)))
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ===========================================================================
# ثوابت العقد (حرفياً من الباب 2.3)
# ===========================================================================
BREAKOUT_CLOSE_MULT = 1.015        # close > launch × 1.015 (الاختراق والانفجار)
PEAK_MIN_MULT = 1.035              # first_peak_price >= launch × 1.035
RETEST_TOUCH_MULT = 1.025          # low <= launch × 1.025 (لمس إعادة الاختبار)
CANCEL_BELOW_MULT = 0.75           # low < launch × 0.75 ← إلغاء النمط فوراً
FIBO_FLOOR_MULT = 0.85             # held_fibo_floor: retest_low >= launch × 0.85
INITIAL_LIQ_MULT = 1.4             # has_initial_liquidity: initial_vol_mult >= 1.4

STAGE_FIRST_BREAKOUT = "first_breakout"
STAGE_RETESTING_NOW = "retesting_now"
STAGE_REBREAK_NOW = "rebreak_now"
STAGES = (STAGE_FIRST_BREAKOUT, STAGE_RETESTING_NOW, STAGE_REBREAK_NOW)

#: مدد الفريمات بالملي ثانية (15m · 30m · 1h)
TF_MS: Dict[str, int] = {
    "15m": 15 * 60_000,
    "30m": 30 * 60_000,
    "1h": 60 * 60_000,
}


def tf_ms(tf: str) -> int:
    return TF_MS.get(str(tf), TF_MS["1h"])


def only_closed_candles(candles: List[Dict[str, Any]], tf: str,
                        now_ms: int) -> List[Dict[str, Any]]:
    """الدفاع السببي الأول: إسقاط أي شمعة لم تُغلق بعد (time + tf <= now).

    حتى لو أعادت نقطة الشموع شمعةً حيةً قيد التكوين فالمحرك لا يراها أبداً.
    """
    span = tf_ms(tf)
    return [c for c in candles if (int(c.get("time", 0)) + span) <= now_ms]


# ===========================================================================
# نتيجة النمط الواحد
# ===========================================================================
@dataclass
class RetestPattern:
    """نمط واحد مكتمل/جارٍ لعملة على فريم — كل الحقول من الماضي [0..i] فقط."""

    stage: str
    launch_line: float
    first_break_time_ms: int
    first_peak_price: float
    first_peak_idx: int
    initial_vol_mult: float
    has_initial_liquidity: bool
    # إعادة الاختبار
    retest_time_ms: Optional[int] = None
    retest_low: Optional[float] = None
    retest_low_time_ms: Optional[int] = None
    early_entry_price: Optional[float] = None
    early_entry_time_ms: Optional[int] = None
    # الانفجار الثاني (الدخول المؤكد)
    rebreak_time_ms: Optional[int] = None
    entry_price: Optional[float] = None
    held_fibo_floor: Optional[bool] = None
    is_golden_explosion: Optional[bool] = None
    # الإلغاء (نمط ميت — يُؤرشف)
    cancelled: bool = False
    cancel_reason: Optional[str] = None

    # ------------------------------------------------------------------
    # مقاييس العرض (تُحسب من حقول النمط نفسها — بلا أي شمعة مستقبلية)
    # ------------------------------------------------------------------
    def first_peak_pct(self) -> Optional[float]:
        if self.first_peak_price is None or not self.launch_line:
            return None
        return round((self.first_peak_price / self.launch_line - 1.0) * 100.0, 4)

    def retest_depth_pct(self) -> Optional[float]:
        if self.retest_low is None or not self.launch_line:
            return None
        return round((self.launch_line - self.retest_low) / self.launch_line * 100.0, 4)

    def dist_from_launch_pct(self, current_price: Optional[float]) -> Optional[float]:
        if current_price is None or not self.launch_line:
            return None
        return round((current_price / self.launch_line - 1.0) * 100.0, 4)

    def bounce_from_retest_pct(self, current_price: Optional[float]) -> Optional[float]:
        if current_price is None or self.retest_low is None or self.retest_low <= 0:
            return None
        return round((current_price / self.retest_low - 1.0) * 100.0, 4)

    def score(self, current_price: Optional[float] = None) -> int:
        """معادلة الدرجة من 100 — حرفياً من الباب 10.1."""
        fpp = self.first_peak_pct() or 0.0
        if self.stage == STAGE_FIRST_BREAKOUT:
            return int(min(60, round(25 + fpp)))
        if self.stage == STAGE_RETESTING_NOW:
            bonus = 5 if (self.held_fibo_floor and self.has_initial_liquidity) else 0
            return int(min(92, round(55 + min(25.0, fpp * 0.8) + bonus)))
        # rebreak_now
        bounce = self.bounce_from_retest_pct(current_price) or 0.0
        golden = 8 if self.is_golden_explosion else 0
        return int(
            min(
                100,
                round(
                    65
                    + min(20.0, fpp * 0.6)
                    + min(15.0, max(0.0, bounce) * 0.5)
                    + golden
                ),
            )
        )

    def to_snapshot_dict(self, current_price: Optional[float],
                         tp_pct: float, sl_pct: float) -> Dict[str, Any]:
        """تحويل النمط إلى صف لقطة جاهز للتخزين في liq_retest_snapshots."""
        confirmed = None
        if self.entry_price is not None:
            confirmed = {
                "price": self.entry_price,
                "time_ms": self.rebreak_time_ms,
                "tp_pct": tp_pct,
                "sl_pct": sl_pct,
                "tp_price": round(self.entry_price * (1 + tp_pct / 100.0), 10),
                "sl_price": round(self.entry_price * (1 - sl_pct / 100.0), 10),
                "is_golden_explosion": bool(self.is_golden_explosion),
                "held_fibo_floor": bool(self.held_fibo_floor),
                "has_initial_liquidity": bool(self.has_initial_liquidity),
                "initial_vol_mult": round(self.initial_vol_mult, 4),
            }
        early = None
        if self.early_entry_price is not None:
            early = {
                "price": self.early_entry_price,
                "time_ms": self.early_entry_time_ms,
                "tp_pct": tp_pct,
                "sl_pct": sl_pct,
                "tp_price": round(self.early_entry_price * (1 + tp_pct / 100.0), 10),
                "sl_price": round(self.early_entry_price * (1 - sl_pct / 100.0), 10),
            }
        return {
            "stage": self.stage,
            "launch_line": self.launch_line,
            "current_price": current_price,
            "dist_from_launch_pct": self.dist_from_launch_pct(current_price),
            "first_peak_price": self.first_peak_price,
            "first_peak_pct": self.first_peak_pct(),
            "retest_low_price": self.retest_low,
            "retest_depth_pct": self.retest_depth_pct(),
            "bounce_from_retest_pct": self.bounce_from_retest_pct(current_price),
            "initial_vol_mult": round(self.initial_vol_mult, 4),
            "has_initial_liquidity": bool(self.has_initial_liquidity),
            "held_fibo_floor": self.held_fibo_floor,
            "is_golden_explosion": self.is_golden_explosion,
            "score": self.score(current_price),
            "first_break_time_ms": self.first_break_time_ms,
            "retest_time_ms": self.retest_time_ms,
            "retest_low_time_ms": self.retest_low_time_ms,
            "rebreak_time_ms": self.rebreak_time_ms,
            "confirmed_entry_json": confirmed,
            "early_entry_json": early,
            "archived_only": bool(self.cancelled),
            "cancel_reason": self.cancel_reason,
        }


# ===========================================================================
# ✅ آلة الحالة السببية الصارمة — الدالة النقية (قلب صفر الاستشراق)
# ===========================================================================
def run_retest_scan(
    candles: List[Dict[str, Any]],
    launch_line: float,
    vol_ratio_hint: float = 0.0,
    tf: str = "1h",
    now_ms: Optional[int] = None,
) -> List[RetestPattern]:
    """تشغيل آلة الحالة شمعة-بشمعة على نافذة الشموع المغلقة.

    دالة نقية 100%: نفس المدخلات ⇐ نفس المخرجات حتماً (قابلة للبتر والاختبار).
    تعيد كل أنماط النافذة (المكتملة والملغاة) مرتبة زمنياً — آخرها النشط.

    قواعد السببية الحرفية:
      * متوسط الحجم قبل الشمعة i يُحسب من الشموع [0..i-1] حصراً.
      * أي انتقال يُقيَّم ببيانات متاحة عند إغلاق الشمعة i فقط.
      * قرار الدخول (entry_price/is_golden) يتثبت لحظياً ونهائياً عند شمعة
        الانفجار — ولا يُعاد تقييمه بعدها أبداً.
    """
    launch = float(launch_line or 0.0)
    if launch <= 0:
        return []

    closed = only_closed_candles(candles, tf, now_ms=now_ms or (2**62))
    if len(closed) < 3:
        return []

    patterns: List[RetestPattern] = []

    state = "idle"
    vol_sum = 0.0
    vol_count = 0
    cur: Optional[RetestPattern] = None

    for i, c in enumerate(closed):
        o = float(c.get("open", 0.0) or 0.0)
        h = float(c.get("high", 0.0) or 0.0)
        lo = float(c.get("low", 0.0) or 0.0)
        cl = float(c.get("close", 0.0) or 0.0)
        v = float(c.get("volume", 0.0) or 0.0)
        t = int(c.get("time", 0) or 0)

        if state == "idle":
            # --- idle → first_breakout (أول إغلاق فوق launch×1.015) ---
            if vol_count > 0 and cl > launch * BREAKOUT_CLOSE_MULT:
                avg_before = vol_sum / vol_count
                vol_mult_candle = (v / avg_before) if avg_before > 0 else 0.0
                cur = RetestPattern(
                    stage=STAGE_FIRST_BREAKOUT,
                    launch_line=launch,
                    first_break_time_ms=t,
                    first_peak_price=h,
                    first_peak_idx=i,
                    initial_vol_mult=max(vol_mult_candle, float(vol_ratio_hint or 0.0)),
                    has_initial_liquidity=(
                        max(vol_mult_candle, float(vol_ratio_hint or 0.0)) >= INITIAL_LIQ_MULT
                    ),
                )
                state = STAGE_FIRST_BREAKOUT

        elif state == STAGE_FIRST_BREAKOUT:
            assert cur is not None
            # تتبع القمة (من الماضي فقط — حتى الشمعة i الحالية)
            if h > cur.first_peak_price:
                cur.first_peak_price = h
                cur.first_peak_idx = i
            # --- first_breakout → retesting_now ---
            if (
                cur.first_peak_price >= launch * PEAK_MIN_MULT
                and i > cur.first_peak_idx
                and lo <= launch * RETEST_TOUCH_MULT
            ):
                if lo < launch * CANCEL_BELOW_MULT:
                    cur.cancelled = True
                    cur.cancel_reason = "retest_below_75"
                    patterns.append(cur)
                    cur = None
                    state = "idle"
                else:
                    cur.stage = STAGE_RETESTING_NOW
                    cur.retest_time_ms = t
                    cur.retest_low = lo
                    cur.retest_low_time_ms = t
                    # الدخول المبكر: إغلاق شمعة أول لمس لإعادة الاختبار
                    cur.early_entry_price = cl
                    cur.early_entry_time_ms = t
                    state = STAGE_RETESTING_NOW

        elif state == STAGE_RETESTING_NOW:
            assert cur is not None
            # تحديث قاع إعادة الاختبار (ما لم ينكسر خط 0.75)
            if cur.retest_low is None or lo < cur.retest_low:
                cur.retest_low = lo
                cur.retest_low_time_ms = t
            if cur.retest_low is not None and cur.retest_low < launch * CANCEL_BELOW_MULT:
                cur.cancelled = True
                cur.cancel_reason = "broke_fibo_floor_75"
                patterns.append(cur)
                cur = None
                state = "idle"
            elif cl > o and cl > launch * BREAKOUT_CLOSE_MULT:
                # --- retesting_now → rebreak_now (الدخول المؤكد 💎) ---
                cur.stage = STAGE_REBREAK_NOW
                cur.rebreak_time_ms = t
                cur.entry_price = cl
                cur.held_fibo_floor = (
                    cur.retest_low is not None and cur.retest_low >= launch * FIBO_FLOOR_MULT
                )
                cur.is_golden_explosion = bool(
                    cur.has_initial_liquidity and cur.held_fibo_floor
                )
                # القرار نهائي عند هذه الشمعة — لا اعتبار لأي شيء بعدها
                patterns.append(cur)
                cur = None
                state = "idle"

        # تراكم الحجم بعد المعالجة — الشمعة i لا تدخل في متوسطها هي
        vol_sum += v
        vol_count += 1

    # نمط جارٍ لم يكتمل بعد (first_breakout أو retesting_now حيّان)
    if cur is not None:
        patterns.append(cur)

    return patterns


def active_pattern(patterns: List[RetestPattern]) -> Optional[RetestPattern]:
    """آخر نمط حيّ (غير ملغى) — النمط النشط للعرض والتتبع."""
    for p in reversed(patterns):
        if not p.cancelled:
            return p
    return None


__all__ = [
    "TF_MS",
    "STAGES",
    "STAGE_FIRST_BREAKOUT",
    "STAGE_RETESTING_NOW",
    "STAGE_REBREAK_NOW",
    "RetestPattern",
    "run_retest_scan",
    "active_pattern",
    "only_closed_candles",
    "tf_ms",
]
