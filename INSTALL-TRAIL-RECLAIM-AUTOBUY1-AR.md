# حزمة الدمج `TRAIL-RECLAIM-AUTOBUY1` — الدخول المباشر عند استرداد شمعة التريلينق بشمعتين (`trailing_reclaim_auto_buy`)

## الملخص
إضافة الحقل الاختياري **`trailing_reclaim_auto_buy: bool = False`** في `BacktestConfig` (افتراضياً `False` → توافق خلفي 100% بت-بت مع كل الاختبارات القائمة):
- عند تفعيله (`"trailing_reclaim_auto_buy": true` مع `trailing_reclaim_gate: true`):
  - فور إغلاق **`trailing_reclaim_bars` (2) شموع متتالية** فوق قمة شمعة التريلينق، ومع تحقق رصة `EMA` و `EMA(1500)` (إن وجد)، **يفتح النظام صفقة شراء مباشرة عند افتتاح الشمعة التالية** بالحجم المعزّز (`$100`) دون انتظار إشارة فيبو `S1/S2/S3` جديدة!
  - وتخضع الصفقة تلقائياً لـ `max_positions` و `pyramid_only_in_profit` و `take_profit_splits` و `trailing_stop_percent` و `execution_gates`.

## الملفات المشمولة (ملفان فقط في الباك اند + اختبار تحقق)
1. `app/backtest/schemas.py`
2. `app/backtest/engine1.py`
3. `verify/verify_trailing_reclaim_autobuy.py`

> لم يتم لمس أي ملف من ملفات `EXEC` أو الأمان أو المصادقة.

## التثبيت على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o TRAIL_RECLAIM_AUTOBUY1_MERGE_PACKAGE.zip
md5sum -c FILES-TRAIL-RECLAIM-AUTOBUY1.md5
python3 -m py_compile app/backtest/schemas.py app/backtest/engine1.py
python3 -m verify.verify_trailing_reclaim_autobuy
python3 -m verify.verify_trailing_reclaim_cycle
python3 -m verify.verify_trailing_reclaim_gate
```
ثم أعد تشغيل `uvicorn` و `celery` وأخبرني لنُعيد اختبار `#10002206` كامل المدى (`2022 → 2026`) مع `"trailing_reclaim_auto_buy": true`!
