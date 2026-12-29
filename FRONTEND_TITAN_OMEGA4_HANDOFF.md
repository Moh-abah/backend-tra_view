# 📦 حزمة دمج الواجهة الأمامية (Frontend Handoff) — `🏆 TITAN-OMEGA_5A` + `🔥 TITAN-OMEGA-RSI3D` + `⚡ TITAN-OMEGA-DUAL`

> **الحالة:** مُحدّثة ومُنفّذة بالكامل في الباك-إند ومثبَتة بالتطابق الحرفي (`0.00%` فارق عن إثبات الـ `65` عملة × `403.6` يوم: **`+2,094.19%` صافي · `PF 2.480` · `WR 52.92%` · `1,147` صفقة · `86/86` صاروخ `R15` · `58/58` صاروخ `R20` · `54/65` عملة رابحة · محفظة `S20c +125.79%` بـ `MDD 5.23%` و`Calmar 20.80`**).
> **ترقية `OMEGA_5A` (2026-12-28 · صفر تغييرات كاسرة للـ API أو الـ slug!):** الإبقاء على نفس المعرّف `titan_omega4_v1` و`GET /api/v1/exec/omega4-status` بلا أي كسر في الواجهة، مع ترقية داخلية بـ `3` أسطر تربط قفل `H_A3 (BAR_B)` مباشرةً بتبريد `SIG_CD 12h` (بوسم سبب دقيق `H_A3_RSI_BAR_B` يظهر تلقائياً في `active_sig_cd` و`recent_blocks`) لمنع تسلّل الصفقات الخاسرة خلال `1–2` دقيقة بعد فكّ القفل (`+66.37%` صافي إضافي · `0` صاروخ مفقود).
> **التوافق الخلفي:** `100%` — جميع حقول `omega4_*` في الباك-تست معطّلة افتراضياً (`false`) لمنع أي تأثير على القوالب القديمة، و`🛡️ RM1-P25 V2` و`⚡ TITAN-SCALP 3/4` معزولتان بالكامل دون تعديل.

---

## 1️⃣ بطاقة الاستراتيجية الحية المعتمدة (`GET /api/v1/exec/strategies`)

تُضاف تلقائياً من الباك-إند في مصفوفة `data.strategies` على مستوى المنظومة كلها، بينما أُرشفت `titan_prime_6m5_v1` (`archived: true`) للرجوع التاريخي فقط:

| الحقل | القيمة الرسمية |
| :--- | :--- |
| `strategy_key` | `titan_omega4_v1` *(نفس المعرّف التقني لتوافق 100% بلا أي تعديل بالواجهة)* |
| `radar_label` | `RADAR-TITAN-OMEGA4` |
| `display_name` | `🏆 TITAN-OMEGA_5A (+2,094.19% · PF 2.48 · 86/86 صاروخ)` |
| `short_name` | `🏆 TITAN-OMEGA_5A` |
| `engine` | `macd_matrix_v3` |
| `entry_variant` | `titan_omega4` |
| `archived` | `false` (`titan_prime_6m5_v1` أصبحت `archived: true`) |
| `max_open_positions` / `quote_per_order` | `null` (ترث السقف والحجم العام المعتمد تلقائياً، وقابلة للتخصيص عبر `PATCH /api/v1/exec/strategies/titan_omega4_v1`) |

### مؤشرات `risk_profile` الجديدة داخل بطاقة `titan_omega4_v1`:
- `omega4_guards_enabled: true` · `omega4_sig_cd_hours: 12.0`
- `e1_zombie_exit_enabled: true` (`e1_min_hours: 24.0`, `e1_max_mfe_pct: 2.0`, `e1_max_pnl_pct: -2.5`)
- `e2_profit_floor_enabled: true` (`e2_arm_mfe_pct: 18.0`, `e2_lock_sl_pct: 9.0`)
- `daily_shooting_star_invalidate_above_high: false`

> [!TIP]
> في جدول البطاقات بالواجهة: اعرض شارة ذهبية `🏆 البطل الحي` لـ `titan_omega4_v1`، وشارة رمادية `📦 مؤرشفة` لكل استراتيجية تحمل `archived === true` (`titan_prime_v1`, `titan_prime_6m5_v1`).

---

## 2️⃣ نقطة النهاية الحية لأقفال وحجوب `TITAN-OMEGA_4`

### `GET /api/v1/exec/omega4-status`

تُرجع الحالة اللحظية لجميع أقفال التباطؤ (`BAR_B 48h / 6h`) والتهدئة الثابتة (`SIG_CD 12h FIXED`) وآخر الحجوب على مستوى السوق كله (صفر استعلامات ثقيلة — قراءة من الرام/ملف الحالة الدائم):

```json
{
  "ok": true,
  "data": {
    "strategy_key": "titan_omega4_v1",
    "now_ms": 1798416000000,
    "tracked_symbols": 74,
    "active_sig_cd_count": 3,
    "active_bar_b_count": 5,
    "active_sig_cd": [
      {
        "symbol": "EXAMPLEUSDT",
        "cd_until_ms": 1798459200000,
        "remaining_min": 719.5,
        "last_reason": "VOL_R3D55"
      }
    ],
    "active_bar_b": [
      {
        "symbol": "EXAMPLEUSDT",
        "bar_b_a3_48h": false,
        "bar_b_vol_6h": true,
        "last_reason": "H_VOL_BAR_B"
      }
    ],
    "recent_blocks": [
      {
        "symbol": "EXAMPLEUSDT",
        "reason": "BTC_BLEED_V2",
        "eval_ms": 1798415940000,
        "btc_ret_4h": -0.84,
        "btc_ret_12h": -1.31
      }
    ]
  }
}
```

### اقتراح العرض في لوحة المتابعة الحية:
- شريط مصغّر بجانب بطاقة `🏆 TITAN-OMEGA_4` يعرض:
  - عدّاد `⏳ تبريد 12س نشط: {active_sig_cd_count}` (ينبثق بجدول العملات والوقت المتبقي بالدقائق `remaining_min`).
  - عدّاد `🔒 تباطؤ BAR_B نشط: {active_bar_b_count}` (يُميّز بين `48س H_A3` و`6س H_VOL`).
  - قائمة آخر الحجوب الحية `recent_blocks` مع شارة السبب وعائد `BTC 4h/12h`.

---

## 3️⃣ حالة المركز المفتوح (`risk_state`) ولقطة الإشارة (`signal_snapshot.omega4`)

### أ) داخل `risk_state` لكل مركز مفتوح في كامل محركات التداول:
| المفتاح | النوع | العرض المقترح في بطاقة الصفقة المفتوحة |
| :--- | :--- | :--- |
| `e2_floor_armed` | `boolean` | عند `true`: شارة خضراء زمردية `🛡️ قاع ربح E2 مفعّل (+9%)` |
| `e2_floor_price` | `number \| null` | سعر وقف قاع الربح المحمي (`entry × 1.09`) يُعرض بجانب `be_stop_price` و`trailing_stop_price` |
| `e2_floor_triggered_at` | `string \| null` | طابع ISO عند تنفيذ الإغلاق على قاع الربح `+9%` |
| `e1_zombie_triggered_at` | `string \| null` | طابع ISO عند تنفيذ إغلاق الصفقة الخاملة `E1 (24س)` |

### ب) أسباب الإغلاق الجديدة (`source` / `reason_ar`):
- `e2_profit_floor` ← `🛡️ قاع الربح E2 (+9% بعد +18%)`
- `e1_zombie_exit` ← `⏱️ قص صفقة خاملة E1 (24س · MFE<+2%)`

### ج) داخل `signal_snapshot.omega4` لكل إشارة حية صادرة عن `RADAR-TITAN-OMEGA4`:
```json
{
  "passed": true,
  "reason_code": "PASS",
  "ex4_exempt": false,
  "bar_b_a3_latched": false,
  "bar_b_vol_latched": false,
  "sig_cd_active": false,
  "sig_cd_until_ms": null,
  "sig_cd_remaining_min": 0.0,
  "sig_cd_armed_now": false,
  "clauses": {
    "A1_R2": false,
    "A1_R3": false,
    "A3_1D12_RSI_RAW": false,
    "H_A3_RSI": false,
    "VOL_R3D55_RAW": false,
    "H_VOL_R3D55": false,
    "A5_VOL_SLOPE": false,
    "BTC_BLEED_V1": false,
    "BTC_BLEED_V2": false,
    "EX4_EXEMPT": false
  },
  "metrics": {
    "ppdd_level": 0.1425,
    "age_ppdd_h": 14.5,
    "age_1d12_h": 72.0,
    "age_r4h50_h": 16,
    "post_ppdd_dd_pk": -1.12,
    "post_ppdd_rsi1h_chg": 7.4,
    "b1_vr": 1.82,
    "rvol_1h": 2.15,
    "rsi_4h": 61.2,
    "rsi_3d": 51.8,
    "p25_slope_pct_h": 0.42,
    "btc_ret_4h": 0.35,
    "btc_ret_12h": 0.91
  }
}
```

---

## 4️⃣ الباك-تست: القالب الرسمي + حقول الكونفيق + أسباب الحجب والخروج + بيانات الرسم

### أ) القالب الرسمي الجديد في `GET /api/v1/strategies/presets`:
- **`id`:** `"titan_omega4_v1"`
- **`title`:** `"🏆 TITAN-OMEGA_5A (البطل الحي المعتمد · +2,094.19% صافي · PF 2.48 · 86/86 صاروخ) — ZERO FEE"`
- **`id`:** `"titan_omega_rsi3d_v1"`
- **`title`:** `"🔥 TITAN-OMEGA-RSI3D (الذراع الثاني الحيّ لـ DUAL · RSI 3D>50 فقط · +1,647.29% صافي) — ZERO FEE"`
- **`id`:** `"titan_omega_dual_v1"`
- **`title`:** `"⚡ TITAN-OMEGA-DUAL (المركزان المتوازيان معاً · +3,741.48% صافي · PF 2.39 · 158 صاروخ) — ZERO FEE"`

### ب) حقول الكونفيق الجديدة في `BacktestConfig` (تُضاف في قسم مستقل «دروع TITAN-OMEGA_4» بشاشة تعديل الكونفيق):

| المفتاح | النوع | الافتراضي (عام) | القيمة في قالب `titan_omega4_v1` | الوصف |
| :--- | :---: | :---: | :---: | :--- |
| `omega4_guards_enabled` | `boolean` | `false` | `true` | المفتاح الرئيسي لتفعيل دروع الدخول الـ 6 + `BAR_B` + `SIG_CD` |
| `omega4_a1_r2_enabled` | `boolean` | `true` | `true` | بند `A1_R2`: عمر PPDD > `96س` مع `RSI 4h > 70` |
| `omega4_a1_r3_enabled` | `boolean` | `true` | `true` | بند `A1_R3`: عمر `RSI4h>50` ≤ `8س` مع تراجع < `-6%` من قمة PPDD |
| `omega4_h_a3_rsi_enabled` | `boolean` | `true` | `true` | بند `H_A3_1D12_RSI`: موجة `1d` > `180س` مع تغيّر `RSI 1h` بعد PPDD < `+5` |
| `omega4_h_vol_r3d55_enabled` | `boolean` | `true` | `true` | بند `H_VOL_R3D55`: نسبة السيولة `b1_vr < 1.05` مع `RSI 3d > 55` |
| `omega4_vol_slope_enabled` | `boolean` | `true` | `true` | بند `A5_VOL_SLOPE`: `b1_vr < 1.05` مع انحدار ترند `p25 < -1.5%/س` |
| `omega4_btc_bleed_v2_enabled` | `boolean` | `true` | `true` | بند `BTC_BLEED_V2`: هبوط `BTC 4h < -0.60%` أو `12h < -1.20%` |
| `omega4_ex4_exempt_enabled` | `boolean` | `true` | `true` | إعفاء الصواريخ القيادية `EX4` (`RVOL 1h ≥ 1.5×` و`RSI 4h ≤ 70` و`RSI 3d ≤ 55`) |
| `omega4_bar_b_hysteresis_enabled` | `boolean` | `true` | `true` | قفل التباطؤ `BAR_B` (`48س` لـ `H_A3` و`6س` لـ `H_VOL`) |
| `omega4_sig_cd_enabled` | `boolean` | `true` | `true` | التهدئة الثابتة `SIG_CD FIXED` |
| `omega4_sig_cd_hours` | `number` | `12.0` | `12.0` | مدة التهدئة بالساعات (`0`–`72`) |
| `omega4_e1_zombie_enabled` | `boolean` | `false` | `true` | قص الصفقات الخاملة `E1_24H` |
| `omega4_e1_min_hours` | `number` | `24.0` | `24.0` | الحد الأدنى لعمر الصفقة (ساعات) |
| `omega4_e1_max_mfe_pct` | `number` | `2.0` | `2.0` | سقف أعلى ربح قمة `MFE%` |
| `omega4_e1_max_pnl_pct` | `number` | `-2.5` | `-2.5` | عتبة الخسارة `%` للتنفيذ |
| `omega4_e2_profit_floor_enabled` | `boolean` | `false` | `true` | قاع حماية الأرباح `E2_18_9` |
| `omega4_e2_arm_mfe_pct` | `number` | `18.0` | `18.0` | عتبة القمة المسلِّحة `MFE%` |
| `omega4_e2_lock_sl_pct` | `number` | `9.0` | `9.0` | مستوى وقف قاع الربح `%` |

### ج) بيانات التصدير داخل `visual_candles[].indicators` في شارت الباك-تست (عند `omega4_guards_enabled = true`):

| المفتاح في `visual_candles[].indicators` | النوع | الاستخدام في شارت الباك-تست (لقطة الشمعة + لوحة الفحص) |
| :--- | :---: | :--- |
| `ind_omega4_blocked` | `0.0 \| 1.0` | تظليل خفيف أو شارة حالة الدروع على الشمعة (`1` = محجوب، `0` = مفتوح) |
| `ind_omega4_b1_vr` | `number \| null` | نسبة سيولة 24س ÷ وسيط 30ي (`< 1.05` = سيولة ضعيفة) |
| `ind_omega4_age_ppdd_h` | `number \| null` | عمر موجة كسر `PPDD` بالساعات |
| `ind_omega4_btc_ret_4h` | `number \| null` | عائد `BTCUSDT` خلال 4 ساعات `%` |
| `ind_omega4_btc_ret_12h` | `number \| null` | عائد `BTCUSDT` خلال 12 ساعة `%` |
| `ind_omega4_ex4_exempt` | `0.0 \| 1.0` | `1` عندما تستحق العملة إعفاء الصواريخ القيادية `EX4` أثناء هبوط BTC |

---

## 5️⃣ قاموس الشارات والألوان الموحّد (للدخولات المحجوبة والخروج في الباك-تست والحي)

| الكود في `reason` / `reason_code` / `exit_reason` | الاسم العربي المقترح | اللون المقترح |
| :--- | :--- | :---: |
| `OMEGA4:A1_R2` / `A1_R2` | موجة PPDD متأخرة (>96س + RSI4h>70) | `#F59E0B` |
| `OMEGA4:A1_R3` / `A1_R3` | هبوط مبكر بعد PPDD (<-6%) | `#EF4444` |
| `OMEGA4:A3_1D12_RSI` / `A3_1D12_RSI` | موجة يومية متعبة (>180س + RSI1h خامد) | `#F97316` |
| `OMEGA4:H_A3_RSI_BAR_B` / `H_A3_RSI_BAR_B` | قفل تباطؤ BAR_B (48س · موجة متعبة) | `#FB923C` |
| `OMEGA4:VOL_R3D55` / `VOL_R3D55` | سيولة ضعيفة (<1.05×) + RSI3d>55 | `#E11D48` |
| `OMEGA4:H_VOL_BAR_B` / `H_VOL_BAR_B` | قفل تباطؤ BAR_B (6س · سيولة ضعيفة) | `#F43F5E` |
| `OMEGA4:A5_VOL_SLOPE` / `A5_VOL_SLOPE` | سيولة ضعيفة + ترند p25 هابط | `#DC2626` |
| `OMEGA4:BTC_BLEED_V2` / `BTC_BLEED_V2` | نزيف بيتكوين (بدون إعفاء EX4) | `#8B5CF6` |
| `OMEGA4:SIG_CD_12H` / `SIG_CD_12H` | تبريد ثابت SIG_CD (12 ساعة) | `#6366F1` |
| `OMEGA4 E1 Zombie Exit (24h)` / `e1_zombie_exit` | قص صفقة خاملة E1 (24س) | `#64748B` |
| `OMEGA4 E2 Profit Floor (+9%)` / `e2_profit_floor` | قاع حماية الأرباح E2 (+9%) | `#10B981` |

> [!NOTE]
> لا يلزم أي تعديل على الشارت المركزي الحي حالياً (حسب توجيه المالك: يقتصر الرسم على شارت الباك-تست وبطاقات المتابعة الحية + شاشة الكونفيق).

---

## 6️⃣ الإضافة الجديدة المعتمدة حيّاً: `🔥 TITAN-OMEGA-RSI3D` (`titan_omega_rsi3d_v1`) وقالب الباك-تست الموحّد `⚡ TITAN-OMEGA-DUAL` (`titan_omega_dual_v1`)

> **التصميم المتوازي (`DUAL = +3,741.48%` صافي · `PF 2.392` · `2,114` صفقة · `158` صاروخ `R15` · `106` صاروخ `R20` على `65` عملة):**
> تبقى `🏆 TITAN-OMEGA_5A` (`titan_omega4_v1`) حيّةً كما هي تماماً كذراع أوّل (`[OMEGA-MACD-3D]`)، وتعمل بجانبها الآن الاستراتيجية المستقلة الجديدة **`🔥 TITAN-OMEGA-RSI3D`** (`titan_omega_rsi3d_v1`) كذراع ثانٍ (`[OMEGA-RSI-3D > 50 فقط]`) لتشكيل المركزين المتوازيين على مستوى المنظومة كلها بتبريد `SIG_CD 12h` مستقل تماماً لكل استراتيجية!

### أ) بطاقة الاستراتيجية الحية الجديدة (`GET /api/v1/exec/strategies`):
| الحقل | القيمة الرسمية |
| :--- | :--- |
| `strategy_key` | `titan_omega_rsi3d_v1` |
| `radar_label` | `RADAR-TITAN-OMEGA-RSI3D` |
| `display_name` | `🔥 TITAN-OMEGA-RSI3D (الذراع الثاني لـ DUAL · RSI 3D>50 · +3,741.48% مع OMEGA_5A)` |
| `short_name` | `🔥 TITAN-OMEGA-RSI3D` |
| `engine` | `macd_matrix_v3` |
| `entry_variant` | `titan_omega_rsi3d` |
| `max_open_positions` / `quote_per_order` | `null` (ترث الإعدادات العامة تلقائياً، وقابلة للتخصيص عبر `PATCH /api/v1/exec/strategies/titan_omega_rsi3d_v1`) |
| `risk_profile.rsi_3d_gt50_only` | `true` (تستبدل ماكد `3d 6/13/4` فقط بشرط `RSI(14) 3D > 50` المطابق لـ TradingView دون مقارنة `RSI 1W`، وبنفس دروع وخروج `OMEGA_5A` الستة و`E1/E2`) |

### ب) التحديث التوافقي في `GET /api/v1/exec/omega4-status`:
- **التوافق الخلفي `100%`:** الحقول العليا (`tracked_symbols`, `active_sig_cd`, `active_bar_b`, `recent_blocks`) تبقى لـ `titan_omega4_v1` كما هي بلا أي كسر.
- **الإضافة الجديدة:** عند استدعاء `GET /api/v1/exec/omega4-status` بدون بارامترات، يُرجع الكائن `data.strategies` محتوياً على الحالتين معاً (`data.strategies.titan_omega4_v1` و`data.strategies.titan_omega_rsi3d_v1`)، كما يمكن الاستعلام عن أي استراتيجية منفردة عبر `GET /api/v1/exec/omega4-status?strategy_key=titan_omega_rsi3d_v1`.
- داخل `signal_snapshot` لإشارات `RADAR-TITAN-OMEGA-RSI3D` تتوفّر الحقول الإضافية: `rsi_3d_tv` (`number | null`) و`rsi_3d_gt50_ok` (`boolean`) إلى جانب `omega4` (وفيه `strategy_key: "titan_omega_rsi3d_v1"`).

### ج) حقول الكونفيق الإضافية في الباك-تست (`BacktestConfig`):
| المفتاح | النوع | الافتراضي | `titan_omega_rsi3d_v1` | `titan_omega_dual_v1` | الوصف |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `rsi_3d_1w_gate_enabled` | `boolean` | `false` | `true` | `false` *(يُفعّل تلقائياً في الذراع الثاني)* | تفعيل بوابة `RSI(14) 3D > 50` |
| `rsi_3d_require_gt_1w` | `boolean` | `true` | `false` | `false` | عند `false` يكتفي بـ `RSI(14) 3D > 50` فقط دون مقارنة `RSI 1W` |
| `titan_omega_dual_enabled` | `boolean` | `false` | `false` | `true` | تشغيل الذراعَين (`[OMEGA-MACD-3D]` + `[OMEGA-RSI-3D]`) على شارت ونتيجة واحدة مع تصدير `ind_lmr_rsi_3d_value` تلقائياً |

---

## 7️⃣ الإضافة الجديدة المعتمدة حيّاً: `🛡️ RM1-OMEGA` (`rm1_omega_v1`) — مستقلة بجوار `RM1-p25 V2`

> **النتيجة المُثبَتة على `BacktestEngine` المتسلسل الحقيقي (`65` عملة × `403.6` يوم):**
> **`+1,172.07%` صافي** (`+486.72%` / `+71%` فوق `RM1-p25 V2`!) · **`752` صفقة** (`WR 54.1%` · حذف `-244` صفقة خاسرة!) · **`PF 2.048`** · **`H1 +171.2%`** (كان `-69.9%`!) · **`H2 +1,000.9%`** · `50/64` عملة تحسّنت (`boot_p = 0.0000`) · **محفظة `S20c`: `+58.2%` بـ `MDD 10.04%` و`Calmar 5.12` (`3.12×`!)**.
> *(ملاحظة: تبقى `RM1-p25 V2` القديمة و`🏆 TITAN-OMEGA_5A` و`🔥 TITAN-OMEGA-RSI3D` و`⚡ TITAN-SCALP 3/4` عاملة ومعزولة بلا أي تعديل أو إيقاف!)*

### أ) بطاقة الاستراتيجية الحية الجديدة (`GET /api/v1/exec/strategies`):
| الحقل | القيمة الرسمية |
| :--- | :--- |
| `strategy_key` | `rm1_omega_v1` |
| `radar_label` | `RADAR-RM1-OMEGA` |
| `display_name` | `🛡️ RM1-OMEGA (+1,172.07% · PF 2.05 · Calmar 5.12)` |
| `short_name` | `🛡️ RM1-OMEGA` |
| `engine` | `macd_matrix_v3` |
| `entry_variant` | `rm1_omega` |
| `max_open_positions` / `quote_per_order` | `null` (ترث الإعدادات العامة تلقائياً، وقابلة للتخصيص عبر `PATCH /api/v1/exec/strategies/rm1_omega_v1`) |
| `risk_profile.e2_profit_floor_enabled` | `true` · طبقتان: **`e2_tier1_arm_mfe_pct: 14.0 → e2_tier1_lock_sl_pct: 6.0`** ثم **`e2_arm_mfe_pct: 18.0 → e2_lock_sl_pct: 10.0`** |
| `risk_profile.omega4_btc_bleed_v2_enabled` | `false` *(بلا `BTC_BLEED` — تطابق حرفي مع إثبات الـ `65` عملة)* |

### ب) حالة `RM1-OMEGA` الحية في `GET /api/v1/exec/omega4-status` و`risk_state`:
- يُرجع `GET /api/v1/exec/omega4-status` الآن **`data.strategies.rm1_omega_v1`** إلى جانب `titan_omega4_v1` و`titan_omega_rsi3d_v1` (كما يدعم `?strategy_key=rm1_omega_v1` مباشرةً)، بتبريد `SIG_CD 12h` مستقل تماماً لكل استراتيجية.
- داخل `risk_state` للمراكز المفتوحة يتوفّر الحقل الجديد **`e2_tier_active`** (`0` غير مسلّح · `1` قاع `+6%` بعد `+14%` · `2` قاع `+10%` بعد `+18%`) بجانب `e2_floor_armed` و`e2_floor_price`.
- كودا الحجب الإضافيان الخاصان بـ `RM1-OMEGA`:
  - **`RM1_A1_ADX_RU6H`** (اللون `#F59E0B`): `ADX(14) 1h` مغلق `< 34` + صعود `6س` `> 12%` (مع تبريد `SIG_CD 12س`).
  - **`RM1_S2_VOL_ATR`** (اللون `#EC4899`): `RVOL 1h < 1.30` + `ATR%(14) 1h` مغلق `> 2.80%` (حجب لحظي فقط — `0h` تبريد وبلا `BAR_B`).

### ج) قالب الباك-تست وحقول الكونفيق الإضافية (`GET /api/v1/strategies/presets` → `id: "rm1_omega_v1"`):
| المفتاح في `BacktestConfig` | النوع | الافتراضي | القيمة في `rm1_omega_v1` | الوصف |
| :--- | :---: | :---: | :---: | :--- |
| `omega4_rm1_a1_enabled` | `boolean` | `false` | `true` | درع `A1` (`ADX 1h` مغلق `< 34` مع صعود `6س > 12%` + `SIG_CD 12س`) |
| `omega4_rm1_a1_adx_max` / `omega4_rm1_a1_ru6h_min` | `number` | `34.0` / `12.0` | `34.0` / `12.0` | عتبتا درع `A1` |
| `omega4_rm1_s2_enabled` | `boolean` | `false` | `true` | درع `S2` (`RVOL 1h < 1.30` مع `ATR% 1h` مغلق `> 2.80%` · بلا تبريد) |
| `omega4_rm1_s2_rvol_max` / `omega4_rm1_s2_atr1h_min` | `number` | `1.30` / `2.80` | `1.30` / `2.80` | عتبتا درع `S2` |
| `omega4_e2_tier1_arm_mfe_pct` / `omega4_e2_tier1_lock_sl_pct` | `number \| null` | `null` / `null` | `14.0` / `6.0` | الطبقة الأولى الاختيارية لقاع الربح `E2` (`+14% → +6%`) قبل الطبقة الثانية (`+18% → +10%`) |

---

## 8️⃣ الإضافة الجديدة المعتمدة حيّاً (2026-12-29): `🏆 RM1-OMEGA V2` (`rm1_omega_v2`) — مع إيقاف وأرشفة `rm1_omega_v1` دون أي تعديل عليها

> **النتيجة المُثبَتة على `BacktestEngine` المتسلسل الحقيقي (`65/65` عملة × `403.6` يوم · مركز واحد `1.0×`):**
> **`+1,496.01%` صافي** (`+323.95%` فوق `rm1_omega_v1` و`+810.66%` فوق `RM1-p25 V2`!) · **`637` صفقة** (`WR 59.50%`!) · **`PF 2.694 / 2.481`** · **`57 / 38` صاروخ (`+2/+3` مُنقَذة!)** · **`54 / 65` عملة رابحة (`47W/17L`)** · **`147.5` يوم بالسوق (`-24.7` يوم)** · **محفظة `S20c`: `+83.01%` / `1h-MTM MDD 7.13%` / `Calmar 11.64 (2.42×!)` / `Sharpe 3.00`**.
> *(إيقاف `rm1_omega_v1` ينطبق على الدخولات الجديدة فقط؛ تبقى معادلاتها وقالب الباك-تست الخاص بها كما هما `100%` بلا أي تعديل، وتستمر مراكزها المفتوحة في تلقي كامل إشارات الخروج وإدارة المخاطرة تلقائياً حتى إغلاقها الطبيعي! كما تبقى `🏆 TITAN-OMEGA_5A` و`🔥 TITAN-OMEGA-RSI3D` و`RM1-p25 V2` و`⚡ TITAN-SCALP 3/4` عاملة ومعزولة بلا مساس.)*

### أ) بطاقة الاستراتيجية الحية الجديدة (`GET /api/v1/exec/strategies`):
| الحقل | القيمة الرسمية |
| :--- | :--- |
| `strategy_key` | `rm1_omega_v2` |
| `radar_label` | `RADAR-RM1-OMEGA-V2` |
| `display_name` | `🏆 RM1-OMEGA V2 (+1,496.01% · WR 59.5% · PF 2.69 · Calmar 11.64)` |
| `short_name` | `🏆 RM1-OMEGA V2` |
| `engine` | `macd_matrix_v3` |
| `entry_variant` | `rm1_omega_v2` |
| `max_open_positions` / `quote_per_order` | `null` (ترث الإعدادات العامة تلقائياً، وقابلة للتخصيص عبر `PATCH /api/v1/exec/strategies/rm1_omega_v2`) |
| `risk_profile.e2_profit_floor_enabled` | `true` · **3 طبقات تصاعدية:** `+14% → +6%` ثم `+18% → +10%` ثم **الطبقة الثالثة الجديدة `+20% → +12%`** (`e2_tier3_arm_mfe_pct: 20.0`, `e2_tier3_lock_sl_pct: 12.0`) |
| `risk_profile.e1_zombie_exit_enabled` | `true` · `e1_min_hours: 18.0`, `e1_max_mfe_pct: 3.5`, `e1_max_pnl_pct: -2.0` |
| `risk_profile.csl_btc_enabled` | `true` · `csl_btc4h_min: 0.5`, `csl_max_mfe_pct: 5.0`, `csl_max_pnl_pct: -5.0` (وقف خسارة مشروط قبل `TP1`) |
| `risk_profile.post_exit_cd_hours` | `12.0` (تهدئة 12 ساعة للعملة بعد خروج `E1` أو `CSL_BTC05_50` مستقلة لهذه الاستراتيجية) |

### ب) حالة `RM1-OMEGA V2` الحية في `GET /api/v1/exec/omega4-status` و`risk_state`:
- يُرجع `GET /api/v1/exec/omega4-status` الآن **`data.strategies.rm1_omega_v2`** إلى جانب `titan_omega4_v1` و`titan_omega_rsi3d_v1` و`rm1_omega_v1` (كما يدعم `?strategy_key=rm1_omega_v2` مباشرةً).
- داخل `risk_state` للمراكز المفتوحة:
  - **`e2_tier_active`** يدعم الآن المستوى `3` (`0` غير مسلّح · `1` قاع `+6%` · `2` قاع `+10%` · **`3` قاع `+12%` بعد `+20%`**).
  - **`entry_btc_ret_4h`** (`number | null`): لقطة عائد البيتكوين `4h` لحظة فتح الصفقة (تُستخدم لدرع `CSL_BTC05_50`).
  - **`csl_btc_triggered_at`** (`ISO string | undefined`): ختم تنفيذ خروج `CSL_BTC05_50`.
- أكواد الحجب والخروج الجديدة الخاصة بـ `RM1-OMEGA V2` (لشارات التتبع وجدول الصفقات المرفوضة):

| الكود (`reason_code` / `exit_reason`) | التسمية العربية المقترحة في الواجهة | اللون المقترح |
| :--- | :--- | :---: |
| `A3_1D12_RSI_GT0` / `H_A3_GT0_BAR_B` | حارس موجة يومية مع إنقاذ كسر PPDD الفوري (`RESCUE`) | `#F59E0B` |
| `R2_A1_S05` | تراجع أسبوعي `<-8%` مع ميل `EMA20 4h < +2.5%` (`12س CD`) | `#EF4444` |
| `R2_A1_S14` | هبوط زخم `ADX 1d` مع قرب `EMA20 1h` (`12س CD`) | `#DC2626` |
| `R2_A2_C6` | ضغط بولينجر `1h <= 7.2%` مع تراجع `6س <= -0.75%` (`12س CD`) | `#EA580C` |
| `R2_A4_R2` | بيتكوين `72س < +1%` + ذيل علوي يومي `> 20%` (`12س CD`) | `#8B5CF6` |
| `R2_A2_V5` | سيولة `1h <= 0.90×` مع صعود `1س <= 1%` (حجب لحظي `0h CD`) | `#EC4899` |
| `POST_EXIT_CD12H` | تهدئة ما بعد الخروج (`12س` بعد `E1` أو `CSL`) | `#6366F1` |
| `CSL_BTC05_50` / `csl_btc_exit` | وقف خسارة مشروط قبل `TP1` (`BTC4h > +0.5%` و`PnL <= -5%`) | `#E11D48` |
| `OMEGA E2 Profit Floor (+12%)` | قاع حماية الأرباح `E2` — الطبقة الثالثة (`+12%` بعد `+20%`) | `#059669` |

### ج) قالب الباك-تست وحقول الكونفيق الإضافية (`GET /api/v1/strategies/presets` → `id: "rm1_omega_v2"`):
| المفتاح في `BacktestConfig` | النوع | الافتراضي | القيمة في `rm1_omega_v2` | الوصف |
| :--- | :---: | :---: | :---: | :--- |
| `omega4_rm1_v2_rescue_a3_gt0` | `boolean` | `false` | `true` | وضع إنقاذ الصواريخ `RESCUE` لـ `H_A3` (`age_ppdd > 0` + إلغاء `A1_R2/A1_R3`) |
| `omega4_rm1_v2_r2_enabled` | `boolean` | `false` | `true` | المفتاح الرئيسي لدروع الجولة الثانية الخمسة |
| `omega4_r2_a1_s05_enabled` / `omega4_r2_a1_s14_enabled` / `omega4_r2_a2_c6_enabled` / `omega4_r2_a4_r2_enabled` / `omega4_r2_a2_v5_enabled` | `boolean` | `true` | `true` | مفاتيح تحكم مستقلة لكل درع من الدروع الخمسة عند تفعيل `r2_enabled` |
| `omega4_e2_tier3_arm_mfe_pct` / `omega4_e2_tier3_lock_sl_pct` | `number \| null` | `null` / `null` | `20.0` / `12.0` | الطبقة الثالثة لقاع الربح `E2` (`+20% → +12%`) |
| `omega4_csl_btc_enabled` | `boolean` | `false` | `true` | وقف الخسارة المشروط قبل `TP1` (`CSL_BTC05_50`) |
| `omega4_csl_btc4h_min` / `omega4_csl_max_mfe_pct` / `omega4_csl_max_pnl_pct` | `number` | `0.5` / `5.0` / `-5.0` | `0.5` / `5.0` / `-5.0` | عتبات `CSL_BTC05_50` |
| `omega4_post_exit_cd_hours` | `number` | `0.0` | `12.0` | مدة التهدئة بعد خروج `E1` أو `CSL` بالساعات |

---

## 9️⃣ الإضافة الجديدة المعتمدة حيّاً (2026-12-29): ثنائي السكالب المستقل **`⚡ SCALP-OMEGA 3/4`** (`scalp_omega_v1`) و**`🚀 SCALP-OMEGA 5/4`** (`scalp_omega_54_v1`)

> **النتائج المُثبَتة على `BacktestEngine` المتسلسل الحقيقي (`65/65` عملة × `403.6` يوم · تطابق حرفي `65/65 = 0.000%` · مركز واحد `1.0×`):**
> - **`⚡ SCALP-OMEGA 3/4` (`scalp_omega_v1` · `ARM2` · `TP +3% / SL -4%`):** **`+843.7%` صافي `@0.20%`** (`+701.7%` `@0.30%` · `+582.5%` تحت `-40bps + 0.30%`) · **`1,420` صفقة** · **`WR 63.7%`** · **`PF 1.718 / 1.505`** · **`S20c +44.3% / MDD 5.74% / Calmar 6.85 / Sharpe 2.24`** · **`+243.4%` أرباح حصرية خارج `TITAN-OMEGA_5A + RM1-OMEGA V2`**.
> - **`🚀 SCALP-OMEGA 5/4` (`scalp_omega_54_v1` · `ARM3` · `TP +5% / SL -4%`):** **`+1,063.0%` صافي `@0.20%`** (`+953.1%` `@0.30%` · `+842.3%` تحت `-40bps + 0.30%`) · **`1,099` صفقة (`-70.7%`)** · **`WR 52.9%`** · **`PF 1.849 / 1.659`** · **`4/4` أرباع رابحة** · **`48W / 17L`** · **`S20c +55.4% / MDD 6.13% / Calmar 8.01 / Sharpe 2.63`** · **`+225.3%` أرباح حصرية خارج `TITAN-OMEGA_5A + RM1-OMEGA V2`**.
> *(تبقى `⚡ TITAN-SCALP 3/4` القديمة دون أي تعديل على معادلاتها، وتعمل الاستراتيجيتان الجديدتان بقرارات ومراكز وتبريد `SIG_CD 2س` وحظر `FAST_SL_60M_CD4H` مستقلة تماماً لكل منهما.)*

### أ) بطاقتا الاستراتيجيتَين الحيّتَين (`GET /api/v1/exec/strategies`):
| الحقل | `⚡ SCALP-OMEGA 3/4` | `🚀 SCALP-OMEGA 5/4` |
| :--- | :--- | :--- |
| `strategy_key` | `scalp_omega_v1` | `scalp_omega_54_v1` |
| `radar_label` | `RADAR-SCALP-OMEGA-34` | `RADAR-SCALP-OMEGA-54` |
| `short_name` | `⚡ SCALP-OMEGA 3/4` | `🚀 SCALP-OMEGA 5/4` |
| `entry_variant` | `scalp_omega` | `scalp_omega` |
| `partial_tp_levels` | `[{"profit_pct": 3.0, "close_pct": 100.0}]` | `[{"profit_pct": 5.0, "close_pct": 100.0}]` |
| `hard_sl_pct` | `4.0` | `4.0` |
| `omega4_sig_cd_hours` | `2.0` (مستقل) | `2.0` (مستقل) |
| `fast_sl_cd_enabled` / `max_minutes` / `cd_hours` | `true` / `60.0` / `4.0` | `true` / `60.0` / `4.0` |
| `entry_broadcast_dedup_sec` | `90.0` (إصلاح `P0` لإلغاء حظر البثّ 6 ساعات بعد `TP/SL`) | `90.0` |
| `max_open_positions` / `quote_per_order` | `null` (ترث الإعدادات العامة تلقائياً) | `null` (ترث الإعدادات العامة تلقائياً) |

### ب) حالة `SCALP-OMEGA` في `GET /api/v1/exec/omega4-status` وأكواد الحجب:
- يُرجع `GET /api/v1/exec/omega4-status` الآن **`data.strategies.scalp_omega_v1`** و**`data.strategies.scalp_omega_54_v1`** (كما يدعم الاستعلام المباشر `?strategy_key=scalp_omega_v1` و`?strategy_key=scalp_omega_54_v1`).

| الكود (`reason_code`) | التسمية العربية المقترحة في الواجهة | اللون المقترح |
| :--- | :--- | :---: |
| `SCALP_BTC_NONBULL_R3D50` | بيتكوين 72س `< +3%` مع `RSI 3D` مغلق `> 50` (`CD 2س`) | `#8B5CF6` |
| `SCALP_BTC_CALM_HIGH_ATR` | بيتكوين هادئ (`Wilder ATR15 < 0.38%`) مع تذبذب عملة عالٍ (`ATR1h > 2.2%`) (`CD 2س`) | `#F59E0B` |
| `SCALP_LIQ_THIN_DRY` | سيولة ضعيفة وجافة (`QV24h < $3M` و`b1_vr < 1.10`) (`CD 2س`) | `#EF4444` |
| `SCALP_FAST_SL_60M_CD4H` | حظر 4 ساعات بعد وقف خسارة سريع (`≤ 60` دقيقة) | `#DC2626` |
| `SIG_CD_2H` | تبريد إشارات السكالب الثابت (`2` ساعة) | `#6366F1` |

### ج) قوالب الباك-تست وحقول الكونفيق الإضافية (`GET /api/v1/strategies/presets` → `id: "scalp_omega_v1"` و`"scalp_omega_54_v1"`):
| المفتاح في `BacktestConfig` | النوع | الافتراضي | القيمة في `SCALP-OMEGA` | الوصف |
| :--- | :---: | :---: | :---: | :--- |
| `omega4_scalp_sniper_enabled` | `boolean` | `false` | `true` | تفعيل دروع الماكرو والسيولة الثلاثة (`BTC_NONBULL_R3D50` · `BTC_CALM_HIGH_ATR` Wilder · `LIQ_THIN_DRY`) |
| `omega4_fast_sl_cd_enabled` | `boolean` | `false` | `true` | تفعيل حظر العملة بعد إغلاق وقف خسارة سريع |
| `omega4_fast_sl_max_minutes` | `number` | `60.0` | `60.0` | الحد الأقصى لمدة صفقة الوقف السريع بالدقائق |
| `omega4_fast_sl_cd_hours` | `number` | `4.0` | `4.0` | مدة الحظر بعد وقف الخسارة السريع بالساعات |



