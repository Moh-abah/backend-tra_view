# app/routers/radar.py
"""✅ R70 §4.10/§10.5 — محرك الماسح (RADAR) — 34 نقطة · 26 مساراً.

الراوتر مستقل تحت /api/v1/radar — لا يستورد من eval/exec أبداً
(قاعدة الاستيراد الحديدي §12.2). الجسر: قراءة strategy_bindings فقط.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.envelope import (
    AppError,
    assert_sort_column,
    build_meta,
    ok_data,
    parse_filters,
)
from app.models.radar_models import (
    RadarBlacklist,
    RadarBlacklistAudit,
    RadarCoinState,
    RadarHotLog,
    RadarSettings,
    RadarShadowLog,
    RadarSignal,
)
from app.services import blacklist_service
from app.services.r70_db import r70_session_maker
from app.services.signal_freshness import signal_is_fresh
from app.schemas.radar_dto import (
    BlacklistAddRequest,
    BlacklistImportRequest,
    BlacklistUpdateRequest,
    EngineActionRequest,
    IntervalsUpdateRequest,
    QuoteAssetUpdateRequest,
    RadarProfileUpdateRequest,
    ScannerModeUpdateRequest,
    TrailingReclaimRequest,
)

router = APIRouter(tags=["R70 · محرك الماسح RADAR"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


async def _settings() -> RadarSettings:
    # ✅ RADAR-RM1-2545 — هجرة الأعمدة الجديدة مرة واحدة عند أول قراءة
    from app.services.r70_db import ensure_radar_schema_once

    try:
        await ensure_radar_schema_once()
    except Exception:  # noqa: BLE001 — الهجرة idempotent: لا تمنع العمل
        pass
    from app.engines.radar_supervisor import radar

    return await radar.get_settings()


async def _update_settings(**changes) -> RadarSettings:
    allowed = {
        "engine_enabled", "quote_asset", "cold_interval_minutes",
        "hot_scan_interval_minutes", "gate1_timeframe", "gate1_zigzag_length",
        "gate1_zigzag_depth", "gate1_zigzag_confirm", "gate1_tolerance_pct",
        "gate2_htf_timeframe", "gate2_ema_periods", "gate2_ordering",
        "gate2_min_seats", "scanner_source", "scanner_scope",
        "scanner_manual_strategy_id", "memory_cap_mb", "budget_self_cap_pct",
        "signals_retention_days",
        # ✅ RADAR-RM1-2545 — مفتاح وضع الماسح
        "radar_profile",
        # ✅ DEPTH-LIQ-CTRL1 — مفاتيح التحكم بالعمق والسيولة واستبعاد الأسهم المرمّزة
        "exclude_tokenized_stocks_enabled",
        "bypass_liquidity_depth_gates",
    }
    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(RadarSettings, 1)
        if row is None:
            row = RadarSettings(id=1)
            session.add(row)
        for k, v in changes.items():
            if k in allowed and v is not None:
                setattr(row, k, v)
        await session.commit()
    return await _settings()


# ===========================================================================
# المحرك والإعدادات والبوابات (R01–R13)
# ===========================================================================
@router.get("/health")
async def radar_health():
    """R01 — نبض المحرك + البث + الكلب + الميزانية (§4.10)."""
    from app.engines.radar_supervisor import radar

    return ok_data(radar.health())


@router.get("/status")
async def radar_status():
    """R02 — الحالة الشاملة (الأعداد + آخر دورة/نبضة + التقادم)."""
    from app.engines.radar_supervisor import radar

    return ok_data(await radar.status())


@router.post("/engine", status_code=202)
async def radar_engine(payload: EngineActionRequest):
    """R03 — تشغيل/إيقاف/إعادة تشغيل المحرك."""
    from app.engines.radar_supervisor import radar

    action = payload.action
    running = radar._thread is not None and radar._thread.is_alive()
    if action == "start":
        # idempotent: تفعيل العلم يكفي للخيط الحي (الحلقات تلتقطه خلال دورتها)
        # — وإن كان الخيط ميتاً يُطلقه start (الكلب أو الإيقاف الصريح)
        radar.running = True
        radar.engine_enabled = True
        await _update_settings(engine_enabled=True)
        radar.start()
    elif action == "stop":
        radar.engine_enabled = False
        await _update_settings(engine_enabled=False)
        if running:
            radar.stop()
    elif action == "restart":
        if running:
            radar.stop()
        radar.running = True
        radar.engine_enabled = True
        await _update_settings(engine_enabled=True)
        radar.start()
    else:
        raise AppError("MALFORMED_REQUEST",
                       f"action غير مدعوم: {action!r} — المتوقع start·stop·restart")
    return ok_data({"engine_running": payload.action in ("start", "restart"),
                    "applied": True}, status_code=202)


@router.get("/config")
async def radar_config():
    """R04 — كل المقابض + الصدى (أي تعديل يسري في الدورة التالية §4.10)."""
    s = await _settings()
    return ok_data({
        "effective_config": {
            "engine_enabled": bool(s.engine_enabled),
            "quote_asset": s.quote_asset,
            "cold_interval_minutes": s.cold_interval_minutes,
            "hot_scan_interval_minutes": s.hot_scan_interval_minutes,
            # ✅ RADAR-RM1-2545 — وضع الماسح الحي (rm1_2545 افتراضياً)
            "radar_profile": getattr(s, "radar_profile", None) or "legacy_hh_hl_ema",
            # ✅ DEPTH-LIQ-CTRL1 — مفاتيح التحكم المركزية (معطّلة افتراضياً)
            "exclude_tokenized_stocks_enabled": bool(getattr(s, "exclude_tokenized_stocks_enabled", False)),
            "bypass_liquidity_depth_gates": bool(getattr(s, "bypass_liquidity_depth_gates", False)),
            "gate1": {
                "timeframe": s.gate1_timeframe,
                "zigzag_length": s.gate1_zigzag_length,
                "zigzag_depth": s.gate1_zigzag_depth,
                "zigzag_confirm": s.gate1_zigzag_confirm,
                "tolerance_pct": s.gate1_tolerance_pct,
            },
            "gate2": {
                "htf_timeframe": s.gate2_htf_timeframe,
                "ema_periods": s.gate2_ema_periods,
                "ordering": s.gate2_ordering,
                "min_seats": s.gate2_min_seats,
            },
            "scanner": {
                "source": s.scanner_source,
                "scope": s.scanner_scope,
                "manual_strategy_id": s.scanner_manual_strategy_id,
            },
            "memory_cap_mb": s.memory_cap_mb,
            "budget_self_cap_pct": s.budget_self_cap_pct,
            "signals_retention_days": s.signals_retention_days,
        },
        "pending": {},
    })


@router.put("/config")
async def radar_config_put(request: Request):
    """R05 — تعديل مجموعة مقابض (الدورة التالية)."""
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    if not isinstance(payload, dict) or not payload:
        raise AppError("MALFORMED_REQUEST", "جسم التعديل فارغ")
    changes: Dict[str, Any] = {}
    simple = {"engine_enabled", "quote_asset", "cold_interval_minutes",
              "hot_scan_interval_minutes", "scanner_source", "scanner_scope",
              "scanner_manual_strategy_id", "memory_cap_mb",
              "budget_self_cap_pct", "signals_retention_days",
              # ✅ RADAR-RM1-2545
              "radar_profile",
              # ✅ DEPTH-LIQ-CTRL1
              "exclude_tokenized_stocks_enabled",
              "bypass_liquidity_depth_gates"}
    for k in simple:
        if k in payload:
            changes[k] = payload[k]
    g1 = payload.get("gate1")
    if isinstance(g1, dict):
        for k in ("timeframe", "zigzag_length", "zigzag_depth",
                  "zigzag_confirm", "tolerance_pct"):
            if k in g1:
                changes[f"gate1_{k}"] = g1[k]
    g2 = payload.get("gate2")
    if isinstance(g2, dict):
        for k in ("htf_timeframe", "ema_periods", "ordering", "min_seats"):
            if k in g2:
                changes[f"gate2_{k}"] = g2[k]
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا مقبض معروف في الجسم")
    # ✅ RADAR-RM1-2545 — تحقق وضع الماسح + معايرة دورة الحارة
    if "radar_profile" in changes:
        prof = str(changes["radar_profile"])
        if prof not in ("rm1_2545", "legacy_hh_hl_ema"):
            raise AppError("MALFORMED_REQUEST",
                           "radar_profile يجب rm1_2545 أو legacy_hh_hl_ema")
        cur = await _settings()
        cur_prof = getattr(cur, "radar_profile", None) or "legacy_hh_hl_ema"
        if prof != cur_prof:
            # معايرة الفترة الحية مع الوضع (أمر الوثيقة §2.1):
            # rm1_2545 ⇒ 1 دقيقة · legacy ⇒ 5 دقائق — إن كانت على القيمة
            # القياسية للوضع الآخر (لا نمس قيمةً كوّنها المالك بنفسه).
            if prof == "rm1_2545" and int(cur.hot_scan_interval_minutes) == 5:
                changes["hot_scan_interval_minutes"] = 1
            elif prof == "legacy_hh_hl_ema" and int(cur.hot_scan_interval_minutes) == 1:
                changes["hot_scan_interval_minutes"] = 5
    await _update_settings(**changes)
    return await _config_with_applies()


async def _config_with_applies():
    body = await radar_config()
    import json as _j

    raw = body.body
    data = _j.loads(raw) if isinstance(raw, (bytes, bytearray)) else raw
    payload = dict((data or {}).get("data") or {})
    payload["applies_at"] = "next_cycle"
    return ok_data(payload)


@router.get("/intervals")
async def radar_intervals():
    """R06 — الفترتان (بارد/حار)."""
    s = await _settings()
    return ok_data({
        "cold_interval_minutes": s.cold_interval_minutes,
        "hot_scan_interval_minutes": s.hot_scan_interval_minutes,
    })


@router.put("/intervals")
async def radar_intervals_put(payload: IntervalsUpdateRequest):
    """R07 — تعديل الفترتين (بارد 5د–24س · حار 1د–60د)."""
    changes: Dict[str, Any] = {}
    if payload.cold_interval_minutes is not None:
        changes["cold_interval_minutes"] = payload.cold_interval_minutes
    if payload.hot_scan_interval_minutes is not None:
        changes["hot_scan_interval_minutes"] = payload.hot_scan_interval_minutes
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا قيمة لتعديلها")
    s = await _update_settings(**changes)
    return ok_data({
        "cold_interval_minutes": s.cold_interval_minutes,
        "hot_scan_interval_minutes": s.hot_scan_interval_minutes,
        "applies_at": "next_cycle",
    })


@router.get("/gates/gate1")
async def radar_gate1():
    """R08 — بوابة الزقزاج (فريم المسح · الطول من إعدادات الاستراتيجية)."""
    s = await _settings()
    return ok_data({
        "config": {
            "timeframe": s.gate1_timeframe,
            "zigzag_length": s.gate1_zigzag_length,
            "zigzag_depth": s.gate1_zigzag_depth,
            "zigzag_confirm": s.gate1_zigzag_confirm,
            "tolerance_pct": s.gate1_tolerance_pct,
        },
        "last_eval": await _gate_stats(),
    })


async def _gate_stats() -> Dict[str, int]:
    maker = r70_session_maker()
    async with maker() as session:
        total = (await session.execute(
            select(func.count(RadarCoinState.symbol))
        )).scalar() or 0
        passed = (await session.execute(
            select(func.count(RadarCoinState.symbol)).where(
                RadarCoinState.gate1_passed.is_(True),
                RadarCoinState.gate2_passed.is_(True),
            )
        )).scalar() or 0
    return {"checked_coins": int(total), "passed": int(passed)}


@router.put("/gates/gate1")
async def radar_gate1_put(request: Request):
    """R09 — تعديل بوابة الزقزاج (الطول 226 ديفولت وأي رقم آخر بيد المالك)."""
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    cfg = payload.get("config") if isinstance(payload.get("config"), dict) else payload
    changes: Dict[str, Any] = {}
    for k, col in {
        "timeframe": "gate1_timeframe",
        "zigzag_length": "gate1_zigzag_length",
        "zigzag_depth": "gate1_zigzag_depth",
        "zigzag_confirm": "gate1_zigzag_confirm",
        "tolerance_pct": "gate1_tolerance_pct",
    }.items():
        if k in cfg:
            changes[col] = cfg[k]
    if changes.get("gate1_timeframe") and changes["gate1_timeframe"] not in ("5m", "15m", "1h"):
        raise AppError("MALFORMED_REQUEST",
                       "فريم بوابة الزقزاج: 5m/15m/1h حصراً (§4.4)")
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا معامل معروف")
    await _update_settings(**changes)
    s = await _settings()
    return ok_data({
        "config": {
            "timeframe": s.gate1_timeframe,
            "zigzag_length": s.gate1_zigzag_length,
            "zigzag_depth": s.gate1_zigzag_depth,
            "zigzag_confirm": s.gate1_zigzag_confirm,
            "tolerance_pct": s.gate1_tolerance_pct,
        },
        "last_eval": await _gate_stats(),
        "applies_at": "next_cycle",
        "effective_config": {
            "gate1": {
                "timeframe": s.gate1_timeframe,
                "zigzag_length": s.gate1_zigzag_length,
            }
        },
    })


@router.get("/gates/gate2")
async def radar_gate2():
    """R10 — بوابة الرصّة (الإطار الأعلى + الفترات + وضع الترتيب)."""
    s = await _settings()
    return ok_data({
        "config": {
            "htf_timeframe": s.gate2_htf_timeframe,
            "ema_periods": s.gate2_ema_periods,
            "ordering": s.gate2_ordering,
            "min_seats": s.gate2_min_seats,
        },
        "last_eval": await _gate_stats(),
    })


@router.put("/gates/gate2")
async def radar_gate2_put(request: Request):
    """R11 — تعديل بوابة الرصّة (تخصيص كامل — §4.4)."""
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    cfg = payload.get("config") if isinstance(payload.get("config"), dict) else payload
    changes: Dict[str, Any] = {}
    for k, col in {
        "htf_timeframe": "gate2_htf_timeframe",
        "ema_periods": "gate2_ema_periods",
        "ordering": "gate2_ordering",
        "min_seats": "gate2_min_seats",
    }.items():
        if k in cfg:
            changes[col] = cfg[k]
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا معامل معروف")
    if changes.get("gate2_ordering") == "min_seats" and not changes.get("gate2_min_seats"):
        s = await _settings()
        if s.gate2_min_seats is None:
            raise AppError("MALFORMED_REQUEST",
                           "min_seats إلزامي مع ordering=min_seats")
    await _update_settings(**changes)
    s = await _settings()
    return ok_data({
        "config": {
            "htf_timeframe": s.gate2_htf_timeframe,
            "ema_periods": s.gate2_ema_periods,
            "ordering": s.gate2_ordering,
            "min_seats": s.gate2_min_seats,
        },
        "last_eval": await _gate_stats(),
        "applies_at": "next_cycle",
    })


@router.get("/quote_asset")
async def radar_quote():
    """R12 — عملة التسعير."""
    s = await _settings()
    return ok_data({"quote_asset": s.quote_asset})


@router.put("/quote_asset")
async def radar_quote_put(payload: QuoteAssetUpdateRequest):
    """R13 — تعديل التسعير (سوق الماسح كله يُبنى عليها حياً)."""
    q = (payload.quote_asset or "").upper()
    if q not in ("USDT", "USDC"):
        raise AppError("MALFORMED_REQUEST", "quote_asset يجب USDT أو USDC")
    await _update_settings(quote_asset=q)
    return ok_data({"quote_asset": q, "applies_at": "next_cycle"})


# ===========================================================================
# الأقسام والإشارات (R14–R21)
# ===========================================================================
def _cold_row(r: RadarCoinState) -> Dict:
    g1 = r.gate1_info or {}
    g2 = r.gate2_info or {}
    row = {
        "symbol": r.symbol, "bound": bool(r.bound),
        "gate1": {
            "passed": bool(r.gate1_passed),
            "checked_at": g1.get("checked_at"),
            "last_high": g1.get("last_high"), "prev_high": g1.get("prev_high"),
            "last_low": g1.get("last_low"), "prev_low": g1.get("prev_low"),
            # ✅ GATE1-WINDOW — تشخيص صريح لا null صامت:
            # ok | hh_hl_failed | insufficient_pivots | no_candles
            # + candles_used/window_candles للتمييز بين عملة لم تحقق الشرط
            # وعملة لم تُحسب لها الشموع أصلاً (أمر المالك 2026-11-29).
            "reason": g1.get("reason"),
            "candles_used": g1.get("candles_used"),
            "window_candles": g1.get("window_candles"),
            "pivots_count": g1.get("pivots_count"),
        },
        "gate2": {
            "passed": bool(r.gate2_passed),
            "checked_at": g2.get("checked_at"),
            "ema_values": g2.get("ema_values"),
            "reason": g2.get("reason"),
        },
        "last_cold_check_at": _iso(r.last_cold_check_at),
    }
    # ✅ RADAR-RM1-2545 — عقد الواجهة §5: تفاصيل البوابات الست الحية
    # + حالة بوابة التريلينق — تُعرض كما هي (null في الوضع القديم).
    gd = getattr(r, "gates_detail", None)
    trs = getattr(r, "trailing_reclaim_state", None)
    if gd is not None or trs is not None:
        row["gates_detail"] = gd or None
        row["trailing_reclaim_state"] = trs or None
        if isinstance(gd, dict) and gd.get("profile"):
            row["radar_profile"] = gd.get("profile")
    return row


@router.get("/cold")
async def radar_cold(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    sort_by: Optional[str] = Query(None), order: str = Query("asc"),
    f: List[str] = Query(None),
):
    """R14 — القسم البارد (أعلام بوابتيها + آخر دورة فحص)."""
    allowed = {"symbol", "bound", "last_cold_check_at"}
    sb = assert_sort_column(sort_by, allowed, "symbol")
    filters = parse_filters(f or [], {"symbol", "bound", "last_cold_check_at"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarCoinState).where(RadarCoinState.section == "cold")
        )).scalars().all()
    items = [_cold_row(r) for r in rows]
    items = _apply(items, filters)
    items.sort(key=lambda x: (x.get(sb) is None, str(x.get(sb))),
               reverse=(order == "desc"))
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


def _apply(rows: List[Dict], filters: List[Dict]) -> List[Dict]:
    for flt in filters:
        col, op, val = flt["column"], flt["op"], flt["value"]

        def _n(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return v

        def _m(row):
            cell = row.get(col)
            if op == "eq":
                if isinstance(cell, bool):
                    return str(cell).lower() == str(val).lower() or cell == (str(val).lower() in ("true", "1"))
                if isinstance(cell, (int, float)):
                    return _n(cell) == _n(val)
                return str(cell) == str(val)
            if cell is None:
                return False
            if op == "gte":
                return _n(cell) >= _n(val)
            if op == "lte":
                return _n(cell) <= _n(val)
            if op == "between":
                return _n(val[0]) <= _n(cell) <= _n(val[1])
            return True

        rows = [r for r in rows if _m(r)]
    return rows


@router.get("/hot")
async def radar_hot(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    sort_by: Optional[str] = Query(None), order: str = Query("asc"),
    f: List[str] = Query(None),
):
    """R15 — عملات الحارة ⭐ (قيم البوابتين + الإشارة الحية بجوار كل عملة)."""
    allowed = {"symbol", "bound", "entered_hot_at", "last_hot_scan_at"}
    sb = assert_sort_column(sort_by, allowed, "symbol")
    filters = parse_filters(f or [], allowed)
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarCoinState).where(RadarCoinState.section == "hot")
        )).scalars().all()
    items = []
    for r in rows:
        row = _cold_row(r)
        row["entered_hot_at"] = _iso(r.entered_hot_at)
        row["last_hot_scan_at"] = _iso(r.last_hot_scan_at)
        row["last_signal"] = r.last_signal
        items.append(row)
    items = _apply(items, filters)
    items.sort(key=lambda x: (x.get(sb) is None, str(x.get(sb))),
               reverse=(order == "desc"))
    with_signal = sum(1 for r in items if r.get("last_signal"))
    total = len(items)
    start = (page - 1) * page_size
    return ok_data({
        "rows": items[start:start + page_size],
        "counts": {"hot": total, "with_live_signal": with_signal},
    }, build_meta(total, total, page, page_size))


@router.get("/history/hot")
async def radar_hot_history(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    f: List[str] = Query(None),
):
    """R16 — سجل دخول/خروج الحارة (عملة · حدث · سبب · لقطة البوابتين)."""
    filters = parse_filters(f or [], {"symbol", "event", "ts", "reason"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarHotLog).order_by(RadarHotLog.id.desc())
        )).scalars().all()
    items = [{
        "ts": _iso(r.ts), "symbol": r.symbol, "event": r.event,
        "reason": r.reason, "gates_snapshot": r.gates_snapshot or {},
    } for r in rows]
    items = _apply(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


def _live_signal_row(r: RadarSignal, now: datetime) -> Dict:
    # ✅ R70FIX9 — العمر من شمعة الإشارة نفسها (لا من لحظة الاكتشاف):
    # كانت PDDBUSDT تظهر «العمر 81 د» بينما عمر شمعتها الحقيقي 8.6 يوم.
    # يُضاف: عمر الاكتشاف صريحاً + عمر الشموع + علم التقادم — الماسح
    # يُبطِل المتقادمة من المصدر كل 10 ثوان فتسقط من الحي تلقائياً.
    fresh, sig_age = signal_is_fresh(r.signal_candle_time, r.timeframe)
    now_ms = int(time.time() * 1000)
    candle_min = max(0, (now_ms - int(r.signal_candle_time or now_ms)) // 60000)
    first = r.first_seen_at if r.first_seen_at else now
    disc_min = int((now - first).total_seconds() // 60) if first else 0
    return {
        # ✅ R78-CHART (المهمة 2) — signal_id في صف البث الحي أيضاً (عقد
        # الواجهة للربط مع X18 — كان في التاريخ والعلامات فقط)
        "signal_id": int(r.id),
        "symbol": r.symbol, "strategy": r.strategy, "timeframe": r.timeframe,
        "type": r.type, "price": r.price, "state": r.state,
        "signal_candle_time": int(r.signal_candle_time),
        "discovered_at": _iso(r.first_seen_at),
        "age_minutes": candle_min,
        "candle_age_minutes": candle_min,
        "candle_age": sig_age,
        "discovery_age_minutes": max(0, disc_min),
        "stale": not fresh,
        "stale_rule": "شمعة الإشارة + الشمعة التالية فقط (تأخر شمعتين = "
                      "إبطال — R70FIX9)",
        "payload": r.payload or {},
        # ✅ RADAR-RM1-2545 — لقطة الإشارة + عقد إدارة الصفقة (§5)
        "signal_snapshot": getattr(r, "signal_snapshot", None),
        "risk_profile": getattr(r, "risk_profile", None),
    }


def _enrich_signal_row(row: Dict) -> Dict:
    """✅ R78-CHART (المهمة 2) — إثراء صف إشارة الرادار بعقد الواجهة.

    signal_code (s1/s2/s3 — من payload.signal.label) + sl/stop_loss/tp/
    take_profit في جذر الصف وفي جذر payload — والوضع الحرفي (payload.signal
    يحمل sl/tp أصلاً) يجد كل الحقول جاهزة فلا يتغير شيء. القيم الموجودة
    لا تُمس أبداً (setdefault خالص) — عقد إضافي صرف فوق صفوف قائمة.
    """
    try:
        p = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        sig = p.get("signal") if isinstance(p.get("signal"), dict) else {}
        label = str(sig.get("label") or "").strip().lower()
        if label:
            row.setdefault("signal_code", label)
            p.setdefault("signal_code", label)
        sl = sig.get("sl") if sig.get("sl") is not None else p.get("sl")
        tp = sig.get("tp") if sig.get("tp") is not None else p.get("tp")
        if sl is not None:
            row.setdefault("sl", float(sl))
            row.setdefault("stop_loss", float(sl))
            p.setdefault("sl", float(sl))
            p.setdefault("stop_loss", float(sl))
        if tp is not None:
            row.setdefault("tp", float(tp))
            row.setdefault("take_profit", float(tp))
            p.setdefault("tp", float(tp))
            p.setdefault("take_profit", float(tp))
        if row.get("signal_id") is not None:
            p.setdefault("signal_id", int(row["signal_id"]))
    except Exception:  # noqa: BLE001 — إثراء صرف: لا يكسر الجواب
        pass
    return row


@router.get("/signals/live")
async def radar_signals_live(
    age_minutes: Optional[int] = Query(None),
    strategy: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
):
    """R17 — البث الحي ⭐ (الإشارات الصالحة الأخيرة فقط §4.7)."""
    from app.engines.radar_supervisor import radar as eng

    maker = r70_session_maker()
    now = _utcnow()
    async with maker() as session:
        q = select(RadarSignal).where(RadarSignal.state == "live")
        if strategy:
            q = q.where(RadarSignal.strategy == strategy)
        if symbol:
            q = q.where(RadarSignal.symbol == symbol.upper())
        rows = (await session.execute(q)).scalars().all()
    items = [_enrich_signal_row(_live_signal_row(r, now)) for r in rows]
    applied = None
    if age_minutes is not None:
        applied = age_minutes
        items = [s for s in items if s["age_minutes"] <= age_minutes]
    return ok_data({
        "rows": items,
        "generated_at": _iso(now),
        "age_filter_applied": applied,
        "staleness": (eng.ring_staleness_ms(symbol.upper(), "15m")
                      if symbol else None),
    })


@router.get("/signals/history")
async def radar_signals_history(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    f: List[str] = Query(None),
):
    """R18 — التاريخ بفلاتر (زمن/رمز/استراتيجية/فريم/حالة)."""
    filters = parse_filters(f or [], {"symbol", "strategy", "timeframe",
                                      "state", "first_seen_at"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarSignal).order_by(RadarSignal.id.desc())
        )).scalars().all()
    now = _utcnow()
    items = [{
        "signal_id": int(r.id), "symbol": r.symbol, "strategy": r.strategy,
        "timeframe": r.timeframe,
        "signal_candle_time": int(r.signal_candle_time),
        "type": r.type, "price": r.price, "state": r.state,
        "payload": r.payload or {},
        # ✅ RADAR-RM1-2545 — لقطة الإشارة + عقد إدارة الصفقة (§5)
        "signal_snapshot": getattr(r, "signal_snapshot", None),
        "risk_profile": getattr(r, "risk_profile", None),
        "first_seen_at": _iso(r.first_seen_at),
        "last_evaluated_at": _iso(r.last_evaluated_at),
        "age_minutes": max(0, int((now - (r.first_seen_at or now)).total_seconds() // 60)),
    } for r in rows]
    # ✅ R78-CHART (المهمة 2) — نفس الإثراء في التاريخ (signal_code + sl/tp)
    items = [_enrich_signal_row(i) for i in items]
    items = _apply(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.get("/signals/marks/{symbol}/{tf}")
async def radar_signal_marks(
    symbol: str, tf: str,
    _from: Optional[int] = Query(None, alias="from"),
    _to: Optional[int] = Query(None, alias="to"),
):
    """R19 — علامات الشارت ⭐ (الإشارات عند شمعتها بحالتها §4.7)."""
    if _from is None or _to is None:
        raise AppError("FROM_TO_REQUIRED",
                       "علامات الشارت تتطلب from/to (epoch-ms) إلزاميين")
    if _to <= _from:
        raise AppError("FROM_TO_REQUIRED", "نطاق معكوس: to يجب أن يتجاوز from")
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarSignal).where(
                RadarSignal.symbol == symbol.upper(),
                RadarSignal.timeframe == tf,
                RadarSignal.signal_candle_time >= _from,
                RadarSignal.signal_candle_time <= _to,
            ).order_by(RadarSignal.signal_candle_time.asc())
        )).scalars().all()
    now = _utcnow()
    marks = [{
        "signal_id": int(r.id), "symbol": r.symbol, "strategy": r.strategy,
        "timeframe": r.timeframe,
        "signal_candle_time": int(r.signal_candle_time),
        "type": r.type, "price": r.price, "state": r.state,
        "payload": r.payload or {},
        # ✅ RADAR-RM1-2545 — لقطة الإشارة + عقد إدارة الصفقة (§5)
        "signal_snapshot": getattr(r, "signal_snapshot", None),
        "risk_profile": getattr(r, "risk_profile", None),
        "first_seen_at": _iso(r.first_seen_at),
        "last_evaluated_at": _iso(r.last_evaluated_at),
        "age_minutes": max(0, int((now - (r.first_seen_at or now)).total_seconds() // 60)),
    } for r in rows]
    # ✅ R78-CHART (المهمة 2) — العلامات أيضاً: signal_code + sl/stop_loss/
    # tp/take_profit في جذر الصف وجذر payload (عقد الواجهة — بلا مسّ القيم
    # المخزونة، وكلها setdefault فوق ما يحمل payload أصلاً)
    marks = [_enrich_signal_row(m) for m in marks]
    return ok_data({"symbol": symbol.upper(), "timeframe": tf, "marks": marks})


@router.get("/candles/{symbol}/{tf}")
async def radar_candles(
    symbol: str, tf: str,
    limit: int = Query(500, ge=1, le=5000),
    to: Optional[int] = Query(None),
):
    """R20 — قراءة محدودة من حلقات الماسح (لا يُلمس كاش الإنتاج C7)."""
    from app.engines.radar_supervisor import radar

    candles = radar.ring_read(symbol.upper(), tf, limit=limit, to_ms=to)
    return ok_data({
        "symbol": symbol.upper(), "timeframe": tf,
        "candles": [
            {"open_time": int(c["open_time"]), "open": float(c["open"]),
             "high": float(c["high"]), "low": float(c["low"]),
             "close": float(c["close"]), "volume": float(c.get("volume") or 0.0)}
            for c in candles
        ],
        "count": len(candles),
        "staleness_ms": radar.ring_staleness_ms(symbol.upper(), tf),
    })


@router.get("/shadow")
async def radar_shadow(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    f: List[str] = Query(None),
):
    """R21 — سجل الإشارات المكتومة (تشخيصي · 30 يوماً)."""
    filters = parse_filters(f or [], {"symbol", "gate", "ts"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarShadowLog).order_by(RadarShadowLog.id.desc())
        )).scalars().all()
    items = [{
        "ts": _iso(r.ts), "symbol": r.symbol, "gate": r.gate,
        "reason": r.reason, "payload": r.payload or {},
    } for r in rows]
    items = _apply(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


# ===========================================================================
# ✅ RADAR-RM1-2545 — بوابة التريلينق الشرطية (TRAIL-RECLAIM-PERSIST1 §2.8)
# ===========================================================================
@router.post("/coins/{symbol}/trailing-reclaim")
async def radar_trailing_reclaim(symbol: str, payload: TrailingReclaimRequest):
    """تفعيل/فك/مسح قفل التريلينق على عملة نشطة (يستدعيه المنفّذ/المالك).

    action=lock   : بعد خروج وقف التريلينق 10% — يُفعّل البوابة فوراً:
                    {active=True, locked=True, ref_price=exit_price,
                     consec_green=0, ll_level_at_lock=<ll الحالي>,
                     locked_at_ms=now} — يمنع BUY حتى شمعتين خضراوين
                    متتاليتين فوق ref_price (وإلغاؤه عند خط LL جديد).
    action=unlock : فك يدوي (قرار المالك) — يسمح بالدخول فوراً.
    action=clear  : إلغاء البوابة كلياً (neutral).
    """
    from app.engines.radar_supervisor import radar
    from app.services.radar_gates import rm1_trailing_reclaim_defaults

    sym = symbol.upper()
    action = str(payload.action or "").strip().lower()
    if action not in ("lock", "unlock", "clear"):
        raise AppError("MALFORMED_REQUEST",
                       "action يجب lock أو unlock أو clear")
    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(RadarCoinState, sym)
        if row is None:
            raise AppError("MALFORMED_REQUEST",
                           f"العملة {sym} غير موجودة في عالم الماسح")
        cur = dict(getattr(row, "trailing_reclaim_state", None)
                   or rm1_trailing_reclaim_defaults())
        gd = dict(getattr(row, "gates_detail", None) or {})
        ll_now = ((gd.get("gate1_ll") or {}).get("ll_level"))
        now = _utcnow()
        if action == "lock":
            ref = payload.ref_price
            if ref is None or float(ref) <= 0:
                raise AppError("MALFORMED_REQUEST",
                               "ref_price (سعر الخروج التريلينقي) إلزامي مع lock")
            new_state = {
                "active": True, "locked": True,
                "ref_price": float(ref), "consec_green": 0,
                "ll_level_at_lock": ll_now,
                "last_exit_at": _iso(payload.exit_at or now),
                "locked_at_ms": int(time.time() * 1000),
                "line_id": payload.line_id,
                "superseded_by": None,
            }
            event = "trailing_lock"
        elif action == "unlock":
            new_state = {**cur, "locked": False, "consec_green": 0,
                         "superseded_by": "manual_unlock",
                         "unlock_bar_time": int(time.time() * 1000)}
            event = "trailing_unlock"
        else:
            new_state = {**rm1_trailing_reclaim_defaults(),
                         "superseded_by": "cleared"}
            event = "trailing_clear"
        row.trailing_reclaim_state = new_state
        session.add(RadarShadowLog(
            symbol=sym, gate="trailing_reclaim",
            reason=f"RADAR-RM1-2545 {event} (API)",
            payload={"action": action, "state": new_state},
        ))
        await session.commit()
    # إن كان المحرك يعمل في وضع rm1: القفل يسري من الدورة التالية (§4.10)
    return ok_data({
        "symbol": sym, "action": action,
        "trailing_reclaim_state": new_state,
        "applies_at": "next_scan",
        "engine_running": radar._thread is not None and radar._thread.is_alive(),
    })


# ===========================================================================
# الفاحص والروابط والبلاك ليست (R22–R34)
# ===========================================================================
@router.get("/scanner/mode")
async def radar_scanner_mode():
    """R22 — وضع الفاحص (مصدر الاستراتيجية + نمط النطاق)."""
    s = await _settings()
    return ok_data({
        "source": s.scanner_source,
        "manual_strategy_id": s.scanner_manual_strategy_id,
        "scope": s.scanner_scope,
    })


@router.put("/scanner/mode")
async def radar_scanner_mode_put(payload: ScannerModeUpdateRequest):
    """R23 — تبديل حي (يسري في الدورة التالية §4.6)."""
    if payload.source and payload.source not in ("binding", "manual"):
        raise AppError("MALFORMED_REQUEST", "source يجب binding أو manual")
    if payload.scope and payload.scope not in (
        "bound_only", "bound_and_universe", "bound_and_hot"
    ):
        raise AppError("MALFORMED_REQUEST",
                       "scope يجب bound_only أو bound_and_universe أو bound_and_hot")
    if payload.source == "manual" and not payload.manual_strategy_id:
        s = await _settings()
        if not s.scanner_manual_strategy_id:
            raise AppError("MALFORMED_REQUEST",
                           "manual_strategy_id إلزامي مع source=manual")
    changes: Dict[str, Any] = {}
    if payload.source:
        changes["scanner_source"] = payload.source
    if payload.manual_strategy_id:
        changes["scanner_manual_strategy_id"] = payload.manual_strategy_id
    if payload.scope:
        changes["scanner_scope"] = payload.scope
    s = await _update_settings(**changes)
    return ok_data({
        "source": s.scanner_source,
        "manual_strategy_id": s.scanner_manual_strategy_id,
        "scope": s.scanner_scope,
        "applies_at": "next_cycle",
    })


@router.get("/bindings")
async def radar_bindings():
    """R24 — الروابط المستوردة (قراءة فقط — التعديل في محرك التقييم)."""
    from app.engines.radar_supervisor import radar

    rows = []
    for b in radar._bindings_cache:
        rows.append({
            "binding_id": b["binding_id"],
            "strategy_name": b["strategy_name"],
            "active": True,
            "coins": [
                {"symbol": sym, "active": True, "metrics_snapshot": {}}
                for sym in b["coins"]
            ],
            "source_run_id": None,
            "last_synced_at": _iso(radar._last_bindings_sync),
        })
    return ok_data(rows)


@router.post("/bindings/sync", status_code=202)
async def radar_bindings_sync():
    """R25 — مزامنة فورية لجدول الربط (خارج الدورة الدورية)."""
    import time as _time

    from app.engines.radar_supervisor import radar

    t0 = _time.monotonic()
    result = await radar.sync_bindings()
    result["duration_ms"] = int((_time.monotonic() - t0) * 1000)
    return ok_data(result, status_code=202)


@router.get("/blacklist")
async def radar_blacklist(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    q: Optional[str] = Query(None),
    f: List[str] = Query(None),
):
    """R26 — القائمة الشرعية كاملة بالفئات والأسباب والمصادر والحالات."""
    filters = parse_filters(f or [], {"symbol", "category", "active", "source"})
    entries = await blacklist_service.list_entries()
    items = [dict(e) for e in entries]
    if q:
        needle = q.upper()
        items = [e for e in items if needle in str(e.get("symbol", "")).upper()
                 or needle in str(e.get("reason", "")).upper()]
    items = _apply(items, filters)
    counts: Dict[str, int] = {}
    for e in items:
        counts[str(e.get("category"))] = counts.get(str(e.get("category")), 0) + 1
    total = len(items)
    start = (page - 1) * page_size
    return ok_data({
        "rows": items[start:start + page_size],
        "counts_by_category": counts,
    }, build_meta(total, total, page, page_size))


@router.post("/blacklist", status_code=201)
async def radar_blacklist_add(payload: BlacklistAddRequest):
    """R27 — إضافة عملة من الواجهة (تسري فوراً بلا إعادة تشغيل §4.2)."""
    entry = await blacklist_service.add_entry(
        symbol=payload.symbol, category=payload.category,
        reason=payload.reason, source=payload.source or "owner-ui",
    )
    return ok_data(entry, status_code=201)


@router.put("/blacklist/{symbol}")
async def radar_blacklist_update(symbol: str, payload: BlacklistUpdateRequest):
    """R28 — تعديل منطقي (فئة/سبب/تفعيل) + تدقيق مسجَّل."""
    entry = await blacklist_service.update_entry(
        symbol=symbol, category=payload.category,
        reason=payload.reason, active=payload.active,
    )
    return ok_data(entry)


@router.delete("/blacklist/{symbol}")
async def radar_blacklist_delete(symbol: str):
    """R29 — حذف منطقي (active=false — لا حذف فيزيائي)."""
    result = await blacklist_service.delete_entry(symbol)
    return ok_data(result)


@router.post("/blacklist/restore/{symbol}")
async def radar_blacklist_restore(symbol: str):
    """R30 — استعادة عملة معطلة."""
    result = await blacklist_service.restore_entry(symbol)
    return ok_data(result)


@router.get("/blacklist/audit")
async def radar_blacklist_audit(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    f: List[str] = Query(None),
):
    """R31 — سجل التدقيق الكامل (من/متى/ماذا/لماذا)."""
    filters = parse_filters(f or [], {"action", "symbol", "ts", "by"})
    rows = await blacklist_service.audit_trail()
    items = [dict(r) for r in rows]
    items = _apply(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.post("/blacklist/reload", status_code=202)
async def radar_blacklist_reload():
    """R32 — إعادة تحميل حية (تسري في الدورة التالية)."""
    count = await blacklist_service.reload()
    return ok_data({"reloaded": True, "active_count": count}, status_code=202)


@router.get("/blacklist/export")
async def radar_blacklist_export():
    """R33 — تصدير القائمة (JSON — نسخ احتياطي)."""
    entries = await blacklist_service.list_entries()
    return ok_data({"entries": entries, "exported_at": _iso(_utcnow())})


@router.post("/blacklist/import")
async def radar_blacklist_import(payload: BlacklistImportRequest):
    """R34 — استيراد القائمة (merge/replace) + تدقيق كامل."""
    if payload.mode not in ("merge", "replace"):
        raise AppError("MALFORMED_REQUEST", "mode يجب merge أو replace")
    result = await blacklist_service.import_entries_api(
        entries=[e.model_dump() for e in payload.entries], mode=payload.mode
    )
    return ok_data(result)
