#!/bin/bash
# Double-click to swap back to the version you had before the last update (double-click again to swap forward).
cd "$(dirname "$0")" || exit 1
hold(){ echo; echo "$1"; read -n1 -s -r -p "Press any key to close this window."; echo; }
[ -f stat_graphics.previous.py ] || { hold "There is no previous version to go back to."; exit 1; }
mv -f stat_graphics.py stat_graphics.swap.py && mv -f stat_graphics.previous.py stat_graphics.py && mv -f stat_graphics.swap.py stat_graphics.previous.py
echo "previous version (restored $(date '+%Y-%m-%d %H:%M'))" > VERSION.txt
echo "Switched back to the previous version."
curl -fs --max-time 2 http://127.0.0.1:8765/api/status >/dev/null 2>&1 && echo "Restart Stat Graphics (Control+C in its window, then 'Start Stat Graphics') when you are not on air."
hold "Done."
