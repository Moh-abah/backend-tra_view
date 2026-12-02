# app/routers/live_strategy.py
"""
الجولة 16 — نقطة الإشارة الحية للاستراتيجية
============================================

GET /api/v1/live/strategy/signal
    ?symbol=ZECUSDT&market=crypto&timeframe=5m&strategy=zigzag_fib

عقد الفرونت (ROUND16): إشارة دخول واحدة فقط (الأحدث) —
label (S1/S2/S3 بنفس ترقيم محرك الباك تست حرفياً) · side · price ·
candle_time (فتح شمعة الدخول بالمللي ثانية) · state (active/waiting/invalidated).

كل الحسابات هنا (في الباك اند) — الفرونت يرسم فقط. لا تاريخ ولا مصفوفات
ولا بيانات استراتيجية كاملة في الجواب.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select as _sa_select

from app.services.live_strategy_service import (
    LiveStrategyError,
    LiveStrategyTransientError,
    evaluate_live_signal,
)

import logging

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live-strategy"])

# ✅ ROUND21 — المعاملات المبيّحة لتجاوز إعدادات zigzag_fib في نقطة الحية
# (الافتراضي: قالب البطل دون أي تغيير — التوافق الخلفي كامل)
# ✅ ROUND32 — مفاتيح قوالب الترند للترندية (تُقبل فقط عند strategy=zigzag_fib_e2e_trendy)
_OVERRIDE_QP = {
    "liq_lookback", "liq_arm_bars", "liq_signals", "liq_sfp_signals",
    "zz_mode", "zz_depth", "zz_deviation", "zz_backstep", "touch_level",
    "trend_periods", "trend_confirm", "trend_gate",
}
# مفاتيح شائعة لإبطال الكاش تُقبل بصمت حتى لا نكسر عملاء يضيفونها
_CACHEBUSTERS_QP = {"_", "t", "ts", "v", "cb", "cache", "nocache", "nonce"}
# ✅ R70FIX6 — مصدر استراتيجية المستخدم (سجل العمليات — جسر تقييم حي)
_SOURCE_QP = {"task_id"}


async def _resolve_task_strategy(task_id: int) -> Dict[str, Any]:
    """حل تكوين مهمة باك-تست → مواصفات الاستراتيجية الحية (عائلة+فريم+تجاوزات).

    نفس مسار محرك الماسح حرفياً (extract_live_strategy) — بلا إعادة كتابة.
    يعيد {strategy, timeframe, param_overrides, task_name, source_meta}.
    """
    from app.engines.radar_supervisor import extract_live_strategy
    from app.models.backtest_run import BacktestRun
    from app.models.backtest_task import BacktestTask
    from app.services.r70_db import r70_session_maker

    maker = r70_session_maker()
    async with maker() as session:
        task = await session.get(BacktestTask, int(task_id))
        if task is None:
            raise HTTPException(
                status_code=400,
                detail=f"مهمة باك-تست غير موجودة: {task_id}",
            )
        if task.state != "SUCCESS":
            raise HTTPException(
                status_code=400,
                detail=(f"المهمة {task_id} غير منتهية (حالتها {task.state}) — "
                        f"التقييم الحي للمكتملة فقط"),
            )
        full_config = None
        if task.backtest_id:
            run_row = await session.get(BacktestRun, task.backtest_id)
            if run_row is not None and run_row.full_config:
                full_config = dict(run_row.full_config)
    if full_config is None:
        raise HTTPException(
            status_code=400,
            detail=f"تكوين المهمة {task_id} غير متاح (full_config مفقود)",
        )
    spec = extract_live_strategy(full_config)
    cfg_name = (full_config.get("strategy_config") or {}).get("name") \
        or full_config.get("name") or task.name or f"task-{task_id}"
    return {
        "strategy": spec["strategy"],
        "timeframe": str(spec["timeframe"] or "15m"),
        "param_overrides": spec.get("param_overrides") or {},
        # ✅ LIVE-SYNC1 — التكوين الكامل حرفياً: الجسر يقيّم استراتيجية
        # المهمة نفسها التي أنتجت الباك-تست (كل البوابات) بت-بت.
        "strategy_config": spec.get("strategy_config"),
        "task_name": str(cfg_name),
        "source_meta": {
            "task_id": int(task_id),
            "task_name": str(cfg_name),
            "strategy_family": spec.get("source_family") or spec["strategy"],
            "config_timeframe": str(spec["timeframe"] or "15m"),
        },
    }


@router.get("/strategy/signal")
async def live_strategy_signal(
    request: Request,
    symbol: str = Query(..., min_length=1, description="رمز التداول (مثل ZECUSDT)"),
    market: str = Query("crypto", description="السوق — افتراضي crypto"),
    timeframe: Optional[str] = Query(None, min_length=1,
        description="الفريم — إلزامي بلا task_id؛ ومع task_id يُشتق من التكوين إن لم يُمرّر"),
    strategy: str = Query("zigzag_fib", description="الاستراتيجية — افتراضي zigzag_fib (البطل)"),
    # ✅ R70FIX6 — استراتيجية المستخدم من سجل العمليات (جسر تقييم حي):
    # ?task_id=10001706 يقيّم استراتيجيتك أنت (عائلة+فريم+معاملات من التكوين)
    # على أي رمز — نفس المسار الذي يمسح به المحرك العملات المرتبطة.
    task_id: Optional[int] = Query(None,
        description="رقم مهمة الباك-تست (مثل 10001706) — يقيّم استراتيجية التكوين حياً على الرمز"),
    # ✅ ROUND21 — تجاوزات معاملات zigzag_fib (اختيارية كلها — بلاها يعمل القالب الافتراضي)
    liq_lookback: Optional[int] = Query(None, ge=5, le=2000,
        description="نافذة شموع سيولة R — الافتراضي 20؛ لفريم الدقيقة يوصى 240 (PRESET_NOTES)"),
    liq_arm_bars: Optional[int] = Query(None, ge=1, le=2000,
        description="نافذة انتهاء الخطة البديلة FIFO"),
    liq_signals: Optional[bool] = Query(None, description="تشغيل/تعطيل إشارات السيولة"),
    liq_sfp_signals: Optional[bool] = Query(None, description="إشارة SFP الاختيارية (مطفأة افتراضياً)"),
    zz_mode: Optional[str] = Query(None, pattern="^(tradingview|luxalgo)$",
        description="وضع الزقزاق — الافتراضي tradingview"),
    zz_depth: Optional[int] = Query(None, ge=2, le=500, description="عمق زقزاق TV"),
    zz_deviation: Optional[float] = Query(None, ge=0.0, le=1000.0,
        description="انحراف زقزاق TV بوحدات أعشار المئة (20 = 2.0%)"),
    zz_backstep: Optional[int] = Query(None, ge=1, le=100, description="backstep زقزاق TV"),
    touch_level: Optional[float] = Query(None, ge=0.0, le=1.0, description="مستوى لمس الفيبو"),
    # ✅ ROUND32 — قوالب الترند للترندية (strategy=zigzag_fib_e2e_trendy) — كلها قالبية:
    # إضافة ترند رابع 30 = تمرير «7,15,25,30» من الواجهة بلا أي كود.
    trend_periods: Optional[str] = Query(None,
        description="فترات الترند مفصولة بفواصل — مثل 7,15,25 (أو أضف رابعاً: 7,15,25,30) — للترندية فقط"),
    trend_confirm: Optional[str] = Query(None,
        description="صيغة إجماع الفترات: majority | all | any | رقم صريح — للترندية فقط"),
    trend_gate: Optional[str] = Query(None,
        description="الإشارات المبوّبة بالترند: s1,s2,s3 أو none للتعطيل — للترندية فقط"),
):
    """الإشارة الحية الأخيرة فقط — طبقة تقييم فوق محرك الباك تست دون المساس به.

    ✅ ROUND21: أي معامل من قائمة التجاوزات الممرّر يُطبّق فوق قالب البطل بنسخة
    عميقة ويُعلن في الجواب ضمن meta.params_applied — نداء (20) لا يعيد أبداً
    جواب نداء (240) (توقيع التجاوزات داخل مفتاح الكاش).
    """
    # حماية ضد الخطأ الصامت: معامل غير معروف (خطأ إملائي مثل liq_lookbak) → 400
    # بدل تجاهله وتشغيل نافذة مكفّئة دون علم المستخدم. (مفاتيح إبطال الكاش تُقبل)
    qp_keys = set(request.query_params.keys())
    unknown = sorted(qp_keys - {"symbol", "market", "timeframe", "strategy"}
                     - _SOURCE_QP - _OVERRIDE_QP - _CACHEBUSTERS_QP)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=(f"Unknown query param(s): {unknown} — allowed overrides: "
                    f"{sorted(_OVERRIDE_QP)} (لا تطبيق صامت — صحّح الاسم أو احذفه)")
        )
    overrides: Dict[str, Any] = {
        k: v for k, v in {
            "liq_lookback": liq_lookback, "liq_arm_bars": liq_arm_bars,
            "liq_signals": liq_signals, "liq_sfp_signals": liq_sfp_signals,
            "zz_mode": zz_mode, "zz_depth": zz_depth, "zz_deviation": zz_deviation,
            "zz_backstep": zz_backstep, "touch_level": touch_level,
            # ✅ ROUND32: قوالب الترند — تُمرَّر نصاً ويطبّعها/يتحقق منها محرك الخدمة
            "trend_periods": trend_periods, "trend_confirm": trend_confirm,
            "trend_gate": trend_gate,
        }.items() if v is not None
    }
    # ✅ R70FIX6 — وضع استراتيجية المستخدم (task_id): حل التكوين من سجل
    # العمليات واستخراج العائلة/الفريم/المعاملات — نفس مسار الماسح. تجاوزات
    # الاستعلام تبقى فوق معاملات التكوين (A/B دقيق).
    source_meta = None
    strategy_config_full = None
    if task_id is not None:
        resolved = await _resolve_task_strategy(int(task_id))
        strategy = resolved["strategy"]
        if not timeframe:
            timeframe = resolved["timeframe"]
        overrides = {**resolved["param_overrides"], **overrides}
        source_meta = resolved["source_meta"]
        # ✅ LIVE-SYNC1 — الوضع الحرفي لتكوين المهمة (كل البوابات بت-بت)
        strategy_config_full = resolved.get("strategy_config")
    if not timeframe:
        raise HTTPException(
            status_code=400,
            detail="timeframe إلزامي بلا task_id (أو مرره صراحة معه)",
        )
    try:
        data = await evaluate_live_signal(
            symbol=symbol.strip(),
            market=market.strip(),
            timeframe=timeframe.strip(),
            strategy=strategy.strip(),
            param_overrides=overrides or None,
            strategy_config_full=strategy_config_full,
        )
        # ✅ R70FIX6 — هوية المصدر في الجواب (وضع استراتيجية المستخدم)
        if source_meta is not None:
            data.setdefault("meta", {})["source"] = source_meta
            data["strategy"] = strategy.strip()
    except LiveStrategyError as e:
        # رفض عقد صريح — رسالة موحدة 400
        raise HTTPException(status_code=400, detail=str(e))
    except LiveStrategyTransientError as e:
        # فشل مؤقت للمزود (حظر/تهدئة 418/429 أو نافذة غير مكتملة) —
        # 503 قابل لإعادة المحاولة: الفرونت يعيد البولينج بعد ثوانٍ ويعود
        # الجواب طبيعياً بمجرد انتهاء التهدئة وامتلاء فجوات الكاش.
        logger.warning("live strategy transient for %s %s %s: %s", symbol, market, timeframe, e)
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        # رفض المزود للفريم/الرمز = مخالفة عقد → 400 وليس 503
        if "Unsupported timeframe" in msg or "Unsupported" in msg:
            raise HTTPException(status_code=400, detail=msg)
        # خطأ تشغيلي — 503 مع الرسالة (الجلب/المزود/المحرك)
        logger.exception("live strategy evaluation failed for %s %s %s", symbol, market, timeframe)
        raise HTTPException(status_code=503, detail=f"live strategy evaluation failed: {e}")
    return {"success": True, "data": data}
