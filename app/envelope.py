# app/envelope.py
"""✅ R70 — المظروف الموحد وكتالوج الأخطاء (عقد §10.2 · §10.6 · §13.7 · §14.7).

قواعد العقد (حرفية من R70):
  * كل نقاط المحركات الجديدة (eval/radar/exec/notifications) ترجع المظروف:
      {"ok": true,  "data": ..., "meta": {...}}     — النجاح
      {"ok": false, "error": {code, message, detail}} — الفشل
  * شكل FastAPI الافتراضي {"detail": ...} مرفوض في هذه العقود.
  * meta تظهر في القوائم المرقّمة فقط (total_rows/filtered_rows/page/page_size).
  * المسارات القائمة (backtest/market/...) لا تُمس — هذا النظام للمحركات الجديدة حصراً.
  * null صريح لا صفر صامت — التقريب عرض الفرونت-ند حصراً.

AppError: استثناء واحد يعبر عنه أي محرك جديد → معالج واحد في main.py يبني
الاستجابة حرفياً. المسارات القائمة لا ترفع AppError أبداً فلا يتغير سلوكها.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Generic, List, Optional, Type, TypeVar

from fastapi import FastAPI
from fastapi.responses import ORJSONResponse
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# نماذج المظروف (Pydantic v2 — أسماء حرفية من §10.2)
# ---------------------------------------------------------------------------
class EnvelopeMeta(BaseModel):
    """meta — تظهر في القوائم المرقّمة فقط."""

    total_rows: int = Field(..., description="إجمالي الصفوف قبل الفلترة")
    filtered_rows: int = Field(..., description="الصفوف بعد الفلترة")
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class Envelope(BaseModel, Generic[T]):
    """المظروف الموحد الإلزامي على كل نقاط المحركات الجديدة."""

    ok: bool = True
    data: Optional[T] = None
    meta: Optional[EnvelopeMeta] = None


class EnvelopeError(BaseModel):
    code: str = Field(..., description="رمز الآلة من الكتالوج")
    message: str = Field(..., description="رسالة إنسانية عربية")
    detail: Optional[Dict[str, Any]] = None


class ErrorEnvelope(BaseModel):
    ok: bool = False
    error: EnvelopeError


# ---------------------------------------------------------------------------
# كتالوج الأخطاء الموحد (أسماء الآلة — §10.6 + §13.7 + §14.7)
# ---------------------------------------------------------------------------
ERROR_CATALOG: Dict[str, int] = {
    # --- 400 ---
    "MALFORMED_REQUEST": 400,
    "SORT_COLUMN_INVALID": 400,
    "FILTER_COLUMN_INVALID": 400,
    "FROM_TO_REQUIRED": 400,
    "EXEC_QUANTITY_INVALID": 400,
    "EXEC_CHART_RANGE_INVALID": 400,
    # R70FIX5 — تحكم كامل بالحساب
    "EXEC_SYMBOL_UNKNOWN": 400,
    "EXEC_CLOSE_QTY_INVALID": 400,
    # --- 403 ---
    "EXEC_LIVE_FORBIDDEN": 403,
    # --- 404 ---
    "EVAL_RUN_NOT_FOUND": 404,
    "EVAL_RESULT_NOT_FOUND": 404,
    "BINDING_NOT_FOUND": 404,
    "STORE_SERIES_NOT_FOUND": 404,
    "RADAR_RESOURCE_NOT_FOUND": 404,
    "BLACKLIST_SYMBOL_NOT_FOUND": 404,
    "EXEC_ACCOUNT_NOT_FOUND": 404,
    "EXEC_ORDER_NOT_FOUND": 404,
    "EXEC_POSITION_NOT_FOUND": 404,
    "EXEC_TRADE_NOT_FOUND": 404,
    "EXEC_SIGNAL_NOT_FOUND": 404,
    "NOTIFICATION_NOT_FOUND": 404,
    # --- 409 ---
    "BINDING_ACTIVE_DELETE_FORBIDDEN": 409,
    "BLACKLIST_SYMBOL_EXISTS": 409,
    "STORE_STITCH_REJECTED": 409,
    "EXEC_ACCOUNT_ACTIVE_DELETE_FORBIDDEN": 409,
    "EXEC_SIGNAL_ALREADY_EXECUTED": 409,
    "EXEC_KILLSWITCH_ACTIVE": 409,
    # --- 422 ---
    "EVAL_SOURCE_INVALID": 422,
    "EVAL_RUN_STATE_INVALID": 422,
    "EVAL_RUN_NOT_READY": 422,
    "SELECTION_NOT_READY": 422,
    "EVAL_RESULT_NOT_SELECTED": 422,
    "GOLDEN_SYMBOL_ABSENT": 422,
    "STORE_REBIND_SCOPE": 422,
    "RADAR_ENGINE_STATE": 422,
    "EXEC_ACCOUNT_KEY_INVALID": 422,
    "EXEC_ACCOUNT_DISABLED": 422,
    "EXEC_ACCOUNT_INVALID": 422,
    "EXEC_SIGNAL_NOT_VALID": 422,
    "EXEC_ORDER_STATE_INVALID": 422,
    "EXEC_RISK_GATE_BLOCKED": 422,
    "EXEC_CREDENTIALS_SLOT_INVALID": 422,
    # R70FIX5 — تحكم كامل بالحساب
    "EXEC_POSITION_STATE_INVALID": 422,
    "EXEC_ASSET_BALANCE_EMPTY": 422,
    # --- 429 / 500 / 502 ---
    "RATE_LIMITED": 429,
    "ENGINE_INTERNAL_ERROR": 500,
    "EXEC_EXCHANGE_ERROR": 502,
}


class AppError(Exception):
    """استثناء موحد للمحركات الجديدة — يُترجم آلياً إلى مظروف الخطأ.

    Usage:
        raise AppError("EVAL_RUN_STATE_INVALID",
                       "لا يمكن إيقاف تشغيلة في حالة ready",
                       detail={"state": "ready"})
    """

    def __init__(
        self,
        code: str,
        message: str,
        detail: Optional[Dict[str, Any]] = None,
        http_status: Optional[int] = None,
        retry_after_seconds: Optional[int] = None,
    ) -> None:
        self.code = code
        self.message = message
        self.detail = detail or {}
        self.http_status = http_status or ERROR_CATALOG.get(code, 500)
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"{code}: {message}")

    def payload(self) -> Dict[str, Any]:
        err: Dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "detail": self.detail or None,
        }
        return {"ok": False, "error": err}


def register_exception_handlers(app: FastAPI) -> None:
    """تسجيل معالج AppError الوحيد — للمحركات الجديدة فقط.

    لا يمس شكل أخطاء المسارات القائمة إطلاقاً (هي لا ترفع AppError).
    """

    @app.exception_handler(AppError)
    async def _app_error_handler(request, exc: AppError):  # noqa: ANN001
        import uuid

        detail = dict(exc.detail or {})
        if exc.http_status >= 500:
            detail.setdefault("trace_id", str(uuid.uuid4()))
            logger.exception("AppError %s: %s", exc.code, exc.message)
        headers = {}
        if exc.code == "RATE_LIMITED" and exc.retry_after_seconds:
            headers["Retry-After"] = str(exc.retry_after_seconds)
        return ORJSONResponse(
            status_code=exc.http_status,
            content=exc.payload(),
            headers=headers or None,
        )


# ---------------------------------------------------------------------------
# مساعدات بناء الاستجابات (تستخدمها الراوترات — نفس الشكل حرفياً)
# ---------------------------------------------------------------------------
def ok_data(data: Any, meta: Optional[Dict[str, Any]] = None, status_code: int = 200):
    """بناء استجابة مظروف ناجحة (dict خام — يمر عبر SafeJSONResponse)."""
    body: Dict[str, Any] = {"ok": True, "data": data}
    if meta is not None:
        body["meta"] = meta
    return ORJSONResponse(status_code=status_code, content=body)


def build_meta(total_rows: int, filtered_rows: int, page: int, page_size: int) -> Dict[str, Any]:
    """meta القوائم المرقّمة (§3.7: total_rows/filtered_rows حرفياً)."""
    return {
        "total_rows": int(total_rows),
        "filtered_rows": int(filtered_rows),
        "page": int(page),
        "page_size": int(page_size),
    }


# ---------------------------------------------------------------------------
# محلل الفلترة الموحد: f=column:op:value (§10.1)
# ---------------------------------------------------------------------------
ALLOWED_FILTER_OPS = {"eq", "gte", "lte", "between"}


def parse_filters(f_params: List[str], allowed_columns: set) -> List[Dict[str, Any]]:
    """تحليل معاملات f المكررة إلى شروط — عمود غير معلن → FILTER_COLUMN_INVALID."""
    out: List[Dict[str, Any]] = []
    for raw in f_params or []:
        if not raw:
            continue
        parts = raw.split(":", 2)
        if len(parts) < 3:
            raise AppError(
                "FILTER_COLUMN_INVALID",
                f"صيغة فلترة مشوهة: {raw!r} — المتوقع column:op:value",
            )
        column, op, value = parts[0], parts[1].lower(), parts[2]
        if column not in allowed_columns:
            raise AppError(
                "FILTER_COLUMN_INVALID", f"عمود فلترة غير معلن في الأسكيمات: {column!r}"
            )
        if op not in ALLOWED_FILTER_OPS:
            raise AppError(
                "FILTER_COLUMN_INVALID",
                f"عملية فلترة غير مدعومة: {op!r} — المتوقع eq/gte/lte/between",
            )
        values: Any = value
        if op == "between":
            pair = value.split(",", 1)
            if len(pair) != 2:
                raise AppError(
                    "FILTER_COLUMN_INVALID",
                    f"قيمة between يجب أن تكون v1,v2 — ورد: {value!r}",
                )
            values = pair
        out.append({"column": column, "op": op, "value": values})
    return out


def assert_sort_column(sort_by: Optional[str], allowed_columns: set, default: str) -> str:
    """التحقق من عمود الفرز — عمود غير معروف → SORT_COLUMN_INVALID (§10.1)."""
    if not sort_by:
        return default
    if sort_by not in allowed_columns:
        raise AppError(
            "SORT_COLUMN_INVALID", f"عمود فرز غير معلن في الأسكيمات: {sort_by!r}"
        )
    return sort_by


__all__ = [
    "Envelope",
    "EnvelopeMeta",
    "EnvelopeError",
    "ErrorEnvelope",
    "AppError",
    "ERROR_CATALOG",
    "register_exception_handlers",
    "ok_data",
    "build_meta",
    "parse_filters",
    "assert_sort_column",
]
