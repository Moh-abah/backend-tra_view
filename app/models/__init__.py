# app/models/__init__.py
from app.models.user import User
from app.models.strategy import Strategy
from app.models.backtest_run import BacktestRun
# ✅ R70FIX6 — تسجيل جدول سجل العمليات في البيانات الوصفية عند الإقلاع:
# كان يُستورد كسولاً داخل task_registry فقط ⇒ على قاعدة جديدة يبقى الجدول
# غير منشأ (no such table: backtest_tasks) ويكسر مسار الباك-تست كله.
from app.models.backtest_task import BacktestTask, TaskIdCounter
from app.models.signal import Signal

__all__ = ["User", "Strategy", "BacktestRun", "BacktestTask", "TaskIdCounter", "Signal"]

# ✅ R70 — جداول المحركات الجديدة (إضافات نقية — لا تمس أي جدول قائم)
from app.models.eval_models import (  # noqa: E402
    EvalResult,
    EvalRun,
    EvalRunHeartbeat,
    StrategyBinding,
    StrategyBindingCoin,
)
from app.models.radar_models import (  # noqa: E402
    RadarBlacklist,
    RadarBlacklistAudit,
    RadarCandleCache,
    RadarCoinState,
    RadarHotLog,
    RadarSettings,
    RadarShadowLog,
    RadarSignal,
)
from app.models.store_models import (  # noqa: E402
    Candle,
    MarketSymbol,
    StoreResyncLog,
    StoreStitchRejected,
)
from app.models.exec_models import (  # noqa: E402
    ExecEvent,
    ExecOrder,
    ExecPosition,
    ExecSettings,
    ExecTrade,
    NotificationConfig,
    SystemNotification,
    TradingAccount,
)

# ✅ R72 — جداول ماسح السيولة الخام (إضافة نقية — لا تمس أي جدول قائم)
from app.models.liquidity_models import (  # noqa: E402
    LiquidityRadarEvent,
    LiquidityRadarSettings,
)

__all__ += [
    "EvalRun", "EvalResult", "EvalRunHeartbeat",
    "StrategyBinding", "StrategyBindingCoin",
    "RadarBlacklist", "RadarBlacklistAudit", "RadarSettings", "RadarCoinState",
    "RadarHotLog", "RadarSignal", "RadarShadowLog",
    "MarketSymbol", "Candle", "StoreResyncLog", "StoreStitchRejected",
    "TradingAccount", "ExecSettings", "ExecOrder", "ExecPosition",
    "ExecEvent", "ExecTrade", "SystemNotification", "NotificationConfig",
    "LiquidityRadarEvent", "LiquidityRadarSettings",
]
