#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""بطارية R70FIX5 — التحكم الكامل بالحساب (X35-X39) + رجوع أساسي، على تست نت حقيقي.

تختبر الجديد كاملاً:
  X35 إغلاق مركز (جزئي 50% ثم كامل 100%)
  X36 تصريف أصل كامل من المحفظة (BTC بعد الشراء)
  X37 الأوامر القائمة الحية من البورصة
  X38 إلغاء أمر بورصة معيّن + إلغاء جماعي all=true
  X39 تاريخ الحساب الكامل (الأحداث على مستوى الحساب + الإحصاءات)
  + إعفاء الإغلاق من مفتاح الإيقاف (وضع الإغلاق — تخفيض مخاطر)
  + مسارات الأخطاء (404/400)
"""
import json
import sys
import time

import httpx

BASE = "http://127.0.0.1:8100/api/v1"
E = f"{BASE}/exec"

API_KEY = "vKFGi6DJkwo8NPIhRbUFKLkrEg5SO7kMSop66vO7sw8NCUDhpNXH9TsptJQWsyyu"
API_SECRET = "eqKgOJfyqwxOEv6B0qbxZTk9NhCAF9FIWut8WSOVx41cmJal9Cn1bW1CTsJpUuUL"

results = []


def call(name, method, url, *, expect=200, body=None, check=None, timeout=90.0):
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
            detail = json.dumps(data.get("error", data), ensure_ascii=False)[:250]
    if check and ok:
        try:
            ok = bool(check(data))
        except Exception as exc:  # noqa: BLE001
            ok = False
            detail = f"check-exc: {exc}"
    results.append((name, method, url, status, detail, ok))
    print(("✓" if ok else "✗"), f"{name} [{status} expect {expect}] {detail[:130]}")
    return status, data


def wait_order(order_id, statuses, tries=16, delay=2.0):
    if order_id is None:
        return None, None
    for _ in range(tries):
        _, d = call(f"poll order {order_id}", "GET", f"{E}/orders/{order_id}",
                    expect=200, check=None)
        if d and d.get("ok"):
            st = d["data"]["status"]
            if st in statuses:
                return st, d["data"]
        time.sleep(delay)
    return None, None


def wait_position(position_id, want_status, tries=16, delay=2.0):
    for _ in range(tries):
        _, d = call(f"poll position {position_id}", "GET",
                    f"{E}/positions/{position_id}", expect=200, check=None)
        if d and d.get("ok") and d["data"]["status"] == want_status:
            return d["data"]
        time.sleep(delay)
    return None


def wait_qty_drop(position_id, below, tries=16, delay=2.0):
    for _ in range(tries):
        _, d = call(f"poll qty {position_id}", "GET",
                    f"{E}/positions/{position_id}", expect=200, check=None)
        if d and d.get("ok") and (d["data"].get("qty") or 0) <= below + 1e-12:
            return d["data"]
        time.sleep(delay)
    return None


def wait_balance(account_id, asset, want_zero, tries=14, delay=2.0):
    for _ in range(tries):
        _, d = call(f"poll balance {asset}", "GET",
                    f"{E}/accounts/{account_id}/balances", expect=200, check=None)
        if d and d.get("ok"):
            b = next((x for x in d["data"]["balances"]
                      if x["asset"] == asset), None)
            v = float(b["free"]) if b else 0.0
            if (want_zero and v <= 1e-9) or (not want_zero and v > 0):
                return v
        time.sleep(delay)
    return -1.0


def ticker_price(symbol: str) -> float:
    """سعر السوق العام من تست نت (لأمر LIMIT بعيد ضمن PERCENT_PRICE)."""
    with httpx.Client(timeout=15.0) as c:
        r = c.get(f"https://testnet.binance.vision/api/v3/ticker/price",
                  params={"symbol": symbol})
        r.raise_for_status()
        return float(r.json()["price"])


def main():
    print("=" * 78)
    print("بطارية R70FIX5 — التحكم الكامل بالحساب على Binance Testnet (X35-X39)")
    print("=" * 78)

    # ---------- مرحلة A: رجوع أساسي ----------
    call("A1 GET /health", "GET", f"{E}/health", expect=200,
         check=lambda d: d["data"]["running"] is True)

    s, d = call("A2 POST /accounts (إنشاء بمفاتيح حقيقية)", "POST",
                f"{E}/accounts", expect=201,
                body={"label": "حساب التحكم الكامل R70FIX5", "mode": "testnet",
                      "api_key": API_KEY, "api_secret": API_SECRET,
                      "notes": "R70FIX5 battery"})
    aid = d["data"]["account_id"] if d and d.get("ok") else None
    if aid is None:
        print("!! لا account_id — إيقاف البطارية")
        return finish()

    call("A3 POST /enable", "POST", f"{E}/accounts/{aid}/enable",
         expect=200, check=lambda x: x["data"]["status"] == "enabled")

    # ---------- X39 مبكراً: حدث الإنشاء في التاريخ ----------
    call("X39a GET /history (بعد الإنشاء)", "GET",
         f"{E}/accounts/{aid}/history", expect=200,
         check=lambda d: any(t["event_type"] == "account_created"
                             for t in d["data"]["timeline"]))

    # ---------- X36 مسار خاطئ: تصريف USDT نفسه ----------
    call("X36a close-asset USDT نفسه → 400", "POST",
         f"{E}/accounts/{aid}/close-asset", expect=400,
         body={"asset": "USDT", "percent": 100})

    call("X36b close-asset رمز غير موجود → 400", "POST",
         f"{E}/accounts/{aid}/close-asset", expect=400,
         body={"asset": "ZZZNOPE", "percent": 100})

    # ---------- شراء BTC لتكوين مركز ----------
    s, d = call("A4 POST /orders BUY BTCUSDT 20 USDT", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": aid, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "MARKET", "quote_amount": 20.0})
    buy1 = d["data"]["id"] if d and d.get("ok") else None
    st, od = wait_order(buy1, ("filled", "partially_filled"))
    call("A5 الأمر مكتمل", "GET", f"{E}/orders/{buy1}", expect=200,
         check=lambda d: d["data"]["status"] == "filled")

    # ---------- X17: المركز المفتوح ----------
    s, d = call("A6 GET /positions?status=open", "GET",
                f"{E}/positions?status=open&account_id={aid}", expect=200,
                check=lambda d: len(d["data"]) >= 1)
    pos = next((p for p in d["data"] if p["status"] == "open"
                and p["symbol"] == "BTCUSDT"), None)
    if pos is None:
        print("!! لا مركز BTCUSDT مفتوح — إيقاف")
        return finish()
    pos_id = pos["id"]
    pos_qty = float(pos["qty"])

    # ---------- X35a: إغلاق جزئي 50% ----------
    s, d = call("X35a POST /positions/{id}/close percent=50", "POST",
                f"{E}/positions/{pos_id}/close", expect=201,
                body={"percent": 50.0},
                check=lambda d: d["data"]["source"] == "manual_close")
    close1 = d["data"]["id"] if d and d.get("ok") else None
    st, od = wait_order(close1, ("filled", "partially_filled"))
    call("X35a-close الأمر مكتمل", "GET", f"{E}/orders/{close1}", expect=200,
         check=lambda d: d["data"]["status"] == "filled")
    wait_qty_drop(pos_id, pos_qty * 0.6)
    call("X35b المركز انخفض (تخفيض لا إغلاق)", "GET",
         f"{E}/positions/{pos_id}", expect=200,
         check=lambda d: 0 < float(d["data"]["qty"]) < pos_qty)

    # ---------- X35c: إغلاق كامل 100% ----------
    s, d = call("X35c POST /positions/{id}/close percent=100", "POST",
                f"{E}/positions/{pos_id}/close", expect=201,
                body={"percent": 100.0})
    close2 = d["data"]["id"] if d and d.get("ok") else None
    st, od = wait_order(close2, ("filled", "partially_filled"))
    closed = wait_position(pos_id, "closed")
    call("X35d المركز مغلق نهائياً", "GET",
         f"{E}/positions/{pos_id}", expect=200,
         check=lambda d: d["data"]["status"] == "closed")

    # ---------- X35 مسار خاطئ ----------
    call("X35e إغلاق مركز غير موجود → 404", "POST",
         f"{E}/positions/999999/close", expect=404, body={"percent": 100})
    call("X35f إغلاق مركز مغلق → 422", "POST",
         f"{E}/positions/{pos_id}/close", expect=422, body={"percent": 100})

    # ---------- X36: تصريف أصل BTC كاملاً من المحفظة ----------
    # إغلاق المركز كاملاً صرّف ما في المحفظة تقريباً — نشتري جرعة BTC
    # جديدة (تبقى في المحفظة + مركز ثانٍ يفتح) ثم نصرفها بأكملها
    s, d = call("A6b POST /orders BUY BTCUSDT 10 USDT (جرعة محفظة)", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": aid, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "MARKET", "quote_amount": 10.0})
    buy_b = d["data"]["id"] if d and d.get("ok") else None
    wait_order(buy_b, ("filled", "partially_filled"))
    wait_balance(aid, "BTC", want_zero=False)
    call("A7 رصيد BTC متبقٍ بالمحفظة", "GET",
         f"{E}/accounts/{aid}/balances", expect=200,
         check=lambda d: any(x["asset"] == "BTC" and x["free"] > 0
                             for x in d["data"]["balances"]))
    s, d = call("X36c POST /close-asset BTC percent=100", "POST",
                f"{E}/accounts/{aid}/close-asset", expect=201,
                body={"asset": "BTC", "percent": 100.0},
                check=lambda d: d["data"]["close"]["asset"] == "BTC")
    asset_close = d["data"]["id"] if d and d.get("ok") else None
    st, od = wait_order(asset_close, ("filled", "partially_filled"))
    time.sleep(3)
    call("X36d رصيد BTC ≈ 0 بعد التصريف (بقي غبار تحت الخطوة فقط)", "GET",
         f"{E}/accounts/{aid}/balances", expect=200,
         check=lambda d: (next((x["free"] for x in d["data"]["balances"]
                                if x["asset"] == "BTC"), 0.0) <= 0.0001))
    call("X36f close-asset على غبار → 422", "POST",
         f"{E}/accounts/{aid}/close-asset", expect=422,
         body={"asset": "BTC", "percent": 100})

    # ---------- X37: الأوامر القائمة ----------
    call("X37a GET /open-orders (بنية سليمة)", "GET",
         f"{E}/accounts/{aid}/open-orders", expect=200,
         check=lambda d: isinstance(d["data"]["count"], int))

    # LIMIT بعيد (داخل حدود PERCENT_PRICE وعلى شبكة السعر) ثم إلغاؤه عبر X38
    sol_px = ticker_price("SOLUSDT")
    far_sol = round(sol_px * 0.9, 2)
    s, d = call("A8 POST /orders LIMIT بعيد (SOL @0.9x)", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": aid, "symbol": "SOLUSDT", "side": "BUY",
                      "type": "LIMIT", "price": far_sol, "quote_amount": 15.0})
    time.sleep(3)
    s, d = call("X37b GET /open-orders (فيها أمرنا)", "GET",
                f"{E}/accounts/{aid}/open-orders", expect=200,
                check=lambda d: d["data"]["count"] >= 1)
    exch_order = next((o for o in d["data"]["open_orders"]
                       if o["symbol"] == "SOLUSDT"), None)
    exch_id = exch_order["order_id"] if exch_order else None

    # ---------- X38a: إلغاء معيّن ----------
    if exch_id:
        call("X38a POST /orders/cancel-exchange معيّن", "POST",
             f"{E}/accounts/{aid}/orders/cancel-exchange", expect=200,
             body={"symbol": "SOLUSDT", "order_id": exch_id})
    else:
        results.append(("X38a", "POST", "?", "-", "لا order_id", False))
        print("✗ X38a: لا order_id")

    # ---------- X38 مسار خاطئ ----------
    call("X38b cancel-exchange بلا وسيطات → 400", "POST",
         f"{E}/accounts/{aid}/orders/cancel-exchange", expect=400, body={})

    # ---------- X38c: إلغاء جماعي ----------
    bnb_px = ticker_price("BNBUSDT")
    far_bnb = round(bnb_px * 0.9, 2)
    s, d = call("A9 POST /orders LIMIT بعيد ثانٍ (BNB @0.9x)", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": aid, "symbol": "BNBUSDT", "side": "BUY",
                      "type": "LIMIT", "price": far_bnb, "quote_amount": 15.0})
    time.sleep(3)
    s, d = call("X38c POST /orders/cancel-exchange all=true", "POST",
                f"{E}/accounts/{aid}/orders/cancel-exchange", expect=200,
                body={"all": True},
                check=lambda d: d["data"]["cancelled_count"] >= 1)
    call("X37c GET /open-orders (صفر بعد الجماعي)", "GET",
         f"{E}/accounts/{aid}/open-orders", expect=200,
         check=lambda d: d["data"]["count"] == 0)

    # ---------- إعفاء الإغلاق من مفتاح الإيقاف (قلب وضع C17) ----------
    s, d = call("A10 POST /orders BUY BTCUSDT 10 USDT (لإثبات الإعفاء)", "POST",
                f"{E}/orders", expect=201,
                body={"account_id": aid, "symbol": "BTCUSDT", "side": "BUY",
                      "type": "MARKET", "quote_amount": 10.0})
    buy2 = d["data"]["id"] if d and d.get("ok") else None
    wait_order(buy2, ("filled", "partially_filled"))
    call("A11 killswitch ON", "POST", f"{E}/killswitch", expect=202,
         body={"reason": "r70fix5-battery"})
    # أمر شراء جديد يجب أن يُحجب (C17 قائم — 409)
    call("A12 شراء جديد تحت killswitch → 409 محجوب", "POST",
         f"{E}/orders", expect=409,
         body={"account_id": aid, "symbol": "BTCUSDT", "side": "BUY",
               "type": "MARKET", "quote_amount": 10.0})
    # الإغلاق يعمل تحت killswitch (تخفيض مخاطر — R70FIX5)
    s, d = call("X36e close-asset BTC تحت killswitch (الإعفاء)", "POST",
                f"{E}/accounts/{aid}/close-asset", expect=201,
                body={"asset": "BTC", "percent": 100.0})
    if d and d.get("ok"):
        k_close = d["data"]["id"]
        st, od = wait_order(k_close, ("filled", "partially_filled"))
        call("A13 rearm", "POST", f"{E}/engine", expect=202,
             body={"action": "rearm"})
    time.sleep(3)
    call("A14 رصيد BTC ≈ 0 بعد إغلاق الطوارئ", "GET",
         f"{E}/accounts/{aid}/balances", expect=200,
         check=lambda d: (next((x["free"] for x in d["data"]["balances"]
                                if x["asset"] == "BTC"), 0.0) <= 0.0001))

    # ---------- X39: التاريخ الكامل ----------
    call("X39 GET /history كاملاً (أحداث الحساب + الإحصاءات)", "GET",
         f"{E}/accounts/{aid}/history?page_size=200", expect=200,
         check=lambda d: (
             any(t["event_type"] == "account_created" for t in d["data"]["timeline"])
             and any(t["event_type"] == "position_close_requested"
                     for t in d["data"]["timeline"])
             and any(t["event_type"] == "asset_close_requested"
                     for t in d["data"]["timeline"])
             and any(t["event_type"] == "exchange_order_canceled"
                     for t in d["data"]["timeline"])
             and d["data"]["stats"]["trades_count"] >= 4
         ))
    call("X39b GET /history event_type=account_created فلترة", "GET",
         f"{E}/accounts/{aid}/history?event_type=account_created", expect=200,
         check=lambda d: all(t["event_type"] == "account_created"
                             for t in d["data"]["timeline"])
              and len(d["data"]["timeline"]) == 1)

    # ---------- X39 مسار خاطئ ----------
    call("X39c تاريخ حساب غير موجود → 404", "GET",
         f"{E}/accounts/999999/history", expect=404)
    call("X37d open-orders حساب غير موجود → 404", "GET",
         f"{E}/accounts/999999/open-orders", expect=404)

    # ---------- نهاية: تعطيل + حذف منطقي ----------
    call("Z1 POST /disable", "POST", f"{E}/accounts/{aid}/disable", expect=200)
    call("Z2 DELETE /accounts (منطقي + مسح مفاتيح)", "DELETE",
         f"{E}/accounts/{aid}", expect=200,
         check=lambda d: d["data"]["keys_wiped"] is True)
    finish()


def finish():
    passed = sum(1 for r in results if r[5])
    print("=" * 78)
    print(f"النتيجة النهائية: {passed}/{len(results)} ✓"
          if passed == len(results) else
          f"النتيجة النهائية: {passed}/{len(results)} — توجد إخفاقات ✗")
    bad = [r for r in results if not r[5]]
    for r in bad:
        print(f"  ✗ {r[0]} [{r[3]}] {r[4][:160]}")
    try:
        with open("/home/z/my-project/tool-results/evalscan/R70FIX5-PACKAGE/"
                  "reports/exec_battery_fix5_results.json", "w",
                  encoding="utf-8") as f:
            json.dump([{"name": r[0], "method": r[1], "url": r[2],
                        "status": r[3], "detail": r[4], "ok": bool(r[5])}
                       for r in results], f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    sys.exit(0 if not bad else 1)


if __name__ == "__main__":
    main()
