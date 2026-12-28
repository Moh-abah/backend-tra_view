# app/services/indicators/omega4_guards.py
"""✅ TITAN-OMEGA_4 — الوحدة المشتركة الوحيدة للحماية الزمنية والسيولة والتباطؤ والتبريد (Backtest + Live Parity 100%).

تُطبّق بحذافيرها نتائج الإثبات التتابعي الحقيقي على 65 عملة × 403.60 يوماً (BacktestEngine · مركز واحد 1.0×):
  +2,027.82% صافي (+807.97% فوق TITAN-6M-5/6) · PF 2.382 · 86/86 صاروخ R15 · 58/58 صاروخ R20 · 54/65 عملة رابحة.

الطبقات السببية المشتركة (صفر استشراف — Zero Lookahead):
  1. A1_R2         : ppdd_has_lvl AND age_ppdd > 5760m (96h) AND RSI(14) 4h مغلق > 70.0
  2. A1_R3         : age_r4h50_h <= 8h AND post_ppdd_dd_pk < -6.0%
  3. H_A3_1D12_RSI : ppdd_has_lvl AND age_1d12_pos > 10800m (180h) AND post_ppdd_rsi1h_chg < +5.0
                     + قفل تباطؤ BAR_B (يفك عند >= +8.0 أو إغلاق PPDD أو 48 ساعة)
  4. H_VOL_R3D55   : b1_vr (حجم 24س ÷ وسيط 30ي) < 1.05 AND RSI(14) 3d مغلق > 55.0
                     + قفل تباطؤ BAR_B (يفك عند b1_vr >= 1.30 أو RSI 3d <= 55.0 أو 6 ساعات)
  5. A5_VOL_SLOPE  : b1_vr < 1.05 AND p25_slope_pct_h < -1.5%/h
  6. BTC_BLEED_V2  : (btc_ret_4h < -0.60% OR btc_ret_12h < -1.20%) من BTCUSDT 15m المغلقة
                     مع إعفاء الصواريخ القيادية EX4: (RVOL 1h >= 1.50x AND RSI 4h <= 70.0 AND RSI 3d <= 55.0)
  7. SIG_CD 12h    : قفل تهدئة ثابت 12 ساعة (FIXED لا يتجدد) يُسلّح حصراً عند اكتمال TITAN-6M والعملة FLAT
                     ورفضها بأحد البنود الخام الأربعة {A1_R3, A3_1D12_RSI, VOL_R3D55, VOL_SLOPE}
                     (BTC=0h · A1_R2=0h · BAR_EXTRA=0h).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

_EPS = 1e-12
_TF_1M_MS = 60_000
_TF_15M_MS = 900_000
_TF_1H_MS = 3_600_000
_TF_4H_MS = 14_400_000
_TF_1D_MS = 86_400_000
_TF_3D_MS = 3 * 86_400_000


# ===========================================================================
# 1) النواة الرياضية السببية المشتركة (Backtest + Live Bit-Exact)
# ===========================================================================
def rsi_wilder_with_state(close: np.ndarray, period: int = 14) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Wilder RSI(14) مع حالتَي avg_gain/avg_loss للحساب الحي اللحظي بلا أي استشراف."""
    n = len(close)
    out = np.full(n, np.nan, dtype=np.float64)
    ag = np.full(n, np.nan, dtype=np.float64)
    al = np.full(n, np.nan, dtype=np.float64)
    if n <= period:
        return out, ag, al
    diff = np.diff(close)
    g = np.where(diff > 0.0, diff, 0.0)
    l = np.where(diff < 0.0, -diff, 0.0)
    avg_g = float(np.mean(g[:period]))
    avg_l = float(np.mean(l[:period]))
    ag[period] = avg_g
    al[period] = avg_l
    out[period] = 100.0 if avg_l <= 1e-15 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    inv_p = 1.0 / period
    pm1 = period - 1.0
    for i in range(period + 1, n):
        avg_g = (avg_g * pm1 + g[i - 1]) * inv_p
        avg_l = (avg_l * pm1 + l[i - 1]) * inv_p
        ag[i] = avg_g
        al[i] = avg_l
        out[i] = 100.0 if avg_l <= 1e-15 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out, ag, al


def consec_age_arr(cond: np.ndarray) -> np.ndarray:
    """عدد الشموع المتتالية منذ أول True (0 عند أول شمعة True، و -1 عند False)."""
    n = len(cond)
    out = np.full(n, -1, dtype=np.int32)
    run = -1
    for i in range(n):
        if cond[i]:
            run += 1
            out[i] = run
        else:
            run = -1
    return out


def hyst_latch_causal(trig: np.ndarray, reset_cond: np.ndarray, max_bars: int) -> np.ndarray:
    """قفل تباطؤ سببي O(N) بدون حالة خارجية: يبقى True حتى تحقق reset_cond أو تجاوز max_bars."""
    trig_b = np.asarray(trig, dtype=bool)
    rst_b = np.asarray(reset_cond, dtype=bool)
    n = len(trig_b)
    if n == 0:
        return trig_b
    idx = np.arange(n, dtype=np.int32)
    last_trig = np.where(trig_b, idx, -1)
    np.maximum.accumulate(last_trig, out=last_trig)
    last_rst = np.where(rst_b & (~trig_b), idx, -1)
    np.maximum.accumulate(last_rst, out=last_rst)
    return trig_b | ((last_trig >= 0) & (last_rst < last_trig) & ((idx - last_trig) <= int(max_bars)))


def _rolling_sum_1d(arr: np.ndarray, win: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win or win <= 0:
        return out
    safe = np.where(np.isfinite(arr), arr, 0.0)
    cs = np.concatenate([[0.0], np.cumsum(safe)])
    out[win - 1 :] = cs[win:] - cs[:-win]
    return out


def _rolling_median_1d(arr: np.ndarray, win: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < win or win <= 0:
        return out
    for i in range(win - 1, n):
        seg = arr[i - win + 1 : i + 1]
        fin = seg[np.isfinite(seg)]
        if len(fin) == win:
            out[i] = float(np.median(fin))
    return out


def _macd_pos_series(closes: np.ndarray, fast: int = 12, slow: int = 26, sig: int = 4) -> np.ndarray:
    """إيجابية هستوقرام الماكد (SMA signal — مطابق 100% لـ live_registry و macd_matrix_mtf)."""
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < slow + sig - 1:
        return out
    af = 2.0 / (fast + 1.0)
    as_ = 2.0 / (slow + 1.0)
    ef = np.empty(n, dtype=np.float64)
    es = np.empty(n, dtype=np.float64)
    ef[0] = closes[0]
    es[0] = closes[0]
    for i in range(1, n):
        ef[i] = af * closes[i] + (1.0 - af) * ef[i - 1]
        es[i] = as_ * closes[i] + (1.0 - as_) * es[i - 1]
    line = ef - es
    cs = np.concatenate([[0.0], np.cumsum(line)])
    for i in range(sig - 1, n):
        s_val = (cs[i + 1] - cs[i + 1 - sig]) / sig
        out[i] = 1.0 if (line[i] - s_val) > 0.0 else 0.0
    return out


def _candle_open_ms(bar: Dict[str, Any]) -> int:
    raw = bar.get("open_time", bar.get("time", bar.get("timestamp", 0)))
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        v = int(raw)
        return v * 1000 if 0 < v < 10_000_000_000 else v
    try:
        return int(raw.timestamp() * 1000)
    except Exception:
        return 0


def _candle_qv(bar: Dict[str, Any]) -> float:
    qv = bar.get("quote_volume")
    if qv is not None:
        try:
            f = float(qv)
            if f > 0.0:
                return f
        except (TypeError, ValueError):
            pass
    return float(bar.get("close") or 0.0) * float(bar.get("volume") or 0.0)


def wilder_adx_atr_rvol_1h_closed(
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    period: int = 14,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """✅ RM1-OMEGA: حساب float64 سببي حرفي لـ Wilder ADX(14) و ATR%(14) (مقسوماً على إغلاق الساعة المغلقة) و RVOL(20)."""
    h = np.asarray(h, dtype=np.float64)
    l = np.asarray(l, dtype=np.float64)
    c = np.asarray(c, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    n = len(c)
    adx = np.full(n, np.nan, dtype=np.float64)
    atr_pct = np.full(n, np.nan, dtype=np.float64)
    rvol = np.full(n, np.nan, dtype=np.float64)
    if n <= period + 1:
        return adx, atr_pct, rvol

    tr = np.zeros(n, dtype=np.float64)
    pdm = np.zeros(n, dtype=np.float64)
    mdm = np.zeros(n, dtype=np.float64)
    for k in range(1, n):
        tr[k] = max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1]))
        up = h[k] - h[k - 1]
        dn = l[k - 1] - l[k]
        pdm[k] = up if (up > dn and up > 0.0) else 0.0
        mdm[k] = dn if (dn > up and dn > 0.0) else 0.0

    atr_v = float(np.mean(tr[1 : period + 1]))
    if c[period] > _EPS:
        atr_pct[period] = (atr_v / c[period]) * 100.0
    for k in range(period + 1, n):
        atr_v = (atr_v * (period - 1) + tr[k]) / period
        if c[k] > _EPS:
            atr_pct[k] = (atr_v / c[k]) * 100.0

    tr_w = float(np.sum(tr[1 : period + 1]))
    p_w = float(np.sum(pdm[1 : period + 1]))
    m_w = float(np.sum(mdm[1 : period + 1]))
    dx = np.full(n, np.nan, dtype=np.float64)
    if tr_w > _EPS:
        pdi = 100.0 * p_w / tr_w
        mdi = 100.0 * m_w / tr_w
        dx[period] = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > _EPS else 0.0
    for k in range(period + 1, n):
        tr_w = tr_w - (tr_w / period) + tr[k]
        p_w = p_w - (p_w / period) + pdm[k]
        m_w = m_w - (m_w / period) + mdm[k]
        if tr_w > _EPS:
            pdi = 100.0 * p_w / tr_w
            mdi = 100.0 * m_w / tr_w
            dx[k] = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > _EPS else 0.0
        else:
            dx[k] = 0.0

    if n >= 2 * period:
        adx_v = float(np.nanmean(dx[period : 2 * period]))
        adx[2 * period - 1] = adx_v
        for k in range(2 * period, n):
            if np.isfinite(dx[k]):
                adx_v = (adx_v * (period - 1) + dx[k]) / period
                adx[k] = adx_v

    if n >= 21:
        cs = np.concatenate([[0.0], np.cumsum(v)])
        for k in range(20, n):
            m20 = (cs[k] - cs[k - 20]) / 20.0
            if m20 > _EPS:
                rvol[k] = v[k] / m20

    return adx, atr_pct, rvol


# ===========================================================================
# 2) محرك الباك-تست المتجهي الكامل (Bit-Exact مع إثبات الـ 65 عملة!)
# ===========================================================================
def build_backtest_omega4_bundle(
    *,
    ts_ms: np.ndarray,
    h_arr: np.ndarray,
    c_arr: np.ndarray,
    v_arr: np.ndarray,
    htf_3d_rows: Optional[List[Dict[str, Any]]],
    btc_open_ms: Optional[np.ndarray],
    btc_c: Optional[np.ndarray],
    ppdd_on: np.ndarray,
    ppdd_lvl: np.ndarray,
    p25_upper: np.ndarray,
    pos_1d12: np.ndarray,
    a1_r2_enabled: bool = True,
    a1_r3_enabled: bool = True,
    h_a3_rsi_enabled: bool = True,
    h_vol_r3d55_enabled: bool = True,
    vol_slope_enabled: bool = True,
    btc_bleed_v2_enabled: bool = True,
    ex4_exempt_enabled: bool = True,
    bar_b_hysteresis_enabled: bool = True,
    l_arr: Optional[np.ndarray] = None,
    htf_1h_rows: Optional[List[Dict[str, Any]]] = None,
    rm1_a1_enabled: bool = False,
    rm1_a1_adx_max: float = 34.0,
    rm1_a1_ru6h_min: float = 12.0,
    rm1_s2_enabled: bool = False,
    rm1_s2_rvol_max: float = 1.30,
    rm1_s2_atr1h_min: float = 2.80,
) -> Dict[str, Any]:
    """يحسب أقنعة وبيانات التشخيص السببية الكاملة لـ TITAN-OMEGA_4 على كل شمعة دقيقة k."""
    ts_ms = np.asarray(ts_ms, dtype=np.int64)
    h_arr = np.asarray(h_arr, dtype=np.float64)
    c_arr = np.asarray(c_arr, dtype=np.float64)
    v_arr = np.asarray(v_arr, dtype=np.float64)
    ppdd_on = np.asarray(ppdd_on, dtype=bool)
    ppdd_lvl = np.asarray(ppdd_lvl, dtype=np.float64)
    p25_upper = np.asarray(p25_upper, dtype=np.float64)
    pos_1d12 = np.asarray(pos_1d12, dtype=np.float64)

    n = len(ts_ms)
    if n == 0:
        z = np.zeros(0, dtype=bool)
        return {
            "bar_blocked": z,
            "raw_nonbtc_cd": z,
            "reason_code": [],
            "b1_vr": np.zeros(0, dtype=np.float64),
            "age_ppdd_h": np.zeros(0, dtype=np.float64),
            "btc_ret_4h": np.zeros(0, dtype=np.float64),
            "btc_ret_12h": np.zeros(0, dtype=np.float64),
            "ex4_exempt": z,
        }

    close_ts_ms = ts_ms + _TF_1M_MS

    # --- 1) شموع الساعة المغلقة (b1_vr + RSI 1h الحي + RVOL 1h) ---
    b1h = (ts_ms // _TF_1H_MS) * _TF_1H_MS
    ch1 = np.empty(n, dtype=bool); ch1[0] = True; ch1[1:] = b1h[1:] != b1h[:-1]
    st1 = np.flatnonzero(ch1)
    en1 = np.empty_like(st1); en1[:-1] = st1[1:] - 1; en1[-1] = n - 1
    h1_close_ms = b1h[st1] + _TF_1H_MS
    h1_c = c_arr[en1]
    h1_v = np.add.reduceat(v_arr, st1)
    h1_qv = np.add.reduceat(v_arr * c_arr, st1)
    n1 = len(h1_c)

    h1_qv24 = _rolling_sum_1d(h1_qv, 24)
    b1d = (ts_ms // _TF_1D_MS) * _TF_1D_MS
    chd = np.empty(n, dtype=bool); chd[0] = True; chd[1:] = b1d[1:] != b1d[:-1]
    std = np.flatnonzero(chd)
    d1_close_ms = b1d[std] + _TF_1D_MS
    d1_qv = np.add.reduceat(v_arr * c_arr, std)
    d1_med30 = _rolling_median_1d(d1_qv, 30)
    p1d_for_1h = np.searchsorted(d1_close_ms, h1_close_ms, side="right") - 1
    med30_1h = np.full(n1, np.nan, dtype=np.float64)
    okd = p1d_for_1h >= 0
    med30_1h[okd] = d1_med30[p1d_for_1h[okd]]
    with np.errstate(divide="ignore", invalid="ignore"):
        b1_vr_1h = np.where(np.isfinite(med30_1h) & (med30_1h > _EPS), h1_qv24 / med30_1h, np.nan)

    rvol_1h_bar = np.full(n1, np.nan, dtype=np.float64)
    if n1 > 20:
        cs = np.concatenate([[0.0], np.cumsum(h1_v)])
        pm = (cs[20:n1] - cs[0 : n1 - 20]) / 20.0
        okv = pm > _EPS
        rv = np.full(n1 - 20, np.nan, dtype=np.float64)
        rv[okv] = h1_v[20:n1][okv] / pm[okv]
        rvol_1h_bar[20:n1] = rv

    r1h, ag1h, al1h = rsi_wilder_with_state(h1_c, 14)
    p1h = np.searchsorted(h1_close_ms, close_ts_ms, side="right") - 1
    valid_1h = p1h >= 14
    p1h_s = np.clip(p1h, 0, n1 - 1)
    is_exact_1h = valid_1h & (close_ts_ms == h1_close_ms[p1h_s])
    diff_lv = c_arr - h1_c[p1h_s]
    ag_lv = (ag1h[p1h_s] * 13.0 + np.where(diff_lv > 0.0, diff_lv, 0.0)) / 14.0
    al_lv = (al1h[p1h_s] * 13.0 + np.where(diff_lv < 0.0, -diff_lv, 0.0)) / 14.0
    with np.errstate(divide="ignore", invalid="ignore"):
        rsi_form = np.where(al_lv <= 1e-15, 100.0, 100.0 - 100.0 / (1.0 + ag_lv / al_lv))
    rsi_live_1h = np.where(valid_1h, np.where(is_exact_1h, r1h[p1h_s], rsi_form), np.nan)
    b1_vr_1m = np.where(p1h >= 0, b1_vr_1h[p1h_s], np.nan)
    rvol_1h_1m = np.where(p1h >= 0, rvol_1h_bar[p1h_s], np.nan)

    # --- 2) شموع 4h المغلقة (RSI 4h + age_r4h50_h) ---
    b4h = (ts_ms // _TF_4H_MS) * _TF_4H_MS
    ch4 = np.empty(n, dtype=bool); ch4[0] = True; ch4[1:] = b4h[1:] != b4h[:-1]
    st4 = np.flatnonzero(ch4)
    en4 = np.empty_like(st4); en4[:-1] = st4[1:] - 1; en4[-1] = n - 1
    h4_close_ms = b4h[st4] + _TF_4H_MS
    h4_c = c_arr[en4]
    r4h_arr, _, _ = rsi_wilder_with_state(h4_c, 14)
    r4h_gt50 = np.isfinite(r4h_arr) & (r4h_arr > 50.0)
    age_r4h50_bars = consec_age_arr(r4h_gt50)
    age_r4h50_4h_h = np.where(age_r4h50_bars >= 0, age_r4h50_bars * 4, -1)
    p4h = np.searchsorted(h4_close_ms, close_ts_ms, side="right") - 1
    p4h_s = np.clip(p4h, 0, len(h4_c) - 1)
    r4h_1m = np.where(p4h >= 0, r4h_arr[p4h_s], np.nan)
    age_r4h50_1m = np.where(p4h >= 0, age_r4h50_4h_h[p4h_s], -1)

    # --- 3) شموع 3d المغلقة (RSI 3d) ---
    r3d_1m = np.full(n, -1.0, dtype=np.float64)
    rows_3d = htf_3d_rows or []
    if len(rows_3d) > 16:
        r3d_open = np.array([_candle_open_ms(r) for r in rows_3d], dtype=np.int64)
        r3d_close_ms = r3d_open + _TF_3D_MS
        r3d_c = np.array([float(r.get("close") or 0.0) for r in rows_3d], dtype=np.float64)
        r3d_vals, _, _ = rsi_wilder_with_state(r3d_c, 14)
        p3d = np.searchsorted(r3d_close_ms, close_ts_ms, side="right") - 1
        ok3 = p3d >= 0
        p3d_s = np.clip(p3d, 0, len(r3d_vals) - 1)
        v3 = r3d_vals[p3d_s]
        r3d_1m = np.where(ok3 & np.isfinite(v3), v3, -1.0)

    # --- 4) عوائد BTCUSDT 15m المغلقة (4h و 12h) ---
    btc_ret_4h = np.zeros(n, dtype=np.float64)
    btc_ret_12h = np.zeros(n, dtype=np.float64)
    if btc_open_ms is not None and btc_c is not None and len(btc_c) > 50:
        btc_open_ms = np.asarray(btc_open_ms, dtype=np.int64)
        btc_c = np.asarray(btc_c, dtype=np.float64)
        btc_close_ms = btc_open_ms + _TF_15M_MS
        pb = np.searchsorted(btc_close_ms, close_ts_ms, side="right") - 1
        pb_s = np.clip(pb, 0, len(btc_c) - 1)
        pb_4 = np.clip(pb - 16, 0, len(btc_c) - 1)
        pb_12 = np.clip(pb - 48, 0, len(btc_c) - 1)
        btc_ret_4h = np.where(pb >= 16, (btc_c[pb_s] - btc_c[pb_4]) / np.maximum(btc_c[pb_4], _EPS) * 100.0, 0.0)
        btc_ret_12h = np.where(pb >= 48, (btc_c[pb_s] - btc_c[pb_12]) / np.maximum(btc_c[pb_12], _EPS) * 100.0, 0.0)

    # --- 5) انحدار ترند p25 وعمر إيجابية 1d (12/26/4) ---
    p25_slope = np.zeros(n, dtype=np.float64)
    if n > 60:
        u_now = p25_upper[60:]
        u_prv = p25_upper[:-60]
        ok_s = np.isfinite(u_now) & np.isfinite(u_prv) & (u_prv > _EPS)
        p25_slope[60:] = np.where(ok_s, (u_now - u_prv) / np.where(ok_s, u_prv, 1.0) * 100.0, 0.0)
    b_1d12_pos = (~np.isfinite(pos_1d12)) | (pos_1d12 > 0.5)
    age_1d12_pos = consec_age_arr(b_1d12_pos)

    # --- 6) عمر PPDD والتراجع عن قمته وتغيّر RSI 1h بعد الكسر ---
    ppdd_has_lvl = np.isfinite(ppdd_lvl) & (ppdd_lvl > _EPS)
    age_ppdd = consec_age_arr(ppdd_on)
    post_ppdd_dd_pk = np.zeros(n, dtype=np.float64)
    post_ppdd_rsi1h_chg = np.zeros(n, dtype=np.float64)
    cur_pk = 0.0
    rsi_at_brk = np.nan
    for i in range(n):
        if ppdd_on[i] and ppdd_has_lvl[i]:
            if age_ppdd[i] == 0 or (i > 0 and not ppdd_has_lvl[i - 1]):
                cur_pk = h_arr[i]
                rsi_at_brk = rsi_live_1h[i]
            elif h_arr[i] > cur_pk:
                cur_pk = h_arr[i]
            if cur_pk > _EPS:
                post_ppdd_dd_pk[i] = (c_arr[i] - cur_pk) / cur_pk * 100.0
            if np.isfinite(rsi_live_1h[i]) and np.isfinite(rsi_at_brk):
                post_ppdd_rsi1h_chg[i] = rsi_live_1h[i] - rsi_at_brk
        else:
            cur_pk = 0.0
            rsi_at_brk = np.nan

    # --- 7) البنود الستة + قفل التباطؤ BAR_B + إعفاء EX4 ---
    b1_ok = np.isfinite(b1_vr_1m)
    c_a1_r2 = (ppdd_has_lvl & (age_ppdd > 5760) & np.isfinite(r4h_1m) & (r4h_1m > 70.0)) if a1_r2_enabled else np.zeros(n, dtype=bool)
    c_a1_r3 = ((age_r4h50_1m <= 8) & (post_ppdd_dd_pk < -6.0)) if a1_r3_enabled else np.zeros(n, dtype=bool)
    c_a3_raw = (ppdd_has_lvl & (age_1d12_pos > 10800) & (post_ppdd_rsi1h_chg < 5.0)) if h_a3_rsi_enabled else np.zeros(n, dtype=bool)
    c_vol_raw = (b1_ok & (b1_vr_1m < 1.05) & (r3d_1m > 55.0)) if h_vol_r3d55_enabled else np.zeros(n, dtype=bool)
    c_vol_slope = (b1_ok & (b1_vr_1m < 1.05) & (p25_slope < -1.5)) if vol_slope_enabled else np.zeros(n, dtype=bool)

    c_btc_v1 = ((btc_ret_4h < -0.60) | (btc_ret_12h < -1.20)) if btc_bleed_v2_enabled else np.zeros(n, dtype=bool)
    ex4_exempt = (
        np.isfinite(rvol_1h_1m) & (rvol_1h_1m >= 1.50)
        & np.isfinite(r4h_1m) & (r4h_1m <= 70.0)
        & (r3d_1m <= 55.0)
    ) if ex4_exempt_enabled else np.zeros(n, dtype=bool)
    c_btc_v2 = c_btc_v1 & (~ex4_exempt)

    if bar_b_hysteresis_enabled:
        h_a3 = hyst_latch_causal(
            c_a3_raw,
            (post_ppdd_rsi1h_chg >= 8.0) | (~ppdd_on) | (~ppdd_has_lvl),
            max_bars=48 * 60,
        ) if h_a3_rsi_enabled else np.zeros(n, dtype=bool)
        h_vol = hyst_latch_causal(
            c_vol_raw,
            (b1_ok & (b1_vr_1m >= 1.30)) | (r3d_1m <= 55.0),
            max_bars=6 * 60,
        ) if h_vol_r3d55_enabled else np.zeros(n, dtype=bool)
    else:
        h_a3 = c_a3_raw
        h_vol = c_vol_raw

    # --- 7ب) درعا RM1-OMEGA الإضافيان (A1: ADX 1h مغلق + ru6h مع SIG_CD · S2: RVOL 1h + ATR% 1h بلا CD) ---
    c_rm1_a1 = np.zeros(n, dtype=bool)
    c_rm1_s2 = np.zeros(n, dtype=bool)
    if rm1_a1_enabled or rm1_s2_enabled:
        if htf_1h_rows and len(htf_1h_rows) >= 20:
            _h1_open = np.array([_candle_open_ms(b) for b in htf_1h_rows], dtype=np.int64)
            _h1_cm = _h1_open + _TF_1H_MS
            _h1_hi = np.array([float(b.get("high") or 0.0) for b in htf_1h_rows], dtype=np.float64)
            _h1_lo = np.array([float(b.get("low") or 0.0) for b in htf_1h_rows], dtype=np.float64)
            _h1_cl = np.array([float(b.get("close") or 0.0) for b in htf_1h_rows], dtype=np.float64)
            _h1_vl = np.array([float(b.get("volume") or 0.0) for b in htf_1h_rows], dtype=np.float64)
        else:
            _l_use = np.asarray(l_arr, dtype=np.float64) if l_arr is not None else c_arr
            _h1_cm = h1_close_ms
            _h1_hi = np.maximum.reduceat(h_arr, st1)
            _h1_lo = np.minimum.reduceat(_l_use, st1)
            _h1_cl = h1_c
            _h1_vl = h1_v
        _adx1, _atr1, _rvol1 = wilder_adx_atr_rvol_1h_closed(_h1_hi, _h1_lo, _h1_cl, _h1_vl, period=14)
        _j1 = np.searchsorted(_h1_cm, close_ts_ms, side="right") - 1
        _ok1 = _j1 >= 0
        _j1s = np.clip(_j1, 0, max(0, len(_adx1) - 1))
        _adx_1m = np.where(_ok1, _adx1[_j1s], np.nan)
        _atr_1m = np.where(_ok1, _atr1[_j1s], np.nan)
        _rvol_1m = np.where(_ok1, _rvol1[_j1s], np.nan)
        if rm1_a1_enabled:
            import pandas as _pd
            _l_1m = np.asarray(l_arr, dtype=np.float64) if l_arr is not None else c_arr
            _min_l6 = _pd.Series(_l_1m).rolling(360, min_periods=1).min().to_numpy(dtype=np.float64)
            _ru6h = np.where(_min_l6 > _EPS, (c_arr / np.maximum(_min_l6, _EPS) - 1.0) * 100.0, 0.0)
            c_rm1_a1 = np.isfinite(_adx_1m) & (_adx_1m < float(rm1_a1_adx_max)) & (_ru6h > float(rm1_a1_ru6h_min))
        if rm1_s2_enabled:
            c_rm1_s2 = np.isfinite(_rvol_1m) & np.isfinite(_atr_1m) & (_rvol_1m < float(rm1_s2_rvol_max)) & (_atr_1m > float(rm1_s2_atr1h_min))

    bar_blocked = c_a1_r2 | c_a1_r3 | h_a3 | h_vol | c_vol_slope | c_btc_v2 | c_rm1_a1 | c_rm1_s2
    # ✅ OMEGA_5A_M104 + RM1-OMEGA: ربط تبريد SIG_CD 12س بـ H_A3 و RM1_A1 (مع إبقاء RM1_S2 بـ 0h CD بلا تبريد!)
    raw_nonbtc_cd = c_a1_r3 | h_a3 | c_vol_raw | c_vol_slope | c_rm1_a1

    # وسم السبب الأساسي على كل شمعة للتشخيص والتصدير
    reason_code: List[Optional[str]] = [None] * n
    for i in np.flatnonzero(bar_blocked):
        if c_rm1_a1[i]:
            reason_code[i] = "RM1_A1_ADX_RU6H"
        elif c_a1_r3[i]:
            reason_code[i] = "A1_R3"
        elif c_a3_raw[i]:
            reason_code[i] = "A3_1D12_RSI"
        elif h_a3[i]:
            reason_code[i] = "H_A3_RSI_BAR_B"
        elif c_vol_raw[i]:
            reason_code[i] = "VOL_R3D55"
        elif h_vol[i]:
            reason_code[i] = "H_VOL_BAR_B"
        elif c_vol_slope[i]:
            reason_code[i] = "A5_VOL_SLOPE"
        elif c_rm1_s2[i]:
            reason_code[i] = "RM1_S2_VOL_ATR"
        elif c_a1_r2[i]:
            reason_code[i] = "A1_R2"
        elif c_btc_v2[i]:
            reason_code[i] = "BTC_BLEED_V2"

    return {
        "bar_blocked": bar_blocked,
        "raw_nonbtc_cd": raw_nonbtc_cd,
        "reason_code": reason_code,
        "b1_vr": b1_vr_1m,
        "age_ppdd_h": np.where(age_ppdd >= 0, age_ppdd / 60.0, 0.0),
        "btc_ret_4h": btc_ret_4h,
        "btc_ret_12h": btc_ret_12h,
        "ex4_exempt": ex4_exempt,
    }


# ===========================================================================
# 3) محرك التقييم الحيّ التزايدي + حفظ حالة الأقفال عبر إعادة التشغيل (<75 KB)
# ===========================================================================
_STATE_LOCK = threading.Lock()
_LIVE_STATE: Dict[str, Dict[str, Any]] = {}
_STATE_LOADED = False
_STATE_FILE_PATH = os.environ.get(
    "OMEGA4_STATE_FILE",
    os.path.join(os.getcwd(), "data", "omega4_live_state.json"),
)
_LAST_FLUSH_MONO = 0.0
_LAST_DISK_MTIME = 0.0


def _ensure_state_loaded() -> None:
    global _STATE_LOADED, _LAST_DISK_MTIME
    if _STATE_LOADED:
        return
    with _STATE_LOCK:
        if _STATE_LOADED:
            return
        try:
            if os.path.exists(_STATE_FILE_PATH):
                _LAST_DISK_MTIME = os.path.getmtime(_STATE_FILE_PATH)
                with open(_STATE_FILE_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    _LIVE_STATE.update(raw)
        except Exception:
            logger.debug("omega4_live_state load skipped", exc_info=True)
        _STATE_LOADED = True


def _refresh_state_from_disk_locked() -> None:
    """مزامنة الحالة عبر عمال Uvicorn المتعددين: يقرأ ملف القرص إن كان أحدث من نسخة هذا العامل."""
    global _LAST_DISK_MTIME
    try:
        if not os.path.exists(_STATE_FILE_PATH):
            return
        mt = os.path.getmtime(_STATE_FILE_PATH)
        if mt <= _LAST_DISK_MTIME and _LIVE_STATE:
            return
        with open(_STATE_FILE_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for sym_k, rec in raw.items():
                if not isinstance(rec, dict):
                    continue
                cur = _LIVE_STATE.get(sym_k)
                if not isinstance(cur, dict) or int(rec.get("last_eval_ms") or 0) >= int(cur.get("last_eval_ms") or 0):
                    _LIVE_STATE[sym_k] = rec
        _LAST_DISK_MTIME = mt
    except Exception:
        logger.debug("omega4_live_state disk refresh skipped", exc_info=True)


def _persist_state_locked(force: bool = False) -> None:
    global _LAST_FLUSH_MONO, _LAST_DISK_MTIME
    now_m = time.monotonic()
    if (not force) and _LAST_FLUSH_MONO > 0.0 and (now_m - _LAST_FLUSH_MONO) < 5.0:
        return
    try:
        os.makedirs(os.path.dirname(_STATE_FILE_PATH), exist_ok=True)
        tmp = f"{_STATE_FILE_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_LIVE_STATE, f, ensure_ascii=False)
        os.replace(tmp, _STATE_FILE_PATH)
        _LAST_FLUSH_MONO = now_m
        _LAST_DISK_MTIME = os.path.getmtime(_STATE_FILE_PATH)
    except Exception:
        logger.debug("omega4_live_state persist skipped", exc_info=True)


def exact_ppdd_4h_live(
    *,
    c1h: Optional[List[Dict[str, Any]]],
    c4h: List[Dict[str, Any]],
    c1m: Optional[List[Dict[str, Any]]] = None,
    live_close: Optional[float] = None,
    break_bars: int = 2,
) -> Dict[str, Any]:
    """✅ FIX #1 — بوابة PPDD OB 4h الحية المطابقة 100% للباك-تست عبر ppdd_ob_gate() التزايدية!

    تستبدل التقريب القديم (نسبة خطأ 27.7%) بالتشغيل الدقيق لـ ppdd_ob_gate على تيار سببي موحّد
    (c1h التاريخي حتى بداية c1m + c1m الدقيقة الحية، أو c1h/c4h فقط عند الفحص المبدئي السريع)
    فتعيد معاً: passed · level · age_ppdd_min · cur_pk · post_ppdd_dd_pk · rsi_at_brk · post_ppdd_rsi1h_chg.
    """
    from app.services.indicators.overlays_ppdd_ob import ppdd_ob_gate

    if not c4h or len(c4h) < 5:
        return {
            "passed": True,
            "level": 0.0,
            "age_ppdd_min": 0.0,
            "cur_pk": float(live_close or 0.0),
            "post_ppdd_dd_pk": 0.0,
            "rsi_at_brk": None,
            "rsi_live_1h": None,
            "post_ppdd_rsi1h_chg": 0.0,
        }

    def _fmt_bars(src: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for b in src:
            out.append({
                "time": _candle_open_ms(b),
                "open": float(b.get("open") or 0.0),
                "high": float(b.get("high") or 0.0),
                "low": float(b.get("low") or 0.0),
                "close": float(b.get("close") or 0.0),
            })
        return out

    htf_4h = _fmt_bars(c4h)
    bars_1h = _fmt_bars(c1h) if c1h else []
    bars_1m = _fmt_bars(c1m[-3500:]) if (c1m and len(c1m) >= 2) else []

    # بناء تيار سببي موحّد صاعد زمنياً (1h قبل نافذة 1m + شموع 1m الحية)، أو 1h، أو 4h للفحص الخفيف السريع
    if bars_1h and bars_1m:
        first_1m_t = bars_1m[0]["time"]
        stitched = [b for b in bars_1h if b["time"] < first_1m_t] + bars_1m
        eff_break_bars = max(1, int(break_bars))
    elif bars_1m:
        stitched = bars_1m
        eff_break_bars = max(1, int(break_bars))
    elif bars_1h:
        stitched = bars_1h
        eff_break_bars = 1
    else:
        stitched = list(htf_4h)
        eff_break_bars = 1

    if not stitched:
        return {
            "passed": True,
            "level": 0.0,
            "age_ppdd_min": 0.0,
            "cur_pk": float(live_close or 0.0),
            "post_ppdd_dd_pk": 0.0,
            "rsi_at_brk": None,
            "rsi_live_1h": None,
            "post_ppdd_rsi1h_chg": 0.0,
        }

    px = float(live_close) if (live_close and live_close > 0) else float(stitched[-1]["close"] or 0.0)
    if px > 0.0:
        last_b = dict(stitched[-1])
        last_b["close"] = px
        if px > last_b["high"]:
            last_b["high"] = px
        if px < last_b["low"]:
            last_b["low"] = px
        stitched[-1] = last_b
        if bars_1h:
            lb1 = dict(bars_1h[-1])
            lb1["close"] = px
            if px > lb1["high"]:
                lb1["high"] = px
            if px < lb1["low"]:
                lb1["low"] = px
            bars_1h[-1] = lb1

    gate_res = ppdd_ob_gate(
        stitched,
        timeframe="4h",
        pivot_lookup=1,
        level_source="wick_max",
        break_bars=eff_break_bars,
        require_green=True,
        relock_below=True,
        initial_open=True,
        htf_mode="confirmed",
        htf_candles=htf_4h,
    )
    ser = gate_res.get("series") or {}
    g_on = ser.get("ppdd_gate_on") or []
    g_lvl = ser.get("ppdd_level") or []

    passed_final = bool(g_on[-1] > 0.5) if g_on else True
    lvl_now = float(g_lvl[-1]) if (g_lvl and g_lvl[-1] is not None) else 0.0

    # حساب RSI(14) 1h الحيّ + عمر موجة PPDD + القمة بعد الكسر + RSI عند لحظة الكسر
    rsi_now: Optional[float] = None
    r1h_arr = np.zeros(0, dtype=np.float64)
    r1h_ts = np.zeros(0, dtype=np.int64)
    if bars_1h:
        h1_c = np.array([b["close"] for b in bars_1h], dtype=np.float64)
        r1h_ts = np.array([b["time"] for b in bars_1h], dtype=np.int64)
        r1h_arr, _, _ = rsi_wilder_with_state(h1_c, 14)
        if len(r1h_arr) > 0 and np.isfinite(r1h_arr[-1]):
            rsi_now = float(r1h_arr[-1])

    age_ppdd_min = 0.0
    cur_pk = px
    rsi_at_brk: Optional[float] = None
    n_s = len(stitched)
    if passed_final and lvl_now > _EPS and g_on:
        start_i = n_s - 1
        while (
            start_i > 0
            and g_on[start_i - 1] > 0.5
            and g_lvl[start_i - 1] is not None
            and float(g_lvl[start_i - 1]) > _EPS
        ):
            start_i -= 1
        t_start = stitched[start_i]["time"]
        t_now = stitched[-1]["time"]
        if t_now >= t_start > 0:
            age_ppdd_min = max(0.0, (t_now - t_start) / 60_000.0)
        cur_pk = max((float(stitched[j]["high"]) for j in range(start_i, n_s)), default=px)
        if px > cur_pk:
            cur_pk = px
        if len(r1h_ts) > 0 and t_start > 0:
            idx_r = int(np.searchsorted(r1h_ts, t_start, side="right")) - 1
            if 0 <= idx_r < len(r1h_arr) and np.isfinite(r1h_arr[idx_r]):
                rsi_at_brk = float(r1h_arr[idx_r])

    post_dd = ((px - cur_pk) / cur_pk * 100.0) if (cur_pk > _EPS and px > 0.0) else 0.0
    post_rsi_chg = (rsi_now - rsi_at_brk) if (rsi_now is not None and rsi_at_brk is not None) else 0.0
    return {
        "passed": bool(passed_final),
        "level": round(lvl_now, 10),
        "age_ppdd_min": round(age_ppdd_min, 1),
        "cur_pk": round(cur_pk, 10),
        "post_ppdd_dd_pk": round(post_dd, 3),
        "rsi_at_brk": round(rsi_at_brk, 2) if rsi_at_brk is not None else None,
        "rsi_live_1h": round(rsi_now, 2) if rsi_now is not None else None,
        "post_ppdd_rsi1h_chg": round(post_rsi_chg, 2),
    }


def compute_live_rsi3d_tv(
    c1d: List[Dict[str, Any]],
    live_close: float,
    now_ms: int,
    period: int = 14,
) -> Optional[float]:
    """✅ TV-JAN1-3D-RSI1: حساب RSI(14) 3D الحي اللحظي مطابقاً لـ TradingView والباك-تست 100.000%.

    يُجمّع شموع 1d إلى دلاء 3D بمرساة 1 يناير UTC (`tv_multiday_buckets_np`) ثم يُحدّث
    الدلو الجاري بالسعر الحي `live_close` (أو يفتح دلواً جديداً عند انتقال الوعاء الزمني)
    ويحسب Wilder RSI(14). يُعيد `None` في العملات حديثة الإدراج (< 15 شمعة 3d).
    """
    if not c1d or live_close is None or float(live_close) <= 0.0:
        return None
    try:
        from app.services.indicators.overlays_macd_matrix_mtf import tv_multiday_buckets_np

        px = float(live_close)
        ref_ms = int(now_ms) if int(now_ms or 0) > 0 else int(time.time() * 1000)
        ts_list: List[int] = []
        cl_list: List[float] = []
        for b in c1d:
            t_b = _candle_open_ms(b)
            c_b = float(b.get("close") or 0.0)
            if t_b > 0 and c_b > 0.0:
                ts_list.append(t_b)
                cl_list.append(c_b)
        if not ts_list:
            return None
        ts_arr = np.asarray(ts_list, dtype=np.int64)
        cl_arr = np.asarray(cl_list, dtype=np.float64)
        order = np.argsort(ts_arr, kind="stable")
        ts_arr = ts_arr[order]
        cl_arr = cl_arr[order]

        b_st, _ = tv_multiday_buckets_np(ts_arr, 3)
        bucket_closes: Dict[int, float] = {}
        for i in range(len(b_st)):
            bucket_closes[int(b_st[i])] = float(cl_arr[i])

        # حقن السعر الحي في دلو 3D الجاري لـ ref_ms (دون الكتابة فوق الدلو المغلق السابق!)
        cur_st, _ = tv_multiday_buckets_np(np.asarray([ref_ms], dtype=np.int64), 3)
        bucket_closes[int(cur_st[0])] = px

        keys = sorted(bucket_closes.keys())
        if len(keys) <= period:
            return None
        closes_3d = np.asarray([bucket_closes[k] for k in keys], dtype=np.float64)
        r_ser, _, _ = rsi_wilder_with_state(closes_3d, period)
        val = r_ser[-1]
        return float(val) if np.isfinite(val) else None
    except Exception:  # noqa: BLE001
        logger.debug("compute_live_rsi3d_tv failed", exc_info=True)
        return None


def evaluate_live_omega4_entry(
    *,
    symbol: str,
    base_titan_ok: bool,
    is_flat: bool,
    now_ms: int,
    c1m: List[Dict[str, Any]],
    c1h: List[Dict[str, Any]],
    c4h: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c3d: List[Dict[str, Any]],
    live_close: float,
    p25_upper: Optional[float],
    ppdd_info: Optional[Dict[str, Any]] = None,
    btc_c15: Optional[List[Dict[str, Any]]] = None,
    cd_hours: float = 12.0,
    strategy_key: str = "titan_omega4_v1",
    btc_bleed_enabled: bool = True,
    rm1_a1_enabled: bool = False,
    rm1_a1_adx_max: float = 34.0,
    rm1_a1_ru6h_min: float = 12.0,
    rm1_s2_enabled: bool = False,
    rm1_s2_rvol_max: float = 1.30,
    rm1_s2_atr1h_min: float = 2.80,
) -> Tuple[bool, Dict[str, Any]]:
    """تقييم فوري (<0.4ms في الرام) لجميع طبقات TITAN-OMEGA_4 الحية + تحديث حالة التباطؤ والتبريد."""
    _ensure_state_loaded()
    sym_u = str(symbol).upper().strip()
    px = float(live_close or 0.0)
    if now_ms <= 0:
        now_ms = int(time.time() * 1000)

    # 1) بوابة PPDD التزايدية الدقيقة (عمر الموجة + التراجع + تغيّر RSI 1h)
    pinfo = ppdd_info if (isinstance(ppdd_info, dict) and "age_ppdd_min" in ppdd_info) else exact_ppdd_4h_live(
        c1h=c1h, c4h=c4h, c1m=c1m, live_close=px, break_bars=2
    )
    ppdd_on = bool(pinfo.get("passed", False))
    ppdd_lvl = float(pinfo.get("level") or 0.0)
    ppdd_has_lvl = ppdd_lvl > _EPS
    age_ppdd_min = float(pinfo.get("age_ppdd_min") or 0.0)
    post_dd_pk = float(pinfo.get("post_ppdd_dd_pk") or 0.0)
    post_rsi1h_chg = float(pinfo.get("post_ppdd_rsi1h_chg") or 0.0)

    # 2) RSI 4h المغلق + age_r4h50_h (مغلق حصراً <= now_ms)
    r4h_val: Optional[float] = None
    age_r4h50_h = -1
    if c4h and len(c4h) >= 16:
        c4_closed = [b for b in c4h if _candle_open_ms(b) + _TF_4H_MS <= now_ms + _TF_1M_MS]
        if len(c4_closed) >= 15:
            arr4 = np.array([float(b.get("close") or 0.0) for b in c4_closed], dtype=np.float64)
            r4_ser, _, _ = rsi_wilder_with_state(arr4, 14)
            if np.isfinite(r4_ser[-1]):
                r4h_val = float(r4_ser[-1])
            gt50 = np.isfinite(r4_ser) & (r4_ser > 50.0)
            ages4 = consec_age_arr(gt50)
            age_r4h50_h = int(ages4[-1] * 4) if ages4[-1] >= 0 else -1

    # 3) RSI 3d المغلق (من حلقة 3d الموسّعة إلى 120 شمعة!)
    r3d_val = -1.0
    if c3d and len(c3d) >= 16:
        c3_closed = [b for b in c3d if _candle_open_ms(b) + _TF_3D_MS <= now_ms + _TF_1M_MS]
        if len(c3_closed) >= 15:
            arr3 = np.array([float(b.get("close") or 0.0) for b in c3_closed], dtype=np.float64)
            r3_ser, _, _ = rsi_wilder_with_state(arr3, 14)
            if np.isfinite(r3_ser[-1]):
                r3d_val = float(r3_ser[-1])

    # 4) b1_vr (حجم 24س ÷ وسيط 30 يوم باستخدام quote_volume الأصلي k[7]!) + RVOL 1h
    b1_vr: Optional[float] = None
    rvol_1h: Optional[float] = None
    c1h_closed = [b for b in (c1h or []) if _candle_open_ms(b) + _TF_1H_MS <= now_ms + _TF_1M_MS]
    c1d_closed = [b for b in (c1d or []) if _candle_open_ms(b) + _TF_1D_MS <= now_ms + _TF_1M_MS]
    if len(c1h_closed) >= 24 and len(c1d_closed) >= 30:
        qv24 = sum(_candle_qv(b) for b in c1h_closed[-24:])
        d30 = np.array([_candle_qv(b) for b in c1d_closed[-30:]], dtype=np.float64)
        med30 = float(np.median(d30))
        if med30 > _EPS:
            b1_vr = float(qv24 / med30)
    if len(c1h_closed) >= 21:
        v_last = float(c1h_closed[-1].get("volume") or 0.0)
        v_prev20 = float(np.mean([float(b.get("volume") or 0.0) for b in c1h_closed[-21:-1]]))
        if v_prev20 > _EPS:
            rvol_1h = float(v_last / v_prev20)

    # 5) عمر إيجابية ماكد اليومي 1d (12/26/4) بالدقائق (من c1d المغلق + اليومي الحي)
    # ✅ إصلاح وقائي (RT#2): لا نكتب فوق شمعة الأمس المغلقة إذا لم تُلحَق شمعة اليوم الجارية بعد
    age_1d12_min = 0.0
    if c1d and len(c1d) >= 30:
        cl1d = np.array([float(b.get("close") or 0.0) for b in c1d], dtype=np.float64)
        c1d_opens = [_candle_open_ms(b) for b in c1d]
        if px > 0.0:
            today_1d_open_ms = (now_ms // _TF_1D_MS) * _TF_1D_MS
            if c1d_opens[-1] >= today_1d_open_ms:
                cl1d[-1] = px
            else:
                cl1d = np.append(cl1d, px)
                c1d_opens.append(today_1d_open_ms)
        pos1d = _macd_pos_series(cl1d, 12, 26, 4)
        b_pos = (~np.isfinite(pos1d)) | (pos1d > 0.5)
        if b_pos[-1]:
            k_st = len(b_pos) - 1
            while k_st > 0 and b_pos[k_st - 1]:
                k_st -= 1
            t_st = c1d_opens[k_st]
            if now_ms >= t_st > 0:
                age_1d12_min = (now_ms - t_st) / 60_000.0

    # 6) انحدار سقف ترند p25 خلال آخر ساعة (p25_slope_pct_h)
    # ✅ FIX-A5-SLOPE1: استيراد المحرك الفعلي trend_fractals + تمرير volume لتطابق tradingview 100%
    p25_slope_pct_h = 0.0
    if c1m and len(c1m) >= 120:
        try:
            from app.services.indicators.trend_fractals import auto_trendlines_fractal
            win = [
                {
                    "time": _candle_open_ms(b),
                    "open": float(b.get("open") or 0.0),
                    "high": float(b.get("high") or 0.0),
                    "low": float(b.get("low") or 0.0),
                    "close": float(b.get("close") or 0.0),
                    "volume": float(b.get("volume") or 0.0),
                }
                for b in c1m[-420:]
            ]
            trf = auto_trendlines_fractal(win, periods=[25], pivot_mode="tradingview")
            u_ser = ((trf or {}).get("series") or {}).get("trf_p25_upper") or []
            if len(u_ser) > 60:
                u_now = p25_upper if (p25_upper is not None and p25_upper > _EPS) else u_ser[-1]
                u_prv = u_ser[-61]
                if u_now is not None and u_prv is not None and float(u_prv) > _EPS:
                    p25_slope_pct_h = (float(u_now) - float(u_prv)) / float(u_prv) * 100.0
        except Exception:
            p25_slope_pct_h = 0.0

    # 7) عوائد BTCUSDT 15m المغلقة (4h و 12h) من الكاش المشترك (0 طلبات شبكة إضافية!)
    btc_ret_4h = 0.0
    btc_ret_12h = 0.0
    try:
        from app.services.indicators.v46_guards import get_cached_btc_15m_candles
        b_bars = btc_c15 if btc_c15 is not None else get_cached_btc_15m_candles(limit=120)
        b_closed = [b for b in (b_bars or []) if _candle_open_ms(b) + _TF_15M_MS <= now_ms + _TF_1M_MS]
        if len(b_closed) > 48:
            c_now_b = float(b_closed[-1].get("close") or 0.0)
            c_4h_b = float(b_closed[-17].get("close") or 0.0)
            c_12h_b = float(b_closed[-49].get("close") or 0.0)
            if c_4h_b > _EPS:
                btc_ret_4h = (c_now_b - c_4h_b) / c_4h_b * 100.0
            if c_12h_b > _EPS:
                btc_ret_12h = (c_now_b - c_12h_b) / c_12h_b * 100.0
    except Exception:
        pass

    # 8) تقييم البنود الستة الخام + قفل التباطؤ BAR_B (48h/6h) + إعفاء EX4 + قفل SIG_CD 12h FIXED
    c_a1_r2 = bool(ppdd_has_lvl and (age_ppdd_min > 5760.0) and (r4h_val is not None) and (r4h_val > 70.0))
    c_a1_r3 = bool((age_r4h50_h <= 8) and (post_dd_pk < -6.0))
    c_a3_raw = bool(ppdd_has_lvl and (age_1d12_min > 10800.0) and (post_rsi1h_chg < 5.0))
    c_vol_raw = bool((b1_vr is not None) and (b1_vr < 1.05) and (r3d_val > 55.0))
    c_vol_slope = bool((b1_vr is not None) and (b1_vr < 1.05) and (p25_slope_pct_h < -1.5))

    c_btc_v1 = bool((btc_ret_4h < -0.60) or (btc_ret_12h < -1.20)) if btc_bleed_enabled else False
    ex4_exempt = bool(
        (rvol_1h is not None and rvol_1h >= 1.50)
        and (r4h_val is not None and r4h_val <= 70.0)
        and (r3d_val <= 55.0)
    )
    c_btc_v2 = bool(c_btc_v1 and (not ex4_exempt)) if btc_bleed_enabled else False

    # ✅ RM1-OMEGA: درعا A1 (ADX 1h مغلق + ru6h مع SIG_CD 12h) و S2 (RVOL 1h + ATR% 1h مغلق بلا CD)
    adx_1h_closed_val: Optional[float] = None
    atr1h_closed_pct: Optional[float] = None
    ru6h_pct_val: Optional[float] = None
    c_rm1_a1 = False
    c_rm1_s2 = False
    if rm1_a1_enabled or rm1_s2_enabled:
        if len(c1h_closed) >= 20:
            _h1c = np.array([float(b.get("high") or 0.0) for b in c1h_closed], dtype=np.float64)
            _l1c = np.array([float(b.get("low") or 0.0) for b in c1h_closed], dtype=np.float64)
            _c1c = np.array([float(b.get("close") or 0.0) for b in c1h_closed], dtype=np.float64)
            _v1c = np.array([float(b.get("volume") or 0.0) for b in c1h_closed], dtype=np.float64)
            _adx_s, _atr_s, _rvol_s = wilder_adx_atr_rvol_1h_closed(_h1c, _l1c, _c1c, _v1c, period=14)
            if np.isfinite(_adx_s[-1]):
                adx_1h_closed_val = float(_adx_s[-1])
            if np.isfinite(_atr_s[-1]):
                atr1h_closed_pct = float(_atr_s[-1])
            if np.isfinite(_rvol_s[-1]):
                rvol_1h = float(_rvol_s[-1])
        if rm1_a1_enabled and c1m and px > _EPS:
            _w360 = c1m[-360:]
            _lows_360 = [float(b.get("low") or 0.0) for b in _w360 if float(b.get("low") or 0.0) > _EPS]
            if _lows_360:
                _min_l = min(min(_lows_360), px)
                if _min_l > _EPS:
                    ru6h_pct_val = (px / _min_l - 1.0) * 100.0
            c_rm1_a1 = bool(
                adx_1h_closed_val is not None
                and ru6h_pct_val is not None
                and adx_1h_closed_val < float(rm1_a1_adx_max)
                and ru6h_pct_val > float(rm1_a1_ru6h_min)
            )
        if rm1_s2_enabled:
            c_rm1_s2 = bool(
                rvol_1h is not None
                and atr1h_closed_pct is not None
                and rvol_1h < float(rm1_s2_rvol_max)
                and atr1h_closed_pct > float(rm1_s2_atr1h_min)
            )

    # تحديث قفل التباطؤ BAR_B (48h لـ H_A3 و 6h لـ H_VOL — مشترك لبيانات السوق) + قفل SIG_CD 12h FIXED (مستقل تماماً لكل استراتيجية!)
    sk_u = str(strategy_key or "titan_omega4_v1").strip() or "titan_omega4_v1"
    is_primary_o4 = (sk_u == "titan_omega4_v1")
    log_tag = (
        "TITAN-OMEGA_5A"
        if is_primary_o4
        else (
            "TITAN-OMEGA-RSI3D"
            if sk_u == "titan_omega_rsi3d_v1"
            else ("RM1-OMEGA" if sk_u == "rm1_omega_v1" else sk_u)
        )
    )
    cd_ms = int(round(cd_hours * 3_600_000.0))
    with _STATE_LOCK:
        st = dict(_LIVE_STATE.get(sym_u) or {})
        by_strat = dict(st.get("by_strategy") or {})
        st_sk = dict(by_strat.get(sk_u) or {})
        a3_latched_at = int(st.get("a3_latched_at_ms") or 0)
        vol_latched_at = int(st.get("vol_latched_at_ms") or 0)
        if is_primary_o4:
            cd_until_ms = int(st.get("cd_until_ms") or st_sk.get("cd_until_ms") or 0)
        else:
            cd_until_ms = int(st_sk.get("cd_until_ms") or 0)
        state_dirty = False

        # BAR_B #1: H_A3_1D12_RSI (48h)
        if c_a3_raw:
            if a3_latched_at != now_ms:
                a3_latched_at = now_ms
                state_dirty = True
        elif a3_latched_at > 0:
            if (post_rsi1h_chg >= 8.0) or (not ppdd_on) or (not ppdd_has_lvl) or ((now_ms - a3_latched_at) > 48 * 3_600_000):
                a3_latched_at = 0
                state_dirty = True
        h_a3 = bool(c_a3_raw or (a3_latched_at > 0 and (now_ms - a3_latched_at) <= 48 * 3_600_000))

        # BAR_B #2: H_VOL_R3D55 (6h)
        if c_vol_raw:
            if vol_latched_at != now_ms:
                vol_latched_at = now_ms
                state_dirty = True
        elif vol_latched_at > 0:
            if ((b1_vr is not None and b1_vr >= 1.30) or (r3d_val <= 55.0) or ((now_ms - vol_latched_at) > 6 * 3_600_000)):
                vol_latched_at = 0
                state_dirty = True
        h_vol = bool(c_vol_raw or (vol_latched_at > 0 and (now_ms - vol_latched_at) <= 6 * 3_600_000))

        # ✅ OMEGA_5A_M104 + RM1-OMEGA: ربط تبريد SIG_CD 12س بـ H_A3 و RM1_A1 (مع بقاء RM1_S2 بـ 0h CD بلا تبريد!)
        raw_nonbtc_blk = bool(c_a1_r3 or h_a3 or c_vol_raw or c_vol_slope or c_rm1_a1)
        bar_blk = bool(c_a1_r2 or c_a1_r3 or h_a3 or h_vol or c_vol_slope or c_btc_v2 or c_rm1_a1 or c_rm1_s2)

        # تحديد القرار النهائي بدقة مطابقاً 100% لـ OmegaSignalCooldownEntryWrapper!
        passed = bool(base_titan_ok)
        reason_code = "PASS" if passed else ("BASE_RM1_WAIT" if sk_u == "rm1_omega_v1" else "BASE_TITAN_WAIT")
        cd_armed_now = False
        if base_titan_ok and is_flat:
            if raw_nonbtc_blk:
                if now_ms > cd_until_ms:
                    cd_until_ms = now_ms + cd_ms
                    cd_armed_now = True
                    state_dirty = True
                passed = False
                if c_rm1_a1:
                    reason_code = "RM1_A1_ADX_RU6H"
                elif c_a1_r3:
                    reason_code = "A1_R3"
                elif c_a3_raw:
                    reason_code = "A3_1D12_RSI"
                elif h_a3:
                    reason_code = "H_A3_RSI_BAR_B"
                elif c_vol_raw:
                    reason_code = "VOL_R3D55"
                else:
                    reason_code = "A5_VOL_SLOPE"
            elif bar_blk:
                passed = False
                if h_a3:
                    reason_code = "H_A3_RSI_BAR_B"
                elif h_vol:
                    reason_code = "H_VOL_BAR_B"
                elif c_rm1_s2:
                    reason_code = "RM1_S2_VOL_ATR"
                elif c_a1_r2:
                    reason_code = "A1_R2"
                else:
                    reason_code = "BTC_BLEED_V2"
            elif now_ms <= cd_until_ms:
                passed = False
                reason_code = "SIG_CD_12H"
            else:
                passed = True
                reason_code = "PASS"
        elif base_titan_ok and (not is_flat):
            passed = True
            reason_code = "IN_POSITION"

        is_real_block = bool(base_titan_ok and is_flat and (not passed))
        is_real_pass = bool(base_titan_ok and is_flat and passed)
        prev_blk_ms = int((st.get("last_block_ms") if is_primary_o4 else st_sk.get("last_block_ms")) or 0)
        prev_blk_rsn = str((st.get("last_block_reason") if is_primary_o4 else st_sk.get("last_block_reason")) or "")
        should_log_block = is_real_block and ((reason_code != prev_blk_rsn) or ((now_ms - prev_blk_ms) >= 60_000))

        prev_rsn_sk = st.get("last_reason") if is_primary_o4 else st_sk.get("last_reason")
        is_new_or_changed = (sym_u not in _LIVE_STATE) or (sk_u not in by_strat) or (prev_rsn_sk != reason_code) or is_real_block
        st["a3_latched_at_ms"] = a3_latched_at
        st["vol_latched_at_ms"] = vol_latched_at
        st_sk.update({
            "cd_until_ms": cd_until_ms,
            "last_eval_ms": now_ms,
            "last_reason": reason_code,
            "last_passed": passed,
            "last_ex4_exempt": ex4_exempt,
            "last_btc_ret_4h": round(btc_ret_4h, 3),
            "last_btc_ret_12h": round(btc_ret_12h, 3),
        })
        if is_real_block:
            st_sk["last_block_reason"] = reason_code
            st_sk["last_block_ms"] = now_ms
            st_sk["last_block_btc_4h"] = round(btc_ret_4h, 3)
            st_sk["last_block_btc_12h"] = round(btc_ret_12h, 3)
            st_sk["last_block_ex4"] = ex4_exempt
        by_strat[sk_u] = st_sk
        st["by_strategy"] = by_strat

        if is_primary_o4:
            st.update({
                "cd_until_ms": cd_until_ms,
                "last_eval_ms": now_ms,
                "last_reason": reason_code,
                "last_passed": passed,
                "last_ex4_exempt": ex4_exempt,
                "last_btc_ret_4h": round(btc_ret_4h, 3),
                "last_btc_ret_12h": round(btc_ret_12h, 3),
            })
            # ✅ FIX-RECENT-BLOCKS1: حفظ آخر حجب فعلي بعد اكتمال Base TITAN في حقل مستقل لا يمحوه BASE_TITAN_WAIT!
            if is_real_block:
                st["last_block_reason"] = reason_code
                st["last_block_ms"] = now_ms
                st["last_block_btc_4h"] = round(btc_ret_4h, 3)
                st["last_block_btc_12h"] = round(btc_ret_12h, 3)
                st["last_block_ex4"] = ex4_exempt
        _LIVE_STATE[sym_u] = st
        if state_dirty or cd_armed_now or is_new_or_changed:
            _persist_state_locked(force=(cd_armed_now or is_real_block or _LAST_FLUSH_MONO == 0.0))

    if should_log_block:
        logger.info(
            "🛡️ %s BLOCK %s | reason=%s | btc4h=%.2f%% btc12h=%.2f%% | ex4=%s | sig_cd_armed=%s | p25_slope=%.2f",
            log_tag, sym_u, reason_code, btc_ret_4h, btc_ret_12h, ex4_exempt, cd_armed_now, p25_slope_pct_h,
        )
    elif is_real_pass:
        logger.info(
            "🚀 %s PASS %s | btc4h=%.2f%% btc12h=%.2f%% | ex4=%s | p25_slope=%.2f",
            log_tag, sym_u, btc_ret_4h, btc_ret_12h, ex4_exempt, p25_slope_pct_h,
        )

    cd_rem_min = round(max(0.0, (cd_until_ms - now_ms) / 60_000.0), 1) if cd_until_ms > now_ms else 0.0
    detail = {
        "strategy_key": sk_u,
        "passed": passed,
        "reason_code": reason_code,
        "ex4_exempt": ex4_exempt,
        "bar_b_a3_latched": bool(a3_latched_at > 0 and (now_ms - a3_latched_at) <= 48 * 3_600_000),
        "bar_b_vol_latched": bool(vol_latched_at > 0 and (now_ms - vol_latched_at) <= 6 * 3_600_000),
        "sig_cd_active": bool(now_ms <= cd_until_ms),
        "sig_cd_until_ms": cd_until_ms if cd_until_ms > now_ms else None,
        "sig_cd_remaining_min": cd_rem_min,
        "sig_cd_armed_now": cd_armed_now,
        "clauses": {
            "A1_R2": c_a1_r2,
            "A1_R3": c_a1_r3,
            "A3_1D12_RSI_RAW": c_a3_raw,
            "H_A3_RSI": h_a3,
            "VOL_R3D55_RAW": c_vol_raw,
            "H_VOL_R3D55": h_vol,
            "A5_VOL_SLOPE": c_vol_slope,
            "BTC_BLEED_V1": c_btc_v1,
            "BTC_BLEED_V2": c_btc_v2,
            "EX4_EXEMPT": ex4_exempt,
            "RM1_A1_ADX_RU6H": c_rm1_a1,
            "RM1_S2_VOL_ATR": c_rm1_s2,
        },
        "metrics": {
            "ppdd_level": ppdd_lvl,
            "age_ppdd_h": round(age_ppdd_min / 60.0, 2),
            "age_1d12_h": round(age_1d12_min / 60.0, 2),
            "age_r4h50_h": age_r4h50_h,
            "post_ppdd_dd_pk": round(post_dd_pk, 3),
            "post_ppdd_rsi1h_chg": round(post_rsi1h_chg, 2),
            "b1_vr": round(b1_vr, 3) if b1_vr is not None else None,
            "rvol_1h": round(rvol_1h, 3) if rvol_1h is not None else None,
            "rsi_4h": round(r4h_val, 2) if r4h_val is not None else None,
            "rsi_3d": round(r3d_val, 2) if r3d_val >= 0 else None,
            "p25_slope_pct_h": round(p25_slope_pct_h, 3),
            "btc_ret_4h": round(btc_ret_4h, 3),
            "btc_ret_12h": round(btc_ret_12h, 3),
            "adx_1h_closed": round(adx_1h_closed_val, 2) if adx_1h_closed_val is not None else None,
            "atr1h_closed_pct": round(atr1h_closed_pct, 3) if atr1h_closed_pct is not None else None,
            "ru6h_pct": round(ru6h_pct_val, 2) if ru6h_pct_val is not None else None,
        },
    }
    return passed, detail


def _build_strategy_snapshot_from_state(
    state_map: Dict[str, Dict[str, Any]],
    sk: str,
    now_ms: int,
) -> Dict[str, Any]:
    is_primary = (sk == "titan_omega4_v1")
    active_cds: List[Dict[str, Any]] = []
    active_bar_b: List[Dict[str, Any]] = []
    recent_blocks: List[Dict[str, Any]] = []
    tracked_sk = 0
    for sym, st in state_map.items():
        by_st = st.get("by_strategy") if isinstance(st.get("by_strategy"), dict) else {}
        sub = by_st.get(sk) if isinstance(by_st.get(sk), dict) else (st if is_primary else None)
        if sub is not None:
            tracked_sk += 1
            cd_u = int(sub.get("cd_until_ms") or (st.get("cd_until_ms") if is_primary else 0) or 0)
            if cd_u > now_ms:
                active_cds.append({
                    "symbol": sym,
                    "cd_until_ms": cd_u,
                    "remaining_min": round((cd_u - now_ms) / 60_000.0, 1),
                    "last_reason": sub.get("last_reason"),
                })
            blk_rsn = str(sub.get("last_block_reason") or (st.get("last_block_reason") if is_primary else "") or "")
            blk_ms = int(sub.get("last_block_ms") or (st.get("last_block_ms") if is_primary else 0) or 0)
            if blk_rsn and blk_ms > 0 and (now_ms - blk_ms) <= 24 * 3_600_000:
                recent_blocks.append({
                    "symbol": sym,
                    "reason": blk_rsn,
                    "eval_ms": blk_ms,
                    "btc_ret_4h": sub.get("last_block_btc_4h", sub.get("last_btc_ret_4h")),
                    "btc_ret_12h": sub.get("last_block_btc_12h", sub.get("last_btc_ret_12h")),
                    "ex4_exempt": sub.get("last_block_ex4", sub.get("last_ex4_exempt")),
                })
            else:
                rsn = str(sub.get("last_reason") or "")
                if rsn and rsn not in ("PASS", "BASE_TITAN_WAIT", "BASE_RM1_WAIT", "IN_POSITION"):
                    recent_blocks.append({
                        "symbol": sym,
                        "reason": rsn,
                        "eval_ms": int(sub.get("last_eval_ms") or 0),
                        "btc_ret_4h": sub.get("last_btc_ret_4h"),
                        "btc_ret_12h": sub.get("last_btc_ret_12h"),
                        "ex4_exempt": sub.get("last_ex4_exempt"),
                    })
        a3_t = int(st.get("a3_latched_at_ms") or 0)
        v_t = int(st.get("vol_latched_at_ms") or 0)
        a3_on = a3_t > 0 and (now_ms - a3_t) <= 48 * 3_600_000
        v_on = v_t > 0 and (now_ms - v_t) <= 6 * 3_600_000
        if a3_on or v_on:
            active_bar_b.append({
                "symbol": sym,
                "bar_b_a3_48h": a3_on,
                "bar_b_vol_6h": v_on,
                "last_reason": (sub.get("last_reason") if sub is not None else st.get("last_reason")),
            })
    active_cds.sort(key=lambda x: -x["remaining_min"])
    recent_blocks.sort(key=lambda x: -x["eval_ms"])
    return {
        "strategy_key": sk,
        "now_ms": now_ms,
        "tracked_symbols": len(state_map) if is_primary else tracked_sk,
        "active_sig_cd_count": len(active_cds),
        "active_bar_b_count": len(active_bar_b),
        "active_sig_cd": active_cds[:50],
        "active_bar_b": active_bar_b[:50],
        "recent_blocks": recent_blocks[:50],
    }


def get_omega4_live_status_snapshot(strategy_key: Optional[str] = None) -> Dict[str, Any]:
    """ملخّص خفيف لحالة جميع أقفال TITAN-OMEGA_5A و TITAN-OMEGA-RSI3D الحية (متوافق خلفياً 100%)."""
    _ensure_state_loaded()
    now_ms = int(time.time() * 1000)
    with _STATE_LOCK:
        _refresh_state_from_disk_locked()
        snapshot_copy = dict(_LIVE_STATE)
    req_sk = str(strategy_key).strip() if strategy_key else "titan_omega4_v1"
    main = _build_strategy_snapshot_from_state(snapshot_copy, req_sk, now_ms)
    if not strategy_key:
        main["strategies"] = {
            "titan_omega4_v1": _build_strategy_snapshot_from_state(snapshot_copy, "titan_omega4_v1", now_ms),
            "titan_omega_rsi3d_v1": _build_strategy_snapshot_from_state(snapshot_copy, "titan_omega_rsi3d_v1", now_ms),
            "rm1_omega_v1": _build_strategy_snapshot_from_state(snapshot_copy, "rm1_omega_v1", now_ms),
        }
    return main
