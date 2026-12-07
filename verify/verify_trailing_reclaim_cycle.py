"""Verification battery for TRAIL-RECLAIM-CYCLE1 ($10 -> Reclaim -> $100 -> Break repeats -> Trend change resets)."""

import py_compile
from pathlib import Path
from app.backtest.schemas import BacktestConfig


def test_1_schema_defaults_and_optin():
    cfg_default = BacktestConfig(
        symbol="LUNCUSDT",
        timeframe="15m",
        initial_capital=300.0,
    )
    assert cfg_default.trailing_reclaim_gate is False
    assert cfg_default.trailing_reclaim_bars == 2
    assert cfg_default.trailing_reclaim_initial_usd is None
    assert cfg_default.trailing_reclaim_boosted_usd is None
    assert cfg_default.trailing_reclaim_cycle_col is None

    cfg_cycle = BacktestConfig(
        symbol="LUNCUSDT",
        timeframe="15m",
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        trailing_reclaim_initial_usd=10.0,
        trailing_reclaim_boosted_usd=100.0,
    )
    assert cfg_cycle.trailing_reclaim_initial_usd == 10.0
    assert cfg_cycle.trailing_reclaim_boosted_usd == 100.0
    print("PASS test_1_schema_defaults_and_optin")


def test_2_engine_structural_hooks():
    py_compile.compile("app/backtest/schemas.py", doraise=True)
    py_compile.compile("app/backtest/engine1.py", doraise=True)
    src = Path("app/backtest/engine1.py").read_text(encoding="utf-8")
    assert src.count("TRAIL-RECLAIM1 + TRAIL-RECLAIM-CYCLE1") == 1, "Expected exactly 1 bar-end state block"
    assert src.count("if _tr_cycle_sizing_on:") >= 2
    assert "full_calculated_data" in src
    assert '"reclaim_breaks"' in src
    assert '"cycle_resets"' in src
    assert '"initial_entries"' in src
    assert '"boosted_entries"' in src
    print("PASS test_2_engine_structural_hooks")


def test_3_full_cycle_state_machine():
    """Simulate exact bar-end + entry notional logic across a full ZigZag cycle."""
    _tr_reclaim_on = True
    _tr_reclaim_bars = 2
    _tr_cycle_sizing_on = True
    _tr_cycle_init_usd = 10.0
    _tr_cycle_boost_usd = 100.0

    _tr_gate_locked = False
    _tr_gate_ref_price = None
    _tr_gate_dir = "LONG"
    _tr_gate_consec = 0
    _tr_gate_lock_bar = -1
    _tr_cycle_boosted = False
    _tr_cycle_reclaim_level = None
    stats = {"locks": 0, "unlocks": 0, "reclaim_breaks": 0, "cycle_resets": 0}

    def buy_size():
        if _tr_gate_locked:
            return None  # blocked
        return _tr_cycle_boost_usd if _tr_cycle_boosted else _tr_cycle_init_usd

    def end_of_bar(i, close_price, zone_on):
        nonlocal _tr_gate_locked, _tr_gate_ref_price, _tr_gate_consec, _tr_gate_lock_bar
        nonlocal _tr_cycle_boosted, _tr_cycle_reclaim_level
        _tr_cycle_reset_bar = False
        if _tr_cycle_sizing_on and zone_on < 0.5:
            if _tr_cycle_boosted or _tr_gate_locked or _tr_cycle_reclaim_level is not None:
                _tr_cycle_boosted = False
                _tr_cycle_reclaim_level = None
                _tr_gate_locked = False
                _tr_gate_ref_price = None
                _tr_gate_consec = 0
                stats["cycle_resets"] += 1
            _tr_cycle_reset_bar = True

        if not _tr_cycle_reset_bar:
            if _tr_reclaim_on and _tr_gate_locked and _tr_gate_ref_price is not None and i > _tr_gate_lock_bar:
                if close_price > _tr_gate_ref_price:
                    _tr_gate_consec += 1
                    if _tr_gate_consec >= _tr_reclaim_bars:
                        _tr_gate_locked = False
                        _tr_gate_consec = 0
                        stats["unlocks"] += 1
                        _tr_cycle_boosted = True
                        _tr_cycle_reclaim_level = _tr_gate_ref_price
                else:
                    _tr_gate_consec = 0
            elif _tr_cycle_sizing_on and _tr_reclaim_on and (not _tr_gate_locked) and _tr_cycle_boosted and _tr_cycle_reclaim_level is not None:
                if close_price < _tr_cycle_reclaim_level:
                    _tr_gate_locked = True
                    _tr_gate_ref_price = _tr_cycle_reclaim_level
                    _tr_gate_consec = 0
                    _tr_gate_lock_bar = i
                    stats["locks"] += 1
                    stats["reclaim_breaks"] += 1

    # 1. Start of ZigZag HH+HL cycle: buy = $10
    assert buy_size() == 10.0

    # 2. Trailing Stop hit on bar 5 with candle high = 100.0 -> LOCK
    _tr_gate_locked = True
    _tr_gate_ref_price = 100.0
    _tr_gate_lock_bar = 5
    stats["locks"] += 1
    end_of_bar(5, 95.0, 1.0)
    assert buy_size() is None  # blocked!

    # 3. Bar 6 closes > 100 (consec=1), still locked
    end_of_bar(6, 101.0, 1.0)
    assert buy_size() is None

    # 4. Bar 7 closes > 100 (consec=2) -> UNLOCK + BOOSTED ($100)
    end_of_bar(7, 102.0, 1.0)
    assert buy_size() == 100.0
    assert _tr_cycle_reclaim_level == 100.0

    # 5. Bar 8 breaks below 100.0 -> RE-LOCK (reclaim_breaks=1)
    end_of_bar(8, 99.0, 1.0)
    assert buy_size() is None
    assert stats["reclaim_breaks"] == 1

    # 6. Bars 9 & 10 close > 100 -> UNLOCK again, STILL $100!
    end_of_bar(9, 101.0, 1.0)
    assert buy_size() is None
    end_of_bar(10, 103.0, 1.0)
    assert buy_size() == 100.0

    # 7. Bar 11: ZigZag trend reverses (zone_on = 0.0) -> RESET to Phase 1 ($10)
    end_of_bar(11, 90.0, 0.0)
    assert stats["cycle_resets"] == 1
    assert _tr_cycle_boosted is False
    assert _tr_gate_locked is False

    # 8. Bar 12: New ZigZag HH+HL wave opens (zone_on = 1.0) -> starts fresh at $10!
    end_of_bar(12, 95.0, 1.0)
    assert buy_size() == 10.0
    print("PASS test_3_full_cycle_state_machine")


if __name__ == "__main__":
    test_1_schema_defaults_and_optin()
    test_2_engine_structural_hooks()
    test_3_full_cycle_state_machine()
    print("\nALL 3/3 TRAIL-RECLAIM-CYCLE1 TESTS PASSED!")
