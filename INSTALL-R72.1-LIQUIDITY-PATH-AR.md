# دليل دمج حزمة R72.1 — تتبع مسار السعر بعد الإشارة (MFE / MAE / Clean Run) في ماسح السيولة الخام G-S1

**الأساس المطلوب**: السيرفر الحي الحالي **بعد دمج R72** (ماسح السيولة الخام — MERGE-R72-LIQUIDITY)
**نوع الحزمة**: ترقية موضعية على ملفات R72 الثلاثة نفسها + سطر ترحيل واحد في `main.py` — لا ملفات جديدة، لا جداول جديدة، لا كسر أي حقل قائم
**التاريخ**: 2026-12-02

---

## 0) ما هذه الحزمة

الغرض (طلب المالك حرفياً): تمكين المستخدم في قسم كاشف السيولة (`GET /api/v1/radar/liquidity/live`) من **محاكاة الدخول
لحظة صدور الإشارة بدقة**: كم ارتفعت العملة **بدون نزول**، وكم **أقصى هبوط (انعكاس)** حصل بعد الإشارة، وهل **وصلت القمة
قبل الهبوط أم هبطت أولاً** — وكل ذلك من **نفس الشموع المغلقة والحيّة بعد `candle_time` بلا طلبات بايننس إضافية**.

ثمانية حقول جديدة لكل صف في `/live`:

```json
{
  "trough_price": 0.000531,            ← أدنى low بعد الإشارة (مقيَّد ≤ entry)
  "max_drawdown_pct": -1.85,            ← MAE: أقصى هبوط % من entry (سالب أو 0.0)
  "max_dd_before_peak_pct": -0.42,      ← أقصى هبوط قبل بلوغ القمة فقط
  "clean_run_price": 0.000912,          ← أعلى صعود مباشر بلا كسر entry×0.98
  "clean_run_gain_pct": 68.58,          ← ربح الصعود المباشر %
  "peak_at": "2026-12-02T11:15:00Z",   ← أول شمعة سجلت القمة (ISO UTC)
  "minutes_to_peak": 45,               ← دقائق من candle_time حتى peak_at
  "path_type": "clean_pump"             ← clean_pump | dip_then_pump | flat | dump
}
```

**آلية الحساب** (`compute_path_metrics` — نقية داخل `liquidity_supervisor.py`): لكل حدث في جدول
`liquidity_radar_events` خلال نافذة التتبع (`track_hours`)، انطلاقاً من الشموع التالية لشمعة الإشارة
(`bar.time > candle_time`) وبمرجع الدخول `entry = signal_price`:

| الكمية | القاعدة |
|---|---|
| `trough_price` | `min(low)` عبر كل الشموع بعد `candle_time` — **مقيَّد بـ ≤ entry** |
| `max_drawdown_pct` | `((trough − entry) / entry) × 100` — سالب أو 0.0 دائماً (MAE) |
| `peak_at` / `minutes_to_peak` | أول شمعة سجلت `peak_price` (القيمة القائمة نفسها) + دقائقها |
| `max_dd_before_peak_pct` | `min(low)` بين `candle_time` و `peak_at` **فقط** كنسبة من entry — قريبة من الصفر (≥ −0.5%) = صعود للقمة بلا نزول |
| `clean_run_price/gain` | أعلى `high` متراكم بالترتيب الزمني **ما لم يكسر `low` حد `entry × 0.98`** (هامش انعكاس 2%) — أول شمعة تلمسه ⇒ `clean_run_gain_pct = 0.0` |
| `path_type` | `clean_pump`: cr ≥ 2.0 ∧ dbp ≥ −1.0 · `dip_then_pump`: pg ≥ 2.0 ∧ dbp < −2.0 · `flat`: pg < 2.0 ∧ mdd > −2.0 · `dump`: mdd ≤ −2.0 ∧ cr < 2.0 |

**فرزان جديدان** في `/live`: `sort_by=clean_run_gain_pct` (أقوى صعود مباشر بدون نزول) و
`sort_by=max_drawdown_pct` (الأقل هبوطاً) — كلاهما تنازلي.
**فلتر اختياري**: `path_type=all|clean_pump|dip_then_pump|dump` (حرفياً كما حدده المالك).

---

## 1) محتويات الحزمة ومساراتها الدقيقة

```
app/models/liquidity_models.py                                ← نسخة R72.1 (الأعمدة الثمانية الجديدة)
app/engines/liquidity_supervisor.py                           ← نسخة R72.1 (الحساب + الترحيل + التتبع الموسع)
app/routers/liquidity.py                                       ← نسخة R72.1 (الحقول + الفرز + الفلتر)
diffs/app_models_liquidity_models_py.R72.1.diff                ← فرق الموديل (46 سطر)
diffs/app_engines_liquidity_supervisor_py.R72.1.diff           ← فرق المحرك (381 سطر — الأغلب توثيق عقد + دوال نقية)
diffs/app_routers_liquidity_py.R72.1.diff                      ← فرق الراوتر (150 سطر)
diffs/app_main_py.R72.1.diff                                   ← فرق main.py (سطر الترحيل في lifespan)
evidence/test_r721_battery.py                                  ← ملف الاختبارات الثلاثي كاملاً
evidence/TEST-UNIT-OUTPUT.txt                                  ← PASS — 13 حالة نقية + مطابقة مثال المالك
evidence/TEST-MIGRATION-OUTPUT.txt                             ← PASS — ترحيل آمن idempotent + توافق قديم
evidence/TEST-E2E-OUTPUT.txt                                   ← PASS — روتر حقيقي + قاعدة حقيقية
INSTALL-R72.1-LIQUIDITY-PATH-AR.md                            ← هذا الدليل
MANIFEST-R72.1.json                                            ← بيان الملفات والتغييرات
FILES-R72.1.md5                                                ← بصمات md5 لكل ملف
```

---

## 2) خطوات الدمج (3 خطوات — دقيقة واحدة)

1. **استبدل الملفات الثلاثة** بنسخ R72.1 (نفس مسارات R72 تماماً):
   ```
   app/models/liquidity_models.py
   app/engines/liquidity_supervisor.py
   app/routers/liquidity.py
   ```
2. **أضف سطر الترحيل في `app/main.py`** داخل كتلة إقلاع R72 في `lifespan` — قبل
   `liquidity_engine.start()` مباشرة (راجع `diffs/app_main_py.R72.1.diff`):
   ```python
   from app.engines.liquidity_supervisor import ensure_liquidity_path_columns

   await ensure_liquidity_path_columns()
   ```
   > هذا يضيف الأعمدة الثمانية للجدول القائم بأمان (نمط R70FIX8 نفسه: `PRAGMA table_info`
   > على SQLite · `information_schema` على PostgreSQL · ثم `ALTER TABLE ... ADD COLUMN`
   > — بلا قيم افتراضية فالسجلات القديمة تبقى NULL — وidempotent يعمل مرة مهما كرر).
   > **حزام الأمان**: لو نسيت هذا السطر، المحرك نفسه يرحّل الأعمدة في أول نبضة من
   > `(_supervise)` — لكن السطر في lifespan أضمن لأن كل عامل uvicorn ينفّذه قبل تقديم أي طلب.
3. **أعد تشغيل الخدمة** ثم تحقق (بعد ~60 ثانية — أول نبضة تملأ حقول المسار للأحداث الفتيّة):
   ```
   curl http://localhost:8000/api/v1/radar/liquidity/status
   # → "version": "r72.1-liquidity-path-1.0.0"
   curl "http://localhost:8000/api/v1/radar/liquidity/live?timeframe=15m&signal_type=S1&sort_by=clean_run_gain_pct&page_size=20"
   # → كل صف يحمل: trough_price · max_drawdown_pct · max_dd_before_peak_pct ·
   #   clean_run_price · clean_run_gain_pct · peak_at · minutes_to_peak · path_type
   curl "http://localhost:8000/api/v1/radar/liquidity/live?path_type=clean_pump&sort_by=clean_run_gain_pct"
   curl "http://localhost:8000/api/v1/radar/liquidity/live?path_type=dump&sort_by=max_drawdown_pct"
   ```

---

## 3) التشغيل والضبط — لا مقابض جديدة

كل المقابض القائمة تُدار كما في R72 (`engine`/`config` — بلا أي تغيير). نافذة التتبع نفسها
`track_hours` (افتراضي 24 ساعة) تحكم مدى إعادة حساب المسار — الأحداث الأقدم من النافذة تحتفظ
بآخر مسار محسوب لها (نفس دلالة peak_price القائمة).

---

## 4) أمان الترقية (عقود التوافق — مُختبرة حرفياً)

- **بلا كسر أي حقل قائم**: 18 حقل R72 في كل صف لم يتغير قيدًا (بما فيها `gates` الوصفية) —
  اختبرناه صف بصف (evidence/TEST-E2E-OUTPUT.txt).
- **السجلات القديمة** (قبل الترقية): تعرض NULL في الحقول الثمانية حتى أول نبضة تتبع بعدها — ثم
  تُحسب تلقائياً إن كانت داخل نافذة `track_hours`.
- **قيد UNIQUE** (`symbol × timeframe × signal_type × candle_time`): سليم بعد الترحيل (اختبار
  إدراج مكرر رفض فعلاً).
- **الفرزات القديمة** (`newest/gain_pct/peak_gain_pct/vol_ratio`) وعقود الأخطاء
  (`MALFORMED_REQUEST` 400): كما هي تماماً.
- **العودة للخلف (rollback)**: استرجاع ملفات R72 الثلاثة يعيد الحالة السابقة — الأعمدة الثمانية
  الزائدة في الجدول لا تؤثر على ملفات R72 القديمة (تتجاهلها).
- **بلا طلبات بايننس إضافية**: المسار يُحسب من شموع حلقة الماسح نفسها (المغلقة والحيّة) كل
  نبضة — نفس فلسفة تتبع peak_price القائمة.
- **لا مساس بنقاط R72 الأخرى**: `/liquidity/status` (غير رقم الإصدار) · `/liquidity/engine` ·
  `/liquidity/config` — بلا أي تغيير منطقي.

---

## 5) التحقق المُسلَّم (القاعدة → الأدلة)

| المرحلة | النتيجة | الدليل |
|---|---|---|
| وحدة (منطق المسار) | **PASS** — 13 حالة: مطابقة مثال المالك حرفياً (trough 0.000531 · mdd −1.85 · dbp −0.42 · cr 68.58 · 45 دقيقة · clean_pump) + فجوات العتبات + القمة على شمعة الإشارة + كسر الصعود من أول شمعة + None-safety | `evidence/TEST-UNIT-OUTPUT.txt` |
| ترحيل | **PASS** — جدول R72 قديم بلا أعمدة المسار → `ensure_liquidity_path_columns()` مرتين (idempotent) → 8 أعمدة · سجلان قديمان سليمان بـ NULL · UNIQUE سليم | `evidence/TEST-MIGRATION-OUTPUT.txt` |
| نهاية-إلى-نهاية | **PASS** — FastAPI TestClient + SQLite حقيقي: 18+8 حقول لكل صف · `sort_by=clean_run_gain_pct` تنازلياً [68.577, 68.5767, 12.0, …] · `sort_by=max_drawdown_pct` الأقل هبوطاً أولاً · فلتر path_type بمطابقة تامة (clean_pump/dip_then_pump/dump/all) · 400 MALFORMED_REQUEST للقيم غير المدعومة · `_track_events` كتب المسار كاملاً في القاعدة الحقيقية | `evidence/TEST-E2E-OUTPUT.txt` |

---

## 6) ملاحظات دقيقة للمالك

1. **دلالة `path_type`**:
   - `clean_pump` = صعد مباشرة ≥2% بلا نزول يُذكر قبل قمته (dbp ≥ −1%).
   - `dip_then_pump` = هبطت ≥2% (dbp < −2%) ثم صعدت ≥2%.
   - `flat` = عرضي (قمة < 2% وهبوط > −2%).
   - `dump` = هبطت ≤ −2% بعد الإشارة بلا صعود مباشر ≥2%.
   - نزول بين −1% و −2% قبل قمة ≥2% (فجوة عتبات): يُصنَّف `dip_then_pump` (أقرب دلالة — موثّق في الكود).
2. **`max_drawdown_pct` دائماً ≤ 0**: إذا لم ينزل السعر تحت الدخول أبداً فالقيمة `0.0` و
   `trough_price = entry`.
3. **`peak_at`**: ISO UTC لفتح شمعة أول تسجيل للقمة؛ إن كانت القمة على شمعة الإشارة نفسها
   فـ `minutes_to_peak = 0`.
4. **فلتر `path_type`** يقبل `all | clean_pump | dip_then_pump | dump` حرفياً (عقد المالك) —
   `flat` يُرى في الحقل لكن ليس ضمن قيم الفلتر، وأي قيمة أخرى → 400 MALFORMED_REQUEST.
5. **السجلات الأقدم من `track_hours`** (خارج نافذة التتبع): تبقى على آخر مسار محسوب قبل خروجها
   من النافذة (مجمدة) — نفس دلالة `peak_price` القائمة.

---

*بنيت وفُحصت آلياً: 3 مراحل اختبار (وحدة → ترحيل → نهاية-إلى-نهاية على قاعدة حقيقية) كلها PASS — التفاصيل الكاملة في `evidence/`.*
