# =============================================================================
# ✅ الجولة 10 — Overlays Router: مؤشرات البنية السعرية (ZigZag / Fib / Trendline)
# =============================================================================
# mounted at /api/v1/overlays  (see app/main.py)
#
# النقاط:
#   GET  /compute  — يحسب المؤشرات على شموع السوق (يجلبهن DataService بنفس
#                    مسار الاستراتيجيات) — للشارت الحي.
#   POST /compute  — يحسب على شموع معطاة في الجسم (يستعمله chart-data
#                    داخلياً وأي عميل لديه شموع جاهزة).
#   GET  /health   — فحص حي بسيط.
#
# الكاش: TTL 30 ثانية لكل مفتاح (market|symbol|tf|days|limit|types|params)
# بحد 32 مدخلاً — الطلبات المتتالية خلالات صفرية الكلفة، والحساب نفسه ~80ms
# لـ5000 شمعة (مثبت بالقياس).
#
# ✅ الجولة 12 — POST /compute يقبل أيضاً صيغة الواجهة الحرفية
#    {"symbol","timeframe","days","overlays"} بلا شموع فيُجلب من المزود،
#    ويقبل "overlays" كمرادف لـ "types".
# ✅ الجولة 13 (بند 3-ب) — رفع المستويات الفعلية + out_of_range إلى summary.
# ✅ الجولة 19 — معاملات زقزاق TV الكلاسيكي لرسم zzfib على الشارت الحي
#    (zz_mode/zz_depth/zz_deviation/zz_backstep) مطابقة للبريسِت الحي ZLF.
# ✅ الجولة 28 — تمرير الحجم (volume) مع الشموع في كل مسارات جلب الشموع
#    (GET /compute + POST /compute بصيغة الواجهة): بدون الحجم لا يُبنى المرجع R
#    ولا تُصنَّف حالات S1/S2/S3 في zzfib / zzfib_e2e — هذا كان الجذر المُثبت
#    لعدم ظهور إشارات E2E الحية على الشارت الحي. NaN/غياب العمود → None بأمان.
# =============================================================================

import hashlib
import json
import logging
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.services.data_service import DataService
from app.services.indicators.overlays import OVERLAY_TYPES, compute_overlays
from app.utils.dataframe_utils import ensure_datetime_index

logger = logging.getLogger(__name__)

router = APIRouter(tags=["overlays"])

# ---------------------------------------------------------------------------
# كاش TTL صغير
# ---------------------------------------------------------------------------
_OVL_CACHE_MAX = 32
_OVL_TTL_SECONDS = 30.0
_ovl_cache: "OrderedDict[str, tuple[float, Dict[str, Any]]]" = OrderedDict()


def _ovl_cache_get(key: str) -> Optional[Dict[str, Any]]:
    entry = _ovl_cache.get(key)
    if entry is None:
        return None
    ts, payload = entry
    if (time.monotonic() - ts) > _OVL_TTL_SECONDS:
        _ovl_cache.pop(key, None)
        return None
    _ovl_cache.move_to_end(key)
    return payload


def _ovl_cache_put(key: str, value: Dict[str, Any]) -> None:
    _ovl_cache[key] = (time.monotonic(), value)
    _ovl_cache.move_to_end(key)
    while len(_ovl_cache) > _OVL_CACHE_MAX:
        _ovl_cache.popitem(last=False)


# ---------------------------------------------------------------------------
# أدوات مساعدة
# ---------------------------------------------------------------------------
_MARKET_MAP = {"stock": "stocks", "stocks": "stocks", "crypto": "crypto", "binance": "crypto"}


def _volume_series_from_dataframe(dataframe) -> List[Any]:
    """✅ ROUND28 — استخراج عمود الحجم من الداتافريم بأمان (لأجل محركات السيولة).

    الخلفية (الجذر المُثبت): GET /compute كان يبني شموع {time,open,high,low,close}
    **بدون volume** — فيتعذّر على zzfib/zzfib_e2e بناء المرجع R (يشترط حجم الشموع)
    فيعود ref=null وsignals=[] على الشارت الحي — بينما الباك تست سليم لأن مساره
    يمرر الحجم. هذه الدالة تعيد قائمة طولها = عدد الصفوف، كل عنصر float أو None،
    بأي من الأسماء الشائعة (volume/Volume/vol/Vol/v) وبلا استثناءات عند غياب العمود.
    """
    try:
        cols = {str(c).lower(): c for c in dataframe.columns}
    except Exception:
        return [None] * len(dataframe)
    vcol = cols.get("volume") or cols.get("vol") or cols.get("v")
    if vcol is None:
        return [None] * len(dataframe)
    out: List[Any] = []
    try:
        import math
        for v in dataframe[vcol].tolist():
            try:
                fv = float(v)
                out.append(None if (fv is None or math.isnan(fv) or math.isinf(fv)) else fv)
            except (TypeError, ValueError):
                out.append(None)
    except Exception:
        return [None] * len(dataframe)
    return out


# ✅ R76 (B-1) — فريمات الثواني مواطنة من الدرجة الأولى:
# 1s أصلي من Binance现货 klines · 5s/15s/30s تجميع صاعد حقيقي من 1s
# (binance_provider.get_historicalcandl). سقف أيام لكل فريم ثواني يحمي
# الخادم من نوافذ مستحيلة (1s×365 يوماً = 31.5 مليون شمعة) — القصّ يُعلن
# في summary.days_effective/summary.days_capped بلا صمت.
# ✅ R76 (B-1) + FREEZE-FIX1 (2026-12-29): سقف أيام وشموع للفريمات اللحظية في شارت الـ overlays
# يمنع جلب وتحويل 1,064,121 شمعة (1m×730 يوم) عبر iterrows على حلقة أحداث Uvicorn.
_SECONDS_DAYS_CAP: Dict[str, int] = {
    "1s": 1, "5s": 3, "15s": 8, "30s": 15,
    "1m": 10, "3m": 25, "5m": 45, "15m": 120, "30m": 240,
}
_OVERLAY_DEFAULT_MAX_BARS: Dict[str, int] = {
    "1s": 6000, "5s": 8000, "15s": 10000, "30s": 10000,
    "1m": 10000, "3m": 12000, "5m": 14000, "15m": 18000, "30m": 20000,
}


def _df_to_overlay_candles_sync(dataframe, max_bars: int) -> Tuple[List[Dict[str, Any]], bool]:
    """✅ FREEZE-FIX1: تحويل متّجه فائق السرعة (.tolist بدل iterrows — أسرع ~80×) داخل خيط منفصل."""
    df_w = ensure_datetime_index(dataframe)
    if max_bars > 0 and len(df_w) > max_bars:
        df_w = df_w.tail(int(max_bars))
    vols = _volume_series_from_dataframe(df_w)
    import pandas as _pd
    if isinstance(df_w.index, _pd.DatetimeIndex):
        _idx_utc = df_w.index.tz_convert("UTC").tz_localize(None) if df_w.index.tz is not None else df_w.index
        ts_list = ((_idx_utc - _pd.Timestamp("1970-01-01")) // _pd.Timedelta("1ms")).tolist()
    else:
        ts_list = [int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(t) for t in df_w.index]
    opens = df_w["open"].astype(float).tolist()
    highs = df_w["high"].astype(float).tolist()
    lows = df_w["low"].astype(float).tolist()
    closes = df_w["close"].astype(float).tolist()
    nv = len(vols)
    candles = [
        {
            "time": ts_list[i],
            "open": opens[i],
            "high": highs[i],
            "low": lows[i],
            "close": closes[i],
            "volume": vols[i] if i < nv else None,
        }
        for i in range(len(ts_list))
    ]
    return candles, any(v is not None for v in vols)


def _cap_days_for_timeframe(timeframe: str, days: int) -> Tuple[int, bool]:
    """قيد أيام الجلب لفريمات الثواني — (الأيام الفعلية, هل قُصّ؟)."""
    cap = _SECONDS_DAYS_CAP.get(str(timeframe).strip())
    if cap is not None and int(days) > cap:
        return cap, True
    return int(days), False


def _parse_types(types: Optional[str]) -> List[str]:
    """'zigzag,fib,trendline' → قائمة نظيفة. فارغ/الكل → الثلاثة."""
    # ✅ ROUND29 — لف دفاعي str() (نفس نسخة الاستعادة المرجعية)
    if not types or not str(types).strip() or str(types).strip().lower() in ("all", "*"):
        return list(OVERLAY_TYPES)
    wanted = [t.strip().lower() for t in str(types).split(",") if t.strip()]
    unknown = [t for t in wanted if t not in OVERLAY_TYPES]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"أنواع مؤشرات غير معروفة: {unknown}. المسموح: {list(OVERLAY_TYPES)}",
        )
    return wanted


def _build_params(
    zz_length: int,
    zz_extend: bool,
    fib_depth: int,
    fib_dev: float,
    fib_ret: float,
    fib_levels: Optional[str],
    tl_period: int,
    tl_pairs: int,
    zz_mode: str = "tradingview",
    zz_depth: int = 12,
    zz_deviation: float = 20.0,
    zz_backstep: int = 3,
    # ✅ ROUND31 — نافذة مرجع السيولة R: كانت تسقط على افتراض الخدمة (20)
    # بينما محرك البث الحي والبريسِت يعملان 240 منذ j21-v2 — فكان مرجع R
    # في طبقة الرسم مختلفاً عن مرجع محرك القرار (تشخيص ROUND31 الجذر 2).
    zz_liq_lookback: int = 240,
) -> Dict[str, Dict[str, Any]]:
    params: Dict[str, Dict[str, Any]] = {
        "zigzag": {"length": zz_length, "extend": zz_extend},
        "fib": {"depth": fib_depth, "dev_threshold": fib_dev, "retracement": fib_ret},
        "trendline": {"period": tl_period, "max_pairs": tl_pairs},
        # ✅ ROUND19: رسم zzfib على الشارت الحي بوضع زقزاق TV الكلاسيكي —
        # نفس معاملات البريسِت الحي (ZLF) حتى يطابق الرسم المرسوم الإشارات
        # والأطراف المرسومة على TradingView (طلب صاحب القرار).
        # ✅ ROUND31: إضافة liq_lookback=240 (البطل j21-v2) لاتساق مرجع R.
        "zzfib": {"mode": zz_mode, "depth": zz_depth,
                  "deviation": zz_deviation, "backstep": zz_backstep,
                  "liq_lookback": max(1, int(zz_liq_lookback))},
    }
    if fib_levels:
        raw = [x.strip() for x in str(fib_levels).split(",") if x.strip()]
        try:
            ratios = [float(x) for x in raw]
        except ValueError:
            raise HTTPException(status_code=400, detail="fib_levels يجب أن تكون أرقاماً مفصولة بفواصل مثل: 0,0.382,0.618,1")
        params["fib"]["level_ratios"] = ratios
    return params


def _apply_zzfib_defaults(params: Optional[Dict[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """✅ ROUND31 — حقن افتراضيات البطل لـ zzfib في المفاتيح الغائبة فقط.

    تُطبّق على مسارات POST (حمولات الواجهة) حتى لا تسقط أي نداء zzfib على
    افتراضات الخدمة (luxalgo + liq_lookback=20) المختلفة عن محرك البث الحي
    (tradingview + liq_lookback=240). المفاتيح الصريحة من العميل تفوز دائماً.
    zzfib_e2e خارج هذا كلياً (luxalgo مواصفته التعاقدية).
    """
    p = dict(params or {})
    zf = dict(p.get("zzfib") or {})
    zf.setdefault("mode", "tradingview")
    zf.setdefault("depth", 12)
    zf.setdefault("deviation", 20.0)
    zf.setdefault("backstep", 3)
    zf.setdefault("liq_lookback", 240)
    p["zzfib"] = zf
    return p


def _validate_symbol(symbol: str, timeframe: str) -> None:
    # نفس تحقق الجولة 9 في strategies1 — رسائل عربية واضحة بدل 500 صامت
    if not symbol or not str(symbol).strip() or str(symbol).strip().lower() == "undefined":
        raise HTTPException(status_code=400, detail="معامل symbol مفقود أو غير مضبوط (وصلت القيمة الحرفية 'undefined' من الواجهة؟)")
    if not timeframe or not str(timeframe).strip() or str(timeframe).strip().lower() == "undefined":
        raise HTTPException(status_code=400, detail="معامل timeframe مفقود أو غير مضبوط")


def _overlay_levels_summary(result: Dict[str, Any], wanted_types: List[str]) -> Dict[str, Any]:
    """✅ الجولة 13 (بند 3-ب): رفع المستويات الفعلية المستخدمة + out_of_range
    إلى summary ليتحقق الواجهة آلياً (تحصين — ليس عيباً)."""
    extra: Dict[str, Any] = {}
    ovl = result.get("overlays") if isinstance(result, dict) else None
    if not isinstance(ovl, dict):
        return extra
    if "zzfib" in wanted_types and isinstance(ovl.get("zzfib"), dict):
        zzf = ovl["zzfib"]
        extra["zzfib_levels"] = (zzf.get("params") or {}).get("levels")
        extra["zzfib_out_of_range"] = zzf.get("out_of_range")
    if "fib" in wanted_types and isinstance(ovl.get("fib"), dict):
        fb = ovl["fib"]
        extra["fib_levels"] = fb.get("levels") if fb.get("levels") is not None else (fb.get("current") or {}).get("levels")
        extra["fib_out_of_range"] = fb.get("out_of_range")
    return extra


# ✅ LIVE-CHART-LMR-WARMUP3: كاش قصير الأمد لإحماء الفريمات الأعلى (3D/1D: 120s · 4h/1h: 60s)
# يمنع إعادة جلب 180 يوماً من بايننس/القاعدة عند استطلاع الشارت المركزي المتكرر ويخفض الـ CPU
_LMR_WARMUP_CACHE: Dict[tuple, tuple] = {}
_LMR_WARMUP_CACHE_MAX = 200


async def _compute_overlays_with_lmr_warmup(
    candles: List[Dict[str, Any]],
    wanted_types: List[str],
    params: Dict[str, Any],
    *,
    symbol: Optional[str] = None,
    market: str = "crypto",
    db: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    """✅ LIVE-CHART-LMR-WARMUP1/2/3: عند طلب lmr_gates على الشارت المركزي الحي (مثل 1m)،
    يجلب إحماء الفريمات الأعلى (3D / 1D / 4h / 1h) مع كاش قصير الأمد، ويضخه عبر
    set_lmr_htf_context + حقن محاور زقزاق RSI-HOLD-ZZ1 تلقائياً بأمان خيطي داخل try/finally."""
    import asyncio as _aio

    htf_ctx: Dict[str, List[Dict[str, Any]]] = {}
    if "lmr_gates" in wanted_types and symbol and str(symbol).strip() and db is not None:
        _sym = str(symbol).strip().upper()
        _ds = DataService(db)
        _norm_mkt = _MARKET_MAP.get(str(market or "crypto").lower(), str(market or "crypto"))
        # ✅ LIVE-CHART-LMR-WARMUP2: حساب مدى التمرير للشمال ديناميكياً من أقدم شمعة في candles
        # حتى يغطي إحماء 3D/1D/4h/1h كامل التاريخ السابق مهما مرّر المستخدم يساراً!
        _span_days = 0
        try:
            if candles:
                _t0 = float(candles[0].get("time") or 0)
                if _t0 > 0:
                    _t0_sec = _t0 / 1000.0 if _t0 > 1e11 else _t0
                    _age_days = int(max(0.0, (time.time() - _t0_sec) / 86400.0)) + 2
                    _span_days = min(365, _age_days)
        except Exception:  # noqa: BLE001
            _span_days = 0
        _days_1w = min(1095, max(730, _span_days + 365))
        _days_3d_1d = min(730, max(180, _span_days + 180))
        _days_4h_1h = min(365, max(30, _span_days + 30))
        _days_15m = min(60, max(10, _span_days + 5))
        _now_mono = time.monotonic()

        for _lbl, _tf, _days, _ttl in (
            ("1W", "1w", _days_1w, 300.0),
            ("3D", "3d", _days_3d_1d, 120.0),
            ("1D", "1d", _days_3d_1d, 120.0),
            ("240", "4h", _days_4h_1h, 60.0),
            ("60", "1h", _days_4h_1h, 60.0),
            ("15m", "15m", _days_15m, 60.0),
        ):
            _ck = (_sym, _norm_mkt, _tf, _days)
            _hit = _LMR_WARMUP_CACHE.get(_ck)
            if _hit is not None and (_now_mono - _hit[0]) < _ttl:
                htf_ctx[_lbl] = _hit[1]
                continue
            try:
                _df = await _ds.get_historical(
                    symbol=_sym, timeframe=_tf, market=_norm_mkt, days=_days,
                )
                if _df is not None and not _df.empty:
                    _df = ensure_datetime_index(_df)
                    _rows = [
                        {
                            "time": int(ts.timestamp() * 1000) if hasattr(ts, "timestamp") else int(ts),
                            "open": float(r["open"]),
                            "high": float(r["high"]),
                            "low": float(r["low"]),
                            "close": float(r["close"]),
                            "volume": float(r["volume"]) if "volume" in r and r["volume"] is not None else 0.0,
                        }
                        for ts, r in _df.iterrows()
                    ]
                    htf_ctx[_lbl] = _rows
                    if len(_LMR_WARMUP_CACHE) >= _LMR_WARMUP_CACHE_MAX:
                        _LMR_WARMUP_CACHE.pop(next(iter(_LMR_WARMUP_CACHE)), None)
                    _LMR_WARMUP_CACHE[_ck] = (_now_mono, _rows)
            except Exception:  # noqa: BLE001
                logger.warning("overlays: فشل إحماء %s للرمز %s (يتابع)", _tf, _sym)

    # ✅ RSI-HOLD-ZZ-15M1: عند تفعيل rsi_cross_hold_until_zz_pivot على الشارت المركزي الحي (مثل 1m)،
    # نجلب شموع فريم الزقزاق الهيكلي (افتراضياً 15m طول 100 — قابل للتخصيص عبر zzfib.structure_resolution
    # أو lmr_gates.zz_hold_timeframe وzzfib.length) ونحسب محاورها المؤكدة ثم نُسقط أوقاتها بدقة على
    # فهارس candles (bisect_left) فتتطابق منطقة الإمساك الصفراء 100% مع الرادار والباك-تست #10002545!
    _lmr_p = params.get("lmr_gates") if isinstance(params.get("lmr_gates"), dict) else {}
    _zzf_p = params.get("zzfib") if isinstance(params.get("zzfib"), dict) else {}
    _hold_enabled = (
        "lmr_gates" in wanted_types
        and bool(_lmr_p.get("rsi_cross_hold_until_zz_pivot"))
    )
    _need_ll_15m = "zzfib" in wanted_types
    _zz_tf_raw = str(_zzf_p.get("structure_resolution") or _lmr_p.get("zz_hold_timeframe") or "15m").strip()
    _zz_tf_map = {"15": "15m", "15m": "15m", "60": "1h", "1h": "1h", "240": "4h", "4h": "4h", "1d": "1d", "1D": "1d", "5": "5m", "5m": "5m", "1": "1m", "1m": "1m"}
    _zz_tf = _zz_tf_map.get(_zz_tf_raw, "15m")
    try:
        _zz_len = max(2, int(_zzf_p.get("length") or 100))
    except (TypeError, ValueError):
        _zz_len = 100

    _zz_htf_candles: Optional[List[Dict[str, Any]]] = None
    if (_hold_enabled or _need_ll_15m) and symbol and str(symbol).strip() and db is not None:
        _sym_z = str(symbol).strip().upper()
        _norm_mkt_z = _MARKET_MAP.get(str(market or "crypto").lower(), str(market or "crypto"))
        _days_zz = min(90, max(55, (_span_days if "lmr_gates" in wanted_types else 0) + 45))
        _ck_z = (_sym_z, _norm_mkt_z, _zz_tf, _days_zz)
        _now_z = time.monotonic()
        _hit_z = _LMR_WARMUP_CACHE.get(_ck_z)
        if _hit_z is not None and (_now_z - _hit_z[0]) < 60.0:
            _zz_htf_candles = _hit_z[1]
        else:
            try:
                _ds_z = DataService(db)
                _df_z = await _ds_z.get_historical(
                    symbol=_sym_z, timeframe=_zz_tf, market=_norm_mkt_z, days=_days_zz,
                )
                if _df_z is not None and not _df_z.empty:
                    _df_z = ensure_datetime_index(_df_z)
                    _zz_htf_candles = [
                        {
                            "time": int(ts.timestamp() * 1000) if hasattr(ts, "timestamp") else int(ts),
                            "open": float(r["open"]),
                            "high": float(r["high"]),
                            "low": float(r["low"]),
                            "close": float(r["close"]),
                            "volume": float(r["volume"]) if "volume" in r and r["volume"] is not None else 0.0,
                        }
                        for ts, r in _df_z.iterrows()
                    ]
                    if len(_LMR_WARMUP_CACHE) >= _LMR_WARMUP_CACHE_MAX:
                        _LMR_WARMUP_CACHE.pop(next(iter(_LMR_WARMUP_CACHE)), None)
                    _LMR_WARMUP_CACHE[_ck_z] = (_now_z, _zz_htf_candles)
            except Exception:  # noqa: BLE001
                logger.warning("overlays: فشل جلب %s لإمساك RSI-HOLD-ZZ1 للرمز %s", _zz_tf, _sym_z)

    # ✅ MACD-MATRIX-MTF1: إحماء تلقائي للفريمات العليا (1h/4h/1D/3D/1W/1M) عند طلب macd_matrix_mtf
    if "macd_matrix_mtf" in wanted_types and symbol and str(symbol).strip() and db is not None:
        _mm_p = params.setdefault("macd_matrix_mtf", {})
        if not _mm_p.get("htf_contexts"):
            _mm_ctx: Dict[str, Any] = {}
            _lbl_map = {"60": "1h", "240": "4h", "1D": "1D", "3D": "3D"}
            for _lk, _tk in _lbl_map.items():
                if htf_ctx.get(_lk):
                    _mm_ctx[_tk] = htf_ctx[_lk]
            _sym_m = str(symbol).strip().upper()
            _norm_mkt_m = _MARKET_MAP.get(str(market or "crypto").lower(), str(market or "crypto"))
            _now_m = time.monotonic()
            for _tf_m, _days_m in (("1h", 30), ("4h", 90), ("1d", 180), ("3d", 365), ("1w", 730), ("1M", 1800)):
                _k_norm = "1D" if _tf_m == "1d" else ("3D" if _tf_m == "3d" else ("1W" if _tf_m == "1w" else _tf_m))
                if _k_norm in _mm_ctx:
                    continue
                _ck_m = (_sym_m, _norm_mkt_m, _tf_m, _days_m)
                _hit_m = _LMR_WARMUP_CACHE.get(_ck_m)
                if _hit_m is not None and (_now_m - _hit_m[0]) < 60.0:
                    _mm_ctx[_k_norm] = _hit_m[1]
                    continue
                try:
                    _ds_m = DataService(db)
                    _df_m = await _ds_m.get_historical(
                        symbol=_sym_m, timeframe=_tf_m, market=_norm_mkt_m, days=_days_m,
                    )
                    if _df_m is not None and not _df_m.empty:
                        _df_m = ensure_datetime_index(_df_m)
                        _bars_m = [
                            {
                                "time": int(ts.timestamp() * 1000) if hasattr(ts, "timestamp") else int(ts),
                                "open": float(r["open"]),
                                "high": float(r["high"]),
                                "low": float(r["low"]),
                                "close": float(r["close"]),
                                "volume": float(r["volume"]) if "volume" in r and r["volume"] is not None else 0.0,
                            }
                            for ts, r in _df_m.iterrows()
                        ]
                        if len(_LMR_WARMUP_CACHE) >= _LMR_WARMUP_CACHE_MAX:
                            _LMR_WARMUP_CACHE.pop(next(iter(_LMR_WARMUP_CACHE)), None)
                        _LMR_WARMUP_CACHE[_ck_m] = (_now_m, _bars_m)
                        _mm_ctx[_k_norm] = _bars_m
                except Exception:  # noqa: BLE001
                    logger.warning("overlays: فشل إحماء %s لـ macd_matrix_mtf للرمز %s", _tf_m, _sym_m)
            if _mm_ctx:
                _mm_p["htf_contexts"] = _mm_ctx

    def _run_sync() -> Dict[str, Any]:
        if not htf_ctx and not _hold_enabled and not (_need_ll_15m and _zz_htf_candles):
            return compute_overlays(candles, types=wanted_types, params=params)
        from bisect import bisect_left, bisect_right
        from app.services.indicators.overlays_lmr_gates import (
            clear_lmr_htf_context,
            clear_lmr_zz_pivot_context,
            set_lmr_htf_context,
            set_lmr_zz_pivot_context,
        )
        from app.services.radar_gates import _LMR_CTX_LOCK

        _zz_bars: Optional[List[int]] = None
        _zz_src_lbl = f"zzfib_{_zz_tf}_len{_zz_len}"
        _c_times_ms: List[int] = []
        if candles:
            for _cd in candles:
                _tv = int(_cd.get("time") or 0)
                _c_times_ms.append(_tv * 1000 if 0 < _tv < 10**11 else _tv)

        if _hold_enabled and candles:
            if _zz_htf_candles:
                try:
                    _zz_res = compute_overlays(
                        _zz_htf_candles,
                        types=["zzfib"],
                        params={"zzfib": {"length": _zz_len, "mode": str(_zzf_p.get("mode") or "luxalgo")}},
                    )
                    _zz_ov = (_zz_res.get("overlays") or {}).get("zzfib") or {}
                    _zz_pivs = _zz_ov.get("pivots") or _zz_ov.get("legs") or []
                    _mapped: List[int] = []
                    _n_z = len(_zz_htf_candles)
                    _n_c = len(_c_times_ms)
                    for _p in _zz_pivs:
                        if not isinstance(_p, dict) or _p.get("confirmed_at_bar") is None:
                            continue
                        _cb = int(_p["confirmed_at_bar"])
                        if 0 <= _cb < _n_z:
                            _t_conf = int(_zz_htf_candles[_cb]["time"])
                            if _n_c > 0 and _c_times_ms[0] <= _t_conf <= _c_times_ms[-1]:
                                _idx = bisect_left(_c_times_ms, _t_conf)
                                if 0 <= _idx < _n_c:
                                    _mapped.append(_idx)
                    _zz_bars = sorted(set(_mapped))
                except Exception:  # noqa: BLE001
                    _zz_bars = []
            elif not any(t in wanted_types for t in ("zzfib", "zigzag", "zlf_e2e_trendy_quantum_ema")):
                try:
                    _zz_res = compute_overlays(candles, types=["zzfib"], params=params)
                    _zz_ov = (_zz_res.get("overlays") or {}).get("zzfib") or {}
                    _zz_pivs = _zz_ov.get("pivots") or _zz_ov.get("legs") or []
                    _zz_bars = [
                        int(p["confirmed_at_bar"])
                        for p in _zz_pivs
                        if isinstance(p, dict) and p.get("confirmed_at_bar") is not None
                    ]
                except Exception:  # noqa: BLE001
                    _zz_bars = []

        with _LMR_CTX_LOCK:
            for _l, _cnds in htf_ctx.items():
                if _cnds:
                    set_lmr_htf_context(_cnds, _l)
            if _zz_bars is not None:
                set_lmr_zz_pivot_context(_zz_bars, source=_zz_src_lbl)
            try:
                res_out = compute_overlays(candles, types=wanted_types, params=params)
            finally:
                try:
                    clear_lmr_htf_context()
                finally:
                    if _zz_bars is not None:
                        clear_lmr_zz_pivot_context()

        # ✅ LL-EXPORT-15M1: تصدير ll_gate_level (قمة أدنى قاع 15m) داخل overlays.zzfib.series
        # مطابقاً 100% لـ gate1_ll.ll_level في الرادار وشارت الباك-تست #10002545
        if _need_ll_15m and _zz_htf_candles and _c_times_ms and isinstance((res_out.get("overlays") or {}).get("zzfib"), dict):
            try:
                from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
                    zigzag_fib_e2e_trendy_quantum_ema,
                )
                _q_ll = zigzag_fib_e2e_trendy_quantum_ema(
                    _zz_htf_candles,
                    length=_zz_len,
                    mode=str(_zzf_p.get("mode") or "luxalgo"),
                    zone_mode="ll_high_break",
                    ll_break_bars=int(_zzf_p.get("ll_break_bars") or 2),
                    ll_break_require_green=bool(_zzf_p.get("ll_break_require_green", True)),
                )
                _qs = (_q_ll or {}).get("series") or {}
                _ll_15m = _qs.get("zzfetqe_ll_gate_level") or []
                _zn_15m = _qs.get("zzfetqe_zone_on") or []
                if _ll_15m:
                    _z_times = [int(c["time"]) for c in _zz_htf_candles]
                    _proj_ll: List[Optional[float]] = []
                    _proj_zn: List[Optional[float]] = []
                    _nz = len(_z_times)
                    # ✅ LL-BREAK-1M-FIX1: خط ll_gate_level يُرسم من زقزاق 15m، لكن كسر البوابة (ll_zone_on)
                    # يُفحص مباشرةً على شموع 1m (شمعتان خضراوان متتاليتان >= ll_level · LL-RELOCK1 عند close < ll_level)
                    # مطابقاً للباك-تست والرادار الحي 100%!
                    _need_br = max(1, int(_zzf_p.get("ll_break_bars") or 2))
                    _req_grn = bool(_zzf_p.get("ll_break_require_green", True))
                    _cur_zone_on = False
                    _cur_consec = 0
                    _prev_lvl: Optional[float] = None
                    for _ci, _tm in enumerate(_c_times_ms):
                        _pos = bisect_right(_z_times, _tm) - 1
                        if 0 <= _pos < _nz:
                            _v = _ll_15m[_pos] if _pos < len(_ll_15m) else None
                            _zv_15m = _zn_15m[_pos] if _pos < len(_zn_15m) else None
                            _lvl_f = float(_v) if _v is not None else None
                            _proj_ll.append(_lvl_f)
                            if _lvl_f is None:
                                _cur_zone_on = False
                                _cur_consec = 0
                                _prev_lvl = None
                                _proj_zn.append(float(_zv_15m) if _zv_15m is not None else 0.0)
                            else:
                                if _prev_lvl is None:
                                    # بذرة الحالة من 15m عند بداية نافذة الشارت فقط
                                    _cur_zone_on = bool(_zv_15m is not None and float(_zv_15m) > 0.5)
                                    _cur_consec = _need_br if _cur_zone_on else 0
                                elif abs(_lvl_f - _prev_lvl) > 1e-12:
                                    # تغيّر خط LL (قاع جديد) ⇒ إعادة تقييم نظيفة
                                    _cur_zone_on = False
                                    _cur_consec = 0
                                _prev_lvl = _lvl_f
                                _c_cl = float(candles[_ci]["close"])
                                _c_op = float(candles[_ci]["open"])
                                if _c_cl < _lvl_f:
                                    _cur_zone_on = False
                                    _cur_consec = 0
                                else:
                                    if (not _req_grn) or (_c_cl > _c_op):
                                        _cur_consec += 1
                                        if _cur_consec >= _need_br:
                                            _cur_zone_on = True
                                    elif not _cur_zone_on:
                                        _cur_consec = 0
                                _proj_zn.append(1.0 if _cur_zone_on else 0.0)
                        else:
                            _proj_ll.append(None)
                            _proj_zn.append(None)
                    _zzf_ov = res_out["overlays"]["zzfib"]
                    _zzf_ser = _zzf_ov.setdefault("series", {})
                    _zzf_ser["ll_gate_level"] = _proj_ll
                    _zzf_ser["zzfetqe_ll_gate_level"] = _proj_ll
                    _zzf_ser["ll_zone_on"] = _proj_zn
            except Exception:  # noqa: BLE001
                logger.warning("overlays: تعذر إسقاط ll_gate_level 15m داخل zzfib", exc_info=True)

        # ✅ CHART-G7-G8-C50-1: تصدير بوابتي G7 (ADX 4h الحي) وG8 (PPDD 4h OB + boxes)
        # وتحديث تظليل C50 مباشرةً داخل overlays.lmr_gates للشارت المركزي الحي
        # باستخدام إحماء 4h المحمّل مسبقاً (htf_ctx["240"]) — صفر نداءات إضافية!
        if "lmr_gates" in wanted_types and candles and isinstance((res_out.get("overlays") or {}).get("lmr_gates"), dict):
            try:
                _lmr_ov = res_out["overlays"]["lmr_gates"]
                _lmr_ser = _lmr_ov.setdefault("series", {})
                _n_c = len(candles)
                if not _c_times_ms:
                    for _cd in candles:
                        _tv = int(_cd.get("time") or 0)
                        _c_times_ms.append(_tv * 1000 if 0 < _tv < 10**11 else _tv)

                # (A) تحديث تظليل C50 (50 < RSI 1D < 75 ∧ RSI 1H > RSI 1D)
                _f1h_arr = _lmr_ser.get("lmr_rsi_fast_value") or []
                _s1d_arr = _lmr_ser.get("lmr_rsi_slow_value") or []
                _sh_arr = _lmr_ser.get("lmr_rsi_cross_shade_on") or []
                if len(_sh_arr) == _n_c and len(_f1h_arr) == _n_c and len(_s1d_arr) == _n_c:
                    _c50_arr: List[float] = []
                    for _i in range(_n_c):
                        _shv = _sh_arr[_i]
                        _fv = _f1h_arr[_i]
                        _sv = _s1d_arr[_i]
                        _ok = (
                            _shv is not None and float(_shv) > 0.5
                            and _fv is not None and _sv is not None
                            and float(_fv) > float(_sv)
                            and 50.0 < float(_sv) < 75.0
                        )
                        _c50_arr.append(1.0 if _ok else 0.0)
                    _lmr_ser["lmr_rsi_cross_shade_raw"] = list(_sh_arr)
                    _lmr_ser["lmr_rsi_c50_ok"] = _c50_arr
                    _lmr_ser["lmr_rsi_cross_shade_on"] = _c50_arr

                # (B) طبقة G7: ADX 4h + ADX 1h الحي اللحظي (إسقاط تكويني حي شمعة-بشمعة 1m مطابق لـ MACD/RSI)
                def _compute_live_adx_mtf(htf_bars: List[Dict[str, Any]], step_ms: int, period: int = 14, min_adx: float = 20.0):
                    _m = len(htf_bars)
                    if _m < period * 2:
                        return None
                    _t = [int(x["time"]) for x in htf_bars]
                    _h = [float(x["high"]) for x in htf_bars]
                    _l = [float(x["low"]) for x in htf_bars]
                    _c = [float(x["close"]) for x in htf_bars]
                    _tr = [0.0] * _m
                    _pdm = [0.0] * _m
                    _mdm = [0.0] * _m
                    for _k in range(1, _m):
                        _up = _h[_k] - _h[_k - 1]
                        _dn = _l[_k - 1] - _l[_k]
                        _pdm[_k] = _up if (_up > _dn and _up > 0.0) else 0.0
                        _mdm[_k] = _dn if (_dn > _up and _dn > 0.0) else 0.0
                        _tr[_k] = max(_h[_k] - _l[_k], abs(_h[_k] - _c[_k - 1]), abs(_l[_k] - _c[_k - 1]))
                    _st_atr: List[Optional[float]] = [None] * _m
                    _st_pdm: List[Optional[float]] = [None] * _m
                    _st_mdm: List[Optional[float]] = [None] * _m
                    _st_adx: List[Optional[float]] = [None] * _m
                    _dx_buf: List[float] = []
                    _atr_s = sum(_tr[1:period + 1])
                    _pdm_s = sum(_pdm[1:period + 1])
                    _mdm_s = sum(_mdm[1:period + 1])
                    for _k in range(period, _m):
                        if _k > period:
                            _atr_s = _atr_s - (_atr_s / period) + _tr[_k]
                            _pdm_s = _pdm_s - (_pdm_s / period) + _pdm[_k]
                            _mdm_s = _mdm_s - (_mdm_s / period) + _mdm[_k]
                        _st_atr[_k] = _atr_s
                        _st_pdm[_k] = _pdm_s
                        _st_mdm[_k] = _mdm_s
                        _pdi_k = (100.0 * _pdm_s / _atr_s) if _atr_s > 0 else 0.0
                        _mdi_k = (100.0 * _mdm_s / _atr_s) if _atr_s > 0 else 0.0
                        _den = _pdi_k + _mdi_k
                        _dx_k = (100.0 * abs(_pdi_k - _mdi_k) / _den) if _den > 0 else 0.0
                        if _k < 2 * period - 1:
                            _dx_buf.append(_dx_k)
                        elif _k == 2 * period - 1:
                            _dx_buf.append(_dx_k)
                            _st_adx[_k] = sum(_dx_buf) / period
                        else:
                            _prev_a = _st_adx[_k - 1]
                            _st_adx[_k] = ((_prev_a * (period - 1)) + _dx_k) / period if _prev_a is not None else None
                    _adx_out: List[Optional[float]] = []
                    _pdi_out: List[Optional[float]] = []
                    _mdi_out: List[Optional[float]] = []
                    _adx_ok: List[float] = []
                    _cur_bkt = -1
                    _bh = _bl = _bc = 0.0
                    for _i in range(_n_c):
                        _tm = _c_times_ms[_i]
                        _bkt = (_tm // step_ms) * step_ms
                        _hi = float(candles[_i]["high"])
                        _lo = float(candles[_i]["low"])
                        _cl = float(candles[_i]["close"])
                        if _bkt != _cur_bkt:
                            _cur_bkt = _bkt
                            _bh, _bl, _bc = _hi, _lo, _cl
                        else:
                            if _hi > _bh:
                                _bh = _hi
                            if _lo < _bl:
                                _bl = _lo
                            _bc = _cl
                        _pos = bisect_left(_t, _bkt) - 1
                        if 0 <= _pos < _m and _st_adx[_pos] is not None and _st_atr[_pos] is not None:
                            _up_l = _bh - _h[_pos]
                            _dn_l = _l[_pos] - _bl
                            _pdm_l = _up_l if (_up_l > _dn_l and _up_l > 0.0) else 0.0
                            _mdm_l = _dn_l if (_dn_l > _up_l and _dn_l > 0.0) else 0.0
                            _tr_l = max(_bh - _bl, abs(_bh - _c[_pos]), abs(_bl - _c[_pos]))
                            _atr_n = _st_atr[_pos] - (_st_atr[_pos] / period) + _tr_l
                            _pdm_n = _st_pdm[_pos] - (_st_pdm[_pos] / period) + _pdm_l
                            _mdm_n = _st_mdm[_pos] - (_st_mdm[_pos] / period) + _mdm_l
                            _pv = (100.0 * _pdm_n / _atr_n) if _atr_n > 0 else 0.0
                            _mv = (100.0 * _mdm_n / _atr_n) if _atr_n > 0 else 0.0
                            _dn_s = _pv + _mv
                            _dx_n = (100.0 * abs(_pv - _mv) / _dn_s) if _dn_s > 0 else 0.0
                            _av = ((_st_adx[_pos] * (period - 1)) + _dx_n) / period
                            _adx_out.append(round(_av, 3))
                            _pdi_out.append(round(_pv, 3))
                            _mdi_out.append(round(_mv, 3))
                            _adx_ok.append(1.0 if _av > min_adx else 0.0)
                        else:
                            _adx_out.append(None)
                            _pdi_out.append(None)
                            _mdi_out.append(None)
                            _adx_ok.append(0.0)
                    return _adx_out, _pdi_out, _mdi_out, _adx_ok

                _c4h = htf_ctx.get("240") or []
                _adx4 = _compute_live_adx_mtf(_c4h, 4 * 3600 * 1000) if _c4h else None
                if _adx4 is not None:
                    _lmr_ser["adx_4h"], _lmr_ser["pdi_4h"], _lmr_ser["mdi_4h"], _lmr_ser["adx_4h_ok"] = _adx4

                _c1h = htf_ctx.get("60") or []
                _adx1 = _compute_live_adx_mtf(_c1h, 3600 * 1000) if _c1h else None
                if _adx1 is not None:
                    _lmr_ser["adx_1h"], _lmr_ser["pdi_1h"], _lmr_ser["mdi_1h"], _lmr_ser["adx_1h_ok"] = _adx1

                # (C) طبقة G8: PPDD 4h OB + boxes/lines الهندسية النظيفة
                from app.services.indicators.overlays_ppdd_ob import ppdd_ob_gate

                _ppdd_res = ppdd_ob_gate(
                    candles,
                    htf_candles=_c4h if _c4h else None,
                    timeframe="4h",
                    pivot_lookup=1,
                    level_source="wick_max",
                    break_bars=1,
                    require_green=True,
                    relock_below=True,
                    initial_open=True,
                    htf_mode="confirmed",
                )
                _pser = (_ppdd_res or {}).get("series") or {}
                _lmr_ser["ppdd_4h_level"] = _pser.get("ppdd_level") or [None] * _n_c
                _lmr_ser["ppdd_4h_gate_on"] = _pser.get("ppdd_gate_on") or [1.0] * _n_c
                _lmr_ser["ppdd_4h_event"] = _pser.get("ppdd_event") or [0.0] * _n_c
                _lmr_ser["ppdd_4h_break"] = _pser.get("ppdd_break") or [0.0] * _n_c
                _raw_lines = (_ppdd_res or {}).get("lines") or []
                _boxes = [
                    {
                        "id": ln.get("id"),
                        "start_time": ln.get("start_time"),
                        "end_time": ln.get("end_time"),
                        "high": ln.get("price"),
                        "low": ln.get("price"),
                        "price": ln.get("price"),
                        "active": ln.get("status") == "active",
                        "status": ln.get("status"),
                        "break_time": ln.get("break_time"),
                        "timeframe": "4h",
                    }
                    for ln in _raw_lines
                ]
                _lmr_ov["ppdd_4h_boxes"] = _boxes
                _lmr_ov["ppdd_4h_lines"] = _raw_lines
                # أيضاً إتاحتها كطبقات مستقلة داخل res_out["overlays"] لسهولة وصول الواجهة
                res_out["overlays"]["adx_4h"] = {
                    "series": {
                        "adx_4h": _lmr_ser.get("adx_4h") or [None] * _n_c,
                        "pdi_4h": _lmr_ser.get("pdi_4h") or [None] * _n_c,
                        "mdi_4h": _lmr_ser.get("mdi_4h") or [None] * _n_c,
                        "adx_4h_ok": _lmr_ser.get("adx_4h_ok") or [0.0] * _n_c,
                    },
                    "params": {"timeframe": "4h", "period": 14, "min_adx": 20.0, "mode": "live"},
                }
                res_out["overlays"]["adx_1h"] = {
                    "series": {
                        "adx_1h": _lmr_ser.get("adx_1h") or [None] * _n_c,
                        "pdi_1h": _lmr_ser.get("pdi_1h") or [None] * _n_c,
                        "mdi_1h": _lmr_ser.get("mdi_1h") or [None] * _n_c,
                        "adx_1h_ok": _lmr_ser.get("adx_1h_ok") or [0.0] * _n_c,
                    },
                    "params": {"timeframe": "1h", "period": 14, "min_adx": 20.0, "mode": "live"},
                }
                res_out["overlays"]["ppdd_4h"] = {
                    "series": {
                        "ppdd_4h_level": _lmr_ser["ppdd_4h_level"],
                        "ppdd_4h_gate_on": _lmr_ser["ppdd_4h_gate_on"],
                        "ppdd_4h_event": _lmr_ser["ppdd_4h_event"],
                        "ppdd_4h_break": _lmr_ser["ppdd_4h_break"],
                    },
                    "boxes": _boxes,
                    "lines": _raw_lines,
                    "params": {"timeframe": "4h", "pivot_lookup": 1, "level_source": "wick_max", "htf_mode": "confirmed"},
                }
            except Exception:  # noqa: BLE001
                logger.warning("overlays: تعذر تصدير G7 ADX 4h / G8 PPDD 4h داخل الشارت الحي", exc_info=True)

        return res_out

    return await _aio.to_thread(_run_sync)


# ===========================================================================
# GET /compute — شموع السوق عبر DataService (نفس مسار الاستراتيجيات)
# ===========================================================================
@router.get("/compute")
async def compute_market_overlays(
    symbol: str = Query(..., description="مثل BTCUSDT"),
    timeframe: str = Query("1h", pattern="^(1s|5s|15s|30s|1m|3m|5m|15m|30m|1h|2h|4h|6h|8h|12h|1d|3d|1w|1M)$"),  # ✅ R76 (B-1): الثواني
    market: str = Query("crypto"),
    days: int = Query(30, ge=1, le=365, description="كم يوماً من التاريخ يُجلب"),
    limit: int = Query(None, ge=10, le=20000, description="قص الشموع إلى آخر N شمعة بعد الجلب"),
    types: str = Query(None, description="zigzag,fib,trendline — الافتراضي الكل"),
    zz_length: int = Query(100, ge=2, le=2000),
    zz_extend: bool = Query(True),
    fib_depth: int = Query(10, ge=1, le=500),
    fib_dev: float = Query(5.0, ge=0.0, le=100.0),
    fib_ret: float = Query(0.618, ge=-10.0, le=10.0),
    fib_levels: str = Query(None, description="مثل 0,0.382,0.618,1 — افتراضياً مستويات السكربت"),
    tl_period: int = Query(10, ge=2, le=500),
    tl_pairs: int = Query(1, ge=1, le=250),
    # ✅ ROUND19 — معاملات زقزاق TV الكلاسيكي لرسم zzfib (الافتراضي مطابق للبريسِت الحي)
    zz_mode: str = Query("tradingview", pattern="^(tradingview|luxalgo)$"),
    zz_depth: int = Query(12, ge=2, le=500),
    zz_deviation: float = Query(20.0, ge=0.0, le=1000.0),
    zz_backstep: int = Query(3, ge=1, le=100),
    # ✅ ROUND31 — نافذة مرجع السيولة R (الافتراضي = قالب البطل j21-v2 = 240)
    zz_liq_lookback: int = Query(240, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
):
    """حساب مؤشرات البنية على شموع السوق الحقيقية — للشارت الحي."""
    _validate_symbol(symbol, timeframe)
    # ✅ R76 (B-1): سقف أيام فريمات الثواني (يُعلن لا يُطبق صمتاً)
    days_effective, days_capped = _cap_days_for_timeframe(timeframe, days)
    wanted_types = _parse_types(types)
    params = _build_params(zz_length, zz_extend, fib_depth, fib_dev, fib_ret, fib_levels,
                           tl_period, tl_pairs, zz_mode, zz_depth, zz_deviation, zz_backstep,
                           zz_liq_lookback)
    # ✅ ROUND31 — تحصين إضافي: إن طلب العميل params=[] عبر صيغة أخرى فلا سقوط
    # على افتراضات الخدمة (idempotent — المفاتيح الموجودة لا تُمس)
    params = _apply_zzfib_defaults(params)

    normalized_market = _MARKET_MAP.get(market.lower(), market)
    cache_key_src = json.dumps(
        ["GET", normalized_market, symbol.upper(), timeframe, days_effective, limit, wanted_types, params],
        sort_keys=True, default=str,
    )
    cache_key = hashlib.md5(cache_key_src.encode()).hexdigest()
    cached = _ovl_cache_get(cache_key)
    if cached is not None:
        payload = dict(cached)
        payload["summary"]["cache"] = "hit"
        return payload

    data_service = DataService(db)
    t0 = time.perf_counter()
    try:
        dataframe = await data_service.get_historical(
            symbol=symbol.strip().upper(), timeframe=timeframe, market=normalized_market, days=days_effective
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("overlays: فشل جلب الشموع لـ %s", symbol)
        raise HTTPException(status_code=502, detail=f"فشل جلب الشموع من المزود: {exc}")

    if dataframe is None or dataframe.empty:
        raise HTTPException(status_code=404, detail=f"لا توجد شموع للرمز {symbol} على فريم {timeframe}")

    import asyncio as _aio_ovl
    eff_max_bars = int(limit) if limit else _OVERLAY_DEFAULT_MAX_BARS.get(str(timeframe).strip(), 30000)
    candles, _vol_avail = await _aio_ovl.to_thread(_df_to_overlay_candles_sync, dataframe, eff_max_bars)
    if not candles:
        raise HTTPException(status_code=404, detail="لا توجد شموع صالحة بعد التطبيع")

    result = await _compute_overlays_with_lmr_warmup(
        candles, wanted_types, params,
        symbol=symbol, market=normalized_market, db=db,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    # ✅ الجولة 13 (بند 3-ب): رفع المستويات الفعلية المستخدمة + out_of_range
    # إلى الملخص ليتحقق الواجهة آلياً دون تنقيب جسم الاستجابة.
    _summary_extra = _overlay_levels_summary(result, wanted_types)

    payload = {
        "symbol": symbol.strip().upper(),
        "timeframe": timeframe,
        "market": normalized_market,
        "summary": {
            "bars": result["bars"],
            "types": wanted_types,
            "compute_ms": elapsed_ms,
            "cache": "built",
            # ✅ R76 (B-1): شفافية قص أيام فريمات الثواني
            "days_effective": days_effective,
            "days_capped": days_capped,
            # ✅ ROUND28 — علم تشخيصي: هل وصل الحجم لمحركات السيولة فعلاً؟
            "volume_available": _vol_avail,
            **_summary_extra,
        },
        "time_from": result["time_from"],
        "time_to": result["time_to"],
        "overlays": result["overlays"],
    }
    _ovl_cache_put(cache_key, payload)
    return payload


# ===========================================================================
# POST /compute — شموع معطاة مباشرة (بلا جلب من المزود)
# ✅ الجولة 12: يقبل أيضاً صيغة الواجهة الحرفية —
#    {"symbol":"BTCUSDT","timeframe":"1h","days":180,"overlays":["fib"]}
#    (بدون candles) فيُجلب الشموع من المزود نفسه مثل GET، ويقبل "overlays"
#    كمرادف لـ "types" — لا مزيد من 400 "الحقل candles مطلوب".
# ===========================================================================
@router.post("/compute")
async def compute_given_overlays(
    body: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
):
    """حساب المؤشرات على شموع يرسلها العميل — contract:
    {"candles": [{"time": ms, "open": ..., "high": ..., "low": ..., "close": ...}, ...],
     "types": ["zigzag","fib","trendline"],          # اختياري (أو "overlays" كمرادف)
     "params": {"zigzag": {...}, "fib": {...}, "trendline": {...}}}  # اختياري

    ✅ الجولة 12 — صيغة الواجهة البديلة (بلا شموع):
    {"symbol":"BTCUSDT","timeframe":"1h","market":"crypto","days":180,
     "overlays":["fib"], "limit": 2000}
    """
    candles = body.get("candles")
    if not isinstance(candles, list) or not candles:
        # ✅ الجولة 12: لا شموع؟ جرّب صيغة الواجهة (symbol + overlays)
        symbol = body.get("symbol")
        if symbol and str(symbol).strip() and str(symbol).strip().lower() != "undefined":
            timeframe = body.get("timeframe") or "1h"
            market = body.get("market") or "crypto"
            days = int(body.get("days") or 30)
            limit = body.get("limit")
            types_in_alt = body.get("types") if body.get("types") is not None else body.get("overlays")
            if isinstance(types_in_alt, str):
                wanted_types_alt = _parse_types(types_in_alt)
            elif isinstance(types_in_alt, (list, tuple)):
                wanted_types_alt = _parse_types(",".join(str(x) for x in types_in_alt))
            else:
                wanted_types_alt = list(OVERLAY_TYPES)
            params_alt = body.get("params") if isinstance(body.get("params"), dict) else {}
            # ✅ ROUND31 — افتراضيات البطل لـ zzfib في صيغة الواجهة أيضاً
            params_alt = _apply_zzfib_defaults(params_alt)

            _validate_symbol(str(symbol), str(timeframe))
            # ✅ R76 (B-1): سقف أيام فريمات الثواني في صيغة الواجهة أيضاً
            days_eff_alt, days_capped_alt = _cap_days_for_timeframe(str(timeframe), int(days))
            normalized_market_alt = _MARKET_MAP.get(str(market).lower(), str(market))
            data_service = DataService(db)
            t0_alt = time.perf_counter()
            try:
                dataframe = await data_service.get_historical(
                    symbol=str(symbol).strip().upper(), timeframe=str(timeframe),
                    market=normalized_market_alt, days=days_eff_alt,
                )
            except HTTPException:
                raise
            except Exception as exc:
                logger.exception("overlays: فشل جلب الشموع لـ %s", symbol)
                raise HTTPException(status_code=502, detail=f"فشل جلب الشموع من المزود: {exc}")
            if dataframe is None or dataframe.empty:
                raise HTTPException(status_code=404, detail=f"لا توجد شموع للرمز {symbol} على فريم {timeframe}")
            import asyncio as _aio_ovl2
            _lim_int = 0
            if limit:
                try:
                    _lim_int = int(limit)
                except Exception:  # noqa: BLE001
                    _lim_int = 0
            eff_max_bars_alt = _lim_int if _lim_int > 0 else _OVERLAY_DEFAULT_MAX_BARS.get(str(timeframe).strip(), 30000)
            candles, _vol_avail_alt = await _aio_ovl2.to_thread(_df_to_overlay_candles_sync, dataframe, eff_max_bars_alt)
            if not candles:
                raise HTTPException(status_code=404, detail="لا توجد شموع صالحة بعد التطبيع")
            result = await _compute_overlays_with_lmr_warmup(
                candles, wanted_types_alt, params_alt,
                symbol=str(symbol), market=normalized_market_alt, db=db,
            )
            elapsed_alt = round((time.perf_counter() - t0_alt) * 1000, 1)
            # ✅ الجولة 13 (بند 3-ب): نفس رفع المستويات إلى الملخص
            _summary_extra_alt = _overlay_levels_summary(result, wanted_types_alt)
            return {
                "symbol": str(symbol).strip().upper(),
                "timeframe": str(timeframe),
                "market": normalized_market_alt,
                "summary": {"bars": result["bars"], "types": wanted_types_alt,
                            "compute_ms": elapsed_alt, "cache": "built-provider",
                            "days_effective": days_eff_alt, "days_capped": days_capped_alt,
                            # ✅ ROUND28 — علم تشخيصي للحجم في صيغة الواجهة
                            "volume_available": _vol_avail_alt,
                            **_summary_extra_alt},
                "time_from": result["time_from"],
                "time_to": result["time_to"],
                "overlays": result["overlays"],
            }
        raise HTTPException(status_code=400, detail=(
            "الحقل candles مطلوب: قائمة شموع [{time,open,high,low,close}] — "
            "أو صيغة الواجهة: {symbol, timeframe, days, overlays} فيُجلب من المزود"
        ))
    if len(candles) > 50000:
        raise HTTPException(status_code=400, detail=f"عدد الشموع كبير جداً ({len(candles)}) — الحد 50000")

    types_in = body.get("types") if body.get("types") is not None else body.get("overlays")
    if isinstance(types_in, str):
        wanted_types = _parse_types(types_in)
    elif isinstance(types_in, (list, tuple)):
        wanted_types = _parse_types(",".join(str(x) for x in types_in))
    else:
        wanted_types = list(OVERLAY_TYPES)

    params_in = body.get("params") if isinstance(body.get("params"), dict) else {}
    # ✅ ROUND31 — افتراضيات البطل لـ zzfib في مسار الشموع المباشر أيضاً
    params_in = _apply_zzfib_defaults(params_in)

    t0 = time.perf_counter()
    result = await _compute_overlays_with_lmr_warmup(
        candles, wanted_types, params_in,
        symbol=body.get("symbol"), market=str(body.get("market") or "crypto"), db=db,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    # ✅ الجولة 13 (بند 3-ب): نفس رفع المستويات إلى الملخص
    _summary_extra_direct = _overlay_levels_summary(result, wanted_types)

    return {
        "summary": {"bars": result["bars"], "types": wanted_types, "compute_ms": elapsed_ms, "cache": "bypass",
                    **_summary_extra_direct},
        "time_from": result["time_from"],
        "time_to": result["time_to"],
        "overlays": result["overlays"],
    }


# ===========================================================================
# GET /health
# ===========================================================================
@router.get("/health")
async def overlays_health():
    return {
        "status": "ok",
        "router": "overlays",
        "round": 39,
        "round_note": "ROUND39: إتمام عقد الحمولة لوكيل الفرونت (ج38) — إضافات صرفة بلا أي تغيير سلوك: pivots[] لمحاور الزقزاق (نفس نقاط النواة المؤكدة، عقد رسم موحد مع legs)، display (تسمية TV = 1−ratio بعقد ROUND18) وis_launch (علم خط الانطلاقة) في كل مستوى فيبو، وwindow (هوية النافذة) — السابق ROUND34: المحرك الموحد zigzag_fib_core وإصلاح أزمنة ISO ومستويات كل نطاق من الولادة للنهاية،",
        "types": list(OVERLAY_TYPES),
        "cache": {"max_entries": _OVL_CACHE_MAX, "ttl_seconds": _OVL_TTL_SECONDS, "entries": len(_ovl_cache)},
    }
