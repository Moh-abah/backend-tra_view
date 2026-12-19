# app/liquidity_auto/schemas.py
"""✅ LIQ-FUTURES-24-7-MASTER — نماذج Pydantic مستقلة 100% (عقد الطلبات).

كل نماذج هذه الوحدة معزولة تماماً عن أي schemas قائمة في المشروع —
لا استيراد من app/schemas/* ولا تعديل عليه (قاعدة العزل الصارم).

عقود الحقول مطابقة حرفياً للبابين الرابع والسادس من الوثيقة المرجعية،
مع تحقق صارم من المدى (ge/le) قبل أي كتابة في القاعدة.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# الحسابات (الباب الرابع §1 + الباب الخامس: accounts)
# ---------------------------------------------------------------------------
class AccountCreateRequest(BaseModel):
    """إضافة حساب Binance Futures جديد — السر يُشفَّر فوراً ولا يُعاد أبداً."""

    name: str = Field(..., min_length=1, max_length=120,
                      description='اسم الحساب مثل "Binance Futures Testnet — رئيسي"')
    api_key: str = Field(..., min_length=8, max_length=256, description="Binance API Key")
    api_secret: str = Field(..., min_length=8, max_length=256, description="Binance API Secret")
    is_testnet: bool = Field(True, description="Testnet (تجريبي) — افتراضي ومؤمّن")
    enabled: bool = Field(False, description="تفعيل الحساب للتنفيذ (فعّله بعد اختبار الاتصال)")
    margin_usd_per_trade: float = Field(1.0, ge=0.1, le=1000.0,
                                        description="حجم الهامش لكل صفقة ($1 افتراضياً)")
    max_slippage_pct: float = Field(2.0, gt=0.0, le=10.0,
                                    description="حارس الانزلاق ±2% افتراضياً")
    max_open_positions: int = Field(15, ge=1, le=200)
    auto_bump_min_notional: bool = Field(True)
    leverage_mode: str = Field("MAX", description="MAX (أقصى رافعة متاحة) أو custom")
    custom_leverage: Optional[int] = Field(None, ge=1, le=250,
                                           description="رافعة مخصصة عند leverage_mode=custom")
    max_notional_per_trade_usd: float = Field(0.0, ge=0.0, le=100000.0,
                                              description="سقف Notional اختياري (0 = بلا سقف)")

    @field_validator("leverage_mode")
    @classmethod
    def _mode_ok(cls, v: str) -> str:
        v = (v or "MAX").strip().upper()
        if v not in ("MAX", "CUSTOM"):
            raise ValueError("leverage_mode يجب أن يكون MAX أو CUSTOM")
        return v


class AccountUpdateRequest(BaseModel):
    """تعديل إعدادات الحساب — كل الحقول اختيارية (تحديث جزئي)."""

    name: Optional[str] = Field(None, min_length=1, max_length=120)
    enabled: Optional[bool] = None
    is_testnet: Optional[bool] = None
    api_key: Optional[str] = Field(None, min_length=8, max_length=256,
                                   description="تدوير المفتاح — يستبدل المشفر القديم")
    api_secret: Optional[str] = Field(None, min_length=8, max_length=256)
    margin_usd_per_trade: Optional[float] = Field(None, ge=0.1, le=1000.0)
    max_slippage_pct: Optional[float] = Field(None, gt=0.0, le=10.0)
    max_open_positions: Optional[int] = Field(None, ge=1, le=200)
    auto_bump_min_notional: Optional[bool] = None
    leverage_mode: Optional[str] = None
    custom_leverage: Optional[int] = Field(None, ge=1, le=250)
    max_notional_per_trade_usd: Optional[float] = Field(None, ge=0.0, le=100000.0)

    @field_validator("leverage_mode")
    @classmethod
    def _mode_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip().upper()
        if v not in ("MAX", "CUSTOM"):
            raise ValueError("leverage_mode يجب أن يكون MAX أو CUSTOM")
        return v


# ---------------------------------------------------------------------------
# ✅ MANUAL-EXEC-V5.2 — التنفيذ اليدوي لأقرب إشارة G-S1 (طلب المالك)
# ---------------------------------------------------------------------------
class ManualExecuteRequest(BaseModel):
    """تنفيذ يدوي فوري لأقرب إشارة G-S1 على البورصة مع TP/SL.

    مصدر الإشارة: نفس أحداث الغربال الحية من ماسح السيولة القائم
    (نقطة /radar/liquidity/live — قراءة فقط). التنفيذ يمر بنفس منفّذ
    الخطوات الثماني (MARKET + TAKE_PROFIT_MARKET + STOP_MARKET)
    وفضاء dedup مستقل (manual_*) — يجوز يدوياً إعادة محاولة إشارة
    قُفزت تلقائياً (مثل skipped_slippage) دون كسر منع التكرار الآلي.
    """

    side: str = Field("short",
                      description="short | long — اتجاه الصفقة اليدوية")
    symbol: Optional[str] = Field(
        None, min_length=2, max_length=30,
        description="رمز بعينه (أحدث حدث له) — بدونه: أقرب حدث مؤهل للاتجاه",
    )
    tp_pct: Optional[float] = Field(
        None, gt=0.0, le=200.0,
        description="تجاوز جني الربح % — بدونه من إعدادات المحرك",
    )
    tp_roe_pct: Optional[float] = Field(
        None, ge=0.0, le=1000.0,
        description="✅ TP-ROE1: تجاوز هدف الربح على الهامش % لهذه الصفقة فقط "
                    "(السعر = الهدف ÷ الرافعة) — 0/بدونه: من إعدادات المحرك",
    )
    sl_pct: Optional[float] = Field(
        None, gt=0.0, le=100.0,
        description="تجاوز وقف الخسارة % — بدونه من إعدادات المحرك",
    )
    respect_sieve: bool = Field(
        True,
        description="true: أول حدث يجتاز غربال الاتجاه · false: أحدث حدث كما هو",
    )
    ignore_slippage: bool = Field(
        False,
        description="تجاوز حارس الانزلاق (قرار يدوي صريح — يعطل الحارس لهذه الصفقة فقط)",
    )

    @field_validator("side")
    @classmethod
    def _side_ok(cls, v: str) -> str:
        v = (v or "short").strip().lower()
        if v not in ("short", "long"):
            raise ValueError("side يجب أن يكون short أو long")
        return v


class Rm1PartialTpLevel(BaseModel):
    """✅ RM1-FUTURES-V1: مستوى جني أرباح جزئي واحد (مطابق لـ Spot EXEC)."""

    profit_pct: float = Field(..., gt=0.0, le=500.0, description="نسبة الربح السعري %")
    close_pct: float = Field(..., gt=0.0, le=100.0, description="نسبة الكمية الأولية المبيعة %")


# ---------------------------------------------------------------------------
# الإعدادات (الباب الرابع §2 + الباب الخامس: config)
# ---------------------------------------------------------------------------
class ConfigUpdateRequest(BaseModel):
    """تحديث إعدادات المحركات الثلاثة — مطابق 100% لإعدادات الواجهة."""

    account_id: Optional[int] = Field(None, ge=1)
    sim_side_mode: Optional[str] = None

    # الغربال LONG
    long_enabled: Optional[bool] = None
    long_auto_execute: Optional[bool] = None
    long_tp_pct: Optional[float] = Field(None, gt=0.0, le=200.0)
    long_sl_pct: Optional[float] = Field(None, gt=0.0, le=100.0)
    long_tp_roe_pct: Optional[float] = Field(
        None, ge=0.0, le=1000.0,
        description="✅ TP-ROE1: جني لونق عند ربح هامشي ROE% "
                    "(حركة السعر = القيمة ÷ رافعة الرمز) — 0 = تعطيل "
                    "(سعري من long_tp_pct كما كان)",
    )
    long_timeframe: Optional[str] = None
    long_signal_type: Optional[str] = None
    long_min_vol_ratio: Optional[float] = Field(None, ge=0.0, le=10000.0)
    long_max_vol_ratio: Optional[float] = Field(None, ge=0.0, le=10000.0)
    long_min_candle_usd_vol: Optional[float] = Field(None, ge=0.0)
    long_min_launch_ext_pct: Optional[float] = Field(None, ge=0.0, le=1000.0)
    long_max_launch_ext_pct: Optional[float] = Field(None, ge=0.0, le=1000.0)
    long_gate_filter: Optional[str] = None
    long_hide_stables: Optional[bool] = None
    long_hide_stocks: Optional[bool] = None

    # الشورت SHORT
    short_enabled: Optional[bool] = None
    short_auto_execute: Optional[bool] = None
    short_tp_pct: Optional[float] = Field(None, gt=0.0, le=200.0)
    short_sl_pct: Optional[float] = Field(None, gt=0.0, le=100.0)
    short_tp_roe_pct: Optional[float] = Field(
        None, ge=0.0, le=1000.0,
        description="✅ TP-ROE1: جني شورت عند ربح هامشي ROE% — 0 = تعطيل",
    )
    short_min_vol_ratio: Optional[float] = Field(None, ge=0.0, le=10000.0)
    short_min_launch_ext_pct: Optional[float] = Field(None, ge=0.0, le=1000.0)
    short_require_no_struct: Optional[bool] = None

    # اختبار الفيبو
    retest_enabled: Optional[bool] = None
    retest_auto_execute: Optional[bool] = None
    retest_timeframe: Optional[str] = None
    retest_timeframes: Optional[List[str]] = None
    retest_scan_interval_min: Optional[int] = Field(None, ge=5, le=120)
    retest_entry_mode: Optional[str] = None
    retest_golden_only: Optional[bool] = None
    retest_tp_pct: Optional[float] = Field(None, gt=0.0, le=200.0)
    retest_sl_pct: Optional[float] = Field(None, gt=0.0, le=100.0)
    retest_tp_roe_pct: Optional[float] = Field(
        None, ge=0.0, le=1000.0,
        description="✅ TP-ROE1: جني فيبو عند ربح هامشي ROE% — 0 = تعطيل",
    )

    # ✅ QUIET-POLL-V5.1 — فاصل نداءات المطابقة على بايننس (ثانية)
    reconcile_interval_sec: Optional[int] = Field(None, ge=5, le=300)

    # ✅ RM1-FUTURES-V1 — مصدر التنفيذ الرابع (RADAR-RM1-2545 + جني جزئي + تريلينق)
    rm1_2545_enabled: Optional[bool] = None
    rm1_partial_tp_levels: Optional[List[Rm1PartialTpLevel]] = None
    rm1_trailing_stop_pct: Optional[float] = Field(None, ge=0.5, le=50.0)

    @field_validator("rm1_partial_tp_levels")
    @classmethod
    def _rm1_levels_ok(cls, v: Optional[List[Rm1PartialTpLevel]]) -> Optional[List[Rm1PartialTpLevel]]:
        if v is None:
            return v
        total_close = sum(float(x.close_pct) for x in v)
        if total_close > 100.0 + 1e-6:
            raise ValueError(f"مجموع نسب الإغلاق الجزئي ({total_close:.2f}%) يتجاوز 100%")
        return sorted(v, key=lambda x: float(x.profit_pct))

    # قوالب الغربال الجاهزة (نفس قوالب الواجهة الحالية — الباب 2.1)
    preset: Optional[str] = Field(
        None,
        description="قالب جاهز: sieve_15_7 (🏆 افتراضي) · sieve_20_10 (🎯) · sieve_10_5 (⚡)",
    )

    @field_validator("sim_side_mode")
    @classmethod
    def _side_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip().lower()
        if v not in ("long", "short", "both"):
            raise ValueError("sim_side_mode يجب أن يكون long أو short أو both")
        return v

    @field_validator("long_timeframe")
    @classmethod
    def _ltf_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v not in ("5m", "15m", "1h", "all"):
            raise ValueError("long_timeframe المتوقع 5m · 15m · 1h · all")
        return v

    @field_validator("long_signal_type")
    @classmethod
    def _lst_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v not in ("S1", "S2", "S3", "all"):
            raise ValueError("long_signal_type المتوقع S1 · S2 · S3 · all")
        return v

    @field_validator("long_gate_filter")
    @classmethod
    def _gate_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v not in ("all", "struct", "trend", "struct_trend"):
            raise ValueError("long_gate_filter المتوقع all · struct · trend · struct_trend")
        return v

    @field_validator("retest_timeframe")
    @classmethod
    def _rtf_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v not in ("15m", "30m", "1h"):
            raise ValueError("retest_timeframe المتوقع 15m · 30m · 1h")
        return v

    @field_validator("retest_timeframes")
    @classmethod
    def _rtfs_ok(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        cleaned = sorted({str(x).strip() for x in v if str(x).strip() in ("15m", "30m", "1h")})
        if not cleaned:
            raise ValueError("retest_timeframes قائمة غير فارغة من 15m · 30m · 1h مطلوبة")
        return cleaned

    @field_validator("retest_entry_mode")
    @classmethod
    def _rem_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v != "confirmed":
            raise ValueError("retest_entry_mode المدعوم حالياً: confirmed (دخول مؤكد)")
        return v

    @field_validator("preset")
    @classmethod
    def _preset_ok(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if v not in ("sieve_15_7", "sieve_20_10", "sieve_10_5"):
            raise ValueError("preset المتوقع sieve_15_7 · sieve_20_10 · sieve_10_5")
        return v


#: القوالب الجاهزة حرفياً من الوثيقة (الباب 2.1 §2) — تطبَّق على حقول long_*
SIEVE_PRESETS: dict = {
    "sieve_15_7": {  # 🏆 الافتراضي
        "long_tp_pct": 15.0, "long_sl_pct": 7.0,
        "long_min_vol_ratio": 1.5, "long_max_vol_ratio": 2.5,
        "long_min_candle_usd_vol": 500000.0,
        "long_min_launch_ext_pct": 4.0, "long_max_launch_ext_pct": 65.0,
        "long_gate_filter": "all",
    },
    "sieve_20_10": {  # 🎯
        "long_tp_pct": 20.0, "long_sl_pct": 10.0,
        "long_min_vol_ratio": 1.3, "long_max_vol_ratio": 6.5,
        "long_min_candle_usd_vol": 500000.0,
        "long_min_launch_ext_pct": 2.0, "long_max_launch_ext_pct": 35.0,
        "long_gate_filter": "all",
    },
    "sieve_10_5": {  # ⚡
        "long_tp_pct": 10.0, "long_sl_pct": 5.0,
        "long_min_vol_ratio": 1.5, "long_max_vol_ratio": 2.5,
        "long_min_candle_usd_vol": 500000.0,
        "long_min_launch_ext_pct": 4.0, "long_max_launch_ext_pct": 65.0,
        "long_gate_filter": "trend",
    },
}


__all__ = [
    "AccountCreateRequest",
    "AccountUpdateRequest",
    "ConfigUpdateRequest",
    "SIEVE_PRESETS",
]
