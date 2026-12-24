# app/services/candle_store.py
"""✅ R70 §3.12.ج + §11 (C12) — متجر الشموع الموحد الدائم.

القواعد الست S1–S6 منفَّذة آلياً:
  S1 — حارس الكتابة: شمعة بمصدر مغاير لمتسلسلة قائمة → رفض STORE_STITCH_REJECTED + تدقيق.
  S2 — الترميم من المصدر المقفول حصراً (يفرضه الموزّع — هذا الملف يكشف الفجوات).
  S3 — الإحالة الكاملة قبل أول كتابة فقط (يفرضها الموزّع عبر lock_series_source).
  S4 — إعادة الربط الكاملة: resync_series — المسار الوحيد الذي يمس بيانات قائمة.
  S5 — القفل الذهبي: يتحقق منه محرك التقييم (series source = binance).
  S6 — الشفافية: المصدر مقروء مع كل متسلسلة وصف.

خوارزمية سدّ الفجوات (store-first §3.12.ج):
  تغطية كاملة متصلة → صفر شبكة · أقدم مفقود → Backfill · أحدث مفقود → Forward
  · ثقب داخلي → Gap-healing من مصدر المتسلسلة نفسه · لا تغطية → جلب كامل.
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, insert, select, text

from app.services.r70_db import r70_session_maker
from app.envelope import AppError
from app.models.store_models import Candle, StoreResyncLog, StoreStitchRejected

logger = logging.getLogger(__name__)

# صانع جلسات معزول لكل حلقة أحداث (نمط المشروع القائم — لا محركات مشتركة بين الحلقات)
_session_makers: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_series_locks: Dict[Tuple[str, str], asyncio.Lock] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_session_maker():
    loop = asyncio.get_running_loop()
    maker = _session_makers.get(loop)
    if maker is None:
        maker = r70_session_maker()
        _session_makers[loop] = maker
    return maker


def _series_lock(symbol: str, timeframe: str) -> asyncio.Lock:
    key = (symbol, timeframe)
    lock = _series_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _series_locks[key] = lock
    return lock


TIMEFRAME_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "60m": 3_600_000, "1h": 3_600_000,
    "2h": 7_200_000, "4h": 14_400_000,
    "6h": 21_600_000, "8h": 28_800_000, "12h": 43_200_000, "1d": 86_400_000,
    # ✅ RADAR-RM1-2545 — فريم 3 أيام لسياق إحماء MACD(3D 5/11/4) الحي
    "3d": 259_200_000,
    # ✅ TITAN-1W-RING1 — فريم أسبوعي أصلي (100 شمعة) لإغلاق ثغرة تجاوز 1w (12/26/4)
    "1w": 604_800_000,
}


def tf_ms(timeframe: str) -> int:
    v = TIMEFRAME_MS.get(timeframe)
    if v is None:
        raise AppError("MALFORMED_REQUEST", f"فريم غير مدعوم في متجر الشموع: {timeframe!r}")
    return v


# ---------------------------------------------------------------------------
# الفحص والتغطية
# ---------------------------------------------------------------------------
async def inspect_coverage(symbol: str, timeframe: str,
                           from_ms: Optional[int] = None,
                           to_ms: Optional[int] = None) -> Dict:
    """حدود التغطية + الثقوب الداخلية (فحص التجاور — §3.12.ج)."""
    step = tf_ms(timeframe)
    maker = _get_session_maker()
    async with maker() as session:
        base_q = select(
            func.count(Candle.id),
            func.min(Candle.open_time),
            func.max(Candle.open_time),
        ).where(Candle.symbol == symbol, Candle.timeframe == timeframe)
        if from_ms is not None:
            base_q = base_q.where(Candle.open_time >= from_ms)
        if to_ms is not None:
            base_q = base_q.where(Candle.open_time <= to_ms)
        cnt, first_t, last_t = (await session.execute(base_q)).fetchone()
        if not cnt:
            return {
                "count": 0, "first": None, "last": None, "source": None,
                "gaps": [], "within": None,
            }
        src_row = (await session.execute(
            select(Candle.source).where(
                Candle.symbol == symbol, Candle.timeframe == timeframe
            ).order_by(Candle.open_time.asc()).limit(1)
        )).fetchone()
        # ✅ EVAL-FIX2 (F5) — اختصار الامتلاء: لو عدد الشموع داخل النافذة
        # يساوي المتوقع حساباً فلا ثقوب أصلاً — نتجاوز استعلام LAG الذي كان
        # يمسك اتصالاً وCPU طويلاً (66k+ صف لكل رمز/فريم على نوافذ السنتين)،
        # ومع ستة خيوط جلب متزامنة كان يخنق تجمع اتصالات العامل كلياً.
        # المسار الكامل بـ LAG يبقى للنواقص الحقيقية فقط (هو الحقيقة الوحيدة
        # لتحديد مواضع الثقوب).
        if from_ms is not None and to_ms is not None and to_ms >= from_ms:
            expected_rows = (to_ms - from_ms) // step + 1
            if int(cnt) >= expected_rows:
                return {
                    "count": int(cnt),
                    "first": int(first_t),
                    "last": int(last_t),
                    "source": src_row[0] if src_row else None,
                    "gaps": [],
                    "within": [from_ms, to_ms],
                }
        # ✅ EVAL-FIX3 (G6) — نفس الاختصار للسلاسل غير المحدودة النافذة
        # (series_summary يستدعي بلا from/to): لو العدد يساوي مدى[first,last]
        # حساباً فلا ثقوب — كنا نشغّل LAG كامل السلسلة (11.6M شمعة في 179
        # سلسلة) لكل صف في صفحة المتجر فتتجاوز النقطة 60 ثانية (مؤكدة حياً).
        if from_ms is None or to_ms is None:
            span_expected = (int(last_t) - int(first_t)) // step + 1
            if int(cnt) >= span_expected:
                return {
                    "count": int(cnt),
                    "first": int(first_t),
                    "last": int(last_t),
                    "source": src_row[0] if src_row else None,
                    "gaps": [],
                    "within": None,
                }
        # كشف الثقوب عبر دالة LAG النافذة (مقارنة تجاور الشموع داخل النافذة)
        lag_q = text(
            "SELECT open_time, LEAD(open_time) OVER (ORDER BY open_time) AS nt "
            "FROM candles WHERE symbol=:s AND timeframe=:tf "
            "AND open_time >= :f AND open_time <= :t"
        )
        gaps: List[List[int]] = []
        result = await session.execute(
            lag_q, {"s": symbol, "tf": timeframe,
                    "f": from_ms if from_ms is not None else first_t,
                    "t": to_ms if to_ms is not None else last_t}
        )
        for open_time, nt in result.fetchall():
            if nt is not None and (nt - open_time) != step:
                gaps.append([open_time + step, nt - step])
        return {
            "count": int(cnt),
            "first": int(first_t),
            "last": int(last_t),
            "source": src_row[0] if src_row else None,
            "gaps": gaps,
            "within": [from_ms, to_ms] if (from_ms is not None or to_ms is not None) else None,
        }


async def compute_fetch_plan(symbol: str, timeframe: str,
                             from_ms: int, to_ms: int) -> Dict:
    """خطة الجلب store-first: ما ينقص حصراً (أقدم/أحدث/ثقب داخلي)."""
    step = tf_ms(timeframe)
    cov = await inspect_coverage(symbol, timeframe, from_ms, to_ms)
    if not cov["count"]:
        return {
            "mode": "full", "source_locked": None,
            "ranges": [[from_ms, to_ms]],
            "store_hit_pct": 0.0,
        }
    ranges: List[List[int]] = []
    # 1) أقدم غير موجود (بداية النافذة تسبق أول شمعة مخزونة)
    if from_ms < cov["first"]:
        ranges.append([from_ms, cov["first"] - step])
    # 2) أحدث غير موجود (نهاية النافذة تتجاوز آخر شمعة مخزونة)
    if to_ms > cov["last"]:
        ranges.append([cov["last"] + step, to_ms])
    # 3) ثقوب داخلية (ضمن حدود التغطية)
    for g in cov["gaps"]:
        ranges.append(g)
    expected = (to_ms - from_ms) // step + 1
    stored_in_window = cov["count"]
    hit_pct = round(100.0 * min(stored_in_window, expected) / max(expected, 1), 4)
    if not ranges:
        return {
            "mode": "none", "source_locked": cov["source"],
            "ranges": [], "store_hit_pct": 100.0,
        }
    return {
        "mode": "partial", "source_locked": cov["source"],
        "ranges": ranges, "store_hit_pct": hit_pct,
    }


# ---------------------------------------------------------------------------
# الكتابة (S1 — حارس المتجر)
# ---------------------------------------------------------------------------
async def write_batch(symbol: str, timeframe: str, source: str,
                      candles: List[Dict]) -> Dict:
    """كتابة دفعة شموع — بلا إعادة كتابة أبداً + رفض الخياطة العابرة (S1).

    candles: [{open_time, open, high, low, close, volume}]
    """
    if not candles:
        return {"inserted": 0, "skipped": 0}
    async with _series_lock(symbol, timeframe):
        maker = _get_session_maker()
        async with maker() as session:
            times = sorted({int(c["open_time"]) for c in candles})
            # فحص المصدر للشموع القائمة على نفس المفاتيح (حارس الكتابة S1)
            existing_rows = (await session.execute(
                select(Candle.open_time, Candle.source).where(
                    Candle.symbol == symbol,
                    Candle.timeframe == timeframe,
                    Candle.open_time >= times[0],
                    Candle.open_time <= times[-1],
                )
            )).fetchall()
            existing_map = {t: s for t, s in existing_rows}
            locked_source: Optional[str] = None
            if existing_map:
                sources = {s for s in existing_map.values()}
                locked_source = next(iter(sources))
                if len(sources) > 1:
                    # المتجر نفسه لا يخلط أبداً — سجل تشخيصي (لا يجب أن يحدث)
                    logger.error("store: تلوث مصادر مكتشف في %s %s: %s", symbol, timeframe, sources)
                if locked_source != source:
                    session.add(StoreStitchRejected(
                        symbol=symbol, timeframe=timeframe,
                        locked_source=locked_source, attempted_source=source,
                        candle_time=times[0], who="eval_fetch",
                    ))
                    await session.commit()
                    raise AppError(
                        "STORE_STITCH_REJECTED",
                        f"محاولة خياطة عابرة للمصادر: متسلسلة {symbol} {timeframe} "
                        f"مقفولة على {locked_source} والكتابة الواردة من {source} — مرفوضة ومسجلة (S1)",
                        detail={
                            "symbol": symbol, "timeframe": timeframe,
                            "locked_source": locked_source,
                            "attempted_source": source,
                        },
                    )
            by_time = {int(c["open_time"]): c for c in candles}
            missing = [t for t in times if t not in existing_map]
            if missing:
                # ✅ EVAL-FIX3 (G4) — إدراج بالجملة عبر نواة SQLAlchemy (executemany)
                # بدل تمثيل كل شمعة ككائن ORM في خريطة الهوية: 66k كائن كانت
                # تستهلك ذروة ~100MB لكل كتابة رمز كاملة (×3 خيوط جلب متزامنة
                # = قمة تقتل عامل uvicorn المالك بالـOOM فتتيم التشغيلة).
                # نفس المعاملة ونفس دلالات S1 حرفياً — الذاكرة وحدها تغيّرت.
                now_ts = _utcnow()
                await session.execute(
                    insert(Candle),
                    [
                        {
                            "symbol": symbol, "timeframe": timeframe,
                            "open_time": t,
                            "open": float(by_time[t]["open"]),
                            "high": float(by_time[t]["high"]),
                            "low": float(by_time[t]["low"]),
                            "close": float(by_time[t]["close"]),
                            "volume": float(by_time[t].get("volume") or 0.0),
                            "source": source, "stored_at": now_ts,
                        }
                        for t in missing
                    ],
                )
                await session.commit()
            return {"inserted": len(missing), "skipped": len(times) - len(missing)}


async def lock_series_source(symbol: str, timeframe: str) -> Optional[str]:
    """مصدر المتسلسلة المقفول (إن وُجدت أي شمعة) — S3: الإحالة الكاملة قبل أول كتابة فقط."""
    maker = _get_session_maker()
    async with maker() as session:
        row = (await session.execute(
            select(Candle.source).where(
                Candle.symbol == symbol, Candle.timeframe == timeframe
            ).limit(1)
        )).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# القراءة
# ---------------------------------------------------------------------------
async def read_range(symbol: str, timeframe: str,
                     from_ms: int, to_ms: int,
                     limit: Optional[int] = None) -> List[Dict]:
    """قراءة نطاق من المتجر — مصدر المتسلسلة يعاد مع البيانات (حارس الهوية)."""
    maker = _get_session_maker()
    async with maker() as session:
        q = (
            select(Candle)
            .where(
                Candle.symbol == symbol, Candle.timeframe == timeframe,
                Candle.open_time >= from_ms, Candle.open_time <= to_ms,
            )
            .order_by(Candle.open_time.asc())
        )
        if limit:
            q = q.limit(limit)
        rows = (await session.execute(q)).scalars().all()
    return [
        {
            "open_time": int(r.open_time), "open": float(r.open),
            "high": float(r.high), "low": float(r.low), "close": float(r.close),
            "volume": float(r.volume), "source": r.source,
        }
        for r in rows
    ]


async def series_summary(symbol: Optional[str] = None, timeframe: Optional[str] = None,
                         offset: int = 0, limit: int = 50) -> Dict:
    """تغطية كل متسلسلة (أو متسلسلة بعينها) — E36."""
    maker = _get_session_maker()
    async with maker() as session:
        q = select(
            Candle.symbol, Candle.timeframe, Candle.source,
            func.count(Candle.id), func.min(Candle.open_time), func.max(Candle.open_time),
        ).group_by(Candle.symbol, Candle.timeframe, Candle.source)
        if symbol:
            q = q.where(Candle.symbol == symbol)
        if timeframe:
            q = q.where(Candle.timeframe == timeframe)
        total_q = select(func.count()).select_from(
            select(Candle.symbol, Candle.timeframe).distinct().subquery()
        )
        total_series = (await session.execute(total_q)).scalar() or 0
        total_candles = (await session.execute(select(func.count(Candle.id)))).scalar() or 0
        q = q.order_by(Candle.symbol.asc()).offset(offset).limit(limit)
        rows = (await session.execute(q)).fetchall()
    series = []
    for sym, tf, src, cnt, first_t, last_t in rows:
        cov = await inspect_coverage(sym, tf)
        gaps = cov["gaps"]
        status = "gapped" if gaps else ("full" if cov["count"] else "partial")
        series.append({
            "symbol": sym, "timeframe": tf, "source": src,
            "first_open_time": int(first_t), "last_open_time": int(last_t),
            "candle_count": int(cnt), "internal_gaps": len(gaps),
            "gap_ranges": gaps or None, "coverage_status": status,
        })
    return {
        "series_count": int(total_series),
        "total_candles": int(total_candles),
        "series": series,
    }


async def store_size_bytes() -> int:
    """الحجم الفيزيائي التقديري للمتجر."""
    maker = _get_session_maker()
    async with maker() as session:
        try:
            row = (await session.execute(
                text("SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()")
            )).fetchone()
            return int(row[0]) if row and row[0] else 0
        except Exception:  # noqa: BLE001 — PostgreSQL أو أي خلفية أخرى
            return 0


# ---------------------------------------------------------------------------
# S4 — إعادة الربط الكاملة (المسار الوحيد الذي يمس بيانات قائمة)
# ---------------------------------------------------------------------------
async def resync_series(symbol: str, timeframe: str, target_source: str,
                        reason: str, by: str = "owner") -> int:
    """إحالة المتسلسلة القديمة (تُسجَّل أرشيفاً في سجل resync) ثم حذفها الفيزيائي —
    الجلب الجديد يكتب متسلسلة نقية من المصدر الجديد. بأمر صريح فقط."""
    async with _series_lock(symbol, timeframe):
        maker = _get_session_maker()
        async with maker() as session:
            stats = (await session.execute(
                select(func.count(Candle.id), func.min(Candle.open_time),
                       func.max(Candle.open_time), Candle.source)
                .where(Candle.symbol == symbol, Candle.timeframe == timeframe)
            )).fetchone()
            count, first_t, last_t, old_source = stats
            if not count:
                raise AppError(
                    "STORE_SERIES_NOT_FOUND",
                    f"متسلسلة غير موجودة في المتجر: {symbol} {timeframe}",
                )
            session.add(StoreResyncLog(
                scope="series", symbol=symbol, timeframe=timeframe,
                target_source=target_source, reason=reason, by=by,
                status="done",
                detail={
                    "archived": {
                        "old_source": old_source, "candles": int(count),
                        "first": int(first_t), "last": int(last_t),
                    }
                },
            ))
            await session.execute(
                text("DELETE FROM candles WHERE symbol=:s AND timeframe=:tf"),
                {"s": symbol, "tf": timeframe},
            )
            await session.commit()
            return int(count)


async def resync_range(date_from: str, date_to: str, reason: str,
                       by: str = "owner") -> int:
    """إعادة مزامنة نطاق زمني — تسجيل الأمر (الفعل الفعلي يحدث عبر الجلب القادم)."""
    maker = _get_session_maker()
    async with maker() as session:
        session.add(StoreResyncLog(
            scope="range", date_from=date_from, date_to=date_to,
            reason=reason, by=by, status="done",
        ))
        await session.commit()
    return 1


async def last_resync() -> Optional[Dict]:
    maker = _get_session_maker()
    async with maker() as session:
        row = (await session.execute(
            select(StoreResyncLog).order_by(StoreResyncLog.id.desc()).limit(1)
        )).scalar_one_or_none()
    if row is None:
        return None
    return {
        "ts": row.ts, "scope": row.scope, "reason": row.reason, "by": row.by,
    }
