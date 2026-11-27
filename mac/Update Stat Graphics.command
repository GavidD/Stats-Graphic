#!/bin/bash
# Double-click to get the newest stat_graphics.py from GitHub.
# The download is checked before it replaces anything; the old file is kept for "Undo last update".
# Your projects, headshots, logos and PNGs (~/StatGraphics) are never touched.
cd "$(dirname "$0")" || exit 1
REPO="GavidD/Stats-Graphic"
BRANCH=$(cat .branch 2>/dev/null || echo main)
NOPAUSE=$1
hold(){ echo; echo "$1"; [ "$NOPAUSE" = "--no-pause" ] && return; read -n1 -s -r -p "Press any key to close this window."; echo; }

echo "Checking GitHub for the newest version (branch: $BRANCH)..."
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
# Ask for the exact latest commit so we never get a stale cached copy.
INFO=$(curl -fsS --max-time 20 "https://api.github.com/repos/$REPO/commits/$BRANCH" 2>/dev/null | python3 -c '
import json,sys
try:
    c=json.load(sys.stdin); print(c["sha"]); print(c["sha"][:7]+"  "+c["commit"]["committer"]["date"][:10]+"  "+c["commit"]["message"].splitlines()[0])
except Exception: pass' 2>/dev/null)
SHA=$(echo "$INFO" | sed -n 1p); DESC=$(echo "$INFO" | sed -n 2p)
REF=${SHA:-$BRANCH}
if ! curl -fsSL --max-time 90 "https://raw.githubusercontent.com/$REPO/$REF/stat_graphics.py" -o "$TMP/stat_graphics.py"; then
  hold "Could not download (no internet?). Nothing was changed."; exit 1
fi
if [ -f stat_graphics.py ] && cmp -s "$TMP/stat_graphics.py" stat_graphics.py; then
  [ -n "$DESC" ] && echo "$DESC" > VERSION.txt
  hold "You already have the newest version${DESC:+ ($DESC)}."; exit 0
fi
# Self-check: it must compile and load (in a throw-away data folder) before we use it.
if ! python3 -m py_compile "$TMP/stat_graphics.py" || ! STATGFX_HOME="$TMP/home" python3 - "$TMP/stat_graphics.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("sg_check", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m); assert "<html" in m.PAGE and callable(m.main)
PY
then
  hold "The new version failed its self-check, so it was NOT installed. Your current version still works."; exit 1
fi
[ -f stat_graphics.py ] && cp -p stat_graphics.py stat_graphics.previous.py
cp "$TMP/stat_graphics.py" stat_graphics.py.new && mv -f stat_graphics.py.new stat_graphics.py
echo "${DESC:-$BRANCH $(date +%Y-%m-%d)}" > VERSION.txt
echo "Updated to: $(cat VERSION.txt)"
if curl -fs --max-time 2 http://127.0.0.1:8765/api/status >/dev/null 2>&1; then
  echo
  echo "Stat Graphics is still running the OLD version."
  echo "When you are NOT on air: press Control+C in its window, then double-click 'Start Stat Graphics'."
fi
hold "Done."
