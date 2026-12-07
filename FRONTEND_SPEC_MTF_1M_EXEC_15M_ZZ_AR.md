# مواصفة وتقرير التكامل الشامل للفرونت اند (`MTF-STRUCT1` + `LL-BREAK-GREEN2` + `TRAIL-RECLAIM-GREEN2`)

> **الهدف:** دعم عرض وتشغيل شارت **الدقيقة (`1m`)** مع إبقاء هيكل **الزقزاق + الفيبوناتشي + خط `ll_high_break` + `trend_fractal`** على فريم **`15m`** (قابل للتخصيص)، مع فتح بوابة `ll_high_break` وبوابة استرداد التريلينق + الشراء التلقائي بـ **شمعتين خضراوين متتاليتين (`1m`)**، ورسم جميع الإحداثيات بدقة تامة فوق شارت الدقيقة.

---

## 1) المعاملات الجديدة المرنة القابلة للتخصيص (كلها اختيارية — صفر كسر للقديم)

### أ) داخل `strategy_config.indicators` → مؤشر `zigzag_fib_e2e_trendy_quantum_ema` (و`quantum` و`quantum_ema_mom`):
| المعامل | النوع | الافتراضي | الوصف |
|---|---|---:|---|
| `structure_resolution` | `string \| null` | `null` *(فريم الشارت)* | فريم حساب الزقزاق + الفيبو + خطوط `ll_high_break` (مثلاً `"15m"` فوق شارت `"1m"`). عند `null` أو مساوي/أصغر من فريم الشارت يعمل النظام بت-لـ-بت كالسابق. |
| `ll_break_bars` | `int` | `1` | عدد شموع الشارت المتتالية المغلقة عند/فوق خط `ll_high_break` لفتح البوابة (مثلاً `2`). |
| `ll_break_require_green` | `bool` | `false` | عند `true` يُشترط أن تكون شموع كسر خط `ll_high_break` خضراء (`close > open`). |

### ب) داخل `strategy_config.indicators` → مؤشر `trend_fractal`:
| المعامل | النوع | الافتراضي | الوصف |
|---|---|---:|---|
| `resolution` | `string \| null` | `null` *(فريم الشارت)* | فريم حساب خطوط الترند (مثلاً `"15m"` لتثبيت `trendfloor-p200` على `15m` فوق شارت `1m`). |

### ج) داخل إعدادات الباك تست الجذرية (`BacktestConfig`):
| المعامل | النوع | الافتراضي | الوصف |
|---|---|---:|---|
| `trailing_reclaim_require_green` | `bool` | `false` | عند `true` يُشترط أن تكون شموع استرداد خط التريلينق (`trailing_reclaim_bars=2`) خضراء (`close > open` للشراء، `close < open` للبيع) قبل فتح البوابة أو تنفيذ `trailing_reclaim_auto_buy`. |

---

## 2) خريطة بيانات الرسم الراجعة في `GET /api/v1/backtest1/get/{backtest_id}`

تصل جميع الإحداثيات جاهزة للرسم المباشر فوق شارت **`1m`** داخل `chart_data`:

### 1. القسم الجديد `chart_data.structure_drawings` (الزقزاق + الفيبو لفريم `15m` مرسومة على `1m`)
```json
"structure_drawings": {
  "spec": "MTF-STRUCT1",
  "engine": "ZLF-End-To-End-Trendy-Quantum-EMA",
  "structure_mtf": {
    "enabled": true,
    "requested_resolution": "15m",
    "resolution": "15m",
    "htf_bars": 12192,
    "base_bars": 182880
  },
  "by_symbol": {
    "LUNCUSDT": {
      "structure_mtf": { "enabled": true, "resolution": "15m" },
      "legs": [
        { "x1": 1500, "t1": 1767312900000, "y1": 0.00007845, "x2": 3240, "t2": 1767417300000, "y2": 0.00006813, "kind": "bottom", "confirmed_at_bar": 4754 }
      ],
      "pivots": [
        { "bar": 1500, "time": 1767312900000, "price": 0.00007845, "kind": "top", "confirmed_at_bar": 3014 }
      ],
      "ranges": [
        {
          "index": 0,
          "p1": { "bar": 1500, "time": 1767312900000, "price": 0.00007845, "kind": "top" },
          "p2": { "bar": 3240, "time": 1767417300000, "price": 0.00006813, "kind": "bottom" },
          "anchor": { "bar": 4754, "time": 1767508140000 },
          "death": { "bar": 6200, "time": 1767594900000 },
          "launch": 0.00007450,
          "levels": [
            { "ratio": 0.0, "price": 0.00007845, "x1": 4754, "t1": 1767508140000, "x2": 6200, "t2": 1767594900000 },
            { "ratio": 0.382, "price": 0.00007450, "x1": 4754, "t1": 1767508140000, "x2": 6200, "t2": 1767594900000 }
          ]
        }
      ],
      "current": { "range": { ... }, "levels": [ ... ], "launch_line": 0.00007450 }
    }
  }
}
```
> **ملاحظة الرسم للفرونت اند:**
> - `t1`, `t2`, `time` في `legs` و`pivots` و`ranges` هي بالمللي ثانية (`ms`) وتطابق تماماً توقيت شموع `1m` الموجودة في الشارت (`x1`, `x2`, `bar` هي فهارس شموع `1m` المقابلة).
> - قسّم `t1 / 1000` إذا كانت مكتبة Lightweight Charts تتوقع ثواني (`seconds`).
> - `anchor` يبدأ عند إغلاق شمعة الـ `15m` المؤكِّدة (صفر استشراف مستقبلي).

### 2. قسم `chart_data.ll_break_gate` (خط `LL` من زقزاق `15m` + كسر بشمعتين خضراوين `1m`)
- نفس العقد المعتمد في `FRONTEND_SPEC_LL_BREAK_GATE1.md` بالكامل:
  - `start_time`, `start_bar`, `price`, `low_time`, `low_bar`, `low_price`: من قمة وقاع زقزاق الـ **`15m`** حرفياً.
  - `confirmed_time`, `confirmed_bar`: لحظة إغلاق شمعة الـ `15m` التي أكّدت المحور.
  - `break_time`, `break_bar`, `end_time`, `break_price`: بدقة **شمعة الـ `1m` الخضراء الثانية** التي أغلقت فوق الخط.
  - الحقول الإضافية في `params` و`breakouts[]`: `structure_resolution: "15m"`, `ll_break_bars: 2`, `ll_break_require_green: true`.

### 3. قسم `chart_data.trailing_reclaim_drawings` (الخط البرتقالي + الشراء التلقائي على `1m`)
- نفس العقد السابق + حقل `"require_green": true` على المستوى الأعلى وداخل `by_symbol[sym]` و`stats`.
- نص المنع في `visual_candles[].entry_blockers` يتحدّث تلقائياً إلى:
  `"بوابة التريلينق مغلقة (1/2 شمعة خضراء فوق ...)"`.

### 4. قسم `chart_data.trend_lines` (`trend_fractal` على `15m`)
- خطوط `p50/p100/p200/p350` محسوبة سببياً على `15m` وإحداثياتها (`x1`, `x2`, `born_at`, `replaced_at`, `t1`, `t2`, `y1`, `y2`) مسقطة بدقة على شموع `1m`.

---

## 3) الوضع البديل المدمج (`R74 EXEC-1M` — من حزمة GLM)
إلى جانب الوضع الأساسي أعلاه (`timeframe="1m"` + `structure_resolution="15m"` حيث تعمل `S1/S2/S3` على الدقيقة مباشرة)، تدعم الحزمة الموحّدة أيضاً وضع **`R74 EXEC-1M`** عبر تمرير:
- `"timeframe": "15m"` + `"execution_timeframe": "1m"` + `"green_confirm_candles": 2`
- يعيد عندها حقولاً إضافية في `chart_data`:
  - `chart_data.exec_ltf` (`timeframe`, `chart_timeframe`, `green_confirm_candles`, `ll_mode`, `by_symbol[sym].ll_gate_1m`)
  - `chart_data.ll_break_gate.by_symbol[sym].breakouts_1m`
  - ويضمن عدم حذف شموع حدود الـ `15m` من `visual_candles` أثناء تقليص العينة البصرية.

---

## 4) ضمانات عدم الكسر والسببية (Zero Lookahead)
- أي اختبار قديم لا يمرر المعاملات الجديدة يعمل **100% بت-لـ-بت** دون أي تغيير في أي رقم أو رسم.
- جميع قيم الـ `15m` (الزقزاق، الفيبو، `ll_high_break`، `trend_fractal`) والـ `60m` (`EMA`) لا تُرى على شارت `1m` إلا بعد إغلاق شمعتها الفعلي.
