# =============================================================================
# ✅ ZONE-EXIT-TF1 — فريم هيكل الخروج (CHoCH على أي فريم نريده)
# =============================================================================
# مواصفة صاحب القرار: «اتاحة تعديل هيكل الخروج ليتم حسابه على أي فريم نريده —
# هذا بخصوص الـ CHoCH. هو يحسب الدخول والمنطقة المسموحة على نفس الفريم الذي
# يعمل عليه حالياً بدون كسر؛ فقط نريد حساب الخروج ليُحتسب على الفريم الذي
# نريده».
#
# الخروج المقصود = حدث إغلاق المنطقة الكمومية zone_exit (LL+LH — انعكاس
# بنية السوق «Change of Character») — الباب الوحيد للخروج في استراتيجية
# الجبّارة ALMIGHTY. حالياً يُحسب على فريم الشارت نفسه (15m) مع الدخول
# والمنطقة المسموحة. هذه الوحدة تجعله قابلاً للحساب على أي فريم أعلى
# (60/240/1D/1W/1M...) مع بقاء الدخول والمنطقة المسموحة حيث هما بلا أي كسر.
#
# البنية (نفس أنماط MTFEMA1 المثبتة — بلا أي استشراف):
#   1) تُبنى شموع HTF من شموع القاعدة (_build_htf_bars — نفس النواة التي
#      تحسب رصة EMA على فريم الساعة).
#   2) يُحسب محرك الزقزاق الترندي zigzag_fib_e2e_trendy على شموع HTF بنفس
#      معاملات الزقزاق (length/mode/depth/...) → محاور مؤكدة (pivots) على
#      مستوى HTF.
#   3) تُشغَّل آلة المنطقة الكمومية نفسها حرفياً (مقارنة المحاور: قمة/قمة
#      سابقة وقاع/قاع سابقة → HH/HL/LH/LL → HH+HL يفتح · LL+LH يغلق) على
#      محاور HTF → أحداث enter/exit على مستوى HTF.
#   4) الإسقاط السببي على شموع القاعدة: حدث HTF يُعلَم فقط عند إغلاق شمعة
#      HTF التي أكدته (closes[j]) — أول شمعة قاعدة إغلاقها ≥ ذلك الحدث
#      تحمل العلم (مرة واحدة — حدث وليس حالة). حالة المنطقة HTF تُسقط
#      استمرائياً للشفافية والرسم.
#
# العقد (أعمدة جديدة — لا تداخل مع أي عقد قائم):
#   zzfetqe_zone_exit         : حدث الخروج (LL+LH) محسوباً على فريم HTF
#                                المطلوب ومسقوطاً سببياً — هذا هو الباب الذي
#                                تقرأه قاعدة الخروج (يحل محل النسخة الأساس).
#   zzfetqe_zone_exit_base    : النسخة الأصلية على فريم الشارت (شفافية/A-B).
#   zzfetqe_zone_exit_htf_enter: أحداث فتح منطقة HTF مسقطة (شفافية/رسم).
#   zzfetqe_zone_exit_htf_on  : حالة منطقة HTF مسقطة استمرائياً (رسم).
#   (نفس الأسماء ببادئة zzfetq_ لمحرك الكمومية غير الأسية.)
#
# التعطيل الآمن: zone_exit_resolution فارغة/«none»/«base»/«chart» = السلوك
# التاريخي بت-بت (لا أي تغيير في أي عمود). فريم أعلى يُبنى من شموع الشارت
# (نفس نمط رصة EMA). ✅ ZONE-EXIT-LTF1: فريم أدق من الشارت («5m» والشارت
# 15m) يستخدم شموع الفريم الأدق الحقيقية من السياق الذي يُسجّله محرك
# الباك-تست من طبقة البيانات (set_zone_exit_ltf_context) — غياب السياق
# ⇒ التقييد الدفاعي إلى فريم الشارت مع تحذير (نفس نمط MTFEMA1).
# =============================================================================

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# نواة MTF (بناء شموع HTF + تحليل الفريم — نفس نواة رصة EMA المثبتة)
from app.services.indicators.overlays_mtf_ema import (
    _build_htf_bars,
    _norm_candles_arrays,
    _parse_resolution,
)
# المحرك الترندي (مصدر المحاور المؤكدة — نفس المحرك الذي تستخدمه الكمومية)
from app.services.indicators.overlays_zlf_e2e_trendy import zigzag_fib_e2e_trendy
from app.services.indicators.zigzag_fib_core import clean_float

logger = logging.getLogger(__name__)

__all__ = [
    "norm_zone_exit_resolution",
    "compute_zone_exit_mtf",
    "ZONE_EXIT_TF_SPEC",
    "set_zone_exit_ltf_context",
    "clear_zone_exit_ltf_context",
    # ✅ SPLIT-ZZ1 — انعكاس هيكل الزقزاق على فريم الشارت نفسه (نفس الآلة)
    "compute_zone_exit_same",
    "SPLIT_ZZ_SPEC",
    # ✅ ZZ5-PEAK-EXIT1 — قاطع القمة على فريم مستقل (إغلاق شمعة تحت قمة
    # آخر زقزاق ⇒ خروج وبيع) — طلب صاحب القرار.
    "compute_peak_break_exit",
    "PEAK_BREAK_SPEC",
    # ✅ ZZ5-PREPEAK-EXIT1 — قاطع القمة قبل الأخيرة (إغلاق شمعة تحت قمة
    # زقزاق قبل الأخير ⇒ خروج وبيع) — طلب صاحب القرار (جولة FIX11).
    "PEAK_PREV_BREAK_SPEC",
]

ZONE_EXIT_TF_SPEC = "ZONE-EXIT-TF1-choch-exit-timeframe"
SPLIT_ZZ_SPEC = "SPLIT-ZZ1-structure-split-exit"
# ✅ ZZ5-PEAK-EXIT1 — قاطع القمة: إغلاق شمعة الفريم المستقل تحت قمة آخر
# زقزاق (فريم مستقل + طول مستقل) ⇒ علم حدث مسقوط سببياً على شموع الشارت.
PEAK_BREAK_SPEC = "ZZ5-PEAK-EXIT1-ltf-peak-break"
# ✅ ZZ5-PREPEAK-EXIT1 — قاطع القمة قبل الأخيرة: إغلاق شمعة الفريم المستقل
# تحت قيمة قمة زقزاق قبل الأخير (use_prev=true) ⇒ علم حدث مسقوط سببياً
# على شموع الشارت — جولة FIX11 (طلب صاحب القرار: «زقزاق قبل الاخير
# وليس الاخير»).
PEAK_PREV_BREAK_SPEC = "ZZ5-PREPEAK-EXIT1-ltf-prepeak-break"

# ✅ ZONE-EXIT-LTF1 — سياق بيانات الفريم الأدق الحقيقية (طلب صاحب القرار:
# «نجرب نفعل الخروج ع فريم 5 دقائق» — الشارت 15m). فريم أدق لا يمكن
# اشتقاقه من شموع الشارت؛ يجلبه محرك الباك-تست من طبقة البيانات ويسجّله
# هنا قبل حساب المؤشرات ثم يمسحه بعده (try/finally). غياب السياق ⇒
# التقييد الدفاعي التاريخي (فريم الشارت) بت-بت — لا كسر أبداً في أي مسار.
_LTF_EXIT_CONTEXT: Dict[str, Any] = {}


def set_zone_exit_ltf_context(candles: Any, resolution: str) -> None:
    """تسجيل شموع فريم أدق حقيقية لهيكل الخروج (يستدعيه محرك الباك-تست).

    resolution = التسمية القانونية من _parse_resolution (مثال: «5m»).
    """
    _LTF_EXIT_CONTEXT[str(resolution)] = candles


def clear_zone_exit_ltf_context() -> None:
    """إفراغ السياق — يستدعيه محرك الباك-تست في finally دائماً."""
    _LTF_EXIT_CONTEXT.clear()


def _ltf_context_for(label: str) -> Optional[Any]:
    return _LTF_EXIT_CONTEXT.get(str(label))

# القيم المفسَّرة كـ «معطَّل» (السلوك التاريخي بت-بت على فريم الشارت)
_DISABLED_TOKENS = {"", "none", "off", "false", "0", "no", "base", "chart", "current", "same"}


def norm_zone_exit_resolution(raw: Any) -> Optional[str]:
    """تطبيع فريم هيكل الخروج — يرجع None عند التعطيل (السلوك التاريخي).

    يقبل كل صيغ فريمات Pine/الواجهة («60»/«1h»/«240»/«4h»/«1D»/«1W»/«1M»...)
    عبر _parse_resolution نفسها التي تستخدمها رصة EMA. القيم الفارغة
    والمرادفات الصريحة للتعطيل («none»/«off»/«base»/«chart»...) ترجع None.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        # قيمة منطقية ليست فريماً — التعطيل الآمن (السلوك التاريخي)
        return None
    s = str(raw).strip()
    if s.lower() in _DISABLED_TOKENS:
        return None
    return s


def _zone_machine_on_pivots(
    pivots: List[Dict[str, Any]],
    n_bars: int,
) -> Tuple[List[float], List[float], List[float], List[Dict[str, Any]]]:
    """آلة المنطقة الكمومية على محاور مؤكدة — نسخة حرفية من منطق الكمومية.

    (z_enter, z_exit, zone_on, events) بأطوال n_bars — نفس الترتيب الحرفي:
    كل محور يُعالج عند شمعة تأكيده confirmed_at_bar، والمقارنة بسابقه من
    نفس النوع، والبنية المجمعة HH+HL تفتح / LL+LH يغلق (عند شمعة المحور
    المكمِّل للزوج).
    """
    z_enter = [0.0] * n_bars
    z_exit = [0.0] * n_bars
    zone_on_series = [0.0] * n_bars
    events: List[Dict[str, Any]] = []

    last_high: Optional[float] = None
    last_low: Optional[float] = None
    prev_high: Optional[float] = None
    prev_low: Optional[float] = None
    high_state: Optional[float] = None
    low_state: Optional[float] = None
    zone_on = False

    pi = 0
    for j in range(n_bars):
        while pi < len(pivots) and int(pivots[pi]["confirmed_at_bar"]) <= j:
            p = pivots[pi]
            pi += 1
            price = clean_float(p.get("price"))
            kind = str(p.get("kind") or "")
            if price is None:
                continue
            if kind in ("top", "high"):
                prev_high = last_high
                last_high = price
                if prev_high is not None:
                    high_state = 1.0 if price > prev_high else -1.0
            else:
                prev_low = last_low
                last_low = price
                if prev_low is not None:
                    low_state = 1.0 if price > prev_low else -1.0
            # البنية المجمعة + آلة المنطقة (عند شمعة المحور نفسها — حرفي)
            both_up = high_state == 1.0 and low_state == 1.0
            both_down = high_state == -1.0 and low_state == -1.0
            if both_up and not zone_on:
                zone_on = True
                z_enter[j] = 1.0
                events.append({
                    "kind": "enter", "htf_bar": int(j),
                    "last_high": clean_float(last_high),
                    "prev_high": clean_float(prev_high),
                    "last_low": clean_float(last_low),
                    "prev_low": clean_float(prev_low),
                })
            elif both_down and zone_on:
                zone_on = False
                z_exit[j] = 1.0
                events.append({
                    "kind": "exit", "htf_bar": int(j),
                    "last_high": clean_float(last_high),
                    "prev_high": clean_float(prev_high),
                    "last_low": clean_float(last_low),
                    "prev_low": clean_float(prev_low),
                })
        zone_on_series[j] = 1.0 if zone_on else 0.0

    return z_enter, z_exit, zone_on_series, events


def _same_base_step(t: "np.ndarray") -> Optional[int]:
    """خطوة شمعة القاعدة (متينة أمام الفجوات — نفس عقد compute_zone_exit_mtf)."""
    if int(t.size) < 2:
        return None
    diffs = np.diff(t)
    pos = diffs[diffs > 0]
    return int(pos.min()) if pos.size else 60_000


def compute_zone_exit_same(
    candles: Any,
    length: int,
    reverse: bool = False,
    levels: Optional[Any] = None,
    extend_right: bool = True,
    extend_leg_to_live: bool = True,
    mode: str = "luxalgo",
    depth: int = 12,
    deviation: float = 20.0,
    backstep: int = 3,
    launch_touch_ticks: float = 1.0,
) -> Optional[Dict[str, Any]]:
    """✅ SPLIT-ZZ1 — هيكل الزقزاق (CHoCH: LL+LH) على فريم الشارت نفسه.

    نفس الآلة المزدوجة تماماً (محرك الزقزاق الترندي + آلة المنطقة الكمومية)
    تعمل مباشرة على شموع القاعدة بلا أي بناء HTF ولا إسقاط — الأحداث
    تُعلَّم عند شمعة تأكيد المحور نفسها (نفس دلالات zone_exit الأصلي في
    محرك الكمومية-EMA بعيار length المُمرَّر).

    يستخدمه محرك الباك-تست لقواعد «الخروج المقسم بانعكاس الهيكل» عند
    resolution="same"/"chart" (أو فريم مساوٍ لفريم الشارت) — قابل للتخصيص
    على أي استراتيجية (لا يقرأ أعمدة الاستراتيجية إطلاقاً).

    يرجع قاموساً بأطوال شموع القاعدة (نفس عقد compute_zone_exit_mtf):
      zone_exit / zone_enter / zone_on / events / meta — أو None عند فشل
      دفاعي (بلا شموع).
    """
    try:
        t, o, h, l, c = _norm_candles_arrays(candles)
    except Exception:
        logger.exception("SPLIT-ZZ1: فشل تطبيع الشموع لهيكل نفس الفريم")
        return None
    N = int(t.size)
    if N == 0:
        return None
    try:
        _len = int(length)
    except (TypeError, ValueError):
        _len = 100
    if _len < 2:
        _len = 2

    base_candles = [
        {
            "time": int(t[j]),
            "open": float(o[j]),
            "high": float(h[j]),
            "low": float(l[j]),
            "close": float(c[j]),
        }
        for j in range(N)
    ]
    try:
        trendy = zigzag_fib_e2e_trendy(
            base_candles,
            length=_len,
            reverse=reverse,
            levels=levels,
            extend_right=extend_right,
            extend_leg_to_live=extend_leg_to_live,
            mode=mode,
            depth=depth,
            deviation=deviation,
            backstep=backstep,
            launch_touch_ticks=launch_touch_ticks,
        )
    except Exception:
        logger.exception("SPLIT-ZZ1: فشل محرك الزقزاق على فريم الشارت")
        return None
    pivots = trendy.get("pivots") or []
    z_enter, z_exit, zone_on_series, events = _zone_machine_on_pivots(pivots, N)

    mapped_events: List[Dict[str, Any]] = []
    for j, flag in enumerate(z_exit):
        if flag:
            mapped_events.append({
                "kind": "exit", "htf_bar": int(j), "base_bar": int(j),
                "base_time": int(t[j]),
            })
    return {
        "spec": SPLIT_ZZ_SPEC,
        "zone_exit": z_exit,
        "zone_enter": z_enter,
        "zone_on": zone_on_series,
        "events": mapped_events,
        "meta": {
            "resolution": "same",
            "htf_kind": "chart",
            "length": int(_len),
            "htf_bars": N,
            "htf_step_ms": None,
            "base_step_ms": _same_base_step(t),
            "resolution_clamped_to_chart_tf": False,
            "ltf_real_context": False,
            "counts": {
                "htf_zone_enters": int(sum(z_enter)),
                "htf_zone_exits": int(sum(z_exit)),
                "mapped_enters": int(sum(z_enter)),
                "mapped_exits": int(sum(z_exit)),
            },
            "rule": (
                "انعكاس هيكل الزقزاق (LL+LH) محسوب على شموع فريم الشارت نفسها "
                f"(زقزاق length={int(_len)}) — الحدث يُعلَم عند شمعة تأكيد المحور "
                "المكمِّل للزوج (بلا أي استشراف)."
            ),
        },
    }


def compute_zone_exit_mtf(
    candles: Any,
    resolution: Any,
    length: int,
    reverse: bool = False,
    levels: Optional[Any] = None,
    extend_right: bool = True,
    extend_leg_to_live: bool = True,
    mode: str = "luxalgo",
    depth: int = 12,
    deviation: float = 20.0,
    backstep: int = 3,
    launch_touch_ticks: float = 1.0,
) -> Optional[Dict[str, Any]]:
    """هيكل الخروج (CHoCH: LL+LH) محسوباً على فريم مستقل ومسقوطاً سببياً.

    يرجع قاموساً بأطوال شموع القاعدة:
      zone_exit  : أعلام حدث الخروج HTF على شموع القاعدة (الباب الجديد)
      zone_enter : أعلام حدث فتح منطقة HTF (شفافية)
      zone_on    : حالة منطقة HTF مسقطة استمرائياً (رسم)
      events     : أحداث HTF مع مواقعها (htf_bar/base_bar/الأزمنة)
      meta       : {resolution, length, htf_bars, htf_step_ms, base_step_ms,
                    clamped, counts...}

    يرجع None عند: التعطيل (resolution معطلة) أو بلا شموع أو فشل دفاعي
    (السلوك التاريخي يسود — لا كسر أبداً).
    """
    res_raw = norm_zone_exit_resolution(resolution)
    if res_raw is None:
        return None

    try:
        t, o, h, l, c = _norm_candles_arrays(candles)
    except Exception:
        logger.exception("ZONE-EXIT-TF: فشل تطبيع الشموع — تعطيل هيكل الخروج المTF")
        return None
    N = int(t.size)
    if N == 0:
        return None

    # خطوة شمعة القاعدة (نفس عقد MTFEMA1 — متين أمام فجوات البيانات)
    if N > 1:
        diffs = np.diff(t)
        pos = diffs[diffs > 0]
        base_step = int(pos.min()) if pos.size else 60_000
    else:
        base_step = 60_000

    res_info = _parse_resolution(res_raw)

    # HTF لا يمكن أن يكون أدنى من فريم الشارت — تقييد دفاعي (متسق رياضياً:
    # يصبح الحساب على فريم الشارت نفسه) مع تحذير في meta — نفس نمط MTFEMA1.
    # ✅ ZONE-EXIT-LTF1 — استثناء الفريم الأدق: عند طلب فريم أدق من فريم
    # الشارت («5m» والشارت 15m) تُستخدم شموع الفريم الأدق الحقيقية من
    # السياق (جلبها محرك الباك-تست من طبقة البيانات). غياب السياق ⇒
    # التقييد التاريخي بت-بت (لا أي سلوك جديد في أي مسار آخر).
    htf_step = res_info.get("step_ms")
    clamped = False
    ltf_ctx: Optional[Any] = None
    if res_info["kind"] == "fixed" and htf_step is not None and htf_step < base_step:
        ltf_ctx = _ltf_context_for(res_info["label"])
        if ltf_ctx is None:
            logger.warning(
                "ZONE-EXIT-TF: resolution '%s' (%d ms) أدنى من فريم الشارت (%d ms) "
                "ولا سياق بيانات أدق مسجل (ZONE-EXIT-LTF1) — استُخدم فريم الشارت نفسه",
                res_info["label"], htf_step, base_step)
            htf_step = base_step
            res_info = dict(res_info, step_ms=base_step)
            clamped = True

    # 1) شموع الفريم المستقل:
    #    أ) HTF (أعلى من الشارت) تُبنى من شموع القاعدة (نفس نواة رصة EMA —
    #       بلا تلفيق) — كما كان بت-بت.
    #    ب) ✅ ZONE-EXIT-LTF1: فريم أدق من الشارت — شموع الفريم الأدق
    #       الحقيقية من السياق مباشرة (زقزاق أدق بأمانة كاملة — لا تلفيق).
    if ltf_ctx is not None:
        try:
            lt, lo, lh, llo, lc = _norm_candles_arrays(ltf_ctx)
        except Exception:
            logger.exception("ZONE-EXIT-LTF: فشل تطبيع شموع الفريم الأدق — "
                             "تعطيل هيكل الخروج (السلوك التاريخي)")
            return None
        M = int(lt.size)
        if M == 0:
            return None
        if M > 1:
            ld = np.diff(lt)
            lp = ld[ld > 0]
            ltf_step_real = int(lp.min()) if lp.size else int(htf_step)
        else:
            ltf_step_real = int(htf_step)
        starts = lt
        # وقت إغلاق كل شمعة أدق = بدايتها + خطوتها الاسمية (معلوم عند الإغلاق)
        closes = lt + ltf_step_real
        b_o, b_h, b_l, b_c = lo, lh, llo, lc
    else:
        try:
            starts, closes, b_o, b_h, b_l, b_c = _build_htf_bars(t, o, h, l, c, res_info)
        except Exception:
            logger.exception("ZONE-EXIT-TF: فشل بناء شموع HTF — تعطيل هيكل الخروج")
            return None
        M = int(starts.size)
        if M == 0:
            return None

    # 2) محرك الزقزاق الترندي على شموع HTF — بنفس معاملات الزقزاق
    #    (المحاور فقط هي المطلوبة — البوابات لا تمس المحاور).
    htf_candles = [
        {
            "time": int(starts[j]),
            "open": float(b_o[j]),
            "high": float(b_h[j]),
            "low": float(b_l[j]),
            "close": float(b_c[j]),
        }
        for j in range(M)
    ]
    try:
        trendy = zigzag_fib_e2e_trendy(
            htf_candles,
            length=length,
            reverse=reverse,
            levels=levels,
            extend_right=extend_right,
            extend_leg_to_live=extend_leg_to_live,
            mode=mode,
            depth=depth,
            deviation=deviation,
            backstep=backstep,
            launch_touch_ticks=launch_touch_ticks,
        )
    except Exception:
        logger.exception("ZONE-EXIT-TF: فشل محرك الزقزاق على HTF — تعطيل هيكل الخروج")
        return None
    pivots = trendy.get("pivots") or []

    # 3) آلة المنطقة على محاور HTF (نسخة حرفية من منطق الكمومية)
    z_enter_htf, z_exit_htf, zone_on_htf, events = _zone_machine_on_pivots(pivots, M)

    # 4) الإسقاط السببي على شموع القاعدة:
    #    حدث HTF عند الشمعة j يُعلَم عند إغلاقها closes[j]؛ أول شمعة قاعدة
    #    إغلاقها ≥ closes[j] (t[i] + base_step ≥ closes[j]) تحمل العلم مرة
    #    واحدة. الشريط النامي لا يُرى إطلاقاً (نفس عقد MTFEMA1).
    z_exit_base = [0.0] * N
    z_enter_base = [0.0] * N
    mapped_events: List[Dict[str, Any]] = []
    for j in range(M):
        if z_exit_htf[j] or z_enter_htf[j]:
            # أول i بحيث t[i] >= closes[j] - base_step
            i0 = int(np.searchsorted(t, closes[j] - base_step, side="left"))
            if i0 >= N:
                # الشمعة HTF لم تُغلق بعد ضمن نافذة البيانات (الشريط النامي
                # الأخير) — الحدث لم يقع بعد: لا يُرى. (سببية كاملة.)
                continue
            kind = "exit" if z_exit_htf[j] else "enter"
            if kind == "exit":
                z_exit_base[i0] = 1.0
            else:
                z_enter_base[i0] = 1.0
            mapped_events.append({
                "kind": kind,
                "htf_bar": int(j),
                "htf_close_time": int(closes[j]),
                "base_bar": int(i0),
                "base_time": int(t[i0]),
            })

    # حالة منطقة HTF مسقطة استمرائياً: لكل شمعة قاعدة آخر شمعة HTF مغلقة
    # عند لحظة ≤ إغلاقها (نفس محاذاة رصة EMA بت-بت).
    cutoff = t + base_step
    jlast = np.searchsorted(closes, cutoff, side="right") - 1
    zone_on_base = [0.0] * N
    for i in range(N):
        jj = int(jlast[i])
        if jj >= 0:
            zone_on_base[i] = zone_on_htf[jj]

    n_exit_htf = int(sum(z_exit_htf))
    n_enter_htf = int(sum(z_enter_htf))
    meta: Dict[str, Any] = {
        "resolution": res_info["label"],
        "htf_kind": res_info["kind"],
        "length": int(length),
        "htf_bars": M,
        "htf_step_ms": int(htf_step) if htf_step is not None else None,
        "base_step_ms": int(base_step),
        "resolution_clamped_to_chart_tf": clamped,
        # ✅ ZONE-EXIT-LTF1 — توثيق وضع الفريم الأدق الحقيقي
        "ltf_real_context": bool(ltf_ctx is not None),
        "counts": {
            "htf_zone_enters": n_enter_htf,
            "htf_zone_exits": n_exit_htf,
            "mapped_enters": int(sum(z_enter_base)),
            "mapped_exits": int(sum(z_exit_base)),
        },
    }
    if ltf_ctx is not None:
        meta["rule"] = (
            "هيكل الخروج محسوب على شموع الفريم الأدق الحقيقية "
            f"({res_info['label']} · {M:,} شمعة أدق من طبقة البيانات) "
            "— زقزاق length={int(length)} على شموع أدق ومسقط سببياً: "
            "الحدث يُعلَم عند إغلاق شمعة الفريم الأدق التي أكدته. "
            "الدخول والمنطقة المسموحة على فريم الشارت بلا أي تغيير."
        )
    return {
        "spec": ZONE_EXIT_TF_SPEC,
        "zone_exit": z_exit_base,
        "zone_enter": z_enter_base,
        "zone_on": zone_on_base,
        "events": mapped_events,
        "meta": meta,
    }


# =============================================================================
# ✅ ZZ5-PEAK-EXIT1 — قاطع القمة على فريم مستقل (طلب صاحب القرار الحرفي)
# =============================================================================
# «اذا اغلقت الشمعه تحت قمه اخر زقزاق 5 دقائق (لينث 100) يتم الخروج
#  والبيع للصفقه».
#
# الفرق الجوهري عن ZONE-EXIT-TF1/LTF1: ذاك يقيس انعكاس البنية (CHoCH —
# محوران LH+LL مؤكدان معاً) وهذا يقيس كسر مستوى سعري مباشر: إغلاق شمعة
# الفريم المستقل تحت قيمة قمة آخر زقزاق المؤكدة.
#
# البنية (نفس أنماط ZONE-EXIT-LTF1 المثبتة — بلا أي استشراف):
#   1) شموع الفريم المستقل: أدق من فريم الشارت («5m» والشارت 15m) ⇒
#      شموع حقيقية من السياق الذي يسجّله محرك الباك-تست من طبقة البيانات
#      (set_zone_exit_ltf_context). أعلى من الشارت ⇒ تُبنى من شموع الشارت
#      (نفس نواة رصة EMA). غياب السياق ⇒ التقييد الدفاعي لفريم الشارت.
#   2) زقزاق ترندي بطول length على شموع الفريم المستقل ⇒ محاور مؤكدة
#      (قمة عند شمعة تأكيدها confirmed_at_bar — بلا repaint).
#   3) القيمة المرجعية لكل شمعة مستقلة: قمة آخر زقزاق المؤكدة قبلها
#      صراحةً (محور قمة أكّدته شمعة سابقة — عند شمعة التأكيد نفسها تبقى
#      القيمة القديمة: نفس دلالات عمود ind_zz_prev_pivot_historic
#      «القمة المؤكدة السابقة تبقى حتى القمة التالية» على فريم الشارت).
#   4) الحدث: شمعة الفريم المستقل تُغلق تحت قيمتها المرجعية ⇒ علم عند
#      الشمعة نفسها (شرط حالة: «أي إغلاق تحت القمة» — لا يُشترط عبور
#      حديث؛ ما دام الإغلاق تحت القمة المرجعية يتحقق الخروج).
#   5) الإسقاط السببي على شموع القاعدة: حدث الشمعة j يُعلم عند closes[j]
#      = t[j]+step ⇒ أول شمعة شارت إغلاقها ≥ closes[j] تحمل العلم مرة
#      واحدة (نفس إسقاط أحداث zone_exit بت-بت — الشريط النامي لا يُرى).
#
# العقد (أعمدة جديدة — لا تداخل مع أي عقد قائم):
#   zzfetqe_peak_break_exit : علم حدث كسر القمة مسقوطاً سببياً على شموع
#                              الشارت — الباب الذي تقرأه قاعدة الخروج
#                              (يُفعَّل من الحمولة بقاعدة signal_exit بلا
#                              only_losing_positions ⇒ تغلق كل الصفقات).
#   zzfetqe_lzz_peak        : قيمة قمة آخر زقزاق as-of إغلاق كل شمعة شارت
#                              (آخر قمة أكّدها شمعة مستقلة أُغلقت عند
#                              لحظة ≤ إغلاق شمعة الشارت) — شفافية/رسم/A-B.
#
# التعطيل الآمن: peak_exit_resolution فارغة/«none»/«base»/«chart» ⇒
# الدالة ترجع None ولا يتغير أي عمود بت-بت (السلوك التاريخي).
#
# ✅ FIX11 — ZZ5-PREPEAK-EXIT1 (المُحسَّن): نفس الآلة نفسها بمعامل
# use_prev=true يُبدّل المرجع من «قمة آخر زقزاق» إلى «قمة الزقزاق قبل
# الأخير» (طلب صاحب القرار الحرفي بعد جولة FIX10: «نقصد برسالتنا
# السابقه زقزاق قبل الاخير وليس الاخير»). المخرجات الجديدة (إضافات صرفة
# فوق عقد FIX10 — لا تداخل):
#   peak_break_prev : علم حدث كسر القمة قبل الأخيرة (المرجع prev_top —
#                       القمة الأقدم درجةً) مسقوطاً سببياً على شموع الشارت
#   lzz_prev_peak   : قيمة قمة الزقزاق قبل الأخير as-of إغلاق كل شمعة شارت
#   events_prev     : أحداث كسر القمة قبل الأخيرة بمواقعها وقيمها
#
# دلالات «قبل الأخير»: عند تأكيد قمة جديدة P تصبح القيمة المرجعية = آخر
# قمة قبلها مباشرة (سلفها في التأكيد). بلا قمتين مؤكدتين بعد ⇒ مرجع
# None ⇒ لا حدث (القاعدة بلا مستوى تقيسه بعد — أمان تام). عند use_prev=
# false (الافتراضي) تُحسب المخرجات الجديدة داخل الآلة لكن لا تُصدَّر إلى
# الإطار إلا عند طلبها — عقد FIX10 بت-بت حرفياً.
# =============================================================================

def compute_peak_break_exit(
    candles: Any,
    resolution: Any,
    length: int,
    reverse: bool = False,
    levels: Optional[Any] = None,
    extend_right: bool = True,
    extend_leg_to_live: bool = True,
    mode: str = "luxalgo",
    depth: int = 12,
    deviation: float = 20.0,
    backstep: int = 3,
    launch_touch_ticks: float = 1.0,
    use_prev: bool = False,
) -> Optional[Dict[str, Any]]:
    """✅ ZZ5-PEAK-EXIT1 — قاطع القمة: إغلاق شمعة الفريم المستقل تحت قمة
    آخر زقزاق (فريم مستقل + طول مستقل) ⇒ علم حدث مسقوط سببياً.

    ✅ FIX11 — ZZ5-PREPEAK-EXIT1: use_prev=true يُبدّل المرجع إلى قمة
    الزقزاق قبل الأخير (القمة الأقدم درجةً — سلف آخر قمة في التأكيد):
    إغلاق شمعة الفريم المستقل تحت تلك القيمة ⇒ علم حدث مسقوط سببياً.

    يرجع قاموساً بأطوال شموع القاعدة:
      peak_break      : أعلام حدث كسر القمة (آخر قمة) على شموع القاعدة
      peak_break_prev : أعلام حدث كسر القمة قبل الأخيرة (FIX11)
      lzz_peak        : قيمة القمة المرجعية as-of كل شمعة قاعدة (شفافية)
      lzz_prev_peak   : قيمة القمة قبل الأخيرة as-of كل شمعة قاعدة (FIX11)
      events / events_prev : أحداث الكسر بمواقعها (htf/base/الأزمنة/القيم)
      meta            : {resolution, length, use_prev, htf_bars, htf_step_ms,
                          base_step_ms, clamped, ltf_real_context, counts...}

    يرجع None عند: التعطيل (resolution معطلة) أو بلا شموع أو فشل دفاعي
    (السلوك التاريخي يسود — لا كسر أبداً).
    """
    res_raw = norm_zone_exit_resolution(resolution)
    if res_raw is None:
        return None

    try:
        t, o, h, l, c = _norm_candles_arrays(candles)
    except Exception:
        logger.exception("PEAK-BREAK-EXIT: فشل تطبيع الشموع — تعطيل قاطع القمة")
        return None
    N = int(t.size)
    if N == 0:
        return None

    # خطوة شمعة القاعدة (نفس عقد MTFEMA1 — متين أمام فجوات البيانات)
    if N > 1:
        diffs = np.diff(t)
        pos = diffs[diffs > 0]
        base_step = int(pos.min()) if pos.size else 60_000
    else:
        base_step = 60_000

    res_info = _parse_resolution(res_raw)

    # ✅ ZONE-EXIT-LTF1 نفسها: فريم أدق من الشارت ⇒ شموع حقيقية من السياق؛
    # غياب السياق ⇒ التقييد الدفاعي التاريخي بت-بت (فريم الشارت نفسه).
    htf_step = res_info.get("step_ms")
    clamped = False
    ltf_ctx: Optional[Any] = None
    if res_info["kind"] == "fixed" and htf_step is not None and htf_step < base_step:
        ltf_ctx = _ltf_context_for(res_info["label"])
        if ltf_ctx is None:
            logger.warning(
                "PEAK-BREAK-EXIT: resolution '%s' (%d ms) أدنى من فريم الشارت "
                "(%d ms) ولا سياق بيانات أدق مسجل (ZONE-EXIT-LTF1) — استُخدم "
                "فريم الشارت نفسه", res_info["label"], htf_step, base_step)
            htf_step = base_step
            res_info = dict(res_info, step_ms=base_step)
            clamped = True

    # 1) شموع الفريم المستقل (أدق ⇒ حقيقية من السياق · أعلى ⇒ مبنية من الشارت)
    if ltf_ctx is not None:
        try:
            lt, lo, lh, llo, lc = _norm_candles_arrays(ltf_ctx)
        except Exception:
            logger.exception("PEAK-BREAK-EXIT: فشل تطبيع شموع الفريم الأدق — "
                             "تعطيل قاطع القمة (السلوك التاريخي)")
            return None
        M = int(lt.size)
        if M == 0:
            return None
        if M > 1:
            ld = np.diff(lt)
            lp = ld[ld > 0]
            ltf_step_real = int(lp.min()) if lp.size else int(htf_step)
        else:
            ltf_step_real = int(htf_step)
        starts = lt
        # وقت إغلاق كل شمعة أدق = بدايتها + خطوتها الاسمية (معلوم عند الإغلاق)
        closes = lt + ltf_step_real
        b_o, b_h, b_l, b_c = lo, lh, llo, lc
    else:
        try:
            starts, closes, b_o, b_h, b_l, b_c = _build_htf_bars(t, o, h, l, c, res_info)
        except Exception:
            logger.exception("PEAK-BREAK-EXIT: فشل بناء شموع الفريم المستقل — "
                             "تعطيل قاطع القمة")
            return None
        M = int(starts.size)
        if M == 0:
            return None

    # 2) الزقزاق الترندي على شموع الفريم المستقل (المحاور هي المطلوبة فقط)
    htf_candles = [
        {
            "time": int(starts[j]),
            "open": float(b_o[j]),
            "high": float(b_h[j]),
            "low": float(b_l[j]),
            "close": float(b_c[j]),
        }
        for j in range(M)
    ]
    try:
        _len = int(length)
    except (TypeError, ValueError):
        _len = 100
    if _len < 2:
        _len = 2
    try:
        trendy = zigzag_fib_e2e_trendy(
            htf_candles,
            length=_len,
            reverse=reverse,
            levels=levels,
            extend_right=extend_right,
            extend_leg_to_live=extend_leg_to_live,
            mode=mode,
            depth=depth,
            deviation=deviation,
            backstep=backstep,
            launch_touch_ticks=launch_touch_ticks,
        )
    except Exception:
        logger.exception("PEAK-BREAK-EXIT: فشل محرك الزقزاق على الفريم "
                         "المستقل — تعطيل قاطع القمة")
        return None
    pivots = trendy.get("pivots") or []
    # ترتيب دفاعي حسب شمعة التأكيد (المحرك يرجعها مرتبة أصلاً)
    try:
        pivots_sorted = sorted(
            pivots, key=lambda p: int(p.get("confirmed_at_bar") or 0))
    except Exception:
        pivots_sorted = list(pivots)

    # 3) القيمة المرجعية لكل شمعة مستقلة: قمة آخر زقزاق المؤكدة قبلها صراحةً
    #    (المحور الذي يؤكد عند هذه الشمعة يصبح مرجعاً من الشمعة التالية —
    #    نفس دلالات ind_zz_prev_pivot_high: عند شمعة التأكيد تبقى القيمة
    #    القديمة، بلا أي استشراف).
    #    ✅ FIX11 — نفس الآلة تُتبع أيضاً «قمة الزقزاق قبل الأخير» (prev_top):
    #    عند تأكيد قمة جديدة تصبح قيمة «قبل الأخير» = آخر قمة قبلها مباشرة
    #    (سلفها في التأكيد). عند شمعة التأكيد نفسها يبقى المرجعان (آخر/قبل
    #    الأخير) القيمتين القديمتين — بلا أي استشراف.
    peak_ref: List[Optional[float]] = [None] * M
    peak_ref_prev: List[Optional[float]] = [None] * M
    cur_top: Optional[float] = None
    prev_top: Optional[float] = None
    pi = 0
    n_tops = 0
    for j in range(M):
        peak_ref[j] = cur_top
        peak_ref_prev[j] = prev_top
        while pi < len(pivots_sorted) and int(pivots_sorted[pi].get("confirmed_at_bar") or 0) <= j:
            pv = pivots_sorted[pi]
            pi += 1
            kind = str(pv.get("kind") or "")
            price = clean_float(pv.get("price"))
            if kind in ("top", "high") and price is not None:
                # آخر قمة تُسحب للأمام لتصبح «قبل الأخير» عند القمة الجديدة
                prev_top = cur_top
                cur_top = price
                n_tops += 1

    # 4) حدث كسر القمة: إغلاق شمعة الفريم المستقل تحت قيمتها المرجعية
    pb: List[float] = [0.0] * M
    n_breaks = 0
    for j in range(M):
        ref = peak_ref[j]
        if ref is not None and float(b_c[j]) < float(ref):
            pb[j] = 1.0
            n_breaks += 1

    # ✅ FIX11 — 4ب) حدث كسر القمة قبل الأخيرة (use_prev=true): إغلاق شمعة
    #    الفريم المستقل تحت قيمة «قمة الزقزاق قبل الأخير». بلا قمتين
    #    مؤكدتين بعد (مرجع None) لا يقع حدث — القاعدة بلا مستوى تقيسه.
    pb_prev: List[float] = [0.0] * M
    n_breaks_prev = 0
    for j in range(M):
        ref_p = peak_ref_prev[j]
        if ref_p is not None and float(b_c[j]) < float(ref_p):
            pb_prev[j] = 1.0
            n_breaks_prev += 1

    # 5) الإسقاط السببي على شموع القاعدة — نفس إسقاط أحداث zone_exit بت-بت
    peak_break_base: List[float] = [0.0] * N
    mapped_events: List[Dict[str, Any]] = []
    for j in range(M):
        if pb[j]:
            i0 = int(np.searchsorted(t, closes[j] - base_step, side="left"))
            if i0 >= N:
                # الشمعة المستقلة لم تُغلق بعد ضمن نافذة البيانات (الشريط
                # النامي الأخير) — الحدث لم يقع بعد: لا يُرى. (سببية كاملة.)
                continue
            peak_break_base[i0] = 1.0
            mapped_events.append({
                "kind": "peak_break",
                "htf_bar": int(j),
                "htf_close_time": int(closes[j]),
                "base_bar": int(i0),
                "base_time": int(t[i0]),
                "ltf_close": float(b_c[j]),
                "peak_ref": clean_float(peak_ref[j]),
            })

    # ✅ FIX11 — 5ب) الإسقاط السببي لأحداث كسر القمة قبل الأخيرة (نفس
    #     الإسقاط بت-بت: حدث الشمعة j يُعلّم أول شمعة شارت إغلاقها ≥
    #     إغلاقها — الشريط النامي لا يُرى).
    peak_break_prev_base: List[float] = [0.0] * N
    mapped_events_prev: List[Dict[str, Any]] = []
    for j in range(M):
        if pb_prev[j]:
            i0 = int(np.searchsorted(t, closes[j] - base_step, side="left"))
            if i0 >= N:
                continue
            peak_break_prev_base[i0] = 1.0
            mapped_events_prev.append({
                "kind": "peak_break_prev",
                "htf_bar": int(j),
                "htf_close_time": int(closes[j]),
                "base_bar": int(i0),
                "base_time": int(t[i0]),
                "ltf_close": float(b_c[j]),
                "peak_ref_prev": clean_float(peak_ref_prev[j]),
            })

    # 6) قيمة القمة as-of إغلاق كل شمعة شارت (شفافية/رسم): آخر قمة أكّدتها
    #    شمعة مستقلة أُغلقت عند لحظة ≤ إغلاق شمعة الشارت (كلاهما يُعرف عند
    #    الإغلاق نفسه — سببية كاملة، شاملةً شمعة التأكيد عند توافق اللحظة).
    peak_incl: List[Optional[float]] = [None] * M
    peak_incl_prev: List[Optional[float]] = [None] * M
    cur_incl: Optional[float] = None
    cur_incl_prev: Optional[float] = None
    qi = 0
    for j in range(M):
        while qi < len(pivots_sorted) and int(pivots_sorted[qi].get("confirmed_at_bar") or 0) <= j:
            pv = pivots_sorted[qi]
            qi += 1
            if str(pv.get("kind") or "") in ("top", "high"):
                p_ = clean_float(pv.get("price"))
                if p_ is not None:
                    # آخر قيمة مضمّنة تصبح «قبل الأخيرة» عند القمة الجديدة
                    cur_incl_prev = cur_incl
                    cur_incl = p_
        peak_incl[j] = cur_incl
        peak_incl_prev[j] = cur_incl_prev
    cutoff = t + base_step
    jlast = np.searchsorted(closes, cutoff, side="right") - 1
    lzz_peak_base: List[Optional[float]] = [None] * N
    lzz_prev_peak_base: List[Optional[float]] = [None] * N
    for i in range(N):
        jj = int(jlast[i])
        if jj >= 0:
            lzz_peak_base[i] = peak_incl[jj]
            lzz_prev_peak_base[i] = peak_incl_prev[jj]

    meta: Dict[str, Any] = {
        "resolution": res_info["label"],
        "htf_kind": res_info["kind"],
        "length": int(_len),
        "use_prev": bool(use_prev),
        "htf_bars": M,
        "htf_step_ms": int(htf_step) if htf_step is not None else None,
        "base_step_ms": int(base_step),
        "resolution_clamped_to_chart_tf": clamped,
        "ltf_real_context": bool(ltf_ctx is not None),
        "counts": {
            "pivot_tops": n_tops,
            "peak_break_bars": n_breaks,
            "mapped_break_bars": int(sum(peak_break_base)),
            "prev_peak_break_bars": n_breaks_prev,
            "mapped_prev_break_bars": int(sum(peak_break_prev_base)),
        },
    }
    if ltf_ctx is not None:
        meta["rule"] = (
            "قاطع القمة محسوب على شموع الفريم الأدق الحقيقية "
            f"({res_info['label']} · {M:,} شمعة أدق من طبقة البيانات) — "
            f"زقزاق length={int(_len)}: عند إغلاق أي شمعة أدق تحت قمة آخر "
            "زقزاق المؤكدة قبلها يُرفَع علم الحدث ويُسقط سببياً على أول شمعة "
            "شارت إغلاقها ≥ إغلاق تلك الشمعة الأدق. القيمة المرجعية عند شمعة "
            "التأكيد تبقى القمة السابقة (نفس دلالات القمة المؤكدة السابقة على "
            "فريم الشارت — بلا أي استشراف). الدخول والمنطقة المسموحة على فريم "
            "الشارت بلا أي تغيير."
        )
    if ltf_ctx is not None:
        meta["rule_prev"] = (
            "FIX11 · قاطع القمة قبل الأخيرة (use_prev): نفس القاطع نفسه لكن "
            f"المرجع «قمة الزقزاق قبل الأخير» — عند إغلاق أي شمعة أدق "
            f"({res_info['label']}) تحت القمة الأقدم درجةً (سلف آخر قمة مؤكدة "
            "في التأكيد) يُرفَع علم peak_break_prev ويُسقط سببياً على شموع "
            "الشارت. بلا قمتين مؤكدتين بعد لا يوجد مستوى مرجعي ⇒ لا حدث. "
            "لا استشراف: مرجع الشمعة = قمة قبل الأخير المؤكدة قبلها صراحةً."
        )
    return {
        "spec": PEAK_BREAK_SPEC,
        "spec_prev": PEAK_PREV_BREAK_SPEC,
        "peak_break": peak_break_base,
        "peak_break_prev": peak_break_prev_base,
        "lzz_peak": lzz_peak_base,
        "lzz_prev_peak": lzz_prev_peak_base,
        "events": mapped_events,
        "events_prev": mapped_events_prev,
        "meta": meta,
    }
