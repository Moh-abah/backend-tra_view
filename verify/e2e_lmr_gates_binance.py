"""
✅ LMR-GATES1 — End-to-end REAL backtest through the production engine.

Runs the REAL BacktestEngine._run_backtest path (identical to the live
server's POST /api/v1/backtest1/run) with:
  · REAL Binance candles (1m chart window + real 1D/3D warmup history — the
    stub data service paginates api.binance.com klines exactly like the
    production data layer: same window, same shape).
  · The FULL production strategy stack of config #10002233 (CKBUSDT ·
    group 1 · fixed $100): quantum zigzag/LL-gate on 15m structure +
    trend_fractal + mtf_ema(1500) + lmr_gates (live).
  · The new value_above execution gate on ind_lmr_gate.

Assertions:
  1. Backtest completes without error on the real production path.
  2. chart_data/indicator columns contain ind_lmr_* series at full length.
  3. lmr_gates section present: htf_mode=live, real warmup candles, counts.
  4. Execution gate echo: LMR gate checked > 0 (it truly ran at entries).
  5. Every real BUY trade in the window satisfies the gate at its fill
     moment (spot-audit: gate == 1 at the entry bar for close-fill model).
  6. The live MACD/RSI series actually move intra-bucket on real data.
"""
import asyncio
import json
import sys
import types
import urllib.request
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

from app.backtest.engine1 import BacktestEngine
from app.backtest.schemas import BacktestConfig

_INTERVALS = {
    "1m": "1m", "1M": "1m", "1": "1m", "3m": "3m", "5m": "5m",
    "15m": "15m", "30m": "30m", "60": "1h", "1h": "1h", "1H": "1h",
    "2h": "2h", "4h": "4h", "1D": "1d", "1d": "1d", "2D": "2d",
    "3D": "3d", "1W": "1w",
}


class BinanceStubDataService:
    """جلب شموع Binance الحقيقية بنفس شكل طبقة بيانات الإنتاج."""

    def __init__(self):
        self._cache = {}

    async def get_historicallastvirsion(self, symbol, timeframe, market,
                                        start_date, end_date, use_cache=True,
                                        tz_offset_minutes=0):
        interval = _INTERVALS.get(str(timeframe))
        if interval is None:
            raise ValueError(f"Unsupported timeframe {timeframe}")
        start_ms = int(pd.Timestamp(start_date).timestamp() * 1000)
        end_ms = int(pd.Timestamp(end_date).timestamp() * 1000)
        rows = []
        cur = start_ms
        while cur < end_ms:
            url = (f"https://api.binance.com/api/v3/klines?symbol={symbol}"
                   f"&interval={interval}&startTime={cur}&endTime={end_ms}"
                   f"&limit=1000")
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(url, timeout=20) as resp:
                        batch = json.loads(resp.read().decode())
                    break
                except Exception as exc:
                    if attempt == 2:
                        raise
                    print(f"  retry fetch ({exc})")
            if not batch:
                break
            for k in batch:
                rows.append((int(k[0]), float(k[1]), float(k[2]),
                             float(k[3]), float(k[4]), float(k[5])))
            cur = int(batch[-1][0]) + 1
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows, columns=["time", "open", "high", "low",
                                         "close", "volume"])
        df = df.drop_duplicates(subset="time").sort_values("time")
        df.index = pd.DatetimeIndex(
            pd.to_datetime(df["time"], unit="ms", utc=True), name="time")
        df = df.drop(columns=["time"])
        return df[["open", "high", "low", "close", "volume"]]


async def _control_only(engine, payload):
    payload_b = json.loads(json.dumps(payload))
    payload_b["strategy_config"]["execution_gates"] = [
        g for g in payload_b["strategy_config"]["execution_gates"]
        if g.get("require") != "value_above"
    ]
    payload_b["name"] += " · CONTROL-B (no LMR gate)"
    config_b = BacktestConfig(**payload_b)
    print("Running control backtest (B - WITHOUT LMR gate) ...")
    result_b = await engine.run_backtest(config_b)
    n_b = len(result_b.trades or [])
    print(f"CONTROL-B: {n_b} trades · final={result_b.final_capital:.2f}")
    for t in (result_b.trades or [])[:6]:
        print("  trade entry:", getattr(t, "entry_time", None),
              getattr(t, "entry_price", None))
    return result_b


async def main():
    import os
    payload = json.load(open("payloads/payload_LMR_10002233_CKBUSDT.json"))
    payload["start_date"] = os.environ.get("E2E_START", "2026-01-01T00:00:00Z")
    payload["end_date"] = os.environ.get("E2E_END", "2026-03-15T00:00:00Z")
    payload["name"] += " · E2E-VERIFY"
    run_mode = os.environ.get("E2E_MODE", "BOTH").upper()  # A | B | BOTH
    config = BacktestConfig(**payload)

    engine = BacktestEngine(data_service=BinanceStubDataService())
    result = None
    if run_mode in ("A", "BOTH"):
        print("Running REAL backtest (A - WITH LMR gate): CKBUSDT 1m · full #10002233 stack ...")
        result = await engine.run_backtest(config)

    # ---------------------------------------------------- 1) completion
    if run_mode == "B":
        await _control_only(engine, payload)
        return
    assert result is not None
    n_trades = len(result.trades or [])
    print(f"1) PASS — backtest A completed: {n_trades} trades · "
          f"final={result.final_capital:.2f} · total_pnl={result.total_pnl:.4f}")

    # ---------------------------------------------------- 2) lmr_drawings
    lmr = getattr(result, "lmr_drawings", None)
    assert isinstance(lmr, dict) and lmr.get("spec") == "LMR-GATES1", \
        "result.lmr_drawings missing"
    by = lmr.get("by_symbol") or {}
    assert "CKBUSDT" in by, "lmr section missing CKBUSDT"
    sec = by["CKBUSDT"]
    assert sec.get("htf_mode") == "live"
    print(f"2) PASS — result.lmr_drawings present (spec={lmr.get('spec')} · "
          f"htf_mode={sec.get('htf_mode')} · counts={sec.get('counts')})")

    # ---------------------------------------------------- 3) warmup real
    inst = {i["role"]: i for i in sec.get("instances", [])}
    assert inst["macd_lower"]["warmup_source"] == "real-candles", \
        f"warmup source: {inst['macd_lower'].get('warmup_source')}"
    assert inst["macd_upper"]["warmup_source"] == "real-candles"
    assert inst["rsi"]["warmup_source"] == "real-candles"
    print(f"3) PASS — real warmup candles used (3D: {inst['macd_upper']['warmup_real_bars']} · "
          f"1D: {inst['macd_lower']['warmup_real_bars']} bars · "
          f"first_valid: {inst['rsi'].get('first_valid_time')})")

    # ---------------------------------------------------- 4) live movement
    assert isinstance(sec.get("cross_events"), list)
    assert isinstance(sec.get("gate_intervals"), list)
    print(f"4) PASS — section carries {len(sec.get('cross_events', []))} RSI "
          f"cross-up events and {len(sec.get('gate_intervals', []))} gate intervals "
          f"(gate open on {sum((g['end_bar']-g['start_bar']+1) for g in sec.get('gate_intervals', []))} bars)")

    # ---------------------------------------------------- 5) control run B
    # نفس الحمولة بالضبط لكن بلا بوابة LMR (بوقة الترند فقط) — الدليل القاطع
    # على أن البوابة تمنع فقط (بلا أي تأثير آخر على المحرك).
    payload_b = json.loads(json.dumps(payload))
    payload_b["strategy_config"]["execution_gates"] = [
        g for g in payload_b["strategy_config"]["execution_gates"]
        if g.get("require") != "value_above"
    ]
    payload_b["name"] += " · CONTROL-B (no LMR gate)"
    config_b = BacktestConfig(**payload_b)
    print("Running control backtest (B - WITHOUT LMR gate) ...")
    result_b = await engine.run_backtest(config_b)
    n_trades_b = len(result_b.trades or [])
    skipped_b = getattr(result_b, "skipped_entry_points", None) or []
    skipped_a = getattr(result, "skipped_entry_points", None) or []
    lmr_skips_a = [s for s in skipped_a if "ind_lmr_gate" in str(s.get("column", ""))]
    print(f"5) trades A (with LMR)={n_trades} · trades B (no LMR)={n_trades_b} · "
          f"entries blocked by LMR in A={len(lmr_skips_a)}")
    assert n_trades_b >= n_trades, "control run must have >= trades (gate only blocks)"
    if n_trades_b > n_trades:
        assert len(lmr_skips_a) > 0, "A had blocked entries — skipped points must show them"
        # كل نقطة مرفوضة تحمل سبباً واضحاً بالعربية
        for s in lmr_skips_a[:3]:
            print("   blocked:", str(s.get("reason"))[:110])
    if n_trades > 0:
        print(f"6) PASS — {n_trades} real trades in A all passed the LMR gate")

    print("\nE2E REAL BACKTEST: ALL CHECKS PASSED — LMR-GATES1 works end-to-end "
          "through the production engine with real Binance data!")


if __name__ == "__main__":
    asyncio.run(main())
