# تقرير تسليم وكيل الفرونت إند — `LMR-RSI-CROSS1` (التظليل الأصفر + خطوط RSI 1H/1D الحية)

## 1) الملخص التنفيذي
تمت إضافة شرط تقاطع الـ RSI الحي متعدد الفريمات (`LMR-RSI-CROSS1`) داخل مؤشر `lmr_gates` مع تصدير كامل لبيانات **التظليل الأصفر** و**خطوط المؤشرين الجديدين** عبر نفس عقد `/api/v1/backtest1/get/{backtest_id}` دون أي كسر للتوافق الخلفي:
- **الخط السريع**: `RSI 1H (14/14/2)` — حركة لحظية حية على شموع التنفيذ `1m` (تتحدث داخل الساعة الجارية مثل TradingView الحي).
- **الخط البطيء**: `RSI 1D (10/14/12)` — حركة لحظية حية على شموع التنفيذ `1m` (تتحدث داخل اليوم الجاري مثل TradingView الحي).
- **الشرط**: `RSI 1H (14/14/2) > RSI 1D (10/14/12)` ← السماح بالدخول (مع بقية الشروط)، و**التظليل الأصفر الخفيف (`opacity: 0.09`)** يظهر فقط عندما يكون `RSI 1H > RSI 1D` **وكلاهما فوق مستوى `50`**.
- **عند الكسر (`RSI 1H <= RSI 1D`)**: **خروج فوري** من كل الصفقات المفتوحة (الرئيسية + الإضافية) + **منع الشراء** على إشارات `S1/S2/S3` وعلى إشارات `trailing_reclaim_auto_buy`.

---

## 2) إحداثيات التظليل الأصفر (Yellow Shaded Zones)
تصل داخل `response.chart_data.lmr_gates.by_symbol[symbol]` عند تفعيل `rsi_cross_enabled: true`:

```json
{
  "rsi_cross_enabled": true,
  "rsi_cross_shaded_zones": [
    {
      "start_bar": 120,
      "end_bar": 345,
      "start_time": 1793500000000,
      "end_time": 1793513500000,
      "start_time_sec": 1793500000,
      "end_time_sec": 1793513500,
      "start_iso": "2026-11-01T02:26:40Z",
      "end_iso": "2026-11-01T06:11:40Z",
      "bars": 226,
      "color": "rgba(255, 215, 0, 0.09)",
      "border_color": "#FFD700",
      "label": "RSI 1H (14/14/2) > RSI 1D (10/14/12) > 50",
      "label_ar": "تظليل أصفر: RSI 1H الحي (14/14/2) فوق RSI 1D الحي (10/14/12) وكلاهما فوق 50"
    }
  ],
  "rsi_cross_up_events": [
    {
      "bar": 120,
      "time": 1793500000000,
      "time_sec": 1793500000,
      "iso": "2026-11-01T02:26:40Z",
      "fast_value": 58.42,
      "slow_value": 57.90,
      "prev_fast_value": 57.85,
      "prev_slow_value": 57.91
    }
  ],
  "rsi_cross_down_events": [
    {
      "bar": 346,
      "time": 1793513560000,
      "time_sec": 1793513560,
      "iso": "2026-11-01T06:12:40Z",
      "fast_value": 56.10,
      "slow_value": 56.45,
      "prev_fast_value": 56.60,
      "prev_slow_value": 56.44
    }
  ]
}
```

### تعليمات رسم التظليل الأصفر على الشارت الرئيسي (Lightweight Charts)
- استخدم `start_time_sec` و `end_time_sec` (ثوانٍ UTC مطابقة لـ `candle.time` في Lightweight Charts) لرسم مستطيل خلفية عمودي من أعلى الشارت إلى أسفله بلون التعبئة `zone.color` (`rgba(255, 215, 0, 0.09)`) وإطار/شريط علوي اختياري بلون `zone.border_color` (`#FFD700`).
- في حال كان الشارت يعرض توقيتاً محلياً بإزاحة `tz_offset_minutes`، أضف نفس الإزاحة المطبّقة على `visual_candles` إلى `start_time_sec` و `end_time_sec`.
- يمكنك أيضاً رسم التظليل نفسه داخل نافذة مؤشر الـ RSI الفرعية (`pane: "rsi_cross"`) لوضوح بصري مضاعف.

---

## 3) خطوط المؤشرين الجديدين (Indicator Lines)

### أ) وصف الخطوط الجاهز للرسم (`chart_data.lmr_gates.by_symbol[symbol].rsi_cross_lines`)
```json
[
  {
    "id": "rsi_fast_value",
    "column": "ind_lmr_rsi_fast_value",
    "label": "RSI 1H (14/14/2) Live",
    "label_ar": "RSI 1H الحي (14/14/2)",
    "pane": "rsi_cross",
    "color": "#FFD700",
    "line_width": 2,
    "line_style": "solid",
    "primary": true
  },
  {
    "id": "rsi_fast_ma",
    "column": "ind_lmr_rsi_fast_ma",
    "label": "RSI 1H MA (14)",
    "label_ar": "متوسط RSI 1H (14)",
    "pane": "rsi_cross",
    "color": "#FFA500",
    "line_width": 1,
    "line_style": "dashed",
    "primary": false
  },
  {
    "id": "rsi_slow_value",
    "column": "ind_lmr_rsi_slow_value",
    "label": "RSI 1D (10/14/12) Live",
    "label_ar": "RSI 1D الحي (10/14/12)",
    "pane": "rsi_cross",
    "color": "#A855F7",
    "line_width": 2,
    "line_style": "solid",
    "primary": true
  },
  {
    "id": "rsi_slow_ma",
    "column": "ind_lmr_rsi_slow_ma",
    "label": "RSI 1D MA (14)",
    "label_ar": "متوسط RSI 1D (14)",
    "pane": "rsi_cross",
    "color": "#C084FC",
    "line_width": 1,
    "line_style": "dashed",
    "primary": false
  }
]
```

### ب) الأعمدة المُسطّحة داخل كل شمعة في `chart_data.visual_candles[]`
كل شمعة `c` في `visual_candles` تحتوي مباشرة في جذرها (Top-level flattened) على:

| العمود في `visual_candles[i]` | المعنى | الاستخدام في الواجهة |
| :--- | :--- | :--- |
| `ind_lmr_rsi_fast_value` | قيمة `RSI 1H (14/14/2)` الحية | **الخط الرئيسي الأصفر (`#FFD700`, عرض `2px`)** |
| `ind_lmr_rsi_fast_ma` | متوسط `EMA(14)` لـ `RSI 1H` | خط اختياري متقطع برتقالي (`#FFA500`) |
| `ind_lmr_rsi_fast_bb_upper` / `_lower` | نطاق بولنجر (`std=2`) لـ `RSI 1H` | شفافية / Tooltip أو رسم اختياري |
| `ind_lmr_rsi_slow_value` | قيمة `RSI 1D (10/14/12)` الحية | **الخط الرئيسي البنفسجي (`#A855F7`, عرض `2px`)** |
| `ind_lmr_rsi_slow_ma` | متوسط `EMA(14)` لـ `RSI 1D` | خط اختياري متقطع بنفسجي فاتح (`#C084FC`) |
| `ind_lmr_rsi_slow_bb_upper` / `_lower` | نطاق بولنجر (`std=12`) لـ `RSI 1D` | شفافية / Tooltip أو رسم اختياري |
| `ind_lmr_rsi_cross_ok` | `1.0` عندما `1H > 1D` وإلا `0.0` | حالة بوابة التقاطع (دخول/خروج) |
| `ind_lmr_rsi_cross_shade_on` | `1.0` عندما `1H > 1D` **وكلاهما فوق `50`** وإلا `0.0` | حالة التظليل الأصفر الخفيف (`0.09`) |
| `ind_lmr_rsi_cross_spread` | الفارق `RSI_1H - RSI_1D` | عرض الفارق الحي في الـ Tooltip (موجب = أخضر/أصفر، سالب = أحمر) |
| `ind_lmr_rsi_cross_up_event` | `1.0` على شمعة التقاطع الصاعد | علامة تقاطع صاعد اختيارية في نافذة الـ RSI |
| `ind_lmr_rsi_cross_down_event` | `1.0` على شمعة التقاطع الهابط (إشارة الخروج) | علامة تقاطع هابط/خروج في نافذة الـ RSI |

---

## 4) شفافية المنع والخروج في الواجهة
- **`chart_data.skipped_entry_points[]`**: عند منع شراء التريلينق بسبب الشرط يظهر سجل بـ `gate_name: "lmr_rsi_cross"` ورسالة عربية واضحة:
  `LMR-RSI-CROSS1: منع شراء التريلينق — RSI الساعة الحي (14/14/2) تحت أو عند RSI اليومي الحي (10/14/12)`.
- **`visual_candles[i].entry_blockers`**: عند وقوف المؤشر على أي شمعة يكون فيها `1H <= 1D` يظهر السبب العربي:
  `RSI الساعة الحي (14/14/2) تحت أو عند RSI اليومي الحي (10/14/12) — منع الشراء (LMR-RSI-CROSS1)`.
- **أسباب الخروج في جدول الصفقات (`trade_points`)**: عند كسر `1H <= 1D` أثناء وجود صفقات مفتوحة تُغلق الرئيسية والإضافية فوراً بسبب:
  `Exit Signal: Exit Condition: خروج فوري LMR-RSI-CROSS1: RSI الساعة الحي (14/14/2) نزل تحت أو عند RSI اليومي الحي (10/14/12)`.
