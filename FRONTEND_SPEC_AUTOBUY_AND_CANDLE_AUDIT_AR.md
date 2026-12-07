# مواصفة الفرونت اند — تشخيص كل شمعة (`CANDLE-AUDIT1`) + رسم قفل/استرداد التريلينق والشراء المباشر (`TRAIL-RECLAIM-AUTOBUY1`)

## 1) تشخيص سبب المنع/الدخول على كل شمعة (`chart_data.visual_candles[]`)
أُضيف حقلان جديدان على كل شمعة في `chart_data.visual_candles[]`:
- `entry_blockers: string[] | null` — مصفوفة أسباب المنع التفصيلية بالعربية (مثلاً: `["بوابة التريلينق مغلقة (0/2 شمعة فوق 0.00010452)", "رصة EMA الخمسة غير مرتبة"]`).
- `entry_audit_summary: string | null` — سطر ملخص جاهز للعرض الفوري في **تلميح الماوس (Crosshair Tooltip / Legend)**، مثل:
  - `"دخول شراء مباشر بعد استرداد التريلينق ($100)"`
  - `"ممنوع: بوابة المنطقة/LL مغلقة (منطقة ممنوعة) + رصة EMA الخمسة على الساعة غير مرتبة"`
  - `"ممنوع: لم تتكوّن إشارة فيبو S1/S2/S3 على هذه الشمعة"`

**المطلوب في الواجهة:** اعرض `entry_audit_summary` (وإذا كان فيه عدة أسباب اعرض `entry_blockers` كقائمة نقطية في Tooltip الشمعة عند تحريك الماوس).

---

## 2) بيانات رسم خطوط التريلينق ونقاط الشراء المباشر (`chart_data.trailing_reclaim_drawings`)
يرجع في `GET /api/v1/backtest1/get/{backtest_id}` مفتاح جديد:
```ts
export interface TrailingReclaimDrawings {
  enabled: boolean;
  bars_required: number;
  auto_buy_enabled: boolean;
  cycle_sizing_enabled: boolean;
  initial_usd: number | null;
  boosted_usd: number | null;
  spec: "TRAIL-RECLAIM-AUTOBUY1";
  by_symbol: Record<string, {
    lines: Array<{
      id: number;
      direction: "long" | "short";
      ref_price: number;          // مستوى قمة شمعة التريلينق (مثلاً 0.00010452)
      lock_bar: number;
      lock_time: number;          // Unix seconds — شمعة ضرب التريلينق
      end_bar: number;
      end_time: number;           // Unix seconds — شمعة الاسترداد أو التصفير
      status: "reclaimed" | "reset_by_trend" | "superseded" | "active";
      reclaim_bar: number | null;
      reclaim_time: number | null;
      reclaim_close: number | null;
      auto_buy_triggered: boolean;
      kind: "trailing_stop" | "reclaim_break";
      style: { color: "#FF9800"; dash: "dotted"; width: 2 };
    }>;
    auto_buy_markers: Array<{
      bar: number;
      time: number;               // Unix seconds — شمعة إغلاق الشمعة الثانية فوق القمة
      ref_price: number;
      close: number;
      usd: number;                // مبلغ الشراء (مثلاً 100)
      label_ar: string;
    }>;
    stats: Record<string, any>;
  }>;
}
```

**المطلوب في الواجهة:**
1. **خطوط التريلينق البرتقالية المنقّطة (`lines[]`)**: ارسم خطاً أفقياً منقّطاً (`#FF9800`, `dotted`, `width: 2`) عند `ref_price` من `lock_time` إلى `end_time`.
2. **علامات الشراء المباشر (`auto_buy_markers[]`)**: ارسم Marker ذهبياً/سماوياً مميزاً على `(time, close)` بتسمية `شراء مباشر $100` مع `label_ar` في التلميح.
3. **خيار التفعيل في إعدادات الباك-تست**: Checkbox جديد **`trailing_reclaim_auto_buy`** («دخول شراء مباشر عند استرداد التريلينق بشمعتين»).
4. **زر Toggle في شريط الشارت**: زر باسم **«خطوط التريلينق»** لإظهار/إخفاء `trailing_reclaim_drawings`.
