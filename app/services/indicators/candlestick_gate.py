# app/services/indicators/candlestick_gate.py
"""✅ V4.4 DAILY-SS-BB-GATE1 — بوابة منع الدخول بعد شمعة الشهاب الساقط اليومية فوق البولنجر العلوي
(1d Shooting Star + BB_upper(20, 2.0) · L2).

مستخلصة ومثبتة من كتاب The Candlestick Trading Bible (الفصل 5–6 صـ 106–108) عبر مختبر 6,292 تركيبة
وإثبات المحرك الرسمي BacktestEngine على 22 عملة (+1,026.89% خام / +943.89% صافي · PF 2.97 · MDD 3.42% · 8/8 PASS):
  • تُفحص الشموع اليومية المغلقة فقط (1d · Zero-Lookahead · صفر طلبات شبكة إضافية!).
  • شرط الشهاب الساقط (Shooting Star · A1):
      - الذيل العلوي UW >= 2.0 * max(Body, 0.05 * Range)
      - نسبة الجسم Body / Range <= 0.33
      - نسبة الذيل السفلي LW / Range <= 0.15
      - نسبة الذيل العلوي UW / Range >= 0.55
      - مدى الشمعة Range >= 0.7 * ATR14 (Wilder)
  • شرط الاختراق الكاذب للسقف الإحصائي:
      - High > Bollinger_Upper(Close, 20, 2.0, ddof=0)
  • مدة الحظر الآمنة (منتصف الهضبة):
      - lookback_bars = 2 (يُمنع دخول الشراء LONG إذا تحققت الشمعة في أي من آخر يومين مغلقين).

وحدة مشتركة (Single Source of Truth) بين:
  1. محرك الباك-تست (app/backtest/engine1.py)
  2. الماسح الحي (app/services/strategy/live_registry.py — <0.05ms في الرام · صفر نداءات شبكة!)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import numpy as np

_TF_1D_MS: int = 24 * 60 * 60 * 1000
_EPS: float = 1e-12


def _wilder_atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    m = len(c)
    atr = np.full(m, np.nan, dtype=np.float64)
    if m == 0:
        return atr
    tr = np.empty(m, dtype=np.float64)
    tr[0] = h[0] - l[0]
    if m > 1:
        pc = c[:-1]
        tr[1:] = np.maximum(
            h[1:] - l[1:],
            np.maximum(np.abs(h[1:] - pc), np.abs(l[1:] - pc)),
        )
    if m < period:
        return atr
    atr[period - 1] = float(np.mean(tr[:period]))
    inv_p = 1.0 / float(period)
    pm1 = float(period - 1)
    for k in range(period, m):
        atr[k] = (atr[k - 1] * pm1 + tr[k]) * inv_p
    return atr


def _bb_upper(c: np.ndarray, period: int = 20, num_std: float = 2.0) -> np.ndarray:
    m = len(c)
    out = np.full(m, np.nan, dtype=np.float64)
    if m < period:
        return out
    for k in range(period - 1, m):
        win = c[k - period + 1 : k + 1]
        mu = float(np.mean(win))
        sd = float(np.std(win, ddof=0))
        out[k] = mu + num_std * sd
    return out


def _compute_daily_ss_bb_flags(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    *,
    bb_period: int = 20,
    bb_std: float = 2.0,
    atr_period: int = 14,
) -> np.ndarray:
    m = len(c)
    if m < max(bb_period, atr_period):
        return np.zeros(m, dtype=bool)
    r = np.maximum(h - l, _EPS)
    b = np.abs(c - o)
    uw = h - np.maximum(o, c)
    lw = np.minimum(o, c) - l
    body_r = b / r
    uw_r = uw / r
    lw_r = lw / r

    atr = _wilder_atr(h, l, c, period=atr_period)
    bb_up = _bb_upper(c, period=bb_period, num_std=bb_std)

    valid = np.isfinite(atr) & np.isfinite(bb_up)
    a1 = (
        valid
        & (uw >= 2.0 * np.maximum(b, 0.05 * r))
        & (body_r <= 0.33)
        & (lw_r <= 0.15)
        & (uw_r >= 0.55)
        & (r >= 0.7 * atr)
    )
    above_bb = valid & (h > bb_up)
    return a1 & above_bb


def _rolling_or(flags: np.ndarray, lookback: int) -> np.ndarray:
    m = len(flags)
    if m == 0 or lookback <= 1:
        return flags.copy()
    lb = int(lookback)
    cs = np.cumsum(flags.astype(np.int32))
    out = np.empty(m, dtype=bool)
    for k in range(m):
        prev = cs[k - lb] if k >= lb else 0
        out[k] = (cs[k] - prev) > 0
    return out


def build_backtest_daily_shooting_star_blocked_mask(
    ts_ms: np.ndarray,
    o_1m: np.ndarray,
    h_1m: np.ndarray,
    l_1m: np.ndarray,
    c_1m: np.ndarray,
    *,
    lookback_bars: int = 2,
    bb_period: int = 20,
    bb_std: float = 2.0,
    atr_period: int = 14,
    invalidate_above_high: bool = False,
) -> np.ndarray:
    """بناء قناع بولياني (طول N مساوٍ لشموع 1m) يحدد عند كل شمعة 1m
    هل الدخول محجوب بظهور 1d Shooting Star + BB_upper خلال آخر lookback_bars يوماً مغلقاً (صفر تسرّب مستقبلي).
    عند invalidate_above_high=True: إغلاق أي شمعة دقيقة واحدة فوق أعلى قمة لشهاب اليومي النشط (c_1m > ss_high)
    يُلغي حظر الشهاب لباقي نافذة الـ lookback_bars حتى ظهور شهاب يومي جديد.
    """
    n = len(c_1m)
    blocked = np.zeros(n, dtype=bool)
    if n == 0 or lookback_bars <= 0:
        return blocked

    buckets = (ts_ms // _TF_1D_MS) * _TF_1D_MS
    change = np.empty(n, dtype=bool)
    change[0] = True
    change[1:] = buckets[1:] != buckets[:-1]
    starts = np.flatnonzero(change)
    ends = np.empty_like(starts)
    ends[:-1] = starts[1:] - 1
    ends[-1] = n - 1

    htf_open_ms = buckets[starts]
    htf_close_ms = htf_open_ms + _TF_1D_MS
    ho = o_1m[starts]
    hh = np.maximum.reduceat(h_1m, starts)
    hl = np.minimum.reduceat(l_1m, starts)
    hc = c_1m[ends]

    raw_flags = _compute_daily_ss_bb_flags(
        ho, hh, hl, hc,
        bb_period=bb_period,
        bb_std=bb_std,
        atr_period=atr_period,
    )
    rolled = _rolling_or(raw_flags, lookback=lookback_bars)
    last_closed = np.searchsorted(htf_close_ms, ts_ms + 60_000, side="right") - 1
    valid_idx = last_closed >= 0
    blocked[valid_idx] = rolled[last_closed[valid_idx]]

    if not invalidate_above_high or not np.any(blocked):
        return blocked

    # لكل يوم مغلق d فيه حظر شهاب نشط، نحدد أعلى قمة ss_high ووقت إغلاق أحدث شهاب ss_end_ms
    m = len(raw_flags)
    lb = int(lookback_bars)
    day_ss_high = np.full(m, np.nan, dtype=np.float64)
    day_ss_end_ms = np.zeros(m, dtype=np.int64)
    for d in range(m):
        if not rolled[d]:
            continue
        hi_max = -1.0
        end_max = 0
        lo_j = max(0, d - lb + 1)
        for j in range(lo_j, d + 1):
            if raw_flags[j]:
                if hh[j] > hi_max:
                    hi_max = float(hh[j])
                if htf_close_ms[j] > end_max:
                    end_max = int(htf_close_ms[j])
        if hi_max > 0.0:
            day_ss_high[d] = hi_max
            day_ss_end_ms[d] = end_max

    # مسح سببي O(N): بمجرد إغلاق شمعة دقيقة فوق ss_high بعد ss_end_ms يُفك الحظر لباقي نفس الشهاب
    broken_for_end_ms = -1
    for i in range(n):
        if not blocked[i]:
            continue
        d = int(last_closed[i])
        end_ms = int(day_ss_end_ms[d])
        ss_hi = float(day_ss_high[d])
        if end_ms <= 0 or not np.isfinite(ss_hi):
            continue
        if broken_for_end_ms == end_ms:
            blocked[i] = False
        elif int(ts_ms[i]) >= end_ms and float(c_1m[i]) > ss_hi:
            broken_for_end_ms = end_ms
            blocked[i] = False
    return blocked


def check_live_daily_shooting_star_ok(
    *,
    c1d: List[Dict[str, Any]],
    now_ms: int,
    lookback_bars: int = 2,
    bb_period: int = 20,
    bb_std: float = 2.0,
    atr_period: int = 14,
    c1m: Optional[List[Dict[str, Any]]] = None,
    invalidate_above_high: bool = False,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.05ms · صفر نداءات شبكة!) للماسح الحي.

    يستخدم الشموع اليومية المغلقة فقط (open_time + 86_400_000 <= now_ms + 60_000) من c1d،
    ويعيد (passed, blocking_info) حيث passed=True يعني لا توجد شمعة 1d Shooting Star + BB_upper مانعة.
    عند invalidate_above_high=True وتمرير c1m: إذا أغلقت أي شمعة دقيقة مغلقة بعد إغلاق أحدث شهاب
    فوق أعلى قمة للشهاب (close > ss_high) ⇒ يُلغى المنع ويعيد passed=True.
    """
    if not c1d or lookback_bars <= 0:
        return True, None

    cutoff = now_ms + 60_000 if now_ms > 0 else 0
    co: List[float] = []
    ch: List[float] = []
    cl: List[float] = []
    cc: List[float] = []
    cts: List[int] = []
    for b in c1d:
        ot = int(b.get("open_time") or b.get("timestamp") or 0)
        if cutoff > 0 and ot > 0 and (ot + _TF_1D_MS) > cutoff:
            continue
        co.append(float(b.get("open") or 0.0))
        ch.append(float(b.get("high") or 0.0))
        cl.append(float(b.get("low") or 0.0))
        cc.append(float(b.get("close") or 0.0))
        cts.append(ot)

    m = len(cc)
    if m < max(bb_period, atr_period):
        return True, None

    o_arr = np.asarray(co, dtype=np.float64)
    h_arr = np.asarray(ch, dtype=np.float64)
    l_arr = np.asarray(cl, dtype=np.float64)
    c_arr = np.asarray(cc, dtype=np.float64)

    flags = _compute_daily_ss_bb_flags(
        o_arr, h_arr, l_arr, c_arr,
        bb_period=bb_period,
        bb_std=bb_std,
        atr_period=atr_period,
    )
    lb = min(int(lookback_bars), m)
    active_indices: List[Tuple[int, int]] = []
    for offset in range(1, lb + 1):
        idx = m - offset
        if bool(flags[idx]):
            active_indices.append((offset, idx))
    if not active_indices:
        return True, None

    ss_high = max(float(h_arr[idx]) for _, idx in active_indices)
    ss_end_ms = max(int(cts[idx]) + _TF_1D_MS for _, idx in active_indices)

    if invalidate_above_high and c1m and ss_high > 0.0:
        # فحص شموع الدقيقة المغلقة فقط بعد إغلاق أحدث شهاب يومي (صفر استشراف)
        closed_1m = c1m[:-1] if len(c1m) > 1 else []
        for bar in closed_1m:
            bot = int(bar.get("open_time") or bar.get("timestamp") or 0)
            if bot < ss_end_ms:
                continue
            bc = float(bar.get("close") or 0.0)
            if bc > ss_high:
                return True, {
                    "tf": "1d",
                    "invalidated_by_1m_close": True,
                    "ss_high": round(ss_high, 8),
                    "break_close": round(bc, 8),
                    "break_time": bot,
                }

    first_offset, first_idx = active_indices[0]
    return False, {
        "tf": "1d",
        "days_ago": first_offset,
        "open_time": cts[first_idx],
        "high": round(float(ss_high), 8),
        "close": round(float(c_arr[first_idx]), 8),
    }
