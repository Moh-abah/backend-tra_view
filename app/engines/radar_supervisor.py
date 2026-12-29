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
from app.services.radar_gates import (  # ✅ RADAR-RM1-2545
    LEGACY_PROFILE,
    RM1_EMA_BASE,
    RM1_EMA_MODE,
    RM1_LMR_PARAMS,
    RM1_LL_PARAMS,
    RM1_PROFILE,
    RM1_RISK_PROFILE,
    RM1_STRATEGY_LABEL,
    RM1_TIMEFRAME,
    evaluate_gate1,
    evaluate_gate2,
    evaluate_rm1_gate1_ll,
    evaluate_rm1_gate2_ema_price,
    evaluate_rm1_hot_funnel,
    rm1_trailing_reclaim_defaults,
)
from app.services.r70_db import r70_session_maker
from app.services.signal_freshness import (
    SIGNAL_MAX_CANDLE_LAG,
    signal_candle_age,
)

logger = logging.getLogger(__name__)

VERSION = "r70-radar-1.7.0-rm1-2545"

# ✅ LIVE-SYNC1 (2026-11-27) — بوابة سيولة الماسح الحية:
# أدنى حجم تسعير (دولار/٢٤س) لقبول بث إشارة حية — من شموع حلقة فريم
# المسح نفسها (بلا طلبات إضافية). عطّلها بـ 0. الافتراضي 100k$.
import os as _os

try:
    R70_RADAR_MIN_QUOTE_VOL_24H = float(
        _os.environ.get("R70_RADAR_MIN_QUOTE_VOL_24H", "100000") or 0)
except (TypeError, ValueError):
    R70_RADAR_MIN_QUOTE_VOL_24H = 100000.0

# ✅ STABLECOIN-BAN1: حظر دائم للعملات المستقرة والعملات الورقية المربوطة ($1/EUR)
# حتى لا تدخل الحارة أبداً ولا تهدر مراكز أو عمولات (مثل USDCUSDT وRWUSDUSDT وUUSDT).
_STABLECOIN_BAN_BASES: Set[str] = {
    "USDC", "FDUSD", "TUSD", "USDP", "BUSD", "DAI", "USDD", "USDE",
    "RWUSD", "RLUSD", "BFUSD", "XUSD", "USD1", "PYUSD", "GUSD", "USDJ",
    "FRAXUSD", "EURI", "EUR", "AEUR", "GBP", "AUD", "TRY", "BRL",
    "ARS", "PLN", "RON", "ZAR", "UAH", "U",
}


def _is_banned_stablecoin(symbol: str, quote: str = "USDT") -> bool:
    s = str(symbol or "").upper().strip()
    q = str(quote or "USDT").upper().strip()
    base = s[:-len(q)] if (q and s.endswith(q) and len(s) > len(q)) else s
    return base in _STABLECOIN_BAN_BASES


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
    """من config_snapshot الربط → مواصفات الفحص الحي (§4.6 — بلا إعادة كتابة).

    ✅ LIVE-SYNC1: تعيد التكوين الكامل حرفياً (strategy_config) + العائلة
    (source_family) — الوضع الحرفي (verbatim) في live_strategy_service يبني
    نافذته من التكوين الكامل بدل العائلة المختزلة (أمر المالك 2026-11-27:
    «يجب أن تكون الإشارات مطابقة بت-بت حرفياً»).
    """
    cfg = config_snapshot or {}
    timeframe = str(cfg.get("timeframe") or "15m")
    strategy_config = cfg.get("strategy_config") or {}
    indicators = (strategy_config.get("indicators")) or []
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
    return {
        "strategy": strategy, "timeframe": timeframe,
        "param_overrides": overrides or None,
        # ✅ LIVE-SYNC1 — التكوين الكامل حرفياً + العائلة (الوضع الحرفي)
        "strategy_config": strategy_config,
        "source_family": strategy,
    }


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

        # ✅ HOT-DEDICATED-FETCHER1: بوابة جلب مستقلة للمسح الحار (360 rpm)
        # منفصلة تماماً عن بوابة الدورة الباردة (240 rpm) — المجموع 20% فقط من حد بايننس
        # حتى لا تقف العملات الحارة في طابور الـ 500 عملة باردة أبداً!
        self._fetcher = BinanceEngine(rpm=240)
        # ✅ HOT-SNIPER-TURBO2: بوابة جلب الحار 1000 rpm (33% سقف آمن = 2000 weight/min مع Keep-Alive)
        self._hot_fetcher = BinanceEngine(rpm=1000)
        # ✅ HOT-SNIPER-TURBO2: مؤشر دوران Tier-2 + مُنظّم الترقية السريعة (60ث)
        self._tier2_cursor: int = 0
        self._last_fast_promote_mono: float = 0.0
        # ✅ GATE1-RAM-CACHE1: كاش نافذة بوابة 1 (5000 شمعة 15m) بالرام + إلحاق تدريجي لشمعة واحدة كل 15د
        self._gate1_window_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        # ✅ NO-OLDER-RING-MEM1: ذاكرة سلبية 6س للعملات الحديثة (بلا تاريخ أقدم) تمنع إعادة سحب 1d/3d/4h/1h كل دقيقة!
        self._ring_no_older_until: Dict[Tuple[str, str], float] = {}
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
        # ✅ GATE1-WINDOW — الذاكرة السلبية لرأس نافذة بوابة ١ (6 ساعات):
        # «الرمز لا يملك تاريخاً أقدم» حقيقة تُتعلّم مرة — لا يُعاد سؤال
        # بايننس عنها كل دورة. ⚠️ درس GATE1-WINDOW: الغياب ≠ قِدَم — لا
        # get(sym, 0.0) أبداً (كان يتخطى الفالباك أول 6 ساعات بعد الإقلاع).
        self._gate1_no_history_until: Dict[str, float] = {}
        self.cycle_stats["gate1_read_errors"] = 0
        self._gate1_min_used: int = 10 ** 9
        # ✅ RADAR-RM1-2545 — صدى الوضع لـ health (بلا استعلام إضافي)
        self._last_profile_echo: str = LEGACY_PROFILE
        # ✅ GATE1-WINDOW — الذاكرة السلبية لرأس نافذة بوابة ١ (6 ساعات):
        # «الرمز لا يملك تاريخاً أقدم» حقيقة تُتعلّم مرة — لا يُعاد سؤال
        # بايننس عنها كل دورة. ⚠️ درس GATE1-WINDOW: الغياب ≠ قِدَم — لا
        # get(sym, 0.0) (كان يتخطى الفالباك أول 6 ساعات بعد الإقلاع).
        self._gate1_no_history_until: Dict[str, float] = {}
        self.cycle_stats["gate1_read_errors"] = 0
        self._gate1_min_used: int = 10 ** 9
        # ✅ R70FIX1 — حارس إقلاع عابر للعمليات (محرك واحد عبر كل عمال uvicorn)
        self._boot_guard = EngineBootGuard("radar", RADAR_ENGINE_LOCK_KEY)

    # ------------------------------------------------------------------
    # إدارة الخيط والكلب
    # ------------------------------------------------------------------
    async def _ensure_schema_boot(self) -> None:
        try:
            from app.services.r70_db import ensure_radar_schema_once

            await ensure_radar_schema_once()
        except Exception:  # noqa: BLE001
            pass

    def start(self) -> bool:
        # ✅ RADAR-RM1-2545 — هجرة الأعمدة الجديدة قبل أول قراءة إعدادات
        try:
            import asyncio as _aio

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None and loop.is_running():
                loop.create_task(self._ensure_schema_boot())
            else:
                _aio.run(self._ensure_schema_boot())
        except Exception:  # noqa: BLE001 — الهجرة idempotent: لا تمنع الإقلاع
            pass
        if self._thread is not None and self._thread.is_alive():
            return False
        # ✅ R70-AUTO-TAKEOVER1 — محرك واحد فقط عبر كل العمال؛ والعامل الآخر يفعّل مراقب
        # استحواذ ذاتي كل 5ث (نفس liquidity_auto) بحيث لو تعثّر أو أُعيد تشغيل العامل الأول
        # يستلم هذا العامل الماسح تلقائياً خلال ثوانٍ دون أي توقف أبداً!
        if not hasattr(self, "_standby_stop"):
            self._standby_stop = threading.Event()
        if not hasattr(self, "_standby_thread"):
            self._standby_thread = None
        if not self._boot_guard.try_acquire():
            self._standby_stop.clear()
            if self._standby_thread is None or not self._standby_thread.is_alive():
                self._standby_thread = threading.Thread(
                    target=self._standby_takeover_loop,
                    name="r70-radar-standby",
                    daemon=True,
                )
                self._standby_thread.start()
            logger.info(
                "🛰️ R70 محرك الماسح يعمل في عامل آخر — تفعيل مراقب الاستحواذ الذاتي (يقلع تلقائياً عند تحرر القفل)"
            )
            return True
        self._launch_supervisor_threads()
        return True

    def _launch_supervisor_threads(self) -> None:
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

    def _standby_takeover_loop(self) -> None:
        while not self._standby_stop.wait(5.0):
            if self._thread is not None and self._thread.is_alive():
                return
            try:
                if self._boot_guard.try_acquire():
                    logger.warning(
                        "🛰️ R70 الاستحواذ الذاتي نجح — تحرر القفل وأقلع محرك الماسح هنا تلقائياً!"
                    )
                    self._launch_supervisor_threads()
                    return
            except Exception:  # noqa: BLE001
                logger.debug("r70-radar-standby check failed", exc_info=True)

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

    # ✅ GATE1-WINDOW (2026-11-29) — نافذة بوابة ١ الكبرى: آلة LuxAlgo لا
    # تسجل محوراً إلا عند انقلاب النظام والعملة الصاعدة تبقى بنظام واحد
    # آلاف الشموع — 1400 شمعة أعطت 155/500 null بلا سبب. الحل: نافذة
    # كبيرة تُبنى بدمج بلا تكرار (حلقة الماسح ← متجر الإنتاج قراءة فقط
    # ← كاش الماسح ← بايننس للرأس الناقص فقط) — قابلة للضبط بلا نشر.
    GATE1_WINDOW_CANDLES = 5000
    GATE1_WINDOW_ENV = "R70_RADAR_GATE1_WINDOW"
    GATE1_WINDOW_NEG_MEM_SEC = 6 * 3600.0

    def _gate1_window_target(self) -> int:
        """حجم نافذة بوابة ١ الفعلي — env ضمن 1400..15000 (قرار تشغيلي)."""
        try:
            v = int(float(_os.environ.get(self.GATE1_WINDOW_ENV) or self.GATE1_WINDOW_CANDLES))
        except (TypeError, ValueError):
            v = self.GATE1_WINDOW_CANDLES
        return max(1400, min(15000, v))

    async def _gate1_window(
        self, symbol: str, s: RadarSettings, fetcher=None, *, use_ram_cache: bool = False
    ) -> Dict[str, Any]:
        """✅ GATE1-WINDOW — نافذة شموع كبرى لبوابة ١ بلا تكرار ولا نامية.

        الدمج (الأحدث يكسب): حلقة الماسح ← متجر الإنتاج (قراءة فقط §4.9)
        ← كاش الماسح ← بايننس للرأس الناقص فقط (يُخزّن بالكاش فوراً).
        حارس المغلقة فقط: open_time > now-step تُستبعد (لا repaint — نفس
        عقد live). فشل أي مصدر = عدّاد gate1_read_errors (لا ابتلاع صامت)
        — والرمز الذي أثبت بايننس أنه بلا تاريخ أقدم يُتخطى في الفالباك
        6 ساعات (ذاكرة سلبية: الغياب ≠ قِدَم).
        """
        tf = s.gate1_timeframe
        step = candle_store.tf_ms(tf)
        target = self._gate1_window_target()
        now_ms = int(time.time() * 1000)
        closed_until = now_ms - step  # حارس المغلقة فقط
        closed_bucket = (closed_until // step) * step
        from_ms = closed_until - target * step

        # ✅ GATE1-RAM-CACHE2 — سرعة فائقة للماسح الحار فقط (لا يُطردها _cold_cycle ولا تكسرها فجوات الأسهم!)
        _cache_key = (symbol, tf)
        _cached = self._gate1_window_cache.get(_cache_key) if use_ram_cache else None
        if _cached is not None:
            if _cached.get("closed_bucket") == closed_bucket and _cached.get("target") == target:
                return _cached["result"]
            # إلحاق تدريجي للشمعة/الشموع المغلقة الجديدة من حلقة الماسح بدون قراءة 5000 صف من DB
            # (يعمل أيضاً مع الأسهم المرمّزة *BUSDT التي تتوقف خارج ساعات التداول لأكثر من ساعة!)
            _ring_inc = self._rings.get((symbol, tf))
            _prev_last = int(_cached.get("last_open") or 0)
            if _ring_inc is not None and _ring_inc.candles and _prev_last > 0:
                _new_closed = [
                    dict(c) for c in _ring_inc.candles
                    if _prev_last < int(c.get("open_time") or 0) <= closed_until
                ]
                if _new_closed:
                    _prev_list = _cached["result"]["candles"]
                    _comb = (_prev_list + _new_closed)[-target:]
                    _res_inc = {
                        "candles": _comb,
                        "window_candles": target,
                        "candles_used": len(_comb),
                        "sources": list(_cached["result"].get("sources") or ["scanner_ring"]),
                        "read_errors": 0,
                    }
                    self._gate1_window_cache[_cache_key] = {
                        "closed_bucket": closed_bucket,
                        "target": target,
                        "last_open": int(_comb[-1]["open_time"]),
                        "result": _res_inc,
                    }
                    return _res_inc
                # لم تُغلق شمعة جديدة في الحلقة بعد (مثلاً سوق الأسهم مغلق) — نُعيد الكاش الحالي فوراً!
                _cached["closed_bucket"] = closed_bucket
                return _cached["result"]

        sources: List[str] = []
        read_errors = 0
        merged: Dict[int, Dict] = {}
        # (1) حلقة الماسح (الأحدث)
        try:
            ring = self._rings.get((symbol, tf))
            if ring is not None and ring.candles:
                for c in ring.candles:
                    t = int(c.get("open_time") or 0)
                    if from_ms <= t <= closed_until:
                        merged[t] = dict(c)
                if merged:
                    sources.append("scanner_ring")
        except Exception:  # noqa: BLE001
            read_errors += 1
        # (2) متجر الإنتاج (قراءة فقط §4.9)
        try:
            rows = await candle_store.read_range(symbol, tf, from_ms, closed_until)
            added_store = 0
            for c in rows or []:
                t = int(c.get("open_time") or 0)
                if from_ms <= t <= closed_until and t not in merged:
                    merged[t] = {"open_time": t, "open": float(c["open"]),
                                 "high": float(c["high"]),
                                 "low": float(c["low"]),
                                 "close": float(c["close"]),
                                 "volume": float(c.get("volume") or 0.0)}
                    added_store += 1
            if added_store:
                sources.append("prod_store")
        except Exception:  # noqa: BLE001
            read_errors += 1
        # (3) كاش الماسح الخاص
        try:
            cache_rows = await self._read_cache_range(
                symbol, tf, from_ms, closed_until)
            added_cache = 0
            for c in cache_rows or []:
                t = int(c.get("open_time") or 0)
                if t not in merged:
                    merged[t] = dict(c)
                    added_cache += 1
            if added_cache:
                sources.append("radar_cache")
        except Exception:  # noqa: BLE001
            read_errors += 1
        # (4) بايننس للرأس الناقص فقط (+ تخزين بالكاش + ذاكرة سلبية 6س)
        need_head = bool(not merged) or (
            min(merged) - from_ms > 2 * step if merged else True)
        if need_head:
            mono = time.monotonic()
            until = self._gate1_no_history_until.get(symbol)
            if until is None or mono >= until:
                try:
                    _fx = fetcher or self._fetcher
                    fetched = await _fx.fetch_range(
                        symbol, tf, from_ms, closed_until)
                    new_ones = []
                    for c in fetched or []:
                        t = int(c.get("open_time") or 0)
                        if from_ms <= t <= closed_until and t not in merged:
                            merged[t] = dict(c)
                            new_ones.append(c)
                    if new_ones:
                        sources.append("binance_head")
                        await self._write_cache_batch(symbol, tf, new_ones)
                    if 0 < len(merged) < target * 0.6:
                        # رأس قصير رغم طلب النافذة كاملة ⇒ لا تاريخ أقدم
                        self._gate1_no_history_until[symbol] = (
                            mono + self.GATE1_WINDOW_NEG_MEM_SEC)
                except Exception:  # noqa: BLE001
                    read_errors += 1
        # (5) ✅ GATE1-TAIL-FRESH1 (إصلاح فادح — سبب تفويت ARKUSDT +225%!):
        # الفحص (4) كان يفحص الرأس القديم فقط (min(merged)) ويتجاهل الذيل
        # الحديث (max(merged))، فكانت العملات الباردة تُفحص بشموع قديمة من
        # الكاش بسعر قديم رغم انفجارها! الآن: إذا كانت أحدث شمعة مغلقة ناقصة
        # (closed_until - max(merged) >= step) نجلب الذيل الناقص فوراً من بايننس
        # ونحدّث الحلقة والكاش.
        need_tail = (not merged) or ((closed_until - max(merged)) >= step)
        if need_tail:
            tail_from = (max(merged) + step) if merged else from_ms
            try:
                _fx = fetcher or self._fetcher
                fetched_tail = await _fx.fetch_range(
                    symbol, tf, tail_from, closed_until)
                tail_new = []
                for c in fetched_tail or []:
                    t = int(c.get("open_time") or 0)
                    if from_ms <= t <= closed_until and t not in merged:
                        merged[t] = dict(c)
                        tail_new.append(c)
                if tail_new:
                    sources.append("binance_tail")
                    await self._write_cache_batch(symbol, tf, tail_new)
                    try:
                        ring = self._rings.get((symbol, tf))
                        if ring is not None:
                            seen = ring.last_open
                            for c in sorted(
                                tail_new,
                                key=lambda x: int(x.get("open_time") or 0),
                            ):
                                ct = int(c.get("open_time") or 0)
                                if seen is None or ct > seen:
                                    ring.candles.append(c)
                                    ring.last_open = ct
                                    seen = ct
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                read_errors += 1
        if read_errors:
            self.cycle_stats["gate1_read_errors"] = (
                self.cycle_stats.get("gate1_read_errors", 0) + read_errors)
        ordered = [merged[t] for t in sorted(merged)]
        if ordered:
            self._gate1_min_used = min(self._gate1_min_used, len(ordered))
        _res_full = {
            "candles": ordered,
            "window_candles": target,
            "candles_used": len(ordered),
            "sources": sources,
            "read_errors": read_errors,
            "short_history": bool(0 < len(ordered) < target * 0.6),
        }
        if ordered and use_ram_cache:
            # ✅ HOT-SNIPER-TURBO2: رفع سقف كاش بوابة 1 من 250 → 1000 لمنع طرد FIFO عندما تتجاوز الحارة 300+ عملة!
            if len(self._gate1_window_cache) >= 1000 and _cache_key not in self._gate1_window_cache:
                try:
                    self._gate1_window_cache.pop(next(iter(self._gate1_window_cache)))
                except Exception:
                    pass
            self._gate1_window_cache[_cache_key] = {
                "closed_bucket": closed_bucket,
                "target": target,
                "last_open": int(ordered[-1]["open_time"]),
                "result": _res_full,
            }
        return _res_full

    def _ring_size_for(self, timeframe: str, settings) -> int:
        return (self.SCAN_RING_SIZE if timeframe == settings.gate1_timeframe
                else self.HTF_RING_SIZE)

    # ------------------------------------------------------------------
    # ✅ RADAR-RM1-2545 — وضع الماسح + أحجام حلقات الوضع الجديد
    # ------------------------------------------------------------------
    _last_profile_echo: str = LEGACY_PROFILE

    def _profile_of(self, s) -> str:
        """وضع الماسح من الإعدادات (rm1_2545 افتراضياً بعد الهجرة)."""
        prof = str(getattr(s, "radar_profile", None) or LEGACY_PROFILE)
        prof = prof if prof in (RM1_PROFILE, LEGACY_PROFILE) else LEGACY_PROFILE
        self._last_profile_echo = prof
        return prof

    #: حلقات الوضع الجديد: 1m (p200 يحتاج ~1200) · 1h=800 (EMA200+RSI) ·
    #: 4h=220 · 1d=200 (إحماء 180 يوماً) · 3d=80 (إحماء 240 يوماً)
    # ✅ HOT-SNIPER-TURBO2 + TITAN-1W-RING1 + TITAN-OMEGA4-WINDOWS1 + RM1-OMEGA-D1-240:
    # 1m=3500 (2.43 يوم) · 1h=800 · 4h=220 · 1d=240 (توحيد كامل مع الباك-تست وRSI 3D) · 3d=120 · 1w=100
    RM1_RING_SIZES = {"1m": 3500, "1h": 800, "4h": 220, "1d": 240, "3d": 120, "1w": 100}

    def _ring_size_for_rm1(self, timeframe: str, s) -> int:
        if timeframe == s.gate1_timeframe:
            return self.SCAN_RING_SIZE  # 15m — النافذة الكبرى تكمّلها _gate1_window
        return self.RM1_RING_SIZES.get(timeframe, self.HTF_RING_SIZE)

    async def _ensure_ring(self, symbol: str, timeframe: str,
                           min_candles: Optional[int] = None,
                           fetcher=None,
                           settings: Optional[RadarSettings] = None) -> _CandleRing:
        self._touch(f"ring:{symbol}:{timeframe}")
        s = settings if settings is not None else await self.get_settings()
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
                    _fx = fetcher or self._fetcher
                    fetched = await _fx.fetch_range(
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
                    elif ring.candles and timeframe == "15m":
                        # سهم/عملة متوقفة التداول مؤقتاً — لا نُعيد ضرب بايننس كل دقيقة (هدنة 3 دقائق)
                        ring.last_fetch_mono = time.monotonic() + 180.0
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

                    # ✅ PG-CHUNK-32K1: asyncpg يرفض > 32,767 معاملاً في استعلام واحد
                    # (5000 شمعة × 9 أعمدة = 45,000!) — التجزئة على 1000 صف = 9,000 معامل فقط.
                    for i in range(0, len(rows), 1000):
                        chunk = rows[i:i + 1000]
                        stmt = d_insert(RadarCandleCache).values(chunk)
                        stmt = stmt.on_conflict_do_nothing(
                            index_elements=list(conflict))
                        await session.execute(stmt)
                elif dialect_name == "sqlite":
                    from sqlalchemy.dialects.sqlite import insert as d_insert

                    for i in range(0, len(rows), 1000):
                        chunk = rows[i:i + 1000]
                        stmt = d_insert(RadarCandleCache).values(chunk)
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

    async def _trim_candle_cache(self, days: int = 60) -> None:
        """تقليم كاش الماسح: الأقدم من N يوماً يُحذف (حجم محدود دائماً).

        ✅ GATE1-WINDOW — 45 → 60 يوماً: نافذة 5000×15m ≈ 52 يوماً يجب أن
        تبقى مغطاة وإلا أُعيد جلب الرأس من بايننس كل دورة باردة.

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
                # ✅ COLD-CONTINUOUS-5M1: في وضع rm1_2545 لا ننام 60 دقيقة بين الدورات!
                # السقف 5 دقائق فقط (بين إغلاقات 15m الجلب = 0 طلب، وعند إغلاق 15m
                # يُحدَّث كامل الـ 512 عملة خلال ~1.7 دقيقة بـ GATE1-TAIL-FRESH1).
                _cold_min = int(s.cold_interval_minutes)
                if self._profile_of(s) == RM1_PROFILE and _cold_min > 5:
                    _cold_min = 5
                await asyncio.sleep(max(60, _cold_min * 60))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("🛰️ R70 الدورة الباردة فشلت (تُعاد المحاولة)")
                await asyncio.sleep(60.0)

    async def _cold_cycle(self, s: RadarSettings) -> None:
        # ✅ RADAR-RM1-2545 — مفتاح الوضع: القمع السداسي أو الوضع القديم
        if self._profile_of(s) == RM1_PROFILE:
            return await self._cold_cycle_rm1(s)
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
        from app.services.indicators.v46_guards import is_tokenized_stock_busdt
        _excl_stocks = bool(getattr(s, "exclude_tokenized_stocks_enabled", False))
        universe: List[str] = []
        for r in rows:
            if r.base.upper() in bl or r.base.upper() in _STABLECOIN_BAN_BASES:
                continue
            if _excl_stocks and is_tokenized_stock_busdt(r.symbol):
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
            # ✅ GATE1-WINDOW — تقييم بوابة ١ على النافذة الكبرى (لا حلقة
            # 1400): المحاور الحديثة مستقلة عن بداية النافذة (مثبت بت-بت
            # على 3000/5000/8000/11520/15000) — والعملة الصاعدة تبقى بنظام
            # واحد آلاف الشموع فتحتاج انقلابات نظام مغطاة.
            g1w = await self._gate1_window(sym, s)
            g2ring = await self._ensure_ring(sym, s.gate2_htf_timeframe)
            g1 = evaluate_gate1(
                g1w["candles"], gate1_len, s.gate1_tolerance_pct
            )
            # خرائط السبب بمفردات المالك (ok | hh_hl_failed |
            # insufficient_pivots | no_candles) + تشخيص النافذة
            _g1_reason_map = {
                "hh_and_hl": "ok",
                "lower_low": "hh_hl_failed", "lower_high": "hh_hl_failed",
                "lower_low_and_lower_high": "hh_hl_failed",
                "structure_not_confirmed": "hh_hl_failed",
                "insufficient_pivots": "insufficient_pivots",
            }
            g1["reason"] = _g1_reason_map.get(str(g1.get("reason")), "no_candles")
            g1["candles_used"] = g1w["candles_used"]
            g1["window_candles"] = g1w["window_candles"]
            g1["sources"] = g1w["sources"]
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
                # ✅ GATE1-WINDOW — تشخيص النافذة (يظهر في /cold و/hot)
                "candles_used": g1.get("candles_used"),
                "window_candles": g1.get("window_candles"),
                "pivots_count": g1.get("pivots_count"),
                "sources": g1.get("sources"),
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
    # ✅ RADAR-RM1-2545 — الدورة الباردة للقمع السداسي (LL 15m + EMA 60m)
    # ------------------------------------------------------------------
    async def _ensure_ring_rm1(self, symbol: str, timeframe: str,
                                min_candles: Optional[int] = None,
                                fetcher=None,
                                settings: Optional[RadarSettings] = None) -> "_CandleRing":
        """حلقة الوضع الجديد بأحجام rm1 (1m=3500 · 1h=800 · ...) — مع وعي إغلاق الشمعة 100%.""" 
        self._touch(f"ring:{symbol}:{timeframe}")
        s = settings if settings is not None else await self.get_settings()
        key = (symbol, timeframe)
        ring = self._rings.get(key)
        size = self._ring_size_for_rm1(timeframe, s)
        if ring is None:
            ring = _CandleRing(maxlen=size)
            self._rings[key] = ring
        elif ring.candles.maxlen != size:
            fresh = _CandleRing(maxlen=size)
            fresh.candles.extend(list(ring.candles)[-size:])
            fresh.last_open = ring.last_open
            fresh.last_fetch_mono = ring.last_fetch_mono
            self._rings[key] = ring = fresh
        # تمديد حي (نفس منطق _ensure_ring لكن بحجم rm1)
        step = candle_store.tf_ms(timeframe)
        now_ms = int(time.time() * 1000)
        need = int(min_candles or size)
        _no_older_exp = self._ring_no_older_until.get(key)
        _known_short = (_no_older_exp is not None and time.monotonic() < _no_older_exp)
        underfilled = (len(ring.candles) < min(need, size) - 50) and not _known_short
        # ✅ HOT-SNIPER-TURBO2 — حداثة واعية بإغلاق الشمعة الحقيقية (0 ثانية انحراف + صفر طلبات زائدة بين الإغلاقات):
        # الشمعة التالية بعد ring.last_open تغلق بالضبط عند (ring.last_open + 2 * step).
        # ما لم يتجاوز الوقت (ring.last_open + 2 * step + 1500ms) فكل الشموع المغلقة موجودة فعلاً في الرام!
        _next_close_ms = (ring.last_open + 2 * step + 1500) if ring.last_open is not None else 0
        _min_refetch_sec = 5.0 if timeframe == "1m" else 10.0
        stale = (
            not ring.candles
            or underfilled
            or ring.last_open is None
            or now_ms >= _next_close_ms
        )
        if stale and (time.monotonic() - ring.last_fetch_mono) > _min_refetch_sec:
            ring.last_fetch_mono = time.monotonic()
            try:
                if not ring.candles or underfilled:
                    from_ms = now_ms - need * step
                    candles = []
                    try:
                        candles = await candle_store.read_range(
                            symbol, timeframe, from_ms, now_ms)
                    except Exception:  # noqa: BLE001
                        candles = []
                    merged = {c["open_time"]: c for c in candles}
                    for c in await self._read_cache_range(
                            symbol, timeframe, from_ms, now_ms):
                        merged.setdefault(c["open_time"], c)
                    for c in list(ring.candles):
                        merged.setdefault(c["open_time"], c)
                    # لو ما زال أقل من المطلوب (مثلاً 1m لترند p200) نجلب الفجوة الأقدم من بايننس
                    if len(merged) < min(need, size) - 50:
                        _oldest_have = min(merged) if merged else (now_ms - step)
                        if from_ms < _oldest_have - step:
                            _fx = fetcher or self._fetcher
                            _backfill = await _fx.fetch_range(
                                symbol, timeframe, from_ms, _oldest_have - step)
                            if _backfill:
                                await self._write_cache_batch(symbol, timeframe, _backfill)
                                for c in _backfill:
                                    merged.setdefault(c["open_time"], c)
                            # ✅ NO-OLDER-RING-MEM1: إذا بقي العدد أقل من المطلوب بعد سؤال بايننس ⇒ عملة حديثة (ذاكرة 6س)
                            if len(merged) < min(need, size) - 50:
                                self._ring_no_older_until[key] = time.monotonic() + 21600.0
                    if merged:
                        ordered = [merged[t] for t in sorted(merged)]
                        ring.candles.clear()
                        ring.candles.extend(ordered)
                        ring.last_open = ordered[-1]["open_time"]
                start_ms = (ring.last_open + step) if ring.last_open is not None else (
                    now_ms - need * step)
                if start_ms <= now_ms - step:
                    _fx = fetcher or self._fetcher
                    fetched = await _fx.fetch_range(
                        symbol, timeframe, start_ms, now_ms - step)
                    new_ones = []
                    seen = ring.last_open
                    for c in fetched:
                        if seen is None or c["open_time"] > seen:
                            ring.candles.append(c)
                            ring.last_open = c["open_time"]
                            new_ones.append(c)
                    if new_ones:
                        await self._write_cache_batch(symbol, timeframe, new_ones)
                        if self._cycle_open:
                            self.cycle_stats["delta"] += 1
                            self.cycle_stats["net_new"] += len(new_ones)
            except Exception as exc:  # noqa: BLE001
                logger.debug("radar rm1 ring %s %s: %s", symbol, timeframe, exc)
        return ring

    async def _cold_cycle_rm1(self, s: RadarSettings) -> None:
        """القسم البارد rm1_2545: بوابتان سريعتان فقط لكل السوق النظيف.

        البوابة 1: تجاوز قمة أدنى قاع LL (زقزاق 15m · طول 100 · شمعتان
        خضراوان · LL-RELOCK1) — على نافذة GATE1-WINDOW الكبرى.
        البوابة 2: close الحي فوق EMA 50/100/200 على 60m بلا أي ترتيب
        (hierarchical · base=999). اجتياز البوابتين معاً ⇒ ترقية HOT؛
        كسر أيٍّ منهما ⇒ طرد فوري (broke_ll_gate / broke_ema_price_gate /
        broke_both). أي عملة تفشل تبقى COLD بلا أي جلب RSI/MACD/1m.
        """
        t0 = time.monotonic()
        self.cycle_stats = {"full": 0, "delta": 0, "cache_hits": 0,
                            "net_new": 0, "gate1_read_errors": 0}
        self._cycle_net0 = int(self._fetcher.chunks_fetched)
        self._cycle_open = True
        from app.services import market_catalog

        await market_catalog.startup_refresh()
        bl = await blacklist_service.active_bases()
        maker = r70_session_maker()
        async with maker() as session:
            rows = (await session.execute(
                select(MarketSymbol).where(MarketSymbol.quote == s.quote_asset)
            )).scalars().all()
        from app.services.indicators.v46_guards import is_tokenized_stock_busdt
        _excl_stocks = bool(getattr(s, "exclude_tokenized_stocks_enabled", False))
        universe: List[str] = []
        for r in rows:
            if r.base.upper() in bl or r.base.upper() in _STABLECOIN_BAN_BASES:
                continue
            if _excl_stocks and is_tokenized_stock_busdt(r.symbol):
                continue
            clean, _ = _is_technically_clean(r.base, r.quote, r.status)
            if clean:
                universe.append(r.symbol)
        await self.sync_bindings()
        bound_map = await self._bound_map()
        async with maker() as session:
            existing = {r.symbol: r for r in (await session.execute(
                select(RadarCoinState)
            )).scalars().all()}
        for sym in universe:
            state = existing.get(sym)
            if state is None:
                state = RadarCoinState(symbol=sym, section="cold",
                                       bound=sym in bound_map)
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
        checked = passed = titan_promoted = 0
        # ✅ TITAN-COLD-PROMOTE1: فحص هل توجد استراتيجية TITAN مستقلة مفعّلة (لا تشترط gate1_ll ولا EMA)
        from app.services.strategy.live_registry import (
            TITAN_INDEPENDENT_COLD_KEYS,
            get_all_live_strategies,
            titan_cold_prefilter,
            titan_cold_prefilter_4h,
        )
        _cold_all_strats = await get_all_live_strategies()
        _titan_cold_enabled = any(
            (st.get("strategy_key") or st.get("key")) in TITAN_INDEPENDENT_COLD_KEYS
            and (bool(st.get("enabled_spot")) or bool(st.get("enabled_futures")))
            for st in _cold_all_strats.values()
        )
        # ✅ COLD-PARALLEL-SEM3: توازي متوازن (3 عملات بالتوازي) يسرّع الدورة الباردة دون مزاحمة HOT-SNIPER على الـ GIL أو البوابة!
        cold_sem = asyncio.Semaphore(3)

        async def _eval_one_cold(sym: str) -> None:
            nonlocal checked, passed, titan_promoted
            if self._stop_flag.is_set():
                return
            state = existing.get(sym)
            if state is None:
                return
            async with cold_sem:
                if self._stop_flag.is_set():
                    return
                try:
                    self._touch(f"cold:{sym}")
                    # البوابة 1 — LL 15m على النافذة الكبرى + ترقية فورية عند السعر الحي >= ll_level (LL-BREAK-1M-FIX1)
                    g1w = await self._gate1_window(sym, s)
                    _r1m_last = self.ring_read(sym, "1m", limit=1)
                    _t1m_c = int((_r1m_last[-1].get("open_time") or 0)) if _r1m_last else 0
                    _t15_c = int((g1w["candles"][-1].get("open_time") or 0)) if g1w["candles"] else 0
                    live_close = (
                        (_r1m_last[-1].get("close") if (_r1m_last and _t1m_c >= _t15_c) else None)
                        or (g1w["candles"][-1].get("close") if g1w["candles"] else None)
                    )
                    g1 = await asyncio.to_thread(
                        evaluate_rm1_gate1_ll, g1w["candles"],
                        live_close=live_close, allow_live_break_promote=True, **RM1_LL_PARAMS)
                    g1["window_candles"] = g1w["window_candles"]
                    g1["candles_used"] = g1w["candles_used"]
                    g1["sources"] = g1w["sources"]
                    # ✅ COLD-SKIP-G2: توفير ~90% من طلبات الدورة الباردة — أي عملة باردة
                    # تفشل في البوابة 1 (LL 15m) لا حاجة لجلب 750 شمعة 1h لها ولا فحص EMA!
                    if not g1["passed"] and state.section != "hot":
                        g2 = {
                            "passed": False, "close": live_close,
                            "ema_50": None, "ema_100": None, "ema_200": None,
                            "reason": "skipped_gate1_failed", "ema_values": [],
                        }
                    else:
                        # البوابة 2 — السعر فوق EMA 50/100/200 على 60m (بلا ترتيب — خيط خلفي)
                        try:
                            g2ring = await self._ensure_ring_rm1(sym, "1h", min_candles=750)
                            c1h = list(g2ring.candles)
                        except Exception:  # noqa: BLE001
                            c1h = []
                        g2 = await asyncio.to_thread(
                            evaluate_rm1_gate2_ema_price, c1h, live_close=live_close)
                    await asyncio.sleep(0)
                    both = bool(g1["passed"] and g2["passed"])
                    # ✅ TITAN-COLD-PROMOTE1: مسار ترقية مستقل لـ TITAN من COLD→HOT (بفحص 4h أولاً ثم 1d للناجحين فقط)
                    titan_promote = False
                    if not both and _titan_cold_enabled:
                        try:
                            _r4h = await self._ensure_ring_rm1(sym, "4h", min_candles=120)
                            _c4h = list(_r4h.candles)
                            if _c4h and titan_cold_prefilter_4h(c4h=_c4h, live_close=live_close):
                                _r1d = await self._ensure_ring_rm1(sym, "1d", min_candles=80)
                                _c1d = list(_r1d.candles)
                                if _c1d and titan_cold_prefilter(c4h=_c4h, c1d=_c1d, live_close=live_close):
                                    titan_promote = True
                        except Exception:  # noqa: BLE001
                            titan_promote = False
                    promote_ok = bool(both or titan_promote)
                    checked += 1
                    if promote_ok:
                        passed += 1
                    if titan_promote:
                        titan_promoted += 1
                    now = _utcnow()
                    gates_detail = {
                        "profile": RM1_PROFILE,
                        "checked_at": _iso(now),
                        "gate1_ll": {k: g1.get(k) for k in (
                            "passed", "zone_on", "ll_level", "close", "reason",
                            "window_candles", "candles_used")},
                        "gate2_ema_price": {k: g2.get(k) for k in (
                            "passed", "close", "ema_50", "ema_100", "ema_200",
                            "reason")},
                        "titan_cold_promote": {
                            "passed": bool(titan_promote),
                            "reason": ("titan_4h_1d_ppdd_ok" if titan_promote else "not_matched"),
                        },
                    }
                    g1_info = {
                        "zone_on": g1.get("zone_on"), "ll_level": g1.get("ll_level"),
                        "close": g1.get("close"), "checked_at": _iso(now),
                        "reason": g1.get("reason"),
                        "candles_used": g1.get("candles_used"),
                        "window_candles": g1.get("window_candles"),
                        "pivots_count": len(g1.get("pivots_confirmed_bars") or []),
                        "sources": g1.get("sources"),
                    }
                    g2_info = {
                        "ema_values": g2.get("ema_values"),
                        "checked_at": _iso(now), "reason": g2.get("reason"),
                    }
                    async with maker() as session:
                        row = await session.get(RadarCoinState, sym)
                        if row is None:
                            return
                        was_hot = row.section == "hot"
                        row.gate1_passed = bool(g1["passed"])
                        row.gate2_passed = bool(g2["passed"])
                        row.gate1_info = g1_info
                        row.gate2_info = g2_info
                        if was_hot and promote_ok:
                            _merged_gd = dict(getattr(row, "gates_detail", None) or {})
                            _merged_gd.update(gates_detail)
                            row.gates_detail = _merged_gd
                        else:
                            row.gates_detail = gates_detail
                        row.last_cold_check_at = now
                        row.last_gate_eval_at = now
                        if not was_hot and promote_ok:
                            row.section = "hot"
                            row.entered_hot_at = now
                            row.exited_hot_at = None
                            _enter_reason = (
                                "عبور بوابتي rm1_2545: تجاوز قمة أدنى قاع "
                                "LL 15m + السعر فوق EMA 50/100/200 على 60m "
                                "(بلا ترتيب)"
                                if both else
                                "⚡ عبور مسار TITAN المستقل (4h+1d MACD > 0 + PPDD OB 4h مفتوح · بدون اشتراط LL/EMA)"
                            )
                            session.add(RadarHotLog(
                                symbol=sym, event="entered_hot",
                                reason=_enter_reason,
                                gates_snapshot={"gate1": bool(g1["passed"]),
                                                "gate2": bool(g2["passed"]),
                                                "titan_cold_promote": bool(titan_promote)},
                            ))
                        elif was_hot and not promote_ok:
                            reason = (
                                "broke_both" if (not g1["passed"] and not g2["passed"])
                                else ("broke_ll_gate" if not g1["passed"]
                                      else "broke_ema_price_gate"))
                            why_ar = {
                                "broke_ll_gate":
                                    "كسر بوابة ١ rm1: إغلاق تحت ll_level (LL-RELOCK1)",
                                "broke_ema_price_gate":
                                    "كسر بوابة ٢ rm1: السعر تحت EMA 50/100/200 على 60m",
                                "broke_both":
                                    "كسر بوابتي rm1 معاً (LL + EMA)",
                            }[reason]
                            row.section = "cold"
                            row.exited_hot_at = now
                            session.add(RadarHotLog(
                                symbol=sym, event="exited_hot", reason=why_ar,
                                gates_snapshot={"gate1": bool(g1["passed"]),
                                                "gate2": bool(g2["passed"])},
                            ))
                        await session.commit()
                    if checked % 100 == 0:
                        logger.info(
                            "🛰️ R70 دورة باردة rm1 جارية [×3]: %d/%d · مؤهل %d (TITAN %d) · %.0fs",
                            checked, len(universe), passed, titan_promoted, time.monotonic() - t0)
                except Exception:  # noqa: BLE001
                    logger.debug("🛰️ R70 cold eval error for %s", sym, exc_info=True)

        await asyncio.gather(*(_eval_one_cold(sym) for sym in universe), return_exceptions=True)
        logger.info(
            "🛰️ R70 دورة باردة rm1 اكتملت: %d عملة · مؤهل %d (منها TITAN مستقل %d) · حار %d · "
            "%.1fs · بوابة١ [نافذة %d]: أقل استخدام %d · أخطاء قراءة %d",
            checked, passed, titan_promoted,
            sum(1 for r in existing.values() if r.section == "hot"),
            time.monotonic() - t0, self._gate1_window_target(),
            self._gate1_min_used if self._gate1_min_used < 10 ** 9 else 0,
            self.cycle_stats.get("gate1_read_errors", 0),
        )
        self._cycle_open = False
        await self._trim_candle_cache()

    # ------------------------------------------------------------------
    # ✅ FAST-PROMOTE-TICKER1 — راصد الاختراق اللحظي (كل 60 ثانية لجميع الـ 512 عملة)
    # ------------------------------------------------------------------
    @staticmethod
    def _fetch_binance_live_prices_sync() -> Dict[str, float]:
        """طلب واحد فقط (وزن 4 · ~0.15ث) يعيد السعر الحي لكل عملات بايننس."""
        import json as _json
        import urllib.request as _ureq

        req = _ureq.Request(
            "https://api.binance.com/api/v3/ticker/price",
            headers={"User-Agent": "TR-Radar/1.7"},
        )
        with _ureq.urlopen(req, timeout=8.0) as resp:
            raw = _json.loads(resp.read().decode("utf-8"))
        out: Dict[str, float] = {}
        for item in raw or []:
            sym = item.get("symbol")
            px = item.get("price")
            if sym and px is not None:
                try:
                    out[str(sym)] = float(px)
                except (TypeError, ValueError):
                    pass
        return out

    async def _fast_promote_rm1_from_ticker(
        self, s: RadarSettings, states: List[RadarCoinState]
    ) -> Tuple[Dict[str, float], List[str]]:
        """ترقية فورية COLD → HOT خلال < 60 ثانية فور اختراق LL أو EMA!

        بدل انتظار الدورة الباردة: بطلب واحد (weight=4) نقارن السعر الحي
        لجميع العملات الباردة مقابل ll_level وEMA 50/100/200 المخزّنة،
        وأي عملة اخترقت للتو تُفحص فوراً (بوابة 1 ذيل طازج + بوابة 2 EMA)
        وتُرقّى للحارة في نفس نبضة الدقيقة لتُمسح على القمع 3→6 فوراً!
        """
        try:
            live_prices = await asyncio.to_thread(
                self._fetch_binance_live_prices_sync
            )
        except Exception:  # noqa: BLE001
            return {}, []
        if not live_prices:
            return {}, []

        # ✅ HOT-SNIPER-TURBO2: السعر الحي يُعاد في كل نبضة (<0.2ث)، بينما فحص ترقية البارد الثقيل
        #   يُنفّذ مرة كل 60 ثانية فقط حتى لا يعطّل نبضات القناص السريعة كل 20 ثانية!
        _now_m = time.monotonic()
        if (_now_m - self._last_fast_promote_mono) < 60.0:
            return live_prices, []
        self._last_fast_promote_mono = _now_m

        candidates: List[Tuple[RadarCoinState, float, float]] = []
        for r in states:
            if r.section == "hot":
                continue
            if _is_banned_stablecoin(r.symbol, getattr(s, "quote_asset", "USDT")):
                continue
            live_px = live_prices.get(r.symbol)
            if not live_px or live_px <= 0:
                continue
            g1_info = getattr(r, "gate1_info", None) or {}
            gd = getattr(r, "gates_detail", None) or {}
            ll_raw = g1_info.get("ll_level")
            if ll_raw is None:
                ll_raw = (gd.get("gate1_ll") or {}).get("ll_level")
            try:
                ll_val = float(ll_raw) if ll_raw is not None else None
            except (TypeError, ValueError):
                ll_val = None

            if not r.gate1_passed:
                # عملة باردة كانت تحت LL والآن سعرها الحي فوق LL!
                if ll_val is not None and ll_val > 0 and live_px > ll_val:
                    pct_above = (live_px - ll_val) / ll_val
                    candidates.append((r, live_px, pct_above))
            else:
                # عملة باردة اجتازت LL 15m وتنتظر اختراق EMA 50/100/200 1h
                # (تشمل أي عملة طُردت لتوّها من الحارة قبل تصفير gate2_passed)
                g2d = gd.get("gate2_ema_price") or {}
                emas = []
                for k in ("ema_50", "ema_100", "ema_200"):
                    v = g2d.get(k)
                    if v is not None:
                        try:
                            fv = float(v)
                            if fv > 0:
                                emas.append(fv)
                        except (TypeError, ValueError):
                            pass
                ema_max = max(emas) if emas else None
                if ema_max is None or live_px > ema_max:
                    pct_above = ((live_px - ema_max) / ema_max) if ema_max else 0.01
                    candidates.append((r, live_px, pct_above))

        if not candidates:
            return live_prices, []

        # أولوية للأقوى اختراقاً وبسقف 30 عملة/نبضة حتى لا تتأخر النبضة الحارة
        candidates.sort(key=lambda x: -x[2])
        candidates = candidates[:30]
        maker = r70_session_maker()
        promoted: List[str] = []
        p_sem = asyncio.Semaphore(5)

        async def _check_cand(r: RadarCoinState, live_px: float) -> None:
            if self._stop_flag.is_set():
                return
            sym = r.symbol
            async with p_sem:
                if self._stop_flag.is_set():
                    return
                self._touch(f"fast_promote:{sym}")
                try:
                    g1w = await self._gate1_window(
                        sym, s, fetcher=self._hot_fetcher, use_ram_cache=True
                    )
                    g1 = await asyncio.to_thread(
                        evaluate_rm1_gate1_ll, g1w["candles"],
                        live_close=live_px, allow_live_break_promote=True, **RM1_LL_PARAMS
                    )
                    g1["window_candles"] = g1w["window_candles"]
                    g1["candles_used"] = g1w["candles_used"]
                    g1["sources"] = g1w["sources"]
                    if g1["passed"]:
                        g2ring = await self._ensure_ring_rm1(
                            sym, "1h", min_candles=750, fetcher=self._hot_fetcher, settings=s
                        )
                        c1h = list(g2ring.candles)
                        g2 = await asyncio.to_thread(
                            evaluate_rm1_gate2_ema_price, c1h, live_close=live_px
                        )
                    else:
                        g2 = {
                            "passed": False, "close": live_px,
                            "ema_50": None, "ema_100": None, "ema_200": None,
                            "reason": "skipped_gate1_failed", "ema_values": [],
                        }
                    both = bool(g1["passed"] and g2["passed"])
                    now = _utcnow()
                    gates_detail = {
                        "profile": RM1_PROFILE,
                        "checked_at": _iso(now),
                        "gate1_ll": {k: g1.get(k) for k in (
                            "passed", "zone_on", "ll_level", "close", "reason",
                            "window_candles", "candles_used")},
                        "gate2_ema_price": {k: g2.get(k) for k in (
                            "passed", "close", "ema_50", "ema_100", "ema_200",
                            "reason")},
                    }
                    g1_info = {
                        "zone_on": g1.get("zone_on"), "ll_level": g1.get("ll_level"),
                        "close": g1.get("close"), "checked_at": _iso(now),
                        "reason": g1.get("reason"),
                        "candles_used": g1.get("candles_used"),
                        "window_candles": g1.get("window_candles"),
                        "pivots_count": len(g1.get("pivots_confirmed_bars") or []),
                        "sources": g1.get("sources"),
                    }
                    g2_info = {
                        "ema_values": g2.get("ema_values"),
                        "checked_at": _iso(now), "reason": g2.get("reason"),
                    }
                    async with maker() as session:
                        row = await session.get(RadarCoinState, sym)
                        if row is None:
                            return
                        row.gate1_passed = bool(g1["passed"])
                        row.gate2_passed = bool(g2["passed"])
                        row.gate1_info = g1_info
                        row.gate2_info = g2_info
                        if row.section == "hot" and both:
                            _merged_gd = dict(getattr(row, "gates_detail", None) or {})
                            _merged_gd.update(gates_detail)
                            row.gates_detail = _merged_gd
                        else:
                            row.gates_detail = gates_detail
                        row.last_cold_check_at = now
                        row.last_gate_eval_at = now
                        if row.section != "hot" and both:
                            row.section = "hot"
                            row.entered_hot_at = now
                            row.exited_hot_at = None
                            session.add(RadarHotLog(
                                symbol=sym, event="entered_hot",
                                reason="ترقية لحظية (FAST-PROMOTE): عبور LL 15m "
                                       "+ السعر الحي فوق EMA 50/100/200 على 60m",
                                gates_snapshot={"gate1": True, "gate2": True},
                            ))
                            promoted.append(sym)
                        await session.commit()
                    # تحديث النسخة بالذاكرة لتُمسح فوراً في نفس النبضة
                    r.gate1_passed = bool(g1["passed"])
                    r.gate2_passed = bool(g2["passed"])
                    r.gate1_info = g1_info
                    r.gate2_info = g2_info
                    r.gates_detail = gates_detail
                    if both:
                        r.section = "hot"
                except Exception:  # noqa: BLE001
                    logger.debug("fast_promote %s failed", sym, exc_info=True)

        await asyncio.gather(*(_check_cand(r, px) for r, px, _ in candidates))
        if promoted:
            logger.info(
                "⚡ R70 ترقية لحظية فورية COLD→HOT (%d عملة من %d مرشح): %s",
                len(promoted), len(candidates), ", ".join(promoted[:10]),
            )
        return live_prices, promoted

    # ------------------------------------------------------------------
    # ✅ RADAR-RM1-2545 — نبضة الحارة الحية (القمع السداسي كل دقيقة)
    # ------------------------------------------------------------------
    async def _hot_scan_rm1(self, s: RadarSettings) -> None:
        """فحص حي كل دقيقة: القمع 3→4→5→6 + تريلينق + بث BUY/SELL.

        الأهداف: عملات الحارة + العملات ذات قفل تريلينق نشط + العملات
        ذات إشارات حية (استمرارية الخروج §3أ). الطرد الفوري عند كسر
        البوابة 1 أو 2 (eager) — وعدم الطرد عند فشل 3–6 (تبقى بالحارة).
        """
        t0 = time.monotonic()
        maker = r70_session_maker()
        async with maker() as session:
            states = (await session.execute(
                select(RadarCoinState))).scalars().all()
        # ✅ FAST-PROMOTE-TICKER1 + HOT-LIVE-TICKER-PX1: رصد فوري كل 60 ثانية
        # لجميع الـ 512 عملة وإعادة استخدام السعر الحي اللحظي داخل القمع الحار
        _ticker_live_prices: Dict[str, float] = {}
        try:
            _ticker_live_prices, _ = await self._fast_promote_rm1_from_ticker(s, states)
        except Exception:  # noqa: BLE001
            logger.debug("fast_promote_rm1_from_ticker failed", exc_info=True)
        hot_syms = [
            r.symbol for r in states
            if r.section == "hot"
            and not _is_banned_stablecoin(r.symbol, getattr(s, "quote_asset", "USDT"))
        ]
        tr_active = {
            r.symbol for r in states
            if (getattr(r, "trailing_reclaim_state", None) or {}).get("active")
        }
        async with maker() as session:
            live_rows = (await session.execute(
                select(RadarSignal.symbol, RadarSignal.type).where(RadarSignal.state == "live")
            )).fetchall()
        live_entry_syms = {r[0] for r in live_rows if str(r[1] or "").lower() == "entry"}
        # ✅ CROSS-ENGINE-EXIT-WATCH1 + V4.2 PDD_MACD PEAK-TRACKING:
        # قراءة الصفقات المفتوحة + (سعر الدخول · أعلى قمة) من كامل محركات التداول في المنظومة
        # لضمان مراقبة خروج الماكد وخروج صائد القمم M25 الحي لكل مركز مفتوح بلا استثناء!
        open_pos_syms: Set[str] = set()
        open_pos_by_strat: Dict[str, Set[str]] = {}
        open_pos_peaks: Dict[Tuple[str, str], Tuple[float, float]] = {}
        def _reg_peak(_sym_k: str, _sk_k: str, _ep_v: float, _hp_v: float) -> None:
            if _ep_v <= 0.0:
                return
            _hp_eff = max(_hp_v, _ep_v)
            _cur = open_pos_peaks.get((_sym_k, _sk_k))
            if _cur is None:
                open_pos_peaks[(_sym_k, _sk_k)] = (_ep_v, _hp_eff)
            else:
                open_pos_peaks[(_sym_k, _sk_k)] = (min(_cur[0], _ep_v), max(_cur[1], _hp_eff))
        try:
            from sqlalchemy import text as _sa_text
            async with maker() as session:
                _pr = (await session.execute(
                    _sa_text(
                        "SELECT symbol, COALESCE(strategy_key, 'rm1_v2'), "
                        "COALESCE(avg_price, 0), risk_state "
                        "FROM exec_positions WHERE status = 'open'"
                    )
                )).fetchall()
                for r in _pr:
                    if r and r[0]:
                        _s = str(r[0]).upper().strip()
                        _sk = str(r[1] or "rm1_v2")
                        _ep = float(r[2] or 0.0)
                        _rs = r[3] if isinstance(r[3], dict) else {}
                        _hp = float(_rs.get("highest_price") or _rs.get("peak_price") or _ep)
                        open_pos_syms.add(_s)
                        open_pos_by_strat.setdefault(_sk, set()).add(_s)
                        _reg_peak(_s, _sk, _ep, _hp)
        except Exception:  # noqa: BLE001
            pass
        try:
            from app.liquidity_auto import storage as _liq_st
            from sqlalchemy import select as _sa_sel
            _liq_maker = _liq_st.session_maker()
            async with _liq_maker() as _lsess:
                _lrows = (await _lsess.execute(
                    _sa_sel(
                        _liq_st.LiqAutoTrade.symbol,
                        _liq_st.LiqAutoTrade.strategy_key,
                        _liq_st.LiqAutoTrade.entry_price,
                        _liq_st.LiqAutoTrade.risk_state,
                    ).where(
                        _liq_st.LiqAutoTrade.status == "open",
                        _liq_st.LiqAutoTrade.source == "rm1_2545",
                    )
                )).fetchall()
                for lr in _lrows:
                    if lr and lr[0]:
                        _ls = str(lr[0]).upper().strip()
                        _lsk = str(lr[1] or "rm1_v2")
                        _lep = float(lr[2] or 0.0)
                        _lrs = lr[3] if isinstance(lr[3], dict) else {}
                        _lhp = float(_lrs.get("peak_price") or _lrs.get("highest_price") or _lep)
                        open_pos_syms.add(_ls)
                        open_pos_by_strat.setdefault(_lsk, set()).add(_ls)
                        _reg_peak(_ls, _lsk, _lep, _lhp)
        except Exception:  # noqa: BLE001
            pass
        # ✅ MULTI-STRATEGY-V1: قراءة الاستراتيجيات الإضافية المفعّلة (سبوت أو فيوتشر) من الكاش السريع (0.00ms إن كانت مطفأة)
        from app.services.strategy.live_registry import (
            evaluate_live_macd_strategies,
            get_all_live_strategies,
        )
        _all_live_strats = await get_all_live_strategies()
        _rm1_v2_cfg = _all_live_strats.get("rm1_v2") or {}
        _rm1_v2_enabled = bool(_rm1_v2_cfg.get("enabled_spot")) or bool(_rm1_v2_cfg.get("enabled_futures"))
        _enabled_extra_keys = {
            st["strategy_key"] for st in _all_live_strats.values()
            if st.get("engine") == "macd_matrix_v3"
            and (bool(st.get("enabled_spot")) or bool(st.get("enabled_futures")))
        }
        # ✅ نُبقي الاستراتيجيات الموقوفة التي ما زالت تملك مراكز مفتوحة تحت مراقبة الخروج (SELL فقط · BUY ممنوع تماماً!)
        _extra_live_strats = [
            st for st in _all_live_strats.values()
            if st.get("engine") == "macd_matrix_v3"
            and (
                st["strategy_key"] in _enabled_extra_keys
                or bool(open_pos_by_strat.get(st["strategy_key"]))
            )
        ]
        _excl_stocks_hot = bool(getattr(s, "exclude_tokenized_stocks_enabled", False))
        _bypass_liq_depth = bool(getattr(s, "bypass_liquidity_depth_gates", False))
        from app.services.indicators.v46_guards import is_tokenized_stock_busdt as _is_tok_stock
        exit_eligible_syms = live_entry_syms | open_pos_syms
        targets = sorted(set(hot_syms) | tr_active | exit_eligible_syms)
        state_by_sym = {r.symbol: r for r in states}
        counters = {"buys": 0, "sells": 0, "evicted": 0, "timeouts": 0}
        # ✅ HOT-SNIPER-TURBO1 — تقسيم ذكي إلى طبقتين + توازي Semaphore(12) + مهلة حماية 12ث/عملة:
        #   • Tier-1 (القناص الفوري): العملات التي gate4_macd_3d_1d إيجابي فيها + المراكز المفتوحة
        #     + قفل التريلينق + المرقّاة حديثاً خلال آخر 10 دقائق ← تُفحص أولاً خلال 2-6 ثوانٍ!
        #   • Tier-2: بقية عملات الحارة تُفحص مباشرةً بعدها داخل نفس الدقيقة.
        _now_dt = _utcnow()
        tier1_targets: List[str] = []
        tier2_targets: List[str] = []
        for _sym in targets:
            _r = state_by_sym.get(_sym)
            _gd = (getattr(_r, "gates_detail", None) or {}) if _r is not None else {}
            _g4_ok = bool((_gd.get("gate4_macd_3d_1d") or {}).get("passed") is True)
            _g5_ok = bool((_gd.get("gate5_macd_4h_1h") or {}).get("passed") is True)
            _ent_at = getattr(_r, "entered_hot_at", None) if _r is not None else None
            _just_promoted = False
            if _ent_at is not None:
                try:
                    _e_cmp = _ent_at.replace(tzinfo=None) if getattr(_ent_at, "tzinfo", None) else _ent_at
                    _n_cmp = _now_dt.replace(tzinfo=None) if getattr(_now_dt, "tzinfo", None) else _now_dt
                    _just_promoted = (_n_cmp - _e_cmp).total_seconds() <= 300.0
                except Exception:
                    _just_promoted = False
            # ✅ HOT-SNIPER-TURBO3 (500-Coin Ready) — Tier-1 القناص الفائق حاد وسريع دائماً (~40-75 عملة حتى مع 500 حارة!):
            #   1) جاهزة لـ RM1 (3d/1d + 4h/1h إيجابية)
            #   2) أو جاهزة لـ TITAN الآن فعلياً في الرام (1h+4h MACD إيجابيان عبر fast_prefilter في 0.05ms — مثل ZECUSDT!)
            #   3) أو مركز مفتوح / تريلينق / مرقّاة للتو (آخر 5 دقائق)
            _titan_ram_ready = False
            if _extra_live_strats and not (_g4_ok and _g5_ok):
                _r1h_q = self._rings.get((_sym, "1h"))
                _r4h_q = self._rings.get((_sym, "4h"))
                if _r1h_q and _r4h_q and _r1h_q.candles and _r4h_q.candles:
                    try:
                        from app.services.strategy.live_registry import fast_prefilter_extra_strategies as _fp_t1
                        _titan_ram_ready = bool(_fp_t1(
                            c1h=list(_r1h_q.candles),
                            c4h=list(_r4h_q.candles),
                            live_close=_ticker_live_prices.get(_sym),
                            rm1_gates_detail=_gd,
                        ))
                    except Exception:
                        _titan_ram_ready = False
            if (_g4_ok and _g5_ok) or _titan_ram_ready or (_sym in exit_eligible_syms) or (_sym in tr_active) or _just_promoted:
                tier1_targets.append(_sym)
            else:
                tier2_targets.append(_sym)

        # ✅ PG-CONN-GUARD1 + HOT-SNIPER-TURBO2: توازي 12 آمن للـ DB + بلا سباق بين T1 وT2
        _hot_conc = 12
        sem = asyncio.Semaphore(_hot_conc)

        async def _scan_one(sym: str) -> None:
            if self._stop_flag.is_set():
                return
            row = state_by_sym.get(sym)
            if row is None:
                return
            async with sem:
                if self._stop_flag.is_set():
                    return
                self._touch(f"hot:{sym}")
                try:
                    # ✅ HOT-SNIPER-TURBO1: مهلة ذكية (45ث عند الإحماء البارد الأول حتى تكتمل الحلقات في الرام، و15ث بعد الإحماء)
                    _rings_warm = bool(
                        self._rings.get((sym, "1h"))
                        and self._rings.get((sym, "4h"))
                        and self._rings.get((sym, "1d"))
                        and self._rings.get((sym, "3d"))
                    )
                    _fetch_timeout = 15.0 if _rings_warm else 45.0

                    async def _fetch_all_rings():
                        await self._ensure_ring(sym, s.gate1_timeframe, fetcher=self._hot_fetcher, settings=s)
                        _g1w = await self._gate1_window(
                            sym, s, fetcher=self._hot_fetcher, use_ram_cache=True
                        )
                        _c1h_r, _c4h_r, _c1d_r, _c3d_r, _c1w_r = await asyncio.gather(
                            self._ensure_ring_rm1(sym, "1h", min_candles=750, fetcher=self._hot_fetcher, settings=s),
                            self._ensure_ring_rm1(sym, "4h", min_candles=190, fetcher=self._hot_fetcher, settings=s),
                            self._ensure_ring_rm1(sym, "1d", min_candles=240, fetcher=self._hot_fetcher, settings=s),
                            self._ensure_ring_rm1(sym, "3d", min_candles=110, fetcher=self._hot_fetcher, settings=s),
                            self._ensure_ring_rm1(sym, "1w", min_candles=90, fetcher=self._hot_fetcher, settings=s),
                        )
                        return _g1w, _c1h_r, _c4h_r, _c1d_r, _c3d_r, _c1w_r

                    g1w, c1h_r, c4h_r, c1d_r, c3d_r, c1w_r = await asyncio.wait_for(
                        _fetch_all_rings(), timeout=_fetch_timeout
                    )
                    r15 = g1w["candles"]
                    c1h = list(c1h_r.candles)
                    c4h = list(c4h_r.candles)
                    c1d = list(c1d_r.candles)
                    c3d = list(c3d_r.candles)
                    c1w = list(c1w_r.candles)
                except asyncio.TimeoutError:
                    counters["timeouts"] += 1
                    logger.warning("⚡ HOT-SNIPER: مهلة %.0fث انتهت لـ %s (تخطي سريع لحماية سرعة الدورة)", _fetch_timeout, sym)
                    return
                except Exception:  # noqa: BLE001
                    logger.warning("🛰️ R70 rm1 حلقات %s تعذرت (تُعاد المحاولة)",
                                   sym, exc_info=True)
                    return

                async def _f1m(sym=sym):
                    _1m_warm = bool(self._rings.get((sym, "1m")))
                    ring = await asyncio.wait_for(
                        self._ensure_ring_rm1(
                            sym, "1m", min_candles=3500, fetcher=self._hot_fetcher, settings=s
                        ),
                        timeout=(15.0 if _1m_warm else 45.0),
                    )
                    return list(ring.candles)[-3500:]

                tr_state = dict(getattr(row, "trailing_reclaim_state", None)
                                or rm1_trailing_reclaim_defaults())
                _r1m_hot = self.ring_read(sym, "1m", limit=1)
                _t1m = int((_r1m_hot[-1].get("open_time") or 0)) if _r1m_hot else 0
                _t15 = int((r15[-1].get("open_time") or 0)) if r15 else 0
                # ✅ HOT-LIVE-TICKER-PX1: السعر الحي اللحظي من بايننس (< 1ث) أولاً
                # حتى لا تُطرد عملة مُرقّاة حديثاً بسعر شمعة 15m قديمة قبل تعبئة حلقة 1m!
                _tk_px = _ticker_live_prices.get(sym)
                if _tk_px is not None and _tk_px > 0:
                    _hot_live_close = _tk_px
                elif _r1m_hot and _t1m >= _t15:
                    _hot_live_close = _r1m_hot[-1].get("close")
                else:
                    _hot_live_close = r15[-1].get("close") if r15 else None
                # ✅ RM1-V2-EXIT-ISOLATION1: بث خروج RM1-2545 فقط للعملات التي لها مركز rm1_v2 مفتوح فعلياً
                _need_exit_watch = bool(sym in open_pos_by_strat.get("rm1_v2", set()) or sym in live_entry_syms)
                try:
                    fres = await evaluate_rm1_hot_funnel(
                        sym, r15, c1h, c4h, c1d, c3d, _f1m, tr_state,
                        live_close=_hot_live_close,
                        exit_watch=_need_exit_watch)
                except Exception:  # noqa: BLE001
                    logger.exception("🛰️ R70 rm1 قمع %s فشل (تُعاد المحاولة)", sym)
                    return
                gd = dict(fres.get("gates_detail") or {})
                gd["profile"] = RM1_PROFILE
                now = _utcnow()
                # الطرد الفوري HOT → COLD (كسر 1 أو 2 فقط — §4) مع حماية مسار TITAN المستقل وعدم تفويت SELL!
                lane = fres.get("lane") or {}
                _titan_keep_hot = False
                if row.section == "hot" and lane.get("evict"):
                    from app.services.strategy.live_registry import (
                        TITAN_INDEPENDENT_COLD_KEYS,
                        titan_cold_prefilter,
                    )
                    _titan_hot_on = any(
                        (st.get("strategy_key") or st.get("key")) in TITAN_INDEPENDENT_COLD_KEYS
                        for st in _extra_live_strats
                    )
                    if _titan_hot_on and titan_cold_prefilter(
                        c4h=c4h, c1d=c1d, live_close=_hot_live_close
                    ):
                        _titan_keep_hot = True
                        gd["titan_cold_promote"] = {
                            "passed": True,
                            "reason": "titan_4h_1d_ppdd_ok",
                        }
                if row.section == "hot" and lane.get("evict") and not _titan_keep_hot:
                    why_ar = {
                        "broke_ll_gate":
                            "كسر بوابة ١ rm1 أثناء الفحص الحي: إغلاق تحت ll_level",
                        "broke_ema_price_gate":
                            "كسر بوابة ٢ rm1 أثناء الفحص الحي: السعر تحت EMA 50/100/200",
                        "broke_both": "كسر بوابتي rm1 معاً أثناء الفحص الحي",
                    }[lane["evict"]]
                    async with maker() as session:
                        r2 = await session.get(RadarCoinState, sym)
                        if r2 is not None:
                            r2.section = "cold"
                            r2.gate1_passed = bool(lane.get("gate1_passed"))
                            r2.gate2_passed = bool(lane.get("gate2_passed"))
                            r2.exited_hot_at = now
                            r2.gates_detail = gd
                            r2.trailing_reclaim_state = fres.get(
                                "trailing_state") or tr_state
                            r2.last_hot_scan_at = now
                            session.add(RadarHotLog(
                                symbol=sym, event="exited_hot", reason=why_ar,
                                gates_snapshot={
                                    "gate1": bool(lane.get("gate1_passed")),
                                    "gate2": bool(lane.get("gate2_passed"))},
                            ))
                            await session.commit()
                    counters["evicted"] += 1
                    # ✅ CRITICAL FIX: بث إشارة الخروج SELL فقط للعملات ذات دخول حي/صفقة مفتوحة حتى لو تزامنت مع الطرد!
                    if _need_exit_watch and fres.get("sell_signal"):
                        counters["sells"] += await self._rm1_broadcast(sym, "exit", fres)
                    await asyncio.sleep(0)
                    return
                # ثبات الحالة (فشل 3–6 لا يطرد — تبقى بالحارة §4)
                async with maker() as session:
                    r2 = await session.get(RadarCoinState, sym)
                    if r2 is not None:
                        r2.gates_detail = gd
                        # ✅ RACE-FIX1: لا نمسح قفل تريلينق أحدث كتبه exec_supervisor أثناء طيران النبضة!
                        _db_tr = getattr(r2, "trailing_reclaim_state", None) or {}
                        _new_tr = fres.get("trailing_state") or tr_state
                        _db_exit = int(_db_tr.get("last_exit_at") or 0)
                        _old_exit = int((tr_state or {}).get("last_exit_at") or 0)
                        if not (_db_tr.get("active") and _db_exit > _old_exit):
                            r2.trailing_reclaim_state = _new_tr
                        r2.last_hot_scan_at = now
                        await session.commit()
                # بث الإشارات (C8 dedup بشمعة الميلاد/بداية الاندفاع)
                # ✅ قفل أمان مزدوج: لا تُبث إشارة شراء BUY لعملة لها صفقة مفتوحة فعلياً في exec_positions!
                # ✅ FRESH-TRANSITION1: لو تحوّلت العملة للتو من غير مكتملة → 6/6 + تريلينق في هذه النبضة،
                # نضبط buy_candle_time على last_1m_time حتى لا يرفضها R70FIX9 كمتقادمة لأن الماكد سبق LL/EMA!
                # ✅ ولا تُبث إشارة خروج SELL أبداً لعملة ليس لها دخول حي أو صفقة مفتوحة!
                # ✅ MUTE-DISABLED-BUY1: لا تُبث إشارة شراء ولا إشعار شراء لاستراتيجية موقوفة (OFF)
                if _rm1_v2_enabled and not _titan_keep_hot and fres.get("buy_signal") and (sym not in open_pos_by_strat.get("rm1_v2", set())) and not (_excl_stocks_hot and _is_tok_stock(sym)):
                    _prev_gd = getattr(row, "gates_detail", None) or {}
                    _prev_all_ok = all(
                        (_prev_gd.get(g) or {}).get("passed") is True
                        for g in ("gate1_ll", "gate2_ema_price", "gate3_rsi_hold",
                                  "gate4_macd_3d_1d", "gate5_macd_4h_1h", "gate6_trf_p200",
                                  "gate7_adx_4h", "gate8_ppdd_4h", "trailing_reclaim")
                    ) and ((_prev_gd.get("gate9_pump_guard") or {}).get("passed", True) is True)
                    if not _prev_all_ok and fres.get("last_1m_time"):
                        # ✅ FRESH-TRANSITION-NOW1: إذا وُلدت الإشارة للتو بعد نبضة استغرقت 50–100ث
                        # نختمها ببداية الدقيقة الحالية على الأقل حتى لا يُبطلها R70FIX9 بعد ثانيتين
                        # قبل أن يلتقطها محرك التنفيذ EXEC (حادثة NOTUSDT #120)!
                        _cur_min_ms = (int(time.time() * 1000) // 60_000) * 60_000
                        _fresh_ct = max(int(fres["last_1m_time"]), _cur_min_ms)
                        fres["buy_candle_time"] = _fresh_ct
                        if isinstance(fres.get("signal_snapshot"), dict):
                            fres["signal_snapshot"]["candle_time"] = _fresh_ct
                    counters["buys"] += await self._rm1_broadcast(sym, "entry", fres)
                if _need_exit_watch and fres.get("sell_signal"):
                    counters["sells"] += await self._rm1_broadcast(sym, "exit", fres)

                # ✅ MULTI-STRATEGY-V1 + FAST-PREFILTER-V41B: تقييم الاستراتيجيات الإضافية المفعّلة
                # (RM1-P25 · TITAN-PRIME V4.1 · AEGIS-TITAN · APEX-SNIPER)
                # مستقل 100% عن اختصار RM1-p200 (ADX/p200) — يفحص 1h/4h MACD + PPDD 4h في الرام (<0.2ms)
                # ولا يجلب 1m عبر _f1m إلا للعملات المجتازة فعلاً ⇒ رؤية 100% + سرعة نارية!
                if _extra_live_strats:
                    try:
                        from app.services.strategy.live_registry import fast_prefilter_extra_strategies
                        _exit_watch_keys = {
                            sk for sk, syms in open_pos_by_strat.items()
                            if sk != "rm1_v2" and sym in syms
                        }
                        _pre_ok = fast_prefilter_extra_strategies(
                            c1h=c1h, c4h=c4h, live_close=_hot_live_close, rm1_gates_detail=gd,
                        )
                        if _exit_watch_keys or _pre_ok:
                            # ✅ TITAN-FRESH-1M1: تحديث حلقة 1m دائماً عند _pre_ok أو _exit_watch_keys
                            # لمنع تجمّد شموع الدقيقة للعملات المرقّاة عبر مسار TITAN المستقل!
                            try:
                                _c1m_shared = await _f1m(sym)
                            except Exception:  # noqa: BLE001
                                _c1m_shared = self.ring_read(sym, "1m", limit=3500)
                            if not _c1m_shared and _exit_watch_keys and r15:
                                _c1m_shared = [r15[-1]]
                            if _c1m_shared:
                                _extra_res = await asyncio.to_thread(
                                    evaluate_live_macd_strategies,
                                    symbol=sym,
                                    enabled_strategies=_extra_live_strats,
                                    c1m=_c1m_shared,
                                    c15=r15,
                                    c1h=c1h,
                                    c4h=c4h,
                                    c1d=c1d,
                                    c3d=c3d,
                                    c1w=c1w,
                                    live_close=_hot_live_close,
                                    rm1_gates_detail=gd,
                                    exit_watch_keys=_exit_watch_keys,
                                    open_pos_peaks=open_pos_peaks,
                                    open_pos_by_strat=open_pos_by_strat,
                                    bypass_liquidity_depth_gates=_bypass_liq_depth,
                                )
                                for _sk, _er in _extra_res.items():
                                    _lbl = _er["radar_label"]
                                    if (_sk in _enabled_extra_keys) and _er.get("buy_signal") and (sym not in open_pos_by_strat.get(_sk, set())) and not (_excl_stocks_hot and _is_tok_stock(sym)):
                                        _cur_min_ms = (int(time.time() * 1000) // 60_000) * 60_000
                                        _er["buy_candle_time"] = max(int(_er.get("buy_candle_time") or 0), _cur_min_ms)
                                        counters["buys"] += await self._multi_strategy_broadcast(sym, "entry", _lbl, _er)
                                    if _er.get("sell_signal"):
                                        counters["sells"] += await self._multi_strategy_broadcast(sym, "exit", _lbl, _er)
                    except Exception:  # noqa: BLE001
                        logger.debug("MULTI-STRATEGY-V1 eval failed for %s", sym, exc_info=True)

        _t_tier1_start = time.monotonic()
        if tier1_targets:
            await asyncio.gather(*(_scan_one(sym) for sym in tier1_targets))
        _tier1_sec = round(time.monotonic() - _t_tier1_start, 2)
        # ✅ HOT-SNIPER-TURBO2 — دوران ذكي لشرائح Tier-2 (45 عملة/نبضة بدلاً من حبس Tier-1 خلف 250+ عملة!):
        # يضمن بقاء نبضة القناص الفائق Tier-1 سريعة (< 20ث) دائماً دون أي تزامن أو سباق بيانات!
        _t2_slice: List[str] = []
        if tier2_targets:
            _t2_n = len(tier2_targets)
            _t2_batch = 80
            if _t2_n <= _t2_batch:
                _t2_slice = list(tier2_targets)
                self._tier2_cursor = 0
            else:
                _start_i = self._tier2_cursor % _t2_n
                _t2_slice = [tier2_targets[(_start_i + k) % _t2_n] for k in range(_t2_batch)]
                self._tier2_cursor = (_start_i + _t2_batch) % _t2_n
            await asyncio.gather(*(_scan_one(sym) for sym in _t2_slice))
        _total_sec = round(time.monotonic() - t0, 2)
        # ✅ PERMANENT-STABILITY-V1: تحرير دوري للذاكرة المؤقتة بعد كل دورة لمنع تضخّم RAM إلى 5+ GiB
        try:
            import gc as _gc
            _gc.collect()
        except Exception:  # noqa: BLE001
            pass

        # ✅ HOT-SNIPER-WATCHDOG1 — مراقب التأخير الذاتي
        _prev_slow = int(self.cycle_stats.get("sniper_slow_alerts", 0) or 0)
        _is_slow = (_tier1_sec > 20.0) or (_total_sec > 45.0)
        if _is_slow:
            _prev_slow += 1
            logger.warning(
                "⚠️ HOT-SNIPER-WATCHDOG: دورة بطيئة! tier1=%.2fs (%d عملة) · الإجمالي=%.2fs (%d/%d عملة) · timeouts=%d",
                _tier1_sec, len(tier1_targets), _total_sec, len(tier1_targets) + len(_t2_slice), len(targets), counters["timeouts"],
            )
        self.cycle_stats["sniper_latency"] = {
            "spec": "HOT-SNIPER-TURBO2",
            "concurrency": _hot_conc,
            "tier1_count": len(tier1_targets),
            "tier2_count": len(tier2_targets),
            "tier2_scanned": len(_t2_slice),
            "last_tier1_sec": _tier1_sec,
            "last_total_sec": _total_sec,
            "last_timeouts": counters["timeouts"],
            "slow_alerts": _prev_slow,
            "status": "slow" if _is_slow else "turbo_ok",
            "measured_at": _iso(_utcnow()),
        }
        self.cycle_stats["sniper_slow_alerts"] = _prev_slow

        logger.info(
            "⚡ HOT-SNIPER rm1: %d/%d هدف (T1=%d في %.1fs · T2=%d/%d · إجمالي %.1fs) · BUY %d · SELL %d · طرد %d · timeout %d",
            len(tier1_targets) + len(_t2_slice), len(targets), len(tier1_targets), _tier1_sec,
            len(_t2_slice), len(tier2_targets), _total_sec,
            counters["buys"], counters["sells"], counters["evicted"], counters["timeouts"],
        )

    async def _rm1_broadcast(self, symbol: str, kind: str,
                             fres: Dict[str, Any]) -> int:
        """بث إشارة rm1 (BUY/SELL) — C8 dedup + سيولة LIVE-SYNC1 + إشعار.

        شمعة الإشارة: ميلاد التتابع الأخضر (BUY) أو بداية الاندفاع السلبي
        (SELL) — نفس الاندفاع يحدّث الصف الحي ولا يبث مجدداً.
        """
        snap = dict(fres.get("signal_snapshot") or {})
        candle_time = int(fres.get(
            "buy_candle_time" if kind == "entry" else "sell_candle_time") or 0)
        price = float(snap.get("price") or 0.0)
        if not candle_time or price <= 0:
            return 0
        maker = r70_session_maker()
        now = _utcnow()
        # ✅ LIVE-SYNC1 — بوابة السيولة تُطبّق على الدخول (entry) فقط — ممنوع كتم إشارة الخروج (exit)!
        if kind == "entry" and R70_RADAR_MIN_QUOTE_VOL_24H > 0:
            try:
                cutoff = int(time.time() * 1000) - 86_400_000
                qv = 0.0
                for c in self.ring_read(symbol, "15m", limit=2000):
                    if (c.get("open_time") or 0) >= cutoff:
                        qv += float(c.get("close") or 0.0) * float(
                            c.get("volume") or 0.0)
            except Exception:  # noqa: BLE001
                qv = -1.0
            if 0 <= qv < R70_RADAR_MIN_QUOTE_VOL_24H:
                async with maker() as session:
                    session.add(RadarShadowLog(
                        symbol=symbol, gate="liquidity",
                        reason=(f"إشارة rm1 مكتمومة: سيولة 24س "
                                f"{qv:,.0f}$ < "
                                f"{R70_RADAR_MIN_QUOTE_VOL_24H:,.0f}$"),
                        payload={"kind": kind, "candle_time": candle_time,
                                 "quote_vol_24h": qv},
                    ))
                    await session.commit()
                return 0
        async with maker() as session:
            existing = (await session.execute(
                select(RadarSignal).where(
                    RadarSignal.symbol == symbol,
                    RadarSignal.strategy == RM1_STRATEGY_LABEL,
                    RadarSignal.timeframe == RM1_TIMEFRAME,
                    RadarSignal.signal_candle_time == candle_time,
                )
            )).scalar_one_or_none()
            if existing is not None:
                existing.last_evaluated_at = now
                existing.payload = {"signal_snapshot": snap,
                                    "gates_detail": fres.get("gates_detail"),
                                    "risk_profile": RM1_RISK_PROFILE}
                existing.signal_snapshot = snap
                existing.risk_profile = RM1_RISK_PROFILE
                await session.commit()
                return 0
            # ✅ قفل منع تكرار BUY: لو آخر إشارة على نفس العملة كانت entry أيضاً (لم يتخللها exit)
            # خلال آخر 6 ساعات، لا نكرر إرسال BUY — إلا إذا كان هناك خروج تريلينق فعلي أعقبه
            # فك قفل استرداد (reclaimed_2_green) بعد تلك الإشارة السابقة (فيُسمح بإعادة الشراء فوراً!).
            if kind == "entry":
                _tr_st = fres.get("trailing_state") or {}
                _tr_exit_ms = int(_tr_st.get("last_exit_at") or 0)
                _tr_unlock_ms = int(_tr_st.get("unlock_bar_time") or 0)
                last_sig = (await session.execute(
                    select(RadarSignal).where(
                        RadarSignal.symbol == symbol,
                        RadarSignal.strategy == RM1_STRATEGY_LABEL,
                        RadarSignal.timeframe == RM1_TIMEFRAME,
                    ).order_by(RadarSignal.id.desc()).limit(1)
                )).scalar_one_or_none()
                _reclaimed_after_last = bool(
                    last_sig is not None
                    and _tr_exit_ms > int(last_sig.signal_candle_time or 0)
                    and _tr_unlock_ms >= _tr_exit_ms
                )
                if (
                    last_sig is not None
                    and not _reclaimed_after_last
                    and str(last_sig.type or "").lower() == "entry"
                    and last_sig.first_seen_at is not None
                    and (now - last_sig.first_seen_at).total_seconds() < 6 * 3600
                ):
                    last_sig.last_evaluated_at = now
                    await session.commit()
                    return 0
            older = (await session.execute(
                select(RadarSignal).where(
                    RadarSignal.symbol == symbol,
                    RadarSignal.strategy == RM1_STRATEGY_LABEL,
                    RadarSignal.timeframe == RM1_TIMEFRAME,
                    RadarSignal.state == "live",
                    RadarSignal.signal_candle_time < candle_time,
                )
            )).scalars().all()
            for r in older:
                r.state = "superseded"
                r.ended_at = now
                r.last_evaluated_at = now
            # ✅ فحص الطزاجة على أحدث شمعة 1m مقيمة (وليس شمعة بداية التتابع!) + عدم إسقاط SELL أبداً
            _fresh_ct = int(fres.get("last_1m_time") or candle_time)
            birth_age = signal_candle_age(_fresh_ct, RM1_TIMEFRAME)
            born_stale = bool(
                kind == "entry"
                and birth_age is not None
                and birth_age > SIGNAL_MAX_CANDLE_LAG
            )
            payload = {"signal_snapshot": snap,
                       "gates_detail": fres.get("gates_detail"),
                       "risk_profile": RM1_RISK_PROFILE}
            if born_stale:
                payload["invalidation"] = {
                    "reason": "stale_at_birth", "candle_age": birth_age,
                    "max_lag": SIGNAL_MAX_CANDLE_LAG,
                }
            session.add(RadarSignal(
                symbol=symbol, strategy=RM1_STRATEGY_LABEL,
                timeframe=RM1_TIMEFRAME, signal_candle_time=candle_time,
                type=kind, price=price,
                state="invalidated" if born_stale else "live",
                payload=payload, signal_snapshot=snap,
                risk_profile=RM1_RISK_PROFILE,
                first_seen_at=now, last_evaluated_at=now,
                ended_at=now if born_stale else None,
            ))
            await session.commit()
            if born_stale:
                logger.warning(
                    "🛰️ R70 إشارة rm1 متقادمة عند الولادة: %s %s — خُزنت "
                    "invalidated ولا تُبث", symbol, kind)
                return 0
        # آخر إشارة بجوار العملة (§4.5)
        live_sig = {
            "symbol": symbol, "strategy": RM1_STRATEGY_LABEL,
            "timeframe": RM1_TIMEFRAME, "type": kind, "price": price,
            "state": "live", "signal_candle_time": candle_time,
            "discovered_at": _iso(now), "age_minutes": 0,
            "payload": payload, "signal_snapshot": snap,
            "risk_profile": RM1_RISK_PROFILE,
        }
        async with maker() as session:
            r2 = await session.get(RadarCoinState, symbol)
            if r2 is not None:
                r2.last_signal = live_sig
                await session.commit()
        from app.services.notifications_service import notify

        label = ("شراء rm1_2545" if kind == "entry" else "خروج rm1_2545 (MACD 4h/1h سلبِيّان دقيقتين)")
        await notify(
            "radar", "new_signal", "info",
            f"إشارة rm1 {'BUY' if kind == 'entry' else 'SELL'}: {symbol} · {label}",
            body=f"السعر {price} · الشمعة {candle_time}",
            payload={"target": {"lab": "radar", "tab": "signals",
                                "params": {"symbol": symbol}}},
        )
        # خروج ⇒ إطفاء إشارات الشراء الحية للعملة (سُبقت بخروج فعلي)
        if kind == "exit":
            async with maker() as session:
                rows = (await session.execute(
                    select(RadarSignal).where(
                        RadarSignal.symbol == symbol,
                        RadarSignal.strategy == RM1_STRATEGY_LABEL,
                        RadarSignal.timeframe == RM1_TIMEFRAME,
                        RadarSignal.state == "live",
                        RadarSignal.type == "entry",
                    )
                )).scalars().all()
                for r in rows:
                    r.state = "invalidated"
                    r.ended_at = now
                    r.last_evaluated_at = now
                await session.commit()
                # ✅ نُبقي إشارة الخروج الجديدة SELL ظاهرة في r2.last_signal ولا نمسحها!
        return 1

    async def _multi_strategy_broadcast(
        self, symbol: str, kind: str, radar_label: str, er: Dict[str, Any]
    ) -> int:
        """✅ MULTI-STRATEGY-V1: بث إشارة BUY/SELL للاستراتيجيات الإضافية (TITAN-PRIME · AEGIS-TITAN · APEX-SNIPER)."""
        snap = dict(er.get("signal_snapshot") or {})
        candle_time = int(er.get("buy_candle_time" if kind == "entry" else "sell_candle_time") or 0)
        price = float(er.get("price") or snap.get("price") or 0.0)
        if not candle_time or price <= 0:
            return 0
        maker = r70_session_maker()
        now = _utcnow()
        # بوابة السيولة على الدخول فقط (نفس LIVE-SYNC1)
        if kind == "entry" and R70_RADAR_MIN_QUOTE_VOL_24H > 0:
            try:
                cutoff = int(time.time() * 1000) - 86_400_000
                qv = 0.0
                for c in self.ring_read(symbol, "15m", limit=2000):
                    if (c.get("open_time") or 0) >= cutoff:
                        qv += float(c.get("close") or 0.0) * float(c.get("volume") or 0.0)
            except Exception:  # noqa: BLE001
                qv = -1.0
            if 0 <= qv < R70_RADAR_MIN_QUOTE_VOL_24H:
                return 0

        from app.services.strategy.live_registry import get_strategy_risk_profile
        rp = get_strategy_risk_profile(er.get("strategy_key"))
        async with maker() as session:
            existing = (await session.execute(
                select(RadarSignal).where(
                    RadarSignal.symbol == symbol,
                    RadarSignal.strategy == radar_label,
                    RadarSignal.timeframe == RM1_TIMEFRAME,
                    RadarSignal.signal_candle_time == candle_time,
                )
            )).scalar_one_or_none()
            if existing is not None:
                existing.last_evaluated_at = now
                existing.signal_snapshot = snap
                await session.commit()
                return 0
            if kind == "entry":
                last_sig = (await session.execute(
                    select(RadarSignal).where(
                        RadarSignal.symbol == symbol,
                        RadarSignal.strategy == radar_label,
                        RadarSignal.timeframe == RM1_TIMEFRAME,
                    ).order_by(RadarSignal.id.desc()).limit(1)
                )).scalar_one_or_none()
                _entry_dedup_sec = float((rp or {}).get("entry_broadcast_dedup_sec", 6 * 3600) or (6 * 3600))
                if (
                    last_sig is not None
                    and str(last_sig.type or "").lower() == "entry"
                    and last_sig.first_seen_at is not None
                    and (now - last_sig.first_seen_at).total_seconds() < _entry_dedup_sec
                ):
                    last_sig.last_evaluated_at = now
                    await session.commit()
                    return 0
            payload = {"signal_snapshot": snap, "risk_profile": rp}
            session.add(RadarSignal(
                symbol=symbol, strategy=radar_label,
                timeframe=RM1_TIMEFRAME, signal_candle_time=candle_time,
                type=kind, price=price, state="live",
                payload=payload, signal_snapshot=snap,
                risk_profile=rp,
                first_seen_at=now, last_evaluated_at=now,
            ))
            await session.commit()

        from app.services.notifications_service import notify
        st_name = snap.get("strategy_name") or radar_label
        await notify(
            "radar", "new_signal", "info",
            f"إشارة {st_name} {'BUY' if kind == 'entry' else 'SELL'}: {symbol}",
            body=f"السعر {price} · الشمعة {candle_time}",
            payload={"target": {"lab": "radar", "tab": "signals", "params": {"symbol": symbol}}},
        )
        if kind == "exit":
            async with maker() as session:
                rows = (await session.execute(
                    select(RadarSignal).where(
                        RadarSignal.symbol == symbol,
                        RadarSignal.strategy == radar_label,
                        RadarSignal.timeframe == RM1_TIMEFRAME,
                        RadarSignal.state == "live",
                        RadarSignal.type == "entry",
                    )
                )).scalars().all()
                for r in rows:
                    r.state = "invalidated"
                    r.ended_at = now
                    r.last_evaluated_at = now
                await session.commit()
        return 1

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
                _hot_t0 = time.monotonic()
                await self._hot_scan(s)
                self._last_hot_scan = _utcnow()
                _eff_hot_min = (
                    1 if (self._profile_of(s) == RM1_PROFILE and int(s.hot_scan_interval_minutes) == 5)
                    else max(1, int(s.hot_scan_interval_minutes))
                )
                # ✅ HOT-SNIPER-TURBO2: وتيرة القناص الفائق كل 20 ثانية (3× أسرع من الدقيقة — صفر تأخير!)
                if self._profile_of(s) == RM1_PROFILE and _eff_hot_min == 1:
                    _elapsed_sec = time.monotonic() - _hot_t0
                    await asyncio.sleep(max(3.0, 20.0 - _elapsed_sec))
                else:
                    _target_sec = max(30.0, float(_eff_hot_min * 60))
                    _elapsed_sec = time.monotonic() - _hot_t0
                    await asyncio.sleep(max(5.0, _target_sec - _elapsed_sec))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("🛰️ R70 نبضة المسح فشلت (تُعاد المحاولة)")
                await asyncio.sleep(30.0)

    async def _hot_scan(self, s: RadarSettings) -> None:
        # ✅ RADAR-RM1-2545 — مفتاح الوضع: فاحص القمع الحي أو الوضع القديم
        if self._profile_of(s) == RM1_PROFILE:
            return await self._hot_scan_rm1(s)
        t0 = time.monotonic()
        maker = r70_session_maker()
        async with maker() as session:
            states = (await session.execute(
                select(RadarCoinState)
            )).scalars().all()
        hot_syms = [
            r.symbol for r in states
            if r.section == "hot"
            and not _is_banned_stablecoin(r.symbol, getattr(s, "quote_asset", "USDT"))
        ]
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
                strategy_config_full=spec.get("strategy_config"),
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
            # ✅ LIVE-SYNC1 — إطفاء عند «لا إشارة الآن» أيضاً (إصلاح الزومبي):
            # state=waiting تعني «لا إشارة نشطة الآن» مثلها مثل invalidated —
            # إبقاؤها live يجعل الإشارة تتجاوز وقفها ١٣+ ساعة (BSPB/GMEB).
            if result.get("state") in ("invalidated", "waiting"):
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
        # ✅ LIVE-SYNC1 — بوابة السيولة: بث إشارة تحت 100k$/24س (افتراضياً)
        # يُكتم تشخيصياً (سجل ظل liquidity) ولا يُبث ولا يُخزَّن — التنفيذ
        # مستحيل عملياً (BSPB 26k$/GMEB 12k$ مقابل DODO 2,096k$).
        if R70_RADAR_MIN_QUOTE_VOL_24H > 0:
            try:
                step = candle_store.tf_ms(spec["timeframe"])
                cutoff = int(time.time() * 1000) - 86_400_000
                qv = 0.0
                for c in self.ring_read(symbol, spec["timeframe"], limit=2000):
                    if (c.get("open_time") or 0) >= cutoff:
                        qv += float(c.get("close") or 0.0) * float(
                            c.get("volume") or 0.0)
            except Exception:  # noqa: BLE001 — السيولة بلا حلقة: اسمح (تحفظ)
                qv = -1.0
            if 0 <= qv < R70_RADAR_MIN_QUOTE_VOL_24H:
                async with maker() as session:
                    session.add(RadarShadowLog(
                        symbol=symbol, gate="liquidity",
                        reason=(
                            f"إشارة مكتمومة: سيولة 24س {qv:,.0f}$ < "
                            f"{R70_RADAR_MIN_QUOTE_VOL_24H:,.0f}$ (LIVE-SYNC1)"),
                        payload={"strategy": spec["strategy"],
                                 "candle_time": candle_time,
                                 "quote_vol_24h": qv},
                    ))
                    await session.commit()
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
                # ✅ SELL-NEVER-STALE1: إشارة الخروج (exit) للسلامة — يُسجَّل signal_candle_time
                # ببداية اندفاع الماكد السلبي (قبل دقيقتين!) فكان R70FIX9 يقتلها خلال 4-8ث قبل
                # أن يلتقطها exec_supervisor! الآن تبقى إشارة الخروج حيّة 5 دقائق من ولادتها.
                if str(r.type or "").lower() == "exit":
                    seen_at = getattr(r, "first_seen_at", None)
                    if seen_at is None or (now - seen_at).total_seconds() < 300.0:
                        continue
                    age = int((now - seen_at).total_seconds() // 60)
                else:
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
            # ✅ GATE1-WINDOW — تشخيص نافذة بوابة ١ (مرئي في /health)
            "gate1": {
                "window_candles": self._gate1_window_target(),
                "env_var": self.GATE1_WINDOW_ENV,
                "read_errors": int(self.cycle_stats.get("gate1_read_errors", 0) or 0),
                "no_history_symbols": len(self._gate1_no_history_until),
            },
            # ✅ RADAR-RM1-2545 — وضع الماسح الحي في health
            "radar_profile": self._last_profile_echo or LEGACY_PROFILE,
            "broadcast": {
                "mode": "rest",
                # ✅ FRESH-STALENESS1: أخذ أحدث حلقة 1m/15m (بدل أول مفتاح قد يكون 1d/3d بعمر 23 ساعة!)
                "last_frame_age_ms": self._freshest_ring_age_ms(),
                "symbols": len({k[0] for k in self._rings}),
            },
            "budget": {
                "used_weight": self._fetcher.gate.used_weight,
                "limit_weight": self._fetcher.gate.rpm * 2,
                "window_seconds": 60,
            },
            "version": VERSION,
        }

    def _freshest_ring_age_ms(self) -> Optional[int]:
        """✅ FRESH-STALENESS1: أدنى عمر بين حلقات 1m/15m (أو أي حلقة متاحة)."""
        if not self._rings:
            return None
        preferred = [
            age for (sym, tf) in list(self._rings.keys())
            if tf in ("1m", "15m")
            for age in (self.ring_staleness_ms(sym, tf),)
            if age is not None
        ]
        if preferred:
            return min(preferred)
        any_ages = [
            age for (sym, tf) in list(self._rings.keys())
            for age in (self.ring_staleness_ms(sym, tf),)
            if age is not None
        ]
        return min(any_ages) if any_ages else None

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
        # ✅ FRESH-STALENESS1: توافق مع تعدد عمال uvicorn — قراءة أحدث نشاط من DB عند فراغ self._rings
        db_hot_ts = [r.last_hot_scan_at for r in states if getattr(r, "last_hot_scan_at", None)]
        db_cold_ts = [r.last_cold_check_at for r in states if getattr(r, "last_cold_check_at", None)]
        eff_hot = self._last_hot_scan or (max(db_hot_ts) if db_hot_ts else None)
        eff_cold = self._last_cold_cycle or (max(db_cold_ts) if db_cold_ts else None)
        age_ms = self._freshest_ring_age_ms()
        if age_ms is None and (eff_hot or eff_cold):
            latest_db = max(t for t in (eff_hot, eff_cold) if t is not None)
            try:
                now_utc = _utcnow()
                if latest_db.tzinfo is None:
                    now_utc = now_utc.replace(tzinfo=None)
                age_ms = max(0, int((now_utc - latest_db).total_seconds() * 1000))
            except Exception:
                age_ms = None
        is_fresh = bool(self._rings) or (age_ms is not None and age_ms <= 600_000)
        return {
            "counts": {
                "cold": cold, "hot": hot,
                "live_signals": int(live_signals),
                "bound_coins": bound, "adopted_coins": adopted,
            },
            "last_cold_cycle_at": _iso(eff_cold),
            "last_hot_scan_at": _iso(eff_hot),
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
            # ✅ GATE1-WINDOW + RADAR-RM1-2545 — تشخيص الوضع والنافذة
            "gate1_window": {
                "candles": self._gate1_window_target(),
                "read_errors": int(self.cycle_stats.get("gate1_read_errors", 0) or 0),
            },
            "radar_profile": self._profile_of(s),
            "staleness": {
                "broadcast_age_ms": age_ms,
                "level": "fresh" if is_fresh else "stale",
            },
            "sniper_latency": self.cycle_stats.get("sniper_latency"),
        }


#: المثال الوحيد للماسح (خيطه المشرف يُدار من دورة حياة التطبيق)
radar = RadarSupervisor()
