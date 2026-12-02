# app/engines/liquidity_supervisor.py
"""✅ R72 — ماسح السيولة الخام المستقل (Raw G-S1 / Liquidity Breakout Scanner).

غرض المالك: «نريد متابعة إشارات السيولة الخام G-S1 (وخيارياً G-S2 وG-S3)
على جميع عملات السوق لحظة صدورها، بغض النظر عن تحقق بوابة الهيكل
(zone_on) أو رصة EMA (ema_stack_ok) أو الترند (trend_ok)».

التصميم (بلا اختراع منطق جديد — إعادة استخدام حرفية):
  · الكاشف: نفس كاشف السيولة داخل محرك zzfib_e2e_trendy_quantum_ema —
    تُستدعى دالة الـoverlay نفسها (zigzag_fib_e2e_trendy_quantum_ema)
    على نافذة الشموع فتُخرج نفس الأحداث التي تخرج في engine.signals
    بـ side == "liquidity" مع كل حقولها (state 1/2/3 · price · volume ·
    ref_vol · ref_high · launch_line · trend_ok · zone_on · ema_stack_ok).
  · البوابات (zone_on / ema_stack_ok / trend_ok) تُخزَّن وصفية فقط — لا
    شرط إطلاق: الحدث يُطلق حتى لو gated بالكامل.
  · الكون: كل عملات السوق (MarketSymbol quote=USDT) مستثنى منها القائمة
    السوداء وغير النظيف تقنياً — لا حارة ولا روابط ولا بوابات.
  · الدورة: خلفية خفيفة (كل interval_seconds ثانية افتراضياً 60) — جلب
    الفوارق فقط (شمعة تُغلق كل 15 دقيقة على 15m) عبر ميزانية جلب مستقلة
    (BinanceEngine خاص rpm قابل للضبط) + استئناف قراءة فقط من متجر الإنتاج
    وكاش الماسح القائم (نمط الإقلاع نفسه كالماسح R70 — §4.9).
  · منع التكرار: UNIQUE(symbol, timeframe, signal_type, candle_time) —
    إدراج شرطي بلا سباق (select-then-insert داخل عامل المحرك الواحد).
  · الإشعارات: عند التقاط حدث جديد طازج فقط → notify(..., category=
    "liquidity_signal", target={lab: "chart", tab: "main", params:{
    symbol, tf, focus: candle_time}}).
  · التتبع: كل نبضة يحدّث peak_price/last_price للأحداث الفتيّة (نافذة
    track_hours) من شموع الحلقة نفسها — فيرى /live الربح الحالي والأقصى.
  · الحالة عبر العمال: حالة التشغيل تُكتب في صف الإعدادات (قاعدة مشتركة)
    فأي عامل يقرأ status/health نفس الحقيقة — نفس فلسفة R71FIX3 بلا
    اعتماد Redis (القاعدة تكفي هنا: كتابة كل دقيقة فقط).

مهاد الأمان (نفس عقود R70):
  · محرك واحد عبر كل عمال uvicorn (EngineBootGuard — قفل مستقل 47074).
  · كل الاستثناءات non-fatal: نبضة تفشل تُعاد، لا يُقتل المحرك أبداً.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, func

from app.services.r70_db import r70_session_maker
from app.services.r70_boot_lock import EngineBootGuard

logger = logging.getLogger(__name__)

VERSION = "r72-liquidity-1.0.0"

#: قفل إقلاع مستقل (رادار 47072 · تنفيذ 47073 — هذا 47074)
LIQUIDITY_ENGINE_LOCK_KEY = 47074

#: الفريمات الممسوحة (نفس فريمات المسح — قابلية اختيار من الإعدادات)
SUPPORTED_TFS = ("5m", "15m", "1h")

#: أقل شموع لإنتاج كاشف ذي معنى (زقزاق يحتاج محاور — حارس مبكر)
MIN_CANDLES_FOR_SCAN = 120

#: نبض الماسح يُعد «حياً» إذا كان أحدث من هذه المدة (حماية status عبر العمال)
STATUS_FRESH_SECONDS = 180


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


def _norm_tf_list(raw: Any) -> List[str]:
    """تطبيع قائمة الفريمات — ["15m"] افتراضياً."""
    if raw is None:
        return ["15m"]
    if isinstance(raw, str):
        items = [x.strip() for x in raw.replace(";", ",").split(",") if x.strip()]
    else:
        items = [str(x).strip() for x in raw if str(x).strip()]
    out = [tf for tf in items if tf in SUPPORTED_TFS]
    return out or ["15m"]


def _norm_types(raw: Any) -> List[str]:
    """تطبيع أنواع الإشارات — ["S1","S2","S3"] الكل أو مجموعة فرعية."""
    if raw is None:
        return ["S1"]
    if isinstance(raw, str):
        if raw.strip().lower() in ("all", "كل", "*"):
            return ["S1", "S2", "S3"]
        items = [x.strip().upper() for x in raw.replace(";", ",").split(",")
                 if x.strip()]
    else:
        items = [str(x).strip().upper() for x in raw if str(x).strip()]
    if any(x in ("ALL", "*") for x in items):
        return ["S1", "S2", "S3"]
    out = [t for t in items if t in ("S1", "S2", "S3")]
    return out or ["S1"]


def _cell_to_type(cell: int) -> str:
    return {1: "S1", 2: "S2", 3: "S3"}.get(int(cell), "")


def _tf_seconds(tf: str) -> int:
    return {"5m": 300, "15m": 900, "1h": 3600}.get(tf, 900)


def _run_overlay(candles: List[Dict[str, Any]], params: Dict[str, Any]) -> Dict[str, Any]:
    """تشغيل كاشف السيولة (نفس دالة الـoverlay للمحرك) في خيط عامل معزول.

    تُستدعى عبر asyncio.to_thread من حلقة المحرك — بلا أي primitive مشترك.
    البوابات تُمرَّر فارغة (بلا حجب): أحداث السيولة الخام تتدفق كما هي،
    وقيم البوابات تصلك وصفية داخل كل حدث (zone_on/ema_stack_ok/trend_ok).
    """
    from app.services.indicators.overlays_zlf_e2e_trendy_quantum_ema import (
        zigzag_fib_e2e_trendy_quantum_ema,
    )

    return zigzag_fib_e2e_trendy_quantum_ema(
        candles,
        length=int(params.get("zz_length") or 226),
        mode=str(params.get("mode") or "luxalgo"),
        trend_periods=params.get("trend_periods") or [7, 15, 25],
        trend_confirm=str(params.get("trend_confirm") or "majority"),
        trend_gate=[],            # ✅ بلا حجب ترند (قرار المالك)
        zone_gate=[],             # ✅ بلا حجب هيكل/منطقة
        ema_gate=[],              # ✅ بلا حجب رصة EMA
        ema_lengths=params.get("ema_lengths") or [21, 50, 100, 200, 350, 500],
        ema_resolution=params.get("ema_resolution") or "60",
        ema_source="close",
        ema_offset=0,
    )


class LiquiditySupervisor:
    """ماسح السيولة الخام — خيط مشرف + حلقة أحداث خاصة (نمط R70)."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_flag = threading.Event()
        self.running = False
        self.started_at: Optional[datetime] = None
        self._boot_guard = EngineBootGuard("liquidity", LIQUIDITY_ENGINE_LOCK_KEY)

        # حلقات الشموع (رمز × فريم) — ذاكرة الماسح الخفيفة
        self._rings: Dict[Tuple[str, str], List[Dict]] = {}
        self._ring_last_open: Dict[Tuple[str, str], Optional[int]] = {}
        self._ring_last_fetch_mono: Dict[Tuple[str, str], float] = {}
        # آخر شمعة قُيّم كاشفُها عليها (رمز × فريم) — إعادة الحساب عند الجديد فقط
        self._last_eval_open: Dict[Tuple[str, str], int] = {}

        self._universe: List[str] = []
        self._universe_synced_at: Optional[datetime] = None

        self._events_last_sweep = 0
        self._symbols_last_sweep = 0

        from app.services.fetch_engines import BinanceEngine

        self._fetcher = BinanceEngine(rpm=90)  # rpm يُعاد بناؤه عند تغيّر الإعداد

    # ------------------------------------------------------------------
    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        if not self._boot_guard.try_acquire():
            logger.info(
                "💧 R72 ماسح السيولة يعمل في عامل آخر — هذا العامل API فقط (لا ازدواج)"
            )
            return True
        self._stop_flag.clear()
        self.running = True
        if self.started_at is None:
            self.started_at = _utcnow()
        self._thread = threading.Thread(
            target=self._run_thread, name="r72-liquidity-supervisor", daemon=True
        )
        self._thread.start()
        logger.info("💧 R72 ماسح السيولة الخام أقلع (خيط مشرف)")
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
        t = self._thread
        if t is not None:
            t.join(timeout=8.0)
        self._thread = None
        logger.info("💧 R72 ماسح السيولة الخام توقف")
        return True

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._supervise())
        except Exception:  # noqa: BLE001
            logger.exception("💧 R72 خيط ماسح السيولة انهار")
        finally:
            try:
                self._loop.close()
            except Exception:  # noqa: BLE001
                pass
            self._loop = None

    # ------------------------------------------------------------------
    async def _supervise(self) -> None:
        while not self._stop_flag.is_set():
            try:
                s = await self.get_settings()
                if not s.enabled:
                    await asyncio.sleep(10.0)
                    continue
                await self._sweep(s)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — نبضة تفشل تُعاد، لا قتل
                logger.exception("💧 R72 نبضة ماسح السيولة فشلت (تُعاد المحاولة)")
            try:
                s = await self.get_settings()
                await asyncio.sleep(max(5, int(s.interval_seconds or 60)))
            except Exception:  # noqa: BLE001
                await asyncio.sleep(30.0)

    # ------------------------------------------------------------------
    # الإعدادات (صف واحد — id=1)
    # ------------------------------------------------------------------
    async def get_settings(self):
        from app.models.liquidity_models import LiquidityRadarSettings

        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(LiquidityRadarSettings, 1)
            if row is None:
                row = LiquidityRadarSettings(id=1)
                session.add(row)
                await session.commit()
            return row

    async def update_settings(self, **changes):
        """تحديث مقابض الإعدادات (من PUT /liquidity/config)."""
        from app.models.liquidity_models import LiquidityRadarSettings

        allowed = {
            "enabled", "scan_timeframes", "interval_seconds", "signal_types",
            "age_minutes", "min_vol_ratio", "lookback_hours",
            "zz_length", "ema_lengths", "ema_resolution",
            "scan_window", "scan_rpm", "track_hours",
        }
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(LiquidityRadarSettings, 1)
            if row is None:
                row = LiquidityRadarSettings(id=1)
                session.add(row)
            for k, v in changes.items():
                if k in allowed and v is not None:
                    if k == "scan_timeframes":
                        v = _norm_tf_list(v)
                    elif k == "signal_types":
                        v = _norm_types(v)
                    setattr(row, k, v)
            row.updated_at = _utcnow()
            await session.commit()
        # إعادة بناء المُجلِب إذا تغير سقف الطلبات
        if changes.get("scan_rpm"):
            try:
                from app.services.fetch_engines import BinanceEngine

                self._fetcher = BinanceEngine(rpm=int(changes["scan_rpm"]))
            except Exception:  # noqa: BLE001
                pass
        return await self.get_settings()

    # ------------------------------------------------------------------
    # الكون — كل عملات السوق (بلا قائمة سوداء/غير نظيف تقنياً)
    # ------------------------------------------------------------------
    async def _refresh_universe(self) -> List[str]:
        from app.models.store_models import MarketSymbol
        from app.services.market_catalog import _is_technically_clean
        from app.services.blacklist_service import active_bases

        try:
            bl = await active_bases()
        except Exception:  # noqa: BLE001
            bl = set()
        maker = r70_session_maker()
        async with maker() as session:
            rows = (await session.execute(
                select(MarketSymbol).where(MarketSymbol.quote == "USDT")
            )).scalars().all()
        universe: List[str] = []
        for r in rows:
            if r.base.upper() in bl:
                continue
            clean, _ = _is_technically_clean(r.base, r.quote, r.status)
            if clean:
                universe.append(r.symbol)
        self._universe = sorted(set(universe))
        self._universe_synced_at = _utcnow()
        return self._universe

    async def _universe_or_refresh(self) -> List[str]:
        """كون متجدد كل ساعة (أو عند الفراغ)."""
        stale = (
            self._universe_synced_at is None
            or (time.time() - self._universe_synced_at.timestamp()) > 3600
        )
        if stale or not self._universe:
            try:
                return await self._refresh_universe()
            except Exception:  # noqa: BLE001
                logger.exception("💧 R72 تحديث كون السيولة فشل (يُستأنف بالقائم)")
        return self._universe

    # ------------------------------------------------------------------
    # حلقة الشموع — استئناف قراءة فقط + جلب الفوارق بميزانية مستقلة
    # ------------------------------------------------------------------
    async def _ensure_ring(self, symbol: str, timeframe: str,
                           settings) -> List[Dict]:
        from app.services import candle_store

        step = candle_store.tf_ms(timeframe)
        window = max(300, int(settings.scan_window or 1600))
        key = (symbol, timeframe)
        ring = self._rings.get(key)
        now_ms = int(time.time() * 1000)

        stale = (
            not ring
            or (self._ring_last_open.get(key) or 0) < now_ms - step
        )
        last_fetch = self._ring_last_fetch_mono.get(key, 0.0)
        if stale and (time.monotonic() - last_fetch) > 5.0:
            self._ring_last_fetch_mono[key] = time.monotonic()
            try:
                if not ring:
                    from_ms = now_ms - window * step
                    merged: Dict[int, Dict] = {}
                    # 1) متجر الإنتاج (قراءة فقط — §4.9)
                    try:
                        for c in await candle_store.read_range(
                                symbol, timeframe, from_ms, now_ms):
                            merged[int(c["open_time"])] = c
                    except Exception:  # noqa: BLE001
                        pass
                    # 2) كاش الماسح القائم (radar_candle_cache — قراءة فقط)
                    try:
                        merged.update(await self._read_radar_cache(
                            symbol, timeframe, from_ms, now_ms))
                    except Exception:  # noqa: BLE001
                        pass
                    if merged:
                        ordered = [merged[t] for t in sorted(merged)]
                        ring = ordered[-window:]
                        self._rings[key] = ring
                        self._ring_last_open[key] = int(ordered[-1]["open_time"])
                # 3) الفارق الحي من بايننس (بميزانية الماسح المستقلة)
                last_open = self._ring_last_open.get(key)
                start_ms = (last_open + step) if last_open is not None else (
                    now_ms - window * step)
                if start_ms <= now_ms - step:
                    fetched = await self._fetcher.fetch_range(
                        symbol, timeframe, start_ms, now_ms - step)
                    seen = last_open
                    for c in fetched or []:
                        ot = int(c["open_time"])
                        if seen is None or ot > seen:
                            ring = self._rings.setdefault(key, [])
                            ring.append(c)
                            if len(ring) > window:
                                del ring[:-window]
                            self._ring_last_open[key] = ot
                            seen = ot
            except Exception as exc:  # noqa: BLE001
                logger.debug("liquidity ring %s %s fetch: %s",
                             symbol, timeframe, exc)
        return self._rings.get(key) or []

    async def _read_radar_cache(self, symbol: str, timeframe: str,
                               from_ms: int, to_ms: int) -> Dict[int, Dict]:
        """قراءة كاش ماسح R70 (radar_candle_cache) — قراءة فقط (استئناف)."""
        from app.models.radar_models import RadarCandleCache

        maker = r70_session_maker()
        async with maker() as session:
            rows = (await session.execute(
                select(
                    RadarCandleCache.open_time, RadarCandleCache.open,
                    RadarCandleCache.high, RadarCandleCache.low,
                    RadarCandleCache.close, RadarCandleCache.volume,
                ).where(
                    RadarCandleCache.symbol == symbol,
                    RadarCandleCache.timeframe == timeframe,
                    RadarCandleCache.open_time >= from_ms,
                    RadarCandleCache.open_time <= to_ms,
                ).order_by(RadarCandleCache.open_time.asc())
            )).all()
        return {
            int(t): {"open_time": int(t), "open": float(o), "high": float(h),
                      "low": float(l), "close": float(c), "volume": float(v)}
            for t, o, h, l, c, v in rows
        }

    # ------------------------------------------------------------------
    # النبضة — مسح الكون وتقاطع أحداث السيولة الخام
    # ------------------------------------------------------------------
    async def _sweep(self, settings) -> None:
        t0 = time.monotonic()
        universe = await self._universe_or_refresh()
        tfs = _norm_tf_list(settings.scan_timeframes)
        types_wanted = set(_norm_types(settings.signal_types))
        lookback_ms = int(settings.lookback_hours or 72) * 3_600_000
        now_ms = int(time.time() * 1000)

        scanned = 0
        new_events = 0
        for tf in tfs:
            for symbol in universe:
                if self._stop_flag.is_set():
                    break
                try:
                    ring = await self._ensure_ring(symbol, tf, settings)
                    if not ring or len(ring) < MIN_CANDLES_FOR_SCAN:
                        continue
                    last_open = int(ring[-1]["open_time"])
                    scanned += 1
                    # ✅ إعادة الحساب عند شمعة جديدة فقط — نبضة مستقرة خفيفة
                    if last_open <= self._last_eval_open.get((symbol, tf), 0):
                        await self._track_events(symbol, tf, ring,
                                                 settings, now_ms)
                        continue
                    new_events += await self._scan_symbol(
                        symbol, tf, ring, settings, types_wanted,
                        lookback_ms, now_ms)
                except Exception as exc:  # noqa: BLE001 — عملة تفشل لا توقف الكون
                    logger.debug("liquidity scan %s %s: %s",
                                 symbol, tf, exc)
        duration_ms = int((time.monotonic() - t0) * 1000)
        self._events_last_sweep = new_events
        self._symbols_last_sweep = scanned
        # ✅ الحالة عبر العمال: تُكتب في صف الإعدادات (قاعدة مشتركة)
        try:
            from app.models.liquidity_models import LiquidityRadarSettings

            maker = r70_session_maker()
            async with maker() as session:
                row = await session.get(LiquidityRadarSettings, 1)
                if row is not None:
                    row.last_scan_at = _utcnow()
                    row.last_scan_symbols = scanned
                    row.last_scan_duration_ms = duration_ms
                    row.last_scan_events = new_events
                    await session.commit()
        except Exception:  # noqa: BLE001
            logger.debug("liquidity sweep state persist failed (non-fatal)")
        logger.info(
            "💧 R72 نبضة سيولة: %d رمز × %s فريم · %d حدث جديد · %.1fs",
            scanned, "+".join(tfs), new_events, duration_ms / 1000.0,
        )

    async def _scan_symbol(self, symbol: str, timeframe: str,
                           ring: List[Dict], settings, types_wanted: set,
                           lookback_ms: int, now_ms: int) -> int:
        window = max(300, int(settings.scan_window or 1600))
        candles = ring[-window:]
        params = {
            "zz_length": int(settings.zz_length or 226),
            "mode": "luxalgo",
            "trend_periods": [7, 15, 25],
            "trend_confirm": "majority",
            "ema_lengths": list(settings.ema_lengths or [21, 50, 100, 200, 350, 500]),
            "ema_resolution": str(settings.ema_resolution or "60"),
        }
        try:
            result = await asyncio.to_thread(_run_overlay, candles, params)
        except Exception as exc:  # noqa: BLE001
            logger.debug("liquidity overlay %s %s: %s", symbol, timeframe, exc)
            return 0
        events = [s for s in (result.get("signals") or [])
                  if isinstance(s, dict) and s.get("side") == "liquidity"]

        inserted = 0
        # أحدث شمعة قُيّمت — الأحداث الأقدم منها سبق التقاطها (منع إعادة النداء)
        known_after = self._last_eval_open.get((symbol, timeframe), 0)
        notify_max_age_ms = 3 * _tf_seconds(timeframe) * 1000
        for ev in events:
            cell = int(float(ev.get("state") or 0))
            sig_type = _cell_to_type(cell)
            candle_time = int(ev.get("time") or 0)
            if not candle_time:
                continue
            if candle_time < now_ms - lookback_ms:
                continue            # أقدم من نافذة الالتقاط (إقلاع بلا طوفان)
            if sig_type not in types_wanted:
                continue
            is_new_row = await self._insert_event(
                symbol, timeframe, sig_type, ev, _utcnow())
            if is_new_row:
                inserted += 1
                # ✅ إشعار فوري فقط للطازج (عمره ≤ 3 شموع) — لا سبام تاريخي
                if candle_time >= now_ms - notify_max_age_ms \
                        and candle_time > known_after:
                    await self._notify_event(
                        symbol, timeframe, sig_type, ev)
        self._last_eval_open[(symbol, timeframe)] = int(candles[-1]["open_time"])
        # تتبع الأحداث الفتيّة (قمة/آخر سعر) من شموع الحلقة نفسها
        await self._track_events(symbol, timeframe, ring, settings, now_ms)
        return inserted

    async def _insert_event(self, symbol: str, timeframe: str, sig_type: str,
                            ev: Dict[str, Any], detected_at: datetime) -> bool:
        """إدراج شرطي (select-then-insert داخل عامل المحرك الواحد).

        يعيد True فقط عند صف جديد فعلي (أول التقاط) — فتُبنى الإشعارات عليه.
        """
        from app.models.liquidity_models import LiquidityRadarEvent

        candle_time = int(ev.get("time") or 0)
        volume = float(ev.get("volume") or 0.0)
        ref_vol = float(ev.get("ref_vol") or 0.0)
        signal_price = ev.get("price")
        try:
            signal_price = float(signal_price) if signal_price is not None else None
        except (TypeError, ValueError):
            signal_price = None
        vol_ratio = (volume / ref_vol) if ref_vol else None
        maker = r70_session_maker()
        async with maker() as session:
            exists = (await session.execute(
                select(LiquidityRadarEvent.id).where(
                    LiquidityRadarEvent.symbol == symbol,
                    LiquidityRadarEvent.timeframe == timeframe,
                    LiquidityRadarEvent.signal_type == sig_type,
                    LiquidityRadarEvent.candle_time == candle_time,
                )
            )).scalar_one_or_none()
            if exists is not None:
                return False
            session.add(LiquidityRadarEvent(
                symbol=symbol, timeframe=timeframe, signal_type=sig_type,
                candle_time=candle_time, detected_at=detected_at,
                signal_price=signal_price,
                launch_line=ev.get("launch_line"),
                volume=volume or None, ref_vol=ref_vol or None,
                vol_ratio=vol_ratio,
                ref_high=float(ev["ref_high"]) if ev.get("ref_high") is not None else None,
                zone_on=bool(float(ev.get("zone_on") or 0.0) > 0.5),
                ema_stack_ok=bool(float(ev.get("ema_stack_ok") or 0.0) > 0.5),
                trend_ok=bool(float(ev.get("trend_ok") or 0.0) > 0.5),
                peak_price=signal_price, last_price=signal_price,
                last_tracked_at=detected_at,
                payload=ev,
            ))
            await session.commit()
        return True

    async def _notify_event(self, symbol: str, timeframe: str,
                            sig_type: str, ev: Dict[str, Any]) -> None:
        from app.services.notifications_service import notify

        try:
            volume = float(ev.get("volume") or 0.0)
            ref_vol = float(ev.get("ref_vol") or 0.0)
            vol_ratio = (volume / ref_vol) if ref_vol else 0.0
            candle_time = int(ev.get("time") or 0)
            price = ev.get("price")
            launch = ev.get("launch_line")
            zone_ok = bool(float(ev.get("zone_on") or 0.0) > 0.5)
            ema_ok = bool(float(ev.get("ema_stack_ok") or 0.0) > 0.5)
            trend_ok = bool(float(ev.get("trend_ok") or 0.0) > 0.5)
            await notify(
                "liquidity", "liquidity_signal", "info",
                f"سيولة خام G-{sig_type}: {symbol} · {timeframe}",
                body=(
                    f"السعر {price} · مضاعف الحجم {vol_ratio:.2f}× · "
                    f"خط الانطلاقة {launch} · البوابات: هيكل "
                    f"{'✓' if zone_ok else '✗'} · رصة {'✓' if ema_ok else '✗'} "
                    f"· ترند {'✓' if trend_ok else '✗'} (وصفية فقط)"
                ),
                payload={
                    "target": {"lab": "chart", "tab": "main",
                               "params": {"symbol": symbol, "tf": timeframe,
                                           "focus": candle_time}},
                    "signal": {"label": f"G-{sig_type}", "price": price,
                               "vol_ratio": vol_ratio,
                               "gates": {"structure_ok": zone_ok,
                                          "ema_stack_ok": ema_ok,
                                          "trend_ok": trend_ok}},
                },
            )
        except Exception:  # noqa: BLE001 — الإشعار لا يوقف الماسح أبداً
            logger.debug("liquidity notify failed (non-fatal)")

    async def _track_events(self, symbol: str, timeframe: str,
                            ring: List[Dict], settings, now_ms: int) -> None:
        """تحديث peak/last للأحداث الفتيّة من شموع الحلقة (نافذة track_hours)."""
        from app.models.liquidity_models import LiquidityRadarEvent

        track_ms = max(1, int(settings.track_hours or 24)) * 3_600_000
        try:
            maker = r70_session_maker()
            async with maker() as session:
                rows = (await session.execute(
                    select(LiquidityRadarEvent).where(
                        LiquidityRadarEvent.symbol == symbol,
                        LiquidityRadarEvent.timeframe == timeframe,
                        LiquidityRadarEvent.candle_time >= now_ms - track_ms,
                    )
                )).scalars().all()
                if not rows:
                    return
                last_close = float(ring[-1]["close"])
                for row in rows:
                    after = [c for c in ring
                              if int(c["open_time"]) >= int(row.candle_time)]
                    if after:
                        peak = max(float(c["high"]) for c in after)
                        row.peak_price = peak
                        row.last_price = last_close
                    else:
                        row.last_price = last_close
                    row.last_tracked_at = _utcnow()
                await session.commit()
        except Exception:  # noqa: BLE001 — تتبع تشخيصي فقط
            logger.debug("liquidity track %s %s failed (non-fatal)",
                         symbol, timeframe)

    # ------------------------------------------------------------------
    # الحالة (عابر للعمال — من صف الإعدادات المشترك)
    # ------------------------------------------------------------------
    def _engine_alive_local(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    async def status(self) -> Dict[str, Any]:
        from app.models.liquidity_models import LiquidityRadarEvent

        s = await self.get_settings()
        running = self._engine_alive_local()
        last_scan_at = s.last_scan_at
        # ✅ عبر العمال: نبض قاعدة مشترك — آخر نبضة أحدث من STATUS_FRESH_SECONDS
        # يعني محرك الماسح حيّ في عامل ما حتى لو هذا العامل ليس صاحبه.
        if not running and last_scan_at is not None:
            try:
                age = (datetime.now(timezone.utc)
                       - last_scan_at.replace(tzinfo=timezone.utc)).total_seconds()
                if age <= STATUS_FRESH_SECONDS:
                    running = True
            except Exception:  # noqa: BLE001
                pass
        events_today = 0
        try:
            maker = r70_session_maker()
            async with maker() as session:
                today_start = _utcnow().replace(hour=0, minute=0,
                                                 second=0, microsecond=0)
                events_today = int((await session.execute(
                    select(func.count()).where(
                        LiquidityRadarEvent.detected_at >= today_start)
                )).scalar() or 0)
        except Exception:  # noqa: BLE001
            pass
        return {
            "running": running,
            "engine_local": self._engine_alive_local(),
            "last_scan_at": _iso(last_scan_at),
            "last_scan_symbols": int(self._symbols_last_sweep or s.last_scan_symbols or 0),
            "last_scan_duration_ms": int(s.last_scan_duration_ms or 0),
            "last_scan_events": int(self._events_last_sweep or 0),
            "events_today": events_today,
            "scanned_symbols": int(s.last_scan_symbols or 0),
            "timeframe": "+".join(_norm_tf_list(s.scan_timeframes)),
            "interval_seconds": int(s.interval_seconds or 60),
            "signal_types": _norm_types(s.signal_types),
            "universe_size": len(self._universe) if self._universe else int(
                s.last_scan_symbols or 0),
            "version": VERSION,
        }


#: المثال الوحيد لماسح السيولة الخام
liquidity_engine = LiquiditySupervisor()
