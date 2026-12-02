# app/services/r70_db.py
"""✅ R70 — مصنع الجلسات المعزول لمحركات الجولة (EVAL·RADAR·EXEC·الإشعارات).

`build_isolated_session_maker` في المشروع القائم يعيد tuple ‏(session_maker, engine) —
هذا الغلاف يعيد session_maker فقط ويحتفظ بمرجع المحرك حياً لكل حلقة أحداث
(NullPool — لا اتصالات مسبقة تُحتجز، والمحرك يُتاح للتخلص عند إغلاق الحلقة).

نمط الاستخدام داخل محركات R70 حصراً:
    maker = r70_session_maker()
    async with maker() as session:
        ...
"""
from __future__ import annotations

import asyncio
import weakref
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.session import build_isolated_session_maker

# مصنع لكل حلقة أحداث (نفس فلسفة المشروع القائم — لا مشاركة عبر الحلقات)
_makers: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, async_sessionmaker]" = (
    weakref.WeakKeyDictionary()
)
# مراجع المحركات تبقى حية طوال عمر حلقتها (التخلص عند موت الحلقة)
_engines: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, object]" = (
    weakref.WeakKeyDictionary()
)


def r70_session_maker() -> async_sessionmaker:
    """session_maker جاهز للحلقة الجارية — يُبنى مرة واحدة لكل حلقة أحداث."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # سياق متزامن (عمليات العمال) — حلقة مؤقتة خاصة
        loop = None
    if loop is not None:
        maker = _makers.get(loop)
        if maker is not None:
            return maker
        session_maker, engine = build_isolated_session_maker()
        _makers[loop] = session_maker
        _engines[loop] = engine
        return session_maker
    # بلا حلقة جارية: مصنع جديد كامل الاستقلال (المستدعي يستهلكه فوراً)
    session_maker, _engine = build_isolated_session_maker()
    return session_maker


__all__ = ["r70_session_maker"]
