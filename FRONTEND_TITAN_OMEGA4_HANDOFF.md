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

