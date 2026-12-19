# app/schemas/radar_dto.py
"""✅ R70 — أسكيمات محرك الماسح (RADAR) — D12–D23 + نماذج الطلبات (§10.5)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.schemas.r70_common import IsoDateTime


# ---------------------------------------------------------------------------
# D12 · RadarHealth
# ---------------------------------------------------------------------------
class WatchdogInfo(BaseModel):
    alive: bool = True
    revives: int = 0
    last_beat_at: Optional[IsoDateTime] = None


class EngineInfo(BaseModel):
    running: bool = False
    uptime_seconds: int = 0
    watchdog: WatchdogInfo = Field(default_factory=WatchdogInfo)


class BroadcastInfo(BaseModel):
    mode: str = "rest"
    last_frame_age_ms: Optional[int] = None
    symbols: int = 0


class BudgetInfo(BaseModel):
    used_weight: int = 0
    limit_weight: int = 0
    window_seconds: int = 60


class RadarHealth(BaseModel):
    engine: EngineInfo = Field(default_factory=EngineInfo)
    broadcast: BroadcastInfo = Field(default_factory=BroadcastInfo)
    budget: BudgetInfo = Field(default_factory=BudgetInfo)
    version: str = ""


# ---------------------------------------------------------------------------
# D13 · RadarStatus
# ---------------------------------------------------------------------------
class RadarCounts(BaseModel):
    cold: int = 0
    hot: int = 0
    live_signals: int = 0
    bound_coins: int = 0
    adopted_coins: int = 0


class RadarIntervals(BaseModel):
    cold_minutes: int = 60
    hot_minutes: int = 5


class ScannerInfo(BaseModel):
    source: str = "binding"
    scope: str = "bound_and_hot"
    manual_strategy_id: Optional[str] = None


class StalenessInfo(BaseModel):
    broadcast_age_ms: Optional[int] = None
    level: str = "fresh"


class RadarStatus(BaseModel):
    counts: RadarCounts = Field(default_factory=RadarCounts)
    last_cold_cycle_at: Optional[IsoDateTime] = None
    last_hot_scan_at: Optional[IsoDateTime] = None
    intervals: RadarIntervals = Field(default_factory=RadarIntervals)
    scanner: ScannerInfo = Field(default_factory=ScannerInfo)
    quote_asset: str = "USDT"
    staleness: StalenessInfo = Field(default_factory=StalenessInfo)


# ---------------------------------------------------------------------------
# D14/D15 · ColdRow / HotRow
# ---------------------------------------------------------------------------
class Gate1Info(BaseModel):
    passed: bool = False
    checked_at: Optional[IsoDateTime] = None
    last_high: Optional[float] = None
    prev_high: Optional[float] = None
    last_low: Optional[float] = None
    prev_low: Optional[float] = None


class EmaValue(BaseModel):
    period: int
    value: float


class Gate2Info(BaseModel):
    passed: bool = False
    checked_at: Optional[IsoDateTime] = None
    ema_values: Optional[List[EmaValue]] = None


class ColdRow(BaseModel):
    symbol: str
    bound: bool = False
    gate1: Gate1Info = Field(default_factory=Gate1Info)
    gate2: Gate2Info = Field(default_factory=Gate2Info)
    last_cold_check_at: Optional[IsoDateTime] = None
    # ✅ RADAR-RM1-2545 — عقد الواجهة §5
    radar_profile: Optional[str] = None
    gates_detail: Optional[Dict[str, Any]] = None
    trailing_reclaim_state: Optional[Dict[str, Any]] = None


class LiveSignal(BaseModel):
    symbol: str
    strategy: str
    timeframe: str
    type: str
    price: float
    state: str = "live"
    signal_candle_time: int
    discovered_at: IsoDateTime
    age_minutes: int = 0
    payload: Dict[str, Any] = Field(default_factory=dict)
    # ✅ RADAR-RM1-2545 — لقطة الإشارة + عقد إدارة الصفقة (عقد الواجهة §5)
    signal_snapshot: Optional[Dict[str, Any]] = None
    risk_profile: Optional[Dict[str, Any]] = None


class HotRow(ColdRow):
    entered_hot_at: IsoDateTime
    last_hot_scan_at: Optional[IsoDateTime] = None
    last_signal: Optional[LiveSignal] = None


# ---------------------------------------------------------------------------
# D17 · SignalRecord
# ---------------------------------------------------------------------------
class SignalRecord(BaseModel):
    signal_id: int
    symbol: str
    strategy: str
    timeframe: str
    signal_candle_time: int
    type: str
    price: float
    state: str = Field(..., description="live·invalidated·superseded")
    payload: Dict[str, Any] = Field(default_factory=dict)
    # ✅ RADAR-RM1-2545 — لقطة الإشارة + عقد إدارة الصفقة (عقد الواجهة §5)
    signal_snapshot: Optional[Dict[str, Any]] = None
    risk_profile: Optional[Dict[str, Any]] = None
    first_seen_at: IsoDateTime
    last_evaluated_at: IsoDateTime


# ---------------------------------------------------------------------------
# D18 · CandlesChunk
# ---------------------------------------------------------------------------
class CandleItem(BaseModel):
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class CandlesChunk(BaseModel):
    symbol: str
    timeframe: str
    candles: List[CandleItem] = Field(default_factory=list)
    count: int = 0
    staleness_ms: Optional[int] = None


# ---------------------------------------------------------------------------
# D19/D20 · HotLogRow / ShadowRow
# ---------------------------------------------------------------------------
class GatesSnapshot(BaseModel):
    gate1: bool = False
    gate2: bool = False


class HotLogRow(BaseModel):
    ts: IsoDateTime
    symbol: str
    event: str = Field(..., description="entered_hot·exited_hot")
    reason: str
    gates_snapshot: GatesSnapshot = Field(default_factory=GatesSnapshot)


class ShadowRow(BaseModel):
    ts: IsoDateTime
    symbol: str
    gate: str
    reason: str
    payload: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# D21/D22 · BlacklistEntry / BlacklistAuditRow
# ---------------------------------------------------------------------------
class BlacklistEntry(BaseModel):
    symbol: str
    category: str
    reason: str
    source: str = "owner-ui"
    active: bool = True
    added_at: IsoDateTime
    updated_by: str = "owner"


class BlacklistAuditRow(BaseModel):
    ts: IsoDateTime
    action: str
    symbol: Optional[str] = None
    by: str = "owner"
    reason: Optional[str] = None
    detail: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# D23 · RadarBindingRow
# ---------------------------------------------------------------------------
class RadarBindingCoin(BaseModel):
    symbol: str
    active: bool = True
    metrics_snapshot: Dict[str, Any] = Field(default_factory=dict)


class RadarBindingRow(BaseModel):
    binding_id: int
    strategy_name: str
    active: bool = False
    coins: List[RadarBindingCoin] = Field(default_factory=list)
    source_run_id: int = 0
    last_synced_at: IsoDateTime


# ---------------------------------------------------------------------------
# نماذج الطلبات (R01–R34)
# ---------------------------------------------------------------------------
class EngineActionRequest(BaseModel):
    action: str = Field(..., description="start·stop·restart")


class IntervalsUpdateRequest(BaseModel):
    cold_interval_minutes: Optional[int] = Field(None, ge=5, le=1440)
    hot_scan_interval_minutes: Optional[int] = Field(None, ge=1, le=60)


class Gate1Config(BaseModel):
    timeframe: str = "15m"
    zigzag_length: int = 226
    zigzag_depth: Optional[float] = None
    zigzag_confirm: Optional[int] = None
    tolerance_pct: Optional[float] = None


class Gate1LastEval(BaseModel):
    checked_coins: int = 0
    passed: int = 0


class Gate1Response(BaseModel):
    config: Gate1Config
    last_eval: Gate1LastEval = Field(default_factory=Gate1LastEval)


class Gate2Config(BaseModel):
    htf_timeframe: str = "60m"
    ema_periods: List[int] = Field(default_factory=lambda: [50, 100, 200, 350, 500])
    ordering: str = "strict_full"
    min_seats: Optional[int] = None


class Gate2LastEval(BaseModel):
    checked_coins: int = 0
    passed: int = 0


class Gate2Response(BaseModel):
    config: Gate2Config
    last_eval: Gate2LastEval = Field(default_factory=Gate2LastEval)


class QuoteAssetUpdateRequest(BaseModel):
    quote_asset: str = Field(..., description="USDT·USDC")


class ScannerModeUpdateRequest(BaseModel):
    source: Optional[str] = None
    manual_strategy_id: Optional[str] = None
    scope: Optional[str] = None


class BlacklistAddRequest(BaseModel):
    symbol: str
    category: str
    reason: str
    source: str = "owner-ui"


class BlacklistUpdateRequest(BaseModel):
    category: Optional[str] = None
    reason: Optional[str] = None
    active: Optional[bool] = None


class BlacklistImportEntry(BaseModel):
    symbol: str
    category: str
    reason: str
    source: str = "import"
    active: bool = True


class BlacklistImportRequest(BaseModel):
    entries: List[BlacklistImportEntry]
    mode: str = Field("merge", description="merge·replace")


# ✅ RADAR-RM1-2545 — طلبات الوضع الجديد
class RadarProfileUpdateRequest(BaseModel):
    radar_profile: str = Field(..., description="rm1_2545 · legacy_hh_hl_ema")


class TrailingReclaimRequest(BaseModel):
    """تفعيل/فك/مسح بوابة التريلينق على عملة نشطة (TRAIL-RECLAIM-PERSIST1)."""
    action: str = Field(..., description="lock · unlock · clear")
    ref_price: Optional[float] = Field(
        None, description="سعر الخروج التريلينقي (مرجع القفل) — إلزامي مع lock")
    line_id: Optional[str] = Field(None, description="معرّف خط التريلينق الجديد")
    exit_at: Optional[IsoDateTime] = Field(None, description="لحظة الخروج التريلينقي")


# الأعمدة القابلة للفرز/الفلترة (D14/D15/D17/D21 حرفياً)
RADAR_COLD_SORTABLE = {
    "symbol", "bound", "last_cold_check_at", "entered_hot_at",
}
RADAR_HOT_SORTABLE = RADAR_COLD_SORTABLE | {"entered_hot_at", "last_hot_scan_at"}
RADAR_SIGNALS_SORTABLE = {
    "signal_id", "symbol", "strategy", "timeframe", "signal_candle_time",
    "state", "first_seen_at", "price",
}
BLACKLIST_SORTABLE = {"symbol", "category", "active", "source", "added_at"}
