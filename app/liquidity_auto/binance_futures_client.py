# app/liquidity_auto/binance_futures_client.py
"""✅ LIQ-FUTURES-24-7-MASTER — عميل Binance USD-M Futures (Testnet/Live).

معزول 100% عن أي عميل قائم (app/exchanges/binance_client.py سبوت لا يُمس) —
هذا العميل مخصص حصراً لتعاقدات USD-M Futures بموجب الباب الثالث والتاسع.

تدقيق حالات Binance Futures الحدية (الباب التاسع — دقة إنتاجية 100%):
  1. وضع المراكز One-Way/Hedge (-4061):
     GET /fapi/v1/positionSide/dual يفحص تلقائياً — Hedge يمرر positionSide
     في الدخول وأمري TP/SL، وOne-Way لا يمرره أبداً.
  2. دقة Decimal فقط (-1111 + منع الصيغة العلمية 1e-5):
     كل الأسعار تُقرَّب بـ Decimal لأقرب tickSize وكل الكميات ROUND_DOWN
     إلى stepSize وتُنسّق format(d, 'f') — لا صيغة علمية أبداً (PEPE/XEC).
  3. مزامنة التوقيت (-1021): time_offset_ms من GET /fapi/v1/time عند أول
     نداء موقَّع وكل 30 دقيقة + إعادة واحدة عند -1021، recvWindow=5000.
  4. -2021 Order would immediately trigger: يعالجه المنفّذ (executor.py)
     بإغلاق طوارئ MARKET عكسي — العميل يرفع الخطأ برمزه الأصلي.
  5. التوقيع (درس R70FIX4): HMAC-SHA256 على سلسلة الاستعلام كما تُرسَل
     حرفياً — نبني query string بأنفسنا ونرسله كما بُني.
  6. closePosition=true: يُمنع تمرير quantity أو reduceOnly معه (-1106) —
     أمور TP/SL ترسل closePosition + triggerPrice + workingType + priceProtect
     فقط (+ positionSide في Hedge Mode حصراً).

✅ ترحيل ALGO-V1 (-4120): بايننس فيوتشر (Testnet) صارت ترفض
   TAKE_PROFIT_MARKET/STOP_MARKET على POST /fapi/v1/order بالرمز:
     {"code":-4120,"msg":"Order type not supported for this endpoint.
      Please use the Algo Order API endpoints instead."}
   المسار الجديد (مثبت حياً على Testnet — الرصيد 4999.97 USDT):
     · الإرسال: POST /fapi/v1/algoOrder (algoType=CONDITIONAL +
       triggerPrice بدل stopPrice + closePosition=true + workingType=
       MARK_PRICE + priceProtect=TRUE) — يعيد algoId.
     · الاستعلام: GET /fapi/v1/openAlgoOrders (رمز -4509 يؤكد أن
       closePosition الشرطي يتطلب مركزاً مفتوحاً — وهو ترتيب المنفّذ
       حرفياً: الدخول أولاً ثم TP/SL).
     · الإلغاء: DELETE /fapi/v1/algoOrder?symbol=&algoId=.
   الواجهة الذكية place_close_position_order/cancel_close_order/
   close_order_state: تجرب Algo أولاً، وإن لم تكن النقطة موجودة
   (جيل API أقدم مثل الإنتاج الحي — 404/-5000) تتراجع تلقائياً للمسار
   القديم — تعمل على الجيلين معاً بلا أي تغيير في المنفّذ.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import threading
import time
import urllib.parse
import weakref
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

BASE_URLS = {
    "testnet": "https://testnet.binancefuture.com",
    "live": "https://fapi.binance.com",
}

RECV_WINDOW_MS = 5000
_TIME_TIMEOUT = httpx.Timeout(10.0)
_TIMEOUT = httpx.Timeout(20.0)
_TIME_SYNC_INTERVAL = 1800.0  # مزامنة كل 30 دقيقة

#: رافعة احتياطية إن تعذّر جلب leverageBracket (الباب 3.1 خطوة 5)
FALLBACK_MAX_LEVERAGE = 20


class BinanceFuturesError(Exception):
    """خطأ Binance Futures المنبعي — يحمل الرمز والرسالة بلا أي سرّ."""

    def __init__(self, status_code: int, code: int, msg: str):
        self.status_code = status_code
        self.code = code
        self.msg = msg
        super().__init__(f"binance-futures[{status_code}] code={code}: {msg}")

    @property
    def is_no_need_change_margin(self) -> bool:
        """-4046 No need to change margin type — يُتجاهل حرفياً (الباب 3.1)."""
        return self.code == -4046

    @property
    def is_immediate_trigger(self) -> bool:
        """-2021 Order would immediately trigger — يعالجه المنفّذ بطوارئ."""
        return self.code == -2021

    @property
    def is_algo_endpoint_invalid(self) -> bool:
        """نقطة Algo API غير موجودة في هذا الجيل (404 أو -5000) — تراجع للمسار القديم.

        ✅ ترحيل ALGO-V1: جيل Testnet الجديد فيه /fapi/v1/algoOrder،
        وجيل الإنتاج الحي القديم لا يملكه — الواجهة الذكية تتراجع تلقائياً.
        """
        return self.status_code == 404 or self.code == -5000


# ===========================================================================
# ✅ دقة الأرقام بـ Decimal فقط (الباب التاسع §2 — منع -1111 و 1e-5)
# ===========================================================================
def dec_round_price(price: Any, tick_size: str) -> str:
    """تقريب السعر لأقرب مضاعف tickSize (ROUND_HALF_UP) — نص عشري صريح أبداً لا علمي."""
    tick = Decimal(str(tick_size))
    if tick <= 0:
        return format(Decimal(str(price)), "f")
    p = Decimal(str(price))
    ticks = (p / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return format(ticks * tick, "f")


def dec_floor_qty(qty: Any, step_size: str) -> str:
    """تقريب الكمية للأسفل (ROUND_DOWN) لأقرب مضاعف stepSize — نص صريح."""
    step = Decimal(str(step_size))
    if step <= 0:
        return format(Decimal(str(qty)), "f")
    q = Decimal(str(qty))
    steps = (q / step).to_integral_value(rounding=ROUND_DOWN)
    return format(steps * step, "f")


def dec_is_scientific(s: str) -> bool:
    """فحص دفاعي: هل النص بصيغة علمية؟ (يجب أن يكون False دائماً)."""
    return "e" in s.lower()


def fmt_plain(v: Any) -> str:
    """تنسيق رقم كنص عشري صريح بلا صيغة علمية أبداً."""
    return format(Decimal(str(v)), "f")


# ===========================================================================
# العميل
# ===========================================================================
class BinanceFuturesClient:
    """عميل Binance USD-M Futures موقَّع (Testnet/Live).

    * عميل httpx لكل حلقة أحداث (نمط R70FIX4 — حلقة uvicorn ≠ حلقة العامل).
    * مزامنة زمن السيرفر تلقائية (-1021 مستحيل عملياً).
    * كاش exchangeInfo (tickSize/stepSize/minQty/minNotional) + كاش الرافعة.
    """

    def __init__(self, api_key: str, api_secret: str, mode: str = "testnet"):
        if mode not in BASE_URLS:
            raise ValueError(f"mode يجب أن يكون testnet|live — وصل: {mode!r}")
        self.api_key = api_key
        self.api_secret = api_secret
        self.mode = mode
        self.base_url = BASE_URLS[mode]

        self._by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = (
            weakref.WeakKeyDictionary()
        )
        self._thread_lock = threading.Lock()
        self._time_offset_ms = 0
        self._time_synced_monotonic: Optional[float] = None

        # كاش exchangeInfo: {symbol: {tick_size, step_size, min_qty, min_notional, status}}
        self._symbol_filters: Dict[str, Dict[str, Any]] = {}
        self._filters_loaded_at: float = 0.0
        # كاش أقصى رافعة: {symbol: int}
        self._max_leverage_cache: Dict[str, int] = {}
        # وضع المراكز (Hedge؟) — يُفحص مرة لكل عملية تنفيذ
        self._hedge_mode: Optional[bool] = None
        # ✅ ALGO-V1: هل نقطة /fapi/v1/algoOrder متاحة في هذا الجيل؟
        # None = لم تُختبر بعد · True = الجيل الجديد · False = جيل قديم (legacy)
        self._algo_api_available: Optional[bool] = None

    # ------------------------------------------------------------------
    # عميل httpx لكل حلقة أحداث
    # ------------------------------------------------------------------
    async def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        with self._thread_lock:
            c = self._by_loop.get(loop)
        if c is not None:
            return c
        c = httpx.AsyncClient(timeout=_TIMEOUT)
        with self._thread_lock:
            self._by_loop[loop] = c
        return c

    async def close(self) -> None:
        """إغلاق كل عملاء الحلقات (عند إيقاف المحرك)."""
        with self._thread_lock:
            clients = list(self._by_loop.values())
            self._by_loop.clear()
        for c in clients:
            try:
                await c.aclose()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # مزامنة التوقيت (الباب التاسع §3 — منع -1021)
    # ------------------------------------------------------------------
    async def _sync_time(self) -> None:
        client = await self._get_client()
        r = await client.get(f"{self.base_url}/fapi/v1/time", timeout=_TIME_TIMEOUT)
        r.raise_for_status()
        server = int(r.json()["serverTime"])
        self._time_offset_ms = server - int(time.time() * 1000)
        self._time_synced_monotonic = time.monotonic()

    async def _ensure_time_sync(self) -> None:
        if (
            self._time_synced_monotonic is None
            or (time.monotonic() - self._time_synced_monotonic) > _TIME_SYNC_INTERVAL
        ):
            try:
                await self._sync_time()
            except Exception:  # noqa: BLE001
                logger.warning("binance-futures: مزامنة /fapi/v1/time فشلت (استمرار بالإزاحة الحالية)")

    def _timestamp(self) -> int:
        return int(time.time() * 1000) + self._time_offset_ms

    # ------------------------------------------------------------------
    # النداء الأساسي (عام + موقَّع) — التوقيع على السلسلة كما تُرسَل حرفياً
    # ------------------------------------------------------------------
    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        signed: bool = False,
        retry_on_1021: bool = True,
    ) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        query = urllib.parse.urlencode(params) if params else ""

        headers = {"X-MBX-APIKEY": self.api_key}
        url = f"{self.base_url}{path}"

        if signed:
            await self._ensure_time_sync()
            full_params = dict(params)
            full_params["recvWindow"] = RECV_WINDOW_MS
            full_params["timestamp"] = self._timestamp()
            # ✅ السلسلة الموقَّعة == السلسلة المرسَلة حرفياً (درس R70FIX4)
            query = urllib.parse.urlencode(full_params)
            signature = hmac.new(
                self.api_secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256
            ).hexdigest()
            query = f"{query}&signature={signature}"

        full_url = f"{url}?{query}" if query else url
        client = await self._get_client()
        resp = await client.request(method, full_url, headers=headers)

        if resp.status_code != 200:
            code, msg = 0, resp.text[:400]
            try:
                body = resp.json()
                code = int(body.get("code", 0))
                msg = str(body.get("msg", msg))
            except Exception:  # noqa: BLE001
                pass
            # -1021: إعادة مزامنة الزمن ومحاولة واحدة (الباب التاسع §3)
            if code == -1021 and retry_on_1021 and signed:
                try:
                    await self._sync_time()
                except Exception:  # noqa: BLE001
                    pass
                return await self._request(
                    method, path, params, signed=signed, retry_on_1021=False
                )
            raise BinanceFuturesError(resp.status_code, code, msg)
        return resp.json()

    async def _public(self, method: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        return await self._request(method, path, params, signed=False)

    async def _signed(self, method: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        return await self._request(method, path, params, signed=True)

    # ==================================================================
    # exchangeInfo — كاش الفلاتر (tickSize/stepSize/minQty/minNotional)
    # ==================================================================
    async def load_exchange_info(self, force: bool = False) -> Dict[str, Dict[str, Any]]:
        """تحميل/تحديث كاش فلاتر الرموز (TRADING فقط) — يعود {symbol: filters}."""
        if not force and self._symbol_filters and (time.time() - self._filters_loaded_at) < 3600:
            return self._symbol_filters
        data = await self._public("GET", "/fapi/v1/exchangeInfo")
        filters: Dict[str, Dict[str, Any]] = {}
        for s in data.get("symbols", []):
            if str(s.get("status", "")).upper() != "TRADING":
                continue
            f: Dict[str, Any] = {
                "status": "TRADING",
                "tick_size": "0.01",
                "step_size": "0.001",
                "min_qty": "0.001",
                "min_notional": "5.0",
            }
            for flt in s.get("filters", []):
                ft = flt.get("filterType", "")
                if ft == "PRICE_FILTER":
                    f["tick_size"] = str(flt.get("tickSize", "0.01"))
                elif ft == "LOT_SIZE":
                    f["step_size"] = str(flt.get("stepSize", "0.001"))
                    f["min_qty"] = str(flt.get("minQty", "0.001"))
                elif ft == "MIN_NOTIONAL":
                    f["min_notional"] = str(flt.get("notional", flt.get("minNotional", "5.0")))
                elif ft == "NOTIONAL":
                    f["min_notional"] = str(flt.get("notional", "5.0"))
            filters[str(s["symbol"])] = f
        self._symbol_filters = filters
        self._filters_loaded_at = time.time()
        return filters

    def symbol_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._symbol_filters.get(symbol)

    def is_futures_symbol(self, symbol: str) -> bool:
        info = self._symbol_filters.get(symbol)
        return bool(info and info.get("status") == "TRADING")

    def resolve_futures_symbol(self, spot_symbol: str) -> tuple[Optional[str], float]:
        """✅ FUTURES-SYMBOL-MAP1 — مطابقة الرمز السبوتي تلقائياً مع عقود بايننس فيوتشر:
          1. مطابقة حرفية مباشرة (مثل BTCUSDT) → (sym, 1.0)
          2. بادئة 1000 (FLOKIUSDT→1000FLOKIUSDT، PEPE/BONK/SHIB/XEC/LUNC/SATS/CHEEMS/RATS) → (1000sym, 1000.0)
          3. بادئة 1000000 (MOGUSDT→1000000MOGUSDT) → (1000000sym, 1000000.0)
          4. لاحقة X (DODOUSDT→DODOXUSDT) → (baseXUSDT, 1.0)
          5. الأسهم المرمّزة *BUSDT → *USDT (GOOGLBUSDT→GOOGLUSDT، NVDA/TSLA/AAPL/META/PLTR/SPY/QQQ...) → (baseUSDT, 1.0)
        تعيد (futures_symbol, price_multiplier) أو (None, 1.0) إذا لم يكن مدرجاً."""
        s = str(spot_symbol or "").strip().upper()
        if not s:
            return None, 1.0
        if self.is_futures_symbol(s):
            return s, 1.0
        if s.endswith("USDT"):
            c1000 = f"1000{s}"
            if self.is_futures_symbol(c1000):
                return c1000, 1000.0
            c1m = f"1000000{s}"
            if self.is_futures_symbol(c1m):
                return c1m, 1_000_000.0
            cx = f"{s[:-4]}XUSDT"
            if self.is_futures_symbol(cx):
                return cx, 1.0
            if s.endswith("BUSDT") and len(s) > 5:
                c_stock = f"{s[:-5]}USDT"
                if self.is_futures_symbol(c_stock):
                    return c_stock, 1.0
        return None, 1.0

    async def futures_symbols_count(self) -> int:
        if not self._symbol_filters:
            await self.load_exchange_info()
        return len(self._symbol_filters)

    # ==================================================================
    # الأسعار الحية
    # ==================================================================
    async def get_ticker_price(self, symbol: str) -> float:
        """آخر سعر تداول — GET /fapi/v1/ticker/price (لحارس الانزلاق)."""
        data = await self._public("GET", "/fapi/v1/ticker/price", {"symbol": symbol})
        return float(data["price"])

    async def get_mark_price(self, symbol: str) -> float:
        """سعر العلامة — GET /fapi/v1/premiumIndex."""
        data = await self._public("GET", "/fapi/v1/premiumIndex", {"symbol": symbol})
        return float(data["markPrice"])

    # ==================================================================
    # الحساب والأرصدة
    # ==================================================================
    async def get_balance(self) -> Dict[str, Any]:
        """GET /fapi/v2/balance — يعيد {wallet_usdt, available_usdt}."""
        rows = await self._signed("GET", "/fapi/v2/balance")
        out = {"wallet_usdt": None, "available_usdt": None}
        for row in rows:
            if str(row.get("asset", "")).upper() == "USDT":
                out["wallet_usdt"] = float(row.get("balance", 0.0))
                out["available_usdt"] = float(row.get("availableBalance", 0.0))
                break
        return out

    # ==================================================================
    # وضع المراكز One-Way / Hedge (الباب التاسع §1 — منع -4061)
    # ==================================================================
    async def is_hedge_mode(self, force: bool = False) -> bool:
        """dualSidePosition == true ⇐ Hedge Mode — يُكاش ساعة واحدة."""
        import time as _t

        if self._hedge_mode is not None and not force and (getattr(self, "_hedge_checked_at", 0.0) and _t.time() - self._hedge_checked_at < 3600):
            return self._hedge_mode
        data = await self._signed("GET", "/fapi/v1/positionSide/dual")
        self._hedge_mode = bool(data.get("dualSidePosition", False))
        self._hedge_checked_at = _t.time()
        return self._hedge_mode

    # ==================================================================
    # الهامش والرافعة (الباب 3.1 خطوة 5)
    # ==================================================================
    async def get_max_leverage(self, symbol: str) -> int:
        """أقصى رافعة من الشريحة الأولى لـ leverageBracket (احتياطي 20)."""
        cached = self._max_leverage_cache.get(symbol)
        if cached:
            return cached
        try:
            rows = await self._signed("GET", "/fapi/v1/leverageBracket", {"symbol": symbol})
            brackets = rows[0].get("brackets", []) if rows else []
            if brackets:
                first = min(brackets, key=lambda b: int(b.get("bracket", 99)))
                lev = int(first.get("initialLeverage", first.get("maxLeverage", FALLBACK_MAX_LEVERAGE)))
                self._max_leverage_cache[symbol] = lev
                return lev
        except BinanceFuturesError as exc:
            logger.warning(
                "binance-futures: جلب leverageBracket لـ %s فشل (%s) — رافعة احتياطية %sx",
                symbol, exc.msg, FALLBACK_MAX_LEVERAGE,
            )
        except Exception:  # noqa: BLE001
            logger.exception("binance-futures: خطأ غير متوقع في leverageBracket لـ %s", symbol)
        self._max_leverage_cache[symbol] = FALLBACK_MAX_LEVERAGE
        return FALLBACK_MAX_LEVERAGE

    async def set_crossed_margin(self, symbol: str) -> None:
        """الهامش المتبادل CROSSED — كود -4046 (لا حاجة للتغيير) يُتجاهل حرفياً."""
        try:
            await self._signed("POST", "/fapi/v1/marginType",
                               {"symbol": symbol, "marginType": "CROSSED"})
        except BinanceFuturesError as exc:
            if not exc.is_no_need_change_margin:
                raise

    async def set_leverage(self, symbol: str, leverage: int) -> int:
        """ضبط الرافعة مع تقليل تدريجي آمن إن رفضت بايننس برقم أصغر (الباب 3.1)."""
        lev = int(leverage)
        for _ in range(6):
            try:
                await self._signed("POST", "/fapi/v1/leverage",
                                   {"symbol": symbol, "leverage": lev})
                return lev
            except BinanceFuturesError as exc:
                msg = str(exc.msg or "")
                if exc.code in (-4028, -4014) or "leverage" in msg.lower() or "exceed" in msg.lower():
                    nxt = max(1, lev // 2)
                    if nxt >= lev:
                        raise
                    lev = nxt
                    continue
                raise
        return lev

    # ==================================================================
    # الأوامر
    # ==================================================================
    async def market_entry(
        self,
        symbol: str,
        side: str,
        quantity: str,
        hedge_position_side: Optional[str] = None,
    ) -> Dict[str, Any]:
        """أمر دخول MARKET — newOrderRespType=RESULT (fill_price من avgPrice)."""
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": side,              # BUY (LONG) | SELL (SHORT)
            "type": "MARKET",
            "quantity": quantity,       # نص Decimal صريح (لا علمي أبداً)
            "newOrderRespType": "RESULT",
        }
        if hedge_position_side:
            params["positionSide"] = hedge_position_side  # LONG|SHORT في Hedge Mode فقط
        return await self._signed("POST", "/fapi/v1/order", params)

    # ==================================================================
    # ✅ ALGO-V1 — Algo Order API (ترحيل -4120) + الواجهة الذكية ثنائية الجيل
    # ==================================================================
    async def place_algo_close_position_order(
        self,
        symbol: str,
        close_side: str,
        order_type: str,
        trigger_price: str,
        hedge_position_side: Optional[str] = None,
    ) -> Dict[str, Any]:
        """أمر TP/SL شرطي عبر POST /fapi/v1/algoOrder (جيل API الجديد).

        ✅ عقد Algo Order API الحرفي (المثبت حياً على Testnet):
           algoType=CONDITIONAL + triggerPrice (بدل stopPrice) + symbol +
           side + type (TAKE_PROFIT_MARKET|STOP_MARKET) + closePosition=true
           + workingType=MARK_PRICE + priceProtect=TRUE — يعيد algoId.
        ✅ قاعدة -1106: لا quantity ولا reduceOnly مع closePosition أبداً.
        ⚠ -4509: closePosition الشرطي يتطلب مركزاً مفتوحاً — ترتيب المنفّذ
           حرفياً (الدخول MARKET أولاً ثم TP/SL) يضمن ذلك دائماً.
        """
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": close_side,          # SELL (LONG-exit) | BUY (SHORT-exit)
            "type": order_type,          # TAKE_PROFIT_MARKET | STOP_MARKET
            "algoType": "CONDITIONAL",
            "triggerPrice": trigger_price,  # نص Decimal صريح (لا علمي أبداً)
            "closePosition": "true",
            "workingType": "MARK_PRICE",
            "priceProtect": "TRUE",
        }
        if hedge_position_side:
            params["positionSide"] = hedge_position_side
        return await self._signed("POST", "/fapi/v1/algoOrder", params)

    async def open_algo_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """GET /fapi/v1/openAlgoOrders — أوامر TP/SL الشرطية المفتوحة."""
        params: Dict[str, Any] = {"symbol": symbol} if symbol else {}
        return await self._signed("GET", "/fapi/v1/openAlgoOrders", params)

    async def cancel_algo_order(self, symbol: str, algo_id: int) -> Dict[str, Any]:
        """DELETE /fapi/v1/algoOrder — إلغاء أمر TP/SL شرطي (يتيم أو إغلاق يدوي)."""
        return await self._signed(
            "DELETE", "/fapi/v1/algoOrder",
            {"symbol": symbol, "algoId": int(algo_id)},
        )

    @staticmethod
    def _normalize_algo_rows(payload: Any) -> List[Dict[str, Any]]:
        """تطبيع رد openAlgoOrders عبر الأشكال المحتملة (list أو {orders:[…]})."""
        if isinstance(payload, list):
            return [r for r in payload if isinstance(r, dict)]
        if isinstance(payload, dict):
            for key in ("orders", "data", "rows"):
                rows = payload.get(key)
                if isinstance(rows, list):
                    return [r for r in rows if isinstance(r, dict)]
        return []

    @staticmethod
    def _row_algo_id(row: Dict[str, Any]) -> Optional[int]:
        """استخراج معرّف الأمر الشرطي من صف (algoId أو orderId)."""
        for key in ("algoId", "orderId", "clientAlgoId"):
            v = row.get(key)
            if v is not None:
                try:
                    return int(v)
                except (TypeError, ValueError):
                    continue
        return None

    @classmethod
    def extract_close_order_id(cls, response: Any) -> Optional[int]:
        """استخراج معرّف أمر TP/SL من رد الإرسال — algoId (الجيل الجديد) أو orderId (القديم)."""
        if not isinstance(response, dict):
            return None
        for key in ("algoId", "orderId"):
            v = response.get(key)
            if v is not None:
                try:
                    return int(v)
                except (TypeError, ValueError):
                    pass
        data = response.get("data")
        if isinstance(data, dict):
            for key in ("algoId", "orderId"):
                v = data.get(key)
                if v is not None:
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        pass
        return None

    async def place_close_position_order(
        self,
        symbol: str,
        close_side: str,
        order_type: str,
        trigger_price: str,
        hedge_position_side: Optional[str] = None,
    ) -> Dict[str, Any]:
        """أمر TP (TAKE_PROFIT_MARKET) أو SL (STOP_MARKET) بإغلاق المركز كاملاً.

        ✅ الواجهة الذكية ثنائية الجيل (ترحيل ALGO-V1):
          1. جيل Testnet الجديد: POST /fapi/v1/algoOrder (algoType=CONDITIONAL
             + triggerPrice) — يخزَّن algoId في tp_order_id/sl_order_id.
          2. جيل أقدم بلا نقطة Algo (404/-5000 — كالإنتاج الحي): تراجع
             تلقائي للمسار القديم POST /fapi/v1/order بstopPrice حرفياً.
        ✅ قاعدة -1106 الصارمة في المسارين: closePosition بلا quantity
           و بلا reduceOnly أبداً.
        """
        # 1) جيل Algo Order API — المحاولة الأولى (مع كاش الجيل)
        if self._algo_api_available is not False:
            try:
                res = await self.place_algo_close_position_order(
                    symbol, close_side, order_type, trigger_price,
                    hedge_position_side,
                )
                self._algo_api_available = True
                return res
            except BinanceFuturesError as exc:
                if not exc.is_algo_endpoint_invalid:
                    raise  # خطأ أعمال حقيقي (-4509/-2021/…) — يُرفع كما هو
                # النقطة غير موجودة — جيل قديم: تراجع دائم بلا إعادة محاولة
                self._algo_api_available = False
                logger.info(
                    "binance-futures: /fapi/v1/algoOrder غير متاح في هذا الجيل — "
                    "تراجع تلقائي للمسار القديم /fapi/v1/order (stopPrice)"
                )

        # 2) المسار القديم (جيل الإنتاج الحي)
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": close_side,        # SELL (LONG-exit) | BUY (SHORT-exit)
            "type": order_type,        # TAKE_PROFIT_MARKET | STOP_MARKET
            "stopPrice": trigger_price,  # نص Decimal صريح
            "closePosition": "true",
            "workingType": "MARK_PRICE",
            "priceProtect": "true",
        }
        if hedge_position_side:
            params["positionSide"] = hedge_position_side
        return await self._signed("POST", "/fapi/v1/order", params)

    async def cancel_close_order(self, symbol: str, order_or_algo_id: int) -> Dict[str, Any]:
        """إلغاء أمر TP/SL — الواجهة الذكية ثنائية الجيل (ترحيل ALGO-V1).

        جيل Algo: DELETE /fapi/v1/algoOrder?symbol=&algoId= (المسار المثبت
        حياً على Testnet) · جيل أقدم: DELETE /fapi/v1/order — والفشل بلا
        is_algo_endpoint_invalid يُرفع ليقرره المستدعي (شفافية كاملة).
        """
        if self._algo_api_available is not False:
            try:
                res = await self.cancel_algo_order(symbol, int(order_or_algo_id))
                self._algo_api_available = True
                return res
            except BinanceFuturesError as exc:
                if not exc.is_algo_endpoint_invalid:
                    raise
                self._algo_api_available = False
        return await self.cancel_order(symbol, int(order_or_algo_id))

    async def close_order_state(
        self, symbol: str, order_or_algo_id: int
    ) -> str:
        """حالة أمر TP/SL: "open" | "gone" | "unknown".

        جيل Algo: العضوية في GET /fapi/v1/openAlgoOrders ⇐ open، وغيابها
        (مع نجاح النداء) ⇐ gone (فعّل أو أُلغي) · جيل أقدم: حالة الأمر من
        GET /fapi/v1/order (NEW ⇐ open · FILLED/CANCELED/TRIGGERED ⇐ gone).
        أي فشل شبكة/أعمال ⇐ unknown — لا نفترض شيئاً (المطابق لا يخمّن).
        """
        oid = int(order_or_algo_id)
        # 1) قوائم الأوامر المفتوحة — Algo ثم القديمة (كلا الجيلين)
        try:
            rows = self._normalize_algo_rows(await self.open_algo_orders(symbol))
            if any(self._row_algo_id(r) == oid for r in rows):
                return "open"
            self._algo_api_available = True
            algo_checked = True  # نقطة Algo موجودة وليس بين المفتوحة ⇐ gone
        except BinanceFuturesError as exc:
            if not exc.is_algo_endpoint_invalid:
                return "unknown"
            self._algo_api_available = False
            algo_checked = False
        except Exception:  # noqa: BLE001
            return "unknown"
        if algo_checked:
            # تأكيد دفاعي بالقائمة القديمة (أوامر شرطية قديمة إن وُجدت)
            try:
                for o in await self.open_orders(symbol):
                    try:
                        if int(o.get("orderId", 0) or 0) == oid:
                            return "open"
                    except (TypeError, ValueError):
                        continue
            except Exception:  # noqa: BLE001
                pass
            return "gone"
        # 2) جيل أقدم — حالة الأمر المفرد
        try:
            o = await self.get_order(symbol, oid)
            status = str(o.get("status", "")).upper()
            if status in ("NEW", "PARTIALLY_FILLED"):
                return "open"
            return "gone"
        except Exception:  # noqa: BLE001
            return "unknown"

    async def market_close(
        self,
        symbol: str,
        close_side: str,
        quantity: str,
        hedge_position_side: Optional[str] = None,
    ) -> Dict[str, Any]:
        """إغلاق فوري MARKET عكسي (reduceOnly) — الطوارئ والإغلاق اليدوي."""
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": close_side,
            "type": "MARKET",
            "quantity": quantity,
            "reduceOnly": "true",
        }
        if hedge_position_side:
            params["positionSide"] = hedge_position_side
        return await self._signed("POST", "/fapi/v1/order", params)

    async def get_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        return await self._signed("GET", "/fapi/v1/order",
                                  {"symbol": symbol, "orderId": int(order_id)})

    async def cancel_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        return await self._signed("DELETE", "/fapi/v1/order",
                                  {"symbol": symbol, "orderId": int(order_id)})

    async def cancel_all_orders(self, symbol: str) -> Dict[str, Any]:
        return await self._signed("DELETE", "/fapi/v1/allOpenOrders", {"symbol": symbol})

    async def open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {"symbol": symbol} if symbol else {}
        return await self._signed("GET", "/fapi/v1/openOrders", params)

    # ==================================================================
    # المراكز والصفقات (المراقب — الباب 3.2)
    # ==================================================================
    async def position_risk(self) -> List[Dict[str, Any]]:
        return await self._signed("GET", "/fapi/v2/positionRisk")

    async def user_trades(self, symbol: str, start_time_ms: Optional[int] = None,
                          limit: int = 1000) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"symbol": symbol, "limit": int(limit)}
        if start_time_ms:
            params["startTime"] = int(start_time_ms)
        return await self._signed("GET", "/fapi/v1/userTrades", params)

    async def force_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """أوامر التصفية (التصفية القسرية) — لكشف حالة liquidated بدقة."""
        params = {"symbol": symbol} if symbol else {}
        return await self._signed("GET", "/fapi/v1/forceOrders", params)


__all__ = [
    "BinanceFuturesClient",
    "BinanceFuturesError",
    "BASE_URLS",
    "FALLBACK_MAX_LEVERAGE",
    "dec_round_price",
    "dec_floor_qty",
    "dec_is_scientific",
    "fmt_plain",
]
