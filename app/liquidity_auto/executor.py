# app/liquidity_auto/executor.py
"""✅ LIQ-FUTURES-24-7-MASTER — بوابة الحماية والتنفيذ على Binance Futures.

(الباب الثالث — بروتوكول التنفيذ الفعلي بالترتيب الحرفي + الباب التاسع)

بوابة التنفيذ (GUARD):
  1) Futures-Only Filter  — الرمز في exchangeInfo بحالة TRADING حصراً.
  2) Slippage Guard (±2%) — |live - signal|/signal×100 > max ⇐ منع نهائي.
  3) Dedup & Max Positions — لا مركز مفتوح على (symbol, side) · سقف المراكز ·
     رصيد متاح >= هامش×1.2.
  4) CROSSED + MAX Leverage + $1 — الهامش المتبادل وأقصى رافعة متاحة.

خطوات التنفيذ الثماني (الباب 3.1 بالترتيب الحرفي):
  1. تفعيل الحساب والمصدر (account.enabled + source auto_execute).
  2. وجود الرمز في Binance Futures — وإلا skipped_not_futures.
  3. منع التكرار والحد الأقصى — skipped_duplicate / skipped_max_positions /
     skipped_insufficient_balance.
  4. حارس الانزلاق ±2% — skipped_slippage (سبب عربي بنسبة الانزلاق).
  5. CROSSED + MAX leverage (تجاهل -4046 · تقليل تدريجي آمن · احتياطي 20x).
  6. qty من هامش $1 × الرافعة + فحص MIN_NOTIONAL/stepSize
     (auto_bump إلى min_notional×1.05 ضمن حد الأمان $3 — وإلا skipped_min_notional).
  7. أمر الدخول MARKET (newOrderRespType=RESULT → fill_price=avgPrice).
  8. أمري TP/SL على حركة السعر نفسها (TAKE_PROFIT_MARKET + STOP_MARKET
     closePosition=true · workingType=MARK_PRICE · priceProtect)
     ✅ ترحيل ALGO-V1: عبر Algo Order API (POST /fapi/v1/algoOrder —
     algoType=CONDITIONAL + triggerPrice) — يُخزّن algoId في
     tp_order_id/sl_order_id، مع تراجع تلقائي للمسار القديم في أجيال API
     الأقدم — بلا -4120 أبداً
     + طوارئ -2021: إغلاق فوري MARKET عكسي (لا مركز بلا وقف أبداً).

إضافات الباب التاسع المطبقة هنا:
  * Hedge Mode (-4061): فحص positionSide/dual وتمرير positionSide حيث يلزم.
  * قاعدة -1106: closePosition=true بلا quantity و reduceOnly أبداً.
  * Decimal فقط: كل أسعار/كميات الأوامر نصوص Decimal صريحة (لا 1e-5).
  * dedup_key UNIQUE — إعادة التشغيل لا تفتح نفس الصفقة أبداً.
  * hide_stocks إلزامي عند التنفيذ الفعلي حتى لو أطفأه الإعداد.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.liquidity_auto import storage
from app.liquidity_auto.binance_futures_client import (
    BinanceFuturesClient,
    BinanceFuturesError,
    dec_floor_qty,
    dec_round_price,
)
from app.liquidity_auto.sieve_engine import SignalCandidate, is_tokenized_stock

logger = logging.getLogger(__name__)

#: حد أمان رفع الهامش عند auto-bump إلى MIN_NOTIONAL (الباب 3.1 خطوة 6)
MAX_MARGIN_BUMP_USD = 3.0

#: إلزامية استبعاد الأسهم المرمّزة عند التنفيذ الفعلي (الباب 2.1)
def force_execution_exclusions(symbol: str) -> Optional[str]:
    """فلاتر التنفيذ الإلزامية — تعيد سبب الرفض العربي أو None."""
    if is_tokenized_stock(symbol):
        return "سهم مرمّز — غير مدرج في بايننس فيوتشر (استبعاد إلزامي)"
    return None


class ExecutionResult(dict):
    """نتيجة تنفيذ واحدة — dict مرن {status, trade_id, reason_ar, ...}."""


def _client_for(account: storage.LiqAutoAccount) -> BinanceFuturesClient:
    from app.liquidity_auto.crypto import decrypt_pair

    api_key, api_secret = decrypt_pair(account.api_key_enc, account.api_secret_enc)
    if not api_key or not api_secret:
        raise RuntimeError("مفاتيح الحساب غير قابلة لفك التشفير — أعد حفظ المفاتيح")
    return BinanceFuturesClient(
        api_key, api_secret, "testnet" if account.is_testnet else "live"
    )


async def record_skipped(
    session,
    candidate: SignalCandidate,
    account_id: Optional[int],
    status: str,
    reason_ar: str,
    raw_error: Optional[str] = None,
    live_price: Optional[float] = None,
    slippage_pct: Optional[float] = None,
) -> storage.LiqAutoTrade:
    """تسجيل صفقة مرفوضة (شفافية كاملة — لا حذف أبداً).

    ✅ ZERO-MISS-CLOCK-SYNC-V4: live_price_at_check وslippage_pct يُحفظان
    رقمياً في السجل عند رفض الانزلاق (كانا null في #2 SAPIENUSDT رغم
    حسابهما داخل reason_ar — لتعرضهما الواجهة بدقة في جدول المرفوضات).
    """
    trade = storage.LiqAutoTrade(
        account_id=account_id,
        source=candidate.source,
        dedup_key=candidate.dedup_key,
        symbol=candidate.symbol,
        side=candidate.side,
        timeframe=candidate.timeframe,
        signal_label=candidate.signal_label,
        is_golden_explosion=candidate.is_golden_explosion,
        signal_price=candidate.signal_price,
        live_price_at_check=(float(live_price) if live_price is not None else None),
        slippage_pct=(round(float(slippage_pct), 4) if slippage_pct is not None else None),
        status=status,
        tp_pct=candidate.tp_pct,
        sl_pct=candidate.sl_pct,
        tp_roe_pct=getattr(candidate, "tp_roe_pct", None),
        reason_ar=reason_ar[:400] if reason_ar else None,
        raw_exchange_error=str(raw_error)[:800] if raw_error else None,
        signal_time_ms=candidate.signal_time_ms,
    )
    session.add(trade)
    await session.commit()
    return trade


# ===========================================================================
# ✅ بوابة التنفيذ الكاملة — الخطوات الثماني بالترتيب الحرفي (الباب 3.1)
# ===========================================================================
async def execute_signal(
    candidate: SignalCandidate,
    session,
    client: BinanceFuturesClient,
    account: storage.LiqAutoAccount,
    cfg: storage.LiqAutoConfig,
) -> ExecutionResult:
    """تنفيذ إشارة مؤهّلة عبر الخطوات الثماني — يعيد ExecutionResult.

    لا يرفع أبداً (كل فشل يُسجل صفقة بحالة مناسبة) — Zero Survivorship:
    كل إشارة صدرت تترك أثراً دائماً في liq_auto_trades.
    """
    symbol = candidate.symbol
    side = candidate.side
    account_id = int(account.id)

    # --- خطوة 1: مفعّلية الحساب والمصدر (يفحصها المستدعي قبل النداء) ---
    # (المستدعي: worker._execute_candidate تحقق account.enabled + auto_execute)

    # --- خطوة 2: الرمز في Binance Futures (exchangeInfo + مطابقة 1000*/1000000*/X/*BUSDT→*USDT) ---
    try:
        await client.load_exchange_info()
    except Exception as exc:  # noqa: BLE001
        trade = await record_skipped(session, candidate, account_id, "error",
                                     f"تعذّر جلب exchangeInfo: {exc}"[:400], str(exc))
        return ExecutionResult(status="error", trade_id=trade.id, reason_ar=trade.reason_ar)

    _orig_symbol = symbol
    _price_mult = 1.0
    if hasattr(client, "resolve_futures_symbol"):
        _resolved_sym, _price_mult = client.resolve_futures_symbol(symbol)
    else:
        _resolved_sym = symbol if client.is_futures_symbol(symbol) else None

    if not _resolved_sym:
        forced_reject = force_execution_exclusions(symbol)
        _rej_msg = forced_reject or "الرمز غير مدرج في بايننس فيوتشر"
        trade = await record_skipped(
            session, candidate, account_id, "skipped_not_futures", _rej_msg,
        )
        return ExecutionResult(status="skipped_not_futures", trade_id=trade.id, reason_ar=_rej_msg)

    symbol = _resolved_sym
    effective_signal_price = float(candidate.signal_price) * float(_price_mult)
    if symbol != _orig_symbol:
        # ✅ FUTURES-SYMBOL-MAP1 — حارس تطابق الأصل (يمنع تضارب سهم مثل STXBUSDT مع عملة STXUSDT مختلفة السعر!)
        try:
            _probe_px = await client.get_ticker_price(symbol)
        except Exception:
            try:
                _probe_px = await client.get_mark_price(symbol)
            except Exception:
                _probe_px = None
        if _probe_px is None or effective_signal_price <= 0:
            _rej_msg = f"تعذّر التحقق من تطابق سعر العقد {symbol} مقابل {_orig_symbol}"
            trade = await record_skipped(session, candidate, account_id, "skipped_not_futures", _rej_msg)
            return ExecutionResult(status="skipped_not_futures", trade_id=trade.id, reason_ar=_rej_msg)
        _ratio_diff = abs(_probe_px - effective_signal_price) / effective_signal_price
        if _ratio_diff > 0.25:
            _rej_msg = (
                f"تضارب رمز — {_orig_symbol} ({effective_signal_price:.6g}) ≠ "
                f"{symbol} ({_probe_px:.6g}) في فيوتشر بايننس (أصل مختلف)"
            )
            trade = await record_skipped(session, candidate, account_id, "skipped_not_futures", _rej_msg)
            return ExecutionResult(status="skipped_not_futures", trade_id=trade.id, reason_ar=_rej_msg)
        logger.info(
            "FUTURES-SYMBOL-MAP1: مطابقة تلقائية %s → %s (×%g · signal=%.6g · futures=%.6g)",
            _orig_symbol, symbol, _price_mult, effective_signal_price, _probe_px,
        )

    # --- خطوة 3: منع التكرار + الحد الأقصى للمراكز + الرصيد ---
    existing = await storage.find_trade_by_dedup(session, candidate.dedup_key)
    if existing is not None:
        return ExecutionResult(status="skipped_duplicate", trade_id=existing.id,
                               reason_ar="إشارة منفذة/معالجة سابقاً (dedup_key)")

    from app.services.strategy.live_registry import strategy_display_name as _sdn
    _cand_sk = str(getattr(candidate, "strategy_key", None) or "rm1_v2")
    _cand_sn = getattr(candidate, "strategy_name", None) or _sdn(_cand_sk)

    open_same = (
        await session.execute(
            select(storage.LiqAutoTrade).where(
                storage.LiqAutoTrade.symbol == symbol,
                storage.LiqAutoTrade.side == side,
                storage.LiqAutoTrade.strategy_key == _cand_sk,
                storage.LiqAutoTrade.status == "open",
            )
        )
    ).scalars().first()
    if open_same is not None:
        trade = await record_skipped(
            session, candidate, account_id, "skipped_duplicate",
            f"يوجد مركز {side} مفتوح على {symbol} لاستراتيجية {_cand_sn} "
            f"— منع التكرار لنفس الاستراتيجية",
        )
        return ExecutionResult(status="skipped_duplicate", trade_id=trade.id,
                               reason_ar=trade.reason_ar)

    # --- خطوة 3.5: حارس المركز المفتوح مسبقاً على البورصة -----------------
    # ✅ ZERO-MISS-CLOCK-SYNC-V4 (إصلاح #4 SAGAUSDT الحي): عملة عليها مركز
    # يدوي مفتوح سابقاً في حساب Binance غير مسجل في liq_auto_trades كان
    # يسبب binance-futures[400] أو يضاعف مركز المستخدم اليدوي. الفحص عبر
    # positionRisk قبل أي أمر دخول — تسجيل نظيف لا يُحتسب ضمن errors.
    try:
        exchange_positions = await client.position_risk()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "liquidity_auto: جلب positionRisk فشل لـ %s (%s) — متابعة بحذر", symbol, exc,
        )
        exchange_positions = []
    existing_position_amt = 0.0
    for pos in exchange_positions or []:
        if str((pos or {}).get("symbol") or "").upper() == symbol.upper():
            try:
                existing_position_amt = abs(float(pos.get("positionAmt") or 0.0))
            except (TypeError, ValueError):
                existing_position_amt = 0.0
            break
    if existing_position_amt > 0:
        registered_open = (
            await session.execute(
                select(storage.LiqAutoTrade.id).where(
                    storage.LiqAutoTrade.symbol == symbol,
                    storage.LiqAutoTrade.status == "open",
                )
            )
        ).first()
        if registered_open is None:
            reason_existing = (
                f"يوجد مركز مفتوح بالفعل على هذه العملة في حساب Binance "
                f"({existing_position_amt:g} {symbol.replace('USDT', '')}) "
                f"غير مسجل في النظام — تخطي حمايةً لمركزك اليدوي"
            )
            trade = await record_skipped(
                session, candidate, account_id, "skipped_existing_exchange_position",
                reason_existing,
            )
            return ExecutionResult(
                status="skipped_existing_exchange_position", trade_id=trade.id,
                reason_ar=trade.reason_ar,
            )

    open_count = await storage.count_open_trades(session)
    max_positions = int(account.max_open_positions or 15)
    if open_count >= max_positions:
        trade = await record_skipped(
            session, candidate, account_id, "skipped_max_positions",
            f"بلغت الحد الأقصى للمراكز المفتوحة ({open_count}/{max_positions})",
        )
        return ExecutionResult(status="skipped_max_positions", trade_id=trade.id,
                               reason_ar=trade.reason_ar)

    margin_usd = float(account.margin_usd_per_trade or 1.0)
    balances = {"available_usdt": None}
    try:
        balances = await client.get_balance()
    except Exception as exc:  # noqa: BLE001
        logger.warning("liquidity_auto: جلب الرصيد فشل (%s) — متابعة بحذر", exc)
    available = balances.get("available_usdt")
    if available is not None and available < margin_usd * 1.2:
        trade = await record_skipped(
            session, candidate, account_id, "skipped_insufficient_balance",
            f"الرصيد المتاح {available:.2f}$ أقل من الهامش المطلوب ×1.2 "
            f"({margin_usd * 1.2:.2f}$)",
        )
        return ExecutionResult(status="skipped_insufficient_balance", trade_id=trade.id,
                               reason_ar=trade.reason_ar)

    # --- خطوة 4: حارس الانزلاق الصارم ±2% (في أي اتجاه) ---
    live_price: Optional[float] = None
    try:
        live_price = await client.get_ticker_price(symbol)
    except Exception:
        try:
            live_price = await client.get_mark_price(symbol)
        except Exception as exc:  # noqa: BLE001
            trade = await record_skipped(session, candidate, account_id, "error",
                                         f"تعذّر جلب السعر الحي: {exc}"[:400], str(exc))
            return ExecutionResult(status="error", trade_id=trade.id, reason_ar=trade.reason_ar)

    slippage_pct = abs(live_price - effective_signal_price) / effective_signal_price * 100.0
    max_slip = float(account.max_slippage_pct or 2.0)
    if slippage_pct > max_slip:
        reason = (
            f"ابتعد السعر بنسبة {slippage_pct:.2f}% (يتجاوز حد ±{max_slip:.1f}%) "
            f"عن سعر الإشارة"
        )
        trade = await record_skipped(
            session, candidate, account_id, "skipped_slippage", reason,
            live_price=live_price, slippage_pct=slippage_pct,
        )
        return ExecutionResult(status="skipped_slippage", trade_id=trade.id,
                               reason_ar=reason, slippage_pct=round(slippage_pct, 4),
                               live_price=live_price)

    # عنصر الصفقة الأساسي (يُنشأ الآن ويُحدَّث عبر الخطوات)
    trade = storage.LiqAutoTrade(
        account_id=account_id,
        source=candidate.source,
        dedup_key=candidate.dedup_key,
        strategy_key=_cand_sk,
        strategy_name=_cand_sn,
        symbol=symbol,
        side=side,
        timeframe=candidate.timeframe,
        signal_label=candidate.signal_label,
        is_golden_explosion=candidate.is_golden_explosion,
        signal_price=effective_signal_price,
        live_price_at_check=live_price,
        slippage_pct=round(slippage_pct, 4),
        margin_type="CROSSED",
        tp_pct=candidate.tp_pct,
        sl_pct=candidate.sl_pct,
        tp_roe_pct=getattr(candidate, "tp_roe_pct", None),
        status="open",
        signal_time_ms=candidate.signal_time_ms,
    )
    session.add(trade)
    await session.commit()  # حجز dedup_key فوراً (سباق مستحيل)

    try:
        await _execute_steps_5_to_8(session, trade, candidate, client, account, live_price, cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        trade.status = "error"
        trade.reason_ar = f"فشل تنفيذ غير متوقع: {exc}"[:400]
        trade.raw_exchange_error = str(exc)[:800]
        await session.commit()
        logger.exception("liquidity_auto: فشل تنفيذ %s %s", side, symbol)
        return ExecutionResult(status="error", trade_id=trade.id, reason_ar=trade.reason_ar)

    return ExecutionResult(status=trade.status, trade_id=trade.id,
                           fill_price=trade.fill_price, reason_ar=trade.reason_ar)


# ---------------------------------------------------------------------------
# الخطوات 5→8 (داخل معاملة واحدة منطقياً — الصفقة محجوزة بالفعل)
# ---------------------------------------------------------------------------
async def _execute_steps_5_to_8(
    session,
    trade: storage.LiqAutoTrade,
    candidate: SignalCandidate,
    client: BinanceFuturesClient,
    account: storage.LiqAutoAccount,
    live_price: float,
    cfg: Optional[storage.LiqAutoConfig] = None,
) -> None:
    symbol = trade.symbol
    side = trade.side
    margin_usd = float(account.margin_usd_per_trade or 1.0)

    info = client.symbol_info(symbol) or {}
    tick_size = str(info.get("tick_size", "0.01"))
    step_size = str(info.get("step_size", "0.001"))
    min_notional = float(info.get("min_notional", "5.0") or 5.0)

    # --- خطوة 5: الهامش المتبادل CROSSED + أقصى رافعة متاحة MAX ---
    await client.set_crossed_margin(symbol)
    if (account.leverage_mode or "MAX").upper() == "CUSTOM" and account.custom_leverage:
        leverage = await client.set_leverage(symbol, int(account.custom_leverage))
    else:
        max_lev = await client.get_max_leverage(symbol)
        leverage = await client.set_leverage(symbol, max_lev)

    # --- خطوة 6: الكمية من هامش $1 × الرافعة + فحص MIN_NOTIONAL/stepSize ---
    target_notional = margin_usd * leverage
    # سقف notional اختياري (0 = بلا سقف — أقصى رافعة كاملة)
    notional_cap = float(account.max_notional_per_trade_usd or 0.0)
    if notional_cap > 0 and target_notional > notional_cap:
        target_notional = notional_cap

    effective_notional = target_notional
    if target_notional < min_notional:
        if bool(account.auto_bump_min_notional):
            bumped = min_notional * 1.05
            bumped_margin = bumped / leverage if leverage > 0 else bumped
            if bumped_margin <= margin_usd + MAX_MARGIN_BUMP_USD:
                effective_notional = bumped
            else:
                trade.status = "skipped_min_notional"
                trade.reason_ar = (
                    f"القيمة الاسمية المطلوبة ({target_notional:.2f}$) تحت الحد الأدنى "
                    f"({min_notional:.2f}$) ورفعها يتجاوز حد أمان الهامش "
                    f"(+{MAX_MARGIN_BUMP_USD:.1f}$)"
                )
                await session.commit()
                return
        else:
            trade.status = "skipped_min_notional"
            trade.reason_ar = (
                f"القيمة الاسمية المطلوبة ({target_notional:.2f}$) تحت الحد الأدنى "
                f"للعقد ({min_notional:.2f}$)"
            )
            await session.commit()
            return

    qty = dec_floor_qty(effective_notional / live_price, step_size)
    if float(qty) <= 0:
        trade.status = "skipped_min_notional"
        trade.reason_ar = "الكمية بعد التقريب لأسفل stepSize أصبحت صفراً"
        await session.commit()
        return

    # ✅ حارس ما بعد التقريب (POST-ROUND-V1): التقريب لأسفل إلى stepSize قد
    # يُسقط القيمة الاسمية الفعلية تحت MIN_NOTIONAL (مثال حي: BTCUSDT بهامش
    # $1 × رافعة عالية ⇐ 0.002 × 47700 = 95.4$ < حد 100$ ⇐ رفض -4164).
    # المعالجة: رفع الكمية لأصغر مضاعف step يجتاز الحد — ضمن سقف أمان
    # الهامش (+$3 — نفس عقد auto_bump للباب 3.1 خطوة 6).
    if min_notional > 0 and float(step_size or 0) > 0:
        actual_notional = float(qty) * live_price
        if actual_notional < min_notional:
            step_f = float(step_size)
            steps_needed = math.ceil((min_notional / live_price) / step_f)
            bumped_qty = dec_floor_qty(steps_needed * step_f, step_size)
            bumped_notional = float(bumped_qty) * live_price
            bumped_margin = bumped_notional / leverage if leverage > 0 else bumped_notional
            if bumped_margin <= margin_usd + MAX_MARGIN_BUMP_USD:
                logger.info(
                    "liquidity_auto: رفع الكمية لاجتياز MIN_NOTIONAL بعد التقريب — "
                    "%s: %s (قيمة اسمية %.2f$ ≥ %.2f$)",
                    symbol, qty, bumped_notional, min_notional,
                )
                qty = bumped_qty
            else:
                trade.status = "skipped_min_notional"
                trade.reason_ar = (
                    f"القيمة الاسمية بعد تقريب stepSize ({actual_notional:.2f}$) تحت الحد "
                    f"الأدنى ({min_notional:.2f}$) ورفعها يتجاوز حد أمان الهامش "
                    f"(+{MAX_MARGIN_BUMP_USD:.1f}$)"
                )
                await session.commit()
                return

    # --- خطوة 7: أمر الدخول MARKET (fill_price من avgPrice الحقيقي) ---
    hedge = await client.is_hedge_mode()
    entry_side = "BUY" if side == "LONG" else "SELL"
    hedge_position_side = side if hedge else None

    res = await client.market_entry(symbol, entry_side, qty, hedge_position_side)
    fill_price = float(res.get("avgPrice") or 0.0) or live_price
    executed_qty = float(res.get("executedQty") or 0.0) or float(qty)
    entry_order_id = int(res.get("orderId") or 0)

    trade.fill_price = fill_price
    trade.quantity = executed_qty
    trade.margin_usd = round(executed_qty * fill_price / leverage, 6) if leverage else None
    trade.notional_usd = round(executed_qty * fill_price, 6)
    trade.leverage_used = leverage
    trade.entry_order_id = entry_order_id
    trade.entry_time_ms = storage.now_ms()
    await session.commit()

    # ✅ RM1-FUTURES-V1 + MULTI-STRATEGY-V1: كل صفقة تُدار بقواعد استراتيجيتها الخاصة بالكامل!
    if str(candidate.source) == "rm1_2545":
        from datetime import datetime, timezone
        from app.services.strategy.live_registry import get_strategy_risk_profile

        _tsk = str(getattr(trade, "strategy_key", None) or getattr(candidate, "strategy_key", None) or "rm1_v2")
        _rp = get_strategy_risk_profile(_tsk)
        if _tsk == "rm1_v2":
            _levels = list(getattr(cfg, "rm1_partial_tp_levels", None) or _rp.get("partial_tp_levels") or storage.RM1_DEFAULT_PARTIAL_TP_LEVELS)
            _trail_pct = float(getattr(cfg, "rm1_trailing_stop_pct", None) or _rp.get("trailing_stop_pct") or storage.RM1_DEFAULT_TRAILING_STOP_PCT)
        else:
            _levels = list(_rp.get("partial_tp_levels") or storage.RM1_DEFAULT_PARTIAL_TP_LEVELS)
            _trail_pct = float(_rp.get("trailing_stop_pct") or 9.0)
        _first_tp_pct = float(_levels[0]["profit_pct"]) if _levels else 5.0
        _init_trail_px = float(dec_round_price(fill_price * (1.0 - _trail_pct / 100.0), tick_size))
        _tp1_px = float(dec_round_price(fill_price * (1.0 + _first_tp_pct / 100.0), tick_size))
        trade.tp_pct = _first_tp_pct
        trade.sl_pct = _trail_pct
        trade.tp_price = _tp1_px
        trade.sl_price = _init_trail_px
        _entry_b4_val = None
        try:
            from app.services.indicators.omega4_guards import get_live_btc_ret_4h_pct
            _b4_now = get_live_btc_ret_4h_pct()
            if _b4_now is not None:
                _entry_b4_val = round(float(_b4_now), 4)
        except Exception:
            _entry_b4_val = None
        trade.risk_state = {
            "strategy_key": _tsk,
            "strategy_name": _rp.get("display_name") or _tsk,
            "spot_symbol": str(candidate.symbol).upper().strip(),
            "initial_qty": float(executed_qty),
            "remaining_qty": float(executed_qty),
            "peak_price": float(fill_price),
            "entry_btc_ret_4h": _entry_b4_val,
            "tp_hits": [],
            "partial_tp_levels": _levels,
            "tp_step_sl_enabled": bool(_rp.get("tp_step_sl_enabled", False)),
            "tp_step_sl_be_offset_pct": float(_rp.get("tp_step_sl_be_offset_pct") or 0.0),
            "be_locked": False,
            "be_stop_price": None,
            "hard_sl_pct": _rp.get("hard_sl_pct"),
            "trailing_stop_pct": _trail_pct,
            "trailing_stop_price": _init_trail_px,
            "pnl_pct": 0.0,
            "last_price": float(fill_price),
            "last_check_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _sn_lbl = _rp.get("short_name") or _tsk
        trade.reason_ar = (
            f"فتح LONG [{_sn_lbl}] — إدارة الجني الجزئي ({len(_levels)} مستويات) "
            f"+ تريلينق -{_trail_pct:g}% من القمة"
            + (f" + وقف خسارة -{_rp['hard_sl_pct']:g}%" if _rp.get("hard_sl_pct") else "")
        )
        await session.commit()
        return

    # --- خطوة 8: أمري TP/SL -----------------------------------------------
    # ✅ TP-ROE1 (طلب المالك 2026-12-11): عند تفعيل tp_roe_pct للصفقة يُحسب
    # سعر جني الربح من الربح على الهامش لا من حركة السعر:
    #     ROE% = حركة السعر% × الرافعة  ⇒  حركة السعر% = tp_roe_pct / الرافعة
    # مضمون لكل رمز مهما كانت رافعته — في وضع MAX كل رمز يأخذ أقصى رافعته
    # الخاصة (10x..125x) وهذا يوحّد الهدف على الهامش (+50% مثلاً) بدل
    # تشتته (+49%..+500%). SL يبقى سعرياً كما هو تماماً (لم يُطلب تعديله).
    # تراجع وقائي: رافعة معدومة أو ناتج غير موجب ⇐ السلوك الأصلي حرفياً.
    close_side = "SELL" if side == "LONG" else "BUY"
    _roe_target = getattr(trade, "tp_roe_pct", None)
    _tp_from_roe = None
    if _roe_target is not None and _roe_target > 0:
        _lev_for_roe = int(leverage) if leverage else 0
        if _lev_for_roe > 0:
            _move = float(_roe_target) / float(_lev_for_roe) / 100.0
            _tp_from_roe = fill_price * (
                (1.0 + _move) if side == "LONG" else (1.0 - _move)
            )
            if _tp_from_roe <= 0:
                _tp_from_roe = None
    if _tp_from_roe is not None:
        tp_price = dec_round_price(_tp_from_roe, tick_size)
        logger.info(
            "liquidity_auto TP-ROE1: %s %s — جني عند %.6g%% على الهامش "
            "(رافعة %dx) ⇒ حركة سعر %.6g%% ⇒ TP=%s",
            side, symbol, float(_roe_target), int(leverage),
            (float(_roe_target) / float(int(leverage))), tp_price,
        )
    elif side == "LONG":
        tp_price = dec_round_price(fill_price * (1 + trade.tp_pct / 100.0), tick_size)
    else:
        tp_price = dec_round_price(fill_price * (1 - trade.tp_pct / 100.0), tick_size)
    if side == "LONG":
        sl_price = dec_round_price(fill_price * (1 - trade.sl_pct / 100.0), tick_size)
    else:
        sl_price = dec_round_price(fill_price * (1 + trade.sl_pct / 100.0), tick_size)

    trade.tp_price = float(tp_price)
    trade.sl_price = float(sl_price)

    # TP أولاً (جني الربح أولوية) — ✅ ALGO-V1: algoId يُخزّن في tp_order_id
    try:
        tp_res = await client.place_close_position_order(
            symbol, close_side, "TAKE_PROFIT_MARKET", tp_price, hedge_position_side,
        )
        trade.tp_order_id = (
            client.extract_close_order_id(tp_res)
            or int(tp_res.get("orderId") or 0)
        )
    except BinanceFuturesError as exc:
        if exc.is_immediate_trigger:
            # السعر قفز فوق الهدف لحظياً — إغلاق فوري لجني الربح (الباب 9 §4)
            logger.warning(
                "liquidity_auto: TP فور-التفعيل لـ %s — إغلاق فوري لجني الربح", symbol,
            )
            await _emergency_market_close(session, trade, client, hedge,
                                          reason="tp_immediate_trigger")
            return
        raise

    # ثم SL (لا مركز مفتوح بلا وقف خسارة أبداً) — ✅ ALGO-V1: algoId في sl_order_id
    try:
        sl_res = await client.place_close_position_order(
            symbol, close_side, "STOP_MARKET", sl_price, hedge_position_side,
        )
        trade.sl_order_id = (
            client.extract_close_order_id(sl_res)
            or int(sl_res.get("orderId") or 0)
        )
    except BinanceFuturesError as exc:
        # إلغاء TP اليتيم أولاً — ✅ ALGO-V1: الإلغاء الذكي ثنائي الجيل
        if trade.tp_order_id:
            try:
                await client.cancel_close_order(symbol, int(trade.tp_order_id))
            except Exception:  # noqa: BLE001
                pass
            trade.tp_order_id = None
        if exc.is_immediate_trigger:
            # السعر تجاوز الوقف لحظياً — إغلاق فوري MARKET عكسي (الباب 3.1)
            logger.warning(
                "liquidity_auto: SL فور-التفعيل لـ %s — إغلاق طوارئ فوري", symbol,
            )
            await _emergency_market_close(session, trade, client, hedge,
                                          reason="sl_immediate_trigger")
            return
        # أي فشل آخر في SL: إغلاق طوارئ أيضاً — لا مركز بلا وقف أبداً
        await _emergency_market_close(session, trade, client, hedge,
                                      reason="sl_place_failed",
                                      raw_error=str(exc))
        return

    await session.commit()


# ---------------------------------------------------------------------------
# الطوارئ: إغلاق MARKET عكسي فوري (reduceOnly) — المركز لا يبقى بلا وقف
# ---------------------------------------------------------------------------
async def _emergency_market_close(
    session,
    trade: storage.LiqAutoTrade,
    client: BinanceFuturesClient,
    hedge: bool,
    reason: str,
    raw_error: Optional[str] = None,
) -> None:
    symbol = trade.symbol
    close_side = "SELL" if trade.side == "LONG" else "BUY"
    hedge_position_side = trade.side if hedge else None
    qty = dec_floor_qty(trade.quantity or 0.0,
                        (client.symbol_info(symbol) or {}).get("step_size", "0.001"))
    try:
        if float(qty) > 0:
            await client.market_close(symbol, close_side, qty, hedge_position_side)
        trade.status = "closed_manual"
        trade.exit_time_ms = storage.now_ms()
        trade.reason_ar = f"إغلاق طوارئ ({reason}) — أمر السوق العكسي نفّذ المركز كاملاً"
        if raw_error:
            trade.raw_exchange_error = raw_error[:800]
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        trade.status = "error"
        trade.reason_ar = f"فشل إغلاق الطوارئ ({reason}): {exc}"[:400]
        trade.raw_exchange_error = str(exc)[:800]
        await session.commit()
        logger.exception("liquidity_auto: فشل إغلاق الطوارئ لـ %s", symbol)


# ===========================================================================
# الإغلاق اليدوي (زر «إغلاق الآن») + طوارئ «إغلاق الكل»
# ===========================================================================
async def close_trade_manual(
    session,
    trade: storage.LiqAutoTrade,
    client: BinanceFuturesClient,
) -> ExecutionResult:
    """إغلاق فوري لصفقة مفتوحة بسعر السوق وإلغاء أوامر TP/SL المرتبطة."""
    if trade.status != "open":
        return ExecutionResult(status=trade.status, trade_id=trade.id,
                               reason_ar="الصفقة ليست مفتوحة")
    symbol = trade.symbol
    # 1) إلغاء أمري TP/SL المرتبطين — ✅ ALGO-V1: الإلغاء الذكي
    #    (DELETE /fapi/v1/algoOrder في جيل Testnet الجديد)
    for oid_field in ("tp_order_id", "sl_order_id"):
        oid = getattr(trade, oid_field, None)
        if oid:
            try:
                await client.cancel_close_order(symbol, int(oid))
            except Exception:  # noqa: BLE001 — أمر ملغى مسبقاً/منفذ
                pass
            setattr(trade, oid_field, None)

    # 2) إغلاق المركز بسعر السوق (reduceOnly)
    try:
        hedge = await client.is_hedge_mode()
        close_side = "SELL" if trade.side == "LONG" else "BUY"
        qty = dec_floor_qty(trade.quantity or 0.0,
                            (client.symbol_info(symbol) or {}).get("step_size", "0.001"))
        if float(qty) > 0:
            res = await client.market_close(
                symbol, close_side, qty, trade.side if hedge else None,
            )
            trade.exit_price = float(res.get("avgPrice") or 0.0) or None
        trade.status = "closed_manual"
        trade.exit_time_ms = storage.now_ms()
        trade.reason_ar = "إغلاق يدوي من الواجهة (زر إغلاق الآن)"
        await session.commit()
        return ExecutionResult(status="closed_manual", trade_id=trade.id)
    except Exception as exc:  # noqa: BLE001
        trade.raw_exchange_error = str(exc)[:800]
        await session.commit()
        return ExecutionResult(status="error", trade_id=trade.id,
                               reason_ar=f"فشل الإغلاق اليدوي: {exc}"[:400])


# ===========================================================================
# ✅ RM1-FUTURES-EXIT-SYNC1 — إغلاق فوري لصفقة rm1_2545 (سلبية الماكدين / مزامنة السبوت)
# ===========================================================================
async def close_rm1_trade_by_exit_sync(
    session,
    trade: storage.LiqAutoTrade,
    client: BinanceFuturesClient,
    *,
    exit_kind: str,
    reason_ar: str,
    exit_meta: Optional[Dict[str, Any]] = None,
) -> ExecutionResult:
    """إغلاق الكمية المتبقية كاملةً لصفقة rm1_2545 في الفيوتشر عبر MARKET reduceOnly=true
    وتسوية الربح/الخسارة المحققة بدقة (سلبية الماكدين 4h+1h أو مزامنة إغلاق السبوت الآلي)."""
    if trade.status != "open":
        return ExecutionResult(status=trade.status, trade_id=trade.id,
                               reason_ar="الصفقة ليست مفتوحة")
    from datetime import datetime, timezone
    from app.liquidity_auto.reconciler import _settle_closed_trade

    symbol = trade.symbol
    close_side = "SELL" if trade.side == "LONG" else "BUY"
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1) إلغاء أي أوامر TP/SL معلّقة إن وُجدت
    for oid_field in ("tp_order_id", "sl_order_id"):
        oid = getattr(trade, oid_field, None)
        if oid:
            try:
                await client.cancel_close_order(symbol, int(oid))
            except Exception:  # noqa: BLE001
                pass
            setattr(trade, oid_field, None)

    try:
        await client.load_exchange_info()
        info = client.symbol_info(symbol) or {}
        step_size = info.get("step_size", "0.001")
        hedge = await client.is_hedge_mode()
        hedge_pside = trade.side if hedge else None

        # 2) قراءة الكمية الحية الفعلية من بايننس فيوتشر (لتجنّب أي فرق بعد الجني الجزئي)
        rs = dict(trade.risk_state or {})
        live_qty: Optional[float] = None
        mark_px: Optional[float] = None
        try:
            open_pos = await client.position_risk()
            for p in open_pos or []:
                if str(p.get("symbol") or "").upper() != symbol:
                    continue
                amt = float(p.get("positionAmt") or 0.0)
                if abs(amt) <= 0:
                    continue
                if trade.side == "LONG" and amt > 0:
                    live_qty = abs(amt)
                    mark_px = float(p.get("markPrice") or 0.0) or None
                    break
                if trade.side == "SHORT" and amt < 0:
                    live_qty = abs(amt)
                    mark_px = float(p.get("markPrice") or 0.0) or None
                    break
            if live_qty is None:
                live_qty = 0.0
        except Exception:  # noqa: BLE001
            live_qty = None

        # ✅ MULTI-STRATEGY-V1: إذا كان هناك أكثر من استراتيجية مفتوحة على نفس الرمز،
        # نغلق كمية هذه الاستراتيجية فقط (min(trade_rem, live_qty)) دون المساس بصفقة الاستراتيجية الأخرى!
        _siblings_cnt = (
            await session.execute(
                select(storage.LiqAutoTrade.id).where(
                    storage.LiqAutoTrade.symbol == symbol,
                    storage.LiqAutoTrade.side == trade.side,
                    storage.LiqAutoTrade.status == "open",
                )
            )
        ).scalars().all()
        _trade_rem = float(rs.get("remaining_qty") if rs.get("remaining_qty") is not None else (trade.quantity or 0.0))
        if len(_siblings_cnt) > 1 and live_qty is not None:
            rem_qty = min(_trade_rem, float(live_qty))
        else:
            rem_qty = float(live_qty) if live_qty is not None else _trade_rem
        qty_str = dec_floor_qty(rem_qty, step_size)
        avg_px = mark_px
        if float(qty_str) > 0:
            res = await client.market_close(symbol, close_side, qty_str, hedge_pside)
            avg_px = float(res.get("avgPrice") or 0.0) or avg_px
            rs["close_order_id"] = int(res.get("orderId") or 0) or None

        rs["remaining_qty"] = 0.0
        rs["exit_sync_kind"] = exit_kind
        rs["exit_sync_at"] = now_iso
        if exit_meta:
            rs["exit_sync_meta"] = dict(exit_meta)
        trade.risk_state = dict(rs)
        if avg_px:
            trade.exit_price = avg_px
        trade.exit_time_ms = storage.now_ms()
        await _settle_closed_trade(session, client, trade)
        net_ok = (trade.realized_pnl_usd or 0.0) >= 0.0
        trade.status = "hit_tp" if net_ok else "hit_sl"
        trade.reason_ar = f"{reason_ar} " + ("✅" if net_ok else "🛑")
        await session.commit()
        logger.info(
            "liquidity_auto RM1-EXIT-SYNC: إغلاق %s (%s) @ %s · PnL=%s$ · %s",
            symbol, exit_kind, avg_px, trade.realized_pnl_usd, trade.reason_ar,
        )
        return ExecutionResult(status=trade.status, trade_id=trade.id, reason_ar=trade.reason_ar)
    except Exception as exc:  # noqa: BLE001
        trade.raw_exchange_error = str(exc)[:800]
        await session.commit()
        logger.warning("liquidity_auto RM1-EXIT-SYNC فشل إغلاق %s (%s): %s", symbol, exit_kind, exc)
        return ExecutionResult(status="error", trade_id=trade.id,
                               reason_ar=f"فشل الإغلاق المتزامن ({exit_kind}): {exc}"[:400])


async def close_all_positions(
    session,
    client: BinanceFuturesClient,
    account: storage.LiqAutoAccount,
) -> Dict[str, Any]:
    """زر الطوارئ: إغلاق كل المراكز المفتوحة فوراً وإلغاء جميع الأوامر المعلقة."""
    closed: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    trades = (
        await session.execute(
            select(storage.LiqAutoTrade).where(storage.LiqAutoTrade.status == "open")
        )
    ).scalars().all()

    symbols = sorted({t.symbol for t in trades})
    # 1) إلغاء جميع الأوامر المعلقة لكل رمز له مركز مفتوح
    #    ✅ ALGO-V1: أوامر TP/SL الشرطية تُلغى لكل صفقة بمعرّفها عبر
    #    الإلغاء الذكي (algoId) — وcancel_all_orders يبقى دفاعاً إضافياً
    #    للأوامر القديمة غير الشرطية على الرمز.
    for t in trades:
        for oid_field in ("tp_order_id", "sl_order_id"):
            oid = getattr(t, oid_field, None)
            if oid:
                try:
                    await client.cancel_close_order(t.symbol, int(oid))
                except Exception as exc:  # noqa: BLE001
                    errors.append({"trade_id": t.id, "symbol": t.symbol,
                                   "stage": "cancel_algo", "error": str(exc)})
                setattr(t, oid_field, None)
    for sym in symbols:
        try:
            await client.cancel_all_orders(sym)
        except Exception as exc:  # noqa: BLE001
            errors.append({"symbol": sym, "stage": "cancel_orders", "error": str(exc)})

    # 2) إغلاق كل مركز بسعر السوق
    for t in trades:
        try:
            hedge = await client.is_hedge_mode()
            close_side = "SELL" if t.side == "LONG" else "BUY"
            qty = dec_floor_qty(t.quantity or 0.0,
                                (client.symbol_info(t.symbol) or {}).get("step_size", "0.001"))
            if float(qty) > 0:
                await client.market_close(t.symbol, close_side, qty,
                                          t.side if hedge else None)
            t.status = "closed_manual"
            t.exit_time_ms = storage.now_ms()
            t.reason_ar = "إغلاق طوارئ جماعي (زر إغلاق الكل)"
            closed.append({"trade_id": t.id, "symbol": t.symbol, "side": t.side,
                           "status": "closed_manual"})
        except Exception as exc:  # noqa: BLE001
            errors.append({"trade_id": t.id, "symbol": t.symbol, "stage": "close",
                           "error": str(exc)})
    await session.commit()
    return {"closed": closed, "errors": errors, "closed_count": len(closed)}


__all__ = [
    "execute_signal",
    "close_trade_manual",
    "close_all_positions",
    "record_skipped",
    "force_execution_exclusions",
    "MAX_MARGIN_BUMP_USD",
]
