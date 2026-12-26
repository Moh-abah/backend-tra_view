# حزمة دمج استعادة حارس Volume Climax (1h + 1d) — 2026-12-26

## الملخص
استعادة تفعيل حارس ذروة الحجم الانفجاري (`Volume Climax · 1h + 1d`) بالكامل على مستوى المنظومة كلها (جميع المحركات الحية + قوالب الباك-تست):
- **الذراع الأول (`1h Blow-Off`):** حجم أي شمعة من آخر `3` ساعات مغلقة `≥ 7.0×` متوسط الـ `20` ساعة السابقة ← تجميد الدخول الجديد `3` ساعات (`volume_climax_h1_rvol=7.0`, `volume_climax_h1_lookback=3`).
- **الذراع الثاني (`1d Upper-Wick Climax`):** آخر شمعة يومية مغلقة بحجم `≥ 3.0×` متوسط الـ `20` يوماً السابقة + ذيل علوي `≥ 45%` ← تجميد الدخول الجديد `24` ساعة (`volume_climax_d1_rvol=3.0`, `volume_climax_d1_uw_min=0.45`, `volume_climax_d1_lookback=1`).
- **النطاق:** حراسة الدخول (`BUY`) فقط — لا يلمس المراكز المفتوحة ولا الخروج (`SELL`).

## الملفات المحدّثة (تطابق 3-way SHA-256)
- `app/services/strategy/live_registry.py` (`fec9966731ffb92511b16c4694abecfaaa5b6c052341d6d98ecbb678ab9f266c`)
- `app/services/strategy/presets.py` (`ecd0de2354fd02fb287f3c9616f410d60e61819a5c8deb541b33be2f6b5cea2b`)

## ملاحظة للفرونت
لا يلزم أي تعديل جديد على الواجهة — الحقول نفسها تعود تلقائياً من الـ API الحي (`/api/v1/exec/strategies` و`/api/v1/strategies1/presets`).
