# app/liquidity_auto/worker.py
"""✅ LIQ-FUTURES-24-7-MASTER — خدمة خلفية asyncio مستقلة 24/7.

(الباب الأول — الباك-إند 24/7 مصدر الحقيقة والتنفيذ)

لا تعتمد على Celery القديم ولا تعدّله — خيط مشرف مستقل بنمط المحركات
الحيّة القائمة (R70) مع حلقة أحداث خاصة به:

  ⚙️ حلقة الغربال (كل ~45 ثانية):
     قراءة أحداث G-S1 الطازجة من ماسح السيولة القائم عبر نداء HTTP داخلي
     للقراءة فقط (GET /api/v1/radar/liquidity/live) — صفر تعديل على الماسح —
     ثم تقييمها ضد غربال LONG وغربال SHORT وتنفيذ المؤهل منها فور إغلاق
     شمعة الإشارة (وفق إعدادات auto_execute لكل مصدر).

  🎯 حلقة اختبار الفيبو (كل scan_interval_min دقيقة لكل فريم مفعّل):
     جلب أحدث 60 عملة فريدة لها launch_line > 0 (أو كل عملات السيولة خلال
     آخر 7 أيام) ثم تشغيل آلة الحالة السببية على آخر 120 شمعة مغلقة لكل
     عملة (شموع عبر GET /api/v1/market/candles/... — قراءة فقط) وأرشفة
     اللقطات في liq_retest_snapshots 24/7 (تعمل حتى لو أُغلق المتصفح)،
     وتنفيذ LONG للعملات التي انتقلت لتوّها إلى rebreak_now
     (💎 golden_only افتراضياً · dedup على rebreak_time_ms).

  🔄 حلقة المطابقة (فاصل ديناميكي — 45ث افتراضياً، QUIET-POLL-V5.1):
     reconciler.py — تحديث uPnL/ROE/MFE/MAE لكل مفتوحة، كشف الإغلاقات
     (hit_tp/hit_sl/closed_manual/liquidated)، إلغاء الأوامر اليتيمة، وجلب
     realizedPnl/commission الحقيقية. تعمل حتى لو أُوقف محرك التنفيذ
     (أمان المراكز المفتوحة أولوية قصوى).

مهاد الأمان (نفس عقود R70):
  * محرك واحد عبر كل عمال uvicorn (EngineBootGuard — قفل مستقل 47075).
  * كل الاستثناءات non-fatal: نبضة تفشل تُعاد، لا يُقتل المحرك أبداً.
  * عند الإقلاع: دورة مطابقة فورية (استشفاء ما أُغلق أثناء التوقف).

✅ BOOT-STATUS-V1 (إصلاح worker_running: false مع عمال متعددين):
  مع عمال uvicorn متعددين يعيش خيط العامل في عملية واحدة فقط (مالكة
  قفل الإقلاع 47075) — والطلبات التي تخدمها العمليات الأخرى كانت ترى
  worker_running=false وbalance=null من الذاكرة المحلية الفارغة.
  الحل: النبضة (كل 20 ثانية) تكتب في القاعدة:
    · engine_last_beat_at — طازجة ⇐ خيط العامل حي (مصدر حقيقة عابر للعمال).
    · engine_started_at — لحظة إقلاع الخيط الحقيقي.
    · stats_today مرآة كاملة {worker{pid}, balance, today, loops} —
      يقرؤها /status من أي عملية ويستنتج الحقيقة (_derive_engine_view).

✅ LOCK-WATCH-V1 (إصلاح سباق إعادة التشغيل — اكتُشف حياً أثناء E2E):
  عند إعادة تشغيل الخادم قد يقلع العامل الجديد بينما العملية القديمة لا
  تزال تُغلق ببطء (الماسح ينهي دورته) ⇐ القفل ما زال محجوزاً ⇐ العامل
  الجديد يكتفي بدور API فقط ولن يحاول الاستحواذ ثانية أبداً — المحرك
  يموت صامتاً ونبض القاعدة يتقادم.
  الحل: مراقب استحواذ ذاتي (خيط خفيف كل 30 ثانية) — عند تحرر القفل
  (موت المالك) يقلع خيط العامل في هذه العملية تلقائياً — تعافٍ ذاتي
  عابر للعمليات بلا أي تدخل يدوي.

✅ ZERO-MISS-CLOCK-SYNC-V4 (اصطياد الإشارات فور إغلاق الشمعة):
  1) مزامنة ساعة إغلاق الشموع لحلقة retest (Clock-Aligned Scheduling):
     استبدال النوم الأعمى sleep(scan_interval×60) — الذي كان يجعل توقيت
     الفحص يعتمد على لحظة إقلاع السيرفر (:10 · :25 · :40 · :55) فتصل
     الدورة بعد 10–14 دقيقة من إغلاق الشمعة والسعر انطلق — بحساب موعد
     إغلاق الشمعة القادم بدقة UTC + هامش استقرار +15 ثانية
     (seconds_until_next_candle_close):
       15m ⇐ :00:15 · :15:15 · :30:15 · :45:15  (تأخير 15–45 ثانية)
       30m ⇐ :00:15 · :30:15
       1h  ⇐ :00:15 من كل ساعة — ويُفحص قبل 15m عند رأس الساعة
     (الترتيب [1h · 30m · 15m] — إشارة الساعة أولوية خلال أول ~20 ثانية).
     عدد الدورات في الساعة كما هو (صفر حمل إضافي) وزمن الالتقاط ينخفض
     من ~11 دقيقة إلى ~15–45 ثانية.
  2) إصلاح التقاط إشارات الغربال (sieve_long + sieve_short): النقطة
     /radar/liquidity/live ترشّح على candle_time (وقت **فتح** الشمعة)
     والإحداث لا تُدرج إلا عند الإغلاق — فنافذة 8 دقائق القديمة كانت
     تُسقط كل أحداث 15m/1h نهائياً (سبب evaluated=0 الميداني). الآن:
     جلب واسع (60 دقيقة · 120 للساعة) + طزاجة تقييم 2×مدة الفريم+5
     (35 دقيقة لـ 15m — تغطي دورة R72 ذات الـ 120 ثانية) + منع التكرار
     عبر dedup_key (UNIQUE) + ضربة ذيل عند :01/:16/:31/:46 فوق الدورة
     الدورية كل 45 ثانية.
  3) Pacing/Zero-Lag ضد تشبع uvicorn: تزامن Semaphore(3) + تنفس 0.15
     ثانية بين كل عملة والتي تليها + العملات الساخنة (الأحدث في G-S1)
     أولاً — تُنفّذ في أول 5–10 ثوانٍ من الدورة.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.liquidity_auto import storage
from app.liquidity_auto.retest_engine import (
    RetestPattern,
    STAGE_REBREAK_NOW,
    active_pattern,
    run_retest_scan,
    tf_ms,
)
from app.liquidity_auto.sieve_engine import (
    SignalCandidate,
    evaluate_sieve_long,
    evaluate_sieve_short,
    is_fresh_event,
    is_stable,
    is_tokenized_stock,
    sieve_fetch_age_minutes,
)

logger = logging.getLogger(__name__)

VERSION = "liq-auto-worker-1.0.0"

#: قفل إقلاع مستقل (47070..47074 مستخدمة — هذا 47075)
LIQ_AUTO_ENGINE_LOCK_KEY = 47075

#: عنوان الـAPI الداخلي للقراءة فقط (قابل للتخصيص بالبيئة)
INTERNAL_API_BASE = os.environ.get("LIQ_AUTO_API_BASE", "http://127.0.0.1:8000").rstrip("/")

#: دورة حلقة الغربال (ثانية) — تلتقط أحداث G-S1 خلال دقيقة من إغلاق الشمعة
SIEVE_POLL_SECONDS = 45.0

#: ✅ ZERO-MISS-CLOCK-SYNC-V4 — ضربة الذيل بعد إغلاق كل شمعة 15m:
#: فحص إضافي عند :01:00 · :16:00 · :31:00 · :46:00 (مباشرة بعد إتمام ماسح
#: R72 أول مسح عقب إغلاق شمعة 15m) — فوق النبضة الدورية كل 45 ثانية
SIEVE_TAIL_PULSE_OFFSET_SEC = 60

#: طول شبكة شموع الغربال (دقيقة) — ضربات الذيل على حدود 15m
SIEVE_TAIL_GRID_MIN = 15

#: ✅ QUIET-POLL-V5.1 — فاصل نداءات المطابقة على بايننس: صار ديناميكياً من
#: الإعدادات reconcile_interval_sec (افتراضي 45ث · نطاق [5..300] من الواجهة).
#: كان ثابتاً 6ث = 30 نداء/دقيقة موقعة إلى التستنت (43,200 نداء/يوم = لوح
#: سجلات كامل يومياً من httpx وحده). TP/SL أوامر مرتاحة على المنصة تُنفّذها
#: بايننس نفسها — هذه الدورة للكشف والتحديث فقط، و45ث أسرع 20× من أبطأ
#: مسح فيبو (15 دقيقة). هذه القيم حدود الحصر فقط.
RECONCILE_SECONDS = 5.0            # الحد الأدنى المسموح (clamp — مطابق ge=5 بالمخطط)
RECONCILE_DEFAULT_SECONDS = 45.0   # الافتراضي عند غياب/فساد الإعداد
RECONCILE_MAX_SECONDS = 300.0      # الحد الأعلى المسموح (مطابق le=300)

#: ✅ LOCK-WATCH-V1: دورة مراقب الاستحواذ الذاتي (ثانية) — قابل للتسريع
#: في الاختبارات (يُقرأ لحظة كل نبضة — بلا إعادة استيراد)
LOCK_WATCH_POLL_SECONDS = float(os.environ.get("LIQ_AUTO_LOCK_WATCH_SECONDS", "30"))

#: ✅ ZERO-MISS-CLOCK-SYNC-V4 — نافذة أحداث الغربال (دقيقة):
#: كانت 8 دقائق على candle_time (وقت **فتح** الشمعة) — والإحداث لا تُدرج
#: إلا عند الإغلاق ⇐ عمر الحدث لحظة اكتشافه ≥ 15 دقيقة لفريم 15m و≥ 60
#: للساعة ⇐ النافذة القديمة أسقطت كل أحداث 15m/1h نهائياً (سبب
#: sieve_*_evaluated=0 وlast_events=0 الميداني رغم وجود أحداث G-S1).
#: الاستبدال: جلب واسع (60 دقيقة · 120 للساعة — sieve_fetch_age_minutes)
#: + طزاجة للتقييم 2×مدة الفريم+5 دقيقة (is_fresh_event: 35 دقيقة لـ 15m)
#: + منع التكرار عبر dedup_key (UNIQUE) + حارس الانزلاق ±2%.
SIEVE_EVENT_AGE_MIN = 60  # مهمل للتوافق — الفعلي من sieve_fetch_age_minutes()

#: حجم صفحة جلب أحداث الغربال من النقطة (عقد النقطة: page_size ≤ 500)
SIEVE_FETCH_PAGE_SIZE = 100

#: نافذة أحداث اختبار الفيبو (7 أيام حرفياً من الوثيقة)
RETEST_EVENT_AGE_MIN = 7 * 24 * 60

#: أقصى عملات مفحوصة في دورة الفيبو (حرفياً: أحدث 60 عملة فريدة)
RETEST_MAX_SYMBOLS = 60

#: حد أمان الصفحات عند جلب أحداث الفيبو (500/صفحة × 6)
RETEST_EVENT_PAGE_CAP = 6

#: عدد الشموع المغلقة في نافذة آلة الحالة (حرفياً: آخر 120 شمعة)
RETEST_CANDLE_WINDOW = 120

#: هامش جلب الشموع (يغطي الشمعة الحية التي تُسقط دفاعياً)
RETEST_CANDLE_FETCH_LIMIT = 130

#: ✅ ZERO-MISS-CLOCK-SYNC-V4 — Pacing ضد تشبع uvicorn:
#: تزامن محدود إلى 3 عملات كحد أقصى + مهلة تنفس 0.15 ثانية بين كل
#: عملة والتي تليها (كانت 10 متوازية بلا تنفس — ترفع زمن الاستجابة
#: مؤقتاً أثناء دورات 60–120 عملة)
RETEST_FETCH_CONCURRENCY = 3
RETEST_FETCH_BREATH_SEC = 0.15

#: ✅ ZERO-MISS-CLOCK-SYNC-V4 — هامش استقرار إغلاق الشمعة (ثانية):
#: الشمعة تُفحص بعد إغلاقها بـ +15 ثانية لضمان استقرارها على بايننس
CANDLE_CLOSE_OFFSET_SEC = 15

#: دقائق كل فريم مدعوم في حلقة الفيبو
RETEST_TF_MINUTES: Dict[str, int] = {"15m": 15, "30m": 30, "1h": 60}

#: ترتيب الفحص عند رأس الساعة (الأكبر أولاً — إشارة الساعة أولوية:
#: تُلتقط خلال أول ~20 ثانية قبل أن يتحرك السعر)
RETEST_TF_PRIORITY: List[str] = ["1h", "30m", "15m"]

#: أقصى خطوة نوم مجزأ (ثانية) — استجابة فورية للإيقاف/تغيير الإعدادات
_LOOP_SLEEP_CHUNK_SEC = 20.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# ✅ ZERO-MISS-CLOCK-SYNC-V4 — معادلة الانتظار الصرفة (قابلة للاختبار الأحادي)
# ---------------------------------------------------------------------------
def seconds_until_next_candle_close(
    now_sec: float, interval_min: int = 15, offset_sec: int = 15,
) -> float:
    """ثواني الانتظار حتى موعد الفحص الدقيق بعد إغلاق الشمعة القادمة.

    موعد الفحص = حد الشمعة القادم (UTC خالص) + هامش استقرار +15 ثانية:
      15m ⇐ :00:15 · :15:15 · :30:15 · :45:15
      30m ⇐ :00:15 · :30:15
      1h  ⇐ :00:15 من كل ساعة (يُفحص قبل 15m عند رأس الساعة)
    معادلة حرفية من المواصفة — بلا أي اعتماد على لحظة إقلاع السيرفر
    (النوم الأعمى القديم كان يجعل التوقيت :10 · :25 · :40 · :55 حسب
    الإقلاع فتصل الدورة بعد 10–14 دقيقة من الإغلاق والسعر انطلق).
    """
    period = max(1, interval_min) * 60
    next_boundary = (int(now_sec // period) + 1) * period + offset_sec
    wait = next_boundary - now_sec
    return max(1.0, wait)


def retest_effective_period_min(tf: str, scan_interval_min: int = 15) -> int:
    """ال_period الفعلي لفريم الفيبو على شبكة حدود الشموع (دقيقة).

    فاصل المسح المضبوط أوسع من مدة الفريم يُمدد الشبكة لمضاعفات الفريم
    (احترام إعداد المستخدم) — وبغير ذلك تبقى الشبكة الأصلية للفريم حرفياً:
      interval=15 (الافتراضي) ⇐ 15m→15 · 30m→30 · 1h→60 (جدول المواصفة)
    """
    period = RETEST_TF_MINUTES.get(str(tf), 15)
    interval = max(1, int(scan_interval_min or 15))
    if interval <= period:
        return period
    multiples = (interval + period - 1) // period
    return int(multiples * period)


def order_retest_tfs(due: List[str]) -> List[str]:
    """ترتيب الفريمات المستحقة: الأكبر أولاً (1h · 30m · 15m) — أولوية
    إشارات الساعة عند رأس الساعة (تُفحص خلال أول ~20 ثانية من الإغلاق)."""
    priority = {tf: i for i, tf in enumerate(RETEST_TF_PRIORITY)}
    return sorted([tf for tf in due if tf in RETEST_TF_MINUTES],
                  key=lambda tf: priority.get(tf, 99))


def seconds_until_next_sieve_pulse(now_sec: float) -> float:
    """أقرب نبضة غربال: الدورة الدورية (كل 45 ثانية) أو ضربة الذيل على
    حدود 15m + 60 ثانية (:01:00 · :16:00 · :31:00 · :46:00).

    ذيل الربع الحالي يُلتقط إن لم يمر بعد (18:15:40 ⇐ نبضة عند 18:16:00
    بعد 20 ثانية) — وإلا ذيل الربع التالي.
    """
    periodic = now_sec + SIEVE_POLL_SECONDS
    grid = SIEVE_TAIL_GRID_MIN * 60
    bucket = int(now_sec // grid)
    tail = bucket * grid + SIEVE_TAIL_PULSE_OFFSET_SEC
    if tail <= now_sec:
        tail = (bucket + 1) * grid + SIEVE_TAIL_PULSE_OFFSET_SEC
    return max(1.0, min(periodic, tail) - now_sec)


class LiquidityAutoWorker:
    """خيط مشرف 24/7 + مدير الحلقات الثلاث."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_flag = threading.Event()
        self.running = False
        self.started_at: Optional[datetime] = None
        self.last_beat: float = 0.0
        self._boot_guard = None  # EngineBootGuard — يُنشأ كسولاً (استيراد آمن)
        self._boot_guard_created = False

        # حالة حية للعرض (/status) — تكتبها حلقة العامل وتقرؤها الراوتر
        # ✅ DEADLOCK-FIX-V1: RLock (إعادة دخول) — حزام أمان إضافي فوق
        # إزالة التداخل في _bump_today (أي تداخل مستقبلي لا يجمّد المحرك).
        self._status_lock = threading.RLock()
        self._boot_lock = threading.Lock()
        self._lock_watchdog: Optional[threading.Thread] = None
        self.status: Dict[str, Any] = {
            "worker_running": False,
            "engine_enabled": False,
            "started_at": None,
            "last_beat_at": None,
            "loops": {
                "sieve": {"last_run_ms": None, "last_events": 0, "last_error": None},
                "retest": {"last_run_ms": None, "last_symbols": 0, "last_snapshots": 0,
                           "last_new_rebreaks": 0, "last_error": None},
                "reconcile": {"last_run_ms": None, "last_closed": 0, "last_error": None,
                              "interval_sec": RECONCILE_DEFAULT_SECONDS},
            },
            "balance": {"wallet_usdt": None, "available_usdt": None, "at_ms": None},
            "positions_live": [],  # آخر لقطة positionRisk للمفتوحة
            # ✅ QUIET-POLL-V5.1: لقطة المراكز/الرصيد الخام من آخر دورة مطابقة
            # — تخدم /positions/live من أي عملية وبأي عدد طلبات دون نداء بايننس.
            "exchange_snapshot": {},
            "today": self._fresh_today(),
        }

        # ✅ QUIET-POLL-V5.1: عميل المطابقة الدائم — يُعاد بناؤه فقط عند تغيّر
        # الحساب أو الفشل (يوفر نداء /fapi/v1/time مع كل دورة).
        self._reconcile_client = None
        self._reconcile_client_key = None

        # مفاتيح معالجة الغربال (منع إعادة التقييم اللانهائية للحدث نفسه)
        self._processed_keys: set = set()

    # ------------------------------------------------------------------
    # دورة الحياة
    # ------------------------------------------------------------------
    def _ensure_boot_guard(self):
        if self._boot_guard_created:
            return self._boot_guard
        self._boot_guard_created = True
        try:
            from app.services.r70_boot_lock import EngineBootGuard

            self._boot_guard = EngineBootGuard("liq_auto", LIQ_AUTO_ENGINE_LOCK_KEY)
        except Exception:  # noqa: BLE001 — عزل كامل: القفل ليس شرط تشغيل
            self._boot_guard = None
        return self._boot_guard

    def start(self) -> bool:
        with self._boot_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            guard = self._ensure_boot_guard()
            if guard is not None and not guard.try_acquire():
                logger.info(
                    "liquidity_auto: المحرك يعمل في عامل آخر — تفعيل مراقب الاستحواذ "
                    "الذاتي (عند تحرر القفل يقلع المحرك هنا تلقائياً)"
                )
                self._start_lock_watchdog()
                return True
            self._boot_worker_thread()
            return True

    def _boot_worker_thread(self) -> None:
        """إقلاع خيط العامل فعلياً (المستدعي يضمن حيازة القفل أو غيابه)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_flag.clear()
        self.running = True
        if self.started_at is None:
            self.started_at = _utcnow()
        self._thread = threading.Thread(
            target=self._run_thread, name="liq-auto-worker", daemon=True
        )
        self._thread.start()
        logger.info("liquidity_auto: محرك التنفيذ الآلي 24/7 أقلع (خيط مشرف)")

    # ------------------------------------------------------------------
    # ✅ LOCK-WATCH-V1 — مراقب الاستحواذ الذاتي (تعافٍ بعد سباق الإقلاع)
    # ------------------------------------------------------------------
    def _start_lock_watchdog(self) -> None:
        """خيط خفيف يعيد محاولة الاستحواذ كل 30ث — عند موت المالك القديم
        يقلع المحرك في هذه العملية تلقائياً (لا موت صامت أبداً)."""
        if self._lock_watchdog is not None and self._lock_watchdog.is_alive():
            return
        self._lock_watchdog = threading.Thread(
            target=self._lock_watch_loop, name="liq-auto-lock-watchdog", daemon=True
        )
        self._lock_watchdog.start()

    def _lock_watch_loop(self) -> None:
        while not self._stop_flag.is_set():
            if self.running and self._thread is not None and self._thread.is_alive():
                return  # المحرك أقلع هنا فعلاً — لا حاجة للمراقبة
            time.sleep(LOCK_WATCH_POLL_SECONDS)
            if self._stop_flag.is_set():
                return
            if self.running and self._thread is not None and self._thread.is_alive():
                return
            guard = self._boot_guard
            if guard is None:
                # لا حارس متاح (fail-open) — أقلع مباشرة كالفلسفة الأصلية
                with self._boot_lock:
                    self._boot_worker_thread()
                return
            if guard.try_acquire():
                logger.info(
                    "liquidity_auto: تحرّر قفل الإقلاع (انتهى المالك السابق) — "
                    "إقلاع المحرك في هذا العامل تلقائياً (تعافٍ ذاتي)"
                )
                with self._boot_lock:
                    self._boot_worker_thread()
                return

    def stop(self) -> bool:
        self.running = False
        if self._boot_guard is not None:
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
            self._thread.join(timeout=10.0)
        self._thread = None
        # ✅ QUIET-POLL-V5.1: إغلاق العميل الدائم للمطابقة عند التوقف.
        cli, self._reconcile_client, self._reconcile_client_key = (
            self._reconcile_client, None, None)
        if cli is not None:
            try:
                self._loop.call_soon_threadsafe(
                    lambda: asyncio.ensure_future(cli.close()))
            except Exception:  # noqa: BLE001
                pass
        with self._status_lock:
            self.status["worker_running"] = False
        logger.info("liquidity_auto: محرك التنفيذ الآلي توقف")
        return True

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._supervise())
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: خيط العامل انهار")
        finally:
            try:
                self._loop.close()
            except Exception:  # noqa: BLE001
                pass
            self._loop = None

    async def _supervise(self) -> None:
        with self._status_lock:
            self.status["worker_running"] = True
            self.status["started_at"] = storage.dt_to_iso(self.started_at)
        self.last_beat = time.time()

        await storage.ensure_db()

        # ✅ BOOT-STATUS-V1: تسجيل لحظة إقلاع الخيط في القاعدة (عابر للعمال)
        # ✅ STATE-PERSIST-V5: استرجاع عدادات اليوم من المرآة المحفوظة —
        # إعادة التشغيل/النشر لم تعد تصفر سجل اليوم (إصلاح ميداني: العدادات
        # كانت تعيش في الذاكرة فقط فتُولد من جديد صفراً مع كل إقلاع).
        try:
            maker = storage.session_maker()
            async with maker() as session:
                row = await storage.get_config_row(session)
                row.engine_started_at = self.started_at
                await session.commit()
            self._restore_today_from_db(row)
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: تسجيل لحظة الإقلاع/استرجاع عدادات اليوم فشل (غير قاتل)")

        # استشفاء الإقلاع: دورة مطابقة فورية (الباب 9 §6)
        try:
            await self._reconcile_once(boot=True)
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: دورة استشفاء الإقلاع فشلت (غير قاتل)")

        tasks = [
            asyncio.create_task(self._sieve_loop()),
            asyncio.create_task(self._retest_loop()),
            asyncio.create_task(self._reconcile_loop()),
            asyncio.create_task(self._beat_loop()),
        ]
        while not self._stop_flag.is_set():
            await asyncio.sleep(5.0)
            self.last_beat = time.time()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with self._status_lock:
            self.status["worker_running"] = False

    # ------------------------------------------------------------------
    # حالة اليوم (عدادات تُصفّر مع بداية يوم UTC)
    # ------------------------------------------------------------------
    @staticmethod
    def _fresh_today() -> Dict[str, Any]:
        return {
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "sieve_long_evaluated": 0, "sieve_long_qualified": 0,
            "sieve_short_evaluated": 0, "sieve_short_qualified": 0,
            "retest_scans": 0, "retest_new_rebreaks": 0,
            "executed": 0, "skipped": 0, "errors": 0,
        }

    def _today(self) -> Dict[str, Any]:
        with self._status_lock:
            today = self.status["today"]
            now_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if today.get("date") != now_date:
                self.status["today"] = self._fresh_today()
                today = self.status["today"]
            return today

    def _bump_today(self, key: str, amount: int = 1) -> None:
        # ✅ DEADLOCK-FIX-V1: لا تستدعِ _today() من داخل القفل — القفل
        # الأصلي threading.Lock غير قابل لإعادة الدخول، والتداخل السابق
        # (_bump_today يمسك القفل ثم _today() يمسكه ثانية) جمدّ حلقة العامل
        # كاملة لحظة تقييم أول حدث حي (اكتُشف حياً بـ py-spy أثناء E2E:
        # خيط العامل متوقف في _today داخل _bump_today والرئيسي ينتظر القفل).
        with self._status_lock:
            now_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            today = self.status["today"]
            if today.get("date") != now_date:
                today = self._fresh_today()
                self.status["today"] = today
            today[key] = int(today.get(key, 0)) + amount

    # ------------------------------------------------------------------
    # ✅ STATE-PERSIST-V5 — استرجاع عدادات اليوم من المرآة عند الإقلاع
    # ------------------------------------------------------------------
    def _restore_today_from_db(self, cfg_row) -> bool:
        """استرجاع عدادات اليوم من stats_today المحفوظة (كتبتها النبضة كل 20ث).

        الشروط الصارمة:
          * التاريخ في المرآة = يوم UTC الحالي (مرآة أمس لا تُسترجع — عدّاد
            يوم جديد يبدأ من صفر حرفياً كما كان عقد /status دائماً).
          * الدمج على مفاتيح _fresh_today فقط — أي مفتاح غريب في المرآة
            لا يتسرب إلى الحالة الحية.
        """
        try:
            persisted = dict(getattr(cfg_row, "stats_today", None) or {})
            p_today = dict(persisted.get("today") or {})
            today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if not p_today or p_today.get("date") != today_utc:
                return False  # لا مرآة لليوم — إقلاع طبيعي بعدادات جديدة
            fresh = self._fresh_today()
            restored = 0
            for k in fresh.keys():
                if k == "date":
                    continue
                try:
                    fresh[k] = int(p_today.get(k, 0) or 0)
                    restored += 1
                except (TypeError, ValueError):
                    continue
            with self._status_lock:
                self.status["today"] = fresh
            if any(v for k, v in fresh.items() if k != "date"):
                logger.info(
                    "liquidity_auto STATE-PERSIST: عدادات اليوم استُرجعت من القاعدة "
                    "(أعاد الإقلاع لم يصفّرها) — %s",
                    {k: v for k, v in fresh.items() if k != "date"},
                )
            return restored > 0
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: استرجاع عدادات اليوم فشل (غير قاتل)")
            return False

    def _set_loop_state(self, loop_name: str, **kw) -> None:
        with self._status_lock:
            self.status["loops"][loop_name].update(kw)

    # ------------------------------------------------------------------
    # قراءة الإعدادات/الحساب (كل دورة — تغييرات الواجهة تسري فوراً)
    # ------------------------------------------------------------------
    async def _load_context(self) -> Optional[Dict[str, Any]]:
        maker = storage.session_maker()
        async with maker() as session:
            cfg = await storage.get_config_row(session)
            account = await storage.get_active_account(session)
            return {"cfg": cfg, "account": account}

    def _engine_active(self, ctx: Dict[str, Any]) -> bool:
        return bool(ctx["cfg"].engine_enabled)

    # ------------------------------------------------------------------
    # نوم مجزأ قابل للإيقاف الفوري (يستخدمه كل الحلقات الموقوتة)
    # ------------------------------------------------------------------
    async def _sleep_chunks(self, seconds: float) -> None:
        """نوم حتى `seconds` بخطوات ≤ 20 ثانية — استجابة فورية للإيقاف."""
        deadline = time.monotonic() + max(0.0, seconds)
        while not self._stop_flag.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(_LOOP_SLEEP_CHUNK_SEC, remaining))

    # ------------------------------------------------------------------
    # ⚙️ حلقة الغربال — أحداث G-S1 الطازجة ← تقييم ← تنفيذ
    # ✅ ZERO-MISS-CLOCK-SYNC-V4: النبضة الدورية كل 45 ثانية + ضربة ذيل
    # فورية عند :01:00 · :16:00 · :31:00 · :46:00 (مباشرة بعد إتمام ماسح
    # R72 أول مسح عقب إغلاق كل شمعة 15m) — عدد الدورات كما هو تقريباً
    # لكن الالتقاط يحدث خلال ~60–105 ثانية من الإغلاق بدل التأخير الأعمى.
    # ------------------------------------------------------------------
    async def _sieve_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await self._sieve_once()
            except Exception as exc:  # noqa: BLE001
                logger.exception("liquidity_auto: نبضة الغربال فشلت (غير قاتل)")
                self._set_loop_state("sieve", last_error=str(exc)[:300])
            await self._sleep_chunks(seconds_until_next_sieve_pulse(time.time()))

    async def _sieve_once(self) -> None:
        ctx = await self._load_context()
        if ctx is None:
            return
        cfg, account = ctx["cfg"], ctx["account"]
        if not self._engine_active(ctx):
            return  # المحرك متوقف — لا تنفيذ جديد (المطابقة تستمر في حلقتها)

        # ✅ CLOCK-SYNC-V4 — أحداث G-S1 بنافذة جلب مطابقة لعقد النقطة:
        # timeframe=15m · signal_type=S1 · age_minutes=60 (120 للساعة)
        # · page_size=100 · sort_by=newest — النقطة ترشّح على candle_time
        # (وقت فتح الشمعة) فلا بد من نافذة ≥ مدة الفريم وإلا صفر أحداث.
        tf = str(cfg.long_timeframe or "15m")
        rows = await self._fetch_gs1_events(
            timeframe=tf,
            signal_type=str(cfg.long_signal_type or "S1"),
            age_minutes=sieve_fetch_age_minutes(tf),
            pages=2,
        )
        # طزاجة للتقييم على فريم الحدث نفسه (2×مدة الفريم+5 — 35 دقيقة
        # لـ 15m) — لا نافذة ضيقة تُسقط الإشارة إذا تأخرت دورة R72؛
        # التكرار يمنعه dedup_key (UNIQUE) وحارس الانزلاق ±2%.
        now_ms = storage.now_ms()
        fresh = [
            r for r in rows
            if self._sieve_key(r) not in self._processed_keys
            and is_fresh_event(r, now_ms)
        ]
        self._set_loop_state("sieve", last_run_ms=storage.now_ms(), last_events=len(fresh))
        if not fresh:
            return

        maker = storage.session_maker()
        async with maker() as session:
            for row in fresh:
                key = self._sieve_key(row)
                self._processed_keys.add(key)
                symbol = str(row.get("symbol") or "")
                if not symbol or is_stable(symbol):
                    continue

                evaluated_long = evaluated_short = False
                # --- الغربال المشدّد LONG ---
                # ✅ CLOCK-SYNC-V4: العدّاد يُحدّث فور تقييم أي حدث جديد
                # (وليس فقط بعد التنفيذ) — شفافية كاملة في GET /status
                if cfg.long_enabled and str(cfg.sim_side_mode or "long") in ("long", "both"):
                    self._bump_today("sieve_long_evaluated")
                    evaluated_long = True
                    cand = evaluate_sieve_long(row, cfg)
                    if cand is not None:
                        self._bump_today("sieve_long_qualified")
                        if cfg.long_auto_execute and account is not None and account.enabled:
                            await self._execute_candidate(cand, session, account, cfg)
                        else:
                            self._processed_keys.add(key)
                    else:
                        row["_key"] = key
                # --- البيع على المكشوف SHORT ---
                if cfg.short_enabled and str(cfg.sim_side_mode or "long") in ("short", "both"):
                    self._bump_today("sieve_short_evaluated")
                    evaluated_short = True
                    cand_s = evaluate_sieve_short(row, cfg)
                    if cand_s is not None:
                        self._bump_today("sieve_short_qualified")
                        if cfg.short_auto_execute and account is not None and account.enabled:
                            await self._execute_candidate(cand_s, session, account, cfg)

                # تقليم الذاكرة (مفاتيح آخر ساعة فقط)
                if len(self._processed_keys) > 20000:
                    self._processed_keys = set(list(self._processed_keys)[-10000:])

    @staticmethod
    def _sieve_key(row: Dict[str, Any]) -> str:
        return (
            f"{row.get('symbol')}|{row.get('timeframe')}|{row.get('signal')}"
            f"|{row.get('candle_time')}"
        )

    # ------------------------------------------------------------------
    # 🎯 حلقة اختبار الفيبو — آلة الحالة السببية + الأرشفة + التنفيذ
    # ✅ ZERO-MISS-CLOCK-SYNC-V4 — Clock-Aligned Scheduling:
    # استبدال النوم الأعمى sleep(scan_interval×60) بموعد إغلاق الشمعة
    # القادم بدقة UTC + هامش استقرار +15 ثانية:
    #   15m ⇐ :00:15 · :15:15 · :30:15 · :45:15  (تأخير 15–45 ثانية)
    #   30m ⇐ :00:15 · :30:15
    #   1h  ⇐ :00:15 من كل ساعة — ويُفحص قبل 15m عند رأس الساعة
    # (الترتيب [1h · 30m · 15m] — الأكبر أولاً) حتى تُلتقط إشارة الساعة
    # خلال أول ~20 ثانية قبل أن يتحرك السعر.
    # عدد الدورات في الساعة كما هو (صفر حمل إضافي) — لكن زمن الالتقاط
    # ينخفض من ~11 دقيقة إلى ~15–45 ثانية (ميزة مزدوجة).
    # ------------------------------------------------------------------
    async def _retest_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                ctx = await self._load_context()
                if ctx is not None:
                    cfg = ctx["cfg"]
                    # الأرشفة 24/7 تعمل دائماً عند تفعيل الراصد (حتى لو أُوقف
                    # محرك التنفيذ أو أُغلق المتصفح) — التنفيذ وحده مقيّد
                    # بـ engine_enabled داخل _maybe_execute_rebreak
                    if cfg.retest_enabled:
                        due_tfs, wake_wait = self._retest_next_wake(cfg)
                        if due_tfs:
                            await self._sleep_chunks(wake_wait)
                            if self._stop_flag.is_set():
                                return
                            # إعادة قراءة الإعدادات لحظة التنفيذ (النبضة تجلب
                            # التغييرات فوراً) ثم فحص الفريمات المستحقة
                            ctx2 = await self._load_context()
                            cfg2 = (ctx2 or ctx)["cfg"]
                            if cfg2.retest_enabled:
                                await self._retest_scan_due(cfg2, due_tfs)
                            continue
                # لا فريمات مفعلة/راصد متوقف ⇐ نوم هادئ قصير وإعادة فحص
                await self._sleep_chunks(60.0)
            except Exception as exc:  # noqa: BLE001
                logger.exception("liquidity_auto: نبضة اختبار الفيبو فشلت (غير قاتل)")
                self._set_loop_state("retest", last_error=str(exc)[:300])
                await self._sleep_chunks(60.0)

    def _retest_next_wake(
        self, cfg: storage.LiqAutoConfig,
    ) -> tuple[List[str], float]:
        """الفريمات المستحقة في أقرب موعد إيقاظ + ثواني الانتظار حتىه.

        لكل فريم مفعّل: موعده = حد الشمعة القادم لشبكته الفعّالة + 15 ثانية.
        أقرب موعد يفوز، وكل فريم يشاركه الحد نفسه (رأس الساعة مثلاً)
        يُفحص معه بترتيب الأولوية [1h · 30m · 15m].
        """
        tfs = self._retest_tfs(cfg)
        if not tfs:
            return [], 0.0
        interval_min = max(1, int(cfg.retest_scan_interval_min or 15))
        now_sec = time.time()
        candidates: Dict[str, float] = {
            tf: now_sec + seconds_until_next_candle_close(
                now_sec,
                retest_effective_period_min(tf, interval_min),
                CANDLE_CLOSE_OFFSET_SEC,
            )
            for tf in tfs
        }
        wake_at = min(candidates.values())
        due = order_retest_tfs(
            [tf for tf, at in candidates.items() if at <= wake_at + 5.0]
        )
        return due, max(1.0, wake_at - now_sec)

    async def _retest_scan_due(
        self, cfg: storage.LiqAutoConfig, due_tfs: List[str],
    ) -> Dict[str, Any]:
        """فحص الفريمات المستحقة بالترتيب (الأكبر أولاً) + تحديث الحالة والعلامات."""
        summary = {"symbols": 0, "snapshots": 0, "new_rebreaks": 0, "per_tf": {}}
        for tf in due_tfs:
            per = await self._retest_scan_tf(cfg, tf)
            summary["symbols"] += per["symbols"]
            summary["snapshots"] += per["snapshots"]
            summary["new_rebreaks"] += per["new_rebreaks"]
            summary["per_tf"][tf] = per
        self._set_loop_state(
            "retest",
            last_run_ms=storage.now_ms(),
            last_symbols=summary["symbols"],
            last_snapshots=summary["snapshots"],
            last_new_rebreaks=summary["new_rebreaks"],
        )
        # حفظ لحظة آخر مسح لكل فريم (حالة عابرة للعمال عبر القاعدة)
        try:
            maker = storage.session_maker()
            async with maker() as session:
                row = await storage.get_config_row(session)
                marks = dict(row.last_retest_scan_at or {})
                now_ms = storage.now_ms()
                for tf in due_tfs:
                    marks[tf] = {"at_ms": now_ms}
                row.last_retest_scan_at = marks
                await session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("liquidity_auto: تحديث لحظة آخر مسح فشل (غير قاتل)")
        return summary

    @staticmethod
    def _retest_tfs(cfg: storage.LiqAutoConfig) -> List[str]:
        tfs = []
        raw = getattr(cfg, "retest_timeframes", None) or []
        for tf in raw:
            if tf in ("15m", "30m", "1h"):
                tfs.append(tf)
        if not tfs:
            primary = str(cfg.retest_timeframe or "1h")
            if primary in ("15m", "30m", "1h"):
                tfs = [primary]
            else:
                tfs = ["1h"]
        return sorted(set(tfs))

    async def _retest_scan_tf(self, cfg: storage.LiqAutoConfig, tf: str) -> Dict[str, Any]:
        now_ms = storage.now_ms()
        per: Dict[str, Any] = {"symbols": 0, "snapshots": 0, "new_rebreaks": 0}

        # 1) خريطة خطوط الانطلاق من أحداث G-S1 (آخر 7 أيام — كل الأنواع)
        events = await self._fetch_gs1_events(
            timeframe="all", signal_type="all",
            age_minutes=RETEST_EVENT_AGE_MIN, pages=RETEST_EVENT_PAGE_CAP,
        )
        launch_map: Dict[str, Dict[str, Any]] = {}
        for row in events:  # مرتبة من الأحدث — أول ظهور هو الأحدث
            symbol = str(row.get("symbol") or "")
            launch = float(row.get("launch_line") or 0.0)
            if not symbol or launch <= 0 or is_stable(symbol) or is_tokenized_stock(symbol):
                continue
            current = launch_map.get(symbol)
            # نفضّل حدث نفس الفريم؛ وإلا أول (أحدث) حدث
            if current is None:
                launch_map[symbol] = row
            elif str(row.get("timeframe")) == tf and str(current.get("timeframe")) != tf:
                launch_map[symbol] = row
        if not launch_map:
            return per

        # أحدث 60 عملة فريدة (حرفياً من الوثيقة)
        symbols = list(launch_map.keys())[:RETEST_MAX_SYMBOLS]
        # ✅ CLOCK-SYNC-V4 — أولوية فورية للعملات الساخنة: ترتيب من الأحدث
        # نشاطاً في G-S1 إلى الأقدم (بأحدث شمعة إشارة) حتى تُنفَّذ العملات
        # الساخنة في أول 5–10 ثوانٍ من الدورة دون انتظار بقية القائمة
        symbols.sort(
            key=lambda s: -int(launch_map[s].get("candle_time") or 0)
        )
        per["symbols"] = len(symbols)

        # 2) جلب الشموع + آلة الحالة
        # ✅ CLOCK-SYNC-V4 — Pacing/Zero-Lag ضد تشبع uvicorn:
        #   · تزامن محدود Semaphore(3) كحد أقصى (كانت 10 متوازية)
        #   · مهلة تنفس 0.15 ثانية بين كل عملة والتي تليها
        #   · العملات الساخنة أولاً (مرتبة أعلاه من الأحدث نشاطاً)
        sem = asyncio.Semaphore(RETEST_FETCH_CONCURRENCY)
        maker = storage.session_maker()

        async def _scan_one(symbol: str) -> None:
            async with sem:
                try:
                    candles = await self._fetch_candles(symbol, tf, RETEST_CANDLE_FETCH_LIMIT)
                    if not candles:
                        return
                    row = launch_map[symbol]
                    patterns = run_retest_scan(
                        candles,
                        launch_line=float(row.get("launch_line") or 0.0),
                        vol_ratio_hint=float(row.get("vol_ratio") or 0.0),
                        tf=tf,
                        now_ms=now_ms,
                    )
                    if not patterns:
                        return
                    last_price = float(candles[-1].get("close") or 0.0) or None
                    async with maker() as session:
                        await self._persist_patterns(
                            session, cfg, tf, symbol, patterns, last_price, row, now_ms,
                        )
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "liquidity_auto: فحص الفيبو لـ %s (%s) فشل (غير قاتل)", symbol, tf,
                    )

        tasks = []
        for s in symbols:  # الأحدث نشاطاً أولاً — تنفس بين كل عملة والتي تليها
            if self._stop_flag.is_set():
                break
            tasks.append(asyncio.create_task(_scan_one(s)))
            await asyncio.sleep(RETEST_FETCH_BREATH_SEC)
        if tasks:
            await asyncio.gather(*tasks)
        per["snapshots"] = len(symbols)
        return per

    async def _persist_patterns(
        self,
        session,
        cfg: storage.LiqAutoConfig,
        tf: str,
        symbol: str,
        patterns: List[RetestPattern],
        last_price: Optional[float],
        source_row: Dict[str, Any],
        now_ms: int,
    ) -> None:
        """أرشفة اللقطات (upsert) + تنفيذ انتقالات rebreak الجديدة."""
        from sqlalchemy import select as sa_select

        tp_pct = float(cfg.retest_tp_pct or 15.0)
        sl_pct = float(cfg.retest_sl_pct or 7.0)

        # كل أنماط النافذة الحالية (لتمييز المتقادم)
        current_keys = set()
        for p in patterns:
            current_keys.add(int(p.first_break_time_ms))

        # الأنماط القائمة غير الأرشيفية لهذا الرمز/الفريم
        existing_rows = (
            await session.execute(
                sa_select(storage.LiqRetestSnapshot).where(
                    storage.LiqRetestSnapshot.timeframe == tf,
                    storage.LiqRetestSnapshot.symbol == symbol,
                )
            )
        ).scalars().all()

        for p in patterns:
            snap = p.to_snapshot_dict(last_price, tp_pct, sl_pct)
            row = next(
                (r for r in existing_rows
                 if int(r.first_break_time_ms or 0) == int(p.first_break_time_ms)),
                None,
            )
            newly_rebroken = False
            if row is None:
                row = storage.LiqRetestSnapshot(
                    timeframe=tf,
                    symbol=symbol,
                    first_break_time_ms=int(p.first_break_time_ms),
                    launch_line=p.launch_line,
                    launch_source_tf=str(source_row.get("timeframe") or ""),
                    row_json={
                        "gs1_event": {
                            "signal": source_row.get("signal"),
                            "timeframe": source_row.get("timeframe"),
                            "candle_time": source_row.get("candle_time"),
                            "vol_ratio": source_row.get("vol_ratio"),
                            "detected_at": source_row.get("detected_at"),
                        }
                    },
                    first_seen_at_ms=now_ms,
                )
                session.add(row)
                existing_rows.append(row)
                if p.stage == STAGE_REBREAK_NOW:
                    newly_rebroken = True
            else:
                # انتقال جديد إلى rebreak_now منذ آخر مسح؟
                if (
                    p.stage == STAGE_REBREAK_NOW
                    and row.stage != STAGE_REBREAK_NOW
                ):
                    newly_rebroken = True

            # تحديث الحقول الحية
            row.stage = snap["stage"]
            row.is_golden_explosion = bool(snap["is_golden_explosion"])
            row.archived_only = bool(snap["archived_only"])
            row.cancel_reason = snap["cancel_reason"]
            row.current_price = snap["current_price"]
            row.dist_from_launch_pct = snap["dist_from_launch_pct"]
            row.first_peak_price = snap["first_peak_price"]
            row.first_peak_pct = snap["first_peak_pct"]
            row.retest_low_price = snap["retest_low_price"]
            row.retest_depth_pct = snap["retest_depth_pct"]
            row.bounce_from_retest_pct = snap["bounce_from_retest_pct"]
            row.initial_vol_mult = snap["initial_vol_mult"]
            row.has_initial_liquidity = snap["has_initial_liquidity"]
            row.held_fibo_floor = snap["held_fibo_floor"]
            row.score = snap["score"]
            row.retest_time_ms = snap["retest_time_ms"]
            row.retest_low_time_ms = snap["retest_low_time_ms"]
            row.rebreak_time_ms = snap["rebreak_time_ms"]
            row.confirmed_entry_json = snap["confirmed_entry_json"]
            row.early_entry_json = snap["early_entry_json"]
            row.last_seen_at_ms = now_ms

            # ✅ شرط التنفيذ: انتقلت لتوّها إلى rebreak_now (أو لا أمر مسبق
            # على نفس rebreak_time_ms) + طزاجة كافية + golden_only
            if newly_rebroken and p.entry_price is not None:
                await self._maybe_execute_rebreak(
                    session, cfg, tf, symbol, p, row, now_ms,
                )

        # أنماط خرجت من نافذة الـ120 شمعة ⇐ أرشفة
        for r in existing_rows:
            if int(r.first_break_time_ms or 0) not in current_keys:
                r.archived_only = True

        await session.commit()

    async def _maybe_execute_rebreak(
        self,
        session,
        cfg: storage.LiqAutoConfig,
        tf: str,
        symbol: str,
        pattern: RetestPattern,
        row: storage.LiqRetestSnapshot,
        now_ms: int,
    ) -> None:
        from app.liquidity_auto.sieve_engine import SignalCandidate

        # التنفيذ الفعلي مشروط بمحرك التنفيذ الآلي مفعّلاً (الأرشفة دائماً)
        if not bool(cfg.engine_enabled):
            return
        if not cfg.retest_auto_execute:
            return
        if cfg.retest_golden_only and not pattern.is_golden_explosion:
            return
        if pattern.entry_price is None or pattern.rebreak_time_ms is None:
            return
        # طزاجة الانفجار: ضمن ~2×(فاصل المسح أو مدة الشمعة) — لا تنفيذ
        # لانفجارات قديمة تظهر لأول مرة بعد إعادة التشغيل
        freshness_ms = max(
            int(cfg.retest_scan_interval_min or 15) * 60_000, tf_ms(tf)
        ) * 2
        if now_ms - int(pattern.rebreak_time_ms) > freshness_ms:
            return

        candidate = SignalCandidate(
            source="fibo_retest",
            symbol=symbol,
            side="LONG",
            signal_price=float(pattern.entry_price),
            signal_time_ms=int(pattern.rebreak_time_ms),
            tp_pct=float(cfg.retest_tp_pct or 15.0),
            sl_pct=float(cfg.retest_sl_pct or 7.0),
            timeframe=tf,
            signal_label="💎 اختبار الفيبو — انفجار ثانٍ مؤكد",
            is_golden_explosion=bool(pattern.is_golden_explosion),
            extra={
                "launch_line": pattern.launch_line,
                "retest_low": pattern.retest_low,
                "initial_vol_mult": pattern.initial_vol_mult,
                "held_fibo_floor": pattern.held_fibo_floor,
            },
        )
        # dedup على rebreak_time_ms حرفياً (الباب 2.3 §3)
        existing = await storage.find_trade_by_dedup(session, candidate.dedup_key)
        if existing is not None:
            return
        account = await storage.get_active_account(session)
        if account is None or not account.enabled:
            return
        await self._execute_candidate(candidate, session, account, cfg)
        self._bump_today("retest_new_rebreaks")

    # ------------------------------------------------------------------
    # 🔄 حلقة المطابقة — تعمل دائماً (حتى مع محرك متوقف) لأمان المراكز
    # ------------------------------------------------------------------
    async def _reconcile_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                await self._reconcile_once()
            except Exception as exc:  # noqa: BLE001
                logger.exception("liquidity_auto: نبضة المطابقة فشلت (غير قاتل)")
                self._set_loop_state("reconcile", last_error=str(exc)[:300])
                self._drop_reconcile_client()   # ✅ QUIET-POLL-V5.1
            # ✅ QUIET-POLL-V5.1: الفاصل من الإعدادات (45ث افتراضياً) — يُقرأ
            # لحظة كل دورة فتعديلات الواجهة تسري فوراً. كان 6ث ثابتة.
            await asyncio.sleep(await self._current_reconcile_interval())

    async def _current_reconcile_interval(self) -> float:
        """✅ QUIET-POLL-V5.1 — قراءة فاصل المطابقة من صف الإعدادات مع حصر
        [RECONCILE_SECONDS .. RECONCILE_MAX_SECONDS] (5..300). أي فشل في
        القراءة ⇐ الافتراضي 45ث (لا يمنع الحلقة أبداً)."""
        try:
            maker = storage.session_maker()
            async with maker() as session:
                cfg = await storage.get_config_row(session)
                raw = cfg.reconcile_interval_sec
            val = float(raw) if raw else RECONCILE_DEFAULT_SECONDS
            return max(RECONCILE_SECONDS, min(RECONCILE_MAX_SECONDS, val))
        except Exception:  # noqa: BLE001
            return RECONCILE_DEFAULT_SECONDS

    def _shared_reconcile_client(self, account):
        """✅ QUIET-POLL-V5.1 — عميل دائم لحلقة المطابقة.

        كان كل دورة تبني عميلاً جديداً ⇐ مزامنة /fapi/v1/time مع كل دورة
        (نداء رابع فوق balance+positionRisk). الآن: عميل واحد يُعاد بناؤه فقط
        عند تغيّر الحساب (id/is_testnet/المفاتيح). الاستدعاءات متتالية بلا
        await بين الفحص والاستخدام — آمن في حلقة asyncio واحدة."""
        key = (int(account.id), bool(account.is_testnet),
               str(account.api_key_enc), str(account.api_secret_enc))
        if self._reconcile_client is not None and self._reconcile_client_key == key:
            return self._reconcile_client
        if self._reconcile_client is not None:
            try:
                asyncio.ensure_future(self._reconcile_client.close())
            except Exception:  # noqa: BLE001
                pass
        self._reconcile_client = self._client_for(account)
        self._reconcile_client_key = key
        return self._reconcile_client

    def _drop_reconcile_client(self) -> None:
        """إسقاط العميل الدائم (يُستدعى عند فشل الدورة) — يُبنى جديداً في التالية."""
        cli = self._reconcile_client
        self._reconcile_client = None
        self._reconcile_client_key = None
        if cli is not None:
            try:
                asyncio.ensure_future(cli.close())
            except Exception:  # noqa: BLE001
                pass

    async def _reconcile_once(self, boot: bool = False) -> None:
        from app.liquidity_auto.reconciler import recover_on_boot, reconcile

        maker = storage.session_maker()
        async with maker() as session:
            account = await storage.get_active_account(session)
            if account is None:
                return
            # ✅ QUIET-POLL-V5.1: عميل دائم + لا يُغلق هنا — يُغلق فقط عند
            # تغيّر الحساب/الفشل/التوقف (كان: عميل جديد لكل دورة + close).
            client = self._shared_reconcile_client(account)
            if boot:
                result = await recover_on_boot(session, client, account)
            else:
                result = await reconcile(session, client, account)

        with self._status_lock:
            bal = result.get("balance") or {}
            if bal.get("wallet_usdt") is not None:
                self.status["balance"] = {
                    "wallet_usdt": bal.get("wallet_usdt"),
                    "available_usdt": bal.get("available_usdt"),
                    "at_ms": storage.now_ms(),
                }
            self.status["loops"]["reconcile"].update(
                last_run_ms=storage.now_ms(),
                last_closed=int(result.get("closed", 0)),
                last_error=(result.get("errors") or [None])[0] if result.get("errors") else None,
            )
            # ✅ QUIET-POLL-V5.1: لقطة خام تخدم /positions/live لاحقاً —
            # أي عدد استطلاعات من الواجهة = صفر نداءات بايننس إضافية.
            self.status["exchange_snapshot"] = {
                "positions": dict(result.get("exchange_positions") or {}),
                "balance": dict(bal) if bal else None,
                "at_ms": storage.now_ms(),
            }
        # ✅ STATE-PERSIST-V5: أُغلقت مراكز ⇐ الحالة تغيّرت ⇐ نسخة احتياطية
        if int(result.get("closed", 0) or 0) > 0:
            storage.request_state_backup()

    # ------------------------------------------------------------------
    # نبض الحالة في القاعدة (عابر للعمال — /status يرى الحقيقة نفسها)
    # ✅ BOOT-STATUS-V1: النبضة تحمل مرآة الحالة الكاملة (worker/balance/
    # today/loops) في stats_today — أي عملية تخدم /status ترى المحرك.
    # ------------------------------------------------------------------
    def _status_mirror(self) -> Dict[str, Any]:
        """لقطة ذرية للحالة الحية — تُكتب في stats_today مع كل نبضة."""
        with self._status_lock:
            loops = {}
            for k, v in (self.status.get("loops") or {}).items():
                loops[k] = dict(v or {})
            return {
                "worker": {
                    "running": True,
                    "started_at": storage.dt_to_iso(self.started_at),
                    "pid": os.getpid(),
                    "version": VERSION,
                },
                "balance": dict(self.status.get("balance") or {}),
                "today": dict(self.status.get("today") or {}),
                # ✅ QUIET-POLL-V5.1: اللقطة تعبر العمليات عبر stats_today —
                # عملية بلا عامل (غير مالكة القفل) تخدم /positions/live منها.
                "exchange_snapshot": dict(self.status.get("exchange_snapshot") or {}),
                "loops": loops,
            }

    async def _beat_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                mirror = self._status_mirror()
                maker = storage.session_maker()
                async with maker() as session:
                    row = await storage.get_config_row(session)
                    row.engine_last_beat_at = _utcnow()
                    row.stats_today = mirror  # ✅ BOOT-STATUS-V1
                    await session.commit()
                # ✅ STATE-PERSIST-V5: مع كل نبضة (20ث) — ضمان أن آخر 20ث
                # من أي تغيير (عدادات/صفقات) لها نسخة احتياطية ولو لم يمرّ
                # بأي خطاف صريح.
                storage.request_state_backup()
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(20.0)

    # ------------------------------------------------------------------
    # التنفيذ الموحد لمرشح (الغربال أو الفيبو) — مع تجميع النتائج
    # ------------------------------------------------------------------
    async def _execute_candidate(
        self,
        candidate: SignalCandidate,
        session,
        account: storage.LiqAutoAccount,
        cfg: storage.LiqAutoConfig,
    ) -> None:
        from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
        from app.liquidity_auto import executor

        client = self._client_for(account)
        try:
            result = await executor.execute_signal(candidate, session, client, account, cfg)
            status = str(result.get("status", ""))
            if status == "error":
                self._bump_today("errors")
                logger.error(
                    "liquidity_auto: فشل تنفيذ %s %s — %s",
                    candidate.side, candidate.symbol, result.get("reason_ar"),
                )
            elif status.startswith("skipped"):
                self._bump_today("skipped")
            elif status in ("open", "closed_manual", "hit_tp", "hit_sl"):
                self._bump_today("executed")
                logger.info(
                    "liquidity_auto: نُفذت %s %s (%s) — صفقة #%s",
                    candidate.side, candidate.symbol, candidate.source,
                    result.get("trade_id"),
                )
            # ✅ STATE-PERSIST-V5: كل حدث تنفيذ/رفض/خطأ يستحق نسخة احتياطية
            storage.request_state_backup()
        finally:
            await client.close()

    @staticmethod
    def _client_for(account: storage.LiqAutoAccount):
        from app.liquidity_auto.binance_futures_client import BinanceFuturesClient
        from app.liquidity_auto.crypto import decrypt_pair

        api_key, api_secret = decrypt_pair(account.api_key_enc, account.api_secret_enc)
        return BinanceFuturesClient(
            api_key, api_secret, "testnet" if account.is_testnet else "live"
        )

    # ------------------------------------------------------------------
    # نداءات HTTP الداخلية للقراءة فقط (صفر تعديل على الماسح القديم)
    # ------------------------------------------------------------------
    async def _http_get(self, path: str, params: Dict[str, Any]) -> Any:
        url = f"{INTERNAL_API_BASE}{path}"
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()

    async def _fetch_gs1_events(
        self,
        timeframe: str = "all",
        signal_type: str = "all",
        age_minutes: int = 240,
        pages: int = 1,
    ) -> List[Dict[str, Any]]:
        """جلب أحداث G-S1 من نقطة الماسح القائمة (قراءة فقط حرفياً).

        ✅ CLOCK-SYNC-V4: page_size=100 لكل صفحة (عقد النقطة يقبله ضمن
        1..500) — نفس روح limit=100 من المواصفة بعقد النقطة الفعلي.
        """
        rows: List[Dict[str, Any]] = []
        page = 1
        while page <= max(1, pages):
            try:
                payload = await self._http_get(
                    "/api/v1/radar/liquidity/live",
                    {
                        "timeframe": timeframe,
                        "signal_type": signal_type,
                        "age_minutes": int(age_minutes),
                        "sort_by": "newest",
                        "page": page,
                        "page_size": SIEVE_FETCH_PAGE_SIZE,
                    },
                )
                data = (payload or {}).get("data") or {}
                batch = list(data.get("rows") or [])
                rows.extend(batch)
                meta = (payload or {}).get("meta") or {}
                total_pages = (
                    (int(meta.get("total_rows", 0)) + int(meta.get("page_size", 500)) - 1)
                    // max(1, int(meta.get("page_size", 500)))
                )
                if not batch or page >= total_pages:
                    break
                page += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("liquidity_auto: جلب أحداث G-S1 فشل: %s", exc)
                break
        return rows

    async def _fetch_candles(self, symbol: str, tf: str, limit: int) -> List[Dict[str, Any]]:
        """جلب الشموع من نقطة الشموع القائمة (قراءة فقط حرفياً)."""
        try:
            payload = await self._http_get(
                f"/api/v1/market/candles/crypto/{symbol}",
                {"timeframe": tf, "limit": int(limit)},
            )
            return list((payload or {}).get("candles") or [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("liquidity_auto: جلب شموع %s (%s) فشل: %s", symbol, tf, exc)
            return []


#: المفردة العالمية (المحرك الواحد عبر كل العمال)
liquidity_auto_worker = LiquidityAutoWorker()

__all__ = [
    "LiquidityAutoWorker",
    "liquidity_auto_worker",
    "INTERNAL_API_BASE",
    # ✅ ZERO-MISS-CLOCK-SYNC-V4 — معادلات نقية قابلة للاختبار الأحادي
    "seconds_until_next_candle_close",
    "seconds_until_next_sieve_pulse",
    "retest_effective_period_min",
    "order_retest_tfs",
    "RETEST_TF_MINUTES",
    "RETEST_TF_PRIORITY",
    "CANDLE_CLOSE_OFFSET_SEC",
    "RETEST_FETCH_CONCURRENCY",
    "RETEST_FETCH_BREATH_SEC",
    "SIEVE_FETCH_PAGE_SIZE",
]
