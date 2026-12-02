# 📗 تقرير وكيل الفرونت-ند — جولة R70
## المحركات الثلاثة + الإشعارات: 109 نقاط جديدة جاهزة للواجهة — عقد كامل بأسماء الحقول الحرفية

> **هوية هذا التقرير:** إضافة جولة R70 إلى عقد الوكيل القائم (`FRONTEND-AGENT-BRIEF-COMPLETE-AR.md` + `/agent/contract.json` الحي). كل ما هنا مبني على OpenAPI الحي المولّد من الكود (214 مساراً: 129 قديماً لم يُمس + 85 جديدة) — **مصدر الحقيقة النهائي: `GET /openapi.json`**.

---

## 0) القواعد الملزمة لكل نقطة جديدة (تحفظها عنك — لا اجتهاد)

| القاعدة | المعنى العملي للفرونت |
|---|---|
| **المظروف الموحد** | كل استجابة: `{"ok":true,"data":...,"meta":{...}}` أو `{"ok":false,"error":{"code","message","detail"}}` — **لا تقرأ `detail` الفاستابي أبداً** |
| **meta** | في القوائم المرقّمة فقط: `total_rows · filtered_rows · page · page_size` — عدادات حية للعرض |
| **null صريح** | كل حقل رقمي قابل للغياب = `null` (ارسمه `—`) — **ممنوع** تفسيره صفراً |
| **الأرقام المالية** | float خام بلا تقريب — **التقريب والتنسيق عرضك حصراً** (مثال: `468.88772832017924` يعرض `+468.89%`) |
| **أزمنة الشموع** | `open_time` و`signal_candle_time` = **epoch-milliseconds** (int) — تحويلها لمحور الشارت مباشرة |
| **التواريخ** | `date` = `YYYY-MM-DD` · `datetime` = ISO-8601 UTC بلاحقة `Z` |
| **الفرز/الفلترة** | `sort_by` (عمود معلن حصراً) · `order=asc|desc` · `f=column:op:value` مكرر (op: eq/gte/lte/between وbetween قيمته `v1,v2`) · خطأ العمود = 400 برمز واضح |
| **الترقيم** | `page` من 1 · `page_size` افتراضي 50 أقصى 500 |
| **applies_at** | كل PUT يعيده بنصه (`next_wave`/`next_cycle`/`next_run`/`next_fetch`) — اعرضه بلا اجتهاد |
| **الصدى** | كل GET للإعدادات يعيد `effective_config` + كل PUT يعيد الحالة بعد التطبيق |

---

## 1) 🧪 مختبر التقييم — `/api/v1/eval` (37 نقطة)

### شريط التقدم الحي (إلزامي العرض §3.2)
`GET /eval/runs/{id}` → `run.progress`:
```json
{"phase":"evaluating","total":503,"done":41,"failed":2,"excluded":245,
 "current_wave":6,"current_symbol":"THETAUSDT","eta_seconds":5400,
 "workers_busy":4,"fetch":{"active_engine":"binance","chunks_in_flight":0,"store_hit_pct":null}}
```
اعرض: المرحلة · العملة الحالية **بالاسم** · المكتمل/الإجمالي · الموجة · ETA · العمال فرداً (`workers[]`).

### إنشاء تشغيلة
`POST /eval/runs` — الجسم:
```json
{"source":{"type":"task_id","task_id":10001706},
 "quote_asset":"USDT","date_from":"2020-03-16","date_to":"2021-05-17",
 "workers":4,"compute":"auto"}
```
`source.type`: `task_id` (مهمة باك-تست منتهية) · `saved_strategy_id` · `json` (تكوين مباشر).
الاستجابة 201: `run_id` + `plan` (market_total · eligible_total · excluded[] بأسبابهم · clamped_count · store_hit_pct).
**التواريخ بيد المالك دائماً** — الافتراضي 2020-01-01→اليوم مجرد افتراضين.

### جدول النتائج الكبير `GET /eval/runs/{id}/results` ⭐
`data.rows[]` — كل صف = **عملة واحدة** (لا تجميع عبر العملات أبداً):
- هوية: `symbol · status(done/failed/excluded) · excluded_reason · error · listing_date · effective_start/end · window_days · flags[full_window|clamped_to_listing|short_history] · candles_count · data_source · data_gaps`
- عائد: `initial_capital · final_capital · total_pnl · total_pnl_pct · gross_profit · gross_loss`
- صفقات: `total_trades · winning_trades · losing_trades · win_rate_pct · loss_rate_pct`
- جودة: `profit_factor · expectancy · avg_trade_pnl · best/worst_trade · max_drawdown_pct/abs · sharpe · sortino · calmar`
- تشغيل: `duration_ms · evaluated_at · verdict · verdict_reason · selected`

**إلزامي:** فرز/فلترة/تحريك أعمدة بيد المالك · `live_counts` تتدفق أثناء التشغيل · checkbox تعليم للاختيار.
**شارة المصدر:** اعرض `data_source` جوار كل عملة (S6 — مقارنة عملتين من مصدرين = عبر أسواق).

### نقاط التشغيلة
`GET /runs` قائمة · `GET /runs/{id}` تفصيل+تقدم+عمال · `POST /runs/{id}/pause|resume|cancel` (استجاباتها تعيد `resume_from`/`resumed`) · `GET /runs/{id}/results/{symbol}` تفصيل عملة + `reference_comparison` (مقارنة بالباك-تست الأصل حقلًا حقلًا) · `GET /runs/{id}/excluded` · `GET /runs/{id}/verify` ⭐ (تقرير ذهبي: `matched` + `fields[{field,expected,actual,match}]` — اعرض كل حقل بعلامة ✅/❌).

### الاختيار والربط
`GET/PUT /runs/{id}/selection` (updates[{symbol,selected}]) · `POST /runs/{id}/selection/rule` (قاعدة يعرفها المالك: logic and/or + conditions[{column,op,value}] + apply preview|commit — **معاينة قبل الاعتماد دائماً**).
الربط: `POST /bindings` (run_id جاهزة + symbols مختارة + activate_now) · `GET /bindings` · `GET /bindings/{id}` (التكوين المصدر قابل للفحص) · `PUT` (add/remove_symbols — بلا كسر التفعيل) · `DELETE` (**المفعّل يُرفض 409 — اعرض رسالة «عطّله أولاً»**) · `activate/deactivate` (ينعكس على الماسح ثواني) · `export`/`import` JSON.

### المقابض
`GET/PUT /config` · `GET/PUT /workers` (2/4/6/8 + قيمة حرة · يسري الموجة التالية) · `GET/PUT /compute` (auto/cpu/gpu + detected) · `GET /market?quote_asset=` · `GET /blacklist` (قراءة) · `GET /metrics` (عملات/دقيقة · جلب بمحركاته · store_hit_pct) · `GET/PUT /sources` (ترتيب وتفعيل محركات الجلب) · `GET /store` (تغطية كل متسلسلة بمصدرها وحالتها full/partial/gapped) · `POST /store/resync` (سبب إلزامي · target_source مع series حصراً).

---

## 2) 🛰️ الماسح — `/api/v1/radar` (34 نقطة)

### الحالة والتحكم
`GET /health` (خيط+كلب{revives}+بث+ميزانية) · `GET /status` ⭐ (counts{cold,hot,live_signals,bound_coins,adopted_coins} · آخر دورة/نبضة · scanner{source,scope,manual_strategy_id} · staleness{level:fresh/stale/down}) · `POST /engine` (start/stop/restart) · `GET/PUT /config` · `GET/PUT /intervals` (بارد 5د–24س · حار 1د–60د) · `GET/PUT /gates/gate1` (timeframe 5m/15m/1h + **zigzag_length 226 وأي رقم** + depth/confirm/tolerance) · `GET/PUT /gates/gate2` (htf_timeframe + **ema_periods قائمة قابلة للتحرير** + ordering strict_full/min_seats) · `GET/PUT /quote_asset`.

### الأقسام والإشارات
- `GET /cold` — صفوف: symbol · bound · gate1{passed,last_high,prev_high,last_low,prev_low} · gate2{passed,ema_values[{period,value}]} · last_cold_check_at
- `GET /hot` ⭐ — نفسها + `entered_hot_at` + **`last_signal` معروضة بجوار كل عملة (إلزامي): type · strategy · price · age_minutes · signal_candle_time**
- `GET /history/hot` — سجل دخول/خروج مع السبب ولقطة البوابتين
- `GET /signals/live` ⭐ — البث: آخر صالحة فقط لكل (عملة×استراتيجية) + فلتر `age_minutes`
- `GET /signals/history` — بفلاتر symbol/strategy/timeframe/state
- `GET /signals/marks/{symbol}/{tf}?from&to` ⭐ — **علامات الشارت**: كل إشارة عند شمعتها بحالتها (live/invalidated/superseded) — ارسمها عند فتح الشارت بعد أيام
- `GET /candles/{symbol}/{tf}?limit&to` — شموع حلقات الماسح للشارت (حد 5000)
- `GET /shadow` — المكتوم تشخيصياً (30 يوماً)

### الفاحص والبلاك ليست
`GET/PUT /scanner/mode` (source: binding/manual + scope: bound_only/bound_and_universe/bound_and_hot — **ثلاثتها خيارات منفصلة**) · `GET /bindings` (قراءة فقط — التعديل عند التقييم) · `POST /bindings/sync`.
البلاك ليست: `GET /blacklist` (rows + counts_by_category · بحث q) · `POST` إضافة (تسري فوراً) · `PUT /{symbol}` · `DELETE` منطقي · `POST /restore/{symbol}` · `GET /audit` · `POST /reload` · `GET /export` · `POST /import` (merge/replace).

**قاعدة ذهبية للعرض:** عملة محظورة تظهر `blacklist:sharia` أينما وردت — لا «خارج النطاق» أبداً.

---

## 3) ⚡ التنفيذ — `/api/v1/exec` (34 نقطة)

### الحسابات (ديمو أولاً C13)
`GET /accounts` (القناع `n8fX…9Kq2` لا المفتاح أبداً · mode testnet/live · status · balance_snapshot · auto_execute) · `POST /accounts` (**فحص فوري إلزامي** — فشل = `EXEC_ACCOUNT_KEY_INVALID` وبلا تخزين) · `GET /accounts/{id}` (تفصيل + آخر 50 أمراً + إحصاءات مراكز) · `PUT` · `DELETE` (المفعّل يُرفض · المفاتيح تمسح فيزيائياً) · `POST /test` · `POST /enable|disable` · `GET /balances` حية · `POST /mode` (**بوابة C13: العبارة الحرفية `أعتمد-الحساب-الحقيقي`** — حقل confirm_phrase نص حر يكتبه المالك بيده) · `POST /credentials` (خانتا testnet/live كلٌّ تُفحص على عنوانها §14.2) · `GET /accounts/{id}/wallet` ⭐ (**الاستيراد الكامل**: account_info + كل الأرصدة + open_orders + recent_trades — بيانات الديمو كاملة، وتبديل الوضع يعيد استيراد الحقيقي كاملاً).

### الأوامر والمراكز والصفقات
`GET /orders` (فلاتر account/symbol/status/source) · `POST /orders` يدوي (بوابة كاملة · مفتاح الإيقاف يرفض 409) · `GET /orders/{id}` (**أحداثه كاملة خطوة خطوة**) · `POST /orders/{id}/cancel` · `GET /positions` (مفتوحة/مغلقة + realized_pnl) · `GET /positions/{id}` · `GET /trades` ⭐ (**قسم الصفقات المنفصل §14.3**: كل تعبئة بعمولتها وpnl المجمد) · `GET /trades/{id}` (أمرها + لقطة الإشارة المصدر إن وجدت).

**الأمر المحجوب (blocked):** يرجع 200 داخل المظروف لكن `status=blocked` و`risk_checks[{gate,passed,limit,actual,reason}]` — **اعرضه بلون تحذير صريح** (نتيجة بوابة وليس خطأ شبكة).

### الإشارات → تنفيذ
`GET /signals/pending` ⭐ (الإشارات الحية + **علم حالة التنفيذ لكل حساب**: available/executed/blocked) · `POST /signals/{signal_id}/execute` (account_id + quote_amount — **التكرار مرفوض 409**) · `GET /signals/{signal_id}/executions`.

### المحرك والسلامة
`GET /health` (حسابات + كلب + **حالة مفتاح الإيقاف — شارة حمراء ثابتة في كل شاشات التنفيذ عند تفعيله**) · `GET /status` · `POST /engine` (start/stop/restart/**rearm** لإعادة التسليح) · `GET/PUT /config` · `GET/PUT /risk` (max_quote_per_order · max_open_positions · daily_loss_limit_pct) · `POST /killswitch` · `GET /events` (تدقيق دائم بفلاتر) · `GET /metrics`.

### حزمة الشارت المركزية `GET /exec/chart/{symbol}/{tf}?from&to` ⭐
**نقطة واحدة = الشارت المكتمل**: candles[] + zigzag.pivots[] (مؤكدة) + fibo(levels+swing) + ema[] (5 طبقات) + signal_marks[] (بحالتها) + trade_marks[] (**إحداثيات الدخول والخروج والربح مكتوب عند الخروج** — «نفتح الشارت ونرى الربح ومكان الدخول»). حساب كله خلف الـAPI — **لا تحسب مؤشراً واحداً في الواجهة**.

---

## 4) 🔔 الإشعارات — `/api/v1/notifications`
`GET ?engine&category&severity&unread_only` → rows[] + unread_count + **poll_interval_seconds (5 مع أوامر جارية · 10 عادي)** — حوّل الجديد إلى **توست عائم + صوت** · `POST /read` (ids أو "all") · `GET/PUT /config` (sounds_enabled · muted_categories · muted_severities — يحفظ هنا ليقرأه كل جهاز).
كل إشعار يحمل `payload.target = {lab, tab, params}` — **نقره يفتح موضعه بالضبط** (تنقل عميق).

---

## 5) خريطة شاشات مقترحة (عن تجربة العقد)
1. **مختبر التقييم**: منشئ تشغيلة (مصدر+تواريخ+عمال+تسعير) → شريط تقدم حي → جدول نتائج كامل التفاعل → درج تحقق ذهبي → اختيار → ربط.
2. **غرفة الماسح**: بطاقة حالة (بث/تقادم/كلب) · قسمان بارد/حار بأعلام البوابات **والإشارة بجوار كل عملة** · بث الإشارات الحية بفلتر العمر · سجل الحارة والمكتوم · إدارة البلاك ليست.
3. **غرفة التنفيذ**: بطاقة مفتاح الإيقاف (حمراء عند التفعيل) · حسابات ثنائية الاعتماد (خانتا ديمو/حقيقي) · إشارات للتنفيذ بزر «تنفيذ» لكل حساب · أوامر/مراكز/صفقات (تبويب صفقات يتدفق 5ث) · محفظة كاملة لكل وضع.
4. **الشارت المركزي**: من حزمة `/exec/chart` — طبقات قابلة للإظهار/الإخفاء (زقزاق/فيبو/EMA/علامات إشارات/علامات صفقات).
5. **مركز الإشعارات**: جرس بعدّاد + توست + أصوات + كتم تفصيلي.

## 6) ما لا تفعله الواجهة (حدود صريحة)
- لا مصادقة ولا توكن ولا تسجيل دخول — **هوية النظام الدائمة C18** (لوحة مالك).
- لا حساب مؤشرات في الواجهة — كل الأرقام من الـAPI حصراً.
- لا تفترض قاعدة اختيار/تصنيف — المالك يبني رؤيته (Preset اختياري يعرّفه هو).
- لا تعرض مفتاح API كاملاً أبداً — القناع فقط.
- العلامة الخضراء = مخرج استراتيجية بشروطها — **ليست توصية شراء** (اعرضها كذلك).
