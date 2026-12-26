# =============================================================================
# ✅ MACD-MATRIX-RULES1 — محرك شروط وتصدير مصفوفة الماكدات المرنة (26 إعداداً)
# =============================================================================
# وحدة معزولة 100% تبني فوق overlays_macd_matrix_mtf.py لتوفير:
#   1. تقييم قواعد دخول/خروج مركّبة وديناميكية من الكونفيق على أي مجموعة من
#      الـ 26 ماكد عبر 13 فريماً (1s .. 1M) — سواء فوق الصفر أو تحته:
#        - is_positive (line > signal) / is_negative (line < signal)
#        - above_zero (line > 0) / below_zero (line < 0)
#        - مقارنات بين أي ماكدَين من أي فريمَين: >, >=, <, <=
#          (مثلاً: 3d_6_13_4.line > 1d_12_26_4.line أو 1d_12_26_4 > 4h_12_26_4)
#        - مقارنات برقم ثابت: >, >=, <, <=
#        - تقاطعات لحظية: cross_above / cross_below
#        - ثبات لعدد شموع: confirm_bars (افتراضياً 1 = لحظي)
#        - دمج مرن: all (AND) / any (OR) / min_pass (على الأقل N من M) + تداخل مجموعات
#   2. تعامل تحفظي عند القيم الناقصة (None / NaN ⇒ False دائماً).
#   3. استخراج تلقائي لقائمة الماكدات وفريمات الإحماء المطلوبة للتصدير في شارت الباك-تست.
# =============================================================================

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.services.indicators.overlays_macd_matrix_mtf import (
    MACD_MATRIX_PRESETS,
    MACD_MATRIX_SPEC,
)

ALL_PRESET_IDS: Tuple[str, ...] = tuple(p["id"] for p in MACD_MATRIX_PRESETS)
_PRESET_MAP: Dict[str, Dict[str, Any]] = {p["id"]: p for p in MACD_MATRIX_PRESETS}
_VALID_FIELDS: Set[str] = {"line", "signal", "hist", "pos", "above_zero"}
# ✅ NEW-LISTING-GRACE2 (قرار المالك 2026-12-23): فريمات 1d / 2d / 3d / 1w / 2w / 1mo
# يُتجاوز عنها تلقائياً إذا لم تتكوّن بعد بسبب حداثة إدراج العملة (بشرط تكوّن فريم 4h وما دونه إلزامياً إثباتاً لصحة الجلب).
_ABOVE_4H_TF_KEYS: Set[str] = {"1d", "2d", "3d", "1w", "2w", "1mo"}


def _is_grace_htf_preset(preset_id: Optional[str]) -> bool:
    if not preset_id:
        return False
    meta = _PRESET_MAP.get(preset_id)
    return bool(meta and meta.get("tf_key") in _ABOVE_4H_TF_KEYS)


def _compute_h4_formed_mask(
    series_map: Dict[str, List[Optional[float]]],
    n: int,
) -> List[bool]:
    """يُرجع قناعاً بطول n يثبت تكوّن فريم الأربع ساعات (4h) عند كل شمعة —
    إثبات قاطع بأن جلب البيانات نجح وأن غياب 1d/2d/3d/1w سببه حداثة الإدراج وليس فشل شبكة."""
    h4_12 = _get_series(series_map, "4h_12_26_4", "line")
    h4_6 = _get_series(series_map, "4h_6_13_4", "line")
    mask = [False] * n
    if h4_12 is not None and len(h4_12) >= n:
        for i in range(n):
            if _is_finite(h4_12[i]):
                mask[i] = True
        return mask
    if h4_6 is not None and len(h4_6) >= n:
        for i in range(n):
            if _is_finite(h4_6[i]):
                mask[i] = True
    return mask

_OP_ALIASES: Dict[str, str] = {
    "is_positive": "is_positive",
    "positive": "is_positive",
    "pos": "is_positive",
    "bull": "is_positive",
    "bullish": "is_positive",
    "is_negative": "is_negative",
    "negative": "is_negative",
    "neg": "is_negative",
    "bear": "is_negative",
    "bearish": "is_negative",
    "above_zero": "above_zero",
    "gt_zero": "above_zero",
    "below_zero": "below_zero",
    "lt_zero": "below_zero",
    ">": ">",
    "gt": ">",
    "above": ">",
    ">=": ">=",
    "gte": ">=",
    "<": "<",
    "lt": "<",
    "below": "<",
    "<=": "<=",
    "lte": "<=",
    "cross_above": "cross_above",
    "crossover": "cross_above",
    "cross_up": "cross_above",
    "cross_below": "cross_below",
    "crossunder": "cross_below",
    "cross_down": "cross_below",
}


def normalize_preset_id(raw: Any) -> Optional[str]:
    """يطبع معرّف الإعداد إلى أحد المعرّفات الـ 26 القياسية (مثل '1h_12_26_4' أو '1mo_12_26_2')."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.startswith("macd_"):
        s = s[5:]
    # معالجة صيغة النقطة إذا مُرّرت بالخطأ هنا (مثل 3d_6_13_4.line)
    if "." in s:
        s = s.split(".", 1)[0]
    # تفريق الشهر 1M عن الدقيقة 1m
    if s.startswith("1M_"):
        s = "1mo_" + s[3:]
    elif s.startswith("1MO_"):
        s = "1mo_" + s[4:]
    low = s.lower()
    if low in _PRESET_MAP:
        return low
    return None


def _parse_operand(
    raw: Any,
    explicit_field: Optional[str] = None,
    default_field: str = "line",
) -> Tuple[Optional[str], str]:
    """يُحلل معامل (مثل '3d_6_13_4' أو '3d_6_13_4.hist') إلى (preset_id, field)."""
    if raw is None:
        return None, default_field
    s = str(raw).strip()
    field = (explicit_field or "").strip().lower() or default_field
    if "." in s:
        base, dot_field = s.split(".", 1)
        dot_field = dot_field.strip().lower()
        if dot_field in _VALID_FIELDS:
            field = dot_field
        pid = normalize_preset_id(base)
        return pid, field
    pid = normalize_preset_id(s)
    return pid, field if field in _VALID_FIELDS else default_field


def _is_finite(v: Any) -> bool:
    if v is None:
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _get_series(
    series_map: Dict[str, List[Optional[float]]],
    preset_id: str,
    field: str,
) -> Optional[List[Optional[float]]]:
    key = f"macd_{preset_id}_{field}"
    arr = series_map.get(key)
    return arr if isinstance(arr, list) else None


def extract_used_preset_ids(rules: Optional[Sequence[Dict[str, Any]]]) -> List[str]:
    """يستخرج جميع معرّفات الماكد المذكورة في قائمة شروط (بما فيها المجموعات المتداخلة)."""
    found: List[str] = []
    seen: Set[str] = set()

    def _walk(items: Any) -> None:
        if not isinstance(items, (list, tuple)):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            if "rules" in item and isinstance(item.get("rules"), (list, tuple)):
                _walk(item["rules"])
                continue
            for k in ("left", "preset", "id", "right"):
                raw = item.get(k)
                if raw is None or isinstance(raw, (int, float)):
                    continue
                if str(raw).strip().lower() in ("zero", "signal", "line", "hist"):
                    continue
                pid, _ = _parse_operand(raw)
                if pid and pid not in seen:
                    seen.add(pid)
                    found.append(pid)

    _walk(rules)
    return found


def resolve_export_preset_ids(
    export_enabled: bool = False,
    export_keys: Optional[Sequence[str]] = None,
    entry_rules: Optional[Sequence[Dict[str, Any]]] = None,
    exit_rules: Optional[Sequence[Dict[str, Any]]] = None,
    auto_export_used: bool = True,
) -> List[str]:
    """يحدد قائمة الماكدات المطلوب تصديرها لشارت الباك-تست بدقة.

    - إذا export_enabled=True و export_keys فارغة أو تحتوي 'all' ⇒ كل الـ 26 ماكد.
    - إذا export_keys غير فارغة ⇒ المفاتيح المطلوبة فقط (أو الكل عند 'all').
    - إذا auto_export_used=True ⇒ يُضاف تلقائياً أي ماكد مذكور في شروط الدخول/الخروج.
    """
    raw_keys = [str(k).strip() for k in (export_keys or []) if str(k).strip()]
    want_all = any(k.lower() in ("all", "*") for k in raw_keys) or (export_enabled and not raw_keys)
    if want_all:
        return list(ALL_PRESET_IDS)

    ordered: List[str] = []
    seen: Set[str] = set()
    for k in raw_keys:
        pid = normalize_preset_id(k)
        if pid and pid not in seen:
            seen.add(pid)
            ordered.append(pid)

    if auto_export_used:
        for pid in extract_used_preset_ids(entry_rules) + extract_used_preset_ids(exit_rules):
            if pid not in seen:
                seen.add(pid)
                ordered.append(pid)

    return ordered


def required_htf_warmup_timeframes(preset_ids: Iterable[str]) -> List[str]:
    """يحدد الفريمات العليا التي نحتاج جلب إحمائها الحقيقي من Binance/DB للمصفوفة."""
    tfs: Set[str] = set()
    for pid in preset_ids:
        meta = _PRESET_MAP.get(pid)
        if not meta:
            continue
        tk = meta["tf_key"]
        if tk == "1h":
            tfs.add("1h")
        elif tk == "4h":
            tfs.add("4h")
        elif tk in ("1d", "2d"):
            tfs.add("1d")
        elif tk == "3d":
            tfs.add("3d")
            tfs.add("1d")
        elif tk in ("1w", "2w"):
            tfs.add("1w")
        elif tk == "1mo":
            tfs.add("1M")
    # ترتيب ثابت
    order = ["1h", "4h", "1d", "3d", "1w", "1M"]
    return [tf for tf in order if tf in tfs]


def _apply_confirm_bars(raw: List[bool], confirm_bars: int) -> List[bool]:
    cb = max(1, int(confirm_bars or 1))
    if cb <= 1:
        return raw
    out = [False] * len(raw)
    streak = 0
    for i, ok in enumerate(raw):
        if ok:
            streak += 1
            if streak >= cb:
                out[i] = True
        else:
            streak = 0
    return out


def _eval_single_rule_with_grace(
    rule: Dict[str, Any],
    series_map: Dict[str, List[Optional[float]]],
    n: int,
    *,
    new_listing_grace: bool = False,
    d1_formed: Optional[List[bool]] = None,
) -> Tuple[List[bool], List[bool]]:
    """يُقيّم قاعدة واحدة ويُعيد (passed, skipped_new_listing) بطول n.
    لا يكون skipped_new_listing[i]=True إلا عندما يكون new_listing_grace=True
    والقاعدة تعتمد على فريم أكبر من اليومي (2d/3d/1w) غير متكوّن (NaN)
    بينما فريم اليومي 1d متكوّن عند نفس الشمعة (حداثة إدراج مؤكّدة لا فشل جلب)."""
    no_skip = [False] * n
    if "rules" in rule and isinstance(rule.get("rules"), (list, tuple)):
        res = evaluate_macd_matrix_rules(
            rules=rule["rules"],
            series_map=series_map,
            n=n,
            mode=str(rule.get("mode", "all")),
            min_pass=rule.get("min_pass"),
            new_listing_grace=new_listing_grace,
        )
        return res, no_skip

    op_raw = str(rule.get("op") or "is_positive").strip().lower()
    op = _OP_ALIASES.get(op_raw)
    if not op:
        return [False] * n, no_skip

    left_raw = rule.get("left") if rule.get("left") is not None else (rule.get("preset") or rule.get("id"))
    left_pid, left_field = _parse_operand(left_raw, rule.get("left_field"), default_field="line")
    if not left_pid:
        return [False] * n, no_skip

    confirm_bars = max(1, int(rule.get("confirm_bars", 1) or 1))
    raw_ok = [False] * n
    skipped = [False] * n
    left_above_1d = _is_grace_htf_preset(left_pid)
    _rule_grace = bool(new_listing_grace and (rule.get("grace", True) is not False))
    can_grace_left = bool(_rule_grace and left_above_1d and d1_formed is not None)

    # --- عمليات أحادية ---
    if op == "is_positive":
        pos_arr = _get_series(series_map, left_pid, "pos")
        if pos_arr is None or len(pos_arr) < n:
            if can_grace_left:
                skipped = list(d1_formed)
            return raw_ok, skipped
        for i in range(n):
            v = pos_arr[i]
            if _is_finite(v):
                if float(v) > 0.5:
                    raw_ok[i] = True
            elif can_grace_left and d1_formed[i]:
                skipped[i] = True
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    if op == "is_negative":
        hist_arr = _get_series(series_map, left_pid, "hist")
        if hist_arr is None or len(hist_arr) < n:
            if can_grace_left:
                skipped = list(d1_formed)
            return raw_ok, skipped
        for i in range(n):
            v = hist_arr[i]
            if _is_finite(v):
                if float(v) < 0.0:
                    raw_ok[i] = True
            elif can_grace_left and d1_formed[i]:
                skipped[i] = True
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    if op == "above_zero":
        az_arr = _get_series(series_map, left_pid, "above_zero")
        if az_arr is None or len(az_arr) < n:
            if can_grace_left:
                skipped = list(d1_formed)
            return raw_ok, skipped
        for i in range(n):
            v = az_arr[i]
            if _is_finite(v):
                if float(v) > 0.5:
                    raw_ok[i] = True
            elif can_grace_left and d1_formed[i]:
                skipped[i] = True
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    if op == "below_zero":
        line_arr = _get_series(series_map, left_pid, "line")
        if line_arr is None or len(line_arr) < n:
            if can_grace_left:
                skipped = list(d1_formed)
            return raw_ok, skipped
        for i in range(n):
            v = line_arr[i]
            if _is_finite(v):
                if float(v) < 0.0:
                    raw_ok[i] = True
            elif can_grace_left and d1_formed[i]:
                skipped[i] = True
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    # --- عمليات ثنائية (مقارنة خط بخط آخر أو برقم ثابت أو تقاطع) ---
    left_arr = _get_series(series_map, left_pid, left_field)
    right_arr: Optional[List[Optional[float]]] = None
    const_val: Optional[float] = None
    right_above_1d = False

    right_raw = rule.get("right")
    if right_raw is not None:
        if isinstance(right_raw, (int, float)):
            const_val = float(right_raw)
        else:
            r_str = str(right_raw).strip().lower()
            if r_str == "zero":
                const_val = 0.0
            elif r_str in ("signal", "line", "hist"):
                right_arr = _get_series(series_map, left_pid, r_str)
                right_above_1d = left_above_1d
            else:
                r_pid, r_field = _parse_operand(right_raw, rule.get("right_field"), default_field=left_field)
                if r_pid:
                    right_arr = _get_series(series_map, r_pid, r_field)
                    right_above_1d = _is_grace_htf_preset(r_pid)
    elif rule.get("value") is not None:
        try:
            const_val = float(rule["value"])
        except (TypeError, ValueError):
            const_val = None
    else:
        if op in ("cross_above", "cross_below"):
            right_arr = _get_series(series_map, left_pid, "signal")
            right_above_1d = left_above_1d

    can_grace_right = bool(_rule_grace and right_above_1d and d1_formed is not None)
    if left_arr is None or len(left_arr) < n:
        if can_grace_left:
            skipped = list(d1_formed)
        return raw_ok, skipped
    if right_arr is None and const_val is None:
        if can_grace_right:
            skipped = list(d1_formed)
        return raw_ok, skipped
    if right_arr is not None and len(right_arr) < n:
        if can_grace_right:
            skipped = list(d1_formed)
        return raw_ok, skipped

    if op in (">", ">=", "<", "<="):
        for i in range(n):
            lv = left_arr[i]
            rv = right_arr[i] if right_arr is not None else const_val
            l_ok = _is_finite(lv)
            r_ok = _is_finite(rv)
            if not (l_ok and r_ok):
                if d1_formed is not None and d1_formed[i]:
                    if (not l_ok and can_grace_left and (r_ok or can_grace_right)) or (
                        not r_ok and can_grace_right and (l_ok or can_grace_left)
                    ):
                        skipped[i] = True
                continue
            lf, rf = float(lv), float(rv)
            if op == ">":
                raw_ok[i] = lf > rf
            elif op == ">=":
                raw_ok[i] = lf >= rf
            elif op == "<":
                raw_ok[i] = lf < rf
            elif op == "<=":
                raw_ok[i] = lf <= rf
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    if op in ("cross_above", "cross_below"):
        for i in range(1, n):
            lv0, lv1 = left_arr[i - 1], left_arr[i]
            rv0 = right_arr[i - 1] if right_arr is not None else const_val
            rv1 = right_arr[i] if right_arr is not None else const_val
            if not (_is_finite(lv0) and _is_finite(lv1) and _is_finite(rv0) and _is_finite(rv1)):
                if d1_formed is not None and d1_formed[i] and (can_grace_left or can_grace_right):
                    skipped[i] = True
                continue
            lf0, lf1 = float(lv0), float(lv1)
            rf0, rf1 = float(rv0), float(rv1)
            if op == "cross_above":
                raw_ok[i] = (lf0 <= rf0) and (lf1 > rf1)
            else:
                raw_ok[i] = (lf0 >= rf0) and (lf1 < rf1)
        return _apply_confirm_bars(raw_ok, confirm_bars), skipped

    return raw_ok, skipped


def evaluate_macd_matrix_rules(
    rules: Optional[Sequence[Dict[str, Any]]],
    series_map: Dict[str, List[Optional[float]]],
    n: int,
    mode: str = "all",
    min_pass: Optional[int] = None,
    *,
    new_listing_grace: bool = False,
) -> List[bool]:
    """يُقيّم مجموعة قواعد مرنة (all / any / min_pass) ويعيد مصفوفة منطقية بطول n.
    عند تفعيل new_listing_grace=True (للدخول فقط): أي شرط على فريم أكبر من اليومي (2d/3d/1w)
    لم يتكوّن بعد بسبب حداثة الإدراج (مع تكوّن 1d) يُتجاهل تلقائياً ويُقيّم الباقي فقط."""
    if not rules or n <= 0:
        return [True] * n

    valid_rules = [r for r in rules if isinstance(r, dict)]
    if not valid_rules:
        return [True] * n

    d1_formed = _compute_h4_formed_mask(series_map, n) if new_listing_grace else None
    evals = [
        _eval_single_rule_with_grace(
            r, series_map, n,
            new_listing_grace=new_listing_grace,
            d1_formed=d1_formed,
        )
        for r in valid_rules
    ]
    per_rule: List[List[bool]] = [e[0] for e in evals]
    per_skip: List[List[bool]] = [e[1] for e in evals]
    m = len(per_rule)
    mode_norm = str(mode or "all").strip().lower()

    if mode_norm in ("any", "or"):
        base_threshold = 1
    elif mode_norm in ("min_pass", "at_least", "quorum"):
        base_threshold = max(1, min(m, int(min_pass or 1)))
    else:
        base_threshold = m  # "all" / "and"

    out = [False] * n
    for i in range(n):
        passed = 0
        avail = 0
        for idx in range(m):
            if per_skip[idx][i]:
                continue
            avail += 1
            if per_rule[idx][i]:
                passed += 1
        if avail <= 0:
            out[i] = False
        elif avail == m:
            out[i] = passed >= base_threshold
        elif mode_norm in ("any", "or"):
            out[i] = passed >= 1
        elif mode_norm in ("min_pass", "at_least", "quorum"):
            eff_thresh = min(avail, max(1, int(round(avail * base_threshold / m))))
            out[i] = passed >= eff_thresh
        else:
            # "all" / "and": كل الشروط المتكوّنة فعلياً يجب أن تنجح
            out[i] = passed >= avail
    return out


def build_macd_matrix_backtest_summary(
    *,
    export_preset_ids: Sequence[str],
    entry_rules: Optional[Sequence[Dict[str, Any]]],
    entry_mode: str,
    entry_min_pass: Optional[int],
    exit_rules: Optional[Sequence[Dict[str, Any]]],
    exit_mode: str,
    exit_min_pass: Optional[int],
    entry_ok_arr: Optional[Sequence[bool]],
    exit_hit_arr: Optional[Sequence[bool]],
    warmup_sources: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """ملخص ميتاداتا خفيف يُحفظ في chart_data.macd_matrix للفرونت والتدقيق."""
    exported_meta = [
        {
            "id": pid,
            "timeframe": _PRESET_MAP[pid]["timeframe"],
            "tf_key": _PRESET_MAP[pid]["tf_key"],
            "fast": _PRESET_MAP[pid]["fast"],
            "slow": _PRESET_MAP[pid]["slow"],
            "signal": _PRESET_MAP[pid]["signal"],
            "series_keys": {
                "line": f"macd_{pid}_line",
                "signal": f"macd_{pid}_signal",
                "hist": f"macd_{pid}_hist",
                "pos": f"macd_{pid}_pos",
                "above_zero": f"macd_{pid}_above_zero",
            },
        }
        for pid in export_preset_ids
        if pid in _PRESET_MAP
    ]
    return {
        "spec": MACD_MATRIX_SPEC,
        "rules_spec": "MACD-MATRIX-RULES1",
        "exported_count": len(exported_meta),
        "exported_presets": exported_meta,
        "entry_rules_active": bool(entry_rules),
        "entry_mode": entry_mode,
        "entry_min_pass": entry_min_pass,
        "entry_rules": list(entry_rules or []),
        "entry_ok_bars": int(sum(1 for x in entry_ok_arr if x)) if entry_ok_arr is not None else None,
        "exit_rules_active": bool(exit_rules),
        "exit_mode": exit_mode,
        "exit_min_pass": exit_min_pass,
        "exit_rules": list(exit_rules or []),
        "exit_hit_bars": int(sum(1 for x in exit_hit_arr if x)) if exit_hit_arr is not None else None,
        "warmup_bars_by_tf": dict(warmup_sources or {}),
    }
