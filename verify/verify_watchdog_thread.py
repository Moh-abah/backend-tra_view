"""HEARTBEAT-WATCHDOG1 — التحقق ب: mechanics خيط النبض (sqlalchemy مُفرَّغ).

يبني بيئة وهمية دقيقة (قاعدة-ذاكرة + سجلات + reaper مطابق لمنطق الإنتاج
_reap_stale: PROGRESS وupdated_at أقدم من REAP_SECONDS ⇦ FAILURE) ثم يثبت:

  1. النبض يحيي صف المهمة كل فترة (updated_at يتجدد رغم أن الخيط الرئيسي
     مشغول بحلقة CPU صرفة بلا event loop إطلاقاً — استقلال GIL كامل).
  2. حاصد الإنتاج يقتل مهمة بلا نبض (9002 — reproduces بلاغات BNB) بينما
     مهمة الـ watchdog (9001) تبقى PROGRESS حية.
  3. holder يُنشر: progress/رسالة المحاكاة تصل للصف.
  4. لا «إحياء»: بعد SUCCESS + stop() لا تُكتب أي نبضة فوق الحالة النهائية.
"""
import asyncio
import os
import sys
import threading
import time
import types
from datetime import datetime, timedelta, timezone

# ------- بيئة الضبط قبل أي استيراد -------
os.environ["TASK_REGISTRY_REAP_SECONDS"] = "40"
os.environ["BT_HEARTBEAT_SECONDS"] = "10"

NOW_LOCK = threading.Lock()
_simulated_now = datetime.now(timezone.utc).replace(tzinfo=None)


def fake_now():
    with NOW_LOCK:
        return _simulated_now


# ---- قاعدة الذاكرة ----
FAKE_DB = {
    9001: {"state": "PROGRESS", "progress": 8.0, "message": "fetch",
           "updated_at": fake_now(), "writes": 0},
    9002: {"state": "PROGRESS", "progress": 8.0, "message": "fetch",
           "updated_at": None, "writes": 0},  # سيتجمد قديماً (مهمة بلا نبض)
}


def _utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---- أعمدة/تعبيرات sqlalchemy وهمية ----
class FakeCol:
    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return ("eq", self.name, other)


class FakeUpdate:
    def __init__(self, entity, values=None):
        self.entity = entity
        self.vals = dict(values or {})
        self.conds = []

    def where(self, *conds):
        self.conds = list(conds)
        return self

    def values(self, new_values):
        self.vals.update(new_values)
        return self


class FakeSelect:
    def __init__(self, col):
        self.col = col
        self.conds = []

    def where(self, *conds):
        self.conds = list(conds)
        return self


class FakeResult:
    def __init__(self, value):
        self._v = value

    def scalar_one_or_none(self):
        return self._v


def _match(row_id, conds):
    row_id = int(row_id)
    for kind, name, val in conds:
        if name == "id" and row_id != int(val):
            return False
        if name == "state" and FAKE_DB[row_id]["state"] != val:
            return False
    return True


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, stmt):
        if isinstance(stmt, FakeUpdate):
            n = 0
            for tid, row in FAKE_DB.items():
                if _match(tid, stmt.conds) and row["state"] == "PROGRESS":
                    for k, v in stmt.vals.items():
                        if k == "updated_at":
                            row["updated_at"] = _utcnow_naive()
                        elif k == "progress":
                            row["progress"] = v
                        elif k == "message":
                            row["message"] = v
                    row["writes"] += 1
                    n += 1
            return n
        if isinstance(stmt, FakeSelect):
            target = stmt.col.name
            val = None
            for tid, row in FAKE_DB.items():
                if _match(tid, stmt.conds):
                    val = row.get(target)
                    break
            return FakeResult(val)
        raise AssertionError(f"unknown stmt {stmt!r}")

    async def commit(self):
        return None


class FakeEngine:
    async def dispose(self):
        return None


def _fake_update(entity, values=None):
    return FakeUpdate(entity, values or {})


# ---- تثبيت الوحدات الوهمية قبل استيراد task_registry ----
sqla = types.ModuleType("sqlalchemy")
sqla.func = object()
sqla.select = FakeSelect
sqla.text = lambda s: s


def _update_arg(entity, values=None, **kw):
    return FakeUpdate(entity, values or {})


sqla.update = _update_arg
sys.modules["sqlalchemy"] = sqla

app_cfg = types.ModuleType("app.config")


class _S:
    TASK_ID_START = 10000001
    TASK_ID_MAX = 99999999
    TASK_REGISTRY_REAP_SECONDS = 40


app_cfg.settings = _S()
sys.modules["app.config"] = app_cfg

app_db = types.ModuleType("app.database")
sys.modules["app.database"] = app_db
app_sess = types.ModuleType("app.database.session")
app_sess.AsyncSessionLocal = None


def build_isolated_session_maker():
    return (lambda: FakeSession(), FakeEngine())


app_sess.build_isolated_session_maker = build_isolated_session_maker
app_sess.with_lock_retry = lambda fn, **kw: fn()
sys.modules["app.database.session"] = app_sess

app_models_pkg = types.ModuleType("app.models")
sys.modules["app.models"] = app_models_pkg
app_bt = types.ModuleType("app.models.backtest_task")


class BacktestTask:  # الأعمدة كأوصاف وهمية
    id = FakeCol("id")
    state = FakeCol("state")
    progress = FakeCol("progress")
    message = FakeCol("message")
    updated_at = FakeCol("updated_at")


app_bt.BacktestTask = BacktestTask
app_bt.TaskIdCounter = type("TaskIdCounter", (), {})
sys.modules["app.models.backtest_task"] = app_bt

from app.services.task_registry import (  # noqa: E402
    HeartbeatWatchdog,
    REAP_SECONDS,
    heartbeat_interval_seconds,
)

# المهمة الميتة 9002: آخر تحديث قبل 60 ثانية (أقدم من نافذة الحصاد 40s)
FAKE_DB[9002]["updated_at"] = _utcnow_naive() - timedelta(seconds=60)


def reap_like_production():
    """حاصد الإنتاج (نفس منطق _reap_stale: PROGRESS + قِدَم > REAP_SECONDS)."""
    reaped = []
    cutoff = _utcnow_naive() - timedelta(seconds=REAP_SECONDS)
    for tid, row in FAKE_DB.items():
        if row["state"] == "PROGRESS" and row["updated_at"] < cutoff:
            row["state"] = "FAILURE"
            row["message"] = "reaped"
            reaped.append(tid)
    return reaped


def busy_cpu(seconds: float):
    """حلقة CPU صرفة في الخيط الرئيسي — بلا event loop وبلا yields:
    يثبت أن خيط النبض يعمل حتى تحت أثقل تجويع GIL (نموذج المحاكاة الحقيقي)."""
    t0 = time.perf_counter()
    x = 0.0
    while time.perf_counter() - t0 < seconds:
        for _ in range(200_000):
            x += 1.0
    return x


def main():
    print(f"REAP_SECONDS={REAP_SECONDS} interval={heartbeat_interval_seconds()}s")
    holder = {"progress": 55.0, "message": "المحاكاة (BNBUSDT): 120,000/500,000 شمعة (24%) — النبض مستمر"}
    w1 = FAKE_DB[9001]["writes"]  # قبل البدء (النبضة الفورية تُحتسب)
    w = HeartbeatWatchdog(9001, holder=holder).start()

    busy_cpu(16.0)  # 16 ثانية CPU صرفة بلا أي تحديث من المسار الرئيسي
    w2 = FAKE_DB[9001]["writes"]
    age_9001 = (_utcnow_naive() - FAKE_DB[9001]["updated_at"]).total_seconds()
    reaped = reap_like_production()

    # 4) لا إحياء: أنهِ الصف يدوياً (النجاح) ثم أوقف النبض وانتظر
    FAKE_DB[9001]["state"] = "SUCCESS"
    w.stop()
    busy_cpu(7.0)
    w3 = FAKE_DB[9001]["writes"]

    verdict = {
        "interval_s": heartbeat_interval_seconds(),
        "ticks_in_16s_busy_cpu": w2 - w1,            # يجب ≥ 2 (كل 5s)
        "row9001_age_after_busy": round(age_9001, 1),  # يجب << REAP (نبض حي)
        "reaped_by_production_reaper": reaped,        # يجب [9002] فقط
        "row9001_state": FAKE_DB[9001]["state"],      # PROGRESS (قبل التحويل)
        "holder_progress_published": FAKE_DB[9001].get("progress"),
        "holder_message_published": str(FAKE_DB[9001].get("message"))[:60],
        "no_resurrection_after_success_stop": (w3 == w2),
        "final_state_9001": FAKE_DB[9001]["state"],   # SUCCESS يبقى
        "final_state_9002": FAKE_DB[9002]["state"],   # FAILURE (الإنتاج الحالي)
    }
    verdict["PASS"] = bool(
        verdict["ticks_in_16s_busy_cpu"] >= 2
        and verdict["row9001_age_after_busy"] < REAP_SECONDS
        and reaped == [9002]
        and abs(verdict["holder_progress_published"] - 55.0) < 0.01
        and "النبض مستمر" in str(FAKE_DB[9001].get("message"))
        and verdict["no_resurrection_after_success_stop"]
        and verdict["final_state_9001"] == "SUCCESS"
        and verdict["final_state_9002"] == "FAILURE"
    )
    print(verdict)
    import json
    json.dump(verdict, open(
        "/home/z/my-project/backend-new/results/verify_watchdog_thread.json",
        "w"), ensure_ascii=False, indent=1)
    return 0 if verdict["PASS"] else 1


if __name__ == "__main__":
    sys.exit(main())
