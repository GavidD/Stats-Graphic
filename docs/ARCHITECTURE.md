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
| ENGINE | `Engine`: `fetch`, `track_scores`, `render_all`, `loop`, `set_project`, `set_season`, `status`, `logo_status`, `season_status`, `lastscore_text` |
| WEB SERVER | `Handler` (GET `/`, `/api/state`, `/api/status`; POST project/preview/upload/refresh/open/season_clear) |
| USER INTERFACE | `PAGE` (HTML + CSS + JS in one raw string) |
| `main()` | creates dirs, starts server + engine thread, signal handlers (save on SIGTERM/SIGHUP), saves on exit |

## Data flow
```
feed_url ──fetch()──► build_feed() ──► feed dict ──► track_scores() (men's VB / no PBP)
                                         │
                      add SEASON_* game keys if a season PDF is loaded
                                         ▼
 render_all(): for each graphic g:
     parts = [item_text(...) or resolved photo/logo path+mtime for each item]
     sig = md5(g, parts, output_dir, headshot_dir)
     unchanged → skip    changed → render() → save_png() (atomic)  → NDIOut.set_frame() if g.ndi
     NDIOut.sync(active) removes senders for graphics switched off
```
- The browser editor uses `POST /api/preview` (renders one graphic in preview mode, returns PNG + `X-Boxes` (item bounding boxes in canvas px) + `X-Notes`).
- `GET /api/status` is polled every 2 s by the UI (`S.status`): running, last fetch time, error, catalog, roster, leaders, live values, logos, season info, ndi state, last-scorer text.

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
- State: `S` (state json), `gi` (graphic index), `sel`/`ms` (selection), `boxes`, `notes`.
- Preview loop: `changed()` = `save()` (debounced 250 ms POST) + `preview()` (debounced 90 ms).
- Canvas overlay: `#handles` (one div per item) + `#selui` (group box, 8 resize grips, snap guides) + `#marq` (marquee).
- Moving: `startDrag` (shift/ctrl/cmd-click toggles; drags whole selection; `snapMove` snaps edges/centers to canvas + other items within 8 screen px; Alt disables).
- Resizing: `startResize` — corners keep aspect (Shift = free), edges single axis; text scales `size` (+`stroke`), photos scale `w/h`; positions scale about the opposite edge/corner. Live preview throttled to ~130 ms.
