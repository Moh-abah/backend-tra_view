# app/schemas/exec_dto.py
"""✅ R70 §13/§14 — أسكيمات محرك التنفيذ (EXEC) + الإشعارات + حزمة الشارت."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.schemas.r70_common import IsoDateTime


# ---------------------------------------------------------------------------
# الحسابات (§13.3 · §14.2)
# ---------------------------------------------------------------------------
class AccountCheckInfo(BaseModel):
    ok: bool = False
    balances_count: int = 0
    quote_balance: Optional[float] = None
    latency_ms: Optional[int] = None


class TradingAccountRow(BaseModel):
    account_id: int
    label: str
    mode: str = Field("testnet", description="testnet·live")
    exchange: str = "binance"
    testnet_key_masked: Optional[str] = None
    live_key_masked: Optional[str] = None
    status: str = Field("disabled", description="disabled·enabled·invalid")
    auto_execute: bool = False
    symbol_allowlist: Optional[List[str]] = None
    symbol_blocklist: Optional[List[str]] = None
    notes: Optional[str] = None
    balance_snapshot: Optional[Dict[str, Any]] = None
    last_check_at: Optional[IsoDateTime] = None
    last_check_ok: Optional[bool] = None
    created_at: IsoDateTime
    updated_at: IsoDateTime


class AccountCreateRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=80)
    mode: str = Field("testnet", description="testnet·live")
    api_key: str = Field(..., min_length=8, max_length=128)
    api_secret: str = Field(..., min_length=8, max_length=128)
    notes: Optional[str] = None


class AccountUpdateRequest(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=80)
    auto_execute: Optional[bool] = None
    symbol_allowlist: Optional[List[str]] = None
    symbol_blocklist: Optional[List[str]] = None
    notes: Optional[str] = None


class CredentialsSlotRequest(BaseModel):
    """§14.2 — نقطة الاعتماد: خانة (testnet|live) + مفتاحان."""

    slot: str = Field(..., description="testnet·live")
    api_key: str = Field(..., min_length=8, max_length=128)
    api_secret: str = Field(..., min_length=8, max_length=128)


class ModeSwitchRequest(BaseModel):
    """بوابة C13 — التحويل إلى live يتطلب العبارة الحرفية."""

    mode: str = Field(..., description="testnet·live")
    confirm_phrase: Optional[str] = None


# ---------------------------------------------------------------------------
# المحفظة (§14.2)
# ---------------------------------------------------------------------------
class WalletBalance(BaseModel):
    asset: str
    free: float
    locked: float


class WalletOpenOrder(BaseModel):
    symbol: str
    order_id: int
    side: str
    type: str
    price: float
    orig_qty: float
    executed_qty: float
    status: str
    time: int


class WalletRecentTrade(BaseModel):
    id: int
    symbol: str
    order_id: int
    price: float
    qty: float
    quote_qty: float
    commission: float
    commission_asset: str
    time: int
    is_buyer: bool
    is_maker: bool


class WalletAccountInfo(BaseModel):
    account_type: str = "SPOT"
    can_trade: bool = False
    can_withdraw: bool = False
    permissions: List[str] = Field(default_factory=list)
    maker_commission: int = 0
    taker_commission: int = 0


class WalletFullSnapshot(BaseModel):
    account_id: int
    mode: str
    label: str
    snapshot_at: IsoDateTime
    account_info: WalletAccountInfo = Field(default_factory=WalletAccountInfo)
    balances: List[WalletBalance] = Field(default_factory=list)
    open_orders: List[WalletOpenOrder] = Field(default_factory=list)
    recent_trades: List[WalletRecentTrade] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# الأوامر (§13.4 · §13.6)
# ---------------------------------------------------------------------------
class RiskCheckItem(BaseModel):
    gate: str
    passed: bool
    limit: Optional[Any] = None
    actual: Optional[Any] = None
    reason: Optional[str] = None


class ExecOrderRow(BaseModel):
    id: int
    account_id: int
    account_label: Optional[str] = None
    source: str = Field(..., description="signal·manual")
    signal_id: Optional[str] = None
    symbol: str
    side: str
    type: str = Field("MARKET", description="MARKET·LIMIT")
    price: Optional[float] = None
    quote_amount: float
    quantity: Optional[float] = None
    filled_qty: Optional[float] = None
    avg_fill_price: Optional[float] = None
    status: str
    mode: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    risk_checks: Optional[List[Dict[str, Any]]] = None
    created_at: IsoDateTime
    submitted_at: Optional[IsoDateTime] = None
    updated_at: Optional[IsoDateTime] = None


class ManualOrderRequest(BaseModel):
    account_id: int
    symbol: str
    side: str = Field(..., description="BUY·SELL")
    type: str = Field("MARKET", description="MARKET·LIMIT")
    quote_amount: float = Field(..., gt=0)
    price: Optional[float] = Field(None, gt=0)
    quantity: Optional[float] = Field(
        None, gt=0,
        description="R70FIX4 — كمية صريحة (SELL من المركز؛ تتقدم على quote_amount)",
    )


class SignalExecuteRequest(BaseModel):
    account_id: int
    quote_amount: float = Field(..., gt=0)


# ---------------------------------------------------------------------------
# ✅ R70FIX5 — تحكم كامل بالحساب (إغلاق مركز/أصل · إلغاء بورصة)
# ---------------------------------------------------------------------------
class ClosePositionRequest(BaseModel):
    """إغلاق مركز (بيع كمية المركز MARKET) — نسبة جزئية اختيارية."""

    percent: float = Field(100.0, gt=0.0, le=100.0,
                           description="نسبة الإغلاق من كمية المركز (100 = كامل)")


class CloseAssetRequest(BaseModel):
    """تصريف أصل من المحفظة (BTC/SOL/...) إلى الأصل المقتبس (USDT)."""

    asset: str = Field(..., min_length=1, max_length=16,
                      description="الأصل (BTC·SOL·BNB ...)")
    percent: float = Field(100.0, gt=0.0, le=100.0,
                           description="نسبة التصريف من الرصيد الحر (100 = كامل)")


class CancelExchangeOrderRequest(BaseModel):
    """إلغاء أمر قائم على البورصة (بما فيها أوامر خارج النظام)."""

    symbol: Optional[str] = Field(None, min_length=1, max_length=32)
    order_id: Optional[int] = None
    all: bool = Field(False, description="إلغاء كل الأوامر القائمة (رمزاً إن رمز، أو الكل)")


# ---------------------------------------------------------------------------
# المراكز والصفقات (§13.5 · §14.3)
# ---------------------------------------------------------------------------
class ExecPositionRow(BaseModel):
    id: int
    account_id: int
    symbol: str
    strategy_key: Optional[str] = "rm1_v2"
    strategy_name: Optional[str] = None
    status: str = Field(..., description="open·closed")
    qty: Optional[float] = None
    avg_price: Optional[float] = None
    realized_pnl: Optional[float] = None
    mode: Optional[str] = None
    opened_at: IsoDateTime
    closed_at: Optional[IsoDateTime] = None


class ExecTradeRow(BaseModel):
    id: int
    account_id: int
    mode: Optional[str] = None
    binance_trade_id: Optional[int] = None
    order_id: Optional[int] = None
    position_id: Optional[int] = None
    strategy_key: Optional[str] = "rm1_v2"
    strategy_name: Optional[str] = None
    symbol: str
    side: str
    price: float
    qty: float
    quote_qty: Optional[float] = None
    commission: Optional[float] = None
    commission_asset: Optional[str] = None
    is_maker: Optional[bool] = None
    source: Optional[str] = None
    pnl: Optional[float] = None
    traded_at: Optional[int] = None
    created_at: IsoDateTime


class ExecEventRow(BaseModel):
    id: int
    ts: IsoDateTime
    account_id: Optional[int] = None
    order_id: Optional[int] = None
    signal_id: Optional[str] = None
    event_type: str
    payload: Optional[Dict[str, Any]] = None
    result: Optional[str] = None
    trace: Optional[str] = None


# ---------------------------------------------------------------------------
# الإشارات للتنفيذ (وضع التأكيد اليدوي §13.6)
# ---------------------------------------------------------------------------
class PendingSignalRow(BaseModel):
    signal_id: int
    symbol: str
    strategy: str
    timeframe: str
    type: str
    price: float
    signal_candle_time: int
    discovered_at: IsoDateTime
    age_minutes: int
    execution_state: str = Field(
        "available", description="executed·available·blocked"
    )
    blocked_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# المحرك والسلامة (§13.6)
# ---------------------------------------------------------------------------
class ExecHealth(BaseModel):
    ok: bool = True
    engine_running: bool = False
    accounts: Dict[str, int] = Field(default_factory=dict)
    watchdog: Dict[str, Any] = Field(default_factory=dict)
    kill_switch_active: bool = False
    last_binance_call_at: Optional[IsoDateTime] = None
    version: str = ""


class ExecStatus(BaseModel):
    orders_today: Dict[str, int] = Field(default_factory=dict)
    open_positions: int = 0
    binance_latency_ms: Optional[int] = None
    execution_mode: str = "manual_confirm"
    auto_enabled_accounts: int = 0
    kill_switch_active: bool = False


class ExecEngineActionRequest(BaseModel):
    action: str = Field(..., description="start·stop·restart·rearm")


class ExecRiskConfig(BaseModel):
    max_quote_per_order: float = 100.0
    max_open_positions: int = 10
    # ✅ R70FIX8 — سقف المراكز لكل رمز واحد (default 1 — مركز واحد لكل عملة)
    max_positions_per_symbol: int = 1
    daily_loss_limit_pct: float = 5.0


class ExecConfig(BaseModel):
    engine_enabled: bool = True
    execution_mode: str = "manual_confirm"
    quote_asset: str = "USDT"
    duplicate_protection: bool = True
    track_interval_seconds: int = 5
    risk: ExecRiskConfig = Field(default_factory=ExecRiskConfig)


# ---------------------------------------------------------------------------
# الإشعارات (§14.4)
# ---------------------------------------------------------------------------
class NotificationRow(BaseModel):
    id: int
    ts: IsoDateTime
    engine: str
    category: str
    severity: str = Field(..., description="info·success·warning·critical")
    title: str
    body: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    read: bool = False
    read_at: Optional[IsoDateTime] = None


class NotificationsFeed(BaseModel):
    rows: List[NotificationRow] = Field(default_factory=list)
    unread_count: int = 0


class NotificationsConfig(BaseModel):
    sounds_enabled: bool = True
    muted_categories: List[str] = Field(default_factory=list)
    muted_severities: List[str] = Field(default_factory=list)


class NotificationsConfigUpdateRequest(BaseModel):
    sounds_enabled: Optional[bool] = None
    muted_categories: Optional[List[str]] = None
    muted_severities: Optional[List[str]] = None


class NotificationsReadRequest(BaseModel):
    ids: Any = Field(..., description="مصفوفة أرقام أو \"all\"")


# ---------------------------------------------------------------------------
# حزمة الشارت المركزية (§14.5)
# ---------------------------------------------------------------------------
class ChartCandle(BaseModel):
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class ZigzagPivot(BaseModel):
    time: int
    price: float
    type: str = Field(..., description="high·low")
    confirmed: bool = True


class FiboLevel(BaseModel):
    ratio: float
    price: float


class FiboSwing(BaseModel):
    frm: int = Field(..., alias="from")
    to: int

    model_config = {"populate_by_name": True}


class FiboBundle(BaseModel):
    levels: List[FiboLevel] = Field(default_factory=list)
    swing: Optional[FiboSwing] = None


class EmaLayer(BaseModel):
    period: int
    values: List[float] = Field(default_factory=list)


class SignalMark(BaseModel):
    signal_id: int
    signal_candle_time: int
    type: str
    state: str
    price: float
    strategy: str


class TradeMark(BaseModel):
    order_id: int
    side: str
    price: float
    qty: Optional[float] = None
    time: int
    pnl: Optional[float] = None


class ChartMeta(BaseModel):
    symbol: str
    tf: str
    frm: int = Field(..., alias="from")
    to: int
    ema_periods: List[int] = Field(default_factory=list)
    zigzag_length: int = 226
    strategy: Optional[str] = None
    account_id: Optional[int] = None
    snapshot_at: IsoDateTime

    model_config = {"populate_by_name": True}


class ChartBundle(BaseModel):
    candles: List[ChartCandle] = Field(default_factory=list)
    zigzag: List[ZigzagPivot] = Field(default_factory=list)
    fibo: FiboBundle = Field(default_factory=FiboBundle)
    ema: List[EmaLayer] = Field(default_factory=list)
    strategy_indicators: Dict[str, Any] = Field(default_factory=dict)
    signal_marks: List[SignalMark] = Field(default_factory=list)
    trade_marks: List[TradeMark] = Field(default_factory=list)
    meta: ChartMeta


__all__ = [
    "TradingAccountRow", "AccountCreateRequest", "AccountUpdateRequest",
    "CredentialsSlotRequest", "ModeSwitchRequest", "WalletFullSnapshot",
    "ExecOrderRow", "ManualOrderRequest", "SignalExecuteRequest",
    "ExecPositionRow", "ExecTradeRow", "ExecEventRow", "PendingSignalRow",
    "ExecHealth", "ExecStatus", "ExecEngineActionRequest", "ExecConfig",
    "NotificationRow", "NotificationsFeed", "NotificationsConfig",
    "NotificationsConfigUpdateRequest", "NotificationsReadRequest",
    "ChartBundle",
    # R70FIX5 — تحكم كامل بالحساب
    "ClosePositionRequest", "CloseAssetRequest", "CancelExchangeOrderRequest",
]
