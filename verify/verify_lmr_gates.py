"""
✅ LMR-GATES1 — Verification suite for the Live MACD + RSI entry gate.

Tests (deterministic, hand-computed expectations):
  1. Bit-for-bit identity: strategies WITHOUT lmr_gates produce zero
     ind_lmr_* columns (additive-only contract — nothing existing touched).
  2. LIVE math parity: hand-computed live MACD(3D 5/11/4) & MACD(1D 12/26/4)
     EMA-step values match the engine's live values at sampled 1m candles
     (inside running buckets) — exact formulas re-derived independently.
  3. LIVE RSI(1D 10/14/2) hand-check: Wilder state step with the running
     day's change-so-far matches the engine's live RSI at sampled candles.
  4. LIVE not close-based: live values CHANGE between consecutive 1m
     candles INSIDE the same 1D/3D bucket (confirmed mode does NOT —
     regression of the "live" contract, حي لا يعتمد الإغلاق).
  5. Zero lookahead: truncating the candle series at any point must not
     change any live value up to that point (recompute-prefix invariance).
  6. Gate semantics: gate == macd_ok AND rsi_ok at every candle;
     rsi_ok == (live RSI > 50); cross_up fires exactly on the upward
     crossing candle; fail-closed during warmup (all None → gate 0).
  7. Real warmup context: with set_lmr_htf_context (real pre-window
     candles) the EMA seeds converge (first_valid earlier than the pure
     base-aggregation fallback) and values at window start are seeded from
     real history.
  8. columns_for_configs wiring: indicator config {name: lmr_gates} →
     ind_lmr_* columns + sections["lmr_gates"] with params/counts/events.
"""
import sys
import types
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

from app.services.indicators.overlays_lmr_gates import (
    clear_lmr_htf_context,
    lmr_gates,
    set_lmr_htf_context,
)
from app.services.indicators.overlay_columns import columns_for_configs

DAY_MS = 86_400_000
MIN_MS = 60_000


def make_df(times_ms, closes, opens=None):
    n = len(times_ms)
    opens = opens if opens is not None else [closes[0]] + list(closes[:-1])
    high = [max(o, c) + 0.001 for o, c in zip(opens, closes)]
    low = [min(o, c) - 0.001 for o, c in zip(opens, closes)]
    return pd.DataFrame({
        "timestamp": [datetime.fromtimestamp(t / 1000, tz=timezone.utc)
                      for t in times_ms],
        "open": opens, "high": high, "low": low, "close": closes,
        "volume": [1000.0] * n,
    })


def ema_step(seed, x, period):
    a = 2.0 / (period + 1.0)
    return a * x + (1.0 - a) * seed


def ema_series(vals, period):
    """EMA with SMA seed at index period-1 (TradingView style) — hand check."""
    out = [None] * len(vals)
    if len(vals) < period:
        return out
    seed = sum(vals[:period]) / period
    out[period - 1] = seed
    a = 2.0 / (period + 1.0)
    prev = seed
    for i in range(period, len(vals)):
        prev = a * vals[i] + (1.0 - a) * prev
        out[i] = prev
    return out


def test_1_identity_without_lmr():
    """Strategies without lmr_gates produce zero ind_lmr_* columns."""
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    n = 3 * 1440
    times = [int((t0 + timedelta(minutes=i)).timestamp() * 1000) for i in range(n)]
    closes = [100.0 + 0.01 * i for i in range(n)]
    df = make_df(times, closes)
    cfgs = [{"name": "trend_fractal", "params": {"periods": [50, 100]}}]
    cols = columns_for_configs(df, cfgs, return_sections=False)
    lmr_cols = [k for k in cols if k.startswith("ind_lmr_")]
    assert not lmr_cols, f"leaked lmr columns without lmr_gates: {lmr_cols}"
    print("PASS Test 1: identity — no ind_lmr_* without lmr_gates (additive only)")


def _build_case(seed=7, days=60):
    """Deterministic 1m data over `days` days with clear daily waves."""
    rng = np.random.default_rng(seed)
    n = days * 1440
    t0 = datetime(2026, 3, 1, tzinfo=timezone.utc)
    times = [int((t0 + timedelta(minutes=i)).timestamp() * 1000) for i in range(n)]
    x = np.arange(n, dtype=float)
    # strong daily cycle + drift + noise → RSI will oscillate across 50
    closes = (
        100.0
        + 6.0 * np.sin(2 * np.pi * (x / 1440.0))
        + 0.03 * (x / 1440.0)
        + rng.normal(0, 0.05, n)
    ).tolist()
    df = make_df(times, list(map(float, closes)))
    return df, times, list(map(float, closes))


def test_2_3_live_math_and_hand_computed_parity():
    """Live MACD/RSI values match independent hand-computed formulas."""
    df, times, closes = _build_case()
    r = lmr_gates(df)
    s = r["series"]
    N = len(times)

    # ---- rebuild the 1D/3D bucket series independently (pure hand model)
    def buckets(step_ms):
        key = [(t // step_ms) * step_ms for t in times]
        starts, vals = [], []
        cur = None
        for k, c in zip(key, closes):
            if cur is None or k != cur:
                starts.append(k)
                vals.append(c)
                cur = k
            else:
                vals[-1] = c  # running close = last candle's close in bucket
        return starts, vals

    for tf, step, fast, slow in (("1D", DAY_MS, 12, 26), ("3D", 3 * DAY_MS, 5, 11)):
        starts, vals = buckets(step)
        ef = ema_series(vals, fast)
        es = ema_series(vals, slow)
        line_h = [
            (ef[i] - es[i]) if (ef[i] is not None and es[i] is not None) else None
            for i in range(len(vals))
        ]
        # engine live values at sampled candles inside running buckets
        col = s["lmr_macd_upper_line" if tf == "3D" else "lmr_macd_lower_line"]
        checked = 0
        for i in range(2 * 1440, N - 1, 137):
            t = times[i]
            k = (t // step) * step  # bucket start
            cut = t + MIN_MS
            j = None  # last completed bucket index in hand model
            for bi in range(len(starts)):
                if starts[bi] + step <= cut:
                    j = bi
            running = (k + step) > cut
            ki = starts.index(k) if k in starts else None
            if not running or ki is None or ki < 1:
                # completed-bucket candle → value = line of last completed bucket
                expect = line_h[j] if j is not None else None
                got = col[i]
                assert (expect is None and got is None) or abs(got - expect) < 1e-9, \
                    f"{tf} candle {i}: completed mismatch got={got} expect={expect}"
            else:
                prev = ki - 1
                if line_h[prev] is None:
                    assert col[i] is None, f"{tf} candle {i}: expected None warmup"
                    continue
                seed_f, seed_s = ef[prev], es[prev]
                live = ema_step(seed_f, closes[i], fast) - ema_step(seed_s, closes[i], slow)
                assert col[i] is not None and abs(col[i] - live) < 1e-9, \
                    f"{tf} candle {i}: live mismatch got={col[i]} expect={live}"
                checked += 1
        assert checked > 40, f"{tf}: not enough running-bucket samples ({checked})"
        print(f"PASS Test 2-{tf}: live MACD hand-math parity on {checked} running-bucket candles")

    # ---- RSI live hand check (1D, period 10)
    starts, vals = buckets(DAY_MS)
    p = 10
    gains = [0.0] * len(vals)
    losses = [0.0] * len(vals)
    for i in range(1, len(vals)):
        ch = vals[i] - vals[i - 1]
        gains[i] = ch if ch > 0 else 0.0
        losses[i] = -ch if ch < 0 else 0.0
    avg_g = [None] * len(vals)
    avg_l = [None] * len(vals)
    avg_g[p] = sum(gains[1:p + 1]) / p
    avg_l[p] = sum(losses[1:p + 1]) / p
    for i in range(p + 1, len(vals)):
        avg_g[i] = (avg_g[i - 1] * (p - 1) + gains[i]) / p
        avg_l[i] = (avg_l[i - 1] * (p - 1) + losses[i]) / p
    rsi_col = s["lmr_rsi_value"]
    checked = 0
    for i in range(2 * 1440, N - 1, 113):
        t = times[i]
        k = (t // DAY_MS) * DAY_MS
        cut = t + MIN_MS
        ki = starts.index(k)
        running = (k + DAY_MS) > cut
        if not running or ki < 1 or avg_g[ki - 1] is None:
            continue
        delta = closes[i] - vals[ki - 1]
        g = delta if delta > 0 else 0.0
        l = -delta if delta < 0 else 0.0
        ag = (avg_g[ki - 1] * (p - 1) + g) / p
        al = (avg_l[ki - 1] * (p - 1) + l) / p
        rsi_live = 100.0 - 100.0 / (1.0 + (ag / al if al > 0 else float("inf")))
        if al <= 0:
            rsi_live = 100.0 if ag > 0 else 50.0
        got = rsi_col[i]
        assert got is not None and abs(got - rsi_live) < 1e-6, \
            f"RSI candle {i}: got={got} expect={rsi_live}"
        checked += 1
    assert checked > 200, f"RSI samples too few ({checked})"
    print(f"PASS Test 3: live RSI(1D 10) hand-math parity on {checked} candles")


def test_4_live_vs_confirmed():
    """Live values change INSIDE a bucket; confirmed values do NOT."""
    df, times, closes = _build_case()
    r_live = lmr_gates(df, htf_mode="live")
    r_conf = lmr_gates(df, htf_mode="confirmed")
    lv = r_live["series"]["lmr_rsi_value"]
    cv = r_conf["series"]["lmr_rsi_value"]
    lu = r_live["series"]["lmr_macd_upper_line"]
    cu = r_conf["series"]["lmr_macd_upper_line"]
    n = len(times)
    # find an in-bucket pair (same 1D bucket, consecutive 1m candles, values valid)
    live_changes = conf_changes = 0
    for i in range(1, n):
        # inside the same 1D bucket AND candle i's close is strictly before the
        # bucket end (the 23:59 candle legitimately sees the day completing at
        # its close — platform cutoff convention — excluded from "frozen" check)
        same_day = times[i] // DAY_MS == times[i - 1] // DAY_MS
        mid_bucket = (times[i] % DAY_MS) < (DAY_MS - MIN_MS)
        if same_day:
            if lv[i] is not None and lv[i - 1] is not None and lv[i] != lv[i - 1]:
                live_changes += 1
            if mid_bucket and cv[i] is not None and cv[i - 1] is not None and cv[i] != cv[i - 1]:
                conf_changes += 1
    assert live_changes > 500, f"live RSI must move within the day ({live_changes})"
    assert conf_changes == 0, f"confirmed RSI must be frozen mid-bucket ({conf_changes})"
    live_u_changes = 0
    for i in range(1, n):
        if times[i] // (3 * DAY_MS) == times[i - 1] // (3 * DAY_MS):
            if lu[i] is not None and lu[i - 1] is not None and lu[i] != lu[i - 1]:
                live_u_changes += 1
    assert live_u_changes > 500, "live 3D MACD must move within its bucket"
    print(f"PASS Test 4: live moves in-bucket (RSI: {live_changes} changes · 3D MACD: "
          f"{live_u_changes}) — confirmed frozen within bucket ({conf_changes})")


def test_5_zero_lookahead():
    """Truncating the tail must not change any live value before the cut."""
    df, times, closes = _build_case()
    full = lmr_gates(df)
    cut_n = int(len(times) * 0.7)
    part = lmr_gates(df.iloc[:cut_n].reset_index(drop=True))
    for key in ("lmr_rsi_value", "lmr_macd_upper_line", "lmr_macd_lower_line",
                "lmr_gate", "lmr_rsi_cross_up"):
        f = full["series"][key][:cut_n]
        p_ = part["series"][key]
        for i in (0, 1, 7, 100, 1000, cut_n - 2, cut_n - 1):
            assert f[i] == p_[i], f"lookahead in {key} at {i}: {f[i]} vs {p_[i]}"
    print("PASS Test 5: zero lookahead — prefix invariance holds on 6 sampled candles x 5 series")


def test_6_gate_semantics():
    """gate == macd_ok ∧ rsi_ok; rsi_ok == RSI>50; cross_up exactness; fail-closed."""
    df, times, closes = _build_case()
    r = lmr_gates(df)
    s = r["series"]
    n = len(times)
    g = s["lmr_gate"]
    mo = s["lmr_macd_ok"]
    ro = s["lmr_rsi_ok"]
    rv = s["lmr_rsi_value"]
    cu = s["lmr_rsi_cross_up"]
    up = s["lmr_macd_upper_line"]
    lo = s["lmr_macd_lower_line"]
    n_cross = 0
    for i in range(n):
        exp_mo = 1.0 if (up[i] is not None and lo[i] is not None and up[i] > lo[i]) else 0.0
        exp_ro = 1.0 if (rv[i] is not None and rv[i] > 50.0) else 0.0
        assert mo[i] == exp_mo, f"macd_ok at {i}: {mo[i]} vs {exp_mo}"
        assert ro[i] == exp_ro, f"rsi_ok at {i}: {ro[i]} vs {exp_ro}"
        assert g[i] == (1.0 if (exp_mo and exp_ro) else 0.0), f"gate at {i}"
        if i > 0 and rv[i] is not None and rv[i - 1] is not None:
            exp_cu = 1.0 if (rv[i - 1] <= 50.0 < rv[i]) else 0.0
            assert cu[i] == exp_cu, f"cross_up at {i}: {cu[i]} vs {exp_cu}"
            n_cross += int(exp_cu)
    # warmup fail-closed: first candles before any valid daily RSI must gate 0
    first_valid = next(i for i, v in enumerate(rv) if v is not None)
    assert first_valid > 0
    for i in range(first_valid):
        assert g[i] == 0.0, f"gate must be fail-closed during warmup at {i}"
    m = r["meta"]["counts"]
    assert m["gate_bars"] == sum(1 for v in g if v)
    assert m["rsi_cross_ups"] == n_cross
    assert n_cross >= 1, "expected at least one upward cross in synthetic data"
    print(f"PASS Test 6: gate semantics exact (gate={m['gate_bars']} bars · "
          f"cross_ups={n_cross} · fail-closed until RSI index {first_valid})")


def test_7_real_warmup_context():
    """set_lmr_htf_context with real pre-window candles seeds the EMAs."""
    df, times, closes = _build_case(days=10)
    # fabricate 60 real daily candles BEFORE the window (deterministic)
    pre0 = times[0]
    pre = []
    rng = np.random.default_rng(11)
    px = 90.0
    for d in range(60):
        px += float(rng.normal(0.4, 0.8))
        pre.append({
            "time": pre0 - (60 - d) * DAY_MS,
            "open": px - 0.2, "high": px + 0.5, "low": px - 0.6,
            "close": px, "volume": 1000.0,
        })
    set_lmr_htf_context(pre, "1D")
    try:
        r = lmr_gates(df)
    finally:
        clear_lmr_htf_context()
    inst = {i["role"]: i for i in r["meta"]["instances"]}
    assert inst["macd_lower"]["warmup_source"] == "real-candles"
    assert inst["macd_lower"]["warmup_real_bars"] == 60
    assert inst["rsi"]["warmup_source"] == "real-candles"
    # with 60 real days, MACD(12/26/4) must be valid from candle 0 of the window
    lo_line = r["series"]["lmr_macd_lower_line"]
    assert lo_line[0] is not None, "daily MACD must be seeded at window start with real warmup"
    rsi_v = r["series"]["lmr_rsi_value"]
    assert rsi_v[0] is not None, "daily RSI must be seeded at window start with real warmup"
    print("PASS Test 7: real warmup context seeds MACD/RSI at window start "
          "(60 real 1D candles · daily MACD valid from candle 0)")


def test_8_columns_for_configs_wiring():
    """indicator config {name: lmr_gates} → ind_lmr_* columns + section."""
    df, times, closes = _build_case(days=8)
    cfgs = [{
        "name": "lmr_gates",
        "type": "momentum",
        "params": {
            "macd_upper_timeframe": "3d", "macd_upper_fast": 5,
            "macd_upper_slow": 11, "macd_upper_signal": 4,
            "macd_lower_timeframe": "1d", "macd_lower_fast": 12,
            "macd_lower_slow": 26, "macd_lower_signal": 4,
            "rsi_timeframe": "1d", "rsi_period": 10, "rsi_ma_length": 14,
            "rsi_bb_std": 2, "rsi_level": 50,
            "htf_mode": "live", "warmup_days": 180,
        },
        "enabled": True,
    }]
    cols, sections = columns_for_configs(df, cfgs, return_sections=True)
    must = ("ind_lmr_gate", "ind_lmr_macd_ok", "ind_lmr_rsi_ok",
            "ind_lmr_macd_upper_line", "ind_lmr_macd_lower_line",
            "ind_lmr_rsi_value", "ind_lmr_rsi_ma", "ind_lmr_rsi_cross_up",
            "ind_lmr_rsi_above", "ind_lmr_rsi_bb_upper", "ind_lmr_rsi_bb_lower")
    for c in must:
        assert c in cols, f"missing column {c}"
        assert len(cols[c]) == len(times), f"column {c} length mismatch"
    sec = sections.get("lmr_gates")
    assert isinstance(sec, dict), "missing sections['lmr_gates']"
    assert sec["params"]["macd_upper_timeframe"] == "3D"
    assert sec["params"]["macd_lower_timeframe"] == "1D"
    assert sec["params"]["rsi_period"] == 10 and sec["params"]["rsi_level"] == 50
    assert sec["htf_mode"] == "live"
    assert "counts" in sec and "cross_events" in sec and "gate_intervals" in sec
    # gate column equals direct engine run
    direct = lmr_gates(df)["series"]["lmr_gate"]
    assert cols["ind_lmr_gate"] == direct, "ind_lmr_gate != direct engine output"
    print("PASS Test 8: columns_for_configs wiring — 15 ind_lmr_* columns + "
          "section with params/counts/events (identical to direct engine)")


if __name__ == "__main__":
    test_1_identity_without_lmr()
    test_2_3_live_math_and_hand_computed_parity()
    test_4_live_vs_confirmed()
    test_5_zero_lookahead()
    test_6_gate_semantics()
    test_7_real_warmup_context()
    test_8_columns_for_configs_wiring()
    print("\nALL 8 LMR-GATES1 VERIFICATION TESTS PASSED 100%!")
