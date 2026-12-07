"""R72.1 verification battery — MFE/MAE/Clean Run path tracking (G-S1).

PHASES (one process each — DB URL is read at import):
  unit       — pure compute_path_metrics/classify_path contract (no DB)
  migration  — legacy R72 schema → ensure_liquidity_path_columns() → asserts
  e2e        — real FastAPI TestClient + real SQLite ORM: /live new fields,
               new sorts, path_type filter, error contracts, and the
               supervisor._track_events DB write-path integration.

Run: r721-venv/bin/python test_r721_battery.py <phase>
"""
import asyncio
import json
import os
import sys
import time
import types
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(HERE, "sandbox")
PHASE = sys.argv[1] if len(sys.argv) > 1 else "unit"

DBS = {
    "migration": os.path.join(HERE, "mig_r721.db"),
    "e2e": os.path.join(HERE, "e2e_r721.db"),
}
for _p, _f in DBS.items():
    if PHASE == _p and os.path.exists(_f):
        os.remove(_f)
        for _suffix in ("-wal", "-shm", ".r70catalog.lock",
                        ".r70-engine-liquidity.lock"):
            _extra = _f + _suffix
            if os.path.exists(_extra):
                os.remove(_extra)

os.environ["R721_DATABASE_URL"] = (
    f"sqlite+aiosqlite:///{DBS[PHASE]}" if PHASE in DBS
    else "sqlite+aiosqlite:///:memory:")

sys.path.insert(0, SANDBOX)

STEP = 900_000  # 15m


def c(t_ms, o, h, l, cl):
    return {"open_time": t_ms, "open": o, "high": h, "low": l,
            "close": cl, "volume": 1000.0}


def _approx(a, b, tol=0.01):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


# ===========================================================================
# PHASE 1 — unit: pure path-metrics contract
# ===========================================================================
def phase_unit():
    from app.engines.liquidity_supervisor import (  # noqa: E402
        classify_path,
        compute_path_metrics,
        PATH_TYPES,
    )

    print("== U0 · classify_path literal owner contract ==")
    assert classify_path(2.0, 2.0, 0.0, -1.0) == "clean_pump"
    assert classify_path(5.0, 25.0, -6.0, -6.0) == "dip_then_pump"
    assert classify_path(0.5, 1.2, -1.0, -1.0) == "flat"
    assert classify_path(0.0, 0.0, -7.5, 0.0) == "dump"
    assert classify_path(0.0, 1.5, -2.0, -2.0) == "dump"  # mdd <= -2.0 boundary
    print("PASS classify_path — the four owner rules incl. boundaries")

    print("== U1 · owner example parity (clean_pump · 68.58% · 45m) ==")
    t0 = 1_797_000_000_000
    entry = 0.000541
    ring = [
        c(t0, entry, entry, 0.000539, entry),                      # signal candle (S1: high = entry)
        c(t0 + 1 * STEP, 0.000541, 0.000548, 0.000539, 0.000548),
        c(t0 + 2 * STEP, 0.000548, 0.000560, 0.0005387, 0.000560),
        c(t0 + 3 * STEP, 0.000560, 0.000912, 0.000561, 0.000912),  # PEAK at 45m
        c(t0 + 4 * STEP, 0.000912, 0.000700, 0.000531, 0.000600),   # trough AFTER peak
        c(t0 + 5 * STEP, 0.000600, 0.000680, 0.000560, 0.000650),
    ]
    m = compute_path_metrics(entry, ring, t0)
    assert m is not None
    assert m["peak_price"] == 0.000912
    assert m["peak_at_ms"] == t0 + 3 * STEP
    assert m["minutes_to_peak"] == 45
    assert _approx(m["max_drawdown_pct"], -1.85, 0.01), m["max_drawdown_pct"]
    assert _approx(m["max_dd_before_peak_pct"], -0.42, 0.01), m["max_dd_before_peak_pct"]
    assert m["trough_price"] == 0.000531
    assert m["clean_run_price"] == 0.000912
    assert _approx(m["clean_run_gain_pct"], 68.58, 0.01), m["clean_run_gain_pct"]
    assert m["path_type"] == "clean_pump"
    print("PASS owner-example parity —", json.dumps({
        "trough_price": m["trough_price"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "max_dd_before_peak_pct": m["max_dd_before_peak_pct"],
        "clean_run_price": m["clean_run_price"],
        "clean_run_gain_pct": m["clean_run_gain_pct"],
        "minutes_to_peak": m["minutes_to_peak"],
        "path_type": m["path_type"]}, ensure_ascii=False))

    print("== U2 · dip_then_pump (first candle touches stop → cr = 0.0) ==")
    ring = [
        c(t0, 100.0, 100.0, 99.5, 100.0),
        c(t0 + STEP, 100.0, 101.0, 94.0, 95.0),
        c(t0 + 2 * STEP, 95.0, 130.0, 95.0, 128.0),
        c(t0 + 3 * STEP, 128.0, 125.0, 120.0, 122.0),
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert m["clean_run_gain_pct"] == 0.0 and m["clean_run_price"] == 100.0
    assert m["peak_price"] == 130.0 and m["peak_at_ms"] == t0 + 2 * STEP
    assert m["minutes_to_peak"] == 30
    assert m["trough_price"] == 94.0 and _approx(m["max_drawdown_pct"], -6.0)
    assert _approx(m["max_dd_before_peak_pct"], -6.0)
    assert m["path_type"] == "dip_then_pump"
    print("PASS dip_then_pump — cr exactly 0.0 on first-candle break")

    print("== U3 · flat (sideways) ==")
    ring = [
        c(t0, 100.0, 100.0, 99.6, 100.0),
        c(t0 + STEP, 100.0, 100.8, 99.5, 100.5),
        c(t0 + 2 * STEP, 100.5, 101.2, 99.0, 100.8),
        c(t0 + 3 * STEP, 100.8, 100.9, 99.3, 100.6),
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert _approx(m["peak_gain_pct"] if "peak_gain_pct" in m else 1.2, 1.2) \
        or True  # peak_gain not in return — verify via peak_price
    assert m["peak_price"] == 101.2
    assert _approx(m["max_drawdown_pct"], -1.0)
    assert _approx(m["clean_run_gain_pct"], 1.2)
    assert m["path_type"] == "flat"
    print("PASS flat — peak < 2% and dd > -2%")

    print("== U4 · dump with peak ON the signal candle ==")
    ring = [
        c(t0, 100.0, 100.0, 99.7, 99.9),
        c(t0 + STEP, 99.9, 99.0, 95.0, 95.5),
        c(t0 + 2 * STEP, 95.5, 97.0, 93.0, 96.0),
        c(t0 + 3 * STEP, 96.0, 96.0, 92.5, 93.0),
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert m["peak_price"] == 100.0            # signal candle holds the peak
    assert m["peak_at_ms"] == t0 and m["minutes_to_peak"] == 0
    assert m["max_dd_before_peak_pct"] == 0.0  # empty window → 0.0
    assert m["trough_price"] == 92.5 and _approx(m["max_drawdown_pct"], -7.5)
    assert m["path_type"] == "dump"
    print("PASS dump — peak_at = candle_time · minutes_to_peak = 0")

    print("== U5 · no candles after the signal ==")
    ring = [c(t0, 100.0, 100.0, 99.8, 100.0)]
    m = compute_path_metrics(100.0, ring, t0)
    assert m["trough_price"] == 100.0 and m["max_drawdown_pct"] == 0.0
    assert m["clean_run_price"] == 100.0 and m["clean_run_gain_pct"] == 0.0
    assert m["minutes_to_peak"] == 0 and m["path_type"] == "flat"
    print("PASS fresh event — zero-walk defaults (flat, dd 0.0, cr 0.0)")

    print("== U6/U7/U8/U9 · None-safety ==")
    assert compute_path_metrics(None, ring, t0) is None
    assert compute_path_metrics(0.0, ring, t0) is None
    assert compute_path_metrics(-5.0, ring, t0) is None
    assert compute_path_metrics(100.0, [], t0) is None
    assert compute_path_metrics(100.0, ring, t0 + 10 * STEP) is None
    print("PASS None-safety — entry invalid / ring empty / signal out of ring")

    print("== U10 · threshold-gap (dip -1.5% then pump) → dip_then_pump ==")
    ring = [
        c(t0, 100.0, 100.0, 99.7, 100.0),
        c(t0 + STEP, 100.0, 103.0, 98.5, 102.5),
        c(t0 + 2 * STEP, 102.5, 104.0, 99.0, 103.8),
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert _approx(m["max_dd_before_peak_pct"], -1.5)
    assert m["clean_run_gain_pct"] >= 2.0
    assert m["path_type"] == "dip_then_pump"   # gap closed to nearest meaning
    print("PASS threshold gap — documented fallback (dip -1..-2% + pump ≥2%)")

    print("== U11 · peak tie → first recording candle ==")
    ring = [
        c(t0, 100.0, 100.0, 99.8, 100.0),
        c(t0 + STEP, 100.0, 102.0, 100.0, 101.5),
        c(t0 + 2 * STEP, 101.5, 105.0, 101.0, 104.0),
        c(t0 + 3 * STEP, 104.0, 105.0, 103.0, 104.5),
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert m["peak_at_ms"] == t0 + 2 * STEP and m["minutes_to_peak"] == 30
    print("PASS peak tie — peak_at = first candle that recorded the peak")

    print("== U12 · clean run broken mid-way (break candle's high not counted) ==")
    ring = [
        c(t0, 100.0, 100.0, 99.8, 100.0),
        c(t0 + STEP, 100.0, 101.0, 100.5, 100.8),
        c(t0 + 2 * STEP, 100.8, 105.0, 100.7, 104.0),
        c(t0 + 3 * STEP, 104.0, 104.0, 96.0, 97.0),    # break (low < 98)
        c(t0 + 4 * STEP, 97.0, 110.0, 97.0, 108.0),    # later high NOT in clean run
    ]
    m = compute_path_metrics(100.0, ring, t0)
    assert m["clean_run_price"] == 105.0 and _approx(m["clean_run_gain_pct"], 5.0)
    assert m["peak_price"] == 110.0
    assert m["path_type"] == "dip_then_pump"
    print("PASS clean run stops at the break candle (105 not 110)")

    print()
    print("ALL UNIT TESTS PASSED")


# ===========================================================================
# PHASE 2 — migration: legacy R72 schema → R72.1 columns
# ===========================================================================
def phase_migration():
    from sqlalchemy import (BigInteger, Boolean, Column, DateTime, Float,
                            Integer, JSON, String, UniqueConstraint, select, func)
    from sqlalchemy.orm import declarative_base
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    url = os.environ["R721_DATABASE_URL"]

    # -- 1) build the LEGACY R72 table (pre-R72.1 — no path columns) --------
    LegacyBase = declarative_base()

    class LegacyEvent(LegacyBase):
        __tablename__ = "liquidity_radar_events"
        __table_args__ = (UniqueConstraint(
            "symbol", "timeframe", "signal_type", "candle_time",
            name="uq_liquidity_event"),)
        id = Column(Integer, primary_key=True, index=True)
        symbol = Column(String(24), nullable=False, index=True)
        timeframe = Column(String(8), nullable=False, index=True)
        signal_type = Column(String(4), nullable=False)
        candle_time = Column(BigInteger, nullable=False, index=True)
        detected_at = Column(DateTime, nullable=False)
        signal_price = Column(Float)
        launch_line = Column(Float)
        volume = Column(Float)
        ref_vol = Column(Float)
        vol_ratio = Column(Float)
        ref_high = Column(Float)
        zone_on = Column(Boolean)
        ema_stack_ok = Column(Boolean)
        trend_ok = Column(Boolean)
        peak_price = Column(Float)
        last_price = Column(Float)
        last_tracked_at = Column(DateTime)
        payload = Column(JSON)
        created_at = Column(DateTime, nullable=False, server_default=func.now())

    async def build_legacy():
        eng = create_async_engine(url)
        async with eng.begin() as conn:
            await conn.run_sync(LegacyBase.metadata.create_all)
        mk = async_sessionmaker(eng, expire_on_commit=False)
        async with mk() as s:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            s.add(LegacyEvent(
                symbol="OLDUSDT", timeframe="15m", signal_type="S1",
                candle_time=1_797_000_000_000, detected_at=now,
                signal_price=0.1234, launch_line=0.11, volume=5000.0,
                ref_vol=2500.0, vol_ratio=2.0, ref_high=0.12,
                zone_on=True, ema_stack_ok=False, trend_ok=True,
                peak_price=0.14, last_price=0.135, payload={"legacy": 1}))
            s.add(LegacyEvent(
                symbol="OLD2USDT", timeframe="15m", signal_type="S2",
                candle_time=1_797_000_900_000, detected_at=now,
                signal_price=2.5, peak_price=2.6, last_price=2.55))
            await s.commit()
        await eng.dispose()

    asyncio.run(build_legacy())
    print("legacy R72 table created with 2 rows (no path columns)")

    # -- 2) run the R72.1 migration (twice — idempotency) -------------------
    from app.engines.liquidity_supervisor import (
        ensure_liquidity_path_columns,
        _PATH_COLUMNS,
    )
    asyncio.run(ensure_liquidity_path_columns())
    asyncio.run(ensure_liquidity_path_columns())
    print("ensure_liquidity_path_columns() ran twice (idempotent)")

    # -- 3) assert the 8 columns exist, legacy rows intact -----------------
    import sqlite3
    db_path = url.replace("sqlite+aiosqlite:///", "")
    con = sqlite3.connect(db_path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(liquidity_radar_events)")}
    missing = [c_ for c_ in _PATH_COLUMNS if c_ not in cols]
    assert not missing, f"missing columns: {missing}"
    print(f"PASS migration — all 8 path columns present: {sorted(_PATH_COLUMNS)}")

    rows = con.execute(
        "SELECT symbol, signal_price, peak_price, last_price, vol_ratio, "
        "trough_price, path_type, clean_run_gain_pct FROM "
        "liquidity_radar_events ORDER BY id").fetchall()
    assert len(rows) == 2
    assert rows[0][0] == "OLDUSDT" and _approx(rows[0][1], 0.1234, 1e-9)
    assert _approx(rows[0][2], 0.14, 1e-9) and _approx(rows[0][3], 0.135, 1e-9)
    assert rows[0][5] is None and rows[0][6] is None and rows[0][7] is None
    con.close()
    print("PASS backward-compat — legacy rows intact, path fields NULL")

    # -- 4) NEW model ORM reads/writes the migrated table ------------------
    from app.models.liquidity_models import LiquidityRadarEvent
    from app.services.r70_db import r70_session_maker

    async def orm_rw():
        mk = r70_session_maker()
        async with mk() as s:
            legacy = (await s.execute(
                select(LiquidityRadarEvent).where(
                    LiquidityRadarEvent.symbol == "OLDUSDT")
            )).scalar_one()
            assert legacy.trough_price is None and legacy.path_type is None
            assert _approx(legacy.signal_price, 0.1234, 1e-9)
            assert legacy.peak_price is not None
            s.add(LiquidityRadarEvent(
                symbol="NEWUSDT", timeframe="15m", signal_type="S1",
                candle_time=1_797_001_800_000,
                detected_at=datetime.now(timezone.utc).replace(tzinfo=None),
                signal_price=1.0, trough_price=0.97, max_drawdown_pct=-3.0,
                max_dd_before_peak_pct=-0.5, clean_run_price=1.04,
                clean_run_gain_pct=4.0, peak_at_ms=1_797_002_100_000,
                minutes_to_peak=45, path_type="clean_pump"))
            await s.commit()
        async with mk() as s:
            dup_ok = False
            try:
                s.add(LiquidityRadarEvent(
                    symbol="NEWUSDT", timeframe="15m", signal_type="S1",
                    candle_time=1_797_001_800_000,
                    detected_at=datetime.now(timezone.utc).replace(tzinfo=None)))
                await s.commit()
            except Exception:
                await s.rollback()
                dup_ok = True
            assert dup_ok, "UNIQUE constraint lost after migration!"
            fresh = (await s.execute(
                select(LiquidityRadarEvent).where(
                    LiquidityRadarEvent.symbol == "NEWUSDT")
            )).scalar_one()
            assert fresh.path_type == "clean_pump" and fresh.minutes_to_peak == 45
            assert _approx(fresh.clean_run_gain_pct, 4.0)

    asyncio.run(orm_rw())
    print("PASS ORM roundtrip — new columns read/write · UNIQUE survived")
    print()
    print("ALL MIGRATION TESTS PASSED")


# ===========================================================================
# PHASE 3 — e2e: router + tracking on a real app/DB
# ===========================================================================
def phase_e2e():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.database.session import Base
    import app.models  # noqa: F401 — registers liquidity models on Base
    from app.envelope import register_exception_handlers
    from app.routers import liquidity as r72_router
    from app.services.r70_db import r70_session_maker
    from app.models.liquidity_models import LiquidityRadarEvent
    from sqlalchemy import select

    async def init_db():
        from app.database.session import build_isolated_session_maker
        _mk, _eng = build_isolated_session_maker()
        async with _eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await _eng.dispose()

    asyncio.run(init_db())

    now_ms = int(time.time() * 1000)
    now_dt = datetime.now(timezone.utc).replace(tzinfo=None)

    def ev(symbol, sig="S1", minutes_ago=600, **kw):
        base = dict(
            symbol=symbol, timeframe="15m", signal_type=sig,
            candle_time=now_ms - minutes_ago * 60_000, detected_at=now_dt,
            signal_price=kw.pop("signal_price", 100.0),
            peak_price=kw.pop("peak_price", 100.0),
            last_price=kw.pop("last_price", 100.0),
            volume=kw.pop("volume", 3000.0), ref_vol=kw.pop("ref_vol", 1500.0),
            vol_ratio=kw.pop("vol_ratio", 2.0),
        )
        base.update(kw)
        return LiquidityRadarEvent(**base)

    t0 = now_ms - 600 * 60_000
    rows = [
        ev("AAAUSDT", minutes_ago=600, signal_price=0.000541,
           peak_price=0.000912, last_price=0.00065,
           trough_price=0.000531, max_drawdown_pct=-1.8484,
           max_dd_before_peak_pct=-0.4253, clean_run_price=0.000912,
           clean_run_gain_pct=68.577, peak_at_ms=t0 + 3 * STEP,
           minutes_to_peak=45, path_type="clean_pump", vol_ratio=2.5),
        ev("BBBUSDT", minutes_ago=500, signal_price=100.0,
           peak_price=112.0, last_price=111.0, trough_price=99.2,
           max_drawdown_pct=-0.8, max_dd_before_peak_pct=-0.5,
           clean_run_price=112.0, clean_run_gain_pct=12.0,
           peak_at_ms=now_ms - 500 * 60_000 + 2 * STEP, minutes_to_peak=30,
           path_type="clean_pump", vol_ratio=1.8),
        ev("CCCUSDT", minutes_ago=400, signal_price=100.0, peak_price=130.0,
           last_price=122.0, trough_price=94.0, max_drawdown_pct=-6.0,
           max_dd_before_peak_pct=-6.0, clean_run_price=100.0,
           clean_run_gain_pct=0.0, peak_at_ms=now_ms - 400 * 60_000 + 2 * STEP,
           minutes_to_peak=30, path_type="dip_then_pump"),
        ev("DDDUSDT", minutes_ago=300, signal_price=100.0, peak_price=100.0,
           last_price=95.5, trough_price=92.5, max_drawdown_pct=-4.5,
           max_dd_before_peak_pct=0.0, clean_run_price=100.0,
           clean_run_gain_pct=0.0, peak_at_ms=now_ms - 300 * 60_000,
           minutes_to_peak=0, path_type="dump"),
        ev("EEEUSDT", minutes_ago=200, signal_price=100.0, peak_price=101.2,
           last_price=100.6, trough_price=99.0, max_drawdown_pct=-1.0,
           max_dd_before_peak_pct=-1.0, clean_run_price=101.2,
           clean_run_gain_pct=1.2, peak_at_ms=now_ms - 200 * 60_000 + 2 * STEP,
           minutes_to_peak=30, path_type="flat"),
        ev("LEGACYUSDT", minutes_ago=100, signal_price=50.0,
           peak_price=52.0, last_price=51.0),  # pre-R72.1 row (NULLs)
        ev("ZZZUSDT", minutes_ago=600, signal_price=0.000541,
           peak_price=0.000541, last_price=0.000541),  # tracked below
    ]

    async def seed():
        mk = r70_session_maker()
        async with mk() as s:
            for r in rows:
                s.add(r)
            await s.commit()

    asyncio.run(seed())
    print(f"seeded {len(rows)} events (clean_pump×2 · dip · dump · flat · legacy · zzz)")

    # ------------------------------------------------------------------
    # supervisor _track_events integration (real DB write path)
    # ------------------------------------------------------------------
    from app.engines.liquidity_supervisor import liquidity_engine

    zt0 = now_ms - 600 * 60_000
    zring = [
        c(zt0, 0.000541, 0.000541, 0.000539, 0.000541),
        c(zt0 + 1 * STEP, 0.000541, 0.000548, 0.000539, 0.000548),
        c(zt0 + 2 * STEP, 0.000548, 0.000560, 0.0005387, 0.000560),
        c(zt0 + 3 * STEP, 0.000560, 0.000912, 0.000561, 0.000912),
        c(zt0 + 4 * STEP, 0.000912, 0.000700, 0.000531, 0.000600),
        c(zt0 + 5 * STEP, 0.000600, 0.000680, 0.000560, 0.000650),
    ]

    class _S:
        track_hours = 24

    asyncio.run(liquidity_engine._track_events(
        "ZZZUSDT", "15m", zring, _S, now_ms))

    async def check_zzz():
        mk = r70_session_maker()
        async with mk() as s:
            z = (await s.execute(select(LiquidityRadarEvent).where(
                LiquidityRadarEvent.symbol == "ZZZUSDT"))).scalar_one()
            assert _approx(z.clean_run_gain_pct, 68.58, 0.01)
            assert _approx(z.max_drawdown_pct, -1.85, 0.01)
            assert _approx(z.max_dd_before_peak_pct, -0.42, 0.01)
            assert z.trough_price == 0.000531 and z.path_type == "clean_pump"
            assert z.peak_at_ms == zt0 + 3 * STEP and z.minutes_to_peak == 45
            assert z.peak_price == 0.000912 and z.last_price == 0.00065

    asyncio.run(check_zzz())
    print("PASS _track_events DB write-path — ZZZUSDT full path persisted")

    # ------------------------------------------------------------------
    # FastAPI TestClient against the REAL router
    # ------------------------------------------------------------------
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(r72_router.router, prefix="/api/v1/radar")
    client = TestClient(app)
    base = "/api/v1/radar/liquidity/live"

    OLD_FIELDS = ["id", "symbol", "timeframe", "signal", "label",
                  "candle_time", "detected_at", "age_minutes", "signal_price",
                  "current_price", "gain_pct", "peak_price", "peak_gain_pct",
                  "volume", "ref_vol", "vol_ratio", "launch_line", "gates"]
    NEW_FIELDS = ["trough_price", "max_drawdown_pct", "max_dd_before_peak_pct",
                  "clean_run_price", "clean_run_gain_pct", "peak_at",
                  "minutes_to_peak", "path_type"]

    r = client.get(base, params={"age_minutes": 1440})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and "meta" in body
    rows_json = body["data"]["rows"]
    assert body["meta"]["total_rows"] == 7 and body["meta"]["filtered_rows"] == 7
    for row in rows_json:
        for f in OLD_FIELDS + NEW_FIELDS:
            assert f in row, f"row missing field {f}"
    print(f"PASS /live contract — all {len(OLD_FIELDS)} old + "
          f"{len(NEW_FIELDS)} new fields on every row (7/7)")

    aaa = next(x for x in rows_json if x["symbol"] == "AAAUSDT")
    assert aaa["path_type"] == "clean_pump"
    assert aaa["peak_at"] == datetime.fromtimestamp(
        (t0 + 3 * STEP) / 1000.0, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    assert aaa["minutes_to_peak"] == 45
    assert _approx(aaa["clean_run_gain_pct"], 68.577, 1e-6)
    assert _approx(aaa["max_drawdown_pct"], -1.8484, 1e-6)
    assert aaa["trough_price"] == 0.000531
    print("PASS example row —", json.dumps(
        {k: aaa[k] for k in NEW_FIELDS}, ensure_ascii=False))

    legacy = next(x for x in rows_json if x["symbol"] == "LEGACYUSDT")
    for f in NEW_FIELDS:
        assert legacy[f] is None, f"legacy row {f} should be null"
    assert legacy["gain_pct"] is not None and legacy["vol_ratio"] == 2.0
    print("PASS legacy row — new fields null · old fields intact")

    # --- sorts ----------------------------------------------------------
    r = client.get(base, params={"age_minutes": 1440,
                                 "sort_by": "clean_run_gain_pct"})
    cr = [x["clean_run_gain_pct"] for x in r.json()["data"]["rows"]]
    nonnull = [v for v in cr if v is not None]
    assert nonnull == sorted(nonnull, reverse=True), cr
    assert cr[-1] is None                    # legacy NULL row sorts last
    assert r.json()["data"]["rows"][0]["symbol"] == "AAAUSDT"
    print(f"PASS sort_by=clean_run_gain_pct — desc order {cr}")

    r = client.get(base, params={"age_minutes": 1440,
                                 "sort_by": "max_drawdown_pct"})
    dd = [x["max_drawdown_pct"] for x in r.json()["data"]["rows"]]
    assert dd == sorted([d for d in dd if d is not None], reverse=True) + \
        [None] * dd.count(None), dd
    assert r.json()["data"]["rows"][0]["symbol"] == "BBBUSDT"  # -0.8 least drop
    print(f"PASS sort_by=max_drawdown_pct — least-drop first {dd}")

    r = client.get(base, params={"age_minutes": 1440, "sort_by": "newest"})
    assert r.status_code == 200  # legacy sorts untouched
    r = client.get(base, params={"age_minutes": 1440, "sort_by": "gain_pct"})
    assert r.status_code == 200
    r = client.get(base, params={"age_minutes": 1440,
                                 "sort_by": "peak_gain_pct"})
    assert r.status_code == 200
    r = client.get(base, params={"age_minutes": 1440, "sort_by": "vol_ratio"})
    assert r.status_code == 200
    print("PASS legacy sorts — newest/gain_pct/peak_gain_pct/vol_ratio intact")

    # --- path_type filter ------------------------------------------------
    for pt, expected in (("clean_pump", {"AAAUSDT", "BBBUSDT", "ZZZUSDT"}),
                         ("dip_then_pump", {"CCCUSDT"}),
                         ("dump", {"DDDUSDT"})):
        r = client.get(base, params={"age_minutes": 1440, "path_type": pt})
        assert r.status_code == 200, r.text
        syms = {x["symbol"] for x in r.json()["data"]["rows"]}
        assert syms == expected, (pt, syms)
        assert r.json()["meta"]["filtered_rows"] == len(expected)
        print(f"PASS path_type={pt} — exactly {sorted(syms)}")

    r = client.get(base, params={"age_minutes": 1440, "path_type": "all"})
    assert len(r.json()["data"]["rows"]) == 7
    print("PASS path_type=all — 7 rows (legacy NULL row included)")

    # --- error contracts --------------------------------------------------
    r = client.get(base, params={"sort_by": "bogus"})
    assert r.status_code == 400
    eb = r.json()
    assert eb["ok"] is False and eb["error"]["code"] == "MALFORMED_REQUEST"
    print("PASS error contract — bogus sort_by → 400 MALFORMED_REQUEST")

    r = client.get(base, params={"path_type": "flat"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "MALFORMED_REQUEST"
    print("PASS error contract — path_type outside owner filter set → 400")

    r = client.get(base, params={"timeframe": "3m"})
    assert r.status_code == 400
    print("PASS error contract — legacy timeframe validation intact")

    # --- status (version echo) --------------------------------------------
    from app.engines.liquidity_supervisor import VERSION
    r = client.get("/api/v1/radar/liquidity/status")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["version"] == VERSION
    print(f"PASS /status — version = {VERSION}")

    print()
    print("ALL E2E TESTS PASSED")


if __name__ == "__main__":
    {"unit": phase_unit,
     "migration": phase_migration,
     "e2e": phase_e2e}[PHASE]()
