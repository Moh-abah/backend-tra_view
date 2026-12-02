# app/services/blacklist_service.py
"""✅ R70 §4.2 + الملحق أ — خدمة البلاك ليست الشرعية (خدمة مشتركة للمحركين — C2).

قائمة شرعية يدوية بحتة: لا يضيف النظام إليها شيئاً تلقائياً ولا يحذف منها —
المالك وحده من الواجهة. الإدارة كاملة: إضافة/حذف منطقي/استعادة/تعديل/
استيراد/تصدير + سجل تدقيق كامل. الاستبعاد على العملة الأساس بصرف النظر
عن عملة التسعير (USDT وUSDC معاً).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

from sqlalchemy import select, update

from app.services.r70_db import r70_session_maker
from app.services.r70_boot_lock import catalog_write_lock
from app.envelope import AppError
from app.models.radar_models import RadarBlacklist, RadarBlacklistAudit

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# القائمة المرجعية الأولى (137 رمزاً — الملحق أ حرفياً)
# ---------------------------------------------------------------------------
BLACKLIST_SEED: Dict[str, Dict[str, str]] = {
    # الفئة أ — الحشيش (10)
    "THC": {"category": "أ", "reason": "حشيش"}, "TKS": {"category": "أ", "reason": "حشيش"},
    "DOPE": {"category": "أ", "reason": "حشيش"}, "POT": {"category": "أ", "reason": "حشيش"},
    "CANN": {"category": "أ", "reason": "حشيش"}, "STV": {"category": "أ", "reason": "حشيش"},
    "BGR": {"category": "أ", "reason": "حشيش"}, "BLAZR": {"category": "أ", "reason": "حشيش"},
    "CNNC": {"category": "أ", "reason": "حشيش"}, "HMP": {"category": "أ", "reason": "حشيش"},
    # الفئة ب — الكازينو والقمار (5)
    "EDG": {"category": "ب", "reason": "كازينو وقمار"}, "FUN": {"category": "ب", "reason": "كازينو وقمار"},
    "BET": {"category": "ب", "reason": "كازينو وقمار"}, "ETN": {"category": "ب", "reason": "كازينو وقمار"},
    "CASINO": {"category": "ب", "reason": "كازينو وقمار"},
    # الفئة ج — الربا وشبهته (77)
    "SALT": {"category": "ج", "reason": "ربا وشبهة"}, "LEND": {"category": "ج", "reason": "ربا وشبهة"},
    "XDN": {"category": "ج", "reason": "ربا وشبهة"}, "CCN": {"category": "ج", "reason": "ربا وشبهة"},
    "2GIVE": {"category": "ج", "reason": "ربا وشبهة"}, "808": {"category": "ج", "reason": "ربا وشبهة"},
    "ABJ": {"category": "ج", "reason": "ربا وشبهة"}, "AERM": {"category": "ج", "reason": "ربا وشبهة"},
    "ASAFE2": {"category": "ج", "reason": "ربا وشبهة"}, "ALTCOM": {"category": "ج", "reason": "ربا وشبهة"},
    "AMBER": {"category": "ج", "reason": "ربا وشبهة"}, "ANTX": {"category": "ج", "reason": "ربا وشبهة"},
    "ATOM": {"category": "ج", "reason": "ربا وشبهة"}, "ADC": {"category": "ج", "reason": "ربا وشبهة"},
    "BITB": {"category": "ج", "reason": "ربا وشبهة"}, "BERN": {"category": "ج", "reason": "ربا وشبهة"},
    "BIRDS": {"category": "ج", "reason": "ربا وشبهة"}, "BTB": {"category": "ج", "reason": "ربا وشبهة"},
    "BAY": {"category": "ج", "reason": "ربا وشبهة"}, "BRO": {"category": "ج", "reason": "ربا وشبهة"},
    "VOLT": {"category": "ج", "reason": "ربا وشبهة"}, "BLK": {"category": "ج", "reason": "ربا وشبهة"},
    "BLAS": {"category": "ج", "reason": "ربا وشبهة"}, "CNT": {"category": "ج", "reason": "ربا وشبهة"},
    "CLOAK": {"category": "ج", "reason": "ربا وشبهة"}, "CLUB": {"category": "ج", "reason": "ربا وشبهة"},
    "COLX": {"category": "ج", "reason": "ربا وشبهة"}, "DMD": {"category": "ج", "reason": "ربا وشبهة"},
    "BOAT": {"category": "ج", "reason": "ربا وشبهة"}, "DFT": {"category": "ج", "reason": "ربا وشبهة"},
    "DRXNE": {"category": "ج", "reason": "ربا وشبهة"}, "EMC": {"category": "ج", "reason": "ربا وشبهة"},
    "EGC": {"category": "ج", "reason": "ربا وشبهة"}, "EXCL": {"category": "ج", "reason": "ربا وشبهة"},
    "XP": {"category": "ج", "reason": "ربا وشبهة"}, "FLT": {"category": "ج", "reason": "ربا وشبهة"},
    "MJRA": {"category": "ج", "reason": "ربا وشبهة"}, "GCR": {"category": "ج", "reason": "ربا وشبهة"},
    "GPU": {"category": "ج", "reason": "ربا وشبهة"}, "HPC": {"category": "ج", "reason": "ربا وشبهة"},
    "XHI": {"category": "ج", "reason": "ربا وشبهة"}, "HBN": {"category": "ج", "reason": "ربا وشبهة"},
    "HTML5": {"category": "ج", "reason": "ربا وشبهة"}, "HYP": {"category": "ج", "reason": "ربا وشبهة"},
    "NKA": {"category": "ج", "reason": "ربا وشبهة"}, "XMG": {"category": "ج", "reason": "ربا وشبهة"},
    "MINT": {"category": "ج", "reason": "ربا وشبهة"}, "MOJO": {"category": "ج", "reason": "ربا وشبهة"},
    "NAV": {"category": "ج", "reason": "ربا وشبهة"}, "NRO": {"category": "ج", "reason": "ربا وشبهة"},
    "NLC2": {"category": "ج", "reason": "ربا وشبهة"}, "NVC": {"category": "ج", "reason": "ربا وشبهة"},
    "ODN": {"category": "ج", "reason": "ربا وشبهة"}, "OK": {"category": "ج", "reason": "ربا وشبهة"},
    "PND": {"category": "ج", "reason": "ربا وشبهة"}, "PPC": {"category": "ج", "reason": "ربا وشبهة"},
    "PRX": {"category": "ج", "reason": "ربا وشبهة"}, "QTUM": {"category": "ج", "reason": "ربا وشبهة"},
    "XQN": {"category": "ج", "reason": "ربا وشبهة"}, "RDD": {"category": "ج", "reason": "ربا وشبهة"},
    "REC": {"category": "ج", "reason": "ربا وشبهة"}, "RUPX": {"category": "ج", "reason": "ربا وشبهة"},
    "SHORTY": {"category": "ج", "reason": "ربا وشبهة"}, "SIGT": {"category": "ج", "reason": "ربا وشبهة"},
    "XSPEC": {"category": "ج", "reason": "ربا وشبهة"}, "SLG": {"category": "ج", "reason": "ربا وشبهة"},
    "STRAT": {"category": "ج", "reason": "ربا وشبهة"}, "TEK": {"category": "ج", "reason": "ربا وشبهة"},
    "TES": {"category": "ج", "reason": "ربا وشبهة"}, "TX": {"category": "ج", "reason": "ربا وشبهة"},
    "XVC": {"category": "ج", "reason": "ربا وشبهة"}, "WIN": {"category": "ج", "reason": "ربا وشبهة"},
    "WINK": {"category": "ج", "reason": "ربا وشبهة"}, "XDE2": {"category": "ج", "reason": "ربا وشبهة"},
    "ZEIT": {"category": "ج", "reason": "ربا وشبهة"}, "ZENI": {"category": "ج", "reason": "ربا وشبهة"},
    "KMD": {"category": "ج", "reason": "ربا وشبهة"},
    # الفئة د — الإباحية (6)
    "KNC": {"category": "د", "reason": "إباحية"}, "FAP": {"category": "د", "reason": "إباحية"},
    "TIT": {"category": "د", "reason": "إباحية"}, "SXC": {"category": "د", "reason": "إباحية"},
    "LGD": {"category": "د", "reason": "إباحية"}, "SPANK": {"category": "د", "reason": "إباحية"},
    # الفئة هـ — الخمور (1)
    "VEN": {"category": "هـ", "reason": "خمور"},
    # الفئة و — الحفلات الغنائية (2)
    "VIB": {"category": "و", "reason": "حفلات غنائية"}, "ABY": {"category": "و", "reason": "حفلات غنائية"},
    # الفئة ز — الشواذ (1)
    "RISE": {"category": "ز", "reason": "شواذ"},
    # الفئة ح — القائمة الثانية (35)
    "AAVE": {"category": "ح", "reason": "القائمة الثانية"}, "AKRO": {"category": "ح", "reason": "القائمة الثانية"},
    "ALPHA": {"category": "ح", "reason": "القائمة الثانية"}, "AUDIO": {"category": "ح", "reason": "القائمة الثانية"},
    "BEL": {"category": "ح", "reason": "القائمة الثانية"}, "BZRX": {"category": "ح", "reason": "القائمة الثانية"},
    "CAKE": {"category": "ح", "reason": "القائمة الثانية"}, "COMP": {"category": "ح", "reason": "القائمة الثانية"},
    "COTI": {"category": "ح", "reason": "القائمة الثانية"}, "CREAM": {"category": "ح", "reason": "القائمة الثانية"},
    "CRV": {"category": "ح", "reason": "القائمة الثانية"}, "DIA": {"category": "ح", "reason": "القائمة الثانية"},
    "FOR": {"category": "ح", "reason": "القائمة الثانية"}, "HARD": {"category": "ح", "reason": "القائمة الثانية"},
    "KAVA": {"category": "ح", "reason": "القائمة الثانية"}, "LINA": {"category": "ح", "reason": "القائمة الثانية"},
    "LUNA": {"category": "ح", "reason": "القائمة الثانية"}, "MDA": {"category": "ح", "reason": "القائمة الثانية"},
    "MFT": {"category": "ح", "reason": "القائمة الثانية"}, "MKR": {"category": "ح", "reason": "القائمة الثانية"},
    "REEF": {"category": "ح", "reason": "القائمة الثانية"}, "REP": {"category": "ح", "reason": "القائمة الثانية"},
    "SRM": {"category": "ح", "reason": "القائمة الثانية"}, "SUSHI": {"category": "ح", "reason": "القائمة الثانية"},
    "TROY": {"category": "ح", "reason": "القائمة الثانية"}, "TRU": {"category": "ح", "reason": "القائمة الثانية"},
    "TRX": {"category": "ح", "reason": "القائمة الثانية"}, "UFT": {"category": "ح", "reason": "القائمة الثانية"},
    "UNI": {"category": "ح", "reason": "القائمة الثانية"}, "WING": {"category": "ح", "reason": "القائمة الثانية"},
    "XVG": {"category": "ح", "reason": "القائمة الثانية"}, "XVS": {"category": "ح", "reason": "القائمة الثانية"},
    "YFI": {"category": "ح", "reason": "القائمة الثانية"}, "YFII": {"category": "ح", "reason": "القائمة الثانية"},
    "ZIL": {"category": "ح", "reason": "القائمة الثانية"},
}
VALID_CATEGORIES = {"أ", "ب", "ج", "د", "هـ", "و", "ز", "ح"}

_blacklist_cache: Optional[Set[str]] = None


async def seed_blacklist_if_empty(session) -> int:
    """التهيئة المرجعية الأولى — تُزرع مرة واحدة إن كان الجدول فارغاً (بلا أي إضافة تلقائية بعدها)."""
    result = await session.execute(select(RadarBlacklist).limit(1))
    if result.scalars().first() is not None:
        return 0
    try:
        dialect_name = session.get_bind().dialect.name
    except Exception:  # noqa: BLE001
        dialect_name = "sqlite"
    if dialect_name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    inserted = 0
    for symbol, info in BLACKLIST_SEED.items():
        stmt = (
            dialect_insert(RadarBlacklist.__table__)
            .values(
                symbol=symbol,
                category=info["category"],
                reason=info["reason"],
                source="annex-a",
                active=True,
                updated_by="seed",
            )
            .on_conflict_do_nothing(index_elements=[RadarBlacklist.__table__.c.symbol])
        )
        result = await session.execute(stmt)
        inserted += getattr(result, "rowcount", 0) or 0
    session.add(
        RadarBlacklistAudit(
            action="import",
            symbol=None,
            by="seed",
            reason="التهيئة المرجعية الأولى — الملحق أ (137 رمزاً)",
            detail={"count": len(BLACKLIST_SEED)},
        )
    )
    await session.commit()
    logger.info("✅ R70 بلاك ليست: زُرعت القائمة المرجعية (%d رمزاً)", len(BLACKLIST_SEED))
    return len(BLACKLIST_SEED)


async def get_active_blacklist_bases(session) -> Set[str]:
    """قائمة العملات الأساس المحظورة النشطة (C2 — على الأساس بصرف النظر عن التسعير)."""
    global _blacklist_cache
    if _blacklist_cache is not None:
        return _blacklist_cache
    result = await session.execute(
        select(RadarBlacklist.symbol).where(RadarBlacklist.active.is_(True))
    )
    _blacklist_cache = {row[0] for row in result.fetchall()}
    return _blacklist_cache


def invalidate_blacklist_cache() -> None:
    """إعادة التحميل الحي (R32) — تسري في الدورة التالية."""
    global _blacklist_cache
    _blacklist_cache = None


def _audit(session, action: str, symbol: Optional[str], reason: Optional[str],
           detail: Optional[dict], by: str = "owner") -> None:
    session.add(
        RadarBlacklistAudit(
            action=action, symbol=symbol, by=by, reason=reason, detail=detail
        )
    )


async def add_symbol(session, symbol: str, category: str, reason: str,
                     source: str = "owner-ui", by: str = "owner") -> RadarBlacklist:
    symbol = symbol.strip().upper()
    if not symbol:
        raise AppError("MALFORMED_REQUEST", "رمز العملة مطلوب")
    if category not in VALID_CATEGORIES:
        raise AppError(
            "MALFORMED_REQUEST",
            f"فئة غير صالحة: {category!r} — الفئات الثماني: أ·ب·ج·د·هـ·و·ز·ح",
        )
    existing = await session.get(RadarBlacklist, symbol)
    if existing is not None:
        raise AppError(
            "BLACKLIST_SYMBOL_EXISTS",
            f"الرمز {symbol} موجود في البلاك ليست",
            detail={"symbol": symbol, "active": existing.active},
        )
    entry = RadarBlacklist(
        symbol=symbol, category=category, reason=reason, source=source,
        active=True, updated_by=by,
    )
    session.add(entry)
    _audit(session, "add", symbol, reason, {"category": category, "source": source}, by=by)
    await session.commit()
    invalidate_blacklist_cache()
    return entry


async def update_symbol(session, symbol: str, *, category: Optional[str] = None,
                        reason: Optional[str] = None, active: Optional[bool] = None,
                        by: str = "owner") -> RadarBlacklist:
    symbol = symbol.strip().upper()
    entry = await session.get(RadarBlacklist, symbol)
    if entry is None:
        raise AppError("BLACKLIST_SYMBOL_NOT_FOUND", f"الرمز {symbol} غير موجود في القائمة")
    before = {"category": entry.category, "reason": entry.reason, "active": entry.active}
    if category is not None:
        if category not in VALID_CATEGORIES:
            raise AppError("MALFORMED_REQUEST", f"فئة غير صالحة: {category!r}")
        entry.category = category
    if reason is not None:
        entry.reason = reason
    if active is not None:
        entry.active = active
    entry.updated_by = by
    _audit(session, "update", symbol, reason, {"before": before}, by=by)
    await session.commit()
    invalidate_blacklist_cache()
    return entry


async def logical_delete(session, symbol: str, by: str = "owner") -> RadarBlacklist:
    """حذف منطقي (active=false) — لا حذف فيزيائي."""
    symbol = symbol.strip().upper()
    entry = await session.get(RadarBlacklist, symbol)
    if entry is None:
        raise AppError("BLACKLIST_SYMBOL_NOT_FOUND", f"الرمز {symbol} غير موجود في القائمة")
    entry.active = False
    entry.updated_by = by
    _audit(session, "logical_delete", symbol, None, None, by=by)
    await session.commit()
    invalidate_blacklist_cache()
    return entry


async def restore(session, symbol: str, by: str = "owner") -> RadarBlacklist:
    symbol = symbol.strip().upper()
    entry = await session.get(RadarBlacklist, symbol)
    if entry is None:
        raise AppError("BLACKLIST_SYMBOL_NOT_FOUND", f"الرمز {symbol} غير موجود في القائمة")
    entry.active = True
    entry.updated_by = by
    _audit(session, "restore", symbol, None, None, by=by)
    await session.commit()
    invalidate_blacklist_cache()
    return entry


async def import_entries(session, entries: List[dict], mode: str = "merge",
                         by: str = "owner") -> dict:
    """استيراد القائمة (merge·replace) — بلا حذف فيزيائي أبداً."""
    added = updated = skipped = 0
    if mode == "replace":
        await session.execute(
            update(RadarBlacklist).values(active=False, updated_by=by)
        )
    for item in entries:
        symbol = str(item.get("symbol", "")).strip().upper()
        category = item.get("category", "ح")
        reason = item.get("reason", "")
        active = bool(item.get("active", True))
        if not symbol or category not in VALID_CATEGORIES:
            skipped += 1
            continue
        existing = await session.get(RadarBlacklist, symbol)
        if existing is None:
            session.add(
                RadarBlacklist(
                    symbol=symbol, category=category, reason=reason,
                    source=str(item.get("source", "import")), active=active, updated_by=by,
                )
            )
            added += 1
        elif mode == "merge":
            existing.category = category
            existing.reason = reason
            existing.active = active
            existing.updated_by = by
            updated += 1
        else:  # replace: موجود وسبق تعطيله في خطوة الاستبدال → أعد تفعيله
            existing.category = category
            existing.reason = reason
            existing.active = active
            existing.updated_by = by
            updated += 1
    _audit(session, "import", None, f"mode={mode}", {"added": added, "updated": updated, "skipped": skipped}, by=by)
    await session.commit()
    invalidate_blacklist_cache()
    return {"added": added, "updated": updated, "skipped": skipped}


async def ensure_blacklist_seeded() -> None:
    """تهيئة البذر عند الإقلاع (خارج دورة الطلب — آمنة ومعزولة)."""
    try:
        maker = r70_session_maker()
        async with maker() as session:
            async with catalog_write_lock(session):
                await seed_blacklist_if_empty(session)
    except Exception:  # noqa: BLE001
        logger.exception("R70 blacklist seed failed (non-fatal)")


# ---------------------------------------------------------------------------
# ✅ واجهة عالية المستوى (إدارة الجلسات داخلياً) — تستهلكها الراوترات
# ---------------------------------------------------------------------------
def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


def _entry_dict(e: RadarBlacklist) -> dict:
    return {
        "symbol": e.symbol, "category": e.category, "reason": e.reason,
        "source": e.source, "active": bool(e.active),
        "added_at": _iso(e.added_at), "updated_by": e.updated_by,
    }


async def active_bases() -> Set[str]:
    """قاعدة العملات المحظورة النشطة (بإدارة جلسة داخلية)."""
    maker = r70_session_maker()
    async with maker() as session:
        return await get_active_blacklist_bases(session)


async def list_entries(active_only: bool = False) -> List[dict]:
    maker = r70_session_maker()
    async with maker() as session:
        q = select(RadarBlacklist).order_by(RadarBlacklist.symbol.asc())
        if active_only:
            q = q.where(RadarBlacklist.active.is_(True))
        rows = (await session.execute(q)).scalars().all()
    return [_entry_dict(r) for r in rows]


async def add_entry(symbol: str, category: str, reason: str,
                    source: str = "owner-ui") -> dict:
    maker = r70_session_maker()
    async with maker() as session:
        entry = await add_symbol(session, symbol, category, reason, source)
        return _entry_dict(entry)


async def update_entry(symbol: str, *, category: Optional[str] = None,
                       reason: Optional[str] = None,
                       active: Optional[bool] = None) -> dict:
    maker = r70_session_maker()
    async with maker() as session:
        entry = await update_symbol(session, symbol, category=category,
                                    reason=reason, active=active)
        return _entry_dict(entry)


async def delete_entry(symbol: str) -> dict:
    """حذف منطقي (active=false) — لا حذف فيزيائي."""
    maker = r70_session_maker()
    async with maker() as session:
        entry = await logical_delete(session, symbol)
        return {"symbol": entry.symbol, "active": False,
                "deleted_at": _utcnow()}


async def restore_entry(symbol: str) -> dict:
    maker = r70_session_maker()
    async with maker() as session:
        entry = await restore(session, symbol)
        return {"symbol": entry.symbol, "active": True}


async def audit_trail() -> List[dict]:
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(RadarBlacklistAudit).order_by(RadarBlacklistAudit.id.desc())
        )).scalars().all()
    return [{
        "ts": _iso(r.ts), "action": r.action, "symbol": r.symbol, "by": r.by,
        "reason": r.reason, "detail": r.detail,
    } for r in rows]


async def reload() -> int:
    """إعادة تحميل حية (R32) — تعيد العدد النشط."""
    invalidate_blacklist_cache()
    bases = await active_bases()
    return len(bases)


async def import_entries_api(entries: List[dict], mode: str = "merge") -> dict:
    """استيراد القائمة (merge·replace) بإدارة جلسة داخلية."""
    maker = r70_session_maker()
    async with maker() as session:
        return await import_entries(session, entries, mode)
