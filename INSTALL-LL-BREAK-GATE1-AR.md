# دليل الدمج السريع — `LL-BREAK-GATE1` (بوابة تجاوز أدنى قمة LL)

## 1) محتويات الحزمة الكاملة
```
LL-BREAK-GATE1-PACKAGE/
├── INSTALL-LL-BREAK-GATE1-AR.md              (دليل التثبيت)
├── LL-BREAK-GATE1-FRONTEND-REPORT-AR.md      (تقرير ومواصفة التكامل لوكيل الواجهة)
├── LL-BREAK-GATE1-DATA-PACKAGE.json          (عينة بيانات شارت وباك-تست محلي حقيقية)
├── PAYLOAD-LL-A-GATE-ONLY-NO-EMA.json        (حمولة اختبار A: البوابة الجديدة بدون EMA)
├── PAYLOAD-LL-B-NEW-STRATEGY-10002201.json   (حمولة اختبار B: تكوين #10002201 الكامل + البوابة الجديدة)
└── MERGE-LL-BREAK-GATE1/
    ├── MANIFEST-LL-BREAK-GATE1.json          (بصمات MD5 والأحجام للـ 8 ملفات)
    ├── verify/verify_ll_break_gate.py        (اختبار التحقق الشامل)
    └── app/                                  (8 ملفات باك-اند جاهزة للاستبدال المباشر)
        ├── backtest/engine1.py
        ├── backtest/schemas.py
        ├── services/indicators/overlay_columns.py
        ├── services/indicators/overlays.py
        ├── services/indicators/overlays_zlf_e2e_trendy_quantum.py
        ├── services/indicators/overlays_zlf_e2e_trendy_quantum_ema.py
        ├── services/indicators/overlays_zlf_e2e_trendy_quantum_ema_mom.py
        └── tasks/backtest_tasks.py
```
> لم يتم لمس أي ملف من ملفات `EXEC` أو الأمان أو المصادقة.

## 2) التثبيت على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o LL-BREAK-GATE1-PACKAGE.zip
cp -r LL-BREAK-GATE1-PACKAGE/MERGE-LL-BREAK-GATE1/app/* app/
cp -r LL-BREAK-GATE1-PACKAGE/MERGE-LL-BREAK-GATE1/verify/* verify/
python3 -m py_compile \
  app/services/indicators/overlays_zlf_e2e_trendy_quantum.py \
  app/services/indicators/overlays_zlf_e2e_trendy_quantum_ema.py \
  app/services/indicators/overlays_zlf_e2e_trendy_quantum_ema_mom.py \
  app/services/indicators/overlays.py \
  app/services/indicators/overlay_columns.py \
  app/backtest/schemas.py \
  app/backtest/engine1.py \
  app/tasks/backtest_tasks.py
python3 -m verify.verify_ll_break_gate
```
ثم أعد تشغيل `uvicorn` و `celery` وجرّب إرسال `PAYLOAD-LL-A-GATE-ONLY-NO-EMA.json` ثم `PAYLOAD-LL-B-NEW-STRATEGY-10002201.json` عبر `POST /api/v1/backtest1/run`.
