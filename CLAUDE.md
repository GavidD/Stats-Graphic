# CLAUDE.md — Stat Graphics

Single-file Python app (`stat_graphics.py`, ~2,400 lines) that turns a **live Sidearm/PrestoSports XML stats feed** into **transparent PNG graphics** and **NDI video sources** for live sports broadcasts. It runs a local web UI where the operator drags in a background, places text / headshots / logos, and picks which stats appear. Built for UBC Okanagan (UBCO) Heat broadcasts.

Read `docs/` for depth: `OVERVIEW.md` (goal + user), `ARCHITECTURE.md`, `FEATURES.md` (spec grammar), `FEED-FORMATS.md`, `DECISIONS.md`, `TESTING.md`, `ROADMAP.md` (**start here for what's next**), `HISTORY.md`.

## The user
David Goerzen — live production switcher/director (5 yrs), UBCO physics student, Kelowna BC. Runs this on a **MacBook Air M3, 16 GB**, feeding **ProVideoPlayer over NDI**. Live TV context → **reliability beats cleverness**: never crash, never show a stale/ghost value without it being obvious, never lose saved work, never cause video stutter.

How he likes to work (apply in chat replies):
- Short, action-oriented explanations. End explanations with one comprehension-check question.
- He tests on a real Mac and pastes terminal errors / feed XML back. He often gives a feed URL and says "it's broken" — reproduce against the real feed structure first (save it as a fixture), then fix.
- Don't build the "ideas" in `docs/ROADMAP.md` unless he asks. "Don't implement yet" means list only.

## Run / test
On the user's Mac the app is installed by `mac/install.sh` into `~/StatGraphicsApp` and updated with the double-click `Update Stat Graphics.command` (pulls `stat_graphics.py` from GitHub `main`, self-checks, keeps `stat_graphics.previous.py`). So **changes reach him only when merged to `main`**; keep `stat_graphics.py` the single runnable file.
```bash
python3 -m pip install pillow            # required
python3 -m pip install pdfplumber        # optional: season-stats PDF upload
python3 stat_graphics.py                 # opens http://127.0.0.1:8765 ; data in ~/StatGraphics
python3 -m unittest discover -s tests -v # 27 tests, no network (uses tests/fixtures)
tests/ui/run.sh                          # Playwright: every editor flow at 1280x720 + 1920x1080, zero console errors
```
Env vars: `STATGFX_HOME` (data dir, use a temp dir in tests), `STATGFX_PORT` (8765), `STATGFX_NOBROWSER=1`, `NDI_LIB` (path to libndi), `NDI_RUNTIME_DIR_V6/V5/...`.
Pointing `feed_url` at a `file:///...xml` works and is the way to simulate a game (edit the file → app sees the change). Minimum refresh interval is clamped to 5 s.

## Architecture in 10 lines
1. `Engine.loop()` (thread) → every `interval` s: `fetch()` → `build_feed(xml)` → `render_all()`.
2. `build_feed` flattens any sport into one dict: `teams{H,V}`, `players{H,V:[{num,side,id{},stats{}}]}`, `game{}`, `catalog` (auto-discovered stat menus), `last_scorers`, `important`, `ratio`, `u` (our side).
3. Stat keys are **flattened attribute paths**: basketball `tp`, `fgm`; volleyball `attack.k`, `serve.sa`, `block.ba`; soccer `shots.sog`.
4. A graphic = background + items. `render_all` hashes each graphic + its resolved dynamic parts (`sig`); **only changed graphics are re-rendered**, written atomically as `<output>/<folder>/<name>.png`, and pushed to NDI if `g["ndi"]`.
5. Item text comes from `item_text()` → `value_for()` (`G: U: O: H: V: PL: PS:` sources), `CALC` (own safe expression parser, no `eval`), or `CUSTOM`.
6. Players are chosen by a **player spec**: `U:13`, `O:@tp` (leader), `A:@last`/`U:@last`/`O:@last` (last scorer). See `FEATURES.md`.
7. Last scorer: basketball + women's volleyball parse play-by-play; **men's volleyball has an empty `<plays>`**, so `Engine.track_scores()` diffs kill/ace/block counters between refreshes.
8. NDI: ctypes against the user's installed `libndi.dylib` (no pip package). One sender per graphic with NDI on; frame re-sent 5×/s.
9. UI = one HTML/JS string `PAGE` (raw triple-quoted) served by `ThreadingHTTPServer`; state saved via `POST /api/project` (atomic + fsync + `.bak`).
10. Everything durable lives in `~/StatGraphics` (`project.json`, `assets/ fonts/ headshots/ logos/ output/ season/`, `season.json`, `last_feed.json`).

## Conventions & gotchas
- **Single file on purpose** (the user copies one file around). If you split it, keep a single-file build or tell him.
- `PAGE` is a **raw string**: never put `"""` inside it. Check JS with: extract the `<script>` body to a file and run `node --check`.
- `python3 -m py_compile stat_graphics.py` after every edit; run the unit tests; for UI changes drive the page with Playwright (see `TESTING.md`).
- UI design system: CSS variables on `:root`, `toast()` / `ask()` instead of alert/confirm/prompt (never reintroduce native dialogs), settings live in the `#settings` drawer, inspector sections are `<details class="sec">`. See ARCHITECTURE.md → Frontend.
- Selection model in JS: `sel` = primary id, `ms` = all selected ids; always read via `ids()` / `selItems()`; `item()` returns the item only when exactly one is selected. Preview boxes come from the server (`X-Boxes` header) in canvas px; `scale()` converts to screen px.
- Item `x,y`: photo/logo = **center**; text = left/center/right edge per `align`, vertical middle.
- Saving: never write `project.json` non-atomically; corrupt files are quarantined (`.corrupt-<ts>`) and `.bak` is tried.
- Feeds may contain `<player>` elements with **no stat children** and a pseudo-player `uni="TM"` (skipped). Names are `"Last, First"`.
- Network in the Claude sandbox depends on the session's environment: earlier sessions could not curl `sidearmstats.com`/team sites (proxy 403); on 2026-11-27 the user allowed full access and curl worked. Save any page you rely on as a fixture (`tests/fixtures/web_*.html.gz`). On the user's Mac it works normally.
- Photoshop-era scripts are in `legacy/` (abandoned: Photoshop automation made the NDI video stutter). Don't revive live Photoshop updates. The only Photoshop use now is the one-off background-removal batch (skipped while NDI is live) — untested against real Photoshop.

## Current state (2026-11-27)
Everything in `FEATURES.md` (incl. undo/redo, auto-hide, scoring pop-up, web import of headshots + season stats, headshot cropping, Photoshop background removal, opponent photo folder) is implemented and unit-tested **except real-hardware checks**: NDI has only been tested against a fake `libndi` (struct layout matches SDK; alpha premultiplication unverified), the men's-volleyball last-scorer tracker has only been simulated, and the logo / season-PDF features have not yet been run by the user on a live show.

**Open request to resume:** "now add the ability to do season stats by player." Season stats already display for any chosen player (`PS:` source), so the intent was ambiguous; the user didn't pick. Candidates (details in `ROADMAP.md`): (a) season leaders as a player spec, (b) ranked "top season stats" per player (`#1, #2…` like the live ones), (c) a per-player season table graphic + "make a card for every player". **Ask which (or all) before building.**
