"""Trading Backend — FastAPI application entrypoint.

Wires up application lifecycle (database init/teardown), CORS, core routers
and health/debug endpoints. Run with: uvicorn app.main:app
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.routing import APIRoute

from app.config import settings
from app.database import close_db, init_db
from app.routers import (
    agent_docs,
    agent_report,  # ✅ ROUND34: تقرير وكيل الفرونت اند الحي عبر API
    api,
    backtest,
    backtest1,  # ✅ الجولة 11: كان موجوداً في الكود وغير مسجّل — سبب 404 على /backtest1/*
    drawings,
    exit_strategy,  # ✅ ROUND40: محرك استراتيجية الخروج (Exit-Engine) — /exit-strategy/*
    filtering,
    indicators,
    live_strategy,  # ✅ الجولة 16: الإشارة الحية للاستراتيجية (عقد ROUND16)
    market_data,
    mtf,
    overlays,  # ✅ الجولة 10: مؤشرات البنية (ZigZag/Fib/Trendline)
    settings as settings_router,
    stock_analysis,
    strategies,
    strategies1,
    users,
    websocket,
)

# ✅ R70 — محركات الجولة: التقييم · الماسح · التنفيذ · الإشعارات (وحدات معزولة — T1/T2)
from app.routers import (  # noqa: E402
    eval as r70_eval_router,
    exec as r70_exec_router,
    liquidity as r72_liquidity_router,
    notifications_router as r70_notifications_router,
    radar as r70_radar_router,
)

# ----------------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------------
logging.basicConfig(
    level=getattr(logging, str(getattr(settings, "LOG_LEVEL", "INFO")).upper(), logging.INFO),
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------------
# Application lifespan
# ----------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize resources on startup and release them on shutdown."""
    # ✅ R50: إعادة محاولة تهيئة القاعدة — مع عمال uvicorn متعددين قد
    # يتسابق عاملان على CREATE TABLE IF NOT EXISTS لحظة الإقلاع؛
    # إعادة محاولة قصيرة (3 محاولات) تجعل الإقلاع حتمياً بدل انهيار
    # العامل وترك الحاوية تدور.
    last_exc = None
    for attempt in range(1, 4):
        try:
            await init_db()
            logger.info("Database initialized")
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning(
                "init_db attempt %d/3 failed: %s", attempt, exc
            )
            import asyncio as _asyncio

            await _asyncio.sleep(1.5)
    if last_exc is not None:
        logger.exception("Failed to initialize database")
        raise RuntimeError("Database initialization failed; refusing to serve requests")

    # ✅ الجولة 6: تقرير صحة تخزين SQLite عند الإقلاع — يظهر في docker logs
    # ويعطي المسار/الصلاحيات/البديل المُفعّل لكل قاعدة (رؤية كاملة بلا تخمين).
    try:
        from app.core.storage_health import log_storage_report
        log_storage_report()
    except Exception:  # noqa: BLE001
        logger.exception("Storage health report failed (non-fatal)")

    # ✅ R70 — إقلاع محركات الجولة (بذرة البلاك ليست + سوق الماسح + المحركان الحيّان)
    try:
        from app.services.blacklist_service import ensure_blacklist_seeded

        await ensure_blacklist_seeded()
        logger.info("R70: بلاك ليست جاهزة (137 مرجعية عند أول تهيئة)")
    except Exception:  # noqa: BLE001
        logger.exception("R70 blacklist seed failed (non-fatal)")
    try:
        from app.services.market_catalog import startup_refresh

        await startup_refresh()
        logger.info("R70: سجل السوق الموحد جاهز (market_symbols)")
    except Exception:  # noqa: BLE001
        logger.exception("R70 market catalog refresh failed (non-fatal)")
    # ✅ EVAL-FIX1 (E3) — استشفاء إقلاع التقييم: التشغيلات التي مات مالكها
    # مع إعادة النشر تُقلب إلى paused (قابلة للاستئناف) بدل يتيمة أبدية.
    # تحت قفل استشاري (EVAL_BOOT_LOCK_KEY) ينفذها عامل uvicorn واحد فقط.
    try:
        from app.services.eval_coordinator import coordinator as _eval_coord

        _recovered = await _eval_coord.recover_stale_runs()
        if _recovered.get("recovered_to_paused"):
            logger.info(
                "EVAL-FIX1: استشفاء الإقلاع — %s", _recovered,
            )
    except Exception:  # noqa: BLE001
        logger.exception("EVAL-FIX1 eval boot recovery failed (non-fatal)")
    try:
        from app.engines.radar_supervisor import radar

        radar.start()
        logger.info("R70: محرك الماسح أقلع")
    except Exception:  # noqa: BLE001
        logger.exception("R70 radar start failed (non-fatal)")
    try:
        from app.engines.exec_supervisor import exec_engine

        exec_engine.start()
        logger.info("R70: محرك التنفيذ أقلع")
    except Exception:  # noqa: BLE001
        logger.exception("R70 exec start failed (non-fatal)")
    # ✅ R72 — إقلاع ماسح السيولة الخام المستقل (كل عملات السوق — بلا بوابات)
    try:
        from app.engines.liquidity_supervisor import liquidity_engine

        liquidity_engine.start()
        logger.info("R72: ماسح السيولة الخام أقلع")
    except Exception:  # noqa: BLE001
        logger.exception("R72 liquidity scanner start failed (non-fatal)")

    yield

    # ✅ R70 — إيقاف المحركين الحيّين قبل إغلاق القاعدة
    try:
        from app.engines.radar_supervisor import radar

        radar.stop()
    except Exception:  # noqa: BLE001
        logger.exception("R70 radar stop failed (non-fatal)")
    try:
        from app.engines.exec_supervisor import exec_engine

        exec_engine.stop()
    except Exception:  # noqa: BLE001
        logger.exception("R70 exec stop failed (non-fatal)")
    # ✅ R72 — إيقاف ماسح السيولة الخام قبل إغلاق القاعدة
    try:
        from app.engines.liquidity_supervisor import liquidity_engine

        liquidity_engine.stop()
    except Exception:  # noqa: BLE001
        logger.exception("R72 liquidity scanner stop failed (non-fatal)")
    try:
        await close_db()
        logger.info("Database connection closed")
    except Exception:
        logger.exception("Error while closing database")


# ----------------------------------------------------------------------------
# Application instance
# ----------------------------------------------------------------------------
from app.utils.json_safe import SafeJSONResponse  # noqa: E402 - after settings

_OPENAPI_DESCRIPTION = """
## منصة التداول — الواجهة البرمجية الكاملة | TR Platform API

توثيق كامل **بدون أي غموض** لوكيل الفرونت: نقاط النهاية، نماذج البيانات،
أمثلة استجابات حقيقية، بروتوكول الشموع اللانهائية، وصيغ رسائل البث الحي.

### 🚀 نقطة البداية لوكيل الفرونت (Start Here)
| المورد | الرابط | الاستخدام |
|---|---|---|
| 📘 **عقد الوكيل الكامل** | [`/agent/contract.json`](/agent/contract.json) | **اقرأ أولاً** — عقد آلي كامل: كل نقطة + أمثلة + بروتوكولات |
| 📗 **دليل الوكيل (HTML)** | [`/agent`](/agent) | صفحة عربية RTL تشرح كل شيء خطوة بخطوة |
| 📙 **Markdown خام** | [`/agent/contract.md`](/agent/contract.md) | نسخة نصية للقراءة البرمجية |
| 📕 **OpenAPI Schema** | [`/openapi.json`](/openapi.json) | هذا الملف — يُولَّد من الكود الفعلي (مصدر الحقيقة) |

### ⚡ أهم 3 نقاط لاحتياجات الشارت
```http
GET /api/v1/market/candles/crypto/BTCUSDT?timeframe=1h&limit=2000            ← آخر 2000 شمعة
GET /api/v1/market/candles/crypto/BTCUSDT?timeframe=1h&limit=2000&before=...  ← أقدم (تمرير يسار)
WS  /api/v1/market/ws/live/crypto/BTCUSDT?timeframe=1m                        ← بث حي kline
```
**لا يوجد حد على إجمالي الشموع** — التاريخ الكامل متاح عبر التمرير (`has_more` / `next_before`).

### 🧭 خريطة الوحدات (Tags)
- **market-data**: الشموع + الرموز + الأسعار + البث الحي
- **websocket**: مسارات `/ws` (stream/market-overview/filtering/indicators/chart)
- **indicators**: 54 مؤشراً + Pine Transpiler + الإشارات
- **strategies / backtest / filtering / mtf / stocks-analysis / users / settings**
""".strip()

app = FastAPI(
    title="TR Platform — Trading Backend API",
    version=settings.VERSION,
    lifespan=lifespan,
    default_response_class=SafeJSONResponse,
    description=_OPENAPI_DESCRIPTION,
    openapi_tags=[
        {"name": "meta", "description": "صحة الخدمة والفهارس — service health & root index"},
        {
            "name": "market-data",
            "description": (
                "### الشموع والأسعار والرموز — مصدر حقيقة الشارت\n"
                "- `GET /candles/{market}/{symbol}` — **النقطة الموصى بها للشارت**: ترقيم صفحات cursor-based "
                "(`limit` + `before`) مع `has_more`/`next_before` للتمرير اللانهائي بنمط TradingView.\n"
                "- `GET /historical/{market}/{symbol}` — تاريخ كامل حتى 10 سنوات (استجابة كبيرة — استخدم للتصدير/التحليل).\n"
                "- `GET /price/{market}/{symbol}` — السعر الحي.\n"
                "- `WS /ws/live/{market}/{symbol}` — بث kline حي.\n"
                "الأسواق: `crypto` (774 رمزاً من Binance) و`stocks` (5,222 رمزاً)."
            ),
        },
        {
            "name": "websocket",
            "description": (
                "قنوات البث الحي تحت `/ws`: نظرة عامة على السوق، بث رمز واحد، فلترة حية، "
                "وشاشة المؤشرات. **ملاحظة مهمة لوكيل الفرونت:** بث الشموع الحية للشارت موصى به عبر "
                "`/api/v1/market/ws/live/{market}/{symbol}` (وسم market-data)، والبديل الاحتياطي المعتمد "
                "هو Binance WS مباشر `wss://stream.binance.com:9443/ws/{symbol}@kline_{tf}`."
            ),
        },
        {
            "name": "indicators",
            "description": "54 مؤشراً فنياً + دليل الاعدادات الافتراضية لكل مؤشر + تحويل Pine Script + إشارات تداول مركبة. اكتشف القائمة الحية عبر `GET /available`.",
        },
        {"name": "strategies", "description": "بناء واستعلام استراتيجيات التداول (مؤشرات مركبة وشروط دخول/خروج)"},
        {"name": "strategies1", "description": "واجهة استراتيجيات بديلة/مبسطة — استخدمها فقط إذا احتجت شكلاً مختلفاً"},
        {"name": "backtest", "description": "محرك الاختبار التاريخي: تشغيل استراتيجية على بيانات حقيقية وإرجاع الصفقات والمنحنى"},
        {"name": "backtest1", "description": "محرك اختبار بديل — نفس الغرض مع اختلافات في الحمولة"},
        {"name": "filtering", "description": "فلترة شاملة للرموز حسب معايير فنية (WS + REST) للكاشف والمسح السوقي"},
        {"name": "users", "description": "تسجيل/دخول JWT + الملف الشخصي + قوائم المتابعة — يتغير حسب نقطة بمصادقة Bearer"},
        {"name": "settings", "description": "إعدادات المستخدم والحسابات API للمنصات + تشغيل/اختبار الفلاتر المحفوظة"},
        {"name": "stocks-analysis", "description": "تحليل الأسهم الأمريكية: ملخص، مؤشرات، توصيات مبنية على بيانات yfinance"},
        {"name": "mtf", "description": "تحليل متعدد الفريمات: تصويت موزون (خفيف/متوسط/ثقيل) لمؤشر مركب على عدة فريمات"},
        {"name": "core", "description": "نقاط أساسية مشتركة (رموز/صحة) — بديل قديم، فضّل market-data"},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------------------------------------------------------------------
# ✅ R50 — ضغط الاستجابات (GZip): مستندات الباك-تست الثقيلة (52-208MB JSON)
# كانت تُرسل غير مضغوطة — الضغط يقللها 8-12× فيصبح تحميل المكتبة أسرع
# دراماتيكياً وتتقلص مدة احتلال حلقة الأحداث لكتابة المقابس.
# (يُطبّق فقط على الردود > 1KB — الصغيرة تبقى كما هي بلا overhead)
# ----------------------------------------------------------------------------
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)


# ----------------------------------------------------------------------------
# ✅ الجولة 6: توثيق ذاتي لحد limit الأقصى (طلب الفرونت — تقرير الجولة 5 #3)
# كل استجابات نقاط الشموع تحمل X-Max-Limit بقيمة الحد المقبول للنقطة نفسها:
#   /api/v1/market/candles/{market}/{symbol}        → 5000  (صفحة التمرير)
#   /api/v1/market/candles/{market}/{symbol}/range  → 20000 (نطاق from/to)
# ترويسة ثابتة على كل الاستجابات (200/422/500) ليكتشفها العميل ذاتياً.
# ----------------------------------------------------------------------------
_X_MAX_LIMIT_DEFAULT = 5000
_X_MAX_LIMIT_RANGE = 20000


@app.middleware("http")
async def candles_max_limit_header(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/v1/market/candles"):
        if path.endswith("/range"):
            response.headers["X-Max-Limit"] = str(_X_MAX_LIMIT_RANGE)
        else:
            response.headers["X-Max-Limit"] = str(_X_MAX_LIMIT_DEFAULT)
    return response


# ----------------------------------------------------------------------------
# Routers
# ----------------------------------------------------------------------------
API_PREFIX = settings.API_V1_PREFIX

app.include_router(api.router, prefix=API_PREFIX)
app.include_router(market_data.router, prefix=f"{API_PREFIX}/market")
app.include_router(backtest.router, prefix=f"{API_PREFIX}/backtest")
app.include_router(backtest1.router, prefix=f"{API_PREFIX}/backtest1")  # ✅ الجولة 11: تسجيل الراوتر المفقود
app.include_router(indicators.router, prefix=f"{API_PREFIX}/indicators")
app.include_router(strategies.router, prefix=f"{API_PREFIX}/strategies")
app.include_router(strategies1.router, prefix=f"{API_PREFIX}/strategies1")
app.include_router(websocket.router, prefix="/ws")
app.include_router(filtering.router, prefix=f"{API_PREFIX}/filtering")
app.include_router(users.router, prefix=f"{API_PREFIX}/users")
app.include_router(settings_router.router, prefix=f"{API_PREFIX}/settings")
app.include_router(stock_analysis.router, prefix=f"{API_PREFIX}/stocks")
app.include_router(drawings.router, prefix=f"{API_PREFIX}/chart")  # ✅ الجولة 4: أدوات الرسم
app.include_router(mtf.router, prefix=f"{API_PREFIX}/mtf")
app.include_router(overlays.router, prefix=f"{API_PREFIX}/overlays")  # ✅ الجولة 10: ZigZag/Fib/Trendline
app.include_router(live_strategy.router, prefix=f"{API_PREFIX}/live")  # ✅ الجولة 16: GET /live/strategy/signal
app.include_router(agent_report.router, prefix=f"{API_PREFIX}/agent")  # ✅ ROUND34: تقرير وكيل الفرونت (GET /agent/report · /agent/report/live · /agent/health)
app.include_router(exit_strategy.router, prefix=f"{API_PREFIX}/exit-strategy")  # ✅ ROUND40: محرك الخروج (health · defaults · validate · describe · backtest)

# ✅ R70 — المحركات الثلاثة + الإشعارات (109 نقاط · عزل كامل C9/C16)
app.include_router(r70_eval_router.router, prefix=f"{API_PREFIX}/eval")        # 🧪 محرك التقييم (37 نقطة)
app.include_router(r70_radar_router.router, prefix=f"{API_PREFIX}/radar")      # 🛰️ محرك الماسح (34 نقطة)
app.include_router(r72_liquidity_router.router, prefix=f"{API_PREFIX}/radar")   # 💧 ماسح السيولة الخام (4 نقاط — /radar/liquidity/*)
app.include_router(r70_exec_router.router, prefix=f"{API_PREFIX}/exec")        # ⚡ محرك التنفيذ (34 نقطة)
app.include_router(r70_notifications_router.router, prefix=f"{API_PREFIX}/notifications")  # 🔔 الإشعارات (4 نقاط)

# ✅ LIQ-FUTURES-24-7-MASTER — الوحدة المعزولة 100% (كاشف السيولة G-S1 + اختبار
# الفيبو + التنفيذ الآلي 24/7 على Binance Futures Testnet تحت /api/v1/liquidity-auto/*)
# الربط الوحيد المسموح: 3 أسطر دفاعية داخل try/except — أي فشل فيها لا يوقف التطبيق.
try:
    from app.liquidity_auto.router import router as liquidity_auto_router, attach_liquidity_auto_lifecycle
    app.include_router(liquidity_auto_router)
    attach_liquidity_auto_lifecycle(app)
except Exception as _liq_auto_err:
    logger.warning("liquidity_auto isolated module skipped: %s", _liq_auto_err)

# ✅ R70 — معالج أخطاء المظروف الموحد (للمحركات الجديدة فقط — لا يمس القائم)
from app.envelope import register_exception_handlers  # noqa: E402

register_exception_handlers(app)


# ----------------------------------------------------------------------------
# Basic endpoints
# ----------------------------------------------------------------------------
@app.get("/", tags=["meta"], summary="فهرس الخدمة — كل روابط التوثيق")
async def root():
    """Service metadata and pointers — نقطة البداية: كل روابط التوثيق والعقد في مكان واحد."""
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs",
        "openapi": "/openapi.json",
        "agent": {
            "contract_json": "/agent/contract.json",
            "contract_md": "/agent/contract.md",
            "guide_html": "/agent",
            "note": "ابدأ هنا يا وكيل الفرونت — عقد كامل بدون غموض",
        },
        "demo_chart": "/demo/chart.html",
        "websocket": "/ws",
    }


@app.get("/health", tags=["meta"])
async def health():
    """Simple liveness probe."""
    return {"status": "ok"}


@app.get("/health/storage", tags=["meta"])
async def health_storage():
    """✅ الجولة 6: تشخيص حي لتخزين SQLite — المسارات، الصلاحيات، المستخدم،
    وأي مسار بديل مُفعّل. أداة إثبات مباشرة أن مشاكل
    'unable to open database file' / 'readonly database' انتهت (أو تشخيصها فوراً)."""
    from app.core.storage_health import storage_status
    return storage_status()


# ----------------------------------------------------------------------------
# Professional chart demo (TradingView-style) — served same-origin from the API
# Open: /demo/chart.html   (uses /api/v1/market/candles + /ws/live automatically)
# ----------------------------------------------------------------------------
from pathlib import Path as _Path  # noqa: E402

_DEMO_DIR = _Path(__file__).resolve().parent.parent / "demo"
if _DEMO_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles  # noqa: E402

    app.mount("/demo", StaticFiles(directory=str(_DEMO_DIR), html=True), name="demo")


# ----------------------------------------------------------------------------
# Agent contract endpoints (/agent, /agent/contract.json, /agent/contract.md)
# ----------------------------------------------------------------------------
app.include_router(agent_docs.router)


if settings.DEBUG:

    @app.get("/debug/routes", tags=["meta"])
    async def debug_routes():
        """List all registered routes (debug builds only)."""
        routes = []
        for route in app.routes:
            if isinstance(route, APIRoute):
                routes.append({"path": route.path, "name": route.name, "methods": sorted(route.methods)})
        return {"routes": routes}
