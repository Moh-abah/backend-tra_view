# -*- coding: utf-8 -*-
"""✅ MEM-SAFE2 — التحقق: بوابة الطابور حرة-الخلية + سقف الشموع (كل الوحدات مُفرَّغة).

نفس نمط verify_watchdog_thread.py: بيئة وهمية دقيقة (وحدات مُفرَّغة في
sys.modules قبل أي استيراد) ثم نثبت على الكود الحقيقي المُرقَّع:

  T1.  _estimate_candles على payload حقيقي 1m → > 100000 شمعة (+ نطاق
       متعدد السنوات).
  T2.  الغموض ⇒ None (فشل مفتوح) + مفاتيح start/startDate الاحتياطية.
  T3.  سقف الشموع البصرية: 30 شمعة، سقف 20 ⇒ تبقى آخر 20.
  T4.  البوابة مشغولة: استطلاع يرى مهمة أقدم PROGRESS (نبضها حي) ⇒ رسالة
       الطابور العربية + استدعاء الحاصد (شفاء الأشباح) + self.retry(countdown)
       يرفع Retry ويُمرَّر حراً — لا نوم داخل العامل إطلاقاً.
  T4b. الطابور انصرف بعد جولات: استطلاع None + retries>0 ⇒ رسالة
       «انتهى الطابور» وعودة طبيعية (لا Retry).
  T5.  خفيفة (< العتبة) ⇒ عودة فورية بلا استعلام.
  T5b. تقدير None ⇒ عودة فورية بلا استعلام.
  T6.  تجاوز مهلة الانتظار (retries×tick ≥ max_wait) ⇒ فشل مفتوح: متابعة
       بلا انتظار ولا استعلام.
  T6c. حداثة الطابور: _queue_cutoff يعيد تاريخاً ساذجاً ≈ الآن − النافذة،
       ويحترم BT_QUEUE_STALE_SKIP.
  T7.  استيراد app/tasks/backtest_tasks.py المُرقَّع لا ينهار بكل الستubs.
  T8.  فحوص ثابتة على مصدر الإنتاج: التوصيلات + max_retries=None +
       فلتر الحداثة + شفاء الأشباح + سقف الشموع + حدود celery.

لا قاعدة بيانات ولا sqlalchemy ولا celery حقيقي — كله وهمي.
"""
import asyncio
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

PRO173 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PRO173))

# ------- ضبط البيئة قبل أي شيء -------
os.environ["BT_HEAVY_CANDLES"] = "100000"
os.environ["BT_QUEUE_WAIT_MAX"] = "21600"
os.environ["BT_QUEUE_TICK"] = "90"
os.environ.pop("BT_MAX_VISUAL_CANDLES", None)
os.environ.pop("BT_QUEUE_STALE_SKIP", None)

PASS_LOG = []
FAILURES = []


def check(name, cond, detail=""):
    line = ("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail else "")
    print(line)
    PASS_LOG.append((bool(cond), line))
    if not cond:
        FAILURES.append(line)
    return bool(cond)


# ==========================================================================
# [1] وحدات مُفرَّغة — قبل استيراد الملف الحقيقي المُرقَّع
# ==========================================================================
class _FakeQuery:
    """query وهمي قابل للتسلسل: select(...).where(...).order_by(...).limit(1)."""

    def where(self, *a):
        return self

    def order_by(self, *a):
        return self

    def limit(self, *a):
        return self


sqla_stub = types.ModuleType("sqlalchemy")
sqla_stub.select = lambda col: _FakeQuery()
sys.modules["sqlalchemy"] = sqla_stub


class _FakeCeleryApp:
    """celery_app وهمي: .task ديكوريدِنْتِتي — يكفي لتعريف المهمتين."""

    def task(self, bind=True, **kw):
        def deco(fn):
            return fn
        return deco


# ✅ celery + celery.exceptions وهميان: Retry هو ما ترفعه self.retry()
celery_stub = types.ModuleType("celery")
celery_exc = types.ModuleType("celery.exceptions")


class _StubRetry(Exception):
    """نفس عقد celery.exceptions.Retry: يرفعها self.retry(throw=True)."""


celery_exc.Retry = _StubRetry
celery_stub.exceptions = celery_exc
sys.modules["celery"] = celery_stub
sys.modules["celery.exceptions"] = celery_exc

app_celery = types.ModuleType("app.celery_app")
app_celery.celery_app = _FakeCeleryApp()
sys.modules["app.celery_app"] = app_celery

app_database = types.ModuleType("app.database")
app_database.async_session_maker = "SHARED_MAKER"
sys.modules["app.database"] = app_database

# app.database.session: build_isolated_session_maker وهمي (يُختبر عبر حقن
# bt_tasks._QUEUE_SM مباشرة — الأسهل تحكماً).
app_db_session = types.ModuleType("app.database.session")
app_db_session.build_isolated_session_maker = lambda: None
sys.modules["app.database.session"] = app_db_session

app_engine1 = types.ModuleType("app.backtest.engine1")
app_engine1.BacktestEngine = object
sys.modules["app.backtest.engine1"] = app_engine1

app_data_service = types.ModuleType("app.services.data_service")
app_data_service.DataService = object
sys.modules["app.services.data_service"] = app_data_service

app_bt_schemas = types.ModuleType("app.backtest.schemas")
app_bt_schemas.BacktestConfig = object
sys.modules["app.backtest.schemas"] = app_bt_schemas

app_bt_run = types.ModuleType("app.models.backtest_run")
app_bt_run.BacktestRun = object
sys.modules["app.models.backtest_run"] = app_bt_run


class _FakeCol:
    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return ("eq", self.name, other)

    def __lt__(self, other):
        return ("lt", self.name, other)

    def __ge__(self, other):
        return ("ge", self.name, other)

    def desc(self):
        return self


class BacktestTaskStub:
    id = _FakeCol("id")
    state = _FakeCol("state")
    updated_at = _FakeCol("updated_at")


app_bt_model = types.ModuleType("app.models.backtest_task")
app_bt_model.BacktestTask = BacktestTaskStub
sys.modules["app.models.backtest_task"] = app_bt_model

# ✅ task_registry وهمي: يسجّل كل update وكل نداء حاصد — للفحص الدقيق
REG_UPDATES = []
REAP_CALLS = []


class _FakeTaskRegistry:
    async def update(self, task_id, progress=None, phase=None, message=None, **kw):
        REG_UPDATES.append(
            {"task_id": task_id, "progress": progress, "phase": phase, "message": message}
        )


async def _fake_reap_stale(session_maker):
    REAP_CALLS.append(session_maker)
    return 0


app_tr = types.ModuleType("app.services.task_registry")
app_tr.TaskRegistry = _FakeTaskRegistry
app_tr._reap_stale = _fake_reap_stale
sys.modules["app.services.task_registry"] = app_tr


# ==========================================================================
# [2] استيراد المودول الحقيقي المُرقَّع (اختبار T7 داخلًا)
# ==========================================================================
try:
    from app.tasks import backtest_tasks as bt_tasks  # noqa: E402
    IMPORT_OK = True
    IMPORT_ERR = ""
except Exception as exc:  # pragma: no cover
    bt_tasks = None
    IMPORT_OK = False
    IMPORT_ERR = f"{type(exc).__name__}: {exc}"

check("T7: استيراد app/tasks/backtest_tasks.py الحقيقي لا ينهار", IMPORT_OK, IMPORT_ERR)


# ==========================================================================
# [3] عتاد المحاكاة: جلسة وهمية + self وهمي (request.retries + retry)
# ==========================================================================
class FakeExecResult:
    def __init__(self, v):
        self._v = v

    def scalar_one_or_none(self):
        return self._v


class FakeSession:
    def __init__(self, polls):
        self.polls = polls  # قائمة مشتركة تُستهلك عبر الجلسات

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, stmt):
        v = self.polls.pop(0) if self.polls else None
        return FakeExecResult(v)

    async def commit(self):
        return None


class _FakeRequest:
    def __init__(self, retries):
        self.retries = retries


class FakeSelf:
    """self وهمي بعقد Celery الحقيقي: request.retries + retry(countdown)
    يرفع Retry (throw=True الافتراضي)."""

    def __init__(self, retries=0):
        self.request = _FakeRequest(retries)
        self.retry_calls = []

    def retry(self, countdown=None, **kw):
        self.retry_calls.append(countdown)
        raise _StubRetry(f"requeue countdown={countdown}")


def _inject_maker(polls_or_raise):
    """حقن مصنع جلسات الطابور (الذاكرة المخبأة _QUEUE_SM) مباشرة."""
    if isinstance(polls_or_raise, list):
        bt_tasks._QUEUE_SM = lambda: FakeSession(list(polls_or_raise))
    else:
        bt_tasks._QUEUE_SM = polls_or_raise  # callable يرفع عند النداء


# ==========================================================================
# [4] إيجاد payload حقيقي (pro173/payloads أولاً، وإلا فك الضغط من الحزمة)
# ==========================================================================
def _load_real_1m_payload():
    best = (0, None, None)
    for p in sorted((PRO173 / "payloads").rglob("*.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        if not isinstance(d, dict) or str(d.get("timeframe", "")).lower() != "1m":
            continue
        sd, ed = d.get("start_date"), d.get("end_date")
        if not sd or not ed:
            continue
        try:
            s = datetime.fromisoformat(str(sd).replace("Z", "+00:00"))
            e = datetime.fromisoformat(str(ed).replace("Z", "+00:00"))
        except Exception:
            continue
        span = (e - s).total_seconds()
        if span > best[0]:
            best = (span, p, d)
    if best[1] is not None:
        return best[1].name, best[2]
    zip_path = Path("/home/z/my-project/public/TRF-CONFLUENCE1-PACKAGE.zip")
    if zip_path.exists():
        import zipfile
        with zipfile.ZipFile(zip_path) as z:
            for n in z.namelist():
                if n.endswith(".json") and "payload" in n:
                    tmp = tempfile.NamedTemporaryFile(
                        suffix=".json", delete=False, mode="w")
                    tmp.write(z.read(n).decode("utf-8"))
                    tmp.close()
                    return Path(n).name, json.loads(Path(tmp.name).read_text())
    return None, None


CFG_HEAVY = {
    "_r45_task_id": 10002412,
    "timeframe": "1m",
    "start_date": "2021-07-01T00:00:00Z",
    "end_date": "2022-11-15T00:00:00Z",  # ≈ 722,880 شمعة
}


def _gate_call(self, cfg):
    """استدعاء البوابة والقبض على ما ترفعه (Retry) أو لا (عودة طبيعية)."""
    try:
        bt_tasks._queue_gate(self, cfg)
        return ("returned", None)
    except _StubRetry as r:
        return ("retry", r)
    except Exception as e:  # noqa: BLE001
        return ("other", e)


def main():
    if bt_tasks is None:
        print("❌ لا يمكن المتابعة: الاستيراد فاشل")
        return 1

    est = bt_tasks._estimate_candles

    # ---- T1: payload حقيقي 1m → تقدير معقول > 100000 ----
    name, payload = _load_real_1m_payload()
    check("T1a: وُجد payload حقيقي 1m (payloads/ أو unzip)", name is not None, str(name))
    est_1m = est(payload) if payload else None
    check(
        "T1b: تقدير 1m الحقيقي > 100000 شمعة",
        isinstance(est_1m, int) and est_1m > 100000,
        f"{name}: ⇒ {est_1m:,} شمعة" if isinstance(est_1m, int) else str(est_1m),
    )
    fh = PRO173 / "payloads" / "zlf_almighty_quantum_ema_full_history.json"
    if fh.exists():
        d_fh = json.loads(fh.read_text())
        est_fh = est(d_fh)
        check(
            "T1c: نطاق متعدد السنوات (2020→2026) ⇒ تقدير ثقيل > 100000",
            isinstance(est_fh, int) and est_fh > 100000,
            f"tf={d_fh.get('timeframe')} ⇒ {est_fh:,}",
        )

    # ---- T2: غموض ⇒ None + مفاتيح الاحتياط ----
    check("T2a: قاموس بلا تواريخ ⇒ None", est({"timeframe": "1m"}) is None)
    check(
        "T2b: فريم غامض ⇒ None",
        est({"timeframe": "قدرة-الله", "start_date": "2026-01-01T00:00:00Z",
              "end_date": "2026-01-02T00:00:00Z"}) is None,
    )
    check(
        "T2c: تواريخ معكوسة ⇒ None",
        est({"timeframe": "1m", "start_date": "2026-02-01T00:00:00Z",
              "end_date": "2026-01-01T00:00:00Z"}) is None,
    )
    check(
        "T2d: مفتاحا start/endDate الاحتياطيان يعملان",
        est({"timeframe": "1m", "startDate": "2026-01-01T00:00:00Z",
              "endDate": "2026-01-02T00:00:00Z"}) == 1440,
    )
    check(
        "T2e: أسماء الإنتاج الحقيقية start_date/end_date هي أول السلسلة",
        isinstance(payload, dict) and "start_date" in payload and "end_date" in payload,
    )

    # ---- T3: سقف الشموع البصرية (نفس تعبير الإنتاج حرفياً) ----
    os.environ["BT_MAX_VISUAL_CANDLES"] = "20"

    class FakeResult:
        visual_candles = list(range(30))

    result = FakeResult()
    try:
        _cap_n = int(os.environ.get("BT_MAX_VISUAL_CANDLES", 20000) or 20000)
        if _cap_n > 0 and len(result.visual_candles) > _cap_n:
            _dropped_n = len(result.visual_candles) - _cap_n
            del result.visual_candles[:_dropped_n]
    finally:
        os.environ.pop("BT_MAX_VISUAL_CANDLES", None)
    check(
        "T3: سقف 20 على قائمة 30 ⇒ تبقى آخر 20 بالضبط (10..29)",
        result.visual_candles == list(range(10, 30)) and len(result.visual_candles) == 20,
        f"len={len(result.visual_candles)}",
    )

    # ---- T4: بوابة مشغولة: استطلاع يرى الأقدم ⇒ رسالة + حاصد + Retry حرة ----
    REG_UPDATES.clear()
    REAP_CALLS.clear()
    _inject_maker([10002410])  # استطلاع واحد: مهمة أقدم PROGRESS (نبضها حي)
    self4 = FakeSelf(retries=0)
    kind4, _ = _gate_call(self4, CFG_HEAVY)
    q_msg = REG_UPDATES[0]["message"] if REG_UPDATES else ""
    ok4 = (
        kind4 == "retry"
        and self4.retry_calls == [90.0]
        and len(REG_UPDATES) == 1
        and REG_UPDATES[0]["phase"] == "queued"
        and "في الطابور خلف العملية #10002410" in q_msg
        and "إعادة جدولة حية كل 90 ثانية" in q_msg
        and "لا حجز عامل" in q_msg
        and "جولة 1" in q_msg
        and len(REAP_CALLS) == 1  # شفاء الأشباح كل جولة
    )
    # الرسالة تحمل تقدير الشموع (أي رقم بالفواصل) — تقدير CFG تقريبي
    ok4 = ok4 and any(ch.isdigit() for ch in q_msg)
    check(
        "T4: مشغولة ⇒ رسالة طابور + نداء الحاصد + Retry تمر حرة (لا نوم/لا حجز)",
        ok4,
        f"kind={kind4} retries={self4.retry_calls} updates={len(REG_UPDATES)} reap={len(REAP_CALLS)}",
    )

    # ---- T4b: الطابور انصرف بعد جولات: استطلاع None + retries>0 ⇒ رسالة انتهاء ----
    REG_UPDATES.clear()
    REAP_CALLS.clear()
    _inject_maker([None])  # الاستطلاع: لا مهمة أقدم حية
    self4b = FakeSelf(retries=3)
    kind4b, _ = _gate_call(self4b, CFG_HEAVY)
    ok4b = (
        kind4b == "returned"
        and self4b.retry_calls == []
        and len(REG_UPDATES) == 1
        and REG_UPDATES[0]["message"] == "انتهى الطابور — بدء التنفيذ الفعلي"
    )
    check(
        "T4b: انصراف الطابور ⇒ رسالة «انتهى الطابور» وعودة طبيعية (لا Retry)",
        ok4b,
        f"kind={kind4b} updates={len(REG_UPDATES)}",
    )

    # ---- T5: خفيفة ⇒ فورية بلا استعلام ----
    def _must_not_call():
        raise AssertionError("يجب ألا يُفتح أي استعلام لمهمة خفيفة")

    _inject_maker(_must_not_call)
    self5 = FakeSelf()
    kind5, _ = _gate_call(self5, {
        "_r45_task_id": 10002412,
        "timeframe": "1m",
        "start_date": "2026-01-01T00:00:00Z",
        "end_date": "2026-01-03T00:00:00Z",  # 2880 شمعة فقط
    })
    check(
        "T5: تقدير أقل من العتبة ⇒ عودة فورية بلا استعلام ولا Retry",
        kind5 == "returned" and self5.retry_calls == [],
        f"kind={kind5}",
    )

    # ---- T5b: تقدير None ⇒ عودة فورية ----
    _inject_maker(_must_not_call)
    self5b = FakeSelf()
    kind5b, _ = _gate_call(self5b, {"_r45_task_id": 10002412, "timeframe": "غامض"})
    check(
        "T5b: تقدير None ⇒ عودة فورية بلا استعلام",
        kind5b == "returned" and self5b.retry_calls == [],
        f"kind={kind5b}",
    )

    # ---- T6: تجاوز المهلة ⇒ فشل مفتوح (لا انتظار أبدي) ----
    _inject_maker(_must_not_call)
    self6 = FakeSelf(retries=300)  # 300×90=27000s ≥ 21600s
    kind6, _ = _gate_call(self6, CFG_HEAVY)
    check(
        "T6: تجاوز مهلة الطابور (300 جولة) ⇒ متابعة بلا انتظار",
        kind6 == "returned" and self6.retry_calls == [],
        f"kind={kind6}",
    )

    # ---- T6c: حداثة الطابور (فلتر الأشباح) ----
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    c_default = bt_tasks._queue_cutoff()
    os.environ["BT_QUEUE_STALE_SKIP"] = "300"
    c_short = bt_tasks._queue_cutoff()
    os.environ.pop("BT_QUEUE_STALE_SKIP", None)
    ok6c = (
        c_default.tzinfo is None
        and abs((now_naive - c_default).total_seconds() - 1800) < 10
        and abs((now_naive - c_short).total_seconds() - 300) < 10
    )
    check(
        "T6c: _queue_cutoff ساذج UTC ≈ الآن − النافذة (1800 / 300 عبر env)",
        ok6c,
        f"default=±{abs((now_naive - c_default).total_seconds() - 1800):.1f}s short=±{abs((now_naive - c_short).total_seconds() - 300):.1f}s",
    )

    # ---- T8: فحوص ثابتة على مصدر الإنتاج ----
    src_tasks = (PRO173 / "app" / "tasks" / "backtest_tasks.py").read_text()
    src_celery = (PRO173 / "app" / "celery_app.py").read_text()
    check(
        "T8a: celery_app: الحدود من البيئة BT_TASK_*_TIME_LIMIT",
        "BT_TASK_SOFT_TIME_LIMIT" in src_celery and "BT_TASK_TIME_LIMIT" in src_celery
        and "task_soft_time_limit=int(os.getenv" in src_celery,
    )
    check(
        "T8b: بوابة الطابور موصولة في غلافي المهمتين (لا _wait_heavy_queue قديم)",
        src_tasks.count("_queue_gate(self, config_dict)") == 2
        and "_wait_heavy_queue" not in src_tasks,
        f"gate×{src_tasks.count('_queue_gate(self, config_dict)')}",
    )
    check(
        "T8c: max_retries=None على المهمتين (إعادة جدولة غير محدودة — المهلة تحدّها البوابة)",
        src_tasks.count("max_retries=None") == 2,
        f"×{src_tasks.count('max_retries=None')}",
    )
    check(
        "T8d: فلتر الحداثة في الاستطلاع — الأشباح لا تحجب الطابور",
        "BacktestTask.updated_at >= _queue_cutoff()" in src_tasks,
    )
    check(
        "T8e: شفاء الأشباح دوري — _reap_stale داخل _queue_mark",
        "from app.services.task_registry import _reap_stale" in src_tasks,
    )
    check(
        "T8f: سقف الشموع البصرية BT_MAX_VISUAL_CANDLES قبل _vc",
        "BT_MAX_VISUAL_CANDLES" in src_tasks
        and "del result.visual_candles[:_dropped_n]" in src_tasks,
    )
    check(
        "T8g: مسار استيراد BacktestTask يطابق task_registry.py حرفياً",
        "from app.models.backtest_task import BacktestTask" in src_tasks,
    )

    verdict = {
        "tests_total": len(PASS_LOG),
        "passed": sum(1 for ok, _ in PASS_LOG if ok),
        "failed": len(FAILURES),
        "failures": FAILURES,
        "payload_file": name,
        "estimate_1m": est_1m,
        "PASS": not FAILURES,
    }
    print("=" * 70)
    print(json.dumps(verdict, ensure_ascii=False, indent=1))
    out = Path("/home/z/my-project/backend-new/results/verify_mem_safe.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(verdict, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if verdict["PASS"] else 1


if __name__ == "__main__":
    sys.exit(main())
