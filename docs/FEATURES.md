# Features & spec grammar

## Stat strings (`item.stat`)
`<source>:<key>`

| Source | Meaning | Keys come from |
|---|---|---|
| `G:` | Game | `catalog.game` — CLOCK, PERIOD, PERIOD_NUM, TITLE, DATE, TIME, LOCATION, ATTEND, STATUS, SERVING_TEAM, LAST_SCORE_PTS, LAST_SCORE_TYPE, **SEASON_ASOF, SEASON_RECORD** (only when our season PDF is loaded) |
| `U:` / `O:` | Our team / Opponent (resolved per game via `our_team` keywords) | `catalog.team` — NAME, SCORE, POINTS (VB), SERVING, RECORD, + every discovered team stat |
| `H:` / `V:` | Home / Visitor | same |
| `PL:` | The chosen player (item `player`, else graphic `player`) | NAME, FIRST, LAST, INITIAL_LAST, NUMBER, every player stat, **`TOP1..TOP8`**, `TOPn_VAL`, `TOPn_NAME` |
| `PS:` | Season stat of the chosen player from an uploaded PDF | column keys of the PDF (e.g. `attack.k`, `attack.pct`, `serve.sa`, `pts`) |
| `CALC` | Math formula in `item.formula` | see below |
| `CUSTOM` | Literal text in `item.text` | — |

Missing values render as empty text (or a placeholder in the editor). `prefix`/`suffix`/`case` (`upper|lower|title`) wrap any of them.

## Player specs (`item.player` or `graphic.player`)
- `U:13` / `O:7` — jersey number on our team / the opponent (also `H:`/`V:`).
- `U:@tp`, `O:@attack.k` — the team's **leader** in that stat (highest > 0).
- `A:@last` — last player to score (either team); `U:@last`, `O:@last` — last scorer for that team. Blank until someone has scored.
- Empty = inherit the graphic's player. "Make a card for every player…" duplicates a graphic per roster player with `U:<num>`.

## Quick player switch (type a number)
"This graphic" → **Player** box with an **Us / Opp** toggle (remembered per browser): type a jersey number and press **Enter** → the open graphic's `player` becomes `U:23` / `O:23`. `o23` / `u23` (also `h`/`v`) override the toggle. Typing a digit anywhere in the editor (not in a text field) jumps into the box, so it's just *number + Enter*. While typing it shows who that is ("Enter → #23 Merrigan, Hailey (the opponent)"); numbers not on the roster are refused (red) and nothing changes. Enter saves immediately (`flush()`), and `set_project` wakes the engine (`Engine.wake`) so the PNG/NDI frame is redrawn right away instead of on the next 0.5 s tick. Made for free throws: the play-by-play only shows the shooter after the shot.

## Top / important stats (`PL:TOPn`)
`top_stats()` ranks a player's *important* stats (`IMPORTANT` list per sport, zeros skipped). Volleyball also ranks **hitting %** (`RATIOS`): never shown below .250 or under 5 attempts; ≥ .600 ranks #1; in between it's placed relative to the player's best count. Labels pluralize/singularize ("1 Ace", "3 Aces").

## Math formulas (`CALC`)
Grammar: numbers, stat refs (`U:tp`, `O:attack.k`, `G:…`, `PL:…`, `PS:…`), `+ - * / ( )`, unary `-`, `min() max() abs() round(x[,n])`. No `eval`. Refs are validated against the feed (typos → `-` and a note in the editor). Case-insensitive key fallback. Empty/zero values count as 0; text values are an error.
Item fields: `formula`, `decimals` (`""`=auto, `0..3`), `calc_fmt` (`""` | `percent` = ×100 + `%`), `lead0` (drop leading 0 → `.333`).
Results: divide-by-zero → `-`; any other error → `-`; "no player yet" → blank. The editor shows "Result right now: …" or the error under the box.
Examples: `U:attack.k / U:attack.ta` · `(PL:attack.k - PL:attack.e) / PL:attack.ta` · `U:tp / (U:fga + 0.44*U:fta - U:oreb + U:to)` (points per possession; only if the feed has those keys) · `PL:attack.k + PS:attack.k` (match + season).

## Items
Common: `id, kind ("text"|"photo"), x, y`, shadow: `shadow, sh_color, sh_opacity, sh_x, sh_y, sh_blur, sh_spread`.
- **Text**: `stat, text, prefix, suffix, case, player, font, size (default 300), color, align, stroke, stroke_color, formula, decimals, calc_fmt, lead0`, auto-hide `hide_when` (`""` | `empty` | `zero`), `hide_graphic` (bool). Both absent unless the user sets them.
- **Photo** (`kind:"photo"`): `photo_src` = `player` (headshot) | `opp_logo` | `our_logo`; `player, w, h, fit (cover|contain), focus (0–100 vertical), zoom (100–400 %, absent = 100), focus_x (0–100 horizontal, absent = 50), shape (rect|rounded|circle), radius, border, border_color, opacity`. "+ Logo" creates `opp_logo`, contain, rect.

## Graphics, folders, output
`graphic = {name, background (file in assets/), folder, player, ndi, items[]}` + optional pop-up fields `popup` (bool), `popup_on` (`U`|`O`|`A`), `popup_secs` (1–120, default 5). Folders are organizational **and** become output subfolders. Output file = `<output_dir>/<folder>/<slug(name)>.png` (duplicates get `_<index>`). Drag graphics onto folders; duplicate / delete / new.

## Auto-hide (`hide_when`, text items)
Inspector → Content → **Hide on air**: *Never* / *When it has no value* / *When it has no value or is 0*. "No value" = empty, or a dash (`-`, `–`, `—`, e.g. a formula dividing by zero); "0" = any number equal to 0 (`0`, `0.0`, `.000`, `0%`). The value is checked **without** prefix/suffix. Hidden items aren't drawn on air (PNG/NDI); in the editor they're drawn faded with a placeholder, outlined amber-dotted, with the note "Hidden on air right now (no value)". **Hide the whole graphic too** (`hide_graphic`) makes the whole output transparent while that item has no value (canvas bar says so). Never hides when there's no feed data at all. Pictures already draw nothing on air when the player/headshot/logo is missing.

## Scoring pop-up (`graphic.popup`)
"This graphic" → **Pop-up: only on air after a point**, *Show it when* our team / the opponent / either team scores, *Seconds on air*. On air (PNG + NDI) for N s after each **new credited point**, fully transparent otherwise. **Test now** (`POST /api/popup_test?i=<graphic index>`) puts it on air immediately. List rows show a `POP` tag (amber while on air); `status.popups` = indices on air now.
- A point = the score event key going **up**: basketball = combined score at the last credited basket; women's VB = play number of the last credited kill/ace/block; men's VB = tracker's credited-point counter. So the first look after launch / a feed-URL change is only a baseline, scorekeeper corrections don't pop, opponent-error points (no scorer) don't pop, and a new set doesn't pop.
- `Engine.note_score` stamps `pop_t["A"]` and `pop_t[side]`; `render_all` decides visibility per pop-up graphic (adds it to that graphic's change signature) and sets `pop_wake`, so the loop re-renders the moment a pop-up should end. Lag = your refresh interval (use 5 s).
- Build the content with `Player → Last player to score` (`U:@last` etc.) and `Game → Last point: how` (`G:LAST_SCORE_TYPE`), e.g. "+1 KILL #8 MANUEL".

## Headshots
`<headshots>/<TEAMID>/13.png` (any team); our own team also `<headshots>/13.png`; optional `default.png`. Number matching tolerates leading zeros. Missing photo → placeholder in the editor, nothing drawn on export.

## Cropping headshots
Two ways (user asked for both, 2026-12-04):
- **Framing per picture item** (Inspector → Picture): **Zoom %** + **Left/right focus %** next to **Up/down focus %**. Frames every player's photo in that graphic the same way; files untouched. Blank field = default (field removed from the item, so old projects are unchanged).
- **Crop editor** (Settings → Headshots → **Crop photos…**, or "Crop this photo…" under a headshot item's framing hint): full-screen overlay; pick the team folder, click a thumbnail, drag the box / corners (shape: Free, 1:1, 3:4, 4:5, 4:3), **Save crop**, **Use the original**, or **Same crop for the whole team…** (same box, as fractions, on every photo in the folder — good for teams whose photos are all framed alike). The first crop copies the untouched photo to `<folder>/_original/` and every re-crop starts from it; boxes are remembered in `_original/crops.json`. Outputs re-render (photo mtime is part of the change signature). API: `GET /api/headshots`, `GET /api/headshot_img?f=&size=&orig=1`, `POST /api/headshot_crop {files, box:[x,y,w,h] | reset:true}` (paths are checked to stay inside the headshot folder).

## Photoshop background removal (Mac)
Settings → From a team website → **Then remove the backgrounds in Photoshop** (remembered per browser) runs it automatically on the photos just downloaded; the crop editor has **Remove backgrounds (Photoshop)** (every photo in the folder that still has a background) and **Put backgrounds back**.
- One batch: the JSX (`PS_JSX`) is passed to `osascript` as an argument and sent with `tell application id "com.adobe.Photoshop" … do javascript` — the same method the user's old scripts proved on his Mac. Per photo: open → RGB → unlock background → **Remove Background** (`removeBackground`; checked via `hasUserMask`) → fallback **Select Subject** (`autoCutout`) + mask from selection → Save As PNG → close without saving. `DialogModes.NO` everywhere. Progress lines go to `_bgwork/progress.txt`; status shows "Photoshop: removing backgrounds 5 of 14…".
- Each result is checked (`_cutout_ok`: some transparency, not almost all) before use; good ones become `<num>.png` (PNG wins over JPG in `find_photo`), everything else for that number moves to `<folder>/_with_background/` (a crop's untouched original as `<num>.uncropped.<ext>`). Bad/failed photos keep their original and are listed.
- **Never while NDI is live**: Photoshop work made the NDI video stutter before (DECISIONS.md). Automatic runs are skipped when any NDI sender is live; the button asks first (`force=1`).
- Errors in plain words: macOS Automation permission (-1743 → System Settings > Privacy & Security > Automation), Photoshop not installed, timeouts. API: `POST /api/bg_remove?folder=&force=`, `POST /api/bg_restore?folder=`, `web_headshots … &bg=1`; `status.job`. Tests use `tests/fake_osascript.py` via `STATGFX_OSASCRIPT`.

## Opponent photo folder
Settings → Headshots → **Opponent photos come from**: *Auto* (folder named after the opponent's team ID, as before) or any folder inside the headshot folder (`project.opp_headshots`, absent = Auto). Applies to whoever the opponent is; our team's photos are unaffected. "From a team website" saves into the chosen folder.

## Logos
`<logos>/` folder (default `~/StatGraphics/logos`). Header dropdown **Opponent logo** (+ settings dropdown **Our team logo**) = `project.opp_logo` / `our_logo`: `"auto"` | `"none"` | filename. **Auto** matches by team id or name (exact → name contains → id contains, e.g. `BDN.png`, `brandon.png`, `BDN_logo.png`). Changing it re-renders every graphic that has an `opp_logo` photo.

## Season stats (PDF)
Settings → "Season stats (PDF)": pick Our team/Opponent, upload a SIDEARM "Overall Statistics" PDF. Parsed with `pdfplumber` by word positions (see FEED-FORMATS.md). Stored in `~/StatGraphics/season.json` (+ original in `season/U.pdf|O.pdf`). Match by jersey number; duplicate numbers resolved by name. `Remove` clears a slot. Keys mirror live-feed keys where the PDF has group headings (`attack.k`, `serve.sa`). Also: Settings → From a team website → **Upload their season stats PDF instead…** (uses the Team chosen there).
- `season_tidy` (PDF): a column labelled just **AVG** is named after the column before it — basketball `min_avg` (MIN AVG), `reb_avg` (after TOT), `pts_avg`; **made-attempts** columns (`FG-FGA` = "37-101", `GP-GS`) also get `fgm`/`fga`, `3fgm`/`3fga`, `ftm`/`fta`, `gp`/`gs`. The old keys (`avg`, `avg_2`, `fg_fga` …) stay in every row so existing items keep working, but only the new ones show in the menu. Pages saying **"Conference Games Only"** are skipped (overall stats only). Checks add FG%/3FG%/FT% = made/attempts, OFF+DEF = TOT, PTS = 2×FG + 3FG + FT.
- Web pages: tables with "conference" in the caption are ignored; per-game tables ("Individual Player Averages") get an `avg.` prefix (`avg.pts`) so they don't overwrite totals (`scoring.pts`). Note web and PDF basketball keys differ (`fg.fgm` vs `fgm`), so pick one source per graphic.

## From a team website (headshots + season stats)
Settings → **From a team website**: pick *Opponent* / *Our team*, paste any page of that team's SIDEARM site (`https://<site>/sports/<sport>/roster` or `/stats[/<season>]`); the app works out the roster and stats URLs (`sport_urls`). If the team is in `TEAM_SITES` (Canada West schools, checked 2026-11) and the feed URL contains the sport (`mvball`, `wvball`, `mbball`, …), the link is **suggested** automatically from the feed's team name; the headshot folder is pre-filled with the feed's team ID.
- **Get headshots** (`POST /api/web_headshots?side=&team=&replace=&url=`): reads the roster cards (`li.sidearm-roster-player`: jersey number, name, photo; fallback = schema.org people + a numbered roster table), downloads each photo (`?width=1000` first, then the original), saves **`<headshots>/<TEAMID>/<jersey>.jpg`** (max 1400 px, JPEG 92) — exactly where `find_photo` looks. Existing photos are **kept** unless *Replace* is ticked (then moved to `<TEAMID>/_replaced/<num>-<time>.<ext>`). Players with no photo on the site, no number, or a failed download are listed. Preview/outputs refresh.
- **Get season stats** (`POST /api/web_season?side=&url=`): parses the cumulative stats page's "Individual Overall …" tables (`parse_season_html`, header colspans → groups) into the **same structure and keys as the PDF** (`attack.k`, `serve.sa`, `dig.dig`, `block.bs`, `pts`, plus `mp`, `ms`, `recept.*`; `recept.re` is also stored as `serve.re` like the PDF), with `Total`/`Opponents` rows, record from "Team (W-L, …)", `source:"web"`, `asof` = today. It replaces that side's season slot (PDF or web — one per side).
- **Mistake checks** (`season_checks`, run for web *and* PDF): hitting % ≠ (K−E)/TA, K+E > TA, BLK ≠ BS+BA, PTS ≠ K+SA+BS+BA/2, and one jersey used twice — with a similar name it says "probably ONE player with a misspelled name, so their season totals are split" (real examples: Brandon #1 Baraniuk/Baranuik, #12 Chan/Chen; UBCO PDF #9 O'Brien/O-brien). Numbers are **never changed automatically**; warnings show in a toast and under the team in Settings → Season stats. With a duplicate number the graphic picks the row whose name matches the live feed.

## Last scorer
- Basketball: last scoring `<play>`; Women's VB: parse sentences (`VB_KILL`, `VB_BLOCK`) incl. aces/blocks; **Men's VB: counter-diff tracker** (`SCORE_KEYS`). Status bar shows "Last point: #8 Name (Kill)" or "waiting for the first point after start (watching N players)".
- Tracker rules: first look = baseline; credit the player whose `attack.k`/`serve.sa`/`block.bs`/`block.ba` rose, preferring the team whose points rose; largest increase wins; ties → first in roster order (double blocks credit one player); counts going **down** (scorekeeper correction) never blank the card; opponent-error points keep the previous scorer; a new set (`PERIOD_NUM` change) or the team score going backwards resets to blank. Use Refresh ≈ 5 s for volleyball.

## NDI
Per-graphic switch (`g.ndi`): **NDI pill** on each list row + checkbox in the left panel. Source name `"Stat Graphics - <folder / >name"` (`project.ndi_prefix` can override the prefix; no UI). Requires NDI Tools/Runtime on the machine; error text is shown in the panel.

## Editor
Snap to canvas center/edges and other items (pink guides; Alt = off) · shift/ctrl/cmd-click and marquee multi-select · Ctrl/Cmd+A, Esc, arrows (Shift ×10), Delete · group resize grips · align (L/C/R/T/M/B) and center-on-graphic buttons · duplicate/delete · fonts (add .ttf/.otf) · drop background anywhere on the window · **Undo / Redo** (Cmd/Ctrl+Z, Shift+Cmd/Ctrl+Z, Ctrl+Y, buttons under the canvas): up to 100 steps of the whole project; one step per drag, nudge burst or typing pause (350 ms); undo jumps to the graphic that changed. Not undone: Pause/Resume, folder open/closed, uploads (files), season PDFs. Inside a text field the keys stay the field's own text undo. History lives in the browser tab only (gone on reload).

## Durability
`save_project`: temp file → fsync (F_FULLFSYNC on macOS) → keep `.bak` → atomic replace. Load falls back to `.bak`; unreadable files are copied to `.corrupt-<ts>`. SIGTERM/SIGHUP/Ctrl-C save before exit; browser `pagehide` beacons unsaved edits. Last good feed is stored in `last_feed.json` so menus work right after restart.
