"""
✅ Verification Suite for LMR-DEFAULTS-RSI-MA1:
1) macd_require_above_signal defaults to True (even when omitted from params).
2) rsi_require_above_ma defaults to True (even when omitted from params):
   - Requires RSI 1H > RSI 1H MA AND RSI 1D > RSI 1D MA (strict >) for entry & yellow shade.
   - Blocks entry & turns off lmr_rsi_cross_shade_on & lmr_gate when either RSI <= its MA.
3) EXIT ISOLATION: lmr_rsi_cross_ok remains PURELY (RSI 1H > RSI 1D) — NEVER affected by MA,
   so active RSI-cross exit NEVER fires when RSI drops below MA while 1H > 1D!
4) signal_snapshot includes rsi_1h_ma, rsi_1d_ma, rsi_ma_ok on every entry.
"""
import asyncio
import inspect
import sys
import types
from datetime import datetime, timedelta, timezone

import numpy as np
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

from app.services.indicators.overlays_lmr_gates import lmr_gates
from app.backtest.engine1 import BacktestEngine
from app.backtest.schemas import BacktestConfig


def test_1_defaults_in_signature():
    sig = inspect.signature(lmr_gates)
    assert sig.parameters["macd_require_above_signal"].default is True, "macd_require_above_signal must default to True!"
    assert sig.parameters["rsi_require_above_ma"].default is True, "rsi_require_above_ma must default to True!"
    assert sig.parameters["macd_require_positive"].default is False, "macd_require_positive must stay False (above/below zero allowed)!"
    print("PASS 1/3: Signature defaults verified (macd_require_above_signal=True, rsi_require_above_ma=True, macd_require_positive=False)")


def test_2_rsi_ma_blocks_entry_and_shade_but_not_cross_exit():
    # Build 1h candles (250 bars): strong rally (RSI > MA > 50), then slight pullback
    # so RSI 1H drops below RSI 1H MA while STILL > RSI 1D > 50!
    t0 = int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    candles = []
    px = 100.0
    for i in range(960):
        # 650 bars (27 days) with alternating green/red days so RSI 1D ~ 58 & RSI 1H ~ 55,
        # then 220 bars strong surge (RSI 1H > MA & RSI 1D > MA & 1H > 1D > 50),
        # then 90 bars mild fade (RSI 1H dips below its MA while staying > RSI 1D!)
        day = i // 24
        if i < 650:
            if day % 3 == 1:
                px += (-0.06 if i % 2 == 0 else 0.02)
            else:
                px += (0.08 if i % 2 == 0 else -0.03)
        elif i < 870:
            px += (0.80 if i % 3 != 0 else -0.10)
        else:
            px -= 0.08
        candles.append({
            "time": t0 + i * 3600 * 1000,
            "open": px * 0.999, "high": px * 1.002, "low": px * 0.998, "close": px, "volume": 1000.0,
        })

    # Call lmr_gates WITHOUT passing macd_require_above_signal or rsi_require_above_ma (testing defaults!)
    out = lmr_gates(
        candles,
        macd_upper_timeframe="3D", macd_upper_fast=5, macd_upper_slow=11, macd_upper_signal=4,
        macd_lower_timeframe="1D", macd_lower_fast=12, macd_lower_slow=26, macd_lower_signal=4,
        rsi_timeframe="1D", rsi_period=10, rsi_ma_length=14, rsi_bb_std=2.0, rsi_level=50.0,
        rsi_cross_enabled=True,
        rsi_cross_fast_timeframe="1h", rsi_cross_fast_period=14, rsi_cross_fast_ma_length=14, rsi_cross_fast_bb_std=2.0,
        rsi_cross_slow_timeframe="1D", rsi_cross_slow_period=10, rsi_cross_slow_ma_length=14, rsi_cross_slow_bb_std=2.0,
        htf_mode="live",
    )
    s = out["series"]
    n = len(s["lmr_gate"])
    ma_blocked_while_cross_ok = 0
    both_ok_bars = 0
    for i in range(n):
        f_v, f_ma = s["lmr_rsi_fast_value"][i], s["lmr_rsi_fast_ma"][i]
        sl_v, sl_ma = s["lmr_rsi_slow_value"][i], s["lmr_rsi_slow_ma"][i]
        if None in (f_v, f_ma, sl_v, sl_ma):
            continue
        cross_ok = s["lmr_rsi_cross_ok"][i]
        ma_ok = s["lmr_rsi_ma_ok"][i]
        shade = s["lmr_rsi_cross_shade_on"][i]
        gate = s["lmr_gate"][i]

        # Strict invariant: if either RSI <= its MA, ma_ok MUST be 0, shade MUST be 0, gate MUST be 0!
        if f_v <= f_ma or sl_v <= sl_ma:
            assert ma_ok == 0.0, f"Bar {i}: ma_ok should be 0 when RSI<=MA"
            assert shade == 0.0, f"Bar {i}: shade should be 0 when RSI<=MA"
            assert gate == 0.0, f"Bar {i}: gate should be 0 when RSI<=MA"
            # CRITICAL EXIT ISOLATION: if RSI 1H > RSI 1D, cross_ok MUST STILL BE 1.0!
            if f_v > sl_v:
                assert cross_ok == 1.0, f"Bar {i}: cross_ok MUST stay 1.0 when 1H>1D (no exit on MA!)"
                ma_blocked_while_cross_ok += 1
        elif f_v > sl_v and f_v > 50 and sl_v > 50:
            assert ma_ok == 1.0
            assert shade == 1.0
            both_ok_bars += 1

    assert both_ok_bars > 0, "Expected some bars where RSI 1H > MA & RSI 1D > MA & 1H > 1D > 50"
    assert ma_blocked_while_cross_ok > 0, "Expected some bars where 1H>1D (cross_ok=1) but RSI<=MA blocked entry & shade!"
    print(f"PASS 2/3: RSI>MA gate verified (both_ok={both_ok_bars} bars, blocked_while_cross_ok={ma_blocked_while_cross_ok} bars, 0 exit leaks!)")


def test_3_engine_snapshot_includes_rsi_ma_fields():
    start = datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    px = 1.00
    for i in range(60):
        o = px
        px = round(px + 0.001, 6)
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

    class _MockDS:
        async def get_historicallastvirsion(self, symbol, timeframe, **kwargs):
            return df_1m.copy() if str(timeframe) == "1m" else htf.get(str(timeframe).lower(), pd.DataFrame()).copy()
        async def get_historical_last_version(self, **kwargs):
            return await self.get_historicallastvirsion(**kwargs)

    engine = BacktestEngine(data_service=_MockDS())
    cfg = BacktestConfig(
        name="TEST RSI MA SNAP",
        mode="standard",
        start_date=start,
        end_date=start + timedelta(minutes=59),
        timeframe="1m",
        market="crypto",
        symbols=["STRAXUSDT"],
        initial_capital=100.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=1,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        strategy_config={
            "name": "TEST-RSIMA",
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
                    "name": "BUY_LMR",
                    "condition": {"type": "indicator_value", "operator": ">", "left_value": "indicator:lmr_gates:lmr_gate", "right_value": 0.5},
                    "position_side": "long", "weight": 1.0, "enabled": True,
                }
            ],
            "exit_rules": [],
            "risk_management": {"stop_loss_percentage": 50.0, "take_profit_percentage": 99.0},
        },
    )
    res = asyncio.run(engine.run_backtest(cfg))
    entries = [tp for tp in (res.trade_points or []) if tp.get("type") == "entry"]
    assert len(entries) >= 1, "Expected at least 1 entry"
    snap = entries[0]["signal_snapshot"]
    assert snap["rsi_1h_ma"] is not None and snap["rsi_1d_ma"] is not None
    assert snap["rsi_ma_ok"] == 1.0
    assert snap["rsi_1h_value"] > snap["rsi_1h_ma"]
    assert snap["rsi_1d_value"] > snap["rsi_1d_ma"]
    print(f"PASS 3/3: Engine snapshot verified: RSI 1H ({snap['rsi_1h_value']:.2f} > MA {snap['rsi_1h_ma']:.2f}) & RSI 1D ({snap['rsi_1d_value']:.2f} > MA {snap['rsi_1d_ma']:.2f})")


if __name__ == "__main__":
    test_1_defaults_in_signature()
    test_2_rsi_ma_blocks_entry_and_shade_but_not_cross_exit()
    test_3_engine_snapshot_includes_rsi_ma_fields()
    print("\nALL 3/3 LMR-DEFAULTS-RSI-MA1 TESTS PASSED 100%!")
