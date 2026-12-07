"""Verification battery for PASS-IF-MISSING1 (Condition.pass_if_missing)."""

import sys
import types
import numpy as np
import pandas as pd

try:
    import yaml  # noqa: F401
except ModuleNotFoundError:
    sys.modules["yaml"] = types.ModuleType("yaml")

from app.services.strategy.schemas import Condition, CompositeCondition, ConditionType, Operator
from app.services.strategy.conditions import ConditionEvaluator


def build_df() -> pd.DataFrame:
    # Bars 0..2: EMA(1500) not formed yet (NaN)
    # Bar 3: EMA(1500) formed = 100.0, close = 105.0, ema500 = 102.0 -> PASS
    # Bar 4: EMA(1500) formed = 100.0, close = 95.0,  ema500 = 102.0 -> FAIL (close < ema1500)
    # Bar 5: EMA(1500) formed = 100.0, close = 105.0, ema500 = 98.0  -> FAIL (ema500 <= ema1500)
    return pd.DataFrame({
        "close": [100.0, 101.0, 102.0, 105.0, 95.0, 105.0],
        "ind_mtfema_value": [np.nan, np.nan, np.nan, 100.0, 100.0, 100.0],
        "ind_zzfetqe_ema_500": [99.0, 100.0, 101.0, 102.0, 102.0, 98.0],
        "ind_zzfetqe_entry_s1": [1.0, 0.0, 1.0, 1.0, 1.0, 1.0],
    })


def test_1_default_backward_compat():
    ev = ConditionEvaluator()
    df = build_df()
    c = Condition(
        type=ConditionType.INDICATOR_VALUE,
        operator=Operator.GREATER_THAN_EQUAL,
        left_value="price:close",
        right_value="indicator:mtf_ema:ind_mtfema_value",
    )
    assert c.pass_if_missing is False
    assert ev.evaluate(c, df, {}, 0) is False
    assert ev.evaluate(c, df, {}, 2) is False
    assert ev.evaluate(c, df, {}, 3) is True
    assert ev.evaluate(c, df, {}, 4) is False
    print("PASS test_1_default_backward_compat")


def test_2_pass_if_missing_warmup():
    ev = ConditionEvaluator()
    df = build_df()
    c = Condition(
        type=ConditionType.INDICATOR_VALUE,
        operator=Operator.GREATER_THAN_EQUAL,
        left_value="price:close",
        right_value="indicator:mtf_ema:ind_mtfema_value",
        pass_if_missing=True,
    )
    # During warmup (NaN): passes!
    assert ev.evaluate(c, df, {}, 0) is True
    assert ev.evaluate(c, df, {}, 1) is True
    assert ev.evaluate(c, df, {}, 2) is True
    # After warmup (finite): strictly enforced!
    assert ev.evaluate(c, df, {}, 3) is True
    assert ev.evaluate(c, df, {}, 4) is False
    print("PASS test_2_pass_if_missing_warmup")


def test_3_composite_and_rule():
    ev = ConditionEvaluator()
    df = build_df()
    rule = CompositeCondition(
        type="and",
        conditions=[
            Condition(
                type=ConditionType.INDICATOR_VALUE,
                operator=Operator.GREATER_THAN,
                left_value="indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s1",
                right_value=0,
                pass_if_missing=False,
            ),
            Condition(
                type=ConditionType.INDICATOR_VALUE,
                operator=Operator.GREATER_THAN_EQUAL,
                left_value="price:close",
                right_value="indicator:mtf_ema:ind_mtfema_value",
                pass_if_missing=True,
            ),
            Condition(
                type=ConditionType.INDICATOR_VALUE,
                operator=Operator.GREATER_THAN,
                left_value="indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_ema_500",
                right_value="indicator:mtf_ema:ind_mtfema_value",
                pass_if_missing=True,
            ),
        ],
    )
    assert ev.evaluate(rule, df, {}, 0) is True   # warmup + s1=1 -> allowed
    assert ev.evaluate(rule, df, {}, 1) is False  # warmup + s1=0 -> blocked by s1
    assert ev.evaluate(rule, df, {}, 2) is True   # warmup + s1=1 -> allowed
    assert ev.evaluate(rule, df, {}, 3) is True   # formed + close>=1500 + ema500>1500 -> allowed
    assert ev.evaluate(rule, df, {}, 4) is False  # formed + close<1500 -> blocked
    assert ev.evaluate(rule, df, {}, 5) is False  # formed + ema500<=1500 -> blocked
    print("PASS test_3_composite_and_rule")


def test_4_json_roundtrip():
    raw = {
        "type": "indicator_value",
        "operator": ">=",
        "left_value": "price:close",
        "right_value": "indicator:mtf_ema:ind_mtfema_value",
        "pass_if_missing": True,
    }
    c = Condition(**raw)
    dumped = c.model_dump()
    assert dumped["pass_if_missing"] is True
    c_default = Condition(**{k: v for k, v in raw.items() if k != "pass_if_missing"})
    assert c_default.pass_if_missing is False
    print("PASS test_4_json_roundtrip")


if __name__ == "__main__":
    test_1_default_backward_compat()
    test_2_pass_if_missing_warmup()
    test_3_composite_and_rule()
    test_4_json_roundtrip()
    print("\nALL 4/4 PASS-IF-MISSING1 TESTS PASSED!")
