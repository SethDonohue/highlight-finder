# Changelog

## v0.7.0 (2026-12-20)
A second opinion on the top picks, from a vision-language model running on the Mac (Apple chips only).
- **Install:** `hlf opinion --install` (or guided mode: a trip's Next steps → "Get a second opinion on the top picks") adds MLX-VLM and Qwen2.5-VL 3B (4-bit, about 3 GB; free for personal, non-commercial use under Qwen's research license).
- **What it does:** looks at 3 stills from each of each day's best 50 picks (setting `ai.opinion_per_day`), rates each 1–10 as a highlight and writes a short caption. Resumable: stop with Ctrl-C and it carries on next time; `--redo` rates again.
- **How it's used:** the rating only nudges the order (a tie-breaker within Strong and within Maybe, `review.opinion_weight`); it never keeps or rejects anything. The caption becomes the pick's title unless you've written one. The review page shows "Second opinion: 8/10 · caption" under the pick and "8/10" in the list.
- Ratings and captions carry over when a trip is re-scored, to the same moments.
- `hlf ai status` also says whether the second opinion is installed.
- Guided mode: Next steps now has "6 Get a second opinion"; "Back to the main menu" moved to 7.
- Database: two new columns on picks (rating, caption), added automatically.

## v0.6.0 (2026-12-20)
The optional picture and sound add-on: free models that run on the Mac, nothing uploaded.
- **Install:** `hlf ai install` (or Setup in guided mode) adds PyTorch, Hugging Face Transformers and two models: SigLIP for pictures (about 800 MB) and CLAP for sounds (about 600 MB). `hlf ai status` shows what's ready. Without it, everything works as before and scores don't change.
- **Looks and listens once per clip:** "Continue a trip" embeds one still per second and the 3 s of sound around each second (uses the stills and audio already on disk; on the Mac's GPU when it can). Stored per clip, so changing phrases needs no re-reading.
- **Picks favour what each activity is about:** each activity has phrases ("a mountain biker jumping", "a scenic road through mountains", plus common ones like "a dog", "a sunset") and things to avoid ("a car dashboard", "the ground", "a blurry photo"). The "why" line says what it saw: "shows a dog". Your own activities use their name as the phrase. Phrases live in `settings.json` under `content`.
- **Named sounds instead of plain loudness:** cheering, laughter, excited voices, applause, a dog barking, an engine revving, a splash count more than wind, road noise or hum; "sounds like people cheering".
- **Search tab:** describe a moment ("sunset over the lake", "dog on the trail") or a sound (switch to Sound: "people laughing") and get the best matches across every clip, including ones the program didn't pick. They play in the same player; Keep saves the moment as a kept pick (it asks if it overlaps one), Reject just skips. Also `hlf search --trip NAME "..."` in Terminal.
- **Look-alikes by picture:** with the add-on, folding compares what's in the picture rather than tiny stills.
- The fixed bar also counts how likely the picture shows what the activity is about.

## v0.5.0 (2026-12-20)
Firmer picks: fewer dull ones near the top, named moments first, look-alikes folded.
- **Named moments (GoPro):** jumps (with seconds in the air), crashes (a hard jolt, then stopped), sudden stops, bursts of speed, each clip's top speed, and stopping after moving ("look here"). They're ranked above general intensity, named first in the "why" line, always strong, and skim mode plays them.
- **Camera settles on a view (any camera):** moving or panning for a while, then holding still.
- **Camera shake vs. things moving:** the frames are lined up before comparing, so a shaky or panning camera no longer counts as "lots happening on screen"; shake is now measured from camera jitter.
- **A fixed bar beside "top of the trip":** each pick also gets a strength on fixed scales (how loud, how colorful, how hard the shake, how much moves in the picture), using the activity's weights. Picks below it are labelled Maybe, "(below the fixed bar)", never hidden. Tune with `hlf set absolute.bar 0.25 --reason ...`.
- **Long clips earn more picks:** at least 5, or one per 2 minutes (a 30-minute drive can have 15).
- **Look-alikes folded:** scenery picks that look almost the same (same day) sit under the best one with "+N similar". Keeping that one offers to reject the look-alikes (as Duplicate). Action picks (sound, motion, sensors) are never folded.
- The command line now reports strong picks, named moments and folded look-alikes after scoring.
- "Continue a trip" tops up signals from the stills and small frames already on disk (no re-decode). Your decisions are kept; only picks you haven't reviewed are re-scored.
- Database: three new columns on picks (fixed-bar strength, named moment, look-alike group), added automatically.

## v0.4.0 (2026-12-20)
Faster review: judge most picks from stills and short previews, and only watch the promising ones.
- **Filmstrip:** 10 stills across the whole video under the chart, outlined where picks are, with a bar showing each pick's range. Tap a still to watch from there (switches to Whole clip), so good moments the program missed are easy to spot.
- **Strong picks and maybes:** each day's best picks (top 35% by score, plus any HiLight tag or airtime) are "strong"; the rest are "maybe". The list shows Strong picks first, then Maybes. "Strong only" hides the maybes.
- **By chapter:** the "↕ Best first" switch above the list changes to "↕ By chapter": picks grouped by day and place (a new chapter after a 30-minute gap or a 2 km move on GoPro GPS), in time order. Each chapter has "Skip ›" to jump to the next one and "Reject rest" to reject what's left to review in it (asks first).
- **Skim mode (S):** plays the best 3.5 s of each pick at 1.5×, then moves to the next. Tap the video (or touch any control) to stop skimming that pick and watch it normally.
- **Reject reasons:** after Reject, a bar offers Boring, Shaky, Duplicate, Bad framing or Wrong activity for 6 seconds (tap, or press 1–5). Optional; it doesn't slow you down. Rejected picks show the reason, and you can set or change it later. These reasons will teach the program what to change.
- GoPro telemetry now keeps the position and the hardest jolt for each second (for chapters, and for crash detection next). "Continue a trip" re-reads the GoPro data (the drive needs to be connected); nothing is re-decoded.
- Database: three new columns on picks (strength, best second, reject reason), added automatically. Picks scored before this version get their strong/maybe label and best second on the fly.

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
