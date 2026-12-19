# =============================================================================
# ✅ ADX-MTF1 — مؤشر قوة الاتجاه متعدد الفريمات (Wilder ADX + DI+/DI-)
# =============================================================================
# مؤشر إضافي معزول 100% (Additive-Only) للباك-تست:
#   - يحسب ADX(period) و +DI و -DI بطريقة Wilder الأصلية سببياً بلا استشراف.
#   - يدعم فريم واحد (timeframe="4h", period=14) أو عدة فريمات عبر instances.
#   - htf_mode="confirmed" (الافتراضي — آخر شمعة HTF مغلقة فقط، صفر repainting)
#     أو "live" (تحديث حي داخل الشمعة الجارية).
#   - يُصدّر الأعمدة:
#       adx_value / adx_pdi / adx_mdi / adx_rising / adx_di_bull
#       adx_{tf}_value / adx_{tf}_pdi / adx_{tf}_mdi / adx_{tf}_rising / adx_{tf}_di_bull
#     فتظهر في محرك الباك-تست كبوابات تنفيذ جاهزة مثل:
#       ind_adx_4h_value > 20.0   أو   ind_adx_1h_di_bull > 0.5
# =============================================================================

from __future__ import annotations

import bisect
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.indicators.zigzag_fib_core import norm_candles

ADX_MTF_ENGINE_NAME = "adx_mtf_v1"

_TF_SECONDS: Dict[str, int] = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "8h": 28800, "12h": 43200,
    "1d": 86400, "3d": 259200, "1w": 604800,
    "60": 3600, "240": 14400, "1440": 86400,
}


def _tf_to_seconds(tf: Any) -> Tuple[str, int]:
    s = str(tf or "4h").strip().lower()
    if s in _TF_SECONDS:
        sec = _TF_SECONDS[s]
        canon = {"60": "1h", "240": "4h", "1440": "1d"}.get(s, s)
        return canon, sec
    if s.isdigit():
        mins = max(1, int(s))
        return f"{mins}m", mins * 60
    return "4h", 14400


def _to_epoch_sec(raw_t: Any) -> int:
    if isinstance(raw_t, (int, float)):
        v = int(raw_t)
        return v // 1000 if v > 10_000_000_000 else v
    if isinstance(raw_t, str):
        return int(datetime.fromisoformat(raw_t.replace("Z", "+00:00")).timestamp())
    return 0


def _aggregate_htf_bars(
    t_sec: List[int],
    o: List[float],
    h: List[float],
    l: List[float],
    c: List[float],
    tf_sec: int,
) -> Tuple[List[int], List[float], List[float], List[float], List[float]]:
    """تجميع شموع القاعدة إلى شموع HTF محاذاة UTC بدقة (بدون استشراف)."""
    bt: List[int] = []
    bo: List[float] = []
    bh: List[float] = []
    bl: List[float] = []
    bc: List[float] = []
    cur_b = -1
    for i in range(len(t_sec)):
        b = (t_sec[i] // tf_sec) * tf_sec
        if b != cur_b:
            cur_b = b
            bt.append(b)
            bo.append(float(o[i]))
            bh.append(float(h[i]))
            bl.append(float(l[i]))
            bc.append(float(c[i]))
        else:
            hi = float(h[i])
            lo = float(l[i])
            if hi > bh[-1]:
                bh[-1] = hi
            if lo < bl[-1]:
                bl[-1] = lo
            bc[-1] = float(c[i])
    return bt, bo, bh, bl, bc


def _wilder_adx_series(
    bh: List[float],
    bl: List[float],
    bc: List[float],
    period: int = 14,
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """معادلة Wilder الأصلية لحساب ADX / +DI / -DI سببياً لكل شمعة."""
    n = len(bc)
    p = max(2, int(period or 14))
    adx_arr: List[Optional[float]] = [None] * n
    pdi_arr: List[Optional[float]] = [None] * n
    mdi_arr: List[Optional[float]] = [None] * n
    if n < p * 2 + 2:
        return adx_arr, pdi_arr, mdi_arr

    trs = [0.0] * n
    pdms = [0.0] * n
    mdms = [0.0] * n
    for i in range(1, n):
        hi, lo = bh[i], bl[i]
        phi, plo, pc = bh[i - 1], bl[i - 1], bc[i - 1]
        trs[i] = max(hi - lo, abs(hi - pc), abs(lo - pc))
        up = hi - phi
        dn = plo - lo
        pdms[i] = up if (up > dn and up > 0.0) else 0.0
        mdms[i] = dn if (dn > up and dn > 0.0) else 0.0

    atr = sum(trs[1:p + 1]) / p
    sp = sum(pdms[1:p + 1]) / p
    sm = sum(mdms[1:p + 1]) / p
    dxs: List[Tuple[int, float]] = []
    for i in range(p + 1, n):
        atr = (atr * (p - 1) + trs[i]) / p
        sp = (sp * (p - 1) + pdms[i]) / p
        sm = (sm * (p - 1) + mdms[i]) / p
        pdi = (100.0 * sp / atr) if atr > 0.0 else 0.0
        mdi = (100.0 * sm / atr) if atr > 0.0 else 0.0
        dx = (100.0 * abs(pdi - mdi) / (pdi + mdi)) if (pdi + mdi) > 0.0 else 0.0
        pdi_arr[i] = pdi
        mdi_arr[i] = mdi
        dxs.append((i, dx))

    if len(dxs) >= p:
        adx = sum(x[1] for x in dxs[:p]) / p
        adx_arr[dxs[p - 1][0]] = adx
        for idx, dx in dxs[p:]:
            adx = (adx * (p - 1) + dx) / p
            adx_arr[idx] = adx

    return adx_arr, pdi_arr, mdi_arr


def _wilder_adx_states(
    highs: List[float],
    lows: List[float],
    closes: List[float],
    period: int = 14,
) -> Tuple[
    List[Optional[float]],
    List[Optional[float]],
    List[Optional[float]],
    List[Optional[float]],
    List[Optional[float]],
    List[Optional[float]],
]:
    """حالة Wilder (atr, sp, sm, adx, pdi, mdi) عند إغلاق كل شمعة HTF — لإسقاط حي سببي O(N)."""
    n = len(closes)
    p = max(2, int(period))
    atr_arr: List[Optional[float]] = [None] * n
    sp_arr: List[Optional[float]] = [None] * n
    sm_arr: List[Optional[float]] = [None] * n
    adx_arr: List[Optional[float]] = [None] * n
    pdi_arr: List[Optional[float]] = [None] * n
    mdi_arr: List[Optional[float]] = [None] * n
    if n < p * 2 + 1:
        return atr_arr, sp_arr, sm_arr, adx_arr, pdi_arr, mdi_arr

    trs = [0.0] * n
    pdms = [0.0] * n
    mdms = [0.0] * n
    for i in range(1, n):
        hi, lo = highs[i], lows[i]
        ph, pl, pc = highs[i - 1], lows[i - 1], closes[i - 1]
        trs[i] = max(hi - lo, abs(hi - pc), abs(lo - pc))
        up = hi - ph
        dn = pl - lo
        pdms[i] = up if (up > dn and up > 0.0) else 0.0
        mdms[i] = dn if (dn > up and dn > 0.0) else 0.0

    atr = sum(trs[1:p + 1]) / p
    sp = sum(pdms[1:p + 1]) / p
    sm = sum(mdms[1:p + 1]) / p
    atr_arr[p] = atr
    sp_arr[p] = sp
    sm_arr[p] = sm
    dxs: List[Tuple[int, float]] = []
    for i in range(p + 1, n):
        atr = (atr * (p - 1) + trs[i]) / p
        sp = (sp * (p - 1) + pdms[i]) / p
        sm = (sm * (p - 1) + mdms[i]) / p
        atr_arr[i] = atr
        sp_arr[i] = sp
        sm_arr[i] = sm
        pdi = (100.0 * sp / atr) if atr > 0.0 else 0.0
        mdi = (100.0 * sm / atr) if atr > 0.0 else 0.0
        dx = (100.0 * abs(pdi - mdi) / (pdi + mdi)) if (pdi + mdi) > 0.0 else 0.0
        pdi_arr[i] = pdi
        mdi_arr[i] = mdi
        dxs.append((i, dx))

    if len(dxs) >= p:
        adx = sum(x[1] for x in dxs[:p]) / p
        adx_arr[dxs[p - 1][0]] = adx
        for idx, dx in dxs[p:]:
            adx = (adx * (p - 1) + dx) / p
            adx_arr[idx] = adx

    return atr_arr, sp_arr, sm_arr, adx_arr, pdi_arr, mdi_arr


def adx_mtf(
    candles: Any,
    timeframe: str = "4h",
    period: int = 14,
    htf_mode: str = "live",
    instances: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """✅ ADX-ALWAYS-LIVE1 — حساب مؤشر ADX متعدد الفريمات حياً لحظياً سببياً O(N) (بلا استشراف).

    يُحدّث الشمعة الجارية للفريم الأعلى مع كل شمعة قاعدة (1m) باستخدام حالة Wilder
    للشمعة المغلقة السابقة فقط — مطابق 100% للرادار الحي والشارت المركزي وتريدينق فيو
    (تم إلغاء وضع confirmed نهائياً بقرار المالك).
    """
    t_raw, o, h, l, c = norm_candles(candles)
    n = len(c)
    t_sec = [_to_epoch_sec(x) for x in t_raw]

    inst_list: List[Dict[str, Any]] = []
    if isinstance(instances, (list, tuple)) and instances:
        for item in instances:
            if isinstance(item, dict):
                inst_list.append({
                    "timeframe": item.get("timeframe") or item.get("tf") or timeframe,
                    "period": int(item.get("period") or period or 14),
                })
    if not inst_list:
        inst_list = [{"timeframe": timeframe, "period": int(period or 14)}]

    # ✅ ADX حي لحظي دائماً في الباك-تست والشارت والمنظومة (إزالة confirmed كلياً)
    mode_norm = "live"

    series: Dict[str, List[Optional[float]]] = {}
    meta_instances: List[Dict[str, Any]] = []

    for idx_inst, inst in enumerate(inst_list):
        tf_label, tf_sec = _tf_to_seconds(inst["timeframe"])
        p = max(2, int(inst["period"]))
        bt, _bo, bh, bl, bc = _aggregate_htf_bars(t_sec, o, h, l, c, tf_sec)
        atr_h, sp_h, sm_h, adx_h, _pdi_h, _mdi_h = _wilder_adx_states(bh, bl, bc, period=p)

        out_adx: List[Optional[float]] = [None] * n
        out_pdi: List[Optional[float]] = [None] * n
        out_mdi: List[Optional[float]] = [None] * n
        out_rising: List[Optional[float]] = [None] * n
        out_di_bull: List[Optional[float]] = [None] * n

        if bt and n > 0:
            # إسقاط حي لحظي سببي O(N): لكل شمعة قاعدة i نحدّث الشمعة الجارية فقط من شموع <= i
            cur_b = -1
            cur_k = -1
            cur_h = 0.0
            cur_l = 0.0
            for i in range(n):
                b = (t_sec[i] // tf_sec) * tf_sec
                hi = float(h[i])
                lo = float(l[i])
                if b != cur_b:
                    cur_b = b
                    cur_k += 1
                    cur_h = hi
                    cur_l = lo
                else:
                    if hi > cur_h:
                        cur_h = hi
                    if lo < cur_l:
                        cur_l = lo

                prev_k = cur_k - 1
                if prev_k < 0 or prev_k >= len(atr_h):
                    continue
                p_atr = atr_h[prev_k]
                p_sp = sp_h[prev_k]
                p_sm = sm_h[prev_k]
                p_adx = adx_h[prev_k]
                if p_atr is None or p_sp is None or p_sm is None or p_adx is None:
                    continue

                ph = bh[prev_k]
                pl = bl[prev_k]
                pc = bc[prev_k]
                tr_live = max(cur_h - cur_l, abs(cur_h - pc), abs(cur_l - pc))
                up_live = cur_h - ph
                dn_live = pl - cur_l
                pdm_live = up_live if (up_live > dn_live and up_live > 0.0) else 0.0
                mdm_live = dn_live if (dn_live > up_live and dn_live > 0.0) else 0.0

                atr_live = (p_atr * (p - 1) + tr_live) / p
                sp_live = (p_sp * (p - 1) + pdm_live) / p
                sm_live = (p_sm * (p - 1) + mdm_live) / p
                pdi_live = (100.0 * sp_live / atr_live) if atr_live > 0.0 else 0.0
                mdi_live = (100.0 * sm_live / atr_live) if atr_live > 0.0 else 0.0
                dx_live = (
                    (100.0 * abs(pdi_live - mdi_live) / (pdi_live + mdi_live))
                    if (pdi_live + mdi_live) > 0.0
                    else 0.0
                )
                adx_live = (p_adx * (p - 1) + dx_live) / p

                out_adx[i] = adx_live
                out_pdi[i] = pdi_live
                out_mdi[i] = mdi_live
                out_rising[i] = 1.0 if adx_live > p_adx else 0.0
                out_di_bull[i] = 1.0 if pdi_live > mdi_live else 0.0

        # تصدير باسم الفريم (مثلاً adx_4h_value)
        series[f"adx_{tf_label}_value"] = out_adx
        series[f"adx_{tf_label}_pdi"] = out_pdi
        series[f"adx_{tf_label}_mdi"] = out_mdi
        series[f"adx_{tf_label}_rising"] = out_rising
        series[f"adx_{tf_label}_di_bull"] = out_di_bull

        # النسخة الأولى تُصدَّر أيضاً بالأسماء الافتراضية adx_value / adx_pdi / ...
        if idx_inst == 0:
            series["adx_value"] = out_adx
            series["adx_pdi"] = out_pdi
            series["adx_mdi"] = out_mdi
            series["adx_rising"] = out_rising
            series["adx_di_bull"] = out_di_bull

        meta_instances.append({
            "timeframe": tf_label,
            "period": p,
            "htf_bars": len(bt),
            "htf_mode": mode_norm,
        })

    return {
        "engine": ADX_MTF_ENGINE_NAME,
        "name": "ADX Multi-Timeframe (Wilder Live)",
        "bars": n,
        "series": series,
        "meta": {"instances": meta_instances, "htf_mode": mode_norm},
    }
