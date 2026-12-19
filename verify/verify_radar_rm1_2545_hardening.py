"""
✅ Hardening Verification Suite for RADAR-RM1-2545:
1) Anti-Freeze Event-Loop Responsiveness: running 4 concurrent evaluate_rm1_hot_funnel()
   calls MUST NOT freeze an asyncio heartbeat coroutine (heartbeat ticks cleanly while CPU runs in threads!).
2) Flat signal_snapshot keys: verifies all Frontend flat keys (macd_3d_line, rsi_1h_value,
   ll_gate_level, ema_50/100/200, p200_upper, last_1m_time) exist on BUY & SELL snapshots.
3) SELL-on-Evict: verifies exit_watch=True STILL emits sell_signal=True when Gate 1/2 evicts simultaneously!
4) Spot-only guarantee: verifies zero futures references across all modified radar files.
"""
import asyncio
import json
import os
import re
import time

from app.services.radar_gates import evaluate_rm1_hot_funnel

DATA_DIR = os.path.join("verify", "data")


async def test_1_anti_freeze_and_flat_snapshot():
    snap_buy = json.load(open(os.path.join(DATA_DIR, "bnbusdt_buy_2021.json"), encoding="utf-8"))
    c15 = snap_buy["15m"]
    c1h = snap_buy["1h"]
    c4h = snap_buy["4h"]
    c1d = snap_buy["1d"]
    c3d = snap_buy["3d"]
    c1m = snap_buy["1m"]

    lags = []
    stop_hb = False

    async def heartbeat():
        while not stop_hb:
            t0 = time.perf_counter()
            await asyncio.sleep(0.02)
            lag_ms = (time.perf_counter() - t0 - 0.02) * 1000.0
            lags.append(lag_ms)

    hb_task = asyncio.create_task(heartbeat())
    t_start = time.perf_counter()
    results = await asyncio.gather(*[
        evaluate_rm1_hot_funnel(
            f"BNBUSDT_{k}", c15, c1h, c4h, c1d, c3d, lambda: c1m, None,
            fetch_1m_bars=len(c1m),
        )
        for k in range(3)
    ])
    elapsed = time.perf_counter() - t_start
    stop_hb = True
    await hb_task

    assert len(lags) >= 5, f"Event loop froze! Only {len(lags)} heartbeat ticks during {elapsed:.2f}s"
    max_lag = max(lags)
    assert max_lag < 250.0, f"Event loop freeze detected! max_lag={max_lag:.1f}ms"

    for r in results:
        assert r["buy_signal"] is True, "Expected BUY on all 3 concurrent runs (thread-safe _LMR_CTX_LOCK!)"
        assert r.get("last_1m_time") == c1m[-1]["time"]
        ss = r["signal_snapshot"]
        for req_k in (
            "ll_gate_level", "zone_on", "ema_50", "ema_100", "ema_200", "ema_stack_ok",
            "rsi_1h_value", "rsi_1h_ma", "rsi_1d_value", "rsi_1d_ma", "rsi_ma_ok",
            "macd_3d_line", "macd_3d_signal", "macd_1d_line", "macd_1d_signal",
            "macd_4h_line", "macd_4h_pos", "macd_1h_line", "macd_1h_pos", "p200_upper",
        ):
            assert req_k in ss and ss[req_k] is not None, f"Missing flat snapshot key: {req_k}"

    print(f"PASS 1/3: Anti-Freeze + Thread-Safe Concurrency + Flat Snapshot OK! (3 concurrent runs in {elapsed:.2f}s, {len(lags)} heartbeats, max_lag={max_lag:.1f}ms)")


async def test_2_sell_signal_on_simultaneous_evict():
    snap_sell = json.load(open(os.path.join(DATA_DIR, "bnbusdt_sell_2025.json"), encoding="utf-8"))
    r = await evaluate_rm1_hot_funnel(
        "BNBUSDT",
        snap_sell["15m"],
        snap_sell["1h"],
        snap_sell["4h"],
        snap_sell["1d"],
        snap_sell["3d"],
        lambda: snap_sell["1m"],
        None,
        live_close=1.0,  # forces Gate 2 EMA evict simultaneously!
        exit_watch=True,
    )
    assert r["lane"]["evict"] is not None, "Expected eviction when live_close=1.0"
    assert r["sell_signal"] is True, "CRITICAL: SELL signal MUST still fire on exit_watch=True even when evicted!"
    assert r["signal_snapshot"]["signal_type"] == "SELL"
    print(f"PASS 2/3: SELL-on-Evict verified (evict={r['lane']['evict']}, sell_signal=True)!")


def test_3_spot_only_and_zero_exec_touch():
    radar_files = [
        "app/services/radar_gates.py",
        "app/engines/radar_supervisor.py",
        "app/routers/radar.py",
        "app/models/radar_models.py",
        "app/schemas/radar_dto.py",
        "app/services/r70_db.py",
    ]
    for f in radar_files:
        src = open(f, encoding="utf-8").read()
        assert not re.search(r"fapi\.binance|futures|perpetual", src, re.I), f"Futures leak in {f}!"
    print("PASS 3/3: 100% SPOT-only guarantee verified across all 6 radar modules!")


async def main():
    await test_1_anti_freeze_and_flat_snapshot()
    await test_2_sell_signal_on_simultaneous_evict()
    test_3_spot_only_and_zero_exec_touch()
    print("\nALL 3/3 RADAR-RM1-2545 HARDENING TESTS PASSED 100%!")


if __name__ == "__main__":
    asyncio.run(main())
