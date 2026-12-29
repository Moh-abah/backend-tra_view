# trading_backend\app\backtest\schemas.py
from typing import Dict, List, Any, Optional, Union, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime, date, timedelta, timezone
from enum import Enum
import re

import pandas as pd
import numpy as np

# ---------------------------------------------------------------------------
# ✅ الجولة 14.0 — مناطق التوقيت ثابتة الإزاحة المدعومة لمحاذاة الشموع.
#
# الخلفية: Binance يعيد الشموع بطوابع UTC بطبيعته ولا يمكن تغيير ذلك من
# المصدر؛ «التوقيت» يعمل عندنا على مستوى حدود الشموع (نزحزح شبكة النوافذ
# بالإزاحة المطلوبة). القاعدة الرياضية: الفريمات التي تقسم الإزاحة بالتساوي
# (1m/3m/5m/15m/30m/1h مقابل +3h) حدودها لا تتغير إطلاقاً، والفريمات الأكبر
# (2h/4h/6h/8h/12h/1d/1M) تتزحزح حدودها فعلاً.
#
# لماذا مناطق ثابتة فقط؟ الإزاحة المتغيرة عبر النافذة التاريخية (التوقيت
# الصيفي DST) تكسر سببية المحاكاة (حدود نفس الساعة تختلف من سنة لأخرى)
# — لذلك: UTC + دول الخليج (لا DST نهائياً) + أي إزاحة رقمية صريحة مثل UTC+3.
# ---------------------------------------------------------------------------
FIXED_OFFSET_TIMEZONES: Dict[str, int] = {
    "utc": 0,
    "gmt": 0,
    "z": 0,
    "asia/riyadh": 180,   # السعودية UTC+3 (بلا توقيت صيفي — ثابت دائماً)
    "riyadh": 180,
    "ksa": 180,
    "asia/kuwait": 180,
    "asia/qatar": 180,
    "asia/bahrain": 180,
    "asia/dubai": 240,    # الإمارات UTC+4
}


def resolve_fixed_timezone_offset_minutes(raw: Optional[str]) -> int:
    """حلّ اسم التوقيت إلى إزاحة ثابتة بالدقائق (+180 = UTC+3 السعودية).

    يقبل: أسماء الخريطة أعلاه (غير حساس لحالة الأحرف) أو إزاحة رقمية
    صريحة مثل 'UTC+3' / '+03:00' / 'UTC-05:30'. يرفض أي اسم آخر
    برسالة عربية واضحة (خصوصاً مناطق DST المتغيرة).
    """
    s = str(raw if raw is not None else "UTC").strip()
    key = s.lower().replace(" ", "")
    if key in FIXED_OFFSET_TIMEZONES:
        return FIXED_OFFSET_TIMEZONES[key]
    m = re.fullmatch(r"(?:utc|gmt)?([+-])(\d{1,2})(?::?(\d{2}))?", key)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        off = sign * (int(m.group(2)) * 60 + int(m.group(3) or 0))
        if abs(off) > 14 * 60:
            raise ValueError(f"إزاحة توقيت خارج النطاق العالمي (±14:00): {s!r}")
        return off
    raise ValueError(
        f"توقيت غير مدعوم: {s!r} — المدعوم: 'UTC' أو 'Asia/Riyadh' (UTC+3، "
        "الافتراضي المطلوب للنظام السعودي) أو 'Asia/Kuwait'/'Asia/Qatar'/"
        "'Asia/Bahrain' (+3) أو 'Asia/Dubai' (+4) أو إزاحة رقمية ثابتة مثل "
        "'UTC+3'. المناطق ذات التوقيت الصيفي المتغير مرفوضة لأنها تكسر "
        "سببية المحاكاة التاريخية."
    )

class BacktestMode(str, Enum):
    """أنواع الباك-تيست"""
    STANDARD = "standard"           # باك-تيست قياسي
    WALK_FORWARD = "walk_forward"   # اختبار مشي للأمام
    MONTE_CARLO = "monte_carlo"     # محاكاة مونت كارلو
    STRESS_TEST = "stress_test"     # اختبار الإجهاد

class PositionType(str, Enum):
    """أنواع المراكز"""
    LONG = "long"
    SHORT = "short"

class TakeProfitSplit(BaseModel):
    """✅ SPLIT-TP1 — مستوى واحد من مستويات «التيك بروفت المقسم» (جني جزئي).

    طلب صاحب القرار الحرفي: «شروط مركبه للتيك بروفت المقسم ... بيع ربع
    الكميه عند ارتفاع 5% وربع ثاني بعد 7% والباقي كذا كذا» — كل مستوى:

      gain_percent : نسبة الارتفاع فوق سعر الدخول (LONG) / الهبوط تحته
                    (SHORT) التي عند لمسها داخل الشمعة تُباع حصة فوراً
                    عند سعر المستوى بالضبط (نفس دلالات which_high >= tp
                    في التيبي الكامل — لمسة داخل الشمعة).
      size_percent : نسبة الكمية التي تُباع عند هذا المستوى من الكمية
                    الأصلية للمركز (ربع الكمية = 25). الباقي يبقى راكباً
                    تحت تصرف بقية المخارج (exit_rules / SL / TP / التريلينق
                    / نهاية البيانات) — «والباقي كذا كذا».

    مستويات متعددة تُرتب تصاعدياً (gain أدنى أولاً) وتُنفذ كل واحدة مرة
    واحدة لكل صفقة (Latch) — المستوى الأعلى لا يُشترط لمسُه قبله.
    """
    gain_percent: float = Field(..., gt=0.0, le=10000.0,
                                description="نسبة الربح التي عند لمسها يُجنى المستوى (مثال: 5 = +5% فوق الدخول)")
    size_percent: float = Field(..., gt=0.0, le=100.0,
                                description="نسبة الكمية التي تُباع عند المستوى من الكمية الأصلية (ربع = 25)")
    name: Optional[str] = Field(None, description="تسمية اختيارية للمستوى (تظهر في أسباب الخروج)")

    @field_validator("gain_percent", "size_percent", mode="before")
    @classmethod
    def _coerce_numeric(cls, v):
        """تطبيع دفاعي: نصوص رقمية وأي عدد تُقبل (نفس فلسفة رقع الأنظمة السابقة)."""
        if v is None:
            return v
        if isinstance(v, bool):
            raise ValueError("قيمة غير رقمية")
        if isinstance(v, str):
            s = v.strip()
            try:
                return float(s)
            except ValueError:
                raise ValueError(
                    f"قيمة غير رقمية '{v}' — استخدم رقماً (مثال: 5 أو 25)")
        return v

class StructureSplitExit(BaseModel):
    """✅ SPLIT-ZZ1 — قاعدة واحدة من قواعد «الخروج المقسم بانعكاس هيكل الزقزاق».

    طلب صاحب القرار الحرفي (2026-11-19): «باقي شيء وهي طريقه الخروج حق
    تقسيم الخروج عشان اقدر اخصصها على اي استراتيجيه بانعكاس هيكل الزقزاق
    سواء ع نفس الشارت او فريم اقل منه او فريم اعلى منه» — كل قاعدة:

      resolution  : فريم حساب هيكل الزقزاق — أي فريم: «same»/«chart»/فارغ =
                    فريم الشارت نفسه · «5m»/«15m»/«1h»/«4h»/«1d»/«1D»/«1W»...
                    فريم أدق من الشارت (بيانات حقيقية من طبقة البيانات) أو
                    فريم أعلى (يُبنى من شموع الشارت بتجميع صاعد — نفس نواة
                    رصة EMA). قابل للتخصيص على أي استراتيجية (حقل جذري في
                    الباك-تست لا يقرأ أعمدة الاستراتيجية إطلاقاً).
      length      : عيار رادار الزقزاق على ذلك الفريم (المحاور المؤكدة) —
                    افتراضي 100 عند الغياب.
      size_percent: نسبة الكمية الأصلية التي تُباع عند كل حدث انعكاس هيكل
                    (LL+LH — إغلاق المنطقة) يقع أثناء فتح الصفقة. الانعكاس
                    يُقرر عند إغلاق شمعة التأكيد ويُنفَّذ البيع الجزئي عند
                    open الشمعة التالية (نموذج Next-Open — نفس دلالات
                    exit_rules القائمة).

    قواعد متعددة مستقلة (مثال: 5m يبيع 10% و 1h يبيع 25%) — كل حدث لكل
    قاعدة مرة واحدة؛ الكمية تنفد بالقص الدفاعي عند التنفيذ (لا بيع فوق
    المتبقي) والختام عند الاستنفاد سببه Structure Split Exit (Full).
    """
    resolution: str = Field(
        "same",
        description="فريم هيكل الزقزاق: same=فريم الشارت · أو أي فريم "
                    "(5m/15m/1h/4h/1d/1D/1W/1M... — أدق يُجلب حقيقياً من "
                    "طبقة البيانات، أعلى يُبنى بتجميع صاعد)",
    )
    length: Optional[int] = Field(
        None, ge=2, le=100000,
        description="عيار زقزاق الانعكاس على ذلك الفريم (افتراضي 100 عند الغياب)",
    )
    size_percent: float = Field(
        ..., gt=0.0, le=100.0,
        description="نسبة الكمية الأصلية المباعة عند كل انعكاس هيكل (ربع = 25)",
    )
    name: Optional[str] = Field(
        None, description="تسمية اختيارية للقاعدة (تظهر في أسباب الخروج)")
    enabled: bool = True

    @field_validator("size_percent", mode="before")
    @classmethod
    def _coerce_size(cls, v):
        """تطبيع دفاعي: نصوص رقمية تُقبل (نفس فلسفة TakeProfitSplit)."""
        if v is None:
            return v
        if isinstance(v, bool):
            raise ValueError("قيمة غير رقمية")
        if isinstance(v, str):
            try:
                return float(v.strip())
            except ValueError:
                raise ValueError(
                    f"قيمة غير رقمية '{v}' — استخدم رقماً (مثال: 25)")
        return v

    @field_validator("resolution", mode="before")
    @classmethod
    def _norm_resolution_token(cls, v):
        """توحيد مرادفات «فريم الشارت نفسه» + تنظيف النص."""
        if v is None:
            return "same"
        if isinstance(v, bool):
            return "same"
        s = str(v).strip()
        if s == "":
            return "same"
        low = s.lower()
        if low in ("base", "current", "self", "on", "chart"):
            return "same"
        if low in ("none", "off", "false", "no", "disabled", "disable"):
            raise ValueError(
                "resolution '" + s + "' غير مفهومة — لتعطيل القاعدة استخدم "
                '"enabled": false (وليس قيمة فريم). المرادفات المقبولة '
                "لفريم الشارت: same/chart/base/current.")
        return low


class Trade(BaseModel):
    """صفقة تداول"""
    id: str
    symbol: str
    entry_time: datetime
    exit_time: Optional[datetime]
    entry_price: float
    exit_price: Optional[float]
    position_type: PositionType
    position_size: float  # كمية أو حجم المركز
    pnl: Optional[float] = None  # الربح/الخسارة
    pnl_percentage: Optional[float] = None
    # ✅ الجولة 13 (إبادة العمولة): حقلان للتوافق القرائي فقط — ثابتان 0.0 دائماً.
    # لا يوجد أي كود في المحرك يكتب فيهما قيمة غير صفرية (الكود الممسوح لا يعود).
    commission: float = Field(0.0, deprecated=True, description="DEPRECATED (Zero-Fee) — ثابت 0.0 دائماً. النظام بلا عمولات نهائياً.")
    slippage: float = Field(0.0, deprecated=True, description="DEPRECATED (Zero-Fee) — ثابت 0.0 دائماً. النظام بلا انزلاق نهائياً.")
    stop_loss: Optional[float]
    take_profit: Optional[float]
    exit_reason: Optional[str]  # سبب الخروج
    metadata: Dict[str, Any] = Field(default_factory=dict)

    # ✅ الجولة 12: أعمدة الشفافية الحسابية الكاملة (لكل صفقة)
    # ✅ الجولة 13 (عقد الدقة): الصيغة الموحدة الموثقة — بلا أي تقريب (float64 كاملة):
    #   price_delta     = exit_price − entry_price
    #   price_delta_pct = (exit − entry) / entry × 100 × direction
    #   result_pct      = price_delta_pct  (نفس القيمة بلا اختلاف)
    #   pnl             = (exit − entry) × units × direction − 0   ← بلا خصم إطلاقاً
    #   pnl_gross       = pnl دائماً (بلا خصم)
    price_delta: Optional[float] = None       # exit_price − entry_price
    price_delta_pct: Optional[float] = None   # (exit − entry) / entry × 100 × direction
    direction: Optional[str] = None           # long / short
    result_pct: Optional[float] = None        # = price_delta_pct (نفس القيمة بلا اختلاف)
    pnl_gross: Optional[float] = None         # = pnl دائماً (بلا خصم)
    fill_entry: Optional[str] = None          # next_open | signal_close
    fill_exit: Optional[str] = None           # next_open | signal_close
    # ✅ SPLIT-TP1 — سجل الجني المقسم للصفقة (فارغ/None للصفقات غير المجزأة):
    # كل حدث {time, gain_percent, size_percent, size_sold, price, pnl,
    # remaining_size} — يُملأ عند كل جني جزئي ويُسلّم كاملاً عند الختام.
    # pnl الصفقة = إجمالي (جني مقسم + الختامي على المتبقي) — عقد الشفافية.
    partial_exits: Optional[List[Dict[str, Any]]] = None

    pnl_percent: Optional[float] = Field(None, alias="pnl_percent")
    class Config:
        arbitrary_types_allowed = True
        
class ExitStrategyBlock(BaseModel):
    """✅ الجولة 42 — كتلة استراتيجية الخروج داخل المحرك الموحد.

    تُرسل كحقل اختياري `exit_strategy` في حمولة POST /api/v1/backtest1/run
    نفسها: عند وجودها يُنفَّذ التشغيل بمحرك الخروج الج41 (التريلينق الحرفي،
    جني الربح، تعزيزات DCA، كسر الفيبو) من داخل نفس المسار — بلا أي
    نقطة نهاية موازية. غيابها = نفس سلوك المحرك الرئيسي بت-بت.

    strategy        اختياري: zzfib | zzfib_e2e | zzfib_e2e_trendy
                    (عند غيابه يُشتق من strategy_config.name وإلا zzfib)
    strategy_params اختياري: معاملات الاستراتيجية فوق افتراضات البطل
    config          اختياري: عقد ج41 كاملاً (12 حقلاً — منها
                    use_trailing و trailing_giveback_pct)
    """
    strategy: Optional[str] = None
    strategy_params: Optional[Dict[str, Any]] = None
    config: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def _validate_via_unified(self):
        # مصدر تحقق واحد (unified_backtest.validate_exit_block) — نفس قواعد
        # محرك الخروج حرفياً: الاستراتيجيات الثلاث، معاملاتها المسموحة،
        # وعقد الإعدادات ج41. أي خطأ = 422 فوري في نفس الطلب (لا فشل صامت
        # بعد dispatch).
        from app.services.unified_backtest import validate_exit_block

        normalized, errors = validate_exit_block(
            self.strategy, self.strategy_params, self.config,
        )
        if errors:
            raise ValueError(" | ".join(errors))
        # نحفظ المنظّم للمنفذ (لا يعاد حسابه) — حقول خاصة بشرطة سفلية
        # تُتجاهل في model_dump تلقائياً.
        object.__setattr__(self, "_normalized_block", normalized)
        return self


class BacktestConfig(BaseModel):
    """تكوين الباك-تيست"""
    # معلومات أساسية (name اختياري — يُولَّد تلقائياً إن لم يُرسل)
    name: Optional[str] = None
    description: Optional[str] = None
    mode: BacktestMode = BacktestMode.STANDARD

    # الإعدادات الزمنية (start_date اختياري — يُشتق من days إن لم يُحدد)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    days: Optional[int] = Field(None, ge=1, le=3650, description="بديل مريح لتحديد start_date: عدد الأيام للخلف من end_date")
    timeframe: str = "1d"

    # ✅ الجولة 14.0 — توقيت محاذاة حدود الشموع (افتراضي UTC = السلوك التاريخي حرفياً).
    # 'Asia/Riyadh' ⇒ الشمعة اليومية تبدأ 00:00 مكة (= 21:00 UTC) بدل 00:00 UTC.
    # الطوابع في النتائج تبقى epoch-ms UTC دائماً — ما يتغير موضع حدود النوافذ فقط.
    timezone: str = "UTC"
    # يُحتسب تلقائياً في resolve_timezone (دقائق؛ +180 = UTC+3)
    tz_offset_minutes: int = 0

    @model_validator(mode="after")
    def resolve_timezone(self):
        """✅ الجولة 14.0 — حلّ التوقيت إلى إزاحة ثابتة قبل أي جلب بيانات.

        الرفض هنا يعني رفض الطلب 422 قبل تشغيل أي محاكاة — لا غش ولا تجاهل صامت.
        """
        self.tz_offset_minutes = resolve_fixed_timezone_offset_minutes(self.timezone)
        return self

    # السوق والرموز
    market: str = "crypto"
    symbols: List[str] = Field(..., min_length=1)

    # الإستراتيجية

    strategy_config: Optional[Dict[str, Any]] = None
    # إدارة رأس المال
    initial_capital: float = Field(10000.0, gt=0)
    position_sizing: str = "fixed"  # fixed, percentage, kelly
    # ✅ R58 — توحيد دلالات الحجم مع الواجهة (بلاغ #10000042):
    # وضع percentage ⇒ القيمة نسبة مئوية حقيقية: 1 = 1% ، 100 = كامل الرصيد
    # (المحرك يقسمها على 100 — نفس منطق SL/TP). الوضع fixed/الافتراضي يبقى
    # كسراً تاريخياً (1.0 = 100%) بت-بت توافقاً مع الحمولات القديمة.
    position_size_percent: float = Field(0.1, ge=0.01, le=100.0)
    # ✅ R55 — ماكس المراكز المفتوحة رقمي فعّال في المحركين:
    # None أو 1 = السلوك التاريخي بت-بت (مركز واحد في كل لحظة)،
    # 2..100 = إشارة جديدة والمراكز المفتوحة < N ⇒ مركز مستقل بإدارة
    # مخاطر كاملة؛ بلغ N ⇒ تجاهل الإشارة (signals_ignored_open).
    # ✅ R74 — السقف مُمدَّد من 10 إلى 100 (طلب صاحب القرار: كسر حد العشرة).
    # يمرّر تلقائياً لمحرك الخروج الموحد كـ max_concurrent_positions.
    max_positions: Optional[int] = Field(None, ge=1, le=100)
    pyramid_only_in_profit: bool = Field(
        False,
        description=(
            "Smart Pyramiding (UNIV-PYR1): عند التفعيل مع max_positions > 1، "
            "لا يُفتح مركز إضافي (additional) إلا إذا كان سعر الدخول الجديد في اتجاه الربح "
            "(أعلى من سعر دخول المركز الأساسي للشراء، أو أدنى للبيع) — يمنع التكديس على الخسارة."
        ),
    )
    pyramid_max_distance_from_first_pct: Optional[float] = Field(
        None,
        ge=0.0,
        le=100.0,
        description=(
            "PYR-MAX-DIST1: أقصى مسافة سعرية مسموحة (%) بين سعر الدخول الثاني/الثالث "
            "وسعر الدخول الأول (صعوداً أو هبوطاً: |entry_n - entry_1| / entry_1 * 100 <= max_pct). "
            "مثلاً 2.5 يمنع الدخول الإضافي إذا ابتعد السعر أكثر من 2.50% صعوداً أو هبوطاً عن الدخول الأول. "
            "None (الافتراضي) = معطّل بت-بت."
        ),
    )

    # ✅ R60 — وضع «رأس المال الكامل والربح التزايدي» (compounding):
    # طلب المستخدم الحرفي: زر تفعيل في الواجهة يجعل كل صفقة تدخل
    # بـ100% من الرصيد الجاري (رأس المال + كل الأرباح المتراكمة) —
    # الصفقة الأولى 100$ بربح 15$ ⇒ التالية تدخل بـ115$ وهكذا تباعاً
    # (نمط التشغيلة التاريخية #10000010: ‎+804.77%).
    # عند التفعيل (true):
    #   • الحجم = 100% من الرصيد دائماً (يتجاوز position_size_percent).
    #   • مركز مفتوح واحد فقط إجبارياً — «اذا النضام في صفقه ما يقدر
    #     يفتح صفقه جديده لين يقفلها» (max_positions يُتجاهل إن كان أكبر).
    # عند التعطيل (false — الافتراضي): سلوك R58 بت-بت بلا أي تغيير.
    compounding: bool = Field(
        False,
        description=(
            "R60 — رأس المال الكامل والربح التزايدي: كل صفقة تدخل بكامل الرصيد "
            "الجاري (رأس المال + الأرباح المتراكمة) ومركز واحد فقط في كل لحظة. "
            "يعيد نمط التشغيلات القديمة (#10000010) بشكل صريح وموثق."
        ),
    )

    # ✅ R62 — وضع «المراكز المتعددة والرصيد التراكمي» (multi_position_compounding):
    # طلب المستخدم الحرفي: أرباح كل صفقة تعود للرصيد وتشارك في الصفقات
    # التالية، مع عدد مراكز قابل للضبط (max_positions). كل مركز جديد
    # يدخل بحجم = الرصيد الجاري ÷ عدد المراكز لحظة ظهور إشارته.
    # (مثال المستخدم: 500$ و 5 مراكز ⇒ كل مركز 100$؛ ربح كل مركز +20%
    # ⇒ +20$ × 5 = +100$ ⇒ الرصيد 600$ ⇒ المركز التالي 600÷5 = 120$).
    # عند التفعيل (true):
    #   • الحجم = الرصيد الجاري ÷ max_positions (يتجدد بعد كل إقفال).
    #   • حتى max_positions مراكز متزامنة (كل إشارة = مركز مستقل
    #     بإدارة مخاطر كاملة SL/TP خاصة به).
    #   • يعلو فوق compounding (R60) عند تفعيلهما معاً.
    # عند التعطيل (false — الافتراضي): سلوك R60/R58 بت-بت بلا أي تغيير.
    multi_position_compounding: bool = Field(
        False,
        description=(
            "R62 — المراكز المتعددة والرصيد التراكمي: كل مركز جديد بحجم "
            "الرصيد الجاري ÷ max_positions، وأرباح كل إقفال تعود للرصيد فوراً "
            "فتكبر أحجام المراكز التالية تلقائياً "
            "(مثال: 500÷5=100$ للمركز، وبعد الربح 600÷5=120$ للمركز التالي)."
        ),
    )

    # ✅ R70FIX12 — وضع «المبلغ الثابت بالدولار» للمحرك القياسي:
    # طلب صاحب القرار حرفياً: «اجلب نفس التكوين للأستراتيجيه المعتمد
    # بالدخول خاصته ويكون بمبلغ ثابت وبدون تراكم» — قبل هذه الجولة كان
    # حجم المحرك القياسي دائماً (الرصيد الجاري × كسر) فيولد/يقلص مع
    # الرصيد (تراكم ضمني). الوضع الجديد:
    #   • position_sizing="fixed_usd" + position_size_usd=X ⇒ كل دخول
    #     (الأساسي والمراكز الإضافية 2..N) بقيمة اسمية ثابتة X$ حرفياً
    #     لا تتغير مع نمو/هبوط الرصيد — بلا أي تراكم.
    #   • max_positions يظل حاكم عدد المراكز المتزامنة كالمعتاد (لا علاقة
    #     للوضع به).
    #   • قيد فلسفة المحرك القياسي (R58: «لا يمكن للحجم أن يتجاوز الرصيد»):
    #     إن هبط الرصيد المتاح دون المبلغ الثابت ⇒ يدخل بما يساوي الرصيد
    #     المتاح فقط (بلا رافعة ضمنية) ويُعدّ الدخول المُقيَّد في عدّاد
    #     fixed_usd_clamped_entries (شفافية كاملة في math_audit).
    #   • تناقض صريح مرفوض 422: fixed_usd مع compounding=true أو
    #     multi_position_compounding=true — إذ دلالتهما «الحجم يتبع الرصيد»
    #     وهي عكس «الحجم ثابت» حرفياً؛ يلزم إرسال false للعلمين مع الوضع.
    # عند عدم استخدامه (كل الحمولات القائمة): غياب الحقل ⇒ الوضع غير
    # مفعّل والسلوك بت-بت بلا أي تغيير.
    position_size_usd: Optional[float] = Field(
        None,
        ge=1.0,
        le=1_000_000.0,
        description=(
            "R70FIX12 — المبلغ الثابت بالدولار لكل دخول (يتطلب "
            "position_sizing='fixed_usd'): قيمة اسمية ثابتة لا تتغير مع "
            "الرصيد (بلا تراكم)، مقيدة بالرصيد المتاح عند النقص."
        ),
    )

    # التكاليف
    # ✅ الجولة 13 — إبادة العمولة (قرار المستخدم الحرفي):
    # النظام يعمل بلا عمولات ولا انزلاق نهائياً (سياسة Zero-Fee).
    # الحقلان deprecated للتوافق الخلفي فقط: غيابهما أو 0 يُقبل بصمت،
    # وأي قيمة > 0 تُرفض بـ 422 برسالة عربية صريحة (بدون أي تطبيق صامت).
    commission_rate: float = Field(
        0.0, ge=0.0,
        deprecated=True,
        description="DEPRECATED (سياسة Zero-Fee): النظام يعمل بلا عمولات نهائياً. أي قيمة > 0 تُرفض بـ 422 — احذف الحقل من الحمولة.",
        json_schema_extra={"deprecated": True},
    )
    slippage_percent: float = Field(
        0.0, ge=0.0,
        deprecated=True,
        description="DEPRECATED (سياسة Zero-Fee): النظام يعمل بلا انزلاق نهائياً. أي قيمة > 0 تُرفض بـ 422 — احذف الحقل من الحمولة.",
        json_schema_extra={"deprecated": True},
    )

    # ✅ الجولة 12: نموذج التنفيذ — next_open (افتراضي، نفس سلوك الإصدارات السابقة)
    # أو signal_close (تنفيذ عند إغلاق شمعة الإشارة لمطابقة محاكاة الواجهة المحلية)
    fill_model: Literal["next_open", "signal_close"] = "next_open"

    # إدارة المخاطر — ✅ R55 (كونفيق نظيف):
    # الحقول غير المُرسلة تُحفظ null وتُعامَل كـ«معطّلة» — انتهى عصر
    # افتراضات pydantic (5.0/10.0/2.0) التي كانت تُفعّل ستوب/جني/تريلينق
    # غصباً عن المستخدم وتُلوّث الكونفيق المحفوظ.
    #
    # stop_loss_percent — طلب المستخدم الحرفي:
    #   • عدم الإرسال (null) = تعطيل الستوب لوز كلياً
    #   • 0                  = تعطيل الستوب لوز كلياً
    #   • 100                = تعطيل الستوب لوز كلياً (وقفٌ لا يُلمس عملياً)
    #   • (0..100) حصرياً    = مفعّل بهذه النسبة
    stop_loss_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    # take_profit_percent: عدم الإرسال أو 0 = تعطيل جني الربح
    take_profit_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    # ✅ SPLIT-TP1 — «التيك بروفت المقسم» (جني جزئي متعدد المستويات):
    # قائمة مستويات [{gain_percent, size_percent}, ...] — كل مستوى عند لمس
    # الربح gain% يبيع size% من الكمية الأصلية عند سعر المستوى، والباقي
    # يبقى راكباً تحت تصرف بقية المخارج. غياب الحقل/قائمة فارغة ⇒ الميزة
    # معطلة والسلوك التاريخي بت-بت (لا مفتاح يُبث في risk_echo إطلاقاً).
    # مثال طلب صاحب القرار: ربع عند +5% ثم ربع عند +7% ⇒
    #   "take_profit_splits": [{"gain_percent": 5, "size_percent": 25},
    #                           {"gain_percent": 7, "size_percent": 25}]
    take_profit_splits: Optional[List[TakeProfitSplit]] = Field(
        None,
        description="SPLIT-TP1 — مستويات الجني المقسم: كل مستوى يبيع نسبة من "
                    "الكمية عند لمس نسبة ربح محددة (ربع عند +5% · ربع عند +7% ...) "
                    "والباقي يبقى لبقية المخارج.",
    )
    # ✅ SPLIT-ZZ1 — «الخروج المقسم بانعكاس هيكل الزقزاق»:
    # قائمة قواعد [{resolution, length, size_percent, enabled}, ...] — كل قاعدة
    # تحسب انعكاس هيكل الزقزاق (LL+LH — CHoCH) على فريمها (نفس الشارت أو
    # أدق أو أعلى) وعند كل انعكاس أثناء فتح الصفقة تُباع size% من الكمية
    # الأصلية عند open الشمعة التالية. غياب الحقل/قائمة فارغة ⇒ الميزة
    # معطلة والسلوك التاريخي بت-بت (لا مفتاح يُبث في risk_echo إطلاقاً).
    # مثال: ربع عند كل انعكاس على نفس الشارت + ربع عند انعكاس الساعة:
    #   "structure_split_exits": [
    #     {"resolution": "same", "length": 100, "size_percent": 25},
    #     {"resolution": "1h", "length": 50, "size_percent": 25}]
    structure_split_exits: Optional[List[StructureSplitExit]] = Field(
        None,
        description="SPLIT-ZZ1 — قواعد الخروج المقسم بانعكاس هيكل الزقزاق: "
                    "كل قاعدة تبيع نسبة من الكمية عند كل انعكاس هيكل (LL+LH) "
                    "على أي فريم (same/أدق/أعلى) — قابل للتخصيص على أي استراتيجية.",
    )
    # ✅ R9-DCA — «تعزيزات الشراء عند الهبوط» (DCA re-buys على المركز الأساسي):
    # قائمة نسب هبوط ٪ من سعر الدخول الأول — لمس الشمعة (اللمّة) تحت الزناد
    # يفتح شراءً ثانياً/ثالثاً بنفس القيمة الاسمية (USD) للشراء الأول (بنية
    # 1:1:1 — نفس دلالات محرك الخروج ج41). كل شراء تعزيزي مركز مستقل بإدارة
    # مخاطر كاملة (جني مقسم + تريلينق + ستوب خاصة به). غياب الحقل/قائمة
    # فارغة ⇒ الميزة معطلة والسلوك التاريخي بت-بت (لا مفتاح يُبث إطلاقاً).
    # مثال طلب صاحب القرار: شراء ثانٍ عند هبوط 2% وثالث عند 4.5% ⇒
    #   "dca_rebuy_drops_pct": [2.0, 4.5]
    dca_rebuy_drops_pct: Optional[List[float]] = Field(
        None,
        description="R9-DCA — نسب هبوط ٪ من سعر الدخول الأول تفتح شراءً "
                    "تعزيزياً بنفس قيمة الشراء الأول (مثل [2.0, 4.5] — تصاعدية "
                    "إجبارياً، حتى 5 تعزيزات).",
    )

    @model_validator(mode="after")
    def validate_dca_rebuy_drops(self):
        """R9-DCA — تحقق دلالي: نسب موجبة، تصاعدية صارمة، ≤ 5 تعزيزات.

        الهبوط الأعمق يأتي لاحقًا (نفس قاعدة محرك الخروج ج41) — رفع
        صريح برسالة عربية (لا إعادة ترتيب صامتة).
        """
        drops = getattr(self, "dca_rebuy_drops_pct", None)
        if not drops:
            return self
        vals = []
        for v in drops:
            try:
                fv = float(v)
            except (TypeError, ValueError):
                raise ValueError(
                    "dca_rebuy_drops_pct يجب أن تكون قائمة أرقام — "
                    f"عنصر غير مفهوم: {v!r}")
            if not (0.0 < fv < 100.0):
                raise ValueError(
                    f"كل نسبة هبوط في dca_rebuy_drops_pct يجب أن تكون "
                    f"ضمن (0..100) حصرياً — وصل: {fv}")
            vals.append(fv)
        if len(vals) > 5:
            raise ValueError(
                "dca_rebuy_drops_pct: حتى 5 تعزيزات مسموحة — "
                f"وصل {len(vals)}")
        for i in range(1, len(vals)):
            if vals[i] <= vals[i - 1]:
                raise ValueError(
                    "dca_rebuy_drops_pct يجب أن تكون تصاعدية صارمة "
                    f"(الهبوط الأعمق لاحقاً): {vals} — مثلاً [2.0, 4.5]")
        object.__setattr__(self, "_dca_drops_normalized", vals)
        return self

    @model_validator(mode="before")
    @classmethod
    def accept_split_tp_pairs(cls, data: Any) -> Any:
        """SPLIT-TP1 — قبول أشكال مريحة لكل مستوى (توافق الفرونت):

        • [5, 25] / (5, 25)  → {gain_percent: 5, size_percent: 25}
        • {"5": 25} (dict)   → مستوى واحد
        • الشكل القانوني {gain_percent, size_percent} يمر كما هو.
        أي شكل آخر غير مفهوم يُرفض برسالة عربية واضحة (لا تجاهل صامت).
        """
        if not isinstance(data, dict) or "take_profit_splits" not in data:
            return data
        raw = data.get("take_profit_splits")
        if raw is None:
            return data
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, (list, tuple)):
            raise ValueError(
                "take_profit_splits يجب أن تكون قائمة مستويات "
                '[{"gain_percent": 5, "size_percent": 25}, ...]')
        out: List[Any] = []
        for it in raw:
            if isinstance(it, dict) and "gain_percent" in it or (
                    isinstance(it, dict) and "size_percent" in it):
                out.append(it)
            elif isinstance(it, (list, tuple)) and len(it) == 2:
                out.append({"gain_percent": it[0], "size_percent": it[1]})
            elif isinstance(it, dict) and len(it) == 1:
                (k, v), = it.items()
                out.append({"gain_percent": k, "size_percent": v})
            else:
                raise ValueError(
                    "مستوى جني مقسم غير مفهوم: " + repr(it) +
                    ' — الشكل القانوني: {"gain_percent": 5, "size_percent": 25} '
                    "أو الزوج [5, 25])")
        d = dict(data)
        d["take_profit_splits"] = out
        return d

    @model_validator(mode="after")
    def validate_split_tp_total(self):
        """SPLIT-TP1 — مجموع أحجام المستويات لا يتجاوز 100% من الكمية
        الأصلية (رفع صريح 422 برسالة عربية — لا قصّ صامت عند الحد).
        """
        splits = getattr(self, "take_profit_splits", None)
        if splits:
            total = 0.0
            for lvl in splits:
                total += float(lvl.size_percent)
            if total > 100.0 + 1e-9:
                raise ValueError(
                    "مجموع أحجام مستويات التيك بروفت المقسم = "
                    f"{total:.4f}% > 100% من الكمية الأصلية — لا يمكن بيع أكثر "
                    "من الكمية. صحّح الأحجام (مثال: 25+25+50 = 100).")
        return self

    @model_validator(mode="before")
    @classmethod
    def accept_structure_split_shapes(cls, data: Any) -> Any:
        """SPLIT-ZZ1 — قبول أشكال مريحة لكل قاعدة (توافق الفرونت):

        • ["5m", 25] / ("5m", 25)  → {resolution: 5m, size_percent: 25}
        • ["5m", 25, 100] (ثلاثية)  → + length: 100
        • الشكل القانوني {resolution, size_percent[, length, enabled]} يمر.
        أي شكل آخر غير مفهوم يُرفض برسالة عربية واضحة (لا تجاهل صامت).
        """
        if not isinstance(data, dict) or "structure_split_exits" not in data:
            return data
        raw = data.get("structure_split_exits")
        if raw is None:
            return data
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, (list, tuple)):
            raise ValueError(
                "structure_split_exits يجب أن تكون قائمة قواعد "
                '[{"resolution": "same", "size_percent": 25}, ...]')
        out: List[Any] = []
        for it in raw:
            if isinstance(it, dict) and ("resolution" in it or "size_percent" in it
                                         or "length" in it):
                out.append(it)
            elif isinstance(it, (list, tuple)) and len(it) == 2:
                out.append({"resolution": it[0], "size_percent": it[1]})
            elif isinstance(it, (list, tuple)) and len(it) == 3:
                out.append({"resolution": it[0], "size_percent": it[1],
                            "length": it[2]})
            else:
                raise ValueError(
                    "قاعدة خروج مقسم بانعكاس الهيكل غير مفهومة: " + repr(it) +
                    ' — الشكل القانوني: {"resolution": "5m", "size_percent": 25}'
                    " أو الزوج [\"5m\", 25] أو الثلاثية [\"5m\", 25, 100])")
        d = dict(data)
        d["structure_split_exits"] = out
        return d

    @model_validator(mode="after")
    def validate_structure_split_total(self):
        """SPLIT-ZZ1 — مجموع أحجام القواعد المفعّلة لا يتجاوز 100% من الكمية
        الأصلية (رفع صريح 422 برسالة عربية — لا قصّ صامت عند الحد).

        (ملاحظة دلالية: أحداث الانعكاس قد تتكرر أثناء الصفقة — كل حدث يبيع
        حصته من الكمية الأصلية حتى النفاد بالقص الدفاعي عند التنفيذ؛ هذا
        الفحص يمنع التكوينات المستحيلة مسبقاً.)
        """
        rules = getattr(self, "structure_split_exits", None)
        if rules:
            total = 0.0
            for r in rules:
                if getattr(r, "enabled", True):
                    total += float(r.size_percent)
            if total > 100.0 + 1e-9:
                raise ValueError(
                    "مجموع أحجام قواعد الخروج المقسم بانعكاس الهيكل = "
                    f"{total:.4f}% > 100% من الكمية الأصلية — لا يمكن بيع أكثر "
                    "من الكمية. صحّح الأحجام (مثال: 25+25+50 = 100).")
        return self
    # ✅ R55 — التريلينق من الجذر يعمل فعلياً في المحرك الرئيسي (engine1)
    # ويُلغي SL/TP عند تفعيله (نفس دلالات محرك الخروج الموحد).
    # السقف مرفوع من 10 إلى 50 — كان يرفض 20% بـ422.
    trailing_stop_percent: Optional[float] = Field(None, ge=0.1, le=50.0)
    # ✅ TRAILMODE1 — نمط حساب خط التريلينق (اختياري — عزل نظيف):
    #   "peak_pct" (الافتراضي التاريخي عند الغياب): النزول نسبة% من أعلى
    #           قمة سعرية نفسها — الخط = القمة×(1−نسبة%) في LONG.
    #   "rise_pct" (طلب المهندس محمد الحرفي 2026-11-20: «احسب من سعر
    #           الشراء الى اعلى قمه، اذا نزل 15% من اجمالي هذا الارتفاع
    #           فهذا يعتبر ستوب تريلينق»): النزول نسبة% من إجمالي الارتفاع
    #           من سعر الشراء إلى القمة — الخط = القمة − نسبة%×(القمة−الدخول).
    #   الغياب ⇒ None ⇒ peak_pct بت-بت مع كل الحمولات القائمة
    #   (لا مفتاح يُبث إطلاقاً — لا فرق على أي مستخدم حالي).
    trailing_stop_mode: Optional[str] = None
    # ✅ TP-STEP-SL1 — رفع الستوب لوز تدريجياً عند ضرب الأهداف المقسمة (اختياري · افتراضياً False = بت-بت):
    #   TP1 → سعر الدخول (0% حرفياً) · TP2 → مستوى TP1 · TP3 → مستوى TP2 · TPk → TP(k-1)
    #   يُفعَّل الستوب الجديد بدءاً من الشمعة التالية بعد ضرب الهدف، ويعامل كخروج عادي (لا يقفل التريلينق).
    tp_step_sl_enabled: bool = Field(
        False,
        description="TP-STEP-SL1: رفع الستوب تدريجياً عند ضرب الأهداف المقسمة (TP1→0% · TPk→TP(k-1)) بدءاً من الشمعة التالية.",
    )
    # ✅ TP-STEP-SL1 — تأجيل تفعيل التريلينق ستوب حتى ضرب الهدف رقم N (مثلاً 3 بعد TP3 · افتراضياً None = بت-بت):
    trailing_activate_after_tp: Optional[int] = Field(
        None,
        ge=1,
        le=50,
        description="TP-STEP-SL1: تفعيل التريلينق ستوب بعد ضرب الهدف رقم N فقط (مثلاً 3 = بعد TP3).",
    )
    # ✅ PUMP-GUARD1 — منع الدخول عند شمعة بمب صاعدة ≥ N% (مثلاً 15%) + قفل العملة لمدة يوم كامل (24س)
    #   الافتراضي None = معطّل للاختبارات القديمة (صفر كسر)، ويمكن تمرير 15.0 أو 10.0 أو أي رقم مرن.
    max_entry_candle_jump_pct: Optional[float] = Field(
        None,
        gt=0.0,
        le=500.0,
        description="PUMP-GUARD1: رفض الشراء إذا صعدت شمعة الدقيقة الواحدة بنسبة >= هذا الحد (مثلاً 15.0%).",
    )
    pump_guard_cooldown_hours: float = Field(
        24.0,
        ge=0.0,
        le=720.0,
        description="PUMP-GUARD1: مدة حظر الشراء بالساعات بعد شمعة البمب (افتراضياً 24 ساعة = يوم كامل).",
    )
    # ✅ MACD-MATRIX-RULES1 — تصدير ورسم مصفوفة الماكدات (26 إعداداً × 13 فريماً) + محرك شروط مرن من الكونفيق
    #   الافتراضي معطّل (False / []) = صفر بايت إضافي وصفر تأثير على أي باك-تست قائم.
    macd_matrix_export_enabled: bool = Field(
        False,
        description="MACD-MATRIX-RULES1: عند التفعيل (مع قائمة مفاتيح فارغة أو ['all']) يصدّر كل الـ 26 ماكد الحية للرسم في شارت الباك-تست.",
    )
    macd_matrix_export_keys: List[str] = Field(
        default_factory=list,
        description="MACD-MATRIX-RULES1: قائمة مفاتيح ماكد محددة للتصدير (مثل ['1h_12_26_4', '4h_12_26_4', '1d_12_26_4'] أو ['all']).",
    )
    macd_matrix_auto_export_used: bool = Field(
        True,
        description="MACD-MATRIX-RULES1: تصدير أي ماكد مذكور في شروط الدخول/الخروج تلقائياً لشارت الباك-تست.",
    )
    macd_matrix_entry_rules: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="MACD-MATRIX-RULES1: شروط دخول مرنة على الـ 26 ماكد (is_positive/is_negative/above_zero/below_zero/>/>=/</<=/cross_above/cross_below + confirm_bars).",
    )
    macd_matrix_entry_mode: str = Field(
        "all",
        description="MACD-MATRIX-RULES1: طريقة دمج شروط الدخول ('all'=AND · 'any'=OR · 'min_pass'=على الأقل N).",
    )
    macd_matrix_entry_min_pass: Optional[int] = Field(
        None,
        ge=1,
        description="MACD-MATRIX-RULES1: الحد الأدنى للشروط المتحققة عند macd_matrix_entry_mode='min_pass'.",
    )
    macd_matrix_exit_rules: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="MACD-MATRIX-RULES1: شروط خروج مرنة على الـ 26 ماكد (تغلق المركز فوراً OR مع الخروج الحالي).",
    )
    macd_matrix_exit_mode: str = Field(
        "all",
        description="MACD-MATRIX-RULES1: طريقة دمج شروط الخروج ('all'=AND · 'any'=OR · 'min_pass'=على الأقل N).",
    )
    macd_matrix_exit_min_pass: Optional[int] = Field(
        None,
        ge=1,
        description="MACD-MATRIX-RULES1: الحد الأدنى للشروط المتحققة عند macd_matrix_exit_mode='min_pass'.",
    )
    # ✅ TRAIL-RECLAIM1 — بوابة استرداد شمعة التريلينق (اختياري · افتراضياً False = بت-بت):
    # عند التفعيل: إذا ضرب أي مركز «تريلينق ستوب» تُقفل بوابة الدخول ويُثبّت مستوى
    # قمة شمعة التريلينق (للشراء) أو قاعها (للبيع)، ولا يُسمح بأي دخول جديد (s1/s2/s3)
    # إلا بعد أن يعود السعر ويغلق فوقها بعدد trailing_reclaim_bars شموع متتالية (افتراضياً 2).
    trailing_reclaim_gate: bool = Field(
        False,
        description="TRAIL-RECLAIM1: قفل الدخول بعد ضرب التريلينق ستوب حتى يغلق السعر فوق شمعة التريلينق بشمعتين متتاليتين.",
    )
    trailing_reclaim_bars: int = Field(
        2,
        ge=1,
        le=20,
        description="TRAIL-RECLAIM1: عدد الشموع المتتالية المغلقة فوق شمعة التريلينق لإعادة فتح بوابة الدخول (افتراضياً 2).",
    )
    # ✅ TRAIL-RECLAIM-CYCLE1 — تحجيم الدورة المزدوج (اختياري · افتراضياً None = بت-بت):
    # مع كل دورة زقزاق HH+HL جديدة: الشراء الأولي = trailing_reclaim_initial_usd (مثلاً $10)،
    # ثم بعد ضرب التريلينق وإغلاق شمعتين فوق قمته يرتفع الشراء إلى trailing_reclaim_boosted_usd
    # (مثلاً $100 أو position_size_usd)، وعند كسر مستوى الاسترداد يتكرر القفل/الاسترداد،
    # وعند تغيّر اتجاه الزقزاق (LL+LH) تُصفَّر الدورة وتبدأ من جديد بـ $10.
    trailing_reclaim_initial_usd: Optional[float] = Field(
        None,
        gt=0,
        description="TRAIL-RECLAIM-CYCLE1: مبلغ الشراء الأولي ($) في بداية كل دورة زقزاق HH+HL قبل أول استرداد لشمعة التريلينق (مثلاً 10). None = معطّل.",
    )
    trailing_reclaim_boosted_usd: Optional[float] = Field(
        None,
        gt=0,
        description="TRAIL-RECLAIM-CYCLE1: مبلغ الشراء المعزّز ($) بعد استرداد شمعة التريلينق بشمعتين (مثلاً 100). عند None يستخدم position_size_usd.",
    )
    trailing_reclaim_cycle_col: Optional[str] = Field(
        None,
        description="TRAIL-RECLAIM-CYCLE1: عمود بوابة دورة الزقزاق (افتراضياً يكتشف تلقائياً ind_zzfetqe_zone_on أو ind_zzfetq_zone_on).",
    )
    # ✅ TRAIL-RECLAIM-AUTOBUY1 — دخول شراء مباشر عند استرداد شمعة التريلينق بشمعتين (اختياري · False = بت-بت):
    trailing_reclaim_auto_buy: bool = Field(
        False,
        description="TRAIL-RECLAIM-AUTOBUY1: عند True يفتح صفقة شراء مباشرة عند افتتاح الشمعة التالية فور إغلاق trailing_reclaim_bars شموع متتالية فوق قمة شمعة التريلينق (مع تحقق رصة EMA و EMA1500 إن وجد) دون انتظار إشارة S1/S2/S3 جديدة.",
    )
    trailing_reclaim_require_green: bool = Field(
        False,
        description="TRAIL-RECLAIM-GREEN2: عند True يُشترط أن تكون شموع استرداد خط التريلينق (trailing_reclaim_bars) خضراء (close > open للشراء، close < open للبيع). الافتراضي False يحفظ السلوك التاريخي بت-بت.",
    )
    trailing_reclaim_persist: bool = Field(
        False,
        description="TRAIL-RECLAIM-PERSIST1: عند True لا يُلغى خط كسر التريلينق عند الاسترداد بل يبقى ممتداً وفعّالاً ويعيد القفل إذا عاد السعر تحته، ولا يُلغى إلا في حالتين: (1) ظهور خط تريلينق جديد، أو (2) ظهور خط قمة أدنى قاع (LL) جديد. الافتراضي False يحفظ السلوك التاريخي بت-بت.",
    )
    # ✅ V4.2 PDD-MACD-EXIT1 — خروج إرهاق القمم بالماكد (صائد القمم M25 · افتراضياً False = بت-بت):
    pdd_macd_exit_enabled: bool = Field(
        False,
        description="PDD-MACD-EXIT1: تفعيل خروج إرهاق القمم بعد بلوغ ربح قمة >= pdd_macd_mfe_min_pct وتراجع >= pdd_macd_dd_pct بالتزامن مع سلبية الماكد المحدد.",
    )
    pdd_macd_mfe_min_pct: float = Field(
        25.0,
        ge=1.0,
        le=500.0,
        description="PDD-MACD-EXIT1: الحد الأدنى لربح القمة المسلّح لصائد القمم (افتراضياً 25.0%).",
    )
    pdd_macd_dd_pct: float = Field(
        4.5,
        ge=0.5,
        le=50.0,
        description="PDD-MACD-EXIT1: نسبة التراجع عن القمة المطلوبة لتأكيد الخروج مع سلبية الماكد (افتراضياً 4.5%).",
    )
    pdd_macd_key: str = Field(
        "15m_12_26_4",
        description="PDD-MACD-EXIT1: معرّف الماكد في مصفوفة الماكدات لتأكيد انكسار القمة (افتراضياً 15m_12_26_4 حيّاً).",
    )
    # ✅ V4.3 BEARISH-FVG-GATE1 — بوابة منع الدخول تحت/داخل فجوة العرض الهابطة (1D + 1h · افتراضياً False = بت-بت):
    bearish_fvg_gate_enabled: bool = Field(
        False,
        description="BEARISH-FVG-GATE1: منع الدخول إذا كان السعر داخل أو أسفل بمسافة <= bearish_fvg_max_dist_pct من Bearish FVG غير مُغلقة.",
    )
    bearish_fvg_timeframes: List[str] = Field(
        default_factory=lambda: ["1d", "1h"],
        description="BEARISH-FVG-GATE1: الفريمات المفحوصة لفجوات العرض الهابطة (افتراضياً ['1d', '1h']).",
    )
    bearish_fvg_max_dist_pct: float = Field(
        3.0,
        ge=0.0,
        le=20.0,
        description="BEARISH-FVG-GATE1: أقصى مسافة تحت قاع الفجوة يُمنع فيها الدخول (افتراضياً 3.0%).",
    )
    bearish_fvg_max_age_bars: int = Field(
        100,
        ge=5,
        le=2000,
        description="BEARISH-FVG-GATE1: أقصى عمر للفجوة بعدد شموع نفس الفريم (افتراضياً 100).",
    )
    bearish_fvg_max_boxes: int = Field(
        10,
        ge=1,
        le=100,
        description="BEARISH-FVG-GATE1: أقصى عدد فجوات نشطة متتبَّعة (مطابق لـ fvgMaxBoxSet=10 في OB.txt).",
    )
    # ✅ V4.4 DAILY-SS-BB-GATE1 — بوابة منع الدخول بعد شمعة الشهاب الساقط اليومية فوق البولنجر العلوي (افتراضياً False = بت-بت):
    daily_shooting_star_gate_enabled: bool = Field(
        False,
        description="DAILY-SS-BB-GATE1: منع الدخول إذا أغلقت شمعة يومية 1d شهاباً ساقطاً فوق BB_upper(20, 2) خلال آخر L يوم.",
    )
    daily_shooting_star_lookback_bars: int = Field(
        2,
        ge=1,
        le=10,
        description="DAILY-SS-BB-GATE1: عدد الأيام المغلقة المفحوصة بعد الشهاب الساقط اليومي (افتراضياً 2 — وسط الهضبة).",
    )
    daily_shooting_star_bb_std: float = Field(
        2.0,
        ge=1.0,
        le=4.0,
        description="DAILY-SS-BB-GATE1: معامل الانحراف المعياري لخط البولنجر العلوي اليومي (افتراضياً 2.0).",
    )
    daily_shooting_star_invalidate_above_high: bool = Field(
        False,
        description="DAILY-SS-INVAL1: عند True، إغلاق أي شمعة دقيقة واحدة فوق أعلى قمة لشمعة 1d Shooting Star يُلغي حظرها لباقي نافذة L.",
    )
    # ✅ V4.6 VOL-CLIMAX-GATE1 — بوابة منع الشراء بعد ذروة الحجم الانفجاري (1h L3 + 1d UW L1 · افتراضياً False = بت-بت):
    volume_climax_gate_enabled: bool = Field(
        False,
        description="VOL-CLIMAX-GATE1: منع الدخول بعد شمعة 1h بحجم >= 7x (3 ساعات) أو 1d بحجم >= 3x مع ذيل علوي >= 45% (يوم واحد).",
    )
    volume_climax_h1_rvol: float = Field(7.0, ge=1.5, le=30.0)
    volume_climax_h1_lookback: int = Field(3, ge=1, le=24)
    volume_climax_h1_breakout_mode: bool = Field(
        False,
        description="VOL-CLIMAX-BREAKOUT-GATE1: إلغاء تجميد 3 ساعات لـ Vol Climax 1h واستبداله بخط مقاومة أعلى شمعة الكليماكس (H_1h) يُلغى بإغلاق دقيقة فوقه أو بزقزاق 15m جديد، مع منع ذراع RSI 3D إذا كان RSI 3D > 50 قبل كسر خط الكليماكس (مع إبقاء Vol Climax 1d كما هو).",
    )
    volume_climax_d1_rvol: float = Field(3.0, ge=1.2, le=20.0)
    volume_climax_d1_uw_min: float = Field(0.45, ge=0.1, le=0.95)
    volume_climax_d1_lookback: int = Field(1, ge=1, le=5)
    # ✅ V4.6 BTC-SHOCK-GATE1 — بوابة تبريد الشراء عند صدمة هبوط البيتكوين (BTC 12h <= -2.5% · CD 8h · افتراضياً False = بت-بت):
    btc_shock_gate_enabled: bool = Field(
        False,
        description="BTC-SHOCK-GATE1: تجميد فتح صفقات شراء جديدة لمدة 8 ساعات عند هبوط BTCUSDT <= -2.5% خلال 12 ساعة.",
    )
    btc_shock_window_hours: int = Field(12, ge=1, le=72)
    btc_shock_drop_pct: float = Field(-2.5, ge=-20.0, le=-0.5)
    btc_shock_cooldown_hours: int = Field(8, ge=1, le=48)
    btc_shock_recovery_unlock_enabled: bool = Field(
        True,
        description="BTC-SHOCK-EARLY-RECOVERY: فكّ قفل صدمة البيتكوين مبكراً إذا تعافى البيتكوين (4h >= +0.5% و 12h >= -0.5% على شمعة 15m مغلقة).",
    )
    btc_shock_recovery_4h_min_pct: float = Field(0.5, ge=-5.0, le=10.0)
    btc_shock_recovery_12h_min_pct: float = Field(-0.5, ge=-10.0, le=10.0)
    # ✅ TITAN-OMEGA_4 — دروع الترتيب الزمني والسيولة والتباطؤ والتبريد وقص الزومبي وقاع الربح (افتراضياً False = بت-بت):
    omega4_guards_enabled: bool = Field(
        False,
        description="TITAN-OMEGA_4: تفعيل طبقة الحماية السببية الكاملة (A1_R2 · A1_R3 · H_A3_RSI · H_VOL_R3D55 · A5_VOL_SLOPE · BTC_BLEED_V2/EX4 · BAR_B · SIG_CD 12h).",
    )
    omega4_a1_r2_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند A1_R2 (عمر PPDD > 96س مع RSI 4h > 70).")
    omega4_a1_r3_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند A1_R3 (عمر RSI4h>50 <= 8س مع تراجع > 6% من قمة PPDD).")
    omega4_h_a3_rsi_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند H_A3_1D12_RSI (موجة يومية > 180س مع تغيّر RSI 1h بعد PPDD < +5).")
    omega4_h_vol_r3d55_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند H_VOL_R3D55 (سيولة 24س/وسيط 30ي < 1.05 مع RSI 3d > 55).")
    omega4_vol_slope_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند A5_VOL_SLOPE (سيولة < 1.05 مع انحدار ترند p25 < -1.5%/س).")
    omega4_btc_bleed_v2_enabled: bool = Field(True, description="TITAN-OMEGA_4: بند BTC_BLEED_V2 (هبوط BTC 4س < -0.60% أو 12س < -1.20%).")
    omega4_ex4_exempt_enabled: bool = Field(True, description="TITAN-OMEGA_4: إعفاء الصواريخ القيادية EX4 (RVOL 1h >= 1.5x و RSI 4h <= 70 و RSI 3d <= 55).")
    omega4_bar_b_hysteresis_enabled: bool = Field(True, description="TITAN-OMEGA_4: قفل التباطؤ BAR_B (48س لـ H_A3 و 6س لـ H_VOL).")
    omega4_sig_cd_enabled: bool = Field(True, description="TITAN-OMEGA_4: قفل التهدئة الثابت 12 ساعة (SIG_CD FIXED) عند رفض إشارة مكتملة ببند خام.")
    omega4_sig_cd_hours: float = Field(12.0, ge=0.0, le=72.0, description="TITAN-OMEGA_4: مدة التهدئة الثابتة بالساعات (افتراضياً 12 ساعة).")
    omega4_e1_zombie_enabled: bool = Field(False, description="TITAN-OMEGA_4: خروج قص الصفقات الخاملة E1_24H (بعد 24س مع MFE < +2% وخسارة <= -2.5%).")
    omega4_e1_min_hours: float = Field(24.0, ge=1.0, le=240.0)
    omega4_e1_max_mfe_pct: float = Field(2.0, ge=0.0, le=20.0)
    omega4_e1_max_pnl_pct: float = Field(-2.5, ge=-20.0, le=0.0)
    omega4_e2_profit_floor_enabled: bool = Field(False, description="TITAN-OMEGA_4 / RM1-OMEGA: قاع حماية الأرباح E2 (بلوغ MFE >= +18% يرفع الستوب الحامي إلى +9% أو +10% مع طبقة أولى اختيارية +14%→+6%).")
    omega4_e2_arm_mfe_pct: float = Field(18.0, ge=5.0, le=200.0)
    omega4_e2_lock_sl_pct: float = Field(9.0, ge=0.5, le=100.0)
    omega4_e2_tier1_arm_mfe_pct: Optional[float] = Field(None, ge=5.0, le=200.0, description="RM1-OMEGA: الطبقة الأولى الاختيارية لقاع الربح E2 (مثلاً +14% يرفع الستوب إلى +6%).")
    omega4_e2_tier1_lock_sl_pct: Optional[float] = Field(None, ge=0.5, le=100.0, description="RM1-OMEGA: مستوى قفل الطبقة الأولى لقاع الربح E2 (مثلاً +6%).")
    omega4_e2_tier3_arm_mfe_pct: Optional[float] = Field(None, ge=5.0, le=200.0, description="RM1-OMEGA V2: الطبقة الثالثة الاختيارية لقاع الربح E2 (مثلاً +20% يرفع الستوب إلى +12%).")
    omega4_e2_tier3_lock_sl_pct: Optional[float] = Field(None, ge=0.5, le=100.0, description="RM1-OMEGA V2: مستوى قفل الطبقة الثالثة لقاع الربح E2 (مثلاً +12%).")
    omega4_rm1_a1_enabled: bool = Field(False, description="RM1-OMEGA: بند A1 (Wilder ADX 1h مغلق < 34 مع صعود 6س > 12% + تبريد SIG_CD 12س).")
    omega4_rm1_a1_adx_max: float = Field(34.0, ge=5.0, le=80.0)
    omega4_rm1_a1_ru6h_min: float = Field(12.0, ge=1.0, le=100.0)
    omega4_rm1_s2_enabled: bool = Field(False, description="RM1-OMEGA: بند S2 (RVOL 1h < 1.30 مع ATR% 1h مغلق > 2.80% — بلا تبريد 0h CD وبلا BAR_B).")
    omega4_rm1_s2_rvol_max: float = Field(1.30, ge=0.1, le=10.0)
    omega4_rm1_s2_atr1h_min: float = Field(2.80, ge=0.2, le=20.0)
    omega4_rm1_v2_rescue_a3_gt0: bool = Field(False, description="RM1-OMEGA V2: وضع إنقاذ الصواريخ لـ H_A3 (تقييد A3 بـ age_ppdd_h > 0.01 لإنقاذ صواريخ كسر PPDD الفوري).")
    omega4_rm1_v2_r2_enabled: bool = Field(False, description="RM1-OMEGA V2: تفعيل دروع الجولة الثانية الخمسة (A1_S05 · A1_S14 · A2_C6 · A4_R2 بتبريد 12س + A2_V5 خام بلا تبريد).")
    omega4_r2_a1_s05_enabled: bool = Field(True, description="RM1-OMEGA V2: بند A1_S05 (تراجع 7 أيام < -8% مع ميل EMA20 4h < +2.5% + CD 12س).")
    omega4_r2_a1_s14_enabled: bool = Field(True, description="RM1-OMEGA V2: بند A1_S14 (ميل ADX 1d لـ 3 أيام < -2.5 مع بُعد EMA20 1h < +4% + CD 12س).")
    omega4_r2_a2_c6_enabled: bool = Field(True, description="RM1-OMEGA V2: بند A2_C6 (ضغط بولينجر 1h <= 7.2% مع تراجع 6س <= -0.75% + CD 12س).")
    omega4_r2_a4_r2_enabled: bool = Field(True, description="RM1-OMEGA V2: بند A4_R2 (بيتكوين 72س < +1% مع ذيل علوي يومي > 20% وصعود 12س < 7% + CD 12س).")
    omega4_r2_a2_v5_enabled: bool = Field(True, description="RM1-OMEGA V2: بند A2_V5 (حجم سيولة 1h <= 0.90× مع صعود 1س <= 1% — خام 0h بلا تبريد).")
    omega4_csl_btc_enabled: bool = Field(False, description="RM1-OMEGA V2: وقف خسارة مشروط قبل TP1 (CSL_BTC05_50: إذا كان عائد BTC 4h عند الدخول > +0.5% والصفقة لم تبلغ +5% MFE وهبطت <= -5%).")
    omega4_csl_btc4h_min: float = Field(0.5, ge=-10.0, le=20.0)
    omega4_csl_max_mfe_pct: float = Field(5.0, ge=0.5, le=30.0)
    omega4_csl_max_pnl_pct: float = Field(-5.0, ge=-30.0, le=-0.5)
    omega4_post_exit_cd_hours: float = Field(0.0, ge=0.0, le=72.0, description="RM1-OMEGA V2: تهدئة ما بعد الخروج (12س) بعد الإغلاق بـ E1 أو CSL_BTC05_50.")
    omega4_scalp_sniper_enabled: bool = Field(False, description="SCALP-OMEGA 3/4 & 5/4 (ARM2 & ARM3): تفعيل دروع الماكرو والسيولة الثلاثة (BTC_NONBULL_R3D50 + BTC_CALM_HIGH_ATR Wilder + LIQ_THIN_DRY) مع تبريد SIG_CD 2س.")
    omega4_fast_sl_cd_enabled: bool = Field(False, description="SCALP-OMEGA 3/4 & 5/4: تفعيل حظر العملة (4س) بعد إغلاق وقف خسارة سريع (<= 60 دقيقة).")
    omega4_fast_sl_max_minutes: float = Field(60.0, ge=1.0, le=1440.0)
    omega4_fast_sl_cd_hours: float = Field(4.0, ge=0.0, le=72.0)
    # ✅ MIN-QV24H-GATE1 + ORDERBOOK-DEPTH-2PCT-GATE1 (معطّلان افتراضياً وقابلان للتبديل والتخصيص):
    quote_vol_gate_enabled: Optional[bool] = Field(
        None,
        description="MIN-QV24H-GATE1: تفعيل/تعطيل شرط السيولة اليومية 24h (False = معطّل حتى مع وجود رقم، True = مفعّل، None = متوافق خلفياً مع min_quote_vol_24h_usd > 0).",
    )
    min_quote_vol_24h_usd: Optional[float] = Field(
        None,
        ge=0.0,
        description="MIN-QV24H-GATE1: الحد الأدنى لحجم التداول المتحرّك خلال 24 ساعة بالدولار (USDT) لحظة الدخول (مثلاً 2,000,000).",
    )
    orderbook_depth_gate_enabled: bool = Field(
        False,
        description="ORDERBOOK-DEPTH-2PCT-GATE1: تفعيل/تعطيل فلتر عمق دفتر الأوامر ±2% (افتراضياً False = معطّل).",
    )
    min_orderbook_depth_2pct_usd: Optional[float] = Field(
        None,
        ge=0.0,
        description="ORDERBOOK-DEPTH-2PCT-GATE1: الحد الأدنى لعمق دفتر الأوامر ±2% بالدولار على كل جانب منفرداً (مثلاً 100,000).",
    )
    # ✅ RSI-3D-1W-GATE1 + TITAN-RSI3D-DUAL + TITAN-OMEGA-DUAL (معطّلات افتراضياً = بت-بت):
    rsi_3d_1w_gate_enabled: bool = Field(
        False,
        description="RSI-3D-1W-GATE1: اشتراط أن يكون RSI(14) 3D الحي اللحظي > 50 (وفوق RSI(14) 1W عند تفعيل rsi_3d_require_gt_1w) لحظة الدخول.",
    )
    rsi_3d_require_gt_1w: bool = Field(
        True,
        description="RSI-3D-GATE: عند True يشترط RSI 3D > RSI 1W (السلوك التاريخي لـ TITAN-RSI3D-DUAL)، وعند False يكتفي بـ RSI(14) 3D > 50 فقط (كما في TITAN-OMEGA-RSI3D و TITAN-OMEGA-DUAL).",
    )
    titan_rsi3d_dual_enabled: bool = Field(
        False,
        description="TITAN-RSI3D-DUAL: تشغيل المركزين المتوازيين داخل استراتيجية واحدة (MACD 3D 6/13/4 > 0 و RSI 3D > 50 & > RSI 1W) ودمجهما في شارت ونتيجة واحدة.",
    )
    titan_omega_dual_enabled: bool = Field(
        False,
        description="TITAN-OMEGA-DUAL: تشغيل المركزين المتوازيين في شارت ونتيجة واحدة: الذراع 1 TITAN-OMEGA_5A (MACD 3D 6/13/4) + الذراع 2 TITAN-OMEGA-RSI3D (RSI(14) 3D > 50 فقط) بتبريد SIG_CD 12س مستقل لكل ذراع.",
    )
    # غير مقروء من أي محرك — يُحفظ كما أُرسل فقط (null عند الغياب)
    max_daily_loss_percent: Optional[float] = Field(None, ge=0.1, le=50.0)

    # إعدادات متقدمة
    enable_short_selling: bool = False
    enable_margin: bool = False
    leverage: float = Field(1.0, ge=1.0, le=10.0)
    require_confirmation: bool = False

    # ✅ EXEC-1M — فريم تنفيذ الشارت (الدخول/الخروج/إدارة المخاطر على شموع
    # أدق حقيقية): None (الافتراضي) = فريم الشارت نفسه بت-بت بلا أي فرق على
    # أي تكوين قائم. "1m" مع شارت 15m: الشارت والدخول/الخروج على شموع
    # الدقيقة الحقيقية، بينما الفيبو والزقزاق وخط ll_high_break وكل بوابات
    # الهيكل تبقى محسوبة على فريم الشارت (15m) وتُسقط سببياً على شموع
    # التنفيذ (بلا أي استشراف — قيمة آخر شريط 15m مكتمل فقط).
    execution_timeframe: Optional[str] = Field(
        None,
        description=(
            "EXEC-1M: فريم التنفيذ الأدق للشارت (مثلاً '1m' مع شارت 15m). "
            "None = فريم الشارت (السلوك التاريخي بت-بت)."
        ),
    )
    # ✅ EXEC-1M — عدد الشموع الخضراء المتتالية (على فريم التنفيذ) المطلوبة
    # لفتح بوابة ll_high_break / استرداد التريلينق — طلب الجولة: شمعتان
    # خضراوان 1m فوق الخط.
    green_confirm_candles: int = Field(
        2,
        ge=1,
        le=20,
        description=(
            "EXEC-1M: عدد شموع فريم التنفيذ الخضراء المتتالية المغلقة فوق "
            "الخط لفتح البوابة (افتراضياً 2 — شمعتان خضراوان)."
        ),
    )

    # ✅ الجولة 42 — التوحيد الكامل: كتلة استراتيجية الخروج داخل المحرك
    # الموحد. غيابها = نفس سلوك المحرك الرئيسي بت-بت (لا شيء يتغير لأي
    # مستخدم حالي). وجودها (ولو {}) = التنفيذ بمحرك الخروج ج41 من داخل
    # نفس /backtest1/run — محرك واحد · حمولة واحدة · مصدر نتائج واحد.
    exit_strategy: Optional[ExitStrategyBlock] = None

    @model_validator(mode="after")
    def zero_fee_policy(self):
        """✅ الجولة 13 — سياسة Zero-Fee الإبادية:
        أي commission_rate أو slippage_percent > 0 يُرفض بـ 422 برسالة عربية صريحة.
        ممنوع أي تجاهل صامت أو إسقاط للحقل مع تطبيق قيمة.
        """
        if self.commission_rate is not None and float(self.commission_rate) > 0.0:
            raise ValueError(
                "النظام يعمل بلا عمولات ولا انزلاق نهائياً (سياسة Zero-Fee). "
                "حقل commission_rate لم يعد مقبولاً بقيمة > 0 — احذفه من الحمولة."
            )
        if self.slippage_percent is not None and float(self.slippage_percent) > 0.0:
            raise ValueError(
                "النظام يعمل بلا عمولات ولا انزلاق نهائياً (سياسة Zero-Fee). "
                "حقل slippage_percent لم يعد مقبولاً بقيمة > 0 — احذفه من الحمولة."
            )
        return self

    @model_validator(mode="after")
    def validate_trailing_stop_mode(self):
        """✅ TRAILMODE1 — نمط خط التريلينق: قيمتان قانونيتان فقط.

        "peak_pct" (التاريخي — النزول نسبة% من أعلى قمة سعرية) أو
        "rise_pct" (النزول نسبة% من إجمالي الارتفاع من الدخول إلى القمة —
        طلب المهندس محمد الحرفي). الغياب/الفراغ ⇒ None ⇒ peak_pct بت-بت.
        أي قيمة أخرى تُرفض بـ422 برسالة عربية صريحة (لا إسقاط صامت لقيمة
        أرسلها المستخدم — نفس سياسة zero-fee الإبادية).
        """
        _m = getattr(self, "trailing_stop_mode", None)
        if _m is None:
            return self
        m = str(_m).strip().lower()
        if m in ("", "none"):
            # يُطبَّع إلى None (غياب) — لا يُبث مفتاح بلا دلالة
            object.__setattr__(self, "trailing_stop_mode", None)
            return self
        if m not in ("peak_pct", "rise_pct"):
            raise ValueError(
                "trailing_stop_mode يقبل \"peak_pct\" (النزول نسبة% من أعلى "
                "قمة سعرية — التاريخي) أو \"rise_pct\" (النزول نسبة% من إجمالي "
                "الارتفاع من سعر الشراء إلى القمة) فقط — القيمة المرسلة: "
                f"{_m!r}")
        object.__setattr__(self, "trailing_stop_mode", m)
        return self

    @model_validator(mode="after")
    def validate_exec_ltf_contract(self):
        """✅ EXEC-1M — عقد فريم التنفيذ الأدق:
        يجب أن يكون قابلاً للتحليل وأدق من فريم الشارت (شموع أدق حقيقية
        للتنفيذ). أي قيمة غير مفهومة أو ليست أدق تُرفض بـ422 برسالة عربية
        صريحة (لا تجاهل صامت لقيمة أرسلها المستخدم — نفس السياسة الإبادية).
        """
        raw = getattr(self, "execution_timeframe", None)
        if raw is None:
            return self
        raw_s = str(raw).strip()
        if not raw_s or raw_s.lower() in ("none", "off", "false", "0", "same", "chart"):
            object.__setattr__(self, "execution_timeframe", None)
            return self
        try:
            from app.services.indicators.overlays_mtf_ema import _parse_resolution
        except Exception as exc:  # pragma: no cover — بيئة ناقصة
            raise ValueError(f"EXEC-1M: تعذر تحليل فريم التنفيذ ({exc})")
        try:
            chart_info = _parse_resolution(str(self.timeframe))
            exec_info = _parse_resolution(raw_s)
        except Exception as exc:
            raise ValueError(
                f"EXEC-1M: execution_timeframe غير مفهوم: {raw_s!r} ({exc})"
            )
        chart_step = chart_info.get("step_ms")
        exec_step = exec_info.get("step_ms")
        if chart_step is None or exec_step is None:
            raise ValueError(
                "EXEC-1M: فريم غير قابل للتحليل — "
                f"chart={self.timeframe!r} exec={raw_s!r}"
            )
        if exec_step >= chart_step:
            raise ValueError(
                f"EXEC-1M: execution_timeframe ({raw_s}) يجب أن يكون أدق من "
                f"فريم الشارت ({self.timeframe}) — الشموع الأدق هي فريم "
                "التنفيذ (الشارت) فقط، والفيبو والزقزاق يبقيان على فريم الشارت."
            )
        object.__setattr__(self, "execution_timeframe", exec_info.get("label") or raw_s)
        return self

    @model_validator(mode="before")
    @classmethod
    def accept_frontend_field_aliases(cls, data: Any) -> Any:
        """توافق العقود مع الفرونت (قبول الحقول البديلة بدل رفض الطلب 422):

        - symbol (str)            → symbols  ([symbol])
        - interval                → timeframe
        - strategy (str|dict)     → strategy_config  (str → {"name": str})
        - commission              → commission_rate
        - capital / balance       → initial_capital
        - name مفقود              → يُولَّد لاحقاً في derive_and_validate_dates
        """
        if not isinstance(data, dict):
            return data
        d = dict(data)

        if "symbols" not in d and d.get("symbol"):
            d["symbols"] = [d["symbol"]] if isinstance(d["symbol"], str) else list(d["symbol"])
        if "timeframe" not in d and d.get("interval"):
            d["timeframe"] = d["interval"]
        if "strategy_config" not in d and d.get("strategy") is not None:
            strategy = d["strategy"]
            if isinstance(strategy, str):
                d["strategy_config"] = {"name": strategy}
            elif isinstance(strategy, dict):
                d["strategy_config"] = strategy
        if "commission_rate" not in d and d.get("commission") is not None:
            commission = d["commission"]
            # يقبل قيمة نسبة (0.001) أو نسبة مئوية (0.1 = 10%؟ لا — نفترض أنها نفس المعنى)
            try:
                commission = float(commission)
                # إن أُرسلت كنسبة مئوية كبيرة (مثل 0.1 تعني 10%؟) — 0.1 كنسبة = 0.1% وهي ضمن الحد
                d["commission_rate"] = commission / 100.0 if commission > 0.05 else commission
            except (TypeError, ValueError):
                pass
        if "initial_capital" not in d and d.get("capital") is not None:
            try:
                d["initial_capital"] = float(d["capital"])
            except (TypeError, ValueError):
                pass
        # ✅ R60 — قبول المرادفات لوضع التراكم (زر الواجهة قد يرسل أي صيغة):
        # compounding / compound / full_capital_compounding / compounding_mode /
        # reinvest_profits — كل قيمة قابلة للتفسير كـ bool تُطبَّع إلى compounding.
        # الطريق الثاني بلا أي تعديل واجهة: position_sizing="compounding"
        # (قيمة القائمة المنسدلة نفسها تفعّل الوضع — تمرّ كما هي عبر
        # «تحميل تشغيلة» وتُطبَّع هنا). الحقل الصريح compounding يعلو فوق
        # الكل: إرساله بـ false مع position_sizing="compounding" يعني false.
        if "compounding" not in d:
            _ps_mode = str(d.get("position_sizing", "") or "").strip().lower()
            if _ps_mode in ("compounding", "compound", "full_capital_compounding"):
                d["compounding"] = True
            else:
                for _alias in ("compound", "full_capital_compounding",
                               "compounding_mode", "reinvest_profits"):
                    if _alias in d:
                        d["compounding"] = d.pop(_alias)
                        break
        _cp = d.get("compounding")
        if isinstance(_cp, str):
            d["compounding"] = _cp.strip().lower() in ("1", "true", "yes", "on", "نعم", "مفعل")
        elif isinstance(_cp, (int, float)) and not isinstance(_cp, bool):
            d["compounding"] = bool(_cp)

        # ✅ R62 — قبول المرادفات لوضع «المراكز المتعددة والرصيد التراكمي»
        # (زر الواجهة قد يرسل أي صيغة): multi_position_compounding /
        # multi_compounding / compound_split / split_compounding — كل قيمة
        # قابلة للتفسير كـ bool تُطبَّع. الطريق الثاني بلا تعديل واجهة:
        # position_sizing="multi_compounding". الحقل الصريح يعلو فوق الكل.
        if "multi_position_compounding" not in d:
            _ps_mode2 = str(d.get("position_sizing", "") or "").strip().lower()
            if _ps_mode2 in ("multi_compounding", "compound_split", "multi_position_compounding"):
                d["multi_position_compounding"] = True
            else:
                for _alias2 in ("multi_compounding", "compound_split",
                                "multi_position", "split_compounding"):
                    if _alias2 in d:
                        d["multi_position_compounding"] = d.pop(_alias2)
                        break
        _mp = d.get("multi_position_compounding")
        if isinstance(_mp, str):
            d["multi_position_compounding"] = _mp.strip().lower() in ("1", "true", "yes", "on", "نعم", "مفعل")
        elif isinstance(_mp, (int, float)) and not isinstance(_mp, bool):
            d["multi_position_compounding"] = bool(_mp)

        # ✅ R70FIX12 — معمّد وضع «المبلغ الثابت بالدولار» للمحرك القياسي:
        # القيمة تُطبَّع رقمياً، والوضع يقبل المرادفات الصريحة فقط
        # (fixed_usd / fixed-dollar / fixed_dollar — تُطبَّع إلى fixed_usd).
        _ps_mode_f12 = str(d.get("position_sizing", "") or "").strip().lower()
        if _ps_mode_f12 in ("fixed-dollar", "fixed_dollar"):
            d["position_sizing"] = "fixed_usd"
            _ps_mode_f12 = "fixed_usd"
        if _ps_mode_f12 == "fixed_usd":
            _usd_f12 = d.get("position_size_usd")
            if isinstance(_usd_f12, str):
                try:
                    _usd_f12 = float(_usd_f12)
                except (TypeError, ValueError):
                    _usd_f12 = None
            elif isinstance(_usd_f12, (int, float)):
                _usd_f12 = float(_usd_f12)
            else:
                _usd_f12 = None
            if _usd_f12 is None:
                raise ValueError(
                    "position_sizing='fixed_usd' يتطلب position_size_usd "
                    "رقمية صالحة ضمن [1..1000000] — أرسل الحقل صراحةً مع الوضع"
                )
            d["position_size_usd"] = _usd_f12
            # التناقض الصريح مرفوض (دلالة العلمين «الحجم يتبع الرصيد» عكس
            # «الحجم ثابت»): أرسل false للعلمين مع الوضع الثابت.
            if d.get("compounding"):
                raise ValueError(
                    "position_sizing='fixed_usd' يناقض compounding=true "
                    "(الثابت لا يتبع الرصيد) — أرسل compounding=false مع الوضع"
                )
            if d.get("multi_position_compounding"):
                raise ValueError(
                    "position_sizing='fixed_usd' يناقض "
                    "multi_position_compounding=true (الثابت لا يتبع الرصيد) — "
                    "أرسل multi_position_compounding=false مع الوضع"
                )
        return d

    @model_validator(mode="after")
    def validate_fixed_usd_sizing_f12(self):
        """✅ R70FIX12 — تحقق دفاعي بعد البناء (يكمّل معمّد الحمولة):

        البناء المباشر (بلا حمولة قاموسية) بوضع fixed_usd بلا مبلغ، أو
        مع علمَي التراكم — يُرفض بنفس عقود المعمّد أعلاه حرفياً.
        """
        _mode_f12 = str(getattr(self, "position_sizing", "") or "").strip().lower()
        if _mode_f12 == "fixed_usd":
            _usd_f12 = getattr(self, "position_size_usd", None)
            if _usd_f12 is None or float(_usd_f12) < 1.0:
                raise ValueError(
                    "position_sizing='fixed_usd' يتطلب position_size_usd "
                    "رقمية صالحة ضمن [1..1000000] — أرسل الحقل صراحةً مع الوضع"
                )
            if bool(getattr(self, "compounding", False)):
                raise ValueError(
                    "position_sizing='fixed_usd' يناقض compounding=true "
                    "(الثابت لا يتبع الرصيد) — أرسل compounding=false مع الوضع"
                )
            if bool(getattr(self, "multi_position_compounding", False)):
                raise ValueError(
                    "position_sizing='fixed_usd' يناقض "
                    "multi_position_compounding=true (الثابت لا يتبع الرصيد) — "
                    "أرسل multi_position_compounding=false مع الوضع"
                )
        return self

    @model_validator(mode="after")
    def derive_and_validate_dates(self):
        """اشتقاق التواريخ من days عند غيابها والتحقق من صحتها + مواءمة التوقيت (14.0)"""
        now = datetime.now(timezone.utc)
        # ✅ 14.0: end_date/start_date يُفسَّران على جدار توقيت المحاذاة المطلوب
        # (مثال Asia/Riyadh: end_date '2026-11-01T00:00:00' بلا منطقة يعني
        # منتصف الليل السعودي = 21:00 UTC — لا منتصف ليل UTC).
        tz_off = timedelta(minutes=int(getattr(self, "tz_offset_minutes", 0) or 0))
        if self.end_date is not None and self.end_date.tzinfo is None:
            self.end_date = (self.end_date - tz_off).replace(tzinfo=timezone.utc)
        if self.start_date is not None and self.start_date.tzinfo is None:
            self.start_date = (self.start_date - tz_off).replace(tzinfo=timezone.utc)
        if not self.name:
            # اسم تلقائي ودود عند غيابه (الفرونت القديم لا يرسله)
            self.name = f"Backtest {self.symbols[0] if self.symbols else 'Unknown'} {self.timeframe} {now.strftime('%Y-%m-%d %H:%M')}"
        if self.end_date is None:
            self.end_date = now
        elif self.end_date.tzinfo is None:
            self.end_date = self.end_date.replace(tzinfo=timezone.utc)
        if self.start_date is None:
            days = self.days if self.days else 30
            self.start_date = self.end_date - timedelta(days=days)
        elif self.start_date.tzinfo is None:
            self.start_date = self.start_date.replace(tzinfo=timezone.utc)
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after start date")
        return self





class MonthlyReturnsStats(BaseModel):
    """إحصائيات العوائد الشهرية"""
    avg_monthly_return: float
    std_monthly_return: float
    best_month: Optional[str] = None
    worst_month: Optional[str] = None
    positive_months: int
    negative_months: int
    consistency_rate: float

class YearlyReturnsStats(BaseModel):
    """إحصائيات العوائد السنوية"""
    avg_yearly_return: float
    std_yearly_return: float
    best_year: Optional[str] = None
    worst_year: Optional[str] = None
    positive_years: int
    max_consecutive_positive: int
    max_consecutive_negative: int

class PnlDistribution(BaseModel):
    """توزيع الربح/الخسارة"""
    mean: float
    median: float
    std: float
    skewness: Optional[float] = None
    kurtosis: Optional[float] = None
    q1: float
    q3: float
    iqr: float
    outliers: Optional[List[float]] = None

class SymbolPerformance(BaseModel):
    """أداء رمز معين"""
    # الأساسية
    total_trades: int
    completed_trades: int
    open_trades: int
    winning_trades: int
    losing_trades: int
    breakeven_trades: int
    
    # الأداء المالي
    gross_profit: float
    gross_loss: float
    net_profit: float
    total_invested: float
    avg_position_size: float
    
    # النسب
    win_rate: float
    profit_factor: Optional[float] = None
    avg_win: float
    avg_loss: float
    avg_rr_ratio: float
    
    # الإحصائيات
    best_trade: float
    worst_trade: float
    avg_pnl: float
    std_pnl: float
    sharpe_ratio: float
    
    # التوقيت
    avg_trade_duration_hours: float
    min_duration: float
    max_duration: float
    
    # المخاطرة
    max_drawdown_percent: float
    volatility_percent: float
    var_95: float
    cvar_95: float
    
    # تحليل متقدم
    expectancy: float
    kelly_criterion: Optional[float] = None
    system_quality_number: float
    
    # تحليل التوزيع (اختياري)
    monthly_distribution: Optional[Dict[str, int]] = None
    hourly_distribution: Optional[Dict[int, int]] = None
    pnl_distribution: Optional[PnlDistribution] = None
    
    # بيانات إضافية للرسم البياني (اختياري)
    _equity_curve: Optional[List[float]] = None
    _drawdown_curve: Optional[List[float]] = None







# class VisualCandle(BaseModel):
#     """شمعة مع جميع بيانات الرسم"""
#     timestamp: datetime
#     open: float
#     high: float
#     low: float
#     close: float
#     volume: float
    
#     # بيانات المؤشرات لهذه الشمعة
#     indicators: Dict[str, Optional[float]] = Field(default_factory=dict)
    
#     # حالة الاستراتيجية عند هذه الشمعة
#     strategy_decision: Optional[str] = None  # "BUY", "SELL", "HOLD"
#     triggered_rules: List[str] = Field(default_factory=list)  # القواعد المنشطة
#     confidence: Optional[float] = None
#     position_state: str = "NEUTRAL"  # "LONG", "SHORT", "NEUTRAL"
    
#     # بيانات الصفقة إذا كانت هذه شمعة دخول/خروج
#     trade_action: Optional[str] = None  # "ENTRY_LONG", "EXIT_LONG", etc.
#     trade_id: Optional[str] = None
#     trade_price: Optional[float] = None
#     trade_size: Optional[float] = None



class VisualCandle(BaseModel):
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    indicators: Dict[str, Optional[ Any]] = {}
    strategy_decision: Optional[str] = None
    triggered_rules: List[str] = []
    confidence: Optional[float] = None
    position_state: str = "NEUTRAL"

    # ✅ الجولة 12 (بند 5-ب.3): رمز الشمعة — يعالج تعارض الرموز في
    # الباك-تست متعدد الرموز (كانت شموع كل الرموز تُدمج بلا وسم
    # فيظهر ملصق الرمز الأول مع بيانات رمز آخر). None للسجلات القديمة.
    symbol: Optional[str] = None
    
    # بيانات الصفقات
    trade_action: Optional[str] = None
    trade_id: Optional[str] = None
    trade_price: Optional[float] = None
    trade_size: Optional[float] = None
    
    # البيانات المالية
    account_balance: Optional[float] = None
    cumulative_pnl: Optional[float] = None
    position_size: Optional[float] = None
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    current_pnl: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    pnl: Optional[float] = None
    pnl_percentage: Optional[float] = None





    volume_bar: Optional[Dict[str, Any]] = None
    climax_point: Optional[Dict[str, Any]] = None
    # ✅ CANDLE-AUDIT1 — تشخيص سبب عدم الدخول/المنع على كل شمعة للعرض في تلميح الشارت
    entry_blockers: Optional[List[str]] = None
    entry_audit_summary: Optional[str] = None
    

class BacktestResult(BaseModel):
    """نتيجة الباك-تيست"""
    # معلومات أساسية
    id: str
    config: BacktestConfig
    execution_time_seconds: float

    visual_candles: List[VisualCandle]  # كل الشموع مع بياناتها
    trade_points: List[Dict[str, Any]]  # نقاط الدخول والخروج المفصلة
    # ✅ الجولة 12.1 (إصلاح 0-أ): Optional[float] — فترة التمهيد (warm-up) بلا قيمة
    # → null في JSON بدل سقوط التحقق كله (كانت List[float] الصارمة ترفض None
    # فتفشل نتيجة الباك-تست كاملة عندما تُضم أعمدة العقد ind_* إلى indicator_data).
    indicator_data: Dict[str, Dict[str, List[Optional[float]]]]  # بيانات جميع المؤشرات
    

    timestamp: datetime = Field(default_factory=datetime.utcnow)
    
    # الأداء العام
    initial_capital: float
    final_capital: float
    total_pnl: float
    total_pnl_percent: float
    annual_return_percent: float
    
    # المقاييس الأساسية
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float

    profit_factor: Optional[float] = None
    expectancy: float
    
    # المخاطرة
    max_drawdown_percent: float
    max_drawdown_duration_days: int
    volatility_annual: float
    var_95: float
    cvar_95: float
    
    # العائد المعدل بالمخاطرة
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    
    # البيانات الخام
    equity_curve: List[float]
    drawdown_curve: List[float]
    monthly_returns: Dict[str, Any]  # يمكن أن تحتوي على إحصائيات
    yearly_returns: Dict[str, Any]   # يمكن أن تحتوي على إحصائيات
    
    # تحليل الصفقات
    avg_winning_trade: float
    avg_losing_trade: float
    largest_winning_trade: float
    largest_losing_trade: float
    avg_trade_duration_hours: float
    
    # ربحية الرموز
    symbols_performance: Dict[str, Dict[str, Any]]  # دعم أنواع متعددة
    
    # الكفاءة
    system_quality_number: float
    kelly_criterion: float
    
    # الحقول الاختيارية
    recovery_factor: Optional[float] = None
    ulcer_index: Optional[float] = None
    raw_data: Optional[Dict[str, Any]] = None

    # ✅ الجولة 12: الشفافية الحسابية الكاملة
    trades: Optional[List[Trade]] = None               # الصفقات نفسها بكل الأعمدة

    # ✅ الجولة 12 (بند 5-ب.3): بيانات الشارت لكل رمز على حدة —
    # {symbol: {"visual_candles": [...], "trade_points": [...]}}
    # يُبنى في نقاط العرض (get/chart-data) من الشموع الموسومة بـ symbol.
    chart_data_by_symbol: Optional[Dict[str, Dict[str, Any]]] = None
    fees_applied: float = 0.0                          # مجموع العمولات الفعلي
    fill_model: str = "next_open"                      # نموذج التنفيذ المطبق فعلاً
    math_audit: Dict[str, Any] = Field(default_factory=dict)  # التدقيق الحسابي الذاتي
    # ✅ R55 — صدى ما طُبّق فعلاً من إعدادات المخاطر (SL/TP/تريلينق/سقف
    # المراكز) — يُبنى من الكونفيق النظيف في math_audit.risk_echo نفسه
    # ويصل للمكتبة والفرونت عبر مهام Celery والمسار الداخلي معاً.
    effective_config: Dict[str, Any] = Field(default_factory=dict)

    # ✅ R74 — أساس النسبة الدقيق (رأس المال المُنشر فعلياً):
    # النسبة الرئيسية total_pnl_percent صارت تُحسب على أقصى رأس مال دخل
    # فعلاً في صفقات مفتوحة في نفس اللحظة (peak deployed) لا على كامل
    # initial_capital — والقيمة القديمة (÷ initial) تبقى مرجعاً صريحاً،
    # وكتلة capital_deployed توثّق الذروة/إجمالي الدخول/الرصيد الخامل.
    total_pnl_percent_on_initial: Optional[float] = None
    capital_deployed: Optional[Dict[str, Any]] = None

    # ✅ B9-T100-GATE1 — رسومات الترند + نقاط الدخول المرفوضة بالبوابة:
    # trend_drawings = {engine, name, spec, params, by_symbol: {sym: {lines,
    # current, events}}} — إحداثيات كل خط ترند وُلد لكل فترة (x/t/y
    # للطرفين + الميل + لحظة الولادة + الإحلال) يرسمها الفرونت اند من
    # chart_data.trend_lines. skipped_entry_points = نقاط دخول رفضتها بوابة
    # التنفيذ (سعر التنفيذ تحت خط الترند-100) — تصل chart_data.skipped_entry_points.
    # كلاهما None عند استراتيجيات بلا trend_fractal/execution_gates
    # (العقد القديم بت-بت — حقول اختيارية بحتة).
    trend_drawings: Optional[Dict[str, Any]] = None
    # ✅ LL-BREAK-GATE1 — بيانات رسم بوابة «تجاوز أدنى قمة (LL)» لشارت الباك-تست:
    # خطوط المقاومة الحمراء وامتداداتها + المناطق الممنوعة/المسموحة + نقاط الاختراق.
    ll_gate_drawings: Optional[Dict[str, Any]] = None
    # ✅ TRAIL-RECLAIM-AUTOBUY1 — بيانات رسم خطوط قفل التريلينق ونقاط الشراء المباشر لشارت الباك-تست
    trailing_reclaim_drawings: Optional[Dict[str, Any]] = None
    skipped_entry_points: Optional[List[Dict[str, Any]]] = None
    # ✅ EXEC-1M — بيانات فريم التنفيذ الأدق (الشارت على الدقيقة): أحداث فتح
    # بوابة ll_high_break بشموع خضراء متتالية (بأوقات/أسعار شموع الدقيقة
    # نفسها) + إحصاءات الإسقاط السببي (شموع التنفيذ مقابل شموع فريم الشارت)
    # + تفعيل دخول الدقيقة لـ s1/s2/s3. None = وضع فريم الشارت التاريخي
    # (بت-بت — لا أي فرق على أي تكوين قائم).
    exec_ltf_drawings: Optional[Dict[str, Any]] = None
    # ✅ MTF-STRUCT1 — إحداثيات الزقزاق + الفيبو الكاملة (15m/1m) جاهزة للرسم على شارت الباك-تست
    structure_drawings: Optional[Dict[str, Any]] = None
    # ✅ LMR-GATES1 — قسم بوابة MACD الحية (3D فوق 1D) + RSI الحية فوق 50
    # (صدى المعاملات + وضع الإسقاط الحي + أحداث العبور الصعودي + فترات فتح
    # البوابة + مصدر الإحماء لكل رمز) — يصل إلى chart_data.lmr_gates.
    # None عند استراتيجيات بلا lmr_gates (بت-بت مع السابق).
    lmr_drawings: Optional[Dict[str, Any]] = None
    # ✅ MACD-MATRIX-RULES1 — ميتاداتا مصفوفة الماكدات الـ 26 وقواعدها لكل رمز — يصل إلى chart_data.macd_matrix.
    macd_matrix_drawings: Optional[Dict[str, Any]] = None

    @field_validator('equity_curve', 'drawdown_curve', mode='before')
    @classmethod
    def convert_numpy_floats(cls, v):
        """تحويل numpy floats إلى Python floats"""
        if isinstance(v, list):
            return [float(x) if isinstance(x, (np.float32, np.float64, np.int32, np.int64)) else x for x in v]
        return v
    
    @field_validator('monthly_returns', 'yearly_returns', 'symbols_performance', mode='before')
    @classmethod
    def convert_numpy_in_dicts(cls, v):
        """تحويل numpy types في القواميس"""
        if isinstance(v, dict):
            return cls._recursive_convert(v)
        return v
    
    @classmethod
    def _recursive_convert(cls, obj):
        """تحويل متكرر للأنواع numpy"""
        if isinstance(obj, dict):
            return {k: cls._recursive_convert(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [cls._recursive_convert(item) for item in obj]
        elif isinstance(obj, (np.float32, np.float64)):
            return float(obj)
        elif isinstance(obj, (np.int32, np.int64)):
            return int(obj)
        else:
            return obj

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {
            datetime: lambda v: v.isoformat(),
            np.float64: lambda v: float(v) if not np.isnan(v) else None,
            np.float32: lambda v: float(v) if not np.isnan(v) else None,
            np.int64: lambda v: int(v),
            np.int32: lambda v: int(v),
        }


class OptimizationResult(BaseModel):
    """نتيجة تحسين المعاملات"""
    parameter_sets: List[Dict[str, Any]]
    results: List[BacktestResult]
    best_parameters: Dict[str, Any]
    best_result: BacktestResult
    optimization_metrics: Dict[str, Any]