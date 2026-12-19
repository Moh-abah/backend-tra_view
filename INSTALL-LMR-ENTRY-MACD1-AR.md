# ✅ INSTALL — LMR-ENTRY-MACD1 · شرط دخول ماكدي 4 ساعات و1 ساعة (12/26/4)

**التاريخ:** 2026-12-12 · **المرجع:** المهمة 10002532 (PRO175+EXIT1 · BNBUSDT 1m · 2021)

---

## ١) ما هذه الحزمة؟

تنفيذ طلب صاحب القرار حرفياً:

> «اريد ان اضيف خطوط ماكد جديد جوار 3 ايام و1 يوم ويكون لهما عمل اخر — ماكد 4 ساعات 12/26/4 وماكد 1 ساعه 12/26/4 — ويكون لهما نفس بياانات واستجابه الماكدين الحاليين 1 يوم و3 ايام. الشرط الجديد بجانب ترتب ماكد 3 ايام و1 يوم وايجابيتهما بأن يكون ماكد 4 ساعات وماكد 1 ساعه ايجابييين يتم اكمل عمليات الفحص والشرروط الباقيه ويكون شراء واذا كانوا سلبيين لا يدخل شراء — مع ارجاع هياكل البيانات والرسم للفرونت اند.»

**ماكدا دخول جديدان** يندمجان في بوابة `ind_lmr_gate` نفسها: عند تفعيلهما يلزم أن يكون **خطا** MACD(4h 12/26/4) وMACD(1h 12/26/4) **فوق الصفر** (إيجابيين) كي تُكمَل بقية فحوص البوابة والشروط الباقية ويحدث الشراء — وسلبيتهما (أو تعاكسهما أو عدم جاهزيتهما) **يمنع الدخول**. بلا تفعيل: صفر أثر بت-بت مع كل التكوينات القائمة.

## ٢) الملفات المعدلة (٤ فقط — إضافات صافية فوق نسخة الإنتاج الحالية)

| الملف | md5 (جديد) | التعديل |
|---|---|---|
| `app/services/indicators/overlays_lmr_gates.py` | `bb7455ee34990c4a9993b45a9fa11785` | معاملات `entry_macd_*` التسعة + كتلة الحساب (نفس `_live_macd_projection` — LIVE1) + دمج الشرط في البوابة + سلاسل الرسم + الميتا |
| `app/services/indicators/overlays.py` | `81bd5f6f15f155fd853cc30bfb86a979` | إضافة مفاتيح `entry_macd_*` للقائمة البيضاء `_normalize_overlay_params` (الفخ الموثق: بدونها تُقصّ المعاملات بصمت) |
| `app/services/indicators/overlay_columns.py` | `14d4b1425dbf386f068cf3456eda22d0` | تمرير المعاملات في `_lmr_keys` + أعمدة العقد السبعة في `CONTRACT_COLUMNS["lmr_gates"]` |
| `app/backtest/engine1.py` | `bfad467f88c4f64bdf7fb5910e5a869f` | فريما ماكدي الدخول في `_requested_lmr_htf_contexts` (إحماء حقيقي — يندمج مع ماكدي الخروج عند تطابق الفريمات) |

الأصل المرجعي (قبل التعديل) = **نسخة الإنتاج الحالية بت-بت** (المطابقة لما بعد MACD-EXIT1): `e3a8ca00…` / `c3968931…` / `73b680a4…` / `d1e60494…` — محفوظة في `rollback/original/`.

## ٣) التركيب (٣ خطوات — نفس عملية النشر المعتمدة)

```bash
# ١) انسخ ملفات الحزمة فوق جذر شجرة السيرفر (نفس مساراتها الحرفية)
#    app/services/indicators/overlays_lmr_gates.py
#    app/services/indicators/overlays.py
#    app/services/indicators/overlay_columns.py
#    app/backtest/engine1.py
unzip -o LMR-ENTRY-MACD1-MERGE-PACKAGE.zip -d /مسار/جذر/المشروع

# ٢) تحقق من البصمات
md5sum -c FILES-LMR-ENTRY-MACD1.md5

# ٣) أعد بناء الخدمتين (API + العامل — الدرس الموثق: العامل القديم يتجاهل الحقول الجديدة بصمت)
docker compose up -d --build backend celery-worker
```

## ٤) التحقق بعد التثبيت (مسبار بت-بت جاهز)

شغّل حمولة المسبار الجاهزة في الحزمة `evidence/PAYLOAD-ENTRY-MACD1-PROBE.json` عبر:

```bash
curl -s -X POST http://161.97.73.254:8000/api/v1/backtest1/run \
  -H 'Content-Type: application/json' \
  --data @evidence/PAYLOAD-ENTRY-MACD1-PROBE.json
```

**المتوقع بت-بت** (مثبت محلياً على نفس الكود قبل التغليف):
- `total_pnl_percent = 6.4746216548522275` · `final_capital = 306.4746216548522` · 6 صفقات · WinRate 50
- الأعمدة الجديدة السبعة تظهر في chart-data: `ind_lmr_entry_macd_ok` + `ind_lmr_entry_macd_4h/1h_{line,signal,hist}`
- قسم `chart_data.lmr_gates.by_symbol.BNBUSDT`: instances فيها `entry_macd_1/2` + condition `entry_macd` + counts فيها `entry_macd_ok_bars = 80966`
- عند كل من الدخولات الست: `ind_lmr_entry_macd_ok = 1.0` (مثل 2021-02-17 14:18: line 4h = 3.2378 · line 1h = 3.0970)

## ٥) عقد السلوك — بت-بت مع كل التكوينات القائمة

- `entry_macd_enabled` **افتراضياً False** — غيابه = صفر حساب إضافي وصفر سلاسل جديدة: كل تكوين قائم (بما فيه كل المهام المؤرشفة) يعمل كما كان **حرفياً** — مثبت باختبار انحدار بت-بت على الشجرة المعدلة (نفس نتيجة السيرفر الحي بت-بت: 6.4746216548522275).
- عند التفعيل: يُحسب MACD(4h 12/26/4) و MACD(1h 12/26/4) بالإسقاط الحي نفسه (LIVE1) بنفس آلية ماكدي البوابة 3D/1D وماكدي الخروج.
- الشرط: **خطّا** الماكدين فوق الصفر معاً (`line > 0 ∧ line > 0`) ⇒ `lmr_entry_macd_ok=1` ⇒ تُكمَل بقية الفحوص والشروط الباقية ويكون شراء. سلبيان معاً أو متعاكسان أو غير جاهزين (إحماء — فشل-مغلق: NaN لا يفتح أبداً) ⇒ بوابة مغلقة ⇒ **لا يدخل شراء**.
- الفريمان يجب أن يختلفا عن بعضهما (تحقق صريح — رسالة واضحة عند التطابق).
- الفريمات المشتركة مع ماكدي الخروج (4h/1h افتراضياً) تشارك **نفس سلسلة HTF** (كاش المحرك) — لا جلب ولا حساب مكرر.
- إحماء حقيقي: المحرك يجلب شموع 4h/1h فعلية قبل النافذة (سقف 30 يوماً للفريمات دون اليومية — نفس قاعدة rsi_cross_fast وماكدي الخروج) — مثال المهمة: 180 شمعة 4h + 720 شمعة 1h حقيقية قبل النافذة.
- بوابة التنفيذ/الشروط القائمة (`ind_lmr_gate` في execution_gates وقواعد JSON) **لم تُمس** — الشرط الجديد يندمج داخل العمود نفسه.
- ماكدي الخروج والبوابة (3D/1D) وRSI بكل أوضاعها: **لم تُمس بت-بت** (اختبار هوية السلاسل المشتركة: متطابقة بت-بت).

## ٦) التراجع (Rollback)

```bash
cp rollback/original/app/services/indicators/overlays_lmr_gates.py \
   rollback/original/app/services/indicators/overlays.py \
   rollback/original/app/services/indicators/overlay_columns.py \
   /مسار/جذر/المشروع/app/services/indicators/ 2>/dev/null || true
cp rollback/original/app/services/indicators/overlays_lmr_gates.py  /مسار/جذر/المشروع/app/services/indicators/overlays_lmr_gates.py
cp rollback/original/app/services/indicators/overlays.py            /مسار/جذر/المشروع/app/services/indicators/overlays.py
cp rollback/original/app/services/indicators/overlay_columns.py    /مسار/جذر/المشروع/app/services/indicators/overlay_columns.py
cp rollback/original/app/backtest/engine1.py                       /مسار/جذر/المشروع/app/backtest/engine1.py
docker compose up -d --build backend celery-worker
```

## ٧) الإثباتات (داخل الحزمة في evidence/)

| الملف | المحتوى |
|---|---|
| `BASELINE-10002532-LOCAL.json` | خط الأساس المحلي على الكود **غير المعدل**: **6.4746216548522275 بت-بت مع السيرفر الحي** (نفس الصفقات الست بتاريخها وأسعارها) — معايرة الحاضنة المحلية |
| `REGRESSION-10002532-MODIFIED-TREE.json` | انحدار بت-بت على الشجرة **المعدلة** بلا تفعيل: نفس النتيجة حرفياً — الميزة معطلة = صفر أثر |
| `ENTRY-MACD1-10002532-LOCAL.json` | التشغيل بالمكدين الجديدين: النتيجة 6.4746… + snapshots عند الدخولات الست (`entry_macd_ok=1` بخطوط موجبة حقيقية) + الأعمدة السبعة في المخرجات + الميتا الكاملة |
| `SERVER-RESULT-10002532.json` | نتيجة السيرفر الحي للمهمة (المرجع بت-بت) |
| `BINDING-ANALYSIS-2021.json` | تحليل فعالية الشرط على سنة 2021 كاملة (بيانات حقيقية): H1 غير مُقيِّد (0 حجب) · H2 أغلق 359 دقيقة بوابة كانت مفتوحة (357 في أكتوبر 2021) — إجمالي 4.01% من شموع البوابة المفتوحة |
| `UNIT-IDENTITY-TEST.txt` | اختبار وحدة: هوية السلاسل المشتركة عند التعطيل + `en_ok == (line4h>0 ∧ line1h>0)` + رتابة البوابة + الميتا — ALL PASS |
| `diffs/*.diff` | فرق الملفات الأربعة سطراً بسطر (261 سطر فرق — كلها إضافات صافية) |
