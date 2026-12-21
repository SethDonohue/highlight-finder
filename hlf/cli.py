"""hlf: command line for Highlight Finder."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, analyze, config, content, db, export, media, opinion, score


def _home(a) -> Path:
    return Path(a.home).expanduser() if a.home else config.DEFAULT_HOME


def _activities(home: Path, raw: str | None) -> str | None:
    """'mtb, roadtrip' -> 'mtb,roadtrip', after checking each one exists."""
    if not raw:
        return None
    acts = list(dict.fromkeys(config.normalize_name(x) for x in raw.split(",") if x.strip()))
    bad = config.unknown(home, acts)
    if bad:
        known = ", ".join(config.load(home)["profiles"])
        sys.exit(f"Unknown activity: {', '.join(bad)}. Known: {known}. "
                 f"Add one with: hlf add-activity NAME --like roadtrip --reason ...")
    return ",".join(acts)


def _trip_with_profile(con, home: Path, a):
    prof = _activities(home, getattr(a, "profile", None))
    trip = db.get_trip(con, a.trip, create_profile=prof or "mtb")
    if prof and trip["profile"] != prof:
        con.execute("UPDATE trips SET profile=? WHERE id=?", (prof, trip["id"]))
        con.commit()
        trip = db.get_trip(con, a.trip)
    return trip


def cmd_ingest(a):
    home = _home(a)
    con = db.connect(home)
    trip = _trip_with_profile(con, home, a)
    r = media.ingest(con, trip["id"], [Path(p) for p in a.paths])
    print(f"Ingested: {r['new_files']} new files -> {r['new_clips']} new clips ({r['files_found']} found).")


def cmd_analyze(a):
    home = _home(a)
    con = db.connect(home)
    trip = db.get_trip(con, a.trip)
    r = analyze.analyze_trip(con, home, trip, config.load(home))
    print(f"Analyzed {r['analyzed']}/{r['clips']} clips" + (f", {r['failed']} failed (re-run to retry)" if r["failed"] else "") + ".")


def cmd_score(a):
    home = _home(a)
    con = db.connect(home)
    trip = db.get_trip(con, a.trip)
    r = score.score_trip(con, home, trip, config.load(home), log=lambda *_: None)
    print(f"Scored {r['scored']} clips ({config.label(trip['profile'])}): {r['segments']} proposed segments, "
          f"{r.get('suggested_reject', 0)} clips suggested as junk.")
    if r.get("judged") and len(config.activities(trip["profile"])) > 1:
        print("Judged as: " + ", ".join(f"{k} {v} clips" for k, v in r["judged"].items()))
    if r.get("segments"):
        strong, events = con.execute(
            "SELECT SUM(strength='strong'), SUM(event IS NOT NULL) FROM segments s JOIN clips c ON c.id=s.clip_id "
            "WHERE c.trip_id=? AND s.status='proposed'", (trip["id"],)).fetchone()
        print(f"Strong picks: {strong or 0} (named moments like jumps or stops: {events or 0}); "
              f"look-alikes folded: {r.get('folded', 0)}.")


def cmd_run(a):
    if a.paths:
        cmd_ingest(a)
    elif a.profile:
        _trip_with_profile(db.connect(_home(a)), _home(a), a)
    cmd_analyze(a)
    cmd_score(a)
    print("Next: `hlf serve` (or `hlf serve --lan` to review from your phone).")


def cmd_status(a):
    con = db.connect(_home(a))
    trip = db.get_trip(con, a.trip)
    tid = trip["id"]
    q = lambda sql: con.execute(sql, (tid,)).fetchone()[0]
    print(json.dumps({
        "trip": trip["name"], "profile": trip["profile"], "activities": config.activities(trip["profile"]),
        "clips": q("SELECT COUNT(*) FROM clips WHERE trip_id=?"),
        "hours": round(q("SELECT COALESCE(SUM(duration),0) FROM clips WHERE trip_id=?") / 3600, 2),
        "gopro_clips": q("SELECT COUNT(*) FROM clips WHERE trip_id=? AND camera='gopro'"),
        "with_telemetry": q("SELECT COUNT(*) FROM clips WHERE trip_id=? AND has_gpmf=1"),
        "analyzed": q("SELECT COUNT(*) FROM signal_runs r JOIN clips c ON c.id=r.clip_id "
                      "WHERE c.trip_id=? AND r.stage='signals' AND r.status='done'"),
        "failed": q("SELECT COUNT(*) FROM signal_runs r JOIN clips c ON c.id=r.clip_id "
                    "WHERE c.trip_id=? AND r.status='failed'"),
        "suggested_junk": q("SELECT COUNT(*) FROM clips WHERE trip_id=? AND bucket='suggested_reject'"),
        "rejected_clips": q("SELECT COUNT(*) FROM clips WHERE trip_id=? AND bucket='rejected'"),
        "proposals": q("SELECT COUNT(*) FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.trip_id=? AND s.status='proposed'"),
        "kept": q("SELECT COUNT(*) FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.trip_id=? AND s.status='kept'"),
        "kept_seconds": round(q("SELECT COALESCE(SUM(end_s-start_s),0) FROM segments s JOIN clips c ON c.id=s.clip_id "
                                "WHERE c.trip_id=? AND s.status='kept'"), 1),
    }, indent=2))


def cmd_list(a):
    con = db.connect(_home(a))
    trip = db.get_trip(con, a.trip)
    sql = ("SELECT s.id, c.name clip, c.camera, s.start_s, s.end_s, s.score, s.why, s.status, s.rating, "
           "s.caption, s.claude_note, s.featured FROM segments s JOIN clips c ON c.id=s.clip_id "
           "WHERE c.trip_id=? AND c.bucket NOT IN ('rejected','suggested_reject')")
    args = [trip["id"]]
    if a.status != "all":
        sql += " AND s.status=?"
        args.append(a.status)
    sql += " ORDER BY s.score DESC LIMIT ?"
    args.append(a.limit)
    rows = [dict(r) for r in con.execute(sql, args)]
    if a.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            print(f"#{r['id']:<5} {r['score']:.2f}  {r['clip']:<22} {r['start_s']:7.1f}-{r['end_s']:<7.1f} "
                  f"{r['status']:<9} {r['why']}")


def cmd_frames(a):
    """Pull a few frames of one segment from its proxy (for an editorial look)."""
    home = _home(a)
    con = db.connect(home)
    seg = con.execute("SELECT * FROM segments WHERE id=?", (a.segment,)).fetchone()
    if not seg:
        raise SystemExit("no such segment")
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    proxy = home / "proxies" / f"{seg['clip_id']}.mp4"
    dur = seg["end_s"] - seg["start_s"]
    paths = []
    for k in range(a.n):
        t = seg["start_s"] + dur * (k + 0.5) / a.n
        p = out / f"seg{seg['id']}_{k + 1}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{t:.2f}", "-i", str(proxy),
                        "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(p)], check=False)
        if p.exists():
            paths.append(str(p))
    print("\n".join(paths))


def cmd_note(a):
    """Write an editorial note on a segment. Never changes keep/reject."""
    con = db.connect(_home(a))
    fields = {}
    if a.caption is not None:
        fields["caption"] = a.caption
    if a.claude_note is not None:
        fields["claude_note"] = a.claude_note
    if not fields:
        raise SystemExit("nothing to write")
    con.execute(f"UPDATE segments SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                (*fields.values(), a.segment))
    db.log_decision(con, "editorial_note", segment_id=a.segment, payload=fields)
    con.commit()
    print("ok")


def cmd_settings(a):
    print(json.dumps(config.load(_home(a)), indent=2))


def cmd_set(a):
    home = _home(a)
    home.mkdir(parents=True, exist_ok=True)
    old, new = config.set_key(home, a.key, a.value, a.reason)
    print(f"{a.key}: {json.dumps(old)} -> {json.dumps(new)} (logged in tuning-log.md). Run `hlf score` to apply.")


def cmd_reset_settings(a):
    config.reset(_home(a), a.reason)
    print("Settings back to defaults (old overrides saved as a .bak.json).")


def cmd_serve(a):
    from . import server
    server.serve(_home(a), a.port, a.lan)


def cmd_export(a):
    home = _home(a)
    con = db.connect(home)
    trip = db.get_trip(con, a.trip)
    out = Path(a.out).expanduser() if a.out else home / "exports" / trip["name"].replace(" ", "_")
    if a.kind == "roughcut":
        r = export.rough_cut(con, trip, out)
        print(f"Rough cut: {r['timeline']} ({r['segments']} segments).")
        print("In DaVinci Resolve: File > Import > Timeline, then pick the .otio file.")
    else:
        n = export.lossless_clips(con, trip, out / "clips")
        print(f"Wrote {n} lossless clips to {out / 'clips'}")


def cmd_doctor(a):
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        p = shutil.which(tool)
        print(f"{tool:10} {'ok  ' + p if p else 'MISSING (brew install ffmpeg)'}")
        ok &= bool(p)
    if shutil.which("ffmpeg"):
        enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        print(f"{'videotoolbox':10} {'ok' if 'h264_videotoolbox' in enc else 'not available (software encode)'}")
    try:
        import opentimelineio  # noqa: F401
        print("otio       ok")
    except ImportError:
        print("otio       MISSING (pip install opentimelineio)")
        ok = False
    print(f"home       {_home(a)}")
    sys.exit(0 if ok else 1)


def cmd_ai(a):
    home = _home(a)
    if a.action == "install":
        sys.exit(0 if content.install() else 1)
    st = config.load(home)
    print(f"installed  {'yes' if content.available() else 'no (run: hlf ai install, about 2 GB)'}")
    print(f"switched   {'on' if content.enabled(st) else 'off'} (hlf set ai.enabled true|false --reason ...)")
    print(f"models     {content.IMAGE_MODEL} (pictures), {content.AUDIO_MODEL} (sounds)")
    print(f"opinion    {'installed: ' + opinion.MODEL if opinion.available() else 'not installed' + ('' if opinion.supported() else ' (needs an Apple-chip Mac)') + ' (hlf opinion --install, about 3 GB)'}")
    con = db.connect(home)
    for t in con.execute("SELECT * FROM trips ORDER BY created_at DESC"):
        ids = [r["id"] for r in con.execute("SELECT id FROM clips WHERE trip_id=?", (t["id"],))]
        ready = sum(content.is_current(con, i) for i in ids)
        print(f"trip       {t['name']}: {ready} of {len(ids)} clips looked at and listened to"
              + ("" if ready == len(ids) else " (run: hlf run --trip ... to finish)"))


def cmd_opinion(a):
    home = _home(a)
    if a.install:
        sys.exit(0 if opinion.install() else 1)
    if not a.trip:
        sys.exit("Which trip? hlf opinion --trip NAME")
    st = config.load(home)
    if not opinion.enabled(st):
        sys.exit("The second opinion needs a Mac with an Apple chip and MLX-VLM: hlf opinion --install"
                 if not opinion.available() else "The second opinion is switched off (ai.second_opinion).")
    con = db.connect(home)
    trip = db.get_trip(con, a.trip)
    r = opinion.run(con, home, trip, st, per_day=a.per_day, redo=a.redo)
    print(f"Second opinion: {r['rated']} picks rated" + (f", {r['failed']} couldn't be read" if r["failed"] else "")
          + ". Ratings nudge the order of picks; captions become titles unless you wrote one.")


def cmd_search(a):
    home = _home(a)
    st = config.load(home)
    if not content.enabled(st):
        sys.exit("Search needs the picture and sound add-on: hlf ai install")
    con = db.connect(home)
    trip = db.get_trip(con, a.trip)
    kind = "aud" if a.sound else "img"
    vec = content.Phrases(home, lambda: content.Models(log=lambda *_: None)).get(
        kind, [a.query if a.sound else f"a photo of {a.query}"])[0]
    clips = con.execute("SELECT * FROM clips WHERE trip_id=? AND bucket!='rejected'", (trip["id"],)).fetchall()
    by_id = {c["id"]: c for c in clips}
    hits = content.search(home, clips, vec, kind, limit=a.limit)
    if a.json:
        print(json.dumps([{**h, "clip": by_id[h["clip_id"]]["name"]} for h in hits], indent=1))
        return
    for h in hits:
        print(f"{h['sim']:.3f}  {by_id[h['clip_id']]['name']}  {h['t'] // 60}:{h['t'] % 60:02d}")


def cmd_guide(a):
    from . import guide
    guide.main(_home(a))


def cmd_activities(a):
    st = config.load(_home(a))
    for name, w in st["profiles"].items():
        top = sorted(w.items(), key=lambda kv: -kv[1])[:4]
        note = st.get("profile_notes", {}).get(name, "")
        print(f"{name:<12} {note}")
        print(f"{'':<12} weights: " + ", ".join(f"{k} {v:.2f}" for k, v in top))


def cmd_add_activity(a):
    try:
        w = config.add_profile(_home(a), a.name, a.like, a.reason)
    except ValueError as e:
        sys.exit(str(e))
    print(f"Added {config.normalize_name(a.name)} (like {a.like or 'an even mix'}): "
          + ", ".join(f"{k} {v:.2f}" for k, v in sorted(w.items(), key=lambda kv: -kv[1]) if v))


def main(argv=None):
    p = argparse.ArgumentParser(prog="hlf", description="Highlight Finder. Run `hlf` with no command for the guided mode.")
    p.add_argument("--home", help="working folder (default ~/HighlightFinder or $HLF_HOME)")
    p.add_argument("--version", action="version", version=f"hlf {__version__}")
    sub = p.add_subparsers(dest="cmd")

    def trip_arg(sp, required=True):
        sp.add_argument("--trip", required=required)

    prof_help = "activity, or several separated by commas: " + ", ".join(config.DEFAULTS["profiles"]) + \
        " (or one you added). Default for a new trip: mtb"
    s = sub.add_parser("ingest", help="find footage and index it (originals are never modified)")
    trip_arg(s); s.add_argument("--profile", help=prof_help); s.add_argument("paths", nargs="+")
    s.set_defaults(f=cmd_ingest)
    s = sub.add_parser("analyze", help="telemetry + one decode pass + signals (resumable)")
    trip_arg(s); s.set_defaults(f=cmd_analyze)
    s = sub.add_parser("score", help="triage junk and propose highlight segments")
    trip_arg(s); s.set_defaults(f=cmd_score)
    s = sub.add_parser("run", help="ingest (if paths given), analyze and score")
    trip_arg(s); s.add_argument("--profile", help=prof_help); s.add_argument("paths", nargs="*")
    s.set_defaults(f=cmd_run)
    s = sub.add_parser("activities", help="list activities and what each looks for"); s.set_defaults(f=cmd_activities)
    s = sub.add_parser("add-activity", help="add your own activity, starting from one it's like (logged)")
    s.add_argument("name"); s.add_argument("--like", help="activity to copy weights from (default: even mix)")
    s.add_argument("--reason", required=True); s.set_defaults(f=cmd_add_activity)
    s = sub.add_parser("status", help="counts for a trip, as JSON"); trip_arg(s); s.set_defaults(f=cmd_status)
    s = sub.add_parser("list", help="list segments by score")
    trip_arg(s); s.add_argument("--status", default="proposed", choices=["proposed", "kept", "rejected", "all"])
    s.add_argument("--limit", type=int, default=40); s.add_argument("--json", action="store_true")
    s.set_defaults(f=cmd_list)
    s = sub.add_parser("frames", help="extract frames of a segment for a look")
    s.add_argument("--segment", type=int, required=True); s.add_argument("--n", type=int, default=4)
    s.add_argument("--out", default="/tmp/hlf-frames"); s.set_defaults(f=cmd_frames)
    s = sub.add_parser("note", help="add a caption or editorial note to a segment")
    s.add_argument("--segment", type=int, required=True); s.add_argument("--caption")
    s.add_argument("--claude-note", dest="claude_note"); s.set_defaults(f=cmd_note)
    s = sub.add_parser("settings", help="print current settings"); s.set_defaults(f=cmd_settings)
    s = sub.add_parser("set", help="change one setting, with a reason (logged)")
    s.add_argument("key"); s.add_argument("value"); s.add_argument("--reason", required=True)
    s.set_defaults(f=cmd_set)
    s = sub.add_parser("reset-settings", help="restore defaults"); s.add_argument("--reason", required=True)
    s.set_defaults(f=cmd_reset_settings)
    s = sub.add_parser("serve", help="review UI in your browser")
    s.add_argument("--port", type=int, default=8765); s.add_argument("--lan", action="store_true",
                                                                    help="allow your phone on the same Wi-Fi")
    s.set_defaults(f=cmd_serve)
    s = sub.add_parser("export", help="roughcut (.otio for Resolve) or clips (lossless)")
    s.add_argument("kind", choices=["roughcut", "clips"]); trip_arg(s); s.add_argument("--out")
    s.set_defaults(f=cmd_export)
    s = sub.add_parser("doctor", help="check tools are installed"); s.set_defaults(f=cmd_doctor)
    s = sub.add_parser("guide", help="guided mode (same as running `hlf` alone)"); s.set_defaults(f=cmd_guide)
    s = sub.add_parser("ai", help="picture and sound add-on: install it (about 2 GB) or see its status")
    s.add_argument("action", choices=["install", "status"]); s.set_defaults(f=cmd_ai)
    s = sub.add_parser("opinion", help="second opinion on each day's best picks from a local model (Apple-chip Macs)")
    trip_arg(s, required=False); s.add_argument("--install", action="store_true", help="install MLX-VLM and the model (about 3 GB)")
    s.add_argument("--per-day", type=int, dest="per_day"); s.add_argument("--redo", action="store_true")
    s.set_defaults(f=cmd_opinion)
    s = sub.add_parser("search", help="find moments by description (needs the add-on)")
    trip_arg(s); s.add_argument("query"); s.add_argument("--sound", action="store_true", help="search the sound")
    s.add_argument("--limit", type=int, default=20); s.add_argument("--json", action="store_true")
    s.set_defaults(f=cmd_search)
    a = p.parse_args(argv)
    if a.cmd is None:
        if not sys.stdin.isatty():
            p.print_help()
            return
        a.f = cmd_guide
    a.f(a)


if __name__ == "__main__":
    main()
