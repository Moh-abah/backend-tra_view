

import logging
import numpy as np
import pandas as pd
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timedelta
import uuid
import warnings

# محرك الاستراتيجية (decision engine) الذي ينفذه هذا المحرك
from app.services.strategy.strategy_engine1 import StrategyEngine, Decision, DecisionAction

# الـ Schemas والخدمات المساعدة
from app.backtest.schemas import BacktestConfig, BacktestResult, Trade, VisualCandle
from app.services.data_service import DataService
from app.services.strategy.schemas import StrategyConfig as StrategyConfigSchema
from app.backtest.metrics import PerformanceMetrics

warnings.filterwarnings('ignore')

logger = logging.getLogger(__name__)

# حدود قصوى للحفاظ على زمن تشغيل معقول (Runtime bounds)
MAX_WALK_FORWARD_WINDOWS = 20
MAX_MONTE_CARLO_SIMULATIONS = 500

# ✅ SPLIT-TP1 — إبسلون الكمية (لا بيع كسري هامشي)
_EPS_SIZE = 1e-12


def _normalize_split_tp_levels(config: "BacktestConfig") -> List[Dict[str, float]]:
    """✅ SPLIT-TP1 — تطبيع مستويات «التيك بروفت المقسم» من التكوين.

    take_profit_splits: [{gain_percent, size_percent}, ...] — كل مستوى عند
    لمس السعر ربح gain% فوق سعر الدخول (LONG) / هبوطه تحته (SHORT) تُباع
    size% من الكمية الأصلية عند سعر المستوى بالضبط (نفس دلالات لمسة
    الشمعة في التيبي الكامل — high >= tp).

    • غياب الحقل / قائمة فارغة ⇒ [] (الميزة معطلة — السلوك بت-بت).
    • المستويات تُرتب تصاعدياً حسب gain (مستوى أعلى لا يُشترط لمسُه قبله).
    • مجموع الأحجام > 100% يُرفض مسبقاً في schemas (422 عند الطلب) —
      وهنا دفاعياً: كل جني يُقصّ إلى المتبقي المتاح (لا بيع فوق الكمية).
    """
    raw = getattr(config, "take_profit_splits", None)
    if not raw:
        return []
    levels: List[Dict[str, float]] = []
    for it in raw:
        if isinstance(it, dict):
            g = it.get("gain_percent")
            s = it.get("size_percent")
        else:
            g = getattr(it, "gain_percent", None)
            s = getattr(it, "size_percent", None)
        try:
            gf = float(g)
            sf = float(s)
        except (TypeError, ValueError):
            continue
        if gf > 0.0 and sf > 0.0:
            levels.append({"gain": gf, "size_pct": sf})
    levels.sort(key=lambda l: l["gain"])
    return levels


def _tp_step_sl_price(
    direction: str,
    entry_price: float,
    split_tp_levels: List[Dict[str, float]],
    pending_count: int,
) -> Optional[float]:
    """✅ TP-STEP-SL1 — سعر ستوب الدرج المرن لأي عدد من الأهداف المقسمة.
    - قبل TP1 (hits=0): None
    - بعد TP1 (hits=1): entry_price (0% حرفياً)
    - بعد TPk (hits=k >= 2): مستوى الهدف TP(k-1) تلقائياً.
    """
    total = len(split_tp_levels)
    if total == 0 or entry_price <= 0.0:
        return None
    hits = total - int(pending_count)
    if hits <= 0:
        return None
    gain_pct = 0.0 if hits == 1 else float(split_tp_levels[min(hits - 2, total - 1)]["gain"])
    if direction == "LONG":
        return entry_price * (1.0 + gain_pct / 100.0)
    return entry_price * (1.0 - gain_pct / 100.0)


def _normalize_dca_rebuy_drops(config: "BacktestConfig") -> List[float]:
    """✅ R9-DCA — تطبيع نسب «تعزيزات الشراء عند الهبوط» من التكوين.

    dca_rebuy_drops_pct: [2.0, 4.5, ...] — نسب هبوط ٪ من سعر الدخول الأول؛
    لمس الشمعة (اللمّة) تحت الزناد تفتح شراءً تعزيزياً بنفس القيمة الاسمية
    (USD) للشراء الأول (بنية 1:1:1 — نفس دلالات محرك الخروج ج41:
    «شراء ثانٍ بنفس الحجم»). الزناد الثاني الأعمق لا يُلمس إلا بعد الأول.

    • غياب الحقل / قائمة فارغة ⇒ [] (الميزة معطلة — السلوك بت-بت).
    • schemas ترفض غير التصاعدي 422 مسبقاً — وهنا دفاعياً: غير التصاعدي
      يُهمل (لن يصل عملياً).
    """
    raw = getattr(config, "dca_rebuy_drops_pct", None)
    if not raw:
        return []
    drops: List[float] = []
    for v in raw:
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if 0.0 < fv < 100.0:
            drops.append(fv)
    if any(drops[i] <= drops[i - 1] for i in range(1, len(drops))):
        return []
    return drops


def _normalize_structure_split_rules(config: "BacktestConfig") -> List[Dict[str, Any]]:
    """✅ SPLIT-ZZ1 — تطبيع قواعد «الخروج المقسم بانعكاس هيكل الزقزاق».

    structure_split_exits: [{resolution, length, size_percent, enabled}, ...] —
    كل قاعدة تحسب انعكاس هيكل الزقزاق (LL+LH) على فريمها (same = فريم
    الشارت · فريم أدق (بيانات حقيقية) · فريم أعلى (تجميع صاعد)) وعند كل
    انعكاس أثناء فتح الصفقة تُباع size% من الكمية الأصلية عند open
    الشمعة التالية (Next-Open — نفس دلالات exit_rules).

    • غياب الحقل / قائمة فارغة / قواعد كلها enabled=false ⇒ [] (الميزة
      معطلة — السلوك بت-بت، لا مفتاح يُبث في risk_echo إطلاقاً).
    • length الغائب ⇒ 100. length < 2 ⇒ 2 (دفاعي).
    • القواعد المعطّلة (enabled=false) تُحذف هنا (محايدة كأنها غير موجودة).
    """
    raw = getattr(config, "structure_split_exits", None)
    if not raw:
        return []
    rules: List[Dict[str, Any]] = []
    for it in raw:
        if isinstance(it, dict):
            res = it.get("resolution")
            size = it.get("size_percent")
            ln = it.get("length")
            en = it.get("enabled", True)
            nm = it.get("name")
        else:
            res = getattr(it, "resolution", None)
            size = getattr(it, "size_percent", None)
            ln = getattr(it, "length", None)
            en = getattr(it, "enabled", True)
            nm = getattr(it, "name", None)
        if en is False:
            continue
        try:
            sf = float(size)
        except (TypeError, ValueError):
            continue
        if not (sf > 0.0):
            continue
        try:
            res_s = str(res or "same").strip().lower() or "same"
        except Exception:  # noqa: BLE001 — تطبيع عرَضي
            res_s = "same"
        try:
            ln_i = int(ln) if ln is not None else 100
        except (TypeError, ValueError):
            ln_i = 100
        if ln_i < 2:
            ln_i = 2
        rules.append({
            "resolution": res_s,
            "length": ln_i,
            "size_pct": sf,
            "name": (str(nm) if nm else None),
        })
    return rules


def _resolve_risk_fraction(config: "BacktestConfig") -> float:
    """✅ R58 — توحيد دلالات حجم المركز بين الواجهة والمحرك.

    البلاغ الحي (#10000042 — سولانا): الواجهة ترسل position_size_percent=1
    بمعنى «1%» بينما المحرك كان يضرب القيمة مباشرة ككسر ⇒ 1.0 = 100% من
    الرصيد لكل مركز (أول صفقة: 300$ بالضبط من رأس مال 300$، ومع
    max_positions=3 صارت رافعة خفية 3x ⇒ Drawdown 256% وأحجام سالبة).

    العقد الجديد الموحّد (نفس منطق SL/TP الذي يقبل نسبة مئوية 49 = 49%):
      • position_sizing="percentage" ⇒ القيمة نسبة مئوية حقيقية:
          1 = 1% ، 50 = 50% ، 100 = كامل الرصيد.
      • أي وضع آخر (fixed/افتراضي) ⇒ يبقى الكسر التاريخي (1.0 = 100%)
        بت-بت — فلا يتغير أي سلوك قديم غير الواجهة.
    القيمة تُقصّ نهائياً إلى [0, 1] (لا يمكن للحجم أن يتجاوز الرصيد أو يكون سالباً).

    ✅ R60 — وضع «رأس المال الكامل والربح التزايدي» (compounding):
      طلب المستخدم الحرفي: زر تفعيل يجعل كل صفقة تدخل بكامل الرصيد
    الجاري (رأس المال + كل الأرباح المتراكمة) — الصفقة الأولى 100$،
    ربحها 15$ ⇒ التالية تدخل بـ115$ وهكذا (نمط التشغيلة التاريخية
    #10000010: +804.77%). عند التفعيل: الكسر = 1.0 دائماً مهما كان
    position_size_percent، ومركز مفتوح واحد فقط (max_concurrent=1).
    """
    # ✅ R62 — المراكز المتعددة التراكمية تعلو فوق R60: كل مركز جديد
    # بحجم الرصيد الجاري ÷ عدد المراكز (يتجدد مع كل إقفال ربحاً أو خسارة).
    _multi_n = _multi_position_compounding_enabled(config)
    if _multi_n is not None:
        return 1.0 / float(_multi_n)
    # ✅ R60 — التراكم يعلو فوق كل دلالات الحجم الأخرى
    if bool(getattr(config, "compounding", False)):
        return 1.0
    try:
        _v = float(getattr(config, "position_size_percent", 0.0) or 0.0)
    except (TypeError, ValueError):
        _v = 0.0
    _mode = str(getattr(config, "position_sizing", "") or "").strip().lower()
    _frac = (_v / 100.0) if _mode == "percentage" else _v
    if _frac < 0.0:
        _frac = 0.0
    if _frac > 1.0:
        _frac = 1.0
    return _frac


def _compounding_enabled(config: "BacktestConfig") -> bool:
    """✅ R60 — هل وضع «رأس المال الكامل والربح التزايدي» مفعّل؟

    دالة واحدة مصدر الحقيقة — يستخدمها محلل الكسر وسقف المراكز
    وصدى المخاطر حتى يظل الثلاثة متطابقين دائماً بلا انحراف.
    """
    try:
        return bool(getattr(config, "compounding", False))
    except Exception:  # noqa: BLE001 — القراءة الدفاعية لا تنكسر أبداً
        return False


def _multi_position_compounding_enabled(config: "BacktestConfig") -> "int | None":
    """✅ R62 — هل وضع «المراكز المتعددة والرصيد التراكمي» مفعّل؟

    يعيد عدد الخانات الفعّال (1..10) أو None إن كان معطلاً.
    دالة واحدة مصدر الحقيقة — يستخدمها محلل الكسر وسقف المراكز
    وصدى المخاطر حتى يظل الثلاثة متطابقين دائماً بلا انحراف.
    الوضع يعلو فوق R60 عند تفعيلهما معاً (طلب المستخدم الحرفي:
    الأرباح تعود للرصيد وتشارك في الصفقات التالية مع تعدد المراكز).
    """
    try:
        _on = bool(getattr(config, "multi_position_compounding", False))
    except Exception:  # noqa: BLE001 — القراءة الدفاعية لا تنكسر أبداً
        return None
    if not _on:
        return None
    try:
        _n = int(getattr(config, "max_positions", 0) or 0)
    except (TypeError, ValueError):
        _n = 0
    if _n < 1:
        _n = 1
    if _n > 100:  # ✅ R74 — السقف مُمدَّد من 10 إلى 100
        _n = 100
    return _n


def _fixed_usd_amount_f12(config: "BacktestConfig") -> Optional[float]:
    """✅ R70FIX12 — محلّل وضع «المبلغ الثابت بالدولار» (مصدر وحيد للحقيقة).

    الوضع يُقرأ حرفياً من جذر الكونفيق: position_sizing='fixed_usd' +
    position_size_usd رقمية صالحة ⇒ تُعاد القيمة الثابتة (كل دخول أساسي
    أو إضافي 2..N بقيمتها حرفياً — بلا أي تراكم)، وإلا ⇒ None والسلوك
    التاريخي (الرصيد × الكسر) بت-بت كما كان دائماً. التحقق الصارم
    (المبلغ مطلوب والعلمان التراكميان مرفوضان مع الوضع) يعقده المعمّد
    في schemas — هذه القراءة دفاعية فقط (سقف 422 لا يصل إليها أبداً).
    """
    try:
        _mode_f12 = str(getattr(config, "position_sizing", "") or "").strip().lower()
    except Exception:  # noqa: BLE001 — القراءة الدفاعية لا تنكسر أبداً
        return None
    if _mode_f12 != "fixed_usd":
        return None
    try:
        _v_f12 = float(getattr(config, "position_size_usd", None))
    except (TypeError, ValueError):
        return None
    if _v_f12 < 1.0:
        return None
    return _v_f12


def _trail_stop_mode(config: "BacktestConfig") -> Optional[str]:
    """✅ TRAILMODE1 — نمط حساب خط التريلينق (عزل نظيف).

    بلا بث للحقل (None — كل الحمولات القائمة بت-بت) ⇒ "peak_pct"
    التاريخي: النزول نسبة% من أعلى قمة سعرية نفسها.
    "rise_pct" (طلب المهندس محمد الحرفي 2026-11-20: «احسب من سعر
    الشراء الى اعلى قمه، اذا نزل 15% من اجمالي هذا الارتفاع فهذا
    يعتبر ستوب تريلينق»): النزول نسبة% من إجمالي الارتفاع من سعر
    الشراء إلى أعلى قمة. التحقق من القيمة يحدث في schemas (422).
    """
    _m = getattr(config, "trailing_stop_mode", None)
    if _m is None:
        return None
    m = str(_m).strip().lower()
    if m in ("", "none"):
        return None
    return m


def _trail_stop_level(mode: Optional[str], peak: float, entry: float,
                      frac: float, direction: str) -> float:
    """✅ TRAILMODE1 — خط التريلينق حرفيًا (دالة واحدة يختبرها البطارية).

    peak_pct (التاريخي — بت-بت عند غياب النمط):
      LONG : level = peak × (1 − frac)   — النزول نسبة% من أعلى قمة سعرية
      SHORT: level = peak × (1 + frac)
    rise_pct (النزول من إجمالي الارتفاع من الدخول إلى القمة):
      LONG : level = peak − frac × (peak − entry)
      SHORT: level = peak + frac × (entry − peak)   (القمة = أدنى قاع)
      كلاهما يلتقي في نفس العبارة الجبرية: (1−frac)·peak + frac·entry،
      فتظل الدلالة واحدة: «يوقف بعد التنازل عن frac من الربح المُحرز».
      حال الارتفاع صفر (peak = entry) ⇒ الخط عند سعر الدخول نفسه
      (حماية التعادل — الخروج عند الإغلاق تحت الدخول قبل أي ارتفاع).
    """
    if mode == "rise_pct":
        return (1.0 - frac) * peak + frac * entry
    if direction == "LONG":
        return peak * (1.0 - frac)
    return peak * (1.0 + frac)


# ---------------------------------------------------------------------------
# ✅ TRF-CONFLUENCE1 — بوابة تزامن الاختراقات (طلب صاحب القرار):
# «خطوط ممتدة تربط القمم العلوية والقيعان السفلية 50/100/200/350 + تزامن
#  اختراقها مع اختراق خط قمة أدنى قاع (LL) وخط كسر التريلينق (إن وُجد)
#  تزامنًا مع تجاوز خط فيبو 61 — وشرط يتناسق مع تجاوز خطوط الترند
#  الفركتالية الأهم فالأهم».
#
# العقد (كل الحقول قالبية — لا أرقام داخل المنطق):
#   window_bars      : نافذة التزامن (شموع قاعدة 1m — افتراضي 240 = 4 ساعات)
#   trf_periods      : فترات خطوط الترند الفركتالية مرتبة الأهم فالأهم
#                      (الأول = الأهم — افتراضي [350, 200, 100, 50])
#   trf_min_rank     : أقل رتبة أهمية مقبولة: 1 = فقط الأهم (350) يُعتمد،
#                      2 = 350 أو 200، ... N = أي خط (افتراضي 1 — الأهم
#                      فالأهم الصارم)
#   trf_event        : حدث الاختراق المعتمد (افتراضي cross_upper_up =
#                      اختراق الخط العلوي صاعدًا)
#   require_ll_break : اشتراط حدث كسر خط LL داخل النافذة (افتراضي True)
#   ll_break_column  : عمود حدث كسر LL (يُحل تلقائيًا إن غاب)
#   require_fib61_cross : اشتراط عبور فيبو 0.618 صعودًا داخل النافذة
#                      (افتراضي True)
#   fib61_column     : عمود قيمة خط فيبو 0.618 (يُحل تلقائيًا إن غاب)
#   trailing_break   : "optional" (افتراضي — يُحتسب تأكيدًا إن وُجد داخل
#                      النافذة بلا اشتراط) | "required" | "off"
#   تحقق مُصدّر بعقد أمان: أسماء الأعمدة الرمزية تُحل من أعمدة المحرك
#   الفعلية (ind_zzfetqe_ll_gate_break/ind_zzfetq_ll_gate_break و
#   ind_zzfetq_level_0618/ind_zzfet_level_0618).
# ---------------------------------------------------------------------------
def _norm_conf_gate_cfg(raw: Dict[str, Any]) -> Dict[str, Any]:
    """تطبيع إعدادات بوابة التزامن — قالبية بالكامل بلا أرقام داخل المنطق."""
    _r = raw if isinstance(raw, dict) else {}
    try:
        _w = int(float(_r.get("window_bars", 240)))
    except (TypeError, ValueError):
        _w = 240
    _window = max(1, _w)
    # الفترات: الأهم فالأهم — رتبة الأول = 1 (الأعلى أهمية)
    _per_raw = _r.get("trf_periods") or [350, 200, 100, 50]
    if isinstance(_per_raw, str):
        _per_raw = [x for x in _per_raw.replace(";", ",").split(",") if str(x).strip()]
    _periods: List[int] = []
    for _x in _per_raw:
        try:
            _v = int(float(_x))
        except (TypeError, ValueError):
            continue
        if _v >= 2 and _v not in _periods:
            _periods.append(_v)
    if not _periods:
        _periods = [350, 200, 100, 50]
    try:
        _mr = int(float(_r.get("trf_min_rank", 1)))
    except (TypeError, ValueError):
        _mr = 1
    _min_rank = max(1, min(_mr, len(_periods)))
    _event = str(_r.get("trf_event", "cross_upper_up")).strip().lower()
    if _event not in ("cross_upper_up", "cross_upper", "cross_lower_up"):
        _event = "cross_upper_up"
    _tb = str(_r.get("trailing_break", "optional")).strip().lower()
    if _tb not in ("optional", "required", "off"):
        _tb = "optional"
    return {
        "window_bars": _window,
        "trf_periods": _periods,
        "trf_min_rank": _min_rank,
        "trf_event": _event,
        "require_ll_break": bool(_r.get("require_ll_break", True)),
        "ll_break_column": str(_r.get("ll_break_column") or "").strip() or None,
        "require_fib61_cross": bool(_r.get("require_fib61_cross", True)),
        "fib61_column": str(_r.get("fib61_column") or "").strip() or None,
        "trailing_break": _tb,
    }


class _NoopStrategyEngine:
    """
    ✅ الجولة 12 (هوت-فكس): محرك استراتيجية محايد للحمولات الفارغة.

    عندما ترسل الواجهة strategy_config بلا مؤشرات وقواعد (مثل اختبار قبول
    WINUSDT في بند 5-ب.2 لفحص دقة الأسعار تحت السنت) كان التهيئة تفشل في
    StrategyConfig ("At least one entry rule is required") ويفشل التشغيل كله.
    هذا المحرك يُرجع HOLD دائماً — الشموع تُعالج وتُعاد كاملة بصفقات صفر،
    وواجهة كل الدوال مطابقة لـ StrategyEngine (full_data / _prepare_indicators
    / run / current_data_frame) لتبقى بقية المحرك بلا تغيير.
    """

    def __init__(self) -> None:
        self.config = None
        self.current_data_frame = None
        self.full_data = None

    async def _prepare_indicators(self, data: pd.DataFrame) -> pd.DataFrame:
        self.current_data_frame = data
        return data

    async def run(self, market_context: pd.DataFrame, current_index: int = None,
                  in_position: bool = False,
                  position_context: Optional[Dict[str, Any]] = None) -> Decision:
        from datetime import datetime as _dt
        return Decision(
            timestamp=_dt.utcnow(),
            action=DecisionAction.HOLD,
            confidence=0.0,
            reason="empty strategy_config → no-signal mode",
            metadata={},
        )

class BacktestEngine:
    """محرك الباك-تيست التاريخي (يعمل الآن كمحرك تنفيذي للقرارات)"""
    
    def __init__(self, data_service: DataService):
        self.data_service = data_service
        self.metrics_calculator = PerformanceMetrics()
        # ✅ HEARTBEAT-WATCHDOG1 — قناة تقدم حي (None = بت-بت بتاماً)
        self._on_progress_cb = None

    @staticmethod
    def _normalize_candle_index(data: pd.DataFrame) -> pd.DataFrame:
        """ضمان فهرس زمني DatetimeIndex للمحاكاة.

        ✅ إصلاح: كان DataService يعيد فهرساً رقمياً (0..n) مع عمود 'time' بالمللي
        ثانية — ومحرك القرارات يحتاج DatetimeIndex (timestamps_sec, visual candles)
        فكان يفشل بصمت ويعيد نتائج فارغة. نحوله هنا مركزياً.
        """
        if isinstance(data.index, pd.DatetimeIndex):
            return data
        if "time" in data.columns:
            t = pd.to_datetime(data["time"], unit="ms", utc=True, errors="coerce")
            if t.notna().all():
                out = data.copy()
                out.index = pd.DatetimeIndex(t, name="time")
                return out.drop(columns=["time"])
        try:
            coerced = pd.to_datetime(data.index, utc=True, errors="raise")
            out = data.copy()
            out.index = pd.DatetimeIndex(coerced)
            return out
        except Exception:
            return data
        



    
    def _fire_progress(self, **info) -> None:
        """✅ HEARTBEAT-WATCHDOG1 — إبلاغ تقدم حي (أفضل-جهد، لا يخطئ أبداً).

        يستدعيه run_backtest عند حدود الجلب/المحاكاة، وحلقة _simulate_with_strategy
        كل 20,000 شمعة — نداء sync رخيص (dict صغير) بلا awaits فلا يكسر
        إيقاع الحلقة ولا يغيّر أي نتائج (البذرة والحسابات بلا مساس).
        غياب on_progress (كل المتصلين الحاليين) ⇒ no-op كامل بت-بت.
        """
        cb = getattr(self, "_on_progress_cb", None)
        if cb is None:
            return
        try:
            cb(info)
        except Exception:  # noqa: BLE001 — التقدم لا يعطّل المحاكاة أبداً
            pass

    async def _run_titan_rsi3d_dual_unified(self, config: BacktestConfig, on_progress=None) -> BacktestResult:
        """✅ TITAN-RSI3D-DUAL الموحّد: تشغيل المركزين المتوازيين داخل استراتيجية واحدة
        (الشرط 1: MACD 3D 6/13/4 > 0 و الشرط 2: RSI 3D > 50 & > RSI 1W)
        ودمج كل الصفقات وأسهم الشارت ومنحنى الرصيد في نتيجة واحدة وشارت واحد."""
        import copy as _cp
        import json as _js

        t_start = datetime.utcnow()
        d_base = config.model_dump()
        d_base["titan_rsi3d_dual_enabled"] = False

        # تنظيف القواعد لضمان إزالة 4h_6_13_4 كلياً
        orig_entry = [
            r for r in (d_base.get("macd_matrix_entry_rules") or [])
            if isinstance(r, dict) and "4h_6_13_4" not in _js.dumps(r)
        ]
        orig_exit = [
            r for r in (d_base.get("macd_matrix_exit_rules") or [])
            if "4h_6_13_4" not in _js.dumps(r)
        ]

        # الشرط 1: MACD 3D (6/13/4) إيجابي + فوق الصفر (شرط رئيسي صارم بلا إعفاء إدراج)
        d_a = _cp.deepcopy(d_base)
        entry_a = [r for r in orig_entry if r.get("left") != "3d_6_13_4"]
        entry_a.append({"left": "3d_6_13_4", "op": "is_positive", "grace": False})
        entry_a.append({"left": "3d_6_13_4", "op": "above_zero", "grace": False})
        d_a["macd_matrix_entry_rules"] = entry_a
        d_a["macd_matrix_exit_rules"] = _cp.deepcopy(orig_exit)
        d_a["rsi_3d_1w_gate_enabled"] = False

        # الشرط 2: RSI(14) 3D الحي اللحظي > 50 وفوق RSI(14) 1W
        d_b = _cp.deepcopy(d_base)
        entry_b = [r for r in orig_entry if r.get("left") != "3d_6_13_4"]
        d_b["macd_matrix_entry_rules"] = entry_b
        d_b["macd_matrix_exit_rules"] = _cp.deepcopy(orig_exit)
        d_b["rsi_3d_1w_gate_enabled"] = True

        res_a = await self.run_backtest(BacktestConfig(**d_a), on_progress=on_progress)
        res_b = await self.run_backtest(BacktestConfig(**d_b), on_progress=on_progress)

        # ✅ TITAN-RSI3D-DUAL CHART EXPORT: حقن سلسلتي RSI 3D و RSI 1W + حالات كسر الكليماكس من المسار B داخل
        # visual_candles الموحّدة لكي يرسمها شارت الباك-تست (backtest-chart-pro.tsx) تلقائياً.
        try:
            _rsi_exp_map = getattr(self, "_last_rsi_3d_1w_export_by_symbol", None) or {}
            if _rsi_exp_map and (res_a.visual_candles or []):
                _rsi_lookup = {}
                for _sym_k, _tup in _rsi_exp_map.items():
                    _ts_arr = _tup[0]
                    _r3_arr = _tup[1]
                    _r1w_arr = _tup[2]
                    _bs_arr = _tup[3] if len(_tup) > 3 else None
                    _p50_arr = _tup[4] if len(_tup) > 4 else None
                    _rsi_lookup[_sym_k] = {
                        int(_ts_arr[_idx]): (
                            _r3_arr[_idx],
                            _r1w_arr[_idx],
                            (_bs_arr[_idx] if _bs_arr is not None else None),
                            (_p50_arr[_idx] if _p50_arr is not None else None),
                        )
                        for _idx in range(len(_ts_arr))
                    }
                _fallback_sym = next(iter(_rsi_lookup.keys()), None)
                for _vc in res_a.visual_candles:
                    _sym_vc = getattr(_vc, "symbol", None) or _fallback_sym
                    _tmap = _rsi_lookup.get(_sym_vc)
                    _ts_vc = getattr(_vc, "timestamp", None)
                    if not _tmap or _ts_vc is None:
                        continue
                    _ts_ms = int(pd.Timestamp(_ts_vc).value // 10**6)
                    _quad = _tmap.get(_ts_ms)
                    if _quad is not None:
                        if _vc.indicators is None:
                            _vc.indicators = {}
                        if _quad[0] is not None:
                            _vc.indicators["ind_lmr_rsi_3d_value"] = _quad[0]
                        if _quad[1] is not None:
                            _vc.indicators["ind_lmr_rsi_1w_value"] = _quad[1]
                        if _quad[2] is not None:
                            _vc.indicators["ind_vol_climax_1h_break_state"] = _quad[2]
                        if _quad[3] is not None:
                            _vc.indicators["ind_vol_climax_rsi_pre50_blocked"] = _quad[3]
        except Exception as _rsi_merge_exc:
            logger.warning(f"TITAN-RSI3D-DUAL visual_candles RSI merge warning: {_rsi_merge_exc}")
        finally:
            if hasattr(self, "_last_rsi_3d_1w_export_by_symbol"):
                try:
                    del self._last_rsi_3d_1w_export_by_symbol
                except Exception:
                    pass

        merged_trades = []
        for idx_t, tr in enumerate(res_a.trades or [], 1):
            t_copy = tr.model_copy(deep=True)
            t_copy.id = f"{tr.id}-M3D"
            t_copy.exit_reason = f"[MACD-3D] {tr.exit_reason or ''}".strip()
            merged_trades.append(t_copy)
        for idx_t, tr in enumerate(res_b.trades or [], 1):
            t_copy = tr.model_copy(deep=True)
            t_copy.id = f"{tr.id}-RSI3D"
            t_copy.exit_reason = f"[RSI-3D] {tr.exit_reason or ''}".strip()
            merged_trades.append(t_copy)
        merged_trades.sort(key=lambda t: t.entry_time)

        merged_points = []
        for pt in (res_a.trade_points or []):
            p2 = dict(pt)
            p2["reason"] = f"[MACD-3D] {p2.get('reason') or ''}".strip()
            merged_points.append(p2)
        for pt in (res_b.trade_points or []):
            p2 = dict(pt)
            p2["reason"] = f"[RSI-3D] {p2.get('reason') or ''}".strip()
            merged_points.append(p2)
        merged_points.sort(key=lambda p: p.get("timestamp") or 0)

        init_cap = float(config.initial_capital or 1000.0)
        tot_pnl = sum(float(t.pnl or 0.0) for t in merged_trades)
        tot_pnl_pct = sum(float(t.pnl_percentage or 0.0) for t in merged_trades)
        final_cap = init_cap + tot_pnl
        n_tr = len(merged_trades)
        wins = [t for t in merged_trades if float(t.pnl or 0.0) > 0.0]
        losses = [t for t in merged_trades if float(t.pnl or 0.0) <= 0.0]
        n_w = len(wins)
        n_l = len(losses)
        wr = (100.0 * n_w / n_tr) if n_tr > 0 else 0.0
        gw = sum(float(t.pnl or 0.0) for t in wins)
        gl = abs(sum(float(t.pnl or 0.0) for t in losses))
        pf = (gw / gl) if gl > 1e-9 else (None if gw > 0 else 0.0)
        avg_w = (gw / n_w) if n_w > 0 else 0.0
        avg_l = (sum(float(t.pnl or 0.0) for t in losses) / n_l) if n_l > 0 else 0.0
        max_w = max((float(t.pnl or 0.0) for t in wins), default=0.0)
        max_l = min((float(t.pnl or 0.0) for t in losses), default=0.0)

        # بناء منحنى الرصيد والتراجع الموحّد من إغلاقات المركزين المتوازيين
        eq_val = init_cap
        pk_val = init_cap
        max_dd_pct = 0.0
        eq_curve = []
        dd_curve = []
        for tr in sorted(merged_trades, key=lambda t: t.exit_time or t.entry_time):
            eq_val += float(tr.pnl or 0.0)
            if eq_val > pk_val:
                pk_val = eq_val
            dd_p = ((pk_val - eq_val) / pk_val * 100.0) if pk_val > 0 else 0.0
            if dd_p > max_dd_pct:
                max_dd_pct = dd_p
            ts_iso = (tr.exit_time or tr.entry_time).isoformat()
            eq_curve.append({"timestamp": ts_iso, "equity": round(eq_val, 4), "value": round(eq_val, 4)})
            dd_curve.append({"timestamp": ts_iso, "drawdown_percent": round(dd_p, 4)})

        sym_perf = {}
        for tr in merged_trades:
            sp = sym_perf.setdefault(tr.symbol, {"trades": 0, "winning_trades": 0, "losing_trades": 0, "total_pnl": 0.0, "total_pnl_percent": 0.0})
            sp["trades"] += 1
            if float(tr.pnl or 0.0) > 0:
                sp["winning_trades"] += 1
            else:
                sp["losing_trades"] += 1
            sp["total_pnl"] = round(sp["total_pnl"] + float(tr.pnl or 0.0), 4)
            sp["total_pnl_percent"] = round(sp["total_pnl_percent"] + float(tr.pnl_percentage or 0.0), 4)

        exec_sec = (datetime.utcnow() - t_start).total_seconds()
        return res_a.model_copy(update={
            "id": str(uuid.uuid4()),
            "config": config,
            "execution_time_seconds": round(exec_sec, 2),
            "timestamp": datetime.utcnow(),
            "trades": merged_trades,
            "trade_points": merged_points,
            "initial_capital": init_cap,
            "final_capital": round(final_cap, 4),
            "total_pnl": round(tot_pnl, 4),
            "total_pnl_percent": round(tot_pnl_pct, 4),
            "total_pnl_percent_on_initial": round((tot_pnl / init_cap * 100.0) if init_cap > 0 else 0.0, 4),
            "total_trades": n_tr,
            "winning_trades": n_w,
            "losing_trades": n_l,
            "win_rate": round(wr, 2),
            "profit_factor": round(pf, 3) if pf is not None else None,
            "max_drawdown_percent": round(max_dd_pct, 3),
            "avg_winning_trade": round(avg_w, 4),
            "avg_losing_trade": round(avg_l, 4),
            "largest_winning_trade": round(max_w, 4),
            "largest_losing_trade": round(max_l, 4),
            "equity_curve": eq_curve if eq_curve else res_a.equity_curve,
            "drawdown_curve": dd_curve if dd_curve else res_a.drawdown_curve,
            "symbols_performance": sym_perf if sym_perf else res_a.symbols_performance,
        })

    async def _run_titan_omega_dual_unified(self, config: BacktestConfig, on_progress=None) -> BacktestResult:
        """✅ TITAN-OMEGA-DUAL الموحّد (+3,741.48% صافي · PF 2.392 على 65 عملة):
        تشغيل المركزين المتوازيين المستقلّين في شارت ونتيجة واحدة:
          • الذراع 1 [OMEGA-MACD-3D]: 🏆 TITAN-OMEGA_5A الكاملة (تُبقي 4h_6_13_4 و 3d_6_13_4 وكل الدروع).
          • الذراع 2 [OMEGA-RSI-3D] : 🔥 TITAN-OMEGA-RSI3D (تُعفي 3d_6_13_4 فقط وتستبدله بـ RSI(14) 3D > 50 فقط).
        لكل ذراع قفل SIG_CD 12س مستقل تماماً، وتُدمج الصفقات ومنحنى الرصيد ومؤشر RSI 3D على شارت واحد."""
        import copy as _cp

        t_start = datetime.utcnow()
        d_base = config.model_dump()
        d_base["titan_omega_dual_enabled"] = False
        d_base["titan_rsi3d_dual_enabled"] = False

        # الذراع 1: TITAN-OMEGA_5A كما هي 100% بت-بت
        d_a = _cp.deepcopy(d_base)
        d_a["rsi_3d_1w_gate_enabled"] = False

        # الذراع 2: TITAN-OMEGA-RSI3D (إزالة 3d_6_13_4 فقط + تفعيل RSI(14) 3D > 50 دون مقارنة 1W)
        d_b = _cp.deepcopy(d_base)
        d_b["macd_matrix_entry_rules"] = [
            r for r in (d_base.get("macd_matrix_entry_rules") or [])
            if not (isinstance(r, dict) and r.get("left") == "3d_6_13_4")
        ]
        d_b["rsi_3d_1w_gate_enabled"] = True
        d_b["rsi_3d_require_gt_1w"] = False

        res_a = await self.run_backtest(BacktestConfig(**d_a), on_progress=on_progress)
        res_b = await self.run_backtest(BacktestConfig(**d_b), on_progress=on_progress)

        try:
            _rsi_exp_map = getattr(self, "_last_rsi_3d_1w_export_by_symbol", None) or {}
            if _rsi_exp_map and (res_a.visual_candles or []):
                _rsi_lookup = {}
                for _sym_k, _tup in _rsi_exp_map.items():
                    _ts_arr, _r3_arr = _tup[0], _tup[1]
                    _r1w_arr = _tup[2] if len(_tup) > 2 else None
                    _rsi_lookup[_sym_k] = {
                        int(_ts_arr[_idx]): (_r3_arr[_idx], (_r1w_arr[_idx] if _r1w_arr is not None else None))
                        for _idx in range(len(_ts_arr))
                    }
                _fallback_sym = next(iter(_rsi_lookup.keys()), None)
                for _vc in res_a.visual_candles:
                    _sym_vc = getattr(_vc, "symbol", None) or _fallback_sym
                    _tmap = _rsi_lookup.get(_sym_vc)
                    _ts_vc = getattr(_vc, "timestamp", None)
                    if not _tmap or _ts_vc is None:
                        continue
                    _ts_ms = int(pd.Timestamp(_ts_vc).value // 10**6)
                    _pair = _tmap.get(_ts_ms)
                    if _pair is not None:
                        if _vc.indicators is None:
                            _vc.indicators = {}
                        if _pair[0] is not None:
                            _vc.indicators["ind_lmr_rsi_3d_value"] = _pair[0]
                        if _pair[1] is not None:
                            _vc.indicators["ind_lmr_rsi_1w_value"] = _pair[1]
        except Exception as _om_rsi_exc:
            logger.warning(f"TITAN-OMEGA-DUAL visual_candles RSI merge warning: {_om_rsi_exc}")
        finally:
            if hasattr(self, "_last_rsi_3d_1w_export_by_symbol"):
                try:
                    del self._last_rsi_3d_1w_export_by_symbol
                except Exception:
                    pass

        merged_trades = []
        for tr in (res_a.trades or []):
            t_copy = tr.model_copy(deep=True)
            t_copy.id = f"{tr.id}-M3D"
            t_copy.exit_reason = f"[OMEGA-MACD-3D] {tr.exit_reason or ''}".strip()
            merged_trades.append(t_copy)
        for tr in (res_b.trades or []):
            t_copy = tr.model_copy(deep=True)
            t_copy.id = f"{tr.id}-RSI3D"
            t_copy.exit_reason = f"[OMEGA-RSI-3D] {tr.exit_reason or ''}".strip()
            merged_trades.append(t_copy)
        merged_trades.sort(key=lambda t: t.entry_time)

        merged_points = []
        for pt in (res_a.trade_points or []):
            p2 = dict(pt)
            p2["reason"] = f"[OMEGA-MACD-3D] {p2.get('reason') or ''}".strip()
            merged_points.append(p2)
        for pt in (res_b.trade_points or []):
            p2 = dict(pt)
            p2["reason"] = f"[OMEGA-RSI-3D] {p2.get('reason') or ''}".strip()
            merged_points.append(p2)
        merged_points.sort(key=lambda p: p.get("timestamp") or 0)

        init_cap = float(config.initial_capital or 1000.0)
        tot_pnl = sum(float(t.pnl or 0.0) for t in merged_trades)
        tot_pnl_pct = sum(float(t.pnl_percentage or 0.0) for t in merged_trades)
        final_cap = init_cap + tot_pnl
        n_tr = len(merged_trades)
        wins = [t for t in merged_trades if float(t.pnl or 0.0) > 0.0]
        losses = [t for t in merged_trades if float(t.pnl or 0.0) <= 0.0]
        n_w, n_l = len(wins), len(losses)
        wr = (100.0 * n_w / n_tr) if n_tr > 0 else 0.0
        gw = sum(float(t.pnl or 0.0) for t in wins)
        gl = abs(sum(float(t.pnl or 0.0) for t in losses))
        pf = (gw / gl) if gl > 1e-9 else (None if gw > 0 else 0.0)
        avg_w = (gw / n_w) if n_w > 0 else 0.0
        avg_l = (sum(float(t.pnl or 0.0) for t in losses) / n_l) if n_l > 0 else 0.0
        max_w = max((float(t.pnl or 0.0) for t in wins), default=0.0)
        max_l = min((float(t.pnl or 0.0) for t in losses), default=0.0)

        eq_val = init_cap
        pk_val = init_cap
        max_dd_pct = 0.0
        eq_curve = []
        dd_curve = []
        for tr in sorted(merged_trades, key=lambda t: t.exit_time or t.entry_time):
            eq_val += float(tr.pnl or 0.0)
            if eq_val > pk_val:
                pk_val = eq_val
            dd_p = ((pk_val - eq_val) / pk_val * 100.0) if pk_val > 0 else 0.0
            if dd_p > max_dd_pct:
                max_dd_pct = dd_p
            ts_iso = (tr.exit_time or tr.entry_time).isoformat()
            eq_curve.append({"timestamp": ts_iso, "equity": round(eq_val, 4), "value": round(eq_val, 4)})
            dd_curve.append({"timestamp": ts_iso, "drawdown_percent": round(dd_p, 4)})

        sym_perf = {}
        for tr in merged_trades:
            sp = sym_perf.setdefault(tr.symbol, {"trades": 0, "winning_trades": 0, "losing_trades": 0, "total_pnl": 0.0, "total_pnl_percent": 0.0})
            sp["trades"] += 1
            if float(tr.pnl or 0.0) > 0:
                sp["winning_trades"] += 1
            else:
                sp["losing_trades"] += 1
            sp["total_pnl"] = round(sp["total_pnl"] + float(tr.pnl or 0.0), 4)
            sp["total_pnl_percent"] = round(sp["total_pnl_percent"] + float(tr.pnl_percentage or 0.0), 4)

        exec_sec = (datetime.utcnow() - t_start).total_seconds()
        return res_a.model_copy(update={
            "id": str(uuid.uuid4()),
            "config": config,
            "execution_time_seconds": round(exec_sec, 2),
            "timestamp": datetime.utcnow(),
            "trades": merged_trades,
            "trade_points": merged_points,
            "initial_capital": init_cap,
            "final_capital": round(final_cap, 4),
            "total_pnl": round(tot_pnl, 4),
            "total_pnl_percent": round(tot_pnl_pct, 4),
            "total_pnl_percent_on_initial": round((tot_pnl / init_cap * 100.0) if init_cap > 0 else 0.0, 4),
            "total_trades": n_tr,
            "winning_trades": n_w,
            "losing_trades": n_l,
            "win_rate": round(wr, 2),
            "profit_factor": round(pf, 3) if pf is not None else None,
            "max_drawdown_percent": round(max_dd_pct, 3),
            "avg_winning_trade": round(avg_w, 4),
            "avg_losing_trade": round(avg_l, 4),
            "largest_winning_trade": round(max_w, 4),
            "largest_losing_trade": round(max_l, 4),
            "equity_curve": eq_curve if eq_curve else res_a.equity_curve,
            "drawdown_curve": dd_curve if dd_curve else res_a.drawdown_curve,
            "symbols_performance": sym_perf if sym_perf else res_a.symbols_performance,
        })

    async def run_backtest(self, config: BacktestConfig, on_progress=None) -> BacktestResult:  
        start_time = datetime.utcnow()
        # ✅ TITAN-OMEGA-DUAL: تشغيل موحّد لمركزين متوازيين (TITAN-OMEGA_5A + TITAN-OMEGA-RSI3D)
        if bool(getattr(config, "titan_omega_dual_enabled", False)):
            return await self._run_titan_omega_dual_unified(config, on_progress=on_progress)
        # ✅ TITAN-RSI3D-DUAL: تشغيل موحّد لمركزين متوازيين (MACD 3D 6/13/4 > 0 و RSI 3D > 50 & > RSI 1W)
        # في استراتيجية واحدة وشارت واحد ونتيجة واحدة (لا يؤثر نهائياً على أي استراتيجية أخرى!)
        if bool(getattr(config, "titan_rsi3d_dual_enabled", False)):
            return await self._run_titan_rsi3d_dual_unified(config, on_progress=on_progress)
        logger.info(f"Starting backtest (Strategy-Driven): {config.name}")
        # ✅ HEARTBEAT-WATCHDOG1 — قناة تقدم حي (اختيارية، sync، لا تُبطئ الحلقة):
        # يمررها backtest_tasks لتغذية holder خيط النبض — يحصل منها المسار
        # الرئيسي على نسبة المحاكاة الحية (i/total) فتنشر للسجل كل 60s.
        # None (كل المتصلين الحاليين) ⇒ لا أي استدعاء ⇒ بت-بت بتاماً.
        self._on_progress_cb = on_progress if callable(on_progress) else None
        
        try:
            # 1. جلب البيانات (Data Fetching)
            all_data = {}
            for symbol in config.symbols:
                try:
                   
                    data = await self.data_service.get_historicallastvirsion(
                        symbol=symbol, 
                        timeframe=config.timeframe,
                        market=config.market, 
                        start_date=config.start_date,
                        end_date=config.end_date,
                        use_cache=True,
                        tz_offset_minutes=int(getattr(config, "tz_offset_minutes", 0) or 0),
                    )
                    
                    if data.empty:
                        logger.warning(f"No data returned for {symbol}")
                        continue

                    data = self._normalize_candle_index(data)
                    all_data[symbol] = data
                    logger.info(f"Loaded {len(data)} candles for {symbol} "
                                f"({data.index[0]} → {data.index[-1]})")
                    self._fire_progress(stage="fetch", symbol=symbol,
                                        candles=len(data))
                except Exception as e:
                    # ✅ الجولة 13.3: أخطاء العقد الصريحة تُنقل كما هي — لا ابتلاع.
                    # (رفض الفريم غير المدعوم من المزود — «Unsupported timeframe …
                    # Supported: […]» — كان يُبتلع هنا ويتحول إلى «No data available
                    # for any symbol» الغامضة؛ الآن يفشل التشغيل برسالته الصريحة
                    # حتى يعرف الواجهة/المستخدم الفريمات المدعومة فوراً.)
                    if "Unsupported timeframe" in str(e):
                        raise
                    logger.warning(f"Error fetching data for {symbol}: {e}")
                 
            if not all_data:
                raise ValueError("No data available for any symbol")
            
            # 2. محاكاة التداول (Simulation)
            trades = []

            equity_curve = [config.initial_capital]
            visual_candles_all = []
            trade_points_all = []

            current_capital = config.initial_capital

            # ✅ R77 — قناة صدى بوابة الزخم (لكل رمز على حدة): يملؤها
            # _simulate_with_strategy من indicator_sections لمحرك الاستراتيجية،
            # وتقرأها _create_backtest_result في math_audit.momentum_gate.
            self._r77_osc_echo_by_symbol: Dict[str, Any] = {}
            # ✅ B9-T100-GATE1 — قنوات الرسومات والبوابة (لكل رمز على حدة):
            # رسومات الترند (إحداثيات الخطوط) من indicator_sections، ونقاط
            # الدخول المرفوضة بالبوابة وإحصاءاتها — تقرأها _create_backtest_result
            # في chart_data.trend_lines / skipped_entry_points / math_audit.execution_gates.
            self._trf_drawings_by_symbol: Dict[str, Any] = {}
            self._gate_skipped_by_symbol: Dict[str, Any] = {}
            self._gate_stats_by_symbol: Dict[str, Any] = {}
            # ✅ EXEC-1M — قناة سياق فريم التنفيذ الأدق (لكل رمز على حدة):
            # إطار شموع التنفيذ (مثلاً 1m) + أحداث فتح بوابة LL بشموع خضراء
            # متتالية + إحصاءات الإسقاط السببي — تقرأها _create_backtest_result
            # في chart_data.exec_ltf.
            self._exec1m_ctx_by_symbol: Dict[str, Any] = {}

            for symbol, data in all_data.items():
 
                self._fire_progress(stage="simulate", symbol=symbol,
                                    total=len(data))
                symbol_trades, symbol_equity, symbol_visual_candles, symbol_trade_points = await self._simulate_with_strategy(
                    symbol, data, config, current_capital
                )                
                trades.extend(symbol_trades)
                visual_candles_all.extend(symbol_visual_candles)
                trade_points_all.extend(symbol_trade_points)                
                # تحديث منحنى رأس المال
                if len(symbol_equity) > 0:
                    # نبدأ من الفهرس 1 لتجنب تكرار القيمة الأولية
                    equity_curve.extend(symbol_equity[1:]) 
                    current_capital = symbol_equity[-1]

            # 3. حساب المقاييس والنتيجة النهائية (Metrics & Result)
            result = await self._create_backtest_result(
                config=config, 
                trades=trades, 
                equity_curve=equity_curve, 
                visual_candles=visual_candles_all,  # إضافة البيانات البصرية
                trade_points=trade_points_all,                  
                execution_start=start_time
            )
            
            return result

        except Exception as e:
            logger.exception(f"Backtest failed: {e}")
            raise


    # ------------------------------------------------------------------
    # ✅ ZONE-EXIT-LTF1 — هيكل الخروج على فريم أدق حقيقي (ZONE-EXIT-TF1
    # للأدق: مثال شارت 15m وخروج CHoCH محسوب على شموع 5m الحقيقية).
    # الدخول والمنطقة المسموحة يبقيان على فريم الشارت بلا أي تغيير —
    # هذا الجلب يخدم أعمدة الخروج فقط. لا طلب ⇒ صفر فرق بت-بت.
    # ------------------------------------------------------------------
    @staticmethod
    def _requested_ltf_exit_resolutions(config: "BacktestConfig") -> List[str]:
        """فريمات الخروج/المنطقة الأدق المطلوبة في تكوين الاستراتيجية.

        يمسح params مؤشرات الاستراتيجية بحثاً عن zone_exit_resolution
        (ومرادفاتها exit_resolution/zone_exit_tf) و zone_resolution
        (ومرادفاتها entry_zone_resolution/zone_tf — فريم المنطقة المسموحة
        للدخول) بفريم أدق من فريم الشارت — كلاهما يُجلب من طبقة البيانات
        ويُسجّل في نفس السياق (ZONE-ENTRY-MTF1).
        """
        try:
            from app.services.indicators.overlays_mtf_ema import _parse_resolution
        except Exception:
            return []
        try:
            chart_step = _parse_resolution(str(config.timeframe)).get("step_ms")
        except Exception:
            return []
        if chart_step is None:
            return []
        wanted: List[str] = []
        seen = set()
        try:
            indicators = (config.strategy_config or {}).get("indicators") or []
        except Exception:
            indicators = []
        for ind_cfg in indicators:
            try:
                params = (ind_cfg or {}).get("params") or {}
            except Exception:
                continue
            # ✅ ZONE-ENTRY-MTF1 — يشمل فريم المنطقة المسموحة للدخول
            # (zone_resolution) مع فريم هيكل الخروج (zone_exit_resolution):
            # كلاهما بفريم أدق يحتاج شموعًا حقيقية من طبقة البيانات.
            raws = []
            for key in ("zone_exit_resolution", "exit_resolution",
                        "zone_exit_tf", "zone_resolution",
                        "entry_zone_resolution", "zone_tf",
                        # ✅ ZZ5-PEAK-EXIT1 — فريم قاطع القمة (إغلاق شمعة
                        # الفريم الأدق تحت قمة آخر زقزاق ⇒ خروج وبيع) يحتاج
                        # شموع الفريم الأدق الحقيقية من طبقة البيانات أيضاً.
                        "peak_exit_resolution", "peak_break_resolution"):
                val = params.get(key)
                if val is not None and val not in raws:
                    raws.append(val)
            if not raws:
                continue
            for raw in raws:
                try:
                    info = _parse_resolution(str(raw))
                    step = info.get("step_ms")
                except Exception:
                    continue
                if step is not None and step < chart_step:
                    label = info.get("label") or str(raw)
                    if label not in seen:
                        seen.add(label)
                        wanted.append(label)
        return wanted

    async def _fetch_zone_exit_ltf_candles(
        self, symbol: str, config: "BacktestConfig", resolutions: List[str]
    ) -> Dict[str, Any]:
        """جلب شموع كل فريم أدق مطلوب → {label: قائمة شموع dict}.

        نفس مصدر بيانات الباك-تست (get_historicallastvirsion بنفس النافذة)
        — بلا تلفيق. فشل جلب فريم ⇒ يُتخطى (التقييد التاريخي يسود له).
        """
        out: Dict[str, Any] = {}
        from app.services.indicators.overlays_mtf_ema import _to_ms
        for tf in resolutions:
            try:
                ltf_df = await self.data_service.get_historicallastvirsion(
                    symbol=symbol,
                    timeframe=tf,
                    market=config.market,
                    start_date=config.start_date,
                    end_date=config.end_date,
                    use_cache=True,
                    tz_offset_minutes=int(getattr(config, "tz_offset_minutes", 0) or 0),
                )
                if ltf_df is None or getattr(ltf_df, "empty", True):
                    logger.warning(
                        "ZONE-EXIT-LTF: لا بيانات لفريم الخروج الأدق %s (%s) — "
                        "سيُستخدم التقييد التاريخي لفريم الشارت", tf, symbol)
                    continue
                candles = []
                has_ts_col = "timestamp" in getattr(ltf_df, "columns", [])
                for idx, row in ltf_df.iterrows():
                    try:
                        candles.append({
                            "time": _to_ms(row["timestamp"] if has_ts_col else idx),
                            "open": float(row["open"]),
                            "high": float(row["high"]),
                            "low": float(row["low"]),
                            "close": float(row["close"]),
                            "volume": float(row.get("volume") or 0),
                        })
                    except Exception:
                        continue
                if not candles:
                    logger.warning(
                        "ZONE-EXIT-LTF: تحويل فريم الخروج %s (%s) أعطى صفر شمعة — "
                        "سيُستخدم التقييد التاريخي", tf, symbol)
                    continue
                out[tf] = candles
                logger.info(
                    "ZONE-EXIT-LTF: %s %s — %d شمعة أدق حقيقية لهيكل الخروج",
                    symbol, tf, len(candles))
            except Exception:
                logger.exception(
                    "ZONE-EXIT-LTF: فشل جلب فريم الخروج الأدق %s (%s) — "
                    "سيُستخدم التقييد التاريخي", tf, symbol)
        return out

    # ------------------------------------------------------------------
    # ✅ EXEC-1M — فريم تنفيذ الشارت على الدقيقة (الجولة الكاملة):
    #   · الشارت والدخول/الخروج/إدارة المخاطر على شموع فريم أدق حقيقية
    #     (مثلاً 1m مع شارت 15m) — «الشارت فريم دقيقه».
    #   · الفيبو والزقزاق وخط ll_high_break وبقية بوابات الهيكل تبقى
    #     محسوبة على فريم الشارت (15m) كما هي بت-بت — «الفيبو والزقزاق
    #     كما هي فريم 15» — وتُسقط سببياً على شموع التنفيذ (قيمة آخر شريط
    #     15m مكتمل فقط — بلا أي استشراف).
    #   · بوابة «تجاوز أدنى قمة (LL)» (zone_mode=ll_high_break) تُفتح على
    #     فريم التنفيذ بإغلاق green_confirm_candles شمعة خضراء متتالية
    #     فوق الخط (طلب الجولة: شمعتان خضراء دقيقه 1m) — وتُعاد تركيبة
    #     أعمدة دخول s1/s2/s3 على شموع التنفيذ بهذه البوابة («s1,s2,s3
    #     بدخول دقيقه»).
    #   · دخول s1/s2/s3 يُقيَّم وينفَّذ على شموع التنفيذ (next-open بمقاس
    #     فريم التنفيذ — دخول خلال دقيقة من تحقق الشروط بدل ربع ساعة).
    # غياب execution_timeframe ⇒ إطار التنفيذ لا يُبنى أصلاً والحلقة
    # الرئيسية تبقى على شموع فريم الشارت بت-بت (صفر فرق على أي تكوين قائم).
    # ------------------------------------------------------------------
    @staticmethod
    def _requested_execution_timeframe(config: "BacktestConfig") -> Optional[str]:
        """فريم التنفيذ المطلوب (مُطبَّع) — None عند الغياب/التعطيل."""
        raw = getattr(config, "execution_timeframe", None)
        if raw is None:
            return None
        raw_s = str(raw).strip()
        if not raw_s or raw_s.lower() in ("none", "off", "false", "0", "same", "chart"):
            return None
        try:
            from app.services.indicators.overlays_mtf_ema import _parse_resolution
            chart_step = _parse_resolution(str(config.timeframe)).get("step_ms")
            info = _parse_resolution(raw_s)
            exec_step = info.get("step_ms")
            label = info.get("label") or raw_s
        except Exception:  # noqa: BLE001 — تحليل عرَضي
            return None
        if chart_step is None or exec_step is None or exec_step >= chart_step:
            return None
        return label

    @staticmethod
    def _requested_lmr_htf_contexts(config: "BacktestConfig") -> Dict[str, int]:
        """✅ LMR-GATES1 — فريمات الإحماء الحقيقية المطلوبة لمؤشر lmr_gates.

        يمسح params مؤشرات الاستراتيجية بحثاً عن lmr_gates (ومرادفاته)
        فيرجع {label: warmup_days} حيث label = التسمية القانونية من
        _parse_resolution لكل فريم مطلوب (الماكد العلوي 3D · الماكد السفلي
        1D · RSI 1D) — دلو واحد لكل فريم فريد (بلا تكرار). غياب المؤشر ⇒
        {} (لا جلب ولا سياق — السلوك التاريخي بت-بت).
        """
        wanted: Dict[str, int] = {}
        try:
            indicators = (config.strategy_config or {}).get("indicators") or []
        except Exception:
            indicators = []
        for ind_cfg in indicators:
            try:
                name = str((ind_cfg or {}).get("name") or "").strip().lower()
            except Exception:
                continue
            if name not in ("lmr_gates", "lmr", "macd_rsi_live",
                            "live_macd_rsi_gate"):
                continue
            params = (ind_cfg or {}).get("params") or {}
            try:
                warm = int(params.get("warmup_days", 180) or 180)
            except (TypeError, ValueError):
                warm = 180
            _tf_keys = [
                ("macd_upper_timeframe", None),
                ("macd_lower_timeframe", None),
                ("rsi_timeframe", None),
            ]
            if bool(params.get("rsi_cross_enabled")):
                _tf_keys.append(("rsi_cross_fast_timeframe", "1h"))
                _tf_keys.append(("rsi_cross_slow_timeframe", "1D"))
            # ✅ MACD-EXIT1 — فريما ماكدي الخروج (4h/1h افتراضياً): نفس
            # عقد الإحماء الحقيقي — يجلب المحرك شموع HTF حقيقية قبل النافذة
            # (بذور EMA كاملة) بدل تجميع القاعدة فقط. الفريمات دون اليومية
            # تُغطى بسقف 30 يوماً (نفس قاعدة rsi_cross_fast) — بلا أي أثر
            # عند غياب exit_macd_enabled (بت-بت مع كل التكوينات القائمة).
            if bool(params.get("exit_macd_enabled")):
                _tf_keys.append(("exit_macd_1_timeframe", "4h"))
                _tf_keys.append(("exit_macd_2_timeframe", "1h"))
            # ✅ LMR-ENTRY-MACD1 — فريما ماكدي الدخول الجديدين (4h/1h
            # افتراضياً): نفس عقد الإحماء الحقيقي — تُدمج مع ماكدي الخروج
            # تلقائياً عند تطابق الفريمات (دلو واحد لكل فريم فريد بلا
            # تكرار — wanted يوحد بالتسمية). بلا أي أثر عند غياب
            # entry_macd_enabled (بت-بت مع كل التكوينات القائمة).
            if bool(params.get("entry_macd_enabled")):
                _tf_keys.append(("entry_macd_1_timeframe", "4h"))
                _tf_keys.append(("entry_macd_2_timeframe", "1h"))
            for key, default_raw in _tf_keys:
                raw = params.get(key)
                if raw is None:
                    raw = default_raw
                if raw is None:
                    continue
                try:
                    from app.services.indicators.overlays_mtf_ema import (
                        _parse_resolution,
                    )
                    info = _parse_resolution(str(raw))
                except Exception:
                    continue
                if info.get("kind") != "fixed" or not info.get("step_ms"):
                    continue
                label = str(info.get("label"))
                step_ms = int(info.get("step_ms") or 0)
                # ✅ LMR-RSI-CROSS1 — للفريمات تحت اليومية (مثل 1h = 60)، يكفي 30 يوماً
                # (~720 شمعة ساعة) لإحماء RSI(14)+MA(14) بالكامل دون إثقال جلب البيانات.
                eff_warm = min(max(0, warm), 30) if (0 < step_ms < 86_400_000) else max(0, warm)
                if label not in wanted:
                    wanted[label] = eff_warm
                else:
                    wanted[label] = max(wanted[label], eff_warm)
        return wanted

    @staticmethod
    def _lmr_label_to_data_tf(label: str) -> str:
        """تحويل تسمية _parse_resolution القانونية (مثل '60' / '1D' / '3D')
        إلى تسمية طبقة البيانات/Binance ('1h' / '1d' / '3d')."""
        s = str(label or "").strip()
        if s.isdigit():
            mins = int(s)
            if mins >= 60 and mins % 60 == 0:
                return f"{mins // 60}h"
            return f"{mins}m"
        return s.lower()

    async def _fetch_lmr_htf_candles(
        self, symbol: str, config: "BacktestConfig",
        contexts: Dict[str, int],
    ) -> Dict[str, Any]:
        """✅ LMR-GATES1 — جلب شموع فريمات الإحماء الحقيقية (1D/3D...).

        نفس مصدر بيانات الباك-تست (get_historicallastvirsion بنفس نافذة
        النهاية) لكن بداية ممتدة إلى الخلف بمقدار warmup_days لكل فريم —
        إحماء MACD(12/26/4) اليومي و MACD(5/11/4) الثلاثي و RSI(10) بقيم
        حقيقية متقاربة تماماً كما يراها TradingView بالتاريخ الكامل (بلا
        تلفيق). فشل جلب فريم ⇒ يُتخطى (المحرك يسقط إلى تجميع شموع القاعدة
        داخل النافذة — فشل-إغلاق حتى الجاهزية).
        """
        out: Dict[str, Any] = {}
        from app.services.indicators.overlays_mtf_ema import _to_ms
        for label, warm_days in contexts.items():
            try:
                start = config.start_date
                if start is None:
                    continue
                from datetime import timedelta as _td
                fetch_start = start - _td(days=int(warm_days))
                fetch_tf = self._lmr_label_to_data_tf(label)
                htf_df = await self.data_service.get_historicallastvirsion(
                    symbol=symbol,
                    timeframe=fetch_tf,
                    market=config.market,
                    start_date=fetch_start,
                    end_date=config.end_date,
                    use_cache=True,
                    tz_offset_minutes=int(getattr(config, "tz_offset_minutes", 0) or 0),
                )
                if htf_df is None or getattr(htf_df, "empty", True):
                    logger.warning(
                        "LMR-GATES: لا بيانات إحماء لفريم %s (%s) — التجميع من "
                        "شموع القاعدة داخل النافذة (فشل-إغلاق حتى الجاهزية)",
                        label, symbol)
                    continue
                candles = []
                has_ts_col = "timestamp" in getattr(htf_df, "columns", [])
                for idx, row in htf_df.iterrows():
                    try:
                        candles.append({
                            "time": _to_ms(row["timestamp"] if has_ts_col else idx),
                            "open": float(row["open"]),
                            "high": float(row["high"]),
                            "low": float(row["low"]),
                            "close": float(row["close"]),
                            "volume": float(row.get("volume") or 0),
                        })
                    except Exception:
                        continue
                if not candles:
                    logger.warning(
                        "LMR-GATES: تحويل فريم الإحماء %s (%s) أعطى صفر شمعة",
                        label, symbol)
                    continue
                out[label] = candles
                logger.info(
                    "LMR-GATES: %s — %d شمعة إحماء حقيقية لفريم %s (نافذة "
                    "ممتدة %d يوماً للخلف)", symbol, len(candles), label,
                    warm_days)
            except Exception as exc:  # noqa: BLE001 — فريم فاشل لا يكسر الجولة
                logger.warning(
                    "LMR-GATES: فشل جلب إحماء فريم %s (%s): %s", label, symbol,
                    exc)
                continue
        return out

    async def _fetch_macd_matrix_htf_candles(
        self, symbol: str, config: "BacktestConfig", tfs: List[str],
    ) -> Dict[str, List[Dict[str, Any]]]:
        """✅ MACD-MATRIX-RULES1 — جلب شموع فريمات الإحماء الحقيقية (1h/4h/1d/3d/1w/1M) لمصفوفة الـ 26 ماكد."""
        out: Dict[str, List[Dict[str, Any]]] = {}
        if not tfs or config.start_date is None:
            return out
        from datetime import timedelta as _td
        from app.services.indicators.overlays_mtf_ema import _to_ms
        _warm_days_map = {
            "1h": 30,
            "4h": 60,
            "1d": 180,
            "3d": 360,
            "1w": 730,
            "1M": 1800,
        }
        for tf in tfs:
            warm_days = _warm_days_map.get(tf, 180)
            try:
                fetch_start = config.start_date - _td(days=warm_days)
                htf_df = await self.data_service.get_historicallastvirsion(
                    symbol=symbol,
                    timeframe=tf,
                    market=config.market,
                    start_date=fetch_start,
                    end_date=config.end_date,
                    use_cache=True,
                    tz_offset_minutes=int(getattr(config, "tz_offset_minutes", 0) or 0),
                )
                if htf_df is None or getattr(htf_df, "empty", True):
                    continue
                candles = []
                has_ts_col = "timestamp" in getattr(htf_df, "columns", [])
                for idx, row in htf_df.iterrows():
                    try:
                        candles.append({
                            "time": _to_ms(row["timestamp"] if has_ts_col else idx),
                            "open": float(row["open"]),
                            "high": float(row["high"]),
                            "low": float(row["low"]),
                            "close": float(row["close"]),
                            "volume": float(row.get("volume") or 0),
                        })
                    except Exception:
                        continue
                if candles:
                    out[tf] = candles
            except Exception as exc:  # noqa: BLE001 — فريم فاشل لا يكسر الجولة
                logger.warning("MACD-MATRIX: فشل جلب إحماء فريم %s (%s): %s", tf, symbol, exc)
                continue
        return out

    async def _build_execution_ltf_frame(
        self,
        symbol: str,
        config: "BacktestConfig",
        data15: pd.DataFrame,
        full15: Optional[pd.DataFrame],
        exec_label: str,
    ) -> Tuple[Optional[pd.DataFrame], Dict[str, Any]]:
        """بناء إطار شموع التنفيذ الأدق + الإسقاط السببي لأعمدة فريم الشارت.

        يرجع (إطار التنفيذ أو None عند الفشل/الغياب، سياق EXEC-1M).
        الإطار: شموع OHLCV حقيقية لفريم التنفيذ (نفس طبقة بيانات الباك-تست)
        + كل أعمدة مؤشرات فريم الشارت مسقطة سببياً: شمعة التنفيذ t تقرأ قيم
        آخر شريط من فريم الشارت أُغلق عند/قبل إغلاقها (بلا استشراف) +
        أعمدة بوابة LL على فريم التنفيذ (إغلاق شموع خضراء متتالية فوق الخط)
        + أعمدة الدخول s1/s2/s3 معاد تركيبها بالبوابة الجديدة.
        """
        from app.services.indicators.overlays_mtf_ema import _parse_resolution

        try:
            chart_step = int(_parse_resolution(str(config.timeframe)).get("step_ms") or 0)
            exec_step = int(_parse_resolution(str(exec_label)).get("step_ms") or 0)
        except Exception:  # noqa: BLE001 — عقد محفوظ مسبقاً؛ دفاع نهائي
            chart_step, exec_step = 0, 0
        if chart_step <= 0 or exec_step <= 0 or exec_step >= chart_step:
            logger.warning(
                "EXEC-1M: فريم التنفيذ %s غير أدق من فريم الشارت %s (%s) — "
                "يُتجاهل فريم التنفيذ (سلوك فريم الشارت التاريخي)",
                exec_label, config.timeframe, symbol)
            return None, {}

        # 1) جلب شموع فريم التنفيذ الحقيقية (نفس مصدر بيانات الباك-تست)
        ltf_map = await self._fetch_zone_exit_ltf_candles(symbol, config, [exec_label])
        candles = (ltf_map or {}).get(exec_label) or []
        if not candles:
            logger.warning(
                "EXEC-1M: لا شموع %s متاحة (%s) — يُتجاهل فريم التنفيذ "
                "(سلوك فريم الشارت التاريخي)", exec_label, symbol)
            return None, {}

        # 2) إطار شموع التنفيذ داخل نافذة شموع فريم الشارت نفسها
        t_start = data15.index[0]
        t_end_exclusive = data15.index[-1] + pd.Timedelta(milliseconds=chart_step)
        rows = []
        idx_times = []
        for c in candles:
            try:
                ts = pd.Timestamp(int(c.get("time")), unit="ms", tz="UTC")
            except (TypeError, ValueError):
                continue
            if ts < t_start or ts >= t_end_exclusive:
                continue
            rows.append((
                float(c.get("open") or 0.0),
                float(c.get("high") or 0.0),
                float(c.get("low") or 0.0),
                float(c.get("close") or 0.0),
                float(c.get("volume") or 0.0),
            ))
            idx_times.append(ts)
        if len(rows) < 2:
            logger.warning(
                "EXEC-1M: تحويل %s (%s) أعطى صفر/شمعتين فقط — يُتجاهل فريم "
                "التنفيذ", exec_label, symbol)
            return None, {}
        exec_df = pd.DataFrame(
            rows, index=pd.DatetimeIndex(idx_times, name="time"),
            columns=["open", "high", "low", "close", "volume"])
        # تفريد الطوابع (البقعة الدفاعية ضد أي تكرار من المزود)
        exec_df = exec_df[~exec_df.index.duplicated(keep="first")]

        n_exec = len(exec_df)
        open_x = exec_df["open"].to_numpy(dtype=np.float64)
        close_x = exec_df["close"].to_numpy(dtype=np.float64)

        # 3) الإسقاط السببي: آخر شريط فريم الشارت مكتمل عند إغلاق شمعة التنفيذ
        n15 = len(data15)
        # (فهرس tz-aware: to_numpy(dtype=datetime64[ns]) يرجع ns UTC — بلا object)
        closes15_ns = (
            data15.index.to_numpy(dtype="datetime64[ns]") + np.timedelta64(chart_step, "ms")
        ).astype("int64")
        # إغلاق شمعة التنفيذ = افتتاحها + خطوة فريم التنفيذ (الفجوات الطبيعية
        # لا تكسر السببية — الشمعة تُغلق عند نهايتها الفعلية)
        close_exec_ns = (
            exec_df.index.to_numpy(dtype="datetime64[ns]") + np.timedelta64(exec_step, "ms")
        ).astype("int64")
        parent_idx = np.searchsorted(closes15_ns, close_exec_ns, side="right") - 1
        p_clip = np.clip(parent_idx, 0, n15 - 1)
        p_valid = parent_idx >= 0

        # 4) إسقاط كل أعمدة مؤشرات فريم الشارت على شموع التنفيذ
        src15 = full15 if (full15 is not None and len(full15) == n15) else data15
        mapped = {}
        for col in src15.columns:
            if col in ("open", "high", "low", "close", "volume"):
                continue
            try:
                s15 = src15[col]
                if pd.api.types.is_bool_dtype(s15.dtype):
                    arr15 = s15.to_numpy(dtype=np.float64)
                    vals = arr15[p_clip]
                    vals[~p_valid] = np.nan
                elif pd.api.types.is_numeric_dtype(s15.dtype):
                    arr15 = pd.to_numeric(s15, errors="coerce").to_numpy(dtype=np.float64)
                    vals = arr15[p_clip]
                    vals[~p_valid] = np.nan
                else:
                    obj = s15.to_numpy(dtype=object)
                    vals = obj[p_clip]
                    if (~p_valid).any():
                        vals = np.array(
                            [v if ok else None for v, ok in zip(vals, p_valid)],
                            dtype=object)
                mapped[col] = vals
            except Exception:  # noqa: BLE001 — عمود شاذ لا يكسر الإطار أبداً
                continue
        if mapped:
            exec_df = exec_df.assign(**mapped)

        # 5) سياق EXEC-1M + آلة بوابة LL على شموع التنفيذ (شمعات خضراء متتالية)
        green_confirm = int(getattr(config, "green_confirm_candles", 2) or 2)
        green_confirm = max(1, min(green_confirm, 20))
        ll_mode = False
        try:
            for _ind_cfg in ((config.strategy_config or {}).get("indicators") or []):
                if isinstance(_ind_cfg, dict) and "quantum" in str(_ind_cfg.get("name") or ""):
                    _zm = str((_ind_cfg.get("params") or {}).get("zone_mode") or "").strip().lower()
                    if _zm in ("ll_high_break", "ll_break", "ll", "lowest_high_break", "ll_peak_break"):
                        ll_mode = True
                    break
        except Exception:  # noqa: BLE001
            ll_mode = False

        ctx: Dict[str, Any] = {
            "enabled": True,
            "spec": "EXEC-1M",
            "timeframe": exec_label,
            "chart_timeframe": str(config.timeframe),
            "green_confirm_candles": green_confirm,
            "ll_mode": ll_mode,
            "candles_exec": int(n_exec),
            "candles_chart": int(n15),
            "causality": (
                "شمعة التنفيذ تقرأ قيم آخر شريط فريم الشارت المكتمل عند/قبل "
                "إغلاقها — بلا أي استشراف"
            ),
            "ll_gate_1m": {
                "enabled": bool(ll_mode),
                "green_confirm_candles": green_confirm,
                "rule_ar": (
                    "بوابة تجاوز أدنى قمة (LL) تُفتح على فريم التنفيذ بإغلاق "
                    f"{green_confirm} شمعة خضراء متتالية فوق الخط (close >= level)"
                ),
                "breakouts": [],
                "counts": {"breakouts": 0},
            },
            "entry_columns_overridden": bool(ll_mode),
        }

        if ll_mode:
            def _col15(name: str) -> Optional[np.ndarray]:
                v = mapped.get(name)
                if v is None:
                    return None
                try:
                    return np.asarray(v, dtype=np.float64)
                except Exception:  # noqa: BLE001
                    return None

            ll_level = _col15("ind_zzfetqe_ll_gate_level")
            ll_on15 = _col15("ind_zzfetqe_ll_gate_on")
            ll_armed = _col15("ind_zzfetqe_ll_gate_armed")
            stack_ok = _col15("ind_zzfetqe_ema_stack_ok")

            ll_on_1m = np.zeros(n_exec, dtype=np.float64)
            ll_break_1m = np.zeros(n_exec, dtype=np.float64)
            breakouts: List[Dict[str, Any]] = []
            gate_open = False
            streak = 0
            level_now = float("nan")
            prev_p = -2
            ts_exec = exec_df.index

            for j in range(n_exec):
                p = int(parent_idx[j])
                if p >= 0 and p != prev_p:
                    # أحداث شريط فريم الشارت p صارت مرئية عند إغلاقه (= أول
                    # شمعة تنفيذ والدورها p): تسليح خط جديد (LL+LH أو إحلال
                    # بقاع أدنى) ⇒ البوابة تُغلق ويتجدد الخط.
                    if ll_armed is not None and float(ll_armed[j] or 0.0) > 0.5:
                        gate_open = False
                        streak = 0
                    if ll_on15 is not None and float(ll_on15[j] or 0.0) > 0.5:
                        lev_v = ll_level[j] if ll_level is not None else None
                        if lev_v is None or (isinstance(lev_v, float) and np.isnan(lev_v)):
                            # بداية التاريخ بلا خط مقاومة — بوابة مفتوحة (نفس
                            # دلالات آلة 15m عند both_up قبل أول موجة هابطة)
                            gate_open = True
                            streak = 0
                    lev_v = ll_level[j] if ll_level is not None else None
                    level_now = float(lev_v) if (lev_v is not None and not (isinstance(lev_v, float) and np.isnan(lev_v))) else float("nan")
                    prev_p = p
                if (not gate_open) and (not np.isnan(level_now)):
                    cj = float(close_x[j])
                    oj = float(open_x[j])
                    if cj > oj and cj >= level_now:
                        streak += 1
                        if streak >= green_confirm:
                            gate_open = True
                            streak = 0
                            ll_break_1m[j] = 1.0
                            first_j = j - green_confirm + 1
                            breakouts.append({
                                "bar": int(j),
                                "time": int(ts_exec[j].timestamp() * 1000),
                                "close": float(cj),
                                "gate_level": float(level_now),
                                "green_candles": [
                                    {
                                        "bar": int(k),
                                        "time": int(ts_exec[k].timestamp() * 1000),
                                        "open": float(open_x[k]),
                                        "close": float(close_x[k]),
                                    }
                                    for k in range(max(0, first_j), j + 1)
                                ],
                                "label_ar": (
                                    "فتح بوابة LL على فريم التنفيذ — إغلاق "
                                    f"{green_confirm} شمعة خضراء متتالية فوق الخط"
                                ),
                            })
                    else:
                        streak = 0
                ll_on_1m[j] = 1.0 if gate_open else 0.0

            ctx["ll_gate_1m"]["breakouts"] = breakouts
            ctx["ll_gate_1m"]["counts"] = {"breakouts": len(breakouts)}

            # 6) أعمدة البوابة/المنطقة على فريم التنفيذ + نسخ شفافة لقيم 15m
            for _pref in ("ind_zzfetqe_", "ind_zzfetq_"):
                _zone = f"{_pref}zone_on"
                _zenter = f"{_pref}zone_enter"
                _llon = f"{_pref}ll_gate_on"
                _llbrk = f"{_pref}ll_gate_break"
                if _zone in exec_df.columns:
                    exec_df[f"{_zone}_m15"] = exec_df[_zone]
                    exec_df[_zone] = ll_on_1m
                if _zenter in exec_df.columns:
                    exec_df[_zenter] = ll_break_1m
                if _llon in exec_df.columns:
                    exec_df[f"{_llon}_m15"] = exec_df[_llon]
                    exec_df[_llon] = ll_on_1m
                if _llbrk in exec_df.columns:
                    exec_df[_llbrk] = ll_break_1m

            # 7) إعادة تركيب أعمدة الدخول s1/s2/s3 على فريم التنفيذ بالبوابة
            #    الجديدة: نمط الدخول الترندي (نهائي/ممنوع منطقة/ممنوع رصة EMA
            #    من آخر شريط 15m مكتمل) ∧ بوابة LL المفتوحة (شموع خضراء فوق
            #    الخط) ∧ رصة EMA — أي أن الحدث الترندي يبقى من فريم الشارت
            #    والبوابة تُفتح/تُغلق على فريم التنفيذ («s1,s2,s3 بدخول دقيقه»).
            ema_cells = set()
            try:
                for _ind_cfg in ((config.strategy_config or {}).get("indicators") or []):
                    if isinstance(_ind_cfg, dict) and "quantum_ema" in str(_ind_cfg.get("name") or ""):
                        _eg = (_ind_cfg.get("params") or {}).get("ema_gate")
                        if isinstance(_eg, list):
                            ema_cells = {str(x).strip().lower() for x in _eg}
                        break
            except Exception:  # noqa: BLE001
                ema_cells = set()

            if stack_ok is None:
                stack_ok = np.ones(n_exec, dtype=np.float64)
            stack_ok_v = np.where(np.isnan(stack_ok), 1.0, stack_ok)

            for _pref in ("ind_zzfetqe_", "ind_zzfetq_"):
                _has_any = any(f"{_pref}entry_s{n}" in exec_df.columns for n in (1, 2, 3))
                if not _has_any:
                    continue
                entry_any = np.zeros(n_exec, dtype=np.float64)
                for n in (1, 2, 3):
                    _ecol = f"{_pref}entry_s{n}"
                    if _ecol not in exec_df.columns:
                        continue
                    _final = np.nan_to_num(
                        pd.to_numeric(exec_df[_ecol], errors="coerce")
                        .to_numpy(dtype=np.float64), nan=0.0)
                    _zb = _zbc = _eb = np.zeros(n_exec)
                    _zbcol = f"{_pref}entry_zblocked_s{n}"
                    if _zbcol in exec_df.columns:
                        _zb = np.nan_to_num(
                            pd.to_numeric(exec_df[_zbcol], errors="coerce")
                            .to_numpy(dtype=np.float64), nan=0.0)
                    _ebcol = f"{_pref}entry_eblocked_s{n}"
                    if _ebcol in exec_df.columns:
                        _eb = np.nan_to_num(
                            pd.to_numeric(exec_df[_ebcol], errors="coerce")
                            .to_numpy(dtype=np.float64), nan=0.0)
                    # الحدث الترندي (قبل بوابة المنطقة) من آخر شريط 15m مكتمل
                    _trendy = ((_final > 0.5) | (_zb > 0.5) | (_eb > 0.5)).astype(np.float64)
                    _ema_ok = np.ones(n_exec, dtype=np.float64)
                    if f"s{n}" in ema_cells:
                        _ema_ok = (stack_ok_v > 0.5).astype(np.float64)
                    _entry_1m = ((_trendy > 0.5) & (_ema_ok > 0.5) & (ll_on_1m > 0.5)).astype(np.float64)
                    exec_df[f"{_ecol}_m15"] = exec_df[_ecol]
                    exec_df[_ecol] = _entry_1m
                    entry_any = np.maximum(entry_any, _entry_1m)
                _acol = f"{_pref}entry"
                if _acol in exec_df.columns:
                    exec_df[f"{_acol}_m15"] = exec_df[_acol]
                    exec_df[_acol] = entry_any

        # خرائط الأبوة دائماً في السياق (تخدم إسقاط أحداث SPLIT-ZZ1 على
        # شموع التنفيذ وغير ذلك — حتى في غير وضع LL)
        ctx["parent_idx"] = parent_idx
        logger.info(
            "EXEC-1M: %s — %d شمعة تنفيذ %s مبنية ومسقطة سببياً على %d شريط "
            "%s (بوابة LL %s — %d اختراق بشموع خضراء)",
            symbol, n_exec, exec_label, n15, config.timeframe,
            "مفعلة" if ll_mode else "غير مفعلة (zone_mode ليس ll_high_break)",
            len(ctx["ll_gate_1m"]["breakouts"]))
        return exec_df, ctx

    async def _compute_structure_split_events(
        self,
        symbol: str,
        config: "BacktestConfig",
        data: pd.DataFrame,
        rules: List[Dict[str, Any]],
    ) -> Tuple[List[Optional[List[float]]], List[Optional[Dict[str, Any]]]]:
        """✅ SPLIT-ZZ1 — حساب أحداث انعكاس هيكل الزقزاق لكل قاعدة (بأطوال data).

        لكل قاعدة (resolution/length):
          · «same» أو فريم مساوٍ لفريم الشارت ⇒ compute_zone_exit_same —
            نفس آلة الكمومية (زقزاق ترندي + آلة المنطقة) على شموع الشارت
            مباشرة (مطابقة بت-بت لأحداث zone_exit الأصلية عند نفس العيار).
          · فريم أعلى ⇒ compute_zone_exit_mtf (تجميع صاعد من شموع الشارت).
          · فريم أدق ⇒ شموع حقيقية من طبقة البيانات (سياق
            set_zone_exit_ltf_context حول الحساب فقط — بلا تسريب).
        الفريمات الأدق المطلوبة تُجلب هنا مباشرة (هذا الحساب يجري داخل
        _simulate_with_strategy بعد إعداد المؤشرات — خارج نافذة سياق
        _prepare_indicators_with_ltf_exit) — كل الحساب داخل try/finally
        يمسح السياق دائماً (لا حالة بين المهام/الرموز أبداً).

        يرجع (أعلام الأحداث لكل قاعدة بأطوال شموع القاعدة، ميتا لكل قاعدة).
        الفشل الدفاعي لقاعدة ⇒ (None, None) — المستدعي يسقطها بأعلام صفرية
        (قاعدة ميتة — لا بيع جزئي منها، ولا كسر للمحرك أبداً).
        """
        from app.services.indicators.overlays_mtf_ema import _parse_resolution
        from app.services.indicators.overlays_zone_exit_mtf import (
            clear_zone_exit_ltf_context,
            compute_zone_exit_mtf,
            compute_zone_exit_same,
            set_zone_exit_ltf_context,
        )

        chart_step: Optional[int] = None
        try:
            chart_step = _parse_resolution(str(config.timeframe)).get("step_ms")
        except Exception:  # noqa: BLE001 — تحليل عرَضي
            chart_step = None

        # فريمات أدق مطلوبة (سياق بيانات حقيقية) — فقط للفريمات المفهومة
        ltf_labels: List[str] = []
        seen: set = set()
        classified: List[Tuple[bool, str, int]] = []  # (is_same, label, step|None)
        for r in rules:
            res = str(r["resolution"])
            if res == "same" or chart_step is None:
                classified.append((True, "same", None))
                continue
            try:
                info = _parse_resolution(res)
                step = info.get("step_ms")
                label = info.get("label") or res
            except Exception:  # noqa: BLE001 — فريم غير مفهوم ⇒ دفاعي: same
                logger.warning(
                    "SPLIT-ZZ1: resolution '%s' غير مفهومة — القاعدة تُحسب على "
                    "فريم الشارت نفسه (same) دفاعياً", res)
                classified.append((True, "same", None))
                continue
            if step is not None and chart_step is not None and step == chart_step:
                classified.append((True, "same", None))
            else:
                classified.append((False, label, step))
                if (step is not None and chart_step is not None
                        and step < chart_step and label not in seen):
                    seen.add(label)
                    ltf_labels.append(label)

        # جلب شموع الفريمات الأدق الحقيقية + تسجيل السياق حول الحساب فقط
        events_out: List[Optional[List[float]]] = []
        meta_out: List[Optional[Dict[str, Any]]] = []
        ltf_map: Dict[str, Any] = {}
        if ltf_labels:
            ltf_map = await self._fetch_zone_exit_ltf_candles(
                symbol, config, ltf_labels)
        for label, candles in ltf_map.items():
            set_zone_exit_ltf_context(candles, label)
        try:
            for idx, r in enumerate(rules):
                is_same, label, _step = classified[idx]
                try:
                    if is_same:
                        zx = compute_zone_exit_same(
                            data, length=int(r["length"]))
                    else:
                        zx = compute_zone_exit_mtf(
                            data, resolution=label, length=int(r["length"]))
                except Exception:  # noqa: BLE001 — لا تكسر المحرك أبداً
                    logger.exception(
                        "SPLIT-ZZ1: فشل حساب قاعدة الانعكاس %s (L%s) — القاعدة "
                        "تُسقط دفاعياً", label, r["length"])
                    events_out.append(None)
                    meta_out.append({
                        "resolution": label, "length": int(r["length"]),
                        "dropped_reason": "compute_exception",
                    })
                    continue
                if zx is None:
                    events_out.append(None)
                    meta_out.append({
                        "resolution": label, "length": int(r["length"]),
                        "dropped_reason": "compute_returned_none",
                    })
                    continue
                events_out.append(list(zx["zone_exit"]))
                meta_out.append({
                    "resolution": (label if not is_same else
                                  (zx.get("meta") or {}).get("resolution", "same")),
                    "length": int(r["length"]),
                    "size_percent": float(r["size_pct"]),
                    "rule_label": (r.get("name") or
                                   f"structure:{label}·L{int(r['length'])}"),
                    "mode": "same" if is_same else "mtf",
                    "events_total": int(sum(
                        (v or 0.0) for v in zx["zone_exit"])),
                    "meta": (zx.get("meta") or {}),
                })
            return events_out, meta_out
        finally:
            clear_zone_exit_ltf_context()

    async def _prepare_indicators_with_ltf_exit(
        self,
        symbol: str,
        config: "BacktestConfig",
        data: pd.DataFrame,
        strategy_engine,
    ) -> pd.DataFrame:
        """_prepare_indicators مع سياق فريم أدق لهيكل الخروج (إن طُلب فقط).

        لا فريم أدق مطلوب ⇒ النداء الأصلي مباشرة (سلوك بت-بت بلا أي
        نداء/جلب/سياق إضافي). فريم أدق مطلوب ⇒ يُجلب ويُسجَّل في السياق ثم
        يُمسح في finally (لا تسريب حالة بين المهام/الرموز أبداً).
        """
        resolutions = self._requested_ltf_exit_resolutions(config)
        # ✅ LMR-GATES1 — فريمات إحماء حقيقية (1D/3D...) لمؤشر lmr_gates
        # إن وُجد في تكوين الاستراتيجية (غيابه ⇒ {} — بلا أي جلب).
        lmr_contexts = self._requested_lmr_htf_contexts(config)
        if not resolutions and not lmr_contexts:
            return await strategy_engine._prepare_indicators(data)
        ltf_map = await self._fetch_zone_exit_ltf_candles(symbol, config, resolutions) \
            if resolutions else {}
        lmr_map = await self._fetch_lmr_htf_candles(symbol, config, lmr_contexts) \
            if lmr_contexts else {}
        if not ltf_map and not lmr_map:
            return await strategy_engine._prepare_indicators(data)
        from app.services.indicators.overlays_zone_exit_mtf import (
            clear_zone_exit_ltf_context,
            set_zone_exit_ltf_context,
        )
        from app.services.indicators.overlays_lmr_gates import (
            clear_lmr_htf_context as _clear_lmr_ctx,
            set_lmr_htf_context as _set_lmr_ctx,
        )
        for label, candles in ltf_map.items():
            set_zone_exit_ltf_context(candles, label)
        for label, candles in lmr_map.items():
            _set_lmr_ctx(candles, label)
        try:
            return await strategy_engine._prepare_indicators(data)
        finally:
            clear_zone_exit_ltf_context()
            _clear_lmr_ctx()

    async def _simulate_with_strategy(
        self,
        symbol: str,
        data: pd.DataFrame,
        config: BacktestConfig,
        initial_capital: float
    ) -> Tuple[List[Trade], List[float], List[VisualCandle], List[dict]]:
        """
        نموذج "Next Bar Open" (مثل TradingView)
        يمنع دخول وخروج الصفقة في نفس الشمعة.
        يحلل مشكلة الـ Commission والحقول المفقودة.
        """
        trades = []
        equity_curve = [initial_capital]
        current_capital = initial_capital
        visual_candles = []
        _VISUAL_CAP = 20000
        _VISUAL_EVENT_WINDOW = 120  # ✅ SMART-VISUAL-WINDOW1: ±120 شمعة 1m كاملة حول كل دخول/خروج/إشارة
        _visual_emitted_indices: set = set()
        _visual_post_until: int = -1
        _visual_backfilled_any: bool = False
        trade_points = []
        render_data = {}
        volume_bars_dict = {}
        climax_points_dict = {}
        
        if len(data) < 50:
            return trades, equity_curve, visual_candles, trade_points


        # ✅ float64 وليس float32 — دقة الحسابات للعملات الرقمية (أسعار كبيرة + كسور صغيرة)
        open_prices = data['open'].values.astype(np.float64)
        high_prices = data['high'].values.astype(np.float64)
        low_prices = data['low'].values.astype(np.float64)
        close_prices = data['close'].values.astype(np.float64)
        volume_vals = data['volume'].values.astype(np.float64)

        # تحويل التواريخ مرة واحدة
        timestamps_sec = [int(ts.timestamp()) for ts in data.index]

        # ✅ SMART-VISUAL-WINDOW1 (أمر صاحب القرار 2026-12-08):
        # - أي اختبار طوله <= 20,000 شمعة (~14 يوماً على 1m): visual_step = 1 (100% كامل بدون اختصار).
        # - الاختبارات الطويلة (> 20,000 شمعة): تُختصر الفترات الخاملة فقط لمنع OOM،
        #   بينما تُحفظ كل شموع الدقيقة 1m كاملة ضمن نافذة ±120 شمعة حول كل دخول وخروج وإشارة.
        visual_step = max(1, len(data) // _VISUAL_CAP)



        try:
            # ✅ الجولة 12 (هوت-فكس): الحمولات الفارغة (indicators=[] وentry_rules=[]
            # وexit_rules=[]) — مثل اختبار قبول WINUSDT في بند 5-ب.2 — كانت تفشل
            # في StrategyConfig ("At least one entry rule is required") بعد تحويل
            # الصمت إلى خطأ صريح. الآن: استراتيجية فارغة = وضع "بدون إشارات"
            # (محرك محايد يُرجع HOLD دائماً) — الشموع تُعاد كاملة بدقة سنتها
            # وصفقات صفر، وهي الطريقة الصحيحة لاختبار دقة الأسعار والبيانات.
            _sc = dict(config.strategy_config or {})
            _is_empty_strategy = not (
                _sc.get("indicators") or _sc.get("entry_rules")
                or _sc.get("exit_rules") or _sc.get("filter_rules")
            )
            if _is_empty_strategy:
                strategy_engine = _NoopStrategyEngine()
                full_calculated_data = data
                strategy_engine.full_data = full_calculated_data
                logger.info(f"[{symbol}] empty strategy_config → no-signal mode (price-only run)")
            else:
                strategy_config_obj = StrategyConfigSchema(**config.strategy_config)
                strategy_engine = StrategyEngine(strategy_config_obj)
                # ✅ ZONE-EXIT-LTF1 — فريم أدق حقيقي لهيكل الخروج (إن طُلب):
                # جلب شموع الفريم الأدق من طبقة البيانات وتسجيلها في سياق
                # المؤشر قبل حساب الأعمدة، ومسحها بعده (try/finally). غياب
                # الطلب ⇒ النداء الأصلي مباشرة بت-بت (لا أي فرق إطلاقاً).
                full_calculated_data = await self._prepare_indicators_with_ltf_exit(
                    symbol, config, data, strategy_engine)
                strategy_engine.full_data = full_calculated_data
                # ✅ R77 — التقاط صدى بوابة الزخم لهذا الرمز (قسم osc كامل):
                # عدادات خام/نهائي/ممنوع + التحذيرات + حالات النسخ — يصل
                # إلى math_audit.momentum_gate في النتيجة النهائية.
                # (self-initializing: يعمل حتى لو لم يمرّ run_backest —
                # استدعاء مباشر للدالة/اختبارات محلية.)
                try:
                    _echo_map = getattr(self, "_r77_osc_echo_by_symbol", None)
                    if not isinstance(_echo_map, dict):
                        _echo_map = {}
                        self._r77_osc_echo_by_symbol = _echo_map
                    _echo_map[symbol] = (
                        getattr(strategy_engine, "indicator_sections", None) or {}
                    ).get("zzfib_e2e_trendy_quantum_ema_mom") or None
                except Exception:
                    pass
                # ✅ B9-T100-GATE1 — التقاط قسم رسومات الترند لهذا الرمز
                # (إحداثيات كل خط وُلد لكل فترة: x/t/y للطرفين + الميل +
                # لحظة الولادة + الإحلال — «الترند يرسل إحداثياته للباك اند»
                # حرفياً) من indicator_sections لمحرك الاستراتيجية — تصل إلى
                # نتيجة الباك-تست في chart_data.trend_lines كي يرسمها الفرونت.
                # غياب trend_fractal في الاستراتيجية ⇒ None (بت-بت مع السابق).
                try:
                    _trf_map = getattr(self, "_trf_drawings_by_symbol", None)
                    if not isinstance(_trf_map, dict):
                        _trf_map = {}
                        self._trf_drawings_by_symbol = _trf_map
                    _trf_map[symbol] = (
                        getattr(strategy_engine, "indicator_sections", None) or {}
                    ).get("trend_fractal") or None
                except Exception:
                    pass
                # ✅ LL-BREAK-GATE1 — التقاط قسم رسم بوابة «تجاوز أدنى قمة (LL)» لهذا الرمز
                try:
                    _ll_map = getattr(self, "_ll_gate_drawings_by_symbol", None)
                    if not isinstance(_ll_map, dict):
                        _ll_map = {}
                        self._ll_gate_drawings_by_symbol = _ll_map
                    _ll_map[symbol] = (
                        getattr(strategy_engine, "indicator_sections", None) or {}
                    ).get("ll_break_gate") or None
                except Exception:
                    pass
                # ✅ MTF-STRUCT1 — التقاط إحداثيات الزقزاق + الفيبو (15m/1m) للرسم على شارت الباك-تست
                try:
                    _st_map = getattr(self, "_structure_drawings_by_symbol", None)
                    if not isinstance(_st_map, dict):
                        _st_map = {}
                        self._structure_drawings_by_symbol = _st_map
                    _st_map[symbol] = (
                        getattr(strategy_engine, "indicator_sections", None) or {}
                    ).get("structure_drawings") or None
                except Exception:
                    pass
                # ✅ LMR-GATES1 — التقاط قسم بوابة MACD الحية + RSI الحية
                # (صدى المعاملات + الإسقاط live + أحداث العبور الصعودي +
                # فترات فتح البوابة + مصدر الإحماء) من indicator_sections
                # لمحرك الاستراتيجية — يصل إلى نتيجة الباك-تست في
                # chart_data.lmr_gates كي يرسمه/يقرأه الفرونت. غياب lmr_gates
                # في الاستراتيجية ⇒ None (بت-بت مع السابق).
                try:
                    _lmr_map = getattr(self, "_lmr_drawings_by_symbol", None)
                    if not isinstance(_lmr_map, dict):
                        _lmr_map = {}
                        self._lmr_drawings_by_symbol = _lmr_map
                    _lmr_map[symbol] = (
                        getattr(strategy_engine, "indicator_sections", None) or {}
                    ).get("lmr_gates") or None
                except Exception:
                    pass

            render_data = {}
            volume_bars_dict = {}
            climax_points_dict = {}


        except Exception as e:
            # ✅ الجولة 12: لا صمت بعد اليوم — كان أي فشل تهيئة يعيد 0 صفقة بصمت
            # (مثل شكل composite غير المعروف). الآن الخطأ واضح ويظهر في /status.
            logger.exception(f"CRITICAL ERROR IN STRATEGY INIT: {e}")
            raise ValueError(
                f"فشل تهيئة الاستراتيجية في محرك الباك-تست: {e} — راجع شكل "
                '{"type": "and" | "or", "conditions": [...]} وأسماء المؤشرات '
                "(استخدم POST /api/v1/strategies1/validate للتحقق المسبق)"
            ) from e

        # ==============================================================
        # ✅ EXEC-1M — فريم تنفيذ الشارت على الدقيقة (عقد اختياري):
        # execution_timeframe (مثلاً "1m" مع شارت 15m) ⇒ نُبني إطار شموع
        # التنفيذ الحقيقية مع إسقاط سببي لكل أعمدة فريم الشارت (الفيبو
        # والزقزاق وخط ll_high_break تبقى محسوبة على 15m كما هي)، وبوابة
        # LL تُفتح على شموع التنفيذ بإغلاق شمعتين خضراء متتاليتين فوق
        # الخط، وأعمدة دخول s1/s2/s3 تُعاد تركيبتها بهذه البوابة — ثم
        # تصبح حلقة المحاكاة الرئيسية كلها (تقييم القواعد + التنفيذ +
        # إدارة المخاطر + الرسومات) على شموع فريم التنفيذ («الشارت فريم
        # دقيقه»). غياب الحقل ⇒ هذه الكتلة لا تعمل أصلاً والحلقة تبقى
        # على شموع فريم الشارت بت-بت (صفر فرق على أي تكوين قائم).
        # فشل جلب شموع فريم التنفيذ ⇒ سقوط دفاعي كامل إلى سلوك فريم
        # الشارت التاريخي (تشغيل صحيح دائماً — لا كسر أبداً).
        # ==============================================================
        _data15 = data
        _exec1m_on = False
        _exec1m_label: Optional[str] = None
        _exec1m_ctx: Dict[str, Any] = {}
        try:
            _exec1m_label = self._requested_execution_timeframe(config)
        except Exception:  # noqa: BLE001 — عقد مُتحقق مسبقاً في السكيما
            _exec1m_label = None
        if _exec1m_label is not None:
            try:
                data_exec, _exec1m_ctx = await self._build_execution_ltf_frame(
                    symbol, config, _data15, full_calculated_data, _exec1m_label)
            except Exception:  # noqa: BLE001 — سقوط دفاعي (لا كسر للجولة)
                logger.exception(
                    "EXEC-1M: فشل بناء إطار التنفيذ (%s) — سقوط دفاعي إلى "
                    "سلوك فريم الشارت التاريخي", symbol)
                data_exec = None
            if data_exec is not None and len(data_exec) >= 50:
                _exec1m_on = True
                data = data_exec
                full_calculated_data = data_exec
                strategy_engine.full_data = data_exec
                # إعادة اشتقاق مصفوفات الحلقة على شموع فريم التنفيذ
                open_prices = data['open'].values.astype(np.float64)
                high_prices = data['high'].values.astype(np.float64)
                low_prices = data['low'].values.astype(np.float64)
                close_prices = data['close'].values.astype(np.float64)
                volume_vals = data['volume'].values.astype(np.float64)
                timestamps_sec = [int(ts.timestamp()) for ts in data.index]
                # ✅ SMART-VISUAL-WINDOW1: نفس القاعدة الذكية على فريم التنفيذ
                visual_step = max(1, len(data) // _VISUAL_CAP)
                try:
                    _x1_map = getattr(self, "_exec1m_ctx_by_symbol", None)
                    if not isinstance(_x1_map, dict):
                        _x1_map = {}
                        self._exec1m_ctx_by_symbol = _x1_map
                    _x1_map[symbol] = _exec1m_ctx
                except Exception:  # noqa: BLE001
                    pass
                logger.info(
                    "EXEC-1M: %s — حلقة المحاكاة الآن على %d شمعة %s "
                    "(الاستراتيجية 15m مسقطة سببياً)",
                    symbol, len(data), _exec1m_label)
            else:
                logger.warning(
                    "EXEC-1M: إطار التنفيذ غير متاح (%s) — السلوك التاريخي "
                    "على شموع فريم الشارت يسود", symbol)



        # ✅ بيانات render الآن على المحرك (render_metadata) بدل df.attrs —
        # df.attrs كان يسبب deepcopy لكل وصول عمود (O(n²) إجمالاً)
        render_data = {}
        engine_render = getattr(strategy_engine, 'render_metadata', None)
        if engine_render:
            render_data = engine_render
        elif hasattr(full_calculated_data, 'attrs'):
            render_data = full_calculated_data.attrs.get('volume_climax_render', {})
            
        if render_data:
            # إنشاء قواميس للبحث السريع
            for bar in render_data.get('volume_bars', []):
                # الوقت في render_data هو بالثواني (كما طبع: 1767560400)
                volume_bars_dict[bar['time']] = bar
            
            for point in render_data.get('climax_points', []):
                climax_points_dict[point['time']] = point
            
        # ==============================================================
        # ✅ B9-T100-GATE1 — بوابات التنفيذ عند الدخول (عقد اختياري في
        # strategy_config.execution_gates — طلب صاحب القرار حرفياً: «لا
        # دخول في الصفقة والسعر ما زال تحت خط ترند 100»).
        #
        # الدلالة: قبل فتح أي مركز جديد نتحقق أن سعر التنفيذ (في نموذج
        # next_open: open شمعة الدخول — نفس السعر الذي ترسمه الواجهة عند
        # نقطة الدخول على الشارت) فوق قيمة عمود الخط عند شمعة التنفيذ
        # نفسها. سببية كاملة (لا استشراف): القيمة مقروءة من الشمعة الحالية
        # فقط — نفس ما يفعله بوت حي قبل وضع الأمر لحظة التنفيذ.
        #
        # عقد اختياري بحت: غياب execution_gates ⇒ قائمة فارغة ⇒ الدالة
        # ترجع None دائماً ⇒ السلوك التاريخي بت-بت تماماً (صفر فرق على أي
        # استراتيجية قائمة — كل الاستراتيجيات الأخرى لا تُلمس إطلاقاً).
        # ==============================================================
        _exec_gates: List[Dict[str, Any]] = []
        try:
            _raw_gates = (config.strategy_config or {}).get("execution_gates")
            if isinstance(_raw_gates, list):
                for _g in _raw_gates:
                    if not isinstance(_g, dict) or _g.get("enabled") is False:
                        continue
                    if str(_g.get("on", "entry")).strip().lower() != "entry":
                        continue
                    _col = str(_g.get("column") or "").strip()
                    _req = str(_g.get("require", "price_above")).strip().lower()
                    # ✅ TRF-CONFLUENCE1 — بوابة تزامن الاختراقات: نافذة
                    # lookback يجتمع فيها كسر خط الترند الفركتالي (الأهم
                    # فالأهم) مع كسر خط LL وعبور فيبو 61 و(اختياريًا) كسر
                    # التريلينق. لا تعتمد على عمود واحد ⇒ «column» رمزي
                    # (confluence) ولا يُفحص في _gate_cols_arrays.
                    _is_conf_gate = (_req == "confluence_sync")
                    if not _col and not _is_conf_gate:
                        continue
                    if _req not in ("price_above", "price_below",
                                    # ✅ LMR-GATES1 — بوابات قيمية: قيمة العمود
                                    # نفسها فوق/تحت عتبة (مثل ind_lmr_gate > 0.5 —
                                    # بوابة MACD/RSI الحية قبل أي شراء).
                                    "value_above", "value_below",
                                    # ✅ TRF-CONFLUENCE1 — بوابة التزامن.
                                    "confluence_sync"):
                        continue
                    _thr = 0.5
                    if _req in ("value_above", "value_below"):
                        try:
                            _thr = float(_g.get("value", _g.get("threshold", 0.5)))
                        except (TypeError, ValueError):
                            _thr = 0.5
                    _gate_d: Dict[str, Any] = {
                        "name": str(_g.get("name") or f"gate:{_col or 'confluence'}"),
                        "side": str(_g.get("side", "both")).strip().lower(),
                        "column": _col or "confluence",
                        "require": _req,
                        "value": float(_thr),
                    }
                    if _is_conf_gate:
                        _gate_d["confluence"] = _norm_conf_gate_cfg(
                            _g.get("confluence") or {})
                    _exec_gates.append(_gate_d)
        except Exception:
            _exec_gates = []
        _exec_gates_active = bool(_exec_gates)
        _gate_cols_arrays: Dict[str, Optional[np.ndarray]] = {}
        # ✅ TRF-CONFLUENCE1 — مخازن أحداث التزامن (لكل بوابة تزامن):
        # أحداث اختراق خطوط الترند الفركتالية لكل فترة + أحداث كسر LL +
        # أحداث عبور فيبو 0.618 (تُشتق من عمود قيمة الخط والإغلاقات) +
        # أعمدة التريلينق (أشرطة كسر التريلينق تُسجَّل من حلقة التنفيذ
        # نفسها — قائمة حية تُقرأ لحظة تقييم البوابة).
        _conf_state_by_gate: Dict[str, Dict[str, Any]] = {}
        _conf_trail_break_bars: List[int] = []
        if _exec_gates_active:
            for _g in _exec_gates:
                _c = _g["column"]
                if _g.get("require") == "confluence_sync":
                    # ✅ TRF-CONFLUENCE1 — بوابة تزامن: لا تعتمد على عمود
                    # واحد — تجهيز مخازن أحداثها بدلاً من عمود رمزي.
                    _conf = _g.get("confluence") or {}
                    try:
                        _fc: Dict[str, Any] = {
                            "cfg": dict(_conf),
                            "trf_events": {},      # period -> np.ndarray(0/1)
                            "ll_events": None,     # np.ndarray(0/1) أو None
                            "fib61_events": None,  # np.ndarray(0/1) أو None
                            "fib61_col_used": None,
                            "ll_col_used": None,
                            "close_arr": None,
                            "warnings": [],
                        }
                        _N = len(data)
                        # أحداث اختراق الترند الفركتالي لكل فترة (الأهم فالأهم)
                        for _p in _conf.get("trf_periods") or []:
                            _colname = f"ind_trf_p{int(_p)}_{_conf.get('trf_event')}"
                            if _colname in full_calculated_data.columns:
                                _fc["trf_events"][int(_p)] = (
                                    pd.to_numeric(full_calculated_data[_colname],
                                                  errors="coerce")
                                    .fillna(0.0).to_numpy(dtype=np.float64)
                                )
                            else:
                                _fc["warnings"].append(
                                    f"عمود الترند الفركتالي {_colname} غير موجود — "
                                    "تُعامل الفترة كأن لم يخترق (تحقق من مؤشر trend_fractal)"
                                )
                        # أحداث كسر خط LL — حل تلقائي للأعمدة المعروفة
                        _ll_cands = ([_conf.get("ll_break_column")]
                                     if _conf.get("ll_break_column") else []) or [
                            "ind_zzfetqe_ll_gate_break",
                            "ind_zzfetq_ll_gate_break",
                        ]
                        for _ll_c in _ll_cands:
                            if _ll_c and _ll_c in full_calculated_data.columns:
                                _fc["ll_events"] = (
                                    pd.to_numeric(full_calculated_data[_ll_c],
                                                  errors="coerce")
                                    .fillna(0.0).to_numpy(dtype=np.float64)
                                )
                                _fc["ll_col_used"] = _ll_c
                                break
                        if _fc["ll_events"] is None and _conf.get("require_ll_break"):
                            _fc["warnings"].append(
                                "عمود كسر خط LL غير موجود (ind_zzfetqe_ll_gate_break) — "
                                "شرط كسر LL سيرفض تحفظاً"
                            )
                        # عبور فيبو 0.618 صعودًا — تُشتق من قيمة الخط والإغلاقات
                        _fib_cands = ([_conf.get("fib61_column")]
                                      if _conf.get("fib61_column") else []) or [
                            "ind_zzfetq_level_0618",
                            "ind_zzfet_level_0618",
                        ]
                        _close_arr = (pd.to_numeric(full_calculated_data["close"],
                                                    errors="coerce")
                                      .to_numpy(dtype=np.float64)
                                      if "close" in full_calculated_data.columns else None)
                        _fc["close_arr"] = _close_arr
                        for _fib_c in _fib_cands:
                            if (_fib_c and _fib_c in full_calculated_data.columns
                                    and _close_arr is not None):
                                _fib_arr = (
                                    pd.to_numeric(full_calculated_data[_fib_c],
                                                  errors="coerce")
                                    .to_numpy(dtype=np.float64)
                                )
                                # حدث العبور الصعودي: close[i] > level[i] ∧
                                # close[i-1] ≤ level[i-1] (كلا القيمتين صالحتان)
                                _ev = np.zeros(_N, dtype=np.float64)
                                for _i in range(1, _N):
                                    _lv0 = _fib_arr[_i - 1]
                                    _lv1 = _fib_arr[_i]
                                    if (not np.isnan(_lv0)) and (not np.isnan(_lv1)):
                                        _c0 = _close_arr[_i - 1]
                                        _c1 = _close_arr[_i]
                                        if (not np.isnan(_c0)) and (not np.isnan(_c1)):
                                            if _c1 > _lv1 and _c0 <= _lv0:
                                                _ev[_i] = 1.0
                                _fc["fib61_events"] = _ev
                                _fc["fib61_col_used"] = _fib_c
                                break
                        if _fc["fib61_events"] is None and _conf.get("require_fib61_cross"):
                            _fc["warnings"].append(
                                "عمود خط فيبو 0.618 غير موجود (ind_zzfetq_level_0618) "
                                "أو عمود close غير متاح — شرط عبور فيبو 61 سيرفض تحفظاً"
                            )
                        _conf_state_by_gate[_g["name"]] = _fc
                    except Exception:
                        logger.exception(
                            "TRF-CONFLUENCE1: فشل تجهيز مخزن أحداث التزامن للبوابة %s",
                            _g.get("name"),
                        )
                        _conf_state_by_gate[_g["name"]] = {
                            "cfg": dict(_conf), "trf_events": {},
                            "ll_events": None, "fib61_events": None,
                            "fib61_col_used": None, "ll_col_used": None,
                            "close_arr": None,
                            "warnings": ["فشل التجهيز — البوابة سترفض تحفظاً"],
                        }
                    continue
                if _c in _gate_cols_arrays:
                    continue
                try:
                    if _c in full_calculated_data.columns:
                        _gate_cols_arrays[_c] = pd.to_numeric(
                            full_calculated_data[_c], errors="coerce"
                        ).to_numpy(dtype=np.float64)
                    else:
                        _gate_cols_arrays[_c] = None
                        logger.warning(
                            "B9-T100-GATE1: عمود البوابة '%s' غير موجود في أعمدة "
                            "المؤشرات — البوابة سترفض الدخول تحفظاً (تحقق من اسم العمود)",
                            _c,
                        )
                except Exception:
                    _gate_cols_arrays[_c] = None

            # ✅ TV-FRACTAL-CLOSE1: تجهيز سلسلة الإغلاق لفحص إغلاق شمعة الإشارة فوق الترند الفركتالي
            _gate_close_arr = None
            try:
                if "close" in full_calculated_data.columns:
                    _gate_close_arr = pd.to_numeric(
                        full_calculated_data["close"], errors="coerce"
                    ).to_numpy(dtype=np.float64)
            except Exception:
                _gate_close_arr = None

            def _entry_gate_check(
                side: str, fill_px: float, bar_i: int,
                fill_at_close: bool = False,
            ) -> Optional[Dict[str, Any]]:
                """تقييم بوابات التنفيذ عند شمعة الدخول — None = مسموح، وإلا وصف الرفض.

                ✅ LMR-GATES1 — بوابات قيمية (value_above/value_below): قيمة
                العمود نفسها فوق/تحت العتبة (بوابات «قيمة جاهزة» مثل
                ind_lmr_gate — لا تعتمد على سعر التنفيذ). فهرس القراءة سببي
                بدقة لحظة التعبئة:
                  · تعبئة عند افتتاح شمعة الدخول (next_open): آخر قيمة معروفة
                    للبوت الحي = قيمة عمود شمعة الإغلاق السابقة (bar_i − 1).
                  · تعبئة عند إغلاق الشمعة نفسها (signal_close/الاختيار
                    الأخضر): القيمة المعروفة لحظتها = عمود الشمعة نفسها
                    (bar_i) — وهي قيمة حية تتضمن إغلاقها للتو.
                بوابات السعر (price_above/price_below) تظل تقرأ bar_i نفسه
                بت-بت مع السلوك التاريخي (لا أي تغيير عليها).
                """
                for _g in _exec_gates:
                    _side = _g["side"]
                    if _side == "long" and side != "LONG":
                        continue
                    if _side == "short" and side != "SHORT":
                        continue
                    # ✅ TRF-CONFLUENCE1 — بوابة تزامن الاختراقات: كسر خط
                    # الترند الفركتالي (الأهم فالأهم) + كسر LL + عبور فيبو 61
                    # (+ كسر التريلينق اختياريًا) داخل نافذة واحدة.
                    if _g["require"] == "confluence_sync":
                        _conf_blk = _conf_gate_eval(
                            _g, side, bar_i, fill_at_close)
                        if _conf_blk is not None:
                            return _conf_blk
                        continue
                    _is_value_gate = _g["require"] in ("value_above", "value_below")
                    _read_i = (bar_i if fill_at_close else max(0, bar_i - 1)) \
                        if _is_value_gate else bar_i
                    _arr = _gate_cols_arrays.get(_g["column"])
                    _line_v = None
                    if _arr is not None and 0 <= _read_i < len(_arr):
                        _lv = float(_arr[_read_i])
                        if not (np.isnan(_lv) or np.isinf(_lv)):
                            _line_v = _lv
                    if _line_v is None:
                        return {
                            "gate": _g["name"],
                            "column": _g["column"],
                            "line_value": None,
                            "fill_price": float(fill_px),
                            "reason": (
                                "بوابة التنفيذ: قيمة العمود غير متاحة عند لحظة "
                                "التعبئة — الدخول مرفوض تحفظاً (لا دخول بلا قيمة "
                                "قابلة للتحقق)"
                                if _is_value_gate else
                                "B9-T100-GATE1: قيمة الخط غير متاحة عند شمعة الدخول "
                                "— الدخول مرفوض تحفظاً (لا دخول بلا خط قابل للتحقق)"
                            ),
                        }
                    if _is_value_gate:
                        _thr = float(_g.get("value", 0.5))
                        _ok = (
                            (_line_v > _thr)
                            if _g["require"] == "value_above"
                            else (_line_v < _thr)
                        )
                        if not _ok:
                            return {
                                "gate": _g["name"],
                                "column": _g["column"],
                                "line_value": float(_line_v),
                                "threshold": float(_thr),
                                "fill_price": float(fill_px),
                                "reason": (
                                    "بوابة قيمية عند التنفيذ: قيمة العمود "
                                    f"{_g['column']} = {_line_v:.6g} ليست "
                                    f"{'فوق' if _g['require'] == 'value_above' else 'تحت'} "
                                    f"العتبة {_thr:.6g} — الدخول مرفوض"
                                ),
                            }
                        continue
                    _ok = (
                        (fill_px > _line_v)
                        if _g["require"] == "price_above"
                        else (fill_px < _line_v)
                    )
                    # ✅ TV-FRACTAL-CLOSE1: لاعتماد اختراق الترند الفركتالي العلوي (ind_trf_p*_upper)
                    # يجب أن تغلق شمعة الإشارة فوق الخط (signal_close > line_v) والسعر فوقه أيضاً!
                    _close_above_failed = False
                    if (
                        _ok
                        and _g["require"] == "price_above"
                        and str(_g.get("column", "")).startswith("ind_trf_p")
                        and str(_g.get("column", "")).endswith("_upper")
                        and _gate_close_arr is not None
                        and _arr is not None
                    ):
                        _sig_i = bar_i if fill_at_close else max(0, bar_i - 1)
                        if 0 <= _sig_i < len(_gate_close_arr) and _sig_i < len(_arr):
                            _sc = float(_gate_close_arr[_sig_i])
                            _sl = float(_arr[_sig_i])
                            if np.isnan(_sc) or np.isnan(_sl) or np.isinf(_sl) or not (_sc > _sl):
                                _ok = False
                                _close_above_failed = True
                    if not _ok:
                        return {
                            "gate": _g["name"],
                            "column": _g["column"],
                            "line_value": float(_line_v),
                            "fill_price": float(fill_px),
                            "margin_pct": (
                                float((fill_px - _line_v) / _line_v * 100.0)
                                if _line_v else 0.0
                            ),
                            "reason": (
                                "TV-FRACTAL-CLOSE1: شمعة الإشارة لم تُغلق فوق خط الترند الفركتالي — الدخول مرفوض"
                                if _close_above_failed else (
                                    "بوابة الترند عند التنفيذ: سعر الدخول تحت خط "
                                    "الترند — الدخول مرفوض (لا دخول والسعر تحت الخط)"
                                    if _g["require"] == "price_above"
                                    else "بوابة التنفيذ: سعر الدخول فوق الخط المطلوب — الدخول مرفوض"
                                )
                            ),
                        }
                return None

            def _conf_window_hit(ev_arr, end_i: int, lo_i: int) -> bool:
                """هل وقع أي حدث (1.0) داخل النافذة [lo_i..end_i]؟"""
                if ev_arr is None:
                    return False
                if end_i < 0 or lo_i > end_i:
                    return False
                _seg = ev_arr[lo_i:end_i + 1]
                if _seg.size == 0:
                    return False
                return bool((_seg > 0.5).any())

            def _conf_gate_eval(
                _g: Dict[str, Any], side: str, bar_i: int,
                fill_at_close: bool = False,
            ) -> Optional[Dict[str, Any]]:
                """✅ TRF-CONFLUENCE1 — تقييم بوابة تزامن الاختراقات عند التنفيذ.

                None = التزامن مكتمل (مسموح)، وإلا قاموس رفض شفاف.
                سببية كاملة: نافذة الأحداث تنتهي عند آخر شمعة معلومة للبوت
                (bar_i نفسه في signal_close، وbar_i−1 في next_open — نفس
                عقد البوابات القيمية).
                """
                _fc = _conf_state_by_gate.get(_g["name"])
                if not isinstance(_fc, dict):
                    return {
                        "gate": _g["name"],
                        "column": "confluence",
                        "line_value": None,
                        "reason": (
                            "TRF-CONFLUENCE1: مخزن أحداث التزامن غير متاح — "
                            "الدخول مرفوض تحفظاً"
                        ),
                    }
                _cfg = _fc.get("cfg") or {}
                _win = int(_cfg.get("window_bars") or 1)
                _end_i = bar_i if fill_at_close else max(0, bar_i - 1)
                _lo_i = max(0, _end_i - _win + 1)
                _misses: List[str] = []
                _audit: Dict[str, Any] = {
                    "window_bars": _win,
                    "window": [int(_lo_i), int(_end_i)],
                }
                # 1) اختراق خط الترند الفركتالي — الأهم فالأهم: نلتقط أفضل
                #    رتبة أهمية اخترقت داخل النافذة (الأول في القائمة = الأهم)
                _periods = list(_cfg.get("trf_periods") or [])
                _min_rank = int(_cfg.get("trf_min_rank") or 1)
                _best_rank = None
                _best_period = None
                for _rank, _p in enumerate(_periods, start=1):
                    _ev_arr = (_fc.get("trf_events") or {}).get(int(_p))
                    if _conf_window_hit(_ev_arr, _end_i, _lo_i):
                        _best_rank = _rank
                        _best_period = int(_p)
                        break
                _audit["trf_best_rank"] = _best_rank
                _audit["trf_best_period"] = _best_period
                _audit["trf_min_rank"] = _min_rank
                if _best_rank is None:
                    _misses.append(
                        f"لم يُخترق أي خط ترند فركتالي "
                        f"({', '.join(str(int(x)) for x in _periods)}) داخل النافذة"
                    )
                elif _best_rank > _min_rank:
                    _misses.append(
                        f"أهم خط مخترق داخل النافذة هو p{_best_period} "
                        f"(الرتبة {_best_rank}) — دون الرتبة المطلوبة "
                        f"{_min_rank} (الأهم فالأهم)"
                    )
                # 2) كسر خط LL (قمة أدنى قاع) داخل النافذة
                if _cfg.get("require_ll_break"):
                    _ll_hit = _conf_window_hit(_fc.get("ll_events"), _end_i, _lo_i)
                    _audit["ll_break_hit"] = _ll_hit
                    if not _ll_hit:
                        _misses.append("لم يُكسر خط LL (قمة أدنى قاع) داخل النافذة")
                # 3) عبور فيبو 0.618 صعودًا داخل النافذة
                if _cfg.get("require_fib61_cross"):
                    _fib_hit = _conf_window_hit(_fc.get("fib61_events"), _end_i, _lo_i)
                    _audit["fib61_cross_hit"] = _fib_hit
                    if not _fib_hit:
                        _misses.append("لم يُعبر خط فيبو 61 صعودًا داخل النافذة")
                # 4) كسر التريلينق داخل النافذة (اختياري/مطلوب/معطل)
                _tb_mode = str(_cfg.get("trailing_break") or "optional")
                if _tb_mode != "off":
                    _tb_bars = [b for b in _conf_trail_break_bars
                                 if _lo_i <= int(b) <= _end_i]
                    _audit["trailing_break_bars_in_window"] = [int(b) for b in _tb_bars]
                    if _tb_mode == "required" and not _tb_bars:
                        _misses.append("لم يُكسر خط التريلينق داخل النافذة (مطلوب)")
                if _misses:
                    return {
                        "gate": _g["name"],
                        "column": "confluence",
                        "line_value": None,
                        "fill_price": None,
                        "confluence_audit": _audit,
                        "reason": (
                            "TRF-CONFLUENCE1: التزامن غير مكتمل — "
                            + "؛ ".join(_misses)
                        ),
                    }
                return None
        else:
            # ✅ TV-FRACTAL-CLOSE1: تجهيز سلسلة الإغلاق لفحص إغلاق شمعة الإشارة فوق الترند الفركتالي
            _gate_close_arr = None
            try:
                if "close" in full_calculated_data.columns:
                    _gate_close_arr = pd.to_numeric(
                        full_calculated_data["close"], errors="coerce"
                    ).to_numpy(dtype=np.float64)
            except Exception:
                _gate_close_arr = None

            def _entry_gate_check(
                side: str, fill_px: float, bar_i: int,
            ) -> Optional[Dict[str, Any]]:
                return None

        # ✅ B9-T100-GATE1 — مخزن نقاط الدخول المرفوضة + إحصاء البوابة
        # (مرجع حي يُحدَّث داخل الحلقة — يُقرأ في _create_backtest_result).
        _skipped_store: List[Dict[str, Any]] = []
        _gate_stats_ref: Dict[str, Any] = {
            "active": _exec_gates_active,
            "gates": [g["name"] for g in _exec_gates],
            "checked": 0,
            "blocked": 0,
        }
        # ✅ TRF-CONFLUENCE1 — صدى عقد التزامن إلى math_audit.execution_gates
        # (النافذة + الفترات الأهم فالأهم + الأحداث المطلوبة + أوضاعها)
        _conf_gates_echo: List[Dict[str, Any]] = []
        for _g in _exec_gates:
            if _g.get("require") == "confluence_sync":
                _cc = dict(_g.get("confluence") or {})
                _fc_state = _conf_state_by_gate.get(_g["name"]) or {}
                _cc["ll_column_used"] = _fc_state.get("ll_col_used")
                _cc["fib61_column_used"] = _fc_state.get("fib61_col_used")
                _cc["warnings"] = _fc_state.get("warnings") or []
                _conf_gates_echo.append({
                    "name": _g["name"],
                    "confluence": _cc,
                })
        if _conf_gates_echo:
            _gate_stats_ref["confluence_gates"] = _conf_gates_echo
        try:
            _sk_map = getattr(self, "_gate_skipped_by_symbol", None)
            if not isinstance(_sk_map, dict):
                _sk_map = {}
                self._gate_skipped_by_symbol = _sk_map
            _sk_map[symbol] = _skipped_store
            _st_map = getattr(self, "_gate_stats_by_symbol", None)
            if not isinstance(_st_map, dict):
                _st_map = {}
                self._gate_stats_by_symbol = _st_map
            _st_map[symbol] = _gate_stats_ref
        except Exception:
            pass
    
        # حالة المحفظة (Portfolio State)
        current_state = 'NEUTRAL'
        entry_price = 0.0
        entry_time = None
        position_size = 0.0
        trade_id = None
        sl_price = 0.0
        tp_price = 0.0
        # ✅ ZONE-EXIT-ARM1 — الأطراف التراكمية منذ الدخول (لبوابة تفعيل قاعدة
        # الخروج بعد ربح X% فوق سعر الدخول): أقصى قمة/أدنى قاع لشموع ما بعد
        # فتح الصفقة. تُحدّثان كل شمعة قبل مرحلة التحليل، وتُمرّران ضمن
        # position_context للمحرك الاستراتيجي. غياب بوابة arm_after_gain_pct
        # في القواعد ⇒ لا تأثير إطلاقاً (بت-بت).
        arm_high_since_entry = 0.0
        arm_low_since_entry = 0.0
        cumulative_pnl = 0.0
        account_balance = initial_capital

        # ✅ R55 — سياسة المخاطر الفعلية (كونفيق نظيف):
        # الحقول غير المُرسلة = null = معطّلة. طلب المستخدم الحرفي:
        #   SL=0 أو SL=100 أو عدم الإرسال ⇒ تعطيل الستوب لوز كلياً
        #   TP=0 أو عدم الإرسال ⇒ تعطيل جني الربح
        # ✅ TP3-SLTRAIL1 — الستوب الحامي يتعايش مع التريلينق (طلب
        # المهندس محمد الحرفي: التصريف الثلاثي 4.7/7.4 + تريلينق-15 على
        # المرحلة الأخيرة + ستوب لوز 5): التريلينق يُلغي التيبي الكامل فقط
        # (سلوك R55 الموثّق) — أما الستوب الحامي فيبقى قاعًا صلبًا يعمل مع
        # التريلينق (لمسة داخل الشمعة تُغلق كامل الكمية عند سعر الستوب قبل
        # فحص إغلاق التريلينق — الحماية تتقدم القيادة سببيًا). غياب أحد
        # الحقلين ⇒ نفس سلوك اليوم بت-بت تمامًا.
        _sl_cfg = config.stop_loss_percent
        _tp_cfg = config.take_profit_percent
        _trail_cfg = config.trailing_stop_percent
        sl_active = _sl_cfg is not None and 0.0 < float(_sl_cfg) < 100.0
        tp_active = _tp_cfg is not None and float(_tp_cfg) > 0.0
        trail_active = _trail_cfg is not None and float(_trail_cfg) > 0.0
        # ✅ TP3-SLTRAIL1 — التريلينق يُلغي التيبي الكامل فقط؛ الستوب الحامي
        # (إن أُرسل) يتعايش معه (ميزة الجولة — بُعد واحد معزول نظيف).
        if trail_active:
            tp_active = False
        sl_frac = (float(_sl_cfg) / 100.0) if sl_active else None
        tp_frac = (float(_tp_cfg) / 100.0) if tp_active else None
        trail_frac = (float(_trail_cfg) / 100.0) if trail_active else None
        # ✅ TRAILMODE1 — نمط خط التريلينق: بلا بث ⇒ None ⇒ peak_pct
        # التاريخي بت-بت مع كل الحمولات القائمة (لا مفتاح يُبث إطلاقاً).
        _trail_mode = _trail_stop_mode(config)
        _trail_rise = (_trail_mode == "rise_pct")
        trail_peak = 0.0  # قمة التريلينق للمركز الأساسي (تبدأ من سعر الدخول)

        # ✅ SPLIT-TP1 — مستويات جني الربح المقسم (اختيارية — عزل نظيف):
        # غيابها ⇒ [] ⇒ لا فرق بت-بت مع أي تكوين قائم (لا مفتاح يُبث إطلاقاً).
        split_tp_levels: List[Dict[str, float]] = _normalize_split_tp_levels(config)
        split_tp_active = bool(split_tp_levels)
        # ✅ TP-STEP-SL1 — ستوب الدرج المرن + تأجيل تفعيل التريلينق بعد الهدف N (اختياريان · افتراضياً معطلان = بت-بت)
        tp_step_sl_enabled = bool(getattr(config, "tp_step_sl_enabled", False)) and split_tp_active
        _raw_trail_act_tp = getattr(config, "trailing_activate_after_tp", None)
        trailing_activate_after_tp: Optional[int] = (
            int(_raw_trail_act_tp)
            if (_raw_trail_act_tp is not None and int(_raw_trail_act_tp) >= 1 and split_tp_active)
            else None
        )
        # ✅ PUMP-GUARD1 — منع الشراء عند شمعة صاعدة ≥ N% (من الافتتاح أو من إغلاق السابقة) + قفل 24س (مرن)
        _raw_pump_max = getattr(config, "max_entry_candle_jump_pct", None)
        _pump_max_jump_pct: Optional[float] = (
            float(_raw_pump_max) if (_raw_pump_max is not None and float(_raw_pump_max) > 0.0) else None
        )
        _pump_cooldown_hours: float = max(0.0, float(getattr(config, "pump_guard_cooldown_hours", 24.0) or 0.0))
        _pump_guard_on: bool = _pump_max_jump_pct is not None
        _pump_blocked: List[float] = [0.0] * len(data)
        if _pump_guard_on and len(data) > 0:
            _pg_cd_sec = int(round(_pump_cooldown_hours * 3600.0))
            _pg_lock_until = -1
            _pg_last_jump = 0.0
            _pg_ts_arr = [int(ts.timestamp()) for ts in data.index]
            for _pk in range(len(data)):
                _po = float(open_prices[_pk])
                _pc = float(close_prices[_pk])
                _j_oc = ((_pc - _po) / _po * 100.0) if _po > 0.0 else 0.0
                if _pk > 0 and float(close_prices[_pk - 1]) > 0.0:
                    _ppc = float(close_prices[_pk - 1])
                    _j_cc = ((_pc - _ppc) / _ppc * 100.0)
                else:
                    _j_cc = _j_oc
                _j_max = max(_j_oc, _j_cc)
                _pt = _pg_ts_arr[_pk]
                if _j_max >= _pump_max_jump_pct:
                    _pg_last_jump = _j_max
                    _pg_lock_until = (_pt + _pg_cd_sec) if _pg_cd_sec > 0 else _pt
                    _pump_blocked[_pk] = _pg_last_jump
                elif _pg_cd_sec > 0 and _pt < _pg_lock_until:
                    _pump_blocked[_pk] = _pg_last_jump

        # ✅ MACD-MATRIX-RULES1 — مصفوفة الماكدات الـ 26 (التصدير للرسم + شروط الدخول والخروج المرنة)
        #   افتراضياً معطّلة (False / []) ⇒ لا حساب ولا جلب ولا عمود إضافي (بت-بت 100%).
        _mm_export_enabled: bool = bool(getattr(config, "macd_matrix_export_enabled", False))
        _mm_export_keys: List[str] = list(getattr(config, "macd_matrix_export_keys", None) or [])
        _mm_auto_export: bool = bool(getattr(config, "macd_matrix_auto_export_used", True))
        _mm_entry_rules: List[Dict[str, Any]] = list(getattr(config, "macd_matrix_entry_rules", None) or [])
        _mm_entry_mode: str = str(getattr(config, "macd_matrix_entry_mode", "all") or "all")
        _mm_entry_min_pass: Optional[int] = getattr(config, "macd_matrix_entry_min_pass", None)
        _mm_exit_rules: List[Dict[str, Any]] = list(getattr(config, "macd_matrix_exit_rules", None) or [])
        _mm_exit_mode: str = str(getattr(config, "macd_matrix_exit_mode", "all") or "all")
        _mm_exit_min_pass: Optional[int] = getattr(config, "macd_matrix_exit_min_pass", None)
        _mm_entry_on: bool = len(_mm_entry_rules) > 0
        _mm_exit_on: bool = len(_mm_exit_rules) > 0
        _mm_entry_ok: Optional[List[bool]] = None
        _mm_exit_hit: Optional[List[bool]] = None
        _pdd_exit_enabled: bool = bool(getattr(config, "pdd_macd_exit_enabled", False))
        _pdd_mfe_min: float = float(getattr(config, "pdd_macd_mfe_min_pct", 25.0) or 25.0)
        _pdd_dd_pct: float = float(getattr(config, "pdd_macd_dd_pct", 4.5) or 4.5)
        _pdd_macd_pid: str = str(getattr(config, "pdd_macd_key", "15m_12_26_4") or "15m_12_26_4").strip()
        _pdd_macd_hit: Optional[List[bool]] = None
        # ✅ V4.3 BEARISH-FVG-GATE1 — بوابة منع الدخول تحت/داخل فجوة العرض الهابطة (1D + 1h)
        _fvg_gate_enabled: bool = bool(getattr(config, "bearish_fvg_gate_enabled", False))
        _fvg_blocked_mask = None
        if _fvg_gate_enabled and len(data) > 0:
            from app.services.indicators.fvg_gate import build_backtest_bearish_fvg_blocked_mask
            _fvg_ts_ms = np.array([
                int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(t)
                for t in data.index
            ], dtype=np.int64)
            _fvg_blocked_mask = build_backtest_bearish_fvg_blocked_mask(
                _fvg_ts_ms,
                np.asarray(high_prices, dtype=np.float64),
                np.asarray(low_prices, dtype=np.float64),
                np.asarray(close_prices, dtype=np.float64),
                timeframes=list(getattr(config, "bearish_fvg_timeframes", None) or ["1d", "1h"]),
                max_dist_pct=float(getattr(config, "bearish_fvg_max_dist_pct", 3.0) or 3.0),
                max_age_bars=int(getattr(config, "bearish_fvg_max_age_bars", 100) or 100),
                max_boxes=int(getattr(config, "bearish_fvg_max_boxes", 10) or 10),
            )
        # ✅ V4.4 DAILY-SS-BB-GATE1 — بوابة منع الدخول بعد شمعة الشهاب الساقط اليومية فوق البولنجر العلوي (1d · L2)
        _daily_ss_gate_enabled: bool = bool(getattr(config, "daily_shooting_star_gate_enabled", False))
        _daily_ss_blocked_mask = None
        if _daily_ss_gate_enabled and len(data) > 0:
            from app.services.indicators.candlestick_gate import build_backtest_daily_shooting_star_blocked_mask
            _ss_ts_ms = (
                _fvg_ts_ms
                if _fvg_gate_enabled
                else np.array([
                    int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(t)
                    for t in data.index
                ], dtype=np.int64)
            )
            _daily_ss_blocked_mask = build_backtest_daily_shooting_star_blocked_mask(
                _ss_ts_ms,
                np.asarray(open_prices, dtype=np.float64),
                np.asarray(high_prices, dtype=np.float64),
                np.asarray(low_prices, dtype=np.float64),
                np.asarray(close_prices, dtype=np.float64),
                lookback_bars=int(getattr(config, "daily_shooting_star_lookback_bars", 2) or 2),
                bb_std=float(getattr(config, "daily_shooting_star_bb_std", 2.0) or 2.0),
                invalidate_above_high=bool(getattr(config, "daily_shooting_star_invalidate_above_high", False)),
            )
        _mm_export_series: Dict[str, List[Optional[float]]] = {}
        # ✅ V4.6 VOL-CLIMAX-GATE1 — بوابة منع الدخول بعد ذروة الحجم الانفجاري (1h L3 + 1d UW L1)
        # + ✅ VOL-CLIMAX-BREAKOUT-GATE1 (عند volume_climax_h1_breakout_mode=True):
        #    يُلغى تجميد 3 ساعات ويُؤجّل الحساب لبعد RSI 3D + ZZ15m لبناء خط الكليماكس وقواعد الكسر الدقيقة.
        _vol_climax_gate_enabled: bool = bool(getattr(config, "volume_climax_gate_enabled", False))
        _vol_climax_breakout_mode: bool = (
            _vol_climax_gate_enabled and bool(getattr(config, "volume_climax_h1_breakout_mode", False))
        )
        _vol_climax_blocked_mask = None
        _vc_ts_ms = np.asarray(timestamps_sec, dtype=np.int64) * 1000 if (_vol_climax_gate_enabled and len(data) > 0) else None
        if _vol_climax_gate_enabled and (not _vol_climax_breakout_mode) and len(data) > 0:
            from app.services.indicators.v46_guards import build_volume_climax_overlay_series
            _vol_arr = (
                np.asarray(data["volume"].values, dtype=np.float64)
                if "volume" in data.columns
                else np.zeros(len(data), dtype=np.float64)
            )
            _vc_ov = build_volume_climax_overlay_series(
                _vc_ts_ms,
                np.asarray(open_prices, dtype=np.float64),
                np.asarray(high_prices, dtype=np.float64),
                np.asarray(low_prices, dtype=np.float64),
                np.asarray(close_prices, dtype=np.float64),
                _vol_arr,
                h1_rvol_min=float(getattr(config, "volume_climax_h1_rvol", 7.0) or 7.0),
                h1_lookback=int(getattr(config, "volume_climax_h1_lookback", 3) or 3),
                d1_rvol_min=float(getattr(config, "volume_climax_d1_rvol", 3.0) or 3.0),
                d1_uw_min=float(getattr(config, "volume_climax_d1_uw_min", 0.45) or 0.45),
                d1_lookback=int(getattr(config, "volume_climax_d1_lookback", 1) or 1),
            )
            _vol_climax_blocked_mask = _vc_ov["blocked"]
            _mm_export_series["ind_vol_climax_1h_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_ov["h1_rvol"]]
            _mm_export_series["ind_vol_climax_1h_blocked"] = [float(x) for x in _vc_ov["h1_blocked"]]
            _mm_export_series["ind_vol_climax_1h_event"] = [float(x) for x in _vc_ov["h1_event"]]
            _mm_export_series["ind_vol_climax_1d_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_ov["d1_rvol"]]
            _mm_export_series["ind_vol_climax_1d_blocked"] = [float(x) for x in _vc_ov["d1_blocked"]]
            _mm_export_series["ind_vol_climax_blocked"] = [float(x) for x in _vc_ov["blocked_num"]]
        # ✅ V4.6 BTC-SHOCK-GATE1 — بوابة تبريد الشراء عند صدمة هبوط BTCUSDT (12h <= -2.5% · CD 8h)
        _btc_shock_gate_enabled: bool = bool(getattr(config, "btc_shock_gate_enabled", False))
        _btc_shock_blocked_mask = None
        _btc_open_ms = None
        _btc_c = None
        if _btc_shock_gate_enabled and len(data) > 0:
            try:
                from app.services.indicators.v46_guards import build_backtest_btc_shock_blocked_mask
                _btc_ts_ms = (
                    _fvg_ts_ms if _fvg_gate_enabled else (
                        _ss_ts_ms if _daily_ss_gate_enabled else (
                            _vc_ts_ms if _vol_climax_gate_enabled else np.array([
                                int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(t)
                                for t in data.index
                            ], dtype=np.int64)
                        )
                    )
                )
                _btc_start = data.index[0] - timedelta(days=3)
                _btc_end = data.index[-1] + timedelta(hours=1)
                _btc_fetch_fn = (
                    getattr(self.data_service, "get_historical_last_version", None)
                    or getattr(self.data_service, "get_historicallastvirsion", None)
                    or getattr(self.data_service, "get_historical_data", None)
                )
                _btc_df = await _btc_fetch_fn(
                    symbol="BTCUSDT",
                    timeframe="15m",
                    start_date=_btc_start,
                    end_date=_btc_end,
                    market="crypto",
                ) if _btc_fetch_fn is not None else None
                if _btc_df is not None and len(_btc_df) > 50:
                    _btc_open_ms = np.array([
                        int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(t)
                        for t in _btc_df.index
                    ], dtype=np.int64)
                    _btc_c = np.asarray(_btc_df["close"].values, dtype=np.float64)
                    _btc_shock_blocked_mask = build_backtest_btc_shock_blocked_mask(
                        _btc_ts_ms,
                        _btc_open_ms,
                        _btc_c,
                        window_hours=int(getattr(config, "btc_shock_window_hours", 12) or 12),
                        drop_pct=float(getattr(config, "btc_shock_drop_pct", -2.5) or -2.5),
                        cooldown_hours=int(getattr(config, "btc_shock_cooldown_hours", 8) or 8),
                        recovery_unlock_enabled=bool(getattr(config, "btc_shock_recovery_unlock_enabled", True)),
                        recovery_4h_min_pct=float(getattr(config, "btc_shock_recovery_4h_min_pct", 0.5)),
                        recovery_12h_min_pct=float(getattr(config, "btc_shock_recovery_12h_min_pct", -0.5)),
                    )
            except Exception as _btc_exc:
                logger.warning(f"BTC-SHOCK-GATE1 backtest fetch skipped (fail-open): {_btc_exc}")
        # ✅ MIN-QV24H-GATE1 — بوابة السيولة اليومية الديناميكية 24h USDT لحظة الدخول (سببية 100% + قابلة للتعطيل بمفتاح صريح)
        _qv_gate_flag = getattr(config, "quote_vol_gate_enabled", None)
        _min_qv24h_usd: float = float(getattr(config, "min_quote_vol_24h_usd", 0.0) or 0.0)
        if _qv_gate_flag is False:
            _min_qv24h_usd = 0.0
        _min_qv24h_blocked_mask = None
        if _min_qv24h_usd > 0.0 and len(data) > 0:
            from app.services.indicators.v46_guards import build_backtest_min_quote_vol_24h_blocked_mask
            _qv_vol_arr = (
                np.asarray(data["volume"].values, dtype=np.float64)
                if "volume" in data.columns
                else np.zeros(len(close_prices), dtype=np.float64)
            )
            _min_qv24h_blocked_mask = build_backtest_min_quote_vol_24h_blocked_mask(
                np.asarray(close_prices, dtype=np.float64),
                _qv_vol_arr,
                min_quote_vol_24h_usd=_min_qv24h_usd,
                window_bars=1440,
            )
        # ✅ ORDERBOOK-DEPTH-2PCT-GATE1 — بوابة عمق دفتر الأوامر ±2% (سببية 100% · معطّلة افتراضياً)
        _depth2_gate_on: bool = bool(getattr(config, "orderbook_depth_gate_enabled", False))
        _min_depth2_usd: float = (
            float(getattr(config, "min_orderbook_depth_2pct_usd", 0.0) or 0.0)
            if _depth2_gate_on
            else 0.0
        )
        _min_depth2_blocked_mask = None
        if _min_depth2_usd > 0.0 and len(data) > 0:
            from app.services.indicators.v46_guards import build_backtest_orderbook_depth_2pct_blocked_mask
            _d2_ts_ms = (data.index.astype("int64") // 10**6).to_numpy(dtype=np.int64)
            _d2_vol_arr = (
                np.asarray(data["volume"].values, dtype=np.float64)
                if "volume" in data.columns
                else np.zeros(len(close_prices), dtype=np.float64)
            )
            _min_depth2_blocked_mask = build_backtest_orderbook_depth_2pct_blocked_mask(
                _d2_ts_ms,
                np.asarray(high_prices, dtype=np.float64),
                np.asarray(low_prices, dtype=np.float64),
                np.asarray(close_prices, dtype=np.float64),
                _d2_vol_arr,
                min_depth_2pct_usd=_min_depth2_usd,
            )
        # ✅ RSI-3D-1W-GATE1 — بوابة RSI(14) 3D الحي اللحظي > 50 وفوق RSI(14) 1W (معطّلة افتراضياً)
        _rsi_3d_1w_gate_on: bool = bool(getattr(config, "rsi_3d_1w_gate_enabled", False))
        _rsi_3d_1w_blocked_mask = None
        _rv3_arr_for_vc = None
        _r3_ts_ms_cache = None
        _rv3_list_cache = None
        _rv1w_list_cache = None
        if _rsi_3d_1w_gate_on and len(data) > 0:
            try:
                from app.services.indicators.overlays_lmr_gates import _live_rsi_projection
                from app.services.indicators.overlays_macd_matrix_mtf import tv_multiday_buckets_np
                _r3_ts_ms = np.asarray(timestamps_sec, dtype=np.int64) * 1000
                _r3_c = np.asarray(close_prices, dtype=np.float64)
                _r3_n = len(_r3_c)
                _r3_start = data.index[0]
                _r3_end = data.index[-1] + timedelta(hours=1)
                _fetch_fn = getattr(self.data_service, "get_historicallastvirsion", None) or getattr(self.data_service, "get_historical_data", None)
                # ✅ TV-JAN1-ANCHOR1: جلب 1d لإعادة تجميع 3D بمرساة 1 يناير UTC مطابقة لـ TradingView 100%
                _df_1d_for_3d = await _fetch_fn(
                    symbol=symbol, timeframe="1d",
                    start_date=_r3_start - timedelta(days=200), end_date=_r3_end,
                    market=getattr(config, "market", "crypto"),
                )
                _rsi_3d_req_1w = bool(getattr(config, "rsi_3d_require_gt_1w", True))
                _df_1w = None
                if _rsi_3d_req_1w:
                    _df_1w = await _fetch_fn(
                        symbol=symbol, timeframe="1w",
                        start_date=_r3_start - timedelta(days=450), end_date=_r3_end,
                        market=getattr(config, "market", "crypto"),
                    )
                def _mk_htf_rsi_tv3d(hdf_1d):
                    b_st, b_cl = tv_multiday_buckets_np(_r3_ts_ms, 3)
                    ch = np.empty(_r3_n, dtype=bool); ch[0] = True; ch[1:] = b_st[1:] != b_st[:-1]
                    st = np.flatnonzero(ch)
                    en = np.empty_like(st); en[:-1] = st[1:] - 1; en[-1] = _r3_n - 1
                    ms, mct, mc = b_st[st], b_cl[st], _r3_c[en]
                    if hdf_1d is not None and len(hdf_1d) > 0:
                        hts_1d = np.asarray(
                            [int(pd.Timestamp(t).timestamp()) * 1000 for t in hdf_1d.index],
                            dtype=np.int64,
                        )
                        hcl_1d = hdf_1d["close"].to_numpy(dtype=np.float64)
                        h_st, h_cl = tv_multiday_buckets_np(hts_1d, 3)
                        pre_map: Dict[int, Tuple[int, float]] = {}
                        first_ms = int(ms[0])
                        for _ii in range(len(h_st)):
                            _bs = int(h_st[_ii])
                            if _bs < first_ms:
                                pre_map[_bs] = (int(h_cl[_ii]), float(hcl_1d[_ii]))
                        if pre_map:
                            p_keys = sorted(pre_map.keys())
                            ms = np.concatenate([np.asarray(p_keys, dtype=np.int64), ms])
                            mct = np.concatenate([np.asarray([pre_map[k][0] for k in p_keys], dtype=np.int64), mct])
                            mc = np.concatenate([np.asarray([pre_map[k][1] for k in p_keys], dtype=np.float64), mc])
                    return ms, mct, mc
                def _mk_htf_rsi(hdf, step_ms, anchor_off):
                    b = ((_r3_ts_ms + anchor_off) // step_ms) * step_ms - anchor_off
                    ch = np.empty(_r3_n, dtype=bool); ch[0] = True; ch[1:] = b[1:] != b[:-1]
                    st = np.flatnonzero(ch)
                    en = np.empty_like(st); en[:-1] = st[1:] - 1; en[-1] = _r3_n - 1
                    ms, mc = b[st], _r3_c[en]
                    if hdf is not None and len(hdf) > 0:
                        hts = np.asarray(
                            [int(pd.Timestamp(t).timestamp()) * 1000 for t in hdf.index],
                            dtype=np.int64,
                        )
                        hcl = hdf["close"].to_numpy(dtype=np.float64)
                        pre = hts < int(ms[0])
                        if np.any(pre):
                            ms = np.concatenate([hts[pre], ms])
                            mc = np.concatenate([hcl[pre], mc])
                    return ms, ms + step_ms, mc
                _s3, _ct3, _bc3 = _mk_htf_rsi_tv3d(_df_1d_for_3d)
                _rv3 = _live_rsi_projection(_r3_ts_ms, _r3_c, 60_000, _s3, _ct3, _bc3, 14, 6, 2.0, True)["value"]
                _rv3_arr_for_vc = _rv3
                if _rsi_3d_req_1w:
                    _s1w, _ct1w, _bc1w = _mk_htf_rsi(_df_1w, 7 * 86_400_000, 3 * 86_400_000)
                    _rv1w = _live_rsi_projection(_r3_ts_ms, _r3_c, 60_000, _s1w, _ct1w, _bc1w, 14, 14, 2.0, True)["value"]
                    _rsi3_ok = np.isfinite(_rv3) & np.isfinite(_rv1w) & (_rv3 > 50.0) & (_rv3 > _rv1w)
                    _rv1w_list = [round(float(x), 4) if np.isfinite(x) else None for x in _rv1w]
                else:
                    _rsi3_ok = np.isfinite(_rv3) & (_rv3 > 50.0)
                    _rv1w_list = [None] * _r3_n
                _rsi_3d_1w_blocked_mask = ~_rsi3_ok
                # ✅ تصدير سلسلتي RSI 3D (و RSI 1W عند الحاجة) الحيتين داخل visual_candles للرسم في شارت الباك-تست
                _rv3_list = [round(float(x), 4) if np.isfinite(x) else None for x in _rv3]
                _r3_ts_ms_cache = _r3_ts_ms
                _rv3_list_cache = _rv3_list
                _rv1w_list_cache = _rv1w_list
                _mm_export_series["ind_lmr_rsi_3d_value"] = _rv3_list
                if _rsi_3d_req_1w:
                    _mm_export_series["ind_lmr_rsi_1w_value"] = _rv1w_list
                try:
                    _rsi_cache_map = getattr(self, "_last_rsi_3d_1w_export_by_symbol", None)
                    if not isinstance(_rsi_cache_map, dict):
                        _rsi_cache_map = {}
                        self._last_rsi_3d_1w_export_by_symbol = _rsi_cache_map
                    _rsi_cache_map[symbol] = (_r3_ts_ms, _rv3_list, _rv1w_list)
                except Exception:
                    pass
            except Exception as _r3_exc:
                logger.warning(f"RSI-3D-1W-GATE1 backtest mask failed: {_r3_exc}")
        _mm_htf_ctx: Dict[str, Any] = {}
        _mm_series: Dict[str, List[Optional[float]]] = {}
        if (_mm_export_enabled or _mm_export_keys or _mm_entry_on or _mm_exit_on or _pdd_exit_enabled) and len(data) > 0:
            from app.services.indicators.macd_matrix_rules import (
                build_macd_matrix_backtest_summary,
                evaluate_macd_matrix_rules,
                extract_used_preset_ids,
                required_htf_warmup_timeframes,
                resolve_export_preset_ids,
            )
            from app.services.indicators.overlays_macd_matrix_mtf import (
                macd_matrix_mtf as _compute_macd_matrix_mtf,
            )
            _mm_export_ids = resolve_export_preset_ids(
                export_enabled=_mm_export_enabled,
                export_keys=_mm_export_keys,
                entry_rules=_mm_entry_rules,
                exit_rules=_mm_exit_rules,
                auto_export_used=_mm_auto_export,
            )
            _mm_needed_ids = list(dict.fromkeys(
                list(_mm_export_ids)
                + extract_used_preset_ids(_mm_entry_rules)
                + extract_used_preset_ids(_mm_exit_rules)
                + ([_pdd_macd_pid] if _pdd_exit_enabled else [])
            ))
            _mm_htf_tfs = required_htf_warmup_timeframes(_mm_needed_ids)
            _mm_htf_ctx = await self._fetch_macd_matrix_htf_candles(symbol, config, _mm_htf_tfs)
            _mm_candles = [
                {
                    "time": int(ts.timestamp() * 1000),
                    "open": float(open_prices[k]),
                    "high": float(high_prices[k]),
                    "low": float(low_prices[k]),
                    "close": float(close_prices[k]),
                    "volume": float(volume_vals[k]),
                }
                for k, ts in enumerate(data.index)
            ]
            _mm_ov = _compute_macd_matrix_mtf(
                _mm_candles,
                presets=_mm_needed_ids,
                signal_ma_type="sma",
                htf_contexts=_mm_htf_ctx or None,
            )
            _mm_series: Dict[str, List[Optional[float]]] = _mm_ov.get("series") or {}
            if _mm_entry_on:
                _mm_entry_ok = evaluate_macd_matrix_rules(
                    _mm_entry_rules, _mm_series, len(data),
                    mode=_mm_entry_mode, min_pass=_mm_entry_min_pass,
                    new_listing_grace=True,
                )
            if _mm_exit_on:
                _mm_exit_hit = evaluate_macd_matrix_rules(
                    _mm_exit_rules, _mm_series, len(data),
                    mode=_mm_exit_mode, min_pass=_mm_exit_min_pass,
                    new_listing_grace=False,
                )
            if _pdd_exit_enabled:
                _pdd_macd_hit = evaluate_macd_matrix_rules(
                    [{"left": _pdd_macd_pid, "op": "is_negative"}],
                    _mm_series, len(data), mode="all",
                    new_listing_grace=False,
                )
            # تجهيز سلاسل الماكد المطلوبة للرسم لحقنها مباشرة في VisualCandle.indicators (أخف على الرام ومضمون 100%)
            if _mm_export_ids:
                _data_len = len(data)
                for _pid in _mm_export_ids:
                    for _fld in ("line", "signal", "hist", "pos", "above_zero"):
                        _col_k = f"macd_{_pid}_{_fld}"
                        _arr = _mm_series.get(_col_k)
                        if isinstance(_arr, list) and len(_arr) == _data_len:
                            _mm_export_series[_col_k] = _arr
            # حفظ ميتاداتا مصفوفة الماكدات لكل رمز (تصل إلى chart_data.macd_matrix)
            try:
                _mm_d_map = getattr(self, "_macd_matrix_drawings_by_symbol", None)
                if not isinstance(_mm_d_map, dict):
                    _mm_d_map = {}
                    self._macd_matrix_drawings_by_symbol = _mm_d_map
                _mm_d_map[symbol] = build_macd_matrix_backtest_summary(
                    export_preset_ids=_mm_export_ids,
                    entry_rules=_mm_entry_rules,
                    entry_mode=_mm_entry_mode,
                    entry_min_pass=_mm_entry_min_pass,
                    exit_rules=_mm_exit_rules,
                    exit_mode=_mm_exit_mode,
                    exit_min_pass=_mm_exit_min_pass,
                    entry_ok_arr=_mm_entry_ok,
                    exit_hit_arr=_mm_exit_hit,
                    warmup_sources={k: len(v) for k, v in (_mm_htf_ctx or {}).items()},
                )
            except Exception:
                pass
        # ✅ TITAN-OMEGA_4 — طبقة الحماية السببية الكاملة (تطابق 100% مع الإثبات على 65 عملة · افتراضياً False = بت-بت)
        _omega4_guards_on: bool = bool(getattr(config, "omega4_guards_enabled", False))
        _omega4_bundle: Optional[Dict[str, Any]] = None
        _omega4_ts_ms = None
        _omega4_sig_cd_on: bool = _omega4_guards_on and bool(getattr(config, "omega4_sig_cd_enabled", True))
        _omega4_cd_ms: int = int(round(float(getattr(config, "omega4_sig_cd_hours", 12.0) or 12.0) * 3_600_000.0))
        _omega4_cd_until_ms: int = -10**18
        _omega4_e1_on: bool = bool(getattr(config, "omega4_e1_zombie_enabled", False))
        _omega4_e1_min_h_val: float = float(getattr(config, "omega4_e1_min_hours", 24.0) or 24.0)
        _omega4_e1_min_min: float = _omega4_e1_min_h_val * 60.0
        _omega4_e1_max_mfe: float = float(getattr(config, "omega4_e1_max_mfe_pct", 2.0) or 2.0)
        _omega4_e1_max_pnl: float = float(getattr(config, "omega4_e1_max_pnl_pct", -2.5) or -2.5)
        _omega4_e2_on: bool = bool(getattr(config, "omega4_e2_profit_floor_enabled", False))
        _omega4_e2_arm_mult: float = 1.0 + float(getattr(config, "omega4_e2_arm_mfe_pct", 18.0) or 18.0) / 100.0
        _omega4_e2_lock_mult: float = 1.0 + float(getattr(config, "omega4_e2_lock_sl_pct", 9.0) or 9.0) / 100.0
        _omega4_e2_lock_pct_lbl: float = float(getattr(config, "omega4_e2_lock_sl_pct", 9.0) or 9.0)
        _o4_e2_t1_arm_raw = getattr(config, "omega4_e2_tier1_arm_mfe_pct", None)
        _o4_e2_t1_lock_raw = getattr(config, "omega4_e2_tier1_lock_sl_pct", None)
        _omega4_e2_t1_on: bool = bool(_omega4_e2_on and _o4_e2_t1_arm_raw is not None and _o4_e2_t1_lock_raw is not None)
        _omega4_e2_t1_arm_mult: float = (1.0 + float(_o4_e2_t1_arm_raw) / 100.0) if _omega4_e2_t1_on else 1e9
        _omega4_e2_t1_lock_mult: float = (1.0 + float(_o4_e2_t1_lock_raw) / 100.0) if _omega4_e2_t1_on else 0.0
        _omega4_e2_t1_lock_pct_lbl: float = float(_o4_e2_t1_lock_raw) if _omega4_e2_t1_on else 0.0
        _o4_e2_t3_arm_raw = getattr(config, "omega4_e2_tier3_arm_mfe_pct", None)
        _o4_e2_t3_lock_raw = getattr(config, "omega4_e2_tier3_lock_sl_pct", None)
        _omega4_e2_t3_on: bool = bool(_omega4_e2_on and _o4_e2_t3_arm_raw is not None and _o4_e2_t3_lock_raw is not None)
        _omega4_e2_t3_arm_mult: float = (1.0 + float(_o4_e2_t3_arm_raw) / 100.0) if _omega4_e2_t3_on else 1e9
        _omega4_e2_t3_lock_mult: float = (1.0 + float(_o4_e2_t3_lock_raw) / 100.0) if _omega4_e2_t3_on else 0.0
        _omega4_e2_t3_lock_pct_lbl: float = float(_o4_e2_t3_lock_raw) if _omega4_e2_t3_on else 0.0
        _omega4_csl_on: bool = bool(getattr(config, "omega4_csl_btc_enabled", False))
        _omega4_csl_btc4h_min: float = float(getattr(config, "omega4_csl_btc4h_min", 0.5) if getattr(config, "omega4_csl_btc4h_min", None) is not None else 0.5)
        _omega4_csl_max_mfe: float = float(getattr(config, "omega4_csl_max_mfe_pct", 5.0) or 5.0)
        _omega4_csl_max_pnl: float = float(getattr(config, "omega4_csl_max_pnl_pct", -5.0) if getattr(config, "omega4_csl_max_pnl_pct", None) is not None else -5.0)
        _omega4_post_exit_cd_ms: int = int(round(float(getattr(config, "omega4_post_exit_cd_hours", 0.0) or 0.0) * 3_600_000.0))
        _omega4_post_exit_cd_until_ms: int = -10**18
        _omega4_entry_btc_r4: float = float("nan")
        _o4_r2_on: bool = bool(getattr(config, "omega4_rm1_v2_r2_enabled", False))
        _o4_scalp_sniper_on: bool = bool(getattr(config, "omega4_scalp_sniper_enabled", False))
        _o4_fast_sl_cd_on: bool = bool(getattr(config, "omega4_fast_sl_cd_enabled", False))
        _o4_fast_sl_max_m: float = float(getattr(config, "omega4_fast_sl_max_minutes", 60.0) or 60.0)
        _o4_fast_sl_cd_ms: int = int(round(float(getattr(config, "omega4_fast_sl_cd_hours", 4.0) or 4.0) * 3_600_000.0))
        if _omega4_guards_on and len(data) > 0:
            try:
                from app.services.indicators.omega4_guards import build_backtest_omega4_bundle
                _idx_utc = data.index.tz_convert("UTC").tz_localize(None) if getattr(data.index, "tz", None) is not None else data.index
                _omega4_ts_ms = ((_idx_utc - pd.Timestamp("1970-01-01")) // pd.Timedelta("1ms")).to_numpy(dtype=np.int64)
                _o4_btc_open_ms = None
                _o4_btc_c = None
                _o4_btc_h = None
                _o4_btc_l = None
                try:
                    _btc_warm_days = 5 if (_o4_r2_on or _omega4_csl_on or _o4_scalp_sniper_on) else 3
                    _o4_btc_fetch_fn = (
                        getattr(self.data_service, "get_historical_last_version", None)
                        or getattr(self.data_service, "get_historicallastvirsion", None)
                        or getattr(self.data_service, "get_historical_data", None)
                    )
                    _o4_btc_df = await _o4_btc_fetch_fn(
                        symbol="BTCUSDT",
                        timeframe="15m",
                        start_date=data.index[0] - timedelta(days=_btc_warm_days),
                        end_date=data.index[-1] + timedelta(hours=1),
                        market="crypto",
                    ) if _o4_btc_fetch_fn is not None else None
                    if _o4_btc_df is not None and len(_o4_btc_df) > 50:
                        _b_idx = _o4_btc_df.index.tz_convert("UTC").tz_localize(None) if getattr(_o4_btc_df.index, "tz", None) is not None else _o4_btc_df.index
                        _o4_btc_open_ms = ((_b_idx - pd.Timestamp("1970-01-01")) // pd.Timedelta("1ms")).to_numpy(dtype=np.int64)
                        _o4_btc_c = np.asarray(_o4_btc_df["close"].values, dtype=np.float64)
                        if "high" in _o4_btc_df.columns and "low" in _o4_btc_df.columns:
                            _o4_btc_h = np.asarray(_o4_btc_df["high"].values, dtype=np.float64)
                            _o4_btc_l = np.asarray(_o4_btc_df["low"].values, dtype=np.float64)
                except Exception as _o4_btc_exc:
                    logger.warning(f"OMEGA4 BTC 15m backtest fetch failed (fallback): {_o4_btc_exc}")
                    _o4_btc_open_ms = _btc_open_ms
                    _o4_btc_c = _btc_c
                _o4_3d_rows = (_mm_htf_ctx or {}).get("3d")
                if not _o4_3d_rows:
                    try:
                        _o4_3d_ctx = await self._fetch_macd_matrix_htf_candles(symbol, config, ["3d"])
                        _o4_3d_rows = (_o4_3d_ctx or {}).get("3d")
                    except Exception:
                        _o4_3d_rows = None
                _o4_1h_rows = None
                _o4_4h_rows = None
                _o4_1d_rows = None
                _need_o4_tfs: List[str] = []
                if bool(getattr(config, "omega4_rm1_a1_enabled", False)) or bool(getattr(config, "omega4_rm1_s2_enabled", False)) or _o4_r2_on or _o4_scalp_sniper_on:
                    _o4_1h_rows = (_mm_htf_ctx or {}).get("1h")
                    if not _o4_1h_rows:
                        _need_o4_tfs.append("1h")
                if _o4_r2_on:
                    _o4_4h_rows = (_mm_htf_ctx or {}).get("4h")
                    if not _o4_4h_rows:
                        _need_o4_tfs.append("4h")
                    _o4_1d_rows = (_mm_htf_ctx or {}).get("1d")
                    if not _o4_1d_rows:
                        _need_o4_tfs.append("1d")
                if _need_o4_tfs:
                    try:
                        _o4_htf_extra = await self._fetch_macd_matrix_htf_candles(symbol, config, _need_o4_tfs)
                        if not _o4_1h_rows:
                            _o4_1h_rows = (_o4_htf_extra or {}).get("1h")
                        if not _o4_4h_rows:
                            _o4_4h_rows = (_o4_htf_extra or {}).get("4h")
                        if not _o4_1d_rows:
                            _o4_1d_rows = (_o4_htf_extra or {}).get("1d")
                    except Exception:
                        pass
                _o4_df_ind = full_calculated_data if full_calculated_data is not None else data
                _o4_ppdd_on = (
                    pd.to_numeric(_o4_df_ind["ind_ppdd_gate_on"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64) > 0.5
                    if "ind_ppdd_gate_on" in _o4_df_ind.columns else np.zeros(len(data), dtype=bool)
                )
                _o4_ppdd_lvl = (
                    pd.to_numeric(_o4_df_ind["ind_ppdd_level"], errors="coerce").to_numpy(dtype=np.float64)
                    if "ind_ppdd_level" in _o4_df_ind.columns else np.full(len(data), np.nan, dtype=np.float64)
                )
                _o4_p25_up = (
                    pd.to_numeric(_o4_df_ind["ind_trf_p25_upper"], errors="coerce").to_numpy(dtype=np.float64)
                    if "ind_trf_p25_upper" in _o4_df_ind.columns else np.full(len(data), np.nan, dtype=np.float64)
                )
                _o4_pos_1d12_raw = _mm_series.get("macd_1d_12_26_4_pos")
                if isinstance(_o4_pos_1d12_raw, list) and len(_o4_pos_1d12_raw) == len(data):
                    _o4_pos_1d12 = np.array([float(x) if x is not None else np.nan for x in _o4_pos_1d12_raw], dtype=np.float64)
                else:
                    _o4_pos_1d12 = np.full(len(data), np.nan, dtype=np.float64)
                _o4_vol = np.asarray(data["volume"].values, dtype=np.float64) if "volume" in data.columns else np.zeros(len(data), dtype=np.float64)
                _omega4_bundle = build_backtest_omega4_bundle(
                    ts_ms=_omega4_ts_ms,
                    h_arr=np.asarray(high_prices, dtype=np.float64),
                    c_arr=np.asarray(close_prices, dtype=np.float64),
                    v_arr=_o4_vol,
                    htf_3d_rows=_o4_3d_rows,
                    btc_open_ms=_o4_btc_open_ms,
                    btc_c=_o4_btc_c,
                    ppdd_on=_o4_ppdd_on,
                    ppdd_lvl=_o4_ppdd_lvl,
                    p25_upper=_o4_p25_up,
                    pos_1d12=_o4_pos_1d12,
                    a1_r2_enabled=bool(getattr(config, "omega4_a1_r2_enabled", True)),
                    a1_r3_enabled=bool(getattr(config, "omega4_a1_r3_enabled", True)),
                    h_a3_rsi_enabled=bool(getattr(config, "omega4_h_a3_rsi_enabled", True)),
                    h_vol_r3d55_enabled=bool(getattr(config, "omega4_h_vol_r3d55_enabled", True)),
                    vol_slope_enabled=bool(getattr(config, "omega4_vol_slope_enabled", True)),
                    btc_bleed_v2_enabled=bool(getattr(config, "omega4_btc_bleed_v2_enabled", True)),
                    ex4_exempt_enabled=bool(getattr(config, "omega4_ex4_exempt_enabled", True)),
                    bar_b_hysteresis_enabled=bool(getattr(config, "omega4_bar_b_hysteresis_enabled", True)),
                    l_arr=np.asarray(low_prices, dtype=np.float64),
                    htf_1h_rows=_o4_1h_rows,
                    htf_4h_rows=_o4_4h_rows,
                    htf_1d_rows=_o4_1d_rows,
                    rm1_a1_enabled=bool(getattr(config, "omega4_rm1_a1_enabled", False)),
                    rm1_a1_adx_max=float(getattr(config, "omega4_rm1_a1_adx_max", 34.0) or 34.0),
                    rm1_a1_ru6h_min=float(getattr(config, "omega4_rm1_a1_ru6h_min", 12.0) or 12.0),
                    rm1_s2_enabled=bool(getattr(config, "omega4_rm1_s2_enabled", False)),
                    rm1_s2_rvol_max=float(getattr(config, "omega4_rm1_s2_rvol_max", 1.30) or 1.30),
                    rm1_s2_atr1h_min=float(getattr(config, "omega4_rm1_s2_atr1h_min", 2.80) or 2.80),
                    a3_rescue_gt0_enabled=bool(getattr(config, "omega4_rm1_v2_rescue_a3_gt0", False)),
                    r2_enabled=_o4_r2_on,
                    r2_a1_s05_enabled=bool(getattr(config, "omega4_r2_a1_s05_enabled", True)),
                    r2_a1_s14_enabled=bool(getattr(config, "omega4_r2_a1_s14_enabled", True)),
                    r2_a2_c6_enabled=bool(getattr(config, "omega4_r2_a2_c6_enabled", True)),
                    r2_a4_r2_enabled=bool(getattr(config, "omega4_r2_a4_r2_enabled", True)),
                    r2_a2_v5_enabled=bool(getattr(config, "omega4_r2_a2_v5_enabled", True)),
                    btc_h=_o4_btc_h,
                    btc_l=_o4_btc_l,
                    scalp_sniper_enabled=_o4_scalp_sniper_on,
                )
                _mm_export_series["ind_omega4_blocked"] = [1.0 if bool(x) else 0.0 for x in _omega4_bundle["bar_blocked"]]
                _mm_export_series["ind_omega4_b1_vr"] = [round(float(x), 3) if np.isfinite(x) else None for x in _omega4_bundle["b1_vr"]]
                _mm_export_series["ind_omega4_age_ppdd_h"] = [round(float(x), 2) if np.isfinite(x) else None for x in _omega4_bundle["age_ppdd_h"]]
                _mm_export_series["ind_omega4_btc_ret_4h"] = [round(float(x), 3) if np.isfinite(x) else None for x in _omega4_bundle["btc_ret_4h"]]
                _mm_export_series["ind_omega4_btc_ret_12h"] = [round(float(x), 3) if np.isfinite(x) else None for x in _omega4_bundle["btc_ret_12h"]]
                _mm_export_series["ind_omega4_ex4_exempt"] = [1.0 if bool(x) else 0.0 for x in _omega4_bundle["ex4_exempt"]]
            except Exception as _o4_exc:
                logger.warning(f"TITAN-OMEGA_4 backtest bundle failed (fail-open): {_o4_exc}")
        # المستويات المعلقة للمركز الأساسي (نسخة مستقلة لكل صفقة) + الكمية
        # المرجعية الأصلية (النسب تُحسب منها — الربع ربع الكمية الأصلية)
        split_tp_pending: List[Dict[str, float]] = []
        split_tp_original_size = 0.0

        # ✅ R9-DCA — تعزيزات الشراء عند الهبوط (اختيارية — عزل نظيف):
        # غيابها ⇒ [] ⇒ لا فرق بت-بت مع أي تكوين قائم (لا مفتاح يُبث إطلاقاً).
        # دلالات (نفس عقد محرك الخروج ج41 حرفياً — للتوحيد):
        #   • الزناد: لمس الشمعة (اللمّة low <= الدخول الأول × (1−drop%)) —
        #     شرط لمسة داخل الشمعة، وفتحة هبوط تحت الزناد (open < الزناد)
        #     تُنفّذ عند الافتتاح (أفضل للمشتري — أمر حد).
        #   • الحجم: كل تعزيز بنفس القيمة الاسمية USD للشراء الأول (1:1:1).
        #   • كل تعزيز مركز مستقل بإدارة كاملة (جني مقسم + تريلينق + ستوب
        #     خاصة به) — يُدار من شمعة إطلاقه نفسها (ترتيب ج41: التعزيز
        #     قبل جني الربح داخل الشمعة ذاتها).
        #   • إشارة خروج/انعكاس تغلق الأساسي وكل التعزيزات معاً (مسار
        #     المراكز الإضافية القائم بت-بت).
        dca_drops: List[float] = _normalize_dca_rebuy_drops(config)
        dca_active = bool(dca_drops)
        # التعزيزات المعلقة لدورة المركز الأساسي الجارية + مرجع القياس
        dca_pending: List[Dict[str, Any]] = []
        dca_base_entry_price = 0.0      # سعر الدخول الأول (مرجع الزناد)
        dca_base_notional_usd = 0.0     # القيمة الاسمية للشراء الأول (1:1:1)
        dca_fired_total = 0             # عدّاد كل التعزيزات عبر الدورات (للصدى)

        # ✅ SPLIT-ZZ1 — قواعد الخروج المقسم بانعكاس هيكل الزقزاق (اختيارية —
        # عزل نظيف): غيابها ⇒ [] ⇒ لا فرق بت-بت مع أي تكوين قائم (لا مفتاح
        # يُبث إطلاقاً). كل قاعدة: أحداث انعكاس (LL+LH) على فريمها + حصة
        # تُباع من الكمية الأصلية عند كل انعكاس أثناء فتح الصفقة.
        structure_split_rules: List[Dict[str, Any]] = _normalize_structure_split_rules(config)
        structure_split_active = bool(structure_split_rules)
        # لكل قاعدة فعّالة: أعلام أحداث الانعكاس بأطوال شموع القاعدة
        # (1.0 عند شمعة الحدث — قرار إغلاق الشمعة، تنفيذ open التالية)
        structure_split_events: List[Optional[List[float]]] = []
        structure_split_meta: List[Optional[Dict[str, Any]]] = []
        if structure_split_active:
            try:
                # ✅ EXEC-1M — أحداث انعكاس الهيكل تُحسب على شموع فريم
                # الاستراتيجية (15m) كما هي دائماً؛ وعند تفعيل فريم التنفيذ
                # تُسقط سببياً على شموع التنفيذ (الحدث يظهر من أول شمعة
                # تنفيذ والدورها شريط الحدث — نفس دلالات قرار-إغلاق/
                # تنفيذ-open التالية بمقاس فريم التنفيذ).
                structure_split_events, structure_split_meta = (
                    await self._compute_structure_split_events(
                        symbol, config,
                        (_data15 if _exec1m_on else data), structure_split_rules))
                if _exec1m_on and structure_split_events:
                    _p_idx = np.asarray(
                        (_exec1m_ctx.get("parent_idx")
                         if isinstance(_exec1m_ctx, dict) else None) or [],
                        dtype=np.int64)
                    if _p_idx.size == len(data):
                        for _ri in range(len(structure_split_events)):
                            _ev = structure_split_events[_ri]
                            if _ev is None:
                                continue
                            _ev_arr = np.asarray(_ev, dtype=np.float64)
                            if _ev_arr.size == len(_data15):
                                _p_clip = np.clip(_p_idx, 0, len(_data15) - 1)
                                _v_ok = _p_idx >= 0
                                _ev_ltf = np.nan_to_num(
                                    _ev_arr[_p_clip], nan=0.0)
                                _ev_ltf[~_v_ok] = 0.0
                                structure_split_events[_ri] = [
                                    float(v) for v in _ev_ltf]
            except Exception:  # noqa: BLE001 — لا تكسر المحرك أبداً
                logger.exception(
                    "SPLIT-ZZ1: فشل حساب أحداث انعكاس الهيكل — القواعد تُسقط "
                    "دفاعياً (السلوك التاريخي يسود بت-بت)")
                structure_split_rules = []
                structure_split_active = False
                structure_split_events = []
                structure_split_meta = []
            # قاعدة بلا أحداث صالحة = قاعدة ميتة (بلا بيع جزئي منها أبداً)
            for _ri in range(len(structure_split_rules)):
                _ev = structure_split_events[_ri]
                if _ev is None or len(_ev) != len(data):
                    structure_split_events[_ri] = [0.0] * len(data)
                    structure_split_meta[_ri] = dict(
                        structure_split_meta[_ri] or {},
                        dropped_reason="compute_failed_or_length_mismatch")
            _dead = all(
                int(sum((v or 0.0) for v in structure_split_events[_ri])) == 0
                for _ri in range(len(structure_split_rules))
            ) if structure_split_rules else True
            if _dead and structure_split_rules:
                logger.warning(
                    "SPLIT-ZZ1: لا أحداث انعكاس لأي قاعدة (%d قاعدة) على %s — "
                    "لا بيع جزئي سيقع", len(structure_split_rules), symbol)


        # ✅ R55 — السقف الرقمي للمراكز المتزامنة (max_positions من الجذر):
        # None أو 1 = السلوك التاريخي بت-بت (مركز واحد)، 2..100 = إشارة جديدة
        # والمراكز المفتوحة < N ⇒ مركز إضافي مستقل بإدارة مخاطر كاملة.
        # ✅ R60 — وضع التراكم (compounding): مركز واحد فقط إجبارياً —
        # طلب المستخدم الحرفي: «اذا النضام في صفقه ما يقدر يفتح صفقه جديده
        # لين يقفلها». 100% من الرصيد في كل صفقة + مركز واحد = صفر رافعة
        # ضمنية (علة #10000042 القديمة مستحيلة الحدوث في هذا الوضع).
        _compounding_on = _compounding_enabled(config)
        _multi_n = _multi_position_compounding_enabled(config)  # ✅ R62
        if _multi_n is not None:
            # ✅ R62 — المراكز المتعددة التراكمية: N خانات فعلية — كل
            # إشارة دخول تفتح مركزاً بحجم الرصيد الجاري ÷ N لحظة الإشارة،
            # والرصيد يتجدد بعد كل إقفال (ربحاً أو خسارة) فتكبر الأحجام.
            max_concurrent = _multi_n
        elif _compounding_on:
            max_concurrent = 1
        else:
            max_concurrent = int(config.max_positions) if (config.max_positions or 0) > 1 else 1
        extra_positions: List[Dict[str, Any]] = []  # المراكز الإضافية 2..N
        max_open_observed = 0
        # ✅ PYR-MAX-DIST1 — حد أقصى لمسافة الدخول الثاني/الثالث عن الدخول الأول (صعوداً أو هبوطاً %)
        _pyr_max_dist_raw = getattr(config, "pyramid_max_distance_from_first_pct", None)
        _pyr_max_dist_pct: Optional[float] = (
            float(_pyr_max_dist_raw) if _pyr_max_dist_raw is not None else None
        )

        def _check_pyr_max_dist(_add_px: float, _first_px: Optional[float]) -> Tuple[bool, Optional[float]]:
            if _pyr_max_dist_pct is None or _first_px is None or _first_px <= 0:
                return True, None
            _dp = abs(float(_add_px) - float(_first_px)) / float(_first_px) * 100.0
            return (_dp <= _pyr_max_dist_pct + 1e-12), _dp
        # ✅ TRAIL-RECLAIM1 — بوابة استرداد شمعة التريلينق (اختيارية · False = بت-بت):
        _tr_reclaim_on = bool(getattr(config, "trailing_reclaim_gate", False))
        _tr_reclaim_bars = max(1, int(getattr(config, "trailing_reclaim_bars", 2) or 2))
        _tr_auto_buy_on = bool(getattr(config, "trailing_reclaim_auto_buy", False)) and _tr_reclaim_on
        _tr_persist_on = bool(getattr(config, "trailing_reclaim_persist", False)) and _tr_reclaim_on
        _tr_persist_ref_price: Optional[float] = None
        _tr_ll_armed_arr = None
        if _tr_persist_on:
            _p_src_df = full_calculated_data if 'full_calculated_data' in locals() and full_calculated_data is not None else data
            for _ll_arm_c in ("ind_zzfetqe_ll_gate_armed", "ind_zzfetq_ll_gate_armed"):
                if _ll_arm_c in _p_src_df.columns:
                    _tr_ll_armed_arr = pd.to_numeric(_p_src_df[_ll_arm_c], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
                    break
        # ✅ TRAIL-RECLAIM-ZZ15M-CANCEL1 (أمر صاحب القرار 2026-12-26):
        # حساب محاور الزقزاق 15m المؤكدة (قمة أو قاع — LuxAlgo length=100 السببي بلا استشراف)
        # لإبطال قفل التريلينق وإيقاف رسم الخط المنقّط البرتقالي فور تكوّن أول زقزاق 15m جديد —
        # لكل استراتيجية تستخدم التريلينق (RM1 + TITAN-6M + SCALP + TITAN-RSI3D-DUAL + غيرها).
        _tr_zz15m_pivot_mask = None
        if (_tr_reclaim_on or _vol_climax_breakout_mode) and len(data) > 0:
            try:
                from app.services.indicators.zigzag_fib_core import zigzag_detect as _zz15_detect
                _z15_ts_ms = np.asarray(timestamps_sec, dtype=np.int64) * 1000
                _z15_n = len(_z15_ts_ms)
                _z15_b = (_z15_ts_ms // 900_000) * 900_000
                _z15_ch = np.empty(_z15_n, dtype=bool)
                _z15_ch[0] = True
                _z15_ch[1:] = _z15_b[1:] != _z15_b[:-1]
                _z15_st = np.flatnonzero(_z15_ch)
                _z15_en = np.empty_like(_z15_st)
                _z15_en[:-1] = _z15_st[1:] - 1
                _z15_en[-1] = _z15_n - 1
                if len(_z15_st) >= 102:
                    _t15 = (_z15_b[_z15_st] // 1000).tolist()
                    _o15 = open_prices[_z15_st].tolist()
                    _h15 = np.maximum.reduceat(high_prices, _z15_st).tolist()
                    _l15 = np.minimum.reduceat(low_prices, _z15_st).tolist()
                    _c15 = close_prices[_z15_en].tolist()
                    _det15 = _zz15_detect(
                        _t15, _o15, _h15, _l15, _c15, len(_t15),
                        mode="luxalgo", length=100, want_series=False, want_touch=False,
                    )
                    _pmask = np.zeros(_z15_n, dtype=bool)
                    for _pv15 in (_det15.get("confirmed") or []):
                        _jb = _pv15.get("confirmed_at_bar")
                        if _jb is not None:
                            _jbi = int(_jb)
                            if 0 <= _jbi < len(_z15_en):
                                _pmask[int(_z15_en[_jbi])] = True
                    _tr_zz15m_pivot_mask = _pmask
            except Exception as _zz15_exc:
                logger.warning(f"TRAIL-RECLAIM-ZZ15M-CANCEL1 precompute failed: {_zz15_exc}")
        # ✅ VOL-CLIMAX-BREAKOUT-GATE1 (أمر صاحب القرار 2026-12-27 · حصرياً لـ TITAN-RSI3D-DUAL):
        # إلغاء تجميد 3 ساعات لـ Vol Climax 1h واستبداله بخط مقاومة أعلى شمعة الكليماكس (H_1h)
        # يُكسر بإغلاق شمعة دقيقة فوقه (أو يُلغى بزقزاق 15m جديد)، مع إبقاء حارس اليومي 1d كما هو:
        #   - ذراع [MACD-3D]: ينتهي حجب الكليماكس فوراً على شمعة كسر الخط نفسها.
        #   - ذراع [RSI-3D]: يُمنع إذا كان RSI 3D قد تجاوز 50 قبل كسر الخط، ويُفتح بعد تبريده <= 50.
        if _vol_climax_breakout_mode and len(data) > 0:
            from app.services.indicators.v46_guards import build_volume_climax_overlay_series
            _vol_arr_bo = (
                np.asarray(data["volume"].values, dtype=np.float64)
                if "volume" in data.columns
                else np.zeros(len(data), dtype=np.float64)
            )
            _vc_ov = build_volume_climax_overlay_series(
                _vc_ts_ms,
                np.asarray(open_prices, dtype=np.float64),
                np.asarray(high_prices, dtype=np.float64),
                np.asarray(low_prices, dtype=np.float64),
                np.asarray(close_prices, dtype=np.float64),
                _vol_arr_bo,
                h1_rvol_min=float(getattr(config, "volume_climax_h1_rvol", 7.0) or 7.0),
                h1_lookback=0,
                d1_rvol_min=float(getattr(config, "volume_climax_d1_rvol", 3.0) or 3.0),
                d1_uw_min=float(getattr(config, "volume_climax_d1_uw_min", 0.45) or 0.45),
                d1_lookback=int(getattr(config, "volume_climax_d1_lookback", 1) or 1),
                h1_breakout_mode=True,
                rsi_3d_vals=_rv3_arr_for_vc,
                zz15m_pivot_mask=_tr_zz15m_pivot_mask,
            )
            _vol_climax_blocked_mask = _vc_ov["blocked_rsi"] if _rsi_3d_1w_gate_on else _vc_ov["blocked_macd"]
            _vc_bstate_list = [float(x) for x in _vc_ov["h1_break_state"]]
            _vc_pre50_list = [float(x) for x in _vc_ov["rsi_pre50_blocked"]]
            _mm_export_series["ind_vol_climax_1h_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_ov["h1_rvol"]]
            _mm_export_series["ind_vol_climax_1h_blocked"] = [float(x) for x in _vc_ov["h1_blocked"]]
            _mm_export_series["ind_vol_climax_1h_event"] = [float(x) for x in _vc_ov["h1_event"]]
            _mm_export_series["ind_vol_climax_1h_level"] = [round(float(x), 8) if np.isfinite(x) else None for x in _vc_ov["h1_level"]]
            _mm_export_series["ind_vol_climax_1h_break_event"] = [float(x) for x in _vc_ov["h1_break_event"]]
            _mm_export_series["ind_vol_climax_1h_break_state"] = _vc_bstate_list
            _mm_export_series["ind_vol_climax_rsi_pre50_blocked"] = _vc_pre50_list
            _mm_export_series["ind_vol_climax_1d_rvol"] = [round(float(x), 3) if np.isfinite(x) else None for x in _vc_ov["d1_rvol"]]
            _mm_export_series["ind_vol_climax_1d_blocked"] = [float(x) for x in _vc_ov["d1_blocked"]]
            _mm_export_series["ind_vol_climax_blocked"] = [float(x) for x in _vol_climax_blocked_mask.astype(np.float64)]
            if _rsi_3d_1w_gate_on and _r3_ts_ms_cache is not None and _rv3_list_cache is not None:
                try:
                    _rsi_cache_map = getattr(self, "_last_rsi_3d_1w_export_by_symbol", None)
                    if not isinstance(_rsi_cache_map, dict):
                        _rsi_cache_map = {}
                        self._last_rsi_3d_1w_export_by_symbol = _rsi_cache_map
                    _rsi_cache_map[symbol] = (
                        _r3_ts_ms_cache,
                        _rv3_list_cache,
                        _rv1w_list_cache,
                        _vc_bstate_list,
                        _vc_pre50_list,
                    )
                except Exception:
                    pass
        _tr_gate_locked = False
        _tr_gate_ref_price: Optional[float] = None
        _tr_gate_dir: Optional[str] = None
        _tr_gate_consec = 0
        _tr_gate_lock_bar = -1
        # ✅ EXEC-1M — استرداد التريلينق على فريم التنفيذ: العدّ يشترط شموعاً
        # خضراء متتالية فوق الخط وعددها green_confirm_candles (طلب الجولة:
        # تجاوز خط الكسر الخاص بالتريلينق ⇒ دخول شراء بإغلاق شمعتين خضراء
        # دقيقه 1m فوق الخط)، والدخول يتنفذ عند إغلاق الشمعة الخضراء الثانية
        # نفسها (سعر/وقت إغلاقها) — الماركر يحمل سعر ووقت الإغلاق المُؤكد.
        _tr_reclaim_req_green = bool(getattr(config, "trailing_reclaim_require_green", False))
        _tr_exec_green = _exec1m_on or _tr_reclaim_req_green
        _tr_exec_needed = (
            max(1, min(int(getattr(config, "green_confirm_candles", 2) or 2), 20))
            if _exec1m_on else _tr_reclaim_bars)
        _tr_ab_fill: Optional[Dict[str, Any]] = None
        # ✅ TRAIL-RECLAIM-CYCLE1 — تحجيم الدورة المزدوج ($10 أولي → $100 بعد استرداد التريلينق → تصفير بتغيّر الاتجاه):
        _tr_cycle_init_raw = getattr(config, "trailing_reclaim_initial_usd", None)
        _tr_cycle_boost_raw = getattr(config, "trailing_reclaim_boosted_usd", None)
        _tr_cycle_sizing_on = (_tr_cycle_init_raw is not None and float(_tr_cycle_init_raw) > 0)
        _tr_cycle_init_usd: Optional[float] = float(_tr_cycle_init_raw) if _tr_cycle_sizing_on else None
        _tr_cycle_boost_usd: Optional[float] = None
        if _tr_cycle_sizing_on:
            if _tr_cycle_boost_raw is not None and float(_tr_cycle_boost_raw) > 0:
                _tr_cycle_boost_usd = float(_tr_cycle_boost_raw)
            else:
                _f12_tmp = _fixed_usd_amount_f12(config)
                _tr_cycle_boost_usd = float(_f12_tmp) if _f12_tmp is not None else float(_tr_cycle_init_usd)
        _tr_cycle_boosted = False
        _tr_cycle_reclaim_level: Optional[float] = None
        _tr_cycle_col_resolved: Optional[str] = None
        _tr_cycle_arr = None
        if _tr_cycle_sizing_on:
            _req_col = getattr(config, "trailing_reclaim_cycle_col", None)
            _cand_cols = ([_req_col] if _req_col else []) + [
                "ind_zzfetqe_zone_on",
                "ind_zzfetq_zone_on",
            ]
            _src_df = full_calculated_data if 'full_calculated_data' in locals() and full_calculated_data is not None else data
            for _cc in _cand_cols:
                if _cc and _cc in _src_df.columns:
                    _tr_cycle_col_resolved = _cc
                    _tr_cycle_arr = pd.to_numeric(_src_df[_cc], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
                    break
        # ✅ TRAIL-RECLAIM-AUTOBUY1 — مصفوفات التحقق السريع من رصة EMA و EMA(1500) عند الدخول المباشر
        _tr_ab_stack_arr = None
        _tr_ab_e500_arr = None
        _tr_ab_e1500_arr = None
        _tr_ab_lmr_arr = None
        _tr_ab_rsi_cross_arr = None
        _tr_ab_rsi_ma_arr = None
        _tr_ab_zone_arr = None
        _tr_ab_b9_arr = None
        _ab_ema_gate_enabled_global = True
        for _ind_cfg in ((config.strategy_config or {}).get("indicators") or []):
            if isinstance(_ind_cfg, dict) and "quantum_ema" in str(_ind_cfg.get("name") or ""):
                _eg = (_ind_cfg.get("params") or {}).get("ema_gate")
                if isinstance(_eg, str) and _eg.strip().lower() in ("none", "off", "false", "0", ""):
                    _ab_ema_gate_enabled_global = False
                elif isinstance(_eg, list) and len(_eg) == 0:
                    _ab_ema_gate_enabled_global = False
        if _tr_auto_buy_on:
            _ab_src_df = full_calculated_data if 'full_calculated_data' in locals() and full_calculated_data is not None else data
            _ab_ema_gate_enabled = _ab_ema_gate_enabled_global
            if _ab_ema_gate_enabled and "ind_zzfetqe_ema_stack_ok" in _ab_src_df.columns:
                _tr_ab_stack_arr = pd.to_numeric(_ab_src_df["ind_zzfetqe_ema_stack_ok"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            if "ind_zzfetqe_ema_500" in _ab_src_df.columns:
                _tr_ab_e500_arr = pd.to_numeric(_ab_src_df["ind_zzfetqe_ema_500"], errors="coerce").to_numpy(dtype=np.float64)
            if "ind_mtfema_value" in _ab_src_df.columns:
                _tr_ab_e1500_arr = pd.to_numeric(_ab_src_df["ind_mtfema_value"], errors="coerce").to_numpy(dtype=np.float64)
            if "ind_lmr_gate" in _ab_src_df.columns:
                _tr_ab_lmr_arr = pd.to_numeric(_ab_src_df["ind_lmr_gate"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            if "ind_lmr_rsi_cross_ok" in _ab_src_df.columns:
                _tr_ab_rsi_cross_arr = pd.to_numeric(_ab_src_df["ind_lmr_rsi_cross_ok"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            if "ind_lmr_rsi_ma_ok" in _ab_src_df.columns:
                _tr_ab_rsi_ma_arr = pd.to_numeric(_ab_src_df["ind_lmr_rsi_ma_ok"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            if "ind_zzfetqe_zone_on" in _ab_src_df.columns:
                _tr_ab_zone_arr = pd.to_numeric(_ab_src_df["ind_zzfetqe_zone_on"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            elif "ind_zzfetq_zone_on" in _ab_src_df.columns:
                _tr_ab_zone_arr = pd.to_numeric(_ab_src_df["ind_zzfetq_zone_on"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            if "ind_b9g_buy" in _ab_src_df.columns:
                _tr_ab_b9_arr = pd.to_numeric(_ab_src_df["ind_b9g_buy"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
        _tr_gate_stats: Dict[str, Any] = {
            "enabled": _tr_reclaim_on,
            "bars_required": _tr_exec_needed,
            "require_green": _tr_exec_green,
            "auto_buy_enabled": _tr_auto_buy_on,
            "auto_buys": 0,
            "locks": 0,
            "unlocks": 0,
            "blocked_entries": 0,
            "cycle_sizing_enabled": _tr_cycle_sizing_on,
            "initial_usd": _tr_cycle_init_usd,
            "boosted_usd": _tr_cycle_boost_usd,
            "cycle_col": _tr_cycle_col_resolved,
            "initial_entries": 0,
            "boosted_entries": 0,
            "reclaim_breaks": 0,
            "cycle_resets": 0,
            "persist_enabled": _tr_persist_on,
            "ll_cancellations": 0,
            # ✅ EXEC-1M — صدى وضع الاسترداد على فريم التنفيذ
            "exec_ltf_enabled": bool(_tr_exec_green),
            "exec_ltf_timeframe": (_exec1m_label if _tr_exec_green else None),
            "exec_ltf_green_required": bool(_tr_exec_green),
            "exec_ltf_bars_required": (int(_tr_exec_needed) if _tr_exec_green else None),
            "exec_ltf_fill": ("close_of_confirming_candle" if _tr_exec_green else "next_open"),
        }
        # ✅ TRAIL-RECLAIM-AUTOBUY1 — بيانات رسم خطوط قفل التريلينق ونقاط الشراء المباشر لشارت الباك-تست
        _tr_reclaim_lines: List[Dict[str, Any]] = []
        _tr_reclaim_active_idx: Optional[int] = None
        _tr_auto_buy_markers: List[Dict[str, Any]] = []
        _tr_last_recorded_lock_bar: int = -1

        def _tr_open_draw_line(bar_i: int, bar_ts: int, ref_px: float, direction: str, kind: str) -> None:
            nonlocal _tr_reclaim_active_idx, _tr_last_recorded_lock_bar
            if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active":
                _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] = "superseded"
                _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(bar_i)
                _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(bar_ts)
            _tr_reclaim_lines.append({
                "id": len(_tr_reclaim_lines) + 1,
                "direction": str(direction or "LONG").lower(),
                "ref_price": float(ref_px),
                "lock_bar": int(bar_i),
                "lock_time": int(bar_ts),
                "end_bar": int(bar_i),
                "end_time": int(bar_ts),
                "status": "active",
                "reclaim_bar": None,
                "reclaim_time": None,
                "reclaim_close": None,
                "auto_buy_triggered": False,
                "kind": kind,
                "style": {"color": "#FF9800", "dash": "dotted", "width": 2},
            })
            _tr_reclaim_active_idx = len(_tr_reclaim_lines) - 1
            _tr_last_recorded_lock_bar = int(bar_i)
        risk_echo = {
            "trailing_reclaim_gate": _tr_gate_stats,
            "stop_loss_percent": float(_sl_cfg) if _sl_cfg is not None else None,
            "stop_loss_active": bool(sl_active),
            "take_profit_percent": float(_tp_cfg) if _tp_cfg is not None else None,
            "take_profit_active": bool(tp_active),
            "trailing_stop_percent": float(_trail_cfg) if _trail_cfg is not None else None,
            "trailing_active": bool(trail_active),
            # ✅ TRAILMODE1 — صدى النمط المطبّق فعلاً (None = التاريخي peak_pct)
            "trailing_stop_mode": _trail_mode,
            "trailing_stop_semantics": (
                "TRAILMODE1-rise_pct: خط التريلينق = القمة − نسبة%×(القمة−الدخول) — "
                "النزول من إجمالي الارتفاع من سعر الشراء إلى القمة"
                if _trail_rise else
                "TRAILMODE1-peak_pct (التاريخي): خط التريلينق = القمة×(1−نسبة%) — "
                "النزول من أعلى قمة سعرية نفسها"),
            # ✅ TP3-SLTRAIL1 — صدى التعايش: التريلينق يُلغي التيبي الكامل فقط؛
            # الستوب الحامي (إن أُرسل) يعمل معه. المفتاح التاريخي بقيمته
            # الصادقة الجديدة: صحيح فقط عند تفعيل التريلينق بلا ستوب مُرسل
            # (كل الحمولات القديمة بت-بت).
            "trailing_cancels_sl_tp": bool(trail_active and not sl_active),
            "trailing_cancels_tp": bool(trail_active),
            "sl_trailing_coexist": bool(trail_active and sl_active),
            "sl_trailing_semantics": (
                "TP3-SLTRAIL1: الستوب الحامي قاع صلب يعمل مع التريلينق — "
                "الأولوية داخل الشمعة: (1) لمسة الستوب تُغلق الكمية كاملة "
                "عند سعر الستوب ثم (2) إغلاق التريلينق (هبوط النسبة من "
                "أعلى قمة) ثم (3) الجني المقسم"
                if (trail_active and sl_active) else None),
            "max_positions_requested": int(config.max_positions) if config.max_positions is not None else None,
            "max_concurrent_applied": max_concurrent,
            # ✅ R62 — صدى وضع المراكز المتعددة التراكمية (شفافية كاملة)
            "multi_position_compounding": _multi_n is not None,
            "multi_position_slots": _multi_n,
            # ✅ R60 — صدى وضع التراكم (شفافية كاملة للفرونت والمكتبة)
            "compounding": _compounding_on,
            "compounding_semantics": (
                "R60: كل صفقة بـ100% من الرصيد الجاري + مركز واحد فقط"
                if _compounding_on else None
            ),
            "multi_position_semantics": (
                f"R62: كل مركز جديد = الرصيد الجاري ÷ {_multi_n} "
                f"(حتى {_multi_n} مراكز متزامنة، الحجم يتجدد بعد كل إقفال)"
                if _multi_n is not None else None
            ),
            # ✅ SPLIT-TP1 — صدى الجني المقسم (شفافية كاملة للفرونت والمكتبة)
            "take_profit_splits": (
                [{"gain_percent": float(l["gain"]), "size_percent": float(l["size_pct"])}
                 for l in split_tp_levels] if split_tp_active else None),
            "split_tp_active": bool(split_tp_active),
            "tp_step_sl_enabled": bool(tp_step_sl_enabled),
            "trailing_activate_after_tp": trailing_activate_after_tp,
            "max_entry_candle_jump_pct": _pump_max_jump_pct,
            "pump_guard_cooldown_hours": (_pump_cooldown_hours if _pump_guard_on else None),
            "split_tp_total_size_percent": (
                float(sum(l["size_pct"] for l in split_tp_levels))
                if split_tp_active else None),
            "split_tp_semantics": (
                "SPLIT-TP1: كل مستوى يبيع نسبته من الكمية الأصلية عند سعر"
                " gain% (لمسة داخل الشمعة) — مرة واحدة لكل صفقة؛ الباقي يبقى"
                " تحت تصرف بقية المخارج"
                if split_tp_active else None),
            # ✅ SPLIT-ZZ1 — صدى الخروج المقسم بانعكاس الهيكل (شفافية كاملة)
            "structure_split_exits": (
                [{"resolution": str(r["resolution"]),
                  "length": int(r["length"]),
                  "size_percent": float(r["size_pct"]),
                  **({"name": str(r["name"])} if r.get("name") else {})}
                 for r in structure_split_rules] if structure_split_active else None),
            "structure_split_active": bool(structure_split_active),
            "structure_split_total_size_percent": (
                float(sum(r["size_pct"] for r in structure_split_rules))
                if structure_split_active else None),
            "structure_split_semantics": (
                "SPLIT-ZZ1: كل قاعدة تحسب انعكاس هيكل الزقزاق (LL+LH) على "
                "فريمها (same=فريم الشارت · أدق=بيانات حقيقية · أعلى=تجميع "
                "صاعد) وعند كل انعكاس أثناء فتح الصفقة تُباع حصتها من الكمية "
                "الأصلية عند open الشمعة التالية (Next-Open)؛ الكمية تنفد "
                "بالقص الدفاعي والختام عند الاستنفاد سببه Structure Split "
                "Exit (Full)"
                if structure_split_active else None),
            "structure_split_rules_meta": (
                [dict(m) for m in structure_split_meta]
                if structure_split_active else None),
            # ✅ R9-DCA — صدى تعزيزات الشراء عند الهبوط (شفافية كاملة)
            "dca_rebuy_drops_pct": (
                [float(d) for d in dca_drops] if dca_active else None),
            "dca_rebuy_active": bool(dca_active),
            "dca_rebuy_fired_total": int(dca_fired_total),
            "dca_rebuy_semantics": (
                "R9-DCA: لمس اللمّة تحت (الدخول الأول × (1−drop%)) يفتح شراءً"
                " تعزيزياً بنفس القيمة الاسمية USD للشراء الأول (1:1:1 — عقد"
                " ج41)؛ كل تعزيز مركز مستقل بإدارة كاملة (جني مقسم + تريلينق"
                " خاصة به) يُدار من شمعة إطلاقه، وإشارة الخروج تغلق الجميع"
                if dca_active else None),
        }

        # ✅ الجولة 12: نموذج التنفيذ المطبق فعلياً (next_open افتراضياً)
        fill_model_str = str(getattr(config, "fill_model", "next_open") or "next_open")

        # ✅ R58 — توحيد دلالات الحجم + جدار النهاية + حاجز الإفلاس
        # (البلاغ #10000042: حجم 100% بدل 1% + تداول بعد نهاية النافذة +
        #  رصيد سالب استمر يتداول بأحجام سالبة وانعكست إشارة الربح)
        _risk_frac = _resolve_risk_fraction(config)
        # ✅ R70FIX12 — وضع المبلغ الثابت بالدولار (None = خامل بت-بت):
        # كل دخول بقيمة اسمية ثابتة لا تتبع الرصيد؛ وعند نقص الرصيد
        # المتاح دونها يُقيَّد الدخول بقدر المتاح فقط (بلا رافعة ضمنية —
        # قيد فلسفة R58) ويُوسم الصفقة fixed_usd_clamped في metadata.
        _fixed_usd_f12 = _fixed_usd_amount_f12(config)

        def _entry_notional_f12(balance: float) -> Tuple[float, bool]:
            """✅ R70FIX12 — القيمة الاسمية لدخول جديد + علم التقييد بالرصيد.

            الوضع الخامل (كل الحمولات القائمة بت-بت): الرصيد × الكسر —
            نفس حاصل ضرب المحرك التاريخي حرفياً. الوضع الثابت: المبلغ
            حرفياً؛ وإن نقص الرصيد فبقدر المتاح + علم تقييد للصدى.
            ✅ TRAIL-RECLAIM-CYCLE1: عند تفعيل تحجيم الدورة المزدوج، يستخدم
            المبلغ الأولي ($10) قبل الاسترداد والمعزّز ($100) بعده.
            """
            if _tr_cycle_sizing_on:
                _target_usd = float(_tr_cycle_boost_usd if _tr_cycle_boosted else _tr_cycle_init_usd)
                if _tr_cycle_boosted:
                    _tr_gate_stats["boosted_entries"] += 1
                else:
                    _tr_gate_stats["initial_entries"] += 1
                if balance >= _target_usd:
                    return _target_usd, False
                return max(balance, 0.0), True
            if _fixed_usd_f12 is None:
                return balance * _risk_frac, False
            if balance >= _fixed_usd_f12:
                return _fixed_usd_f12, False
            return max(balance, 0.0), True

        _end_ts = None
        _end_dt = getattr(config, "end_date", None)
        if _end_dt is not None:
            try:
                _end_ts = int(pd.Timestamp(_end_dt).timestamp())
            except Exception:  # noqa: BLE001 — الجدار رفاهية دفاعية لا شرط بقاء
                _end_ts = None
        account_blown = False
        _liquidation_truncated = 0.0

        def _force_close_all(price: float, ts, reason: str) -> None:
            """✅ R58 — تصفية كاملة عند جدار النهاية أو إفلاس الحساب.

            تغلق المركز الأساسي وكل المراكز الإضافية عند «سعر» الشمعة الحالية
            (open أول شمعة بعد الجدار — نموذج تنفيذ واقعي)، تسجّل الصفقات
            ونقاط الخروج، ثم تثبّت الرصيد عند صفر إن سال (لا يمكن للحساب أن
            يخسر أكثر من رأس ماله — أرضية الواقع المالي).
            """
            nonlocal current_state, trade_id, entry_price, position_size
            nonlocal sl_price, tp_price, trail_peak, account_balance
            nonlocal cumulative_pnl, account_blown, _liquidation_truncated
            nonlocal split_tp_pending, split_tp_original_size  # ✅ SPLIT-TP1
            nonlocal dca_pending, dca_base_entry_price, dca_base_notional_usd  # ✅ R9-DCA
            if current_state != 'NEUTRAL' and trade_id:
                _pnl_fc = ((price - entry_price) * position_size
                           if current_state == 'LONG'
                           else (entry_price - price) * position_size)
                _inv_fc = entry_price * position_size
                _pct_fc = (_pnl_fc / _inv_fc) * 100 if _inv_fc else 0.0
                _net_fc = self._close_trade_logic(
                    trades, trade_id, price, ts, reason, _pnl_fc, _pct_fc, config,
                )
                account_balance += _net_fc
                cumulative_pnl += _net_fc
                equity_curve.append(account_balance)
                # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                _fc_tot = _split_tp_display_totals(trade_id)
                if _fc_tot:
                    _net_fc, _pct_fc = _fc_tot[0], _fc_tot[1]
                trade_points.append({
                    "timestamp": ts,
                    "type": "exit",
                    "trade_id": trade_id,
                    "price": float(price),
                    "exit_price": float(price),
                    "exit_reason": reason,
                    "pnl": float(_net_fc),
                    "pnl_percentage": float(_pct_fc),
                    "entry_price": float(entry_price),
                    "position_size": float(position_size),
                    "position_type": current_state.lower(),
                    "commission": 0.0,
                    "fill_entry": fill_model_str,
                    "fill_exit": fill_model_str,
                    "direction": current_state.lower(),
                    "symbol": symbol,
                })
                current_state = 'NEUTRAL'
                trade_id = None
                entry_price = 0.0
                position_size = 0.0
                sl_price = 0.0
                tp_price = 0.0
                trail_peak = 0.0
                split_tp_pending = []  # ✅ SPLIT-TP1 — الصفقة انتهت
                dca_pending = []  # ✅ R9-DCA — الدورة انتهت (التعزيزات تُغلق معها)
                dca_base_entry_price = 0.0
                dca_base_notional_usd = 0.0
            for _xp in list(extra_positions):
                _xs = _xp['position_size']
                if _xp['direction'] == 'LONG':
                    _xpnl = (price - _xp['entry_price']) * _xs
                else:
                    _xpnl = (_xp['entry_price'] - price) * _xs
                _xinv = _xp['entry_price'] * _xs
                _xpct = (_xpnl / _xinv) * 100 if _xinv else 0.0
                _xnet = self._close_trade_logic(
                    trades, _xp['trade_id'], price, ts, reason, _xpnl, _xpct, config,
                )
                account_balance += _xnet
                cumulative_pnl += _xnet
                equity_curve.append(account_balance)
                # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                _fc_tot_x = _split_tp_display_totals(_xp['trade_id'])
                if _fc_tot_x:
                    _xnet, _xpct = _fc_tot_x[0], _fc_tot_x[1]
                trade_points.append({
                    "timestamp": ts,
                    "type": "exit",
                    "trade_id": _xp['trade_id'],
                    "price": float(price),
                    "exit_price": float(price),
                    "exit_reason": reason,
                    "pnl": float(_xnet),
                    "pnl_percentage": float(_xpct),
                    "entry_price": float(_xp['entry_price']),
                    "position_size": float(_xs),
                    "position_type": _xp['direction'].lower(),
                    "stop_loss": float(_xp['sl_price']) if _xp['sl_price'] else None,
                    "take_profit": float(_xp['tp_price']) if _xp['tp_price'] else None,
                    "commission": 0.0,
                    "fill_entry": fill_model_str,
                    "fill_exit": fill_model_str,
                    "direction": _xp['direction'].lower(),
                    "symbol": symbol,
                    "position_kind": _xp.get('position_kind', 'additional'),
                })
                extra_positions.remove(_xp)
            if account_balance < 0:
                # ✅ R58 — أرضية الواقع: التصفية لا تدع الرصيد سالباً أبداً
                _liquidation_truncated = -account_balance
                account_balance = 0.0
                equity_curve.append(0.0)
            if reason.startswith("Liquidation"):
                account_blown = True

        # ------------------------------------------------------------------
        # ✅ SPLIT-TP1 — تشغيل مستويات الجني المقسم لمركز واحد عند الشمعة الحالية
        # ------------------------------------------------------------------
        def _fire_split_tp_levels(
            pos_trade_id, direction, entry_price_val, size_now, original_size,
            pending, ts, hi, lo,
        ):
            """يشغّل المستويات الملموسة هذه الشمعة (تصاعدياً — لمسة ⇐ بيع جزئي).

            يُقيَّد الجني لحظة تنفيذه على كائن الصفقة نفسه (metadata.split_tp:
            أحداث + رصيد محقق + المتبقي) — والختام لاحقاً في _close_trade_logic
            يُسوّي pnl الصفقة إلى الإجمالي الكلي (جني مقسم + ختامي على المتبقي).

            يرجع (الحجم الجديد، نقاط الجني المنفذة، هل استُنفد المركز كله،
            سعر آخر مستوى جُني). أولوية داخل الشمعة: الستوب الحامي أولاً (يفحصه
            المستدعي قبلنا) ثم الجني المقسم ثم التيبي الكامل على المتبقي.
            """
            nonlocal account_balance, cumulative_pnl
            executed: List[Dict[str, Any]] = []
            new_size = float(size_now)
            fully_closed = False
            last_trig = None
            if not (pos_trade_id and pending):
                return new_size, executed, fully_closed, last_trig
            _orig = float(original_size) if original_size else float(size_now)
            for lvl in list(pending):
                g = float(lvl["gain"])
                sp = float(lvl["size_pct"])
                if direction == 'LONG':
                    trig = entry_price_val * (1.0 + g / 100.0)
                    touched = (hi is not None and hi >= trig)
                else:
                    trig = entry_price_val * (1.0 - g / 100.0)
                    touched = (lo is not None and lo <= trig)
                if not touched:
                    break  # تصاعدي — ما بعده أعلى ولم يُلمس بعد
                pending.remove(lvl)  # كل مستوى مرة واحدة لكل صفقة (Latch)
                want = _orig * sp / 100.0
                part = want if want < new_size else new_size  # لا بيع فوق المتاح
                if part <= _EPS_SIZE:
                    continue
                if direction == 'LONG':
                    p_pnl = (trig - entry_price_val) * part
                else:
                    p_pnl = (entry_price_val - trig) * part
                new_size -= part
                # ✅ التقييد على كائن الصفقة (المصدر الوحيد للحقيقة عند الختام)
                for _tr in trades:
                    if _tr.id == pos_trade_id:
                        _md = _tr.metadata if isinstance(_tr.metadata, dict) else {}
                        _st = _md.get("split_tp")
                        if _st is None:
                            _st = {
                                "original_size": _orig,
                                "realized_pnl": 0.0,
                                "events": [],
                                "levels_config": [
                                    {"gain_percent": float(l["gain"]),
                                     "size_percent": float(l["size_pct"])}
                                    for l in split_tp_levels],
                            }
                            _md["split_tp"] = _st
                        _st["realized_pnl"] = float(
                            _st.get("realized_pnl") or 0.0) + p_pnl
                        _st["remaining_size"] = float(new_size)
                        _st["events"].append({
                            "time": str(ts),
                            "gain_percent": g,
                            "size_percent": sp,
                            "size_sold": float(part),
                            "price": float(trig),
                            "pnl": float(p_pnl),
                            "remaining_size": float(new_size),
                        })
                        break
                account_balance += p_pnl
                cumulative_pnl += p_pnl
                equity_curve.append(account_balance)
                executed.append({
                    "timestamp": ts,
                    "type": "partial_exit",
                    "trade_id": pos_trade_id,
                    "price": float(trig),
                    "exit_price": float(trig),
                    "exit_reason": f"Split TP +{g:g}% ({sp:g}%)",
                    "pnl": float(p_pnl),
                    "pnl_percentage": (p_pnl / (entry_price_val * part) * 100.0)
                                      if part else 0.0,
                    "entry_price": float(entry_price_val),
                    "position_size": float(part),
                    "position_type": str(direction).lower(),
                    "position_kind": "partial",
                    "size_percent": float(sp),
                    "gain_percent": float(g),
                    "remaining_size": float(new_size),
                    "remaining_percent_of_original": (
                        float(new_size / _orig * 100.0) if _orig else 0.0),
                    "stop_loss": None,
                    "take_profit": None,
                    "commission": 0.0,
                    "fill_entry": fill_model_str,
                    "fill_exit": fill_model_str,
                    "direction": str(direction).lower(),
                    "symbol": symbol,
                })
                last_trig = trig
                if new_size <= _EPS_SIZE:
                    fully_closed = True
                    break
            return new_size, executed, fully_closed, last_trig

        def _split_tp_display_totals(pos_trade_id):
            """✅ SPLIT-TP1 + ✅ SPLIT-ZZ1 — إجماليات العرض بعد الختام.

            يرجع (pnl الكلي، pnl_percentage الكلي، الكمية الأصلية) من كائن
            الصفقة بعد مصالحة _close_trade_logic — أو None إن لم تُجزأ الصفقة
            بأي نوع من الجني الجزئي (split_tp و/أو structure_split)
            (السلوك التاريخي بت-بت: المتغيرات المحلية تُستخدم كما هي).
            """
            if not pos_trade_id:
                return None
            for _tr in trades:
                if _tr.id == pos_trade_id and _tr.exit_time is not None:
                    _md = (_tr.metadata or {})
                    _st_tp = _md.get("split_tp")
                    _st_zz = _md.get("structure_split")
                    _has_tp = bool(_st_tp and _st_tp.get("events"))
                    _has_zz = bool(_st_zz and _st_zz.get("events"))
                    if _has_tp or _has_zz:
                        _orig = float(
                            ((_st_tp or {}).get("original_size")
                             or (_st_zz or {}).get("original_size")
                             or _tr.position_size or 0.0))
                        return (float(_tr.pnl or 0.0),
                                float(_tr.pnl_percentage or 0.0),
                                _orig)
                    return None
            return None

        # ------------------------------------------------------------------
        # ✅ SPLIT-ZZ1 — تشغيل بيع جزئي بانعكاس هيكل الزقزاق لمركز واحد
        # ------------------------------------------------------------------
        def _fire_structure_split_exit(
            pos_trade_id, direction, entry_price_val, size_now,
            original_size, rule, rule_idx, exec_price, ts,
        ):
            """يبيع حصة القاعدة (rule) من الكمية الأصلية عند exec_price.

            يُستدعى من نقطة التنفيذ (open الشمعة) عند وجود حدث انعكاس مؤكد
            على إغلاق الشمعة السابقة لأي قاعدة فعّالة — الحدث مرة واحدة
            (علم الشمعة السابقة يُستهلك بمعالجتها). يُقيّد الجني لحظة تنفيذه
            على كائن الصفقة نفسه (metadata.structure_split) والختام لاحقاً
            في _close_trade_logic يُسوّي pnl الصفقة إلى الإجمالي الكلي.

            يرجع (الحجم الجديد، نقطة الجني، هل استُنفد المركز كله).
            """
            nonlocal account_balance, cumulative_pnl
            if not pos_trade_id:
                return float(size_now), None, False
            _orig = float(original_size) if original_size else float(size_now)
            sp = float(rule["size_pct"])
            want = _orig * sp / 100.0
            part = want if want < float(size_now) else float(size_now)
            if part <= _EPS_SIZE:
                return float(size_now), None, False
            new_size = float(size_now) - part
            if direction == 'LONG':
                p_pnl = (exec_price - entry_price_val) * part
            else:
                p_pnl = (entry_price_val - exec_price) * part
            _res_label = str(rule["resolution"])
            _len = int(rule["length"])
            _rule_label = (rule.get("name") or
                           f"{_res_label}·L{_len}")
            # ✅ التقييد على كائن الصفقة (المصدر الوحيد للحقيقة عند الختام)
            for _tr in trades:
                if _tr.id == pos_trade_id:
                    _md = _tr.metadata if isinstance(_tr.metadata, dict) else {}
                    _sz = _md.get("structure_split")
                    if _sz is None:
                        _sz = {
                            "original_size": _orig,
                            "realized_pnl": 0.0,
                            "events": [],
                            "rules_config": [
                                {"resolution": str(r["resolution"]),
                                 "length": int(r["length"]),
                                 "size_percent": float(r["size_pct"])}
                                for r in structure_split_rules],
                        }
                        _md["structure_split"] = _sz
                    _sz["realized_pnl"] = float(
                        _sz.get("realized_pnl") or 0.0) + p_pnl
                    _sz["remaining_size"] = float(new_size)
                    _sz["events"].append({
                        "time": str(ts),
                        "resolution": _res_label,
                        "length": _len,
                        "rule": _rule_label,
                        "size_percent": sp,
                        "size_sold": float(part),
                        "price": float(exec_price),
                        "pnl": float(p_pnl),
                        "remaining_size": float(new_size),
                    })
                    break
            account_balance += p_pnl
            cumulative_pnl += p_pnl
            equity_curve.append(account_balance)
            point = {
                "timestamp": ts,
                "type": "partial_exit",
                "trade_id": pos_trade_id,
                "price": float(exec_price),
                "exit_price": float(exec_price),
                "exit_reason": f"Structure Split {_rule_label} ({sp:g}%)",
                "pnl": float(p_pnl),
                "pnl_percentage": (p_pnl / (entry_price_val * part) * 100.0)
                                  if part else 0.0,
                "entry_price": float(entry_price_val),
                "position_size": float(part),
                "position_type": str(direction).lower(),
                "position_kind": "partial",
                "resolution": _res_label,
                "length": _len,
                "size_percent": float(sp),
                "remaining_size": float(new_size),
                "remaining_percent_of_original": (
                    float(new_size / _orig * 100.0) if _orig else 0.0),
                "stop_loss": None,
                "take_profit": None,
                "commission": 0.0,
                "fill_entry": fill_model_str,
                "fill_exit": fill_model_str,
                "direction": str(direction).lower(),
                "symbol": symbol,
            }
            fully_closed = new_size <= _EPS_SIZE
            return new_size, point, fully_closed

        # متغيرات النموذج المتقدم (Pending Decision)
        pending_decision = None  # سيحمل القرار من الشمعة السابقة للتنفيذه الآن
        executed_decision = None  # القرار الذي تم تنفيذه في هذه الشمعة

        # حلقة المحاكاة (Bar-by-Bar Simulation)
        import time
        t_total_start = time.perf_counter()
        t_strategy = 0.0
        t_visual = 0.0
        t_loop = 0.0
        elapsed = 0.0

        # ✅ HEARTBEAT-WATCHDOG1 — قناة التقدم الحي للحلقة (مرة واحدة، لا getattr
        # داخل الحلقة): نداء sync كل 20,000 شمعة يُغذّي خيط النبض بنسبة
        # i/total فتنشر للسجل — غياب القناة ⇒ صفر استدعاءات بت-بت بتاماً.
        _prog_cb = getattr(self, "_on_progress_cb", None)
        _n_data = len(data)
        _prog_every = 20000

        for i in range(len(data)):
            t_loop_start = time.perf_counter()
            # current_bar = data.iloc[i]
            # current_time = data.index[i]
            # current_time_sec = int(pd.to_datetime(current_time).timestamp())

            if _prog_cb is not None and (i % _prog_every == 0 or i == _n_data - 1):
                _prog_cb({"stage": "sim", "symbol": symbol,
                          "done": i, "total": _n_data})


            current_time = data.index[i]  # ✅ نحتاج هذا للـ timestamp فقط
            current_time_sec = timestamps_sec[i]  # ✅ من المصفوفة المحضرة
            open_price = open_prices[i]      # ✅
            high_price = high_prices[i]      # ✅
            low_price = low_prices[i]        # ✅  
            close_price = close_prices[i]    # ✅
            volume_val = volume_vals[i]      # ✅

            # ✅ R58 — حاجز الإفلاس (Liquidation): رصيد ≤ 0 يعني انتهاء الحساب.
            # بلاغ #10000042: المحرك استمر يتداول برصيد سالب ففتح مراكز بأحجام
            # سالبة (-354 و-1,247…) فانعكست إشارة الربح: تيك بروفت خاسر$ وستوب
            # رابح$. الآن: نصفي كل ما هو مفتوح عند open هذه الشمعة ونقف.
            if account_balance <= 0:
                if current_state != 'NEUTRAL' or extra_positions:
                    _force_close_all(open_price, current_time, "Liquidation (Account Blown)")
                account_blown = True
                break

            # ✅ R58 — جدار نهاية النافذة داخل المحرك (خط الدفاع الثاني):
            # بلاغ #10000042: نافذة 2023-10-14 → 2025-02-02 نُفّذت حتى «الآن»
            # (دخول 17 صفقة بعد النهاية وخروج End of Data عند نهاية البيانات).
            # حتى لو تسربت شموع أبعد من end_date عبر أي مسار بيانات، لا تُتاجر
            # بعد النهاية — الإغلاق عند إغلاق آخر شمعة داخل النافذة
            # (إغلاق الشمعة التي تسبق الجدار يقع عند النهاية نفسها بالضبط).
            if _end_ts is not None and current_time_sec > _end_ts:
                if i > 0:
                    _force_close_all(float(close_prices[i - 1]), data.index[i - 1], "End of Data")
                else:
                    _force_close_all(open_price, current_time, "End of Data")
                break

            # متغيرات مؤقتة لهذه الشمعة
            entering_trade = False
            exiting_trade = False
            exit_price = None
            exit_reason = None
            pnl = 0.0
            pnl_gross = 0.0
            pnl_percentage = 0.0
            balance_before_exit = account_balance 
            # ✅ R55 — أحداث المراكز الإضافية في هذه الشمعة (دخول/خروج)
            extra_entries_bar: List[Dict[str, Any]] = []
            extra_exits_bar: List[Dict[str, Any]] = []
            # ✅ SPLIT-TP1 — نقاط الجني المقسم لهذه الشمعة (المركز الأساسي + الإضافي)
            split_exits_bar: List[Dict[str, Any]] = []

            # ✅ الجولة 12: بيانات الصفقة المغلقة محفوظة قبل التصفير — كانت
            # entry_price/position_size تعود 0.0 في نقاط الخروج (bug قديم)
            closed_entry_price = 0.0
            closed_entry_time = None
            closed_sl = 0.0
            closed_tp = 0.0
            closed_size = 0.0

            
            volume_bar = volume_bars_dict.get(current_time_sec)
            climax_point = climax_points_dict.get(current_time_sec)            
            
            closed_trade_id = None
            closed_position_type = None

            # حساب الربح غير المتحقق إذا كان هناك مركز مفتوح
            unrealized_pnl = 0.0
            if current_state != 'NEUTRAL' and entry_price > 0:
                if current_state == 'LONG':
                    unrealized_pnl = (close_price - entry_price) * position_size
                else:
                    unrealized_pnl = (entry_price - close_price) * position_size
            # ✅ R55 — أرباح المراكز الإضافية غير المتحققة (مستقلة لكل مركز)
            for _xp in extra_positions:
                if _xp['entry_price'] > 0 and _xp['position_size'] > 0:
                    if _xp['direction'] == 'LONG':
                        unrealized_pnl += (close_price - _xp['entry_price']) * _xp['position_size']
                    else:
                        unrealized_pnl += (_xp['entry_price'] - close_price) * _xp['position_size']
            
            current_account_balance = account_balance + unrealized_pnl

            # ==========================================================
            # المرحلة 1: التنفيذ (Execution) - عند فتح الشمعة
            # ==========================================================
            
            # تسجيل القرار المنفذ حالياً
            executed_decision = pending_decision

            # ✅ إصلاح جوهري: إشارة الخروج من قواعد الاستراتيجية (exit_rules)
            # تعود كـ HOLD مع metadata.trigger == "exit_rule" — كان المحرك
            # يتجاهلها تماماً فلا يُغلق المركز أبداً إلا عبر SL/TP!
            exit_signal_triggered = bool(
                pending_decision
                and pending_decision.action == DecisionAction.HOLD
                and current_state != 'NEUTRAL'
                and isinstance(getattr(pending_decision, "metadata", None), dict)
                and pending_decision.metadata.get("trigger") == "exit_rule"
            )

            # ✅ SMART-EXIT1 — «إغلاق الخاسر فقط» (طلب صاحب القرار: النظام الذكي
            # يطلع من الصفقات الخاسرة): عند True تُغلق هذه الإشارة المراكز
            # الخاسرة عند سعر التنفيذ فقط (الرابحة تركب — مع تجاوب الكل عند
            # انعكاس الإشارة). افتراضياً False ⇒ دلالات الإغلاق الكامل بت-بت.
            exit_only_losing = bool(
                exit_signal_triggered
                and isinstance(getattr(pending_decision, "metadata", None), dict)
                and pending_decision.metadata.get("only_losing") is True
            )

            target_state = 'NEUTRAL'
            
            if pending_decision:
                if pending_decision.action == DecisionAction.BUY:
                    target_state = 'LONG'
                elif pending_decision.action == DecisionAction.SELL:
                    if not config.enable_short_selling:
                        target_state = 'NEUTRAL'
                    else:
                        target_state = 'SHORT'
                # الأحوال الأخرى (Hold) تبقى NEUTRAL
            
            # تنفيذ إغلاق مركز قديم (Signal Reversal أو Exit Signal أو MACD Matrix Exit)
            # ✅ إصلاح: لم نعد نعيد تعيين close_price (كان يشوّه بقية حسابات الشمعة).
            # نستخدم متغيراً منفصلاً execution_price مع الحفاظ على دلالات Next-Bar-Open
            _mm_exit_trig = bool(
                _mm_exit_on
                and _mm_exit_hit is not None
                and current_state != 'NEUTRAL'
                and i > 0
                and (i - 1) < len(_mm_exit_hit)
                and _mm_exit_hit[i - 1]
            )
            _pdd_exit_trig = False
            if (
                _pdd_macd_hit is not None
                and current_state == 'LONG'
                and i > 0
                and (i - 1) < len(_pdd_macd_hit)
                and _pdd_macd_hit[i - 1]
                and entry_price > 0.0
                and trail_peak > 0.0
            ):
                _pdd_mfe = (trail_peak - entry_price) / entry_price * 100.0
                _pdd_c_prev = float(close_prices[i - 1])
                if _pdd_mfe >= _pdd_mfe_min and _pdd_c_prev <= trail_peak * (1.0 - _pdd_dd_pct / 100.0):
                    _pdd_exit_trig = True
            _e1_zombie_exit_trig = False
            if (
                _omega4_e1_on
                and current_state == 'LONG'
                and i > 0
                and entry_price > 0.0
                and entry_time is not None
                and current_time is not None
            ):
                if (current_time - entry_time).total_seconds() / 60.0 >= _omega4_e1_min_min:
                    _e1_mfe_pct = ((trail_peak / entry_price) - 1.0) * 100.0 if trail_peak > 0.0 else 0.0
                    _e1_c_prev = float(close_prices[i - 1])
                    if _e1_mfe_pct < _omega4_e1_max_mfe and ((_e1_c_prev / entry_price) - 1.0) * 100.0 <= _omega4_e1_max_pnl:
                        _e1_zombie_exit_trig = True
            _csl_btc_exit_trig = False
            if (
                _omega4_csl_on
                and not (exit_signal_triggered or _mm_exit_trig or _pdd_exit_trig or _e1_zombie_exit_trig)
                and current_state == 'LONG'
                and i > 0
                and entry_price > 0.0
                and np.isfinite(_omega4_entry_btc_r4)
                and _omega4_entry_btc_r4 > _omega4_csl_btc4h_min
            ):
                _csl_mfe_pct = ((trail_peak / entry_price) - 1.0) * 100.0 if trail_peak > 0.0 else 0.0
                _csl_c_prev = float(close_prices[i - 1])
                if _csl_mfe_pct < (_omega4_csl_max_mfe - 1e-6) and ((_csl_c_prev / entry_price) - 1.0) * 100.0 <= _omega4_csl_max_pnl:
                    _csl_btc_exit_trig = True
            should_close_position = (
                (target_state != 'NEUTRAL' and current_state != 'NEUTRAL' and current_state != target_state)
                or exit_signal_triggered
                or _mm_exit_trig
                or _pdd_exit_trig
                or _e1_zombie_exit_trig
                or _csl_btc_exit_trig
            )
            # ✅ SMART-EXIT1 — الرئيسي الرابح لا يُغلق بإشارة «الخاسر فقط»
            # (الانعكاس يحتفظ بدلالته الكاملة). الإضافية الخاسرة تُغلق في
            # الفرع elif أدناه حتى لو بقي الرئيسي مفتوحاً.
            _smart_keep_primary = bool(
                exit_only_losing
                and not (target_state != 'NEUTRAL' and current_state != 'NEUTRAL' and current_state != target_state)
                and (
                    (current_state == 'LONG' and entry_price < open_price)
                    or (current_state == 'SHORT' and entry_price > open_price)
                )
            )
            if _smart_keep_primary:
                should_close_position = False
            if should_close_position:
                execution_price = open_price
                
                initial_investment = entry_price * position_size
                if current_state == 'LONG':
                    pnl_close = (execution_price - entry_price) * position_size
                else:
                    pnl_close = (entry_price - execution_price) * position_size
                
                pnl_percentage = (pnl_close / initial_investment) * 100 if initial_investment != 0 else 0
                
                exiting_trade = True
                pnl = pnl_close
                pnl_gross = pnl_close
                exit_price = execution_price
                exit_reason = (
                    f"Exit Signal: {executed_decision.reason}"
                    if exit_signal_triggered
                    else (
                        "MACD Matrix Exit"
                        if _mm_exit_trig
                        else (
                            "PDD MACD Exit"
                            if _pdd_exit_trig
                            else (
                                (f"OMEGA4 E1 Zombie Exit ({_omega4_e1_min_h_val:g}h)")
                                if _e1_zombie_exit_trig
                                else (
                                    "CSL_BTC05_50"
                                    if _csl_btc_exit_trig
                                    else f"Signal Reversal: {target_state}"
                                )
                            )
                        )
                    )
                )
                
                # حفظ البيانات قبل المسح
                closed_trade_id = trade_id
                closed_position_type = current_state
                # ✅ الجولة 12: حفظ بيانات الصفقة قبل التصفير (لنقاط الخروج الشفافة)
                closed_entry_price = entry_price
                closed_entry_time = entry_time
                closed_sl = sl_price
                closed_tp = tp_price
                closed_size = position_size
                
                balance_before_exit = account_balance
                
                net_pnl_closed = self._close_trade_logic(trades, trade_id, execution_price, current_time, exit_reason, pnl_close, pnl_percentage, config)
                
                account_balance += net_pnl_closed
                cumulative_pnl += net_pnl_closed
                pnl = net_pnl_closed
                pnl_percentage = (net_pnl_closed / initial_investment) * 100 if initial_investment != 0 else 0
                equity_curve.append(account_balance)
                
                # ✅ SPLIT-TP1 — مصالحة عرض الإجمالي (للعرض فقط — الرصيد صحيح)
                _sp_tot_ex = _split_tp_display_totals(closed_trade_id)
                if _sp_tot_ex:
                    pnl = _sp_tot_ex[0]
                    pnl_gross = _sp_tot_ex[0]
                    pnl_percentage = _sp_tot_ex[1]
                
                # ✅ RM1-OMEGA V2: تسليح تهدئة ما بعد الخروج (12س) عند الإغلاق بـ E1 أو CSL_BTC05_50
                if (
                    _omega4_post_exit_cd_ms > 0
                    and _omega4_ts_ms is not None
                    and not (exit_signal_triggered or _mm_exit_trig or _pdd_exit_trig)
                    and (_e1_zombie_exit_trig or _csl_btc_exit_trig)
                ):
                    _pe_ci = max(0, i - 1)
                    if _pe_ci < len(_omega4_ts_ms):
                        _omega4_post_exit_cd_until_ms = max(
                            _omega4_post_exit_cd_until_ms,
                            int(_omega4_ts_ms[_pe_ci]) + _omega4_post_exit_cd_ms,
                        )
                _omega4_entry_btc_r4 = float("nan")

                # تصفير الحالة
                current_state = 'NEUTRAL'
                trade_id = None
                entry_price = 0.0
                position_size = 0.0
                sl_price = 0.0
                tp_price = 0.0
                trail_peak = 0.0  # ✅ R55
                split_tp_pending = []  # ✅ SPLIT-TP1 — الصفقة انتهت
                split_tp_original_size = 0.0
                dca_pending = []  # ✅ R9-DCA — الدورة انتهت
                dca_base_entry_price = 0.0
                dca_base_notional_usd = 0.0

                # ✅ R55 — إشارة خروج/انعكاس تغلق كل المراكز الإضافية أيضاً
                # (كل التعرض لاتجاه الاستراتيجية يُقفل عند خروجها)
                _x_reason_root = f"{exit_reason} (additional position)"
                for _xp in list(extra_positions):
                    # ✅ SMART-EXIT1 — الإضافية الرابحة تركب عند «الخاسر فقط»
                    if exit_only_losing and (
                        (_xp['direction'] == 'LONG' and _xp['entry_price'] < execution_price)
                        or (_xp['direction'] == 'SHORT' and _xp['entry_price'] > execution_price)
                    ):
                        continue
                    _x_size = _xp['position_size']
                    if _xp['direction'] == 'LONG':
                        _x_pnl = (execution_price - _xp['entry_price']) * _x_size
                    else:
                        _x_pnl = (_xp['entry_price'] - execution_price) * _x_size
                    _x_inv = _xp['entry_price'] * _x_size
                    _x_pct = (_x_pnl / _x_inv) * 100 if _x_inv else 0
                    _net_x = self._close_trade_logic(
                        trades, _xp['trade_id'], execution_price, current_time,
                        _x_reason_root, _x_pnl, _x_pct, config,
                    )
                    account_balance += _net_x
                    cumulative_pnl += _net_x
                    equity_curve.append(account_balance)
                    # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                    _sx_tot_x = _split_tp_display_totals(_xp['trade_id'])
                    if _sx_tot_x:
                        _net_x, _x_pct = _sx_tot_x[0], _sx_tot_x[1]
                    extra_exits_bar.append({
                        "timestamp": current_time,
                        "type": "exit",
                        "trade_id": _xp['trade_id'],
                        "price": float(execution_price),
                        "exit_price": float(execution_price),
                        "exit_reason": _x_reason_root,
                        "pnl": float(_net_x),
                        "pnl_percentage": float(_x_pct),
                        "entry_price": float(_xp['entry_price']),
                        "position_size": float(_x_size),
                        "position_type": _xp['direction'].lower(),
                        "stop_loss": float(_xp['sl_price']) if _xp['sl_price'] else None,
                        "take_profit": float(_xp['tp_price']) if _xp['tp_price'] else None,
                        "commission": 0.0,
                        "fill_entry": fill_model_str,
                        "fill_exit": fill_model_str,
                        "direction": _xp['direction'].lower(),
                        "symbol": symbol,
                        "position_kind": _xp.get('position_kind', 'additional'),
                    })
                    extra_positions.remove(_xp)

            # فتح مركز جديد (✅ R58: لا دخول برصيد ≤ 0 — الحساب المفلس لا يتداول)
            # ✅ SMART-EXIT1 — الرئيسي الرابح فبقي مفتوحاً (should_close=False):
            # المراكز الإضافية الخاسرة تُغلق مع ذلك بمنطوق القاعدة ذاتها عند
            # سعر تنفيذ الشمعة نفسه (نمط المحاكاة المعتمدة بت-بت).
            elif _smart_keep_primary and extra_positions:
                _sx_exec = open_price
                _x_reason_root = (
                    f"Exit Signal: {executed_decision.reason} "
                    f"(additional position · losers-only)"
                    if executed_decision else "Exit Signal (additional position · losers-only)"
                )
                for _xp in list(extra_positions):
                    if (
                        (_xp['direction'] == 'LONG' and _xp['entry_price'] < _sx_exec)
                        or (_xp['direction'] == 'SHORT' and _xp['entry_price'] > _sx_exec)
                    ):
                        continue
                    _x_size = _xp['position_size']
                    if _xp['direction'] == 'LONG':
                        _x_pnl = (_sx_exec - _xp['entry_price']) * _x_size
                    else:
                        _x_pnl = (_xp['entry_price'] - _sx_exec) * _x_size
                    _x_inv = _xp['entry_price'] * _x_size
                    _x_pct = (_x_pnl / _x_inv) * 100 if _x_inv else 0
                    _net_x = self._close_trade_logic(
                        trades, _xp['trade_id'], _sx_exec, current_time,
                        _x_reason_root, _x_pnl, _x_pct, config,
                    )
                    account_balance += _net_x
                    cumulative_pnl += _net_x
                    equity_curve.append(account_balance)
                    # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                    _sx_tot_k = _split_tp_display_totals(_xp['trade_id'])
                    if _sx_tot_k:
                        _net_x, _x_pct = _sx_tot_k[0], _sx_tot_k[1]
                    extra_exits_bar.append({
                        "timestamp": current_time,
                        "type": "exit",
                        "trade_id": _xp['trade_id'],
                        "price": float(_sx_exec),
                        "exit_price": float(_sx_exec),
                        "exit_reason": _x_reason_root,
                        "pnl": float(_net_x),
                        "pnl_percentage": float(_x_pct),
                        "entry_price": float(_xp['entry_price']),
                        "position_size": float(_x_size),
                        "position_type": _xp['direction'].lower(),
                        "stop_loss": None,
                        "take_profit": None,
                        "commission": 0.0,
                        "fill_entry": fill_model_str,
                        "fill_exit": fill_model_str,
                        "direction": _xp['direction'].lower(),
                        "symbol": symbol,
                        "position_kind": _xp.get('position_kind', 'additional'),
                    })
                    extra_positions.remove(_xp)

            # ==============================================================
            # ✅ SPLIT-ZZ1 — الخروج المقسم بانعكاس هيكل الزقزاق (نقطة التنفيذ):
            # حدث انعكاس (LL+LH) أُكّد على إغلاق الشمعة السابقة (علم عند
            # i-1) ⇒ عند open هذه الشمعة تُباع حصة القاعدة من الكمية
            # الأصلية — نفس دلالات exit_rules القائمة (قرار إغلاق، تنفيذ
            # Next-Open). الموقع: بعد معالجة خروج/انعكاس pending_decision —
            # أي الخروج الكامل له أولوية على التقسيم (لو ستحصل الصفقة على
            # خروج كامل بنفس الشمعة فلا معنى للبيع الجزئي عنده) وقبل فتح
            # المراكز الجديدة (مركز لم يفتح بعد لا يُقسم على أحداث قبله).
            # كل قاعدة مستقلة؛ الاستنفاد الكامل = ختام المركز عنده.
            # ==============================================================
            if structure_split_active and i > 0 and (
                    current_state != 'NEUTRAL' or extra_positions):
                _zz_prev = i - 1
                _zz_hit_rules = [
                    (_ri, _rl) for _ri, _rl in enumerate(structure_split_rules)
                    if (structure_split_events[_ri][_zz_prev] or 0.0) > 0.5
                ]
                if _zz_hit_rules:
                    # ---- (1) المركز الأساسي (إن نجا من خروج هذه الشمعة) ----
                    if current_state != 'NEUTRAL' and trade_id and position_size > 0.0:
                        for _ri, _rl in _zz_hit_rules:
                            _nsz_z, _pt_z, _full_z = _fire_structure_split_exit(
                                trade_id, current_state, entry_price,
                                position_size,
                                (split_tp_original_size or position_size),
                                _rl, _ri, open_price, current_time)
                            if _pt_z:
                                split_exits_bar.append(_pt_z)
                                position_size = _nsz_z
                            if _full_z:
                                # استنفاد كامل بالانعكاس المقسم = الختام نفسه
                                _zz_inv = entry_price * max(position_size, 0.0)
                                _zz_pnl = ((open_price - entry_price) * position_size
                                           if current_state == 'LONG'
                                           else (entry_price - open_price) * position_size)
                                _zz_pct = ((_zz_pnl / _zz_inv) * 100.0
                                           if _zz_inv else 0.0)
                                exiting_trade = True
                                pnl = _zz_pnl
                                pnl_gross = _zz_pnl
                                exit_price = open_price
                                exit_reason = "Structure Split Exit (Full)"
                                balance_before_exit = account_balance
                                closed_trade_id = trade_id
                                closed_position_type = current_state
                                closed_entry_price = entry_price
                                closed_entry_time = entry_time
                                closed_sl = sl_price
                                closed_tp = tp_price
                                closed_size = max(position_size, 0.0)
                                _zz_net = self._close_trade_logic(
                                    trades, trade_id, open_price, current_time,
                                    exit_reason, _zz_pnl, _zz_pct, config)
                                account_balance += _zz_net
                                cumulative_pnl += _zz_net
                                pnl = _zz_net
                                equity_curve.append(account_balance)
                                # ✅ مصالحة عرض الإجمالي (جني مقسم + ختامي)
                                _sz_tot = _split_tp_display_totals(closed_trade_id)
                                if _sz_tot:
                                    pnl = _sz_tot[0]
                                    pnl_gross = _sz_tot[0]
                                    pnl_percentage = _sz_tot[1]
                                current_state = 'NEUTRAL'
                                trade_id = None
                                entry_price = 0.0
                                position_size = 0.0
                                sl_price = 0.0
                                tp_price = 0.0
                                trail_peak = 0.0
                                split_tp_pending = []
                                split_tp_original_size = 0.0
                                dca_pending = []  # ✅ R9-DCA — الدورة انتهت
                                dca_base_entry_price = 0.0
                                dca_base_notional_usd = 0.0
                                pending_decision = None
                                break  # المركز انتهى — لا قواعد بعده
                    # ---- (2) المراكز الإضافية الناجية (كل مركز على حدة) ----
                    if extra_positions:
                        for _xp in list(extra_positions):
                            if not (_xp['trade_id'] and _xp['position_size'] > 0.0):
                                continue
                            for _ri, _rl in _zz_hit_rules:
                                _nsz_zx, _pt_zx, _full_zx = _fire_structure_split_exit(
                                    _xp['trade_id'], _xp['direction'],
                                    _xp['entry_price'], _xp['position_size'],
                                    _xp.get('splits_original_size',
                                            _xp['position_size']),
                                    _rl, _ri, open_price, current_time)
                                if _pt_zx:
                                    split_exits_bar.append(_pt_zx)
                                    _xp['position_size'] = _nsz_zx
                                if _full_zx:
                                    _zx_size = max(_xp['position_size'], 0.0)
                                    if _xp['direction'] == 'LONG':
                                        _zx_pnl = (open_price - _xp['entry_price']) * _zx_size
                                    else:
                                        _zx_pnl = (_xp['entry_price'] - open_price) * _zx_size
                                    _zx_inv = _xp['entry_price'] * _zx_size
                                    _zx_pct = ((_zx_pnl / _zx_inv) * 100.0
                                               if _zx_inv else 0.0)
                                    _zx_reason = ("Structure Split Exit (Full) "
                                                  "(additional position)")
                                    _zx_net = self._close_trade_logic(
                                        trades, _xp['trade_id'], open_price,
                                        current_time, _zx_reason, _zx_pnl,
                                        _zx_pct, config)
                                    account_balance += _zx_net
                                    cumulative_pnl += _zx_net
                                    equity_curve.append(account_balance)
                                    _sx_tot_z = _split_tp_display_totals(
                                        _xp['trade_id'])
                                    if _sx_tot_z:
                                        _zx_net, _zx_pct = (_sx_tot_z[0],
                                                            _sx_tot_z[1])
                                    extra_exits_bar.append({
                                        "timestamp": current_time,
                                        "type": "exit",
                                        "trade_id": _xp['trade_id'],
                                        "price": float(open_price),
                                        "exit_price": float(open_price),
                                        "exit_reason": _zx_reason,
                                        "pnl": float(_zx_net),
                                        "pnl_percentage": float(_zx_pct),
                                        "entry_price": float(_xp['entry_price']),
                                        "position_size": float(_zx_size),
                                        "position_type": _xp['direction'].lower(),
                                        "stop_loss": None,
                                        "take_profit": None,
                                        "commission": 0.0,
                                        "fill_entry": fill_model_str,
                                        "fill_exit": fill_model_str,
                                        "direction": _xp['direction'].lower(),
                                        "symbol": symbol,
                                        "position_kind": _xp.get('position_kind', 'additional'),
                                    })
                                    extra_positions.remove(_xp)
                                    break

            # ==============================================================
            # ✅ B9-T100-GATE1 — نقطة البوابة الحرفية عند التنفيذ (طلب
            # صاحب القرار: «الدخول تم والسعر ما زال تحت خط ترند 100 — يجب
            # إصلاح المشكلة حرفياً»). قبل فتح المركز: سعر التنفيذ (open
            # شمعة الدخول — سعر نقطة الدخول على الشارت) يجب أن يكون فوق
            # قيمة خط الترند-100 عند الشمعة نفسها. الرفض: لا يُفتح المركز
            # وتُسجَّل نقطة skipped_entry شفافيةً (يرسمها الفرونت بوضع
            # «مرفوض بالبوابة») — الإشارة نفسها لا تُعاد محاولتها (قرار
            # شمعة واحدة — نفس دلالات next_open بت-بت).
            # ==============================================================
            if (_exec_gates_active and target_state != 'NEUTRAL'
                    and current_state == 'NEUTRAL' and account_balance > 0):
                _gate_block = _entry_gate_check(target_state, float(open_price), i)
                _gate_stats_ref["checked"] = int(_gate_stats_ref.get("checked") or 0) + 1
                if _gate_block is not None:
                    _gate_stats_ref["blocked"] = int(_gate_stats_ref.get("blocked") or 0) + 1
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": str(target_state).lower(),
                        "would_be_price": float(open_price),
                        "position_type": str(target_state).lower(),
                        "decision_reason": (
                            executed_decision.reason if executed_decision else None
                        ),
                        "fill_entry": fill_model_str,
                        **_gate_block,
                    })
                    logger.info(
                        "B9-T100-GATE1: رفض دخول %s @ %s (سعر %.8g %s خط %.8g) — %s",
                        symbol, current_time, float(open_price),
                        "تحت" if _gate_block.get("line_value") is not None else "بلا",
                        (_gate_block.get("line_value")
                         if _gate_block.get("line_value") is not None else float("nan")),
                        _gate_block.get("reason"),
                    )
                    target_state = 'NEUTRAL'   # ← الدخول مرفوض: لا فتح مركز
            # ✅ TRAIL-RECLAIM1 — فحص بوابة استرداد شمعة التريلينق (مسار next_open)
            if _tr_reclaim_on and _tr_gate_locked and target_state != 'NEUTRAL':
                _tr_gate_stats["blocked_entries"] += 1
                _skipped_store.append({
                    "timestamp": current_time,
                    "type": "skipped_entry",
                    "symbol": symbol,
                    "direction": str(target_state).lower(),
                    "would_be_price": float(open_price),
                    "position_type": str(target_state).lower(),
                    "decision_reason": (
                        executed_decision.reason if executed_decision else None
                    ),
                    "fill_entry": fill_model_str,
                    "gate_name": "trailing_reclaim_gate",
                    "line_value": _tr_gate_ref_price,
                    "reason": (
                        f"TRAIL-RECLAIM1: بوابة الدخول مغلقة بعد ضرب التريلينق — "
                        f"بانتظار إغلاق {_tr_reclaim_bars} شموع متتالية فوق {_tr_gate_ref_price:.8g}"
                        if _tr_gate_ref_price is not None else "TRAIL-RECLAIM1: locked"
                    ),
                })
                target_state = 'NEUTRAL'
            # ✅ PUMP-GUARD1 — منع الشراء إذا كانت شمعة الإشارة أو الـ 24س الأخيرة فيها شمعة بمب ≥ N%
            if _pump_guard_on and target_state == 'LONG':
                _pg_sig_idx = max(0, i - 1)
                _pg_val = _pump_blocked[_pg_sig_idx] if _pg_sig_idx < len(_pump_blocked) else 0.0
                if _pg_val > 0.0:
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "fill_entry": fill_model_str,
                        "gate_name": "pump_guard",
                        "line_value": _pump_max_jump_pct,
                        "reason": (
                            f"PUMP-GUARD1: محظور {_pump_cooldown_hours:g}س — "
                            f"شمعة صاعدة +{_pg_val:.2f}% >= {_pump_max_jump_pct:g}%"
                        ),
                    })
                    target_state = 'NEUTRAL'
            # ✅ V4.3 BEARISH-FVG-GATE1 — منع الدخول تحت/داخل Bearish FVG غير مُغلقة (1D + 1h)
            if _fvg_gate_enabled and _fvg_blocked_mask is not None and target_state == 'LONG':
                _fvg_sig_idx = max(0, i - 1)
                if _fvg_sig_idx < len(_fvg_blocked_mask) and bool(_fvg_blocked_mask[_fvg_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "bearish_fvg_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ V4.4 DAILY-SS-BB-GATE1 — منع الدخول بعد شمعة الشهاب الساقط اليومية فوق البولنجر العلوي (1d · L2)
            if _daily_ss_gate_enabled and _daily_ss_blocked_mask is not None and target_state == 'LONG':
                _ss_sig_idx = max(0, i - 1)
                if _ss_sig_idx < len(_daily_ss_blocked_mask) and bool(_daily_ss_blocked_mask[_ss_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "daily_shooting_star_bb_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ V4.6 VOL-CLIMAX-GATE1 — منع الدخول بعد ذروة الحجم الانفجاري (1h L3 + 1d UW L1)
            if _vol_climax_gate_enabled and _vol_climax_blocked_mask is not None and target_state == 'LONG':
                _vc_sig_idx = max(0, i - 1)
                if _vc_sig_idx < len(_vol_climax_blocked_mask) and bool(_vol_climax_blocked_mask[_vc_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "volume_climax_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ V4.6 BTC-SHOCK-GATE1 — تجميد الشراء عند صدمة هبوط البيتكوين (BTC 12h <= -2.5% · CD 8h)
            if _btc_shock_gate_enabled and _btc_shock_blocked_mask is not None and target_state == 'LONG':
                _btc_sig_idx = max(0, i - 1)
                if _btc_sig_idx < len(_btc_shock_blocked_mask) and bool(_btc_shock_blocked_mask[_btc_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "btc_shock_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ RSI-3D-1W-GATE1 — اشتراط RSI(14) 3D > 50 وفوق RSI(14) 1W لحظياً
            if _rsi_3d_1w_gate_on and _rsi_3d_1w_blocked_mask is not None and target_state == 'LONG':
                _r3_sig_idx = max(0, i - 1)
                if _r3_sig_idx < len(_rsi_3d_1w_blocked_mask) and bool(_rsi_3d_1w_blocked_mask[_r3_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "rsi_3d_1w_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ MIN-QV24H-GATE1 — حجب الشراء في الأيام الجافة إذا كان حجم 24 ساعة < min_quote_vol_24h_usd
            if _min_qv24h_usd > 0.0 and _min_qv24h_blocked_mask is not None and target_state == 'LONG':
                _qv_sig_idx = max(0, i - 1)
                if _qv_sig_idx < len(_min_qv24h_blocked_mask) and bool(_min_qv24h_blocked_mask[_qv_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "min_quote_vol_24h_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ ORDERBOOK-DEPTH-2PCT-GATE1 — حجب الشراء إذا كان عمق ±2% التقديري < min_orderbook_depth_2pct_usd (دخول فقط)
            if _min_depth2_usd > 0.0 and _min_depth2_blocked_mask is not None and target_state == 'LONG':
                _d2_sig_idx = max(0, i - 1)
                if _d2_sig_idx < len(_min_depth2_blocked_mask) and bool(_min_depth2_blocked_mask[_d2_sig_idx]):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": "long",
                        "would_be_price": float(open_price),
                        "position_type": "long",
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "reason": "orderbook_depth_2pct_gate_blocked",
                    })
                    target_state = 'NEUTRAL'
            # ✅ MACD-MATRIX-RULES1 — بوابة شروط الدخول المرنة على الـ 26 ماكد (AND)
            if _mm_entry_on and _mm_entry_ok is not None and target_state != 'NEUTRAL':
                _mm_sig_idx = max(0, i - 1)
                if _mm_sig_idx < len(_mm_entry_ok) and not _mm_entry_ok[_mm_sig_idx]:
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": str(target_state).lower(),
                        "would_be_price": float(open_price),
                        "position_type": str(target_state).lower(),
                        "decision_reason": (executed_decision.reason if executed_decision else None),
                        "fill_entry": fill_model_str,
                        "gate_name": "macd_matrix_entry",
                        "line_value": None,
                        "reason": f"MACD-MATRIX-RULES1: شروط الماكد ({_mm_entry_mode}) غير مكتملة",
                    })
                    target_state = 'NEUTRAL'
            # ✅ TITAN-OMEGA_4 — بوابة الحماية الزمنية والسيولة + قفل التباطؤ BAR_B + التبريد الثابت SIG_CD 12h
            if _omega4_guards_on and _omega4_bundle is not None and target_state == 'LONG' and current_state == 'NEUTRAL':
                _o4_sig_idx = max(0, i - 1)
                if _o4_sig_idx < len(_omega4_ts_ms):
                    _o4_now_ms = int(_omega4_ts_ms[_o4_sig_idx])
                    _o4_block_code = None
                    _o4_fast_sl_hit = False
                    if _o4_fast_sl_cd_on and _o4_fast_sl_cd_ms > 0 and trades:
                        _o4_entry_ms = int(_omega4_ts_ms[min(len(_omega4_ts_ms) - 1, _o4_sig_idx + 1)])
                        for _ftr in reversed(trades):
                            if _ftr.exit_time is None:
                                continue
                            _frsn = str(getattr(_ftr, "exit_reason", "") or "")
                            _fgp = float(_ftr.pnl_percentage if _ftr.pnl_percentage is not None else 0.0)
                            if ("Stop Loss" in _frsn) or ("TP Step SL" in _frsn and _fgp < -0.5) or (_fgp <= -3.95):
                                _fxt_ms = int(pd.Timestamp(_ftr.exit_time).value // 10**6)
                                _fet_ms = int(pd.Timestamp(_ftr.entry_time).value // 10**6)
                                _fdur_m = (_fxt_ms - _fet_ms) / 60_000.0
                                if _fdur_m <= _o4_fast_sl_max_m + 1e-9 and (_o4_entry_ms - _fxt_ms) < _o4_fast_sl_cd_ms:
                                    _o4_fast_sl_hit = True
                                break
                    if bool(_omega4_bundle["raw_nonbtc_cd"][_o4_sig_idx]) or _o4_fast_sl_hit:
                        if _omega4_sig_cd_on and _o4_now_ms > _omega4_cd_until_ms:
                            _omega4_cd_until_ms = _o4_now_ms + _omega4_cd_ms
                        _o4_block_code = (
                            (_omega4_bundle["reason_code"][_o4_sig_idx] or "RAW_NONBTC")
                            if bool(_omega4_bundle["raw_nonbtc_cd"][_o4_sig_idx])
                            else "SCALP_FAST_SL_60M_CD4H"
                        )
                    elif bool(_omega4_bundle["bar_blocked"][_o4_sig_idx]):
                        _o4_block_code = _omega4_bundle["reason_code"][_o4_sig_idx] or "BAR_BLOCKED"
                    elif _omega4_post_exit_cd_ms > 0 and _o4_now_ms <= _omega4_post_exit_cd_until_ms:
                        _o4_block_code = "POST_EXIT_CD12H"
                    elif _omega4_sig_cd_on and _o4_now_ms <= _omega4_cd_until_ms:
                        _o4_block_code = "SIG_CD_12H"
                    if _o4_block_code is not None:
                        _skipped_store.append({
                            "timestamp": current_time,
                            "type": "skipped_entry",
                            "symbol": symbol,
                            "direction": "long",
                            "would_be_price": float(open_price),
                            "position_type": "long",
                            "decision_reason": (executed_decision.reason if executed_decision else None),
                            "fill_entry": fill_model_str,
                            "gate_name": "omega4_sig_cd_12h" if _o4_block_code == "SIG_CD_12H" else "omega4_guards",
                            "line_value": None,
                            "reason": f"OMEGA4:{_o4_block_code}",
                        })
                        target_state = 'NEUTRAL'
            if target_state != 'NEUTRAL' and current_state == 'NEUTRAL' and account_balance > 0:
                entry_price = open_price
                entry_time = current_time
                _entry_ab_fill_used = False
                # ✅ EXEC-1M — دخول الأوتو-باي بإغلاق الشمعة الخضراء المُؤكِدة:
                # طلب الجولة «تجاوز خط الكسر الخاص بالتريلينق يتم دخوله الشراء
                # باغلاق شمعتين خضراء دقيقه 1m فوق الخط» — سعر/وقت الدخول =
                # إغلاق الشمعة الخضراء الثانية (من الماركر الذي وضعه كتلة
                # الاسترداد في الشمعة السابقة) بدل open الشمعة الحالية.
                if (_tr_ab_fill is not None and executed_decision is not None
                        and isinstance(getattr(executed_decision, "metadata", None), dict)
                        and executed_decision.metadata.get("trigger") == "trailing_reclaim_auto_buy"):
                    try:
                        entry_price = float(_tr_ab_fill.get("price"))
                        entry_time = _tr_ab_fill.get("time") or current_time
                        _entry_ab_fill_used = True
                    except Exception:  # noqa: BLE001 — دفاعي
                        entry_price = open_price
                        entry_time = current_time
                    _tr_ab_fill = None
                # ✅ ZONE-EXIT-ARM1 — بدء الأطراف التراكمية من سعر تنفيذ الدخول
                # (قمة/قاع شمعة الدخول نفسها تُحتسب بعد الدخول عند open — مشروعة)
                arm_high_since_entry = entry_price
                arm_low_since_entry = entry_price
                
                # ✅ R58 — دلالة موحّدة: percentage=1 ⇒ 1% فعلاً (كانت تُفهم 100%)
                # ✅ R70FIX12 — الوضع الثابت: المبلغ بالدولار حرفياً (خامل ⇒ الرصيد×الكسر بت-بت)
                risk_amount, _f12_clamped = _entry_notional_f12(account_balance)
                position_size = risk_amount / entry_price 
                
                if sl_active and sl_frac is not None:
                    sl_offset = entry_price * sl_frac
                    if target_state == 'LONG':
                        sl_price = entry_price - sl_offset
                    else:
                        sl_price = entry_price + sl_offset
                
                if tp_active and tp_frac is not None:
                    tp_offset = entry_price * tp_frac
                    if target_state == 'LONG':
                        tp_price = entry_price + tp_offset
                    else:
                        tp_price = entry_price - tp_offset

                # ✅ R55 — قمة التريلينق تبدأ من سعر تنفيذ الدخول
                trail_peak = entry_price
                # ✅ RM1-OMEGA V2: حفظ عائد BTC 4h عند شمعة إشارة الدخول (i-1) لـ CSL_BTC05_50
                _omega4_entry_btc_r4 = float("nan")
                if _omega4_csl_on and _omega4_bundle is not None:
                    _en_b4_arr = _omega4_bundle.get("btc_ret_4h_r2")
                    if _en_b4_arr is None:
                        _en_b4_arr = _omega4_bundle.get("btc_ret_4h")
                    _en_b4_idx = max(0, i - 1)
                    if _en_b4_arr is not None and _en_b4_idx < len(_en_b4_arr):
                        _omega4_entry_btc_r4 = float(_en_b4_arr[_en_b4_idx])

                current_state = target_state
                trade_id = str(uuid.uuid4())
                entering_trade = True
                
                risk_reward_ratio = 0.0
                if sl_price > 0 and tp_price > 0:
                    if target_state == 'LONG':
                        risk = entry_price - sl_price
                        reward = tp_price - entry_price
                    else:
                        risk = sl_price - entry_price
                        reward = entry_price - tp_price
                    risk_reward_ratio = reward / risk if risk != 0 else 0
                
                # ✅ الجولة 13 — إبادة العمولة: لا يوجد أي حساب عمولة/انزلاق في المحرك
                # (الكود المحذوف لا يعود) — commission/slippage حقلا استجابة ثابتان 0.0 للتوافق القرائي.
                trade = Trade(
                    id=trade_id,
                    symbol=symbol,
                    entry_time=entry_time,
                    exit_time=None,
                    entry_price=entry_price,
                    exit_price=None,
                    position_type='long' if target_state == 'LONG' else 'short',
                    position_size=position_size,
                    pnl=None,
                    pnl_percentage=None,
                    commission=0.0,
                    slippage=0.0,
                    stop_loss=sl_price if sl_active else None,
                    take_profit=tp_price if tp_active else None,
                    exit_reason=None,
                    # ✅ الجولة 12: الشفافية — نموذج التنفيذ الفعلي + الاتجاه
                    direction='long' if target_state == 'LONG' else 'short',
                    fill_entry=fill_model_str,
                    fill_exit=fill_model_str,
                    metadata={
                        'strategy': config.strategy_config.get('name', 'Unknown'),
                        'decision_reason': executed_decision.reason if executed_decision else None,
                        'confidence': executed_decision.confidence if executed_decision else None,
                        'risk_reward_ratio': risk_reward_ratio,
                        # ✅ EXEC-1M — شفافية أساس التعبئة (دخول الأوتو-باي
                        # بإغلاق الشمعة الخضراء المُؤكِدة)
                        **({'exec1m_fill': 'close_of_confirming_candle'}
                           if _entry_ab_fill_used else {}),
                        # ✅ R70FIX12 — يظهر فقط عند تقييد الدخول الثابت بالرصيد
                        **({'fixed_usd_clamped': True} if _f12_clamped else {}),
                    }
                )
                trades.append(trade)

                # ✅ SPLIT-TP1 — تهيئة مستويات الجني المقسم للمركز الجديد
                # (نسخة مستقلة لكل صفقة — كل مستوى يُجنى مرة واحدة)
                split_tp_pending = [dict(_l) for _l in split_tp_levels]
                split_tp_original_size = float(position_size)

                # ✅ R9-DCA — تهيئة تعزيزات الشراء لدورة المركز الجديد:
                # مرجع الزناد = سعر الدخول الأول، والقيمة الاسمية للتعزيز
                # = قيمة الشراء الأول كاملة (1:1:1 — عقد ج41). الزناد يقاس من
                # الدخول الأول حرفياً حتى لو جُزّئت الكمية بالجني لاحقاً.
                dca_pending = ([
                    {"drop": float(d),
                     "price": (entry_price * (1.0 - float(d) / 100.0)
                                if target_state == 'LONG'
                                else entry_price * (1.0 + float(d) / 100.0))}
                    for d in dca_drops] if dca_active else [])
                dca_base_entry_price = float(entry_price)
                dca_base_notional_usd = float(entry_price) * float(position_size)

                # ✅ R55 — تتبع أقصى تزامن (المركز الأساسي)
                _open_now = 1 + len(extra_positions)
                if _open_now > max_open_observed:
                    max_open_observed = _open_now

            # ✅ R55 — مركز إضافي مستقل (max_positions من الجذر): إشارة جديدة
            # بنفس الاتجاه والمراكز المفتوحة < N ⇒ مركز مستقل بإدارة مخاطر
            # كاملة (SL/TP/تريلينق خاصة به). بلغ N ⇒ التجاهل (لا فتح).
            # الشرط `not entering_trade` يضمن أن إشارة واحدة لا تفتح مركزين
            # في نفس الشمعة — الأساس يُفتح أولاً والإضافي في إشارة لاحقة.
            _pyr_profit_ok = (
                not bool(getattr(config, "pyramid_only_in_profit", False))
                or (entry_price is None or entry_price <= 0)
                or (open_price > entry_price if target_state == 'LONG' else open_price < entry_price)
            )
            _pyr_dist_ok, _pyr_dist_val = _check_pyr_max_dist(open_price, entry_price)
            if (
                max_concurrent > 1
                and not entering_trade
                and target_state != 'NEUTRAL'
                and current_state == target_state
                and (1 + len(extra_positions)) < max_concurrent
                and account_balance > 0
                and _pyr_profit_ok
                and not _pyr_dist_ok
            ):
                _skipped_store.append({
                    "timestamp": current_time,
                    "type": "skipped_entry",
                    "symbol": symbol,
                    "direction": str(target_state).lower(),
                    "would_be_price": float(open_price),
                    "first_entry_price": float(entry_price) if entry_price is not None else None,
                    "distance_pct": round(float(_pyr_dist_val), 4) if _pyr_dist_val is not None else None,
                    "max_distance_pct": float(_pyr_max_dist_pct) if _pyr_max_dist_pct is not None else None,
                    "position_type": str(target_state).lower(),
                    "decision_reason": executed_decision.reason if executed_decision else None,
                    "fill_entry": fill_model_str,
                    "gate_name": "pyramid_max_distance_from_first_pct",
                    "reason": (
                        f"PYR-MAX-DIST1: رفض الدخول الإضافي — ابتعاد السعر {_pyr_dist_val:.2f}% "
                        f"عن الدخول الأول ({entry_price:.8g}) يتجاوز الحد {_pyr_max_dist_pct:.2f}% (صعوداً/هبوطاً)"
                    ),
                })
            if (
                max_concurrent > 1
                and not entering_trade
                and target_state != 'NEUTRAL'
                and current_state == target_state
                and (1 + len(extra_positions)) < max_concurrent
                and account_balance > 0  # ✅ R58 — لا مراكز إضافية بحساب مفلس
                and _pyr_profit_ok  # ✅ UNIV-PYR1 — تعزيز ذكي في الربح فقط عند التفعيل
                and _pyr_dist_ok  # ✅ PYR-MAX-DIST1 — حد المسافة السعرية عن الدخول الأول (صعوداً/هبوطاً)
            ):
                _x_entry = open_price
                _x_time = current_time
                # ✅ R58 — دلالة موحّدة · ✅ R70FIX12 — الثابت إن كان مفعّلاً
                _x_risk, _x_f12_clamped = _entry_notional_f12(account_balance)
                _x_size = _x_risk / _x_entry if _x_entry else 0.0
                _x_sl = 0.0
                _x_tp = 0.0
                if sl_active and sl_frac is not None:
                    _x_off = _x_entry * sl_frac
                    _x_sl = _x_entry - _x_off if target_state == 'LONG' else _x_entry + _x_off
                if tp_active and tp_frac is not None:
                    _x_off = _x_entry * tp_frac
                    _x_tp = _x_entry + _x_off if target_state == 'LONG' else _x_entry - _x_off
                _x_id = str(uuid.uuid4())
                _x_trade = Trade(
                    id=_x_id,
                    symbol=symbol,
                    entry_time=_x_time,
                    exit_time=None,
                    entry_price=_x_entry,
                    exit_price=None,
                    position_type='long' if target_state == 'LONG' else 'short',
                    position_size=_x_size,
                    pnl=None,
                    pnl_percentage=None,
                    commission=0.0,
                    slippage=0.0,
                    stop_loss=_x_sl if sl_active else None,
                    take_profit=_x_tp if tp_active else None,
                    exit_reason=None,
                    direction='long' if target_state == 'LONG' else 'short',
                    fill_entry=fill_model_str,
                    fill_exit=fill_model_str,
                    metadata={
                        'strategy': config.strategy_config.get('name', 'Unknown') if config.strategy_config else 'Unknown',
                        'decision_reason': executed_decision.reason if executed_decision else None,
                        'confidence': executed_decision.confidence if executed_decision else None,
                        'position_kind': 'additional',
                        'risk_reward_ratio': 0.0,
                        # ✅ R70FIX12 — يظهر فقط عند تقييد الدخول الثابت بالرصيد
                        **({'fixed_usd_clamped': True} if _x_f12_clamped else {}),
                    },
                )
                trades.append(_x_trade)
                # ✅ SPLIT-TP1 — تهيئة مستويات الجني المقسم (مركز إضافي)
                extra_positions.append({
                    'trade_id': _x_id,
                    'trade': _x_trade,
                    'direction': target_state,
                    'entry_price': _x_entry,
                    'entry_time': _x_time,
                    'position_size': _x_size,
                    'sl_price': _x_sl,
                    'tp_price': _x_tp,
                    'trail_peak': _x_entry,  # قمة التريلينق تبدأ من سعر الدخول
                    'splits_pending': [dict(_l) for _l in split_tp_levels],
                    'splits_original_size': float(_x_size),
                })
                _open_now = (1 if current_state != 'NEUTRAL' else 0) + len(extra_positions)
                if _open_now > max_open_observed:
                    max_open_observed = _open_now
                extra_entries_bar.append({
                    "timestamp": current_time,
                    "type": "entry",
                    "trade_id": _x_id,
                    "price": float(_x_entry),
                    "position_type": target_state.lower(),
                    "position_size": float(_x_size),
                    "entry_price": float(_x_entry),
                    "stop_loss": float(_x_sl) if (sl_active and _x_sl) else None,
                    "take_profit": float(_x_tp) if (tp_active and _x_tp) else None,
                    "decision_reason": executed_decision.reason if executed_decision else None,
                    "confidence": executed_decision.confidence if executed_decision else None,
                    "account_balance_before": account_balance,
                    "commission": 0.0,
                    "fill_entry": fill_model_str,
                    "direction": target_state.lower(),
                    "symbol": symbol,
                    "position_kind": "additional",
                })

            # ✅ EXEC-1M — الماركر يستهلك مرة واحدة فقط (كتلة الدخول أعلاه)؛
            # أي ماركر لم يستهلكه دخول هذه الشمعة يُبطل هنا (منع أي تعبئة
            # شاردة في شموع لاحقة).
            _tr_ab_fill = None

            # ==========================================================
            # المرحلة 2: إدارة المخاطر (SL/TP) - داخل الشمعة
            # ==========================================================
            
            if current_state != 'NEUTRAL':
                stop_hit = False
                take_profit_hit = False
                trail_hit = False  # ✅ R55 — خروج التريلينق من الجذر
                
                # ✅ TP3-SLTRAIL1 — أولوية المخاطر داخل الشمعة (بت-بت عند
                # غياب أحد الحقلين — الاختلاف فقط عند إرسال الستوب والتريلينق
                # معًا وهو جوهر الجولة):
                #   (1) الستوب الحامي — لمسة داخل الشمعة (low<=sl أو high>=sl)
                #       تُغلق كامل الكمية عند سعر الستوب: الحماية الصلبة أولًا
                #       سببيًا (اللمسة تحدث داخل الشمعة قبل إغلاقها).
                #   (2) التريلينق (R55) — إغلاق الشمعة يهبط نسبة التريلينق من
                #       أعلى قمة (القمة تبدأ من الدخول، لا تنخفض أبداً) يغلق
                #       المركز كاملاً عند سعر ذلك الإغلاق.
                #   (3) الجني المقسم (SPLIT-TP1) — المستويات الملموسة تُجنى
                #       جزئياً، ثم التيبي الكامل إن كان مفعلاً.
                # ستوب فقط ⇒ (1)ثم(3): ترتيب اليوم نفسه بت-بت.
                # تريلينق فقط ⇒ (2)ثم(3): ترتيب اليوم نفسه بت-بت.
                _main_tp_hits = (len(split_tp_levels) - len(split_tp_pending)) if split_tp_active else 0
                _main_step_sl = (
                    _tp_step_sl_price(current_state, entry_price, split_tp_levels, len(split_tp_pending))
                    if tp_step_sl_enabled else None
                )
                if current_state == 'LONG':
                    _eff_sl = sl_price if sl_active else None
                    _is_step_sl = False
                    _is_e2_floor_sl = False
                    if _main_step_sl is not None and (_eff_sl is None or _main_step_sl > _eff_sl):
                        _eff_sl = _main_step_sl
                        _is_step_sl = True
                    # ✅ TITAN-OMEGA_4 / RM1-OMEGA V1/V2: قاع حماية الأرباح E2 (طبقة، طبقتان 14→6 و 18→10، أو 3 طبقات +20→12%) بالقمة السابقة حصراً!
                    _e2_hit_lbl = _omega4_e2_lock_pct_lbl
                    if _omega4_e2_on and entry_price > 0.0:
                        if _omega4_e2_t3_on and trail_peak >= entry_price * _omega4_e2_t3_arm_mult:
                            _e2_floor_sl = entry_price * _omega4_e2_t3_lock_mult
                            if _eff_sl is None or _e2_floor_sl > _eff_sl:
                                _eff_sl = _e2_floor_sl
                                _is_e2_floor_sl = True
                                _e2_hit_lbl = _omega4_e2_t3_lock_pct_lbl
                        elif trail_peak >= entry_price * _omega4_e2_arm_mult:
                            _e2_floor_sl = entry_price * _omega4_e2_lock_mult
                            if _eff_sl is None or _e2_floor_sl > _eff_sl:
                                _eff_sl = _e2_floor_sl
                                _is_e2_floor_sl = True
                                _e2_hit_lbl = _omega4_e2_lock_pct_lbl
                        elif _omega4_e2_t1_on and trail_peak >= entry_price * _omega4_e2_t1_arm_mult:
                            _e2_floor_sl = entry_price * _omega4_e2_t1_lock_mult
                            if _eff_sl is None or _e2_floor_sl > _eff_sl:
                                _eff_sl = _e2_floor_sl
                                _is_e2_floor_sl = True
                                _e2_hit_lbl = _omega4_e2_t1_lock_pct_lbl
                    if _eff_sl is not None and low_price <= _eff_sl:
                        exit_price = _eff_sl
                        exit_reason = (
                            f"OMEGA E2 Profit Floor (+{_e2_hit_lbl:g}%)"
                            if _is_e2_floor_sl
                            else (
                                (f"TP Step SL (TP{_main_tp_hits - 1})" if _main_tp_hits >= 2 else "TP Step SL (BE 0%)")
                                if _is_step_sl else "Stop Loss Hit"
                            )
                        )
                        stop_hit = True
                elif current_state == 'SHORT':
                    _eff_sl = sl_price if sl_active else None
                    _is_step_sl = False
                    if _main_step_sl is not None and (_eff_sl is None or _main_step_sl < _eff_sl):
                        _eff_sl = _main_step_sl
                        _is_step_sl = True
                    if _eff_sl is not None and high_price >= _eff_sl:
                        exit_price = _eff_sl
                        exit_reason = (
                            (f"TP Step SL (TP{_main_tp_hits - 1})" if _main_tp_hits >= 2 else "TP Step SL (BE 0%)")
                            if _is_step_sl else "Stop Loss Hit"
                        )
                        stop_hit = True
                
                # ✅ R55 — التريلينق من الجذر: القمة تبدأ من سعر الدخول، كل
                # قمة شمعة أعلى ترفع السقف (لا ينخفض أبداً)، وهبوط إغلاق
                # الشمعة بنسبة التريلينق من أعلى قمة يغلق المركز كاملاً
                # عند سعر ذلك الإغلاق (reason = "Trailing Stop").
                # ✅ TP-STEP-SL1 — إذا ضُبط trailing_activate_after_tp (مثلاً 3 بعد TP3)
                # نحدّث trail_peak دائماً لكن لا يُفعّل خروج التريلينق إلا بعد ضرب الهدف رقم N.
                _main_trail_armed = (
                    trailing_activate_after_tp is None
                    or _main_tp_hits >= trailing_activate_after_tp
                )
                if (not stop_hit) and trail_active and trail_frac is not None:
                    if current_state == 'LONG':
                        if high_price > trail_peak:
                            trail_peak = high_price
                        # ✅ TRAILMODE1 — الخط: peak_pct = القمة×(1−frac)
                        # (التاريخي بت-بت حرفيًا) · rise_pct = القمة −
                        # frac×(القمة−الدخول) — النزول من إجمالي الارتفاع.
                        _trail_line = _trail_stop_level(
                            _trail_mode, trail_peak, entry_price,
                            trail_frac, 'LONG')
                        if _main_trail_armed and close_price <= _trail_line:
                            exit_price = close_price
                            exit_reason = "Trailing Stop"
                            trail_hit = True
                            # ✅ TRF-CONFLUENCE1 — تسجيل شمعة كسر التريلينق
                            # (حدث كسر خط التريلينق — يُقرأ في نافذة التزامن)
                            try:
                                _conf_trail_break_bars.append(int(i))
                            except NameError:
                                pass
                            if _tr_reclaim_on:
                                _tr_gate_locked = True
                                _tr_gate_dir = 'LONG'
                                _tr_gate_ref_price = float(high_price)
                                _tr_gate_consec = 0
                                _tr_gate_lock_bar = i
                                _tr_gate_stats["locks"] += 1
                    elif current_state == 'SHORT':
                        if low_price < trail_peak:
                            trail_peak = low_price
                        _trail_line = _trail_stop_level(
                            _trail_mode, trail_peak, entry_price,
                            trail_frac, 'SHORT')
                        if _main_trail_armed and close_price >= _trail_line:
                            exit_price = close_price
                            exit_reason = "Trailing Stop"
                            trail_hit = True
                            # ✅ TRF-CONFLUENCE1 — تسجيل شمعة كسر التريلينق
                            try:
                                _conf_trail_break_bars.append(int(i))
                            except NameError:
                                pass
                            if _tr_reclaim_on:
                                _tr_gate_locked = True
                                _tr_gate_dir = 'SHORT'
                                _tr_gate_ref_price = float(low_price)
                                _tr_gate_consec = 0
                                _tr_gate_lock_bar = i
                                _tr_gate_stats["locks"] += 1
                
                if not stop_hit and not trail_hit and current_state == 'LONG':
                    # ✅ SPLIT-TP1 — الجني المقسم (جزئي) قبل التيبي الكامل:
                    # الستوب الحامي فُحص أولاً (إن لمسه فلا جني — إغلاق كامل
                    # عنده)؛ الآن المستويات الملموسة تُجنى جزئياً، وإن
                    # استُنفدت الكمية كاملة بالجني فهو الختام نفسه.
                    if (split_tp_active and split_tp_pending
                            and position_size > 0.0 and entry_price > 0):
                        _nsz, _pts, _full, _ltrig = _fire_split_tp_levels(
                            trade_id, current_state, entry_price,
                            position_size, split_tp_original_size,
                            split_tp_pending, current_time,
                            high_price, low_price)
                        if _pts:
                            split_exits_bar.extend(_pts)
                            position_size = _nsz
                        if _full:
                            exit_price = _ltrig
                            exit_reason = "Split TP Hit (Full)"
                            take_profit_hit = True
                    if (not take_profit_hit) and tp_active and high_price >= tp_price:
                        exit_price = tp_price
                        exit_reason = "Take Profit Hit"
                        take_profit_hit = True
                elif not stop_hit and not trail_hit and current_state == 'SHORT':
                    # ✅ SPLIT-TP1 — الجني المقسم (جزئي) — SHORT: ربح = هبوط
                    if (split_tp_active and split_tp_pending
                            and position_size > 0.0 and entry_price > 0):
                        _nsz, _pts, _full, _ltrig = _fire_split_tp_levels(
                            trade_id, current_state, entry_price,
                            position_size, split_tp_original_size,
                            split_tp_pending, current_time,
                            high_price, low_price)
                        if _pts:
                            split_exits_bar.extend(_pts)
                            position_size = _nsz
                        if _full:
                            exit_price = _ltrig
                            exit_reason = "Split TP Hit (Full)"
                            take_profit_hit = True
                    if (not take_profit_hit) and tp_active and low_price <= tp_price:
                        exit_price = tp_price
                        exit_reason = "Take Profit Hit"
                        take_profit_hit = True
                
                if stop_hit or take_profit_hit or trail_hit:
                    if current_state == 'LONG':
                        pnl = (exit_price - entry_price) * position_size
                    else:
                        pnl = (entry_price - exit_price) * position_size
                    
                    initial_investment = entry_price * position_size
                    pnl_percentage = (pnl / initial_investment) * 100 if initial_investment != 0 else 0
                    
                    exiting_trade = True
                    pnl_gross = pnl
                    balance_before_exit = account_balance
                    
                    # ✅ حفظ البيانات قبل إعادة التعيين (مهم جداً للمرحلة 4)
                    closed_trade_id = trade_id
                    closed_position_type = current_state
                    # ✅ الجولة 12: حفظ بيانات الصفقة قبل التصفير (لنقاط الخروج الشفافة)
                    closed_entry_price = entry_price
                    closed_entry_time = entry_time
                    closed_sl = sl_price
                    closed_tp = tp_price
                    closed_size = position_size
                    
                    net_pnl_closed = self._close_trade_logic(trades, trade_id, exit_price, current_time, exit_reason, pnl, pnl_percentage, config)
                    
                    current_state = 'NEUTRAL'
                    account_balance += net_pnl_closed
                    cumulative_pnl += net_pnl_closed
                    pnl = net_pnl_closed
                    pnl_percentage = (net_pnl_closed / initial_investment) * 100 if initial_investment != 0 else 0
                    equity_curve.append(account_balance)
                    
                    # ✅ SPLIT-TP1 — مصالحة عرض الإجمالي (للعرض فقط — الرصيد
                    # حُدّث بالمتبقي الصحيح أعلاه؛ الجني أُضيف لحظة تنفيذه):
                    # نقطة/شمعة الختام تعرض pnl الإجمالي (جني مقسم + ختامي)
                    # وتبقي position_size = المتبقي المُغلق (اتساقاً مع نقاط الجني)
                    _sp_tot = _split_tp_display_totals(closed_trade_id)
                    if _sp_tot:
                        pnl = _sp_tot[0]
                        pnl_gross = _sp_tot[0]
                        pnl_percentage = _sp_tot[1]
                    
                    # تصفير المتغيرات
                    trade_id = None
                    entry_price = 0.0
                    position_size = 0.0
                    sl_price = 0.0
                    tp_price = 0.0
                    trail_peak = 0.0  # ✅ R55
                    split_tp_pending = []  # ✅ SPLIT-TP1 — الصفقة انتهت
                    split_tp_original_size = 0.0
                    # ✅ R9-DCA — الدورة انتهت (إغلاق كامل): إسقاط التعزيزات
                    dca_pending = []
                    dca_base_entry_price = 0.0
                    dca_base_notional_usd = 0.0
                    
                    # ✅ تمت إزالة 'continue' للسماح بتسجيل البيانات البصرية للشمعة الحالية
                    # إذا أردت منع فتح صفقة جديدة في نفس الشمعة بعد إغلاق، يمكن إضافة flag هنا.
                    pending_decision = None

            # ==========================================================
            # ✅ R9-DCA — تعزيزات الشراء عند الهبوط ( داخل الشمعة):
            # المركز الأساسي صمد شمعةَ الحالية (لا ستوب/تريلينق/جني كامل
            # أُغلق المركز) ⇒ تُفحص الزنادات على لمسة اللمّة — نفس ترتيب
            # محرك الخروج ج41 داخل الشمعة: الخروج أولًا ثم التعزيز ثم الجني
            # (التعزيز قبل حلقة إدارة المراكز الإضافية أدناه ⇒ يُدار من
            # شمعة إطلاقه نفسها — جنيه المقسم/تريلينقه على شمعة الإطلاق).
            # فتحة هبوط تحت الزناد (open < الزناد) تُنفّذ عند الافتتاح
            # (أمر حد — أفضل للمشتري، نفس ج41).
            # ==========================================================
            if (dca_active and dca_pending
                    and current_state != 'NEUTRAL'
                    and account_balance > 0):
                for _dca_p in list(dca_pending):
                    _dca_fill = None
                    if current_state == 'LONG':
                        _trig = dca_base_entry_price * (1.0 - _dca_p['drop'] / 100.0)
                        if low_price <= _trig:
                            _dca_fill = _trig
                            if open_price < _trig:
                                _dca_fill = open_price  # فجوة هبوط — تنفيذ عند الافتتاح
                    else:  # SHORT — الهبوط نسبي للشورت = صعود ضدّه
                        _trig = dca_base_entry_price * (1.0 + _dca_p['drop'] / 100.0)
                        if high_price >= _trig:
                            _dca_fill = _trig
                            if open_price > _trig:
                                _dca_fill = open_price
                    if _dca_fill is None or _dca_fill <= 0:
                        continue
                    # الحجم: نفس القيمة الاسمية للشراء الأول (1:1:1)
                    _dca_size = (dca_base_notional_usd / _dca_fill
                                 if _dca_fill else 0.0)
                    if _dca_size <= 0:
                        continue
                    _dca_sl = 0.0
                    _dca_tp = 0.0
                    if sl_active and sl_frac is not None:
                        _dca_off = _dca_fill * sl_frac
                        _dca_sl = (_dca_fill - _dca_off if current_state == 'LONG'
                                   else _dca_fill + _dca_off)
                    if tp_active and tp_frac is not None:
                        _dca_off = _dca_fill * tp_frac
                        _dca_tp = (_dca_fill + _dca_off if current_state == 'LONG'
                                   else _dca_fill - _dca_off)
                    _dca_id = str(uuid.uuid4())
                    _dca_trade = Trade(
                        id=_dca_id,
                        symbol=symbol,
                        entry_time=current_time,
                        exit_time=None,
                        entry_price=_dca_fill,
                        exit_price=None,
                        position_type='long' if current_state == 'LONG' else 'short',
                        position_size=_dca_size,
                        pnl=None,
                        pnl_percentage=None,
                        commission=0.0,
                        slippage=0.0,
                        stop_loss=_dca_sl if sl_active else None,
                        take_profit=_dca_tp if tp_active else None,
                        exit_reason=None,
                        direction='long' if current_state == 'LONG' else 'short',
                        fill_entry=fill_model_str,
                        fill_exit=fill_model_str,
                        metadata={
                            'strategy': config.strategy_config.get('name', 'Unknown') if config.strategy_config else 'Unknown',
                            'position_kind': 'dca_rebuy',
                            'risk_reward_ratio': 0.0,
                            'dca_drop_pct': float(_dca_p['drop']),
                            'dca_base_entry_price': float(dca_base_entry_price),
                            'dca_notional_usd': float(dca_base_notional_usd),
                        },
                    )
                    trades.append(_dca_trade)
                    # مركز مستقل بإدارة كاملة (جني مقسم + تريلينق خاصة به)
                    extra_positions.append({
                        'trade_id': _dca_id,
                        'trade': _dca_trade,
                        'direction': current_state,
                        'entry_price': _dca_fill,
                        'entry_time': current_time,
                        'position_size': _dca_size,
                        'sl_price': _dca_sl,
                        'tp_price': _dca_tp,
                        'trail_peak': _dca_fill,  # قمة التريلينق تبدأ من سعر التنفيذ
                        'splits_pending': [dict(_l) for _l in split_tp_levels],
                        'splits_original_size': float(_dca_size),
                        'position_kind': 'dca_rebuy',
                        'dca_drop_pct': float(_dca_p['drop']),
                    })
                    dca_pending.remove(_dca_p)  # مرة واحدة لكل دورة
                    dca_fired_total += 1
                    _open_now = (1 if current_state != 'NEUTRAL' else 0) + len(extra_positions)
                    if _open_now > max_open_observed:
                        max_open_observed = _open_now
                    extra_entries_bar.append({
                        "timestamp": current_time,
                        "type": "entry",
                        "trade_id": _dca_id,
                        "price": float(_dca_fill),
                        "position_type": current_state.lower(),
                        "position_size": float(_dca_size),
                        "entry_price": float(_dca_fill),
                        "stop_loss": float(_dca_sl) if (sl_active and _dca_sl) else None,
                        "take_profit": float(_dca_tp) if (tp_active and _dca_tp) else None,
                        "decision_reason": f"R9-DCA: تعزيز عند هبوط {_dca_p['drop']:g}%",
                        "confidence": None,
                        "account_balance_before": account_balance,
                        "commission": 0.0,
                        "fill_entry": fill_model_str,
                        "fill_exit": fill_model_str,
                        "direction": current_state.lower(),
                        "symbol": symbol,
                        "position_kind": "dca_rebuy",
                    })

            # ✅ R55 — إدارة مخاطر المراكز الإضافية (مستقلة لكل مركز):
            # كل مركز إضافي يُدار بسل/تيبي/تريلينق خاصة به — خروج أحدها لا
            # يمس الآخرين ولا المركز الأساسي (استقلال كامل كما طلب المستخدم).
            for _xp in list(extra_positions):
                _x_exit = None
                _x_reason = None
                _x_tp_hits = (
                    (len(split_tp_levels) - len(_xp.get('splits_pending') or []))
                    if split_tp_active else 0
                )
                _x_step_sl = (
                    _tp_step_sl_price(
                        _xp['direction'], _xp['entry_price'],
                        split_tp_levels, len(_xp.get('splits_pending') or []),
                    ) if tp_step_sl_enabled else None
                )
                _x_trail_armed = (
                    trailing_activate_after_tp is None
                    or _x_tp_hits >= trailing_activate_after_tp
                )
                if _xp['direction'] == 'LONG':
                    # ✅ TP3-SLTRAIL1 + TP-STEP-SL1 — الستوب الحامي / ستوب الدرج أولًا
                    _x_eff_sl = _xp['sl_price'] if sl_active else None
                    _x_is_step = False
                    if _x_step_sl is not None and (_x_eff_sl is None or _x_step_sl > _x_eff_sl):
                        _x_eff_sl = _x_step_sl
                        _x_is_step = True
                    if _x_eff_sl is not None and low_price <= _x_eff_sl:
                        _x_exit = _x_eff_sl
                        _x_reason = (
                            (f"TP Step SL (TP{_x_tp_hits - 1}) (additional position)" if _x_tp_hits >= 2 else "TP Step SL (BE 0%) (additional position)")
                            if _x_is_step else "Stop Loss Hit (additional position)"
                        )
                    if _x_exit is None and trail_active and trail_frac is not None:
                        if high_price > _xp['trail_peak']:
                            _xp['trail_peak'] = high_price
                        # ✅ TRAILMODE1 — نفس دالة الخط للمركز الأساسي
                        _x_line = _trail_stop_level(
                            _trail_mode, _xp['trail_peak'],
                            _xp['entry_price'], trail_frac, 'LONG')
                        if _x_trail_armed and close_price <= _x_line:
                            _x_exit = close_price
                            _x_reason = "Trailing Stop (additional position)"
                            if _tr_reclaim_on:
                                _tr_gate_locked = True
                                _tr_gate_dir = 'LONG'
                                _tr_gate_ref_price = float(high_price)
                                _tr_gate_consec = 0
                                _tr_gate_lock_bar = i
                                _tr_gate_stats["locks"] += 1
                    # ✅ SPLIT-TP1 — الجني المقسم للمركز الإضافي (بين الستوب
                    # والتيبي — نفس أولوية المركز الأساسي داخل الشمعة)
                    if (_x_exit is None and split_tp_active
                            and _xp.get('splits_pending')):
                        _nsz_x, _pts_x, _full_x, _ltrig_x = _fire_split_tp_levels(
                            _xp['trade_id'], _xp['direction'], _xp['entry_price'],
                            _xp['position_size'],
                            _xp.get('splits_original_size', _xp['position_size']),
                            _xp['splits_pending'], current_time,
                            high_price, low_price)
                        if _pts_x:
                            split_exits_bar.extend(_pts_x)
                            _xp['position_size'] = _nsz_x
                        if _full_x:
                            _x_exit = _ltrig_x
                            _x_reason = "Split TP Hit (Full) (additional position)"
                    if _x_exit is None and tp_active and high_price >= _xp['tp_price']:
                        _x_exit = _xp['tp_price']
                        _x_reason = "Take Profit Hit (additional position)"
                else:  # SHORT
                    # ✅ TP3-SLTRAIL1 + TP-STEP-SL1 — الستوب الحامي / ستوب الدرج أولًا
                    _x_eff_sl = _xp['sl_price'] if sl_active else None
                    _x_is_step = False
                    if _x_step_sl is not None and (_x_eff_sl is None or _x_step_sl < _x_eff_sl):
                        _x_eff_sl = _x_step_sl
                        _x_is_step = True
                    if _x_eff_sl is not None and high_price >= _x_eff_sl:
                        _x_exit = _x_eff_sl
                        _x_reason = (
                            (f"TP Step SL (TP{_x_tp_hits - 1}) (additional position)" if _x_tp_hits >= 2 else "TP Step SL (BE 0%) (additional position)")
                            if _x_is_step else "Stop Loss Hit (additional position)"
                        )
                    if _x_exit is None and trail_active and trail_frac is not None:
                        if low_price < _xp['trail_peak']:
                            _xp['trail_peak'] = low_price
                        # ✅ TRAILMODE1 — نفس دالة الخط للمركز الأساسي
                        _x_line = _trail_stop_level(
                            _trail_mode, _xp['trail_peak'],
                            _xp['entry_price'], trail_frac, 'SHORT')
                        if _x_trail_armed and close_price >= _x_line:
                            _x_exit = close_price
                            _x_reason = "Trailing Stop (additional position)"
                            if _tr_reclaim_on:
                                _tr_gate_locked = True
                                _tr_gate_dir = 'SHORT'
                                _tr_gate_ref_price = float(low_price)
                                _tr_gate_consec = 0
                                _tr_gate_lock_bar = i
                                _tr_gate_stats["locks"] += 1
                    # ✅ SPLIT-TP1 — الجني المقسم للمركز الإضافي — SHORT
                    if (_x_exit is None and split_tp_active
                            and _xp.get('splits_pending')):
                        _nsz_x, _pts_x, _full_x, _ltrig_x = _fire_split_tp_levels(
                            _xp['trade_id'], _xp['direction'], _xp['entry_price'],
                            _xp['position_size'],
                            _xp.get('splits_original_size', _xp['position_size']),
                            _xp['splits_pending'], current_time,
                            high_price, low_price)
                        if _pts_x:
                            split_exits_bar.extend(_pts_x)
                            _xp['position_size'] = _nsz_x
                        if _full_x:
                            _x_exit = _ltrig_x
                            _x_reason = "Split TP Hit (Full) (additional position)"
                    if _x_exit is None and tp_active and low_price <= _xp['tp_price']:
                        _x_exit = _xp['tp_price']
                        _x_reason = "Take Profit Hit (additional position)"

                if _x_exit is not None:
                    _x_size = _xp['position_size']
                    if _xp['direction'] == 'LONG':
                        _x_pnl = (_x_exit - _xp['entry_price']) * _x_size
                    else:
                        _x_pnl = (_xp['entry_price'] - _x_exit) * _x_size
                    _x_inv = _xp['entry_price'] * _x_size
                    _x_pct = (_x_pnl / _x_inv) * 100 if _x_inv else 0
                    _net_x = self._close_trade_logic(
                        trades, _xp['trade_id'], _x_exit, current_time,
                        _x_reason, _x_pnl, _x_pct, config,
                    )
                    account_balance += _net_x
                    cumulative_pnl += _net_x
                    equity_curve.append(account_balance)
                    # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                    _sx_tot = _split_tp_display_totals(_xp['trade_id'])
                    if _sx_tot:
                        _net_x, _x_pct = _sx_tot[0], _sx_tot[1]
                    extra_exits_bar.append({
                        "timestamp": current_time,
                        "type": "exit",
                        "trade_id": _xp['trade_id'],
                        "price": float(_x_exit),
                        "exit_price": float(_x_exit),
                        "exit_reason": _x_reason,
                        "pnl": float(_net_x),
                        "pnl_percentage": float(_x_pct),
                        "entry_price": float(_xp['entry_price']),
                        "position_size": float(_x_size),
                        "position_type": _xp['direction'].lower(),
                        "stop_loss": float(_xp['sl_price']) if _xp['sl_price'] else None,
                        "take_profit": float(_xp['tp_price']) if _xp['tp_price'] else None,
                        "commission": 0.0,
                        "fill_entry": fill_model_str,
                        "fill_exit": fill_model_str,
                        "direction": _xp['direction'].lower(),
                        "symbol": symbol,
                        "position_kind": _xp.get('position_kind', 'additional'),
                    })
                    extra_positions.remove(_xp)

            # ==========================================================
            # ✅ ZONE-EXIT-ARM1 — تحديث الأطراف التراكمية منذ الدخول (قبل
            # مرحلة التحليل): قمة/قاع الشمعة الحالية يُحتسبان لأنهما وقعا
            # قبل إغلاقها (القرار يُتخذ عند الإغلاق — لا استشراف).
            # ==========================================================
            if current_state != 'NEUTRAL' and entry_price > 0:
                if high_price > arm_high_since_entry:
                    arm_high_since_entry = high_price
                if low_price < arm_low_since_entry:
                    arm_low_since_entry = low_price

            # ==========================================================
            # المرحلة 3: التحليل (Strategy Analysis)
            # ==========================================================
            # ✅ السطر الذهبي: نمرر البيانات الكاملة + رقم الشمعة الحالية
            # هذا سيجعل الـ Identity Check في _prepare_indicators يعمل (Zero Time)
            # ولن يحتاج النظام لأي نسخ أو قص للبيانات
            
            try:
                t0 = time.perf_counter()
                # ✅ تمرير حالة المركز: قواعد الخروج تُقيَّم فقط مع مركز مفتوح،
                # وقواعد الدخول تُقيَّم دائماً (للسماح بانعكاس الاتجاه LONG↔SHORT)
                # ✅ ZONE-EXIT-ARM1 — سياق المركز (اختياري) لبوابة تفعيل الخروج
                # بعد ربح X%: يُبنى فقط عند وجود مركز فعلي مفتوح.
                _position_ctx = None
                if current_state != 'NEUTRAL' and entry_price > 0:
                    _position_ctx = {
                        "entry_price": float(entry_price),
                        "direction": str(current_state),
                        "peak_high_since_entry": float(arm_high_since_entry),
                        "bottom_low_since_entry": float(arm_low_since_entry),
                    }
                decision = await strategy_engine.run(
                    strategy_engine.full_data,
                    current_index=i,
                    in_position=(current_state != 'NEUTRAL'),
                    position_context=_position_ctx,
                )
                elapsed = time.perf_counter() - t0
                t_strategy += elapsed

                if i % 1000 == 0:
                    logger.debug(
                        f"[{symbol}] candle={i+1}/{len(data)} | "
                        f"strategy_time={elapsed:.4f}s"
                    )
                
                pending_decision = decision
            except Exception as inner_e:
                pending_decision = None

            # ==========================================================
            # ✅ الجولة 12: نموذج التنفيذ signal_close — تنفيذ فوري عند إغلاق
            # شمعة الإشارة (لمطابقة محاكاة الواجهة المحلية). next_open يبقى
            # الافتراضي حرفياً بلا أي تغيير — هذه الكتلة لا تعمل إلا عند
            # fill_model="signal_close".
            # ==========================================================
            _mm_exit_trig_sc = bool(
                config.fill_model == "signal_close"
                and _mm_exit_on
                and _mm_exit_hit is not None
                and current_state != 'NEUTRAL'
                and i < len(_mm_exit_hit)
                and _mm_exit_hit[i]
            )
            if config.fill_model == "signal_close" and (pending_decision is not None or _mm_exit_trig_sc):
                decision_sc = pending_decision
                act_sc = decision_sc.action if decision_sc is not None else DecisionAction.HOLD
                target_state_sc = 'NEUTRAL'
                if act_sc == DecisionAction.BUY:
                    target_state_sc = 'LONG'
                elif act_sc == DecisionAction.SELL:
                    target_state_sc = 'SHORT' if config.enable_short_selling else 'NEUTRAL'

                exit_trig_sc = (
                    current_state != 'NEUTRAL'
                    and (
                        _mm_exit_trig_sc
                        or target_state_sc != current_state
                        or (
                            act_sc == DecisionAction.HOLD
                            and decision_sc is not None
                            and isinstance(getattr(decision_sc, "metadata", None), dict)
                            and decision_sc.metadata.get("trigger") == "exit_rule"
                        )
                    )
                )

                fill_price_sc = close_price

                if exit_trig_sc:
                    execution_price_sc = fill_price_sc
                    initial_investment_sc = entry_price * position_size
                    pnl_close_sc = (
                        (execution_price_sc - entry_price) * position_size
                        if current_state == 'LONG'
                        else (entry_price - execution_price_sc) * position_size
                    )
                    pnl_percentage_sc = (pnl_close_sc / initial_investment_sc) * 100 if initial_investment_sc != 0 else 0

                    exiting_trade = True
                    pnl = pnl_close_sc
                    pnl_gross = pnl_close_sc
                    exit_price = execution_price_sc
                    exit_reason = (
                        "MACD Matrix Exit"
                        if (_mm_exit_trig_sc and decision_sc is None)
                        else (
                            f"Exit Signal: {decision_sc.reason}"
                            if (decision_sc is not None and (act_sc == DecisionAction.HOLD or target_state_sc == 'NEUTRAL'))
                            else ("MACD Matrix Exit" if _mm_exit_trig_sc else f"Signal Reversal: {target_state_sc}")
                        )
                    )

                    closed_trade_id = trade_id
                    closed_position_type = current_state
                    closed_entry_price = entry_price
                    closed_entry_time = entry_time
                    closed_sl = sl_price
                    closed_tp = tp_price
                    closed_size = position_size
                    balance_before_exit = account_balance

                    net_pnl_closed_sc = self._close_trade_logic(
                        trades, trade_id, execution_price_sc, current_time, exit_reason,
                        pnl_close_sc, pnl_percentage_sc, config,
                    )
                    account_balance += net_pnl_closed_sc
                    cumulative_pnl += net_pnl_closed_sc
                    pnl = net_pnl_closed_sc
                    pnl_percentage = (net_pnl_closed_sc / initial_investment_sc) * 100 if initial_investment_sc != 0 else 0
                    equity_curve.append(account_balance)

                    # ✅ SPLIT-TP1 — مصالحة عرض الإجمالي (للعرض فقط)
                    _sp_tot_sc = _split_tp_display_totals(closed_trade_id)
                    if _sp_tot_sc:
                        pnl = _sp_tot_sc[0]
                        pnl_gross = _sp_tot_sc[0]
                        pnl_percentage = _sp_tot_sc[1]

                    current_state = 'NEUTRAL'
                    trade_id = None
                    entry_price = 0.0
                    position_size = 0.0
                    sl_price = 0.0
                    tp_price = 0.0
                    trail_peak = 0.0  # ✅ R55
                    split_tp_pending = []  # ✅ SPLIT-TP1 — الصفقة انتهت
                    split_tp_original_size = 0.0
                    dca_pending = []  # ✅ R9-DCA — الدورة انتهت (signal_close)
                    dca_base_entry_price = 0.0
                    dca_base_notional_usd = 0.0

                    # ✅ R55 — إشارة خروج/انعكاس تغلق كل المراكز الإضافية أيضاً (مسار signal_close)
                    _x_reason_root = f"{exit_reason} (additional position)"
                    for _xp in list(extra_positions):
                        _x_size = _xp['position_size']
                        if _xp['direction'] == 'LONG':
                            _x_pnl = (execution_price_sc - _xp['entry_price']) * _x_size
                        else:
                            _x_pnl = (_xp['entry_price'] - execution_price_sc) * _x_size
                        _x_inv = _xp['entry_price'] * _x_size
                        _x_pct = (_x_pnl / _x_inv) * 100 if _x_inv else 0
                        _net_x = self._close_trade_logic(
                            trades, _xp['trade_id'], execution_price_sc, current_time,
                            _x_reason_root, _x_pnl, _x_pct, config,
                        )
                        account_balance += _net_x
                        cumulative_pnl += _net_x
                        equity_curve.append(account_balance)
                        # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                        _sx_tot_sc = _split_tp_display_totals(_xp['trade_id'])
                        if _sx_tot_sc:
                            _net_x, _x_pct = _sx_tot_sc[0], _sx_tot_sc[1]
                        extra_exits_bar.append({
                            "timestamp": current_time,
                            "type": "exit",
                            "trade_id": _xp['trade_id'],
                            "price": float(execution_price_sc),
                            "exit_price": float(execution_price_sc),
                            "exit_reason": _x_reason_root,
                            "pnl": float(_net_x),
                            "pnl_percentage": float(_x_pct),
                            "entry_price": float(_xp['entry_price']),
                            "position_size": float(_x_size),
                            "position_type": _xp['direction'].lower(),
                            "stop_loss": float(_xp['sl_price']) if _xp['sl_price'] else None,
                            "take_profit": float(_xp['tp_price']) if _xp['tp_price'] else None,
                            "commission": 0.0,
                            "fill_entry": fill_model_str,
                            "fill_exit": fill_model_str,
                            "direction": _xp['direction'].lower(),
                            "symbol": symbol,
                            "position_kind": _xp.get('position_kind', 'additional'),
                        })
                        extra_positions.remove(_xp)

                # ✅ B9-T100-GATE1 — نفس بوابة التنفيذ لمسار signal_close
                # (سعر التنفيذ هنا = إغلاق شمعة الإشارة نفسها). رفض ⇒ تسجيل
                # نقطة skipped_entry ولا يُفتح المركز — عقد موحّد للنموذجين.
                if (_exec_gates_active and target_state_sc != 'NEUTRAL'
                        and current_state == 'NEUTRAL' and account_balance > 0):
                    _gate_block_sc = _entry_gate_check(
                        target_state_sc, float(fill_price_sc), i,
                        # ✅ LMR-GATES1 — تعبئة مسار signal_close عند إغلاق
                        # الشمعة نفسها ⇒ البوابات القيمية تقرأ عمود الشمعة
                        # نفسها (القيمة الحية لحظة التعبئة — سببية تامة).
                        fill_at_close=True)
                    _gate_stats_ref["checked"] = int(_gate_stats_ref.get("checked") or 0) + 1
                    if _gate_block_sc is not None:
                        _gate_stats_ref["blocked"] = int(_gate_stats_ref.get("blocked") or 0) + 1
                        _skipped_store.append({
                            "timestamp": current_time,
                            "type": "skipped_entry",
                            "symbol": symbol,
                            "direction": str(target_state_sc).lower(),
                            "would_be_price": float(fill_price_sc),
                            "position_type": str(target_state_sc).lower(),
                            "decision_reason": (
                                decision_sc.reason if decision_sc is not None else None
                            ),
                            "fill_entry": fill_model_str,
                            **_gate_block_sc,
                        })
                        target_state_sc = 'NEUTRAL'   # ← الدخول مرفوض: لا فتح مركز
                # ✅ TRAIL-RECLAIM1 — فحص بوابة استرداد شمعة التريلينق (مسار signal_close)
                if _tr_reclaim_on and _tr_gate_locked and target_state_sc != 'NEUTRAL':
                    _tr_gate_stats["blocked_entries"] += 1
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": str(target_state_sc).lower(),
                        "would_be_price": float(fill_price_sc),
                        "position_type": str(target_state_sc).lower(),
                        "decision_reason": (
                            decision_sc.reason if decision_sc is not None else None
                        ),
                        "fill_entry": fill_model_str,
                        "gate_name": "trailing_reclaim_gate",
                        "line_value": _tr_gate_ref_price,
                        "reason": (
                            f"TRAIL-RECLAIM1: بوابة الدخول مغلقة بعد ضرب التريلينق — "
                            f"بانتظار إغلاق {_tr_reclaim_bars} شموع متتالية فوق {_tr_gate_ref_price:.8g}"
                            if _tr_gate_ref_price is not None else "TRAIL-RECLAIM1: locked"
                        ),
                    })
                    target_state_sc = 'NEUTRAL'
                # ✅ PUMP-GUARD1 — نفس حارس البمب على مسار signal_close (يشمل الدخول العادي وAuto-Buy)
                if _pump_guard_on and target_state_sc == 'LONG':
                    _pg_val_sc = _pump_blocked[i] if i < len(_pump_blocked) else 0.0
                    if _pg_val_sc > 0.0:
                        _skipped_store.append({
                            "timestamp": current_time,
                            "type": "skipped_entry",
                            "symbol": symbol,
                            "direction": "long",
                            "would_be_price": float(fill_price_sc),
                            "position_type": "long",
                            "decision_reason": (decision_sc.reason if decision_sc is not None else None),
                            "fill_entry": fill_model_str,
                            "gate_name": "pump_guard",
                            "line_value": _pump_max_jump_pct,
                            "reason": (
                                f"PUMP-GUARD1: محظور {_pump_cooldown_hours:g}س — "
                                f"شمعة صاعدة +{_pg_val_sc:.2f}% >= {_pump_max_jump_pct:g}%"
                            ),
                        })
                        target_state_sc = 'NEUTRAL'
                # ✅ V4.3 BEARISH-FVG-GATE1 — مسار signal_close
                if _fvg_gate_enabled and _fvg_blocked_mask is not None and target_state_sc == 'LONG':
                    if i < len(_fvg_blocked_mask) and bool(_fvg_blocked_mask[i]):
                        _skipped_store.append({
                            "timestamp": current_time,
                            "type": "skipped_entry",
                            "symbol": symbol,
                            "direction": "long",
                            "would_be_price": float(fill_price_sc),
                            "position_type": "long",
                            "decision_reason": (decision_sc.reason if decision_sc is not None else None),
                            "reason": "bearish_fvg_gate_blocked",
                        })
                        target_state_sc = 'NEUTRAL'
                # ✅ MACD-MATRIX-RULES1 — بوابة شروط الدخول المرنة على الـ 26 ماكد (مسار signal_close)
                if _mm_entry_on and _mm_entry_ok is not None and target_state_sc != 'NEUTRAL':
                    if i < len(_mm_entry_ok) and not _mm_entry_ok[i]:
                        _skipped_store.append({
                            "timestamp": current_time,
                            "type": "skipped_entry",
                            "symbol": symbol,
                            "direction": str(target_state_sc).lower(),
                            "would_be_price": float(fill_price_sc),
                            "position_type": str(target_state_sc).lower(),
                            "decision_reason": (decision_sc.reason if decision_sc is not None else None),
                            "fill_entry": fill_model_str,
                            "gate_name": "macd_matrix_entry",
                            "line_value": None,
                            "reason": f"MACD-MATRIX-RULES1: شروط الماكد ({_mm_entry_mode}) غير مكتملة",
                        })
                        target_state_sc = 'NEUTRAL'
                if target_state_sc != 'NEUTRAL' and current_state == 'NEUTRAL' and account_balance > 0:  # ✅ R58
                    entry_price = fill_price_sc
                    entry_time = current_time
                    # ✅ EXEC-1M — نفس تعبئة الأوتو-باي بإغلاق الشمعة
                    # الخضراء المُؤكِدة على مسار signal_close أيضاً.
                    if (_tr_ab_fill is not None and decision_sc is not None
                            and isinstance(getattr(decision_sc, "metadata", None), dict)
                            and decision_sc.metadata.get("trigger") == "trailing_reclaim_auto_buy"):
                        try:
                            entry_price = float(_tr_ab_fill.get("price"))
                            entry_time = _tr_ab_fill.get("time") or current_time
                        except Exception:  # noqa: BLE001 — دفاعي
                            entry_price = fill_price_sc
                            entry_time = current_time
                        _tr_ab_fill = None
                    # ✅ ZONE-EXIT-ARM1 — بدء الأطراف التراكمية من سعر التنفيذ
                    # (إغلاق الشمعة — قمة/قاع الشمعة نفسها سبقا التنفيذ فلا يُحتسبان)
                    arm_high_since_entry = entry_price
                    arm_low_since_entry = entry_price

                    # ✅ R58 — دلالة موحّدة · ✅ R70FIX12 — الثابت إن كان مفعّلاً
                    risk_amount_sc, _f12_clamped_sc = _entry_notional_f12(account_balance)
                    position_size = risk_amount_sc / entry_price if entry_price else 0.0

                    if sl_active and sl_frac is not None:
                        sl_offset_sc = entry_price * sl_frac
                        sl_price = entry_price - sl_offset_sc if target_state_sc == 'LONG' else entry_price + sl_offset_sc

                    if tp_active and tp_frac is not None:
                        tp_offset_sc = entry_price * tp_frac
                        tp_price = entry_price + tp_offset_sc if target_state_sc == 'LONG' else entry_price - tp_offset_sc

                    # ✅ R55 — قمة التريلينق تبدأ من سعر تنفيذ الدخول
                    trail_peak = entry_price

                    current_state = target_state_sc
                    trade_id = str(uuid.uuid4())
                    entering_trade = True

                    risk_reward_ratio_sc = 0.0
                    if sl_price > 0 and tp_price > 0:
                        if target_state_sc == 'LONG':
                            risk_sc = entry_price - sl_price
                            reward_sc = tp_price - entry_price
                        else:
                            risk_sc = sl_price - entry_price
                            reward_sc = entry_price - tp_price
                        risk_reward_ratio_sc = reward_sc / risk_sc if risk_sc != 0 else 0

                    # ✅ الجولة 13 — إبادة العمولة: بلا أي حساب عمولة
                    trade_sc = Trade(
                        id=trade_id,
                        symbol=symbol,
                        entry_time=entry_time,
                        exit_time=None,
                        entry_price=entry_price,
                        exit_price=None,
                        position_type='long' if target_state_sc == 'LONG' else 'short',
                        position_size=position_size,
                        pnl=None,
                        pnl_percentage=None,
                        commission=0.0,
                        slippage=0.0,
                        stop_loss=sl_price if sl_active else None,
                        take_profit=tp_price if tp_active else None,
                        exit_reason=None,
                        direction='long' if target_state_sc == 'LONG' else 'short',
                        fill_entry=fill_model_str,
                        fill_exit=fill_model_str,
                        metadata={
                            'strategy': config.strategy_config.get('name', 'Unknown') if config.strategy_config else 'Unknown',
                            'decision_reason': decision_sc.reason,
                            'confidence': decision_sc.confidence,
                            'risk_reward_ratio': risk_reward_ratio_sc,
                            # ✅ R70FIX12 — يظهر فقط عند تقييد الدخول الثابت بالرصيد
                            **({'fixed_usd_clamped': True} if _f12_clamped_sc else {}),
                        },
                    )
                    trades.append(trade_sc)

                    # ✅ SPLIT-TP1 — تهيئة مستويات الجني المقسم (مسار signal_close)
                    split_tp_pending = [dict(_l) for _l in split_tp_levels]
                    split_tp_original_size = float(position_size)

                    # ✅ R9-DCA — تهيئة التعزيزات (مسار signal_close): مرجع
                    # الزناد = سعر الدخول الأول والقيمة الاسمية 1:1:1
                    dca_pending = ([
                        {"drop": float(d),
                         "price": (entry_price * (1.0 - float(d) / 100.0)
                                    if target_state_sc == 'LONG'
                                    else entry_price * (1.0 + float(d) / 100.0))}
                        for d in dca_drops] if dca_active else [])
                    dca_base_entry_price = float(entry_price)
                    dca_base_notional_usd = float(entry_price) * float(position_size)

                    # ✅ R55 — تتبع أقصى تزامن (المركز الأساسي — مسار signal_close)
                    _open_now = 1 + len(extra_positions)
                    if _open_now > max_open_observed:
                        max_open_observed = _open_now

                # ✅ R55 — مركز إضافي مستقل (مسار signal_close): إشارة جديدة
                # بنفس الاتجاه والسعة متاحة ⇒ مركز مستقل بإدارة كاملة.
                _pyr_profit_ok_sc = (
                    not bool(getattr(config, "pyramid_only_in_profit", False))
                    or (entry_price is None or entry_price <= 0)
                    or (fill_price_sc > entry_price if target_state_sc == 'LONG' else fill_price_sc < entry_price)
                )
                _pyr_dist_ok_sc, _pyr_dist_val_sc = _check_pyr_max_dist(fill_price_sc, entry_price)
                if (
                    max_concurrent > 1
                    and not entering_trade
                    and target_state_sc != 'NEUTRAL'
                    and current_state == target_state_sc
                    and (1 + len(extra_positions)) < max_concurrent
                    and account_balance > 0
                    and _pyr_profit_ok_sc
                    and not _pyr_dist_ok_sc
                ):
                    _skipped_store.append({
                        "timestamp": current_time,
                        "type": "skipped_entry",
                        "symbol": symbol,
                        "direction": str(target_state_sc).lower(),
                        "would_be_price": float(fill_price_sc),
                        "first_entry_price": float(entry_price) if entry_price is not None else None,
                        "distance_pct": round(float(_pyr_dist_val_sc), 4) if _pyr_dist_val_sc is not None else None,
                        "max_distance_pct": float(_pyr_max_dist_pct) if _pyr_max_dist_pct is not None else None,
                        "position_type": str(target_state_sc).lower(),
                        "decision_reason": decision_sc.reason,
                        "fill_entry": fill_model_str,
                        "gate_name": "pyramid_max_distance_from_first_pct",
                        "reason": (
                            f"PYR-MAX-DIST1: رفض الدخول الإضافي — ابتعاد السعر {_pyr_dist_val_sc:.2f}% "
                            f"عن الدخول الأول ({entry_price:.8g}) يتجاوز الحد {_pyr_max_dist_pct:.2f}% (صعوداً/هبوطاً)"
                        ),
                    })
                if (
                    max_concurrent > 1
                    and not entering_trade
                    and target_state_sc != 'NEUTRAL'
                    and current_state == target_state_sc
                    and (1 + len(extra_positions)) < max_concurrent
                    and account_balance > 0  # ✅ R58 — لا مراكز إضافية بحساب مفلس
                    and _pyr_profit_ok_sc  # ✅ UNIV-PYR1 — تعزيز ذكي في الربح فقط عند التفعيل
                    and _pyr_dist_ok_sc  # ✅ PYR-MAX-DIST1 — حد المسافة السعرية عن الدخول الأول (صعوداً/هبوطاً)
                ):
                    _x_entry = fill_price_sc
                    _x_time = current_time
                    # ✅ R58 — دلالة موحّدة · ✅ R70FIX12 — الثابت إن كان مفعّلاً
                    _x_risk, _x_f12_clamped_sc = _entry_notional_f12(account_balance)
                    _x_size = _x_risk / _x_entry if _x_entry else 0.0
                    _x_sl = 0.0
                    _x_tp = 0.0
                    if sl_active and sl_frac is not None:
                        _x_off = _x_entry * sl_frac
                        _x_sl = _x_entry - _x_off if target_state_sc == 'LONG' else _x_entry + _x_off
                    if tp_active and tp_frac is not None:
                        _x_off = _x_entry * tp_frac
                        _x_tp = _x_entry + _x_off if target_state_sc == 'LONG' else _x_entry - _x_off
                    _x_id = str(uuid.uuid4())
                    _x_trade = Trade(
                        id=_x_id,
                        symbol=symbol,
                        entry_time=_x_time,
                        exit_time=None,
                        entry_price=_x_entry,
                        exit_price=None,
                        position_type='long' if target_state_sc == 'LONG' else 'short',
                        position_size=_x_size,
                        pnl=None,
                        pnl_percentage=None,
                        commission=0.0,
                        slippage=0.0,
                        stop_loss=_x_sl if sl_active else None,
                        take_profit=_x_tp if tp_active else None,
                        exit_reason=None,
                        direction='long' if target_state_sc == 'LONG' else 'short',
                        fill_entry=fill_model_str,
                        fill_exit=fill_model_str,
                        metadata={
                            'strategy': config.strategy_config.get('name', 'Unknown') if config.strategy_config else 'Unknown',
                            'decision_reason': decision_sc.reason,
                            'confidence': decision_sc.confidence,
                            'position_kind': 'additional',
                            'risk_reward_ratio': 0.0,
                            # ✅ R70FIX12 — يظهر فقط عند تقييد الدخول الثابت بالرصيد
                            **({'fixed_usd_clamped': True} if _x_f12_clamped_sc else {}),
                        },
                    )
                    trades.append(_x_trade)
                    # ✅ SPLIT-TP1 — تهيئة مستويات الجني المقسم (إضافي — signal_close)
                    extra_positions.append({
                        'trade_id': _x_id,
                        'trade': _x_trade,
                        'direction': target_state_sc,
                        'entry_price': _x_entry,
                        'entry_time': _x_time,
                        'position_size': _x_size,
                        'sl_price': _x_sl,
                        'tp_price': _x_tp,
                        'trail_peak': _x_entry,
                        'splits_pending': [dict(_l) for _l in split_tp_levels],
                        'splits_original_size': float(_x_size),
                    })
                    _open_now = (1 if current_state != 'NEUTRAL' else 0) + len(extra_positions)
                    if _open_now > max_open_observed:
                        max_open_observed = _open_now
                    extra_entries_bar.append({
                        "timestamp": current_time,
                        "type": "entry",
                        "trade_id": _x_id,
                        "price": float(_x_entry),
                        "position_type": target_state_sc.lower(),
                        "position_size": float(_x_size),
                        "entry_price": float(_x_entry),
                        "stop_loss": float(_x_sl) if (sl_active and _x_sl) else None,
                        "take_profit": float(_x_tp) if (tp_active and _x_tp) else None,
                        "decision_reason": decision_sc.reason,
                        "confidence": decision_sc.confidence,
                        "account_balance_before": account_balance,
                        "commission": 0.0,
                        "fill_entry": fill_model_str,
                        "direction": target_state_sc.lower(),
                        "symbol": symbol,
                        "position_kind": "additional",
                    })

                pending_decision = None



            # ✅ TRAIL-RECLAIM1 + TRAIL-RECLAIM-CYCLE1 — تحديث عداد الاسترداد ودورة الزقزاق عند إغلاق كل شمعة
            # (TRAIL-RECLAIM1 — تحديث عداد الاسترداد)
            if _tr_reclaim_on and _tr_gate_locked and _tr_gate_lock_bar == i and _tr_gate_ref_price is not None and _tr_last_recorded_lock_bar != i:
                _tr_open_draw_line(i, current_time_sec, float(_tr_gate_ref_price), _tr_gate_dir or 'LONG', 'trailing_stop')
                if _tr_persist_on:
                    _tr_persist_ref_price = float(_tr_gate_ref_price)
            _tr_cycle_reset_bar = False
            # ✅ TRAIL-RECLAIM-ZZ15M-CANCEL1 (أمر صاحب القرار 2026-12-26):
            # تكوّن أول ضلع زقزاق 15m جديد (قمة أو قاع مؤكد) بعد لحظة قفل التريلينق
            # يُبطل قفل التريلينق فوراً ويوقف رسم الخط المنقّط البرتقالي عند شمعة تكوّن الزقزاق!
            if (
                _tr_reclaim_on
                and _tr_zz15m_pivot_mask is not None
                and i < len(_tr_zz15m_pivot_mask)
                and bool(_tr_zz15m_pivot_mask[i])
            ):
                if (_tr_gate_locked and i > _tr_gate_lock_bar) or (_tr_persist_on and _tr_persist_ref_price is not None):
                    if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active":
                        _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] = "superseded_by_zigzag"
                        _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(i)
                        _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(current_time_sec)
                        _tr_reclaim_active_idx = None
                    _tr_gate_locked = False
                    _tr_gate_ref_price = None
                    _tr_persist_ref_price = None
                    _tr_gate_consec = 0
                    _tr_gate_stats["zz_cancellations"] = int(_tr_gate_stats.get("zz_cancellations", 0)) + 1
                    _tr_gate_stats["ll_cancellations"] += 1
                    _tr_cycle_reset_bar = True
            # ✅ TRAIL-RECLAIM-PERSIST1 — الحالة (2) لإلغاء خط التريلينق: ظهور خط قمة أدنى قاع (LL) جديد
            if (not _tr_cycle_reset_bar) and _tr_persist_on and _tr_ll_armed_arr is not None and i < len(_tr_ll_armed_arr):
                if float(_tr_ll_armed_arr[i]) > 0.5:
                    if _tr_reclaim_active_idx is not None or _tr_gate_locked or _tr_persist_ref_price is not None:
                        if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active":
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] = "superseded_by_ll"
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(i)
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(current_time_sec)
                            _tr_reclaim_active_idx = None
                        _tr_gate_locked = False
                        _tr_gate_ref_price = None
                        _tr_persist_ref_price = None
                        _tr_gate_consec = 0
                        _tr_gate_stats["ll_cancellations"] += 1
                    _tr_cycle_reset_bar = True
            if _tr_cycle_sizing_on and _tr_cycle_arr is not None and i < len(_tr_cycle_arr):
                if float(_tr_cycle_arr[i]) < 0.5:
                    # تغيّر اتجاه الزقزاق (خروج من منطقة HH+HL إلى LL+LH) → تصفير الدورة للبدء من جديد بـ $10
                    if _tr_cycle_boosted or _tr_gate_locked or _tr_cycle_reclaim_level is not None:
                        if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active":
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] = "reset_by_trend"
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(i)
                            _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(current_time_sec)
                            _tr_reclaim_active_idx = None
                        _tr_cycle_boosted = False
                        _tr_cycle_reclaim_level = None
                        _tr_gate_locked = False
                        _tr_gate_ref_price = None
                        _tr_gate_consec = 0
                        _tr_gate_stats["cycle_resets"] += 1
                    _tr_cycle_reset_bar = True

            if not _tr_cycle_reset_bar:
                if _tr_reclaim_on and _tr_gate_locked and _tr_gate_ref_price is not None and i > _tr_gate_lock_bar:
                    _reclaim_hit = (
                        (close_price > _tr_gate_ref_price)
                        if _tr_gate_dir == 'LONG'
                        else (close_price < _tr_gate_ref_price)
                    )
                    # ✅ EXEC-1M — استرداد التريلينق على فريم التنفيذ: الشمعة
                    # يجب أن تكون خضراء (close>open للشراء) وفوق الخط معاً —
                    # طلب الجولة: «باغلاق شمعتين خضراء دقيقه 1m فوق الخط».
                    if _tr_exec_green and _reclaim_hit:
                        _green_dir_ok = (
                            (close_price > open_price)
                            if _tr_gate_dir == 'LONG'
                            else (close_price < open_price)
                        )
                        if not _green_dir_ok:
                            _reclaim_hit = False
                    if _reclaim_hit:
                        _tr_gate_consec += 1
                        if _tr_gate_consec >= _tr_exec_needed:
                            _tr_gate_locked = False
                            _tr_gate_consec = 0
                            _tr_gate_stats["unlocks"] += 1
                            if _tr_cycle_sizing_on:
                                _tr_cycle_boosted = True
                                _tr_cycle_reclaim_level = _tr_gate_ref_price
                            # ✅ TRAIL-RECLAIM-AUTOBUY1 — دخول شراء مباشر عند افتتاح الشمعة التالية
                            # ✅ EXEC-1M — وعلى فريم التنفيذ يتنفذ الدخول عند
                            # إغلاق الشمعة الخضراء المُؤكِدة نفسها (سعر إغلاقها)
                            # — الماركر يحمل السعر/الوقت لاستهلاكه في كتلة الدخول.
                            if _tr_auto_buy_on:
                                _ab_ok = True
                                if _tr_ab_zone_arr is not None and i < len(_tr_ab_zone_arr):
                                    if float(_tr_ab_zone_arr[i]) < 0.5:
                                        _ab_ok = False
                                        _skipped_store.append({
                                            "timestamp": current_time,
                                            "type": "skipped_entry",
                                            "symbol": symbol,
                                            "direction": (_tr_gate_dir or 'LONG').lower(),
                                            "would_be_price": float(close_price),
                                            "position_type": (_tr_gate_dir or 'LONG').lower(),
                                            "decision_reason": "TRAIL-RECLAIM-AUTOBUY",
                                            "fill_entry": fill_model_str,
                                            "gate_name": "ll_break_gate",
                                            "reason": "LL-RELOCK1: منع شراء التريلينق — السعر داخل المنطقة الممنوعة / تحت خط أدنى قمة (LL)",
                                        })
                                if _ab_ok and _tr_ab_stack_arr is not None and i < len(_tr_ab_stack_arr):
                                    if float(_tr_ab_stack_arr[i]) < 0.5:
                                        _ab_ok = False
                                if _ab_ok and _tr_ab_e1500_arr is not None and i < len(_tr_ab_e1500_arr):
                                    _v1500 = float(_tr_ab_e1500_arr[i])
                                    if not np.isnan(_v1500):
                                        if close_price < _v1500:
                                            _ab_ok = False
                                        elif _tr_ab_e500_arr is not None and i < len(_tr_ab_e500_arr):
                                            _v500 = float(_tr_ab_e500_arr[i])
                                            if (not np.isnan(_v500)) and _v500 <= _v1500:
                                                _ab_ok = False
                                if _ab_ok and _tr_ab_rsi_cross_arr is not None and i < len(_tr_ab_rsi_cross_arr):
                                    if float(_tr_ab_rsi_cross_arr[i]) < 0.5:
                                        _ab_ok = False
                                        _skipped_store.append({
                                            "timestamp": current_time,
                                            "type": "skipped_entry",
                                            "symbol": symbol,
                                            "direction": (_tr_gate_dir or 'LONG').lower(),
                                            "would_be_price": float(close_price),
                                            "position_type": (_tr_gate_dir or 'LONG').lower(),
                                            "decision_reason": "TRAIL-RECLAIM-AUTOBUY",
                                            "fill_entry": fill_model_str,
                                            "gate_name": "lmr_rsi_cross",
                                            "reason": "LMR-RSI-CROSS1: منع شراء التريلينق — RSI الساعة الحي (14/14/2) تحت أو عند RSI اليومي الحي (10/14/2)",
                                        })
                                if _ab_ok and _tr_ab_rsi_ma_arr is not None and i < len(_tr_ab_rsi_ma_arr):
                                    if float(_tr_ab_rsi_ma_arr[i]) < 0.5:
                                        _ab_ok = False
                                        _skipped_store.append({
                                            "timestamp": current_time,
                                            "type": "skipped_entry",
                                            "symbol": symbol,
                                            "direction": (_tr_gate_dir or 'LONG').lower(),
                                            "would_be_price": float(close_price),
                                            "position_type": (_tr_gate_dir or 'LONG').lower(),
                                            "decision_reason": "TRAIL-RECLAIM-AUTOBUY",
                                            "fill_entry": fill_model_str,
                                            "gate_name": "lmr_rsi_ma",
                                            "reason": "LMR-RSI-MA1: منع شراء التريلينق — RSI الساعة أو اليومي تحت أو عند المتوسط (MA)",
                                        })
                                if _ab_ok and _tr_ab_lmr_arr is not None and i < len(_tr_ab_lmr_arr):
                                    if float(_tr_ab_lmr_arr[i]) < 0.5:
                                        _ab_ok = False
                                if _ab_ok and _tr_ab_b9_arr is not None and i < len(_tr_ab_b9_arr):
                                    if float(_tr_ab_b9_arr[i]) < 0.5:
                                        _ab_ok = False
                                _has_exit_pending = bool(
                                    pending_decision is not None
                                    and isinstance(getattr(pending_decision, "metadata", None), dict)
                                    and pending_decision.metadata.get("trigger") == "exit_rule"
                                )
                                _has_entry_pending = bool(
                                    pending_decision is not None
                                    and pending_decision.action in (DecisionAction.BUY, DecisionAction.SELL)
                                )
                                if _ab_ok and (not _has_exit_pending) and (not _has_entry_pending):
                                    _ab_act = DecisionAction.BUY if (_tr_gate_dir or 'LONG') == 'LONG' else DecisionAction.SELL
                                    _ab_reason = (
                                        (f"EXEC-1M TRAIL-RECLAIM-AUTOBUY: إغلاق {_tr_exec_needed} شمعة خضراء متتالية فوق خط كسر التريلينق "
                                         f"({_tr_gate_ref_price:.8g}) على {_exec1m_label} — دخول بإغلاق الشمعة المُؤكِدة")
                                        if _tr_exec_green else
                                        (f"TRAIL-RECLAIM-AUTOBUY1: إغلاق {_tr_reclaim_bars} شموع متتالية فوق قمة شمعة التريلينق "
                                         f"({_tr_gate_ref_price:.8g}) — دخول مباشر")
                                    )
                                    pending_decision = Decision(
                                        timestamp=current_time,
                                        action=_ab_act,
                                        confidence=1.0,
                                        reason=_ab_reason,
                                        metadata={
                                            "trigger": "trailing_reclaim_auto_buy",
                                            "reclaim_level": float(_tr_gate_ref_price),
                                        },
                                    )
                                    if _tr_exec_green:
                                        _tr_ab_fill = {
                                            "price": float(close_price),
                                            "time": current_time,
                                            "bar": int(i),
                                            "level": float(_tr_gate_ref_price),
                                        }
                                    _tr_gate_stats["auto_buys"] += 1
                                    _tr_auto_buy_markers.append({
                                        "bar": int(i),
                                        "time": int(current_time_sec),
                                        "ref_price": float(_tr_gate_ref_price),
                                        "close": float(close_price),
                                        "usd": float(_tr_cycle_boost_usd if _tr_cycle_sizing_on and _tr_cycle_boost_usd is not None else (_fixed_usd_f12 or 0.0)),
                                        "label_ar": (
                                            (f"شراء مباشر بإغلاق {_tr_exec_needed} شمعة خضراء متتالية فوق خط كسر التريلينق ({_tr_gate_ref_price:.8g}) على {_exec1m_label}")
                                            if _tr_exec_green else
                                            (f"شراء مباشر بعد استرداد التريلينق ({_tr_reclaim_bars} شمعة فوق {_tr_gate_ref_price:.8g})")
                                        ),
                                    })
                                    if _tr_reclaim_active_idx is not None:
                                        _tr_reclaim_lines[_tr_reclaim_active_idx]["auto_buy_triggered"] = True
                            if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active":
                                _tr_reclaim_lines[_tr_reclaim_active_idx]["reclaim_bar"] = int(i)
                                _tr_reclaim_lines[_tr_reclaim_active_idx]["reclaim_time"] = int(current_time_sec)
                                _tr_reclaim_lines[_tr_reclaim_active_idx]["reclaim_close"] = float(close_price)
                                if _tr_persist_on:
                                    # ✅ TRAIL-RECLAIM-PERSIST1: الخط لا يُلغى بالاسترداد — يبقى active حتى خط تريلينق جديد أو خط LL جديد
                                    _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(i)
                                    _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(current_time_sec)
                                    _tr_persist_ref_price = float(_tr_gate_ref_price)
                                else:
                                    _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] = "reclaimed"
                                    _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = int(i)
                                    _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(current_time_sec)
                                    _tr_reclaim_active_idx = None
                    else:
                        _tr_gate_consec = 0
                elif (
                    _tr_persist_on
                    and _tr_reclaim_on
                    and (not _tr_gate_locked)
                    and _tr_persist_ref_price is not None
                ):
                    # ✅ TRAIL-RECLAIM-PERSIST1: إذا عاد السعر وهبط تحت خط التريلينق المستمر → يعاد القفل على نفس الخط
                    _p_broken = (
                        (close_price < _tr_persist_ref_price)
                        if (_tr_gate_dir or 'LONG') == 'LONG'
                        else (close_price > _tr_persist_ref_price)
                    )
                    if _p_broken:
                        _tr_gate_locked = True
                        _tr_gate_ref_price = _tr_persist_ref_price
                        _tr_gate_consec = 0
                        _tr_gate_lock_bar = i
                        _tr_gate_stats["reclaim_breaks"] += 1
                elif (
                    _tr_cycle_sizing_on
                    and _tr_reclaim_on
                    and (not _tr_gate_locked)
                    and _tr_cycle_boosted
                    and _tr_cycle_reclaim_level is not None
                ):
                    # كسر مستوى شمعة التريلينق المستردّة → يتكرر نمط القفل حتى إغلاق شمعتين فوقها
                    _reclaim_broken = (
                        (close_price < _tr_cycle_reclaim_level)
                        if (_tr_gate_dir or 'LONG') == 'LONG'
                        else (close_price > _tr_cycle_reclaim_level)
                    )
                    if _reclaim_broken:
                        _tr_gate_locked = True
                        _tr_gate_ref_price = _tr_cycle_reclaim_level
                        _tr_gate_consec = 0
                        _tr_gate_lock_bar = i
                        _tr_gate_stats["reclaim_breaks"] += 1
                        _tr_open_draw_line(i, current_time_sec, float(_tr_cycle_reclaim_level), _tr_gate_dir or 'LONG', 'reclaim_break')

            # ==========================================================
            # المرحلة 4: البيانات البصرية (Visuals) — تُبنى لعينات فقط على البيانات الضخمة
            # ==========================================================
            # ✅ EXEC-1M — شموع حدّ فريم الشارت إلزامية في العيّنة البصرية:
            # أول شمعة تنفيذ بعد إغلاق شريط 15m هي التي تحمل القيم المسقطة
            # الجديدة (زقزاق/فيبو/خط LL/بوابات) — تضمينها يضمن أن انتقالات
            # الرسم تظهر عند إحداثيات فريمها الحقيقية على شارت الدقيقة بلا
            # انزياح بالعيّنة (حتى لو كان رقم العيّنة يفوّت بعض الدقائق).
            _exec_boundary_visual = False
            if _exec1m_on:
                _p_arr = (_exec1m_ctx.get("parent_idx")
                          if isinstance(_exec1m_ctx, dict) else None)
                if _p_arr is not None and i < len(_p_arr) and len(_p_arr) == len(data):
                    _p_i = int(_p_arr[i])
                    _p_prev = int(_p_arr[i - 1]) if i > 0 else -1
                    _exec_boundary_visual = (_p_i != _p_prev)
            # ✅ SMART-VISUAL-WINDOW1: توسيع نافذة الدقة الكاملة (±120 شمعة 1m) حول كل دخول وخروج وإشارة
            _is_visual_event_bar = bool(
                entering_trade or exiting_trade
                or extra_entries_bar or extra_exits_bar
                or split_exits_bar
                or (
                    len(data) <= 50_000
                    and pending_decision is not None
                    and pending_decision.action in (DecisionAction.BUY, DecisionAction.SELL)
                )
            )
            if _is_visual_event_bar:
                _visual_post_until = max(_visual_post_until, i + _VISUAL_EVENT_WINDOW)
                if visual_step > 1:
                    _bf_start = max(0, i - _VISUAL_EVENT_WINDOW)
                    _bf_pdf = getattr(strategy_engine, "current_data_frame", None)
                    _bf_cols = (
                        [c for c in _bf_pdf.columns if c not in ('open', 'high', 'low', 'close', 'volume')]
                        if (_bf_pdf is not None and len(_bf_pdf) > 0) else []
                    )
                    for _bj in range(_bf_start, i):
                        if _bj in _visual_emitted_indices:
                            continue
                        _bf_inds = {}
                        if _bf_cols and _bj < len(_bf_pdf):
                            _bf_row = _bf_pdf.iloc[_bj]
                            for _bc in _bf_cols:
                                _bv = _bf_row[_bc]
                                if isinstance(_bv, pd.Series):
                                    _bd = _bv.dropna()
                                    _bv = _bd.iloc[0] if not _bd.empty else None
                                _is_cc = str(_bc).startswith("ind_")
                                if _bv is None or (isinstance(_bv, float) and pd.isna(_bv)):
                                    if _is_cc:
                                        _bf_inds[_bc] = None
                                    continue
                                if pd.notna(_bv):
                                    if isinstance(_bv, (int, float, np.number)):
                                        _bf_inds[_bc] = float(_bv)
                                    elif isinstance(_bv, pd.Timestamp):
                                        _bf_inds[_bc] = float(_bv.timestamp())
                                    else:
                                        _bf_inds[_bc] = _bv
                                elif _is_cc:
                                    _bf_inds[_bc] = None
                        if _mm_export_series:
                            for _mk, _marr in _mm_export_series.items():
                                _mv = _marr[_bj]
                                if _mv is not None:
                                    _bf_inds[_mk] = float(_mv)
                        _bo = float(open_prices[_bj])
                        _bh = float(high_prices[_bj])
                        _bl = float(low_prices[_bj])
                        _bc_px = float(close_prices[_bj])
                        _bvol = float(volume_vals[_bj])
                        _bpct = ((_bc_px - _bo) / _bo * 100.0) if _bo != 0 else 0.0
                        visual_candles.append(VisualCandle(
                            timestamp=data.index[_bj],
                            open=_bo,
                            high=_bh,
                            low=_bl,
                            close=_bc_px,
                            volume=_bvol,
                            indicators=_bf_inds,
                            symbol=symbol,
                            position_state=current_state,
                            account_balance=current_account_balance,
                            cumulative_pnl=cumulative_pnl,
                            position_size=position_size,
                            entry_price=entry_price,
                            stop_loss=sl_price,
                            take_profit=tp_price,
                            risk_reward_ratio=0.0,
                            current_pnl=0.0,
                            unrealized_pnl=0.0,
                            market_condition="Neutral",
                            signal_strength=0.0,
                            price_change_percent=float(_bpct),
                            volatility=0.0,
                            leverage_used=float(getattr(config, 'leverage', 1.0)),
                            margin_used=0.0,
                            free_margin=current_account_balance,
                            return_on_investment=(cumulative_pnl / config.initial_capital * 100.0) if config.initial_capital > 0 else 0.0,
                        ))
                        _visual_emitted_indices.add(_bj)
                        _visual_backfilled_any = True

            create_visual = (
                visual_step == 1
                or (i % visual_step == 0)
                or (i <= _visual_post_until)  # ✅ SMART-VISUAL-WINDOW1: نافذة +120 شمعة 1m كاملة بعد كل حدث
                or _is_visual_event_bar
                or _exec_boundary_visual  # ✅ EXEC-1M — شموع حدّ فريم الشارت (انتقالات الزقزاق/الفيبو عند إحداثياتها)
                or i == 0 or i == len(data) - 1
            )
            if create_visual:
                # ==========================================================
                # المرحلة 4: البيانات البصرية (Visuals)
                # ==========================================================
            
                indicators = {}
                if hasattr(strategy_engine, 'current_data_frame'):
                    processed_df = strategy_engine.current_data_frame
                    if processed_df is not None and len(processed_df) > 0:
                        # ✅ جلب الشمعة الحالية بدقة
                        last_row = processed_df.iloc[i]
                    
                        for col in processed_df.columns:
                            if col not in ['open', 'high', 'low', 'close', 'volume']:
                                val = last_row[col]
                            
                                # ✅ الإصلاح الجذري: التعامل مع مشكلة تضارب الأعمدة (Duplicate Columns)
                                # إذا كان المتغير Series (لأن الاسم مكرر)، سنقوم بأخذ أول قيمة صالحة (Scalar)
                                # هذا يحل مشكلة Pydantic التي ترفض Series وتتطلب Float
                                if isinstance(val, pd.Series):
                                    # نحاول جلب أول قيمة غير NaN من السلسلة
                                    val = val.dropna().iloc[0] if not val.dropna().empty else None

                                # ✅ الجولة 12.1 (إصلاح 0-أ الجذري): أعمدة العقد ind_* تُكتب دائماً —
                                # كانت pd.notna(val) تُسقط القيم NaN فتتفكك أعمدة العقد
                                # (ind_zz_*/ind_fib_*/ind_atl_*/ind_zzf_*) من شموع فترة التمهيد
                                # ويصبح مفتاح كل شمعة مختلفاً عن الأخرى (أعمدة تتلوى وتختفي).
                                # الآن: قيمة NaN/None في أعمدة العقد → null في JSON (ليست مفقودة)
                                # فتبقى مجموعة مفاتيح كل شمعة ثابتة وكاملة — العقد المُلزم.
                                _is_contract_col = str(col).startswith("ind_")
                                if val is None or (isinstance(val, float) and pd.isna(val)):
                                    if _is_contract_col:
                                        indicators[col] = None
                                    continue
                                if pd.notna(val):
                                    if isinstance(val, (int, float, np.number)):
                                        indicators[col] = float(val)
                                    # ✅ التأكد من تحويل Timestamp لقيمة مقبولة إذا لزم الأمر
                                    elif isinstance(val, pd.Timestamp):
                                        indicators[col] = float(val.timestamp())
                                    else:
                                        # إذا كان أي نوع آخر غير رقمي (مثل Dict) نتركه كما هو فقط إذا كان مطلوباً
                                        # لكن الأفضل تجنب المشاكل بإغلاقها هنا
                                        indicators[col] = val
                                elif _is_contract_col:
                                    # قيمة غير عددية NaN لأي نوع آخر في عمود عقد → null
                                    indicators[col] = None

                if _mm_export_series:
                    for _mk, _marr in _mm_export_series.items():
                        _mv = _marr[i]
                        if _mv is not None:
                            indicators[_mk] = float(_mv)

                # حسابات الحقول الإضافية
                price_change_percent = 0.0
                if open_price != 0:
                    price_change_percent = ((close_price - open_price) / open_price) * 100
            
                volatility = indicators.get('atr', 0.0)
                if volatility == 0.0 and close_price != 0:
                    volatility = ((high_price - close_price) / close_price) * 100
            
                market_condition = "Neutral"
                if 'ema1' in indicators and 'ema2' in indicators:
                    market_condition = "Bullish Trend" if indicators['ema1'] > indicators['ema2'] else "Bearish Trend"
                elif price_change_percent > 0.5:
                    market_condition = "Strong Bullish"
                elif price_change_percent < -0.5:
                    market_condition = "Strong Bearish"
            
                signal_strength = pending_decision.confidence if pending_decision else 0.0
            
                leverage_used = getattr(config, 'leverage', 1.0)
                margin_used = 0.0
                if current_state != 'NEUTRAL':
                    margin_used = (position_size * close_price) / leverage_used
                # ✅ R55 — هامش المراكز الإضافية
                for _xp in extra_positions:
                    margin_used += (_xp['position_size'] * close_price) / leverage_used
            
                free_margin = current_account_balance - margin_used
                roi = (cumulative_pnl / config.initial_capital * 100) if config.initial_capital > 0 else 0.0

                t0 = time.perf_counter()





                # ✅ CANDLE-AUDIT1 — تشخيص تفصيلي لسبب المنع/عدم الدخول على هذه الشمعة للعرض في الواجهة
                _vc_blockers: List[str] = []
                if entering_trade or extra_entries_bar:
                    _vc_is_ab = bool(
                        executed_decision is not None
                        and isinstance(getattr(executed_decision, "metadata", None), dict)
                        and executed_decision.metadata.get("trigger") == "trailing_reclaim_auto_buy"
                    )
                    _vc_summary = (
                        "دخول شراء مباشر بعد استرداد التريلينق ($100)"
                        if _vc_is_ab else "دخول مُنفّذ"
                    )
                else:
                    _z_on_v = indicators.get("ind_zzfetqe_zone_on")
                    if _z_on_v is None:
                        _z_on_v = indicators.get("ind_zzfetq_zone_on")
                    if _z_on_v is not None and float(_z_on_v) < 0.5:
                        _vc_blockers.append("بوابة المنطقة/LL مغلقة (منطقة ممنوعة)")
                    if _tr_reclaim_on and _tr_gate_locked and _tr_gate_ref_price is not None:
                        _green_tag = " خضراء" if _tr_exec_green else ""
                        _vc_blockers.append(
                            f"بوابة التريلينق مغلقة ({_tr_gate_consec}/{_tr_exec_needed} شمعة{_green_tag} فوق {_tr_gate_ref_price:.8g})"
                        )
                    _st_v = indicators.get("ind_zzfetqe_ema_stack_ok")
                    if _ab_ema_gate_enabled_global and _st_v is not None and float(_st_v) < 0.5:
                        _vc_blockers.append("رصة EMA الخمسة على الساعة غير مرتبة")
                    _lmr_rc_v = indicators.get("ind_lmr_rsi_cross_ok")
                    if _lmr_rc_v is not None and float(_lmr_rc_v) < 0.5:
                        _vc_blockers.append("RSI الساعة الحي (14/14/2) تحت أو عند RSI اليومي الحي (10/14/12) — منع الشراء (LMR-RSI-CROSS1)")
                    _lmr_rma_v = indicators.get("ind_lmr_rsi_ma_ok")
                    if _lmr_rma_v is not None and float(_lmr_rma_v) < 0.5:
                        _vc_blockers.append("RSI الساعة أو اليومي تحت أو عند المتوسط (MA) — منع الشراء (LMR-RSI-MA1)")
                    _lmr_v = indicators.get("ind_lmr_gate")
                    if _lmr_v is not None and float(_lmr_v) < 0.5:
                        _vc_blockers.append("بوابة الماكد والـ RSI الحية مغلقة (LMR-GATES1)")
                    _b9_v = indicators.get("ind_b9g_buy")
                    if _b9_v is not None and float(_b9_v) < 0.5:
                        _vc_blockers.append("بوابة الماكد والـ RSI الحية غير محققة (b9_macd_gates)")
                    # ✅ TRF-CONFLUENCE1 — حالة التزامن على هذه الشمعة (شفافية
                    # البوابة في تدقيق المنع: هل اكتمل تزامن الاختراقات داخل
                    # النافذة؟) — تعرض السبب فقط عند عدم الاكتمال.
                    if _exec_gates_active:
                        for _cg in _exec_gates:
                            if _cg.get("require") != "confluence_sync":
                                continue
                            _cgb = _conf_gate_eval(_cg, "LONG", i, False)
                            if _cgb is not None:
                                _vc_blockers.append(
                                    _cgb.get("reason") or "TRF-CONFLUENCE1: التزامن غير مكتمل"
                                )
                    if (
                        _pyr_max_dist_pct is not None
                        and current_state != 'NEUTRAL'
                        and (1 + len(extra_positions)) < max_concurrent
                        and entry_price is not None and entry_price > 0
                    ):
                        _vc_pd_ok, _vc_pd_val = _check_pyr_max_dist(close_price, entry_price)
                        if not _vc_pd_ok and _vc_pd_val is not None:
                            _vc_blockers.append(
                                f"ابتعاد السعر {_vc_pd_val:.2f}% عن الدخول الأول يتجاوز الحد {_pyr_max_dist_pct:.2f}% (منع الدخول الثاني/الثالث)"
                            )
                    _e1500_v = indicators.get("ind_mtfema_value")
                    _e500_v = indicators.get("ind_zzfetqe_ema_500")
                    if _e1500_v is not None and not np.isnan(float(_e1500_v)):
                        if close_price < float(_e1500_v):
                            _vc_blockers.append("السعر تحت خط EMA(1500)")
                        elif _e500_v is not None and (not np.isnan(float(_e500_v))) and float(_e500_v) <= float(_e1500_v):
                            _vc_blockers.append("EMA(500) تحت أو عند EMA(1500)")
                    _p200_v = indicators.get("ind_trf_p200_lower")
                    if _p200_v is not None and (not np.isnan(float(_p200_v))) and close_price <= float(_p200_v):
                        _vc_blockers.append("السعر تحت خط الترند السفلي (trendfloor-p200)")
                    _open_cnt_vc = (1 if current_state != 'NEUTRAL' else 0) + len(extra_positions)
                    if _open_cnt_vc >= max_concurrent:
                        _vc_blockers.append(f"بلوغ الحد الأقصى للمراكز المفتوحة ({max_concurrent})")
                    if not _vc_blockers:
                        _has_sig_vc = any(
                            float(indicators.get(k) or 0) > 0
                            for k in ("ind_zzfetqe_entry_s1", "ind_zzfetqe_entry_s2", "ind_zzfetqe_entry_s3",
                                      "ind_zzfetq_entry_s1", "ind_zzfetq_entry_s2", "ind_zzfetq_entry_s3")
                        )
                        if not _has_sig_vc:
                            _vc_blockers.append("لم تتكوّن إشارة فيبو S1/S2/S3 على هذه الشمعة")
                        elif pending_decision is not None and pending_decision.action in (DecisionAction.BUY, DecisionAction.SELL):
                            _vc_blockers.append("إشارة جاهزة للتنفيذ عند افتتاح الشمعة التالية")
                    _vc_summary = ("ممنوع: " + " + ".join(_vc_blockers)) if _vc_blockers else "لا توجد إشارة دخول"

                visual_candle = VisualCandle(
                    timestamp=current_time,
                    open=open_price,
                    high=high_price,
                    low=low_price,
                    close=close_price,
                    volume=volume_val,
                    indicators=indicators,
                    # ✅ الجولة 12 (بند 5-ب.3): وسم كل شمعة برمزها
                    symbol=symbol,
                    entry_blockers=_vc_blockers,
                    entry_audit_summary=_vc_summary,
                    strategy_decision=pending_decision.action.value if pending_decision else None,
                    triggered_rules=getattr(pending_decision, 'triggered_rules', []) if pending_decision else [],
                    confidence=pending_decision.confidence if pending_decision else None,
                    position_state=current_state,
                    account_balance=current_account_balance,
                    cumulative_pnl=cumulative_pnl,
                    position_size=position_size,
                    entry_price=entry_price,
                    stop_loss=sl_price,
                    take_profit=tp_price,
                    risk_reward_ratio=0.0,
                    current_pnl=unrealized_pnl,
                    unrealized_pnl=unrealized_pnl,
                    market_condition=market_condition,
                    signal_strength=signal_strength,
                    price_change_percent=float(price_change_percent),
                    volatility=float(volatility),
                    leverage_used=float(leverage_used),
                    margin_used=float(margin_used),
                    free_margin=float(free_margin),
                    return_on_investment=float(roi),
                    volume_bar=volume_bar,
                    climax_point=climax_point
                )
            
                # تسجيل صفقات الدخول
                if entering_trade:
                    # ✅ R70FIX13 — «الدخول الذي أُغلق في شمعة دخوله نفسها»:
                    # عند إغلاق قوس SL/TP الصلب لمسة الشمعة الأولى (شائع جداً
                    # مع الأقوار الصغيرة 1%/2% على فريم 15m)، كانت المرحلة 2
                    # تُصفّر متغيرات المركز (trade_id=None · entry_price=0.0 ·
                    # current_state='NEUTRAL') قبل وصول التنفيذ إلى هنا، فتُصدَر
                    # نقطة دخول وهمية بلا بصمة (price=0.0 · neutral) لا يستطيع
                    # الفرونت ربطها بنقطة إغلاقها → تُعرض صفوف «المركز مفتوح
                    # حتى نهاية الباك-تست» بسعر 0.0000 وتُعدّ مراكز وهمية في
                    # رأس الجدول (139 مركز مقابل 91 بصمة). الحل: نفس أسلوب نقطة
                    # الخروج حرفياً — إعادة القيم المحفوظة قبل التصفير (closed_*)
                    # فيصدر الدخول ببصمته وأُسّه الحقيقيين ويرتبط بإغلاقه.
                    # (مسار الحالة السليمة — الدخول ما زال مفتوحاً — بت-بت: نفس
                    # القيم الحية تماماً، لا فرق ولا أثر على أي حساب.)
                    if trade_id is not None:
                        _en_tid = trade_id
                        _en_ptype = current_state
                        _en_price = entry_price
                        _en_size = position_size
                        _en_sl = sl_price
                        _en_tp = tp_price
                    elif exiting_trade and closed_trade_id is not None:
                        # دخول افتُتح وأُغلق في نفس الشمعة — القيم المحفوظة قبل التصفير
                        _en_tid = closed_trade_id
                        _en_ptype = (closed_position_type or current_state or 'long')
                        _en_price = closed_entry_price if closed_entry_price else entry_price
                        _en_size = closed_size if closed_size else position_size
                        _en_sl = closed_sl if closed_sl else sl_price
                        _en_tp = closed_tp if closed_tp else tp_price
                    else:
                        # احتياط نظري (لا يحدث عملياً): دخول بلا بصمة ولا إغلاق محفوظ
                        _en_tid = trade_id
                        _en_ptype = current_state
                        _en_price = entry_price
                        _en_size = position_size
                        _en_sl = sl_price
                        _en_tp = tp_price
                    visual_candle.trade_action = f"ENTRY_{_en_ptype}"
                    visual_candle.trade_id = _en_tid
                    visual_candle.trade_price = float(_en_price)
                    visual_candle.trade_size = float(_en_size)
                
                    def _build_signal_snapshot(_sig_i: int) -> Optional[Dict[str, Any]]:
                        """✅ SIGNAL-SNAPSHOT1: لقطة رقمية حية لقيم MACD 3D/1D و RSI 1H/1D و LL و EMA لحظة شمعة الإشارة بالثانية."""
                        try:
                            if _sig_i < 0 or _sig_i >= len(data):
                                return None
                            _pdf = getattr(strategy_engine, "current_data_frame", None)
                            _row = _pdf.iloc[_sig_i] if (_pdf is not None and _sig_i < len(_pdf)) else None
                            def _g(_col: str) -> Optional[float]:
                                if _row is None or _col not in _row.index:
                                    return None
                                _v = _row[_col]
                                if isinstance(_v, pd.Series):
                                    _d = _v.dropna()
                                    _v = _d.iloc[0] if not _d.empty else None
                                if _v is None:
                                    return None
                                try:
                                    _f = float(_v)
                                    return _f if np.isfinite(_f) else None
                                except (TypeError, ValueError):
                                    return None
                            return {
                                "signal_bar": int(_sig_i),
                                "signal_timestamp": data.index[_sig_i].isoformat(),
                                "signal_time_sec": int(timestamps_sec[_sig_i]),
                                "signal_open": float(open_prices[_sig_i]),
                                "signal_high": float(high_prices[_sig_i]),
                                "signal_low": float(low_prices[_sig_i]),
                                "signal_close": float(close_prices[_sig_i]),
                                "macd_3d_line": _g("ind_lmr_macd_upper_line"),
                                "macd_3d_signal": _g("ind_lmr_macd_upper_signal"),
                                "macd_3d_hist": _g("ind_lmr_macd_upper_hist"),
                                "macd_1d_line": _g("ind_lmr_macd_lower_line"),
                                "macd_1d_signal": _g("ind_lmr_macd_lower_signal"),
                                "macd_1d_hist": _g("ind_lmr_macd_lower_hist"),
                                "macd_ok": _g("ind_lmr_macd_ok"),
                                "rsi_1h_value": _g("ind_lmr_rsi_fast_value"),
                                "rsi_1h_ma": _g("ind_lmr_rsi_fast_ma"),
                                "rsi_1d_value": _g("ind_lmr_rsi_slow_value") if _g("ind_lmr_rsi_slow_value") is not None else _g("ind_lmr_rsi_value"),
                                "rsi_1d_ma": _g("ind_lmr_rsi_slow_ma") if _g("ind_lmr_rsi_slow_ma") is not None else _g("ind_lmr_rsi_ma"),
                                "rsi_ma_ok": _g("ind_lmr_rsi_ma_ok"),
                                "rsi_cross_ok": _g("ind_lmr_rsi_cross_ok"),
                                "rsi_cross_shade_on": _g("ind_lmr_rsi_cross_shade_on"),
                                "lmr_gate": _g("ind_lmr_gate"),
                                "zone_on": _g("ind_zzfetqe_zone_on") if _g("ind_zzfetqe_zone_on") is not None else _g("ind_zzfetq_zone_on"),
                                "ll_gate_level": _g("ind_zzfetqe_ll_gate_level") if _g("ind_zzfetqe_ll_gate_level") is not None else _g("ind_zzfetq_ll_gate_level"),
                                "ema_stack_ok": _g("ind_zzfetqe_ema_stack_ok"),
                                "ema_50": _g("ind_zzfetqe_ema_50"),
                                "ema_100": _g("ind_zzfetqe_ema_100"),
                                "ema_200": _g("ind_zzfetqe_ema_200"),
                            }
                        except Exception:
                            return None

                    _sig_idx_entry = (i - 1) if (fill_model_str == "next_open" and i > 0) else i
                    _entry_sig_snap = _build_signal_snapshot(_sig_idx_entry)

                    trade_points.append({
                        "timestamp": current_time,
                        "type": "entry",
                        "trade_id": _en_tid,
                        "price": float(_en_price),
                        "position_type": str(_en_ptype).lower(),
                        "position_size": float(_en_size),
                        "entry_price": float(_en_price),
                        "stop_loss": float(_en_sl),
                        "take_profit": float(_en_tp),
                        "indicators_snapshot": indicators,
                        "signal_snapshot": _entry_sig_snap,
                        "decision_reason": executed_decision.reason if executed_decision else None,
                        "confidence": executed_decision.confidence if executed_decision else None,
                        "account_balance_before": account_balance,
                        # ✅ الجولة 13 (Zero-Fee): DEPRECATED — ثابت 0.0 دائماً
                        "commission": 0.0,
                        # ✅ الجولة 12: الشفافية
                        "fill_entry": fill_model_str,
                        "direction": str(_en_ptype).lower(),
                        # ✅ الجولة 12 (بند 5-ب.3): رمز النقطة
                        "symbol": symbol,
                    })
            
                # ✅ SPLIT-TP1 — نقاط الجني المقسم لهذه الشمعة (تُسبق نقطة الختام
                # زمنياً داخل الشمعة نفسها: الجني يقع أولًا داخل برايس أكشن الشمعة)
                for _sp in split_exits_bar:
                    trade_points.append(_sp)

                # تسجيل صفقات الإغلاق (مع استخدام المتغيرات المحفوظة)
                if exiting_trade:
                    # استخدام المتغيرات المحفوظة إذا كنا أغلقنا الصفقة في هذه الدورة
                    # وإلا استخدام القيم الحالية (لإغلاق نهاية البيانات)
                    record_trade_id = closed_trade_id if closed_trade_id else trade_id
                    record_position_type = closed_position_type if closed_position_type else current_state
                    # ✅ الجولة 12: بيانات الصفقة المغلقة (كانت تعود 0.0 بعد التصفير)
                    rec_entry_price = closed_entry_price if closed_trade_id else entry_price
                    rec_entry_time = closed_entry_time if closed_trade_id else entry_time
                    rec_sl = closed_sl if closed_trade_id else sl_price
                    rec_tp = closed_tp if closed_trade_id else tp_price
                    rec_size = closed_size if closed_trade_id else position_size
                    rec_direction = str(record_position_type).lower()

                    _delta = float(exit_price) - float(rec_entry_price) if rec_entry_price else 0.0
                    _delta_pct = (_delta / float(rec_entry_price) * 100.0) if rec_entry_price else 0.0
                    _sign_dir = 1.0 if rec_direction == 'long' else -1.0
                    # ✅ الجولة 13 (عقد الدقة — الصيغة الموحدة):
                    #   price_delta_pct = (exit − entry) / entry × 100 × direction
                    #   result_pct      = price_delta_pct (نفس القيمة بلا اختلاف)
                    _delta_pct_signed = _delta_pct * _sign_dir

                    visual_candle.trade_action = f"EXIT_{record_position_type.upper()}"
                    visual_candle.trade_id = record_trade_id
                    visual_candle.trade_price = float(exit_price)
                    visual_candle.pnl = float(pnl)
                    visual_candle.pnl_percentage = float(pnl_percentage)
                
                    trade_points.append({
                        "timestamp": current_time,
                        "type": "exit",
                        "trade_id": record_trade_id,
                        "price": float(exit_price),
                        "exit_price": float(exit_price),
                        "exit_reason": exit_reason,
                        "pnl": float(pnl),
                        "pnl_percentage": float(pnl_percentage),
                        "entry_price": float(rec_entry_price),
                        "position_size": float(rec_size),
                        "position_type": rec_direction,
                        "holding_period": (current_time - rec_entry_time).total_seconds() / 3600 if rec_entry_time else 0,
                        "account_balance_before": float(balance_before_exit),
                        "account_balance_after": account_balance,
                        "cumulative_pnl": cumulative_pnl,
                        # ✅ الجولة 13 (Zero-Fee): DEPRECATED — ثابت 0.0 دائماً
                        "commission": 0.0,
                        "stop_loss": float(rec_sl),
                        "take_profit": float(rec_tp),
                        # ✅ الجولة 12: الشفافية الحسابية الكاملة
                        # ✅ الجولة 13 (عقد الدقة): price_delta_pct موقّعة بالاتجاه وresult_pct = نفسها
                        "price_delta": _delta,
                        "price_delta_pct": _delta_pct_signed,
                        "direction": rec_direction,
                        "result_pct": _delta_pct_signed,
                        "pnl_gross": float(pnl_gross),
                        "fill_entry": fill_model_str,
                        "fill_exit": fill_model_str,
                        # ✅ الجولة 12 (بند 5-ب.3): رمز النقطة
                        "symbol": symbol,
                    })
            
                # ✅ R55 — نقاط دخول/خروج المراكز الإضافية لهذه الشمعة
                # (نفس عقد النقاط + مفتا sl/tp + وسم position_kind + signal_snapshot)
                for _xe in extra_entries_bar:
                    if isinstance(_xe, dict) and "signal_snapshot" not in _xe:
                        _sig_idx_xe = (i - 1) if (fill_model_str == "next_open" and i > 0) else i
                        try:
                            _pdf_xe = getattr(strategy_engine, "current_data_frame", None)
                            _row_xe = _pdf_xe.iloc[_sig_idx_xe] if (_pdf_xe is not None and 0 <= _sig_idx_xe < len(_pdf_xe)) else None
                            def _gxe(_col: str) -> Optional[float]:
                                if _row_xe is None or _col not in _row_xe.index:
                                    return None
                                _v = _row_xe[_col]
                                if isinstance(_v, pd.Series):
                                    _d = _v.dropna()
                                    _v = _d.iloc[0] if not _d.empty else None
                                if _v is None:
                                    return None
                                try:
                                    _f = float(_v)
                                    return _f if np.isfinite(_f) else None
                                except (TypeError, ValueError):
                                    return None
                            _xe["signal_snapshot"] = {
                                "signal_bar": int(_sig_idx_xe),
                                "signal_timestamp": data.index[_sig_idx_xe].isoformat(),
                                "signal_time_sec": int(timestamps_sec[_sig_idx_xe]),
                                "signal_open": float(open_prices[_sig_idx_xe]),
                                "signal_high": float(high_prices[_sig_idx_xe]),
                                "signal_low": float(low_prices[_sig_idx_xe]),
                                "signal_close": float(close_prices[_sig_idx_xe]),
                                "macd_3d_line": _gxe("ind_lmr_macd_upper_line"),
                                "macd_3d_signal": _gxe("ind_lmr_macd_upper_signal"),
                                "macd_3d_hist": _gxe("ind_lmr_macd_upper_hist"),
                                "macd_1d_line": _gxe("ind_lmr_macd_lower_line"),
                                "macd_1d_signal": _gxe("ind_lmr_macd_lower_signal"),
                                "macd_1d_hist": _gxe("ind_lmr_macd_lower_hist"),
                                "macd_ok": _gxe("ind_lmr_macd_ok"),
                                "rsi_1h_value": _gxe("ind_lmr_rsi_fast_value"),
                                "rsi_1h_ma": _gxe("ind_lmr_rsi_fast_ma"),
                                "rsi_1d_value": _gxe("ind_lmr_rsi_slow_value") if _gxe("ind_lmr_rsi_slow_value") is not None else _gxe("ind_lmr_rsi_value"),
                                "rsi_1d_ma": _gxe("ind_lmr_rsi_slow_ma") if _gxe("ind_lmr_rsi_slow_ma") is not None else _gxe("ind_lmr_rsi_ma"),
                                "rsi_ma_ok": _gxe("ind_lmr_rsi_ma_ok"),
                                "rsi_cross_ok": _gxe("ind_lmr_rsi_cross_ok"),
                                "rsi_cross_shade_on": _gxe("ind_lmr_rsi_cross_shade_on"),
                                "lmr_gate": _gxe("ind_lmr_gate"),
                                "zone_on": _gxe("ind_zzfetqe_zone_on") if _gxe("ind_zzfetqe_zone_on") is not None else _gxe("ind_zzfetq_zone_on"),
                                "ll_gate_level": _gxe("ind_zzfetqe_ll_gate_level") if _gxe("ind_zzfetqe_ll_gate_level") is not None else _gxe("ind_zzfetq_ll_gate_level"),
                                "ema_stack_ok": _gxe("ind_zzfetqe_ema_stack_ok"),
                                "ema_50": _gxe("ind_zzfetqe_ema_50"),
                                "ema_100": _gxe("ind_zzfetqe_ema_100"),
                                "ema_200": _gxe("ind_zzfetqe_ema_200"),
                            }
                        except Exception:
                            _xe["signal_snapshot"] = None
                    trade_points.append(_xe)
                for _xx in extra_exits_bar:
                    trade_points.append(_xx)
                
                # ✅ SPLIT-TP1 — وسم شمعة الجني المقسم (إن لم تكن شمعة دخول/ختام
                # — للدخول والختام الأولوية): علامة PARTIAL_EXIT على الشارت
                if split_exits_bar and not entering_trade and not exiting_trade:
                    _sp0 = split_exits_bar[0]
                    visual_candle.trade_action = (
                        f"PARTIAL_EXIT_{current_state}" if current_state != 'NEUTRAL'
                        else "PARTIAL_EXIT")
                    visual_candle.trade_id = _sp0.get("trade_id")
                    visual_candle.trade_price = float(_sp0.get("price") or 0.0)
                    visual_candle.trade_size = float(_sp0.get("position_size") or 0.0)
                    visual_candle.pnl = float(sum(
                        p.get("pnl") or 0.0 for p in split_exits_bar))
                    visual_candle.pnl_percentage = float(
                        _sp0.get("pnl_percentage") or 0.0)
                
                visual_candles.append(visual_candle)
                _visual_emitted_indices.add(i)
                t_visual += time.perf_counter() - t0
                t_loop += time.perf_counter() - t_loop_start

        # ✅ SMART-VISUAL-WINDOW1: ترتيب visual_candles زمنياً بعد الإدراج الخلفي لنافذة -120 شمعة (O(N log N) سريع جداً)
        if _visual_backfilled_any and len(visual_candles) > 1:
            visual_candles.sort(key=lambda _vc: _vc.timestamp)

        # إغلاق في نهاية البيانات
        if current_state != 'NEUTRAL' and trade_id:
            exit_price = data['close'].iloc[-1]
            exit_reason = "End of Data"
            
            if current_state == 'LONG':
                pnl = (exit_price - entry_price) * position_size
            else:
                pnl = (entry_price - exit_price) * position_size
            pnl_gross = pnl
            
            initial_investment = entry_price * position_size
            pnl_percentage = (pnl / initial_investment) * 100 if initial_investment != 0 else 0
            
            net_pnl_closed = self._close_trade_logic(trades, trade_id, exit_price, data.index[-1], exit_reason, pnl, pnl_percentage, config)
            account_balance += net_pnl_closed
            cumulative_pnl += net_pnl_closed
            pnl = net_pnl_closed
            pnl_percentage = (net_pnl_closed / initial_investment) * 100 if initial_investment != 0 else 0
            equity_curve.append(account_balance)
            
            # ✅ SPLIT-TP1 — مصالحة عرض الإجمالي (للعرض فقط — الرصيد صحيح):
            # نقطة/شمعة الختام عند نهاية البيانات تعرض pnl الإجمالي وتبقي
            # position_size = المتبقي المُغلق (اتساقاً مع نقاط الجني)
            _sp_tot_eod = _split_tp_display_totals(trade_id)
            if _sp_tot_eod:
                pnl = _sp_tot_eod[0]
                pnl_gross = _sp_tot_eod[0]
                pnl_percentage = _sp_tot_eod[1]
            split_tp_pending = []  # ✅ SPLIT-TP1 — الختام
            
            # تحديث آخر شمعة بالبيانات
            if visual_candles:
                last_candle = visual_candles[-1]
                last_candle.trade_action = f"EXIT_{current_state}"
                last_candle.trade_id = trade_id
                last_candle.trade_price = float(exit_price)
                last_candle.pnl = float(pnl)
                last_candle.pnl_percentage = float(pnl_percentage)
                last_candle.account_balance = account_balance
                last_candle.cumulative_pnl = cumulative_pnl
                
                # إضافة نقطة خروج للنهاية
                _delta_eod = float(exit_price) - float(entry_price) if entry_price else 0.0
                _delta_pct_eod = (_delta_eod / float(entry_price) * 100.0) if entry_price else 0.0
                _sign_eod = 1.0 if current_state.lower() == 'long' else -1.0
                # ✅ الجولة 13 (عقد الدقة): price_delta_pct موقّعة بالاتجاه وresult_pct = نفسها
                _delta_pct_eod_signed = _delta_pct_eod * _sign_eod
                trade_points.append({
                    "timestamp": data.index[-1],
                    "type": "exit",
                    "trade_id": trade_id,
                    "price": float(exit_price),
                    "exit_price": float(exit_price),
                    "exit_reason": "End of Data",
                    "pnl": float(pnl),
                    "pnl_percentage": float(pnl_percentage),
                    "entry_price": float(entry_price),
                    "position_size": float(position_size),
                    "position_type": current_state.lower(),
                    "holding_period": (data.index[-1] - entry_time).total_seconds() / 3600 if entry_time else 0,
                    "account_balance_before": account_balance - pnl,
                    "account_balance_after": account_balance,
                    "cumulative_pnl": cumulative_pnl,
                    # ✅ الجولة 13 (Zero-Fee): DEPRECATED — ثابت 0.0 دائماً
                    "commission": 0.0,
                    "stop_loss": float(sl_price),
                    "take_profit": float(tp_price),
                    # ✅ الجولة 12: الشفافية الحسابية الكاملة
                    # ✅ الجولة 13 (عقد الدقة): price_delta_pct موقّعة بالاتجاه وresult_pct = نفسها
                    "price_delta": _delta_eod,
                    "price_delta_pct": _delta_pct_eod_signed,
                    "direction": current_state.lower(),
                    "result_pct": _delta_pct_eod_signed,
                    "pnl_gross": float(pnl_gross),
                    "fill_entry": fill_model_str,
                    "fill_exit": fill_model_str,
                    # ✅ الجولة 12 (بند 5-ب.3): رمز النقطة
                    "symbol": symbol,
                })

        # ✅ R55 — إغلاق المراكز الإضافية في نهاية البيانات (نفس سعر آخر إغلاق)
        if extra_positions:
            _eod_price = data['close'].iloc[-1]
            _eod_time = data.index[-1]
            for _xp in list(extra_positions):
                _x_size = _xp['position_size']
                if _xp['direction'] == 'LONG':
                    _x_pnl = (_eod_price - _xp['entry_price']) * _x_size
                else:
                    _x_pnl = (_xp['entry_price'] - _eod_price) * _x_size
                _x_inv = _xp['entry_price'] * _x_size
                _x_pct = (_x_pnl / _x_inv) * 100 if _x_inv else 0
                _net_x = self._close_trade_logic(
                    trades, _xp['trade_id'], _eod_price, _eod_time,
                    "End of Data", _x_pnl, _x_pct, config,
                )
                account_balance += _net_x
                cumulative_pnl += _net_x
                equity_curve.append(account_balance)
                # ✅ SPLIT-TP1 — مصالحة إجمالي الجني المقسم (للعرض فقط)
                _sx_tot_e = _split_tp_display_totals(_xp['trade_id'])
                if _sx_tot_e:
                    _net_x, _x_pct = _sx_tot_e[0], _sx_tot_e[1]
                trade_points.append({
                    "timestamp": _eod_time,
                    "type": "exit",
                    "trade_id": _xp['trade_id'],
                    "price": float(_eod_price),
                    "exit_price": float(_eod_price),
                    "exit_reason": "End of Data",
                    "pnl": float(_net_x),
                    "pnl_percentage": float(_x_pct),
                    "entry_price": float(_xp['entry_price']),
                    "position_size": float(_x_size),
                    "position_type": _xp['direction'].lower(),
                    "stop_loss": float(_xp['sl_price']) if _xp['sl_price'] else None,
                    "take_profit": float(_xp['tp_price']) if _xp['tp_price'] else None,
                    "commission": 0.0,
                    "fill_entry": fill_model_str,
                    "fill_exit": fill_model_str,
                    "direction": _xp['direction'].lower(),
                    "symbol": symbol,
                    "position_kind": _xp.get('position_kind', 'additional'),
                })
                extra_positions.remove(_xp)

        # ✅ R58 — أرضية الواقع المالي (ختامية): إغلاق نهاية البيانات قد يترك
        # الرصيد سالباً حسابياً بعد خسائر متزامنة — لا يمكن للحساب أن يخسر أكثر
        # من رأس ماله: نثبّته عند صفر ونقطع منحنى الرصيد عند الصفر
        # (الخسارة القصوى الممكنة = -100% مهما كانت الأحجام أو التزامن).
        if account_balance < 0:
            account_blown = True
            _liquidation_truncated = -account_balance
            account_balance = 0.0
        if account_blown:
            equity_curve[:] = [max(0.0, float(v)) for v in equity_curve]

        # ✅ TRAIL-RECLAIM-AUTOBUY1 — حفظ بيانات رسم خطوط التريلينق ونقاط الشراء المباشر لهذا الرمز
        if _tr_reclaim_on:
            if _tr_reclaim_active_idx is not None and _tr_reclaim_lines[_tr_reclaim_active_idx]["status"] == "active" and len(timestamps_sec) > 0:
                _tr_reclaim_lines[_tr_reclaim_active_idx]["end_bar"] = len(timestamps_sec) - 1
                _tr_reclaim_lines[_tr_reclaim_active_idx]["end_time"] = int(timestamps_sec[-1])
            _tr_draw_map = getattr(self, "_tr_reclaim_drawings_by_symbol", None)
            if not isinstance(_tr_draw_map, dict):
                _tr_draw_map = {}
                self._tr_reclaim_drawings_by_symbol = _tr_draw_map
            _tr_draw_map[symbol] = {
                "enabled": _tr_reclaim_on,
                "bars_required": _tr_exec_needed,
                "auto_buy_enabled": _tr_auto_buy_on,
                "cycle_sizing_enabled": _tr_cycle_sizing_on,
                "initial_usd": _tr_cycle_init_usd,
                "boosted_usd": _tr_cycle_boost_usd,
                # ✅ EXEC-1M — صدى وضع الاسترداد على فريم التنفيذ
                "exec_ltf_enabled": bool(_tr_exec_green),
                "exec_ltf_timeframe": (_exec1m_label if _tr_exec_green else None),
                "exec_ltf_green_required": bool(_tr_exec_green),
                "exec_ltf_bars_required": (int(_tr_exec_needed) if _tr_exec_green else None),
                "exec_ltf_fill": ("close_of_confirming_candle" if _tr_exec_green else "next_open"),
                "lines": _tr_reclaim_lines,
                "auto_buy_markers": _tr_auto_buy_markers,
                "stats": dict(_tr_gate_stats),
            }

        return trades, equity_curve, visual_candles, trade_points


    def _build_risk_echo(self, config: BacktestConfig, trades: List[Trade]) -> Dict[str, Any]:
        """✅ R55 — صدى سياسة المخاطر المطبّقة فعلاً (نفس منطق المحاكاة حرفياً).

        يُبنى من الكونفيق النظيف: الحقول غير المُرسلة = null = معطّلة،
        SL=0/100 = تعطيل، ✅ TP3-SLTRAIL1: التريلينق يُلغي التيبي الكامل فقط
        والستوب الحامي يتعايش معه (نفس منطق المحاكاة الجديد حرفيًا)، والسقف
        الرقمي max_positions يُطبَّق في المحركين. يُحقن في math_audit ليصل
        للفرونت والمكتبة — انتهى عصر الافتراضات المخفية (5/10/2 غصباً).
        """
        _sl = config.stop_loss_percent
        _tp = config.take_profit_percent
        _tr = config.trailing_stop_percent
        sl_active = _sl is not None and 0.0 < float(_sl) < 100.0
        tp_active = _tp is not None and float(_tp) > 0.0
        trail_active = _tr is not None and float(_tr) > 0.0
        # ✅ TP3-SLTRAIL1 — نفس منطق المحاكاة حرفيًا: التيبي الكامل فقط يُلغى.
        if trail_active:
            tp_active = False
        # أقصى تزامن ملحوظ من فترات الصفقات المتداخلة (إن وُجدت)
        _max_open = 0
        try:
            _events = []
            for tr in trades:
                _events.append((tr.entry_time, 1))
                if tr.exit_time is not None:
                    _events.append((tr.exit_time, -1))
            _events.sort(key=lambda e: (e[0] is None, e[0]))
            _cur = 0
            for _, d in _events:
                _cur += d
                if _cur > _max_open:
                    _max_open = _cur
        except Exception:  # noqa: BLE001 — الإحصاء غير حرج
            _max_open = 0
        return {
            "stop_loss_percent": float(_sl) if _sl is not None else None,
            "stop_loss_active": bool(sl_active),
            "take_profit_percent": float(_tp) if _tp is not None else None,
            "take_profit_active": bool(tp_active),
            "trailing_stop_percent": float(_tr) if _tr is not None else None,
            "trailing_active": bool(trail_active),
            # ✅ TRAILMODE1 — نفس صدى المحاكاة (None = التاريخي peak_pct)
            "trailing_stop_mode": _trail_stop_mode(config),
            "trailing_stop_semantics": (
                "TRAILMODE1-rise_pct: خط التريلينق = القمة − نسبة%×(القمة−الدخول) — "
                "النزول من إجمالي الارتفاع من سعر الشراء إلى القمة"
                if _trail_stop_mode(config) == "rise_pct" else
                "TRAILMODE1-peak_pct (التاريخي): خط التريلينق = القمة×(1−نسبة%) — "
                "النزول من أعلى قمة سعرية نفسها"),
            # ✅ TP3-SLTRAIL1 — نفس منطق المحاكاة: صادق فقط بلا ستوب مُرسل.
            "trailing_cancels_sl_tp": bool(trail_active and not sl_active),
            "trailing_cancels_tp": bool(trail_active),
            "sl_trailing_coexist": bool(trail_active and sl_active),
            "sl_trailing_semantics": (
                "TP3-SLTRAIL1: الستوب الحامي قاع صلب يعمل مع التريلينق — "
                "الأولوية داخل الشمعة: (1) لمسة الستوب تُغلق الكمية كاملة "
                "عند سعر الستوب ثم (2) إغلاق التريلينق (هبوط النسبة من "
                "أعلى قمة) ثم (3) الجني المقسم"
                if (trail_active and sl_active) else None),
            "max_positions_requested": int(config.max_positions) if config.max_positions is not None else None,
            "max_concurrent_applied": (
                _multi_position_compounding_enabled(config)
                if _multi_position_compounding_enabled(config) is not None
                else (
                    1 if _compounding_enabled(config)
                    else (int(config.max_positions) if (config.max_positions or 0) > 1 else 1)
                )
            ),
            "max_open_positions_observed": int(_max_open),
            "additional_positions_trades": sum(
                1 for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)
                and tr.metadata.get("position_kind") == "additional"
            ),
            # ✅ R58 — شفافية الحجم والتصفية (نهاية عصر الالتباس 1% ↔ 100%):
            # ما استلمه المحرك، وما طبّقه فعلاً ككسر من الرصيد، وهل صُفّي الحساب.
            "position_sizing_mode": str(getattr(config, "position_sizing", "") or ""),
            "position_size_percent_input": (
                float(config.position_size_percent)
                if config.position_size_percent is not None else None
            ),
            "position_fraction_applied": _resolve_risk_fraction(config),
            # ✅ R70FIX12 — صدى وضع المبلغ الثابت (يصل للفرونت والمكتبة):
            # غياب الوضع ⇒ الحقلان null/False (خامل بت-بت)، والعدّاد
            # يوسم الدخولات التي قُيَّدت بالرصيد المتاح عند النقص فقط.
            "position_size_usd": _fixed_usd_amount_f12(config),
            "fixed_usd_active": _fixed_usd_amount_f12(config) is not None,
            "fixed_usd_clamped_entries": sum(
                1 for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)
                and (tr.metadata or {}).get("fixed_usd_clamped")
            ),
            "position_size_semantics": (
                (
                    f"R70FIX12: كل دخول = {_fixed_usd_amount_f12(config):g}$ ثابت بلا تراكم "
                    "(لا يتبع الرصيد)؛ مقيد بالرصيد المتاح عند النقص — "
                    "fixed_usd_clamped_entries يعدّ الدخولات المُقيَّدة"
                    if _fixed_usd_amount_f12(config) is not None
                    else None
                )
                or (
                    f"R62: كل مركز جديد = الرصيد الجاري ÷ {_multi_position_compounding_enabled(config)} "
                    "+ حتى N مراكز متزامنة (الحجم يتجدد بعد كل إقفال)"
                    if _multi_position_compounding_enabled(config) is not None
                    else None
                )
                or (
                    "R60: compounding ⇒ 100% من الرصيد الجاري في كل صفقة + مركز واحد فقط"
                    if _compounding_enabled(config)
                    else "R58: percentage ⇒ نسبة مئوية (1 = 1%)؛ غير ذلك كسر تاريخي (1.0 = 100%)"
                )
            ),
            # ✅ R60 — صدى وضع التراكم في effective_config (يصل للفرونت والمكتبة)
            "compounding": _compounding_enabled(config),
            # ✅ R62 — صدى وضع المراكز المتعددة التراكمية (يصل للفرونت والمكتبة)
            "multi_position_compounding": _multi_position_compounding_enabled(config) is not None,
            "multi_position_slots": _multi_position_compounding_enabled(config),
            "account_liquidated": any(
                (tr.exit_reason or "").startswith("Liquidation") for tr in trades
            ),
            # ✅ SPLIT-TP1 — صدى الجني المقسم في effective_config (يصل للفرونت
            # والمكتبة) — غياب الحقل ⇒ الميزة معطلة (السلوك التاريخي بت-بت)
            "take_profit_splits": (
                [{"gain_percent": float(l["gain"]), "size_percent": float(l["size_pct"])}
                 for l in _normalize_split_tp_levels(config)]
                if _normalize_split_tp_levels(config) else None),
            "split_tp_active": bool(_normalize_split_tp_levels(config)),
            "split_tp_total_size_percent": (
                float(sum(l["size_pct"] for l in _normalize_split_tp_levels(config)))
                if _normalize_split_tp_levels(config) else None),
            "split_tp_trades": sum(
                1 for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)
                and (tr.metadata or {}).get("split_tp")),
            "split_tp_partial_exits": sum(
                len((tr.metadata or {}).get("split_tp", {}).get("events") or [])
                for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)),
            # ✅ SPLIT-ZZ1 — صدى الخروج المقسم بانعكاس الهيكل في effective_config
            # (يصل للفرونت والمكتبة) — غياب الحقل ⇒ الميزة معطلة (بت-بت)
            "structure_split_exits": (
                [{"resolution": str(r["resolution"]), "length": int(r["length"]),
                  "size_percent": float(r["size_pct"]),
                  **({"name": str(r["name"])} if r.get("name") else {})}
                 for r in _normalize_structure_split_rules(config)]
                if _normalize_structure_split_rules(config) else None),
            "structure_split_active": bool(_normalize_structure_split_rules(config)),
            "structure_split_total_size_percent": (
                float(sum(r["size_pct"] for r in _normalize_structure_split_rules(config)))
                if _normalize_structure_split_rules(config) else None),
            "structure_split_trades": sum(
                1 for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)
                and (tr.metadata or {}).get("structure_split")),
            "structure_split_partial_exits": sum(
                len((tr.metadata or {}).get("structure_split", {}).get("events") or [])
                for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)),
            # ✅ R9-DCA — صدى تعزيزات الشراء عند الهبوط في effective_config
            # (يصل للفرونت والمكتبة) — غياب الحقل ⇒ الميزة معطلة (بت-بت)
            "dca_rebuy_drops_pct": (
                [float(d) for d in _normalize_dca_rebuy_drops(config)]
                if _normalize_dca_rebuy_drops(config) else None),
            "dca_rebuy_active": bool(_normalize_dca_rebuy_drops(config)),
            "dca_rebuy_trades": sum(
                1 for tr in trades
                if isinstance(getattr(tr, "metadata", None), dict)
                and (tr.metadata or {}).get("position_kind") == "dca_rebuy"),
            "dca_rebuy_semantics": (
                "R9-DCA: لمس اللمّة تحت (الدخول الأول × (1−drop%)) يفتح شراءً"
                " تعزيزياً بنفس القيمة الاسمية USD للشراء الأول (1:1:1 — عقد"
                " ج41)؛ كل تعزيز مركز مستقل بإدارة كاملة (جني مقسم + تريلينق"
                " خاصة به) يُدار من شمعة إطلاقه، وإشارة الخروج تغلق الجميع"
                if _normalize_dca_rebuy_drops(config) else None),
        }

    def _convert_to_serializable(self, obj):
        """تحويل الكائنات إلى صيغة قابلة للتسلسل (لـ JSON)"""
        import numpy as np
        import pandas as pd
        from datetime import datetime
        
        if isinstance(obj, (np.float32, np.float64)):
            return float(obj)
        elif isinstance(obj, (np.int32, np.int64)):
            return int(obj)
        elif isinstance(obj, np.ndarray):
            return [self._convert_to_serializable(x) for x in obj.tolist()]
        elif isinstance(obj, pd.Timestamp):
            return obj.isoformat()
        elif isinstance(obj, datetime):
            return obj.isoformat()
        elif isinstance(obj, dict):
            return {k: self._convert_to_serializable(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._convert_to_serializable(x) for x in obj]
        elif pd.isna(obj):  # للتعامل مع NaN
            return None
        else:
            return obj



    def _close_trade_logic(self, trades: List[Trade], trade_id: str, exit_price: float, 
                          exit_time: datetime, reason: str, pnl: float, pnl_percentage: float,
                          config: Optional[BacktestConfig] = None) -> float:
        """دالة مساعدة لتحديث بيانات الصفقة عند الإغلاق.

        ✅ الجولة 13 — إبادة العمولة (حرفياً):
        كود تطبيق commission/slippage مُمسوح بالكامل — لا فرع شرطي، لا fallback
        في التواقيع، لا افتراض مخفي. الحساب صافٍ بالبنية نفسها:
            pnl == (exit_price − entry_price) × units × (long? +1 : −1)
        تُعيد دائماً الـ pnl الخام كما هو (لا خصم إطلاقاً).
        """
        net_pnl = pnl
        for trade in trades:
            if trade.id == trade_id and trade.exit_time is None:
                trade.exit_time = exit_time
                trade.exit_price = exit_price
                trade.exit_reason = reason
                # ✅ الجولة 13: الربح صافٍ بالبنية — لا خصم أي رسوم إطلاقاً
                trade.pnl = pnl
                trade.pnl_percentage = pnl_percentage

                # ✅ الجولة 13: أعمدة الشفافية الحسابية الكاملة
                # (الصيغة الموحدة الموثقة — بلا أي تقريب، float64 كاملة)
                fill_m = str(getattr(config, "fill_model", "next_open") or "next_open") if config else "next_open"
                _sign_tr = 1.0 if trade.position_type == 'long' else -1.0
                _delta_tr = float(exit_price) - float(trade.entry_price)
                trade.price_delta = _delta_tr
                # ✅ الجولة 13 (الصيغة الموحدة): price_delta_pct موقّعة بالاتجاه
                trade.price_delta_pct = (_delta_tr / float(trade.entry_price) * 100.0 * _sign_tr) if trade.entry_price else 0.0
                trade.direction = 'long' if _sign_tr > 0 else 'short'
                # ✅ الجولة 13: result_pct = price_delta_pct (نفس القيمة بلا اختلاف)
                trade.result_pct = trade.price_delta_pct
                trade.pnl_gross = _delta_tr * float(trade.position_size) * _sign_tr
                trade.fill_entry = fill_m
                trade.fill_exit = fill_m

                # ==============================================================
                # ✅ SPLIT-TP1 + ✅ SPLIT-ZZ1 — مصالحة الجني الجزئي (جوهر
                # المحاسبة): pnl الصفقة = الختامي (المتبقي) + إجمالي الجني
                # الجزئي المحقق (مستويات الجني المقسم +/أو بيع انعكاس الهيكل).
                # إعادة الحساب بالصيغة الموحدة (Δ×كمية) غير صالحة للصفقات
                # المجزأة (أسعار جني مختلفة) ⇒ pnl_gross = pnl بالضبط.
                # pnl_percentage على الكمية الأصلية (الاستثمار الحقيقي).
                # (غياب المفتاحين معاً = السلوك التاريخي بت-بت بالضبط.)
                # ==============================================================
                _md_tr = trade.metadata if isinstance(trade.metadata, dict) else {}
                _st_tp = _md_tr.get("split_tp")
                _st_zz = _md_tr.get("structure_split")
                _has_tp = bool(_st_tp and _st_tp.get("events"))
                _has_zz = bool(_st_zz and _st_zz.get("events"))
                if _has_tp or _has_zz:
                    _realized_part = 0.0
                    _n_partials = 0
                    if _has_tp:
                        _realized_part += float(_st_tp.get("realized_pnl") or 0.0)
                        _n_partials += len(_st_tp.get("events") or [])
                    if _has_zz:
                        _realized_part += float(_st_zz.get("realized_pnl") or 0.0)
                        _n_partials += len(_st_zz.get("events") or [])
                    _orig_size_part = float(
                        ((_st_tp or {}).get("original_size")
                         or (_st_zz or {}).get("original_size")
                         or trade.position_size or 0.0))
                    trade.pnl = float(pnl) + _realized_part
                    _inv_total_part = float(trade.entry_price) * _orig_size_part
                    trade.pnl_percentage = (
                        (trade.pnl / _inv_total_part * 100.0)
                        if _inv_total_part else 0.0)
                    trade.pnl_gross = trade.pnl  # الإجمالي بالضبط (لا إعادة صيغة)
                    trade.partial_exits = list(
                        ((_st_tp or {}).get("events") or [])) + list(
                        ((_st_zz or {}).get("events") or []))
                    if (not str(reason or "").startswith("Split")) and (
                            not str(reason or "").startswith("Structure")) and (
                            not str(reason or "").startswith("End of Data")):
                        trade.exit_reason = (
                            f"{reason} (+{_n_partials} "
                            "جني مقسم)")
                    trade.metadata["split_tp_summary"] = {
                        "levels_executed": _n_partials,
                        "realized_pnl_splits": _realized_part,
                        "realized_pnl_gain_levels": (
                            float(_st_tp.get("realized_pnl") or 0.0)
                            if _has_tp else 0.0),
                        "realized_pnl_structure_reversals": (
                            float(_st_zz.get("realized_pnl") or 0.0)
                            if _has_zz else 0.0),
                        "original_size": _orig_size_part,
                        "remaining_closed_pnl": float(pnl),
                    }
                break
        return net_pnl






    def _update_capital(self, trades: List[Trade], initial_capital: float) -> float:
        """دالة مساعدة لحساب رأس المال الحالي بناءً على جميع الصفقات المغلقة"""
        current_capital = initial_capital
        for trade in trades:
            # نجمع الربح/الخسارة من الصفقات المغلقة فقط
            if trade.exit_time is not None and trade.pnl is not None:
                current_capital += trade.pnl
        return current_capital











    @staticmethod
    def _capital_deployed_stats(trades: List[Trade]) -> Dict[str, Any]:
        """✅ R74 — إحصاءات رأس المال المُنشر فعلاً (أساس النسبة الدقيق).

        أحداث فتح/إغلاق الصفقات تُرتب زمنياً (الإغلاق قبل الفتح داخل نفس
        اللحظة — نفس دلالات بوابة التزامن في المحرك: المركز الذي أُغلق في
        الشمعة يحرر رأسه قبل فتح مركز جديد فيها)، والمجموع الجاري لأحجام
        الصفقات المفتوحة يعطي:
          • peak_deployed_usd  — أقصى رأس مال دخل صفقات في نفس اللحظة
            (رأس المال العامل الحقيقي — «المبلغ الذي تداول فعلاً»). الصفقة
            غير المغلقة (إن وجدت) تُحسب منشورة حتى نهاية البيانات.
          • total_invested_usd — مجموع مبالغ الدخول عبر كل الصفقات
            (إجمالي المبالغ التي دخلت في الصفقات — ليس رأس مال محجوزاً).
        """
        events: List[Tuple[float, int, float]] = []
        total_invested = 0.0
        sized_trades = 0
        for tr in trades:
            try:
                if tr.entry_time is None or tr.entry_price is None or tr.position_size is None:
                    continue
                invested = abs(float(tr.entry_price) * float(tr.position_size))
                if invested <= 0:
                    continue
                sized_trades += 1
                total_invested += invested
                try:
                    t_in = float(tr.entry_time.timestamp())
                except (TypeError, ValueError, OSError):
                    t_in = 0.0
                events.append((t_in, 1, invested))
                if tr.exit_time is not None:
                    try:
                        t_out = float(tr.exit_time.timestamp())
                    except (TypeError, ValueError, OSError):
                        t_out = t_in
                else:
                    t_out = float("inf")
                events.append((t_out, 0, -invested))
            except Exception:  # noqa: BLE001 — إحصاء عرَضي لا يكسر النتيجة
                continue
        events.sort(key=lambda e: (e[0], e[1]))
        running = 0.0
        peak = 0.0
        for _t, _phase, delta in events:
            running += delta
            if running > peak:
                peak = running
        return {
            "peak_deployed_usd": round(peak, 6),
            "total_invested_usd": round(total_invested, 6),
            "sized_trades": sized_trades,
        }

    async def _create_backtest_result(
        self,
        config: BacktestConfig,
        trades: List[Trade],
        equity_curve: List[float],
        visual_candles: List[VisualCandle],
        trade_points: List[Dict[str, Any]],        
        execution_start: datetime
    ) -> BacktestResult:
        """إنشاء كائن النتيجة النهائية وحساب المقاييس"""
        import uuid
        from datetime import datetime
        from typing import Dict
        
        # 1. استخدام حاسبة المقاييس
        metrics = self.metrics_calculator.calculate(trades, config.initial_capital)
        
        execution_time = (datetime.utcnow() - execution_start).total_seconds()
        
        # 2. حساب القيم الأساسية
        final_capital = equity_curve[-1] if equity_curve else config.initial_capital
        total_pnl = final_capital - config.initial_capital
        total_pnl_percent = (total_pnl / config.initial_capital * 100) if config.initial_capital > 0 else 0

        # ✅ R74 — أساس النسبة الدقيق (طلب صاحب القرار — الجلسة الختامية):
        # «الرصيد الذي ما دخل صفقات قط (بلا إشارات له) لا يجوز أن يُخفّف
        # النسبة» — مثاله: حساب 1000$ وصفقة 500$ ⇒ الربح ÷ 500 لا ÷ 1000.
        # الأساس الجديد = أقصى رأس مال دخل صفقات متزامنة (peak deployed)
        # **بسقف رأس المال الابتدائي**: إن كان الذروة أصغر من الحساب فالخامل
        # (الفرق) استُبعد والنسبة على العامل فقط؛ وإن بلغ الذروة الحساب أو
        # تجاوزه (أوضاع التراكم الكاملة) فالأساس = initial بت-بت — أرقام
        # الأبطال التاريخية (#10000010: ‎+804.77%) محفوظة حرفياً. القيمة
        # القديمة تبقى مرجعاً صريحاً في total_pnl_percent_on_initial، وكل
        # الأرقام موثقة في math_audit.capital_deployed.
        total_pnl_percent_on_initial = total_pnl_percent
        cap_dep = self._capital_deployed_stats(trades)
        peak_deployed = float(cap_dep.get("peak_deployed_usd") or 0.0)
        # ✅ R74 — السقف عند رأس المال الابتدائي: الأرباح المعاد نشرها ليست
        # «مالاً خاملاً» بل عوائد معاد استثمارها — لا تدخل في الأساس أبداً.
        deployed_basis_r74 = (
            min(peak_deployed, float(config.initial_capital))
            if peak_deployed > 0 else 0.0
        )
        if deployed_basis_r74 > 0:
            total_pnl_percent = (total_pnl / deployed_basis_r74 * 100.0)
        capital_deployed_view: Dict[str, Any] = {
            **cap_dep,
            "initial_capital_usd": float(config.initial_capital),
            "percent_basis_usd": round(deployed_basis_r74, 6),
            "idle_capital_usd": round(
                max(0.0, float(config.initial_capital) - min(peak_deployed, float(config.initial_capital))), 6
            ),
            "percent_basis": (
                "min(peak_deployed_usd, initial_capital) — R74"
                if deployed_basis_r74 > 0 else "initial_capital (لا صفقات بحجم > 0)"
            ),
        }

        # ✅ الجولة 13 — التدقيق الحسابي الذاتي (math_audit) بعقد الدقة المتناهية:
        # الصيغة الصافية (بلا أي إشارة إلى commission/slippage — محذوفة من النظام نهائياً):
        #     pnl == (exit_price - entry_price) * units * (long? +1 : -1)
        # التسامح المشدّد: 1e-9 (كان 0.01 فضفاضاً لنظام بلا عمولة)
        _FORMULA_TOLERANCE = 1e-9
        fees_applied = 0.0
        sum_pnl = 0.0
        max_abs_error = 0.0
        checked = 0
        audit_violations: List[Dict[str, Any]] = []
        for tr in trades:
            try:
                if tr.exit_time is None or tr.exit_price is None or tr.pnl is None:
                    continue
                checked += 1
                _sign_a = 1.0 if tr.position_type == 'long' else -1.0
                expected_a = (
                    (float(tr.exit_price) - float(tr.entry_price)) * float(tr.position_size) * _sign_a
                )
                err_a = abs(float(tr.pnl) - expected_a)
                if err_a > max_abs_error:
                    max_abs_error = err_a
                if err_a > _FORMULA_TOLERANCE and len(audit_violations) < 10:
                    audit_violations.append({
                        "trade_id": tr.id,
                        "pnl": float(tr.pnl),
                        "expected": float(expected_a),
                        "abs_error": float(err_a),
                    })
                # ✅ الجولة 13 (Zero-Fee): يبقى إثبات الشفافية — ثابت 0.0 دائماً
                fees_applied += float(tr.commission or 0.0)
                sum_pnl += float(tr.pnl)
            except Exception:
                logger.exception("math_audit: فحص صفقة فشل — تجاهل")
        total_pnl_matches = bool(abs(total_pnl - sum_pnl) <= 0.01)
        # ✅ R58 — التصفية القسرية تقطع خسائر الصفقات عند رأس المال المتاح:
        # الفرق بين مجموع pnl الخام و total_pnl المحدود هو «المقطوع» — متوقع
        # وموثق، ليس خطأ حسابياً.
        _r58_liquidated = bool(
            equity_curve and float(equity_curve[-1]) <= 0.0
        ) or any(
            (tr.exit_reason or "").startswith("Liquidation") for tr in trades
        )
        if not total_pnl_matches and not _r58_liquidated:
            logger.warning(
                "math_audit: total_pnl (%.6f) != مجموع pnl الصفقات (%.6f)",
                total_pnl, sum_pnl,
            )
        elif not total_pnl_matches and _r58_liquidated:
            logger.info(
                "math_audit: تباقط تصفية متوقع (R58) — الرصيد ثُبّت عند صفر "
                "والمقطوع %.6f موثق في liquidation_truncated",
                sum_pnl - total_pnl,
            )

        # ✅ R77 (عقد التقرير الكامل — «التقرير يصف كل شيء»): صدى بوابة الزخم
        # (قسم osc كاملاً من محرك كموميه الزخم الاولى) إلى summary.math_audit.
        # momentum_gate: {counts: {خام، نهائي، ممنوع}، warmup_neutral_bars،
        # instances[] بحالات كل نسخة، warnings/warning_codes/warnings_v2،
        # base_tf + time_source + n/input_rows + mode} — عقد
        # FRONTEND-AGENT-BRIEF-QMOM1 §3ب (بطاقات بوابة الزخم في شاشة النتائج).
        # القناة: _simulate_with_strategy يلتقط indicator_sections من محرك
        # الاستراتيجية (لكل رمز) ويخزنها على المحرك هنا تقرأها النتيجة —
        # بلا أي تغيير تواقيع/عقود قائمة.
        _mom_osc_echo = None
        try:
            _by_sym = getattr(self, "_r77_osc_echo_by_symbol", None) or {}
            _secs = [(s, v) for s, v in _by_sym.items() if v]
            if len(_secs) == 1:
                _mom_osc_echo = (_secs[0][1] or {}).get("osc") or None
            elif _secs:
                _mom_osc_echo = {
                    s: ((v or {}).get("osc") or None) for s, v in _by_sym.items()
                }
        except Exception:
            _mom_osc_echo = None
        if _mom_osc_echo is not None:
            try:
                logger.info(
                    "🟣 momentum gate echo: raw=%s final=%s blocked=%s warn=%s",
                    (_mom_osc_echo.get("counts") or {}).get("quantum_ema_entries"),
                    (_mom_osc_echo.get("counts") or {}).get("final_entries"),
                    (_mom_osc_echo.get("counts") or {}).get("osc_blocked_entries"),
                    _mom_osc_echo.get("warning_codes"),
                )
            except Exception:
                pass
        # ✅ B9-T100-GATE1 — رسومات الترند + نقاط الدخول المرفوضة + صدى
        # البوابة: تجميع لكل الرموز من قنوات المحرك (نفس نمط R77 تماماً —
        # بلا أي تغيير تواقيع/عقود قائمة). trend_drawings يحمل إحداثيات
        # كل خط ترند وُلد (x/t/y للطرفين + الميل + لحظة الولادة + الإحلال)
        # لكل فترة — يصل إلى chart_data.trend_lines كي يرسمه الفرونت اند.
        _trend_drawings: Optional[Dict[str, Any]] = None
        _ll_gate_drawings: Optional[Dict[str, Any]] = None
        _tr_reclaim_drawings: Optional[Dict[str, Any]] = None
        _exec_ltf_drawings: Optional[Dict[str, Any]] = None
        _structure_drawings: Optional[Dict[str, Any]] = None
        _lmr_drawings: Optional[Dict[str, Any]] = None
        _skipped_entry_points: List[Dict[str, Any]] = []
        _gate_echo: Optional[Dict[str, Any]] = None
        try:
            _trf_by_sym = getattr(self, "_trf_drawings_by_symbol", None) or {}
            _ok_sym = {s: v for s, v in _trf_by_sym.items() if v}
            if _ok_sym:
                _first = next(iter(_ok_sym.values()))
                _trend_drawings = {
                    "engine": _first.get("engine"),
                    "name": _first.get("name"),
                    "spec": _first.get("spec"),
                    "params": _first.get("params"),
                    "by_symbol": {
                        s: {
                            "lines": v.get("lines"),
                            "current": v.get("current"),
                            "events": v.get("events"),
                        }
                        for s, v in _ok_sym.items()
                    },
                }
            _sk_by_sym = getattr(self, "_gate_skipped_by_symbol", None) or {}
            # ✅ LL-BREAK-GATE1 — تجميع بيانات رسم بوابة «تجاوز أدنى قمة (LL)» لكل رمز
            _ll_by_sym = getattr(self, "_ll_gate_drawings_by_symbol", None) or {}
            # ✅ MTF-STRUCT1 — تجميع إحداثيات الزقزاق + الفيبو لكل رمز
            _st_by_sym = getattr(self, "_structure_drawings_by_symbol", None) or {}
            _st_ok = {s: v for s, v in _st_by_sym.items() if isinstance(v, dict)}
            if _st_ok:
                _st_first = next(iter(_st_ok.values()))
                _structure_drawings = {
                    "spec": "MTF-STRUCT1",
                    "engine": _st_first.get("engine"),
                    "structure_mtf": _st_first.get("structure_mtf"),
                    "params": _st_first.get("params"),
                    "by_symbol": _st_ok,
                }
            # ✅ LMR-GATES1 — تجميع قسم بوابة MACD الحية + RSI الحية لكل رمز
            _lmr_by_sym = getattr(self, "_lmr_drawings_by_symbol", None) or {}
            _lmr_ok = {s: v for s, v in _lmr_by_sym.items() if isinstance(v, dict)}
            if _lmr_ok:
                _lmr_first = next(iter(_lmr_ok.values()))
                _lmr_drawings = {
                    "spec": "LMR-GATES1",
                    "engine": _lmr_first.get("engine"),
                    "name": _lmr_first.get("name"),
                    "strategy_ar_name": _lmr_first.get("strategy_ar_name"),
                    "htf_mode": _lmr_first.get("htf_mode"),
                    "projection": _lmr_first.get("projection"),
                    "warmup_policy": _lmr_first.get("warmup_policy"),
                    "by_symbol": _lmr_ok,
                }
            # ✅ MACD-MATRIX-RULES1 — تجميع ميتاداتا مصفوفة الـ 26 ماكد لكل رمز
            _macd_matrix_drawings: Optional[Dict[str, Any]] = None
            _mm_by_sym = getattr(self, "_macd_matrix_drawings_by_symbol", None) or {}
            _mm_ok = {s: v for s, v in _mm_by_sym.items() if isinstance(v, dict)}
            if _mm_ok:
                _mm_first = next(iter(_mm_ok.values()))
                _macd_matrix_drawings = {
                    "spec": _mm_first.get("spec"),
                    "rules_spec": _mm_first.get("rules_spec"),
                    "exported_count": _mm_first.get("exported_count"),
                    "exported_presets": _mm_first.get("exported_presets"),
                    "by_symbol": _mm_ok,
                }
            # ✅ TRAIL-RECLAIM-AUTOBUY1 — تجميع بيانات رسم التريلينق لكل رمز
            _tr_d_by_sym = getattr(self, "_tr_reclaim_drawings_by_symbol", None) or {}
            # ✅ EXEC-1M — سياق فريم التنفيذ لكل رمز (أحداث شموع الدقيقة)
            _exec1m_by_sym = getattr(self, "_exec1m_ctx_by_symbol", None) or {}
            _exec1m_ok = {
                s: v for s, v in _exec1m_by_sym.items()
                if isinstance(v, dict) and v.get("enabled")
            }
            if _exec1m_ok:
                _x_first = next(iter(_exec1m_ok.values()))
                _exec_ltf_drawings = {
                    "enabled": True,
                    "spec": "EXEC-1M",
                    "timeframe": _x_first.get("timeframe"),
                    "chart_timeframe": _x_first.get("chart_timeframe"),
                    "green_confirm_candles": _x_first.get("green_confirm_candles"),
                    "ll_mode": bool(_x_first.get("ll_mode")),
                    "entry_columns_overridden": bool(_x_first.get("entry_columns_overridden")),
                    "causality": _x_first.get("causality"),
                    "rule_ar": (
                        "الشارت على فريم الدقيقة: الفيبو والزقزاق وخط ll_high_break "
                        "محسوبة على فريم الشارت (15m) وتُرسم بإحداثياتها نفسها؛ "
                        "بوابة LL تُفتح على الدقيقة بإغلاق شمعتين خضراء متتالية "
                        "فوق الخط؛ s1/s2/s3 دخول دقيقة؛ استرداد التريلينق ودخوله "
                        "بإغلاق شمعتين خضراء فوق الخط."
                    ),
                    "by_symbol": {
                        s: {
                            "timeframe": v.get("timeframe"),
                            "chart_timeframe": v.get("chart_timeframe"),
                            "candles_exec": v.get("candles_exec"),
                            "candles_chart": v.get("candles_chart"),
                            "green_confirm_candles": v.get("green_confirm_candles"),
                            "ll_gate_1m": v.get("ll_gate_1m"),
                        }
                        for s, v in _exec1m_ok.items()
                    },
                }
            _tr_d_ok = {s: v for s, v in _tr_d_by_sym.items() if isinstance(v, dict)}
            if _tr_d_ok:
                _tr_first = next(iter(_tr_d_ok.values()))
                _tr_reclaim_drawings = {
                    "enabled": bool(_tr_first.get("enabled")),
                    "bars_required": _tr_first.get("bars_required"),
                    "require_green": bool((_tr_first.get("stats") or {}).get("require_green")),
                    "auto_buy_enabled": bool(_tr_first.get("auto_buy_enabled")),
                    "cycle_sizing_enabled": bool(_tr_first.get("cycle_sizing_enabled")),
                    "initial_usd": _tr_first.get("initial_usd"),
                    "boosted_usd": _tr_first.get("boosted_usd"),
                    "spec": "TRAIL-RECLAIM-AUTOBUY1",
                    "by_symbol": _tr_d_ok,
                }
            _ll_ok = {s: v for s, v in _ll_by_sym.items() if isinstance(v, dict)}
            if _ll_ok:
                _ll_first = next(iter(_ll_ok.values()))
                _ll_gate_drawings = {
                    "enabled": bool(_ll_first.get("enabled")),
                    "zone_mode": _ll_first.get("zone_mode"),
                    "name_ar": _ll_first.get("name_ar"),
                    "spec": _ll_first.get("spec"),
                    "params": _ll_first.get("params"),
                    # ✅ EXEC-1M — فتح البوابة على الدقيقة: أحداث فتح البوابة
                    # بشموع خضراء متتالية فوق الخط (بأوقات وأسعار شموع الدقيقة
                    # نفسها) تصل الفرونت هنا إلى جانب خطوط/مناطق/اختراقات 15m.
                    "exec_ltf_enabled": bool(_exec_ltf_drawings),
                    "exec_ltf_timeframe": (
                        _exec_ltf_drawings.get("timeframe")
                        if _exec_ltf_drawings else None),
                    "by_symbol": {
                        s: {
                            "enabled": bool(v.get("enabled")),
                            "zone_mode": v.get("zone_mode"),
                            "lines": v.get("lines") or [],
                            "zones": v.get("zones") or [],
                            "breakouts": v.get("breakouts") or [],
                            "breakouts_1m": (
                                (_exec1m_ok.get(s) or {}).get("ll_gate_1m", {}).get("breakouts") or []
                            ),
                            "current": v.get("current"),
                            "counts": v.get("counts"),
                        }
                        for s, v in _ll_ok.items()
                    },
                }
            for _s, _lst in _sk_by_sym.items():
                if isinstance(_lst, list):
                    if len(_lst) > 1000:
                        _skipped_entry_points.extend(_lst[:500] + _lst[-500:])
                    else:
                        _skipped_entry_points.extend(_lst)
            _gst_by_sym = getattr(self, "_gate_stats_by_symbol", None) or {}
            _gst_ok = {s: v for s, v in _gst_by_sym.items() if v}
            if _gst_ok:
                _gate_echo = {
                    "contract": (
                        "B9-T100-GATE1 (بوابة التنفيذ عند الدخول: لا دخول والسعر "
                        "تحت خط الترند-100 — سببية كاملة عند شمعة التنفيذ)"
                    ),
                    "by_symbol": _gst_ok,
                }
                try:
                    logger.info(
                        "B9-T100-GATE1: checked=%s blocked=%s",
                        sum(int((v or {}).get("checked") or 0) for v in _gst_ok.values()),
                        sum(int((v or {}).get("blocked") or 0) for v in _gst_ok.values()),
                    )
                except Exception:
                    pass
        except Exception:
            logger.exception("B9-T100-GATE1: فشل تجميع رسومات الترند/إحصاء البوابة — تجاهل")
            _trend_drawings = None
            _skipped_entry_points = []
            _gate_echo = None
        math_audit = {
            "checked_trades": checked,
            # ✅ الجولة 13: قيمة خام بلا تقريب (عقد الدقة المتناهية)
            "max_abs_error": float(max_abs_error),
            "formula_tolerance": _FORMULA_TOLERANCE,
            "formula": "pnl == (exit_price - entry_price) * units * (long? +1 : -1)",
            "consistent": bool(max_abs_error <= _FORMULA_TOLERANCE and total_pnl_matches and not audit_violations),
            "total_pnl": float(total_pnl),
            "trades_pnl_sum": float(sum_pnl),
            "total_pnl_matches": total_pnl_matches,
            "fees_applied": float(fees_applied),
            "violations": audit_violations,
            # ✅ الجولة 13 — تقرير الدقة: كل الحسابات float64 كاملة بلا أي تقريب
            "precision_report": {
                "formula_tolerance": _FORMULA_TOLERANCE,
                "float64": True,
                "rounded_fields": [],
            },
            # ✅ R55 — صدى سياسة المخاطر المطبّقة فعلاً + إحصاء التزامن:
            # شفافية كاملة (ما طُبّق من SL/TP/تريلينق/سقف مراكز ومن القيم)
            "risk_echo": self._build_risk_echo(config, trades),
            # ✅ R74 — أساس النسبة الجديد + إحصاءات رأس المال المُنشر
            "pnl_percent_basis": (
                "total_pnl ÷ min(peak_deployed_usd, initial_capital) × 100 — R74 "
                "(أقصى رأس مال دخل صفقات متزامنة بسقف الحساب — الخامل مستبعد)"
                if deployed_basis_r74 > 0
                else "initial_capital (لا صفقات بحجم > 0 — النسبة على الحساب)"
            ),
            "capital_deployed": capital_deployed_view,
            # ✅ R58 — أرضية الواقع المالي: هل صُفّي الحساب (رصيد ≤ 0)؟
            "account_liquidated": _r58_liquidated,
            # ✅ R58 — مقدار الخسارة المقطوعة عند التصفية (صفر إن لم تُصفَّ)
            "liquidation_truncated": (
                max(0.0, sum_pnl - total_pnl) if _r58_liquidated else 0.0
            ),
            # ✅ R77 — صدى بوابة الزخم (قسم osc كاملاً) — بطاقات بوابة الزخم
            # للفرونت: عدادات خام/نهائي/ممنوع + حياد الإحماء + حالات النسخ +
            # التحذيرات + مصدر الأزمنة/فريم القاعدة. None عند عدم وجود
            # محرك زخم في الاستراتيجية (استراتيجيات أخرى = العقد القديم بت-بت).
            "momentum_gate": _mom_osc_echo,
            # ✅ B9-T100-GATE1 — صدى بوابة التنفيذ عند الدخول (إحصاء لكل رمز:
            # active/gates/checked/blocked). None عند عدم وجود execution_gates
            # في الاستراتيجية (استراتيجيات أخرى = العقد القديم بت-بت).
            "execution_gates": _gate_echo,
        }
        
        # 3. حساب منحنى الانخفاض
        drawdown_curve = self.metrics_calculator._calculate_drawdown_curve(equity_curve)
        
        # 4. حساب الحقول الإضافية المطلوبة
        basic_metrics = self.metrics_calculator._calculate_basic_metrics(trades)
        risk_metrics = self.metrics_calculator._calculate_risk_metrics(equity_curve, drawdown_curve)
        timing_metrics = self.metrics_calculator._calculate_timing_metrics(trades)
        advanced_metrics = self.metrics_calculator._calculate_advanced_metrics(trades, equity_curve)
        
        # 5. حساب العوائد الشهرية والسنوية (مبسطة)
        monthly_returns = self._calculate_monthly_returns(equity_curve, config)
        yearly_returns = self._calculate_yearly_returns(equity_curve, config)
        
        # 6. حساب أداء الرموز
        symbols_performance = self._calculate_symbols_performance(trades, config, visual_candles)

        indicator_data = {}
        if visual_candles:
            # استخراج أسماء جميع المؤشرات من أول شمعة
            first_candle = visual_candles[0]
            for indicator_name in first_candle.indicators.keys():


                sample_val = first_candle.indicators.get(indicator_name)
                
                if isinstance(sample_val, dict):
                    continue
                timestamps_list = [float(c.timestamp.timestamp()) for c in visual_candles]

                values_list = [self._convert_to_serializable(c.indicators.get(indicator_name)) for c in visual_candles]

                indicator_data[indicator_name] = {
                    "values": values_list,            # ✅ القيم المعالجة
                    "timestamps": timestamps_list      # ✅ التواريخ المحولة لـ Float
                }
                # indicator_data[indicator_name] = {
                #     "values": [candle.indicators.get(indicator_name) for candle in visual_candles],
                #     "timestamps": [candle.timestamp for candle in visual_candles]
                # }


        # 7. إنشاء BacktestResult الكامل
        return BacktestResult(
            # ★ الحقول الأساسية
            id=str(uuid.uuid4()),
            config=config,
            execution_time_seconds=execution_time,
            timestamp=datetime.utcnow(),


            
            visual_candles=visual_candles,
            trade_points=trade_points,
            indicator_data=indicator_data,
            # ✅ B9-T100-GATE1 — رسومات الترند (إحداثيات كل خط وُلد لكل
            # فترة: x/t/y للطرفين + الميل + لحظة الولادة + الإحلال) ونقاط
            # الدخول المرفوضة بالبوابة — تصل إلى chart_data للفرونت اند.
            # None/[] عند استراتيجيات بلا trend_fractal/execution_gates (بت-بت).
            trend_drawings=_trend_drawings,
            ll_gate_drawings=_ll_gate_drawings,
            trailing_reclaim_drawings=_tr_reclaim_drawings,
            skipped_entry_points=(_skipped_entry_points or None),
            # ✅ EXEC-1M — سياق فريم التنفيذ (الشارت على الدقيقة): أحداث فتح
            # بوابة LL بشموع خضراء متتالية + إحصاءات الإسقاط السببي —
            # تصل chart_data.exec_ltf للفرونت اند. None عند غياب execution_timeframe.
            exec_ltf_drawings=_exec_ltf_drawings,
            structure_drawings=_structure_drawings,
            # ✅ LMR-GATES1 — قسم بوابة MACD الحية (3D فوق 1D) + RSI الحية
            # فوق 50 لكل رمز (صدى المعاملات + الإسقاط الحي + أحداث العبور
            # + فترات الفتح + الإحماء) — تصل chart_data.lmr_gates للفرونت.
            # None عند استراتيجيات بلا lmr_gates (بت-بت).
            lmr_drawings=_lmr_drawings,
            macd_matrix_drawings=_macd_matrix_drawings,
            # ★ الأداء العام
            initial_capital=config.initial_capital,
            final_capital=final_capital,
            total_pnl=total_pnl,
            total_pnl_percent=total_pnl_percent,  # ★ الاسم الصحيح من schemas.py — ✅ R74: على رأس المال المُنشر فعلاً (بسقف الحساب)
            total_pnl_percent_on_initial=total_pnl_percent_on_initial,  # ✅ R74 — الأساس القديم مرجعاً
            capital_deployed=capital_deployed_view,  # ✅ R74 — الذروة/الإجمالي/الخامل
            annual_return_percent=metrics.get('annual_return_percent', 0.0),
            
            # ★ العائد المعدل بالمخاطرة
            sharpe_ratio=metrics.get('sharpe_ratio', 0.0),
            sortino_ratio=metrics.get('sortino_ratio', 0.0),
            calmar_ratio=metrics.get('calmar_ratio', 0.0),
            
            # ★ المقاييس الأساسية
            total_trades=len(trades),
            winning_trades=basic_metrics.get('winning_trades', 0),
            losing_trades=basic_metrics.get('losing_trades', 0),
            win_rate=basic_metrics.get('win_rate', 0.0),
          
            profit_factor=(
                basic_metrics.get('profit_factor')
                if basic_metrics.get('profit_factor') not in (float('inf'), float('-inf'))
                else None
            ),

            expectancy=basic_metrics.get('expectancy', 0.0),
            
            # ★ المخاطرة
            max_drawdown_percent=risk_metrics.get('max_drawdown_percent', 0.0),
            max_drawdown_duration_days=risk_metrics.get('max_drawdown_duration_days', 0),
            volatility_annual=risk_metrics.get('volatility_annual', 0.0),
            var_95=risk_metrics.get('var_95', 0.0),
            cvar_95=risk_metrics.get('cvar_95', 0.0),
            
            # ★ التفاصيل
            trades=trades,  # ★ الصفقات نفسها (مهم!)
            equity_curve=equity_curve,
            drawdown_curve=drawdown_curve,
            monthly_returns=monthly_returns,
            yearly_returns=yearly_returns,
            
            # ★ تحليل الصفقات
            avg_winning_trade=basic_metrics.get('avg_winning_trade', 0.0),
            avg_losing_trade=basic_metrics.get('avg_losing_trade', 0.0),
            largest_winning_trade=basic_metrics.get('largest_winning_trade', 0.0),
            largest_losing_trade=basic_metrics.get('largest_losing_trade', 0.0),
            avg_trade_duration_hours=timing_metrics.get('avg_trade_duration_hours', 0.0),
            
            # ★ ربحية الرموز
            symbols_performance=symbols_performance,
            
            # ★ الكفاءة
            system_quality_number=advanced_metrics.get('system_quality_number', 0.0),
            kelly_criterion=advanced_metrics.get('kelly_criterion', 0.0),
            
            # ★ الحقول الاختيارية
            recovery_factor=advanced_metrics.get('recovery_factor'),
            ulcer_index=advanced_metrics.get('ulcer_index'),
            raw_data=None,

            # ✅ الجولة 12: الشفافية الحسابية الكاملة
            # (trades=trades كان يُمرَّر أعلاه وصار الآن حقلاً حقيقياً في BacktestResult)
            # ✅ الجولة 13: قيمة خام بلا تقريب — إثبات Zero-Fee (ثابت 0.0 دائماً)
            fees_applied=float(fees_applied),
            fill_model=str(getattr(config, "fill_model", "next_open") or "next_open"),
            math_audit=math_audit,
            # ✅ R55 — صدى إعدادات المخاطر المطبّقة فعلاً (نفس risk_echo)
            effective_config=dict(math_audit.get("risk_echo") or {}),
        )





    def _calculate_monthly_returns(self, equity_curve: List[float], config: BacktestConfig) -> Dict[str, float]:
        """
        حساب العوائد الشهرية الحقيقية بناءً على منحنى الأسهم والبيانات التاريخية
        
        Args:
            equity_curve: منحنى رأس المال عبر الوقت
            config: إعدادات الباك-تست
        
        Returns:
            Dict[str, float]: قاموس بالعوائد الشهرية بنسبة مئوية {yyyy-mm: return%}
        """
        if len(equity_curve) < 10:  # الحد الأدنى للمعنى الإحصائي
            return {}
        
        try:

            
            # 1. إنشاء تواريخ واقعية بناءً على timeframe
            timeframes = {
                '1m': 'T', '5m': '5T', '15m': '15T', '30m': '30T',
                '1h': 'H', '2h': '2H', '4h': '4H', '6h': '6H', '8h': '8H', '12h': '12H',
                '1d': 'D', '3d': '3D', '1w': 'W', '1M': 'M'
            }
            
            freq = timeframes.get(config.timeframe, 'H')  # افتراضي ساعة
            
            # حساب عدد البارات بناءً على الفترة الزمنية
            start_date = config.start_date
            end_date = config.end_date
            
            # إنشاء التواريخ لكل نقطة في equity_curve
            if len(equity_curve) == 1:
                dates = [start_date]
            else:
                dates = pd.date_range(
                    start=start_date, 
                    end=end_date, 
                    periods=len(equity_curve),
                    tz=start_date.tzinfo
                )
            
            # 2. إنشاء DataFrame للتحليل
            df = pd.DataFrame({
                'date': dates,
                'equity': equity_curve
            })
            df.set_index('date', inplace=True)
            
            # 3. إعادة عينة إلى نهاية كل شهر
            monthly_equity = df['equity'].resample('M').last()
            
            if len(monthly_equity) < 3:  # نحتاج شهرين على الأقل لحساب العائد
                return {}
            
            # 4. حساب العوائد الشهرية
            monthly_returns = {}
            for i in range(1, len(monthly_equity)):
                current_date = monthly_equity.index[i]
                prev_date = monthly_equity.index[i-1]
                
                current_equity = monthly_equity.iloc[i]
                prev_equity = monthly_equity.iloc[i-1]
                
                if prev_equity > 0:
                    monthly_return = ((current_equity - prev_equity) / prev_equity) * 100
                    key = current_date.strftime("%Y-%m")
                    monthly_returns[key] = float(monthly_return)
            

            if monthly_returns:
                returns_list = list(monthly_returns.values())
                stats = {
                    'avg_monthly_return': float(np.mean(returns_list)),
                    'std_monthly_return': float(np.std(returns_list)),
                    'best_month': max(monthly_returns.items(), key=lambda x: x[1])[0] if monthly_returns else None,
                    'worst_month': min(monthly_returns.items(), key=lambda x: x[1])[0] if monthly_returns else None,
                    'positive_months': int(sum(1 for r in returns_list if r > 0)),
                    'negative_months': int(sum(1 for r in returns_list if r < 0)),
                    'consistency_rate': float((sum(1 for r in returns_list if r > 0) / len(returns_list) * 100) if returns_list else 0)
                }
                
                # تحويل كل القيم إلى Python types
                monthly_returns_clean = {}
                for k, v in monthly_returns.items():
                    monthly_returns_clean[k] = float(v) if isinstance(v, (np.float32, np.float64, float)) else v
                
                monthly_returns_clean['_stats'] = stats
                return self._convert_to_serializable(monthly_returns_clean)
            
            return {}
        

        except Exception as e:
            logger.exception(f"خطأ في حساب العوائد الشهرية: {e}")
            return {}

    def _calculate_yearly_returns(self, equity_curve: List[float], config: BacktestConfig) -> Dict[str, float]:
        """
        حساب العوائد السنوية الحقيقية بناءً على منحنى الأسهم
        
        Args:
            equity_curve: منحنى رأس المال عبر الوقت
            config: إعدادات الباك-تست
        
        Returns:
            Dict[str, float]: قاموس بالعوائد السنوية بنسبة مئوية {yyyy: return%}
        """
        if len(equity_curve) < 50:  # الحد الأدنى للمعنى الإحصائي
            return {}
        
        try:

            
            # 1. إنشاء تواريخ واقعية
            start_date = config.start_date
            end_date = config.end_date
            
            if len(equity_curve) == 1:
                dates = [start_date]
            else:
                dates = pd.date_range(
                    start=start_date, 
                    end=end_date, 
                    periods=len(equity_curve),
                    tz=start_date.tzinfo
                )
            
            # 2. إنشاء DataFrame
            df = pd.DataFrame({
                'date': dates,
                'equity': equity_curve
            })
            df.set_index('date', inplace=True)
            
            # 3. استخراج السنوات الموجودة في البيانات
            df['year'] = df.index.year
            yearly_data = df.groupby('year')['equity'].agg(['first', 'last'])
            
            yearly_returns = {}
            for year, row in yearly_data.iterrows():
                if row['first'] > 0:
                    yearly_return = ((row['last'] - row['first']) / row['first']) * 100
                    yearly_returns[str(year)] = float(yearly_return)
            
            # 4. حساب العائد السنوي المعدل (Annualized)
            if len(equity_curve) >= 2:
                total_return = ((equity_curve[-1] - equity_curve[0]) / equity_curve[0]) * 100 if equity_curve[0] > 0 else 0
                
                # حساب عدد السنوات الكسرية
                days_diff = (end_date - start_date).days
                years_diff = days_diff / 365.25
                
                if years_diff > 0:
                    annualized_return = ((1 + total_return/100) ** (1/years_diff) - 1) * 100
                    yearly_returns['annualized'] = float(annualized_return)
                    yearly_returns['cagr'] = float(annualized_return)  # معدل النمو السنوي المركب
            
            # 5. إضافة إحصائيات إضافية
            if yearly_returns and len(yearly_returns) > 1:

                yearly_returns_only = [v for k, v in yearly_returns.items() if k.isdigit()]
                if yearly_returns_only:
                    stats = {
                        'avg_yearly_return': float(np.mean(yearly_returns_only)),
                        'std_yearly_return': float(np.std(yearly_returns_only)),
                        'best_year': max((k for k in yearly_returns if k.isdigit()), 
                                    key=lambda x: yearly_returns[x]),
                        'worst_year': min((k for k in yearly_returns if k.isdigit()), 
                                        key=lambda x: yearly_returns[x]),
                        'positive_years': int(sum(1 for r in yearly_returns_only if r > 0)),
                        'max_consecutive_positive': int(self._max_consecutive_positive(yearly_returns_only)),
                        'max_consecutive_negative': int(self._max_consecutive_negative(yearly_returns_only))
                    }
                    
                    yearly_returns['_stats'] = stats
            
            # تحويل كل القيم إلى Python types
            yearly_returns_clean = {}
            for k, v in yearly_returns.items():
                if isinstance(v, (np.float32, np.float64, float, int)):
                    yearly_returns_clean[k] = float(v)
                elif isinstance(v, dict):
                    yearly_returns_clean[k] = self._convert_to_serializable(v)
                else:
                    yearly_returns_clean[k] = v
            
            return self._convert_to_serializable(yearly_returns_clean)
            

            
        except Exception as e:
            logger.exception(f"خطأ في حساب العوائد السنوية: {e}")
            return {}

    def _calculate_symbols_performance(self, trades: List[Trade], config: BacktestConfig, visual_candles: List[VisualCandle] = None) -> Dict[str, Dict[str, Any]]:
        """
        حساب أداء متقدم لكل رمز على حدة
        
        Args:
            trades: قائمة الصفقات
            config: إعدادات الباك-تست
        
        Returns:
            Dict[str, Dict[str, Any]]: قاموس بالأداء التفصيلي لكل رمز
        """
        symbols_performance = {}


        last_available_price = None
        if visual_candles and len(visual_candles) > 0:
            # نفترض هنا أن آخر شمعة في القائمة تمثل نهاية فترة الباك تست
            last_available_price = visual_candles[-1].close

            
        for symbol in config.symbols:
            # تصفية صفقات الرمز
            symbol_trades = [t for t in trades if t.symbol == symbol]
            
            if not symbol_trades:
                continue
            
            # الصفقات المكتملة فقط
            completed_trades = [t for t in symbol_trades 
                            if t.exit_time is not None 
                            and t.pnl is not None 
                            and t.entry_price is not None]
            
            if not completed_trades:
                # تحليل الصفقات المفتوحة (إذا وجدت)
                open_trades = [t for t in symbol_trades if t.exit_time is None]
                if open_trades:
                    symbols_performance[symbol] = self._analyze_open_trades(symbol, open_trades, config, last_available_price)
                continue
            
            # 1. المقاييس الأساسية
            total_trades = len(completed_trades)
            winning_trades = [t for t in completed_trades if t.pnl > 0]
            losing_trades = [t for t in completed_trades if t.pnl <= 0]
            breakeven_trades = [t for t in completed_trades if t.pnl == 0]
            
            winning_count = len(winning_trades)
            losing_count = len(losing_trades)
            breakeven_count = len(breakeven_trades)
            
            # 2. إحصائيات الربح/الخسارة
            gross_profit = sum(t.pnl for t in winning_trades)
            gross_loss = abs(sum(t.pnl for t in losing_trades))
            net_profit = gross_profit - gross_loss
            
            # 3. حساب القيمة المستثمرة (مبني على الدخول)
            total_invested = sum(t.entry_price * t.position_size for t in completed_trades)
            avg_position_size = np.mean([t.position_size for t in completed_trades]) if completed_trades else 0
            
            # 4. نسب الأداء
            win_rate = (winning_count / total_trades * 100) if total_trades > 0 else 0
            profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
            avg_win = np.mean([t.pnl for t in winning_trades]) if winning_trades else 0
            avg_loss = np.mean([abs(t.pnl) for t in losing_trades]) if losing_trades else 0
            
            # 5. نسبة المخاطرة/العائد (Risk/Reward Ratio)
            avg_rr_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0
            
            # 6. تحليل الصفقات الفردية
            pnls = [t.pnl for t in completed_trades]
            pnl_percentages = [t.pnl_percentage for t in completed_trades if t.pnl_percentage is not None]
            
            # 7. تحليل التوقيت
            durations = []
            for trade in completed_trades:
                if trade.entry_time and trade.exit_time:
                    duration = (trade.exit_time - trade.entry_time).total_seconds() / 3600  # ساعات
                    durations.append(duration)
            
            avg_duration = np.mean(durations) if durations else 0
            
            # 8. تحليل التوزيع الزمني
            monthly_trades = self._analyze_trades_by_month(completed_trades)
            hourly_trades = self._analyze_trades_by_hour(completed_trades)
            
            # 9. حساب الحد الأقصى للانخفاض لكل رمز
            symbol_equity_curve = self._build_symbol_equity_curve(symbol, completed_trades, config.initial_capital)
            symbol_drawdown_curve = self.metrics_calculator._calculate_drawdown_curve(symbol_equity_curve)
            max_drawdown = max(symbol_drawdown_curve) if symbol_drawdown_curve else 0
            
            # 10. حساب تقلبات الرمز
            returns = self.metrics_calculator._calculate_returns(symbol_equity_curve)
            volatility = np.std(returns) * np.sqrt(252) * 100 if returns else 0
            


            performance_data = {
                # الأساسية
                'total_trades': int(len(symbol_trades)),
                'completed_trades': int(len(completed_trades)),
                'open_trades': int(len(symbol_trades) - len(completed_trades)),
                'winning_trades': int(winning_count),
                'losing_trades': int(losing_count),
                'breakeven_trades': int(breakeven_count),
                
                # الأداء المالي
                'gross_profit': float(gross_profit),
                'gross_loss': float(gross_loss),
                'net_profit': float(net_profit),
                'total_invested': float(total_invested),
                'avg_position_size': float(avg_position_size),
                
                # النسب
                'win_rate': float(win_rate),
                'profit_factor': float(profit_factor) if profit_factor != float('inf') else None,
                'avg_win': float(avg_win),
                'avg_loss': float(avg_loss),
                'avg_rr_ratio': float(avg_rr_ratio),
                
                # الإحصائيات
                'best_trade': float(max(pnls)) if pnls else 0.0,
                'worst_trade': float(min(pnls)) if pnls else 0.0,
                'avg_pnl': float(np.mean(pnls)) if pnls else 0.0,
                'std_pnl': float(np.std(pnls)) if len(pnls) > 1 else 0.0,
                'sharpe_ratio': float((np.mean(pnls) / np.std(pnls) * np.sqrt(252)) if len(pnls) > 1 and np.std(pnls) > 0 else 0.0),
                
                # التوقيت
                'avg_trade_duration_hours': float(avg_duration),
                'min_duration': float(min(durations)) if durations else 0.0,
                'max_duration': float(max(durations)) if durations else 0.0,
                
                # المخاطرة
                'max_drawdown_percent': float(max_drawdown),
                'volatility_percent': float(volatility),
                'var_95': float(self._calculate_symbol_var(completed_trades, 0.95)),
                'cvar_95': float(self._calculate_symbol_cvar(completed_trades, 0.95)),
                
                # تحليل متقدم
                'expectancy': float((win_rate/100 * avg_win) - ((100-win_rate)/100 * avg_loss)) if avg_loss > 0 else 0.0,
                'kelly_criterion': float(win_rate/100 - ((100-win_rate)/100) / (avg_win/avg_loss)) if avg_loss > 0 and avg_win > 0 else None,
                'system_quality_number': float(self._calculate_symbol_sqn(completed_trades)),
                
                # تحليل التوزيع (تحويل الأنواع)
                'monthly_distribution': {str(k): int(v) for k, v in monthly_trades.items()} if monthly_trades else None,
                'hourly_distribution': {int(k): int(v) for k, v in hourly_trades.items()} if hourly_trades else None,
                # ✅ كان يتم تمرير كلاس PnlDistribution نفسه هنا (يكسر JSON لاحقاً)
                'pnl_distribution': None,
                
                # بيانات إضافية للرسم البياني
                '_equity_curve': [float(x) for x in symbol_equity_curve],
                '_drawdown_curve': [float(x) for x in symbol_drawdown_curve]
            }
            
            symbols_performance[symbol] = self._convert_to_serializable(performance_data)


        return symbols_performance    
    


    def _max_consecutive_positive(self, values: List[float]) -> int:
        """حساب أقصى عدد متتالي من القيم الموجبة"""
        max_streak = 0
        current_streak = 0
        
        for value in values:
            if value > 0:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0
        
        return max_streak

    def _max_consecutive_negative(self, values: List[float]) -> int:
        """حساب أقصى عدد متتالي من القيم السالبة"""
        max_streak = 0
        current_streak = 0
        
        for value in values:
            if value < 0:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0
        
        return max_streak

    def _build_symbol_equity_curve(self, symbol: str, trades: List[Trade], initial_capital: float) -> List[float]:
        """بناء منحنى الأسهم لرمز معين"""
        if not trades:
            return [initial_capital]
        
        # ترتيب الصفقات حسب وقت الدخول
        sorted_trades = sorted(trades, key=lambda x: x.entry_time)
        
        curve = [initial_capital]
        current_equity = initial_capital
        
        for trade in sorted_trades:
            # ✅ الجولة 13 — إبادة العمولة: لا خصم عند الدخول (كود commission ممسوح)
            curve.append(current_equity)
            
            # تحديث عند الخروج
            if trade.exit_time and trade.pnl is not None:
                current_equity += trade.pnl
                curve.append(current_equity)
        
        return curve

    def _analyze_trades_by_month(self, trades: List[Trade]) -> Dict[str, int]:
        """تحليل الصفقات حسب الشهر"""
        monthly_counts = {}
        
        for trade in trades:
            if trade.entry_time:
                month_key = trade.entry_time.strftime("%Y-%m")
                monthly_counts[month_key] = monthly_counts.get(month_key, 0) + 1
        
        return monthly_counts

    def _analyze_trades_by_hour(self, trades: List[Trade]) -> Dict[int, int]:
        """تحليل الصفقات حسب ساعة اليوم"""
        hourly_counts = {hour: 0 for hour in range(24)}
        
        for trade in trades:
            if trade.entry_time:
                hour = trade.entry_time.hour
                hourly_counts[hour] = hourly_counts.get(hour, 0) + 1
        
        return hourly_counts

    def _calculate_symbol_var(self, trades: List[Trade], confidence_level: float = 0.95) -> float:
        """حساب Value at Risk للرمز"""
        if not trades:
            return 0.0
        
        pnls = [t.pnl_percentage for t in trades if t.pnl_percentage is not None]
        if not pnls:
            return 0.0
        
        sorted_pnls = np.sort(pnls)
        var_index = int((1 - confidence_level) * len(sorted_pnls))
        
        if var_index < len(sorted_pnls):
            return float(-sorted_pnls[var_index])  # نرجع القيمة الإيجابية للخسارة
        else:
            return float(-sorted_pnls[-1] if sorted_pnls else 0)

    def _calculate_symbol_cvar(self, trades: List[Trade], confidence_level: float = 0.95) -> float:
        """حساب Conditional VaR للرمز"""
        if not trades:
            return 0.0
        
        pnls = [t.pnl_percentage for t in trades if t.pnl_percentage is not None]
        if not pnls:
            return 0.0
        
        sorted_pnls = np.sort(pnls)
        var_index = int((1 - confidence_level) * len(sorted_pnls))
        
        if var_index > 0:
            cvar = np.mean(sorted_pnls[:var_index])
            return float(-cvar)  # نرجع القيمة الإيجابية
        else:
            return 0.0

    def _calculate_symbol_sqn(self, trades: List[Trade]) -> float:
        """حساب System Quality Number للرمز"""
        if not trades:
            return 0.0
        
        pnls = [t.pnl_percentage for t in trades if t.pnl_percentage is not None]
        if not pnls or len(pnls) < 2:
            return 0.0
        
        mean_pnl = np.mean(pnls)
        std_pnl = np.std(pnls)
        
        if std_pnl == 0:
            return 0.0
        
        return float((mean_pnl / std_pnl) * np.sqrt(len(pnls)))

    def _analyze_pnl_distribution(self, pnls: List[float]) -> Dict[str, Any]:
        """تحليل توزيع الربح/الخسارة"""
        if not pnls:
            return {}
        
        from scipy import stats
        
        distribution = {
            'mean': float(np.mean(pnls)),
            'median': float(np.median(pnls)),
            'std': float(np.std(pnls)),
            'skewness': float(stats.skew(pnls)) if len(pnls) > 2 else 0,
            'kurtosis': float(stats.kurtosis(pnls)) if len(pnls) > 3 else 0,
            'q1': float(np.percentile(pnls, 25)),
            'q3': float(np.percentile(pnls, 75)),
            'iqr': float(np.percentile(pnls, 75) - np.percentile(pnls, 25)),
            'outliers': self._find_outliers(pnls)
        }
        
        return distribution

    def _find_outliers(self, data: List[float]) -> List[float]:
        """العثور على القيم المتطرفة"""
        if len(data) < 4:
            return []
        
        q1 = np.percentile(data, 25)
        q3 = np.percentile(data, 75)
        iqr = q3 - q1
        
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        
        return [float(x) for x in data if x < lower_bound or x > upper_bound]

    def _analyze_open_trades(self, symbol: str, open_trades: List[Trade], config: BacktestConfig, current_price: float = None) -> Dict[str, Any]:
        """تحليل الصفقات المفتوحة"""
        if not open_trades:
            return {}
        
        current_values = []
        unrealized_pnls = []
        
        for trade in open_trades:
            # ✅ التحسين: استخدام السعر الممرر، والعودة لسعر الدخول فقط إذا لم يتوفر
            calc_price = current_price if current_price is not None else trade.entry_price
            
            if trade.position_type == 'long':
                unrealized_pnl = (calc_price - trade.entry_price) * trade.position_size
            else:  # short
                unrealized_pnl = (trade.entry_price - calc_price) * trade.position_size
            
            current_value = trade.entry_price * trade.position_size + unrealized_pnl
            
            current_values.append(current_value)
            unrealized_pnls.append(unrealized_pnl)
        
        total_unrealized_pnl = sum(unrealized_pnls)
        total_current_value = sum(current_values)
        
        return {
            'open_trades_count': len(open_trades),
            'total_unrealized_pnl': float(total_unrealized_pnl),
            'total_current_value': float(total_current_value),
            'avg_unrealized_pnl': float(np.mean(unrealized_pnls)) if unrealized_pnls else 0,
            'max_unrealized_pnl': float(max(unrealized_pnls)) if unrealized_pnls else 0,
            'min_unrealized_pnl': float(min(unrealized_pnls)) if unrealized_pnls else 0,
            'open_positions_summary': [
                {
                    'id': t.id,
                    'entry_price': t.entry_price,
                    'position_size': t.position_size,
                    'position_type': t.position_type,
                    'unrealized_pnl': float((calc_price - t.entry_price) * t.position_size 
                                        if t.position_type == 'long' 
                                        else (t.entry_price - calc_price) * t.position_size)
                }
                for t in open_trades
            ]
        }

    # ==============================================================
    # Walk-Forward Analysis / Monte Carlo Simulation
    # (منقول من المحرك المرجعي القديم engine.py ومكيّف على محرك
    #  القرارات strategy_engine1 + مخطط BacktestConfig الحالي)
    # ==============================================================

    def _summarize_result(self, result: BacktestResult) -> Dict[str, Any]:
        """ملخص JSON-آمن لنتيجة باك-تست (نافذة تدريب/اختبار)"""
        return {
            "total_pnl_percent": float(result.total_pnl_percent or 0.0),
            "total_pnl": float(result.total_pnl or 0.0),
            "win_rate": float(result.win_rate or 0.0),
            "total_trades": int(result.total_trades or 0),
            "final_capital": float(result.final_capital or 0.0),
            "max_drawdown_percent": float(result.max_drawdown_percent or 0.0),
            "sharpe_ratio": float(result.sharpe_ratio or 0.0),
            "profit_factor": (
                float(result.profit_factor)
                if result.profit_factor is not None
                else None
            ),
        }

    def _distribution_stats(self, values: np.ndarray) -> Dict[str, Any]:
        """إحصاءات توزيع: المتوسط/الانحراف/المدي/القيم القصوى/المئينيات 5-95"""
        if values.size == 0:
            return {}
        return {
            "mean": float(np.mean(values)),
            "std": float(np.std(values)),
            "min": float(np.min(values)),
            "max": float(np.max(values)),
            "percentile_5": float(np.percentile(values, 5)),
            "percentile_25": float(np.percentile(values, 25)),
            "percentile_50": float(np.percentile(values, 50)),
            "percentile_75": float(np.percentile(values, 75)),
            "percentile_95": float(np.percentile(values, 95)),
        }

    async def run_walk_forward_analysis(
        self,
        config: BacktestConfig,
        train_days: Optional[int] = None,
        test_days: Optional[int] = None,
        max_windows: int = MAX_WALK_FORWARD_WINDOWS,
    ) -> Dict[str, Any]:
        """
        تحليل المشي للأمام (Anchored Walk-Forward):

        - تُقسّم فترة الإعداد إلى نوافذ اختبار متتالية طول كل منها test_days
          (الافتراضي: تقسيم الفترة على عدد النوافذ).
        - لكل نافذة اختبار تُشغَّل نافذة تدريب سابقة عليها (anchored) طولها
          train_days (الافتراضي: 3 أضعاف نافذة الاختبار، وإن لم تتوفر بيانات
          كافية تُتخطى نافذة التدريب).
        - تُشغَّل كل نافذة عبر run_backtest (محرك القرارات نفسه) وتُجمَّع
          النتائج لكل نافذة + إحصاءات إجمالية.

        الحد الأقصى لعدد النوافذ MAX_WALK_FORWARD_WINDOWS = 20 (حد زمني للتشغيل).
        """
        n_windows_cap = max(1, min(int(max_windows or MAX_WALK_FORWARD_WINDOWS), MAX_WALK_FORWARD_WINDOWS))
        total_days = max((config.end_date - config.start_date).days, 1)

        if not test_days or int(test_days) <= 0:
            test_days = max(1, total_days // n_windows_cap)
        else:
            test_days = int(test_days)

        if not train_days or int(train_days) <= 0:
            train_days = test_days * 3  # نسبة تدريب:اختبار الافتراضية 3:1
        else:
            train_days = int(train_days)

        logger.info(
            f"Walk-Forward: total={total_days}d, train={train_days}d, "
            f"test={test_days}d, cap={n_windows_cap} windows"
        )

        windows: List[Dict[str, Any]] = []
        test_start = config.start_date

        while test_start < config.end_date and len(windows) < n_windows_cap:
            test_end = min(test_start + timedelta(days=test_days), config.end_date)
            train_end = test_start
            train_start = max(config.start_date, train_end - timedelta(days=train_days))

            window_entry: Dict[str, Any] = {
                "window": len(windows) + 1,
                "train_start": train_start.isoformat(),
                "train_end": train_end.isoformat(),
                "test_start": test_start.isoformat(),
                "test_end": test_end.isoformat(),
                "in_sample": None,      # نافذة التدريب
                "out_of_sample": None,  # نافذة الاختبار
                "error": None,
            }

            # 1) نافذة التدريب (in-sample) — تُتخطى بصمت إن لم تتوفر بيانات كافية
            if (train_end - train_start).days >= 1:
                try:
                    train_cfg = config.model_copy(
                        update={"start_date": train_start, "end_date": train_end}
                    )
                    train_result = await self.run_backtest(train_cfg)
                    window_entry["in_sample"] = self._summarize_result(train_result)
                except Exception as e:
                    logger.warning(f"Walk-Forward window {len(windows) + 1}: train run failed: {e}")

            # 2) نافذة الاختبار (out-of-sample)
            try:
                test_cfg = config.model_copy(
                    update={"start_date": test_start, "end_date": test_end}
                )
                test_result = await self.run_backtest(test_cfg)
                window_entry["out_of_sample"] = self._summarize_result(test_result)
            except Exception as e:
                logger.warning(f"Walk-Forward window {len(windows) + 1}: test run failed: {e}")
                window_entry["error"] = "Backtest failed for this window (see server logs)"

            windows.append(window_entry)
            test_start = test_end

        # ---- التجميع الإجمالي (على نافذة الاختبار out-of-sample) ----
        oos = [w["out_of_sample"] for w in windows if w.get("out_of_sample")]
        ins = [w["in_sample"] for w in windows if w.get("in_sample")]

        overall: Dict[str, Any] = {
            "total_windows": len(windows),
            "evaluated_windows": len(oos),
            "avg_test_pnl_percent": float(np.mean([r["total_pnl_percent"] for r in oos])) if oos else 0.0,
            "avg_train_pnl_percent": float(np.mean([r["total_pnl_percent"] for r in ins])) if ins else None,
            "avg_test_win_rate": float(np.mean([r["win_rate"] for r in oos])) if oos else 0.0,
            "avg_test_max_drawdown_percent": float(np.mean([r["max_drawdown_percent"] for r in oos])) if oos else 0.0,
            "total_test_trades": int(sum(r["total_trades"] for r in oos)) if oos else 0,
            "profitable_windows": int(sum(1 for r in oos if r["total_pnl_percent"] > 0)),
            "consistency_rate": float(sum(1 for r in oos if r["total_pnl_percent"] > 0) / len(oos)) if oos else 0.0,
        }

        # كفاءة out-of-sample مقابل in-sample (مؤشر المتانة/الإفراط في الملاءمة)
        if ins and overall["avg_train_pnl_percent"]:
            overall["train_test_efficiency"] = float(
                overall["avg_test_pnl_percent"] / overall["avg_train_pnl_percent"]
            )
        else:
            overall["train_test_efficiency"] = None

        if oos:
            best = max(oos, key=lambda r: r["total_pnl_percent"])
            worst = min(oos, key=lambda r: r["total_pnl_percent"])
            overall["best_window"] = best
            overall["worst_window"] = worst

        return {
            "method": "walk_forward",
            "train_days": train_days,
            "test_days": test_days,
            "windows": windows,
            "overall": overall,
        }

    async def run_monte_carlo_simulation(
        self,
        config: BacktestConfig,
        n_simulations: int = 100,
        random_seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        محاكاة مونت كارلو:

        - يُشغَّل باك-تست أساسي واحد للحصول على صفقات حقيقية (من trade_points).
        - ثم يُعاد أخذ عينات (bootstrap with replacement) من أرباح/خسائر
          الصفقات n مرة لبناء توزيع رأس المال النهائي ونسبة العائد
          وتوزيع أقصى الانخفاض (max drawdown).
        - مئينيات 5/25/50/75/95 + احتمال الربح.

        ملاحظة: النسخة المرجعية القديمة كانت تستخدم permutation على نفس
        المجموعة — وهذا لا يغيّر المجموع أبداً (توزيع منحل). هنا نستخدم
        bootstrap حقيقي (عينات مع إرجاع) فتتنوع النتائج فعلياً.

        الحد الأقصى MAX_MONTE_CARLO_SIMULATIONS = 500.
        """
        n = max(1, min(int(n_simulations or 100), MAX_MONTE_CARLO_SIMULATIONS))

        logger.info(f"Monte Carlo: running base backtest then {n} bootstrap simulations")
        base_result = await self.run_backtest(config)
        initial_capital = float(config.initial_capital)

        # أرباح الصفقات المغلقة من نقاط التداول (BacktestResult لا يعرض trades)
        base_pnls = np.array(
            [
                float(tp["pnl"])
                for tp in (base_result.trade_points or [])
                if tp.get("type") == "exit" and tp.get("pnl") is not None
            ],
            dtype=np.float64,
        )

        if base_pnls.size == 0:
            logger.warning("Monte Carlo: no closed trades from base backtest")
            return {
                "method": "monte_carlo",
                "n_simulations": 0,
                "base_trades_used": 0,
                "note": "Not enough closed trades to run the simulation",
                "final_equity": {},
                "return_percent": {},
                "max_drawdown_percent": {},
                "probability_of_profit": 0.0,
                "probability_of_loss": 0.0,
                "value_at_risk_5_percent": 0.0,
            }

        rng = np.random.default_rng(random_seed)
        final_equities = np.empty(n, dtype=np.float64)
        max_drawdowns = np.empty(n, dtype=np.float64)

        for i in range(n):
            sample = rng.choice(base_pnls, size=base_pnls.size, replace=True)
            path = initial_capital + np.cumsum(sample)
            final_equities[i] = path[-1]

            peak = np.maximum.accumulate(path)
            with np.errstate(divide="ignore", invalid="ignore"):
                drawdown = np.where(peak > 0, (peak - path) / peak * 100.0, 0.0)
            max_drawdowns[i] = float(drawdown.max()) if drawdown.size else 0.0

        return_percent = (final_equities / initial_capital - 1.0) * 100.0

        stats = {
            "method": "monte_carlo",
            "n_simulations": n,
            "base_trades_used": int(base_pnls.size),
            "initial_capital": initial_capital,
            "random_seed": random_seed,
            "final_equity": self._distribution_stats(final_equities),
            "return_percent": self._distribution_stats(return_percent),
            "max_drawdown_percent": self._distribution_stats(max_drawdowns),
            "probability_of_profit": float(np.sum(final_equities > initial_capital) / n),
            "probability_of_loss": float(np.sum(final_equities <= initial_capital) / n),
            "value_at_risk_5_percent": float(np.percentile(return_percent, 5)),
        }

        logger.info(
            f"Monte Carlo done: mean_return={stats['return_percent']['mean']:.2f}%, "
            f"prob_of_profit={stats['probability_of_profit'] * 100:.1f}%"
        )
        return stats



