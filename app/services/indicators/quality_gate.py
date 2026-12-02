# =============================================================================
# ✅ QGATE1 — بوابة جودة الموجة (Fresh-Wave Quality Gate)
# «فلتر رفع جودة الدخول: لا تدخل بنهاية موجة صاعدة هرمت»
# =============================================================================
# مواصفة صاحب القرار (جلسة EMA5M-QUALITY · 2026-11-29): رفع جودة إشارات
# الدخول في المتجبره دون المساس بأي مؤشر أو بوابة قائمة (رصة EMA
# 50/100/200/350/500 فريم الساعة وكل شيء آخر محفوظ بت-بت).
#
# الفكرة المكتشفة من تشريح الباك-تست 10001759 (THETAUSDT 15m · 29 صفقة
# موزونة على جودة النتيجة):
#   · الدخولات الناجحة (ارتفع السعر كثيراً): عمر «الموجة الصاعدة» على
#     فريم أدق (5m) لحظة الدخول = وسطياً 0.9 ساعة — موجة فتية تولد للتو.
#   · الدخولات الفاشلة (دخلنا بقمة/نهاية موجة): عمر الموجة وسطياً 2.9
#     ساعة — ثلاثة أضعاف: الاندفاع الصاعد هرم قبل الدخول.
#   · العتبة الفاصلة 30 شمعة 5m (2.5h) تفصل: تُبقي 10/12 ناجحاً كبيراً
#     و2/2 متوسطاً، وتصدّ 11 فاشلاً مقابل ناجحَين فقط (كل الخسائر
#     الكبيرة -16.8%/-17.9%/-10.3% تُصدّ).
#
# تعريف «الموجة» (سببي بالكامل بلا استشراف ولا إعادة رسم):
#   عمر الموجة عند شمعة LTF j = عدد شموع LTF منذ آخر تقاطع صاعد
#   EMA(الأسرع) فوق EMA(الأبطأ) — افتراضياً EMA5 فوق EMA21 على 5m
#   (الأسرع/الأبطأ من quality_lengths المكونة). فريم أدق حقيقي من طبقة
#   البيانات (نفس عقد ZONE-EXIT-LTF1): الشريط النامي لا يُرى إطلاقاً.
#
# العقد (إضافة صرفة — نفس عقد R76/ZONE-EXIT):
#   · غياب quality_gate (أو "none") ⇒ صفر فرق بت-بت على كل الاستراتيجيات
#     القائمة (لا نداء، لا حساب، لا عمود إضافي في مسار القرار).
#   · الفشل الدفاعي (غياب سياق الفريم الأدق/فريم غير أدق/استثناء) ⇒
#     البوابة تُعطَّل شفافيةً (الدخول يبقى كما كان بت-بت) مع توثيق السبب
#     في meta المؤشر — لا كسر للمحرك أبداً.
#   · كل الأسماء الجديدة zzfetqe_quality_* / zzfetqe_entry_qblocked_* —
#     لا تتداخل مع أي عقد أعمدة قائم.
#
# ✅ QGATE2 — بوابة زخم الموجة (Wave-Gain · امتداد جلسة BIG3-2022):
# «لا تدخل موجة صاعدة بلا زخم: ربح الموجة منذ التقاطع ≥ حد أدنى»
#
# بعد تأكيد أن بوابة العمر خاصية لكل رمز (THETA قوية · ETH موجبة ·
# SOL معكوسة · GNO سالبة — نافذتا 2021 و2022)، تشريح مستويات الجودة
# الثلاثة على 178 صفقة (نافذة 2022) كشف الفاصل الثاني:
#   · الدخولات الفاشلة L3 تحدث في سياق زخم ضعيف لحظة الدخول: ربح الموجة
#     5x21 منذ التقاطع وسطياً 1.3-1.7% · الدخولات الناجحة L1: 2.8-3.2%
#   · AUC الفصل L1 ضد L3: SOL 0.579 · ETH 0.767 · GNO 0.817 (↑L1 دائماً)
#   · الأثر المباشر لحد ≥ 0.9-1.1% على SOL (الرمز المعكوس): نافذة 2022
#     يحجب مجموعات سالبة -339$ (مستقرة زمنياً) · نافذة 2021: -7,329$ —
#     الاتجاه نفسه في نافذتين مستقلتين.
#
# العقد (إضافة صرفة فوق QGATE1):
#   · "fresh_wave" كما هو حرفياً بت-بت (المنطق والمخرجات والأعمدة)
#   · "wave_gain" وضع جديد نقي: البوابة = موجة قائمة ∧ ربحها ≥
#     min_wave_gain_pct — لا حد للعمر إطلاقاً (انعكاس أثر العمر على
#     الرموز الاتجاهية المستمرة هو الدافع)
#   · عمود شفافية zzfetqe_quality_wave_gain في وضع wave_gain فقط

# ✅ QGATE3 — بوابة جودة الموجة المركبة (Wave-Quality · جلسة إبادة L3):
# «لا تدخل موجة ضعيفة: عمر + زخم + قوة ترند اتجاهية — شروط AND انتقائية»
#
# الطلب: إصلاح مستويات جودة الشراء بإبادة الدخولات الفاشلة (L3 = نزل
# السعر بعدها لأننا دخلنا بقمة/نهاية موجة). البحث الإنترنتي (ADX>25 لتأكيد
# قوة الترند · فلاتر التمدد ATR · الزخم الضحل = إشارة ضعيفة) + التشريح
# المحلي على نافذتين مستقلتين (2021 و2022 · SOL/ETH/GNO · 311 صفقة)
# كشف المحددات المتعامدة:
#   · زخم الموجة (wave_gain منذ التقاطع): الفاشلات بموجة بلا زخم
#     (وسطي 1.2-1.7%) والناجحات بزخم قوي (2.8-3.2%) — AUC 0.58-0.82
#   · قوة الترند لحظة الدخول (ADX14 على 5m): الفاشلات بترند ضعيف
#     (وسطي 32-38) والناجحات بترند قوي (39-46) — AUC 0.62-0.69
#   · الاتجاهية الصافية (+DI−−DI على 5m): الفاصل الأقوى لإيثريوم
#     (AUC 0.705) — الدخول الناجح يحتاج هيمنة شرائية صافية ≥ 20
#
# العقد (إضافة صرفة فوق QGATE2):
#   · "fresh_wave" و"wave_gain" كما هما حرفياً بت-بت
#   · "wave_quality" وضع جديد نقي: البوابة = موجة قائمة ∧ (كل الشرط
#     الاختيارية المقدمة فقط — غياب البارامتر = الشرط معطل):
#       fresh_wave_max_bars (سقف العمر) · min_wave_gain_pct (أرضية الزخم)
#       min_adx_5m (أرضية ADX14) · min_di_spread_5m (أرضية +DI−−DI)
#   · أعمدة شفافية zzfetqe_quality_{wave_gain,adx,di_spread} في
#     wave_quality فقط — لا مفاتيح جديدة في الوضعين القديمين
# =============================================================================

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.services.indicators.overlays_mtf_ema import (
    _ema_tv,
    _norm_candles_arrays,
    _parse_resolution,
)

logger = logging.getLogger(__name__)

__all__ = [
    "QUALITY_GATE_SPEC",
    "set_quality_ltf_context",
    "clear_quality_ltf_context",
    "norm_quality_gate",
    "norm_quality_lengths",
    "norm_min_wave_gain",
    "norm_min_adx",
    "norm_min_di_spread",
    "norm_min_green_streak",
    "compute_quality_gate",
]

QUALITY_GATE_SPEC = "QGATE3-wave-quality-gate"

# القيم المفسَّرة كـ «معطَّل» (غياب البوابة = السلوك التاريخي بت-بت)
_QGATE_DISABLED_TOKENS = {"", "none", "off", "false", "0", "no", "disabled"}
# الأسماء المقبولة لبوابة العمر (QGATE1)
_QGATE_FRESH_WAVE_TOKENS = {"fresh_wave", "fresh", "wave", "freshwave"}
# ✅ QGATE2 — الأسماء المقبولة لبوابة الزخم (ربح الموجة الأدنى)
_QGATE_WAVE_GAIN_TOKENS = {"wave_gain", "wavegain", "gain", "momentum", "min_gain"}
# ✅ QGATE3 — الأسماء المقبولة للبوابة المركبة (شروط AND انتقائية)
_QGATE_WAVE_QUALITY_TOKENS = {"wave_quality", "wavequality", "wq", "quality", "combo", "combined"}

DEFAULT_QUALITY_RESOLUTION = "5m"
DEFAULT_QUALITY_LENGTHS: Tuple[int, ...] = (5, 8, 13, 21)
DEFAULT_FRESH_WAVE_MAX_BARS = 30  # 30 شمعة 5m = 2.5 ساعة
DEFAULT_MIN_WAVE_GAIN_PCT = 0.9  # عتبة الزخم المكتشفة من تشريح نافذة 2022

# ✅ سياق بيانات الفريم الأدق الحقيقية (نفس نمط ZONE-EXIT-LTF1):
# يجلبه محرك الباك-تست من طبقة البيانات ويسجّله هنا قبل حساب المؤشرات
# ثم يمسحه بعده (try/finally). غياب السياق ⇒ تعطيل شفاف (لا كسر أبداً).
_LTF_QUALITY_CONTEXT: Dict[str, Any] = {}


def set_quality_ltf_context(candles: Any, resolution: str) -> None:
    """تسجيل شموع فريم أدق حقيقية لبوابة الجودة (يستدعيه محرك الباك-تست)."""
    _LTF_QUALITY_CONTEXT[str(resolution)] = candles


def clear_quality_ltf_context() -> None:
    """إفراغ السياق — يستدعيه محرك الباك-تست في finally دائماً."""
    _LTF_QUALITY_CONTEXT.clear()


def _ltf_context_for(label: str) -> Optional[Any]:
    return _LTF_QUALITY_CONTEXT.get(str(label))


def norm_quality_gate(raw: Any) -> Optional[str]:
    """تطبيع اسم البوابة — None عند التعطيل (السلوك التاريخي بت-بت).

    يقبل: None/""/"none"/"off"/... ⇒ None (معطل) · "fresh_wave" (ومرادفاتها
    fresh/wave/freshwave) ⇒ "fresh_wave" · "wave_gain" (ومرادفاتها
    wavegain/gain/momentum/min_gain) ⇒ "wave_gain" (QGATE2). أي قيمة أخرى
    ⇒ ValueError برسالة عربية صريحة (لا تطبيق صامت لاسم غير مفهوم).
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        # قيمة منطقية: True = fresh_wave · False = معطل
        return "fresh_wave" if raw else None
    s = str(raw).strip().lower()
    if s in _QGATE_DISABLED_TOKENS:
        return None
    if s in _QGATE_FRESH_WAVE_TOKENS:
        return "fresh_wave"
    if s in _QGATE_WAVE_GAIN_TOKENS:
        return "wave_gain"
    if s in _QGATE_WAVE_QUALITY_TOKENS:
        return "wave_quality"
    raise ValueError(
        f"بوابة جودة غير معروفة: '{raw}' — المدعومة: 'fresh_wave' "
        "(عمر آخر تقاطع صاعد EMA-الأسرع فوق EMA-الأبطأ على فريم أدق ≤ حد) و "
        "'wave_gain' (ربح الموجة منذ التقاطع ≥ min_wave_gain_pct) و "
        "'wave_quality' (موجة قائمة ∧ شروط AND انتقائية: سقف عمر + أرضية "
        "زخم + أرضية ADX14 + أرضية +DI−−DI — كل بارامتر غائب = شرطه معطل). "
        "استخدم 'none' أو احذف quality_gate للتعطيل."
    )


def norm_min_wave_gain(raw: Any) -> float:
    """تطبيع حد الزخم الأدنى لبوابة wave_gain — افتراضي 0.9% (عتبة التشريح).

    يقبل أي عدد ≥ 0 (تُقصّ السوالب إلى 0 = «موجة قائمة تكفي»). القيم غير
    الصالحة ⇒ الافتراضي + تحذير (نفس عقد fresh_wave_max_bars).
    """
    if raw is None:
        return DEFAULT_MIN_WAVE_GAIN_PCT
    try:
        v = float(raw)
    except (TypeError, ValueError):
        logger.warning(
            "QGATE2: min_wave_gain_pct غير صالحة (%r) — استُخدم الافتراضي %.2f%%",
            raw, DEFAULT_MIN_WAVE_GAIN_PCT)
        return DEFAULT_MIN_WAVE_GAIN_PCT
    return v if v > 0.0 else 0.0


def norm_min_green_streak(raw: Any) -> Optional[int]:
    """✅ QGATE3 — أرضية الشموع الخضراء المتتالية (إغلاقات صاعدة متتابعة
    على فريم الجودة) — None = الشرط معطل.

    يقبل أي عدد صحيح ≥ 0 (يُقصّ لأعلى 96 كحد فحص المرجع). غير الصالح
    ⇒ تحذير + None (نفس عقد بقية شروط الوضع المركب).
    """
    if raw is None:
        return None
    try:
        v = int(float(raw))
    except (TypeError, ValueError):
        logger.warning("QGATE3: min_green_streak_5m غير صالحة (%r) — عُطّل شرط الخضرة", raw)
        return None
    if v < 0:
        v = 0
    return min(v, 96)


def norm_min_adx(raw: Any) -> Optional[float]:
    """✅ QGATE3 — تطبيع أرضية ADX14 — None = الشرط معطل (لا افتراض صامت).

    يقبل أي عدد ≥ 0. القيم غير الصالحة ⇒ تحذير + None (الشرط يُعطل —
    عمداً لا قيمة افتراضية: البوابة المركبة انتقائية بكل بارامتراتها).
    """
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        logger.warning("QGATE3: min_adx_5m غير صالحة (%r) — عُطّل شرط ADX", raw)
        return None
    return v if v >= 0.0 else 0.0


def norm_min_di_spread(raw: Any) -> Optional[float]:
    """✅ QGATE3 — تطبيع أرضية (+DI − −DI) — None = الشرط معطل.

    يقبل أي عدد (السالب يعني السماح بهيمنة بائعة صافية). غير الصالح
    ⇒ تحذير + None (نفس عقد min_adx_5m).
    """
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        logger.warning("QGATE3: min_di_spread_5m غير صالحة (%r) — عُطّل شرط DI", raw)
        return None
    return v


def _rma_wilder(x: np.ndarray, n: int) -> np.ndarray:
    """تنعيم وايلدر (RMA) — نفس بذرة/صيغة المحاكاة المحلية المرجعية:
    out[0] = x[0] · out[i] = (out[i-1]*(n-1) + x[i]) / n."""
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, int(x.size)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def _adx_di_5m(h: np.ndarray, l: np.ndarray, c: np.ndarray,
               n: int = 14) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ADX14/+DI/−DI على شموع LTF (وايلدر — مطابق حرفياً للمرجع المحلي).

    يرجع (adx, pdi, mdi) بأطوال المصفوفات المدخلة."""
    M = int(c.size)
    adx = np.full(M, np.nan); pdi = np.full(M, np.nan); mdi = np.full(M, np.nan)
    if M < 2:
        return adx, pdi, mdi
    pc = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    up = np.concatenate(([0.0], np.diff(h)))
    dn = -np.concatenate(([0.0], np.diff(l)))
    plus_dm = np.where((up > dn) & (up > 0.0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0.0), dn, 0.0)
    atr_ = _rma_wilder(tr, n)
    pdm_ = _rma_wilder(plus_dm, n)
    mdm_ = _rma_wilder(minus_dm, n)
    safe_atr = np.maximum(atr_, 1e-12)
    pdi = 100.0 * pdm_ / safe_atr
    mdi = 100.0 * mdm_ / safe_atr
    dx = 100.0 * np.abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12)
    adx = _rma_wilder(dx, n)
    return adx, pdi, mdi


def norm_quality_lengths(raw: Any) -> Tuple[int, ...]:
    """تطبيع أطوال EMA للجودة — افتراضي (5, 8, 13, 21).

    يقبل قائمة/مجموعة أعداد ≥ قيمتين (الأسرع والأبطأ يُشتقان منها)،
    تُرتب تصاعدياً وتُزال تكراراتها. القيم غير الصالحة ⇒ افتراضي + تحذير.
    """
    if raw is None:
        return DEFAULT_QUALITY_LENGTHS
    try:
        if isinstance(raw, str):
            raw = [x.strip() for x in raw.split(",") if x.strip()]
        vals: List[int] = []
        for v in raw:
            iv = int(float(v))
            if iv >= 1:
                vals.append(iv)
        vals = sorted(set(vals))
        if len(vals) >= 2:
            return tuple(vals)
    except (TypeError, ValueError):
        pass
    logger.warning(
        "QGATE1: quality_lengths غير صالحة (%r) — استُخدم الافتراضي %s",
        raw, list(DEFAULT_QUALITY_LENGTHS))
    return DEFAULT_QUALITY_LENGTHS


def compute_quality_gate(
    candles: Any,
    resolution: Any,
    lengths: Any = None,
    fresh_wave_max_bars: Any = None,
    gate: Any = None,
    min_wave_gain_pct: Any = None,
    min_adx_5m: Any = None,
    min_di_spread_5m: Any = None,
    min_green_streak_5m: Any = None,
) -> Optional[Dict[str, Any]]:
    """حساب بوابة جودة الموجة (فتوة الموجة أو زخمها) وإسقاطها سببياً على شموع القاعدة.

    الوضعان:
      gate="fresh_wave" (الافتراضي — QGATE1 بت-بت):
        quality_ok = (موجة قائمة) ∧ (عمر التقاطع ≤ fresh_wave_max_bars)
      gate="wave_gain" (QGATE2 — زخم الموجة الأدنى):
        quality_ok = (موجة قائمة) ∧ (ربح الموجة منذ شمعة التقاطع
                     ≥ min_wave_gain_pct%) — لا حد للعمر إطلاقاً

    يرجع قاموساً بأطوال شموع القاعدة:
      quality_ok : علم البوابة (1.0 = مرور · 0.0 = صد)
      wave_age   : عمر آخر تقاطع صاعد بعدد شموع LTF (-1 = لا موجة قائمة)
      wave_gain  : ربح الموجة % منذ شمعة التقاطع (None = لا موجة/تعذّر القياس)
                   [مفتاح إخراجي في وضع wave_gain فقط — حفاظاً على تطابق
                   مخرجات fresh_wave بت-بت مع QGATE1 المنشور]
      stack_ok   : رصة EMA كاملة مرتبة تحت السعر على LTF (شفافية)
      ema_lines  : {length: قيم EMA المسقطة على شموع القاعدة} للرسم/الشفافية
      meta       : {gate, resolution, lengths, fast, slow, fresh_wave_max_bars,
                    min_wave_gain_pct (wave_gain فقط), ltf_bars, ltf_step_ms,
                    base_step_ms, counts, rule}

    يرجع None عند: فريم غير مفهوم، أو ليس أدق من فريم الشارت (QGATE1
    لفريم أدق حقيقي فقط)، أو غياب سياق البيانات الأدق، أو فشل دفاعي —
    المستدعي يعطّل البوابة شفافيةً (السلوك التاريخي يسود — لا كسر أبداً).
    """
    # 1) تطبيع الفريم والأطوال والحد
    if resolution is None:
        resolution = DEFAULT_QUALITY_RESOLUTION
    res_str = str(resolution).strip()
    try:
        res_info = _parse_resolution(res_str)
    except Exception:
        logger.exception("QGATE1: فريم غير مفهوم '%s' — تعطيل بوابة الجودة", res_str)
        return None
    lens = norm_quality_lengths(lengths)
    try:
        max_bars = int(fresh_wave_max_bars)
    except (TypeError, ValueError):
        max_bars = DEFAULT_FRESH_WAVE_MAX_BARS
    if max_bars < 1:
        max_bars = 1
    fast, slow = int(lens[0]), int(lens[-1])

    # ✅ QGATE2/QGATE3 — وضع البوابة (fresh_wave افتراضياً بت-بت · wave_gain
    # للزخم · wave_quality للمركبة الانتقائية)
    gate_s = str(gate).strip().lower() if gate is not None else "fresh_wave"
    if gate_s not in ("fresh_wave", "wave_gain", "wave_quality"):
        raise ValueError(
            f"وضع بوابة جودة غير معروف داخل الحساب: '{gate}' — "
            "المسموح: fresh_wave | wave_gain | wave_quality")
    min_gain = norm_min_wave_gain(min_wave_gain_pct) if gate_s == "wave_gain" else None
    # ✅ QGATE3 — بارامترات الوضع المركب (كل غائب = شرطه معطل عمداً)
    if gate_s == "wave_quality":
        # سقف العمر: فقط إذا قُدّم صراحةً (لا افتراضي 30!)
        qw_max_bars: Optional[int] = None
        if fresh_wave_max_bars is not None:
            try:
                qw_max_bars = int(fresh_wave_max_bars)
                if qw_max_bars < 1:
                    qw_max_bars = 1
            except (TypeError, ValueError):
                logger.warning("QGATE3: fresh_wave_max_bars غير صالحة (%r) — "
                               "عُطّل شرط العمر", fresh_wave_max_bars)
                qw_max_bars = None
        # أرضية الزخم: فقط إذا قُدّمت صراحةً (لا افتراضي 0.9!)
        qw_min_gain: Optional[float] = None
        if min_wave_gain_pct is not None:
            qw_min_gain = norm_min_wave_gain(min_wave_gain_pct)
        qw_min_adx = norm_min_adx(min_adx_5m)
        qw_min_di = norm_min_di_spread(min_di_spread_5m)
        qw_min_gs = norm_min_green_streak(min_green_streak_5m)

    # 2) شموع القاعدة (للإسقاط السببي) + خطوة فريم الشارت
    try:
        t, _o, _h, _l, _c = _norm_candles_arrays(candles)
    except Exception:
        logger.exception("QGATE1: فشل تطبيع شموع القاعدة — تعطيل بوابة الجودة")
        return None
    N = int(t.size)
    if N == 0:
        return None
    if N > 1:
        diffs = np.diff(t)
        pos = diffs[diffs > 0]
        base_step = int(pos.min()) if pos.size else 60_000
    else:
        base_step = 60_000

    # 3) QGATE1 لفريم أدق حقيقي فقط (نفس عقد ZONE-EXIT-LTF1):
    #    فريم أعلى/مساوٍ لا معنى له هنا (الموجة تُقاس على شموع أدق من
    #    فريم القرار) — تعطيل صريح لا تقييد صامت.
    htf_step = res_info.get("step_ms")
    if res_info.get("kind") != "fixed" or htf_step is None or htf_step >= base_step:
        logger.warning(
            "QGATE1: فريم الجودة '%s' ليس أدق من فريم الشارت (%d ms) — "
            "بوابة الجودة لفريم أدق حقيقي فقط (افتراضي 5m مع شارت 15m) — "
            "عُطّلت شفافيةً", res_str, base_step)
        return None

    ltf_ctx = _ltf_context_for(res_info.get("label") or res_str)
    if ltf_ctx is None:
        logger.warning(
            "QGATE1: لا سياق بيانات لفريم الجودة الأدق '%s' (يجب أن يجلبه "
            "محرك الباك-تست من طبقة البيانات) — عُطّلت بوابة الجودة شفافيةً",
            res_str)
        return None

    try:
        lt, _lo, _lh, _ll, lc = _norm_candles_arrays(ltf_ctx)
    except Exception:
        logger.exception("QGATE1: فشل تطبيع شموع الفريم الأدق — تعطيل بوابة الجودة")
        return None
    M = int(lt.size)
    if M == 0:
        return None
    # خطوة الفريم الأدق الحقيقية (متينة أمام فجوات البيانات — نفس zone_exit)
    if M > 1:
        ld = np.diff(lt)
        lp = ld[ld > 0]
        ltf_step_real = int(lp.min()) if lp.size else int(htf_step)
    else:
        ltf_step_real = int(htf_step)
    starts = lt
    closes = lt + ltf_step_real  # وقت إغلاق كل شمعة أدق (معلوم عند الإغلاق)

    # 4) EMA على إغلاق LTF (ببذرة SMA بنمط TradingView — نفس نواة MTFEMA1)
    closes_f = np.asarray(lc, dtype=float)
    ema_cols: Dict[int, List[Optional[float]]] = {}
    for ln in lens:
        try:
            ema_cols[ln] = list(_ema_tv(closes_f, int(ln)))
        except Exception:
            logger.exception("QGATE1: فشل حساب EMA(%d) على الفريم الأدق — "
                             "تعطيل بوابة الجودة", int(ln))
            return None

    # 4-Q3) ✅ QGATE3 — ADX14/+DI/−DI على شموع LTF (وايلدر — مطابق
    #        للمرجع المحلي _adx_di_5m بت-بت) — يُحسب فقط في wave_quality
    adx_ltf: Optional[List[float]] = None
    di_spread_ltf: Optional[List[float]] = None
    green_streak_ltf: Optional[List[int]] = None
    if gate_s == "wave_quality":
        try:
            lh = np.asarray(_lh, dtype=float)
            ll = np.asarray(_ll, dtype=float)
            adx_a, pdi_a, mdi_a = _adx_di_5m(lh, ll, closes_f)
            adx_ltf = [float(v) if math.isfinite(v) else None for v in adx_a]
            di_spread_ltf = [float(pdi_a[i] - mdi_a[i])
                             if (math.isfinite(pdi_a[i]) and math.isfinite(mdi_a[i]))
                             else None
                             for i in range(M)]
        except Exception:
            logger.exception("QGATE3: فشل حساب ADX/DI على الفريم الأدق — "
                             "عُطّلا شفافيةً (الشروط الأخرى تبقى)")
            adx_ltf = None
            di_spread_ltf = None
        # ✅ QGATE3 — سلسلة الإغلاقات الصاعدة المتتالية (DP بمرور واحد —
        # نفس تعريف المرجع المحلي: طول أطول سلسلة صاعدة تنتهي عند الشمعة،
        # سقف 96) — إشارة «اشتعال الزخم» لحظة الدخول
        try:
            gs_arr = np.zeros(M, dtype=int)
            for jj in range(1, M):
                if closes_f[jj] > closes_f[jj - 1]:
                    prev = int(gs_arr[jj - 1])
                    gs_arr[jj] = prev + 1 if prev < 96 else 96
                else:
                    gs_arr[jj] = 0
            green_streak_ltf = [int(v) for v in gs_arr]
        except Exception:
            logger.exception("QGATE3: فشل حساب سلسلة الخضرة — عُطّل شرطها")
            green_streak_ltf = None

    # 5) عمر آخر تقاطع صاعد (الأسرع فوق الأبطأ) عند كل شمعة LTF — سببي:
    #    ننزل للخلف حتى لحظة التقاطع. لا موجة (الأسرع تحت الأبطأ) ⇒ -1.
    #    تقاطع أقدم من بداية السلسلة ⇒ عمره يحسب من أول شمعة (كبير ⇒ يُصد).
    fast_col = ema_cols[fast]
    slow_col = ema_cols[slow]
    wave_age_ltf: List[float] = [-1.0] * M
    wave_gain_ltf: List[Optional[float]] = [None] * M
    stack_ok_ltf: List[float] = [0.0] * M
    for j in range(M):
        fv, sv = fast_col[j], slow_col[j]
        if fv is None or sv is None or not (math.isfinite(fv) and math.isfinite(sv)):
            continue
        if fv > sv:
            # الموجة قائمة — عمرها = الشموع منذ آخر انتقال صاعد
            age = 0
            found = False
            for k in range(j, 0, -1):
                fk, sk = fast_col[k], slow_col[k]
                fpk, spk = fast_col[k - 1], slow_col[k - 1]
                if (fk is None or sk is None or fpk is None or spk is None
                        or not (math.isfinite(fk) and math.isfinite(sk)
                                and math.isfinite(fpk) and math.isfinite(spk))):
                    break
                if not (fk > sk):
                    break  # الموجة انقطعت قبل وصولنا للتقاطع — لا يحدث مع fv>sv عند j
                if not (fpk > spk):
                    age = j - k  # التقاطع وقع عند الشمعة k (عمرها 0 لحظتها)
                    found = True
                    break
            if not found:
                age = j + 1  # السلسلة كلها فوق — عمر ≥ كامل النافذة حتى j
            wave_age_ltf[j] = float(age)
            # ✅ QGATE2 — ربح الموجة منذ شمعة التقاطع (نسبة مئوية · None عند
            # تعذّر القياس = التقاطع قبل بداية السلسلة ⇒ يُصد البوابة):
            kc = j - int(age)
            if kc >= 0 and closes_f[kc] > 0:
                wave_gain_ltf[j] = (closes_f[j] / closes_f[kc] - 1.0) * 100.0
            # رصة كاملة تحت السعر (شفافية — ليست شرط البوابة)
            cj = closes_f[j]
            vals = [ema_cols[ln][j] for ln in lens]
            if all(v is not None and math.isfinite(v) for v in vals):
                ok = cj > vals[0]
                for a, b in zip(vals, vals[1:]):
                    ok = ok and (a > b)
                stack_ok_ltf[j] = 1.0 if ok else 0.0

    # 6) البوابة على شموع LTF — حسب الوضع:
    #    fresh_wave : موجة قائمة ∧ عمر ≤ الحد (QGATE1 حرفياً بت-بت)
    #    wave_gain  : موجة قائمة ∧ ربح الموجة ≥ الحد الأدنى (QGATE2 — بلا حد للعمر)
    #    wave_quality: موجة قائمة ∧ كل الشرط المقدمة فقط (QGATE3 — AND انتقائية)
    if gate_s == "wave_gain":
        q_ok_ltf: List[float] = [
            (1.0 if (wave_age_ltf[j] >= 0
                     and wave_gain_ltf[j] is not None
                     and wave_gain_ltf[j] >= min_gain) else 0.0)
            for j in range(M)
        ]
    elif gate_s == "wave_quality":
        q_ok_ltf = []
        for j in range(M):
            ok = wave_age_ltf[j] >= 0.0
            if ok and qw_max_bars is not None:
                ok = wave_age_ltf[j] <= qw_max_bars
            if ok and qw_min_gain is not None:
                wg_j = wave_gain_ltf[j]
                ok = wg_j is not None and wg_j >= qw_min_gain
            if ok and qw_min_adx is not None:
                ax_j = adx_ltf[j] if adx_ltf is not None else None
                ok = ax_j is not None and ax_j >= qw_min_adx
            if ok and qw_min_di is not None:
                di_j = di_spread_ltf[j] if di_spread_ltf is not None else None
                ok = di_j is not None and di_j >= qw_min_di
            if ok and qw_min_gs is not None:
                gs_j = green_streak_ltf[j] if green_streak_ltf is not None else None
                ok = gs_j is not None and gs_j >= qw_min_gs
            q_ok_ltf.append(1.0 if ok else 0.0)
    else:
        q_ok_ltf = [
            (1.0 if (wave_age_ltf[j] >= 0 and wave_age_ltf[j] <= max_bars) else 0.0)
            for j in range(M)
        ]

    # 7) الإسقاط السببي على شموع القاعدة (نفس محاذاة zone_exit/MTFEMA1
    #    بت-بت): لكل شمعة قاعدة، آخر شمعة LTF مغلقة عند لحظة ≤ إغلاقها.
    cutoff = t + base_step
    jlast = np.searchsorted(closes, cutoff, side="right") - 1
    q_ok_base: List[float] = [0.0] * N
    wave_age_base: List[float] = [-1.0] * N
    wave_gain_base: List[Optional[float]] = [None] * N
    stack_ok_base: List[float] = [0.0] * N
    ema_lines: Dict[int, List[Optional[float]]] = {int(ln): [None] * N for ln in lens}
    adx_base: List[Optional[float]] = [None] * N
    di_spread_base: List[Optional[float]] = [None] * N
    green_streak_base: List[Optional[int]] = [None] * N
    for i in range(N):
        jj = int(jlast[i])
        if jj >= 0:
            q_ok_base[i] = q_ok_ltf[jj]
            wave_age_base[i] = wave_age_ltf[jj]
            wave_gain_base[i] = wave_gain_ltf[jj]
            stack_ok_base[i] = stack_ok_ltf[jj]
            for ln in lens:
                ema_lines[int(ln)][i] = ema_cols[ln][jj]
            if adx_ltf is not None:
                adx_base[i] = adx_ltf[jj]
            if di_spread_ltf is not None:
                di_spread_base[i] = di_spread_ltf[jj]
            if green_streak_ltf is not None:
                green_streak_base[i] = green_streak_ltf[jj]

    n_fresh = int(sum(1 for v in q_ok_base if v > 0.5))
    meta: Dict[str, Any] = {
        "spec": QUALITY_GATE_SPEC,
        "gate": gate_s,
        "resolution": res_info.get("label") or res_str,
        "lengths": [int(x) for x in lens],
        "fast": fast,
        "slow": slow,
        "fresh_wave_max_bars": int(max_bars),
        "ltf_bars": M,
        "ltf_step_ms": int(ltf_step_real),
        "base_step_ms": int(base_step),
        "counts": {
            "base_bars": N,
            "fresh_bars": n_fresh,
            "stale_bars": N - n_fresh,
        },
        "rule": (
            "بوابة جودة الموجة: عمر آخر تقاطع صاعد EMA"
            f"({fast}) فوق EMA({slow}) على شموع {res_info.get('label') or res_str} "
            f"الحقيقية ≤ {int(max_bars)} شمعة ({int(max_bars) * ltf_step_real / 60000:.1f} "
            "دقيقة) ⇒ موجة فتية (بداية اندفاع) — والدخول متأخر (نهاية موجة "
            "هرمت) يُصد. الإسقاط سببي بالكامل: آخر شمعة أدق مغلقة عند أو "
            "قبل إغلاق شمعة القرار (الشريط النامي لا يُرى)."
        ),
    }
    if gate_s == "wave_gain":
        meta["min_wave_gain_pct"] = float(min_gain)
        meta["rule"] = (
            "بوابة زخم الموجة (QGATE2): موجة صاعدة قائمة على شموع "
            f"{res_info.get('label') or res_str} (EMA{fast} فوق EMA{slow}) "
            f"وربحها منذ شمعة التقاطع ≥ {min_gain:.2f}% ⇒ اندفاع حقيقي — "
            "والدخول بموجة بلا زخم (أو بلا موجة أو زخم غير قابل للقياس) يُصد. "
            "لا حد لعمر الموجة إطلاقاً (عكس fresh_wave — للرموز الاتجاهية "
            "المستمرة). الإسقاط سببي بالكامل: آخر شمعة أدق مغلقة عند أو قبل "
            "إغلاق شمعة القرار (الشريط النامي لا يُرى)."
        )
    if gate_s == "wave_quality":
        conds: List[str] = []
        if qw_max_bars is not None:
            conds.append(f"عمر الموجة ≤ {qw_max_bars} شمعة")
        if qw_min_gain is not None:
            conds.append(f"زخم الموجة ≥ {qw_min_gain:.2f}%")
        if qw_min_adx is not None:
            conds.append(f"ADX14 ≥ {qw_min_adx:.1f}")
        if qw_min_di is not None:
            conds.append(f"(+DI−−DI) ≥ {qw_min_di:.1f}")
        if qw_min_gs is not None:
            conds.append(f"شموع صاعدة متتالية ≥ {qw_min_gs}")
        conds_txt = " ∧ ".join(conds) if conds else "لا شروط إضافية (موجة قائمة فقط)"
        meta["wave_quality"] = {
            "fresh_wave_max_bars": (int(qw_max_bars) if qw_max_bars is not None else None),
            "min_wave_gain_pct": (float(qw_min_gain) if qw_min_gain is not None else None),
            "min_adx_5m": (float(qw_min_adx) if qw_min_adx is not None else None),
            "min_di_spread_5m": (float(qw_min_di) if qw_min_di is not None else None),
            "min_green_streak_5m": (int(qw_min_gs) if qw_min_gs is not None else None),
        }
        # الصدق في الصدى: سقف العمر لا يُصدى بالافتراضي إن لم يُقدَّم
        meta["fresh_wave_max_bars"] = (
            int(qw_max_bars) if qw_max_bars is not None else None)
        meta["rule"] = (
            "بوابة الجودة المركبة (QGATE3): موجة صاعدة قائمة على شموع "
            f"{res_info.get('label') or res_str} (EMA{fast} فوق EMA{slow}) "
            f"∧ [{conds_txt}] — كل بارامتر غائب ⇒ شرطه معطل (انتقائية "
            "كاملة). الدخول بموجة هرمة أو بلا زخم أو بترند ضعيف يُصد. "
            "الإسقاط سببي بالكامل: آخر شمعة أدق مغلقة عند أو قبل إغلاق "
            "شمعة القرار (الشريط النامي لا يُرى)."
        )
    out: Dict[str, Any] = {
        "quality_ok": q_ok_base,
        "wave_age": wave_age_base,
        "stack_ok": stack_ok_base,
        "ema_lines": ema_lines,
        "meta": meta,
    }
    # ✅ QGATE2 — ربح الموجة في وضع wave_gain فقط (لا مفاتيح جديدة في
    # fresh_wave — تطابق مخرجات QGATE1 المنشور بت-بت)
    if gate_s == "wave_gain":
        out["wave_gain"] = wave_gain_base
    # ✅ QGATE3 — مفاتيح الوضع المركب فقط: زخم الموجة + ADX + هيمنة DI
    if gate_s == "wave_quality":
        out["wave_gain"] = wave_gain_base
        out["adx"] = adx_base
        out["di_spread"] = di_spread_base
        out["green_streak"] = green_streak_base
    return out
