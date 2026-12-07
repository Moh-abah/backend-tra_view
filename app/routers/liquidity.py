# app/routers/liquidity.py
"""✅ R72.1 — ماسح السيولة الخام (Raw G-S1 / Liquidity Breakout Scanner) — 4 نقاط.

جديد نقي تحت البادئة نفسها /api/v1/radar/liquidity (مسارات فرعية خاصة —
لا تمس نقاط الرادار القائمة أبداً):

  GET  /api/v1/radar/liquidity/live    — الإشارات الحية (فلاتر + ترتيب + ترقيم)
  GET  /api/v1/radar/liquidity/status  — حالة الماسح (عابر للعمال عبر القاعدة)
  POST /api/v1/radar/liquidity/engine  — start · stop · restart
  PUT  /api/v1/radar/liquidity/config  — الفريم/الفاصل/أنواع الإشارات/المقابض

المظروف الموحد {ok, data, meta} — meta للقوائم المرقمة (total_rows/
filtered_rows/page/page_size حرفياً كما في عقود المختبرات).

✅ R72.1 — حقول مسار السعر بعد الإشارة في كل صف من /live:
  trough_price · max_drawdown_pct (MAE) · max_dd_before_peak_pct ·
  clean_run_price · clean_run_gain_pct (MFE بلا نزول) · peak_at (ISO UTC) ·
  minutes_to_peak · path_type (clean_pump|dip_then_pump|flat|dump).
  فرز إضافي: sort_by=clean_run_gain_pct · max_drawdown_pct، وفلتر اختياري
  path_type=all|clean_pump|dip_then_pump|dump. السجلات القديمة قبل الترقية
  تعرض NULL حتى أول نبضة تتبع بعدها (ترحيل بلا كسر أي حقل قائم).
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.envelope import AppError, build_meta, ok_data
from app.models.liquidity_models import LiquidityRadarEvent
from app.services.r70_db import r70_session_maker

router = APIRouter(tags=["R72 · ماسح السيولة الخام Liquidity"])

_SUPPORTED_TFS = ("5m", "15m", "1h")
_SUPPORTED_TYPES = ("S1", "S2", "S3")
# ✅ R72.1 — فرزان جديدان (أقوى صعود مباشر / الأقل هبوطاً)
_SORTS = ("newest", "gain_pct", "peak_gain_pct", "vol_ratio",
          "clean_run_gain_pct", "max_drawdown_pct")
# ✅ R72.1 — فلتر مسار الحركة (عقد المالك: all | clean_pump | dip_then_pump | dump)
_PATH_FILTERS = ("all", "clean_pump", "dip_then_pump", "dump")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


def _ms_to_iso(ms) -> Optional[str]:
    """epoch-ms → ISO UTC (توقيت شمعة أول تسجيل للقمة)."""
    if ms is None:
        return None
    try:
        d = datetime.fromtimestamp(int(ms) / 1000.0, tz=timezone.utc)
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _gain(current: Optional[float], base: Optional[float]) -> Optional[float]:
    """نسبة الربح من سعر الإطلاق (None-safe — بلا كسر الصف)."""
    try:
        if current is None or base is None or float(base) == 0:
            return None
        return round((float(current) / float(base) - 1.0) * 100.0, 4)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _row_public(row: LiquidityRadarEvent, now_ms: int) -> Dict[str, Any]:
    """صف واحد بعقد الواجهة المطلوب حرفياً (+ حقول مسار R72.1)."""
    current = row.last_price if row.last_price is not None else row.signal_price
    peak = row.peak_price if row.peak_price is not None else row.signal_price
    age_minutes = None
    if row.candle_time:
        age_minutes = int(max(0, (now_ms - int(row.candle_time)) / 60000))
    return {
        "id": int(row.id),
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "signal": row.signal_type,
        "label": f"G-{row.signal_type}",
        "candle_time": int(row.candle_time or 0),
        "detected_at": _iso(row.detected_at),
        "age_minutes": age_minutes,
        "signal_price": row.signal_price,
        "current_price": current,
        "gain_pct": _gain(current, row.signal_price),
        "peak_price": peak,
        "peak_gain_pct": _gain(peak, row.signal_price),
        "volume": row.volume,
        "ref_vol": row.ref_vol,
        "vol_ratio": (round(float(row.vol_ratio), 4)
                      if row.vol_ratio is not None else None),
        "launch_line": row.launch_line,
        "gates": {
            "structure_ok": bool(row.zone_on) if row.zone_on is not None else False,
            "ema_stack_ok": bool(row.ema_stack_ok) if row.ema_stack_ok is not None else False,
            "trend_ok": bool(row.trend_ok) if row.trend_ok is not None else False,
        },
        # ✅ R72.1 — مسار السعر بعد الإشارة (MFE / MAE / Clean Run)
        "trough_price": row.trough_price,
        "max_drawdown_pct": row.max_drawdown_pct,
        "max_dd_before_peak_pct": row.max_dd_before_peak_pct,
        "clean_run_price": row.clean_run_price,
        "clean_run_gain_pct": row.clean_run_gain_pct,
        "peak_at": _ms_to_iso(row.peak_at_ms),
        "minutes_to_peak": (int(row.minutes_to_peak)
                            if row.minutes_to_peak is not None else None),
        "path_type": row.path_type,
    }


# ===========================================================================
# 1) GET /liquidity/live — الإشارات الحية
# ===========================================================================
@router.get("/liquidity/live")
async def liquidity_live(
    timeframe: str = Query("15m", description="5m · 15m · 1h · all"),
    signal_type: str = Query("S1", description="S1 · S2 · S3 · all"),
    age_minutes: int = Query(240, ge=0, le=43200,
                             description="أقصى عمر للإشارة (دقائق)"),
    min_vol_ratio: float = Query(0.0, ge=0.0,
                                 description="أقل مضاعف حجم (volume/ref_vol)"),
    sort_by: str = Query(
        "newest",
        description="newest · gain_pct · peak_gain_pct · vol_ratio · "
                    "clean_run_gain_pct · max_drawdown_pct"),
    path_type: str = Query(
        "all",
        description="all · clean_pump · dip_then_pump · dump (مسار الحركة)"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """الإشارات الحية — فلاتر (فريم/نوع/عمر/حجم/مسار) + ترتيب + ترقيم صفحي.

    الصفوف بعقد المالك حرفياً: id/symbol/timeframe/signal/label/candle_time/
    detected_at/age_minutes/signal_price/current_price/gain_pct/peak_price/
    peak_gain_pct/volume/ref_vol/vol_ratio/launch_line/gates{structure_ok,
    ema_stack_ok, trend_ok} — البوابات وصفية فقط (لا شرط إطلاق أبداً).

    ✅ R72.1 — حقول مسار السعر بعد الإشارة في كل صف: trough_price ·
    max_drawdown_pct · max_dd_before_peak_pct · clean_run_price ·
    clean_run_gain_pct · peak_at (ISO UTC) · minutes_to_peak · path_type
    (clean_pump|dip_then_pump|flat|dump). فرز إضافي: clean_run_gain_pct
    (أقوى صعود مباشر بلا نزول) · max_drawdown_pct (الأقل هبوطاً — تنازلي)،
    وفلتر اختياري path_type=all|clean_pump|dip_then_pump|dump.
    """
    now_ms = int(time.time() * 1000)
    # --- تطبيع المدخلات (عقد واضح لكل خطأ) -------------------------------
    if timeframe not in _SUPPORTED_TFS and timeframe != "all":
        raise AppError("MALFORMED_REQUEST",
                       f"timeframe غير مدعوم: {timeframe!r} — "
                       f"المتوقع {' · '.join(_SUPPORTED_TFS)} · all")
    if signal_type not in _SUPPORTED_TYPES and signal_type != "all":
        raise AppError("MALFORMED_REQUEST",
                       f"signal_type غير مدعوم: {signal_type!r} — "
                       f"المتوقع {' · '.join(_SUPPORTED_TYPES)} · all")
    if sort_by not in _SORTS:
        raise AppError("MALFORMED_REQUEST",
                       f"sort_by غير مدعوم: {sort_by!r} — المتوقع {' · '.join(_SORTS)}")
    if path_type not in _PATH_FILTERS:
        raise AppError("MALFORMED_REQUEST",
                       f"path_type غير مدعوم: {path_type!r} — "
                       f"المتوقع {' · '.join(_PATH_FILTERS)}")

    age_ms = max(0, int(age_minutes)) * 60_000

    maker = r70_session_maker()
    async with maker() as session:
        q = select(LiquidityRadarEvent).where(
            LiquidityRadarEvent.candle_time >= now_ms - age_ms,
        )
        if timeframe != "all":
            q = q.where(LiquidityRadarEvent.timeframe == timeframe)
        if signal_type != "all":
            q = q.where(LiquidityRadarEvent.signal_type == signal_type)
        if min_vol_ratio and min_vol_ratio > 0:
            q = q.where(LiquidityRadarEvent.vol_ratio >= float(min_vol_ratio))
        # ✅ R72.1 — فلتر مسار الحركة (عمود مباشر — NULL يستثنى تلقائياً)
        if path_type != "all":
            q = q.where(LiquidityRadarEvent.path_type == path_type)
        total_rows = int((await session.execute(
            select(func.count()).select_from(q.subquery())
        )).scalar() or 0)
        rows = (await session.execute(q)).scalars().all()

    # --- الفلترة الناعمة بعد التحميل (فلاتر نسبية تُحسب وقت الطلب) ---------
    def _keep(r: LiquidityRadarEvent) -> bool:
        if min_vol_ratio and min_vol_ratio > 0:
            vr = r.vol_ratio or 0.0
            if vr < float(min_vol_ratio):
                return False
        return True

    items = [r for r in rows if _keep(r)]
    filtered_rows = len(items)

    # --- الترتيب (خارج القاعدة — الحقول النسبية تُحسب وقت الطلب) ----------
    def _sort_key(r: LiquidityRadarEvent) -> float:
        if sort_by == "gain_pct":
            return _gain(r.last_price, r.signal_price) if _gain(
                r.last_price, r.signal_price) is not None else -1e18
        if sort_by == "peak_gain_pct":
            g = _gain(r.peak_price, r.signal_price)
            return g if g is not None else -1e18
        if sort_by == "vol_ratio":
            return float(r.vol_ratio) if r.vol_ratio is not None else 0.0
        # ✅ R72.1 — أقوى صعود مباشر بلا نزول (تنازلي)
        if sort_by == "clean_run_gain_pct":
            return (float(r.clean_run_gain_pct)
                    if r.clean_run_gain_pct is not None else -1e18)
        # ✅ R72.1 — الأقل هبوطاً (تنازلي: 0.0 أولاً ثم -1.85 ثم -5.0)
        if sort_by == "max_drawdown_pct":
            return (float(r.max_drawdown_pct)
                    if r.max_drawdown_pct is not None else -1e18)
        return float(r.candle_time or 0)      # newest

    items.sort(key=_sort_key, reverse=True)

    # --- الترقيم الصفحي ----------------------------------------------------
    start = (page - 1) * page_size
    page_rows = items[start:start + page_size]

    return ok_data({
        "rows": [_row_public(r, now_ms) for r in page_rows],
        "count": len(page_rows),
    }, meta=build_meta(total_rows, filtered_rows, page, page_size))


# ===========================================================================
# 2) GET /liquidity/status — حالة الماسح
# ===========================================================================
@router.get("/liquidity/status")
async def liquidity_status():
    """حالة الماسح — عابر للعمال عبر القاعدة (نبض صف الإعدادات المشترك)."""
    from app.engines.liquidity_supervisor import liquidity_engine

    data = await liquidity_engine.status()
    return ok_data(data)


# ===========================================================================
# 3) POST /liquidity/engine — تشغيل/إيقاف/إعادة تشغيل
# ===========================================================================
@router.post("/liquidity/engine", status_code=202)
async def liquidity_engine(request: Request):
    """تشغيل/إيقاف/إعادة تشغيل ماسح السيولة الخام (نمط R70 نفسه)."""
    from app.engines.liquidity_supervisor import liquidity_engine

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    action = str(payload.get("action") or "")
    if action == "start":
        await liquidity_engine.update_settings(enabled=True)
        liquidity_engine.start()
    elif action == "stop":
        await liquidity_engine.update_settings(enabled=False)
        liquidity_engine.stop()
    elif action == "restart":
        liquidity_engine.stop()
        await liquidity_engine.update_settings(enabled=True)
        liquidity_engine.start()
    else:
        raise AppError("MALFORMED_REQUEST",
                       f"action غير مدعوم: {action!r} — المتوقع start·stop·restart")
    return ok_data({"engine_running": action in ("start", "restart"),
                    "applied": True}, status_code=202)


# ===========================================================================
# 4) PUT /liquidity/config — مقابض الماسح
# ===========================================================================
@router.put("/liquidity/config")
async def liquidity_config_put(request: Request):
    """تعديل مقابض الماسح (يسري في النبضة التالية — صدى effective_config).

    المفاتيح المقبولة:
      enabled (bool) · scan_timeframes (["15m"] أو ["5m","15m","1h"]) ·
      interval_seconds (int) · signal_types (["S1"] أو ["S1","S2","S3"]) ·
      age_minutes · min_vol_ratio · lookback_hours · zz_length ·
      ema_lengths · ema_resolution · scan_window · scan_rpm · track_hours
    """
    from app.engines.liquidity_supervisor import (
        _norm_tf_list,
        _norm_types,
        liquidity_engine,
    )

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    if not isinstance(payload, dict):
        raise AppError("MALFORMED_REQUEST", "الجسم قاموس مطلوب")

    # --- تحقق الأنواع قبل أي كتابة (عقد واضح لكل خطأ) --------------------
    numeric_fields = {
        "interval_seconds": (5, 3600),
        "age_minutes": (0, 43200),
        "min_vol_ratio": (0.0, 10000.0),
        "lookback_hours": (1, 2160),
        "zz_length": (2, 5000),
        "scan_window": (300, 8000),
        "scan_rpm": (5, 600),
        "track_hours": (1, 720),
    }
    changes: Dict[str, Any] = {}
    for k, (lo, hi) in numeric_fields.items():
        if payload.get(k) is None:
            continue
        try:
            v = int(payload[k]) if isinstance(
                payload[k], (int, str)) and "." not in str(payload[k]) \
                else float(payload[k])
        except (TypeError, ValueError):
            raise AppError("MALFORMED_REQUEST",
                           f"{k} يجب أن يكون رقماً — وصل: {payload[k]!r}")
        if not (lo <= v <= hi):
            raise AppError("MALFORMED_REQUEST",
                           f"{k} خارج النطاق [{lo}, {hi}] — وصل: {v}")
        changes[k] = v
    if payload.get("scan_timeframes") is not None:
        tfs = _norm_tf_list(payload["scan_timeframes"])
        changes["scan_timeframes"] = tfs
    if payload.get("signal_types") is not None:
        changes["signal_types"] = _norm_types(payload["signal_types"])
    if payload.get("ema_lengths") is not None:
        try:
            lengths = [int(x) for x in payload["ema_lengths"]
                       if str(x).strip().isdigit()]
        except (TypeError, ValueError):
            raise AppError("MALFORMED_REQUEST",
                           "ema_lengths قائمة أعداد مطلوبة — مثل [21,50,100,200,350,500]")
        if not lengths or any(not (2 <= n <= 5000) for n in lengths):
            raise AppError("MALFORMED_REQUEST",
                           "ema_lengths فارغة أو خارج النطاق [2, 5000]")
        changes["ema_lengths"] = lengths
    if payload.get("ema_resolution") is not None:
        res = str(payload["ema_resolution"]).strip()
        if res not in ("5", "15", "30", "60", "1h", "60m", "240", "4h"):
            raise AppError("MALFORMED_REQUEST",
                           f"ema_resolution غير مدعوم: {res!r} — "
                           "المتوقع 5 · 15 · 30 · 60 · 1h · 240 · 4h")
        changes["ema_resolution"] = res
    if payload.get("enabled") is not None:
        changes["enabled"] = bool(payload["enabled"])

    s = await liquidity_engine.update_settings(**changes)
    return ok_data({
        "effective_config": {
            "enabled": bool(s.enabled),
            "scan_timeframes": _norm_tf_list(s.scan_timeframes),
            "interval_seconds": int(s.interval_seconds),
            "signal_types": _norm_types(s.signal_types),
            "age_minutes": int(s.age_minutes),
            "min_vol_ratio": float(s.min_vol_ratio or 0.0),
            "lookback_hours": int(s.lookback_hours or 72),
            "zz_length": int(s.zz_length or 226),
            "ema_lengths": list(s.ema_lengths or []),
            "ema_resolution": str(s.ema_resolution or "60"),
            "scan_window": int(s.scan_window or 1600),
            "scan_rpm": int(s.scan_rpm or 90),
            "track_hours": int(s.track_hours or 24),
        },
        "applied": True,
        "note": "يسري في النبضة التالية (نفس فلسفة §4.10)",
    })
