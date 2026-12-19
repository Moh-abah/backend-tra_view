#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""✅ RADAR-RM1-2545 — بطارية التحقق الإلزامية (الحالات الثماني + العقود).

المرجع: وثيقة التكليف الهندسي الكاملة (2026-12-13) — استراتيجية #10002545.
بيانات حقيقية من binance.vision بلحظات حكم معروفة من نتائج منشورة بت-بت:
  · BUY  2021-02-19 06:19 — دخول #10002540/41 (P1-HOLD-ON) عند 260.931
    (إغلاق شمعة الإشارة 260.9545) — كل البوابات الست خضراء تاريخياً.
  · SELL 2025-05-12 15:05 — خروج #10002535 (MACD-EXIT1) عند 15:06:
    سلبية MACD 4h/1h دقيقتين متتاليتين (15:04+15:05).
  · RSI-OFF 2021-02-17 14:00 — قبل ولادة نافذة الإمساك (14:17) بدقيقتين
    وسبع عشرة — البوابة 3 مغلقة والبوابتان 1+2 مفتوحتان (عملة بالحارة).

الحالات (أمر الوثيقة §4):
  1) توافق الوضع القديم legacy_hh_hl_ema بت-بت (بصمة القسم القديم + سلوك)
  2) القسم البارد: فشل LL أو EMA ⇒ لا جلب 1m ولا حسابات RSI/MACD
  3) البوابة 2 بلا ترتيب: EMA غير مرتبة والسعر فوقها ⇒ نجاح
  4) الترتيب الموفّر: فشل البوابة 3 (RSI أولاً) ⇒ تبقى بالحارة ولا جلب 1m
  5) اكتمال البوابات 1→6 ⇒ BUY مع gates_detail + signal_snapshot + risk_profile
  6) الطرد الفوري HOT→COLD (كسر LL أو كسر EMA أو كلاهما)
  7) بوابة التريلينق: قفل يمنع BUY · شمعتان خضراوان تفكان · LL جديد يلغي
  8) إشارة الخروج SELL: سلبيان دقيقتين ⇒ بث · دقيقة واحدة ⇒ لا بث
"""
import asyncio
import copy
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))

from app.services.radar_gates import (  # noqa: E402
    LEGACY_PROFILE,
    RM1_LL_PARAMS,
    RM1_PROFILE,
    RM1_RISK_PROFILE,
    RM1_STRATEGY_LABEL,
    RM1_TIMEFRAME,
    ema_series,
    evaluate_gate1,
    evaluate_gate2,
    evaluate_rm1_gate1_ll,
    evaluate_rm1_gate2_ema_price,
    evaluate_rm1_hot_funnel,
    evaluate_rm1_trailing_reclaim,
    rm1_trailing_reclaim_defaults,
)

DATA = os.path.join(HERE, "data")
GATES_KEYS = {"gate1_ll", "gate2_ema_price", "gate3_rsi_hold", "gate4_macd_3d_1d",
              "gate5_macd_4h_1h", "gate6_trf_p200", "trailing_reclaim",
              "exit_macd_4h_1h"}
#: بصمة القسم القديم الحرفي (ليقين بت-بت أن لا سطراً من القديم مُسّ)
LEGACY_MD5 = "20a658dc4f75696d0b064b5d7247fc21"
RISK_PROFILE_SPEC = {
    "trailing_stop_percent": 10.0,
    "trailing_reclaim_gate": True,
    "trailing_reclaim_bars": 2,
    "trailing_reclaim_require_green": True,
    "trailing_reclaim_persist": True,
    "trailing_reclaim_auto_buy": True,
    "take_profit_splits": [
        {"gain_percent": 5.0, "size_percent": 25.0, "name": "TP1 +5% (25%)"},
        {"gain_percent": 10.0, "size_percent": 25.0, "name": "TP2 +10% (25%)"},
        {"gain_percent": 15.0, "size_percent": 25.0, "name": "TP3 +15% (25%)"},
    ],
}

REPORT = {"round": "RADAR-RM1-2545", "tests": {}, "overall": None}


def check(tname, cond, note=""):
    REPORT["tests"].setdefault(tname, {"checks": [], "pass": None})
    ok = bool(cond)
    REPORT["tests"][tname]["checks"].append(
        {"ok": ok, "note": str(note)[:300]})
    print(("  ✓ " if ok else "  ✗ ") + str(note)[:110], flush=True)
    return ok


def finish(tname):
    t = REPORT["tests"][tname]
    t["pass"] = all(c["ok"] for c in t["checks"])
    print(f"== {tname}: {'PASS' if t['pass'] else 'FAIL'}", flush=True)
    return t["pass"]


def load(w):
    return json.load(open(os.path.join(DATA, f"bnbusdt_{w}.json")))


def funnel(blob, trailing=None, live_close=None, exit_watch=False,
           fetch_bars=15000, corrupt_15m_close_to=None):
    calls = {"n": 0}

    def f1m():
        calls["n"] += 1
        return blob["1m"]

    c15 = blob["15m"]
    if corrupt_15m_close_to is not None:
        c15 = copy.deepcopy(c15)
        c15[-1] = {**c15[-1], "close": float(corrupt_15m_close_to),
                   "low": min(float(corrupt_15m_close_to), c15[-1]["low"])}
    r = asyncio.run(evaluate_rm1_hot_funnel(
        "BNBUSDT", c15, blob["1h"], blob["4h"], blob["1d"], blob["3d"],
        f1m, trailing, live_close=live_close, exit_watch=exit_watch,
        fetch_1m_bars=fetch_bars))
    return r, calls


# ===========================================================================
print("\n== T1: توافق الوضع القديم legacy_hh_hl_ema (بت-بت)")
src = open(os.path.join(HERE, "..", "app", "services", "radar_gates.py")).read()
orig_path = os.path.join(HERE, "..", "..", "liq-auto-v5.3", "work",
                         "app", "services", "radar_gates.py")
if not os.path.exists(orig_path):
    orig_path = os.path.join(HERE, "data", "radar_gates_LEGACY_ORIGINAL.py")
    import shutil
    if not os.path.exists(orig_path):
        raise SystemExit("نسخة القسم القديم المرجعية غير موجودة")
orig = open(orig_path).read()
check("T1", src.startswith(orig),
      f"القسم القديم بت-بت: أول {len(orig)} بايت من الملف الجديد == "
      f"الملف الأصلي حرفياً (md5 الأصل {hashlib.md5(orig.encode()).hexdigest()})")
check("T1", hashlib.md5(orig.encode()).hexdigest() == LEGACY_MD5,
      "بصمة المرجع الأصلي موثقة (20a658dc4f75696d0b064b5d7247fc21)")
blob = load("rsi_off_2021")
g1a = evaluate_gate1(blob["15m"], 226, None)
g1b = evaluate_gate1(blob["15m"], 226, None)
check("T1", g1a == g1b, f"evaluate_gate1 deterministic ({g1a['reason']})")
check("T1", set(g1a) >= {"passed", "last_high", "prev_high", "last_low",
                         "prev_low", "broke_structure", "reason", "pivots_count"},
      f"evaluate_gate1 عقد المخرجات كامل (pivots={g1a['pivots_count']})")
g2a = evaluate_gate2(blob["1h"], [50, 100, 200, 350, 500], "strict_full", None)
check("T1", {"passed", "ema_values", "reason"} <= set(g2a),
      f"evaluate_gate2 عقد المخرجات كامل ({g2a['reason']})")
finish("T1")

# ===========================================================================
print("\n== T2: القسم البارد — فشل البوابة 1 أو 2 ⇒ صفر جلب/حسابات")
g1 = evaluate_rm1_gate1_ll(blob["15m"], **RM1_LL_PARAMS)
lvl = g1["ll_level"]
r, c = funnel(blob, corrupt_15m_close_to=(lvl * 0.5) if lvl else 1.0,
              live_close=g1["close"])
check("T2", r["lane"]["evict"] == "broke_ll_gate",
      f"إغلاق 15m تحت ll_level ⇒ كسر البوابة 1 ({r['lane']['evict']})")
check("T2", c["n"] == 0 and not r["fetch_1m_used"],
      "fetch_1m_calls == 0 عند فشل البوابتين 1+2 (قاعدة توفير الموارد)")
gd = r["gates_detail"]
check("T2", all(gd.get(k, {}).get("computed") in (None, False)
                for k in ("gate3_rsi_hold", "gate4_macd_3d_1d",
                          "gate5_macd_4h_1h", "gate6_trf_p200")),
      "لا حسابات RSI/MACD/p200 لعملة باردة الفشل")
# فشل البوابة 2 فقط (close الحي تحت المتوسطات)
r2, c2 = funnel(blob, live_close=100.0)
check("T2", r2["lane"]["evict"] == "broke_ema_price_gate",
      f"close الحي تحت EMA ⇒ كسر البوابة 2 ({r2['lane']['evict']})")
check("T2", c2["n"] == 0, "fetch_1m_calls == 0 عند كسر EMA فقط")
finish("T2")

# ===========================================================================
print("\n== T3: البوابة 2 بلا ترتيب — EMA غير مرتبة والسعر فوقها")
closes = [102.0] * 250 + [101.6] * 20 + [101.2] * 20 + [100.8] * 20 + [100.4] * 10
c60 = [{"open_time": i * 3600000, "open": c, "high": c, "low": c,
        "close": c, "volume": 10.0} for i, c in enumerate(closes)]
g = evaluate_rm1_gate2_ema_price(c60, live_close=105.0)
check("T3", g["passed"] is True,
      f"السعر 105 فوق الثلاثة ⇒ passed (ema_50={g['ema_50']:.2f}, "
      f"ema_100={g['ema_100']:.2f}, ema_200={g['ema_200']:.2f})")
check("T3", not (g["ema_50"] > g["ema_100"] > g["ema_200"]),
      "المتوسطات غير مرتبة أصلاً (base=999 أعفاها من الترتيب)")
gbad = evaluate_rm1_gate2_ema_price(c60, live_close=100.1)
check("T3", gbad["passed"] is False and "close_below_ema" in gbad["reason"],
      f"سقوط السعر تحت المتوسطات ⇒ رفض مفهوم ({gbad['reason']})")
check("T3", g["reason"] == "price_above_all_emas",
      f"سبب القبول الحرفي: {g['reason']}")
finish("T3")


# ===========================================================================
print("\n== T4: الترتيب الموفّر — البوابة 3 (RSI) أولاً قبل الماكد")
blob4 = load("rsi_off_2021")
r4, c4 = funnel(blob4)
check("T4", r4["lane"]["evict"] is None,
      "البوابتان 1+2 محققتان — العملة تبقى بالحارة (لا طرد)")
check("T4", r4["gates_detail"]["gate3_rsi_hold"]["passed"] is False,
      "البوابة 3 مغلقة (لحظة 2021-02-17 14:00 قبل ولادة نافذة RSI 14:17)")
check("T4", c4["n"] == 0 and not r4["fetch_1m_used"],
      "fetch_1m_calls == 0 — لا جلب 1m عند فشل RSI")
check("T4", r4["gates_detail"]["gate4_macd_3d_1d"]["computed"] is False
      and r4["gates_detail"]["gate5_macd_4h_1h"]["computed"] is False
      and r4["gates_detail"]["gate6_trf_p200"]["computed"] is False,
      "لا ماكد 3D/1D ولا 4h/1h ولا p200 بعد فشل RSI (الترتيب الصارم)")
check("T4", r4["gates_detail"]["exit_macd_4h_1h"]["computed"] is True
      and r4["gates_detail"]["exit_macd_4h_1h"]["neg"] is False,
      "مراقبة الخروج §3أ قائمة من المصادر السريعة (MACDs غير سلبيين)")
finish("T4")

# ===========================================================================
print("\n== T5: اكتمال البوابات 1→6 ⇒ بث BUY (لحظة 2021-02-19 06:19 الحقيقية)")
blob5 = load("buy_2021")
r5, c5 = funnel(blob5)
check("T5", r5["buy_signal"] is True, "إشارة شراء BUY مبثوثة")
gd5 = r5["gates_detail"]
check("T5", GATES_KEYS <= set(gd5), "gates_detail يضم مفاتيح العقود الثمانية")
for k in ("gate1_ll", "gate2_ema_price", "gate3_rsi_hold",
          "gate4_macd_3d_1d", "gate5_macd_4h_1h", "gate6_trf_p200"):
    check("T5", gd5[k]["passed"] is True,
          f"{k} مُجتازة ({str(gd5[k]['reason'])[:40]})")
check("T5", gd5["gate3_rsi_hold"]["held_by_zz"] is True,
      "إشارة RSI ممسوكة حتى زقزاق (RSI-HOLD-ZZ1 داخل القمع الحي)")
check("T5", gd5["gate6_trf_p200"]["p200_upper"] is not None
      and gd5["gate6_trf_p200"]["close"] > gd5["gate6_trf_p200"]["p200_upper"],
      f"close {gd5['gate6_trf_p200']['close']} فوق p200_upper "
      f"{round(gd5['gate6_trf_p200']['p200_upper'], 3)}")
snap = r5.get("signal_snapshot") or {}
check("T5", snap.get("signal_type") == "BUY" and snap.get("timeframe") == "1m"
      and snap.get("strategy") == RM1_STRATEGY_LABEL,
      "signal_snapshot كامل (BUY · 1m · RADAR-RM1-2545)")
check("T5", abs(float(snap.get("price") or 0) - 260.9545) < 0.01,
      f"سعر اللقطة {snap.get('price')} = إغلاق شمعة الإشارة (الباك-تست دخل "
      f"عند 260.931 بالشمعة التالية)")
check("T5", r5.get("risk_profile") == RISK_PROFILE_SPEC,
      "risk_profile حرفياً كعقد الوثيقة (TP 25% @ +5/+10/+15 · تريلينق 10%)")
check("T5", r5["buy_candle_time"] is not None
      and blob5["1m"][0]["time"] <= r5["buy_candle_time"]
      <= blob5["1m"][-1]["time"], "شمعة ميلاد التتابع الأخضر داخل النافذة")
check("T5", c5["n"] == 1, "جلب 1m مرة واحدة بالضبط للمؤهل")
finish("T5")

# ===========================================================================
print("\n== T6: الطرد الفوري HOT→COLD")
r6a, _ = funnel(blob, corrupt_15m_close_to=(lvl * 0.5) if lvl else 1.0,
                live_close=g1["close"])
check("T6", r6a["lane"]["evict"] == "broke_ll_gate",
      "كسر البوابة 1 (إغلاق تحت ll_level) ⇒ broke_ll_gate")
r6b, _ = funnel(blob, live_close=100.0)
check("T6", r6b["lane"]["evict"] == "broke_ema_price_gate",
      "سقوط تحت EMA 50/100/200 ⇒ broke_ema_price_gate")
r6c, _ = funnel(blob, corrupt_15m_close_to=(lvl * 0.5) if lvl else 1.0,
                live_close=100.0)
check("T6", r6c["lane"]["evict"] == "broke_both",
      "كسر البوابتين معاً ⇒ broke_both")
# عملة حارة ببوابات سليمة لا تُطرد
check("T6", r5["lane"]["evict"] is None, "بوابات سليمة ⇒ لا طرد")
finish("T6")

# ===========================================================================
print("\n== T7: بوابة التريلينق الشرطية (TRAIL-RECLAIM-PERSIST1)")
# (أ) قفل فوق السعر كله ⇒ BUY ممنوع
st_lock_high = {"active": True, "locked": True, "ref_price": 400.0,
                "consec_green": 0, "ll_level_at_lock": None,
                "locked_at_ms": blob5["1m"][0]["time"] - 1}
r7a, _ = funnel(blob5, trailing=st_lock_high)
check("T7", r7a["buy_signal"] is False
      and r7a["gates_detail"]["gate5_macd_4h_1h"]["passed"] is True,
      "قفل تريلينق فوق السعر يمنع BUY رغم اكتمال البوابات 1→6")
check("T7", r7a["gates_detail"]["trailing_reclaim"]["locked"] is True,
      "الحالة: مقفل ينتظر شمعتين خضراوين فوق ref_price")
# (ب) خط تحت آخر صعود ⇒ شمعتان خضراوان تفكّان ثم BUY
st_lock_low = {"active": True, "locked": True, "ref_price": 255.0,
               "consec_green": 0, "ll_level_at_lock": None,
               "locked_at_ms": blob5["1m"][0]["time"] - 1}
r7b, _ = funnel(blob5, trailing=st_lock_low)
tr7 = r7b["gates_detail"]["trailing_reclaim"]
check("T7", tr7["locked"] is False and tr7["unlock_bar_time"] is not None,
      f"إغلاق شمعتين خضراوين فوق 255 ⇒ فك القفل عند {tr7['unlock_bar_time']}")
check("T7", r7b["buy_signal"] is True,
      "بعد فك القفل واكتمال البوابات ⇒ BUY مسموح (auto_buy)")
check("T7", r7b["buy_candle_time"] >= tr7["unlock_bar_time"],
      "ميلاد BUY لا يسبق لحظة فك القفل")
check("T7", r7b["trailing_state"]["locked"] is False,
      "الحالة المحدثة للثبات: unlocked")
# (ج) persist: عودة تحت الخط تعيد القفل فوراً (نفس النافذة)
_mk = lambda seq: [{"open_time": t * 60000, "open": o, "high": max(o, c),
                     "low": min(o, c), "close": c, "volume": 1.0}
                    for (t, o, c) in seq]
seq_a = ((0, 100.0, 99.0), (1, 99.5, 100.6), (2, 100.7, 101.0),
         (3, 101.2, 100.2))  # بار 3: إغلاق 100.2 تحت الخط ⇒ RELOCK
stp = {"active": True, "locked": True, "ref_price": 100.5,
       "consec_green": 0, "ll_level_at_lock": 50.0, "locked_at_ms": -1}
p7, ns7, d7 = evaluate_rm1_trailing_reclaim(stp, _mk(seq_a), ll_level=50.0)
check("T7", p7 is False and ns7["locked"] is True
      and d7["reason"] == "locked_waiting_2_green_above_ref",
      "العودة تحت ref_price تعيد القفل فوراً (persist=True)")
# (ج-2) بعد إعادة القفل: شمعتان خضراوان جديدتان تفكّان مجدداً
seq_b = seq_a + ((4, 100.3, 101.3), (5, 101.4, 101.9))
p7b, ns7b, d7b = evaluate_rm1_trailing_reclaim(stp, _mk(seq_b), ll_level=50.0)
check("T7", p7b is True and d7b["unlock_bar_time"] == 5 * 60000
      and ns7b["locked"] is False,
      "بعد إعادة القفل (بار 3): شمعتا 4+5 الخضراوان تفكّان من جديد")
# (د) LL جديد يلغي الخط نهائياً (ll_level_at_lock = المستوى الحي الفعلي)
_ll_now = r5["gates_detail"]["gate1_ll"]["ll_level"]
st_ll = {**st_lock_low, "ll_level_at_lock": _ll_now}
p7d, ns7d, d7d = evaluate_rm1_trailing_reclaim(
    st_ll, blob5["1m"], ll_level=123.45)
check("T7", p7d is True and ns7d.get("superseded_by") == "ll_level_change"
      and ns7d.get("active") is False,
      f"تكوّن مستوى LL جديد ({_ll_now} → 123.45) ⇒ إلغاء الخط (superseded_by_ll)")
check("T7", rm1_trailing_reclaim_defaults()["active"] is False,
      "العملة الجديدة بلا خروج تريلينقي سابق ⇒ بوابة محايدة")
finish("T7")

# ===========================================================================
print("\n== T8: إشارة الخروج SELL (MACD 4h/1h سلبيان دقيقتين)")
blob8 = load("sell_2025")
r8, _ = funnel(blob8)
check("T8", r8["sell_signal"] is True, "سلبيتان دقيقتان (15:04+15:05) ⇒ SELL")
snap8 = r8["signal_snapshot"]
check("T8", snap8["reason"] == "MACD_4H_1H_NEG_2M",
      "سبب الخروج الحرفي MACD_4H_1H_NEG_2M في اللقطة")
check("T8", r8["sell_candle_time"] == 1747062240000,
      "شمعة الإشارة = بداية الاندفاع السلبي 15:04 (dedup نفس الاندفاع)")
check("T8", snap8["signal_type"] == "SELL" and snap8["timeframe"] == "1m",
      "النوع SELL على فريم الدقيقة")
blob8p = load("sell_2025_pre")
r8p, _ = funnel(blob8p)
check("T8", r8p["sell_signal"] is False,
      "دقيقة سلبية واحدة (15:03) ⇒ لا بث SELL (يتطلب دقيقتين متتاليتين)")
finish("T8")

# ===========================================================================
REPORT["overall"] = all(t["pass"] for t in REPORT["tests"].values())
REPORT["contracts"] = {
    "gates_detail_keys": sorted(GATES_KEYS),
    "risk_profile_matches_spec": RM1_RISK_PROFILE == RISK_PROFILE_SPEC,
    "strategy_label": RM1_STRATEGY_LABEL,
    "timeframe": RM1_TIMEFRAME,
    "profiles": {"new": RM1_PROFILE, "legacy": LEGACY_PROFILE},
    "legacy_section_md5_bit_bit": LEGACY_MD5,
}
out = os.path.join(HERE, "VERIFY-RADAR-RM1-2545-RESULT.json")
json.dump(REPORT, open(out, "w"), ensure_ascii=False, indent=1)
print(f"\n{'=' * 60}\nOVERALL: {'PASS ✅' if REPORT['overall'] else 'FAIL ❌'} — {out}")
sys.exit(0 if REPORT["overall"] else 1)
