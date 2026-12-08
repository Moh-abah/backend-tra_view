# =============================================================================
# ✅ LMR-GATES1 — بوابة الدخول الحية: MACD(3D) فوق MACD(1D) + RSI(1D) فوق 50
# =============================================================================
# أمر صاحب القرار (الجولة — 2026-12-05): «نريد اضافه ماكد وRSI:
#   1- حركه بالدقيقه ماكد اللحضي الحي 3D 5/11/4 فوق ماكد اليومي 1D 12/26/4,
#      ولا يعتمد الاغلاق بل الحيه.
#   2- حركه حيه بالدقيقه RSI اليومي 1D 10/14/2 اختراق فوق مستوى 50 لأعلى
#      ويكون حي ولا يعتمد الاغلاق.
#   هذا شروط اضافيه ... عشان ما يشتري الا وقد تحققت ايضا».
#
# هذا الملف = محرك معزول جديد كلياً (إضافة تسجيل فقط — لا مساس بأي محرك
# قائم بت-بت):
#   · indicator: lmr_gates   (مرادفات: lmr · macd_rsi_live)
#   · سلاسل lmr_* → أعمدة ind_lmr_* قابلة للاستخدام مباشرة في شروط JSON
#     بصيغة indicator:lmr_gates:lmr_gate (وأي سلسلة أخرى).
#
# الشروط (تُقيَّم عند كل شمعة قاعدة — الدقيقة — بالقيم الحية):
#   macd_ok : MACD الفريم الأعلى (3D · 5/11/4) — الخط (line=EMA(fast)−EMA(slow))
#             فوق خط MACD الفريم الأدنى (1D · 12/26/4) — مقارنة قيم عابرة
#             للفريمات (نفس عقد مقارنات B9 القيمية).
#   rsi_ok  : RSI الفريم (1D) بمعاملات (period/ma_length/bb_std = 10/14/2)
#             فوق مستوى 50 — و«اختراق لأعلى» يعني حرفياً: القيمة عبرت المستوى
#             صعوداً في لحظة ما ولا تزال فوقه (العبور الصعودي هو الطريق الوحيد
#             من ≤50 إلى >50، فعتبة >50 بعد عبور صعودي = «اختراق لأعلى وما زال
#             فوق» بتطابق رياضي تام؛ نزوله تحت 50 يغلق البوابة حتى اختراق
#             صعودي جديد).
#   gate    : macd_ok ∧ rsi_ok  (فشل-إغلاق أثناء الإحماء — لا شراء بلا قيم
#             مكتملة — «ما يشتري الا وقد تحققت»).
#
# «الحي لا يعتمد الاغلاق» (LIVE1 — نفس عقد B9 حرفياً):
#   · htf_mode="live" (الافتراضي): الشريط النامي للفريم الأعلى (اليوم الجاري
#     للـ 1D / دلوه 3 أيام الجارية للـ 3D) مرئي — قيمته الحية محدّثة بإغلاق
#     شمعة الدقيقة الحالية (خطوة EMA/Wilder واحدة من بذرة آخر دلو مكتمل) —
#     نفس ما يعرضه TradingView على الحافة الحية (request.security بلا إزاحة).
#     سببي 100% (لا معلومات مستقبلية — يستخدم إغلاق الشمعة الحالية فقط)
#     لكن القيمة قد تُعاد رسمها لاحقاً إذا اكتمل الدلو مختلفاً — سلوك TV الحي.
#   · htf_mode="confirmed": آخر شريط HTF مكتمل فقط (السلوك التاريخي — بلا
#     أي قيمة نامية) — للمقارنة والتحقق فقط.
#
# الإحماء (warmup) — قيم حقيقية من طبقة البيانات:
#   محرك الباك-تست (engine1._prepare_indicators_with_ltf_exit) يجلب شموع
#   1D/3D حقيقية لنافذة ممتدة قبل بداية الباك-تست (warmup_days — افتراضي
#   180 يوماً) ويسجّلها في السياق (set_lmr_htf_context) — فيُبنى سلسلة
#   الفريم الأعلى من: [شموع حقيقية قبل النافذة (الإحماء)] + [دلاء النافذة
#   المجمَّعة من شموع القاعدة] — الإحماء يحتاج 26 شمعة يومية لـ MACD(12/26/4)
#   و~18 دلواً من 3 أيام لـ MACD(5/11/4) وRSI يحتاج 10 أيام — 180 يوماً
#   يغطيها جميعاً بتقارب مريح. غياب السياق (اختبار محلي مباشر) ⇒ بناء
#   الفريم الأعلى من شموع القاعدة وحدها (إحماء داخل النافذة — فشل-إغلاق
#   حتى الجاهزية).
#
# المخرجات (JSON-آمنة — لا NaN/Inf):
#   series:
#     lmr_gate                    — البوابة النهائية 0/1 (ما يقرأه التنفيذ)
#     lmr_macd_ok / lmr_rsi_ok    — الشرطان الفرعيان (شفافية)
#     lmr_macd_upper_line/signal/hist — قيم MACD(3D 5/11/4) الحية المسقطة
#     lmr_macd_lower_line/signal/hist — قيم MACD(1D 12/26/4) الحية المسقطة
#     lmr_rsi_value/ma/bb_upper/bb_lower — RSI(1D 10/14/2) الحي ومرافقاته
#     lmr_rsi_above               — 1 عند RSI > المستوى (0 خلافه)
#     lmr_rsi_cross_up            — 1 عند شمعة العبور الصعودي للمستوى (حدث)
#   meta: صدى النسخ الثلاث + وضع الإسقاط + مصدر الإحماء + أول قيمة صالحة
#         + عدادات البوابة/الشرطين + أحداث العبور + فترات فتح البوابة.
#
# صيغ المؤشرات (نفس عقد المنصة الراسخ):
#   · MACD: ta.macd القياسي — line = EMA(fast) − EMA(slow) ·
#     signal = EMA(line, signal) — EMA ببذرة SMA لنمط TradingView (نفس
#     _ema_seeded في B9 وmtf_gates بت-بت).
#   · RSI: Wilder القياسي ببذرة SMA (نفس _rsi_wilder في mtf_gates بت-بت) +
#     EMA(ma_length) فوق السلسلة + بولنجر bb_std (شفافية الرسم فقط —
#     البوابة تستخدم قيمة RSI نفسها).
#   · دلاء 3D/1D: مرساة epoch UTC الأرضية (نفس _build_htf_bars).
# =============================================================================

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.services.indicators.overlays_mtf_ema import (
    _build_htf_bars,
    _norm_candles_arrays,
    _parse_resolution,
)

logger = logging.getLogger(__name__)

__all__ = [
    "lmr_gates",
    "LMR_GATES_ENGINE_NAME",
    "LMR_GATES_SPEC",
    "set_lmr_htf_context",
    "clear_lmr_htf_context",
]

LMR_GATES_ENGINE_NAME = "ZLF-LMR-Gates (Live MACD+RSI entry gate)"
LMR_GATES_SPEC = "LMR-GATES1-live-macd3d-above-macd1d-and-rsi1d-above-50"
LMR_STRATEGY_AR_NAME = "بوابة MACD الحية (3D فوق 1D) + RSI الحية فوق 50"

# ---------------------------------------------------------------------------
# سياق شموع الفريم الأعلى الحقيقية (الإحماء) — يضبطه محرك الباك-تست
# قبل حساب الأعمدة ويمسحه بعدها دائماً (try/finally — لا حالة متسربة).
# ---------------------------------------------------------------------------
_LMR_HTF_CONTEXT: Dict[str, Any] = {}


def set_lmr_htf_context(candles: Any, resolution: str) -> None:
    """تسجيل شموع فريم أعلى حقيقية للإحماء (يستدعيه محرك الباك-تست).

    resolution = التسمية القانونية من _parse_resolution (مثال: «1D» · «3D»).
    الشموع: قائمة [{time (ms بداية الدلو), open, high, low, close, volume}].
    """
    _LMR_HTF_CONTEXT[str(resolution)] = candles


def clear_lmr_htf_context() -> None:
    """إفراغ السياق — يستدعيه محرك الباك-تست في finally دائماً."""
    _LMR_HTF_CONTEXT.clear()


def _lmr_context_for(label: str) -> Optional[Any]:
    return _LMR_HTF_CONTEXT.get(str(label))


# ---------------------------------------------------------------------------
# مساعدات الحساب (نفس عقود المنصة الراسخة — بت-بت مع B9/mtf_gates)
# ---------------------------------------------------------------------------
def _ema_seeded(x: np.ndarray, period: int) -> np.ndarray:
    """EMA بنمط TradingView/ta.ema — بذر SMA ثم alpha=2/(p+1) تكرارياً.

    (نسخة B9 نفسها — واعٍ لبادئة NaN: البذرة من أول period قيم صالحة).
    """
    n = x.size
    out = np.full(n, np.nan, dtype=float)
    if period < 1 or n < 1:
        return out
    nn = np.where(~np.isnan(x))[0]
    if nn.size < period:
        return out
    seed_i = int(nn[period - 1])
    out[seed_i] = float(np.mean(x[nn[:period]]))
    a = 2.0 / (period + 1.0)
    last = out[seed_i]
    for i in range(seed_i + 1, n):
        if np.isnan(x[i]):
            out[i] = last
        else:
            last = a * float(x[i]) + (1.0 - a) * last
            out[i] = last
    return out


def _rsi_wilder_state(closes: np.ndarray, period: int) -> Tuple[np.ndarray, np.ndarray]:
    """RSI Wilder بتنعيم الحالة (avg_g/avg_l) — أول قيمة عند الفهرس period.

    (نفس دلالات _rsi_wilder في mtf_gates بت-بت — لكن يرجع الحالة كي نستطيع
    خطوة Wilder الحية من بذرة آخر دلو مكتمل).
    """
    n = closes.size
    avg_g = np.full(n, np.nan, dtype=float)
    avg_l = np.full(n, np.nan, dtype=float)
    if period < 1 or n <= period:
        return avg_g, avg_l
    gains = np.zeros(n, dtype=float)
    losses = np.zeros(n, dtype=float)
    ch = np.diff(closes)
    gains[1:] = np.where(ch > 0, ch, 0.0)
    losses[1:] = np.where(ch < 0, -ch, 0.0)
    avg_g[period] = float(np.mean(gains[1:period + 1]))
    avg_l[period] = float(np.mean(losses[1:period + 1]))
    for i in range(period + 1, n):
        avg_g[i] = (avg_g[i - 1] * (period - 1) + gains[i]) / period
        avg_l[i] = (avg_l[i - 1] * (period - 1) + losses[i]) / period
    return avg_g, avg_l


def _rsi_from_state(avg_g: np.ndarray, avg_l: np.ndarray) -> np.ndarray:
    """قيمة RSI من حالة Wilder (نفس _val في mtf_gates بت-بت)."""
    out = np.full(avg_g.size, np.nan, dtype=float)
    ok = ~np.isnan(avg_g) & ~np.isnan(avg_l)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = np.where(ok & (avg_l > 0), avg_g / np.where(avg_l > 0, avg_l, 1.0), np.nan)
        out = np.where(ok, 100.0 - 100.0 / (1.0 + rs), np.nan)
    # حالات الحواف (نفس _val): losses=0 ⇒ 100 إن كانت هناك مكاسب وإلا 50
    zero_l = ok & (avg_l <= 0)
    out = np.where(zero_l & (avg_g > 0), 100.0, out)
    out = np.where(zero_l & (avg_g <= 0), 50.0, out)
    return out


def _rolling_std(values: np.ndarray, n: int) -> np.ndarray:
    """انحراف معياري متدرج على آخر n قيمة صالحة (بولنجر الشفافية)."""
    out = np.full(values.size, np.nan, dtype=float)
    valid = ~np.isnan(values)
    if n < 1 or values.size < n:
        return out
    for i in range(values.size):
        if not valid[i]:
            continue
        lo = i + 1 - n
        if lo < 0:
            continue
        if not valid[lo:i + 1].all():
            continue
        window = values[lo:i + 1]
        m = float(np.mean(window))
        out[i] = float(np.sqrt(np.mean((window - m) ** 2)))
    return out


def _jsonable(v: Any) -> Optional[float]:
    """قيمة → JSON-آمنة (None بدل NaN/Inf)."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _norm_tf(raw: Any) -> Dict[str, Any]:
    """فريم → معلومات الدلو (نفس _norm_tf في B9 — مرادفات Pine المجردة)."""
    s = str(raw if raw is not None else "").strip()
    if s in ("D", "d"):
        s = "1D"
    return _parse_resolution(s)


def _norm_num(raw: Any, default: int, lo: int = 1, hi: int = 10000) -> int:
    try:
        return max(lo, min(hi, int(raw)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# بناء سلسلة الفريم الأعلى: إحماء حقيقي (سياق) + دلاء النافذة من القاعدة
# ---------------------------------------------------------------------------
def _build_htf_series(
    t: np.ndarray, o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray,
    res: Dict[str, Any],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, bool, int]:
    """سلسلة دلاء الفريم الأعلى (الإحماء الحقيقي أولاً ثم تجميع القاعدة).

    يرجع (starts, close_times, close_values, warmup_real, warmup_bars) حيث:
      · الدلاء المعروضة قبل t[0] من شموع حقيقية (سياق محرك الباك-تست) —
        القيم مغلقة تاريخياً (لا استشراف).
      · دلاء النافذة (كل دلو يتقاطع مع نافذة القاعدة) مبنية من شموع القاعدة
        نفسها (اتساق مضمون مع إطار الباك-تست — بلا تلفيق).
    """
    starts_i, closes_t, _bo, _bh, _bl, bc = _build_htf_bars(t, o, h, l, c, res)
    warmup_bars = 0
    warmup_real = False
    ctx = _lmr_context_for(str(res.get("label")))
    if ctx is None:
        return starts_i, closes_t, bc, False, 0
    try:
        pre_starts: List[int] = []
        pre_closes: List[float] = []
        step = int(res.get("step_ms") or 0)
        t0_base = int(t[0])
        for cd in (ctx if isinstance(ctx, (list, tuple, np.ndarray)) else []):
            if not isinstance(cd, dict):
                continue
            tm = cd.get("time")
            if tm is None:
                continue
            try:
                t0 = int(tm)
            except (TypeError, ValueError):
                continue
            if step > 0 and (t0 + step) <= t0_base:
                pre_starts.append(t0)
                pre_closes.append(float(cd.get("close") or 0.0))
        if pre_starts:
            warmup_real = True
            warmup_bars = len(pre_starts)
            starts_all = np.concatenate([
                np.asarray(pre_starts, dtype=np.int64), starts_i])
            close_t_all = np.concatenate([
                np.asarray([s + step for s in pre_starts], dtype=np.int64),
                closes_t])
            bc_all = np.concatenate([
                np.asarray(pre_closes, dtype=float), bc])
            return starts_all, close_t_all, bc_all, True, warmup_bars
    except Exception:  # noqa: BLE001 — فشل السياق ⇒ مسار التجميع الصاف
        logger.warning("LMR: فشل قراءة سياق الإحماء %s — التجميع من القاعدة فقط",
                       res.get("label"), exc_info=True)
    return starts_i, closes_t, bc, False, 0


def _live_macd_projection(
    t: np.ndarray, c: np.ndarray, base_step: int,
    starts: np.ndarray, close_t: np.ndarray, bc: np.ndarray,
    fast: int, slow: int, signal: int,
    live_mode: bool,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """MACD على سلسلة الفريم الأعلى + الإسقاط الحي على شموع القاعدة.

    يرجع (line_p, signal_p, hist_p, first_valid_i) — قيم عند كل شمعة قاعدة:
    LIVE1 (نفس عقد B9 حرفياً): داخل الدلو النامي ⇒ خطوة EMA واحدة من بذرة
    آخر دلو مكتمل بإغلاق الشمعة الحالية؛ خارجه ⇒ قيمة آخر دلو مكتمل.
    """
    N = int(t.size)
    M = int(bc.size)
    line = np.full(N, np.nan, dtype=float)
    sig = np.full(N, np.nan, dtype=float)
    hist = np.full(N, np.nan, dtype=float)
    if M == 0 or N == 0:
        return line, sig, hist, -1
    ef = _ema_seeded(bc, fast)
    es = _ema_seeded(bc, slow)
    line_h = ef - es
    first_line = next((int(j) for j in range(M) if not np.isnan(line_h[j])), None)
    sig_h = np.full(M, np.nan, dtype=float)
    if first_line is not None:
        sub = _ema_seeded(line_h[first_line:], signal)
        sig_h[first_line:] = sub
    hist_h = line_h - sig_h

    cutoff = t + base_step
    j_last = np.searchsorted(close_t, cutoff, side="right") - 1
    k_run = np.searchsorted(starts, t, side="right") - 1

    # القيم المكتملة (آخر دلو مغلق ≤ إغلاق الشمعة) — الإسقاط السببي الصاف
    j_ok = j_last >= 0
    j_safe = np.clip(j_last, 0, M - 1)
    line = np.where(j_ok, line_h[j_safe], np.nan)
    sig = np.where(j_ok, sig_h[j_safe], np.nan)
    hist = np.where(j_ok, hist_h[j_safe], np.nan)

    if live_mode:
        k_safe = np.clip(k_run, 0, M - 1)
        running = (k_run >= 0) & (k_run < M) & (close_t[k_safe] > cutoff)
        prev_ok = running & (k_run >= 1)
        kp = np.where(prev_ok, k_run - 1, 0)
        seed_f = np.where(prev_ok, ef[kp], np.nan)
        seed_s = np.where(prev_ok, es[kp], np.nan)
        seed_g = np.where(prev_ok, sig_h[kp], np.nan)
        a_f = 2.0 / (fast + 1.0)
        a_s = 2.0 / (slow + 1.0)
        a_g = 2.0 / (signal + 1.0)
        line_dev = (a_f * c + (1.0 - a_f) * seed_f) \
            - (a_s * c + (1.0 - a_s) * seed_s)
        sig_dev = a_g * line_dev + (1.0 - a_g) * seed_g
        # صلاحية الخط الحي لا تعتمد إلا على بذرتَي EMA(fast/slow) — قيمة
        # الإشارة شفافية رسم فقط ولا تحجب الخط أبداً (البوابة تقارن الخطوط).
        ok_line = prev_ok & ~np.isnan(line_dev)
        ok_sig = ok_line & ~np.isnan(seed_g)
        line = np.where(ok_line, line_dev, line)
        sig = np.where(ok_sig, sig_dev, sig)
        hist = np.where(ok_sig, line_dev - sig_dev, hist)

    fv = next((int(i) for i in range(N) if not np.isnan(line[i])), None)
    return line, sig, hist, (fv if fv is not None else -1)


def _live_rsi_projection(
    t: np.ndarray, c: np.ndarray, base_step: int,
    starts: np.ndarray, close_t: np.ndarray, bc: np.ndarray,
    period: int, ma_length: int, bb_std: float,
    live_mode: bool,
) -> Dict[str, np.ndarray]:
    """RSI Wilder على سلسلة الفريم الأعلى + الإسقاط الحي (نفس عقد LIVE1).

    الخطوة الحية داخل الدلو النامي: تحديث حالة Wilder بتغيّر الدلو الجاري
    (c[i] − إغلاق آخر دلو مكتمل) — نفس ما يعرضه TV الحي للـ RSI اليومي على
    شارت الدقيقة. يرجع مصفوفات {value, ma, bb_upper, bb_lower}.
    """
    N = int(t.size)
    M = int(bc.size)
    out = {
        "value": np.full(N, np.nan, dtype=float),
        "ma": np.full(N, np.nan, dtype=float),
        "bb_upper": np.full(N, np.nan, dtype=float),
        "bb_lower": np.full(N, np.nan, dtype=float),
    }
    if M == 0 or N == 0:
        return out
    avg_g, avg_l = _rsi_wilder_state(bc, period)
    rsi_h = _rsi_from_state(avg_g, avg_l)
    first_rsi = next((int(j) for j in range(M) if not np.isnan(rsi_h[j])), None)
    ma_h = np.full(M, np.nan, dtype=float)
    if first_rsi is not None:
        sub = _ema_seeded(rsi_h[first_rsi:], ma_length)
        ma_h[first_rsi:] = sub
    std_h = _rolling_std(rsi_h, ma_length)

    cutoff = t + base_step
    j_last = np.searchsorted(close_t, cutoff, side="right") - 1
    k_run = np.searchsorted(starts, t, side="right") - 1

    j_ok = j_last >= 0
    j_safe = np.clip(j_last, 0, M - 1)
    value = np.where(j_ok, rsi_h[j_safe], np.nan)
    ma = np.where(j_ok, ma_h[j_safe], np.nan)
    bb_u = np.where(j_ok, ma_h[j_safe] + bb_std * std_h[j_safe], np.nan)
    bb_l = np.where(j_ok, ma_h[j_safe] - bb_std * std_h[j_safe], np.nan)

    if live_mode:
        k_safe = np.clip(k_run, 0, M - 1)
        running = (k_run >= 0) & (k_run < M) & (close_t[k_safe] > cutoff)
        prev_ok = running & (k_run >= 1)
        kp = np.where(prev_ok, k_run - 1, 0)
        seed_g = np.where(prev_ok, avg_g[kp], np.nan)
        seed_l = np.where(prev_ok, avg_l[kp], np.nan)
        seed_close = np.where(prev_ok, bc[kp], np.nan)
        seed_ma = np.where(prev_ok, ma_h[kp], np.nan)
        seed_std = np.where(prev_ok, std_h[kp], np.nan)
        # تغيّر الدلو الجاري حتى اللحظة: إغلاق الشمعة الحالية − إغلاق آخر دلو
        delta = c - seed_close
        g = np.where(delta > 0, delta, 0.0)
        ls = np.where(delta < 0, -delta, 0.0)
        avg_g_dev = (seed_g * (period - 1) + g) / period
        avg_l_dev = (seed_l * (period - 1) + ls) / period
        rsi_dev = _rsi_from_state(avg_g_dev, avg_l_dev)
        a_m = 2.0 / (ma_length + 1.0)
        ma_dev = a_m * rsi_dev + (1.0 - a_m) * seed_ma
        ok_dev = prev_ok & ~np.isnan(rsi_dev)
        value = np.where(ok_dev, rsi_dev, value)
        ma = np.where(ok_dev & ~np.isnan(seed_ma), ma_dev, ma)
        bb_u = np.where(ok_dev & ~np.isnan(seed_ma) & ~np.isnan(seed_std),
                        ma_dev + bb_std * seed_std, bb_u)
        bb_l = np.where(ok_dev & ~np.isnan(seed_ma) & ~np.isnan(seed_std),
                        ma_dev - bb_std * seed_std, bb_l)

    out["value"], out["ma"] = value, ma
    out["bb_upper"], out["bb_lower"] = bb_u, bb_l
    return out


# ---------------------------------------------------------------------------
# المحرك — LMR Gates (بوابة MACD الحية + RSI الحية)
# ---------------------------------------------------------------------------
def lmr_gates(
    candles: Any,
    *,
    macd_upper_timeframe: Any = "3D",
    macd_upper_fast: int = 5,
    macd_upper_slow: int = 11,
    macd_upper_signal: int = 4,
    macd_lower_timeframe: Any = "1D",
    macd_lower_fast: int = 12,
    macd_lower_slow: int = 26,
    macd_lower_signal: int = 4,
    # ✅ LMR-MACD-BULL1 (مُثبّت افتراضياً بأمر صاحب القرار 2026-12-08):
    #   macd_require_positive     : line_3D > 0 ∧ line_1D > 0 (اختياري — False افتراضياً؛ يسمح فوق/تحت الصفر)
    #   macd_require_above_signal : line_3D > signal_3D ∧ line_1D > signal_1D (True افتراضياً ودائماً!)
    macd_require_positive: bool = False,
    macd_require_above_signal: bool = True,
    # ✅ LMR-RSI-MA1 (مُثبّت افتراضياً بأمر صاحب القرار 2026-12-08):
    #   إيجابية RSI للدخول والتظليل فقط (لا علاقة له بالخروج الفوري):
    #   RSI 1H > RSI 1H MA ∧ RSI 1D > RSI 1D MA (أو RSI 1D > RSI 1D MA في الوضع المفرد)
    rsi_require_above_ma: bool = True,
    rsi_timeframe: Any = "1D",
    rsi_period: int = 10,
    rsi_ma_length: int = 14,
    rsi_bb_std: float = 2.0,
    rsi_level: float = 50.0,
    # ✅ LMR-RSI-CROSS1 — تقاطع RSI الحي (فريم سريع فوق فريم بطيء — افتراضياً
    # معطّل لتوافق خلفي 100% بت-بت مع كل التكوينات القائمة):
    # مثال: RSI(1H 14/14/2) الحي > RSI(1D 10/14/12) الحي + تظليل أصفر للفترات
    rsi_cross_enabled: bool = False,
    rsi_cross_fast_timeframe: Any = "1h",
    rsi_cross_fast_period: int = 14,
    rsi_cross_fast_ma_length: int = 14,
    rsi_cross_fast_bb_std: float = 2.0,
    rsi_cross_slow_timeframe: Any = "1D",
    rsi_cross_slow_period: int = 10,
    rsi_cross_slow_ma_length: int = 14,
    rsi_cross_slow_bb_std: float = 2.0,
    rsi_cross_shade_color: str = "rgba(255, 215, 0, 0.09)",
    htf_mode: Any = "live",
    warmup_days: int = 180,
    source: str = "close",
    warmup_neutral: bool = False,
    **_extra,
) -> Dict[str, Any]:
    """بوابة الدخول الحية: MACD(3D 5/11/4) فوق MACD(1D 12/26/4) ∧ RSI(1D
    10/14/2) فوق 50 — بالقيم الحية (لا تعتمد الإغلاق — LIVE1).

    المعاملات:
      macd_upper_*: فريم/معاملات الماكد «الفوق» (3D · 5/11/4).
      macd_lower_*: فريم/معاملات الماكد «التحت» (1D · 12/26/4).
      rsi_*: فريم/معاملات RSI (1D · period/ma_length/bb_std = 10/14/2)
             ومستوى الاختراق (50).
      htf_mode: "live" (الافتراضي — الشريط النامي مرئي حياً بلا إغلاق) |
                "confirmed" (آخر شريط مكتمل فقط — للتحقق).
      warmup_days: أيام الإحماء الحقيقية التي يجلبها محرك الباك-تست (سياق).
      warmup_neutral: False افتراضياً — فشل-إغلاق أثناء الإحماء (لا شراء
                      بلا قيم مكتملة: «ما يشتري الا وقد تحققت» حرفياً).

    العمود الأساسي: ind_lmr_gate (0/1) — يُقرأ من بوابة التنفيذ
    (execution_gates: require="value_above") أو شروط JSON
    (indicator:lmr_gates:lmr_gate > 0).
    """
    try:
        t, o, h, l, c = _norm_candles_arrays(candles)
    except Exception:
        logger.exception("LMR: فشل تطبيع الشموع — بوابة مغلقة (فشل-إغلاق)")
        return _failed_result("فشل تطبيع الشموع")
    N = int(t.size)
    if N == 0:
        return _failed_result("لا شموع")

    if N > 1:
        diffs = np.diff(t)
        pos = diffs[diffs > 0]
        base_step = int(pos.min()) if pos.size else 60_000
    else:
        base_step = 60_000

    # -------------------------------------------------- تطبيع المعاملات
    u_res = _norm_tf(macd_upper_timeframe)
    l_res = _norm_tf(macd_lower_timeframe)
    r_res = _norm_tf(rsi_timeframe)
    for nm, info, raw in (
        ("upper", u_res, macd_upper_timeframe),
        ("lower", l_res, macd_lower_timeframe),
        ("rsi", r_res, rsi_timeframe),
    ):
        if info.get("kind") != "fixed" or not info.get("step_ms"):
            return _failed_result(f"فريم {nm} غير مفهوم ({raw!r})")
    u_f = _norm_num(macd_upper_fast, 5)
    u_s = _norm_num(macd_upper_slow, 11)
    u_g = _norm_num(macd_upper_signal, 4)
    l_f = _norm_num(macd_lower_fast, 12)
    l_s = _norm_num(macd_lower_slow, 26)
    l_g = _norm_num(macd_lower_signal, 4)
    r_p = _norm_num(rsi_period, 10)
    r_m = _norm_num(rsi_ma_length, 14)
    try:
        r_bb = abs(float(rsi_bb_std))
    except (TypeError, ValueError):
        r_bb = 2.0
    try:
        r_lvl = float(rsi_level)
    except (TypeError, ValueError):
        r_lvl = 50.0
    warmup_neutral = bool(warmup_neutral)
    htf_mode_n = str(htf_mode or "live").strip().lower()
    if htf_mode_n not in ("live", "confirmed"):
        logger.warning("LMR: htf_mode غير مفهوم '%s' — يُرجع live", htf_mode)
        htf_mode_n = "live"
    live_mode = (htf_mode_n == "live")
    try:
        warm_days = max(0, int(warmup_days))
    except (TypeError, ValueError):
        warm_days = 180

    # -------------------------------------------------- سلاسل الفريم الأعلى
    # (الدقة المطلوبة: 3D للماكد العلوي · 1D للماكد السفلي وRSI معاً)
    series_cache: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, bool, int]] = {}

    def _htf(res: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray, np.ndarray, bool, int]:
        key = str(res.get("label"))
        if key not in series_cache:
            series_cache[key] = _build_htf_series(t, o, h, l, c, res)
        return series_cache[key]

    u_starts, u_ct, u_bc, _u_wr, _u_wb = _htf(u_res)
    l_starts, l_ct, l_bc, _l_wr, l_wb = _htf(l_res)
    l_wr = _l_wr

    # الماكدان (خط/إشارة/هيستوغرام حية عند كل شمعة دقيقة)
    up_line, up_sig, up_hist, up_fv = _live_macd_projection(
        t, c, base_step, u_starts, u_ct, u_bc, u_f, u_s, u_g, live_mode)
    lo_line, lo_sig, lo_hist, lo_fv = _live_macd_projection(
        t, c, base_step, l_starts, l_ct, l_bc, l_f, l_s, l_g, live_mode)

    # RSI الحي (نفس سلسلة فريم 1D — تُشارك مع الماكد السفلي إن تطابقا)
    r_starts, r_ct, r_bc, r_wr, r_wb = _htf(r_res)
    rsi_out = _live_rsi_projection(
        t, c, base_step, r_starts, r_ct, r_bc, r_p, r_m, r_bb, live_mode)
    rsi_v = rsi_out["value"]
    rsi_ma = rsi_out["ma"]
    rsi_bu = rsi_out["bb_upper"]
    rsi_bl = rsi_out["bb_lower"]

    # -------------------------------------------------- LMR-RSI-CROSS1 (اختياري)
    rc_on = bool(rsi_cross_enabled)
    rc_fast_res = _norm_tf(rsi_cross_fast_timeframe) if rc_on else None
    rc_slow_res = _norm_tf(rsi_cross_slow_timeframe) if rc_on else None
    rc_f_p = _norm_num(rsi_cross_fast_period, 14)
    rc_f_m = _norm_num(rsi_cross_fast_ma_length, 14)
    try:
        rc_f_bb = abs(float(rsi_cross_fast_bb_std))
    except (TypeError, ValueError):
        rc_f_bb = 2.0
    rc_s_p = _norm_num(rsi_cross_slow_period, 10)
    rc_s_m = _norm_num(rsi_cross_slow_ma_length, 14)
    try:
        rc_s_bb = abs(float(rsi_cross_slow_bb_std))
    except (TypeError, ValueError):
        rc_s_bb = 2.0
    rc_shade_color = str(rsi_cross_shade_color or "rgba(255, 215, 0, 0.09)").strip()

    rc_fast_v = np.full(N, np.nan, dtype=float)
    rc_fast_ma = np.full(N, np.nan, dtype=float)
    rc_fast_bu = np.full(N, np.nan, dtype=float)
    rc_fast_bl = np.full(N, np.nan, dtype=float)
    rc_slow_v = np.full(N, np.nan, dtype=float)
    rc_slow_ma = np.full(N, np.nan, dtype=float)
    rc_slow_bu = np.full(N, np.nan, dtype=float)
    rc_slow_bl = np.full(N, np.nan, dtype=float)
    rc_ok_np = np.ones(N, dtype=float)
    rc_shade_np = np.zeros(N, dtype=float)
    rc_spread_np = np.full(N, np.nan, dtype=float)
    rc_up_np = np.zeros(N, dtype=float)
    rc_down_np = np.zeros(N, dtype=float)
    rc_f_bc_size = 0
    rc_f_wr = False
    rc_f_wb = 0
    rc_s_bc_size = 0
    rc_s_wr = False
    rc_s_wb = 0

    if rc_on:
        for nm, info, raw in (
            ("rsi_cross_fast", rc_fast_res, rsi_cross_fast_timeframe),
            ("rsi_cross_slow", rc_slow_res, rsi_cross_slow_timeframe),
        ):
            if not info or info.get("kind") != "fixed" or not info.get("step_ms"):
                return _failed_result(f"فريم {nm} غير مفهوم ({raw!r})")
        rcf_starts, rcf_ct, rcf_bc, rc_f_wr, rc_f_wb = _htf(rc_fast_res)
        rcs_starts, rcs_ct, rcs_bc, rc_s_wr, rc_s_wb = _htf(rc_slow_res)
        rc_f_bc_size = int(rcf_bc.size)
        rc_s_bc_size = int(rcs_bc.size)

        rcf_out = _live_rsi_projection(
            t, c, base_step, rcf_starts, rcf_ct, rcf_bc,
            rc_f_p, rc_f_m, rc_f_bb, live_mode)
        rcs_out = _live_rsi_projection(
            t, c, base_step, rcs_starts, rcs_ct, rcs_bc,
            rc_s_p, rc_s_m, rc_s_bb, live_mode)
        rc_fast_v = rcf_out["value"]
        rc_fast_ma = rcf_out["ma"]
        rc_fast_bu = rcf_out["bb_upper"]
        rc_fast_bl = rcf_out["bb_lower"]
        rc_slow_v = rcs_out["value"]
        rc_slow_ma = rcs_out["ma"]
        rc_slow_bu = rcs_out["bb_upper"]
        rc_slow_bl = rcs_out["bb_lower"]

        rc_valid = ~np.isnan(rc_fast_v) & ~np.isnan(rc_slow_v)
        rc_spread_np = np.where(rc_valid, rc_fast_v - rc_slow_v, np.nan)
        # ✅ lmr_rsi_cross_ok يبقى حصراً (RSI 1H > RSI 1D) حتى لا يتأثر الخروج الفوري بشرط MA!
        rc_ok_np = (rc_valid & (rc_fast_v > rc_slow_v)).astype(float)
        # ✅ LMR-RSI-MA1: إيجابية الـ RSIين معاً فوق متوسطهما (RSI 1H > MA_1H ∧ RSI 1D > MA_1D)
        _r_req_ma_rc = bool(rsi_require_above_ma)
        _rc_ma_valid = (
            rc_valid & ~np.isnan(rc_fast_ma) & ~np.isnan(rc_slow_ma)
        )
        _rc_ma_ok_bool = (
            _rc_ma_valid & (rc_fast_v > rc_fast_ma) & (rc_slow_v > rc_slow_ma)
        )
        # ✅ التظليل الأصفر فقط عندما يكون السريع فوق البطيء وكلاهما فوق 50 وكلاهما إيجابي فوق MA
        rc_shade_np = (
            rc_valid
            & (rc_fast_v > rc_slow_v)
            & (rc_fast_v > r_lvl)
            & (rc_slow_v > r_lvl)
            & (_rc_ma_ok_bool if _r_req_ma_rc else True)
        ).astype(float)
        if warmup_neutral:
            rc_ok_np = np.where(~rc_valid, 1.0, rc_ok_np)
        if N > 1:
            p_ok = rc_valid[:-1] & rc_valid[1:]
            c_up = p_ok & (rc_fast_v[:-1] <= rc_slow_v[:-1]) & (rc_fast_v[1:] > rc_slow_v[1:])
            c_dn = p_ok & (rc_fast_v[:-1] > rc_slow_v[:-1]) & (rc_fast_v[1:] <= rc_slow_v[1:])
            rc_up_np[1:] = np.where(c_up, 1.0, 0.0)
            rc_down_np[1:] = np.where(c_dn, 1.0, 0.0)

    # -------------------------------------------------- الشروط الحية
    _m_req_pos = bool(macd_require_positive)
    _m_req_sig = bool(macd_require_above_signal)
    _r_req_ma = bool(rsi_require_above_ma)
    _macd_ok_bool = (
        ~np.isnan(up_line) & ~np.isnan(lo_line) & (up_line > lo_line)
    )
    if _m_req_pos:
        _macd_ok_bool = _macd_ok_bool & (up_line > 0.0) & (lo_line > 0.0)
    if _m_req_sig:
        _macd_ok_bool = (
            _macd_ok_bool
            & ~np.isnan(up_sig) & ~np.isnan(lo_sig)
            & (up_line > up_sig) & (lo_line > lo_sig)
        )
    macd_ok_np = _macd_ok_bool.astype(float)
    # ✅ LMR-RSI-MA1: إيجابية الـ RSI فوق الـ MA (للدخول والتظليل فقط — لا يؤثر على الخروج الفوري)
    if rc_on:
        _ma_vld = ~np.isnan(rc_fast_v) & ~np.isnan(rc_fast_ma) & ~np.isnan(rc_slow_v) & ~np.isnan(rc_slow_ma)
        rsi_ma_ok_np = (_ma_vld & (rc_fast_v > rc_fast_ma) & (rc_slow_v > rc_slow_ma)).astype(float)
    else:
        _ma_vld = ~np.isnan(rsi_v) & ~np.isnan(rsi_ma)
        rsi_ma_ok_np = (_ma_vld & (rsi_v > rsi_ma)).astype(float)
    if warmup_neutral:
        rsi_ma_ok_np = np.where(~_ma_vld, 1.0, rsi_ma_ok_np)
    rsi_above_np = (
        ~np.isnan(rsi_v) & (rsi_v > r_lvl)
        & ((rsi_ma_ok_np > 0.5) if _r_req_ma else True)
    ).astype(float)
    if warmup_neutral:
        # حياد الإحماء (غير افتراضي): القيم الغائبة لا تحجب — عقد mtf_gates
        miss = (np.isnan(up_line) | np.isnan(lo_line) | np.isnan(rsi_v))
        macd_ok_np = np.where(miss, 1.0, macd_ok_np)
        rsi_above_np = np.where(np.isnan(rsi_v), 1.0, rsi_above_np)
    gate_np = (
        (macd_ok_np > 0.5) & (rsi_above_np > 0.5)
        & ((rc_ok_np > 0.5) if rc_on else True)
        & ((rsi_ma_ok_np > 0.5) if _r_req_ma else True)
    ).astype(float)

    # حدث العبور الصعودي للمستوى (على السلسلة الحية — شمعة الدقيقة)
    rsi_cross_np = np.zeros(N, dtype=float)
    if N > 1:
        prev = rsi_v[:-1]
        cur = rsi_v[1:]
        ok = ~np.isnan(prev) & ~np.isnan(cur)
        cross = ok & (prev <= r_lvl) & (cur > r_lvl)
        rsi_cross_np[1:] = np.where(cross, 1.0, 0.0)

    # -------------------------------------------------- السلاسل (JSON-آمنة)
    series: Dict[str, List[Optional[float]]] = {
        "lmr_gate": [_jsonable(x) for x in gate_np.tolist()],
        "lmr_macd_ok": [_jsonable(x) for x in macd_ok_np.tolist()],
        "lmr_rsi_ok": [_jsonable(x) for x in rsi_above_np.tolist()],
        "lmr_macd_upper_line": [_jsonable(x) for x in up_line.tolist()],
        "lmr_macd_upper_signal": [_jsonable(x) for x in up_sig.tolist()],
        "lmr_macd_upper_hist": [_jsonable(x) for x in up_hist.tolist()],
        "lmr_macd_lower_line": [_jsonable(x) for x in lo_line.tolist()],
        "lmr_macd_lower_signal": [_jsonable(x) for x in lo_sig.tolist()],
        "lmr_macd_lower_hist": [_jsonable(x) for x in lo_hist.tolist()],
        "lmr_rsi_value": [_jsonable(x) for x in rsi_v.tolist()],
        "lmr_rsi_ma": [_jsonable(x) for x in rsi_ma.tolist()],
        "lmr_rsi_bb_upper": [_jsonable(x) for x in rsi_bu.tolist()],
        "lmr_rsi_bb_lower": [_jsonable(x) for x in rsi_bl.tolist()],
        "lmr_rsi_above": [_jsonable(x) for x in rsi_above_np.tolist()],
        "lmr_rsi_ma_ok": [_jsonable(x) for x in rsi_ma_ok_np.tolist()],
        "lmr_rsi_cross_up": [_jsonable(x) for x in rsi_cross_np.tolist()],
    }
    if rc_on:
        series.update({
            "lmr_rsi_cross_ok": [_jsonable(x) for x in rc_ok_np.tolist()],
            "lmr_rsi_cross_shade_on": [_jsonable(x) for x in rc_shade_np.tolist()],
            "lmr_rsi_cross_spread": [_jsonable(x) for x in rc_spread_np.tolist()],
            "lmr_rsi_cross_up_event": [_jsonable(x) for x in rc_up_np.tolist()],
            "lmr_rsi_cross_down_event": [_jsonable(x) for x in rc_down_np.tolist()],
            "lmr_rsi_fast_value": [_jsonable(x) for x in rc_fast_v.tolist()],
            "lmr_rsi_fast_ma": [_jsonable(x) for x in rc_fast_ma.tolist()],
            "lmr_rsi_fast_bb_upper": [_jsonable(x) for x in rc_fast_bu.tolist()],
            "lmr_rsi_fast_bb_lower": [_jsonable(x) for x in rc_fast_bl.tolist()],
            "lmr_rsi_slow_value": [_jsonable(x) for x in rc_slow_v.tolist()],
            "lmr_rsi_slow_ma": [_jsonable(x) for x in rc_slow_ma.tolist()],
            "lmr_rsi_slow_bb_upper": [_jsonable(x) for x in rc_slow_bu.tolist()],
            "lmr_rsi_slow_bb_lower": [_jsonable(x) for x in rc_slow_bl.tolist()],
        })

    def _count(x: np.ndarray) -> int:
        return int(np.count_nonzero(x > 0.5)) if x.size else 0

    def _ms_to_iso(ms_val: int) -> str:
        from datetime import datetime, timezone
        return datetime.fromtimestamp(ms_val / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    gate_bars = _count(gate_np)
    macd_ok_bars = _count(macd_ok_np)
    rsi_ok_bars = _count(rsi_above_np)
    rc_ok_bars = _count(rc_ok_np) if rc_on else 0
    cross_events: List[Dict[str, Any]] = []
    for i in np.flatnonzero(rsi_cross_np > 0.5):
        i = int(i)
        cross_events.append({
            "bar": i,
            "time": int(t[i]),
            "value": _jsonable(rsi_v[i]),
            "prev_value": _jsonable(rsi_v[i - 1]) if i > 0 else None,
            "level": _jsonable(r_lvl),
        })

    # ✅ LMR-RSI-CROSS1 — التظليل الأصفر (إحداثيات فترات RSI_fast > RSI_slow)
    # وأحداث التقاطع الصاعد/الهابط ووصف خطوط الرسم للفرونت إند
    rsi_cross_shaded_zones: List[Dict[str, Any]] = []
    rsi_cross_up_events: List[Dict[str, Any]] = []
    rsi_cross_down_events: List[Dict[str, Any]] = []
    rsi_cross_lines: List[Dict[str, Any]] = []
    if rc_on:
        _rcf_lbl = str(rc_fast_res.get("label") or rsi_cross_fast_timeframe)
        _rcs_lbl = str(rc_slow_res.get("label") or rsi_cross_slow_timeframe)
        _rcf_disp = "1H" if _rcf_lbl == "60" else _rcf_lbl
        _rcs_disp = _rcs_lbl
        _zone_lbl = f"RSI {_rcf_disp} ({rc_f_p}/{rc_f_m}/{rc_f_bb:g}) > RSI {_rcs_disp} ({rc_s_p}/{rc_s_m}/{rc_s_bb:g}) > {r_lvl:g}"
        _zone_lbl_ar = f"تظليل أصفر: RSI {_rcf_disp} الحي ({rc_f_p}/{rc_f_m}/{rc_f_bb:g}) فوق RSI {_rcs_disp} الحي ({rc_s_p}/{rc_s_m}/{rc_s_bb:g}) وكلاهما فوق {r_lvl:g}"
        rc_seg_on = False
        rc_seg_start = -1
        for i in range(N):
            on = bool(rc_shade_np[i] > 0.5)
            if on and not rc_seg_on:
                rc_seg_on = True
                rc_seg_start = i
            elif (not on) and rc_seg_on:
                rc_seg_on = False
                st_ms = int(t[rc_seg_start])
                en_ms = int(t[i - 1])
                rsi_cross_shaded_zones.append({
                    "start_bar": int(rc_seg_start),
                    "end_bar": int(i - 1),
                    "start_time": st_ms,
                    "end_time": en_ms,
                    "start_time_sec": int(st_ms // 1000),
                    "end_time_sec": int(en_ms // 1000),
                    "start_iso": _ms_to_iso(st_ms),
                    "end_iso": _ms_to_iso(en_ms),
                    "bars": int(i - rc_seg_start),
                    "color": rc_shade_color,
                    "border_color": "#FFD700",
                    "label": _zone_lbl,
                    "label_ar": _zone_lbl_ar,
                })
        if rc_seg_on:
            st_ms = int(t[rc_seg_start])
            en_ms = int(t[N - 1])
            rsi_cross_shaded_zones.append({
                "start_bar": int(rc_seg_start),
                "end_bar": int(N - 1),
                "start_time": st_ms,
                "end_time": en_ms,
                "start_time_sec": int(st_ms // 1000),
                "end_time_sec": int(en_ms // 1000),
                "start_iso": _ms_to_iso(st_ms),
                "end_iso": _ms_to_iso(en_ms),
                "bars": int(N - rc_seg_start),
                "color": rc_shade_color,
                "border_color": "#FFD700",
                "label": _zone_lbl,
                "label_ar": _zone_lbl_ar,
            })

        for i in np.flatnonzero(rc_up_np > 0.5):
            i = int(i)
            tm = int(t[i])
            rsi_cross_up_events.append({
                "bar": i,
                "time": tm,
                "time_sec": int(tm // 1000),
                "iso": _ms_to_iso(tm),
                "fast_value": _jsonable(rc_fast_v[i]),
                "slow_value": _jsonable(rc_slow_v[i]),
                "prev_fast_value": _jsonable(rc_fast_v[i - 1]) if i > 0 else None,
                "prev_slow_value": _jsonable(rc_slow_v[i - 1]) if i > 0 else None,
            })
        for i in np.flatnonzero(rc_down_np > 0.5):
            i = int(i)
            tm = int(t[i])
            rsi_cross_down_events.append({
                "bar": i,
                "time": tm,
                "time_sec": int(tm // 1000),
                "iso": _ms_to_iso(tm),
                "fast_value": _jsonable(rc_fast_v[i]),
                "slow_value": _jsonable(rc_slow_v[i]),
                "prev_fast_value": _jsonable(rc_fast_v[i - 1]) if i > 0 else None,
                "prev_slow_value": _jsonable(rc_slow_v[i - 1]) if i > 0 else None,
            })

        rsi_cross_lines = [
            {
                "id": "rsi_fast_value",
                "column": "ind_lmr_rsi_fast_value",
                "label": f"RSI {_rcf_disp} ({rc_f_p}/{rc_f_m}/{rc_f_bb:g}) Live",
                "label_ar": f"RSI {_rcf_disp} الحي ({rc_f_p}/{rc_f_m}/{rc_f_bb:g})",
                "pane": "rsi_cross",
                "color": "#FFD700",
                "line_width": 2,
                "line_style": "solid",
                "primary": True,
            },
            {
                "id": "rsi_fast_ma",
                "column": "ind_lmr_rsi_fast_ma",
                "label": f"RSI {_rcf_disp} MA ({rc_f_m})",
                "label_ar": f"متوسط RSI {_rcf_disp} ({rc_f_m})",
                "pane": "rsi_cross",
                "color": "#FFA500",
                "line_width": 1,
                "line_style": "dashed",
                "primary": False,
            },
            {
                "id": "rsi_slow_value",
                "column": "ind_lmr_rsi_slow_value",
                "label": f"RSI {_rcs_disp} ({rc_s_p}/{rc_s_m}/{rc_s_bb:g}) Live",
                "label_ar": f"RSI {_rcs_disp} الحي ({rc_s_p}/{rc_s_m}/{rc_s_bb:g})",
                "pane": "rsi_cross",
                "color": "#A855F7",
                "line_width": 2,
                "line_style": "solid",
                "primary": True,
            },
            {
                "id": "rsi_slow_ma",
                "column": "ind_lmr_rsi_slow_ma",
                "label": f"RSI {_rcs_disp} MA ({rc_s_m})",
                "label_ar": f"متوسط RSI {_rcs_disp} ({rc_s_m})",
                "pane": "rsi_cross",
                "color": "#C084FC",
                "line_width": 1,
                "line_style": "dashed",
                "primary": False,
            },
        ]

    # فترات فتح البوابة (للرسم — شرائح مدمجة)
    gate_intervals: List[Dict[str, Any]] = []
    g_on = False
    seg_start = -1
    for i in range(N):
        on = bool(gate_np[i] > 0.5)
        if on and not g_on:
            g_on = True
            seg_start = i
        elif (not on) and g_on:
            g_on = False
            gate_intervals.append({
                "start_bar": int(seg_start), "start_time": int(t[seg_start]),
                "end_bar": int(i - 1), "end_time": int(t[i - 1]),
            })
    if g_on:
        gate_intervals.append({
            "start_bar": int(seg_start), "start_time": int(t[seg_start]),
            "end_bar": int(N - 1), "end_time": int(t[N - 1]),
        })

    def _fv(arr: np.ndarray) -> Optional[int]:
        nz = np.flatnonzero(~np.isnan(arr))
        return int(nz[0]) if nz.size else None

    rsi_fv = _fv(rsi_v)
    meta = {
        "engine": LMR_GATES_ENGINE_NAME,
        "spec": LMR_GATES_SPEC,
        "strategy_ar_name": LMR_STRATEGY_AR_NAME,
        "bars": N,
        "time_from": int(t[0]) if N else None,
        "time_to": int(t[-1]) if N else None,
        "base_step_ms": base_step,
        "instances": [
            {
                "role": "macd_upper",
                "timeframe": u_res.get("label"),
                "fast": u_f, "slow": u_s, "signal": u_g,
                "htf_bars": int(u_bc.size),
                "warmup_real_bars": int(_u_wb),
                "warmup_source": ("real-candles" if _u_wr else "base-aggregation"),
                "first_valid_index": (up_fv if up_fv >= 0 else None),
                "first_valid_time": (int(t[up_fv]) if 0 <= up_fv < N else None),
            },
            {
                "role": "macd_lower",
                "timeframe": l_res.get("label"),
                "fast": l_f, "slow": l_s, "signal": l_g,
                "htf_bars": int(l_bc.size),
                "warmup_real_bars": int(l_wb),
                "warmup_source": ("real-candles" if l_wr else "base-aggregation"),
                "first_valid_index": (lo_fv if lo_fv >= 0 else None),
                "first_valid_time": (int(t[lo_fv]) if 0 <= lo_fv < N else None),
            },
            {
                "role": "rsi",
                "timeframe": r_res.get("label"),
                "period": r_p, "ma_length": r_m, "bb_std": r_bb,
                "level": _jsonable(r_lvl),
                "htf_bars": int(l_bc.size),
                "warmup_real_bars": int(l_wb),
                "warmup_source": ("real-candles" if l_wr else "base-aggregation"),
                "first_valid_index": rsi_fv,
                "first_valid_time": (int(t[rsi_fv]) if rsi_fv is not None and rsi_fv < N else None),
            },
        ],
        "htf_mode": htf_mode_n,
        "projection": (
            "live — الشريط النامي مرئي (قيمة الدلو الجاري بإغلاق شمعة الدقيقة "
            "الحالية — مثل TV الحي · سببي بلا استشراف لكن يعيد الرسم)"
            if live_mode else
            "causal — آخر شريط HTF مكتمل فقط (confirmed · بلا استشراف)"),
        "macd_formula": "ta.macd — line=EMA(fast)−EMA(slow) · signal=EMA(line) · بذرة SMA",
        "rsi_formula": "Wilder ببذرة SMA · ma=EMA(ma_length) · بولنجر bb_std (شفافية)",
        "warmup_days_requested": warm_days,
        "warmup_policy": (
            "fail-closed — القيم الغائبة (إحماء) تحجب البوابة حتى جاهزيتها"
            if not warmup_neutral else "warmup-neutral"),
        "conditions": {
            "macd_ok": f"MACD({u_res.get('label')} {u_f}/{u_s}/{u_g}).line > MACD({l_res.get('label')} {l_f}/{l_s}/{l_g}).line — حي",
            "rsi_ok": f"RSI({r_res.get('label')} {r_p}/{r_m}/{r_bb:g}) > {r_lvl:g} — اختراق صعودي باقٍ فوق المستوى — حي",
        },
        "counts": {
            "gate_bars": gate_bars,
            "macd_ok_bars": macd_ok_bars,
            "rsi_ok_bars": rsi_ok_bars,
            "rsi_cross_ups": len(cross_events),
            "gate_intervals": len(gate_intervals),
        },
        "cross_events": cross_events,
        "gate_intervals": gate_intervals,
        "params_echo": {
            "macd_upper_timeframe": u_res.get("label"),
            "macd_upper_fast": u_f, "macd_upper_slow": u_s,
            "macd_upper_signal": u_g,
            "macd_lower_timeframe": l_res.get("label"),
            "macd_lower_fast": l_f, "macd_lower_slow": l_s,
            "macd_lower_signal": l_g,
            "macd_require_positive": _m_req_pos,
            "macd_require_above_signal": _m_req_sig,
            "rsi_timeframe": r_res.get("label"),
            "rsi_period": r_p, "rsi_ma_length": r_m,
            "rsi_bb_std": r_bb, "rsi_level": _jsonable(r_lvl),
            "htf_mode": htf_mode_n,
            "warmup_days": warm_days,
            "source": str(source or "close"),
        },
    }
    if rc_on:
        rcf_fv = _fv(rc_fast_v)
        rcs_fv = _fv(rc_slow_v)
        _rcf_lbl = str(rc_fast_res.get("label") or rsi_cross_fast_timeframe)
        _rcs_lbl = str(rc_slow_res.get("label") or rsi_cross_slow_timeframe)
        _rcf_disp = "1H" if _rcf_lbl == "60" else _rcf_lbl
        meta["instances"].extend([
            {
                "role": "rsi_cross_fast",
                "timeframe": _rcf_lbl,
                "display_timeframe": _rcf_disp,
                "period": rc_f_p, "ma_length": rc_f_m, "bb_std": rc_f_bb,
                "htf_bars": rc_f_bc_size,
                "warmup_real_bars": int(rc_f_wb),
                "warmup_source": ("real-candles" if rc_f_wr else "base-aggregation"),
                "first_valid_index": rcf_fv,
                "first_valid_time": (int(t[rcf_fv]) if rcf_fv is not None and rcf_fv < N else None),
            },
            {
                "role": "rsi_cross_slow",
                "timeframe": _rcs_lbl,
                "display_timeframe": _rcs_lbl,
                "period": rc_s_p, "ma_length": rc_s_m, "bb_std": rc_s_bb,
                "htf_bars": rc_s_bc_size,
                "warmup_real_bars": int(rc_s_wb),
                "warmup_source": ("real-candles" if rc_s_wr else "base-aggregation"),
                "first_valid_index": rcs_fv,
                "first_valid_time": (int(t[rcs_fv]) if rcs_fv is not None and rcs_fv < N else None),
            },
        ])
        meta["conditions"]["rsi_cross_ok"] = (
            f"RSI({_rcf_disp} {rc_f_p}/{rc_f_m}/{rc_f_bb:g}) > "
            f"RSI({_rcs_lbl} {rc_s_p}/{rc_s_m}/{rc_s_bb:g}) — حي (دخول + خروج فوري عند الكسر)"
        )
        meta["counts"]["rsi_cross_ok_bars"] = rc_ok_bars
        meta["counts"]["rsi_cross_shaded_zones"] = len(rsi_cross_shaded_zones)
        meta["counts"]["rsi_cross_up_events"] = len(rsi_cross_up_events)
        meta["counts"]["rsi_cross_down_events"] = len(rsi_cross_down_events)
        meta["rsi_cross_enabled"] = True
        meta["rsi_cross_shaded_zones"] = rsi_cross_shaded_zones
        meta["rsi_cross_up_events"] = rsi_cross_up_events
        meta["rsi_cross_down_events"] = rsi_cross_down_events
        meta["rsi_cross_lines"] = rsi_cross_lines
        meta["params_echo"].update({
            "rsi_cross_enabled": True,
            "rsi_cross_fast_timeframe": _rcf_lbl,
            "rsi_cross_fast_period": rc_f_p,
            "rsi_cross_fast_ma_length": rc_f_m,
            "rsi_cross_fast_bb_std": rc_f_bb,
            "rsi_cross_slow_timeframe": _rcs_lbl,
            "rsi_cross_slow_period": rc_s_p,
            "rsi_cross_slow_ma_length": rc_s_m,
            "rsi_cross_slow_bb_std": rc_s_bb,
            "rsi_cross_shade_color": rc_shade_color,
        })
    return {
        "name": "LMR Gates — بوابة MACD الحية (3D فوق 1D) + RSI الحية فوق 50",
        "engine": LMR_GATES_ENGINE_NAME,
        "spec": LMR_GATES_SPEC,
        "strategy_ar_name": LMR_STRATEGY_AR_NAME,
        "bars": N,
        "time_from": int(t[0]) if N else None,
        "time_to": int(t[-1]) if N else None,
        "series": series,
        "signals": [],
        "meta": meta,
        "notes": "LMR-GATES1 (محرك معزول — إضافة تسجيل فقط): بوابة الدخول "
                 "الحية «MACD(3D 5/11/4) فوق MACD(1D 12/26/4) ∧ RSI(1D "
                 "10/14/2) فوق 50» بقيم حية لا تعتمد الإغلاق (الشريط النامي "
                 "لليوم/دلو 3D مرئي ومحدّث بإغلاق كل شمعة دقيقة — LIVE1 مثل "
                 "TradingView الحي). الإحماء بشموع 1D/3D حقيقية قبل النافذة "
                 "(سياق محرك الباك-تست · warmup_days) والإحماء فشل-إغلاق. "
                 "العمود الأساسي: ind_lmr_gate (بوابة) · الشفافية "
                 "ind_lmr_macd_ok/ind_lmr_rsi_ok/ind_lmr_rsi_cross_up · قيم "
                 "الرسم ind_lmr_macd_upper/lower_* و ind_lmr_rsi_*.",
    }


def _failed_result(reason: str) -> Dict[str, Any]:
    """نتيجة فشل-إغلاق — البوابة مغلقة (قيم فارغة) مع سبب واضح."""
    return {
        "name": "LMR Gates — بوابة MACD الحية (3D فوق 1D) + RSI الحية فوق 50",
        "engine": LMR_GATES_ENGINE_NAME,
        "spec": LMR_GATES_SPEC,
        "strategy_ar_name": LMR_STRATEGY_AR_NAME,
        "bars": 0,
        "time_from": None,
        "time_to": None,
        "series": {"lmr_gate": [], "lmr_macd_ok": [], "lmr_rsi_ok": [],
                   "lmr_rsi_cross_up": [], "lmr_rsi_above": []},
        "signals": [],
        "meta": {"engine": LMR_GATES_ENGINE_NAME, "spec": LMR_GATES_SPEC,
                 "failed": True, "reason": reason,
                 "warmup_policy": "fail-closed"},
        "notes": f"فشل-إغلاق: {reason} — البوابة مغلقة.",
    }


# ---------------------------------------------------------------------------
# التسجيل الذاتي كمؤشر منفصل — lmr_gates
# (يُستورد مرة واحدة من app/services/indicators/__init__.py — نمط B9)
# ---------------------------------------------------------------------------
def _register_lmr_gates_indicator() -> None:
    try:
        from .base import BaseIndicator, IndicatorResult, IndicatorType
        from .registry import IndicatorRegistry
        import pandas as pd

        class LmrGatesIndicator(BaseIndicator):
            """بوابة MACD الحية + RSI الحية (LMR-GATES1)."""

            @classmethod
            def get_required_columns(cls):
                return ["open", "high", "low", "close"]

            @classmethod
            def get_default_params(cls):
                return {
                    "macd_upper_timeframe": "3D",
                    "macd_upper_fast": 5, "macd_upper_slow": 11,
                    "macd_upper_signal": 4,
                    "macd_lower_timeframe": "1D",
                    "macd_lower_fast": 12, "macd_lower_slow": 26,
                    "macd_lower_signal": 4,
                    "rsi_timeframe": "1D", "rsi_period": 10,
                    "rsi_ma_length": 14, "rsi_bb_std": 2.0,
                    "rsi_level": 50.0,
                    "htf_mode": "live",
                }

            def calculate(self, data: pd.DataFrame) -> IndicatorResult:
                from .overlay_columns import config_to_overlay_params
                conv = config_to_overlay_params({
                    "name": "lmr_gates",
                    "params": dict(self.params or {}),
                }) or {"lmr_gates": {}}
                params = conv.get("lmr_gates") or {}
                res = lmr_gates(data, **params)
                values = res["series"].get("lmr_gate") or [0.0] * len(data)
                series = pd.Series(values, index=data.index, dtype=object)
                return IndicatorResult(
                    name=self.name,
                    values=series,
                    signals=None,
                    metadata={
                        "engine": LMR_GATES_ENGINE_NAME,
                        "overlay": "lmr_gates",
                        "primary_column": "ind_lmr_gate",
                        "available_columns": sorted(res["series"].keys()),
                    },
                )

        IndicatorRegistry.register(
            "lmr_gates",
            display_name="LMR Gates — بوابة MACD الحية (3D>1D) + RSI فوق 50",
            description="بوابة دخول حية (لا تعتمد الإغلاق — LIVE1): MACD(3D "
                        "5/11/4) فوق MACD(1D 12/26/4) (مقارنة قيم عابرة "
                        "للفريمات على الخط الحي) ∧ RSI اليومي 1D (10/14/2) فوق "
                        "مستوى 50 باختراق صعودي باقٍ — الشريط النامي مرئي "
                        "ومحدّث بإغلاق كل شمعة دقيقة (مثل TradingView الحي) "
                        "والإحماء بشموع حقيقية قبل النافذة وفشل-إغلاق. "
                        "العمود الأساسي: ind_lmr_gate.",
            category=IndicatorType.MOMENTUM,
        )(LmrGatesIndicator)

        info = IndicatorRegistry._indicators.get("lmr_gates")
        if info is not None:
            IndicatorRegistry._indicators.setdefault("lmr", info)
            IndicatorRegistry._indicators.setdefault("macd_rsi_live", info)
    except Exception:  # pragma: no cover — التسجيل لا يعطل المحرك أبداً
        logging.getLogger(__name__).exception(
            "LMR Gates indicator registration failed")


_register_lmr_gates_indicator()
