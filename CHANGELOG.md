# Changelog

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
