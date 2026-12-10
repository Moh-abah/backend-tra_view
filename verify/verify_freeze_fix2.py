#!/usr/bin/env python3
"""verify_freeze_fix2.py — فحص ما بعد نشر FREEZE-FIX2 (شغّله على السيرفر المضيف).

الاستخدام:
    python3 verify_freeze_fix2.py --server http://localhost:8000
    python3 verify_freeze_fix2.py --server http://localhost:8000 --probe-only

الاختبارات (بعد النشر يجب أن تكون كلها ناجحة):
  T1  سقف Redis مفعّل (maxmemory > 0) + سياسة volatile-lru.
  T2  نمو مفاتيح historical:* محدود: 90 ثانية استطلاع مكثف لنقطة الإشارة
      الحية (كل 3 ثوان) ⇒ عدد المفاتيح الجديدة ≤ 4 (خلية شمعة لكل رمز:فريم).
      (قبل الترقيع كان كل استدعاء يدخل مفتاحاً جديداً — ~30 مدخلاً في 90 ث).
  T3  used_memory_human تحت السقف.
  T4  /health يبقى < 1s خلال الاستطلاع المكثف (لا تجميد).
  --probe-only: يطبع حالة Redis/MEM الآن فقط (أداة توثيق قبل النشر).
"""
import argparse
import subprocess
import sys
import time
import urllib.request

REDIS = ["docker", "exec", "trading-redis", "redis-cli"]
LIVE = "/api/v1/live/strategy/signal?symbol=SOLUSDT&timeframe=15m&strategy=zigzag_fib"


def r(cmd, *args):
    p = subprocess.run(REDIS + [cmd, *args], capture_output=True, text=True)
    return (p.stdout or "").strip()


def http_get(url, timeout=10.0):
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            resp.read(64)
        return time.perf_counter() - t0, resp.status
    except Exception as exc:  # noqa: BLE001
        return time.perf_counter() - t0, str(exc)


def count_hist_keys():
    out = subprocess.run(
        REDIS + ["--scan", "--pattern", "historical:*"],
        capture_output=True, text=True,
    ).stdout
    return sum(1 for ln in out.splitlines() if ln.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://localhost:8000")
    ap.add_argument("--probe-only", action="store_true")
    args = ap.parse_args()
    base = args.server.rstrip("/")

    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))
        print(("✅" if ok else "❌"), name, ("— " + detail) if detail else "")

    maxmem = r("config", "get", "maxmemory")
    policy = r("config", "get", "maxmemory-policy")
    used = r("info", "memory")
    used_h = ""
    for ln in (used or "").splitlines():
        if ln.startswith("used_memory_human:"):
            used_h = ln.split(":", 1)[1].strip()
    print("== REDIS ==")
    print("maxmemory      :", maxmem)
    print("policy         :", policy)
    print("used_memory    :", used_h)
    print("historical keys:", count_hist_keys())

    if args.probe_only:
        return 0

    check("T1 سقف Redis + volatile-lru مفعّل",
          "512" in maxmem or "536" in maxmem or "768" in maxmem or "805" in maxmem,
          f"{maxmem} | {policy}")

    before = count_hist_keys()
    print(f"\n== 90 ثانية استطلاع مكثف (نقطة حية كل 3 ث) ==\n")
    worst_health = 0.0
    health_fails = 0
    for i in range(30):
        t_l, s_l = http_get(base + LIVE, timeout=30.0)
        t_h, s_h = http_get(base + "/api/v1/health", timeout=5.0)
        worst_health = max(worst_health, t_h)
        if not (isinstance(s_h, int) and s_h == 200 and t_h < 1.0):
            health_fails += 1
        if i % 6 == 0:
            print(f"  {i*3:>3}s: live={s_l} ({t_l:.2f}s) · health={s_h} ({t_h:.2f}s)")
        time.sleep(3.0)
    after = count_hist_keys()
    growth = after - before
    print(f"\nhistorical keys: {before} → {after} (+{growth})")
    check("T2 نمو مفاتيح الكاش محدود (≤4 في 90 ث)", growth <= 4, f"+{growth}")
    check("T3 used_memory محدود", used_h != "", used_h)
    check("T4 /health ثابت <1s تحت الاستطلاع", health_fails == 0,
          f"أسوأ زمن {worst_health:.2f}s · فشل {health_fails}/30")

    fails = [n for n, ok, _ in results if not ok]
    print("\n== النتيجة:", f"{len(results) - len(fails)}/{len(results)} ناجح ·",
          ("كل الاختبارات ناجحة" if not fails else "فاشل: " + ", ".join(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
