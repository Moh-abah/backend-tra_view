# app/liquidity_auto/storage.py
"""✅ LIQ-FUTURES-24-7-MASTER — قاعدة البيانات المستقلة (SQLite WAL).

✅ STATE-PERSIST-V5 (جولة 2026-12-09 — “لماذا لا يحفظ النظام حالته؟”):
  السبب الجذري الميداني: القاعدة كانت تعيش في طبقة الحاوية المؤقتة
  (/app/data) — أي إعادة بناء للحاوية (نشر V4) تمسحها بالكامل:
  الصفقات + الحساب والمفاتيح المشفرة + الإعدادات + أرشيف الفيبو.
  الطبقات الثلاث الجديدة:
  1) نشر مستقر: LIQ_AUTO_DB_PATH يشير داخل volume دائم
     (deploy/docker-compose.yml: liq_auto_state:/app/state) — بقاء
      فيزيائي عبر كل إعادة بناء/نشر.
  2) نسخ احتياطي دوّار (generation-2): liquidity_auto.db.bak + .bak.1
      بجانب الملف الحي على الـvolume نفسه — يُكتب عبر sqlite3 backup API
      (لقطة متسقة تشمل محتوى WAL) عند كل حدث مهم + مع كل نبضة (20ث)،
      واسترجاع تلقائي عند الإقلاع إذا وُجد الملف الحي مفقوداً/تالفاً
      والنسخة سلينة (حماية من تلف الملف نفسه — الطبقة الثانية).
  3) تصدير/استيراد كامل JSON (GET /state/export · POST /state/import)
      — نسخة خارجية قابلة للتنزيل تعيد بناء كل الجداول (المفاتيح تُنقل
      مشفرة Fernet كما هي — لا سرّ يخرج plaintext أبداً).
  عدادات اليوم أصبحت تعيش في القاعدة (عمود stats_today الموجود أصلاً —
  صفر ترحيل: نفس الجداول الأربعة ونفس الأعمدة) وتُسترجع عند إقلاع العامل.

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
import time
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

# ---------------------------------------------------------------------------
# ✅ STATE-PERSIST-V5 — مسارات النسخ الاحتياطية (تولد-2) بجوار الملف الحي
# ---------------------------------------------------------------------------
BACKUP_PATH = DB_PATH.with_suffix(DB_PATH.suffix + ".bak")
BACKUP_PATH_OLD = DB_PATH.with_suffix(DB_PATH.suffix + ".bak.1")
#: أقل فاصل بين نسختين متتاليتين (خنق — الحفظ المتكرر بلا جدوى إهدار)
BACKUP_MIN_INTERVAL_SEC = 5.0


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


#: ✅ RM1-FUTURES-V1: افتراضيات الجني الجزئي والتريلينق المطابقة لـ Spot (EXEC)
RM1_DEFAULT_PARTIAL_TP_LEVELS: List[Dict[str, float]] = [
    {"profit_pct": 5.0, "close_pct": 25.0},
    {"profit_pct": 10.0, "close_pct": 25.0},
    {"profit_pct": 15.0, "close_pct": 25.0},
]
RM1_DEFAULT_TRAILING_STOP_PCT: float = 10.0


def _default_rm1_tp_levels() -> List[Dict[str, float]]:
    return [dict(x) for x in RM1_DEFAULT_PARTIAL_TP_LEVELS]


# ===========================================================================
# 2) liq_auto_configs — إعدادات المحركات + حالة المحرك (الباب الرابع §2)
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
    # ✅ TP-ROE1: هدف جني الربح على الهامش % — NULL = معطل (سعري كما كان).
    # عند التفعيل يُحسب سعر TP من: حركة السعر% = tp_roe_pct / الرافعة —
    # مضمون لكل رمز مهما كانت رافعته (وضع MAX يعطي كل رمز أقصى رافعته
    # الخاصة 10x..125x — هذا يوحّد الهدف على الهامش بدل تشتته).
    long_tp_roe_pct = Column(Float)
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
    short_tp_roe_pct = Column(Float)  # ✅ TP-ROE1 — NULL = معطل (سعري)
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
    retest_tp_roe_pct = Column(Float)  # ✅ TP-ROE1 — NULL = معطل (سعري)

    # --- حالة محرك التنفيذ الآلي 24/7 (عابر للعمال عبر القاعدة) ---
    engine_enabled = Column(Boolean, nullable=False, default=False)
    engine_started_at = Column(DateTime)
    engine_last_beat_at = Column(DateTime)
    engine_last_error = Column(String(500))
    last_retest_scan_at = Column(JSON, nullable=False, default=dict)  # {"1h": {"at_ms":…,"symbols":…}}
    stats_today = Column(JSON, nullable=False, default=dict)  # {"date":"YYYY-MM-DD", counters…}

    # ✅ QUIET-POLL-V5.1: فاصل نداءات المطابقة على بايننس (ثوانٍ).
    # كان ثابتاً 6ث = 30 نداء/دقيقة موقعة (43,200/يوم) — الآن 45ث افتراضياً
    # قابل للتعديل من الواجهة [5..300]. TP/SL أوامر مرتاحة على المنصة
    # تُنفّذ من بايننس نفسها — هذه الدورة للكشف والتحديث فقط.
    reconcile_interval_sec = Column(Integer, nullable=False, default=45)

    # ✅ RM1-FUTURES-V1 — مصدر التنفيذ الرابع المعزول (RADAR-RM1-2545 على الفيوتشر)
    # مع نفس منظومة الجني الجزئي (25% @ +5%/+10%/+15%) والتريلينق (-10% من القمة).
    rm1_2545_enabled = Column(Boolean, nullable=True, default=False)
    rm1_partial_tp_levels = Column(JSON, nullable=True, default=_default_rm1_tp_levels)
    rm1_trailing_stop_pct = Column(Float, nullable=True, default=RM1_DEFAULT_TRAILING_STOP_PCT)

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
    source = Column(String(16), nullable=False, index=True)  # sieve_long|sieve_short|fibo_retest|rm1_2545
    dedup_key = Column(String(160), nullable=False, index=True)
    # ✅ MULTI-STRATEGY-V1 — هوية الاستراتيجية في سجل الفيوتشر الموحّد
    strategy_key = Column(String(48), nullable=False, default="rm1_v2", index=True)
    strategy_name = Column(String(96), nullable=True)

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
    tp_roe_pct = Column(Float)   # ✅ TP-ROE1: هدف ROE الفعلي لهذه الصفقة (NULL = سعري)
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

    # ✅ RM1-FUTURES-V1 — حالة الجني الجزئي والتريلينق لصفقات rm1_2545
    # {initial_qty, remaining_qty, peak_price, tp_hits, trailing_stop_price, trailing_stop_pct, ...}
    risk_state = Column(JSON)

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

# ===========================================================================
# ✅ STATE-PERSIST-V5 — نظام النسخ الاحتياطي الدوّار + الاسترجاع التلقائي
# ===========================================================================
import shutil  # noqa: E402
import sqlite3  # noqa: E402 — stdlib: backup API يأخذ لقطة متسقة تشمل WAL

_backup_lock = threading.Lock()
_backup_pending = threading.Event()
_backup_flusher_started = False
_backup_flusher_lock = threading.Lock()
_last_backup_ts = 0.0
_last_backup_at_iso: Optional[str] = None
_last_restore_info: Dict[str, Any] = {"restored": False, "from": None, "at": None, "reason": None}


def _candidate_ok(path: Path) -> bool:
    """هل ملف النسخة مرشح صالح للاسترجاع؟ (موجود · غير فارغ · integrity سليم ·
    فيه جدول الإعدادات) — أي استثناء = غير صالح."""
    try:
        if not path.exists() or path.stat().st_size <= 0:
            return False
        con = sqlite3.connect(str(path))
        try:
            row = con.execute("PRAGMA integrity_check").fetchone()
            if not row or str(row[0]).lower() != "ok":
                return False
            names = {
                r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            return "liq_auto_configs" in names
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return False


def _main_db_valid() -> bool:
    """صلاحية الملف الحي بنفس معايير المرشح (يُستخدم قبل الاسترجاع)."""
    try:
        if not DB_PATH.exists() or DB_PATH.stat().st_size <= 0:
            return False
        con = sqlite3.connect(str(DB_PATH))
        try:
            row = con.execute("PRAGMA integrity_check").fetchone()
            if not row or str(row[0]).lower() != "ok":
                return False
            names = {
                r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            return "liq_auto_configs" in names
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return False


def _drop_sidecars() -> None:
    """مسح ملفات -wal/-shm الجانبية بعد الاسترجاع (تُبنى من جديد نظيفة)."""
    for suffix in ("-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        try:
            if p.exists():
                p.unlink()
        except Exception:  # noqa: BLE001
            pass


def _maybe_restore_db_at_boot() -> None:
    """✅ الطبقة الثانية: استرجاع تلقائي عند الإقلاع قبل فتح أي محرك.

    السيناريوهات المفترضة (كلها ميدانية):
      * الملف الحي مفقود (حجم مطحون/مجلد مسح) و.bak سليمة ⇐ استرجاع.
      * الملف الحي تالف (integrity_check != ok / bytes قمامة) و.bak سليمة ⇐ استرجاع
        (الملف التالف يُنقل إلى .corrupt حتى لا يُفقد للتحقيق).
      * .bak تالفة و.bak.1 سليمة ⇐ استرجاع من الأقدم.
      * لا شيء سليم ⇐ إقلاع طبيعي بقاعدة جديدة (سلوك اليوم — بلا استرجاع كاذب).
    تُستدعى من init_db() مرة واحدة لكل عملية — عكس العملية آمن (نسخ مطابقة).
    """
    global _last_restore_info
    if _main_db_valid():
        return  # الملف الحي سليم — لا استرجاع
    reason = "missing"
    if DB_PATH.exists():
        reason = "corrupt"
    for cand, label in ((BACKUP_PATH, ".bak"), (BACKUP_PATH_OLD, ".bak.1")):
        if not _candidate_ok(cand):
            continue
        try:
            if reason == "corrupt":
                # نُبقي الملف التالف جانباً للتحقيق — لا نطمس الدليل
                corrupt_keep = DB_PATH.with_suffix(DB_PATH.suffix + ".corrupt")
                try:
                    shutil.copy2(DB_PATH, corrupt_keep)
                except Exception:  # noqa: BLE001
                    pass
            tmp_dest = DB_PATH.with_suffix(DB_PATH.suffix + ".restoring")
            shutil.copy2(cand, tmp_dest)
            _drop_sidecars()
            os.replace(tmp_dest, DB_PATH)
            _drop_sidecars()
            _last_restore_info = {
                "restored": True, "from": label,
                "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "reason": reason,
            }
            logger.warning(
                "liquidity_auto STATE-PERSIST: الملف الحي كان (%s) — استُرجعت القاعدة "
                "تلقائياً من النسخة %s (الصفقات/الحساب/الإعدادات/الأرشيف عادت). "
                "نسخة تالفة أُبقيت للتحقيق: %s",
                reason, label, str(DB_PATH.with_suffix(DB_PATH.suffix + ".corrupt")) if reason == "corrupt" else "-",
            )
            return
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: محاولة الاسترجاع من %s فشلت", label)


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


async def _migrate_v51_reconcile_interval(conn) -> None:
    """✅ QUIET-POLL-V5.1 — ترحيل قواعد V1..V5 القائمة: إضافة عمود
    reconcile_interval_sec (INTEGER NOT NULL DEFAULT 45) إن لم يوجد.

    create_all لا يضيف أعمدة لجداول موجودة — هذا هو الجسر. يستخدم
    PRAGMA table_info (يدويّاً بدل reflection) + ALTER TABLE ADD COLUMN
    (SQLite يدعم NOT NULL مع ثابت فقط — 45 ثابت).
    idempotent: وجود العمود ⇐ لا شيء. أي فشل يُسجل ولا يمنع الإقلاع.
    ✅ FIX-T16.5: اسم الجدول يُشتق من الموديل (liq_auto_configs جمع) —
    كان مكتوباً بالمفرد liq_auto_config ⇐ PRAGMA يعود فارغاً على قاعدة
    حقيقية ⇐ الترحيل يُتخطى بصمت والعمود لا يُضاف أبداً (كشفه فحص
    «بيانات الصف القائمة نجت» في T16.5).
    """
    try:
        from sqlalchemy import text

        tbl = LiqAutoConfig.__tablename__   # "liq_auto_configs" — من الموديل
        res = await conn.execute(text(f"PRAGMA table_info({tbl})"))
        cols = {str(r[1]) for r in res.fetchall()}
        if cols and "reconcile_interval_sec" not in cols:
            await conn.execute(text(
                f"ALTER TABLE {tbl} "
                "ADD COLUMN reconcile_interval_sec INTEGER NOT NULL DEFAULT 45"
            ))
            logger.info("liquidity_auto: ترحيل V5.1 — أُضيف عمود "
                        "reconcile_interval_sec (افتراضي 45ث) لقاعدة قائمة")
    except Exception:  # noqa: BLE001
        logger.exception("liquidity_auto: ترحيل V5.1 فشل (غير قاتل)")


async def _migrate_v6_tp_roe(conn) -> None:
    """✅ TP-ROE1 — ترحيل قواعد 1.5.x القائمة: إضافة 4 أعمدة قابلة للـNULL
    (3 على liq_auto_configs + 1 على liq_auto_trades). قابلة للـNULL بلا
    DEFAULT ⇐ أبسط صورة ALTER في SQLite (نفس نمط V5.1 حرفياً). idempotent:
    وجود العمود ⇐ لا شيء. أي فشل يُسجل ولا يمنع الإقلاع (غير قاتل).
    NULL = الميزة معطلة ⇐ سلوك ما قبل الترقية بت-بت (توافق عكسي كامل).
    """
    try:
        from sqlalchemy import text

        for tbl, cols in (
            (LiqAutoConfig.__tablename__,
             ("long_tp_roe_pct", "short_tp_roe_pct", "retest_tp_roe_pct")),
            (LiqAutoTrade.__tablename__, ("tp_roe_pct",)),
        ):
            res = await conn.execute(text(f"PRAGMA table_info({tbl})"))
            existing = {str(r[1]) for r in res.fetchall()}
            if not existing:
                continue
            for col in cols:
                if col in existing:
                    continue
                await conn.execute(text(
                    f"ALTER TABLE {tbl} ADD COLUMN {col} FLOAT"
                ))
                logger.info(
                    "liquidity_auto: ترحيل TP-ROE1 — أُضيف عمود %s.%s "
                    "(NULL = معطل — سلوك سعري كما كان)", tbl, col,
                )
    except Exception:  # noqa: BLE001
        logger.exception("liquidity_auto: ترحيل TP-ROE1 فشل (غير قاتل)")


async def _migrate_v7_rm1_2545(conn) -> None:
    """✅ RM1-FUTURES-V1: ترحيل idempotent لإضافة أعمدة مصدر rm1_2545 دون مساس
    بأي صف قائم في liquidity_auto.db."""
    try:
        from sqlalchemy import text

        cfg_cols = {
            r[1] for r in (await conn.execute(text("PRAGMA table_info(liq_auto_configs)"))).fetchall()
        }
        if "rm1_2545_enabled" not in cfg_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_configs ADD COLUMN rm1_2545_enabled BOOLEAN DEFAULT 0"
            ))
        if "rm1_partial_tp_levels" not in cfg_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_configs ADD COLUMN rm1_partial_tp_levels JSON"
            ))
        if "rm1_trailing_stop_pct" not in cfg_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_configs ADD COLUMN rm1_trailing_stop_pct FLOAT DEFAULT 10.0"
            ))

        tr_cols = {
            r[1] for r in (await conn.execute(text("PRAGMA table_info(liq_auto_trades)"))).fetchall()
        }
        if "risk_state" not in tr_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_trades ADD COLUMN risk_state JSON"
            ))
            logger.info("liquidity_auto: ترحيل RM1-FUTURES-V1 — أُضيفت أعمدة rm1_2545 و risk_state")
        # ✅ MULTI-STRATEGY-V1: ترحيل idempotent لأعمدة strategy_key و strategy_name
        if "strategy_key" not in tr_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_trades ADD COLUMN strategy_key VARCHAR(48) NOT NULL DEFAULT 'rm1_v2'"
            ))
        if "strategy_name" not in tr_cols:
            await conn.execute(text(
                "ALTER TABLE liq_auto_trades ADD COLUMN strategy_name VARCHAR(96)"
            ))
            logger.info("liquidity_auto: ترحيل MULTI-STRATEGY-V1 — أُضيفت أعمدة strategy_key و strategy_name")
    except Exception:  # noqa: BLE001
        logger.exception("liquidity_auto: ترحيل RM1-FUTURES-V1 فشل (غير قاتل)")


async def init_db() -> None:
    """إنشاء الجداول الأربعة (CREATE TABLE IF NOT EXISTS) + بذر صف الإعدادات.

    آمن للاستدعاء المتكرر ومن عدة عمال (idempotent) — لا يمس أي جدول قائم.
    ✅ STATE-PERSIST-V5: قبل أي شيء — استرجاع تلقائي إن كان الملف الحي
    مفقوداً/تالفاً وتوجد نسخة سليمة (بلا هذا لا معنى لفتح محرك على قاعدة فارغة).
    ✅ QUIET-POLL-V5.1: ترحيل ALTER — قواعد V1..V5 بلا العمود
    reconcile_interval_sec تُرقّى هنا (create_all لا يضيف أعمدة لجداول قائمة).
    """
    global _initialized
    _maybe_restore_db_at_boot()
    eng = _build_engine()
    try:
        async with eng.begin() as conn:
            await conn.run_sync(LABase.metadata.create_all)
            await _migrate_v51_reconcile_interval(conn)
            await _migrate_v6_tp_roe(conn)
            await _migrate_v7_rm1_2545(conn)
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


# ===========================================================================
# ✅ STATE-PERSIST-V5 — النسخ الاحتياطي الفعلي (snapshot دوّار تولد-2)
# ===========================================================================
def _write_state_backup_unlocked() -> bool:
    """لقطة متسقة عبر sqlite3 backup API (تشمل محتوى WAL) + تدوير تولد-2.

    الترتيب: .bak الحالية ⇐ .bak.1 (نُطمس القديمة القديمة) ثم اللقطة
    الجديدة ⇐ .bak. الكتابة عبر ملف مؤقت + os.replace (ذرية — لا توجد
    لحظة يكون فيها .bak نصف مكتوب). يعيد True عند النجاح.
    """
    global _last_backup_ts, _last_backup_at_iso
    if not DB_PATH.exists():
        return False
    tmp_path = BACKUP_PATH.with_suffix(BACKUP_PATH.suffix + ".tmp")
    try:
        src = sqlite3.connect(str(DB_PATH))
        try:
            dst = sqlite3.connect(str(tmp_path))
            try:
                src.backup(dst)  # لقطة متسقة حتى أثناء الكتابة المتزامنة
            finally:
                dst.close()
        finally:
            src.close()
        # تدوير: .bak ⇐ .bak.1 ثم اللقطة ⇐ .bak
        if BACKUP_PATH.exists():
            os.replace(BACKUP_PATH, BACKUP_PATH_OLD)
        os.replace(tmp_path, BACKUP_PATH)
        _last_backup_ts = time.time()
        _last_backup_at_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return True
    except Exception:  # noqa: BLE001
        logger.exception("liquidity_auto STATE-PERSIST: كتابة النسخة الاحتياطية فشلت")
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:  # noqa: BLE001
            pass
        return False


def _backup_flush_loop() -> None:
    """خيط خفي: ينتظر علم «معلّق» ثم ينفّذ لقطة بعد الخنق — أبداً لا يرفع."""
    while True:
        try:
            _backup_pending.wait()
            _backup_pending.clear()
            # خنق: نبضة العامل تطلب كل 20ث — الحد الأدنى بين لقطتين 5ث
            elapsed = time.time() - _last_backup_ts
            if elapsed < BACKUP_MIN_INTERVAL_SEC:
                time.sleep(max(0.0, BACKUP_MIN_INTERVAL_SEC - elapsed))
            with _backup_lock:
                _write_state_backup_unlocked()
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto STATE-PERSIST: خيط النسخ تعطل (دورة جديدة)")
            time.sleep(1.0)


def _ensure_backup_flusher() -> None:
    """إقلاع الخيط الخفي مرة واحدة فقط لكل عملية (كسول — عند أول طلب)."""
    global _backup_flusher_started
    if _backup_flusher_started:
        return
    with _backup_flusher_lock:
        if _backup_flusher_started:
            return
        try:
            t = threading.Thread(
                target=_backup_flush_loop,
                name="liq-auto-state-backup", daemon=True,
            )
            t.start()
            _backup_flusher_started = True
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: إقلاع خيط النسخ فشل (غير قاتل)")


def request_state_backup() -> None:
    """طلب نسخة احتياطية — fire-and-forget من أي خيط (عامل/uvicorn).

    أبداً لا يرفع ولا يحظر: يضبط العلم فقط والخيط الخفي ينفّذ بعد الخنق.
    مواضع الطلب: إضافة/تعديل/حذف حساب · تعديل إعدادات · تنفيذ صفقة ·
    إغلاق صفقة · الاستيراد · مع كل نبضة (20ث) — أقصى فقد نظري بين آخر
    لقطة وحدث مهم = ثوانٍ معدودة على نفس الـvolume.
    """
    try:
        _ensure_backup_flusher()
        _backup_pending.set()
    except Exception:  # noqa: BLE001
        pass


def force_state_backup() -> Dict[str, Any]:
    """نسخة فورية متزامنة (POST /state/backup والبطارية) — تتجاوز الخنق."""
    _ensure_backup_flusher()
    _backup_pending.clear()
    with _backup_lock:
        ok = _write_state_backup_unlocked()
    return {"ok": ok, **state_backup_info()}


def state_backup_info() -> Dict[str, Any]:
    """حالة الاستمرارية للعرض — بلوك persistence في عقد /status."""
    files: List[Dict[str, Any]] = []
    for p, role in ((BACKUP_PATH, "latest"), (BACKUP_PATH_OLD, "previous")):
        try:
            if p.exists():
                files.append({
                    "path": str(p), "role": role,
                    "bytes": int(p.stat().st_size),
                    "modified_at": datetime.fromtimestamp(
                        p.stat().st_mtime, tz=timezone.utc
                    ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
        except Exception:  # noqa: BLE001
            pass
    corrupt_keep = DB_PATH.with_suffix(DB_PATH.suffix + ".corrupt")
    return {
        "enabled": True,
        "db_path": str(DB_PATH),
        "volume_note": "LIQ_AUTO_DB_PATH — ثبّتها على volume دائم في docker-compose (deploy/docker-compose.yml)",
        "backup_files": files,
        "last_backup_at": _last_backup_at_iso,
        "restore_at_last_boot": dict(_last_restore_info),
        "corrupt_kept_for_inspection": str(corrupt_keep) if corrupt_keep.exists() else None,
        "min_interval_sec": BACKUP_MIN_INTERVAL_SEC,
    }


# ===========================================================================
# ✅ STATE-PERSIST-V5 — تصدير/استيراد كامل JSON (الطبقة الثالثة)
# ===========================================================================
def _row_to_dict(row, table) -> Dict[str, Any]:
    """تسطيح صف ORM إلى dict خام (datetime ⇐ ISO · JSON يبقى كما هو)."""
    out: Dict[str, Any] = {}
    for col in table.__table__.columns:
        try:
            v = getattr(row, col.name)
        except AttributeError:
            continue
        if isinstance(v, datetime):
            v = v.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if v else None
        out[col.name] = v
    return out


def _col_value_for_orm(v, col):
    """تطبيع قيمة من JSON المصدر إلى نوع عمود ORM (ISO ⇐ datetime)."""
    if v is None:
        return None
    if isinstance(col.type, DateTime) and isinstance(v, str):
        try:
            return datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
    return v


async def export_state() -> Dict[str, Any]:
    """نسخة كاملة من كل الحالة: الإعدادات + الحسابات (مفاتيح مشفرة كما هي —
    لا يخرج plaintext أبداً؛ فك التشفير يتطلب LIQ_AUTO_MASTER_KEY نفسه) +
    كل الصفقات + أرشيف الفيبو — جاهزة للتنزيل أو الاستيراد لاحقاً."""
    await ensure_db()
    maker = session_maker()
    async with maker() as session:
        cfg = await get_config_row(session)
        accounts = (
            await session.execute(select(LiqAutoAccount).order_by(LiqAutoAccount.id))
        ).scalars().all()
        trades = (
            await session.execute(select(LiqAutoTrade).order_by(LiqAutoTrade.id))
        ).scalars().all()
        retest = (
            await session.execute(select(LiqRetestSnapshot).order_by(LiqRetestSnapshot.id))
        ).scalars().all()
        try:
            from app.liquidity_auto import VERSION  # lazy — بلا دائرية عند الاستيراد
        except Exception:  # noqa: BLE001
            VERSION = "unknown"
        return {
            "meta": {
                "format": "liq-auto-state-v1",
                "version": VERSION,
                "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "db_path": str(DB_PATH),
                "counts": {
                    "accounts": len(accounts),
                    "trades": len(trades),
                    "retest_snapshots": len(retest),
                },
                "note": "المفاتيح مشفرة Fernet — تعمل عند الاستيراد بنفس LIQ_AUTO_MASTER_KEY",
            },
            "config": _row_to_dict(cfg, LiqAutoConfig),
            "accounts": [_row_to_dict(a, LiqAutoAccount) for a in accounts],
            "trades": [_row_to_dict(t, LiqAutoTrade) for t in trades],
            "retest": [_row_to_dict(r, LiqRetestSnapshot) for r in retest],
        }


async def import_state(payload: Dict[str, Any]) -> Dict[str, Any]:
    """استرجاع نسخة مصدّرة داخل القاعدة الحالية — معاملة واحدة.

    القواعد الصارمة:
      * config: تطبيق كل الأعمدة المعروفة على صف id=1 (حالة المحرك والتشغيل
        والإعدادات تعود كما كانت لحظة التصدير).
      * accounts: upsert بالمعرّف — موجودة ⇐ تحديث كامل؛ جديدة ⇐ إدراج بنفس id.
      * trades: dedup_key موجود مسبقاً ⇐ تخطي (لا تكرار أبداً — UNIQUE)؛
        غير موجود ⇐ إدراج (id يُعطى تلقائياً إن اختلف).
      * retest: تعارض (tf,symbol,first_break) ⇐ تخطي.
    في النهاية: طلب نسخة احتياطية فورية للحالة الجديدة.
    """
    await ensure_db()
    state = payload.get("state") if isinstance(payload.get("state"), dict) else payload
    for key in ("config", "accounts", "trades", "retest"):
        if key not in state or not isinstance(state[key], (dict, list)):
            raise ValueError(f"نسخة الحالة ناقصة المفتاح {key!r} — المتوقع مخرجات GET /state/export")

    counts = {"accounts_imported": 0, "accounts_updated": 0,
              "trades_imported": 0, "trades_skipped_dedup": 0,
              "retest_imported": 0, "retest_skipped": 0}
    maker = session_maker()
    async with maker() as session:
        # 1) الإعدادات + حالة المحرك كما كانت لحظة التصدير
        cfg = await get_config_row(session)
        for col in LiqAutoConfig.__table__.columns:
            if col.name in ("id",):
                continue
            if col.name in state["config"]:
                setattr(cfg, col.name, _col_value_for_orm(state["config"][col.name], col))
        await session.commit()

        # 2) الحسابات — upsert بنفس المعرّف (مرجع account_id في الصفقات يبقى صحيحاً)
        acc_by_id = {
            a.id: a for a in (
                await session.execute(select(LiqAutoAccount))
            ).scalars().all()
        }
        for a_src in state["accounts"]:
            try:
                aid = int(a_src.get("id"))
            except (TypeError, ValueError):
                continue
            existing = acc_by_id.get(aid)
            if existing is not None:
                target, bucket = existing, "accounts_updated"
            else:
                target = LiqAutoAccount(id=aid)
                session.add(target)
                bucket = "accounts_imported"
                acc_by_id[aid] = target
            for col in LiqAutoAccount.__table__.columns:
                if col.name == "id":
                    continue
                if col.name in a_src:
                    setattr(target, col.name, _col_value_for_orm(a_src[col.name], col))
            counts[bucket] += 1
        await session.commit()

        # 3) الصفقات — dedup_key هو الحارس (تعارض ⇐ تخطي)
        existing_dedups = {
            t.dedup_key for t in (
                await session.execute(select(LiqAutoTrade))
            ).scalars().all()
        }
        for t_src in state["trades"]:
            dk = t_src.get("dedup_key")
            if not dk or dk in existing_dedups:
                counts["trades_skipped_dedup"] += 1
                continue
            row = LiqAutoTrade()
            for col in LiqAutoTrade.__table__.columns:
                if col.name == "id":
                    continue  # معرّف جديد تلقائي — dedup هو هوية الصفقة الفعلية
                if col.name in t_src:
                    setattr(row, col.name, _col_value_for_orm(t_src[col.name], col))
            session.add(row)
            existing_dedups.add(dk)
            counts["trades_imported"] += 1
        await session.commit()

        # 4) أرشيف الفيبو — قيد الفريد (timeframe,symbol,first_break_time_ms)
        existing_uniq = {
            (s.timeframe, s.symbol, s.first_break_time_ms) for s in (
                await session.execute(select(LiqRetestSnapshot))
            ).scalars().all()
        }
        for r_src in state["retest"]:
            key = (r_src.get("timeframe"), r_src.get("symbol"), r_src.get("first_break_time_ms"))
            if key in existing_uniq:
                counts["retest_skipped"] += 1
                continue
            row = LiqRetestSnapshot()
            for col in LiqRetestSnapshot.__table__.columns:
                if col.name == "id":
                    continue
                if col.name in r_src:
                    setattr(row, col.name, _col_value_for_orm(r_src[col.name], col))
            session.add(row)
            existing_uniq.add(key)
            counts["retest_imported"] += 1
        await session.commit()

    request_state_backup()
    return {"imported": True, **counts}


__all__ = [
    "LABase",
    "LiqAutoAccount",
    "LiqAutoConfig",
    "LiqAutoTrade",
    "LiqRetestSnapshot",
    "DB_PATH",
    "BACKUP_PATH",
    "BACKUP_PATH_OLD",
    "init_db",
    "ensure_initialized",
    "ensure_db",
    "session_maker",
    "get_config_row",
    "get_active_account",
    "find_trade_by_dedup",
    "count_open_trades",
    "request_state_backup",
    "force_state_backup",
    "state_backup_info",
    "export_state",
    "import_state",
    "now_ms",
    "ms_to_iso",
    "dt_to_iso",
]
