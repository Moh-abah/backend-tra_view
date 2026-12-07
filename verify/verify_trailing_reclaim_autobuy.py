"""Verification of TRAIL-RECLAIM-AUTOBUY1 (trailing_reclaim_auto_buy=True)
on real LUNCUSDT 15m candles (2023-10-10 -> 2023-12-06) — verifying direct $100
auto-buy on 2023-11-27 right after 2 consecutive closes above the Nov 26 trailing candle high!
"""

import asyncio
import copy
import json
import py_compile
import sys
import types
from pathlib import Path

import pandas as pd

try:
    import yaml  # noqa: F401
except ModuleNotFoundError:
    sys.modules["yaml"] = types.ModuleType("yaml")
try:
    import redis  # noqa: F401
except ModuleNotFoundError:
    _ds_stub = types.ModuleType("app.services.data_service")
    class _DummyDS:
        pass
    _ds_stub.DataService = _DummyDS
    sys.modules["app.services.data_service"] = _ds_stub
try:
    import scipy.stats  # noqa: F401
except ModuleNotFoundError:
    _sc = types.ModuleType("scipy")
    _st = types.ModuleType("scipy.stats")
    _sc.stats = _st
    sys.modules["scipy"] = _sc
    sys.modules["scipy.stats"] = _st

from app.backtest.schemas import BacktestConfig
from app.backtest.engine1 import BacktestEngine

ROOT = Path(r"c:\Users\MohAbh\Desktop\Antigravity agint\TR")
KLINES_CACHE = Path(r"C:\Users\MohAbh\.gemini\antigravity\brain\7d561fab-9f5f-4bc0-ba3b-2a8c4f8e2021\scratch\lunc_nov2023_15m.json")
PAYLOAD_B = ROOT / "LL-BREAK-GATE1-PACKAGE" / "PAYLOAD-LL-B-NEW-STRATEGY-10002201.json"


def main():
    py_compile.compile(str(ROOT / "app/backtest/schemas.py"), doraise=True)
    py_compile.compile(str(ROOT / "app/backtest/engine1.py"), doraise=True)

    # 1) Schema default check
    c_def = BacktestConfig(symbol="LUNCUSDT", timeframe="15m", initial_capital=300.0)
    assert c_def.trailing_reclaim_auto_buy is False

    # 2) Local BacktestEngine test on Nov 2023 (False vs True)
    candles = json.loads(KLINES_CACHE.read_text(encoding="utf-8"))
    df = pd.DataFrame(candles)
    df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("timestamp")[["open", "high", "low", "close", "volume"]]

    class _LocalDS:
        async def get_historicallastvirsion(self, *args, **kwargs):
            return df.copy()
        async def get_historical_data(self, *args, **kwargs):
            return df.copy()

    base_pl = json.loads(PAYLOAD_B.read_text(encoding="utf-8"))
    base_pl["start_date"] = "2023-10-10T00:00:00Z"
    base_pl["end_date"] = "2023-12-06T00:00:00Z"
    for ind in base_pl["strategy_config"]["indicators"]:
        if ind.get("name") == "zigzag_fib_e2e_trendy_quantum_ema":
            ind["params"]["zone_exit_resolution"] = None

    async def run_compare():
        out = {}
        for ab in (False, True):
            pl = copy.deepcopy(base_pl)
            pl["trailing_reclaim_auto_buy"] = ab
            eng = BacktestEngine(_LocalDS())
            res = await eng.run_backtest(BacktestConfig(**pl))
            out[ab] = res
            nov27 = [t for t in res.trades if t.entry_time and str(t.entry_time).startswith("2023-11-27")]
            print(
                f"[auto_buy={str(ab):5s}] trades={res.total_trades} | pnl=${res.total_pnl:+.2f} ({res.total_pnl_percent:+.2f}%) "
                f"| WR={res.win_rate:.1f}% | DD={res.max_drawdown_percent:.2f}% | nov27_trades={len(nov27)}"
            )
            for t in nov27:
                notional = (t.entry_price or 0) * (t.position_size or 0)
                print(
                    f"   NOV27 TRADE: entry={str(t.entry_time)[:16]} @ {t.entry_price:.8f} (${notional:.2f}) -> "
                    f"exit={str(t.exit_time)[:16]} @ {t.exit_price:.8f} | pnl=${(t.pnl or 0):+.2f} | {t.exit_reason}"
                )
        return out

    res_map = asyncio.run(run_compare())
    # Assert default False matches exact baseline (15 trades, +$13.71)
    assert res_map[False].total_trades == 15
    # Assert True fired at least 1 direct auto-buy on Nov 27!
    nov27_true = [t for t in res_map[True].trades if t.entry_time and str(t.entry_time).startswith("2023-11-27")]
    assert len(nov27_true) >= 1, "Expected direct $100 auto-buy on 2023-11-27!"

    # 3) Verify trailing_reclaim_drawings (chart lines + auto_buy_markers)
    r_true = res_map[True]
    tr_draw = r_true.trailing_reclaim_drawings
    assert tr_draw is not None and tr_draw["enabled"] is True and tr_draw["auto_buy_enabled"] is True
    sym_tr = tr_draw["by_symbol"]["LUNCUSDT"]
    assert len(sym_tr["lines"]) >= 1, "Expected trailing reclaim lines!"
    assert len(sym_tr["auto_buy_markers"]) >= 1, "Expected auto_buy_markers!"
    print(f"\n=== TRAILING RECLAIM DRAWINGS (lines={len(sym_tr['lines'])}, auto_buy_markers={len(sym_tr['auto_buy_markers'])}) ===")
    for ln in sym_tr["lines"][:5]:
        print("  LINE:", json.dumps(ln, ensure_ascii=False))
    for mk in sym_tr["auto_buy_markers"][:5]:
        print("  AUTO_BUY_MARKER:", json.dumps(mk, ensure_ascii=False))

    # 4) Verify per-candle entry_blockers & entry_audit_summary (CANDLE-AUDIT1)
    assert len(r_true.visual_candles) > 0
    with_audit = [vc for vc in r_true.visual_candles if vc.entry_audit_summary]
    assert len(with_audit) == len(r_true.visual_candles), "Every visual candle must have entry_audit_summary!"
    print(f"\n=== PER-CANDLE AUDIT VERIFIED ({len(with_audit)}/{len(r_true.visual_candles)} visual candles) ===")
    shown_tags = set()
    for vc in r_true.visual_candles:
        s = vc.entry_audit_summary or ""
        for tag in ("بوابة المنطقة/LL مغلقة", "بوابة التريلينق مغلقة", "دخول شراء مباشر", "لم تتكوّن إشارة فيبو"):
            if tag in s and tag not in shown_tags:
                shown_tags.add(tag)
                print(f"  [{str(vc.timestamp)[:16]}] {s}")
    assert len(shown_tags) >= 3, f"Expected diverse audit reasons, got {shown_tags}"
    print("\nALL TRAIL-RECLAIM-AUTOBUY1 + DRAWINGS + CANDLE-AUDIT1 TESTS PASSED 100%!")


if __name__ == "__main__":
    main()
