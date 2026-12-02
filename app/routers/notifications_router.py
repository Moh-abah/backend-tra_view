# app/routers/notifications_router.py
"""✅ R70 §14.4 — الإشعارات العابرة للنظام (راوتر مشترك · 4 نقاط · 3 مسارات).

جدول system_notifications مشترك سلبي (بلا أي FK): كل محرك يسجّل صفوفه
بنفسه — هذا الراوتر للعرض والقراءة والتكوين فقط. التسليم polling
(10ث عادي · 5ث مع أوامر جارية — لا WebSocket هذه الجولة حدّ §9 الأصلي).
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Query

from app.envelope import AppError, build_meta, ok_data
from app.schemas.exec_dto import (
    NotificationsConfigUpdateRequest,
    NotificationsReadRequest,
)
from app.services import notifications_service

router = APIRouter(tags=["R70 · الإشعارات Notifications"])


@router.get("")
async def list_notifications(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    engine: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    unread_only: bool = Query(False),
):
    """N01 — قائمة الإشعارات + unread_count (فلاتر engine/category/severity)."""
    result = await notifications_service.list_notifications(
        page=page, page_size=page_size, engine=engine,
        category=category, severity=severity, unread_only=unread_only,
    )
    total = result["total"]
    return ok_data({
        "rows": [
            {
                "id": r["id"], "ts": r["ts"], "engine": r["engine"],
                "category": r["category"], "severity": r["severity"],
                "title": r["title"], "body": r["body"],
                "payload": r["payload"] or {}, "read": r["read"],
                "read_at": r["read_at"],
            }
            for r in result["rows"]
        ],
        "unread_count": result["unread_count"],
        "poll_interval_seconds": 5,  # 5ث مع أوامر جارية · 10ث عادي (§14.4)
    }, build_meta(total, total, page, page_size))


@router.post("/read")
async def mark_notifications_read(payload: NotificationsReadRequest):
    """N02 — تعليم المقروء (مصفوفة ids أو "all")."""
    if payload.ids == "all" or payload.ids is None or (
        isinstance(payload.ids, list) and not payload.ids
    ):
        count = await notifications_service.mark_read(all_=True)
    elif isinstance(payload.ids, list):
        ids: List[int] = []
        for x in payload.ids:
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                raise AppError("MALFORMED_REQUEST",
                               f"معرّف إشعار غير صالح: {x!r}")
        count = await notifications_service.mark_read(ids=ids)
    else:
        raise AppError("MALFORMED_REQUEST",
                       'ids يجب مصفوفة أعداد أو النص "all"')
    return ok_data({"marked_read": int(count)})


@router.get("/config")
async def notifications_config():
    """N03 — تكوين الأصوات والكتم (يقرأه كل جهاز §14.4)."""
    cfg = await notifications_service.get_config()
    return ok_data(cfg)


@router.put("/config")
async def notifications_config_put(payload: NotificationsConfigUpdateRequest):
    """N04 — تعديل التكوين (تفعيل/كتم الفئات) + صدى."""
    cfg = await notifications_service.update_config(
        sounds_enabled=payload.sounds_enabled,
        muted_categories=payload.muted_categories,
        muted_severities=payload.muted_severities,
    )
    return ok_data(cfg)
