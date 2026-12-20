# app/models/exec_models.py
"""✅ R70 §13.5/§14.2/§14.3 — جداول محرك التنفيذ (exec_* + trading_accounts).

لا مفتاح أجنبي واحد من exec_* إلى eval_* أو radar_* (C16) —
radar_signals.signal_id يُحفظ في exec_orders قيمة نصية بلا قيد أجنبي (إسناد).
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
    return Column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )


class TradingAccount(Base):
    """حساب التداول — ثنائي الاعتماد (خانة ديمو + خانة حقيقي — §14.2).

    الحذف منطقي + مسح فيزيائي للمفاتيح (C14). كل سجل مالي يحمل mode ختمه.
    """

    __tablename__ = "trading_accounts"

    id = _pk()
    label = Column(String(80), nullable=False)
    exchange = Column(String(16), nullable=False, default="binance")  # هذه الجولة حصراً
    mode = Column(String(16), nullable=False, default="testnet")  # testnet·live
    # خانة الديمو (testnet.binance.vision)
    testnet_api_key_enc = Column(Text, nullable=True)
    testnet_api_secret_enc = Column(Text, nullable=True)
    testnet_key_masked = Column(String(32), nullable=True)
    # خانة الحقيقي (api.binance.com)
    live_api_key_enc = Column(Text, nullable=True)
    live_api_secret_enc = Column(Text, nullable=True)
    live_key_masked = Column(String(32), nullable=True)
    status = Column(String(16), nullable=False, default="disabled")  # disabled·enabled·invalid
    permissions = Column(JSON, nullable=True)
    balance_snapshot = Column(JSON, nullable=True)
    auto_execute = Column(Boolean, nullable=False, default=False)
    symbol_allowlist = Column(JSON, nullable=True)
    symbol_blocklist = Column(JSON, nullable=True)
    notes = Column(Text, nullable=True)
    last_check_at = Column(DateTime, nullable=True)
    last_check_ok = Column(Boolean, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)
    deleted = Column(Boolean, nullable=False, default=False)  # حذف منطقي


DEFAULT_PARTIAL_TP_LEVELS = [
    {"profit_pct": 5.0, "close_pct": 25.0},
    {"profit_pct": 10.0, "close_pct": 25.0},
    {"profit_pct": 15.0, "close_pct": 25.0},
]


class ExecSettings(Base):
    """صف إعدادات واحد — مقابض المحرك بصدى effective_config (§13.5)."""

    __tablename__ = "exec_settings"

    id = Column(Integer, primary_key=True, default=1)
    engine_enabled = Column(Boolean, nullable=False, default=True)
    execution_mode = Column(String(32), nullable=False, default="manual_confirm")
    kill_switch_active = Column(Boolean, nullable=False, default=False)
    kill_switch_at = Column(DateTime, nullable=True)
    freeze_reason = Column(Text, nullable=True)
    daily_loss_limit_pct = Column(Float, nullable=False, default=5.0)
    max_open_positions = Column(Integer, nullable=False, default=10)
    max_quote_per_order = Column(Float, nullable=False, default=100.0)
    # ✅ R70FIX8 — سقف المراكز لكل رمز واحد (أمر المالك): مركز واحد لكل
    # عملة افتراضياً — إشارة ثانية على نفس العملة لا تفتح مركزاً جديداً
    # ما دام المركز الأول مفتوحاً. قابل للتحكم من الواجهة (PUT /exec/risk).
    max_positions_per_symbol = Column(Integer, nullable=False, default=1)
    quote_asset = Column(String(8), nullable=False, default="USDT")
    duplicate_protection = Column(Boolean, nullable=False, default=True)
    track_interval_seconds = Column(Integer, nullable=False, default=5)
    # ✅ RM1-EXEC-TP-TRAIL1 — جني الأرباح الجزئي (أرباع 5/10/15%) + التريلينق ستوب 10% (قابل للتخصيص)
    tp_trailing_enabled = Column(Boolean, nullable=False, default=True)
    partial_tp_levels = Column(JSON, nullable=True)
    trailing_stop_enabled = Column(Boolean, nullable=False, default=True)
    trailing_stop_pct = Column(Float, nullable=False, default=10.0)
    # ✅ MULTI-STRATEGY-V1 — إعدادات ومفاتيح تشغيل الاستراتيجيات الحية المتعددة
    strategy_configs = Column(JSON, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class ExecOrder(Base):
    """سجل الأوامر — دورة الحياة كاملة (§13.4). UNIQUE(signal_id, account_id) حيث المصدر signal (C15)."""

    __tablename__ = "exec_orders"
    __table_args__ = (
        Index("uq_signal_account", "signal_id", "account_id", unique=True),
        Index("ix_exec_orders_account", "account_id"),
        Index("ix_exec_orders_status", "status"),
    )

    id = _pk()
    account_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=False, index=True
    )
    mode = Column(String(16), nullable=False, default="testnet")  # ختم البيئة
    source = Column(String(16), nullable=False, default="manual")  # signal·manual
    signal_id = Column(String(64), nullable=True)  # نسخة إسناد نصية بلا FK (C16)
    signal_payload = Column(JSON, nullable=True)  # لقطة مجمّدة (لا تعتمد على بقاء الأصل)
    # ✅ MULTI-STRATEGY-V1 — هوية الاستراتيجية المنفّذة للأمر
    strategy_key = Column(String(48), nullable=False, default="rm1_v2", index=True)
    strategy_name = Column(String(96), nullable=True)
    symbol = Column(String(32), nullable=False)
    side = Column(String(8), nullable=False)  # BUY·SELL
    type = Column(String(16), nullable=False, default="MARKET")  # MARKET·LIMIT
    price = Column(Float, nullable=True)  # LIMIT فقط
    quote_amount = Column(Float, nullable=False)
    quantity = Column(Float, nullable=True)  # محسوب بفلاتر LOT_SIZE
    status = Column(String(24), nullable=False, default="created")
    # created→risk_passed→submitted→(partially_filled⇄)→filled
    # ├─►rejected · failed · blocked · canceled
    binance_order_id = Column(BigInteger, nullable=True)
    client_order_id = Column(String(64), nullable=False, index=True)  # idempotency
    filled_qty = Column(Float, nullable=True)
    avg_fill_price = Column(Float, nullable=True)
    risk_checks = Column(JSON, nullable=True)  # لقطة نتيجة كل بوابة
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    submitted_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class ExecPosition(Base):
    """المراكز — سبوت بلا بيع على المكشوف. UNIQUE(account_id, symbol) للمفتوحة."""

    __tablename__ = "exec_positions"
    __table_args__ = (
        Index("uq_open_position", "account_id", "symbol", "status"),
        Index("ix_exec_positions_account", "account_id"),
    )

    id = _pk()
    account_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=False, index=True
    )
    mode = Column(String(16), nullable=False, default="testnet")
    symbol = Column(String(32), nullable=False)
    # ✅ MULTI-STRATEGY-V1 — هوية الاستراتيجية (يسمح بمركزين مستقلين لنفس العملة لاستراتيجيتين مختلفتين)
    strategy_key = Column(String(48), nullable=False, default="rm1_v2", index=True)
    strategy_name = Column(String(96), nullable=True)
    status = Column(String(8), nullable=False, default="open")  # open·closed
    qty = Column(Float, nullable=False, default=0.0)
    avg_price = Column(Float, nullable=False, default=0.0)
    realized_pnl = Column(Float, nullable=False, default=0.0)
    # ✅ RM1-EXEC-TP-TRAIL1 — حالة التتبع الدائمة (initial_qty · peak_price · tp_hits · trailing_stop_price)
    risk_state = Column(JSON, nullable=True)
    opened_at = Column(DateTime, nullable=False, default=_utcnow)
    closed_at = Column(DateTime, nullable=True)


class ExecEvent(Base):
    """التدقيق الدائم — كل انتقال حالة وأمر وحركة مفتاح (لا يُحذف أبداً)."""

    __tablename__ = "exec_events"
    __table_args__ = (Index("ix_exec_events_ts", "ts"),)

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    account_id = Column(BigInteger, nullable=True, index=True)
    order_id = Column(BigInteger, nullable=True, index=True)
    signal_id = Column(String(64), nullable=True)
    event_type = Column(String(48), nullable=False)
    payload = Column(JSON, nullable=True)
    result = Column(String(24), nullable=True)
    trace = Column(Text, nullable=True)


class ExecTrade(Base):
    """قسم الصفقات المنفصل — كل تعبئة حقيقية (§14.3). UNIQUE(account_id, binance_trade_id)."""

    __tablename__ = "exec_trades"
    __table_args__ = (
        Index("uq_account_trade", "account_id", "binance_trade_id", unique=True),
        Index("ix_exec_trades_symbol", "symbol"),
    )

    id = _pk()
    account_id = Column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=False, index=True
    )
    mode = Column(String(16), nullable=False, default="testnet")
    binance_trade_id = Column(BigInteger, nullable=True)
    order_id = Column(BigInteger, nullable=True, index=True)  # null للمستورد تاريخياً
    position_id = Column(BigInteger, nullable=True, index=True)
    # ✅ MULTI-STRATEGY-V1 — هوية الاستراتيجية في سجل الصفقات الموحّد
    strategy_key = Column(String(48), nullable=False, default="rm1_v2", index=True)
    strategy_name = Column(String(96), nullable=True)
    symbol = Column(String(32), nullable=False)
    side = Column(String(8), nullable=False)
    price = Column(Float, nullable=False)
    qty = Column(Float, nullable=False)
    quote_qty = Column(Float, nullable=True)
    commission = Column(Float, nullable=True)
    commission_asset = Column(String(16), nullable=True)
    is_maker = Column(Boolean, nullable=True)
    source = Column(String(16), nullable=False, default="executed")  # executed·imported
    pnl = Column(Float, nullable=True)  # مجمّد عند إغلاق جزء من مركز
    traded_at = Column(BigInteger, nullable=True)  # epoch-ms
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class SystemNotification(Base):
    """الإشعارات العابرة للنظام (§14.4) — كتابة سلبية فقط، بلا أي FK.

    الاسم الفيزيائي system_notifications (تفادياً للتصادم مع جدول notifications
    القائم للمستخدمين — قاعدة الجراحة الآمنة T5: لا يُمس جدول قائم).
    """

    __tablename__ = "system_notifications"
    __table_args__ = (Index("ix_sys_notifications_ts", "ts"),)

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    engine = Column(String(16), nullable=False)  # eval·radar·exec·system
    category = Column(String(48), nullable=False)
    severity = Column(String(16), nullable=False, default="info")
    title = Column(String(255), nullable=False)
    body = Column(Text, nullable=True)
    payload = Column(JSON, nullable=True)  # هدف التنقل العميق
    read = Column(Boolean, nullable=False, default=False)
    read_at = Column(DateTime, nullable=True)


class NotificationConfig(Base):
    """إعدادات الإشعارات (أصوات/كتم) — يقرأها كل جهاز (§14.4)."""

    __tablename__ = "notification_config"

    id = Column(Integer, primary_key=True, default=1)
    sounds_enabled = Column(Boolean, nullable=False, default=True)
    muted_categories = Column(JSON, nullable=True)
    muted_severities = Column(JSON, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)
