import asyncio
import os
import sys
import tempfile
import types
from unittest.mock import AsyncMock, patch

for mod in ("yaml", "scipy", "fcntl"):
    if mod not in sys.modules:
        sys.modules[mod] = types.ModuleType(mod)
if "redis" not in sys.modules:
    _r = types.ModuleType("redis")
    _ra = types.ModuleType("redis.asyncio")
    _r.asyncio = _ra
    sys.modules["redis"] = _r
    sys.modules["redis.asyncio"] = _ra

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.engines.exec_supervisor import ExecSupervisor
from app.models.exec_models import (
    DEFAULT_PARTIAL_TP_LEVELS,
    ExecPosition,
    ExecSettings,
    TradingAccount,
)
from app.models.radar_models import RadarCoinState


async def main():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False)
    maker = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed account, open position (INITUSDT: qty=400 @ 0.20), and RadarCoinState
    async with maker() as s:
        s.add(ExecSettings(id=1, tp_trailing_enabled=True, trailing_stop_enabled=True, trailing_stop_pct=10.0))
        s.add(TradingAccount(id=1, label="TestSpot", mode="testnet", status="enabled", auto_execute=True))
        s.add(ExecPosition(id=15, account_id=1, mode="testnet", symbol="INITUSDT", status="open", qty=400.0, avg_price=0.20))
        s.add(RadarCoinState(symbol="INITUSDT", section="hot", gates_detail={"gate1_ll": {"ll_level": 0.15}}))
        await s.commit()

    sup = ExecSupervisor()
    price_box = {"p": 0.212}  # +6.0% -> should hit TP1 (+5% -> 25% of 400 = 100)
    submitted = []

    class FakeClient:
        async def get_ticker_price(self, sym):
            return price_box["p"]

    async def fake_submit(acc, spec):
        submitted.append(spec)
        # Simulate fill reducing position qty
        async with maker() as s:
            pos = await s.get(ExecPosition, 15)
            pos.qty = max(0.0, float(pos.qty) - float(spec["quantity"]))
            if pos.qty <= 1e-9:
                pos.status = "closed"
            await s.commit()
        return types.SimpleNamespace(id=100 + len(submitted), status="filled")

    async def fake_noop(*a, **kw):
        return None

    with (
        patch("app.engines.exec_supervisor.r70_session_maker", return_value=maker),
        patch("app.services.r70_db.r70_session_maker", return_value=maker),
        patch("app.engines.exec_supervisor.refresh_symbol_filters", new=fake_noop),
        patch("app.engines.exec_supervisor.get_symbol_filters", return_value={"lot_size": {"stepSize": "0.1", "minQty": "0.1"}, "min_notional": {"minNotional": "5.0"}}),
        patch("app.engines.exec_supervisor.notify", new=fake_noop),
        patch.object(sup, "client_for", return_value=FakeClient()),
        patch.object(sup, "submit_order", side_effect=fake_submit),
    ):
        # 1) Tick at +6% -> TP1 (+5%) sells 25% of 400 = 100
        await sup._tp_trailing_pulse()
        assert len(submitted) == 1 and submitted[-1]["source"] == "tp_partial" and abs(submitted[-1]["quantity"] - 100.0) < 1e-6, submitted
        # Repeat tick at +6% -> must NOT double-sell TP1!
        await sup._tp_trailing_pulse()
        assert len(submitted) == 1, "Double-sold TP1!"
        print("PASS 1/4: TP1 (+5% -> 25% = 100 qty) triggered ONCE with zero double-sell!")

        # 2) Tick at +11% (0.222) -> TP2 (+10%) sells 25% of initial 400 = 100
        price_box["p"] = 0.222
        await sup._tp_trailing_pulse()
        assert len(submitted) == 2 and abs(submitted[-1]["quantity"] - 100.0) < 1e-6
        print("PASS 2/4: TP2 (+10% -> 25% = 100 qty) triggered cleanly!")

        # 3) Tick at +16% (0.232) -> TP3 (+15%) sells 25% of initial 400 = 100 (peak=0.232, trail=0.2088)
        price_box["p"] = 0.232
        await sup._tp_trailing_pulse()
        assert len(submitted) == 3 and abs(submitted[-1]["quantity"] - 100.0) < 1e-6
        print("PASS 3/4: TP3 (+15% -> 25% = 100 qty) triggered cleanly; remaining=100 qty!")

        # 4) Drop -10.5% from peak 0.232 -> 0.207 -> Trailing Stop sells remaining 100 & locks RadarCoinState!
        price_box["p"] = 0.207
        await sup._tp_trailing_pulse()
        assert len(submitted) == 4 and submitted[-1]["source"] == "trailing_stop" and abs(submitted[-1]["quantity"] - 100.0) < 1e-6
        async with maker() as s:
            pos = await s.get(ExecPosition, 15)
            rcs = await s.get(RadarCoinState, "INITUSDT")
            assert pos.status == "closed" and pos.qty == 0.0
            assert rcs.trailing_reclaim_state and rcs.trailing_reclaim_state["locked"] is True
            assert abs(rcs.trailing_reclaim_state["ref_price"] - 0.232 * 0.9) < 1e-6
        print("PASS 4/4: Trailing Stop (-10% from peak 0.232) closed remaining 100 qty & locked Radar trailing_reclaim!")

    await engine.dispose()
    try:
        os.unlink(db_path)
    except OSError:
        pass
    print("\nALL 4/4 EXEC TP+TRAILING TESTS PASSED 100%!")


if __name__ == "__main__":
    asyncio.run(main())
