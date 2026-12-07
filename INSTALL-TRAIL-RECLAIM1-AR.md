# حزمة الدمج `TRAIL-RECLAIM1` — بوابة استرداد شمعة التريلينق ستوب بشمعتين

## 1) ماذا تضيف هذه الحزمة؟
إضافة **اختيارية 100% (`default = False` — صفر تأثير على أي باك تست سابق بت-بت)**:
- **`trailing_reclaim_gate: bool = False`**: عند تفعيلها (`true`) مع وجود `trailing_stop_percent`:
  1. بمجرد أن يضرب أي مركز (أساسي أو إضافي) **Trailing Stop**، تُقفل بوابة الدخول ويُثبّت مستوى **قمة شمعة التريلينق** (للشراء `LONG`) أو **قاعها** (للبيع `SHORT`).
  2. تُمنع جميع إشارات الدخول الجديدة (`s1 / s2 / s3` الأساسية والإضافية) ويُسجَّل كل منع في `skipped_entry_points` مع اسم البوابة `trailing_reclaim_gate`.
  3. لا تُفتح بوابة الدخول من جديد إلا بعد أن يعود السعر ويُغلق فوق قمة شمعة التريلينق (أو تحت قاعها للبيع) بعدد **`trailing_reclaim_bars`** شموع متتالية (افتراضياً **`2`** — «شمعتين متتاليتين»).
  4. فور الإغلاق الثاني المتتالي فوقها، تُفتح البوابة ويستأنف النظام التداول الطبيعي بشروطه `s1, s2, s3`.

## 2) الملفات المشمولة في الحزمة
1. `app/backtest/schemas.py` — إضافة الحقلين الاختياريين `trailing_reclaim_gate` و`trailing_reclaim_bars`.
2. `app/backtest/engine1.py` — آلة الحالة الكاملة (`TRAIL-RECLAIM1`) في مساري `next_open` و`signal_close` + تقارير `math_audit.trailing_reclaim_gate`.
3. `verify/verify_trailing_reclaim_gate.py` — اختبار تحقق ذاتي (`4/4 PASS`).

## 3) طريقة النشر على السيرفر (`~/TR_platform/backend/`)
```bash
cd ~/TR_platform/backend
unzip -o TRAIL_RECLAIM1_MERGE_PACKAGE.zip
md5sum -c FILES-TRAIL-RECLAIM1.md5
PYTHONPATH=. python3 verify/verify_trailing_reclaim_gate.py
# ثم أعد تشغيل uvicorn + celery
```

## 4) طريقة التفعيل في أي تكوين باك تست (JSON)
أضف السطرين التاليين في جذر حمولة الباك تست (بجوار `trailing_stop_percent`):
```json
"trailing_reclaim_gate": true,
"trailing_reclaim_bars": 2
```
