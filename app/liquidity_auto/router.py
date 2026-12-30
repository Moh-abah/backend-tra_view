# app/liquidity_auto/router.py
"""✅ LIQ-FUTURES-24-7-MASTER — راوتر FastAPI مستقل تحت /api/v1/liquidity-auto/*.

(الباب الخامس — عقد نقاط النهاية الكامل · 15 مجموعة نقاط)

  GET    /api/v1/liquidity-auto/status
  POST   /api/v1/liquidity-auto/engine/{start|stop|restart}
  GET    /api/v1/liquidity-auto/accounts            · POST (إضافة حساب)
  PUT    /api/v1/liquidity-auto/accounts/{id}       · DELETE
  POST   /api/v1/liquidity-auto/accounts/{id}/test  (اختبار اتصال حقيقي)
  GET    /api/v1/liquidity-auto/config              · PUT (قراءة/تحديث الإعدادات)
  GET    /api/v1/liquidity-auto/trades              (فلاتر + KPIs)
  GET    /api/v1/liquidity-auto/positions/live      (مراكز بايننس الحية)
  POST   /api/v1/liquidity-auto/trades/{id}/close   (إغلاق فوري)
  POST   /api/v1/liquidity-auto/trades/close-all    (زر طوارئ)
  ✅ MANUAL-EXEC-V5.2:
  POST   /api/v1/liquidity-auto/signals/execute     (تنفيذ يدوي فوري لأقرب إشارة مع TP/SL)
  GET    /api/v1/liquidity-auto/retest/snapshot?tf= (أرشيف 24/7)
  POST   /api/v1/liquidity-auto/retest/scan-now?tf= (دورة فحص فورية)
  ✅ STATE-PERSIST-V5:
  GET    /api/v1/liquidity-auto/state/export        (تنزيل نسخة JSON كاملة)
  POST   /api/v1/liquidity-auto/state/import        (استرجاع نسخة — نفس بنك المخرجات)
  POST   /api/v1/liquidity-auto/state/backup        (فرض نسخة احتياطية فورية)

قواعد العقد:
  * المظروف الموحد {ok, data, meta} — نفس عقد محركات R70 (app.envelope).
  * كل التواريخ UTC epoch-ms + ISO (العرض بتوقيت مكة عمل الفرونت).
  * api_key_masked فقط — لا سرّ يُعاد للمتصفح إطلاقاً (قاعدة ذهبية 4).
  * الربط الوحيد بالتطبيق: 3 أسطر دفاعية في main.py عبر
    attach_liquidity_auto_lifecycle — بلا أي تعديل على lifespan القائم.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.envelope import AppError, build_meta, ok_data

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/liquidity-auto", tags=["LIQ-AUTO · تنفيذ السيولة الآلي 24/7"])


def _iso_ms(ms: Optional[int]) -> Optional[str]:
    from app.liquidity_auto import storage as st

    return st.ms_to_iso(ms)


# ===========================================================================
# ✅ BOOT-STATUS-V1 — استنتاج حالة المحرك الحقيقية عبر العمال (دالة صرفة)
# ===========================================================================
def _derive_engine_view(cfg, worker_status: Dict[str, Any], account) -> Dict[str, Any]:
    """استنتاج الحالة الحقيقية للمحرك 24/7 من الذاكرة + القاعدة المشتركة.

    المشكلة المُصلَحة: مع عمال uvicorn متعددين يعيش خيط العامل في عملية
    واحدة فقط (مالكة قفل 47075) — العمليات الأخرى كانت ترى
    worker_running=false وbalance=null رغم عمل المحرك فعلياً.
    مصادر الحقيقة بالترتيب:
      1. الذاكرة المحلية إن كنا المالك (worker_running=True في العملية).
      2. نبض القاعدة engine_last_beat_at (كل 20ث) — طازج ⇐ الخيط حي.
      3. أعمدة الحساب last_balance_usdt/last_sync_at (تحدّثها المطابقة كل ~45ث — QUIET-POLL-V5.1).
      4. مرآة stats_today {worker{pid}, balance, today, loops} (كل 20ث).
    """
    from datetime import datetime, timezone

    from app.liquidity_auto import storage as st

    now = datetime.now(timezone.utc).replace(tzinfo=None)  # ساذج UTC دائماً

    def _to_naive_utc(d):
        """تطبيع أي تاريخ (ساذج أو واعٍ) إلى ساذج UTC — مقارنة آمنة بلا TypeError."""
        if d.tzinfo is not None:
            return d.astimezone(timezone.utc).replace(tzinfo=None)
        return d

    # 1) نبض القاعدة — طازج ⇐ خيط العامل حي في عملية ما
    beat_age_s: Optional[float] = None
    if cfg.engine_last_beat_at is not None:
        try:
            beat = _to_naive_utc(cfg.engine_last_beat_at)
            beat_age_s = max(0.0, (now - beat).total_seconds())
        except Exception:  # noqa: BLE001
            beat_age_s = None
    beat_fresh = beat_age_s is not None and beat_age_s <= (st.STATUS_FRESH_SECONDS * 2)

    persisted = dict(cfg.stats_today or {})
    p_worker = dict(persisted.get("worker") or {})
    mem_running = bool(worker_status.get("worker_running"))

    worker_running = mem_running or beat_fresh
    started_at = (
        worker_status.get("started_at")
        or p_worker.get("started_at")
        or st.dt_to_iso(cfg.engine_started_at)
    )

    # 2) الرصيد: الذاكرة (نحن المالك) ثم أعمدة الحساب ثم مرآة القاعدة
    balance = worker_status.get("balance") or None
    if not balance and account is not None and account.last_sync_at is not None:
        try:
            sync = _to_naive_utc(account.last_sync_at)
            sync_age_s = max(0.0, (now - sync).total_seconds())
            if sync_age_s <= 120.0 and account.last_balance_usdt is not None:
                balance = {
                    "wallet_usdt": account.last_balance_usdt,
                    "available_usdt": account.last_available_usdt,
                    "at_ms": int(sync.replace(tzinfo=timezone.utc).timestamp() * 1000),
                }
        except Exception:  # noqa: BLE001
            pass
    if not balance:
        balance = persisted.get("balance") or None

    # 3) عدادات اليوم والحلقات: ذاكرة المالك أولاً، وإلا مرآة القاعدة
    if mem_running:
        today = worker_status.get("today")
        loops = worker_status.get("loops")
    else:
        today = persisted.get("today") or worker_status.get("today")
        loops = persisted.get("loops") or worker_status.get("loops")

    return {
        "worker_running": worker_running,
        "started_at": started_at,
        "worker_pid": p_worker.get("pid"),
        "beat_age_seconds": round(beat_age_s, 1) if beat_age_s is not None else None,
        "balance": balance,
        "today": today,
        "loops": loops,
    }


# ===========================================================================
# 1) GET /status — حالة المحرك 24/7 + الحساب + الرصيد + إحصائيات اليوم
# ===========================================================================
def st_now_ms() -> int:
    """Alias محلي للوقت (يُستخدم في _reconcile_transparency — بلا استيراد دائري)."""
    from app.liquidity_auto import storage as _st

    return _st.now_ms()


def _reconcile_transparency(cfg, worker_status: Dict[str, Any]) -> Dict[str, Any]:
    """✅ QUIET-POLL-V5.1 — بلوك شفافية ضغط المطابقة في /status:
    الفاصل الحالي + عمر آخر لقطة مراكز/رصيد (ذاكرة أو مرآة القاعدة)."""
    snap = dict(worker_status.get("exchange_snapshot") or {})
    if not snap.get("at_ms"):
        snap = dict((cfg.stats_today or {}).get("exchange_snapshot") or {})
    age_s = None
    if snap.get("at_ms"):
        try:
            age_s = max(0, int((st_now_ms() - int(snap["at_ms"])) // 1000))
        except (TypeError, ValueError):
            age_s = None
    return {
        "interval_sec": int(cfg.reconcile_interval_sec or 45),
        "interval_range": "5..300 (reconcile_interval_sec — قابل للتعديل من الواجهة)",
        "api_calls_per_hour": round(3600.0 / max(5.0, float(cfg.reconcile_interval_sec or 45)) * 2, 1),
        "note": "2 نداء/دورة (balance+positionRisk) — /time عند إعادة بناء العميل فقط",
        "snapshot_age_seconds": age_s,
        "snapshot_positions": len(snap.get("positions") or {}),
        "safety": "TP/SL أوامر مرتاحة على المنصة تُنفّذها بايننس — الدورة للكشف والتحديث فقط",
    }


@router.get("/status", summary="حالة المحرك 24/7 والرصيد الحي وإحصائيات اليوم")
async def status():
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.worker import liquidity_auto_worker

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        account = await st.get_active_account(session)
        open_count = await st.count_open_trades(session)
        closed_today = (
            await session.execute(
                select(func.count()).select_from(st.LiqAutoTrade).where(
                    st.LiqAutoTrade.status.in_(["hit_tp", "hit_sl", "closed_manual", "liquidated"])
                )
            )
        ).scalar() or 0

    with liquidity_auto_worker._status_lock:
        worker_status = dict(liquidity_auto_worker.status)

    # ✅ BOOT-STATUS-V1: الاستنتاج العابر للعمال (نبض القاعدة + مرآته)
    view = _derive_engine_view(cfg, worker_status, account)

    account_public = None
    if account is not None:
        account_public = {
            "id": int(account.id),
            "name": account.name,
            "exchange": account.exchange,
            "is_testnet": bool(account.is_testnet),
            "api_key_masked": account.api_key_masked,
            "enabled": bool(account.enabled),
            "margin_type": account.margin_type,
            "leverage_mode": account.leverage_mode,
            "custom_leverage": account.custom_leverage,
            "margin_usd_per_trade": account.margin_usd_per_trade,
            "max_slippage_pct": account.max_slippage_pct,
            "max_open_positions": account.max_open_positions,
            "auto_bump_min_notional": bool(account.auto_bump_min_notional),
            "max_notional_per_trade_usd": account.max_notional_per_trade_usd,
            "last_sync_at": st.dt_to_iso(account.last_sync_at),
            "last_error": account.last_error,
        }

    data = {
        "ok_true_engine": True,
        "version": __import__("app.liquidity_auto", fromlist=["VERSION"]).VERSION,
        "engine": {
            "worker_running": bool(view["worker_running"]),
            "enabled": bool(cfg.engine_enabled),
            "started_at": view["started_at"],
            "worker_pid": view["worker_pid"],
            "beat_age_seconds": view["beat_age_seconds"],
            "last_beat_at": st.dt_to_iso(cfg.engine_last_beat_at),
            "last_error": cfg.engine_last_error,
            "db_path": str(st.DB_PATH),
        },
        "account": account_public,
        "balance": view["balance"],
        "open_positions": int(open_count),
        "closed_trades_total": int(closed_today),
        "today": view["today"],
        "loops": view["loops"],
        "retest_last_scan": cfg.last_retest_scan_at or {},
        # ✅ RM1-FUTURES-V1 — حالة وإعدادات مصدر RADAR-RM1-2545 للواجهة الأمامية
        "rm1_2545_enabled": bool(getattr(cfg, "rm1_2545_enabled", False)),
        "rm1_partial_tp_levels": list(
            getattr(cfg, "rm1_partial_tp_levels", None) or st.RM1_DEFAULT_PARTIAL_TP_LEVELS
        ),
        "rm1_trailing_stop_pct": float(
            getattr(cfg, "rm1_trailing_stop_pct", None) or st.RM1_DEFAULT_TRAILING_STOP_PCT
        ),
        # ✅ QUIET-POLL-V5.1 — شفافية ضغط المطابقة في عقد /status نفسه:
        "reconcile": _reconcile_transparency(cfg, worker_status),
        # ✅ STATE-PERSIST-V5 — شفافية الاستمرارية في عقد /status نفسه:
        "persistence": st.state_backup_info(),
        "time": {"now_ms": st.now_ms(), "iso": _iso_ms(st.now_ms())},
    }
    return ok_data(data)


# ===========================================================================
# 2) POST /engine/{action} — start · stop · restart
# ===========================================================================
@router.post("/engine/{action}", status_code=202,
             summary="تشغيل/إيقاف/إعادة تشغيل محرك التنفيذ الآلي 24/7")
async def engine_control(action: str):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.worker import liquidity_auto_worker

    await st.ensure_db()
    action = (action or "").strip().lower()
    if action not in ("start", "stop", "restart"):
        raise AppError(
            "MALFORMED_REQUEST",
            f"action غير مدعوم: {action!r} — المتوقع start·stop·restart",
        )

    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        if action == "start":
            cfg.engine_enabled = True
            cfg.engine_started_at = st._utcnow()
            liquidity_auto_worker.start()
        elif action == "stop":
            # إيقاف التنفيذ الآلي الجديد — حلقة المطابقة تستمر (أمان المفتوحة)
            cfg.engine_enabled = False
        else:  # restart
            liquidity_auto_worker.stop()
            liquidity_auto_worker.start()
            if cfg.engine_started_at is None:
                cfg.engine_started_at = st._utcnow()
        await session.commit()
        enabled = bool(cfg.engine_enabled)

    return ok_data(
        {
            "action": action,
            "engine_enabled": enabled,
            "worker_running": bool(liquidity_auto_worker.running),
            "note": (
                "إيقاف المحرك يوقف الدخول الجديد فقط — مراقبة المراكز المفتوحة "
                "والمطابقة مع بايننس تستمر 24/7 لأمان أموالك"
            )
            if action == "stop"
            else "المحرك يعمل الآن",
        },
        status_code=202,
    )


# ===========================================================================
# 3) الحسابات — GET/POST /accounts
# ===========================================================================
def _account_public(acc) -> Dict[str, Any]:
    from app.liquidity_auto import storage as st

    return {
        "id": int(acc.id),
        "name": acc.name,
        "exchange": acc.exchange,
        "is_testnet": bool(acc.is_testnet),
        "api_key_masked": acc.api_key_masked,   # السر لا يُعاد أبداً
        "enabled": bool(acc.enabled),
        "margin_type": acc.margin_type,
        "leverage_mode": acc.leverage_mode,
        "custom_leverage": acc.custom_leverage,
        "margin_usd_per_trade": acc.margin_usd_per_trade,
        "max_slippage_pct": acc.max_slippage_pct,
        "max_open_positions": acc.max_open_positions,
        "auto_bump_min_notional": bool(acc.auto_bump_min_notional),
        "max_notional_per_trade_usd": acc.max_notional_per_trade_usd,
        "last_balance_usdt": acc.last_balance_usdt,
        "last_available_usdt": acc.last_available_usdt,
        "last_sync_at": st.dt_to_iso(acc.last_sync_at),
        "last_error": acc.last_error,
        "created_at": st.dt_to_iso(acc.created_at),
        "updated_at": st.dt_to_iso(acc.updated_at),
    }


@router.get("/accounts", summary="عرض الحسابات المربوطة (بمفتاح مقنّع فقط)")
async def accounts_list():
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        rows = (
            await session.execute(
                select(st.LiqAutoAccount).order_by(st.LiqAutoAccount.id.desc())
            )
        ).scalars().all()
        accounts = [_account_public(a) for a in rows]
    return ok_data({"accounts": accounts, "count": len(accounts)})


@router.post("/accounts", status_code=201, summary="إضافة حساب Testnet أو Live جديد")
async def accounts_create(req: Request):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.crypto import encrypt_pair, mask_key
    from app.liquidity_auto.schemas import AccountCreateRequest

    await st.ensure_db()
    try:
        payload = await req.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    try:
        body = AccountCreateRequest(**payload)
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"حقول الحساب غير صالحة: {exc}")

    key_enc, secret_enc = encrypt_pair(body.api_key, body.api_secret)
    maker = st.session_maker()
    async with maker() as session:
        acc = st.LiqAutoAccount(
            name=body.name,
            is_testnet=bool(body.is_testnet),
            api_key_enc=key_enc,
            api_secret_enc=secret_enc,
            api_key_masked=mask_key(body.api_key),
            enabled=bool(body.enabled),
            margin_usd_per_trade=body.margin_usd_per_trade,
            max_slippage_pct=body.max_slippage_pct,
            max_open_positions=body.max_open_positions,
            auto_bump_min_notional=body.auto_bump_min_notional,
            leverage_mode=body.leverage_mode,
            custom_leverage=body.custom_leverage,
            max_notional_per_trade_usd=body.max_notional_per_trade_usd,
        )
        session.add(acc)
        await session.commit()
        await session.refresh(acc)
        public = _account_public(acc)
    # ✅ STATE-PERSIST-V5: ربط حساب = حدث مهم ⇐ نسخة احتياطية
    st.request_state_backup()
    return ok_data({"account": public, "note": "المفاتيح مشفرة Fernet — السر لا يُعاد أبداً"},
                   status_code=201)


# ===========================================================================
# 4) PUT/DELETE /accounts/{id}
# ===========================================================================
async def _get_account_or_404(session, account_id: int):
    from app.liquidity_auto import storage as st

    acc = (
        await session.execute(
            select(st.LiqAutoAccount).where(st.LiqAutoAccount.id == int(account_id))
        )
    ).scalar_one_or_none()
    if acc is None:
        raise AppError("EXEC_ACCOUNT_NOT_FOUND", f"لا يوجد حساب برقم {account_id}")
    return acc


@router.put("/accounts/{account_id}", summary="تعديل إعدادات الحساب أو تدوير المفاتيح")
async def accounts_update(account_id: int, req: Request):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.crypto import encrypt_pair, mask_key
    from app.liquidity_auto.schemas import AccountUpdateRequest

    await st.ensure_db()
    try:
        payload = await req.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    try:
        body = AccountUpdateRequest(**(payload or {}))
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"حقول التعديل غير صالحة: {exc}")

    maker = st.session_maker()
    async with maker() as session:
        acc = await _get_account_or_404(session, account_id)
        changes = body.model_dump(exclude_unset=True, exclude_none=True)
        # تدوير المفاتيح إن وُجدت (يستبدل المشفر القديم)
        new_key = changes.pop("api_key", None)
        new_secret = changes.pop("api_secret", None)
        if new_key and new_secret:
            acc.api_key_enc, acc.api_secret_enc = encrypt_pair(new_key, new_secret)
            acc.api_key_masked = mask_key(new_key)
        elif new_key or new_secret:
            raise AppError("MALFORMED_REQUEST", "يجب إرسال api_key و api_secret معاً عند التدوير")
        for k, v in changes.items():
            setattr(acc, k, v)
        await session.commit()
        await session.refresh(acc)
        public = _account_public(acc)
    # ✅ STATE-PERSIST-V5: تدوير مفاتيح/تعديل حساب = حدث مهم ⇐ نسخة
    st.request_state_backup()
    return ok_data({"account": public, "applied": True})


@router.delete("/accounts/{account_id}", summary="حذف حساب (المفاتيح تُمسح فيزيائياً)")
async def accounts_delete(account_id: int):
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        acc = await _get_account_or_404(session, account_id)
        # مسح فيزيائي للمفاتيح ثم حذف الصف (سجل الصفقات يبقى للشفافية)
        acc.api_key_enc = ""
        acc.api_secret_enc = ""
        acc.api_key_masked = ""
        acc.enabled = False
        await session.commit()
        name = acc.name
        await session.delete(acc)
        await session.commit()
    # ✅ STATE-PERSIST-V5: حذف حساب = حدث مهم ⇐ نسخة
    st.request_state_backup()
    return ok_data({"deleted": int(account_id), "name": name,
                    "note": "حُذف الحساب ومسحت مفاتيحه — سجل صفقاته محفوظ للشفافية"})


# ===========================================================================
# ✅ STATE-PERSIST-V5 — مجموعة نقاط الحالة (التصدير/الاستيراد/النسخ)
# ===========================================================================
@router.get("/state/export", summary="تنزيل نسخة JSON كاملة من كل الحالة (إعدادات+حسابات مشفرة+صفقات+أرشيف)")
async def state_export(download: bool = Query(False, description="true ⇐ مرفق ملف قابل للتنزيل")):
    from app.liquidity_auto import storage as st
    from fastapi.responses import JSONResponse

    await st.ensure_db()
    payload = await st.export_state()
    if not download:
        return ok_data(payload)
    stamp = (payload.get("meta") or {}).get("exported_at", "").replace(":", "").replace("-", "")
    fname = f"liq-auto-state-{stamp[:15] or 'now'}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/state/import", summary="استرجاع نسخة مصدّرة — نفس بنك مخرجات /state/export")
async def state_import(req: Request):
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    try:
        payload = await req.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    if not isinstance(payload, dict):
        raise AppError("MALFORMED_REQUEST", "المتوقع كائن JSON — مخرجات GET /state/export")
    # ✅ قبول الصيغ الثلاث: مخرجات /state/export كما نُزّلت (مظروف {ok,data})
    # أو غلاف {state:{…}} أو الحالة مباشرة {config,accounts,trades,retest}
    if isinstance(payload.get("data"), dict) and "config" in payload["data"]:
        payload = payload["data"]
    elif isinstance(payload.get("state"), dict):
        payload = payload["state"]
    try:
        result = await st.import_state(payload)
    except ValueError as exc:
        raise AppError("MALFORMED_REQUEST", str(exc))
    return ok_data({**result,
                    "note": "استُرجعت الحالة — الإعدادات وحالة المحرك كما كانت لحظة التصدير"})


@router.post("/state/backup", summary="فرض نسخة احتياطية فورية (تدوير تولد-2)")
async def state_backup():
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    info = st.force_state_backup()
    if not info.get("ok"):
        raise AppError("MALFORMED_REQUEST", "فشلت كتابة النسخة — انظر سجلات uvicorn")
    return ok_data(info)


# ===========================================================================
# 5) POST /accounts/{id}/test — اختبار اتصال حقيقي بـ Binance Futures
# ===========================================================================
@router.post("/accounts/{account_id}/test",
             summary="اختبار اتصال حقيقي: wallet_balance · available_balance · futures_symbols_count")
async def accounts_test(account_id: int):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.binance_futures_client import (
        BinanceFuturesClient,
        BinanceFuturesError,
    )
    from app.liquidity_auto.crypto import decrypt_pair

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        acc = await _get_account_or_404(session, account_id)
        api_key, api_secret = decrypt_pair(acc.api_key_enc, acc.api_secret_enc)
        if not api_key or not api_secret:
            raise AppError("MALFORMED_REQUEST",
                           "مفاتيح الحساب غير قابلة لفك التشفير — أعد حفظ المفاتيح")
        name, is_testnet = acc.name, bool(acc.is_testnet)

    client = BinanceFuturesClient(api_key, api_secret, "testnet" if is_testnet else "live")
    try:
        symbols_count = await client.futures_symbols_count()
        balance = await client.get_balance()
    except BinanceFuturesError as exc:
        async with maker() as session:
            acc = await _get_account_or_404(session, account_id)
            acc.last_error = f"اختبار الاتصال فشل: [{exc.code}] {exc.msg}"[:500]
            await session.commit()
        raise AppError("MALFORMED_REQUEST",
                       f"اختبار الاتصال بـ Binance Futures فشل: [{exc.code}] {exc.msg}")
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"اختبار الاتصال فشل: {exc}")
    finally:
        await client.close()

    async with maker() as session:
        acc = await _get_account_or_404(session, account_id)
        acc.last_balance_usdt = balance.get("wallet_usdt")
        acc.last_available_usdt = balance.get("available_usdt")
        acc.last_sync_at = st._utcnow()
        acc.last_error = None
        await session.commit()

    return ok_data({
        "account_id": int(account_id),
        "name": name,
        "is_testnet": is_testnet,
        "wallet_balance": balance.get("wallet_usdt"),
        "available_balance": balance.get("available_usdt"),
        "futures_symbols_count": int(symbols_count),
        "ok": True,
    })


# ===========================================================================
# 6) GET/PUT /config — إعدادات المحركات الثلاثة
# ===========================================================================
def _config_public(cfg) -> Dict[str, Any]:
    return {
        "account_id": cfg.account_id,
        "sim_side_mode": cfg.sim_side_mode,
        "long": {
            "enabled": bool(cfg.long_enabled),
            "auto_execute": bool(cfg.long_auto_execute),
            "tp_pct": cfg.long_tp_pct,
            "sl_pct": cfg.long_sl_pct,
            "tp_roe_pct": getattr(cfg, "long_tp_roe_pct", None),
            "timeframe": cfg.long_timeframe,
            "signal_type": cfg.long_signal_type,
            "min_vol_ratio": cfg.long_min_vol_ratio,
            "max_vol_ratio": cfg.long_max_vol_ratio,
            "min_candle_usd_vol": cfg.long_min_candle_usd_vol,
            "min_launch_ext_pct": cfg.long_min_launch_ext_pct,
            "max_launch_ext_pct": cfg.long_max_launch_ext_pct,
            "gate_filter": cfg.long_gate_filter,
            "hide_stables": bool(cfg.long_hide_stables),
            "hide_stocks": bool(cfg.long_hide_stocks),
        },
        "short": {
            "enabled": bool(cfg.short_enabled),
            "auto_execute": bool(cfg.short_auto_execute),
            "tp_pct": cfg.short_tp_pct,
            "sl_pct": cfg.short_sl_pct,
            "tp_roe_pct": getattr(cfg, "short_tp_roe_pct", None),
            "min_vol_ratio": cfg.short_min_vol_ratio,
            "min_launch_ext_pct": cfg.short_min_launch_ext_pct,
            "require_no_struct": bool(cfg.short_require_no_struct),
        },
        "retest": {
            "enabled": bool(cfg.retest_enabled),
            "auto_execute": bool(cfg.retest_auto_execute),
            "timeframe": cfg.retest_timeframe,
            "timeframes": list(cfg.retest_timeframes or []),
            "scan_interval_min": cfg.retest_scan_interval_min,
            "entry_mode": cfg.retest_entry_mode,
            "golden_only": bool(cfg.retest_golden_only),
            "tp_pct": cfg.retest_tp_pct,
            "sl_pct": cfg.retest_sl_pct,
            "tp_roe_pct": getattr(cfg, "retest_tp_roe_pct", None),
        },
        "engine_enabled": bool(cfg.engine_enabled),
        # ✅ QUIET-POLL-V5.1: فاصل نداءات المطابقة على بايننس (ثانية) —
        # قابل للتعديل من الواجهة [5..300]. كان ثابتاً 6ث.
        "reconcile_interval_sec": int(cfg.reconcile_interval_sec or 45),
        # ✅ RM1-FUTURES-V1 — عقد مصدر RADAR-RM1-2545 + الجني الجزئي والتريلينق
        "rm1_2545_enabled": bool(getattr(cfg, "rm1_2545_enabled", False)),
        "rm1_partial_tp_levels": list(
            getattr(cfg, "rm1_partial_tp_levels", None) or [
                {"profit_pct": 5.0, "close_pct": 25.0},
                {"profit_pct": 10.0, "close_pct": 25.0},
                {"profit_pct": 15.0, "close_pct": 25.0},
            ]
        ),
        "rm1_trailing_stop_pct": float(getattr(cfg, "rm1_trailing_stop_pct", None) or 10.0),
    }


@router.get("/config", summary="قراءة إعدادات المحركات الثلاثة (غربال LONG · شورت SHORT · فيبو)")
async def config_get():
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        return ok_data({"config": _config_public(cfg)})


@router.put("/config", summary="تحديث الإعدادات (يسري في النبضة التالية — 100% مثل الواجهة)")
async def config_put(req: Request):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.schemas import SIEVE_PRESETS, ConfigUpdateRequest

    await st.ensure_db()
    try:
        payload = await req.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    try:
        body = ConfigUpdateRequest(**(payload or {}))
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"حقول الإعدادات غير صالحة: {exc}")

    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    preset_name = changes.pop("preset", None)
    if preset_name:
        changes.update(SIEVE_PRESETS[preset_name])

    # ✅ TP-ROE1: القيمة 0 = تعطيل صريح (تُخزن NULL) — إذ exclude_none
    # لا ينقل null مباشرة عبر السلك. أي قيمة أخرى > 0 تُخزن كما هي.
    for _roe_key in ("long_tp_roe_pct", "short_tp_roe_pct", "retest_tp_roe_pct"):
        if _roe_key in changes and not changes[_roe_key]:
            changes[_roe_key] = None

    # قوائم الفريمات المتسقة: retest_timeframes تقود وretest_timeframe أول عنصر
    if "retest_timeframes" in changes:
        changes["retest_timeframe"] = changes["retest_timeframes"][0]

    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        for k, v in changes.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        await session.commit()
        public = _config_public(cfg)
    # ✅ STATE-PERSIST-V5: تعديل إعدادات من الواجهة = حدث مهم ⇐ نسخة
    st.request_state_backup()
    return ok_data({"config": public, "applied": True,
                    "note": "يسري في النبضة التالية (كل حلقة تقرأ الإعدادات لحظياً)"})


# ===========================================================================
# 7) GET /trades — كل الصفقات + فلاتر + ملخص KPIs
# ===========================================================================
@router.get("/trades", summary="سجل الصفقات (فلاتر source/side/status/symbol) + KPIs")
async def trades_list(
    source: Optional[str] = Query(None, description="sieve_long|sieve_short|fibo_retest"),
    side: Optional[str] = Query(None, description="LONG|SHORT"),
    status: Optional[str] = Query(None, description="open|hit_tp|hit_sl|skipped_*|…"),
    symbol: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        q = select(st.LiqAutoTrade).order_by(st.LiqAutoTrade.id.desc())
        cq = select(func.count()).select_from(st.LiqAutoTrade)
        if source:
            q = q.where(st.LiqAutoTrade.source == source)
            cq = cq.where(st.LiqAutoTrade.source == source)
        if side:
            q = q.where(st.LiqAutoTrade.side == side.upper())
            cq = cq.where(st.LiqAutoTrade.side == side.upper())
        if status:
            q = q.where(st.LiqAutoTrade.status == status)
            cq = cq.where(st.LiqAutoTrade.status == status)
        if symbol:
            q = q.where(st.LiqAutoTrade.symbol == symbol.upper())
            cq = cq.where(st.LiqAutoTrade.symbol == symbol.upper())
        total = int((await session.execute(cq)).scalar() or 0)
        rows = (await session.execute(q.offset(offset).limit(limit))).scalars().all()

        # --- KPIs على كامل السجل (بلا فلاتر — ملخص حقيقي شامل) ---
        all_rows = (await session.execute(select(st.LiqAutoTrade))).scalars().all()
        wins = [t for t in all_rows if t.status == "hit_tp"]
        losses = [t for t in all_rows if t.status in ("hit_sl", "liquidated")]
        gross_win = sum((t.realized_pnl_usd or 0.0) for t in wins if (t.realized_pnl_usd or 0) > 0)
        gross_loss = abs(sum((t.realized_pnl_usd or 0.0) for t in all_rows
                             if (t.realized_pnl_usd or 0) < 0))
        closed = [t for t in all_rows
                  if t.status in ("hit_tp", "hit_sl", "closed_manual", "liquidated")]
        net_pnl = sum((t.realized_pnl_usd or 0.0) for t in closed)
        open_pnl = sum((t.unrealized_pnl_usd or 0.0) for t in all_rows if t.status == "open")
        skipped_count = sum(1 for t in all_rows if str(t.status).startswith("skipped"))

        kpis = {
            "total_trades": len(all_rows),
            "open_count": sum(1 for t in all_rows if t.status == "open"),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / (len(wins) + len(losses)) * 100.0, 2)
            if (len(wins) + len(losses)) > 0 else None,
            "pf": round(gross_win / gross_loss, 4) if gross_loss > 0 else None,
            "net_pnl_usd": round(net_pnl, 6),
            "open_pnl_usd": round(open_pnl, 6),
            "skipped_count": skipped_count,
        }

        items = [_trade_public(t) for t in rows]
    return ok_data(
        {"trades": items, "count": len(items), "kpis": kpis},
        meta=build_meta(total, len(items), (offset // max(1, limit)) + 1, limit),
    )


def _trade_public(t) -> Dict[str, Any]:
    from app.liquidity_auto import storage as st

    return {
        "id": int(t.id),
        "account_id": t.account_id,
        "source": t.source,
        "symbol": t.symbol,
        "side": t.side,
        "timeframe": t.timeframe,
        "signal_label": t.signal_label,
        "is_golden_explosion": t.is_golden_explosion,
        "dedup_key": t.dedup_key,
        "signal_price": t.signal_price,
        "live_price_at_check": t.live_price_at_check,
        "slippage_pct": t.slippage_pct,
        "fill_price": t.fill_price,
        "exit_price": t.exit_price,
        "mark_price": t.mark_price,
        "margin_type": t.margin_type,
        "leverage_used": t.leverage_used,
        "margin_usd": t.margin_usd,
        "notional_usd": t.notional_usd,
        "quantity": t.quantity,
        "tp_pct": t.tp_pct,
        "sl_pct": t.sl_pct,
        "tp_roe_pct": getattr(t, "tp_roe_pct", None),
        "tp_price": t.tp_price,
        "sl_price": t.sl_price,
        "liquidation_price": t.liquidation_price,
        "entry_order_id": t.entry_order_id,
        "tp_order_id": t.tp_order_id,
        "sl_order_id": t.sl_order_id,
        "status": t.status,
        "pnl_pct_on_price": t.pnl_pct_on_price,
        "roe_pct_on_margin": t.roe_pct_on_margin,
        "unrealized_pnl_usd": t.unrealized_pnl_usd,
        "realized_pnl_usd": t.realized_pnl_usd,
        "commission_usd": t.commission_usd,
        "mfe_pct": t.mfe_pct,
        "mae_pct": t.mae_pct,
        "reason_ar": t.reason_ar,
        "strategy_key": getattr(t, "strategy_key", None) or "rm1_v2",
        "strategy_name": getattr(t, "strategy_name", None) or "RM1-V2",
        "risk_state": getattr(t, "risk_state", None),
        "signal_time_ms": t.signal_time_ms,
        "signal_time_iso": st.ms_to_iso(t.signal_time_ms),
        "entry_time_ms": t.entry_time_ms,
        "entry_time_iso": st.ms_to_iso(t.entry_time_ms),
        "exit_time_ms": t.exit_time_ms,
        "exit_time_iso": st.ms_to_iso(t.exit_time_ms),
        "created_at": st.dt_to_iso(t.created_at),
    }


# ===========================================================================
# 8) GET /positions/live — المراكز المفتوحة الآن (لقطة المطابقة أولاً)
# ✅ QUIET-POLL-V5.1: كان كل استطلاع من الواجهة يبني عميلاً جديداً ويطلق
# 3–4 نداءات موقعة على التستنت (time+balance+positionRisk). الآن: يُخدم من
# لقطة آخر دورة مطابقة (ذاكرة المالك أو مرآتها في stats_today — تعبر
# العمليات) — أي عدد استطلاعات = صفر نداءات بايننس. النداء المباشر
# مسار بارد فقط عند غياب لقطة أحدث من 120ث.
# ===========================================================================
#: أقصى عمر للقطة المقبولة لخدمة /positions/live (ثانية)
POSITIONS_SNAPSHOT_MAX_AGE_SEC = 120


@router.get("/positions/live", summary="المراكز المفتوحة الآن مع uPnL وROE (لقطة المطابقة أولاً — صفر نداءات إضافية)")
async def positions_live():
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.worker import liquidity_auto_worker

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        account = await st.get_active_account(session)
        if account is None:
            return ok_data({"positions": [], "count": 0, "note": "لا يوجد حساب مفعّل"})
        open_trades = (
            await session.execute(
                select(st.LiqAutoTrade).where(st.LiqAutoTrade.status == "open")
            )
        ).scalars().all()

    # ✅ QUIET-POLL-V5.1 — المصدر 1: لقطة آخر دورة مطابقة.
    # ذاكرة هذه العملية إن كانت مالكة خيط العامل، وإلا مرآتها في
    # stats_today (كتبها نبض 20ث) — فتخدم أي عملية من العمال.
    with liquidity_auto_worker._status_lock:
        snap = dict(liquidity_auto_worker.status.get("exchange_snapshot") or {})
    if not snap.get("at_ms"):
        async with maker() as session:
            cfg = await st.get_config_row(session)
        snap = dict((cfg.stats_today or {}).get("exchange_snapshot") or {})
    snap_age_s: Optional[int] = None
    if snap.get("at_ms"):
        try:
            snap_age_s = max(0, int((st.now_ms() - int(snap["at_ms"])) // 1000))
        except (TypeError, ValueError):
            snap_age_s = None

    exchange_positions: Dict[str, Dict[str, Any]] = {}
    exchange_upnl_direct_sum: Optional[float] = None
    balance_info: Optional[Dict[str, Any]] = None
    served_from: str
    if snap_age_s is not None and snap_age_s <= POSITIONS_SNAPSHOT_MAX_AGE_SEC:
        # --- خدمة من اللقطة: صفر نداءات بايننس ---
        exchange_positions = {
            str(k): dict(v) for k, v in (snap.get("positions") or {}).items()
        }
        bal = snap.get("balance")
        balance_info = dict(bal) if bal else None
        served_from = "reconcile_snapshot"
    else:
        # --- المسار البارد (كما قبل V5.1): نداء مباشر واحد ---
        from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
        from app.liquidity_auto.crypto import decrypt_pair

        api_key, api_secret = decrypt_pair(account.api_key_enc, account.api_secret_enc)
        client = BinanceFuturesClient(api_key, api_secret,
                                      "testnet" if account.is_testnet else "live")
        try:
            _direct_upnl = 0.0
            _saw_pos_risk = False
            for p in await client.position_risk():
                _saw_pos_risk = True
                if abs(float(p.get("positionAmt", 0.0) or 0.0)) > 0:
                    exchange_positions[str(p.get("symbol"))] = p
                    _direct_upnl += float(p.get("unRealizedProfit", 0.0) or 0.0)
            if _saw_pos_risk:
                exchange_upnl_direct_sum = round(_direct_upnl, 6)
            balance_info = await client.get_balance()
        except Exception as exc:  # noqa: BLE001
            logger.warning("liquidity_auto: جلب المراكز الحية فشل: %s — إرجاع بيانات القاعدة", exc)
        finally:
            await client.close()
        served_from = "exchange_direct"

    # ✅ MULTI-STRAT-UPNL-FIX1: عدّ الاستراتيجيات المفتوحة لكل (رمز، اتجاه) لمنع
    # تكرار وإسناد ربح المركز المُجمّع كاملاً على كل صف استراتيجية منفصل.
    sym_side_counts: Dict[Tuple[str, str], int] = {}
    for _ot in open_trades:
        _k = (str(_ot.symbol), str(_ot.side or "LONG").upper())
        sym_side_counts[_k] = sym_side_counts.get(_k, 0) + 1

    positions: List[Dict[str, Any]] = []
    for t in open_trades:
        side_u = str(t.side or "LONG").upper()
        pos = exchange_positions.get(t.symbol, {})
        mark = float(pos.get("markPrice", 0.0) or 0.0) or t.mark_price
        ex_upnl = float(pos.get("unRealizedProfit", 0.0) or 0.0)
        ex_amt = float(pos.get("positionAmt", 0.0) or 0.0)
        qty = float(t.quantity or 0.0)
        fill_px = float(t.fill_price or 0.0)
        multi_on_sym = sym_side_counts.get((str(t.symbol), side_u), 1) > 1
        qty_differs_from_ex = (
            abs(ex_amt) > 0.0
            and qty > 0.0
            and (abs(abs(ex_amt) - qty) / abs(ex_amt)) > 0.05
        )
        if multi_on_sym or qty_differs_from_ex:
            if mark and fill_px > 0.0 and qty > 0.0:
                _dir_sign = 1.0 if side_u == "LONG" else -1.0
                u_pnl = (float(mark) - fill_px) * qty * _dir_sign
            elif abs(ex_amt) > 0.0 and qty > 0.0 and pos.get("unRealizedProfit") is not None:
                u_pnl = ex_upnl * (qty / abs(ex_amt))
            else:
                u_pnl = float(t.unrealized_pnl_usd or 0.0)
        else:
            if pos and pos.get("unRealizedProfit") is not None:
                u_pnl = ex_upnl
            else:
                u_pnl = float(t.unrealized_pnl_usd or 0.0)

        positions.append({
            "trade_id": int(t.id),
            "symbol": t.symbol,
            "source": t.source,
            "source_ar": {
                "sieve_long": "LONG غربال",
                "sieve_short": "SHORT تصريف",
                "fibo_retest": "💎 اختبار الفيبو",
                "rm1_2545": "🚀 RM1-2545",
            }.get(str(t.source), str(t.source)),
            "side": t.side,
            "is_golden_explosion": t.is_golden_explosion,
            "margin_type": t.margin_type,
            "margin_usd": t.margin_usd,
            "leverage_used": t.leverage_used,
            "notional_usd": t.notional_usd,
            "quantity": t.quantity,
            "signal_price": t.signal_price,
            "fill_price": t.fill_price,
            "slippage_pct": t.slippage_pct,
            "live_mark_price": mark,
            "tp_price": t.tp_price,
            "sl_price": t.sl_price,
            "liquidation_price": float(pos.get("liquidationPrice", 0.0) or 0.0) or t.liquidation_price,
            "pnl_pct_on_price": t.pnl_pct_on_price,
            "roe_pct_on_margin": t.roe_pct_on_margin,
            "unrealized_pnl_usd": round(u_pnl, 6),
            "mfe_pct": t.mfe_pct,
            "mae_pct": t.mae_pct,
            "entry_time_iso": st.ms_to_iso(t.entry_time_ms),
            "exchange_position_amt": ex_amt,
            "strategy_key": getattr(t, "strategy_key", None) or "rm1_v2",
            "strategy_name": getattr(t, "strategy_name", None) or "RM1-V2",
            "risk_state": getattr(t, "risk_state", None),
        })

    # ✅ MULTI-STRAT-UPNL-FIX1: إجمالي الربح العائم الحقيقي للمحفظة بدون تكرار الرمز
    # الأولوية: (1) مجموع positionRisk المباشر في المسار البارد، (2) القيمة المحسوبة في
    # لقطة المطابقة (تغطي Hedge + Isolated + Cross بدقة)، (3) مجموع المراكز الفريدة
    # في exchange_positions، (4) مجموع صفقات الاستراتيجيات غير المكررة.
    if exchange_upnl_direct_sum is not None:
        portfolio_upnl = exchange_upnl_direct_sum
    elif isinstance(balance_info, dict) and balance_info.get("unrealized_pnl_usd") is not None:
        portfolio_upnl = round(float(balance_info.get("unrealized_pnl_usd") or 0.0), 6)
    elif exchange_positions:
        portfolio_upnl = round(
            sum(
                float(p.get("unRealizedProfit", 0.0) or 0.0)
                for p in exchange_positions.values()
                if abs(float(p.get("positionAmt", 0.0) or 0.0)) > 0.0
            ),
            6,
        )
    else:
        portfolio_upnl = round(sum(float(p["unrealized_pnl_usd"] or 0.0) for p in positions), 6)

    if isinstance(balance_info, dict):
        balance_info = dict(balance_info)
        balance_info["unrealized_pnl_usd"] = portfolio_upnl
    else:
        balance_info = {
            "wallet_usdt": account.last_balance_usdt,
            "available_usdt": account.last_available_usdt,
            "unrealized_pnl_usd": portfolio_upnl,
        }

    return ok_data({
        "positions": positions,
        "count": len(positions),
        "balance": balance_info,
        "total_unrealized_pnl_usd": portfolio_upnl,
        "account_id": int(account.id),
        "account_name": account.name,
        "is_testnet": bool(account.is_testnet),
        "fetched_at_ms": st.now_ms(),
        # ✅ QUIET-POLL-V5.1 — إضافي فقط (الواجهة القائمة تتجاهله بأمان):
        "served_from": served_from,
        "snapshot_age_seconds": snap_age_s,
        "snapshot_note": (
            "تُخدم من لقطة آخر دورة مطابقة (صفر نداءات بايننس لهذا الطلب)"
            if served_from == "reconcile_snapshot" else
            "نداء مباشر — لا توجد لقطة حديثة (العامل نائم/متوقف؟)"
        ),
    })


# ===========================================================================
# 9) POST /trades/{id}/close — إغلاق فوري + إلغاء أوامر TP/SL
# ===========================================================================
@router.post("/trades/{trade_id}/close", summary="إغلاق فوري لصفقة مفتوحة وإلغاء TP/SL")
async def trades_close(trade_id: int):
    from app.liquidity_auto import executor, storage as st
    from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
    from app.liquidity_auto.crypto import decrypt_pair

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        trade = (
            await session.execute(
                select(st.LiqAutoTrade).where(st.LiqAutoTrade.id == int(trade_id))
            )
        ).scalar_one_or_none()
        if trade is None:
            raise AppError("EXEC_TRADE_NOT_FOUND", f"لا توجد صفقة برقم {trade_id}")
        if trade.status != "open":
            raise AppError("MALFORMED_REQUEST",
                           f"الصفقة #{trade_id} ليست مفتوحة (حالتها: {trade.status})")
        # حساب الصفقة نفسه (قد يختلف عن الحساب النشط)
        acc = None
        if trade.account_id:
            acc = (
                await session.execute(
                    select(st.LiqAutoAccount).where(st.LiqAutoAccount.id == int(trade.account_id))
                )
            ).scalar_one_or_none()
        if acc is None:
            acc = await st.get_active_account(session)
        if acc is None:
            raise AppError("MALFORMED_REQUEST", "لا يوجد حساب لتنفيذ الإغلاق")
        api_key, api_secret = decrypt_pair(acc.api_key_enc, acc.api_secret_enc)

    client = BinanceFuturesClient(api_key, api_secret,
                                  "testnet" if acc.is_testnet else "live")
    try:
        async with maker() as session:
            trade = (
                await session.execute(
                    select(st.LiqAutoTrade).where(st.LiqAutoTrade.id == int(trade_id))
                )
            ).scalar_one()
            result = await executor.close_trade_manual(session, trade, client)
    finally:
        await client.close()
    # ✅ STATE-PERSIST-V5: إغلاق صفقة = حدث مهم ⇐ نسخة
    st.request_state_backup()
    return ok_data({"result": dict(result), "trade_id": int(trade_id)})


# ===========================================================================
# 10) POST /trades/close-all — زر طوارئ إغلاق الكل
# ===========================================================================
@router.post("/trades/close-all", summary="طوارئ: إغلاق كل المراكز فوراً وإلغاء كل الأوامر")
async def trades_close_all():
    from app.liquidity_auto import executor, storage as st
    from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
    from app.liquidity_auto.crypto import decrypt_pair

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        account = await st.get_active_account(session)
        if account is None:
            raise AppError("MALFORMED_REQUEST", "لا يوجد حساب مفعّل")
        api_key, api_secret = decrypt_pair(account.api_key_enc, account.api_secret_enc)

    client = BinanceFuturesClient(api_key, api_secret,
                                  "testnet" if account.is_testnet else "live")
    try:
        async with maker() as session:
            account = await st.get_active_account(session)
            summary = await executor.close_all_positions(session, client, account)
    finally:
        await client.close()
    # ✅ STATE-PERSIST-V5: طوارئ إغلاق الكل = حدث مهم ⇐ نسخة
    st.request_state_backup()
    return ok_data(summary)


# ===========================================================================
# 10.5) ✅ MANUAL-EXEC-V5.2 — POST /signals/execute (تنفيذ يدوي فوري)
# ===========================================================================
def _f_opt(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


async def _fetch_gs1_rows_for_manual(
    timeframe: str, signal_type: str, age_minutes: int,
) -> List[Dict[str, Any]]:
    """جلب أحداث G-S1 الحية من ماسح السيولة القائم — قراءة فقط حرفياً.

    نفس نداء حلقة الغربال (نفس النقطة ونفس النافذة) — صفر تعديل على الماسح.
    """
    import httpx

    from app.liquidity_auto.worker import INTERNAL_API_BASE

    url = f"{INTERNAL_API_BASE}/api/v1/radar/liquidity/live"
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
        resp = await client.get(url, params={
            "timeframe": str(timeframe),
            "signal_type": str(signal_type),
            "age_minutes": int(age_minutes),
            "sort_by": "newest",
            "page": 1,
            "page_size": 100,
        })
        resp.raise_for_status()
        payload = resp.json()
    data = (payload or {}).get("data") or {}
    return list(data.get("rows") or [])


class _AccountSlippageView:
    """غلاف قراءة فقط للحساب — يتجاوز حارس الانزلاق بقرار يدوي صريح.

    المنفّذ لا يكتب في الحساب أبداً (قراءة فقط — مثبت بالفحص) لذا هذا
    الغلاف آمن: يعرض max_slippage_pct مرفوعاً لهذه الصفقة وحدها دون
    لمس إعدادات الحساب المخزنة.
    """

    def __init__(self, account: Any, max_slippage_pct: float) -> None:
        object.__setattr__(self, "_account", account)
        object.__setattr__(self, "_slip", float(max_slippage_pct))

    def __getattr__(self, item: str) -> Any:
        return getattr(self._account, item)

    @property
    def max_slippage_pct(self) -> float:
        return self._slip

    @property
    def id(self) -> int:
        return int(self._account.id)


@router.post(
    "/signals/execute", status_code=201,
    summary="✅ تنفيذ يدوي فوري لأقرب إشارة G-S1 (SHORT/LONG) مع TP/SL على البورصة",
)
async def signals_execute_manual(req: Request):
    """يدوياً: خُذ أقرب حدث G-S1 حي (أو مؤهلاً عبر غربال الاتجاه) ونفّذه
    الآن عبر منفّذ الخطوات الثماني نفسه — دخول MARKET + أمرا TP/SL
    مرتاحان على المنصة تنفّذهما بايننس. فضاء dedup مستقل (manual_*)
    فيجوز إعادة محاولة إشارة قُفزت تلقائياً (skipped_slippage مثلاً).
    """
    from app.liquidity_auto import executor as exec_mod
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
    from app.liquidity_auto.crypto import decrypt_pair
    from app.liquidity_auto.schemas import ManualExecuteRequest
    from app.liquidity_auto.sieve_engine import (
        SignalCandidate,
        candle_usd_vol,
        evaluate_sieve_long,
        evaluate_sieve_short,
        launch_ext_pct,
        sieve_fetch_age_minutes,
    )
    from app.liquidity_auto.worker import liquidity_auto_worker

    await st.ensure_db()
    try:
        payload = await req.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    try:
        body = ManualExecuteRequest(**(payload or {}))
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"حقول الطلب غير صالحة: {exc}")

    side = body.side.strip().lower()
    side_upper = "SHORT" if side == "short" else "LONG"

    # جلسة واحدة تظل حية حتى نهاية التنفيذ — قراءة خصائص cfg/account
    # بعد commits المنفّذ الداخلية تمر عبر تحديث آمن (لا DetachedInstanceError)
    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        account = await st.get_active_account(session)
        engine_enabled = bool(cfg.engine_enabled)

        if account is None:
            raise AppError(
                "NO_ACTIVE_ACCOUNT",
                "لا يوجد حساب مربوط — اربط حساباً أولاً (الواجهة أو POST /accounts)",
                http_status=409,
            )
        if not bool(account.enabled):
            raise AppError("ACCOUNT_DISABLED", "الحساب النشط معطّل — فعّله من الواجهة",
                             http_status=409)

        # --- اختيار الحدث: نفس نافذة الغربال من ماسح السيولة القائم ---
        tf = str(cfg.long_timeframe or "15m")
        sig_type = str(cfg.long_signal_type or "S1")
        try:
            rows = await _fetch_gs1_rows_for_manual(
                tf, sig_type, sieve_fetch_age_minutes(tf),
            )
        except Exception as exc:  # noqa: BLE001
            raise AppError("GS1_FETCH_FAILED",
                           f"تعذّر جلب أحداث G-S1 من الماسح: {exc}",
                           http_status=502)

        if body.symbol:
            wanted = body.symbol.strip().upper()
            rows = [r for r in rows
                    if str(r.get("symbol") or "").upper() == wanted]
            if not rows:
                raise AppError(
                    "SIGNAL_NOT_FOUND",
                    f"لا توجد أحداث G-S1 حية للرمز {wanted} ضمن نافذة الجلب",
                    http_status=404,
                )
        if not rows:
            raise AppError(
                "NO_LIVE_SIGNALS",
                "لا توجد أحداث G-S1 حية الآن ضمن نافذة الجلب — انتظر إغلاق الشمعة القادمة",
                http_status=404,
            )

        chosen_row: Dict[str, Any] = rows[0]
        qualified_via_sieve = False
        if body.respect_sieve:
            evaluator = (evaluate_sieve_short if side == "short"
                         else evaluate_sieve_long)
            for r in rows:
                if evaluator(r, cfg) is not None:
                    chosen_row = r
                    qualified_via_sieve = True
                    break
            if not qualified_via_sieve:
                raise AppError(
                    "NO_QUALIFIED_SIGNAL",
                    "لا توجد إشارة مؤهلة عبر غربال الـ"
                    + ("شورت (هيكل✗ + سيولة + تمدد)" if side == "short"
                       else "لونق (الغربال المشدد)")
                    + " ضمن الأحداث الحية — جرّب respect_sieve=false "
                      "لتنفيذ أحدث حدث كما هو",
                    http_status=404,
                )

        symbol = str(chosen_row.get("symbol") or "").upper()
        signal_price = _f_opt(chosen_row.get("signal_price"))
        try:
            candle_time = int(chosen_row.get("candle_time") or 0)
        except (TypeError, ValueError):
            candle_time = 0
        if (not symbol or signal_price is None or signal_price <= 0
                or candle_time <= 0):
            raise AppError("SIGNAL_INVALID",
                           "الحدث المختار بلا رمز/سعر/زمن صالحين",
                           http_status=400)

        # --- بناء المرشّح بمصدر يدوي مستقل (فضاء dedup خاص) ------------
        cfg_tp = (_f_opt(cfg.short_tp_pct if side == "short"
                         else cfg.long_tp_pct) or 10.0)
        cfg_sl = (_f_opt(cfg.short_sl_pct if side == "short"
                         else cfg.long_sl_pct) or 7.0)
        # ✅ TP-ROE1: هدف ROE اليدوي — body أولاً (تجاوز لهذه الصفقة فقط)،
        # وإلا إعداد المحرك (short/long حسب الاتجاه). 0/None ⇐ من الإعداد.
        cfg_roe = _f_opt(
            getattr(cfg, "short_tp_roe_pct" if side == "short"
                    else "long_tp_roe_pct", None)
        )
        manual_roe = _f_opt(getattr(body, "tp_roe_pct", None))
        eff_roe = manual_roe if (manual_roe is not None and manual_roe > 0) else cfg_roe
        candidate = SignalCandidate(
            source=f"manual_{side}",
            symbol=symbol,
            side=side_upper,
            signal_price=float(signal_price),
            signal_time_ms=int(candle_time),
            tp_pct=float(body.tp_pct) if body.tp_pct is not None else float(cfg_tp),
            sl_pct=float(body.sl_pct) if body.sl_pct is not None else float(cfg_sl),
            tp_roe_pct=(eff_roe if (eff_roe is not None and eff_roe > 0) else None),
            timeframe=str(chosen_row.get("timeframe") or tf),
            signal_label=(
                f"🧯 تنفيذ يدوي — G-{chosen_row.get('signal') or 'S1'} "
                + ("شورت" if side == "short" else "لونق")
            ),
            # مفتاح فريد لكل محاولة يدوية — إعادة المحاولة بعد قفزة انزلاق
            # مشروعة (الحماية الفعلية: فحص المركز المفتوح + حارس البورصة)
            dedup_suffix=str(st.now_ms()),
            vol_ratio=_f_opt(chosen_row.get("vol_ratio")),
            candle_usd_vol=candle_usd_vol(chosen_row),
            launch_ext_pct=launch_ext_pct(chosen_row),
            gates=dict(chosen_row.get("gates") or {}),
            extra={
                "detected_at": chosen_row.get("detected_at"),
                "volume": _f_opt(chosen_row.get("volume")),
                "ref_vol": _f_opt(chosen_row.get("ref_vol")),
                "launch_line": _f_opt(chosen_row.get("launch_line")),
                "manual": True,
                "respect_sieve": bool(body.respect_sieve),
                "qualified_via_sieve": bool(qualified_via_sieve),
            },
        )

        # --- التنفيذ عبر منفّذ الخطوات الثماني نفسه --------------------
        exec_account: Any = account
        if body.ignore_slippage:
            exec_account = _AccountSlippageView(account, 100.0)

        api_key, api_secret = decrypt_pair(
            account.api_key_enc, account.api_secret_enc,
        )
        client = BinanceFuturesClient(
            api_key, api_secret, "testnet" if account.is_testnet else "live",
        )
        try:
            result = await exec_mod.execute_signal(
                candidate, session, client, exec_account, cfg,
            )
        finally:
            await client.close()

        status = str(result.get("status", ""))
        if status == "error":
            liquidity_auto_worker._bump_today("errors")
        elif status.startswith("skipped"):
            liquidity_auto_worker._bump_today("skipped")
        elif status in ("open", "closed_manual", "hit_tp", "hit_sl"):
            liquidity_auto_worker._bump_today("executed")
        # ✅ STATE-PERSIST-V5: تنفيذ يدوي (نجح أو قُفز) = حدث مهم ⇐ نسخة
        st.request_state_backup()

        trade_public = None
        trade_id = result.get("trade_id")
        if trade_id is not None:
            trade = await session.get(st.LiqAutoTrade, int(trade_id))
            if trade is not None:
                trade_public = _trade_public(trade)

    return ok_data(
        {
            "result": {
                "status": status,
                "reason_ar": result.get("reason_ar"),
                "slippage_pct": result.get("slippage_pct"),
            },
            "trade": trade_public,
            "signal": {
                "symbol": symbol,
                "side": side_upper,
                "signal_price": float(signal_price),
                "candle_time_ms": int(candle_time),
                "vol_ratio": _f_opt(chosen_row.get("vol_ratio")),
                "launch_ext_pct": launch_ext_pct(chosen_row),
                "qualified_via_sieve": bool(qualified_via_sieve),
                "detected_at": chosen_row.get("detected_at"),
            },
            "engine_enabled": engine_enabled,
            "note": (
                "تنفيذ يدوي — لا يغيّر إعدادات التشغيل الآلي؛ حلقة المطابقة "
                "تتابع المركز وأوامر TP/SL مثل أي صفقة آلية"
            ),
        },
        status_code=201,
    )


# ===========================================================================
# 11) GET /retest/snapshot — أرشيف راصد اختبار الفيبو 24/7
# ===========================================================================
def _snapshot_public(s) -> Dict[str, Any]:
    from app.liquidity_auto import storage as st

    return {
        "id": int(s.id),
        "timeframe": s.timeframe,
        "symbol": s.symbol,
        "stage": s.stage,
        "is_golden_explosion": bool(s.is_golden_explosion),
        "archived_only": bool(s.archived_only),
        "cancel_reason": s.cancel_reason,
        "launch_line": s.launch_line,
        "launch_source_tf": s.launch_source_tf,
        "current_price": s.current_price,
        "dist_from_launch_pct": s.dist_from_launch_pct,
        "first_peak_price": s.first_peak_price,
        "first_peak_pct": s.first_peak_pct,
        "retest_low_price": s.retest_low_price,
        "retest_depth_pct": s.retest_depth_pct,
        "bounce_from_retest_pct": s.bounce_from_retest_pct,
        "initial_vol_mult": s.initial_vol_mult,
        "has_initial_liquidity": s.has_initial_liquidity,
        "held_fibo_floor": s.held_fibo_floor,
        "score": s.score,
        "first_break_time_ms": s.first_break_time_ms,
        "first_break_time_iso": st.ms_to_iso(s.first_break_time_ms),
        "retest_time_ms": s.retest_time_ms,
        "retest_time_iso": st.ms_to_iso(s.retest_time_ms),
        "retest_low_time_ms": s.retest_low_time_ms,
        "rebreak_time_ms": s.rebreak_time_ms,
        "rebreak_time_iso": st.ms_to_iso(s.rebreak_time_ms),
        "confirmed_entry": s.confirmed_entry_json,
        "early_entry": s.early_entry_json,
        "first_seen_at_ms": s.first_seen_at_ms,
        "last_seen_at_ms": s.last_seen_at_ms,
        "since_seen_min": int(max(0, (st.now_ms() - int(s.last_seen_at_ms or 0)) / 60000)),
    }


@router.get("/retest/snapshot", summary="أرشيف راصد اختبار الفيبو المحفوظ 24/7 في الباك-إند")
async def retest_snapshot(
    tf: str = Query("1h", description="15m|30m|1h|all"),
    stage: Optional[str] = Query(None, description="rebreak_now|retesting_now|first_breakout"),
    golden: Optional[bool] = Query(None, description="فقط 💎 امتياز انفجار"),
    symbol: Optional[str] = Query(None),
    include_archived: bool = Query(False, description="تضمين الأنماط المؤرشفة/الملغاة"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    from app.liquidity_auto import storage as st

    await st.ensure_db()
    maker = st.session_maker()
    async with maker() as session:
        q = select(st.LiqRetestSnapshot).order_by(
            st.LiqRetestSnapshot.archived_only.asc(),
            st.LiqRetestSnapshot.rebreak_time_ms.desc().nullslast(),
            st.LiqRetestSnapshot.retest_time_ms.desc().nullslast(),
            st.LiqRetestSnapshot.first_break_time_ms.desc(),
        )
        cq = select(func.count()).select_from(st.LiqRetestSnapshot)
        if tf != "all":
            q = q.where(st.LiqRetestSnapshot.timeframe == tf)
            cq = cq.where(st.LiqRetestSnapshot.timeframe == tf)
        if stage:
            q = q.where(st.LiqRetestSnapshot.stage == stage)
            cq = cq.where(st.LiqRetestSnapshot.stage == stage)
        if golden is not None:
            q = q.where(st.LiqRetestSnapshot.is_golden_explosion == bool(golden))
            cq = cq.where(st.LiqRetestSnapshot.is_golden_explosion == bool(golden))
        if symbol:
            q = q.where(st.LiqRetestSnapshot.symbol == symbol.upper())
            cq = cq.where(st.LiqRetestSnapshot.symbol == symbol.upper())
        if not include_archived:
            q = q.where(st.LiqRetestSnapshot.archived_only == False)  # noqa: E712
            cq = cq.where(st.LiqRetestSnapshot.archived_only == False)  # noqa: E712
        total = int((await session.execute(cq)).scalar() or 0)
        rows = (await session.execute(q.offset(offset).limit(limit))).scalars().all()
        cfg = await st.get_config_row(session)
        scan_marks = cfg.last_retest_scan_at or {}
        items = [_snapshot_public(s) for s in rows]

        # KPIs خفيفة للأرشيف المعروض
        golden_count = sum(1 for s in rows if s.is_golden_explosion)

    return ok_data(
        {
            "snapshots": items,
            "count": len(items),
            "golden_count": golden_count,
            "last_scan": {
                tf_key: {"at_ms": v.get("at_ms"), "at_iso": st.ms_to_iso(v.get("at_ms"))}
                for tf_key, v in scan_marks.items()
            },
        },
        meta=build_meta(total, len(items), (offset // max(1, limit)) + 1, limit),
    )


# ===========================================================================
# 12) POST /retest/scan-now — دورة فحص فورية
# ===========================================================================
@router.post("/retest/scan-now", summary="تشغيل دورة فحص فورية لراصد اختبار الفيبو")
async def retest_scan_now(tf: str = Query("1h", description="15m|30m|1h")):
    from app.liquidity_auto import storage as st
    from app.liquidity_auto.worker import liquidity_auto_worker

    await st.ensure_db()
    if tf not in ("15m", "30m", "1h"):
        raise AppError("MALFORMED_REQUEST", f"tf غير مدعوم: {tf!r} — المتوقع 15m · 30m · 1h")

    maker = st.session_maker()
    async with maker() as session:
        cfg = await st.get_config_row(session)
        # مسح هذا الفريم فقط (دورة فورية — حتى لو كان المحرك متوقفاً)
        cfg_scan = cfg
        cfg_scan.retest_timeframes = [tf]
        cfg_scan.retest_timeframe = tf

    summary = await liquidity_auto_worker._retest_scan_tf(cfg_scan, tf)
    return ok_data({
        "tf": tf,
        "symbols_scanned": summary.get("symbols", 0),
        "snapshots_touched": summary.get("snapshots", 0),
        "ran_at_ms": st.now_ms(),
        "ran_at_iso": st.ms_to_iso(st.now_ms()),
        "note": "دورة فورية اكتملت — النتائج في GET /retest/snapshot?tf=" + tf,
    })


# ===========================================================================
# ربط دورة الحياة — الـ3 أسطر الدفاعية في main.py تستدعي هذه الدالة
# ===========================================================================
def attach_liquidity_auto_lifecycle(app) -> None:
    """تغليف lifespan القائم (بلا أي تعديل عليه) لتشغيل/إيقاف العامل 24/7.

    ✅ idempotent: الاستدعاء المتكرر لا يلفّ مرتين.
    ✅ معزول تماماً: أي فشل في هذه الوحدة لا يوقف إقلاع التطبيق أبداً
    (الـ3 أسطر الدفاعية في main.py داخل try/except).
    """
    if getattr(app, "_liq_auto_lifecycle_attached", False):
        return
    try:
        app._liq_auto_lifecycle_attached = True

        from contextlib import asynccontextmanager

        original_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def _liq_auto_lifespan(app_instance):
            # --- startup: إقلاع المحرك 24/7 ---
            worker_error = None
            try:
                from app.liquidity_auto.worker import liquidity_auto_worker

                liquidity_auto_worker.start()
            except Exception as exc:  # noqa: BLE001
                worker_error = str(exc)
                logger.warning("liquidity_auto: إقلاع المحرك فشل (غير قاتل): %s", exc)

            async with original_lifespan(app_instance):
                yield

            # --- shutdown: إيقاف نظيف ---
            try:
                from app.liquidity_auto.worker import liquidity_auto_worker

                liquidity_auto_worker.stop()
            except Exception:  # noqa: BLE001
                logger.warning("liquidity_auto: إيقاف المحرك فشل (غير قاتل)", exc_info=True)

        app.router.lifespan_context = _liq_auto_lifespan
        logger.info("liquidity_auto: دورة الحياة مرفقة (المحرك يعمل 24/7 مع التطبيق)")
    except Exception:  # noqa: BLE001
        logger.exception("liquidity_auto: فشل ربط دورة الحياة (غير قاتل)")


__all__ = ["router", "attach_liquidity_auto_lifecycle"]
