# Stat Graphics

Live sports-stat graphics from a SIDEARM/PrestoSports XML feed → transparent PNGs and NDI sources, with a drag-and-drop editor in your browser. One Python file, runs on macOS.

```bash
python3 -m pip install -r requirements.txt     # pillow (+ pdfplumber for season-stats PDFs)
python3 stat_graphics.py                       # editor opens at http://127.0.0.1:8765
```
Data lives in `~/StatGraphics` (`project.json`, `assets/`, `headshots/`, `logos/`, `output/`, …). NDI output needs the free [NDI Tools](https://ndi.video/tools/).

Docs: `CLAUDE.md` (start here for Claude Code), `docs/OVERVIEW.md`, `ARCHITECTURE.md`, `FEATURES.md`, `FEED-FORMATS.md`, `DECISIONS.md`, `TESTING.md`, `ROADMAP.md`, `HISTORY.md`.
Tests: `python3 -m unittest discover -s tests -v`.
