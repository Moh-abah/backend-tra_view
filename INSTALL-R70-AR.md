# 📦 حزمة دمج R70 — المحركات الثلاثة + الإشعارات فوق إصدارك الحالي
## دليل التثبيت والدمج والتحقق خطوة بخطوة (صفر كسر مضمون بالدليل)

**التاريخ:** 2026-11-25 · **القاعدة:** وثيقة R70 التأسيسية (الأصل + §10–§14) · **مبدأ الدمج:** إضافة نقية معزولة — صفر حذف من أي ملف قائم

---

## 1) ماذا تحوي الحزمة (العدّ الحاكم)

| الصنف | العدد | التفصيل |
|---|---|---|
| **ملفات جديدة جوهرية** | **26** | 10,940 سطرًا — كل محركات الجولة (تقييم/ماسح/تنفيذ/إشعارات) |
| علامات حزم جديدة | 4 | `__init__.py` فارغة لأربعة مجلدات جديدة (engines · exchanges · security · workers) |
| **ملفات معدّلة** | **2** | `app/main.py` (+51 سطرًا) و `app/models/__init__.py` (+40 سطرًا) — **صفر حذف في كليهما** (فروقات موحّدة مرفقة في `DIFFS/`) |
| تقارير | 2 | `reports/BACKEND-REPORT-R70-AR.md` + `reports/FRONTEND-AGENT-REPORT-R70-AR.md` |
| مرجع ذهبي (اختياري) | 1 | `golden/REF-10001706-config-snapshot.json` (لقطة تكوين مهمة التحقق P1) |
| وثائق الفرونت | 4 | في `docs/` — الوثيقة الكاملة الموحدة + العقد القائم + تقرير R70 + تقرير الباك-ند |

**لم يُمس إطلاقًا:** `requirements.txt` و`Dockerfile` (بصمات md5 بت-بت مطابقة لإصدارك — **صفر اعتماديات جديدة**؛ `cryptography==46.0.3` موجود أصلًا) وكل ملف آخر في المستودع (متحقق بمسح شامل كامل + فرق موحد).

**مستبعد عمدًا:** `golden/REF-10001706-full.json` (97MB — نسخة ساندبوكس مجمدة من مهمتك #10001706؛ قاعدة بياناتك تملك الأصل بالفعل، والتحقق الذهبي يقرأ من `task_id` في قاعدتك مباشرة) · `.env` (تهيئة ساندبوكس — سيرفرك لديه خاصته).

---

## 2) خريطة الملفات الـ 26 الجوهرية الجديدة (حسب المحرك)

### 🧪 محرك التقييم EVAL (37 نقطة · `/api/v1/eval/*`)
| الملف | الأسطر | الوظيفة |
|---|---|---|
| `app/envelope.py` | 259 | المظروف الموحد `{ok,data,meta}` + كتالوج 36 رمز خطأ + محلل فلاتر `f=column:op:value` |
| `app/schemas/r70_common.py` | 60 | مقابض مشتركة (ترقيم/فرز/فلاتر) |
| `app/schemas/eval_dto.py` | 364 | عقود DTO للتقييم |
| `app/models/eval_models.py` | 182 | جداول eval_runs/eval_results/bindings (معزولة) |
| `app/services/r70_db.py` | 52 | صانع جلسات R70 المعزول |
| `app/services/eval_coordinator.py` | 1,161 | المنسّق الكامل: دورة حياة + موجات B=W×2 + استئناف بارد + العملة المصدر أولاً |
| `app/workers/eval_worker.py` | 288 | عامل تقييم spawn معزول (سقف 2GB) بنواة engine1 نفسها (C6) |
| `app/services/candle_store.py` | 386 | متجر الشموع بالقواعد الست S1–S6 (رفض خياطة 409 + تدقيق + سدّ فجوات) |
| `app/services/fetch_engines.py` | 394 | محركات الجلب الأربعة المتوازية بموازين مستقلة (Binance/KuCoin/Bybit/Bitget) |
| `app/services/market_catalog.py` | 241 | سجل السوق market_symbols (exchangeInfo) |
| `app/routers/eval.py` | 1,139 | النقاط E01–E37 حرفيًا |

### 🛰️ محرك الماسح RADAR (34 نقطة · `/api/v1/radar/*`)
| الملف | الأسطر | الوظيفة |
|---|---|---|
| `app/schemas/radar_dto.py` | 326 | عقود DTO للماسح |
| `app/models/radar_models.py` | 170 | جداول radar_* (settings/coins/hot/signals/shadow/blacklist+audit) |
| `app/models/store_models.py` | 114 | جداول candles/market_symbols/resync/stitch_rejected |
| `app/services/radar_gates.py` | 186 | البوابتان: زقزاق بنواة luxalgo الموحدة (HH∧HL صارمان + كسر فوري) · رصّة EMA [50,100,200,350,500] |
| `app/engines/radar_supervisor.py` | 856 | الخيط المشرف + كلب مراقبة + حلقات دوّارة (1400/700) + فاحص = evaluate_live_signal نفسها (P3) |
| `app/services/blacklist_service.py` | 399 | البلاك ليست الشرعية 137 مزروعة + إدارة كاملة + سجل تدقيق |
| `app/routers/radar.py` | 866 | النقاط R01–R34 حرفيًا |

### ⚡ محرك التنفيذ EXEC (34 نقطة · `/api/v1/exec/*`)
| الملف | الأسطر | الوظيفة |
|---|---|---|
| `app/schemas/exec_dto.py` | 415 | عقود DTO للتنفيذ |
| `app/models/exec_models.py` | 232 | جداول trading_accounts/exec_*/system_notifications (24 جدولاً إجمالاً بالتقييم والماسح) |
| `app/security/keys.py` | 89 | Fernet (AES128-CBC+HMAC) · EXEC_MASTER_KEY · قناع فقط · مسح فيزيائي |
| `app/exchanges/binance_client.py` | 274 | عميل HMAC-SHA256 موقّع · عنوان وضع الحساب C13 · backoff 418/429 · فلاتر LOT_SIZE |
| `app/engines/exec_supervisor.py` | 936 | المشرف: دورة حياة الأمر + تتبع 5ث + بوابة مخاطرة 8 بوابات + مفتاح إيقاف + rearm + محفظة ثنائية |
| `app/routers/exec.py` | 1,317 | النقاط X01–X34 حرفيًا + حزمة الشارت المركزية |

### 🔔 الإشعارات (4 نقاط · `/api/v1/notifications`)
| الملف | الأسطر | الوظيفة |
|---|---|---|
| `app/services/notifications_service.py` | 143 | كتابة سلبية من كل محرك + polling (5ث/10ث) |
| `app/routers/notifications_router.py` | 91 | قراءة/تكوين أصوات وكتم |

---

## 3) الملفان المعدّلان — بالضبط ما أُضيف (صفر حذف)

### `app/main.py` (+51 سطرًا)
1. **استيراد راوترات الجولة** (كتلة `# ✅ R70` بعد الاستيرادات القائمة)
2. **إقلاع المحركات في lifespan** (بعد كل الإقلاع القائم): بذرة البلاك ليست 137 → سجل السوق → إقلاع الماسح → إقلاع التنفيذ — كلٌّ بـ`try/except` غير قاتل (non-fatal)
3. **إيقاف نظيف** للمحركين قبل إغلاق القاعدة
4. **تسجيل 4 راوترات** بمساراتها: `/api/v1/eval` · `/api/v1/radar` · `/api/v1/exec` · `/api/v1/notifications`
5. **معالج أخطاء المظروف الموحد** `register_exception_handlers(app)` — للمحركات الجديدة فقط

### `app/models/__init__.py` (+40 سطرًا)
استيراد جداول الجولة الـ 24 بعد `__all__` القائم + توسيع `__all__` — لا جدول قائم تغيّر.

> **إن كنت تفضّل الدمج اليدوي بدل النسخ:** الفروقات الموحّدة الكاملة في `DIFFS/` — طبّقها بـ`patch` أو يدويًا. الأسهل: انسخ الملفين من `files/` كما هما (هما إصدارك + الإضافات فقط).

---

## 4) خطوات الدمج (5 دقائق)

```bash
# 0) نسخة احتياطية (وجودية — دائمًا)
cp -r trading-system trading-system-backup-before-R70

# 1) انسخ شجرة files/ فوق جذر مشروعك (كل المسارات جديدة ما عدا الملفين المعدّلين)
cp -r package/files/app/    /path/to/your/project/app/

# 2) الملفان المعدّلان — إما النسخ المباشر (فوق نسخة إصدارك الأصلية):
cp package/files/app/main.py            /path/to/your/project/app/main.py
cp package/files/app/models/__init__.py /path/to/your/project/app/models/__init__.py
#    أو التطبيق الجراحي بالفرق (إن كان main.py عندك معدّلاً محليًا عن الإصدار —
#    الفرق نسبيان a/… b/… فيُطبَّقان من جذر المشروع بخيار -p1):
cd /path/to/your/project
patch -p1 --dry-run < /path/to/package/DIFFS/app__main__py.R70.diff          # فحص أولي
patch -p1          < /path/to/package/DIFFS/app__main__py.R70.diff
patch -p1          < /path/to/package/DIFFS/app__models____init____py.R70.diff

# 3) التقارير والمرجع (اختياري لكن مستحسن)
cp -r package/files/reports/ /path/to/your/project/reports/
cp -r package/files/golden/  /path/to/your/project/golden/    # لقطة التكوين فقط (11KB)

# 4) لا pip install — المتطلبات لم تتغير إطلاقًا (cryptography موجود أصلًا)
```

### متغير بيئة واحد للإنتاج (مستحسن)
```bash
# مفتاح تشفير Fernet لحسابات التنفيذ — إن غاب يُشتق من SECRET_KEY مع تحذير في السجل (يعمل، لكن حدده صراحة في الإنتاج)
EXEC_MASTER_KEY="<سلسلة عشوائية طويلة تختارها وتبقيها ثابتة للأبد>"
```
> مهم: لا تغيّر EXEC_MASTER_KEY بعد إضافة حسابات — المفاتيح المخزنة فُتحت بمشتقه.

---

## 5) بروتوكول التحقق بعد الدمج (نفّذه بالترتيب — كل بند بأداته)

```bash
cd /path/to/your/project
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

| # | الفحص | الأداة | النتيجة المتوقعة |
|---|---|---|---|
| V1 | الإقلاع | سجل الإقلاع | الأسطر الأربع: `R70: بلاك ليست جاهزة (137 مرجعية)` · `R70: سجل السوق الموحد جاهز` · `R70: محرك الماسح أقلع` · `R70: محرك التنفيذ أقلع` |
| V2 | صحة القديم | `GET /health` ثم `GET /docs` | 200 كالعادة — القديم كله يعمل |
| V3 | الجرد الحاكم | `GET /openapi.json` | 214 مسارًا = 129 قديمًا + 85 جديدة · عدّ `/api/v1/eval` = 37 · `/radar` = 34 · `/exec` = 34 · `/notifications` = 4 |
| V4 | الماسح حي | `GET /api/v1/radar/health` | خيط حي + كلب {revives} + بث |
| V5 | المتجر | `GET /api/v1/eval/store` | تسلسلات فارغة/جزئية حسب جلبك (طبيعي أول مرة) |
| V6 | المظروف | `GET /api/v1/eval/runs?page=1` | `{"ok":true,"data":...,"meta":{...}}` — ليس شكل FastAPI الافتراضي |
| V7 | **التحقق الذهبي P1** | `POST /api/v1/eval/runs` بمصدر `{"type":"task_id","task_id":10001706}` ثم `GET /eval/runs/{id}/verify` | صف THETAUSDT: `matched: true` — نفس أرقام المرجع بت-بت (468.88772832017924% · 1706.66… · 14 صفقة · WR 42.857… · PF 10.536… · MaxDD 8.657…) |
| V8 | T6 صفر انحدار | أعِد بث حمولة بطل قائمة من الواجهة | نفس أرقامها السابقة بت-بت (أقوى إثبات عدم الكسر) |
| V9 | حساب ديمو | واجهة التنفيذ: أضف مفاتيح Testnet | فحص فوري؛ مفاتيح صحيحة = يولد disabled · خاطئة = رفض بلا تخزين |
| V10 | مفتاح الإيقاف | `POST /api/v1/exec/killswitch` ثم `rearm` | تفعيل → تجميد → شارة → إعادة تسليح |

> **XP1 (تنفيذ Testnet فعلي):** جاهز بمجرد إضافة مفاتيح الديمو من الواجهة — البنية كلها مختبرة حتى بوابة المفاتيح.

---

## 6) الجداول الـ 24 الجديدة (كلها معزولة — لا FK مع عالمك القائم)

`eval_runs` · `eval_results` · `strategy_bindings` · `strategy_binding_coins` · `radar_settings` · `radar_coin_states` · `radar_hot_log` · `radar_signals` · `radar_shadow_log` · `radar_blacklist` · `radar_blacklist_audit` · `candles` · `market_symbols` · `store_resync_log` · `store_stitch_rejected` · `trading_accounts` · `exec_settings` · `exec_orders` · `exec_positions` · `exec_events` · `exec_trades` · `system_notifications` · `notification_config` (+ جدول التهيئة التلقائي عند أول إقلاع — البذرة 137 تُزرع مرة واحدة)

> القاعدة القائمة (Postgres عندك) تُنشئها SQLAlchemy تلقائيًا عند الإقلاع الأول عبر `create_all` المعروف — لا هجرة يدوية ولا تعديل مخطط قائم.

---

## 7) استرجاع سريع (إن احتجت)
```bash
rm -rf /path/to/your/project/app
cp -r trading-system-backup-before-R70/app /path/to/your/project/app
```
الملفات كلها جديدة/مضافة — حذفها يعيدك للإصدار السابق حرفيًا.

---

## 8) بصمات الحزمة
شاهد `FILES-R70.md5` (بصمة كل ملف) و`MANIFEST-R70.json` (قائمة آلية كاملة قابلة للفحص البرمجي).
