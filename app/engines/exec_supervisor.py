# app/engines/exec_supervisor.py
"""✅ R70 §13.4/§14 — محرك التنفيذ (EXEC): خيط مشرف + مدير دورة حياة الأوامر.

دورة حياة الأمر (حالات لا تقفز — §13.4):
  created → risk_passed → submitted → (partially_filled ⇄) → filled
     │           │            ├─► rejected (رمز بايننس في error_code)
     │           │            └─► failed (خطأ شبكة بعد استعلام المصير)
     │           └─► blocked (بوابة المخاطرة C15 — السبب مسجل)
     └─► canceled (يدوي أو بمفتاح الإيقاف C17)

العقود المنفَّذة هنا:
  C13 — ديمو أولاً (بوابة الحساب الحي في الراوتر — العنوان خاصية الحساب)
  C15 — بوابة المخاطرة والنسب (كل أمر قبل أي نداء بورصة)
  C16 — العزل الحديدي الرابع (لا كتابة في eval_*/radar_* حرفاً واحداً)
  C17 — مفتاح الإيقاف (إلغاء القائم + تعطيل التلقائي + تجميد الجديد)

التتبّع: نبضة كل 5 ثوانٍ للأوامر submitted/partially_filled بمعرّفنا
client_order_id حتى الحسم (idempotency — قاعدة عدم التكرار §12.5).

✅ R70FIX9 — حارس قِدَم الإشارة (قرار المالك — نافذة الشمعة التالية فقط):
  أمر مصدره إشارة لا يُنفَّذ إلا داخل شمعة الإشارة أو الشمعة التالية لها —
  تأخر شمعتين فأكثر = إبطال نهائي (لا تنفيذ ولا نظرة ثانية). الدافع
  الموثّق: الأمر #33 (PDDBUSDT) نفّذ إشارة عمر شمعتها 8.60 يوم بسعر
  +4.85% فوق مستواها — انظر app/services/signal_freshness.py.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import func, select

from app.services.r70_boot_lock import EngineBootGuard, EXEC_ENGINE_LOCK_KEY
from app.envelope import AppError
from app.exchanges.binance_client import (
    BinanceAPIError,
    BinanceClient,
    get_symbol_filters,
    notional_valid,
    qty_min_valid,
    refresh_symbol_filters,
    round_price_to_tick,
    round_qty_to_step,
)
from app.models.exec_models import (
    ExecEvent,
    ExecOrder,
    ExecPosition,
    ExecSettings,
    ExecTrade,
    TradingAccount,
)
from app.security.keys import decrypt_pair, encrypt_pair, mask_key
from app.services.notifications_service import notify
from app.services.signal_freshness import (
    SIGNAL_MAX_CANDLE_LAG,
    signal_is_fresh,
)
from app.services.r70_db import r70_session_maker

logger = logging.getLogger(__name__)

VERSION = "r70-exec-1.0.0"
LIVE_CONFIRM_PHRASE = "أعتمد-الحساب-الحقيقي"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_client_order_id(symbol: str, side: str) -> str:
    """معرّف فريد من عندنا — idempotency (قاعدة عدم التكرار §12.5 · ASCII آمن لـ Binance)."""
    safe_sym = "".join(ch for ch in str(symbol or "") if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ("0" <= ch <= "9"))[:10] or "SYM"
    safe_side = "".join(ch for ch in str(side or "") if ch.isascii() and ch.isalpha())[:1] or "X"
    return f"r70-{safe_sym}-{safe_side}-{uuid.uuid4().hex[:16]}"


async def _event(session, event_type: str, *, account_id=None, order_id=None,
                 signal_id=None, payload=None, result=None) -> None:
    """التدقيق الدائم — كل انتقال حالة صف في exec_events (§13.4)."""
    session.add(ExecEvent(
        ts=_utcnow(), account_id=account_id, order_id=order_id,
        signal_id=str(signal_id) if signal_id is not None else None,
        event_type=event_type, payload=payload, result=result,
    ))


# ---------------------------------------------------------------------------
# بوابة المخاطرة (C15 — كل أمر يمر بها قبل أي نداء بورصة)
# ---------------------------------------------------------------------------
async def risk_gate(order: Dict[str, Any], account: TradingAccount,
                    settings: ExecSettings) -> Dict[str, Any]:
    """فحص كل البوابات — تعيد {passed, checks: [{gate, passed, limit, actual, reason}]}.

    R70FIX5 — وضع الإغلاق (order["closing"]=True): الأوامر **المخفِّضة للمخاطر**
    (بيع لإغلاق مركز/أصل) تُفرض عليها بوابات سلامة التنفيذ فقط (حالة الحساب ·
    سياسة الرمز · فلاتر LOT_SIZE/NOTIONAL) وتُعفى من بوابات **زيادة** المخاطر
    (مفتاح الإيقاف · سقف المبلغ · سقف المراكز · حد الخسارة · مضاد التكرار) —
    حجب زر الخروج وقت الطوارئ يضاعف الخسارة (رأي مالي راسخ في عقود R70).
    """
    checks: List[Dict[str, Any]] = []
    closing = bool(order.get("closing"))

    def add(gate: str, passed: bool, limit=None, actual=None, reason: str = ""):
        checks.append({"gate": gate, "passed": bool(passed), "limit": limit,
                       "actual": actual, "reason": reason})

    # 0) ✅ R70FIX9 — حارس قِدَم الإشارة: نافذة الشمعة التالية فقط.
    #    أمر مصدره إشارة يُقيَّد بشمعة الإشارة نفسها (age=0) أو الشمعة
    #    التالية لها (age=1) — تأخر شمعتين فأكثر = إبطال نهائي مهما كان
    #    السعر أو الحساب (المصدر الوحيد للحمولة: signal_candle_time +
    #    timeframe من اللقطة المجمّدة). فشل حساب العمر (بيانات ناقصة) =
    #    غير صالحة أيضاً (أبواب مغلقة احتياطاً). أوامر الإغلاق ليست
    #    مصدرها إشارة أصلاً فالبوابة لا تنطبق عليها.
    if (not closing) and order.get("source") == "signal":
        sp = order.get("signal_payload") or {}
        fresh, sig_age = signal_is_fresh(sp.get("signal_candle_time"),
                                        sp.get("timeframe"))
        add("signal_freshness", fresh,
            limit=SIGNAL_MAX_CANDLE_LAG, actual=sig_age,
            reason=("الإشارة متقادمة — عمر شمعتها "
                    f"{sig_age if sig_age is not None else '؟'} شمعة "
                    f"(بفريم {sp.get('timeframe') or '؟'}): نافذة الشمعة "
                    "التالية انقضت — إبطال نهائي لا تنفيذ (R70FIX9)")
            if not fresh else "")

    # 1) مفتاح الإيقاف (C17) — معفي عنه أمر الإغلاق (مخفِّض للمخاطر)
    if closing:
        add("kill_switch", True,
            reason="وضع الإغلاق — مسموح تحت مفتاح الإيقاف (تخفيض مخاطر)")
    else:
        add("kill_switch", not settings.kill_switch_active,
            reason="مفتاح الإيقاف نشط — كل جديد مجمَّد" if settings.kill_switch_active else "")
    # 2) حالة الحساب — تُفرض دائماً (سلامة التنفيذ)
    add("account_status", account.status == "enabled",
        reason=f"الحساب {account.status} — لن يُنفَّذ عليه"
        if account.status != "enabled" else "")
    # 3) حدود الرمز (قائمة السماح/المنع)
    allow = account.symbol_allowlist or []
    block = account.symbol_blocklist or []
    sym_ok = (not allow or order["symbol"] in allow) and order["symbol"] not in block
    add("symbol_policy", sym_ok,
        reason="الرمز خارج سياسة الحساب" if not sym_ok else "")
    # 4) سقف المبلغ للأمر الواحد — معفي عنه أمر الإغلاق
    q = float(order.get("quote_amount") or 0.0)
    if closing:
        add("max_quote_per_order", True,
            reason="وضع الإغلاق — لا سقف مبلغ على تصريف موجود")
    else:
        add("max_quote_per_order", q <= float(settings.max_quote_per_order),
            limit=float(settings.max_quote_per_order), actual=q,
            reason="المبلغ فوق السقف" if q > float(settings.max_quote_per_order) else "")
    # 5) سقف المراكز المفتوحة — معفي عنه أمر الإغلاق (البيع يخفض المراكز لا يزيدها)
    if closing:
        add("max_open_positions", True,
            reason="وضع الإغلاق — تصريف موجود لا يفتح مركزاً")
    else:
        maker = r70_session_maker()
        async with maker() as session:
            open_positions = (await session.execute(
                select(func.count(ExecPosition.id)).where(
                    ExecPosition.account_id == int(account.id),
                    ExecPosition.status == "open",
                )
            )).scalar() or 0
        add("max_open_positions", open_positions < int(settings.max_open_positions),
            limit=int(settings.max_open_positions), actual=int(open_positions),
            reason="المراكز المفتوحة على السقف"
            if open_positions >= int(settings.max_open_positions) else "")
    # 5ب) ✅ R70FIX8 + MULTI-STRATEGY-V1 — سقف المراكز **لكل رمز × استراتيجية**:
    # مركز واحد لكل عملة لكل استراتيجية افتراضياً — يمنع نفس الاستراتيجية من التكرار
    # على نفس العملة، ويسمح لاستراتيجيتين مختلفتين (مثل RM1 + TITAN-PRIME) بفتح
    # مركزين مستقلين على نفس العملة بتتبع منفصل تماماً!
    if closing:
        add("max_positions_per_symbol", True,
            reason="وضع الإغلاق — تصريب موجود لا يفتح مركزاً")
    else:
        try:
            mps = int(getattr(settings, "max_positions_per_symbol", 1) or 1)
        except (TypeError, ValueError):
            mps = 1
        _ord_sk = str(order.get("strategy_key") or "rm1_v2")
        maker = r70_session_maker()
        async with maker() as session:
            sym_positions = (await session.execute(
                select(func.count(ExecPosition.id)).where(
                    ExecPosition.account_id == int(account.id),
                    ExecPosition.symbol == str(order["symbol"]),
                    ExecPosition.strategy_key == _ord_sk,
                    ExecPosition.status == "open",
                )
            )).scalar() or 0
        add("max_positions_per_symbol", sym_positions < mps,
            limit=mps, actual=int(sym_positions),
            reason=f"مراكز {order['symbol']} المفتوحة لاستراتيجية {_ord_sk} على السقف "
                   f"({mps}) — لا دخول ثانٍ بنفس العملة لنفس الاستراتيجية"
            if sym_positions >= mps else "")
        # سقف المراكز الاختياري الخاص بالاستراتيجية (إن تم تخصيصه)
        _strat_cap = order.get("strategy_max_open_positions")
        if _strat_cap is not None and int(_strat_cap) > 0:
            async with maker() as session:
                _strat_open = (await session.execute(
                    select(func.count(ExecPosition.id)).where(
                        ExecPosition.account_id == int(account.id),
                        ExecPosition.strategy_key == _ord_sk,
                        ExecPosition.status == "open",
                    )
                )).scalar() or 0
            add("strategy_max_open_positions", _strat_open < int(_strat_cap),
                limit=int(_strat_cap), actual=int(_strat_open),
                reason=f"وصلت استراتيجية {_ord_sk} لسقفها ({_strat_cap})"
                if _strat_open >= int(_strat_cap) else "")
    # 6) حد الخسارة اليومي (نسبة من رأس المال) — معفي عنه أمر الإغلاق
    if closing:
        add("daily_loss_limit", True,
            reason="وضع الإغلاق — لا حد خسارة على تخفيض تعرض قائم")
    else:
        daily_loss_ok = True
        daily_loss_value = 0.0
        maker = r70_session_maker()
        async with maker() as session:
            today_start = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=None
            )
            today_pnl = (await session.execute(
                select(func.coalesce(func.sum(ExecPosition.realized_pnl), 0.0)).where(
                    ExecPosition.account_id == int(account.id),
                    ExecPosition.closed_at >= today_start,
                )
            )).scalar() or 0.0
        snapshot = account.balance_snapshot or {}
        capital = float(snapshot.get("quote_free") or snapshot.get("capital")
                        or float("inf"))
        if today_pnl < 0 and capital not in (float("inf"),):
            daily_loss_value = abs(today_pnl) / max(capital, 1e-9) * 100.0
            daily_loss_ok = daily_loss_value < float(settings.daily_loss_limit_pct)
        add("daily_loss_limit", daily_loss_ok,
            limit=float(settings.daily_loss_limit_pct), actual=round(daily_loss_value, 4),
            reason="تجاوز حد الخسارة اليومي" if not daily_loss_ok else "")
    # 7) حماية التكرار (إشارة واحدة = تنفيذ واحد لكل حساب — UNIQUE) —
    #    أوامر الإغلاق ليست مصدرها إشارة أصلاً فالبوابة لا تنطبق عليها
    # ✅ R70FIX6 — استثناءان حقيقيان:
    #    (أ) صف الأمر نفسه: يُدخل ويُرتكب قبل البوابة (order_created) — بلا
    #        استثنائه تحصي البوابة صفّها هي وتحجب نفسها (عطب اكتُشف حياً).
    #    (ب) المحاولات المحجوبة (blocked): لم تلمس البورصة قط — سُمّها
    #        لإعادة المحاولة خطأ (المالك صحّح المبلغ فتسمم المحاولة الأولى).
    if order.get("source") == "signal" and order.get("signal_id"):
        maker = r70_session_maker()
        async with maker() as session:
            dup_q = (
                select(func.count(ExecOrder.id))
                .where(
                    ExecOrder.signal_id == str(order["signal_id"]),
                    ExecOrder.account_id == int(account.id),
                    ExecOrder.status != "blocked",
                )
            )
            if order.get("order_id") is not None:
                dup_q = dup_q.where(ExecOrder.id != int(order["order_id"]))
            dup = (await session.execute(dup_q)).scalar() or 0
        add("duplicate_protection", dup == 0,
            reason="الإشارة منفَّذة على هذا الحساب سلفاً (UNIQUE — C15)"
            if dup > 0 else "")
    # 8) فلاتر بايننس (LOT_SIZE/MIN_NOTIONAL — من exchangeInfo **عنوان وضع الحساب**)
    filters = get_symbol_filters(order["symbol"], getattr(account, "mode", "live"))
    # قد تكون None لأوامر القيمة المقتبسة (MARKET BUY بـ quoteOrderQty) —
    # الكمية الأساس تحددها البورصة لحظة التنفيذ فلا حد LOT_SIZE يُطبَّق عليها.
    qty_raw = order.get("quantity")
    lot = (filters or {}).get("lot_size")
    notional = (filters or {}).get("min_notional")
    if filters:
        if qty_raw is None:
            add("lot_size", True, limit=lot, actual=None,
                reason="quoteOrderQty — الكمية تحددها البورصة عند التنفيذ")
        else:
            qv = float(qty_raw)
            add("lot_size", qty_min_valid(qv, lot), limit=lot, actual=qv,
                reason="كمية خارج حدود LOT_SIZE"
                if not qty_min_valid(qv, lot) else "")
        add("min_notional", notional_valid(q, notional), limit=notional,
            actual=q, reason="القيمة الاسمية تحت الحد الأدنى"
            if not notional_valid(q, notional) else "")
    passed = all(c["passed"] for c in checks)
    return {"passed": passed, "checks": checks}


# ---------------------------------------------------------------------------
# المحرك
# ---------------------------------------------------------------------------
class ExecSupervisor:
    """خيط مشرف التنفيذ + مدير دورة حياة الأوامر (§13.4)."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_flag = threading.Event()
        self.running = False
        self.last_beat = 0.0
        self.revives = 0
        # ✅ R70FIX1 — حارس إقلاع عابر للعمليات (محرك واحد عبر كل عمال uvicorn)
        self._boot_guard = EngineBootGuard("exec", EXEC_ENGINE_LOCK_KEY)
        self.started_at: Optional[datetime] = None
        self._clients: Dict[int, BinanceClient] = {}
        self.last_binance_call: Optional[datetime] = None
        self.last_binance_latency_ms: Optional[int] = None
        # ✅ R70FIX9 — إشارات متقادمة مرفوضة من المنفّذ التلقائي (منع
        # تكرار التدوين في exec_events كل نبضة 10 ثوان لذات الإشارة)
        self._stale_rejected: Set[str] = set()

    # ------------------------------------------------------------------
    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        # ✅ R70-AUTO-TAKEOVER1 — محرك تنفيذ واحد فقط؛ والعامل الآخر يراقب القفل كل 5ث
        # ويستحوذ تلقائياً عند تعثّر أو إعادة تشغيل العامل الأول (بلا توقف أبداً!)
        if not hasattr(self, "_standby_stop"):
            self._standby_stop = threading.Event()
        if not hasattr(self, "_standby_thread"):
            self._standby_thread = None
        if not self._boot_guard.try_acquire():
            self._standby_stop.clear()
            if self._standby_thread is None or not self._standby_thread.is_alive():
                self._standby_thread = threading.Thread(
                    target=self._standby_takeover_loop,
                    name="r70-exec-standby",
                    daemon=True,
                )
                self._standby_thread.start()
            logger.info(
                "⚡ R70 محرك التنفيذ يعمل في عامل آخر — تفعيل مراقب الاستحواذ الذاتي (يقلع تلقائياً عند تحرر القفل)"
            )
            return True
        self._launch_exec_thread()
        return True

    def _launch_exec_thread(self) -> None:
        self._stop_flag.clear()
        self.running = True
        if self.started_at is None:
            self.started_at = _utcnow()
        self._thread = threading.Thread(
            target=self._run_thread, name="r70-exec-supervisor", daemon=True
        )
        self._thread.start()
        logger.info("⚡ R70 محرك التنفيذ أقلع (خيط مشرف)")

    def _standby_takeover_loop(self) -> None:
        while not self._standby_stop.wait(5.0):
            if self._thread is not None and self._thread.is_alive():
                return
            try:
                if self._boot_guard.try_acquire():
                    logger.warning(
                        "⚡ R70 الاستحواذ الذاتي نجح — تحرر القفل وأقلع محرك التنفيذ هنا تلقائياً!"
                    )
                    self._launch_exec_thread()
                    return
            except Exception:  # noqa: BLE001
                logger.debug("r70-exec-standby check failed", exc_info=True)

    def stop(self) -> bool:
        self.running = False
        if hasattr(self, "_standby_stop"):
            self._standby_stop.set()
        try:
            self._boot_guard.release()
        except Exception:  # noqa: BLE001
            pass
        self._stop_flag.set()
        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop_flag.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=8.0)
        self._thread = None
        logger.info("⚡ R70 محرك التنفيذ توقف")
        return True

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._supervise())
        except Exception:  # noqa: BLE001
            logger.exception("⚡ R70 خيط التنفيذ انهار")
        finally:
            try:
                self._loop.close()
            except Exception:  # noqa: BLE001
                pass
            self._loop = None

    async def _supervise(self) -> None:
        self.last_beat = time.time()
        tasks = [
            asyncio.create_task(self._track_loop()),
            asyncio.create_task(self._autoexec_loop()),
            asyncio.create_task(self._tp_trailing_loop()),
            asyncio.create_task(self._account_health_loop()),
        ]
        while not self._stop_flag.is_set():
            await asyncio.sleep(10.0)
            self.last_beat = time.time()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # إغلاق عملاء بايننس
        for client in list(self._clients.values()):
            try:
                await client.close()
            except Exception:  # noqa: BLE001
                pass
        self._clients.clear()

    # ------------------------------------------------------------------
    # عميل بايننس للحساب (عنوان وضعه — C13 · مفاتيحه لحظة النداء — C14)
    # ------------------------------------------------------------------
    def client_for(self, account: TradingAccount) -> BinanceClient:
        key = int(account.id)
        cached = self._clients.get(key)
        if cached is not None and cached.mode == account.mode:
            return cached
        if account.mode == "testnet":
            api_key, api_secret = decrypt_pair(
                account.testnet_api_key_enc, account.testnet_api_secret_enc
            )
        else:
            api_key, api_secret = decrypt_pair(
                account.live_api_key_enc, account.live_api_secret_enc
            )
        client = BinanceClient(api_key, api_secret, account.mode)
        self._clients[key] = client
        return client

    async def _timed_call(self, fn, *args, **kwargs):
        t0 = time.monotonic()
        try:
            return await fn(*args, **kwargs)
        finally:
            self.last_binance_call = _utcnow()
            self.last_binance_latency_ms = int((time.monotonic() - t0) * 1000)

    # ------------------------------------------------------------------
    # حلقة التتبّع — كل 5 ثوانٍ حتى الحسم (§13.4)
    # ------------------------------------------------------------------
    async def _track_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await self._track_pulse()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("exec track pulse failed (non-fatal)")
            await asyncio.sleep(5.0)

    async def _track_pulse(self) -> None:
        maker = r70_session_maker()
        async with maker() as session:
            orders = (await session.execute(
                select(ExecOrder).where(
                    ExecOrder.status.in_(("submitted", "partially_filled"))
                )
            )).scalars().all()
            order_rows = list(orders)
        for order in order_rows:
            try:
                await self._refresh_order(order.id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("track order %s: %s", order.id, exc)

    async def _refresh_order(self, order_id: int) -> None:
        """استعلام المصير بمعرّفنا — ثم تحديث الحالة والتعبئات والمركز."""
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, int(order_id))
            if order is None or order.status not in ("submitted", "partially_filled"):
                return
            account = await session.get(TradingAccount, int(order.account_id))
        if account is None:
            return
        client = self.client_for(account)
        try:
            data = await self._timed_call(
                client.get_order, order.symbol,
                orig_client_order_id=order.client_order_id,
            )
        except BinanceAPIError as exc:
            # -2013 «Order does not exist» بعد مهلة — أمر مجهول المصير:
            # يبقى معلقاً للفحص اليدوي (لا إيداع جديد أبداً — §12.5)
            logger.warning("exec order %s query: binance %s", order_id, exc)
            return
        status = str(data.get("status") or "").upper()
        executed_qty = float(data.get("executedQty") or 0.0)
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, int(order_id))
            if order is None:
                return
            prev_status = order.status
            new_status = _map_status(status, executed_qty,
                                     float(order.quantity or 0.0))
            if new_status == prev_status and executed_qty == (order.filled_qty or 0.0):
                order.updated_at = _utcnow()
                await session.commit()
                return
            order.filled_qty = executed_qty
            if executed_qty > 0:
                cum_quote = float(data.get("cummulativeQuoteQty") or 0.0)
                order.avg_fill_price = cum_quote / executed_qty
            order.status = new_status
            order.updated_at = _utcnow()
            await _event(session, "order_status_change",
                         account_id=order.account_id, order_id=order.id,
                         signal_id=order.signal_id,
                         payload={"from": prev_status, "to": new_status,
                                  "executed_qty": executed_qty},
                         result=new_status)
            await session.commit()
        # التعبئات (myTrades لهذا الأمر)
        await self._sync_order_trades(order_id)
        # إشعارات الانتقالات (§14.4)
        if new_status == "filled":
            await notify("exec", "order_filled", "success",
                         f"الأمر #{order_id} مكتمل التعبئة",
                         payload={"target": {"lab": "exec", "tab": "orders",
                                             "params": {"order_id": order_id}}})
        elif new_status == "partially_filled":
            await notify("exec", "order_partially_filled", "info",
                         f"الأمر #{order_id} تعبئة جزئية",
                         payload={"target": {"lab": "exec", "tab": "orders",
                                             "params": {"order_id": order_id}}})
        elif new_status == "rejected":
            await notify("exec", "order_rejected", "critical",
                         f"الأمر #{order_id} مرفوض من بايننس",
                         payload={"target": {"lab": "exec", "tab": "orders",
                                             "params": {"order_id": order_id}}})

    async def _sync_order_trades(self, order_id: int) -> None:
        """تسجيل كل تعبئة جديدة للأمر + تحديث المركز (§14.3).

        ✅ EXEC-SELL-CLOSE-FALLBACK1: إذا فشل نداء myTrades أو تأخّر فهرسه على
        بايننس/تستنت رغم أن الأمر filled (filled_qty > 0 و avg_fill_price > 0)
        ولم تُسجّل له أي تعبئة في exec_trades بعد، نسجّل تعبئة حتمية من بيانات
        الأمر نفسها ليُخصم filled_qty ويُغلق المركز تلقائياً فوراً دون مراكز يتيمة.
        """
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, int(order_id))
            if order is None:
                return
            account = await session.get(TradingAccount, int(order.account_id))
        if account is None:
            return
        client = self.client_for(account)
        trades: List[Dict[str, Any]] = []
        try:
            trades = await self._timed_call(
                client.get_my_trades, order.symbol, limit=100
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("myTrades %s: %s (سيتولّى fallback إغلاق المركز)", order.symbol, exc)
            trades = []
        known: set = set()
        maker = r70_session_maker()
        async with maker() as session:
            known_rows = (await session.execute(
                select(ExecTrade.binance_trade_id).where(
                    ExecTrade.account_id == int(order.account_id)
                )
            )).scalars().all()
            known = {int(t) for t in known_rows if t is not None}
            existing_for_order = (await session.execute(
                select(func.count(ExecTrade.id)).where(
                    ExecTrade.order_id == int(order.id)
                )
            )).scalar() or 0
        matched = 0
        for t in trades:
            tid = int(t.get("id") or 0)
            if not tid or tid in known:
                continue
            if int(t.get("orderId") or 0) and order.binance_order_id and \
                    int(t.get("orderId")) != int(order.binance_order_id):
                continue
            matched += 1
            _ord_sk = str(getattr(order, "strategy_key", None) or "rm1_v2")
            _ord_sn = getattr(order, "strategy_name", None)
            _ord_pid = (order.signal_payload or {}).get("position_id") if isinstance(order.signal_payload, dict) else None
            await self._record_trade({
                "account_id": int(order.account_id),
                "mode": order.mode,
                "binance_trade_id": tid,
                "order_id": int(order.id),
                "position_id": _ord_pid,
                "strategy_key": _ord_sk,
                "strategy_name": _ord_sn,
                "symbol": order.symbol,
                "side": str(t.get("isBuyer") and "BUY" or "SELL"),
                "price": float(t.get("price") or 0.0),
                "qty": float(t.get("qty") or 0.0),
                "quote_qty": float(t.get("quoteQty") or 0.0),
                "commission": float(t.get("commission") or 0.0),
                "commission_asset": t.get("commissionAsset"),
                "is_maker": bool(t.get("isMaker")),
                "traded_at": int(t.get("time") or 0),
                "source": "executed",
            })
        # ✅ EXEC-SELL-CLOSE-FALLBACK1: تعبئة حتمية من سجل الأمر الممتلئ إن لم يُرجع myTrades شيئاً
        if (
            matched == 0
            and existing_for_order == 0
            and order.status == "filled"
            and float(order.filled_qty or 0.0) > 0.0
            and float(order.avg_fill_price or 0.0) > 0.0
        ):
            syn_tid = -abs(int(order.binance_order_id or order.id))
            fqty = float(order.filled_qty)
            fpx = float(order.avg_fill_price)
            logger.info(
                "⚡ EXEC-SELL-CLOSE-FALLBACK1: إغلاق/تحديث المركز من بيانات الأمر الممتلئ #%d (%s %s qty=%s @ %s)",
                int(order.id), order.symbol, order.side, fqty, fpx,
            )
            _ord_sk = str(getattr(order, "strategy_key", None) or "rm1_v2")
            _ord_sn = getattr(order, "strategy_name", None)
            _ord_pid = (order.signal_payload or {}).get("position_id") if isinstance(order.signal_payload, dict) else None
            await self._record_trade({
                "account_id": int(order.account_id),
                "mode": order.mode,
                "binance_trade_id": syn_tid,
                "order_id": int(order.id),
                "position_id": _ord_pid,
                "strategy_key": _ord_sk,
                "strategy_name": _ord_sn,
                "symbol": order.symbol,
                "side": str(order.side or "SELL").upper(),
                "price": fpx,
                "qty": fqty,
                "quote_qty": round(fqty * fpx, 8),
                "commission": 0.0,
                "commission_asset": None,
                "is_maker": False,
                "traded_at": int(time.time() * 1000),
                "source": "fill_fallback",
            })

    async def _record_trade(self, t: Dict[str, Any]) -> None:
        """تسجيل تعبئة + تحديث المركز (متوسط مرجّح للشراء · pnl مجمّد للبيع)."""
        maker = r70_session_maker()
        async with maker() as session:
            exists = (await session.execute(
                select(func.count(ExecTrade.id)).where(
                    ExecTrade.account_id == t["account_id"],
                    ExecTrade.binance_trade_id == t["binance_trade_id"],
                )
            )).scalar() or 0
            if exists:
                return
            pnl = None
            from app.services.strategy.live_registry import strategy_display_name
            _src_l = str(t.get("source") or "executed").strip().lower()
            _is_imported_untracked = (_src_l == "imported" or t.get("order_id") is None)
            strat_key = str(t.get("strategy_key") or "rm1_v2")
            strat_name = t.get("strategy_name") or strategy_display_name(strat_key)
            # ✅ WALLET-READONLY-FIX1 (حماية عميقة): أي تعبئة مستوردة/خارجية بلا order_id
            # ممنوع منعاً باتاً أن تفتح أو تعدّل مركز ExecPosition حي (تمنع نشوء مراكز rm1_v2 وهمية)!
            position = None
            if not _is_imported_untracked:
                # ✅ MULTI-STRATEGY-V1: المركز المفتوح يُطابق بالمعرّف الدقيق position_id أو (account_id, symbol, strategy_key)
                if t.get("position_id"):
                    position = await session.get(ExecPosition, int(t["position_id"]))
                    if position is not None and position.status != "open":
                        position = None
                if position is None:
                    position = (await session.execute(
                        select(ExecPosition).where(
                            ExecPosition.account_id == t["account_id"],
                            ExecPosition.symbol == t["symbol"],
                            ExecPosition.strategy_key == strat_key,
                            ExecPosition.status == "open",
                        ).order_by(ExecPosition.id.desc()).limit(1)
                    )).scalar_one_or_none()
                if t["side"] == "BUY":
                    if position is None:
                        _entry_b4_val = None
                        try:
                            from app.services.indicators.omega4_guards import get_live_btc_ret_4h_pct
                            _b4_now = get_live_btc_ret_4h_pct()
                            if _b4_now is not None:
                                _entry_b4_val = round(float(_b4_now), 4)
                        except Exception:
                            _entry_b4_val = None
                        position = ExecPosition(
                            account_id=t["account_id"], mode=t["mode"],
                            symbol=t["symbol"], strategy_key=strat_key,
                            strategy_name=strat_name, status="open",
                            qty=t["qty"], avg_price=t["price"],
                            opened_at=_utcnow(),
                            risk_state={
                                "strategy_key": strat_key,
                                "initial_qty": float(t["qty"]),
                                "peak_price": float(t["price"]),
                                "entry_btc_ret_4h": _entry_b4_val,
                            },
                        )
                        session.add(position)
                        await session.flush()
                        await _event(session, "position_opened",
                                     account_id=t["account_id"],
                                     payload={"symbol": t["symbol"], "strategy_key": strat_key,
                                              "strategy_name": strat_name})
                    else:
                        total_qty = position.qty + t["qty"]
                        position.avg_price = (
                            (position.avg_price * position.qty + t["price"] * t["qty"])
                            / total_qty if total_qty > 0 else position.avg_price
                        )
                        position.qty = total_qty
                else:  # SELL — يخفض/يغلق المركز (سبوت بلا مكشوف §13.4)
                    if position is not None and position.qty > 0:
                        sell_qty = min(t["qty"], position.qty)
                        pnl = round(sell_qty * (t["price"] - position.avg_price), 10)
                        position.qty = position.qty - sell_qty
                        if position.qty <= 1e-12:
                            position.qty = 0.0
                            position.status = "closed"
                            position.closed_at = _utcnow()
                        position.realized_pnl = (position.realized_pnl or 0.0) + (pnl or 0.0)
                        await _event(session, "position_closed"
                                     if position.status == "closed" else "position_reduced",
                                     account_id=t["account_id"],
                                     payload={"symbol": t["symbol"], "pnl": pnl,
                                              "strategy_key": strat_key})
            session.add(ExecTrade(
                account_id=t["account_id"], mode=t["mode"],
                binance_trade_id=t["binance_trade_id"],
                order_id=t.get("order_id"), position_id=position.id if position else None,
                strategy_key=strat_key, strategy_name=strat_name,
                symbol=t["symbol"], side=t["side"], price=t["price"],
                qty=t["qty"], quote_qty=t.get("quote_qty"),
                commission=t.get("commission"),
                commission_asset=t.get("commission_asset"),
                is_maker=t.get("is_maker"), source=t.get("source", "executed"),
                pnl=pnl, traded_at=t.get("traded_at"),
            ))
            await session.commit()

    # ------------------------------------------------------------------
    # الإيداع (بوابة المخاطرة C15 → إيداع بأمر مصدره موثَّق)
    # ------------------------------------------------------------------
    async def submit_order(
        self, account: TradingAccount, order_spec: Dict[str, Any],
    ) -> ExecOrder:
        """إنشاء الأمر + البوابة + الإيداع — يعيد صف الأمر (بحالة نهائية أولية)."""
        settings = await self.get_settings()
        maker = r70_session_maker()
        # حساب الكمية بفلاتر LOT_SIZE (من exchangeInfo عنوان وضع الحساب — C13/C15)
        await refresh_symbol_filters(getattr(account, "mode", "live"))
        filters = get_symbol_filters(order_spec["symbol"],
                                     getattr(account, "mode", "live"))
        price = order_spec.get("price")
        # R70FIX5 — سعر LIMIT على شبكة tickSize (PRICE_FILTER): بايننس يرفض
        # أي سعر خارج الشبكة برمز -1013 — نقرب دائماً قبل الإيداع
        if price is not None and order_spec.get("type") == "LIMIT" and filters:
            price = round_price_to_tick(float(price), filters.get("price_filter"))
        quote_amount = float(order_spec["quote_amount"])
        qty = order_spec.get("quantity")
        if qty is None:
            # MARKET BUY بالقيمة المقتبسة · SELL بالكمية من المركز (يحدده المستدعي)
            if order_spec["side"] == "BUY" and order_spec.get("type") == "MARKET":
                qty = None  # quoteOrderQty مباشرة
            else:
                qty = quote_amount / (price or 1.0)
        if qty is not None and filters:
            qty = round_qty_to_step(qty, filters.get("lot_size"))
        client_order_id = new_client_order_id(
            order_spec["symbol"], order_spec["side"]
        )
        async with maker() as session:
            # ✅ R70FIX6 — إحياء المحاولة المحجوبة بدل إدخال جديد:
            # UNIQUE(signal_id, account_id) على مستوى قاعدة البيانات نفسها —
            # كانت المحاولة المحجوبة (لم تلمس البورصة) تُسمّم كل إعادة محاولة
            # مصحّحة بـIntegrityError. الآن: الصف المحجوب نفسه يُنشأ من جديد
            # (نفس الهوية) وتكمل الدورة — التدقيق محفوظ في الأحداث (order_created
            # لكل محاولة) والقيد UNIQUE محفوظ لكل (إشارة×حساب) فعلي.
            prior = None
            if order_spec.get("source") == "signal" and order_spec.get("signal_id"):
                prior = (await session.execute(
                    select(ExecOrder).where(
                        ExecOrder.signal_id == str(order_spec["signal_id"]),
                        ExecOrder.account_id == int(account.id),
                    )
                )).scalar_one_or_none()
            resurrected = False
            from app.services.strategy.live_registry import (
                strategy_display_name,
                strategy_key_from_radar_label,
            )
            _sig_pl = dict(order_spec.get("signal_payload") or {}) if isinstance(order_spec.get("signal_payload"), dict) else {}
            if order_spec.get("position_id") is not None:
                _sig_pl["position_id"] = int(order_spec["position_id"])
            _ord_sk = str(
                order_spec.get("strategy_key")
                or _sig_pl.get("strategy_key")
                or strategy_key_from_radar_label(_sig_pl.get("strategy"))
            )
            _ord_sn = order_spec.get("strategy_name") or strategy_display_name(_ord_sk)
            order_spec["strategy_key"] = _ord_sk
            order_spec["strategy_name"] = _ord_sn
            if prior is not None and prior.status == "blocked":
                prior.mode = account.mode
                prior.source = order_spec.get("source", "manual")
                prior.signal_payload = _sig_pl or order_spec.get("signal_payload")
                prior.strategy_key = _ord_sk
                prior.strategy_name = _ord_sn
                prior.symbol = order_spec["symbol"]
                prior.side = order_spec["side"]
                prior.type = order_spec.get("type", "MARKET")
                prior.price = price
                prior.quote_amount = quote_amount
                prior.quantity = qty
                prior.status = "created"
                prior.client_order_id = client_order_id
                prior.binance_order_id = None
                prior.filled_qty = None
                prior.avg_fill_price = None
                prior.error_code = None
                prior.error_message = None
                prior.submitted_at = None
                prior.updated_at = _utcnow()
                order = prior
                resurrected = True
            else:
                order = ExecOrder(
                    account_id=int(account.id), mode=account.mode,
                    source=order_spec.get("source", "manual"),
                    signal_id=str(order_spec["signal_id"]) if order_spec.get("signal_id") else None,
                    signal_payload=_sig_pl or order_spec.get("signal_payload"),
                    strategy_key=_ord_sk, strategy_name=_ord_sn,
                    symbol=order_spec["symbol"], side=order_spec["side"],
                    type=order_spec.get("type", "MARKET"), price=price,
                    quote_amount=quote_amount, quantity=qty,
                    status="created", client_order_id=client_order_id,
                )
                session.add(order)
            await session.flush()
            await _event(session, "order_created",
                         account_id=account.id, order_id=order.id,
                         signal_id=order.signal_id,
                         payload={"symbol": order.symbol, "side": order.side,
                                  "quote_amount": quote_amount,
                                  **({"resurrected": True} if resurrected else {})})
            await session.commit()
            order_id = int(order.id)
        # البوابة (C15) — كل أمر قبل أي نداء بورصة
        # ✅ R70FIX6 — مرر هوية الأمر للبوابة لتستثنيها من عدّ التكرار
        gate_payload = {
            "symbol": order_spec["symbol"], "side": order_spec["side"],
            "quote_amount": quote_amount, "quantity": qty,
            "source": order_spec.get("source", "manual"),
            "signal_id": order_spec.get("signal_id"),
            # ✅ MULTI-STRATEGY-V1: تمرير هوية الاستراتيجية لبوابة المخاطرة حتى لا تحجب
            # استراتيجية جديدة (RM1-p25 / TITAN-V4.1) بسبب مركز مفتوح لاستراتيجية أخرى (RM1-p200)!
            "strategy_key": _ord_sk,
            "strategy_name": _ord_sn,
            # ✅ R70FIX9 — اللقطة المجمّدة لبوابة قِدَم الإشارة
            # (signal_candle_time + timeframe — البوابة signal_freshness)
            "signal_payload": order_spec.get("signal_payload"),
            "order_id": order_id,
            # R70FIX5 — وضع الإغلاق: تخفيض مخاطر (يُعفي من بوابات زيادة المخاطرة)
            "closing": bool(order_spec.get("closing")),
        }
        gate = await risk_gate(gate_payload, account, settings)
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, order_id)
            order.risk_checks = gate["checks"]
            if not gate["passed"]:
                order.status = "blocked"
                order.updated_at = _utcnow()
                await _event(session, "order_blocked",
                             account_id=account.id, order_id=order.id,
                             signal_id=order.signal_id,
                             payload={"risk_checks": gate["checks"]},
                             result="blocked")
                await session.commit()
        if not gate["passed"]:
            await notify("exec", "order_blocked", "warning",
                         f"أمر محجوب بوابة المخاطرة: {order_spec['symbol']}",
                         payload={"risk_checks": gate["checks"],
                                  "target": {"lab": "exec", "tab": "orders",
                                             "params": {"order_id": order_id}}})
            maker = r70_session_maker()
            async with maker() as session:
                return await session.get(ExecOrder, order_id)
        # الإيداع على عنوان وضع الحساب (C13)
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, order_id)
            order.status = "risk_passed"
            await session.commit()
        client = self.client_for(account)
        try:
            kwargs: Dict[str, Any] = {}
            if qty is not None:
                kwargs["quantity"] = qty
            elif order_spec["side"] == "BUY":
                kwargs["quote_order_qty"] = quote_amount
            else:
                kwargs["quantity"] = quote_amount  # SELL by qty fallback
            data = await self._timed_call(
                client.place_order,
                symbol=order_spec["symbol"], side=order_spec["side"],
                order_type=order_spec.get("type", "MARKET"),
                price=price if order_spec.get("type") == "LIMIT" else None,
                client_order_id=client_order_id, **kwargs,
            )
        except BinanceAPIError as exc:
            maker = r70_session_maker()
            async with maker() as session:
                order = await session.get(ExecOrder, order_id)
                order.status = "rejected"
                order.error_code = str(exc.code)
                order.error_message = exc.msg[:500]
                order.updated_at = _utcnow()
                await _event(session, "order_rejected",
                             account_id=account.id, order_id=order.id,
                             signal_id=order.signal_id,
                             payload={"code": exc.code, "msg": exc.msg},
                             result="rejected")
                await session.commit()
            await notify("exec", "order_rejected", "critical",
                         f"رفض بايننس: {order_spec['symbol']} ({exc.code})",
                         payload={"error_code": exc.code,
                                  "target": {"lab": "exec", "tab": "orders",
                                             "params": {"order_id": order_id}}})
            maker = r70_session_maker()
            async with maker() as session:
                return await session.get(ExecOrder, order_id)
        except Exception as exc:  # noqa: BLE001 — شبكة: المصير يُحسم بالاستعلام
            maker = r70_session_maker()
            async with maker() as session:
                order = await session.get(ExecOrder, order_id)
                order.status = "submitted"  # يبقى للتتبع — استعلام المصير
                order.error_message = f"network: {exc}"[:400]
                order.updated_at = _utcnow()
                await _event(session, "order_submit_network_error",
                             account_id=account.id, order_id=order.id,
                             payload={"error": str(exc)[:300]},
                             result="pending_query")
                await session.commit()
            maker = r70_session_maker()
            async with maker() as session:
                return await session.get(ExecOrder, order_id)
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, order_id)
            order.status = "submitted"
            order.binance_order_id = int(data.get("orderId") or 0) or None
            order.submitted_at = _utcnow()
            order.updated_at = _utcnow()
            await _event(session, "order_submitted",
                         account_id=account.id, order_id=order.id,
                         signal_id=order.signal_id,
                         payload={"binance_order_id": order.binance_order_id},
                         result="submitted")
            await session.commit()
        # تحديث لقطة الرصيد بعد التنفيذ (§14.6 خطوة 11)
        asyncio.ensure_future(self._refresh_balance_snapshot(int(account.id)))
        maker = r70_session_maker()
        async with maker() as session:
            return await session.get(ExecOrder, order_id)

    async def _refresh_balance_snapshot(self, account_id: int) -> None:
        try:
            maker = r70_session_maker()
            async with maker() as session:
                account = await session.get(TradingAccount, int(account_id))
            if account is None:
                return
            client = self.client_for(account)
            balances = await self._timed_call(client.get_balances)
            maker = r70_session_maker()
            async with maker() as session:
                account = await session.get(TradingAccount, int(account_id))
                if account is not None:
                    account.balance_snapshot = {
                        "ts": _utcnow().isoformat(), "balances": balances,
                        "quote_free": next(
                            (b["free"] for b in balances if b["asset"] == "USDT"), None
                        ),
                    }
                    await session.commit()
        except Exception:  # noqa: BLE001
            logger.debug("balance snapshot refresh failed for %s", account_id)

    # ------------------------------------------------------------------
    # مفتاح الإيقاف (C17)
    # ------------------------------------------------------------------
    async def killswitch(self, reason: str = "owner") -> Dict[str, Any]:
        """فوراً: إلغاء كل قائم على الحسابات المفعّلة + تعطيل التلقائي + تجميد الجديد."""
        maker = r70_session_maker()
        cancelled = 0
        async with maker() as session:
            settings = await session.get(ExecSettings, 1)
            if settings is None:
                settings = ExecSettings(id=1)
                session.add(settings)
            settings.kill_switch_active = True
            settings.kill_switch_at = _utcnow()
            settings.freeze_reason = reason
            await session.commit()
        # إلغاء الأوامر القائمة على البورصة
        async with maker() as session:
            accounts = (await session.execute(
                select(TradingAccount).where(
                    TradingAccount.status == "enabled",
                    TradingAccount.deleted.is_(False),
                )
            )).scalars().all()
            pending = (await session.execute(
                select(ExecOrder).where(
                    ExecOrder.status.in_(("submitted", "partially_filled"))
                )
            )).scalars().all()
        for account in accounts:
            client = self.client_for(account)
            for order in pending:
                if int(order.account_id) != int(account.id):
                    continue
                try:
                    await self._timed_call(
                        client.cancel_order, order.symbol,
                        orig_client_order_id=order.client_order_id,
                    )
                    cancelled += 1
                except Exception:  # noqa: BLE001
                    pass
        # تعطيل التلقائي على كل الحسابات
        async with maker() as session:
            await session.execute(
                select(TradingAccount).where(
                    TradingAccount.auto_execute.is_(True)
                )
            )
            for acc in (await session.execute(
                select(TradingAccount).where(TradingAccount.auto_execute.is_(True))
            )).scalars().all():
                acc.auto_execute = False
            await session.commit()
            await _event(session, "killswitch_activated", payload={"reason": reason,
                                                                  "cancelled": cancelled})
            await session.commit()
        await notify("exec", "killswitch", "critical",
                     "مفتاح الإيقاف فُعّل — كل جديد مجمَّد",
                     payload={"reason": reason, "cancelled": cancelled,
                              "target": {"lab": "exec", "tab": "orders"}})
        return {"kill_switch_active": True, "cancelled_orders": cancelled,
                "reason": reason}

    async def rearm(self) -> Dict[str, Any]:
        """إعادة التسليح بأمر صريح منفصل (C17)."""
        maker = r70_session_maker()
        async with maker() as session:
            settings = await session.get(ExecSettings, 1)
            if settings is None:
                settings = ExecSettings(id=1)
                session.add(settings)
            settings.kill_switch_active = False
            settings.kill_switch_at = None
            settings.freeze_reason = None
            await session.commit()
            await _event(session, "killswitch_rearmed", result="rearmed")
            await session.commit()
        await notify("exec", "killswitch", "info", "مفتاح الإيقاف أُعيد تسليحه")
        return {"kill_switch_active": False}

    # ------------------------------------------------------------------
    # التلقائي — حسابات auto_execute والإشارات الجديدة (§13.0)
    # ------------------------------------------------------------------
    async def _autoexec_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await self._autoexec_pulse()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("exec autoexec pulse failed (non-fatal)")
            await asyncio.sleep(10.0)

    async def _autoexec_pulse(self) -> None:
        settings = await self.get_settings()
        if settings.kill_switch_active or not settings.engine_enabled:
            return
        maker = r70_session_maker()
        async with maker() as session:
            accounts = (await session.execute(
                select(TradingAccount).where(
                    TradingAccount.auto_execute.is_(True),
                    TradingAccount.status == "enabled",
                    TradingAccount.deleted.is_(False),
                )
            )).scalars().all()
            if not accounts:
                return
            executed_signals = set((await session.execute(
                select(ExecOrder.signal_id)
            )).scalars().all())
        # قراءة الإشارات الحية من مخزن الماسح (قراءة فقط — C16)
        from app.models.radar_models import RadarSignal

        async with maker() as session:
            live_signals = (await session.execute(
                select(RadarSignal).where(RadarSignal.state == "live")
            )).scalars().all()
        from app.services.strategy.live_registry import (
            get_all_live_strategies,
            strategy_display_name,
            strategy_key_from_radar_label,
        )
        live_strats_map = await get_all_live_strategies()
        _all_dispatch_batch = []

        for signal in live_signals:
            sig_id = str(int(signal.id))
            if sig_id in executed_signals:
                continue
            is_sell = (signal.type or "entry").lower() not in ("entry", "long", "buy")
            sig_strat_key = strategy_key_from_radar_label(signal.strategy)
            sig_strat_cfg = live_strats_map.get(sig_strat_key) or {}
            sig_strat_name = sig_strat_cfg.get("display_name") or strategy_display_name(sig_strat_key)
            # ✅ MULTI-STRATEGY-V1: لا نفتح صفقات شراء لاستراتيجية مطفأة في السبوت (الخروج SELL مسموح دائماً!)
            if not is_sell:
                if not bool(sig_strat_cfg.get("enabled_spot", False)):
                    continue
                _wl = sig_strat_cfg.get("symbol_whitelist") or []
                if _wl and str(signal.symbol).upper() not in _wl:
                    continue
            # ✅ R70FIX9 — حارس قِدَم الإشارة للشراء (entry) فقط: إشارات الخروج SELL
            # (مثل سلبية ماكد 4س/1س دقيقتين) تُنفَّذ دائماً لإغلاق المركز المفتوح فوراً!
            if not is_sell:
                fresh, sig_age = signal_is_fresh(signal.signal_candle_time,
                                                signal.timeframe)
                if not fresh:
                    if sig_id not in self._stale_rejected:
                        self._stale_rejected.add(sig_id)
                        maker = r70_session_maker()
                        async with maker() as session:
                            await _event(session, "signal_stale_rejected",
                                         signal_id=sig_id,
                                         payload={
                                             "symbol": signal.symbol,
                                             "strategy": signal.strategy,
                                             "strategy_key": sig_strat_key,
                                             "timeframe": signal.timeframe,
                                             "signal_candle_time": int(signal.signal_candle_time),
                                             "candle_age": sig_age,
                                             "max_lag": SIGNAL_MAX_CANDLE_LAG,
                                             "rule": "نافذة الشمعة التالية فقط — "
                                                     "تأخر شمعتين = إبطال نهائي",
                                         },
                                         result="rejected")
                            await session.commit()
                        logger.warning(
                            "auto-exec: إشارة %s (%s · %s) مرفوضة — عمر شمعتها %s شمعة "
                            "(بفريم %s) والحد %d شمعة: لا تنفيذ ولا إعادة نظر",
                            sig_id, signal.symbol, sig_strat_key, sig_age, signal.timeframe,
                            SIGNAL_MAX_CANDLE_LAG)
                    continue
            _strat_quote = sig_strat_cfg.get("quote_per_order")
            _quote_amt = float(_strat_quote) if (_strat_quote is not None and float(_strat_quote) > 0) else float(settings.max_quote_per_order)
            for account in accounts:
                allow = account.symbol_allowlist or []
                block = account.symbol_blocklist or []
                if allow and signal.symbol not in allow:
                    continue
                if signal.symbol in block:
                    continue
                side = "SELL" if is_sell else "BUY"
                order_spec: Dict[str, Any] = {
                    "source": "signal", "signal_id": sig_id,
                    "strategy_key": sig_strat_key,
                    "strategy_name": sig_strat_name,
                    "strategy_max_open_positions": sig_strat_cfg.get("max_open_positions"),
                    "signal_payload": {
                        "symbol": signal.symbol, "strategy": signal.strategy,
                        "strategy_key": sig_strat_key, "strategy_name": sig_strat_name,
                        "timeframe": signal.timeframe, "type": signal.type,
                        "price": signal.price,
                        "signal_candle_time": int(signal.signal_candle_time),
                        "state": signal.state,
                    },
                    "symbol": signal.symbol, "side": side,
                    "type": "MARKET",
                    "quote_amount": _quote_amt,
                }
                if is_sell:
                    # ✅ EXEC-SELL-FIX1 + MULTI-STRATEGY-V1: إغلاق مركز الاستراتيجية المطابقة فقط!
                    async with maker() as session:
                        open_pos = (await session.execute(
                            select(ExecPosition).where(
                                ExecPosition.account_id == int(account.id),
                                ExecPosition.symbol == signal.symbol,
                                ExecPosition.strategy_key == sig_strat_key,
                                ExecPosition.status == "open",
                                ExecPosition.qty > 0,
                            ).order_by(ExecPosition.id.desc()).limit(1)
                        )).scalar_one_or_none()
                    if open_pos is None:
                        continue
                    sell_qty = float(open_pos.qty)
                    est_px = float(signal.price or open_pos.avg_price or 1.0)
                    order_spec["quantity"] = sell_qty
                    order_spec["quote_amount"] = sell_qty * est_px
                    order_spec["closing"] = True
                    order_spec["position_id"] = int(open_pos.id)
                _all_dispatch_batch.append((account, order_spec, sig_id, side, sig_strat_key))

        # ✅ MULTI-STRATEGY-V1 PARALLEL FIRE: تنفيذ إشارات الـ 2/3/4 استراتيجيات بالتوازي الفوري!
        if _all_dispatch_batch:
            async def _exec_one(acc_i, spec_i, sid_i, side_i, sk_i):
                try:
                    order = await self.submit_order(acc_i, spec_i)
                    logger.info("auto-exec: إشارة %s (%s · %s) → أمر %s (%s)",
                                sid_i, side_i, sk_i, order.id, order.status)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("auto-exec signal %s: %s", sid_i, exc)
            await asyncio.gather(*(_exec_one(*item) for item in _all_dispatch_batch))

    # ------------------------------------------------------------------
    # نبض صحة الحسابات (كل 30 دقيقة — §13.3)
    # ------------------------------------------------------------------
    async def _account_health_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await asyncio.sleep(30 * 60)
                maker = r70_session_maker()
                async with maker() as session:
                    accounts = (await session.execute(
                        select(TradingAccount).where(
                            TradingAccount.status == "enabled",
                            TradingAccount.deleted.is_(False),
                        )
                    )).scalars().all()
                for account in accounts:
                    client = self.client_for(account)
                    try:
                        await self._timed_call(client.get_account)
                        maker = r70_session_maker()
                        async with maker() as session:
                            acc = await session.get(TradingAccount, int(account.id))
                            if acc is not None:
                                acc.last_check_at = _utcnow()
                                acc.last_check_ok = True
                                await session.commit()
                    except Exception as exc:  # noqa: BLE001
                        maker = r70_session_maker()
                        async with maker() as session:
                            acc = await session.get(TradingAccount, int(account.id))
                            if acc is not None:
                                acc.last_check_at = _utcnow()
                                acc.last_check_ok = False
                                acc.status = "invalid"
                                await session.commit()
                        await notify("exec", "account_invalid", "critical",
                                     f"فشل فحص الحساب {account.label}",
                                     payload={"error": str(exc)[:200],
                                              "target": {"lab": "exec",
                                                         "tab": "accounts"}})
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("account health loop failed (non-fatal)")

    # ------------------------------------------------------------------
    # ✅ RM1-EXEC-TP-TRAIL1 — حلقة جني الأرباح الجزئي (أرباع 5/10/15%) + تريلينق 10%
    # ------------------------------------------------------------------
    async def _tp_trailing_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await asyncio.sleep(5.0)
                if self._stop_flag.is_set():
                    break
                await self._tp_trailing_pulse()
            except asyncio.CancelledError:
                break
            except Exception:  # noqa: BLE001
                logger.exception("tp_trailing loop failed (non-fatal)")

    async def _tp_trailing_pulse(self) -> None:
        """فحص كل المراكز السبوت المفتوحة: جني أرباح جزئي (قابل للتخصيص) + وقف تريلينق."""
        from app.models.exec_models import DEFAULT_PARTIAL_TP_LEVELS

        settings = await self.get_settings()
        if not bool(getattr(settings, "tp_trailing_enabled", True)):
            return
        raw_levels = getattr(settings, "partial_tp_levels", None)
        tp_levels = (
            list(raw_levels)
            if isinstance(raw_levels, list) and raw_levels
            else [dict(x) for x in DEFAULT_PARTIAL_TP_LEVELS]
        )
        tp_levels.sort(key=lambda x: float(x.get("profit_pct") or 0.0))
        trail_on = bool(getattr(settings, "trailing_stop_enabled", True))
        trail_pct = float(getattr(settings, "trailing_stop_pct", 10.0) or 10.0)

        maker = r70_session_maker()
        async with maker() as session:
            open_positions = (await session.execute(
                select(ExecPosition).where(
                    ExecPosition.status == "open",
                    ExecPosition.qty > 0,
                )
            )).scalars().all()
            if not open_positions:
                return
            acc_ids = {int(p.account_id) for p in open_positions}
            accounts = {
                int(a.id): a
                for a in (await session.execute(
                    select(TradingAccount).where(TradingAccount.id.in_(acc_ids))
                )).scalars().all()
            }
            pending_sells = {
                (int(r[0]), str(r[1]), str(r[2] or "rm1_v2"))
                for r in (await session.execute(
                    select(ExecOrder.account_id, ExecOrder.symbol, ExecOrder.strategy_key).where(
                        ExecOrder.side == "SELL",
                        ExecOrder.status.in_(("created", "risk_passed", "submitted", "partially_filled")),
                    )
                )).fetchall()
            }

        # ✅ EXEC-ENV-PRICE2: فصل صارم بين أسعار Testnet وMainnet في حارس المخاطرة!
        # حسابات Mainnet (الحقيقية) تقرأ سعر Mainnet الدفعي، بينما حسابات Testnet تقرأ من
        # دفتر Testnet نفسه (أو client.get_ticker_price) المطابق لسعر التنفيذ الحقيقي،
        # لمنع إطلاق TP/SL/BE وهمي خلال ثوانٍ بسبب فارق دفتر Testnet عن Mainnet.
        _mainnet_prices: Dict[str, float] = {}
        _testnet_prices: Dict[str, float] = {}
        try:
            _live_syms = sorted({
                str(p.symbol).upper()
                for p in open_positions
                if getattr(p, "symbol", None)
                and str(getattr(accounts.get(int(p.account_id)), "mode", "") or "").lower() != "testnet"
            })
            _test_syms = sorted({
                str(p.symbol).upper()
                for p in open_positions
                if getattr(p, "symbol", None)
                and str(getattr(accounts.get(int(p.account_id)), "mode", "") or "").lower() == "testnet"
            })
            import json as _json
            import httpx as _httpx
            # ✅ TESTNET-400-GUARD1: ذاكرة سلبية 30د للرموز غير المدرجة في Testnet (مثل 币安人生USDT / QQQBUSDT)
            # تمنع عاصفة HTTP 400 Bad Request كل ثوانٍ دون المساس بـ Mainnet إطلاقاً!
            if not hasattr(self, "_invalid_ticker_syms"):
                self._invalid_ticker_syms: Dict[Tuple[str, str], float] = {}
            _now_mono_px = time.monotonic()

            async def _fetch_batch(_hc, _base_url: str, _syms: list[str], _out: Dict[str, float]):
                if not _syms:
                    return
                _is_tn_url = "testnet.binance.vision" in _base_url
                _valid_syms = [
                    _s for _s in _syms
                    if self._invalid_ticker_syms.get((_base_url, _s), 0.0) <= _now_mono_px
                    and (not _is_tn_url or _s.isascii())
                ]
                if not _valid_syms:
                    return
                _r = await _hc.get(
                    f"{_base_url}/api/v3/ticker/price",
                    params={"symbols": _json.dumps(_valid_syms, separators=(",", ":"))},
                )
                if _r.status_code == 200:
                    _arr = _r.json()
                    if isinstance(_arr, list):
                        for _it in _arr:
                            _s = str(_it.get("symbol") or "").upper()
                            _px = float(_it.get("price") or 0.0)
                            if _s and _px > 0:
                                _out[_s] = _px
                else:
                    async def _one_px(_sym: str):
                        try:
                            _r1 = await _hc.get(f"{_base_url}/api/v3/ticker/price", params={"symbol": _sym})
                            if _r1.status_code == 200:
                                _p1 = float((_r1.json() or {}).get("price") or 0.0)
                                if _p1 > 0:
                                    _out[_sym] = _p1
                            elif _r1.status_code == 400 and _is_tn_url:
                                self._invalid_ticker_syms[(_base_url, _sym)] = time.monotonic() + 1800.0
                        except Exception:
                            pass
                    await asyncio.gather(*(_one_px(_s) for _s in _valid_syms))

            if _live_syms or _test_syms:
                async with _httpx.AsyncClient(timeout=4.0) as _hc:
                    await asyncio.gather(
                        _fetch_batch(_hc, "https://api.binance.com", _live_syms, _mainnet_prices),
                        _fetch_batch(_hc, "https://testnet.binance.vision", _test_syms, _testnet_prices),
                    )
        except Exception:  # noqa: BLE001 — fallback تلقائي إلى client
            _mainnet_prices = {}
            _testnet_prices = {}

        from app.services.strategy.live_registry import get_strategy_risk_profile

        for pos in open_positions:
            acc = accounts.get(int(pos.account_id))
            if acc is None or acc.deleted or acc.status != "enabled":
                continue
            pos_sk = str(getattr(pos, "strategy_key", None) or "rm1_v2")
            pos_sn = getattr(pos, "strategy_name", None)
            if (int(pos.account_id), pos.symbol, pos_sk) in pending_sells:
                continue
            avg_price = float(pos.avg_price or 0.0)
            cur_qty = float(pos.qty or 0.0)
            if avg_price <= 0 or cur_qty <= 0:
                continue

            # ✅ MULTI-STRATEGY-V1: كل صفقة تُدار بقواعد استراتيجيتها الخاصة بالكامل!
            rp = get_strategy_risk_profile(pos_sk, settings)
            pos_tp_levels = sorted(
                list(rp.get("partial_tp_levels") or tp_levels),
                key=lambda x: float(x.get("profit_pct") or 0.0),
            )
            pos_trail_on = bool(rp.get("trailing_stop_enabled", trail_on))
            pos_trail_pct = float(rp.get("trailing_stop_pct") or trail_pct)
            pos_be_enabled = bool(rp.get("tp_step_sl_enabled", False))
            pos_be_offset = float(rp.get("tp_step_sl_be_offset_pct") or 0.0)
            pos_hard_sl_pct = rp.get("hard_sl_pct")
            pos_e2_on = bool(rp.get("e2_profit_floor_enabled", False))
            pos_e2_arm_pct = float(rp.get("e2_arm_mfe_pct", 18.0) or 18.0)
            pos_e2_lock_pct = float(rp.get("e2_lock_sl_pct", 9.0) or 9.0)
            _e2_t1_arm_raw = rp.get("e2_tier1_arm_mfe_pct")
            _e2_t1_lock_raw = rp.get("e2_tier1_lock_sl_pct")
            pos_e2_t1_on = bool(pos_e2_on and _e2_t1_arm_raw is not None and _e2_t1_lock_raw is not None)
            pos_e2_t1_arm_pct = float(_e2_t1_arm_raw) if pos_e2_t1_on else 1e9
            pos_e2_t1_lock_pct = float(_e2_t1_lock_raw) if pos_e2_t1_on else 0.0
            _e2_t3_arm_raw = rp.get("e2_tier3_arm_mfe_pct")
            _e2_t3_lock_raw = rp.get("e2_tier3_lock_sl_pct")
            pos_e2_t3_on = bool(pos_e2_on and _e2_t3_arm_raw is not None and _e2_t3_lock_raw is not None)
            pos_e2_t3_arm_pct = float(_e2_t3_arm_raw) if pos_e2_t3_on else 1e9
            pos_e2_t3_lock_pct = float(_e2_t3_lock_raw) if pos_e2_t3_on else 0.0
            pos_e1_on = bool(rp.get("e1_zombie_exit_enabled", False))
            pos_e1_min_h = float(rp.get("e1_min_hours", 24.0) or 24.0)
            pos_e1_max_mfe = float(rp.get("e1_max_mfe_pct", 2.0) or 2.0)
            pos_e1_max_pnl = float(rp.get("e1_max_pnl_pct", -2.5) or -2.5)
            pos_csl_on = bool(rp.get("csl_btc_enabled", False))
            pos_csl_btc4h_min = float(rp.get("csl_btc4h_min", 0.5) if rp.get("csl_btc4h_min") is not None else 0.5)
            pos_csl_max_mfe = float(rp.get("csl_max_mfe_pct", 5.0) or 5.0)
            pos_csl_max_pnl = float(rp.get("csl_max_pnl_pct", -5.0) if rp.get("csl_max_pnl_pct") is not None else -5.0)
            pos_post_exit_cd_h = float(rp.get("post_exit_cd_hours", 0.0) or 0.0)
            pos_sn = pos_sn or rp.get("display_name") or pos_sk

            client = self.client_for(acc)
            _is_testnet = str(getattr(acc, "mode", "") or "").lower() == "testnet"
            live_price = (
                _testnet_prices.get(str(pos.symbol).upper())
                if _is_testnet
                else _mainnet_prices.get(str(pos.symbol).upper())
            )
            if not live_price or live_price <= 0:
                _sym_u = str(pos.symbol).upper()
                _inv_tn = (
                    _is_testnet
                    and (
                        not _sym_u.isascii()
                        or getattr(self, "_invalid_ticker_syms", {}).get(
                            ("https://testnet.binance.vision", _sym_u), 0.0
                        ) > time.monotonic()
                    )
                )
                if _inv_tn:
                    continue
                try:
                    live_price = await client.get_ticker_price(pos.symbol)
                except Exception:  # noqa: BLE001
                    if _is_testnet and hasattr(self, "_invalid_ticker_syms"):
                        self._invalid_ticker_syms[("https://testnet.binance.vision", _sym_u)] = time.monotonic() + 1800.0
                    continue
            if not live_price or live_price <= 0:
                continue

            rs = dict(getattr(pos, "risk_state", None) or {})
            initial_qty = float(rs.get("initial_qty") or cur_qty)
            if initial_qty < cur_qty:
                initial_qty = cur_qty
            prev_peak_price = float(rs.get("peak_price") or avg_price)
            peak_price = max(prev_peak_price, float(live_price), avg_price)
            tp_hits = [float(x) for x in (rs.get("tp_hits") or [])]
            trail_price = peak_price * (1.0 - pos_trail_pct / 100.0) if (pos_trail_on and pos_trail_pct > 0) else None
            pnl_pct = ((float(live_price) / avg_price) - 1.0) * 100.0
            be_locked = bool(rs.get("be_locked") or (pos_be_enabled and len(tp_hits) > 0))
            be_stop_price = round(avg_price * (1.0 + pos_be_offset / 100.0), 10) if be_locked else None
            # ✅ TITAN-OMEGA_4 / RM1-OMEGA V1/V2: تسليح قاع الربح E2 (طبقة أو طبقتان أو 3 طبقات +20→+12%) بالقمة السابقة حصراً!
            _prev_e2_tier = int(rs.get("e2_tier_active") or (2 if rs.get("e2_floor_armed") else 0))
            _e2_t3_prior = bool(pos_e2_t3_on and (_prev_e2_tier >= 3 or prev_peak_price >= avg_price * (1.0 + pos_e2_t3_arm_pct / 100.0)))
            _e2_t2_prior = bool(_prev_e2_tier >= 2 or (pos_e2_on and prev_peak_price >= avg_price * (1.0 + pos_e2_arm_pct / 100.0)))
            _e2_t1_prior = bool(pos_e2_t1_on and (_prev_e2_tier >= 1 or prev_peak_price >= avg_price * (1.0 + pos_e2_t1_arm_pct / 100.0)))
            e2_armed_prior = bool(_e2_t3_prior or _e2_t2_prior or _e2_t1_prior)
            _e2_t3_now = bool(pos_e2_t3_on and (_e2_t3_prior or peak_price >= avg_price * (1.0 + pos_e2_t3_arm_pct / 100.0)))
            _e2_t2_now = bool(_e2_t2_prior or (pos_e2_on and peak_price >= avg_price * (1.0 + pos_e2_arm_pct / 100.0)))
            _e2_t1_now = bool(pos_e2_t1_on and (_e2_t1_prior or peak_price >= avg_price * (1.0 + pos_e2_t1_arm_pct / 100.0)))
            e2_armed_now = bool(_e2_t3_now or _e2_t2_now or _e2_t1_now)
            e2_tier_now = 3 if _e2_t3_now else (2 if _e2_t2_now else (1 if _e2_t1_now else 0))
            # سعر الحماية الفعّال للفحص على النبضة الحالية يستخدم الطبقة المُسلَّحة سابقاً حصراً (صفر استشراف!)
            _e2_eff_lock_pct = (
                pos_e2_t3_lock_pct if _e2_t3_prior else (pos_e2_lock_pct if _e2_t2_prior else (pos_e2_t1_lock_pct if _e2_t1_prior else None))
            )
            _e2_eff_arm_pct = (
                pos_e2_t3_arm_pct if _e2_t3_prior else (pos_e2_arm_pct if _e2_t2_prior else (pos_e2_t1_arm_pct if _e2_t1_prior else None))
            )
            e2_floor_price_check = round(avg_price * (1.0 + _e2_eff_lock_pct / 100.0), 10) if _e2_eff_lock_pct is not None else None
            _e2_disp_lock = (
                pos_e2_t3_lock_pct if _e2_t3_now else (pos_e2_lock_pct if _e2_t2_now else (pos_e2_t1_lock_pct if _e2_t1_now else None))
            )
            e2_floor_price = round(avg_price * (1.0 + _e2_disp_lock / 100.0), 10) if _e2_disp_lock is not None else None
            _entry_btc_r4_raw = rs.get("entry_btc_ret_4h")
            _entry_btc_r4 = float(_entry_btc_r4_raw) if _entry_btc_r4_raw is not None else None
            _elapsed_h = 0.0
            if getattr(pos, "opened_at", None) is not None:
                try:
                    _op_dt = pos.opened_at.replace(tzinfo=None) if getattr(pos.opened_at, "tzinfo", None) else pos.opened_at
                    _elapsed_h = max(0.0, (_utcnow() - _op_dt).total_seconds() / 3600.0)
                except Exception:
                    _elapsed_h = 0.0
            _peak_mfe_pct = ((peak_price / avg_price) - 1.0) * 100.0 if avg_price > 0 else 0.0

            rs.update({
                "strategy_key": pos_sk,
                "initial_qty": initial_qty,
                "peak_price": peak_price,
                "tp_hits": tp_hits,
                "be_locked": be_locked,
                "be_stop_price": be_stop_price,
                "e2_floor_armed": e2_armed_now,
                "e2_tier_active": e2_tier_now,
                "e2_floor_price": e2_floor_price,
                "hard_sl_pct": pos_hard_sl_pct,
                "trailing_stop_pct": pos_trail_pct if pos_trail_on else None,
                "trailing_stop_price": round(trail_price, 10) if trail_price else None,
                "last_price": float(live_price),
                "pnl_pct": round(pnl_pct, 3),
                "last_check_at": _utcnow().isoformat() + "Z",
            })

            await refresh_symbol_filters(acc.mode)
            filters = get_symbol_filters(pos.symbol, acc.mode) or {}
            lot = filters.get("lot_size")
            min_not = filters.get("min_notional")

            # 1) فحص أهداف جني الأرباح الجزئي (حسب الاستراتيجية)
            triggered_tp = None
            for lvl in pos_tp_levels:
                pp = float(lvl.get("profit_pct") or 0.0)
                cp = float(lvl.get("close_pct") or 0.0)
                if pp <= 0 or cp <= 0:
                    continue
                if any(abs(h - pp) < 1e-6 for h in tp_hits):
                    continue
                if pnl_pct >= pp:
                    raw_sell = min(cur_qty, initial_qty * (cp / 100.0))
                    sell_qty = round_qty_to_step(raw_sell, lot) if lot else raw_sell
                    rem_after = cur_qty - sell_qty
                    # لو الباقي غبار أقل من minQty نبيع المتبقي كله بنظافة
                    if rem_after > 0 and lot and not qty_min_valid(rem_after, lot):
                        sell_qty = round_qty_to_step(cur_qty, lot)
                    if sell_qty > 0 and (not lot or qty_min_valid(sell_qty, lot)):
                        if not min_not or notional_valid(sell_qty * float(live_price), min_not):
                            triggered_tp = (pp, cp, sell_qty)
                    break

            if triggered_tp is not None:
                pp, cp, sell_qty = triggered_tp
                tp_hits.append(pp)
                rs["tp_hits"] = tp_hits
                if pos_be_enabled:
                    rs["be_locked"] = True
                    rs["be_stop_price"] = round(avg_price * (1.0 + pos_be_offset / 100.0), 10)
                async with maker() as session:
                    p_db = await session.get(ExecPosition, int(pos.id))
                    if p_db is not None:
                        p_db.risk_state = rs
                        await session.commit()
                try:
                    order = await self.submit_order(acc, {
                        "source": "tp_partial", "signal_id": None,
                        "strategy_key": pos_sk, "strategy_name": pos_sn,
                        "signal_payload": {"tp_profit_pct": pp, "tp_close_pct": cp,
                                           "strategy_key": pos_sk, "position_id": int(pos.id),
                                           "entry_price": avg_price, "live_price": float(live_price)},
                        "symbol": pos.symbol, "side": "SELL", "type": "MARKET",
                        "price": None, "quote_amount": sell_qty * float(live_price),
                        "quantity": sell_qty, "closing": True,
                        "position_id": int(pos.id),
                    })
                    if str(getattr(order, "status", "")) not in ("submitted", "partially_filled", "filled"):
                        _err_msg = str(getattr(order, "error_message", "") or "").upper()
                        # ✅ TP-NOTIONAL-NOSPAM1: لو رُفض الجني الجزئي الصغير (مثل 5%) بسبب حد NOTIONAL في البورصة،
                        # لا نعيد إرساله في حلقة لا نهائية كل 6 ثوانٍ — نُبقي قفل التعادل BE مفعّلاً ونُبقي كامل الكمية لركوب الموجة!
                        if cp < 99.9 and ("NOTIONAL" in _err_msg or "MIN_NOTIONAL" in _err_msg):
                            logger.warning(
                                "TP جزئي +%s%% (%s%%) على %s (%s) أقل من حد NOTIONAL للبورصة — تخطّي الجني الصغير مع إبقاء قفل التعادل BE وركوب الموجة بكامل الكمية",
                                pp, cp, pos.symbol, pos_sk,
                            )
                            continue
                        tp_hits = [h for h in tp_hits if abs(h - pp) >= 1e-6]
                        rs["tp_hits"] = tp_hits
                        async with maker() as session:
                            p_db = await session.get(ExecPosition, int(pos.id))
                            if p_db is not None:
                                p_db.risk_state = rs
                                await session.commit()
                        logger.warning("TP جزئي +%s%% لم يُنفذ على %s (%s) (status=%s) — أُعيد فتحه للمحاولة التالية", pp, pos.symbol, pos_sk, order.status)
                        continue
                    logger.info(
                        "🎯 TP جزئي +%s%% (%s%%) [%s]: %s qty=%s @ %.6g → أمر %s (%s)",
                        pp, cp, pos_sk, pos.symbol, sell_qty, live_price, order.id, order.status,
                    )
                    await notify(
                        "exec", "tp_partial_triggered", "info",
                        f"🎯 جني ربح جزئي TP +{pp:g}% ({cp:g}%) [{pos_sn}]: {pos.symbol}",
                        f"السعر {live_price:.6g} (+{pnl_pct:.2f}%) · بيع {sell_qty} · الأمر #{order.id} ({order.status})",
                        {"position_id": int(pos.id), "order_id": int(order.id),
                         "strategy_key": pos_sk, "symbol": pos.symbol, "profit_pct": pp, "close_pct": cp},
                    )
                except Exception:  # noqa: BLE001
                    tp_hits = [h for h in tp_hits if abs(h - pp) >= 1e-6]
                    rs["tp_hits"] = tp_hits
                    async with maker() as session:
                        p_db = await session.get(ExecPosition, int(pos.id))
                        if p_db is not None:
                            p_db.risk_state = rs
                            await session.commit()
                    logger.exception("TP جزئي فشل على %s (%s) (تم التراجع لإعادة المحاولة)", pos.symbol, pos_sk)
                continue

            # 1ب) ✅ MULTI-STRATEGY-V1 + TITAN-OMEGA_4: قاع الربح E2 (+9%) + قفل التعادل BE + وقف الخسارة الثابت + قص الزومبي E1 (24h)
            _protective_exit = None
            if (
                pos_e2_on
                and e2_armed_prior
                and e2_floor_price_check is not None
                and float(live_price) <= e2_floor_price_check
                and not rs.get("e2_floor_triggered_at")
            ):
                _protective_exit = (
                    "e2_profit_floor",
                    f"قاع الربح E2 (+{_e2_eff_lock_pct:g}% بعد +{_e2_eff_arm_pct:g}%) [{pos_sn}]",
                    e2_floor_price_check,
                    "e2_floor_triggered_at",
                )
            elif be_locked and be_stop_price is not None and float(live_price) <= be_stop_price and not rs.get("be_triggered_at"):
                _protective_exit = ("be_stop", f"تأمين التعادل BE ({pos_be_offset:+g}%) [{pos_sn}]", be_stop_price, "be_triggered_at")
            elif (
                pos_hard_sl_pct is not None
                and float(pos_hard_sl_pct) > 0
                and not be_locked
                and pnl_pct <= -float(pos_hard_sl_pct)
                and not rs.get("hard_sl_triggered_at")
            ):
                _protective_exit = (
                    "hard_stop_loss",
                    f"وقف خسارة ثابت (-{float(pos_hard_sl_pct):g}%) [{pos_sn}]",
                    avg_price * (1.0 - float(pos_hard_sl_pct) / 100.0),
                    "hard_sl_triggered_at",
                )
            elif (
                pos_e1_on
                and _elapsed_h >= pos_e1_min_h
                and _peak_mfe_pct < pos_e1_max_mfe
                and pnl_pct <= pos_e1_max_pnl
                and not rs.get("e1_zombie_triggered_at")
            ):
                _protective_exit = (
                    "e1_zombie_exit",
                    f"قص صفقة خاملة E1 ({pos_e1_min_h:g}س · MFE<{pos_e1_max_mfe:g}%) [{pos_sn}]",
                    float(live_price),
                    "e1_zombie_triggered_at",
                )
            elif (
                pos_csl_on
                and not be_locked
                and _entry_btc_r4 is not None
                and _entry_btc_r4 > pos_csl_btc4h_min
                and _peak_mfe_pct < (pos_csl_max_mfe - 1e-6)
                and pnl_pct <= pos_csl_max_pnl
                and not rs.get("csl_btc_triggered_at")
            ):
                _protective_exit = (
                    "csl_btc_exit",
                    f"وقف خسارة مشروط CSL_BTC05_50 (BTC4h={_entry_btc_r4:+.2f}% · PnL<={pos_csl_max_pnl:g}%) [{pos_sn}]",
                    float(live_price),
                    "csl_btc_triggered_at",
                )

            if _protective_exit is not None:
                _src_kind, _lbl_ar, _ref_px, _flag_key = _protective_exit
                sell_qty = round_qty_to_step(cur_qty, lot) if lot else cur_qty
                if sell_qty > 0 and (not lot or qty_min_valid(sell_qty, lot)):
                    rs[_flag_key] = _utcnow().isoformat() + "Z"
                    async with maker() as session:
                        p_db = await session.get(ExecPosition, int(pos.id))
                        if p_db is not None:
                            p_db.risk_state = rs
                            await session.commit()
                    try:
                        order = await self.submit_order(acc, {
                            "source": _src_kind, "signal_id": None,
                            "strategy_key": pos_sk, "strategy_name": pos_sn,
                            "signal_payload": {"strategy_key": pos_sk, "position_id": int(pos.id),
                                               "ref_price": _ref_px, "live_price": float(live_price)},
                            "symbol": pos.symbol, "side": "SELL", "type": "MARKET",
                            "price": None, "quote_amount": sell_qty * float(live_price),
                            "quantity": sell_qty, "closing": True,
                            "position_id": int(pos.id),
                        })
                        logger.info("🛡️ %s: %s @ %.6g → أمر %s (%s)", _lbl_ar, pos.symbol, live_price, order.id, order.status)
                        if _src_kind in ("e1_zombie_exit", "csl_btc_exit") and pos_post_exit_cd_h > 0.0:
                            try:
                                from app.services.indicators.omega4_guards import arm_live_omega4_post_exit_cd
                                arm_live_omega4_post_exit_cd(
                                    pos.symbol, pos_sk, hours=pos_post_exit_cd_h,
                                    reason=f"POST_EXIT_{_src_kind.upper()}",
                                )
                            except Exception:
                                logger.debug("post-exit CD arm skipped", exc_info=True)
                        if _src_kind == "hard_stop_loss" and bool(rp.get("fast_sl_cd_enabled", False)):
                            try:
                                from app.services.indicators.omega4_guards import record_live_scalp_sl_exit
                                record_live_scalp_sl_exit(
                                    pos.symbol, pos_sk,
                                    duration_minutes=_elapsed_h * 60.0,
                                    max_minutes=float(rp.get("fast_sl_max_minutes", 60.0) or 60.0),
                                    cd_hours=float(rp.get("fast_sl_cd_hours", 4.0) or 4.0),
                                )
                            except Exception:
                                logger.debug("fast-SL CD record skipped", exc_info=True)
                        await notify(
                            "exec", _src_kind, "warn",
                            f"🛡️ إغلاق {_lbl_ar}: {pos.symbol}",
                            f"البيع @ {live_price:.6g} ({pnl_pct:+.2f}%) · الأمر #{order.id}",
                            {"position_id": int(pos.id), "order_id": int(order.id), "strategy_key": pos_sk, "symbol": pos.symbol},
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("فشل إغلاق %s على %s (%s)", _src_kind, pos.symbol, pos_sk)
                    continue

            # 2) فحص وقف التريلينق ستوب (حسب الاستراتيجية: 10% لـ RM1 و 9% للأبطال)
            if trail_price is not None and float(live_price) <= trail_price:
                # حارس منع تكرار المحاولة لصفقة يتيمة (-2010) أو صفقة أُطلق لها تريلينق بالفعل
                if rs.get("trailing_insufficient_balance") or rs.get("trailing_triggered_at"):
                    continue
                sell_qty = round_qty_to_step(cur_qty, lot) if lot else cur_qty
                if sell_qty > 0 and (not lot or qty_min_valid(sell_qty, lot)):
                    rs["trailing_triggered_at"] = _utcnow().isoformat() + "Z"
                    async with maker() as session:
                        p_db = await session.get(ExecPosition, int(pos.id))
                        if p_db is not None:
                            p_db.risk_state = rs
                            await session.commit()
                    try:
                        order = await self.submit_order(acc, {
                            "source": "trailing_stop", "signal_id": None,
                            "strategy_key": pos_sk, "strategy_name": pos_sn,
                            "signal_payload": {"trailing_stop_pct": pos_trail_pct,
                                               "strategy_key": pos_sk, "position_id": int(pos.id),
                                               "peak_price": peak_price,
                                               "trailing_stop_price": trail_price,
                                               "live_price": float(live_price)},
                            "symbol": pos.symbol, "side": "SELL", "type": "MARKET",
                            "price": None, "quote_amount": sell_qty * float(live_price),
                            "quantity": sell_qty, "closing": True,
                            "position_id": int(pos.id),
                        })
                        if str(getattr(order, "status", "")) == "rejected" and str(getattr(order, "error_code", "")) == "-2010":
                            rs["trailing_insufficient_balance"] = True
                            async with maker() as session:
                                p_db = await session.get(ExecPosition, int(pos.id))
                                if p_db is not None:
                                    p_db.risk_state = rs
                                    await session.commit()
                            continue
                        logger.info(
                            "🛑 تريلينق ستوب (-%s%% من %.6g) [%s]: %s @ %.6g → أمر %s (%s)",
                            pos_trail_pct, peak_price, pos_sk, pos.symbol, live_price, order.id, order.status,
                        )
                        await notify(
                            "exec", "trailing_stop_triggered", "warn",
                            f"🛑 إغلاق تريلينق ستوب (-{pos_trail_pct:g}%) [{pos_sn}]: {pos.symbol}",
                            f"القمة {peak_price:.6g} · حد الوقف {trail_price:.6g} · البيع @ {live_price:.6g} · الأمر #{order.id}",
                            {"position_id": int(pos.id), "order_id": int(order.id),
                             "strategy_key": pos_sk, "symbol": pos.symbol, "peak_price": peak_price,
                             "trailing_stop_price": trail_price},
                        )
                        # تفعيل قفل استرداد التريلينق في الرادار (شمعتان خضراوان فوق خط التريلينق)
                        try:
                            from app.models.radar_models import RadarCoinState
                            async with maker() as session:
                                rcs = await session.get(RadarCoinState, pos.symbol)
                                if rcs is not None:
                                    _exit_now_ms = int(time.time() * 1000)
                                    rcs.trailing_reclaim_state = {
                                        "active": True, "locked": True,
                                        "ref_price": float(trail_price),
                                        "consec_green": 0,
                                        "ll_level_at_lock": (
                                            ((rcs.gates_detail or {}).get("gate1_ll") or {}).get("ll_level")
                                        ),
                                        "zz_pivot_confirm_ms_at_lock": (
                                            ((rcs.gates_detail or {}).get("gate1_ll") or {}).get("last_zz_pivot_confirm_ms")
                                        ),
                                        "locked_at_ms": _exit_now_ms,
                                        "last_exit_at": _exit_now_ms,
                                    }
                                    await session.commit()
                        except Exception:  # noqa: BLE001
                            logger.debug("تعذر تحديث قفل التريلينق في الرادار لـ %s", pos.symbol)
                    except Exception:  # noqa: BLE001
                        logger.exception("تريلينق ستوب فشل على %s", pos.symbol)
                    continue

            # حفظ تحديث القمة وحد التريلينق الحية في risk_state
            async with maker() as session:
                p_db = await session.get(ExecPosition, int(pos.id))
                if p_db is not None:
                    p_db.risk_state = rs
                    await session.commit()

    # ------------------------------------------------------------------
    # الإعدادات + الحالة
    # ------------------------------------------------------------------
    async def get_settings(self) -> ExecSettings:
        from app.services.r70_db import ensure_radar_schema_once
        await ensure_radar_schema_once()
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(ExecSettings, 1)
            if row is None:
                row = ExecSettings(id=1)
                session.add(row)
                await session.commit()
            return row

    async def update_settings(self, **changes) -> ExecSettings:
        allowed = {
            "engine_enabled", "execution_mode", "daily_loss_limit_pct",
            "max_open_positions", "max_quote_per_order", "quote_asset",
            "duplicate_protection", "track_interval_seconds",
            # ✅ R70FIX8 — سقف المراكز لكل رمز (واجهة → PUT /exec/risk)
            "max_positions_per_symbol",
            # ✅ RM1-EXEC-TP-TRAIL1 — إعدادات جني الأرباح الجزئي والتريلينق المرنة
            "tp_trailing_enabled", "partial_tp_levels",
            "trailing_stop_enabled", "trailing_stop_pct",
        }
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(ExecSettings, 1)
            if row is None:
                row = ExecSettings(id=1)
                session.add(row)
            for k, v in changes.items():
                if k in allowed and v is not None:
                    setattr(row, k, v)
            await session.commit()
        return await self.get_settings()

    def health(self) -> Dict[str, Any]:
        now = _utcnow()
        return {
            "running": bool(self._thread is not None and self._thread.is_alive()),
            "uptime_seconds": int((now - (self.started_at or now)).total_seconds()),
            "watchdog": {
                "alive": True, "revives": self.revives,
                "last_beat_at": (
                    datetime.fromtimestamp(self.last_beat, tz=timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ") if self.last_beat else None
                ),
            },
            "last_binance_call": self.last_binance_call,
            "last_binance_latency_ms": self.last_binance_latency_ms,
            "version": VERSION,
        }


def _map_status(binance_status: str, executed: float, total: float) -> str:
    """ترجمة حالة بايننس إلى حالاتنا (لا تقفز — §13.4)."""
    s = (binance_status or "").upper()
    if s == "FILLED":
        return "filled"
    if s in ("NEW",):
        return "submitted"
    if s == "PARTIALLY_FILLED":
        return "partially_filled"
    if s == "CANCELED":
        return "canceled"
    if s in ("REJECTED", "EXPIRED"):
        return "rejected"
    if executed > 0:
        return "partially_filled"
    return "submitted"


#: المثال الوحيد لمحرك التنفيذ
exec_engine = ExecSupervisor()
