# Changelog

## v0.3.5 (2026-12-20)
- Junk now has two parts: **Suggested junk** and **Not junk (N)**. Tapping "Not junk" on a clip moves it to Not junk, newest first, 10 at a time.
- Not junk clips open in the same player as Highlights and play the whole clip, with all the controls (speed, sound, chart, drag handles, I/O and Shift/Option trimming).
- Keep saves the range shown (the whole clip unless you trimmed it) as a kept pick for the rough cut. "+ Keep another part" adds more pieces. Reject sends the clip back to junk; if you had kept parts of it, it asks before dropping them. Reject again to rescue it once more.
- Each row shows where it stands: To review, Kept N parts, or Back in junk.
- When a trip is scored again, picks the program finds in a rescued clip start with "rescued ·".
- Long pick titles no longer push the list wider than a phone screen.
- Database: one new column on clips (when it was rescued), added automatically to existing indexes.

## v0.3.4 (2026-11-30)
- Moving the start or end (dragging a handle or with the keys) now pauses on that exact frame and stays there, instead of jumping back to the start. Press play to carry on; from the end it plays the highlight from its start.

## v0.3.3 (2026-11-30)
- Trim from the keyboard: I sets the start and O sets the end at the playhead; Shift+left/right moves the start and Option+left/right moves the end by half a second. The video jumps to the changed edge and a short message confirms it. "Start here" and "End here" buttons under More do the same.
- Shortcuts keep working after clicking the Top picks box or choosing a trip (only the tag and note boxes take typing).

## v0.3.2 (2026-11-30)
- Cleaner, faster review page: one player at the top and a list of picks underneath, 10 at a time with Prev/Next (Junk pages the same way). Only one video loads at a time.
- Keep and Reject sit in a bar at the bottom of the screen (with previous/next); deciding moves to the next pick. Fine-tune, rating, tags and note are under "More".
- List rows show a still, why it was picked, the time range and a Kept/Rejected badge; tap a row to play it. Upside-down clips' stills are turned too.
- Picks from the same video no longer overlap: when two are too long to join, the boundary moves to the middle.
- Adding an extra part that overlaps another pick asks before saving.

## v0.3.1 (2026-11-30)
- Review player: play/pause, restart (back to the start of the highlight), back/forward 5 s, speed (0.5x, 1x, 1.5x, 2x; remembered), sound on/off (remembered), and a Loop / Whole clip switch to look around a pick. Keys: Space, R, arrow keys, < >, M, L.
- Chart: a legend (tap an item to see what it means), a white Highlight score line with a dashed line where picks start, and a Scenery line. GoPro lines only show for GoPro clips. Tap the chart to jump there; drag the white handles to change start and end.
- Keep another part of the same video: "+ Keep another part" sets a start and end at the playhead; it's saved as a kept pick, shown under the original, goes into the rough cut, and can be deleted.
- Upside-down clips: detected from GoPro gravity (learned per trip from clips where the sky is clearly at the top) and from sky at the bottom of the frame; rotation the camera already wrote into the file is respected. Turned automatically in review, with Undo; the rotate button turns any clip 90 degrees at a time (your choice wins). Rough cut: rotated clips get a red marker saying how to rotate them in Resolve; lossless clips carry the rotation.
- Database: three new columns on clips, added automatically to existing indexes.

## v0.3.0 (2026-11-30)
- Several activities per trip, and your own: the Activity question is a checklist (Space ticks) with "+ Add your own...", which starts from the activity it's most like. Commands: `--profile roadtrip,offroad`, `hlf activities`, `hlf add-activity NAME --like roadtrip --reason ...`.
- Each clip is judged by the activity that fits it best, against that activity's own bar, so a scenic drive isn't crowded out by action clips (or the other way round). Picks say what they were judged as, e.g. "roadtrip: colorful, open scenery · new scenery".
- New activities: road trip, off-road, hiking, skiing, water, city.
- New things to weigh: scenery (color, contrast, open views), new scenery (unlike the last minute), steady shot, rough terrain and winding road/trail (GoPro), viewpoints (high points, or stopping after driving; GoPro GPS).
- Calm but scenic stretches are no longer marked dead, and a still scenic shot is no longer suggested as junk. A flat gray wall doesn't count as an open view.
- Fairer ranking when many seconds share a value; silence no longer counts as a loud moment.
- Trips read by older versions get the new signals on the next run (no re-reading of video; GoPro data is re-read from the originals if the drive is plugged in).

## v0.2.1 (2026-11-24)
- Guided mode menus use the arrow keys: up/down to move, Enter to choose. Also for the activity, the trip picker and Yes/No. A number still jumps straight to an option; q quits, b or Esc goes back where you can.
- Options that aren't available yet are greyed out and skipped.
- Folder and trip name are still typed (drag-and-drop works). Without a real terminal, menus fall back to typing a number (or set HLF_PLAIN=1).

## v0.2.0 (2026-11-24)
- Guided mode: run `hlf` alone for a menu that walks you through a trip. Each question says if it's required or optional, why, and its default; `?` help, `b` back, `q` quit. Drag-and-drop folders work.
- Progress while it runs: a line per step with a bar, count, time left and the current file. Ctrl+C pauses safely; Continue a trip resumes.
- Next steps when done: review on the Mac or phone, Resolve rough cut (only after you keep picks), add footage. Final cut is listed as coming later.
- Finds footage again if a drive was unplugged or renamed.
- One-line installer (`install.sh`) that also updates.

## v0.1.0 (2026-11-24)
- Ingest GoPro and phone footage; stitch GoPro chapter files; use `.LRV` proxies when present.
- GoPro telemetry straight from the file: motion, airtime, GPS speed, HiLight tags.
- One decode pass per clip (VideoToolbox on the Mac): review proxy, frames, audio, motion/exposure/sharpness/loudness signals.
- Junk triage and highlight proposals with a "why" line; dead stretches skipped, never deleted.
- Review UI for Mac and phone; DaVinci Resolve rough cut (.otio) with markers; lossless clip export.
- Settings with a tuning log; `frames` and `note` commands for Claude's editorial pass.
