# app/models/radar_models.py
"""✅ R70 §5.2 — جداول عالم الماسح (radar_* — معزولة تماماً عن عالم التقييم)."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)

from app.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _pk():
    return Column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )


class RadarBlacklist(Base):
    """القائمة الشرعية (137 — الملحق أ) — تدار بالكامل من الواجهة (§4.2)."""

    __tablename__ = "radar_blacklist"

    symbol = Column(String(32), primary_key=True)  # العملة الأساس (C2)
    category = Column(String(8), nullable=False)  # أ·ب·ج·د·هـ·و·ز·ح
    reason = Column(Text, nullable=True)
    source = Column(String(32), nullable=False, default="owner-ui")
    active = Column(Boolean, nullable=False, default=True)
    added_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_by = Column(String(64), nullable=False, default="owner")


class RadarBlacklistAudit(Base):
    """سجل تدقيق دائم لكل حركة بلاك ليست (من/متى/ماذا/لماذا)."""

    __tablename__ = "radar_blacklist_audit"
    __table_args__ = (Index("ix_radar_bl_audit_ts", "ts"),)

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    action = Column(String(32), nullable=False)  # add·update·logical_delete·restore·import·export·reload
    symbol = Column(String(32), nullable=True)
    by = Column(String(64), nullable=False, default="owner")
    reason = Column(Text, nullable=True)
    detail = Column(JSON, nullable=True)


class RadarSettings(Base):
    """صف إعدادات واحد — كل المقابض بصدى effective_config (§5.2)."""

    __tablename__ = "radar_settings"

    id = Column(Integer, primary_key=True, default=1)
    engine_enabled = Column(Boolean, nullable=False, default=True)
    quote_asset = Column(String(8), nullable=False, default="USDT")
    cold_interval_minutes = Column(Integer, nullable=False, default=60)
    hot_scan_interval_minutes = Column(Integer, nullable=False, default=5)
    # ✅ RADAR-RM1-2545 — مفتاح وضع الماسح:
    #   rm1_2545 (الافتراضي الجديد): القمع السداسي (LL 15m + EMA 60m +
    #     RSI-Hold + MACD 3D/1D + MACD 4h/1h + p200 1m + تريلينق + خروج 4h/1h)
    #   legacy_hh_hl_ema (القديم — موقوف افتراضياً، غير محذوف):
    #     evaluate_gate1 (HH ∧ HL) + evaluate_gate2 (رصة 50>100>200>350>500)
    radar_profile = Column(String(32), nullable=False, default="rm1_2545")
    # ✅ DEPTH-LIQ-CTRL1 — مفاتيح تحكم مركزية قابلة للتبديل الفوري (معطّلة افتراضياً):
    exclude_tokenized_stocks_enabled = Column(Boolean, nullable=False, default=False)
    bypass_liquidity_depth_gates = Column(Boolean, nullable=False, default=False)
    # البوابة 1 — الزقزاج على فريم المسح (§4.4)
    gate1_timeframe = Column(String(8), nullable=False, default="15m")
    gate1_zigzag_length = Column(Integer, nullable=False, default=226)
    gate1_zigzag_depth = Column(Float, nullable=True)
    gate1_zigzag_confirm = Column(Integer, nullable=True)
    gate1_tolerance_pct = Column(Float, nullable=True)
    # البوابة 2 — رصّة EMA على الإطار الأعلى (§4.4)
    gate2_htf_timeframe = Column(String(8), nullable=False, default="60m")
    gate2_ema_periods = Column(JSON, nullable=False, default=lambda: [50, 100, 200, 350, 500])
    gate2_ordering = Column(String(16), nullable=False, default="strict_full")
    gate2_min_seats = Column(Integer, nullable=True)
    # الفاحص (§4.6)
    scanner_source = Column(String(16), nullable=False, default="binding")
    scanner_scope = Column(String(32), nullable=False, default="bound_and_hot")
    scanner_manual_strategy_id = Column(String(64), nullable=True)
    # سقوف
    memory_cap_mb = Column(Integer, nullable=False, default=512)
    budget_self_cap_pct = Column(Float, nullable=False, default=40.0)
    signals_retention_days = Column(Integer, nullable=False, default=90)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class RadarCoinState(Base):
    """حالة كل عملة في القمع (بارد/حار + أعلام البوابتين + آخر إشارة)."""

    __tablename__ = "radar_coin_state"

    symbol = Column(String(32), primary_key=True)
    section = Column(String(8), nullable=False, default="cold")  # cold·hot
    bound = Column(Boolean, nullable=False, default=False)  # تابعة لاستراتيجية (C4)
    gate1_passed = Column(Boolean, nullable=False, default=False)
    gate2_passed = Column(Boolean, nullable=False, default=False)
    gate1_info = Column(JSON, nullable=True)  # {last_high, prev_high, last_low, prev_low, checked_at}
    gate2_info = Column(JSON, nullable=True)  # {ema_values: [...], checked_at}
    last_cold_check_at = Column(DateTime, nullable=True)
    last_gate_eval_at = Column(DateTime, nullable=True)
    entered_hot_at = Column(DateTime, nullable=True)
    exited_hot_at = Column(DateTime, nullable=True)
    last_hot_scan_at = Column(DateTime, nullable=True)
    last_signal = Column(JSON, nullable=True)  # آخر إشارة حية للعملة (للعرض بجوارها)
    # ✅ RADAR-RM1-2545 — تفاصيل البوابات الست الحية (عقد الواجهة §5)
    # {gate1_ll, gate2_ema_price, gate3_rsi_hold, gate4_macd_3d_1d,
    #  gate5_macd_4h_1h, gate6_trf_p200, trailing_reclaim, exit_macd_4h_1h}
    gates_detail = Column(JSON, nullable=True)
    # ✅ RADAR-RM1-2545 — حالة بوابة التريلينق (TRAIL-RECLAIM-PERSIST1 §2.8)
    # {active, locked, ref_price, consec_green, ll_level_at_lock,
    #  last_exit_at, locked_at_ms, line_id, superseded_by}
    trailing_reclaim_state = Column(JSON, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class RadarHotLog(Base):
    """تاريخ الحارة (دخول/خروج مع لقطة البوابتين)."""

    __tablename__ = "radar_hot_log"
    __table_args__ = (Index("ix_radar_hot_log_ts", "ts"),)

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    symbol = Column(String(32), nullable=False, index=True)
    event = Column(String(16), nullable=False)  # entered_hot·exited_hot
    reason = Column(Text, nullable=True)
    gates_snapshot = Column(JSON, nullable=True)  # {gate1: bool, gate2: bool}


class RadarSignal(Base):
    """مخزن الإشارات — UNIQUE(symbol,strategy,timeframe,signal_candle_time) (C8).

    تُعرض علامةً عند شمعتها على الشارت بحالتها الراهنة (§4.7).
    """

    __tablename__ = "radar_signals"
    __table_args__ = (
        Index(
            "uq_signal_candle",
            "symbol", "strategy", "timeframe", "signal_candle_time",
            unique=True,
        ),
        Index("ix_radar_signals_state", "state"),
    )

    id = _pk()
    symbol = Column(String(32), nullable=False, index=True)
    strategy = Column(String(128), nullable=False)
    timeframe = Column(String(8), nullable=False)
    signal_candle_time = Column(BigInteger, nullable=False)  # epoch-ms
    type = Column(String(32), nullable=False)
    price = Column(Float, nullable=False)
    state = Column(String(16), nullable=False, default="live")  # live·invalidated·superseded
    payload = Column(JSON, nullable=True)
    # ✅ RADAR-RM1-2545 — لقطة الإشارة الكاملة عند البث (عقد الواجهة §5)
    signal_snapshot = Column(JSON, nullable=True)
    # ✅ RADAR-RM1-2545 — عقد إدارة الصفقة المرفق (TP 25%@5/10/15 + تريلينق 10%)
    risk_profile = Column(JSON, nullable=True)
    first_seen_at = Column(DateTime, nullable=False, default=_utcnow)
    last_evaluated_at = Column(DateTime, nullable=False, default=_utcnow)
    ended_at = Column(DateTime, nullable=True)


class RadarShadowLog(Base):
    """المكتوم تشخيصياً (احتفاظ 30 يوماً)."""

    __tablename__ = "radar_shadow_log"
    __table_args__ = (Index("ix_radar_shadow_ts", "ts"),)

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    symbol = Column(String(32), nullable=False, index=True)
    gate = Column(String(16), nullable=True)
    reason = Column(Text, nullable=True)
    payload = Column(JSON, nullable=True)


def extract_signal_code(payload) -> Optional[str]:
    """R75 — كود مصفوفة الإشارة (s1/s2/s3/…) من حِمل RadarSignal إن وُجد.

    المصدر الأول: payload["signal"]["label"] (ناتج محرك الاستراتيجية
    الحي — "S1"/"S2"/"S3"…) ثم مفاتيح بديلة أوسع. يعاد بصيغة صغيرة
    ("s1") أو None إذا لا كود — الفرونت يعرض الكود الحقيقي متى توفر.
    """
    if not isinstance(payload, dict):
        return None
    candidates = []
    sig = payload.get("signal")
    if isinstance(sig, dict):
        candidates += [sig.get("label"), sig.get("code"), sig.get("matrix_code")]
    candidates += [payload.get("signal_code"), payload.get("matrix_code")]
    for c in candidates:
        if isinstance(c, str):
            cc = c.strip().lower()
            if 2 <= len(cc) <= 4 and cc[:1] == "s" and cc[1:].isdigit():
                return cc
    return None


class RadarCandleCache(Base):
    """✅ R70FIX2 — كاش شموع الماسح الخاص (معزول عن متجر الإنتاج — C7/C9).

    المشكلة المُصلَحة (من سجل الإنتاج):
      حلقات الماسح دوّارة في الذاكرة حصراً ولم تكن تُخزَّن أبداً، والمتجر
      القائم لا يملك شموع كون الماسح على العزل (لا كتابة في كاش الإنتاج).
      نتيجة ذلك: كل إعادة إقلاع = إعادة جلب كامل لكل العملات من بايننس
      (~1500 طلب · 17+ دقيقة بميزانية 90/د) — «يعيد الكرة من أول وجديد».

    الحل: جدول يملكه الماسح وحده يخزّن ما جلبه الماسح نفسه (15m/60m فقط)
    ليُستأنف منه عند الإقلاع التالي بدل الجلب الكامل:
      · لا يمس متجر الإنتاج (candles) قط — العزل C7/C9 قائم كما هو.
      · مصدر بياناته بايننس (مسار الماسح المستقل بميزانيته الخاصة).
      · قيد فريد (symbol, timeframe, open_time) + فهرس open_time للتقليم.
      · التقليم: يُحذف الأقدم من 45 يوماً بعد كل دورة باردة (حجم محدود).
    """

    __tablename__ = "radar_candle_cache"
    __table_args__ = (
        Index(
            "uq_radar_candle",
            "symbol", "timeframe", "open_time",
            unique=True,
        ),
        Index("ix_radar_candle_time", "open_time"),
    )

    id = _pk()
    symbol = Column(String(32), nullable=False)
    timeframe = Column(String(8), nullable=False)
    open_time = Column(BigInteger, nullable=False)  # epoch-ms
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Float, nullable=False, default=0.0)
    stored_at = Column(DateTime, nullable=False, default=_utcnow)
