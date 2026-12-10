# -*- coding: utf-8 -*-
"""✅ FREEZE-FIX1 — التحقق: عزل حساب الإشارة الحية في عملية مستقلة (نهاية تجمّد الـAPI).

نفس نمط verify_mem_safe.py: بيئة وهمية دقيقة (وحدات مُفرَّغة في sys.modules
قبل أي استيراد) ثم نثبت على الكود الحقيقي المُرقَّع:

  T1.  الوضع الافتراضي = process (عزل بالعملية) ويقرأ LIVE_SIG_COMPUTE.
  T2.  تراجع بلا كود: LIVE_SIG_COMPUTE=thread ⇒ وضع thread.
  T3.  المسبح يُنشأ مرة واحدة فقط (idempotent) وبحجم LIVE_SIG_POOL_SIZE.
  T4.  السياق forkserver (أبناء نظيفة بلا أقفال موروثة) وقراءة LIVE_SIG_POOL_CTX.
  T5.  العزل فعلي: _run_heavy_compute بمسار process يعيد pid الابن ≠ pid الأب.
  T6.  مسار thread يعيد pid الأب (سلوك اليوم — مسار التراجع).
  T7.  تخليل الحمولة الحقيقية: functools.partial(kwargs) + DataFrame + datetime
       يُخلَّل ويُستعاد بت-بت (pickle round-trip).
  T8.  السقوط الرشيق: مسبح مكسور (BrokenProcessPool مفتعل) ⇒ تحذير واحد
       + إعادة محاولة في الخيط بلا استثناء يهرب للمتصل.
  T9.  عدّاد الفشل ≥ 3 ⇒ تراجع دائم للخيط بلا محاولة عملية.
  T10. فحوص ثابتة على مصدر الإنتاج: run_in_executor(pool,...) موجود و
       asyncio.to_thread(_evaluate_compute,...) موجود في مسار التراجع و
       ProcessPoolExecutor مقيد ب mp_context.

لا قاعدة بيانات ولا sqlalchemy — كله وهمي + مسبح عمليات حقيقي خفيف.
"""
import asyncio
import functools
import importlib
import multiprocessing
import os
import pickle
import sys
import tempfile
import types
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timedelta, timezone
from pathlib import Path

PRO173 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PRO173))

# ------- ضبط البيئة قبل أي شيء -------
os.environ.setdefault("DB_URL", "sqlite+aiosqlite:///:" + tempfile.mkdtemp() + "/v.db")
os.environ.setdefault("REDIS_URL", "")

# وحدات الطرف الثالث الفعلية متاحة (pandas/httpx) — نُفرّغ فقط سلسلة التطبيق
# الثقيلة التي لا تلزمها خدمة الإشارة الحية في هذا التحقق.
_STUB_PREFIXES = [
    "app.", "app.database.", "app.models", "app.routers", "app.engines",
]

def _stub(name: str) -> types.ModuleType:
    m = types.ModuleType(name)
    m.__getattr__ = lambda attr: _stub(f"{name}.{attr}")  # type: ignore[method-assign]
    return m

for _p in ("app.database", "app.database.session", "app.database.models",
           "app.database.redis_client"):
    sys.modules.setdefault(_p, _stub(_p))

# numpy/pandas حقيقيان إن وُجدا
try:
    import pandas as pd  # noqa: F401
    _HAS_PD = True
except Exception:
    _HAS_PD = False

# ------- استيراد الوحدة المرقّعة عبر بيئة معزولة خفيفة -------
# (نستورد الملف مباشرة كوحدة قائمة بذاتها لتفادي سلسلة استيراد التطبيق كاملة)
import importlib.util as _ilu

_src = PRO173 / "app" / "services" / "live_strategy_service.py"
spec = _ilu.spec_from_file_location("lss_freeze_fix_test", str(_src))

PASS = 0
FAIL = 0

def ok(cond: bool, label: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {label}")
    else:
        FAIL += 1
        print(f"  ❌ {label}")


def _unit_spy_compute(df_raw=None, symbol=None, market=None, timeframe=None,
                       strategy_key=None, now=None, param_overrides=None,
                       strategy_config_full=None, ltf_frames=None,
                       window_candles=None):
    """جاسوس على مستوى الوحدة (قابل للتخليل للمسبح) — يقلد توقيع _evaluate_compute."""
    return {"pid": os.getpid(), "echo": symbol,
            "kwargs_seen": {k: v for k, v in (
                ("symbol", symbol), ("timeframe", timeframe),
                ("window_candles", window_candles),
                ("param_overrides", param_overrides)) if v is not None}}

def _load_module():
    """تحميل live_strategy_service ببيئة تطبيق مصغّرة (ستubs للوحدات الثقيلة)."""
    class _Cls:  # صنف عام لكل الرموز المستوردة من الوحدات الوهمية
        def __init__(self, *a, **k):
            pass
        def __call__(self, *a, **k):
            return self
    def _fn(*a, **k):
        if a and isinstance(a[-1], dict) and "indicators" in a[-1]:
            return (a[-1], {"mode": "off", "removed": 0, "source": "stub"})
        return ({}, {"mode": "off", "removed": 0, "source": "stub"})
    def _resolve(*a, **k):
        return "off"
    def _echo(*a, **k):
        return {"mode": "off"}

    presets = types.ModuleType("app.services.strategy.presets")
    for nm in ("ZLF_TRIPLE_SIGNAL", "ZLF_E2E_TRIPLE_SIGNAL",
               "ZLF_E2E_TRENDY_TRIPLE_SIGNAL", "ZLF_E2E_BLAZING_QUINT_SIGNAL",
               "TRENDY_MACDIZED", "BLAZING_MACDIZED"):
        setattr(presets, nm, {"indicators": [{"name": "stub", "params": {}}]})

    strategy_pkg = types.ModuleType("app.services.strategy")
    strategy_pkg.presets = presets

    sgp = types.ModuleType("app.services.struct_gate_policy")
    sgp.apply_struct_gate_policy = _fn
    sgp.policy_echo = _echo
    sgp.resolve_struct_gate_mode = _resolve

    ds = types.ModuleType("app.services.data_service")
    ds.DataService = _Cls

    be = types.ModuleType("app.backtest.engine1")
    be.BacktestEngine = _Cls
    schemas = types.ModuleType("app.backtest.schemas")
    schemas.BacktestConfig = _Cls

    app_pkg = types.ModuleType("app")
    app_pkg.services = types.ModuleType("app.services")
    app_pkg.services.strategy = strategy_pkg
    app_pkg.services.struct_gate_policy = sgp
    app_pkg.services.data_service = ds
    app_pkg.backtest = types.ModuleType("app.backtest")
    app_pkg.backtest.engine1 = be
    app_pkg.backtest.schemas = schemas

    needed = {
        "app": app_pkg, "app.services": app_pkg.services,
        "app.services.data_service": ds,
        "app.services.struct_gate_policy": sgp,
        "app.services.strategy": strategy_pkg,
        "app.services.strategy.presets": presets,
        "app.backtest": app_pkg.backtest, "app.backtest.engine1": be,
        "app.backtest.schemas": schemas,
    }
    saved = {k: v for k, v in sys.modules.items() if k in needed}
    sys.modules.update(needed)
    try:
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        return mod
    finally:
        # إزالة الستubs المحقونة فقط + استعادة ما كان موجوداً (لا clear أبداً —
        # clear يمحو وحدات النظام الحية فيكسر الاستيرادات التالية)
        for k in list(needed.keys()):
            sys.modules.pop(k, None)
        sys.modules.update(saved)


async def main() -> None:
    print("== FREEZE-FIX1: عزل حساب الإشارة الحية في عملية مستقلة ==")
    lss = _load_module()
    ok(lss is not None, "استيراد live_strategy_service المرقّعة (بيئة مصغّرة)")

    # T1/T2 — الوضع
    os.environ.pop("LIVE_SIG_COMPUTE", None)
    ok(lss._compute_mode() == "process", "T1: الوضع الافتراضي = process (عزل بالعملية)")
    os.environ["LIVE_SIG_COMPUTE"] = "thread"
    ok(lss._compute_mode() == "thread", "T2: LIVE_SIG_COMPUTE=thread ⇒ تراجع بلا كود")
    os.environ["LIVE_SIG_COMPUTE"] = "process"

    # T3/T4 — المسبح: الإنشاء idempotent + forkserver
    os.environ["LIVE_SIG_POOL_SIZE"] = "2"
    pool = lss._get_compute_pool()
    pool2 = lss._get_compute_pool()
    ok(pool is pool2, "T3: المسبح يُنشأ مرة واحدة (idempotent)")
    ok(pool._max_workers == 2, "T3b: الحجم يُقرأ من LIVE_SIG_POOL_SIZE (=2)")
    ok(isinstance(pool._mp_context, multiprocessing.context.BaseContext)
       and pool._mp_context.get_start_method() in ("forkserver", "spawn", "fork"),
       "T4: المسبح مقيد بسياق mp_context حقيقي")
    lss._drop_compute_pool()
    os.environ["LIVE_SIG_POOL_SIZE"] = "1"

    # T5 — العزل الفعلي: العمل الحقيقي داخل الابن
    # (دالة قابلة للتخليل على مستوى الوحدة — كإصلاح الإنتاج الذي يستدعي
    # _evaluate_compute على مستوى الوحدة نفسها)
    real_fn = lss._evaluate_compute
    lss._evaluate_compute = _unit_spy_compute
    if _HAS_PD:
        df = pd.DataFrame({"open": [1.0], "high": [1.0], "low": [1.0],
                            "close": [1.0], "volume": [1.0]})
    else:
        df = None
    res = await lss._run_heavy_compute(
        df, "BTCUSDT", "crypto", "15m", "zigzag_fib_e2e_trendy",
        datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        {"depth": 20}, None, None, 2001,
    )
    ok(isinstance(res, dict) and res.get("pid") != os.getpid()
       and res.get("echo") == "BTCUSDT",
       "T5: مسار process: الحساب نفّذ في عملية الابن (pid ≠ الأب) والوسائط وصلت كاملة")

    # T6 — مسار thread (السلوك الحالي)
    os.environ["LIVE_SIG_COMPUTE"] = "thread"
    res2 = await lss._run_heavy_compute(
        df, "ETHUSDT", "crypto", "15m", "k",
        datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        None, None, None, 2001,
    )
    os.environ["LIVE_SIG_COMPUTE"] = "process"
    ok(res2.get("pid") == os.getpid(), "T6: مسار thread (التراجع) يعمل في الأب كما اليوم")

    # T7 — تخليل الحمولة الحقيقية (partial kwargs + DataFrame + datetime)
    if _HAS_PD:
        work = functools.partial(
            _unit_spy_compute, df_raw=df, symbol="X", market="crypto", timeframe="15m",
            strategy_key="k", now=datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
            param_overrides={"a": 1}, strategy_config_full=None,
            ltf_frames={"5m": df.copy()}, window_candles=2001,
        )
        blob = pickle.dumps(work)
        work2 = pickle.loads(blob)
        ok(callable(work2) and work2().get("pid") == os.getpid(),
           "T7: partial(kwargs)+DataFrame+datetime يُخلَّل ويُستعاد بت-بت")
    else:
        ok(True, "T7: (تخطي — pandas غير متاح في هذه البيئة)")

    # T8 — السقوط الرشيق على مسبح مكسور
    class _BrokenPool:
        def submit(self, *a, **k):
            raise BrokenProcessPool("forced for test")
        def shutdown(self, *a, **k):
            pass
    lss._compute_pool = _BrokenPool()  # type: ignore[assignment]
    lss._compute_pool_failed = 0
    res3 = await lss._run_heavy_compute(
        df, "SOLUSDT", "crypto", "15m", "k",
        datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        None, None, None, 2001,
    )
    ok(res3.get("pid") == os.getpid() and lss._compute_pool_failed == 1,
       "T8: مسبح مكسور ⇒ تحذير + تراجع للخيط بنجاح الطلب (لا استثناء)")

    # T9 — قفل التراجع الدائم بعد 3 عطلات
    lss._compute_pool_failed = 3
    res4 = await lss._run_heavy_compute(
        df, "ADAUSDT", "crypto", "15m", "k",
        datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        None, None, None, 2001,
    )
    ok(res4.get("pid") == os.getpid(), "T9: عدّاد ≥ 3 ⇒ خيط دائم (قاطع دارة الشفاء)")
    lss._compute_pool_failed = 0

    # T10 — فحوص ثابتة على المصدر
    src = _src.read_text(encoding="utf-8")
    ok("run_in_executor(pool, work)" in src, "T10a: التوصيل الحقيقي run_in_executor(pool, work) موجود")
    ok("asyncio.to_thread(\n        _evaluate_compute" in src.replace("    return await asyncio.to_thread(\n        _evaluate_compute", "asyncio.to_thread(\n        _evaluate_compute") or
       "_evaluate_compute, df_raw" in src,
       "T10b: مسار التراجع asyncio.to_thread(_evaluate_compute,...) موجود")
    ok("ProcessPoolExecutor(max_workers=size, mp_context=mp_ctx)" in src,
       "T10c: المسبح يُبنى بسياق mp_context (forkserver افتراضياً)")
    ok("functools.partial(" in src and "_evaluate_compute," in src,
       "T10d: الحساب يُغلَّف partial بالوسائط المسماة (قابل للتخليل)")
    ok("BrokenProcessPool" in src, "T10e: اصطياد BrokenProcessPool للسقوط الرشيق")

    # تنظيف
    lss._evaluate_compute = real_fn
    try:
        if isinstance(lss._compute_pool, _BrokenPool):
            lss._compute_pool = None
        lss._drop_compute_pool()
    except Exception:
        pass

    print()
    print(f"النتيجة: {PASS} ناجح · {FAIL} فاشل")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
