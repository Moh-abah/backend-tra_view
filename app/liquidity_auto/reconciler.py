# app/liquidity_auto/reconciler.py
"""✅ LIQ-FUTURES-24-7-MASTER — مراقب المراكز والأوامر الحي (Reconciler).

(الباب 3.2 — كل 5–10 ثوانٍ + الباب التاسع §6 استعادة بعد إعادة التشغيل)

الدورة (كل ~6 ثوانٍ):
  1. يقرأ GET /fapi/v2/positionRisk + /fapi/v2/balance:
     · يحدّث لكل صفقة مفتوحة: mark_price · unrealized_pnl_usd ·
       pnl_pct_on_price · roe_pct_on_margin · mfe_pct · mae_pct ·
       liquidation_price.
  2. عندما يُغلق المركز في بايننس (positionAmt == 0):
     · يتحقق من حالة tp_order_id / sl_order_id لتحديد سبب الإغلاق بدقة
       (hit_tp · hit_sl · closed_manual · liquidated).
       ✅ ترحيل ALGO-V1: الحالة عبر close_order_state — عضوية الأمر
       في GET /fapi/v1/openAlgoOrders (جيل Testnet الجديد) أو حالة
       GET /fapi/v1/order (جيل أقدم) — open ⇐ ما زال معلقاً، gone ⇐
       فعّل أو أُلغي.
     * يلغي الأمر المقابل المتبقي تلقائياً (ضرب TP ⇐ إلغاء SL والعكس)
       عبر الإلغاء الذكي (DELETE /fapi/v1/algoOrder في الجيل الجديد).
     · يجلب realizedPnl و commission الحقيقية من /fapi/v1/userTrades
       ويحفظها نهائياً في القاعدة (النتيجة الصافية بعد العمولة).

الاستقلالية بعد إعادة التشغيل (Crash & Restart Safety):
  عند الإقلاع يشغّل نفس الدورة فوراً — يطابق positionRisk + openOrders
  ويحدّث أي صفقة أُغلقت أثناء التوقف ويلغي أي أمر TP/SL يتيم متبقٍ.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.liquidity_auto import storage
from app.liquidity_auto.binance_futures_client import BinanceFuturesClient

logger = logging.getLogger(__name__)


def _pnl_pct(side: str, entry: float, mark: float) -> float:
    if not entry:
        return 0.0
    raw = (mark / entry - 1.0) * 100.0
    return raw if side == "LONG" else -raw


async def reconcile(
    session,
    client: BinanceFuturesClient,
    account: Optional[storage.LiqAutoAccount] = None,
) -> Dict[str, Any]:
    """دورة مطابقة واحدة — تحديث المفتوحة + كشف الإغلاقات + تنظيف الأيتام.

    تعيد ملخصاً {open_trades, updated, closed, errors, balance} — لا ترفع
    أبداً (كل خطأ يُسجل ويتابع الباقي).
    """
    out: Dict[str, Any] = {
        "open_trades": 0, "updated": 0, "closed": 0,
        "errors": [], "balance": None, "ran_at_ms": storage.now_ms(),
        # ✅ QUIET-POLL-V5.1: صفوف المراكز الحية الخام — تُخزّن لقطةً
        # في حالة العامل فتخدم /positions/live دون أي نداء بايننس إضافي.
        "exchange_positions": {},
    }

    # --- الرصيد الحي ---
    try:
        bal = await client.get_balance()
        out["balance"] = bal
        if account is not None:
            account.last_balance_usdt = bal.get("wallet_usdt")
            account.last_available_usdt = bal.get("available_usdt")
            from datetime import datetime, timezone
            account.last_sync_at = datetime.now(timezone.utc).replace(tzinfo=None)
            account.last_error = None
    except Exception as exc:  # noqa: BLE001
        out["errors"].append({"stage": "balance", "error": str(exc)})
        if account is not None:
            account.last_error = str(exc)[:500]

    # --- المراكز الحية من بايننس ---
    # ✅ HEDGE-SIDE-V5.4: مفتاح مزدوج (symbol, side) — في Hedge Mode تعيد
    # بايننس صفاً منفصلاً لكل اتجاه على نفس الرمز، فكان الصف الأخير يطمس
    # الآخر (تحديث شورت بسعر علامة اللونق وحبل صفقة أُغلق مركزها فعلاً).
    # المطابقة أصبحت واعية بالاتجاه، ولقطة /positions/live تبقى مفتاحية
    # بالرمز وحده (آخر صف يفوز) كما تعتمدها الواجهة وstats_today.
    positions: Dict[Tuple[str, str], Dict[str, Any]] = {}
    snapshot_positions: Dict[str, Dict[str, Any]] = {}
    try:
        for p in await client.position_risk():
            amt = float(p.get("positionAmt", 0.0) or 0.0)
            if abs(amt) > 0:
                pside = str(p.get("positionSide", "BOTH") or "BOTH")
                if pside == "LONG":
                    row_side = "LONG"
                elif pside == "SHORT":
                    row_side = "SHORT"
                else:  # BOTH = one-way mode: direction from sign
                    row_side = "LONG" if amt > 0 else "SHORT"
                positions[(str(p.get("symbol")), row_side)] = p
                snapshot_positions[str(p.get("symbol"))] = p
        out["exchange_positions"] = snapshot_positions  # ✅ QUIET-POLL-V5.1
    except Exception as exc:  # noqa: BLE001
        out["errors"].append({"stage": "position_risk", "error": str(exc)})
        await session.commit()
        return out

    open_trades = (
        await session.execute(
            select(storage.LiqAutoTrade).where(storage.LiqAutoTrade.status == "open")
        )
    ).scalars().all()
    out["open_trades"] = len(open_trades)

    for trade in open_trades:
        try:
            pos = positions.get((trade.symbol, trade.side))  # ✅ HEDGE-SIDE-V5.4
            if pos is not None:
                # --- المركز ما زال مفتوحاً: تحديث القيم الحية ---
                mark = float(pos.get("markPrice", 0.0) or 0.0)
                entry_from_exchange = float(pos.get("entryPrice", 0.0) or 0.0) or trade.fill_price
                u_pnl = float(pos.get("unRealizedProfit", 0.0) or 0.0)
                pnl_pct = _pnl_pct(trade.side, trade.fill_price or entry_from_exchange, mark)
                lev = int(trade.leverage_used or 1)
                trade.mark_price = mark
                trade.unrealized_pnl_usd = round(u_pnl, 6)
                trade.pnl_pct_on_price = round(pnl_pct, 4)
                trade.roe_pct_on_margin = round(pnl_pct * lev, 4)
                trade.mfe_pct = round(max(trade.mfe_pct or -1e18, pnl_pct), 4)
                trade.mae_pct = round(min(trade.mae_pct or 1e18, pnl_pct), 4)
                liq = pos.get("liquidationPrice")
                trade.liquidation_price = float(liq) if liq not in (None, "", 0, "0") else None
                out["updated"] += 1
            else:
                # --- المركز أُغلق في بايننس: تحديد السبب بدقة ---
                await _settle_closed_trade(session, client, trade)
                out["closed"] += 1
        except Exception as exc:  # noqa: BLE001
            out["errors"].append({"trade_id": trade.id, "symbol": trade.symbol,
                                  "error": str(exc)})

    await session.commit()
    return out


# ---------------------------------------------------------------------------
# تسوية صفقة أُغلق مركزها: السبب + إلغاء اليتيم + الأرباح الحقيقية
# (✅ ترحيل ALGO-V1: الحسم عبر close_order_state ثنائي الجيل)
# ---------------------------------------------------------------------------
async def _settle_closed_trade(
    session,
    client: BinanceFuturesClient,
    trade: storage.LiqAutoTrade,
) -> None:
    symbol = trade.symbol

    # --- حالة أمري TP/SL عبر الواجهة الذكية (ALGO-V1) ---
    # open = ما زال معلقاً · gone = فعّل أو أُلغي · unknown = تعذّر الجزم
    tp_state: str = "none"
    sl_state: str = "none"
    if trade.tp_order_id:
        tp_state = await client.close_order_state(symbol, int(trade.tp_order_id))
    if trade.sl_order_id:
        sl_state = await client.close_order_state(symbol, int(trade.sl_order_id))

    # --- تصفية قسرية؟ (كشف liquidated بدقة عبر forceOrders — الحسم الأرضي الأول) ---
    liquidated = False
    try:
        force = await client.force_orders(symbol)
        entry_ms = trade.entry_time_ms or trade.signal_time_ms or 0
        for fo in force or []:
            if int(fo.get("time", 0) or 0) >= int(entry_ms):
                liquidated = True
                break
    except Exception:  # noqa: BLE001
        pass

    # --- الأرباح المحققة والعمولة الحقيقية من userTrades (تُحسب أولاً —
    #     إشارة الربح تحسم حالة اختفاء الأمرين معاً) ---
    realized = 0.0
    commission = 0.0
    last_price: Optional[float] = None
    try:
        trades_rows = await client.user_trades(
            symbol, start_time_ms=trade.entry_time_ms or trade.signal_time_ms, limit=1000,
        )
        for row in trades_rows:
            realized += float(row.get("realizedPnl", 0.0) or 0.0)
            commission += float(row.get("commission", 0.0) or 0.0)
            last_price = float(row.get("price", 0.0) or 0.0) or last_price
        if trades_rows:
            trade.realized_pnl_usd = round(realized - commission, 6)
            trade.commission_usd = round(commission, 6)
            trade.exit_price = trade.exit_price or last_price
    except Exception as exc:  # noqa: BLE001
        logger.warning("liquidity_auto: جلب userTrades لـ %s فشل: %s", symbol, exc)

    # --- تحديد سبب الإغلاق بدقة (الترتيب: تصفية ⇐ ضرب أحدهما ⇐ إشارة الربح) ---
    if liquidated:
        trade.status = "liquidated"
        trade.reason_ar = "تصفية قسرية (Liquidation) ⚠️"
    elif tp_state == "gone" and sl_state != "gone":
        trade.status = "hit_tp"
        trade.reason_ar = "ضرب الهدف TAKE_PROFIT_MARKET ✅"
    elif sl_state == "gone" and tp_state != "gone":
        trade.status = "hit_sl"
        trade.reason_ar = "ضرب الوقف STOP_MARKET 🛑"
    elif tp_state == "gone" and sl_state == "gone":
        # اختفى الأمران معاً — الأرجح أحدهما فعّل والآخر أُلغي تلقائياً
        # بانغلاق المركز — الحسم النهائي بإشارة الربح الصافي بعد العمولة.
        net = realized - commission
        if net > 0:
            trade.status = "hit_tp"
            trade.reason_ar = "ضرب الهدف TAKE_PROFIT_MARKET ✅ (حسم بإشارة الربح)"
        elif net < 0:
            trade.status = "hit_sl"
            trade.reason_ar = "ضرب الوقف STOP_MARKET 🛑 (حسم بإشارة الربح)"
        else:
            trade.status = "closed_manual"
            trade.reason_ar = "أُغلق يدوياً أو عبر أمر خارجي"
    else:
        trade.status = "closed_manual"
        trade.reason_ar = "أُغلق يدوياً أو عبر أمر خارجي"

    # --- إلغاء الأوامر الناجية/اليتيمة (ضرب TP ⇐ إلغاء SL والعكس) ---
    # ✅ ALGO-V1: الإلغاء الذكي (DELETE /fapi/v1/algoOrder في الجيل الجديد)
    survivor_id = trade.sl_order_id if trade.status == "hit_tp" else (
        trade.tp_order_id if trade.status == "hit_sl" else None
    )
    if survivor_id:
        try:
            await client.cancel_close_order(symbol, int(survivor_id))
        except Exception:  # noqa: BLE001
            pass
    # تنظيف دفاعي لأي أمر يتيم متبقٍ على الرمز لهذه الصفقة
    for oid_field in ("tp_order_id", "sl_order_id"):
        oid = getattr(trade, oid_field, None)
        if oid and trade.status in ("closed_manual", "liquidated"):
            try:
                await client.cancel_close_order(symbol, int(oid))
            except Exception:  # noqa: BLE001
                pass

    # --- مؤشرات النتيجة النهائية على السعر/الهامش ---
    if trade.fill_price and trade.quantity:
        if trade.realized_pnl_usd is not None:
            net_pct = trade.realized_pnl_usd / (
                trade.fill_price * float(trade.quantity)
            ) * 100.0
            trade.pnl_pct_on_price = round(net_pct, 4)
            if trade.leverage_used:
                trade.roe_pct_on_margin = round(net_pct * int(trade.leverage_used), 4)

    trade.exit_time_ms = trade.exit_time_ms or storage.now_ms()
    trade.unrealized_pnl_usd = 0.0


async def recover_on_boot(session, client: BinanceFuturesClient,
                          account: Optional[storage.LiqAutoAccount] = None) -> Dict[str, Any]:
    """دورة مطابقة فورية عند الإقلاع (استشفاء أي شيء أُغلق أثناء التوقف).

    نفس reconcile() حرفياً — idempotent بالكامل:
      * الصفقات المفتوحة تُحدَّث، والمغلقة أثناء التوقف تُسوّى وتُنظف أوامرها.
      * dedup_key يمنع أي إعادة فتح مزدوجة.
    """
    result = await reconcile(session, client, account)
    logger.info(
        "liquidity_auto: استشفاء الإقلاع — مفتوحة %s · مُحدّثة %s · مُغلقة %s · أخطاء %s",
        result["open_trades"], result["updated"], result["closed"], len(result["errors"]),
    )
    return result


__all__ = ["reconcile", "recover_on_boot"]
