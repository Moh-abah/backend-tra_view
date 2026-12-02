# app/schemas/r70_common.py
"""✅ R70 — أنواع مشتركة لأسكيمات المحركات الجديدة (§10.1 · §12.3).

قواعد الترجمة الحرفية:
  * أسماء الحقول كما وردت — بلا camelCase ولا rename.
  * datetime → نص ISO-8601 UTC بلاحقة Z (مثل 2025-07-18T05:45:00Z).
  * أزمنة الشموع epoch-milliseconds int64 (int بايثون — لا تحويل datetime).
  * الأرقام المالية float خام بلا أي تقريب.
  * null صريح (Optional) لا صفر صامت.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from pydantic import (
    BeforeValidator,
    Field,
    WrapSerializer,
)
from typing_extensions import Annotated


def _to_iso_z(value: Any, handler) -> Optional[str]:
    """تسلسل datetime إلى ISO-8601 UTC بلاحقة Z — حرفياً كما في §10.1."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        v = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        v = v.astimezone(timezone.utc)
        if v.microsecond:
            return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"
        return v.strftime("%Y-%m-%dT%H:%M:%SZ")
    return handler(value)


def _parse_dt_input(value: Any) -> Any:
    """قبول datetime الساذج/المُوقَّت ونصوص ISO في المدخلات."""
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value


#: نوع التاريخ-الوقت الموحد لكل أسكيمات R70 — يُسلسل دائماً ISO-8601 UTC Z.
IsoDateTime = Annotated[datetime, WrapSerializer(_to_iso_z, return_type=Optional[str])]
#: لمدخلات الطلبات التي تقبل نص ISO أو datetime.
IsoDateTimeInput = Annotated[datetime, BeforeValidator(_parse_dt_input)]


def utcnow() -> datetime:
    """الآن UTC ساذج (تمثيل التخزين المشترك)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


__all__ = ["IsoDateTime", "utcnow", "date", "datetime", "Field", "Optional"]
