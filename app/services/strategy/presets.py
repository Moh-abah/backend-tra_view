# =============================================================================
# ✅ الجولة 12 — قوالب الاستراتيجيات الرسمية (presets)
# =============================================================================
# 🔒 قفل قوالب الخماسي المعتمد (GOLDEN PRESETS LOCK — 2026-12-30):
#    ⛔ ممنوع تعديل معاملات قوالب الخماسي المعتمد (TITAN-OMEGA_5A · TITAN-OMEGA-RSI3D
#       · TITAN-OMEGA-DUAL · RM1-OMEGA V2 · SCALP-OMEGA 3/4 · SCALP-OMEGA 5/4)
#       بدون أمر صريح من المالك؛ يجب أن تطابق live_registry.py و golden_baseline_65.json
#       بدقة 0.0000% انحراف. للتحقق: python verify_golden_5_strategies.py
# =============================================================================
# المصدر: حمولة البطل المُثبَّتة بحيا من الواجهة (backtest1/run → backtest/run):
#   ZigZag HL v2 — ZERO FEE · BTCUSDT · 1h · دخول قاع زيجزاق مؤكد أعلى من سابقه
#   (Higher Low Structure) · الخروج عند تأكيد قمة · SL 2% · عمولة 0.
#
# ملاحظات مثبتة بهذا التشغيل (العقد):
#   - ✅ R58 — في وضع percentage أصبحت القيمة نسبة مئوية حقيقية: رأس المال
#     الكامل = 100 (كانت 1.0 كسراً — نفس السلوك تماماً، صيغة جديدة بلا لبس
#     «1%» في الواجهة = 1 فعلاً).
#   - الشكل الصحيح للدمج المنطقي: {"type": "and", "conditions": [...]}
#     وليس {"type":"composite","logic":"and"} (الآن يُوحَّد تلقائياً مع تحذير،
#     وأي شكل غير معروف يُرفض برسالة واضحة).
#   - fill_model: "next_open" (الافتراضي — نفس سلوك الإصدارات السابقة، أعاد
#     10 صفقات · −1.86% على حمولة البطل) أو "signal_close" (تنفيذ عند إغلاق
#     شمعة الإشارة — أقرب لمحاكاة الواجهة المحلية التي أعطت ~+112%).
#   - ✅ الجولة 13 — إبادة العمولة (سياسة Zero-Fee): لا عمولة ولا انزلاق في النظام نهائياً.
#     الحقلان commission_rate و slippage_percent deprecated — غيابهما أو 0 يُقبل بصمت،
#     وأي قيمة > 0 تُرفض بـ 422 برسالة عربية صريحة (لا تطبيق صامت إطلاقاً).
#   - ✅ الجولة 13 — عقد الدقة المتناهية: بلا أي تقريب (float64 كاملة)،
#     price_delta_pct = (exit − entry) / entry × 100 × direction،
#     result_pct = price_delta_pct، pnl = (exit − entry) × units × direction − 0،
#     total_pnl_percent = Σpnl / initial_capital × 100، تسامح math_audit = 1e-9.
# =============================================================================

from typing import Any, Dict, List

__all__ = ["CHAMPION_ZIGZAG_HL_V2", "ZLF_TRIPLE_SIGNAL", "ZLF_E2E_TRIPLE_SIGNAL",
           "ZLF_E2E_TRENDY_TRIPLE_SIGNAL", "ZLF_E2E_BLAZING_QUINT_SIGNAL",
           "TRENDY_MACDIZED", "BLAZING_MACDIZED",
           "TRENDY_MACDIZED_RSI_LIGHT", "BLAZING_MACDIZED_RSI_LIGHT",
           "RSI_LIGHT_INSTANCES", "ZLF_ALMIGHTY_QUANTUM_EMA_TRIPLE_SIGNAL",
           "QMOM1_TRIPLE_SIGNAL", "APEX_SNIPER_V1", "AEGIS_TITAN_V1", "TITAN_PRIME_V1", "RM1_V2_LIVE_CHAMPION",
           "RM1_OMEGA_V1", "RM1_OMEGA_V2", "get_presets", "PRESET_NOTES"]


CHAMPION_ZIGZAG_HL_V2: Dict[str, Any] = {
    "name": "ZigZag HL v2 — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZigZag HL v2",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_channels",
                "type": "support_resistance",
                "params": {"length": 100},
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "Higher Low Structure",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_channels:zz_pivot_low",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_channels:zz_pivot_low",
                            "right_value": "indicator:zigzag_channels:zz_prev_pivot_low",
                        },
                    ],
                },
                "position_side": "long",
                "weight": 1,
                "enabled": True,
            }
        ],
        "exit_rules": [
            {
                "name": "Confirmed Top",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_channels:zz_pivot_high",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}

# =============================================================================
# ✅ الجولة 13.2 — الاستراتيجية الواحدة بثلاث إشارات دخول (ZLF v13.2)
# =============================================================================
# المصدر: صور المستخدم الثلاث — إعادة تعريف الإشارات الثلاث حرفياً حسب النص
# المصدَّق من المستخدم (المصفوفة المصادقة من ثلاث جهات: قراءة الوكيلين +
# تصديق المستخدم). هذه رقعة v13.2 — عقد Round 13.0 (Zero-Fee والدقة) لم يُلمس.
#
# القرار الحرفي للمستخدم: «هي تعتبر ثلاث اشارات وكل اشاره تعتبر اشاره دخول —
#  استراتيجية واحدة وثلاث شروط دخول» + «اذا اجت اشاره واحد نعرف ان النظام دخل
#  عبر الاشاره واحد...» (كل صفقة تحمل اسم إشارتها في decision_reason).
#
# البنية (المصفوفة المصادقة):
#   R (المرجع) = الشمعة صاحبة أكبر حجم في النافذة [i−liq_lookback, i−1]
#     بشرط أنها حمراء (close<open) — «أكبر بار سيولة أحمر حجمًا».
#     أكبر شمعة خضراء → لا مرجع (state 0) · لا مرجع → state 0.
#   ref_high = أعلى high لشمعة حمراء داخل النافذة نفسه — محور الاختراق الموحد.
#   G (شمعة الإشارة) = خضراء (close>open) + شرطان مشتركان:
#     1) الانطلاقة: low_G ≥ price(0.382) لآخر ساق مؤكدة (أي اتجاه) —
#        خط 0.618 بمقياس المستخدم (0 عند نهاية المسار) = price(0.382) بالمحرك.
#     2) هيمنة الخضراء: volume_G > حجم كل الشموع الخضراء الواقعة حصرياً بين R وG.
#
# الإشارات الثلاث (تقسيم كامل بعلاقة الحجم مع الحمراء — لا بالإغلاق):
#   S1 — الحالة الأولى: high_G > ref_high  و  volume_G > volume_R
#   S2 — الحالة الثانية: high_G > ref_high  و  volume_G ≤ volume_R
#        («ويبرغم عندها لفل حجم سيولتها من شمعة أكبر بار سيولة أحمر حجمًا»)
#   S3 — الحالة الثالثة: high_G ≤ ref_high  و  volume_G > volume_R
#   الرابعة (لا اختراق + حجم أقل) = لا إشارة عمداً (ضوضاء).
#
# الدخول = عند شمعة الإشارة نفسها (الحدث = الدخول؛ تقييم عند الإغلاق وتنفيذ
#   عند افتتاح التالية — next_open) على أي اتجاه للساق (أُلغي اشتراط الصاعدة —
#   الصورة الثالثة على ساق هابطة). خطة بديلة وحيدة: إن لم تكن الساق مؤكدة لحظة
#   الحدث → أول شمعة تحقق الانطلاقة خلال liq_arm_bars (FIFO).
# SFP = إشارة رابعة اختيارية مطفأة افتراضياً (liq_sfp_signals=false) — لا تلوث
#   decision_reason إطلاقاً في الإعداد المعتمد.
#
# الخروج: افتراضي مؤقت (provisional) — انقلاب الساق إلى هابطة (تأكيد قمة،
#   نفس روح البطل) + SL 2% · خيار مقترح من الصور نفسها (هدف = قمة الحركة
#   الحمراء) — القرار النهائي للمستخدم.
# =============================================================================

ZLF_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ZLF — ZigZag Liquidity Fib · 3 Entry Signals — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF — ZigZag Liquidity Fibonacci (3 Entry Signals)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib",
                "type": "support_resistance",
                "params": {
                    # ✅ الجولة 19 (ROUND19): زقزاق TradingView/MT4 الكلاسيكي —
                    # الأطراف على القصوى الحقيقية (high/low) بعتبة انحراف نسبية —
                    # مطابقة شكل TV (طلب صاحب القرار — إثبات التشخيص:
                    # verify/ROUND19-DIAGNOSIS.py). الوضع القديم luxalgo
                    # متاح بمعامل mode="luxalgo" (توافق رجعي، غير مستخدم هنا).
                    "mode": "tradingview",
                    "depth": 12,          # نافذة القصوى حول الطرف (TV الافتراضي)
                    "deviation": 20,      # وحدات TV (أعشار المئة) ⇒ 2.0% انعكاس أدنى
                    "backstep": 3,        # TV الافتراضي
                    "length": 100,        # للوضع luxalgo الاحتياطي فقط — لا يأثر TV
                    "touch_level": 0.618,
                    # ✅ ROUND21-v2 (2026-11-03): 20 → 240 — نافذة المرجع 4 ساعات
                    # على فريم الدقيقة (إعداد البطل المُختبَر من المستخدم نفسه).
                    # الفحص الجنائي المشترك أثبت أن 20 تولّد «اختراقات» شكلية على
                    # قمم حمراء محلية عمرها دقيقتان (S2 @ 0.585 على 13:16 ضد
                    # ref_high=0.583) بينما 240 تمنعها (ref_high=0.599). القيمة
                    # قابلة للتجاوز صراحةً (إعدادات الاستراتيجية أو معاملات الاستعلام).
                    "liq_lookback": 240,
                    "liq_signals": True,
                    "liq_arm_bars": 60,
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "S1 · الحالة الأولى: اختراق قمة الحمراء بحجم أكبر (Breakout + Higher Volume)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib:zzf_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "S2 · الحالة الثانية: اختراق قمة الحمراء بحجم أقل (Breakout + Lower Volume) — «ويبرغم عندها لفل حجم سيولتها»",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib:zzf_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "S3 · الحالة الثالثة: رفض بلا اختراق بحجم أكبر (No Break + Higher Volume)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib:zzf_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "تأكيد قمة — انقلاب الساق إلى هابطة (Confirmed Top → Down Leg) · افتراضي مؤقت provisional",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib:zzf_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ الجولة 22 (ROUND22) — ZLF-End-To-End — الاستراتيجية الجديدة المنفصلة
# =============================================================================
# صاحب القرار: «اكتب نسخة بدون أن تعدل على النظام الحالي — استنسخها في محرك
# منفصل اسمه ZLF-End-To-End، وإشاراتها تظهر باسم مختلف، وكل شيء حاليا يبقى
# كما هو — هذه استراتيجية جديدة». هذا القالب يعتمد:
#   - المؤشر المنفصل: zigzag_fib_e2e (overlays_zlf_e2e.py — ملف مستقل)
#   - النطاق يُعتمد لحظة ظهور الزقزاق (لا نافذة منزلقة بعدد شموع إطلاقاً)
#   - R = أكبر حمراء حجماً في ساق النطاق (قمة هي خط الاختراق وحجمها المرجع)
#   - S1 اختراق∧حجم أكبر · S2 اختراق∧حجم أقل أو مساوٍ · S3 رفض∧حجم أكبر
#   - الدخول بشمعة الإشارة نفسها (next_open) — لا خطة بديلة (النطاق لا يوجد
#     قبل ظهور الزقزاق)
#   - الخروج: انقلاب النطاق إلى هابطة (zzfe_dir < 0) + SL 2% (نفس روح البطل)
# أسماء الإشارات في decision_reason تحمل «ZLF-E2E» لتمييزها عن محرك ZLF الأصلي.
ZLF_E2E_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ZLF-End-To-End — ZigZag Liquidity Fib (Range-anchored) · 3 Entry Signals — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF-End-To-End (3 Entry Signals — Range-anchored)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل (luxalgo length=100):
                    # تأكيد الزقزاق بعد 100 شمعة = لحظة «ظهور الزقزاق» المتأخرة
                    # التي بُنيت عليها المواصفة (قمة 15:14 → قاع 15:28 → ظهور 17:08).
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "ZLF-E2E S1 · الحالة الأولى: الاختراق الكامل المؤكد (اختراق قمة الحمراء بحجم أكبر)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e:zzfe_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E S2 · الحالة الثانية: الاختراق بدون هيمنة الحجم على الحمراء (اختراق القمة وحجم أقل أو مساوٍ) — «ويبرغم عندها لفل حجم سيولتها»",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e:zzfe_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E S3 · الحالة الثالثة: الامتصاص قبل الاختراق (بلا اختراق للقمة وحجم أكبر)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e:zzfe_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ZLF-E2E · تأكيد قمة — انقلاب النطاق إلى هابطة (نطاق جديد قمة→قاع) · افتراضي مؤقت provisional",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib_e2e:zzfe_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ الجولة 32 (ROUND32) — ZLF-End-To-End-Trendy — «الزقزاق البطل e2e الترنديه»
# =============================================================================
# أمر صاحب القرار: «نريد نسوّي استنساخ لاستراتيجيتنا زقزاق e2e نفسها التي فيها
# النطاق ونضع فوقها إضافة الترند — الباك اند هو من يحسبها — والترند يرسل
# إحداثياته للباك اند ويُحسب الإشارة بناء عليه — والترند مؤشر يُضاف إلى قائمة
# المؤشرات ويكون ضمن شروط الاستراتيجية — بمحرك معزول منفصل للباك تست وللشارت
# الحي — والاعدادات ثلاث ترندات 7 و 15 و 25 بحيث لا تُكتب الأرقام داخل الكود
# ونكون قادرين على استخدام القالب وتغيير الأرقام حتى إضافة ترند رابع 30».
#
# هذا القالب يعتمد:
#   - المحرك المعزول: zigzag_fib_e2e_trendy (overlays_zlf_e2e_trendy.py — ملف
#     مستقل: E2E حرفياً + بوابة الترند) والمؤشر المستقل trend_fractal
#     (trend_fractals.py — وفاء سكربت Auto Trendline [DojiEmoji] حرفياً).
#   - ✅ الأرقام قالبية بالكامل: trend_periods=[7,15,25] هنا في القالب —
#     إضافة ترند رابع 30 = تعديل هذه القائمة فقط ("trend_periods": [7,15,25,30])
#     بلا أي كود. صيغة الإجماع majority = أكثر من النصف (2 من 3).
#   - البوابة ضمن شروط الاستراتيجية صراحةً: كل قاعدة دخول = شرط مركّب AND
#     (إشارة الدخول بعد بوابة المحرك ∧ ind_zzfet_trend_ok > 0).
#   - الشفافية الكاملة: ind_zzfet_entry_raw_* (الخام) و ind_zzfet_entry_blocked_*
#     (الخام الذي منعه الترند) بجانب ind_zzfet_entry_* (المعتمد).
#   - الخروج كما في E2E حرفياً (انقلاب النطاق zzfet_dir < 0 + SL القالب).
ZLF_E2E_TRENDY_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ZLF-End-To-End-Trendy — الزقزاق البطل e2e الترنديه · 3 Entry Signals — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF-End-To-End-Trendy (3 Entry Signals — Range-anchored + Trend gate)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — كما في E2E حرفياً
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                    # ✅✅ ROUND32 — قوالب الترند (الأرقام هنا لا في الكود):
                    # غيّرها/أضف ترنداً رابعاً 30 أو خامساً 50 بحرية — المحرك
                    # عام على القائمة. trend_confirm: majority|all|any|رقم.
                    # trend_gate: الإشارات المبوّبة (s1/s2/s3) أو "none" للتعطيل.
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "ZLF-E2E-Trendy S1 · الحالة الأولى: الاختراق الكامل المؤكد + موافقة الترند (7/15/25)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_entry_s1",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy S2 · الحالة الثانية: الاختراق بدون هيمنة الحجم («ويبرغم عندها لفل حجم سيولتها») + موافقة الترند (7/15/25)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_entry_s2",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy S3 · الحالة الثالثة: الامتصاص قبل الاختراق + موافقة الترند (7/15/25)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_entry_s3",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ZLF-E2E-Trendy · تأكيد قمة — انقلاب النطاق إلى هابطة (نطاق جديد قمة→قاع) · افتراضي مؤقت provisional",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib_e2e_trendy:zzfet_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ QUANTUM1 — ZLF-End-To-End-Trendy-Quantum — «الاستراتيجية الترندية الكمومية»
# =============================================================================
# مواصفة صاحب القرار: الترندية بحذافيرها + بوابة المنطقة الكمومية فوق إشارات
# الدخول: زقزاق مؤكد HH+HL (قمة أعلى + قاع أعلى) يفتح منطقة الدخول المسموحة،
# وLL+LH (قمة أدنى + قاع أدنى) يغلقها ويُخرج أي صفقة مفتوحة (next_open).
#
# هذا القالب يعتمد:
#   - المحرك المعزول: zigzag_fib_e2e_trendy_quantum (overlays_zlf_e2e_trendy_quantum.py
#     — طبقة فوق المحرك الترندي نفسه: أعمدة الترندية zzfet_* تُمرَّر بت-بت
#     + أعمدة الكمومية zzfetq_* — 109 أعمدة لكل شمعة: بيانات الرسم الكاملة
#     كما كانت الترندية ترجعها + بيانات الكمومية نفسها).
#   - ✅ الأرقام قالبية بالكامل: trend_periods=[7,15,25] وzone_gate=[s1,s2,s3]
#     هنا في القالب — لا أرقام داخل أي كود.
#   - الشفافية الرباعية الكاملة: entry_raw_* (خام) / entry_blocked_* (منعه
#     الترند) / entry_zblocked_* (منعته المنطقة) / entry_* (النهائي).
#   - الخروج: خروج المنطقة الكمومية LL+LH (zone_exit — أي صفقة مفتوحة تخرج
#     next_open) + SL القالب.
ZLF_E2E_TRENDY_QUANTUM_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ZLF-End-To-End-Trendy-Quantum — الاستراتيجية الترندية الكمومية · 3 Entry Signals — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF-End-To-End-Trendy-Quantum (3 Entry Signals — Trend+Zone gated)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy_quantum",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — كما في الترندية حرفياً
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                    # ✅ قوالب الترند (الأرقام هنا لا في الكود)
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                    # ✅ QUANTUM1 — قالب المنطقة: الأنواع المبوّبة بالمنطقة
                    # (s1/s2/s3 أو "none" لتعطيل بوابة الدخول — البيانات تبقى).
                    "zone_gate": ["s1", "s2", "s3"],
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "ZLF-E2E-Trendy-Quantum S1 · الاختراق الكامل المؤكد + الترند (7/15/25) + المنطقة الكمومية (HH+HL)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum:zzfetq_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy-Quantum S2 · الاختراق بدون هيمنة الحجم («ويبرغم عندها لفل حجم سيولتها») + الترند + المنطقة الكمومية (HH+HL)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum:zzfetq_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy-Quantum S3 · الامتصاص قبل الاختراق + الترند + المنطقة الكمومية (HH+HL)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum:zzfetq_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ZLF-E2E-Trendy-Quantum · خروج المنطقة الكمومية — LL+LH (أي صفقة مفتوحة يجب أن تخرج)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum:zzfetq_zone_exit",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ QUANTUMEMA1 — ZLF-End-To-End-Trendy-Quantum-EMA — «الاستراتيجية الترندية
# الكمومية المتوسطة المتحركة الأسية»
# =============================================================================
# مواصفة صاحب القرار: استنساخ كامل من «الاستراتيجية الترندية الكمومية» +
# **بوابة ثانية جوار بوابة المنطقة** (قمّة أعلى من قمّة + قاع أعلى من قاع
# HH+HL): الشرط الثاني للمنطقة المسموحة أن يتخطى السعر المتوسطات الستة
# لأعلى بترتيب تنازلي تحت السعر — EMA 21 أولاً ثم EMA 50 ثم EMA 100 ثم
# EMA 200 ثم EMA 350 ثم أسفلهم جميعاً EMA 500 — والمتوسطات تُحسب على
# فريم الساعة (resolution «60» دائماً في الافتراضي — قابل للتخصيص من
# الواجهة) عبر نواة MTF EMA (MTFEMA1 — سكربت Pine بحذافيره بلا استشراف).
#
# هذا القالب يعتمد:
#   - المحرك المعزول: zigzag_fib_e2e_trendy_quantum_ema
#     (overlays_zlf_e2e_trendy_quantum_ema.py — طبقة فوق المحرك الكمي نفسه:
#     أعمدة الكمومية zzfetq_* والترندية zzfet_* تُمرَّر بت-بت + الخطوط الستة
#     zzfetqe_ema_* وحالة الرصة والشفافية entry_eblocked — كل بيانات
#     الكمومية بحذافيرها + بيانات EMA الجديدة).
#   - ✅ الأرقام قالبية بالكامل: trend_periods=[7,15,25] وzone_gate=[s1,s2,s3]
#     وema_lengths=[21,50,100,200,350,500] وema_resolution=«60» وema_gate=
#     [s1,s2,s3] هنا في القالب — لا أرقام داخل أي كود.
#   - الخروج: خروج المنطقة الكمومية LL+LH (zone_exit — أي صفقة مفتوحة تخرج
#     next_open) + SL القالب — كما في الكمومية حرفياً.
ZLF_E2E_TRENDY_QUANTUM_EMA_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ZLF-End-To-End-Trendy-Quantum-EMA — الاستراتيجية الترندية الكمومية المتوسطة المتحركة الأسية · 3 Entry Signals — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF-End-To-End-Trendy-Quantum-EMA (3 Entry Signals — Trend+Zone+EMA-stack gated)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy_quantum_ema",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — كما في الكمومية حرفياً
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                    # ✅ قوالب الترند (الأرقام هنا لا في الكود)
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                    # ✅ QUANTUM1 — قالب المنطقة (كما في الكمومية حرفياً)
                    "zone_gate": ["s1", "s2", "s3"],
                    # ✅ QUANTUMEMA1 — قالب EMA الستة على فريم الساعة:
                    # رصة تنازلية تحت السعر (EMA21 أعلى ← EMA500 أسفل) —
                    # فريم الحساب «60» (ساعة) دائماً في الافتراضي (قرار
                    # صاحب القرار) وقابل للتخصيص من الواجهة.
                    "ema_lengths": [21, 50, 100, 200, 350, 500],
                    "ema_resolution": "60",
                    "ema_source": "close",
                    "ema_offset": 0,
                    # الأنواع المبوّبة برصة EMA (أو "none" لتعطيل البوابة —
                    # بيانات الرصة والخطوط تبقى محسوبة ومُرجعة).
                    "ema_gate": ["s1", "s2", "s3"],
                    # ✅ EMAGATE-UNIFIED — الرصة الهرمية الموحدة (الشروط السبعة)
                    # صريحة في القالب (تُركّب/تُعدّل/تُحذف من الواجهة).
                    "ema_stack_mode": "hierarchical",
                    "ema_stack_base": 21,
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "ZLF-E2E-Trendy-Quantum-EMA S1 · الاختراق الكامل المؤكد + الترند (7/15/25) + المنطقة الكمومية (HH+HL) + رصة EMA الستة على الساعة",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy-Quantum-EMA S2 · الاختراق بدون هيمنة الحجم + الترند + المنطقة الكمومية (HH+HL) + رصة EMA الستة على الساعة",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Trendy-Quantum-EMA S3 · الامتصاص قبل الاختراق + الترند + المنطقة الكمومية (HH+HL) + رصة EMA الستة على الساعة",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ZLF-E2E-Trendy-Quantum-EMA · خروج المنطقة الكمومية — LL+LH (أي صفقة مفتوحة يجب أن تخرج)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_zone_exit",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# 👑 ALMIGHTY1 — «الاستراتيجية الجبّارة» — ZLF-End-To-End-Trendy-Quantum-EMA
# (نسخة البطولة A226 — من بحث EMA-SEARCH)
# =============================================================================
# أمر صاحب القرار (2026-11-17): «اكتب تكوين الاستراتيجية الجبّارة بتكوينها
# وإعدادها كامل في قالب الاستراتيجيات مع وصفها الكامل والنتائج والفريم
# التي تدعمه بطلاقة».
#
# أصل التكوين: بحث EMA-SEARCH — 7 مراحل · 77 تجربة معزولة العمليات على
# سيرفر الإنتاج الحي (SOLUSDT · 15m · كامل التاريخ 2020-03-16 → 2026-11-17
# · 219,657 شمعة) — انطلاقًا من قالب المستخدم #10000439 (+820.44%) ووصولًا
# إلى المهمة الحية #10000493 (+9402.449654% · تطابق بت-بت مع النسخة
# المحلية المعزولة).
#
# الفروقات الثلاثة عن القالب الأم (ZLF_E2E_TRENDY_QUANTUM_EMA_TRIPLE_SIGNAL
# أعلاه — عزو نظيف، بُعد واحد لكل تجربة):
#   1) length: 100 → 226 — «عيار رادار الزقزاق»: يرصد الموجات الكبرى فقط
#      (~80 موجة عملاقة في 6 سنوات بدل 139 متوسطة). أعلى بُعد منفرد
#      تأثيرًا (820% → 5528% وحده). خريطة الزقزاق مصدر كل شيء: مستويات
#      الاختراق (الدخول) وبنية HH+HL/LL+LH (فتح/إغلاق المنطقة =
#      الدخول والخروج معًا) — فتغييره يمسّ الدخول والخروج عبر حجم
#      الموجة المرسومة (الرابحة تركض أطول · الخروج لاحقًا).
#   2) ema_lengths: حذف خط EMA-21 (كان [21,50,100,200,350,500]) — نقص
#      شرط «close > EMA21» من رصة الدخول: أسرع خط (يقف على ظهر السعر)
#      كان يُغلق بوابة الرصة عند كل تراجعة تنفس صغيرة فتُمنع الصفقة
#      الرابحة من الولادة؛ بدونه يبقى الدخول متاحًا خلال التراجعات
#      الصغيرة (فلتر دخول فقط — منطق الخروج لا يقرأ الرصة أبدًا).
#      ملاحظة مثبتة: خط EMA-200 خامل فعليًا في هذا التكوين (حذفه لا
#      يغيّر شيئًا) — أُبقي بحذافيره.
#   3) zone_gate: ["s1","s2","s3"] → ["s1"] — فحص «المنطقة مفتوحة»
#      (HH+HL) يُشترط على إشارة s1 (الاختراق الكامل) فقط؛ s2 و s3
#      يدخلان بلا فحص المنطقة (توزيع بوابة دخول — zone_exit يشتغل
#      دائمًا غير مبالٍ بالبوابة).
#
# الخروج لم يُلمس في أي تجربة من الـ77: باب واحد منذ اليوم الأول —
# zone_exit (إغلاق المنطقة ببنية LL+LH) — لا SL ولا TP ولا trailing
# (حقول الجذر الثلاثة غير مُرسَلة إطلاقًا — None = غير مقدَّم).
# إدارة رأس المال: 300$ · 3 مراكز · تراكم مضاعف (multi_position) ·
# عمولة وانزلاق صفر · تنفيذ next_open.
ZLF_ALMIGHTY_QUANTUM_EMA_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "ALMIGHTY — الاستراتيجية الجبّارة · ZLF-End-To-End-Trendy-Quantum-EMA (A226 Championship) · 3 Entry Signals — ZERO FEE",
    "timeframe": "15m",
    "market": "crypto",
    "symbols": ["SOLUSDT"],
    "strategy_config": {
        "name": "ALMIGHTY — الاستراتيجية الجبّارة (A226: 3 Entry Signals — Trend + Zone[s1]-gated + EMA-stack[5]-gated)",
        "version": "1.0.0",
        "description": "نسخة البطولة A226 من الاستراتيجية الترندية الكمومية المتوسطة المتحركة الأسية: "
                       "ثلاث إشارات دخول (s1 الاختراق الكامل بحجم مهيمن · s2 اختراق بلا هيمنة حجم · "
                       "s3 امتصاص) فوق بوابة ترند قالبية (7/15/25 majority) + بوابة منطقة كمومية "
                       "HH+HL مُشترطة على s1 فقط + رصة خمسة متوسطات EMA على فريم الساعة "
                       "(50>100>200>350>500 تنازليًا تحت السعر — بلا خط 21). الخروج باب واحد: "
                       "إغلاق المنطقة ببنية LL+LH (zone_exit) — بلا SL/TP/trailing.",
        "base_timeframe": "15m",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy_quantum_ema",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — كما في الكمومية حرفياً
                    "mode": "luxalgo",
                    # 👑 A226 — عيار رادار الموجات الكبرى (كان 100)
                    "length": 226,
                    "touch_level": 0.618,
                    # ✅ قوالب الترند (الأرقام هنا لا في الكود)
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                    # 👑 A226 — بوابة المنطقة على الاختراق الكامل s1 فقط
                    "zone_gate": ["s1"],
                    # 👑 A226 — رصة خمسة خطوط (حُذف خط 21 الأسرع):
                    # بلا شرط close>EMA21 تولد الرابحة خلال تراجعات التنفس
                    "ema_lengths": [50, 100, 200, 350, 500],
                    "ema_resolution": "60",
                    "ema_source": "close",
                    "ema_offset": 0,
                    "ema_gate": ["s1", "s2", "s3"],
                    # ✅ EMAGATE-UNIFIED — الرصة الهرمية الموحدة (الشروط السبعة)
                    # صريحة في القالب (تُركّب/تُعدّل/تُحذف من الواجهة).
                    "ema_stack_mode": "hierarchical",
                    "ema_stack_base": 21,
                },
                "enabled": True,
                "timeframe": "15m",
            }
        ],
        "entry_rules": [
            {
                "name": "ALMIGHTY S1 · الاختراق الكامل المؤكد + الترند (7/15/25) + المنطقة الكمومية (HH+HL · بوابة s1 فقط) + رصة EMA الخمسة على الساعة",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "ALMIGHTY S2 · الاختراق بدون هيمنة الحجم + الترند + رصة EMA الخمسة على الساعة (بلا فحص المنطقة)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "ALMIGHTY S3 · الامتصاص قبل الاختراق + الترند + رصة EMA الخمسة على الساعة (بلا فحص المنطقة)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ALMIGHTY · خروج المنطقة الكمومية — LL+LH (أي صفقة مفتوحة يجب أن تخرج · الباب الوحيد)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_zone_exit",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 300,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 3,
    "compounding": True,
    "multi_position_compounding": True,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# 🔥 QMOM1 — «كموميه الزخم الاولى» — ZLF-End-To-End-Trendy-Quantum-EMA-Mom
# (بوابة الشروط المرنة للموشرات متعددة الفريمات فوق الكمومية-EMA)
# =============================================================================
# أمر صاحب القرار (2026-11-18): «سنقوم باضافه بوابه جديده للشروط وتكون مرنه
#   وقابله للتعديل والاضافه ع اي استراتيجيه ... ونسوي من
#   ZLF-End-To-End-Trendy-Quantum-EMA نسخه باسم: كموميه الزخم الاولى».
#
# الأساس: تكوين المحرك الافتراضي المعتمد (ملاحظتا صاحب القرار 2026-11-19:
#   «اجعله ع الديفولت 100» + «اذكر ema_lengths كاملة مع الجديدة»):
#   length=100 (الديفولت) + رصة الستة الكاملة [21,50,100,200,350,500]
#   مع EMA21 الجديدة (قمة السلّم — زوج 21>50 هو الشرط 2) — مطابقة تماماً
#   للحمولة المرجعية الموثقة #10000604 (التحقق الحي #10000617: بوابة الزخم
#   46 خام → 11 نهائي → 35 محجوب بت-بت) + بوابة الزخم بالشروط الأربعة المطلوبة:
#   الشرط الأول — MACD 4h (12/26/4) فوق الصفر ∧ إيجابي (الخط فوق الإشارة).
#   الشرط الثاني — MACD 3d (5/11/4) متجاوزاً لأعلى فوق MACD 1d (12/26/4).
#   الشرط الثالث — RSI 1h (14/14/2) و RSI 4h (14/14/2) فوق RSI اليومي (14/14/2).
#   الشرط الرابع — RSI اليومي (10/14/2) أو (14/14/2) فوق مستوى 50 (يكفي أحدهما).
# ✅ SPLIT-ZZ1 (2026-11-19 — طلب صاحب القرار الحرفي: «بالنسبة لrsi اليومي
#   ذو الااعداد 14/14/2 يجب ان لا يتجاوز مستوى 60 اي بمعنى حدوده بين
#   مستوى 50 و 60 فقط»):
#   الشرط الخامس — RSI اليومي (14/14/2) لا يتجاوز 60 (≤ 60) — حدوده بين
#   مستوى 50 و 60 فقط (مع الشرط الرابع: النطاق الفعلي 50 < RSI ≤ 60).
# الخروج باب واحد كما في البطل: zone_exit (LL+LH) — بلا أي تغيير.
#
# ✅ EMAGATE-UNIFIED (2026-11-19): قالب الرصة الهرمي الموحد صريح الآن في
# الحمولة (ema_stack_mode/ema_stack_base) — الشروط السبعة لمتوسطات EMA
# (السعر فوق الكل + السلّم مرتب تماماً + الأسرع من القاعدة 21 معفاة من
# الترتيب) — قابل للتركيب/الإضافة/الحذف/التعديل كله من الفرونت-اند.
QMOM1_TRIPLE_SIGNAL: Dict[str, Any] = {
    "name": "QMOM1 — كموميه الزخم الاولى · ZLF-End-To-End-Trendy-Quantum-EMA-Mom (Trend+Zone+EMA-stack+Momentum-gate) · 3 Entry Signals — ZERO FEE",
    "timeframe": "15m",
    "market": "crypto",
    "symbols": ["SOLUSDT"],
    "start_date": "2020-03-16T00:00:00Z",
    "end_date": "2026-11-17T20:59:59Z",
    "timezone": "UTC",
    "tz_offset_minutes": 0,
    "mode": "standard",
    "strategy_config": {
        "name": "كموميه الزخم الاولى (Quantum-Momentum-1 — 3 Entry Signals · Trend+Zone+EMA-stack+Momentum-gate)",
        "version": "1.0.0",
        "description": "نسخة من ZLF-End-To-End-Trendy-Quantum-EMA على تكوينها الافتراضي "
                       "المعتمد (length=100 + رصة الستة الكاملة مع EMA21 — الحمولة "
                       "المرجعية الموثقة #10000604) مضافًا إليها بوابة الشروط المرنة QMOM1 "
                       "بموشراتها السبعة: الشرط الأول MACD 4h "
                       "(12/26/4) فوق الصفر وإيجابي · الشرط الثاني MACD 3d (5/11/4) فوق MACD 1d "
                       "(12/26/4) · الشرط الثالث RSI الساعة و4 ساعات (14/14/2) فوق RSI اليومي · "
                       "الشرط الرابع RSI اليومي (10/14/2) أو (14/14/2) فوق 50 · الشرط الخامس "
                       "(✅ SPLIT-ZZ1): RSI اليومي (14/14/2) لا يتجاوز 60 — حدوده بين 50 و 60 "
                       "فقط — الخروج باب واحد كما هو: zone_exit (LL+LH).",
        "author": "QMOM1 — طلب صاحب القرار (2026-11-18): بوابة شروط مرنة قابلة للتعديل "
                  "والتفعيل/التعطيل من الفرونت-اند",
        "base_timeframe": "15m",
        "allowed_timeframes": ["15m"],
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy_quantum_ema_mom",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — الديفولت 100
                    # (ملاحظة صاحب القرار: «اجعله ع الديفولت 100» — قابل للتعديل
                    # من الواجهة إلى 226 أو أي عيار آخر في أي وقت).
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                    # ✅ قوالب الترند (الأرقام هنا لا في الكود)
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                    # ✅ قالب المنطقة الكمومية (HH+HL تفتح · LL+LH تغلق وتخرج)
                    "zone_gate": ["s1", "s2", "s3"],
                    # ✅ رصة EMA الكاملة الستة على الساعة — «كامله مع الجديده»:
                    # [21,50,100,200,350,500] مع EMA21 الجديدة (قمة السلّم —
                    # زوج 21>50 هو الشرط 2) +
                    # ✅ EMAGATE-UNIFIED: الوضع الهرمي الموحد صريحاً (الشروط
                    # السبعة — السعر فوق الكل + السلّم مرتب + الأسرع من 21
                    # معفاة؛ قابل للتعديل/الإضافة/الحذف من الواجهة كله).
                    "ema_lengths": [21, 50, 100, 200, 350, 500],
                    "ema_resolution": "60",
                    "ema_source": "close",
                    "ema_offset": 0,
                    "ema_gate": ["s1", "s2", "s3"],
                    "ema_stack_mode": "hierarchical",
                    "ema_stack_base": 21,
                    # ✅ ZONE-EXIT-LTF1 — دقة 5 دقائق لهيكل الخروج (كما في
                    # البطل المُتحقق: إغلاق المنطقة LL+LH على 5m).
                    "zone_exit_resolution": "5",
                    "zone_exit_length": 100,
                    # ---- قالب بوابة الشروط المرنة (نواة PRO76) ----
                    "osc_instances": [
                        {"kind": "macd", "id": "macd_4h_12_26_4", "timeframe": "4h",
                         "fast": 12, "slow": 26, "signal": 4, "enabled": True,
                         "doc": "الشرط الأول — MACD فريم 4 ساعات (12/26/4)"},
                        {"kind": "macd", "id": "macd_3d_5_11_4", "timeframe": "3d",
                         "fast": 5, "slow": 11, "signal": 4, "enabled": True,
                         "doc": "الشرط الثاني — MACD فريم 3 يوم (5/11/4)"},
                        {"kind": "macd", "id": "macd_1d_12_26_4", "timeframe": "1d",
                         "fast": 12, "slow": 26, "signal": 4, "enabled": True,
                         "doc": "الشرط الثاني — MACD فريم 1 يوم (12/26/4)"},
                        {"kind": "rsi", "id": "rsi_1h_14_14", "timeframe": "1h",
                         "period": 14, "ma_length": 14, "bb_std": 2, "enabled": True,
                         "doc": "الشرط الثالث — RSI فريم ساعه (14/14/2)"},
                        {"kind": "rsi", "id": "rsi_4h_14_14", "timeframe": "4h",
                         "period": 14, "ma_length": 14, "bb_std": 2, "enabled": True,
                         "doc": "الشرط الثالث — RSI فريم 4 ساعات (14/14/2)"},
                        {"kind": "rsi", "id": "rsi_1d_14_14", "timeframe": "1d",
                         "period": 14, "ma_length": 14, "bb_std": 2, "enabled": True,
                         "doc": "الشرط الثالث + الرابع + الخامس — RSI الفريم اليومي (14/14/2) "
                                "لا يتجاوز 60"},
                        {"kind": "rsi", "id": "rsi_1d_10_14", "timeframe": "1d",
                         "period": 10, "ma_length": 14, "bb_std": 2, "enabled": True,
                         "doc": "الشرط الرابع — RSI اليومي (10/14/2)"},
                    ],
                    "osc_conditions": {
                        "logic": "and",
                        "conditions": [
                            {"name": "الشرط الأول — MACD 4h (12/26/4) فوق الصفر + "
                                     "إيجابي (السريع فوق البطيء)",
                             "enabled": True,
                             "logic": "and",
                             "conditions": [
                                 {"left": "osc:macd_4h_12_26_4.line", "op": ">", "right": 0},
                                 {"left": "osc:macd_4h_12_26_4.line", "op": ">",
                                  "right": "osc:macd_4h_12_26_4.signal"},
                             ]},
                            {"name": "الشرط الثاني — MACD 3d (5/11/4) متجاوز لأعلى "
                                     "فوق MACD 1d (12/26/4)",
                             "enabled": True,
                             "left": "osc:macd_3d_5_11_4.line", "op": ">",
                             "right": "osc:macd_1d_12_26_4.line"},
                            {"name": "الشرط الثالث — RSI الساعه و 4 ساعات (14/14/2) "
                                     "فوق RSI اليومي (14/14/2)",
                             "enabled": True,
                             "logic": "and",
                             "conditions": [
                                 {"left": "osc:rsi_1h_14_14.value", "op": ">",
                                  "right": "osc:rsi_1d_14_14.value"},
                                 {"left": "osc:rsi_4h_14_14.value", "op": ">",
                                  "right": "osc:rsi_1d_14_14.value"},
                             ]},
                            {"name": "الشرط الرابع — RSI اليومي (10/14/2) أو (14/14/2) "
                                     "فوق مستوى 50 — يكفي أحدهما",
                             "enabled": True,
                             "logic": "or",
                             "conditions": [
                                 {"left": "osc:rsi_1d_10_14.value", "op": ">", "right": 50},
                                 {"left": "osc:rsi_1d_14_14.value", "op": ">", "right": 50},
                             ]},
                            # ✅ SPLIT-ZZ1 — الشرط الخامس (طلب صاحب القرار
                            # 2026-11-19): «بالنسبة لrsi اليومي ذو الااعداد
                            # 14/14/2 يجب ان لا يتجاوز مستوى 60 اي بمعنى
                            # حدوده بين مستوى 50 و 60 فقط» — مع الشرط الرابع
                            # النطاق الفعلي للـ 14/14/2: 50 < قيمة ≤ 60.
                            {"name": "الشرط الخامس — RSI اليومي (14/14/2) "
                                     "لا يتجاوز مستوى 60 (حدوده بين 50 "
                                     "و 60 فقط)",
                             "enabled": True,
                             "left": "osc:rsi_1d_14_14.value",
                             "op": "<=",
                             "right": 60},
                        ],
                    },
                },
                "enabled": True,
                "timeframe": "15m",
            }
        ],
        "entry_rules": [
            {
                "name": "كموميه الزخم الاولى · S1 — الاختراق الكامل المؤكد + الترند "
                        "(7/15/25) + المنطقة الكمومية (HH+HL) + رصة EMA الستة "
                        "الكاملة على الساعة (هرمية موحدة) + بوابة الزخم (MACD "
                        "4h/3d/1d + RSI 1h/4h/1d)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema_mom:zzfetqem_entry_s1",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "كموميه الزخم الاولى · S2 — الاختراق بدون هيمنة الحجم + الترند "
                        "+ المنطقة + رصة الستة الهرمية + بوابة الزخم",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema_mom:zzfetqem_entry_s2",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "كموميه الزخم الاولى · S3 — الامتصاص قبل الاختراق + الترند "
                        "+ المنطقة + رصة الستة الهرمية + بوابة الزخم",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema_mom:zzfetqem_entry_s3",
                    "right_value": 0,
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "كموميه الزخم الاولى · خروج المنطقة الكمومية — LL+LH "
                        "(الباب الوحيد كما في البطل — بلا أي تغيير)",
                "condition": {
                    "type": "indicator_value",
                    "operator": ">",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_quantum_ema_mom:zzfetqem_zone_exit",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "filter_rules": [],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 300.0,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 3,
    "compounding": True,
    "multi_position_compounding": True,
    "commission_rate": 0,
    "slippage_percent": 0,
    "fill_model": "next_open",
    "max_daily_loss_percent": 5.0,
    "enable_short_selling": False,
    "enable_margin": False,
    "leverage": 1.0,
    "require_confirmation": False,
}


# =============================================================================
# 🔥 R69 — ZLF-End-To-End-Blazing — «الترندية الملتهبة»
# =============================================================================
# أمر صاحب القرار (2026-11-11): «اكتب لي الاستراتيجية الجديدة التي فيها 🔥 N5 —
# إشعال بلا مرجع — وسمّها استراتيجية الترندية الملتهبة … كمان أضف +N6».
#
# هذا القالب يعتمد:
#   - المحرك المعزول الجديد كلياً: zigzag_fib_e2e_blazing
#     (overlays_zlf_e2e_blazing.py — الترندية بت-بت + N5/N6).
#   - 🔥 N5 «إشعال بلا مرجع» (مُقاسة R68 على 4 رموز × 6 نوافذ — منها سنتان
#     خارج العينة): نطاق لم يرَ أي حمراء منذ ولادته ∧ صرخة فوق قمة الجبل
#     نفسها ∧ هيمنة حجم على الخضراء ∧ انضباط الانطلاقة. نافذة البطل:
#     أضافت الصفقة 64 الرابحة (+4.7%) — 64 · +1638.16% مقابل 63 · +1560.14%.
#   - 🤫 N6 «الاختراق الهادئ» (مُقاسة): اختراق سقف المرجع R بلا هيمنة
#     الخضراء — مضخّم الأسواق المتعبة (INIT: 47 · +295% → 55 · +432%).
#   - S1/S2/S3 كما في الترندية **بت-بت** (مثبت بمطابقة أعمدة الإنتاج) —
#     بوابة الترند القالبية نفسها (7/15/25 majority) والأنواع المبوّبة
#     الآن خمسة: s1/s2/s3/n5/n6 (كلها قالبية — لا أرقام داخل الكود).
#   - الخروج كما في الترندية حرفياً (انقلاب النطاق zzfb_dir < 0 + SL القالب).
ZLF_E2E_BLAZING_QUINT_SIGNAL: Dict[str, Any] = {
    "name": "ZLF-End-To-End-Blazing — الترندية الملتهبة · 5 Entry Signals (S1/S2/S3 + N5/N6) — ZERO FEE",
    "timeframe": "1h",
    "market": "crypto",
    "symbols": ["BTCUSDT"],
    "strategy_config": {
        "name": "ZLF-End-To-End-Blazing (الترندية الملتهبة — 5 Entry Signals: S1/S2/S3 + N5 إشعال بلا مرجع + N6 الاختراق الهادئ)",
        "base_timeframe": "1h",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_blazing",
                "type": "support_resistance",
                "params": {
                    # ✅ وضع شارت المنصة المُتحقق منه بالبكسل — كما في الترندية حرفياً
                    "mode": "luxalgo",
                    "length": 100,
                    "touch_level": 0.618,
                    # 🔥 قوالب الترند (الأرقام هنا لا في الكود) — غيّرها/أضف
                    # ترنداً رابعاً 30 بحرية — المحرك عام على القائمة.
                    # trend_confirm: majority|all|any|رقم.
                    # trend_gate: الأنواع المبوّبة s1/s2/s3/n5/n6 أو "none" للتعطيل.
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3", "n5", "n6"],
                },
                "enabled": True,
                "timeframe": "1h",
            }
        ],
        "entry_rules": [
            {
                "name": "ZLF-E2E-Blazing S1 · الحالة الأولى: الاختراق الكامل المؤكد + موافقة الترند (7/15/25)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_entry_s1",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Blazing S2 · الحالة الثانية: الاختراق بدون هيمنة الحجم («ويبرغم عندها لفل حجم سيولتها») + موافقة الترند",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_entry_s2",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Blazing S3 · الحالة الثالثة: الامتصاص قبل الاختراق + موافقة الترند",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_entry_s3",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Blazing N5 🔥 · إشعال بلا مرجع: النطاق لم يرَ أي حمراء منذ ولادته (اندفاع خالص) + صرخة فوق قمة الجبل نفسها بهيمنة حجم + موافقة الترند",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_entry_n5",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "ZLF-E2E-Blazing N6 🤫 · الاختراق الهادئ: صرخة فوق سقف المرجع R بلا هيمنة الخضراء (ثقة بلا ضجيج) + موافقة الترند",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_entry_n6",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "ZLF-E2E-Blazing · تأكيد قمة — انقلاب النطاق إلى هابطة (نطاق جديد قمة→قاع) · افتراضي مؤقت provisional",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib_e2e_blazing:zzfb_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ PRO73 — «الترندية الماكدية» (ZLF-End-To-End-Trendy-MACD)
# =============================================================================
# أمر صاحب القرار (2026-11-13): «سوي استراتيجية مستنبطة من الترندية البطل
#   والملتهبة وادمج عليها الموشرات (RSI/MACD/Momentum — نسخ متعددة فريمات
#   متعددة: RSI×10 وMACD×10 والمومنتم نسخ متعددة، لكل نسخة فريمها الخاص
#   وسرعتها وبطيئتها)… وسمّ إصداراً "ترنديه ماكديه"… تكون فيها كل البيانات —
#   المحرك عباره عن الترندية ولكن مع الدمج والبيانات المرجعة كاملة مع
#   الجديدة… والشروط قابلة للتركيب (مثلاً S1 AND مع انطباق كل شروط الماكد
#   والمومنتم والآر إس آي)… وكل الإعدادات مضبوطة وقابلة للتعديل».
#
# هذا القالب يعتمد:
#   - المحرك المعزول الجديد كلياً: zigzag_fib_e2e_trendy_macd
#     (overlays_zlf_e2e_trendy_macd.py — الترندية بت-بت + طبقة الدمج) على
#     نواة mtf_oscillator_core.py (الموشرات متعددة النسخ/الفريمات).
#   - ✅ القالب الافتراضي: 10 نسخ RSI + 10 نسخ MACD + 5 نسخ مومنتم موزعة
#     على فريمات متعددة (5m/15m/1h/4h/1d/1w) — كل نسخة بمعاملاتها الخاصة
#     وكلها قابلة للتعديل/الحذف/الإضافة من هنا بلا أي كود (المحرك يقبل أي
#     عدد نسخ وأي فريم من الـ14: 1s·5s·30s·1m·5m·15m·1h·4h·1d·2d·3d·1w·2w·1M).
#   - ✅ بوابة الشروط القابلة للتركيب (osc_conditions): شجرة and/or/not بأي
#     عمق — الافتراضي هنا: S1/S2/S3 AND (RSI 1h و4h فوق 50 ∧ MACD 1h hist
#     موجب ∧ MACD 1d line موجب ∧ مومنتم 1h موجب). عدّل/وسّع/بدّل بحرية —
#     مثال: إضافة كل النسخ العشر = روس 10 أوراق AND.
#   - الشفافية الرباعية: ind_zzfetm_entry_raw_* (خام) / entry_blocked_*
#     (منعها الترند) / entry_iblocked_* (منعتها الموشرات) / entry_* (النهائي).
#   - الخروج كما في الترندية حرفياً (انقلاب النطاق zzfetm_dir < 0 + SL قالب).
# =============================================================================

# 🔥 PRO73-R3 — نسخ المستند الكاملة + بوابة الحالات الافتراضية (2026-11-13):
#    «ويعمل وبكامل الاعدادات والموشرات كامله هذي الي في المستند» — المستند:
#    https://docs.google.com/document/d/1NAQOuiniJ6yFBApLmiYruxeJFp3JnMra2Aqs_TwPcvo
#    القالبان الرسميان (ترنديه ماكديه / ملتهبه ماكديه) يستعملان الآن:
#      · OSC_INSTANCES_TEMPLATE = مجموعة المستند الكاملة (67 نسخة: 28 MACD
#        + 16 RSI مع EMA وبولينجر StdDev 2 + 23 Momentum على الفريمات الـ14)
#        بمعرفات وصفّية (macd_1d_6_13_4 · rsi_1d_10_14 · mom_1w_5 ...).
#      · OSC_CONDITIONS_TEMPLATE = MASTER_ANY_CASE — «أي حالة لحظية» من
#        الحالات الخاصة الـ11 المسمّاة بنص المالك (كل حالة تعطي إشارة
#        ايجابية وفرصة شراء لحظية — OR)، والحالتان 5 (إنذار مبكر) خارجها.
#        البدائل الجاهزة: MASTER_STRICT (ماكد ∧ آر إس آي ∧ مومنتم) ·
#        EARLY_WATCH — كلها في app/services/indicators/osc_cases.py والفرونت
#        إند يبدّل بينها بنقرة.
from app.services.indicators.osc_cases import (  # noqa: E402
    OSC_DOC_INSTANCES as OSC_INSTANCES_TEMPLATE,
    MASTER_ANY_CASE as OSC_CONDITIONS_TEMPLATE,
    OSC_CASE_LIBRARY,
    OSC_DOC_URL,
)

# (النسخة السابقة PRO73-R1 — توزيع متوازن 25 نسخة قبل تبنّي المستند —
#  محفوظة للرجوع/المقارنة، لا يستعملها أي قالب رسمي)
_OSC_INSTANCES_R1: List[Dict[str, Any]] = [
    # — RSI ×10 نسخ (فريمات ومعاملات متنوعة) —
    {"kind": "rsi", "id": "rsi1", "timeframe": "5m",  "period": 14},
    {"kind": "rsi", "id": "rsi2", "timeframe": "15m", "period": 14},
    {"kind": "rsi", "id": "rsi3", "timeframe": "1h",  "period": 14},
    {"kind": "rsi", "id": "rsi4", "timeframe": "4h",  "period": 14},
    {"kind": "rsi", "id": "rsi5", "timeframe": "1d",  "period": 14},
    {"kind": "rsi", "id": "rsi6", "timeframe": "1h",  "period": 7},
    {"kind": "rsi", "id": "rsi7", "timeframe": "4h",  "period": 21},
    {"kind": "rsi", "id": "rsi8", "timeframe": "15m", "period": 28},
    {"kind": "rsi", "id": "rsi9", "timeframe": "1d",  "period": 10},
    {"kind": "rsi", "id": "rsi10", "timeframe": "1w", "period": 14},
    # — MACD ×10 نسخ (مجموعات 12/26/9 و 6/13/4 و 5/34/5 عبر الفريمات) —
    {"kind": "macd", "id": "macd1", "timeframe": "15m", "fast": 12, "slow": 26, "signal": 9},
    {"kind": "macd", "id": "macd2", "timeframe": "1h",  "fast": 12, "slow": 26, "signal": 9},
    {"kind": "macd", "id": "macd3", "timeframe": "4h",  "fast": 12, "slow": 26, "signal": 9},
    {"kind": "macd", "id": "macd4", "timeframe": "1d",  "fast": 12, "slow": 26, "signal": 9},
    {"kind": "macd", "id": "macd5", "timeframe": "1h",  "fast": 6,  "slow": 13, "signal": 4},
    {"kind": "macd", "id": "macd6", "timeframe": "4h",  "fast": 6,  "slow": 13, "signal": 4},
    {"kind": "macd", "id": "macd7", "timeframe": "15m", "fast": 6,  "slow": 13, "signal": 4},
    {"kind": "macd", "id": "macd8", "timeframe": "1d",  "fast": 5,  "slow": 34, "signal": 5},
    {"kind": "macd", "id": "macd9", "timeframe": "5m",  "fast": 12, "slow": 26, "signal": 9},
    {"kind": "macd", "id": "macd10", "timeframe": "1w", "fast": 12, "slow": 26, "signal": 9},
    # — Momentum ×5 نسخ —
    {"kind": "mom", "id": "mom1", "timeframe": "15m", "length": 10},
    {"kind": "mom", "id": "mom2", "timeframe": "1h",  "length": 10},
    {"kind": "mom", "id": "mom3", "timeframe": "4h",  "length": 14},
    {"kind": "mom", "id": "mom4", "timeframe": "1d",  "length": 10},
    {"kind": "mom", "id": "mom5", "timeframe": "1h",  "length": 5},
]

_OSC_CONDITIONS_R1: Dict[str, Any] = {
    "logic": "and",
    "conditions": [
        {"left": "osc:rsi3.value", "op": ">", "right": 50},
        {"left": "osc:rsi4.value", "op": ">", "right": 50},
        {"left": "osc:macd2.hist", "op": ">", "right": 0},
        {"left": "osc:macd4.line", "op": ">", "right": 0},
        {"left": "osc:mom2.line", "op": ">", "right": 0},
    ],
}

TRENDY_MACDIZED: Dict[str, Any] = {
    "name": "Trendy-MACDized — الترندية الماكدية (S1/S2/S3 + بوابة الموشرات) — ZERO FEE",
    "timeframe": "1m",
    "market": "crypto",
    "symbols": ["SOLUSDT"],
    "strategy_config": {
        "name": "Trendy-MACDized (الترندية الماكدية — S1/S2/S3 + نسخ المستند الكاملة 67 + الحالات الـ13 المسمّاة)",
        "base_timeframe": "1m",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_trendy_macd",
                "type": "support_resistance",
                "params": {
                    # نفس معاملات الترندية حرفياً (المحرك يمرّرها إليها كما هي)
                    "mode": "luxalgo",
                    "length": 100,
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3"],
                    # ✅ PRO73 — قالبا الموشرات (كل سطر قابل للتعديل بلا كود):
                    "osc_instances": OSC_INSTANCES_TEMPLATE,
                    "osc_conditions": OSC_CONDITIONS_TEMPLATE,
                },
                "enabled": True,
                "timeframe": "1m",
            }
        ],
        "entry_rules": [
            {
                "name": "Trendy-MACD S1 · الاختراق الكامل المؤكد + الترند (7/15/25) + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_entry_s1",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.34,
                "enabled": True,
            },
            {
                "name": "Trendy-MACD S2 · الاختراق بدون هيمنة الحجم + الترند + بوابة الحالات الخاصة",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_entry_s2",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
            {
                "name": "Trendy-MACD S3 · الامتصاص قبل الاختراق + الترند + بوابة الحالات الخاصة",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_entry_s3",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.33,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "Trendy-MACD · تأكيد قمة — انقلاب النطاق إلى هابطة (نفس روح الترندية)",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib_e2e_trendy_macd:zzfetm_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# 🔥 PRO73 — «الملتهبة الماكدية» (ZLF-End-To-End-Blazing-MACD)
# =============================================================================
# أمر صاحب القرار: «وسوي إصداراً سمّه "ملتهبه ماكديه" — وهذا يكون فيه كل
#   البيانات… المحرك عباره عن الملتهبة ولكن مع الدمج والبيانات المرجعة
#   كاملة مع الجديدة». نفس هندسة الترندية الماكدية لكن فوق الملتهبة:
#   الأنواع الخمسة s1/s2/s3/n5/n6 (كلها عبر بوابة الترند ثم بوابة الموشرات).
# =============================================================================
BLAZING_MACDIZED: Dict[str, Any] = {
    "name": "Blazing-MACDized — الملتهبة الماكدية (S1/S2/S3 + N5/N6 + بوابة الموشرات) — ZERO FEE",
    "timeframe": "1m",
    "market": "crypto",
    "symbols": ["SOLUSDT"],
    "strategy_config": {
        "name": "Blazing-MACDized (الملتهبة الماكدية — S1/S2/S3 + N5/N6 + نسخ المستند الكاملة 67 + الحالات الـ13 المسمّاة)",
        "base_timeframe": "1m",
        "position_side": "long",
        "indicators": [
            {
                "name": "zigzag_fib_e2e_blazing_macd",
                "type": "support_resistance",
                "params": {
                    # نفس معاملات الملتهبة حرفياً (المحرك يمرّرها إليها كما هي)
                    "mode": "luxalgo",
                    "length": 100,
                    "trend_periods": [7, 15, 25],
                    "trend_confirm": "majority",
                    "trend_gate": ["s1", "s2", "s3", "n5", "n6"],
                    # ✅ PRO73 — نفس قالبا الموشرات (مشتركان — عدّل بحرية)
                    "osc_instances": OSC_INSTANCES_TEMPLATE,
                    "osc_conditions": OSC_CONDITIONS_TEMPLATE,
                },
                "enabled": True,
                "timeframe": "1m",
            }
        ],
        "entry_rules": [
            {
                "name": "Blazing-MACD S1 · الاختراق الكامل المؤكد + الترند + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_entry_s1",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "Blazing-MACD S2 · الاختراق بدون هيمنة الحجم + الترند + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_entry_s2",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "Blazing-MACD S3 · الامتصاص قبل الاختراق + الترند + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_entry_s3",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "Blazing-MACD N5 🔥 · إشعال بلا مرجع (نطاق بلا أي حمراء + صرخة فوق قمة الجبل) + الترند + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_entry_n5",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
            {
                "name": "Blazing-MACD N6 🤫 · الاختراق الهادئ (اختراق سقف المرجع بلا هيمنة الخضراء) + الترند + بوابة الحالات الخاصة (أي حالة لحظية — OR)",
                "condition": {
                    "type": "and",
                    "conditions": [
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_entry_n6",
                            "right_value": 0,
                        },
                        {
                            "type": "indicator_value",
                            "operator": ">",
                            "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_trend_ok",
                            "right_value": 0,
                        },
                    ],
                },
                "position_side": "long",
                "weight": 0.20,
                "enabled": True,
            },
        ],
        "exit_rules": [
            {
                "name": "Blazing-MACD · تأكيد قمة — انقلاب النطاق إلى هابطة (نفس روح الملتهبة)",
                "condition": {
                    "type": "indicator_value",
                    "operator": "<",
                    "left_value": "indicator:zigzag_fib_e2e_blazing_macd:zzfbm_dir",
                    "right_value": 0,
                },
                "exit_type": "signal_exit",
                "enabled": True,
            }
        ],
        "risk_management": {"stop_loss_percentage": 2.0, "take_profit_percentage": 99.0},
    },
    "initial_capital": 10000,
    "position_sizing": "percentage",
    "position_size_percent": 100.0,
    "max_positions": 1,
    "commission_rate": 0,
    "slippage_percent": 0,
    "leverage": 1,
}


# =============================================================================
# ✅ PRO74 — قالبا «الخفيفة» (تسليم 2026-11-14): نفس المحركين الماكديين
#    ببوابة RSI (rsi_any — حالات الآر إس آي بنص المالك) وسبع نسخ RSI فقط
#    (1h/4h/1d/2d/3d/1w بمعاملات المستند) — ذاكرة أقل بكثير، تشغيل النوافذ
#    الكاملة (665,099 شمعة) بلا SIGKILL، مع حياد الإحماء (PRO74 في
#    mtf_oscillator_core): قبل جاهزية كل أوراق الشجرة البوابة مفتوحة — لا
#    يُحجب دخول بحكم موشرٍ لم تتوفر بياناته بعد.
#
#    البرهان (نافذة البطل #10000265 — ملتهبة S|N5 · 64 صفقة/+1638.16%):
#    القالب الخفيف المصلَّح يحفظ البطل تامًا (صفر من 64 إشارة محجوبة) في
#    حين كانت النسخة غير المصلَّحة تحجب 11 صفقة زورًا (إحماء) → +998.05%.
# =============================================================================
def _osc_refs(tree: Any, acc: Any = None) -> set:
    if acc is None:
        acc = set()
    if isinstance(tree, dict):
        for k in ("left", "right"):
            v = tree.get(k)
            if isinstance(v, str) and v.startswith("osc:"):
                acc.add(v.split(":")[1].split(".")[0])
        for c in (tree.get("conditions") or []):
            _osc_refs(c, acc)
    return acc


from app.services.indicators.osc_cases import RSI_ANY as _RSI_ANY_GATE  # noqa: E402

_RSI_LIGHT_IDS = _osc_refs(_RSI_ANY_GATE)
RSI_LIGHT_INSTANCES: List[Dict[str, Any]] = [
    inst for inst in OSC_INSTANCES_TEMPLATE if inst.get("id") in _RSI_LIGHT_IDS
]


def _macdized_light_payload(base: Dict[str, Any], *, gate_tag: str, rule_tag: str) -> Dict[str, Any]:
    """بناء قالب خفيف من قالب ماكدي كامل: 7 نسخ RSI + بوابة rsi_any + تسمية R74."""
    import copy as _copy
    out = _copy.deepcopy(base)
    sc = out["strategy_config"]
    sc["name"] = f"{rule_tag} (R74 — خفيفة: 7 نسخ RSI + بوابة الحالات + حياد الإحماء)"
    ind = sc["indicators"][0]
    ind["params"]["osc_instances"] = RSI_LIGHT_INSTANCES
    ind["params"]["osc_conditions"] = _RSI_ANY_GATE
    for r in sc.get("entry_rules", []):
        if isinstance(r.get("name"), str) and "·" in r["name"]:
            r["name"] = f"{rule_tag} R74 · {r['name'].split('·', 1)[-1].strip()}"
    for r in sc.get("exit_rules", []):
        if isinstance(r.get("name"), str):
            r["name"] = f"{rule_tag} R74 · {r['name']}"
    out["name"] = f"{gate_tag} — ZERO FEE · R74 خفيفة"
    out["description"] = (
        "PRO74 — نسخة الذاكرة الخفيفة من الماكدية: نفس المحرك بت-بت لكن بسبع نسخ RSI "
        "فقط (1h/4h/1d/2d/3d/1w بمعاملات المستند) وبوابة «حالات الآر إس آي» (rsi_any) — "
        "تشغّل النوافذ الكاملة (665 ألف شمعة) بلا قتل OOM، وتحفظ نتيجة البطل بت-بت مع "
        "حياد الإحماء (لا حجب قبل جاهزية بيانات الشجرة). تبديل البوابة أو إضافة نسخ "
        "من الفرونت إند بنقرة."
    )
    return out


TRENDY_MACDIZED_RSI_LIGHT: Dict[str, Any] = _macdized_light_payload(
    TRENDY_MACDIZED,
    gate_tag="Trendy-MACDized-RSI-Light · الترندية الماكدية الخفيفة",
    rule_tag="Trendy-MACD-RSI",
)
BLAZING_MACDIZED_RSI_LIGHT: Dict[str, Any] = _macdized_light_payload(
    BLAZING_MACDIZED,
    gate_tag="Blazing-MACDized-RSI-Light · الملتهبة الماكدية الخفيفة",
    rule_tag="Blazing-MACD-RSI",
)


PRESET_NOTES: List[str] = [
    "✅ EMAGATE-UNIFIED (الشروط السبعة لمتوسطات EMA — شرح صاحب القرار 2026-11-19): "
    "بوابة الرصة الهرمية الموحدة في كل استراتيجية فيها البوابة (الكمومية المتوسطة "
    "نفسها + الجبارة + كموميه الزخم الاولى) — (1) السعر فوق كل المتوسطات «"
    "(2-7) السلّم مرتب تماماً بالأطوال: الأصغر فوق الأكبر (EMA21>EMA50>EMA100>"
    "EMA200>EMA350>EMA500 — أي مجموعة جزئية «إن وجد» تكيف نفسها) ولا أكبر فوق "
    "أي زوج + الأسرع من القاعدة (ema_stack_base=21 افتراضياً — مثل 8/13) معفى "
    "من الترتيب يجوز أن يعلو فوق EMA21 تحت السعر. الوضعان قالبان من الواجهة: "
    "hierarchical (الافتراضي) / strict (الوضع التاريخي للتراجع/A-B) — وللتكوينات "
    "القياسية الاثنان بت-بت (بطارية التحقق). التشخيص المرجع: ema_stack_price_ok "
    "(الشرط 1) · ema_stack_ladder_ok (الشروط 2-7) · ema_stack_pair_ok_{a}_{b} "
    "(عمود لكل زوج متجاور — مؤشر إنذار أي زوج انكسر).",
    "✅ R58 — وضع percentage: القيمة نسبة مئوية حقيقية (1 = 1%، 100 = رأس مال كامل). الوضع fixed يبقى كسراً تاريخياً (1.0 = 100%).",
    "الشكل الصحيح للدمج المنطقي: {\"type\": \"and\", \"conditions\": [...]} — وليس {\"type\":\"composite\",\"logic\":\"and\"}؛ "
    "الشكل القديم يُوحَّد تلقائياً الآن مع تحذير، وأي شكل غير معروف يُرفض برسالة واضحة بدل 0 صفقات صامتة.",
    "commission_rate و slippage_percent DEPRECATED (الجولة 13 — سياسة Zero-Fee الإبادية): النظام يعمل بلا عمولات ولا انزلاق نهائياً. "
    "غيابهما أو 0 يُقبل بصمت (توافق خلفي)، وأي قيمة > 0 تُرفض بـ 422: «النظام يعمل بلا عمولات ولا انزلاق نهائياً (سياسة Zero-Fee)…» — لا تطبيق صامت إطلاقاً.",
    "fill_model: \"next_open\" (الافتراضي — تنفيذ عند فتح الشمعة التالية، نفس سلوك الإصدارات السابقة) "
    "أو \"signal_close\" (تنفيذ عند إغلاق شمعة الإشارة — أقرب لمحاكاة الواجهة المحلية). "
    "أرقام المحرك بنموذج next_open: 10 صفقات · −1.86% (عمولة 0) مقابل محاكاة محلية بـ signal_close أعطت ~+112% — الفرق هو نموذج التنفيذ وليس خطأً.",
    "كل صفقة/نقطة خروج تعيد الآن: price_delta و price_delta_pct و direction و result_pct و pnl_gross و commission (DEPRECATED ثابت 0.0) و fill_entry/fill_exit، "
    "مع كائن math_audit في الملخص (تدقيق حسابي ذاتي لكل صفقة).",
    "✅ الجولة 13 — عقد الدقة المتناهية (الصيغة الموحدة الموثقة، بلا أي تقريب — float64 كاملة): "
    "price_delta_pct = (exit − entry) / entry × 100 × direction · result_pct = price_delta_pct (نفس القيمة بلا اختلاف) · "
    "pnl = (exit − entry) × units × direction − 0 (بلا خصم إطلاقاً) · pnl_gross = pnl دائماً · total_pnl_percent = Σpnl / initial_capital × 100.",
    "✅ الجولة 13 — math_audit: الصيغة الصافية "
    "pnl == (exit_price - entry_price) * units * (long? +1 : -1) "
    "بلا أي ذكر للعمولة/الانزلاق، تسامح مشدّد max_abs_error ≤ 1e-9 (كان 0.01)، وحقل precision_report = {formula_tolerance: 1e-9, float64: true, rounded_fields: []}.",
    "⚠️ عقد تشغيل البطل المرجعي (الجولة 13.2.1 — مثبت بستة تشغيلات حية محلياً + الإنتاج): "
    "(1) strategy_config.risk_management **توثيقي** — المحرك لا يقرأه؛ الحاكم الفعلي = حقول BacktestConfig العليا "
    "stop_loss_percent/take_profit_percent وافتراضياتهما 5.0/10.0 (app/backtest/schemas.py — سطرا 110-111). "
    "(2) التشغيل المرجعي الذي يعيد −1.8561111466784315% حرفياً (محلياً وعلى الإنتاج) = حمولة VERIFY-R13.sh: "
    "days=200 **بلا أي حقول مخاطر عليا** — الافتراضيات 5%/10% خاملة على نافذة البيانات المرجعية "
    "(لا صفقة تلمسها قبل خروجها بإشارة تأكيد القمة). "
    "(3) تحذير: تمرير stop_loss_percent=2.0 يفعّل وقف خسارة حقيقياً ويغيّر النتائج عن المرجع "
    "(على نفس النافذة محلياً: +5.544579948129267%) — لا تمرّره إلا إذا أردت SL فعلياً. "
    "(4) تحذير: إغفال days يجعل النافذة غير مشتقة — محلياً يعيد 0 صفقات — مرّر days=200 دائماً. "
    "(5) خلاصة إعادة الإنتاج: خذ حمولة هذا القالب + أضف days=200 + لا تضف حقول مخاطر عليا. "
    "الأدلة: RISK-CONTRACT-DOC-EVIDENCE.txt (ستة تشغيلات موثقة).",
    "✅ الجولة 13.2 (ZLF v13.2 — المصفوفة المصادقة من ثلاث جهات) — الاستراتيجية الواحدة بثلاث إشارات دخول (صور المستخدم): "
    "R = الشمعة صاحبة أكبر حجم في النافذة [i−liq_lookback, i−1] بشرط أنها حمراء (close<open) — أكبر شمعة خضراء → لا مرجع؛ "
    "ref_high = أعلى high لشمعة حمراء داخل النافذة (محور الاختراق الموحد)؛ "
    "G = خضراء + الانطلاقة low_G ≥ price(0.382) لآخر ساق مؤكدة (أي اتجاه — خط 0.618 بمقياس المستخدم = price(0.382) بالمحرك) "
    "+ هيمنة الخضراء (volume_G > حجم كل الخضراء حصرياً بين R وG). "
    "المصفوفة: S1 اختراق∧حجم أكبر · S2 اختراق∧حجم أقل أو مساوٍ («ويبرغم عندها لفل حجم سيولتها») · S3 رفض∧حجم أكبر · "
    "الرابعة (لا اختراق∧حجم أقل) = لا إشارة. "
    "الدخول = عند شمعة الإشارة نفسها (تقييم الإغلاق/تنفيذ الافتتاح التالي next_open) على أي اتجاه للساق؛ "
    "خطة بديلة وحيدة: أول شمعة تحقق الانطلاقة خلال liq_arm_bars إن لم تكن الساق مؤكدة لحظة الحدث (FIFO). "
    "SFP = إشارة رابعة اختيارية مطفأة افتراضياً (liq_sfp_signals=false) — لا تظهر في أي مخرجات افتراضياً. "
    "الأعمدة: ind_zzf_liq_state / ind_zzf_liq_ref_high / ind_zzf_liq_ref_vol / ind_zzf_liq_vol_ok / "
    "ind_zzf_signal_s1|s2|s3|any / ind_zzf_entry_s1|s2|s3 / ind_zzf_entry (25 عمود ind_zzf_* كما هي). "
    "الخروج: افتراضي مؤقت provisional — انقلاب الساق إلى هابطة (zzf_dir < 0) + SL 2%، وخيار مقترح من الصور: "
    "الهدف = قمة الحركة الحمراء (القرار النهائي للمستخدم). "
    "على فريم الدقيقة يُنصح برفع liq_lookback (مثل 240) لتغطية النطاق المرسوم. "
    "القواعد الثلاث بوزن 0.34/0.33/0.33 — أي إشارة تكفي للدخول (OR داخل المحرك) وكل صفقة تحمل اسم إشارتها في decision_reason.",
]


# ✅ B9 — «ماكد 9B + ترند 100» (2026-11-22): MACD Buy Strategy 9B محوّلة من
# Pine حرفياً (7 نسخ MACD على 4H/1D/1W — إسقاط سببي confirmed + إحماء
# فشل-إغلاق + نافذة تفعيل) ومدمجة مع ترند 100: الدخول = شروط B9 الأربعة
# ∧ الإغلاق فوق خط الترند 100 · الخروج = استجد خط ترند-100 في رسم جديد.
B9_TREND100: Dict[str, Any] = { 'name': '👑 B9-T100 · ETHUSDT · 15m · دخول B9 (ماكد متعدد الفريمات) + فوق ترند 100 — خروج عند '
          'استجد ترند 100 (رسم جديد)',
  'description': '«ماكد 9B» (MACD Buy Strategy 9B) محوّلة من Pine ومدمجة مع ترند 100: الدخول = '
                 'شروط B9 الأربعة (إيجابية الماكد الأسبوعي A/B/C + اليومي B/C + نواة 4H B فوق '
                 'إشارته وفوق الصفر + أي ماكد أعلى فوق إشارته وفوق خط 4H B) مع الإغلاق فوق خط '
                 'الترند 100. الخروج = استجد خط ترند 100 في رسم جديد (ولادة خط جديد علوي أو سفلي). '
                 'إدارة نقية بإشارات فقط (بلا SL/TP/تريلينق/جني مقسم/تعزيز). البيانات من '
                 '2024-08-08 (إحماء MACD الأسبوعي كما يراه TradingView) والصفقات محصورة في نافذة '
                 'التقييم 2026-02-08 → 2026-11-09 عبر active_start/active_end.',
  'mode': 'standard',
  'start_date': '2024-08-08T00:00:00Z',
  'end_date': '2026-11-09T00:00:00Z',
  'days': None,
  'timeframe': '15m',
  'timezone': 'UTC',
  'tz_offset_minutes': 0,
  'market': 'crypto',
  'symbols': ['ETHUSDT'],
  'strategy_config': { 'name': 'B9-Trend100 (MACD multi-TF gates + trend-100 gate & new-line exit)',
                       'base_timeframe': '15m',
                       'position_side': 'long',
                       'indicators': [ { 'name': 'b9_macd_gates',
                                         'type': 'momentum',
                                         'params': { 'instances': [ { 'id': 'macd_4h_12_26_6',
                                                                      'timeframe': '240',
                                                                      'fast': 12,
                                                                      'slow': 26,
                                                                      'signal': 6,
                                                                      'doc': '4H B (12/26/6) — '
                                                                             'نواة الشرط المؤكدة '
                                                                             '(confirmed on 4h '
                                                                             'close)'},
                                                                    { 'id': 'macd_1d_6_13_4',
                                                                      'timeframe': '1D',
                                                                      'fast': 6,
                                                                      'slow': 13,
                                                                      'signal': 4,
                                                                      'doc': '1D A (6/13/4)'},
                                                                    { 'id': 'macd_1d_12_26_6',
                                                                      'timeframe': '1D',
                                                                      'fast': 12,
                                                                      'slow': 26,
                                                                      'signal': 6,
                                                                      'doc': '1D B (12/26/6)'},
                                                                    { 'id': 'macd_1d_18_39_4',
                                                                      'timeframe': '1D',
                                                                      'fast': 18,
                                                                      'slow': 39,
                                                                      'signal': 4,
                                                                      'doc': '1D C (18/39/4)'},
                                                                    { 'id': 'macd_1w_6_13_4',
                                                                      'timeframe': '1W',
                                                                      'fast': 6,
                                                                      'slow': 13,
                                                                      'signal': 4,
                                                                      'doc': '1W A (6/13/4)'},
                                                                    { 'id': 'macd_1w_12_26_4',
                                                                      'timeframe': '1W',
                                                                      'fast': 12,
                                                                      'slow': 26,
                                                                      'signal': 4,
                                                                      'doc': '1W B (12/26/4)'},
                                                                    { 'id': 'macd_1w_18_39_4',
                                                                      'timeframe': '1W',
                                                                      'fast': 18,
                                                                      'slow': 39,
                                                                      'signal': 4,
                                                                      'doc': '1W C (18/39/4)'}],
                                                     'conditions': { 'logic': 'and',
                                                                     'conditions': [ { 'name': 'condW_pos '
                                                                                               '— '
                                                                                               'الماكد '
                                                                                               'الأسبوعي '
                                                                                               'الثلاثة '
                                                                                               'فوق '
                                                                                               'إشاراتها '
                                                                                               '(1W '
                                                                                               'A/B/C)',
                                                                                       'logic': 'and',
                                                                                       'conditions': [ { 'left': 'osc:macd_1w_6_13_4.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_1w_6_13_4.signal'},
                                                                                                       { 'left': 'osc:macd_1w_12_26_4.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_1w_12_26_4.signal'},
                                                                                                       { 'left': 'osc:macd_1w_18_39_4.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_1w_18_39_4.signal'}]},
                                                                                     { 'name': 'condD_pos '
                                                                                               '— '
                                                                                               'الماكد '
                                                                                               'اليومي '
                                                                                               'B/C '
                                                                                               'فوق '
                                                                                               'إشارتيهما',
                                                                                       'logic': 'and',
                                                                                       'conditions': [ { 'left': 'osc:macd_1d_12_26_6.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_1d_12_26_6.signal'},
                                                                                                       { 'left': 'osc:macd_1d_18_39_4.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_1d_18_39_4.signal'}]},
                                                                                     { 'name': 'cond4H_core '
                                                                                               '— '
                                                                                               '4H '
                                                                                               'B '
                                                                                               'فوق '
                                                                                               'إشارته '
                                                                                               'وفوق '
                                                                                               'الصفر '
                                                                                               '(مؤكد)',
                                                                                       'logic': 'and',
                                                                                       'conditions': [ { 'left': 'osc:macd_4h_12_26_6.line',
                                                                                                         'op': '>',
                                                                                                         'right': 'osc:macd_4h_12_26_6.signal'},
                                                                                                       { 'left': 'osc:macd_4h_12_26_6.line',
                                                                                                         'op': '>',
                                                                                                         'right': 0}]},
                                                                                     { 'name': 'condAnyAbove4H '
                                                                                               '— '
                                                                                               'أي '
                                                                                               'ماكد '
                                                                                               'أعلى '
                                                                                               '(1D '
                                                                                               'A/B/C '
                                                                                               '· '
                                                                                               '1W '
                                                                                               'A/B/C) '
                                                                                               'فوق '
                                                                                               'إشارته '
                                                                                               'وفوق '
                                                                                               'خط '
                                                                                               '4H '
                                                                                               'B',
                                                                                       'logic': 'or',
                                                                                       'conditions': [ { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1d_6_13_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1d_6_13_4.signal'},
                                                                                                                         { 'left': 'osc:macd_1d_6_13_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]},
                                                                                                       { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1d_12_26_6.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1d_12_26_6.signal'},
                                                                                                                         { 'left': 'osc:macd_1d_12_26_6.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]},
                                                                                                       { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1d_18_39_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1d_18_39_4.signal'},
                                                                                                                         { 'left': 'osc:macd_1d_18_39_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]},
                                                                                                       { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1w_6_13_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1w_6_13_4.signal'},
                                                                                                                         { 'left': 'osc:macd_1w_6_13_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]},
                                                                                                       { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1w_12_26_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1w_12_26_4.signal'},
                                                                                                                         { 'left': 'osc:macd_1w_12_26_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]},
                                                                                                       { 'logic': 'and',
                                                                                                         'conditions': [ { 'left': 'osc:macd_1w_18_39_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_1w_18_39_4.signal'},
                                                                                                                         { 'left': 'osc:macd_1w_18_39_4.line',
                                                                                                                           'op': '>',
                                                                                                                           'right': 'osc:macd_4h_12_26_6.line'}]}]}]},
                                                     'sub_labels': [ 'w_pos',
                                                                     'd_pos',
                                                                     '4h_core',
                                                                     'any_above_4h'],
                                                     'active_start': '2026-02-08T00:00:00Z',
                                                     'active_end': '2026-11-09T00:00:00Z'},
                                         'enabled': True,
                                         'timeframe': '15m'},
                                       { 'name': 'trend_fractal',
                                         'type': 'support_resistance',
                                         'params': {'periods': [100], 'confirm_mode': 'all'},
                                         'enabled': True,
                                         'timeframe': '15m'}],
                       'entry_rules': [ { 'name': 'دخول B9 + الإغلاق فوق خط الترند 100 (شراء B9 '
                                                  'حرفياً مع بوابة ترند 100)',
                                          'condition': { 'type': 'and',
                                                         'conditions': [ { 'type': 'indicator_value',
                                                                           'operator': '>',
                                                                           'left_value': 'indicator:b9_macd_gates:b9g_buy',
                                                                           'right_value': 0},
                                                                         { 'type': 'indicator_value',
                                                                           'operator': '>',
                                                                           'left_value': 'indicator:trend_fractal:trf_p100_bias',
                                                                           'right_value': 0}]},
                                          'position_side': 'long',
                                          'weight': 1.0,
                                          'enabled': True}],
                       'exit_rules': [ { 'name': 'خروج عند ولادة خط ترند-100 علوي جديد فقط '
                                                '(الخط فوق السعر — أعلى من الإغلاق)',
                                         'condition': { 'type': 'and',
                                                        'conditions': [ { 'type': 'indicator_value',
                                                                          'operator': '>',
                                                                          'left_value': 'indicator:trend_fractal:trf_p100_new_upper',
                                                                          'right_value': 0},
                                                                        { 'type': 'indicator_value',
                                                                          'operator': '>',
                                                                          'left_value': 'indicator:trend_fractal:trf_p100_upper',
                                                                          'right_value': 'price:close'}]},
                                         'exit_type': 'signal_exit',
                                         'enabled': True}],
                       'risk_management': { 'stop_loss_percentage': 2,
                                            'take_profit_percentage': 99}},
  'initial_capital': 300.0,
  'position_sizing': 'percentage',
  'position_size_percent': 100.0,
  'max_positions': 1,
  'compounding': True,
  'multi_position_compounding': False,
  'commission_rate': 0.0,
  'slippage_percent': 0.0,
  'fill_model': 'next_open',
  'stop_loss_percent': None,
  'take_profit_percent': None,
  'take_profit_splits': None,
  'structure_split_exits': None,
  'dca_rebuy_drops_pct': None,
  'trailing_stop_percent': None,
  'trailing_stop_mode': None,
  'max_daily_loss_percent': None,
  'enable_short_selling': False,
  'enable_margin': False,
  'leverage': 1.0,
  'require_confirmation': False,
  'exit_strategy': None}



# =============================================================================
# 🏆 الجيل الرابع المعتمد V4 (2026-12-20) — TITAN-PRIME V4 · AEGIS-TITAN V4 · APEX-SNIPER V4
#   بُنيت وأُثبتت بمنهجية «البناء ↔ النقد العدائي» (Builder ↔ Red-Team Critic · 100% محرك حقيقي)
#   100% أصلية بدون كود إضافي (Zero-Code) · ترطيب الـ 26 ماكد تلقائياً في الشارت (LAZY-MACD-MATRIX1).
#
#   📌 ترقية V3 → V4 (حارس الشمعات الصاروخية Anti-Spike Pump Guard · Zero-Code):
#     • الإضافة الدقيقة:
#         max_entry_candle_jump_pct = 4.0%   (بدلاً من 15.0%)
#         pump_guard_cooldown_hours = 12.0h  (بدلاً من 24.0h)
#     • المعادلة الفيزيائية (engine1.py · PUMP-GUARD1):
#         عند أي شمعة دقيقة واحدة تقفز >= +4.0% (من الافتتاح أو من إغلاق الشمعة السابقة)،
#         يُقفل الدخول على العملة لمدة 12 ساعة كاملة لمنع شراء القمم العمودية (Pump & Dump).
#
#   📊 مقدار التحسّن المثبت (22 عملة · محرك BacktestEngine الحقيقي + السيرفر الرسمي #10003316/#10003317):
#     1) 🏆 TITAN-PRIME V4 (PASS ✅):
#        • إجمالي 22 عملة: +821.59% خام (+728.39% صافي بعد عمولة 0.20%) · WR 52.15% (243W/223L · 466t)
#        • عامل الربح PF: ارتفع من 2.05 → 2.29 (+0.24) · متوسط التراجع MDD: انخفض إلى 4.08% · 22/22 رابحة خام (21/22 صافي)
#        • قفزات العملات السامة والمتقلبة: INITUSDT +40.37% → +126.73% (3.14×!) · LISTAUSDT -1.82% → +38.07% (+39.9%!)
#        • قفزات العملات الكبرى: OPUSDT +48.60% → +65.00% (+16.4%) · UNIUSDT +41.29% → +48.31% (+7.0%)
#     2) 🛡️ AEGIS-TITAN V4 · SL -5% (PASS ✅):
#        • إجمالي 22 عملة: +809.68% خام (+714.68% صافي) · WR 51.16% (243W/232L · 475t) · PF 2.27 · أقل MDD 3.84%!
#        • قفزات: INITUSDT +55.01% → +118.12% (2.15×!) · LISTAUSDT +21.58% → +39.17% (+17.6%)
#     3) 🎯 APEX-SNIPER V4 · High-WR (CONDITIONAL PASS ⚠️):
#        • إجمالي 22 عملة: +721.13% خام (+596.73% صافي) · WR 55.14% (343W/279L · 622t) · PF 1.94
#        • ARBUSDT +87.25% (WR 94.4%!) · ENAUSDT +97.98% · INITUSDT +26.55% → +93.92% (3.54×!)
# =============================================================================

APEX_SNIPER_V1: Dict[str, Any] = {'name': 'APEX-SNIPER V4 (أبيكس-سنايبر) — PG 4%/12h · High-WR 2-Stage · 90% Runner · TR6.5',
 'description': 'استراتيجية APEX-SNIPER V4 المعتمدة (البطل #4): ملك نسبة النجاح WR% — ترقية V4 بحارس '
                'الشمعات الصاروخية (PG 4%/12h لمنع القمم العمودية) + تأمين تعادل مبكر 5% عند +3.5% '
                'و5% عند +8% مع إبقاء 90% للصاروخ + منع القمم F08 + سقف 1m 6/13 + تريلينق 6.5% بعد الهدف الثاني.',
 'mode': 'standard',
 'start_date': '2026-01-01T00:00:00Z',
 'end_date': '2026-12-17T18:00:00Z',
 'days': None,
 'timeframe': '1m',
 'timezone': 'UTC',
 'tz_offset_minutes': 0,
 'market': 'crypto',
 'symbols': ['ARBUSDT'],
 'strategy_config': {'name': 'TITAN-PRIME V4.1 [PG 3.5%/12h + RB3 + BB2 + H5/H2b + S1-BE]',
                     'version': '2.0',
                     'indicators': [{'name': 'ppdd_ob_gate',
                                     'enabled': True,
                                     'params': {'timeframe': '4h',
                                                'pivot_lookup': 1,
                                                'level_source': 'wick_max',
                                                'break_bars': 2,
                                                'require_green': True,
                                                'relock_below': True,
                                                'initial_open': True,
                                                'htf_mode': 'confirmed'}},
                                    {'name': 'trend_fractal',
                                     'type': 'trend',
                                     'params': {'periods': [25], 'pivot_mode': 'tradingview'},
                                     'enabled': True}],
                     'entry_rules': [{'name': 'PPDD OB 4h Gate',
                                      'condition': {'type': 'indicator_value',
                                                    'operator': '>',
                                                    'left_value': 'indicator:ppdd_ob_gate:ppdd_gate_on',
                                                    'right_value': 0.5},
                                      'position_side': 'long',
                                      'weight': 1,
                                      'enabled': True}],
                     'exit_rules': [],
                     'execution_gates': [{'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_upper',
                                          'require': 'price_above',
                                          'name': 'TRF-P25-ENTRY1'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_bias',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'TRF-P25-CLOSE1'}]},
 'initial_capital': 300.0,
 'position_sizing': 'fixed_usd',
 'position_size_percent': 0.1,
 'max_positions': 1,
 'pyramid_only_in_profit': False,
 'pyramid_max_distance_from_first_pct': None,
 'compounding': False,
 'multi_position_compounding': False,
 'position_size_usd': 100.0,
 'commission_rate': 0.0,
 'slippage_percent': 0.0,
 'fill_model': 'next_open',
 'stop_loss_percent': None,
 'take_profit_percent': None,
 'take_profit_splits': [{'gain_percent': 3.5, 'size_percent': 5.0},
                        {'gain_percent': 8.0, 'size_percent': 5.0}],
 'structure_split_exits': None,
 'dca_rebuy_drops_pct': None,
 'trailing_stop_percent': 6.5,
 'trailing_stop_mode': None,
 'tp_step_sl_enabled': True,
 'trailing_activate_after_tp': 2,
 'max_entry_candle_jump_pct': 4.0,
 'pump_guard_cooldown_hours': 12.0,
 'macd_matrix_export_enabled': False,
 'macd_matrix_export_keys': [],
 'macd_matrix_auto_export_used': False,
 'macd_matrix_entry_rules': [{'left': '1h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'above_zero'},
                             {'left': '5m_6_13_4.signal', 'op': '>', 'right': 0},
                             {'left': '1d_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4', 'op': 'is_positive'},
                             {'left': '3d_6_13_4', 'op': 'is_positive'},
                             {'left': '1w_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4.line', 'op': '>', 'right': '1d_12_26_4.line'},
                             {'mode': 'min_pass',
                              'min_pass': 8,
                              'rules': [{'left': '1h_6_13_4', 'op': 'is_positive'},
                                        {'left': '1d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_12_26_4', 'op': 'is_positive'},
                                        {'left': '3d_12_26_4', 'op': 'is_positive'},
                                        {'left': '1w_6_13_4', 'op': 'is_positive'},
                                        {'left': '1w_18_39_4', 'op': 'is_positive'},
                                        {'left': '2w_12_26_2', 'op': 'is_positive'},
                                        {'left': '1mo_12_26_2', 'op': 'is_positive'}]},
                             {'mode': 'any',
                              'rules': [{'left': '5m_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_6_13_4.hist',
                                         'op': '<',
                                         'right': '5m_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '4h_6_13_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '4h_6_13_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '1m_6_13_4.signal',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]}],
 'macd_matrix_entry_mode': 'all',
 'macd_matrix_entry_min_pass': None,
 'macd_matrix_exit_rules': [{'left': '4h_12_26_4', 'op': 'is_negative', 'confirm_bars': 2},
                            {'left': '1h_12_26_4', 'op': 'is_negative', 'confirm_bars': 2}],
 'macd_matrix_exit_mode': 'all',
 'macd_matrix_exit_min_pass': None,
 'trailing_reclaim_gate': True,
 'trailing_reclaim_bars': 2,
 'trailing_reclaim_initial_usd': None,
 'trailing_reclaim_boosted_usd': None,
 'trailing_reclaim_cycle_col': None,
 'trailing_reclaim_auto_buy': False,
 'trailing_reclaim_require_green': False,
 'trailing_reclaim_persist': False,
 'pdd_macd_exit_enabled': True,
 'pdd_macd_mfe_min_pct': 25.0,
 'pdd_macd_dd_pct': 4.5,
 'pdd_macd_key': '15m_12_26_4',
 'bearish_fvg_gate_enabled': True,
 'bearish_fvg_timeframes': ['1d', '1h'],
 'bearish_fvg_max_dist_pct': 3.0,
 'bearish_fvg_max_age_bars': 100,
 'bearish_fvg_max_boxes': 10,
 'max_daily_loss_percent': None,
 'enable_short_selling': False,
 'enable_margin': False,
 'leverage': 1.0,
 'require_confirmation': False,
 'execution_timeframe': None,
 'green_confirm_candles': 2,
 'exit_strategy': None}


AEGIS_TITAN_V1: Dict[str, Any] = {'name': 'AEGIS-TITAN V4 (إيجيس-تايتن) — PG 4%/12h · SL -5% · 95% Mega-Runner · S8+TR9',
 'description': 'استراتيجية AEGIS-TITAN V4 المعتمدة (البطل #2): ترقية V4 بحارس الشمعات الصاروخية '
                '(PG 4%/12h · أقل تراجع MDD 3.84%) + درع وقف خسارة -5% + جني 5% عند +5% لتفعيل '
                'التعادل BE 0% مع إبقاء 95% للصاروخ + منع القمم F08 + 1m/5m + خروج S8 + تريلينق 9%.',
 'mode': 'standard',
 'start_date': '2026-01-01T00:00:00Z',
 'end_date': '2026-12-17T18:00:00Z',
 'days': None,
 'timeframe': '1m',
 'timezone': 'UTC',
 'tz_offset_minutes': 0,
 'market': 'crypto',
 'symbols': ['ARBUSDT'],
 'strategy_config': {'name': 'TITAN-PRIME V4.1 [PG 3.5%/12h + RB3 + BB2 + H5/H2b + S1-BE]',
                     'version': '2.0',
                     'indicators': [{'name': 'ppdd_ob_gate',
                                     'enabled': True,
                                     'params': {'timeframe': '4h',
                                                'pivot_lookup': 1,
                                                'level_source': 'wick_max',
                                                'break_bars': 2,
                                                'require_green': True,
                                                'relock_below': True,
                                                'initial_open': True,
                                                'htf_mode': 'confirmed'}},
                                    {'name': 'trend_fractal',
                                     'type': 'trend',
                                     'params': {'periods': [25], 'pivot_mode': 'tradingview'},
                                     'enabled': True}],
                     'entry_rules': [{'name': 'PPDD OB 4h Gate',
                                      'condition': {'type': 'indicator_value',
                                                    'operator': '>',
                                                    'left_value': 'indicator:ppdd_ob_gate:ppdd_gate_on',
                                                    'right_value': 0.5},
                                      'position_side': 'long',
                                      'weight': 1,
                                      'enabled': True}],
                     'exit_rules': [],
                     'execution_gates': [{'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_upper',
                                          'require': 'price_above',
                                          'name': 'TRF-P25-ENTRY1'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_bias',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'TRF-P25-CLOSE1'}]},
 'initial_capital': 300.0,
 'position_sizing': 'fixed_usd',
 'position_size_percent': 0.1,
 'max_positions': 1,
 'pyramid_only_in_profit': False,
 'pyramid_max_distance_from_first_pct': None,
 'compounding': False,
 'multi_position_compounding': False,
 'position_size_usd': 100.0,
 'commission_rate': 0.0,
 'slippage_percent': 0.0,
 'fill_model': 'next_open',
 'stop_loss_percent': 5.0,
 'take_profit_percent': None,
 'take_profit_splits': [{'gain_percent': 5.0, 'size_percent': 5.0}],
 'structure_split_exits': None,
 'dca_rebuy_drops_pct': None,
 'trailing_stop_percent': 9.0,
 'trailing_stop_mode': None,
 'tp_step_sl_enabled': True,
 'trailing_activate_after_tp': None,
 'max_entry_candle_jump_pct': 3.5,
 'pump_guard_cooldown_hours': 12.0,
 'macd_matrix_export_enabled': False,
 'macd_matrix_export_keys': [],
 'macd_matrix_auto_export_used': False,
 'macd_matrix_entry_rules': [{'left': '1h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'above_zero'},
                             {'left': '5m_6_13_4.signal', 'op': '>', 'right': 0},
                             {'left': '1d_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4', 'op': 'is_positive'},
                             {'left': '3d_6_13_4', 'op': 'is_positive'},
                             {'left': '1w_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4.line', 'op': '>', 'right': '1d_12_26_4.line'},
                             {'mode': 'min_pass',
                              'min_pass': 8,
                              'rules': [{'left': '1h_6_13_4', 'op': 'is_positive'},
                                        {'left': '1d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_12_26_4', 'op': 'is_positive'},
                                        {'left': '3d_12_26_4', 'op': 'is_positive'},
                                        {'left': '1w_6_13_4', 'op': 'is_positive'},
                                        {'left': '1w_18_39_4', 'op': 'is_positive'},
                                        {'left': '2w_12_26_2', 'op': 'is_positive'},
                                        {'left': '1mo_12_26_2', 'op': 'is_positive'}]},
                             {'mode': 'any',
                              'rules': [{'left': '5m_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_6_13_4.hist',
                                         'op': '<',
                                         'right': '5m_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '4h_6_13_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '4h_6_13_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '1m_12_26_4.signal',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]},
                             {'left': '1m_6_13_4', 'op': 'is_positive'},
                             {'left': '5m_6_13_4', 'op': 'is_positive'},
                             {'mode': 'any',
                              'rules': [{'left': '15m_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '5m_6_13_4.hist',
                                         'op': '<',
                                         'right': '15m_12_26_4.signal'}]},
                             {'left': '15m_6_13_4', 'op': 'above_zero'},
                             {'left': '15m_12_26_4', 'op': 'above_zero'}],
 'macd_matrix_entry_mode': 'all',
 'macd_matrix_entry_min_pass': None,
 'macd_matrix_exit_rules': [{'mode': 'all',
                             'rules': [{'left': '4h_12_26_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 45},
                                       {'left': '1h_12_26_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 45}]},
                            {'mode': 'all',
                             'rules': [{'left': '4h_6_13_4', 'op': 'below_zero', 'confirm_bars': 5},
                                       {'left': '1h_6_13_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 5}]}],
 'macd_matrix_exit_mode': 'any',
 'macd_matrix_exit_min_pass': None,
 'trailing_reclaim_gate': True,
 'trailing_reclaim_bars': 3,
 'trailing_reclaim_initial_usd': None,
 'trailing_reclaim_boosted_usd': None,
 'trailing_reclaim_cycle_col': None,
 'trailing_reclaim_auto_buy': False,
 'trailing_reclaim_require_green': False,
 'trailing_reclaim_persist': False,
 'pdd_macd_exit_enabled': True,
 'pdd_macd_mfe_min_pct': 25.0,
 'pdd_macd_dd_pct': 4.5,
 'pdd_macd_key': '15m_12_26_4',
 'bearish_fvg_gate_enabled': True,
 'bearish_fvg_timeframes': ['1d', '1h'],
 'bearish_fvg_max_dist_pct': 3.0,
 'bearish_fvg_max_age_bars': 100,
 'bearish_fvg_max_boxes': 10,
 'max_daily_loss_percent': None,
 'enable_short_selling': False,
 'enable_margin': False,
 'leverage': 1.0,
 'require_confirmation': False,
 'execution_timeframe': None,
 'green_confirm_candles': 2,
 'exit_strategy': None}



# 🛡️ RM1-V2 LIVE CHAMPION — القالب الرسمي للاستراتيجية الحية المتداولة حالياً في الرادار والمنفّذ
RM1_V2_LIVE_CHAMPION: Dict[str, Any] = {'name': 'RM1-V2 LIVE CHAMPION — الاستراتيجية الحية المعتمدة (LL 15m + PPDD 4h + p25/p200 + ADX + '
         'RSI)',
 'description': 'القالب الرسمي لاستراتيجية RM1-V2 التي تعمل وتتداول حياً الآن في المحرك والرادار: '
                'بوابات هيكلية كاملة (LL 15m + PPDD OB 4h + ترند فركتالي + ماكد 1h/4h/1d/3d + '
                'ADX/DI + RSI C50) مع جني 5%/10%/15% وتريلينق 10% وخروج سلبية 4h+1h بشمعتين.',
 'mode': 'standard',
 'start_date': '2025-11-15T00:00:00Z',
 'end_date': '2026-12-16T00:00:00Z',
 'days': None,
 'timeframe': '1m',
 'timezone': 'UTC',
 'tz_offset_minutes': 0,
 'market': 'crypto',
 'symbols': ['ARBUSDT'],
 'strategy_config': {'name': 'PRO175+EXIT1 — RM1-V2 + p200 + خروج ماكدي 4س/1س (سلبيان دقيقتين '
                             'متتاليتين)',
                     'version': '1.0.0',
                     'description': 'PRO175 نفسه بت-بت (المرجع 10002446) + MACD-EXIT1: exit_rules '
                                    'جديدة تقرأ ind_lmr_exit_macd_neg_hit — تُشعل عندما يكون خط '
                                    'MACD(4h 12/26/4) وخط MACD(1h 12/26/4) سلبيين معاً لمدة '
                                    'دقيقتين متتاليتين (خروج فوري عند فتح الشمعة التالية — نفس '
                                    'دلالات exit_rules). التريلينق 10% + TP المقسم 5/10/15% + SL '
                                    '2% كما هي تماماً.',
                     'base_timeframe': '1m',
                     'position_side': 'long',
                     'indicators': [{'name': 'zigzag_fib_e2e_trendy_quantum_ema',
                                     'type': 'support_resistance',
                                     'params': {'mode': 'luxalgo',
                                                'length': 100,
                                                'touch_level': 0.618,
                                                'trend_periods': [7, 15, 25],
                                                'trend_confirm': 'majority',
                                                'trend_gate': 'none',
                                                'zone_gate': ['s1', 's2', 's3'],
                                                'ema_lengths': [50, 100, 200],
                                                'ema_resolution': '60',
                                                'ema_source': 'close',
                                                'ema_offset': 0,
                                                'ema_gate': ['s1', 's2', 's3'],
                                                'zone_exit_resolution': '5m',
                                                'zone_exit_length': 113,
                                                'struct_reversal_pct': 22,
                                                'zone_mode': 'll_high_break',
                                                'structure_resolution': '15m',
                                                'll_break_bars': 2,
                                                'll_break_require_green': True,
                                                'ema_stack_order': 'both',
                                                'ema_stack_mode': 'hierarchical',
                                                'ema_stack_base': 999},
                                     'enabled': True,
                                     'timeframe': '15m'},
                                    {'name': 'trend_fractal',
                                     'type': 'trend',
                                     'params': {'periods': [25, 50, 100, 200, 350],
                                                'pivot_mode': 'tradingview'},
                                     'enabled': True},
                                    {'name': 'lmr_gates',
                                     'type': 'momentum',
                                     'params': {'macd_upper_timeframe': '3D',
                                                'macd_upper_fast': 5,
                                                'macd_upper_slow': 11,
                                                'macd_upper_signal': 4,
                                                'macd_lower_timeframe': '1D',
                                                'macd_lower_fast': 12,
                                                'macd_lower_slow': 26,
                                                'macd_lower_signal': 4,
                                                'rsi_timeframe': '1D',
                                                'rsi_period': 10,
                                                'rsi_ma_length': 14,
                                                'rsi_bb_std': 2,
                                                'rsi_level': 50,
                                                'htf_mode': 'live',
                                                'warmup_days': 180,
                                                'rsi_cross_enabled': True,
                                                'rsi_cross_fast_timeframe': '1h',
                                                'rsi_cross_fast_period': 14,
                                                'rsi_cross_fast_ma_length': 14,
                                                'rsi_cross_fast_bb_std': 2,
                                                'rsi_cross_slow_timeframe': '1D',
                                                'rsi_cross_slow_period': 10,
                                                'rsi_cross_slow_ma_length': 14,
                                                'rsi_cross_slow_bb_std': 2,
                                                'rsi_cross_shade_color': 'rgba(255, 215, 0, 0.09)',
                                                'macd_require_positive': False,
                                                'exit_macd_enabled': True,
                                                'exit_macd_1_timeframe': '4h',
                                                'exit_macd_1_fast': 12,
                                                'exit_macd_1_slow': 26,
                                                'exit_macd_1_signal': 4,
                                                'exit_macd_2_timeframe': '1h',
                                                'exit_macd_2_fast': 12,
                                                'exit_macd_2_slow': 26,
                                                'exit_macd_2_signal': 4,
                                                'exit_macd_neg_bars': 2,
                                                'entry_macd_enabled': True,
                                                'entry_macd_1_timeframe': '4h',
                                                'entry_macd_1_fast': 12,
                                                'entry_macd_1_slow': 26,
                                                'entry_macd_1_signal': 4,
                                                'entry_macd_2_timeframe': '1h',
                                                'entry_macd_2_fast': 12,
                                                'entry_macd_2_slow': 26,
                                                'entry_macd_2_signal': 4,
                                                'rsi_cross_hold_until_zz_pivot': False,
                                                'macd_signal_ma_type': 'sma'},
                                     'enabled': True},
                                    {'name': 'adx_mtf',
                                     'enabled': True,
                                     'params': {'timeframe': '1h',
                                                'period': 14,
                                                'htf_mode': 'live'}},
                                    {'name': 'ppdd_ob_gate',
                                     'enabled': True,
                                     'params': {'timeframe': '4h',
                                                'pivot_lookup': 1,
                                                'level_source': 'wick_max',
                                                'break_bars': 1,
                                                'require_green': True,
                                                'relock_below': True,
                                                'initial_open': True,
                                                'htf_mode': 'confirmed'}}],
                     'execution_gates': [{'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_lmr_macd_ok',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'MACD-3D-1D-ONLY'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_lmr_entry_macd_ok',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'MACD-4H-1H-ONLY'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_upper',
                                          'require': 'price_above',
                                          'name': 'TRF-P25-ENTRY1'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_bias',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'TRF-P25-CLOSE1'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_adx_1h_value',
                                          'require': 'value_above',
                                          'value': 20.0,
                                          'name': 'ADX-MTF-1H-LIVE'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_ppdd_gate_on',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'PPDD-OB-4H-GATE'}],
                     'entry_rules': [{'name': 'RM1-PRO175 · LL + رصة EMA + RSI 1H>1D + MACD 3D>1D '
                                              '+ السعر فوق خط الترند الفركتالي p200 (الأهم '
                                              'تجريبياً)',
                                      'condition': {'type': 'and',
                                                    'conditions': [{'type': 'indicator_value',
                                                                    'operator': '>',
                                                                    'left_value': 'indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_zone_on',
                                                                    'right_value': 0.5},
                                                                   {'type': 'indicator_value',
                                                                    'operator': '>',
                                                                    'left_value': 'indicator:zigzag_fib_e2e_trendy_quantum_ema:zzfetqe_ema_stack_ok',
                                                                    'right_value': 0.5},
                                                                   {'type': 'indicator_value',
                                                                    'operator': '>',
                                                                    'left_value': 'indicator:lmr_gates:lmr_rsi_cross_shade_on',
                                                                    'right_value': 0.5},
                                                                   {'type': 'indicator_value',
                                                                    'operator': '>',
                                                                    'left_value': 'indicator:lmr_gates:lmr_macd_ok',
                                                                    'right_value': 0.5}]},
                                      'position_side': 'long',
                                      'weight': 1,
                                      'enabled': True}],
                     'exit_rules': [{'name': 'MACD-EXIT1 — خروج: MACD(4h 12/26/4) و MACD(1h '
                                             '12/26/4) سلبيان معاً دقيقتين متتاليتين '
                                             '(ind_lmr_exit_macd_neg_hit)',
                                     'condition': {'type': 'indicator_value',
                                                   'operator': '>',
                                                   'left_value': 'indicator:lmr_gates:lmr_exit_macd_neg_hit',
                                                   'right_value': 0.5},
                                     'exit_type': 'signal_exit',
                                     'value': None,
                                     'enabled': True}],
                     'risk_management': {'stop_loss_percentage': 2, 'take_profit_percentage': 99},
                     'filter_rules': []},
 'initial_capital': 300.0,
 'position_sizing': 'fixed_usd',
 'position_size_percent': 100.0,
 'max_positions': 1,
 'pyramid_only_in_profit': False,
 'pyramid_max_distance_from_first_pct': None,
 'compounding': False,
 'multi_position_compounding': False,
 'position_size_usd': 100.0,
 'commission_rate': 0.0,
 'slippage_percent': 0.0,
 'fill_model': 'next_open',
 'stop_loss_percent': None,
 'take_profit_percent': None,
 'take_profit_splits': [{'gain_percent': 5.0, 'size_percent': 25.0, 'name': None},
                        {'gain_percent': 10.0, 'size_percent': 25.0, 'name': None},
                        {'gain_percent': 15.0, 'size_percent': 25.0, 'name': None}],
 'structure_split_exits': None,
 'dca_rebuy_drops_pct': None,
 'trailing_stop_percent': 10.0,
 'trailing_stop_mode': None,
 'tp_step_sl_enabled': False,
 'trailing_activate_after_tp': None,
 'max_entry_candle_jump_pct': None,
 'pump_guard_cooldown_hours': 24.0,
 'trailing_reclaim_gate': True,
 'trailing_reclaim_bars': 2,
 'trailing_reclaim_initial_usd': None,
 'trailing_reclaim_boosted_usd': None,
 'trailing_reclaim_cycle_col': None,
 'trailing_reclaim_auto_buy': True,
 'trailing_reclaim_require_green': True,
 'trailing_reclaim_persist': True,
 'max_daily_loss_percent': None,
 'enable_short_selling': False,
 'enable_margin': False,
 'leverage': 1.0,
 'require_confirmation': False,
 'execution_timeframe': None,
 'green_confirm_candles': 2,
 'exit_strategy': None}



# 🏆 TITAN-PRIME V4.1 (تايتن-برايم V4.1) — البطل المطلق المعتمد (+851.99% خام / +761.79% صافي · PF 2.46 · MDD 3.77%)
#   📌 ترقية V4 → V4.1 (100% Zero-Code · إثبات محرك BacktestEngine الحقيقي على 22 عملة):
#     • max_entry_candle_jump_pct: 4.0% → 3.5% (مع تبريد 12 ساعة)
#     • trailing_reclaim_bars: 2 → 3 شموع تأكيد فوق قمة التريلينق
#     • ppdd_ob_gate.break_bars: 1 → 2 شمعتان لتأكيد اختراق PPDD OB 4h
#     • H5 (سقف تسارع 5m أمام إشارة 15m): 15m_12_26_4.signal <= 0 OR 5m_6_13_4.hist < 15m_12_26_4.signal
#     • H2b (تأكيد ماكد 15m فوق الصفر): 15m_6_13_4 above_zero + 15m_12_26_4 above_zero
#   📊 الأرقام المثبتة بالمحرك الحقيقي (22 عملة · 139.8 يوم نشاط فعلي في السوق فقط = 60.4% كاش آمن!):
#     • إجمالي 22 عملة: +851.99% خام (+761.79% صافي بعد عمولة 0.20% · +33.40% فوق V4!)
#     • إجمالي 20 عملة أساسية: +693.27% خام (+611.47% صافي · +38.27% فوق V4!)
#     • الصفقات: 451 (240✅ / 211❌ · WR 53.22%) · عامل الربح PF = 2.46 (+0.17!) · MDD = 3.77% (-0.31%!)
#     • كفاءة رأس المال: +6.09%/يوم خام (+5.45%/يوم صافي) · ENA +78.79% (PF 5.82) · OP +67.15% · INIT +121.6%
TITAN_PRIME_V1: Dict[str, Any] = {'name': 'TITAN-PRIME V4.6 (تايتن-برايم V4.6 · Vol + BTC + FVG + M25) — +1083.22% · PF 3.43 · MDD 2.91%!',
 'description': 'المتصدّر الأول المطلق V4.6 المعتمد (+1,083.22% خام / +1,005.62% صافي · PF 3.43 · MDD 2.91% · WR 56.70% · 22/22 عملة رابحة صافي!): '
                'V4.4 (FVG 1D+1h + 1d Shooting Star + BB L2) + حارس ذروة الحجم الانفجاري (1h RVOL≥7× L3 + 1d RVOL≥3× UW≥45% L1) '
                '+ حارس صدمة البيتكوين (BTC 12h ≤ -2.5% · تبريد 8س) '
                '+ صائد القمم PDD_MACD الحيّ (15m · MFE≥25% · DD≥4.5%) + جني 5% عند +5% (BE 0%) وتريلينق 9% + S8.',
 'mode': 'standard',
 'start_date': '2026-01-01T00:00:00Z',
 'end_date': '2026-12-17T18:00:00Z',
 'days': None,
 'timeframe': '1m',
 'timezone': 'UTC',
 'tz_offset_minutes': 0,
 'market': 'crypto',
 'symbols': ['ARBUSDT'],
 'strategy_config': {'name': 'TITAN-PRIME V4.6 [Vol-Climax + BTC-Shock + 1D-SS L2 + FVG 1D+1h + M25 DD4.5% 15m-Live + PG 3.5%/12h]',
                     'version': '2.0',
                     'indicators': [{'name': 'ppdd_ob_gate',
                                     'enabled': True,
                                     'params': {'timeframe': '4h',
                                                'pivot_lookup': 1,
                                                'level_source': 'wick_max',
                                                'break_bars': 2,
                                                'require_green': True,
                                                'relock_below': True,
                                                'initial_open': True,
                                                'htf_mode': 'confirmed'}},
                                    {'name': 'trend_fractal',
                                     'type': 'trend',
                                     'params': {'periods': [25], 'pivot_mode': 'tradingview'},
                                     'enabled': True}],
                     'entry_rules': [{'name': 'PPDD OB 4h Gate',
                                      'condition': {'type': 'indicator_value',
                                                    'operator': '>',
                                                    'left_value': 'indicator:ppdd_ob_gate:ppdd_gate_on',
                                                    'right_value': 0.5},
                                      'position_side': 'long',
                                      'weight': 1,
                                      'enabled': True}],
                     'exit_rules': [],
                     'execution_gates': [{'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_upper',
                                          'require': 'price_above',
                                          'name': 'TRF-P25-ENTRY1'},
                                         {'enabled': True,
                                          'on': 'entry',
                                          'side': 'long',
                                          'column': 'ind_trf_p25_bias',
                                          'require': 'value_above',
                                          'value': 0.5,
                                          'name': 'TRF-P25-CLOSE1'}]},
 'initial_capital': 300.0,
 'position_sizing': 'fixed_usd',
 'position_size_percent': 0.1,
 'max_positions': 1,
 'pyramid_only_in_profit': False,
 'pyramid_max_distance_from_first_pct': None,
 'compounding': False,
 'multi_position_compounding': False,
 'position_size_usd': 100.0,
 'commission_rate': 0.0,
 'slippage_percent': 0.0,
 'fill_model': 'next_open',
 'stop_loss_percent': None,
 'take_profit_percent': None,
 'take_profit_splits': [{'gain_percent': 5.0, 'size_percent': 5.0}],
 'structure_split_exits': None,
 'dca_rebuy_drops_pct': None,
 'trailing_stop_percent': 9.0,
 'trailing_stop_mode': None,
 'tp_step_sl_enabled': True,
 'trailing_activate_after_tp': None,
 'max_entry_candle_jump_pct': 3.5,
 'pump_guard_cooldown_hours': 12.0,
 'macd_matrix_export_enabled': False,
 'macd_matrix_export_keys': [],
 'macd_matrix_auto_export_used': False,
 'macd_matrix_entry_rules': [{'left': '1h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_12_26_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'is_positive'},
                             {'left': '4h_6_13_4', 'op': 'above_zero'},
                             {'left': '5m_6_13_4.signal', 'op': '>', 'right': 0},
                             {'left': '1d_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4', 'op': 'is_positive'},
                             {'left': '3d_6_13_4', 'op': 'is_positive'},
                             {'left': '1w_12_26_4', 'op': 'is_positive'},
                             {'left': '3d_5_11_4.line', 'op': '>', 'right': '1d_12_26_4.line'},
                             {'mode': 'min_pass',
                              'min_pass': 8,
                              'rules': [{'left': '1h_6_13_4', 'op': 'is_positive'},
                                        {'left': '1d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_6_13_4', 'op': 'is_positive'},
                                        {'left': '2d_12_26_4', 'op': 'is_positive'},
                                        {'left': '3d_12_26_4', 'op': 'is_positive'},
                                        {'left': '1w_6_13_4', 'op': 'is_positive'},
                                        {'left': '1w_18_39_4', 'op': 'is_positive'},
                                        {'left': '2w_12_26_2', 'op': 'is_positive'},
                                        {'left': '1mo_12_26_2', 'op': 'is_positive'}]},
                             {'mode': 'any',
                              'rules': [{'left': '5m_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_6_13_4.hist',
                                         'op': '<',
                                         'right': '5m_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '4h_6_13_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '15m_12_26_4.hist',
                                         'op': '<',
                                         'right': '4h_6_13_4.signal'}]},
                             {'mode': 'any',
                              'rules': [{'left': '1h_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '1m_12_26_4.signal',
                                         'op': '<',
                                         'right': '1h_12_26_4.signal'}]},
                             {'left': '1m_6_13_4', 'op': 'is_positive'},
                             {'left': '5m_6_13_4', 'op': 'is_positive'},
                             {'mode': 'any',
                              'rules': [{'left': '15m_12_26_4.signal', 'op': '<=', 'right': 0},
                                        {'left': '5m_6_13_4.hist',
                                         'op': '<',
                                         'right': '15m_12_26_4.signal'}]},
                             {'left': '15m_6_13_4', 'op': 'above_zero'},
                             {'left': '15m_12_26_4', 'op': 'above_zero'}],
 'macd_matrix_entry_mode': 'all',
 'macd_matrix_entry_min_pass': None,
 'macd_matrix_exit_rules': [{'mode': 'all',
                             'rules': [{'left': '4h_12_26_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 45},
                                       {'left': '1h_12_26_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 45}]},
                            {'mode': 'all',
                             'rules': [{'left': '4h_6_13_4', 'op': 'below_zero', 'confirm_bars': 5},
                                       {'left': '1h_6_13_4',
                                        'op': 'is_negative',
                                        'confirm_bars': 5}]}],
 'macd_matrix_exit_mode': 'any',
 'macd_matrix_exit_min_pass': None,
 'trailing_reclaim_gate': True,
 'trailing_reclaim_bars': 3,
 'trailing_reclaim_initial_usd': None,
 'trailing_reclaim_boosted_usd': None,
 'trailing_reclaim_cycle_col': None,
 'trailing_reclaim_auto_buy': False,
 'trailing_reclaim_require_green': False,
 'trailing_reclaim_persist': False,
 'pdd_macd_exit_enabled': True,
 'pdd_macd_mfe_min_pct': 25.0,
 'pdd_macd_dd_pct': 4.5,
 'pdd_macd_key': '15m_12_26_4',
 'bearish_fvg_gate_enabled': True,
 'bearish_fvg_timeframes': ['1d', '1h'],
 'bearish_fvg_max_dist_pct': 3.0,
 'bearish_fvg_max_age_bars': 100,
 'bearish_fvg_max_boxes': 10,
 'daily_shooting_star_gate_enabled': True,
 'daily_shooting_star_lookback_bars': 2,
 'daily_shooting_star_bb_std': 2.0,
 'volume_climax_gate_enabled': True,
 'volume_climax_h1_rvol': 7.0,
 'volume_climax_h1_lookback': 3,
 'volume_climax_d1_rvol': 3.0,
 'volume_climax_d1_uw_min': 0.45,
 'volume_climax_d1_lookback': 1,
 'btc_shock_gate_enabled': True,
 'btc_shock_window_hours': 12,
 'btc_shock_drop_pct': -2.5,
 'btc_shock_cooldown_hours': 8,
 'max_daily_loss_percent': None,
 'enable_short_selling': False,
 'enable_margin': False,
 'leverage': 1.0,
 'require_confirmation': False,
 'execution_timeframe': None,
 'green_confirm_candles': 2,
 'exit_strategy': None}



def _build_titan_prime_6m5_preset() -> Dict[str, Any]:
    """⚡ TITAN-PRIME V4.6-6M (5/6) — نسخة منفصلة خالية تماماً من 1w_18_39_4 و 2w_12_26_2 و 1mo_12_26_2."""
    from copy import deepcopy
    p = deepcopy(TITAN_PRIME_V1)
    p["name"] = "TITAN-PRIME V4.6-6M ⚡ (5/6 · بدون 1w18/2w/1mo · Vol + BTC + FVG + M25)"
    p["description"] = (
        "الاستراتيجية الحية المعتمدة الجديدة (V4.6-6M · 5/6 · +1,102.64% خام / +1,011.44% صافي · +20.72% في الـ 20 عملة الأساسية · PF 3.04 · MDD 3.19%): "
        "إزالة الماكدات الثلاثة البطيئة (1w_18_39_4 · 2w_12_26_2 · 1mo_12_26_2) نهائياً والاعتماد على تناغم 5/6 من الـ 6 ماكدات السريعة فقط "
        "+ كامل دروع V4.6 (Vol Climax + BTC Shock + 1D-SS + FVG 1D+1h + صائد القمم الحيّ PDD_MACD 15m + جني 5% BE 0% وتريلينق 9% + S8)."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = "TITAN-PRIME V4.6-6M (5/6)"
    _FAST_6M = [
        {"left": "1h_6_13_4", "op": "is_positive"},
        {"left": "1d_6_13_4", "op": "is_positive"},
        {"left": "2d_6_13_4", "op": "is_positive"},
        {"left": "2d_12_26_4", "op": "is_positive"},
        {"left": "3d_12_26_4", "op": "is_positive"},
        {"left": "1w_6_13_4", "op": "is_positive"},
    ]
    p["daily_shooting_star_invalidate_above_high"] = True
    p["quote_vol_gate_enabled"] = False
    p["min_quote_vol_24h_usd"] = 2_000_000.0
    p["orderbook_depth_gate_enabled"] = False
    p["min_orderbook_depth_2pct_usd"] = 100_000.0
    for r in p.get("macd_matrix_entry_rules") or []:
        if isinstance(r, dict) and r.get("mode") == "min_pass":
            r["min_pass"] = 5
            r["rules"] = deepcopy(_FAST_6M)
    return p


TITAN_PRIME_6M5_V1: Dict[str, Any] = _build_titan_prime_6m5_preset()


def _build_titan_omega4_preset() -> Dict[str, Any]:
    """🏆 TITAN-OMEGA_5A — البطل الحي المعتمد (+2,094.19% صافي · PF 2.480 · 86/86 R15 · 58/58 R20 · 54/65 عملة رابحة)."""
    from copy import deepcopy
    p = deepcopy(TITAN_PRIME_6M5_V1)
    p["name"] = "🏆 TITAN-OMEGA_5A (+2,094.19% · PF 2.48 · 86/86 صاروخ)"
    p["description"] = (
        "🏆 الاستراتيجية الحية المعتمدة TITAN-OMEGA_5A (ترقية OMEGA_4 بربط H_A3 بتبريد SIG_CD 12س · +2,094.19% صافي · +874.3% فوق TITAN-6M-5/6 · PF 2.480 · WR 52.9% · 1,147 صفقة · 54/65 عملة رابحة · 86/86 صاروخ R15 · 58/58 صاروخ R20 · متوسط/أقصى تراجع 3.78%/11.11%): "
        "نواة TITAN-6M (5/6) + 6 دروع زمنية وسيولة وبيتكوين (A1_R2 · A1_R3 · H_A3_RSI · H_VOL_R3D55 · A5_VOL_SLOPE · BTC_BLEED_V2 بإعفاء EX4) "
        "+ قفل التباطؤ BAR_B (48س/6س) + تبريد الإشارات الثابت SIG_CD 12س (مُفعَّل أيضاً من H_A3 لسدّ التسلّل) + قص الصفقات الخاملة E1 (24س) + قاع حماية الأرباح E2 (+18% → +9%)."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = "🏆 TITAN-OMEGA_5A"
    # ✅ تطابق 100% مع الإثبات التتابعي الحقيقي على 65 عملة (daily_shooting_star_invalidate_above_high=False)
    p["daily_shooting_star_invalidate_above_high"] = False
    p["omega4_guards_enabled"] = True
    p["omega4_a1_r2_enabled"] = True
    p["omega4_a1_r3_enabled"] = True
    p["omega4_h_a3_rsi_enabled"] = True
    p["omega4_h_vol_r3d55_enabled"] = True
    p["omega4_vol_slope_enabled"] = True
    p["omega4_btc_bleed_v2_enabled"] = True
    p["omega4_ex4_exempt_enabled"] = True
    p["omega4_bar_b_hysteresis_enabled"] = True
    p["omega4_sig_cd_enabled"] = True
    p["omega4_sig_cd_hours"] = 12.0
    p["omega4_e1_zombie_enabled"] = True
    p["omega4_e1_min_hours"] = 24.0
    p["omega4_e1_max_mfe_pct"] = 2.0
    p["omega4_e1_max_pnl_pct"] = -2.5
    p["omega4_e2_profit_floor_enabled"] = True
    p["omega4_e2_arm_mfe_pct"] = 18.0
    p["omega4_e2_lock_sl_pct"] = 9.0
    return p


TITAN_OMEGA_4_V1: Dict[str, Any] = _build_titan_omega4_preset()


def _build_titan_omega_rsi3d_preset() -> Dict[str, Any]:
    """🔥 TITAN-OMEGA-RSI3D — الذراع الثاني الموازي لـ TITAN-OMEGA_5A (إعفاء 3d_6_13_4 فقط + RSI(14) 3D > 50 فقط)."""
    from copy import deepcopy
    p = deepcopy(TITAN_OMEGA_4_V1)
    p["name"] = "🔥 TITAN-OMEGA-RSI3D (RSI 3D>50 · الذراع الثاني لـ DUAL · +1,647.29%)"
    p["description"] = (
        "🔥 الذراع الثاني الموازي المعتمد حيّاً بجوار TITAN-OMEGA_5A (+1,647.29% صافي منفرداً · 967 صفقة · PF 2.303 · 72 صاروخ R15 · "
        "ومعاً كـ DUAL = +3,741.48% صافي · PF 2.392 · 2,114 صفقة · 158 صاروخ R15): "
        "يستبدل شرط ماكد 3d (6/13/4) فقط بشرط RSI(14) 3D الحيّ المطابق لـ TradingView > 50 (دون مقارنة RSI 1W)، "
        "مع بقاء كامل شروط ودروع وخروج TITAN-OMEGA_5A وتبريد SIG_CD 12س المستقل تماماً."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = "🔥 TITAN-OMEGA-RSI3D"
    p["macd_matrix_entry_rules"] = [
        r for r in (p.get("macd_matrix_entry_rules") or [])
        if not (isinstance(r, dict) and r.get("left") == "3d_6_13_4")
    ]
    p["rsi_3d_1w_gate_enabled"] = True
    p["rsi_3d_require_gt_1w"] = False
    p["titan_omega_dual_enabled"] = False
    return p


TITAN_OMEGA_RSI3D_V1: Dict[str, Any] = _build_titan_omega_rsi3d_preset()


def _build_titan_omega_dual_preset() -> Dict[str, Any]:
    """⚡ TITAN-OMEGA-DUAL — المركزان المتوازيان معاً على شارت واحد (+3,741.48% صافي · PF 2.392 · 2,114 صفقة)."""
    from copy import deepcopy
    p = deepcopy(TITAN_OMEGA_4_V1)
    p["name"] = "⚡ TITAN-OMEGA-DUAL (مركزان متوازيان · OMEGA_5A + RSI3D · +3,741.48%)"
    p["description"] = (
        "⚡ الوضع الموحّد للمركزين المتوازيين على شارت واحد (+3,741.48% صافي · +4,164.28% خام · PF 2.392 · WR 53.1% · 2,114 صفقة · "
        "158 صاروخ R15 · 106 صاروخ R20 · 53/65 عملة رابحة · محفظة S20c +200.7% بـ MDD 9.01% و Calmar 18.94): "
        "يشغّل ذراع 🏆 TITAN-OMEGA_5A ([OMEGA-MACD-3D]) بالتوازي مع ذراع 🔥 TITAN-OMEGA-RSI3D ([OMEGA-RSI-3D > 50 فقط]) "
        "بتبريد SIG_CD 12س مستقل لكل ذراع وبلا ZZ 5m وبلا مقارنة RSI 1W."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = "⚡ TITAN-OMEGA-DUAL"
    p["titan_omega_dual_enabled"] = True
    p["rsi_3d_require_gt_1w"] = False
    return p


TITAN_OMEGA_DUAL_V1: Dict[str, Any] = _build_titan_omega_dual_preset()


def _build_titan_scalp_34_preset() -> Dict[str, Any]:
    """⚡ TITAN-SCALP 3/4 — محرك السكالبينق السريع المستقل (+794.43% خام / +542.23% صافي · TP +3% 100% / SL -4%)."""
    from copy import deepcopy
    p = deepcopy(TITAN_PRIME_6M5_V1)
    p["quote_vol_gate_enabled"] = False
    p["min_quote_vol_24h_usd"] = 2_000_000.0
    p["orderbook_depth_gate_enabled"] = False
    p["min_orderbook_depth_2pct_usd"] = 100_000.0
    p["name"] = "⚡ TITAN-SCALP 3/4 (TP +3% / SL -4%)"
    p["description"] = (
        "⚡ محرك السكالبينق السريع المستقل TITAN-SCALP 3/4 (+794.43% خام / +542.23% صافي · 1,261 صفقة · WR 61.86% · PF 1.53 · MDD 4.36% · 21/22 رابحة): "
        "نفس دخول ودروع TITAN-PRIME V4.6-6M (5/6) لحظياً مع إغلاق كامل 100% عند +3.0% ووقف خسارة ثابت -4.0%."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = "⚡ TITAN-SCALP 3/4"
    p["take_profit_percent"] = None
    p["take_profit_splits"] = [{"gain_percent": 3.0, "size_percent": 100.0}]
    p["stop_loss_percent"] = 4.0
    p["tp_step_sl_enabled"] = False
    p["max_entry_candle_jump_pct"] = 3.5
    p["pump_guard_cooldown_hours"] = 1.0
    return p


TITAN_SCALP_34_V1: Dict[str, Any] = _build_titan_scalp_34_preset()


def _build_scalp_omega_preset(*, tp_pct: float = 3.0) -> Dict[str, Any]:
    """⚡ SCALP-OMEGA 3/4 (ARM2: TP+3%/SL-4%) و 🚀 SCALP-OMEGA 5/4 (ARM3: TP+5%/SL-4%)."""
    from copy import deepcopy
    p = deepcopy(TITAN_SCALP_34_V1)
    is_54 = float(tp_pct) >= 4.5
    if is_54:
        p["name"] = "🚀 SCALP-OMEGA 5/4 (+1,063.0% · PF 1.85 · Calmar 8.01 · TP+5%/SL-4%)"
        p["description"] = (
            "🚀 الاستراتيجية المستقلة SCALP-OMEGA 5/4 (ARM3_B_SNIPER_TP5_WILDER_CD2 · إثبات BacktestEngine على 65/65 عملة × 403.6 يوم: "
            "+1,063.0% صافي @0.20% · +953.1% صافي @0.30% · 1,099 صفقة (-70.7% من السكالب الأصلي) · WR 52.9% · PF 1.849/1.659 · 4/4 أرباع · "
            "48W/17L · Calmar 8.01 · MDD 6.13% · +842.3% تحت -40bps+0.30%): "
            "نواة TITAN-SCALP + دروع الماكرو والسيولة (BTC_NONBULL_R3D50 + BTC_CALM_HIGH_ATR Wilder + LIQ_THIN_DRY + FAST_SL_60M_CD4H) "
            "+ تبريد SIG_CD 2س مستقل + هدف TP +5.0% (100%) ووقف خسارة ثابت SL -4.0%."
        )
        if isinstance(p.get("strategy_config"), dict):
            p["strategy_config"]["name"] = "🚀 SCALP-OMEGA 5/4"
    else:
        p["name"] = "⚡ SCALP-OMEGA 3/4 (+843.7% · WR 63.7% · PF 1.72 · Calmar 6.85 · TP+3%/SL-4%)"
        p["description"] = (
            "⚡ الاستراتيجية المستقلة SCALP-OMEGA 3/4 (ARM2_A_SNIPER_WILDER_CD2 · إثبات BacktestEngine على 65/65 عملة × 403.6 يوم: "
            "+843.7% صافي @0.20% · +701.7% صافي @0.30% · 1,420 صفقة · WR 63.7% · PF 1.718/1.505 · Calmar 6.85 · MDD 5.74% · SB 4.2% · "
            "+582.5% تحت -40bps+0.30%): "
            "نواة TITAN-SCALP + دروع الماكرو والسيولة (BTC_NONBULL_R3D50 + BTC_CALM_HIGH_ATR Wilder + LIQ_THIN_DRY + FAST_SL_60M_CD4H) "
            "+ تبريد SIG_CD 2س مستقل + هدف TP +3.0% (100%) ووقف خسارة ثابت SL -4.0%."
        )
        if isinstance(p.get("strategy_config"), dict):
            p["strategy_config"]["name"] = "⚡ SCALP-OMEGA 3/4"
    p["take_profit_percent"] = None
    p["take_profit_splits"] = [{"gain_percent": float(tp_pct), "size_percent": 100.0}]
    p["stop_loss_percent"] = 4.0
    p["tp_step_sl_enabled"] = False
    p["daily_shooting_star_invalidate_above_high"] = False
    p["omega4_guards_enabled"] = True
    p["omega4_scalp_sniper_enabled"] = True
    p["omega4_fast_sl_cd_enabled"] = True
    p["omega4_fast_sl_max_minutes"] = 60.0
    p["omega4_fast_sl_cd_hours"] = 4.0
    p["omega4_sig_cd_enabled"] = True
    p["omega4_sig_cd_hours"] = 2.0
    p["omega4_e1_zombie_enabled"] = False
    p["omega4_e2_profit_floor_enabled"] = False
    return p


SCALP_OMEGA_V1: Dict[str, Any] = _build_scalp_omega_preset(tp_pct=3.0)
SCALP_OMEGA_54_V1: Dict[str, Any] = _build_scalp_omega_preset(tp_pct=5.0)


def _build_titan_rsi3d_dual_preset() -> Dict[str, Any]:
    """⚡ TITAN-RSI3D-DUAL — استراتيجية مستنسخة مستقلة بمركزين متوازيين (بدون 4h 6/13/4 كلياً)."""
    import json as _json
    from copy import deepcopy
    p = deepcopy(TITAN_PRIME_6M5_V1)
    p["volume_climax_gate_enabled"] = True
    p["volume_climax_h1_breakout_mode"] = True
    p["quote_vol_gate_enabled"] = False
    p["orderbook_depth_gate_enabled"] = False
    p["titan_rsi3d_dual_enabled"] = True
    p["rsi_3d_1w_gate_enabled"] = False
    new_entry = []
    # ✅ TITAN-RSI3D-DUAL-STRICT-1D3D1: منع إعفاء 1d / 2d / 3d في الإدراج الجديد (شروط رئيسية صارمة)
    # مع إبقاء الإعفاء للأسبوعي (1w) فقط عند الإدراج الجديد + إبقاء 4h (6/13/4) محذوفاً كلياً!
    _STRICT_NO_GRACE_PREFIXES = ("1d_", "2d_", "3d_")
    def _tag_no_grace(rule_obj):
        r2 = deepcopy(rule_obj)
        if isinstance(r2, dict):
            if "rules" in r2 and isinstance(r2["rules"], list):
                r2["rules"] = [_tag_no_grace(sub) for sub in r2["rules"]]
            else:
                lf = str(r2.get("left") or "")
                rf = str(r2.get("right") or "")
                if lf.startswith(_STRICT_NO_GRACE_PREFIXES) or rf.startswith(_STRICT_NO_GRACE_PREFIXES):
                    r2["grace"] = False
        return r2

    for r in p.get("macd_matrix_entry_rules") or []:
        if not isinstance(r, dict):
            continue
        if "4h_6_13_4" in _json.dumps(r):
            continue
        if r.get("left") == "3d_6_13_4":
            r_strict = _tag_no_grace(r)
            new_entry.append(r_strict)
            new_entry.append({"left": "3d_6_13_4", "op": "above_zero", "grace": False})
            continue
        new_entry.append(_tag_no_grace(r))
    p["macd_matrix_entry_rules"] = new_entry
    p["macd_matrix_exit_rules"] = [
        r for r in (p.get("macd_matrix_exit_rules") or [])
        if "4h_6_13_4" not in _json.dumps(r)
    ]
    p["name"] = "⚡ TITAN-RSI3D-DUAL (MACD 3D>0 + RSI 3D>50 & >1W · كسر خط الكليماكس)"
    p["description"] = (
        "استراتيجية مستنسخة ومستقلة عن TITAN-6M-5/6 (بدون 4h 6/13/4 وبدون ترند p25 · 1d/3d إلزامي بلا إعفاء · 1w مُعفى عند الإدراج · "
        "كسر خط الكليماكس 1h بدلاً من تجميد 3 ساعات مع إبقاء حارس اليومي 1d): "
        "تفتح دخولين متوازيين مستقلين عند تحقق MACD 3D (6/13/4) إيجابياً وفوق الصفر "
        "و/أو تحقق RSI(14) 3D الحي اللحظي > 50 وفوق RSI(14) 1W الحي اللحظي — مع اشتراط عدم تجاوز RSI 3D للـ 50 قبل كسر خط الكليماكس 1h."
    )
    if isinstance(p.get("strategy_config"), dict):
        p["strategy_config"]["name"] = p["name"]
        # ✅ إلغاء الترند الفركتالي p25 كلياً من TITAN-RSI3D-DUAL (أمر صاحب القرار 2026-12-26)
        p["strategy_config"]["indicators"] = [
            ind for ind in (p["strategy_config"].get("indicators") or [])
            if not (isinstance(ind, dict) and ind.get("name") == "trend_fractal")
        ]
        p["strategy_config"]["execution_gates"] = [
            g for g in (p["strategy_config"].get("execution_gates") or [])
            if not (isinstance(g, dict) and "trf_p25" in str(g.get("column") or ""))
        ]
    return p


TITAN_RSI3D_DUAL_V1: Dict[str, Any] = _build_titan_rsi3d_dual_preset()


def _build_rm1_v2_upgraded_preset(
    *,
    name: str,
    description: str,
    pg_jump: float,
    adx_min: float,
    relax_ema2: bool,
    relax_no3d: bool,
    pg_cooldown: float = 12.0,
) -> Dict[str, Any]:
    """بناء قوالب RM1-p25 V2 المعتمدة والموثّقة (A5_UltraClean_V2 و B4_No3D_EMA2_ADX15_Exit45m)."""
    from copy import deepcopy
    p = deepcopy(RM1_V2_LIVE_CHAMPION)
    p["name"] = name
    p["description"] = description
    p["stop_loss_percent"] = None
    p["take_profit_splits"] = [{"gain_percent": 5.0, "size_percent": 5.0}]
    p["trailing_stop_percent"] = 9.0
    p["tp_step_sl_enabled"] = True
    p["max_entry_candle_jump_pct"] = pg_jump
    p["pump_guard_cooldown_hours"] = pg_cooldown
    p["trailing_reclaim_gate"] = True
    p["trailing_reclaim_bars"] = 3
    p["pdd_macd_exit_enabled"] = True
    p["pdd_macd_mfe_min_pct"] = 25.0
    p["pdd_macd_dd_pct"] = 4.5
    p["pdd_macd_key"] = "15m_12_26_4"
    p["bearish_fvg_gate_enabled"] = True
    p["bearish_fvg_timeframes"] = ["1d", "1h"]
    p["bearish_fvg_max_dist_pct"] = 3.0
    p["bearish_fvg_max_age_bars"] = 100
    p["bearish_fvg_max_boxes"] = 10
    p["daily_shooting_star_gate_enabled"] = True
    p["daily_shooting_star_lookback_bars"] = 3
    p["daily_shooting_star_bb_std"] = 2.0
    p["daily_shooting_star_invalidate_above_high"] = False
    p["volume_climax_gate_enabled"] = True
    p["volume_climax_h1_rvol"] = 7.0
    p["volume_climax_h1_lookback"] = 3
    p["volume_climax_d1_rvol"] = 3.0
    p["volume_climax_d1_uw_min"] = 0.45
    p["volume_climax_d1_lookback"] = 1
    p["btc_shock_gate_enabled"] = True
    p["btc_shock_window_hours"] = 12
    p["btc_shock_drop_pct"] = -2.5
    p["btc_shock_cooldown_hours"] = 8
    p["quote_vol_gate_enabled"] = False
    p["min_quote_vol_24h_usd"] = 2_000_000.0
    p["orderbook_depth_gate_enabled"] = False
    p["min_orderbook_depth_2pct_usd"] = 100_000.0

    sc = p.get("strategy_config") or {}
    sc["name"] = name
    for ind in sc.get("indicators") or []:
        if ind.get("name") == "lmr_gates":
            ind["params"]["exit_macd_neg_bars"] = 45
            if relax_no3d:
                ind["params"]["macd_upper_timeframe"] = "1D"
                ind["params"]["macd_upper_fast"] = 12
                ind["params"]["macd_upper_slow"] = 26
                ind["params"]["macd_upper_signal"] = 4
        elif ind.get("name") == "zigzag_fib_e2e_trendy_quantum_ema" and relax_ema2:
            ind["params"]["ema_lengths"] = [50, 100]
    for g in sc.get("execution_gates") or []:
        if g.get("column") == "ind_adx_1h_value":
            g["value"] = adx_min
    sc.setdefault("execution_gates", []).append({
        "enabled": True,
        "on": "entry",
        "side": "long",
        "column": "ind_adx_1h_di_bull",
        "require": "value_above",
        "value": 0.5,
        "name": "ADX-1H-DI-BULL",
    })
    return p


RM1_P25_A5_V2: Dict[str, Any] = _build_rm1_v2_upgraded_preset(
    name="RM1-P25 V2 🛡️ (A5_UltraClean_V2 · PG 10%/1h)",
    description="بطل المسار (أ) المعتمد حيّاً في المحرك: RM1-p25 + (+DI>-DI 1h) + 5 دروع غير ماكدية (FVG 1D+1h · 1d-SS L3 · Vol Climax · BTC Shock · PG 10%/1h) + جني 5%×5% BE 0% + تريلينق 9% + PDD 15m + خروج 4h+1h 45د.",
    pg_jump=10.0,
    adx_min=20.0,
    relax_ema2=False,
    relax_no3d=False,
    pg_cooldown=1.0,
)

RM1_B4_V2: Dict[str, Any] = _build_rm1_v2_upgraded_preset(
    name="RM1-B4 V2 🚀 (B4_No3D_EMA2_ADX15_Exit45m · +405.66% خام · تداخل 34.5%)",
    description="بطل المسار (ب) الموثّق وجاهز للتفعيل عند الحاجة: بدون 3D MACD (1D+4h+1h) + EMA50/100 + ADX 1h>15 مع (+DI>-DI) + 5 دروع غير ماكدية (PG 4%/12h) + جني 5%×5% BE 0% + تريلينق 9% + PDD 15m + خروج 45د.",
    pg_jump=4.0,
    adx_min=15.0,
    relax_ema2=True,
    relax_no3d=True,
)


def _build_rm1_omega_preset() -> Dict[str, Any]:
    """🛡️ RM1-OMEGA — ترقية RM1-p25 V2 المُثبَتة على 65 عملة × 403.6 يوم (+1,172.07% صافي · PF 2.048 · Calmar 5.12)."""
    from copy import deepcopy
    p = deepcopy(RM1_P25_A5_V2)
    p["name"] = "🛡️ RM1-OMEGA (+1,172.07% · PF 2.05 · Calmar 5.12)"
    p["description"] = (
        "🛡️ البطل المطوّر المستقل RM1-OMEGA (إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم: "
        "+1,172.07% صافي · +486.72% فوق RM1-p25 V2 · PF 2.048 · WR 54.1% · 752 صفقة · H1 +171.2% · 50/64 عملة تحسّنت · "
        "محفظة S20c +58.2% بـ MDD 10.04% و Calmar 5.12 = 3.12×!): "
        "نواة RM1-p25 V2 + درع A1 (ADX 1h مغلق <34 + صعود 6س >12% + CD 12س) + درع S1 (سيولة <1.05 + RSI 3D>55 مع BAR_B 6س + CD 12س) "
        "+ درع S2 (RVOL 1h<1.30 + ATR% 1h>2.80% بلا تبريد 0h CD) + بنود O4_NONBTC (بدون BTC_BLEED) "
        "+ قاع حماية الأرباح E2 بطبقتين (+14%→+6% و +18%→+10%)."
    )
    sc = p.get("strategy_config") or {}
    sc["name"] = "🛡️ RM1-OMEGA"
    for ind in sc.get("indicators") or []:
        if ind.get("name") == "trend_fractal":
            ind["params"]["periods"] = [25]
    p["macd_matrix_export_enabled"] = False
    p["macd_matrix_export_keys"] = ["1d_12_26_4"]
    p["omega4_guards_enabled"] = True
    p["omega4_a1_r2_enabled"] = True
    p["omega4_a1_r3_enabled"] = True
    p["omega4_h_a3_rsi_enabled"] = True
    p["omega4_h_vol_r3d55_enabled"] = True
    p["omega4_vol_slope_enabled"] = True
    p["omega4_btc_bleed_v2_enabled"] = False
    p["omega4_ex4_exempt_enabled"] = False
    p["omega4_bar_b_hysteresis_enabled"] = True
    p["omega4_sig_cd_enabled"] = True
    p["omega4_sig_cd_hours"] = 12.0
    p["omega4_rm1_a1_enabled"] = True
    p["omega4_rm1_a1_adx_max"] = 34.0
    p["omega4_rm1_a1_ru6h_min"] = 12.0
    p["omega4_rm1_s2_enabled"] = True
    p["omega4_rm1_s2_rvol_max"] = 1.30
    p["omega4_rm1_s2_atr1h_min"] = 2.80
    p["omega4_e1_zombie_enabled"] = False
    p["omega4_e2_profit_floor_enabled"] = True
    p["omega4_e2_tier1_arm_mfe_pct"] = 14.0
    p["omega4_e2_tier1_lock_sl_pct"] = 6.0
    p["omega4_e2_arm_mfe_pct"] = 18.0
    p["omega4_e2_lock_sl_pct"] = 10.0
    return p


RM1_OMEGA_V1: Dict[str, Any] = _build_rm1_omega_preset()


def _build_rm1_omega_v2_preset() -> Dict[str, Any]:
    """🏆 RM1-OMEGA V2 — البطل الكامل المعتمد (إثبات BacktestEngine على 65 عملة × 403.6 يوم: +1,496.01% صافي · WR 59.50% · PF 2.694 · Calmar 11.64)."""
    from copy import deepcopy
    p = deepcopy(RM1_P25_A5_V2)
    p["name"] = "🏆 RM1-OMEGA V2 (+1,496.01% · WR 59.5% · PF 2.69 · Calmar 11.64)"
    p["description"] = (
        "🏆 البطل المستقل المعتمد RM1-OMEGA V2 (إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم · مركز واحد 1.0×: "
        "+1,496.01% صافي · +323.95% فوق RM1-OMEGA V1 و +810.66% فوق RM1-p25 V2! · 637 صفقة · WR 59.50% · PF 2.694/2.481 · "
        "57/38 صاروخ (+2/+3 مُنقَذة!) · 54/65 عملة رابحة (47W/17L) · 147.5 يوم بالسوق · محفظة S20c +83.01% / 1h-MTM MDD 7.13% / Calmar 11.64 (2.42×!) / Sharpe 3.00): "
        "نواة RM1-p25 V2 + وضع إنقاذ الصواريخ RESCUE (إلغاء A1_R2 و A1_R3 وتقييد H_A3 بـ age_ppdd>0 + الإبقاء على RM1_A1 و S1 و S2 و A5) "
        "+ 5 دروع جولة ثانية سببية (A1_S05 · A1_S14 · A2_C6 · A4_R2 بتبريد SIG_CD 12س + A2_V5 خام بلا تبريد) "
        "+ 3 ترقيات خروج وحماية: قاع أرباح E2 ثلاثي (+14%→+6% / +18%→+10% / +20%→+12%) + قص الزومبي E1 (18س / MFE<3.5% / <=-2%) "
        "+ وقف مشروط قبل TP1 (CSL_BTC05_50) + تهدئة 12س بعد خروج E1/CSL."
    )
    sc = p.get("strategy_config") or {}
    sc["name"] = "🏆 RM1-OMEGA V2"
    for ind in sc.get("indicators") or []:
        if ind.get("name") == "trend_fractal":
            ind["params"]["periods"] = [25]
    p["macd_matrix_export_enabled"] = False
    p["macd_matrix_export_keys"] = ["1d_12_26_4"]
    p["omega4_guards_enabled"] = True
    p["omega4_a1_r2_enabled"] = False
    p["omega4_a1_r3_enabled"] = False
    p["omega4_h_a3_rsi_enabled"] = True
    p["omega4_rm1_v2_rescue_a3_gt0"] = True
    p["omega4_h_vol_r3d55_enabled"] = True
    p["omega4_vol_slope_enabled"] = True
    p["omega4_btc_bleed_v2_enabled"] = False
    p["omega4_ex4_exempt_enabled"] = False
    p["omega4_bar_b_hysteresis_enabled"] = True
    p["omega4_sig_cd_enabled"] = True
    p["omega4_sig_cd_hours"] = 12.0
    p["omega4_rm1_a1_enabled"] = True
    p["omega4_rm1_a1_adx_max"] = 34.0
    p["omega4_rm1_a1_ru6h_min"] = 12.0
    p["omega4_rm1_s2_enabled"] = True
    p["omega4_rm1_s2_rvol_max"] = 1.30
    p["omega4_rm1_s2_atr1h_min"] = 2.80
    p["omega4_rm1_v2_r2_enabled"] = True
    p["omega4_r2_a1_s05_enabled"] = True
    p["omega4_r2_a1_s14_enabled"] = True
    p["omega4_r2_a2_c6_enabled"] = True
    p["omega4_r2_a4_r2_enabled"] = True
    p["omega4_r2_a2_v5_enabled"] = True
    p["omega4_e1_zombie_enabled"] = True
    p["omega4_e1_min_hours"] = 18.0
    p["omega4_e1_max_mfe_pct"] = 3.5
    p["omega4_e1_max_pnl_pct"] = -2.0
    p["omega4_e2_profit_floor_enabled"] = True
    p["omega4_e2_tier1_arm_mfe_pct"] = 14.0
    p["omega4_e2_tier1_lock_sl_pct"] = 6.0
    p["omega4_e2_arm_mfe_pct"] = 18.0
    p["omega4_e2_lock_sl_pct"] = 10.0
    p["omega4_e2_tier3_arm_mfe_pct"] = 20.0
    p["omega4_e2_tier3_lock_sl_pct"] = 12.0
    p["omega4_csl_btc_enabled"] = True
    p["omega4_csl_btc4h_min"] = 0.5
    p["omega4_csl_max_mfe_pct"] = 5.0
    p["omega4_csl_max_pnl_pct"] = -5.0
    p["omega4_post_exit_cd_hours"] = 12.0
    return p


RM1_OMEGA_V2: Dict[str, Any] = _build_rm1_omega_v2_preset()


def get_presets() -> List[Dict[str, Any]]:
    """قائمة القوالب الرسمية — كل قالب حمولة كاملة جاهزة لـ POST /backtest/run."""
    return [
        {
            "id": "zigzag_hl_v2_zero_fee",
            "title": "ZigZag HL v2 — ZERO FEE",
            "description": "الاستراتيجية البطلة: دخول عند قاع زيجزاق مؤكد أعلى من القاع السابق "
                           "(Higher Low Structure)، خروج عند تأكيد قمة، SL 2%، عمولة صفرية.",
            "source": "مثبَّتة بحيا من تشغيل الواجهة 2026-10-31 (backtest1/run → backtest/run)",
            "reference_result_next_open": "10 صفقات · −1.86% · عمولة 0 · BTCUSDT 1h",
            "payload": CHAMPION_ZIGZAG_HL_V2,
            "notes": PRESET_NOTES,
        },
        {
            "id": "zlf_triple_signal_zero_fee",
            "title": "ZLF — ZigZag Liquidity Fib · 3 Entry Signals — ZERO FEE",
            "description": "الاستراتيجية الواحدة بثلاث إشارات دخول (المصفوفة المصادقة v13.2): "
                           "R = أكبر حجم أحمر بالنافذة · ref_high = أعلى قمة حمراء · G = خضراء بانطلاقة 0.382 وهيمنة الخضراء · "
                           "S1 اختراق بحجم أكبر · S2 اختراق بحجم أقل («ويبرغم عندها لفل حجم سيولتها») · S3 رفض بحجم أكبر — "
                           "الدخول بشمعة الإشارة نفسها على أي اتجاه للساق، والخروج افتراضي مؤقت (انقلاب الساق + SL 2%).",
            "source": "الجولة 13.2 — إعادة تعريف حرفية بنص الصور المصدَّق من المستخدم (قراءة الوكيلين + تصديق المستخدم)",
            "reference_result": "يُعاد التحقق منه حياً بعد النشر — عقد Round 13.0 (Zero-Fee/الدقة/البطل) لم يُلمس",
            "payload": ZLF_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ الجولة 22 (ROUND22) — الاستراتيجية الجديدة المنفصلة (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_e2e_triple_signal_zero_fee",
            "title": "ZLF-End-To-End — ZigZag Liquidity Fib (Range-anchored) · 3 Entry Signals — ZERO FEE",
            "description": "المحرك المنفصل الجديد (استنساخ بلا مساس بالأصل): النطاق يُعتمد لحظة ظهور الزقزاق "
                           "ويُرسم الفيبو عليه ويبدأ الحساب من شمعة الظهور (الشموع بين القاع وظهوره مستبعدة)؛ "
                           "R = أكبر حمراء حجماً في ساق النطاق (قمة = خط الاختراق، حجمها = المرجع)؛ "
                           "S1 اختراق بحجم أكبر · S2 اختراق بحجم أقل أو مساوٍ («ويبرغم عندها لفل حجم سيولتها») · "
                           "S3 امتصاص بلا اختراق بحجم أكبر — الدخول بشمعة الإشارة نفسها (next_open)، "
                           "والخروج بانقلاب النطاق إلى هابطة + SL 2%.",
            "source": "الجولة 22 — مواصفة صاحب القرار المصادقة (الحالات الثلاث حرفياً + دورة حياة النطاق بلحظة ظهور الزقزاق)",
            "reference_result": "يُعاد التحقق منه حياً بعد النشر — عقد Zero-Fee/الدقة لم يُلمس",
            "payload": ZLF_E2E_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ الجولة 32 (ROUND32) — «الزقزاق البطل e2e الترنديه» (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_e2e_trendy_triple_signal_zero_fee",
            "title": "ZLF-E2E-Trendy — الزقزاق البطل e2e الترنديه · 3 Entry Signals — ZERO FEE",
            "description": "استنساخ معزول لاستراتيجية E2E (النطاق والمصفوفة S1/S2/S3 حرفياً) + بوابة ترند على الدخول: "
                           "ثلاث ترندات فراكتالية 7/15/25 (قالبية — غيّرها أو أضف ترنداً رابعاً 30 من القالب بلا كود) "
                           "بمنطق سكربت Auto Trendline (وصل آخر فراكتالَين + تمديد أيمن + تقاطعات ta.cross) — "
                           "الترند يرسل إحداثياته للباك اند ويُحسب الإشارة بناء عليه: الدخول يستلزم انحيازاً صاعداً "
                           "بإجماع majority (2 من 3). الخام والممنوع ظاهران (entry_raw_*/entry_blocked_*) — "
                           "والخروج كما في E2E (انقلاب النطاق + SL 2%).",
            "source": "الجولة 32 — أمر صاحب القرار: استنساخ E2E + إضافة الترند بمحرك معزول للباك تست والشارت الحي "
                     "وفترات قالبية لا تُكتب داخل الكود",
            "reference_result": "يُعاد التحقق منه حياً بعد النشر — عقد Zero-Fee/الدقة لم يُلمس",
            "payload": ZLF_E2E_TRENDY_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # 🔥 R69 — «الترندية الملتهبة» (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_e2e_blazing_quint_signal_zero_fee",
            "title": "ZLF-E2E-Blazing — الترندية الملتهبة · 5 Entry Signals (S1/S2/S3 + N5/N6) — ZERO FEE",
            "description": "المحرك المعزول الجديد كلياً (R69): الترندية بت-بت (S1/S2/S3 بنفس المرجع R وهيمنة الخضراء "
                           "وخط الانطلاقة وبوابة الترند) + إشارتا R68 المُقاستان على 4 رموز × 6 نوافذ (منها سنتان "
                           "خارج العينة): N5 «إشعال بلا مرجع» — نطاق لم يرَ أي حمراء منذ ولادته + صرخة فوق قمة الجبل "
                           "نفسها بهيمنة حجم (أعواد عمياء بنيوياً عند الترندية؛ نافذة البطل: أضافت الصفقة 64 الرابحة "
                           "+4.7% — 64 صفقة · +1638% مقابل 63 · +1560%) · N6 «الاختراق الهادئ» — اختراق سقف المرجع "
                           "R بلا هيمنة الخضراء (ثقة بلا ضجيج؛ مضخّم الأسواق المتعبة: INIT 47→55 صفقة · +295%→+432%). "
                           "بوابة الترند القالبية نفسها (7/15/25 majority — قالبية بلا أرقام في الكود) والأنواع المبوّبة "
                           "خمسة s1/s2/s3/n5/n6 — والخروج كما في الترندية (انقلاب النطاق + SL 2%).",
            "source": "R69 — أمر صاحب القرار: «اكتب لي الاستراتيجية الجديدة التي فيها 🔥 N5 — إشعال بلا مرجع — "
                      "وسمّها استراتيجية الترندية الملتهبة … كمان أضف +N6» فوق قياسات R68 المخبرية "
                      "(lab/trendy_x.py + results/x_signals_r68.json)",
            "reference_result": "نافذة البطل #10000233 (SOLUSDT · 1m): الأرضية 63 صفقة · +1560.14% → "
                                "الملتهبة 64 صفقة · +1638.16% — يُعاد التحقق منه حياً بعد الدمج",
            "payload": ZLF_E2E_BLAZING_QUINT_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ PRO73 — «الترندية الماكدية» (إضافة — القوالب السابقة كما هي)
        {
            "id": "trendy_macdized_zero_fee",
            "title": "Trendy-MACDized — الترندية الماكدية (S1/S2/S3 + بوابة الموشرات) — ZERO FEE",
            "description": "المحرك المعزول الجديد كلياً (PRO73): الترندية بت-بت (S1/S2/S3 + بوابة الترند "
                           "القالبية 7/15/25 majority) + **نسخ المستند الكاملة** (Google Doc — 67 نسخة: "
                           "28 MACD + 16 RSI مع EMA وبولينجر StdDev 2 + 23 Momentum على الفريمات الـ14) "
                           "+ **الحالات الخاصة الثلاث عشرة المسمّاة بنص المالك** (ماكد 1-5 · آر إس آي 1-5 · "
                           "مومنتم 1-3) كأشجار شروط جاهزة قابلة للتركيب (and/or/not) والتعديل الكامل من "
                           "الفرونت إند — البوابة الافتراضية «أي حالة لحظية» (OR) والبدائل: انطباق العائلات "
                           "الثلاث / الإنذار المبكر. الشفافية الرباعية: entry_raw (خام) / entry_blocked (منعها "
                           "الترند) / entry_iblocked (منعتها الموشرات) / entry (النهائي) — وإيقاف البوابة = "
                           "هوية الترندية بت-بت.",
            "source": "PRO73 — أمر صاحب القرار (2026-11-13): استراتيجية مستنبطة من الترندية البطل "
                      "مع دمج الموشرات الثلاثة متعددة النسخ/الفريمات وشروط قابلة للتركيب",
            "reference_result": "يُعاد التحقق منه حياً بعد النشر — عقد Zero-Fee/الدقة لم يُلمس",
            "payload": TRENDY_MACDIZED,
            "notes": PRESET_NOTES,
        },
        # 🔥 PRO73 — «الملتهبة الماكدية» (إضافة — القوالب السابقة كما هي)
        {
            "id": "blazing_macdized_zero_fee",
            "title": "Blazing-MACDized — الملتهبة الماكدية (S1/S2/S3 + N5/N6 + بوابة الموشرات) — ZERO FEE",
            "description": "المحرك المعزول الجديد كلياً (PRO73): الملتهبة بت-بت (S1/S2/S3 + N5 «إشعال بلا "
                           "مرجع» + N6 «الاختراق الهادئ» + بوابة الترند القالبية) + **نسخ المستند "
                           "الكاملة** (Google Doc — 67 نسخة على الفريمات الـ14) + **الحالات الخاصة الـ13 "
                           "المسمّاة** بنص المالك كأشجار شروط قابلة للتركيب والتعديل من الفرونت إند — "
                           "الدخول النهائي لكل نوع من الخمسة = إشارته المبوّبة ∧ انطباق بوابة الحالات "
                           "(الافتراض: أي حالة لحظية OR). الحمولة كاملة: كل بيانات الملتهبة المرجعة "
                           "(نطاقات/أرجل/محاور/ترند/سيولة/current) + سلاسل الموشرات كلها — الشفافية "
                           "الرباعية لكل نوع، وإيقاف البوابة = هوية الملتهبة بت-بت.",
            "source": "PRO73 — أمر صاحب القرار (2026-11-13): «وسوي إصداراً سمّه ملتهبه ماكديه — وهذا "
                      "يكون فيه كل البيانات… المحرك عباره عن الملتهبة ولكن مع الدمج والبيانات "
                      "المرجعة كاملة مع الجديدة»",
            "reference_result": "يُعاد التحقق منه حياً بعد النشر — عقد Zero-Fee/الدقة لم يُلمس",
            "payload": BLAZING_MACDIZED,
            "notes": PRESET_NOTES,
        },
        # ✅ PRO74 — «الترندية الماكدية الخفيفة» (إضافة — القوالب السابقة كما هي)
        {
            "id": "trendy_macdized_rsi_light_zero_fee",
            "title": "Trendy-MACDized-RSI-Light — الترندية الماكدية الخفيفة (R74) — ZERO FEE",
            "description": "PRO74: نفس محرك الترندية الماكدية بت-بت لكن بسبع نسخ RSI فقط (بوابة "
                           "حالات الآر إس آي rsi_any) — ذاكرة آمنة للنوافذ الكاملة (665 ألف شمعة) "
                           "بلا قتل OOM + حياد الإحماء (لا حجب قبل جاهزية بيانات الشجرة). "
                           "البرهان على نافذة البطل: حفظ تام لكل الصفقات (صفر محجوبة) مقابل "
                           "11 محجوبة زورًا في النسخة غير المصلّحة.",
            "source": "PRO74 — تسليم 2026-11-14: اختبار مباشر على الباك اند الحي "
                      "(161.97.73.254:8000) لتكويني البطل #10000233/#10000265 كشف قتل OOM "
                      "للنسخ الكاملة المتوازية وعيب إحماء البوابة — فأُصلحا",
            "reference_result": "نافذة البطل (SOLUSDT · 1m · 665,099 شمعة): بوابة RSI المصلّحة "
                                "لا تحجب أي إشارة من إشارات البطل (حفظ تام بت-بت)",
            "payload": TRENDY_MACDIZED_RSI_LIGHT,
            "notes": PRESET_NOTES,
        },
        # 🔥 PRO74 — «الملتهبة الماكدية الخفيفة» (إضافة — القوالب السابقة كما هي)
        {
            "id": "blazing_macdized_rsi_light_zero_fee",
            "title": "Blazing-MACDized-RSI-Light — الملتهبة الماكدية الخفيفة (R74) — ZERO FEE",
            "description": "PRO74: نفس محرك الملتهبة الماكدية بت-بت (S1/S2/S3+N5/N6) لكن بسبع "
                           "نسخ RSI فقط (بوابة rsi_any) — ذاكرة آمنة للنوافذ الكاملة + حياد "
                           "الإحماء. تُرجع كل بيانات الملتهبة (256 عمودًا: زقزاق/فيبو 8 مستويات/"
                           "سيولة/إشارات بطبقاتها الأربع/ترند 7-15-25) + سلاسل RSI السبع بحقولها الأربعة.",
            "source": "PRO74 — تسليم 2026-11-14 (نفس جلسة الاختبار الحي)",
            "reference_result": "تشغيل حي فعلي على الباك اند المنشور (المهمة 10000286→8d52a695): "
                                "اكتملت على كامل نافذة البطل وأرجعت 256 عمودًا لكل شمعة",
            "payload": BLAZING_MACDIZED_RSI_LIGHT,
            "notes": PRESET_NOTES,
        },
        # ✅ QUANTUM1 — «الاستراتيجية الترندية الكمومية» (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_e2e_trendy_quantum_triple_signal_zero_fee",
            "title": "ZLF-E2E-Trendy-Quantum — الاستراتيجية الترندية الكمومية · 3 Entry Signals — ZERO FEE",
            "description": "المحرك المعزول (QUANTUM1): الترندية بحذافيرها (S1/S2/S3 + بوابة الترند "
                           "القالبية 7/15/25 majority) + بوابة المنطقة الكمومية: زقزاق مؤكد HH+HL "
                           "(قمة أعلى + قاع أعلى) يفتح منطقة الدخول المسموحة، وLL+LH يغلقها ويُخرج "
                           "أي صفقة مفتوحة (next_open). تُرجع 109 أعمدة لكل شمعة: كل بيانات الترندية "
                           "الأصلية zzfet_* ممرَّرة بت-بت (بيانات الرسم الكاملة: زقزاق/فيبو 8 مستويات/"
                           "خطوط ترند 7-15-25/سيولة/إشارات) + أعمدة الكمومية zzfetq_* (المنطقة "
                           "zone_on/enter/exit/struct/hh/hl/lh/ll/last/prev + الشفافية الرباعية "
                           "entry_raw/entry_blocked ترند/entry_zblocked منطقة/entry النهائي). "
                           "zone_gate قالب — s1/s2/s3 أو \"none\" (بيانات المنطقة تبقى محسوبة).",
            "source": "QUANTUM1 — مواصفة صاحب القرار (جلسة الكمومية): «الترندية بحذافيرها + "
                      "المنطقة الكمومية فوق إشارات الدخول» + إصلاح بيانات الرسم الكاملة "
                      "(بيانات الترندية الأصلية يجب أن تكون موجودة في استجابة الكمومية "
                      "بالإضافة إلى بيانات الكمومية نفسها)",
            "reference_result": "المهمة الحية #10000375 (SOLUSDT · 15m · نافذة القاعدة): "
                                "+69.338535% · 31 صفقة · WR 87.1% · PF 1.978684 · "
                                "MaxDD 39.08% — تطابق بت-بت مع تشغيل التحقق",
            "payload": ZLF_E2E_TRENDY_QUANTUM_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ QUANTUMEMA1 — «الاستراتيجية الترندية الكمومية المتوسطة المتحركة
        # الأسية» (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_e2e_trendy_quantum_ema_triple_signal_zero_fee",
            "title": "ZLF-E2E-Trendy-Quantum-EMA — الاستراتيجية الترندية الكمومية المتوسطة المتحركة الأسية · 3 Entry Signals — ZERO FEE",
            "description": "المحرك المعزول (QUANTUMEMA1): الكمومية بحذافيرها (S1/S2/S3 + بوابة "
                           "الترند القالبية 7/15/25 majority + بوابة المنطقة الكمومية HH+HL/"
                           "LL+LH) + **بوابة رصة المتوسطات الستة على فريم الساعة**: الشرط "
                           "الثاني للمنطقة المسموحة أن يتخطى السعر المتوسطات الستة لأعلى "
                           "بترتيب تنازلي تحت السعر — EMA 21 أولاً ثم EMA 50 ثم EMA 100 ثم "
                           "EMA 200 ثم EMA 350 ثم أسفلهم جميعاً EMA 500 — محسوبة على فريم "
                           "الساعة (resolution «60» افتراضياً — MTF EMA بلا استشراف: قيمة "
                           "كل شمعة = EMA لآخر شمعة ساعة مغلقة فقط). إذا تحقق الترتيب "
                           "بالتزامن مع HH+HL يُسمح بالتقاط إشارات الشراء. تُرجع كل "
                           "بيانات الكمومية (zzfetq_* + zzfet_* — بت-بت: زقزاق/فيبو/ترند/"
                           "سيولة/منطقة) + الخطوط الستة zzfetqe_ema_{21,50,100,200,350,500} "
                           "(رسم على فريم الشارت بألوان العقد: أخضر/بنفسجي/أصفر/أحمر/أزرق/"
                           "رمادي) + حالة الرصة (stack_ok/ready/enter/exit) + الشفافية "
                           "الخماسية (entry_raw خام / entry_blocked ترند / entry_zblocked "
                           "منطقة / entry_eblocked رصة / entry النهائي). ema_gate قالب — "
                           "s1/s2/s3 أو \"none\" (بيانات الرصة تبقى محسوبة).",
            "source": "QUANTUMEMA1 — مواصفة صاحب القرار (جلسة EMA): «استنساخ من الترندية "
                      "الكمومية + بوابة ثانية جوار بوابة قمة أعلى من قمة وقاع أعلى من "
                      "قاع — الشرط الثاني للمنطقة المسموحة أن يتخطى السعر المتوسطات "
                      "الستة لأعلى بترتيب تنازلي: EMA 21 ثم 50 ثم 100 ثم 200 ثم 350 ثم "
                      "500 (محسوبة على فريم الساعة عبر MTF EMA)»",
            "reference_result": "المهمة الحية #10000407 (SOLUSDT · 15m · نافذة القاعدة "
                                "كموميه حتا شهر 1): الأرضية +38.58% · 6 صفقات · WR 50% · "
                                "MaxDD 45.48% — مقارنة QUANTUMEMA1 المرجعية تُعاد بعد "
                                "النشر (بوابة الرصة تعزل صفقات غير الرصة)",
            "payload": ZLF_E2E_TRENDY_QUANTUM_EMA_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ ALMIGHTY1 — «الاستراتيجية الجبّارة» (إضافة — القوالب السابقة كما هي)
        {
            "id": "zlf_almighty_quantum_ema_a226_zero_fee",
            "title": "ALMIGHTY — الاستراتيجية الجبّارة · ZLF-End-To-End-Trendy-Quantum-EMA (A226 Championship) · 3 Entry Signals — ZERO FEE",
            "description": "نسخة البطولة A226 من المحرك المعزول (QUANTUMEMA1) — محسّنة ببحث "
                           "EMA-SEARCH (7 مراحل · 77 تجربة معزولة على سيرفر الإنتاج): "
                           "(1) رادار زقزاق عيار 226 يرصد الموجات الكبرى فقط (~80 موجة "
                           "عملاقة في 6 سنوات بدل 139 متوسطة — من خريطته تُشتق مستويات "
                           "الاختراق وفتح/إغلاق المنطقة)؛ (2) رصة EMA بخمسة خطوط على فريم "
                           "الساعة (50>100>200>350>500) — حُذف خط 21 الأسرع فبقي الدخول "
                           "متاحًا خلال تراجعات التنفس؛ (3) بوابة المنطقة الكمومية HH+HL "
                           "على إشارة s1 فقط (s2/s3 بلا فحص المنطقة). الخروج باب واحد "
                           "لم يُلمس: zone_exit (LL+LH) — بلا SL/TP/trailing. إدارة رأس "
                           "المال: 300$ · 3 مراكز · تراكم مضاعف · عمولة/انزلاق صفر · "
                           "تنفيذ next_open. ⚠ تحذيرات العرض: أقصى تراجع 44.98% · "
                           "80 صفقة فقط (عينة صغيرة) · الحقبة الأولى (2020-2023) أعطت "
                           "+2145% مقابل +248% للثانية (2023-2026) · أرقام بعمولة/انزلاق صفر.",
            "source": "EMA-SEARCH — بحث صاحب القرار (2026-11-17): «اختبر وابحث أفضل "
                      "تكوين للاستراتيجية على كامل تاريخ سولانا» — الفروقات الثلاثة "
                      "مُعزولة بُعد-واحد-في-كل-تجربة وموثقة بتطابق بت-بت محلي/حي",
            "reference_result": "المهمة الحية #10000493 (SOLUSDT · 15m · كامل التاريخ "
                                "2020-03-16 → 2026-11-17): +9402.449654% · 80 صفقة "
                                "(41R/39L) · WR 51.25% · PF 2.0746 · MaxDD 44.98% · "
                                "Sharpe 3.2805 · Sortino 20.84 · SQN 3.15 · Kelly "
                                "0.444 · رصيد نهائي $28,507.35 من $300 · math_audit "
                                "بلا خطأ (تطابق بت-بت)",
            "payload": ZLF_ALMIGHTY_QUANTUM_EMA_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # 🔥 QMOM1 — «كموميه الزخم الاولى» (إضافة — القوالب السابقة كما هي)
        {
            "id": "qmom1_quantum_momentum_zero_fee",
            "title": "QMOM1 — كموميه الزخم الاولى · Trend+Zone+EMA-stack(هرمية)+Momentum-gate · 3 Entry Signals — ZERO FEE",
            "description": "المحرك المعزول (QMOM1) على تكوينه الافتراضي المعتمد "
                           "(S1/S2/S3 + بوابة الترند 7/15/25 + المنطقة الكمومية + "
                           "رصة EMA الستة الكاملة مع EMA21 — الديفولت length=100 "
                           "قابل للتعديل من الواجهة) + "
                           "✅ EMAGATE-UNIFIED رصة EMA الهرمية الموحدة (الشروط "
                           "السبعة: السعر فوق الكل + السلّم مرتب تماماً بالأطوال "
                           "+ الأسرع من القاعدة 21 معفاة من الترتيب — عمود تشخيص "
                           "لكل زوج) + بوابة الشروط المرنة للموشرات متعددة "
                           "الفريمات (7 نسخ: MACD 4h/3d/1d + RSI 1h/4h/1d×2 — شجرة "
                           "and/or/not قابلة للتركيب والتعديل من الفرونت-اند كله): "
                           "الشرط 1 MACD 4h فوق الصفر ∧ إيجابي · الشرط 2 MACD 3d فوق "
                           "MACD 1d · الشرط 3 RSI 1h و4h فوق اليومي · الشرط 4 RSI "
                           "اليومي (10 أو 14) فوق 50. الشفافية الرباعية: entry_raw «"
                           "الخام/entry_eblocked الرصة/entry_iblocked الزخم/entry "
                           "النهائي — والخروج باب واحد كما في البطل: zone_exit "
                           "(LL+LH) على دقة 5 دقائق (ZONE-EXIT-LTF1).",
            "source": "QMOM1 — طلب صاحب القرار (2026-11-18): «سنقوم باضافه بوابه "
                      "جديده للشروط وتكون مرنه وقابله للتعديل والاضافه ع اي "
                      "استراتيجيه ... ونسوي من ZLF-End-To-End-Trendy-Quantum-EMA "
                      "نسخه باسم: كموميه الزخم الاولى» + EMAGATE-UNIFIED "
                      "(2026-11-19): «تطبيق التعديل على اي مكان فيه البوابه — موحد "
                      "ومركزي ومنظم»",
            "reference_result": "الحمولة المرجعية الموثقة #10000604 (نفس تكوين القالب "
                                "بت-بت: ديفولت 100 + رصة الستة الكاملة) · التحقق "
                                "الحي #10000617 (MMT · 15m · مع اغلاق 5 دقايق): "
                                "بوابة الزخم 46 خام → 11 نهائي → 35 محجوب · PnL من "
                                "−26.53% إلى −20.99% · MaxDD من 29.49% إلى 17.98% · "
                                "العدادات بت-بت مع التشغيل المحلي — تُعاد المقارنة "
                                "المرجعية بعد النشر",
            "payload": QMOM1_TRIPLE_SIGNAL,
            "notes": PRESET_NOTES,
        },
        # ✅ B9 (2026-11-22) — «ماكد 9B + ترند 100» (إضافة — القوالب السابقة كما هي)
        {
            "id": "b9_trend100_zero_fee",
            "title": "B9-T100 — ماكد 9B + ترند 100 · خروج ولادة خط علوي فقط + الخط فوق السعر — ZERO FEE",
            "description": "«MACD Buy Strategy 9B» محوّلة من Pine ومدمجة مع ترند 100: "
                           "الدخول = شروط B9 الأربعة (إيجابية الماكد الأسبوعي A/B/C "
                           "6-13-4/12-26-4/18-39-4 + اليومي B/C 12-26-6/18-39-4 + نواة "
                           "4H B 12-26-6 فوق إشارته وفوق الصفر + أي ماكد أعلى فوق إشارته "
                           "وفوق خط 4H B) ∧ الإغلاق فوق خط الترند 100 (fractal فترة 100). "
                           "الخروج = ولادة خط ترند-100 علوي جديد فقط ∧ الخط العلوي فوق "
                           "السعر (قيمته أعلى من الإغلاق) — تصحيح صاحب القرار. إدارة نقية بإشارات فقط — بلا SL/TP/تريلينق/جني "
                           "مقسم/تعزيز. الإسقاط سببي (آخر شريط HTF مكتمل — confirmed) "
                           "والإحماء فشل-إغلاق ونافذة تفعيل active_start/active_end تحصر "
                           "الصفقات داخل نافذة التقييم بينما تُحسب القيم على البيانات "
                           "الممتدة قبلها (إحماء MACD الأسبوعي كما يراه TradingView).",
            "source": "B9 — طلب صاحب القرار (2026-11-22): «استراتيجيه جديده مبنيه "
                      "باستخدام بين سكربت اريد منك ان تحولها وتدمجها في النظام "
                      "ونختبرها ع العملات eth,xrp,mbl ... سندمج عليها ترند 100 هنا "
                      "يتحقق شرط الشراء · الخروج او البيع يكون اذا استجد ترند 100 "
                      "في رسم جديد»",
            "reference_result": "التحقق المحلي الكامل (2026-11-22): مطابقة قيم MACD "
                                "للنسخ السبع بمرجع مستقل بت-بت (خطأ 0.00e+00 على "
                                "~500 ألف نقطة) · ETHUSDT (نافذة 2026-02-08→2026-11-09): "
                                "5 صفقات · +20.50% · MaxDD 4.31% · XRPUSDT "
                                "(2025-12-18→2026-11-09): صفقة واحدة · −1.52% · "
                                "MBLUSDT (2025-03-13→2026-11-11): 14 صفقة · +1.24% · "
                                "كل الصفقات داخل نافذتها وكل المخارج بشرط ولادة خط "
                                "الترند-100 حصراً (تحقق شمعة-بشمعة 20/20)",
            "payload": B9_TREND100,
            "notes": "قالب B9: عدّل symbols/start_date/end_date و active_start/"
                     "active_end معًا (نافذة التقييم) — أزل active_start/active_end "
                     "لتشغيل الإشارات على كامل نافذة البيانات. بيانات ما قبل "
                     "start_date في الحمولة = إحماء MACD الأسبوعي (≈18 شهراً) — "
                     "احتفظ بها لنتائج مطابقة لـ TradingView.",
        },
        # 🎯 APEX-SNIPER V4 (أبيكس-سنايبر V4) — البطل #4 المعتمد (ملك نسبة النجاح WR%)
        {
            "id": "apex_sniper_v1",
            "title": "APEX-SNIPER V4 (أبيكس-سنايبر) — PG 4%/12h · High-WR 2-Stage · 90% Runner · F08 — ZERO FEE",
            "description": "استراتيجية الجيل الرابع المعتمدة (أبيكس-سنايبر V4 — البطل #4): "
                           "ترقية V4 بحارس الشمعات الصاروخية (PG 4.0% / 12h: يقفل الدخول 12 ساعة بعد أي شمعة دقيقة >= +4% لمنع فخاخ القمم) "
                           "+ S1 (PPDD 4h + ترند p25 + التناغم الموجي 8/9 + 4h 6/13 فوق الصفر) + درع منع القمم F08 "
                           "+ سقف إشارة 1m 6/13 تحت 1h 12/26 + بوابة استرداد التريلينق (شمعتان). "
                           "الجني مرحلتان: 5% عند +3.5% (يقفل التعادل BE 0% مبكراً) + 5% عند +8.0% (يرفع الوقف إلى +3.5%) + إبقاء 90% للصاروخ.",
            "source": "اعتماد صاحب القرار (2026-12-20 · ترقية V4) بمنهجية «البناء ↔ النقد العدائي» (إثبات 22 عملة عبر BacktestEngine الحقيقي)",
            "reference_result": "🎯 نتائج V4 المثبتة (22 عملة · محرك BacktestEngine الحقيقي): "
                                "إجمالي 22 عملة = +721.13% خام (+596.73% صافي بعد عمولة 0.20%) · WR = 55.14% (343W/279L · 622 صفقة) · PF = 1.94 · MDD = 4.67% · "
                                "ARBUSDT = +87.25% (WR 94.4%!) · ENAUSDT = +97.98% (WR 76.2%) · NEARUSDT = +58.92% · "
                                "التحسّن على INITUSDT: من +26.55% (V3) → +93.92% (V4 · قفزة 3.54×!) · LISTAUSDT = +23.00%!",
            "payload": APEX_SNIPER_V1,
            "notes": "قالب APEX-SNIPER V4 يعمل 100% أصلياً بدون أي تعديل كود (PG 4%/12h مدمج في الحمولة) — وتُعرض الـ 26 ماكد تلقائياً في الشارت عبر LAZY-MACD-MATRIX1.",
        },
        # 🛡️ AEGIS-TITAN V4 (إيجيس-تايتن V4) — البطل #2 المعتمد (الدرع الفولاذي · أقل MDD 3.84% · PF 2.27)
        {
            "id": "aegis_titan_v1",
            "title": "AEGIS-TITAN V4 (إيجيس-تايتن) — PG 4%/12h · SL -5% · 95% Mega-Runner · PF 2.27 — ZERO FEE",
            "description": "استراتيجية الجيل الرابع المعتمدة (إيجيس-تايتن V4 — البطل #2): "
                           "الدرع الفولاذي + عملاق الصواريخ — ترقية V4 بحارس الشمعات الصاروخية (PG 4.0% / 12h لمنع فخاخ القمم العمودية) "
                           "+ S1 (PPDD 4h + ترند p25 + التناغم 8/9) + درع منع القمم المشدّد F08 + سقف 1m 12/26 تحت 1h 12/26 "
                           "+ إيجابية 1m 6/13 و5m 6/13 معاً + بوابة استرداد التريلينق (شمعتان). "
                           "الإدارة: وقف خسارة ثابت -5.0% + جني 5% عند +5.0% لقفل التعادل BE 0% + إبقاء 95% للصاروخ بتريلينق 9.0% وخروج S8.",
            "source": "اعتماد صاحب القرار (2026-12-20 · ترقية V4 ✅ PASS من الناقد العدائي · إثبات السيرفر الرسمي #10003317)",
            "reference_result": "🛡️ نتائج V4 المثبتة (22 عملة · محرك BacktestEngine الحقيقي + السيرفر الرسمي): "
                                "إجمالي 22 عملة = +809.68% خام (+714.68% صافي بعد عمولة 0.20%) · WR = 51.16% (243W/232L · 475 صفقة) · "
                                "PF = 2.27 (ارتفع من 2.00!) · أقل متوسط تراجع MDD = 3.84% (انخفض من 4.40%!) · 21/22 عملة رابحة · "
                                "التحسّن على INITUSDT (#10003317): من +55.01% → +118.12% (2.15×!) · LISTAUSDT: من +21.58% → +39.17% · OPUSDT: +65.00%!",
            "payload": AEGIS_TITAN_V1,
            "notes": "قالب AEGIS-TITAN V4 معتمد (PASS ✅) ويعمل 100% أصلياً بدون أي تعديل كود — مناسب للمحافظ التي تريد أقل تراجع (MDD 3.84%) مع حماية فولاذية (SL -5%).",
        },
        # 🔥 RM1-V2 LIVE CHAMPION — الاستراتيجية الحية المعتمدة (الضلع الثالث في الثلاثي الأسطوري)
        {
            "id": "rm1_v2_live_champion",
            "title": "RM1-V2 LIVE CHAMPION — الاستراتيجية الحية المتداولة حالياً · بوابات الهيكل والزخم — ZERO FEE",
            "description": "القالب الرسمي الكامل لاستراتيجية RM1-V2 العاملة حالياً في المحرك والرادار الحي: "
                           "اختراق بوابة LL 15m (شمعتين خضراوين على الدقيقة) + السعر فوق PPDD OB 4h + "
                           "اختراق الترند الفركتالي (p25/p200) + إيجابية الماكدات الأربعة (1h/4h/1d/3d) + "
                           "فلتر ADX/+DI على 1h و4h + فلتر RSI C50 + حارس البمب (15%/24س) + "
                           "جني مقسّم 5%/10%/15% + تريلينق 10% + خروج سلبية ماكد 4h و1h بشمعتين.",
            "source": "الاستراتيجية الحية الأساسية المعتمدة في الرادار والمنفّذ (تُضاف بجانب APEX-SNIPER وAEGIS-TITAN لتكوين الثلاثي الأسطوري)",
            "reference_result": "🔥 نتائج رسمية مثبتة على 20 عملة عالية السيولة (13 شهراً): "
                                "RM1 p25 = +300.86% · 17/20 عملة رابحة (85%) · 280 صفقة (أقل تداولاً وأعلى انتقائية!) · "
                                "WR = 43.57% · الزمن الفعلي في السوق = 105.9 يوم فقط (26.7%) · كفاءة رأس المال = +2.84%/يوم سوق نشط · "
                                "ARBUSDT = +49.04% (WR 87.5%!) · ENAUSDT = +45.46% (WR 75.0%!).",
            "payload": RM1_V2_LIVE_CHAMPION,
            "notes": "قالب RM1-V2 الحي — يُشكّل مع APEX-SNIPER وAEGIS-TITAN الثلاثي الأسطوري المعتمد في المنظومة.",
        },
        # 🏆 TITAN-PRIME V4.6 (مؤرشفة — ثقيلة 8/9) — المرجع التاريخي المصان (+1,083.22% خام / +1,005.62% صافي · PF 3.43 · MDD 2.91% · 22/22 صافي!)
        {
            "id": "titan_prime_v1",
            "title": "TITAN-PRIME V4.6 📦 [مؤرشفة — ثقيلة 8/9] — +1,083.22% · PF 3.43 · MDD 2.91% · 22/22 صافي — ZERO FEE",
            "description": "📦 [مؤرشفة بتاريخ 2026-12-21 بأمر المالك — محفوظة كمرجع تاريخي دون أي تعديل]: "
                           "V4.6 الثقيلة (تناغم 8/9 مع 1w_18/2w/1mo) + حارس ذروة الحجم + حارس صدمة البيتكوين + 1D-SS + FVG 1D+1h + صائد القمم PDD_MACD 15m.",
            "source": "مرجع مؤرشف (2026-12-21) — محفوظة كاملة دون مساس، واستُبدلت حيّاً بالنسخة السريعة TITAN-PRIME V4.6-6M (5/6)",
            "reference_result": "📦 مرجع V4.6 المؤرشف (22 عملة · محرك BacktestEngine الحقيقي · 8/8 بوابات النقد العدائي · 22/22 عملة رابحة خام وصافي!): "
                                "إجمالي 22 عملة = +1,083.22% خام (+1,005.62% صافي بعد عمولة 0.20% · +61.73% فوق V4.4!) · 21 عملة بدون LISTA = +957.08% صافي · "
                                "WR = 56.70% (220W/168L · 388 صفقة) · PF = 3.43 (+0.455!) · MDD = 2.91% (-0.51%!) · "
                                "ناجح في H1/H2 والفردي/الزوجي · 14↑ / 5= / 3↓ · INIT +152.97% · ARB +91.82% · ENA +87.70% · INJ +66.62%!",
            "payload": TITAN_PRIME_V1,
            "notes": "قالب TITAN-PRIME V4.6 المؤرشف (موقوف للدخول الجديد في المحرك الحي — محفوظ للمقارنة المرجعية).",
        },
        # 🏆 TITAN-OMEGA_5A — البطل الحي المعتمد (+2,094.19% صافي · PF 2.480 · 86/86 صاروخ R15 · 58/58 R20 · 54/65 رابحة!)
        {
            "id": "titan_omega4_v1",
            "title": "🏆 TITAN-OMEGA_5A (البطل الحي المعتمد · +2,094.19% صافي · PF 2.48 · 86/86 صاروخ) — ZERO FEE",
            "description": "البطل الحي المعتمد على مستوى المنظومة كلها بعد ترقية OMEGA_5A (تطابق 100% بين الباك-تست والتداول الحي · صفر بارامترات جديدة): "
                           "نواة TITAN-6M (5/6) + 6 دروع زمنية وسيولة وبيتكوين (A1_R2 · A1_R3 · H_A3_RSI · H_VOL_R3D55 · A5_VOL_SLOPE · BTC_BLEED_V2 مع إعفاء الصواريخ القيادية EX4) "
                           "+ قفل التباطؤ BAR_B (48س/6س) + تبريد الإشارات الثابت SIG_CD 12س (مربوط أيضاً بـ H_A3 لسدّ ثغرة التسلل خلال 1–2 دقيقة) + قص الصفقات الخاملة E1 (24س) + قاع حماية الأرباح E2 (+18% → +9%).",
            "source": "اعتماد صاحب القرار (2026-12-28 · ترقية OMEGA_5A بإجماع 3/3 نقّاد عدائيين · إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم)",
            "reference_result": "🏆 نتائج TITAN-OMEGA_5A المثبتة على المحرك الحقيقي BacktestEngine (65 عملة · 403.6 يوم · مركز واحد 1.0×): "
                                "صافي +2,094.19% (+66.37% فوق OMEGA_4 و +874.34% فوق TITAN-6M-5/6!) · خام +2,323.59% · 1,147 صفقة (WR 52.92% · حذف 13 تسلل بدقة 84.6%!) · "
                                "PF 2.480 (+0.098!) · متوسط/أقصى MDD 3.78%/11.11% · 54/65 عملة رابحة · 86/86 صاروخ R15 و 58/58 R20 (0 صاروخ مفقود!) · "
                                "محفظة S20c الواقعية: +125.79% تراكمي · أقصى تراجع 5.23% (-10.6%) · Calmar 20.80 · 215.7 يوماً في السوق و 187.9 يوماً كاش.",
            "payload": TITAN_OMEGA_4_V1,
            "notes": "قالب 🏆 TITAN-OMEGA_5A (المعرّف التقني titan_omega4_v1 لتوافق كامل مع المنظومة والواجهة) مفعّل حيّاً الآن على مستوى المنظومة كلها.",
        },
        # 🔥 TITAN-OMEGA-RSI3D — الذراع الثاني الموازي الحيّ (RSI(14) 3D > 50 فقط · مع OMEGA_5A = +3,741.48%!)
        {
            "id": "titan_omega_rsi3d_v1",
            "title": "🔥 TITAN-OMEGA-RSI3D (الذراع الثاني الحيّ لـ DUAL · RSI 3D>50 فقط · +1,647.29% صافي) — ZERO FEE",
            "description": "الاستراتيجية المستقلة المفعّلة حيّاً بجوار 🏆 TITAN-OMEGA_5A لتشكيل المركزين المتوازيين (DUAL = +3,741.48% صافي): "
                           "تستبدل شرط ماكد 3d (6/13/4) فقط بشرط RSI(14) 3D الحيّ المطابق لـ TradingView > 50 (بلا مقارنة RSI 1W وبلا ZZ 5m)، "
                           "مع بقاء كامل شروط ودروع وخروج TITAN-OMEGA_5A الستة وتبريد SIG_CD 12س المستقل تماماً.",
            "source": "اعتماد صاحب القرار (2026-12-28 · إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم)",
            "reference_result": "🔥 نتائج الذراع الثاني منفرداً (65 عملة · 403.6 يوم): +1,647.29% صافي (+1,840.69% خام) · 967 صفقة (WR 53.3%) · PF 2.303 · 72 صاروخ R15 · 48 صاروخ R20 · ومع OMEGA_5A = +3,741.48% صافي!",
            "payload": TITAN_OMEGA_RSI3D_V1,
            "notes": "مفعّلة حيّاً الآن بجوار 🏆 TITAN-OMEGA_5A على مستوى المنظومة كلها بتبريد SIG_CD 12س مستقل تماماً.",
        },
        # ⚡ TITAN-OMEGA-DUAL — المركزان المتوازيان معاً على شارت باك-تست واحد (+3,741.48% صافي · PF 2.392!)
        {
            "id": "titan_omega_dual_v1",
            "title": "⚡ TITAN-OMEGA-DUAL (المركزان المتوازيان معاً · +3,741.48% صافي · PF 2.39 · 158 صاروخ) — ZERO FEE",
            "description": "قالب الباك-تست الموحّد للمركزين المتوازيين على شارت واحد: الذراع الأول 🏆 TITAN-OMEGA_5A ([OMEGA-MACD-3D]) + الذراع الثاني 🔥 TITAN-OMEGA-RSI3D ([OMEGA-RSI-3D > 50 فقط]) بتبريد SIG_CD 12س مستقل لكل ذراع وبلا ZZ 5m.",
            "source": "اعتماد صاحب القرار (2026-12-28 · إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم)",
            "reference_result": "⚡ نتائج DUAL المثبتة (65 عملة · 403.6 يوم): +3,741.48% صافي (+4,164.28% خام) · 2,114 صفقة (WR 53.1%) · PF 2.392 · 158 صاروخ R15 · 106 صاروخ R20 · 53/65 رابحة · محفظة S20c +200.7% بـ MDD 9.01% و Calmar 18.94.",
            "payload": TITAN_OMEGA_DUAL_V1,
            "notes": "يحاكي تماماً العمل الحي المتوازي للاستراتيجيتين المنفصلتين 🏆 TITAN-OMEGA_5A و 🔥 TITAN-OMEGA-RSI3D على شارت واحد.",
        },
        # 📦 TITAN-PRIME V4.6-6M (5/6) — مرجع مؤرشف (استُبدلت حيّاً بـ TITAN-OMEGA_4)
        {
            "id": "titan_prime_6m5_v1",
            "title": "TITAN-PRIME V4.6-6M 📦 [مؤرشفة · 5/6] — +1,219.85% صافي (65 عملة) — ZERO FEE",
            "description": "البطل الحي الجديد المعتمد V4.6-6M (5/6 · مفعّل حيّاً على مستوى المنظومة كلها): "
                           "خالٍ تماماً من الماكدات الثلاثة البطيئة (1w_18_39_4 · 2w_12_26_2 · 1mo_12_26_2) ويعتمد على تناغم 5/6 من الـ 6 ماكدات السريعة فقط "
                           "+ كامل دروع V4.6 (Vol Climax + BTC Shock + 1D-SS + FVG 1D+1h + صائد القمم الحيّ PDD_MACD 15m + جني 5% BE 0% وتريلينق 9% + S8).",
            "source": "اعتماد صاحب القرار (2026-12-21 · إطلاق V4.6-6M (5/6) حيّاً وأرشفة V4.6 الثقيلة)",
            "reference_result": "⚡ نتائج V4.6-6M (5/6) المثبتة على المحرك الحقيقي BacktestEngine (22 عملة · عمولة 0.20%): "
                                "إجمالي 22 عملة = +1,102.64% خام (+1,011.44% صافي · +19.43% خام / +5.83% صافي فوق V4.6!) · "
                                "الـ 20 عملة الأساسية = +831.24% صافي (+20.72% فوق V4.6!) · 456 صفقة · WR 53.51% · PF 3.04 · MDD 3.19% · "
                                "ARB +93.12% · ENA +81.91% · NEAR +45.35% · HBAR +39.69% · AAVE +25.76% · يعمل بسلاسة على العملات الحديثة!",
            "payload": TITAN_PRIME_6M5_V1,
            "notes": "قالب TITAN-PRIME V4.6-6M (5/6) المفعّل حيّاً الآن في كامل محركات التداول — خالٍ من 1w_18/2w/1mo ويعمل لحظياً (live).",
        },
        # ⚡ TITAN-SCALP 3/4 — محرك السكالبينق السريع المستقل (+794.43% خام / +542.23% صافي · TP +3% 100% / SL -4%)
        {
            "id": "titan_scalp_34_v1",
            "title": "⚡ TITAN-SCALP 3/4 (TP +3% / SL -4%) — +794.43% خام / +542.23% صافي — ZERO FEE",
            "description": "محرك السكالبينق السريع المستقل والمفعّل حيّاً على مستوى المنظومة كلها: "
                           "نفس دخول ودروع TITAN-PRIME V4.6-6M (5/6) لحظياً (live) مع إغلاق كامل 100% عند +3.0% ووقف خسارة ثابت صلب -4.0%.",
            "source": "اعتماد صاحب القرار (2026-12-22 · مختبر السكالبينق الرسمي 220 باك-تست على المحرك الحقيقي)",
            "reference_result": "⚡ نتائج TITAN-SCALP 3/4 المثبتة على المحرك الحقيقي (22 عملة · عمولة 0.20%): "
                                "إجمالي 22 عملة = +794.43% خام (+542.23% صافي) · 1,261 صفقة (780W/481L · WR 61.86%) · PF 1.53 · MDD 4.36% · 21/22 عملة رابحة خام.",
            "payload": TITAN_SCALP_34_V1,
            "notes": "قالب ⚡ TITAN-SCALP 3/4 المفعّل حيّاً الآن بجوار TITAN-6M-5/6 بقرارات ومراكز مستقلة تماماً.",
        },
        # ⚡ SCALP-OMEGA 3/4 — ARM2 (+843.7% صافي · WR 63.7% · PF 1.72 · Calmar 6.85 · TP +3% / SL -4%)
        {
            "id": "scalp_omega_v1",
            "title": "⚡ SCALP-OMEGA 3/4 (+843.7% صافي · WR 63.7% · PF 1.72 · Calmar 6.85 · TP+3%/SL-4%) — ZERO FEE",
            "description": "النسخة المستقلة المطوّرة للسكالب السريع (ARM2_A_SNIPER_WILDER_CD2): "
                           "نواة TITAN-SCALP + 4 دروع ماكرو وسيولة مقاومة للتسلّل (BTC_NONBULL_R3D50 + BTC_CALM_HIGH_ATR Wilder + LIQ_THIN_DRY + FAST_SL_60M_CD4H) "
                           "+ تبريد SIG_CD 2س مستقل + هدف TP +3.0% (100%) ووقف خسارة ثابت SL -4.0%.",
            "source": "اعتماد صاحب القرار (2026-12-29 · إثبات BacktestEngine المتسلسل الحقيقي على 65/65 عملة × 403.6 يوم)",
            "reference_result": "⚡ نتائج SCALP-OMEGA 3/4 المثبتة (65/65 عملة · 403.6 يوم): +843.7% صافي @0.20% (+465.6% فوق TITAN-SCALP!) · "
                                "+701.7% @0.30% · 1,420 صفقة · WR 63.7% · PF 1.718/1.505 · MDD 5.74% · Calmar 6.85 · Sharpe 2.24 · +582.5% تحت -40bps+0.30%.",
            "payload": SCALP_OMEGA_V1,
            "notes": "مفعّلة حيّاً الآن كاستراتيجية مستقلة على مستوى المنظومة كلها بجوار SCALP-OMEGA 5/4.",
        },
        # 🚀 SCALP-OMEGA 5/4 — ARM3 (+1,063.0% صافي · PF 1.85 · Calmar 8.01 · 4/4 أرباع · TP +5% / SL -4%)
        {
            "id": "scalp_omega_54_v1",
            "title": "🚀 SCALP-OMEGA 5/4 (+1,063.0% صافي · PF 1.85 · Calmar 8.01 · 4/4 أرباع · TP+5%/SL-4%) — ZERO FEE",
            "description": "البطل الهجين المستقل لمسار السكالب (ARM3_B_SNIPER_TP5_WILDER_CD2): "
                           "نفس دروع الماكرو والسيولة الأربعة المقاومة للتسلّل + تبريد SIG_CD 2س مستقل + هدف TP +5.0% (100%) ووقف خسارة ثابت SL -4.0%.",
            "source": "اعتماد صاحب القرار (2026-12-29 · إثبات BacktestEngine المتسلسل الحقيقي على 65/65 عملة × 403.6 يوم)",
            "reference_result": "🚀 نتائج SCALP-OMEGA 5/4 المثبتة (65/65 عملة · 403.6 يوم): +1,063.0% صافي @0.20% (+684.9% فوق TITAN-SCALP!) · "
                                "+953.1% @0.30% · 1,099 صفقة (-70.7%) · WR 52.9% · PF 1.849/1.659 · 4/4 أرباع · 48W/17L · MDD 6.13% · Calmar 8.01 · Sharpe 2.63 · +842.3% تحت -40bps+0.30%.",
            "payload": SCALP_OMEGA_54_V1,
            "notes": "مفعّلة حيّاً الآن كاستراتيجية مستقلة على مستوى المنظومة كلها بجوار SCALP-OMEGA 3/4.",
        },
        # 🏆 RM1-OMEGA V2 — البطل الكامل المعتمد لمسار RM1 (+1,496.01% صافي · WR 59.50% · PF 2.694 · Calmar 11.64!)
        {
            "id": "rm1_omega_v2",
            "title": "🏆 RM1-OMEGA V2 (+1,496.01% صافي · WR 59.5% · PF 2.69 · Calmar 11.64) — ZERO FEE",
            "description": "النسخة المستقلة المعتمدة حيّاً لمسار RM1 (بجوار RM1-OMEGA V1 المؤرشفة دون أي تعديل عليها): "
                           "وضع إنقاذ الصواريخ RESCUE + 5 دروع جولة ثانية سببية (A1_S05 · A1_S14 · A2_C6 · A4_R2 بتبريد 12س + A2_V5 خام بلا تبريد) "
                           "+ قاع أرباح E2 ثلاثي (+14%→+6% / +18%→+10% / +20%→+12%) + قص الزومبي E1 (18س / MFE<3.5% / <=-2%) "
                           "+ وقف مشروط قبل TP1 (CSL_BTC05_50) + تهدئة 12س بعد خروج E1/CSL.",
            "source": "اعتماد صاحب القرار (2026-12-29 · إثبات BacktestEngine المتسلسل الحقيقي على 65/65 عملة × 403.6 يوم)",
            "reference_result": "🏆 نتائج RM1-OMEGA V2 المثبتة (65/65 عملة · 403.6 يوم): +1,496.01% صافي (+323.95% فوق V1 و +810.66% فوق RM1-p25 V2!) · "
                                "637 صفقة · WR 59.50% · PF 2.694/2.481 · 57/38 صاروخ (+2/+3 مُنقَذة!) · 54/65 عملة رابحة (47W/17L) · "
                                "147.5 يوم بالسوق · محفظة S20c +83.01% / 1h-MTM MDD 7.13% / Calmar 11.64 (2.42×!) / Sharpe 3.00.",
            "payload": RM1_OMEGA_V2,
            "notes": "مفعّلة حيّاً الآن كاستراتيجية مستقلة على مستوى المنظومة كلها بجوار TITAN-OMEGA_5A و TITAN-OMEGA-RSI3D و RM1-p25 V2.",
        },
        # 🛡️ RM1-OMEGA — البطل المطوّر المستقل لمسار RM1 (+1,172.07% صافي · PF 2.05 · Calmar 5.12!)
        {
            "id": "rm1_omega_v1",
            "title": "🛡️ RM1-OMEGA (+1,172.07% صافي · PF 2.05 · WR 54.1% · Calmar 5.12) — ZERO FEE",
            "description": "النسخة المطوّرة والمستقلة والمفعّلة حيّاً لمسار RM1 (بجوار RM1-p25 V2 دون أي تعديل عليها): "
                           "نواة RM1-p25 V2 + درع A1 (ADX 1h مغلق <34 مع صعود 6س >12% + تبريد 12س) + درع S1 (سيولة <1.05 مع RSI 3D>55 وقفل BAR_B 6س + تبريد 12س) "
                           "+ درع S2 (RVOL 1h<1.30 مع ATR% 1h>2.80% بلا تبريد 0h CD) + بنود O4_NONBTC (بلا BTC_BLEED) "
                           "+ قاع حماية الأرباح E2 بطبقتين (+14%→+6% و +18%→+10%).",
            "source": "اعتماد صاحب القرار (2026-12-28 · إثبات BacktestEngine المتسلسل الحقيقي على 65 عملة × 403.6 يوم)",
            "reference_result": "🛡️ نتائج RM1-OMEGA المثبتة (65 عملة · 403.6 يوم): +1,172.07% صافي (+486.72% / +71% فوق RM1-p25 V2!) · "
                                "752 صفقة (-244 صفقة فخ · WR 54.1%) · PF 2.048 · H1 +171.2% (كان -69.9%!) · H2 +1,000.9% · "
                                "50/64 عملة تحسّنت (boot_p=0.0000) · محفظة S20c +58.2% بـ MDD 10.04% و Calmar 5.12 (3.12×!).",
            "payload": RM1_OMEGA_V1,
            "notes": "مفعّلة حيّاً الآن كاستراتيجية مستقلة بجوار RM1-p25 V2 و TITAN-OMEGA_5A و TITAN-OMEGA-RSI3D على مستوى المنظومة كلها.",
        },
        # 🛡️ RM1-P25 V2 (A5_UltraClean_V2) — بطل المسار (أ) المعتمد حيّاً (+385.77% خام / +345.37% صافي · PF 2.33 · MDD 2.91%!)
        {
            "id": "rm1_p25_a5_v2",
            "title": "RM1-P25 V2 🛡️ (A5_UltraClean_V2) — +385.77% خام · PF 2.33 · MDD 2.91% · WR 55.94% — ZERO FEE",
            "description": "النسخة المطوّرة والمعتمدة حيّاً من RM1-p25 (بطل المسار أ · صفر ماكدات جديدة): "
                           "قمع RM1-p25 الهيكلي + (+DI > -DI على 1h) + 5 دروع غير ماكدية (FVG 1D+1h · 1d-SS L3 · Vol Climax · BTC Shock · PG 10%/1h) "
                           "+ جني 5%×5% وقفل BE 0% + تريلينق 9% + صائد القمم PDD 15m + خروج 4h+1h 45د.",
            "source": "اعتماد صاحب القرار (2026-12-22 · مختبر ترقية RM1-p25 الرسمي · 198 باك-تست على المحرك الحقيقي)",
            "reference_result": "🛡️ نتائج A5_UltraClean_V2 المثبتة على المحرك الحقيقي (22 عملة): "
                                "خام +385.77% (+85.78% فوق RM1-p25!) · صافي +345.37% (+111.18%!) · 202 صفقة · WR 55.94% (+12.47%!) · "
                                "PF 2.33 (+0.81!) · MDD 2.91% (-34%!) · H1 +79.94% (كان -7.41%!) · 18/22 رابحة · MANTA +33.16% (+72.5% تحسّن!).",
            "payload": RM1_P25_A5_V2,
            "notes": "قالب RM1-p25 V2 (A5_UltraClean_V2) المعتمد والمفعّل حيّاً الآن في كامل محركات التداول.",
        },
        # 🚀 RM1-B4 V2 (B4_No3D_EMA2_ADX15_Exit45m) — بطل المسار (ب) الموثّق (+405.66% خام · 319 صفقة · تداخل 34.5% فقط مع TITAN!)
        {
            "id": "rm1_b4_v2",
            "title": "RM1-B4 V2 🚀 (B4_No3D_EMA2_ADX15 · موثّقة) — +405.66% خام · 319 صفقة · تداخل 34.5% — ZERO FEE",
            "description": "بطل المسار (ب) الموثّق وجاهز للتفعيل بضغطة زر عند الحاجة (فرص أكثر + بُعد مستقل عن TITAN): "
                           "بدون 3D MACD (1D+4h+1h فقط) + السعر فوق EMA50/100 (1h) + ADX 1h>15 مع (+DI>-DI) "
                           "+ 5 دروع غير ماكدية (PG 4%/12h) + جني 5%×5% وقفل BE 0% + تريلينق 9% + PDD 15m + خروج 45د.",
            "source": "توثيق صاحب القرار (2026-12-22 · مختبر ترقية RM1-p25 الرسمي · بطل المسار ب)",
            "reference_result": "🚀 نتائج B4_No3D_EMA2_ADX15 المثبتة على المحرك الحقيقي (22 عملة): "
                                "أعلى خام +405.66% (+105.67% فوق RM1-p25!) · صافي +341.86% (+107.67%!) · 319 صفقة (97% فرص!) · "
                                "WR 48.28% · PF 1.77 · تداخل 34.5% فقط مع TITAN-6M-5/6 (40 صفقة رابحة فريدة!) · INIT +51.76% · ARB +59.33% · NEAR +47.49%.",
            "payload": RM1_B4_V2,
            "notes": "قالب RM1-B4 V2 موثّق بالكامل في المحرك والكتالوج (OFF افتراضياً — جاهز للتشغيل الفوري عند الحاجة).",
        },
        # ⚡ TITAN-RSI3D-DUAL — استراتيجية مستنسخة موحّدة (مركزان متوازيان: MACD 3D>0 و RSI 3D>50 & >1W · بدون 4h 6/13/4)
        {
            "id": "titan_rsi3d_dual_v1",
            "title": "⚡ TITAN-RSI3D-DUAL (مركزان متوازيان · MACD 3D>0 + RSI 3D>50 & >1W · بدون 4h 6/13/4)",
            "description": "استراتيجية مستنسخة ومستقلة عن TITAN-6M-5/6 (بدون 4h 6/13/4 كلياً): تفتح دخولاً عند تحقق MACD 3D (6/13/4) إيجابياً وفوق الصفر، ودخولاً موازياً مستقلاً عند تحقق RSI(14) 3D > 50 وفوق RSI(14) 1W — في شارت واحد ونتيجة واحدة.",
            "source": "استراتيجية TITAN-RSI3D-DUAL الموحّدة (2026-12-26)",
            "reference_result": "CATIUSDT آخر 7 أيام: 4 صفقات (4W/0L · 100%) · +52.56% خام / +51.76% صافي (قيد الاختبار الكامل على 65 عملة).",
            "payload": TITAN_RSI3D_DUAL_V1,
            "notes": "استراتيجية موحّدة مستقلة للباك-تست بمركزين متوازيين — لا تمس TITAN-6M-5/6 الحية.",
        },
    ]
