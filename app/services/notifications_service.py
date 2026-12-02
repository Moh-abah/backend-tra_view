# app/services/notifications_service.py
"""✅ R70 §14.4 — الإشعارات العابرة للنظام (كتابة سلبية + قراءة).

جدول system_notifications مشترك سلبي (بلا أي FK): كل محرك يسجّل صفوفه
بنفسه عبر هذه الوحدة الرقيقة — لا يقرأ أحد جدول أحد ولا يستنتج منه
منطقاً (العزل C9/C16 محفوظ والجدول للعرض حصراً). التسليم polling.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, update

from app.services.r70_db import r70_session_maker
from app.models.exec_models import NotificationConfig, SystemNotification

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def notify(
    engine: str,
    category: str,
    severity: str,
    title: str,
    body: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> None:
    """تسجيل إشعار — فشل التسجيل لا يكسر أي محرك أبداً (كتابة سلبية)."""
    try:
        maker = r70_session_maker()
        async with maker() as session:
            session.add(SystemNotification(
                engine=engine, category=category, severity=severity,
                title=title, body=body, payload=payload, read=False,
            ))
            await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("notify(%s/%s) failed — swallowed (isolation)", engine, category)


async def list_notifications(
    page: int = 1, page_size: int = 50,
    engine: Optional[str] = None, category: Optional[str] = None,
    severity: Optional[str] = None, unread_only: bool = False,
) -> Dict:
    maker = r70_session_maker()
    async with maker() as session:
        q = select(SystemNotification)
        if engine:
            q = q.where(SystemNotification.engine == engine)
        if category:
            q = q.where(SystemNotification.category == category)
        if severity:
            q = q.where(SystemNotification.severity == severity)
        if unread_only:
            q = q.where(SystemNotification.read.is_(False))
        total = (await session.execute(
            select(func.count()).select_from(q.subquery())
        )).scalar() or 0
        unread = (await session.execute(
            select(func.count()).select_from(
                select(SystemNotification).where(SystemNotification.read.is_(False)).subquery()
            )
        )).scalar() or 0
        rows = (await session.execute(
            q.order_by(SystemNotification.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
    return {
        "rows": [_row_to_dict(r) for r in rows],
        "unread_count": int(unread),
        "total": int(total),
    }


def _row_to_dict(r: SystemNotification) -> Dict:
    return {
        "id": r.id, "ts": r.ts, "engine": r.engine, "category": r.category,
        "severity": r.severity, "title": r.title, "body": r.body,
        "payload": r.payload, "read": bool(r.read), "read_at": r.read_at,
    }


async def mark_read(ids: Optional[List[int]] = None, all_: bool = False) -> int:
    maker = r70_session_maker()
    async with maker() as session:
        if all_ or not ids:
            result = await session.execute(
                update(SystemNotification)
                .where(SystemNotification.read.is_(False))
                .values(read=True, read_at=_utcnow())
            )
            await session.commit()
            return result.rowcount or 0
        result = await session.execute(
            update(SystemNotification)
            .where(SystemNotification.id.in_(ids), SystemNotification.read.is_(False))
            .values(read=True, read_at=_utcnow())
        )
        await session.commit()
        return result.rowcount or 0


async def get_config() -> Dict:
    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(NotificationConfig, 1)
        if row is None:
            row = NotificationConfig(id=1)
            session.add(row)
            await session.commit()
    return {
        "sounds_enabled": bool(row.sounds_enabled),
        "muted_categories": row.muted_categories or [],
        "muted_severities": row.muted_severities or [],
    }


async def update_config(
    sounds_enabled: Optional[bool] = None,
    muted_categories: Optional[List[str]] = None,
    muted_severities: Optional[List[str]] = None,
) -> Dict:
    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(NotificationConfig, 1)
        if row is None:
            row = NotificationConfig(id=1)
            session.add(row)
        if sounds_enabled is not None:
            row.sounds_enabled = sounds_enabled
        if muted_categories is not None:
            row.muted_categories = muted_categories
        if muted_severities is not None:
            row.muted_severities = muted_severities
        await session.commit()
    return await get_config()
