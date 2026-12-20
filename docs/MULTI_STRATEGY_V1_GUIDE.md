# دليل منظومة تشغيل الاستراتيجيات المتعددة (`MULTI-STRATEGY-V1`)

## 1) الملخص المعماري
أصبحت المنظومة الآن جاهزة بالكامل لتشغيل **عدة استراتيجيات بالتوازي** داخل محرك الماسح (`Radar`) ومحرك التداول السبوت (`EXEC`) ومحرك الفيوتشر (`liquidity_auto`) مع:
- **إبقاء `RM1-V2` مفعّلة كما هي (`enabled_spot=true`, `enabled_futures=true`)** دون أي تغيير على شروطها أو سرعتها.
- **الأبطال الجدد (`TITAN-PRIME` · `AEGIS-TITAN` · `APEX-SNIPER`)** مُدمجون وجاهزون ومُطفؤون افتراضياً (`enabled_spot=false`, `enabled_futures=false`) لحين أمرك بتشغيل أيٍّ منهم.
- **مراكز مستقلة على نفس العملة** لاستراتيجيتين مختلفتين في **السبوت والفيوتشر معاً** (مع منع تكرار نفس الاستراتيجية على نفس العملة).
- **إدارة مستقلة لكل صفقة بقواعد استراتيجيتها الخاصة**:
  - `rm1_v2`: جني `5%/10%/15%` (`25%` لكل هدف) + تريلينق `10%` + خروج سلبية `4h+1h`.
  - `titan_prime_v1`: جني `5%` عند `+5%` (يقفل التعادل `BE 0%`) + إبقاء `95%` + تريلينق `9%` + خروج `S8`.
  - `aegis_titan_v1`: نفس `TITAN-PRIME` + وقف خسارة ثابت **`-5.0%`**.
  - `apex_sniper_v1`: جني مرحلتين `3.5%/8%` (`5%+5%`) مع قفل `BE 0%` + إبقاء `90%` + تريلينق `9%` + خروج `S8`.
- **كاش مشترك للشموع في الذاكرة (`0` نداءات Binance إضافية)** + `0.00ms` حمل إضافي عندما تكون الاستراتيجيات الإضافية مطفأة، وتقييم الثلاث استراتيجيات مجتمعةً في `~15ms` فقط عند تشغيلها.

---

## 2) نقاط التحكم الحيّة بالاستراتيجيات (بدون إعادة تشغيل)

### أ) عرض جميع الاستراتيجيات وحالتها
`GET /api/v1/exec/strategies`
```json
{
  "ok": true,
  "data": {
    "count": 4,
    "strategies": [
      {
        "strategy_key": "rm1_v2",
        "radar_label": "RADAR-RM1-2545",
        "display_name": "RM1-V2 (البطل الحي)",
        "enabled_spot": true,
        "enabled_futures": true,
        "max_open_positions": null,
        "quote_per_order": null,
        "symbol_whitelist": [],
        "open_positions_spot": 0,
        "risk_profile": { "...": "..." }
      }
    ]
  }
}
```

### ب) تشغيل/إيقاف أو تخصيص أي استراتيجية لحظياً
`PATCH /api/v1/exec/strategies/{strategy_key}`
- `strategy_key` ∈ `{ "rm1_v2", "titan_prime_v1", "aegis_titan_v1", "apex_sniper_v1" }`
- مثال لتشغيل `TITAN-PRIME` في السبوت والفيوتشر معاً بحجم `100 USDT` وسقف `10` صفقات:
```json
{
  "enabled_spot": true,
  "enabled_futures": true,
  "max_open_positions": 10,
  "quote_per_order": 100.0,
  "symbol_whitelist": []
}
```

---

## 3) حقول السجل الموحّد للواجهة الأمامية (Frontend)
أُضيف الحقلان **`strategy_key`** و **`strategy_name`** إلى جميع نقاط السجل الموحّد في السبوت والفيوتشر:
- **السبوت (`EXEC`)**:
  - `GET /api/v1/exec/positions` *(يدعم فلتر `?strategy_key=titan_prime_v1`)*
  - `GET /api/v1/exec/positions/{id}`
  - `GET /api/v1/exec/trades` *(يدعم فلتر `?strategy_key=titan_prime_v1`)*
  - `GET /api/v1/exec/orders`
  - `GET /api/v1/exec/performance/summary` → داخل كل عنصر في `positions[]`
- **الفيوتشر (`liquidity_auto`)**:
  - `GET /api/v1/liquidity-auto/trades`
  - `GET /api/v1/liquidity-auto/positions/live`
