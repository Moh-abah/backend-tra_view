# app/liquidity_auto/storage.py
"""✅ LIQ-FUTURES-24-7-MASTER — قاعدة البيانات المستقلة (SQLite WAL).

عزل كامل 100% (الباب الثامن 8.1):
  * ملف قاعدة مستقل تماماً: data/liquidity_auto.db (SQLite + WAL) —
    لا يمس قاعدة الإنتاج PostgreSQL/SQLite القائمة ولا جداولها، ولا
    alembic ولا أي ترحيل قديم.
  * جداول معزولة بأسماء liq_auto_* / liq_retest_* كما في الباب الرابع:
      liq_auto_accounts      — حسابات التداول ومفاتيح API المشفّرة
      liq_auto_configs       — إعدادات المحركات الثلاثة + حالة المحرك 24/7
      liq_auto_trades        — سجل كل الصفقات (منفذة/مفتوحة/مغلقة/مرفوضة)
      liq_retest_snapshots   — الأرشيف الدائم لراصد اختبار الفيبو
  * Declarative Base مستقل تماماً (LABase) — metadata خاص بهذه الوحدة
    فقط، فلا تتسرب جداولنا إلى قاعدة المشروع القائم أبداً.
  * مصنع جلسات لكل حلقة أحداث (نمط r70_session_maker): حلقة طلبات
    uvicorn ≠ حلقة خيط العامل 24/7 — كل حلقة محركها الخاص (NullPool).
  * كل التواريخ تُخزَّن UTC epoch-ms (عقد العرض بتوقيت مكة — عمل الفرونت).
"""
from __future__ import annotations

import asyncio
import logging
import os
import weakref
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# المسار المستقل (قابل للتخصيص بالبيئة — بلا أي مساس بقاعدة المشروع)
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "liquidity_auto.db"
DB_PATH = Path(os.environ.get("LIQ_AUTO_DB_PATH", "") or DEFAULT_DB_PATH).resolve()

#: حالة التشغيل عبر العمال تُكتب هنا (صف الإعدادات id=1) — عقد /status
STATUS_FRESH_SECONDS = 30


class LABase(DeclarativeBase):
    """Declarative Base مستقل 100% — metadata خاص بهذه الوحدة فقط."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


# ===========================================================================
# 1) liq_auto_accounts — حسابات التداول ومفاتيح API المشفّرة (الباب الرابع §1)
# ===========================================================================
class LiqAutoAccount(LABase):
    """حساب Binance Futures — المفاتيح مشفّرة Fernet ولا تُعاد أبداً للواجهة."""

    __tablename__ = "liq_auto_accounts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    exchange = Column(String(32), nullable=False, default="binance_futures")
    is_testnet = Column(Boolean, nullable=False, default=True)  # افتراضي ومؤمّن
    api_key_enc = Column(String(512), nullable=False, default="")
    api_secret_enc = Column(String(512), nullable=False, default="")
    api_key_masked = Column(String(32), nullable=False, default="")

    enabled = Column(Boolean, nullable=False, default=False)

    # عقد التنفيذ الصارم (القاعدة الذهبية 3)
    margin_type = Column(String(16), nullable=False, default="CROSSED")
    leverage_mode = Column(String(16), nullable=False, default="MAX")  # MAX | فل
    custom_leverage = Column(Integer)                                  # NULL = MAX
    margin_usd_per_trade = Column(Float, nullable=False, default=1.0)  # $1
    max_slippage_pct = Column(Float, nullable=False, default=2.0)      # ±2%
    max_open_positions = Column(Integer, nullable=False, default=15)
    auto_bump_min_notional = Column(Boolean, nullable=False, default=True)
    max_notional_per_trade_usd = Column(Float, nullable=False, default=0.0)  # 0 = بلا سقف

    # آخر مزامنة حية
    last_balance_usdt = Column(Float)
    last_available_usdt = Column(Float)
    last_sync_at = Column(DateTime)
    last_error = Column(String(500))

    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


# ===========================================================================
# 2) liq_auto_configs — إعدادات المحركات الثلاثة + حالة المحرك (الباب الرابع §2)
# ===========================================================================
class LiqAutoConfig(LABase):
    """صف إعدادات واحد (id=1) — مطابق 100% لإعدادات الواجهة الحالية."""

    __tablename__ = "liq_auto_configs"

    id = Column(Integer, primary_key=True, default=1)
    account_id = Column(Integer)  # الحساب النشط (NULL = أول حساب مفعّل)
    sim_side_mode = Column(String(8), nullable=False, default="long")  # long|short|both

    # --- إعدادات الغربال المشدّد LONG (sieve_long) ---
    long_enabled = Column(Boolean, nullable=False, default=True)
    long_auto_execute = Column(Boolean, nullable=False, default=False)
    long_tp_pct = Column(Float, nullable=False, default=15.0)
    long_sl_pct = Column(Float, nullable=False, default=7.0)
    long_timeframe = Column(String(8), nullable=False, default="15m")  # 15m|5m|1h|all
    long_signal_type = Column(String(4), nullable=False, default="S1")  # S1|S2|S3|all
    long_min_vol_ratio = Column(Float, nullable=False, default=1.5)
    long_max_vol_ratio = Column(Float, nullable=False, default=2.5)
    long_min_candle_usd_vol = Column(Float, nullable=False, default=500000.0)
    long_min_launch_ext_pct = Column(Float, nullable=False, default=4.0)
    long_max_launch_ext_pct = Column(Float, nullable=False, default=65.0)
    long_gate_filter = Column(String(16), nullable=False, default="all")  # all|struct|trend|struct_trend
    long_hide_stables = Column(Boolean, nullable=False, default=True)
    long_hide_stocks = Column(Boolean, nullable=False, default=True)

    # --- إعدادات البيع على المكشوف SHORT (sieve_short) ---
    short_enabled = Column(Boolean, nullable=False, default=True)
    short_auto_execute = Column(Boolean, nullable=False, default=False)
    short_tp_pct = Column(Float, nullable=False, default=10.0)
    short_sl_pct = Column(Float, nullable=False, default=6.0)
    short_min_vol_ratio = Column(Float, nullable=False, default=2.5)
    short_min_launch_ext_pct = Column(Float, nullable=False, default=8.0)
    short_require_no_struct = Column(Boolean, nullable=False, default=True)

    # --- إعدادات راصد اختبار الفيبو (fibo_retest) ---
    retest_enabled = Column(Boolean, nullable=False, default=True)
    retest_auto_execute = Column(Boolean, nullable=False, default=False)
    retest_timeframe = Column(String(8), nullable=False, default="1h")   # 15m|30m|1h
    retest_timeframes = Column(JSON, nullable=False, default=lambda: ["1h"])  # يمكن 15m+1h معاً
    retest_scan_interval_min = Column(Integer, nullable=False, default=15)    # 15|30|60
    retest_entry_mode = Column(String(16), nullable=False, default="confirmed")
    retest_golden_only = Column(Boolean, nullable=False, default=True)
    retest_tp_pct = Column(Float, nullable=False, default=15.0)
    retest_sl_pct = Column(Float, nullable=False, default=7.0)

    # --- حالة محرك التنفيذ الآلي 24/7 (عابر للعمال عبر القاعدة) ---
    engine_enabled = Column(Boolean, nullable=False, default=False)
    engine_started_at = Column(DateTime)
    engine_last_beat_at = Column(DateTime)
    engine_last_error = Column(String(500))
    last_retest_scan_at = Column(JSON, nullable=False, default=dict)  # {"1h": {"at_ms":…,"symbols":…}}
    stats_today = Column(JSON, nullable=False, default=dict)  # {"date":"YYYY-MM-DD", counters…}

    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


# ===========================================================================
# 3) liq_auto_trades — سجل كل الصفقات (الباب الرابع §3)
# ===========================================================================
class LiqAutoTrade(LABase):
    """صفقة واحدة: منفذة حياً / مفتوحة / مغلقة / مرفوضة — لا حذف أبداً.

    منع التكرار الحرفي (الباب التاسع §6): dedup_key فريد
    "{source}:{symbol}:{side}:{signal_time_ms}" — إعادة تشغيل السيرفر
    لا تعيد فتح نفس الصفقة أبداً (Zero Survivorship Bias: لا حذف بعد الإشارة).
    """

    __tablename__ = "liq_auto_trades"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_liq_auto_trade_dedup"),
    )

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(Integer)
    source = Column(String(16), nullable=False, index=True)  # sieve_long|sieve_short|fibo_retest
    dedup_key = Column(String(160), nullable=False, index=True)

    symbol = Column(String(24), nullable=False, index=True)
    side = Column(String(8), nullable=False)  # LONG|SHORT
    timeframe = Column(String(8))
    signal_label = Column(String(48))
    is_golden_explosion = Column(Boolean)

    signal_price = Column(Float)
    live_price_at_check = Column(Float)
    slippage_pct = Column(Float)
    fill_price = Column(Float)
    exit_price = Column(Float)
    mark_price = Column(Float)

    margin_type = Column(String(16), default="CROSSED")
    leverage_used = Column(Integer)
    margin_usd = Column(Float)
    notional_usd = Column(Float)
    quantity = Column(Float)

    tp_pct = Column(Float)
    sl_pct = Column(Float)
    tp_price = Column(Float)
    sl_price = Column(Float)
    liquidation_price = Column(Float)

    entry_order_id = Column(BigInteger)
    tp_order_id = Column(BigInteger)
    sl_order_id = Column(BigInteger)

    # open|hit_tp|hit_sl|closed_manual|liquidated|skipped_*|error
    status = Column(String(32), nullable=False, default="open", index=True)

    pnl_pct_on_price = Column(Float)
    roe_pct_on_margin = Column(Float)
    unrealized_pnl_usd = Column(Float)
    realized_pnl_usd = Column(Float)
    commission_usd = Column(Float)
    mfe_pct = Column(Float)
    mae_pct = Column(Float)

    reason_ar = Column(String(400))
    raw_exchange_error = Column(String(800))

    signal_time_ms = Column(BigInteger, index=True)
    entry_time_ms = Column(BigInteger)
    exit_time_ms = Column(BigInteger)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


# ===========================================================================
# 4) liq_retest_snapshots — الأرشيف الدائم لراصد اختبار الفيبو (الباب الرابع §4)
# ===========================================================================
class LiqRetestSnapshot(LABase):
    """لقطة نمط اختبار الفيبو (حالة لكل عملة×فريم×نمط) — محفوظة 24/7."""

    __tablename__ = "liq_retest_snapshots"
    __table_args__ = (
        UniqueConstraint("timeframe", "symbol", "first_break_time_ms",
                         name="uq_liq_retest_pattern"),
    )

    id = Column(Integer, primary_key=True, index=True)
    timeframe = Column(String(8), nullable=False, index=True)      # 15m|30m|1h
    symbol = Column(String(24), nullable=False, index=True)
    stage = Column(String(16), nullable=False, index=True)         # rebreak_now|retesting_now|first_breakout
    is_golden_explosion = Column(Boolean, nullable=False, default=False)
    archived_only = Column(Boolean, nullable=False, default=False, index=True)
    cancel_reason = Column(String(48))          # إضافة موثقة: سبب الإلغاء إن أُلغي

    launch_line = Column(Float, nullable=False)
    launch_source_tf = Column(String(8))        # إضافة موثقة: فريم حدث G-S1 المصدر
    current_price = Column(Float)
    dist_from_launch_pct = Column(Float)
    first_peak_price = Column(Float)
    first_peak_pct = Column(Float)
    retest_low_price = Column(Float)
    retest_depth_pct = Column(Float)
    bounce_from_retest_pct = Column(Float)
    initial_vol_mult = Column(Float)
    has_initial_liquidity = Column(Boolean)
    held_fibo_floor = Column(Boolean)
    score = Column(Integer)

    first_break_time_ms = Column(BigInteger, index=True)
    retest_time_ms = Column(BigInteger)
    retest_low_time_ms = Column(BigInteger)
    rebreak_time_ms = Column(BigInteger, index=True)

    confirmed_entry_json = Column(JSON)   # {price, time_ms, tp_pct, sl_pct, golden…}
    early_entry_json = Column(JSON)       # {price, time_ms, tp_pct, sl_pct}
    row_json = Column(JSON)               # صف حدث G-S1 المصدر (شفافية كاملة)

    first_seen_at_ms = Column(BigInteger, nullable=False, default=_now_ms)
    last_seen_at_ms = Column(BigInteger, nullable=False, default=_now_ms)


# ===========================================================================
# المحرك المعزول + مصنع الجلسات لكل حلقة أحداث (نمط r70_session_maker)
# ===========================================================================
import threading  # noqa: E402 — قفل مزامنة التهيئة عبر الخيوط

_init_lock = threading.Lock()
_initialized = False

# جلسات لكل حلقة أحداث: حلقة uvicorn ≠ حلقة خيط العامل
_makers: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, async_sessionmaker]" = (
    weakref.WeakKeyDictionary()
)
_maker_engines: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, object]" = (
    weakref.WeakKeyDictionary()
)
# محرك خاص بالتهيئة (يُتلف بعد الاستخدام — الجلسات تبقى لكل حلقة)


def _build_engine():
    """محرك SQLite معزول WAL — ملف مستقل تماماً عن قاعدة المشروع."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite+aiosqlite:///{DB_PATH}"
    eng = create_async_engine(
        url,
        future=True,
        connect_args={
            "check_same_thread": False,
            "timeout": 15.0,
        },
        pool_pre_ping=False,
    )

    # ✅ WAL + busy_timeout — كتابة متزامنة آمنة من حلقتي uvicorn والعامل
    @event.listens_for(eng.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return eng


async def init_db() -> None:
    """إنشاء الجداول الأربعة (CREATE TABLE IF NOT EXISTS) + بذر صف الإعدادات.

    آمن للاستدعاء المتكرر ومن عدة عمال (idempotent) — لا يمس أي جدول قائم.
    """
    global _initialized
    eng = _build_engine()
    try:
        async with eng.begin() as conn:
            await conn.run_sync(LABase.metadata.create_all)
        # بذر صف الإعدادات id=1 إن لم يوجد
        maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            row = (
                await session.execute(select(LiqAutoConfig).where(LiqAutoConfig.id == 1))
            ).scalar_one_or_none()
            if row is None:
                session.add(LiqAutoConfig(id=1))
                await session.commit()
    finally:
        await eng.dispose()
    _initialized = True


def ensure_initialized() -> None:
    """تهيئة كسولة من سياق متزامن (مسارات نادرة) — بلا حظر.

    تُستدعى دفاعياً من سياقات متزامنة؛ داخل حلقة حية تُجدوَل خلفياً.
    المسار الأساسي للراوتر والعامل هو ensure_db() (async — يهيئ فوراً).
    """
    if _initialized:
        return
    try:
        asyncio.get_running_loop()
        has_loop = True
    except RuntimeError:
        has_loop = False
    if has_loop:
        asyncio.get_running_loop().create_task(_safe_init())
    else:
        asyncio.run(_safe_init())


async def ensure_db() -> None:
    """تهيئة القاعدة إن لم تكن مهيأة — المسار الأساسي (سريعة وبلا حظر يُذكر)."""
    if not _initialized:
        await _safe_init()


async def _safe_init() -> None:
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        try:
            await init_db()
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: تهيئة القاعدة المستقلة فشلت (غير قاتل)")


def session_maker() -> async_sessionmaker:
    """مصنع جلسات جاهز للحلقة الجارية (يُبنى مرة واحدة لكل حلقة أحداث)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        maker = _makers.get(loop)
        if maker is not None:
            return maker
        eng = _build_engine()
        maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False, autoflush=False)
        _makers[loop] = maker
        _maker_engines[loop] = eng
        return maker
    # بلا حلقة جارية: مصنع مستقل كامل الاستقلال
    eng = _build_engine()
    return async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False, autoflush=False)


# ---------------------------------------------------------------------------
# مساعدات موحدة (توقيت UTC + ISO)
# ---------------------------------------------------------------------------
def now_ms() -> int:
    return _now_ms()


def ms_to_iso(ms: Optional[int]) -> Optional[str]:
    if ms is None:
        return None
    try:
        return datetime.fromtimestamp(int(ms) / 1000.0, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def dt_to_iso(v: Optional[datetime]) -> Optional[str]:
    if v is None:
        return None
    d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# عمليات جاهزة شائعة (تستخدمها الراوتر والمحركات)
# ---------------------------------------------------------------------------
async def get_config_row(session: AsyncSession) -> LiqAutoConfig:
    """صف الإعدادات id=1 (يُبذر تلقائياً عند أول قراءة)."""
    row = (
        await session.execute(select(LiqAutoConfig).where(LiqAutoConfig.id == 1))
    ).scalar_one_or_none()
    if row is None:
        row = LiqAutoConfig(id=1)
        session.add(row)
        await session.commit()
    return row


async def get_active_account(session: AsyncSession) -> Optional[LiqAutoAccount]:
    """الحساب النشط: config.account_id إن صحّ، وإلا أول حساب مفعّل."""
    cfg = await get_config_row(session)
    if cfg.account_id:
        acc = (
            await session.execute(
                select(LiqAutoAccount).where(LiqAutoAccount.id == int(cfg.account_id))
            )
        ).scalar_one_or_none()
        if acc is not None:
            return acc
    return (
        await session.execute(
            select(LiqAutoAccount)
            .where(LiqAutoAccount.enabled == True)  # noqa: E712
            .order_by(LiqAutoAccount.id.desc())
        )
    ).scalars().first()


async def find_trade_by_dedup(session: AsyncSession, dedup_key: str) -> Optional[LiqAutoTrade]:
    return (
        await session.execute(select(LiqAutoTrade).where(LiqAutoTrade.dedup_key == dedup_key))
    ).scalar_one_or_none()


async def count_open_trades(session: AsyncSession) -> int:
    return int(
        (
            await session.execute(
                select(func.count()).select_from(LiqAutoTrade).where(LiqAutoTrade.status == "open")
            )
        ).scalar()
        or 0
    )


__all__ = [
    "LABase",
    "LiqAutoAccount",
    "LiqAutoConfig",
    "LiqAutoTrade",
    "LiqRetestSnapshot",
    "DB_PATH",
    "init_db",
    "ensure_initialized",
    "ensure_db",
    "session_maker",
    "get_config_row",
    "get_active_account",
    "find_trade_by_dedup",
    "count_open_trades",
    "now_ms",
    "ms_to_iso",
    "dt_to_iso",
]
