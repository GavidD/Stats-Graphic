# Roadmap / open items

## 0. Resume here: "season stats by player" (ambiguous — ask first)
The user's last feature request (2026-11-14) was *"now add the ability to do season stats by player."* The preceding feature already lets any player's season stats be shown (`PS:<key>` with a player spec) and used in formulas. When asked which he meant (leaders / top stats / table / something else) he did not choose — he replied "Turn this into a project" (i.e. move to Claude Code; this repo). **Ask which of these, then build:**

**(a) Season leaders as a player spec** — "the player leading our team in season kills".
- Add spec form `U:@season:attack.k` (and `O:`). In `get_player`, when `what.startswith("@season:")`: iterate `SEASON[side]["players"]`, pick the max numeric value, then return the **live-feed player with that jersey** (so headshots/names work; if that player isn't on the live roster return None).
- UI: in `buildPlayerSel` add an optgroup "Season leaders" built from `S.status.season.columns` (suggest only count stats: kills, aces, digs, blocks, assists, points).

**(b) Ranked "top season stats" for a player** — `PS:TOP1`, `PS:TOP1_VAL`, `PS:TOP1_NAME`… mirroring live `PL:TOPn`.
- Need a mapping from the sport's `IMPORTANT` keys to PDF keys (VB: `attack.k`→`attack.k`, `serve.sa`→`serve.sa`, `defense.dig`→`dig.dig`, `block.tb`→`block.blk`, `set.a`→`set.a`; basketball/soccer PDFs unverified). Add `SEASON_IMPORTANT[sport]` and `season_top_stats(row)`; reuse the hitting-% `RATIOS` rule with `attack.pct`/`attack.ta` (season attempts are large, so the "min_att 5" and ranking-by-ratio-to-best-count logic needs a sanity check: a season count is much bigger than a match count).
- Extend `value_for` (`PS:` branch) + catalog (`season_columns()` should append TOP entries) + `sample_for`.

**(c) Per-player season table graphic** — one graphic listing many of a player's season stats.
- There is no multi-row/table item. Either add a `kind:"table"` item (rows of `label: value` from a list of PS keys, column layout, font settings) or document building it from several text items. "Make a card for every player…" (`#gAll` handler in the JS) already clones a graphic per roster player with `U:<num>`; make sure it works for `PS:` items (it should, specs are per-graphic).

**(d) Related, likely wanted soon**
- Team season totals from the PDF's `Total`/`Opponents` rows (already in `season["summary"]`) as a new source (e.g. `TS:attack.k`).
- Parse the PDF's game log and "Team Statistics" block (see FEED-FORMATS.md) for "last 5 results" style graphics.
- Verify the parser on **basketball / soccer / women's volleyball** season PDFs and on an **opponent** PDF (user will supply).

## 1. Verify with real hardware / live games
See the checklist at the end of `TESTING.md` (NDI alpha, men's VB tracker live, logos, PDF on the Mac, soak test).

## 2. Ideas offered but NOT requested (don't build unless asked)
1. ~~Auto-hide when empty~~ — done 2026-11-27 (`hide_when`, `hide_graphic`).
2. Manual override for "last scorer" (operator picks the player when the feed lags or mis-credits).
3. Remote control: simple HTTP endpoints / Stream Deck hotkeys to toggle a graphic's NDI/visibility and pick the opponent logo.
4. ~~Scoring pop-up~~ — done 2026-11-27 (`graphic.popup`). Possible follow-ups: fade in/out, a queue when points come faster than the pop-up time.
5. Auto-fit text (shrink to fit a max width) and true text boxes with wrap.
6. Box-score table graphic (all players).
7. Streaks/milestones ("3 aces in a row", "10th kill of the match").
8. Feed history log + replay mode to rehearse without a live game.
9. ~~Undo/redo in the editor~~ — done 2026-11-27; still open: project export/import zip backup.
10. Use `<breakdowns>` (kills/aces/blocks/errors per team) to classify every point incl. opponent errors; better tracker.
11. UI for `ndi_prefix`, NDI fps, premultiplied-alpha toggle; run-at-login / packaged `.app`.

## 2b. Web import follow-ups (not requested yet)
- Offer to **merge** rows the checker flags as one misspelled player (sum counts, recompute %, per-set) — needs the user's OK; today it only warns.
- `TEAM_SITES` is missing Trinity Western, Alberta, Lethbridge (domains not confirmed) — paste their link for now.
- Conference-only season tables (the page has them; we read Overall only).

- Basketball web (`fg.fgm`, `scoring.pts`) and PDF (`fgm`, `pts`) season keys differ; unify if he switches sources often.

## 3. Known limitations
- Last-scorer tracker (men's VB) only sees what changes between refreshes: at long intervals several points blur together (largest increase / team-with-rising-points wins); blank until the first point after launch; opponent-error points keep the previous scorer; double blocks credit one player.
- NDI untested against the real runtime; alpha is straight RGBA; frames re-sent at 5 fps.
- Season PDF: text PDFs only; single table layout tested; duplicate jersey rows resolved by name else first.
- Text items have no width/wrap; long values can run past the canvas.
- Undo history is per browser tab (lost on reload).
- Web import only knows the SIDEARM layouts seen in Canada West (classic roster cards); a new layout falls back to schema.org data and may miss jersey numbers.
- Only one feed URL at a time; `our_team` keywords are global.
