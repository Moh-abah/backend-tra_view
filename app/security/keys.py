# app/security/keys.py
"""✅ R70 §13.2 (C14) — أمان مفاتيح حسابات التنفيذ (Fernet).

القواعد الملزمة:
  * المفتاحان يُخزنان مشفَّرين (Fernet — AES128-CBC + HMAC) والمفتاح الرئيسي
    من متغير البيئة EXEC_MASTER_KEY — لا يُخزَّن في القاعدة أبداً.
  * إن غاب EXEC_MASTER_KEY يُشتق مفتاح مستقر من SECRET_KEY القائم (تشغيل
    الساندبوكس) — مع تحذير صريح في السجل (الإنتاج يجب أن يحدده صريحاً).
  * يُحظر إرجاع المفتاح كاملاً في أي نقطة أو طباعته في أي سجل — القناع فقط.
  * الحذف المنطقي للحساب يمسح المفتاحين فيزيائياً (تُصفَّر أعمدة التشفير).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_fernet: Optional[Fernet] = None


def _load_fernet() -> Fernet:
    global _fernet
    if _fernet is not None:
        return _fernet
    master = os.environ.get("EXEC_MASTER_KEY", "").strip()
    if master:
        # مفتاح رئيسي صريح — يُطبَّع إلى مفتاح Fernet صالح 32-byte urlsafe
        digest = hashlib.sha256(master.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    else:
        # ساندبوكس: اشتقاق مستقر من SECRET_KEY القائم (بلا تخزين في القاعدة)
        from app.config import settings

        secret = str(getattr(settings, "SECRET_KEY", "") or "r70-sandbox-fallback")
        digest = hashlib.sha256(("r70::exec::".encode("utf-8")) + secret.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
        logger.warning(
            "EXEC_MASTER_KEY غير محدد — اشتُق مفتاح التشفير من SECRET_KEY "
            "(تشغيل ساندبوكس؛ حدد EXEC_MASTER_KEY في الإنتاج)"
        )
    _fernet = Fernet(key)
    return _fernet


def encrypt_secret(plain: str) -> str:
    """تشفير سر — يعيد نصاً مشفراً جاهزاً للتخزين."""
    if not plain:
        return ""
    return _load_fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    """فك سر مشفَّر — فشل الفك يعيد نصاً فارغاً (لا يرفع أبداً في مسارات العرض)."""
    if not token:
        return ""
    try:
        return _load_fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        logger.error("فك تشفير سر فشل (مفتاح رئيسي مغاير؟) — أعيد نصاً فارغاً")
        return ""


def mask_key(api_key: str) -> str:
    """قناع المفتاح للعرض فقط: n8fX…9Kq2 (C14 — المفتاح الكامل لا يظهر أبداً)."""
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return api_key[:2] + "…"
    return f"{api_key[:4]}…{api_key[-4:]}"


def encrypt_pair(api_key: str, api_secret: str) -> Tuple[str, str]:
    return encrypt_secret(api_key), encrypt_secret(api_secret)


def decrypt_pair(key_enc: Optional[str], secret_enc: Optional[str]) -> Tuple[str, str]:
    return decrypt_secret(key_enc or ""), decrypt_secret(secret_enc or "")


__all__ = [
    "encrypt_secret", "decrypt_secret", "mask_key",
    "encrypt_pair", "decrypt_pair",
]
