# app/services/fetch_engines.py
"""✅ R70 §3.12.ب — محركات الجلب المتوازية (بايننس الأساسي + KuCoin·Bybit·Bitget).

قواعد العقد المنفَّذة هنا:
  * كل محرك عميل مستقل بميزانيته الخاصة المنفصلة (سقف ذاتي لكل مصدر).
  * التوازي الحقيقي: المحركات تعمل معاً في آنٍ واحد — موزِّع الجلب يقسم العملات.
  * قفل المصدر (C11/C12): متسلسلة العملة الواحدة مقفولة على مصدر واحد —
    الترميم من المصدر المقفول حصراً (S2) والإحالة الكاملة قبل أول كتابة فقط (S3).
  * مصدر يضيق (418/429 متكرر) → توقف 60 ثانية ثم استئناف — لا استعاضة لتلك المتسلسلة.
  * الختم: كل ما يجلب يُطبَّع للصيغة الموحدة ويُخزَّن في المتجر بختم مصدره.

ملاحظة العزل (C5): محرك بايننس هنا له بوابته الخاصة المستقلة عن مسار
BinanceProvider القائم (سقف ذاتي 40% افتراضياً) — عاصفة التقييم لا تجوّع
باك-تست المستخدم ولا الماسح.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Awaitable, Callable, Dict, List, Optional

import httpx

from app.envelope import AppError
from app.services import candle_store

logger = logging.getLogger(__name__)

# ✅ EVAL-FIX3 (G4) — كل كم مقطع جلب (1000 شمعة/مقطع) تُكتب الدفعة إلى
# المتجر فوراً بدل تراكم نافذة الرمز كاملة في الذاكرة ثم تمثيلها كأوجه ORM
# في معاملة واحدة — كانت ذروة الاستهلاك تقتل عامل uvicorn المالك (OOM)
# فتتيم التشغيلة (مقتل #4–#10 كلها عند أول موجة جلب كاملة).
import os as _os
_FETCH_FLUSH_CHUNKS = max(1, int(_os.environ.get("R70_EVAL_FETCH_FLUSH_CHUNKS", "5")))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# التطبيع الموحد: صيغة الشمعة الواحدة open_time·open·high·low·close·volume
# ---------------------------------------------------------------------------
def _norm(o, h, l, c, v, qv=None) -> Dict:
    cf = float(c)
    vf = float(v or 0.0)
    qvf = float(qv) if (qv is not None and float(qv or 0.0) > 0.0) else (cf * vf)
    return {
        "open": float(o), "high": float(h), "low": float(l),
        "close": cf, "volume": vf, "quote_volume": qvf,
    }


class RateGate:
    """بوابة ميزانية بسيطة: N طلب لكل دقيقة (مستقلة تماماً لكل محرك)."""

    def __init__(self, requests_per_minute: int):
        self.rpm = requests_per_minute
        self.window: List[float] = []
        self.throttled_until: float = 0.0
        self.last_418_at: Optional[datetime] = None
        self.total_requests: int = 0
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    @property
    def used_weight(self) -> int:
        """✅ RATEGATE-WINDOW1: الوزن الفعلي داخل آخر 60 ثانية فقط (klines=2/طلب)
        بدلاً من العدّاد التراكمي الأبدي الذي كان يتضخّم فوق limit_weight."""
        cutoff = time.monotonic() - 60.0
        recent = sum(1 for t in self.window if t > cutoff)
        return recent * 2

    async def acquire(self) -> None:
        # ✅ HOT-SNIPER-TURBO2: قفل غير متزامن يمنع سباق المهام المتوازية لتجاوز rpm
        async with self._get_lock():
            now = time.monotonic()
            if now < self.throttled_until:
                await asyncio.sleep(self.throttled_until - now)
                now = time.monotonic()
            cutoff = now - 60.0
            self.window = [t for t in self.window if t > cutoff]
            if len(self.window) >= self.rpm:
                wait = self.window[0] + 60.0 - now
                if wait > 0:
                    await asyncio.sleep(wait)
                now = time.monotonic()
                cutoff = now - 60.0
                self.window = [t for t in self.window if t > cutoff]
            self.window.append(time.monotonic())
            self.total_requests += 1

    def mark_throttled(self, seconds: float = 60.0) -> None:
        self.throttled_until = time.monotonic() + seconds
        self.last_418_at = _utcnow()
        logger.warning("fetch engine %s: مضيّق — توقف %.0f ثانية", self, seconds)


TIMEFRAME_MAP = {
    # tf العقد → (binance, kucoin, bybit, bitget)
    "1m": ("1m", "1min", "1", "1min"),
    "3m": ("3m", "3min", "3", None),
    "5m": ("5m", "5min", "5", "5min"),
    "15m": ("15m", "15min", "15", "15min"),
    "30m": ("30m", "30min", "30", "30min"),
    "60m": ("1h", "1hour", "60", "1h"),
    "1h": ("1h", "1hour", "60", "1h"),
    "2h": ("2h", "2hour", "120", None),
    "4h": ("4h", "4hour", "240", "4h"),
    "6h": ("6h", "6hour", "360", "6h"),
    "8h": ("8h", "8hour", "480", None),
    "12h": ("12h", "12hour", "720", None),
    "1d": ("1d", "1day", "D", "1day"),
    # ✅ RADAR-RM1-2545 — فريم 3 أيام (بايننس 3d · بايبت 3D)
    "3d": ("3d", None, "3D", None),
    # ✅ TITAN-1W-RING1 — فريم أسبوعي أصلي (بايننس 1w · كوكوين 1week · بايبت W)
    "1w": ("1w", "1week", "W", "1week"),
}


class FetchEngine:
    """محرك جلب عام — عميل httpx مستقل بميزانية مستقلة."""

    name = "base"

    def __init__(self, rpm: int, chunk: int = 1000):
        self.gate = RateGate(rpm)
        self.chunk = chunk
        self.state = "healthy"  # healthy·throttled·down
        self.coins_assigned = 0
        self.chunks_fetched = 0
        self.candles_fetched = 0
        # ✅ HOT-SNIPER-TURBO2: عميل HTTP Keep-Alive دائم لكل event-loop (يُلغي 600-950 مصافحة TLS/دورة!)
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_loop: Optional[asyncio.AbstractEventLoop] = None

    def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if (
            self._http_client is None
            or self._http_client.is_closed
            or self._http_loop is not loop
        ):
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                limits=httpx.Limits(max_connections=30, max_keepalive_connections=20),
            )
            self._http_loop = loop
        return self._http_client

    # --- to override -----------------------------------------------------
    async def _fetch_chunk(self, client: httpx.AsyncClient, symbol: str,
                           timeframe: str, start_ms: int, end_ms: int) -> List[Dict]:
        raise NotImplementedError

    def symbol_for(self, symbol: str) -> Optional[str]:
        return symbol

    # --- عام ---------------------------------------------------------------
    async def fetch_range(self, symbol: str, timeframe: str,
                          from_ms: int, to_ms: int,
                          on_batch: Optional[Callable[[List[Dict]], Awaitable[None]]] = None,
                          flush_every: int = 5) -> List[Dict]:
        """جلب نطاق كامل مقاطع محدودة (1000 شمعة/طلب) — شويئاً فشويئاً.

        ✅ EVAL-FIX3 (G4) — الجلب محدود الذاكرة: مع on_batch تُسلَّم كل دفعة
        (flush_every مقاطع ≈ 5000 شمعة) فوراً للمتجر وتُفرّغ الذاكرة، بدل
        تراكم النافذة الكاملة (66k+ شمعة للرمز الواحد على نوافذ السنتين)
        ثم تمثيلها كـ66k كائن ORM في معاملة واحدة — كانت ذروة الاستهلاك
        تقتل عامل uvicorn المالك (OOM) فتتيم التشغيلة (مقتل #4–#10).
        بلا on_batch يبقى السلوك القديم حرفياً (توافق كامل للمستدعين)."""
        step = candle_store.tf_ms(timeframe)
        out: Dict[int, Dict] = {}
        cursor = from_ms
        chunks_since_flush = 0
        client = self._get_client()
        while cursor <= to_ms:
            await self.gate.acquire()
            chunk_end = min(cursor + (self.chunk - 1) * step, to_ms)
            try:
                rows = await self._fetch_chunk(client, symbol, timeframe, cursor, chunk_end)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (418, 429):
                    self.gate.mark_throttled(60.0)
                    self.state = "throttled"
                    await self.gate.acquire()
                    rows = await self._fetch_chunk(client, symbol, timeframe, cursor, chunk_end)
                else:
                    raise
            self.chunks_fetched += 1
            for r in rows:
                out[int(r["open_time"])] = r
            if not rows:
                break
            cursor = chunk_end + step
            # ✅ EVAL-FIX3 (G4) — تفريغ تدريجي للمتجر كل flush_every مقاطع
            chunks_since_flush += 1
            if on_batch is not None and out and chunks_since_flush >= flush_every:
                batch = [out[t] for t in sorted(out)]
                await on_batch(batch)
                self.candles_fetched += len(batch)
                out = {}
                chunks_since_flush = 0
        if on_batch is not None:
            if out:
                batch = [out[t] for t in sorted(out)]
                await on_batch(batch)
                self.candles_fetched += len(batch)
            self.state = "healthy"
            return []
        self.candles_fetched += len(out)
        self.state = "healthy"
        return [out[t] for t in sorted(out)]


class BinanceEngine(FetchEngine):
    """المصدر الأساسي — كلاينس بايننس بنداء مستقل بسقف ذاتي (لا مساس بمسار الباك-تست)."""

    name = "binance"
    HOSTS = ("https://api.binance.com", "https://data-api.binance.vision")

    # ✅ RATEGATE-WINDOW1: رفع السقف من 90 إلى 240 طلب/دقيقة (480 وزن/دقيقة = 8% فقط من حد بايننس 6000)
    def __init__(self, rpm: int = 240, chunk: int = 1000):
        super().__init__(rpm, chunk)

    async def _fetch_chunk(self, client, symbol, timeframe, start_ms, end_ms):
        interval = TIMEFRAME_MAP[timeframe][0]
        last_exc: Optional[Exception] = None
        for host in self.HOSTS:
            url = f"{host}/api/v3/klines"
            params = {
                "symbol": symbol, "interval": interval,
                "startTime": start_ms, "endTime": end_ms, "limit": self.chunk,
            }
            try:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()
                return [
                    {"open_time": int(k[0]), **_norm(k[1], k[2], k[3], k[4], k[5], k[7] if len(k) > 7 else None)}
                    for k in data
                ]
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (418, 429):
                    raise
                last_exc = exc
                continue  # جرّب المرآة
            except (httpx.RequestError, ValueError) as exc:
                last_exc = exc
                continue
        raise last_exc or RuntimeError("binance fetch failed")


class KucoinEngine(FetchEngine):
    name = "kucoin"
    HOST = "https://api.kucoin.com"

    def __init__(self, rpm: int = 55, chunk: int = 300):
        super().__init__(rpm, chunk)

    def symbol_for(self, symbol: str) -> Optional[str]:
        if symbol.endswith("USDT"):
            return symbol[:-4] + "-USDT"
        if symbol.endswith("USDC"):
            return symbol[:-4] + "-USDC"
        return None

    async def _fetch_chunk(self, client, symbol, timeframe, start_ms, end_ms):
        kc_symbol = self.symbol_for(symbol)
        if kc_symbol is None:
            raise ValueError(f"kucoin: رمز غير مدعوم {symbol}")
        ktype = TIMEFRAME_MAP[timeframe][1]
        url = f"{self.HOST}/api/v1/market/candles"
        params = {
            "symbol": kc_symbol, "type": ktype,
            "startAt": start_ms // 1000, "endAt": end_ms // 1000,
        }
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        body = resp.json()
        data = body.get("data") or []
        rows = []
        for k in data:  # [time(sec), open, close, high, low, volume, turnover]
            rows.append({"open_time": int(k[0]) * 1000, **_norm(k[1], k[3], k[4], k[2], k[5], k[6] if len(k) > 6 else None)})
        return rows


class BybitEngine(FetchEngine):
    name = "bybit"
    HOST = "https://api.bybit.com"

    def __init__(self, rpm: int = 55, chunk: int = 1000):
        super().__init__(rpm, chunk)

    async def _fetch_chunk(self, client, symbol, timeframe, start_ms, end_ms):
        interval = TIMEFRAME_MAP[timeframe][2]
        url = f"{self.HOST}/v5/market/kline"
        params = {
            "category": "spot", "symbol": symbol, "interval": interval,
            "start": start_ms, "end": end_ms, "limit": self.chunk,
        }
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        body = resp.json()
        if body.get("retCode") not in (0, None):
            raise ValueError(f"bybit: {body.get('retMsg')}")
        data = (body.get("result") or {}).get("list") or []
        rows = []
        for k in data:  # [startTime, open, high, low, close, volume, turnover]
            rows.append({"open_time": int(k[0]), **_norm(k[1], k[2], k[3], k[4], k[5], k[6] if len(k) > 6 else None)})
        return rows


class BitgetEngine(FetchEngine):
    name = "bitget"
    HOST = "https://api.bitget.com"

    def __init__(self, rpm: int = 55, chunk: int = 1000):
        super().__init__(rpm, chunk)

    async def _fetch_chunk(self, client, symbol, timeframe, start_ms, end_ms):
        gran = TIMEFRAME_MAP[timeframe][3]
        if gran is None:
            raise ValueError(f"bitget: فريم غير مدعوم {timeframe}")
        url = f"{self.HOST}/api/v2/spot/market/candles"
        params = {
            "symbol": symbol, "granularity": gran,
            "startTime": start_ms, "endTime": end_ms, "limit": self.chunk,
        }
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        body = resp.json()
        if body.get("code") not in ("00000", None):
            raise ValueError(f"bitget: {body.get('msg')}")
        data = body.get("data") or []
        rows = []
        for k in data:  # [ts, open, high, low, close, baseVol, quoteVol]
            rows.append({"open_time": int(k[0]), **_norm(k[1], k[2], k[3], k[4], k[5], k[6] if len(k) > 6 else None)})
        return rows


# ---------------------------------------------------------------------------
# الموزّع — التوازي وقفل المصدر (S2/S3)
# ---------------------------------------------------------------------------
class FetchDispatcher:
    """موزِّع الجلب المتوازي: يقسم العملات على المحركات وفق قفل المصدر والأولوية."""

    def __init__(self):
        self.engines: Dict[str, FetchEngine] = {
            "binance": BinanceEngine(),
            "kucoin": KucoinEngine(),
            "bybit": BybitEngine(),
            "bitget": BitgetEngine(),
        }
        self.order: List[str] = ["binance", "kucoin", "bybit", "bitget"]
        self.enabled: Dict[str, bool] = {k: True for k in self.engines}

    def configure(self, order: Optional[List[str]] = None,
                  enabled: Optional[Dict[str, bool]] = None) -> None:
        if order:
            self.order = [e for e in order if e in self.engines] + [
                e for e in self.order if e not in (order or [])
            ]
        if enabled:
            for k, v in enabled.items():
                if k in self.engines:
                    self.enabled[k] = bool(v)

    def active_engines(self) -> List[FetchEngine]:
        return [self.engines[n] for n in self.order if self.enabled.get(n)]

    async def fetch_series(self, symbol: str, timeframe: str,
                           from_ms: int, to_ms: int,
                           quote_asset: str = "USDT") -> Dict:
        """جلب متسلسلة كاملة وفق خطة المتجر (store-first) + قفل المصدر.

        Returns: {source, fetched, plan_mode, unhealable: [[from,to],...], error?}
        """
        # 1) خطة الجلب من المتجر (store-first §3.12.ج)
        plan = await candle_store.compute_fetch_plan(symbol, timeframe, from_ms, to_ms)
        if plan["mode"] == "none":
            return {"source": plan["source_locked"], "fetched": 0,
                    "plan_mode": "store_only", "unhealable": []}

        locked = plan["source_locked"]
        ranges = plan["ranges"]

        # 2) اختيار المحرك: المقفول حصراً (S2) أو بالأولوية قبل أول كتابة (S3)
        chosen: Optional[FetchEngine] = None
        if locked is not None:
            engine = self.engines.get(locked)
            if engine is None or not self.enabled.get(locked):
                return {
                    "source": locked, "fetched": 0, "plan_mode": "locked_source_unavailable",
                    "unhealable": ranges,
                    "error": f"المصدر المقفول {locked} معطل — الثقوب تبقى مكشوفة (S2)",
                }
            chosen = engine
        else:
            for engine in self.active_engines():
                chosen = engine
                break  # الأولوية الأولى — الإحالة الكاملة (S3)

        if chosen is None:
            return {"source": None, "fetched": 0, "plan_mode": "no_engine",
                    "unhealable": ranges, "error": "لا محرك جلب مفعّل"}

        # 3) الجلب بالمقاطع + الكتابة بالمتجر (S1 يُفرض في write_batch)
        # ✅ EVAL-FIX3 (G4) — كتابة تدريجية عبر on_batch: كل _FETCH_FLUSH_CHUNKS
        # مقاطع (~5000 شمعة) تُكتب فوراً وتُفرّغ الذاكرة. حارس S1 يُفرض في
        # كل write_batch كما كان (فحص المصدر ثم إدراج الناقص حصراً).
        fetched_total = 0
        remaining_errors: List[str] = []

        async def _flush_to_store(batch: List[Dict]) -> None:
            nonlocal fetched_total
            if batch:
                await candle_store.write_batch(symbol, timeframe, chosen.name, batch)
                fetched_total += len(batch)

        for rng in ranges:
            r_from, r_to = int(rng[0]), int(rng[1])
            try:
                await chosen.fetch_range(
                    symbol, timeframe, r_from, r_to,
                    on_batch=_flush_to_store,
                    flush_every=_FETCH_FLUSH_CHUNKS,
                )
            except AppError:
                raise  # رفض الخياطة S1 — يمر صريحاً
            except Exception as exc:  # noqa: BLE001
                remaining_errors.append(f"{chosen.name}: {exc}")
                logger.warning("fetch_series %s %s via %s failed: %s",
                               symbol, timeframe, chosen.name, exc)

        # 4) حلقة الإغلاق: إعادة فحص التغطية بعد الجلب (§3.12.ج)
        step = candle_store.tf_ms(timeframe)
        cov = await candle_store.inspect_coverage(symbol, timeframe, from_ms, to_ms)
        unhealable: List[List[int]] = []
        if not cov["count"]:
            unhealable = [[from_ms, to_ms]]
        else:
            if from_ms < cov["first"]:
                unhealable.append([from_ms, cov["first"] - step])
            if to_ms > cov["last"]:
                unhealable.append([cov["last"] + step, to_ms])
            unhealable.extend(cov["gaps"])

        return {
            "source": chosen.name, "fetched": fetched_total,
            "plan_mode": plan["mode"], "unhealable": unhealable,
            "errors": remaining_errors,
        }

    def status(self) -> List[Dict]:
        out = []
        for i, name in enumerate(self.order):
            e = self.engines[name]
            out.append({
                "name": name,
                "enabled": self.enabled.get(name, True),
                "state": e.state,
                "priority": i + 1,
                "budget": {
                    "used_weight": e.gate.used_weight,
                    "limit_weight": e.gate.rpm * 5,
                    "window_seconds": 60,
                },
                "last_418_at": e.gate.last_418_at,
                "coins_assigned": e.coins_assigned if e.coins_assigned else None,
            })
        return out


# مثال وحيد للموزّع (داخل العملية — عمال التقييم لا يجلبون: المنسق وحده يجلب)
dispatcher = FetchDispatcher()
