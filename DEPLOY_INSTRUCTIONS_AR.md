# تعليمات الدمج والنشر النهائية — حزمة RADAR-RM1-2545 (النسخة المُدقّقة والمُحصّنة)

## ما تتضمنه هذه الحزمة (Spot فقط — خالية 100% من ملفات EXEC)
1. **الماسح الجديد (`radar_profile = 'rm1_2545'` افتراضياً)** مع إبقاء القديم (`legacy_hh_hl_ema`) معزولاً بدون حذف.
2. **القمع السداسي الهرمي (`Funnel`)** المطابق لـ `#10002545` على فريم الدقيقة `1m` (`hot_scan_interval_minutes = 1` تلقائياً عند الترقية):
   - `COLD → HOT`: البوابة 1 (`LL 15m` طول 100 · شمعتان خضراوان · `LL-RELOCK1`) + البوابة 2 (`EMA 50/100/200` على `60m` بدون ترتيب `base=999`).
   - داخل `HOT`: البوابة 3 (`RSI 1H/1D Hold` أولاً) → البوابة 4 (`MACD 3D/1D`) → البوابة 5 (`MACD 4h/1h`) → البوابة 6 (`Fractal p200 1m` بنافذة `3,000` شمعة) + `Trailing Reclaim` الشرطية + إشارة الخروج `SELL` (`MACD 4h/1h` سلبي دقيقتين).
3. **إصلاحات التحصين الـ 9 المُضافة بعد مراجعة حزمة الوكيل الأول**:
   - منع تجمّد النظام (`asyncio.to_thread` + `_LMR_CTX_LOCK` + `asyncio.sleep(0)` — 0 تجمّد تحت التزامن).
   - ضمان عدم تفويت إشارة الخروج `SELL` حتى لو تزامنت مع طرد العملة (`HOT → COLD`).
   - استثناء إشارة الخروج `SELL` من فلتر السيولة ومن إسقاط `born_stale` وعدم مسحها من `last_signal`.
   - تمرير أحدث سعر حي (`1m` / `15m`) للبوابات الحية.
   - رفع نافذة `1m` لترند `p200` من `1500` إلى `3000` شمعة حتى لا تفوت إشارات بسبب عدم اكتمال قمتي `p200`.
   - ترقية تلقائية لـ `hot_scan_interval_minutes = 1` عند الترحيل + فحص طزاجة `BUY` على أحدث شمعة `1m`.
   - مفاتيح رقمية مسطحة كاملة في `signal_snapshot` متوافقة 100% مع الواجهة الأمامية.
   - **إصلاح إحماء الشارت المركزي الحي (`LIVE-CHART-LMR-WARMUP1` في `app/routers/overlays.py`)**: ضخ إحماء `3D / 1D / 4h / 1h` تلقائياً عبر `set_lmr_htf_context` داخل `/api/v1/overlays/compute` حتى تظهر الماكدات الأربعة (`3D/1D/4h/1h`) و`RSI 1H/1D + MA` والتظليل الأصفر كاملة 100% من أول شمعة على فريم `1m`!
   - **حراسة إشارة الخروج `SELL`**: منع بث أي إشارة خروج `SELL` على عملة لم يسبق للنظام إصدار إشارة شراء `BUY` لها أو لا تملك صفقة مفتوحة في `exec_positions`.

## خطوات النشر على السيرفر (`161.97.73.254`)
```bash
cd ~/TR_platform/backend
unzip -o RADAR_RM1_2545_FINAL_MERGE_PACKAGE.zip
docker compose up -d --build backend celery-worker
```

## التحقق السريع بعد النشر
```bash
docker compose exec backend python verify/verify_radar_rm1_2545.py
docker compose exec backend python verify/verify_radar_rm1_2545_hardening.py
```
