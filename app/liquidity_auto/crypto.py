# app/liquidity_auto/crypto.py
"""✅ LIQ-FUTURES-24-7-MASTER — تشفير مفاتيح Binance API (Fernet — AES).

القاعدة الذهبية رقم 4 في الجولة:
  * مفاتيح Binance (API Key + API Secret) تُشفَّر وتُحفظ حصراً في قاعدة
    بيانات الباك-إند المعزولة (data/liquidity_auto.db) بتشفير Fernet
    (AES-128-CBC + HMAC-SHA256 — مكتبة cryptography).
  * المفتاح الرئيسي من متغير البيئة LIQ_AUTO_MASTER_KEY (الإنتاج) —
    لا يُخزَّن في القاعدة أبداً.
  * إن غاب LIQ_AUTO_MASTER_KEY يُشتق مفتاح مستقر من SECRET_KEY القائم
    بنطاق اشتقاق خاص بهذه الوحدة (namespace مستقل عن محرك EXEC القديم
    حتى لا يتقاطع مفتاحان أبداً) — مع تحذير صريح في السجل.
  * يُحظر إرجاع API Secret في أي نقطة إطلاقاً — يُعاد api_key_masked
    فقط بصيغة a8f3••••91cd (أول 4 + نقاط + آخر 4).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

#: نطاق اشتقاق مستقل — لا يتقاطع مع أي محرك قائم (EXEC يستخدم "r70::exec::")
_DERIVATION_NAMESPACE = "liq-auto::v1::"

_fernet: Optional[Fernet] = None


def _load_fernet() -> Fernet:
    """تحميل Fernet بمفتاح رئيسي واحد مستقر عبر إعادة التشغيل."""
    global _fernet
    if _fernet is not None:
        return _fernet
    master = os.environ.get("LIQ_AUTO_MASTER_KEY", "").strip()
    if master:
        # مفتاح رئيسي صريح — يُطبَّع إلى مفتاح Fernet صالح 32-byte urlsafe
        digest = hashlib.sha256(master.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    else:
        # ساندبوكس: اشتقاق مستقر من SECRET_KEY القائم (بلا تخزين في القاعدة)
        try:
            from app.config import settings

            secret = str(getattr(settings, "SECRET_KEY", "") or "liq-auto-sandbox-fallback")
        except Exception:  # noqa: BLE001 — عزل كامل: الإعدادات ليست شرط تشغيل
            secret = "liq-auto-sandbox-fallback"
        digest = hashlib.sha256(
            (_DERIVATION_NAMESPACE + "keys::").encode("utf-8") + secret.encode("utf-8")
        ).digest()
        key = base64.urlsafe_b64encode(digest)
        logger.warning(
            "LIQ_AUTO_MASTER_KEY غير محدد — اشتُق مفتاح تشفير مفاتيح Binance "
            "من SECRET_KEY بنطاق liq-auto (تشغيل ساندبوكس؛ حدد "
            "LIQ_AUTO_MASTER_KEY في الإنتاج)"
        )
    _fernet = Fernet(key)
    return _fernet


def encrypt_secret(plain: str) -> str:
    """تشفير سر — يعيد نصاً مشفراً جاهزاً للتخزين في القاعدة."""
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
        logger.error(
            "فك تشفير مفتاح Binance فشل (LIQ_AUTO_MASTER_KEY مغاير؟) — أعيد نصاً فارغاً"
        )
        return ""


def mask_key(api_key: str) -> str:
    """قناع المفتاح للعرض فقط: a8f3••••91cd (السر الكامل لا يظهر أبداً)."""
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return api_key[:2] + "••••"
    return f"{api_key[:4]}{'•' * 4}{api_key[-4:]}"


def encrypt_pair(api_key: str, api_secret: str) -> Tuple[str, str]:
    """تشفير زوج المفاتيح معاً (api_key_enc, api_secret_enc)."""
    return encrypt_secret(api_key), encrypt_secret(api_secret)


def decrypt_pair(key_enc: Optional[str], secret_enc: Optional[str]) -> Tuple[str, str]:
    """فك زوج المفاتيح (يُقرأ لحظة النداء فقط — لا تخزين في الذاكرة)."""
    return decrypt_secret(key_enc or ""), decrypt_secret(secret_enc or "")


__all__ = [
    "encrypt_secret",
    "decrypt_secret",
    "mask_key",
    "encrypt_pair",
    "decrypt_pair",
]
