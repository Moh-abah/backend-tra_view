# حزمة الدمج `PASS-IF-MISSING1` — تمرير الشرط عند عدم تكوّن المؤشر بعد (`pass_if_missing`)

## الغرض
إضافة الحقل الاختياري `pass_if_missing: bool = False` على الشرط الفردي `Condition`، بحيث عند تفعيله (`"pass_if_missing": true`) على شروط `EMA(1500)`:
- **قبل تكوّن `EMA(1500)`** (فترة الإحماء الأولى ~62.5 يوماً حيث القيمة `NaN / None`) ← يمرّ الشرط بـ `True` (**لا يمنع الدخول**).
- **بمجرد تكوّن `EMA(1500)` وتهيّئه** ← يُطبَّق الشرط بصرامة كاملة (`close >= EMA(1500)` و `EMA(500) > EMA(1500)`).
- **الافتراضي `False`**: توافق خلفي 100% بت-بت مع كل الاستراتيجيات والاختبارات السابقة.

## الملفات المشمولة (ملفان فقط في الباك اند + اختبار تحقق)
1. `app/services/strategy/schemas.py` — إضافة `pass_if_missing: bool = False` في `Condition`.
2. `app/services/strategy/conditions.py` — احترام `pass_if_missing` عند كون أحد طرفي الشرط `None` (سواء في المقارنات العادية أو التقاطعات).
3. `verify/verify_pass_if_missing.py` — بطارية تحقق من 4 اختبارات (`4/4 PASS`).

> لم يتم لمس أي ملف من ملفات `EXEC` أو الأمان أو المصادقة.

## خطوات التثبيت على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o PASS_IF_MISSING1_MERGE_PACKAGE.zip
md5sum -c FILES-PASS-IF-MISSING1.md5
python3 -m py_compile app/services/strategy/schemas.py app/services/strategy/conditions.py
python3 -m verify.verify_pass_if_missing
```
ثم أعد تشغيل `uvicorn` و `celery` كالمعتاد.

## مثال الاستخدام في `entry_rules`
```json
{
  "type": "indicator_value",
  "operator": ">=",
  "left_value": "price:close",
  "right_value": "indicator:mtf_ema:ind_mtfema_value",
  "pass_if_missing": true
}
```
