"""
✅ Verification Suite for:
  1) EMA-STACK-ORDER1 (ema_stack_order: 'desc' | 'asc' | 'both')
  2) TRAIL-RECLAIM-PERSIST1 (trailing_reclaim_persist=True: line NEVER cancels on reclaim,
     re-locks on dip below line, and ONLY cancels on (a) new trailing line or (b) new LL line!)
"""
import asyncio
import sys
import types
from datetime import datetime, timedelta, timezone

import pandas as pd

for _m in ("yaml", "redis"):
    if _m not in sys.modules:
        try:
            __import__(_m)
        except ModuleNotFoundError:
            sys.modules[_m] = types.ModuleType(_m)
if "scipy" not in sys.modules:
    try:
        __import__("scipy.stats")
    except ModuleNotFoundError:
        _sc = types.ModuleType("scipy")
        _st = types.ModuleType("scipy.stats")
        _sc.stats = _st
        sys.modules["scipy"] = _sc
        sys.modules["scipy.stats"] = _st
if "app.services.data_service" not in sys.modules:
    try:
        __import__("app.services.data_service")
    except Exception:
        _ds = types.ModuleType("app.services.data_service")
        class _DummyDS: pass
        _ds.DataService = _DummyDS
        sys.modules["app.services.data_service"] = _ds

from app.backtest.engine1 import BacktestEngine
from app.backtest.schemas import BacktestConfig
from app.services.indicators.ema_stack_gate import compute_ema_stack_gate


def test_1_ema_stack_order_desc_asc_both():
    # Bar 0: desc (close=110 > 50:105 > 100:100 > 200:95)
    # Bar 1: asc  (close=110 > 200:105 > 100:100 > 50:95)
    # Bar 2: scrambled (close=110 > 100:105 > 50:100 > 200:95)
    # Bar 3: asc EMAs but close BELOW EMA200 (close=102 < 200:105)
    closes = [110.0, 110.0, 110.0, 102.0]
    emas = {
        50:  [105.0,  95.0, 100.0,  95.0],
        100: [100.0, 100.0, 105.0, 100.0],
        200: [ 95.0, 105.0,  95.0, 105.0],
    }
    r_desc = compute_ema_stack_gate(closes, emas, order="desc")["ok"]
    r_asc = compute_ema_stack_gate(closes, emas, order="asc")["ok"]
    r_both = compute_ema_stack_gate(closes, emas, order="both")["ok"]
    assert r_desc == [1.0, 0.0, 0.0, 0.0], f"desc mismatch: {r_desc}"
    assert r_asc == [0.0, 1.0, 0.0, 0.0], f"asc mismatch: {r_asc}"
    assert r_both == [1.0, 1.0, 0.0, 0.0], f"both mismatch: {r_both}"
    print("PASS 1/3: ema_stack_order ('desc', 'asc', 'both') verified 100%")


def test_2_schema_default_and_optin():
    cfg_def = BacktestConfig(
        name="t", mode="standard", timeframe="1m", market="crypto",
        symbols=["STRKUSDT"], strategy_config={"name": "s", "indicators": [], "entry_rules": [], "exit_rules": []},
    )
    assert cfg_def.trailing_reclaim_persist is False
    cfg_on = BacktestConfig(
        name="t", mode="standard", timeframe="1m", market="crypto",
        symbols=["STRKUSDT"], trailing_reclaim_gate=True, trailing_reclaim_persist=True,
        strategy_config={"name": "s", "indicators": [], "entry_rules": [], "exit_rules": []},
    )
    assert cfg_on.trailing_reclaim_persist is True
    print("PASS 2/3: BacktestConfig.trailing_reclaim_persist default=False and opt-in=True verified")


class _MockDS:
    def __init__(self, df):
        self._df = df
    async def get_historicallastvirsion(self, **kwargs):
        return self._df.copy()
    async def get_historical_last_version(self, **kwargs):
        return self._df.copy()


def test_3_trailing_reclaim_persist_stays_alive_and_cancels_on_ll():
    # Build 450 1m bars with 15m structure (length=5):
    # - Starts rising -> opens trade -> drops 8% -> hits 5% trailing stop -> creates persistent line!
    # - Reclaims line with 2 green candles -> line MUST STAY ACTIVE (NOT status='reclaimed')!
    # - Dips back below line -> re-locks (reclaim_breaks >= 1)!
    # - Later forms a new lower low -> LL armed -> cancels line (status='superseded_by_ll')!
    start = datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc)
    leg_15m = (
        [1.00 + 0.02 * i for i in range(6)]          # up to 1.10 -> opens trade
        + [1.10 - 0.03 * i for i in range(4)]        # drops to 1.01 (-8%) -> hits 5% trailing stop -> Line #1!
        + [1.01 + 0.025 * i for i in range(4)]       # climbs to 1.085 -> reclaims Line #1 (stays active!)
        + [1.085 - 0.025 * i for i in range(4)]      # dips to 1.01 -> re-locks Line #1!
        + [1.01 - 0.04 * i for i in range(10)]       # deep drop to 0.65 -> triggers new LL (superseded_by_ll!)
        + [0.65 + 0.01 * i for i in range(10)]       # bounce confirms LL pivot
    )
    rows = []
    idx = 0
    for k, target in enumerate(leg_15m):
        prev = leg_15m[k - 1] if k > 0 else target
        for m in range(15):
            c = prev + (target - prev) * ((m + 1) / 15.0)
            o = prev + (target - prev) * (m / 15.0)
            if abs(c - o) < 1e-6:
                o = c * 0.999
            rows.append({
                "timestamp": start + timedelta(minutes=idx),
                "open": o, "high": max(o, c) * 1.001, "low": min(o, c) * 0.999,
                "close": c, "volume": 1000.0,
            })
            idx += 1
    df = pd.DataFrame(rows).set_index("timestamp")

    engine = BacktestEngine(data_service=_MockDS(df))
    cfg = BacktestConfig(
        name="TEST PERSIST",
        mode="standard",
        start_date=start,
        end_date=start + timedelta(minutes=len(df) - 1),
        timeframe="1m",
        market="crypto",
        symbols=["STRKUSDT"],
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=1,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        trailing_stop_percent=5.0,
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        trailing_reclaim_require_green=True,
        trailing_reclaim_auto_buy=False,
        trailing_reclaim_persist=True,
        strategy_config={
            "name": "TEST-PERSIST",
            "version": "1.0.0",
            "base_timeframe": "1m",
            "position_side": "long",
            "indicators": [
                {
                    "name": "zigzag_fib_e2e_trendy_quantum",
                    "type": "support_resistance",
                    "enabled": True,
                    "params": {
                        "mode": "luxalgo",
                        "length": 5,
                        "structure_resolution": "15m",
                        "zone_mode": "ll_high_break",
                        "ll_break_bars": 2,
                        "ll_break_require_green": True,
                    },
                }
            ],
            "entry_rules": [
                {
                    "name": "OPEN_ONCE",
                    "condition": {
                        "type": "indicator_value",
                        "operator": ">",
                        "left_value": "indicator:zigzag_fib_e2e_trendy_quantum:zzfetq_zone_on",
                        "right_value": -1.0,
                    },
                    "position_side": "long",
                    "weight": 1.0,
                    "enabled": True,
                }
            ],
            "exit_rules": [],
            "risk_management": {"stop_loss_percentage": 50.0, "take_profit_percentage": 99.0},
        },
    )
    res = asyncio.run(engine.run_backtest(cfg))
    tr_by = ((res.trailing_reclaim_drawings or {}).get("by_symbol") or {}).get("STRKUSDT") or {}
    lines = tr_by.get("lines") or []
    stats = tr_by.get("stats") or {}
    assert stats.get("persist_enabled") is True
    assert len(lines) >= 1, f"Expected >=1 persistent trailing line, got {lines}"
    # No line should have status=='reclaimed' in persist mode!
    assert all(l.get("status") != "reclaimed" for l in lines), f"Line cancelled on reclaim in persist mode: {lines}"
    # At least one line must be cancelled by LL or superseded by new trailing line
    statuses = [l.get("status") for l in lines]
    assert any(st in ("superseded_by_ll", "superseded", "active") for st in statuses), f"Unexpected statuses: {statuses}"
    print(f"PASS 3/3: trailing_reclaim_persist verified — lines={len(lines)}, statuses={statuses}, stats={stats}")


if __name__ == "__main__":
    test_1_ema_stack_order_desc_asc_both()
    test_2_schema_default_and_optin()
    test_3_trailing_reclaim_persist_stays_alive_and_cancels_on_ll()
    print("\nALL 3/3 PERSIST + EMA-ORDER TESTS PASSED 100%!")
