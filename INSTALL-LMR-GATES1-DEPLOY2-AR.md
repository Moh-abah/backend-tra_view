# INSTALL — LMR-GATES1 · DEPLOY2: حزمة الدمج النهائية للنشر على السيرفر

> **ما هذه الحزمة؟** هي آخر إصدار دمجته أنت (الذي حمّلته لي بكل دمجك وإضافاتك) **+ إصلاحات الجولة الثلاثة** التي أجريتها أثناء الاختبار المحلي (بعد أن كشف الفحص مشاكل حقيقية — انظر §1) **+ الـ 16 جيسون تنفيذ جاهزة للإطلاق** (8 مع بوابة LMR + 8 مراجع BASE بلا البوابة)، وكل جيسون يحمل **المرجع في الاسم** و**وصفاً كاملاً داخل الجيسون نفسه** يظهر في واجهة الباك تست.
>
> النافذة: `2026-01-01 → 2026-05-07` · الرمزان: STRKUSDT و CKBUSDT · التنفيذ على فريم الدقيقة 1m · الهيكل 15m · **كلها بدون EMA 1500**.

---

## 1) لماذا DEPLOY2 — الإصلاحات الثلاثة فوق دمجك

دمجك الأخير يحتوي LMR-GATES1 كاملاً ومدمجاً (نواة `overlays_lmr_gates.py` + `ind_lmr_gate` في `engine1.py` + الحقول في `schemas.py` — راجعته بالكامل وسليم). لكن الفحص قبل إطلاق المهام كشف **3 مشاكل حقيقية** أصلحتها واختبرتها (16/16 تشغيل بلا فشل):

| # | الوسم | المشكلة | الخطورة | الأثر بدون الإصلاح |
|---|-------|---------|---------|---------------------|
| 1 | **FIX-LMR-WARMUP-TF** (`app/backtest/engine1.py`) | المحرك يمرر التسمية القانونية `1D/3D` لمزود البيانات الذي لا يقبل إلا `1d/3d` ⇒ **جلب إحماء LMR الحقيقي يفشل بصمت دائماً** ويسقط لتجميع داخل النافذة | **حرجة** | البوابة مغلقة أول ~26 يوماً من النافذة + قيم المومنتوم غير مطابقة لـ TradingView — **أي نتائج LMR على سيرفرك بدون هذا الإصلاح غير صحيحة** |
| 2 | **FIX-PERF1** (`overlays_mtf_ema.py` + `zigzag_fib_core.py` + `zigzag_core.py`) | دوال التطبيع الأربع تستخدم `iterrows` ⇒ التشغيل الواحد 25+ دقيقة | عالية | 25+ دقيقة/تشغيل + ~500MB تشظٍّ لكل استدعاء ⇒ OOM |
| 3 | **FIX-MEM1** (`app/tasks/backtest_tasks.py`) | سلسلة الحفظ تبني 3-4 نسخ متزامنة من الشموع ⇒ انفجار ذاكرة | عالية | انهيار المهمة بعد اكتمال المحاكاة مباشرة |

**قياس الأداء بعد الإصلاحات**: التشغيل الواحد (182,879 شمعة دقيقة) انخفض من **25+ دقيقة إلى ~66 ثانية**، والـ 16 مهمة المتتالية اكتملت بلا أي انهيار.

---

## 2) محتويات الحزمة (30 ملفاً)

| المسار | الدور |
|--------|-------|
| `app/backtest/engine1.py` | المحرك كاملاً (دمجك + FIX-LMR-WARMUP-TF + مجسات RSS تشخيصية) |
| `app/backtest/schemas.py` | العقد (من دمجك — يُشحن لضمان التطابق مع بقية الملفات) |
| `app/tasks/backtest_tasks.py` | منفذ المهام (دمجك + FIX-MEM1: تحويل تدريجي + تحرير فوري + `BT_LIGHT_SAVE`) |
| `app/services/indicators/overlays_lmr_gates.py` | نواة LMR-GATES1 (من دمجك) |
| `app/services/indicators/overlays.py` + `overlay_columns.py` + `__init__.py` | تسجيل المؤشر وأعمدة `ind_lmr_*` (من دمجك) |
| `app/services/indicators/overlays_mtf_ema.py` | FIX-PERF1 — مسار متجه سريع |
| `app/services/indicators/zigzag_fib_core.py` | FIX-PERF1 — مسار متجه سريع |
| `app/services/indicators/zigzag_core.py` | FIX-PERF1 — مسار متجه سريع |
| `payloads/payload_LMR_*.json` (×8) | التنفيذات **مع بوابة LMR** — الاسم يحمل `المرجع للمقارنة: BASE-XXXXXXX` والوصف داخل الجيسون |
| `payloads/payload_BASE_*.json` (×8) | **المراجع** بلا البوابة (نفس التكوين حرفياً) — الاسم يوسم `BASE-مرجع` و`هو مرجع المقارنة لـ LMR-XXXXXXX` |
| `verify/verify_lmr_gates.py` | جناح 8 فحوصات رياضية لعقود LMR (تطابق بت-بت، بلا lookahead…) |
| `verify/e2e_lmr_gates_binance.py` | اختبار E2E عبر محرك الإنتاج ببيانات Binance |
| `verify/validate_payloads_deploy2.py` | تحقق الـ 16 جيسون ضد `BacktestConfig` (نفذه قبل الإطلاق) |
| `verify/verify_deploy2_after_deploy.py` | **فحص ما بعد النشر على السيرفر** (§6) |
| `evidence/LMR-GATES1-RESULTS.json` | نتائج الجولة المحلية كاملة (16 تشغيل: صفقات/بوابات/إحماء) |
| `evidence/LMR-GATES1-PROOFS.txt` | الأدلة: إحماء حقيقي + كل دخول والبوابة مفتوحة 53/53 |
| `evidence/RESULTS-TABLE-AR.md` | جدول النتائج النهائي (LMR مقابل المراجع) |
| `FILES-LMR-GATES1-DEPLOY2.md5` | بصمات md5 لكل ملفات الكود |
| `MANIFEST-LMR-GATES1-DEPLOY2.json` | بيان الحزمة آلياً |

---

## 3) خطوات النشر (بالترتيب — حرجة)

```bash
# (أ) نسخة احتياطية على السيرفر — لكل الملفات السبعة قبل الاستبدال
cd /path/to/your/backend
for f in app/backtest/engine1.py app/backtest/schemas.py app/tasks/backtest_tasks.py \
         app/services/indicators/overlays.py app/services/indicators/overlay_columns.py \
         app/services/indicators/overlays_lmr_gates.py app/services/indicators/__init__.py \
         app/services/indicators/overlays_mtf_ema.py app/services/indicators/zigzag_fib_core.py \
         app/services/indicators/zigzag_core.py; do
  cp "$f" "$f.bak-deploy2"
done

# (ب) انسخ ملفات الحزمة فوقها (نفس المسارات — من مجلد الحزمة)
cp app/backtest/engine1.py           /path/to/your/backend/app/backtest/
cp app/backtest/schemas.py           /path/to/your/backend/app/backtest/
cp app/tasks/backtest_tasks.py        /path/to/your/backend/app/tasks/
cp app/services/indicators/*.py       /path/to/your/backend/app/services/indicators/

# (ج) تحقق من البصمات (يجب أن تطابق FILES-LMR-GATES1-DEPLOY2.md5)
md5sum /path/to/your/backend/app/backtest/engine1.py
# قارنها بالسطر نفسه في FILES-LMR-GATES1-DEPLOY2.md5

# (د) ✅ حرج: أعد تشغيل API والـ Celery worker معاً (لا أحدهما دون الآخر)
systemctl restart your-api && systemctl restart your-celery-worker
# (أو بطريقتك المعتادة — المهم: العمليتان معاً حتى يلتقط الاثنان الكود الجديد)

# (هـ) تحقق ما بعد النشر (§6 أدناه)
```

> **لماذا إعادة التشغيل معاً إلزامية؟** المحرك يعمل داخل Celery worker، والعقد/التسجيل داخل عملية API — بأي إصلاح جديد، إعادة تشغيل أحدهما فقط يعطي نصف الكود الجديد ونصف القديم (سلوك غير معرف).

---

## 4) إطلاق المهام (16 مهمة)

كل جيسون يُطلق مباشرة عبر عقد المنصة الرسمي `POST /api/v1/backtest1/run`:

```bash
SERVER=http://161.97.73.73.254:8000

# مثال: التكوين الأول مع البوابة (لاحظ — الاسم يحمل المرجع داخل الجيسون نفسه)
curl -sS -X POST "$SERVER/api/v1/backtest1/run" \
     -H "Content-Type: application/json" \
     -d @payloads/payload_LMR_10002229_STRKUSDT.json
# → { "task_id": ... } ثم تتبع:
curl -sS "$SERVER/api/v1/backtest1/status/<task_id>"
# وعند الاكتمال:
curl -sS "$SERVER/api/v1/backtest1/get/<backtest_id>" | python3 -m json.tool | head -50

# المرجع المقابل (نفس التكوين بلا البوابة) للمقارنة:
curl -sS -X POST "$SERVER/api/v1/backtest1/run" \
     -H "Content-Type: application/json" \
     -d @payloads/payload_BASE_10002229_STRKUSDT.json
```

**تسلسل مقترح (زوج + مرجعه معاً لكل تكوين):**

| # | أطلق أولاً | ثم مرجعه |
|---|------------|-----------|
| 1 | `payload_LMR_10002229_STRKUSDT.json` | `payload_BASE_10002229_STRKUSDT.json` |
| 2 | `payload_LMR_10002230_STRKUSDT.json` | `payload_BASE_10002230_STRKUSDT.json` |
| 3 | `payload_LMR_10002233_CKBUSDT.json` | `payload_BASE_10002233_CKBUSDT.json` |
| 4 | `payload_LMR_10002234_CKBUSDT.json` | `payload_BASE_10002234_CKBUSDT.json` |
| 5 | `payload_LMR_10002241_STRKUSDT.json` | `payload_BASE_10002241_STRKUSDT.json` |
| 6 | `payload_LMR_10002242_STRKUSDT.json` | `payload_BASE_10002242_STRKUSDT.json` |
| 7 | `payload_LMR_10002245_CKBUSDT.json` | `payload_BASE_10002245_CKBUSDT.json` |
| 8 | `payload_LMR_10002246_CKBUSDT.json` | `payload_BASE_10002246_CKBUSDT.json` |

> **الذاكرة على السيرفر**: بعد FIX-PERF1/FIX-MEM1 كل تشغيل استهلك ~600-900MB ذروة. إذا كان السيرفر ضيقاً وأردت نوافذ أطول لاحقاً، شغّل الـ worker بـ `BT_LIGHT_SAVE=1` (حفظ بلا visual_candles — النتائج المالية كاملة).

---

## 5) كيف تقرأ النتائج (ولماذا ستعرف كل تشغيل فوراً)

1. **الاسم في جدول النتائج** — يظهر فوراً ويعرّف نفسه: مثال
   `LMR-GATES1 #10002241 · STRKUSDT · G2: بلا EMA · مبلغ ثابت $100 · بدون EMA1500 · المرجع للمقارنة: BASE-10002241 · 2026-01-01 → 2026-05-07`
2. **الوصف داخل تفاصيل التشغيل** (حقل `description` يُحفظ مع التشغيل) — يشرح بالكامل: ما هذا التنفيذ، النافذة، بوابات التنفيذ، شروط LMR الحية، الإحماء، الإدارة، **ونتيجة الجولة المحلية المرجعية** لكل payload.
3. **دليل تفعيل البوابة داخل مخرجات التشغيل** (JSON النتيجة):
   - `lmr_gates.warmup_sources = ["real-candles", ...]` (60 شمعة 3D + 180 شمعة 1D حقيقية قبل النافذة)
   - `lmr_gates.first_valid_index = [0, 0, 0]` (القيم صالحة من أول شمعة داخل النافذة)
   - `lmr_gates.htf_mode = "live"`
   - `lmr_gates.counts` (دقائق فتح البوابة، اختراقات RSI، فترات الفتح)
   - `math_audit.execution_gates` → `checked` / `blocked` لكل قرار (البوابة تفحص عند شمعة القرار قبل التعبئة)
4. **في مراجع BASE**: لا يوجد قسم lmr_gates إطلاقاً (لا مؤشر مومنتوم ولا بوابة) — الفرق الوحيد بين كل زوج.

---

## 6) فحص ما بعد النشر (دقيقتان — أطلقه بعد إعادة التشغيل)

```bash
# يطلق تشغيلاً واحداً قصيراً (3 أيام) على STRKUSDT ويفحص:
#   1) البوابة موجودة ومفعلة في الكود (عبر العقد)
#   2) warmup_source=real-candles و first_valid_index=0 في النتيجة  ← إثبات FIX-LMR-WARMUP-TF عامل
#   3) الصفقات كلها وقعت والبوابة مفتوحة عند قرارها
python3 verify/verify_deploy2_after_deploy.py --server http://161.97.73.73.254:8000
```

إن فشل البند 2 ⇒ الملف `engine1.py` الجديد لم يُستبدل أو لم يُعد تشغيل worker — عد إلى §3.

---

## 7) جدول النتائج المرجعي (جولتي المحلية — نفس هذه الملفات والبيانات والنافذة)

| التكوين | المرجع BASE (بلا بوابة) | مع بوابة LMR | الدلتا | صفقات محجوبة |
|---------|--------------------------|---------------|--------|----------------|
| #10002229 · STRK · G1 · ثابت $100 | +17.07% · 18t · WR 66.7% | **+7.96% · 5t · WR 80.0% · PF 13.22** | −9.10 | 13 |
| #10002230 · STRK · G1 · تريلينق+أوتوباي | +13.64% · 14t · WR 57.1% | **+7.79% · 4t · WR 75.0% · PF 80.69** | −5.85 | 10 |
| #10002233 · CKB · G1 · ثابت $100 | +4.17% · 14t · WR 64.3% | **+2.85% · 6t · WR 83.3%** | −1.33 | 8 |
| #10002234 · CKB · G1 · تريلينق+أوتوباي | +3.24% · 18t · WR 55.6% | **−0.84% · 10t · WR 70.0%** | −4.08 | 8 |
| #10002241 · STRK · G2 · ثابت $100 | +1.89% · 33t · WR 45.5% | **+13.59% · 8t · WR 87.5% · PF 21.85** | **+11.71** | 25 |
| #10002242 · STRK · G2 · تريلينق+أوتوباي | +3.22% · 28t · WR 42.9% | **+7.79% · 4t · WR 75.0%** | **+4.57** | 24 |
| #10002245 · CKB · G2 · ثابت $100 | +0.20% · 19t · WR 57.9% | **+2.85% · 6t · WR 83.3%** | **+2.65** | 13 |
| #10002246 · CKB · G2 · تريلينق+أوتوباي | +8.26% · 27t · WR 55.6% | **−0.84% · 10t · WR 70.0%** | −9.10 | 17 |

WR ارتفع في **8/8** · MaxDD انخفض في 6/8 · PF ارتفع في 6/8. التفاصيل الكاملة في `evidence/RESULTS-TABLE-AR.md`.

---

## 8) استكشاف الأخطاء

| العرض | السبب | الحل |
|-------|-------|------|
| النتيجة بلا قسم `lmr_gates` رغم payload LMR | ملفات `overlays_lmr_gates.py`/التسجيل القديمة على السيرفر | أعد §3(ب) للملفات الأربعة تحت `indicators/` ثم §3(د) |
| `warmup_sources` غير `real-candles` أو `first_valid_index ≠ 0` | **engine1.py القديم (بلا FIX-LMR-WARMUP-TF) أو worker لم يُعد تشغيله** | أعد §3(د) — هذا هو الفحص الحاسم |
| مهمة تنهار بذاكرة على نوافذ طويلة | — | شغّل الـ worker بـ `BT_LIGHT_SAVE=1` |
| تشغيل بطيء جداً (>10 دقائق) | ملفات PERF1 القديمة | تأكد من بصمات md5 في `FILES-*.md5` |
| 422 عند إرسال payload | عدّاء قديم لـ schemas | تأكد من `schemas.py` الجديد + إعادة تشغيل API |

**البصمات**: راجع `FILES-LMR-GATES1-DEPLOY2.md5` — أي ملف لا تطابق بصمته يعني نسخة قديمة على السيرفر.
