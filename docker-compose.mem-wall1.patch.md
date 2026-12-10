# ترقيع docker-compose.yml — سقف Redis + تدوير أسرع لعامل Celery (MEM-WALL1)

سطران فقط يتغيران في docker-compose.yml على السيرفر:

## 1) خدمة redis — سقف ذاكرة صلب + إخلاء LRU للمفاتيح ذات TTL (الكاش فقط)

قبل (سطر command لخدمة redis):
```yaml
    command: redis-server --appendonly no
```

بعد:
```yaml
    command: redis-server --appendonly no --maxmemory 512mb --maxmemory-policy volatile-lru
```

لماذا volatile-lru بالذات: مفاتيح الكاش (db 0) كلها مكتوبة بـSETEX (لها TTL)
⇛ قابلة للإخلاء تحت الضغط — بينما مفاتيح وسيط Celery (db 1، رسائل kombu بلا
TTL) ومفاتيح النتائج لا تُمس أبداً. النتيجة: Redis لا يستطيع أبداً أكل
الجهاز، وأسوأ سيناريو = إخلاء مدخلات كاش (تُستأنف من المزود).

ملاحظة: 512mb سقف مريح لصندوق صغير؛ ارفعه لـ768mb/1gb إن كان جهازك أكبر
(الكاش بعد REDIS-KEY1 لا يحتاج إلا بضعة MB — السقف شبكة أمان لا أكثر).

## 2) خدمة celery-worker — إعادة تدوير أسرع (ذاكرة العامل المحتجزة بين المهام تعود للنظام أسرع)

قبل:
```yaml
    command: >
      sh -c "exec celery -A app.celery_app worker --loglevel=info
      --concurrency=${CELERY_WORKER_CONCURRENCY:-2}
      --max-tasks-per-child=8"
```

بعد:
```yaml
    command: >
      sh -c "exec celery -A app.celery_app worker --loglevel=info
      --concurrency=${CELERY_WORKER_CONCURRENCY:-2}
      --max-tasks-per-child=3"
```

مبرر: مهام الباك-تست 1m متعددة السنين تصل ذروة RSS متعددة-GB لكل مهمة،
وبين التدويرات يُبقي العامل العملية حية بذاكرة متضخمة (تجزئة pandas) —
تدوير كل 3 مهام يعيد الذاكرة كاملة للنظام بدل كل 8.

## بعد التعديل
```bash
docker compose up -d redis celery-worker
docker compose restart backend
```
(redis يعيد قراءة maxmemory عند الإقلاع؛ العامل يقرأ التدوير عند الإقلاع)
