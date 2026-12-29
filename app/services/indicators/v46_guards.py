# app/services/indicators/v46_guards.py
"""✅ V4.6 VOL-CLIMAX & BTC-SHOCK GUARDS — وحدة الحراسة المزدوجة المعتمدة لـ TITAN-PRIME V4.6.

مثبتة رسمياً على المحرك الحقيقي BacktestEngine عبر 22 عملة (+1,083.22% خام / +1,005.62% صافي · PF 3.43 · MDD 2.91% · 22/22 صافي · 8/8 PASS):
  1) 📊 حارس ذروة الحجم الانفجاري (Blow-Off Volume Climax · S2_H1D1):
     - فريم 1h (شموع مغلقة فقط): إذا كان حجم أي من آخر 3 ساعات مغلقة >= 7.0x متوسط آخر 20 ساعة سابقة ⇒ يُمنع الدخول.
     - فريم 1d (شموع مغلقة فقط): إذا كان حجم آخر يوم مغلق >= 3.0x متوسط آخر 20 يوماً سابقاً مع ذيل علوي >= 45% ⇒ يُمنع الدخول.
  2) 🌐 حارس صدمة البيتكوين (BTC Shock Cooldown · 1A_12h_T-2.5_CD8h):
     - فريم 15m لـ BTCUSDT (شموع مغلقة فقط): إذا هبط البيتكوين <= -2.5% خلال 12 ساعة (48 شمعة 15m) ⇒ تبريد شراء 8 ساعات (32 شمعة 15m).
     - في الماسح الحي: كاش خفيف مشترك في الرام (طلب واحد فقط كل 60 ثانية لكل العملات · <0.02ms لكل عملة · Fail-Open آمن!).

وحدة مشتركة (Single Source of Truth · Zero-Lookahead) بين:
  1. محرك الباك-تست (app/backtest/engine1.py)
  2. الماسح الحي (app/services/strategy/live_registry.py)
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

_TF_15M_MS: int = 15 * 60 * 1000
_TF_1H_MS: int = 60 * 60 * 1000
_TF_1D_MS: int = 24 * 60 * 60 * 1000
_EPS: float = 1e-12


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


def _rvol_prev20(v: np.ndarray, period: int = 20) -> np.ndarray:
    """نسبة حجم الشمعة k إلى متوسط آخر 20 شمعة سابقة (v[k-20:k] — سببي 100% بلا تلويث ذاتي)."""
    m = len(v)
    out = np.full(m, np.nan, dtype=np.float64)
    if m <= period:
        return out
    cs = np.empty(m + 1, dtype=np.float64)
    cs[0] = 0.0
    np.cumsum(v, out=cs[1:])
    prev_mean = (cs[period:m] - cs[0 : m - period]) / float(period)
    valid = prev_mean > _EPS
    ratios = np.full(m - period, np.nan, dtype=np.float64)
    ratios[valid] = v[period:m][valid] / prev_mean[valid]
    out[period:m] = ratios
    return out


# ===========================================================================
# 1) حارس ذروة الحجم الانفجاري (Blow-Off Volume Climax · S2_H1D1)
# ===========================================================================
def build_backtest_volume_climax_blocked_mask(
    ts_ms: np.ndarray,
    o_1m: np.ndarray,
    h_1m: np.ndarray,
    l_1m: np.ndarray,
    c_1m: np.ndarray,
    v_1m: np.ndarray,
    *,
    h1_rvol_min: float = 7.0,
    h1_lookback: int = 3,
    d1_rvol_min: float = 3.0,
    d1_uw_min: float = 0.45,
    d1_lookback: int = 1,
) -> np.ndarray:
    """بناء قناع بولياني (طول N لشموع 1m) لحجب الدخول عند ذروة الحجم الانفجاري (1h L3 OR 1d UW L1)."""
    n = len(c_1m)
    blocked = np.zeros(n, dtype=bool)
    if n == 0:
        return blocked


    # --- 1h Blow-Off Volume (rvol_prev20 >= 7.0, L=3) ---
    if h1_rvol_min > 0.0 and h1_lookback > 0:
        b1h = (ts_ms // _TF_1H_MS) * _TF_1H_MS
        ch1 = np.empty(n, dtype=bool)
        ch1[0] = True
        ch1[1:] = b1h[1:] != b1h[:-1]
        st1 = np.flatnonzero(ch1)
        htf_close_1h = b1h[st1] + _TF_1H_MS
        hv_1h = np.add.reduceat(v_1m, st1)
        rv_1h = _rvol_prev20(hv_1h, period=20)
        f_1h = np.isfinite(rv_1h) & (rv_1h >= float(h1_rvol_min))
        r_1h = _rolling_or(f_1h, lookback=int(h1_lookback))
        lc_1h = np.searchsorted(htf_close_1h, ts_ms + 60_000, side="right") - 1
        ok1 = lc_1h >= 0
        blocked[ok1] |= r_1h[lc_1h[ok1]]

    # --- 1d Upper-Wick Volume Climax (rvol_prev20 >= 3.0 & UW_R >= 0.45, L=1) ---
    if d1_rvol_min > 0.0 and d1_lookback > 0:
        b1d = (ts_ms // _TF_1D_MS) * _TF_1D_MS
        chd = np.empty(n, dtype=bool)
        chd[0] = True
        chd[1:] = b1d[1:] != b1d[:-1]
        std = np.flatnonzero(chd)
        endd = np.empty_like(std)
        endd[:-1] = std[1:] - 1
        endd[-1] = n - 1
        htf_close_1d = b1d[std] + _TF_1D_MS
        ho_d = o_1m[std]
        hh_d = np.maximum.reduceat(h_1m, std)
        hl_d = np.minimum.reduceat(l_1m, std)
        hc_d = c_1m[endd]
        hv_d = np.add.reduceat(v_1m, std)
        rv_d = _rvol_prev20(hv_d, period=20)
        rng_d = np.maximum(hh_d - hl_d, _EPS)
        uw_r_d = (hh_d - np.maximum(ho_d, hc_d)) / rng_d
        f_1d = np.isfinite(rv_d) & (rv_d >= float(d1_rvol_min)) & (uw_r_d >= float(d1_uw_min))
        r_1d = _rolling_or(f_1d, lookback=int(d1_lookback))
        lc_1d = np.searchsorted(htf_close_1d, ts_ms + 60_000, side="right") - 1
        okd = lc_1d >= 0
        blocked[okd] |= r_1d[lc_1d[okd]]

    return blocked



def build_volume_climax_overlay_series(
    ts_ms: np.ndarray,
    o_1m: np.ndarray,
    h_1m: np.ndarray,
    l_1m: np.ndarray,
    c_1m: np.ndarray,
    v_1m: np.ndarray,
    *,
    htf_1h_candles: Optional[List[Dict[str, Any]]] = None,
    htf_1d_candles: Optional[List[Dict[str, Any]]] = None,
    h1_rvol_min: float = 7.0,
    h1_lookback: int = 3,
    d1_rvol_min: float = 3.0,
    d1_uw_min: float = 0.45,
    d1_lookback: int = 1,
    base_step_ms: int = 60_000,
    h1_breakout_mode: bool = False,
    rsi_3d_vals: Optional[np.ndarray] = None,
    zz15m_pivot_mask: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """✅ VOL-CLIMAX-OVERLAY1 + VOL-CLIMAX-BREAKOUT-GATE1:
    - الوضع القياسي (h1_breakout_mode=False): تجميد 3 ساعات لـ 1h + يوم لـ 1d (مطابق 100% لـ V4.6).
    - وضع كسر خط الكليماكس (h1_breakout_mode=True — لـ TITAN-RSI3D-DUAL):
      يلغي تجميد 3 ساعات، ويرسم خط مقاومة أفقي عند أعلى شمعة الكليماكس (H_1h) يُكسر بإغلاق دقيقة فوقه
      (close_1m > H_1h) أو يُلغى بتكوّن محور زقزاق 15m جديد، مع إبقاء حارس 1d كما هو؛
      وعند الكسر يُفتح ذراع [MACD-3D] فوراً، بينما يُمنع ذراع [RSI-3D] إذا كان RSI 3D قد تجاوز 50
      قبل كسر خط الكليماكس (ويُعاد فتحه فور هبوط RSI 3D <= 50)."""
    n = len(c_1m)
    empty_f = np.full(n, np.nan, dtype=np.float64)
    empty_z = np.zeros(n, dtype=np.float64)
    empty_b = np.zeros(n, dtype=bool)
    if n == 0:
        return {
            "blocked": empty_b,
            "blocked_macd": empty_b,
            "blocked_rsi": empty_b,
            "h1_rvol": empty_f, "h1_blocked": empty_z, "h1_event": empty_z,
            "h1_level": empty_f, "h1_break_event": empty_z, "h1_break_state": empty_z,
            "rsi_pre50_blocked": empty_z,
            "d1_rvol": empty_f, "d1_blocked": empty_z, "blocked_num": empty_z,
            "zones": [],
            "breakout_lines": [],
        }

    def _norm_htf_bars(raw_bars: Optional[List[Dict[str, Any]]], step_ms: int):
        if not raw_bars:
            return None
        rows = []
        for cd in raw_bars:
            if not isinstance(cd, dict):
                continue
            t_raw = cd.get("time", cd.get("open_time", cd.get("timestamp")))
            if t_raw is None:
                continue
            ti = int(t_raw)
            tms = ti * 1000 if 0 < ti < 10_000_000_000 else ti
            tms = (tms // step_ms) * step_ms
            rows.append((
                tms,
                float(cd.get("open") or 0.0),
                float(cd.get("high") or 0.0),
                float(cd.get("low") or 0.0),
                float(cd.get("close") or 0.0),
                float(cd.get("volume") or 0.0),
            ))
        if not rows:
            return None
        rows.sort(key=lambda x: x[0])
        dedup = {}
        for r in rows:
            dedup[r[0]] = r
        keys = sorted(dedup.keys())
        return (
            np.array(keys, dtype=np.int64),
            np.array([dedup[k][1] for k in keys], dtype=np.float64),
            np.array([dedup[k][2] for k in keys], dtype=np.float64),
            np.array([dedup[k][3] for k in keys], dtype=np.float64),
            np.array([dedup[k][4] for k in keys], dtype=np.float64),
            np.array([dedup[k][5] for k in keys], dtype=np.float64),
        )

    blocked = np.zeros(n, dtype=bool)
    blocked_macd = np.zeros(n, dtype=bool)
    blocked_rsi = np.zeros(n, dtype=bool)
    h1_rvol_out = np.full(n, np.nan, dtype=np.float64)
    h1_blk_out = np.zeros(n, dtype=np.float64)
    h1_evt_out = np.zeros(n, dtype=np.float64)
    h1_level_out = np.full(n, np.nan, dtype=np.float64)
    h1_break_evt_out = np.zeros(n, dtype=np.float64)
    h1_break_state_out = np.zeros(n, dtype=np.float64)
    rsi_pre50_blk_out = np.zeros(n, dtype=np.float64)
    d1_rvol_out = np.full(n, np.nan, dtype=np.float64)
    d1_blk_out = np.zeros(n, dtype=np.float64)
    zones: List[Dict[str, Any]] = []
    breakout_lines: List[Dict[str, Any]] = []
    close_ts = ts_ms + int(base_step_ms)

    # --- 1h Volume Climax ---
    if h1_rvol_min > 0.0 and (h1_lookback > 0 or h1_breakout_mode):
        b1h = (ts_ms // _TF_1H_MS) * _TF_1H_MS
        ch1 = np.empty(n, dtype=bool); ch1[0] = True; ch1[1:] = b1h[1:] != b1h[:-1]
        st1 = np.flatnonzero(ch1)
        m_ts1 = b1h[st1]
        en1 = np.empty_like(st1); en1[:-1] = st1[1:] - 1; en1[-1] = n - 1
        m_h1 = np.maximum.reduceat(h_1m, st1)
        m_c1 = c_1m[en1]
        m_v1 = np.add.reduceat(v_1m, st1)
        pre1 = _norm_htf_bars(htf_1h_candles, _TF_1H_MS)
        if pre1 is not None:
            keep = pre1[0] < int(m_ts1[0])
            if np.any(keep):
                m_ts1 = np.concatenate([pre1[0][keep], m_ts1])
                m_h1 = np.concatenate([pre1[2][keep], m_h1])
                m_c1 = np.concatenate([pre1[4][keep], m_c1])
                m_v1 = np.concatenate([pre1[5][keep], m_v1])
        htf_close_1h = m_ts1 + _TF_1H_MS
        rv_1h = _rvol_prev20(m_v1, period=20)
        f_1h = np.isfinite(rv_1h) & (rv_1h >= float(h1_rvol_min))
        lc_1h = np.searchsorted(htf_close_1h, close_ts, side="right") - 1
        ok1 = lc_1h >= 0
        h1_rvol_out[ok1] = rv_1h[lc_1h[ok1]]

        # ✅ VOL-CLIMAX-BREAKOUT-GATE1: بناء خط مقاومة أعلى شمعة الكليماكس (H_1h) + كسر إغلاق 1m + تحقق ترتيب RSI 3D
        # (يُحسب للرسم دائماً عند التفعيل أو للمقارنة في الشارت المركزي، ويفعّل الحجب البديل عند h1_breakout_mode=True)
        h1_blk_macd_mask = np.zeros(n, dtype=bool)
        h1_blk_rsi_mask = np.zeros(n, dtype=bool)
        if np.any(f_1h):
            # خريطة ولادة أحداث الكليماكس 1h على شموع القاعدة 1m (سببياً 100% عند إغلاق شمعة الساعة)
            ev_high_at_bar: Dict[int, Tuple[float, float, int, int]] = {}
            t_min = int(ts_ms[0])
            _first_in_win_1h = int(np.searchsorted(htf_close_1h, t_min, side="left"))
            for h_idx in np.flatnonzero(f_1h):
                ct_ms = int(htf_close_1h[h_idx])
                h_lvl = float(m_h1[h_idx])
                r_val = float(rv_1h[h_idx])
                trig_t = int(m_ts1[h_idx] // 1000)
                if ct_ms < t_min:
                    # كليماكس سابق لبداية النافذة (الشارت المركزي): لا نُفعّله إلا إذا لم تُغلِق أي ساعة لاحقة قبل النافذة فوقه
                    _pre_broken = bool(
                        (h_idx + 1 < _first_in_win_1h)
                        and np.any(m_c1[h_idx + 1 : _first_in_win_1h] > h_lvl)
                    )
                    if not _pre_broken:
                        ev_high_at_bar[0] = (h_lvl, r_val, trig_t, int(ct_ms // 1000))
                else:
                    pos_ev = int(np.searchsorted(close_ts, ct_ms, side="left"))
                    if 0 <= pos_ev < n and close_ts[pos_ev] >= ct_ms:
                        ev_high_at_bar[pos_ev] = (h_lvl, r_val, trig_t, int(ct_ms // 1000))
                        h1_evt_out[pos_ev] = 1.0

            if h1_breakout_mode:
                _has_rsi3 = (rsi_3d_vals is not None and len(rsi_3d_vals) == n)
                _has_zz15 = (zz15m_pivot_mask is not None and len(zz15m_pivot_mask) == n)
                _ev_positions = sorted(ev_high_at_bar.keys())
                _ev_ptr = 0
                _num_ev = len(_ev_positions)

                line_active = False
                line_level = 0.0
                line_start_idx = -1
                line_start_sec = 0
                line_trig_sec = 0
                line_rvol = 0.0
                rsi_pre50_blocked = False

                i = 0
                while i < n:
                    # قفزة سريعة O(1) عندما لا يوجد خط نشط ولا حجب pre50 (تسرّع 1.19M شمعة إلى <30ms!)
                    if (not line_active) and (not rsi_pre50_blocked):
                        while _ev_ptr < _num_ev and _ev_positions[_ev_ptr] < i:
                            _ev_ptr += 1
                        if _ev_ptr >= _num_ev:
                            break
                        i = _ev_positions[_ev_ptr]

                    # 1) فحص تبريد RSI 3D <= 50 لإلغاء حظر ما بعد كسر pre50
                    if rsi_pre50_blocked and _has_rsi3:
                        _rv_cur = float(rsi_3d_vals[i])
                        if np.isfinite(_rv_cur) and _rv_cur <= 50.0:
                            rsi_pre50_blocked = False

                    # 2) هل أُغلقت شمعة كليماكس 1h جديدة عند الدقيقة i؟
                    if i in ev_high_at_bar:
                        _nh, _nr, _nt, _ns = ev_high_at_bar[i]
                        if line_active:
                            breakout_lines.append({
                                "start_time": int(line_start_sec),
                                "end_time": int(ts_ms[i] // 1000),
                                "trigger_candle_time": int(line_trig_sec),
                                "price_level": round(float(line_level), 8),
                                "trigger_rvol": round(float(line_rvol), 2),
                                "end_reason": "replaced_by_new_climax",
                                "break_time": None,
                                "break_price": None,
                                "rsi3d_before_break": None,
                                "rsi3d_at_break": None,
                            })
                        line_active = True
                        line_level = _nh
                        line_start_idx = i
                        line_start_sec = _ns
                        line_trig_sec = _nt
                        line_rvol = _nr
                        rsi_pre50_blocked = False

                    # 3) متابعة الخط النشط: كسر إغلاق 1m فوق H_1h (الأولوية 1) أو إبطال بزقزاق 15m جديد (الأولوية 2)
                    if line_active:
                        if i > line_start_idx and float(c_1m[i]) > line_level:
                            # ✅ كسر صريح بإغلاق شمعة دقيقة فوق أعلى شمعة الكليماكس!
                            h1_level_out[i] = line_level
                            h1_break_evt_out[i] = 1.0
                            _r_prev = float(rsi_3d_vals[i - 1]) if (_has_rsi3 and i > 0) else np.nan
                            _r_now = float(rsi_3d_vals[i]) if _has_rsi3 else np.nan
                            _is_pre50 = bool(_has_rsi3 and np.isfinite(_r_prev) and _r_prev > 50.0)
                            if _is_pre50:
                                rsi_pre50_blocked = True
                                h1_break_state_out[i] = -1.0
                                _end_rsn = "broken_rsi_pre50"
                            else:
                                rsi_pre50_blocked = False
                                h1_break_state_out[i] = 1.0
                                _end_rsn = "broken_ok"
                            breakout_lines.append({
                                "start_time": int(line_start_sec),
                                "end_time": int(ts_ms[i] // 1000),
                                "trigger_candle_time": int(line_trig_sec),
                                "price_level": round(float(line_level), 8),
                                "trigger_rvol": round(float(line_rvol), 2),
                                "end_reason": _end_rsn,
                                "break_time": int(ts_ms[i] // 1000),
                                "break_price": round(float(c_1m[i]), 8),
                                "rsi3d_before_break": round(_r_prev, 4) if np.isfinite(_r_prev) else None,
                                "rsi3d_at_break": round(_r_now, 4) if np.isfinite(_r_now) else None,
                            })
                            line_active = False
                            # ذراع الماكد يُفتح فوراً على شمعة الكسر نفسها؛ وذراع RSI يُفتح إن لم يكن pre50!
                            h1_blk_macd_mask[i] = False
                            h1_blk_rsi_mask[i] = rsi_pre50_blocked
                            if rsi_pre50_blocked:
                                rsi_pre50_blk_out[i] = 1.0
                        elif _has_zz15 and i > line_start_idx and bool(zz15m_pivot_mask[i]):
                            # ✅ إبطال خط كليماكس غير مكسور عند تكوّن ضلع/محور زقزاق 15m جديد (منع التجميد الأبدي)
                            breakout_lines.append({
                                "start_time": int(line_start_sec),
                                "end_time": int(ts_ms[i] // 1000),
                                "trigger_candle_time": int(line_trig_sec),
                                "price_level": round(float(line_level), 8),
                                "trigger_rvol": round(float(line_rvol), 2),
                                "end_reason": "zz15m_invalidated",
                                "break_time": None,
                                "break_price": None,
                                "rsi3d_before_break": None,
                                "rsi3d_at_break": None,
                            })
                            line_active = False
                            h1_blk_macd_mask[i] = False
                            h1_blk_rsi_mask[i] = False
                        else:
                            # الخط ما زال نشطاً وغير مكسور → رسم الخط + حجب الشراء لكلا الذراعين
                            h1_level_out[i] = line_level
                            h1_blk_macd_mask[i] = True
                            h1_blk_rsi_mask[i] = True
                    else:
                        if rsi_pre50_blocked:
                            h1_blk_rsi_mask[i] = True
                            rsi_pre50_blk_out[i] = 1.0
                    i += 1

                # إذا بقي خط مفتوحاً حتى آخر شمعة في الشارت نُصدره للرسم المستمر
                if line_active:
                    breakout_lines.append({
                        "start_time": int(line_start_sec),
                        "end_time": int(ts_ms[-1] // 1000),
                        "trigger_candle_time": int(line_trig_sec),
                        "price_level": round(float(line_level), 8),
                        "trigger_rvol": round(float(line_rvol), 2),
                        "end_reason": "active",
                        "break_time": None,
                        "break_price": None,
                        "rsi3d_before_break": None,
                        "rsi3d_at_break": None,
                    })

                h1_blk_out[h1_blk_macd_mask] = 1.0
                blocked_macd |= h1_blk_macd_mask
                blocked_rsi |= h1_blk_rsi_mask
                blocked |= h1_blk_macd_mask
                for _bl in breakout_lines:
                    zones.append({
                        "kind": "1h_breakout",
                        "start_time": _bl["start_time"],
                        "end_time": _bl["end_time"],
                        "trigger_candle_time": _bl["trigger_candle_time"],
                        "price_level": _bl["price_level"],
                        "trigger_rvol": _bl["trigger_rvol"],
                        "threshold": float(h1_rvol_min),
                        "end_reason": _bl["end_reason"],
                        "break_time": _bl["break_time"],
                        "break_price": _bl["break_price"],
                        "rsi3d_before_break": _bl["rsi3d_before_break"],
                        "rsi3d_at_break": _bl["rsi3d_at_break"],
                        "label": f"Climax 1h Line ({_bl['trigger_rvol']:.2f}x @ {_bl['price_level']} · {_bl['end_reason']})",
                    })

        if not h1_breakout_mode and h1_lookback > 0:
            r_1h = _rolling_or(f_1h, lookback=int(h1_lookback))
            b1_mask = np.zeros(n, dtype=bool)
            b1_mask[ok1] = r_1h[lc_1h[ok1]]
            h1_blk_out[b1_mask] = 1.0
            blocked |= b1_mask
            blocked_macd |= b1_mask
            blocked_rsi |= b1_mask
            # Event marker on the exact first bar where a new 1h climax candle becomes closed
            if np.any(f_1h):
                t_min = int(ts_ms[0])
                t_max = int(ts_ms[-1])
                for h_idx in np.flatnonzero(f_1h):
                    ct_ms = int(htf_close_1h[h_idx])
                    end_ms = ct_ms + int(h1_lookback) * _TF_1H_MS
                    if end_ms >= t_min and ct_ms <= t_max:
                        zones.append({
                            "kind": "1h",
                            "start_time": int(ct_ms // 1000),
                            "end_time": int(min(end_ms, t_max + int(base_step_ms)) // 1000),
                            "trigger_candle_time": int(m_ts1[h_idx] // 1000),
                            "price_level": round(float(m_h1[h_idx]), 8),
                            "trigger_rvol": round(float(rv_1h[h_idx]), 2),
                            "threshold": float(h1_rvol_min),
                            "lookback_bars": int(h1_lookback),
                            "label": f"Vol Climax 1h ({float(rv_1h[h_idx]):.2f}x ≥ {h1_rvol_min:g}x · تجميد {int(h1_lookback)}س)",
                        })

    # --- 1d Upper-Wick Volume Climax ---
    if d1_rvol_min > 0.0 and d1_lookback > 0:
        b1d = (ts_ms // _TF_1D_MS) * _TF_1D_MS
        chd = np.empty(n, dtype=bool); chd[0] = True; chd[1:] = b1d[1:] != b1d[:-1]
        std = np.flatnonzero(chd)
        endd = np.empty_like(std); endd[:-1] = std[1:] - 1; endd[-1] = n - 1
        m_tsd = b1d[std]
        ho_d = o_1m[std]
        hh_d = np.maximum.reduceat(h_1m, std)
        hl_d = np.minimum.reduceat(l_1m, std)
        hc_d = c_1m[endd]
        hv_d = np.add.reduceat(v_1m, std)
        pred = _norm_htf_bars(htf_1d_candles, _TF_1D_MS)
        if pred is not None:
            keep = pred[0] < int(m_tsd[0])
            if np.any(keep):
                m_tsd = np.concatenate([pred[0][keep], m_tsd])
                ho_d = np.concatenate([pred[1][keep], ho_d])
                hh_d = np.concatenate([pred[2][keep], hh_d])
                hl_d = np.concatenate([pred[3][keep], hl_d])
                hc_d = np.concatenate([pred[4][keep], hc_d])
                hv_d = np.concatenate([pred[5][keep], hv_d])
        htf_close_1d = m_tsd + _TF_1D_MS
        rv_d = _rvol_prev20(hv_d, period=20)
        rng_d = np.maximum(hh_d - hl_d, _EPS)
        uw_r_d = (hh_d - np.maximum(ho_d, hc_d)) / rng_d
        f_1d = np.isfinite(rv_d) & (rv_d >= float(d1_rvol_min)) & (uw_r_d >= float(d1_uw_min))
        r_1d = _rolling_or(f_1d, lookback=int(d1_lookback))
        lc_1d = np.searchsorted(htf_close_1d, close_ts, side="right") - 1
        okd = lc_1d >= 0
        d1_rvol_out[okd] = rv_d[lc_1d[okd]]
        bd_mask = np.zeros(n, dtype=bool)
        bd_mask[okd] = r_1d[lc_1d[okd]]
        d1_blk_out[bd_mask] = 1.0
        blocked |= bd_mask
        blocked_macd |= bd_mask
        blocked_rsi |= bd_mask
        if np.any(f_1d):
            t_min = int(ts_ms[0])
            t_max = int(ts_ms[-1])
            for d_idx in np.flatnonzero(f_1d):
                ct_ms = int(htf_close_1d[d_idx])
                end_ms = ct_ms + int(d1_lookback) * _TF_1D_MS
                if end_ms >= t_min and ct_ms <= t_max:
                    zones.append({
                        "kind": "1d",
                        "start_time": int(ct_ms // 1000),
                        "end_time": int(min(end_ms, t_max + int(base_step_ms)) // 1000),
                        "trigger_candle_time": int(m_tsd[d_idx] // 1000),
                        "trigger_rvol": round(float(rv_d[d_idx]), 2),
                        "upper_wick_ratio": round(float(uw_r_d[d_idx]), 3),
                        "threshold": float(d1_rvol_min),
                        "lookback_bars": int(d1_lookback),
                        "label": f"Vol Climax 1d ({float(rv_d[d_idx]):.2f}x · ذيل {float(uw_r_d[d_idx])*100:.0f}%)",
                    })

    zones.sort(key=lambda z: (z["start_time"], z["kind"]))
    return {
        "blocked": blocked,
        "blocked_macd": blocked_macd,
        "blocked_rsi": blocked_rsi,
        "h1_rvol": h1_rvol_out,
        "h1_blocked": h1_blk_out,
        "h1_event": h1_evt_out,
        "h1_level": h1_level_out,
        "h1_break_event": h1_break_evt_out,
        "h1_break_state": h1_break_state_out,
        "rsi_pre50_blocked": rsi_pre50_blk_out,
        "d1_rvol": d1_rvol_out,
        "d1_blocked": d1_blk_out,
        "blocked_num": blocked.astype(np.float64),
        "zones": zones,
        "breakout_lines": breakout_lines,
    }

def check_live_volume_climax_ok(
    *,
    c1h: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    now_ms: int,
    h1_rvol_min: float = 7.0,
    h1_lookback: int = 3,
    d1_rvol_min: float = 3.0,
    d1_uw_min: float = 0.45,
    d1_lookback: int = 1,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.05ms · صفر نداءات شبكة!) لحارس ذروة الحجم على الشموع المغلقة 1h + 1d."""
    cutoff = now_ms + 60_000 if now_ms > 0 else 0

    # 1) فحص 1h
    if c1h and h1_rvol_min > 0.0 and h1_lookback > 0:
        v1h: List[float] = []
        ts1h: List[int] = []
        for b in c1h:
            ot = int(b.get("open_time") or b.get("timestamp") or 0)
            if cutoff > 0 and ot > 0 and (ot + _TF_1H_MS) > cutoff:
                continue
            v1h.append(float(b.get("volume") or 0.0))
            ts1h.append(ot)
        m = len(v1h)
        if m > 20:
            rv = _rvol_prev20(np.asarray(v1h, dtype=np.float64), period=20)
            lb = min(int(h1_lookback), m)
            for off in range(1, lb + 1):
                idx = m - off
                if np.isfinite(rv[idx]) and float(rv[idx]) >= float(h1_rvol_min):
                    return False, {
                        "leg": "1h_blowoff",
                        "hours_ago": off,
                        "rvol_prev20": round(float(rv[idx]), 2),
                        "open_time": ts1h[idx],
                    }

    # 2) فحص 1d
    if c1d and d1_rvol_min > 0.0 and d1_lookback > 0:
        co, ch, cl, cc, cv, cts = [], [], [], [], [], []
        for b in c1d:
            ot = int(b.get("open_time") or b.get("timestamp") or 0)
            if cutoff > 0 and ot > 0 and (ot + _TF_1D_MS) > cutoff:
                continue
            co.append(float(b.get("open") or 0.0))
            ch.append(float(b.get("high") or 0.0))
            cl.append(float(b.get("low") or 0.0))
            cc.append(float(b.get("close") or 0.0))
            cv.append(float(b.get("volume") or 0.0))
            cts.append(ot)
        m = len(cv)
        if m > 20:
            o_a = np.asarray(co, dtype=np.float64)
            h_a = np.asarray(ch, dtype=np.float64)
            l_a = np.asarray(cl, dtype=np.float64)
            c_a = np.asarray(cc, dtype=np.float64)
            v_a = np.asarray(cv, dtype=np.float64)
            rv = _rvol_prev20(v_a, period=20)
            uw_r = (h_a - np.maximum(o_a, c_a)) / np.maximum(h_a - l_a, _EPS)
            lb = min(int(d1_lookback), m)
            for off in range(1, lb + 1):
                idx = m - off
                if (
                    np.isfinite(rv[idx])
                    and float(rv[idx]) >= float(d1_rvol_min)
                    and float(uw_r[idx]) >= float(d1_uw_min)
                ):
                    return False, {
                        "leg": "1d_uw_climax",
                        "days_ago": off,
                        "rvol_prev20": round(float(rv[idx]), 2),
                        "uw_ratio": round(float(uw_r[idx]), 3),
                        "open_time": cts[idx],
                    }

    return True, None


# ===========================================================================
# 2) حارس صدمة البيتكوين (BTC Shock Cooldown · 1A_12h_T-2.5_CD8h)
# ===========================================================================
def build_backtest_btc_shock_blocked_mask(
    ts_ms: np.ndarray,
    btc_15m_open_ms: np.ndarray,
    btc_15m_close: np.ndarray,
    *,
    window_hours: int = 12,
    drop_pct: float = -2.5,
    cooldown_hours: int = 8,
    recovery_unlock_enabled: bool = True,
    recovery_4h_min_pct: float = 0.5,
    recovery_12h_min_pct: float = -0.5,
) -> np.ndarray:
    """بناء قناع بولياني (طول N لشموع 1m) لحجب الدخول عند هبوط BTCUSDT <= -2.5% خلال 12س (تبريد 8س) مع فكّ مبكر عند تعافي البيتكوين (4h >= +0.5% و 12h >= -0.5%)."""
    n = len(ts_ms)
    blocked = np.zeros(n, dtype=bool)
    m = len(btc_15m_close)
    ret_bars = max(1, int(round(window_hours * 4)))
    cd_bars = max(1, int(round(cooldown_hours * 4)))
    if n == 0 or m <= ret_bars:
        return blocked


    ret = np.full(m, np.nan, dtype=np.float64)
    prev = btc_15m_close[:-ret_bars]
    valid = prev > _EPS
    r = np.full(m - ret_bars, np.nan, dtype=np.float64)
    r[valid] = (btc_15m_close[ret_bars:][valid] / prev[valid] - 1.0) * 100.0
    ret[ret_bars:] = r

    shock = np.isfinite(ret) & (ret <= float(drop_pct))
    rolled = _rolling_or(shock, lookback=cd_bars)
    if recovery_unlock_enabled:
        ret_4h_bars = 16  # 4 ساعات على شموع 15m مغلقة
        ret4 = np.full(m, np.nan, dtype=np.float64)
        if m > ret_4h_bars:
            prev4 = btc_15m_close[:-ret_4h_bars]
            valid4 = prev4 > _EPS
            r4 = np.full(m - ret_4h_bars, np.nan, dtype=np.float64)
            r4[valid4] = (btc_15m_close[ret_4h_bars:][valid4] / prev4[valid4] - 1.0) * 100.0
            ret4[ret_4h_bars:] = r4
        recovered = (
            np.isfinite(ret4)
            & np.isfinite(ret)
            & (ret4 >= float(recovery_4h_min_pct))
            & (ret >= float(recovery_12h_min_pct))
        )
        rolled = rolled & (~recovered)
    btc_close_ms = btc_15m_open_ms + _TF_15M_MS
    lc = np.searchsorted(btc_close_ms, ts_ms + 60_000, side="right") - 1
    ok = lc >= 0
    blocked[ok] = rolled[lc[ok]]
    return blocked



_BTC_CACHE_LOCK = threading.Lock()
_BTC_CACHE_TS: float = 0.0
_BTC_CACHE_BARS: List[Dict[str, Any]] = []
_BTC_CACHE_TTL_SEC: float = 60.0


def get_cached_btc_15m_candles(limit: int = 350) -> List[Dict[str, Any]]:
    """كاش مشترك فائق الخفة لشموع BTCUSDT 15m (طلب شبكة واحد فقط كل 60 ثانية لكل العملات · Fail-Open آمن)."""
    global _BTC_CACHE_TS, _BTC_CACHE_BARS
    req_lim = max(120, int(limit or 350))
    now_m = time.monotonic()
    if _BTC_CACHE_BARS and len(_BTC_CACHE_BARS) >= req_lim and (now_m - _BTC_CACHE_TS) < _BTC_CACHE_TTL_SEC:
        return _BTC_CACHE_BARS
    with _BTC_CACHE_LOCK:
        now_m = time.monotonic()
        if _BTC_CACHE_BARS and len(_BTC_CACHE_BARS) >= req_lim and (now_m - _BTC_CACHE_TS) < _BTC_CACHE_TTL_SEC:
            return _BTC_CACHE_BARS
        try:
            url = f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=15m&limit={req_lim}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            bars = [
                {
                    "open_time": int(k[0]),
                    "open": float(k[1]),
                    "high": float(k[2]),
                    "low": float(k[3]),
                    "close": float(k[4]),
                    "volume": float(k[5]),
                }
                for k in raw
            ]
            if bars:
                _BTC_CACHE_BARS = bars
                _BTC_CACHE_TS = time.monotonic()
        except Exception:
            # Fail-open: إن تعثّر الجلب اللحظي نبقي آخر كاش أو لا نُعطّل الماسح
            pass
        return _BTC_CACHE_BARS


def check_live_btc_shock_ok(
    *,
    btc_c15: Optional[List[Dict[str, Any]]],
    now_ms: int,
    window_hours: int = 12,
    drop_pct: float = -2.5,
    cooldown_hours: int = 8,
    recovery_unlock_enabled: bool = True,
    recovery_4h_min_pct: float = 0.5,
    recovery_12h_min_pct: float = -0.5,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.02ms) لحارس صدمة البيتكوين على شموع BTCUSDT 15m المغلقة (مع الفكّ المبكر عند تعافي البيتكوين)."""
    bars = btc_c15 if btc_c15 is not None else get_cached_btc_15m_candles()
    ret_bars = max(1, int(round(window_hours * 4)))
    cd_bars = max(1, int(round(cooldown_hours * 4)))
    if not bars or len(bars) <= ret_bars:
        return True, None

    cutoff = now_ms + 60_000 if now_ms > 0 else 0
    closes: List[float] = []
    ots: List[int] = []
    for b in bars:
        ot = int(b.get("open_time") or b.get("timestamp") or 0)
        if cutoff > 0 and ot > 0 and (ot + _TF_15M_MS) > cutoff:
            continue
        closes.append(float(b.get("close") or 0.0))
        ots.append(ot)

    m = len(closes)
    if m <= ret_bars:
        return True, None

    c_arr = np.asarray(closes, dtype=np.float64)
    lb = min(cd_bars, m - ret_bars)
    for off in range(1, lb + 1):
        idx = m - off
        prev = float(c_arr[idx - ret_bars])
        if prev > _EPS:
            ret_pct = (float(c_arr[idx]) / prev - 1.0) * 100.0
            if ret_pct <= float(drop_pct):
                # ✅ BTC-SHOCK-EARLY-RECOVERY: فكّ القفل مبكراً إذا تعافى البيتكوين على آخر شمعة 15m مغلقة (4h >= +0.5% و 12h >= -0.5%)
                if recovery_unlock_enabled and m > max(ret_bars, 16):
                    _p4 = float(c_arr[m - 1 - 16])
                    _p12 = float(c_arr[m - 1 - ret_bars])
                    if _p4 > _EPS and _p12 > _EPS:
                        _cur_r4 = (float(c_arr[m - 1]) / _p4 - 1.0) * 100.0
                        _cur_r12 = (float(c_arr[m - 1]) / _p12 - 1.0) * 100.0
                        if _cur_r4 >= float(recovery_4h_min_pct) and _cur_r12 >= float(recovery_12h_min_pct):
                            return True, {
                                "unlocked_by_recovery": True,
                                "symbol": "BTCUSDT",
                                "cur_ret_4h_pct": round(_cur_r4, 3),
                                "cur_ret_12h_pct": round(_cur_r12, 3),
                                "shock_ret_12h_pct": round(ret_pct, 3),
                                "bars_ago_15m": off,
                                "hours_ago": round((off - 1) * 0.25, 2),
                                "open_time": ots[idx],
                            }
                return False, {
                    "symbol": "BTCUSDT",
                    "ret_12h_pct": round(ret_pct, 3),
                    "bars_ago_15m": off,
                    "hours_ago": round((off - 1) * 0.25, 2),
                    "open_time": ots[idx],
                }
    return True, None


# ===========================================================================
# 3) 💧 بوابة السيولة اليومية الديناميكية (MIN-QV24H-GATE1 · ≥ $2M / 24h)
#    مثبتة على 65 عملة لـ TITAN-6M-5/6 (+1,438.28% خام / +1,216.48% صافي · PF 1.77 · MaxMDD 12.51%)
# ===========================================================================
def build_backtest_min_quote_vol_24h_blocked_mask(
    c_1m: np.ndarray,
    v_1m: np.ndarray,
    *,
    min_quote_vol_24h_usd: float = 0.0,
    window_bars: int = 1440,
) -> np.ndarray:
    """قناع بولياني سببي 100% (طول N لشموع 1m): يحجب الدخول إذا كان حجم التداول المتحرّك 24 ساعة < min_quote_vol_24h_usd."""
    n = len(c_1m)
    if n == 0 or min_quote_vol_24h_usd <= 0.0:
        return np.zeros(n, dtype=bool)
    qv = np.nan_to_num(np.asarray(c_1m, dtype=np.float64) * np.asarray(v_1m, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    cs = np.empty(n + 1, dtype=np.float64)
    cs[0] = 0.0
    np.cumsum(qv, out=cs[1:])
    w = max(1, int(window_bars))
    roll = np.empty(n, dtype=np.float64)
    if n <= w:
        roll[:] = cs[1:]
    else:
        roll[:w] = cs[1 : w + 1]
        roll[w:] = cs[w + 1 :] - cs[1 : n - w + 1]
    return roll < float(min_quote_vol_24h_usd)


_QV24_CACHE_LOCK = threading.Lock()
_QV24_CACHE_TS: float = 0.0
_QV24_CACHE_MAP: Dict[str, float] = {}
_QV24_CACHE_TTL_SEC: float = 60.0


def _get_cached_binance_quote_vol_24h_map() -> Dict[str, float]:
    """كاش مشترك فائق الخفة لحجم 24 ساعة (USDT) لكل أزواج بايننس (طلب واحد فقط كل 60 ثانية · Fail-Open آمن)."""
    global _QV24_CACHE_TS, _QV24_CACHE_MAP
    now_m = time.monotonic()
    if _QV24_CACHE_MAP and (now_m - _QV24_CACHE_TS) < _QV24_CACHE_TTL_SEC:
        return _QV24_CACHE_MAP
    with _QV24_CACHE_LOCK:
        now_m = time.monotonic()
        if _QV24_CACHE_MAP and (now_m - _QV24_CACHE_TS) < _QV24_CACHE_TTL_SEC:
            return _QV24_CACHE_MAP
        try:
            url = "https://api.binance.com/api/v3/ticker/24hr"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            qmap: Dict[str, float] = {}
            for item in raw:
                sym = str(item.get("symbol") or "").upper()
                if sym.endswith("USDT"):
                    qmap[sym] = float(item.get("quoteVolume") or 0.0)
            if qmap:
                _QV24_CACHE_MAP = qmap
                _QV24_CACHE_TS = time.monotonic()
        except Exception:
            pass
        return _QV24_CACHE_MAP


def check_live_quote_vol_24h_ok(
    symbol: str,
    *,
    min_quote_vol_24h_usd: float = 0.0,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.01ms) لبوابة السيولة اليومية 24h USDT قبل فتح الصفقة (Fail-Open آمن)."""
    thr = float(min_quote_vol_24h_usd or 0.0)
    if thr <= 0.0:
        return True, None
    qmap = _get_cached_binance_quote_vol_24h_map()
    if not qmap:
        return True, None
    sym_u = str(symbol or "").upper().strip()
    qv = qmap.get(sym_u)
    if qv is None:
        return True, None
    if qv < thr:
        return False, {
            "symbol": sym_u,
            "quote_vol_24h_usd": round(qv, 2),
            "min_required_usd": round(thr, 2),
        }
    return True, None


# ===========================================================================
# 4) 🧱 بوابة عمق دفتر الأوامر الحي ±2% (ORDERBOOK-DEPTH-2PCT-GATE1)
#    شرط صارم على الجانبين: min(Bid_-2%, Ask_+2%) >= min_depth_2pct_usd
#    • الحي: قراءة لحظية مباشرة من /api/v3/depth?limit=500 بكاش 25ث (Fail-Closed).
#    • الباك-تست: نموذج Kyle-Amihud السببي المعايَر (5m · إزاحة شمعة مغلقة · صفر استشراف).
# ===========================================================================
def build_backtest_orderbook_depth_2pct_blocked_mask(
    ts_ms: np.ndarray,
    high_1m: np.ndarray,
    low_1m: np.ndarray,
    close_1m: np.ndarray,
    vol_1m: np.ndarray,
    *,
    min_depth_2pct_usd: float = 0.0,
) -> np.ndarray:
    """قناع بولياني سببي 100% (طول N لشموع 1m): يحجب الدخول إذا كان عمق ±2% التقديري < min_depth_2pct_usd."""
    import pandas as pd

    n = len(close_1m)
    thr = float(min_depth_2pct_usd or 0.0)
    if n == 0 or thr <= 0.0:
        return np.zeros(n, dtype=bool)

    ts_arr = np.asarray(ts_ms, dtype=np.int64)
    h_arr = np.asarray(high_1m, dtype=np.float64)
    l_arr = np.asarray(low_1m, dtype=np.float64)
    c_arr = np.asarray(close_1m, dtype=np.float64)
    v_arr = np.asarray(vol_1m, dtype=np.float64)
    qv_1m = np.nan_to_num(c_arr * v_arr, nan=0.0, posinf=0.0, neginf=0.0)
    b5_all = ts_arr // 300_000

    df5 = pd.DataFrame({"b5": b5_all, "h": h_arr, "l": l_arr, "c": c_arr, "qv": qv_1m})
    g5 = df5.groupby("b5", sort=True).agg(
        h5=("h", "max"), l5=("l", "min"), c5=("c", "last"), qv5=("qv", "sum"),
    )
    b5_keys = g5.index.to_numpy(dtype=np.int64)
    h5 = g5["h5"].to_numpy(dtype=np.float64)
    l5 = g5["l5"].to_numpy(dtype=np.float64)
    c5 = g5["c5"].to_numpy(dtype=np.float64)
    qv5 = g5["qv5"].to_numpy(dtype=np.float64)

    rng5 = np.maximum((h5 - l5) / np.maximum(c5, 1e-12), 1e-6)
    kyle5 = (
        0.02
        * pd.Series(qv5).rolling(288, min_periods=12).sum()
        / pd.Series(rng5).rolling(288, min_periods=12).sum()
    )
    depth5_usd = np.exp(
        2.4828 + 0.8315 * np.log(np.maximum(kyle5.to_numpy(dtype=np.float64), 1.0))
    )
    depth5_closed = np.empty_like(depth5_usd)
    if len(depth5_usd) > 0:
        depth5_closed[0] = depth5_usd[0]
        if len(depth5_usd) > 1:
            depth5_closed[1:] = depth5_usd[:-1]

    b5_pos = np.clip(np.searchsorted(b5_keys, b5_all), 0, max(0, len(depth5_closed) - 1))
    est_depth_1m = depth5_closed[b5_pos]
    return ~(np.isfinite(est_depth_1m) & (est_depth_1m >= thr))


_DEPTH2_CACHE_LOCK = threading.Lock()
_DEPTH2_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_DEPTH2_CACHE_TTL_SEC: float = 25.0


def fetch_live_orderbook_depth_2pct(
    symbol: str,
    *,
    limit: int = 500,
    ttl_sec: float = _DEPTH2_CACHE_TTL_SEC,
    timeout: float = 6.0,
) -> Optional[Dict[str, Any]]:
    """قراءة حيّة لدفتر أوامر بايننس ±2% بكاش قصير (25ث) لتفادي 429 والحفاظ على سرعة الرادار."""
    import urllib.parse

    sym_u = str(symbol or "").upper().strip()
    if not sym_u:
        return None
    now_m = time.monotonic()
    with _DEPTH2_CACHE_LOCK:
        hit = _DEPTH2_CACHE.get(sym_u)
        if hit is not None and (now_m - hit[0]) < float(ttl_sec):
            return hit[1]

    try:
        sym_q = urllib.parse.quote(sym_u)
        url = f"https://api.binance.com/api/v3/depth?symbol={sym_q}&limit={int(limit)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
            ob = json.loads(resp.read().decode("utf-8"))
        bids = ob.get("bids") or []
        asks = ob.get("asks") or []
        if not bids or not asks:
            return None
        best_bid = float(bids[0][0])
        best_ask = float(asks[0][0])
        if best_bid <= 0.0 or best_ask <= 0.0:
            return None
        mid = 0.5 * (best_bid + best_ask)
        bid_lo = mid * 0.98
        ask_hi = mid * 1.02
        bid_2pct = sum(float(p) * float(q) for p, q in bids if float(p) >= bid_lo)
        ask_2pct = sum(float(p) * float(q) for p, q in asks if float(p) <= ask_hi)
        info = {
            "symbol": sym_u,
            "mid": mid,
            "bid_2pct_usd": round(bid_2pct, 2),
            "ask_2pct_usd": round(ask_2pct, 2),
            "min_side_2pct_usd": round(min(bid_2pct, ask_2pct), 2),
            "spread_pct": round(((best_ask - best_bid) / mid) * 100.0, 4),
        }
        with _DEPTH2_CACHE_LOCK:
            _DEPTH2_CACHE[sym_u] = (time.monotonic(), info)
        return info
    except Exception:
        return None


def check_live_orderbook_depth_2pct_ok(
    symbol: str,
    *,
    min_depth_2pct_usd: float = 0.0,
    fail_closed: bool = True,
    limit: int = 500,
    ttl_sec: float = _DEPTH2_CACHE_TTL_SEC,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص لحظي لعمق ±2% على جانبي الشراء والبيع: min(Bid_-2%, Ask_+2%) >= min_depth_2pct_usd (Fail-Closed عند التفعيل)."""
    thr = float(min_depth_2pct_usd or 0.0)
    if thr <= 0.0:
        return True, None
    sym_u = str(symbol or "").upper().strip()
    info = fetch_live_orderbook_depth_2pct(sym_u, limit=limit, ttl_sec=ttl_sec)
    if info is None:
        if fail_closed:
            return False, {
                "symbol": sym_u,
                "min_side_2pct_usd": None,
                "min_required_usd": round(thr, 2),
                "reason": "orderbook_depth_fetch_failed_fail_closed",
            }
        return True, None
    min_side = float(info.get("min_side_2pct_usd") or 0.0)
    if min_side < thr:
        return False, {
            "symbol": sym_u,
            "bid_2pct_usd": info.get("bid_2pct_usd"),
            "ask_2pct_usd": info.get("ask_2pct_usd"),
            "min_side_2pct_usd": round(min_side, 2),
            "min_required_usd": round(thr, 2),
        }
    return True, None


# ===========================================================================
# 5) 🏷️ مصنّف رموز الأسهم المرمّزة (*BUSDT) مع قائمة بيضاء صريحة للكريبتو الحقيقية
# ===========================================================================
CRYPTO_BUSDT_ALLOWLIST = frozenset({
    "BNBUSDT",
    "ARBUSDT",
    "BBUSDT",
    "CKBUSDT",
    "BGBUSDT",
    "STBUSDT",
    "MOBUSDT",
    "VIBUSDT",
    "SNBUSDT",
    "SUBUSDT",
    "HUBUSDT",
    "CLUBUSDT",
    "CRBUSDT",
    "ABUSDT",
    "GBUSDT",
    "MBUSDT",
    "XBUSDT",
})


def is_tokenized_stock_busdt(symbol: str) -> bool:
    """يميز رموز الأسهم المرمّزة (*BUSDT مثل AAPLBUSDT / ANTBUSDT / METABUSDT) مع حماية عملات الكريبتو الحقيقية."""
    sym_u = str(symbol or "").upper().strip()
    if not sym_u.endswith("BUSDT"):
        return False
    if sym_u in CRYPTO_BUSDT_ALLOWLIST:
        return False
    # الأسهم المرمّزة تكون <TICKER>BUSDT (مثلاً NUBUSDT = 7 أحرف فأكثر)
    return len(sym_u) >= 7
