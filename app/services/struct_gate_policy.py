# -*- coding: utf-8 -*-
"""MGO (Macro-Gate-Off) — سياسة بوابة الهيكل الكبير المشتركة.

قرار صاحب القرار (2026-11-28): «بالنسبة لاستراتيجية المحرك — الشارت الحي
المركزي — يجب أن يسقط هذا الشرط لأنه لن ينفعنا ولن نحتاجه أصلًا».

ما هي البوابة؟ شرطان حرفيان في قواعد الدخول (S1/S2/S3) يقارنان محاور
الهيكل الكبير (زقزاق المحاور الكبرى المؤكدة بعكس R%):
    zzfetqe_struct_last_high > zzfetqe_struct_prev_high
    zzfetqe_struct_last_low  > zzfetqe_struct_prev_low

هذه الوحدة تنفّذ الإسقاط بسياسة واحدة قابلة للعكس — بلا لمس المؤشر
ولا محرك القواعد ولا أي استراتيجية أخرى:

  • الحي (evaluate_live_signal الحرفي):
      الأسبقية: struct_gate الصريح في التكوين > متغير البيئة
      R7X_STRUCT_GATE > الافتراضي «off» (أمر المالك — البوابة تسقط).
      R7X_STRUCT_GATE=on يستعيدها حرفيًا (مفتاح رجوع فوري بلا نشر جديد).

  • الباك-تست (engine1):
      الأسببقية: struct_gate الصريح في حمولة strategy_config > الافتراضي
      «on» (حرفي بت-بت — الباك-تست تجارب يجب أن تبقى قابلة للتكرار).
      «زر التحكم»: أرسل "struct_gate": "off" داخل strategy_config.

  • أعمدة struct_* تظل تُحتسب وتُعرض على الشارت (شفافية بنائية —
    نفس فلسفة zone_gate/ema_gate: التعطيل يعطّل الشرط لا البيانات).

الأثر مقاسًا على السيرفر الحي (نوفمبر 2026 — مجلد macro-ab):
  ثيتا 2020-2021 (نفس تكوين #10001706):
    بوابة 22%:  +468.89% · 14 صفقة · WR 42.9% · PF 10.5 · DD 8.66%
    بوابة 15%:  +1635.08% · 17 صفقة · WR 70.6% · PF 21.4 · DD 8.66%
    بلا بوابة:  +1316.49% · 29 صفقة · WR 48.3% · PF 8.26 · DD 13.07%
  نايت (نافذة الرادار 2026-07-31→11-28 · نفس تكوين #10001751):
    بالبوابة:   0.0% · 0 صفقة (حجب كلي)
    بلا بوابة:  +74.85% · 6 صفقات · WR 66.7% · PF 48.5 · DD 0.74%
"""

import copy
import os
from typing import Any, Dict, List, Optional

# عمودا المقارنة اللذان يكوّنان شرط البوابة (أي شرط يلمس أحدها = شرط البوابة)
STRUCT_GATE_COLUMNS: tuple = (
    "zzfetqe_struct_last_high",
    "zzfetqe_struct_prev_high",
    "zzfetqe_struct_last_low",
    "zzfetqe_struct_prev_low",
)

STRUCT_GATE_ENV = "R7X_STRUCT_GATE"

_ON_WORDS = ("on", "true", "1", "yes", "keep", "verbatim")
_OFF_WORDS = ("off", "false", "0", "no", "drop", "none", "")


def normalize_struct_gate(raw: Any) -> Optional[str]:
    """تطبيع قيمة المفتاح → «on» / «off» / None (غير محدد)."""
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in _ON_WORDS:
        return "on"
    if s in _OFF_WORDS:
        return "off"
    return None


def config_struct_gate(strategy_config: Optional[Dict[str, Any]]) -> Optional[str]:
    """قراءة struct_gate الصريح من strategy_config (إن وُجد)."""
    if not isinstance(strategy_config, dict):
        return None
    return normalize_struct_gate(strategy_config.get("struct_gate"))


def resolve_struct_gate_mode(strategy_config: Optional[Dict[str, Any]] = None,
                             *, live: bool = False) -> str:
    """حسم وضع البوابة لهذا التشغيل.

    live=True  : صريح التكوين > R7X_STRUCT_GATE > «off» (أمر المالك).
    live=False : صريح التكوين > «on» (الباك-تست حرفي افتراضيًا).
    """
    explicit = config_struct_gate(strategy_config)
    if explicit is not None:
        return explicit
    if live:
        env_val = normalize_struct_gate(os.environ.get(STRUCT_GATE_ENV))
        if env_val is not None:
            return env_val
        return "off"
    return "on"


def strip_struct_conditions(strategy_config: Dict[str, Any]) -> int:
    """حذف شروط البوابة من قواعد الدخول — في نسخة معدلة (لا الأصل).

    يعيد عدد الشروط المحذوفة. لا يلمس exit_rules ولا المؤشرات ولا
    أي مفتاح آخر — حذف جراحي محصور بشروط and العليا التي تقارن
    أعمدة struct_*.
    """
    if not isinstance(strategy_config, dict):
        return 0
    removed = 0
    rules: List[Dict[str, Any]] = strategy_config.get("entry_rules") or []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        cond = rule.get("condition")
        if not isinstance(cond, dict) or cond.get("type") != "and":
            continue
        kept = []
        for c in cond.get("conditions") or []:
            if not isinstance(c, dict):
                kept.append(c)
                continue
            lv = str(c.get("left_value") or "")
            rv = str(c.get("right_value") or "")
            if any(col in lv or col in rv for col in STRUCT_GATE_COLUMNS):
                removed += 1
                continue
            kept.append(c)
        cond["conditions"] = kept
    return removed


def apply_struct_gate_policy(strategy_config: Optional[Dict[str, Any]],
                             *, live: bool = False) -> Dict[str, Any]:
    """تطبيق السياسة على نسخة عميقة — يعيد (النسخة، معلومات السياسة).

    mode=on  : لا شيء يُلمس (حرفي بت-بت).
    mode=off : يُحذف شرطا البوابة من كل قاعدة دخول + يُختم المفتاح
               struct_gate="off" على النسخة (يظهر في بصمة الكاش/التقارير).
    """
    info: Dict[str, Any] = {"mode": "on", "removed": 0, "source": "default"}
    if not isinstance(strategy_config, dict):
        info["mode"] = resolve_struct_gate_mode(None, live=live)
        return (None, info) if info["mode"] == "off" else (strategy_config, info)

    mode = resolve_struct_gate_mode(strategy_config, live=live)
    info["mode"] = mode

    if config_struct_gate(strategy_config) is not None:
        info["source"] = "config"
    elif live and normalize_struct_gate(os.environ.get(STRUCT_GATE_ENV)) is not None:
        info["source"] = "env:" + STRUCT_GATE_ENV

    if mode == "off":
        out = copy.deepcopy(strategy_config)
        removed = strip_struct_conditions(out)
        out["struct_gate"] = "off"
        info["removed"] = removed
        return out, info
    return strategy_config, info


def policy_echo(info: Dict[str, Any]) -> Dict[str, Any]:
    """بصمة السياسة للشفاَفية في meta النتائج."""
    mode = info.get("mode")
    echo: Dict[str, Any] = {
        "struct_gate": mode,
        "struct_conditions_removed": int(info.get("removed") or 0),
    }
    if mode == "off":
        echo["note"] = ("macro structure gate dropped — owner order "
                        "2026-11-28 (R7X_STRUCT_GATE=on يستعيدها)")
    echo["source"] = info.get("source") or "default"
    return echo
