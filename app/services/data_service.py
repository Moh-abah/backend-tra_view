# trading_backend\app\services\data_service.py
import asyncio
import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
import pandas as pd
from app.services.indicators import apply_indicators, calculate_trading_signals
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.redis_client import redis_client
from app.providers.binance_provider import BinanceProvider
from app.utils.converters import TimeframeConverter
import math
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# مزودون مشتركون (Singleton على مستوى العملية):
#
# كان DataService يُنشأ مع كل طلب (DataService(db) في الراوترات) فيعيد إنشاء
# BinanceProvider و USStockProvider وتحميل سجل 5223 رمزاً من CSV في كل مرة،
# ويضيّع أقفال التاريخ (_history_locks) والكاش الداخلي — مما يسمح باندلاع
# طلبات متزامنة نحو Binance لنفس السلسلة. الحل: مزودون يُنشأون مرة واحدة
# ويُشارَك عبر كل النسخ — جلسة DB تبقى لكل طلب كما هي.
# ---------------------------------------------------------------------------
_SHARED_PROVIDERS: Dict[str, Any] = {}
_PROVIDERS_READY = False


def _get_shared_providers() -> Dict[str, Any]:
    """ينشئ المزودين مرة واحدة فقط ويعيد القاموس المشترك."""
    global _PROVIDERS_READY
    if _PROVIDERS_READY and _SHARED_PROVIDERS:
        return _SHARED_PROVIDERS

    if "crypto" not in _SHARED_PROVIDERS:
        try:
            _SHARED_PROVIDERS["crypto"] = BinanceProvider()
            logger.info("✅ BinanceProvider initialized (shared singleton)")
        except Exception as e:
            logger.error(f"❌ Failed to initialize BinanceProvider: {e}")

    if "stocks" not in _SHARED_PROVIDERS:
        try:
            from app.providers.us_stock_provider import USStockProvider
            _SHARED_PROVIDERS["stocks"] = USStockProvider(use_alpha_vantage=True)
            logger.info("✅ USStockProvider initialized (shared singleton)")
        except Exception as e:
            logger.error(f"❌ Failed to initialize USStockProvider: {e}")
            raise

    _PROVIDERS_READY = True
    return _SHARED_PROVIDERS


# ---------------------------------------------------------------------------
# ✅ TS-FIX-1970 — كاش redis الآمن للزمن لمسار النطاق (get_historical_last_version)
#
# العطل المُثبت بالإنتاج (#10000378 — SOL 15m): الكتابة كانت تخزّن
# df.to_dict('records') بعد set_index('time') فيسقط البعد الزمني كله
# (to_dict لا يتضمّن الفهرس). أي قراءة خلال ساعة (TTL) تعيد إطاراً بلا زمن
# (فهرس رقمي 0..n) فيتسمّم المسار: المخطط الملتقط يطرد عمود time عند إعادة
# البناء فيصل المحرك فهرساً رقمياً يفسّره to_datetime كنانو-ثوانٍ منذ الحقبة
# فتُولَّد طوابع 1970-01-01 لكل الشموع (15,313 شمعة على 16 طابعاً فقط).
#
# الإصلاح (كتابة/قراءة/شفاء ذاتي — بلا أي تغيير في النتائج المالية):
#   * الكتابة: الفهرس الزمني ⇦ عمود epoch-ms + اسمه داخل الحمولة، ولا
#     يُخزَّن إطار بلا فهرس زمني أصلاً (لا سمّ بعد اليوم).
#   * القراءة: إعادة بناء الفهرس الزمني من الحمولة الجديدة (v2).
#   * الشفاء الذاتي: المدخلات القديمة المسمومة (قائمة سجلات بلا مفتاح
#     زمني) تُحذف ويُتجاوز الكاش إلى المزوّد — تُصلح نفسها عند أول لمسة.
# ---------------------------------------------------------------------------
_RANGE_CACHE_VERSION = 2
_TIME_KEYS_ORDER = ("time", "timestamp", "open_time", "date", "datetime", "ts", "t")


def _range_cache_payload(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """حمولة كاش تحمل البعد الزمني — None يعني «لا تُخزّن» (إطار بلا زمن)."""
    if df is None or getattr(df, "empty", True):
        return None
    if not isinstance(df.index, pd.DatetimeIndex):
        # لا فهرس زمني ⇦ لا نُخزّن أبداً (الكاش تحسين لا مصدر سمّ)
        return None
    idx_col = str(df.index.name) if df.index.name else "time"
    work = df.reset_index()
    new_cols = [c for c in work.columns if c not in df.columns]
    if not new_cols:
        return None
    work = work.rename(columns={str(new_cols[0]): idx_col})
    # epoch-ms أعداد صحيحة — JSON-آمنة تماماً ومطابقة للمزوّد بت-بت
    work[idx_col] = (work[idx_col].astype("int64") // 1_000_000)
    return {
        "_v": _RANGE_CACHE_VERSION,
        "index_col": idx_col,
        "records": work.to_dict("records"),
    }


def _df_from_range_cache(cached: Any) -> Optional[pd.DataFrame]:
    """إعادة بناء الإطار من حمولة الكاش مع فهرسه الزمني.

    يعيد None عندما تكون الحمولة بلا بعد زمني قابل للاستعادة — وهي بصمة
    المدخلات المسمومة من الإصدار القديم (القائمة بلا مفتاح زمني)
    فيعاملها المستدعي كإخفاق كاش (تجاوز إلى المزوّد) ويحذفها.
    """
    if isinstance(cached, dict):
        records = cached.get("records")
        declared = cached.get("index_col")
    else:
        records = cached  # الشكل القديم (قائمة سجلات)
        declared = None
    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        return None
    try:
        df = pd.DataFrame(records)
    except Exception:  # noqa: BLE001
        return None
    tcol = None
    if declared and str(declared) in df.columns:
        tcol = str(declared)
    else:
        for k in _TIME_KEYS_ORDER:
            if k in df.columns:
                tcol = k
                break
    if tcol is None:
        # مدخل مسموم (بلا زمن) أو حمولة غير مفهومة — لا زمن ⇦ لا ثقة
        return None
    try:
        if pd.api.types.is_numeric_dtype(df[tcol]):
            vals = df[tcol].astype("float64")
            # ثوانٍ (قيم صغيرة) ⇦ ميلي ثانية؛ الكبير ميلي ثانية أصلاً
            vals = vals.where(vals > 1e11, vals * 1000.0)
            t = pd.to_datetime(vals, unit="ms", utc=True, errors="coerce")
        else:
            t = pd.to_datetime(df[tcol], utc=True, errors="coerce")
        if not t.notna().all():
            return None
        # درس المعقولية: طوابع ما قبل 2000 = سمّ موضعي (0..n) لا زمن حقيقي
        if len(t) and int(t.astype("int64").min()) < 946684800_000_000_000:
            return None
        df = df.drop(columns=[tcol])
        df.index = pd.DatetimeIndex(t, name=tcol)
        return df
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# ✅ FREEZE-FIX2 / REDIS-KEY1 — تكميم مفاتيح كاش الشموع إلى شبكة الفريم
# ---------------------------------------------------------------------------
def _tf_grid_seconds(timeframe: str) -> int:
    """عرض الفريم بالثواني للفريمات ثابتة العرض ('15m'→900 · '1h'→3600 ·
    '1w'→604800 …) — 0 لغيرها ('1M' شهرية تقويمية أو غير معروف).

    نفس محلّلي المزود (parse_fixed_interval_seconds/minutes) — لا رياضيات
    جديدة: التكميم يطابق ما يطبقه المزود داخلياً على حدود الجلب أصلاً
    (start_ms يقسّم على tf_ms في _get_historical_native).
    """
    try:
        from app.providers.binance_provider import (
            parse_fixed_interval_seconds,
            parse_fixed_interval_minutes,
        )
        s = parse_fixed_interval_seconds(timeframe)
        if s:
            return int(s)
        m = parse_fixed_interval_minutes(timeframe)
        if m:
            return int(m) * 60
    except Exception:  # noqa: BLE001 — التكميم أفضل-جهد: فشل = مفتاح خام
        return 0
    return 0


def _floor_dt_to_grid(dt: datetime, grid_seconds: int) -> datetime:
    """تقريف طابع زمني إلى حدود شبكة الفريم (UTC) — رياضيات المزود نفسها:
    (int(ts) // grid) * grid — انظر حساب start_ms في _get_historical_native."""
    if not isinstance(dt, datetime) or grid_seconds <= 0:
        return dt
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    epoch = int(aware.timestamp())
    return datetime.fromtimestamp((epoch // grid_seconds) * grid_seconds, tz=timezone.utc)


class DataService:
    """الخدمة الموحدة لإدارة البيانات"""
    def __init__(self, db: Optional[AsyncSession] = None):
        # db is optional: background/websocket paths (e.g. routers/websocket.py)
        # construct DataService(None) / DataService() without a session.
        # Methods that need persistence must call self._require_db() first.
        self.db = db
        # مزودون مشتركون — أقفالهم وكاشهم الداخلي ينجو بين الطلبات
        self.providers = _get_shared_providers()
        self.converter = TimeframeConverter()

    def _require_db(self) -> AsyncSession:
        """
        Guard for methods that need a DB session: raises a clear 503 instead
        of an opaque AttributeError when DataService was created stateless.
        """
        if self.db is None:
            raise HTTPException(
                status_code=503,
                detail="database session required",
            )
        return self.db




    async def get_symbols(
        self, 
        market: str,
        filter_pattern: Optional[str] = None
    ) -> List[str]:
        logger.debug("ENTER get_symbols() with market = %s", market)
        """
        الحصول على الرموز مع فلترة
        """
        # التحقق من وجود المزود
        if market not in self.providers:
            raise HTTPException(
                status_code=400,
                detail=f"Market '{market}' is not supported."
            )
        
        provider = self.providers[market]
        cache_key = f"symbols:{market}"
        symbols = []

        # محاولة الحصول من الكاش، ولكن لا توقف التنفيذ
        try:
            cached = await redis_client.get_cached(cache_key)
            
            if cached:
                symbols = cached
                logger.info(f"Retrieved {len(symbols)} symbols from cache for market: {market}")
        except Exception as e:
            logger.warning(f"Cache error: {e}. Continuing without cache.")

        # إذا لم توجد في الكاش، الحصول من المزود
        if not symbols:
            try:
                symbols = await provider.get_symbols()
                logger.debug(f"provider returned {len(symbols)} symbols for market {market}")
                logger.info(f"Retrieved {len(symbols)} symbols from provider for market: {market}")
                # محاولة التخزين في الكاش، ولكن لا توقف التنفيذ
                try:
                    await redis_client.set_cached(cache_key, symbols, expire=3600)
                except Exception as e:
                    logger.warning(f"Failed to cache symbols: {e}")
            except Exception as e:
                logger.error(f"Failed to get symbols from provider: {e}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to retrieve symbols from {market} provider"
                )

        # تطبيق الفلترة إذا وجدت
        if filter_pattern:
            symbols = [s for s in symbols if filter_pattern.upper() in s.upper()]

        return symbols
    

    
    async def get_live_price(
        self, 
        symbol: str, 
        market: str = "crypto"
    ) -> Dict:
        """
        الحصول على السعر الحالي مع الكاش بطريقة آمنة
        """
        cache_key = f"price:{market}:{symbol}"
        
        # محاولة الحصول من الكاش
        try:
            cached = await redis_client.get_cached(cache_key)
            if cached:
                cached["cached"] = True
                return cached
        except Exception as e:
            logger.warning(f"Cache read error: {e}. Continuing without cache.")
        
        # الحصول من المزود
        provider = self.providers.get(market)
        if not provider:
            raise ValueError(f"Unsupported market: {market}")
        
        data = await provider.get_live_price(symbol)
        
        # تخزين في الكاش (انتهاء بعد 10 ثواني)
        try:
            await redis_client.set_cached(cache_key, data, expire=10)
        except Exception as e:
            logger.warning(f"Cache write error: {e}. Continuing without caching.")
        
        return data





    async def stream_lives(self, symbol: str, timeframe: str, market: str = "crypto"):
        """
        بث بيانات حية (alias قديم لـ stream_live)

        Bugfix: referenced the nonexistent ``self.provider`` attribute. The
        providers live in the ``self.providers`` dict, so the correct one is
        selected by the ``market`` argument (defaults to crypto).
        """
        provider = self.providers.get(market)
        if not provider:
            raise ValueError(f"Unsupported market: {market}")

        async for tick in provider.stream_live(symbol, timeframe):
            yield tick



    async def stream_live(
        self,
        symbol: str,
        timeframe: str,
        market: str
    ):
        """
        بث بيانات حية
        """
        provider = self.providers.get(market)
        if not provider:
            raise ValueError(f"Unsupported market: {market}")
        
        async for data in provider.stream_live(symbol, timeframe):
            # تحويل إذا لزم الأمر
            if timeframe != "1m":
                # يمكن إضافة منطق التحويل هنا
                pass
            
            yield data
    

    async def get_multiple_prices(
        self,
        symbols: List[str],
        market: str
    ) -> Dict[str, Dict]:
        """
        الحصول على أسعار متعددة دفعة واحدة
        """
        results = {}
        
        for symbol in symbols:
            try:
                price = await self.get_live_price(symbol, market)
                results[symbol] = price
            except Exception as e:
                results[symbol] = {"error": str(e)}
        
        return results
    












    async def get_historical(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        days: int = 30,
        use_cache: bool = True
    ) -> pd.DataFrame:
        """
        الحصول على بيانات تاريخية
        """
        cache_key = f"historical:{market}:{symbol}:{timeframe}:{days}"

        if use_cache:
            try:
                cached = await redis_client.get_cached(cache_key)
                if cached:
                    # rebuilding a potentially large DataFrame is CPU work — keep it
                    # off the event loop so /health and other requests never freeze.
                    return await asyncio.to_thread(pd.DataFrame, cached)
            except Exception as e:
                logger.warning(f"Cache read error: {e}. Continuing without cache.")
        
        # تحديد المزود
        provider = self.providers.get(market)
        if not provider:
            raise ValueError(f"Unsupported market: {market}")
        
        # حساب التواريخ
        end_date = datetime.utcnow()
        start_date = end_date - timedelta(days=days)
        

        if market == "stocks":
            # تحويل timeframe إلى تنسيق Yahoo Finance
            timeframe_map = {
                "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
                "1h": "1h", "4h": "4h", "1d": "1d"
            }
            
            stock_timeframe = timeframe_map.get(timeframe, "1h")
            period = f"{days}d"
            
            # الحصول على بيانات الأسهم باستخدام get_historical_data
            df = await provider.get_historical_data(
                symbol=symbol,
                timeframe=stock_timeframe,
                period=period,
                start=start_date.strftime("%Y-%m-%d"),
                end=end_date.strftime("%Y-%m-%d")
            )
            
            # التحقق من وجود البيانات
            if df.empty:
                raise ValueError(f"No historical data found for stock: {symbol}")
            
            # التأكد من وجود الأعمدة المطلوبة
            required_columns = ['open', 'high', 'low', 'close', 'volume']
            for col in required_columns:
                if col not in df.columns:
                    raise ValueError(f"Missing required column: {col}")
            
            # اختيار الأعمدة المطلوبة فقط
            df = df[required_columns]
            
        else:
         
            df = await provider.get_historicalcandl(
                symbol=symbol,
                timeframe=timeframe,
                start_date=start_date,
                end_date=end_date
            )
        
        # تخزين في الكاش (انتهاء بعد ساعة)
        # NOTE: frames larger than 30k rows are NOT pushed to Redis — the
        # provider's disk (parquet) cache covers them; json.dumps of a year of
        # 1m candles (~100 MB) used to block the whole event loop for seconds.
        if use_cache and not df.empty and len(df) <= 30_000:
            try:
                await redis_client.set_cached(
                    cache_key,
                    df.to_dict('records'),
                    expire=3600
                )
            except Exception as e:
                logger.warning(f"Cache write error: {e}. Continuing without caching.")
        
        return df







    async def get_historical_last_version(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        start_date: datetime,
        end_date: datetime,
        use_cache: bool = True,
        tz_offset_minutes: int = 0,
    ) -> pd.DataFrame:
        """
        الحصول على أحدث بيانات تاريخية (الاسم الصحيح للدالة)

        Canonical, correctly-spelled method. The legacy misspelled name
        `get_historicallastvirsion` remains as a deprecated alias below.

        ✅ الجولة 14.0: tz_offset_minutes — إزاحة محاذاة حدود الشموع
        (+180 = التوقيت السعودي) تُمرّر للمزود وتدخل مفتاح الكاش لمنع
        أي تلوث بين متغيرات التوقيت لنفس النافذة.
        """
        # Bugfix: the old cache key called start_date.isoformat() unguarded
        # (AttributeError when a caller passes None) — make it tolerant.
        # ✅ FREEZE-FIX2 / REDIS-KEY1 — تكميم مفتاح الكاش إلى شبكة الشمعة:
        # الاستطلاع الحي (واجهة الشارت/الرادار/المراقب) يمرر start/end مشتقين
        # من «الآن» بدقة الميكروثانية ⇒ كان المفتاح فريداً لكل تقييم ⇒ مدخل
        # Redis جديد (0.1–1MB، TTL ساعة) لكل استدعاء ⇒ نمو غير محدود ⇒
        # استنزاف RAM ⇒ الجهاز كله يسقط في swap وتتجمد كل النقاط (حتى 404 —
        # قياس مباشر 2026-12-10: تجمد كلي 07:18:46 ← 07:52+ بلا استجابة).
        # التكميم يجعل المفتاح مستقراً داخل عمر الشمعة — والمزود أصلاً يطبّق
        # نفس التقريف داخلياً (start_ms // tf_ms، وend يُنقص منه tf كامل)
        # فالبيانات المُعادة بت-بت كما هي (نفس آخر شمعة مغلقة، نفس الرأس) —
        # والفائدة المزدوجة: الكاش يضرب فعلاً داخل عمر الشمعة + نمو محدود
        # (مدخل واحد لكل رمز:فريم:خلية شمعة بدل مدخل لكل استدعاء).
        q_start, q_end = start_date, end_date
        _grid = _tf_grid_seconds(timeframe) if int(tz_offset_minutes or 0) == 0 else 0
        if _grid > 0 and market != "stocks":
            q_start = _floor_dt_to_grid(start_date, _grid)
            q_end = _floor_dt_to_grid(end_date, _grid)
        start_iso = q_start.isoformat() if isinstance(q_start, datetime) else str(q_start)
        end_iso = q_end.isoformat() if isinstance(q_end, datetime) else str(q_end)
        # ✅ 14.0: التوقيت جزء من هوية البيانات — مفتاح شامل يمنع أي تلوث
        cache_key = f"historical:{market}:{symbol}:{timeframe}:tz{int(tz_offset_minutes or 0)}:{start_iso}:{end_iso}"

        
        if use_cache:
            try:
                cached = await redis_client.get_cached(cache_key)
                if cached:
                    # ✅ TS-FIX-1970 — إعادة بناء آمنة للزمن: None يعني مدخلاً
                    # بلا بعد زمني (سمّ الإصدار القديم) ⇦ حذف + تجاوز إلى المزوّد.
                    df_cached = await asyncio.to_thread(_df_from_range_cache, cached)
                    if df_cached is not None:
                        return df_cached
                    logger.warning(
                        "[TS-FIX-1970] تجاهل مدخل كاش بلا بعد زمني (مسموم/قديم) "
                        "للمفتاح %s — حذف وتجاوز إلى المزوّد",
                        cache_key,
                    )
                    try:
                        await redis_client.delete_cached(cache_key)
                    except Exception:  # noqa: BLE001
                        pass
            except Exception as e:
                logger.warning(f"Cache read error: {e}. Continuing without cache.")
        
        # تحديد المزود
        provider = self.providers.get(market)
        if not provider:
            raise ValueError(f"Unsupported market: {market}")
        


        if market == "stocks":
            # تحويل timeframe إلى تنسيق Yahoo Finance
            timeframe_map = {
                "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
                "1h": "1h", "4h": "4h", "1d": "1d"
            }
            
            stock_timeframe = timeframe_map.get(timeframe, "1h")

            # Bugfix: `period` was referenced here but NEVER defined
            # (NameError crashed every stocks request). Derive it from the
            # requested window; fall back to a sensible default of "1y" when
            # the dates are missing/invalid. Yahoo uses start/end when both
            # are provided and `period` only as fallback.
            try:
                days_span = max((end_date - start_date).days, 1)
                period = f"{days_span}d"
            except (TypeError, AttributeError):
                period = "1y"

            history_kwargs = {"period": period}
            if isinstance(start_date, datetime) and isinstance(end_date, datetime):
                history_kwargs["start"] = start_date.strftime("%Y-%m-%d")
                history_kwargs["end"] = end_date.strftime("%Y-%m-%d")
            
            # الحصول على بيانات الأسهم باستخدام get_historical_data
            df = await provider.get_historical_data(
                symbol=symbol,
                timeframe=stock_timeframe,
                **history_kwargs
            )
            
            # التحقق من وجود البيانات
            if df.empty:
                raise ValueError(f"No historical data found for stock: {symbol}")
            
            # التأكد من وجود الأعمدة المطلوبة
            required_columns = ['open', 'high', 'low', 'close', 'volume']
            for col in required_columns:
                if col not in df.columns:
                    raise ValueError(f"Missing required column: {col}")
            
            # اختيار الأعمدة المطلوبة فقط
            df = df[required_columns]
            
        else:
         
            df = await provider.get_historicalcandl(
                symbol=symbol,
                timeframe=timeframe,
                start_date = start_date.astimezone(timezone.utc),
                end_date = end_date.astimezone(timezone.utc),
                tz_offset_minutes=int(tz_offset_minutes or 0),

            )


            if df.empty:
                return df

            df['time'] = pd.to_datetime(df['time'], unit='ms', utc=True)
            df = df.set_index('time')

           


        # تخزين في الكاش (انتهاء بعد ساعة) — الأطر الكبيرة يغطيها كاش القرص في المزود
        # ✅ TS-FIX-1970 — الحمولة تحمل البعد الزمني الآن (epoch-ms + اسم
        # عمود الفهرس)؛ والإطار بلا فهرس زمني لا يُخزَّن أصلاً (منع السمّ من المنبع).
        if use_cache and not df.empty and len(df) <= 30_000:
            try:
                _payload = await asyncio.to_thread(_range_cache_payload, df)
                if _payload is not None:
                    await redis_client.set_cached(
                        cache_key,
                        _payload,
                        expire=3600
                    )
            except Exception as e:
                logger.warning(f"Cache write error: {e}. Continuing without caching.")
        
        return df
    






    async def get_historicallastvirsion(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        start_date: datetime,
        end_date: datetime,
        use_cache: bool = True,
        tz_offset_minutes: int = 0,
    ) -> pd.DataFrame:
        """
        DEPRECATED (misspelled historical name) — kept only so existing callers
        (routers/strategies1.py, backtest/engine1.py) keep working.
        Use :meth:`get_historical_last_version` instead.
        """
        logger.warning(
            "get_historicallastvirsion() is deprecated (misspelled); "
            "use get_historical_last_version() instead"
        )
        return await self.get_historical_last_version(
            symbol=symbol,
            timeframe=timeframe,
            market=market,
            start_date=start_date,
            end_date=end_date,
            use_cache=use_cache,
            tz_offset_minutes=int(tz_offset_minutes or 0),
        )

    async def get_data_with_indicators(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        indicators_config: List[Dict[str, Any]],
        days: int = 30,
        use_cache: bool = True,
        max_bars: Optional[int] = None,
        output_limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        # الحصول على البيانات
        dataframe = await self.get_historical(
            symbol=symbol,
            timeframe=timeframe,
            market=market,
            days=days,
            use_cache=use_cache
        )
        
        if dataframe is None or dataframe.empty:
            return {"error": "No data available"}

        # ✅ FREEZE-FIX1 (2026-12-29): كل أعمال pandas/clean_dict/to_dict('records') الثقيلة
        # تُنفّذ بالكامل داخل asyncio.to_thread مع قصّ مبكّر قبل تحويل القواميس لمنع تجمّد
        # حلقة أحداث Uvicorn (حادثة ALGOUSDT 1m×730d = 1,064,121 شمعة → 4.88GB RAM وانهيار /health).
        def _build_sync() -> Dict[str, Any]:
            df_work = dataframe
            total_fetched = len(df_work)
            if max_bars and max_bars > 0 and len(df_work) > max_bars:
                df_work = df_work.tail(int(max_bars))
            df_work = clean_dataframe(df_work)

            indicator_results = apply_indicators(
                dataframe=df_work,
                indicators_config=indicators_config,
                use_cache=use_cache
            )

            eff_lim = int(output_limit) if (output_limit and int(output_limit) > 0) else 0

            def _trim_ind(obj: Any) -> Any:
                if eff_lim <= 0 or not isinstance(obj, dict):
                    return obj
                out_r = dict(obj)
                vals = out_r.get("values")
                if isinstance(vals, dict):
                    vals = dict(vals)
                    for _k in ("data", "index"):
                        _arr = vals.get(_k)
                        if isinstance(_arr, list) and len(_arr) > eff_lim:
                            vals[_k] = _arr[-eff_lim:]
                    out_r["values"] = vals
                elif isinstance(vals, list) and len(vals) > eff_lim:
                    out_r["values"] = vals[-eff_lim:]
                sig = out_r.get("signals")
                if isinstance(sig, dict):
                    sig = dict(sig)
                    for _k in ("data", "index"):
                        _arr = sig.get(_k)
                        if isinstance(_arr, list) and len(_arr) > eff_lim:
                            sig[_k] = _arr[-eff_lim:]
                    out_r["signals"] = sig
                return out_r

            indicators_dict = {}
            for name, result in indicator_results.items():
                if isinstance(result, dict):
                    indicators_dict[name] = clean_dict(_trim_ind(result))
                elif isinstance(result, pd.DataFrame):
                    df_r = result.tail(eff_lim) if (eff_lim > 0 and len(result) > eff_lim) else result
                    indicators_dict[name] = clean_dataframe(df_r).to_dict('records')
                else:
                    indicators_dict[name] = result

            df_out = df_work.tail(eff_lim) if (eff_lim > 0 and len(df_work) > eff_lim) else df_work
            data_records = clean_dataframe(df_out.reset_index()).to_dict('records')

            def _iso(value):
                if value is None:
                    return None
                if hasattr(value, "isoformat"):
                    return value.isoformat()
                return str(value)

            first_ts = last_ts = None
            if len(df_out) > 0:
                if isinstance(df_out.index, pd.DatetimeIndex):
                    first_ts, last_ts = df_out.index[0], df_out.index[-1]
                elif "time" in df_out.columns:
                    first_ts, last_ts = df_out["time"].iloc[0], df_out["time"].iloc[-1]
                else:
                    first_ts, last_ts = df_out.index[0], df_out.index[-1]

            meta: Dict[str, Any] = {
                "rows": len(df_out),
                "rows_fetched": total_fetched,
                "start_date": _iso(first_ts),
                "end_date": _iso(last_ts),
            }
            if eff_lim > 0:
                meta["limit_applied"] = eff_lim

            return {
                "symbol": symbol,
                "market": market,
                "timeframe": timeframe,
                "data": data_records,
                "indicators": indicators_dict,
                "metadata": meta,
            }

        return await asyncio.to_thread(_build_sync)

    async def get_data_with_indicators_async(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        indicators_config: List[Dict[str, Any]],
        days: int = 30,
        use_cache: bool = True
    ) -> Dict[str, Any]:
        """
        Explicitly-named async wrapper of :meth:`get_data_with_indicators`.
        The CPU/pandas indicator pipeline is offloaded to a worker thread
        inside, so calling this never blocks the event loop.
        """
        return await self.get_data_with_indicators(
            symbol=symbol,
            timeframe=timeframe,
            market=market,
            indicators_config=indicators_config,
            days=days,
            use_cache=use_cache,
        )


    async def get_latest_candles(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        limit: int = 50
    ) -> pd.DataFrame:
        """
        إرجاع آخر N شموع فقط
        تُستخدم للـ Signals و WebSocket
        """

        # نجلب أيام كافية لضمان عدد الشموع
        df = await self.get_historical(
            symbol=symbol,
            timeframe=timeframe,
            market=market,
            days=5,
            use_cache=False
        )



        if df.empty:
            raise ValueError("No market data available")

        if "datetime" in df.columns:
            df = df.rename(columns={"datetime": "time"})
        elif "timestamp" in df.columns:
            df = df.rename(columns={"timestamp": "time"})


        return df.tail(limit)



    async def get_trading_signals(
        self,
        symbol: str,
        timeframe: str,
        market: str,
        indicators_config: List[Dict[str, Any]],
        days: int = 30
    ) -> Dict[str, Any]:
        """
        الحصول على إشارات التداول من المؤشرات
        
        Args:
            symbol: الرمز
            timeframe: الإطار الزمني
            market: السوق
            indicators_config: تكوينات المؤشرات
            days: عدد الأيام
            
        Returns:
            Dict: إشارات التداول
        """
        # الحصول على البيانات
        dataframe = await self.get_historical(
            symbol=symbol,
            timeframe=timeframe,
            market=market,
            days=days
        )
        
        if dataframe.empty:
            return {"error": "No data available"}
        
        # حساب إشارات التداول — CPU/pandas heavy: offload off the event loop
        signals = await asyncio.to_thread(
            calculate_trading_signals,
            dataframe=dataframe,
            indicator_configs=indicators_config
        )
        
        # إضافة معلومات السوق
        signals["symbol"] = symbol
        signals["market"] = market
        signals["timeframe"] = timeframe
        signals["current_price"] = float(dataframe['close'].iloc[-1]) if len(dataframe) > 0 else 0
        
        return signals    
    


def clean_value(val):
    if isinstance(val, float):
        if math.isinf(val) or math.isnan(val):
            return None
    return val

def clean_dict(d: dict):
    return {k: clean_value(v) for k, v in d.items()}

def clean_dataframe(df: pd.DataFrame):
    # استبدال inf و -inf و NaN بـ None
    return df.replace([float('inf'), float('-inf')], None).where(pd.notnull(df), None)



