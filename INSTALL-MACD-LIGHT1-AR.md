# دليل تركيب MACD-LIGHT1 — تخفيف استجابة ماكدي الدخول/الخروج 4س/1س

**التاريخ:** 2026-12-12 · **الحزمة:** MACD-LIGHT1-MERGE-PACKAGE.zip · **الأساس:** الإنتاج الحالي (ما بعد ABSTAIN-CLOSE1)

---

## ١) ما هذه الحزمة؟ (باختصار شديد)

تخفيف **شكل استجابة الرسم** لماكدي الدخول/الخروج (4س/1س · 12/26/4) بأسلوب ماكدي البوابة
(3 أيام/1 يوم) كما طلب صاحب القرار — **بلا أي تغيير في التعريف أو التداول إطلاقاً**:

| البند | قبل (ABSTAIN-CLOSE1 المنشور) | بعد (MACD-LIGHT1) |
|---|---|---|
| أعمدة الماكدين الجديدين لكل شمعة | 16 عموداً (line/signal/hist × دخول وخروج + أعلام) | **7 أعمدة** |
| قيم الرسم لكل فريم | line + signal + hist (×2 مكررة: دخول وخروج) | **line + pos فقط** (مرة واحدة) |
| pos (جديد) | — | 1 = الخط فوق إشارته (إيجابي — لون) · 0 = تحتها (سلبي — لون آخر) · null = إحماء |
| signal / hist / neg_run | تُرسل | **لا تُرسل** (لا يحتاجها الرسم) |
| خطا الخروج (4h/1h) | يُرسلان مكررَين (تطابق خطي الدخول بت-بت — إثبات في الأدلة) | لا يُكرران — نفس خطي الدخول |
| أعمدة المنطق | entry_macd_ok · exit_neg · exit_neg_hit · gate | **كما هي تماماً** (ما تقرأه exit_rules والبوابة) |
| ماكدا البوابة 3D/1D | line/signal/hist | **لم يُمَسا إطلاقاً** (بت-بت) |

**التعريف لا يتغير:** إيجابي = خط الماكد فوق خط إشارته · سلبي = تحته — بغض النظر عن الصفر
(نفس تعريف ABSTAIN-CLOSE1 حرفياً). الفرق شكل الاستجابة فقط.

## ٢) عقد الأعمدة الجديد (للفرونت إند)

عند التفعيل فقط (`entry_macd_enabled: true` / `exit_macd_enabled: true`) — وإلا فلا مفاتيح إطلاقاً:

```
ind_lmr_entry_macd_4h_line   قيم خط MACD(4h 12/26/4) الحية المسقطة
ind_lmr_entry_macd_4h_pos    1 = فوق إشارته (إيجابي) · 0 = تحتها (سلبي) · null = إحماء
ind_lmr_entry_macd_1h_line   قيم خط MACD(1h 12/26/4) الحية
ind_lmr_entry_macd_1h_pos    〃
ind_lmr_entry_macd_ok        1 = الخطان فوق إشارتيهما معاً (البوابة تكمل) · 0 = ممنوع
ind_lmr_exit_macd_neg        1 = الخطان تحت إشارتيهما معاً الآن (امتناع+إغلاق)
ind_lmr_exit_macd_neg_hit    مشعلة قاعدة الخروج MACD-EXIT1 (دقيقتان متتاليتان)
```

**التلوين (طلب صاحب القرار):** إيجابي (فوق الإشارة) لون وسلبي (تحتها) لون آخر — مواصفات
الرسم الجاهزة في الميتا `chart_data.lmr_gates.by_symbol.<SYM>.entry_macd_lines` تحمل
`color_positive: "#26A69A"` و `color_negative: "#EF5350"` مع `state_column` لكل خط.
عند اختلاف معاملات الخروج عن الدخول تظهر خطوط الخروج منفصلة (`exit_macd_lines`) وإلا
فعلم `exit_macd_lines_shared_with_entry: true` (نفس الخطين يرسمان — لا تكرار).

**الألوان عند القديمين 3D/1D (تحقق من السيرفر الحي):** hist = line − signal بدقة 8000/8000
وإشارته تطابق (خط > إشارة) دائماً — أي أن تلوينهما القياسي هو نفس الدلالة: أخضر فوق
الإشارة وأحمر تحتها. الدليل: `evidence/COLORS-OLD-MACD-VERIFICATION.json`.

## ٣) التركيب (3 خطوات — لا بناء ولا هجرة)

```bash
# من جذر مشروع الباك-إند (فوق النسخة الحالية = ما بعد ABSTAIN-CLOSE1)
unzip -o MACD-LIGHT1-MERGE-PACKAGE.zip -d .
md5sum -c FILES-MACD-LIGHT1.md5      # كل السطور OK
docker compose up -d --build backend celery-worker
```

الملفان المعدلان فقط:
- `app/services/indicators/overlays_lmr_gates.py` (c9ddaab9e0c1f75a67f2139a9a516356)
- `app/services/indicators/overlay_columns.py` (5f6df790a4ecc50d23a49d49b79ebac0)

## ٤) التحقق بعد النشر (اختباران بت-بت)

حمولة الاختبار جاهزة في الأدلة: `evidence/PAYLOAD-ABSTAIN-CLOSE1-P1-FULL.json`
(نافذة المهمة 10002533 كاملة) — أو حمولة مسبار مايو من مركز النشر.

| الاختبار | النافذة | النتيجة المتوقعة بت-بت |
|---|---|---|
| مسبار سريع | مايو 2025 | `-1.2814420048452462%` · 4 صفقات · 25% (المرجع #10002535) |
| النافذة الكاملة | 2021-02-01 → 2021-05-17 (نافذة 10002533) | `+21.963818357023342%` · 6 صفقات · 50% (المرجع #10002536) |

والشكل الجديد يتحقق منه في استجابة `/get`: أعمدة `ind_lmr_entry_macd_4h_line/pos` موجودة،
و`signal/hist/neg_run` غائبة، و`ind_lmr_exit_macd_4h_line` غائب (مشترك مع الدخول).

**ملاحظة تشغيلية:** النافذة الكاملة P1 (152 ألف شمعة) نجحت على السيرفر في 141 ثانية
(#10002536). نافذة P2a 2025 الكاملة (290 ألف شمعة) هي التي تحتاج تقسيماً إذا طُلبت
(SIGKILL عند الحفظ في #10002534 — عطل بنية تحتية لا كود).

## ٥) التراجع (rollback)

```bash
cp rollback/original/app/services/indicators/overlays_lmr_gates.py app/services/indicators/
cp rollback/original/app/services/indicators/overlay_columns.py   app/services/indicators/
docker compose up -d --build backend celery-worker
```
يعود كل شيء لما بعد ABSTAIN-CLOSE1 بت-بت (البصمات في FILES-MACD-LIGHT1.md5).

## ٦) الأثر على الأداء والذاكرة

أعمدة الماكدين الجديدين تنخفض من 16 إلى 7 لكل شمعة (−56%) — تنعكس على حجم استجابة
`/get` و`chart-data` (كل عمود ينسخ في visual_candles و indicator_data معاً).

## ٧) الأدلة (كلها داخل evidence/)

| الملف | الدلالة |
|---|---|
| `MACD-LIGHT1-AB-INVARIANCE.json` | مقارنة الدالة مباشرة: كل السلاسل المنطقية بت-بت + pos == (line>signal) + 16→7 |
| `LIGHT-MAY-AFTER.json` مقابل `SERVER-MAY-10002535-DEEP.json` | مايو كاملاً: LIGHT = الأساس = السيرفر (المقاييس السبعة بت-بت) |
| `LOCAL-P1-FULL-ABSTAIN-CLOSE1.json` + `LIGHT-P1-FULL-AFTER.json` | النافذة الكاملة محلياً قبل/بعد LIGHT — مطابقة تامة |
| `SERVER-P1-FULL-10002536-DEEP.json` + `-TRADES.json` | السيرفر #10002536: المقاييس السبعة + الصفقات الست بت-بت |
| `SERVER-MAY-10002535-CANDLE-SHAPE.json` | إثبات الشكل الثقيل الحالي (16 عموداً) + تطابق خط الخروج مع الدخول 25/25 |
| `COLORS-OLD-MACD-VERIFICATION.json` | ألوان القديمين: hist = line−signal بدقة 8000/8000 |

## ٨) الحمولات المرجعية

- `evidence/PAYLOAD-ABSTAIN-CLOSE1-P1-FULL.json` — نافذة 10002533 كاملة (strategy_config
  مطابق بت-بت لحمولة المهمة 10002533 — الاسم والوصف العلويان فقط حُدّثا).
- مسبار مايو: `PAYLOAD-ABSTAIN-CLOSE1-PROBE-MAY.json` في مركز النشر.
