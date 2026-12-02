#!/bin/bash
# R70FIX5 — تشغيل الخادم + البطارية في جلسة واحدة
cd /home/z/my-project/tool-results/evalscan/r70-project
rm -f r70fix5.db
export DEBUG=true
export SECRET_KEY='r70fix5-local-battery-secret'
export DATABASE_URL='sqlite+aiosqlite:///./r70fix5.db'
PY=/home/z/.venv/bin/python
$PY -m uvicorn app.main:app --host 127.0.0.1 --port 8100 --log-level warning > /tmp/r70fix5-server.log 2>&1 &
SERVER_PID=$!
echo "server pid: $SERVER_PID"
for i in $(seq 1 40); do
  sleep 1
  H=$(curl -s -m 2 http://127.0.0.1:8100/api/v1/exec/health 2>/dev/null | head -c 30)
  if [ -n "$H" ]; then echo "server up after ${i}s: $H"; break; fi
done
if [ -z "$H" ]; then
  echo "SERVER FAILED TO START"; tail -30 /tmp/r70fix5-server.log
  kill $SERVER_PID 2>/dev/null
  exit 1
fi
sleep 3
cd /home/z/my-project/tool-results/evalscan
$PY R70FIX5-PACKAGE/tests/test_exec_battery_r70fix5.py
RC=$?
echo "battery rc: $RC"
# دليل الاستمرارية: إعادة إقلاع سريعة على نفس القاعدة
kill $SERVER_PID 2>/dev/null
sleep 3
cd /home/z/my-project/tool-results/evalscan/r70-project
$PY -m uvicorn app.main:app --host 127.0.0.1 --port 8100 --log-level warning >> /tmp/r70fix5-server.log 2>&1 &
SERVER_PID2=$!
for i in $(seq 1 40); do
  sleep 1
  H2=$(curl -s -m 2 http://127.0.0.1:8100/api/v1/exec/health 2>/dev/null | head -c 30)
  if [ -n "$H2" ]; then break; fi
done
echo "--- استمرارية بعد إعادة الإقلاع (نفس القاعدة):"
curl -s -m 5 "http://127.0.0.1:8100/api/v1/exec/accounts?page_size=5" | head -c 500; echo
curl -s -m 5 "http://127.0.0.1:8100/api/v1/exec/events?page_size=3" | head -c 400; echo
curl -s -m 5 "http://127.0.0.1:8100/api/v1/exec/status" | head -c 300; echo
kill $SERVER_PID2 2>/dev/null
exit $RC
