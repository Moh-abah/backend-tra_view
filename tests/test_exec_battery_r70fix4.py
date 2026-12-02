#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""بطارية اختبار R70FIX4 — محرك التنفيذ EXEC كاملاً (34 نقطة) على تست نت حقيقي."""
import json
import sys
import time
import urllib.request

import httpx

BASE = "http://127.0.0.1:8100/api/v1"
E = f"{BASE}/exec"
N = f"{BASE}/notifications"

API_KEY = "vKFGi6DJkwo8NPIhRbUFKLkrEg5SO7kMSop66vO7sw8NCUDhpNXH9TsptJQWsyyu"
API_SECRET = "eqKgOJfyqwxOEv6B0qbxZTk9NhCAF9FIWut8WSOVx41cmJal9Cn1bW1CTsJpUuUL"

results = []


def call(name, method, url, *, expect=200, body=None, check=None, timeout=60.0):
    """نداء + تسجيل + تحقق اختياري. يعيد (status, json_or_text)."""
    try:
        with httpx.Client(timeout=timeout) as c:
            if body is not None:
                r = c.request(method, url, json=body)
            else:
                r = c.request(method, url)
        status = r.status_code
        try:
            data = r.json()
        except Exception:
            data = r.text
    except Exception as exc:  # noqa: BLE001
        results.append((name, method, url, "EXC", f"استثناء: {exc}", False))
        print(f"✗ {name}: استثناء {exc}")
        return None, None
    ok = status == expect
    detail = ""
    if isinstance(data, dict):
        if ok and expect < 400 and data.get("ok") is False:
            ok = False
        if not ok:
            detail = json.dumps(data.get("error", data), ensure_ascii=False)[:220]
    if check and ok:
        try:
            ok = bool(check(data))
        except Exception as exc:  # noqa: BLE001
            ok = False
            detail = f"check-exc: {exc}"
    results.append((name, method, url, status, detail, ok))
    print(("✓" if ok else "✗"), f"{name} [{status} expect {expect}] {detail[:120]}")
    return status, data


def wait_order(order_id, statuses, tries=14, delay=2.0):
    """انتظار وصول حالة الأمر لأحد statuses عبر GET /exec/orders/{id}."""
    for _ in range(tries):
        _, d = call(f"poll order {order_id}", "GET", f"{E}/orders/{order_id}",
                    expect=200, check=None)
        if d and d.get("ok"):
            st = d["data"]["status"]
            if st in statuses:
                return st, d["data"]
        time.sleep(delay)
    return None, None


def main():
    t0 = time.time()
    print("=" * 78)
    print("بطارية R70FIX4 — محرك التنفيذ EXEC على Binance Testnet (34 نقطة)")
    print("=" * 78)

    # ---- X02: إنشاء الحساب بمفاتيح حقيقية (الفحص الإلزامي يجب أن ينجح بعد الإصلاح)
    s, d = call("X02 POST /accounts (إنشاء بمفاتيح تست نت حقيقية)", "POST",
                f"{E}/accounts", expect=201,
                body={"label": "حساب التست نت الرئيسي", "mode": "testnet",
                      "api_key": API_KEY, "api_secret": API_SECRET,
                      "notes": "R70FIX4 battery"},
                check=lambda d: d["data"]["check"]["ok"] is True
                and d["data"]["status"] == "disabled")
    if not (d and d.get("ok")):
        print("\n!! فشل إنشاء الحساب — توقف البطارية")
        finish(t0)
        return
    acc = d["data"]["account_id"]
    print(f"   ← account_id={acc} quote_balance={d['data']['check'].get('quote_balance')}")

    # ---- مسار خطأ: مفاتيح فاسدة → 422 EXEC_ACCOUNT_KEY_INVALID (لا تخزين بلا فحص)
    call("X02b POST /accounts بمفاتيح فاسدة → 422", "POST", f"{E}/accounts",
         expect=422, body={"label": "فاسد", "mode": "testnet",
                           "api_key": "1234567890abcdef", "api_secret": "0000000000"},
         check=lambda d: d["error"]["code"] == "EXEC_ACCOUNT_KEY_INVALID")

    # ---- X01: قائمة الحسابات
    call("X01 GET /accounts", "GET", f"{E}/accounts", expect=200,
         check=lambda d: any(a["account_id"] == acc for a in d["data"]))

    # ---- X03: تفصيل الحساب
    call("X03 GET /accounts/{id}", "GET", f"{E}/accounts/{acc}", expect=200,
         check=lambda d: d["data"]["account_id"] == acc)

    # ---- X14 أثناء الحساب معطّل → blocked عبر بوابة المخاطرة (مسار محجوب)
    s, d = call("X14a POST /orders والحساب معطّل → 201 + blocked", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": acc, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "MARKET", "quote_amount": 15.0},
                check=lambda d: d["data"]["status"] == "blocked"
                and any(c["gate"] == "account_status" and not c["passed"]
                        for c in d["data"]["risk_checks"]))
    blocked_id = d["data"]["id"] if d and d.get("ok") else None

    # ---- X06: فحص يدوي
    call("X06 POST /accounts/{id}/test", "POST", f"{E}/accounts/{acc}/test",
         expect=200, check=lambda d: d["data"]["ok"] is True)

    # ---- X07: تفعيل
    call("X07 POST /accounts/{id}/enable", "POST", f"{E}/accounts/{acc}/enable",
         expect=200, check=lambda d: d["data"]["status"] == "enabled")

    # ---- X09: أرصدة حية
    s, d = call("X09 GET /accounts/{id}/balances", "GET",
                f"{E}/accounts/{acc}/balances", expect=200,
                check=lambda d: isinstance(d["data"]["balances"], list)
                and len(d["data"]["balances"]) > 0)
    if d and d.get("ok"):
        print("   ← عدد الأصول:", len(d["data"]["balances"]),
              "| عينة:", [(b["asset"], round(b["free"], 3)) for b in d["data"]["balances"][:5]])

    # ---- X12: محفظة كاملة (حساب + أوامر مفتوحة + صفقات)
    call("X12 GET /accounts/{id}/wallet", "GET", f"{E}/accounts/{acc}/wallet",
         expect=200, check=lambda d: d["data"]["account_info"]["can_trade"] is True)

    # ---- X10: بوابة الحقيقي (C13) — بلا عبارة → 403
    call("X10a POST /mode→live بلا عبارة → 403", "POST",
         f"{E}/accounts/{acc}/mode", expect=403,
         body={"mode": "live"},
         check=lambda d: d["error"]["code"] == "EXEC_LIVE_FORBIDDEN")
    # العودة إلى testnet — حرة
    call("X10b POST /mode→testnet", "POST", f"{E}/accounts/{acc}/mode",
         expect=200, body={"mode": "testnet"},
         check=lambda d: d["data"]["mode"] == "testnet")

    # ---- X11: خانة الاعتماد (نفس المفاتيح — upsert للخانة)
    s, d = call("X11 POST /accounts/{id}/credentials (slot=testnet)", "POST",
                f"{E}/accounts/{acc}/credentials", expect=200,
                body={"slot": "testnet", "api_key": API_KEY,
                      "api_secret": API_SECRET},
                check=lambda d: d["data"]["check"]["ok"] is True
                and d["data"]["api_key_masked"])
    if d and d.get("ok"):
        print("   ← القناع:", d["data"]["api_key_masked"])

    # ---- X04: تعديل
    call("X04 PUT /accounts/{id} (ملاحظات+سياسة)", "PUT", f"{E}/accounts/{acc}",
         expect=200,
         body={"notes": "R70FIX4 — بعد الإصلاح", "auto_execute": False,
               "symbol_blocklist": ["SCAMUSDT"]},
         check=lambda d: d["data"]["notes"] == "R70FIX4 — بعد الإصلاح")

    # ---- X14: أمر MARKET BUY حقيقي على تست نت
    bought_qty, avg = 0.0, 0.0
    s, d = call("X14b POST /orders MARKET BUY BTCUSDT 20 USDT (حقيقي)", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": acc, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "MARKET", "quote_amount": 20.0},
                check=lambda d: d["data"]["status"] in ("submitted", "risk_passed"))
    buy_id = d["data"]["id"] if d and d.get("ok") else None

    if buy_id:
        st, od = wait_order(buy_id, {"filled", "partially_filled", "rejected"})
        call("X15a GET /orders/{id} (مصير أمر الشراء)", "GET",
             f"{E}/orders/{buy_id}", expect=200,
             check=lambda d: d["data"]["status"] == "filled"
             and d["data"]["avg_fill_price"] is not None
             and (d["data"]["filled_qty"] or 0) > 0)
        if od:
            print(f"   ← الشراء: status={od.get('status')} qty={od.get('filled_qty')} avg={od.get('avg_fill_price')}")
            bought_qty = od.get("filled_qty") or 0.0
            avg = od.get("avg_fill_price") or 0.0

    # ---- X17/X18: المراكز
    s, d = call("X17 GET /positions (مركز BTCUSDT)", "GET", f"{E}/positions",
                expect=200, check=lambda d: any(
                    p["symbol"] == "BTCUSDT" and p["status"] == "open"
                    for p in d["data"]))
    pos_id = None
    if d and d.get("ok"):
        for p in d["data"]:
            if p["symbol"] == "BTCUSDT" and p["status"] == "open":
                pos_id = p["id"]
                print(f"   ← مركز #{pos_id} qty={p['qty']} avg={p['avg_price']}")
    if pos_id:
        call("X18 GET /positions/{id}", "GET", f"{E}/positions/{pos_id}",
             expect=200, check=lambda d: d["data"]["trades"] is not None)

    # ---- X14c: بيع الكمية المشتراة (quantity صريحة — مسار SELL من المركز)
    if bought_qty and bought_qty > 0:
        s, d = call("X14c POST /orders MARKET SELL (كمية المركز)", "POST",
                    f"{E}/orders", expect=201,
                    body={"account_id": acc, "symbol": "BTCUSDT", "side": "SELL",
                          "type": "MARKET", "quote_amount": round(bought_qty * avg, 2),
                          "quantity": bought_qty},
                    check=lambda d: d["data"]["status"] in ("submitted", "risk_passed"))
        sell_id = d["data"]["id"] if d and d.get("ok") else None
        if sell_id:
            st, od = wait_order(sell_id, {"filled", "rejected"})
            call("X15b GET /orders/{id} (مصير البيع)", "GET",
                 f"{E}/orders/{sell_id}", expect=200,
                 check=lambda d: d["data"]["status"] == "filled")

    # ---- X14d: LIMIT بعيد عن السوق ثم X16 إلغاء
    # سعر بعيد: نجلب السعر الحي من نقطة الأرصدة؟ نستخدم avg*0.8
    far_price = round((avg or 90000.0) * 0.8, 2)
    s, d = call("X14d POST /orders LIMIT BUY بعيد", "POST", f"{E}/orders",
                expect=201,
                body={"account_id": acc, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "LIMIT", "quote_amount": 15.0, "price": far_price},
                check=lambda d: d["data"]["status"] in ("submitted", "risk_passed"))
    lim_id = d["data"]["id"] if d and d.get("ok") else None
    if lim_id:
        time.sleep(3)
        call("X15c GET /orders/{id} (الأمر القائم)", "GET",
             f"{E}/orders/{lim_id}", expect=200,
             check=lambda d: d["data"]["status"] in ("submitted", "partially_filled"))
        s, d = call("X16 POST /orders/{id}/cancel", "POST",
                    f"{E}/orders/{lim_id}/cancel", expect=200,
                    check=lambda d: d["data"]["status"] == "canceled")

    # ---- X13: سجل الأوامر + فلاتر
    call("X13 GET /orders", "GET", f"{E}/orders", expect=200,
         check=lambda d: d["meta"]["total_rows"] >= 2)
    call("X13b GET /orders?symbol=BTCUSDT&status=filled", "GET",
         f"{E}/orders?symbol=BTCUSDT&status=filled", expect=200,
         check=lambda d: all(o["status"] == "filled" for o in d["data"]))
    call("X15d GET /orders/{id} أحداث الأمر", "GET",
         f"{E}/orders/{buy_id or blocked_id or 1}", expect=200,
         check=lambda d: len(d["data"].get("events", [])) >= 1)
    # مسارات 404
    call("X15e GET /orders/999999 → 404", "GET", f"{E}/orders/999999",
         expect=404, check=lambda d: d["error"]["code"] == "EXEC_ORDER_NOT_FOUND")

    # ---- X29: مفتاح الإيقاف (C17) ثم تجميد جديد ثم إعادة تسليح
    call("X29 POST /killswitch", "POST", f"{E}/killswitch", expect=202,
         body={"reason": "battery-test"},
         check=lambda d: d["data"].get("kill_switch_active") is True
         or d["data"].get("active") is True or d["data"].get("ok") is True)
    call("X14e POST /orders والمفتاح نشط → 409", "POST", f"{E}/orders",
         expect=409, body={"account_id": acc, "symbol": "BTCUSDT",
                          "side": "BUY", "type": "MARKET", "quote_amount": 10.0},
         check=lambda d: d["error"]["code"] == "EXEC_KILLSWITCH_ACTIVE")
    call("X24a POST /engine rearm (إعادة التسليح)", "POST", f"{E}/engine",
         expect=202, body={"action": "rearm"},
         check=lambda d: d["data"]["applied"] is True)

    # ---- X24: تشغيل/إيقاف/إعادة تشغيل
    call("X24b POST /engine stop", "POST", f"{E}/engine", expect=202,
         body={"action": "stop"}, check=lambda d: d["data"]["engine_running"] is False)
    call("X24c POST /engine start", "POST", f"{E}/engine", expect=202,
         body={"action": "start"}, check=lambda d: d["data"]["engine_running"] is True)
    call("X24d POST /engine restart", "POST", f"{E}/engine", expect=202,
         body={"action": "restart"},
         check=lambda d: d["data"]["engine_running"] is True)
    call("X24e POST /engine action فاسد → 400", "POST", f"{E}/engine",
         expect=400, body={"action": "explode"},
         check=lambda d: d["error"]["code"] == "MALFORMED_REQUEST")

    # ---- X25/X26/X27/X28: المقابض والمخاطرة
    call("X25 GET /config", "GET", f"{E}/config", expect=200,
         check=lambda d: "effective_config" in d["data"])
    call("X26 PUT /config", "PUT", f"{E}/config", expect=200,
         body={"track_interval_seconds": 5},
         check=lambda d: d["data"]["effective_config"]["track_interval_seconds"] == 5)
    call("X27 GET /risk", "GET", f"{E}/risk", expect=200,
         check=lambda d: d["data"]["max_quote_per_order"] > 0)
    call("X28 PUT /risk", "PUT", f"{E}/risk", expect=200,
         body={"max_quote_per_order": 100.0, "max_open_positions": 10,
               "daily_loss_limit_pct": 5.0},
         check=lambda d: d["data"]["max_quote_per_order"] == 100.0)

    # ---- X22/X23/X31: نبض وحالة ومقاييس
    call("X22 GET /health", "GET", f"{E}/health", expect=200,
         check=lambda d: d["data"]["running"] is True
         and d["data"]["kill_switch_active"] is False)
    call("X23 GET /status", "GET", f"{E}/status", expect=200,
         check=lambda d: d["data"]["engine_running"] is True)
    call("X31 GET /metrics", "GET", f"{E}/metrics", expect=200,
         check=lambda d: "orders_per_minute" in d["data"])

    # ---- X30: سجل الأحداث
    call("X30 GET /events", "GET", f"{E}/events", expect=200,
         check=lambda d: d["meta"]["total_rows"] >= 3)
    call("X30b GET /events?event_type=order_submitted", "GET",
         f"{E}/events?event_type=order_submitted", expect=200,
         check=lambda d: all(e["event_type"] == "order_submitted" for e in d["data"]))

    # ---- X32/X33: الصفقات
    s, d = call("X32 GET /trades", "GET", f"{E}/trades", expect=200,
                check=lambda d: len(d["data"]) >= 1)
    trade_id = None
    if d and d.get("ok") and d["data"]:
        trade_id = d["data"][0]["id"]
        print("   ← أول صفقة:", {k: d["data"][0][k] for k in
                                 ("symbol", "side", "price", "qty", "source")})
    if trade_id:
        call("X33 GET /trades/{id}", "GET", f"{E}/trades/{trade_id}",
             expect=200, check=lambda d: d["data"]["order"] is not None)

    # ---- X19/X20/X21: إشارات
    s, d = call("X19 GET /signals/pending", "GET", f"{E}/signals/pending",
                expect=200, check=lambda d: "rows" in d["data"])
    pending = d["data"]["rows"] if d and d.get("ok") else []
    print(f"   ← إشارات قابلة للتنفيذ الآن: {len(pending)}")
    if pending:
        sig = pending[0]["signal_id"]
        call(f"X20 POST /signals/{sig}/execute (حقيقي 15 USDT)", "POST",
             f"{E}/signals/{sig}/execute", expect=201,
             body={"account_id": acc, "quote_amount": 15.0},
             check=lambda d: d["data"]["source"] == "signal")
        call(f"X20b POST /signals/{sig}/execute مرة ثانية → 409/422 تكرار",
             "POST", f"{E}/signals/{sig}/execute", expect=422,
             body={"account_id": acc, "quote_amount": 15.0},
             check=lambda d: d["error"]["code"] == "EXEC_SIGNAL_ALREADY_EXECUTED")
        call(f"X21 GET /signals/{sig}/executions", "GET",
             f"{E}/signals/{sig}/executions", expect=200,
             check=lambda d: len(d["data"]) >= 1)
    else:
        call("X20c POST /signals/999999/execute → 404", "POST",
             f"{E}/signals/999999/execute", expect=404,
             body={"account_id": acc, "quote_amount": 15.0},
             check=lambda d: d["error"]["code"] == "EXEC_SIGNAL_NOT_FOUND")
        call("X21b GET /signals/999999/executions (فارغ)", "GET",
             f"{E}/signals/999999/executions", expect=200,
             check=lambda d: d["data"] == [])

    # ---- X34: حزمة الشارت
    to_ms = int(time.time() * 1000)
    from_ms = to_ms - 7 * 24 * 3600 * 1000
    call("X34 GET /chart/BTCUSDT/1h (أسبوع)", "GET",
         f"{E}/chart/BTCUSDT/1h?from={from_ms}&to={to_ms}", expect=200,
         check=lambda d: isinstance(d["data"]["candles"], list))
    call("X34b GET /chart بلا نطاق → 400", "GET", f"{E}/chart/BTCUSDT/1h",
         expect=400, check=lambda d: d["error"]["code"] == "EXEC_CHART_RANGE_INVALID")

    # ---- مسارات 404/400 للحسابات
    call("X03b GET /accounts/999999 → 404", "GET", f"{E}/accounts/999999",
         expect=404, check=lambda d: d["error"]["code"] == "EXEC_ACCOUNT_NOT_FOUND")
    call("X14f POST /orders side فاسد → 400", "POST", f"{E}/orders",
         expect=400, body={"account_id": acc, "symbol": "BTCUSDT",
                           "side": "LONG", "type": "MARKET", "quote_amount": 10.0},
         check=lambda d: d["error"]["code"] == "MALFORMED_REQUEST")

    # ---- X08: تعطيل ثم X05 حذف حساب ثانٍ (مفاتيح تُمسح)
    s, d = call("X02c POST /accounts حساب ثانٍ (للحذف)", "POST", f"{E}/accounts",
                expect=201, body={"label": "حساب مؤقت", "mode": "testnet",
                                  "api_key": API_KEY, "api_secret": API_SECRET},
                check=lambda d: d["data"]["check"]["ok"] is True)
    acc2 = d["data"]["account_id"] if d and d.get("ok") else None
    if acc2:
        call("X08 POST /accounts/{id2}/disable", "POST",
             f"{E}/accounts/{acc2}/disable", expect=200,
             check=lambda d: d["data"]["status"] == "disabled")
        call("X05 DELETE /accounts/{id2} (مسح المفاتيح)", "DELETE",
             f"{E}/accounts/{acc2}", expect=200,
             check=lambda d: d["data"]["keys_wiped"] is True)

    # ---- الإشعارات (§14.4 — كتبها المحرك أثناء الأحداث)
    call("N1 GET /notifications", "GET", N, expect=200,
         check=lambda d: d["data"]["unread_count"] >= 0)

    finish(t0)


def finish(t0):
    print("\n" + "=" * 78)
    passed = sum(1 for r in results if r[5])
    failed = [r for r in results if not r[5]]
    print(f"النتيجة: {passed}/{len(results)} ✓"
          + (f" — فشل {len(failed)}" if failed else " — كل الفحوص ناجحة"))
    for r in failed:
        print("  ✗", r[0], f"[{r[3]}]", r[4][:160])
    print(f"الزمن الكلي: {time.time() - t0:.1f}s")
    with open("/home/z/tmp/exec_battery_results.json", "w", encoding="utf-8") as f:
        json.dump([{"name": r[0], "method": r[1], "url": r[2],
                    "status": r[3], "detail": r[4], "ok": r[5]} for r in results],
                  f, ensure_ascii=False, indent=1)
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
