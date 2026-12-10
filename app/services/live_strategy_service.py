# app/services/live_strategy_service.py
"""
الجولة 16 — محرك الإشارة الحية للاستراتيجية (Live Strategy Signal)
====================================================================

عقد الفرونت: GET /api/v1/live/strategy/signal?symbol=&market=&timeframe=&strategy=
يُقيّم استراتيجية البطل zigzag_fib (ZLF v13.2) على أحدث البيانات الحية
بنفس مصدر شموع الباك تست، ويُرجع إشارة الدخول الأخيرة فقط.

## القرارات التعاقدية الموثقة (كما طلب العقد — «وثّق قرارك»):

1) **التقييم بمحرك الباك تست نفسه — لا منطق مكرر**:
   نُشغّل `BacktestEngine.run_backtest` حرفياً على نافذة الشموع المغلقة،
   فالترقيم (S1/S2/S3) والخروج (انقلاب الساق + SL) ونموذج التنفيذ
   (next_open) كلها موروثة من نفس الكود الذي يدير الباك تست — صفر تفسير
   من الفرونت وصفر إعادة تنفيذ هنا.

2) **SL/TP البطل = حقول عليا لا risk_management**:
   PRESET_NOTES تنص أن `strategy_config.risk_management` توثيقي والمحرك
   لا يقرأه — الحاكم الفعلي = حقول BacktestConfig العليا. لذا نمرر
   stop_loss_percent=2.0 و take_profit_percent=99.0 (SL 2.0 / TP 99.0
   كما في العقد) كحقول عليا.

3) **شمعة الملء الاصطناعية (جوهر دقة «الإشارة الحية»)**:
   المحرك ينفذ next_open — قرار شمعة مغلقة T ينفذ عند فتح T+1. في الحي،
   T+1 هو الشمعة الحية المتكوِّنة الآن. نضيف بعد آخر شمعة مغلقة شمعة
   اصطناعية: open = الافتتاح الحقيقي للشمعة الحية (من المزود) و
   high=low=close=open (مسطحة — لا تُنتج إشارات زائفة) و volume=0.
   النتيجة: إشارة على آخر شمعة مغلقة تُملأ فعلاً عند فتح الشمعة الحية،
   فيصبح candle_time = وقت فتح الشمعة الحية — تماماً كما يرسمها الفرونت.
   - سلامة عدم الرسم: مؤشرات v13.2 غير مرسِّمة (قيم الشمعة T لا تتغير
     بإضافة شموع بعدها) — لهذا إلحاق شمعة اصطناعية لا يفسد قرارات
     الشموع المغلقة السابقة.
   - فحص SL داخل شمعة اصطناعية مسطحة مستحيل رياضياً (low == open > SL).
   - قرار خروج على آخر شمعة مغلقة يُملأ عند فتح الشمعة الحية — الخروج
     الحي يُحتسب لحظياً مثله مثل الباك تست.

4) **دورة الحياة من نتيجة المحاكاة نفسها**:
   - الموضع المفتوح عند نهاية النافذة يُغلق إجبارياً بسبب "End of Data"
     — نعتبره **active** (مفتوح حياً الآن).
   - أي خروج حقيقي (Stop Loss Hit / Exit Signal: انقلاب الساق / …)
     يجعل آخر إشارة **invalidated** (signal=null — الفرونت يزيل العلامة).
   - لا صفقات في النافذة → **waiting**.
   - إشارة أحدث تستبدل الأقدم تلقائياً لأننا نُرجع «آخر صفقة» فقط.

5) **النافذة**: آخر WINDOW_CANDLES شمعة مغلقة (2000) — كافية لأعمار
   المؤشر (length=100 / liq_arm=60) مع هامش واسع، ورخيصة حسابياً
   (~200ms). نافذة أطول لا تغير إشارة النهاية بفضل عدم الرسم.

6) **seq**: ترتيب حدث الدخول بين أحداث الدخول في النافذة (1، 2، …).
   للتعرف على «إشارة أحدث» استخدم candle_time — seq إرشادي.

7) **side**: الاستراتيجية long-only (position_side=long) — القيمة
   دائماً "long" حالياً؛ الحقل محفوظ لتوسيع مستقبلي.

8) **الأداء — حماية ميزانية المزود (إصلاح 2026-11-02 طبقة 5)**:
   - كاش النجاح TTL = 10 ثوانٍ لكل (symbol, market, timeframe, strategy):
     الجواب لا يتغير إلا بإغلاق شمعة (5m/1m/…) — استطلاع كل 2-3s لا يغيّر
     شيئاً، فيحوّل حرق الميزانية من «طلب شبكي لكل استطلاع» إلى «طلب لكل
     عُشر الدقيقة تقريباً» (تخفيض ~10x).
   - كاش سلبي للفشل المؤقت: عند فشل مؤقت (تهدئة 418/429 أو مهلة) يُخزَّن
     بصمة المفتاح لمدة 20-28 ثانية (جيتر عشوائي لتفادي تزامن انتهاء
     القطيع) — أي استطلاع أثناءها يجيب 503 فوراً **بدون أي طلب شبكي**.
     هذا يمنع «القطيع الرعدي» من إعادة إشعال عقوبة Binance فور انتهائها
     ويوزّع القبول بعد التهدئة.
   - دمج الطلبات المتزامنة (single-flight): من يصل أثناء حساب جارٍ ينتظر
     نتيجته بانتظار **غير حاجب** (لا يجمّد حلقة الأحداث) — وإن فشل
     المنتَج يرث الكاش السلبي بدل إطلاق طلب شبكي مكرر.
   - تراجع أُسّي للكاش السلبي: كل فشل متتابع لنفس المفتاح يضاعف كتمه
     (20-28s → 40-56s → … → 300s) — يخرج المطرودون فرادى بدل ضربة
     جماعية تعيد إشعال عقوبة المزود.
   - تدهور لطيف (stale-while-revalidate): فشل مؤقت لتحديث رمز لديه إشارة
     محسوبة سابقاً يخدم الإشارة القديمة موسومة (meta.stale=true +
     meta.stale_age_s، حتى 60s) بدل 503 — فشل جلب 11 شمعة لا يلغي
     إشارة حُسبت من 2000 شمعة.

9) **بنية الحلقات (إصلاح 2026-11-02 — «bound to a different event loop»)**:
   النمط القديم كان يشغّل *كل* التقييم (بما فيه الجلب الشبكي عبر
   data_service → المزود) داخل asyncio.run في خيط عامل — حلقة مؤقتة
   جديدة لكل طلب. الـasyncio primitives المشتركة في المزود
   (Semaphore/أقفال التاريخ) تُربط بأول حلقة تتنافس عليها وترفض البقية
   → عاصفة 503 متسلسلة عند المسح المتوازي. الآن:
   - المرحلة ١ (الجلب الشبكي): على حلقة الـAPI الرئيسية حصراً — الـprimitives
     المشتركة تُربط بحلقة واحدة دائمة لا تموت أبداً.
   - المرحلة ٢ (الحساب الثقيل): خيط عامل بحلقة خاصة تعمل على
     _PreparedDataService فقط (نسخة محلية — صفر primitives مشتركة) —
     نفس نمط الباك تست الداخلي (الجولة 14.1) المثبت في الإنتاج.
"""
import asyncio
import copy
import functools
import hashlib
import json
import logging
import math
import multiprocessing
import os
import pickle
import random
import re
import threading
import time as _time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd

from app.backtest.engine1 import BacktestEngine
from app.backtest.schemas import BacktestConfig
from app.services.data_service import DataService
# ✅ MGO — سياسة بوابة الهيكل الكبير (أمر المالك 2026-11-28: الإسقاط من الحي)
from app.services.struct_gate_policy import (
    apply_struct_gate_policy as _mgo_apply_policy,
    policy_echo as _mgo_policy_echo,
    resolve_struct_gate_mode,
)
from app.services.strategy.presets import (
    ZLF_TRIPLE_SIGNAL,
    ZLF_E2E_TRIPLE_SIGNAL,
    ZLF_E2E_TRENDY_TRIPLE_SIGNAL,
    ZLF_E2E_BLAZING_QUINT_SIGNAL,
    TRENDY_MACDIZED,
    BLAZING_MACDIZED,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ثوابت العقد
# ---------------------------------------------------------------------------
# عقد البطل: SL 2.0 / TP 99.0 — تمرَّر كحقول عليا (risk_management توثيقي فقط)
CHAMPION_SL_PERCENT: float = 2.0
CHAMPION_TP_PERCENT: float = 99.0

# اسم الاستراتيجية البطلة + المرادفات المقبولة في strategy=
CHAMPION_KEY = "zigzag_fib"
_STRATEGY_ALIASES = {
    "zigzag_fib": "zlf",
    "zlf": "zlf",
    "zlf_triple_signal": "zlf",
    "zlf_triple_signal_zero_fee": "zlf",
    # ✅ ROUND22: ZLF-End-To-End — الاستراتيجية المنفصلة الجديدة (محرك منفصل باسم مختلف)
    "zigzag_fib_e2e": "zlf_e2e",
    "zlf_e2e": "zlf_e2e",
    "zlf_end_to_end": "zlf_e2e",
    # ✅ ROUND32: «الزقزاق البطل e2e الترنديه» — الاستنساخ المعزول ببوابة الترند
    "zigzag_fib_e2e_trendy": "zlf_e2e_trendy",
    "zlf_e2e_trendy": "zlf_e2e_trendy",
    "zlf_e2e_trendy_triple_signal": "zlf_e2e_trendy",
    "zlf_e2e_trendy_triple_signal_zero_fee": "zlf_e2e_trendy",
    "zlf_end_to_end_trendy": "zlf_e2e_trendy",
    # 🔥 R69: «الترندية الملتهبة» — الترندية بت-بت + N5/N6 (محرك معزول جديد كلياً)
    "zigzag_fib_e2e_blazing": "zlf_e2e_blazing",
    "zlf_e2e_blazing": "zlf_e2e_blazing",
    "blazing": "zlf_e2e_blazing",
    "zlf_e2e_blazing_quint_signal": "zlf_e2e_blazing",
    "zlf_e2e_blazing_quint_signal_zero_fee": "zlf_e2e_blazing",
    "zlf_end_to_end_blazing": "zlf_e2e_blazing",
    # ✅ PRO73: «الترندية الماكدية» — الترندية + بوابة الموشرات (نسخ المستند 67)
    "zigzag_fib_e2e_trendy_macd": "zlf_e2e_trendy_macd",
    "zlf_e2e_trendy_macd": "zlf_e2e_trendy_macd",
    "trendy_macdized": "zlf_e2e_trendy_macd",
    "trendy_macdized_zero_fee": "zlf_e2e_trendy_macd",
    # 🔥 PRO73: «الملتهبة الماكدية» — الملتهبة + بوابة الموشرات (نسخ المستند 67)
    "zigzag_fib_e2e_blazing_macd": "zlf_e2e_blazing_macd",
    "zlf_e2e_blazing_macd": "zlf_e2e_blazing_macd",
    "blazing_macdized": "zlf_e2e_blazing_macd",
    "blazing_macdized_zero_fee": "zlf_e2e_blazing_macd",
}

# هوية المحركين (تُعلن في meta.engine في كل جواب)
_ENGINE_META = {
    "zlf": "ZLF (zigzag_fib — المحرك الحالي كما هو)",
    "zlf_e2e": "ZLF-End-To-End",
    # ✅ ROUND32
    "zlf_e2e_trendy": "ZLF-End-To-End-Trendy (الترندية — بوابة الترند القالبية)",
    # 🔥 R69
    "zlf_e2e_blazing": "ZLF-End-To-End-Blazing (الترندية الملتهبة — S1/S2/S3 + N5/N6)",
    # ✅ PRO73
    "zlf_e2e_trendy_macd": "PRO73-Trendy-MACDized (الترندية الماكدية — بوابة الموشرات: 67 نسخة + الحالات)",
    "zlf_e2e_blazing_macd": "PRO73-Blazing-MACDized (الملتهبة الماكدية — بوابة الموشرات: 67 نسخة + الحالات)",
}

# ✅ R78-CHART (المهمة 3) — الاسم العائلي الكامل لكل محرك مدمج (meta.source.
# strategy_family): الواجهة يستنتج منه نوع الـoverlay الصحيح لاحتياط R77.
_BUILTIN_FAMILY: Dict[str, str] = {
    "zlf": "zigzag_fib",
    "zlf_e2e": "zigzag_fib_e2e",
    "zlf_e2e_trendy": "zigzag_fib_e2e_trendy",
    "zlf_e2e_blazing": "zigzag_fib_e2e_blazing",
    "zlf_e2e_trendy_macd": "zigzag_fib_e2e_trendy_macd",
    "zlf_e2e_blazing_macd": "zigzag_fib_e2e_blazing_macd",
}

WINDOW_CANDLES = 2000          # شموع مغلقة للتقييم
MIN_CANDLES_FOR_ENGINE = 50    # حد المحرك الأدنى (نفس شرط المحرك)

# ✅ LIVE-SYNC1 — الوضع الحرفي (verbatim): تقييم تكوين المستخدم الكامل كما
# نُفّذ في الباك-تست بت-بت (المؤشرات + القواعد + إدارة المخاطر). النافذة
# تُحسب من متطلبات الإحماء الفعلية للتكوين (رصة EMA على فريم أعلى تحتاج
# 3.5× أطول متوسط من شموع ذلك الفريم) بدلاً من 2000 الثابتة.
VERBATIM_MAX_CANDLES = int(os.environ.get("LIVE_VERBATIM_MAX_CANDLES", "16000") or 16000)
VERBATIM_TIMEOUT_SECONDS = float(os.environ.get("LIVE_VERBATIM_TIMEOUT_S", "150") or 150)
# ✅ LIVE-SYNC1 — إحماء الهيكل الكبير: بوابة المحاور الكبرى (struct_reversal_pct)
# آلة حالة سببية تبدأ من أول شمعة نافذة — قرارها يستقر فقط بتاريخ كافٍ
# لمحورين كبريين مؤكدين على الأقل. القياس التجريبي (DODO 15m · R=22%):
# 7,200 شمعة (75 يوماً) = قرار خاطئ · 10,000+ (104 أيام) = مطابقة للحي.
# الافتراضي 120 يوماً من شموع فريم الشارت (0 = تعطيل المُعامِل).
VERBATIM_STRUCT_DAYS = float(os.environ.get("LIVE_VERBATIM_STRUCT_DAYS", "120") or 0)

# ---------------------------------------------------------------------------
# ✅ ROUND21-v2 (2026-11-03) — تجاوزات معاملات zigzag_fib لنقطة الإشارة الحية
# ---------------------------------------------------------------------------
# الفحص الجنائي المشترك (باكند + فرونت، أدلة حية على RUNEUSDT·1m): نقطة الحية
# كانت تعمل بقيم القالب المثبتة (liq_lookback=20 = نافذة 20 دقيقة على فريم
# الدقيقة) مهما كانت إعدادات المستخدم — فتولّد «اختراقات» شكلية على قمم حمراء
# محلية عمرها دقيقتان بدل القمم الحقيقية (مثال مثبت: S2 @ 0.585 على 13:16
# ضد ref_high=0.583، بينما بالنافذة 240 لا إشارة إطلاقاً لأن ref_high=0.599).
#
# ROUND21-v2: القالب البطل نفسه صُحّح في presets.py (liq_lookback 20 → 240
# = نافذة المستخدم 4 ساعات) — أي أن نقطة الحية الآن تستخدم 240 **افتراضياً**
# حتى بدون أي معاملات استعلام، والمعاملات الاستعلامية تبقى للتجاوز الاختياري
# (A/B والفريمات الأخرى). meta.params_applied في كل جواب يعلن المعاملات
# الفعلية المطبّقة كاملة — تحقق ذاتي فوري بلا تخمين.
# نفس فلسفة البيت: أي مفتاح غير معروف يُرفض برسالة واضحة — لا تطبيق صامت.
ZLF_PARAM_OVERRIDABLE: Dict[str, Dict[str, Any]] = {
    "zz_mode":         {"type": "enum", "values": ("tradingview", "luxalgo")},
    "zz_depth":        {"type": "int", "min": 2,    "max": 500},
    "zz_deviation":    {"type": "num", "min": 0.0,  "max": 1000.0},
    "zz_backstep":     {"type": "int", "min": 1,    "max": 100},
    "length":          {"type": "int", "min": 2,    "max": 2000},
    "touch_level":     {"type": "num", "min": 0.0,  "max": 1.0},
    "liq_lookback":    {"type": "int", "min": 5,    "max": 2000},
    "liq_signals":     {"type": "bool"},
    "liq_arm_bars":    {"type": "int", "min": 1,    "max": 2000},
    "liq_sfp_signals": {"type": "bool"},
}

# ✅ ROUND21-v2 (إصلاح جسر الأسماء): المحرك (calculator.py → فرع zzfib) يقرأ
# المفاتيح الأصلية mode/depth/deviation/backstep — بينما واجهة الاستعلام تعرض
# zz_mode/zz_depth/zz_deviation/zz_backstep. بدون هذه الخريطة كانت التجاوزات
# zz_* تُكتب بمفاتيح لا يعرفها المحرك فتُهمَل **بصمت** (نفس العطب الذي جاءنا
# لإصلاحه!). الآن: كل تجاوز zz_* يُكتب بمفتاحه الأصلي فعلاً — بلا استثناء.
ZLF_PARAM_ALIAS_TO_NATIVE: Dict[str, str] = {
    "zz_mode":      "mode",
    "zz_depth":     "depth",
    "zz_deviation": "deviation",
    "zz_backstep":  "backstep",
}


def normalize_zlf_overrides(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """تصفية وتحقق التجاوزات — يرفع LiveStrategyError (→400) على أي مفتاح/قيمة غير مشروعة.

    - int: يقبل عدداً صحيحاً (أو عدداً عائماً متكافئاً) ويرفض bool صراحة
      (لأن isinstance(True, int) صحيح في بايثون — فخ كلاسيكي).
    - num: يقبل int/float غير منطقي.
    - bool: يقبل منطقياً حقيقياً فقط (وليس 0/1 نصياً).
    """
    if not raw:
        return {}
    unknown = sorted(k for k in raw if k not in ZLF_PARAM_OVERRIDABLE)
    if unknown:
        raise LiveStrategyError(
            f"Unsupported zigzag_fib param(s): {unknown} — overridable: {sorted(ZLF_PARAM_OVERRIDABLE)}"
        )
    clean: Dict[str, Any] = {}
    for key, val in raw.items():
        if val is None:
            continue
        spec = ZLF_PARAM_OVERRIDABLE[key]
        kind = spec["type"]
        if kind == "bool":
            if not isinstance(val, bool):
                raise LiveStrategyError(f"param {key!r} must be boolean (true/false), got {val!r}")
            clean[key] = val
            continue
        if isinstance(val, bool):
            raise LiveStrategyError(f"param {key!r} must be numeric, got boolean {val!r}")
        if kind == "enum":
            if not isinstance(val, str) or val not in spec["values"]:
                raise LiveStrategyError(
                    f"param {key!r} must be one of {list(spec['values'])}, got {val!r}"
                )
            clean[key] = val
            continue
        if kind == "int":
            if isinstance(val, float) and not float(val).is_integer():
                raise LiveStrategyError(f"param {key!r} must be an integer, got {val!r}")
            if not isinstance(val, (int, float)):
                raise LiveStrategyError(f"param {key!r} must be an integer, got {val!r}")
            ival = int(val)
            if not (spec["min"] <= ival <= spec["max"]):
                raise LiveStrategyError(f"param {key!r}={ival} out of range [{spec['min']}, {spec['max']}]")
            clean[key] = ival
            continue
        # num
        if not isinstance(val, (int, float)):
            raise LiveStrategyError(f"param {key!r} must be numeric, got {val!r}")
        fval = float(val)
        if not (spec["min"] <= fval <= spec["max"]):
            raise LiveStrategyError(f"param {key!r}={fval} out of range [{spec['min']}, {spec['max']}]")
        clean[key] = fval
    return clean


def _normalize_e2e_overrides(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """✅ ROUND22 — تحقق التجاوزات لمحرك ZLF-End-To-End (منفصل).

    المبيّح: معاملات الزقزاق فقط (zz_mode/zz_depth/zz_deviation/zz_backstep/length).
    معاملات liq_* غير منطبقة على هذا المحرك — النطاق يعتمد لحظة ظهور الزقزاق
    ونافذة الحساب = عمر النطاق (لا نافذة منزلقة بعدد شموع في التعريف) —
    يُرفض إمرارها برسالة واضحة (لا تطبيق صامت — نفس فلسفة البيت).
    """
    if not raw:
        return {}
    e2e_keys = ("zz_mode", "zz_depth", "zz_deviation", "zz_backstep", "length")
    unknown = sorted(k for k in raw if k not in e2e_keys)
    if unknown:
        non_appl = [k for k in unknown if k in ZLF_PARAM_OVERRIDABLE]
        hint = (" — معاملات السيولة liq_* غير منطبقة على ZLF-End-To-End "
                "(النطاق يعتمد لحظة ظهور الزقزاق ونافذة الحساب = عمر النطاق)" if non_appl else "")
        raise LiveStrategyError(
            f"Unsupported ZLF-End-To-End param(s): {unknown}{hint} — overridable: {list(e2e_keys)}"
        )
    return normalize_zlf_overrides({k: raw[k] for k in raw if k in ZLF_PARAM_OVERRIDABLE})


# ✅ ROUND32 — مفاتيح قوالب الترند المبيّحة للتجاوز في نقطة الحية (الترندية فقط).
# الفترات قالبية: نص مفصول بفواصل («7,15,25») أو قائمة أرقام — إضافة ترند رابع
# 30 = تمرير «7,15,25,30» من الواجهة بلا أي كود.
TRENDY_TREND_KEYS = ("trend_periods", "trend_confirm", "trend_gate")


def _parse_int_list(raw: Any, lo: int, hi: int, key: str) -> List[int]:
    """تطبيق قائمة أعداد صحيحة من قائمة/نص مفصول بفواصل — رفض صريح خارج المدى."""
    if isinstance(raw, str):
        parts = [x for x in raw.replace(";", ",").split(",") if str(x).strip()]
    elif isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        parts = [raw]
    out: List[int] = []
    for x in parts:
        if isinstance(x, bool):
            raise LiveStrategyError(f"param {key!r} must contain integers, got boolean {x!r}")
        try:
            v = int(float(x))
        except (TypeError, ValueError):
            raise LiveStrategyError(f"param {key!r} must contain integers, got {x!r}")
        if not (lo <= v <= hi):
            raise LiveStrategyError(f"param {key!r} value {v} out of range [{lo}, {hi}]")
        out.append(v)
    if not out:
        raise LiveStrategyError(f"param {key!r} must contain at least one value")
    if len(out) > 12:
        raise LiveStrategyError(f"param {key!r} accepts at most 12 trends, got {len(out)}")
    return out


def _normalize_trendy_overrides(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """✅ ROUND32 — تحقق التجاوزات لمحرك ZLF-End-To-End-Trendy (منفصل).

    المبيّح: معاملات الزقزاق نفسها المبيّحة لـ E2E فقط
    (zz_mode/zz_depth/zz_deviation/zz_backstep/length) + قوالب الترند الثلاثة:
      trend_periods:  «7,15,25» أو قائمة — أعداد 2..500 (حتى 12 ترنداً)
      trend_confirm:  majority|all|any أو رقم صريح 1..500
      trend_gate:     s1/s2/s3 (بأي صيغة) أو none للتعطيل
    معاملات liq_* غير منطبقة على الترندية (كما في E2E — النطاق يعتمد لحظة ظهور
    الزقزاق ونافذة الحساب = عمر النطاق) — تُرفض برسالة واضحة (لا تطبيق صامت).
    """
    if not raw:
        return {}
    trendy_zlf_keys = ("zz_mode", "zz_depth", "zz_deviation", "zz_backstep", "length")
    allowed = set(trendy_zlf_keys) | set(TRENDY_TREND_KEYS)
    unknown = sorted(k for k in raw if k not in allowed)
    if unknown:
        non_appl = [k for k in unknown if k in ZLF_PARAM_OVERRIDABLE]
        hint = (" — معاملات السيولة liq_* غير منطبقة على الترندية (النطاق يعتمد لحظة ظهور الزقزاق)" if non_appl else "")
        raise LiveStrategyError(
            f"Unsupported ZLF-End-To-End-Trendy param(s): {unknown}{hint} — "
            f"overridable: {sorted(allowed)}"
        )
    clean = normalize_zlf_overrides({k: raw[k] for k in raw if k in trendy_zlf_keys})
    if "trend_periods" in raw and raw["trend_periods"] is not None:
        clean["trend_periods"] = _parse_int_list(raw["trend_periods"], 2, 500, "trend_periods")
    if "trend_confirm" in raw and raw["trend_confirm"] is not None:
        v = raw["trend_confirm"]
        if isinstance(v, str) and v.strip().lower() in ("majority", "all", "any"):
            clean["trend_confirm"] = v.strip().lower()
        else:
            try:
                iv = int(float(v))
            except (TypeError, ValueError):
                raise LiveStrategyError(
                    f"param 'trend_confirm' must be majority|all|any or an integer, got {v!r}"
                )
            if not (1 <= iv <= 500):
                raise LiveStrategyError(f"param 'trend_confirm'={iv} out of range [1, 500]")
            clean["trend_confirm"] = iv
    if "trend_gate" in raw and raw["trend_gate"] is not None:
        v = raw["trend_gate"]
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("none", "off", "false", "0", ""):
                clean["trend_gate"] = "none"
            else:
                parts = [x.strip().lower() for x in v.replace(";", ",").split(",") if x.strip()]
                bad = [x for x in parts if x not in ("s1", "s2", "s3", "1", "2", "3")]
                if bad:
                    raise LiveStrategyError(
                        f"param 'trend_gate' accepts s1/s2/s3 (or none), got {bad}"
                    )
                clean["trend_gate"] = parts
        elif isinstance(v, (list, tuple)):
            parts = [str(x).strip().lower() for x in v]
            bad = [x for x in parts if x not in ("s1", "s2", "s3", "1", "2", "3")]
            if bad:
                raise LiveStrategyError(
                    f"param 'trend_gate' accepts s1/s2/s3 (or none), got {bad}"
                )
            clean["trend_gate"] = parts or "none"
        else:
            raise LiveStrategyError(f"param 'trend_gate' must be a list or comma string, got {v!r}")
    return clean


def _normalize_blazing_overrides(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """🔥 R69 — تحقق التجاوزات لمحرك ZLF-End-To-End-Blazing «الترندية الملتهبة».

    المبيّح: معاملات الزقزاق نفسها المبيّحة للترندية
    (zz_mode/zz_depth/zz_deviation/zz_backstep/length) + قوالب الترند الثلاثة:
      trend_periods:  «7,15,25» أو قائمة — أعداد 2..500 (حتى 12 ترنداً)
      trend_confirm:  majority|all|any أو رقم صريح 1..500
      trend_gate:     s1/s2/s3/n5/n6 (بأي صيغة) أو none للتعطيل — الملتهبة
                      تبوّب خمسة أنواع (إشارتا R68 الجديدتان ن5/ن6 مع العائلة).
    معاملات liq_* غير منطبقة (كما في الترندية — النطاق يعتمد لحظة ظهور
    الزقزاق ونافذة الحساب = عمر النطاق) — تُرفض برسالة واضحة (لا تطبيق صامت).
    """
    if not raw:
        return {}
    blazing_zlf_keys = ("zz_mode", "zz_depth", "zz_deviation", "zz_backstep", "length")
    allowed = set(blazing_zlf_keys) | set(TRENDY_TREND_KEYS)
    unknown = sorted(k for k in raw if k not in allowed)
    if unknown:
        non_appl = [k for k in unknown if k in ZLF_PARAM_OVERRIDABLE]
        hint = (" — معاملات السيولة liq_* غير منطبقة على الملتهبة (النطاق يعتمد لحظة ظهور الزقزاق)" if non_appl else "")
        raise LiveStrategyError(
            f"Unsupported ZLF-End-To-End-Blazing param(s): {unknown}{hint} — "
            f"overridable: {sorted(allowed)}"
        )
    clean = normalize_zlf_overrides({k: raw[k] for k in raw if k in blazing_zlf_keys})
    if "trend_periods" in raw and raw["trend_periods"] is not None:
        clean["trend_periods"] = _parse_int_list(raw["trend_periods"], 2, 500, "trend_periods")
    if "trend_confirm" in raw and raw["trend_confirm"] is not None:
        v = raw["trend_confirm"]
        if isinstance(v, str) and v.strip().lower() in ("majority", "all", "any"):
            clean["trend_confirm"] = v.strip().lower()
        else:
            try:
                iv = int(float(v))
            except (TypeError, ValueError):
                raise LiveStrategyError(
                    f"param 'trend_confirm' must be majority|all|any or an integer, got {v!r}"
                )
            if not (1 <= iv <= 500):
                raise LiveStrategyError(f"param 'trend_confirm'={iv} out of range [1, 500]")
            clean["trend_confirm"] = iv
    if "trend_gate" in raw and raw["trend_gate"] is not None:
        v = raw["trend_gate"]
        ok_tokens = ("s1", "s2", "s3", "n5", "n6", "1", "2", "3", "5", "6")
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("none", "off", "false", "0", ""):
                clean["trend_gate"] = "none"
            else:
                parts = [x.strip().lower() for x in v.replace(";", ",").split(",") if x.strip()]
                bad = [x for x in parts if x not in ok_tokens]
                if bad:
                    raise LiveStrategyError(
                        f"param 'trend_gate' accepts s1/s2/s3/n5/n6 (or none), got {bad}"
                    )
                clean["trend_gate"] = parts
        elif isinstance(v, (list, tuple)):
            parts = [str(x).strip().lower() for x in v]
            bad = [x for x in parts if x not in ok_tokens]
            if bad:
                raise LiveStrategyError(
                    f"param 'trend_gate' accepts s1/s2/s3/n5/n6 (or none), got {bad}"
                )
            clean["trend_gate"] = parts or "none"
        else:
            raise LiveStrategyError(f"param 'trend_gate' must be a list or comma string, got {v!r}")
    return clean


def _build_strategy_config(
    param_overrides: Optional[Dict[str, Any]] = None,
    engine: str = "zlf",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """نسخة عميقة من قالب البطل + تطبيق التجاوزات المبيّحة على معاملات zigzag_fib.

    ✅ يصلح أيضاً خللاً كامناً قديماً: كان القالب المعياري (dict على مستوى
    الموديول) يُمرَّر للمحرك مباشرة — أي تطبيع/تعديل داخلي في المحرك كان سيُلوّث
    القالب لكل الطلبات اللاحقة. الآن كل تقييم يعمل على نسخته الخاصة.

    ✅ ROUND21-v2: `applied` يحمل الآن **المعاملات الفعلية كاملة** (القالب بعد
    التجاوزات) وليس التجاوزات فقط — meta.params_applied تصبح إعلاناً كاملاً
    عن النافذة المستخدمة فعلاً في كل جواب (شفافية بلا استثناء).

    يعيد (config, applied): applied = المعاملات المطبّقة فعلاً (للشفافية في meta).
    """
    # ✅ ROUND22: اختيار قالب المحرك — الافتراضي zlf (المحرك الحالي حرفياً)؛
    # zlf_e2e = قالب ZLF-End-To-End المنفصل (zigzag_fib_e2e) بلا أي مساس بالأصل؛
    # ✅ ROUND32: zlf_e2e_trendy = قالب «الترندية» المعزول (zigzag_fib_e2e_trendy
    # + قوالب الترند القالبية [7,15,25] — الأرقام في القالب لا في الكود).
    if engine == "zlf_e2e_trendy":
        template = ZLF_E2E_TRENDY_TRIPLE_SIGNAL
    elif engine == "zlf_e2e_blazing":
        # 🔥 R69: قالب «الترندية الملتهبة» (zigzag_fib_e2e_blazing — S1/S2/S3 بت-بت
        # + N5/N6) — محرك معزول جديد كلياً، لا مساس بأي قالب قائم.
        template = ZLF_E2E_BLAZING_QUINT_SIGNAL
    elif engine == "zlf_e2e":
        template = ZLF_E2E_TRIPLE_SIGNAL
    elif engine == "zlf_e2e_trendy_macd":
        # ✅ PRO73: «الترندية الماكدية» — الترندية + بوابة الموشرات (67 نسخة + الحالات)
        template = TRENDY_MACDIZED
    elif engine == "zlf_e2e_blazing_macd":
        # 🔥 PRO73: «الملتهبة الماكدية» — الملتهبة + بوابة الموشرات (67 نسخة + الحالات)
        template = BLAZING_MACDIZED
    else:
        template = ZLF_TRIPLE_SIGNAL
    cfg = copy.deepcopy(template["strategy_config"])
    applied: Dict[str, Any] = {}
    inds = cfg.get("indicators") or []
    if inds:
        params = inds[0].setdefault("params", {})
        # لقطة المعاملات الفعلية (القالب) — تُعلن دائماً حتى بلا تجاوزات.
        # تُقرأ من المفتاح الأصلي وتُبلَّغ باسم واجهة الاستعلام (zz_* / liq_*).
        for key in ZLF_PARAM_OVERRIDABLE:
            native = ZLF_PARAM_ALIAS_TO_NATIVE.get(key, key)
            if native in params:
                applied[key] = params[native]
        if param_overrides:
            for key, val in param_overrides.items():
                native = ZLF_PARAM_ALIAS_TO_NATIVE.get(key, key)
                params[native] = val
                applied[key] = val
        # ✅ ROUND32: لقطة قوالب الترند الفعلية + تطبيق تجاوزاتها — شفافية كاملة
        # (meta.params_applied تعلن دائماً الفترات/الإجماع/الأنواع المبوّبة المستخدمة)
        if engine == "zlf_e2e_trendy":
            for tk in TRENDY_TREND_KEYS:
                if tk in params:
                    applied[tk] = params[tk]
        # 🔥 R69: نفس شفافية قوالب الترند للملتهبة (الفترات/الإجماع/بوابة الخمسة)
        if engine == "zlf_e2e_blazing":
            for tk in TRENDY_TREND_KEYS:
                if tk in params:
                    applied[tk] = params[tk]
    return cfg, applied


# كاش النجاح: الجواب يتغير فقط عند إغلاق شمعة — 10s تخفض حرق ميزانية المزود
# ~10x مع أقصى تأخير لظهور إشارة جديدة = 10 ثوانٍ (مقبول لفريمات الدقائق).
# قابل للضبط تشغيلياً عبر LIVE_SIGNAL_CACHE_TTL (يُخفض إلى 1 للمحليات إن لزم).
CACHE_TTL_SECONDS = float(os.environ.get("LIVE_SIGNAL_CACHE_TTL", "10"))
EVALUATION_TIMEOUT_SECONDS = 45  # سقف صارم لعملية التقييم الواحدة

# الكاش السلبي للفشل المؤقت مع تراجع أُسّي: البداية 20-28 ثانية (جيتر)،
# وكل فشل جديد لنفس المفتاح يضاعف المدة حتى سقف 300s = مدة عقوبة المزود.
# الجيتر العشوائي يكسر تزامن «القطيع» فيخرج المطرودون من الكاش فرادى
# بدل ضربة جماعية تعيد إشعال عقوبة Binance فور انتهائها (thundering herd).
NEGATIVE_CACHE_TTL_BASE = 20.0
NEGATIVE_CACHE_TTL_JITTER = 8.0
NEGATIVE_CACHE_TTL_MAX = 300.0

# تدهور لطيف (stale-while-revalidate): عند فشل مؤقت لتحديث رمز لديه إشارة
# سابقة محسوبة، نخدم الإشارة القديمة موسومة بدل 503 — فشل جلب 11 شمعة
# لا يلغي إشارة حُسبت من 2000 شمعة سليمة. بعد STALE_MAX يصبح 503 صادقاً.
# الآمن إشاراتياً: الجواب لا يتغير إلا بإغلاق شمعة، و60s < شمعة 5m كاملة.
# الوسم في الجواب: meta.stale=true + meta.stale_age_s — الفرونت يقرر.
STALE_MAX_SECONDS = float(os.environ.get("LIVE_SIGNAL_STALE_MAX", "60"))

_LABEL_RE = re.compile(r"\b([SN])([12356])\b")

# مدة الفريم للأغراض الهيورستيكية فقط (اكتشاف الشمعة الحية + طابع شمعة الملء).
# الفريمات الشبكية غير الثابتة تُعالج حالات خاصة، والفريم غير المدعوم يرفضه
# المزود نفسه برسالته الموحدة (مصدر حقيقة واحد لعقد الفريمات).
_FIXED_TF = {
    "1m": timedelta(minutes=1), "3m": timedelta(minutes=3),
    "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30), "45m": timedelta(minutes=45),
    "90m": timedelta(minutes=90), "1h": timedelta(hours=1),
    "2h": timedelta(hours=2), "4h": timedelta(hours=4),
    "6h": timedelta(hours=6), "8h": timedelta(hours=8),
    "12h": timedelta(hours=12), "1d": timedelta(days=1),
    "2d": timedelta(days=2), "3d": timedelta(days=3),
    "1w": timedelta(days=7), "2w": timedelta(days=14),
}


class LiveStrategyError(ValueError):
    """رفض عقد صريح → 400 برسالة موحدة."""


class LiveStrategyTransientError(RuntimeError):
    """فشل مؤقت للمزود (حظر/تهدئة 418/429 أو نافذة غير مكتملة) → 503.

    عقد واضح للفرونت: 503 = أعد المحاولة بعد ثوانٍ (كاش المزود يملا الفجوات
    بعد انتهاء التهدئة) — عكس 400 = خلل دائم لا تُعيد المحاولة.
    لا إشارة تُخدم أبداً من نافذة غير مكتملة (صحة > توفر).
    """


# ---------------------------------------------------------------------------
# الكاش ودمج الطلبات المتزامنة (thread-safe — حلقات أحداث متعددة آمنة)
# ---------------------------------------------------------------------------
_cache: Dict[Tuple[str, str, str, str], Tuple[float, Dict[str, Any]]] = {}
# الكاش السلبي: key -> (expiry_monotonic, رسالة الخطأ المؤقت، عدد المحاولات) —
# إجابة 503 فورية بلا شبكة، والمدة تتضاعف أُسّياً مع كل فشل متتابع
_neg_cache: Dict[Tuple[str, str, str, str], Tuple[float, str, int]] = {}
_lock = threading.Lock()
_inflight: Dict[Tuple[str, str, str, str], threading.Event] = {}

_shared_data_service = DataService()


def invalidate_cache(symbol: Optional[str] = None) -> None:
    """إفراغ الكاش (اختياري للاختبار/الصيانة)."""
    with _lock:
        if symbol is None:
            _cache.clear()
            _neg_cache.clear()
        else:
            sym = symbol.strip().upper()
            for k in [k for k in _cache if k[0] == sym]:
                _cache.pop(k, None)
            for k in [k for k in _neg_cache if k[0] == sym]:
                _neg_cache.pop(k, None)


def _neg_put(key: Tuple[str, str, str, str], message: str) -> float:
    """يخزّن إدخالاً سلبياً بتراجع أُسّي ويعيد الـTTL الفعلي.

    كل فشل مؤقت متتابع لنفس المفتاح يضاعف المدة (20-28 → 40-56 → … → 300s سقف
    = مدة عقوبة المزود) — يكسر تزامن القطيع ويجعل محاولات الشفاء فردية متناثرة.
    تنظيف عرضي للإدخالات المنتهية عند تجاوز الحد — لا تسريب ولا تضخم.
    """
    now = _time.monotonic()
    with _lock:
        prev = _neg_cache.get(key)
        attempts = (prev[2] + 1) if prev else 1
        base = min(NEGATIVE_CACHE_TTL_BASE * (2 ** (attempts - 1)), NEGATIVE_CACHE_TTL_MAX)
        ttl = base + random.uniform(0.0, NEGATIVE_CACHE_TTL_JITTER)
        _neg_cache[key] = (now + ttl, message, attempts)
        if len(_neg_cache) > 512:
            for k in [k for k, v in _neg_cache.items() if v[0] <= now]:
                _neg_cache.pop(k, None)
    return ttl


def _stale_payload(hit: Tuple[float, Dict[str, Any]]) -> Dict[str, Any]:
    """نسخة الجواب القديم موسومة (stale) — البنية التعاقدية كما هي حرفياً."""
    payload = dict(hit[1])
    meta = dict(payload.get("meta") or {})
    meta["stale"] = True
    meta["stale_age_s"] = round(_time.monotonic() - hit[0], 1)
    meta["stale_max_s"] = STALE_MAX_SECONDS
    payload["meta"] = meta
    return payload


def _cache_key(symbol: str, market: str, timeframe: str, strategy: str) -> Tuple[str, str, str, str]:
    return (symbol.strip().upper(), market.strip().lower(), timeframe.strip(), strategy.strip().lower())


def _next_candle_open(last_open: datetime, timeframe: str) -> datetime:
    """وقت فتح الشمعة التالية (الشمعة الحية) — يدعم '1M' الشهرية تقويمياً."""
    tf = str(timeframe).strip()
    if tf == "1M":
        if last_open.month == 12:
            return last_open.replace(year=last_open.year + 1, month=1, day=1,
                                     hour=0, minute=0, second=0, microsecond=0)
        return last_open.replace(month=last_open.month + 1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
    delta = _FIXED_TF.get(tf)
    if delta is None:
        # فريم عريض غير قياسي — بعد آمن بعد آخر شمعة مغلقة
        return last_open + timedelta(hours=1)
    return last_open + delta


def _is_forming(last_open: datetime, timeframe: str, now: datetime) -> bool:
    """هل آخر شمعة من المزود هي الشمعة الحية (غير المغلقة)؟"""
    tf = str(timeframe).strip()
    if tf == "1M":
        return (last_open.year == now.year and last_open.month == now.month)
    delta = _FIXED_TF.get(tf)
    if delta is None:
        return False  # لا نحذف شيئاً نجهله — المزود هو مصدر الحقيقة
    return (last_open + delta) > now


def _window_start(timeframe: str, now: datetime,
                  candles: int = WINDOW_CANDLES) -> datetime:
    """بداية النافذة المطلوبة هيوريستيكياً — الاقتصّ النهائي يتم بعد الجلب.

    ✅ LIVE-SYNC1: candles قابل للتمرير — الوضع الحرفي يحتاج نوافذ أطول
    (إحماء EMA-500 على الساعة من فريم 15m ≈ 7000 شمعة).
    """
    tf = str(timeframe).strip()
    if tf == "1M":
        return now - timedelta(days=3650)
    delta = _FIXED_TF.get(tf)
    if delta is None:
        return now - timedelta(days=3650)
    return now - delta * (int(candles) + 10)


# ---------------------------------------------------------------------------
# التقييم
# ---------------------------------------------------------------------------
class _PreparedDataService:
    """محوّل بيانات: يُغذّي المحرك بنافذة مُجهزة (مغلقة + شمعة ملء اصطناعية).

    المحرك يستدعي get_historicallastvirsion فقط (فحص: usage واحد في engine1)
    — لذا هذا الغلاف يعطينا تحكماً كاملاً بالبيانات دون لمس المحرك.
    """

    def __init__(self, df: pd.DataFrame):
        self._df = df

    async def get_historicallastvirsion(self, **kwargs) -> pd.DataFrame:  # noqa: D401
        return self._df.copy()


# ---------------------------------------------------------------------------
# ✅ LIVE-SYNC1 — الوضع الحرفي: التكوين الكامل بت-بت كما في الباك-تست
# ---------------------------------------------------------------------------
def _verbatim_sig(strategy_config_full: Dict[str, Any]) -> str:
    """بصمة مستقرة للتكييف الكامل (مفتاح الكاش) — md5 لـJSON مرتّب."""
    try:
        blob = json.dumps(strategy_config_full, sort_keys=True,
                          separators=(",", ":"), default=str)
    except Exception:  # noqa: BLE001
        blob = repr(sorted(strategy_config_full.items(), key=str))
    return hashlib.md5(blob.encode("utf-8", "replace")).hexdigest()[:16]


def _tf_step_ms(timeframe: str) -> Optional[int]:
    """خطوة الفريم بالمللي ثانية — تسميات _FIXED_TF وصيغ Pine («60»=ساعة).

    ✅ LIVE-SYNC1: تكوينات المستخدم تحمل ema_resolution بصيغة Pine الرقمية
    («60» للساعة) — نفس محلل المحرك (_parse_resolution) هو مرجع التحويل
    حتى تتطابق نافذة الإحماء مع فريم الرصة الفعلي بت-بت.
    """
    s = str(timeframe or "").strip()
    if not s:
        return None
    delta = _FIXED_TF.get(s)
    if delta is not None:
        return int(delta.total_seconds() * 1000)
    try:
        from app.services.indicators.overlays_mtf_ema import _parse_resolution
        info = _parse_resolution(s)
        step = info.get("step_ms") if isinstance(info, dict) else None
        return int(step) if step else None
    except Exception:  # noqa: BLE001
        return None


def _required_window_candles(strategy_config_full: Dict[str, Any],
                             timeframe: str) -> int:
    """طول نافذة التقييم الذي يضمن إحماءً كاملاً لكل مكونات التكوين.

    القاعدة (من عقود المحرك نفسها):
      · الزقزاق: ≥ 5× الطول لمحاور كافية — + هامش.
      · رصة EMA على فريم أعلى: 3.5× أطول متوسط (تقارب TV-style) بعدد شموع
        الفريم الأعلى، محوّلة لشموع فريم الشارت.
      · بوابة دخول على فريم أعلى (zone_resolution): 5× طولها محوّل.
    السقف VERBATIM_MAX_CANDLES يحمي الخادم — وعنده تُقلّص النافذة ويعلن
    عنها في meta (الإحماء الجزئي قد يقلب بوابة الرصة — مقصود بحذر).
    """
    chart_ms = _tf_step_ms(timeframe) or 900_000
    need = WINDOW_CANDLES
    try:
        inds = (strategy_config_full or {}).get("indicators") or []
        params = {}
        for ind in inds:
            if isinstance(ind, dict) and ind.get("params") is not None:
                params = dict(ind.get("params") or {})
                break
        # الزقزاق على فريم الشارت
        try:
            length = int(params.get("length") or 100)
        except (TypeError, ValueError):
            length = 100
        need = max(need, 5 * length + 200)
        # رصة EMA على فريم أعلى (ema_lengths + ema_resolution)
        ema_lengths = params.get("ema_lengths") or []
        if ema_lengths:
            try:
                mx = max(int(x) for x in ema_lengths)
            except (TypeError, ValueError):
                mx = 0
            htf_ms = _tf_step_ms(str(params.get("ema_resolution") or ""))
            if mx > 0 and htf_ms:
                mult = max(1, -(-htf_ms // chart_ms))  # ceil
                need = max(need, int(math.ceil(3.5 * mx)) * int(mult) + 200)
        # فريم منطقة الدخول الأعلى (zone_resolution + zone_length)
        zres_ms = _tf_step_ms(str(params.get("zone_resolution") or ""))
        if zres_ms and zres_ms > chart_ms:
            try:
                zlen = int(params.get("zone_length") or 0)
            except (TypeError, ValueError):
                zlen = 0
            if zlen > 0:
                mult = max(1, -(-zres_ms // chart_ms))
                need = max(need, 5 * zlen * int(mult) + 200)
        # ✅ الهيكل الكبير (struct_reversal_pct) — آلة حالة من أول الشمعة:
        # يلزم تاريخ يغطي محورين كبريين مؤكدين على الأقل (تجريبياً ≥ 10000
        # شمعة 15m لـR=22%) — الافتراضي VERBATIM_STRUCT_DAYS يوماً من الشارت.
        if params.get("struct_reversal_pct") is not None and VERBATIM_STRUCT_DAYS > 0:
            struct_need = int(
                VERBATIM_STRUCT_DAYS * 86_400_000 / chart_ms)
            need = max(need, struct_need)
    except Exception:  # noqa: BLE001 — تكوين شاذ → النافذة الافتراضية
        logger.exception("LIVE-SYNC1: فشل حساب نافذة الإحماء — الافتراضية %d",
                         WINDOW_CANDLES)
        return WINDOW_CANDLES
    return int(min(need, VERBATIM_MAX_CANDLES))


def _discover_ltf_timeframes(strategy_config_full: Dict[str, Any],
                             timeframe: str) -> List[str]:
    """الفريمات الأدق التي يحتاجها المحرك (قاطع الخروج 5m مثلاً).

    يمشي على معاملات المؤشرات (zone_exit_resolution وأشباهها) ويجمع كل
    فريم أدق من فريم الشارت — المحرك يطلبه لاحقاً عبر المزود.
    """
    chart_ms = _tf_step_ms(timeframe)
    if not chart_ms:
        return []
    found: Set[str] = set()
    try:
        inds = (strategy_config_full or {}).get("indicators") or []
        for ind in inds:
            if not isinstance(ind, dict):
                continue
            for k, v in (ind.get("params") or {}).items():
                if not isinstance(v, str):
                    continue
                if not (k.endswith("_resolution") or k == "resolution"):
                    continue
                ms = _tf_step_ms(v)
                if ms and ms < chart_ms:
                    found.add(v.strip())
    except Exception:  # noqa: BLE001
        pass
    return sorted(found)


class _VerbatimDataService:
    """مزود الوضع الحرفي: نافذة الشارت للفريمات العليا + نوافذ أدق للقواطع.

    المحرك يطلب فريم الشارت (والأعلى — يبنيها داخلياً من شموع الشارت)
    والفريمات الأدق (قاطع الخروج) — هذا المزود يخدم كل طلب من نافذته
    المحضّرة. فريم أدق بلا نافذة → إطار فارغ (المحرك يقيد تاريخياً).
    """

    def __init__(self, chart_df: pd.DataFrame,
                 ltf_frames: Optional[Dict[str, pd.DataFrame]] = None):
        self._chart = chart_df
        self._ltf = dict(ltf_frames or {})

    async def get_historicallastvirsion(self, symbol=None, timeframe=None,
                                        market=None, start_date=None,
                                        end_date=None, use_cache=True,
                                        tz_offset_minutes=0, **kwargs):
        tf = str(timeframe or "").strip()
        df = self._ltf.get(tf)
        if df is None:
            df = self._chart
        out = df.copy()
        # نفس دلالات المزود الحي: قصّ على نافذة الطلب
        try:
            s = pd.Timestamp(start_date)
            e = pd.Timestamp(end_date)
            if getattr(s, "tzinfo", None) is None:
                s = s.tz_localize("UTC")
            if getattr(e, "tzinfo", None) is None:
                e = e.tz_localize("UTC")
            out = out[(out.index >= s) & (out.index <= e)]
        except Exception:  # noqa: BLE001 — قصّ دفاعي فقط
            pass
        return out

def _parse_label(decision_reason: Optional[str]) -> str:
    """S1/S2/S3/N5/N6 من decision_reason — نفس اسم القاعدة في الباك تست حرفياً.

    🔥 R69: الملتهبة تحمل N5/N6 في أسماء قواعدها — المُطابقة تشمل العائلتين.
    (عقد توافر خلفي: أسماء الترندية لا تحوي N5/N6 فلا يتغير سلوكها إطلاقاً.)
    """
    if decision_reason:
        m = _LABEL_RE.search(str(decision_reason))
        if m:
            return f"{m.group(1)}{m.group(2)}"
    # احتياط صريح — لا تخصيص صامت: العلامة مجهولة الاسم تُعرض كما هي
    return "S?"


def _to_ms(ts: datetime) -> int:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return int(ts.timestamp() * 1000)


async def _fetch_window(
    symbol: str, market: str, timeframe: str,
    candles: int = WINDOW_CANDLES,
) -> Tuple[Optional[pd.DataFrame], datetime]:
    """المرحلة ١ — الجلب الشبكي على حلقة الأحداث الرئيسية حصراً.

    data_service → المزود (كل I/O الشبكي وأقفاله المشتركة) يعيش على حلقة
    الـAPI الدائمة — لا حلقات مؤقتة تلمسه من هذه الخدمة إطلاقاً.

    ✅ LIVE-SYNC1: candles قابل للتمرير (الوضع الحرفي).
    """
    now = datetime.now(timezone.utc)
    start = _window_start(timeframe, now, candles)
    df = await _shared_data_service.get_historical_last_version(
        symbol=symbol,
        timeframe=timeframe,
        market=market,
        start_date=start,
        end_date=now,
        use_cache=True,
        tz_offset_minutes=0,  # الطوابع تبقى UTC — الفرونت يثبّت على openTime مباشرة
    )

    # تمييز الفشل المؤقت عن الخلل الدائم — عقد الاستجابة:
    # نافذة فارغة أو غير مكتملة بسبب حظر/تهدئة المزود → LiveStrategyTransientError (503)
    # فارغ بلا علامة مؤقتة (رمز غير مدرج/بلا تاريخ فعل) → LiveStrategyError (400)
    if df is None or df.empty:
        incomplete = bool((getattr(df, "attrs", None) or {}).get("fetch_incomplete"))
        rate_limited = False
        try:
            provider = _shared_data_service.providers.get(market)
            rate_limited = bool(provider and hasattr(provider, "is_rate_limited") and provider.is_rate_limited())
        except Exception:  # noqa: BLE001 — فحص تحسيني لا يعطل المسار
            rate_limited = False
        if incomplete or rate_limited:
            raise LiveStrategyTransientError(
                f"data provider temporarily rate-limited (418/429 cooldown) for {symbol} {timeframe} — retry shortly"
            )
        raise LiveStrategyError(f"No data available for {symbol} {timeframe} ({market})")

    # نافذة جزئية (بعض الدفعات فشلت والبقية نجحت) → رفض تقييم صارم:
    # زجزاج/فيبو على شموع ناقصة يولّد إشارات مغلوطة — الصحة قبل التوفر.
    if bool((getattr(df, "attrs", None) or {}).get("fetch_incomplete")):
        raise LiveStrategyTransientError(
            f"incomplete candle window for {symbol} {timeframe} (provider cooldown) — retry shortly"
        )

    return df, now


# ---------------------------------------------------------------------------
# ✅ R78-CHART — سياق الشارت بعقد الواجهة: المنطقة المسموحة/منطقة الصفقة
# + النطاقات + أحداث السيولة + البوابات الست — من هندسة المحرك نفسها.
# ---------------------------------------------------------------------------
def _zone_from_range(rng: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """✅ R78-CHART — عقد Zone للواجهة من نطاق محرك e2e (range_public).

    x1/t1 = الولادة (anchor) · x2/t2 = النهاية (death − شمعة أو آخر شمعة
    للحي — نفس حدود x_to/t_to في مستويات النطاق) · y_hi/y_lo = سقف/أرضية
    الساقين · is_live فقط عند غياب death.time. كل الأزمنة epoch-ms كما هي.
    """
    if not isinstance(rng, dict):
        return None
    try:
        p1 = rng.get("p1") or {}
        p2 = rng.get("p2") or {}
        anchor = rng.get("anchor") or {}
        death = rng.get("death") or {}
        if not anchor or p1.get("price") is None or p2.get("price") is None:
            return None
        death_time = death.get("time") if isinstance(death, dict) else None
        death_bar = death.get("bar") if isinstance(death, dict) else None
        is_live = death_time is None
        # حدود النهاية من مستويات النطاق نفسها (death−1 أو آخر شمعة للحي)
        x2 = t2 = None
        levels = rng.get("levels") or []
        if isinstance(levels, list) and levels and isinstance(levels[-1], dict):
            x2 = levels[-1].get("x_to")
            t2 = levels[-1].get("t_to")
        if x2 is None:
            x2 = (int(death_bar) - 1) if (death_bar is not None and not is_live) else None
        y_hi = max(float(p1["price"]), float(p2["price"]))
        y_lo = min(float(p1["price"]), float(p2["price"]))
        zone = {
            "x1": int(anchor.get("bar") or 0),
            "t1": anchor.get("time"),
            "x2": x2,
            "t2": t2,
            "y_hi": y_hi,
            "y_lo": y_lo,
            "dir": rng.get("dir"),
            "launch_line": rng.get("launch_line"),
            "is_live": bool(is_live),
            "extend_right": bool(is_live),
            "range_index": rng.get("index"),
            "p1": p1,
            "p2": p2,
        }
        if rng.get("degenerate") is not None:
            zone["degenerate"] = bool(rng.get("degenerate"))
        return zone
    except Exception:  # noqa: BLE001 — عقد إضافي صرف
        return None


def _zone_from_zzfib_current(cur: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """✅ R78-CHART — منطقة بديلة لمحرك ZLF الافتراضي (zzfib بلا نطاقات):
    الساق الحية الحالية (current) تحمل مستويات فيبو بحدود رسم كاملة —
    نُشكل منها عقد Zone نفسه (x1/t1 = بداية الساق · x2/t2 = آخر شمعة).
    launch_line = قيمة مستوى 0.382 بمقياس المحرك (= 0.618 بمقياس المستخدم
    — نفس ZZF_LAUNCH_LEVEL في محرك zzfib)."""
    if not isinstance(cur, dict):
        return None
    try:
        levels = cur.get("levels") or []
        if not levels or not isinstance(levels[0], dict):
            return None
        base = levels[0]
        p1, p2 = cur.get("p1"), cur.get("p2")
        if p1 is None or p2 is None:
            return None
        launch = None
        for l in levels:
            if isinstance(l, dict) and abs(float(l.get("ratio") or -1) - 0.382) < 1e-9:
                launch = l.get("value")
                break
        le = cur.get("live_extension") or {}
        zone = {
            "x1": cur.get("i1"),
            "t1": base.get("t_from"),
            "x2": base.get("x_to"),
            "t2": base.get("t_to"),
            "y_hi": max(float(p1), float(p2)),
            "y_lo": min(float(p1), float(p2)),
            "dir": cur.get("dir"),
            "launch_line": launch,
            "is_live": True,
            "extend_right": True,
            "range_index": None,
            "p1": {"bar": cur.get("i1"), "time": base.get("t_from"), "price": p1},
            "p2": {"bar": cur.get("i2"),
                   "time": le.get("t1") if isinstance(le, dict) else None,
                   "price": p2},
            "purpose": "المنطقة المسموحة — الساق الحية الحالية (محرك ZLF الافتراضي)",
        }
        return zone
    except Exception:  # noqa: BLE001
        return None


def _active_zone_from_ranges(ranges: Optional[List[Any]]) -> Optional[Dict[str, Any]]:
    """المنطقة المسموحة = آخر نطاق بلا death.time (منطقة ممتدة لليمين)."""
    if not isinstance(ranges, list):
        return None
    for rng in reversed(ranges):
        if not isinstance(rng, dict):
            continue
        death = rng.get("death") or {}
        if not isinstance(death, dict) or death.get("time") is None:
            zone = _zone_from_range(rng)
            if zone is not None:
                zone["purpose"] = "المنطقة المسموحة — النطاق الحي (بلا موت)"
                return zone
    return None


def _attach_signal_zone(ctx: Optional[Dict[str, Any]],
                        signal_candle_time: Optional[int]) -> None:
    """✅ R78-CHART — منطقة الصفقة/التكوّن بعقد Zone الكامل (وليست مجرد
    p1/p2 كما كانت): منطقة النطاق الذي وُلدت فيه الإشارة — يحددها زمن شمعة
    الإشارة داخل عمر النطاق [anchor, death). عقد صرف: لا يكسر التقييم أبداً.
    """
    if not isinstance(ctx, dict) or not signal_candle_time:
        return
    try:
        _rngs = ctx.get("ranges") if isinstance(ctx.get("ranges"), list) else []
        _st = int(signal_candle_time)
        _hit: Optional[Dict[str, Any]] = None
        for _r in _rngs:
            if not isinstance(_r, dict):
                continue
            _a = (_r.get("anchor") or {}).get("time")
            _d = (_r.get("death") or {}).get("time")
            if _a is not None and _a <= _st and (_d is None or _st < _d):
                _hit = _r  # عند التداخل النظري: الأحدث يفوز
        if _hit is not None:
            _sz = _zone_from_range(_hit)
            if _sz is not None:
                _sz["purpose"] = "منطقة الصفقة — النطاق الذي تكوّنت فيه الإشارة"
                ctx["signal_zone"] = _sz
        # ✅ R78-CHART — احتياط محرك ZLF الافتراضي (لا نطاقات): إذا كانت
        # شمعة الإشارة داخل عمر المنطقة النشطة (الساق الحية) فهي منطقة الصفقة
        if not isinstance(ctx.get("signal_zone"), dict):
            _az = ctx.get("active_zone")
            if isinstance(_az, dict):
                _a1, _a2 = _az.get("t1"), _az.get("t2")
                if _a1 is not None and _a1 <= _st and (_a2 is None or _st <= _a2):
                    _sz2 = dict(_az)
                    _sz2["purpose"] = "منطقة الصفقة — الساق الحية التي تكوّنت فيها الإشارة"
                    ctx["signal_zone"] = _sz2
    except Exception:  # noqa: BLE001
        logger.debug("R78-CHART: فشل تحديد منطقة الإشارة", exc_info=True)


def _liquidity_events_from_signals(signals: Any) -> List[Dict[str, Any]]:
    """✅ R78-CHART — أحداث السيولة R/G بعقد الواجهة من قائمة إشارات المحرك.

    تمرير حرفي لكل حقول الحدث (bar/time/side/signal/engine/states/state/
    range_index/ref_*/g_*/launch_line/trend_ok/zone_on/ema_stack_ok...) مع
    إسنادين إضافيين فقط: ref_high_time (زمن شمعة المرجع — عند قمته تُرسم
    نقطة R الحمراء) و gated (هل الحدث محجوب بوابات؟ عند غياب البوابات =
    False). الأحداث المحجوبة (side="blocked") تُعلن gated=true صراحة.
    """
    if not isinstance(signals, list):
        return []
    out: List[Dict[str, Any]] = []
    for s in signals:
        if not isinstance(s, dict):
            continue
        ev = dict(s)
        try:
            if ev.get("ref_time") is not None and ev.get("ref_high_time") is None:
                ev["ref_high_time"] = ev.get("ref_time")
            if ev.get("ref_high") is not None and ev.get("ref_high_bar") is None \
                    and ev.get("ref_bar") is not None:
                ev["ref_high_bar"] = ev.get("ref_bar")
            if ev.get("side") == "blocked":
                ev["gated"] = True
            elif ("trend_ok" in ev) or ("zone_on" in ev) or ("ema_stack_ok" in ev):
                _trend_ok = float(ev.get("trend_ok") if ev.get("trend_ok") is not None else 1)
                _zone_on = float(ev.get("zone_on") if ev.get("zone_on") is not None else 1)
                _ema_ok = float(ev.get("ema_stack_ok")
                                if ev.get("ema_stack_ok") is not None else 1)
                ev["gated"] = not (_trend_ok > 0 and _zone_on > 0 and _ema_ok > 0)
            else:
                ev.setdefault("gated", False)
        except Exception:  # noqa: BLE001 — حقول إضافية صرفة
            pass
        out.append(ev)
    return out


def _build_chart_context(
    engine: Any,
    symbol: str,
    timeframe: str,
    strategy_cfg: Optional[Dict[str, Any]] = None,
    signal_candle_time: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """✅ R78-CHART — سياق الشارت الكامل بعقد الواجهة، من هندسة المحرك نفسها.

    أمر المالك + مواصفة وكيل الفرونت (R78): «المنطقة المسموحة» (active_zone —
    teal) و«منطقة الصفقة/التكوّن» (signal_zone — amber) والنطاقات وأحداث
    السيولة R/G والبوابات الست — لكل الاستراتيجيات (المدمجة + المستخدم +
    تكوينات task_id)، حتى مع waiting (المنطقة النشطة موجودة بلا إشارة دخول).

    المصدر (صفر إعادة حساب — verbatim): أقسام geometry من نفس استدعاء
    compute_overlays الذي أنتج أعمدة قرار الإشارة — التُقطت في engine1 عبر
    capture_overlay_geometry=True وقراءت هنا من _overlay_geometry_by_symbol.

    يعاد None إذا لا geometry (محركات بلا بنية نطاقات — بت-بت سابق).
    """
    try:
        geo_by_base = (getattr(engine, "_overlay_geometry_by_symbol", None) or {}).get(symbol)
        if not isinstance(geo_by_base, dict) or not geo_by_base:
            return None
        base_name: Optional[str] = None
        if isinstance(strategy_cfg, dict):
            try:
                from app.services.indicators.overlay_columns import normalize_overlay_name
            except Exception:  # noqa: BLE001
                normalize_overlay_name = None  # type: ignore[assignment]
            for ind in strategy_cfg.get("indicators") or []:
                if not isinstance(ind, dict) or not ind.get("enabled", True):
                    continue
                nm = str(ind.get("name") or "").split(".")[0].strip().lower()
                base_name = (normalize_overlay_name(nm) if normalize_overlay_name else None)
                if base_name:
                    break
        block = geo_by_base.get(base_name) if base_name else None
        if block is None and len(geo_by_base) == 1:
            block = next(iter(geo_by_base.values()))
        if not isinstance(block, dict):
            return None

        ranges = block.get("ranges") if isinstance(block.get("ranges"), list) else []
        ctx: Dict[str, Any] = {
            "spec": "R78-CHART-CONTEXT-1",
            "source": ("engine-overlay-geometry — same compute_overlays call "
                       "that produced the decision columns (verbatim)"),
            "base": base_name,
            "symbol": symbol,
            "timeframe": timeframe,
            # ✅ عقد الواجهة: active_zone دائماً (حتى waiting) · signal_zone
            # فقط عند إشارة نشطة (تُرفق لاحقاً من _attach_signal_zone)
            "active_zone": _active_zone_from_ranges(ranges),
            "signal_zone": None,
            "ranges": ranges,
            "liquidity_events": _liquidity_events_from_signals(block.get("signals")),
            "pivots": block.get("pivots"),
            "legs": block.get("legs"),
            "current": block.get("current"),
            # البوابات الست لدرج التشريح — تمرير حرفي (غياب أي باب = null
            # والواجهة تعرضها «غير مفعلة» دفاعياً)
            "struct": block.get("struct"),
            "trend": block.get("trend"),
            "zone": block.get("zone"),
            "zone_entry": block.get("zone_entry"),
            "zone_exit": block.get("zone_exit"),
            "ema_break": block.get("ema_break"),
            "ema": block.get("ema"),
            "quality_gate": block.get("quality_gate"),
            "window": block.get("window"),
            "volume_available": block.get("volume_available"),
        }
        # ✅ R78-CHART — محرك ZLF الافتراضي (zzfib) لا نطاقات له: المنطقة
        # المسموحة من الساق الحية الحالية (current) — نفس مستويات المحرك
        # بحدود رسمها الكاملة. عائلات e2e تحكمها ranges أعلاه مباشرة.
        if ctx["active_zone"] is None and not ranges:
            _fbz = _zone_from_zzfib_current(block.get("current"))
            if _fbz is not None:
                ctx["active_zone"] = _fbz
        params = block.get("params") if isinstance(block.get("params"), dict) else {}
        ctx["zigzag_mode"] = params.get("mode")
        ctx["zigzag_length"] = params.get("length")
        if params.get("ema_lengths") is not None:
            ctx["ema_lengths"] = params.get("ema_lengths")
        if signal_candle_time:
            ctx["signal_candle_time"] = int(signal_candle_time)
        # ✅ R78-CHART — مكان تكوّن الإشارة (إن عُرفت لحظة البناء)
        _attach_signal_zone(ctx, signal_candle_time)
        return ctx
    except Exception:  # noqa: BLE001 — عقد إضافي صرف: لا يكسر التقييم أبداً
        logger.debug("R78-CHART: فشل بناء chart_context", exc_info=True)
        return None



def _evaluate_compute(
    df_raw: Optional[pd.DataFrame],
    symbol: str,
    market: str,
    timeframe: str,
    strategy_key: str,
    now: datetime,
    param_overrides: Optional[Dict[str, Any]] = None,
    strategy_config_full: Optional[Dict[str, Any]] = None,
    ltf_frames: Optional[Dict[str, pd.DataFrame]] = None,
    window_candles: int = WINDOW_CANDLES,
) -> Dict[str, Any]:
    """المرحلة ٢ — الحساب الثقيل في خيط عامل بحلقة خاصة **معزولة**.

    asyncio.run هنا آمن بنيوياً لأن كل ما تلمسه هذه الحلقة محلي:
    المحرك يستدعي get_historicallastvirsion فقط (فحص: usage واحد في
    engine1) والغلاف _PreparedDataService يعيد نسخة محلية — صفر primitives
    asyncio مشتركة مع المزود/الخدمات (نفس نمط الباك تست الداخلي 14.1).

    ✅ LIVE-SYNC1: strategy_config_full = التكوين الكامل حرفياً كما نُفّذ في
    الباك-تست (المؤشرات + القواعد + إدارة المخاطر) — يُمرّر للمحرك كما هو
    بعد نسخة عميقة، مع ltf_frames (فريمات القواطع الأدق) عبر مزود متعدد
    الفريمات. SL/TP العلويان يبقيان قالب البطل (2%/99%) كما في العقد —
    التكوين الحرفي يحمل مخاطره في risk_management الخاصة به.
    """
    async def _run() -> Dict[str, Any]:
        df = df_raw.copy() if df_raw is not None else None  # الخيط يملك نسخته الخاصة
        if df is None or df.empty:
            raise LiveStrategyError(f"No data available for {symbol} {timeframe} ({market})")

        df = df.sort_index()

        # 2) حذف الشمعة الحية (غير المغلقة) إن وجدت — التقييم على المغلقة فقط (بلا repaint)
        forming_open: Optional[float] = None
        if len(df) > 0 and _is_forming(df.index[-1].to_pydatetime(), timeframe, now):
            forming_open = float(df["open"].iloc[-1])
            df = df.iloc[:-1]

        if len(df) < MIN_CANDLES_FOR_ENGINE:
            return _waiting_payload(symbol, market, timeframe, strategy_key,
                                    note=f"insufficient history: {len(df)} closed candles")

        # اقتصاص النافذة إلى آخر window_candles شمعة مغلقة
        # (✅ LIVE-SYNC1: للوضع الحرفي تُحسب من متطلبات إحماء التكوين)
        if len(df) > window_candles:
            df = df.iloc[-window_candles:]

        # 3) شمعة الملء الاصطناعية (open حقيقي للشمعة الحية، مسطحة، حجم صفر)
        last_open_ts = df.index[-1].to_pydatetime()
        live_open = forming_open if forming_open is not None else float(df["close"].iloc[-1])
        live_open_ts = _next_candle_open(last_open_ts, timeframe)
        if live_open_ts <= last_open_ts:  # حارس ترتيب صارم
            live_open_ts = last_open_ts + timedelta(minutes=1)
        fill_row = pd.DataFrame(
            {"open": [live_open], "high": [live_open], "low": [live_open],
             "close": [live_open], "volume": [0.0]},
            index=pd.DatetimeIndex([live_open_ts], name=df.index.name or "time"),
        )
        df_prepared = pd.concat([df, fill_row])
        df_prepared = df_prepared[~df_prepared.index.duplicated(keep="last")]

        # 4) تشغيل محرك الباك تست نفسه على النافذة — بطل العقد: SL 2.0 / TP 99.0
        # ✅ ROUND21: نسخة عميقة + تجاوزات المعاملات المبيّحة (لا تلويث للقالب المعياري)
        # ✅ ROUND22: اختيار القالب حسب المحرك (zlf = الحالي كما هو · zlf_e2e = المنفصل)
        # ✅ LIVE-SYNC1: الوضع الحرفي — التكوين الكامل بت-بت + تجاوزات الاستعلام
        # (المبيّحة فقط) فوق معاملات مؤشره الأول + مزود متعدد الفريمات للقواطع.
        params_applied: Dict[str, Any] = {}
        # ✅ MGO — سياسة بوابة الهيكل الكبير قبل أي شيء آخر:
        # الوضع الحرفي يطبّق resolve(live=True): صريح التكوين > R7X_STRUCT_GATE
        # > الافتراضي «off» (أمر المالك — الشرطان يُحذفان من قواعد الدخول).
        # أعمدة struct_* تظل تُحتسب وتُعرض — المحاور الكبرى على الشارت كما هي.
        _mgo_policy: Dict[str, Any] = {"mode": "on", "removed": 0,
                                       "source": "default"}
        if strategy_config_full is not None:
            strategy_cfg, _mgo_policy = _mgo_apply_policy(
                strategy_config_full, live=True)
            strategy_cfg = copy.deepcopy(strategy_cfg)
            _inds = strategy_cfg.get("indicators") or []
            if _inds and isinstance(_inds[0], dict):
                _params = _inds[0].setdefault("params", {})
                if param_overrides:
                    for k, v in param_overrides.items():
                        _params[ZLF_PARAM_ALIAS_TO_NATIVE.get(k, k)] = v
                params_applied = dict(_params)
            engine_provider = _VerbatimDataService(df_prepared, ltf_frames)
        else:
            strategy_cfg, params_applied = _build_strategy_config(param_overrides, engine=strategy_key)
            engine_provider = _PreparedDataService(df_prepared)
        config = BacktestConfig(
            name=f"live-signal:{symbol}:{timeframe}",
            symbols=[symbol],
            timeframe=timeframe,
            market=market,
            start_date=df.index[0].to_pydatetime(),
            end_date=live_open_ts,
            initial_capital=10000.0,
            position_size_percent=100.0,     # ✅ R58 — رأس مال كامل (نسبة مئوية حقيقية في وضع percentage)
            stop_loss_percent=CHAMPION_SL_PERCENT,
            take_profit_percent=CHAMPION_TP_PERCENT,
            fill_model="next_open",
            tz_offset_minutes=0,
            strategy_config=strategy_cfg,
        )

        engine = BacktestEngine(engine_provider)
        # ✅ R78-CHART — طلب التقاط هندسة الرسم لهذا التشغيل (opt-in): المحرك
        # يخزّن indicator_sections (أقسام geometry لكل base) على
        # _overlay_geometry_by_symbol كي يبني chart_context منها بعد التشغيل —
        # نفس استدعاء compute_overlays الذي أنتج أعمدة قرار الإشارة (صفر
        # إعادة حساب). الباك-تست العادي لا يطلبها بت-بت (صفر فرق ذاكرة).
        try:
            engine.capture_overlay_geometry = True
        except Exception:  # noqa: BLE001 — opt-in صرف: لا يكسر التقييم
            pass
        result = await engine.run_backtest(config)

        # ✅ LIVE-SYNC1-CHART — إحداثيات مصدر الحقيقة من نفس تشغيل المحرك:
        # محاور الزقزاق/أرجل الرسم/نطاقات الفيبو بمستوياتها كاملة + الحالة
        # الحية (zone/struct/ema/trend) — تُرفق بحمولة الإشارة ليرسمها الشارت
        # المركزي عند الإحداثيات التي قرأها المحرك فعلاً (صفر إعادة حساب).
        chart_context = _build_chart_context(engine, symbol, timeframe, strategy_cfg)

        # 5) دورة الحياة من نتيجة المحاكاة نفسها
        trades = list(getattr(result, "trades", []) or [])
        trade_points = list(getattr(result, "trade_points", []) or [])
        entries = [tp for tp in trade_points if isinstance(tp, dict) and tp.get("type") == "entry"]

        updated_at = _to_ms(datetime.now(timezone.utc))
        base_meta = {
            "window": {
                "closed_candles": int(len(df)),
                "first_open": _to_ms(df.index[0].to_pydatetime()),
                "last_closed_open": _to_ms(df.index[-1].to_pydatetime()),
                "live_candle_open": _to_ms(live_open_ts),
                "live_candle_open_price": live_open,
            },
            "fill_model": "next_open",
            "risk": {"stop_loss_percent": CHAMPION_SL_PERCENT, "take_profit_percent": CHAMPION_TP_PERCENT},
            # ✅ ROUND22: هوية المحرك صراحةً في كل جواب (zlf أو ZLF-End-To-End)
            "engine": _ENGINE_META.get(strategy_key, strategy_key),
        }
        # ✅ LIVE-SYNC1 — هوية الوضع الحرفي: التطابق بت-بت مع الباك-تست
        if strategy_config_full is not None:
            base_meta["engine"] = (
                "VERBATIM (تكوين المستخدم الكامل حرفياً — نفس محرك الباك-تست بت-بت)")
            base_meta["verbatim"] = True
            base_meta["window_candles"] = int(window_candles)
            base_meta["window_capped"] = bool(window_candles >= VERBATIM_MAX_CANDLES)
            if ltf_frames:
                base_meta["ltf_frames"] = {k: int(len(v)) for k, v in ltf_frames.items()}
            # ✅ MGO — شفافية السياسة في كل جواب حرفي
            base_meta["struct_gate_policy"] = _mgo_policy_echo(_mgo_policy)
        # ✅ ROUND21: الشفافية — الجواب يعلن المعاملات التي طبّقها هذا التقييم
        # (يظهر فقط عند تمرير تجاوزات — الأوفّلود الافتراضي بلا تغيير في شكل الجواب)
        if params_applied:
            base_meta["params_applied"] = dict(params_applied)
        # ✅ R78-CHART (المهمة 3) — مرآة أسماء أصلية في meta.params_applied:
        # الواجهة (احتياط R77) يستنتج نوع الـoverlay من mode/length/ema_lengths
        # وليس zz_mode/zz_depth — نضيف المفاتيح الأصلية من تكوين الاستراتيجية
        # نفسه (الوضع الحرفي أصلاً بأسماء أصلية — المرآة له هوية خالصة).
        try:
            _native_mirror: Dict[str, Any] = {}
            _inds_m = (strategy_cfg or {}).get("indicators") or []
            if _inds_m and isinstance(_inds_m[0], dict):
                _pm = _inds_m[0].get("params") or {}
                for _nk in ("mode", "length", "ema_lengths", "ema_resolution",
                            "trend_periods", "zone_exit_resolution", "zone_exit_length"):
                    if _nk in _pm:
                        _native_mirror[_nk] = _pm[_nk]
            if _native_mirror:
                _pa = dict(base_meta.get("params_applied") or {})
                _pa.update(_native_mirror)
                base_meta["params_applied"] = _pa
        except Exception:  # noqa: BLE001 — شفافية إضافية صرفة
            pass
        # ✅ R78-CHART (المهمة 3) — هوية المصدر في كل جواب (حتى بلا task_id):
        # strategy_family يعرّف الواجهة على المحرك/عائلة الزقزاق فيبني احتياط
        # R77 ويختار نوع الـoverlay الصحيح. (وضع task_id يُغلفه الموجه فوق هذا).
        try:
            if strategy_config_full is not None:
                _fam = None
                _inds_f = (strategy_cfg or {}).get("indicators") or []
                if _inds_f and isinstance(_inds_f[0], dict):
                    _fam = str(_inds_f[0].get("name") or "").split(".")[0].strip().lower()
                base_meta["source"] = {
                    "strategy_family": _fam or strategy_key,
                    "strategy_key": strategy_key,
                    "mode": "verbatim",
                }
            else:
                base_meta["source"] = {
                    "strategy_family": _BUILTIN_FAMILY.get(strategy_key, strategy_key),
                    "strategy_key": strategy_key,
                    "mode": "builtin",
                }
        except Exception:  # noqa: BLE001
            pass

        if not trades:
            wp = _waiting_payload(symbol, market, timeframe, strategy_key,
                                  meta=base_meta, updated_at=updated_at)
            if chart_context is not None:
                wp["chart_context"] = chart_context
            return wp

        last = trades[-1]
        exit_reason = str(getattr(last, "exit_reason", "") or "")

        if exit_reason == "End of Data":
            # الموضع ما يزال مفتوحاً حياً → الإشارة نشطة
            ep = next((tp for tp in entries if tp.get("trade_id") == getattr(last, "id", None)), None)
            label = _parse_label((ep or {}).get("decision_reason"))
            seq = (entries.index(ep) + 1) if ep in entries else len(entries)
            # side: حقل direction النصي ("long"/"short") — والاحتياط من enum position_type
            side_val = str(getattr(last, "direction", None) or "").strip().lower()
            if side_val not in ("long", "short"):
                side_val = str(getattr(last, "position_type", "long")).split(".")[-1].strip().lower()
            signal = {
                "label": label,
                "seq": int(seq),
                "side": side_val,
                "price": float(getattr(last, "entry_price")),
                "candle_time": _to_ms(getattr(last, "entry_time")),
                "emitted_at": updated_at,
                "sl": float(getattr(last, "stop_loss") or 0.0) or None,
                "tp": float(getattr(last, "take_profit") or 0.0) or None,
                "decision_reason": (ep or {}).get("decision_reason"),
            }
            if chart_context is not None and signal.get("candle_time"):
                chart_context["signal_candle_time"] = int(signal["candle_time"])
                # ✅ R78-CHART — منطقة تكوّن هذه الإشارة بالذات + صندوق الصفقة
                # (sl/tp في جذر السياق — عقد الواجهة لرسم Entry/TP/SL مع R:R)
                _attach_signal_zone(chart_context, int(signal["candle_time"]))
                if signal.get("sl") is not None:
                    chart_context["sl"] = float(signal["sl"])
                if signal.get("tp") is not None:
                    chart_context["tp"] = float(signal["tp"])
            return {
                "symbol": symbol, "market": market, "timeframe": timeframe,
                "strategy": strategy_key,
                "has_signal": True, "state": "active",
                "signal": signal, "updated_at": updated_at, "meta": base_meta,
                "chart_context": chart_context,
            }

        # خروج حقيقي (SL / انقلاب الساق / خروج إشارة) → آخر إشارة أُلغيت
        return {
            "symbol": symbol, "market": market, "timeframe": timeframe,
            "strategy": strategy_key,
            "has_signal": False, "state": "invalidated",
            "signal": None,
            "invalidated_by": exit_reason,
            "updated_at": updated_at, "meta": base_meta,
            "chart_context": chart_context,
        }

    return asyncio.run(_run())


def _waiting_payload(symbol, market, timeframe, strategy_key, meta=None, updated_at=None, note=None):
    payload = {
        "symbol": symbol, "market": market, "timeframe": timeframe,
        "strategy": strategy_key,
        "has_signal": False, "state": "waiting", "signal": None,
        "updated_at": updated_at or _to_ms(datetime.now(timezone.utc)),
    }
    if meta:
        payload["meta"] = meta
    if note:
        payload["note"] = note
    return payload


async def _evaluate_full(
    symbol: str, market: str, timeframe: str, strategy_key: str,
    param_overrides: Optional[Dict[str, Any]] = None,
    strategy_config_full: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """خط الأنابيب الكامل: جلب على الحلقة الرئيسية + حساب في خيط معزول.

    ✅ LIVE-SYNC1 — الوضع الحرفي: نافذة الجلب تُحسب من متطلبات إحماء
    التكوين، وتُجلب فريمات القواطع الأدق (قاطع الخروج 5m مثلاً) بنفس
    نافذة الزمن — ثم يُقيّم المحرك بالتكوين الكامل عبر مزود متعدد الفريمات.
    فشل جلب فريم أدق = تحذير واستمرار (المحرك يقيد تاريخياً كما في الباك-تست).
    """
    window_candles = WINDOW_CANDLES
    ltf_frames: Dict[str, pd.DataFrame] = {}
    if strategy_config_full is not None:
        window_candles = _required_window_candles(strategy_config_full, timeframe)
    df_raw, now = await _fetch_window(symbol, market, timeframe, candles=window_candles)
    if strategy_config_full is not None:
        for tf in _discover_ltf_timeframes(strategy_config_full, timeframe):
            try:
                ltf_df, _ = await _fetch_window(symbol, market, tf,
                                                candles=window_candles * 4)
                if ltf_df is not None and not ltf_df.empty:
                    ltf_frames[tf] = ltf_df
            except Exception:  # noqa: BLE001 — فريم أدق فاشل = تقييد تاريخي
                logger.warning(
                    "LIVE-SYNC1: فشل جلب فريم القاطع الأدق %s (%s) — "
                    "التقييد التاريخي يسود", tf, symbol)
    # ✅ FREEZE-FIX1 — الحساب الثقيل في عملية منفصلة (نهاية تجمّد الحلقة):
    # خيط asyncio.to_thread يتشارك الـGIL مع حلقة HTTP في العملية نفسها —
    # حساب المحرك (2001 شمعة × 47 عمود مؤشرات) CPU خالص يخنق الـGIL فتتجوّع
    # حلقة uvicorn التي تخدم الطلبات في نفس العملية (وبها محركات R70/R72)
    # ⇒ الاتصالات المعلقة تستنزف حد المتصفح (6 اتصالات/origin) ⇒ «النظام
    # كله متجمد». العزل في ProcessPoolExecutor (عملية ابن fork) يلغي اشتراك
    # الـGIL نهائياً: حلقة HTTP تظل مستجيبة 100% أثناء التقييم.
    return await _run_heavy_compute(
        df_raw, symbol, market, timeframe, strategy_key, now,
        param_overrides, strategy_config_full, ltf_frames or None, window_candles,
    )


# ------------------------------------------------------------------
# ✅ FREEZE-FIX1 — منفّذ الحساب الثقيل المعزول (عملية مستقلة بلا GIL)
# ------------------------------------------------------------------
_compute_pool: Optional["ProcessPoolExecutor"] = None
_compute_pool_lock = threading.Lock()
_compute_pool_failed = 0          # عدّاد فشل (لتراجع تلقائي للخيط بعد عطلات متتالية)


def _compute_mode() -> str:
    """process (افتراضي) | thread (تراجع بلا كود عبر LIVE_SIG_COMPUTE=thread)."""
    mode = (os.getenv("LIVE_SIG_COMPUTE") or "").strip().lower()
    return mode if mode in ("process", "thread") else "process"


def _pool_ping() -> str:
    """علامة حياة لعملية الحساب — تُستخدم لتسخين المسبح عند الإنشاء
    (يدفع كلفة استيراد الوحدات في الأبناء مسبقاً قبل أول تقييم حقيقي)."""
    return "FREEZE-FIX1:compute-pool-ready"


def _pool_env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name) or default))
    except (TypeError, ValueError):
        return default


def _get_compute_pool():
    """مسبح عمليات معزول كسول ومحمي — ينشأ مرة واحدة عند أول تقييم.

    forkserver (الافتراضي): خادم نظيف يُفرخ منه الأبناء — الأبناء بلا
    أقفال/خيوط موروثة من الأب (لا خطر deadlock تخليلي) وتدفع كلفة
    الاستيراد مرة واحدة عند أول مهمة. قابل للتبديل عبر LIVE_SIG_POOL_CTX
    (forkserver | spawn | fork) حسب بيئة التشغيل.
    """
    global _compute_pool
    if _compute_pool is not None:
        return _compute_pool
    with _compute_pool_lock:
        if _compute_pool is not None:
            return _compute_pool
        size = _pool_env_int("LIVE_SIG_POOL_SIZE", 1)
        ctx_name = (os.getenv("LIVE_SIG_POOL_CTX") or "").strip().lower() or "forkserver"
        try:
            mp_ctx = multiprocessing.get_context(ctx_name)
        except ValueError:  # اسم سياق غير معروف — ارجع للأمين
            mp_ctx = multiprocessing.get_context("forkserver")
        pool = ProcessPoolExecutor(max_workers=size, mp_context=mp_ctx)
        _compute_pool = pool
        logger.info(
            "FREEZE-FIX1: عُزل حساب الإشارة الحية في مسبح عمليات "
            "(size=%d, ctx=%s, mode=%s) — حلقة HTTP لا تتقاسم الـGIL مع التقييم بعد الآن",
            size, ctx_name, _compute_mode())
        # تسخين: يدفع استيراد الوحدات في الابن الآن لا عند أول إشارة حقيقية
        try:
            pool.submit(_pool_ping)
        except Exception:  # noqa: BLE001 — تسخين على أفضل جهود
            pass
        return _compute_pool


def _drop_compute_pool() -> None:
    """إسقاط مسبح معطوب — يُعاد إنشاؤه عند الطلب التالي (شفاء ذاتي)."""
    global _compute_pool
    with _compute_pool_lock:
        pool, _compute_pool = _compute_pool, None
    try:
        if pool is not None:
            pool.shutdown(wait=False)
    except Exception:  # noqa: BLE001 — إغلاق مسبح معطوب لا يرفع أبداً
        pass


async def _run_heavy_compute(
    df_raw: Optional[pd.DataFrame],
    symbol: str, market: str, timeframe: str, strategy_key: str,
    now: datetime,
    param_overrides: Optional[Dict[str, Any]] = None,
    strategy_config_full: Optional[Dict[str, Any]] = None,
    ltf_frames: Optional[Dict[str, pd.DataFrame]] = None,
    window_candles: int = WINDOW_CANDLES,
) -> Dict[str, Any]:
    """توزيع المرحلة ٢ (CPU الخالص): عملية معزولة افتراضياً · خيط عند التراجع.

    المدخلات/المخرجات كلها picklable (DataFrames + قواميس JSON-like) ولا
    يلمس المسار DB/Redis إطلاقاً (فحص: zero session/redis في engine1) —
    العملية الابن تعمل على نسخة بيانات صرفة. أي فشل بنية تحتية
    (BrokenProcessPool / فشل تخليل) = تحذير واحد + سقوط رشيق إلى مسار
    الخيط الحالي (تُقيّم الطلب بلا انقطاع) — الفشل النطاقي (LiveStrategy*)
    يمرّ حراً كما هو.
    """
    global _compute_pool_failed
    if _compute_mode() == "thread" or _compute_pool_failed >= 3:
        return await asyncio.to_thread(
            _evaluate_compute, df_raw, symbol, market, timeframe, strategy_key, now,
            param_overrides, strategy_config_full, ltf_frames, window_candles,
        )
    try:
        pool = _get_compute_pool()
        work = functools.partial(
            _evaluate_compute,
            df_raw=df_raw, symbol=symbol, market=market, timeframe=timeframe,
            strategy_key=strategy_key, now=now,
            param_overrides=param_overrides,
            strategy_config_full=strategy_config_full,
            ltf_frames=ltf_frames, window_candles=window_candles,
        )
        return await asyncio.get_running_loop().run_in_executor(pool, work)
    except (BrokenProcessPool, pickle.PicklingError, TypeError, AttributeError) as exc:
        # بنية تحتية فقط: مسبح مكسور/حمولة غير قابلة للتخليل — تراجع رشيق
        _compute_pool_failed += 1
        _drop_compute_pool()
        logger.warning(
            "FREEZE-FIX1: انكسر مسبح الحساب (%s: %s) — تراجع لمسار الخيط "
            "لهذا الطلب (non-fatal)", type(exc).__name__, exc)
    except asyncio.CancelledError:
        raise  # إلغاء المتصل ليس فشل بنية تحتية
    return await asyncio.to_thread(
        _evaluate_compute, df_raw, symbol, market, timeframe, strategy_key, now,
        param_overrides, strategy_config_full, ltf_frames, window_candles,
    )


async def evaluate_live_signal(
    symbol: str, market: str, timeframe: str, strategy: str,
    param_overrides: Optional[Dict[str, Any]] = None,
    strategy_config_full: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """نقطة الدخول العامة — كاش نجاح 10s + كاش سلبي للفشل المؤقت + دمج
    الطلبات المتزامنة بانتظار غير حاجب + سقف زمني صارم.

    ✅ ROUND21: param_overrides = تجاوزات معاملات zigzag_fib (اختيارية، مبيّحة).
    توقيع التجاوزات جزء من مفتاح الكاش — نداء (20) لا يعيد أبداً جواب نداء (240).

    تسلسل الأسبقية (الأرخص أولاً):
      1. كاش سلبي صالح → 503 فوري، صفر شبكة (يحمي ميزانية المزود من القطيع).
      2. كاش نجاح طازج → الجواب فوراً، صفر شبكة.
      3. حساب جارٍ لنفس المفتاح → انتظر نتيجته (غير حاجب) وارث كاشه.
      4. حساب كامل — وعند الفشل المؤقت يُخزَّن الكاش السلبي للجميع.
    """
    verbatim = strategy_config_full is not None
    if verbatim:
        if not isinstance(strategy_config_full, dict) \
                or not strategy_config_full.get("indicators"):
            raise LiveStrategyError(
                "strategy_config_full يجب أن يكون تكوين استراتيجية كاملاً "
                "(قاموساً فيه indicators غير فارغة)")
        # ✅ MGO — وضع بوابة الهيكل الكبير داخل بصمة الكاش: قلب
        # R7X_STRUCT_GATE (أو struct_gate الصريح) يفتح خانة كاش جديدة —
        # لا يُقدّم جوابًا قديمًا بسياسة قديمة أبدًا.
        _mgo_mode_sig = resolve_struct_gate_mode(
            strategy_config_full, live=True)
        strategy_key = ("verbatim:" + _verbatim_sig(strategy_config_full)
                        + ":mgo=" + _mgo_mode_sig)
        applied = dict(param_overrides) if param_overrides else None
    else:
        key_strategy = strategy.strip().lower()
        if key_strategy not in _STRATEGY_ALIASES:
            raise LiveStrategyError(
                    f"Unsupported strategy: {strategy!r} — supported: 'zigzag_fib' "
                "(ZLF — المحرك الحالي) و 'zigzag_fib_e2e' "
                "(ZLF-End-To-End — المحرك المنفصل — ROUND22) و 'zigzag_fib_e2e_trendy' "
                "(ZLF-End-To-End-Trendy — الزقزاق البطل e2e الترنديه — ROUND32) و "
                "'zigzag_fib_e2e_blazing' "
                "(ZLF-End-To-End-Blazing — الترندية الملتهبة S1/S2/S3+N5/N6 — R69) و "
                "'zigzag_fib_e2e_trendy_macd' "
                "(PRO73 — الترندية الماكدية: بوابة الموشرات 67 نسخة + الحالات) و "
                "'zigzag_fib_e2e_blazing_macd' "
                "(PRO73 — الملتهبة الماكدية: بوابة الموشرات 67 نسخة + الحالات)"
            )
        strategy_key = _STRATEGY_ALIASES[key_strategy]
        # ✅ ROUND21: تحقق التجاوزات قبل أي شيء (خطأ عقد → 400) + توقيعها في مفتاح الكاش
        # ✅ ROUND22: تحقق حسب المحرك — للمحرك المنفصل معاملاته الخاصة فقط
        # ✅ ROUND32: للترندية معاملاتها الخاصة (الزقزاق + قوالب الترند الثلاثة)
        # 🔥 R69: للملتهبة معاملاتها (الزقزاق + قوالب الترند — البوابة تقبل ن5/ن6)
        # ✅ PRO73: للماكديين نفس معاملات أصليهما (الزقزاق + قوالب الترند) —
        #           طبقة الموشرات قالبية داخل القالب (تُدار عبر خدمة التحكم لا query)
        if strategy_key in ("zlf_e2e_blazing", "zlf_e2e_blazing_macd"):
            applied = _normalize_blazing_overrides(param_overrides)
        elif strategy_key in ("zlf_e2e_trendy", "zlf_e2e_trendy_macd"):
            applied = _normalize_trendy_overrides(param_overrides)
        elif strategy_key == "zlf_e2e":
            applied = _normalize_e2e_overrides(param_overrides)
        else:
            applied = normalize_zlf_overrides(param_overrides)
    override_sig = json.dumps(applied, sort_keys=True, separators=(",", ":"), default=str) if applied else ""
    key = _cache_key(symbol, market, timeframe, strategy_key) + (override_sig,)
    # ✅ LIVE-SYNC1 — سقف أوسع للوضع الحرفي (إحماء أطول + فريمات القواطع)
    eval_timeout = VERBATIM_TIMEOUT_SECONDS if verbatim else EVALUATION_TIMEOUT_SECONDS

    # 1) كاش طازج؟ ثم (كاش سلبي + تدهور لطيف للنجاح القديم)؟
    now_mono = _time.monotonic()
    with _lock:
        neg = _neg_cache.get(key)          # (expiry, msg, attempts) أو None
        neg_active = bool(neg and now_mono < neg[0])
        hit = _cache.get(key)
        hit_age = (now_mono - hit[0]) if hit else None
        fresh = bool(hit and hit_age < CACHE_TTL_SECONDS)
        stale_ok = bool(hit and hit_age < STALE_MAX_SECONDS)
        if fresh:
            return hit[1]
        if neg_active:
            if stale_ok:
                # فشل تحديث لرمز لديه إشارة سابقة سليمة → نخدم القديم موسوماً
                # (فشل جلب 11 شمعة لا يلغي إشارة حُسبت من 2000 شمعة)
                return _stale_payload(hit)
            raise LiveStrategyTransientError(neg[1])
        event = _inflight.get(key)

    if event is not None:
        # طلب آخر يحسب نفس المفتاح — انتظر نتيجته بدون تجميد حلقة الأحداث
        # (event.wait الحاجب كان يجمّد الحلقة كلها حتى 45 ثانية!)
        if await asyncio.to_thread(event.wait, eval_timeout):
            with _lock:
                now_mono = _time.monotonic()
                neg = _neg_cache.get(key)
                neg_active = bool(neg and now_mono < neg[0])
                hit = _cache.get(key)
                hit_age = (now_mono - hit[0]) if hit else None
                if hit and hit_age < CACHE_TTL_SECONDS:
                    return hit[1]
                if neg_active:
                    if hit and hit_age < STALE_MAX_SECONDS:
                        return _stale_payload(hit)
                    # المنتَج فشل مؤقتاً — ورّث الكاش السلبي بدل طلب شبكي مكرر
                    raise LiveStrategyTransientError(neg[1])
                if hit:
                    return hit[1]
        # انتهى الانتظار بلا نتيجة → تابع حساباً خاصاً (أمان قبل الأداء)

    # 2) سجّل نفسك كحاسب حالي
    my_event = threading.Event()
    with _lock:
        _inflight[key] = my_event

    try:
        started = _time.perf_counter()
        try:
            payload = await asyncio.wait_for(
                _evaluate_full(key[0], key[1], key[2], strategy_key, applied or None,
                               strategy_config_full if verbatim else None),
                timeout=eval_timeout,
            )
        except asyncio.TimeoutError:
            # تجاوز السقف = فشل مؤقت بإجماع العقد (503) + كاش سلبي للقطيع
            msg = f"evaluation timed out after {eval_timeout}s for {key[0]} {key[2]} — retry shortly"
            _neg_put(key, msg)
            raise LiveStrategyTransientError(msg) from None
        except LiveStrategyTransientError as e:
            # فشل مؤقت (تهدئة 418/429 أو نافذة غير مكتملة) — اكتم القطيع 20-28s
            ttl = _neg_put(key, str(e))
            logger.debug(
                "negative cache: %s %s %s → 503 لمدة %.1fs (بدون شبكة)",
                key[0], key[1], key[2], ttl,
            )
            raise
        payload.setdefault("meta", {})["evaluation_ms"] = round((_time.perf_counter() - started) * 1000, 1)
        with _lock:
            _cache[key] = (_time.monotonic(), payload)
            _neg_cache.pop(key, None)  # نجاح = صفّار التراجع الأسي وفتح الطريق
        return payload
    finally:
        with _lock:
            # تحقق الهوية: طالب خاص انطلق بعد انتهاء انتظاره لا يمسح event غيره
            if _inflight.get(key) is my_event:
                _inflight.pop(key, None)
        my_event.set()
