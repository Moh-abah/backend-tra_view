# 📘 تقرير تكامل وكيل الواجهة الأمامية (Frontend Agent Report) — منظومة الاستراتيجيات المتعددة `V4.1`

> **تاريخ الاعتماد:** `2026-12-20` · **الحالة:** منشور ومفعّل حيّاً على السيرفر (`100%` جاهز للربط الفوري).
> **الملفات المرجعية في الباك-ند:** `app/services/strategy/live_registry.py` · `app/services/strategy/presets.py` · `app/routers/exec.py` · `app/engines/radar_supervisor.py` · `app/engines/exec_supervisor.py`

---

## 1) الاستراتيجيات المسجّلة في المحرك الحي (الثلاثي المفعّل + الاحتياط)

| `strategy_key` | الاسم المختصر (`short_name`) | الاسم الكامل (`display_name`) | الحالة الافتراضية الحيّة | اللون المقترح للشارة (Badge) |
|---|---|---|---|---|
| `rm1_v2` | `RM1-p200` | `RM1-V2 p200 (البطل الحي)` | ✅ **مفعّلة** | أزرق (`#3B82F6`) |
| `rm1_p25_v1` | `RM1-p25` | `RM1-P25 ⚡ (المتوازن p25)` | ✅ **مفعّلة** | سماوي/تركوازي (`#06B6D4`) |
| `titan_prime_v1` | `TITAN-V4.1` | `TITAN-PRIME V4.1 🏆 (تايتن-برايم V4.1)` | ✅ **مفعّلة** | ذهبي/كهرماني (`#F59E0B`) |
| `aegis_titan_v1` | `AEGIS-TITAN V4` | `AEGIS-TITAN V4 🛡️ (إيجيس-تايتن V4)` | ⏸️ مطفأة (قابلة للتفعيل) | أخضر زمردي (`#10B981`) |
| `apex_sniper_v1` | `APEX-SNIPER V4` | `APEX-SNIPER V4 🎯 (أبيكس-سنايبر V4)` | ⏸️ مطفأة (قابلة للتفعيل) | بنفسجي (`#8B5CF6`) |

> **مهم جداً:** يمكن للثلاث استراتيجيات (أو أكثر) فتح مراكز مستقلة **في نفس العملة وفي نفس اللحظة**؛ لكل مركز سجل مستقل في قاعدة البيانات ومفتاح `strategy_key` خاص، وتُدار أهدافه (`TP` / `BE 0%` / `SL -5%` / `Trailing` / خروج الماكد) بشكل مستقل تماماً.

---

## 2) نقاط النهاية الرسمية (API Endpoints)

### أ) جلب قائمة الاستراتيجيات وحالتها ومراكزها وعوائدها لحظياً
- **`GET /api/v1/exec/strategies`**
- **نموذج الاستجابة (`data.strategies[]`):**
```json
{
  "ok": true,
  "data": {
    "count": 5,
    "strategies": [
      {
        "strategy_key": "titan_prime_v1",
        "radar_label": "RADAR-TITAN-PRIME",
        "display_name": "TITAN-PRIME V4.1 🏆 (تايتن-برايم V4.1)",
        "short_name": "TITAN-V4.1",
        "enabled_spot": true,
        "enabled_futures": true,
        "max_open_positions": null,
        "quote_per_order": null,
        "symbol_whitelist": [],
        "open_positions_spot": 2,
        "closed_trades_spot": 8,
        "winning_trades_spot": 5,
        "win_rate_spot": 62.5,
        "realized_pnl_usd_spot": 42.80,
        "risk_profile": {
          "partial_tp_levels": [{"profit_pct": 5.0, "close_pct": 5.0}],
          "trailing_stop_enabled": true,
          "trailing_stop_pct": 9.0,
          "tp_step_sl_enabled": true,
          "hard_sl_pct": null,
          "exit_mode": "s8_cb45_or_4h613_neg",
          "max_entry_candle_jump_pct": 3.5,
          "pump_guard_cooldown_hours": 12.0,
          "trailing_reclaim_bars": 3
        },
        "description": "..."
      }
    ]
  }
}
```

### ب) تشغيل / إيقاف استراتيجية من الواجهة فوراً (بدون إعادة تشغيل السيرفر!)
- **`PATCH /api/v1/exec/strategies/{strategy_key}`**
- **مثال — إيقاف `titan_prime_v1` فورياً:**
```json
{
  "enabled_spot": false,
  "enabled_futures": false
}
```
- **مثال — تخصيص حجم الصفقة أو سقف المراكز لاستراتيجية محددة:**
```json
{
  "enabled_spot": true,
  "max_open_positions": 10,
  "quote_per_order": 50.0
}
```
*(تُحفظ التعديلات فوراً في `PostgreSQL` وتُفعَّل في النبضة التالية للرادار والمنفّذ خلال `<= 2` ثانية!)*

### ج) المراكز المفتوحة والصفقات المغلقة والأوامر (حقل الاستراتيجية الجديد)
جميع نقاط النهاية التالية تعيد الآن تلقائياً الحقلين **`strategy_key`** و**`strategy_name`** لكل صف:
- **`GET /api/v1/exec/positions`** (المراكز المفتوحة)
- **`GET /api/v1/exec/trades`** (الصفقات المغلقة)
- **`GET /api/v1/exec/orders`** (سجل الأوامر)
- **`GET /api/v1/exec/performance/summary`** (ملخص الأداء)
- **`GET /api/v1/strategies/presets`** (قوالب الباك-تست المحدّثة بما فيها **`TITAN-PRIME V4.1`**)

---

## 3) المطلوب من وكيل الواجهة الأمامية (UI Checklist)

1. **لوحة إدارة الاستراتيجيات (Strategy Control Panel):**
   - بطاقة لكل استراتيجية من `GET /api/v1/exec/strategies` تعرض:
     - الاسم والشارة (`display_name` / `short_name`) + الوصف (`description`).
     - **زر تشغيل/إيقاف فوري (Toggle Switch)** يرسل `PATCH /api/v1/exec/strategies/{strategy_key}` (`enabled_spot` / `enabled_futures`).
     - عدّاد المراكز المفتوحة (`open_positions_spot`) + الربح غير المحقق (`unrealized_pnl_usd_spot`) + الربح المحقق (`realized_pnl_usd_spot`) + نسبة النجاح (`win_rate_spot` و`closed_trades_spot`).
     - حقول اختيارية: سقف المراكز (`max_open_positions`) وحجم الصفقة (`quote_per_order`).
2. **عمود/شارة الاستراتيجية بجوار كل صفقة مفتوحة ومغلقة:**
   - في جدول المراكز المفتوحة (`/positions`) والصفقات المغلقة (`/trades`) والأوامر (`/orders`):
     - أضف عمود **`الاستراتيجية`** يعرض شارة ملوّنة (`short_name` / `strategy_name`) بجوار رمز العملة.
     - أضف **فلتر تصفية حسب الاستراتيجية** (`الكل` / `RM1-p200` / `RM1-p25` / `TITAN-V4.1` / ...).
   - **تنبيه مفتاح صف الجدول (`React key`):** استخدم `position.id` (وليس `position.symbol` وحده!) لأن نفس العملة قد تظهر بأكثر من صف إذا دخلت فيها أكثر من استراتيجية في وقت واحد.
