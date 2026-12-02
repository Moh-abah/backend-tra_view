# app/services/signal_freshness.py
"""✅ R70FIX9 — حارس قِدَم الإشارة: نافذة الشمعة التالية فقط (قرار المالك).

القاعدة (بند المالك الحرفي):
  الشرط الوحيد لتكون الإشارة حيّة أن يُنفَّذ بها في الشمعة التالية لشمعة
  ظهورها. تأخر شمعتين فأكثر = إبطال نهائي: لا تنفيذ، ولا عرض «صالحة»،
  ولا يعود النظام ينظر إليها.

لماذا هذا الحارس (حادثة PDDBUSDT — الأمر #33 · 2026-11-30):
  شمعة الإشارة S1 (لمسة فيبو 0.618 عند 83.76) بتاريخ 2026-11-22 04:15
  اكتُشفت متأخرة 2026-11-30 18:33:59 (8.60 يوم = 826 شمعة 15m) بعد أن
  ظلّت المحرك يشاهد الحالة «active» لها محجوبةً ببوابة السيولة
  (24h < 100K$)، فحين عبرت البوابة خُزنت الإشارة بشمعة اللمسة القديمة
  نفسها، فنفّذها المنفّذ التلقائي BUY MARKET عند 87.82 (+4.85% فوق
  مستوى الإشارة) خلال 9 ثوان من الاكتشاف — فتوسّعت مسافة الوقف المصمّمة
  2% إلى 6.53% فعلياً. الانحراف بين سعر التنفيذ ومستوى الإشارة يتناسب
  طردياً مع تأخر الاكتشاف (0.0س → −0.03% · 0.1س → +0.93% · 8.6س →
  +1.44% · 8.6 يوم → +4.85%) — والمنفّذ لم يكن يملك أي حارس للقدم.

نقاط الإمساك الأربع (دفاع في عمق — كل واحدة تكفي وحدها):
  1. المنفّذ التلقائي (exec_supervisor._autoexec_pulse): رفض قبل أي
     إنشاء أمر + تدوين exec_events «signal_stale_rejected».
  2. بوابة المخاطرة (exec_supervisor.risk_gate — البابة signal_freshness):
     كل أمر مصدره إشارة يُفحص قبل أي نداء بورصة — يحمي المسار اليدوي
     (X20) أيضاً لا التلقائي وحده.
  3. التنفيذ اليدوي (X20 POST /exec/signals/{id}/execute): رفض صريح 4xx
     قبل إنشاء أي صف أمر.
  4. الماسح (radar_supervisor): إبطال المتقادمة من المصدر كل نبضة
     (10 ثوان — _sweep_stale_signals) + الإشارة المولودة متقادمة
     (اكتشاف متأخر بشمعتين+ — حادثة PDDB بالضبط) تُخزَّن منذ ولادتها
     invalidated فلا تُبث أصلاً.

عمر الشمعة يُحسب بفريم الإشارة نفسه (حقل timeframe في radar_signals):
  age=0  → ما زلنا داخل شمعة الإشارة (اكتشاف لحظي — حالة JST/DODO)
  age=1  → الشمعة التالية لشمعة الإشارة (نافذة التنفيذ المشروعة الوحيدة)
  age≥2  → تأخر شمعتين فأكثر → الإشارة ميتة («إبطال عند تأخر شمعتين»)
  None   → تعذّر الحساب (فريم غير مدعوم/بيانات ناقصة) → تُعامل ميتة
           احتياطاً (أبواب مغلقة: ما لا نعرف عمره لا ننفّذه).
"""
from __future__ import annotations

import time
from typing import Optional, Tuple

from app.services.candle_store import TIMEFRAME_MS

# نافذة الصلاحية: شمعة الإشارة (0) + الشمعة التالية (1) فقط.
SIGNAL_MAX_CANDLE_LAG = 1


def tf_ms_safe(timeframe) -> Optional[int]:
    """مدة الفريم بالمللي ثانية — أو None إن لم يكن مدعوماً."""
    if not timeframe:
        return None
    return TIMEFRAME_MS.get(str(timeframe))


def signal_candle_age(signal_candle_time_ms, timeframe,
                      now_ms: Optional[int] = None) -> Optional[int]:
    """عدد الشموع المنقضية منذ شمعة الإشارة بفريم الإشارة نفسه.

    العدّ = كم حدود شمعة (open) عبرنا منذ فتح شمعة الإشارة:
      age=0 نفس الشمعة · age=1 الشمعة التالية (النافذة) · age≥2 متقادمة.
    None = تعذّر الحساب (فريم غير مدعوم أو وقت شمعة غير صالح).
    """
    step = tf_ms_safe(timeframe)
    try:
        candle = int(signal_candle_time_ms or 0)
    except (TypeError, ValueError):
        return None
    if step is None or candle <= 0:
        return None
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    if now <= candle:
        return 0  # داخل شمعة الإشارة نفسها (أو ساعة خادم متأخرة قليلاً)
    return int((now - candle) // step)


def signal_is_fresh(signal_candle_time_ms, timeframe,
                    now_ms: Optional[int] = None) -> Tuple[bool, Optional[int]]:
    """(صالحة للتنفيذ؟, عمر الشموع) — فشل الحساب = غير صالحة (أبواب مغلقة)."""
    age = signal_candle_age(signal_candle_time_ms, timeframe, now_ms)
    fresh = age is not None and age <= SIGNAL_MAX_CANDLE_LAG
    return fresh, age
