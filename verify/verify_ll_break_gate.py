"""End-to-end local verification of LL-BREAK-GATE1 (بوابة تجاوز أدنى قمة LL)
on REAL LUNCUSDT 15m candles (2023-10-20 -> 2023-12-06) + #10002201 config.

Verifies exact match with user's TradingView screenshots:
  - Peak of breaking ZigZag: 0.00007845 at 2023-11-20 04:15 UTC+3 (01:15 UTC)
  - Trough of breaking ZigZag: 0.00006813 at 2023-11-22 01:45 UTC+3 (2023-11-21 22:45 UTC)
  - Breakout candle opening gate: 2023-11-26 08:30 UTC+3 (05:30 UTC)
  - Tests both WITHOUT EMA gate/conditions and WITH #10002201 full EMA conditions.
"""

import asyncio
import copy
import json
import sys
import types
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd

try:
    import yaml  # noqa: F401
except ModuleNotFoundError:
    sys.modules["yaml"] = types.ModuleType("yaml")

from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
    zigzag_fib_e2e_trendy_quantum_ema,
)
from app.services.indicators.overlay_columns import columns_for_configs
from app.backtest.schemas import BacktestConfig

UTC3 = timezone(timedelta(hours=3))
CACHE_DIR = Path(r"C:\Users\MohAbh\.gemini\antigravity\brain\7d561fab-9f5f-4bc0-ba3b-2a8c4f8e2021\scratch")
KLINES_CACHE = CACHE_DIR / "lunc_nov2023_15m.json"
SERVER_BASE = "http://161.97.73.254:8000"


def fmt_utc3(ts_sec: int) -> str:
    if ts_sec > 1e12:
        ts_sec = int(ts_sec // 1000)
    return datetime.fromtimestamp(ts_sec, tz=UTC3).strftime("%Y-%m-%d %H:%M UTC+3")


def fetch_lunc_15m_klines() -> list:
    if KLINES_CACHE.exists():
        return json.loads(KLINES_CACHE.read_text(encoding="utf-8"))
    start_ms = int(datetime(2023, 10, 10, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime(2023, 12, 6, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    candles = []
    cur = start_ms
    while cur < end_ms:
        url = (
            f"https://api.binance.com/api/v3/klines?symbol=LUNCUSDT&interval=15m"
            f"&startTime={cur}&endTime={end_ms}&limit=1000"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "TR-Verify/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        if not rows:
            break
        for r in rows:
            candles.append({
                "time": int(r[0] // 1000),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[5]),
            })
        cur = int(rows[-1][0]) + 15 * 60 * 1000
        if len(rows) < 1000:
            break
    KLINES_CACHE.write_text(json.dumps(candles), encoding="utf-8")
    return candles


def main():
    # 0) Check #10002201 status on live server
    try:
        st_2201 = json.loads(
            urllib.request.urlopen(f"{SERVER_BASE}/api/v1/backtest1/status/10002201", timeout=20).read().decode("utf-8")
        )
        print(f"[SERVER #10002201] state={st_2201.get('state')} stats={st_2201.get('summary_stats')}")
    except Exception as e:
        print(f"[SERVER #10002201] info skipped: {e}")

    candles = fetch_lunc_15m_klines()
    print(f"Loaded {len(candles)} real LUNCUSDT 15m candles ({fmt_utc3(candles[0]['time'])} -> {fmt_utc3(candles[-1]['time'])})")

    # 1) Test indicator directly: hh_hl vs ll_high_break (WITHOUT EMA gate)
    res_hh = zigzag_fib_e2e_trendy_quantum_ema(
        candles,
        mode="luxalgo",
        length=100,
        trend_periods=[7, 15, 25],
        trend_gate="none",
        zone_gate=["s1", "s2", "s3"],
        ema_lengths=[50, 100, 200, 350, 500],
        ema_resolution="60",
        ema_gate="none",
        zone_mode="hh_hl",
    )
    res_ll_no_ema = zigzag_fib_e2e_trendy_quantum_ema(
        candles,
        mode="luxalgo",
        length=100,
        trend_periods=[7, 15, 25],
        trend_gate="none",
        zone_gate=["s1", "s2", "s3"],
        ema_lengths=[50, 100, 200, 350, 500],
        ema_resolution="60",
        ema_gate="none",
        zone_mode="ll_high_break",
    )
    res_ll_with_ema = zigzag_fib_e2e_trendy_quantum_ema(
        candles,
        mode="luxalgo",
        length=100,
        trend_periods=[7, 15, 25],
        trend_gate="none",
        zone_gate=["s1", "s2", "s3"],
        ema_lengths=[50, 100, 200, 350, 500],
        ema_resolution="60",
        ema_gate=["s1", "s2", "s3"],
        zone_mode="ll_high_break",
    )

    ll_sec = res_ll_no_ema["ll_break_gate"]
    assert ll_sec["enabled"] is True
    assert ll_sec["zone_mode"] == "ll_high_break"
    print("\n=== LL-BREAK-GATE1 COUNTS (LUNCUSDT Oct10->Dec06 2023) ===")
    print(json.dumps(ll_sec["counts"], ensure_ascii=False, indent=2))

    print("\n=== LL-BREAK-GATE1 RESISTANCE LINES ===")
    target_line = None
    for ln in ll_sec["lines"]:
        st_s = fmt_utc3(ln["start_time"])
        lo_s = fmt_utc3(ln["low_time"])
        br_s = fmt_utc3(ln["break_time"]) if ln["break_time"] else "None"
        print(
            f"  Line #{ln['id']}: price={ln['price']:.8f} ({st_s}) | low={ln['low_price']:.8f} ({lo_s}) "
            f"| status={ln['status']:10s} | break={br_s} (px={ln['break_price']})"
        )
        if abs(ln["price"] - 0.00007845) < 1e-8 and abs(ln["low_price"] - 0.00006813) < 1e-8:
            target_line = ln

    assert target_line is not None, "Expected exact resistance line 0.00007845 / low 0.00006813!"
    assert target_line["status"] == "broken", f"Expected status='broken', got {target_line['status']}"
    br_utc3 = fmt_utc3(target_line["break_time"])
    st_utc3 = fmt_utc3(target_line["start_time"])
    lo_utc3 = fmt_utc3(target_line["low_time"])
    print("\n=== EXACT SCREENSHOT MATCH CHECK ===")
    print(f"  Peak time   : {st_utc3} | price={target_line['price']:.8f} (expected 2023-11-20 04:15 UTC+3, 0.00007845)")
    print(f"  Low time    : {lo_utc3} | price={target_line['low_price']:.8f} (expected 2023-11-22 01:45 UTC+3, 0.00006813)")
    print(f"  Breakout    : {br_utc3} | close={target_line['break_price']:.8f} (expected 2023-11-26 08:30 UTC+3)")
    assert st_utc3 == "2023-11-20 04:15 UTC+3", f"Peak time mismatch: {st_utc3}"
    assert lo_utc3 == "2023-11-22 01:45 UTC+3", f"Low time mismatch: {lo_utc3}"
    assert br_utc3 == "2023-11-26 08:30 UTC+3", f"Breakout time mismatch: {br_utc3}"
    print("  [PASS] 100% BIT-FOR-BIT MATCH WITH USER'S TRADINGVIEW SCREENSHOTS!")

    # Compare entries in Nov 26 -> Dec 05 between hh_hl, ll_high_break (no EMA), ll_high_break (with EMA)
    def count_entries_window(res, start_s="2023-11-26 08:30", end_s="2023-12-05 23:59"):
        ser = res["series"]
        e_arr = ser["zzfetqe_entry"]
        hits = []
        for idx, val in enumerate(e_arr):
            if val and float(val) > 0:
                ts_s = fmt_utc3(candles[idx]["time"])
                if start_s <= ts_s[:16] <= end_s:
                    hits.append((ts_s, candles[idx]["close"]))
        return hits

    hits_hh = count_entries_window(res_hh)
    hits_ll_no_ema = count_entries_window(res_ll_no_ema)
    hits_ll_with_ema = count_entries_window(res_ll_with_ema)
    print(f"\n=== ENTRIES IN RALLY WINDOW (2023-11-26 08:30 -> 2023-12-05 UTC+3) ===")
    print(f"  hh_hl (old gate, no EMA)        : {len(hits_hh)} entries -> first={hits_hh[0] if hits_hh else None}")
    print(f"  ll_high_break (NEW, no EMA)     : {len(hits_ll_no_ema)} entries -> first={hits_ll_no_ema[0] if hits_ll_no_ema else None}")
    print(f"  ll_high_break (NEW, with EMA)   : {len(hits_ll_with_ema)} entries -> first={hits_ll_with_ema[0] if hits_ll_with_ema else None}")
    assert len(hits_ll_no_ema) > 0, "Expected entries in ll_high_break (no EMA) after Nov 26 08:30!"
    assert len(hits_ll_with_ema) > 0, "Expected entries in ll_high_break (with EMA) after Nov 26 08:30!"

    # 2) Verify compute_overlay_columns returns ind_zzfetqe_ll_gate_* AND sections["ll_break_gate"]
    cols, secs = columns_for_configs(
        candles,
        [{
            "name": "zigzag_fib_e2e_trendy_quantum_ema",
            "enabled": True,
            "params": {
                "mode": "luxalgo",
                "length": 100,
                "trend_gate": "none",
                "zone_gate": ["s1", "s2", "s3"],
                "zone_mode": "ll_high_break",
                "ema_gate": "none",
            },
        }],
        return_sections=True,
    )
    for col_name in (
        "ind_zzfetqe_ll_gate_level",
        "ind_zzfetqe_ll_gate_low",
        "ind_zzfetqe_ll_gate_on",
        "ind_zzfetqe_ll_gate_break",
    ):
        assert col_name in cols, f"Missing column {col_name}"
        assert len(cols[col_name]) == len(candles)
    assert "ll_break_gate" in secs, "Missing ll_break_gate in indicator_sections!"
    assert secs["ll_break_gate"]["enabled"] is True
    assert len(secs["ll_break_gate"]["lines"]) > 0
    assert len(secs["ll_break_gate"]["zones"]) > 0
    assert len(secs["ll_break_gate"]["breakouts"]) > 0
    print("\n[PASS] compute_overlay_columns + sections['ll_break_gate'] verified!")

    # 3) Verify full BacktestEngine local execution (both WITHOUT EMA and WITH #10002201 EMA)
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

    from app.backtest.engine1 import BacktestEngine

    df = pd.DataFrame(candles)
    df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("timestamp")[["open", "high", "low", "close", "volume"]]

    def build_cfg(with_ema: bool) -> BacktestConfig:
        ind_params = {
            "mode": "luxalgo",
            "length": 100,
            "touch_level": 0.618,
            "trend_periods": [7, 15, 25],
            "trend_confirm": "majority",
            "trend_gate": "none",
            "zone_gate": ["s1", "s2", "s3"],
            "zone_mode": "ll_high_break",
            "ema_lengths": [50, 100, 200, 350, 500],
            "ema_resolution": "60",
            "ema_source": "close",
            "ema_offset": 0,
            "ema_gate": ["s1", "s2", "s3"] if with_ema else "none",
            "struct_reversal_pct": 22,
        }
        entry_rules = []
        for s_num, w in ((1, 0.34), (2, 0.33), (3, 0.33)):
            conds = [{
                "type": "indicator_value",
                "operator": ">",
                "left_value": f"indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s{s_num}",
                "right_value": 0,
            }]
            if with_ema:
                conds.extend([
                    {
                        "type": "indicator_value",
                        "operator": ">=",
                        "left_value": "price:close",
                        "right_value": "indicator:mtf_ema:ind_mtfema_value",
                        "pass_if_missing": True,
                    },
                    {
                        "type": "indicator_value",
                        "operator": ">",
                        "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_ema_500",
                        "right_value": "indicator:mtf_ema:ind_mtfema_value",
                        "pass_if_missing": True,
                    },
                ])
            entry_rules.append({
                "name": f"LL-BREAK S{s_num}",
                "condition": {"type": "and", "conditions": conds} if len(conds) > 1 else conds[0],
                "position_side": "long",
                "weight": w,
                "enabled": True,
            })

        indicators = [
            {
                "name": "zigzag_fib_e2e_trendy_quantum_ema",
                "type": "support_resistance",
                "params": ind_params,
                "enabled": True,
                "timeframe": "15m",
            }
        ]
        if with_ema:
            indicators.append({
                "name": "mtf_ema",
                "type": "trend",
                "params": {"length": 1500, "source": "close", "offset": 0, "resolution": "60"},
                "enabled": True,
                "timeframe": "15m",
            })

        return BacktestConfig(
            name=f"LOCAL TEST LL-BREAK ({'WITH EMA' if with_ema else 'NO EMA'})",
            symbol="LUNCUSDT",
            symbols=["LUNCUSDT"],
            timeframe="15m",
            initial_capital=300.0,
            position_sizing="fixed_usd",
            position_size_usd=100.0,
            position_size_percent=100.0,
            max_positions=3,
            pyramid_only_in_profit=True,
            commission_rate=0.0,
            slippage_percent=0.0,
            take_profit_splits=[
                {"gain_percent": 5.0, "size_percent": 70.0, "name": "TP1 +5% (70%)"},
                {"gain_percent": 10.0, "size_percent": 10.0, "name": "TP2 +10% (10%)"},
                {"gain_percent": 15.0, "size_percent": 10.0, "name": "TP3 +15% (10%)"},
            ],
            trailing_stop_percent=6.0,
            trailing_reclaim_gate=True,
            trailing_reclaim_bars=2,
            trailing_reclaim_initial_usd=10.0,
            trailing_reclaim_boosted_usd=100.0,
            strategy_config={
                "name": "LL-BREAK-GATE1 Local Test",
                "version": "1.0.0",
                "base_timeframe": "15m",
                "position_side": "long",
                "indicators": indicators,
                "entry_rules": entry_rules,
                "exit_rules": [{
                    "name": "LL+LH Zone Exit",
                    "condition": {
                        "type": "indicator_value",
                        "operator": ">",
                        "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_zone_exit",
                        "right_value": 0,
                    },
                    "exit_type": "signal_exit",
                    "enabled": True,
                }],
                "filter_rules": [],
            },
        )

    class _LocalDataService:
        async def get_historical_data(self, *args, **kwargs):
            return df.copy()

        async def get_historicallastvirsion(self, *args, **kwargs):
            return df.copy()

        async def get_market_data(self, *args, **kwargs):
            return df.copy()

    async def run_local():
        for label, with_ema in (("WITHOUT EMA", False), ("WITH #10002201 EMA", True)):
            eng = BacktestEngine(_LocalDataService())
            cfg = build_cfg(with_ema=with_ema)
            res = await eng.run_backtest(cfg)
            ll_draw = res.ll_gate_drawings
            assert ll_draw is not None, f"ll_gate_drawings is None for {label}!"
            sym_ll = ll_draw["by_symbol"]["LUNCUSDT"]
            assert sym_ll["enabled"] is True
            assert len(sym_ll["lines"]) >= 1
            assert len(sym_ll["zones"]) >= 1
            assert len(sym_ll["breakouts"]) >= 1
            nov26_trades = [
                t for t in res.trades
                if t.entry_time is not None and str(t.entry_time) >= "2023-11-26"
            ]
            print(
                f"\n[LOCAL BACKTEST {label}] trades={res.total_trades} (after Nov 26: {len(nov26_trades)}) "
                f"| pnl=${res.total_pnl:+.2f} ({res.total_pnl_percent:+.2f}%) | WR={res.win_rate:.1f}% "
                f"| DD={res.max_drawdown_percent:.2f}% | ll_lines={len(sym_ll['lines'])} breakouts={len(sym_ll['breakouts'])}"
            )
            for t in nov26_trades[:6]:
                print(
                    f"    TRADE entry={str(t.entry_time)[:16]} @ {t.entry_price:.8f} -> "
                    f"exit={str(t.exit_time)[:16]} @ {t.exit_price:.8f} | pnl=${(t.pnl or 0):+.2f} | {t.exit_reason}"
                )
            assert len(nov26_trades) > 0, f"Expected trades after Nov 26 breakout for {label}!"

    asyncio.run(run_local())
    print("\nALL LL-BREAK-GATE1 END-TO-END LOCAL TESTS PASSED 100%!")


if __name__ == "__main__":
    main()
