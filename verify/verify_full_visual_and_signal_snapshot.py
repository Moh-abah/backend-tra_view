"""
✅ Verification Suite for SMART-VISUAL-WINDOW1 & SIGNAL-SNAPSHOT1:
1) Short backtest (<= 20,000 bars): visual_step = 1 (100% of bars emitted, zero skipping)
   + signal_snapshot attached to every main & additional entry.
2) Long backtest (> 20,000 bars, e.g. 42,000 bars):
   - Idle bars far from trades are downsampled (OOM-safe! len(visual_candles) << total_bars).
   - Every single bar within ±120 bars around every entry, exit, and signal bar is preserved
     at 100% full 1m resolution, with strictly ascending unique timestamps and zero gaps!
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


class _MockDS:
    def __init__(self, df, htf_map=None):
        self._df = df
        self._htf = htf_map or {}
    async def get_historicallastvirsion(self, symbol, timeframe, **kwargs):
        if str(timeframe) == "1m":
            return self._df.copy()
        return self._htf.get(str(timeframe).lower(), pd.DataFrame()).copy()
    async def get_historical_last_version(self, **kwargs):
        return await self.get_historicallastvirsion(**kwargs)


def test_1_short_run_full_candles_and_signal_snapshot():
    start = datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    px = 1.00
    for i in range(120):
        o = px
        px = round(px + 0.0008, 6)
        rows.append({
            "timestamp": start + timedelta(minutes=i),
            "open": o, "high": max(o, px) * 1.0005, "low": min(o, px) * 0.9995,
            "close": px, "volume": 1000.0,
        })
    df_1m = pd.DataFrame(rows).set_index("timestamp")

    def _mk_htf(cnt, hrs, start_px, end_px, power=2.5, wobble=0.0):
        rs = []
        st = start - timedelta(hours=cnt * hrs)
        for k in range(cnt):
            frac = ((k + 1) / cnt) ** power
            p = start_px + (end_px - start_px) * frac
            if wobble and (k % 3 == 1) and k < cnt - 1:
                p *= (1.0 - wobble)
            p = round(p, 6)
            rs.append({
                "timestamp": st + timedelta(hours=k * hrs),
                "open": p * 0.999, "high": p * 1.001, "low": p * 0.998, "close": p, "volume": 5000.0,
            })
        return pd.DataFrame(rs).set_index("timestamp")

    htf = {
        "1h": _mk_htf(60, 1, 0.92, 1.00, power=3.0, wobble=0.01),
        "1d": _mk_htf(60, 24, 0.70, 1.00, power=2.2, wobble=0.03),
        "3d": _mk_htf(40, 72, 0.20, 1.00, power=3.0, wobble=0.0),
    }
    engine = BacktestEngine(data_service=_MockDS(df_1m, htf))
    cfg = BacktestConfig(
        name="TEST SHORT SNAPSHOT",
        mode="standard",
        start_date=start,
        end_date=start + timedelta(minutes=119),
        timeframe="1m",
        market="crypto",
        symbols=["STRAXUSDT"],
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=3,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        trailing_stop_percent=20.0,
        pyramid_only_in_profit=False,
        strategy_config={
            "name": "TEST-SNAP",
            "version": "1.0.0",
            "base_timeframe": "1m",
            "position_side": "long",
            "indicators": [
                {
                    "name": "lmr_gates",
                    "type": "momentum",
                    "enabled": True,
                    "params": {
                        "macd_upper_timeframe": "3D", "macd_upper_fast": 5, "macd_upper_slow": 11, "macd_upper_signal": 4,
                        "macd_lower_timeframe": "1D", "macd_lower_fast": 12, "macd_lower_slow": 26, "macd_lower_signal": 4,
                        "macd_require_above_signal": True,
                        "rsi_timeframe": "1D", "rsi_period": 10, "rsi_ma_length": 14, "rsi_bb_std": 2, "rsi_level": 50,
                        "rsi_cross_enabled": True,
                        "rsi_cross_fast_timeframe": "1h", "rsi_cross_fast_period": 14, "rsi_cross_fast_ma_length": 14, "rsi_cross_fast_bb_std": 2,
                        "rsi_cross_slow_timeframe": "1D", "rsi_cross_slow_period": 10, "rsi_cross_slow_ma_length": 14, "rsi_cross_slow_bb_std": 2,
                        "htf_mode": "live", "warmup_days": 180,
                    },
                }
            ],
            "entry_rules": [
                {
                    "name": "BUY_ON_LMR",
                    "condition": {"type": "indicator_value", "operator": ">", "left_value": "indicator:lmr_gates:lmr_gate", "right_value": 0.5},
                    "position_side": "long", "weight": 1.0, "enabled": True,
                }
            ],
            "exit_rules": [],
            "risk_management": {"stop_loss_percentage": 50.0, "take_profit_percentage": 99.0},
        },
    )
    res = asyncio.run(engine.run_backtest(cfg))
    assert len(res.visual_candles) == 120, f"Expected 120 visual_candles, got {len(res.visual_candles)}"
    entries = [tp for tp in (res.trade_points or []) if tp.get("type") == "entry"]
    assert len(entries) >= 2, f"Expected >=2 entries (main+additional), got {len(entries)}"
    for e in entries:
        snap = e.get("signal_snapshot")
        assert isinstance(snap, dict), f"Missing signal_snapshot on entry: {e}"
        assert snap["macd_3d_line"] is not None
        assert snap["macd_1d_line"] is not None
        assert snap["rsi_1h_value"] is not None
        assert snap["rsi_1d_value"] is not None
        assert snap["signal_timestamp"] < e["timestamp"].isoformat()
    print(f"PASS 1/2: Short run (<=20k bars): {len(res.visual_candles)}/120 full candles + {len(entries)} entries with signal_snapshot!")


def test_2_long_run_oom_safe_with_pm120_full_event_window():
    """
    42,000 bars (> 20,000 cap -> visual_step = 2) with ONE sharp spike at bar 20,000
    triggering a single entry at bar 20,001 (next_open) and SL exit at bar 20,010.
    Verifies:
      - Idle bars far from bar 20,000 ARE downsampled (len(visual_candles) << 42,000 -> OOM safe!).
      - ALL 241 bars around entry [20001-120 .. 20001+120] and exit [20010-120 .. 20010+120]
        are present at 100% 1m resolution with ZERO gaps!
      - Timestamps are strictly ascending with ZERO duplicates!
    """
    n_bars = 42000
    start = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    ts_idx = pd.date_range(start=start, periods=n_bars, freq="1min", tz=timezone.utc)
    closes = [1.0] * n_bars
    closes[20000] = 2.0  # triggers buy rule (close > 1.5) -> enters at bar 20,001 (next_open)
    for k in range(20001, 20010):
        closes[k] = 2.0
    closes[20010] = 0.5  # triggers stop-loss exit at bar 20,010
    df = pd.DataFrame({
        "open": closes,
        "high": [c * 1.001 for c in closes],
        "low": [c * 0.999 for c in closes],
        "close": closes,
        "volume": [100.0] * n_bars,
    }, index=ts_idx)

    engine = BacktestEngine(data_service=_MockDS(df))
    cfg = BacktestConfig(
        name="TEST LONG SMART WINDOW",
        mode="standard",
        start_date=ts_idx[0].to_pydatetime(),
        end_date=ts_idx[-1].to_pydatetime(),
        timeframe="1m",
        market="crypto",
        symbols=["TESTUSDT"],
        initial_capital=100.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=1,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        strategy_config={
            "name": "TEST-WINDOW",
            "version": "1.0.0",
            "base_timeframe": "1m",
            "position_side": "long",
            "indicators": [],
            "entry_rules": [
                {
                    "name": "BUY_SPIKE",
                    "condition": {"type": "indicator_value", "operator": ">", "left_value": "price:close", "right_value": 1.5},
                    "position_side": "long", "weight": 1.0, "enabled": True,
                }
            ],
            "exit_rules": [],
            "risk_management": {"stop_loss_percentage": 10.0, "take_profit_percentage": 99.0},
        },
    )
    res = asyncio.run(engine.run_backtest(cfg))
    vc = res.visual_candles
    vc_times = [c.timestamp for c in vc]

    # 1) OOM-safe downsampling on idle periods
    assert len(vc) < 25000, f"Expected downsampled total (<25,000), got {len(vc)}"

    # 2) Strictly ascending with zero duplicates
    assert len(vc_times) == len(set(vc_times)), "Duplicate timestamps in visual_candles!"
    assert vc_times == sorted(vc_times), "visual_candles are not strictly sorted by timestamp!"

    # 3) Every single 1m candle within ±120 bars of signal (20000), entry (20001), exit (20010) is present!
    vc_set = set(vc_times)
    missing = [j for j in range(20000 - 120, 20010 + 121) if ts_idx[j] not in vc_set]
    assert not missing, f"Missing {len(missing)} bars inside ±120 event window! First missing: {missing[:5]}"

    # 4) signal_snapshot present on entry
    entries = [tp for tp in (res.trade_points or []) if tp.get("type") == "entry"]
    assert len(entries) == 1, f"Expected 1 entry, got {len(entries)}"
    assert entries[0].get("signal_snapshot", {}).get("signal_bar") == 20000
    print(f"PASS 2/2: Long run (42,000 bars -> {len(vc):,} visual_candles, OOM-safe!) with 100% intact ±120 window (0 gaps, 0 dupes) & signal_snapshot!")


if __name__ == "__main__":
    test_1_short_run_full_candles_and_signal_snapshot()
    test_2_long_run_oom_safe_with_pm120_full_event_window()
    print("\nALL SMART-VISUAL-WINDOW1 & SIGNAL-SNAPSHOT1 TESTS PASSED 100%!")
