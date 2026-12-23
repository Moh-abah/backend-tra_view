# app/services/r70_boot_lock.py
"""✅ R70FIX1 — أقفال عابرة للعمليات (cross-process) لإقلاع متعدد العمال.

المشكلة المُصلَحة (من سجل الإنتاج):
  uvicorn بعمال متعددين = عمليات نظام منفصلة، لكل منها نسختها من الذاكرة:
    · `asyncio.Lock` داخل العملية لا يراها العامل الآخر إطلاقاً.
    · كل عامل يجلب exchangeInfo ويُدرج الصفوف نفسها → تكرار مفتاح
      (market_symbols_pkey: BTCUSDT) أو سباق pg_type في init_db.
    · كل عامل يُقلع محرك الماسح ومحرك التنفيذ → ازدواج كامل للمحركات الحية.

الحل — طبقة أقفال واحدة بلهجتين:
  PostgreSQL : أقفال استشارية (pg_advisory_xact_lock للمعاملات ·
               pg_try_advisory_lock كجلسة مفتوحة مدى عمر العملية).
  SQLite     : flock ملفية بجانب ملف القاعدة (نفس دلالات القفل الحصري).

فلسفة الفشل: كل حارس يفشل مفتوحاً (fail-open) مع تحذير — عطل القفل لا
يمنع إقلاع أي محرك أبداً (نفس فلسفة غير القاتل في كل R70).
"""
from __future__ import annotations

import fcntl
import logging
import os
import re
from typing import Optional

from sqlalchemy.pool import NullPool

from app.config import settings

logger = logging.getLogger(__name__)

# ── مفاتيح الأقفال الاستشارية (أرقام ثابتة — R70FIX1) ──────────────────
INITDB_LOCK_KEY = 47070       # إنشاء الجداول عبر العمال (pg_type race)
CATALOG_LOCK_KEY = 47071      # كتابة سجل السوق/بذر البلاك ليست
RADAR_ENGINE_LOCK_KEY = 47072 # إقلاع محرك الماسح — مرة واحدة عبر كل العمال
EXEC_ENGINE_LOCK_KEY = 47073  # إقلاع محرك التنفيذ — مرة واحدة عبر كل العمال
# ✅ EVAL-FIX1 (E3) — استشفاء إقلاع التقييم: قلب اليتيمة إلى paused مرة واحدة
# ✅ DEADLOCK-FIX1 (2026-12-20): تغيير المفتاح من 47074 → 47076 لمنع التصادم القاتل
# مع LIQUIDITY_ENGINE_LOCK_KEY = 47074 الذي كان يعلّق أحد عمال uvicorn إلى الأبد!
EVAL_BOOT_LOCK_KEY = 47076    # عبر كل عمال uvicorn (مفتاح مستقل تماماً)

_IS_SQLITE_URL = (settings.DATABASE_URL or "").startswith("sqlite")


def _sqlite_db_path() -> Optional[str]:
    """مسار ملف قاعدة SQLite من DATABASE_URL (أو None)."""
    url = settings.DATABASE_URL or ""
    m = re.match(r"^sqlite(?:\+aiosqlite)?:///(.*)$", url)
    if not m:
        return None
    path = m.group(1).split("?")[0]
    return path or None


# ---------------------------------------------------------------------------
# قفل كتابة السجل/الزرع — داخل معاملة جلسة مفتوحة (async)
# ---------------------------------------------------------------------------
class _FlockHolder:
    """قفل ملف حصري (SQLite) — يتحرر بإحكام الإغلاق."""

    __slots__ = ("fd", "path")

    def __init__(self, path: str) -> None:
        self.fd: Optional[int] = None
        self.path = path

    def acquire(self) -> None:
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(self.fd, fcntl.LOCK_EX)  # حصري — ينتظر حتى يفرغ الآخر

    def release(self) -> None:
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None


class catalog_write_lock:
    """قفل عابر للعمليات حول كتابات السجل المشتركة.

    PostgreSQL : pg_advisory_xact_lock على معاملة الجلسة المعطاة — يتحرر
                 تلقائياً عند commit/rollback (لا شيء في __aexit__).
    SQLite     : flock ملفي بجانب ملف القاعدة — يتحرر في __aexit__.

    الاستخدام:
        async with maker() as session:
            async with catalog_write_lock(session):
                ...كتابات الجلسة...
                await session.commit()
    """

    def __init__(self, session=None, key: int = CATALOG_LOCK_KEY) -> None:
        self.session = session
        self.key = int(key)  # ✅ EVAL-FIX1 — مفتاح قابل للتخصيص (قفل إقلاع التقييم)
        self._flock: Optional[_FlockHolder] = None
        self._used_pg_advisory = False

    async def __aenter__(self) -> "catalog_write_lock":
        if self.session is not None:
            try:
                dialect = self.session.get_bind().dialect.name
            except Exception:  # noqa: BLE001
                dialect = ""
            if dialect == "postgresql":
                try:
                    from sqlalchemy import text

                    await self.session.execute(
                        text("SELECT pg_advisory_xact_lock(:k)"),
                        {"k": self.key},
                    )
                    self._used_pg_advisory = True
                    return self
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "R70FIX1 catalog_write_lock: فشل قفل postgres الاستشاري — متابعة بلا قفل",
                        exc_info=True,
                    )
                    return self
        # SQLite (أو مجهول): قفل ملفي بجانب ملف القاعدة
        path = _sqlite_db_path()
        if path:
            try:
                flock = _FlockHolder(path + ".r70catalog.lock")
                flock.acquire()
                self._flock = flock
            except Exception:  # noqa: BLE001
                logger.warning(
                    "R70FIX1 catalog_write_lock: فشل قفل الملف — متابعة بلا قفل",
                    exc_info=True,
                )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        if self._flock is not None:
            try:
                self._flock.release()
            except Exception:  # noqa: BLE001
                logger.warning("R70FIX1 catalog_write_lock: تحرير القفل فشل", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# حارس إقلاع المحرك — قفل جلسة يعيش مدى عمر العملية (متزامن sync)
# ---------------------------------------------------------------------------
class EngineBootGuard:
    """محرك واحد فقط عبر كل عمال uvicorn.

    try_acquire():
      PostgreSQL : اتصال sync مخصص (psycopg2) يحمل pg_try_advisory_lock
                  مدى عمر العملية — اتصال العامل الماسك يبقى مفتوحاً،
                  وموته يُحرر القفل تلقائياً (استشفاء ذاتي عند إحياء uvicorn
                  للعامل).
      SQLite     : flock ملفي (LOCK_EX | LOCK_NB) — المحاولة الثانية تفشل فوراً.
      أي عطل     : fail-open مع تحذير — لا يُمنع إقلاع محرك أبداً.
    """

    def __init__(self, engine_name: str, key: int) -> None:
        self.engine_name = engine_name
        self.key = key
        self._conn: Optional[object] = None
        self._engine: Optional[object] = None
        self._fd: Optional[int] = None
        self.acquired = False

    # -- PostgreSQL helpers -------------------------------------------------
    @staticmethod
    def _sync_pg_url() -> Optional[str]:
        url = settings.DATABASE_URL or ""
        if not url.startswith("postgresql"):
            return None
        if url.startswith("postgresql+asyncpg://"):
            url = url.replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
        elif url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        # asyncpg-specific params لا يفهمها psycopg2 — ننزعها احتياطاً
        if "?" in url:
            base, _, qs = url.partition("?")
            kept = [
                kv
                for kv in qs.split("&")
                if kv.startswith(("sslmode=", "connect_timeout="))
            ]
            url = base + ("?" + "&".join(kept) if kept else "")
        return url

    def _try_acquire_pg(self) -> bool:
        sync_url = self._sync_pg_url()
        if not sync_url:
            return True  # ليست postgres (مجهولة) — fail-open
        from sqlalchemy import create_engine, text

        # ✅ PG-AUTOVACUUM-FIX1: استخدام AUTOCOMMIT لقفل الجلسة حتى لا تبقى الجلسة
        # في حالة `idle in transaction` ساعات طويلة فتمنع Postgres autovacuum من تنظيف المساحة الميتة!
        eng = create_engine(sync_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        conn = eng.connect()  # sync — يتصل فعلياً الآن
        got = conn.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": self.key}
        ).scalar()
        if got:
            self._engine = eng
            self._conn = conn
            return True
        conn.close()
        eng.dispose()
        return False

    def _try_acquire_sqlite(self) -> bool:
        path = _sqlite_db_path()
        if not path:
            return True  # لا يمكن تحديد المسار — fail-open
        lock_path = f"{path}.r70-engine-{self.engine_name}.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fd = fd
            return True
        except OSError:
            os.close(fd)
            return False

    def try_acquire(self) -> bool:
        """محاولة حصرية — True = أنت مالك المحرك · False = يعمل في عامل آخر."""
        try:
            if _IS_SQLITE_URL:
                ok = self._try_acquire_sqlite()
            else:
                ok = self._try_acquire_pg()
            if ok:
                self.acquired = True
            return ok
        except Exception:  # noqa: BLE001
            logger.warning(
                "R70FIX1 EngineBootGuard(%s): فشل الحارس — فشل مفتوح (إقلاع المحرك كما كان)",
                self.engine_name,
                exc_info=True,
            )
            return True  # fail-open

    def release(self) -> None:
        """تحرر نظيف عند إيقاف المحرك (فشل التحرير لا يضر — القفل يموت مع العملية)."""
        try:
            if self._conn is not None:
                from sqlalchemy import text

                try:
                    self._conn.execute(
                        text("SELECT pg_advisory_unlock(:k)"), {"k": self.key}
                    )
                except Exception:  # noqa: BLE001
                    pass
                self._conn.close()
                self._conn = None
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception:  # noqa: BLE001
                    pass
                self._engine = None
            if self._fd is not None:
                try:
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
                finally:
                    os.close(self._fd)
                    self._fd = None
            self.acquired = False
        except Exception:  # noqa: BLE001
            logger.warning(
                "R70FIX1 EngineBootGuard(%s): التحرير فشل (غير قاتل)", self.engine_name
            )


__all__ = [
    "INITDB_LOCK_KEY",
    "CATALOG_LOCK_KEY",
    "RADAR_ENGINE_LOCK_KEY",
    "EXEC_ENGINE_LOCK_KEY",
    "EVAL_BOOT_LOCK_KEY",
    "catalog_write_lock",
    "EngineBootGuard",
]
