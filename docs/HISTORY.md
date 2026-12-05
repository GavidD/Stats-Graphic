# History of the build (from the originating Claude chat)

Condensed timeline so a new session knows *why* things are the way they are.

1. **Feed discovery** — user asked to read `…/ubcokanagan/wsoc/1.xml` and get live stats into live graphics; on a Mac. Chosen path: poll the XML, drive **Photoshop text layers** every minute (soccer as a stand-in for basketball: field goals, rebounds, turnovers, assists per team; later a real basketball script for `mbball`).
2. **Photoshop-script pains** (AppleScript): wrong app name → use bundle id `com.adobe.Photoshop`; `POSIX file` errors; Error 8800 on Save-for-Web export → pass JSX as `argv`, just `d.save()` the PSD (no export). PSD imported into ProVideoPlayer showed a **white bloom** (PNG was fine). User wanted PNG export in the background instead of an open Photoshop.
3. **Pivot** — the Python/Photoshop approach made **NDI video stutter on each update** → rewrite as a standalone app. Asked about M3 MacBook Air capability/cost; agreed a lean Pillow renderer.
4. **Stat Graphics v1** — browser UI: drag background, place text, choose stats; PNGs exported on an interval. Then: **folders**, **drop shadows**, default size 300, guaranteed **durable saving** (atomic, F_FULLFSYNC, `.bak`, quarantine of corrupt files, signal handlers).
5. **Scale questions** — answered: 50 graphics is fine (re-render only on change).
6. **Player graphics** — asked whether feed has per-player stats (yes) → rewrite with **stat auto-discovery**, **per-player stats + headshots** (named by jersey number, per-team subfolders, `default.png`), shadows on headshots.
7. **Ideas list** offered; user asked about volleyball server stats → defined `IMPORTANT` lists per sport.
8. **Last scorer** — `A:@last` etc. Basketball via play-by-play; women's volleyball feed has sentence plays → parser; fixed swapped "Last, First" names; leader names.
9. **Ranked important stats** (`TOPn`) incl. **hitting %** rule (.25 minimum, .60 = #1).
10. **Men's volleyball last scorer empty** — the `mvball` feed's `<plays>` is empty → built the counter-diff tracker; later made it survive scorekeeper corrections and added the live "Last point:" status text. The user supplied the real men's feed (saved as fixture).
11. **NDI toggle** — per-graphic switch, ctypes NDI sender; broadened library search after "NDI Tools installed but app says not installed"; error messages now name the exact file.
12. **Editor upgrades** — snapping, multi-select, group resize, align/center, **Math (formula)** items.
13. **Logos** — logo folder + global Opponent-logo dropdown (Auto by team id/name); our-team logo.
14. **Season stats PDF upload** — `PS:` source, `G:SEASON_*`, formulas support `PS:`.
15. **"Season stats by player"** requested; clarifying question unanswered ("Turn this into a project") → this repo/handoff.

16. **UI redesign** (2026-11-27) — audit (`UI-AUDIT.md`) → design system, health header, settings drawer, sectioned inspector, toasts/popovers, canvas fit + better selection; Playwright suite `tests/ui`. Mac launcher (`mac/`: install, Start, Update, Undo last update).
17. **Undo/redo, auto-hide when empty, scoring pop-up** (2026-11-27) — see FEATURES.md.
18. **From a team website** (2026-11-27) — user: "scrape headshots for the opposing team… and the season statistics as the PDF sometimes has mistakes" (examples: a UFV headshot URL, https://gocascades.ca/sports/mens-volleyball/stats/2026). Built roster-photo download into `headshots/<TEAMID>/` and stats-page parsing into the season slot, plus mistake checks; saved real pages as fixtures.
19. **Cropping headshots** (2026-12-04) — user chose "both": item zoom + left/right focus, and a crop editor for the photo files (originals kept).
20. **Photoshop background removal + opponent photo folder** (2026-12-04) — "run scraped headshots through Photoshop background removal automatically" (Pillow-quality cut-outs look bad); "set the headshots folder for the opponent". Untested against real Photoshop (Linux sandbox); plumbing tested with a fake osascript.
21. **Basketball season stats** (2026-12-04) — "multiple stat columns labeled AVG are messing it up"; user uploaded TRU women's basketball `cume` PDF (now `tests/fixtures/2026_Season_Stats_tru_wbb.pdf`). Fixed AVG naming, made-attempts split, conference page, web per-game overwrite; added "Upload their season stats PDF instead".
22. **Quick player switch** (2026-12-05) — "fast way to switch the player for whoever is shooting a free throw… the play-by-play doesn't update till after the free throw… let me type into the box". Built type-a-number + Enter; engine wakes on save.

## Errors worth remembering
- Photoshop: `Can't get POSIX file`, `Error 8800`, `YOURNAME` path left in script, `:private:var:folders` temp path issue — all in `legacy/`, irrelevant now.
- Corrupt-project recovery initially lost data (overwrote the bad file) → now quarantines and loads `.bak`.
- Hitting % never appeared in the ranked "top stats" (ratios were excluded from `IMPORTANT`); fixed by the separate `RATIOS` rule (minimum .250, .600 = #1, ranked relative to the player's best count).
- Test fixture mistakes: duplicate `size` kwarg; unchanged values made the tracker look broken; long team-name boxes broke resize tests.
