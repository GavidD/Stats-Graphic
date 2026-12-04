# Decisions & rationale

| Decision | Why | Revisit if |
|---|---|---|
| Photoshop only as a one-off prep batch (background removal, 2026-12-04) | Its cut-outs are much better than anything in Pillow; it runs once before a show, never per refresh, and is skipped/asks while NDI is live. | if it ever causes stutter off-air too |
| Drop Photoshop automation | Driving Photoshop (AppleScript/JSX `do javascript`) made the **incoming NDI video stutter on every update**. | never |
| Pillow renderer, not a browser/canvas renderer | Tiny dependency, deterministic output, cheap: only changed graphics re-render; shadows computed on cropped regions. 50 graphics with a 60 s refresh is trivial. | need effects Pillow can't do (gradients/animation) |
| Local web UI (stdlib `ThreadingHTTPServer`) | No GUI toolkit to install on macOS; drag/drop + live preview are easy; one file. | packaging as a real `.app` (PyInstaller/Tauri) |
| Single file | The user copies/replaces one file; zero build step. | file grows past maintainability → split but keep a bundled build |
| **Auto-discovered stat menus** | Works for any sport/feed without code; unknown attributes still appear by raw key. `LABELS`/`IMPORTANT`/`PRIORITY` only *beautify/order*. | — |
| Flattened keys (`attack.k`) | Uniform `<source>:<key>` strings; the season PDF reuses the same keys. | — |
| "Our team" by keywords (`our_team`) | Home/visitor flips each game; `U:`/`O:` always mean us/them. | — |
| Own formula parser (`calc_eval`) | No `eval`/security risk, predictable errors; refs validated against the feed. | need more functions |
| Errors show `-`, blanks show nothing | Never put an exception or `None` on air; the editor note explains. | — |
| Counter-diff last-scorer (men's VB) | Feed has no play-by-play. Diffing `attack.k`/`serve.sa`/`block.*` between refreshes works with 5 s polling. | feed gains plays, or use `<breakdowns>` to detect opponent-error points |
| Reset last scorer on **set change**, not on counters dropping | Corrections lower counters constantly (scorekeeper fixes) and used to blank the card; counters are match totals anyway. | — |
| NDI via **ctypes** against the installed `libndi` | No pip build step (cyndilib/ndi-python are painful on Apple Silicon); NDI Tools already installed for his workflow. | — |
| NDI frames re-sent at 5 fps, skipped with no receivers | Receivers drop silent sources; static graphics are cheap to resend; 0 CPU when nobody watches. | ProVideoPlayer wants more/less |
| Logo choice is project-level (`opp_logo`), logo items are `photo` items with `photo_src` | One dropdown flips every graphic; reuses all photo styling/shadow code; old projects keep working (`photo_src` defaults to `player`). | per-graphic overrides needed |
| Season stats stored in `season.json`, not `project.json` | The browser round-trips the whole project on every save; keep large parsed data server-side. Two slots (our/opp). | multi-team or multi-season history |
| PDF parsing by **word x-positions** (pdfplumber) | `pdftotext -layout` merges columns/names; positions give exact column assignment and handle names with spaces. | scanned PDFs (needs OCR) |
| `pdfplumber` optional, no auto-install | Keep the core dependency list = Pillow only; the upload shows the exact `pip install` command. | — |
| Minimum refresh 5 s | Be polite to Sidearm; volleyball tracker works well at 5 s. | — |
| Resize = scale font size / photo w,h about the opposite edge | Matches how designers expect group scaling to behave; text has no width param. | add true text boxes with wrap/auto-fit |

## Gotchas discovered the hard way
- Tests that use a **long team name** in a text box (e.g. "University of British Columbia Okanagan" at size 60) produce a 1,400 px wide box that is off-canvas — resize/snap tests must use short stats (`U:POINTS`).
- A page-level `ResizeObserver` fires before `S` loads → `cur()` is guarded (`S&&…`).
- Don't rebuild DOM elements that hold pointer capture mid-drag (resizing uses window listeners; grips are only rebuilt on release).
- Regex strings inside the Python patch scripts need double escaping when the patch itself is a non-raw string — verify the written file, not the patch.
- Shell `cd` into a temp dir that vanished (sandbox reset) silently skips `&&` chains — verify patches applied by grepping.
- The first volleyball last-scorer attempt assumed play-by-play existed for both genders; it only exists for the women's feed.
