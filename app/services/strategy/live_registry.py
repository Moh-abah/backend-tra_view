# app/services/strategy/live_registry.py
"""✅ MULTI-STRATEGY-V1 — السجل المركزي الموحّد للاستراتيجيات الحية + مقيّم مصفوفة الماكدات السريع.

=============================================================================
🔒 قفل المرجع الذهبي للخماسي المعتمد (GOLDEN BASELINE LOCK — 2026-12-30)
=============================================================================
⛔ ممنوع تعديل أي شرط دخول أو درع أو مدة تبريد أو مخرج أو رقم في risk_profile
   أو مفاتيح التشغيل الافتراضية لأيٍّ من الاستراتيجيات الخمس المعتمدة أدناه بدون
   أمر صريح من المالك وإعادة إثبات على BacktestEngine الفعلي على 65/65 عملة.
✅ المرجع الكامل للعملات الـ 65 بالفواصل العشرية:
   • app/services/strategy/golden_baseline_65.json (325 سجل عملة × 4 منازل عشرية + 244 معاملاً مقفلاً)
   • app/services/strategy/GOLDEN_STRATEGIES_BASELINE.md
   • اختبار منع الانحراف الإلزامي قبل/بعد أي تعديل: python verify_golden_5_strategies.py

الأرقام المرجعية المقفلة (BacktestEngine الحقيقي · 65/65 عملة × 403.60 يوماً · مركز 1.0× · عمولة 0.20%):
  1. 🏆 TITAN-OMEGA_5A      (titan_omega4_v1)      : 1,147 صفقة · WR 52.92% · خام +2,323.5904% · صافي +2,094.1904% (@0.30%: +1,979.4904%) · PF 2.480/2.248 · R15=86 R20=58 · 54/65 · 4/4 أرباع · S20c +104.71%/MDD 5.34%/Cal 17.74
  2. 🔥 TITAN-OMEGA-RSI3D   (titan_omega_rsi3d_v1) :   967 صفقة · WR 53.36% · خام +1,840.6897% · صافي +1,647.2897% (@0.30%: +1,550.5897%) · PF 2.295/2.089 · R15=72 R20=48 · 53/65 · 4/4 أرباع · S20c  +96.17%/MDD 6.22%/Cal 13.48
     ⚡ DUAL (1+2 معاً)                             : 2,114 صفقة · WR 53.12% · خام +4,164.2801% · صافي +3,741.4801% · PF 2.392 · R15=158 R20=106 · 53/65 · مركّب +200.66%/MDD 9.01%/Cal 18.94
  3. 🏆 RM1-OMEGA V2        (rm1_omega_v2)         :   637 صفقة · WR 59.50% · خام +1,623.4135% · صافي +1,496.0135% (@0.30%: +1,432.3135%) · PF 2.694/2.481 · R15=57 R20=38 · 54/65 · 4/4 أرباع · S20c  +83.01%/MDD 7.13%/Cal 11.636
  4. ⚡ SCALP-OMEGA 3/4     (scalp_omega_v1)       : 1,420 صفقة · WR 63.73% · خام +1,127.7412% · صافي   +843.7412% (@0.30%:   +701.7412%) · PF 1.718/1.505 · TP+3.0%/SL-4.0% · 48/65 · 3/4 أرباع · S20c  +44.28%/MDD 5.74%/Cal 6.85
  5. 🚀 SCALP-OMEGA 5/4     (scalp_omega_54_v1)    : 1,099 صفقة · WR 52.87% · خام +1,282.7660% · صافي +1,062.9660% (@0.30%:   +953.0660%) · PF 1.849/1.659 · TP+5.0%/SL-4.0% · 48/65 · 4/4 أرباع · S20c  +55.44%/MDD 6.13%/Cal 8.01

الافتراضي المقفول عند أول تشغيل على سيرفر جديد:
  • المفعّلة (5 فقط): titan_omega4_v1 · titan_omega_rsi3d_v1 · rm1_omega_v2 · scalp_omega_v1 · scalp_omega_54_v1
  • الموقوفة (9 قديمة): rm1_v2 · rm1_p25_v1 · rm1_omega_v1 · rm1_b4_v2 · titan_prime_v1 · titan_prime_6m5_v1 · titan_scalp_34_v1 · aegis_titan_v1 · apex_sniper_v1
=============================================================================

يحقق المتطلبات المعتمدة من المالك:
  1. الإبقاء على RM1-V2 (RADAR-RM1-2545) تعمل كما هي 100% دون أي تعديل على منطقها.
  2. تجهيز الأبطال الجدد (TITAN-PRIME · AEGIS-TITAN · APEX-SNIPER) مطفأين افتراضياً
     (enabled_spot=False, enabled_futures=False) وجاهزين للتشغيل الفوري بضغطة زر.
  3. مفتاحان مستقلان لكل استراتيجية (enabled_spot · enabled_futures) + سقف مراكز وحجم
     صفقة وقائمة عملات اختيارية لكل استراتيجية (مع افتراضي موحّد من الإعدادات العامة).
  4. قواعد إدارة صفقة وخروج مستقلة لكل استراتيجية (TP / BE TP-Step-SL / Hard SL / Trailing / S8).
  5. مشاركة كاملة لحلقات الشموع في الذاكرة (Zero extra Binance API calls!) و0.00ms حمل
     إضافي عندما تكون RM1-V2 وحدها مفعّلة.
"""
from __future__ import annotations

import logging
import os
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ===========================================================================
# 1) الكتالوج الرسمي للاستراتيجيات الحية (المطابق 100% لـ 84 باك-تست رسمي)
# ===========================================================================
DEFAULT_LIVE_STRATEGY_KEY = "rm1_v2"
RM1_RADAR_LABEL = "RADAR-RM1-2545"

LIVE_STRATEGY_CATALOG: Dict[str, Dict[str, Any]] = {
    "rm1_v2": {
        "strategy_key": "rm1_v2",
        "radar_label": "RADAR-RM1-2545",
        "display_name": "RM1-V2 p200 (متوقفة — p200)",
        "short_name": "RM1-p200",
        "engine": "rm1_native",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,   # None = يرث السقف العام
        "quote_per_order": None,      # None = يرث الحجم العام
        "symbol_whitelist": [],       # [] = كل السوق
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 25.0},
                {"profit_pct": 10.0, "close_pct": 25.0},
                {"profit_pct": 15.0, "close_pct": 25.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 10.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "macd_4h_1h_2bars",
        },
        "description": "الاستراتيجية الحية الأساسية (RM1-2545 · ترند p200): قمع 9 بوابات + جني 5/10/15% (25% لكل هدف) + تريلينق 10% + خروج سلبية 4h+1h.",
    },
    "rm1_p25_v1": {
        "strategy_key": "rm1_p25_v1",
        "radar_label": "RADAR-RM1-P25",
        "display_name": "RM1-P25 V2 🛡️ (A5 UltraClean · +385.77% خام · PF 2.33)",
        "short_name": "RM1-p25 V2",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "rm1_4h1h_45m_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 10.0,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 3,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "require_di_bull_1h": True,
        },
        "entry_variant": "rm1_p25",
        "description": "🛡️ بطل المسار (أ) المعتمد حيّاً — RM1-p25 V2 (+377.48% خام · نسبة النجاح 56.0% · معامل الربح PF 2.30 = $2.30 ربح لكل $1 خسارة · أقصى تراجع MDD 2.93%): قمع RM1-p25 الهيكلي + (+DI > -DI على 1h) + 5 دروع غير ماكدية (FVG 1D+1h · 1d-SS L3 · Vol Climax · BTC Shock · حارس قفزة دقيقة PG 10%/1h) + جني 5%×5% وقفل تعادل BE 0% + تريلينق 9% + صائد القمم PDD 15m + خروج 4h+1h 45د.",
    },
    "rm1_omega_v1": {
        "strategy_key": "rm1_omega_v1",
        "radar_label": "RADAR-RM1-OMEGA",
        "display_name": "🛡️ RM1-OMEGA V1 📦 (موقوفة — استُبدلت بـ RM1-OMEGA V2 · +1,172.07%)",
        "short_name": "🛡️ RM1-OMEGA V1 (موقوفة)",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "archived": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "rm1_4h1h_45m_or_pdd_m25_15m_live_e2_dual",
            "max_entry_candle_jump_pct": 10.0,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 3,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "require_di_bull_1h": True,
            "omega4_guards_enabled": True,
            "omega4_btc_bleed_v2_enabled": False,
            "omega4_rm1_a1_enabled": True,
            "omega4_rm1_s2_enabled": True,
            "omega4_sig_cd_hours": 12.0,
            "e1_zombie_exit_enabled": False,
            "e2_profit_floor_enabled": True,
            "e2_tier1_arm_mfe_pct": 14.0,
            "e2_tier1_lock_sl_pct": 6.0,
            "e2_arm_mfe_pct": 18.0,
            "e2_lock_sl_pct": 10.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "rm1_omega",
        "description": "🛡️ البطل المطوّر المستقل RM1-OMEGA (إثبات BacktestEngine على 65 عملة × 403.6 يوم: +1,172.07% صافي · +486.72% فوق RM1-p25 V2 · PF 2.048 · WR 54.1% · 752 صفقة · H1 +171.2% · 50/64 عملة تحسّنت · محفظة S20c +58.2% بـ Calmar 5.12 = 3.12×!): نواة RM1-p25 V2 + درع A1 (ADX 1h مغلق <34 + صعود 6س >12%) + درع S1 (سيولة <1.05 + RSI 3D>55 مع BAR_B 6س) + درع S2 (RVOL 1h<1.30 + ATR% 1h>2.80% بلا تبريد 0h CD) + بنود O4_NONBTC (بدون BTC_BLEED) وتبريد SIG_CD 12س مستقل + قاع حماية أرباح E2 بطبقتين (+14%→+6% و +18%→+10%).",
    },
    "rm1_omega_v2": {
        "strategy_key": "rm1_omega_v2",
        "radar_label": "RADAR-RM1-OMEGA-V2",
        "display_name": "🏆 RM1-OMEGA V2 (+1,496.01% · WR 59.5% · PF 2.69 · Calmar 11.64)",
        "short_name": "🏆 RM1-OMEGA V2",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "rm1_4h1h_45m_or_pdd_m25_15m_live_e2_t3_e1_csl",
            "max_entry_candle_jump_pct": 10.0,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 3,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "require_di_bull_1h": True,
            "omega4_guards_enabled": True,
            "omega4_a1_r2_enabled": False,
            "omega4_a1_r3_enabled": False,
            "omega4_rm1_v2_rescue_a3_gt0": True,
            "omega4_btc_bleed_v2_enabled": False,
            "omega4_rm1_a1_enabled": True,
            "omega4_rm1_s2_enabled": True,
            "omega4_rm1_v2_r2_enabled": True,
            "omega4_sig_cd_hours": 12.0,
            "e1_zombie_exit_enabled": True,
            "e1_min_hours": 18.0,
            "e1_max_mfe_pct": 3.5,
            "e1_max_pnl_pct": -2.0,
            "e2_profit_floor_enabled": True,
            "e2_tier1_arm_mfe_pct": 14.0,
            "e2_tier1_lock_sl_pct": 6.0,
            "e2_arm_mfe_pct": 18.0,
            "e2_lock_sl_pct": 10.0,
            "e2_tier3_arm_mfe_pct": 20.0,
            "e2_tier3_lock_sl_pct": 12.0,
            "csl_btc_enabled": True,
            "csl_btc4h_min": 0.5,
            "csl_max_mfe_pct": 5.0,
            "csl_max_pnl_pct": -5.0,
            "post_exit_cd_hours": 12.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "rm1_omega_v2",
        "description": "🏆 البطل المعتمد الحيّ لمسار RM1 — RM1-OMEGA V2 (إثبات BacktestEngine الحقيقي على 65/65 عملة × 403.6 يوم: +1,496.01% صافي · +323.95% فوق V1 و +810.66% فوق RM1-p25 V2! · 637 صفقة · WR 59.50% · PF 2.694/2.481 · 57/38 صاروخ (+2/+3 مُنقَذة!) · 54/65 عملة رابحة (47W/17L) · 147.5 يوم · محفظة S20c +83.01% / 1h-MTM MDD 7.13% / Calmar 11.64 (2.42×!) / Sharpe 3.00): وضع إنقاذ الصواريخ RESCUE + 5 دروع جولة ثانية سببية (A1_S05 · A1_S14 · A2_C6 · A4_R2 بتبريد 12س + A2_V5 خام بلا تبريد) + قاع أرباح E2 ثلاثي (+14→+6 / +18→+10 / +20→+12%) + قص الزومبي E1 (18س / MFE<3.5% / <=-2%) + وقف مشروط قبل TP1 (CSL_BTC05_50) + تهدئة 12س بعد خروج E1/CSL.",
    },
    "rm1_b4_v2": {
        "strategy_key": "rm1_b4_v2",
        "radar_label": "RADAR-RM1-B4",
        "display_name": "RM1-B4 V2 🚀 (موثّقة · No3D + EMA2 + ADX15 · +405.66% خام)",
        "short_name": "RM1-B4 V2",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "rm1_4h1h_45m_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 4.0,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 3,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "require_di_bull_1h": True,
            "adx_1h_min": 15.0,
            "relax_ema2": True,
            "relax_no3d": True,
        },
        "entry_variant": "rm1_b4",
        "description": "🚀 بطل المسار (ب) الموثّق وجاهز للتشغيل عند الحاجة — RM1-B4 V2 (+405.66% خام / +341.86% صافي · 319 صفقة · نسبة النجاح 48.3% · معامل الربح PF 1.77 = $1.77 ربح لكل $1 خسارة · تداخل 34.5% فقط مع TITAN): بدون 3D MACD (1D+4h+1h فقط) + السعر فوق EMA50/100 (1h) + ADX 1h>15 و(+DI>-DI) + 5 دروع غير ماكدية (PG 4%/12h) + جني 5%×5% وقفل تعادل BE 0% + تريلينق 9% + PDD 15m + خروج 45د.",
    },
    "titan_prime_v1": {
        "strategy_key": "titan_prime_v1",
        "radar_label": "RADAR-TITAN-PRIME",
        "display_name": "TITAN-PRIME V4.6 📦 (مؤرشفة — ثقيلة 8/9 · +1,083.22%)",
        "short_name": "TITAN-V4.6 (مؤرشفة)",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "archived": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
        },
        "entry_variant": "titan_prime",
        "description": "📦 [مؤرشفة بتاريخ 2026-12-21 بأمر المالك — النسخة الثقيلة ذات الـ 9 ماكدات 8/9]: +1,083.22% خام / +1,005.62% صافي · معامل الربح PF 3.43 ($3.43 ربح لكل $1 خسارة) · أقصى تراجع MDD 2.91% · نسبة النجاح 56.7% · 22/22 صافي. أُوقفت وأُرشفت لاحتوائها على 3 ماكدات بطيئة واستُبدلت حيّاً بـ TITAN-PRIME V4.6-6M (5/6) مع بقاء مراكزها المفتوحة تحت مراقبة الخروج.",
    },
    "titan_omega4_v1": {
        "strategy_key": "titan_omega4_v1",
        "radar_label": "RADAR-TITAN-OMEGA4",
        "display_name": "🏆 TITAN-OMEGA_5A (+2,094.19% · PF 2.48 · 86/86 صاروخ)",
        "short_name": "🏆 TITAN-OMEGA_5A",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live_e1_e2",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "omega4_guards_enabled": True,
            "omega4_sig_cd_hours": 12.0,
            "e1_zombie_exit_enabled": True,
            "e1_min_hours": 24.0,
            "e1_max_mfe_pct": 2.0,
            "e1_max_pnl_pct": -2.5,
            "e2_profit_floor_enabled": True,
            "e2_arm_mfe_pct": 18.0,
            "e2_lock_sl_pct": 9.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "titan_omega4",
        "description": "🏆 البطل الحي المعتمد TITAN-OMEGA_5A (ترقية OMEGA_4 بربط H_A3 بتبريد SIG_CD 12س · +2,094.19% صافي · +874.3% فوق TITAN-6M-5/6 · PF 2.480 · WR 52.9% · 1,147 صفقة · 54/65 عملة رابحة · 86/86 صاروخ R15 · 58/58 صاروخ R20 · تراجع 3.78%/11.11% · محفظة S20c +125.79% بـ MDD 5.23% و Calmar 20.80): نواة TITAN-6M (5/6) + 6 دروع زمنية وسيولة وبيتكوين (A1_R2 · A1_R3 · H_A3_RSI · H_VOL_R3D55 · A5_VOL_SLOPE · BTC_BLEED_V2 بإعفاء EX4) + قفل تباطؤ BAR_B (48س/6س) + تبريد ثابت SIG_CD 12س (يشمل H_A3 لسدّ التسلّل) + قص الصفقات الخاملة E1 (24س) + قاع حماية الأرباح E2 (+18% → +9%).",
    },
    "titan_omega_rsi3d_v1": {
        "strategy_key": "titan_omega_rsi3d_v1",
        "radar_label": "RADAR-TITAN-OMEGA-RSI3D",
        "display_name": "🔥 TITAN-OMEGA-RSI3D (الذراع الثاني لـ DUAL · RSI 3D>50 · +3,741.48% مع OMEGA_5A)",
        "short_name": "🔥 TITAN-OMEGA-RSI3D",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live_e1_e2",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "omega4_guards_enabled": True,
            "omega4_sig_cd_hours": 12.0,
            "rsi_3d_gt50_only": True,
            "e1_zombie_exit_enabled": True,
            "e1_min_hours": 24.0,
            "e1_max_mfe_pct": 2.0,
            "e1_max_pnl_pct": -2.5,
            "e2_profit_floor_enabled": True,
            "e2_arm_mfe_pct": 18.0,
            "e2_lock_sl_pct": 9.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "titan_omega_rsi3d",
        "description": "🔥 الذراع الثاني الموازي لـ TITAN-OMEGA_5A (يشكّلان معاً وضع DUAL المثبَت على 65 عملة × 403.6 يوم: +3,741.48% صافي · PF 2.392 · WR 53.1% · 2,114 صفقة · 158 صاروخ R15 · 106 صاروخ R20 · محفظة S20c +200.7% بـ MDD 9.01% و Calmar 18.94): يستبدل شرط ماكد 3d (6/13/4) فقط بشرط RSI(14) 3D الحيّ المطابق لـ TradingView > 50 (دون مقارنة RSI 1W)، مع بقاء كامل شروط ودروع وخروج TITAN-OMEGA_5A الستة وتبريد SIG_CD 12س المستقل تماماً لكل استراتيجية.",
    },
    "titan_prime_6m5_v1": {
        "strategy_key": "titan_prime_6m5_v1",
        "radar_label": "RADAR-TITAN-6M5",
        "display_name": "TITAN-PRIME V4.6-6M 📦 (مؤرشفة — +1,219.85% · استُبدلت بـ OMEGA_4)",
        "short_name": "TITAN-6M-5/6 (مؤرشفة)",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "archived": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": True,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "titan_prime_6m5",
        "description": "⚡ البطل الحي المعتمد V4.6-6M (+1,432.27% خام / +1,147.07% صافي على 65 عملة): خالٍ من الماكدات الثلاثة البطيئة ويعتمد على تناغم 5/6 لحظياً + كامل دروع V4.6 (Vol Climax + BTC Shock + 1D-SS + FVG 1D+1h + صائد القمم PDD 15m + جني 5% وقفل تعادل BE 0% وتريلينق 9% + S8) مع درع السيولة ($2M) وعمق ±2% ($100K) جاهزين وقابلين للتفعيل/التعطيل بضغطة زر.",
    },
    "titan_scalp_34_v1": {
        "strategy_key": "titan_scalp_34_v1",
        "radar_label": "RADAR-TITAN-SCALP",
        "display_name": "⚡ TITAN-SCALP 3/4 (سكالبينق تايتن · TP +3% / SL -4% · PG 3.5%/1h · +823.95%)",
        "short_name": "⚡ TITAN-SCALP 3/4",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 3.0, "close_pct": 100.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": 4.0,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": True,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
        },
        "entry_variant": "titan_prime_6m5",
        "description": "⚡ محرك السكالبينق السريع المستقل — TITAN-SCALP 3/4 (+823.95% خام / +562.75% صافي · 1,306 صفقة · نسبة النجاح 62.0% · معامل الربح PF 1.53 = $1.53 ربح لكل $1 خسارة · أقصى تراجع MDD 4.42% · 21/22 رابحة · حارس قفزات PG 3.5%/1h): نفس دخول ودروع TITAN-PRIME V4.6-6M (5/6) لحظياً مع حظر قفزات ساعة واحدة فقط وإغلاق كامل 100% عند هدف +3.0% ووقف خسارة ثابت صلب -4.0% بقرارات ومراكز مستقلة تماماً.",
    },
    "scalp_omega_v1": {
        "strategy_key": "scalp_omega_v1",
        "radar_label": "RADAR-SCALP-OMEGA-34",
        "display_name": "⚡ SCALP-OMEGA 3/4 (+843.7% · WR 63.7% · PF 1.72 · Calmar 6.85 · TP+3%/SL-4%)",
        "short_name": "⚡ SCALP-OMEGA 3/4",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 3.0, "close_pct": 100.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": 4.0,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "omega4_guards_enabled": True,
            "omega4_scalp_sniper_enabled": True,
            "omega4_sig_cd_hours": 2.0,
            "fast_sl_cd_enabled": True,
            "fast_sl_max_minutes": 60.0,
            "fast_sl_cd_hours": 4.0,
            "entry_broadcast_dedup_sec": 90.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "scalp_omega",
        "description": "⚡ الاستراتيجية المستقلة SCALP-OMEGA 3/4 (ARM2_A_SNIPER_WILDER_CD2 · إثبات 65/65 عملة على BacktestEngine الحقيقي: +843.7% صافي @0.20% · +701.7% @0.30% · WR 63.7% · PF 1.718/1.505 · MDD 5.74% · Calmar 6.85 · +582.5% تحت -40bps+0.30%): دروع الماكرو والسيولة الأربعة (BTC_NONBULL_R3D50 + BTC_CALM_HIGH_ATR Wilder + LIQ_THIN_DRY + FAST_SL_60M_CD4H) + تبريد SIG_CD 2س + هدف TP +3.0% ووقف خسارة ثابت -4.0%.",
    },
    "scalp_omega_54_v1": {
        "strategy_key": "scalp_omega_54_v1",
        "radar_label": "RADAR-SCALP-OMEGA-54",
        "display_name": "🚀 SCALP-OMEGA 5/4 (+1,063.0% · PF 1.85 · Calmar 8.01 · 4/4 أرباع · TP+5%/SL-4%)",
        "short_name": "🚀 SCALP-OMEGA 5/4",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "quote_vol_gate_enabled": False,
        "min_quote_vol_24h_usd": 2_000_000.0,
        "orderbook_depth_gate_enabled": False,
        "min_orderbook_depth_2pct_usd": 100_000.0,
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 100.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": 4.0,
            "exit_mode": "s8_cb45_or_4h613_neg_or_pdd_m25_15m_live",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 1.0,
            "trailing_reclaim_bars": 3,
            "pdd_macd_exit_enabled": True,
            "pdd_macd_mfe_min_pct": 25.0,
            "pdd_macd_dd_pct": 4.5,
            "pdd_macd_key": "15m_12_26_4",
            "bearish_fvg_gate_enabled": True,
            "bearish_fvg_timeframes": ["1d", "1h"],
            "bearish_fvg_max_dist_pct": 3.0,
            "bearish_fvg_max_age_bars": 100,
            "bearish_fvg_max_boxes": 10,
            "daily_shooting_star_gate_enabled": True,
            "daily_shooting_star_lookback_bars": 2,
            "daily_shooting_star_bb_std": 2.0,
            "daily_shooting_star_invalidate_above_high": False,
            "volume_climax_gate_enabled": True,
            "volume_climax_h1_rvol": 7.0,
            "volume_climax_h1_lookback": 3,
            "volume_climax_d1_rvol": 3.0,
            "volume_climax_d1_uw_min": 0.45,
            "volume_climax_d1_lookback": 1,
            "btc_shock_gate_enabled": True,
            "btc_shock_window_hours": 12,
            "btc_shock_drop_pct": -2.5,
            "btc_shock_cooldown_hours": 8,
            "omega4_guards_enabled": True,
            "omega4_scalp_sniper_enabled": True,
            "omega4_sig_cd_hours": 2.0,
            "fast_sl_cd_enabled": True,
            "fast_sl_max_minutes": 60.0,
            "fast_sl_cd_hours": 4.0,
            "entry_broadcast_dedup_sec": 90.0,
            "quote_vol_gate_enabled": False,
            "min_quote_vol_24h_usd": 2_000_000.0,
            "orderbook_depth_gate_enabled": False,
            "min_orderbook_depth_2pct_usd": 100_000.0,
        },
        "entry_variant": "scalp_omega",
        "description": "🚀 البطل الهجين المستقل SCALP-OMEGA 5/4 (ARM3_B_SNIPER_TP5_WILDER_CD2 · إثبات 65/65 عملة على BacktestEngine الحقيقي: +1,063.0% صافي @0.20% · +953.1% @0.30% · WR 52.9% · PF 1.849/1.659 · 4/4 أرباع · 48W/17L · Calmar 8.01 · MDD 6.13% · +842.3% تحت -40bps+0.30%): دروع الماكرو والسيولة الأربعة + تبريد SIG_CD 2س + هدف TP +5.0% ووقف خسارة ثابت -4.0%.",
    },
    "aegis_titan_v1": {
        "strategy_key": "aegis_titan_v1",
        "radar_label": "RADAR-AEGIS-TITAN",
        "display_name": "AEGIS-TITAN V4 🛡️ (إيجيس-تايتن V4)",
        "short_name": "AEGIS-TITAN V4",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": 5.0,
            "exit_mode": "s8_cb45_or_4h613_neg",
            "max_entry_candle_jump_pct": 4.0,
            "pump_guard_cooldown_hours": 12.0,
        },
        "entry_variant": "aegis_titan",
        "description": "البطل #2 V4 (+809.68% خام / +714.68% صافي · معامل الربح PF 2.27 = $2.27 ربح لكل $1 خسارة · أقصى تراجع MDD 3.84% · وقف خسارة -5%): ترقية V4 بحارس PG 4%/12h + نفس دخول وخروج TITAN-PRIME V4 + وقف خسارة ثابت -5.0%.",
    },
    "apex_sniper_v1": {
        "strategy_key": "apex_sniper_v1",
        "radar_label": "RADAR-APEX-SNIPER",
        "display_name": "APEX-SNIPER V4 🎯 (أبيكس-سنايبر V4)",
        "short_name": "APEX-SNIPER V4",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 3.5, "close_pct": 5.0},
                {"profit_pct": 8.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg",
            "max_entry_candle_jump_pct": 4.0,
            "pump_guard_cooldown_hours": 12.0,
        },
        "entry_variant": "apex_sniper",
        "description": "البطل #4 V4 (+721.13% خام · نسبة النجاح 55.1% · ARB +87.25% · ENA +97.98%): ترقية V4 بحارس PG 4%/12h + S1 + F08 + 1m_12_26<1h + جني مرحلتين 3.5%/8% (5%+5%) وقفل تعادل BE 0% وإبقاء 90% + تريلينق 9% + خروج S8.",
    },
}

_LABEL_TO_KEY: Dict[str, str] = {
    v["radar_label"].upper(): k for k, v in LIVE_STRATEGY_CATALOG.items()
}
_LABEL_TO_KEY["RM1_2545"] = "rm1_v2"
_LABEL_TO_KEY["RM1-2545"] = "rm1_v2"
_LABEL_TO_KEY["RM1_V2"] = "rm1_v2"
_LABEL_TO_KEY["RM1_P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["RM1-P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["RADAR-RM1-P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["RM1-P25 V2"] = "rm1_p25_v1"
_LABEL_TO_KEY["RM1_OMEGA"] = "rm1_omega_v1"
_LABEL_TO_KEY["RM1-OMEGA"] = "rm1_omega_v1"
_LABEL_TO_KEY["🛡️ RM1-OMEGA"] = "rm1_omega_v1"
_LABEL_TO_KEY["RADAR-RM1-OMEGA"] = "rm1_omega_v1"
_LABEL_TO_KEY["RM1_OMEGA_V1"] = "rm1_omega_v1"
_LABEL_TO_KEY["RM1_OMEGA_V2"] = "rm1_omega_v2"
_LABEL_TO_KEY["RM1-OMEGA-V2"] = "rm1_omega_v2"
_LABEL_TO_KEY["RM1-OMEGA V2"] = "rm1_omega_v2"
_LABEL_TO_KEY["🏆 RM1-OMEGA V2"] = "rm1_omega_v2"
_LABEL_TO_KEY["RADAR-RM1-OMEGA-V2"] = "rm1_omega_v2"
_LABEL_TO_KEY["RM1_B4"] = "rm1_b4_v2"
_LABEL_TO_KEY["RM1-B4"] = "rm1_b4_v2"
_LABEL_TO_KEY["RM1-B4 V2"] = "rm1_b4_v2"
_LABEL_TO_KEY["RADAR-RM1-B4"] = "rm1_b4_v2"
_LABEL_TO_KEY["TITAN_PRIME"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME-V4.1"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME-V4.2"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-V4.2"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME-V4.3"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-V4.3"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-V4.6"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN_OMEGA4"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN-OMEGA4"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN-OMEGA_4"] = "titan_omega4_v1"
_LABEL_TO_KEY["🏆 TITAN-OMEGA_4"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN_OMEGA5A"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN-OMEGA5A"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN-OMEGA_5A"] = "titan_omega4_v1"
_LABEL_TO_KEY["🏆 TITAN-OMEGA_5A"] = "titan_omega4_v1"
_LABEL_TO_KEY["RADAR-TITAN-OMEGA4"] = "titan_omega4_v1"
_LABEL_TO_KEY["TITAN_OMEGA_RSI3D"] = "titan_omega_rsi3d_v1"
_LABEL_TO_KEY["TITAN-OMEGA-RSI3D"] = "titan_omega_rsi3d_v1"
_LABEL_TO_KEY["🔥 TITAN-OMEGA-RSI3D"] = "titan_omega_rsi3d_v1"
_LABEL_TO_KEY["RADAR-TITAN-OMEGA-RSI3D"] = "titan_omega_rsi3d_v1"
_LABEL_TO_KEY["TITAN_OMEGA_RSI3D_V1"] = "titan_omega_rsi3d_v1"
_LABEL_TO_KEY["TITAN_PRIME_6M5"] = "titan_prime_6m5_v1"
_LABEL_TO_KEY["TITAN-PRIME-6M5"] = "titan_prime_6m5_v1"
_LABEL_TO_KEY["TITAN-6M-5/6"] = "titan_prime_6m5_v1"
_LABEL_TO_KEY["TITAN-V4.6-6M"] = "titan_prime_6m5_v1"
_LABEL_TO_KEY["RADAR-TITAN-6M5"] = "titan_prime_6m5_v1"
_LABEL_TO_KEY["TITAN_SCALP_34"] = "titan_scalp_34_v1"
_LABEL_TO_KEY["TITAN-SCALP-34"] = "titan_scalp_34_v1"
_LABEL_TO_KEY["TITAN-SCALP 3/4"] = "titan_scalp_34_v1"
_LABEL_TO_KEY["⚡ TITAN-SCALP 3/4"] = "titan_scalp_34_v1"
_LABEL_TO_KEY["RADAR-TITAN-SCALP"] = "titan_scalp_34_v1"
_LABEL_TO_KEY["SCALP_OMEGA"] = "scalp_omega_v1"
_LABEL_TO_KEY["SCALP-OMEGA"] = "scalp_omega_v1"
_LABEL_TO_KEY["SCALP-OMEGA 3/4"] = "scalp_omega_v1"
_LABEL_TO_KEY["⚡ SCALP-OMEGA 3/4"] = "scalp_omega_v1"
_LABEL_TO_KEY["RADAR-SCALP-OMEGA-34"] = "scalp_omega_v1"
_LABEL_TO_KEY["SCALP_OMEGA_54"] = "scalp_omega_54_v1"
_LABEL_TO_KEY["SCALP-OMEGA-54"] = "scalp_omega_54_v1"
_LABEL_TO_KEY["SCALP-OMEGA 5/4"] = "scalp_omega_54_v1"
_LABEL_TO_KEY["🚀 SCALP-OMEGA 5/4"] = "scalp_omega_54_v1"
_LABEL_TO_KEY["RADAR-SCALP-OMEGA-54"] = "scalp_omega_54_v1"
_LABEL_TO_KEY["AEGIS_TITAN"] = "aegis_titan_v1"
_LABEL_TO_KEY["AEGIS-TITAN"] = "aegis_titan_v1"
_LABEL_TO_KEY["APEX_SNIPER"] = "apex_sniper_v1"
_LABEL_TO_KEY["APEX-SNIPER"] = "apex_sniper_v1"


def strategy_key_from_radar_label(label: Optional[str]) -> str:
    """تحويل اسم استراتيجية الرادار أو الاسم المختصر إلى strategy_key المعياري."""
    if not label:
        return DEFAULT_LIVE_STRATEGY_KEY
    raw = str(label).strip()
    up = raw.upper()
    if raw in LIVE_STRATEGY_CATALOG:
        return raw
    if up in _LABEL_TO_KEY:
        return _LABEL_TO_KEY[up]
    for k, v in LIVE_STRATEGY_CATALOG.items():
        if k.upper() == up or v["short_name"].upper() == up:
            return k
    return DEFAULT_LIVE_STRATEGY_KEY


def strategy_radar_label(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["radar_label"]


def strategy_display_name(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["display_name"]


def strategy_short_name(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["short_name"]


def is_multi_strategy_radar_label(label: Optional[str]) -> bool:
    if not label:
        return False
    return str(label).strip().upper() in _LABEL_TO_KEY


# ===========================================================================
# 2) كاش الإعدادات الحية (قراءة فائقة السرعة بدون إبطاء الماسح أو المنفذ)
# ===========================================================================
_CFG_CACHE_TTL_SEC = 2.0
_cfg_cache_ts: float = 0.0
_cfg_cache_val: Optional[Dict[str, Dict[str, Any]]] = None


def _merge_overrides(overrides: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    raw_ov = overrides if isinstance(overrides, dict) else {}
    for key, base in LIVE_STRATEGY_CATALOG.items():
        item = deepcopy(base)
        rp = item.setdefault("risk_profile", {})
        # ✅ DEPTH-LIQ-CTRL1: افتراضيات موحّدة (معطّلة في البداية مع القيم الجاهزة $2M سيولة · $100K عمق ±2%)
        item["quote_vol_gate_enabled"] = bool(item.get("quote_vol_gate_enabled", False))
        item["min_quote_vol_24h_usd"] = float(item.get("min_quote_vol_24h_usd") or rp.get("min_quote_vol_24h_usd") or 2_000_000.0)
        item["orderbook_depth_gate_enabled"] = bool(item.get("orderbook_depth_gate_enabled", False))
        item["min_orderbook_depth_2pct_usd"] = float(item.get("min_orderbook_depth_2pct_usd") or rp.get("min_orderbook_depth_2pct_usd") or 100_000.0)
        ov = raw_ov.get(key)
        if isinstance(ov, dict):
            for field in ("enabled_spot", "enabled_futures", "quote_vol_gate_enabled", "orderbook_depth_gate_enabled"):
                if field in ov and ov[field] is not None:
                    item[field] = bool(ov[field])
            if "max_open_positions" in ov:
                v = ov["max_open_positions"]
                item["max_open_positions"] = int(v) if (v is not None and int(v) > 0) else None
            if "quote_per_order" in ov:
                v = ov["quote_per_order"]
                item["quote_per_order"] = float(v) if (v is not None and float(v) > 0) else None
            if "min_quote_vol_24h_usd" in ov and ov["min_quote_vol_24h_usd"] is not None:
                v = float(ov["min_quote_vol_24h_usd"])
                item["min_quote_vol_24h_usd"] = max(0.0, v)
            if "min_orderbook_depth_2pct_usd" in ov and ov["min_orderbook_depth_2pct_usd"] is not None:
                v = float(ov["min_orderbook_depth_2pct_usd"])
                item["min_orderbook_depth_2pct_usd"] = max(0.0, v)
            if "symbol_whitelist" in ov and isinstance(ov["symbol_whitelist"], list):
                item["symbol_whitelist"] = sorted({
                    str(s).upper().strip() for s in ov["symbol_whitelist"] if str(s).strip()
                })
        # مزامنة القيم داخل risk_profile أيضاً لضمان توحّد القراءة في كل المحركات
        rp["quote_vol_gate_enabled"] = item["quote_vol_gate_enabled"]
        rp["min_quote_vol_24h_usd"] = item["min_quote_vol_24h_usd"]
        rp["orderbook_depth_gate_enabled"] = item["orderbook_depth_gate_enabled"]
        rp["min_orderbook_depth_2pct_usd"] = item["min_orderbook_depth_2pct_usd"]
        merged[key] = item
    return merged


def invalidate_strategy_cache() -> None:
    global _cfg_cache_ts, _cfg_cache_val
    _cfg_cache_ts = 0.0
    _cfg_cache_val = None


def get_all_live_strategies_sync(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """قراءة سريعة (Cached 2s) لجميع الاستراتيجيات الحية — مناسبة لخيط الفيوتشر المتزامن."""
    global _cfg_cache_ts, _cfg_cache_val
    now = time.monotonic()
    if not force and _cfg_cache_val is not None and (now - _cfg_cache_ts) < _CFG_CACHE_TTL_SEC:
        return _cfg_cache_val

    overrides: Optional[Dict[str, Any]] = None
    db_url = os.environ.get("DATABASE_URL") or ""
    if db_url and "postgres" in db_url.lower():
        try:
            import psycopg2  # type: ignore
            pg_url = db_url.replace("+asyncpg", "").replace("+psycopg", "")
            conn = psycopg2.connect(pg_url, connect_timeout=3)
            try:
                conn.set_session(readonly=True, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute("SELECT strategy_configs FROM exec_settings WHERE id = 1 LIMIT 1")
                    row = cur.fetchone()
                    if row and isinstance(row[0], dict):
                        overrides = row[0]
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            overrides = None

    merged = _merge_overrides(overrides)
    _cfg_cache_val = merged
    _cfg_cache_ts = now
    return merged


async def get_all_live_strategies(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """قراءة غير متزامنة (Cached 2s) لجميع الاستراتيجيات الحية من exec_settings.strategy_configs."""
    global _cfg_cache_ts, _cfg_cache_val
    now = time.monotonic()
    if not force and _cfg_cache_val is not None and (now - _cfg_cache_ts) < _CFG_CACHE_TTL_SEC:
        return _cfg_cache_val

    overrides: Optional[Dict[str, Any]] = None
    try:
        from app.models.exec_models import ExecSettings
        from app.services.r70_db import r70_session_maker
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(ExecSettings, 1)
            if row is not None and isinstance(getattr(row, "strategy_configs", None), dict):
                overrides = dict(row.strategy_configs)
    except Exception:  # noqa: BLE001
        overrides = None

    merged = _merge_overrides(overrides)
    _cfg_cache_val = merged
    _cfg_cache_ts = now
    return merged


async def update_live_strategy_config(strategy_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    """تحديث إعدادات استراتيجية حية (enabled_spot / enabled_futures / max_open_positions / quote_per_order / symbol_whitelist)."""
    from app.models.exec_models import ExecSettings
    from app.services.r70_db import r70_session_maker

    key = strategy_key_from_radar_label(strategy_key)
    if key not in LIVE_STRATEGY_CATALOG:
        raise KeyError(f"Unknown live strategy: {strategy_key}")

    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(ExecSettings, 1)
        if row is None:
            row = ExecSettings(id=1)
            session.add(row)
            await session.flush()
        cfgs = dict(getattr(row, "strategy_configs", None) or {})
        cur_ov = dict(cfgs.get(key) or {})
        for field in ("enabled_spot", "enabled_futures", "quote_vol_gate_enabled", "orderbook_depth_gate_enabled"):
            if field in patch and patch[field] is not None:
                cur_ov[field] = bool(patch[field])
        if "max_open_positions" in patch:
            v = patch["max_open_positions"]
            cur_ov["max_open_positions"] = int(v) if (v is not None and int(v) > 0) else None
        if "quote_per_order" in patch:
            v = patch["quote_per_order"]
            cur_ov["quote_per_order"] = float(v) if (v is not None and float(v) > 0) else None
        if "min_quote_vol_24h_usd" in patch and patch["min_quote_vol_24h_usd"] is not None:
            cur_ov["min_quote_vol_24h_usd"] = max(0.0, float(patch["min_quote_vol_24h_usd"]))
        if "min_orderbook_depth_2pct_usd" in patch and patch["min_orderbook_depth_2pct_usd"] is not None:
            cur_ov["min_orderbook_depth_2pct_usd"] = max(0.0, float(patch["min_orderbook_depth_2pct_usd"]))
        if "symbol_whitelist" in patch and patch["symbol_whitelist"] is not None:
            cur_ov["symbol_whitelist"] = sorted({
                str(s).upper().strip() for s in patch["symbol_whitelist"] if str(s).strip()
            })
        cfgs[key] = cur_ov
        row.strategy_configs = cfgs
        await session.commit()

    invalidate_strategy_cache()
    all_strats = await get_all_live_strategies(force=True)
    return all_strats[key]


def get_strategy_risk_profile(strategy_key: Optional[str], global_settings: Any = None) -> Dict[str, Any]:
    """إرجاع ملف إدارة المخاطرة الدقيق لصفقة تابعة للاستراتيجية المحددة.

    • لـ RM1-V2: يحترم التخصيصات الحية في global_settings (partial_tp_levels / trailing_stop_pct)
      حتى لا يتغير سلوك الاستراتيجية الأساسية قيد أنملة.
    • للأبطال الجدد (TITAN-PRIME / AEGIS-TITAN / APEX-SNIPER): يطبّق معادلاتهم المثبتة حرفياً
      (TP1 5% أو 3.5%/8% + قفل التعادل BE 0% + Hard SL -5% لـ AEGIS + تريلينق 9%).
    """
    key = strategy_key_from_radar_label(strategy_key)
    spec = LIVE_STRATEGY_CATALOG.get(key, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])
    rp = deepcopy(spec["risk_profile"])
    if key == "rm1_v2" and global_settings is not None:
        raw_lvls = getattr(global_settings, "partial_tp_levels", None)
        if isinstance(raw_lvls, list) and raw_lvls:
            rp["partial_tp_levels"] = [dict(x) for x in raw_lvls]
        tr_on = getattr(global_settings, "trailing_stop_enabled", None)
        if tr_on is not None:
            rp["trailing_stop_enabled"] = bool(tr_on)
        tr_pct = getattr(global_settings, "trailing_stop_pct", None)
        if tr_pct is not None and float(tr_pct) > 0:
            rp["trailing_stop_pct"] = float(tr_pct)
    rp["strategy_key"] = key
    rp["display_name"] = spec["display_name"]
    rp["short_name"] = spec["short_name"]
    return rp


# ===========================================================================
# 3) مقيّم مصفوفة الـ 26 ماكد السريع للرادار الحي (Zero extra Binance API!)
# ===========================================================================
def _ema_np(arr: np.ndarray, span: int) -> np.ndarray:
    """✅ TV-MACD-SMA-SIG1: متوسط EMA مطابق 100% لـ TradingView ta.ema (بذرة SMA عند span-1)."""
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    if n < span or span <= 1:
        out[0] = float(arr[0])
        for i in range(1, n):
            out[i] = alpha * float(arr[i]) + (1.0 - alpha) * out[i - 1]
        return out
    seed = float(np.mean(arr[:span]))
    out[:span] = seed
    for i in range(span, n):
        out[i] = alpha * float(arr[i]) + (1.0 - alpha) * out[i - 1]
    return out


def _sma_np(arr: np.ndarray, period: int) -> np.ndarray:
    """متوسط SMA مطابق 100% لـ TradingView ta.sma(macd, signal) (CM_Ult_MacD_MTF)."""
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    p = max(1, int(period))
    csum = 0.0
    for i in range(n):
        csum += float(arr[i])
        if i >= p:
            csum -= float(arr[i - p])
            out[i] = csum / float(p)
        else:
            out[i] = csum / float(i + 1)
    return out


def _macd_tuple(closes: np.ndarray, fast: int, slow: int, sig: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """✅ TV-MACD-SMA-SIG1: تطابق 100.000% مع TradingView CM_Ult_MacD_MTF + الشارت + الباك-تست:
    - MACD Line = ta.ema(close, fast) - ta.ema(close, slow) (بذرة SMA)
    - Signal Line = ta.sma(macd_line, sig) (SMA — وليس EMA!)"""
    if len(closes) < 3:
        z = np.zeros(max(1, len(closes)), dtype=np.float64)
        return z, z, z
    line = _ema_np(closes, fast) - _ema_np(closes, slow)
    signal = _sma_np(line, sig)
    hist = line - signal
    return line, signal, hist


def _resample_closes(candles: List[Dict[str, Any]], bucket_ms: int) -> np.ndarray:
    """تجميع سريع (Pure Python/NumPy) لإغلاقات فريم أعلى من شموع الرام بدون أي طلب شبكة."""
    if not candles:
        return np.array([], dtype=np.float64)
    buckets: List[float] = []
    last_b = -1
    for c in candles:
        ts = int(c.get("open_time") or c.get("timestamp") or 0)
        cl = float(c.get("close") or 0.0)
        if ts <= 0 or cl <= 0:
            continue
        b = ts // bucket_ms
        if b != last_b:
            buckets.append(cl)
            last_b = b
        else:
            buckets[-1] = cl
    return np.asarray(buckets, dtype=np.float64)


def _closes_from_candles(
    candles: List[Dict[str, Any]],
    live_close: Optional[float] = None,
    *,
    bucket_ms: int = 0,
    now_ms: int = 0,
) -> np.ndarray:
    """استخراج مصفوفة الإغلاقات مع حقن السعر الحي بدقة:
    • إذا كانت آخر شمعة في نفس الوعاء الزمني الحالي ⇒ نحدّث إغلاقها بالسعر الحي.
    • إذا كانت آخر شمعة من وعاء مغلق سابق ⇒ نُضيف السعر الحي كشمعة جارية جديدة (لا نستبدل المغلقة!).
    """
    if not candles:
        return np.array([], dtype=np.float64)
    arr = np.fromiter((float(c.get("close") or 0.0) for c in candles), dtype=np.float64)
    if live_close is not None and live_close > 0 and len(arr) > 0:
        lc = float(live_close)
        if bucket_ms > 0 and now_ms > 0:
            last_ts = int(candles[-1].get("open_time") or candles[-1].get("timestamp") or 0)
            # ✅ TITAN-1W-RING1: مقارنة مستقلة عن مرساة Epoch (تعمل بدقة 100% لشموع 1w الإثنين و3d وكل الفريمات)
            if last_ts > 0 and now_ms >= (last_ts + bucket_ms):
                return np.append(arr, lc)
        arr[-1] = lc
    return arr


def _trf_p25_bullish(c1m: List[Dict[str, Any]], live_close: Optional[float] = None) -> Tuple[bool, Optional[float]]:
    """✅ EXACT-TV-P25-1M: فحص انحياز الترند الفركتالي p25 على شموع 1m بنفس الدالة الرسمية
    في الشارت والباك-تست حرفياً (auto_trendlines_fractal · periods=[25] · pivot_mode='tradingview').

    يشترط تماماً مثل الباك-تست والشارت (TRF-P25-ENTRY1 + TRF-P25-CLOSE1):
      1. تكوّن خط p25 العلوي (trf_p25_upper is not None) — رفض تحفظي إن لم يتكوّن.
      2. إغلاق/انحياز الشمعة فوقه (trf_p25_bias > 0.5).
      3. السعر الحي فوق الخط العلوي (px > trf_p25_upper).
    """
    if not c1m or len(c1m) < 80:
        return False, None
    try:
        from app.services.indicators.trend_fractals import auto_trendlines_fractal
        window = c1m[-800:] if len(c1m) > 800 else list(c1m)
        if live_close is not None and live_close > 0 and window:
            last_bar = dict(window[-1])
            lc = float(live_close)
            last_bar["close"] = lc
            if lc > float(last_bar.get("high") or 0.0):
                last_bar["high"] = lc
            if lc < float(last_bar.get("low") or lc):
                last_bar["low"] = lc
            window = list(window[:-1]) + [last_bar]
        trf = auto_trendlines_fractal(window, periods=[25], pivot_mode="tradingview")
        t_series = (trf or {}).get("series") or {}
        u_ser = t_series.get("trf_p25_upper") or []
        b_ser = t_series.get("trf_p25_bias") or []
        p25_upper = None
        for v in reversed(u_ser):
            if v is not None and not (isinstance(v, float) and np.isnan(v)):
                p25_upper = float(v)
                break
        p25_bias = None
        for v in reversed(b_ser):
            if v is not None and not (isinstance(v, float) and np.isnan(v)):
                p25_bias = float(v)
                break
        px = float(live_close) if (live_close and live_close > 0) else float(window[-1].get("close") or 0.0)
        if p25_upper is None or p25_bias is None:
            return False, None
        passed = bool(p25_bias > 0.5 and px > p25_upper)
        return passed, p25_upper
    except Exception:  # noqa: BLE001
        logger.debug("_trf_p25_bullish failed", exc_info=True)
        return False, None


def _ppdd_4h_ok(
    c4h: List[Dict[str, Any]],
    live_close: Optional[float] = None,
    c1h: Optional[List[Dict[str, Any]]] = None,
    c1m: Optional[List[Dict[str, Any]]] = None,
    break_bars: int = 1,
) -> Tuple[bool, float]:
    """✅ FIX #1 — فحص بوابة PPDD OB 4h بدقة 100% مطابقة للباك-تست عبر exact_ppdd_4h_live (ppdd_ob_gate).

    يُلغي التقريب السابق (نسبة خطأ 27.69% في الفتح الكاذب) ويعيد (passed, level) بـ relock_below=True + wick_max!
    """
    if len(c4h) < 5:
        return True, 0.0
    from app.services.indicators.omega4_guards import exact_ppdd_4h_live
    info = exact_ppdd_4h_live(
        c1h=c1h,
        c4h=c4h,
        c1m=c1m,
        live_close=live_close,
        break_bars=break_bars,
    )
    return bool(info.get("passed", True)), float(info.get("level") or 0.0)


def fast_prefilter_extra_strategies(
    *,
    c1h: List[Dict[str, Any]],
    c4h: List[Dict[str, Any]],
    live_close: Optional[float],
    rm1_gates_detail: Optional[Dict[str, Any]] = None,
) -> bool:
    """✅ FAST-PREFILTER-V41B (<0.2ms في الرام · مستقل 100% عن اختصار RM1-p200 لـ ADX/p200!):

    يتحقق من الشرطين المشتركين بين RM1-p25 وTITAN-PRIME V4.1 مباشرةً من 1h/4h في الرام:
      1. ماكد 4h (12/26/4) و 1h (12/26/4) كلاهما إيجابي.
      2. بوابة PPDD OB 4h مفتوحة (من gd إن حُسبت، أو مباشرةً من c4h في الرام إن اختصرها RM1).
    """
    if not c1h or not c4h:
        return False
    px = float(live_close) if (live_close and live_close > 0) else float(c1h[-1].get("close") or 0.0)
    if px <= 0.0:
        return False
    now_ms_ref = int(time.time() * 1000)
    cl_1h = _closes_from_candles(c1h, live_close=px, bucket_ms=3_600_000, now_ms=now_ms_ref)
    cl_4h = _closes_from_candles(c4h, live_close=px, bucket_ms=14_400_000, now_ms=now_ms_ref)
    m_1h = _macd_tuple(cl_1h, 12, 26, 4)
    m_4h = _macd_tuple(cl_4h, 12, 26, 4)
    if not (len(m_1h[2]) > 0 and m_1h[2][-1] > 0.0 and len(m_4h[2]) > 0 and m_4h[2][-1] > 0.0):
        return False
    gd = rm1_gates_detail or {}
    ppdd_raw = (gd.get("gate8_ppdd_4h") or {}).get("passed")
    if ppdd_raw is True:
        return True
    if ppdd_raw is False:
        return False
    ppdd_ok, _ = _ppdd_4h_ok(c4h, live_close=px, c1h=c1h, break_bars=1)
    return bool(ppdd_ok)


TITAN_INDEPENDENT_COLD_KEYS = frozenset({
    "titan_omega4_v1",
    "titan_omega_rsi3d_v1",
    "titan_prime_6m5_v1",
    "titan_scalp_34_v1",
    "scalp_omega_v1",
    "scalp_omega_54_v1",
    "titan_prime_v1",
    "aegis_titan_v1",
    "apex_sniper_v1",
})


def titan_cold_prefilter_4h(
    *,
    c4h: List[Dict[str, Any]],
    live_close: Optional[float],
) -> bool:
    """✅ TITAN-COLD-PROMOTE1 (المرحلة 1 — 4h فقط · <0.1ms في الرام):
    يفحص شروط 4h الإلزامية في TITAN (4h 12/26/4 > 0 و 4h 6/13/4 > 0 وفوق الصفر + PPDD OB 4h مفتوح)
    لتصفية ~85% من السوق قبل جلب فريم 1d."""
    if not c4h or len(c4h) < 35:
        return False
    px = float(live_close) if (live_close and live_close > 0) else float(c4h[-1].get("close") or 0.0)
    if px <= 0.0:
        return False
    now_ms_ref = int(time.time() * 1000)
    cl_4h = _closes_from_candles(c4h, live_close=px, bucket_ms=14_400_000, now_ms=now_ms_ref)
    m4_12 = _macd_tuple(cl_4h, 12, 26, 4)
    if not (len(m4_12[2]) > 0 and m4_12[2][-1] > 0.0):
        return False
    m4_6 = _macd_tuple(cl_4h, 6, 13, 4)
    if not (len(m4_6[2]) > 0 and m4_6[2][-1] > 0.0 and m4_6[0][-1] > 0.0):
        return False
    ppdd_ok, _ = _ppdd_4h_ok(c4h, live_close=px)
    return bool(ppdd_ok)


def titan_cold_prefilter(
    *,
    c4h: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    live_close: Optional[float],
) -> bool:
    """✅ TITAN-COLD-PROMOTE1 (المرحلة الكاملة 4h + 1d · مستقل 100% عن gate1_ll و EMA 50/100/200):
    يُرقّي العملة إلى HOT لمحركات TITAN إذا كانت شروط TITAN العليا متحققة (4h MACD + PPDD 4h + 1d MACD > 0)."""
    if not titan_cold_prefilter_4h(c4h=c4h, live_close=live_close):
        return False
    # ✅ NEW-LISTING-GRACE2: إذا فشل جلب c1d كلياً (قائمة فارغة) نرفض، أما إذا كانت العملة حديثة الإدراج
    # (عدد شموعها اليومية 1..28 أقل من طول ماكد اليومي 29) وفريم 4h متكوّن وإيجابي ← نرقّيها إلى HOT فوراً!
    if not c1d:
        return False
    if len(c1d) < 29:
        return True
    px = float(live_close) if (live_close and live_close > 0) else float(c1d[-1].get("close") or 0.0)
    if px <= 0.0:
        return False
    now_ms_ref = int(time.time() * 1000)
    cl_1d = _closes_from_candles(c1d, live_close=px, bucket_ms=86_400_000, now_ms=now_ms_ref)
    m1d_12 = _macd_tuple(cl_1d, 12, 26, 4)
    return bool(len(m1d_12[2]) > 0 and m1d_12[2][-1] > 0.0)


def _pump_guard_ok(c1h: List[Dict[str, Any]], live_close: Optional[float] = None, max_pct: float = 15.0) -> bool:
    """حارس البمب (أقل من +15% خلال آخر 24 ساعة)."""
    if len(c1h) < 25:
        return True
    cur = float(live_close) if (live_close and live_close > 0) else float(c1h[-1].get("close") or 0.0)
    ref = float(c1h[-25].get("close") or 0.0)
    if cur <= 0 or ref <= 0:
        return True
    return ((cur / ref) - 1.0) * 100.0 <= max_pct


def _spike_guard_v4_ok(
    c1m: List[Dict[str, Any]],
    live_close: Optional[float] = None,
    max_jump_pct: float = 4.0,
    cooldown_hours: float = 12.0,
) -> bool:
    """✅ V4 ANTI-SPIKE PUMP GUARD (PG 4.0% / 12.0h) — مطابق 100% لمحرك engine1.py (PUMP-GUARD1).

    يفحص شموع الدقيقة الأخيرة خلال نافذة التبريد (12 ساعة = 720 شمعة 1m):
      • لكل شمعة k: jump = max((C - O)/O, (C - prevC)/prevC) * 100
      • إذا قفزت أي شمعة دقيقة واحدة >= max_jump_pct (4.0%) خلال آخر 12 ساعة ⇒ يُرفض الدخول.
    """
    if not c1m or max_jump_pct <= 0.0:
        return True
    last_ts = int(c1m[-1].get("open_time") or c1m[-1].get("timestamp") or 0)
    cd_ms = int(round(max(0.0, cooldown_hours) * 3_600_000.0))
    n = len(c1m)
    start_idx = max(0, n - max(1, int(cooldown_hours * 60.0) + 5))
    prev_c = float(c1m[start_idx - 1].get("close") or 0.0) if start_idx > 0 else 0.0
    for idx in range(start_idx, n):
        bar = c1m[idx]
        ts = int(bar.get("open_time") or bar.get("timestamp") or 0)
        o = float(bar.get("open") or 0.0)
        c = float(live_close) if (idx == n - 1 and live_close and live_close > 0) else float(bar.get("close") or 0.0)
        if cd_ms > 0 and last_ts > 0 and ts > 0 and (last_ts - ts) >= cd_ms:
            prev_c = c
            continue
        j_oc = ((c - o) / o * 100.0) if o > 0.0 else 0.0
        j_cc = ((c - prev_c) / prev_c * 100.0) if prev_c > 0.0 else j_oc
        if max(j_oc, j_cc) >= max_jump_pct:
            return False
        prev_c = c
    return True


# تتبّع زمن استمرار شروط الخروج في الذاكرة (مطابق لـ confirm_bars: 45m / 5m / 2m في الباك-تست)
_EXIT_STREAK_SINCE: Dict[Tuple[str, str], float] = {}


def _check_exit_streak(symbol: str, branch: str, active: bool, required_sec: float, now_mono: float) -> bool:
    """التحقق من استمرار شرط الخروج دون انقطاع لمدة required_sec ثانية (صفر إشارات كاذبة من ذيل لحظي)."""
    key = (symbol, branch)
    if not active:
        _EXIT_STREAK_SINCE.pop(key, None)
        return False
    first = _EXIT_STREAK_SINCE.get(key)
    if first is None:
        _EXIT_STREAK_SINCE[key] = now_mono
        return required_sec <= 0.0
    return (now_mono - first) >= required_sec


def _clear_exit_streaks(symbol: str) -> None:
    for branch in ("rm1_4h1h_2m", "s8_4h1h_45m", "s8_4h6_5m"):
        _EXIT_STREAK_SINCE.pop((symbol, branch), None)


def evaluate_live_macd_strategies(
    *,
    symbol: str,
    enabled_strategies: List[Dict[str, Any]],
    c1m: List[Dict[str, Any]],
    c15: List[Dict[str, Any]],
    c1h: List[Dict[str, Any]],
    c4h: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c3d: List[Dict[str, Any]],
    c1w: Optional[List[Dict[str, Any]]] = None,
    live_close: Optional[float],
    rm1_gates_detail: Optional[Dict[str, Any]] = None,
    exit_watch_keys: Optional[set] = None,
    open_pos_peaks: Optional[Dict[Tuple[str, str], Tuple[float, float]]] = None,
    open_pos_by_strat: Optional[Dict[str, set]] = None,
    bypass_liquidity_depth_gates: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """تقييم متوازٍ فائق السرعة للاستراتيجيات الإضافية (TITAN-PRIME · AEGIS-TITAN · APEX-SNIPER)
    باستخدام الشموع الموجودة مسبقاً في الرام (صفر نداءات Binance إضافية!).

    يعيد قاموساً {strategy_key: {"buy_signal": bool, "sell_signal": bool, "candle_time": int, "price": float, "snapshot": dict}}.
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not enabled_strategies or not c1m or not c15 or not c1h or not c4h or not c1d:
        return results

    sym_u = str(symbol).upper().strip()
    active_for_sym = [
        st for st in enabled_strategies
        if st.get("engine") == "macd_matrix_v3"
        and (not st.get("symbol_whitelist") or sym_u in st["symbol_whitelist"])
    ]
    if not active_for_sym:
        return results

    last_1m_ts = int(c1m[-1].get("open_time") or 0)
    px = float(live_close) if (live_close and live_close > 0) else float(c1m[-1].get("close") or 0.0)
    if last_1m_ts <= 0 or px <= 0:
        return results

    # 1) استخراج مصفوفات الإغلاق (مرة واحدة فقط لكل الاستراتيجيات — مع حقن السعر الحي في الوعاء الصحيح!)
    cl_1m = _closes_from_candles(c1m, live_close=px, bucket_ms=60_000, now_ms=last_1m_ts)
    cl_5m = _resample_closes(c1m, 5 * 60_000)
    if len(cl_5m) > 0:
        cl_5m[-1] = px
    cl_15m = _closes_from_candles(c15, live_close=px, bucket_ms=900_000, now_ms=last_1m_ts)
    cl_1h = _closes_from_candles(c1h, live_close=px, bucket_ms=3_600_000, now_ms=last_1m_ts)
    cl_4h = _closes_from_candles(c4h, live_close=px, bucket_ms=14_400_000, now_ms=last_1m_ts)
    cl_1d = _closes_from_candles(c1d, live_close=px, bucket_ms=86_400_000, now_ms=last_1m_ts)
    cl_2d = _resample_closes(c1d, 2 * 86_400_000)
    if len(cl_2d) > 0:
        cl_2d[-1] = px
    cl_3d = _closes_from_candles(c3d, live_close=px, bucket_ms=3 * 86_400_000, now_ms=last_1m_ts) if c3d else _resample_closes(c1d, 3 * 86_400_000)
    # ✅ TITAN-1W-RING1: استخدام حلقة 1w الأصلية من بايننس (100 شمعة أسبوعية — مرساة الاثنين)
    # بدل التجميع القصير من c1d (26-28 أسبوعاً فقط الذي كان يُسقط 1w تحت 29 فيتجاوز الأسبوعي لكل السوق!)
    if c1w:
        cl_1w = _closes_from_candles(c1w, live_close=px, bucket_ms=7 * 86_400_000, now_ms=last_1m_ts)
    else:
        cl_1w = _resample_closes(c1d, 7 * 86_400_000)
        if len(cl_1w) > 0:
            cl_1w[-1] = px
    cl_2w = _resample_closes(c1d, 14 * 86_400_000)
    if len(cl_2w) > 0:
        cl_2w[-1] = px
    cl_1mo = _resample_closes(c1d, 30 * 86_400_000)
    if len(cl_1mo) > 0:
        cl_1mo[-1] = px

    # 2) حساب مصفوفة الماكدات المطلوبة (مرة واحدة في الذاكرة)
    m_1m_6 = _macd_tuple(cl_1m, 6, 13, 4)
    m_1m_12 = _macd_tuple(cl_1m, 12, 26, 4)
    m_5m_6 = _macd_tuple(cl_5m, 6, 13, 4)
    m_5m_12 = _macd_tuple(cl_5m, 12, 26, 4)
    m_15m_6 = _macd_tuple(cl_15m, 6, 13, 4)
    m_15m_12 = _macd_tuple(cl_15m, 12, 26, 4)
    m_1h_6 = _macd_tuple(cl_1h, 6, 13, 4)
    m_1h_12 = _macd_tuple(cl_1h, 12, 26, 4)
    m_4h_6 = _macd_tuple(cl_4h, 6, 13, 4)
    m_4h_12 = _macd_tuple(cl_4h, 12, 26, 4)
    m_1d_6 = _macd_tuple(cl_1d, 6, 13, 4)
    m_1d_12 = _macd_tuple(cl_1d, 12, 26, 4)
    m_2d_6 = _macd_tuple(cl_2d, 6, 13, 4)
    m_2d_12 = _macd_tuple(cl_2d, 12, 26, 4)
    m_3d_5 = _macd_tuple(cl_3d, 5, 11, 4)
    m_3d_6 = _macd_tuple(cl_3d, 6, 13, 4)
    m_3d_12 = _macd_tuple(cl_3d, 12, 26, 4)
    m_1w_6 = _macd_tuple(cl_1w, 6, 13, 4)
    m_1w_12 = _macd_tuple(cl_1w, 12, 26, 4)
    m_1w_18 = _macd_tuple(cl_1w, 18, 39, 4)
    m_2w_12 = _macd_tuple(cl_2w, 12, 26, 2)
    m_1mo_12 = _macd_tuple(cl_1mo, 12, 26, 2)

    def _pos(m: Tuple[np.ndarray, np.ndarray, np.ndarray]) -> bool:
        return bool(len(m[2]) > 0 and m[2][-1] > 0.0)

    # ✅ NEW-LISTING-GRACE2 (قرار المالك 2026-12-23): فريمات 1d / 2d / 3d / 1w تُتجاوز تلقائياً
    # عند عدم تكوّنها بسبب حداثة الإدراج بشرط تكوّن فريم 4h وما دونه (إثبات صحة الجلب لا فشل API).
    def _formed(cl: np.ndarray, slow: int, sig: int) -> bool:
        return bool(len(cl) >= (slow + sig - 1))

    _h4_formed = _formed(cl_4h, 26, 4)

    def _pos_htf(m: Tuple[np.ndarray, np.ndarray, np.ndarray], cl: np.ndarray, slow: int, sig: int) -> bool:
        if _formed(cl, slow, sig):
            return _pos(m)
        return _h4_formed

    def _sign_safe_lt(lhs: float, rhs: float) -> bool:
        return True if rhs <= 0.0 else (lhs < rhs)

    # 3) البوابات الهيكلية المشتركة: PPDD 4h (مستقل عن اختصار RM1!) + p25 + Pump Guard 15%/24h + V4/V4.1 PG
    gd = rm1_gates_detail or {}
    ppdd_g = gd.get("gate8_ppdd_4h") or {}
    ppdd_raw = ppdd_g.get("passed")
    if ppdd_raw is True or ppdd_raw is False:
        ppdd_ok = bool(ppdd_raw)
        ppdd_lvl = float(ppdd_g.get("level") or ppdd_g.get("ppdd_level") or 0.0)
    else:
        ppdd_ok, ppdd_lvl = _ppdd_4h_ok(c4h, live_close=px, c1h=c1h, c1m=c1m, break_bars=2)
    # ✅ TITAN-OMEGA_5A & TITAN-OMEGA-RSI3D & RM1-OMEGA V1/V2: بوابة PPDD 4h التزايدية الدقيقة تُحسب مرة واحدة لكل استراتيجيات OMEGA المفعّلة
    _has_omega4_active = any(
        st.get("entry_variant") in ("titan_omega4", "titan_omega_rsi3d", "rm1_omega", "rm1_omega_v2", "scalp_omega")
        and (bool(st.get("enabled_spot")) or bool(st.get("enabled_futures")))
        for st in active_for_sym
    )
    _has_omega_rsi3d_active = any(st.get("entry_variant") == "titan_omega_rsi3d" for st in active_for_sym)
    _o4_ppdd_info: Optional[Dict[str, Any]] = None
    if _has_omega4_active:
        from app.services.indicators.omega4_guards import exact_ppdd_4h_live
        _o4_ppdd_info = exact_ppdd_4h_live(c1h=c1h, c4h=c4h, c1m=c1m, live_close=px, break_bars=2)
    _rsi3d_tv_val: Optional[float] = None
    _rsi3d_gt50_ok: bool = False
    if _has_omega_rsi3d_active:
        from app.services.indicators.omega4_guards import compute_live_rsi3d_tv
        _rsi3d_tv_val = compute_live_rsi3d_tv(c1d=c1d, live_close=px, now_ms=last_1m_ts, period=14)
        _rsi3d_gt50_ok = bool(_rsi3d_tv_val is not None and _rsi3d_tv_val > 50.0)
    # ✅ V4.1 PPDD break_bars=2: التحقق أن الشمعة المغلقة السابقة أيضاً فوق مستوى PPDD إن توفر
    ppdd_bb2_ok = ppdd_ok and (
        ppdd_lvl <= 0.0 or len(c1m) < 2 or float(c1m[-2].get("close") or 0.0) > ppdd_lvl
    )
    pump_ok = _pump_guard_ok(c1h, live_close=px, max_pct=15.0)
    spike_guard_v4_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=4.0, cooldown_hours=12.0)
    spike_guard_v41_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=3.5, cooldown_hours=12.0)
    spike_guard_scalp_1h_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=3.5, cooldown_hours=1.0)
    spike_guard_pg5_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=10.0, cooldown_hours=1.0)
    p25_ok, p25_upper = _trf_p25_bullish(c1m, live_close=px)

    # 3أ) حساب ADX(14)/+DI/-DI و EMA(50/100) لحظياً على فريم الساعة (<0.05ms في الرام لـ RM1-p25 V2 A5 و RM1-B4 V2)
    adx_1h_val, pdi_1h_val, mdi_1h_val = 0.0, 0.0, 0.0
    ema50_1h_val, ema100_1h_val = 0.0, 0.0
    if c1h and len(c1h) >= 20:
        _h1 = np.array([float(b.get("high") or 0.0) for b in c1h], dtype=np.float64)
        _l1 = np.array([float(b.get("low") or 0.0) for b in c1h], dtype=np.float64)
        _c1 = np.array([float(b.get("close") or 0.0) for b in c1h], dtype=np.float64)
        if px > 0.0:
            _c1[-1] = px
            if px > _h1[-1]:
                _h1[-1] = px
            if px < _l1[-1]:
                _l1[-1] = px
        _n1 = len(_c1)
        _tr = np.zeros(_n1, dtype=np.float64)
        _pdm = np.zeros(_n1, dtype=np.float64)
        _mdm = np.zeros(_n1, dtype=np.float64)
        for _k in range(1, _n1):
            _tr[_k] = max(_h1[_k] - _l1[_k], abs(_h1[_k] - _c1[_k - 1]), abs(_l1[_k] - _c1[_k - 1]))
            _up = _h1[_k] - _h1[_k - 1]
            _dn = _l1[_k - 1] - _l1[_k]
            _pdm[_k] = _up if (_up > _dn and _up > 0.0) else 0.0
            _mdm[_k] = _dn if (_dn > _up and _dn > 0.0) else 0.0
        _per = 14
        _atr_w = float(np.sum(_tr[1:_per + 1]))
        _p_w = float(np.sum(_pdm[1:_per + 1]))
        _m_w = float(np.sum(_mdm[1:_per + 1]))
        _dx_list = []
        for _k in range(_per + 1, _n1):
            _atr_w = _atr_w - (_atr_w / _per) + _tr[_k]
            _p_w = _p_w - (_p_w / _per) + _pdm[_k]
            _m_w = _m_w - (_m_w / _per) + _mdm[_k]
            _pdi = (100.0 * _p_w / _atr_w) if _atr_w > 1e-12 else 0.0
            _mdi = (100.0 * _m_w / _atr_w) if _atr_w > 1e-12 else 0.0
            _dx = (100.0 * abs(_pdi - _mdi) / (_pdi + _mdi)) if (_pdi + _mdi) > 1e-12 else 0.0
            _dx_list.append(_dx)
        if _atr_w > 1e-12:
            pdi_1h_val = 100.0 * _p_w / _atr_w
            mdi_1h_val = 100.0 * _m_w / _atr_w
        if len(_dx_list) >= _per:
            _adx = float(np.mean(_dx_list[:_per]))
            for _dxv in _dx_list[_per:]:
                _adx = ((_adx * (_per - 1)) + _dxv) / _per
            adx_1h_val = _adx
        elif _dx_list:
            adx_1h_val = float(_dx_list[-1])
        # EMA 50 & EMA 100 على إغلاقات الساعة الحيّة
        for _span, _tgt in ((50, "e50"), (100, "e100")):
            _alpha = 2.0 / (_span + 1.0)
            _e = float(_c1[0])
            for _cv in _c1[1:]:
                _e = _alpha * float(_cv) + (1.0 - _alpha) * _e
            if _tgt == "e50":
                ema50_1h_val = _e
            else:
                ema100_1h_val = _e
    di_bull_1h_ok = (pdi_1h_val > mdi_1h_val)

    # 3ب) بوابات RM1-P25 الأساسية (يُضاف عليها لاحقاً دروع A5_UltraClean_V2 غير الماكدية + DI+>DI-)
    rm1_p25_base_ok = (
        p25_ok
        and ppdd_ok
        and _pos(m_4h_12)
        and _pos(m_1h_12)
        and _pos_htf(m_1d_12, cl_1d, 26, 4)
        and _pos_htf(m_3d_5, cl_3d, 11, 4)
        and di_bull_1h_ok
        and all(
            (gd.get(g) or {}).get("passed") is True
            for g in ("gate1_ll", "gate2_ema_price", "gate3_rsi_hold",
                      "gate4_macd_3d_1d", "gate5_macd_4h_1h",
                      "gate7_adx_4h", "trailing_reclaim")
        )
        and ((gd.get("gate9_pump_guard") or {}).get("passed", True) is True)
    )
    # 3ج) بوابات RM1-B4 V2 الموثّقة (بدون 3D MACD + EMA 50/100 + ADX 1h > 15 + DI+ > DI-)
    rm1_b4_base_ok = (
        p25_ok
        and ppdd_ok
        and _pos(m_4h_12)
        and _pos(m_1h_12)
        and _pos(m_1d_12)
        and di_bull_1h_ok
        and (adx_1h_val > 15.0)
        and (ema50_1h_val > 0.0 and px > ema50_1h_val and ema100_1h_val > 0.0 and px > ema100_1h_val)
        and ((gd.get("gate1_ll") or {}).get("passed") is True)
        and ((gd.get("trailing_reclaim") or {}).get("passed") is True)
    )

    # 4) شروط S1 الأساسية + التناغم (8/9 و 5/6) مع NEW-LISTING-GRACE2 لـ 1d/2d/3d/1w (والحد الأدنى 4h وما دونه)
    _d1_12_formed = _formed(cl_1d, 26, 4)
    _m3d5_ok = (
        (_pos(m_3d_5) and ((not _d1_12_formed) or float(m_3d_5[0][-1]) > float(m_1d_12[0][-1])))
        if _formed(cl_3d, 11, 4)
        else _h4_formed
    )
    core_s1_no3d6_ok = (
        _pos(m_1h_12)
        and _pos(m_4h_12)
        and _pos(m_4h_6) and float(m_4h_6[0][-1]) > 0.0
        and float(m_5m_6[1][-1]) > 0.0
        and _pos_htf(m_1d_12, cl_1d, 26, 4)
        and _m3d5_ok
        and _pos_htf(m_1w_12, cl_1w, 26, 4)
    )
    core_s1_ok = core_s1_no3d6_ok and _pos_htf(m_3d_6, cl_3d, 13, 4)
    _coh6_items = (
        (m_1h_6, True),
        (m_1d_6, _formed(cl_1d, 13, 4)),
        (m_2d_6, _formed(cl_2d, 13, 4)),
        (m_2d_12, _formed(cl_2d, 26, 4)),
        (m_3d_12, _formed(cl_3d, 26, 4)),
        (m_1w_6, _formed(cl_1w, 13, 4)),
    )
    _coh6_avail = sum(1 for _, f in _coh6_items if f or not _h4_formed)
    coherence_6m_votes = sum(1 for m, f in _coh6_items if (f or not _h4_formed) and _pos(m))
    _coh6_req = 5 if _coh6_avail >= 6 else min(_coh6_avail, max(1, int(round(_coh6_avail * 5 / 6))))
    coherence_votes = coherence_6m_votes + sum(
        1 for m in (m_1w_18, m_2w_12, m_1mo_12)
        if _pos(m)
    )
    s1_ok = core_s1_ok and (coherence_votes >= 8)
    s1_6m5_ok = core_s1_ok and (_coh6_avail > 0 and coherence_6m_votes >= _coh6_req)
    s1_6m5_no3d6_ok = core_s1_no3d6_ok and (_coh6_avail > 0 and coherence_6m_votes >= _coh6_req)

    # 5) سُلّم منع القمم F08 (Sign-Safe)
    f08_ok = (
        _sign_safe_lt(float(m_15m_6[2][-1]), float(m_5m_12[1][-1]))
        and _sign_safe_lt(float(m_15m_12[2][-1]), float(m_1h_12[1][-1]))
        and _sign_safe_lt(float(m_15m_12[2][-1]), float(m_4h_6[1][-1]))
    )

    # 6) بوابات الدخول 1m/5m + إضافات V4.1 (H5 + H2b)
    gate_1m_lt_1h = _sign_safe_lt(float(m_1m_12[1][-1]), float(m_1h_12[1][-1]))
    gate_1m5m_pos = _pos(m_1m_6) and _pos(m_5m_6)
    v41_h5_ok = _sign_safe_lt(float(m_5m_6[2][-1]), float(m_15m_12[1][-1]))
    v41_h2b_ok = (float(m_15m_6[0][-1]) > 0.0) and (float(m_15m_12[0][-1]) > 0.0)
    # ✅ V4.3 BEARISH-FVG-GATE1 (1D + 1h · d<=3.0% · age<=100 · <0.1ms في الرام · صفر طلبات شبكة!)
    from app.services.indicators.fvg_gate import check_live_bearish_fvg_ok
    fvg_ok, fvg_block_info = check_live_bearish_fvg_ok(
        live_price=px,
        candles_by_tf={"1d": c1d, "1h": c1h},
        now_ms=last_1m_ts,
        timeframes=("1d", "1h"),
        max_dist_pct=3.0,
        max_age_bars=100,
        max_boxes=10,
    )
    # ✅ V4.4 DAILY-SS-BB-GATE1 (1d Shooting Star + BB_upper(20, 2.0) · L2 · <0.05ms في الرام · صفر طلبات شبكة!)
    from app.services.indicators.candlestick_gate import check_live_daily_shooting_star_ok
    ss_1d_ok, ss_1d_block_info = check_live_daily_shooting_star_ok(
        c1d=c1d,
        now_ms=last_1m_ts,
        lookback_bars=2,
        bb_period=20,
        bb_std=2.0,
        atr_period=14,
    )
    # ✅ DAILY-SS-INVAL1 لـ TITAN-PRIME V4.6-6M (5/6): إغلاق شمعة دقيقة فوق أعلى 1d Shooting Star يُلغي الحظر!
    ss_1d_inval_ok, ss_1d_inval_block_info = check_live_daily_shooting_star_ok(
        c1d=c1d,
        now_ms=last_1m_ts,
        lookback_bars=2,
        bb_period=20,
        bb_std=2.0,
        atr_period=14,
        c1m=c1m,
        invalidate_above_high=True,
    )
    # ✅ DAILY-SS-BB L3 لـ RM1-p25 V2 (A5_UltraClean_V2) و RM1-B4 V2 (3 أيام مغلقة)
    ss_1d_l3_ok, ss_1d_l3_block_info = check_live_daily_shooting_star_ok(
        c1d=c1d,
        now_ms=last_1m_ts,
        lookback_bars=3,
        bb_period=20,
        bb_std=2.0,
        atr_period=14,
    )
    # ✅ V4.6 VOL-CLIMAX (1h≥7x L3 + 1d≥3x UW≥45% L1) + BTC-SHOCK-GATE1 + MIN-QV24H + ORDERBOOK-DEPTH-2PCT
    from app.services.indicators.v46_guards import (
        check_live_btc_shock_ok,
        check_live_orderbook_depth_2pct_ok,
        check_live_quote_vol_24h_ok,
        check_live_volume_climax_ok,
    )
    _any_vc_enabled = any(
        bool((st.get("risk_profile") or {}).get("volume_climax_gate_enabled", True))
        for st in active_for_sym
    )
    if _any_vc_enabled:
        vol_climax_ok, vol_climax_block_info = check_live_volume_climax_ok(
            c1h=c1h,
            c1d=c1d,
            now_ms=last_1m_ts,
            h1_rvol_min=7.0,
            h1_lookback=3,
            d1_rvol_min=3.0,
            d1_uw_min=0.45,
            d1_lookback=1,
        )
    else:
        vol_climax_ok, vol_climax_block_info = True, None
    btc_shock_ok, btc_shock_block_info = check_live_btc_shock_ok(
        btc_c15=None,
        now_ms=last_1m_ts,
        window_hours=12,
        drop_pct=-2.5,
        cooldown_hours=8,
    )

    # 7) شروط الخروج (S8 للأبطال: 45د سلبية 4h+1h أو 5د سلبية 4h_6<0+1h_6 · ولـ RM1-P25 V2 & B4: 45د 4h+1h + PDD 15m!)
    s8_exit_fired = False
    rm1_45m_exit_fired = False
    need_any_exit = bool(exit_watch_keys)
    if need_any_exit:
        now_mono = time.monotonic()
        both_12_neg = (not _pos(m_4h_12)) and (not _pos(m_1h_12))
        s8_branch_a = _check_exit_streak(sym_u, "s8_4h1h_45m", both_12_neg, 45.0 * 60.0, now_mono)
        rm1_45m_exit_fired = s8_branch_a
        fast_4h_neg = (float(m_4h_6[0][-1]) < 0.0) and (not _pos(m_1h_6))
        s8_branch_b = _check_exit_streak(sym_u, "s8_4h6_5m", fast_4h_neg, 5.0 * 60.0, now_mono)
        s8_exit_fired = bool(s8_branch_a or s8_branch_b)
    else:
        _clear_exit_streaks(sym_u)

    def _check_pdd_15m_live(sk_key: str, st_cfg: Dict[str, Any]) -> bool:
        if not (exit_watch_keys and (sk_key in exit_watch_keys) and open_pos_peaks):
            return False
        _pk_info = open_pos_peaks.get((sym_u, sk_key))
        if not _pk_info:
            return False
        _ep, _hp = float(_pk_info[0] or 0.0), float(_pk_info[1] or 0.0)
        _peak = max(_hp, px)
        if _ep <= 0.0 or _peak <= 0.0:
            return False
        _rp_st = st_cfg.get("risk_profile") or {}
        _mfe_min = float(_rp_st.get("pdd_macd_mfe_min_pct") or 25.0)
        _dd_min = float(_rp_st.get("pdd_macd_dd_pct") or 4.5)
        _mfe_pct = (_peak - _ep) / _ep * 100.0
        _dd_pct = (_peak - px) / _peak * 100.0
        return bool(_mfe_pct >= _mfe_min and _dd_pct >= _dd_min and (not _pos(m_15m_12)))

    for st in active_for_sym:
        sk = st["strategy_key"]
        variant = st.get("entry_variant", "titan_prime")
        _st_entry_enabled = bool(st.get("enabled_spot")) or bool(st.get("enabled_futures"))
        _vc_on_st = bool((st.get("risk_profile") or {}).get("volume_climax_gate_enabled", True))
        _vc_ok_st = vol_climax_ok if _vc_on_st else True
        _o4_detail: Optional[Dict[str, Any]] = None
        if not _st_entry_enabled:
            # ✅ استراتيجية موقوفة/مؤرشفة لديها مراكز مفتوحة: مراقبة الخروج فقط (SELL) ومنع أي دخول جديد (BUY=False) دون لمس حالة الأقفال!
            buy_ok = False
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            if variant in ("rm1_p25", "rm1_omega", "rm1_omega_v2", "rm1_b4"):
                sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (rm1_45m_exit_fired or pdd_exit_fired))
            elif variant in ("titan_omega4", "titan_omega_rsi3d", "titan_prime", "titan_prime_6m5"):
                sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (s8_exit_fired or pdd_exit_fired))
            else:
                sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)
        elif variant == "rm1_p25":
            # ✅ RM1-P25 V2 (A5_UltraClean_V2): قمع RM1-p25 + DI+>DI- + دروع V4.6 (Vol Climax 1h+1d + BTC Shock) + خروج 45د + PDD 15m
            buy_ok = bool(
                rm1_p25_base_ok and fvg_ok and ss_1d_l3_ok
                and _vc_ok_st and btc_shock_ok and spike_guard_pg5_ok
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (rm1_45m_exit_fired or pdd_exit_fired))
        elif variant == "rm1_omega":
            # ✅ RM1-OMEGA (ARM5_HYB12H_O4_NONBTC · +1,172.07% · PF 2.048 · Calmar 5.12):
            # نفس نواة RM1-p25 V2 + دروع A1 (ADX1h مغلق <34 & ru6h>12% + CD 12h) + S1 (b1_vr<1.05 & r3d>55 + BAR_B 6h + CD 12h)
            # + S2 (rvol1h<1.30 & atr1h>2.80% بلا CD) + O4_NONBTC (بلا BTC_BLEED) وتبريد SIG_CD 12س مستقل تماماً + E2 (14→6 / 18→10)!
            from app.services.indicators.omega4_guards import evaluate_live_omega4_entry
            _base_rm1_o_ok = bool(
                rm1_p25_base_ok and fvg_ok and ss_1d_l3_ok
                and _vc_ok_st and btc_shock_ok and spike_guard_pg5_ok
            )
            _is_flat_rm1_o = bool(sym_u not in ((open_pos_by_strat or {}).get(sk) or set()))
            _cd_h_rm1_o = float((st.get("risk_profile") or {}).get("omega4_sig_cd_hours", 12.0) or 12.0)
            buy_ok, _o4_detail = evaluate_live_omega4_entry(
                symbol=sym_u,
                base_titan_ok=_base_rm1_o_ok,
                is_flat=_is_flat_rm1_o,
                now_ms=last_1m_ts,
                c1m=c1m,
                c1h=c1h,
                c4h=c4h,
                c1d=c1d,
                c3d=c3d,
                live_close=px,
                p25_upper=p25_upper,
                ppdd_info=_o4_ppdd_info,
                cd_hours=_cd_h_rm1_o,
                strategy_key=sk,
                btc_bleed_enabled=False,
                rm1_a1_enabled=True,
                rm1_s2_enabled=True,
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (rm1_45m_exit_fired or pdd_exit_fired))
        elif variant == "rm1_omega_v2":
            # ✅ RM1-OMEGA V2 (ARM1_H6_RT3_CHAMP · +1,496.01% · WR 59.50% · PF 2.694 · Calmar 11.64):
            # نواة RM1-p25 V2 + وضع إنقاذ الصواريخ RESCUE (إلغاء A1_R2 و A1_R3 وتقييد H_A3 بـ age_ppdd>0 + الإبقاء على RM1_A1/S1/S2/A5)
            # + 5 دروع جولة ثانية سببية (A1_S05/A1_S14/A2_C6/A4_R2 + CD 12س، و A2_V5 خام 0h CD) + E2 ثلاثي + E1 18h + CSL_BTC05_50 + Post-Exit CD 12h!
            from app.services.indicators.omega4_guards import evaluate_live_omega4_entry
            _base_rm1_v2_ok = bool(
                rm1_p25_base_ok and fvg_ok and ss_1d_l3_ok
                and _vc_ok_st and btc_shock_ok and spike_guard_pg5_ok
            )
            _is_flat_rm1_v2 = bool(sym_u not in ((open_pos_by_strat or {}).get(sk) or set()))
            _cd_h_rm1_v2 = float((st.get("risk_profile") or {}).get("omega4_sig_cd_hours", 12.0) or 12.0)
            buy_ok, _o4_detail = evaluate_live_omega4_entry(
                symbol=sym_u,
                base_titan_ok=_base_rm1_v2_ok,
                is_flat=_is_flat_rm1_v2,
                now_ms=last_1m_ts,
                c1m=c1m,
                c1h=c1h,
                c4h=c4h,
                c1d=c1d,
                c3d=c3d,
                live_close=px,
                p25_upper=p25_upper,
                ppdd_info=_o4_ppdd_info,
                cd_hours=_cd_h_rm1_v2,
                strategy_key=sk,
                btc_bleed_enabled=False,
                a1_r2_enabled=False,
                a1_r3_enabled=False,
                a3_rescue_gt0_enabled=True,
                rm1_a1_enabled=True,
                rm1_s2_enabled=True,
                r2_enabled=True,
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (rm1_45m_exit_fired or pdd_exit_fired))
        elif variant == "rm1_b4":
            # ✅ RM1-B4 V2 (B4_No3D_EMA2_ADX15_Exit45m · موثّقة): 1D+4h+1h (بدون 3D) + EMA50/100 + ADX>15 + DI+>DI- + PG 4%/12h + دروع V4.6 (Vol Climax 1h+1d + BTC Shock)
            buy_ok = bool(
                rm1_b4_base_ok and fvg_ok and ss_1d_l3_ok
                and _vc_ok_st and btc_shock_ok and spike_guard_v4_ok
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (rm1_45m_exit_fired or pdd_exit_fired))
        elif variant in ("titan_omega4", "titan_omega_rsi3d"):
            # ✅ TITAN-OMEGA_5A (Arm 1: MACD 3D 6/13/4) & 🔥 TITAN-OMEGA-RSI3D (Arm 2: RSI(14) 3D > 50 فقط):
            # تطابق 100% مع إثبات الـ 65 عملة (+2,094.19% لـ OMEGA_5A · +3,741.48% لوضع DUAL المتوازي · تبريد SIG_CD 12س مستقل تماماً لكل استراتيجية!)
            from app.services.indicators.omega4_guards import evaluate_live_omega4_entry
            _tr_titan_ok = ((gd.get("trailing_reclaim") or {}).get("passed", True) is True)
            _o4_ppdd_ok = bool((_o4_ppdd_info or {}).get("passed", False))
            _arm_s1_ok = (s1_6m5_no3d6_ok and _rsi3d_gt50_ok) if variant == "titan_omega_rsi3d" else s1_6m5_ok
            _base_o4_ok = bool(
                _o4_ppdd_ok and spike_guard_v41_ok and p25_ok
                and _arm_s1_ok and f08_ok and gate_1m_lt_1h and gate_1m5m_pos
                and v41_h5_ok and v41_h2b_ok and fvg_ok and ss_1d_ok
                and _vc_ok_st and btc_shock_ok and _tr_titan_ok
            )
            _is_flat_o4 = bool(sym_u not in ((open_pos_by_strat or {}).get(sk) or set()))
            _cd_h_o4 = float((st.get("risk_profile") or {}).get("omega4_sig_cd_hours", 12.0) or 12.0)
            buy_ok, _o4_detail = evaluate_live_omega4_entry(
                symbol=sym_u,
                base_titan_ok=_base_o4_ok,
                is_flat=_is_flat_o4,
                now_ms=last_1m_ts,
                c1m=c1m,
                c1h=c1h,
                c4h=c4h,
                c1d=c1d,
                c3d=c3d,
                live_close=px,
                p25_upper=p25_upper,
                ppdd_info=_o4_ppdd_info,
                cd_hours=_cd_h_o4,
                strategy_key=sk,
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (s8_exit_fired or pdd_exit_fired))
        elif variant == "scalp_omega":
            # ✅ SCALP-OMEGA 3/4 (ARM2: TP+3%/SL-4%) & 🚀 SCALP-OMEGA 5/4 (ARM3: TP+5%/SL-4%):
            # تطابق 100% مع إثبات الـ 65/65 عملة الحقيقي (نواة TITAN-SCALP + 4 دروع ماكرو وسيولة Wilder + FAST_SL_60M_CD4H + تبريد SIG_CD 2س مستقل!)
            from app.services.indicators.omega4_guards import evaluate_live_omega4_entry
            _tr_titan_ok = ((gd.get("trailing_reclaim") or {}).get("passed", True) is True)
            _o4_ppdd_ok = bool((_o4_ppdd_info or {}).get("passed", False))
            _base_scalp_ok = bool(
                _o4_ppdd_ok and spike_guard_scalp_1h_ok and p25_ok
                and s1_6m5_ok and f08_ok and gate_1m_lt_1h and gate_1m5m_pos
                and v41_h5_ok and v41_h2b_ok and fvg_ok and ss_1d_ok
                and _vc_ok_st and btc_shock_ok and _tr_titan_ok
            )
            _is_flat_sc = bool(sym_u not in ((open_pos_by_strat or {}).get(sk) or set()))
            _cd_h_sc = float((st.get("risk_profile") or {}).get("omega4_sig_cd_hours", 2.0) or 2.0)
            _fsl_on_sc = bool((st.get("risk_profile") or {}).get("fast_sl_cd_enabled", True))
            buy_ok, _o4_detail = evaluate_live_omega4_entry(
                symbol=sym_u,
                base_titan_ok=_base_scalp_ok,
                is_flat=_is_flat_sc,
                now_ms=last_1m_ts,
                c1m=c1m,
                c1h=c1h,
                c4h=c4h,
                c1d=c1d,
                c3d=c3d,
                live_close=px,
                p25_upper=p25_upper,
                ppdd_info=_o4_ppdd_info,
                cd_hours=_cd_h_sc,
                strategy_key=sk,
                scalp_sniper_enabled=True,
                fast_sl_cd_enabled=_fsl_on_sc,
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (s8_exit_fired or pdd_exit_fired))
        elif variant in ("titan_prime", "titan_prime_6m5"):
            # ✅ TITAN-PRIME V4.6 (مؤرشفة 8/9) أو TITAN-PRIME V4.6-6M (5/6 · PG 3.5%/12h) أو TITAN-SCALP 3/4 (PG 3.5%/1h):
            # ✅ TRAIL-RECLAIM-ZZ15M-CANCEL1: توحيد كامل مع الباك-تست (بوابة التريلينق تُبطَل فوراً بأول زقزاق 15m جديد)
            _s1_use = s1_6m5_ok if variant == "titan_prime_6m5" else s1_ok
            _ss_use = ss_1d_inval_ok if variant == "titan_prime_6m5" else ss_1d_ok
            _pg_use = spike_guard_scalp_1h_ok if sk == "titan_scalp_34_v1" else spike_guard_v41_ok
            _tr_titan_ok = ((gd.get("trailing_reclaim") or {}).get("passed", True) is True)
            buy_ok = bool(
                ppdd_bb2_ok and _pg_use and p25_ok
                and _s1_use and f08_ok and gate_1m_lt_1h and gate_1m5m_pos
                and v41_h5_ok and v41_h2b_ok and fvg_ok and _ss_use
                and _vc_ok_st and btc_shock_ok and _tr_titan_ok
            )
            pdd_exit_fired = _check_pdd_15m_live(sk, st)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and (s8_exit_fired or pdd_exit_fired))
        elif variant == "aegis_titan":
            buy_ok = bool(ppdd_ok and spike_guard_v4_ok and p25_ok and s1_ok and f08_ok and gate_1m_lt_1h and gate_1m5m_pos)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)
        else:  # apex_sniper
            buy_ok = bool(ppdd_ok and spike_guard_v4_ok and p25_ok and s1_ok and f08_ok and gate_1m_lt_1h)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)

        # ✅ DEPTH-LIQ-CTRL1: فحص موحّد لشرط السيولة (24h) وعمق دفتر الأوامر (±2%) على الدخول فقط (BUY)
        # يُنفّذ فقط بعد اجتياز كل الشروط الفنية (صفر طلبات شبكة مهدرة) ويُتجاوز فورياً عند تفعيل Bypass العام!
        if buy_ok and not bypass_liquidity_depth_gates:
            _rp_st = st.get("risk_profile") or {}
            _qv_on = bool(st.get("quote_vol_gate_enabled", _rp_st.get("quote_vol_gate_enabled", False)))
            _min_qv = float(st.get("min_quote_vol_24h_usd") or _rp_st.get("min_quote_vol_24h_usd") or 0.0)
            if _qv_on and _min_qv > 0.0:
                _qv_ok, _ = check_live_quote_vol_24h_ok(sym_u, min_quote_vol_24h_usd=_min_qv)
                if not _qv_ok:
                    buy_ok = False
            if buy_ok:
                _dp_on = bool(st.get("orderbook_depth_gate_enabled", _rp_st.get("orderbook_depth_gate_enabled", False)))
                _min_dp = float(st.get("min_orderbook_depth_2pct_usd") or _rp_st.get("min_orderbook_depth_2pct_usd") or 0.0)
                if _dp_on and _min_dp > 0.0:
                    _dp_ok, _ = check_live_orderbook_depth_2pct_ok(
                        sym_u, min_depth_2pct_usd=_min_dp, fail_closed=True
                    )
                    if not _dp_ok:
                        buy_ok = False

        results[sk] = {
            "strategy_key": sk,
            "radar_label": st["radar_label"],
            "buy_signal": buy_ok,
            "sell_signal": sell_ok,
            "buy_candle_time": last_1m_ts,
            "sell_candle_time": last_1m_ts,
            "price": px,
            "signal_snapshot": {
                "price": px,
                "candle_time": last_1m_ts,
                "strategy_key": sk,
                "strategy_name": st["display_name"],
                "coherence_votes": coherence_6m_votes if variant in ("titan_prime_6m5", "titan_omega4", "titan_omega_rsi3d", "scalp_omega") else coherence_votes,
                "coherence_max": 6 if variant in ("titan_prime_6m5", "titan_omega4", "titan_omega_rsi3d", "scalp_omega") else 9,
                "ppdd_ok": (
                    bool((_o4_ppdd_info or {}).get("passed", False))
                    if variant in ("titan_omega4", "titan_omega_rsi3d", "scalp_omega")
                    else (ppdd_bb2_ok if variant in ("titan_prime", "titan_prime_6m5") else ppdd_ok)
                ),
                "p25_ok": p25_ok,
                "p25_upper": p25_upper,
                "spike_guard_v4_ok": (
                    spike_guard_scalp_1h_ok
                    if variant == "scalp_omega"
                    else (spike_guard_v41_ok if variant in ("titan_prime", "titan_prime_6m5", "titan_omega4", "titan_omega_rsi3d") else spike_guard_v4_ok)
                ),
                "rsi_3d_tv": round(_rsi3d_tv_val, 4) if _rsi3d_tv_val is not None else None,
                "rsi_3d_gt50_ok": _rsi3d_gt50_ok if variant == "titan_omega_rsi3d" else None,
                "f08_ok": f08_ok,
                "gate_1m_lt_1h": gate_1m_lt_1h,
                "gate_1m5m_pos": gate_1m5m_pos,
                "v41_h5_ok": v41_h5_ok,
                "v41_h2b_ok": v41_h2b_ok,
                "fvg_ok": fvg_ok,
                "fvg_block": fvg_block_info,
                "ss_1d_ok": ss_1d_inval_ok if variant == "titan_prime_6m5" else ss_1d_ok,
                "ss_1d_block": ss_1d_inval_block_info if variant == "titan_prime_6m5" else ss_1d_block_info,
                "vol_climax_ok": vol_climax_ok,
                "vol_climax_block": vol_climax_block_info,
                "btc_shock_ok": btc_shock_ok,
                "btc_shock_block": btc_shock_block_info,
                "omega4": _o4_detail,
            },
        }
    return results
