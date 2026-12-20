# app/liquidity_auto/sieve_engine.py
"""✅ LIQ-FUTURES-24-7-MASTER — محركا الغربال المشدّد LONG + الشورت SHORT.

(قراءة فقط من أحداث G-S1 — صفر تعديل على كود ماسح السيولة القديم)

المحرك الأول — الغربال المشدّد LONG (source="sieve_long" — الباب 2.1):
  يعمل فور إغلاق كل شمعة 15m (أو الفريم المحدد) يصدر فيها حدث G-S1:
    · hide_stables: استبعاد العملات المستقرة (قائمة الوثيقة حرفياً).
    · hide_stocks: استبعاد الأسهم المرمّزة (…USDT ما عدا BNBUSDT) —
      إلزامي true تلقائياً عند التنفيذ الفعلي على Binance Futures.
    · نطاق مضاعف السيولة: min_vol_ratio <= vol_ratio <= max_vol_ratio.
    · حد سيولة الشمعة بالدولار: volume × signal_price >= min_candle_usd_vol.
    · التمدد فوق خط الانطلاقة: launch_ext_pct داخل [min..max] (4%..65%).
    · بوابة اختيارية gate_filter: all|struct|trend|struct_trend.
  TP/SL على السعر نفسه: TP = fill×(1+tp/100) · SL = fill×(1-sl/100).

المحرك الثاني — البيع على المكشوف SHORT (source="sieve_short" — الباب 2.2):
  يصطاد الإشارات الفاسدة وشموع التصريف الذروية فور إغلاق شمعة G-S1:
    · short_require_no_struct ⇐ gates.structure_ok == false (هيكل مكسور ✗).
    · vol_ratio >= short_min_vol_ratio (2.5).
    · launch_ext_pct >= short_min_launch_ext_pct (8% إن كانت > 0).
    · استبعاد المستقرة وغير المدرجة في Binance Futures.
  TP_SHORT = fill×(1-tp/100) · SL_SHORT = fill×(1+sl/100).

معادلات حسم نتيجة المحاكاة السببية (الباب 10.1 — LONG & SHORT):
  تُطابق حرفياً resolveOutcome / resolveShortOutcome في الواجهة —
  تُستخدم للمقارنة مع التنفيذ الحي وأي محاكاة تاريخية لاحقة.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ===========================================================================
# قوائم الاستبعاد (حرفياً من الوثيقة — الباب 2.1)
# ===========================================================================
#: العملات المستقرة (وأصول مرجعية مستقرة) — hide_stables
STABLE_BASES = frozenset({
    "USDC", "FDUSD", "TUSD", "USDP", "DAI", "USDE", "RLUSD", "USD1",
    "BUSD", "AEUR", "EURI", "EUR", "GBP", "AUD", "TRY", "BRL", "ARS",
    "UAH", "PAXG", "XUSD", "BFUSD",
})

_QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "FDUSD")


def base_asset(symbol: str) -> str:
    """استخراج الأصل من الرمز (BTCUSDT → BTC)."""
    s = str(symbol or "").upper()
    for q in _QUOTE_SUFFIXES:
        if s.endswith(q) and len(s) > len(q):
            return s[: -len(q)]
    return s


def is_stable(symbol: str) -> bool:
    """هل الرمز عملة مستقرة/مرجعية مستقرة؟ (USDCUSDT → True)"""
    return base_asset(symbol) in STABLE_BASES


def is_tokenized_stock(symbol: str) -> bool:
    """الأسهم المرمّزة: ينتهي بـ BUSDT وما ليس BNBUSDT (حرفياً من الوثيقة)."""
    s = str(symbol or "").upper()
    return s.endswith("BUSDT") and s != "BNBUSDT"


# ===========================================================================
# مرشّح الإشارة المؤهّلة (كائن بيانات نقي قابل للاختبار 100%)
# ===========================================================================
@dataclass
class SignalCandidate:
    """إشارة دخول مؤهّلة جاهزة لبوابة التنفيذ (الباب 3.1)."""

    source: str                       # sieve_long | sieve_short | fibo_retest
    symbol: str
    side: str                         # LONG | SHORT
    signal_price: float
    signal_time_ms: int
    tp_pct: float
    sl_pct: float
    # ✅ TP-ROE1: هدف جني الربح على الهامش % لهذه الصفقة تحديداً
    # (NULL = معطل ⇐ TP سعري من tp_pct كما كان — توافق عكسي كامل).
    tp_roe_pct: Optional[float] = None
    timeframe: Optional[str] = None
    signal_label: Optional[str] = None
    is_golden_explosion: Optional[bool] = None
    # ✅ MANUAL-EXEC-V5.2: لاحقة اختيارية لمفتاح منع التكرار — التنفيذ اليدوي
    # يجعل المفتاح فريداً لكل محاولة (timestamp) فيجوز إعادة المحاولة بعد
    # قفزة انزلاق مثلاً، بينما تبقى حماية التكرار الحقيقية عبر فحص المركز
    # المفتوح (open_same) وحارس مركز البورصة. المسارات الآلية لا تضبطه
    # أبداً ⇐ مفاتيحها حرفياً كما كانت (توافق كامل مع القواعد القائمة).
    dedup_suffix: Optional[str] = None
    # شفافية تشخيصية (تُسجل في الصفقة والسجلات)
    vol_ratio: Optional[float] = None
    candle_usd_vol: Optional[float] = None
    launch_ext_pct: Optional[float] = None
    # ✅ MULTI-STRATEGY-V1 — هوية الاستراتيجية المنفّذة للصفقة
    strategy_key: str = "rm1_v2"
    strategy_name: Optional[str] = None
    gates: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def dedup_key(self) -> str:
        """مفتاح منع التكرار الحرفي (الباب 9.6):
        {source}:{symbol}:{side}:{signal_time_ms}[:{dedup_suffix}]
        — UNIQUE في القاعدة."""
        key = f"{self.source}:{self.symbol}:{self.side}:{int(self.signal_time_ms)}"
        if self.dedup_suffix:
            key = f"{key}:{self.dedup_suffix}"
        return key


def _f(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def normalize_tp_roe(v: Any) -> Optional[float]:
    """✅ TP-ROE1 — تطبيع هدف الربح على الهامش (ROE%) من الإعدادات.

    القيمة المقبولة: رقم > 0 (يُقنّع عند 10000 كحد أقصى دفاعياً).
    NULL/0/سالب/فاسد ⇐ None = الميزة معطلة لهذا المحرك ⇐ TP سعري كما كان.
    """
    f = _f(v)
    if f is None or f <= 0.0:
        return None
    return min(f, 10000.0)


# ===========================================================================
# ✅ ZERO-MISS-CLOCK-SYNC-V4 — نوافذ طزاجة أحداث G-S1 (إصلاح evaluated=0)
# ===========================================================================
#: السبب الجذري الميداني (2026-12-08): نقطة /radar/liquidity/live ترشّح على
#: candle_time = **وقت فتح** شمعة الإشارة، والإحداث لا تُدرج إلا عند **إغلاق**
#: الشمعة — أي أن عمر candle_time لحظة اكتشاف حدث 15m هو ≥ 15 دقيقة أصلاً،
#: وللـ 1h هو ≥ 60 دقيقة. نافذة الجلب القديمة (8 دقائق) كانت تُسقط كل
#: أحداث 15m/1h نهائياً ⇐ sieve_long_evaluated=0 وsieve_short_evaluated=0
#: وloops.sieve.last_events=0 رغم وجود أحداث G-S1 حية فعلاً.
#: دقائق كل فريم مدعوم في الغربال
SIEVE_TF_MINUTES: Dict[str, int] = {"5m": 5, "15m": 15, "1h": 60}

#: نافذة جلب الأحداث من النقطة (دقيقة) — 60 حرفياً من المواصفة للفريمات
#: ≤ 15m و120 للفريم 1h (تغطي دورة ماسح R72 ذات الـ 120 ثانية بالكامل)
def sieve_fetch_age_minutes(timeframe: str = "15m") -> int:
    tf = str(timeframe or "15m")
    if tf in ("1h", "all"):
        return 120
    return 60


def sieve_freshness_limit_minutes(timeframe: str = "15m") -> int:
    """حد الطزاجة للتقييم (دقيقة): 2×مدة الفريم + 5.

    15m ⇐ 35 دقيقة حرفياً من المواصفة (تغطي دورة ماسح R72 ذات الـ 120
    ثانية بالكامل مهما تأخرت الدورة) — والقاعدة نفسها تتمدد بإنصاف للفريمات
    الأخرى (5m ⇐ 15 · 1h ⇐ 125) فلا يتكرر صنف الخطأ نفسه على الساعة.
    """
    tf = str(timeframe or "15m")
    base = SIEVE_TF_MINUTES.get(tf, 15)
    return 2 * base + 5


def is_fresh_event(row: Dict[str, Any], now_ms: int) -> bool:
    """هل الحدث طازج للتقييم؟ (عمره من **فتح** شمعة الإشارة ≤ حد الفريم).

    قاعدة عدم التفويت (ZERO-MISS): لا نافذة ضيقة تُسقط الإشارة — الحد
    يُقاس على فريم الحدث نفسه، وأي تكرار لاحق يمنعه dedup_key (UNIQUE)
    ويمنع الدخول على سعر ابتعد حارس الانزلاق ±2%.
    """
    try:
        candle_time = int(row.get("candle_time") or 0)
    except (TypeError, ValueError):
        candle_time = 0
    if candle_time <= 0:
        return True  # لا طابع ⇐ لا نُسقط الحدث (dedup_key يتكفل بالتكرار)
    tf = str(row.get("timeframe") or "15m")
    limit_ms = sieve_freshness_limit_minutes(tf) * 60_000
    return (int(now_ms) - candle_time) <= limit_ms


def launch_ext_pct(row: Dict[str, Any]) -> Optional[float]:
    """التمدد فوق خط الانطلاقة %: (signal_price - launch_line)/launch_line×100."""
    price = _f(row.get("signal_price"))
    launch = _f(row.get("launch_line"))
    if price is None or not launch or launch <= 0:
        return None
    return round((price / launch - 1.0) * 100.0, 4)


def candle_usd_vol(row: Dict[str, Any]) -> Optional[float]:
    """سيولة الشمعة بالدولار: volume × signal_price."""
    vol = _f(row.get("volume"))
    price = _f(row.get("signal_price"))
    if vol is None or price is None:
        return None
    return round(vol * price, 2)


# ===========================================================================
# المحرك الأول — الغربال المشدّد LONG (الباب 2.1)
# ===========================================================================
def evaluate_sieve_long(row: Dict[str, Any], cfg: Any) -> Optional[SignalCandidate]:
    """تقييم حدث G-S1 واحد ضد شروط الغربال المشدّد LONG.

    يعيد SignalCandidate إن اجتاز كل الشروط، أو None مع سبب داخل
    row["_reject_reason"] التشخيصي (للأدوات والفحص فقط — لا يُسجل صفقة).
    الشروط تُفحص لحظة إغلاق شمعة الإشارة فقط — 100% متاحة لحظتها.
    """
    row = dict(row)
    symbol = str(row.get("symbol") or "").upper()
    if not symbol:
        row["_reject_reason"] = "symbol_missing"
        return None

    # 1) hide_stables
    if bool(getattr(cfg, "long_hide_stables", True)) and is_stable(symbol):
        row["_reject_reason"] = "stable_excluded"
        return None

    # 2) hide_stocks (إلزامي عند التنفيذ الفعلي — ينفذه المنفّذ مرة أخرى)
    if bool(getattr(cfg, "long_hide_stocks", True)) and is_tokenized_stock(symbol):
        row["_reject_reason"] = "tokenized_stock_excluded"
        return None

    # 3) الفريم ونوع الإشارة
    timeframe = str(getattr(cfg, "long_timeframe", "15m") or "15m")
    if timeframe != "all":
        row_tf = str(row.get("timeframe") or "")
        if row_tf and row_tf != timeframe:
            row["_reject_reason"] = "timeframe_mismatch"
            return None
    signal_type = str(getattr(cfg, "long_signal_type", "S1") or "S1")
    if signal_type != "all":
        row_sig = str(row.get("signal") or row.get("signal_type") or "")
        if row_sig and row_sig != signal_type:
            row["_reject_reason"] = "signal_type_mismatch"
            return None

    # 4) نطاق مضاعف السيولة
    vol_ratio = _f(row.get("vol_ratio"))
    min_vr = float(getattr(cfg, "long_min_vol_ratio", 1.5) or 0.0)
    max_vr = float(getattr(cfg, "long_max_vol_ratio", 2.5) or 0.0)
    if vol_ratio is None:
        row["_reject_reason"] = "vol_ratio_missing"
        return None
    if vol_ratio < min_vr or (max_vr > 0 and vol_ratio > max_vr):
        row["_reject_reason"] = "vol_ratio_out_of_range"
        return None

    # 5) حد سيولة الشمعة بالدولار
    usd_vol = candle_usd_vol(row)
    min_usd = float(getattr(cfg, "long_min_candle_usd_vol", 500000.0) or 0.0)
    if usd_vol is None or usd_vol < min_usd:
        row["_reject_reason"] = "candle_usd_vol_below_min"
        return None

    # 6) التمدد فوق خط الانطلاقة
    ext = launch_ext_pct(row)
    min_ext = float(getattr(cfg, "long_min_launch_ext_pct", 4.0) or 0.0)
    max_ext = float(getattr(cfg, "long_max_launch_ext_pct", 65.0) or 0.0)
    if ext is None:
        row["_reject_reason"] = "launch_line_invalid"
        return None
    if ext < min_ext or (max_ext > 0 and ext > max_ext):
        row["_reject_reason"] = "launch_ext_out_of_range"
        return None

    # 7) البوابة الاختيارية gate_filter (الوصفية من الماسح — لا إعادة حساب)
    gate_filter = str(getattr(cfg, "long_gate_filter", "all") or "all")
    gates = dict(row.get("gates") or {})
    if gate_filter in ("struct", "struct_trend") and not bool(gates.get("structure_ok")):
        row["_reject_reason"] = "gate_struct_failed"
        return None
    if gate_filter in ("trend", "struct_trend") and not bool(gates.get("trend_ok")):
        row["_reject_reason"] = "gate_trend_failed"
        return None

    signal_price = _f(row.get("signal_price"))
    candle_time = row.get("candle_time")
    if signal_price is None or signal_price <= 0 or candle_time is None:
        row["_reject_reason"] = "signal_price_or_time_missing"
        return None

    row["_reject_reason"] = None
    return SignalCandidate(
        source="sieve_long",
        symbol=symbol,
        side="LONG",
        signal_price=float(signal_price),
        signal_time_ms=int(candle_time),
        tp_pct=float(getattr(cfg, "long_tp_pct", 15.0) or 15.0),
        sl_pct=float(getattr(cfg, "long_sl_pct", 7.0) or 7.0),
        tp_roe_pct=normalize_tp_roe(getattr(cfg, "long_tp_roe_pct", None)),
        timeframe=str(row.get("timeframe") or None),
        signal_label=f"G-{row.get('signal') or 'S1'} غربال",
        vol_ratio=vol_ratio,
        candle_usd_vol=usd_vol,
        launch_ext_pct=ext,
        gates=gates,
        extra={
            "detected_at": row.get("detected_at"),
            "volume": _f(row.get("volume")),
            "ref_vol": _f(row.get("ref_vol")),
            "launch_line": _f(row.get("launch_line")),
        },
    )


# ===========================================================================
# المحرك الثاني — البيع على المكشوف SHORT (الباب 2.2)
# ===========================================================================
def evaluate_sieve_short(row: Dict[str, Any], cfg: Any) -> Optional[SignalCandidate]:
    """تقييم حدث G-S1 واحد ضد شروط الشورت (الإشارات الفاسدة/التصريف)."""
    row = dict(row)
    symbol = str(row.get("symbol") or "").upper()
    if not symbol:
        row["_reject_reason"] = "symbol_missing"
        return None

    # استبعاد المستقرة (الأسهم إلزامية الاستبعاد عند التنفيذ — ينفذها المنفّذ)
    if is_stable(symbol):
        row["_reject_reason"] = "stable_excluded"
        return None
    if is_tokenized_stock(symbol):
        row["_reject_reason"] = "tokenized_stock_excluded"
        return None

    # 1) short_require_no_struct ⇐ structure_ok == false (هيكل مكسور ✗)
    gates = dict(row.get("gates") or {})
    if bool(getattr(cfg, "short_require_no_struct", True)):
        if bool(gates.get("structure_ok")):
            row["_reject_reason"] = "structure_still_ok"
            return None

    # 2) vol_ratio >= short_min_vol_ratio (2.5)
    vol_ratio = _f(row.get("vol_ratio"))
    min_vr = float(getattr(cfg, "short_min_vol_ratio", 2.5) or 0.0)
    if vol_ratio is None or vol_ratio < min_vr:
        row["_reject_reason"] = "vol_ratio_below_short_min"
        return None

    # 3) launch_ext_pct >= short_min_launch_ext_pct (8% إن كانت > 0)
    ext = launch_ext_pct(row)
    min_ext = float(getattr(cfg, "short_min_launch_ext_pct", 8.0) or 0.0)
    if min_ext > 0:
        if ext is None or ext < min_ext:
            row["_reject_reason"] = "launch_ext_below_short_min"
            return None

    signal_price = _f(row.get("signal_price"))
    candle_time = row.get("candle_time")
    if signal_price is None or signal_price <= 0 or candle_time is None:
        row["_reject_reason"] = "signal_price_or_time_missing"
        return None

    row["_reject_reason"] = None
    return SignalCandidate(
        source="sieve_short",
        symbol=symbol,
        side="SHORT",
        signal_price=float(signal_price),
        signal_time_ms=int(candle_time),
        tp_pct=float(getattr(cfg, "short_tp_pct", 10.0) or 10.0),
        sl_pct=float(getattr(cfg, "short_sl_pct", 6.0) or 6.0),
        tp_roe_pct=normalize_tp_roe(getattr(cfg, "short_tp_roe_pct", None)),
        timeframe=str(row.get("timeframe") or None),
        signal_label=f"G-{row.get('signal') or 'S1'} تصريف",
        vol_ratio=vol_ratio,
        candle_usd_vol=candle_usd_vol(row),
        launch_ext_pct=ext,
        gates=gates,
        extra={
            "detected_at": row.get("detected_at"),
            "volume": _f(row.get("volume")),
            "ref_vol": _f(row.get("ref_vol")),
            "launch_line": _f(row.get("launch_line")),
        },
    )


# ===========================================================================
# معادلات حسم نتيجة المحاكاة السببية (الباب 10.1 — مطابقة حرفية للواجهة)
# ===========================================================================
def resolve_long_outcome(
    peak_gain_pct: float,
    max_drawdown_pct: float,
    clean_run_gain_pct: float,
    max_dd_before_peak_pct: float,
    tp_pct: float,
    sl_pct: float,
    gain_pct: float,
) -> str:
    """resolveOutcome (LONG) — حرفياً من الباب 10.1.

    hit_tp = peak_gain_pct >= tp_pct · hit_sl = max_drawdown_pct <= -sl_pct
    """
    hit_tp = peak_gain_pct >= tp_pct
    hit_sl = max_drawdown_pct <= -sl_pct
    if hit_tp and not hit_sl:
        return "hit_tp"
    if hit_sl and not hit_tp:
        return "hit_sl"
    if hit_tp and hit_sl:
        if clean_run_gain_pct >= tp_pct:
            return "hit_tp"            # صعدت للهدف قبل الهبوط
        if max_dd_before_peak_pct <= -sl_pct:
            return "hit_sl"            # نزلت للوقف قبل القمة
        if max_dd_before_peak_pct > -sl_pct:
            return "hit_tp"            # بلغت الهدف أولاً
        return "hit_sl"                # تحفظاً عند الغياب
    return "open"                      # gain_pct%


def resolve_short_outcome(
    peak_gain_pct: float,
    max_drawdown_pct: float,
    clean_run_gain_pct: float,
    max_dd_before_peak_pct: float,
    short_tp_pct: float,
    short_sl_pct: float,
    gain_pct: float,
) -> str:
    """resolveShortOutcome (SHORT) — حرفياً من الباب 10.1.

    hit_tp = max_drawdown_pct <= -short_tp_pct (هبوط لصالح الشورت)
    hit_sl = peak_gain_pct >= short_sl_pct (صعود ضد الشورت)
    """
    hit_tp = max_drawdown_pct <= -short_tp_pct
    hit_sl = peak_gain_pct >= short_sl_pct
    if hit_tp and not hit_sl:
        return "hit_tp"
    if hit_sl and not hit_tp:
        return "hit_sl"
    if hit_tp and hit_sl:
        if clean_run_gain_pct >= short_sl_pct:
            return "hit_sl"
        if max_dd_before_peak_pct <= -short_tp_pct:
            return "hit_tp"
        return "hit_sl"                # تحفظاً
    return "open"                      # -gain_pct%


__all__ = [
    "STABLE_BASES",
    "SignalCandidate",
    "base_asset",
    "is_stable",
    "is_tokenized_stock",
    "launch_ext_pct",
    "candle_usd_vol",
    "evaluate_sieve_long",
    "evaluate_sieve_short",
    "resolve_long_outcome",
    "resolve_short_outcome",
    # ✅ ZERO-MISS-CLOCK-SYNC-V4
    "SIEVE_TF_MINUTES",
    "sieve_fetch_age_minutes",
    "sieve_freshness_limit_minutes",
    "is_fresh_event",
]
