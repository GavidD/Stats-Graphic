#!/bin/bash
# UI smoke test: fresh temp project + season PDF, app on a spare port, every editor flow at 1280x720 and 1920x1080.
# Needs node + playwright (pre-installed in the Claude sandbox). Screenshots go to $OUT (default: a temp dir).
set -e
cd "$(dirname "$0")/../.."
OUT=${OUT:-$(mktemp -d)}; PORT=${PORT:-8897}
for size in "1280 720" "1920 1080"; do
  H=$(mktemp -d); python3 tests/ui/make_project.py "$H"
  STATGFX_OSASCRIPT="python3 $PWD/tests/fake_osascript.py" STATGFX_HOME=$H STATGFX_PORT=$PORT STATGFX_NOBROWSER=1 python3 stat_graphics.py > "$H/app.log" 2>&1 & APP=$!
  trap 'kill $APP 2>/dev/null || true' EXIT
  for i in $(seq 40); do curl -s localhost:$PORT/api/status >/dev/null && break; sleep .25; done
  curl -s -X POST --data-binary @tests/fixtures/2026_Season_Stats_ubco_mvb.pdf "localhost:$PORT/api/upload?kind=season&side=U&name=s.pdf" >/dev/null
  curl -s -X POST localhost:$PORT/api/refresh >/dev/null; sleep 2
  STATGFX_HOME=$H node tests/ui/flows.js $PORT $size "$OUT/ui" | grep -v '^PASS' || { kill $APP; exit 1; }
  kill $APP; wait $APP 2>/dev/null || true
done
echo "screenshots: $OUT"
