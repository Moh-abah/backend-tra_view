# حزمة الدمج `TRAIL-RECLAIM-CYCLE1` — تحجيم الدورة المزدوج ($10 → استرداد التريلينق بشمعتين → $100 → كسرها يعيد النمط → تغيّر الاتجاه يصفّر الدورة)

## آلية العمل بدقة
عند تفعيل الحقول الاختيارية (كلها `None` افتراضياً → توافق خلفي 100% بت-بت مع كل الاختبارات القائمة):
- `trailing_reclaim_gate: true`
- `trailing_reclaim_bars: 2`
- `trailing_reclaim_initial_usd: 10.0` (الشراء الأولي في بداية كل دورة زقزاق `HH+HL`)
- `trailing_reclaim_boosted_usd: 100.0` (الشراء المعزّز بعد استرداد شمعة التريلينق بشمعتين؛ وعند عدم تحديده يستخدم `position_size_usd`)
- `trailing_reclaim_cycle_col: null` (يكتشف تلقائياً عمود بوابة الزقزاق `ind_zzfetqe_zone_on` أو `ind_zzfetq_zone_on`)

### تسلسل الحالات داخل المحرك (`engine1.py`)
1. **بداية دورة زقزاق `HH+HL` جديدة (`ind_zzfetqe_zone_on == 1`)**: كل إشارة شراء (`S1 / S2 / S3`) تشتري بـ **`$10`**.
2. **ضرب تريلينق ستوب**: تُقفل بوابة الدخول ويُثبّت مستوى قمة شمعة التريلينق (للشراء) — لا دخول جديد قبل الاسترداد.
3. **إغلاق شمعتين متتاليتين فوق قمة شمعة التريلينق**: تُفتح بوابة الدخول، ويترقّى حجم كل إشارة شراء بعدها إلى **`$100`** ويُحفظ مستوى الاسترداد.
4. **كسر مستوى الاسترداد (`close < مستوى قمة شمعة التريلينق`) أو ضرب تريلينق جديد**: يُعاد قفل البوابة ويتكرر نفس نمط انتظار إغلاق شمعتين فوقه ثم الشراء بـ **`$100`**.
5. **تغيّر اتجاه الزقزاق (`ind_zzfetqe_zone_on == 0` / خروج `LL+LH`)**: تتصفّر الدورة بالكامل (تُعاد البوابة مفتوحة والحجم إلى **`$10`**) لتبدأ الدورة الصاعدة التالية بنفس النمط من جديد.

## الملفات المشمولة (ملفان فقط في الباك اند + اختبار تحقق)
1. `app/backtest/schemas.py`
2. `app/backtest/engine1.py`
3. `verify/verify_trailing_reclaim_cycle.py`

> لم يتم لمس أي ملف من ملفات `EXEC` أو الأمان أو المصادقة.

## خطوات التثبيت على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o TRAIL_RECLAIM_CYCLE1_MERGE_PACKAGE.zip
md5sum -c FILES-TRAIL-RECLAIM-CYCLE1.md5
python3 -m py_compile app/backtest/schemas.py app/backtest/engine1.py
python3 -m verify.verify_trailing_reclaim_cycle
python3 -m verify.verify_trailing_reclaim_gate
```
ثم أعد تشغيل `uvicorn` و `celery` وأخبرني لنُعيد اختبار `#10002179` مباشرة بهذا النمط (`$10 → $100`).
