# Architecture

One file, `stat_graphics.py`. Sections (search for the banner comments):

| Section | What lives there |
|---|---|
| Paths/constants (top) | `HOME`, `ASSETS`, `FONTS`, `HEADSHOTS`, `LOGOS`, `SEASON`, `PROJECT`, `SNAPSHOT`, `PORT`; `fullsync()`; `DEFAULT` project |
| STAT DISCOVERY | `LABELS`, `SPORT_LABELS`, `PLAYER_LABELS`, `GAME_LABELS`, `PRIORITY`, `LEADER_PREF`, **`IMPORTANT`**, **`SCORE_KEYS`**, **`RATIOS`**; `parse_team`, `parse_player`, `build_feed`, `add_pairs` (made-attempted combos like `fg_ma`) |
| Last-scorer parsers | `find_last_scorers` (basketball), `find_last_scorers_vb` (women's volleyball sentences), `_name_key` |
| Player/stat lookup | `top_stats`, `team_side`, `get_player`, season PDF (`parse_season_pdf`, `season_row/value/columns`, `load/save_season`), `value_for`, `sample_for` |
| Formulas | `calc_tokens`, `calc_eval` (recursive descent), `calc_ref_value`, `fmt_calc`, `calc_text`, `item_text` |
| RENDERING | fonts, `shadow_params`, `soft_shadow_layer`, `draw_text_item`, logos (`list_logos`, `auto_logo`, `resolve_logo`), `find_photo`, `build_tile`, `draw_photo_item`, `render`, `save_png` |
| NDI OUTPUT | `_SendCreate`/`_VideoFrame` ctypes structs, `_ndi_candidates`, `NDIOut` |
| PROJECT STORAGE | `LEGACY`, `migrate`, `load/save_project`, `save/load_snapshot` |
| ENGINE | `Engine`: `fetch`, `track_scores`, `note_score`, `popup_test`, `render_all`, `loop`, `set_project`, `set_season`, `status`, `logo_status`, `season_status`, `lastscore_text` |
| WEB SERVER | `Handler` (GET `/`, `/api/state`, `/api/status`; POST project/preview/upload/refresh/open/season_clear) |
| USER INTERFACE | `PAGE` (HTML + CSS + JS in one raw string) |
| `main()` | creates dirs, starts server + engine thread, signal handlers (save on SIGTERM/SIGHUP), saves on exit |

## Data flow
```
feed_url ──fetch()──► build_feed() ──► feed dict ──► track_scores() (men's VB / no PBP)
                                         │            note_score(): score_key went up → pop_t[A/side] = now
                                         │
                      add SEASON_* game keys if a season PDF is loaded
                                         ▼
 render_all(): for each graphic g:
     parts = [item_text(...) or resolved photo/logo path+mtime for each item]
     vis = pop-up on air? (g.popup: now < max(pop_t[side], pop_force[i]) + popup_secs; else True)
     sig = md5(g, parts, output_dir, headshot_dir [, vis])
     unchanged → skip    changed → render() (auto-hide: hidden items skipped, hide_graphic → transparent)
                                  → transparent if not vis → save_png() (atomic) → NDIOut.set_frame() if g.ndi
     pop_wake = earliest pop-up end → loop() re-renders then
     NDIOut.sync(active) removes senders for graphics switched off
```
- The browser editor uses `POST /api/preview` (renders one graphic in preview mode, returns PNG + `X-Boxes` (item bounding boxes in canvas px) + `X-Notes` + `X-Hidden` `{items:[bool], all:bool}`). `POST /api/popup_test?i=` = pop-up "Test now". `POST /api/web_headshots` / `/api/web_season` = "From a team website" (synchronous; stdlib `urllib` + `html.parser`, see the WEB IMPORT section of the file).
- `GET /api/status` is polled every 2 s by the UI (`S.status`): running, last fetch time, error, catalog, roster, leaders, live values, logos, season info, ndi state, last-scorer text, `popups` (graphic indices on air now), `team_ids` and `web_sites` (suggested roster links) per U/O/H/V, season `checks`.

## Feed dict (what `build_feed` returns)
```
sport: "vbgame" | "bbgame" | "sogame" | ...
u: "H"|"V"            # which side is "our team" (keyword match on team id/name)
teams: {"H": {NAME, ID, SCORE, POINTS?, SERVING?, S<n>?, <stat keys>...}, "V": {...}}
players: {"H": [{num, side, id:{NAME, FIRST, LAST, INITIAL_LAST, NUMBER...}, stats:{key: str}}], "V": [...]}
game: {CLOCK, PERIOD, PERIOD_NUM, TITLE, DATE, ..., LAST_SCORE_PTS?, LAST_SCORE_TYPE?, SEASON_ASOF?, SEASON_RECORD?}
catalog: {game:[[key,label]], team:[...], player:[...]}   # drives every stat dropdown
leaders: [[key,label]]   important: [[key,label]]   ratio: {...}   pkeys: [...]   last_scorers: {"H": num, "V": num, "A": {side,num}}
```

## Rendering notes
- Canvas = background image size (1920×1080 transparent if none). Text is drawn directly with Pillow (fill + stroke); shadows = alpha mask → Gaussian blur → composite on a **cropped region only** (cheap).
- Photos/logos: `build_tile` (fit cover/contain, focus %, shape rect/rounded/circle at 4× supersample, border ring, opacity), cached in `_tiles` keyed by (path, mtime, size, style…).
- Text bounding boxes come from `ImageDraw.textbbox` with anchor `lm|mm|rm`; empty text still measures `"0000"` so you can grab the box in the editor.

## NDI
- `NDIOut._load()` tries `NDI_LIB`, `NDI_RUNTIME_DIR_*`, `/usr/local/lib/libndi.dylib`, app bundles in `/Applications`, etc.; errors name the exact file that failed to load.
- Frames are **RGBA**, progressive, `clock_video=False`; a daemon thread re-sends each source's current frame at `FPS=5`; skipped when `NDIlib_send_get_no_connections == 0`.
- `_VideoFrame` struct = SDK `NDIlib_video_frame_v2_t` (72 bytes, asserted in tests). Alpha is sent straight (not premultiplied) — **unverified in ProVideoPlayer**.

## HTTP API (localhost only)
`GET /` page · `GET /api/state` (project + status + fonts) · `GET /api/status`
`POST /api/project` (whole project JSON) · `/api/preview` (graphic JSON → PNG) · `/api/upload?kind=bg|font|headshot|logo&name=` (raw body) · `/api/upload?kind=season&side=U|O&name=x.pdf` · `/api/season_clear?side=` · `/api/refresh` · `/api/open?what=output|headshots|logos`

## Frontend (inside `PAGE`)
Vanilla HTML/CSS/JS, no frameworks or external assets. Dark theme; all colours, spacing, radii and font sizes are CSS variables on `:root` (`--surface`, `--tx-2`, `--ctl`, `--s1..s5`, …). One control style (30 px high, `:focus-visible` ring); labels are sentence case and tied to inputs with `for=`; section headings use `.sec-h`.

**Layout (three zones, `main` grid):** `#left` (graphics list `#glist` + "This graphic" block `#gpanel`) · `#center` (canvas, neutral surround) · `#right` inspector. `⚙` opens the **settings drawer** `#settings`: it *replaces* the inspector column (`body.set-open`) so it never covers the canvas, which re-fits. Panels scroll independently; under 820 px height the left panel scrolls as one. Column widths shrink by breakpoint (1150 / 1300 / 1440 / 1600 / 1800 px).

**Header = live controls only:** `#health` chip (dot + state + age, second line = summary · last point, or the plain-language error; full text in its tooltip), `#ndiBadge`, Opponent logo `#h_opp`, Update now, Pause/Resume, save chip `#saved`, Open output folder, Settings, Shortcuts.
- Health state (`renderStatus`): App not responding (poll failed) → Feed error / Problem (`status.error`; `plainErr()` rewrites common urllib errors) → Waiting for feed / Using saved data (no fetch yet) → Paused → Stale (last fetch older than max(30 s, 3×interval)) → Live. Age comes from `status.last` (server `HH:MM:SS`, same machine).
- Save chip: `Saving…` / `✓ Saved HH:MM:SS` / red `SAVE FAILED – retry` (click = `flush()`), plus one error toast per failure streak (cleared on the next good save).

**Undo/redo:** `hist[]`/`hi` = JSON snapshots of `S.project` minus `running`/`collapsed`; `save()` → `histMark()` (commit after 350 ms idle); `restore()` swaps the project in, jumps `gi` to the first changed graphic, re-selects surviving ids and saves. Max 100.

**State:** `S` (state json), `gi` (graphic index), `sel`/`ms` (selection), `boxes`, `notes`. Inspector section open/closed state is remembered in `localStorage` (`sg.sec`) only — never in `project.json`.

**Inspector (`fillInsp`)** — header (item kind + Duplicate/Delete) and `<details class="sec">` sections, shown by item type: text → Content, Text style, Shadow, Position & size; picture → Picture, Shadow, Position & size (W/H live here). `#plBox` (player) and `#note` (preview note) are *moved* into the right slot (`plSlotText/plSlotPh`, `noteSlotText/noteSlotCalc/noteSlotPh`); for Math items the note ("Result right now" / error) sits directly under the formula. `showNote()` colours notes ok/warn. Multi-select shows `#multi` (align, center, duplicate, delete).

**Dialogs:** no `alert/confirm/prompt`. `toast(msg, kind, ms, tag)` (non-blocking, `aria-live`) for results; `ask({anchor,title,msg,input,ok,danger,body,validate,info})` → Promise, a small popover anchored to the button (Esc / click outside = cancel, Enter = OK, destructive ones focus Cancel). Used for folder new/rename/delete, delete graphic, "card for every player", and the Shortcuts list.

**Preview loop:** `changed()` = `save()` (debounced 250 ms POST) + `preview()` (debounced 90 ms). `fit()` sizes `#pv` to the largest size that fits `#center` (ResizeObserver); `scale()` = displayed/natural width, so overlays work at any zoom.

**Canvas overlay:** `#handles` (one div per item, two-tone dashed so it shows on light and dark art) + `#selui` (group box drawn `PAD`=5 screen px *outside* the items, 8 grips with a 27 px hit area — edge grips hidden on boxes < 46 px — magenta snap guides with a dark halo, `.rd` readout) + `#marq` (marquee).
- Moving: `startDrag` (shift/ctrl/cmd-click toggles; drags whole selection; `snapMove` snaps edges/centers to canvas + other items within 8 screen px; Alt disables). Readout shows X/Y.
- Resizing: `startResize` — measured from where the grip was grabbed (no jump from the outside-the-box grips); corners keep aspect (Shift = free), edges single axis; text scales `size` (+`stroke`), photos scale `w/h`; positions scale about the opposite edge/corner. Readout shows W×H (photo), Size (text) or group W×H. Live preview throttled to ~130 ms; the inspector is never rebuilt during a drag (`syncFields` only).
