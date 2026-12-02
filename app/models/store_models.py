# app/models/store_models.py
"""✅ R70 §2.3/§3.12/§5.3/§11 — خدمات القاعدة المشتركة (قراءة فقط للمحركين).

  * market_symbols — سجل السوق الموحد (متى أُدرجت كل عملة — C3/C10).
  * candles — متجر الشموع الدائم (يكتبه جلب التقييم حصراً — C11/C12).
  * store_resync_log — سجل إعادات المزامنة الصريحة (S4).
  * store_stitch_rejected — سجل محاولات الخياطة العابرة للمصادر المرفوضة (S1).
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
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


class MarketSymbol(Base):
    """سجل السوق الموحد — المصدر الواحد لحقيقة «ما العملات الموجودة ومتى أُدرجت»."""

    __tablename__ = "market_symbols"
    __table_args__ = (Index("ix_market_symbols_quote", "quote", "status"),)

    symbol = Column(String(32), primary_key=True)  # مثل BTCUSDT
    base = Column(String(24), nullable=False)
    quote = Column(String(8), nullable=False)  # USDT·USDC
    status = Column(String(16), nullable=False, default="TRADING")
    onboard_date = Column(String(10), nullable=True)  # YYYY-MM-DD
    onboard_ms = Column(BigInteger, nullable=True)  # epoch-ms من exchangeInfo
    is_trading = Column(Integer, nullable=False, default=1)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class Candle(Base):
    """متجر الشموع الموحد — المفتاح (symbol, timeframe, open_time) + ختم المصدر.

    قاعدة عدم إعادة الكتابة: ON CONFLICT DO NOTHING لنفس المصدر (§3.12.ج) —
    والكتابة بمصدر مغاير لمتسلسلة قائمة مرفوضة صريحة STORE_STITCH_REJECTED (S1).
    """

    __tablename__ = "candles"
    __table_args__ = (
        # المفتاح الفيزيائي كما عرّفه الأصل §5.3: (symbol, timeframe, open_time)
        Index(
            "uq_candle_key", "symbol", "timeframe", "open_time", unique=True
        ),
        Index("ix_candles_series", "symbol", "timeframe", "open_time"),
    )

    id = _pk()  # صف تسلسلي (يسهّل الترحيل والتقسيم) — الهوية الحقيقية فوقه
    symbol = Column(String(32), nullable=False)
    timeframe = Column(String(8), nullable=False)
    open_time = Column(BigInteger, nullable=False)  # epoch-ms
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Float, nullable=False)
    source = Column(String(16), nullable=False, default="binance")  # ختم المصدر (S6)
    stored_at = Column(DateTime, nullable=False, default=_utcnow)


class StoreResyncLog(Base):
    """سجل إعادات المزامنة الصريحة (S4 — بأمر المالك فقط، مع السبب)."""

    __tablename__ = "store_resync_log"

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    scope = Column(String(16), nullable=False)  # series·range·all
    symbol = Column(String(32), nullable=True)
    timeframe = Column(String(8), nullable=True)
    date_from = Column(String(10), nullable=True)
    date_to = Column(String(10), nullable=True)
    target_source = Column(String(16), nullable=True)
    reason = Column(Text, nullable=False)
    by = Column(String(64), nullable=False, default="owner")
    status = Column(String(16), nullable=False, default="queued")  # queued·running·done·failed
    detail = Column(JSON, nullable=True)


class StoreStitchRejected(Base):
    """سجل محاولات الخياطة العابرة للمصادر المرفوضة (S1 — رفض صريح مدوَّن)."""

    __tablename__ = "store_stitch_rejected"

    id = _pk()
    ts = Column(DateTime, nullable=False, default=_utcnow)
    symbol = Column(String(32), nullable=False)
    timeframe = Column(String(8), nullable=False)
    locked_source = Column(String(16), nullable=False)  # مصدر المتسلسلة المقفول
    attempted_source = Column(String(16), nullable=False)  # المصدر المحاول
    candle_time = Column(BigInteger, nullable=True)
    who = Column(String(64), nullable=False, default="eval_fetch")
