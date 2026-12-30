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
from app.liquidity_auto.binance_futures_client import (
    BinanceFuturesClient,
    dec_floor_qty,
)

logger = logging.getLogger(__name__)

# ✅ RECONCILE-RACE-GUARD1:
# فترة سماح 30 ثانية بعد الفتح + تأكيد الغياب في دورتي مطابقة متتاليتين
# قبل تعليم أي صفقة كـ closed_manual (لمنع سباق لقطة positionRisk بعد 151ms مثل #344 MAGICUSDT).
RECONCILE_GRACE_PERIOD_MS: int = 30_000
RECONCILE_MISSING_CONFIRM_CYCLES: int = 2
_MISSING_STREAK: Dict[int, int] = {}


async def _manage_rm1_position(
    session,
    client: BinanceFuturesClient,
    trade: storage.LiqAutoTrade,
    cfg: storage.LiqAutoConfig,
    mark: float,
    pos_amt: float,
    multi_strat_on_symbol: bool = False,
) -> bool:
    """✅ RM1-FUTURES-V1 + MULTI-STRATEGY-V1: إدارة الجني الجزئي + قفل التعادل BE +
    وقف الخسارة الثابت (AEGIS) + التريلينق لكل صفقة حسب قواعد استراتيجيتها الخاصة."""
    from datetime import datetime, timezone
    from app.services.strategy.live_registry import get_strategy_risk_profile

    if mark <= 0 or not trade.fill_price:
        return False

    entry = float(trade.fill_price)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rs = dict(trade.risk_state or {})
    tsk = str(getattr(trade, "strategy_key", None) or rs.get("strategy_key") or "rm1_v2")
    rp = get_strategy_risk_profile(tsk)
    sn_lbl = rp.get("short_name") or tsk

    initial_qty = float(rs.get("initial_qty") or trade.quantity or abs(pos_amt))
    if multi_strat_on_symbol:
        _tracked_rem = float(rs.get("remaining_qty") if rs.get("remaining_qty") is not None else (trade.quantity or initial_qty))
        remaining_qty = min(_tracked_rem, abs(float(pos_amt)))
    else:
        remaining_qty = abs(float(pos_amt))
    prev_peak_price = float(rs.get("peak_price") or entry)
    peak_price = max(prev_peak_price, entry, mark)
    if tsk == "rm1_v2":
        trail_pct = float(
            rs.get("trailing_stop_pct")
            or getattr(cfg, "rm1_trailing_stop_pct", None)
            or storage.RM1_DEFAULT_TRAILING_STOP_PCT
        )
        levels = list(rs.get("partial_tp_levels") or getattr(cfg, "rm1_partial_tp_levels", None) or storage.RM1_DEFAULT_PARTIAL_TP_LEVELS)
    else:
        trail_pct = float(rs.get("trailing_stop_pct") or rp.get("trailing_stop_pct") or 9.0)
        levels = list(rs.get("partial_tp_levels") or rp.get("partial_tp_levels") or storage.RM1_DEFAULT_PARTIAL_TP_LEVELS)

    be_enabled = bool(rs.get("tp_step_sl_enabled", rp.get("tp_step_sl_enabled", False)))
    be_offset = float(rs.get("tp_step_sl_be_offset_pct", rp.get("tp_step_sl_be_offset_pct", 0.0)) or 0.0)
    hard_sl_pct = rs.get("hard_sl_pct") if "hard_sl_pct" in rs else rp.get("hard_sl_pct")
    e2_on = bool(rs.get("e2_profit_floor_enabled", rp.get("e2_profit_floor_enabled", False)))
    e2_arm_pct = float(rs.get("e2_arm_mfe_pct", rp.get("e2_arm_mfe_pct", 18.0)) or 18.0)
    e2_lock_pct = float(rs.get("e2_lock_sl_pct", rp.get("e2_lock_sl_pct", 9.0)) or 9.0)
    _e2_t1_arm_raw = rs.get("e2_tier1_arm_mfe_pct", rp.get("e2_tier1_arm_mfe_pct"))
    _e2_t1_lock_raw = rs.get("e2_tier1_lock_sl_pct", rp.get("e2_tier1_lock_sl_pct"))
    e2_t1_on = bool(e2_on and _e2_t1_arm_raw is not None and _e2_t1_lock_raw is not None)
    e2_t1_arm_pct = float(_e2_t1_arm_raw) if e2_t1_on else 1e9
    e2_t1_lock_pct = float(_e2_t1_lock_raw) if e2_t1_on else 0.0
    _e2_t3_arm_raw = rs.get("e2_tier3_arm_mfe_pct", rp.get("e2_tier3_arm_mfe_pct"))
    _e2_t3_lock_raw = rs.get("e2_tier3_lock_sl_pct", rp.get("e2_tier3_lock_sl_pct"))
    e2_t3_on = bool(e2_on and _e2_t3_arm_raw is not None and _e2_t3_lock_raw is not None)
    e2_t3_arm_pct = float(_e2_t3_arm_raw) if e2_t3_on else 1e9
    e2_t3_lock_pct = float(_e2_t3_lock_raw) if e2_t3_on else 0.0
    e1_on = bool(rs.get("e1_zombie_exit_enabled", rp.get("e1_zombie_exit_enabled", False)))
    e1_min_h = float(rs.get("e1_min_hours", rp.get("e1_min_hours", 24.0)) or 24.0)
    e1_max_mfe = float(rs.get("e1_max_mfe_pct", rp.get("e1_max_mfe_pct", 2.0)) or 2.0)
    e1_max_pnl = float(rs.get("e1_max_pnl_pct", rp.get("e1_max_pnl_pct", -2.5)) or -2.5)
    csl_on = bool(rs.get("csl_btc_enabled", rp.get("csl_btc_enabled", False)))
    _csl_b4_raw = rs.get("csl_btc4h_min", rp.get("csl_btc4h_min", 0.5))
    csl_btc4h_min = float(_csl_b4_raw) if _csl_b4_raw is not None else 0.5
    csl_max_mfe = float(rs.get("csl_max_mfe_pct", rp.get("csl_max_mfe_pct", 5.0)) or 5.0)
    _csl_pnl_raw = rs.get("csl_max_pnl_pct", rp.get("csl_max_pnl_pct", -5.0))
    csl_max_pnl = float(_csl_pnl_raw) if _csl_pnl_raw is not None else -5.0
    post_exit_cd_h = float(rs.get("post_exit_cd_hours", rp.get("post_exit_cd_hours", 0.0)) or 0.0)
    _entry_btc_r4_raw = rs.get("entry_btc_ret_4h")
    _entry_btc_r4 = float(_entry_btc_r4_raw) if _entry_btc_r4_raw is not None else None

    trail_price = round(peak_price * (1.0 - trail_pct / 100.0), 8)
    pnl_pct = round((mark - entry) / entry * 100.0, 4)

    tp_hits: List[Dict[str, Any]] = list(rs.get("tp_hits") or [])
    hit_pcts = {round(float(h.get("profit_pct", 0.0)), 4) for h in tp_hits if isinstance(h, dict)}
    be_locked = bool(rs.get("be_locked") or (be_enabled and len(tp_hits) > 0))
    be_stop_price = round(entry * (1.0 + be_offset / 100.0), 8) if be_locked else None
    # ✅ TITAN-OMEGA_4 / RM1-OMEGA V1/V2: تسليح قاع الربح E2 (طبقة أو طبقتان أو 3 طبقات +20→+12%) بالقمة السابقة حصراً!
    _prev_e2_tier = int(rs.get("e2_tier_active") or (2 if rs.get("e2_floor_armed") else 0))
    _e2_t3_prior = bool(e2_t3_on and (_prev_e2_tier >= 3 or prev_peak_price >= entry * (1.0 + e2_t3_arm_pct / 100.0)))
    _e2_t2_prior = bool(_prev_e2_tier >= 2 or (e2_on and prev_peak_price >= entry * (1.0 + e2_arm_pct / 100.0)))
    _e2_t1_prior = bool(e2_t1_on and (_prev_e2_tier >= 1 or prev_peak_price >= entry * (1.0 + e2_t1_arm_pct / 100.0)))
    e2_armed_prior = bool(_e2_t3_prior or _e2_t2_prior or _e2_t1_prior)
    _e2_t3_now = bool(e2_t3_on and (_e2_t3_prior or peak_price >= entry * (1.0 + e2_t3_arm_pct / 100.0)))
    _e2_t2_now = bool(_e2_t2_prior or (e2_on and peak_price >= entry * (1.0 + e2_arm_pct / 100.0)))
    _e2_t1_now = bool(e2_t1_on and (_e2_t1_prior or peak_price >= entry * (1.0 + e2_t1_arm_pct / 100.0)))
    e2_armed_now = bool(_e2_t3_now or _e2_t2_now or _e2_t1_now)
    e2_tier_now = 3 if _e2_t3_now else (2 if _e2_t2_now else (1 if _e2_t1_now else 0))
    _e2_eff_lock_pct = (
        e2_t3_lock_pct if _e2_t3_prior else (e2_lock_pct if _e2_t2_prior else (e2_t1_lock_pct if _e2_t1_prior else None))
    )
    _e2_eff_arm_pct = (
        e2_t3_arm_pct if _e2_t3_prior else (e2_arm_pct if _e2_t2_prior else (e2_t1_arm_pct if _e2_t1_prior else None))
    )
    e2_floor_price_check = round(entry * (1.0 + _e2_eff_lock_pct / 100.0), 8) if _e2_eff_lock_pct is not None else None
    _e2_disp_lock = (
        e2_t3_lock_pct if _e2_t3_now else (e2_lock_pct if _e2_t2_now else (e2_t1_lock_pct if _e2_t1_now else None))
    )
    e2_floor_price = round(entry * (1.0 + _e2_disp_lock / 100.0), 8) if _e2_disp_lock is not None else None
    _ent_ms = int(getattr(trade, "entry_time_ms", None) or 0)
    if _ent_ms <= 0 and getattr(trade, "created_at", None) is not None:
        try:
            _cd = trade.created_at.replace(tzinfo=timezone.utc) if getattr(trade.created_at, "tzinfo", None) is None else trade.created_at
            _ent_ms = int(_cd.timestamp() * 1000)
        except Exception:
            _ent_ms = 0
    _elapsed_h = max(0.0, (storage.now_ms() - _ent_ms) / 3_600_000.0) if _ent_ms > 0 else 0.0
    _peak_mfe_pct = ((peak_price / entry) - 1.0) * 100.0 if entry > 0 else 0.0

    rs.update({
        "strategy_key": tsk,
        "initial_qty": initial_qty,
        "remaining_qty": remaining_qty,
        "peak_price": peak_price,
        "tp_hits": tp_hits,
        "be_locked": be_locked,
        "be_stop_price": be_stop_price,
        "e2_floor_armed": e2_armed_now,
        "e2_tier_active": e2_tier_now,
        "e2_floor_price": e2_floor_price,
        "hard_sl_pct": hard_sl_pct,
        "trailing_stop_pct": trail_pct,
        "trailing_stop_price": trail_price,
        "pnl_pct": pnl_pct,
        "last_price": mark,
        "last_check_at": now_iso,
    })
    _eff_sl_candidates = [trail_price]
    if be_locked and be_stop_price:
        _eff_sl_candidates.append(be_stop_price)
    if e2_armed_now and e2_floor_price:
        _eff_sl_candidates.append(e2_floor_price)
    trade.sl_price = max(_eff_sl_candidates)
    trade.quantity = remaining_qty

    await client.load_exchange_info()
    sym_info = client.symbol_info(trade.symbol) or {}
    step_size = sym_info.get("step_size", "0.001")
    min_qty = float(sym_info.get("min_qty", "0.001") or 0.001)
    hedge = await client.is_hedge_mode()
    hedge_pside = trade.side if hedge else None

    # 1) جني الأرباح الجزئي (TP1 +5% / TP2 +10% / TP3 +15% — 25% من الكمية الأولية)
    # ✅ RM1-TP-REDUCEONLY-FIX1: أوامر MARKET مع reduceOnly=true في Binance USD-M Futures
    #   معفاة تماماً من حد MIN_NOTIONAL ($5) ويُطبَّق عليها LOT_SIZE (step_size / min_qty) فقط!
    #   كان الشرط السابق يغلق 100% من المركز عند TP1 (+5%) لكل صفقة قيمتها الاسمية < $20 (مثل #346 INITUSDT).
    for lvl in sorted(levels, key=lambda x: float(x.get("profit_pct", 0.0))):
        p_pct = round(float(lvl.get("profit_pct", 0.0)), 4)
        c_pct = float(lvl.get("close_pct", 0.0))
        if p_pct <= 0 or c_pct <= 0 or p_pct in hit_pcts or remaining_qty <= 0:
            continue
        if pnl_pct < p_pct:
            continue

        raw_sell = min(remaining_qty, initial_qty * (c_pct / 100.0))
        sell_qty_str = dec_floor_qty(raw_sell, step_size)
        sell_qty = float(sell_qty_str)
        if sell_qty <= 0 or sell_qty < min_qty:
            # الكمية الجزئية أقل من min_qty — نتخطى الجني الجزئي ونُبقي المركز مفتوحاً للأهداف الأعلى والتريلينق
            continue
        # لا ندمج المتبقي إلا إذا كان غباراً فعلياً أقل من min_qty (غير قابل للبيع في البورصة أصلاً)
        rem_after = max(0.0, remaining_qty - sell_qty)
        if 0 < rem_after < min_qty:
            sell_qty_str = dec_floor_qty(remaining_qty, step_size)
            sell_qty = float(sell_qty_str)
            rem_after = 0.0

        try:
            res = await client.market_close(trade.symbol, "SELL", sell_qty_str, hedge_pside)
            exec_qty = float(res.get("executedQty") or 0.0) or sell_qty
            avg_px = float(res.get("avgPrice") or 0.0) or mark
            oid = int(res.get("orderId") or 0)
            tp_hits.append({
                "profit_pct": p_pct,
                "close_pct": c_pct,
                "price": avg_px,
                "qty": exec_qty,
                "order_id": oid,
                "at_iso": now_iso,
            })
            hit_pcts.add(p_pct)
            remaining_qty = max(0.0, remaining_qty - exec_qty)
            rs["tp_hits"] = tp_hits
            rs["remaining_qty"] = remaining_qty
            if be_enabled:
                be_locked = True
                be_stop_price = round(entry * (1.0 + be_offset / 100.0), 8)
                rs["be_locked"] = True
                rs["be_stop_price"] = be_stop_price
            trade.quantity = remaining_qty
            logger.info(
                "liquidity_auto %s-TP: %s ضرب TP +%.2f%% — بيع %.6g @ %.6g (order=%s · متبقي=%.6g)",
                sn_lbl, trade.symbol, p_pct, exec_qty, avg_px, oid, remaining_qty,
            )
            rem_sellable = float(dec_floor_qty(remaining_qty, step_size))
            if remaining_qty <= 0 or rem_sellable < min_qty:
                trade.risk_state = dict(rs)
                await _settle_closed_trade(session, client, trade)
                trade.status = "hit_tp"
                trade.reason_ar = f"اكتمل جني أرباح [{sn_lbl}] (+{p_pct:g}%) ✅"
                return True
        except Exception as exc:  # noqa: BLE001 — التراجع عن التسجيل لإعادة المحاولة
            logger.warning("liquidity_auto %s-TP فشل بيع جزء %s (+%.2f%%): %s", sn_lbl, trade.symbol, p_pct, exc)

    # 1ب) ✅ MULTI-STRATEGY-V1 + TITAN-OMEGA_4: قاع الربح E2 (+9%) + قفل التعادل BE + وقف الخسارة الثابت + قص الزومبي E1 (24h)
    _prot_exit_label = None
    if (
        remaining_qty > 0
        and e2_on
        and e2_armed_prior
        and e2_floor_price_check is not None
        and mark <= e2_floor_price_check
        and not rs.get("e2_floor_triggered_at")
    ):
        _prot_exit_label = (f"إغلاق قاع الربح E2 (+{_e2_eff_lock_pct:g}% بعد +{_e2_eff_arm_pct:g}%) [{sn_lbl}]", "e2_floor_triggered_at")
    elif remaining_qty > 0 and be_locked and be_stop_price is not None and mark <= be_stop_price and not rs.get("be_triggered_at"):
        _prot_exit_label = (f"إغلاق تأمين التعادل BE ({be_offset:+g}%) [{sn_lbl}]", "be_triggered_at")
    elif (
        remaining_qty > 0
        and hard_sl_pct is not None
        and float(hard_sl_pct) > 0
        and not be_locked
        and pnl_pct <= -float(hard_sl_pct)
        and not rs.get("hard_sl_triggered_at")
    ):
        _prot_exit_label = (f"وقف خسارة ثابت (-{float(hard_sl_pct):g}%) [{sn_lbl}]", "hard_sl_triggered_at")
    elif (
        remaining_qty > 0
        and e1_on
        and _elapsed_h >= e1_min_h
        and _peak_mfe_pct < e1_max_mfe
        and pnl_pct <= e1_max_pnl
        and not rs.get("e1_zombie_triggered_at")
    ):
        _prot_exit_label = (f"إغلاق صفقة خاملة E1 ({e1_min_h:g}س · MFE<{e1_max_mfe:g}%) [{sn_lbl}]", "e1_zombie_triggered_at")
    elif (
        remaining_qty > 0
        and csl_on
        and not be_locked
        and _entry_btc_r4 is not None
        and _entry_btc_r4 > csl_btc4h_min
        and _peak_mfe_pct < (csl_max_mfe - 1e-6)
        and pnl_pct <= csl_max_pnl
        and not rs.get("csl_btc_triggered_at")
    ):
        _prot_exit_label = (
            f"وقف خسارة مشروط CSL_BTC05_50 (BTC4h={_entry_btc_r4:+.2f}% · PnL<={csl_max_pnl:g}%) [{sn_lbl}]",
            "csl_btc_triggered_at",
        )

    if _prot_exit_label is not None:
        _reason_txt, _flag_k = _prot_exit_label
        sell_all_str = dec_floor_qty(remaining_qty, step_size)
        if float(sell_all_str) > 0:
            try:
                res = await client.market_close(trade.symbol, "SELL", sell_all_str, hedge_pside)
                avg_px = float(res.get("avgPrice") or 0.0) or mark
                rs[_flag_k] = now_iso
                rs["close_order_id"] = int(res.get("orderId") or 0) or None
                rs["remaining_qty"] = 0.0
                trade.risk_state = dict(rs)
                trade.exit_price = avg_px
                trade.exit_time_ms = storage.now_ms()
                await _settle_closed_trade(session, client, trade)
                net_ok = (trade.realized_pnl_usd or 0.0) >= 0.0
                trade.status = "hit_tp" if net_ok else "hit_sl"
                trade.reason_ar = f"{_reason_txt} " + ("✅" if net_ok else "🛑")
                logger.info("liquidity_auto %s: إغلاق %s @ %.6g", _reason_txt, trade.symbol, avg_px)
                if _flag_k in ("e1_zombie_triggered_at", "csl_btc_triggered_at") and post_exit_cd_h > 0.0:
                    try:
                        from app.services.indicators.omega4_guards import arm_live_omega4_post_exit_cd
                        _spot_sym_cd = str(rs.get("spot_symbol") or trade.symbol).upper().strip()
                        arm_live_omega4_post_exit_cd(
                            _spot_sym_cd, tsk, hours=post_exit_cd_h,
                            reason="POST_EXIT_E1_ZOMBIE" if _flag_k == "e1_zombie_triggered_at" else "POST_EXIT_CSL_BTC05_50",
                        )
                    except Exception:
                        logger.debug("liquidity_auto post-exit CD arm skipped", exc_info=True)
                if _flag_k == "hard_sl_triggered_at" and bool(rs.get("fast_sl_cd_enabled", rp.get("fast_sl_cd_enabled", False))):
                    try:
                        from app.services.indicators.omega4_guards import record_live_scalp_sl_exit
                        _spot_sym_cd = str(rs.get("spot_symbol") or trade.symbol).upper().strip()
                        record_live_scalp_sl_exit(
                            _spot_sym_cd, tsk,
                            duration_minutes=_elapsed_h * 60.0,
                            max_minutes=float(rs.get("fast_sl_max_minutes", rp.get("fast_sl_max_minutes", 60.0)) or 60.0),
                            cd_hours=float(rs.get("fast_sl_cd_hours", rp.get("fast_sl_cd_hours", 4.0)) or 4.0),
                        )
                    except Exception:
                        logger.debug("liquidity_auto fast-SL CD record skipped", exc_info=True)
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("liquidity_auto فشل %s على %s: %s", _reason_txt, trade.symbol, exc)

    # 2) وقف التريلينق (حسب الاستراتيجية: -10% لـ RM1 و -9% للأبطال) — إغلاق المتبقي بالكامل
    if remaining_qty > 0 and mark <= trail_price and not rs.get("trailing_triggered_at"):
        sell_all_str = dec_floor_qty(remaining_qty, step_size)
        if float(sell_all_str) > 0:
            try:
                res = await client.market_close(trade.symbol, "SELL", sell_all_str, hedge_pside)
                avg_px = float(res.get("avgPrice") or 0.0) or mark
                rs["trailing_triggered_at"] = now_iso
                rs["close_order_id"] = int(res.get("orderId") or 0) or None
                rs["remaining_qty"] = 0.0
                trade.risk_state = dict(rs)
                trade.exit_price = avg_px
                trade.exit_time_ms = storage.now_ms()
                await _settle_closed_trade(session, client, trade)
                net_ok = (trade.realized_pnl_usd or 0.0) >= 0.0
                trade.status = "hit_tp" if net_ok else "hit_sl"
                trade.reason_ar = (
                    f"إغلاق تريلينق ستوب RM1-2545 (-{trail_pct:g}% من القمة {peak_price:.6g}) "
                    + ("✅" if net_ok else "🛑")
                )
                logger.info(
                    "liquidity_auto RM1-TRAIL: إغلاق %s @ %.6g (peak=%.6g · trail=%.6g)",
                    trade.symbol, avg_px, peak_price, trail_price,
                )
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("liquidity_auto RM1-TRAIL فشل إغلاق %s: %s", trade.symbol, exc)

    trade.risk_state = dict(rs)
    return False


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
        # ✅ MULTI-STRAT-UPNL-FIX1: إرفاق إجمالي الربح العائم الحقيقي للمحفظة (مجموع
        # المراكز الفريدة المفتوحة بالاتجاهين بلا أي تكرار للرمز) داخل لقطة الرصيد.
        if isinstance(out.get("balance"), dict):
            out["balance"] = dict(out["balance"])
            out["balance"]["unrealized_pnl_usd"] = round(
                sum(float(p.get("unRealizedProfit", 0.0) or 0.0) for p in positions.values()),
                6,
            )
    except Exception as exc:  # noqa: BLE001
        out["errors"].append({"stage": "position_risk", "error": str(exc)})
        await session.commit()
        return out

    open_trades = list(
        (
            await session.execute(
                select(storage.LiqAutoTrade).where(storage.LiqAutoTrade.status == "open")
            )
        ).scalars().all()
    )

    # ✅ RECONCILE-SELF-HEAL1: مطابقة عكسية مع بايننس — أي مركز حي مفتوح بكمية > 0
    # في positionRisk على بايننس ولا يظهر ضمن open_trades، وكان أحدث سجل له في القاعدة
    # أُغلق خطأً بـ closed_manual (مثل سباق #344 MAGICUSDT) يُعاد تفعيله فوراً إلى open
    # لاستعادة مراقبة TP1/TP2/TP3 والتريلينق وعرضه في الواجهة!
    open_keys = {(t.symbol, t.side) for t in open_trades}
    self_healed = 0
    for (psym, pside), p_row in positions.items():
        if (psym, pside) in open_keys:
            continue
        try:
            latest = (
                await session.execute(
                    select(storage.LiqAutoTrade)
                    .where(
                        storage.LiqAutoTrade.symbol == psym,
                        storage.LiqAutoTrade.side == pside,
                    )
                    .order_by(storage.LiqAutoTrade.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if latest is not None and latest.status == "closed_manual":
                from datetime import datetime, timezone
                live_amt = abs(float(p_row.get("positionAmt", 0.0) or 0.0))
                now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                rs = dict(latest.risk_state or {})
                rs["remaining_qty"] = live_amt
                rs["self_healed_at"] = now_iso
                rs["self_heal_count"] = int(rs.get("self_heal_count") or 0) + 1
                latest.status = "open"
                latest.exit_time_ms = None
                latest.exit_price = None
                latest.realized_pnl_usd = None
                latest.risk_state = rs
                latest.reason_ar = (
                    "استعادة تلقائية (Self-Heal): المركز ما زال مفتوحاً على بايننس — "
                    "استئناف مراقبة TP والتريلينق ✅"
                )
                _MISSING_STREAK.pop(int(latest.id), None)
                open_trades.append(latest)
                open_keys.add((psym, pside))
                self_healed += 1
                logger.warning(
                    "liquidity_auto RECONCILE-SELF-HEAL: إعادة تفعيل #%s %s %s (qty=%s) من closed_manual → open!",
                    latest.id, psym, pside, live_amt,
                )
        except Exception as exc:  # noqa: BLE001
            out["errors"].append({"stage": "self_heal", "symbol": psym, "error": str(exc)})
    if self_healed:
        out["self_healed"] = self_healed

    out["open_trades"] = len(open_trades)
    cfg = await storage.get_config_row(session) if any(
        str(t.source) == "rm1_2545" for t in open_trades
    ) else None

    _sym_side_counts: Dict[Tuple[str, str], int] = {}
    for _ot in open_trades:
        _k = (_ot.symbol, _ot.side)
        _sym_side_counts[_k] = _sym_side_counts.get(_k, 0) + 1

    now_ms_cycle = storage.now_ms()
    for trade in open_trades:
        try:
            pos = positions.get((trade.symbol, trade.side))  # ✅ HEDGE-SIDE-V5.4
            if pos is not None:
                _MISSING_STREAK.pop(int(trade.id), None)
                # --- المركز ما زال مفتوحاً: تحديث القيم الحية ---
                mark = float(pos.get("markPrice", 0.0) or 0.0)
                entry_from_exchange = float(pos.get("entryPrice", 0.0) or 0.0) or trade.fill_price
                _multi_on_sym = _sym_side_counts.get((trade.symbol, trade.side), 1) > 1
                _ex_amt_abs = abs(float(pos.get("positionAmt", 0.0) or 0.0))
                _qty_val = float(trade.quantity or 0.0)
                _qty_differs = (
                    _ex_amt_abs > 0.0
                    and _qty_val > 0.0
                    and (abs(_ex_amt_abs - _qty_val) / _ex_amt_abs) > 0.05
                )
                if _multi_on_sym or _qty_differs:
                    if mark and trade.fill_price and _qty_val > 0.0:
                        _dir_sign = 1.0 if trade.side == "LONG" else -1.0
                        u_pnl = (mark - float(trade.fill_price)) * _qty_val * _dir_sign
                    elif _ex_amt_abs > 0.0 and _qty_val > 0.0:
                        u_pnl = float(pos.get("unRealizedProfit", 0.0) or 0.0) * (_qty_val / _ex_amt_abs)
                    else:
                        u_pnl = float(pos.get("unRealizedProfit", 0.0) or 0.0)
                else:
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
                # ✅ RM1-FUTURES-V1 + MULTI-STRATEGY-V1: إدارة الجني الجزئي + BE + SL + التريلينق
                if str(trade.source) == "rm1_2545" and cfg is not None:
                    closed_now = await _manage_rm1_position(
                        session, client, trade, cfg, mark,
                        float(pos.get("positionAmt", 0.0) or 0.0),
                        multi_strat_on_symbol=_multi_on_sym,
                    )
                    if closed_now:
                        out["closed"] += 1
                        continue
                out["updated"] += 1
            else:
                # ✅ RECONCILE-RACE-GUARD1:
                # 1) فترة سماح 30 ثانية من وقت الفتح — ممنوع الإغلاق المبكر لصفقة وليدة للتو!
                entry_ms = int(trade.entry_time_ms or trade.signal_time_ms or 0)
                age_ms = (now_ms_cycle - entry_ms) if entry_ms > 0 else RECONCILE_GRACE_PERIOD_MS + 1
                if age_ms < RECONCILE_GRACE_PERIOD_MS:
                    logger.info(
                        "liquidity_auto RECONCILE-GRACE: تخطي إغلاق #%s %s (عمرها %.1fث < 30ث)",
                        trade.id, trade.symbol, max(0.0, age_ms / 1000.0),
                    )
                    continue
                # 2) تأكيد الغياب في دورتي مطابقة متتاليتين قبل الإغلاق/التسوية
                tid_int = int(trade.id)
                streak = _MISSING_STREAK.get(tid_int, 0) + 1
                if streak < RECONCILE_MISSING_CONFIRM_CYCLES:
                    _MISSING_STREAK[tid_int] = streak
                    logger.info(
                        "liquidity_auto RECONCILE-CONFIRM: #%s %s غائب عن positionRisk (دورة %d/%d — انتظار تأكيد)",
                        trade.id, trade.symbol, streak, RECONCILE_MISSING_CONFIRM_CYCLES,
                    )
                    continue
                _MISSING_STREAK.pop(tid_int, None)
                # --- المركز أُغلق فعلاً في بايننس (تأكّد بدورتين متتاليتين): تحديد السبب بدقة ---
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

    # --- الأرباح المحققة والعمولة الحقيقية من userTrades (تُصفّى بأوامر هذه الاستراتيجية
    #     تحديداً عند وجود عدة استراتيجيات على نفس العملة حتى لا تختلط الأرباح أبداً!) ---
    realized = 0.0
    commission = 0.0
    last_price: Optional[float] = None
    try:
        trades_rows = await client.user_trades(
            symbol, start_time_ms=trade.entry_time_ms or trade.signal_time_ms, limit=1000,
        )
        rs_map = dict(getattr(trade, "risk_state", None) or {})
        own_oids = set()
        if trade.entry_order_id:
            own_oids.add(int(trade.entry_order_id))
        if rs_map.get("close_order_id"):
            own_oids.add(int(rs_map["close_order_id"]))
        for h in (rs_map.get("tp_hits") or []):
            if isinstance(h, dict) and h.get("order_id"):
                own_oids.add(int(h["order_id"]))
        # إذا كان هناك أكثر من صفقة على نفس الرمز ومُعرفات أوامر هذه الصفقة مسجّلة، نجمع أوامرها هي فقط!
        siblings_open = (
            await session.execute(
                select(storage.LiqAutoTrade.id).where(
                    storage.LiqAutoTrade.symbol == symbol,
                    storage.LiqAutoTrade.id != trade.id,
                    storage.LiqAutoTrade.status == "open",
                ).limit(1)
            )
        ).first()
        filtered_rows = (
            [r for r in trades_rows if int(r.get("orderId") or 0) in own_oids]
            if (siblings_open is not None and own_oids)
            else trades_rows
        )
        for row in filtered_rows:
            realized += float(row.get("realizedPnl", 0.0) or 0.0)
            commission += float(row.get("commission", 0.0) or 0.0)
            last_price = float(row.get("price", 0.0) or 0.0) or last_price
        if filtered_rows:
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
