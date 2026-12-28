# =============================================================================
# ✅ MACD-MATRIX-MTF1 — مصفوفة الماكدات متعددة الفريمات (26 إعداداً × 13 فريماً)
# =============================================================================
# محرك معزول 100% (لا يعدّل أي مؤشر قائم ولا يمس الرادار الحي RM1-V2) ينفّذ
# مصفوفة الماكد الكاملة بوفاء تام لـ TradingView (CM_Ult_MacD_MTF):
#   - MACD Line   = EMA(close, fast) - EMA(close, slow)  (بذرة SMA كـ ta.ema)
#   - Signal Line = SMA(macd_line, signal)               (الافتراضي الموحّد SMA)
#   - Histogram   = macd_line - signal_line
#   - State       = pos (1.0 إذا line > signal) · above_zero (1.0 إذا line > 0)
#   - الإسقاط     = حي لحظي (LIVE intrabar) شمعة-بشمعة بلا أي استشراف مستقبلي
#   - الفريمات    = 1s, 5s, 1m, 5m, 15m, 1h, 4h, 1D, 2D, 3D, 1W, 2W, 1M
#   - التجميع     = 2D من 1D و 2W من 1W و 1M شهري تقويمي UTC بتطابق تريدينق فيو
#   - الإحماء     = تحفظي (None حتى يكتمل slow + signal - 1 شمعة مغلقة)
# =============================================================================

from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

MACD_MATRIX_SPEC = "MACD-MATRIX-MTF1-tv-sma-live"

# القائمة الكاملة المعتمدة: 26 إعداداً عبر 13 فريماً (من 1s حتى 1M)
# نستخدم "1mo" في أسماء السلاسل لفريم الشهر (1M) منعاً لأي تصادم مع "1m" (دقيقة).
MACD_MATRIX_PRESETS: Tuple[Dict[str, Any], ...] = (
    # 1 Second (1s)
    {"id": "1s_6_13_4",   "timeframe": "1s",  "tf_key": "1s",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "1s_12_26_4",  "timeframe": "1s",  "tf_key": "1s",  "fast": 12, "slow": 26, "signal": 4},
    # 5 Seconds (5s)
    {"id": "5s_6_13_4",   "timeframe": "5s",  "tf_key": "5s",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "5s_12_26_4",  "timeframe": "5s",  "tf_key": "5s",  "fast": 12, "slow": 26, "signal": 4},
    # 1 Minute (1m)
    {"id": "1m_6_13_4",   "timeframe": "1m",  "tf_key": "1m",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "1m_12_26_4",  "timeframe": "1m",  "tf_key": "1m",  "fast": 12, "slow": 26, "signal": 4},
    # 5 Minutes (5m)
    {"id": "5m_6_13_4",   "timeframe": "5m",  "tf_key": "5m",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "5m_12_26_4",  "timeframe": "5m",  "tf_key": "5m",  "fast": 12, "slow": 26, "signal": 4},
    # 15 Minutes (15m)
    {"id": "15m_6_13_4",  "timeframe": "15m", "tf_key": "15m", "fast": 6,  "slow": 13, "signal": 4},
    {"id": "15m_12_26_4", "timeframe": "15m", "tf_key": "15m", "fast": 12, "slow": 26, "signal": 4},
    # 1 Hour (1h)
    {"id": "1h_6_13_4",   "timeframe": "1h",  "tf_key": "1h",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "1h_12_26_4",  "timeframe": "1h",  "tf_key": "1h",  "fast": 12, "slow": 26, "signal": 4},
    # 4 Hours (4h)
    {"id": "4h_6_13_4",   "timeframe": "4h",  "tf_key": "4h",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "4h_12_26_4",  "timeframe": "4h",  "tf_key": "4h",  "fast": 12, "slow": 26, "signal": 4},
    # 1 Day (1D)
    {"id": "1d_6_13_4",   "timeframe": "1D",  "tf_key": "1d",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "1d_12_26_4",  "timeframe": "1D",  "tf_key": "1d",  "fast": 12, "slow": 26, "signal": 4},
    # 2 Days (2D — مجمّع سببياً من 1D)
    {"id": "2d_6_13_4",   "timeframe": "2D",  "tf_key": "2d",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "2d_12_26_4",  "timeframe": "2D",  "tf_key": "2d",  "fast": 12, "slow": 26, "signal": 4},
    # 3 Days (3D)
    {"id": "3d_5_11_4",   "timeframe": "3D",  "tf_key": "3d",  "fast": 5,  "slow": 11, "signal": 4},
    {"id": "3d_6_13_4",   "timeframe": "3D",  "tf_key": "3d",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "3d_12_26_4",  "timeframe": "3D",  "tf_key": "3d",  "fast": 12, "slow": 26, "signal": 4},
    # 1 Week (1W)
    {"id": "1w_6_13_4",   "timeframe": "1W",  "tf_key": "1w",  "fast": 6,  "slow": 13, "signal": 4},
    {"id": "1w_12_26_4",  "timeframe": "1W",  "tf_key": "1w",  "fast": 12, "slow": 26, "signal": 4},
    {"id": "1w_18_39_4",  "timeframe": "1W",  "tf_key": "1w",  "fast": 18, "slow": 39, "signal": 4},
    # 2 Weeks (2W — مجمّع سببياً من 1W)
    {"id": "2w_12_26_2",  "timeframe": "2W",  "tf_key": "2w",  "fast": 12, "slow": 26, "signal": 2},
    # 1 Month (1M — شهري تقويمي UTC)
    {"id": "1mo_12_26_2", "timeframe": "1M",  "tf_key": "1mo", "fast": 12, "slow": 26, "signal": 2},
)

_FIXED_STEP_MS: Dict[str, int] = {
    "1s": 1_000,
    "5s": 5_000,
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
    "2d": 172_800_000,
    "3d": 259_200_000,
}

_APPROX_STEP_MS: Dict[str, int] = {
    **_FIXED_STEP_MS,
    "1w": 7 * 86_400_000,
    "2w": 14 * 86_400_000,
    "1mo": 28 * 86_400_000,
}

_DAY_MS = 86_400_000
_WEEK_MS = 7 * _DAY_MS
_MON_OFFSET_MS = 3 * _DAY_MS  # 1970-01-01 كان الخميس (+3 أيام لمحاذاة الإثنين 00:00 UTC)

# ✅ TV-JAN1-ANCHOR1: TradingView's exact multi-day (2D/3D) bucket rule — resets on Jan 1 00:00 UTC every year.
# Precomputed O(1) day-index LUT covering 2010..2045 (zero Python loops on 1M+ bars, exact leap-year handling).
_TV_LUT_START_YEAR = 2010
_TV_LUT_END_YEAR = 2046
_TV_LUT_BASE_DAY = int(datetime(_TV_LUT_START_YEAR, 1, 1, tzinfo=timezone.utc).timestamp() // 86400)
_TV_MULTIDAY_LUT: Dict[int, Tuple[List[int], List[int]]] = {}


def _get_tv_multiday_lut(days: int) -> Tuple[List[int], List[int]]:
    lut = _TV_MULTIDAY_LUT.get(days)
    if lut is not None:
        return lut
    starts_l: List[int] = []
    closes_l: List[int] = []
    for yr in range(_TV_LUT_START_YEAR, _TV_LUT_END_YEAR):
        jan1_s = int(datetime(yr, 1, 1, tzinfo=timezone.utc).timestamp())
        nxt_s = int(datetime(yr + 1, 1, 1, tzinfo=timezone.utc).timestamp())
        n_days = (nxt_s - jan1_s) // 86400
        jan1_ms = jan1_s * 1000
        nxt_ms = nxt_s * 1000
        for d0 in range(n_days):
            b_st = jan1_ms + ((d0 // days) * days) * _DAY_MS
            b_cl = min(b_st + days * _DAY_MS, nxt_ms)
            starts_l.append(b_st)
            closes_l.append(b_cl)
    lut = (starts_l, closes_l)
    _TV_MULTIDAY_LUT[days] = lut
    return lut


def tv_multiday_bucket_bounds_ms(t_ms: int, days: int) -> Tuple[int, int]:
    """Return TradingView Jan-1-anchored (bucket_start_ms, bucket_close_ms) for multi-day tf (2D/3D)."""
    days = max(1, int(days))
    if days == 1:
        st = (t_ms // _DAY_MS) * _DAY_MS
        return st, st + _DAY_MS
    starts_l, closes_l = _get_tv_multiday_lut(days)
    idx = (t_ms // _DAY_MS) - _TV_LUT_BASE_DAY
    if 0 <= idx < len(starts_l):
        return starts_l[idx], closes_l[idx]
    dt = datetime.fromtimestamp(t_ms / 1000.0, tz=timezone.utc)
    jan1 = datetime(dt.year, 1, 1, tzinfo=timezone.utc)
    nxt = datetime(dt.year + 1, 1, 1, tzinfo=timezone.utc)
    doy0 = (dt - jan1).days
    b_st = int(jan1.timestamp() * 1000) + ((doy0 // days) * days) * _DAY_MS
    b_cl = min(b_st + days * _DAY_MS, int(nxt.timestamp() * 1000))
    return b_st, b_cl


def tv_multiday_buckets_np(t_ms_arr: Any, days: int):
    """Vectorized O(N) TradingView Jan-1-anchored (starts_ms, closes_ms) numpy arrays."""
    import numpy as np
    arr = np.asarray(t_ms_arr, dtype=np.int64)
    days = max(1, int(days))
    if arr.size == 0:
        e = np.array([], dtype=np.int64)
        return e, e
    if days == 1:
        st = (arr // _DAY_MS) * _DAY_MS
        return st, st + _DAY_MS
    starts_l, closes_l = _get_tv_multiday_lut(days)
    st_lut = np.asarray(starts_l, dtype=np.int64)
    cl_lut = np.asarray(closes_l, dtype=np.int64)
    idx = (arr // _DAY_MS) - _TV_LUT_BASE_DAY
    if int(idx.min()) >= 0 and int(idx.max()) < st_lut.size:
        return st_lut[idx], cl_lut[idx]
    out_st = np.empty(arr.size, dtype=np.int64)
    out_cl = np.empty(arr.size, dtype=np.int64)
    for i in range(arr.size):
        out_st[i], out_cl[i] = tv_multiday_bucket_bounds_ms(int(arr[i]), days)
    return out_st, out_cl


def _norm_tf_key(raw: str) -> str:
    s = str(raw or "").strip()
    if s in ("1M", "1MO", "1mo", "1month", "month", "M", "MO"):
        return "1mo"
    low = s.lower()
    aliases = {
        "1sec": "1s", "5sec": "5s",
        "1": "1m", "1min": "1m", "5": "5m", "15": "15m",
        "60": "1h", "60m": "1h", "240": "4h", "240m": "4h",
        "d": "1d", "1day": "1d", "2day": "2d", "3day": "3d",
        "w": "1w", "1wk": "1w", "1week": "1w", "2wk": "2w", "2week": "2w",
    }
    return aliases.get(low, low)


def _to_ms(val: Any) -> int:
    if isinstance(val, (int, float)):
        v = int(val)
        return v * 1000 if 0 < v < 10_000_000_000 else v
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    if isinstance(val, str):
        s = val.strip()
        if s.isdigit():
            v = int(s)
            return v * 1000 if 0 < v < 10_000_000_000 else v
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)
        except Exception:
            return 0
    if hasattr(val, "timestamp"):
        return int(val.timestamp() * 1000)
    return 0


def _bucket_start_ms(t_ms: int, tf_key: str) -> int:
    step = _FIXED_STEP_MS.get(tf_key)
    if step is not None:
        return (t_ms // step) * step
    if tf_key == "1w":
        w_idx = (t_ms + _MON_OFFSET_MS) // _WEEK_MS
        return w_idx * _WEEK_MS - _MON_OFFSET_MS
    if tf_key == "2w":
        w_idx = (t_ms + _MON_OFFSET_MS) // _WEEK_MS
        return ((w_idx // 2) * 2) * _WEEK_MS - _MON_OFFSET_MS
    if tf_key == "1mo":
        dt = datetime.fromtimestamp(t_ms / 1000.0, tz=timezone.utc)
        return int(datetime(dt.year, dt.month, 1, tzinfo=timezone.utc).timestamp() * 1000)
    return t_ms


def _extract_tc(candles: Sequence[Any]) -> Tuple[List[int], List[float]]:
    ts: List[int] = []
    cs: List[float] = []
    for cd in candles or []:
        if isinstance(cd, dict):
            t_raw = cd.get("time")
            if t_raw is None:
                t_raw = cd.get("timestamp")
            if t_raw is None:
                t_raw = cd.get("open_time")
            c_raw = cd.get("close")
        else:
            t_raw = getattr(cd, "time", getattr(cd, "timestamp", getattr(cd, "open_time", 0)))
            c_raw = getattr(cd, "close", None)
        if c_raw is None:
            continue
        ts.append(_to_ms(t_raw))
        cs.append(float(c_raw))
    return ts, cs


def _detect_base_step_ms(ts: List[int]) -> int:
    if len(ts) < 2:
        return 60_000
    diffs = [ts[i] - ts[i - 1] for i in range(1, min(len(ts), 50)) if ts[i] > ts[i - 1]]
    if not diffs:
        return 60_000
    diffs.sort()
    return diffs[len(diffs) // 2]


def _aggregate_to_tf(ts: List[int], cs: List[float], tf_key: str) -> Tuple[List[int], List[float]]:
    """تجميع سببي (UTC) للشموع إلى الفريم المستهدف مع الاحتفاظ بإغلاق كل دلو."""
    if not ts:
        return [], []
    out_t: List[int] = []
    out_c: List[float] = []
    cur_bkt = _bucket_start_ms(ts[0], tf_key)
    cur_c = cs[0]
    for i in range(1, len(ts)):
        bkt = _bucket_start_ms(ts[i], tf_key)
        if bkt != cur_bkt:
            out_t.append(cur_bkt)
            out_c.append(cur_c)
            cur_bkt = bkt
        cur_c = cs[i]
    out_t.append(cur_bkt)
    out_c.append(cur_c)
    return out_t, out_c


def _merge_htf_with_base(
    ctx_ts: List[int],
    ctx_cs: List[float],
    base_ts: List[int],
    base_cs: List[float],
    tf_key: str,
) -> Tuple[List[int], List[float]]:
    """دمج سياق الإحماء الأعلى (إن وُجد) مع دلاء الشموع الأساسية بترتيب زمني نظيف."""
    b_t, b_c = _aggregate_to_tf(base_ts, base_cs, tf_key)
    if not ctx_ts:
        return b_t, b_c
    c_t, c_c = _aggregate_to_tf(ctx_ts, ctx_cs, tf_key)
    merged: Dict[int, float] = {}
    for t_v, c_v in zip(c_t, c_c):
        merged[t_v] = c_v
    for t_v, c_v in zip(b_t, b_c):
        merged[t_v] = c_v
    keys = sorted(merged.keys())
    return keys, [merged[k] for k in keys]


def _ema_tv_series(values: List[float], period: int) -> List[Optional[float]]:
    """EMA مطابق لـ TradingView ta.ema (بذرة SMA لأول period شمعة ثم alpha=2/(p+1))."""
    m = len(values)
    out: List[Optional[float]] = [None] * m
    if period < 1 or m < period:
        return out
    alpha = 2.0 / (period + 1.0)
    ema = sum(values[:period]) / float(period)
    out[period - 1] = ema
    for k in range(period, m):
        ema = alpha * values[k] + (1.0 - alpha) * ema
        out[k] = ema
    return out


def _compute_live_macd_for_preset(
    base_ts: List[int],
    base_cs: List[float],
    htf_ts: List[int],
    htf_cs: List[float],
    tf_key: str,
    fast: int,
    slow: int,
    signal: int,
    signal_ma_type: str = "sma",
) -> Dict[str, List[Optional[float]]]:
    """إسقاط MACD حي لحظي (O(N)) شمعة-بشمعة مع إحماء تحفظي (None قبل slow+signal-1)."""
    n = len(base_ts)
    m = len(htf_ts)
    line_out: List[Optional[float]] = [None] * n
    sig_out: List[Optional[float]] = [None] * n
    hist_out: List[Optional[float]] = [None] * n
    pos_out: List[Optional[float]] = [None] * n
    az_out: List[Optional[float]] = [None] * n

    if n == 0 or m < slow:
        return {
            "line": line_out, "signal": sig_out, "hist": hist_out,
            "pos": pos_out, "above_zero": az_out,
        }

    ef_closed = _ema_tv_series(htf_cs, fast)
    es_closed = _ema_tv_series(htf_cs, slow)
    macd_closed: List[Optional[float]] = [
        (ef_closed[k] - es_closed[k]) if (ef_closed[k] is not None and es_closed[k] is not None) else None
        for k in range(m)
    ]

    # في حال signal_ma_type == "ema": نحسب سلسلة EMA المغلقة لـ signal
    sig_ema_closed: Optional[List[Optional[float]]] = None
    alpha_sig = 2.0 / (signal + 1.0)
    if signal_ma_type == "ema":
        sig_ema_closed = [None] * m
        valid_start = slow - 1
        if m >= valid_start + signal:
            seed = sum(macd_closed[valid_start:valid_start + signal]) / float(signal)  # type: ignore[arg-type]
            sig_ema_closed[valid_start + signal - 1] = seed
            prev_s = seed
            for k in range(valid_start + signal, m):
                prev_s = alpha_sig * float(macd_closed[k]) + (1.0 - alpha_sig) * prev_s  # type: ignore[arg-type]
                sig_ema_closed[k] = prev_s

    alpha_f = 2.0 / (fast + 1.0)
    alpha_s = 2.0 / (slow + 1.0)
    need_prev_for_sma = max(0, signal - 1)

    for i in range(n):
        bkt = _bucket_start_ms(base_ts[i], tf_key)
        # آخر شمعة HTF مغلقة تماماً قبل بداية الدلو الجاري (htf_ts[pos] < bkt)
        pos = bisect_left(htf_ts, bkt) - 1
        if pos < slow - 1 or pos >= m:
            continue
        ef_p = ef_closed[pos]
        es_p = es_closed[pos]
        if ef_p is None or es_p is None:
            continue
        c_i = base_cs[i]
        ef_live = alpha_f * c_i + (1.0 - alpha_f) * ef_p
        es_live = alpha_s * c_i + (1.0 - alpha_s) * es_p
        m_live = ef_live - es_live

        if signal_ma_type == "ema" and sig_ema_closed is not None:
            sp = sig_ema_closed[pos]
            if sp is None:
                continue
            s_live = alpha_sig * m_live + (1.0 - alpha_sig) * sp
        else:
            if need_prev_for_sma == 0:
                s_live = m_live
            else:
                start_k = pos - need_prev_for_sma + 1
                if start_k < slow - 1:
                    continue
                acc = m_live
                ok = True
                for k in range(start_k, pos + 1):
                    mv = macd_closed[k]
                    if mv is None:
                        ok = False
                        break
                    acc += mv
                if not ok:
                    continue
                s_live = acc / float(signal)

        h_live = m_live - s_live
        line_out[i] = m_live
        sig_out[i] = s_live
        hist_out[i] = h_live
        pos_out[i] = 1.0 if m_live > s_live else 0.0
        az_out[i] = 1.0 if m_live > 0.0 else 0.0

    return {
        "line": line_out, "signal": sig_out, "hist": hist_out,
        "pos": pos_out, "above_zero": az_out,
    }


def _resolve_presets(
    presets: Optional[Sequence[Any]] = None,
    timeframes: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """حل قائمة الإعدادات المطلوبة (الافتراضي: كل الـ 26 إعداداً عبر الـ 13 فريماً)."""
    by_id = {p["id"]: dict(p) for p in MACD_MATRIX_PRESETS}
    if presets is not None:
        out: List[Dict[str, Any]] = []
        for item in presets:
            if isinstance(item, str):
                key = item.strip().lower()
                if key in by_id:
                    out.append(by_id[key])
            elif isinstance(item, dict):
                tf_raw = item.get("timeframe") or item.get("tf") or "1h"
                tf_key = _norm_tf_key(str(tf_raw))
                f = int(item.get("fast", 12))
                s = int(item.get("slow", 26))
                sig = int(item.get("signal", 4))
                pid = str(item.get("id") or f"{tf_key}_{f}_{s}_{sig}").lower()
                out.append({
                    "id": pid, "timeframe": str(tf_raw), "tf_key": tf_key,
                    "fast": f, "slow": s, "signal": sig,
                })
        return out
    if timeframes is not None:
        wanted_tfs = {_norm_tf_key(t) for t in timeframes if str(t).strip()}
        return [dict(p) for p in MACD_MATRIX_PRESETS if p["tf_key"] in wanted_tfs]
    return [dict(p) for p in MACD_MATRIX_PRESETS]


def macd_matrix_mtf(
    candles: Sequence[Any],
    *,
    presets: Optional[Sequence[Any]] = None,
    timeframes: Optional[Sequence[str]] = None,
    signal_ma_type: str = "sma",
    htf_contexts: Optional[Dict[str, Sequence[Any]]] = None,
) -> Dict[str, Any]:
    """حساب مصفوفة الماكدات متعددة الفريمات الحية (TradingView CM_Ult_MacD_MTF).

    Parameters:
      candles:        شموع الشارت الأساسية (1s أو 5s أو 1m أو أي فريم).
      presets:        قائمة اختيارية لمعرّفات الإعدادات (مثل ["4h_6_13_4", "3d_5_11_4"])
                      أو قواميس مخصّصة؛ None = كل الـ 26 إعداداً.
      timeframes:     فلتر اختياري حسب الفريم (مثل ["1h", "4h", "1D", "3D"]).
      signal_ma_type: "sma" (الافتراضي المطابق لتريدينق فيو) أو "ema".
      htf_contexts:   سياقات إحماء إضافية اختيارية {"1D": [...], "1W": [...], "1M": [...], "1s": [...]}.
    """
    base_ts, base_cs = _extract_tc(candles)
    n = len(base_ts)
    base_step = _detect_base_step_ms(base_ts)
    sig_ma = "ema" if str(signal_ma_type or "sma").strip().lower() == "ema" else "sma"

    # تطبيع مفاتيح سياقات الإحماء (مع السماح بتمرير 1D/1W ليبنى منها 2D/2W تلقائياً)
    norm_ctx: Dict[str, Tuple[List[int], List[float]]] = {}
    for k, v in (htf_contexts or {}).items():
        tk = _norm_tf_key(k)
        if v:
            norm_ctx[tk] = _extract_tc(v)

    active_presets = _resolve_presets(presets=presets, timeframes=timeframes)

    # تجميع cache لكل فريم مرة واحدة فقط مهما تعددت إعداداته
    tf_series_cache: Dict[str, Optional[Tuple[List[int], List[float]]]] = {}
    series: Dict[str, List[Optional[float]]] = {}
    meta_presets: List[Dict[str, Any]] = []

    for p in active_presets:
        pid = p["id"]
        tf_key = p["tf_key"]
        fast = int(p["fast"])
        slow = int(p["slow"])
        sig = int(p["signal"])

        if tf_key not in tf_series_cache:
            tf_approx = _APPROX_STEP_MS.get(tf_key, 60_000)
            ctx_pair = norm_ctx.get(tf_key)
            # ✅ BINANCE-EPOCH-MACD1 (قرار المالك 2026-12-27): ماكد 2D/3D يلتزم بمرساة بايننس Epoch
            # لضمان تطابق 100% مع المحرك الحي (live_registry + radar_supervisor) في 2024..2027+،
            # بينما مرساة TradingView Jan-1 (tv_multiday_buckets_np) مخصّصة لـ RSI 3D فقط!
            if ctx_pair is None and tf_key in ("2d", "3d") and "1d" in norm_ctx:
                ctx_pair = norm_ctx["1d"]
            elif ctx_pair is None and tf_key == "2w" and "1w" in norm_ctx:
                ctx_pair = norm_ctx["1w"]
            elif ctx_pair is None and tf_key == "5s" and "1s" in norm_ctx:
                ctx_pair = norm_ctx["1s"]

            if tf_approx < base_step and ctx_pair is None:
                # فريم أصغر من فريم الشموع (مثل 1s/5s فوق باك-تست 1m بدون سياق 1s) ⇒ None تحفظياً
                tf_series_cache[tf_key] = None
            else:
                c_ts, c_cs = ctx_pair if ctx_pair is not None else ([], [])
                tf_series_cache[tf_key] = _merge_htf_with_base(c_ts, c_cs, base_ts, base_cs, tf_key)

        htf_pair = tf_series_cache[tf_key]
        if htf_pair is None:
            empty = [None] * n
            res_p = {"line": empty, "signal": list(empty), "hist": list(empty),
                     "pos": list(empty), "above_zero": list(empty)}
            ready = False
            htf_bars = 0
        else:
            htf_ts, htf_cs = htf_pair
            res_p = _compute_live_macd_for_preset(
                base_ts, base_cs, htf_ts, htf_cs, tf_key,
                fast=fast, slow=slow, signal=sig, signal_ma_type=sig_ma,
            )
            htf_bars = len(htf_ts)
            ready = any(v is not None for v in res_p["line"])

        series[f"macd_{pid}_line"] = res_p["line"]
        series[f"macd_{pid}_signal"] = res_p["signal"]
        series[f"macd_{pid}_hist"] = res_p["hist"]
        series[f"macd_{pid}_pos"] = res_p["pos"]
        series[f"macd_{pid}_above_zero"] = res_p["above_zero"]
        meta_presets.append({
            "id": pid,
            "timeframe": p["timeframe"],
            "tf_key": tf_key,
            "fast": fast,
            "slow": slow,
            "signal": sig,
            "signal_ma_type": sig_ma,
            "htf_bars": htf_bars,
            "ready": ready,
        })

    return {
        "name": "MACD Multi-Timeframe Matrix (TradingView Live SMA)",
        "spec": MACD_MATRIX_SPEC,
        "params": {
            "signal_ma_type": sig_ma,
            "presets_count": len(meta_presets),
            "base_step_ms": base_step,
        },
        "presets": meta_presets,
        "series": series,
    }


__all__ = [
    "MACD_MATRIX_SPEC",
    "MACD_MATRIX_PRESETS",
    "macd_matrix_mtf",
]
