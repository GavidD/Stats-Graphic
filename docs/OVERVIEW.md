# Overview

## Goal
Give a one-person live-production crew a way to put **live sports stats on air** without Photoshop, without a vendor graphics system, and without stuttering the video pipeline. Stats come from the venue's SIDEARM LiveStats XML feed (public URLs like `https://sidearmstats.com/ubcokanagan/{wsoc,mbball,wvball,mvball}/1.xml`). Output is either PNG files (picked up by ProVideoPlayer) or NDI sources.

## User & environment
- David Goerzen, Kelowna BC. Live switchboard operator/director (football, festivals, debates, provincial productions). Second-year physics student at UBCO.
- Hardware: MacBook Air, Apple M3, 16 GB. Software: ProVideoPlayer (receives NDI / watches PNG files), NDI Tools installed.
- Sports covered so far: soccer (`wsoc`), basketball (`mbball`), women's volleyball (`wvball`), men's volleyball (`mvball`).

## Why this design (short version; see DECISIONS.md)
1. First attempt: Python + AppleScript driving **Photoshop** to set text layers. Worked, but **made the incoming NDI video stutter** every update → abandoned.
2. Replacement: a standalone **Pillow** renderer. Rendering a few PNGs is cheap (tens of ms), and only graphics whose content changed are re-rendered.
3. A **browser-based editor** served from localhost (no GUI toolkit install; works on macOS out of the box).
4. **NDI** added via ctypes so a graphic can go straight to ProVideoPlayer as a source with alpha.

## What the operator does
1. Start the app, paste a feed URL, set "our team" keywords.
2. Make graphics: drop a background PNG, add text boxes (pick stat from auto-discovered menus), headshots, logos; arrange by dragging (snaps, multi-select, resize grips).
3. Per game: pick the opponent logo from the top dropdown, upload the season stats PDFs if wanted, flip NDI pills on for the graphics that should be on air.
4. Leave it running; PNGs/NDI update every N seconds.

## Non-negotiables (live TV)
- Never crash the loop; on feed errors keep last good values and show the error in the status bar.
- Durable saves (atomic write + F_FULLFSYNC on macOS + `.bak`); closing the Terminal / shutdown saves first.
- Don't rewrite a PNG that hasn't changed; swap files atomically so a player never reads half a file.
- Anything not understood degrades to a blank or `-`, never an exception on air.
