#!/bin/bash
# Double-click to run Stat Graphics. Keeps the Mac awake while it runs. Close with Control+C (it saves first).
cd "$(dirname "$0")" || exit 1
hold(){ echo; echo "$1"; read -n1 -s -r -p "Press any key to close this window."; echo; }
if [ ! -f stat_graphics.py ]; then hold "stat_graphics.py is missing. Double-click 'Update Stat Graphics' first."; exit 1; fi
if ! command -v python3 >/dev/null; then hold "python3 is not installed. Get it from python.org."; exit 1; fi
if ! python3 -c "import PIL" 2>/dev/null; then
  echo "Installing Pillow (one time only)..."
  python3 -m pip install --user pillow || python3 -m pip install pillow || { hold "Could not install Pillow. Run: python3 -m pip install pillow"; exit 1; }
fi
printf '\033]0;Stat Graphics\007'
[ -f VERSION.txt ] && echo "Stat Graphics version: $(cat VERSION.txt)"
caffeinate -i python3 stat_graphics.py      # caffeinate = no system sleep while the app is running
hold "Stat Graphics has stopped."
