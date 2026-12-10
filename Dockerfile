# =============================================================================
# Trading Backend API — Dockerfile
# FastAPI + Celery worker share this image (see docker-compose.yml).
# =============================================================================

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# --- System dependencies (gcc for some wheels, curl for HEALTHCHECK) -------------
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        curl \
    && rm -rf /var/lib/apt/lists/*

# --- Python dependencies (cached unless requirements change) ----------------------
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# --- Application code (respects .dockerignore — secrets are NOT baked in) ---------
COPY . .

# --- Runtime directories (mounted as volumes in docker-compose) --------------------
# ✅ الجولة 6: chart_data — مجلد قواعد SQLite (المؤشرات المحفوظة + أدوات الرسم).
# وجوده في الصورة بملكية trader يجعل الـ named volume chart_data يرث الملكية
# الصحيحة عند أول ربط — لا readonly ولا directories فارغة بعد اليوم.
# ✅ STATE-FIX-V5.3: إضافة /app/state إلى القائمة — كان ناقصاً وبدونه يُنشئ
# Docker الـ named volume liq_auto_state بملكية root عند أول ربط (المسار غير
# موجود في الصورة أصلاً) فيفشل التطبيق (trader) في إنشاء/كتابة قاعدة المحرك
# ⇐ «فشل تهيئة القاعدة (غير قاتل)» في السجل ثم موت المحرك بصمت عند أول
# نشر نظيف — نفس فخ chart_data الذي أُصلح من قبل بالضبط.
RUN mkdir -p /app/logs /app/strategies /app/reports /app/chart_data /app/data /app/state \
    && useradd -m -u 1000 trader \
    && chown -R trader:trader /app
USER trader

EXPOSE 8000

# --- Healthcheck: /health is served at the app root (app/main.py) -------------------
# ✅ R49: timeout 5s→10s و retries 3→5 — كان الحساب الثقيل داخل حلقة الأحداث
# يفشل 3 فحوص متتالية خلال الذروة فتُعلَّم الحاوية unhealthy وتُعاد تشغيلها
# في وسط طلبات معلقة (بصمة لوج الإنتاج: Started server process [1] بلا
# traceback). الجذر عولج في R49 (كل البناء الثقيل في to_thread) — هذا
# تحصين إضافي للمسارات غير المتوقعة.
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1

# --- Start app ------------------------------------------------------------------------
# ✅ R50 — عمال uvicorn متعددون: عملية واحدة كانت تعني أي حجب عابر
# (فك JSON ضخم، تسلسل 200MB، GC) = تجميد كامل للنظام كله ثم فشل
# healthcheck وإعادة تشغيل الحاوية. عاملان (افتراضياً — قابل للضبط
# عبر WEB_CONCURRENCY) يعنيان أن عاملًا مشغولاً بتحميل ثقيل لا يمنع
# الآخر من خدمة /health و/tasks والشارت الحي. الحالة داخل العملية
# (كاش/سجل) مرآتها الحقيقية في PostgreSQL فلا يتأثر العقد.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2}"]
