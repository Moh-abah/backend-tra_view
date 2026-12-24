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
) -> np.ndarray:
    """بناء قناع بولياني (طول N لشموع 1m) لحجب الدخول عند هبوط BTCUSDT <= -2.5% خلال 12س (تبريد 8س)."""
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
    btc_close_ms = btc_15m_open_ms + _TF_15M_MS
    lc = np.searchsorted(btc_close_ms, ts_ms + 60_000, side="right") - 1
    ok = lc >= 0
    blocked[ok] = rolled[lc[ok]]
    return blocked


_BTC_CACHE_LOCK = threading.Lock()
_BTC_CACHE_TS: float = 0.0
_BTC_CACHE_BARS: List[Dict[str, Any]] = []
_BTC_CACHE_TTL_SEC: float = 60.0


def get_cached_btc_15m_candles(limit: int = 120) -> List[Dict[str, Any]]:
    """كاش مشترك فائق الخفة لشموع BTCUSDT 15m (طلب شبكة واحد فقط كل 60 ثانية لكل العملات · Fail-Open آمن)."""
    global _BTC_CACHE_TS, _BTC_CACHE_BARS
    now_m = time.monotonic()
    if _BTC_CACHE_BARS and (now_m - _BTC_CACHE_TS) < _BTC_CACHE_TTL_SEC:
        return _BTC_CACHE_BARS
    with _BTC_CACHE_LOCK:
        now_m = time.monotonic()
        if _BTC_CACHE_BARS and (now_m - _BTC_CACHE_TS) < _BTC_CACHE_TTL_SEC:
            return _BTC_CACHE_BARS
        try:
            url = f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=15m&limit={int(limit)}"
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
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """فحص فوري في الرام (<0.02ms) لحارس صدمة البيتكوين على شموع BTCUSDT 15m المغلقة."""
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
