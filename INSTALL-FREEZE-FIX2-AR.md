# خطوات نشر FREEZE-FIX2 — نهاية جدار الذاكرة (تسريب كاش Redis + استنزاف RAM)

**المشكلة المُحلّة**: «النظام يتجمد ولا يخدم باقي النقاط» — تجمد كلي مُلتقط
مباشرة 2026-12-10 من 07:18:46 حتى 07:52+ (34+ دقيقة): كل النقاط 000 حتى
`openapi.json` و`/docs` ومسارات 404 — أي أن **الآلة كلها** (لا التطبيق)
كانت غارقة في swap. الجذر: نمو ذاكرة بلا سقف على صندوق واحد بلا حدود
(mem_limit) — أشد المساهمات: **مفتاح كاش Redis فريد لكل استدعاء حي**
(طوابع now بدقة الميكروثانية في المفتاح ⇒ مدخل جديد لكل تقييم، TTL ساعة،
0.1–1MB لكل واحد) + احتجاز عامل Celery لذاكرة متعددة-GB بين التدويرات
(كل 8 مهام) + أبناء مسبح الحساب الحي (2 عامل uvicorn × forkserver).

**الحزمة (3 طبقات دفاع)**:
1. `app/services/data_service.py` — REDIS-KEY1: تكميم مفتاح الكاش إلى شبكة
   الشمعة (نفس رياضيات المزود الداخلية — بيانات بت-بت) ⇒ نمو محدود + الكاش
   يضرب فعلاً داخل عمر الشمعة (تسريع مجاني للاستطلاع الحي).
2. `docker-compose.mem-wall1.patch.md` — سقف Redis الصلب (volatile-lru:
   الكاش يُخلى تحت الضغط، وسيط Celery لا يُمس) + تدوير العامل كل 3 مهام.
3. أوامر التحقق الذاتي بعد النشر (`verify/verify_freeze_fix2.py`).

---

## 0) فك التجمد الآني (الآن — الصندوق مجمّد)

```bash
# من على السيرفر المضيف:
free -h                                   # التوثيق قبل (سطر Swap — كم مستهلك؟)
docker stats --no-stream                  # من يأكل RAM الآن؟
docker restart trading-backend trading-celery-worker    # الإنعاش
# redis يُترك عمداً: مدخلات الكاش المسربة لها TTL ساعة وتنتهي وحدها؛
# (اختياري للتوثيق قبل الترقيع):
docker exec trading-redis redis-cli dbsize
docker exec trading-redis redis-cli --scan --pattern 'historical:*' | wc -l   # ← دليل التسريب
```

## 1) النشر (5 دقائق)

```bash
cd ~/TR_platform/backend   # جذر مشروعك على السيرفر

# 1. نسخة احتياطية للملف الوحيد الذي يتغير في الكود
cp app/services/data_service.py app/services/data_service.py.bak_freeze_fix2

# 2. ضع ملف الحزمة مكانه
cp FREEZE-FIX2/app/services/data_service.py app/services/data_service.py

# 3. طبّق سطري docker-compose (انظر docker-compose.mem-wall1.patch.md):
#    redis:    command: redis-server --appendonly no --maxmemory 512mb --maxmemory-policy volatile-lru
#    celery:   --max-tasks-per-child=8  ←  --max-tasks-per-child=3

# 4. أعد البناء والإقلاع
docker compose up -d --build
# (يُبنى backend + celery-worker معاً؛ redis يقرأ السقف عند إقلاعه)

# 5. تتبع الإقلاع — علامة الترقيع عند أول تقييم حي:
docker logs -f trading-backend 2>&1 | grep -m1 -E "Uvicorn running|Application startup complete"
```

## 2) التحقق بعد النشر

```bash
# أ) فحص الآلي الشامل (يغطي: السقف مفعّل · نمو المفاتيح محدود تحت استطلاع
#    مكثف · used_memory تحت السقف · /health ثابت تحت الحمل):
python3 FREEZE-FIX2/verify/verify_freeze_fix2.py --server http://localhost:8000

# ب) الدليل الرقمي على إيقاف التسريب — قارن قبل/بعد دقيقة استطلاع:
docker exec trading-redis redis-cli --scan --pattern 'historical:*' | wc -l
# قبل الترقيع: يزداد مع كل استدعاء حي · بعد الترقيع: +مدخل واحد لكل رمز:فريم:خلية شمعة

# ج) تجربتك أنت (القياس الحاسم): افتح واجهة الشارت وتنقّل بين التابات أثناء
#    إغلاق شمعة 15m — كل النقاط تستجيب فوراً؛ وكررها 10 دقائق متواصلة.
```

## 3) التراجع (دقيقتان)

```bash
cp app/services/data_service.py.bak_freeze_fix2 app/services/data_service.py
# أرجع سطري compose، ثم:
docker compose up -d --build
# تراجع سلوكي بلا كود لطبقة السقف: أزل --maxmemory من سطر redis وأعد up -d
```

## 4) خريطة العقد (ما الذي لم يتغير)

- بيانات الشموع المُعادة: **بت-بت كما كانت** — التكميم يطابق رياضيات المزود
  الداخلية على حدود الجلب (نفس آخر شمعة مغلقة ونفس الرأس؛ البرهان في التقرير).
- كاش نجاح 10s/سلبي/single-fixture الإشارة الحية: كما هو.
- عزل الحساب الحي في العمليات (FREEZE-FIX1): كما هو — يعمل (قياس اليوم:
  /health كان 0.4s بينما تقييم حي 16s — العزل يفعل فعله).
- نوافذ verbatim (LIVE-SYNC1) والجدران والكاش القرصي: كما هي.
- المحرك/الصفقات/النتائج: لا علاقة لها بهذه الطبقة إطلاقاً.
