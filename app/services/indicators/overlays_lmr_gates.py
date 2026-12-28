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
    "set_lmr_zz_pivot_context",
    "clear_lmr_zz_pivot_context",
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
# ✅ RSI-HOLD-ZZ1 — سياق أشرطة تأكيد محاور الزقزاق (confirmed_at_bar):
# يضبطه compute_overlays قبل حساب lmr_gates عند تفعيل الإمساك ويمسحه
# بعدها دائماً (try/finally — لا حالة متسربة)، بنفس نمط سياق HTF أعلاه.
# المصدر: محرك الزقزاق المفعّل في نفس التكوين (مثال الكمومية EMA على
# structure_resolution 15m) — «زقزاق جديد تكوّن» = شمعة تأكيد محور مؤكد.
# ---------------------------------------------------------------------------
_LMR_ZZ_PIVOT_CONTEXT: Dict[str, Any] = {"bars": None, "source": None}


def set_lmr_zz_pivot_context(pivot_confirmed_bars: Any, source: Any = None) -> None:
    """تسجيل أشرطة تأكيد محاور الزقزاق (يستدعيه compute_overlays).

    pivot_confirmed_bars: قائمة أشرطة الشموع الأساسية التي تأكد عندها محور
    زقزاق (pivots[].confirmed_at_bar من محرك الزقزاق — سببي بلا استشراف).
    source: اسم محرك الزقزاق المصدر (للشفافية في الميتا).
    """
    _LMR_ZZ_PIVOT_CONTEXT["bars"] = list(pivot_confirmed_bars or [])
    _LMR_ZZ_PIVOT_CONTEXT["source"] = source


def clear_lmr_zz_pivot_context() -> None:
    """إفراغ سياق محاور الزقزاق — يستدعيه compute_overlays في finally دائماً."""
    _LMR_ZZ_PIVOT_CONTEXT["bars"] = None
    _LMR_ZZ_PIVOT_CONTEXT["source"] = None


def _truthy_param(raw: Any) -> bool:
    """تفسير قيمة باراميتر JSON كتفعيل (true · 1 · "true" · "1" · "yes" · "on")."""
    if raw is None or raw is False:
        return False
    if raw is True:
        return True
    if isinstance(raw, str):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(raw, (int, float)):
        return float(raw) != 0.0
    return False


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
    *,
    tv_jan1_multiday: bool = False,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, bool, int]:
    """سلسلة دلاء الفريم الأعلى (الإحماء الحقيقي أولاً ثم تجميع القاعدة).

    يرجع (starts, close_times, close_values, warmup_real, warmup_bars) حيث:
      · الدلاء المعروضة قبل t[0] من شموع حقيقية (سياق محرك الباك-تست) —
        القيم مغلقة تاريخياً (لا استشراف).
      · دلاء النافذة (كل دلو يتقاطع مع نافذة القاعدة) مبنية من شموع القاعدة
        نفسها (اتساق مضمون مع إطار الباك-تست — بلا تلفيق).
      · tv_jan1_multiday=True تُفعَّل حصرياً لـ RSI 3D لمطابقة تقويم TradingView (1 يناير UTC)
        مع إبقاء الماكدات 2D/3D على تقويم بايننس Epoch لتطابق 100% مع المحرك الحي.
    """
    step = int(res.get("step_ms") or 0)
    _is_multiday = (
        res.get("kind") == "fixed"
        and step > 86_400_000
        and (step % 86_400_000 == 0)
    )
    if tv_jan1_multiday and _is_multiday and t.size > 0:
        from .overlays_macd_matrix_mtf import tv_multiday_buckets_np
        _tv_st, _tv_cl = tv_multiday_buckets_np(t, max(1, step // 86_400_000))
        _uniq, _first_idx = np.unique(_tv_st, return_index=True)
        starts_i = _uniq.astype(np.int64)
        closes_t = _tv_cl[_first_idx].astype(np.int64)
        _order = np.argsort(_tv_st, kind="stable")
        _ks = _tv_st[_order]
        _cs = c[_order]
        _bnds = np.flatnonzero(np.diff(_ks) != 0)
        _seg_ends = np.concatenate((_bnds, [_ks.size - 1]))
        bc = _cs[_seg_ends]
    else:
        starts_i, closes_t, _bo, _bh, _bl, bc = _build_htf_bars(t, o, h, l, c, res)
    warmup_bars = 0
    warmup_real = False
    t0_base = int(t[0])
    ctx_1d = _lmr_context_for("1D") if _is_multiday else None
    if _is_multiday and ctx_1d is not None:
        try:
            _d_rows: List[Tuple[int, float]] = []
            for cd in (ctx_1d if isinstance(ctx_1d, (list, tuple, np.ndarray)) else []):
                if not isinstance(cd, dict):
                    continue
                tm = cd.get("time")
                if tm is None:
                    continue
                try:
                    _t0 = int(tm)
                    if 0 < _t0 < 10**11:
                        _t0 *= 1000
                    _d_rows.append((_t0, float(cd.get("close") or 0.0)))
                except (TypeError, ValueError):
                    continue
            if _d_rows:
                _d_rows.sort(key=lambda x: x[0])
                _md_days = max(1, step // 86_400_000)
                _b_map: Dict[int, Tuple[int, float]] = {}
                if tv_jan1_multiday:
                    from .overlays_macd_matrix_mtf import tv_multiday_bucket_bounds_ms
                    for _t0, _cl in _d_rows:
                        _b, _b_end = tv_multiday_bucket_bounds_ms(_t0, _md_days)
                        if _b_end <= t0_base:
                            _b_map[_b] = (_b_end, _cl)
                else:
                    for _t0, _cl in _d_rows:
                        _b = (_t0 // step) * step
                        _b_end = _b + step
                        if _b_end <= t0_base:
                            _b_map[_b] = (_b_end, _cl)
                if _b_map:
                    _first_i = int(starts_i[0]) if starts_i.size else None
                    pre_starts = [b for b in sorted(_b_map) if _first_i is None or b < _first_i]
                    if pre_starts:
                        pre_close_ts = [_b_map[b][0] for b in pre_starts]
                        pre_closes = [_b_map[b][1] for b in pre_starts]
                        warmup_real = True
                        warmup_bars = len(pre_starts)
                        starts_all = np.concatenate([
                            np.asarray(pre_starts, dtype=np.int64), starts_i])
                        close_t_all = np.concatenate([
                            np.asarray(pre_close_ts, dtype=np.int64),
                            closes_t])
                        bc_all = np.concatenate([
                            np.asarray(pre_closes, dtype=float), bc])
                        return starts_all, close_t_all, bc_all, True, warmup_bars
        except Exception:  # noqa: BLE001
            logger.warning("LMR: تعذر بناء إحماء %s من 1D بمرساة TV — الفالباك للسياق المباشر",
                           res.get("label"), exc_info=True)

    ctx = _lmr_context_for(str(res.get("label")))
    if ctx is None:
        return starts_i, closes_t, bc, False, 0
    try:
        pre_starts: List[int] = []
        pre_closes: List[float] = []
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


def _sma_series(arr: np.ndarray, period: int) -> np.ndarray:
    """متوسط حسابي بسيط SMA(period) — مطابق لـ ta.sma في CM_Ult_MacD_MTF على TradingView."""
    n = int(arr.size)
    out = np.full(n, np.nan, dtype=float)
    p = max(1, int(period))
    if n < p:
        return out
    csum = np.cumsum(np.where(np.isnan(arr), 0.0, arr))
    nan_cnt = np.cumsum(np.isnan(arr).astype(np.int64))
    idx = np.arange(p - 1, n)
    prev_sum = np.where(idx >= p, csum[idx - p], 0.0)
    prev_nan = np.where(idx >= p, nan_cnt[idx - p], 0)
    win_nan = nan_cnt[idx] - prev_nan
    out[idx] = np.where(win_nan == 0, (csum[idx] - prev_sum) / float(p), np.nan)
    return out


def _live_macd_projection(
    t: np.ndarray, c: np.ndarray, base_step: int,
    starts: np.ndarray, close_t: np.ndarray, bc: np.ndarray,
    fast: int, slow: int, signal: int,
    live_mode: bool,
    signal_ma_type: str = "sma",
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """MACD على سلسلة الفريم الأعلى + الإسقاط الحي على شموع القاعدة.

    ✅ TV-MACD-SMA-SIG1: الافتراضي signal_ma_type="sma" (مطابق 100% لمؤشر
    CM_Ult_MacD_MTF على TradingView حيث خط الإشارة = ta.sma(macd, signal)).
    يدعم أيضاً "ema" كخيار مرن عند تمريره صراحةً.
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
    use_sma = str(signal_ma_type or "sma").strip().lower() != "ema"
    sig_p = max(1, int(signal))
    if first_line is not None:
        if use_sma:
            sub = _sma_series(line_h[first_line:], sig_p)
        else:
            sub = _ema_seeded(line_h[first_line:], sig_p)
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
        a_f = 2.0 / (fast + 1.0)
        a_s = 2.0 / (slow + 1.0)
        line_dev = (a_f * c + (1.0 - a_f) * seed_f) \
            - (a_s * c + (1.0 - a_s) * seed_s)
        ok_line = prev_ok & ~np.isnan(line_dev)

        if use_sma:
            if sig_p == 1:
                sig_dev = line_dev
                ok_sig = ok_line
            else:
                # مجموع آخر (sig_p - 1) قيم line_h مكتملة حتى الدلو السابق kp
                prev_win = sig_p - 1
                prev_sum_h = np.full(M, np.nan, dtype=float)
                if first_line is not None and M > first_line + prev_win - 1:
                    _lh_sub = line_h[first_line:]
                    _sma_prev = _sma_series(_lh_sub, prev_win)
                    prev_sum_h[first_line:] = _sma_prev * float(prev_win)
                seed_sum = np.where(prev_ok, prev_sum_h[kp], np.nan)
                sig_dev = (line_dev + seed_sum) / float(sig_p)
                ok_sig = ok_line & ~np.isnan(seed_sum)
        else:
            seed_g = np.where(prev_ok, sig_h[kp], np.nan)
            a_g = 2.0 / (sig_p + 1.0)
            sig_dev = a_g * line_dev + (1.0 - a_g) * seed_g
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
    macd_signal_ma_type: str = "sma",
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
    # ✅ RSI-HOLD-ZZ1 (طلب صاحب القرار 2026-12-13): إمساك إشارة RSI الصفراء
    #   حتى تكوّن زقزاق جديد — الإشارة الصادرة لا تُلغى لحظياً عند انقلاب
    #   أي شرط لحظي (تقاطع/٥٠/MA) بل تبقى مفعّلة (تظليل أصفر + سماح بالدخول
    #   من جهة RSI) ما دام الزقزاق القادم لم يتكوّن بعد؛ وتُبطَل فقط عند
    #   شمعة تأكيد محور زقزاق جديد (confirmed_at_bar من محرك الزقزاق
    #   المفعّل في التكوين — يُضخ عبر set_lmr_zz_pivot_context). باقي شروط
    #   التكوين (المنطقة/الرصة/الماكدات/خط الترند...) تُقيّم لحظياً كما هي.
    #   معطّل افتراضياً (None/False) = السلوك التاريخي بت-بت حرفياً.
    rsi_cross_hold_until_zz_pivot: Any = None,
    htf_mode: Any = "live",
    warmup_days: int = 180,
    source: str = "close",
    warmup_neutral: bool = False,
    # ✅ MACD-EXIT1 — ماكدا الخروج (اختياري · معطّل افتراضياً):
    #   MACD(4h 12/26/4) و MACD(1h 12/26/4) — إن صار الخطان سلبيين معاً
    #   (كلٌّ تحت خط إشارته — بغض النظر عن الصفر) لمدة exit_macd_neg_bars
    #   شمعة متتالية (دقيقتان افتراضياً على فريم الدقيقة) تُشعل سلسلة
    #   lmr_exit_macd_neg_hit=1 (العمود
    #   ind_lmr_exit_macd_neg_hit) لقواعد الخروج exit_rules — دون أي مساس
    #   بالبوابة التاريخية بت-بت عند غياب التفعيل (False افتراضياً).
    #   قيم الرسم: lmr_exit_macd_4h_* و lmr_exit_macd_1h_* (خط/إشارة/هيست)
    #   بجانب ماكدي البوابة 3D/1D — نفس عقد الإسقاط الحي LIVE1.
    exit_macd_enabled: bool = False,
    exit_macd_1_timeframe: Any = "4h",
    exit_macd_1_fast: int = 12,
    exit_macd_1_slow: int = 26,
    exit_macd_1_signal: int = 4,
    exit_macd_2_timeframe: Any = "1h",
    exit_macd_2_fast: int = 12,
    exit_macd_2_slow: int = 26,
    exit_macd_2_signal: int = 4,
    exit_macd_neg_bars: int = 2,
    # ✅ LMR-ENTRY-MACD1 — ماكدا الدخول الجديدان (اختياري · معطّل افتراضياً):
    #   MACD(4h 12/26/4) و MACD(1h 12/26/4) — إن كان الخطان إيجابيين معاً
    #   (كلٌّ فوق خط إشارته — بغض النظر عن الصفر) تُكمَل بقية فحوص البوابة
    #   والشروط الباقية ويكون شراء؛
    #   وإن لم يكونا إيجابيين (سلبيين معاً أو متعاكسين أو غير جاهزين بعد)
    #   تُغلق البوابة فلا يدخل شراء — دون أي مساس بالبوابة التاريخية بت-بت
    #   عند غياب التفعيل (False افتراضياً). قيم الرسم: lmr_entry_macd_4h_*
    #   و lmr_entry_macd_1h_* (خط/إشارة/هيست) بجانب ماكدي البوابة 3D/1D
    #   وماكدي الخروج — نفس عقد الإسقاط الحي LIVE1.
    entry_macd_enabled: bool = False,
    entry_macd_1_timeframe: Any = "4h",
    entry_macd_1_fast: int = 12,
    entry_macd_1_slow: int = 26,
    entry_macd_1_signal: int = 4,
    entry_macd_2_timeframe: Any = "1h",
    entry_macd_2_fast: int = 12,
    entry_macd_2_slow: int = 26,
    entry_macd_2_signal: int = 4,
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

    def _htf(res: Dict[str, Any], *, tv_jan1_multiday: bool = False) -> Tuple[np.ndarray, np.ndarray, np.ndarray, bool, int]:
        key = f"{res.get('label')}#tv" if tv_jan1_multiday else str(res.get("label"))
        if key not in series_cache:
            series_cache[key] = _build_htf_series(t, o, h, l, c, res, tv_jan1_multiday=tv_jan1_multiday)
        return series_cache[key]

    u_starts, u_ct, u_bc, _u_wr, _u_wb = _htf(u_res)
    l_starts, l_ct, l_bc, _l_wr, l_wb = _htf(l_res)
    l_wr = _l_wr

    # الماكدان (خط/إشارة/هيستوغرام حية عند كل شمعة دقيقة)
    _sig_ma = str(macd_signal_ma_type or "sma").strip().lower()
    up_line, up_sig, up_hist, up_fv = _live_macd_projection(
        t, c, base_step, u_starts, u_ct, u_bc, u_f, u_s, u_g, live_mode, signal_ma_type=_sig_ma)
    lo_line, lo_sig, lo_hist, lo_fv = _live_macd_projection(
        t, c, base_step, l_starts, l_ct, l_bc, l_f, l_s, l_g, live_mode, signal_ma_type=_sig_ma)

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

    # -------------------------------------------------- MACD-EXIT1 (اختياري)
    # ماكدا الخروج: MACD(4h 12/26/4) و MACD(1h 12/26/4) بالإسقاط الحي
    # نفسه (LIVE1) — والشرط: الخطان سلبيان معاً (كلٌّ تحت خط إشارته —
    # بغض النظر عن الصفر) exit_macd_neg_bars شمعة متتالية ⇒
    # lmr_exit_macd_neg_hit=1 (عمود ind_lmr_exit_macd_neg_hit
    # الذي تقرأه قاعدة الخروج). المعطّل (False افتراضياً) = صفر حساب
    # إضافي وصفر سلاسل جديدة — البوابة التاريخية بت-بت لا تتغير إطلاقاً.
    ex_on = bool(exit_macd_enabled)
    ex1_res = _norm_tf(exit_macd_1_timeframe) if ex_on else None
    ex2_res = _norm_tf(exit_macd_2_timeframe) if ex_on else None
    ex1_f = _norm_num(exit_macd_1_fast, 12)
    ex1_s = _norm_num(exit_macd_1_slow, 26)
    ex1_g = _norm_num(exit_macd_1_signal, 4)
    ex2_f = _norm_num(exit_macd_2_fast, 12)
    ex2_s = _norm_num(exit_macd_2_slow, 26)
    ex2_g = _norm_num(exit_macd_2_signal, 4)
    ex_neg_bars = max(2, _norm_num(exit_macd_neg_bars, 2, lo=2, hi=1000))

    def _disp_label(lbl: Any) -> str:
        """تسمية عرض قانونية للسلاسل: '240'→'4h' · '60'→'1h' · '1D'→'1d'."""
        s = str(lbl or "")
        if s.isdigit():
            m = int(s)
            if m >= 60 and m % 60 == 0:
                return f"{m // 60}h"
            return f"{m}m"
        return s.lower()

    ex1_line = np.full(N, np.nan, dtype=float)
    ex1_sig = np.full(N, np.nan, dtype=float)
    ex1_hist = np.full(N, np.nan, dtype=float)
    ex2_line = np.full(N, np.nan, dtype=float)
    ex2_sig = np.full(N, np.nan, dtype=float)
    ex2_hist = np.full(N, np.nan, dtype=float)
    ex1_fv = -1
    ex2_fv = -1
    ex1_lbl = ""
    ex2_lbl = ""
    ex_neg_np = np.zeros(N, dtype=float)
    ex_run_np = np.zeros(N, dtype=float)
    ex_hit_np = np.zeros(N, dtype=float)
    ex1_bc_size = 0
    ex2_bc_size = 0
    ex1_wr = False
    ex1_wb = 0
    ex2_wr = False
    ex2_wb = 0

    if ex_on:
        for nm, info, raw in (
            ("exit_macd_1", ex1_res, exit_macd_1_timeframe),
            ("exit_macd_2", ex2_res, exit_macd_2_timeframe),
        ):
            if not info or info.get("kind") != "fixed" or not info.get("step_ms"):
                return _failed_result(f"فريم {nm} غير مفهوم ({raw!r})")
        if str(ex1_res.get("label")) == str(ex2_res.get("label")):
            return _failed_result(
                "فريما ماكدي الخروج متطابقان — يجب أن يختلفا (4h و 1h مثلاً)")
        ex1_lbl = _disp_label(ex1_res.get("label"))
        ex2_lbl = _disp_label(ex2_res.get("label"))
        e1_starts, e1_ct, e1_bc, ex1_wr, ex1_wb = _htf(ex1_res)
        e2_starts, e2_ct, e2_bc, ex2_wr, ex2_wb = _htf(ex2_res)
        ex1_bc_size = int(e1_bc.size)
        ex2_bc_size = int(e2_bc.size)
        ex1_line, ex1_sig, ex1_hist, ex1_fv = _live_macd_projection(
            t, c, base_step, e1_starts, e1_ct, e1_bc, ex1_f, ex1_s, ex1_g, live_mode, signal_ma_type=_sig_ma)
        ex2_line, ex2_sig, ex2_hist, ex2_fv = _live_macd_projection(
            t, c, base_step, e2_starts, e2_ct, e2_bc, ex2_f, ex2_s, ex2_g, live_mode, signal_ma_type=_sig_ma)
        # كلا الخطين سلبيين معاً — «سلبي» = خط الماكد تحت خط إشارته
        # (بغض النظر عن الصفر — نفس نمط ماكدي البوابة 3D/1D
        # و macd_require_above_signal). قيم صالحة فقط (الإحماء فشل-مغلق:
        # NaN لا يُشعل خروجاً أبداً — نفس عقد البوابة التاريخي).
        _ex_valid = (~np.isnan(ex1_line)) & (~np.isnan(ex2_line))
        _ex_sig_valid = (~np.isnan(ex1_sig)) & (~np.isnan(ex2_sig))
        ex_neg_np = (
            _ex_valid & _ex_sig_valid
            & (ex1_line < ex1_sig) & (ex2_line < ex2_sig)
        ).astype(float)
        # طول السلسلة المتتالية المنتهية عند كل شمعة (متجهي بلا حلقة —
        # cumsum مع تصفير عند الكسر: run[i] = عدد الدقائق المتتالية حتى i).
        if N:
            _csum = np.cumsum(ex_neg_np)
            _zeros_at = np.where(ex_neg_np <= 0, np.arange(N), -1)
            _last_zero = np.maximum.accumulate(_zeros_at)
            _off = np.where(
                _last_zero >= 0,
                _csum[np.clip(_last_zero, 0, N - 1)],
                0,
            )
            ex_run_np = (_csum - _off).astype(float)
        ex_hit_np = (ex_run_np >= float(ex_neg_bars)).astype(float)

    # -------------------------------------------------- LMR-ENTRY-MACD1 (اختياري)
    # ماكدا الدخول: MACD(4h 12/26/4) و MACD(1h 12/26/4) بالإسقاط الحي
    # نفسه (LIVE1) — والشرط: الخطان إيجابيان معاً (كلٌّ فوق خط إشارته —
    # بغض النظر عن الصفر) ⇒ lmr_entry_macd_ok=1
    # فتُكمَل بقية فحوص البوابة والشروط الباقية ويكون شراء؛ وإن لم يكونا
    # إيجابيين (سلبيين معاً أو متعاكسين) أو غير جاهزين بعد (إحماء) تُغلق
    # البوابة فلا شراء (فشل-إغلاق — NaN لا يفتح البوابة أبداً — نفس عقد
    # البوابة التاريخي). المعطّل (False افتراضياً) = صفر حساب إضافي وصفر
    # سلاسل جديدة — البوابة التاريخية بت-بت لا تتغير إطلاقاً.
    en_on = bool(entry_macd_enabled)
    en1_res = _norm_tf(entry_macd_1_timeframe) if en_on else None
    en2_res = _norm_tf(entry_macd_2_timeframe) if en_on else None
    en1_f = _norm_num(entry_macd_1_fast, 12)
    en1_s = _norm_num(entry_macd_1_slow, 26)
    en1_g = _norm_num(entry_macd_1_signal, 4)
    en2_f = _norm_num(entry_macd_2_fast, 12)
    en2_s = _norm_num(entry_macd_2_slow, 26)
    en2_g = _norm_num(entry_macd_2_signal, 4)

    en1_line = np.full(N, np.nan, dtype=float)
    en1_sig = np.full(N, np.nan, dtype=float)
    en1_hist = np.full(N, np.nan, dtype=float)
    en2_line = np.full(N, np.nan, dtype=float)
    en2_sig = np.full(N, np.nan, dtype=float)
    en2_hist = np.full(N, np.nan, dtype=float)
    en1_fv = -1
    en2_fv = -1
    en1_lbl = ""
    en2_lbl = ""
    en_ok_np = np.zeros(N, dtype=float)
    en1_bc_size = 0
    en2_bc_size = 0
    en1_wr = False
    en1_wb = 0
    en2_wr = False
    en2_wb = 0

    if en_on:
        for nm, info, raw in (
            ("entry_macd_1", en1_res, entry_macd_1_timeframe),
            ("entry_macd_2", en2_res, entry_macd_2_timeframe),
        ):
            if not info or info.get("kind") != "fixed" or not info.get("step_ms"):
                return _failed_result(f"فريم {nm} غير مفهوم ({raw!r})")
        if str(en1_res.get("label")) == str(en2_res.get("label")):
            return _failed_result(
                "فريما ماكدي الدخول متطابقان — يجب أن يختلفا (4h و 1h مثلاً)")
        en1_lbl = _disp_label(en1_res.get("label"))
        en2_lbl = _disp_label(en2_res.get("label"))
        # السلسلة مشتركة عبر كاش _htf — إن طابقا ماكدي الخروج (4h/1h) فتُعاد
        # نفس السلسلة بلا جلب/تجميع ثانٍ (فريم واحد = دلو واحد دائماً).
        y1_starts, y1_ct, y1_bc, en1_wr, en1_wb = _htf(en1_res)
        y2_starts, y2_ct, y2_bc, en2_wr, en2_wb = _htf(en2_res)
        en1_bc_size = int(y1_bc.size)
        en2_bc_size = int(y2_bc.size)
        en1_line, en1_sig, en1_hist, en1_fv = _live_macd_projection(
            t, c, base_step, y1_starts, y1_ct, y1_bc, en1_f, en1_s, en1_g, live_mode, signal_ma_type=_sig_ma)
        en2_line, en2_sig, en2_hist, en2_fv = _live_macd_projection(
            t, c, base_step, y2_starts, y2_ct, y2_bc, en2_f, en2_s, en2_g, live_mode, signal_ma_type=_sig_ma)
        # الخطان إيجابيان معاً — «إيجابي» = خط الماكد فوق خط إشارته
        # (بغض النظر عن الصفر — نفس نمط ماكدي البوابة 3D/1D
        # و macd_require_above_signal). قيم صالحة فقط (فشل-إغلاق: NaN لا يفتح).
        _en_valid = (~np.isnan(en1_line)) & (~np.isnan(en2_line))
        _en_sig_valid = (~np.isnan(en1_sig)) & (~np.isnan(en2_sig))
        en_ok_np = (
            _en_valid & _en_sig_valid
            & (en1_line > en1_sig) & (en2_line > en2_sig)
        ).astype(float)
        if warmup_neutral:
            en_ok_np = np.where(~_en_valid, 1.0, en_ok_np)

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
    # ✅ NEW-LISTING-GRACE2 (قرار المالك 2026-12-23): فريمات 1D و3D (≥ يومي)
    # تُتجاوز تلقائياً عند عدم تكوّنها بسبب حداثة الإدراج (بشرط تكوّن فريم 4h وإيجابيته):
    #   - إذا غاب 3D فقط بينما 1D متكوّن ← يُكتفى بشروط 1D الإلزامية.
    #   - إذا غاب 1D أيضاً بسبب حداثة الإدراج بينما 4h متكوّن وإيجابي ← يُتجاوز 1D/3D ويُكتفى بـ 4h وما دونه.
    _u_ms = int(u_res.get("step_ms") or 0) if isinstance(u_res, dict) else 0
    _l_ms = int(l_res.get("step_ms") or 0) if isinstance(l_res, dict) else 0
    if _u_ms > 86_400_000:
        _up_missing = np.isnan(up_line) | (np.isnan(up_sig) if _m_req_sig else False)
        _lo_ok = ~np.isnan(lo_line)
        if _m_req_pos:
            _lo_ok = _lo_ok & (lo_line > 0.0)
        if _m_req_sig:
            _lo_ok = _lo_ok & ~np.isnan(lo_sig) & (lo_line > lo_sig)
        _macd_ok_bool = _macd_ok_bool | (_up_missing & _lo_ok)
    if _l_ms >= 86_400_000:
        _lo_missing = np.isnan(lo_line) | (np.isnan(lo_sig) if _m_req_sig else False)
        if en_on:
            # إثبات تكوّن 4h و1h (صحة الجلب لا فشل API)
            _h4_ready = ~np.isnan(en1_line) & ~np.isnan(en1_sig) & (en_ok_np > 0.5)
            _macd_ok_bool = _macd_ok_bool | (_lo_missing & _h4_ready)
    macd_ok_np = _macd_ok_bool.astype(float)
    # ✅ LMR-RSI-MA1 + NEW-LISTING-GRACE2: إيجابية الـ RSI فوق الـ MA مع تجاوز RSI 1D / RSI_MA 1D
    # غير المتكوّن بعد بسبب حداثة الإدراج (بشرط تكوّن فريم 4h و1H RSI إثباتاً لصحة الجلب لا فشل API).
    _r_ms = int(r_res.get("step_ms") or 0) if isinstance(r_res, dict) else 0
    _h4_formed_mask = (~np.isnan(en1_line) & ~np.isnan(en1_sig)) if en_on else np.zeros(N, dtype=bool)
    if rc_on:
        _ma_vld = ~np.isnan(rc_fast_v) & ~np.isnan(rc_fast_ma) & ~np.isnan(rc_slow_v) & ~np.isnan(rc_slow_ma)
        _ma_ok_b = _ma_vld & (rc_fast_v > rc_fast_ma) & (rc_slow_v > rc_slow_ma)
        if _r_ms >= 86_400_000 and en_on:
            _slow_unformed = np.isnan(rc_slow_v) | np.isnan(rc_slow_ma)
            _fast_ok = ~np.isnan(rc_fast_v) & ~np.isnan(rc_fast_ma) & (rc_fast_v > rc_fast_ma)
            _ma_ok_b = _ma_ok_b | (_slow_unformed & _h4_formed_mask & _fast_ok)
            # عند غياب RSI 1D كلياً أو غياب MAه بسبب حداثة الإدراج، نكتفي بـ 1H RSI > 50 و1H RSI > MA
            _rc_grace = _slow_unformed & _h4_formed_mask & _fast_ok & (rc_fast_v > r_lvl)
            rc_ok_np = np.where(_rc_grace, 1.0, rc_ok_np)
        rsi_ma_ok_np = _ma_ok_b.astype(float)
    else:
        _ma_vld = ~np.isnan(rsi_v) & ~np.isnan(rsi_ma)
        _ma_ok_b = _ma_vld & (rsi_v > rsi_ma)
        if _r_ms >= 86_400_000 and en_on:
            _ma_ok_b = _ma_ok_b | ((~_ma_vld) & _h4_formed_mask)
        rsi_ma_ok_np = _ma_ok_b.astype(float)
    if warmup_neutral:
        rsi_ma_ok_np = np.where(~_ma_vld, 1.0, rsi_ma_ok_np)
    _rsi_abv_b = (
        ~np.isnan(rsi_v) & (rsi_v > r_lvl)
        & ((rsi_ma_ok_np > 0.5) if _r_req_ma else True)
    )
    if _r_ms >= 86_400_000 and en_on:
        if rc_on:
            _slow_unformed = np.isnan(rc_slow_v) | np.isnan(rc_slow_ma)
            _fast_abv = ~np.isnan(rc_fast_v) & (rc_fast_v > r_lvl) & ((rsi_ma_ok_np > 0.5) if _r_req_ma else True)
            _rsi_abv_b = _rsi_abv_b | (_slow_unformed & _h4_formed_mask & _fast_abv)
        else:
            _rsi_abv_b = _rsi_abv_b | (np.isnan(rsi_v) & _h4_formed_mask)
    rsi_above_np = _rsi_abv_b.astype(float)
    if warmup_neutral:
        # حياد الإحماء (غير افتراضي): القيم الغائبة لا تحجب — عقد mtf_gates
        miss = (np.isnan(up_line) | np.isnan(lo_line) | np.isnan(rsi_v))
        macd_ok_np = np.where(miss, 1.0, macd_ok_np)
        rsi_above_np = np.where(np.isnan(rsi_v), 1.0, rsi_above_np)

    # -------------------------------------------------- ✅ RSI-HOLD-ZZ1
    # إمساك إشارة RSI الصفراء حتى تكوّن زقزاق جديد (طلب صاحب القرار
    # 2026-12-13، مثال مرجعي: مهمة 10002536 — إشارة 2021-04-05 16:50 تظل
    # سارية حتى تتكوّن قمة الزقزاق التالية): الإشارة الصادرة (التظليل
    # الأصفر الكامل: التقاطع + كلاهما فوق 50 + كلاهما فوق MAه) لا تُلغى
    # لحظياً عند انقلاب أي شرط لحظي — تبقى مفعّلة (تظليل أصفر + فتح كل
    # مكونات RSI في البوابة: rc_ok وrsi_ma_ok وrsi_above) حتى شمعة تأكيد
    # محور زقزاق جديد (confirmed_at_bar — أشرطة تُضخ من محرك الزقزاق
    # المفعّل في التكوين عبر set_lmr_zz_pivot_context قبل هذا الحساب).
    # نافذة واحدة موحّدة للإشارة: تُولد عند أول تحقق لحظي كامل، وتموت
    # عند أول محور مؤكد بعدها (وإن تحقق الشرط اللحظي عند شمعة المحور
    # نفسها وُلدت إشارة جديدة فوراً — الزقزاق تكوّن ثم الإشارة الجديدة).
    # باقي شروط التكوين (المنطقة/الرصة/الماكدات/خط الترند...) تُقيّم
    # لحظياً كما هي — الإمساك من جهة RSI فقط. عند غياب التفعيل أو غياب
    # السياق: السلوك التاريخي بت-بت حرفياً (فشل صامت إلى اللحظي + تحذير).
    _rc_hold_on = bool(rc_on) and _truthy_param(rsi_cross_hold_until_zz_pivot)
    rc_hold_meta: Optional[Dict[str, Any]] = None
    if _rc_hold_on:
        _zz_bars_raw = _LMR_ZZ_PIVOT_CONTEXT.get("bars")
        _zz_src = _LMR_ZZ_PIVOT_CONTEXT.get("source")
        if _zz_bars_raw is None:
            # لا سياق إطلاقاً (لا محرك زقزاق محسوب في التكوين) — الإمساك
            # متعذر: سلوك لحظي بت-بت حرفياً (لا فتح أبدي للإشارة) + تحذير.
            logger.warning(
                "RSI-HOLD-ZZ1: تفعيل الإمساك بلا سياق محاور زقزاق "
                "(لا محرك زقزاق محسوب في التكوين؟) — يعمل بلا إمساك (لحظي)")
            rc_hold_meta = {
                "enabled": True,
                "mode": "hold_until_zz_pivot_confirmed",
                "rule_ar": (
                    "إشارة RSI الصفراء تبقى سارية (تظليل أصفر + سماح بالدخول من "
                    "جهة RSI) حتى يتكوّن زقزاق جديد — محور زقزاق مؤكد "
                    "(confirmed_at_bar) يبطِلها؛ باقي شروط التكوين لحظية كما هي"
                ),
                "pivot_source": None,
                "pivot_count": 0,
                "pivot_bars_in_range": 0,
                "windows_count": 0,
                "windows_invalidated_by_zz": 0,
                "warning": (
                    "لا سياق محاور زقزاق (لا محرك زقزاق في التكوين) — "
                    "الإمساك معطّل فعلياً (سلوك لحظي بت-بت)"),
            }
        else:
            _zz_bars_all = [int(b) for b in (_zz_bars_raw or []) if b is not None]
            _zz_bars = sorted({b for b in _zz_bars_all if 0 <= b < N})
            _inst_shade = rc_shade_np.astype(float)
            _inst_ok = rc_ok_np.astype(float)
            _inst_ma_ok = rsi_ma_ok_np.astype(float)
            _inst_above = rsi_above_np.astype(float)
            _hold = np.zeros(N, dtype=float)
            _zz_event = np.zeros(N, dtype=float)
            for _b in _zz_bars:
                _zz_event[_b] = 1.0
            _windows: List[Dict[str, Any]] = []
            _run = False
            _w_start = -1
            for i in range(N):
                if _run and _zz_event[i] > 0.5:
                    # تكوّن زقزاق جديد (محور مؤكد) ⇒ إبطال الإشارة السارية
                    _run = False
                    _windows.append({
                        "start_bar": int(_w_start),
                        "end_bar": int(i - 1),
                        "start_time": int(t[_w_start]) if 0 <= _w_start < N else None,
                        "end_time": int(t[i - 1]) if i > 0 else None,
                        "bars": int(i - _w_start),
                        "end_reason": "zz_pivot_confirmed",
                        "zz_pivot_bar": int(i),
                    })
                if (not _run) and (_inst_shade[i] > 0.5):
                    _run = True
                    _w_start = i
                _hold[i] = 1.0 if _run else 0.0
            if _run:
                _windows.append({
                    "start_bar": int(_w_start),
                    "end_bar": int(N - 1),
                    "start_time": int(t[_w_start]) if 0 <= _w_start < N else None,
                    "end_time": int(t[N - 1]) if N > 0 else None,
                    "bars": int(N - _w_start),
                    "end_reason": "window_end",
                    "zz_pivot_bar": None,
                })
            # تطبيق النافذة الموحّدة: التظليل = النافذة (تغطي كل اللحظي وتمدده)،
            # ومكونات البوابة تُفتح داخل النافذة وتبقى لحظية خارجها.
            rc_shade_np = _hold.copy()
            rc_ok_np = np.where(_hold > 0.5, 1.0, _inst_ok)
            rsi_ma_ok_np = np.where(_hold > 0.5, 1.0, _inst_ma_ok)
            rsi_above_np = np.where(_hold > 0.5, 1.0, _inst_above)
            rc_hold_meta = {
                "enabled": True,
                "mode": "hold_until_zz_pivot_confirmed",
                "rule_ar": (
                    "إشارة RSI الصفراء تبقى سارية (تظليل أصفر + سماح بالدخول من "
                    "جهة RSI) حتى يتكوّن زقزاق جديد — محور زقزاق مؤكد "
                    "(confirmed_at_bar) يبطِلها؛ باقي شروط التكوين لحظية كما هي"
                ),
                "pivot_source": _zz_src,
                "pivot_count": len(_zz_bars_all),
                "pivot_bars_in_range": len(_zz_bars),
                "instant_shade_bars": int((_inst_shade > 0.5).sum()),
                "held_shade_bars": int((_hold > 0.5).sum()),
                "windows_count": len(_windows),
                "windows_invalidated_by_zz": sum(
                    1 for w in _windows if w.get("end_reason") == "zz_pivot_confirmed"),
                "windows_sample": _windows[:50],
            }

    gate_np = (
        (macd_ok_np > 0.5) & (rsi_above_np > 0.5)
        & ((rc_ok_np > 0.5) if rc_on else True)
        & ((rsi_ma_ok_np > 0.5) if _r_req_ma else True)
        # ✅ LMR-ENTRY-MACD1 — الخطان الجديدان إيجابيان معاً (فوق إشارتيهما):
        # إيجابيتهما تُكمل بقية الفحوص (شراء) وسلبيتهما/تعاكسهما يمنع الدخول.
        & ((en_ok_np > 0.5) if en_on else True)
    ).astype(float)

    # حدث العبور الصعودي للمستوى (على السلسلة الحية — شمعة الدقيقة)
    rsi_cross_np = np.zeros(N, dtype=float)
    if N > 1:
        prev = rsi_v[:-1]
        cur = rsi_v[1:]
        ok = ~np.isnan(prev) & ~np.isnan(cur)
        cross = ok & (prev <= r_lvl) & (cur > r_lvl)
        rsi_cross_np[1:] = np.where(cross, 1.0, 0.0)

    # ✅ MACD-LIGHT1 — حالة اللون لكل خط ماكد جديد: 1 = الخط فوق خط
    # إشارته (إيجابي — لون) · 0 = تحته (سلبي — لون آخر) · null = إحماء/
    # غير جاهز. بغض النظر عن الصفر تماماً — نفس دلالة «الإيجابي/السلبي»
    # في شرطي الدخول والخروج حرفياً (line مقابل signal).
    def _pos_state(line: np.ndarray, sig: np.ndarray) -> np.ndarray:
        _ok = (~np.isnan(line)) & (~np.isnan(sig))
        return np.where(_ok, (line > sig).astype(float), np.nan)

    en1_pos = _pos_state(en1_line, en1_sig)
    en2_pos = _pos_state(en2_line, en2_sig)
    ex1_pos = _pos_state(ex1_line, ex1_sig)
    ex2_pos = _pos_state(ex2_line, ex2_sig)
    # ✅ MACD-LIGHT1 — هل ماكدا الخروج هما نفس ماكدي الدخول (نفس الفريمات
    # والمعاملات)؟ التكوين القياسي (4h/1h 12/26/4 للاثنين) يعني سلسلة
    # واحدة مشتركة بت-بت — فلا يُرسَل خطا الخروج ولا حالتا لونهما مرة
    # ثانية (لا تكرار في الاستجابة — خط الدخول هو نفسه خط الخروج).
    _ex_shares_entry = bool(
        en_on and ex_on
        and str(en1_res.get("label")) == str(ex1_res.get("label"))
        and (en1_f, en1_s, en1_g) == (ex1_f, ex1_s, ex1_g)
        and str(en2_res.get("label")) == str(ex2_res.get("label"))
        and (en2_f, en2_s, en2_g) == (ex2_f, ex2_s, ex2_g)
    )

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

    # ✅ MACD-EXIT1 + MACD-LIGHT1 — سلاسل ماكدي الخروج الخفيفة: حالة
    # السلبية lmr_exit_macd_neg (كلٌّ تحت إشارته الآن — الامتناع والإغلاق)
    # والمشعلة lmr_exit_macd_neg_hit (ما تقرأه exit_rules — دقيقتان
    # متتاليتان افتراضياً). لا signal ولا hist ولا neg_run ولا خطوط
    # مكررة: إن تطابقت معاملات الخروج مع الدخول (التكوين القياسي) فخطا
    # الخروج هما نفس خطي الدخول بت-بت (lmr_entry_macd_4h/1h_line/pos) —
    # وعند اختلافها يُرسَل خطا الخروج وحالتا لونهما بجوارهما.
    if ex_on:
        _ex_light: Dict[str, List[Optional[float]]] = {
            "lmr_exit_macd_neg": [_jsonable(x) for x in ex_neg_np.tolist()],
            "lmr_exit_macd_neg_hit": [_jsonable(x) for x in ex_hit_np.tolist()],
        }
        if not _ex_shares_entry:
            _ex_light.update({
                f"lmr_exit_macd_{ex1_lbl}_line": [_jsonable(x) for x in ex1_line.tolist()],
                f"lmr_exit_macd_{ex1_lbl}_pos": [_jsonable(x) for x in ex1_pos.tolist()],
                f"lmr_exit_macd_{ex2_lbl}_line": [_jsonable(x) for x in ex2_line.tolist()],
                f"lmr_exit_macd_{ex2_lbl}_pos": [_jsonable(x) for x in ex2_pos.tolist()],
            })
        series.update(_ex_light)

    # ✅ LMR-ENTRY-MACD1 + MACD-LIGHT1 — سلاسل ماكدي الدخول الخفيفة بأسلوب
    # ماكدي البوابة (3D/1D) كما طلب صاحب القرار: خط الماكد مع حالته
    # الملونة فقط — lmr_entry_macd_4h/1h_line (قيم الخط الحية) +
    # lmr_entry_macd_4h/1h_pos (1 = فوق إشارته إيجابي بلون · 0 = تحته سلبي
    # بلون آخر · null = إحماء) — لا signal ولا hist (لا تثقيل) + سلسلة
    # الشرط lmr_entry_macd_ok (1 = الخطان فوق إشارتيهما معاً الآن — تُكمل
    # بقية الفحوص؛ 0 = سلبيان/متعاكسان/غير جاهزين — لا يدخل شراء).
    if en_on:
        series.update({
            f"lmr_entry_macd_{en1_lbl}_line": [_jsonable(x) for x in en1_line.tolist()],
            f"lmr_entry_macd_{en1_lbl}_pos": [_jsonable(x) for x in en1_pos.tolist()],
            f"lmr_entry_macd_{en2_lbl}_line": [_jsonable(x) for x in en2_line.tolist()],
            f"lmr_entry_macd_{en2_lbl}_pos": [_jsonable(x) for x in en2_pos.tolist()],
            "lmr_entry_macd_ok": [_jsonable(x) for x in en_ok_np.tolist()],
        })

    # ✅ TITAN-CHART-MACDS1 (قرار المالك 2026-12-24):
    # تصدير ماكدات Core S1 الناقصة الأربعة حية لحظياً (live + SMA signal مطابق 100% لـ TradingView)
    # للرسم في الشارت المركزي الحي جوار الماكدات الأربعة الحالية — للعرض فقط (لا تغيّر بوابة RM1 نهائياً!):
    #   1) 1w (12/26/4)  → lmr_titan_macd_1w_line / lmr_titan_macd_1w_pos
    #   2) 3d (6/13/4)   → lmr_titan_macd_3d_6_line / lmr_titan_macd_3d_6_pos
    #   3) 4h (6/13/4)   → lmr_titan_macd_4h_6_line / lmr_titan_macd_4h_6_pos
    #   4) 15m (12/26/4) → lmr_titan_macd_15m_line / lmr_titan_macd_15m_pos
    if en_on:
        for _tk_key, _tk_tf, _tk_f, _tk_s, _tk_g in (
            ("1w", "1W", 12, 26, 4),
            ("3d_6", "3D", 6, 13, 4),
            ("4h_6", "240", 6, 13, 4),
            ("15m", "15m", 12, 26, 4),
        ):
            try:
                _tk_res = _norm_tf(_tk_tf)
                if _tk_res and _tk_res.get("step_ms"):
                    _ts, _tct, _tbc, _, _ = _htf(_tk_res)
                    _tl, _tsig, _, _ = _live_macd_projection(
                        t, c, base_step, _ts, _tct, _tbc,
                        _tk_f, _tk_s, _tk_g, live_mode, signal_ma_type=_sig_ma,
                    )
                    _tpos = np.where(
                        np.isnan(_tl) | np.isnan(_tsig),
                        np.nan,
                        (_tl > _tsig).astype(float),
                    )
                    series[f"lmr_titan_macd_{_tk_key}_line"] = [_jsonable(x) for x in _tl.tolist()]
                    series[f"lmr_titan_macd_{_tk_key}_pos"] = [_jsonable(x) for x in _tpos.tolist()]
            except Exception:  # noqa: BLE001
                logger.debug("TITAN-CHART-MACDS1 failed for %s", _tk_key, exc_info=True)

    # ✅ TITAN-CHART-RSIS1 (قرار المالك 2026-12-26):
    # تصدير خطّي RSI(14) الحيَّين اللحظيَّين لفريم 3D و1W للرسم في الشارت المركزي الحي
    # جوار RSI 1H وRSI 1D — خطّان صافيان فقط (بدون MA وبدون BB وبدون تظليل، للعرض فقط!):
    #   1) RSI 3D (14 · live) → lmr_rsi_3d_value
    #   2) RSI 1W (14 · live) → lmr_rsi_1w_value
    if rc_on or en_on:
        for _rk_key, _rk_tf, _rk_m in (
            ("3d", "3D", 6),
            ("1w", "1W", 14),
        ):
            try:
                _rk_res = _norm_tf(_rk_tf)
                if _rk_res and _rk_res.get("step_ms"):
                    # ✅ TV-JAN1-ANCHOR1 مخصّصة حصرياً لـ RSI 3D لمطابقة TradingView 100% (مع إبقاء الماكدات على بايننس Epoch)
                    _rs, _rct, _rbc, _, _ = _htf(_rk_res, tv_jan1_multiday=(_rk_key == "3d"))
                    _rout = _live_rsi_projection(
                        t, c, base_step, _rs, _rct, _rbc,
                        14, _rk_m, 2.0, live_mode,
                    )
                    series[f"lmr_rsi_{_rk_key}_value"] = [_jsonable(x) for x in _rout["value"].tolist()]
            except Exception:  # noqa: BLE001
                logger.debug("TITAN-CHART-RSIS1 failed for %s", _rk_key, exc_info=True)

    # ✅ VOL-CLIMAX-OVERLAY1 + VOL-CLIMAX-BREAKOUT-GATE1 — تصدير سلاسل ومناطق رسم حارس ذروة الحجم
    # (التجميد القياسي 1h/1d + خط مقاومة كسر الكليماكس H_1h وحالة ترتيب RSI 3D) للشارت المركزي الحي
    volume_climax_zones: List[Dict[str, Any]] = []
    volume_climax_breakout_lines: List[Dict[str, Any]] = []
    if len(candles) > 0:
        try:
            from app.services.indicators.v46_guards import build_volume_climax_overlay_series
            _v_base = np.array([
                float((cd.get("volume") if isinstance(cd, dict) else getattr(cd, "volume", 0.0)) or 0.0)
                for cd in candles
            ], dtype=np.float64)
            _c1h_vc = (
                _lmr_context_for("60")
                or _lmr_context_for("1h")
                or _lmr_context_for("1H")
                or _lmr_context_for("60m")
            )
            _c1d_vc = (
                _lmr_context_for("1D")
                or _lmr_context_for("1d")
                or _lmr_context_for("D")
            )
            _vc_live_ov = build_volume_climax_overlay_series(
                t, o, h, l, c, _v_base,
                htf_1h_candles=_c1h_vc,
                htf_1d_candles=_c1d_vc,
                h1_rvol_min=7.0, h1_lookback=3,
                d1_rvol_min=3.0, d1_uw_min=0.45, d1_lookback=1,
                base_step_ms=int(base_step),
            )
            series["vol_climax_1h_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_live_ov["h1_rvol"]]
            series["vol_climax_1h_blocked"] = [float(x) for x in _vc_live_ov["h1_blocked"]]
            series["vol_climax_1h_event"] = [float(x) for x in _vc_live_ov["h1_event"]]
            series["vol_climax_1d_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_live_ov["d1_rvol"]]
            series["vol_climax_1d_blocked"] = [float(x) for x in _vc_live_ov["d1_blocked"]]
            series["vol_climax_blocked"] = [float(x) for x in _vc_live_ov["blocked_num"]]
            volume_climax_zones = _vc_live_ov["zones"]
            # خط امتداد كسر الكليماكس 1h + حالة ترتيب RSI 3D (للرسم الفوري على الشارت المركزي الحي)
            _rsi3_live_raw = series.get("lmr_rsi_3d_value")
            _rsi3_live_np = (
                np.array([float(x) if x is not None else np.nan for x in _rsi3_live_raw], dtype=np.float64)
                if isinstance(_rsi3_live_raw, list) and len(_rsi3_live_raw) == len(t)
                else None
            )
            _vc_bo_ov = build_volume_climax_overlay_series(
                t, o, h, l, c, _v_base,
                htf_1h_candles=_c1h_vc,
                htf_1d_candles=_c1d_vc,
                h1_rvol_min=7.0, h1_lookback=0,
                d1_rvol_min=3.0, d1_uw_min=0.45, d1_lookback=1,
                base_step_ms=int(base_step),
                h1_breakout_mode=True,
                rsi_3d_vals=_rsi3_live_np,
            )
            series["vol_climax_1h_level"] = [round(float(x), 8) if np.isfinite(x) else None for x in _vc_bo_ov["h1_level"]]
            series["vol_climax_1h_break_event"] = [float(x) for x in _vc_bo_ov["h1_break_event"]]
            series["vol_climax_1h_break_state"] = [float(x) for x in _vc_bo_ov["h1_break_state"]]
            series["vol_climax_rsi_pre50_blocked"] = [float(x) for x in _vc_bo_ov["rsi_pre50_blocked"]]
            volume_climax_breakout_lines = _vc_bo_ov["breakout_lines"]
        except Exception:  # noqa: BLE001
            logger.debug("VOL-CLIMAX-OVERLAY1 live chart export failed", exc_info=True)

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
        if _rc_hold_on:
            _zone_lbl += " — held until a new zigzag pivot forms"
            _zone_lbl_ar += " — الإشارة ممسوكة حتى يتكوّن زقزاق جديد"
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
        "volume_climax_zones": volume_climax_zones,
        "volume_climax_breakout_lines": volume_climax_breakout_lines,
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
        # ✅ RSI-HOLD-ZZ1 — شفافية الإمساك في الميتا: الوصف + المصدر +
        # العدادات + عينة النوافذ — ليقرأها تقرير الباك تست والفرونت.
        if rc_hold_meta is not None:
            meta["rsi_cross_hold"] = rc_hold_meta
            meta["params_echo"]["rsi_cross_hold_until_zz_pivot"] = True
            meta["conditions"]["rsi_cross_hold"] = (
                "RSI-HOLD-ZZ1 — إشارة RSI الصفراء ممسوكة حتى شمعة تأكيد محور "
                "زقزاق جديد (confirmed_at_bar من "
                f"{rc_hold_meta.get('pivot_source')}) — باقي الشروط لحظية"
            )
            meta["counts"]["rsi_cross_hold_windows"] = rc_hold_meta.get("windows_count")
            meta["counts"]["rsi_cross_hold_invalidated_by_zz"] = (
                rc_hold_meta.get("windows_invalidated_by_zz"))
            meta["counts"]["rsi_cross_hold_held_shade_bars"] = (
                rc_hold_meta.get("held_shade_bars"))
    # ✅ MACD-EXIT1 — شفافية ماكدي الخروج في الميتا: نسختان في instances
    # (بذات عقد ماكدي البوابة: htf_bars/الإحماء/أول قيمة صالحة) + وصف
    # الشرط + العدادات (دقائق السلبية/دقائق المشعلة/فتراتها) + صدى
    # المعاملات في params_echo — ليقرأها تقرير الباك تست والفرونت.
    if ex_on:
        _ex1_fv_fn = (lambda arr: next((int(i) for i in range(N) if not np.isnan(arr[i])), None))
        ex1_fv_val = _ex1_fv_fn(ex1_line)
        ex2_fv_val = _ex1_fv_fn(ex2_line)
        meta["instances"].extend([
            {
                "role": "exit_macd_1",
                "display_timeframe": ex1_lbl,
                "timeframe": ex1_res.get("label"),
                "fast": ex1_f, "slow": ex1_s, "signal": ex1_g,
                "htf_bars": ex1_bc_size,
                "warmup_real_bars": int(ex1_wb),
                "warmup_source": ("real-candles" if ex1_wr else "base-aggregation"),
                "first_valid_index": (ex1_fv_val if ex1_fv_val is not None else None),
                "first_valid_time": (int(t[ex1_fv_val]) if ex1_fv_val is not None and 0 <= ex1_fv_val < N else None),
            },
            {
                "role": "exit_macd_2",
                "display_timeframe": ex2_lbl,
                "timeframe": ex2_res.get("label"),
                "fast": ex2_f, "slow": ex2_s, "signal": ex2_g,
                "htf_bars": ex2_bc_size,
                "warmup_real_bars": int(ex2_wb),
                "warmup_source": ("real-candles" if ex2_wr else "base-aggregation"),
                "first_valid_index": (ex2_fv_val if ex2_fv_val is not None else None),
                "first_valid_time": (int(t[ex2_fv_val]) if ex2_fv_val is not None and 0 <= ex2_fv_val < N else None),
            },
        ])
        meta["conditions"]["exit_macd"] = (
            f"خط MACD({ex1_lbl} {ex1_f}/{ex1_s}/{ex1_g}) تحت خط إشارته ∧ "
            f"خط MACD({ex2_lbl} {ex2_f}/{ex2_s}/{ex2_g}) تحت خط إشارته "
            f"(بغض النظر عن الصفر — نمط ماكدي البوابة) لمدة {ex_neg_bars} "
            "شمعة متتالية — حي (LIVE1) ⇒ lmr_exit_macd_neg_hit=1 (خروج)"
        )
        _ex_neg_bars_count = int(np.count_nonzero(ex_neg_np > 0.5))
        _ex_hit_bars_count = int(np.count_nonzero(ex_hit_np > 0.5))
        meta["counts"]["exit_macd_neg_bars"] = _ex_neg_bars_count
        meta["counts"]["exit_macd_neg_hit_bars"] = _ex_hit_bars_count
        # فترات المشعلة المتصلة (start/end) — للفرونت والتقرير
        _ex_hit_zones: List[Dict[str, Any]] = []
        _seg_on = False
        _seg_start = -1
        for i in range(N):
            _on_i = bool(ex_hit_np[i] > 0.5)
            if _on_i and not _seg_on:
                _seg_on = True
                _seg_start = i
            elif (not _on_i) and _seg_on:
                _seg_on = False
                _ex_hit_zones.append({
                    "start_bar": int(_seg_start),
                    "end_bar": int(i - 1),
                    "start_time": int(t[_seg_start]),
                    "end_time": int(t[i - 1]),
                    "bars": int(i - _seg_start),
                })
        if _seg_on:
            _ex_hit_zones.append({
                "start_bar": int(_seg_start),
                "end_bar": int(N - 1),
                "start_time": int(t[_seg_start]),
                "end_time": int(t[N - 1]),
                "bars": int(N - _seg_start),
            })
        meta["exit_macd_neg_bars_param"] = ex_neg_bars
        meta["exit_macd_neg_hit_zones"] = _ex_hit_zones
        meta["exit_macd_series_labels"] = {
            "macd_1": ex1_lbl,
            "macd_2": ex2_lbl,
            "neg_column": "ind_lmr_exit_macd_neg",
            "neg_hit_column": "ind_lmr_exit_macd_neg_hit",
            "line_prefix_1": f"lmr_exit_macd_{ex1_lbl}_",
            "line_prefix_2": f"lmr_exit_macd_{ex2_lbl}_",
            # ✅ MACD-LIGHT1 — التكوين القياسي (نفس معاملات الدخول): خطا
            # الخروج هما نفس خطي الدخول بت-بت — يُرسَلان مرة واحدة بأسماء
            # الدخول (lmr_entry_macd_4h/1h_line/pos) ولا يُكرران هنا.
            "shares_entry_series": _ex_shares_entry,
            "line_columns": (
                [f"ind_lmr_entry_macd_{en1_lbl}_line", f"ind_lmr_entry_macd_{en1_lbl}_pos",
                 f"ind_lmr_entry_macd_{en2_lbl}_line", f"ind_lmr_entry_macd_{en2_lbl}_pos"]
                if _ex_shares_entry else
                [f"ind_lmr_exit_macd_{ex1_lbl}_line", f"ind_lmr_exit_macd_{ex1_lbl}_pos",
                 f"ind_lmr_exit_macd_{ex2_lbl}_line", f"ind_lmr_exit_macd_{ex2_lbl}_pos"]
            ),
        }
        meta["params_echo"].update({
            "exit_macd_enabled": True,
            "exit_macd_1_timeframe": ex1_lbl,
            "exit_macd_1_fast": ex1_f,
            "exit_macd_1_slow": ex1_s,
            "exit_macd_1_signal": ex1_g,
            "exit_macd_2_timeframe": ex2_lbl,
            "exit_macd_2_fast": ex2_f,
            "exit_macd_2_slow": ex2_s,
            "exit_macd_2_signal": ex2_g,
            "exit_macd_neg_bars": ex_neg_bars,
        })
        # ✅ MACD-LIGHT1 — مواصفات رسم خطي ماكدي الخروج: عند مشاركة السلسلة
        # مع الدخول (التكوين القياسي — نفس الفريمات والمعاملات) يُرسَم نفس
        # خطي الدخول أعلاه (لا تكرار في الاستجابة ولا في الرسم)؛ وعند
        # اختلاف المعاملات يُرسَل خطا الخروج وحالتا لونهما بجوار خطي الدخول.
        if _ex_shares_entry:
            meta["exit_macd_lines_shared_with_entry"] = True
        else:
            meta["exit_macd_lines"] = [
                {
                    "id": f"exit_macd_{ex1_lbl}_line",
                    "column": f"ind_lmr_exit_macd_{ex1_lbl}_line",
                    "state_column": f"ind_lmr_exit_macd_{ex1_lbl}_pos",
                    "label": f"Exit MACD ({ex1_lbl} {ex1_f}/{ex1_s}/{ex1_g}) Live",
                    "label_ar": f"خط ماكد الخروج {ex1_lbl} ({ex1_f}/{ex1_s}/{ex1_g}) الحي",
                    "pane": f"macd_{ex1_lbl}",
                    "color_positive": "#26A69A",
                    "color_negative": "#EF5350",
                    "positive_when": "line > signal (فوق خط الإشارة — بغض النظر عن الصفر)",
                    "positive_state_value": 1.0,
                    "negative_state_value": 0.0,
                    "line_width": 2,
                    "line_style": "solid",
                    "primary": True,
                },
                {
                    "id": f"exit_macd_{ex2_lbl}_line",
                    "column": f"ind_lmr_exit_macd_{ex2_lbl}_line",
                    "state_column": f"ind_lmr_exit_macd_{ex2_lbl}_pos",
                    "label": f"Exit MACD ({ex2_lbl} {ex2_f}/{ex2_s}/{ex2_g}) Live",
                    "label_ar": f"خط ماكد الخروج {ex2_lbl} ({ex2_f}/{ex2_s}/{ex2_g}) الحي",
                    "pane": f"macd_{ex2_lbl}",
                    "color_positive": "#26A69A",
                    "color_negative": "#EF5350",
                    "positive_when": "line > signal (فوق خط الإشارة — بغض النظر عن الصفر)",
                    "positive_state_value": 1.0,
                    "negative_state_value": 0.0,
                    "line_width": 2,
                    "line_style": "solid",
                    "primary": True,
                },
            ]
    # ✅ LMR-ENTRY-MACD1 — شفافية ماكدي الدخول في الميتا: نسختان في
    # instances (بذات عقد ماكدي البوابة/الخروج: htf_bars/الإحماء/أول قيمة
    # صالحة) + وصف الشرط + العدادات + صدى المعاملات في params_echo —
    # ليقرأها تقرير الباك-تست والفرونت (chart_data.lmr_gates).
    if en_on:
        _en_fv_fn = (lambda arr: next((int(i) for i in range(N) if not np.isnan(arr[i])), None))
        en1_fv_val = _en_fv_fn(en1_line)
        en2_fv_val = _en_fv_fn(en2_line)
        meta["instances"].extend([
            {
                "role": "entry_macd_1",
                "display_timeframe": en1_lbl,
                "timeframe": en1_res.get("label"),
                "fast": en1_f, "slow": en1_s, "signal": en1_g,
                "htf_bars": en1_bc_size,
                "warmup_real_bars": int(en1_wb),
                "warmup_source": ("real-candles" if en1_wr else "base-aggregation"),
                "first_valid_index": (en1_fv_val if en1_fv_val is not None else None),
                "first_valid_time": (int(t[en1_fv_val]) if en1_fv_val is not None and 0 <= en1_fv_val < N else None),
            },
            {
                "role": "entry_macd_2",
                "display_timeframe": en2_lbl,
                "timeframe": en2_res.get("label"),
                "fast": en2_f, "slow": en2_s, "signal": en2_g,
                "htf_bars": en2_bc_size,
                "warmup_real_bars": int(en2_wb),
                "warmup_source": ("real-candles" if en2_wr else "base-aggregation"),
                "first_valid_index": (en2_fv_val if en2_fv_val is not None else None),
                "first_valid_time": (int(t[en2_fv_val]) if en2_fv_val is not None and 0 <= en2_fv_val < N else None),
            },
        ])
        meta["conditions"]["entry_macd"] = (
            f"خط MACD({en1_lbl} {en1_f}/{en1_s}/{en1_g}) فوق خط إشارته ∧ "
            f"خط MACD({en2_lbl} {en2_f}/{en2_s}/{en2_g}) فوق خط إشارته "
            "(بغض النظر عن الصفر — نمط ماكدي البوابة) — حي (LIVE1) ⇒ "
            "lmr_entry_macd_ok=1 (تُكمَل بقية الفحوص والشروط الباقية ويكون "
            "شراء؛ السلبية أو التعاكس أو عدم الجاهزية يمنع الدخول)"
        )
        _en_ok_bars_count = int(np.count_nonzero(en_ok_np > 0.5))
        meta["counts"]["entry_macd_ok_bars"] = _en_ok_bars_count
        meta["entry_macd_series_labels"] = {
            "macd_1": en1_lbl,
            "macd_2": en2_lbl,
            "ok_column": "ind_lmr_entry_macd_ok",
            "line_prefix_1": f"lmr_entry_macd_{en1_lbl}_",
            "line_prefix_2": f"lmr_entry_macd_{en2_lbl}_",
            # ✅ MACD-LIGHT1 — عقد الرسم الخفيف: خط + حالة لون فقط لكل فريم
            # (لا signal ولا hist — اللون من pos: 1 = فوق الإشارة إيجابي ·
            # 0 = تحتها سلبي · null = إحماء).
            "line_columns": [
                f"ind_lmr_entry_macd_{en1_lbl}_line", f"ind_lmr_entry_macd_{en1_lbl}_pos",
                f"ind_lmr_entry_macd_{en2_lbl}_line", f"ind_lmr_entry_macd_{en2_lbl}_pos",
            ],
        }
        meta["params_echo"].update({
            "entry_macd_enabled": True,
            "entry_macd_1_timeframe": en1_lbl,
            "entry_macd_1_fast": en1_f,
            "entry_macd_1_slow": en1_s,
            "entry_macd_1_signal": en1_g,
            "entry_macd_2_timeframe": en2_lbl,
            "entry_macd_2_fast": en2_f,
            "entry_macd_2_slow": en2_s,
            "entry_macd_2_signal": en2_g,
        })
        # ✅ MACD-LIGHT1 — مواصفات رسم خطي ماكدي الدخول للفرونت إند:
        # الخط بلونين حسب علاقته بخط إشارته — إيجابي (فوق الإشارة) بلون
        # وسلبي (تحتها) بلون آخر — بغض النظر عن الصفر (نفس دلالة pos
        # حرفياً): عمود الخط column + عمود الحالة state_column
        # (1 = اللون الإيجابي · 0 = اللون السلبي · null = إحماء — لا يُرسم).
        meta["entry_macd_lines"] = [
            {
                "id": f"entry_macd_{en1_lbl}_line",
                "column": f"ind_lmr_entry_macd_{en1_lbl}_line",
                "state_column": f"ind_lmr_entry_macd_{en1_lbl}_pos",
                "label": f"MACD ({en1_lbl} {en1_f}/{en1_s}/{en1_g}) Live",
                "label_ar": f"خط ماكد {en1_lbl} ({en1_f}/{en1_s}/{en1_g}) الحي",
                "pane": f"macd_{en1_lbl}",
                "color_positive": "#26A69A",
                "color_negative": "#EF5350",
                "positive_when": "line > signal (فوق خط الإشارة — بغض النظر عن الصفر)",
                "positive_state_value": 1.0,
                "negative_state_value": 0.0,
                "line_width": 2,
                "line_style": "solid",
                "primary": True,
            },
            {
                "id": f"entry_macd_{en2_lbl}_line",
                "column": f"ind_lmr_entry_macd_{en2_lbl}_line",
                "state_column": f"ind_lmr_entry_macd_{en2_lbl}_pos",
                "label": f"MACD ({en2_lbl} {en2_f}/{en2_s}/{en2_g}) Live",
                "label_ar": f"خط ماكد {en2_lbl} ({en2_f}/{en2_s}/{en2_g}) الحي",
                "pane": f"macd_{en2_lbl}",
                "color_positive": "#26A69A",
                "color_negative": "#EF5350",
                "positive_when": "line > signal (فوق خط الإشارة — بغض النظر عن الصفر)",
                "positive_state_value": 1.0,
                "negative_state_value": 0.0,
                "line_width": 2,
                "line_style": "solid",
                "primary": True,
            },
        ]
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
        "volume_climax_zones": volume_climax_zones,
        "volume_climax_breakout_lines": volume_climax_breakout_lines,
        "meta": meta,
        "notes": "LMR-GATES1 (محرك معزول — إضافة تسجيل فقط): بوابة الدخول "
                 "الحية «MACD(3D 5/11/4) فوق MACD(1D 12/26/4) ∧ RSI(1D "
                 "10/14/2) فوق 50» بقيم حية لا تعتمد الإغلاق (الشريط النامي "
                 "لليوم/دلو 3D مرئي ومحدّث بإغلاق كل شمعة دقيقة — LIVE1 مثل "
                 "TradingView الحي). الإحماء بشموع 1D/3D حقيقية قبل النافذة "
                 "(سياق محرك الباك-تست · warmup_days) والإحماء فشل-إغلاق. "
                 "العمود الأساسي: ind_lmr_gate (بوابة) · الشفافية "
                 "ind_lmr_macd_ok/ind_lmr_rsi_ok/ind_lmr_rsi_cross_up · قيم "
                 "الرسم ind_lmr_macd_upper/lower_* و ind_lmr_rsi_*. ماكدا "
                 "الدخول/الخروج (4h/1h) عند تفعيلهما بعقد MACD-LIGHT1 الخفيف: "
                 "الخط + حالة اللون (line/pos) فقط لكل فريم — لا signal ولا "
                 "hist ولا تكرار خروج≈دخول (راجع entry_macd_lines في الميتا).",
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
