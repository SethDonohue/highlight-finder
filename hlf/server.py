"""Local review server. Standard library only.

`hlf serve` binds to this Mac only. `hlf serve --lan` lets your phone on the
same Wi-Fi review too; it then requires the one-time link it prints.
"""
from __future__ import annotations

import json
import time
import mimetypes
import re
import secrets
import socket
import threading
import urllib.parse
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from . import config, content, db, export, review

WEB = Path(__file__).parent / "web"


def _lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class App:
    def __init__(self, home: Path, token: str | None):
        self.home = home
        self.token = token
        self.lock = threading.Lock()
        self.models = None          # the picture and sound add-on's models, loaded on the first search

    def ai_models(self):
        if self.models is None:
            self.models = content.Models(log=lambda *_: None)
        return self.models

    def con(self):
        return db.connect(self.home)


SEG_COLS = ("s.*, c.name clip_name, c.camera, c.duration clip_duration, c.creation_time, c.has_audio, "
            "c.rotation_auto, c.rotation_user, c.rotation_why")
USER_PART = "Added by you"


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = "HighlightFinder"

        def log_message(self, *a):  # quiet
            pass

        # ------------------------------------------------------------ helpers
        def _authed(self, q) -> bool:
            if not app.token:
                return True
            if q.get("t", [None])[0] == app.token:
                return True
            c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            return "hlf" in c and c["hlf"].value == app.token

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _file(self, path: Path, ctype=None):
            if not path.exists():
                return self._json({"error": "not found"}, 404)
            size = path.stat().st_size
            ctype = ctype or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            if rng:
                m = re.match(r"bytes=(\d*)-(\d*)", rng)
                if m:
                    if m.group(1):
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else size - 1
                    elif m.group(2):
                        start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            with path.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                try:
                    while left > 0:
                        chunk = f.read(min(1 << 16, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        # ------------------------------------------------------------ GET
        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if not self._authed(q):
                return self._json({"error": "open the link printed by `hlf serve`"}, 403)
            p = u.path
            if p in ("/", "/index.html"):
                body = (WEB / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if app.token:
                    self.send_header("Set-Cookie", f"hlf={app.token}; Path=/; SameSite=Strict; HttpOnly")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            m = re.match(r"^/media/proxy/(\d+)\.mp4$", p)
            if m:
                return self._file(app.home / "proxies" / f"{m.group(1)}.mp4", "video/mp4")
            m = re.match(r"^/media/frame/(\d+)/(\d+)\.jpg$", p)
            if m:
                return self._file(app.home / "frames" / m.group(1) / f"{int(m.group(2)):05d}.jpg", "image/jpeg")
            con = app.con()
            try:
                if p == "/api/trips":
                    rows = con.execute(
                        "SELECT t.name, t.profile, "
                        "(SELECT COUNT(*) FROM clips c WHERE c.trip_id=t.id) clips, "
                        "(SELECT COALESCE(SUM(duration),0) FROM clips c WHERE c.trip_id=t.id) seconds, "
                        "(SELECT COUNT(*) FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.trip_id=t.id) segments, "
                        "(SELECT COUNT(*) FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.trip_id=t.id AND s.status='kept') kept, "
                        "(SELECT COUNT(*) FROM clips c WHERE c.trip_id=t.id AND c.bucket='suggested_reject') junk "
                        "FROM trips t ORDER BY t.created_at DESC").fetchall()
                    out = []
                    for r in rows:
                        d = dict(r)
                        d["activities"] = config.label(d["profile"])
                        out.append(d)
                    return self._json(out)
                if p == "/api/segments":
                    trip = db.get_trip(con, q["trip"][0])
                    status = q.get("status", ["all"])[0]
                    sql = (f"SELECT {SEG_COLS} "
                           "FROM segments s JOIN clips c ON c.id=s.clip_id WHERE c.trip_id=? "
                           "AND c.bucket NOT IN ('rejected','suggested_reject')")
                    args = [trip["id"]]
                    if status != "all":
                        sql += " AND s.status=?"
                        args.append(status)
                    if q.get("featured", ["0"])[0] == "1":
                        sql += " AND s.featured=1"
                    settings = config.load(app.home)
                    rows = review.decorate([dict(r) for r in con.execute(sql, args).fetchall()], app.home, settings)
                    if q.get("only", [""])[0] == "strong":
                        rows = [r for r in rows if r["strength"] == "strong"]
                    chap = review.chapters(con, app.home, trip["id"], settings)
                    for r in rows:
                        ch = chap.get(r["clip_id"], {})
                        r["chapter"], r["chapter_label"], r["t"] = ch.get("chapter"), ch.get("label"), ch.get("t")
                    return self._json(review.order(rows, q.get("order", ["best"])[0],
                                                   settings["review"].get("opinion_weight", 0.02)))
                if p == "/api/review-settings":
                    st = config.load(app.home)
                    return self._json({**st["review"], "abs_bar": st["absolute"]["bar"], "reasons": review.REJECT_REASONS})
                if p == "/api/ai":
                    st = config.load(app.home)
                    trip = db.get_trip(con, q["trip"][0]) if q.get("trip") else None
                    clips = con.execute("SELECT id FROM clips WHERE trip_id=?", (trip["id"],)).fetchall() if trip else []
                    return self._json({"installed": content.available(), "enabled": content.enabled(st),
                                       "clips": len(clips),
                                       "ready": sum(content.is_current(con, c["id"]) for c in clips)})
                if p == "/api/search":
                    st = config.load(app.home)
                    if not content.enabled(st):
                        return self._json({"error": "Search needs the picture and sound add-on: run `hlf ai install`, "
                                                    "then Continue a trip.", "setup": True}, 400)
                    trip = db.get_trip(con, q["trip"][0])
                    text = (q.get("q", [""])[0] or "").strip()[:200]
                    kind = "aud" if q.get("kind", ["picture"])[0] == "sound" else "img"
                    if not text:
                        return self._json([])
                    lib = content.Phrases(app.home, app.ai_models)
                    try:
                        vec = lib.get(kind, [f"a photo of {text}" if kind == "img" else text])[0]
                    except Exception as e:
                        return self._json({"error": f"The add-on couldn't load its models: {e}"}, 500)
                    clips = con.execute("SELECT * FROM clips WHERE trip_id=? AND bucket!='rejected'",
                                        (trip["id"],)).fetchall()
                    by_id = {c["id"]: c for c in clips}
                    out = []
                    for h in content.search(app.home, clips, vec, kind):
                        c, t = by_id[h["clip_id"]], h["t"]
                        a, b = max(0.0, t - 3.0), min(c["duration"], t + 5.0)
                        pick = con.execute("SELECT id, status FROM segments WHERE clip_id=? AND start_s < ? AND end_s > ? "
                                           "ORDER BY status='kept' DESC LIMIT 1", (c["id"], b, a)).fetchone()
                        out.append({"id": f"f{c['id']}_{t}", "found": True, "clip_id": c["id"], "clip_name": c["name"],
                                    "camera": c["camera"], "clip_duration": c["duration"], "has_audio": c["has_audio"],
                                    "rotation_auto": c["rotation_auto"], "rotation_user": c["rotation_user"],
                                    "rotation_why": c["rotation_why"], "creation_time": c["creation_time"],
                                    "start_s": a, "end_s": b, "peak_s": t + 0.5, "score": h["sim"], "status": "proposed",
                                    "why": f"{'Sounds' if kind == 'aud' else 'Looks'} like “{text}”",
                                    "in_pick": dict(pick) if pick else None})
                    return self._json(out)
                if p == "/api/rescued":
                    trip = db.get_trip(con, q["trip"][0])
                    return self._json(rescued(con, trip["id"]))
                if p == "/api/triage":
                    trip = db.get_trip(con, q["trip"][0])
                    rows = con.execute("SELECT id, name, duration, camera, bucket, bucket_reason FROM clips "
                                       "WHERE trip_id=? AND bucket IN ('suggested_reject','rejected') "
                                       "ORDER BY bucket DESC, name", (trip["id"],)).fetchall()
                    out = []
                    for r in rows:
                        n = len(list((app.home / "frames" / str(r["id"])).glob("*.jpg")))
                        picks = sorted({1 + int(i * max(n - 1, 0) / 5) for i in range(6)}) if n else []
                        out.append({**dict(r), "thumbs": [f"/media/frame/{r['id']}/{k}.jpg" for k in picks]})
                    return self._json(out)
                m = re.match(r"^/api/clip/(\d+)/lanes$", p)
                if m:
                    return self._json(lanes(app.home, int(m.group(1))))
                m = re.match(r"^/api/clip/(\d+)/strip$", p)
                if m:   # stills across the whole video plus every pick on it, for the filmstrip
                    cid = int(m.group(1))
                    clip = con.execute("SELECT duration FROM clips WHERE id=?", (cid,)).fetchone()
                    if not clip:
                        return self._json({"error": "no such clip"}, 404)
                    n = len(list((app.home / "frames" / str(cid)).glob("*.jpg")))
                    picks = [dict(r) for r in con.execute(
                        "SELECT id, start_s, end_s, status, strength FROM segments WHERE clip_id=? ORDER BY start_s",
                        (cid,)).fetchall()]
                    return self._json({"frames": n, "duration": clip["duration"], "picks": picks})
                m = re.match(r"^/api/clip/(\d+)/parts$", p)
                if m:
                    rows = con.execute(f"SELECT {SEG_COLS} FROM segments s JOIN clips c ON c.id=s.clip_id "
                                       "WHERE s.clip_id=? AND s.why LIKE ? ORDER BY s.start_s",
                                       (int(m.group(1)), USER_PART + "%")).fetchall()
                    return self._json([dict(r) for r in rows])
                return self._json({"error": "not found"}, 404)
            finally:
                con.close()

        # ------------------------------------------------------------ POST
        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if not self._authed(q):
                return self._json({"error": "forbidden"}, 403)
            data = self._body()
            con = app.con()
            try:
                with app.lock:
                    m = re.match(r"^/api/segment/(\d+)$", u.path)
                    if m:
                        sid = int(m.group(1))
                        seg = con.execute("SELECT s.*, c.duration FROM segments s JOIN clips c ON c.id=s.clip_id "
                                          "WHERE s.id=?", (sid,)).fetchone()
                        if not seg:
                            return self._json({"error": "no such segment"}, 404)
                        upd = {}
                        if data.get("status") in ("kept", "rejected", "proposed"):
                            upd["status"] = data["status"]
                        if "start_s" in data:
                            upd["start_s"] = round(max(0.0, float(data["start_s"])), 2)
                        if "end_s" in data:
                            upd["end_s"] = round(min(seg["duration"], float(data["end_s"])), 2)
                        for k in ("rating", "note", "caption"):
                            if k in data:
                                upd[k] = data[k]
                        if "tags" in data:
                            upd["tags"] = json.dumps(data["tags"])
                        if "reject_reason" in data:
                            if data["reject_reason"] not in (None, *review.REJECT_REASONS):
                                return self._json({"error": "unknown reason"}, 400)
                            upd["reject_reason"] = data["reject_reason"]
                        if upd.get("status") in ("kept", "proposed"):
                            upd["reject_reason"] = None
                        if upd:
                            con.execute(f"UPDATE segments SET {', '.join(k + '=?' for k in upd)} WHERE id=?",
                                        (*upd.values(), sid))
                            db.log_decision(con, "segment_update", segment_id=sid, payload={
                                **upd, "before": {k: seg[k] for k in ("status", "start_s", "end_s", "rating")}})
                            con.commit()
                        return self._json(dict(con.execute("SELECT * FROM segments WHERE id=?", (sid,)).fetchone()))
                    if u.path == "/api/segments/bulk":   # e.g. reject the rest of a chapter; only untouched picks
                        status = data.get("status")
                        reason = data.get("reject_reason")
                        if status not in ("kept", "rejected") or reason not in (None, *review.REJECT_REASONS):
                            return self._json({"error": "bad request"}, 400)
                        done = []
                        for sid in data.get("ids", []):
                            hit = con.execute("UPDATE segments SET status=?, reject_reason=? WHERE id=? AND status='proposed'",
                                              (status, reason if status == "rejected" else None, int(sid))).rowcount
                            if hit:
                                done.append(int(sid))
                                db.log_decision(con, "segment_update", segment_id=int(sid),
                                                payload={"status": status, "reject_reason": reason, "bulk": True,
                                                         "before": {"status": "proposed"}})
                        con.commit()
                        return self._json({"updated": done})
                    if u.path == "/api/segment/add":
                        parent = con.execute(f"SELECT {SEG_COLS} FROM segments s JOIN clips c ON c.id=s.clip_id "
                                             "WHERE s.id=?", (int(data["parent_id"]),)).fetchone()
                        if not parent:
                            return self._json({"error": "no such segment"}, 404)
                        a = round(max(0.0, float(data["start_s"])), 2)
                        b = round(min(parent["clip_duration"], float(data["end_s"])), 2)
                        if b - a < 0.5:
                            return self._json({"error": "a part needs at least half a second"}, 400)
                        hits = con.execute("SELECT start_s, end_s FROM segments WHERE clip_id=? AND status!='rejected' "
                                           "AND start_s < ? AND end_s > ? ORDER BY start_s",
                                           (parent["clip_id"], b, a)).fetchall()
                        if hits and not data.get("force"):
                            return self._json({"overlap": [[h["start_s"], h["end_s"]] for h in hits],
                                               "error": "overlaps another pick"}, 409)
                        cur = con.execute(
                            "INSERT INTO segments(clip_id, start_s, end_s, score, why, featured, status, created_at)"
                            " VALUES (?,?,?,?,?,0,'kept',?)",
                            (parent["clip_id"], a, b, parent["score"], f"{USER_PART} (from {parent['clip_name']})",
                             time.time()))
                        db.log_decision(con, "segment_add", segment_id=cur.lastrowid, clip_id=parent["clip_id"],
                                        payload={"start_s": a, "end_s": b, "parent": parent["id"]})
                        con.commit()
                        return self._json(dict(con.execute(
                            f"SELECT {SEG_COLS} FROM segments s JOIN clips c ON c.id=s.clip_id WHERE s.id=?",
                            (cur.lastrowid,)).fetchone()))
                    m = re.match(r"^/api/clip/(\d+)/keep$", u.path)
                    if m:   # keep a range of a clip that has no pick to hang it on (a rescued clip)
                        cid = int(m.group(1))
                        clip = con.execute("SELECT * FROM clips WHERE id=?", (cid,)).fetchone()
                        if not clip:
                            return self._json({"error": "no such clip"}, 404)
                        a = round(max(0.0, float(data["start_s"])), 2)
                        b = round(min(clip["duration"], float(data["end_s"])), 2)
                        if b - a < 0.5:
                            return self._json({"error": "a part needs at least half a second"}, 400)
                        hits = con.execute("SELECT start_s, end_s FROM segments WHERE clip_id=? AND status!='rejected' "
                                           "AND start_s < ? AND end_s > ? ORDER BY start_s", (cid, b, a)).fetchall()
                        if hits and not data.get("force"):
                            return self._json({"overlap": [[h["start_s"], h["end_s"]] for h in hits],
                                               "error": "overlaps another pick"}, 409)
                        label = str(data.get("label") or "rescued from junk")[:120]
                        cur = con.execute(
                            "INSERT INTO segments(clip_id, start_s, end_s, score, why, featured, status, created_at)"
                            " VALUES (?,?,?,0,?,0,'kept',?)", (cid, a, b, f"{USER_PART} ({label})", time.time()))
                        db.log_decision(con, "search_keep" if data.get("label") else "rescued_keep",
                                        segment_id=cur.lastrowid, clip_id=cid,
                                        payload={"start_s": a, "end_s": b, "label": label})
                        con.commit()
                        return self._json(dict(con.execute(
                            f"SELECT {SEG_COLS} FROM segments s JOIN clips c ON c.id=s.clip_id WHERE s.id=?",
                            (cur.lastrowid,)).fetchone()))
                    m = re.match(r"^/api/segment/(\d+)/delete$", u.path)
                    if m:
                        seg = con.execute("SELECT * FROM segments WHERE id=?", (int(m.group(1)),)).fetchone()
                        if not seg or not (seg["why"] or "").startswith(USER_PART):
                            return self._json({"error": "only parts you added can be deleted"}, 400)
                        con.execute("DELETE FROM segments WHERE id=?", (seg["id"],))
                        db.log_decision(con, "segment_delete", segment_id=seg["id"], clip_id=seg["clip_id"],
                                        payload={"start_s": seg["start_s"], "end_s": seg["end_s"]})
                        con.commit()
                        return self._json({"ok": True})
                    m = re.match(r"^/api/clip/(\d+)/rotation$", u.path)
                    if m:
                        cid = int(m.group(1))
                        rot = data.get("rotation")
                        if rot is not None and int(rot) % 90:
                            return self._json({"error": "rotation must be 0, 90, 180 or 270"}, 400)
                        rot = None if rot is None else int(rot) % 360
                        con.execute("UPDATE clips SET rotation_user=? WHERE id=?", (rot, cid))
                        db.log_decision(con, "clip_rotation", clip_id=cid, payload={"rotation": rot})
                        con.commit()
                        return self._json(dict(con.execute(
                            "SELECT id, rotation_auto, rotation_user, rotation_why FROM clips WHERE id=?",
                            (cid,)).fetchone()))
                    m = re.match(r"^/api/clip/(\d+)/bucket$", u.path)
                    if m:
                        cid = int(m.group(1))
                        b = data.get("bucket")
                        if b not in ("rejected", "candidate_confirmed", "suggested_reject"):
                            return self._json({"error": "bad bucket"}, 400)
                        con.execute("UPDATE clips SET bucket=?, rescued_at=CASE WHEN ?='candidate_confirmed' "
                                    "THEN ? ELSE rescued_at END WHERE id=?", (b, b, time.time(), cid))
                        dropped = 0
                        if b == "rejected" and data.get("drop_parts"):   # sent back to junk: its kept parts go too
                            dropped = con.execute("UPDATE segments SET status='rejected' WHERE clip_id=? "
                                                  "AND status='kept'", (cid,)).rowcount
                        db.log_decision(con, "clip_bucket", clip_id=cid, payload={"bucket": b, "dropped_parts": dropped})
                        con.commit()
                        return self._json({"ok": True})
                    if u.path == "/api/export":
                        trip = db.get_trip(con, data["trip"])
                        out = app.home / "exports" / trip["name"].replace(" ", "_")
                        return self._json(export.rough_cut(con, trip, out))
                return self._json({"error": "not found"}, 404)
            except SystemExit as e:
                return self._json({"error": str(e)}, 400)
            finally:
                con.close()

    return H


def rescued(con, trip_id: int) -> list[dict]:
    """Clips the owner marked "not junk" (and ones sent back to junk afterwards), newest first, shaped like
    picks covering the whole clip so the review player can show them."""
    rows = con.execute(
        "SELECT c.id clip_id, c.name clip_name, c.camera, c.duration clip_duration, c.has_audio, c.rotation_auto, "
        "c.rotation_user, c.rotation_why, c.bucket, c.bucket_reason, c.rescued_at, "
        "(SELECT COUNT(*) FROM segments s WHERE s.clip_id=c.id AND s.status='kept') kept_count "
        "FROM clips c WHERE c.trip_id=? AND (c.bucket='candidate_confirmed' OR "
        "(c.bucket='rejected' AND c.rescued_at IS NOT NULL)) ORDER BY c.rescued_at DESC, c.name", (trip_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.update(id=f"r{r['clip_id']}", rescue=True, start_s=0.0, end_s=r["clip_duration"], score=0,
                 why="Rescued from junk" + (f" (was: {r['bucket_reason']})" if r["bucket_reason"] else ""),
                 status="back" if r["bucket"] == "rejected" else ("kept" if r["kept_count"] else "proposed"))
        out.append(d)
    return out


LANE_KEYS = ("tel_accel_dev", "tel_speed", "motion", "audio_peak", "sharpness")


def lanes(home: Path, cid: int) -> dict:
    """Lines for the review chart, each scaled 0..1 for this clip. Lines with no data are left out
    (phones have no GoPro sensors). `score` is what the pick was judged on; `bar` is where a pick starts."""
    f = home / "signals" / f"{cid}.npz"
    if not f.exists():
        return {"lanes": {}}
    z = np.load(f)
    out = {}

    def norm(a):
        a = np.asarray(a, dtype=float)
        if not np.isfinite(a).any():
            return None
        a = np.nan_to_num(a)
        mx = float(np.max(np.abs(a))) or 1.0
        return [round(float(x) / mx, 3) for x in a]

    for k in LANE_KEYS:
        if k in z.files and (v := norm(z[k])) is not None:
            out[k] = v
    if all(k in z.files for k in ("colorful", "contrast", "open")):
        parts = []
        for k in ("colorful", "contrast", "open"):
            a = np.nan_to_num(z[k].astype(float))
            parts.append(a / (float(a.max()) or 1.0))
        out["scenery"] = [round(float(x), 3) for x in np.mean(parts, axis=0)]
    res = {"lanes": out}
    sf = home / "scores" / f"{cid}.npz"
    if sf.exists():
        sc = np.load(sf)
        S = np.nan_to_num(sc["score"].astype(float))
        top = max(float(S.max()), float(sc["bar"]) * 1.25) or 1.0
        out["score"] = [round(float(x) / top, 3) for x in S]
        res["bar"] = round(float(sc["bar"]) / top, 3)
        res["activity"] = str(sc["activity"])
    return res


def serve(home: Path, port: int = 8765, lan: bool = False) -> None:
    token = secrets.token_urlsafe(9) if lan else None
    app = App(home, token)
    host = "0.0.0.0" if lan else "127.0.0.1"
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"Review UI: http://127.0.0.1:{port}/" + (f"?t={token}" if token else ""))
    if lan:
        print(f"On your phone (same Wi-Fi): http://{_lan_ip()}:{port}/?t={token}")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
