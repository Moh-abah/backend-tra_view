# app/routers/exec.py
"""✅ R70 §13.6/§14 — محرك التنفيذ (EXEC) — 39 نقطة · 33 مساراً (§14.9 + R70FIX5).

الراوتر معزول كلياً تحت /api/v1/exec — لا يستورد من eval/radar أبداً
(قاعدة الاستيراد الحديدي §12.2). قراءة radar_signals فقط (جسر C16).

العقود: C13 (ديمو أولاً + بوابة الحساب الحي) · C14 (أمان المفاتيح —
القناع فقط) · C15 (بوابة المخاطرة) · C17 (مفتاح الإيقاف) · C18 (لا
مصادقة ولا تسجيل أبداً — هوية النظام الدائمة §14.1).

✅ R70FIX5 — تحكم كامل بالحساب (طلب المالك):
  X35 إغلاق مركز (بيتكوين/سولانا/... جزئياً أو كاملاً)
  X36 تصريف أصل من المحفظة (BTC/SOL → USDT)
  X37 الأوامر القائمة الحية من البورصة
  X38 إلغاء أمر بورصة (بعينه أو جماعي — بما فيها أوامر خارج النظام)
  X39 تاريخ الحساب الكامل (سجل النشاط/الدخول + الإحصاءات)
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, or_, select

from app.envelope import (
    AppError,
    build_meta,
    ok_data,
)
from app.models.exec_models import (
    ExecEvent,
    ExecOrder,
    ExecPosition,
    ExecSettings,
    ExecTrade,
    TradingAccount,
)
from app.security.keys import encrypt_pair, mask_key
from app.services.r70_db import r70_session_maker
from app.services.signal_freshness import signal_is_fresh
from app.schemas.exec_dto import (
    AccountCreateRequest,
    AccountUpdateRequest,
    CancelExchangeOrderRequest,
    CloseAssetRequest,
    ClosePositionRequest,
    CredentialsSlotRequest,
    ManualOrderRequest,
    ModeSwitchRequest,
    SignalExecuteRequest,
)

router = APIRouter(tags=["R70 · محرك التنفيذ EXEC"])

LIVE_CONFIRM_PHRASE = "أعتمد-الحساب-الحقيقي"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


async def _get_account(account_id: int) -> TradingAccount:
    maker = r70_session_maker()
    async with maker() as session:
        acc = await session.get(TradingAccount, int(account_id))
        if acc is None or acc.deleted:
            raise AppError("EXEC_ACCOUNT_NOT_FOUND",
                           f"حساب غير موجود: {account_id}")
        return acc


def _account_row(a: TradingAccount) -> Dict:
    return {
        "account_id": int(a.id), "label": a.label, "exchange": a.exchange,
        "mode": a.mode,
        "api_key_masked": (a.testnet_key_masked if a.mode == "testnet"
                           else a.live_key_masked),
        "status": a.status, "permissions": a.permissions or {},
        "balance_snapshot": a.balance_snapshot,
        "auto_execute": bool(a.auto_execute),
        "symbol_allowlist": a.symbol_allowlist or [],
        "symbol_blocklist": a.symbol_blocklist or [],
        "notes": a.notes, "last_check_at": _iso(a.last_check_at),
        "last_check_ok": a.last_check_ok,
        "created_at": _iso(a.created_at),
    }


def _order_row(o: ExecOrder, account_label: str = "") -> Dict:
    from app.services.strategy.live_registry import strategy_display_name
    _sk = str(getattr(o, "strategy_key", None) or "rm1_v2")
    _sn = getattr(o, "strategy_name", None) or strategy_display_name(_sk)
    return {
        "id": int(o.id), "account_id": int(o.account_id),
        "account_label": account_label, "mode": o.mode, "source": o.source,
        "signal_id": o.signal_id, "strategy_key": _sk, "strategy_name": _sn,
        "symbol": o.symbol, "side": o.side,
        "type": o.type, "price": o.price, "quote_amount": o.quote_amount,
        "quantity": o.quantity, "filled_qty": o.filled_qty,
        "avg_fill_price": o.avg_fill_price, "status": o.status,
        "binance_order_id": o.binance_order_id,
        "client_order_id": o.client_order_id,
        "risk_checks": o.risk_checks or [],
        "error_code": o.error_code, "error_message": o.error_message,
        "created_at": _iso(o.created_at), "submitted_at": _iso(o.submitted_at),
        "updated_at": _iso(o.updated_at),
    }


async def _order_labels(session, account_ids: set) -> Dict[int, str]:
    if not account_ids:
        return {}
    rows = (await session.execute(
        select(TradingAccount.id, TradingAccount.label).where(
            TradingAccount.id.in_(account_ids))
    )).fetchall()
    return {int(r[0]): r[1] for r in rows}


async def _account_event(event_type: str, account_id, payload=None, result=None):
    """R70FIX5 — حدث مستوى الحساب في exec_events (تاريخ الدخول/النشاط X39).

    كل فعل ملاك على الحساب يُسجَّل دائماً في سجل التدقيق الدائم:
    إنشاء/تعديل/حذف/فحص/تفعيل/تعطيل/أرصدة/وضع/اعتماد/محفظة.
    """
    from app.engines.exec_supervisor import _event

    maker = r70_session_maker()
    async with maker() as session:
        await _event(session, event_type, account_id=int(account_id),
                     payload=payload, result=result)
        await session.commit()


async def _check_credentials(mode: str, api_key: str, api_secret: str) -> Dict:
    """فحص اتصال فوري إلزامي على عنوان الوضع نفسه (C13/§14.2)."""
    from app.exchanges.binance_client import BinanceClient

    client = BinanceClient(api_key, api_secret, mode)
    try:
        account = await client.get_account()
        balances = [
            {"asset": b["asset"], "free": float(b["free"]), "locked": float(b["locked"])}
            for b in account.get("balances", [])
            if float(b.get("free", 0)) > 0 or float(b.get("locked", 0)) > 0
        ]
        return {
            "ok": True, "balances_count": len(balances),
            "quote_balance": next(
                (b["free"] for b in balances if b["asset"] == "USDT"), None),
            "account_type": account.get("accountType"),
            "can_trade": bool(account.get("canTrade")),
            "permissions": account.get("permissions") or account.get("permissionSets") or [],
        }
    finally:
        await client.close()


# ===========================================================================
# الحسابات (12 نقطة · 10 مسارات)
# ===========================================================================
@router.get("/accounts")
async def list_accounts(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    mode: Optional[str] = Query(None),
):
    """X01 — قائمة الحسابات (القناع لا المفتاح — C14)."""
    maker = r70_session_maker()
    async with maker() as session:
        q = select(TradingAccount).where(TradingAccount.deleted.is_(False))
        if mode:
            q = q.where(TradingAccount.mode == mode)
        rows = (await session.execute(q.order_by(TradingAccount.id.desc()))).scalars().all()
    items = [_account_row(a) for a in rows]
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.post("/accounts", status_code=201)
async def create_account(payload: AccountCreateRequest):
    """X02 — إضافة حساب (فحص اتصال إلزامي فوري — ديمو أولاً C13)."""
    mode = payload.mode or "testnet"
    if mode not in ("testnet", "live"):
        raise AppError("MALFORMED_REQUEST", "mode يجب testnet أو live")
    check = None
    try:
        check = await _check_credentials(mode, payload.api_key, payload.api_secret)
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            "EXEC_ACCOUNT_KEY_INVALID",
            f"فحص الاتصال فشل على {mode} — لا تخزين بلا فحص ناجح",
            detail={"check": {"error": str(exc)[:300], "ok": False}},
        )
    key_enc, secret_enc = encrypt_pair(payload.api_key, payload.api_secret)
    masked = mask_key(payload.api_key)
    maker = r70_session_maker()
    async with maker() as session:
        acc = TradingAccount(
            label=payload.label, exchange="binance", mode=mode,
            status="disabled",  # يولد معطلاً (§13.3)
            permissions={
                "account_type": check.get("account_type"),
                "can_trade": check.get("can_trade"),
            },
            balance_snapshot={
                "ts": _utcnow().isoformat(),
                "balances": [],
                "quote_free": check.get("quote_balance"),
            },
            auto_execute=False, notes=payload.notes,
        )
        if mode == "testnet":
            acc.testnet_api_key_enc = key_enc
            acc.testnet_api_secret_enc = secret_enc
            acc.testnet_key_masked = masked
        else:
            acc.live_api_key_enc = key_enc
            acc.live_api_secret_enc = secret_enc
            acc.live_key_masked = masked
        session.add(acc)
        await session.commit()
        aid = int(acc.id)
    await _account_event("account_created", aid,
                         payload={"label": payload.label, "mode": mode,
                                  "exchange": "binance",
                                  "quote_balance": check.get("quote_balance")},
                         result="created")
    row = _account_row(await _get_account(aid))
    row["check"] = check
    return ok_data(row, status_code=201)


@router.get("/accounts/{account_id}")
async def get_account(account_id: int):
    """X03 — التفصيل (الأرصدة الملتقطة · السياسة · آخر 50 أمراً · الإحصاءات)."""
    acc = await _get_account(account_id)
    maker = r70_session_maker()
    async with maker() as session:
        orders = (await session.execute(
            select(ExecOrder).where(ExecOrder.account_id == int(account_id))
            .order_by(ExecOrder.id.desc()).limit(50)
        )).scalars().all()
        open_positions = (await session.execute(
            select(func.count(ExecPosition.id)).where(
                ExecPosition.account_id == int(account_id),
                ExecPosition.status == "open",
            )
        )).scalar() or 0
        closed_positions = (await session.execute(
            select(func.count(ExecPosition.id)).where(
                ExecPosition.account_id == int(account_id),
                ExecPosition.status == "closed",
            )
        )).scalar() or 0
        realized = (await session.execute(
            select(func.coalesce(func.sum(ExecPosition.realized_pnl), 0.0)).where(
                ExecPosition.account_id == int(account_id))
        )).scalar() or 0.0
    row = _account_row(acc)
    row["orders"] = [_order_row(o, acc.label) for o in orders]
    row["positions_stats"] = {
        "open": int(open_positions), "closed": int(closed_positions),
        "realized_pnl": float(realized),
    }
    return ok_data(row)


@router.put("/accounts/{account_id}")
async def update_account(account_id: int, payload: AccountUpdateRequest):
    """X04 — تعديل (تسمية/سياسة/تلقائي — بلا كسر حالة التفعيل)."""
    await _get_account(account_id)
    maker = r70_session_maker()
    async with maker() as session:
        acc = await session.get(TradingAccount, int(account_id))
        if payload.label is not None:
            acc.label = payload.label
        if payload.notes is not None:
            acc.notes = payload.notes
        if payload.auto_execute is not None:
            acc.auto_execute = bool(payload.auto_execute)
        if payload.symbol_allowlist is not None:
            acc.symbol_allowlist = payload.symbol_allowlist
        if payload.symbol_blocklist is not None:
            acc.symbol_blocklist = payload.symbol_blocklist
        await session.commit()
    await _account_event("account_updated", int(account_id),
                         payload={"label": payload.label is not None,
                                  "auto_execute": payload.auto_execute,
                                  "symbol_policy": payload.symbol_allowlist is not None
                                  or payload.symbol_blocklist is not None,
                                  "notes": payload.notes is not None},
                         result="updated")
    return ok_data(_account_row(await _get_account(account_id)))


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: int):
    """X05 — حذف منطقي (المفعَّل يُرفض · المفاتيح تُمسح فيزيائياً C14)."""
    acc = await _get_account(account_id)
    if acc.status == "enabled":
        raise AppError("EXEC_ACCOUNT_ACTIVE_DELETE_FORBIDDEN",
                       "الحساب مفعَّل — عطّله أولاً")
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.deleted = True
        # مسح فيزيائي للمفتاحين (C14)
        a.testnet_api_key_enc = None
        a.testnet_api_secret_enc = None
        a.live_api_key_enc = None
        a.live_api_secret_enc = None
        a.updated_at = _utcnow()
        await session.commit()
    await _account_event("account_deleted", int(account_id),
                         payload={"label": acc.label, "keys_wiped": True},
                         result="deleted")
    return ok_data({"account_id": int(account_id), "deleted": True,
                    "keys_wiped": True, "deleted_at": _iso(_utcnow())})


@router.post("/accounts/{account_id}/test")
async def test_account(account_id: int):
    """X06 — فحص اتصال يدوي (نداء الأرصدة من عنوان وضع الحساب)."""
    acc = await _get_account(account_id)
    from app.engines.exec_supervisor import exec_engine
    from app.security.keys import decrypt_pair

    if acc.mode == "testnet":
        api_key, api_secret = decrypt_pair(acc.testnet_api_key_enc,
                                            acc.testnet_api_secret_enc)
    else:
        api_key, api_secret = decrypt_pair(acc.live_api_key_enc,
                                            acc.live_api_secret_enc)
    try:
        check = await _check_credentials(acc.mode, api_key, api_secret)
    except Exception as exc:  # noqa: BLE001
        maker = r70_session_maker()
        async with maker() as session:
            a = await session.get(TradingAccount, int(account_id))
            a.last_check_at = _utcnow()
            a.last_check_ok = False
            await session.commit()
        return ok_data({"ok": False, "error": str(exc)[:300],
                        "mode": acc.mode})
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.last_check_at = _utcnow()
        a.last_check_ok = True
        if a.status == "invalid":
            a.status = "disabled"  # فحص ناجح يعيد الأهلية (§13.3)
        await session.commit()
    await _account_event("account_tested", int(account_id),
                         payload={"mode": acc.mode, "balances_count": check.get("balances_count"),
                                  "quote_balance": check.get("quote_balance")},
                         result="ok")
    return ok_data({"ok": True, "mode": acc.mode, **check})


@router.post("/accounts/{account_id}/enable")
async def enable_account(account_id: int):
    """X07 — تفعيل الحساب للتنفيذ."""
    await _get_account(account_id)
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        if a.status == "invalid":
            raise AppError("EXEC_ACCOUNT_INVALID",
                           "الحساب غير صالح — افحصه أولاً (زر الفحص)")
        a.status = "enabled"
        await session.commit()
    await _account_event("account_enabled", int(account_id),
                         payload={"label": a.label}, result="enabled")
    return ok_data({"account_id": int(account_id), "status": "enabled"})


@router.post("/accounts/{account_id}/disable")
async def disable_account(account_id: int):
    """X08 — تعطيل (لا يلغي أوامره القائمة — تُدار حتى حسمها §13.6)."""
    await _get_account(account_id)
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.status = "disabled"
        a.auto_execute = False
        await session.commit()
    await _account_event("account_disabled", int(account_id),
                         payload={"auto_execute": False}, result="disabled")
    return ok_data({"account_id": int(account_id), "status": "disabled"})


@router.get("/accounts/{account_id}/balances")
async def account_balances(account_id: int):
    """X09 — الأرصدة الحية من بايننس (عنوان وضعه) + تحديث اللقطة."""
    acc = await _get_account(account_id)
    from app.engines.exec_supervisor import exec_engine
    from app.security.keys import decrypt_pair

    if acc.mode == "testnet":
        api_key, api_secret = decrypt_pair(acc.testnet_api_key_enc,
                                            acc.testnet_api_secret_enc)
    else:
        api_key, api_secret = decrypt_pair(acc.live_api_key_enc,
                                            acc.live_api_secret_enc)
    from app.exchanges.binance_client import BinanceClient

    client = BinanceClient(api_key, api_secret, acc.mode)
    try:
        balances = await client.get_balances()
    except Exception as exc:  # noqa: BLE001
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل جلب الأرصدة: {str(exc)[:200]}",
                       detail={"binance_code": getattr(exc, "code", None),
                               "binance_msg": str(exc)[:200]})
    finally:
        await client.close()
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.balance_snapshot = {
            "ts": _utcnow().isoformat(), "balances": balances,
            "quote_free": next((b["free"] for b in balances
                                if b["asset"] == "USDT"), None),
        }
        await session.commit()
    await _account_event("account_balances_refreshed", int(account_id),
                         payload={"mode": acc.mode,
                                  "assets_count": len(balances)},
                         result="refreshed")
    return ok_data({"mode": acc.mode, "balances": balances,
                    "snapshot_at": _iso(_utcnow())})


@router.post("/accounts/{account_id}/mode")
async def switch_account_mode(account_id: int, payload: ModeSwitchRequest):
    """X10 — بوابة C13: التحويل إلى live بعبارة تأكيد نصية حرفية."""
    acc = await _get_account(account_id)
    from app.engines.exec_supervisor import exec_engine

    settings = await exec_engine.get_settings()
    if settings.kill_switch_active:
        raise AppError("EXEC_LIVE_FORBIDDEN",
                       "مفتاح الإيقاف نشط — لا تبديل وضع حتى إعادة التسليح")
    if payload.mode == "live":
        if (payload.confirm_phrase or "").strip() != LIVE_CONFIRM_PHRASE:
            raise AppError(
                "EXEC_LIVE_FORBIDDEN",
                "عبارة التأكيد مطلوبة حرفياً: أعتمد-الحساب-الحقيقي",
            )
        if not acc.live_api_key_enc:
            raise AppError("EXEC_LIVE_FORBIDDEN",
                           "خانة الحقيقي بلا اعتماد مفحوص — أضفها أولاً (/credentials)")
        from app.security.keys import decrypt_pair

        api_key, api_secret = decrypt_pair(acc.live_api_key_enc,
                                            acc.live_api_secret_enc)
        try:
            await _check_credentials("live", api_key, api_secret)
        except Exception as exc:  # noqa: BLE001
            raise AppError("EXEC_LIVE_FORBIDDEN",
                           f"خانة الحقيقي لم تجتز الفحص: {str(exc)[:200]}")
        maker = r70_session_maker()
        async with maker() as session:
            a = await session.get(TradingAccount, int(account_id))
            a.mode = "live"
            a.status = "disabled"  # الحساب الحي يولد معطلاً (C13)
            a.updated_at = _utcnow()
            await session.commit()
        await _account_event("account_mode_switched", int(account_id),
                             payload={"from": "testnet", "to": "live",
                                      "status_after": "disabled"},
                             result="live")
        return ok_data({"account_id": int(account_id), "mode": "live",
                        "status": "disabled",
                        "note": "الحساب الحي معطَّل — فعِّله بأمر منفصل"})
    # العودة إلى testnet — حرة
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.mode = "testnet"
        a.updated_at = _utcnow()
        await session.commit()
    await _account_event("account_mode_switched", int(account_id),
                         payload={"from": "live", "to": "testnet"},
                         result="testnet")
    return ok_data({"account_id": int(account_id), "mode": "testnet"})


@router.post("/accounts/{account_id}/credentials")
async def account_credentials(account_id: int, payload: CredentialsSlotRequest):
    """X11 (§14.2) — نقطة الاعتماد: خانتا الديمو/الحقيقي بفحص كلٍّ على عنوانه."""
    await _get_account(account_id)
    if payload.slot not in ("testnet", "live"):
        raise AppError("MALFORMED_REQUEST", "slot يجب testnet أو live")
    try:
        check = await _check_credentials(payload.slot, payload.api_key,
                                         payload.api_secret)
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            "EXEC_CREDENTIALS_SLOT_INVALID",
            f"فحص خانة {payload.slot} فشل على عنوانها — لا تخزين",
            detail={"slot": payload.slot,
                    "binance_code": getattr(exc, "code", None),
                    "error": str(exc)[:200]},
        )
    key_enc, secret_enc = encrypt_pair(payload.api_key, payload.api_secret)
    masked = mask_key(payload.api_key)
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        if payload.slot == "testnet":
            a.testnet_api_key_enc = key_enc
            a.testnet_api_secret_enc = secret_enc
            a.testnet_key_masked = masked
        else:
            a.live_api_key_enc = key_enc
            a.live_api_secret_enc = secret_enc
            a.live_key_masked = masked
        a.updated_at = _utcnow()
        await session.commit()
    await _account_event("account_credentials_updated", int(account_id),
                         payload={"slot": payload.slot,
                                  "api_key_masked": masked},
                         result="stored")
    return ok_data({"account_id": int(account_id), "slot": payload.slot,
                    "api_key_masked": masked, "check": check})


@router.get("/accounts/{account_id}/wallet")
async def account_wallet(account_id: int, limit: int = Query(100, ge=1, le=1000)):
    """X12 (§14.2) — الاستيراد الكامل لبيانات الحساب (بكل وضع)."""
    acc = await _get_account(account_id)
    from app.security.keys import decrypt_pair
    from app.exchanges.binance_client import BinanceClient

    if acc.mode == "testnet":
        api_key, api_secret = decrypt_pair(acc.testnet_api_key_enc,
                                            acc.testnet_api_secret_enc)
    else:
        api_key, api_secret = decrypt_pair(acc.live_api_key_enc,
                                            acc.live_api_secret_enc)
    client = BinanceClient(api_key, api_secret, acc.mode)
    try:
        info = await client.get_account()
        open_orders = await client.get_open_orders()
        recent_trades = []
        seen_syms = {o.get("symbol") for o in open_orders} or set()
        # آخر الصفقات عبر رموز الأوامر المفتوحة + رموز مراكزنا
        maker = r70_session_maker()
        async with maker() as session:
            pos_syms = set((await session.execute(
                select(ExecPosition.symbol).where(
                    ExecPosition.account_id == int(account_id))
            )).scalars().all())
        for sym in list(seen_syms | pos_syms)[:5]:
            try:
                recent_trades.extend(await client.get_my_trades(sym, limit=limit))
            except Exception:  # noqa: BLE001
                continue
        recent_trades.sort(key=lambda t: int(t.get("time") or 0), reverse=True)
    finally:
        await client.close()
    # دمج الصفقات في exec_trades (ON CONFLICT DO NOTHING — §14.3)
    from app.engines.exec_supervisor import exec_engine

    for t in recent_trades[:limit]:
        await exec_engine._record_trade({
            "account_id": int(account_id), "mode": acc.mode,
            "binance_trade_id": int(t.get("id") or 0),
            "order_id": None,
            "symbol": t.get("symbol", ""),
            "side": "BUY" if t.get("isBuyer") else "SELL",
            "price": float(t.get("price") or 0.0),
            "qty": float(t.get("qty") or 0.0),
            "quote_qty": float(t.get("quoteQty") or 0.0),
            "commission": float(t.get("commission") or 0.0),
            "commission_asset": t.get("commissionAsset"),
            "is_maker": bool(t.get("isMaker")),
            "traded_at": int(t.get("time") or 0),
            "source": "imported",
        })
    maker = r70_session_maker()
    async with maker() as session:
        a = await session.get(TradingAccount, int(account_id))
        a.balance_snapshot = {
            "ts": _utcnow().isoformat(),
            "balances": [
                {"asset": b["asset"], "free": float(b["free"]),
                 "locked": float(b["locked"])}
                for b in info.get("balances", [])
                if float(b.get("free", 0)) > 0 or float(b.get("locked", 0)) > 0
            ],
        }
        await session.commit()
    await _account_event("account_wallet_imported", int(account_id),
                         payload={"mode": acc.mode,
                                  "open_orders": len(open_orders),
                                  "recent_trades": len(recent_trades)},
                         result="imported")
    return ok_data({
        "account_id": int(account_id), "mode": acc.mode, "label": acc.label,
        "snapshot_at": _iso(_utcnow()),
        "account_info": {
            "account_type": info.get("accountType"),
            "can_trade": bool(info.get("canTrade")),
            "can_withdraw": bool(info.get("canWithdraw")),
            "permissions": info.get("permissions") or [],
            "maker_commission": info.get("makerCommission"),
            "taker_commission": info.get("takerCommission"),
        },
        "balances": a.balance_snapshot.get("balances", []),
        "open_orders": [
            {"symbol": o.get("symbol"), "order_id": o.get("orderId"),
             "side": o.get("side"), "type": o.get("type"),
             "price": float(o.get("price") or 0.0),
             "orig_qty": float(o.get("origQty") or 0.0),
             "executed_qty": float(o.get("executedQty") or 0.0),
             "status": o.get("status"), "time": int(o.get("time") or 0)}
            for o in open_orders
        ],
        "recent_trades": [
            {"id": t.get("id"), "symbol": t.get("symbol"),
             "order_id": t.get("orderId"), "price": float(t.get("price") or 0.0),
             "qty": float(t.get("qty") or 0.0),
             "quote_qty": float(t.get("quoteQty") or 0.0),
             "commission": float(t.get("commission") or 0.0),
             "commission_asset": t.get("commissionAsset"),
             "time": int(t.get("time") or 0),
             "is_buyer": bool(t.get("isBuyer")), "is_maker": bool(t.get("isMaker"))}
            for t in recent_trades[:limit]
        ],
    })


# ===========================================================================
# الأوامر والمراكز (6 نقاط · 4 مسارات)
# ===========================================================================
@router.get("/orders")
async def list_orders(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
):
    """X13 — سجل الأوامر كاملاً بفلاتر وترقيم."""
    maker = r70_session_maker()
    async with maker() as session:
        q = select(ExecOrder).order_by(ExecOrder.id.desc())
        if account_id:
            q = q.where(ExecOrder.account_id == int(account_id))
        if symbol:
            q = q.where(ExecOrder.symbol == symbol.upper())
        if status:
            q = q.where(ExecOrder.status == status)
        if source:
            q = q.where(ExecOrder.source == source)
        rows = (await session.execute(q)).scalars().all()
        labels = await _order_labels(session, {o.account_id for o in rows})
    items = [_order_row(o, labels.get(int(o.account_id), "")) for o in rows]
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.post("/orders", status_code=201)
async def create_manual_order(payload: ManualOrderRequest):
    """X14 — أمر يدوي (بوابة المخاطرة كاملة C15 · مصدره manual)."""
    from app.engines.exec_supervisor import exec_engine

    acc = await _get_account(payload.account_id)
    if payload.side not in ("BUY", "SELL"):
        raise AppError("MALFORMED_REQUEST", "side يجب BUY أو SELL")
    if payload.type not in ("MARKET", "LIMIT"):
        raise AppError("MALFORMED_REQUEST", "type يجب MARKET أو LIMIT")
    if payload.type == "LIMIT" and not payload.price:
        raise AppError("MALFORMED_REQUEST", "price إلزامي مع LIMIT")
    settings = await exec_engine.get_settings()
    if settings.kill_switch_active:
        raise AppError("EXEC_KILLSWITCH_ACTIVE",
                       "مفتاح الإيقاف نشط — كل جديد مجمَّد (C17)")
    order = await exec_engine.submit_order(acc, {
        "source": "manual", "signal_id": None, "signal_payload": None,
        "symbol": payload.symbol.upper(), "side": payload.side,
        "type": payload.type, "price": payload.price,
        "quote_amount": float(payload.quote_amount),
        # R70FIX4 — كمية صريحة (SELL من المركز §13.4) تتقدم على الاقتباس
        "quantity": float(payload.quantity) if payload.quantity is not None else None,
    })
    return ok_data(_order_row(order, acc.label), status_code=201)


@router.get("/orders/{order_id}")
async def get_order(order_id: int):
    """X15 — تفصيل الأمر (لقطة الإشارة + أحداثه كاملة خطوة خطوة)."""
    maker = r70_session_maker()
    async with maker() as session:
        order = await session.get(ExecOrder, int(order_id))
        if order is None:
            raise AppError("EXEC_ORDER_NOT_FOUND", f"أمر غير موجود: {order_id}")
        labels = await _order_labels(session, {order.account_id})
        events = (await session.execute(
            select(ExecEvent).where(ExecEvent.order_id == int(order_id))
            .order_by(ExecEvent.id.asc())
        )).scalars().all()
    row = _order_row(order, labels.get(int(order.account_id), ""))
    row["events"] = [{
        "id": int(e.id), "ts": _iso(e.ts), "account_id": e.account_id,
        "order_id": e.order_id, "signal_id": e.signal_id,
        "event_type": e.event_type, "payload": e.payload or {},
        "result": e.result,
    } for e in events]
    return ok_data(row)


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: int):
    """X16 — إلغاء أمر قائم (نداء إلغاء البورصة + الحسم)."""
    maker = r70_session_maker()
    async with maker() as session:
        order = await session.get(ExecOrder, int(order_id))
        if order is None:
            raise AppError("EXEC_ORDER_NOT_FOUND", f"أمر غير موجود: {order_id}")
        if order.status not in ("submitted", "partially_filled"):
            raise AppError("EXEC_ORDER_STATE_INVALID",
                           f"الحالة {order.status} لا تقبل الإلغاء")
        acc = await session.get(TradingAccount, int(order.account_id))
    from app.engines.exec_supervisor import exec_engine
    from app.exchanges.binance_client import BinanceAPIError

    client = exec_engine.client_for(acc)
    try:
        await exec_engine._timed_call(
            client.cancel_order, order.symbol,
            orig_client_order_id=order.client_order_id,
        )
        new_status = "canceled"
    except BinanceAPIError as exc:
        if exc.code == -2011:  # Already canceled/filled
            await exec_engine._refresh_order(int(order_id))
            maker = r70_session_maker()
            async with maker() as session:
                order = await session.get(ExecOrder, int(order_id))
            return ok_data(_order_row(order))
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل الإلغاء: {exc.msg[:200]}",
                       detail={"binance_code": exc.code})
    except Exception as exc:  # noqa: BLE001 — R70FIX4: لا 500 خام أبداً
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل الإلغاء (شبكة): {str(exc)[:200]}",
                       detail={"network_error": str(exc)[:200]})
    maker = r70_session_maker()
    async with maker() as session:
        order = await session.get(ExecOrder, int(order_id))
        order.status = new_status
        order.updated_at = _utcnow()
        from app.engines.exec_supervisor import _event

        await _event(session, "order_canceled",
                     account_id=order.account_id, order_id=order.id,
                     signal_id=order.signal_id, result="canceled")
        await session.commit()
        order_final = await session.get(ExecOrder, int(order_id))
    return ok_data(_order_row(order_final))


@router.get("/positions")
async def list_positions(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    account_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    strategy_key: Optional[str] = Query(None),
):
    """X17 — المراكز (مفتوحة + مغلقة) مع هوية الاستراتيجية."""
    from app.services.strategy.live_registry import strategy_display_name
    maker = r70_session_maker()
    async with maker() as session:
        q = select(ExecPosition).order_by(ExecPosition.id.desc())
        if account_id:
            q = q.where(ExecPosition.account_id == int(account_id))
        if status:
            q = q.where(ExecPosition.status == status)
        if strategy_key:
            q = q.where(ExecPosition.strategy_key == strategy_key)
        rows = (await session.execute(q)).scalars().all()
    items = [{
        "id": int(p.id), "account_id": int(p.account_id), "mode": p.mode,
        "symbol": p.symbol,
        "strategy_key": str(getattr(p, "strategy_key", None) or "rm1_v2"),
        "strategy_name": getattr(p, "strategy_name", None) or strategy_display_name(getattr(p, "strategy_key", None)),
        "status": p.status, "qty": p.qty,
        "avg_price": p.avg_price, "realized_pnl": p.realized_pnl,
        "risk_state": getattr(p, "risk_state", None),
        "opened_at": _iso(p.opened_at), "closed_at": _iso(p.closed_at),
    } for p in rows]
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.get("/positions/{position_id}")
async def get_position(position_id: int):
    """X18 — تفصيل مركز (أوامره كلها + سلسلة الأحداث)."""
    from app.services.strategy.live_registry import strategy_display_name
    maker = r70_session_maker()
    async with maker() as session:
        p = await session.get(ExecPosition, int(position_id))
        if p is None:
            raise AppError("EXEC_POSITION_NOT_FOUND",
                           f"مركز غير موجود: {position_id}")
        trades = (await session.execute(
            select(ExecTrade).where(ExecTrade.position_id == int(position_id))
            .order_by(ExecTrade.id.asc())
        )).scalars().all()
    _sk = str(getattr(p, "strategy_key", None) or "rm1_v2")
    return ok_data({
        "id": int(p.id), "account_id": int(p.account_id), "mode": p.mode,
        "symbol": p.symbol, "strategy_key": _sk,
        "strategy_name": getattr(p, "strategy_name", None) or strategy_display_name(_sk),
        "status": p.status, "qty": p.qty,
        "avg_price": p.avg_price, "realized_pnl": p.realized_pnl,
        "risk_state": getattr(p, "risk_state", None),
        "opened_at": _iso(p.opened_at), "closed_at": _iso(p.closed_at),
        "trades": [_trade_row(t) for t in trades],
    })


# ===========================================================================
# ✅ R70FIX5 — التحكم الكامل بالحساب (5 نقاط · 5 مسارات)
# ===========================================================================
def _sell_qty_from_base(base_qty: float, percent: float, lot_size) -> float:
    """كمية البيع بعد النسبة وتقريب خطوة LOT_SIZE (لا بيع تحت minQty)."""
    from app.exchanges.binance_client import round_qty_to_step

    qty = base_qty * (float(percent) / 100.0)
    qty = round_qty_to_step(qty, lot_size)
    return qty


@router.post("/positions/{position_id}/close", status_code=201)
async def close_position(position_id: int, payload: ClosePositionRequest):
    """X35 (R70FIX5) — إغلاق مركز مفتوح (بيع MARKET بكمية المركز).

    «في الحساب مثلاً بيتكوين أو سولانا ويريد يغلقها عادي» — زر الخروج:
      * بيع MARKET فوري بكمية المركز (أو نسبة منها عند طلب جزئي)
      * وضع الإغلاق: معفى من بوابات زيادة المخاطرة (C17/C15) —
        يبقى فحص حالة الحساب وسياسة الرمز وفلاتر LOT_SIZE/NOTIONAL
      * الحسم يمر حلقة التتبّع نفسها (تعبئة → position_reduced/closed)
    """
    from app.engines.exec_supervisor import exec_engine
    from app.exchanges.binance_client import (
        get_symbol_filters,
        qty_min_valid,
        refresh_symbol_filters,
    )

    maker = r70_session_maker()
    async with maker() as session:
        p = await session.get(ExecPosition, int(position_id))
        if p is None:
            raise AppError("EXEC_POSITION_NOT_FOUND",
                           f"مركز غير موجود: {position_id}")
        if p.status != "open" or float(p.qty or 0) <= 0:
            raise AppError("EXEC_POSITION_STATE_INVALID",
                           f"المركز {p.status} بكمية {p.qty} — لا إغلاق")
        acc = await session.get(TradingAccount, int(p.account_id))
    if acc is None or acc.deleted:
        raise AppError("EXEC_ACCOUNT_NOT_FOUND",
                       f"حساب غير موجود للمركز: {p.account_id}")
    await refresh_symbol_filters(acc.mode)
    filters = get_symbol_filters(p.symbol, acc.mode) or {}
    lot = filters.get("lot_size")
    sell_qty = _sell_qty_from_base(float(p.qty), payload.percent, lot)
    if sell_qty <= 0 or not qty_min_valid(sell_qty, lot):
        raise AppError(
            "EXEC_CLOSE_QTY_INVALID",
            f"كمية الإغلاق {sell_qty} خارج حدود LOT_SIZE للرمز {p.symbol}",
            detail={"lot_size": lot, "position_qty": float(p.qty),
                    "percent": float(payload.percent)},
        )
    # القيمة المقتبسة التقديرية (بوابة min_notional) — آخر سعر معروف
    est_price = float(p.avg_price or 0.0)
    try:
        from app.exchanges.binance_client import BinanceClient
        from app.security.keys import decrypt_pair

        if acc.mode == "testnet":
            k, s = decrypt_pair(acc.testnet_api_key_enc, acc.testnet_api_secret_enc)
        else:
            k, s = decrypt_pair(acc.live_api_key_enc, acc.live_api_secret_enc)
        probe = BinanceClient(k, s, acc.mode)
        try:
            est_price = await probe.get_ticker_price(p.symbol) or est_price
        finally:
            await probe.close()
    except Exception:  # noqa: BLE001 — السعر التقديري اختياري فقط
        pass
    est_quote = sell_qty * est_price
    await _account_event("position_close_requested", int(acc.id),
                         payload={"position_id": int(position_id),
                                  "symbol": p.symbol, "percent": float(payload.percent),
                                  "sell_qty": sell_qty},
                         result="requested")
    order = await exec_engine.submit_order(acc, {
        "source": "manual_close", "signal_id": None, "signal_payload": None,
        "symbol": p.symbol, "side": "SELL", "type": "MARKET",
        "price": None, "quote_amount": est_quote,
        "quantity": sell_qty, "closing": True,
        "position_id": int(position_id),
    })
    row = _order_row(order, acc.label)
    row["close"] = {
        "position_id": int(position_id), "percent": float(payload.percent),
        "sell_qty": sell_qty, "est_price": est_price,
        "est_quote": est_quote,
        "note": "الحسم النهائي عبر حلقة التتبّع (تعبئة → تخفيض/إغلاق المركز)",
    }
    return ok_data(row, status_code=201)


@router.post("/accounts/{account_id}/close-asset", status_code=201)
async def close_asset(account_id: int, payload: CloseAssetRequest):
    """X36 (R70FIX5) — تصريف أصل كامل من المحفظة (BTC/SOL/BNB → USDT).

    يقرأ الرصيد الحر الحي من البورصة ويبيع MARKET بالنسبة المطلوبة —
    الكمية صريحة من الرصيد (لا اقتباس) فلا بيع على المكشوف أبداً.
    """
    from app.engines.exec_supervisor import exec_engine
    from app.exchanges.binance_client import (
        BinanceClient,
        get_symbol_filters,
        qty_min_valid,
        refresh_symbol_filters,
    )
    from app.security.keys import decrypt_pair

    acc = await _get_account(account_id)
    asset = (payload.asset or "").strip().upper()
    if not asset:
        raise AppError("MALFORMED_REQUEST", "asset مطلوب")
    settings = await exec_engine.get_settings()
    quote = (settings.quote_asset or "USDT").upper()
    if asset == quote:
        raise AppError("MALFORMED_REQUEST",
                       f"لا معنى لتصريف الأصل المقتبس نفسه ({quote})")
    symbol = f"{asset}{quote}"
    await refresh_symbol_filters(acc.mode)
    filters = get_symbol_filters(symbol, acc.mode)
    if not filters:
        raise AppError("EXEC_SYMBOL_UNKNOWN",
                       f"رمز التداول {symbol} غير موجود على {acc.mode}")
    if acc.mode == "testnet":
        k, s = decrypt_pair(acc.testnet_api_key_enc, acc.testnet_api_secret_enc)
    else:
        k, s = decrypt_pair(acc.live_api_key_enc, acc.live_api_secret_enc)
    client = BinanceClient(k, s, acc.mode)
    try:
        balances = await client.get_balances()
        price = await client.get_ticker_price(symbol)
    except Exception as exc:  # noqa: BLE001
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل قراءة الرصيد/السعر: {str(exc)[:200]}",
                       detail={"binance_code": getattr(exc, "code", None)})
    finally:
        await client.close()
    bal = next((b for b in balances if b["asset"] == asset), None)
    free = float(bal["free"]) if bal else 0.0
    if free <= 0:
        raise AppError("EXEC_ASSET_BALANCE_EMPTY",
                       f"رصيد {asset} الحر صفر — لا شيء لتصريفه",
                       detail={"asset": asset, "free": free,
                               "locked": float(bal["locked"]) if bal else 0.0})
    lot = filters.get("lot_size")
    from app.exchanges.binance_client import qty_min_valid as _qmv

    # غبار تحت الحد الأدنى للكمية — لا شيء قابل للتصريف فعلياً
    if not _qmv(free, lot):
        raise AppError(
            "EXEC_ASSET_BALANCE_EMPTY",
            f"رصيد {asset} الحر {free} تحت الحد الأدنى للكمية — غبار غير قابل للبيع",
            detail={"asset": asset, "free": free, "lot_size": lot},
        )
    sell_qty = _sell_qty_from_base(free, payload.percent, lot)
    if sell_qty <= 0 or not qty_min_valid(sell_qty, lot):
        raise AppError(
            "EXEC_CLOSE_QTY_INVALID",
            f"كمية التصريف {sell_qty} خارج حدود LOT_SIZE للرمز {symbol}",
            detail={"lot_size": lot, "free": free, "percent": float(payload.percent)},
        )
    est_quote = sell_qty * price
    await _account_event("asset_close_requested", int(account_id),
                         payload={"asset": asset, "symbol": symbol,
                                  "free": free, "percent": float(payload.percent),
                                  "sell_qty": sell_qty, "price": price},
                         result="requested")
    order = await exec_engine.submit_order(acc, {
        "source": "manual_close", "signal_id": None, "signal_payload": None,
        "symbol": symbol, "side": "SELL", "type": "MARKET",
        "price": None, "quote_amount": est_quote,
        "quantity": sell_qty, "closing": True,
    })
    row = _order_row(order, acc.label)
    row["close"] = {
        "asset": asset, "symbol": symbol, "percent": float(payload.percent),
        "free_before": free, "sell_qty": sell_qty, "price": price,
        "est_quote": est_quote,
        "remaining_free_estimate": max(0.0, free - sell_qty),
    }
    return ok_data(row, status_code=201)


@router.get("/accounts/{account_id}/open-orders")
async def account_open_orders(
    account_id: int,
    symbol: Optional[str] = Query(None),
):
    """X37 (R70FIX5) — الأوامر القائمة الحية من البورصة (عنوان وضع الحساب).

    كل أوامر الحساب القائمة على البورصة — بما فيها الأوامر الموضوعة
    خارج النظام (يدوياً من منصة بايننس مباشرة) — عرض صريح مباشر.
    """
    from app.exchanges.binance_client import BinanceClient
    from app.security.keys import decrypt_pair

    acc = await _get_account(account_id)
    if acc.mode == "testnet":
        k, s = decrypt_pair(acc.testnet_api_key_enc, acc.testnet_api_secret_enc)
    else:
        k, s = decrypt_pair(acc.live_api_key_enc, acc.live_api_secret_enc)
    client = BinanceClient(k, s, acc.mode)
    try:
        raw = await client.get_open_orders(symbol)
    except Exception as exc:  # noqa: BLE001
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل جلب الأوامر القائمة: {str(exc)[:200]}",
                       detail={"binance_code": getattr(exc, "code", None)})
    finally:
        await client.close()
    rows = [{
        "symbol": o.get("symbol"), "order_id": o.get("orderId"),
        "client_order_id": o.get("clientOrderId"),
        "side": o.get("side"), "type": o.get("type"),
        "price": float(o.get("price") or 0.0),
        "orig_qty": float(o.get("origQty") or 0.0),
        "executed_qty": float(o.get("executedQty") or 0.0),
        "cummulative_quote_qty": float(o.get("cummulativeQuoteQty") or 0.0),
        "status": o.get("status"), "time": int(o.get("time") or 0),
        "update_time": int(o.get("updateTime") or 0),
        "self_trade_prevention": o.get("selfTradePreventionMode"),
    } for o in raw]
    return ok_data({
        "account_id": int(account_id), "mode": acc.mode, "label": acc.label,
        "count": len(rows), "open_orders": rows,
        "snapshot_at": _iso(_utcnow()),
    })


@router.post("/accounts/{account_id}/orders/cancel-exchange")
async def cancel_exchange_order(account_id: int,
                                payload: CancelExchangeOrderRequest):
    """X38 (R70FIX5) — إلغاء أمر قائم على البورصة (بعينه أو جماعياً).

    يعمل على أي أمر قائم على البورصة — بما فيها الأوامر الموضوعة خارج
    النظام (لا تحت أوامرنا الداخلية): برمزها ورقمها، أو إلغاء جماعي
    لرمز، أو إلغاء كل الأوامر القائمة على الحساب كله (تحكم كامل).
    """
    from app.engines.exec_supervisor import exec_engine
    from app.exchanges.binance_client import BinanceAPIError

    acc = await _get_account(account_id)
    want_all = bool(payload.all)
    if not want_all:
        if not payload.symbol or not payload.order_id:
            raise AppError(
                "MALFORMED_REQUEST",
                "symbol + order_id مطلوبان للإلغاء المعيّن — أو all=true للجماعي",
            )
    client = exec_engine.client_for(acc)
    try:
        if want_all:
            # بايننس يتطلب رمزاً لكل طلب إلغاء جماعي — بلا رمز: نجلب
            # الأوامر القائمة ونلغي رمزاً رمزاً (إلغاء كل شيء فعلاً).
            if payload.symbol:
                cancelled = await exec_engine._timed_call(
                    client.cancel_all_open_orders, payload.symbol
                )
            else:
                raw = await exec_engine._timed_call(client.get_open_orders)
                syms = sorted({str(o.get("symbol")) for o in raw if o.get("symbol")})
                cancelled = []
                for sym in syms:
                    cancelled.extend(await exec_engine._timed_call(
                        client.cancel_all_open_orders, sym))
            await _account_event(
                "exchange_orders_canceled", int(account_id),
                payload={"scope": "all" if not payload.symbol else payload.symbol.upper(),
                         "symbols": [str(o.get("symbol")) for o in cancelled],
                         "count": len(cancelled)},
                result="canceled",
            )
            return ok_data({
                "account_id": int(account_id), "mode": acc.mode,
                "scope": "all" if not payload.symbol else payload.symbol.upper(),
                "cancelled_count": len(cancelled),
                "cancelled": [{
                    "symbol": o.get("symbol"), "order_id": o.get("orderId"),
                    "status": o.get("status"),
                    "orig_qty": float(o.get("origQty") or 0.0),
                } for o in cancelled],
            })
        data = await exec_engine._timed_call(
            client.cancel_order, (payload.symbol or "").upper(),
            order_id=int(payload.order_id or 0),
        )
    except BinanceAPIError as exc:
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل الإلغاء: {exc.msg[:200]}",
                       detail={"binance_code": exc.code})
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 — لا 500 خام أبداً
        raise AppError("EXEC_EXCHANGE_ERROR",
                       f"فشل الإلغاء (شبكة): {str(exc)[:200]}")
    await _account_event(
        "exchange_order_canceled", int(account_id),
        payload={"symbol": (payload.symbol or "").upper(),
                 "order_id": int(payload.order_id or 0)},
        result="canceled",
    )
    return ok_data({
        "account_id": int(account_id), "mode": acc.mode,
        "symbol": (payload.symbol or "").upper(),
        "order_id": int(payload.order_id or 0),
        "binance_status": data.get("status"),
        "cancelled": True,
    })


@router.get("/accounts/{account_id}/history")
async def account_history(
    account_id: int,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    event_type: Optional[str] = Query(None),
    order_id: Optional[int] = Query(None),
):
    """X39 (R70FIX5) — تاريخ الحساب الكامل (سجل الدخول/النشاط + الإحصاءات).

    كل ما جرى على الحساب منذ إنشائه — سجل تدقيق دائم لا يُحذف أبداً:
    الإنشاء · الفحوصات · التفعيل/التعطيل · تبديل الوضع · الاعتمادات ·
    تنقيط الأرصدة · دورة كل أمر (created→risk→submitted→filled) ·
    فتح/تخفيض/إغلاق المراكز · إغلاق الأصول · الإلغاءات · مفتاح الإيقاف.
    """
    acc = await _get_account(account_id)
    maker = r70_session_maker()
    async with maker() as session:
        q = select(ExecEvent).where(ExecEvent.account_id == int(account_id))
        if event_type:
            q = q.where(ExecEvent.event_type == event_type)
        if order_id:
            q = q.where(ExecEvent.order_id == int(order_id))
        q = q.order_by(ExecEvent.id.desc())
        rows = (await session.execute(q)).scalars().all()
        # إحصاءات الحساب الكاملة (نفسها في تفصيل الحساب X03)
        orders_by_status = (await session.execute(
            select(ExecOrder.status, func.count()).where(
                ExecOrder.account_id == int(account_id))
            .group_by(ExecOrder.status)
        )).fetchall()
        open_positions = (await session.execute(
            select(func.count(ExecPosition.id)).where(
                ExecPosition.account_id == int(account_id),
                ExecPosition.status == "open",
            )
        )).scalar() or 0
        closed_positions = (await session.execute(
            select(func.count(ExecPosition.id)).where(
                ExecPosition.account_id == int(account_id),
                ExecPosition.status == "closed",
            )
        )).scalar() or 0
        realized = (await session.execute(
            select(func.coalesce(func.sum(ExecPosition.realized_pnl), 0.0)).where(
                ExecPosition.account_id == int(account_id))
        )).scalar() or 0.0
        trades_count = (await session.execute(
            select(func.count(ExecTrade.id)).where(
                ExecTrade.account_id == int(account_id))
        )).scalar() or 0
    timeline = [{
        "id": int(e.id), "ts": _iso(e.ts), "event_type": e.event_type,
        "order_id": e.order_id, "signal_id": e.signal_id,
        "payload": e.payload or {}, "result": e.result,
    } for e in rows]
    total = len(timeline)
    start = (page - 1) * page_size
    return ok_data({
        "account": _account_row(acc),
        "stats": {
            "orders_by_status": {r[0]: int(r[1]) for r in orders_by_status},
            "open_positions": int(open_positions),
            "closed_positions": int(closed_positions),
            "realized_pnl": float(realized),
            "trades_count": int(trades_count),
            "history_events": total,
        },
        "timeline": timeline[start:start + page_size],
    }, build_meta(total, total, page, page_size))


# ===========================================================================
# الإشارات → التنفيذ (3 نقاط · 3 مسارات)
# ===========================================================================
@router.get("/signals/pending")
async def pending_signals(
    age_minutes: Optional[int] = Query(None),
    strategy: Optional[str] = Query(None),
):
    """X19 — الإشارات الحية الصالحة القابلة للتنفيذ + علم حالة التنفيذ لكل حساب."""
    from app.models.radar_models import RadarSignal

    maker = r70_session_maker()
    now = _utcnow()
    async with maker() as session:
        q = select(RadarSignal).where(RadarSignal.state == "live")
        if strategy:
            q = q.where(RadarSignal.strategy == strategy)
        signals = (await session.execute(q)).scalars().all()
        accounts = (await session.execute(
            select(TradingAccount).where(
                TradingAccount.deleted.is_(False),
                TradingAccount.status == "enabled",
            )
        )).scalars().all()
        executed_map = {}
        if signals:
            rows = (await session.execute(
                select(ExecOrder.signal_id, ExecOrder.account_id, ExecOrder.status)
            )).fetchall()
            for sid, aid, st in rows:
                executed_map.setdefault(str(sid), {})[int(aid)] = st
    out = []
    stale_excluded = 0
    now_ms = int(time.time() * 1000)
    for s in signals:
        # ✅ R70FIX9 — العمر من شمعة الإشارة نفسها (لا من لحظة الاكتشاف):
        # كانت PDDBUSDT تظهر «العمر 81 د» وعمّرها الحقيقي 8.6 يوم. + حارس
        # قِدَم الإشارة: المتقادمة (تأخر شمعتين+) ليست «قابلة للتنفيذ» فتُستبعد
        # من قائمة المعلقة أصلاً — النظام لا يعود ينظر إليها.
        fresh, sig_age = signal_is_fresh(int(s.signal_candle_time), s.timeframe, now_ms)
        candle_min = max(0, (now_ms - int(s.signal_candle_time or now_ms)) // 60000)
        disc_min = max(0, int((now - (s.first_seen_at or now)).total_seconds() // 60))
        if not fresh:
            stale_excluded += 1
            continue
        if age_minutes is not None and candle_min > age_minutes:
            continue
        per_account = {}
        for a in accounts:
            st = executed_map.get(str(int(s.id)), {}).get(int(a.id))
            if st is None:
                per_account[int(a.id)] = {"state": "available", "status": None}
            elif st == "blocked":
                per_account[int(a.id)] = {"state": "blocked", "status": "blocked"}
            else:
                per_account[int(a.id)] = {"state": "executed", "status": st}
        out.append({
            "signal_id": int(s.id), "symbol": s.symbol,
            "strategy": s.strategy, "timeframe": s.timeframe,
            "type": s.type, "price": s.price,
            "signal_candle_time": int(s.signal_candle_time),
            "age_minutes": candle_min,
            "candle_age_minutes": candle_min,
            "candle_age": sig_age,
            "discovery_age_minutes": disc_min,
            "first_seen_at": _iso(s.first_seen_at),
            "execution_per_account": per_account,
        })
    return ok_data({"rows": out, "generated_at": _iso(now),
                    "accounts_count": len(accounts),
                    "stale_excluded": stale_excluded,
                    "freshness_rule": "شمعة الإشارة + الشمعة التالية فقط "
                                      "(تأخر شمعتين = استبعاد نهائي — R70FIX9)"})


@router.post("/signals/{signal_id}/execute", status_code=201)
async def execute_signal(signal_id: int, payload: SignalExecuteRequest):
    """X20 — تنفيذ إشارة (قلب وضع التأكيد اليدوي — التكرار مرفوض C15)."""
    from app.models.radar_models import RadarSignal

    maker = r70_session_maker()
    async with maker() as session:
        signal = await session.get(RadarSignal, int(signal_id))
        if signal is None:
            raise AppError("EXEC_SIGNAL_NOT_FOUND",
                           f"إشارة غير موجودة في مخزن الماسح: {signal_id}")
        dup = (await session.execute(
            select(func.count(ExecOrder.id)).where(
                ExecOrder.signal_id == str(int(signal_id)),
                ExecOrder.account_id == int(payload.account_id),
                ExecOrder.status != "blocked",  # ✅ R70FIX6 — المحجوبة لم تلمس البورصة
            )
        )).scalar() or 0
    if dup > 0:
        raise AppError("EXEC_SIGNAL_ALREADY_EXECUTED",
                       "الإشارة منفَّذة على هذا الحساب (UNIQUE — C15)")
    if signal.state != "live":
        raise AppError("EXEC_SIGNAL_NOT_VALID",
                       f"الإشارة {signal.state} — لا تنفيذ (حالات §4.7)")
    # ✅ R70FIX9 — حارس قِدَم الإشارة: نافذة الشمعة التالية فقط — رفض
    # صريح قبل إنشاء أي صف أمر (المتقادمة لا تُنفّذ حتى يدوياً).
    fresh, sig_age = signal_is_fresh(int(signal.signal_candle_time),
                                    signal.timeframe)
    if not fresh:
        raise AppError(
            "EXEC_SIGNAL_STALE",
            "الإشارة متقادمة — عمر شمعتها "
            f"{sig_age if sig_age is not None else '؟'} شمعة (بفريم "
            f"{signal.timeframe}): نافذة الشمعة التالية انقضت — إبطال نهائي "
            "لا تنفيذ مهما كان (قرار المالك R70FIX9)")
    acc = await _get_account(payload.account_id)
    from app.engines.exec_supervisor import exec_engine

    settings = await exec_engine.get_settings()
    if settings.kill_switch_active:
        raise AppError("EXEC_KILLSWITCH_ACTIVE",
                       "مفتاح الإيقاف نشط — كل جديد مجمَّد (C17)")
    side = "BUY" if (signal.type or "entry").lower() in ("entry", "long", "buy") else "SELL"
    order = await exec_engine.submit_order(acc, {
        "source": "signal", "signal_id": str(int(signal_id)),
        "signal_payload": {
            "symbol": signal.symbol, "strategy": signal.strategy,
            "timeframe": signal.timeframe, "type": signal.type,
            "price": signal.price,
            "signal_candle_time": int(signal.signal_candle_time),
            "state": signal.state,
        },
        "symbol": signal.symbol, "side": side, "type": "MARKET",
        "quote_amount": float(payload.quote_amount),
    })
    return ok_data(_order_row(order, acc.label), status_code=201)


@router.get("/signals/{signal_id}/executions")
async def signal_executions(signal_id: int):
    """X21 — كل محاولات تنفيذ هذه الإشارة على كل الحسابات (شفافية كاملة)."""
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(ExecOrder).where(ExecOrder.signal_id == str(int(signal_id)))
            .order_by(ExecOrder.id.asc())
        )).scalars().all()
        labels = await _order_labels(session, {o.account_id for o in rows})
    return ok_data([_order_row(o, labels.get(int(o.account_id), "")) for o in rows])


# ===========================================================================
# المحرك والسلامة (10 نقاط · 8 مسارات)
# ===========================================================================
@router.get("/health")
async def exec_health():
    """X22 — نبض المحرك + الحسابات + الكلب + مفتاح الإيقاف + آخر نداء."""
    from app.engines.exec_supervisor import exec_engine

    maker = r70_session_maker()
    async with maker() as session:
        accounts = (await session.execute(
            select(TradingAccount.status, func.count()).where(
                TradingAccount.deleted.is_(False))
            .group_by(TradingAccount.status)
        )).fetchall()
        settings = await session.get(ExecSettings, 1)
    counts = {r[0]: int(r[1]) for r in accounts}
    health = exec_engine.health()
    health["accounts"] = counts
    health["kill_switch_active"] = bool(settings.kill_switch_active if settings else False)
    return ok_data(health)


@router.get("/status")
async def exec_status():
    """X23 — الحالة الشاملة (أوامر اليوم · المراكز · بايننس · الوضع التشغيلي)."""
    from app.engines.exec_supervisor import exec_engine

    maker = r70_session_maker()
    now = _utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    async with maker() as session:
        today = (await session.execute(
            select(ExecOrder.status, func.count()).where(
                ExecOrder.created_at >= today_start)
            .group_by(ExecOrder.status)
        )).fetchall()
        open_positions = (await session.execute(
            select(func.count()).where(ExecPosition.status == "open")
        )).scalar() or 0
        auto_accounts = (await session.execute(
            select(func.count()).where(
                TradingAccount.auto_execute.is_(True),
                TradingAccount.deleted.is_(False))
        )).scalar() or 0
    settings = await exec_engine.get_settings()
    return ok_data({
        "orders_today": {r[0]: int(r[1]) for r in today},
        "open_positions": int(open_positions),
        "binance_latency_ms": exec_engine.last_binance_latency_ms,
        "execution_mode": settings.execution_mode,
        "auto_execute_accounts": int(auto_accounts),
        "kill_switch_active": bool(settings.kill_switch_active),
        "engine_running": exec_engine.running,
    })


@router.post("/engine", status_code=202)
async def exec_engine_action(request: Request):
    """X24 — تشغيل/إيقاف/إعادة تشغيل + rearm لإعادة تسليح مفتاح الإيقاف (C17)."""
    from app.engines.exec_supervisor import exec_engine

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    action = str(payload.get("action") or "")
    if action == "rearm":
        result = await exec_engine.rearm()
        return ok_data({**result, "applied": True}, status_code=202)
    if action == "start":
        exec_engine.running = True
        await exec_engine.update_settings(engine_enabled=True)
        exec_engine.start()
    elif action == "stop":
        await exec_engine.update_settings(engine_enabled=False)
        exec_engine.stop()
    elif action == "restart":
        exec_engine.stop()
        exec_engine.running = True
        await exec_engine.update_settings(engine_enabled=True)
        exec_engine.start()
    else:
        raise AppError("MALFORMED_REQUEST",
                       f"action غير مدعوم: {action!r} — start·stop·restart·rearm")
    return ok_data({"engine_running": action in ("start", "restart"),
                    "applied": True}, status_code=202)


@router.get("/config")
async def exec_config():
    """X25 — مقابض المحرك + الصدى."""
    from app.engines.exec_supervisor import exec_engine

    s = await exec_engine.get_settings()
    return ok_data({
        "effective_config": {
            "engine_enabled": bool(s.engine_enabled),
            "execution_mode": s.execution_mode,
            "track_interval_seconds": s.track_interval_seconds,
            "quote_asset": s.quote_asset,
            "duplicate_protection": bool(s.duplicate_protection),
            "kill_switch_active": bool(s.kill_switch_active),
        },
        "pending": {},
    })


@router.put("/config")
async def exec_config_put(request: Request):
    """X26 — تعديل المقابض."""
    from app.engines.exec_supervisor import exec_engine

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    allowed = {"engine_enabled", "execution_mode", "track_interval_seconds",
               "quote_asset", "duplicate_protection"}
    changes = {k: v for k, v in payload.items() if k in allowed}
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا مقبض معروف في الجسم")
    await exec_engine.update_settings(**changes)
    return await _config_after()


async def _config_after():
    from app.engines.exec_supervisor import exec_engine

    s = await exec_engine.get_settings()
    body = {
        "effective_config": {
            "engine_enabled": bool(s.engine_enabled),
            "execution_mode": s.execution_mode,
            "track_interval_seconds": s.track_interval_seconds,
            "quote_asset": s.quote_asset,
            "duplicate_protection": bool(s.duplicate_protection),
            "kill_switch_active": bool(s.kill_switch_active),
        },
        "applies_at": "immediate",
    }
    return ok_data(body)


@router.get("/risk")
async def exec_risk():
    """X27 — بوابة المخاطرة العامة + إعدادات جني الأرباح الجزئي والتريلينق (قابلة للتخصيص)."""
    from app.engines.exec_supervisor import exec_engine
    from app.models.exec_models import DEFAULT_PARTIAL_TP_LEVELS

    s = await exec_engine.get_settings()
    tp_levels = getattr(s, "partial_tp_levels", None)
    if not isinstance(tp_levels, list) or not tp_levels:
        tp_levels = [dict(x) for x in DEFAULT_PARTIAL_TP_LEVELS]
    return ok_data({
        "max_quote_per_order": s.max_quote_per_order,
        "max_open_positions": s.max_open_positions,
        # ✅ R70FIX8 — سقف المراكز لكل رمز واحد (default 1 — قابل للتعديل من الواجهة)
        "max_positions_per_symbol": int(getattr(s, "max_positions_per_symbol", 1) or 1),
        "daily_loss_limit_pct": s.daily_loss_limit_pct,
        "duplicate_protection": bool(s.duplicate_protection),
        # ✅ RM1-EXEC-TP-TRAIL1 — إعدادات جني الأرباح الجزئي والتريلينق المرنة
        "tp_trailing_enabled": bool(getattr(s, "tp_trailing_enabled", True)),
        "partial_tp_levels": tp_levels,
        "trailing_stop_enabled": bool(getattr(s, "trailing_stop_enabled", True)),
        "trailing_stop_pct": float(getattr(s, "trailing_stop_pct", 10.0) or 10.0),
    })


@router.put("/risk")
async def exec_risk_put(request: Request):
    """X28 — تعديل حدود المخاطرة العامة وإعدادات جني الأرباح الجزئي والتريلينق."""
    from app.engines.exec_supervisor import exec_engine
    from app.models.exec_models import DEFAULT_PARTIAL_TP_LEVELS

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    allowed = {
        "max_quote_per_order", "max_open_positions",
        "daily_loss_limit_pct", "duplicate_protection",
        "max_positions_per_symbol",
        # ✅ RM1-EXEC-TP-TRAIL1 — حقول قابلة للتخصيص من الواجهة
        "tp_trailing_enabled", "partial_tp_levels",
        "trailing_stop_enabled", "trailing_stop_pct",
    }
    changes = {k: v for k, v in payload.items() if k in allowed}
    if not changes:
        raise AppError("MALFORMED_REQUEST", "لا حد معروف في الجسم")
    # ✅ R70FIX8 — تحقق صريح لقيم الحدود الجديدة (لا تطبيق صامت لقيم شاذة)
    if "max_positions_per_symbol" in changes:
        try:
            mps = int(changes["max_positions_per_symbol"])
        except (TypeError, ValueError):
            raise AppError("MALFORMED_REQUEST",
                           "max_positions_per_symbol يجب أن يكون عدداً صحيحاً ≥ 1")
        if mps < 1:
            raise AppError("MALFORMED_REQUEST",
                           "max_positions_per_symbol يجب أن يكون ≥ 1 "
                           "(1 = مركز واحد لكل عملة — لا دخول ثانٍ بنفس العملة)")
        changes["max_positions_per_symbol"] = mps
    if "max_quote_per_order" in changes:
        try:
            q = float(changes["max_quote_per_order"])
        except (TypeError, ValueError):
            raise AppError("MALFORMED_REQUEST", "max_quote_per_order يجب أن يكون رقماً")
        if q <= 0:
            raise AppError("MALFORMED_REQUEST", "max_quote_per_order يجب أن يكون موجباً")
        changes["max_quote_per_order"] = q
    if "tp_trailing_enabled" in changes:
        changes["tp_trailing_enabled"] = bool(changes["tp_trailing_enabled"])
    if "trailing_stop_enabled" in changes:
        changes["trailing_stop_enabled"] = bool(changes["trailing_stop_enabled"])
    if "trailing_stop_pct" in changes:
        try:
            tsp = float(changes["trailing_stop_pct"])
        except (TypeError, ValueError):
            raise AppError("MALFORMED_REQUEST", "trailing_stop_pct يجب أن يكون رقماً")
        if tsp < 0.5 or tsp > 50.0:
            raise AppError("MALFORMED_REQUEST", "trailing_stop_pct يجب أن يكون بين 0.5 و 50.0%")
        changes["trailing_stop_pct"] = round(tsp, 3)
    if "partial_tp_levels" in changes:
        raw_lvls = changes["partial_tp_levels"]
        if not isinstance(raw_lvls, list):
            raise AppError("MALFORMED_REQUEST", "partial_tp_levels يجب أن تكون قائمة [{profit_pct, close_pct}]")
        norm_lvls = []
        total_close = 0.0
        for item in raw_lvls:
            if not isinstance(item, dict):
                raise AppError("MALFORMED_REQUEST", "كل عنصر في partial_tp_levels يجب أن يكون كائناً")
            try:
                pp = float(item.get("profit_pct"))
                cp = float(item.get("close_pct"))
            except (TypeError, ValueError):
                raise AppError("MALFORMED_REQUEST", "profit_pct و close_pct يجب أن يكونا أرقاماً")
            if pp <= 0 or cp <= 0 or cp > 100:
                raise AppError("MALFORMED_REQUEST", "profit_pct > 0 و close_pct بين 1 و 100")
            total_close += cp
            norm_lvls.append({"profit_pct": round(pp, 3), "close_pct": round(cp, 3)})
        if total_close > 100.0 + 1e-6:
            raise AppError("MALFORMED_REQUEST", f"مجموع نسب البيع الجزئي ({total_close:.1f}%) يتجاوز 100%")
        norm_lvls.sort(key=lambda x: x["profit_pct"])
        changes["partial_tp_levels"] = norm_lvls
    await exec_engine.update_settings(**changes)
    s = await exec_engine.get_settings()
    tp_levels = getattr(s, "partial_tp_levels", None)
    if not isinstance(tp_levels, list) or not tp_levels:
        tp_levels = [dict(x) for x in DEFAULT_PARTIAL_TP_LEVELS]
    return ok_data({
        "max_quote_per_order": s.max_quote_per_order,
        "max_open_positions": s.max_open_positions,
        "max_positions_per_symbol": int(getattr(s, "max_positions_per_symbol", 1) or 1),
        "daily_loss_limit_pct": s.daily_loss_limit_pct,
        "duplicate_protection": bool(s.duplicate_protection),
        "tp_trailing_enabled": bool(getattr(s, "tp_trailing_enabled", True)),
        "partial_tp_levels": tp_levels,
        "trailing_stop_enabled": bool(getattr(s, "trailing_stop_enabled", True)),
        "trailing_stop_pct": float(getattr(s, "trailing_stop_pct", 10.0) or 10.0),
        "applies_at": "immediate",
    })


@router.post("/killswitch", status_code=202)
async def exec_killswitch(request: Request):
    """X29 — مفتاح الإيقاف (C17): فوري · مسجَّل · شارته حمراء في كل الشاشات.

    ✅ R70FIX6 — إصلاح تناقض الواجهتين: كان النداء بجسم {"action":"rearm"}
    يُفعّل المفتاح بدل إعادة تسليحه (يرجع kill_switch_active:true) — بينما
    POST /exec/engine يفهم rearm. الآن نفس العقد هنا:
      {"action":"rearm"} أو {"rearm":true} → إعادة تسليح
      بلا action / action="trip"/"activate" → تفعيل المفتاح (السلوك الأصلي).
    """
    from app.engines.exec_supervisor import exec_engine

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    action = str(payload.get("action") or "").strip().lower()
    if action in ("rearm",) or payload.get("rearm") is True:
        result = await exec_engine.rearm()
        return ok_data({**result, "applied": True}, status_code=202)
    if action and action not in ("trip", "activate", "on", "activate_killswitch"):
        raise AppError(
            "MALFORMED_REQUEST",
            f"action غير مدعوم: {action!r} — rearm (إعادة تسليح) أو trip/activate "
            "أو بلا action لتفعيل المفتاح",
        )
    result = await exec_engine.killswitch(
        reason=str(payload.get("reason") or "owner")
    )
    return ok_data(result, status_code=202)


@router.get("/events")
async def exec_events(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    account_id: Optional[int] = Query(None),
    order_id: Optional[int] = Query(None),
    signal_id: Optional[str] = Query(None),
    event_type: Optional[str] = Query(None),
):
    """X30 — سجل التدقيق الدائم (لا حذف ولا تعديل)."""
    maker = r70_session_maker()
    async with maker() as session:
        q = select(ExecEvent).order_by(ExecEvent.id.desc())
        if account_id:
            q = q.where(ExecEvent.account_id == int(account_id))
        if order_id:
            q = q.where(ExecEvent.order_id == int(order_id))
        if signal_id:
            q = q.where(ExecEvent.signal_id == signal_id)
        if event_type:
            q = q.where(ExecEvent.event_type == event_type)
        rows = (await session.execute(q)).scalars().all()
    items = [{
        "id": int(e.id), "ts": _iso(e.ts), "account_id": e.account_id,
        "order_id": e.order_id, "signal_id": e.signal_id,
        "event_type": e.event_type, "payload": e.payload or {},
        "result": e.result,
    } for e in rows]
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.get("/metrics")
async def exec_metrics():
    """X31 — إنتاجية حية (أوامر/دقيقة · نسبة النجاح · زمن بايننس)."""
    from app.engines.exec_supervisor import exec_engine

    maker = r70_session_maker()
    now = _utcnow()
    async with maker() as session:
        last_hour = (await session.execute(
            select(ExecOrder.status, func.count()).where(
                ExecOrder.created_at >= now.replace(
                    minute=0, second=0, microsecond=0))
            .group_by(ExecOrder.status)
        )).fetchall()
        blocked = (await session.execute(
            select(func.count()).where(
                ExecOrder.status == "blocked",
                ExecOrder.created_at >= now.replace(
                    minute=0, second=0, microsecond=0))
        )).scalar() or 0
    by_status = {r[0]: int(r[1]) for r in last_hour}
    total_hour = sum(by_status.values())
    return ok_data({
        "orders_per_minute": round(total_hour / 60.0, 3),
        "by_status": by_status,
        "blocked_last_hour": int(blocked),
        "binance_latency_ms": exec_engine.last_binance_latency_ms,
    })


# ===========================================================================
# قسم الصفقات المنفصل (§14.3) + حزمة الشارت (§14.5)
# ===========================================================================
def _trade_row(t: ExecTrade) -> Dict:
    from app.services.strategy.live_registry import strategy_display_name
    _sk = str(getattr(t, "strategy_key", None) or "rm1_v2")
    _sn = getattr(t, "strategy_name", None) or strategy_display_name(_sk)
    return {
        "id": int(t.id), "account_id": int(t.account_id), "mode": t.mode,
        "binance_trade_id": t.binance_trade_id, "order_id": t.order_id,
        "position_id": t.position_id, "strategy_key": _sk, "strategy_name": _sn,
        "symbol": t.symbol, "side": t.side,
        "price": t.price, "qty": t.qty, "quote_qty": t.quote_qty,
        "commission": t.commission, "commission_asset": t.commission_asset,
        "is_maker": t.is_maker, "source": t.source, "pnl": t.pnl,
        "traded_at": t.traded_at, "created_at": _iso(t.created_at),
    }


@router.get("/trades")
async def list_trades(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
    side: Optional[str] = Query(None),
    mode: Optional[str] = Query(None),
    strategy_key: Optional[str] = Query(None),
):
    """X32 (§14.3) — قسم الصفقات المنفصل (كل تعبئة حقيقية) مع هوية الاستراتيجية."""
    maker = r70_session_maker()
    async with maker() as session:
        q = select(ExecTrade).order_by(ExecTrade.id.desc())
        if account_id:
            q = q.where(ExecTrade.account_id == int(account_id))
        if symbol:
            q = q.where(ExecTrade.symbol == symbol.upper())
        if side:
            q = q.where(ExecTrade.side == side)
        if mode:
            q = q.where(ExecTrade.mode == mode)
        if strategy_key:
            q = q.where(ExecTrade.strategy_key == strategy_key)
        rows = (await session.execute(q)).scalars().all()
    items = [_trade_row(t) for t in rows]
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.get("/trades/{trade_id}")
async def get_trade(trade_id: int):
    """X33 (§14.3) — تفصيل صفقة (أمرها المرتبط + مركزها + لقطة الإشارة)."""
    maker = r70_session_maker()
    async with maker() as session:
        t = await session.get(ExecTrade, int(trade_id))
        if t is None:
            raise AppError("EXEC_TRADE_NOT_FOUND", f"صفقة غير موجودة: {trade_id}")
        order = await session.get(ExecOrder, int(t.order_id)) if t.order_id else None
    row = _trade_row(t)
    row["order"] = _order_row(order) if order else None
    row["signal_payload"] = (order.signal_payload if order else None)
    return ok_data(row)


# ---------------------------------------------------------------------------
# X34/§14.5 — ثوابت ومساعدات حزمة الشارت المركزية (R75)
# ---------------------------------------------------------------------------
EXEC_CHART_MAX_BARS = 5000  # سقف أعمدة النافذة المعروضة (حماية الخادم)

_chart_fetch_engine = None


def _chart_binance_engine():
    """محرك جلب الشارت الحي — مثال واحد لكل عملية ببوابة ميزانية واحدة.

    عزل C5: مستقل تماماً عن ميزانية الماسح ومسار الباك-تست والتقييم.
    الجلب هنا قراءة خالصة لا تكتب في المتجر (عقد C7/C16 لحزمة الشارت).
    """
    global _chart_fetch_engine
    if _chart_fetch_engine is None:
        from app.services.fetch_engines import BinanceEngine

        _chart_fetch_engine = BinanceEngine(rpm=90, chunk=1000)
    return _chart_fetch_engine


@router.get("/chart/{symbol}/{tf}")
async def exec_chart(
    symbol: str, tf: str,
    _from: Optional[int] = Query(None, alias="from"),
    _to: Optional[int] = Query(None, alias="to"),
    account_id: Optional[int] = Query(None),
    strategy: Optional[str] = Query(None),
    ema_periods: Optional[str] = Query(None),
    zigzag_length: Optional[int] = Query(None),
):
    """X34 (§14.5) — حزمة الشارت المركزية: كل طبقات الشارت في نقطة واحدة.

    حساب قراءة خالص — لا كتابة في أي جدول (C7/C16): الشموع من متجر
    الشموع/حلقات الماسح قراءةً فقط، والمؤشرات من نواة الزقزاج نفسها.

    R75 (تكافؤ الشارت المركزي — تقرير وكيل الفرونت):
      1) كل الفريمات المدعومة: جلب حي من بايننس (قراءة خالصة بلا كتابة)
         عند نقص تغطية المتجر/الحلقات — لا طبقة محصورة في 15m بعد الآن.
      2) النافذة الأقدم من المتاح تُقصّ على أقدم بيانات مع window_clipped
         في meta بدل إرجاع فراغ كامل.
      3) إحماء EMA قبل from (جلب max_period شمعة إضافية قبل النافذة ثم
         قصّ القيم خارجها) — نفس سلوك /indicators/apply.
      4) مستويات الفيبو الثمانية الكاملة لعقد المحرك الموحد
         (0 · 0.236 · 0.382 · 0.5 · 0.618 · 0.786 · 0.85415 · 1).
      5) signal_code في علامات الإشارات (كود المصفوفة s1/s2/s3/…).
    """
    if _from is None or _to is None or _to <= _from:
        raise AppError("EXEC_CHART_RANGE_INVALID",
                       "نطاق الشارت مطلوب: from/to (epoch-ms) وto > from")
    symbol = symbol.upper()
    from app.services import candle_store

    if tf not in candle_store.TIMEFRAME_MS:
        raise AppError("MALFORMED_REQUEST", f"فريم غير مدعوم: {tf!r}")
    step = candle_store.tf_ms(tf)

    # ---- R75-3: إحماء EMA قبل from (نفس سلوك /indicators/apply) ----------
    periods = [int(x) for x in (ema_periods.split(",") if ema_periods
                                else [50, 100, 200, 350, 500]) if int(x) > 0]
    warmup_n = max(periods) if periods else 0

    # ---- R75-1/2: نافذة محمية بسقف أعمدة + تجميع متعدد المصادر -----------
    max_bars = EXEC_CHART_MAX_BARS
    window_capped = False
    win_from = _from
    if (_to - _from) // step + 1 > max_bars:
        # سقف النافذة يحمي الخادم من نطاقات ضخمة (90 يوماً على 1m…) —
        # النافذة تُقصّ من بدايتها (آخر max_bars شمعة) مع وسم window_capped.
        raw = _to - (max_bars - 1) * step
        win_from = ((raw + step - 1) // step) * step  # أول حدّ شبكة ≥ raw
        window_capped = True
    warmup_from = win_from - warmup_n * step

    merged: Dict[int, Dict] = {}
    src_store = await candle_store.read_range(symbol, tf, warmup_from, _to)
    for c in src_store:
        merged[int(c["open_time"])] = c
    data_sources: List[str] = ["store"] if src_store else []
    if not src_store:
        from app.engines.radar_supervisor import radar

        ring = radar.ring_read(symbol, tf, limit=max_bars, to_ms=_to)
        for c in ring:
            merged.setdefault(int(c["open_time"]), c)
        if ring:
            data_sources.append("radar_ring")

    # تغطية النافذة (+الإحماء) ناقصة؟ (فريم غير مخزن · نطاق أعمق من المتجر
    # · بداية متأخرة) → جلب حي من بايننس — قراءة خالصة لا تكتب في المتجر.
    live_fetch_error = None
    times_sorted = sorted(merged)
    covers_start = bool(times_sorted) and times_sorted[0] <= warmup_from + step
    covers_end = bool(times_sorted) and times_sorted[-1] >= _to - 2 * step
    if not (covers_start and covers_end):
        try:
            live = await _chart_binance_engine().fetch_range(
                symbol, tf, warmup_from, _to)
        except Exception as exc:  # noqa: BLE001 — طبقة الشارت لا تسقط بفشل مصدر
            live = []
            live_fetch_error = f"binance: {str(exc)[:160]}"
        added_live = 0
        for c in live:
            t = int(c["open_time"])
            if t not in merged:
                merged[t] = c
                added_live += 1
        if added_live:
            data_sources.append("live_fetch")

    # السلسلة الممتدة (إحماء + نافذة) للـEMA، والنافذة لكل طبقات العرض
    ext_times = [t for t in sorted(merged) if t >= warmup_from]
    candles = [merged[t] for t in ext_times if t >= win_from]

    # ---- R75-2: قصّ النافذة على المتاح + شفافية كاملة في meta ------------
    available_from = int(candles[0]["open_time"]) if candles else None
    window_clipped = bool(candles) and available_from > _from

    # 2) الزقزاج — نفس خوارزمية أسرة بوابة 1 (الطول من الإعدادات)
    from app.engines.radar_supervisor import radar as _radar
    from app.services.radar_gates import ema_series

    s = await _radar.get_settings()
    zz_len = int(zigzag_length or s.gate1_zigzag_length or 226)
    pivots = []
    if candles:
        from app.services.indicators.zigzag_fib_core import luxalgo_state_machine

        closes = [c["close"] for c in candles]
        highs = [c["high"] for c in candles]
        lows = [c["low"] for c in candles]
        confirmed, _ = luxalgo_state_machine(closes, highs, lows, zz_len)
        pivots = [{
            "time": int(candles[p["bar"]]["open_time"]),
            "price": p["price"],
            "type": "high" if p["kind"] == "top" else "low",
            "confirmed": True,
        } for p in confirmed if 0 <= p["bar"] < len(candles)]
    # 3) الفيبو — مشتق من آخر موجة زقزاق مؤكدة
    #    R75: المستويات الثمانية الكاملة — نفس مستويات قرار المحرك الحرفية
    #    (أعمدة ind_zzf_level_* في شارت الباك-تست ZZF/TL5i) لعقد واحد.
    fibo = None
    if len(pivots) >= 2:
        last_two = pivots[-2:]
        swing_from = last_two[0]
        swing_to = last_two[1]
        lo = min(swing_from["price"], swing_to["price"])
        hi = max(swing_from["price"], swing_to["price"])
        diff = hi - lo
        fibo = {
            "levels": [
                {"ratio": r, "price": hi - diff * r}
                for r in (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 0.85415, 1.0)
            ],
            "swing": {"from": swing_from, "to": swing_to},
        }
    # 4) طبقات EMA على فريم الشارت — R75-3: تُحسب على السلسلة الممتدة
    #    (الإحماء قبل النافذة) ثم تُقصّ القيم خارج النافذة: أول قيمة غير
    #    فارغة تظهر من أول شمعة عرض — مثل /indicators/apply تماماً.
    ema_layers = []
    if ext_times:
        closes_ext = [merged[t]["close"] for t in ext_times]
        win_start_idx = len(ext_times) - len(candles)
        for p in periods:
            vals = ema_series(closes_ext, p)
            ema_layers.append({
                "period": p,
                "values": [
                    {"time": int(t), "value": v}
                    for i, (t, v) in enumerate(zip(ext_times, vals))
                    if i >= win_start_idx and v is not None
                ],
            })
    # 5) علامات الإشارات (بحالتها الراهنة — §4.7) + كود المصفوفة (R75-5)
    from app.models.radar_models import RadarSignal, extract_signal_code

    maker = r70_session_maker()
    async with maker() as session:
        sig_rows = (await session.execute(
            select(RadarSignal).where(
                RadarSignal.symbol == symbol,
                RadarSignal.timeframe == tf,
                RadarSignal.signal_candle_time >= _from,
                RadarSignal.signal_candle_time <= _to,
            )
        )).scalars().all()
    signal_marks = [{
        "signal_id": int(r.id), "signal_candle_time": int(r.signal_candle_time),
        "type": r.type, "price": r.price, "state": r.state,
        "strategy": r.strategy,
        "signal_code": extract_signal_code(r.payload),
    } for r in sig_rows]
    # 6) علامات الصفقات (إحداثيات الدخول والخروج والربح — §14.5)
    async with maker() as session:
        q = select(ExecTrade).where(
            ExecTrade.symbol == symbol,
            ExecTrade.traded_at >= _from,
            ExecTrade.traded_at <= _to,
        )
        if account_id:
            q = q.where(ExecTrade.account_id == int(account_id))
        trade_rows = (await session.execute(q)).scalars().all()
    trade_marks = [{
        "order_id": t.order_id, "side": t.side, "price": t.price,
        "qty": t.qty, "time": t.traded_at, "pnl": t.pnl,
    } for t in trade_rows]
    return ok_data({
        "candles": [
            {"open_time": int(c["open_time"]), "open": float(c["open"]),
             "high": float(c["high"]), "low": float(c["low"]),
             "close": float(c["close"]), "volume": float(c.get("volume") or 0.0)}
            for c in candles
        ],
        "zigzag": {"pivots": pivots},
        "fibo": fibo,
        "ema": ema_layers,
        "strategy_indicators": {},
        "signal_marks": signal_marks,
        "trade_marks": trade_marks,
        "meta": {
            "symbol": symbol, "tf": tf, "from": _from, "to": _to,
            "ema_periods": periods, "zigzag_length": zz_len,
            "strategy": strategy, "account_id": account_id,
            "snapshot_at": _iso(_utcnow()),
            # R75 — شفافية النافذة والمصادر (عقد الشارت المركزي)
            "window_from": available_from,
            "available_from": available_from,
            "window_clipped": window_clipped,
            "window_capped": window_capped,
            "max_bars": max_bars,
            "warmup_bars": warmup_n,
            "data_sources": data_sources,
            "live_fetch_error": live_fetch_error,
            "supported_tfs": sorted(candle_store.TIMEFRAME_MS.keys()),
        },
    })


# ===========================================================================
# ✅ EXEC-PERF-SUMMARY1 — شاشة ملخص الأرباح اليومية ولكل صفقة (جنيات + تريلينق)
# ===========================================================================
@router.get("/performance/summary")
async def exec_performance_summary(
    period: str = Query("today", pattern="^(today|yesterday|7d|30d|all)$"),
    date_from: Optional[str] = Query(None, description="YYYY-MM-DD (اختياري)"),
    date_to: Optional[str] = Query(None, description="YYYY-MM-DD (اختياري)"),
    tz_offset_minutes: int = Query(180, ge=-720, le=840, description="إزاحة التوقيت بالدقائق (180 = مكة UTC+3)"),
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
):
    """ملخص الأداء الكامل: جدول الصفقات بكل جنياتها (TP1/TP2/TP3 + التريلينق)
    والمبلغ النهائي بعد كل صفقة + ملخص اليوم/الفترة بالدولار والنسبة من مجموع
    رأس المال المُستخدَم + تفصيل يومي."""
    from datetime import timedelta
    import httpx

    tz_delta = timedelta(minutes=int(tz_offset_minutes))
    now_utc = _utcnow()
    now_local = now_utc + tz_delta
    today_start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)

    win_start_utc: Optional[datetime] = None
    win_end_utc: Optional[datetime] = None
    if date_from or date_to:
        try:
            if date_from:
                win_start_utc = datetime.strptime(date_from.strip(), "%Y-%m-%d") - tz_delta
            if date_to:
                win_end_utc = (datetime.strptime(date_to.strip(), "%Y-%m-%d") + timedelta(days=1)) - tz_delta
        except ValueError as exc:
            raise AppError("MALFORMED_REQUEST", f"صيغة تاريخ غير صالحة (المتوقع YYYY-MM-DD): {exc}")
    elif period == "today":
        win_start_utc = today_start_local - tz_delta
    elif period == "yesterday":
        win_start_utc = (today_start_local - timedelta(days=1)) - tz_delta
        win_end_utc = today_start_local - tz_delta
    elif period == "7d":
        win_start_utc = (today_start_local - timedelta(days=6)) - tz_delta
    elif period == "30d":
        win_start_utc = (today_start_local - timedelta(days=29)) - tz_delta

    maker = r70_session_maker()
    async with maker() as session:
        pq = select(ExecPosition).order_by(ExecPosition.opened_at.desc())
        if account_id is not None:
            pq = pq.where(ExecPosition.account_id == int(account_id))
        if symbol:
            pq = pq.where(ExecPosition.symbol == symbol.strip().upper())
        all_positions = (await session.execute(pq)).scalars().all()

        # تضمين الصفقات التي فُتحت أو أُغلقت ضمن النافذة (أو لا تزال مفتوحة في نطاق اليوم/الحالي)
        positions = []
        for p in all_positions:
            op = p.opened_at
            cl = p.closed_at
            if win_start_utc is not None:
                in_open = op is not None and op >= win_start_utc and (win_end_utc is None or op < win_end_utc)
                in_close = cl is not None and cl >= win_start_utc and (win_end_utc is None or cl < win_end_utc)
                if not (in_open or in_close):
                    continue
            elif win_end_utc is not None:
                if op is not None and op >= win_end_utc:
                    continue
            positions.append(p)

        syms = {p.symbol for p in positions}
        pos_ids = {int(p.id) for p in positions}
        trades_by_pos_id: Dict[int, List[ExecTrade]] = {}
        legacy_trades_by_key: Dict[tuple, List[ExecTrade]] = {}
        orders_by_id: Dict[int, ExecOrder] = {}
        acc_modes: Dict[int, str] = {}
        if positions:
            _acc_ids = {int(p.account_id) for p in positions if p.account_id is not None}
            if _acc_ids:
                for _a in (await session.execute(select(TradingAccount).where(TradingAccount.id.in_(_acc_ids)))).scalars().all():
                    acc_modes[int(_a.id)] = str(getattr(_a, "mode", "") or "").lower()
        if syms:
            # ✅ EXEC-PERF-ISOLATE1: جلب كل صفقات هذه المراكز بالمعرّف الدقيق position_id
            # لمنع خلط صفقات الاستراتيجيات المتوازية على نفس العملة (ومنع مضاعفة invested_usd)
            tq = select(ExecTrade).where(
                or_(ExecTrade.position_id.in_(pos_ids), ExecTrade.symbol.in_(syms))
            ).order_by(ExecTrade.traded_at.asc())
            if account_id is not None:
                tq = tq.where(ExecTrade.account_id == int(account_id))
            all_tr = (await session.execute(tq)).scalars().all()
            order_ids = {int(t.order_id) for t in all_tr if t.order_id is not None}
            if order_ids:
                oq = select(ExecOrder).where(ExecOrder.id.in_(order_ids))
                for o in (await session.execute(oq)).scalars().all():
                    orders_by_id[int(o.id)] = o
            for t in all_tr:
                if t.position_id is not None:
                    trades_by_pos_id.setdefault(int(t.position_id), []).append(t)
                else:
                    # احتياط تاريخي فقط للسجلات القديمة التي لا تحمل position_id
                    legacy_trades_by_key.setdefault((int(t.account_id), str(t.symbol)), []).append(t)

    # جلب أسعار حية للمراكز المفتوحة فقط مع فصل صارم بين Testnet وMainnet
    live_open_syms = sorted({
        p.symbol for p in positions
        if p.status == "open" and float(p.qty or 0) > 0 and acc_modes.get(int(p.account_id), "") != "testnet"
    })
    test_open_syms = sorted({
        p.symbol for p in positions
        if p.status == "open" and float(p.qty or 0) > 0 and acc_modes.get(int(p.account_id), "") == "testnet"
    })
    live_prices_mainnet: Dict[str, float] = {}
    live_prices_testnet: Dict[str, float] = {}
    if live_open_syms or test_open_syms:
        try:
            async with httpx.AsyncClient(timeout=5.0) as hc:
                for osym in live_open_syms:
                    resp = await hc.get("https://api.binance.com/api/v3/ticker/price", params={"symbol": osym})
                    if resp.status_code == 200:
                        px = float((resp.json() or {}).get("price") or 0.0)
                        if px > 0:
                            live_prices_mainnet[osym] = px
                for osym in test_open_syms:
                    resp = await hc.get("https://testnet.binance.vision/api/v3/ticker/price", params={"symbol": osym})
                    if resp.status_code == 200:
                        px = float((resp.json() or {}).get("price") or 0.0)
                        if px > 0:
                            live_prices_testnet[osym] = px
        except Exception:  # noqa: BLE001
            pass

    pos_rows = []
    daily_map: Dict[str, Dict[str, Any]] = {}
    tot_invested = 0.0
    tot_realized = 0.0
    tot_unrealized = 0.0
    tot_comm = 0.0
    gross_win = 0.0
    gross_loss = 0.0
    win_cnt = 0
    loss_cnt = 0
    open_cnt = 0
    closed_cnt = 0
    tp_hits_total = 0
    trailing_exits_total = 0

    for p in positions:
        rs = dict(getattr(p, "risk_state", None) or {})
        op_ms = int((p.opened_at.replace(tzinfo=timezone.utc).timestamp()) * 1000) - 15_000 if p.opened_at else 0
        cl_ms = (
            int((p.closed_at.replace(tzinfo=timezone.utc).timestamp()) * 1000) + 15_000
            if p.closed_at else int(time.time() * 1000) + 60_000
        )
        # ✅ EXEC-PERF-ISOLATE1: ربط صارم بـ position_id أولاً لمنع خلط صفقات الاستراتيجيات المتوازية
        ptrades = list(trades_by_pos_id.get(int(p.id), []))
        if not ptrades:
            p_sk = str(getattr(p, "strategy_key", None) or "rm1_v2")
            for t in legacy_trades_by_key.get((int(p.account_id), str(p.symbol)), []):
                if not (op_ms <= int(t.traded_at or 0) <= cl_ms):
                    continue
                ord_obj = orders_by_id.get(int(t.order_id)) if t.order_id is not None else None
                ord_sk = str(getattr(ord_obj, "strategy_key", None) or "") if ord_obj is not None else ""
                if ord_sk and ord_sk != p_sk:
                    continue
                ptrades.append(t)
        buys = [t for t in ptrades if str(t.side or "").upper() == "BUY"]
        sells = [t for t in ptrades if str(t.side or "").upper() == "SELL"]

        avg_p = float(p.avg_price or 0.0)
        rem_qty = float(p.qty or 0.0)
        buy_qty = sum(float(t.qty or 0.0) for t in buys)
        initial_qty = float(rs.get("initial_qty") or (buy_qty if buy_qty > 0 else (rem_qty + sum(float(t.qty or 0.0) for t in sells))))
        invested_usd = sum(float(t.qty or 0.0) * float(t.price or 0.0) for t in buys)
        if invested_usd <= 0 and initial_qty > 0 and avg_p > 0:
            invested_usd = initial_qty * avg_p

        comm_usd = 0.0
        for t in ptrades:
            fee = float(getattr(t, "fee", 0.0) or 0.0)
            fee_asset = str(getattr(t, "fee_asset", "") or "").upper()
            if fee > 0:
                comm_usd += fee if fee_asset in ("USDT", "USD", "USDC", "FDUSD") else (fee * float(t.price or 0.0))

        exits = []
        exit_type = "open" if p.status == "open" else "closed"
        pos_tp_cnt = 0
        for st in sells:
            ord_obj = orders_by_id.get(int(st.order_id)) if st.order_id is not None else None
            src = str(getattr(ord_obj, "source", "") or "sell")
            sp = getattr(ord_obj, "signal_payload", None) or {}
            if src == "tp_partial":
                pp = sp.get("tp_profit_pct")
                lbl = f"TP +{pp:g}%" if pp is not None else "جني جزئي TP"
                pos_tp_cnt += 1
                tp_hits_total += 1
            elif src == "trailing_stop":
                tpct = sp.get("trailing_stop_pct") or 10
                lbl = f"تريلينق -{tpct:g}%"
                exit_type = "trailing_stop"
                trailing_exits_total += 1
            elif src == "signal":
                lbl = "خروج إشارة ماكد"
                exit_type = "signal_exit"
            elif src == "manual_close":
                lbl = "إغلاق يدوي"
                exit_type = "manual_close"
            else:
                lbl = src
            exits.append({
                "trade_id": int(st.id),
                "order_id": int(st.order_id) if st.order_id is not None else None,
                "source": src,
                "label": lbl,
                "qty": round(float(st.qty or 0.0), 8),
                "price": float(st.price or 0.0),
                "proceeds_usd": round(float(st.qty or 0.0) * float(st.price or 0.0), 4),
                "pnl_usd": round(float(st.pnl or 0.0), 4),
                "time_ms": int(st.traded_at or 0),
            })

        realized_usd = float(p.realized_pnl or 0.0)
        if realized_usd == 0.0 and sells:
            realized_usd = sum(float(st.pnl or 0.0) for st in sells)

        _is_tnet_pos = acc_modes.get(int(p.account_id), "") == "testnet"
        live_px = (
            (live_prices_testnet.get(p.symbol) or rs.get("last_price"))
            if _is_tnet_pos
            else (live_prices_mainnet.get(p.symbol) or rs.get("last_price"))
        )
        unrealized_usd = 0.0
        if p.status == "open" and rem_qty > 0 and avg_p > 0 and live_px:
            unrealized_usd = (float(live_px) - avg_p) * rem_qty

        total_pnl_usd = realized_usd + unrealized_usd
        final_value_usd = invested_usd + total_pnl_usd
        pnl_pct = (total_pnl_usd / invested_usd * 100.0) if invested_usd > 0 else 0.0

        end_dt = p.closed_at or now_utc
        dur_min = round(max(0.0, (end_dt - p.opened_at).total_seconds() / 60.0), 1) if p.opened_at else 0.0

        tot_invested += invested_usd
        tot_realized += realized_usd
        tot_unrealized += unrealized_usd
        tot_comm += comm_usd
        if p.status == "open":
            open_cnt += 1
        else:
            closed_cnt += 1
        if total_pnl_usd > 1e-6:
            win_cnt += 1
            gross_win += total_pnl_usd
        elif total_pnl_usd < -1e-6:
            loss_cnt += 1
            gross_loss += abs(total_pnl_usd)

        day_key = ((p.opened_at + tz_delta).strftime("%Y-%m-%d")) if p.opened_at else "unknown"
        drow = daily_map.setdefault(day_key, {
            "date": day_key, "positions": 0, "wins": 0, "losses": 0,
            "invested_usd": 0.0, "realized_pnl_usd": 0.0, "unrealized_pnl_usd": 0.0,
            "total_pnl_usd": 0.0, "final_value_usd": 0.0,
        })
        drow["positions"] += 1
        if total_pnl_usd > 1e-6:
            drow["wins"] += 1
        elif total_pnl_usd < -1e-6:
            drow["losses"] += 1
        drow["invested_usd"] += invested_usd
        drow["realized_pnl_usd"] += realized_usd
        drow["unrealized_pnl_usd"] += unrealized_usd
        drow["total_pnl_usd"] += total_pnl_usd
        drow["final_value_usd"] += final_value_usd

        from app.services.strategy.live_registry import strategy_display_name as _sdn
        _psk = str(getattr(p, "strategy_key", None) or "rm1_v2")
        pos_rows.append({
            "position_id": int(p.id),
            "account_id": int(p.account_id),
            "symbol": p.symbol,
            "strategy_key": _psk,
            "strategy_name": getattr(p, "strategy_name", None) or _sdn(_psk),
            "status": p.status,
            "exit_type": exit_type,
            "opened_at": _iso(p.opened_at),
            "closed_at": _iso(p.closed_at),
            "duration_minutes": dur_min,
            "entry_price": avg_p,
            "live_price": float(live_px) if live_px else None,
            "initial_qty": round(initial_qty, 8),
            "remaining_qty": round(rem_qty, 8),
            "invested_usd": round(invested_usd, 4),
            "final_value_usd": round(final_value_usd, 4),
            "realized_pnl_usd": round(realized_usd, 4),
            "unrealized_pnl_usd": round(unrealized_usd, 4),
            "total_pnl_usd": round(total_pnl_usd, 4),
            "pnl_pct": round(pnl_pct, 3),
            "commission_usd": round(comm_usd, 4),
            "tp_count": pos_tp_cnt,
            "exits": exits,
            "risk_state": rs or None,
        })

    tot_pnl = tot_realized + tot_unrealized
    tot_final = tot_invested + tot_pnl
    settled = win_cnt + loss_cnt
    wr_pct = round((win_cnt / settled * 100.0), 2) if settled > 0 else 0.0
    pf = round(gross_win / gross_loss, 3) if gross_loss > 1e-9 else (None if gross_win <= 0 else 999.0)

    daily_list = []
    for dk in sorted(daily_map.keys(), reverse=True):
        dr = daily_map[dk]
        inv = dr["invested_usd"]
        daily_list.append({
            "date": dk,
            "positions": dr["positions"],
            "wins": dr["wins"],
            "losses": dr["losses"],
            "invested_usd": round(inv, 4),
            "final_value_usd": round(dr["final_value_usd"], 4),
            "realized_pnl_usd": round(dr["realized_pnl_usd"], 4),
            "unrealized_pnl_usd": round(dr["unrealized_pnl_usd"], 4),
            "total_pnl_usd": round(dr["total_pnl_usd"], 4),
            "pnl_pct": round((dr["total_pnl_usd"] / inv * 100.0), 3) if inv > 0 else 0.0,
        })

    return ok_data({
        "filter": {
            "period": period,
            "date_from": date_from,
            "date_to": date_to,
            "tz_offset_minutes": int(tz_offset_minutes),
            "account_id": account_id,
            "symbol": symbol.strip().upper() if symbol else None,
        },
        "summary": {
            "total_positions": len(pos_rows),
            "open_positions": open_cnt,
            "closed_positions": closed_cnt,
            "winning_positions": win_cnt,
            "losing_positions": loss_cnt,
            "win_rate_pct": wr_pct,
            "profit_factor": pf,
            "total_invested_usd": round(tot_invested, 4),
            "total_final_value_usd": round(tot_final, 4),
            "realized_pnl_usd": round(tot_realized, 4),
            "unrealized_pnl_usd": round(tot_unrealized, 4),
            "total_pnl_usd": round(tot_pnl, 4),
            "total_pnl_pct": round((tot_pnl / tot_invested * 100.0), 3) if tot_invested > 0 else 0.0,
            "realized_pnl_pct": round((tot_realized / tot_invested * 100.0), 3) if tot_invested > 0 else 0.0,
            "total_commission_usd": round(tot_comm, 4),
            "tp_hits_count": tp_hits_total,
            "trailing_exits_count": trailing_exits_total,
        },
        "daily": daily_list,
        "positions": pos_rows,
    })


# ===========================================================================
# ✅ MULTI-STRATEGY-V1 — لوحة التحكم الحيّة بالاستراتيجيات المتعددة
# ===========================================================================
@router.get("/strategies")
async def list_live_strategies():
    """قائمة جميع الاستراتيجيات الحية القابلة للتشغيل المتوازي وحالتها ومراكزها وعوائدها لحظياً."""
    from app.services.strategy.live_registry import get_all_live_strategies

    strats = await get_all_live_strategies(force=True)
    maker = r70_session_maker()
    open_by_sk: Dict[str, int] = {}
    closed_by_sk: Dict[str, int] = {}
    wins_by_sk: Dict[str, int] = {}
    rpnl_by_sk: Dict[str, float] = {}
    async with maker() as session:
        rows = (await session.execute(
            select(ExecPosition.strategy_key, func.count(ExecPosition.id))
            .where(ExecPosition.status == "open")
            .group_by(ExecPosition.strategy_key)
        )).fetchall()
        for r in rows:
            open_by_sk[str(r[0] or "rm1_v2")] = int(r[1] or 0)

        crows = (await session.execute(
            select(
                ExecPosition.strategy_key,
                func.count(ExecPosition.id),
                func.coalesce(func.sum(ExecPosition.realized_pnl), 0.0),
            )
            .where(ExecPosition.status == "closed")
            .group_by(ExecPosition.strategy_key)
        )).fetchall()
        for r in crows:
            sk = str(r[0] or "rm1_v2")
            closed_by_sk[sk] = int(r[1] or 0)
            rpnl_by_sk[sk] = round(float(r[2] or 0.0), 4)

        wrows = (await session.execute(
            select(ExecPosition.strategy_key, func.count(ExecPosition.id))
            .where(ExecPosition.status == "closed", ExecPosition.realized_pnl > 0)
            .group_by(ExecPosition.strategy_key)
        )).fetchall()
        for r in wrows:
            wins_by_sk[str(r[0] or "rm1_v2")] = int(r[1] or 0)

    out = []
    for k, st in strats.items():
        item = dict(st)
        c_cnt = closed_by_sk.get(k, 0)
        w_cnt = wins_by_sk.get(k, 0)
        item["open_positions_spot"] = open_by_sk.get(k, 0)
        item["closed_trades_spot"] = c_cnt
        item["winning_trades_spot"] = w_cnt
        item["win_rate_spot"] = round((w_cnt / c_cnt * 100.0), 2) if c_cnt > 0 else 0.0
        item["realized_pnl_usd_spot"] = rpnl_by_sk.get(k, 0.0)
        out.append(item)
    return ok_data({"strategies": out, "count": len(out)})


@router.patch("/strategies/{strategy_key}")
async def patch_live_strategy(strategy_key: str, body: Dict[str, Any]):
    """تشغيل/إيقاف استراتيجية في السبوت أو الفيوتشر وتخصيص سقفها وحجمها لحظياً بدون إعادة تشغيل."""
    from app.services.strategy.live_registry import update_live_strategy_config

    try:
        updated = await update_live_strategy_config(strategy_key, body or {})
    except KeyError:
        raise AppError("EXEC_STRATEGY_NOT_FOUND", f"استراتيجية غير معروفة: {strategy_key}")
    return ok_data(updated)


@router.get("/omega4-status")
async def get_omega4_live_status(strategy_key: Optional[str] = None):
    """✅ TITAN-OMEGA_5A & TITAN-OMEGA-RSI3D — ملخّص لحظي لحالة أقفال التباطؤ BAR_B (48س/6س) والتبريد المستقل SIG_CD (12س) وآخر الحجوب الحية."""
    from app.services.indicators.omega4_guards import get_omega4_live_status_snapshot

    return ok_data(get_omega4_live_status_snapshot(strategy_key=strategy_key))
