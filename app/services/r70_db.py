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


# ===========================================================================
# ✅ RADAR-RM1-2545 — هجرة آمنة تلقائية عند الإقلاع (عمود جديد بلا ألم)
# ===========================================================================
# قاعدة Postgres القائمة تعمل بلا UndefinedColumn: الأعمدة الجديدة تُضاف
# بـ ADD COLUMN IF NOT EXISTS (لهجة postgresql) أو فحص PRAGMA + ADD COLUMN
# (لهجة sqlite) — idempotent تماماً: تكرارها بلا أثر. تُستدعى مرة عند
# إقلاع محرك الماسح (radar_supervisor.start) وبأول قراءة إعدادات من
# الراوتر (ensure_radar_schema) — بلا أي لمس لجداول عالم EXEC/التقييم.
_RADAR_SCHEMA_LOCK = None
_RADAR_SCHEMA_DONE = False

#: الأعمدة الجديدة: (جدول, عمود, تعريف postgres, تعريف sqlite-equivalent)
_RADAR_NEW_COLUMNS = (
    ("radar_settings", "radar_profile",
     "VARCHAR(32) NOT NULL DEFAULT 'rm1_2545'",
     "VARCHAR(32) NOT NULL DEFAULT 'rm1_2545'"),
    # ✅ DEPTH-LIQ-CTRL1 — مفاتيح تحكم مركزية في إعدادات الرادار (معطّلة افتراضياً)
    ("radar_settings", "exclude_tokenized_stocks_enabled",
     "BOOLEAN NOT NULL DEFAULT FALSE", "BOOLEAN NOT NULL DEFAULT 0"),
    ("radar_settings", "bypass_liquidity_depth_gates",
     "BOOLEAN NOT NULL DEFAULT FALSE", "BOOLEAN NOT NULL DEFAULT 0"),
    ("radar_coin_state", "gates_detail", "JSON", "JSON"),
    ("radar_coin_state", "trailing_reclaim_state", "JSON", "JSON"),
    ("radar_signals", "signal_snapshot", "JSON", "JSON"),
    ("radar_signals", "risk_profile", "JSON", "JSON"),
    # ✅ RM1-EXEC-TP-TRAIL1 — أعمدة جني الأرباح الجزئي والتريلينق القابلة للتخصيص
    ("exec_settings", "tp_trailing_enabled",
     "BOOLEAN NOT NULL DEFAULT TRUE", "BOOLEAN NOT NULL DEFAULT 1"),
    ("exec_settings", "partial_tp_levels", "JSON", "JSON"),
    ("exec_settings", "trailing_stop_enabled",
     "BOOLEAN NOT NULL DEFAULT TRUE", "BOOLEAN NOT NULL DEFAULT 1"),
    ("exec_settings", "trailing_stop_pct",
     "DOUBLE PRECISION NOT NULL DEFAULT 10.0", "REAL NOT NULL DEFAULT 10.0"),
    ("exec_positions", "risk_state", "JSON", "JSON"),
    # ✅ MULTI-STRATEGY-V1 — دعم تشغيل عدة استراتيجيات متوازية وتتبعها في السجل الموحّد
    ("exec_settings", "strategy_configs", "JSON", "JSON"),
    ("exec_positions", "strategy_key",
     "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'", "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'"),
    ("exec_positions", "strategy_name", "VARCHAR(96)", "VARCHAR(96)"),
    ("exec_orders", "strategy_key",
     "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'", "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'"),
    ("exec_orders", "strategy_name", "VARCHAR(96)", "VARCHAR(96)"),
    ("exec_trades", "strategy_key",
     "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'", "VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'"),
    ("exec_trades", "strategy_name", "VARCHAR(96)", "VARCHAR(96)"),
)


async def ensure_radar_schema() -> Dict[str, Any]:
    """إضافة أعمدة RADAR-RM1-2545 الناقصة إن لم تكن موجودة (idempotent).

    • postgresql: ALTER TABLE ... ADD COLUMN IF NOT EXISTS ... — عملية واحدة.
    • sqlite: فحص PRAGMA table_info ثم ADD COLUMN عند الغياب (SQLite لا
      يدعم IF NOT EXISTS في ADD COLUMN).
    • لهجات أخرى: تُتخطى بصمت (الجداول تُنشأها init_db من النماذج).

    ملاحظة rfq مهمة: إضافة radar_profile ب DEFAULT 'rm1_2545' تعني أن صف
    الإعدادات القائم في الإنتاج يتقلب للوضع الجديد تلقائياً عند أول تشغيل
    بعد النشر — وهذا هو قرار المالك الصريح («الافتراضي الجديد»). الرجوع
    للوضع القديم في أي لحظة: PATCH radar_profile=legacy_hh_hl_ema.
    """
    global _RADAR_SCHEMA_DONE
    out: Dict[str, Any] = {"added": [], "present": [], "dialect": None}
    maker = r70_session_maker()
    async with maker() as session:
        bind = session.get_bind()
        dialect = (getattr(bind, "dialect", None).name or "").lower()
        out["dialect"] = dialect
        if dialect == "postgresql":
            from sqlalchemy import text

            for table, col, pg_def, _lite_def in _RADAR_NEW_COLUMNS:
                try:
                    await session.execute(text(
                        f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "
                        f"{col} {pg_def}"))
                    out["added"].append(f"{table}.{col}")
                except Exception:  # noqa: BLE001 — عمود موجود أصلاً
                    out["present"].append(f"{table}.{col}")
            try:
                await session.execute(text(
                    "UPDATE radar_settings SET hot_scan_interval_minutes = 1 "
                    "WHERE radar_profile = 'rm1_2545' AND hot_scan_interval_minutes = 5"))
            except Exception:  # noqa: BLE001
                pass
            await session.commit()
        elif dialect == "sqlite":
            from sqlalchemy import text

            for table, col, _pg_def, lite_def in _RADAR_NEW_COLUMNS:
                rows = (await session.execute(text(
                    f"PRAGMA table_info({table})"))).fetchall()
                names = {str(r[1]) for r in rows} if rows else set()
                if not names:
                    out["present"].append(f"{table} (table missing)")
                    continue
                if col in names:
                    out["present"].append(f"{table}.{col}")
                    continue
                try:
                    await session.execute(text(
                        f"ALTER TABLE {table} ADD COLUMN {col} {lite_def}"))
                    out["added"].append(f"{table}.{col}")
                except Exception:  # noqa: BLE001
                    out["present"].append(f"{table}.{col}")
            try:
                await session.execute(text(
                    "UPDATE radar_settings SET hot_scan_interval_minutes = 1 "
                    "WHERE radar_profile = 'rm1_2545' AND hot_scan_interval_minutes = 5"))
            except Exception:  # noqa: BLE001
                pass
            await session.commit()
        else:
            out["present"] = ["skipped_unknown_dialect"]
    _RADAR_SCHEMA_DONE = True
    return out


async def ensure_radar_schema_once() -> None:
    """هجرة واحدة لكل عملية (حارس خيطي — بلا تكلفة عند كل نداء)."""
    global _RADAR_SCHEMA_LOCK, _RADAR_SCHEMA_DONE
    if _RADAR_SCHEMA_DONE:
        return
    import asyncio as _aio
    import threading as _th

    if _RADAR_SCHEMA_LOCK is None:
        _RADAR_SCHEMA_LOCK = _th.Lock()
    if _RADAR_SCHEMA_LOCK.acquire(blocking=False):
        try:
            if not _RADAR_SCHEMA_DONE:
                await ensure_radar_schema()
        finally:
            _RADAR_SCHEMA_LOCK.release()
    else:
        # هجرة تجري في خيط آخر الآن — مهلة قصيرة ثم أكمل (العمليات
        # idempotent فلا خطر تنافساً حتى لو جرى النداء مرتين)
        for _ in range(20):
            if _RADAR_SCHEMA_DONE:
                break
            await _aio.sleep(0.25)


__all__ += ["ensure_radar_schema", "ensure_radar_schema_once"]
