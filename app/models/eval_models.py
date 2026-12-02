# app/models/eval_models.py
"""✅ R70 §5.1 — جداول عالم التقييم (جداول جديدة معزولة — لا يمس أي جدول قائم).

  eval_runs ──1:N──► eval_results
      └──1:N──► strategy_bindings ──1:N──► strategy_binding_coins

لا مفتاح أجنبي بين عالمَي المحركين إطلاقاً (الجسر قراءة بيانات فقط — C4).
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)

from app.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _pk():
    """مفتاح أساسي يتزايد تلقائياً — Integer على SQLite (rowid alias)
    وBigInteger على PostgreSQL (عقد int64)."""
    return Column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )


class EvalSettings(Base):
    """صف إعدادات محرك التقييم — مقابض + صدى effective_config (§3.13 E25/E26)."""

    __tablename__ = "eval_settings"

    id = Column(Integer, primary_key=True, default=1)
    default_workers = Column(Integer, nullable=False, default=4)
    default_compute = Column(String(8), nullable=False, default="auto")
    default_quote_asset = Column(String(8), nullable=False, default="USDT")
    fetch_chunk_size = Column(Integer, nullable=False, default=1000)
    prefetch_enabled = Column(Boolean, nullable=False, default=True)
    budget_self_cap_pct = Column(Float, nullable=False, default=40.0)
    store_first_enabled = Column(Boolean, nullable=False, default=True)
    task_memory_cap_mb = Column(Integer, nullable=False, default=2048)
    sources_order = Column(JSON, nullable=False,
                           default=lambda: ["binance", "kucoin", "bybit", "bitget"])
    sources_enabled = Column(JSON, nullable=False,
                             default=lambda: {"binance": True, "kucoin": True,
                                              "bybit": True, "bitget": True})
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class EvalRun(Base):
    """رأس التشغيلة — دورة الحياة §3.3."""

    __tablename__ = "eval_runs"
    __table_args__ = (Index("ix_eval_runs_state_created", "state", "created_at"),)

    id = _pk()
    source_type = Column(String(32), nullable=False, default="json")
    source_task_id = Column(BigInteger, nullable=True)
    source_backtest_id = Column(String(64), nullable=True)
    strategy_name = Column(String(255), nullable=True)
    config_snapshot = Column(JSON, nullable=False)  # حرفياً كما استُورد (C1)
    quote_asset = Column(String(8), nullable=False, default="USDT")
    date_from = Column(String(10), nullable=False, default="2020-01-01")
    date_to = Column(String(10), nullable=False)
    workers = Column(Integer, nullable=False, default=4)
    compute_mode = Column(String(8), nullable=False, default="auto")
    engine_core_version = Column(String(64), nullable=True)  # طابع إسناد فقط (§1.3)
    state = Column(String(16), nullable=False, default="created")
    progress = Column(JSON, nullable=True)  # ProgressInfo
    plan = Column(JSON, nullable=True)  # معاينة الخطة (E01)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)


class EvalResult(Base):
    """نتيجة كل عملة — كل المقاييس على مستوى العملة (§3.7)."""

    __tablename__ = "eval_results"
    __table_args__ = (
        Index("ix_eval_results_run", "run_id"),
        Index("ix_eval_results_run_symbol", "run_id", "symbol", unique=True),
    )

    id = _pk()
    run_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"),
        nullable=False,
        index=True,
    )
    symbol = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False, default="done")  # done·failed·excluded
    excluded_reason = Column(String(64), nullable=True)
    error = Column(Text, nullable=True)
    listing_date = Column(String(10), nullable=True)
    effective_start = Column(String(10), nullable=True)
    effective_end = Column(String(10), nullable=True)
    window_days = Column(Integer, nullable=True)
    flags = Column(JSON, nullable=True)  # ["full_window"|"clamped_to_listing"|"short_history"]
    candles_count = Column(Integer, nullable=True)
    data_source = Column(String(16), nullable=True)  # ختم مصدر المتسلسلة (S6)
    data_gaps = Column(JSON, nullable=True)  # [[from_ms,to_ms],...] غير قابلة للترميم (S2)
    initial_capital = Column(Float, nullable=True)
    final_capital = Column(Float, nullable=True)
    total_pnl = Column(Float, nullable=True)
    total_pnl_pct = Column(Float, nullable=True)
    gross_profit = Column(Float, nullable=True)
    gross_loss = Column(Float, nullable=True)
    total_trades = Column(Integer, nullable=True)
    winning_trades = Column(Integer, nullable=True)
    losing_trades = Column(Integer, nullable=True)
    win_rate_pct = Column(Float, nullable=True)
    loss_rate_pct = Column(Float, nullable=True)
    profit_factor = Column(Float, nullable=True)
    expectancy = Column(Float, nullable=True)
    avg_trade_pnl = Column(Float, nullable=True)
    best_trade = Column(Float, nullable=True)
    worst_trade = Column(Float, nullable=True)
    max_drawdown_pct = Column(Float, nullable=True)
    max_drawdown_abs = Column(Float, nullable=True)
    sharpe = Column(Float, nullable=True)
    sortino = Column(Float, nullable=True)
    calmar = Column(Float, nullable=True)
    duration_ms = Column(BigInteger, nullable=True)
    evaluated_at = Column(DateTime, nullable=True)
    verdict = Column(String(32), nullable=True)  # أداة عرضية فقط (§3.8)
    verdict_reason = Column(String(255), nullable=True)
    selected = Column(Boolean, nullable=False, default=False)


class EvalRunHeartbeat(Base):
    """✅ EVAL-FIX1 (E4) — نبض التشغيلة الحية في القاعدة (صف لكل تشغيلة).

    يكتبه المالك كل 5 ثوان (E2) ويقرأه أي عامل uvicorn — نهاية انقسام
    رؤية العمال بين عمال الخدمة المتعددين، وعمود النبض الذي يميز به
    استشفاء الإقلاع (E3) بين يتيمة ومالك حي.
    """

    __tablename__ = "eval_run_heartbeats"

    run_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
    )
    pid = Column(Integer, nullable=True)                 # عملية uvicorn المالكة
    process_started_at = Column(DateTime, nullable=True)  # عمر العملية المالكة
    last_beat_at = Column(DateTime, nullable=False, default=_utcnow)
    workers_json = Column(JSON, nullable=True)           # خانات العمال اللحظية
    state_summary = Column(JSON, nullable=True)          # phase/done/wave لحظياً


class StrategyBinding(Base):
    """رأس الربط — الجسر C4 (يكتبه التقييم ويستورده الماسح)."""

    __tablename__ = "strategy_bindings"

    id = _pk()
    strategy_name = Column(String(255), nullable=False)
    config_snapshot = Column(JSON, nullable=False)  # نسخة مستقلة مجمّدة
    source_run_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=False
    )
    quote_asset = Column(String(8), nullable=False, default="USDT")
    active = Column(Boolean, nullable=False, default=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    activated_at = Column(DateTime, nullable=True)
    deactivated_at = Column(DateTime, nullable=True)
    deleted_at = Column(DateTime, nullable=True)  # حذف منطقي


class StrategyBindingCoin(Base):
    """عملات الربط — بلقطة مقاييس كل عملة وقت الربط (§3.9.2)."""

    __tablename__ = "strategy_binding_coins"
    __table_args__ = (
        Index(
            "uq_binding_symbol", "binding_id", "symbol", unique=True
        ),
    )

    id = _pk()
    binding_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=False, index=True
    )
    symbol = Column(String(32), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    metrics_snapshot = Column(JSON, nullable=True)
    bound_at = Column(DateTime, nullable=False, default=_utcnow)
