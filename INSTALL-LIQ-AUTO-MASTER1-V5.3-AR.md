# دليل التركيب — LIQ-AUTO-MASTER1-V5.3 (STATE-FIX) · دقيقتان + ترحيل أحادي مرة واحدة

> هذه الحزمة تجمع كل ما ينقصك في مرة واحدة: ملفات V5.2 الخمسة (غير المطبقة عندك) + Dockerfile المُصلَح (`/app/state`) + compose (عندك صحيح — بلا تغيير). اتبع الخطوات **بالترتيب** — الخطوة 2 (الترحيل) **مرة واحدة فقط** وهي التي تحمي حسابك وإعداداتك من أول rebuild.

---

## الخطوة 0) نسخة احتياطية ما قبل النشر (إلزامية — نصف دقيقة)

```bash
cd /path/to/your/repo        # جذر المستودع (مكان Dockerfile وdeploy/)
docker exec trading-backend tar czf /tmp/pre-v53.tgz -C /app/data liquidity_auto.db liquidity_auto.db.bak liquidity_auto.db.bak.1 2>/dev/null \
  || docker exec trading-backend tar czf /tmp/pre-v53.tgz -C /app/state liquidity_auto.db 2>/dev/null || true
docker cp trading-backend:/tmp/pre-v53.tgz ./BACKUP-PRE-V53.tgz
ls -la BACKUP-PRE-V53.tgz     # احتفظ به — طريق التراجع الكامل
```

## الخطوة 1) سحب القاعدة الحية من الحاوية القديمة (قبل أي rebuild!)

قاعدتك الحية الآن في طبقة الحاوية (`/app/data`) — ستحتوي: حسابك المربوط ($5006.88) · إعداداتك (both + auto×3 + حارس 4% + فاصل 45ث) · سجل صفقاتك وأرشيفك:

```bash
docker cp trading-backend:/app/data/liquidity_auto.db       ./liq-migrate.db
docker cp trading-backend:/app/data/liquidity_auto.db.bak   ./liq-migrate.db.bak   2>/dev/null || true
docker cp trading-backend:/app/data/liquidity_auto.db.bak.1 ./liq-migrate.db.bak.1 2>/dev/null || true
ls -la ./liq-migrate.db       # يجب أن يكون بحجم > 0 — إن فشلت الأوامر جرّب المسار /app/state بدل /app/data
```

> لو كان `docker cp` من `/app/data` فشل: جرّب `docker exec trading-backend ls -la /app/data /app/state` لتعرف أين قاعدتك الحية فعلاً، واسحب من هناك. المهم: ملف `liq-migrate.db` بين يديك بحجم سليم **قبل** الخطوة 3.

## الخطوة 2) تراكب ملفات الحزمة (5 ملفات وحدة + Dockerfile)

فك الحزمة وتراكبها على جذر المستودع:

```bash
unzip LIQ-AUTO-MASTER1-V5.3-MERGE-PACKAGE.zip -d v53-pkg
\cp -f v53-pkg/app/liquidity_auto/*.py   app/liquidity_auto/
\cp -f v53-pkg/app/main.py               app/main.py
\cp -f v53-pkg/Dockerfile                ./Dockerfile
# deploy/docker-compose.yml عندك صحيح أصلاً — بلا تغيير. (الموجود في الحزمة مطابق حرفياً لما عندك)
```

تحقق سريع قبل البناء — سطر الإصدار والفخ المُصلَح:

```bash
grep '^VERSION' app/liquidity_auto/__init__.py        # ⇐ VERSION = "liq-futures-24-7-master-1.5.2"
grep -c '/app/state' Dockerfile                        # ⇐ 2 (السطر + التعليق)
grep -c 'signals/execute' app/liquidity_auto/router.py # ⇐ ≥ 2 (النقطة الجديدة موجودة)
```

## الخطوة 3) إعادة البناء (compose عندك فيه سطرا الـvolume — لا تلمسه)

```bash
docker compose up -d --build
```

## الخطوة 4) حقن القاعدة المهاجرة داخل الحجم الجديد (مرة واحدة فقط)

```bash
docker compose stop backend
docker cp ./liq-migrate.db       trading-backend:/app/state/liquidity_auto.db
docker cp ./liq-migrate.db.bak   trading-backend:/app/state/liquidity_auto.db.bak   2>/dev/null || true
docker cp ./liq-migrate.db.bak.1 trading-backend:/app/state/liquidity_auto.db.bak.1 2>/dev/null || true
# ملكية trader (uid 1000) — الحاوية متوقفة الآن فلا يمكن exec:
docker run --rm -v liq_auto_state:/state alpine chown -R 1000:1000 /state
docker compose up -d
```

## الخطوة 5) اختبار القبول الحي (دقيقة)

```bash
# 1. الإصدار الجديد:
curl -s http://localhost:8000/api/v1/liquidity-auto/status | grep -o '"version":"[^"]*"'
#    ⇐ liq-futures-24-7-master-1.5.2

# 2. حسابك نجا (الترحيل نجح):
curl -s http://localhost:8000/api/v1/liquidity-auto/accounts | grep -o '"wallet_balance":[0-9.]*'
#    ⇐ 5006.88

# 3. إعداداتك ناجية:
curl -s http://localhost:8000/api/v1/liquidity-auto/config | grep -o '"sim_side_mode":"[^"]*"'
#    ⇐ "both"   (إن رجعت long بعد الترحيل — أعدها كما فعلتُ اليوم: PUT /config)

# 4. البقاء عبر rebuild (إثبات نهاية الفقدان — اختياري):
docker compose up -d --build && sleep 45
curl -s http://localhost:8000/api/v1/liquidity-auto/accounts | grep -o '"wallet_balance":[0-9.]*'
#    ⇐ ما زال 5006.88 — القاعدة الآن في حجم مسمى ينجو من كل rebuild للأبد

# 5. النقطة الجديدة (تنفيذ يدوي — بعد نشرها أرسل لي كلمة وأنفّذ أمامك أقرب شورت):
curl -s -X POST http://localhost:8000/api/v1/liquidity-auto/signals/execute \
  -H 'Content-Type: application/json' -d '{"side":"short"}'
```

## التراجع (دقيقة واحدة)

```bash
# ملفات الوحدة الخمسة + Dockerfile من BACKUP-PRE-V53.tgz أو من نسخة V5.1، ثم:
docker compose up -d --build
```

---

## أسئلة متوقعة

**«لماذا الحقن بمرحلتين (سحب قبل البناء + حقن بعده)؟**» — لأن طبقة الحاوية القديمة تُمسح لحظة `up -d --build`، والحجم المسمى الجديد يبدأ فارغاً؛ فلا بد من «جسر» خارجي (ملف `liq-migrate.db` على المضيف) ينقل البيانات بينهما. تُنفَّذ مرة واحدة فقط — بعدها كل rebuild يقرأ من الحجم مباشرة.

**«وإن نسيت الخطوة 1 و-built مباشرة؟**» — ضاع الحساب والإعدادات والسجل (كما حدث صباح نشر V5.1). تعيدها يدوياً من الواجهة، أو من `BACKUP-PRE-V53.tgz` إن حفظته.

**«/app/state في Dockerfile — لماذا هي إلزامية؟**» — بدون وجود المجلد في الصورة بملكية trader، يُنشئ Docker الحجم المسمى بملكية root عند أول ربط، فيفشل التطبيق في كتابة القاعدة هناك ويموت المحرك بصمت. نفس فخ `chart_data` السابق — عولج بسطر واحد.
