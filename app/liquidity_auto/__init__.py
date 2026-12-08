# app/liquidity_auto/__init__.py
"""✅ LIQ-FUTURES-24-7-MASTER — منظومة كاشف السيولة الخام G-S1 + اختبار الفيبو
+ التنفيذ الآلي 24/7 على Binance USD-M Futures Testnet (وحدة معزولة 100%).

قواعد الجولة الذهبية (غير قابلة للتفاوض):
  1. ZERO-BREAKAGE / ADDITIVE-ONLY:
     لا يُمس أي Endpoint أو جدول أو مكوّن قائم في /api/v1/radar/liquidity/*
     أو /api/v1/exec/* أو الشارت المركزي. كل الجديد تحت بادئة مستقلة
     /api/v1/liquidity-auto/* وقاعدة بيانات SQLite مستقلة تماماً
     (data/liquidity_auto.db — WAL) بجداول liq_auto_* / liq_retest_*.
  2. ZERO LOOKAHEAD — CAUSAL 100%:
     كل إشارة وكل دخول وكل تقييم يُحسب حصراً من الشموع المغلقة [0..i]،
     ولا تُحذف أي صفقة خاسرة بعد صدور إشارتها (Zero Survivorship Bias).
  3. التنفيذ الصارم على Binance Futures:
     CROSSED + أقصى رافعة متاحة (MAX/فل) + هامش $1 لكل صفقة +
     حارس انزلاق ±2% + TP/SL على نسبة حركة السعر نفسها.
  4. أمان مفاتيح الـ API:
     التشفير Fernet (AES) في قاعدة البيانات، ولا تُعاد API Secret
     للمتصفح إطلاقاً — القناع فقط (a8f3••••91cd).

الربط الوحيد بالكود القائم: 3 أسطر دفاعية في app/main.py داخل
try/except (انظر router.attach_liquidity_auto_lifecycle). قراءة أحداث
ماسح السيولة G-S1 والشموع تتم عبر استدعاءات HTTP داخلية للقراءة فقط
(http://127.0.0.1:8000 افتراضياً) — صفر تعديل على كود الماسح القديم.
"""

VERSION = "liq-futures-24-7-master-1.0.0"

__all__ = ["VERSION"]
