# =============================================================================
# ✅ PPDD-OB-GATE1 — بوابة Super OrderBlock Bearish PPDD OB (makuchaku & eFe)
# =============================================================================
# مؤشر إضافي معزول 100% (Additive-Only) ومرن لكل الاستراتيجيات:
#   - ينفّذ معادلة Bearish PPDD OB الحرفية من OB.txt (Pine v5):
#       hih = ta.pivothigh(high, pivotLookup, pivotLookup)
#       top = ta.valuewhen(hih, high[pivotLookup], 0)
#       isObDown(0) = isUp(1) and isDown(0) and close[0] < low[1]
#       premiumPremium = isObDown(0) and (
#           (max(high[0], high[1]) > top and close[0] < top) or
#           (max(high[0], high[1]) > top[1] and close[0] < top[1])
#       )
#   - يُحسب على أي فريم أعلى (افتراضياً "4h") ويُسقط خط قمته سببياً على شموع الشارت
#     (افتراضياً confirmed بعد إغلاق شمعة 4h — صفر إعادة رسم).
#   - آلة البوابة على فريم الشارت (1m أو غيره):
#       * بداية الشارت قبل أول مثلث أحمر: مفتوحة (initial_open=True).
#       * ظهور مثلث أحمر جديد: يتحدّث الخط فوراً لأحدث مثلث وتُقفل البوابة.
#       * الفتح: إغلاق break_bars شمعة (افتراضياً 1) خضراء (close > open)
#         عند/فوق الخط (close >= line).
#       * إعادة القفل: إذا هبط السعر وأغلق تحت الخط (close < line) تُقفل فوراً.
#   - الأعمدة المُصدَّرة لمحرك الباك-تست:
#       ind_ppdd_gate_on (1.0 / 0.0) · ind_ppdd_level · ind_ppdd_event · ind_ppdd_break
# =============================================================================

from __future__ import annotations

import bisect
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.services.indicators.zigzag_fib_core import norm_candles

PPDD_OB_ENGINE_NAME = "ppdd_ob_gate_v1"

_TF_SECONDS: Dict[str, int] = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "8h": 28800, "12h": 43200,
    "1d": 86400, "3d": 259200, "1w": 604800,
    "60": 3600, "240": 14400, "1440": 86400,
}


def _tf_to_seconds(tf: Any) -> Tuple[str, int]:
    s = str(tf or "4h").strip().lower()
    if s in _TF_SECONDS:
        sec = _TF_SECONDS[s]
        canon = {"60": "1h", "240": "4h", "1440": "1d"}.get(s, s)
        return canon, sec
    if s.isdigit():
        mins = max(1, int(s))
        return f"{mins}m", mins * 60
    return "4h", 14400


def _to_epoch_sec(raw_t: Any) -> int:
    if isinstance(raw_t, (int, float)):
        v = int(raw_t)
        return v // 1000 if v > 10_000_000_000 else v
    if isinstance(raw_t, str):
        return int(datetime.fromisoformat(raw_t.replace("Z", "+00:00")).timestamp())
    return 0


def _aggregate_htf(
    t_sec: List[int],
    o: List[float],
    h: List[float],
    l: List[float],
    c: List[float],
    tf_sec: int,
) -> Tuple[List[int], List[float], List[float], List[float], List[float]]:
    bt: List[int] = []
    bo: List[float] = []
    bh: List[float] = []
    bl: List[float] = []
    bc: List[float] = []
    cur_b = -1
    for i in range(len(t_sec)):
        b = (t_sec[i] // tf_sec) * tf_sec
        if b != cur_b:
            cur_b = b
            bt.append(b)
            bo.append(float(o[i]))
            bh.append(float(h[i]))
            bl.append(float(l[i]))
            bc.append(float(c[i]))
        else:
            hi = float(h[i])
            lo = float(l[i])
            if hi > bh[-1]:
                bh[-1] = hi
            if lo < bl[-1]:
                bl[-1] = lo
            bc[-1] = float(c[i])
    return bt, bo, bh, bl, bc


def _detect_bearish_ppdd_events(
    bt: List[int],
    bo: List[float],
    bh: List[float],
    bl: List[float],
    bc: List[float],
    tf_sec: int,
    pivot_lookup: int = 1,
    level_source: str = "wick_max",
    htf_mode: str = "confirmed",
) -> List[Dict[str, Any]]:
    """كشف جميع أحداث Bearish PPDD OB على شموع الفريم الأعلى (مطابق حرفياً لـ OB.txt)."""
    m = len(bc)
    L = max(1, min(5, int(pivot_lookup or 1)))
    if m < 2 * L + 2:
        return []

    # 1) ta.pivothigh(high, L, L) + ta.valuewhen(hih, high[L], 0) — مطابق لـ Pine v5
    top_arr: List[Optional[float]] = [None] * m
    cur_top: Optional[float] = None
    for j in range(m):
        # المحور المرشح عند k = j - L يُؤكد عند الشمعة j
        k = j - L
        if k >= L and j < m:
            hk = bh[k]
            left_ok = all(hk >= bh[k - d] for d in range(1, L + 1))
            right_ok = all(hk > bh[k + d] for d in range(1, L + 1))
            if left_ok and right_ok:
                cur_top = hk
        top_arr[j] = cur_top

    # 2) كشف premiumPremium = Bearish PPDD OB (سطر 275 من OB.txt)
    use_live = str(htf_mode or "confirmed").strip().lower() == "live"
    lvl_src = str(level_source or "wick_max").strip().lower()
    events: List[Dict[str, Any]] = []

    for j in range(1, m):
        is_up_prev = bc[j - 1] > bo[j - 1]
        is_dn_cur = bc[j] < bo[j]
        is_ob_dn = is_up_prev and is_dn_cur and (bc[j] < bl[j - 1])
        if not is_ob_dn:
            continue
        t0 = top_arr[j]
        t1 = top_arr[j - 1]
        hmax = max(bh[j], bh[j - 1])
        cond0 = (t0 is not None) and (hmax > t0) and (bc[j] < t0)
        cond1 = (t1 is not None) and (hmax > t1) and (bc[j] < t1)
        if not (cond0 or cond1):
            continue

        if lvl_src == "body_max":
            level_px = max(bo[j], bc[j], bo[j - 1], bc[j - 1])
        elif lvl_src == "candle_high":
            level_px = bh[j]
        else:
            # wick_max (الافتراضي — سطر 168 في OB.txt: math.max(high[2], high[1]))
            level_px = hmax

        # وقت اعتماد الحدث سببياً على الشارت
        confirm_sec = bt[j] if use_live else (bt[j] + tf_sec)
        events.append({
            "htf_bar": j,
            "htf_open_sec": bt[j],
            "confirm_sec": confirm_sec,
            "level": float(level_px),
            "high_cur": float(bh[j]),
            "high_prev": float(bh[j - 1]),
            "top_ref": float(t0 if cond0 else t1),
        })

    return events


def ppdd_ob_gate(
    candles: Any,
    timeframe: str = "4h",
    pivot_lookup: int = 1,
    level_source: str = "wick_max",
    break_bars: int = 1,
    require_green: bool = True,
    relock_below: bool = True,
    initial_open: bool = True,
    htf_mode: str = "confirmed",
    htf_candles: Optional[Any] = None,
) -> Dict[str, Any]:
    """بوابة Super OrderBlock Bearish PPDD OB مسقطة سببياً على شموع القاعدة."""
    t_raw, o, h, l, c = norm_candles(candles)
    n = len(c)
    t_sec = [_to_epoch_sec(x) for x in t_raw]

    tf_label, tf_sec = _tf_to_seconds(timeframe)
    if htf_candles:
        ht_raw, bo, bh, bl, bc = norm_candles(htf_candles)
        bt = [_to_epoch_sec(x) for x in ht_raw]
    else:
        bt, bo, bh, bl, bc = _aggregate_htf(t_sec, o, h, l, c, tf_sec)
    events = _detect_bearish_ppdd_events(
        bt, bo, bh, bl, bc,
        tf_sec=tf_sec,
        pivot_lookup=pivot_lookup,
        level_source=level_source,
        htf_mode=htf_mode,
    )

    gate_on_arr: List[float] = [0.0] * n
    level_arr: List[Optional[float]] = [None] * n
    event_arr: List[float] = [0.0] * n
    break_arr: List[float] = [0.0] * n
    lines: List[Dict[str, Any]] = []

    req_bars = max(1, int(break_bars or 1))
    req_green = bool(require_green)
    do_relock = bool(relock_below)

    gate_on = bool(initial_open)
    active_level: Optional[float] = None
    active_line_idx: Optional[int] = None
    streak = 0
    ev_i = 0

    for i in range(n):
        ti = t_sec[i]
        # 1) هل تأكد مثلث أحمر Bearish PPDD OB جديد (عند إغلاق شمعة 4h)؟
        while ev_i < len(events) and events[ev_i]["confirm_sec"] <= ti:
            ev = events[ev_i]
            ev_i += 1
            if active_line_idx is not None and lines[active_line_idx]["status"] == "active":
                lines[active_line_idx]["status"] = "superseded"
                lines[active_line_idx]["end_bar"] = i
                lines[active_line_idx]["end_time"] = t_raw[i]
            active_level = float(ev["level"])
            gate_on = False
            streak = 0
            event_arr[i] = 1.0
            lines.append({
                "id": len(lines) + 1,
                "price": active_level,
                "start_bar": i,
                "start_time": t_raw[i],
                "end_bar": i,
                "end_time": t_raw[i],
                "status": "active",
                "break_bar": None,
                "break_time": None,
                "timeframe": tf_label,
                "style": {"color": "#EF4444", "dash": "dashed", "width": 2},
            })
            active_line_idx = len(lines) - 1

        ci = float(c[i])
        oi = float(o[i])

        # 2) إعادة القفل الفوري إذا هبط السعر وأغلق تحت الخط
        if do_relock and gate_on and active_level is not None and ci < active_level:
            gate_on = False
            streak = 0
            if active_line_idx is not None:
                lines[active_line_idx]["status"] = "active"

        # 3) فحص فتح البوابة: إغلاق break_bars شمعة خضراء عند/فوق الخط (close >= level)
        if (not gate_on) and active_level is not None:
            bar_ok = (ci >= active_level) and ((not req_green) or (ci > oi))
            if bar_ok:
                streak += 1
            else:
                streak = 0
            if streak >= req_bars:
                gate_on = True
                break_arr[i] = 1.0
                if active_line_idx is not None:
                    lines[active_line_idx]["status"] = "broken"
                    lines[active_line_idx]["break_bar"] = i
                    lines[active_line_idx]["break_time"] = t_raw[i]

        if active_line_idx is not None:
            lines[active_line_idx]["end_bar"] = i
            lines[active_line_idx]["end_time"] = t_raw[i]

        gate_on_arr[i] = 1.0 if gate_on else 0.0
        level_arr[i] = active_level

    return {
        "engine": PPDD_OB_ENGINE_NAME,
        "name": f"Super OB Bearish PPDD Gate ({tf_label})",
        "bars": n,
        "lines": lines,
        "events": events,
        "series": {
            "ppdd_gate_on": gate_on_arr,
            "ppdd_level": level_arr,
            "ppdd_event": event_arr,
            "ppdd_break": break_arr,
        },
        "meta": {
            "timeframe": tf_label,
            "pivot_lookup": int(pivot_lookup),
            "level_source": level_source,
            "break_bars": req_bars,
            "require_green": req_green,
            "relock_below": do_relock,
            "initial_open": bool(initial_open),
            "htf_mode": htf_mode,
            "total_events": len(events),
        },
    }
