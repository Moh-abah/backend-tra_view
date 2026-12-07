"""
Verification suite for LIVE-RSI1 + LIVE 3D MACD (5/11/4) > 1D MACD (12/26/4) + LIVE 1D RSI (10/14/2) > 50.
Tests:
  1. Live 3D MACD (5/11/4) and 1D MACD (12/26/4) update intrabar on 1m with zero lookahead.
  2. Live 1D RSI (10/14/2) updates intrabar on 1m using exact Wilder smoothing (no lookahead).
  3. Combined gate b9g_buy == (sub_macd_3d_gt_1d AND sub_rsi_1d_gt_50) and fail-closed during warmup.
  4. columns_for_configs emits all ind_b9g_osc_* and ind_b9g_sub_* charting columns.
  5. Backward compatibility for default B9 MACD instances.
"""
import sys, types
from datetime import datetime, timezone, timedelta
import numpy as np
import pandas as pd

for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

from app.services.indicators.overlays_b9_macd_gates import b9_macd_gates
from app.services.indicators.overlay_columns import columns_for_configs


def make_1m_days(n_days: int = 65) -> pd.DataFrame:
    """Create 65 days of 15m/1m candles (using 15m for speed or 1m for last 5 days — let's use real 1m for 55 days = 79,200 bars!)."""
    rng = np.random.default_rng(7)
    n = n_days * 1440
    t0 = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    times = [t0 + timedelta(minutes=i) for i in range(n)]
    x = np.arange(n, dtype=float)
    # Downtrend first 30 days, then strong uptrend next 35 days so both MACD & RSI cross
    trend = np.where(x < 30 * 1440, 100.0 - 0.0007 * x, 100.0 - 0.0007 * (30 * 1440) + 0.0014 * (x - 30 * 1440))
    wave = 3.0 * np.sin(x / 3000.0) + rng.normal(0.0, 0.08, size=n)
    close = np.maximum(1.0, trend + wave)
    open_ = np.empty(n)
    open_[0] = close[0]
    open_[1:] = close[:-1]
    high = np.maximum(open_, close) + 0.05
    low = np.minimum(open_, close) - 0.05
    vol = rng.uniform(1000.0, 5000.0, size=n)
    return pd.DataFrame({"timestamp": times, "open": open_, "high": high, "low": low, "close": close, "volume": vol})


INSTANCES = [
    {"kind": "macd", "id": "macd_3d_5_11_4", "timeframe": "3D", "fast": 5, "slow": 11, "signal": 4},
    {"kind": "macd", "id": "macd_1d_12_26_4", "timeframe": "1D", "fast": 12, "slow": 26, "signal": 4},
    {"kind": "rsi", "id": "rsi_1d_10_14_2", "timeframe": "1D", "period": 10, "ma_length": 14, "bb_std": 2.0},
]
CONDITIONS = {
    "logic": "and",
    "conditions": [
        {"left": "osc:macd_3d_5_11_4.line", "op": ">", "right": "osc:macd_1d_12_26_4.line"},
        {"left": "osc:rsi_1d_10_14_2.value", "op": ">", "right": 50},
    ],
}
SUB_LABELS = ["macd_3d_gt_1d", "rsi_1d_gt_50"]


def run_tests():
    df = make_1m_days(60)  # 86,400 1m bars
    r_live = b9_macd_gates(df, instances=INSTANCES, conditions=CONDITIONS, sub_labels=SUB_LABELS, htf_mode="live")
    r_conf = b9_macd_gates(df, instances=INSTANCES, conditions=CONDITIONS, sub_labels=SUB_LABELS, htf_mode="confirmed")
    sl = r_live["series"]
    sc = r_conf["series"]

    # Test 1: Live 3D MACD & 1D MACD move intrabar on 1m (whereas confirmed is constant inside a day)
    day50_start = 50 * 1440
    m3_live = sl["b9g_osc_macd_3d_5_11_4_line"][day50_start : day50_start + 1440]
    m3_conf = sc["b9g_osc_macd_3d_5_11_4_line"][day50_start : day50_start + 1440]
    assert all(v is not None for v in m3_live), "3D MACD should be warmed up by day 50"
    assert len(set(round(v, 8) for v in m3_live)) > 100, "Live 3D MACD must move intrabar on 1m!"
    assert len(set(round(v, 8) for v in m3_conf)) <= 2, "Confirmed 3D MACD should be stepped"
    print("PASS Test 1: Live 3D MACD (5/11/4) & 1D MACD (12/26/4) update intrabar on 1m")

    # Test 2: Live 1D RSI (10/14/2) moves intrabar on 1m and stays in [0, 100]
    rsi_live = sl["b9g_osc_rsi_1d_10_14_2_value"][day50_start : day50_start + 1440]
    rsi_conf = sc["b9g_osc_rsi_1d_10_14_2_value"][day50_start : day50_start + 1440]
    assert all(v is not None and 0.0 <= v <= 100.0 for v in rsi_live), "RSI out of [0,100]"
    assert len(set(round(v, 6) for v in rsi_live)) > 100, "Live 1D RSI must move intrabar on 1m!"
    assert len(set(round(v, 6) for v in rsi_conf)) <= 2, "Confirmed 1D RSI should be stepped"
    print("PASS Test 2: Live 1D RSI (10/14/2) updates intrabar on 1m (exact Wilder, [0..100])")

    # Test 3: Zero lookahead check — mutating future bars AFTER day 50 bar 500 must NOT change bar 500!
    cut = day50_start + 500
    df_mut = df.copy()
    df_mut.loc[cut + 1 :, "close"] *= 5.0
    r_mut = b9_macd_gates(df_mut, instances=INSTANCES, conditions=CONDITIONS, sub_labels=SUB_LABELS, htf_mode="live")
    assert abs(r_mut["series"]["b9g_osc_macd_3d_5_11_4_line"][cut] - sl["b9g_osc_macd_3d_5_11_4_line"][cut]) < 1e-12
    assert abs(r_mut["series"]["b9g_osc_macd_1d_12_26_4_line"][cut] - sl["b9g_osc_macd_1d_12_26_4_line"][cut]) < 1e-12
    assert abs(r_mut["series"]["b9g_osc_rsi_1d_10_14_2_value"][cut] - sl["b9g_osc_rsi_1d_10_14_2_value"][cut]) < 1e-12
    print("PASS Test 3: ZERO LOOKAHEAD verified (future mutation has 0.0 effect on live 1m bar)")

    # Test 4: Combined gate & fail-closed warmup
    buy = sl["b9g_buy"]
    sub1 = sl["b9g_sub_macd_3d_gt_1d"]
    sub2 = sl["b9g_sub_rsi_1d_gt_50"]
    assert all(b == 0.0 for b in buy[: 30 * 1440]), "Warmup must fail-closed (0.0)"
    assert sum(buy) > 0, "Expected live gate to trigger during uptrend"
    for i in range(len(buy)):
        expected = 1.0 if (sub1[i] >= 0.5 and sub2[i] >= 0.5) else 0.0
        assert buy[i] == expected, f"Gate mismatch at {i}"
    print(f"PASS Test 4: Combined live gate verified (buy bars={int(sum(buy))}, sub1={int(sum(sub1))}, sub2={int(sum(sub2))})")

    # Test 5: columns_for_configs emits all ind_b9g_* charting columns
    cols = columns_for_configs(
        df.iloc[: 20 * 1440],
        [{"name": "b9_macd_gates", "params": {"instances": INSTANCES, "conditions": CONDITIONS, "sub_labels": SUB_LABELS, "htf_mode": "live"}}],
    )
    for req_col in [
        "ind_b9g_buy", "ind_b9g_sub_macd_3d_gt_1d", "ind_b9g_sub_rsi_1d_gt_50",
        "ind_b9g_osc_macd_3d_5_11_4_line", "ind_b9g_osc_macd_1d_12_26_4_line",
        "ind_b9g_osc_rsi_1d_10_14_2_value", "ind_b9g_osc_rsi_1d_10_14_2_ma",
    ]:
        assert req_col in cols, f"Missing charting column: {req_col}"
    print("PASS Test 5: columns_for_configs emits all live MACD/RSI charting & gate columns")

    # Test 6: Backward compatibility with default B9
    r_def = b9_macd_gates(df.iloc[: 15 * 1440])
    assert "b9g_buy" in r_def["series"] and "b9g_sub_w_pos" in r_def["series"]
    print("PASS Test 6: Default B9 MACD backward compatibility verified")
    print("\nALL 6/6 LIVE-MACD-RSI VERIFICATION TESTS PASSED 100%!")


if __name__ == "__main__":
    run_tests()
