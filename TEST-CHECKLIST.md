# Mac test checklist (v0.7.0)

**Install (one line)**
- [ ] Paste in Terminal: `curl -fsSL https://raw.githubusercontent.com/SethDonohue/highlight-finder/main/install.sh | bash`
- [ ] It ends with "Done" and `doctor` shows ffmpeg, ffprobe, videotoolbox and otio as ok
- [ ] Open a new Terminal window, type `hlf`: the menu appears
- [ ] Arrow keys move the highlight (greyed-out items are skipped), Enter chooses, a number jumps straight there, q quits; the activity and Start? Yes/No work the same way
- [ ] Paste the install line again: it finishes quickly (that's the update path)

**Guided new trip**
- [ ] 1) Start a new trip. Drag a one-day folder into the window: it shows how many videos (GoPro vs phone), hours and GB
- [ ] Try Enter on the folder question (says it's required), `?` (more help) and `b` (goes back)
- [ ] Trip name default makes sense (not "DCIM" or "100GOPRO"); activity accepts a number or a name
- [ ] The summary shows free space and a `hlf run ...` command; Enter starts it

**Second opinion (new in v0.7.0)**
- [ ] `hlf` → Continue a trip → Next steps shows "6 Get a second opinion on the top picks" and "7 Back"
- [ ] Choose 6 and say yes to install: MLX-VLM and the model download (about 3 GB)
- [ ] It rates picks one by one ("[3/50] GX010123 12-30s: 8/10 · rider drops into a steep chute"); Ctrl-C stops and keeps what's done
- [ ] Review page: rated picks show "8/10" in the list and "Second opinion: 8/10 · caption" under the pick; captions are titles
- [ ] Are the ratings and captions sensible? Note any that are clearly wrong (this decides whether to keep it)
- [ ] Write your own caption on one (`hlf note --segment ID --caption ...`), run Continue a trip: your caption stays
- [ ] `hlf opinion --trip NAME` again: "0 picks rated" (nothing left); `--redo` rates again

**Picture and sound add-on (new in v0.6.0)**
- [ ] `hlf ai install`: installs packages, downloads two models (about 2 GB), ends with "Models run on: mps"
- [ ] `hlf ai status`: installed yes, switched on, and for each trip how many clips are ready
- [ ] "Continue a trip": each clip is looked at and listened to (minutes per hour of footage); run it again and it's quick
- [ ] Highlights: some why lines say "shows a ..." or "sounds like people cheering"; dashboard or ground shots sink
- [ ] Search tab: type "sunset" (or something you know you filmed): sensible moments first, including ones that weren't picks
- [ ] Switch to Sound and try "people laughing" or "dog barking"
- [ ] Keep a search result: it appears under Kept as "Added by you (search: ...)"; overlapping a pick asks first
- [ ] `hlf search --trip NAME "summit view"` lists matches in Terminal
- [ ] `hlf set ai.enabled false --reason test` then Continue a trip: works as before; set it back to true

**Firmer picks (new in v0.5.0)**
- [ ] Update, then "Continue a trip" (drive connected for GoPro trips). It ends with "Strong picks: N (named moments ...: N); look-alikes folded: N"
- [ ] GoPro MTB/snow footage: jumps show as "jump (0.6 s in the air)" first in the why line, and are strong
- [ ] GoPro driving: "sudden stop from 50 km/h", "burst of speed", "top speed", "stopped after moving (look here)" where they happened
- [ ] Phone clips: "camera settles on a view" after walking or panning, then holding still
- [ ] Shaky handheld or bumpy-road picks are no longer called "lots happening on screen"
- [ ] Maybes that are weak on fixed scales say "Maybe (below the fixed bar)"; nothing is missing from All
- [ ] Long clips (10+ minutes) have more than 5 picks when they deserve it
- [ ] The same view picked several times: one row with "+N similar"; tap it to see them, and "− hide similar" to fold again
- [ ] Keep that row: "Reject the N look-alikes too?" appears; Reject N marks them Rejected · Duplicate
- [ ] Your earlier keeps, rejects and trims are still there after the re-score

**Faster review (new in v0.4.0)**
- [ ] Under the chart: 10 stills across the whole video (5 per row on the phone), outlined where picks are, and a thin bar with each pick's range (blue = this one)
- [ ] Tap a still: it switches to Whole clip and plays from that moment
- [ ] The list shows "Strong picks" first, then "Maybes"; the info line says Strong pick or Maybe
- [ ] Tick "Strong only" (above the list): the maybes disappear; untick to bring them back (remembered after a refresh)
- [ ] Tap "↕ Best first" to switch to "↕ By chapter": headers like "Day 1 · Sat 5 Oct · 10:10–11:40", picks in time order
- [ ] "Skip ›" jumps to the next chapter; "Reject rest" asks, then rejects only the picks still to review in that chapter
- [ ] Press S (or tap Skim): each pick plays its best few seconds at 1.5× and moves on by itself; tap the video to watch that one normally
- [ ] Reject a pick: a "Why?" bar appears for a few seconds; tap a reason or press 1–5; the row shows "Rejected · Shaky"
- [ ] Open a rejected pick: "Why rejected?" buttons let you set or change the reason
- [ ] Run "Continue a trip" on a GoPro trip with the drive connected: chapters split where you drove somewhere new

**Not junk section (new in v0.3.5)**
- [ ] Junk tab shows two buttons: Suggested junk (N) and Not junk (N)
- [ ] Tap "Not junk" on a suggested clip: a message says it moved, and the Not junk count goes up
- [ ] Open Not junk: the clip plays whole in the review player, with Keep/Reject at the bottom; its row says To review
- [ ] Trim it (handles, I/O or Shift/Option+arrows) and tap Keep: the row says Kept 1 part and the part shows under the chart
- [ ] "+ Keep another part" adds a second piece (overlaps ask first); the row says Kept 2 parts
- [ ] Reject: it asks before dropping the kept parts, then the row says Back in junk; Reject again rescues it
- [ ] Export: kept parts of rescued clips are in the rough cut
- [ ] Re-run the trip (Continue a trip): picks found in a rescued clip start with "rescued ·" in Highlights

**Edge preview (new in v0.3.4)**
- [ ] Drag the end handle and let go: the video stays paused on the new last frame (no jump back)
- [ ] Same with Option+arrows (end) and Shift+arrows or I (start)
- [ ] Press Space or play: it plays the highlight from its start

**Keyboard trimming (new in v0.3.3)**
- [ ] I sets the start and O sets the end where the video is; a message confirms it
- [ ] Shift+left/right moves the start, Option+left/right moves the end, half a second at a time; the video shows the new edge
- [ ] Plain left/right still skip 5 s; typing in Tags or Note doesn't trigger shortcuts
- [ ] After clicking "Top picks" or picking a trip, shortcuts still work

**Review page (new in v0.3.2)**
- [ ] One player at the top; the list shows 10 picks with Prev/Next, and the page stays quick on a big trip
- [ ] Tap a row: it plays in the player and the row is highlighted
- [ ] Keep/Reject in the bottom bar save and move to the next pick; the row gets a Kept/Rejected badge
- [ ] "More" opens fine-tune, rating, tags and note
- [ ] Two picks from the same video never overlap
- [ ] Adding an extra part on top of another pick asks first

**Review player (new in v0.3.1)**
- [ ] 🔇/🔊 turns sound on for every card and stays on after a refresh
- [ ] Speed button cycles 1x, 1.5x, 2x, 0.5x for all cards; < and > keys too
- [ ] ⟲ restarts the highlight; −5/+5 move; Whole clip plays past the highlight, Loop goes back to looping it
- [ ] Tap the chart: the video jumps there. Drag a white handle: start or end changes and is saved (refresh to check)
- [ ] Tap legend items: each explains its line; GoPro lines only appear on GoPro clips
- [ ] "+ Keep another part": play or tap to a second moment, Set start, Set end, Save. It shows under the pick, in Kept, and in the rough cut; ✕ deletes it
- [ ] An upside-down GoPro clip shows upright with "Turned 180° automatically" and Undo; ⟳ rotates any clip; the choice sticks after a refresh
- [ ] Rough cut: rotated clips have a red marker in Resolve saying how to rotate them

**Activities (new in v0.3.0)**
- [ ] The Activity question is a checklist: Space ticks/unticks, Enter finishes; it won't finish with nothing ticked
- [ ] "+ Add your own..." asks a name and what it's most like; ticks you made before are still there afterwards, and the new one shows next time
- [ ] Run a driving day with roadtrip + offroad: calm, scenic stretches get picks (not marked as junk or dead); picks say "roadtrip:" or "offroad:"
- [ ] A trip with mtb + roadtrip: trail clips are judged as mtb, scenic drive clips as roadtrip
- [ ] Note any scenic moment it missed, or a boring stretch it picked

**While it runs**
- [ ] Progress lines update in place; time left appears after a few clips
- [ ] Press Ctrl+C mid-run: it says Paused. Run `hlf` again: the menu shows "x of y clips read"; Continue a trip finishes it
- [ ] Unplug the drive, then Continue a trip: it says the videos can't be found and offers to check again or point to them

**Next steps**
- [ ] Review on this Mac opens your browser; Ctrl+C in Terminal comes back to the menu
- [ ] Review on your phone prints a link that works on your phone (same Wi-Fi)
- [ ] Rough cut before keeping anything: it tells you to review first. After keeping some: makes the .otio and offers to show it in Finder
- [ ] In Resolve: File > Import > Timeline > the .otio; clips link to originals with markers
- [ ] Final cut shows "coming in a later version"

**Report back**
- [ ] Any question that was confusing, a default that was wrong, or a step that felt slow
- [ ] Rough share of picks you kept, and anything it missed
