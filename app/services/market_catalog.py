# app/services/market_catalog.py
"""✅ R70 §2.3 — سجل السوق الموحد market_symbols (خدمة قراءة مشتركة).

المصدر الواحد لحقيقة «ما العملات الموجودة ومتى أُدرجت»:
  * التحديث عند الإقلاع + كل 24 ساعة من exchangeInfo فقط.
  * التقييم يستهلكه (جلب السوق + محاذاة التاريخ C3) والماسح كذلك (القسم البارد).
  * النظافة التقنية منفصلة تماماً عن البلاك ليست الشرعية (§4.2).

جلب exchangeInfo يتم عبر نداء httpx مستقل خفيف (بلا لمس مسارات الجلب القائمة)
مع كشف بسيط ومهلة قصيرة — النداء مرة كل 24 ساعة فقط.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy import delete, func, select

from app.services.r70_db import r70_session_maker
from app.services.r70_boot_lock import catalog_write_lock
from app.models.store_models import MarketSymbol

logger = logging.getLogger(__name__)

BINANCE_EXCHANGE_INFO_URL = "https://api.binance.com/api/v3/exchangeInfo"
_MIRROR_URL = "https://data-api.binance.vision/api/v3/exchangeInfo"

STABLE_BASES = {"USDT", "USDC", "BUSD", "TUSD", "DAI", "FDUSD", "USDP", "EUR", "GBP", "TRY", "BRL", "ARS", "AEUR", "USD1", "XUSD", "EURI", "PYUSD"}

_last_refresh_ts: float = 0.0
_refresh_lock = asyncio.Lock()
_REFRESH_INTERVAL_S = 24 * 3600


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _is_technically_clean(base: str, quote: str, status: str) -> Tuple[bool, Optional[str]]:
    """النظافة التقنية (§3.1) — ليست حكماً شرعياً بل تشغيلياً."""
    if status != "TRADING":
        return False, "technical:delisted"
    up = base.upper().endswith(("UP", "DOWN")) and len(base) > 4
    if base.endswith("UP") or base.endswith("DOWN"):
        if len(base) > 3 and base[:-2].upper() in {"BTC", "ETH", "BNB", "SOL", "XRP", "TRX", "ADA", "DOT", "LINK", "LTC", "BCH", "DOGE", "MATIC", "SHIB", "AVAX"}:
            return False, "technical:derivative"
    if up:
        return False, "technical:derivative"
    if base.upper() in {"BULL", "BEAR"}:
        return False, "technical:derivative"
    bu = base.upper()
    if bu in STABLE_BASES and bu not in {"USDT", "USDC"}:
        return False, "technical:stablecoin"
    if quote.upper() in {"USDT", "USDC"} and bu == quote.upper():
        return False, "technical:stablecoin"
    return True, None


async def fetch_exchange_info(quote_asset: str = "USDT") -> List[dict]:
    """جلب exchangeInfo كاملاً (سبوت) — مع المرآة البديلة عند التعطل."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
        for url in (BINANCE_EXCHANGE_INFO_URL, _MIRROR_URL):
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
                out = []
                for s in data.get("symbols", []):
                    if s.get("quoteAsset", "").upper() != quote_asset.upper():
                        continue
                    if s.get("isSpotTradingAllowed") is False:
                        continue
                    out.append(
                        {
                            "symbol": s.get("symbol", ""),
                            "base": s.get("baseAsset", ""),
                            "quote": s.get("quoteAsset", "").upper(),
                            "status": s.get("status", ""),
                            "onboard_ms": int(s.get("onboardDate", 0) or 0),
                            "permissions": s.get("permissionSets", []) or s.get("permissions", []),
                        }
                    )
                return out
            except Exception as exc:  # noqa: BLE001
                logger.warning("market_catalog: فشل جلب exchangeInfo من %s: %s", url, exc)
                continue
    return []


async def _catalog_is_fresh(session) -> bool:
    """حداثة السجل من قاعدة البيانات نفسها — عبر العمليات (لا ذاكرة العامل)."""
    try:
        result = await session.execute(select(func.max(MarketSymbol.updated_at)))
        newest = result.scalar()
        if newest is None:
            return False
        if hasattr(newest, "tzinfo") and newest.tzinfo is not None:
            newest = newest.replace(tzinfo=None)
        return (_utcnow() - newest).total_seconds() < _REFRESH_INTERVAL_S
    except Exception:  # noqa: BLE001
        return False


def _upsert_symbol_stmt(dialect_name: str, values: dict):
    """INSERT ... ON CONFLICT (symbol) DO UPDATE — idempotent عبر اللهجتين."""
    if dialect_name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    ins = dialect_insert(MarketSymbol.__table__).values(**values)
    return ins.on_conflict_do_update(
        index_elements=[MarketSymbol.__table__.c.symbol],
        set_={
            "status": ins.excluded.status,
            "onboard_date": ins.excluded.onboard_date,
            "onboard_ms": ins.excluded.onboard_ms,
            "is_trading": ins.excluded.is_trading,
            "updated_at": ins.excluded.updated_at,
        },
    )


async def refresh_market_symbols(quote_asset: str = "USDT", force: bool = False) -> int:
    """تحديث سجل السوق (الإقلاع + كل 24 ساعة) — إضافة/تحديث بلا حذف (الأرشيف يبقى).

    R70FIX1 — ثلاث دروع ضد سباقات العمال المتعددين:
      1) قفل عابر للعمليات (advisory/flock) حول الكتابة كلها.
      2) حداثة تُقرأ من قاعدة البيانات (لا _last_refresh_ts الذاكرة) — العامل
         الثاني يرى تحديث الأول ويتخطى النداء على بايننس كلياً.
      3) upsert ON CONFLICT DO UPDATE — حتى لو تسابقت كتابتان تبقيان سليمتين.
    """
    global _last_refresh_ts
    # تخطٍّ سريع داخل العملية (بلا شبكة ولا قاعدة)
    if not force and (time.time() - _last_refresh_ts) < _REFRESH_INTERVAL_S:
        return -1
    maker = r70_session_maker()
    async with maker() as session:
        dialect_name = ""
        try:
            dialect_name = session.get_bind().dialect.name
        except Exception:  # noqa: BLE001
            dialect_name = "sqlite"
        async with catalog_write_lock(session):
            # حداثة عبر العمليات: عامل آخر حدّث السجل للتو → تخطٍّ كامل (وفّرنا نداء الشبكة)
            if not force and await _catalog_is_fresh(session):
                _last_refresh_ts = time.time()
                logger.info("↷ market_symbols: حديث بما يكفي (حدّثه عامل آخر) — تخطٍّ")
                return -2
            rows = await fetch_exchange_info(quote_asset)
            # جلب التسعير الآخر أيضاً حتى يكتمل السجل (USDT + USDC معاً)
            if quote_asset.upper() == "USDT":
                rows += await fetch_exchange_info("USDC")
            elif quote_asset.upper() == "USDC":
                rows += await fetch_exchange_info("USDT")
            if not rows:
                logger.warning("market_catalog: exchangeInfo فارغ — يبقى السجل كما هو")
                return 0
            now = _utcnow()
            for r in rows:
                onboard_ms = r["onboard_ms"]
                onboard_date = (
                    datetime.fromtimestamp(onboard_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
                    if onboard_ms else None
                )
                values = {
                    "symbol": r["symbol"],
                    "base": r["base"],
                    "quote": r["quote"],
                    "status": r["status"],
                    "onboard_date": onboard_date,
                    "onboard_ms": onboard_ms or None,
                    "is_trading": 1 if r["status"] == "TRADING" else 0,
                    "updated_at": now,
                }
                await session.execute(_upsert_symbol_stmt(dialect_name, values))
            await session.commit()
    _last_refresh_ts = time.time()
    logger.info("✅ market_symbols: حُدّث السجل (%d زوجاً)", len(rows))
    return len(rows)


async def get_market_preview(
    quote_asset: str = "USDT",
    blacklisted_bases: Optional[set] = None,
) -> Dict:
    """معاينة السوق بلا تشغيلة (E31) — العدد الكامل الديناميكي + عينة."""
    maker = r70_session_maker()
    async with maker() as session:
        result = await session.execute(
            select(MarketSymbol).where(MarketSymbol.quote == quote_asset.upper())
        )
        rows = result.scalars().all()
    total = len(rows)
    excluded_bl = 0
    excluded_tech = 0
    sample: List[dict] = []
    for r in sorted(rows, key=lambda x: x.symbol):
        if blacklisted_bases and r.base.upper() in blacklisted_bases:
            excluded_bl += 1
            continue
        clean, _ = _is_technically_clean(r.base, r.quote, r.status)
        if not clean:
            excluded_tech += 1
            continue
        if len(sample) < 20:
            sample.append({"symbol": r.symbol, "onboard_date": r.onboard_date})
    return {
        "quote_asset": quote_asset.upper(),
        "market_total": total,
        "eligible_total": total - excluded_bl - excluded_tech,
        "excluded": {
            "blacklist_count": excluded_bl,
            "technical_count": excluded_tech,
        },
        "sample": sample,
        "generated_at": _utcnow(),
    }


async def list_eligible_symbols(
    quote_asset: str = "USDT",
    blacklisted_bases: Optional[set] = None,
) -> Tuple[List[dict], List[dict]]:
    """قائمة العملات المؤهلة + المستبعدات بأسبابهن الصريحة (§3.1 — لا تختفي عملة بصمت).

    Returns:
        (eligible, excluded) — eligible: [{symbol, base, onboard_date, onboard_ms}]
        excluded: [{symbol, reason, detail}]
    """
    maker = r70_session_maker()
    async with maker() as session:
        result = await session.execute(
            select(MarketSymbol).where(MarketSymbol.quote == quote_asset.upper())
        )
        rows = result.scalars().all()
    eligible: List[dict] = []
    excluded: List[dict] = []
    bl = blacklisted_bases or set()
    for r in rows:
        base_u = r.base.upper()
        if base_u in bl:
            excluded.append({"symbol": r.symbol, "reason": "blacklist:sharia", "detail": None})
            continue
        clean, reason = _is_technically_clean(r.base, r.quote, r.status)
        if not clean:
            excluded.append({"symbol": r.symbol, "reason": reason, "detail": None})
            continue
        eligible.append(
            {
                "symbol": r.symbol,
                "base": r.base,
                "onboard_date": r.onboard_date,
                "onboard_ms": r.onboard_ms,
            }
        )
    eligible.sort(key=lambda x: x["symbol"])
    excluded.sort(key=lambda x: x["symbol"])
    return eligible, excluded


async def get_onboard_map(quote_asset: str = "USDT") -> Dict[str, dict]:
    """خريطة symbol → {onboard_date, onboard_ms, status} للسوق المطلوب."""
    maker = r70_session_maker()
    async with maker() as session:
        result = await session.execute(
            select(MarketSymbol).where(MarketSymbol.quote == quote_asset.upper())
        )
        rows = result.scalars().all()
    return {
        r.symbol: {
            "onboard_date": r.onboard_date,
            "onboard_ms": r.onboard_ms,
            "status": r.status,
            "base": r.base,
        }
        for r in rows
    }


async def startup_refresh() -> None:
    """تحديث السجل عند الإقلاع (defensive — لا يكسر الإقلاع أبداً)."""
    try:
        await refresh_market_symbols(force=False)
    except Exception:  # noqa: BLE001
        logger.exception("market_catalog startup refresh failed (non-fatal)")
