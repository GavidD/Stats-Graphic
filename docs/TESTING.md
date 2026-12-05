# Testing

## Unit tests (fast, offline)
```bash
python3 -m unittest discover -s tests -v
```
`tests/test_core.py` covers: feed parsing of the real men's VB fixture, last-scorer tracker sequence (kill → correction → new set), formula engine incl. failure cases, logo auto-match, NDI struct layout, the season PDF parser/lookup (skipped without `pdfplumber`), auto-hide rules + whole-graphic hide, web import from saved SIDEARM pages (`tests/fixtures/web_*.html.gz`: UFV stats + roster, Brandon stats; headshots via a local test server; mistake checks; URL rules), headshot cropping (originals kept, re-crop from original, reset, path safety, zoom framing), and pop-up timing (baseline never pops, a kill pops, it ends after N s, corrections don't pop, opponent trigger ignores our points, Test now). Sets `STATGFX_HOME` to a temp dir before importing, so it never touches `~/StatGraphics`.

## Run the app headless against a simulated feed
```bash
export STATGFX_HOME=$(mktemp -d) STATGFX_PORT=8899 STATGFX_NOBROWSER=1
# project.json in $STATGFX_HOME with "feed_url": "file:///abs/path/feed.xml", "running": false, and assets/ containing the background
python3 stat_graphics.py &
curl -s localhost:8899/api/status | python3 -m json.tool | head
```
Edit the XML file (e.g. bump `<attack k="2"…>` and `hpoints`) and POST `/api/refresh` (or wait for the interval) to simulate scoring. `running:false` pauses polling (use "Update now"/`/api/refresh`).

## UI tests with Playwright (Chromium is pre-installed in the Claude sandbox; locally `pip install playwright && playwright install chromium`)
Pattern used during development: open `http://127.0.0.1:PORT`, call into page globals (`cur()`, `ids()`, `boxes`, `scale()`) with `page.evaluate`, drive real mouse events (`page.mouse.move/down/up`) for drag, marquee, grips. Checks done: click/shift-click/marquee selection, empty-click deselect, snap guides appear while dragging, resize via SE grip for one item and a group, align + center buttons, Math (formula) inspector (`#i_formula` note text), header logo dropdown → preview pixel color, season source dropdown (21 options) and info text, `+ Logo`. Use **short text stats** so boxes stay on canvas.

## Full UI smoke test (Playwright)
```bash
tests/ui/run.sh            # OUT=/some/dir to keep the screenshots
```
Builds a throw-away project (`tests/ui/make_project.py`: background, 8 text items incl. Math + Season, headshot, logo, 2 folders, NDI on one graphic), uploads the season PDF, then `tests/ui/flows.js` drives every editor flow at 1280×720 and 1920×1080: click/shift/marquee select, group + single grip resize, align/center, drag with snap guide + readout, keyboard nudges/Esc/Ctrl+A, add text/headshot/logo, Math (result + error under the formula), Season source, header logo, folder create/rename/delete and graphic new/rename/delete via popovers, every-player popover, settings drawer (doesn't cover canvas), logo + season uploads (toasts), NDI pill error state, pause/resume, bad feed URL → red health chip, simulated save failure → red SAVE FAILED + retry, undo/redo (keys, button, deleted graphic comes back, text-field undo untouched, Pause not undone), auto-hide (note, amber outline, whole-graphic banner), pop-up (POP tag, Test now on air, goes off after its seconds), From a team website against a local server serving the saved pages (headshots saved/kept, web season stats with mistakes listed, bad-link message), quick player switch (digit jumps to the box, match shown, Enter → player + PNG rewritten < 1.5 s, o8 = opponent, unknown number refused), headshot cropping (zoom field, crop editor: thumbnails, square box resize/move, save, original kept, reset, whole team, Esc), shortcuts, Tab reachability, labels/names, no horizontal scroll, **zero console errors and no native dialogs**.

Round-trip check used for the redesign: load an old project, `save(); await flush()` from the page, diff `project.json` (identical, also identical to the old UI after selecting every item).

## JS syntax check
```bash
python3 - <<'EOF'
import re
s=open("stat_graphics.py").read()
js=re.search(r"<script>(.*)</script>",re.search(r'PAGE = r"""(.*?)"""',s,re.S).group(1),re.S).group(1)
open("/tmp/ui.js","w").write(js)
EOF
node --check /tmp/ui.js
```

## NDI without the SDK
`tests/fakendi/fake.c` mimics the NDI C API and logs frames (size, FourCC `RGBA`, stride, first pixel).
```bash
gcc -shared -fPIC -o tests/fakendi/libndi.so tests/fakendi/fake.c        # Linux; on macOS: -dynamiclib -o libndi.dylib
FAKE_LOG=/tmp/ndi.log NDI_LIB=$PWD/tests/fakendi/libndi.so python3 stat_graphics.py
```
Turn NDI on for a graphic and check the log: `create 'Stat Graphics - <name>'`, then periodic `frame … 1280x300 fourcc=41424752 …`; switching it off logs `destroy`.

## Real-world verification checklist (not yet done by a human)
0. **Photoshop background removal** (never run against real Photoshop yet): crop editor → Remove backgrounds on the UFV folder with NDI off. First run: macOS asks to let Terminal control Adobe Photoshop → Allow. Check the PNGs have clean edges (hair!), `_with_background/` holds the originals, Put backgrounds back works. If it says "didn't look right", Remove Background probably isn't available → note which Photoshop version.
1. NDI Tools installed → a graphic with NDI on appears in ProVideoPlayer's NDI sources; transparency looks right (watch for dark/fringed edges = alpha premultiplication issue); no stutter in other NDI inputs.
2. Live men's VB game (also: a pop-up graphic set to Our team scores should appear for N s after each UBCO kill/ace/block and nothing after opponent errors): refresh 5 s; status bar shows "Last point: …" after the first kill/ace/block; double block credits one player; set change blanks it.
3. Opponent logo dropdown flips logos on all graphics; Auto finds the file for a real opponent id.
4. Season PDF upload on the Mac (`pip install pdfplumber`), then a graphic with `PS:` stats for a real roster; try an **opponent** PDF and a **basketball/soccer** season PDF (parser unverified there).
5. Long soak: leave running a full match; confirm CPU/memory flat and PNGs only rewritten on change.
