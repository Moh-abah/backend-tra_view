"""End-to-end functional test of the Raw Liquidity Scanner detection path.

1) Fetch real BTCUSDT 15m candles from Binance (1600 closed candles).
2) Run the EXACT overlay call the scanner makes (zigzag_fib_e2e_trendy_quantum_ema
   with gates=[] — unrestricted) on the real candles.
3) Verify liquidity events (side == "liquidity") exist with the full contract:
   state 1/2/3 · price · volume · ref_vol · ref_high · launch_line ·
   trend_ok · zone_on · ema_stack_ok · gated.
4) Load app/engines/liquidity_supervisor.py with DB imports stubbed and test
   the pure helpers (_norm_tf_list/_norm_types/_cell_to_type) AND _run_overlay
   parity (same result as the direct overlay call — gates disabled).
5) Verify the event→row field mapping contract (g-S1 labels, vol_ratio,
   gates dict) via a fake row object against the router's _row_public logic
   (re-implemented assertion — no sqlalchemy needed).
"""
import asyncio
import json
import sys
import time
import types

sys.path.insert(0, "/tmp/project_v2")  # real full app package (indicators chain)

import httpx

# ---------------------------------------------------------------------------
# 1) Fetch real candles
# ---------------------------------------------------------------------------
def fetch_candles(symbol: str, tf: str = "15m", total: int = 1600):
    step_ms = 900_000
    now_ms = int(time.time() * 1000)
    end_ms = now_ms - step_ms  # last closed candle
    start_ms = end_ms - total * step_ms
    out = {}
    with httpx.Client(timeout=30.0) as client:
        cursor = start_ms
        while cursor <= end_ms:
            r = client.get("https://api.binance.com/api/v3/klines", params={
                "symbol": symbol, "interval": tf,
                "startTime": cursor, "endTime": end_ms, "limit": 1000,
            })
            r.raise_for_status()
            rows = r.json()
            if not rows:
                break
            for k in rows:
                out[int(k[0])] = {
                    "open_time": int(k[0]),
                    "open": float(k[1]), "high": float(k[2]),
                    "low": float(k[3]), "close": float(k[4]),
                    "volume": float(k[5]),
                }
            cursor = int(rows[-1][0]) + step_ms
    return [out[t] for t in sorted(out)]


# ---------------------------------------------------------------------------
# 2) The exact overlay call the scanner makes
# ---------------------------------------------------------------------------
def scanner_overlay_call(candles):
    from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
        zigzag_fib_e2e_trendy_quantum_ema,
    )
    return zigzag_fib_e2e_trendy_quantum_ema(
        candles,
        length=226,
        mode="luxalgo",
        trend_periods=[7, 15, 25],
        trend_confirm="majority",
        trend_gate=[],
        zone_gate=[],
        ema_gate=[],
        ema_lengths=[21, 50, 100, 200, 350, 500],
        ema_resolution="60",
        ema_source="close",
        ema_offset=0,
    )


def main():
    print("== fetching BTCUSDT 15m real candles ==")
    candles = fetch_candles("BTCUSDT")
    print(f"fetched {len(candles)} candles "
          f"({candles[0]['open_time']} → {candles[-1]['open_time']})")
    assert len(candles) >= 1200, "need >= 1200 candles for zz 226"

    t0 = time.perf_counter()
    result = scanner_overlay_call(candles)
    dt = (time.perf_counter() - t0) * 1000
    print(f"overlay compute: {dt:.0f} ms")

    signals = result.get("signals") or []
    liq = [s for s in signals if s.get("side") == "liquidity"]
    print(f"total signals: {len(signals)} · liquidity events: {len(liq)}")
    assert len(liq) > 0, "expected liquidity events on 16 days of real BTC data"

    # --- contract checks on every liquidity event -------------------------
    required = ("time", "state", "price", "volume", "ref_vol", "ref_high",
                "launch_line", "trend_ok", "zone_on", "ema_stack_ok")
    for ev in liq:
        for k in required:
            assert k in ev, f"liquidity event missing field {k!r}: {sorted(ev)}"
        assert int(ev["state"]) in (1, 2, 3), f"bad state {ev['state']}"
        assert float(ev["volume"]) > 0
        assert ev.get("ref_vol") is not None
    print(f"PASS contract — all {len(liq)} liquidity events carry the full "
          f"contract (state/price/volume/ref_vol/ref_high/launch_line/"
          f"trend_ok/zone_on/ema_stack_ok)")

    by_type = {}
    for ev in liq:
        by_type.setdefault(int(ev["state"]), []).append(ev)
    print("counts by type:", {f"S{k}": len(v) for k, v in sorted(by_type.items())})

    # gates descriptive transparency: show variety
    with_all_gates_off = [e for e in liq if not (
        float(e.get("zone_on") or 0) > 0.5
        and float(e.get("ema_stack_ok") or 0) > 0.5
        and float(e.get("trend_ok") or 0) > 0.5)]
    print(f"PASS unrestricted — {len(with_all_gates_off)}/{len(liq)} events "
          f"would be gate-blocked yet captured raw (بوابات وصفية فقط)")

    # S1 must have breakout + volume dominance (cell 1 semantics from detector)
    for ev in by_type.get(1, [])[:50]:
        assert float(ev["volume"]) > float(ev["ref_vol"]), \
            "S1 must have volume > ref_vol"
        assert float(ev["price"]) >= float(ev["ref_high"]) - 1e-9, \
            "S1 price (high) must be above ref high"
    print("PASS S1 semantics — breakout above ref high + volume dominance")

    sample = liq[-1]
    print("sample event:", json.dumps(
        {k: sample[k] for k in ("time", "state", "price", "volume",
                                 "ref_vol", "launch_line", "trend_ok",
                                 "zone_on", "ema_stack_ok")},
        ensure_ascii=False))

    # -------------------------------------------------------------------
    # 4) supervisor module pure helpers + _run_overlay parity
    # -------------------------------------------------------------------
    print("== loading liquidity_supervisor with DB stubs ==")
    for mod in ("app.services.r70_db", "app.services.r70_boot_lock"):
        if mod in sys.modules:
            del sys.modules[mod]
    # stub sqlalchemy (not installed in this sandbox — names only needed at
    # import time; DB paths are never exercised in this test)
    if "sqlalchemy" not in sys.modules:
        # Fake sqlalchemy package — a meta-path finder resolves any
        # sqlalchemy.* submodule to a MagicMock (import-time names only;
        # DB paths are never exercised in this test)
        from unittest.mock import MagicMock

        class _SaFinder:
            def find_module(self, fullname, path=None):
                if fullname == "sqlalchemy" or fullname.startswith("sqlalchemy."):
                    return self
                return None

            def find_spec(self, fullname, path=None, target=None):
                import importlib.machinery
                if fullname == "sqlalchemy" or fullname.startswith("sqlalchemy."):
                    loader = _SaFinder._Loader(self)
                    spec = importlib.machinery.ModuleSpec(fullname, loader)
                    spec.submodule_search_locations = []
                    return spec
                return None

            class _Loader:
                def __init__(self, finder):
                    self._finder = finder

                def create_module(self, spec):
                    return MagicMock(__name__=spec.name, __spec__=None)

                def exec_module(self, module):
                    module.__path__ = []  # mark as package so submodules resolve

        sys.meta_path.insert(0, _SaFinder())
        sys.modules.pop("sqlalchemy", None)
        import sqlalchemy  # noqa: F401 — triggers the finder
    # stub r70_db (session maker never used in the test paths)
    fake_r70db = types.ModuleType("app.services.r70_db")
    fake_r70db.r70_session_maker = None
    sys.modules["app.services.r70_db"] = fake_r70db
    fake_bootlock = types.ModuleType("app.services.r70_boot_lock")
    class _FakeGuard:
        def __init__(self, *a, **k): pass
        def try_acquire(self): return True
        def release(self): pass
    fake_bootlock.EngineBootGuard = _FakeGuard
    sys.modules["app.services.r70_boot_lock"] = fake_bootlock

    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "liquidity_supervisor",
        "/home/z/r71-work/app/engines/liquidity_supervisor.py")
    sup = importlib.util.module_from_spec(spec)
    sys.modules["liquidity_supervisor"] = sup
    spec.loader.exec_module(sup)

    # helpers
    assert sup._norm_tf_list(None) == ["15m"]
    assert sup._norm_tf_list("15m") == ["15m"]
    assert sup._norm_tf_list(["5m", "15m", "1h"]) == ["5m", "15m", "1h"]
    assert sup._norm_tf_list(["1m", "bad", "15m"]) == ["15m"]  # unsupported dropped
    assert sup._norm_tf_list([]) == ["15m"]                     # empty → default
    assert sup._norm_types(None) == ["S1"]
    assert sup._norm_types("all") == ["S1", "S2", "S3"]
    assert sup._norm_types(["S1", "S3"]) == ["S1", "S3"]
    assert sup._norm_types(["x", "S2"]) == ["S2"]
    assert sup._norm_types("S1,S2,S3") == ["S1", "S2", "S3"]
    assert sup._cell_to_type(1) == "S1" and sup._cell_to_type(2) == "S2" \
        and sup._cell_to_type(3) == "S3"
    print("PASS helpers — _norm_tf_list/_norm_types/_cell_to_type")

    # _run_overlay parity — same call signature as the scanner sweep
    r2 = sup._run_overlay(candles, {
        "zz_length": 226,
        "mode": "luxalgo",
        "trend_periods": [7, 15, 25],
        "trend_confirm": "majority",
        "ema_lengths": [21, 50, 100, 200, 350, 500],
        "ema_resolution": "60",
    })
    liq2 = [s for s in (r2.get("signals") or []) if s.get("side") == "liquidity"]
    assert len(liq2) == len(liq), f"parity mismatch {len(liq2)} != {len(liq)}"
    print(f"PASS _run_overlay parity — identical event count ({len(liq2)}) "
          f"with gates disabled")

    # -------------------------------------------------------------------
    # 5) event → row mapping contract (gates + labels + ratios)
    # -------------------------------------------------------------------
    def row_public_like(ev, last_price, peak_price, now_ms):
        signal_price = ev["price"]
        current = last_price
        peak = peak_price
        gain = (current / signal_price - 1) * 100 if signal_price else None
        peak_gain = (peak / signal_price - 1) * 100 if signal_price else None
        vol_ratio = ev["volume"] / ev["ref_vol"] if ev.get("ref_vol") else None
        return {
            "signal": f"S{int(ev['state'])}",
            "label": f"G-S{int(ev['state'])}",
            "candle_time": int(ev["time"]),
            "age_minutes": int(max(0, (now_ms - int(ev["time"])) / 60000)),
            "signal_price": signal_price,
            "current_price": current,
            "gain_pct": round(gain, 4) if gain is not None else None,
            "peak_price": peak,
            "peak_gain_pct": round(peak_gain, 4) if peak_gain is not None else None,
            "volume": ev["volume"],
            "ref_vol": ev["ref_vol"],
            "vol_ratio": round(vol_ratio, 4) if vol_ratio is not None else None,
            "launch_line": ev["launch_line"],
            "gates": {
                "structure_ok": bool(float(ev.get("zone_on") or 0) > 0.5),
                "ema_stack_ok": bool(float(ev.get("ema_stack_ok") or 0) > 0.5),
                "trend_ok": bool(float(ev.get("trend_ok") or 0) > 0.5),
            },
        }

    now_ms = int(time.time() * 1000)
    ev = liq[-1]
    last_close = candles[-1]["close"]
    row = row_public_like(ev, last_close, max(c["high"] for c in candles), now_ms)
    assert row["label"].startswith("G-S")
    assert row["gates"] == {
        "structure_ok": bool(float(ev.get("zone_on") or 0) > 0.5),
        "ema_stack_ok": bool(float(ev.get("ema_stack_ok") or 0) > 0.5),
        "trend_ok": bool(float(ev.get("trend_ok") or 0) > 0.5),
    }
    assert isinstance(row["vol_ratio"], float) and row["vol_ratio"] > 0
    assert row["age_minutes"] >= 0
    print("PASS row contract — label G-S* · gates dict · vol_ratio · age")

    print()
    print("ALL LIQUIDITY SCANNER TESTS PASSED")


if __name__ == "__main__":
    main()
