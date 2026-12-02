# app/routers/eval.py
"""✅ R70 §3.13/§10.4 — محرك التقييم (EVAL) — 37 نقطة · 28 مساراً.

الراوتر معزول كلياً تحت /api/v1/eval — لا يستورد من radar/exec أبداً
(قاعدة الاستيراد الحديدي §12.2). المظروف الموحد (§10.2) وكتالوج
الأخطاء (§10.6) يسريان حرفياً على كل نقطة.
"""
from __future__ import annotations

import asyncio
import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.envelope import (
    AppError,
    assert_sort_column,
    build_meta,
    ok_data,
    parse_filters,
)
from app.models.eval_models import (
    EvalResult,
    EvalRun,
    StrategyBinding,
    StrategyBindingCoin,
)
from app.models.store_models import StoreResyncLog
from app.schemas.eval_dto import (
    BindingHeader,
    BindingCoin,
    CoinDetail,
    CreateBindingRequest,
    CreateEvalRunRequest,
    EvalResultRow,
    ExcludedRow,
    RunSummary,
    SelectionRuleRequest,
    SelectionUpdateRequest,
    SourcesUpdateRequest,
    StoreResyncRequest,
    UpdateBindingRequest,
    WorkerStatus,
    ComputeUpdateRequest,
    WorkersUpdateRequest,
)
from app.services import blacklist_service, candle_store, market_catalog
from app.services.eval_coordinator import coordinator
from app.services.fetch_engines import dispatcher
from app.services.r70_db import r70_session_maker

router = APIRouter(tags=["R70 · محرك التقييم EVAL"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        d = d.astimezone(timezone.utc)
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


# ---------------------------------------------------------------------------
# تحويل الصفوف إلى DTO
# ---------------------------------------------------------------------------
def _run_summary(run: EvalRun, counts: Optional[Dict] = None) -> Dict:
    prog = run.progress or {}
    return {
        "run_id": int(run.id),
        "source_type": run.source_type,
        "source_task_id": run.source_task_id,
        "source_backtest_id": run.source_backtest_id,
        "strategy_name": run.strategy_name,
        "quote_asset": run.quote_asset,
        "date_from": run.date_from,
        "date_to": run.date_to,
        "workers": run.workers,
        "compute_mode": run.compute_mode,
        "engine_core_version": run.engine_core_version,
        "state": run.state,
        "progress": prog if run.state not in ("created",) else None,
        "counts": counts or {
            "total": prog.get("total", 0), "done": prog.get("done", 0),
            "failed": prog.get("failed", 0), "excluded": prog.get("excluded", 0),
        },
        "created_at": _iso(run.created_at),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "error": run.error,
    }


_RESULT_COLUMNS = {
    "symbol", "status", "excluded_reason", "error", "listing_date",
    "effective_start", "effective_end", "window_days", "flags", "candles_count",
    "data_source", "data_gaps", "initial_capital", "final_capital", "total_pnl",
    "total_pnl_pct", "gross_profit", "gross_loss", "total_trades",
    "winning_trades", "losing_trades", "win_rate_pct", "loss_rate_pct",
    "profit_factor", "expectancy", "avg_trade_pnl", "best_trade", "worst_trade",
    "max_drawdown_pct", "max_drawdown_abs", "sharpe", "sortino", "calmar",
    "duration_ms", "evaluated_at", "verdict", "verdict_reason", "selected",
}

_SORTABLE_NUM = {
    "total_pnl", "total_pnl_pct", "win_rate_pct", "total_trades",
    "profit_factor", "max_drawdown_pct", "final_capital", "sharpe", "sortino",
    "calmar", "expectancy", "window_days", "candles_count", "duration_ms",
}


def _result_row(r: EvalResult) -> Dict:
    return {
        "symbol": r.symbol, "status": r.status,
        "excluded_reason": r.excluded_reason, "error": r.error,
        "listing_date": r.listing_date, "effective_start": r.effective_start,
        "effective_end": r.effective_end, "window_days": r.window_days,
        "flags": r.flags or [], "candles_count": r.candles_count,
        "data_source": r.data_source, "data_gaps": r.data_gaps,
        "initial_capital": r.initial_capital, "final_capital": r.final_capital,
        "total_pnl": r.total_pnl, "total_pnl_pct": r.total_pnl_pct,
        "gross_profit": r.gross_profit, "gross_loss": r.gross_loss,
        "total_trades": r.total_trades, "winning_trades": r.winning_trades,
        "losing_trades": r.losing_trades, "win_rate_pct": r.win_rate_pct,
        "loss_rate_pct": r.loss_rate_pct, "profit_factor": r.profit_factor,
        "expectancy": r.expectancy, "avg_trade_pnl": r.avg_trade_pnl,
        "best_trade": r.best_trade, "worst_trade": r.worst_trade,
        "max_drawdown_pct": r.max_drawdown_pct,
        "max_drawdown_abs": r.max_drawdown_abs,
        "sharpe": r.sharpe, "sortino": r.sortino, "calmar": r.calmar,
        "duration_ms": r.duration_ms, "evaluated_at": _iso(r.evaluated_at),
        "verdict": r.verdict, "verdict_reason": r.verdict_reason,
        "selected": bool(r.selected),
    }


def _apply_filters(rows: List[Dict], filters: List[Dict]) -> List[Dict]:
    out = rows
    for f in filters:
        col, op, val = f["column"], f["op"], f["value"]

        def _num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return v

        def _match(row):
            cell = row.get(col)
            if op == "eq":
                if col in _SORTABLE_NUM or isinstance(cell, (int, float)):
                    return cell is not None and _num(cell) == _num(val)
                return str(cell) == str(val)
            if cell is None:
                return False
            if op == "gte":
                return _num(cell) >= _num(val)
            if op == "lte":
                return _num(cell) <= _num(val)
            if op == "between":
                lo, hi = _num(val[0]), _num(val[1])
                return lo <= _num(cell) <= hi
            return True

        out = [r for r in out if _match(r)]
    return out


def _sort_rows(rows: List[Dict], sort_by: str, order: str) -> List[Dict]:
    def key(r):
        v = r.get(sort_by)
        if v is None:
            return (0, 0.0, "")
        if isinstance(v, bool):
            return (1, float(v), "")
        if isinstance(v, (int, float)):
            return (1, float(v), "")
        return (2, 0.0, str(v))

    return sorted(rows, key=key, reverse=(order == "desc"))


async def _get_run(run_id: int) -> EvalRun:
    maker = r70_session_maker()
    async with maker() as session:
        run = await session.get(EvalRun, int(run_id))
        if run is None:
            raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {run_id}")
        return run


# ===========================================================================
# التشغيلات والنتائج (E01–E13)
# ===========================================================================
@router.post("/runs", status_code=201)
async def create_run(payload: CreateEvalRunRequest):
    """E01 — إنشاء تشغيلة (C1 · C3 · C10 · §3.4)."""
    src = payload.source
    result = await coordinator.create_run(
        source={
            "type": src.type,
            "task_id": src.task_id,
            "saved_strategy_id": src.saved_strategy_id,
            "json": src.json,
        },
        quote_asset=payload.quote_asset,
        date_from=str(payload.date_from),
        date_to=payload.date_to,
        workers=payload.workers,
        compute=payload.compute,
    )
    return ok_data(result, status_code=201)


@router.get("/runs")
async def list_runs(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    sort_by: Optional[str] = Query(None), order: str = Query("desc"),
    f: List[str] = Query(None),
):
    """E02 — قائمة التشغيلات."""
    allowed_sort = {"run_id", "state", "quote_asset", "strategy_name",
                    "created_at", "date_from", "date_to", "workers"}
    sb = assert_sort_column(sort_by, allowed_sort, "run_id")
    filters = parse_filters(f or [], {"state", "quote_asset", "strategy_name", "created_at"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalRun).order_by(EvalRun.id.desc())
        )).scalars().all()
    items = [_run_summary(r) for r in rows]
    items = _apply_filters(items, filters)
    total = len(items)
    keymap = {"run_id": "run_id", "created_at": "created_at"}
    sort_key = keymap.get(sb, sb)
    items = sorted(
        items,
        key=lambda x: (x.get(sort_key) is None, str(x.get(sort_key))),
        reverse=(order == "desc"),
    )
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size], build_meta(total, total, page, page_size))


@router.get("/runs/{run_id}")
async def get_run(run_id: int):
    """E03 — تفصيل التشغيلة + التقدم الحي (إلزامي العرض §3.2/§3.5).

    ✅ EVAL-FIX1 (E4) — رؤية العمال من الذاكرة أو من صف النبض في القاعدة:
    أي عامل uvicorn يجيب على الطلب يرى العمال الحقيقيين (برموزهم الجارية)
    حتى لو كان سياق التشغيلة في ذاكرة عامل آخر — وعمر النبض يظهر أيضاً.
    """
    run = await _get_run(run_id)
    view = await coordinator.run_workers_view(int(run_id))
    body = {
        "run": _run_summary(run),
        "workers": view["workers"],
        "plan": run.plan,
    }
    if view.get("source"):
        body["workers_source"] = view["source"]
    if view.get("heartbeat_age_ms") is not None:
        body["heartbeat_age_ms"] = view["heartbeat_age_ms"]
    if view.get("owner_pid") is not None:
        body["owner_pid"] = view["owner_pid"]
    return ok_data(body)


@router.post("/runs/{run_id}/pause")
async def pause_run(run_id: int):
    """E04 — إيقاف (استئناف من آخر موجة)."""
    return ok_data(await coordinator.pause(run_id))


@router.post("/runs/{run_id}/resume")
async def resume_run(run_id: int):
    """E05 — استئناف."""
    return ok_data(await coordinator.resume(run_id))


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: int):
    """E06 — إلغاء."""
    return ok_data(await coordinator.cancel(run_id))


@router.get("/runs/{run_id}/results")
async def get_results(
    run_id: int,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    sort_by: Optional[str] = Query(None), order: str = Query("desc"),
    f: List[str] = Query(None),
):
    """E07 — الاستجابة الكاملة الكبيرة (§3.7): كل العملات × كل المقاييس."""
    run = await _get_run(run_id)
    if run.state == "created":
        raise AppError("EVAL_RUN_NOT_READY",
                       "النتائج متاحة من acquiring فصاعداً — التشغيلة في created")
    sb = assert_sort_column(sort_by, _RESULT_COLUMNS, "total_pnl_pct")
    filters = parse_filters(f or [], _RESULT_COLUMNS)
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalResult).where(EvalResult.run_id == int(run_id))
        )).scalars().all()
    items = [_result_row(r) for r in rows]
    live_counts = {
        "total": len(items),
        "done": sum(1 for r in items if r["status"] == "done"),
        "failed": sum(1 for r in items if r["status"] == "failed"),
        "excluded": sum(1 for r in items if r["status"] == "excluded"),
    }
    filtered = _apply_filters(items, filters)
    filtered = _sort_rows(filtered, sb, order)
    total = len(items)
    start = (page - 1) * page_size
    data = {
        "rows": filtered[start:start + page_size],
        "live_counts": live_counts,
    }
    return ok_data(data, build_meta(total, len(filtered), page, page_size))


@router.get("/runs/{run_id}/results/{symbol}")
async def get_coin_detail(run_id: int, symbol: str):
    """E08 — تفصيل عملة واحدة (D04 — مع مقارنة المرجع)."""
    await _get_run(run_id)
    maker = r70_session_maker()
    async with maker() as session:
        row = (await session.execute(
            select(EvalResult).where(
                EvalResult.run_id == int(run_id), EvalResult.symbol == symbol.upper()
            )
        )).scalar_one_or_none()
    if row is None:
        raise AppError("EVAL_RESULT_NOT_FOUND",
                       f"لا صف نتيجة للعملة {symbol} في التشغيلة {run_id}")
    detail = _result_row(row)
    detail["reference_comparison"] = await _reference_comparison(run_id, row)
    return ok_data(detail)


async def _reference_comparison(run_id: int, row: EvalResult) -> Optional[Dict]:
    """المقارنة المقتضبة بنتيجة الباك-تست المكافئة (D04)."""
    run = await _get_run(run_id)
    if run.source_type != "backtest_task" or not run.source_backtest_id:
        return None
    from app.models.backtest_run import BacktestRun

    maker = r70_session_maker()
    async with maker() as session:
        bt = await session.get(BacktestRun, run.source_backtest_id)
    if bt is None or not bt.summary:
        return {"source_task_id": run.source_task_id, "available": False, "fields": []}
    src_symbols = set((run.config_snapshot or {}).get("symbols") or [])
    if row.symbol not in src_symbols:
        return {"source_task_id": run.source_task_id, "available": False, "fields": []}
    summary = bt.summary
    fields = []
    for field, skey, rkey in [
        ("total_pnl_pct", "total_pnl_percent", "total_pnl_pct"),
        ("total_pnl", "total_pnl", "total_pnl"),
        ("final_capital", "final_capital", "final_capital"),
        ("total_trades", "total_trades", "total_trades"),
        ("winning_trades", "winning_trades", "winning_trades"),
        ("win_rate_pct", "win_rate", "win_rate_pct"),
        ("profit_factor", "profit_factor", "profit_factor"),
        ("max_drawdown_pct", "max_drawdown_percent", "max_drawdown_pct"),
    ]:
        expected = summary.get(skey)
        actual = getattr(row, rkey, None)
        match = (expected is not None and actual is not None
                 and float(expected) == float(actual))
        fields.append({"field": field, "eval_value": actual,
                       "backtest_value": expected, "match": bool(match)})
    return {"source_task_id": run.source_task_id, "available": True, "fields": fields}


@router.get("/runs/{run_id}/excluded")
async def get_excluded(
    run_id: int, page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    f: List[str] = Query(None),
):
    """E09 — المستبعدون كاملاً بأسبابهم الصريحة (شفافية §3.1)."""
    await _get_run(run_id)
    filters = parse_filters(f or [], {"symbol", "reason"})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalResult).where(
                EvalResult.run_id == int(run_id), EvalResult.status == "excluded"
            ).order_by(EvalResult.symbol.asc())
        )).scalars().all()
    items = [{
        "symbol": r.symbol, "reason": r.excluded_reason,
        "detail": r.listing_date,
    } for r in rows]
    items = _apply_filters(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, len(items), page, page_size))


@router.get("/runs/{run_id}/verify")
async def golden_verify(run_id: int):
    """E10 — التحقق الذهبي بت-بت (P1 · الملحق ب · C6 · القفل S5)."""
    run = await _get_run(run_id)
    src_symbols = set((run.config_snapshot or {}).get("symbols") or [])
    if not src_symbols:
        raise AppError("GOLDEN_SYMBOL_ABSENT", "التشغيلة بلا عملة مصدر مرجعية")
    symbol = sorted(src_symbols)[0]
    maker = r70_session_maker()
    async with maker() as session:
        row = (await session.execute(
            select(EvalResult).where(
                EvalResult.run_id == int(run_id), EvalResult.symbol == symbol
            )
        )).scalar_one_or_none()
    if row is None:
        raise AppError("GOLDEN_SYMBOL_ABSENT",
                       f"العملة المصدر {symbol} ليست في تشغيلة التحقق")
    if row.data_source and row.data_source != "binance":
        raise AppError(
            "GOLDEN_SYMBOL_ABSENT",
            f"التحقق الذهبي حصراً على متسلسلات بايننس — مصدر {symbol} هو {row.data_source} (S5)",
        )
    cmp_ = await _reference_comparison(run_id, row)
    fields = []
    matched = True
    if cmp_ and cmp_.get("available"):
        for fl in cmp_["fields"]:
            fields.append({
                "field": fl["field"], "expected": fl["backtest_value"],
                "actual": fl["eval_value"], "match": fl["match"],
            })
            matched = matched and fl["match"]
    else:
        matched = False
        fields = [{
            "field": "reference", "expected": None,
            "actual": None, "match": False,
        }]
    return ok_data({
        "run_id": int(run_id), "symbol": symbol, "matched": bool(matched),
        "engine_core_version": run.engine_core_version,
        "series_source": row.data_source or "binance",
        "store_only": bool(row.data_source == "binance"),
        "fields": fields,
    })


@router.get("/runs/{run_id}/selection")
async def get_selection(run_id: int):
    """E11 — قراءة الاختيار (§3.9.1)."""
    run = await _get_run(run_id)
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalResult.symbol, EvalResult.selected, EvalResult.status)
            .where(EvalResult.run_id == int(run_id))
            .order_by(EvalResult.symbol.asc())
        )).fetchall()
    return ok_data({
        "run_id": int(run_id), "state": run.state,
        "rows": [{"symbol": r[0], "selected": bool(r[1]), "status": r[2]} for r in rows],
        "selected_count": sum(1 for r in rows if r[1]),
    })


@router.put("/runs/{run_id}/selection")
async def put_selection(run_id: int, payload: SelectionUpdateRequest):
    """E12 — تحرير الاختيار اليدوي (تعليم الصفوف — طلب المالك الحرفي)."""
    run = await _get_run(run_id)
    if run.state != "ready":
        raise AppError("SELECTION_NOT_READY",
                       f"الاختيار بعد اكتمال التشغيلة فقط (حالتها {run.state})")
    maker = r70_session_maker()
    applied = 0
    async with maker() as session:
        for u in payload.updates:
            row = (await session.execute(
                select(EvalResult).where(
                    EvalResult.run_id == int(run_id),
                    EvalResult.symbol == u.symbol.upper(),
                )
            )).scalar_one_or_none()
            if row is None:
                raise AppError("EVAL_RESULT_NOT_FOUND",
                               f"لا صف نتيجة للعملة {u.symbol} في التشغيلة {run_id}")
            row.selected = bool(u.selected)
            applied += 1
        await session.commit()
        selected_count = (await session.execute(
            select(func.count()).where(
                EvalResult.run_id == int(run_id), EvalResult.selected.is_(True)
            )
        )).scalar() or 0
    return ok_data({"selected_count": int(selected_count), "updates_applied": applied})


@router.post("/runs/{run_id}/selection/rule")
async def selection_rule(run_id: int, payload: SelectionRuleRequest):
    """E13 — قاعدة اختيار يعرّفها المالك (Preset — بلا أي افتراض §3.9.1)."""
    run = await _get_run(run_id)
    if run.state != "ready":
        raise AppError("SELECTION_NOT_READY",
                       f"القاعدة بعد اكتمال التشغيلة فقط (حالتها {run.state})")
    conds = []
    for c in payload.rule.conditions:
        if c.column not in _RESULT_COLUMNS:
            raise AppError("FILTER_COLUMN_INVALID",
                           f"عمود قاعدة غير معلن في الأسكيمات: {c.column!r}")
        val = c.value
        if c.op == "between":
            if not isinstance(val, (list, tuple)) or len(val) != 2:
                raise AppError("FILTER_COLUMN_INVALID",
                               "قيمة between يجب [v1, v2]")
            val = list(val)
        conds.append({"column": c.column, "op": c.op, "value": val})
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalResult).where(
                EvalResult.run_id == int(run_id), EvalResult.status == "done"
            )
        )).scalars().all()
    items = [_result_row(r) for r in rows]

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return v

    def _cond_ok(row, c):
        cell = row.get(c["column"])
        op, val = c["op"], c["value"]
        if op == "eq":
            if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                return cell is not None and _num(cell) == _num(val)
            return str(cell) == str(val)
        if cell is None:
            return False
        if op == "gte":
            return _num(cell) >= _num(val)
        if op == "lte":
            return _num(cell) <= _num(val)
        if op == "between":
            return _num(val[0]) <= _num(cell) <= _num(val[1])
        return False

    matched = []
    for row in items:
        checks = [_cond_ok(row, c) for c in conds]
        ok = all(checks) if payload.rule.logic == "and" else any(checks)
        if ok:
            matched.append(row)
    if payload.apply == "preview":
        return ok_data({
            "matched_count": len(matched),
            "preview": [{
                "symbol": r["symbol"], "current_selected": r["selected"],
                "would_select": True,
            } for r in matched],
        })
    # commit — التعليم ثم المراجعة (نفس مسار E12)
    matched_syms = {r["symbol"] for r in matched}
    maker = r70_session_maker()
    async with maker() as session:
        for r in rows:
            sel = (r.symbol in matched_syms)
            r.selected = sel
        await session.commit()
    return ok_data({"matched_count": len(matched), "updated": len(matched)})


# ===========================================================================
# الربط — الجسر (E14–E22)
# ===========================================================================
def _binding_header(b: StrategyBinding, coins_count: int) -> Dict:
    return {
        "binding_id": int(b.id), "strategy_name": b.strategy_name,
        "config_snapshot": b.config_snapshot,
        "source_run_id": int(b.source_run_id), "quote_asset": b.quote_asset,
        "active": bool(b.active), "notes": b.notes,
        "coins_count": coins_count, "created_at": _iso(b.created_at),
        "activated_at": _iso(b.activated_at), "deactivated_at": _iso(b.deactivated_at),
        "deleted_at": _iso(b.deleted_at),
    }


def _binding_coin(c: StrategyBindingCoin) -> Dict:
    return {
        "symbol": c.symbol, "active": bool(c.active),
        "bound_at": _iso(c.bound_at),
        "metrics_snapshot": c.metrics_snapshot or {},
    }


async def _binding_coins(session, binding_id: int) -> List[StrategyBindingCoin]:
    return list((await session.execute(
        select(StrategyBindingCoin).where(
            StrategyBindingCoin.binding_id == int(binding_id)
        ).order_by(StrategyBindingCoin.symbol.asc())
    )).scalars().all())


@router.post("/bindings", status_code=201)
async def create_binding(payload: CreateBindingRequest):
    """E14 — إنشاء رابط من تشغيلة جاهزة + اختيارها (§3.9.2 · C4)."""
    maker = r70_session_maker()
    async with maker() as session:
        run = await session.get(EvalRun, int(payload.run_id))
        if run is None:
            raise AppError("EVAL_RUN_NOT_FOUND", f"تشغيلة غير موجودة: {payload.run_id}")
        if run.state != "ready":
            raise AppError("SELECTION_NOT_READY",
                           f"الربط من تشغيلة ready فقط — حالتها {run.state}")
        rows = (await session.execute(
            select(EvalResult).where(
                EvalResult.run_id == int(payload.run_id),
                EvalResult.selected.is_(True), EvalResult.status == "done",
            )
        )).scalars().all()
        selected_map = {r.symbol: r for r in rows}
        for sym in payload.symbols:
            if sym.upper() not in selected_map:
                raise AppError(
                    "EVAL_RESULT_NOT_SELECTED",
                    f"الرمز {sym} غير مختار (selected=true·done) في التشغيلة {payload.run_id}",
                )
        binding = StrategyBinding(
            strategy_name=payload.strategy_name or run.strategy_name or "strategy",
            config_snapshot=run.config_snapshot,
            source_run_id=int(payload.run_id),
            quote_asset=run.quote_asset,
            active=False, notes=payload.notes,
        )
        if payload.activate_now:
            binding.active = True
            binding.activated_at = _utcnow()
        session.add(binding)
        await session.flush()
        for sym in payload.symbols:
            r = selected_map[sym.upper()]
            session.add(StrategyBindingCoin(
                binding_id=int(binding.id), symbol=sym.upper(), active=True,
                metrics_snapshot={
                    "total_pnl_pct": r.total_pnl_pct,
                    "win_rate_pct": r.win_rate_pct,
                    "total_pnl": r.total_pnl,
                    "profit_factor": r.profit_factor,
                    "max_drawdown_pct": r.max_drawdown_pct,
                    "total_trades": r.total_trades,
                },
            ))
        await session.commit()
        bid = int(binding.id)
    return ok_data(await _binding_full(bid), status_code=201)


async def _binding_full(bid: int) -> Dict:
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, bid)
        if b is None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {bid}")
        coins = await _binding_coins(session, bid)
        return {
            "binding": _binding_header(b, len(coins)),
            "coins": [_binding_coin(c) for c in coins],
        }


@router.get("/bindings")
async def list_bindings(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    include_deleted: bool = Query(False),
    f: List[str] = Query(None),
):
    """E15 — جدول الربط كاملاً."""
    filters = parse_filters(f or [], {"strategy_name", "active",
                                      "source_run_id", "created_at"})
    maker = r70_session_maker()
    async with maker() as session:
        q = select(StrategyBinding).order_by(StrategyBinding.id.desc())
        if not include_deleted:
            q = q.where(StrategyBinding.deleted_at.is_(None))
        rows = (await session.execute(q)).scalars().all()
        counts = dict((await session.execute(
            select(StrategyBindingCoin.binding_id, func.count())
            .group_by(StrategyBindingCoin.binding_id)
        )).fetchall())
    items = []
    for b in rows:
        h = _binding_header(b, int(counts.get(b.id, 0)))
        items.append(h)
    items = _apply_filters(items, filters)
    total = len(items)
    start = (page - 1) * page_size
    return ok_data(items[start:start + page_size],
                   build_meta(total, len(items), page, page_size))


@router.get("/bindings/{binding_id}")
async def get_binding(binding_id: int):
    """E16 — تفصيل الربط (التكوين المصدر قابل للفحص §3.9.3)."""
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, int(binding_id))
        if b is None or b.deleted_at is not None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {binding_id}")
        coins = await _binding_coins(session, int(binding_id))
        return ok_data({
            "binding": _binding_header(b, len(coins)),
            "coins": [_binding_coin(c) for c in coins],
            "config_source": b.config_snapshot,
        })


@router.put("/bindings/{binding_id}")
async def update_binding(binding_id: int, payload: UpdateBindingRequest):
    """E17 — تعديل (إضافة/إزالة عملات — بلا كسر حالة التفعيل)."""
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, int(binding_id))
        if b is None or b.deleted_at is not None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {binding_id}")
        if payload.add_symbols:
            run = await session.get(EvalRun, int(b.source_run_id))
            if run is not None:
                sel = set((await session.execute(
                    select(EvalResult.symbol).where(
                        EvalResult.run_id == int(b.source_run_id),
                        EvalResult.selected.is_(True), EvalResult.status == "done",
                    )
                )).scalars().all())
                existing = set((await session.execute(
                    select(StrategyBindingCoin.symbol).where(
                        StrategyBindingCoin.binding_id == int(binding_id))
                )).scalars().all())
                rows_map = {r.symbol: r for r in (await session.execute(
                    select(EvalResult).where(
                        EvalResult.run_id == int(b.source_run_id),
                        EvalResult.status == "done",
                    )
                )).scalars().all()}
                for sym in payload.add_symbols:
                    s = sym.upper()
                    if s in existing:
                        continue
                    if s not in sel:
                        raise AppError(
                            "EVAL_RESULT_NOT_SELECTED",
                            f"الرمز {sym} غير مختار (selected=true·done) في التشغيلة المصدر",
                        )
                    r = rows_map[s]
                    session.add(StrategyBindingCoin(
                        binding_id=int(binding_id), symbol=s, active=True,
                        metrics_snapshot={
                            "total_pnl_pct": r.total_pnl_pct,
                            "win_rate_pct": r.win_rate_pct,
                            "total_pnl": r.total_pnl,
                            "profit_factor": r.profit_factor,
                            "max_drawdown_pct": r.max_drawdown_pct,
                            "total_trades": r.total_trades,
                        },
                    ))
        if payload.remove_symbols:
            for sym in payload.remove_symbols:
                await session.execute(
                    select(StrategyBindingCoin).where(
                        StrategyBindingCoin.binding_id == int(binding_id),
                        StrategyBindingCoin.symbol == sym.upper(),
                    )
                )
                for c in (await session.execute(
                    select(StrategyBindingCoin).where(
                        StrategyBindingCoin.binding_id == int(binding_id),
                        StrategyBindingCoin.symbol == sym.upper(),
                    )
                )).scalars().all():
                    await session.delete(c)
        if payload.notes is not None:
            b.notes = payload.notes
        await session.commit()
    return ok_data(await _binding_full(int(binding_id)))


@router.delete("/bindings/{binding_id}")
async def delete_binding(binding_id: int):
    """E18 — حذف منطقي (المفعَّل يُرفض حتى التعطيل — §3.13 حرفياً)."""
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, int(binding_id))
        if b is None or b.deleted_at is not None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {binding_id}")
        if b.active:
            raise AppError("BINDING_ACTIVE_DELETE_FORBIDDEN",
                           "الرابط مفعّل — عطّله أولاً قبل الحذف")
        b.deleted_at = _utcnow()
        await session.commit()
    return ok_data({"binding_id": int(binding_id),
                    "deleted_at": _iso(_utcnow())})


@router.post("/bindings/{binding_id}/activate")
async def activate_binding(binding_id: int):
    """E19 — تفعيل (تعدد روابط نشطة معتمد — يننعكس في الدورة التالية)."""
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, int(binding_id))
        if b is None or b.deleted_at is not None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {binding_id}")
        b.active = True
        b.activated_at = _utcnow()
        await session.commit()
    return ok_data({
        "binding_id": int(binding_id), "active": True,
        "picked_by_radar_within": "next_cycle_seconds",
    })


@router.post("/bindings/{binding_id}/deactivate")
async def deactivate_binding(binding_id: int):
    """E20 — تعطيل (تجاهله فوراً من الماسح)."""
    maker = r70_session_maker()
    async with maker() as session:
        b = await session.get(StrategyBinding, int(binding_id))
        if b is None:
            raise AppError("BINDING_NOT_FOUND", f"رابط غير موجود: {binding_id}")
        b.active = False
        b.deactivated_at = _utcnow()
        await session.commit()
    return ok_data({"binding_id": int(binding_id), "active": False})


@router.get("/bindings/{binding_id}/export")
async def export_binding(binding_id: int):
    """E21 — تصدير JSON (نسخ احتياطي ونقل §3.9.3)."""
    full = await _binding_full(int(binding_id))
    full["exported_at"] = _iso(_utcnow())
    return ok_data(full)


@router.post("/bindings/import", status_code=201)
async def import_binding(request: Request):
    """E22 — استيراد JSON (معرّف جديد · active=false افتراضياً)."""
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    binding_in = payload.get("binding") or {}
    coins_in = payload.get("coins") or []
    if not binding_in.get("strategy_name") or not binding_in.get("config_snapshot"):
        raise AppError("MALFORMED_REQUEST",
                       "الاستيراد يتطلب binding.strategy_name و binding.config_snapshot")
    maker = r70_session_maker()
    async with maker() as session:
        b = StrategyBinding(
            strategy_name=str(binding_in["strategy_name"]),
            config_snapshot=binding_in["config_snapshot"],
            source_run_id=int(binding_in.get("source_run_id") or 0),
            quote_asset=str(binding_in.get("quote_asset") or "USDT"),
            active=False, notes=binding_in.get("notes"),
        )
        session.add(b)
        await session.flush()
        for c in coins_in:
            session.add(StrategyBindingCoin(
                binding_id=int(b.id), symbol=str(c.get("symbol", "")).upper(),
                active=bool(c.get("active", True)),
                metrics_snapshot=c.get("metrics_snapshot") or {},
            ))
        await session.commit()
        bid = int(b.id)
    return ok_data(await _binding_full(bid), status_code=201)


# ===========================================================================
# المحرك والعمال والحوسبة (E23–E33)
# ===========================================================================
@router.get("/health")
async def eval_health():
    """E23 — نبض المحرك + طابع نسخة كود النواة (§1.3)."""
    return ok_data({
        "ok": True,
        "engine_core_version": coordinator.engine_core_version,
        "workers_alive": len(coordinator.worker_statuses()),
        "queue_depth": len(coordinator.active_runs()),
        "version": "r70-eval-1.1.2-evalfix3",
    })


@router.get("/status")
async def eval_status():
    """E24 — الحالة الشاملة (التشغيلات الجارية + الطوابير + العمال)."""
    maker = r70_session_maker()
    async with maker() as session:
        rows = (await session.execute(
            select(EvalRun).where(
                EvalRun.state.in_(("preparing", "acquiring", "evaluating",
                                   "scoring", "paused"))
            ).order_by(EvalRun.id.desc())
        )).scalars().all()
    return ok_data({
        "runs_active": [_run_summary(r) for r in rows],
        "queue": {"pending": len(coordinator.active_runs()), "in_flight": 0},
        "workers": coordinator.worker_statuses(),
    })


async def _config_body() -> Dict:
    s = await coordinator.get_settings()
    return {
        "effective_config": {
            "default_workers": s.default_workers,
            "default_compute": s.default_compute,
            "default_quote_asset": s.default_quote_asset,
            "fetch": {
                "chunk_size": s.fetch_chunk_size,
                "prefetch_enabled": bool(s.prefetch_enabled),
                "budget_self_cap_pct": s.budget_self_cap_pct,
            },
            "store_first_enabled": bool(s.store_first_enabled),
            "task_memory_cap_mb": s.task_memory_cap_mb,
        },
        "pending": {},
    }


@router.get("/config")
async def eval_config():
    """E25 — قراءة المقابض + الصدى."""
    return ok_data(await _config_body())


@router.put("/config")
async def eval_config_put(request: Request):
    """E26 — تعديل المقابض (جزئي — يسري على التشغيلة التالية)."""
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise AppError("MALFORMED_REQUEST", f"جسم JSON غير صالح: {exc}")
    fetch = payload.get("fetch") or {}
    changes = {}
    mapping = {
        "default_workers": "default_workers",
        "default_compute": "default_compute",
        "default_quote_asset": "default_quote_asset",
        "store_first_enabled": "store_first_enabled",
        "task_memory_cap_mb": "task_memory_cap_mb",
    }
    for k, col in mapping.items():
        if k in payload:
            changes[col] = payload[k]
    if fetch:
        if "chunk_size" in fetch:
            changes["fetch_chunk_size"] = fetch["chunk_size"]
        if "prefetch_enabled" in fetch:
            changes["prefetch_enabled"] = fetch["prefetch_enabled"]
        if "budget_self_cap_pct" in fetch:
            changes["budget_self_cap_pct"] = fetch["budget_self_cap_pct"]
    if changes:
        await coordinator.update_settings(**changes)
    body = await _config_body()
    body["applies_at"] = "next_run"
    return ok_data(body)


@router.get("/workers")
async def eval_workers():
    """E27 — قراءة العمال."""
    s = await coordinator.get_settings()
    return ok_data({
        "workers_current": len(coordinator.worker_statuses()) or s.default_workers,
        "workers_next": s.default_workers,
        "workers": coordinator.worker_statuses(),
    })


@router.put("/workers")
async def eval_workers_put(payload: WorkersUpdateRequest):
    """E28 — ضبط العمال حياً (2/4/6/8 + قيمة حرة · الموجة التالية فوراً)."""
    result = await coordinator.set_workers(payload.workers)
    result["applies_at"] = "next_wave"
    return ok_data(result)


async def _compute_body() -> Dict:
    s = await coordinator.get_settings()
    detected = {"gpu_available": False, "gpu_name": None, "vram_mb": None}
    return {"mode": s.default_compute, "detected": detected,
            "gpu_verification": None}


@router.get("/compute")
async def eval_compute():
    """E29 — وضع الحوسبة + كشف الجهاز (§3.11)."""
    return ok_data(await _compute_body())


@router.put("/compute")
async def eval_compute_put(payload: ComputeUpdateRequest):
    """E30 — تعديل الحوسبة (التشغيلة التالية)."""
    if payload.mode not in ("auto", "cpu", "gpu"):
        raise AppError("MALFORMED_REQUEST", f"mode غير صالح: {payload.mode!r}")
    await coordinator.update_settings(default_compute=payload.mode)
    body = await _compute_body()
    body["applies_at"] = "next_run"
    return ok_data(body)


@router.get("/market")
async def eval_market(quote_asset: str = Query("USDT")):
    """E31 — معاينة السوق بلا تشغيلة (C10 — بلا أي عدد محدد مسبق)."""
    await market_catalog.startup_refresh()
    bl = await blacklist_service.active_bases()
    preview = await market_catalog.get_market_preview(
        (quote_asset or "USDT").upper(), bl
    )
    return ok_data(preview)


@router.get("/blacklist")
async def eval_blacklist(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
):
    """E32 — قراءة البلاك ليست (الإدارة الكاملة في خدمة الماسح المشتركة C2)."""
    entries = await blacklist_service.list_entries()
    total = len(entries)
    start = (page - 1) * page_size
    return ok_data(entries[start:start + page_size],
                   build_meta(total, total, page, page_size))


@router.get("/metrics")
async def eval_metrics():
    """E33 — إنتاجية المحرك الحية (بمحركاتها ومصادرها §3.13)."""
    statuses = dispatcher.status()
    return ok_data({
        "coins_per_minute": 0.0,
        "fetch": {
            "chunks_total": 0,
            "by_source": [
                {"source": s["name"], "chunks": 0,
                 "candles": getattr(dispatcher.engines[s["name"]], "candles_fetched", 0)}
                for s in statuses
            ],
        },
        "store_hit_pct": None,
        "budget": [
            {"engine": s["name"], "used_weight": s["budget"]["used_weight"],
             "limit_weight": s["budget"]["limit_weight"]}
            for s in statuses
        ],
        "runs_active": len(coordinator.active_runs()),
    })


# ===========================================================================
# المصادر ومتجر الشموع (E34–E37)
# ===========================================================================
@router.get("/sources")
async def eval_sources():
    """E34 — محركات الجلب (سليم/مضيق/متوقف + الأولوية)."""
    return ok_data(dispatcher.status())


@router.put("/sources")
async def eval_sources_put(payload: SourcesUpdateRequest):
    """E35 — ترتيب الأولوية والتفعيل (حياً — الجلب التالي)."""
    order = [str(x) for x in (payload.order or [])]
    enabled = payload.enabled or {}
    await coordinator.update_settings(sources_order=order or None,
                                      sources_enabled=enabled or None)
    return ok_data({**{"list": dispatcher.status()}, "applies_at": "next_fetch"})


@router.get("/store")
async def eval_store(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    symbol: Optional[str] = Query(None), timeframe: Optional[str] = Query(None),
):
    """E36 — حالة متجر الشموع (تغطية كل متسلسلة بمصدرها §3.12.ج)."""
    cov = await candle_store.series_summary(symbol, timeframe,
                                            (page - 1) * page_size, page_size)
    cov["size_bytes"] = await candle_store.store_size_bytes()
    cov["last_resync"] = await candle_store.last_resync()
    return ok_data(cov, build_meta(cov["series_count"], cov["series_count"],
                                   page, page_size))


@router.post("/store/resync", status_code=202)
async def eval_store_resync(payload: StoreResyncRequest):
    """E37 — إعادة مزامنة صريحة (S4 — بأمر المالك فقط، وتُسجَّل)."""
    if payload.target_source and payload.scope != "series":
        raise AppError("STORE_REBIND_SCOPE",
                       "إعادة ربط المصدر (target_source) مع scope=series حصراً (S4)")
    if payload.scope == "series":
        if not payload.symbol or not payload.timeframe:
            raise AppError("MALFORMED_REQUEST",
                           "scope=series يتطلب symbol و timeframe")
        if payload.target_source:
            removed = await candle_store.resync_series(
                payload.symbol, payload.timeframe, payload.target_source,
                payload.reason,
            )
            return ok_data({
                "resync_id": int(datetime.now().timestamp()),
                "scope": "series", "status": "done",
                "audit_ref": f"archived:{removed} candles → rebind:{payload.target_source}",
            }, status_code=202)
        removed = await candle_store.resync_series(
            payload.symbol, payload.timeframe,
            "binance", payload.reason,
        )
        return ok_data({
            "resync_id": int(datetime.now().timestamp()),
            "scope": "series", "status": "done",
            "audit_ref": f"archived:{removed}",
        }, status_code=202)
    if payload.scope == "range":
        if not payload.date_from or not payload.date_to:
            raise AppError("MALFORMED_REQUEST", "scope=range يتطلب date_from و date_to")
        await candle_store.resync_range(payload.date_from, payload.date_to,
                                        payload.reason)
        return ok_data({
            "resync_id": int(datetime.now().timestamp()),
            "scope": "range", "status": "done", "audit_ref": "logged",
        }, status_code=202)
    # scope=all — تسجيل الأمر (الفعل عبر الجلب القادم)
    maker = r70_session_maker()
    async with maker() as session:
        log = StoreResyncLog(scope="all", reason=payload.reason, status="done")
        session.add(log)
        await session.commit()
        rid = int(log.id)
    return ok_data({"resync_id": rid, "scope": "all", "status": "done",
                    "audit_ref": "logged"}, status_code=202)
