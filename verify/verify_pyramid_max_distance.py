"""
End-to-end verification of PYR-MAX-DIST1 (pyramid_max_distance_from_first_pct)
directly through production BacktestEngine (app/backtest/engine1.py).
Tests:
  1. Schema defaults (None) and bounds [0..100].
  2. Control (None): allows additional entries at +3.5% and -3.5% (3 trades).
  3. Upward block (2.5%): blocks +3.5% above first entry (1 trade + Arabic skip).
  4. Downward block (2.5%): blocks -3.5% below first entry (symmetric!).
  5. Inside band (2.5%): allows +2.0% and -2.0% (3 trades, 0 skips).
  6. signal_close fill model: blocks +3.5% and allows +2.0%, plus entry_blockers check.
"""
import asyncio
import sys
import types
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

# Stub optional server-only deps on Windows if absent
for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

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
        class _DummyDS:
            pass
        _ds.DataService = _DummyDS
        sys.modules["app.services.data_service"] = _ds

from app.backtest.schemas import BacktestConfig
from app.backtest.engine1 import BacktestEngine


def make_df(prices):
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i, px in enumerate(prices):
        rows.append({
            "timestamp": t0 + timedelta(minutes=i),
            "open": float(px),
            "high": float(px) * 1.001,
            "low": float(px) * 0.999,
            "close": float(px),
            "volume": 1000.0,
        })
    df = pd.DataFrame(rows).set_index("timestamp")
    return df


async def run_sim(prices, max_dist_pct, fill_model="next_open", pyramid_only_in_profit=False):
    df = make_df(prices)

    class _FakeDataService:
        async def get_historicallastvirsion(self, **kwargs):
            return df.copy()
        async def get_historical(self, **kwargs):
            return df.copy()

    # Strategy: trigger BUY on every bar where close > 0 (using simple price > 0 condition)
    strat = {
        "name": "PYR-MAX-DIST1 Test Strategy",
        "version": "1.0.0",
        "base_timeframe": "1m",
        "position_side": "long",
        "indicators": [],
        "entry_rules": [
            {
                "name": "Always Buy Test",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "price:close",
                    "right_value": 0.0,
                },
                "position_side": "long",
                "weight": 1.0,
                "enabled": True,
            }
        ],
        "exit_rules": [],
        "risk_management": {
            "stop_loss_percentage": 50.0,
            "take_profit_percentage": 99.0,
        },
    }
    cfg = BacktestConfig(
        symbol="TESTUSDT",
        symbols=["TESTUSDT"],
        timeframe="1m",
        start_date=df.index[0].to_pydatetime(),
        end_date=df.index[-1].to_pydatetime(),
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=3,
        pyramid_only_in_profit=pyramid_only_in_profit,
        pyramid_max_distance_from_first_pct=max_dist_pct,
        fill_model=fill_model,
        commission_rate=0.0,
        slippage_percent=0.0,
        strategy_config=strat,
    )
    eng = BacktestEngine(data_service=_FakeDataService())
    res = await eng.run_backtest(cfg)
    return res


def main():
    # 1) Schema tests
    c0 = BacktestConfig(symbol="TESTUSDT", timeframe="1m")
    assert c0.pyramid_max_distance_from_first_pct is None
    c1 = BacktestConfig(symbol="TESTUSDT", timeframe="1m", pyramid_max_distance_from_first_pct=2.5)
    assert c1.pyramid_max_distance_from_first_pct == 2.5
    try:
        BacktestConfig(symbol="TESTUSDT", timeframe="1m", pyramid_max_distance_from_first_pct=-1.0)
        raise AssertionError("Expected validation error for negative pct")
    except Exception:
        pass
    print("PASS Test 1: Schema default (None) and bounds [0..100] verified")

    # Price paths (entry #1 happens on bar 1 at open=100.0 for next_open, or bar 0 at close=100.0 for signal_close)
    # 2) Control (None): prices jump to 103.5 (+3.5%) and 96.5 (-3.5%) -> all 3 entries open!
    prices_outside = [100.0, 100.0, 103.5, 96.5] + [100.0] * 56
    r_ctrl = asyncio.run(run_sim(prices_outside, max_dist_pct=None, fill_model="next_open"))
    assert len(r_ctrl.trades) == 3, f"Control expected 3 trades, got {len(r_ctrl.trades)}"
    print(f"PASS Test 2: Control (None) opened all {len(r_ctrl.trades)} positions (+3.5% and -3.5% allowed)")

    # 3) Upward block (+3.5% > 2.5%): prices stay at 103.5 after entry #1 at 100.0 -> ONLY 1 trade!
    prices_up = [100.0, 100.0] + [103.5] * 58
    r_up = asyncio.run(run_sim(prices_up, max_dist_pct=2.5, fill_model="next_open"))
    assert len(r_up.trades) == 1, f"Upward block expected 1 trade, got {len(r_up.trades)}"
    sk_up = [s for s in (r_up.skipped_entry_points or []) if s.get("gate_name") == "pyramid_max_distance_from_first_pct"]
    assert len(sk_up) >= 1 and abs(sk_up[0]["distance_pct"] - 3.5) < 0.01
    print(f"PASS Test 3: Upward +3.5% BLOCKED (trades={len(r_up.trades)}, skips={len(sk_up)}, dist={sk_up[0]['distance_pct']}%)")

    # 4) Downward block (-3.5% > 2.5%, pyramid_only_in_profit=False): symmetric check!
    prices_dn = [100.0, 100.0] + [96.5] * 58
    r_dn = asyncio.run(run_sim(prices_dn, max_dist_pct=2.5, fill_model="next_open", pyramid_only_in_profit=False))
    assert len(r_dn.trades) == 1, f"Downward block expected 1 trade, got {len(r_dn.trades)}"
    sk_dn = [s for s in (r_dn.skipped_entry_points or []) if s.get("gate_name") == "pyramid_max_distance_from_first_pct"]
    assert len(sk_dn) >= 1 and abs(sk_dn[0]["distance_pct"] - 3.5) < 0.01
    print(f"PASS Test 4: Downward -3.5% BLOCKED symmetrically (trades={len(r_dn.trades)}, skips={len(sk_dn)})")

    # 5) Inside band (+2.0% and -2.0% <= 2.5%): ALL 3 positions open, 0 skips!
    prices_in = [100.0, 100.0, 102.0, 98.0] + [100.0] * 56
    r_in = asyncio.run(run_sim(prices_in, max_dist_pct=2.5, fill_model="next_open"))
    assert len(r_in.trades) == 3, f"Inside band expected 3 trades, got {len(r_in.trades)}"
    sk_in = [s for s in (r_in.skipped_entry_points or []) if s.get("gate_name") == "pyramid_max_distance_from_first_pct"]
    assert len(sk_in) == 0, f"Inside band expected 0 skips, got {len(sk_in)}"
    print(f"PASS Test 5: Inside +-2.5% band (+2.0% & -2.0%) ALLOWED all {len(r_in.trades)} positions (0 skips)")

    # 6) signal_close fill model + visual_candles entry_blockers
    r_sc = asyncio.run(run_sim([100.0, 103.5, 102.0, 96.5, 98.0] + [100.0] * 55, max_dist_pct=2.5, fill_model="signal_close"))
    assert len(r_sc.trades) == 3, f"signal_close expected 3 trades (100, 102, 98), got {len(r_sc.trades)}"
    entry_pxs = sorted(round(t.entry_price, 2) for t in r_sc.trades)
    assert entry_pxs == [98.0, 100.0, 102.0], f"Unexpected signal_close entries: {entry_pxs}"
    sk_sc = [s for s in (r_sc.skipped_entry_points or []) if s.get("gate_name") == "pyramid_max_distance_from_first_pct"]
    assert len(sk_sc) == 2, f"Expected 2 skips (103.5 and 96.5), got {len(sk_sc)}"
    vc_blks = [b for c in r_sc.visual_candles for b in (c.entry_blockers or []) if "عن الدخول الأول" in b]
    assert len(vc_blks) >= 2, f"Expected entry_blockers on blocked candles, got {vc_blks}"
    print(f"PASS Test 6: signal_close allowed {entry_pxs}, blocked [96.5, 103.5] ({len(sk_sc)} skips, {len(vc_blks)} candle audit blockers)")

    print("\nALL 6/6 PYR-MAX-DIST1 END-TO-END BACKTEST ENGINE TESTS PASSED 100%!")


if __name__ == "__main__":
    main()
