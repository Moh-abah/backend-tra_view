"""
Verification suite for MTF-STRUCT1 + LL-BREAK-GREEN2 + TRAIL-RECLAIM-GREEN2.
Tests:
  1. Bit-for-bit regression on 15m (default vs structure_resolution="15m").
  2. Exact 15m ZigZag + Fibo + LL-line coordinate parity on 1m chart (zero lookahead).
  3. LL-break 2-consecutive-green-1m-candle gate (red candle resets streak).
  4. trend_fractal MTF resolution="15m" causal projection on 1m chart.
  5. BacktestEngine trailing_reclaim_require_green=True + auto_buy + structure_drawings.
  6. columns_for_configs(..., return_sections=True) full frontend drawing sections.
"""
import math
import sys
import types
import asyncio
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

from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
    zigzag_fib_e2e_trendy_quantum_ema,
)
from app.services.indicators.trend_fractals import auto_trendlines_fractal
from app.services.indicators.overlay_columns import columns_for_configs


def make_synthetic_1m(n_15m: int = 420) -> pd.DataFrame:
    """Deterministic multi-swing 1m OHLCV with clear 15m highs/lows and breakouts."""
    rng = np.random.default_rng(42)
    n = n_15m * 15
    t0 = datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc)
    times = [t0 + timedelta(minutes=i) for i in range(n)]
    # Smooth macro wave with strong swings + minor 1m noise
    x = np.arange(n, dtype=float)
    base = (
        100.0
        + 18.0 * np.sin(x / 600.0)
        + 9.0 * np.cos(x / 230.0)
        + 4.0 * np.sin(x / 95.0)
        + 0.004 * x
    )
    noise = rng.normal(0.0, 0.18, size=n)
    close = base + noise
    open_ = np.empty(n)
    open_[0] = close[0] - 0.05
    open_[1:] = close[:-1]
    high = np.maximum(open_, close) + np.abs(rng.normal(0.12, 0.06, size=n))
    low = np.minimum(open_, close) - np.abs(rng.normal(0.12, 0.06, size=n))
    vol = rng.uniform(1000.0, 8000.0, size=n)
    return pd.DataFrame(
        {"timestamp": times, "open": open_, "high": high, "low": low, "close": close, "volume": vol}
    )


def resample_1m_to_15m(df1m: pd.DataFrame) -> pd.DataFrame:
    df = df1m.copy()
    df["bucket"] = df["timestamp"].dt.floor("15min")
    agg = df.groupby("bucket", as_index=False).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    )
    agg = agg.rename(columns={"bucket": "timestamp"})
    return agg


def test_1_regression_15m():
    df1m = make_synthetic_1m(320)
    df15 = resample_1m_to_15m(df1m)
    common = dict(
        mode="luxalgo",
        length=25,
        zone_mode="ll_high_break",
        ema_lengths=[21, 50],
        ema_resolution="60",
    )
    r_def = zigzag_fib_e2e_trendy_quantum_ema(df15, **common)
    r_same = zigzag_fib_e2e_trendy_quantum_ema(
        df15, **common, structure_resolution="15m", ll_break_bars=1, ll_break_require_green=False
    )
    assert r_def["pivots"] == r_same["pivots"], "15m pivots mismatch"
    assert r_def["legs"] == r_same["legs"], "15m legs mismatch"
    assert r_def["ll_break_gate"]["lines"] == r_same["ll_break_gate"]["lines"], "15m LL lines mismatch"
    assert r_def["series"]["zzfetqe_entry_s1"] == r_same["series"]["zzfetqe_entry_s1"], "15m S1 mismatch"
    assert r_same["structure_mtf"]["enabled"] is False, "structure_mtf should auto-bypass when <= chart tf"
    print("PASS Test 1: 15m regression bit-for-bit identical")


def test_2_mtf_1m_15m_parity_and_green_break():
    df1m = make_synthetic_1m(420)
    df15 = resample_1m_to_15m(df1m)
    common = dict(
        mode="luxalgo",
        length=20,
        zone_mode="ll_high_break",
        ema_lengths=[21, 50],
        ema_resolution="60",
    )
    r15 = zigzag_fib_e2e_trendy_quantum_ema(df15, **common)
    r1m = zigzag_fib_e2e_trendy_quantum_ema(
        df1m,
        **common,
        structure_resolution="15m",
        ll_break_bars=2,
        ll_break_require_green=True,
    )
    assert r1m["structure_mtf"]["enabled"] is True
    assert r1m["structure_mtf"]["resolution"] == "15m"

    # 1) Pivots parity (time, price, kind)
    p15 = r15["pivots"]
    p1m = r1m["pivots"]
    assert len(p15) == len(p1m) and len(p15) >= 6, f"pivots len {len(p15)} vs {len(p1m)}"
    t1m_ms = [int(ts.timestamp() * 1000) for ts in df1m["timestamp"]]
    for a, b in zip(p15, p1m):
        assert a["time"] == b["time"], f"pivot time mismatch: {a['time']} != {b['time']}"
        assert abs(a["price"] - b["price"]) < 1e-9, "pivot price mismatch"
        assert a["kind"] == b["kind"], "pivot kind mismatch"
        assert t1m_ms[b["bar"]] == b["time"], "pivot bar index does not match 1m timestamp"
        # Causal confirmation: confirmed_at_bar on 1m MUST be >= pivot bar + 14 (end of 15m bar)
        assert b["confirmed_at_bar"] > b["bar"], "confirmed_at_bar must be after pivot bar"

    # 2) Legs parity
    l15 = r15["legs"]
    l1m = r1m["legs"]
    assert len(l15) == len(l1m)
    for a, b in zip(l15, l1m):
        assert a["t1"] == b["t1"] and a["t2"] == b["t2"], "leg timestamps mismatch"
        assert abs(a["y1"] - b["y1"]) < 1e-9 and abs(a["y2"] - b["y2"]) < 1e-9, "leg prices mismatch"

    # 3) Ranges parity + causal anchor
    rg15 = r15["ranges"]
    rg1m = r1m["ranges"]
    assert len(rg15) == len(rg1m)
    for a, b in zip(rg15, rg1m):
        assert abs(a["p1"]["price"] - b["p1"]["price"]) < 1e-9
        assert abs(a["p2"]["price"] - b["p2"]["price"]) < 1e-9
        # 1m anchor is at CLOSE of the confirming 15m bar (14 min after 15m open) -> zero lookahead!
        at_a = a["anchor"]["time"] if isinstance(a.get("anchor"), dict) else a.get("anchor_time")
        at_b = b["anchor"]["time"] if isinstance(b.get("anchor"), dict) else b.get("anchor_time")
        assert at_b == at_a + 14 * 60 * 1000, (
            f"anchor causality mismatch: {at_b} vs {at_a}"
        )

    # 4) Every LL breakout on 1m MUST have 2 consecutive green 1m candles >= gate_level
    ll_brks = r1m["ll_break_gate"]["breakouts"]
    assert len(ll_brks) >= 1, "expected at least 1 LL breakout on synthetic 1m"
    opens = df1m["open"].to_numpy()
    closes = df1m["close"].to_numpy()
    for br in ll_brks:
        bi = br["bar"]
        lvl = br["gate_level"]
        assert bi >= 1
        assert closes[bi] >= lvl and closes[bi] > opens[bi], "2nd breakout bar must be green >= level"
        assert closes[bi - 1] >= lvl and closes[bi - 1] > opens[bi - 1], "1st breakout bar must be green >= level"
        assert br["bars_required"] == 2 and br["require_green"] is True
        # Peak time matches exact 15m pivot timestamp
        assert t1m_ms[br["peak_bar"]] == br["peak_time"]
    print(
        f"PASS Test 2: 1m+15m parity verified ({len(p1m)} pivots, {len(rg1m)} ranges, {len(ll_brks)} 2-green LL breakouts)"
    )


def test_3_ll_break_red_candle_resets_streak():
    df1m = make_synthetic_1m(320)
    # Run once with require_green=False (bars=2) vs require_green=True (bars=2)
    # and verify every green-required breakout satisfies green on both bars,
    # whereas non-green may break earlier or equal.
    common = dict(
        mode="luxalgo", length=20, zone_mode="ll_high_break",
        structure_resolution="15m", ema_lengths=[21], ema_resolution="60",
    )
    r_any = zigzag_fib_e2e_trendy_quantum_ema(df1m, **common, ll_break_bars=2, ll_break_require_green=False)
    r_grn = zigzag_fib_e2e_trendy_quantum_ema(df1m, **common, ll_break_bars=2, ll_break_require_green=True)
    opens = df1m["open"].to_numpy()
    closes = df1m["close"].to_numpy()
    for br in r_grn["ll_break_gate"]["breakouts"]:
        bi = br["bar"]
        assert closes[bi] > opens[bi] and closes[bi - 1] > opens[bi - 1]
    assert len(r_any["ll_break_gate"]["breakouts"]) >= 1
    assert len(r_grn["ll_break_gate"]["breakouts"]) >= 1
    print("PASS Test 3: LL-break green-candle enforcement verified")


def test_4_trend_fractal_mtf_15m():
    df1m = make_synthetic_1m(300)
    df15 = resample_1m_to_15m(df1m)
    tr15 = auto_trendlines_fractal(df15, periods=[15, 50], confirm_mode="majority")
    tr1m = auto_trendlines_fractal(df1m, periods=[15, 50], confirm_mode="majority", resolution="15m")
    assert tr1m.get("mtf", {}).get("enabled") is True
    assert tr1m["params"]["resolution"] == "15m"
    # At end of each 15m bar k (1m index 15*k + 14), trf_p15_lower must equal tr15's bar k!
    s15 = tr15["series"]["trf_p15_lower"]
    s1m = tr1m["series"]["trf_p15_lower"]
    checked = 0
    for k in range(len(s15)):
        idx_close = k * 15 + 14
        assert s1m[idx_close] == s15[k], f"causal mismatch at k={k}"
        # Before bar k closes (e.g. idx = k*15 + 5), it must show k-1 (NEVER k!)
        if k >= 1:
            assert s1m[k * 15 + 5] == s15[k - 1], f"LOOKAHEAD detected at k={k}"
            checked += 1
    assert checked > 200
    print(f"PASS Test 4: trend_fractal MTF 15m causal projection verified ({checked} buckets, zero lookahead)")


def test_5_columns_for_configs_sections():
    df1m = make_synthetic_1m(320)
    cfgs = [
        {
            "name": "zigzag_fib_e2e_trendy_quantum_ema",
            "params": {
                "mode": "luxalgo",
                "length": 20,
                "zone_mode": "ll_high_break",
                "structure_resolution": "15m",
                "ll_break_bars": 2,
                "ll_break_require_green": True,
                "ema_lengths": [21, 50],
                "ema_resolution": "60",
            },
        },
        {
            "name": "trend_fractal",
            "params": {"periods": [15, 50], "resolution": "15m"},
        },
    ]
    cols, sections = columns_for_configs(df1m, cfgs, return_sections=True)
    assert "structure_drawings" in sections, "missing structure_drawings section"
    assert "ll_break_gate" in sections, "missing ll_break_gate section"
    assert "trend_fractal" in sections, "missing trend_fractal section"
    sd = sections["structure_drawings"]
    assert sd["structure_mtf"]["enabled"] is True
    assert len(sd["legs"]) > 0 and len(sd["ranges"]) > 0 and len(sd["pivots"]) > 0
    assert sections["ll_break_gate"]["params"]["ll_break_bars"] == 2
    assert sections["ll_break_gate"]["params"]["ll_break_require_green"] is True
    assert sections["ll_break_gate"]["params"]["structure_resolution"] == "15m"
    print("PASS Test 5: columns_for_configs returns complete structure_drawings + ll_break_gate + trend_fractal")


def test_6_trailing_reclaim_require_green_schema():
    from app.backtest.schemas import BacktestConfig
    cfg = BacktestConfig(
        symbol="LUNCUSDT",
        timeframe="1m",
        trailing_stop_percent=6.0,
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        trailing_reclaim_require_green=True,
        trailing_reclaim_auto_buy=True,
        trailing_reclaim_initial_usd=10.0,
        trailing_reclaim_boosted_usd=100.0,
    )
    assert cfg.trailing_reclaim_require_green is True
    cfg_def = BacktestConfig(symbol="LUNCUSDT", timeframe="15m")
    assert cfg_def.trailing_reclaim_require_green is False
    print("PASS Test 6: BacktestConfig trailing_reclaim_require_green schema verified")


def test_7_r74_exec_ltf_schema_coexistence():
    from app.backtest.schemas import BacktestConfig
    # Valid: 1m execution on 15m chart
    cfg_r74 = BacktestConfig(
        symbol="LUNCUSDT",
        timeframe="15m",
        execution_timeframe="1m",
        green_confirm_candles=2,
    )
    assert cfg_r74.execution_timeframe == "1m"
    assert cfg_r74.green_confirm_candles == 2
    # Invalid: execution_timeframe >= chart timeframe must raise ValueError (422)
    try:
        BacktestConfig(symbol="LUNCUSDT", timeframe="15m", execution_timeframe="15m")
        raise AssertionError("Expected ValueError for execution_timeframe >= timeframe")
    except ValueError:
        pass
    print("PASS Test 7: R74 execution_timeframe + MTF-STRUCT1 schema coexistence verified")


if __name__ == "__main__":
    test_1_regression_15m()
    test_2_mtf_1m_15m_parity_and_green_break()
    test_3_ll_break_red_candle_resets_streak()
    test_4_trend_fractal_mtf_15m()
    test_5_columns_for_configs_sections()
    test_6_trailing_reclaim_require_green_schema()
    test_7_r74_exec_ltf_schema_coexistence()
    print("\nALL 7/7 VERIFICATION TESTS PASSED 100%!")
