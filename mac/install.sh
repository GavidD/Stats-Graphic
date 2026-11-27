#!/bin/bash
# One-time setup on a Mac. In Terminal:
#   curl -fsSL https://raw.githubusercontent.com/GavidD/Stats-Graphic/main/mac/install.sh | bash
# Creates ~/StatGraphicsApp with three double-click files: Start, Update, Undo last update.
# Your data folder (~/StatGraphics) is not touched.
set -e
REPO="GavidD/Stats-Graphic"; BRANCH=${STATGFX_BRANCH:-main}
APP="$HOME/StatGraphicsApp"; RAW="https://raw.githubusercontent.com/$REPO/$BRANCH/mac"
command -v python3 >/dev/null || { echo "python3 is not installed. Install it from python.org, then run this again."; exit 1; }
mkdir -p "$APP"; cd "$APP"
for f in "Start Stat Graphics.command" "Update Stat Graphics.command" "Undo last update.command"; do
  curl -fsSL "$RAW/${f// /%20}" -o "$f"; chmod +x "$f"
done
echo "$BRANCH" > .branch
"./Update Stat Graphics.command" --no-pause
python3 -c "import PIL" 2>/dev/null || python3 -m pip install --user pillow || python3 -m pip install pillow || echo "!! Install Pillow yourself: python3 -m pip install pillow"
python3 -c "import pdfplumber" 2>/dev/null || python3 -m pip install --user pdfplumber || echo "(optional) pdfplumber not installed - only needed for season-stats PDFs"
echo
echo "Installed in $APP"
echo "Double-click 'Start Stat Graphics' to run it. Tip: drag it to the Dock."
open "$APP"
