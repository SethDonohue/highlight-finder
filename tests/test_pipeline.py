"""End-to-end check on made-up footage: ingest -> analyze -> score -> rough cut.

Needs ffmpeg; skipped without it. No real footage ever goes in this repo.
"""
import json
import shutil
import sqlite3

import pytest

from hlf.cli import main

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def test_full_pipeline(footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Test", "--profile", "mtb", str(footage)])
    con = sqlite3.connect(home / "index.db")
    clips = dict(con.execute("SELECT name, bucket FROM clips"))
    assert clips["GX010042+1ch"] == "candidate"          # chapters stitched
    assert clips["GX010043"] == "suggested_reject"       # black
    assert clips["GX010044"] == "suggested_reject"       # 2 s
    segs = con.execute("SELECT c.name, s.start_s, s.end_s FROM segments s JOIN clips c ON c.id=s.clip_id").fetchall()
    assert any(n == "GX010042+1ch" and a <= 25 and b >= 28 for n, a, b in segs), segs
    assert any(n == "20261001_141500" and a <= 27 and b >= 29 for n, a, b in segs), segs
    con.execute("UPDATE segments SET status='kept'")
    con.commit()
    out = tmp_path / "export"
    main(["--home", str(home), "export", "roughcut", "--trip", "Test", "--out", str(out)])
    import opentimelineio as otio
    tl = otio.adapters.read_from_file(str(out / "Test_rough_cut.otio"))
    names = [c.name for c in tl.tracks[0]]
    assert "GX020042.MP4" in names or "GX010042.MP4" in names
    for c in tl.tracks[0]:
        assert c.media_reference.target_url.startswith("file://")
    # originals untouched: nothing written next to them
    assert sorted(p.name for p in (footage / "day1").iterdir()) == sorted(
        ["GX010042.MP4", "GX020042.MP4", "GX010043.MP4", "GX010044.MP4", "20261001_141500.mp4"])


def segs_of(home, trip):
    con = sqlite3.connect(home / "index.db")
    return con, con.execute(
        "SELECT c.name, s.start_s, s.end_s, s.why FROM segments s JOIN clips c ON c.id=s.clip_id "
        "JOIN trips t ON t.id=c.trip_id WHERE t.name=?", (trip,)).fetchall()


def test_scenic_drive_is_kept_and_picked(drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Drive", "--profile", "roadtrip", str(drive_footage)])
    con, segs = segs_of(home, "Drive")
    bucket = dict(con.execute("SELECT name, bucket FROM clips"))
    assert bucket["20261005_101000"] == "candidate"            # calm but scenic: not junk
    assert bucket["20261005_130000"] == "suggested_reject"     # dull and frozen: still junk
    dead = json.loads(con.execute("SELECT dead_spans FROM clips WHERE name='20261005_101000'").fetchone()[0])
    assert dead == []                                          # calm scenery isn't a dead stretch
    scenic = [w for n, a, b, w in segs if n == "20261005_101000"]
    assert scenic, segs
    assert any("scenery" in w for w in scenic), scenic


def test_each_clip_judged_by_its_best_activity(drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Mixed", "--profile", "pickleball,roadtrip", str(drive_footage)])
    _, segs = segs_of(home, "Mixed")
    whys = {}
    for n, a, b, w in segs:
        whys.setdefault(n, set()).add(w.split(":")[0])
    assert whys.get("20261005_101000") == {"roadtrip"}, segs     # the scenic drive
    assert whys.get("20261005_120000") == {"pickleball"}, segs   # the busy, loud clip
    # only one activity: no prefix, and the scenic clip loses out to the busy one
    main(["--home", str(home), "run", "--trip", "Busy", "--profile", "pickleball", str(drive_footage)])
    _, segs = segs_of(home, "Busy")
    assert all(":" not in w for *_, w in segs)


def test_activity_commands(tmp_path, capsys):
    home = tmp_path / "home"
    main(["--home", str(home), "add-activity", "Scenic Drive", "--like", "roadtrip", "--reason", "test"])
    assert "Added scenic-drive" in capsys.readouterr().out
    main(["--home", str(home), "activities"])
    out = capsys.readouterr().out
    assert "scenic-drive" in out and "offroad" in out
    with pytest.raises(SystemExit) as e:
        main(["--home", str(home), "run", "--trip", "X", "--profile", "mtb,nope"])
    assert "Unknown activity: nope" in str(e.value)


def test_older_trips_get_topped_up(drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Old", "--profile", "roadtrip", str(drive_footage)])
    con = sqlite3.connect(home / "index.db")
    con.execute("UPDATE signal_runs SET detail=NULL WHERE stage='signals'")   # as if read by v0.2
    con.commit()
    from hlf import analyze, guide
    assert guide.needs_work(guide.trip_stats(guide.db.connect(home), 1))
    main(["--home", str(home), "run", "--trip", "Old"])                     # no paths: just top up
    assert con.execute("SELECT COUNT(*) FROM signal_runs WHERE stage='signals' AND detail=?", (analyze.SIGNALS_V,)).fetchone()[0] == 3
    assert con.execute("SELECT profile FROM trips WHERE name='Old'").fetchone()[0] == "roadtrip"   # kept


def test_picks_from_one_video_never_overlap(drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Mixed", "--profile", "pickleball,roadtrip", str(drive_footage)])
    con = sqlite3.connect(home / "index.db")
    rows = con.execute("SELECT clip_id, start_s, end_s FROM segments ORDER BY clip_id, start_s").fetchall()
    assert rows
    for (c1, a1, b1), (c2, a2, b2) in zip(rows, rows[1:]):
        assert c1 != c2 or a2 >= b1, rows
