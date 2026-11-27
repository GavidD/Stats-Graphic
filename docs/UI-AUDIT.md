# UI audit — Stat Graphics editor (Phase 1, before any changes)

Setup: app run headless (`STATGFX_HOME` temp dir, `file://` feed = `tests/fixtures/mvb_ubco_vs_brandon_2026-10-23.xml`, paused), project with a background, 8 text items (incl. one Math formula and one Season-PDF stat), a headshot, an opponent logo, two folders, three graphics (one with NDI on), and the UBCO season PDF uploaded. Screenshots: `docs/screenshots/before/<W>x<H>_<state>.png` at 1280×720, 1440×900, 1920×1080.
States: `none`, `text`, `photo`, `multi`, `formula`, `season`, `settings` (left panel scrolled), `dragging` (snap guide), plus `1440x900_feederror`, `1440x900_savefail`, `1440x900_ndi_error`, `1280x720_empty`, `1280x720_focus`.
No console errors in any state.

Ranked by how much each would hurt an operator **during a live show** (1 = worst).

## Problems

1. **"SAVE FAILED" is grey, not red.** `#saved` gets `class="mut err"`, but `.mut` is declared after `.err` with equal specificity, so the failure text renders in the same muted grey 11 px as "Saved". It is also wedged between the logo dropdown and Resume. A failed save is close to invisible. → `1440x900_savefail.png`
2. **Feed errors are invisible.** The error text is appended to the *end* of the one-line status, which is always truncated (`white-space:nowrap; text-overflow:ellipsis`). The only cue is the 9 px dot turning red. The operator can't tell the feed died or since when. Confirmed with a bad `feed_url`: the message is cut off at every width tested. → `1440x900_feederror.png`
3. **The status line truncates its most useful parts.** At 1280 and 1440 the line ends mid team name. "Last point: …" (the last-scorer result), "fetched HH:MM:SS" and "N files written" are never visible. There's no tooltip. → `1280x720_none.png`, `1440x900_none.png`
4. **There's no plain "how fresh is the data" signal.** A paused app and a never-fetched app show the same grey dot. A healthy running app is green regardless of age, and "stale (saved data)" is buried in the truncated line. You can't tell at a glance whether the data is live, paused, stale or broken. → `1280x720_none.png`
5. **NDI failure only shows if you open that graphic.** With no NDI library installed, "Score bug" keeps a bright green **NDI** pill in the list as if it's sending. The error text appears only in the left panel when that graphic is selected. On the active (blue) row the pill is blue-on-blue and unreadable. → `1440x900_ndi_error.png`, `1280x720_none.png` (active row pill)
6. **Blocking `alert()` / `confirm()` / `prompt()` (14 call sites).** They freeze the page and polling while open: upload results, folder name/rename, delete folder/graphic, "make a card for every player" (prompt for U/O plus confirm), and duplicate-name errors. On macOS these are modal sheets that steal focus mid-show.
7. **At the most common laptop size the Math result is off-screen.** For a formula item, "Result right now: …" (`#note`) is rendered *after* the Font/Size/Color/Outline groups. At 1280×720 it's below the fold, and at 1440×900 it's the last visible line. The formula box isn't visually tied to its result or error. → `1280x720_formula.png`, `1440x900_formula.png`
8. **The left panel mixes two jobs and scrolls about 2.5 screens.** The graphics list and per-graphic fields share one column with rarely-touched settings: feed URL, refresh, output/headshot/logo folders, keywords, Our-team logo, season PDFs, and three paragraphs of help. "Player for this graphic" (the one control used *during* a show) is near the fold at 1280×720. → `1280x720_settings.png`, `1920x1080_multi.png`
9. **The canvas is small on the laptop.** `#pv` is capped at `100vw − 640px` and isn't fitted to the available height. At 1280×720 the preview is 640 px wide (one-third scale) with large empty bands above and below. The inspector column (300 px) is mostly empty when nothing is selected. → `1280x720_none.png`
10. **Selection, grips and snap guides are hard to see.** Unselected boxes are 1 px dashed blue, invisible on the blue bar. Grips are 11 px and sit *on top of* small text, so they cover the glyphs and are tiny targets. Snap guides are 1 px, barely visible on the checkerboard. There's no X/Y or W/H readout while dragging. → `1440x900_dragging.png`, `1280x720_season.png`, `1280x720_text.png`
11. **"Delete" means two different things, with no hierarchy.** "Delete" in the left panel deletes the whole graphic. "Delete" in the inspector deletes an item. Both are same-weight grey buttons, and the graphic one sits next to Duplicate right under the list. Folder ✎ / ✕ icons are always visible on every folder row. → `1280x720_text.png`
12. **The inspector is one long undifferentiated form.** Content, player, font, picture, shadow and position all use the same uppercase micro-labels with no section headings. X/Y and Center are always at the very bottom, below the fold at 1280×720. "+ Headshot" wraps to two lines at 1280 and 1440. → `1280x720_text.png`, `1440x900_photo.png`
13. **Inconsistent controls.** Control heights are 30, 32 and 46 px (wrapped buttons). Checkbox labels are sometimes uppercase ("SEND THIS GRAPHIC OVER NDI") and sometimes sentence case ("Drop shadow"). Colour inputs are full-width white/black bars. "Add a font file…" is a link where everything else is a button. Primary blue is used for six buttons at once (+Text/+Headshot/+Logo/Update now), so nothing stands out.
14. **Keyboard / accessibility gaps.** Graphics rows, folder headers, ✎/✕ and NDI pills are `div`/`span`, so you can't reach them with Tab. Buttons use the browser default focus ring (white outline, `1280x720_focus.png`) and inputs get none. Most `<label>`s aren't tied to their inputs. There's no shortcut list anywhere: the inspector empty state is a paragraph of tips instead.
15. **Empty and missing states are low-contrast.** "Drag a background image here" is `#555` on the checkerboard. Missing headshot/logo notes (`#note`, yellow 11 px) are below the fold. Season stat keys show as "Attack K", and there's no hint when a player has no season row. → `1280x720_empty.png`, `1280x720_season.png`

Checked and **not** a problem: no horizontal scroll at 1280×720; the preview debounce (90 ms) and drag path don't re-render the inspector (`syncFields` only); the `pagehide` beacon is present.

## Proposed direction (Phase 2)

- **Layout.** Header holds live controls only:
  - a status chip: green **Live · updated 4 s ago**, amber **Paused** / **Stale 2 min**, red **Feed error** with the plain message on a second line
  - the last-point line
  - Opponent logo, Update now, Pause/Resume, a save chip (red and persistent on failure), Open output, and Settings ⚙
- **Settings drawer.** A slide-over panel (not a modal) for feed URL, refresh, keywords, folders, Our-team logo, headshots/logos upload and season PDFs. Same element ids, so the JS barely moves.
- **Left panel.** Graphics + folders (keyboard-focusable rows, NDI pill with a red "error" state when NDI is unavailable), then a compact "This graphic" block: name, player, folder, background, NDI. Delete moves into a "⋯" or a confirm popover.
- **Inspector.** Collapsible sections (Content · Text style · Picture · Shadow · Position & size), with only the relevant ones shown. For Math items the formula box and live result/error sit together at the top. Multi-select keeps its own compact panel. Add buttons become one row of quiet buttons.
- **Canvas.** Fit to the available width *and* height. Selection uses a two-tone (dark + light) outline so it shows on any background. Grips get bigger hit areas and sit *outside* the box. Snap guides are 1 px magenta with a dark halo. A small X/Y or W/H readout appears while dragging.
- **Dialogs.** Non-blocking toasts for results. Small inline popovers for name/confirm, with the same wording. Deletes still need an explicit click to confirm.
- **Design system.** CSS variables, one control height (32 px), focus-visible rings, and a "Shortcuts" popover.

One alternative worth considering: rather than a drawer, put settings on a **second tab of the left panel** ("Graphics | Settings"). It's simpler, has nothing that can overlap the canvas, and is still one click away. I lean towards the drawer, because it frees the left column entirely during a show.
