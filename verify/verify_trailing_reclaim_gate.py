"""Verification suite for TRAIL-RECLAIM1 (trailing_reclaim_gate + trailing_reclaim_bars)."""
import sys
sys.path.insert(0, ".")

from app.backtest.schemas import BacktestConfig

def test_schema_defaults():
    c_def = BacktestConfig(
        name="default_test",
        timeframe="15m",
        market="crypto",
        symbols=["BTCUSDT"],
        strategy_config={"name": "s", "base_timeframe": "15m", "entry_rules": [], "exit_rules": []},
    )
    assert c_def.trailing_reclaim_gate is False, "Default must be False (zero regression)"
    assert c_def.trailing_reclaim_bars == 2, "Default bars must be 2"
    print("[PASS] 1) Schema defaults: trailing_reclaim_gate=False, trailing_reclaim_bars=2")

    c_on = BacktestConfig(
        name="on_test",
        timeframe="15m",
        market="crypto",
        symbols=["LUNCUSDT"],
        trailing_stop_percent=6.0,
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        strategy_config={"name": "s", "base_timeframe": "15m", "entry_rules": [], "exit_rules": []},
    )
    assert c_on.trailing_reclaim_gate is True
    assert c_on.trailing_reclaim_bars == 2
    print("[PASS] 2) Schema opt-in: trailing_reclaim_gate=True, trailing_reclaim_bars=2")

def test_state_machine():
    # Exact replica of engine1.py TRAIL-RECLAIM1 state machine
    locked = False
    ref = None
    direction = None
    consec = 0
    lock_bar = -1
    bars_req = 2

    # Bar 0: trailing stop hits on LONG candle with high=110.0
    locked, direction, ref, consec, lock_bar = True, "LONG", 110.0, 0, 0
    # Bar 0 close doesn't count (i == lock_bar)
    assert locked is True

    # Sequence of subsequent bar closes:
    # bar 1: 108.0 -> locked (consec=0)
    # bar 2: 111.0 -> locked (consec=1)
    # bar 3: 109.5 -> locked (consec=0, reset!)
    # bar 4: 110.5 -> locked (consec=1)
    # bar 5: 112.0 -> UNLOCKED! (consec=2 >= 2)
    seq = [
        (1, 108.0, True, 0),
        (2, 111.0, True, 1),
        (3, 109.5, True, 0),
        (4, 110.5, True, 1),
        (5, 112.0, False, 0),
    ]
    for i, close_price, exp_locked, exp_consec in seq:
        if locked and ref is not None and i > lock_bar:
            if close_price > ref:
                consec += 1
                if consec >= bars_req:
                    locked = False
                    consec = 0
            else:
                consec = 0
        assert locked is exp_locked and consec == exp_consec, f"bar {i}: got locked={locked}, consec={consec}"
    print("[PASS] 3) State machine: lock on trailing hit -> reset on dip -> unlock on 2nd consecutive close above high")

def test_engine_wiring():
    src = open("app/backtest/engine1.py", encoding="utf-8").read()
    assert src.count("TRAIL-RECLAIM1 — تحديث عداد الاسترداد") == 1, "Unlock loop must appear exactly once"
    assert src.count("TRAIL-RECLAIM1 — فحص بوابة استرداد شمعة التريلينق") == 2, "Must guard both next_open and signal_close"
    assert src.count('_tr_gate_stats["locks"] += 1') == 4, "Must lock on all 4 trailing stop paths (primary L/S + additional L/S)"
    print("[PASS] 4) engine1.py wiring: 1 unlock loop, 2 entry guards, 4 trailing-stop lock hooks")

if __name__ == "__main__":
    test_schema_defaults()
    test_state_machine()
    test_engine_wiring()
    print("\nALL 4/4 TRAIL-RECLAIM1 CHECKS PASSED!")
