# app/services/indicators/fvg_gate.py
"""✅ V4.3 BEARISH-FVG-GATE1 — بوابة منع الدخول تحت/داخل فجوة العرض الهابطة (Bearish FVG).

مستخلصة حرفياً من مؤشر Super OrderBlock / FVG / BoS (IMIN/OB.txt · makuchaku & eFe):
  • Bearish FVG على الشموع المغلقة للفريم الأعلى (1D و 1h):
      high[k] < low[k - 2]  ⇒  منطقة العرض [bottom = high[k], top = low[k - 2]]
  • الإلغاء (Mitigation · touch):
      بمجرد أن يلامس ذيل شمعة لاحقة (high >= bottom) قاع الفجوة تُزال من النشطة.
  • سقف الصناديق النشطة: max_boxes = 10 (مطابق لـ fvgMaxBoxSet=10 في OB.txt).
  • حداثة الفجوة: age <= max_age_bars (100 شمعة من نفس الفريم).
  • شرط المنع (Zero-Lookahead):
      يُمنع دخول الشراء (LONG) إذا كان السعر الحي داخل الفجوة أو أسفل قاعها بمسافة <= max_dist_pct (3.0%).

وحدة مشتركة (Single Source of Truth) بين:
  1. محرك الباك-تست (app/backtest/engine1.py)
  2. الماسح الحي (app/services/strategy/live_registry.py — صفر نداءات شبكة إضافية!)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

_TF_MS: Dict[str, int] = {
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
    "1d": 24 * 60 * 60 * 1000,
}


def _norm_tf(tf: str) -> str:
    s = str(tf or "").strip().lower()
    return s if s in _TF_MS else "1h"


def _compute_active_bear_fvgs_per_bar(
    hh: np.ndarray,
    hl: np.ndarray,
    *,
    max_boxes: int = 10,
) -> List[Tuple[Tuple[float, float, int], ...]]:
    """حساب قائمة فجوات العرض الهابطة النشطة (غير المُغلقة · touch) عند إغلاق كل شمعة k."""
    m = len(hh)
    snaps: List[Tuple[Tuple[float, float, int], ...]] = [()] * m
    active: List[Tuple[float, float, int]] = []
    for k in range(m):
        hk = float(hh[k])
        if active:
            active = [b for b in active if hk < b[0]]
        if k >= 2:
            low_2 = float(hl[k - 2])
            if hk < low_2:
                active.append((hk, low_2, k))
                if len(active) > max_boxes:
                    active.pop(0)
        snaps[k] = tuple(active)
    return snaps


def _is_price_blocked_by_boxes(
    px: float,
    boxes: Sequence[Tuple[float, float, int]],
    cur_k: int,
    *,
    max_dist_pct: float = 3.0,
    max_age_bars: int = 100,
) -> bool:
    if px <= 0.0 or not boxes:
        return False
    for bot, top, born_k in boxes:
        if max_age_bars > 0 and (cur_k - born_k) > max_age_bars:
            continue
        if px <= top and ((bot - px) / px * 100.0) <= max_dist_pct:
            return True
    return False


def build_backtest_bearish_fvg_blocked_mask(
    ts_ms: np.ndarray,
    h_1m: np.ndarray,
    l_1m: np.ndarray,
    c_1m: np.ndarray,
    *,
    timeframes: Sequence[str] = ("1d", "1h"),
    max_dist_pct: float = 3.0,
    max_age_bars: int = 100,
    max_boxes: int = 10,
) -> np.ndarray:
    """بناء قناع بولياني (طول N مساوٍ لشموع 1m) يحدد عند إغلاق كل شمعة 1m
    هل الدخول محجوب بوجود Bearish FVG غير مُغلقة على أي من الفريمات المطلوبة (صفر تسرّب مستقبلي).
    """
    n = len(c_1m)
    blocked = np.zeros(n, dtype=bool)
    if n == 0:
        return blocked

    for raw_tf in timeframes:
        tf = _norm_tf(raw_tf)
        tf_ms = _TF_MS[tf]
        buckets = (ts_ms // tf_ms) * tf_ms
        change = np.empty(n, dtype=bool)
        change[0] = True
        change[1:] = buckets[1:] != buckets[:-1]
        starts = np.flatnonzero(change)
        htf_open_ms = buckets[starts]
        htf_close_ms = htf_open_ms + tf_ms
        hh = np.maximum.reduceat(h_1m, starts)
        hl = np.minimum.reduceat(l_1m, starts)

        snaps = _compute_active_bear_fvgs_per_bar(hh, hl, max_boxes=max_boxes)
        last_closed = np.searchsorted(htf_close_ms, ts_ms + 60_000, side="right") - 1

        for i in range(n):
            if blocked[i]:
                continue
            k = int(last_closed[i])
            if k < 2:
                continue
            boxes = snaps[k]
            if not boxes:
                continue
            if _is_price_blocked_by_boxes(
                float(c_1m[i]),
                boxes,
                k,
                max_dist_pct=max_dist_pct,
                max_age_bars=max_age_bars,
            ):
                blocked[i] = True
    return blocked


def check_live_bearish_fvg_ok(
    *,
    live_price: float,
    candles_by_tf: Dict[str, List[Dict[str, Any]]],
    now_ms: int,
    timeframes: Sequence[str] = ("1d", "1h"),
    max_dist_pct: float = 3.0,
    max_age_bars: int = 100,
    max_boxes: int = 10,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.1ms · صفر نداءات شبكة!) للماسح الحي.

    يستخدم الشموع المغلقة فقط (open_time + tf_ms <= now_ms + 60_000) في 1D و 1h،
    ويعيد (passed, blocking_info) حيث passed=True يعني لا توجد Bearish FVG مانعة.
    """
    px = float(live_price or 0.0)
    if px <= 0.0:
        return True, None

    for raw_tf in timeframes:
        tf = _norm_tf(raw_tf)
        tf_ms = _TF_MS[tf]
        bars = candles_by_tf.get(tf) or candles_by_tf.get(raw_tf) or []
        if len(bars) < 3:
            continue
        # استبعاد الشمعة الجارية غير المغلقة بعد (Zero-Lookahead!)
        closed_h: List[float] = []
        closed_l: List[float] = []
        cutoff = now_ms + 60_000 if now_ms > 0 else 0
        for b in bars:
            ot = int(b.get("open_time") or b.get("timestamp") or 0)
            if cutoff > 0 and ot > 0 and (ot + tf_ms) > cutoff:
                continue
            closed_h.append(float(b.get("high") or 0.0))
            closed_l.append(float(b.get("low") or 0.0))
        if len(closed_h) < 3:
            continue
        hh = np.asarray(closed_h, dtype=np.float64)
        hl = np.asarray(closed_l, dtype=np.float64)
        snaps = _compute_active_bear_fvgs_per_bar(hh, hl, max_boxes=max_boxes)
        last_k = len(closed_h) - 1
        boxes = snaps[last_k]
        for bot, top, born_k in boxes:
            age = last_k - born_k
            if max_age_bars > 0 and age > max_age_bars:
                continue
            dist_pct = (bot - px) / px * 100.0
            if px <= top and dist_pct <= max_dist_pct:
                return False, {
                    "tf": tf,
                    "bottom": round(bot, 8),
                    "top": round(top, 8),
                    "dist_pct": round(dist_pct, 3),
                    "age_bars": age,
                }
    return True, None
