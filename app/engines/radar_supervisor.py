# app/engines/radar_supervisor.py
"""✅ R70 §4 — محرك الماسح (RADAR): خيط مشرف + كلب مراقبة + القمع الكامل.

  السوق (بلا بلاك ليست ونظافة تقنية) → القسم البارد (الفارز)
      → البوابة 1 (الزقزاج على فريم المسح) + البوابة 2 (رصّة EMA على الأعلى)
          → الحارة (البوابتان معاً فقط — قاعدة صارمة)
              → الفاحص (evaluate_live_signal — نفس الدالة بلا إعادة كتابة §4.6)
                  → بث الإشارات الصالحة الأخيرة فقط + عرضها بجوار عملاتها

العزل (C7/C9): حلقات دوّارة في ذاكرته — لا كتابة في كاش الإنتاج قط؛
متجر الشموع يُقرأ عند تهيئة الحلقات قراءة فقط (§4.9). انهيار الماسح
لا يمس التقييم ولا الباك-تست — والكلب يحييه إن مات (لا يموت بصمت).
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, func, select

from app.models.radar_models import (
    RadarBlacklist,
    RadarCandleCache,
    RadarCoinState,
    RadarHotLog,
    RadarSettings,
    RadarShadowLog,
    RadarSignal,
)
from app.models.store_models import Candle, MarketSymbol
from app.services import blacklist_service, candle_store
from app.services.r70_boot_lock import EngineBootGuard, RADAR_ENGINE_LOCK_KEY
from app.services.market_catalog import _is_technically_clean
from app.services.radar_gates import evaluate_gate1, evaluate_gate2
from app.services.r70_db import r70_session_maker
from app.services.signal_freshness import (
    SIGNAL_MAX_CANDLE_LAG,
    signal_candle_age,
)

logger = logging.getLogger(__name__)

VERSION = "r70-radar-1.3.0"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


# ---------------------------------------------------------------------------
# استخراج الاستراتيجية من تكوين الربط → نداء evaluate_live_signal (§4.6)
# ---------------------------------------------------------------------------
_STRATEGY_FAMILY_MAP = [
    ("blazing_macd", "zigzag_fib_e2e_blazing_macd"),
    ("trendy_macd", "zigzag_fib_e2e_trendy_macd"),
    ("blazing", "zigzag_fib_e2e_blazing"),
    ("quantum", "zigzag_fib_e2e_trendy"),
    ("trendy", "zigzag_fib_e2e_trendy"),
    ("e2e", "zigzag_fib_e2e"),
]


def extract_live_strategy(config_snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """من config_snapshot الربط → {strategy, timeframe, param_overrides}.

    الغلاف النقي حول دالة الفحص الحي القائمة (§4.6 — بلا إعادة كتابة).
    """
    cfg = config_snapshot or {}
    timeframe = str(cfg.get("timeframe") or "15m")
    indicators = ((cfg.get("strategy_config") or {}).get("indicators")) or []
    ind_name = ""
    params: Dict[str, Any] = {}
    for ind in indicators:
        if isinstance(ind, dict) and ind.get("name"):
            ind_name = str(ind["name"]).lower()
            params = dict(ind.get("params") or {})
            break
    strategy = "zigzag_fib"
    for needle, fam in _STRATEGY_FAMILY_MAP:
        if needle in ind_name:
            strategy = fam
            break
    # التجاوزات — المبيَّحة فقط لكل عائلة (نفس عقود live_strategy_service)
    zlf_keys = ("zz_mode", "zz_depth", "zz_deviation", "zz_backstep", "length")
    overrides: Dict[str, Any] = {}
    for k in zlf_keys:
        if params.get(k) is not None:
            overrides[k] = params[k]
    if strategy in ("zlf_e2e_trendy", "zlf_e2e_trendy_macd",
                    "zigzag_fib_e2e_trendy", "zigzag_fib_e2e_trendy_macd",
                    "zigzag_fib_e2e_blazing", "zigzag_fib_e2e_blazing_macd"):
        for k in ("trend_periods", "trend_confirm", "trend_gate"):
            if params.get(k) is not None:
                overrides[k] = params[k]
    return {"strategy": strategy, "timeframe": timeframe,
            "param_overrides": overrides or None}


# ---------------------------------------------------------------------------
# حلقة الشموع الدوّارة (ذاكرة الماسح — ~20-30MB · C7)
# ---------------------------------------------------------------------------
class _CandleRing:
    """حلقة دوّارة لكل (عملة × فريم) — تُستأنف من المتجر قراءةً فقط (§4.9).

    الطول حسب دور الفريم: فريم المسح (زقزاج 226) يحتاج ≥ 5× الطول لتأكيد
    محاور كافية (قمتان وقاعان على الأقل) — والإطار الأعلى يحتاج إحماء
    EMA-500 بهامش.
    """

    __slots__ = ("candles", "last_open", "last_fetch_mono")

    def __init__(self, maxlen: int = 1400) -> None:
        self.candles: Deque[Dict[str, Any]] = deque(maxlen=int(maxlen))
        self.last_open: Optional[int] = None
        self.last_fetch_mono: float = 0.0


# ---------------------------------------------------------------------------
# محرك الماسح
# ---------------------------------------------------------------------------
class RadarSupervisor:
    """خيط مشرف مستقل + كلب مراقبة — لا يموت بصمت (§4.9)."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_flag = threading.Event()
        self._watchdog: Optional[threading.Thread] = None
        # حالة الكلب
        self.last_beat: float = 0.0
        self.revives: int = 0
        self.started_at: Optional[datetime] = None
        self.running: bool = False
        self.engine_enabled = True
        # الحلقات والدورات
        self._rings: Dict[Tuple[str, str], _CandleRing] = {}
        self._cold_task: Optional[asyncio.Task] = None
        self._hot_task: Optional[asyncio.Task] = None
        self._last_cold_cycle: Optional[datetime] = None
        self._last_hot_scan: Optional[datetime] = None
        self._last_bindings_sync: Optional[datetime] = None
        self._bindings_cache: List[Dict[str, Any]] = []
        # ميزانية جلب الماسح (سقف ذاتي ~40% — محرك بايننس خاص بالماسح)
        from app.services.fetch_engines import BinanceEngine

        self._fetcher = BinanceEngine(rpm=90)
        # إحصاءات
        self.staleness_ms: Optional[int] = None
        # ✅ R70FIX2 — ملاحظة النشاط الجارية (تشخيص الكلب) + حارس دوران الإحياء
        self.busy_note: str = ""
        self._revive_window_start: float = 0.0
        self._revive_window_count: int = 0
        # ✅ R70FIX3 — محاسبة جلب الدورة الجارية (كامل/فارق/كاش) + إحصاءات
        # الكاش المرئية عبر health — الثبات لم يبقَ صامتاً بعد الآن: كل كتابة
        # فاشلة تُعَدّ وتظهر في /api/v1/radar/health فوراً.
        self.cycle_stats: Dict[str, int] = {
            "full": 0, "delta": 0, "cache_hits": 0, "net_new": 0,
        }
        self._cycle_open: bool = False
        self._cycle_net0: int = 0
        self.cache_rows_estimate: int = -1
        self._cache_write_failures: int = 0
        # ✅ R70FIX1 — حارس إقلاع عابر للعمليات (محرك واحد عبر كل عمال uvicorn)
        self._boot_guard = EngineBootGuard("radar", RADAR_ENGINE_LOCK_KEY)

    # ------------------------------------------------------------------
    # إدارة الخيط والكلب
    # ------------------------------------------------------------------
    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        # ✅ R70FIX1 — محرك واحد فقط عبر كل العمال؛ الآخر API فقط (لا ازدواج مسح)
        if not self._boot_guard.try_acquire():
            logger.info(
                "🛰️ R70 محرك الماسح يعمل في عامل آخر — هذا العامل API فقط (لا ازدواج)"
            )
            return True
        self._stop_flag.clear()
        self.running = True
        if self.started_at is None:
            self.started_at = _utcnow()
        self._thread = threading.Thread(
            target=self._run_thread, name="r70-radar-supervisor", daemon=True
        )
        self._thread.start()
        if self._watchdog is None or not self._watchdog.is_alive():
            self._watchdog = threading.Thread(
                target=self._watchdog_loop, name="r70-radar-watchdog", daemon=True
            )
            self._watchdog.start()
        logger.info("🛰️ R70 محرك الماسح أقلع (خيط مشرف + كلب مراقبة)")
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
        logger.info("🛰️ R70 محرك الماسح توقف")
        return True

    def _run_thread(self) -> None:
        try:
            self._loop = asyncio.new_event_loop()
        except OSError:
            logger.exception("🛰️ R70 تعذر إنشاء حلقة asyncio (نقص واصفات ملفات / موارد)")
            self._loop = None
            return
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._supervise())
        except Exception:  # noqa: BLE001
            logger.exception("🛰️ R70 خيط الماسح انهار — الكلب سيتولى الإحياء")
        finally:
            try:
                if self._loop is not None:
                    self._loop.close()
            except Exception:  # noqa: BLE001
                pass
            self._loop = None

    def _watchdog_loop(self) -> None:
        """كلب المراقبة — يفحص النبض كل 15 ثانية ويحيي إن مات.

        ✅ R70FIX2: النبض يعني «تقدماً» — يُحدَّث الآن من كل نشاط فعلي
        (تهيئة الحلقات/تمديد حلقة/دورة باردة/نبضة حارة) لا من حلقة المشرف
        وحدها؛ فلا يُقتل المحرك زوراً أثناء تهيئة طويلة أو مسح بطيء كما حدث
        في الإنتاج (نبض متوقف 90s ← إحياء ← استئناف 0 حلقة ← جلب كامل من أول
        عملة ← يُقتل ثانيةً ← … إلى ما لا نهاية). مع حارس دوران إحياء.
        """
        while True:
            time.sleep(15.0)
            try:
                if not self.engine_enabled or not self.running:
                    continue
                stale = (time.time() - self.last_beat) > 90.0
                dead = self._thread is None or not self._thread.is_alive()
                if not (stale or dead):
                    continue
                now_mono = time.monotonic()
                if now_mono - self._revive_window_start > 900.0:
                    self._revive_window_start = now_mono
                    self._revive_window_count = 0
                # ✅ FD-FIX1: حماية ضد حلقة الإحياء اللانهائية حتى عند موت الخيط
                # (مثل Errno 24 Too many open files) — تهدئة 60 ثانية بدل إحياء كل 15 ثانية للأبد
                self._revive_window_count += 1
                if self._revive_window_count > 5:
                    logger.critical(
                        "🛰️ R70 كلب المراقبة: دوران إحياء متكرر (%d خلال 15 دقيقة · dead=%s) "
                        "— تهدئة 60s لحماية الموارد (آخر نشاط: %s)",
                        self._revive_window_count,
                        dead,
                        self.busy_note or "غير معروف",
                    )
                    time.sleep(45.0)
                    continue
                self.revives += 1
                logger.warning(
                    "🛰️ R70 كلب المراقبة: نبض متوقف (%.0fs) — إحياء #%d (آخر نشاط: %s)",
                    time.time() - self.last_beat, self.revives,
                    self.busy_note or "غير معروف",
                )
                try:
                    self.stop()
                except Exception:  # noqa: BLE001
                    pass
                self.running = True
                self.start()
                self.last_beat = time.time()
            except Exception:  # noqa: BLE001
                logger.exception("🛰️ R70 كلب المراقبة استثناء (non-fatal)")

    def _touch(self, note: Optional[str] = None) -> None:
        """نبضة تقدّم (R70FIX2) — تحدّث النبض دائماً وملاحظة النشاط إن أُعطيت."""
        self.last_beat = time.time()
        if note:
            self.busy_note = note

    async def _supervise(self) -> None:
        self.last_beat = time.time()
        # استئناف الحلقات من متجر الشموع (قراءة فقط — §4.9)
        await self._bootstrap_rings_from_store()
        settings = await self.get_settings()
        self._cold_task = asyncio.create_task(self._cold_loop(settings))
        self._hot_task = asyncio.create_task(self._hot_loop(settings))
        beat = 0
        while not self._stop_flag.is_set():
            await asyncio.sleep(10.0)
            self.last_beat = time.time()
            beat += 1
            # ✅ R70FIX9 — إبطال الإشارات المتقادمة كل نبضة (10 ثوان):
            # نافذة الشمعة التالية فقط — المتقادمة تُبطَل من المصدر فلا
            # يبقى أحد (منفّذ/واجهة/بث) ينظر إليها. نبض صيانة خفيف لا
            # يتوقف على تفعيل المحرك ولا على جدولة المسح الحار (بقاء
            # الإشارة الحية مجدولة حتى بعد مغادرة العملة الحارة — §4.5).
            try:
                await self._sweep_stale_signals()
            except Exception:  # noqa: BLE001 — نبض صيانة: لا يوقف المشرف
                logger.warning("🛰️ R70 نبضة إبطال المتقادم فشلت (تُعاد المحاولة)")
            if beat % 3 == 0:
                # انعكاس الإعدادات حياً (الدورة التالية §4.10)
                fresh = await self.get_settings()
                self.engine_enabled = bool(fresh.engine_enabled)
                if not self.engine_enabled:
                    await asyncio.sleep(5.0)
                    continue
        for t in (self._cold_task, self._hot_task):
            if t:
                t.cancel()
        await asyncio.gather(self._cold_task, self._hot_task,
                             return_exceptions=True)

    # ------------------------------------------------------------------
    # الإعدادات (صدى effective_config — §5.2)
    # ------------------------------------------------------------------
    async def get_settings(self) -> RadarSettings:
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(RadarSettings, 1)
            if row is None:
                row = RadarSettings(id=1)
                session.add(row)
                await session.commit()
            return row

    # ------------------------------------------------------------------
    # حلقات الشموع: تهيئة من المتجر (قراءة فقط) + تمديد حي (§4.9)
    # ------------------------------------------------------------------
    async def _bootstrap_rings_from_store(self) -> None:
        """تهيئة الحلقات من متجر الشموع + كاش الماسح — قراءة فقط، بلا كتابة.

        ✅ R70FIX2:
          · دفعات من 100 عملة/استعلام بأعمدة خفيفة بدل N+1 استعلام متسلسل —
            كان العدد (عملات×فريمات) من الجلسات المستقلة (NullPool = اتصال
            جديد لكل جلسة) يوقف النبض >90 ثانية قبل دخول حلقة المشرف،
            فيقتله الكلب زوراً ويبدأ كل شيء من الصفر.
          · يقرأ كاش الماسح الخاص (radar_candle_cache — فيه ما جلبه الماسح
            نفسه) أولاً، ثم متجر الإنتاج للعملات التي يغطيها، ثم يدمج.
          · نبضة تقدّم مع كل دفعة — لا مظهر «توقف» ولا قتل زوراً بعد الآن.
        """
        try:
            settings = await self.get_settings()
            need_tfs = {settings.gate1_timeframe, settings.gate2_htf_timeframe}
            maker = r70_session_maker()
            # ✅ R70FIX3 — فحص ذاتي لكاش الماسح عند الإقلاع: الثبات مرئي
            # في السجلات مبكراً (صفوف/عملات/عمر أحدث شمعة) — أو تحذير صريح
            # إن تعذّرت القراءة (جدول مفقود = استئناف 0 دائماً بلا إنذار).
            try:
                async with maker() as session:
                    row = (await session.execute(
                        select(func.count(RadarCandleCache.id),
                               func.count(func.distinct(RadarCandleCache.symbol)),
                               func.max(RadarCandleCache.open_time))
                    )).first()
                if row is not None and row[0]:
                    self.cache_rows_estimate = int(row[0])
                    age_min = max(0.0, (time.time() * 1000 - int(row[2] or 0)) / 60000)
                    logger.info(
                        "🛰️ R70 كاش الماسح عند الإقلاع: %d شمعة عبر %d عملة "
                        "(أحدث شمعة قبل %.0f دقيقة) — الاستئناف منها",
                        int(row[0]), int(row[1]), age_min,
                    )
                else:
                    logger.info(
                        "🛰️ R70 كاش الماسح فارغ — دورة باردة كاملة متوقعة "
                        "(تُخزَّن تباعاً ثم تُستأنف بعدها)"
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "🛰️ R70 كاش الماسح غير قابل للقراءة عند الإقلاع (%s) — "
                    "تحقق من إنشاء الجدول radar_candle_cache (init_db)", exc
                )
            async with maker() as session:
                rows = (await session.execute(
                    select(RadarCoinState.symbol).order_by(RadarCoinState.symbol.asc())
                )).scalars().all()
            if not rows:
                logger.info("🛰️ R70 استؤنفت 0 حلقة شموع من المتجر (قراءة فقط)")
                return
            syms = list(rows)
            s0 = await self.get_settings()
            n_chunks = (len(syms) + 99) // 100
            for tf in need_tfs:
                self._touch(f"bootstrap:{tf}")
                step = candle_store.tf_ms(tf)
                size = self._ring_size_for(tf, s0)
                now_ms = int(time.time() * 1000)
                from_ms = now_ms - size * step
                for ci in range(n_chunks):
                    chunk = syms[ci * 100:(ci + 1) * 100]
                    self._touch(f"bootstrap:{tf}:{ci + 1}/{n_chunks}")
                    # 1) كاش الماسح الخاص لهذه الدفعة (استئناف الإقلاع — R70FIX2)
                    cache_rows: Dict[str, Dict[int, Dict]] = {}
                    try:
                        async with maker() as session:
                            q = select(
                                RadarCandleCache.symbol, RadarCandleCache.open_time,
                                RadarCandleCache.open, RadarCandleCache.high,
                                RadarCandleCache.low, RadarCandleCache.close,
                                RadarCandleCache.volume,
                            ).where(
                                RadarCandleCache.symbol.in_(chunk),
                                RadarCandleCache.timeframe == tf,
                                RadarCandleCache.open_time >= from_ms,
                            ).order_by(RadarCandleCache.symbol.asc(),
                                       RadarCandleCache.open_time.asc())
                            for sym, t, o, h, l, c, v in (await session.execute(q)).all():
                                cache_rows.setdefault(sym, {})[int(t)] = {
                                    "open_time": int(t), "open": float(o),
                                    "high": float(h), "low": float(l),
                                    "close": float(c), "volume": float(v),
                                }
                    except Exception:  # noqa: BLE001
                        logger.exception("🛰️ R70 bootstrap: قراءة كاش الماسح فشلت (non-fatal)")
                    # 2) متجر الإنتاج لهذه الدفعة (قراءة فقط §4.9)
                    prod_rows: Dict[str, Dict[int, Dict]] = {}
                    try:
                        async with maker() as session:
                            q = select(
                                Candle.symbol, Candle.open_time,
                                Candle.open, Candle.high,
                                Candle.low, Candle.close,
                                Candle.volume,
                            ).where(
                                Candle.symbol.in_(chunk),
                                Candle.timeframe == tf,
                                Candle.open_time >= from_ms,
                            ).order_by(Candle.symbol.asc(), Candle.open_time.asc())
                            for sym, t, o, h, l, c, v in (await session.execute(q)).all():
                                prod_rows.setdefault(sym, {})[int(t)] = {
                                    "open_time": int(t), "open": float(o),
                                    "high": float(h), "low": float(l),
                                    "close": float(c), "volume": float(v),
                                }
                    except Exception:  # noqa: BLE001
                        logger.exception("🛰️ R70 bootstrap: قراءة متجر الإنتاج فشلت (non-fatal)")
                    # 3) دمج الدفعة: متجر الإنتاج أولاً ثم كاش الماسح يملأ الناقص
                    for sym in chunk:
                        merged = dict(prod_rows.get(sym, {}))
                        for t, c in cache_rows.get(sym, {}).items():
                            merged.setdefault(t, c)
                        if merged:
                            ordered = [merged[t] for t in sorted(merged)]
                            ring = self._rings.get((sym, tf))
                            if ring is None:
                                ring = _CandleRing(maxlen=size)
                                self._rings[(sym, tf)] = ring
                            ring.candles.extend(ordered)
                            ring.last_open = ordered[-1]["open_time"]
            logger.info("🛰️ R70 استؤنفت %d حلقة شموع من المتجر (قراءة فقط)",
                        len(self._rings))
        except Exception:  # noqa: BLE001
            logger.exception("🛰️ R70 bootstrap rings فشل (non-fatal)")

    #: طول حلقة فريم المسح (زقزاج): 6.2× الطول 226 — محاور كافية دائماً
    SCAN_RING_SIZE = 1400
    #: طول حلقة الإطار الأعلى (EMA 500 + هامش)
    HTF_RING_SIZE = 700

    def _ring_size_for(self, timeframe: str, settings) -> int:
        return (self.SCAN_RING_SIZE if timeframe == settings.gate1_timeframe
                else self.HTF_RING_SIZE)

    async def _ensure_ring(self, symbol: str, timeframe: str,
                           min_candles: Optional[int] = None) -> _CandleRing:
        self._touch(f"ring:{symbol}:{timeframe}")
        s = await self.get_settings()
        size = self._ring_size_for(timeframe, s)
        if min_candles is None:
            min_candles = size
        key = (symbol, timeframe)
        ring = self._rings.get(key)
        if ring is None:
            ring = _CandleRing(maxlen=size)
            self._rings[key] = ring
        step = candle_store.tf_ms(timeframe)
        now_ms = int(time.time() * 1000)
        # ✅ R70FIX3 — تصنيف الجلب قبل أي تعبئة: «كامل» إن لم تكن هناك شموع
        # (بارد أول مرة) و«فارق» إن وُجدت — للمحاسبة المرئية في نهاية الدورة.
        had_candles = bool(ring.candles)
        # هل نحتاج تمديداً؟ (حلقة فارغة أو آخر شمعة أقدم من فريمين)
        stale = (
            not ring.candles
            or (ring.last_open is not None and now_ms - ring.last_open > 2 * step)
        )
        if stale and (time.monotonic() - ring.last_fetch_mono) > 5.0:
            ring.last_fetch_mono = time.monotonic()
            try:
                # من المتجر أولاً (قراءة فقط §4.9) + كاش الماسح الخاص (R70FIX2)
                if not ring.candles:
                    from_ms = now_ms - max(min_candles, size) * step
                    candles = []
                    try:
                        candles = await candle_store.read_range(
                            symbol, timeframe, from_ms, now_ms
                        )
                    except Exception:  # noqa: BLE001
                        candles = []
                    merged = {c["open_time"]: c for c in candles}
                    cache_candles = await self._read_cache_range(
                        symbol, timeframe, from_ms, now_ms
                    )
                    for c in cache_candles:
                        merged.setdefault(c["open_time"], c)
                    if merged:
                        ordered = [merged[t] for t in sorted(merged)]
                        ring.candles.clear()
                        ring.candles.extend(ordered)
                        ring.last_open = ordered[-1]["open_time"]
                # التمديد الحي من بايننس (بميزانية الماسح — لا كاش إنتاج)
                start_ms = (ring.last_open + step) if ring.last_open is not None else (
                    now_ms - max(min_candles, size) * step
                )
                if start_ms <= now_ms - step:
                    fetched = await self._fetcher.fetch_range(
                        symbol, timeframe, start_ms, now_ms - step
                    )
                    new_ones: List[Dict] = []
                    seen = ring.last_open
                    for c in fetched:
                        if seen is None or c["open_time"] > seen:
                            ring.candles.append(c)
                            ring.last_open = c["open_time"]
                            new_ones.append(c)
                    # ✅ R70FIX2 — خزّن الجديد في كاش الماسح (استئناف الإقلاع)
                    if new_ones:
                        await self._write_cache_batch(symbol, timeframe, new_ones)
                    # ✅ R70FIX3 — محاسبة الجلب: كامل (بارد) أم فارق (استئناف)
                    if self._cycle_open:
                        if had_candles:
                            self.cycle_stats["delta"] += 1
                        else:
                            self.cycle_stats["full"] += 1
                        self.cycle_stats["net_new"] += len(new_ones)
                elif ring.candles:
                    # ✅ R70FIX3 — حلقة مُخدومة من المتجر/الكاش بلا شبكة
                    if self._cycle_open:
                        self.cycle_stats["cache_hits"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.debug("radar ring %s %s fetch: %s", symbol, timeframe, exc)
        elif ring.candles and self._cycle_open:
            # ✅ R70FIX3 — حلقة طازجة أصلاً (غير متقادمة): مُخدومة من الذاكرة/
            # الكاش المستأنف بلا أي مسار جلب — تُحسب إصابة كاش كاملة.
            self.cycle_stats["cache_hits"] += 1
        return ring

    def ring_read(self, symbol: str, timeframe: str,
                  limit: int = 500, to_ms: Optional[int] = None) -> List[Dict]:
        ring = self._rings.get((symbol, timeframe))
        if ring is None:
            return []
        out = list(ring.candles)
        if to_ms is not None:
            out = [c for c in out if c["open_time"] <= to_ms]
        if limit and len(out) > limit:
            out = out[-limit:]
        return out

    def ring_staleness_ms(self, symbol: str, timeframe: str) -> Optional[int]:
        ring = self._rings.get((symbol, timeframe))
        if ring is None or ring.last_open is None:
            return None
        return max(0, int(time.time() * 1000) - ring.last_open)

    # ------------------------------------------------------------------
    # كاش شموع الماسح (✅ R70FIX2) — ملك الماسح وحده؛ لا يمس متجر الإنتاج
    # ------------------------------------------------------------------
    async def _read_cache_range(self, symbol: str, timeframe: str,
                                from_ms: int, to_ms: int) -> List[Dict]:
        """قراءة نطاق من كاش الماسح — فشلها غير قاتل (يعود فارغاً)."""
        try:
            maker = r70_session_maker()
            async with maker() as session:
                rows = (await session.execute(
                    select(RadarCandleCache)
                    .where(RadarCandleCache.symbol == symbol,
                           RadarCandleCache.timeframe == timeframe,
                           RadarCandleCache.open_time >= from_ms,
                           RadarCandleCache.open_time <= to_ms)
                    .order_by(RadarCandleCache.open_time.asc())
                )).scalars().all()
            return [
                {"open_time": int(r.open_time), "open": float(r.open),
                 "high": float(r.high), "low": float(r.low),
                 "close": float(r.close), "volume": float(r.volume)}
                for r in rows
            ]
        except Exception:  # noqa: BLE001
            return []

    async def _write_cache_batch(self, symbol: str, timeframe: str,
                                 candles: List[Dict]) -> None:
        """خزّن شموعاً جلبها الماسح في كاشه — upsert ذرّي idempotent.

        ✅ R70FIX3:
          · INSERT ... ON CONFLICT (symbol,timeframe,open_time) DO NOTHING
            بلهجتي postgresql و sqlite — عملية واحدة ذرّية بلا «اقرأ ثم أدخل»:
            لا نافذة سباق أصلاً (تزامن إحياء الكلب/حلقتان متداخلتان = آمن).
          · فشل الكتابة لم يبقَ صامتاً: أول 3 إخفاقات تُسجَّل تحذيراً وكلها
            تُعَدّ في _cache_write_failures الظاهرة في /api/v1/radar/health
            (كانت debug — قد يُفقَد الثبات كله بلا أثر في السجل).
          · لهجات أخرى: مسار احتياطي «اقرأ الناقص ثم أدخل» كما في FIX2.
        """
        try:
            if not candles:
                return
            maker = r70_session_maker()
            rows = [
                {"symbol": symbol, "timeframe": timeframe,
                 "open_time": int(c["open_time"]),
                 "open": float(c["open"]), "high": float(c["high"]),
                 "low": float(c["low"]), "close": float(c["close"]),
                 "volume": float(c.get("volume") or 0.0)}
                for c in candles
            ]
            conflict = ("symbol", "timeframe", "open_time")
            async with maker() as session:
                dialect_name = ""
                try:
                    dialect_name = session.get_bind().dialect.name
                except Exception:  # noqa: BLE001
                    dialect_name = ""
                if dialect_name == "postgresql":
                    from sqlalchemy.dialects.postgresql import insert as d_insert

                    stmt = d_insert(RadarCandleCache).values(rows)
                    stmt = stmt.on_conflict_do_nothing(
                        index_elements=list(conflict))
                    await session.execute(stmt)
                elif dialect_name == "sqlite":
                    from sqlalchemy.dialects.sqlite import insert as d_insert

                    stmt = d_insert(RadarCandleCache).values(rows)
                    stmt = stmt.on_conflict_do_nothing(
                        index_elements=list(conflict))
                    await session.execute(stmt)
                else:
                    times = sorted({r["open_time"] for r in rows})
                    existing = set((await session.execute(
                        select(RadarCandleCache.open_time).where(
                            RadarCandleCache.symbol == symbol,
                            RadarCandleCache.timeframe == timeframe,
                            RadarCandleCache.open_time >= times[0],
                            RadarCandleCache.open_time <= times[-1],
                        )
                    )).scalars().all())
                    missing = [r for r in rows if r["open_time"] not in existing]
                    if missing:
                        session.add_all([RadarCandleCache(**r) for r in missing])
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            # ✅ R70FIX3 — فشل الكتابة مرئي ومعَدّ (لم يبقَ صامتاً)
            self._cache_write_failures += 1
            if self._cache_write_failures <= 3:
                logger.warning(
                    "🛰️ R70 كتابة كاش الماسح فشلت (%s %s): %s (non-fatal — "
                    "تُعَدّ في health.cache.write_failures)",
                    symbol, timeframe, exc,
                )
            else:
                logger.debug("radar cache write %s %s failed (non-fatal)",
                             symbol, timeframe)

    async def _trim_candle_cache(self, days: int = 45) -> None:
        """تقليم كاش الماسح: الأقدم من N يوماً يُحذف (حجم محدود دائماً).

        ✅ R70FIX3 — بعد التقليم يُحدَّث cache_rows_estimate (يُعرض في health)
        ويُسجّل حجم الكاش النهائي في السجل — رؤية كاملة بلا تخمين.
        """
        try:
            cutoff_ms = int(time.time() * 1000) - days * 86_400_000
            maker = r70_session_maker()
            async with maker() as session:
                result = await session.execute(
                    delete(RadarCandleCache).where(
                        RadarCandleCache.open_time < cutoff_ms
                    )
                )
                await session.commit()
                deleted = int(getattr(result, "rowcount", 0) or 0)
                # ✅ R70FIX3 — إحصاء الكاش بعد التقليم (مرئي في health)
                try:
                    total = (await session.execute(
                        select(func.count(RadarCandleCache.id))
                    )).scalar() or 0
                    self.cache_rows_estimate = int(total)
                except Exception:  # noqa: BLE001
                    pass
            if deleted:
                logger.info(
                    "🛰️ R70 قلّم %d شمعة من كاش الماسح (أقدم من %d يوماً) — "
                    "الكاش الآن: %d شمعة",
                    deleted, days, self.cache_rows_estimate,
                )
        except Exception:  # noqa: BLE001
            logger.debug("radar cache trim failed (non-fatal)")

    # ------------------------------------------------------------------
    # الدورة الباردة — تقييم البوابتين (تأهيلاً واستمراراً §4.3)
    # ------------------------------------------------------------------
    async def _cold_loop(self, settings: RadarSettings) -> None:
        while not self._stop_flag.is_set():
            try:
                s = await self.get_settings()
                if not s.engine_enabled:
                    await asyncio.sleep(10.0)
                    continue
                await self._cold_cycle(s)
                self._last_cold_cycle = _utcnow()
                await asyncio.sleep(max(60, int(s.cold_interval_minutes) * 60))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("🛰️ R70 الدورة الباردة فشلت (تُعاد المحاولة)")
                await asyncio.sleep(60.0)

    async def _cold_cycle(self, s: RadarSettings) -> None:
        t0 = time.monotonic()
        # ✅ R70FIX3 — محاسبة دورة نظيفة: جلب كامل/فوارق/إصابات كاش/طلبات شبكة
        # تُصفَّر هنا وتُعرض في سجل الإكمال وفي health — الثبات مرئي رقمياً.
        self.cycle_stats = {
            "full": 0, "delta": 0, "cache_hits": 0, "net_new": 0,
        }
        self._cycle_net0 = int(self._fetcher.chunks_fetched)
        self._cycle_open = True
        # 1) السوق + البلاك ليست (خدمات قراءة مشتركة — لا دمج)
        from app.services import market_catalog

        await market_catalog.startup_refresh()
        bl = await blacklist_service.active_bases()
        maker = r70_session_maker()
        async with maker() as session:
            rows = (await session.execute(
                select(MarketSymbol).where(MarketSymbol.quote == s.quote_asset)
            )).scalars().all()
        universe: List[str] = []
        for r in rows:
            if r.base.upper() in bl:
                continue
            clean, _ = _is_technically_clean(r.base, r.quote, r.status)
            if clean:
                universe.append(r.symbol)
        # 2) الروابط النشطة (وضع الاستيراد) — bound map
        await self.sync_bindings()
        bound_map = await self._bound_map()
        # 3) ضمان صفوف الحالة + تقييم البوابتين
        gate1_len = int(s.gate1_zigzag_length or 226)
        ema_periods = list(s.gate2_ema_periods or [50, 100, 200, 350, 500])
        checked = passed = 0
        async with maker() as session:
            existing = {r.symbol: r for r in (await session.execute(
                select(RadarCoinState)
            )).scalars().all()}
        for sym in universe:
            if self._stop_flag.is_set():
                break
            state = existing.get(sym)
            if state is None:
                state = RadarCoinState(
                    symbol=sym, section="cold",
                    bound=sym in bound_map,
                )
                async with maker() as session:
                    session.add(state)
                    try:
                        await session.commit()
                    except Exception:  # noqa: BLE001
                        await session.rollback()
                existing[sym] = state
            elif state.bound != (sym in bound_map):
                async with maker() as session:
                    row = await session.get(RadarCoinState, sym)
                    if row is not None:
                        row.bound = sym in bound_map
                        await session.commit()
        # 4) تقييم البوابتين (عينة عادلة لكل عملة — باردة للتأهيل وحارة للاستمرار)
        for sym in universe:
            if self._stop_flag.is_set():
                break
            state = existing.get(sym)
            if state is None:
                continue
            self._touch(f"cold:{sym}")
            g1ring = await self._ensure_ring(sym, s.gate1_timeframe)
            g2ring = await self._ensure_ring(sym, s.gate2_htf_timeframe)
            g1 = evaluate_gate1(
                list(g1ring.candles), gate1_len, s.gate1_tolerance_pct
            )
            g2 = evaluate_gate2(
                list(g2ring.candles), ema_periods,
                s.gate2_ordering, s.gate2_min_seats,
            )
            checked += 1
            both = bool(g1["passed"] and g2["passed"])
            if both:
                passed += 1
            now = _utcnow()
            g1_info = {
                "last_high": g1["last_high"], "prev_high": g1["prev_high"],
                "last_low": g1["last_low"], "prev_low": g1["prev_low"],
                "checked_at": _iso(now), "reason": g1["reason"],
            }
            g2_info = {
                "ema_values": g2["ema_values"],
                "checked_at": _iso(now), "reason": g2["reason"],
            }
            async with maker() as session:
                row = await session.get(RadarCoinState, sym)
                if row is None:
                    continue
                row.gate1_passed = bool(g1["passed"])
                row.gate2_passed = bool(g2["passed"])
                row.gate1_info = g1_info
                row.gate2_info = g2_info
                row.last_cold_check_at = now
                row.last_gate_eval_at = now
                was_hot = row.section == "hot"
                # الدخول: البوابتان معاً فقط (قاعدة صارمة §4.4)
                if not was_hot and both:
                    row.section = "hot"
                    row.entered_hot_at = now
                    row.exited_hot_at = None
                    session.add(RadarHotLog(
                        symbol=sym, event="entered_hot",
                        reason="عبور البوابتين معاً (زقزاج HH/HL + رصّة EMA)",
                        gates_snapshot={"gate1": True, "gate2": True},
                    ))
                # المغادرة: فشل أي بوابة أو كسر الهيكل — فوري (§4.5)
                elif was_hot and (not both or g1.get("broke_structure")):
                    reason = (
                        "كسر الهيكل (قاع أدنى أو قمة أدنى)" if g1.get("broke_structure")
                        else f"فشل بوابة: {g1['reason'] if not g1['passed'] else g2['reason']}"
                    )
                    row.section = "cold"
                    row.exited_hot_at = now
                    session.add(RadarHotLog(
                        symbol=sym, event="exited_hot", reason=reason,
                        gates_snapshot={"gate1": bool(g1["passed"]),
                                        "gate2": bool(g2["passed"])},
                    ))
                await session.commit()
            # سجل تقدّم الدورة الباردة (لا مظهر «توقف» أثناء المسح الطويل)
            if checked % 100 == 0:
                logger.info("🛰️ R70 دورة باردة جارية: %d/%d عملة · مؤهل %d · %.0fs",
                            checked, len(universe), passed, time.monotonic() - t0)
        logger.info(
            "🛰️ R70 دورة باردة اكتملت: %d عملة · مؤهل %d · حار %d · %.1fs · "
            "جلب كامل %d · فوارق %d · من الكاش %d · شبكة %d طلب",
            checked, passed,
            sum(1 for r in existing.values() if r.section == "hot"),
            time.monotonic() - t0,
            self.cycle_stats["full"], self.cycle_stats["delta"],
            self.cycle_stats["cache_hits"],
            int(self._fetcher.chunks_fetched) - self._cycle_net0,
        )
        self._cycle_open = False
        # ✅ R70FIX2 — تقليم كاش الماسح بعد كل دورة (حجم محدود دائماً)
        await self._trim_candle_cache()

    # ------------------------------------------------------------------
    # الروابط (جسر C4 — استيراد فقط · تعدد روابط نشطة)
    # ------------------------------------------------------------------
    async def sync_bindings(self) -> Dict[str, Any]:
        """مزامنة الروابط النشطة من جسر التقييم (قراءة فقط — C4)."""
        from app.models.eval_models import StrategyBinding, StrategyBindingCoin

        maker = r70_session_maker()
        async with maker() as session:
            rows = (await session.execute(
                select(StrategyBinding, func.count(StrategyBindingCoin.id))
                .join(StrategyBindingCoin,
                      StrategyBindingCoin.binding_id == StrategyBinding.id,
                      isouter=True)
                .where(StrategyBinding.active.is_(True),
                       StrategyBinding.deleted_at.is_(None))
                .group_by(StrategyBinding.id)
            )).fetchall()
            out: List[Dict[str, Any]] = []
            for b, coins_count in rows:
                coins = (await session.execute(
                    select(StrategyBindingCoin).where(
                        StrategyBindingCoin.binding_id == int(b.id),
                        StrategyBindingCoin.active.is_(True),
                    )
                )).scalars().all()
                out.append({
                    "binding_id": int(b.id),
                    "strategy_name": b.strategy_name,
                    "config_snapshot": b.config_snapshot,
                    "quote_asset": b.quote_asset,
                    "coins": [c.symbol for c in coins],
                    "coins_count": int(coins_count or 0),
                })
        self._bindings_cache = out
        self._last_bindings_sync = _utcnow()
        return {
            "synced": True,
            "bindings_active": len(out),
            "coins": sum(len(b["coins"]) for b in out),
        }

    async def _bound_map(self) -> Dict[str, List[Dict[str, Any]]]:
        """خريطة symbol → [استراتيجياته المستوردة] (من الروابط النشطة)."""
        out: Dict[str, List[Dict[str, Any]]] = {}
        for b in self._bindings_cache:
            spec = extract_live_strategy(b["config_snapshot"])
            spec["strategy_name"] = b["strategy_name"]
            spec["binding_id"] = b["binding_id"]
            for sym in b["coins"]:
                out.setdefault(sym, []).append(spec)
        return out

    # ------------------------------------------------------------------
    # نبضة الحارة — الفاحص (§4.5/§4.6)
    # ------------------------------------------------------------------
    async def _hot_loop(self, settings: RadarSettings) -> None:
        while not self._stop_flag.is_set():
            try:
                s = await self.get_settings()
                if not s.engine_enabled:
                    await asyncio.sleep(10.0)
                    continue
                await self._hot_scan(s)
                self._last_hot_scan = _utcnow()
                await asyncio.sleep(max(30, int(s.hot_scan_interval_minutes) * 60))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("🛰️ R70 نبضة المسح فشلت (تُعاد المحاولة)")
                await asyncio.sleep(30.0)

    async def _hot_scan(self, s: RadarSettings) -> None:
        t0 = time.monotonic()
        maker = r70_session_maker()
        async with maker() as session:
            states = (await session.execute(
                select(RadarCoinState)
            )).scalars().all()
        hot_syms = [r.symbol for r in states if r.section == "hot"]
        # وضع مصدر الفاحص (§4.6)
        if s.scanner_source == "binding":
            await self.sync_bindings()
            bound_map = await self._bound_map()
            if s.scanner_scope == "bound_only":
                targets: Dict[str, List[Dict]] = bound_map
            elif s.scanner_scope == "bound_and_universe":
                all_syms = {r.symbol for r in states}
                targets = {sym: bound_map.get(sym, []) for sym in all_syms}
                targets = {k: v for k, v in targets.items() if v}
            else:  # bound_and_hot (الافتراضي)
                targets = {sym: bound_map.get(sym, []) for sym in hot_syms}
                targets = {k: v for k, v in targets.items() if v}
        else:
            # يدوي — استراتيجية واحدة على الحارة كاملة (§4.6)
            manual_spec = {
                "strategy": s.scanner_manual_strategy_id or "zigzag_fib_e2e_trendy",
                "timeframe": s.gate1_timeframe,
                "param_overrides": None,
                "strategy_name": s.scanner_manual_strategy_id or "manual",
            }
            targets = {sym: [manual_spec] for sym in hot_syms}
        # الإشارات الحية لأعمال غادرت الحارة — تبقى مجدولة حتى نهايتها (§4.5)
        live_signal_syms = set()
        async with maker() as session:
            live_rows = (await session.execute(
                select(RadarSignal.symbol, RadarSignal.strategy).where(
                    RadarSignal.state == "live"
                )
            )).fetchall()
        live_signal_syms = {r[0] for r in live_rows}
        for sym in live_signal_syms:
            if sym not in targets:
                specs = await self._specs_for_symbol(sym)
                if specs:
                    targets[sym] = specs
        scanned = recorded = 0
        for sym, specs in targets.items():
            if self._stop_flag.is_set():
                break
            self._touch(f"hot:{sym}")
            for spec in specs:
                scanned += 1
                recorded += await self._scan_symbol(sym, spec, hot_syms)
        logger.info("🛰️ R70 نبضة مسح: %d فحصاً · %d إشارة جديدة · %.1fs",
                    scanned, recorded, time.monotonic() - t0)

    async def _specs_for_symbol(self, symbol: str) -> List[Dict[str, Any]]:
        """مواصفات الاستراتيجيات المعنية بعملة (من الروابط)."""
        bound_map = await self._bound_map()
        return bound_map.get(symbol, [])

    async def _scan_symbol(self, symbol: str, spec: Dict[str, Any],
                           hot_syms: List[str]) -> int:
        """فحص (عملة × استراتيجية) — نفس دالة الفحص الحي القائمة (P3)."""
        try:
            from app.services.live_strategy_service import evaluate_live_signal

            result = await evaluate_live_signal(
                symbol=symbol, market="crypto",
                timeframe=spec["timeframe"], strategy=spec["strategy"],
                param_overrides=spec.get("param_overrides"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("radar scan %s %s: %s", symbol, spec["strategy"], exc)
            return 0
        has_signal = bool(result.get("has_signal")) and result.get("state") == "active"
        signal = result.get("signal") or {}
        maker = r70_session_maker()
        now = _utcnow()
        # ✅ R70FIX7 — التسمية الموحدة قبل كل الفروع: صفوف الإشارة تُخزن
        # باسم الربط المسماة (strategy_name) لا بالمعرّف الخام — فرع
        # الإبطال كان يقارن بالمعرّف الخام فلا يطابق صفوفه أبداً فتبقى
        # الإشارة «live» بعد موت الاستراتيجية (اكتشاف حي: GMEB/BSPB بعد
        # ضرب الوقف ظلتا live بحمولة مجمّدة منذ آخر تقييم نشط).
        strategy_label = str(spec.get("strategy_name") or spec["strategy"])
        if not has_signal:
            # انتهاء طبيعي؟ (خروج حقيقي — §4.6 حلقة الإشارة)
            if result.get("state") == "invalidated":
                async with maker() as session:
                    rows = (await session.execute(
                        select(RadarSignal).where(
                            RadarSignal.symbol == symbol,
                            RadarSignal.strategy == strategy_label,
                            RadarSignal.timeframe == spec["timeframe"],
                            RadarSignal.state == "live",
                        )
                    )).scalars().all()
                    for r in rows:
                        r.state = "invalidated"
                        r.last_evaluated_at = now
                        r.ended_at = now
                    await session.commit()
                    if rows:
                        await self._clear_coin_last_signal(symbol)
            return 0
        candle_time = int(signal.get("candle_time") or 0)
        price = float(signal.get("price") or 0.0)
        if not candle_time or price <= 0:
            return 0
        # سجل المكتوم تشخيصياً — إشارة موجودة والعملة خارج الحارة (§4.10 shadow)
        if symbol not in hot_syms:
            async with maker() as session:
                session.add(RadarShadowLog(
                    symbol=symbol, gate="hot_section",
                    reason="إشارة موجودة والعملة خارج الحارة (مكتومة بوابات)",
                    payload={"strategy": spec["strategy"],
                             "candle_time": candle_time},
                ))
                await session.commit()
        # C8 — UNIQUE(symbol, strategy, timeframe, signal_candle_time)
        # (strategy_label معرّف أعلاه — R70FIX7)
        async with maker() as session:
            existing = (await session.execute(
                select(RadarSignal).where(
                    RadarSignal.symbol == symbol,
                    RadarSignal.strategy == strategy_label,
                    RadarSignal.timeframe == spec["timeframe"],
                    RadarSignal.signal_candle_time == candle_time,
                )
            )).scalar_one_or_none()
            if existing is not None:
                existing.last_evaluated_at = now
                existing.payload = result
                await session.commit()
                return 0
            # إشارة أحدث تحل سابقتها (superseded — §4.7)
            older = (await session.execute(
                select(RadarSignal).where(
                    RadarSignal.symbol == symbol,
                    RadarSignal.strategy == strategy_label,
                    RadarSignal.timeframe == spec["timeframe"],
                    RadarSignal.state == "live",
                    RadarSignal.signal_candle_time < candle_time,
                )
            )).scalars().all()
            for r in older:
                r.state = "superseded"
                r.ended_at = now
                r.last_evaluated_at = now
            # ✅ R70FIX9 — إشارة وُلدت متقادمة (اكتشاف متأخر بشمعتين+ —
            # حادثة PDDBUSDT بالضبط: لمسة 0.618 عمرها 8.6 يوم عبرت بوابة
            # السيولة متأخرة فخُزنت كأنها جديدة): تُخزَّن للتوثيق بحالة
            # invalidated منذ ولادتها — لا تُبث، ولا تُعرض صالحة، ولا
            # ينظر إليها أحد، ولا تفتح صفحة إشعارات أمر جديدة.
            birth_age = signal_candle_age(candle_time, spec["timeframe"])
            born_stale = birth_age is not None and birth_age > SIGNAL_MAX_CANDLE_LAG
            session.add(RadarSignal(
                symbol=symbol, strategy=strategy_label,
                timeframe=spec["timeframe"],
                signal_candle_time=candle_time,
                type=str(signal.get("side") or "entry"),
                price=price,
                state="invalidated" if born_stale else "live",
                payload=({**result, "invalidation": {
                    "reason": "stale_at_birth",
                    "candle_age": birth_age,
                    "max_lag": SIGNAL_MAX_CANDLE_LAG,
                    "rule": "اكتشاف متأخر — نافذة الشمعة التالية كانت منقضية "
                           "قبل التخزين (R70FIX9 — قرار المالك)",
                }} if born_stale else result),
                first_seen_at=now, last_evaluated_at=now,
                ended_at=now if born_stale else None,
            ))
            await session.commit()
            if born_stale:
                logger.warning(
                    "🛰️ R70 إشارة متقادمة عند الولادة: %s · %s — شمعتها قبل "
                    "%d شمعة (اكتشاف متأخر): خُزنت invalidated ولا تُبث",
                    symbol, strategy_label, birth_age)
                return 0
        # آخر إشارة حية للعملة — للعرض بجوارها (§4.5 إلزامي)
        live_sig = {
            "symbol": symbol, "strategy": strategy_label,
            "timeframe": spec["timeframe"],
            "type": str(signal.get("side") or "entry"),
            "price": price, "state": "live",
            "signal_candle_time": candle_time,
            "discovered_at": _iso(now),
            "age_minutes": 0,
            "payload": result,
        }
        async with maker() as session:
            row = await session.get(RadarCoinState, symbol)
            if row is not None:
                row.last_signal = live_sig
                row.last_hot_scan_at = now
                await session.commit()
        from app.services.notifications_service import notify

        await notify(
            "radar", "new_signal", "info",
            f"إشارة جديدة: {symbol} · {strategy_label}",
            body=f"السعر {price} · الشمعة {candle_time}",
            payload={"target": {"lab": "radar", "tab": "signals",
                                "params": {"symbol": symbol}}},
        )
        return 1

    async def _sweep_stale_signals(self) -> int:
        """✅ R70FIX9 — إبطال الإشارات المتقادمة من المصدر (كل 10 ثوان).

        أي إشارة live تجاوز عمر شمعتها نافذة الشمعة التالية (تأخر شمعتين+)
        تُبطَل هنا نهائياً: state=invalidated + ended_at + سبب موثّق في
        الحمولة. التنفيذ ممنوع أصلاً من جهة المنفّذ (البابة signal_freshness
        في risk_gate — دفاع في عمق)، وهذا التنظيف يجعل الحقيقة ظاهرة لكل
        القراء (البث الحي/المعلقة/الواجهة) فلا يبقى النظام ينظر إليها.
        الإشارات التي تعذّر حساب عمرها (فريم غير مدعوم) تُترك لمصيرها
        الأصلي (لا تُمس) — حارس المنفّذ يعاملها غير صالحة احتياطاً.
        """
        now_ms = int(time.time() * 1000)
        now = _utcnow()
        maker = r70_session_maker()
        swept: List[Tuple[str, str, int]] = []
        async with maker() as session:
            rows = (await session.execute(
                select(RadarSignal).where(RadarSignal.state == "live")
            )).scalars().all()
            for r in rows:
                age = signal_candle_age(r.signal_candle_time, r.timeframe, now_ms)
                if age is None or age <= SIGNAL_MAX_CANDLE_LAG:
                    continue
                r.state = "invalidated"
                r.ended_at = now
                r.last_evaluated_at = now
                payload = dict(r.payload or {})
                payload["invalidation"] = {
                    "reason": "stale_candle_lag",
                    "candle_age": age,
                    "max_lag": SIGNAL_MAX_CANDLE_LAG,
                    "invalidated_at": _iso(now),
                    "rule": "نافذة الشمعة التالية فقط — تأخر شمعتين = "
                            "إبطال نهائي (R70FIX9 — قرار المالك)",
                }
                r.payload = payload
                swept.append((r.symbol, str(r.strategy), int(r.signal_candle_time)))
            if swept:
                await session.commit()
        if not swept:
            return 0
        # نظافة العرض: آخر إشارة «حيّة» معروضة بجوار العملة تسقط إن كانت
        # هي نفسها التي أُبطلت الآن (§4.5 — لا عرض لإشارة ميتة كحيّة)
        async with maker() as session:
            for sym, strat, ct in swept:
                row = await session.get(RadarCoinState, sym)
                if row is None or not row.last_signal:
                    continue
                ls = dict(row.last_signal or {})
                if (ls.get("signal_candle_time") == ct
                        and ls.get("strategy") == strat):
                    row.last_signal = None
            await session.commit()
        logger.info(
            "🛰️ R70 إبطال متقادم: %d إشارة (نافذة الشمعة التالية انقضت)",
            len(swept))
        return len(swept)

    async def _clear_coin_last_signal(self, symbol: str) -> None:
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(RadarCoinState, symbol)
            if row is not None:
                row.last_signal = None
                await session.commit()

    # ------------------------------------------------------------------
    # الحالة (R01/R02)
    # ------------------------------------------------------------------
    def health(self) -> Dict[str, Any]:
        now = _utcnow()
        return {
            "engine": {
                "running": bool(self._thread is not None and self._thread.is_alive()),
                "uptime_seconds": int((now - (self.started_at or now)).total_seconds()),
                "watchdog": {
                    "alive": bool(self._watchdog is not None and self._watchdog.is_alive()),
                    "revives": self.revives,
                    "last_beat_at": _iso(datetime.fromtimestamp(self.last_beat, tz=timezone.utc))
                    if self.last_beat else None,
                    "busy_note": self.busy_note or None,
                },
            },
            # ✅ R70FIX3 — ثبات الماسح مرئي رقمياً: حجم الكاش + فشل الكتابة +
            # محاسبة آخر دورة (كامل/فوارق/كاش/شبكة) — تشخيص فوري من الواجهة.
            "cache": {
                "rows_estimate": self.cache_rows_estimate,
                "write_failures": self._cache_write_failures,
            },
            "last_cycle": dict(self.cycle_stats),
            "broadcast": {
                "mode": "rest",
                "last_frame_age_ms": self.ring_staleness_ms(
                    next(iter(self._rings))[0], next(iter(self._rings))[1]
                ) if self._rings else None,
                "symbols": len({k[0] for k in self._rings}),
            },
            "budget": {
                "used_weight": self._fetcher.gate.used_weight,
                "limit_weight": self._fetcher.gate.rpm * 5,
                "window_seconds": 60,
            },
            "version": VERSION,
        }

    async def status(self) -> Dict[str, Any]:
        maker = r70_session_maker()
        async with maker() as session:
            states = (await session.execute(
                select(RadarCoinState)
            )).scalars().all()
            live_signals = (await session.execute(
                select(func.count()).where(RadarSignal.state == "live")
            )).scalar() or 0
        s = await self.get_settings()
        cold = sum(1 for r in states if r.section == "cold")
        hot = sum(1 for r in states if r.section == "hot")
        bound = sum(1 for r in states if r.bound)
        adopted = len(states) - bound
        return {
            "counts": {
                "cold": cold, "hot": hot,
                "live_signals": int(live_signals),
                "bound_coins": bound, "adopted_coins": adopted,
            },
            "last_cold_cycle_at": _iso(self._last_cold_cycle),
            "last_hot_scan_at": _iso(self._last_hot_scan),
            "intervals": {
                "cold_minutes": int(s.cold_interval_minutes),
                "hot_minutes": int(s.hot_scan_interval_minutes),
            },
            "scanner": {
                "source": s.scanner_source,
                "scope": s.scanner_scope,
                "manual_strategy_id": s.scanner_manual_strategy_id,
            },
            "quote_asset": s.quote_asset,
            "staleness": {
                "broadcast_age_ms": None,
                "level": "fresh" if self._rings else "stale",
            },
        }


#: المثال الوحيد للماسح (خيطه المشرف يُدار من دورة حياة التطبيق)
radar = RadarSupervisor()
