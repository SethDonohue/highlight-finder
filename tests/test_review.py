"""Review page support: rotation, extra parts, chart lines, exports. Uses made-up footage (needs ffmpeg)."""
import json
import shutil
import sqlite3
import subprocess
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from hlf import db, orient, server
from hlf.cli import main

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


# ---------- detection rules (no footage needed)

def sig(open_top=None, open_bottom=None, grav=None):
    s = {}
    if open_top is not None:
        s["open"], s["open_bottom"] = np.full(10, open_top), np.full(10, open_bottom)
    if grav is not None:
        for k in range(3):
            s[f"tel_grav{k}"] = np.full(10, grav[k])
    return s


def test_sky_verdict():
    assert orient.sky_verdict(sig(0.6, 0.0)) == 1
    assert orient.sky_verdict(sig(0.0, 0.6)) == -1
    assert orient.sky_verdict(sig(0.1, 0.12)) == 0          # can't tell (forest, indoors)
    assert orient.sky_verdict({}) == 0


def test_gravity_direction():
    assert orient.gravity(sig(grav=(0.3, 9.7, 0.5))) == (1, 1)
    assert orient.gravity(sig(grav=(0.3, -9.7, 0.5))) == (1, -1)
    assert orient.gravity(sig(grav=(6.5, 6.8, 0.5))) is None   # tilted: no clear "down"
    assert orient.gravity({}) is None


class FakeCon:
    def __init__(self):
        self.rows = {}

    def execute(self, sql, args=()):
        if sql.startswith("UPDATE clips SET rotation_auto"):
            self.rows[args[2]] = (args[0], args[1])
        return self

    def commit(self):
        pass


def test_gopro_flip_learned_from_sky(monkeypatch):
    monkeypatch.setattr(orient.db, "clip_files", lambda con, cid: [])
    sigs = {
        1: sig(0.6, 0.0, grav=(0, 9.8, 0)),     # upright, sky at top: teaches "+y is upright"
        6: sig(0.5, 0.0, grav=(0, 9.6, 0.4)),   # another upright one with sky
        2: sig(0.1, 0.1, grav=(0, 9.8, 0)),     # upright, no sky to see
        3: sig(0.1, 0.1, grav=(0, -9.8, 0)),    # flipped, no sky to see: caught by gravity
        4: sig(0.0, 0.6),                       # phone, sky at the bottom
        5: sig(0.6, 0.0, grav=(0, -9.8, 0)),    # gravity says flipped but sky is clearly at the top:
    }                                           # (e.g. a GoPro that rotates the picture itself) leave it
    con = FakeCon()
    flipped = orient.detect(con, [{"id": k} for k in sigs], sigs)
    assert flipped == {3: 180, 4: 180}
    assert "GoPro sensors" in con.rows[3][1] and "sky is at the bottom" in con.rows[4][1]


# ---------- end to end

@needs_ffmpeg
def test_upside_down_clip_is_turned(upside_down_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Flip", "--profile", "hiking", str(upside_down_footage)])
    con = sqlite3.connect(home / "index.db")
    rot = dict(con.execute("SELECT name, rotation_auto FROM clips"))
    assert rot == {"20261006_090000": 0, "20261006_093000": 180}


@pytest.fixture
def review(drive_footage, tmp_path):
    """A scored trip and a running review server; yields (home, base_url)."""
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Drive", "--profile", "roadtrip,pickleball", str(drive_footage)])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.App(home, None)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield home, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def call(base, path, body=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


@needs_ffmpeg
def test_chart_lines(review):
    home, base = review
    segs = call(base, "/api/segments?trip=Drive&status=all")
    scenic = next(s for s in segs if s["clip_name"] == "20261005_101000")
    lanes = call(base, f"/api/clip/{scenic['clip_id']}/lanes")
    assert {"score", "scenery", "motion", "sharpness"} <= set(lanes["lanes"])
    assert "tel_speed" not in lanes["lanes"]            # phone clip: no GoPro lines
    assert lanes["activity"] == "roadtrip" and 0 < lanes["bar"] < 1
    assert "has_audio" in scenic and "rotation_auto" in scenic


@needs_ffmpeg
def test_extra_parts_and_rotation_in_exports(review, tmp_path):
    home, base = review
    segs = call(base, "/api/segments?trip=Drive&status=all")
    parent = segs[0]
    assert call(base, f"/api/segment/{parent['id']}", {"status": "kept"})["status"] == "kept"
    clash = call(base, "/api/segment/add", {"parent_id": parent["id"], "start_s": parent["start_s"],
                                            "end_s": parent["start_s"] + 2})
    assert clash["overlap"]                                 # warned, not saved
    part = call(base, "/api/segment/add", {"parent_id": parent["id"], "start_s": 1.0, "end_s": 4.5,
                                           "force": True})          # saved anyway when you insist
    assert part["status"] == "kept" and part["why"].startswith("Added by you")
    assert call(base, "/api/segment/add", {"parent_id": parent["id"], "start_s": 2, "end_s": 2.2})["error"]
    parts = call(base, f"/api/clip/{parent['clip_id']}/parts")
    assert [p["id"] for p in parts] == [part["id"]]
    # only parts you added can be deleted
    assert call(base, f"/api/segment/{parent['id']}/delete", {})["error"]

    rot = call(base, f"/api/clip/{parent['clip_id']}/rotation", {"rotation": 180})
    assert rot["rotation_user"] == 180
    assert call(base, f"/api/clip/{parent['clip_id']}/rotation", {"rotation": 45})["error"]

    r = call(base, "/api/export", {"trip": "Drive"})
    assert r["segments"] == 2 and r["rotated"] == 2
    otio_text = open(r["timeline"]).read()
    assert "ROTATE 180" in otio_text and "[rotate 180]" in otio_text
    manifest = json.loads(open(r["timeline"].replace("_rough_cut.otio", "_manifest.json")).read())
    assert {m["rotation"] for m in manifest} == {180}

    from hlf import export
    con = db.connect(home)
    trip = db.get_trip(con, "Drive")
    out = tmp_path / "clips"
    assert export.lossless_clips(con, trip, out, log=print) == 2
    f = sorted(out.glob("*.mp4"))[0]
    assert orient.file_rotation(str(f)) in (180, -180 % 360)

    # back to automatic, then delete the added part
    assert call(base, f"/api/clip/{parent['clip_id']}/rotation", {"rotation": None})["rotation_user"] is None
    assert call(base, f"/api/segment/{part['id']}/delete", {})["ok"]
    assert call(base, f"/api/clip/{parent['clip_id']}/parts") == []
    acts = [r[0] for r in con.execute("SELECT action FROM decisions")]
    assert {"segment_add", "clip_rotation", "segment_delete"} <= set(acts)


@needs_ffmpeg
def test_older_database_gets_new_columns(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    con = sqlite3.connect(home / "index.db")
    con.executescript("CREATE TABLE clips (id INTEGER PRIMARY KEY, trip_id INTEGER, name TEXT, camera TEXT,"
                      " duration REAL, creation_time TEXT, has_gpmf INTEGER, has_audio INTEGER,"
                      " bucket TEXT DEFAULT 'pending', bucket_reason TEXT, dead_spans TEXT DEFAULT '[]',"
                      " hilights TEXT DEFAULT '[]');"
                      "INSERT INTO clips(trip_id, name) VALUES (1, 'old');")
    con.commit()
    con2 = db.connect(home)
    row = con2.execute("SELECT * FROM clips").fetchone()
    assert row["name"] == "old" and row["rotation_auto"] == 0 and row["rotation_user"] is None
    assert row["rescued_at"] is None
    assert db.rotation(row) == 0


@needs_ffmpeg
def test_rescued_clips_review(review):
    home, base = review
    junk = [r for r in call(base, "/api/triage?trip=Drive") if r["bucket"] == "suggested_reject"]
    assert junk
    cid = junk[0]["id"]
    assert call(base, "/api/rescued?trip=Drive") == []
    call(base, f"/api/clip/{cid}/bucket", {"bucket": "candidate_confirmed"})
    rows = call(base, "/api/rescued?trip=Drive")
    assert [r["clip_id"] for r in rows] == [cid]
    r = rows[0]
    assert r["rescue"] and r["status"] == "proposed" and r["start_s"] == 0 and r["end_s"] == r["clip_duration"]
    assert r["rescued_at"] and r["why"].startswith("Rescued from junk")

    kept = call(base, f"/api/clip/{cid}/keep", {"start_s": 2, "end_s": 6})
    assert kept["status"] == "kept" and kept["why"].startswith("Added by you")
    assert call(base, f"/api/clip/{cid}/keep", {"start_s": 4, "end_s": 8})["overlap"] == [[2.0, 6.0]]
    assert call(base, f"/api/clip/{cid}/keep", {"start_s": 4, "end_s": 8, "force": True})["status"] == "kept"
    r = call(base, "/api/rescued?trip=Drive")[0]
    assert r["status"] == "kept" and r["kept_count"] == 2
    assert len(call(base, f"/api/clip/{cid}/parts")) == 2
    assert call(base, "/api/export", {"trip": "Drive"})["segments"] == 2

    # send it back to junk and drop its parts: it stays listed as "back in junk"
    call(base, f"/api/clip/{cid}/bucket", {"bucket": "rejected", "drop_parts": True})
    r = call(base, "/api/rescued?trip=Drive")[0]
    assert r["status"] == "back" and r["kept_count"] == 0
    assert "No kept segments" in call(base, "/api/export", {"trip": "Drive"})["error"]


@needs_ffmpeg
def test_rescued_clip_picks_are_labelled(review):
    home, base = review
    con = sqlite3.connect(home / "index.db")
    name = "20261005_120000"   # the busy clip: it gets picks
    con.execute("UPDATE clips SET bucket='candidate_confirmed' WHERE name=?", (name,))
    con.commit()
    main(["--home", str(home), "score", "--trip", "Drive"])
    whys = [w for (w,) in con.execute("SELECT s.why FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.name=?", (name,))]
    assert whys and all(w.startswith("rescued · ") for w in whys)
