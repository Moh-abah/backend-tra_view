# app\services\strategy\schemas.py
from typing import Dict, List, Any, Optional, Union, Literal
from pydantic import BaseModel, Field, field_validator, validator, model_validator
from enum import Enum
from datetime import datetime
from app.services.indicators.base import IndicatorConfig, IndicatorType

class ConditionType(str, Enum):
    """أنواع شروط الدخول والخروج"""
    INDICATOR_VALUE = "indicator_value"          # قيمة مؤشر
    INDICATOR_CROSSOVER = "indicator_crossover"  # تقاطع مؤشرين
    PRICE_CROSSOVER = "price_crossover"          # تقاطع سعر مع مؤشر
    VOLUME_CONDITION = "volume_condition"        # شرط حجم
    TIME_CONDITION = "time_condition"            # شرط زمني
    LOGICAL_AND = "logical_and"                  # AND منطقي
    LOGICAL_OR = "logical_or"                    # OR منطقي
    LOGICAL_NOT = "logical_not"                  # NOT منطقي

class Operator(str, Enum):
    """المعاملات الرياضية للشروط"""
    GREATER_THAN = ">"
    GREATER_THAN_EQUAL = ">="
    LESS_THAN = "<"
    LESS_THAN_EQUAL = "<="
    EQUAL = "=="
    NOT_EQUAL = "!="
    CROSSOVER_ABOVE = "cross_above"
    CROSSOVER_BELOW = "cross_below"
    TOUCHES = "touches"               
class PositionSide(str, Enum):
    """جهة المركز"""
    LONG = "long"
    SHORT = "short"
    BOTH = "both"

class Condition(BaseModel):
    """شرط فردي"""
    type: ConditionType
    operator: Operator
    left_value: Union[str, float]  # يمكن أن يكون اسم مؤشر أو قيمة رقمية
    right_value: Union[str, float]
    timeframe: Optional[str] = None  # إطار زمني محدد للشرط
    # ✅ PASS-IF-MISSING1 — عند True: إذا لم يتكوّن/يتهيّأ أحد طرفي الشرط بعد
    # (مثل EMA(1500) أثناء فترة الإحماء الأولى للعملة → None/NaN)، يمرّ الشرط
    # بـ True (لا يمنع الدخول)، وبمجرد تكوّن القيمة يُطبَّق الشرط بصرامة.
    # الافتراضي False (توافق خلفي كامل بت-بت مع كل الاستراتيجيات القائمة).
    pass_if_missing: bool = False
    
    @field_validator('left_value', 'right_value')
    def validate_values(cls, v, info):
        if isinstance(v, str) and v.startswith('indicator:'):
            # التحقق من صيغة المؤشر: indicator:rsi أو indicator:macd.signal
            indicator_name = v.split(':')[1]
            if '.' in indicator_name:
                main, sub = indicator_name.split('.')
                # يمكن إضافة تحقق إضافي هنا
        return v

class CompositeCondition(BaseModel):
    """شرط مركب (AND/OR)

    ✅ إصلاح: كان النوع Literal["and","or"] فقط بينما كل الاستراتيجيات المدمجة
    والمقيّم (conditions.py) يستخدمون "logical_and"/"logical_or" — فتفشل
    كل استراتيجيات النظام المدمجة في التحقق! نقبل الصيغتين ونوحّدها داخلياً.

    ✅ الجولة 12: نقبل أيضاً الشكل {"type":"composite","logic":"and|or"}
    (نعيد تعيينه للشكل الصحيح مع تحذير)، وأي شكل آخر غير معروف يُرفض برسالة
    عربية واضحة بدل 0 صفقات صامتة في المحرك.
    """
    type: Literal["and", "or", "logical_and", "logical_or"]
    conditions: List[Union['CompositeCondition', Condition]]

    @model_validator(mode='before')
    @classmethod
    def accept_composite_shape(cls, data: Any) -> Any:
        """الجولة 12: شكل composite/logic → يُوحَّد؛ أي شكل آخر → خطأ واضح."""
        if isinstance(data, dict):
            t = str(data.get("type", "") or "").strip().lower()
            if t == "composite":
                logic = str(data.get("logic", "") or "").strip().lower()
                if logic in ("and", "logical_and", "or", "logical_or"):
                    d = dict(data)
                    d["type"] = "and" if logic in ("and", "logical_and") else "or"
                    import logging as _logging
                    _logging.getLogger(__name__).warning(
                        "شكل شرط مركّب قديم {type:'composite', logic:'%s'} — تم توحيده تلقائياً إلى {'type':'%s'}. "
                        "استخدم الشكل الصحيح: {\"type\": \"and\"|\"or\", \"conditions\":[...]}",
                        logic, d["type"],
                    )
                    return d
                raise ValueError(
                    "شكل شرط مركّب غير معروف: type='composite' بدون logic صالح "
                    f"(logic='{logic}') — الصيغة الصحيحة: "
                    '{"type": "and" | "or", "conditions": [...]} — وليس '
                    '{"type": "composite", "logic": "..."}'
                )
        return data

    @validator('conditions')
    def validate_conditions(cls, v):
        if len(v) < 2:
            raise ValueError("Composite conditions must have at least 2 sub-conditions")
        return v

    @field_validator('type', mode='before')
    @classmethod
    def normalize_logical_type(cls, v):
        """توحيد logical_and→and و logical_or→or (نفس دلالات المقيّم)"""
        if v == "logical_and":
            return "and"
        if v == "logical_or":
            return "or"
        return v

class EntryRule(BaseModel):
    """قاعدة دخول"""
    name: str
    condition: Union[Condition, CompositeCondition]
    position_side: PositionSide = PositionSide.LONG
    weight: float = Field(1.0, ge=0.0, le=1.0)  # وزن القاعدة في اتخاذ القرار
    enabled: bool = True

class ExitRule(BaseModel):
    """قاعدة خروج"""
    name: str
    condition: Union[Condition, CompositeCondition]
    exit_type: Literal["stop_loss", "take_profit", "trailing_stop", "signal_exit"]
    value: Optional[float] = None  # قيمة للوقف أو جني الأرباح
    enabled: bool = True
    # ✅ ZONE-EXIT-ARM1 — بوابة «تفعيل شرط الخروج بعد ربح X%»:
    # None / 0 / "off" / "false" / أي قيمة غير موجبة ⇒ البوابة معطّلة والسلوك
    # التاريخي بت-بت (لا مساس إطلاقاً). رقم > 0 (مثل 5 أو 10) ⇒ هذه القاعدة
    # لا تُطلق إشارة خروج حتى يصعد السعر X% على الأقل فوق سعر الدخول منذ فتح
    # الصفقة (LONG: أقصى قمة شمعة منذ الدخول ≥ دخول×(1+X/100) — SHORT: أدنى
    # قاع ≤ دخول×(1−X/100)). بعد التفعيل تبقى القاعدة مفعّلة حتى إغلاق الصفقة
    # (Latch)، وما لم يتحقق X% تبقى الصفقة بيد بقية مخارج النظام (SL/TP/
    # الانعكاس/نهاية البيانات) — قرار صاحب القرار حرفياً.
    arm_after_gain_pct: Optional[float] = Field(
        None, ge=0.0, le=10000.0,
        description="ZONE-EXIT-ARM1: تعطيل هذه القاعدة حتى صعود السعر X% فوق "
                    "سعر الدخول. None/0 = معطّل (السلوك التاريخي).",
    )
    # ✅ SMART-EXIT1 — علم «إغلاق الخاسر فقط» (طلب صاحب القرار: النظام
    # الذكي يطلع من الصفقات الخاسرة): عند True تُغلق هذه القاعدة المراكز
    # الخاسرة عند سعر التنفيذ فقط (الرابحة تركب). افتراضياً False ⇒ دلالات
    # الإغلاق الكامل كما كانت بت-بت — لا يتغير شيء في أي تكوين قائم.
    only_losing_positions: bool = False

    @field_validator('arm_after_gain_pct', mode='before')
    @classmethod
    def _normalize_arm_after_gain_pct(cls, v):
        """تطبيع دفاعي لقيمة البوابة (نفس فلسفة التطبيع في overlays_zone_exit_mtf):
        أرقام كنصوص تُقبل، والقيم المعطِّلة الصريحة («off»/«false»/«none»/«-»/
        فراغ/bool/NaN/غير رقمي/≤0) كلها ⇒ None = بوابة معطّلة بت-بت."""
        import math as _math
        if v is None:
            return None
        if isinstance(v, bool):
            return None
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("", "off", "none", "false", "disabled", "disable", "no", "-"):
                return None
            try:
                v = float(s)
            except ValueError:
                return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if _math.isnan(f) or _math.isinf(f):
            return None
        return f if f > 0.0 else None

class FilterRule(BaseModel):
    """قاعدة فلترة"""
    name: str
    condition: Union[Condition, CompositeCondition]
    action: Literal["allow", "block", "delay"]
    enabled: bool = True
    metadata: Optional[Dict[str, Any]] = None

    @field_validator('metadata', mode='before')
    @classmethod
    def ensure_metadata(cls, v):
        """تأكد أن metadata تكون dict إذا كانت None"""
        return v or {}

class RiskManagement(BaseModel):
    """إدارة المخاطر"""
    stop_loss_percentage: float = Field(2.0, ge=0.1, le=50.0)
    take_profit_percentage: float = Field(4.0, ge=0.1, le=100.0)
    trailing_stop_percentage: float = Field(1.0, ge=0.1, le=10.0)
    max_position_size: float = Field(0.1, ge=0.01, le=1.0)  # نسبة من رأس المال
    max_daily_loss: float = Field(5.0, ge=0.1, le=50.0)    # نسبة مئوية
    max_concurrent_positions: int = Field(3, ge=1, le=10)

class StrategyConfig(BaseModel):
    """تكوين الإستراتيجية الكامل"""
    # معلومات أساسية
    name: str
    version: str = "1.0.0"
    description: Optional[str] = None
    author: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    
    # إعدادات التداول
    base_timeframe: str = "1h"  # الإطار الزمني الأساسي
    allowed_timeframes: List[str] = ["1h", "4h", "1d"]
    position_side: PositionSide = PositionSide.LONG
    initial_capital: float = 10000.0
    # ✅ الجولة 13 — إبادة العمولة (سياسة Zero-Fee):
    # الحقل deprecated للتوافق الخلفي فقط — غيابه أو 0 يُقبل بصمت،
    # وأي قيمة > 0 تُرفض بـ 422 برسالة عربية صريحة (بدون أي تطبيق صامت).
    commission_rate: float = Field(
        0.0, ge=0.0,
        deprecated=True,
        description="DEPRECATED (سياسة Zero-Fee): النظام يعمل بلا عمولات نهائياً. أي قيمة > 0 تُرفض بـ 422 — احذف الحقل من الحمولة.",
        json_schema_extra={"deprecated": True},
    )
    
    # المؤشرات المستخدمة
    indicators: List[IndicatorConfig] = Field(default_factory=list)
    
    # قواعد التداول
    entry_rules: List[EntryRule] = Field(default_factory=list)
    exit_rules: List[ExitRule] = Field(default_factory=list)
    filter_rules: List[FilterRule] = Field(default_factory=list)
    
    # إدارة المخاطر
    risk_management: RiskManagement = Field(default_factory=RiskManagement)
    
    # إعدادات متقدمة
    require_confirmation: bool = False  # هل تحتاج تأكيد من إطار زمني أعلى؟
    confirmation_timeframe: Optional[str] = None
    max_signals_per_day: Optional[int] = None
    
    # @validator('indicators')
    # def validate_indicators(cls, v):
    #     """التحقق من عدم وجود تعارض في أسماء المؤشرات"""
    #     names = [ind.name for ind in v]
    #     if len(names) != len(set(names)):
    #         raise ValueError("Duplicate indicator names found")
    #     return v
    
    @model_validator(mode="after")
    def zero_fee_policy(self):
        """✅ الجولة 13 — سياسة Zero-Fee الإبادية (نفس عقد BacktestConfig):
        أي commission_rate > 0 يُرفض بـ 422 برسالة عربية صريحة.
        """
        if self.commission_rate is not None and float(self.commission_rate) > 0.0:
            raise ValueError(
                "النظام يعمل بلا عمولات ولا انزلاق نهائياً (سياسة Zero-Fee). "
                "حقل commission_rate لم يعد مقبولاً بقيمة > 0 — احذفه من الحمولة."
            )
        return self

    @validator('indicators')
    def validate_indicators(cls, v):
        """التحقق من عدم وجود تعارض (IDs must be unique, Names only need uniqueness if ID is missing)."""
        # 1. Check ID uniqueness
        ids = [ind.id for ind in v if ind.id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate indicator IDs found. IDs must be unique.")
        
        # 2. Check Name uniqueness for items WITHOUT IDs (Legacy/Standard support)
        names_without_ids = [ind.name for ind in v if ind.id is None]
        if len(names_without_ids) != len(set(names_without_ids)):
            raise ValueError(
                "Duplicate indicator names found for indicators without IDs. "
                "Please use 'id' field if you want multiple instances of the same indicator."
            )
        return v
    @validator('entry_rules')
    def validate_entry_rules(cls, v, values):
        """التحقق من وجود قواعد دخول"""
        if not v:
            raise ValueError("At least one entry rule is required")
        
        # التحقق من أن مجموع الأوزان لا يتجاوز 1.0
        total_weight = sum(rule.weight for rule in v if rule.enabled)
        if total_weight > 1.0:
            raise ValueError(f"Total weight of entry rules ({total_weight}) exceeds 1.0")
        
        return v

class StrategyMetadata(BaseModel):
    """بيانات وصفية للإستراتيجية"""
    id: str  # معرف فريد
    name: str
    version: str
    description: Optional[str]
    performance_score: float = 0.0
    last_backtest_date: Optional[datetime] = None
    is_active: bool = True
    tags: List[str] = Field(default_factory=list)