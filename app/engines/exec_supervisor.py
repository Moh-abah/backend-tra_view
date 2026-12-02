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
    """معرّف فريد من عندنا — idempotency (قاعدة عدم التكرار §12.5)."""
    return f"r70-{symbol[:10]}-{side[:1]}-{uuid.uuid4().hex[:16]}"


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
    # 5ب) ✅ R70FIX8 — سقف المراكز **لكل رمز واحد**: مركز واحد لكل عملة
    # افتراضياً (أمر المالك) — إشارة ثانية على نفس العملة لا تفتح مركزاً
    # جديداً ما دام المركز الأول مفتوحاً. قابل للتحكم من الواجهة
    # (max_positions_per_symbol في PUT /exec/risk — الافتراضي 1).
    # معفي عنه أمر الإغلاق (تصريب موجود لا يفتح مركزاً جديداً).
    if closing:
        add("max_positions_per_symbol", True,
            reason="وضع الإغلاق — تصريب موجود لا يفتح مركزاً")
    else:
        try:
            mps = int(getattr(settings, "max_positions_per_symbol", 1) or 1)
        except (TypeError, ValueError):
            mps = 1
        maker = r70_session_maker()
        async with maker() as session:
            sym_positions = (await session.execute(
                select(func.count(ExecPosition.id)).where(
                    ExecPosition.account_id == int(account.id),
                    ExecPosition.symbol == str(order["symbol"]),
                    ExecPosition.status == "open",
                )
            )).scalar() or 0
        add("max_positions_per_symbol", sym_positions < mps,
            limit=mps, actual=int(sym_positions),
            reason=f"مراكز {order['symbol']} المفتوحة على السقف لكل رمز "
                   f"({mps}) — لا دخول ثانٍ بنفس العملة"
            if sym_positions >= mps else "")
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
        # ✅ R70FIX1 — محرك واحد فقط عبر كل العمال؛ الآخر API فقط (لا ازدواج أوامر)
        if not self._boot_guard.try_acquire():
            logger.info(
                "⚡ R70 محرك التنفيذ يعمل في عامل آخر — هذا العامل API فقط (لا ازدواج)"
            )
            return True
        self._stop_flag.clear()
        self.running = True
        if self.started_at is None:
            self.started_at = _utcnow()
        self._thread = threading.Thread(
            target=self._run_thread, name="r70-exec-supervisor", daemon=True
        )
        self._thread.start()
        logger.info("⚡ R70 محرك التنفيذ أقلع (خيط مشرف)")
        return True

    def stop(self) -> bool:
        self.running = False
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
        """تسجيل كل تعبئة جديدة للأمر + تحديث المركز (§14.3)."""
        maker = r70_session_maker()
        async with maker() as session:
            order = await session.get(ExecOrder, int(order_id))
            if order is None:
                return
            account = await session.get(TradingAccount, int(order.account_id))
        if account is None:
            return
        client = self.client_for(account)
        try:
            trades = await self._timed_call(
                client.get_my_trades, order.symbol, limit=100
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("myTrades %s: %s", order.symbol, exc)
            return
        known: set = set()
        maker = r70_session_maker()
        async with maker() as session:
            known_rows = (await session.execute(
                select(ExecTrade.binance_trade_id).where(
                    ExecTrade.account_id == int(order.account_id)
                )
            )).scalars().all()
            known = {int(t) for t in known_rows if t is not None}
        for t in trades:
            tid = int(t.get("id") or 0)
            if not tid or tid in known:
                continue
            if int(t.get("orderId") or 0) and order.binance_order_id and \
                    int(t.get("orderId")) != int(order.binance_order_id):
                continue
            await self._record_trade({
                "account_id": int(order.account_id),
                "mode": order.mode,
                "binance_trade_id": tid,
                "order_id": int(order.id),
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
            # المركز: UNIQUE(account_id, symbol) للمفتوحة (§13.5)
            position = (await session.execute(
                select(ExecPosition).where(
                    ExecPosition.account_id == t["account_id"],
                    ExecPosition.symbol == t["symbol"],
                    ExecPosition.status == "open",
                )
            )).scalar_one_or_none()
            if t["side"] == "BUY":
                if position is None:
                    position = ExecPosition(
                        account_id=t["account_id"], mode=t["mode"],
                        symbol=t["symbol"], status="open",
                        qty=t["qty"], avg_price=t["price"],
                        opened_at=_utcnow(),
                    )
                    session.add(position)
                    await session.flush()
                    await _event(session, "position_opened",
                                 account_id=t["account_id"],
                                 payload={"symbol": t["symbol"]})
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
                                 payload={"symbol": t["symbol"], "pnl": pnl})
            session.add(ExecTrade(
                account_id=t["account_id"], mode=t["mode"],
                binance_trade_id=t["binance_trade_id"],
                order_id=t.get("order_id"), position_id=position.id if position else None,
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
            if prior is not None and prior.status == "blocked":
                prior.mode = account.mode
                prior.source = order_spec.get("source", "manual")
                prior.signal_payload = order_spec.get("signal_payload")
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
                    signal_payload=order_spec.get("signal_payload"),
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
            # ✅ R70FIX9 — اللقطة المجمّدة لبابة قِدَم الإشارة
            # (signal_candle_time + timeframe — البابة signal_freshness)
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
        for signal in live_signals:
            sig_id = str(int(signal.id))
            if sig_id in executed_signals:
                continue
            # ✅ R70FIX9 — حارس قِدَم الإشارة قبل أي أمر (نافذة الشمعة
            # التالية فقط): المتقادمة (تأخر شمعتين+) تُرفض برسّ مسجّل
            # في exec_events ولا يُنشأ لها أمر أصلاً. الرفض يُدوَّن مرة
            # واحدة لكل إشارة (طالما المحرك حي) — والمنفّذ لا يلمس
            # radar_* كتابةً قط (C16): التدوين في exec_events وحده.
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
                        "auto-exec: إشارة %s (%s) مرفوضة — عمر شمعتها %s شمعة "
                        "(بفريم %s) والحد %d شمعة: لا تنفيذ ولا إعادة نظر",
                        sig_id, signal.symbol, sig_age, signal.timeframe,
                        SIGNAL_MAX_CANDLE_LAG)
                continue
            for account in accounts:
                allow = account.symbol_allowlist or []
                block = account.symbol_blocklist or []
                if allow and signal.symbol not in allow:
                    continue
                if signal.symbol in block:
                    continue
                side = "BUY" if (signal.type or "entry").lower() in ("entry", "long", "buy") else "SELL"
                try:
                    order = await self.submit_order(account, {
                        "source": "signal", "signal_id": sig_id,
                        "signal_payload": {
                            "symbol": signal.symbol, "strategy": signal.strategy,
                            "timeframe": signal.timeframe, "type": signal.type,
                            "price": signal.price,
                            "signal_candle_time": int(signal.signal_candle_time),
                            "state": signal.state,
                        },
                        "symbol": signal.symbol, "side": side,
                        "type": "MARKET",
                        "quote_amount": float(settings.max_quote_per_order),
                    })
                    logger.info("auto-exec: إشارة %s → أمر %s (%s)",
                                sig_id, order.id, order.status)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("auto-exec signal %s: %s", sig_id, exc)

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
    # الإعدادات + الحالة
    # ------------------------------------------------------------------
    async def get_settings(self) -> ExecSettings:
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
