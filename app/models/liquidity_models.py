# app/models/liquidity_models.py
"""✅ R72.1 — جداول ماسح السيولة الخام (Raw G-S1 / Liquidity Breakout Scanner).

ماسح مستقل لكامل عملات السوق (بلا بوابات هيكل/EMA/ترند): يلتقط أحداث
السيولة الخام (S1/S2/S3) لحظة صدورها من نفس كاشف السيولة داخل محرك
ZLF-End-To-End-Trendy-Quantum-EMA (نفس الأحداث التي تخرج في engine.signals
بـ side == "liquidity") — مع تمرير حالات البوابات (zone_on/ema_stack_ok/
trend_ok) كمعلومات وصفية فقط لا كشرط إطلاق.

جديدان نقيان (لا يمسّان أي جدول قائم):
  · liquidity_radar_events   — أحداث السيولة الخام (منع التكرار:
                               UNIQUE(symbol, timeframe, signal_type, candle_time))
  · liquidity_radar_settings — صف إعدادات واحد + حالة تشغيل الماسح
                               (تُحدَّث كل نبضة فترى/status حقيقة عبر العمال)

✅ R72.1 — تتبع مسار السعر بعد الإشارة (MFE / MAE / Clean Run):
  أعمدة جديدة ثمانية على liquidity_radar_events (تُرحَّل تلقائياً بأمان
  عبر ensure_liquidity_path_columns — NULL للسجلات القديمة — بلا كسر أي
  حقل قائم):
    trough_price          — أدنى سعر بعد الإشارة (مقيَّد ≤ entry)
    max_drawdown_pct      — MAE: أقصى هبوط % من entry (سالب أو 0.0)
    max_dd_before_peak_pct— أقصى هبوط % قبل بلوغ القمة (سالب أو 0.0)
    clean_run_price       — أعلى صعود مباشر بلا كسر entry×0.98
    clean_run_gain_pct    — ربح الصعود المباشر % من entry
    peak_at_ms            — شمعة أول تسجيل للقمة (epoch-ms)
    minutes_to_peak       — دقائق من candle_time حتى peak_at
    path_type             — clean_pump | dip_then_pump | flat | dump
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database.session import Base


class LiquidityRadarEvent(Base):
    """حدث سيولة خام واحد (G-S1/G-S2/G-S3) لعملة على فريم."""

    __tablename__ = "liquidity_radar_events"
    __table_args__ = (
        # ✅ منع التكرار الحرفي (طلب المالك): العملة × الفريم × نوع الإشارة ×
        # شمعة الإشارة — الحدث الواحد يُخزَّن مرة واحدة مهما أعيد مسحه.
        UniqueConstraint(
            "symbol", "timeframe", "signal_type", "candle_time",
            name="uq_liquidity_event",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(24), nullable=False, index=True)
    timeframe = Column(String(8), nullable=False, index=True)
    signal_type = Column(String(4), nullable=False)        # S1 | S2 | S3

    # زمن الإشارة (فتح شمعة الحدث — ms) + زمن الالتقاط الفعلي
    candle_time = Column(BigInteger, nullable=False, index=True)
    detected_at = Column(DateTime, nullable=False)

    # عقد الحدث الخام (حرفياً من كاشف المحرك)
    signal_price = Column(Float)          # سعر الحدث (قمة الشمعة لـ S1/S2)
    launch_line = Column(Float)           # خط الانطلاقة (0.382 بالمحرك)
    volume = Column(Float)                # حجم شمعة الحدث
    ref_vol = Column(Float)               # حجم شمعة المرجع (أكبر حمراء بالسيولة)
    vol_ratio = Column(Float)             # volume / ref_vol
    ref_high = Column(Float)              # قمة المرجع المخترقة

    # ✅ البوابات وصفية فقط (قرار المالك — لا شرط إطلاق)
    zone_on = Column(Boolean)             # هيكل المنطقة الكمومية (HH+HL)
    ema_stack_ok = Column(Boolean)        # رصة EMA الستة على الساعة
    trend_ok = Column(Boolean)            # بوابة الترند (7/15/25)

    # تتبع ما بعد الإطلاق (يحدّثه الماسح كل نبضة)
    peak_price = Column(Float)            # أعلى سعر منذ الإطلاق
    last_price = Column(Float)            # آخر إغلاق
    last_tracked_at = Column(DateTime)

    # ✅ R72.1 — مسار السعر بعد الإشارة (MFE/MAE/Clean Run — عقد المالك)
    trough_price = Column(Float)          # أدنى سعر بعد الإشارة (مقيَّد ≤ entry)
    max_drawdown_pct = Column(Float)      # MAE: أقصى هبوط % من entry (≤ 0.0)
    max_dd_before_peak_pct = Column(Float)  # أقصى هبوط % قبل القمة (≤ 0.0)
    clean_run_price = Column(Float)      # أعلى صعود مباشر (بلا كسر entry×0.98)
    clean_run_gain_pct = Column(Float)    # ربح الصعود المباشر % من entry
    peak_at_ms = Column(BigInteger)      # أول شمعة سجلت القمة (epoch-ms)
    minutes_to_peak = Column(Integer)     # دقائق من candle_time حتى القمة
    path_type = Column(String(16))       # clean_pump|dip_then_pump|flat|dump

    # الحمولة الكاملة حرفياً (شفافية كاملة للتشريح)
    payload = Column(JSON)

    created_at = Column(DateTime, nullable=False, server_default=func.now())


class LiquidityRadarSettings(Base):
    """صف إعدادات وحالة الماسح — id=1 فقط.

    الأعمدة التشغيلية (last_scan_at/...) يكتبها عامل المحرك كل نبضة؛ فأي
    عامل uvicorn يقرأ الحقيقة نفسها من القاعدة المشتركة (status عبر العمال).
    """

    __tablename__ = "liquidity_radar_settings"

    id = Column(Integer, primary_key=True, default=1)
    enabled = Column(Boolean, nullable=False, default=True)

    # المسح
    scan_timeframes = Column(JSON, nullable=False,
                             default=lambda: ["15m"])       # ["5m","15m","1h"]
    interval_seconds = Column(Integer, nullable=False, default=180)
    signal_types = Column(JSON, nullable=False, default=lambda: ["S1"])
    age_minutes = Column(Integer, nullable=False, default=240)
    min_vol_ratio = Column(Float, nullable=False, default=0.0)
    lookback_hours = Column(Integer, nullable=False, default=72)

    # معاملات كاشف السيولة (نفس كاشف zzfib_e2e_trendy_quantum_ema)
    zz_length = Column(Integer, nullable=False, default=226)
    ema_lengths = Column(JSON, nullable=False,
                         default=lambda: [21, 50, 100, 200, 350, 500])
    ema_resolution = Column(String(8), nullable=False, default="60")
    scan_window = Column(Integer, nullable=False, default=1600)
    scan_rpm = Column(Integer, nullable=False, default=90)
    track_hours = Column(Integer, nullable=False, default=24)

    # حالة تشغيل (عابر للعمال عبر القاعدة)
    last_scan_at = Column(DateTime, nullable=True)
    last_scan_symbols = Column(Integer, nullable=False, default=0)
    last_scan_duration_ms = Column(Integer, nullable=False, default=0)
    last_scan_events = Column(Integer, nullable=False, default=0)

    updated_at = Column(DateTime, nullable=False, server_default=func.now())
