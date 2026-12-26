# حزمة دمج: إضافة خطوط RSI 3D و RSI 1W الحية اللحظية للشارت المركزي — 2026-12-26

## الملخص
تصدير سلسلتَي `RSI(14)` الحيّتَين اللحظيّتَين على فريمَي `3D` و`1W` ضمن `POST /api/v1/overlays/compute` داخل `overlays.lmr_gates.series` (خطّان صافيان فقط بدون MA وبدون BB وبدون تظليل، مطابقتان 100% لأسلوب `RSI 1H` و`RSI 1D` الحيين):
- `lmr_rsi_3d_value`: قيمة `RSI(14)` الحي اللحظي لفريم `3D`
- `lmr_rsi_1w_value`: قيمة `RSI(14)` الحي اللحظي لفريم `1W`

## الملف المحدّث (تطابق 3-way SHA-256)
- `app/services/indicators/overlays_lmr_gates.py` (`1dd6b4630a53ef3ffc452ec6508d9c6e199fb613f2dcc71ff4f35d6193e89a3c`)
