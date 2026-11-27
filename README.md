# Stat Graphics

Live sports-stat graphics from a SIDEARM/PrestoSports XML feed → transparent PNGs and NDI sources, with a drag-and-drop editor in your browser. One Python file, runs on macOS.

```bash
python3 -m pip install -r requirements.txt     # pillow (+ pdfplumber for season-stats PDFs)
python3 stat_graphics.py                       # editor opens at http://127.0.0.1:8765
```
Data lives in `~/StatGraphics` (`project.json`, `assets/`, `headshots/`, `logos/`, `output/`, …). NDI output needs the free [NDI Tools](https://ndi.video/tools/).

## Run and update on a Mac (no more renaming V15, V16…)
One time, in Terminal:
```bash
curl -fsSL https://raw.githubusercontent.com/GavidD/Stats-Graphic/main/mac/install.sh | bash
```
This makes **`~/StatGraphicsApp`** with three double-click files (drag *Start* to the Dock):
- **Start Stat Graphics** — runs the app (keeps the Mac awake while it runs; Control+C saves and quits).
- **Update Stat Graphics** — downloads the newest `stat_graphics.py` from GitHub, self-checks it (compiles + loads) before replacing anything, keeps the old one. Never update during a show; restart the app afterwards.
- **Undo last update** — swaps back to the previous version (run again to swap forward).

Your data in `~/StatGraphics` is never touched by any of these. Updates follow the branch in `~/StatGraphicsApp/.branch` (`main` by default).

Docs: `CLAUDE.md` (start here for Claude Code), `docs/OVERVIEW.md`, `ARCHITECTURE.md`, `FEATURES.md`, `FEED-FORMATS.md`, `DECISIONS.md`, `TESTING.md`, `ROADMAP.md`, `HISTORY.md`.
Tests: `python3 -m unittest discover -s tests -v`.
