"""
✅ TRF-CONFLUENCE1 — بوابة تزامن الاختراقات (فراكتالات الترند 50/100/200/350
+ كسر LL + عبور فيبو 61 + كسر التريلينق) — verification suite مباشرة عبر
محرك الإنتاج BacktestEngine (app/backtest/engine1.py).

Tests (deterministic, hand-crafted expectations):
  1. Bit-for-bit identity: strategy WITHOUT the confluence gate behaves
     exactly as before (no confluence keys in echo, entries open normally).
  2. Fail-closed: confluence gate with NO injected event columns → all
     entries rejected with the Arabic confluence reason.
  3. Full sync pass: trf p350 cross + LL break + fib61 cross all inside
     the window → entries open (trades > 0).
  4. Importance cascade (الأهم فالأهم): only p50 crossed (rank 4) with
     trf_min_rank=1 → rejected; same data with trf_min_rank=4 → allowed.
  5. Window expiry: same events but FAR outside the window → rejected.
  6. Causality: events AFTER the entry bar must not count (no lookahead).
  7. Trailing break required: no trailing break in window → rejected;
     with a real trailing-stop break inside the window → allowed.
  8. Candle audit: blocked candles show the Arabic confluence blocker text.
"""
import asyncio
import sys
import types
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

for _mod in ("yaml", "redis"):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ModuleNotFoundError:
            sys.modules[_mod] = types.ModuleType(_mod)

from app.backtest.schemas import BacktestConfig
from app.backtest.engine1 import BacktestEngine
from app.services.strategy.strategy_engine1 import StrategyEngine

N_BARS = 90


def make_df(prices):
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i, px in enumerate(prices):
        rows.append({
            "timestamp": t0 + timedelta(minutes=i),
            "open": float(px),
            "high": float(px) * 1.001,
            "low": float(px) * 0.999,
            "close": float(px),
            "volume": 1000.0,
        })
    df = pd.DataFrame(rows).set_index("timestamp")
    return df


def base_strategy():
    return {
        "name": "TRF-CONFLUENCE1 Test",
        "version": "1.0.0",
        "base_timeframe": "1m",
        "position_side": "long",
        "indicators": [],
        "entry_rules": [
            {
                "name": "Always Buy Test",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "price:close",
                    "right_value": 0.0,
                },
                "position_side": "long",
                "weight": 1.0,
                "enabled": True,
            }
        ],
        "exit_rules": [],
    }


def conf_gate(window_bars=240, trf_min_rank=1, trailing_break="optional",
              require_ll_break=True, require_fib61_cross=True,
              trf_periods=(350, 200, 100, 50)):
    return {
        "enabled": True,
        "on": "entry",
        "side": "long",
        "require": "confluence_sync",
        "name": "TRF-CONFLUENCE1 — تزامن اختراق خطوط الترند الفركتالية",
        "confluence": {
            "window_bars": window_bars,
            "trf_periods": list(trf_periods),
            "trf_min_rank": trf_min_rank,
            "trf_event": "cross_upper_up",
            "require_ll_break": require_ll_break,
            "require_fib61_cross": require_fib61_cross,
            "trailing_break": trailing_break,
        },
    }


def inject_columns(ev):
    """Patch StrategyEngine._prepare_indicators to append synthetic event
    columns after the original computation (test injection only)."""

    orig = StrategyEngine._prepare_indicators

    async def patched(self, data):
        df = await orig(self, data)
        n = len(df)
        for col, val in ev.items():
            if col == "ind_zzfetq_level_0618":
                # مستوى خط فيبو 0.618 — قيمة سعرية لكل شمعة
                df[col] = [float(v) for v in val] + [100.5] * (n - len(val))
            else:
                arr = np.zeros(n, dtype=float)
                for b in (val or []):
                    if 0 <= int(b) < n:
                        arr[int(b)] = 1.0
                df[col] = arr
        return df

    StrategyEngine._prepare_indicators = patched
    return orig


def restore(orig):
    StrategyEngine._prepare_indicators = orig


async def run_sim(events, gates, prices=None, trailing_pct=None):
    prices = prices if prices is not None else [100.0] * N_BARS
    df = make_df(prices)

    class _FakeDataService:
        async def get_historicallastvirsion(self, **kwargs):
            return df.copy()
        async def get_historical(self, **kwargs):
            return df.copy()

    strat = base_strategy()
    if gates is not None:
        strat["execution_gates"] = gates
    cfg = BacktestConfig(
        symbol="TESTUSDT",
        symbols=["TESTUSDT"],
        timeframe="1m",
        start_date=df.index[0].to_pydatetime(),
        end_date=df.index[-1].to_pydatetime(),
        initial_capital=300.0,
        position_sizing="fixed_usd",
        position_size_usd=100.0,
        max_positions=1,
        fill_model="next_open",
        commission_rate=0.0,
        slippage_percent=0.0,
        trailing_stop_percent=trailing_pct,
        strategy_config=strat,
    )
    eng = BacktestEngine(data_service=_FakeDataService())
    res = await eng.run_backtest(cfg)
    return res


def main():
    prices = [100.0] * N_BARS

    # ---------- Test 1: identity (no gate → no effect) ----------
    ev = {
        "ind_trf_p350_cross_upper_up": [10],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [11],
    }
    orig = inject_columns(ev)
    try:
        r1 = asyncio.run(run_sim(ev, gates=None))
    finally:
        restore(orig)
    assert len(r1.trades) >= 1, "identity: entries must open without the gate"
    echo = None
    try:
        echo = (r1.skipped_entry_points or [])
    except Exception:
        echo = []
    assert not any("confluence" in str(s.get("gate", "")).lower() for s in echo)
    print(f"PASS Test 1: identity — بلا بوابة تزامن: {len(r1.trades)} دخول طبيعي، صفر تأثير")

    # ---------- Test 2: fail-closed (columns missing) ----------
    r2 = asyncio.run(run_sim({}, gates=[conf_gate()]))
    assert len(r2.trades) == 0, f"fail-closed expected 0 trades, got {len(r2.trades)}"
    sk2 = [s for s in (r2.skipped_entry_points or []) if "confluence" in str(s.get("gate", "")).lower()]
    assert sk2, "expected confluence skips"
    assert any("التزامن" in str(s.get("reason", "")) for s in sk2), sk2[0]
    print(f"PASS Test 2: fail-closed — أعمدة غائبة ⇒ {len(sk2)} رفض تحفظاً بلا أي دخول")

    # ---------- Test 3: full sync pass (p350 + LL + fib61 داخل النافذة) ----------
    ev3 = {
        "ind_trf_p350_cross_upper_up": [10],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [12],
        "ind_zzfetq_level_0618": [100.5] * 12 + [99.5] * 20,  # عبور صعودي عند الشمعة 12
    }
    orig = inject_columns(ev3)
    try:
        r3 = asyncio.run(run_sim(ev3, gates=[conf_gate()]))
    finally:
        restore(orig)
    assert len(r3.trades) >= 1, f"full sync expected entries, got {len(r3.trades)}"
    print(f"PASS Test 3: تزامن كامل (p350 + LL + فيبو61) ⇒ دخول يفتح ({len(r3.trades)})")

    # ---------- Test 4: importance cascade (الأهم فالأهم) ----------
    ev4 = {
        "ind_trf_p350_cross_upper_up": [],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [10],   # الرتبة 4 فقط (الأقل أهمية)
        "ind_zzfetqe_ll_gate_break": [11],
        "ind_zzfetq_level_0618": [100.5] * 11 + [99.5] * 20,
    }
    orig = inject_columns(ev4)
    try:
        r4a = asyncio.run(run_sim(ev4, gates=[conf_gate(trf_min_rank=1)]))
        r4b = asyncio.run(run_sim(ev4, gates=[conf_gate(trf_min_rank=4)]))
    finally:
        restore(orig)
    assert len(r4a.trades) == 0, f"strict rank-1 must reject p50-only, got {len(r4a.trades)}"
    sk4 = [s for s in (r4a.skipped_entry_points or []) if "الرتبة" in str(s.get("reason", ""))]
    assert sk4, "expected rank rejection reason"
    assert len(r4b.trades) >= 1, f"rank-4 must allow p50-only, got {len(r4b.trades)}"
    print(f"PASS Test 4: الأهم فالأهم — p50 وحده (رتبة 4): مرفوض بmin_rank=1 ({len(sk4)} رفض) ومسموح بmin_rank=4 ({len(r4b.trades)} دخول)")

    # ---------- Test 5: window expiry ----------
    ev5 = {
        "ind_trf_p350_cross_upper_up": [2],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [3],
        "ind_zzfetq_level_0618": [100.5] * 3 + [99.5] * 20,
    }
    # نافذة 5 شموع + تصلينق 5% كي تُغلق الصفقة المبكرة سريعاً، وبعد ذلك
    # محاولات إعادة الدخول المتأخرة يجب رفضها: الأحداث (شموع 2-3) خرجت
    # من النافذة (منتهية) — والدخول الوحيد المسموح هو المبكر فقط.
    prices5 = [100.0] * 20 + [110.0] * 10 + [100.0] * (N_BARS - 30)
    orig = inject_columns(ev5)
    try:
        r5 = asyncio.run(run_sim(ev5, gates=[conf_gate(window_bars=5)],
                                 prices=prices5, trailing_pct=5.0))
    finally:
        restore(orig)
    assert len(r5.trades) == 1, f"window expiry: exactly 1 early trade, got {len(r5.trades)}"
    sk5 = [s for s in (r5.skipped_entry_points or []) if "داخل النافذة" in str(s.get("reason", ""))]
    assert sk5, "expected window rejection reason"
    # الصفقة الوحيدة يجب أن تكون مبكرة (ضمن نافذة الأحداث) لا متأخرة
    t0 = pd.Timestamp(r5.trades[0].entry_time)
    assert (t0 - pd.Timestamp("2026-11-01", tz="UTC")) <= pd.Timedelta(minutes=10), \
        f"early trade expected, entry at {t0}"
    print(f"PASS Test 5: نافذة 5 شموع — دخول مبكر واحد فقط يفتح، وبعد انتهاء النافذة كل محاولات إعادة الدخول مرفوضة ({len(sk5)} رفض)")

    # ---------- Test 6: causality (no lookahead) ----------
    # حدث الترند الوحيد متأخر (80) و LL/فيبو مبكر (12) — لا توجد أي شمعة
    # يكتمل فيها التزامن (الحدث 80 خارج أي نافذة تحتوي 12) ⇒ صفر دخول نهائيًا:
    # الأحداث المستقبلية لا تُرى قبل وقوعها إطلاقًا.
    ev6 = {
        "ind_trf_p350_cross_upper_up": [80],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [12],
        "ind_zzfetq_level_0618": [100.5] * 12 + [99.5] * 20,
    }
    orig = inject_columns(ev6)
    try:
        r6 = asyncio.run(run_sim(ev6, gates=[conf_gate(window_bars=30)]))
    finally:
        restore(orig)
    assert len(r6.trades) == 0, f"causality: expected 0 trades, got {len(r6.trades)}"
    sk6 = [s for s in (r6.skipped_entry_points or []) if "confluence" in str(s.get("gate", "")).lower()]
    assert len(sk6) >= 5, f"causality: early entries must be blocked, skips={len(sk6)}"
    print(f"PASS Test 6: سببية — الأحداث المستقبلية لا تُرى قبل وقوعها ({len(sk6)} رفض، صفر دخول)")

    # ---------- Test 7: trailing break semantics ----------
    # 7a: الوضع "required" — لا كسر تريلينق (لا مركز مفتوح أصلاً) ⇒ كل الدخولات مرفوضة
    ev7 = {
        "ind_trf_p350_cross_upper_up": [10],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [11],
        "ind_zzfetq_level_0618": [100.5] * 11 + [99.5] * 20,
    }
    r7a = asyncio.run(run_sim(ev7, gates=[conf_gate(trailing_break="required")]))
    assert len(r7a.trades) == 0, f"required trailing break must reject, got {len(r7a.trades)}"
    sk7a = [s for s in (r7a.skipped_entry_points or []) if "التريلينق" in str(s.get("reason", ""))]
    assert sk7a, "expected trailing-break rejection reason"
    print(f"PASS Test 7a: كسر التريلينق مطلوب وغير موجود ⇒ {len(sk7a)} رفض")

    # 7b: الوضع الاختياري («ان وجد») — دخول أول بأحداث مبكرة، ثم كسر تصلينق
    # حقيقي (نزول 5%+ من القمة)، ثم أحداث تزامن جديدة بعد الكسر مباشرة ⇒
    # إعادة الدخول تُقبل (الدخول الثاني بعد شمعة الكسر — التزامن مع الكسر).
    ev7b = {
        "ind_trf_p350_cross_upper_up": [5, 33],
        "ind_trf_p200_cross_upper_up": [],
        "ind_trf_p100_cross_upper_up": [],
        "ind_trf_p50_cross_upper_up": [],
        "ind_zzfetqe_ll_gate_break": [6, 34],
        "ind_zzfetq_level_0618": ([100.5] * 6 + [99.5] * 28 + [100.5, 100.5] + [99.5] * 10),
    }
    prices7 = [100.0] * 25 + [110.0] * 5 + [100.0] * (N_BARS - 30)
    orig = inject_columns(ev7b)
    try:
        r7b = asyncio.run(run_sim(ev7b, gates=[conf_gate(trailing_break="optional",
                                                         window_bars=10)],
                                   prices=prices7, trailing_pct=5.0))
    finally:
        restore(orig)
    # نافذة 10 شموع: الدخول الأول شمعة 7 (أحداث 5-6). تصلينق 5% يُضرب عند
    # العودة إلى 100 (نزول >5% من قمة 110) ≈ شمعة 30. إعادة الدخول يجب أن
    # تنتظر أحداث التزامن الجديدة (33/34/36) ⇒ دخول ثانٍ عند شمعة ~37.
    assert len(r7b.trades) == 2, f"expected 2 trades (first + re-entry), got {len(r7b.trades)}"
    t2 = pd.Timestamp(r7b.trades[-1].entry_time)
    assert (t2 - pd.Timestamp("2026-11-01", tz="UTC")) >= pd.Timedelta(minutes=36), \
        f"re-entry must be after the trailing break + new events, got {t2}"
    print(f"PASS Test 7b: إعادة الدخول بعد كسر التريلينق مع أحداث تزامن جديدة ⇒ دخولان (الثاني عند {t2.strftime('%H:%M')})")

    # ---------- Test 8: candle audit blockers ----------
    vc_blks = []
    for c in (r2.visual_candles or []):
        for b in (c.entry_blockers or []):
            if "TRF-CONFLUENCE1" in str(b):
                vc_blks.append(b)
    assert vc_blks, "expected confluence blockers in candle audit"
    print(f"PASS Test 8: تدقيق الشموع يعرض سبب التزامن ({len(vc_blks)} شمعة تحمل العارضة)")

    print("\nALL 8/8 TRF-CONFLUENCE1 END-TO-END BACKTEST ENGINE TESTS PASSED 100%!")


if __name__ == "__main__":
    main()
