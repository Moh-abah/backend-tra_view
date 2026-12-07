#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DEPLOY2 — تحقق صحة الـ 16 payloads ضد عقد المنصة نفسه (BacktestRequest) قبل الحزم.
يستورد schema التطبيق مباشرة (لا خادم) ويتحقق بت-بت، ويعرض الحقول المقبولة لكل payload."""
import json
import glob
import os
import sys

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./db/trading.db")
os.environ.setdefault("SECRET_KEY", "local-dev-secret-key-0000000000000000")
os.environ.setdefault("DEBUG", "true")

sys.path.insert(0, os.getcwd())

from app.backtest.schemas import BacktestConfig as BacktestRequest  # noqa: E402


def main() -> None:
    files = sorted(glob.glob("payloads/payload_LMR_*.json") + glob.glob("payloads/payload_BASE_*.json"))
    assert len(files) == 16, f"متوقع 16 ملفاً، وجدت {len(files)}"
    fails = 0
    for f in files:
        p = json.load(open(f, encoding="utf-8"))
        try:
            req = BacktestRequest(**p)
            # التأكد أن الاسم والوصف وصلا فعلاً (لا يُهملان صامتاً)
            assert req.name and p["name"] in req.name, "الاسم لم يُستقبل"
            assert req.description and p["description"][:40] in (req.description or ""), "الوصف لم يُستقبل"
            # التأكد أن مؤشر المومنتوم وبوابة LMR وصلا فعلاً (فخ التجاهل الصامت)
            sc = req.strategy_config if isinstance(req.strategy_config, dict) else req.strategy_config.model_dump()
            inds = sc.get("indicators", []) or []
            has_mom = any((i.get("type") if isinstance(i, dict) else i.type) == "momentum" for i in inds)
            gates = sc.get("execution_gates", []) or []
            lmr_gate = any("ind_lmr_gate" in (g.get("column") if isinstance(g, dict) else g.column or "")
                            and (g.get("enabled", True) if isinstance(g, dict) else g.enabled)
                            for g in gates)
            is_lmr = "LMR" in f
            if is_lmr:
                assert has_mom, "مؤشر المومنتوم (LMR) غير مستقبل"
                assert lmr_gate, "بوابة ind_lmr_gate غير مستقبلة"
            else:
                assert not lmr_gate, "BASE يجب ألا يحمل بوابة LMR"
            print(f"OK   {f.split('payloads/')[1]:<38} name({len(req.name)}) desc({len(req.description)}) "
                  f"mom={'Y' if has_mom else '-'} lmr_gate={'Y' if lmr_gate else '-'}")
        except Exception as e:
            fails += 1
            print(f"FAIL {f}: {type(e).__name__}: {e}")
    print()
    if fails:
        print(f"FAILED: {fails}/16"); sys.exit(1)
    print("VALID: 16/16 — الأسماء والأوصاف وبوابات LMR مستقبَلة فعلاً في العقد الرسمي.")


if __name__ == "__main__":
    main()
