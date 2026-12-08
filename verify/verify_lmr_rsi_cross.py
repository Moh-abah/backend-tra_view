"""
✅ LMR-RSI-CROSS1 — حزمة التحقق الجراحية الكاملة (6 اختبارات إنتاجية)
تتحقق من:
  1) التوافق الخلفي 100% عند rsi_cross_enabled=False
  2) الحساب اللحظي الحي لـ RSI 1H (14/14/2) و RSI 1D (10/14/12) على شموع 1m
     مع إحماء حقيقي (set_lmr_htf_context) وبدون استشراف
  3) دقة إحداثيات التظليل الأصفر (rsi_cross_shaded_zones) وخطوط الرسم (rsi_cross_lines)
  4) الإغلاق الفوري لجميع الصفقات المفتوحة (الرئيسية + الإضافية/الهرمية) فور نزول 1H ≤ 1D
  5) منع الشراء الكامل على إشارات الاستراتيجية + إشارات شراء التريلينق التلقائي عند 1H ≤ 1D
  6) تحويل فريمات الإحماء (_requested_lmr_htf_contexts + _lmr_label_to_data_tf)
"""

import asyncio
import math
import sys
import types
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import numpy as np
import pandas as pd

# Stub optional server-only deps on Windows if absent
for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

if "scipy" not in sys.modules:
    try:
        __import__("scipy.stats")
    except ModuleNotFoundError:
        _sc = types.ModuleType("scipy")
        _st = types.ModuleType("scipy.stats")
        _sc.stats = _st
        sys.modules["scipy"] = _sc
        sys.modules["scipy.stats"] = _st

if "app.services.data_service" not in sys.modules:
    try:
        __import__("app.services.data_service")
    except Exception:
        _ds = types.ModuleType("app.services.data_service")
        class _DummyDS:
            pass
        _ds.DataService = _DummyDS
        sys.modules["app.services.data_service"] = _ds

from app.backtest.engine1 import BacktestEngine
from app.backtest.schemas import BacktestConfig
from app.services.indicators.overlays_lmr_gates import (
    clear_lmr_htf_context,
    lmr_gates,
    set_lmr_htf_context,
)


def _make_candles_1m(
    start_dt: datetime,
    closes: List[float],
) -> pd.DataFrame:
    rows = []
    for i, c in enumerate(closes):
        ts = start_dt + timedelta(minutes=i)
        o = closes[i - 1] if i > 0 else c
        h = max(o, c) * 1.001
        l = min(o, c) * 0.999
        rows.append({
            "timestamp": ts,
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": 1000.0,
        })
    df = pd.DataFrame(rows).set_index("timestamp")
    return df


def _make_htf_warmup(end_before_dt: datetime, count: int, step_hours: int, base_price: float, drift: float = 0.001) -> List[Dict[str, Any]]:
    out = []
    px = base_price
    start_dt = end_before_dt - timedelta(hours=count * step_hours)
    for k in range(count):
        t_ms = int((start_dt + timedelta(hours=k * step_hours)).timestamp() * 1000)
        # Gentle oscillation + drift so Wilder RSI has non-trivial gains & losses
        wave = math.sin(k * 0.5) * (base_price * 0.004)
        px = max(0.01, px + drift + wave)
        out.append({
            "time": t_ms,
            "open": px * 0.999,
            "high": px * 1.002,
            "low": px * 0.998,
            "close": px,
            "volume": 5000.0,
        })
    return out


class _MockDataService:
    def __init__(self, df_1m: pd.DataFrame, htf_map: Dict[str, pd.DataFrame]):
        self._df_1m = df_1m
        self._htf_map = htf_map
        self.requested_tfs: List[str] = []

    async def get_historicallastvirsion(self, symbol, timeframe, market, start_date, end_date, use_cache=True, tz_offset_minutes=0):
        self.requested_tfs.append(str(timeframe))
        if str(timeframe) == "1m":
            return self._df_1m.copy()
        tf = str(timeframe).lower()
        if tf in self._htf_map:
            return self._htf_map[tf].copy()
        return pd.DataFrame()

    async def get_historical_last_version(self, **kwargs):
        return await self.get_historicallastvirsion(**kwargs)


def _htf_list_to_df(candles: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for c in candles:
        rows.append({
            "timestamp": datetime.fromtimestamp(c["time"] / 1000.0, tz=timezone.utc),
            "open": c["open"],
            "high": c["high"],
            "low": c["low"],
            "close": c["close"],
            "volume": c["volume"],
        })
    return pd.DataFrame(rows).set_index("timestamp")


def test_1_backward_compat():
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    closes = [1.0 + 0.001 * math.sin(i / 20.0) for i in range(180)]
    df = _make_candles_1m(start, closes)
    res = lmr_gates(df)
    assert "lmr_rsi_cross_ok" not in res["series"]
    assert "lmr_rsi_fast_value" not in res["series"]
    assert "rsi_cross_shaded_zones" not in res["meta"]
    print("PASS 1/6: Backward compatibility (rsi_cross_enabled=False leaves output untouched)")


def test_2_live_intrabar_and_shading():
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    # 4 hours of 1m candles (240 bars):
    # - First 60 mins: strong rally -> 1H RSI shoots ABOVE 1D RSI (yellow shaded!)
    # - Next 60 mins: sharp drop -> 1H RSI plunges BELOW 1D RSI (no shade, cross_down event!)
    # - Next 120 mins: recovery rally -> 1H RSI crosses back ABOVE 1D RSI (2nd yellow zone!)
    closes = []
    px = 1.00
    for i in range(240):
        if i < 60:
            px += 0.0020
        elif i < 120:
            px -= 0.0035
        else:
            px += 0.0025
        closes.append(round(px, 6))
    df = _make_candles_1m(start, closes)

    w_1h = _make_htf_warmup(start, count=80, step_hours=1, base_price=1.0, drift=0.0)
    w_1d = _make_htf_warmup(start, count=60, step_hours=24, base_price=1.0, drift=0.0005)
    w_3d = _make_htf_warmup(start, count=40, step_hours=72, base_price=1.0, drift=0.001)
    set_lmr_htf_context(w_1h, "60")
    set_lmr_htf_context(w_1d, "1D")
    set_lmr_htf_context(w_3d, "3D")
    try:
        res = lmr_gates(
            df,
            rsi_cross_enabled=True,
            rsi_cross_fast_timeframe="1h",
            rsi_cross_fast_period=14,
            rsi_cross_fast_ma_length=14,
            rsi_cross_fast_bb_std=2.0,
            rsi_cross_slow_timeframe="1D",
            rsi_cross_slow_period=10,
            rsi_cross_slow_ma_length=14,
            rsi_cross_slow_bb_std=12.0,
            rsi_require_above_ma=False,
            macd_require_above_signal=False,
            htf_mode="live",
        )
    finally:
        clear_lmr_htf_context()

    s = res["series"]
    m = res["meta"]
    fast_v = s["lmr_rsi_fast_value"]
    slow_v = s["lmr_rsi_slow_value"]
    ok_v = s["lmr_rsi_cross_ok"]
    shade_v = s["lmr_rsi_cross_shade_on"]

    # Must be valid from bar 0 (real warmup!)
    assert fast_v[0] is not None and slow_v[0] is not None, "Expected real warmup from bar 0!"
    # Must update LIVE intrabar (value at minute 10 != value at minute 20 inside same 1h bucket!)
    assert fast_v[10] != fast_v[20], "1H RSI must update LIVE intrabar on 1m!"
    assert slow_v[10] != slow_v[20], "1D RSI must update LIVE intrabar on 1m!"

    # Must have yellow shaded zones (half opacity 0.09) matching exact bars where 1H > 1D AND BOTH > 50!
    zones = m["rsi_cross_shaded_zones"]
    assert len(zones) >= 2, f"Expected >=2 yellow zones, got {len(zones)}"
    covered = set()
    for z in zones:
        assert z["color"] == "rgba(255, 215, 0, 0.09)", f"Expected 0.09 opacity, got {z['color']}"
        assert z["border_color"] == "#FFD700"
        assert z["bars"] == z["end_bar"] - z["start_bar"] + 1
        assert z["start_time_sec"] == z["start_time"] // 1000
        for b in range(z["start_bar"], z["end_bar"] + 1):
            assert shade_v[b] == 1.0, f"Bar {b} inside shaded zone has shade_v={shade_v[b]}"
            assert fast_v[b] > slow_v[b] and fast_v[b] > 50.0 and slow_v[b] > 50.0, (
                f"Bar {b} inside shaded zone violates 1H>1D>50: fast={fast_v[b]}, slow={slow_v[b]}"
            )
            covered.add(b)
    for b, v in enumerate(shade_v):
        if v == 1.0:
            assert b in covered, f"Bar {b} has shade_v=1.0 but not in any shaded zone"
        else:
            assert b not in covered, f"Bar {b} has shade_v=0.0 but was shaded!"

    # Must have indicator lines metadata for frontend
    lines = m["rsi_cross_lines"]
    cols = {x["column"] for x in lines}
    assert {
        "ind_lmr_rsi_fast_value",
        "ind_lmr_rsi_fast_ma",
        "ind_lmr_rsi_slow_value",
        "ind_lmr_rsi_slow_ma",
    }.issubset(cols)
    assert len(m["rsi_cross_down_events"]) >= 1
    assert len(m["rsi_cross_up_events"]) >= 1
    print(
        f"PASS 2/6 & 3/6: Live intrabar 1H vs 1D RSI + {len(zones)} yellow shaded zones "
        f"+ {len(m['rsi_cross_up_events'])} cross_up + {len(m['rsi_cross_down_events'])} cross_down"
    )


def test_4_and_5_full_engine_exit_and_entry_blocks():
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    # Build 300 1m bars:
    # 0..80: steady rally -> MACD(3D)>MACD(1D), RSI(1D)>50, RSI(1H)>RSI(1D) -> entries ALLOWED (main + pyramid!)
    # 80..180: sharp drop -> RSI(1H) drops BELOW RSI(1D) -> IMMEDIATE EXIT of main + pyramid, and ALL entries BLOCKED!
    # 180..300: strong rebound -> RSI(1H) crosses back ABOVE RSI(1D) -> entries ALLOWED again!
    closes = []
    px = 1.00
    for i in range(300):
        if i < 80:
            px += 0.0012
        elif i < 180:
            px -= 0.0025
        else:
            px += 0.0030
        closes.append(round(px, 6))
    df_1m = _make_candles_1m(start, closes)

    # Realistic daily swings so RSI_1D ~ 58 (>50) while 1H surges >75 on rallies and <30 on drops!
    w_1h = _make_htf_warmup(start, count=80, step_hours=1, base_price=1.00, drift=0.0005)
    w_1d = []
    _px_d = 0.98
    _start_d = start - timedelta(days=60)
    for k in range(60):
        _px_d = max(0.2, _px_d + (0.012 if k % 2 == 0 else -0.010))
        w_1d.append({
            "time": int((_start_d + timedelta(days=k)).timestamp() * 1000),
            "open": _px_d * 0.999, "high": _px_d * 1.005, "low": _px_d * 0.995,
            "close": _px_d, "volume": 5000.0,
        })
    # Shift w_1d so last close == 1.00
    _shift_d = 1.00 - w_1d[-1]["close"]
    for c in w_1d:
        for k in ("open", "high", "low", "close"):
            c[k] = round(c[k] + _shift_d, 6)
    _shift_h = 1.00 - w_1h[-1]["close"]
    for c in w_1h:
        for k in ("open", "high", "low", "close"):
            c[k] = round(c[k] + _shift_h, 6)
    w_3d = _make_htf_warmup(start, count=40, step_hours=72, base_price=0.50, drift=0.015)

    htf_map = {
        "1h": _htf_list_to_df(w_1h),
        "1d": _htf_list_to_df(w_1d),
        "3d": _htf_list_to_df(w_3d),
    }
    mock_ds = _MockDataService(df_1m, htf_map)
    engine = BacktestEngine(data_service=mock_ds)

    # Strategy: buys whenever close > 0 (so every bar tries to enter), gated by ind_lmr_gate > 0.5,
    # AND exits immediately whenever ind_lmr_rsi_cross_ok < 0.5!
    cfg = BacktestConfig(
        name="TEST LMR-RSI-CROSS1",
        mode="standard",
        start_date=start,
        end_date=start + timedelta(minutes=299),
        timeframe="1m",
        market="crypto",
        symbols=["STRKUSDT"],
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=3,
        pyramid_only_in_profit=True,
        pyramid_max_distance_from_first_pct=2.5,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        trailing_stop_percent=25.0,  # wide so RSI cross exit fires first!
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        trailing_reclaim_auto_buy=True,
        trailing_reclaim_require_green=True,
        strategy_config={
            "name": "TEST-LMR-RSI-CROSS1",
            "version": "1.0.0",
            "base_timeframe": "1m",
            "position_side": "long",
            "indicators": [
                {
                    "name": "lmr_gates",
                    "type": "momentum",
                    "enabled": True,
                    "params": {
                        "macd_upper_timeframe": "3D",
                        "macd_upper_fast": 5,
                        "macd_upper_slow": 11,
                        "macd_upper_signal": 4,
                        "macd_lower_timeframe": "1D",
                        "macd_lower_fast": 12,
                        "macd_lower_slow": 26,
                        "macd_lower_signal": 4,
                        "rsi_timeframe": "1D",
                        "rsi_period": 10,
                        "rsi_ma_length": 14,
                        "rsi_bb_std": 2,
                        "rsi_level": 50,
                        "rsi_cross_enabled": True,
                        "rsi_cross_fast_timeframe": "1h",
                        "rsi_cross_fast_period": 14,
                        "rsi_cross_fast_ma_length": 14,
                        "rsi_cross_fast_bb_std": 2,
                        "rsi_cross_slow_timeframe": "1D",
                        "rsi_cross_slow_period": 10,
                        "rsi_cross_slow_ma_length": 14,
                        "rsi_cross_slow_bb_std": 12,
                        "rsi_require_above_ma": False,
                        "macd_require_above_signal": False,
                        "htf_mode": "live",
                        "warmup_days": 180,
                    },
                }
            ],
            "execution_gates": [
                {
                    "enabled": True,
                    "on": "entry",
                    "side": "long",
                    "column": "ind_lmr_gate",
                    "require": "value_above",
                    "value": 0.5,
                    "name": "LMR-LIVE + RSI-1H>1D",
                }
            ],
            "entry_rules": [
                {
                    "name": "ALWAYS_BUY_CANDIDATE",
                    "condition": {
                        "type": "indicator_value",
                        "operator": ">",
                        "left_value": "indicator:lmr_gates:lmr_rsi_cross_ok",
                        "right_value": -1.0,
                    },
                    "position_side": "long",
                    "weight": 1.0,
                    "enabled": True,
                }
            ],
            "exit_rules": [
                {
                    "name": "خروج فوري: RSI 1H (14/14/2) تحت أو عند RSI 1D (10/14/12)",
                    "exit_type": "signal_exit",
                    "condition": {
                        "type": "indicator_value",
                        "operator": "<",
                        "left_value": "indicator:lmr_gates:lmr_rsi_cross_ok",
                        "right_value": 0.5,
                    },
                    "enabled": True,
                }
            ],
            "risk_management": {
                "stop_loss_percentage": 50.0,
                "take_profit_percentage": 99.0,
            },
        },
    )

    result = asyncio.run(engine.run_backtest(cfg))
    # Verify 1h, 1d, 3d warmup fetched using Binance lowercase TF names!
    assert "1h" in mock_ds.requested_tfs, f"1h warmup not requested: {mock_ds.requested_tfs}"
    assert "1d" in mock_ds.requested_tfs, f"1d warmup not requested: {mock_ds.requested_tfs}"
    assert "3d" in mock_ds.requested_tfs, f"3d warmup not requested: {mock_ds.requested_tfs}"

    # Verify result.lmr_drawings (exposed as chart_data.lmr_gates) has yellow shaded zones & indicator lines!
    lmr_cd = ((result.lmr_drawings or {}).get("by_symbol") or {}).get("STRKUSDT") or {}
    assert lmr_cd.get("rsi_cross_enabled") is True, f"Missing rsi_cross_enabled in chart_data: {list(lmr_cd.keys())}"
    zones_cd = lmr_cd.get("rsi_cross_shaded_zones") or []
    assert len(zones_cd) >= 2, f"Expected >=2 zones, got {len(zones_cd)}: counts={lmr_cd.get('counts')} zones={zones_cd}"
    assert len(lmr_cd.get("rsi_cross_lines") or []) >= 4

    # Verify active exit fired on BOTH main and additional positions!
    exit_reasons = [t.exit_reason or "" for t in result.trades]
    rsi_exits = [r for r in exit_reasons if "RSI 1H" in r or "Exit Signal" in r]
    assert len(rsi_exits) >= 2, f"Expected main + pyramid exit on RSI cross down! Got: {exit_reasons}"

    # Verify ZERO entries occurred while ind_lmr_rsi_cross_ok < 0.5!
    vc_by_ts = {vc.timestamp: vc for vc in result.visual_candles}
    for t in result.trades:
        # In next_open, signal bar is entry_time - 1 minute
        sig_ts = t.entry_time - timedelta(minutes=1)
        vc = vc_by_ts.get(sig_ts)
        if vc and vc.indicators:
            rc_val = vc.indicators.get("ind_lmr_rsi_cross_ok")
            assert rc_val is not None and float(rc_val) > 0.5, (
                f"VIOLATION: Entry at {t.entry_time} had ind_lmr_rsi_cross_ok={rc_val} on signal bar {sig_ts}!"
            )

    print(
        f"PASS 4/6 & 5/6: Full BacktestEngine verified — {len(result.trades)} trades, "
        f"{len(rsi_exits)} active RSI-cross exits (main+pyramid), 0 entries during 1H<=1D, "
        f"warmup TFs={sorted(set(mock_ds.requested_tfs))}"
    )


def test_6_warmup_label_mapping():
    assert BacktestEngine._lmr_label_to_data_tf("60") == "1h"
    assert BacktestEngine._lmr_label_to_data_tf("240") == "4h"
    assert BacktestEngine._lmr_label_to_data_tf("15") == "15m"
    assert BacktestEngine._lmr_label_to_data_tf("1D") == "1d"
    assert BacktestEngine._lmr_label_to_data_tf("3D") == "3d"
    assert BacktestEngine._lmr_label_to_data_tf("1W") == "1w"
    print("PASS 6/6: Warmup label mapping (_lmr_label_to_data_tf) 100% accurate")


def test_7_trailing_reclaim_auto_buy_blocked_when_1h_below_1d():
    """Verify trailing_reclaim_auto_buy is BLOCKED (and logged with gate_name='lmr_rsi_cross')
    when 2 green candles reclaim the trailing-stop high while RSI_1H <= RSI_1D!"""
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    # 0..30: rally -> opens LONG while RSI_1H > RSI_1D
    # 30..45: sharp drop (-8%) -> hits 5% trailing stop, locks trailing_reclaim_gate, AND drops RSI_1H < RSI_1D!
    # 45..55: 2 small green candles above trailing bar high, STILL while RSI_1H <= RSI_1D -> auto_buy MUST BE BLOCKED!
    closes = []
    px = 1.00
    for i in range(120):
        if i < 60:
            px += 0.0018   # Hour 0 rallies from 1.00 -> 1.108 (hour 0 closes at 1.108!) -> opens LONG
        elif i < 78:
            px -= 0.0045   # Hour 1 drops from 1.108 -> 1.027 (-7.3%) -> hits 5% trailing stop at ~1.052, RSI_1H drops << RSI_1D!
        elif i < 95:
            px += 0.0020   # Hour 1 green candles reclaim trailing stop high (~1.056) while STILL < 1.108 so RSI_1H < RSI_1D!
        else:
            px -= 0.0010
        closes.append(round(px, 6))
    df_1m = _make_candles_1m(start, closes)

    w_1h = _make_htf_warmup(start, count=80, step_hours=1, base_price=1.00, drift=0.0005)
    w_1d = []
    _px_d = 0.98
    _start_d = start - timedelta(days=60)
    for k in range(60):
        _px_d = max(0.2, _px_d + (0.012 if k % 2 == 0 else -0.010))
        w_1d.append({
            "time": int((_start_d + timedelta(days=k)).timestamp() * 1000),
            "open": _px_d * 0.999, "high": _px_d * 1.005, "low": _px_d * 0.995,
            "close": _px_d, "volume": 5000.0,
        })
    _shift_d = 1.00 - w_1d[-1]["close"]
    for c in w_1d:
        for k in ("open", "high", "low", "close"):
            c[k] = round(c[k] + _shift_d, 6)
    _shift_h = 1.00 - w_1h[-1]["close"]
    for c in w_1h:
        for k in ("open", "high", "low", "close"):
            c[k] = round(c[k] + _shift_h, 6)
    w_3d = _make_htf_warmup(start, count=40, step_hours=72, base_price=0.50, drift=0.015)

    mock_ds = _MockDataService(df_1m, {
        "1h": _htf_list_to_df(w_1h),
        "1d": _htf_list_to_df(w_1d),
        "3d": _htf_list_to_df(w_3d),
    })
    engine = BacktestEngine(data_service=mock_ds)
    cfg = BacktestConfig(
        name="TEST TRAIL-RECLAIM BLOCKED BY LMR-RSI-CROSS1",
        mode="standard",
        start_date=start,
        end_date=start + timedelta(minutes=119),
        timeframe="1m",
        market="crypto",
        symbols=["STRKUSDT"],
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=1,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        trailing_stop_percent=5.0,
        trailing_reclaim_gate=True,
        trailing_reclaim_bars=2,
        trailing_reclaim_auto_buy=True,
        trailing_reclaim_require_green=True,
        strategy_config={
            "name": "TEST-TR-BLOCK",
            "version": "1.0.0",
            "base_timeframe": "1m",
            "position_side": "long",
            "indicators": [
                {
                    "name": "lmr_gates",
                    "type": "momentum",
                    "enabled": True,
                    "params": {
                        "macd_upper_timeframe": "3D",
                        "macd_upper_fast": 5, "macd_upper_slow": 11, "macd_upper_signal": 4,
                        "macd_lower_timeframe": "1D",
                        "macd_lower_fast": 12, "macd_lower_slow": 26, "macd_lower_signal": 4,
                        "rsi_timeframe": "1D", "rsi_period": 10, "rsi_ma_length": 14, "rsi_bb_std": 2, "rsi_level": 50,
                        "rsi_cross_enabled": True,
                        "rsi_cross_fast_timeframe": "1h", "rsi_cross_fast_period": 14, "rsi_cross_fast_ma_length": 14, "rsi_cross_fast_bb_std": 2,
                        "rsi_cross_slow_timeframe": "1D", "rsi_cross_slow_period": 10, "rsi_cross_slow_ma_length": 14, "rsi_cross_slow_bb_std": 12,
                        "rsi_require_above_ma": False, "macd_require_above_signal": False,
                        "htf_mode": "live", "warmup_days": 180,
                    },
                }
            ],
            "execution_gates": [
                {"enabled": True, "on": "entry", "side": "long", "column": "ind_lmr_gate", "require": "value_above", "value": 0.5, "name": "LMR+RSI-CROSS"}
            ],
            "entry_rules": [
                {
                    "name": "ONLY_FIRST_BAR_SIGNAL",
                    "condition": {"type": "indicator_value", "operator": ">", "left_value": "indicator:lmr_gates:lmr_rsi_cross_ok", "right_value": 0.5},
                    "position_side": "long", "weight": 1.0, "enabled": True,
                }
            ],
            "exit_rules": [],
            "risk_management": {"stop_loss_percentage": 50.0, "take_profit_percentage": 99.0},
        },
    )
    result = asyncio.run(engine.run_backtest(cfg))
    # Verify NO auto_buy trade executed while ind_lmr_rsi_cross_ok < 0.5!
    vc_by_ts = {vc.timestamp: vc for vc in result.visual_candles}
    for t in result.trades:
        sig_ts = t.entry_time - timedelta(minutes=1)
        vc = vc_by_ts.get(sig_ts)
        if vc and vc.indicators:
            assert float(vc.indicators.get("ind_lmr_rsi_cross_ok") or 0) > 0.5, (
                f"VIOLATION: trailing_reclaim or entry fired at {t.entry_time} while RSI_1H <= RSI_1D!"
            )
    tr_skips = [s for s in (result.skipped_entry_points or []) if s.get("gate_name") == "lmr_rsi_cross"]
    assert len(tr_skips) >= 1, f"Expected >=1 lmr_rsi_cross auto-buy skip in skipped_entry_points, got {tr_skips}"
    print(f"PASS 7/7: trailing_reclaim_auto_buy 100% blocked when 1H<=1D (trades={len(result.trades)}, lmr_rsi_cross_skips={len(tr_skips)})")


def test_8_macd_require_positive_and_above_signal():
    """Verify Option 3 (macd_require_positive=True + macd_require_above_signal=True):
    blocks ALL bars where up_line<=0, lo_line<=0, up_line<=up_sig, or lo_line<=lo_sig!"""
    start = datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc)
    # 1) Downtrend warmup -> negative MACDs where 3D briefly pokes above 1D while still < 0!
    w_1d_neg = _make_htf_warmup(start, count=60, step_hours=24, base_price=2.0, drift=-0.015)
    w_3d_neg = _make_htf_warmup(start, count=40, step_hours=72, base_price=2.0, drift=-0.025)
    closes_bounce = [round(w_1d_neg[-1]["close"] + 0.002 * i, 6) for i in range(120)]
    df_neg = _make_candles_1m(start, closes_bounce)
    set_lmr_htf_context(w_1d_neg, "1D")
    set_lmr_htf_context(w_3d_neg, "3D")
    try:
        res_strict = lmr_gates(df_neg, macd_require_positive=True, macd_require_above_signal=True)
    finally:
        clear_lmr_htf_context()
    s = res_strict["series"]
    for i in range(len(df_neg)):
        if (s["lmr_macd_ok"][i] or 0) > 0.5:
            assert s["lmr_macd_upper_line"][i] > 0.0
            assert s["lmr_macd_lower_line"][i] > 0.0
            assert s["lmr_macd_upper_line"][i] > s["lmr_macd_upper_signal"][i]
            assert s["lmr_macd_lower_line"][i] > s["lmr_macd_lower_signal"][i]
            assert s["lmr_macd_upper_line"][i] > s["lmr_macd_lower_line"][i]

    # 2) Uptrend warmup -> positive MACDs with 3D > 1D and both > signal -> MUST pass!
    w_1d_pos = _make_htf_warmup(start, count=60, step_hours=24, base_price=0.5, drift=0.010)
    w_3d_pos = _make_htf_warmup(start, count=40, step_hours=72, base_price=0.3, drift=0.030)
    closes_up = [round(w_1d_pos[-1]["close"] + 0.005 * i, 6) for i in range(120)]
    df_pos = _make_candles_1m(start, closes_up)
    set_lmr_htf_context(w_1d_pos, "1D")
    set_lmr_htf_context(w_3d_pos, "3D")
    try:
        res_pos = lmr_gates(df_pos, macd_require_positive=True, macd_require_above_signal=True)
    finally:
        clear_lmr_htf_context()
    sp = res_pos["series"]
    passed = [i for i in range(len(df_pos)) if (sp["lmr_macd_ok"][i] or 0) > 0.5]
    assert len(passed) > 0, "Expected full bullish MACD bars to pass!"
    for i in passed:
        assert sp["lmr_macd_upper_line"][i] > sp["lmr_macd_lower_line"][i] > 0.0
        assert sp["lmr_macd_upper_line"][i] > sp["lmr_macd_upper_signal"][i]
        assert sp["lmr_macd_lower_line"][i] > sp["lmr_macd_lower_signal"][i]
    print(f"PASS 8/8: Full bullish MACD (line>0 & line>signal & 3D>1D) verified (passed={len(passed)} bars, 0 negative leaks)")


if __name__ == "__main__":
    test_1_backward_compat()
    test_2_live_intrabar_and_shading()
    test_4_and_5_full_engine_exit_and_entry_blocks()
    test_6_warmup_label_mapping()
    test_7_trailing_reclaim_auto_buy_blocked_when_1h_below_1d()
    test_8_macd_require_positive_and_above_signal()
    print("\nALL 8/8 LMR-RSI-CROSS1 + BULLISH MACD VERIFICATION TESTS PASSED!")
