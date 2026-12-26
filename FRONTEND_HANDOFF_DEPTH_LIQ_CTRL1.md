# 📦 حزمة دمج الواجهة الأمامية (Frontend Integration Handoff) — تحديث `DEPTH-LIQ-CTRL1`

> **حالة الباك-إند:** ✅ **منشور وحي ومختبَر `100%` الآن على سيرفر الإنتاج (`161.97.73.254`) ومُزامَن مع `TR_platform\backend`** (كافة المفاتيح الجديدة تبدأ **`false` / معطّلة افتراضياً** مع حفظ القيم الافتراضية الجاهزة `\$100,000` للعمق و`\$2,000,000` للسيولة اليومية).

---

## 🎯 ملخص ما أُضيف في الباك-إند (يعمل على مستوى المنظومة كلها — الدخول الجديد `BUY` فقط، ولا يمس إغلاق المراكز المفتوحة أبداً)

1. **التحكم الفردي لكل استراتيجية حيّة** (`RM1-P25 V2` · `TITAN-6M-5/6` · `TITAN-SCALP 3/4` وبقية الاستراتيجيات):
   - مفتاح تشغيل/إيقاف **فلتر عمق دفتر الأوامر الحي `±2%`** (`orderbook_depth_gate_enabled` · الافتراضي `false`) + حقل قيمة العتبة بالدولار (`min_orderbook_depth_2pct_usd` · الافتراضي `100000`).
   - مفتاح تشغيل/إيقاف **فلتر حجم التداول اليومي `24h`** (`quote_vol_gate_enabled` · الافتراضي `false` على الجميع بما فيها `TITAN-6M-5/6`) + حقل قيمة العتبة بالدولار (`min_quote_vol_24h_usd` · الافتراضي `2000000`).
2. **المفاتيح المركزية في إعدادات الرادار (`Radar Config`)**:
   - **مفتاح التجاوز العام (`Bypass`):** `bypass_liquidity_depth_gates` (الافتراضي `false`) — عند تفعيله يتجاوز النظام فوراً شرطَي العمق والسيولة على مستوى المنظومة كلها بضغطة زر واحدة بدون الحاجة لتعديل كل استراتيجية!
   - **مفتاح استبعاد أسهم التوكنز المرمّزة (`*BUSDT`):** `exclude_tokenized_stocks_enabled` (الافتراضي `false` لإبقاء `ANTBUSDT` و`METABUSDT` وأمثالها فعّالة، وعند تفعيله تُستبعد الأسهم المرمّزة فقط مع قائمة بيضاء تحمي `BNBUSDT` و`ARBUSDT` و`BBUSDT` و`CKBUSDT`).
3. **شاشة إعدادات الباك-تست (`Backtest Config`)**:
   - نفس المفاتيح والحقول متاحة للتجربة أو التعطيل في أي باك-تست.
4. **ملاحظة:** لا يلزم أي تعديل على الشارت المركزي أو سجل الإشارات (حسب توجيه المالك).

---

## 🔌 العقود البرمجية الجاهزة والحيّة (Exact REST API Contracts)

### 1️⃣ بطاقة إعدادات كل استراتيجية حيّة (شاشة الاستراتيجيات الحية)

- **قراءة الحالة الحالية:** `GET /api/v1/exec/strategies`
  كل عنصر داخل `data.strategies[]` يعيد الآن الحقول الأربعة الجديدة في المستوى الأعلى مباشرةً (ومزامَنة داخل `risk_profile`):
  ```json
  {
    "strategy_key": "rm1_p25_v1",
    "quote_vol_gate_enabled": false,
    "min_quote_vol_24h_usd": 2000000.0,
    "orderbook_depth_gate_enabled": false,
    "min_orderbook_depth_2pct_usd": 100000.0
  }
  ```
- **التعديل والتعطيل اللحظي (بدون إعادة تشغيل):** `PATCH /api/v1/exec/strategies/{strategy_key}`
  ```json
  {
    "orderbook_depth_gate_enabled": true,
    "min_orderbook_depth_2pct_usd": 100000,
    "quote_vol_gate_enabled": false,
    "min_quote_vol_24h_usd": 2000000
  }
  ```
  - **الواجهة المطلوبة لكل بطاقة استراتيجية:**
    - مفتاح تبديل (**Toggle**): `فلتر عمق ±2% (الشراء + البيع)` مربوط بـ `orderbook_depth_gate_enabled` + خانة رقم بالدولار `min_orderbook_depth_2pct_usd` (افتراضي `100,000` · قابلة للتعديل مثل `75,000` أو `150,000`).
    - مفتاح تبديل (**Toggle**): `فلتر حجم التداول 24h` مربوط بـ `quote_vol_gate_enabled` + خانة رقم بالدولار `min_quote_vol_24h_usd` (افتراضي `2,000,000`).
    - عند إطفاء المفتاح تبقى القيمة الرقمية محفوظة وظاهرة بشكل خافت لتسهيل إعادة التشغيل لاحقاً بضغطة واحدة.

---

### 2️⃣ إعدادات الرادار المركزية (مفتاح التجاوز العام + استبعاد `*BUSDT`)

- **قراءة الحالة الحالية:** `GET /api/v1/radar/config`
  داخل `data.effective_config`:
  ```json
  {
    "exclude_tokenized_stocks_enabled": false,
    "bypass_liquidity_depth_gates": false
  }
  ```
- **التعديل اللحظي:** `PUT /api/v1/radar/config`
  ```json
  {
    "bypass_liquidity_depth_gates": true,
    "exclude_tokenized_stocks_enabled": false
  }
  ```
  - **الواجهة المطلوبة في لوحة إعدادات الرادار المركزية:**
    1. **زر/مفتاح تجاوز فوري (`Master Bypass`):** «تجاوز فلاتر السيولة والعمق مؤقتاً (Bypass)» مربوط بـ `bypass_liquidity_depth_gates` — عند تفعيله يظهر تنبيه واضح في شريط الحالة بأن فلاتر السيولة والعمق متجاوَزة مؤقتاً على مستوى المنظومة كلها.
    2. **مفتاح تبديل (`Toggle`):** «استبعاد رموز الأسهم المرمّزة (`*BUSDT`)» مربوط بـ `exclude_tokenized_stocks_enabled` (مع وصف توضيحي: «معطّل افتراضياً لإبقاء أسهم مثل `ANTBUSDT` و`METABUSDT` — وعند تفعيله يحمي العملات الرقمية الحقيقية مثل `BNBUSDT` و`ARBUSDT`»).

---

### 3️⃣ شاشة إعدادات الباك-تست (`Backtest Config`)

- الحقول الجديدة المدعومة في جسم طلب الباك-تست (`POST /api/v1/backtest/...` و`BacktestConfig`):
  ```json
  {
    "quote_vol_gate_enabled": false,
    "min_quote_vol_24h_usd": 2000000,
    "orderbook_depth_gate_enabled": false,
    "min_orderbook_depth_2pct_usd": 100000
  }
  ```
- **الواجهة المطلوبة في نموذج إعدادات الباك-تست:**
  - مفتاح `تفعيل فلتر عمق ±2%` (`orderbook_depth_gate_enabled`, افتراضي `false`) + حقل `الحد الأدنى لعمق ±2% ($)` (`min_orderbook_depth_2pct_usd`, افتراضي `100000`).
  - مفتاح `تفعيل فلتر حجم 24h` (`quote_vol_gate_enabled`, افتراضي `false`) + حقل `الحد الأدنى لحجم 24h ($)` (`min_quote_vol_24h_usd`, افتراضي `2000000`).

---

## ✅ قائمة تحقق سريع لوكيل الواجهة بعد الربط
1. فتح شاشة الاستراتيجيات الحية والتأكد من ظهور مفاتيح `عمق ±2% ($100,000)` و`حجم 24h ($2,000,000)` مطفأة افتراضياً (`OFF`) لكل استراتيجية، وأن الضغط عليها يحفظ فوراً عبر `PATCH /api/v1/exec/strategies/{strategy_key}` ويستمر بعد تحديث الصفحة (`F5`).
2. فتح إعدادات الرادار والتأكد من حفظ `bypass_liquidity_depth_gates` و`exclude_tokenized_stocks_enabled` عبر `PUT /api/v1/radar/config`.
3. فتح شاشة الباك-تست والتأكد من إرسال الحقول الـ `4` ضمن `BacktestConfig` (وبقائها معطّلة افتراضياً ما لم يُفعّلها المستخدم).
