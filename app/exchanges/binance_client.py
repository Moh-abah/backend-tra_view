# app/exchanges/binance_client.py
"""✅ R70 §12.5 — وحدة اتصال بايننس الموقَّعة لمحرك التنفيذ.
✅ R70FIX4 — إصلاح جذري ثلاثي:
  1) التوقيع: HMAC-SHA256 على **سلسلة الاستعلام كما تُرسَل حرفياً** (كان
     الكود يوقّع sorted() بينما يرسل httpx بترتيب الإدراج — سلسلتان
     مختلفتان = -1022/-2015 «Signature not valid» مضمون دائماً).
  2) عميل httpx **لكل حلقة أحداث**: العميل الواحد كان يُنشأ في حلقة طلبات
     uvicorn ثم يُستخدم من حلقة خيط المحرك المستقلة (أو العكس) فينفجر
     بـ «Event/SSL bound to a different event loop» ويتعثر تنفيذ الأوامر
     (SELL/LIMIT/status/cancel). الآن كل حلقة (طلب API · خيط المشرف ·
     حلقات الصحّة) تملك عميلها المخزّن بمرجع ضعيف يموت مع حلقته — نفس
     فلسفة r70_session_maker.
  3) مزامنة زمن السيرفر (توصية بايننس): /api/v3/time عند أول نداء موقَّع
     لكل عميل وكل 30 دقيقة + إعادة واحدة عند -1021.

القواعد الملزمة (حرفياً من الوثيقة):
  * مفتاح الجلسة حسب وضع الحساب (C13): testnet → testnet.binance.vision ·
    live → api.binance.com — لا عنوان واحد عالمياً؛ العنوان خاصية الحساب.
  * الانضباط الشبكي: احترام أوزان بايننس (X-MBX-USED-WEIGHT-1M) —
    عند 429/418: backoff كامل ثم استئناف. httpx.Timeout صريح لكل نداء.
  * الأمان (C14): المفاتيح تُقرأ لحظة النداء فقط — لا logger يطبع الطلب
    الموقَّع أو ترويساته؛ الأخطاء تحمل رمز بايننس لا السرّ.
  * إعادة المحاولة: للأخطاء الشبكية/5xx فقط — لا إعادة إيداع أمر تلقائياً:
    كل أمر يحمل client_order_id فريداً (idempotency) وعند الشك يُستعلم عن
    المصير قبل أي إعادة (قاعدة عدم التكرار — تفرضها بنية exec_supervisor).
  * أرقام الأوامر: تُنسَّق كسلسلة عشرية صريحة (لا ترميز علمي أبداً —
    بايننس يرفض quantity=1e-05) عبر _fmt_num.

العناوين المستخدمة هذه الجولة (سبوت فقط):
  GET /api/v3/account · POST /api/v3/order · GET /api/v3/order ·
  DELETE /api/v3/order · GET /api/v3/openOrders · GET /api/v3/myTrades ·
  GET /api/v3/exchangeInfo (فلاتر LOT_SIZE/NOTIONAL — من عنوان وضع الحساب).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import math
import threading
import time
import urllib.parse
import weakref
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

BASE_URLS = {
    "testnet": "https://testnet.binance.vision",
    "live": "https://api.binance.com",
}

RECV_WINDOW_MS = 5000
_TIME_TIMEOUT = httpx.Timeout(10.0)
_TIMEOUT = httpx.Timeout(20.0)

# مزامنة زمن السيرفر: عند أول نداء موقَّع ثم كل 30 دقيقة (توصية بايننس)
_TIME_SYNC_INTERVAL = 1800.0


class BinanceAPIError(Exception):
    """خطأ بايننس المنبعي — يحمل الرمز والرسالة بلا أي سرّ (C14)."""

    def __init__(self, status_code: int, code: int, msg: str):
        self.status_code = status_code
        self.code = code
        self.msg = msg
        super().__init__(f"binance[{status_code}] code={code}: {msg}")


def _fmt_num(v: Any) -> str:
    """تنسيق رقم أمر بايننس — عشري صريح، لا ترميز علمي أبداً (يرفض 1e-05)."""
    if isinstance(v, str):
        return v
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    x = float(v)
    if not math.isfinite(x):
        raise ValueError(f"قيمة رقمية غير صالحة لأمر بايننس: {v!r}")
    s = f"{x:.10f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


class BinanceClient:
    """عميل سبوت موقَّع لبايننس — عنوانه خاصية وضع الحساب (C13).

    التوقيع (R70FIX4): السلسلة الموقَّعة == السلسلة المرسَلة حرفياً.
    حلقات الأحداث (R70FIX4): عميل httpx لكل حلقة — لا تلوث عابر للحلقات.
    """

    def __init__(self, api_key: str, api_secret: str, mode: str = "testnet"):
        if mode not in BASE_URLS:
            raise ValueError(f"mode must be testnet|live — got {mode!r}")
        self.api_key = api_key
        self.api_secret = api_secret
        self.mode = mode
        self.base_url = BASE_URLS[mode]
        # عميل لكل حلقة أحداث (uvicorn request loop ≠ supervisor thread loop)
        self._by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = (
            weakref.WeakKeyDictionary()
        )
        self._thread_lock = threading.Lock()
        self.used_weight = 0
        self._throttled_until = 0.0
        # مزامنة زمن السيرفر (توصية بايننس الرسمية) — حالة مشتركة بلا قفل
        # (قراءة/كتابة int/float ذرّية تحت GIL؛ الأسوأ قراءة قديمة لحظة)
        self._time_offset_ms = 0
        self._time_synced_monotonic: Optional[float] = None

    # ------------------------------------------------------------------
    # عميل httpx لكل حلقة أحداث — قلب إصلاح R70FIX4 (2)
    # ------------------------------------------------------------------
    async def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        c = self._by_loop.get(loop)
        if c is not None and not c.is_closed:
            return c
        with self._thread_lock:
            c = self._by_loop.get(loop)
            if c is None or c.is_closed:
                c = httpx.AsyncClient(timeout=_TIMEOUT)
                self._by_loop[loop] = c
        return c

    async def close(self) -> None:
        """يغلق عميل حلقة الاستدعاء الحالية؛ عملاء الحلقات الأخرى تُغلق
        تلقائياً مع موت حلقاتها (مراجع ضعيفة + GC) — لا محاولة إغلاق
        عميل حلقة أخرى من حلقتنا أبداً (سبب انفجار SSL قديماً)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # noqa: BLE001 — بلا حلقة: لا شيء نغلقه
            return
        with self._thread_lock:
            c = self._by_loop.pop(loop, None)
        if c is not None:
            try:
                await c.aclose()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # زمن السيرفر — offset = serverTime - local (يُصحَّح في timestamp)
    # ------------------------------------------------------------------
    def _now_ms(self) -> int:
        return int(time.time() * 1000) + int(self._time_offset_ms)

    async def sync_time(self) -> int:
        """مزامنة مع /api/v3/time — تعيد إزاحة الانحراف بالمللي ثانية."""
        client = await self._get_client()
        resp = await client.get(f"{self.base_url}/api/v3/time",
                                timeout=_TIME_TIMEOUT)
        resp.raise_for_status()
        server = int(resp.json().get("serverTime") or 0)
        if server:
            self._time_offset_ms = server - int(time.time() * 1000)
            self._time_synced_monotonic = time.monotonic()
        return self._time_offset_ms

    async def _ensure_time_sync(self) -> None:
        """زامن عند أول نداء موقَّع ثم كل _TIME_SYNC_INTERVAL (بلا رفع أبداً)."""
        try:
            last = self._time_synced_monotonic
            if last is None or (time.monotonic() - last) > _TIME_SYNC_INTERVAL:
                await self.sync_time()
        except Exception:  # noqa: BLE001 — الوقت المحلي يظل المردّ
            self._time_synced_monotonic = time.monotonic()

    # ------------------------------------------------------------------
    # التوقيع — R70FIX4 (1): التوقيع على السلسلة المرسَلة نفسها حرفياً
    # ------------------------------------------------------------------
    def _signed_query(self, params: Dict[str, Any]) -> str:
        """يبني سلسلة الاستعلام النهائية مع signature بحيث أن:

            السلسلة الموقَّعة (قبل &signature=) == السلسلة المرسَلة حرفياً

        الترتيب ترتيب الإدراج (لا فرز) · الترميز urllib quote · الأرقام
        عشرية صريحة عبر _fmt_num · timestamp بعد مزامنة زمن السيرفر.
        """
        p: Dict[str, str] = {}
        for k, v in (params or {}).items():
            p[str(k)] = v if isinstance(v, str) else _fmt_num(v)
        p["timestamp"] = str(self._now_ms())
        p["recvWindow"] = str(RECV_WINDOW_MS)
        query = urllib.parse.urlencode(p, quote_via=urllib.parse.quote)
        signature = hmac.new(
            self.api_secret.encode("utf-8"), query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"{query}&signature={signature}"

    async def _request(
        self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
        signed: bool = False, _retries: int = 0,
    ) -> Any:
        client = await self._get_client()
        # بوابة backoff (429/418 — توقف كامل للعميل ثم استئناف)
        now = time.monotonic()
        if now < self._throttled_until:
            await asyncio.sleep(self._throttled_until - now)
        headers = {"X-MBX-APIKEY": self.api_key}
        url = f"{self.base_url}{path}"
        if signed:
            await self._ensure_time_sync()
            query = self._signed_query(params or {})
            # السلسلة جاهزة داخل العنوان — لا يعيد httpx ترتيبها أو ترميزها
            resp = await client.request(
                method, f"{url}?{query}", headers=headers
            )
        else:
            resp = await client.request(
                method, url, params=params, headers=headers
            )
        used = resp.headers.get("X-MBX-USED-WEIGHT-1M")
        if used and used.isdigit():
            self.used_weight = int(used)
        if resp.status_code in (418, 429) and _retries < 1:
            self._throttled_until = time.monotonic() + 60.0
            logger.warning(
                "binance client (%s): %d — backoff 60s",
                self.mode, resp.status_code,
            )
            return await self._request(method, path, params, signed,
                                       _retries + 1)
        if resp.status_code >= 400:
            code, msg = -1, resp.text[:300]
            try:
                body = resp.json()
                code = int(body.get("code", -1))
                msg = str(body.get("msg", msg))
            except Exception:  # noqa: BLE001
                pass
            # -1021 خارج recvWindow: مزامنة فورية ثم إعادة واحدة فقط
            if signed and code == -1021 and _retries < 2:
                logger.warning(
                    "binance (%s): -1021 خارج recvWindow — مزامنة زمن ثم إعادة",
                    self.mode,
                )
                try:
                    await self.sync_time()
                except Exception:  # noqa: BLE001
                    pass
                return await self._request(method, path, params, signed,
                                           _retries + 1)
            raise BinanceAPIError(resp.status_code, code, msg)
        if resp.status_code == 204 or not resp.content:
            return {}
        return resp.json()

    # ------------------------------------------------------------------
    # نقاط السبوت المستخدمة (§12.5)
    # ------------------------------------------------------------------
    async def get_account(self) -> Dict[str, Any]:
        """GET /api/v3/account — أرصدة وصلاحيات (فحص الاتصال أيضاً)."""
        return await self._request("GET", "/api/v3/account", signed=True)

    async def get_balances(self) -> List[Dict[str, Any]]:
        acc = await self.get_account()
        return [
            {"asset": b["asset"], "free": float(b["free"]), "locked": float(b["locked"])}
            for b in acc.get("balances", [])
            if float(b.get("free", 0)) > 0 or float(b.get("locked", 0)) > 0
        ]

    async def place_order(
        self, symbol: str, side: str, order_type: str,
        quantity: Optional[float] = None,
        quote_order_qty: Optional[float] = None,
        price: Optional[float] = None,
        client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """POST /api/v3/order — إيداع أمر (idempotency عبر client_order_id)."""
        params: Dict[str, Any] = {
            "symbol": symbol.upper(), "side": side.upper(),
            "type": order_type.upper(),
        }
        if quantity is not None:
            params["quantity"] = _fmt_num(quantity)
        if quote_order_qty is not None:
            params["quoteOrderQty"] = _fmt_num(quote_order_qty)
        if price is not None:
            params["price"] = _fmt_num(price)
            params["timeInForce"] = "GTC"
        if client_order_id:
            params["newClientOrderId"] = client_order_id
        return await self._request("POST", "/api/v3/order", params, signed=True)

    async def get_order(self, symbol: str, orig_client_order_id: Optional[str] = None,
                        order_id: Optional[int] = None) -> Dict[str, Any]:
        """GET /api/v3/order — استعلام المصير بمعرّفنا (قاعدة عدم التكرار)."""
        params: Dict[str, Any] = {"symbol": symbol.upper()}
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if order_id:
            params["orderId"] = int(order_id)
        return await self._request("GET", "/api/v3/order", params, signed=True)

    async def cancel_order(self, symbol: str, orig_client_order_id: Optional[str] = None,
                           order_id: Optional[int] = None) -> Dict[str, Any]:
        """DELETE /api/v3/order — إلغاء أمر قائم."""
        params: Dict[str, Any] = {"symbol": symbol.upper()}
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if order_id:
            params["orderId"] = int(order_id)
        return await self._request("DELETE", "/api/v3/order", params, signed=True)

    async def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol.upper()
        return await self._request("GET", "/api/v3/openOrders", params, signed=True)

    async def get_my_trades(self, symbol: str, limit: int = 100) -> List[Dict[str, Any]]:
        return await self._request(
            "GET", "/api/v3/myTrades",
            {"symbol": symbol.upper(), "limit": max(1, min(int(limit), 1000))},
            signed=True,
        )

    async def get_ticker_price(self, symbol: str) -> float:
        """GET /api/v3/ticker/price — السعر الراهن (عام غير موقَّع).

        R70FIX5 — يستخدمه إغلاق الأصل/المركز لتقدير القيمة المقتبسة
        قبل بيع MARKET (بوابة min_notional تحتاج قيمة تقديرية).
        """
        return float((await self._request(
            "GET", "/api/v3/ticker/price",
            {"symbol": symbol.upper()},
        )).get("price") or 0.0)

    async def cancel_all_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """DELETE /api/v3/openOrders — إلغاء كل الأوامر القائمة (رمزاً أو الكل).

        R70FIX5 — تحكم كامل بالحساب: إلغاء جماعي لأوامر البورصة القائمة
        (بما فيها الأوامر الموضوعة خارج النظام). بايننس يعيد قائمة الأوامر الملغاة.
        """
        params: Dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol.upper()
        data = await self._request("DELETE", "/api/v3/openOrders", params, signed=True)
        return data if isinstance(data, list) else []

    async def get_exchange_symbol(self, symbol: str) -> Optional[Dict[str, Any]]:
        """تفاصيل رمز من exchangeInfo (عنوان وضع الحساب) أو None إن لم يوجد."""
        data = await self._request("GET", "/api/v3/exchangeInfo",
                                   {"symbol": symbol.upper()})
        syms = data.get("symbols") or []
        return syms[0] if syms else None


# ----------------------------------------------------------------------
# فلاتر التداول (LOT_SIZE/NOTIONAL) — لكل وضع عنوانه (C13) وتُحدَّث دورياً (C15)
# R70FIX4 (2): كاش بلا أقفال asyncio (قفل خيط لعملية التبديل الذرية فقط)
# — قابل للاستدعاء من أي حلقة أحداث بلا تلوث عابر للحلقات.
# ----------------------------------------------------------------------
_symbol_filters: Dict[str, Dict[str, Dict[str, Any]]] = {m: {} for m in BASE_URLS}
_filters_ts: Dict[str, float] = {m: 0.0 for m in BASE_URLS}
_filters_thread_lock = threading.Lock()
_FILTERS_TTL = 3600.0


async def refresh_symbol_filters(mode: str = "live", force: bool = False) -> int:
    """جلب exchangeInfo من عنوان وضع الحساب واستخلاص فلاتر كل رمز.

    live → api.binance.com · testnet → testnet.binance.vision
    (الفلاتر خاصية البيئة التي سيتداول فيها الحساب — C13).
    الجلب خارج أي قفل؛ التبديل ذري تحت قفل خيط (idempotent — ولو تزامن
    نداءان فالنتيجة واحدة والثانية تكتب فوق الأولى بأصغر مساوٍ).
    """
    if mode not in BASE_URLS:
        mode = "live"
    now = time.time()
    if (not force and (now - _filters_ts.get(mode, 0.0)) < _FILTERS_TTL
            and _symbol_filters.get(mode)):
        return len(_symbol_filters[mode])
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.get(f"{BASE_URLS[mode]}/api/v3/exchangeInfo")
        resp.raise_for_status()
        data = resp.json()
    out: Dict[str, Dict[str, Any]] = {}
    for s in data.get("symbols", []):
        filters = {f["filterType"]: f for f in s.get("filters", [])}
        out[s["symbol"]] = {
            "status": s.get("status"),
            "baseAsset": s.get("baseAsset"),
            "quoteAsset": s.get("quoteAsset"),
            "lot_size": filters.get("LOT_SIZE"),
            "min_notional": filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL"),
            # R70FIX5 — PRICE_FILTER (tickSize): تقريب سعر LIMIT إلى شبكة السعر
            # (المستخدم يرسل 63.819 لسول وتيكها 0.01 → -1013 PRICE_FILTER من بايننس)
            "price_filter": filters.get("PRICE_FILTER"),
        }
    with _filters_thread_lock:
        _symbol_filters[mode] = out
        _filters_ts[mode] = time.time()
    return len(out)


def get_symbol_filters(symbol: str, mode: str = "live") -> Optional[Dict[str, Any]]:
    """فلاتر الرمز من عنوان الوضع (live الافتراضي — توافق خلفي)."""
    if mode not in BASE_URLS:
        mode = "live"
    return (_symbol_filters.get(mode) or {}).get(symbol.upper())


def round_qty_to_step(qty: float, lot_size: Optional[Dict[str, Any]]) -> float:
    """تقريب الكمية إلى stepSize فلاتر LOT_SIZE (أدق تمثيل عشري مسموح)."""
    if not lot_size:
        return qty
    step = float(lot_size.get("stepSize") or 0)
    if step <= 0:
        return qty
    # عدد الخانات العشرية للخطوة (بلا float roulette — نصياً)
    step_str = f"{step:.10f}".rstrip("0")
    decimals = len(step_str.split(".")[1]) if "." in step_str else 0
    return round(round(qty / step) * step, decimals)


def round_price_to_tick(price: float, price_filter: Optional[Dict[str, Any]]) -> float:
    """R70FIX5 — تقريب سعر LIMIT إلى شبكة tickSize لفلاتر PRICE_FILTER.

    بايننس يرفض أي سعر خارج الشبكة برمز -1013 (Filter failure: PRICE_FILTER)
    — مثال حي: 63.819 لرمز تيته 0.01 → الرفض مضمون. التقريب نحو الأسفل
    (floor) كي لا يتجاوز السعر المقصود أبداً (أمان لأوامر الشراء أسفل السوق).
    """
    if not price_filter:
        return price
    tick = float(price_filter.get("tickSize") or 0)
    if tick <= 0:
        return price
    import math as _math

    steps = _math.floor((float(price) / tick) + 1e-9)
    return round(steps * tick, 10)


def qty_min_valid(qty: float, lot_size: Optional[Dict[str, Any]]) -> bool:
    if not lot_size:
        return qty > 0
    mn = float(lot_size.get("minQty") or 0)
    mx = float(lot_size.get("maxQty") or float("inf"))
    return mn <= qty <= mx


def notional_valid(quote_qty: float, min_notional: Optional[Dict[str, Any]]) -> bool:
    if not min_notional:
        return True
    mn = float(min_notional.get("minNotional") or 0)
    return quote_qty >= mn


__all__ = [
    "BinanceClient", "BinanceAPIError", "BASE_URLS",
    "refresh_symbol_filters", "get_symbol_filters",
    "round_qty_to_step", "qty_min_valid", "notional_valid",
]
