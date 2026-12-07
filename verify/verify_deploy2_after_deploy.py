#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DEPLOY2 — فحص ما بعد النشر على السيرفر (دقيقتان).

يحمّل جيسون الإنتاج الحقيقي نفسه (payload_LMR_10002229_STRKUSDT.json)،
يقصّر نافذته إلى 3 أيام، ثم يطلقه عبر POST /api/v1/backtest1/run
وينتظر ويستخرج النتيجة ويفحص:

  1) المهمة تكتمل عبر العقد الرسمي (فشل ⇒ مشكلة نشر).
  2) lmr_gates.warmup_sources == real-candles و first_valid_index == 0
     ← إثبات أن FIX-LMR-WARMUP-TF (إصلاح إحماء 1D/3D الحقيقي) عامل.
  3) عدّادات البوابة (execution_gates / blocked) موجودة في النتيجة.

الاستخدام (من مجلد الحزمة):
  python3 verify/verify_deploy2_after_deploy.py --server http://161.97.73.73.254:8000
  python3 verify/verify_deploy2_after_deploy.py --server http://127.0.0.1:8000 --days 3 --poll 5
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PAYLOAD = os.path.join(HERE, "..", "payloads", "payload_LMR_10002229_STRKUSDT.json")


def http(method: str, url: str, body=None, timeout: int = 60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True, help="مثال: http://161.97.73.73.254:8000")
    ap.add_argument("--payload", default=DEFAULT_PAYLOAD,
                    help="جيسون الإنتاج المراد اختباره (افتراضياً LMR 10002229)")
    ap.add_argument("--start", default="2026-04-20T00:00:00Z", help="بداية نافذة الفحص القصيرة")
    ap.add_argument("--end", default="2026-04-23T00:00:00Z", help="نهاية نافذة الفحص القصيرة")
    ap.add_argument("--poll", type=float, default=5.0, help="فاصل التحقق بالثواني")
    args = ap.parse_args()
    S = args.server.rstrip("/")

    if not os.path.exists(args.payload):
        print(f"FAIL: جيسون غير موجود: {args.payload}")
        sys.exit(1)

    # جيسون الإنتاج الحقيقي نفسه — نقصر النافذة فقط ونوسم الفحص
    payload = json.load(open(args.payload, encoding="utf-8"))
    payload["start_date"] = args.start
    payload["end_date"] = args.end
    payload["name"] = f"DEPLOY2-SMOKE · {payload.get('symbol')} · فحص ما بعد النشر ({args.start[:10]}→{args.end[:10]})"
    payload["description"] = ("تشغيل تحقق قصير بعد نشر حزمة LMR-GATES1-DEPLOY2 (نفس جيسون الإنتاج مقصور النافذة): "
                             "يثبت (1) اكتمال المهمة عبر العقد الرسمي، (2) warmup_source=real-candles و "
                             "first_valid_index=0 ← إصلاح FIX-LMR-WARMUP-TF عامل، (3) عدّادات بوابة التنفيذ موجودة.")

    print(f"[1/4] إطلاق فحص قصير على {S} من {os.path.basename(args.payload)} ...")
    r = http("POST", f"{S}/api/v1/backtest1/run", payload)
    task_id = r.get("task_id") or (r.get("data") or {}).get("task_id")
    if not task_id:
        print("FAIL: لم يعد العقد بـ task_id — الاستجابة:", json.dumps(r, ensure_ascii=False)[:400])
        sys.exit(1)
    print("     task_id:", task_id)

    print("[2/4] انتظار الاكتمال ...")
    backtest_id, st = None, None
    t0 = time.time()
    while time.time() - t0 < 900:
        time.sleep(args.poll)
        st = http("GET", f"{S}/api/v1/backtest1/status/{task_id}")
        state = (st.get("state") or st.get("status") or (st.get("data") or {}).get("state") or "").upper()
        if state in ("SUCCESS", "COMPLETED", "DONE", "SUCCEEDED"):
            backtest_id = st.get("backtest_id") or (st.get("data") or {}).get("backtest_id") or task_id
            break
        if state in ("FAILURE", "FAILED", "ERROR", "REVOKED"):
            print("FAIL: المهمة فشلت — الخطأ:")
            print("      ", st.get("error") or st.get("error_detail") or json.dumps(st, ensure_ascii=False)[:600])
            sys.exit(1)
        print(f"     ... {state or 'PENDING'} {int(time.time() - t0)}s)")
    else:
        print("FAIL: مهلة 15 دقيقة دون اكتمال")
        sys.exit(1)
    print(f"     اكتملت خلال {int(time.time() - t0)}s · backtest_id={backtest_id}")

    print(f"[3/4] جلب النتيجة ({backtest_id}) ...")
    ok = True
    blob = ""
    summary = {}
    result = {}
    try:
        got = http("GET", f"{S}/api/v1/backtest1/get/{backtest_id}", timeout=180)
        result = got.get("data") if isinstance(got.get("data"), dict) else got
        summary = result.get("summary") or {}
        blob = json.dumps(result, ensure_ascii=False)
    except Exception as e:
        print(f"     (get لم يستجب: {e} — سأكمل بفحص البوابة عبر status/الاستجابات)")

    print("[4/4] الفحوصات:")

    # قسم lmr_gates في النتيجة (مواقع محتملة حسب إصدار المخرجات)
    lmr = None
    for path in (("chart_data", "lmr_gates"), ("result", "chart_data", "lmr_gates"),
                 ("result", "lmr_gates"), ("lmr_gates",)):
        node = result
        for k in path:
            node = (node or {}).get(k) if isinstance(node, dict) else None
        if isinstance(node, dict):
            lmr = node
            break
    if lmr is None and '"warmup_sources"' in blob:
        # استخراج نصي احتياطي (المسلسل قد يضمه في موضع آخر)
        import re
        m = re.search(r'"warmup_sources"\s*:\s*\[([^\]]*)\]', blob)
        m2 = re.search(r'"first_valid_index"\s*:\s*\[([^\]]*)\]', blob)
        if m:
            lmr = {"warmup_sources": m.group(1), "first_valid_index": (m2.group(1) if m2 else "?")}
    if lmr is None:
        ok = False
        print("FAIL 1: قسم lmr_gates غير موجود → ملفات النواة القديمة أو لم يُعد تشغيل API+worker معاً (أو الحفظ الخفيف BT_LIGHT_SAVE=1 يمنع chart_data — أعد الفحص بلا حفظ خفيف)")
    else:
        htf = lmr.get("htf_mode")
        print(f"     htf_mode = {htf}")
        # حقول الإحماء داخل by_symbol.{SYM}.instances[] (macd_upper / macd_lower / rsi)
        insts = []
        for sym_info in (lmr.get("by_symbol") or {}).values():
            insts.extend(sym_info.get("instances") or [])
        ws = [str(i.get("warmup_source")) for i in insts]
        fv = [i.get("first_valid_index") for i in insts]
        rb = [i.get("warmup_real_bars") for i in insts]
        print(f"     warmup_sources (لكل مؤشر) = {ws}")
        print(f"     warmup_real_bars = {rb}")
        print(f"     first_valid_index = {fv}")
        if insts and all("real-candles" in w for w in ws):
            print("PASS 1: الإحماء الحقيقي يعمل (real-candles لكل المؤشرات) → FIX-LMR-WARMUP-TF مُفعّل")
        else:
            ok = False
            print("FAIL 1: warmup_source ليست real-candles → engine1.py القديم أو worker لم يُعد تشغيله — راجع INSTALL §3(د)")
        if insts and all(v == 0 for v in fv if v is not None):
            print("PASS 2: القيم صالحة من أول شمعة داخل النافذة (first_valid_index=0)")
        else:
            ok = False
            print("FAIL 2: first_valid_index ليس 0 — الإحماء الحقيقي لم يصل")

    # فحص 3: تسجيل بوابة LMR في math_audit (محفوظ دائماً حتى مع الحفظ الخفيف)
    ma = summary.get("math_audit") or {}
    eg = ma.get("execution_gates") or {}
    gates_names = ""
    for sym_info in (eg.get("by_symbol") or {}).values():
        gates_names += " ".join(str(g) for g in (sym_info or {}).get("gates") or [])
    if "LMR" in gates_names:
        print("PASS 3: بوابة LMR-LIVE مسجلة ومفعلة في math_audit.execution_gates —", gates_names[:110])
    elif "execution_gates" in blob:
        ok = False
        print("FAIL 3: execution_gates موجودة بلا بوابة LMR → الحمولة/الكود قديم")
    else:
        print("WARN 3: لم أجد execution_gates صراحة — راجع النتيجة يدوياً")

    print()
    print("النتيجة:", "PASS — الحزمة منشورة وتعمل كما اختُبرت محلياً" if ok
          else "FAIL — راجع INSTALL-LMR-GATES1-DEPLOY2-AR.md §3 و§8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
