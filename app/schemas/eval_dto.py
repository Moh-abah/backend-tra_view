# app/schemas/eval_dto.py
"""✅ R70 — أسكيمات محرك التقييم (EVAL) — D01–D11 + نماذج الطلبات (§10.4).

أسماء الحقول حرفية من الوثيقة — بلا إعادة تسمية. كل نموذج يظهر في
openapi.json آلياً عبر response_model (عقد §12.3).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.schemas.r70_common import IsoDateTime


# ---------------------------------------------------------------------------
# D01 · ProgressInfo — التقدم الحي (إلزامي العرض §3.2/§3.5)
# ---------------------------------------------------------------------------
class FetchProgress(BaseModel):
    """أثناء acquiring فقط."""

    active_engine: Optional[str] = None
    chunks_in_flight: int = 0
    store_hit_pct: Optional[float] = None


class ProgressInfo(BaseModel):
    phase: str = Field(
        ..., description="preparing·acquiring·evaluating·scoring"
    )
    total: int = 0
    done: int = 0
    failed: int = 0
    excluded: int = 0
    current_wave: Optional[int] = None
    current_symbol: Optional[str] = None
    eta_seconds: Optional[int] = None
    workers_busy: int = 0
    fetch: Optional[FetchProgress] = None


class RunCounts(BaseModel):
    total: int = 0
    done: int = 0
    failed: int = 0
    excluded: int = 0


# ---------------------------------------------------------------------------
# D02 · RunSummary — صف قائمة التشغيلات
# ---------------------------------------------------------------------------
class RunSummary(BaseModel):
    run_id: int
    source_type: str = Field(..., description="backtest_task·strategy_saved·json")
    source_task_id: Optional[int] = None
    source_backtest_id: Optional[str] = None
    strategy_name: Optional[str] = None
    quote_asset: str = "USDT"
    date_from: str
    date_to: str
    workers: int = 4
    compute_mode: str = "auto"
    engine_core_version: str = ""
    state: str = "created"
    progress: Optional[ProgressInfo] = None
    counts: RunCounts = Field(default_factory=RunCounts)
    created_at: IsoDateTime
    started_at: Optional[IsoDateTime] = None
    finished_at: Optional[IsoDateTime] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# D03 · EvalResultRow — صف النتيجة الكاملة (كل شيء على مستوى العملة §3.7)
# ---------------------------------------------------------------------------
class EvalResultRow(BaseModel):
    # الهوية والنافذة
    symbol: str
    status: str = Field(..., description="done·failed·excluded")
    excluded_reason: Optional[str] = None
    error: Optional[str] = None
    listing_date: Optional[str] = None
    effective_start: Optional[str] = None
    effective_end: Optional[str] = None
    window_days: Optional[int] = None
    flags: Optional[List[str]] = None
    candles_count: Optional[int] = None
    data_source: Optional[str] = None
    data_gaps: Optional[List[List[int]]] = None
    # رأس المال والعائد
    initial_capital: Optional[float] = None
    final_capital: Optional[float] = None
    total_pnl: Optional[float] = None
    total_pnl_pct: Optional[float] = None
    gross_profit: Optional[float] = None
    gross_loss: Optional[float] = None
    # الصفقات
    total_trades: Optional[int] = None
    winning_trades: Optional[int] = None
    losing_trades: Optional[int] = None
    win_rate_pct: Optional[float] = None
    loss_rate_pct: Optional[float] = None
    # جودة الأداء
    profit_factor: Optional[float] = None
    expectancy: Optional[float] = None
    avg_trade_pnl: Optional[float] = None
    best_trade: Optional[float] = None
    worst_trade: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    max_drawdown_abs: Optional[float] = None
    sharpe: Optional[float] = None
    sortino: Optional[float] = None
    calmar: Optional[float] = None
    # الزمن والتشغيل
    duration_ms: Optional[int] = None
    evaluated_at: Optional[IsoDateTime] = None
    verdict: Optional[str] = None
    verdict_reason: Optional[str] = None
    selected: bool = False


# ---------------------------------------------------------------------------
# D04 · CoinDetail — تفصيل عملة واحدة
# ---------------------------------------------------------------------------
class ReferenceComparisonField(BaseModel):
    field: str
    eval_value: Optional[float] = None
    backtest_value: Optional[float] = None
    match: bool = False


class ReferenceComparison(BaseModel):
    source_task_id: Optional[int] = None
    available: bool = False
    fields: List[ReferenceComparisonField] = Field(default_factory=list)


class CoinDetail(EvalResultRow):
    reference_comparison: Optional[ReferenceComparison] = None


# ---------------------------------------------------------------------------
# D05/D06 · الربط (الجسر C4)
# ---------------------------------------------------------------------------
class BindingHeader(BaseModel):
    binding_id: int
    strategy_name: str
    config_snapshot: Dict[str, Any]
    source_run_id: int
    quote_asset: str = "USDT"
    active: bool = False
    notes: Optional[str] = None
    coins_count: int = 0
    created_at: IsoDateTime
    activated_at: Optional[IsoDateTime] = None
    deactivated_at: Optional[IsoDateTime] = None
    deleted_at: Optional[IsoDateTime] = None


class BindingMetricsSnapshot(BaseModel):
    total_pnl_pct: Optional[float] = None
    win_rate_pct: Optional[float] = None
    total_pnl: Optional[float] = None
    profit_factor: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    total_trades: Optional[int] = None


class BindingCoin(BaseModel):
    symbol: str
    active: bool = True
    bound_at: IsoDateTime
    metrics_snapshot: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# D07 · WorkerStatus
# ---------------------------------------------------------------------------
class WorkerStatus(BaseModel):
    worker_id: int
    state: str = Field(..., description="idle·busy·starting")
    current_symbol: Optional[str] = None
    memory_mb: Optional[float] = None
    tasks_done: int = 0


# ---------------------------------------------------------------------------
# D08 · SourceEngineStatus — محرك جلب (§3.12.ب)
# ---------------------------------------------------------------------------
class SourceBudget(BaseModel):
    used_weight: int = 0
    limit_weight: int = 0
    window_seconds: int = 60


class SourceEngineStatus(BaseModel):
    name: str
    enabled: bool = True
    state: str = "healthy"
    priority: int = 1
    budget: SourceBudget = Field(default_factory=SourceBudget)
    last_418_at: Optional[IsoDateTime] = None
    coins_assigned: Optional[int] = None


# ---------------------------------------------------------------------------
# D09 · StoreCoverage — تغطية متجر الشموع (§3.12.ج)
# ---------------------------------------------------------------------------
class StoreSeries(BaseModel):
    symbol: str
    timeframe: str
    source: str
    first_open_time: int
    last_open_time: int
    candle_count: int
    internal_gaps: int = 0
    gap_ranges: Optional[List[List[int]]] = None
    coverage_status: str = "full"


class LastResync(BaseModel):
    ts: IsoDateTime
    scope: str
    reason: str
    by: str


class StoreCoverage(BaseModel):
    series_count: int = 0
    total_candles: int = 0
    size_bytes: int = 0
    last_resync: Optional[LastResync] = None
    series: List[StoreSeries] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# D10 · GoldenVerifyReport — التحقق الذهبي (P1 · الملحق ب)
# ---------------------------------------------------------------------------
class GoldenField(BaseModel):
    field: str
    expected: float
    actual: Optional[float] = None
    match: bool = False


class GoldenVerifyReport(BaseModel):
    run_id: int
    symbol: str
    matched: bool = False
    engine_core_version: str = ""
    series_source: str = ""
    store_only: bool = False
    fields: List[GoldenField] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# D11 · ExcludedRow — مستبعد بشفافية (§3.1)
# ---------------------------------------------------------------------------
class ExcludedRow(BaseModel):
    symbol: str
    reason: str
    detail: Optional[str] = None


# ---------------------------------------------------------------------------
# نماذج الطلبات (E01–E37)
# ---------------------------------------------------------------------------
class EvalSourceSpec(BaseModel):
    type: str = Field(..., description="task_id·saved_strategy·json")
    task_id: Optional[int] = None
    saved_strategy_id: Optional[str] = None
    json: Optional[Dict[str, Any]] = None


class CreateEvalRunRequest(BaseModel):
    source: EvalSourceSpec
    quote_asset: str = Field("USDT", description="USDT·USDC")
    date_from: Optional[str] = Field(None, description="YYYY-MM-DD — بيد المالك")
    date_to: Optional[str] = Field(None, description="YYYY-MM-DD — بيد المالك")
    workers: Optional[int] = Field(None, ge=1)
    compute: Optional[str] = Field(None, description="auto·cpu·gpu")


class SelectionUpdateItem(BaseModel):
    symbol: str
    selected: bool


class SelectionUpdateRequest(BaseModel):
    updates: List[SelectionUpdateItem]


class SelectionRuleCondition(BaseModel):
    column: str
    op: str = Field(..., description="eq·gte·lte·between")
    value: Any


class SelectionRuleSpec(BaseModel):
    logic: str = Field("and", description="and·or")
    conditions: List[SelectionRuleCondition]


class SelectionRuleRequest(BaseModel):
    rule: SelectionRuleSpec
    apply: str = Field(..., description="preview·commit")


class CreateBindingRequest(BaseModel):
    run_id: int
    strategy_name: Optional[str] = None
    symbols: List[str]
    notes: Optional[str] = None
    activate_now: bool = False


class UpdateBindingRequest(BaseModel):
    add_symbols: Optional[List[str]] = None
    remove_symbols: Optional[List[str]] = None
    notes: Optional[str] = None


class WorkersUpdateRequest(BaseModel):
    workers: int = Field(..., ge=1)


class ComputeUpdateRequest(BaseModel):
    mode: str = Field(..., description="auto·cpu·gpu")


class SourcesUpdateRequest(BaseModel):
    order: Optional[List[str]] = None
    enabled: Optional[Dict[str, bool]] = None


class StoreResyncRequest(BaseModel):
    scope: str = Field(..., description="series·range·all")
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    reason: str = Field(..., description="سبب الأمر — إلزامي، يُسجَّل في التدقيق")
    target_source: Optional[str] = Field(
        None, description="إعادة ربط كاملة للمصدر (S4) — مع scope=series فقط"
    )


# الأعمدة المسموح فرزها/فلترتها في نتائج التشغيلة (D03 حرفياً)
EVAL_RESULT_SORTABLE_COLUMNS = {
    "symbol", "status", "excluded_reason", "listing_date", "effective_start",
    "effective_end", "window_days", "candles_count", "data_source",
    "initial_capital", "final_capital", "total_pnl", "total_pnl_pct",
    "gross_profit", "gross_loss", "total_trades", "winning_trades",
    "losing_trades", "win_rate_pct", "loss_rate_pct", "profit_factor",
    "expectancy", "avg_trade_pnl", "best_trade", "worst_trade",
    "max_drawdown_pct", "max_drawdown_abs", "sharpe", "sortino", "calmar",
    "duration_ms", "evaluated_at", "selected",
}

EVAL_RUNS_SORTABLE_COLUMNS = {
    "run_id", "source_type", "strategy_name", "quote_asset", "date_from",
    "date_to", "workers", "compute_mode", "state", "created_at", "started_at",
    "finished_at",
}
