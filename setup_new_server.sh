#!/usr/bin/env bash
# =============================================================================
# سكربت التشغيل الفوري على أي سيرفر Linux جديد (Docker + Docker Compose)
# الاستخدام:
#   chmod +x setup_new_server.sh
#   ./setup_new_server.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== [1/4] فحص Docker و Docker Compose ==="
if ! command -v docker >/dev/null 2>&1; then
  echo "❌ Docker غير مثبّت! ثبّته أولاً عبر: curl -fsSL https://get.docker.com | sh"
  exit 1
fi
if docker compose version >/dev/null 2>&1; then
  COMPOSE_CMD="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE_CMD="docker-compose"
else
  echo "❌ Docker Compose غير مثبّت!"
  exit 1
fi
echo "✅ Docker جاهز ($COMPOSE_CMD)"

echo "=== [2/4] تجهيز المجلدات وملف البيئة .env ==="
mkdir -p logs strategies reports
chown -R 1000:1000 logs strategies reports 2>/dev/null || chmod -R 777 logs strategies reports

if [ ! -f ".env" ]; then
  if [ -f ".env.new-server.example" ]; then
    cp .env.new-server.example .env
  elif [ -f ".env.example" ]; then
    cp .env.example .env
  else
    echo "❌ لم يُعثر على .env.new-server.example"
    exit 1
  fi

  # توليد SECRET_KEY + مفتاح Fernet قياسي صالح 100% لتشفير مفاتيح بايننس
  GEN_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))' 2>/dev/null || openssl rand -base64 48 | tr -d '\n')"
  GEN_FERNET="$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())' 2>/dev/null || openssl rand 32 | base64 | tr '+/' '-_' | tr -d '\n')"

  sed -i "s|REPLACE_WITH_RANDOM_SECRET_KEY|${GEN_SECRET}|g" .env
  sed -i "s|REPLACE_WITH_VALID_FERNET_KEY|${GEN_FERNET}|g" .env
  echo "✅ تم إنشاء .env وتوليد مفاتيح التشفير والأمان (SECRET_KEY + ENCRYPTION_KEY) تلقائياً"
else
  echo "ℹ️ ملف .env موجود مسبقاً — تم الإبقاء عليه دون تعديل"
fi

echo "=== [3/4] بناء وتشغيل كامل حاويات المنظومة (PostgreSQL + Redis + Backend + Celery + Autoheal) ==="
$COMPOSE_CMD up -d --build

echo "=== [4/4] انتظار جاهزية الباك-إند (/health) ==="
for i in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo ""
    echo "🚀 المنظومة تعمل بنجاح 100% على المنفذ 8000!"
    echo "   • فحص الصحة:  http://SERVER_IP:8000/health"
    echo "   • التوثيق:    http://SERVER_IP:8000/docs"
    echo ""
    echo "✅ الإعدادات الافتراضية المفعّلة تلقائياً من أول ثانية:"
    echo "   • الاستراتيجيات الخمس المعتمدة فقط (OMEGA_5A · RSI3D · RM1-OMEGA V2 · SCALP-OMEGA 3/4 & 5/4)"
    echo "   • الرادار: مسح البارد كل 5 دقائق + الحار كل 1 دقيقة"
    echo "   • التنفيذ التلقائي مفعّل على مستوى المنظومة كلها (سقف 100 مركز · 100 USDT · 1/عملة)"
    echo ""
    echo "👉 الخطوة الأخيرة فقط: افتح الواجهة الأمامية، أضف مفاتيح حساب بايننس (API Key + Secret) وفعّل الحساب!"
    exit 0
  fi
  sleep 3
done

echo "⚠️ لم يستجب /health خلال دقيقتَين — راجع السجلات بالأمر: $COMPOSE_CMD logs -f backend"
exit 1
