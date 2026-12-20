# app/services/strategy/live_registry.py
"""✅ MULTI-STRATEGY-V1 — السجل المركزي الموحّد للاستراتيجيات الحية + مقيّم مصفوفة الماكدات السريع.

يحقق المتطلبات المعتمدة من المالك:
  1. الإبقاء على RM1-V2 (RADAR-RM1-2545) تعمل كما هي 100% دون أي تعديل على منطقها.
  2. تجهيز الأبطال الجدد (TITAN-PRIME · AEGIS-TITAN · APEX-SNIPER) مطفأين افتراضياً
     (enabled_spot=False, enabled_futures=False) وجاهزين للتشغيل الفوري بضغطة زر.
  3. مفتاحان مستقلان لكل استراتيجية (enabled_spot · enabled_futures) + سقف مراكز وحجم
     صفقة وقائمة عملات اختيارية لكل استراتيجية (مع افتراضي موحّد من الإعدادات العامة).
  4. قواعد إدارة صفقة وخروج مستقلة لكل استراتيجية (TP / BE TP-Step-SL / Hard SL / Trailing / S8).
  5. مشاركة كاملة لحلقات الشموع في الذاكرة (Zero extra Binance API calls!) و0.00ms حمل
     إضافي عندما تكون RM1-V2 وحدها مفعّلة.
"""
from __future__ import annotations

import logging
import os
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ===========================================================================
# 1) الكتالوج الرسمي للاستراتيجيات الحية (المطابق 100% لـ 84 باك-تست رسمي)
# ===========================================================================
DEFAULT_LIVE_STRATEGY_KEY = "rm1_v2"
RM1_RADAR_LABEL = "RADAR-RM1-2545"

LIVE_STRATEGY_CATALOG: Dict[str, Dict[str, Any]] = {
    "rm1_v2": {
        "strategy_key": "rm1_v2",
        "radar_label": "RADAR-RM1-2545",
        "display_name": "RM1-V2 p200 (متوقفة — p200)",
        "short_name": "RM1-p200",
        "engine": "rm1_native",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,   # None = يرث السقف العام
        "quote_per_order": None,      # None = يرث الحجم العام
        "symbol_whitelist": [],       # [] = كل السوق
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 25.0},
                {"profit_pct": 10.0, "close_pct": 25.0},
                {"profit_pct": 15.0, "close_pct": 25.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 10.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "macd_4h_1h_2bars",
        },
        "description": "الاستراتيجية الحية الأساسية (RM1-2545 · ترند p200): قمع 9 بوابات + جني 5/10/15% (25% لكل هدف) + تريلينق 10% + خروج سلبية 4h+1h.",
    },
    "rm1_p25_v1": {
        "strategy_key": "rm1_p25_v1",
        "radar_label": "RADAR-RM1-P25",
        "display_name": "RM1-P25 ⚡ (المتوازن p25)",
        "short_name": "RM1-p25",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 25.0},
                {"profit_pct": 10.0, "close_pct": 25.0},
                {"profit_pct": 15.0, "close_pct": 25.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 10.0,
            "tp_step_sl_enabled": False,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "macd_4h_1h_2bars",
        },
        "entry_variant": "rm1_p25",
        "description": "النسخة المطوّرة من RM1 (ترند p25 السريع · +306.54% على 22 عملة · 18/22 رابحة · PF 1.53 · MDD 4.42%): نفس قمع RM1 ذي الـ 9 بوابات مع ترند فركتالي p25 لالتقاط الاختراقات أبكر في المناطق الصاعدة.",
    },
    "titan_prime_v1": {
        "strategy_key": "titan_prime_v1",
        "radar_label": "RADAR-TITAN-PRIME",
        "display_name": "TITAN-PRIME V4.1 🏆 (تايتن-برايم V4.1)",
        "short_name": "TITAN-V4.1",
        "engine": "macd_matrix_v3",
        "enabled_spot": True,
        "enabled_futures": True,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg",
            "max_entry_candle_jump_pct": 3.5,
            "pump_guard_cooldown_hours": 12.0,
            "trailing_reclaim_bars": 3,
        },
        "entry_variant": "titan_prime",
        "description": "البطل #1 المعتمد V4.1 (+851.99% خام / +761.79% صافي · PF 2.46 · MDD 3.77% · WR 53.22% · 139.8 يوم نشاط فعلي فقط): PG 3.5%/12h + PPDD شمعتين + H5/H2b + S1 + F08 + 1m/5m + جني 5% عند +5% لقفل BE 0% وإبقاء 95% للصاروخ + تريلينق 9% + خروج S8.",
    },
    "aegis_titan_v1": {
        "strategy_key": "aegis_titan_v1",
        "radar_label": "RADAR-AEGIS-TITAN",
        "display_name": "AEGIS-TITAN V4 🛡️ (إيجيس-تايتن V4)",
        "short_name": "AEGIS-TITAN V4",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 5.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": 5.0,
            "exit_mode": "s8_cb45_or_4h613_neg",
            "max_entry_candle_jump_pct": 4.0,
            "pump_guard_cooldown_hours": 12.0,
        },
        "entry_variant": "aegis_titan",
        "description": "البطل #2 V4 (+809.68% / +714.68% صافي · PF 2.27 · أقل MDD 3.84% · درع SL -5%): ترقية V4 بحارس PG 4%/12h + نفس دخول وخروج TITAN-PRIME V4 + وقف خسارة ثابت -5.0%.",
    },
    "apex_sniper_v1": {
        "strategy_key": "apex_sniper_v1",
        "radar_label": "RADAR-APEX-SNIPER",
        "display_name": "APEX-SNIPER V4 🎯 (أبيكس-سنايبر V4)",
        "short_name": "APEX-SNIPER V4",
        "engine": "macd_matrix_v3",
        "enabled_spot": False,
        "enabled_futures": False,
        "max_open_positions": None,
        "quote_per_order": None,
        "symbol_whitelist": [],
        "risk_profile": {
            "partial_tp_levels": [
                {"profit_pct": 3.5, "close_pct": 5.0},
                {"profit_pct": 8.0, "close_pct": 5.0},
            ],
            "trailing_stop_enabled": True,
            "trailing_stop_pct": 9.0,
            "tp_step_sl_enabled": True,
            "tp_step_sl_be_offset_pct": 0.0,
            "hard_sl_pct": None,
            "exit_mode": "s8_cb45_or_4h613_neg",
            "max_entry_candle_jump_pct": 4.0,
            "pump_guard_cooldown_hours": 12.0,
        },
        "entry_variant": "apex_sniper",
        "description": "البطل #4 V4 (+721.13% · WR 55.14% · ARB +87.25%/94.4% · ENA +97.98%): ترقية V4 بحارس PG 4%/12h + S1 + F08 + 1m_12_26<1h + جني مرحلتين 3.5%/8% (5%+5%) وقفل BE 0% وإبقاء 90% + تريلينق 9% + خروج S8.",
    },
}

_LABEL_TO_KEY: Dict[str, str] = {
    v["radar_label"].upper(): k for k, v in LIVE_STRATEGY_CATALOG.items()
}
_LABEL_TO_KEY["RM1_2545"] = "rm1_v2"
_LABEL_TO_KEY["RM1-2545"] = "rm1_v2"
_LABEL_TO_KEY["RM1_V2"] = "rm1_v2"
_LABEL_TO_KEY["RM1_P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["RM1-P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["RADAR-RM1-P25"] = "rm1_p25_v1"
_LABEL_TO_KEY["TITAN_PRIME"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME"] = "titan_prime_v1"
_LABEL_TO_KEY["TITAN-PRIME-V4.1"] = "titan_prime_v1"
_LABEL_TO_KEY["AEGIS_TITAN"] = "aegis_titan_v1"
_LABEL_TO_KEY["AEGIS-TITAN"] = "aegis_titan_v1"
_LABEL_TO_KEY["APEX_SNIPER"] = "apex_sniper_v1"
_LABEL_TO_KEY["APEX-SNIPER"] = "apex_sniper_v1"


def strategy_key_from_radar_label(label: Optional[str]) -> str:
    """تحويل اسم استراتيجية الرادار أو الاسم المختصر إلى strategy_key المعياري."""
    if not label:
        return DEFAULT_LIVE_STRATEGY_KEY
    raw = str(label).strip()
    up = raw.upper()
    if raw in LIVE_STRATEGY_CATALOG:
        return raw
    if up in _LABEL_TO_KEY:
        return _LABEL_TO_KEY[up]
    for k, v in LIVE_STRATEGY_CATALOG.items():
        if k.upper() == up or v["short_name"].upper() == up:
            return k
    return DEFAULT_LIVE_STRATEGY_KEY


def strategy_radar_label(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["radar_label"]


def strategy_display_name(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["display_name"]


def strategy_short_name(strategy_key: Optional[str]) -> str:
    k = strategy_key_from_radar_label(strategy_key)
    return LIVE_STRATEGY_CATALOG.get(k, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])["short_name"]


def is_multi_strategy_radar_label(label: Optional[str]) -> bool:
    if not label:
        return False
    return str(label).strip().upper() in _LABEL_TO_KEY


# ===========================================================================
# 2) كاش الإعدادات الحية (قراءة فائقة السرعة بدون إبطاء الماسح أو المنفذ)
# ===========================================================================
_CFG_CACHE_TTL_SEC = 2.0
_cfg_cache_ts: float = 0.0
_cfg_cache_val: Optional[Dict[str, Dict[str, Any]]] = None


def _merge_overrides(overrides: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    raw_ov = overrides if isinstance(overrides, dict) else {}
    for key, base in LIVE_STRATEGY_CATALOG.items():
        item = deepcopy(base)
        ov = raw_ov.get(key)
        if isinstance(ov, dict):
            for field in ("enabled_spot", "enabled_futures"):
                if field in ov and ov[field] is not None:
                    item[field] = bool(ov[field])
            if "max_open_positions" in ov:
                v = ov["max_open_positions"]
                item["max_open_positions"] = int(v) if (v is not None and int(v) > 0) else None
            if "quote_per_order" in ov:
                v = ov["quote_per_order"]
                item["quote_per_order"] = float(v) if (v is not None and float(v) > 0) else None
            if "symbol_whitelist" in ov and isinstance(ov["symbol_whitelist"], list):
                item["symbol_whitelist"] = sorted({
                    str(s).upper().strip() for s in ov["symbol_whitelist"] if str(s).strip()
                })
        merged[key] = item
    return merged


def invalidate_strategy_cache() -> None:
    global _cfg_cache_ts, _cfg_cache_val
    _cfg_cache_ts = 0.0
    _cfg_cache_val = None


def get_all_live_strategies_sync(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """قراءة سريعة (Cached 2s) لجميع الاستراتيجيات الحية — مناسبة لخيط الفيوتشر المتزامن."""
    global _cfg_cache_ts, _cfg_cache_val
    now = time.monotonic()
    if not force and _cfg_cache_val is not None and (now - _cfg_cache_ts) < _CFG_CACHE_TTL_SEC:
        return _cfg_cache_val

    overrides: Optional[Dict[str, Any]] = None
    db_url = os.environ.get("DATABASE_URL") or ""
    if db_url and "postgres" in db_url.lower():
        try:
            import psycopg2  # type: ignore
            pg_url = db_url.replace("+asyncpg", "").replace("+psycopg", "")
            conn = psycopg2.connect(pg_url, connect_timeout=3)
            try:
                conn.set_session(readonly=True, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute("SELECT strategy_configs FROM exec_settings WHERE id = 1 LIMIT 1")
                    row = cur.fetchone()
                    if row and isinstance(row[0], dict):
                        overrides = row[0]
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            overrides = None

    merged = _merge_overrides(overrides)
    _cfg_cache_val = merged
    _cfg_cache_ts = now
    return merged


async def get_all_live_strategies(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """قراءة غير متزامنة (Cached 2s) لجميع الاستراتيجيات الحية من exec_settings.strategy_configs."""
    global _cfg_cache_ts, _cfg_cache_val
    now = time.monotonic()
    if not force and _cfg_cache_val is not None and (now - _cfg_cache_ts) < _CFG_CACHE_TTL_SEC:
        return _cfg_cache_val

    overrides: Optional[Dict[str, Any]] = None
    try:
        from app.models.exec_models import ExecSettings
        from app.services.r70_db import r70_session_maker
        maker = r70_session_maker()
        async with maker() as session:
            row = await session.get(ExecSettings, 1)
            if row is not None and isinstance(getattr(row, "strategy_configs", None), dict):
                overrides = dict(row.strategy_configs)
    except Exception:  # noqa: BLE001
        overrides = None

    merged = _merge_overrides(overrides)
    _cfg_cache_val = merged
    _cfg_cache_ts = now
    return merged


async def update_live_strategy_config(strategy_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    """تحديث إعدادات استراتيجية حية (enabled_spot / enabled_futures / max_open_positions / quote_per_order / symbol_whitelist)."""
    from app.models.exec_models import ExecSettings
    from app.services.r70_db import r70_session_maker

    key = strategy_key_from_radar_label(strategy_key)
    if key not in LIVE_STRATEGY_CATALOG:
        raise KeyError(f"Unknown live strategy: {strategy_key}")

    maker = r70_session_maker()
    async with maker() as session:
        row = await session.get(ExecSettings, 1)
        if row is None:
            row = ExecSettings(id=1)
            session.add(row)
            await session.flush()
        cfgs = dict(getattr(row, "strategy_configs", None) or {})
        cur_ov = dict(cfgs.get(key) or {})
        for field in ("enabled_spot", "enabled_futures"):
            if field in patch and patch[field] is not None:
                cur_ov[field] = bool(patch[field])
        if "max_open_positions" in patch:
            v = patch["max_open_positions"]
            cur_ov["max_open_positions"] = int(v) if (v is not None and int(v) > 0) else None
        if "quote_per_order" in patch:
            v = patch["quote_per_order"]
            cur_ov["quote_per_order"] = float(v) if (v is not None and float(v) > 0) else None
        if "symbol_whitelist" in patch and patch["symbol_whitelist"] is not None:
            cur_ov["symbol_whitelist"] = sorted({
                str(s).upper().strip() for s in patch["symbol_whitelist"] if str(s).strip()
            })
        cfgs[key] = cur_ov
        row.strategy_configs = cfgs
        await session.commit()

    invalidate_strategy_cache()
    all_strats = await get_all_live_strategies(force=True)
    return all_strats[key]


def get_strategy_risk_profile(strategy_key: Optional[str], global_settings: Any = None) -> Dict[str, Any]:
    """إرجاع ملف إدارة المخاطرة الدقيق لصفقة تابعة للاستراتيجية المحددة.

    • لـ RM1-V2: يحترم التخصيصات الحية في global_settings (partial_tp_levels / trailing_stop_pct)
      حتى لا يتغير سلوك الاستراتيجية الأساسية قيد أنملة.
    • للأبطال الجدد (TITAN-PRIME / AEGIS-TITAN / APEX-SNIPER): يطبّق معادلاتهم المثبتة حرفياً
      (TP1 5% أو 3.5%/8% + قفل التعادل BE 0% + Hard SL -5% لـ AEGIS + تريلينق 9%).
    """
    key = strategy_key_from_radar_label(strategy_key)
    spec = LIVE_STRATEGY_CATALOG.get(key, LIVE_STRATEGY_CATALOG[DEFAULT_LIVE_STRATEGY_KEY])
    rp = deepcopy(spec["risk_profile"])
    if key == "rm1_v2" and global_settings is not None:
        raw_lvls = getattr(global_settings, "partial_tp_levels", None)
        if isinstance(raw_lvls, list) and raw_lvls:
            rp["partial_tp_levels"] = [dict(x) for x in raw_lvls]
        tr_on = getattr(global_settings, "trailing_stop_enabled", None)
        if tr_on is not None:
            rp["trailing_stop_enabled"] = bool(tr_on)
        tr_pct = getattr(global_settings, "trailing_stop_pct", None)
        if tr_pct is not None and float(tr_pct) > 0:
            rp["trailing_stop_pct"] = float(tr_pct)
    rp["strategy_key"] = key
    rp["display_name"] = spec["display_name"]
    rp["short_name"] = spec["short_name"]
    return rp


# ===========================================================================
# 3) مقيّم مصفوفة الـ 26 ماكد السريع للرادار الحي (Zero extra Binance API!)
# ===========================================================================
def _ema_np(arr: np.ndarray, span: int) -> np.ndarray:
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    out[0] = float(arr[0])
    for i in range(1, n):
        out[i] = alpha * float(arr[i]) + (1.0 - alpha) * out[i - 1]
    return out


def _macd_tuple(closes: np.ndarray, fast: int, slow: int, sig: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    if len(closes) < 3:
        z = np.zeros(max(1, len(closes)), dtype=np.float64)
        return z, z, z
    line = _ema_np(closes, fast) - _ema_np(closes, slow)
    signal = _ema_np(line, sig)
    hist = line - signal
    return line, signal, hist


def _resample_closes(candles: List[Dict[str, Any]], bucket_ms: int) -> np.ndarray:
    """تجميع سريع (Pure Python/NumPy) لإغلاقات فريم أعلى من شموع الرام بدون أي طلب شبكة."""
    if not candles:
        return np.array([], dtype=np.float64)
    buckets: List[float] = []
    last_b = -1
    for c in candles:
        ts = int(c.get("open_time") or c.get("timestamp") or 0)
        cl = float(c.get("close") or 0.0)
        if ts <= 0 or cl <= 0:
            continue
        b = ts // bucket_ms
        if b != last_b:
            buckets.append(cl)
            last_b = b
        else:
            buckets[-1] = cl
    return np.asarray(buckets, dtype=np.float64)


def _closes_from_candles(candles: List[Dict[str, Any]], live_close: Optional[float] = None) -> np.ndarray:
    if not candles:
        return np.array([], dtype=np.float64)
    arr = np.fromiter((float(c.get("close") or 0.0) for c in candles), dtype=np.float64)
    if live_close is not None and live_close > 0 and len(arr) > 0:
        arr[-1] = float(live_close)
    return arr


def _trf_p25_bullish(c15: List[Dict[str, Any]], live_close: Optional[float] = None) -> bool:
    """فحص انحياز الترند الفركتالي p25 (السعر فوق آخر خط مقاومة فركتالي p=25 على 15m/1m)."""
    if len(c15) < 60:
        return False
    highs = np.fromiter((float(c.get("high") or 0.0) for c in c15), dtype=np.float64)
    closes = _closes_from_candles(c15, live_close=live_close)
    p = 25
    n = len(highs)
    # البحث عن أحدث قمتين فركتاليتين (pivot high window = p)
    pivots: List[Tuple[int, float]] = []
    start = max(p, n - 400)
    for i in range(n - p - 1, start - 1, -1):
        val = highs[i]
        if val >= np.max(highs[i - p:i]) and val >= np.max(highs[i + 1:i + p + 1]):
            pivots.append((i, float(val)))
            if len(pivots) >= 2:
                break
    cur_px = float(closes[-1])
    if len(pivots) >= 2:
        (i2, v2), (i1, v1) = pivots[0], pivots[1]
        if i2 > i1:
            slope = (v2 - v1) / float(i2 - i1)
            upper_now = v2 + slope * float((n - 1) - i2)
            return cur_px > upper_now
    if len(pivots) == 1:
        return cur_px > pivots[0][1]
    return False


def _pump_guard_ok(c1h: List[Dict[str, Any]], live_close: Optional[float] = None, max_pct: float = 15.0) -> bool:
    """حارس البمب (أقل من +15% خلال آخر 24 ساعة)."""
    if len(c1h) < 25:
        return True
    cur = float(live_close) if (live_close and live_close > 0) else float(c1h[-1].get("close") or 0.0)
    ref = float(c1h[-25].get("close") or 0.0)
    if cur <= 0 or ref <= 0:
        return True
    return ((cur / ref) - 1.0) * 100.0 <= max_pct


def _spike_guard_v4_ok(
    c1m: List[Dict[str, Any]],
    live_close: Optional[float] = None,
    max_jump_pct: float = 4.0,
    cooldown_hours: float = 12.0,
) -> bool:
    """✅ V4 ANTI-SPIKE PUMP GUARD (PG 4.0% / 12.0h) — مطابق 100% لمحرك engine1.py (PUMP-GUARD1).

    يفحص شموع الدقيقة الأخيرة خلال نافذة التبريد (12 ساعة = 720 شمعة 1m):
      • لكل شمعة k: jump = max((C - O)/O, (C - prevC)/prevC) * 100
      • إذا قفزت أي شمعة دقيقة واحدة >= max_jump_pct (4.0%) خلال آخر 12 ساعة ⇒ يُرفض الدخول.
    """
    if not c1m or max_jump_pct <= 0.0:
        return True
    last_ts = int(c1m[-1].get("open_time") or c1m[-1].get("timestamp") or 0)
    cd_ms = int(round(max(0.0, cooldown_hours) * 3_600_000.0))
    n = len(c1m)
    start_idx = max(0, n - max(1, int(cooldown_hours * 60.0) + 5))
    prev_c = float(c1m[start_idx - 1].get("close") or 0.0) if start_idx > 0 else 0.0
    for idx in range(start_idx, n):
        bar = c1m[idx]
        ts = int(bar.get("open_time") or bar.get("timestamp") or 0)
        o = float(bar.get("open") or 0.0)
        c = float(live_close) if (idx == n - 1 and live_close and live_close > 0) else float(bar.get("close") or 0.0)
        if cd_ms > 0 and last_ts > 0 and ts > 0 and (last_ts - ts) >= cd_ms:
            prev_c = c
            continue
        j_oc = ((c - o) / o * 100.0) if o > 0.0 else 0.0
        j_cc = ((c - prev_c) / prev_c * 100.0) if prev_c > 0.0 else j_oc
        if max(j_oc, j_cc) >= max_jump_pct:
            return False
        prev_c = c
    return True


def evaluate_live_macd_strategies(
    *,
    symbol: str,
    enabled_strategies: List[Dict[str, Any]],
    c1m: List[Dict[str, Any]],
    c15: List[Dict[str, Any]],
    c1h: List[Dict[str, Any]],
    c4h: List[Dict[str, Any]],
    c1d: List[Dict[str, Any]],
    c3d: List[Dict[str, Any]],
    live_close: Optional[float],
    rm1_gates_detail: Optional[Dict[str, Any]] = None,
    exit_watch_keys: Optional[set] = None,
) -> Dict[str, Dict[str, Any]]:
    """تقييم متوازٍ فائق السرعة للاستراتيجيات الإضافية (TITAN-PRIME · AEGIS-TITAN · APEX-SNIPER)
    باستخدام الشموع الموجودة مسبقاً في الرام (صفر نداءات Binance إضافية!).

    يعيد قاموساً {strategy_key: {"buy_signal": bool, "sell_signal": bool, "candle_time": int, "price": float, "snapshot": dict}}.
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not enabled_strategies or not c1m or not c15 or not c1h or not c4h or not c1d:
        return results

    sym_u = str(symbol).upper().strip()
    active_for_sym = [
        st for st in enabled_strategies
        if st.get("engine") == "macd_matrix_v3"
        and (not st.get("symbol_whitelist") or sym_u in st["symbol_whitelist"])
    ]
    if not active_for_sym:
        return results

    last_1m_ts = int(c1m[-1].get("open_time") or 0)
    px = float(live_close) if (live_close and live_close > 0) else float(c1m[-1].get("close") or 0.0)
    if last_1m_ts <= 0 or px <= 0:
        return results

    # 1) استخراج مصفوفات الإغلاق (مرة واحدة فقط لكل الاستراتيجيات)
    cl_1m = _closes_from_candles(c1m, live_close=px)
    cl_5m = _resample_closes(c1m, 5 * 60_000)
    if len(cl_5m) > 0:
        cl_5m[-1] = px
    cl_15m = _closes_from_candles(c15, live_close=px)
    cl_1h = _closes_from_candles(c1h, live_close=px)
    cl_4h = _closes_from_candles(c4h, live_close=px)
    cl_1d = _closes_from_candles(c1d, live_close=px)
    cl_2d = _resample_closes(c1d, 2 * 86_400_000)
    if len(cl_2d) > 0:
        cl_2d[-1] = px
    cl_3d = _closes_from_candles(c3d, live_close=px) if c3d else _resample_closes(c1d, 3 * 86_400_000)
    cl_1w = _resample_closes(c1d, 7 * 86_400_000)
    if len(cl_1w) > 0:
        cl_1w[-1] = px
    cl_2w = _resample_closes(c1d, 14 * 86_400_000)
    if len(cl_2w) > 0:
        cl_2w[-1] = px
    cl_1mo = _resample_closes(c1d, 30 * 86_400_000)
    if len(cl_1mo) > 0:
        cl_1mo[-1] = px

    # 2) حساب مصفوفة الماكدات المطلوبة (مرة واحدة في الذاكرة)
    m_1m_6 = _macd_tuple(cl_1m, 6, 13, 4)
    m_1m_12 = _macd_tuple(cl_1m, 12, 26, 4)
    m_5m_6 = _macd_tuple(cl_5m, 6, 13, 4)
    m_5m_12 = _macd_tuple(cl_5m, 12, 26, 4)
    m_15m_6 = _macd_tuple(cl_15m, 6, 13, 4)
    m_15m_12 = _macd_tuple(cl_15m, 12, 26, 4)
    m_1h_6 = _macd_tuple(cl_1h, 6, 13, 4)
    m_1h_12 = _macd_tuple(cl_1h, 12, 26, 4)
    m_4h_6 = _macd_tuple(cl_4h, 6, 13, 4)
    m_4h_12 = _macd_tuple(cl_4h, 12, 26, 4)
    m_1d_6 = _macd_tuple(cl_1d, 6, 13, 4)
    m_1d_12 = _macd_tuple(cl_1d, 12, 26, 4)
    m_2d_6 = _macd_tuple(cl_2d, 6, 13, 4)
    m_2d_12 = _macd_tuple(cl_2d, 12, 26, 4)
    m_3d_5 = _macd_tuple(cl_3d, 5, 11, 4)
    m_3d_6 = _macd_tuple(cl_3d, 6, 13, 4)
    m_3d_12 = _macd_tuple(cl_3d, 12, 26, 4)
    m_1w_6 = _macd_tuple(cl_1w, 6, 13, 4)
    m_1w_12 = _macd_tuple(cl_1w, 12, 26, 4)
    m_1w_18 = _macd_tuple(cl_1w, 18, 39, 4)
    m_2w_12 = _macd_tuple(cl_2w, 12, 26, 2)
    m_1mo_12 = _macd_tuple(cl_1mo, 12, 26, 2)

    def _pos(m: Tuple[np.ndarray, np.ndarray, np.ndarray]) -> bool:
        return bool(len(m[2]) > 0 and m[2][-1] > 0.0)

    def _sign_safe_lt(lhs: float, rhs: float) -> bool:
        return True if rhs <= 0.0 else (lhs < rhs)

    # 3) البوابات الهيكلية المشتركة: PPDD 4h + p25 + Pump Guard 15%/24h + V4/V4.1 Anti-Spike PG
    gd = rm1_gates_detail or {}
    ppdd_g = gd.get("gate8_ppdd_4h") or {}
    ppdd_ok = bool(ppdd_g.get("passed", False))
    # ✅ V4.1 PPDD break_bars=2: التحقق أن الشمعة المغلقة السابقة أيضاً فوق مستوى PPDD إن توفر
    ppdd_lvl = float(ppdd_g.get("level") or ppdd_g.get("ppdd_level") or 0.0)
    ppdd_bb2_ok = ppdd_ok and (
        ppdd_lvl <= 0.0 or len(c1m) < 2 or float(c1m[-2].get("close") or 0.0) > ppdd_lvl
    )
    pump_ok = _pump_guard_ok(c1h, live_close=px, max_pct=15.0)
    spike_guard_v4_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=4.0, cooldown_hours=12.0)
    spike_guard_v41_ok = _spike_guard_v4_ok(c1m, live_close=px, max_jump_pct=3.5, cooldown_hours=12.0)
    p25_ok = _trf_p25_bullish(c15, live_close=px)

    # 3ب) بوابات RM1-P25 (نفس قمع RM1 ذي الـ 9 بوابات باستبدال p200 بـ p25!)
    rm1_p25_ok = (
        p25_ok
        and all(
            (gd.get(g) or {}).get("passed") is True
            for g in ("gate1_ll", "gate2_ema_price", "gate3_rsi_hold",
                      "gate4_macd_3d_1d", "gate5_macd_4h_1h", "gate7_adx_4h",
                      "gate8_ppdd_4h", "trailing_reclaim")
        )
        and ((gd.get("gate9_pump_guard") or {}).get("passed", True) is True)
    )

    # 4) شروط S1 الأساسية + التناغم (8/9)
    core_s1_ok = (
        _pos(m_1h_12)
        and _pos(m_4h_12)
        and _pos(m_4h_6) and float(m_4h_6[0][-1]) > 0.0
        and float(m_5m_6[1][-1]) > 0.0
        and _pos(m_1d_12)
        and _pos(m_3d_5) and (float(m_3d_5[0][-1]) > float(m_1d_12[0][-1]))
        and _pos(m_3d_6)
        and _pos(m_1w_12)
    )
    coherence_votes = sum(
        1 for m in (m_1h_6, m_1d_6, m_2d_6, m_2d_12, m_3d_12, m_1w_6, m_1w_18, m_2w_12, m_1mo_12)
        if _pos(m)
    )
    s1_ok = core_s1_ok and (coherence_votes >= 8)

    # 5) سُلّم منع القمم F08 (Sign-Safe)
    f08_ok = (
        _sign_safe_lt(float(m_15m_6[2][-1]), float(m_5m_12[1][-1]))
        and _sign_safe_lt(float(m_15m_12[2][-1]), float(m_1h_12[1][-1]))
        and _sign_safe_lt(float(m_15m_12[2][-1]), float(m_4h_6[1][-1]))
    )

    # 6) بوابات الدخول 1m/5m + إضافات V4.1 (H5 + H2b)
    gate_1m_lt_1h = _sign_safe_lt(float(m_1m_12[1][-1]), float(m_1h_12[1][-1]))
    gate_1m5m_pos = _pos(m_1m_6) and _pos(m_5m_6)
    v41_h5_ok = _sign_safe_lt(float(m_5m_6[2][-1]), float(m_15m_12[1][-1]))
    v41_h2b_ok = (float(m_15m_6[0][-1]) > 0.0) and (float(m_15m_12[0][-1]) > 0.0)

    # 7) شروط الخروج (S8 للأبطال + سلبية 4h+1h بشمعتين لـ RM1-P25 — فقط للعملات المفتوحة حالياً)
    s8_exit_fired = False
    rm1_exit_fired = False
    need_any_exit = bool(exit_watch_keys)
    if need_any_exit:
        both_neg_now = (not _pos(m_4h_12)) and (not _pos(m_1h_12))
        both_neg_prev = (len(m_4h_12[2]) >= 2 and m_4h_12[2][-2] <= 0.0 and len(m_1h_12[2]) >= 2 and m_1h_12[2][-2] <= 0.0)
        rm1_exit_fired = bool(both_neg_now and both_neg_prev)
        fast_4h_neg = (float(m_4h_6[0][-1]) < 0.0) and (not _pos(m_1h_6))
        s8_exit_fired = bool(rm1_exit_fired or fast_4h_neg)

    for st in active_for_sym:
        sk = st["strategy_key"]
        variant = st.get("entry_variant", "titan_prime")
        if variant == "rm1_p25":
            buy_ok = bool(rm1_p25_ok)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and rm1_exit_fired)
        elif variant == "titan_prime":
            # ✅ TITAN-PRIME V4.1 (+851.99% / PF 2.46 / MDD 3.77%): PG 3.5%/12h + PPDD BB2 + H5 + H2b
            buy_ok = bool(
                ppdd_bb2_ok and pump_ok and spike_guard_v41_ok and p25_ok
                and s1_ok and f08_ok and gate_1m_lt_1h and gate_1m5m_pos
                and v41_h5_ok and v41_h2b_ok
            )
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)
        elif variant == "aegis_titan":
            buy_ok = bool(ppdd_ok and pump_ok and spike_guard_v4_ok and p25_ok and s1_ok and f08_ok and gate_1m_lt_1h and gate_1m5m_pos)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)
        else:  # apex_sniper
            buy_ok = bool(ppdd_ok and pump_ok and spike_guard_v4_ok and p25_ok and s1_ok and f08_ok and gate_1m_lt_1h)
            sell_ok = bool(exit_watch_keys and (sk in exit_watch_keys) and s8_exit_fired)

        results[sk] = {
            "strategy_key": sk,
            "radar_label": st["radar_label"],
            "buy_signal": buy_ok,
            "sell_signal": sell_ok,
            "buy_candle_time": last_1m_ts,
            "sell_candle_time": last_1m_ts,
            "price": px,
            "signal_snapshot": {
                "price": px,
                "candle_time": last_1m_ts,
                "strategy_key": sk,
                "strategy_name": st["display_name"],
                "coherence_votes": coherence_votes,
                "ppdd_ok": ppdd_bb2_ok if variant == "titan_prime" else ppdd_ok,
                "p25_ok": p25_ok,
                "spike_guard_v4_ok": spike_guard_v41_ok if variant == "titan_prime" else spike_guard_v4_ok,
                "f08_ok": f08_ok,
                "gate_1m_lt_1h": gate_1m_lt_1h,
                "gate_1m5m_pos": gate_1m5m_pos,
                "v41_h5_ok": v41_h5_ok,
                "v41_h2b_ok": v41_h2b_ok,
            },
        }
    return results
