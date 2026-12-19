#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ABSTAIN-CLOSE1 — تحليل تعريف الإشارة (خط الماكد مقابل خط الإشارة بدل الصفر).

مثل run_direct.py لكن يستخلص أيضاً السلاسل الكاملة لماكدي الدخول/الخروج
من result.indicator_data ويحلل:
  1) إحصاءات التقليب بين التعريفين (ok_old=خط>0 مقابل ok_new=خط>إشارة ·
     neg_old=خط<0 مقابل neg_new=خط<إشارة) + مناطق المشعلة القديمة/الجديدة.
  2) تحقق كل دخول: عند شمعة القرار الخطان فوق إشارتيهما (en_ok=1).
  3) تحقق كل خروج MACD-EXIT1: عند شمعة الإشارة الخطان تحت إشارتيهما
     (neg=1 و neg_hit=1 وتتابع>=2).
  4) مقارنة قبل/بعد مع ملف النتيجة القديمة (إن مُرّر كوسيط ثالث).
"""
import asyncio
import bisect
import json
import logging
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("app.providers.binance_provider").setLevel(logging.WARNING)

import numpy as np  # noqa: E402

from app.database import init_db  # noqa: E402


def _safe(v):
    import pandas as pd
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if v is not None and type(v).__module__ == "numpy":
        try:
            return v.item()
        except Exception:
            pass
    return v


def _to_ms(x):
    if x is None:
        return None
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        v = float(x)
        if v > 1e12:
            return int(v)
        if v > 1e9:
            return int(v * 1000.0)
        return None
    import pandas as pd
    try:
        ts = pd.Timestamp(x)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        else:
            ts = ts.tz_convert("UTC")
        return int(ts.timestamp() * 1000.0)
    except Exception:
        return None


def _series(ind_data, col):
    src = ind_data.get(col)
    if src is None:
        return None, None
    ts = None
    vals = None
    if isinstance(src, dict):
        for k in ("timestamps", "times", "index"):
            if k in src:
                ts = src[k]
                break
        for k in ("values", "data", "series"):
            if k in src:
                vals = src[k]
                break
    elif isinstance(src, (list, tuple)) and len(src) == 2:
        ts, vals = src
    if ts is None or vals is None:
        return None, None
    ts_ms = [_to_ms(x) for x in ts]
    arr = np.array([float(v) if v is not None else np.nan for v in vals], dtype=float)
    return ts_ms, arr


def _run_len_hit(neg, need):
    n = neg.size
    run = np.zeros(n, dtype=float)
    if n:
        csum = np.cumsum(neg)
        zeros_at = np.where(neg <= 0, np.arange(n), -1)
        last_zero = np.maximum.accumulate(zeros_at)
        off = np.where(last_zero >= 0, csum[np.clip(last_zero, 0, n - 1)], 0)
        run = (csum - off).astype(float)
    return run, (run >= float(need)).astype(float)


async def main(config_path, out_path, before_path=None):
    from app.backtest.engine1 import BacktestEngine
    from app.backtest.schemas import BacktestConfig
    from app.database import async_session_maker
    from app.services.candle_cache import CachedDataService
    from app.services.data_service import DataService

    await init_db()
    with open(config_path) as f:
        config_dict = json.load(f)
    config = BacktestConfig(**config_dict)
    label = config.name[:60]

    async with async_session_maker() as db:
        data_service = DataService(db)
        try:
            cached_service = CachedDataService(data_service, session_maker=async_session_maker)
        except Exception:
            cached_service = data_service
        engine = BacktestEngine(cached_service)
        print(f"=== RUN: {label}", flush=True)
        result = await engine.run_backtest(config)

        trades = result.trades or []
        trades_compact = []
        for t in trades:
            trades_compact.append({
                "id": getattr(t, "id", None),
                "side": str(getattr(t, "side", "")),
                "entry_time": str(getattr(t, "entry_time", "")),
                "entry_price": _safe(getattr(t, "entry_price", None)),
                "exit_time": str(getattr(t, "exit_time", "")),
                "exit_price": _safe(getattr(t, "exit_price", None)),
                "pnl": _safe(getattr(t, "pnl", None)),
                "pnl_pct": _safe(getattr(t, "pnl_percentage", getattr(t, "pnl_pct", None))),
                "exit_reason": _safe(getattr(t, "exit_reason", None)),
                "entry_reason": _safe(getattr(t, "entry_reason", None)),
            })

        summary = {
            "name": config.name,
            "total_pnl_percent": result.total_pnl_percent,
            "total_trades": result.total_trades,
            "win_rate": result.win_rate,
            "max_drawdown_percent": result.max_drawdown_percent,
            "sharpe_ratio": result.sharpe_ratio,
            "final_capital": result.final_capital,
            "execution_time_seconds": result.execution_time_seconds,
        }

        ind = result.indicator_data or {}
        cols = {
            "en1_line": "ind_lmr_entry_macd_4h_line",
            "en1_sig": "ind_lmr_entry_macd_4h_signal",
            "en2_line": "ind_lmr_entry_macd_1h_line",
            "en2_sig": "ind_lmr_entry_macd_1h_signal",
            "en_ok": "ind_lmr_entry_macd_ok",
            "ex1_line": "ind_lmr_exit_macd_4h_line",
            "ex1_sig": "ind_lmr_exit_macd_4h_signal",
            "ex2_line": "ind_lmr_exit_macd_1h_line",
            "ex2_sig": "ind_lmr_exit_macd_1h_signal",
            "ex_neg": "ind_lmr_exit_macd_neg",
            "ex_neg_run": "ind_lmr_exit_macd_neg_run",
            "ex_neg_hit": "ind_lmr_exit_macd_neg_hit",
        }
        series = {}
        for k, col in cols.items():
            ts, arr = _series(ind, col)
            series[k] = {"ts": ts, "arr": arr, "col": col}
        found = {k: bool(v["arr"] is not None) for k, v in series.items()}

        analysis = {
            "columns_found": found,
            "indicator_data_key_sample": [str(k) for k in list(ind.keys())[:40]],
        }
        base = series.get("en_ok")
        if base and base["arr"] is not None and base["ts"]:
            ts = base["ts"]
            n = len(ts)

            def g(k):
                s = series.get(k)
                return s["arr"] if s and s["arr"] is not None else np.full(n, np.nan)

            en1_line, en1_sig, en2_line, en2_sig = g("en1_line"), g("en1_sig"), g("en2_line"), g("en2_sig")
            ex1_line, ex1_sig, ex2_line, ex2_sig = g("ex1_line"), g("ex1_sig"), g("ex2_line"), g("ex2_sig")
            en_ok, ex_neg, ex_run, ex_hit = g("en_ok"), g("ex_neg"), g("ex_neg_run"), g("ex_neg_hit")

            valid_en = (~np.isnan(en1_line)) & (~np.isnan(en2_line)) & (~np.isnan(en1_sig)) & (~np.isnan(en2_sig))
            valid_ex = (~np.isnan(ex1_line)) & (~np.isnan(ex2_line)) & (~np.isnan(ex1_sig)) & (~np.isnan(ex2_sig))

            ok_old = (valid_en & (en1_line > 0.0) & (en2_line > 0.0)).astype(float)
            ok_new = np.where(~np.isnan(en_ok), en_ok, 0.0)
            neg_old = (valid_ex & (ex1_line < 0.0) & (ex2_line < 0.0)).astype(float)
            neg_new = np.where(~np.isnan(ex_neg), ex_neg, 0.0)

            ok_recomputed = (valid_en & (en1_line > en1_sig) & (en2_line > en2_sig)).astype(float)
            neg_recomputed = (valid_ex & (ex1_line < ex1_sig) & (ex2_line < ex2_sig)).astype(float)
            ok_match = bool(np.array_equal(ok_new.astype(bool), ok_recomputed.astype(bool)))
            neg_match = bool(np.array_equal(neg_new.astype(bool), neg_recomputed.astype(bool)))

            run_old, hit_old = _run_len_hit(neg_old, 2.0)
            _run_new, hit_new = _run_len_hit(neg_new, 2.0)
            hit_col = np.where(~np.isnan(ex_hit), ex_hit, 0.0)
            hit_match = bool(np.array_equal(hit_new.astype(bool), hit_col.astype(bool)))

            def zones(hit):
                zz = []
                on = False
                st = -1
                for i in range(n):
                    if hit[i] > 0.5 and not on:
                        on, st = True, i
                    elif hit[i] <= 0.5 and on:
                        on = False
                        zz.append((int(st), int(i - 1)))
                if on:
                    zz.append((int(st), int(n - 1)))
                return zz

            z_old, z_new = zones(hit_old), zones(hit_new)

            analysis["series_stats"] = {
                "bars": n,
                "entry_side": {
                    "ok_old_above_zero_bars": int(ok_old.sum()),
                    "ok_new_above_signal_bars": int(ok_new.sum()),
                    "flip_bars_total": int((ok_old.astype(bool) != ok_new.astype(bool)).sum()),
                    "flip_old1_new0": int((ok_old.astype(bool) & ~ok_new.astype(bool)).sum()),
                    "flip_old0_new1": int((~ok_old.astype(bool) & ok_new.astype(bool)).sum()),
                },
                "exit_side": {
                    "neg_old_below_zero_bars": int(neg_old.sum()),
                    "neg_new_below_signal_bars": int(neg_new.sum()),
                    "flip_bars_total": int((neg_old.astype(bool) != neg_new.astype(bool)).sum()),
                    "flip_old1_new0": int((neg_old.astype(bool) & ~neg_new.astype(bool)).sum()),
                    "flip_old0_new1": int((~neg_old.astype(bool) & neg_new.astype(bool)).sum()),
                    "hit_zones_old": len(z_old),
                    "hit_zones_new": len(z_new),
                },
                "internal_consistency": {
                    "ok_column_matches_recompute": ok_match,
                    "neg_column_matches_recompute": neg_match,
                    "hit_column_matches_recompute": hit_match,
                },
            }

            def idx_of(iso):
                ms = _to_ms(iso)
                if ms is None:
                    return None
                i = bisect.bisect_left(ts, ms)
                if i >= n:
                    i = n - 1
                if i > 0 and abs(ts[i] - ms) > abs(ts[i - 1] - ms):
                    i = i - 1
                return i

            def snap(i):
                if i is None or i < 0 or i >= n:
                    return None
                return {
                    "i": int(i),
                    "time_ms": ts[i],
                    "en1_line": _safe(en1_line[i]), "en1_sig": _safe(en1_sig[i]),
                    "en2_line": _safe(en2_line[i]), "en2_sig": _safe(en2_sig[i]),
                    "en_ok_new": _safe(en_ok[i]), "ok_old": _safe(ok_old[i]),
                    "ex1_line": _safe(ex1_line[i]), "ex1_sig": _safe(ex1_sig[i]),
                    "ex2_line": _safe(ex2_line[i]), "ex2_sig": _safe(ex2_sig[i]),
                    "neg_new": _safe(ex_neg[i]), "neg_old": _safe(neg_old[i]),
                    "neg_run": _safe(ex_run[i]), "neg_hit": _safe(ex_hit[i]),
                }

            trade_checks = []
            for t in trades_compact:
                i_ent = idx_of(t["entry_time"])
                i_ex = idx_of(t["exit_time"])
                chk = {
                    "trade_id": t["id"],
                    "entry_time": t["entry_time"][:19],
                    "exit_time": t["exit_time"][:19],
                    "exit_reason": (t["exit_reason"] or "")[:130],
                    "entry_bars": {f"idx_minus{abs(d) if d < 0 else d}": snap(None if i_ent is None else i_ent + d)
                                   for d in (-2, -1, 0)},
                    "exit_bars": {f"idx_minus{abs(d) if d < 0 else d}": snap(None if i_ex is None else i_ex + d)
                                  for d in (-2, -1, 0)},
                }
                ent_ok = None
                if i_ent is not None and i_ent - 1 >= 0:
                    s = snap(i_ent - 1)
                    ent_ok = bool(s["en_ok_new"] == 1.0)
                chk["entry_gate_open_at_decision_bar"] = ent_ok
                if "MACD-EXIT1" in str(t["exit_reason"] or ""):
                    detail = None
                    if i_ex is not None and i_ex - 1 >= 0:
                        s = snap(i_ex - 1)
                        both_below = (
                            s["ex1_line"] is not None and s["ex1_sig"] is not None
                            and s["ex1_line"] < s["ex1_sig"]
                            and s["ex2_line"] is not None and s["ex2_sig"] is not None
                            and s["ex2_line"] < s["ex2_sig"])
                        detail = {
                            "both_below_signal_at_signal_bar": bool(both_below),
                            "neg_new_at_signal_bar": s["neg_new"],
                            "neg_hit_at_signal_bar": s["neg_hit"],
                            "neg_run_at_signal_bar": s["neg_run"],
                            "neg_old_at_signal_bar": s["neg_old"],
                            "ex1_line": s["ex1_line"], "ex1_sig": s["ex1_sig"],
                            "ex2_line": s["ex2_line"], "ex2_sig": s["ex2_sig"],
                        }
                    chk["macd_exit1_verification"] = detail
                trade_checks.append(chk)
            analysis["trades"] = trade_checks

        out = {"summary": summary, "trades": trades_compact, "analysis": analysis}

        if before_path and os.path.exists(before_path):
            with open(before_path) as f:
                before = json.load(f)
            bsum = before.get("summary") or {}
            out["before_after"] = {
                "before_file": os.path.basename(before_path),
                "before_summary": {k: bsum.get(k) for k in (
                    "total_pnl_percent", "total_trades", "win_rate",
                    "max_drawdown_percent", "sharpe_ratio")},
                "after_summary": {k: summary.get(k) for k in (
                    "total_pnl_percent", "total_trades", "win_rate",
                    "max_drawdown_percent", "sharpe_ratio")},
                "before_trades": [
                    {"entry_time": (t.get("entry_time") or "")[:19],
                     "exit_time": (t.get("exit_time") or "")[:19],
                     "exit_reason": (t.get("exit_reason") or "")[:80]}
                    for t in (before.get("trades") or [])],
            }

        with open(out_path, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

        print("=== SUMMARY ===")
        for k, v in summary.items():
            print(f"  {k}: {v}")
        print(f"=== TRADES ({len(trades_compact)}) ===")
        for t in trades_compact:
            print(f"  #{t['id']} entry={t['entry_price']} @ {t['entry_time'][:19]} "
                  f"-> exit={t['exit_price']} @ {t['exit_time'][:19]} | pnl={t['pnl']} "
                  f"({t['pnl_pct']}%) | reason: {(t['exit_reason'] or '')[:90]}")
        if "series_stats" in analysis:
            print("=== SERIES FLIP STATS ===")
            print(json.dumps(analysis["series_stats"], ensure_ascii=False, indent=1))
            print("=== TRADE CHECKS ===")
            for chk in analysis.get("trades", []):
                print(f"  trade#{chk['trade_id']} entry_gate_open_at_decision_bar="
                      f"{chk.get('entry_gate_open_at_decision_bar')}")
                if chk.get("macd_exit1_verification"):
                    v = chk["macd_exit1_verification"]
                    print(f"    MACD-EXIT1 check: both_below_signal={v['both_below_signal_at_signal_bar']} "
                          f"neg_hit={v['neg_hit_at_signal_bar']} neg_run={v['neg_run_at_signal_bar']} "
                          f"neg_old={v['neg_old_at_signal_bar']} ex1={v['ex1_line']}<sig1={v['ex1_sig']} "
                          f"ex2={v['ex2_line']}<sig2={v['ex2_sig']}")
        if not all(found.values()):
            print(f"!!! WARNING: some columns not found: { {k: v for k, v in found.items() if not v} }")
            print(f"!!! indicator_data key sample: {analysis.get('indicator_data_key_sample')}")
        del result
        return 0


if __name__ == "__main__":
    cfg = sys.argv[1]
    outp = sys.argv[2]
    beforep = sys.argv[3] if len(sys.argv) > 3 else None
    sys.exit(asyncio.run(main(cfg, outp, beforep)))
