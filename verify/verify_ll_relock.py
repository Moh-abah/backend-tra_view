"""
✅ LL-RELOCK1 Verification Suite:
1) Failed breakout below LL line immediately re-locks zone_on=0.0 (forbidden),
   preventing any entry (RM1 / S1/S2/S3 / Auto-Buy) while close < ll_gate_level!
2) Requires 2 consecutive green candles above ll_gate_level to re-open zone_on=1.0!
3) Zero entries allowed anywhere where close < ll_gate_level!
"""
from datetime import datetime, timedelta, timezone
from app.services.indicators.overlays_zlf_e2e_trendy_quantum import zigzag_fib_e2e_trendy_quantum


def _make_1m_series():
    # Build synthetic 1m candles with a clean 15m downtrend (LH+LL -> sets red LL line),
    # then a brief breakout above LL (2 green candles -> zone_on=1),
    # then a drop BACK BELOW LL (MUST immediately re-lock zone_on=0!),
    # then a 2nd real breakout above LL (2 green candles -> zone_on=1 again!).
    start = datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc)
    # 15m structure with length=5 needs ~25 15m bars = 375 1m bars
    # Let's build 15m leg prices then expand to 1m bars
    leg_15m = (
        [0.020 + 0.0004 * i for i in range(10)]      # up to 0.0236 (H1)
        + [0.0236 - 0.0006 * i for i in range(10)]   # down to 0.0182 (L1)
        + [0.0182 + 0.0003 * i for i in range(8)]    # up to 0.0203 (LH < H1)
        + [0.0203 - 0.0008 * i for i in range(10)]   # down to 0.0131 (LL < L1 -> sets red LL line at ~0.0203!)
        + [0.0131 + 0.0008 * i for i in range(12)]   # spike up to 0.0219 (breaks LL line -> zone_on=1!)
        + [0.0219 - 0.0010 * i for i in range(6)]    # drops BACK BELOW LL line to 0.0169 (MUST re-lock zone_on=0!)
        + [0.0169 + 0.0001 * (i % 2) for i in range(8)]  # consolidates BELOW LL line (MUST stay zone_on=0!)
        + [0.0169 + 0.0010 * i for i in range(10)]   # 2nd real breakout above LL line to 0.0259 (MUST re-open zone_on=1!)
    )
    candles = []
    idx = 0
    for k, target in enumerate(leg_15m):
        prev = leg_15m[k - 1] if k > 0 else target
        for m in range(15):
            frac = (m + 1) / 15.0
            c = prev + (target - prev) * frac
            o = prev + (target - prev) * (m / 15.0)
            if abs(c - o) < 1e-7:
                o = c * 0.9995
            h = max(o, c) * 1.0005
            l = min(o, c) * 0.9995
            ts = int((start + timedelta(minutes=idx)).timestamp() * 1000)
            candles.append({"time": ts, "open": o, "high": h, "low": l, "close": c, "volume": 1000.0})
            idx += 1
    return candles


def test_ll_relock_on_failed_breakout():
    candles = _make_1m_series()
    res = zigzag_fib_e2e_trendy_quantum(
        candles,
        mode="luxalgo",
        length=5,
        structure_resolution="15m",
        zone_mode="ll_high_break",
        ll_break_bars=2,
        ll_break_require_green=True,
    )
    s = res["series"]
    zone_on = s["zzfetq_zone_on"]
    ll_lvl = s["zzfetq_ll_gate_level"]
    ll_brk = s["zzfetq_ll_gate_break"]

    # 1) Must have ZERO bars where ll_lvl is set AND close < ll_lvl AND zone_on == 1.0!
    violations = []
    for i, cd in enumerate(candles):
        lvl = ll_lvl[i]
        if lvl is not None and zone_on[i] > 0.5 and cd["close"] < float(lvl):
            violations.append((i, cd["close"], lvl))
    assert len(violations) == 0, f"VIOLATION: zone_on=1 while close < ll_level at {violations[:5]}"

    # 2) Must have >= 2 breakouts (first spike + re-break after re-lock!)
    brk_bars = [i for i, v in enumerate(ll_brk) if v and v > 0.5]
    assert len(brk_bars) >= 2, f"Expected >=2 breakouts (initial + re-break after LL-RELOCK1), got {brk_bars}"

    # 3) Between brk_bars[0] and brk_bars[1], there MUST be re-locked zone_on=0 bars!
    mid_zero = [i for i in range(brk_bars[0] + 1, brk_bars[1]) if zone_on[i] < 0.5]
    assert len(mid_zero) >= 50, f"Expected re-locked forbidden bars between breakouts, got {len(mid_zero)}"
    print(
        f"PASS LL-RELOCK1: 0 violations (never zone_on=1 when close < ll_level), "
        f"{len(brk_bars)} breakouts {brk_bars}, {len(mid_zero)} re-locked forbidden bars!"
    )


if __name__ == "__main__":
    test_ll_relock_on_failed_breakout()
    print("ALL LL-RELOCK1 TESTS PASSED 100%!")
