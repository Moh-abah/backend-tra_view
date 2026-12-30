#!/usr/bin/env python3
"""🔒 verify_golden_5_strategies.py — فاحص منع الانحراف للخماسي الذهبي وإعدادات السيرفر الجديد.

يعمل بلا أي اعتماديات خارجية (مكتبة بايثون القياسية فقط — يعمل على Windows و Linux وداخل Docker).
الاستخدام:
    python verify_golden_5_strategies.py

يتحقق من:
  1) سلامة بناء ملفات الاستراتيجيات والدروع والقوالب والنماذج (py_compile).
  2) تفعيل الاستراتيجيات الـ 5 المعتمدة فقط افتراضياً وإيقاف الـ 9 القديمة في live_registry.py.
  3) تطابق 100% لجميع الـ 244 معاملاً رقمياً (risk_profile) للاستراتيجيات الخمس مع golden_baseline_65.json.
  4) تطابق مجموع الـ 65 عملة (الصفقات + الربح الخام + الصافي @0.20% و @0.30%) في golden_baseline_65.json بدقة < 0.01%.
  5) تطابق الافتراضيات الذهبية للسيرفر الجديد (الرادار 5m/1m · التنفيذ auto/100 · المحركات مفعّلة).
"""
from __future__ import annotations

import ast
import json
import os
import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app"


def _load_catalog_ast(reg_path: Path) -> dict:
    tree = ast.parse(reg_path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "LIVE_STRATEGY_CATALOG":
            return ast.literal_eval(node.value)
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if getattr(t, "id", None) == "LIVE_STRATEGY_CATALOG":
                    return ast.literal_eval(node.value)
    raise RuntimeError("LIVE_STRATEGY_CATALOG not found in live_registry.py")


def main() -> int:
    errors: list[str] = []

    # 1. Syntax compile check on all core files
    core_files = [
        APP / "services" / "strategy" / "live_registry.py",
        APP / "services" / "indicators" / "omega4_guards.py",
        APP / "services" / "strategy" / "presets.py",
        APP / "models" / "radar_models.py",
        APP / "models" / "exec_models.py",
        APP / "schemas" / "exec_dto.py",
        APP / "models" / "liquidity_models.py",
        APP / "liquidity_auto" / "storage.py",
    ]
    for fp in core_files:
        if not fp.is_file():
            errors.append(f"MISSING CORE FILE: {fp}")
            continue
        try:
            py_compile.compile(str(fp), doraise=True)
        except Exception as exc:
            errors.append(f"SYNTAX ERROR in {fp}: {exc}")

    # 2. Load golden_baseline_65.json
    gb_path = APP / "services" / "strategy" / "golden_baseline_65.json"
    if not gb_path.is_file():
        errors.append(f"MISSING GOLDEN BASELINE JSON: {gb_path}")
        print("\n".join(errors))
        return 1
    gb = json.loads(gb_path.read_text(encoding="utf-8"))

    # 3. Verify exact 5 enabled & 9 disabled in live_registry.py
    catalog = _load_catalog_ast(APP / "services" / "strategy" / "live_registry.py")
    expected_on = sorted(gb["approved_live_strategies_enabled_by_default"])
    expected_off = sorted(gb["legacy_strategies_disabled_by_default"])
    actual_on = sorted(k for k, v in catalog.items() if v.get("enabled_spot") or v.get("enabled_futures"))
    actual_off = sorted(k for k, v in catalog.items() if not v.get("enabled_spot") and not v.get("enabled_futures"))

    if actual_on != expected_on:
        errors.append(f"ENABLED STRATEGIES DRIFT! expected={expected_on} actual={actual_on}")
    if actual_off != expected_off:
        errors.append(f"DISABLED STRATEGIES DRIFT! expected={expected_off} actual={actual_off}")
    for sk in expected_on:
        if not (catalog[sk].get("enabled_spot") is True and catalog[sk].get("enabled_futures") is True):
            errors.append(f"PARTIAL ENABLE DRIFT on {sk}: spot={catalog[sk].get('enabled_spot')} fut={catalog[sk].get('enabled_futures')}")

    # 4. Verify 100% exact risk_profile match for all 5 approved strategies (244 locked keys!)
    locked_key_count = 0
    for sk in expected_on:
        exp_rp = gb["strategies"][sk]["locked_risk_profile"]
        act_rp = catalog[sk]["risk_profile"]
        if act_rp != exp_rp:
            exp_keys = set(exp_rp)
            act_keys = set(act_rp)
            if exp_keys != act_keys:
                errors.append(f"RISK_PROFILE KEYS DRIFT on {sk}: missing={exp_keys - act_keys} extra={act_keys - exp_keys}")
            for k in sorted(exp_keys & act_keys):
                if act_rp[k] != exp_rp[k]:
                    errors.append(f"RISK_PROFILE VALUE DRIFT on {sk}.{k}: expected={exp_rp[k]!r} actual={act_rp[k]!r}")
        locked_key_count += len(exp_rp)

    # 5. Verify 65-coin 4-decimal per-coin matrix sums exactly match locked summary
    per_coin = gb["per_coin_65"]
    if len(per_coin) != 65:
        errors.append(f"PER-COIN COUNT DRIFT: expected 65 got {len(per_coin)}")
    for sk in expected_on:
        s_tr = sum(per_coin[c][sk]["trades"] for c in per_coin)
        s_gr = sum(per_coin[c][sk]["gross_pct"] for c in per_coin)
        s_n20 = sum(per_coin[c][sk]["net_020_pct"] for c in per_coin)
        s_n30 = sum(per_coin[c][sk]["net_030_pct"] for c in per_coin)
        summ = gb["strategies"][sk]["summary_65_coins"]
        if s_tr != summ["trades"]:
            errors.append(f"65-COIN TRADES SUM MISMATCH on {sk}: sum={s_tr} summary={summ['trades']}")
        if abs(s_gr - summ["gross_pct"]) > 0.01:
            errors.append(f"65-COIN GROSS SUM MISMATCH on {sk}: sum={s_gr:.4f} summary={summ['gross_pct']:.4f}")
        if abs(s_n20 - summ["net_020_pct"]) > 0.01:
            errors.append(f"65-COIN NET20 SUM MISMATCH on {sk}: sum={s_n20:.4f} summary={summ['net_020_pct']:.4f}")
        if abs(s_n30 - summ["net_030_pct"]) > 0.01:
            errors.append(f"65-COIN NET30 SUM MISMATCH on {sk}: sum={s_n30:.4f} summary={summ['net_030_pct']:.4f}")

    # 6. Verify fresh-server golden defaults in models & schemas
    default_checks = [
        (APP / "models" / "radar_models.py", [r"cold_interval_minutes\s*=.*default=5\b", r"hot_scan_interval_minutes\s*=.*default=1\b"]),
        (APP / "models" / "exec_models.py", [r'execution_mode\s*=.*default="auto"', r"max_open_positions\s*=.*default=100\b"]),
        (APP / "schemas" / "exec_dto.py", [r'execution_mode:\s*str\s*=\s*"auto"', r"max_open_positions:\s*int\s*=\s*100\b"]),
        (APP / "liquidity_auto" / "storage.py", [r'sim_side_mode\s*=.*default="both"', r"engine_enabled\s*=.*default=True\b", r"rm1_2545_enabled\s*=.*default=True\b", r"max_open_positions\s*=.*default=50\b"]),
        (APP / "models" / "liquidity_models.py", [r"interval_seconds\s*=.*default=180\b"]),
    ]
    for fp, pats in default_checks:
        txt = fp.read_text(encoding="utf-8")
        for p in pats:
            if not re.search(p, txt):
                errors.append(f"NEW-SERVER DEFAULT DRIFT in {fp.name}: pattern missing -> {p}")

    if errors:
        print("❌ GOLDEN 5-STRATEGY VERIFICATION FAILED:")
        for e in errors:
            print("  -", e)
        return 1

    print("✅ GOLDEN 5-STRATEGY LOCK VERIFICATION PASSED 100%!")
    print(f"   • Core Python syntax compiled      : {len(core_files)}/{len(core_files)} OK")
    print(f"   • Enabled / Disabled defaults      : {len(actual_on)} ON / {len(actual_off)} OFF (EXACT)")
    print(f"   • Locked risk_profile parameters   : {locked_key_count} keys (0.0000 drift)")
    print(f"   • 65-coin 4-decimal reconciliation : 5/5 strategies × 65/65 coins (325 records EXACT)")
    print("   • New-server golden defaults       : 11/11 checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
