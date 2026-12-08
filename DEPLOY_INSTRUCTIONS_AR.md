# تعليمات الدمج والنشر — حزمة LMR-DEFAULTS-RSI-MA1 + SMART-VISUAL-WINDOW1

## ما الجديد في هذه الحزمة النهائية
1. **تثبيت قاعدة الماكد افتراضياً دائماً (`macd_require_above_signal = True`)**:
   - `MACD 3D (5/11/4) line > signal` ∧ `MACD 1D (12/26/4) line > signal` ∧ `MACD 3D > MACD 1D` (فوق أو تحت الصفر).
2. **تثبيت قاعدة إيجابية الـ RSI افتراضياً دائماً (`rsi_require_above_ma = True`) — للدخول والتظليل فقط**:
   - `RSI 1H > RSI 1H MA` ∧ `RSI 1D > RSI 1D MA` (بالإضافة لـ `RSI 1H > RSI 1D` وكلاهما `> 50`).
   - عمود جديد `ind_lmr_rsi_ma_ok` + حجب الدخول (`RM1`، `S1/S2/S3`، `Auto-Buy`) + تحديث التظليل الأصفر `ind_lmr_rsi_cross_shade_on`.
   - **عزل تام عن الخروج الفوري**: `ind_lmr_rsi_cross_ok` يبقى حصراً (`RSI 1H > RSI 1D`) فلا يُغلق أي مركز مفتوح بسبب الـ `MA`.
3. **لقطة الإشارة الحية (`signal_snapshot`)**: تتضمن الآن أيضاً `rsi_1h_ma` و`rsi_1d_ma` و`rsi_ma_ok` بجانب كامل قيم MACD وRSI وLL وEMA.
4. **النافذة البصرية الذكية (`SMART-VISUAL-WINDOW1`)**: `<= 20,000` شمعة كاملة 100%، والسنوية آمنة من `OOM` مع نافذة `±120` دقيقة `1m` كاملة حول كل صفقة وإشارة.

## خطوات النشر على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o LMR_DEFAULTS_RSI_MA_AND_SMART_VISUAL_MERGE_PACKAGE.zip
docker compose up -d --build backend celery-worker
```

## التحقق السريع بعد النشر
```bash
docker compose exec backend python verify/verify_lmr_defaults_and_rsi_ma.py
docker compose exec backend python verify/verify_full_visual_and_signal_snapshot.py
```
