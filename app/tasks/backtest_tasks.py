# app/tasks/backtest_tasks.py
"""
مهمة Celery لتشغيل الباك-تست في الخلفية (Worker منفصل تماماً عن السيرفر).

- تبقى sync def (متوافقة مع Celery prefork) وتنشئ event loop خاصاً بها.
- تنشئ جلستها الخاصة من async_session_maker (لا تعتمد على جلسة الـ API).
- تستقبل config_dict كاملاً JSON-آمن (قادم من الراوتر عبر model_dump(mode="json")).
"""
import asyncio
import gc
import json
import os
import logging
import math
from datetime import datetime

import numpy as np
import pandas as pd

from app.celery_app import celery_app
from app.database import async_session_maker
from app.backtest.engine1 import BacktestEngine
from app.services.data_service import DataService
from app.backtest.schemas import BacktestConfig
from app.models.backtest_run import BacktestRun

logger = logging.getLogger(__name__)


async def _dispose_worker_async_state() -> None:
    """✅ R56 — كسر تلوث حلقات الأحداث بين مهام Celery المتتالية.

    كل مهمة تنشئ event loop خاصاً بها ثم تغلقه في finally — لكن مسبح
    اتصالات المحرك المشترك (asyncpg) والعميل المشترك لـ Redis يبقيان
    اتصالات مرتبطة بالحلقة المغلقة. المهمة التالية (على حلقة جديدة)
    تسحب تلك الاتصالات من المسبح فتفشل بـ:
      RuntimeError: Task ... got Future ... attached to a different loop
      RuntimeError: Event loop is closed
    (سجل الإنتاج: [R45] registry update failed + Redis get_cached failed
    في كل مهمة بعد الأولى — فتبدو المهمة عالقة PROGRESS في الواجهة
    ويَموت كاش الشموع داخل العامل).

    الإغلاق هنا في نهاية كل مهمة — على حلقة المهمة نفسها قبل إغلاقها —
    يضمن أن المهمة التالية تبدأ باتصالات جديدة على حلقتها الخاصة.
    العميل مستقل داخل عملية العامل فقط (عملية الـAPI لا تتأثر إطلاقاً).
    """
    try:
        from app.database.session import engine as _shared_engine
        await _shared_engine.dispose()
    except Exception:  # noqa: BLE001 — التنظيف لا يُفشل مهمة نجحت
        pass
    try:
        from app.database.redis_client import redis_client as _rc
        await _rc.disconnect()  # يردّها None ← إعادة اتصال نظيفة على حلقة المهمة التالية
    except Exception:  # noqa: BLE001
        pass


def _sanitize_nonfinite_inplace(obj):
    """✅ FIX-MEM2-INPLACE: تنقية ±inf/NaN/numpy في المكان نفسه (صفر نسخ إضافية
    في الذاكرة!) مع الحفاظ على كل الأعمدة وكل الشموع بت-بت."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, float):
                if math.isnan(v) or math.isinf(v):
                    obj[k] = None
            elif isinstance(v, (np.floating, np.integer)):
                fv = float(v)
                obj[k] = None if (math.isnan(fv) or math.isinf(fv)) else fv
            elif isinstance(v, (dict, list)):
                _sanitize_nonfinite_inplace(v)
            elif isinstance(v, (datetime, pd.Timestamp)):
                obj[k] = v.isoformat()
            elif isinstance(v, np.ndarray):
                obj[k] = _sanitize_nonfinite_inplace(v.tolist())
        return obj
    if isinstance(obj, list):
        for idx, v in enumerate(obj):
            if isinstance(v, float):
                if math.isnan(v) or math.isinf(v):
                    obj[idx] = None
            elif isinstance(v, (np.floating, np.integer)):
                fv = float(v)
                obj[idx] = None if (math.isnan(fv) or math.isinf(fv)) else fv
            elif isinstance(v, (dict, list)):
                _sanitize_nonfinite_inplace(v)
            elif isinstance(v, (datetime, pd.Timestamp)):
                obj[idx] = v.isoformat()
            elif isinstance(v, np.ndarray):
                obj[idx] = _sanitize_nonfinite_inplace(v.tolist())
        return obj
    return obj


def _sanitize_nonfinite(obj):
    """✅ R49 — إصلاح «Token "Infinity" is invalid»:

    json.dumps يكتب قيم float اللانهائية/NaN كنصوص حرفية (Infinity/NaN)
    **دون المرور بـ JSONEncoder.default** — فهي float أصلية وليست نوعاً
    مجهولاً. PostgreSQL يرفضها: invalid input syntax for type json،
    فتضيع نتيجة محاكاة ناجحة كاملة عند الحفظ (ثبت حياً في R49 على
    SOLUSDT 1m: sharpe/calmar = inf عند drawdown صفري).
    المعالجة المسبقة التكرارية تحوّل ±inf/NaN → None (JSON null) قبل
    أي dumps — وهو سلوك الافتراضيات السليمة في كل العقد.
    """
    if isinstance(obj, dict):
        return {k: _sanitize_nonfinite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_nonfinite(v) for v in obj]
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
    return obj


def clean_for_db(data):
    """
    تحويل جميع أنواع البيانات المعقدة (Datetime, Numpy, NaN, ±Infinity) إلى
    JSON عادي عبر roundtrip: dumps ثم loads.
    """
    class CleanEncoder(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, (datetime, pd.Timestamp)):
                return obj.isoformat()
            if isinstance(obj, (np.integer, np.floating)):
                return float(obj) if not math.isnan(obj) else None  # حماية من NaN
            if isinstance(obj, np.ndarray):
                return obj.tolist()
            return super().default(obj)

    try:
        # ✅ R49: المعالجة المسبقة إلزامية — default وحده لا يُستدعى أصلاً
        # لقيم float العادية (Infinity/NaN تمر كما هي إلى المخرجات النصية)
        data = _sanitize_nonfinite(data)
        return json.loads(json.dumps(data, cls=CleanEncoder, allow_nan=False))
    except Exception:
        logger.warning("Failed to clean data for JSON, returning raw")
        return {}


@celery_app.task(bind=True)
def run_backtest_task(self, config_dict: dict):
    """
    مهمة Celery لتشغيل الباك-تست في الخلفية.

    config_dict يجب أن يكون JSON-آمن (التواريخ ISO strings) — الراوتر يرسله
    عبر BacktestConfig.model_dump(mode="json").

    عند النجاح يرجع: {"status": "SUCCESS", "backtest_id": <id>} — الـ backtest_id
    يُنشأ داخل المهمة نفسها (سجل BacktestRun في قاعدة البيانات)، لذا يمكن
    استرجاعه عبر GET /status/{task_id} بعد انتهاء المهمة.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    self.update_state(state='PROGRESS', meta={'status': 'Starting Backtest Engine...'})

    try:
        result = loop.run_until_complete(_execute_backtest(config_dict, self))
        return {"status": "SUCCESS", "backtest_id": result}
    except Exception as e:
        # ✅ نرفع الاستثناء حتى يسجّل Celery الحالة FAILURE فعلياً
        # (النسخة السابقة كانت تُرجع dict وتبدو المهمة ناجحة).
        # ✅ R56 — أُزيل update_state(state="FAILURE") اليدوي: كان يكتب
        # نتيجة FAILURE بلا exc_type/exc_message ثم يتعثر celery نفسه في
        # mark_as_failure عند فكّها:
        #   ValueError: Exception information must include the exception type
        # (Pool callback raised exception — سجل الإنتاج 11:50:30).
        # الاستثناء المرفوع يوثّق السبب كاملاً في نتيجة المهمة، والسجل
        # الدائم يُقفله finish_failure داخل _execute_backtest.
        reason = str(e)[:400] or e.__class__.__name__
        logger.exception(f"❌ Backtest Task Failed: {reason}")
        raise
    finally:
        # ✅ R56 — التنظيف على حلقة المهمة نفسها قبل إغلاقها (انظر الدالة)
        try:
            loop.run_until_complete(_dispose_worker_async_state())
        except Exception:  # noqa: BLE001
            pass
        loop.close()


async def _execute_backtest(config_dict: dict, task_ref=None, session_maker=None):
    """تنفيذ الباك-تست كاملاً وحفظ النتيجة في BacktestRun

    ✅ الجولة 14.1: session_maker اختياري — مسار التشغيل الداخلي (بلا Celery)
    يمرّر مصنع جلسات معزول (محرك NullPool خاص بحلقة الخيط) لأن اتصالات
    المسبح المشترك مرتبطة بحلقة الـAPI. الافتراضي = المصنع المشترك كما هو.

    ✅ الجولة 45 — سجل العمليات + كاش الشموع:
    * ``config_dict["_r45_task_id"]`` (اختياري): رقم العملية التسلسلي الذي
      خصّصه الراوتر — عند وجوده تُحدَّث نسبة التقدم والمدة في جدول
      backtest_tasks طوال دورة الحياة (وينبثق قبل تحليل BacktestConfig
      حتى لا يرى pydantic مفتاحاً غريباً).
    * DataService يُغلَّف بـ CachedDataService: شموع الرمز/الفريم تُقرأ
      من قاعدة البيانات عند التغطية ويُجلب فقط الرأس الناقص فوقها —
      «اختبار سنة لبيتكوين بفريم الدقيقة» لا يعيد جلب 500 ألف شمعة
      مع كل استراتيجية جديدة. أي فشل داخل الكاش ⇦ جلب مباشر (سلوك
      اليوم) — لا كسر أبداً.
    """
    # ✅ R45: انبثاق رقم العملية قبل تحليل المخطط (مفتاح داخلي ليس من العقد)
    reg_id = config_dict.pop("_r45_task_id", None)
    reg = None
    if reg_id:
        try:
            from app.services.task_registry import TaskRegistry
            reg = TaskRegistry(session_maker=session_maker)
            await reg.update(
                int(reg_id), progress=8.0, phase="fetch",
                message="تحضير الشموع (كاش قاعدة البيانات)",
            )
        except Exception:  # noqa: BLE001 — السجل لا يوقف التشغيل أبداً
            reg = None

    # ✅ HEARTBEAT-WATCHDOG1 — نبض مستقل عن حلقة الأحداث لمهام النوافذ
    # الطويلة (BNBUSDT 1m من 2021): الجلب+المحاكاة+الحفظ كانت تسكن صمتاً
    # تاماً بين حدود المراحل (8/25/80/92%) فيحصدها reap_stale بعد 1800s
    # وهي حيّة تعمل. خيط النبض يحدّث updated_at (والتقدم الحي من المحرك)
    # كل 60s عبر مصنع جلسات معزول — لا يمس الحسابات إطلاقاً.
    hb_holder: dict = {}
    watchdog = None
    if reg_id:
        try:
            from app.services.task_registry import HeartbeatWatchdog
            watchdog = HeartbeatWatchdog(int(reg_id), holder=hb_holder).start()
        except Exception:  # noqa: BLE001 — النبض رفاهية لا شرط بقاء
            watchdog = None
            logger.warning("[HB1] تعذّر بدء خيط النبض (non-fatal)", exc_info=True)

    def _clear_hb_holder() -> None:
        """تصفير قناة التقدم عند حدود المراحل كي لا يكتب النبض رسالة قديمة."""
        try:
            hb_holder.clear()
        except Exception:  # noqa: BLE001
            pass

    def _engine_on_progress(info: dict) -> None:
        """إحصاءات المحرك الحية (sync) ← holder ← يقرأها خيط النبض كل 60s
        وينشرها للسجل: نسبة المحاكاة الحية داخل نطاق المرحلة 25→80%،
        فيرى المستخدم شريطاً يتحرك بدل 25% مجمّدة لساعات."""
        try:
            stage = info.get("stage")
            if stage == "sim":
                done = int(info.get("done") or 0)
                total = int(info.get("total") or 0) or 1
                frac = min(1.0, max(0.0, done / total))
                hb_holder["progress"] = 25.0 + 55.0 * frac
                hb_holder["message"] = (
                    f"المحاكاة ({info.get('symbol') or ''}): "
                    f"{done:,}/{total:,} شمعة ({100 * frac:.1f}%) — النبض مستمر"
                )
            elif stage == "fetch":
                hb_holder["message"] = (
                    f"جلب الشموع جاهز ({info.get('symbol') or ''}): "
                    f"{int(info.get('candles') or 0):,} شمعة"
                )
            elif stage == "simulate":
                hb_holder["message"] = (
                    f"بدء المحاكاة ({info.get('symbol') or ''}): "
                    f"{int(info.get('total') or 0):,} شمعة"
                )
        except Exception:  # noqa: BLE001 — التقدم لا يعطّل المحاكاة أبداً
            pass

    _session_maker = session_maker or async_session_maker
    async with _session_maker() as db:
        try:
            # 1. تجهيز البيئة (config JSON-آمن → pydantic يحلل التواريخ ISO)
            config = BacktestConfig(**config_dict)
            data_service = DataService(db)

            # ✅ R45 — كاش الشموع الدائم: وكيل شفاف حول جلب التاريخ
            cached_service = data_service
            _CachedDS = None
            try:
                from app.services.candle_cache import CachedDataService as _CachedDS
                cached_service = _CachedDS(
                    data_service, session_maker=_session_maker
                )
            except Exception:  # noqa: BLE001 — الكاش رفاهية لا شرط بقاء
                cached_service = data_service
                _CachedDS = None

            engine = BacktestEngine(cached_service)

            strategy_name = config.strategy_config.get('name', 'Unknown') if config.strategy_config else 'Default'
            logger.info(f"🚀 [Worker] Starting Backtest for strategy: {strategy_name}")

            # 2. تشغيل المحرك
            if reg:
                await reg.update(
                    int(reg_id), progress=25.0, phase="simulate",
                    message=f"تنفيذ المحاكاة (استراتيجية {strategy_name})",
                )
            _clear_hb_holder()
            result = await engine.run_backtest(
                config,
                on_progress=_engine_on_progress if reg_id else None,
            )

            if reg:
                _ds_stats = (
                    dict(cached_service.stats)
                    if _CachedDS is not None
                    and isinstance(cached_service, _CachedDS)
                    else None
                )
                await reg.update(
                    int(reg_id), progress=80.0, phase="compute",
                    message="حساب المقاييس المتقدمة",
                    meta_patch=_ds_stats,
                )
            _clear_hb_holder()
            if task_ref:
                task_ref.update_state(state='PROGRESS', meta={'status': 'Calculating Metrics & Saving...'})

            # 3. الملخص والمقاييس المتقدمة
            response_summary = {
                "name": config.name,
                "timeframe": config.timeframe,
                # ✅ الجولة 14.0 — صدى التوقيت لتحقق الواجهة من المحاذاة المطبّقة
                "timezone": str(getattr(config, "timezone", "UTC") or "UTC"),
                "tz_offset_minutes": int(getattr(config, "tz_offset_minutes", 0) or 0),
                "initial_capital": result.initial_capital,
                "final_capital": result.final_capital,
                "total_pnl": result.total_pnl,
                "total_pnl_percent": result.total_pnl_percent,
                # ✅ R74 — أساس النسبة الدقيق (رأس المال المُنشر فعلاً):
                # النسبة الرئيسية أعلاه صارت ÷ min(الذروة المُنشرة، رأس المال
                # الابتدائي) — الخامل مستبعد وأوضاع التراكم الكاملة بت-بت،
                # والأساس القديم مرجع صريح + كتلة الذروة/الإجمالي/الخامل.
                "total_pnl_percent_on_initial": getattr(
                    result, "total_pnl_percent_on_initial", None
                ),
                "capital_deployed": getattr(result, "capital_deployed", None) or {},
                "total_trades": result.total_trades,
                "winning_trades": result.winning_trades,
                "losing_trades": result.losing_trades,
                "win_rate": result.win_rate,
                "max_drawdown_percent": result.max_drawdown_percent,
                "sharpe_ratio": result.sharpe_ratio,
                "sortino_ratio": result.sortino_ratio,
                "calmar_ratio": result.calmar_ratio,
                "profit_factor": result.profit_factor,
                "expectancy": result.expectancy,
                "annual_return_percent": result.annual_return_percent,
                "execution_time_seconds": result.execution_time_seconds,
                "architecture_mode": "Strategy-Decision-Driven",
                # ✅ الجولة 12: الشفافية الحسابية الكاملة
                "fees_applied": float(getattr(result, "fees_applied", 0.0) or 0.0),
                "fill_model": str(getattr(result, "fill_model", "next_open") or "next_open"),
                "math_audit": getattr(result, "math_audit", {}) or {},
                # ✅ الجولة 14.1: ما طبّقه المحرك فعلاً من إعدادات المخاطر — شفافية تعاقدية
                "effective_config": getattr(result, "effective_config", None) or {},
            }

            advanced_metrics = {
                "volatility_annual": result.volatility_annual,
                "var_95": result.var_95,
                "cvar_95": result.cvar_95,
                "system_quality_number": result.system_quality_number,
                "kelly_criterion": result.kelly_criterion
            }

            clean_summary = clean_for_db(response_summary)
            clean_advanced_metrics = clean_for_db(advanced_metrics)

            # 4. تجهيز بيانات الشارت (الشموع + نقاط التداول + المنحنيات)
            #    model_dump(mode="json") يحوّل التواريخ تلقائياً — ثم clean_for_db
            #    يضمن خلوّ كل شيء من numpy/NaN.
            # ✅ FIX-MEM1 — وضع الحفظ الخفيف (BT_LIGHT_SAVE=1): على نوافذ
            # 1m الضخمة (182 ألف شمعة × ~30k شمعة بصرية × 40 حقلاً) كانت
            # سلسلة الحفظ (model_dump → sanitize نسخة → dumps نص → loads
            # نسخة → dumps للإدراج) تبني 3-4 نسخ متزامنة وتقتل العملية
            # بOOM على الأجهزة الصغيرة. الوضع الخفيف يخزّن كل شيء ما عدا
            # الشموع البصرية وقيم المؤشرات في الشارت (كل المقاييس والصفقات
            # والمنحنيات ورسومات البوابات — بما فيها lmr_gates — تبقى
            # كاملة بت-بت). الافتراضي مطفأ = سلوك السيرفر الحالي بت-بت.
            _light_save = str(os.environ.get("BT_LIGHT_SAVE", "0")) == "1"

            candles_as_dicts: list = []
            if _light_save:
                logger.info(
                    "BT_LIGHT_SAVE=1 — حفظ خفيف بلا visual_candles/indicator_data "
                    "المؤشرات لشارت الفرونت (المقاييس والصفقات كاملة).")
            else:
                # ✅ FIX-MEM1 — تحويل تدريجي مع تحرير فوري للشموع الأصلية:
                # كان بناء candles_as_dicts (نسخة) مع بقاء visual_candles
                # (النسخة الثانية) يضاعف الذروة — الآن نحرر كل دفعة شموع
                # حالما تُحوَّل (لا يغيّر شيئاً من القيم المخزنة بت-بت).
                _vc = result.visual_candles
                _vc_total = len(_vc)
                while _vc:
                    _batch = _vc[:500]
                    del _vc[:500]
                    for candle in _batch:
                        _d = candle.model_dump(mode="json")
                        _sanitize_nonfinite_inplace(_d)
                        candles_as_dicts.append(_d)
                    del _batch
                try:
                    result.visual_candles = []  # النتيجة لم تعد تحتاجها
                except Exception:
                    pass
                gc.collect()
                logger.info(
                    "BT full-save: %d visual candles serialized progressively (in-place)",
                    _vc_total)

            # ✅ FIX-MEM2-INPLACE: تنظيف الميتاداتا الصغيرة عبر clean_for_db فقط،
            # ثم إلحاق visual_candles المنقّاة مسبقاً في مكانها بدون نسخها 3 مرات في الذاكرة!
            clean_chart_data = clean_for_db({
                "trade_points": result.trade_points,
                "equity_curve": result.equity_curve,
                "drawdown_curve": result.drawdown_curve,
                "trend_lines": getattr(result, "trend_drawings", None),
                "ll_break_gate": getattr(result, "ll_gate_drawings", None),
                "trailing_reclaim_drawings": getattr(result, "trailing_reclaim_drawings", None),
                "skipped_entry_points": getattr(result, "skipped_entry_points", None),
                "exec_ltf": getattr(result, "exec_ltf_drawings", None),
                "structure_drawings": getattr(result, "structure_drawings", None),
                "lmr_gates": getattr(result, "lmr_drawings", None),
                "macd_matrix": getattr(result, "macd_matrix_drawings", None),
            })
            clean_chart_data["visual_candles"] = [] if _light_save else candles_as_dicts
            del candles_as_dicts  # ✅ FIX-MEM1 — تحرير فوري قبل الإدراج
            gc.collect()

            # ✅ JSON-آمن بالكامل (كان config.dict() يحتوي datetime objects)
            clean_full_config = config.model_dump(mode="json")

            db_backtest = BacktestRun(
                id=result.id,
                name=config.name,
                summary={**clean_summary, **clean_advanced_metrics},
                chart_data=clean_chart_data,
                full_config=clean_full_config,
                total_pnl_percent=result.total_pnl_percent,
                win_rate=result.win_rate,
                total_trades=result.total_trades,
                timeframe=config.timeframe,
                symbol=config.symbols[0] if config.symbols else "Unknown"
            )

            # ✅ R44 — الحفظ عبر درع القفل: كل محاولة تعيد add (بعد rollback
            # يعود الكائن transient) ثم commit — بلا فقدان نتيجة محاكاة
            # ناجحة بخط قفل عابر كان يضيعها كاملة في الإنتاج.
            if reg:
                await reg.update(
                    int(reg_id), progress=92.0, phase="save",
                    message="حفظ النتيجة في قاعدة البيانات",
                )
            _clear_hb_holder()
            from app.database.session import with_lock_retry

            async def _commit_save() -> None:
                db.add(db_backtest)
                await db.commit()

            await with_lock_retry(
                _commit_save, what=f"save backtest {result.id}", session=db
            )
            logger.info(f"✅ [Worker] Backtest {result.id} saved to DB successfully.")

            # ✅ R45 — إقفال صف السجل بالمدة واللقطة السطحية
            if reg:
                _cache_meta = (
                    cached_service.last_meta.get("cache")
                    if _CachedDS is not None
                    and isinstance(cached_service, _CachedDS)
                    and isinstance(cached_service.last_meta, dict)
                    else None
                )
                await reg.finish_success(
                    int(reg_id),
                    backtest_id=result.id,
                    total_pnl_percent=float(result.total_pnl_percent or 0.0),
                    win_rate=float(result.win_rate or 0.0),
                    total_trades=int(result.total_trades or 0),
                    meta_patch={"cache": _cache_meta} if _cache_meta else None,
                )

            return result.id

        except Exception as e:
            await db.rollback()
            if reg:
                await reg.finish_failure(int(reg_id), error=e)
            logger.exception(f"Error during backtest execution: {e}")
            raise
        finally:
            # ✅ HEARTBEAT-WATCHDOG1 — إيقاف خيط النبض في كل مسارات الخروج
            # (النجاح والفشل): الحالة النهائية تُكتب قبله فلا «إحياء» أبداً.
            if watchdog is not None:
                watchdog.stop()


# =============================================================================
# ✅ R49 — المسار الموحد (exit_strategy) داخل عامل Celery بدل عملية الـAPI
# -----------------------------------------------------------------------------
# المشكلة المُثبتة: backtest1/run بمسار exit_strategy كان يشغل المحاكاة دائماً
# داخل عملية الـAPI (asyncio.to_thread). الخيط لا يوقف الحلقة لكنه يسرق GIL
# طوال المحاكاة (127 ثانية في إنتاج المستخدم على SOLUSDT 1m) فتتجمد بقية
# النقاط ويهلك healthcheck ثم تعاد تشغيل الحاوية.
# الحل: نفس الجسم (دورة الحياة/التقدم/الحفظ) لكن داخل العامل المنفصل —
# والراوتر يرسل إليه عند توفر الـ broker ويبقى المسار الداخلي درعاً عند غيابه.
# =============================================================================

@celery_app.task(bind=True)
def run_unified_exit_task(self, config_dict: dict):
    """
    مهمة Celery للمسار الموحد (محرك الخروج ج41 + استراتيجية zzfib*).

    نفس عقد _run_unified_exit_task داخل العملية حرفياً:
    PROGRESS (10/25/92%) → SUCCESS/FAILURE + حفظ BacktestRun + إقفال السجل
    عبر config_dict["_r45_task_id"].
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        result = loop.run_until_complete(_execute_unified_exit(config_dict, self))
        return {"status": "SUCCESS", "backtest_id": result}
    except Exception as e:
        # ✅ R56 — نفس إصلاح run_backtest_task: بلا update_state(FAILURE)
        # يدوي (كان يكسر mark_as_failure في backend الـ celery) —
        # الاستثناء المرفوع يوثّق السبب بنفسه.
        reason = str(e)[:400] or e.__class__.__name__
        logger.exception("❌ Unified-exit task failed: %s", reason)
        raise
    finally:
        # ✅ R56 — التنظيف على حلقة المهمة نفسها قبل إغلاقها (انظر الدالة)
        try:
            loop.run_until_complete(_dispose_worker_async_state())
        except Exception:  # noqa: BLE001
            pass
        loop.close()


async def _execute_unified_exit(config_dict: dict, task_ref=None) -> str:
    """جسم المسار الموحد داخل العامل — منقول حرفياً من
    app.routers.backtest1._run_unified_exit_task (R42/R45) بلا أي تغيير عقد."""  # noqa: E501

    reg_id = config_dict.pop("_r45_task_id", None)

    # ✅ HEARTBEAT-WATCHDOG1 — نبض مستقل للمسار الموحد أيضاً (نفس ثغرة
    # الصمت بين حدود المراحل: الجلب/to_thread-المحاكاة/الحفظ بلا تحديث).
    # إن هرب استثناء بلا إقفال، يشفي celery الحالة لاحقاً فيرى الخيط غير
    # PROGRESS ويتوقف ذاتياً (فحص كل فترة) — لا «إحياء» أبداً.
    _hb_watchdog = None
    if reg_id:
        try:
            from app.services.task_registry import HeartbeatWatchdog
            _hb_watchdog = HeartbeatWatchdog(int(reg_id)).start()
        except Exception:  # noqa: BLE001 — النبض رفاهية لا شرط بقاء
            _hb_watchdog = None

    async def _set_progress(percent: float, phase: str, message: str) -> None:
        if not reg_id:
            return
        try:
            from app.services.task_registry import TaskRegistry

            await TaskRegistry().update(int(reg_id), progress=percent,
                                        phase=phase, message=message)
        except Exception:  # noqa: BLE001 — التقدم غير حرج
            pass

    import time as _time
    import uuid

    t0 = _time.perf_counter()
    config = BacktestConfig(**config_dict)
    block = config.exit_strategy

    symbol = (config.symbols[0] if config.symbols else "").strip().upper()
    timeframe = str(config.timeframe or "1d")
    market = str(config.market or "crypto").strip().lower()

    # 1) حلّ الاستراتيجية: block.strategy ← strategy_config.name ← zzfib
    sc_name = ""
    if config.strategy_config and isinstance(config.strategy_config, dict):
        sc_name = str(config.strategy_config.get("name") or "").strip().lower()
    strategy = str(block.strategy or sc_name or "zzfib").strip().lower()

    # 2) إعدادات الخروج — المنظّمة من المخطط إن توفرت
    from app.services.unified_backtest import validate_exit_block

    normalized = getattr(block, "_normalized_block", None)
    if normalized is None:
        normalized, v_errors = validate_exit_block(
            block.strategy, block.strategy_params, block.config,
        )
        if v_errors:
            raise ValueError("؛ ".join(v_errors))
    exit_cfg = dict(normalized["config"])
    strategy_params = dict(normalized.get("strategy_params") or {})

    # 3) ✅ R55 — جلب الشموع بنافذة الجذر الحرفية (نفس مصدر المحرك الرئيسي
    #    ونفس فضاء كاش d) — انتهى «آخر N يوم من الآن» الذي كان يتجاهل
    #    start_date/end_date من الجذر (#10000016).
    await _set_progress(
        10.0, "fetch",
        f"تحضير شموع {symbol} {timeframe} بنافذة الجذر "
        f"({config.start_date:%Y-%m-%d} → {config.end_date:%Y-%m-%d})",
    )
    from app.routers.backtest1 import _fetch_unified_candles

    candles, _cache_meta = await _fetch_unified_candles(
        config, symbol, timeframe, market,
    )
    if not candles:
        raise ValueError(
            f"لا توجد شموع للرمز {symbol} على فريم {timeframe} بين "
            f"{config.start_date:%Y-%m-%d} و{config.end_date:%Y-%m-%d}"
        )

    # ✅ R55 — تمرير سقف المراكز الرقمي من جذر الطلب لمحرك الخروج
    if config.max_positions is not None:
        exit_cfg["max_concurrent_positions"] = int(config.max_positions)

    # ✅ R64 — وراثة الستوب لوز من جذر الطلب عند تعطيل خروج الفيبو:
    # fibo_floor_exit=false ولم يُرسل stop_loss_pct صراحةً في كتلة الخروج
    # ⇒ يُورَث stop_loss_percent من جذر الكونفيق إن كان مفعلاً (0 < x < 100).
    # الأولوية الموثقة: stop_loss_pct الصريح في الكتلة > جذر الكونفيق > معطّل
    # (نفس فلسفة تمرير max_positions أعلاه — الجذر يغذي المحرك المنعزل).
    if exit_cfg.get("fibo_floor_exit") is False and "stop_loss_pct" not in (block.config or {}):
        _root_sl_r64 = config.stop_loss_percent
        if _root_sl_r64 is not None and 0.0 < float(_root_sl_r64) < 100.0:
            exit_cfg["stop_loss_pct"] = float(_root_sl_r64)

    # 4) التنفيذ الحسابي (داخل العامل المنفصل — الـAPI لا يتأثر إطلاقاً)
    _cache_hit = bool(((_cache_meta or {}).get("cache") or {}).get("hit"))
    await _set_progress(
        25.0, "simulate",
        f"تنفيذ المحاكاة (استراتيجية {strategy}) — "
        f"{'من الكاش' if _cache_hit else 'جلب كامل'}: "
        f"{len(candles)} شمعة",
    )
    from app.services.unified_backtest import run_unified_exit_backtest

    result = await asyncio.to_thread(
        run_unified_exit_backtest,
        candles, strategy, strategy_params, exit_cfg,
        {
            "symbol": symbol,
            "timeframe": timeframe,
            "market": market,
            "initial_capital": float(config.initial_capital),
            "timezone": str(config.timezone),
            "tz_offset_minutes": int(config.tz_offset_minutes or 0),
            "name": config.name,
        },
    )

    # 5) الحفظ في BacktestRun — جلسة عادية داخل العامل
    await _set_progress(
        92.0, "save", "حفظ النتيجة في قاعدة البيانات"
    )
    backtest_id = uuid.uuid4().hex
    clean_summary = clean_for_db(result["summary"])
    clean_chart = clean_for_db(result["chart_data"])
    clean_full_config = clean_for_db(config.model_dump(mode="json"))

    from app.database import async_session_maker
    from app.database.session import with_lock_retry

    async def _do_save() -> None:
        async with async_session_maker() as db:
            db.add(BacktestRun(
                id=backtest_id,
                name=config.name,
                summary=clean_summary,
                chart_data=clean_chart,
                full_config=clean_full_config,
                total_pnl_percent=float(clean_summary.get("total_pnl_percent") or 0.0),
                win_rate=float(clean_summary.get("win_rate") or 0.0),
                total_trades=int(clean_summary.get("total_trades") or 0),
                timeframe=timeframe,
                symbol=symbol,
            ))
            await db.commit()

    await with_lock_retry(_do_save, what=f"unified-exit save {backtest_id}")

    if reg_id:
        try:
            from app.services.task_registry import TaskRegistry

            await TaskRegistry().finish_success(
                int(reg_id),
                backtest_id=backtest_id,
                total_pnl_percent=float(clean_summary.get("total_pnl_percent") or 0.0),
                win_rate=float(clean_summary.get("win_rate") or 0.0),
                total_trades=int(clean_summary.get("total_trades") or 0),
                meta_patch=_cache_meta,
            )
        except Exception:  # noqa: BLE001 — إقفال السجل لا يفسد نتيجة ناجحة
            logger.exception("[R49] finish_success %s failed", reg_id)
    logger.info(
        "✅ [R49] unified-exit (celery) backtest %s completed (task %s, %.0f ms, strategy=%s)",
        backtest_id, reg_id, (_time.perf_counter() - t0) * 1000, strategy,
    )
    if _hb_watchdog is not None:
        _hb_watchdog.stop()
    return backtest_id
