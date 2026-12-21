"""Helpers for the review page: strong/maybe labels, each pick's best second, and chapters
(picks grouped by day and place so a trip reads as a story)."""
from __future__ import annotations

import datetime as dt
import math
import re
from pathlib import Path

import numpy as np

REJECT_REASONS = {
    "boring": "Boring",
    "shaky": "Shaky",
    "duplicate": "Duplicate",
    "framing": "Bad framing",
    "wrong_activity": "Wrong activity",
}
_NAME_TIME = re.compile(r"(\d{8})_(\d{6})")


def clip_time(clip) -> dt.datetime | None:
    """When the clip started, in the camera's local time. Phone file names carry local time
    (their creation_time is UTC); GoPro's creation_time is already the camera's clock."""
    m = _NAME_TIME.search(clip["name"] or "")
    if m:
        try:
            return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    ct = (clip["creation_time"] or "").strip()
    if ct:
        try:
            return dt.datetime.fromisoformat(ct.replace("Z", "").split("+")[0][:26])
        except ValueError:
            return None
    return None


def _km(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _gps(home: Path, cid: int):
    """(first position, last position, median altitude) from GoPro GPS, or Nones."""
    p = home / "telemetry" / f"{cid}.npz"
    if not p.exists():
        return None, None, None
    try:
        z = np.load(p)
    except Exception:
        return None, None, None
    alt = None
    if "altitude" in z.files and np.isfinite(z["altitude"]).any():
        alt = float(np.nanmedian(z["altitude"]))
    if "lat" not in z.files or "lon" not in z.files:
        return None, None, alt
    ok = np.isfinite(z["lat"]) & np.isfinite(z["lon"])
    if not ok.any():
        return None, None, alt
    idx = np.flatnonzero(ok)
    first = (float(z["lat"][idx[0]]), float(z["lon"][idx[0]]))
    last = (float(z["lat"][idx[-1]]), float(z["lon"][idx[-1]]))
    return first, last, alt


def chapters(con, home: Path, trip_id: int, settings) -> dict:
    """clip_id -> {"chapter": n, "label": "Day 1 · Sat 5 Oct · 10:10–11:40 · ~1,520 m"}.
    A new chapter starts on a new day, after a long gap, or after moving a long way (GoPro GPS)."""
    rv = settings["review"]
    clips = con.execute("SELECT id, name, creation_time, duration FROM clips WHERE trip_id=?", (trip_id,)).fetchall()
    timed = [(clip_time(c), c) for c in clips]
    timed.sort(key=lambda tc: (tc[0] is None, tc[0] or dt.datetime.min, tc[1]["name"]))
    groups: list[list] = []
    prev = None
    for t, c in timed:
        first, last, alt = _gps(home, c["id"])
        info = {"clip": c, "t": t, "end": t + dt.timedelta(seconds=c["duration"] or 0) if t else None,
                "first": first, "last": last, "alt": alt}
        new = prev is None
        if prev is not None:
            if t is None or prev["t"] is None:
                new = (t is None) != (prev["t"] is None)
            elif t.date() != prev["t"].date():
                new = True
            elif (t - prev["end"]).total_seconds() > rv["chapter_gap_min"] * 60:
                new = True
            elif first and prev["last"] and _km(prev["last"], first) > rv["chapter_move_km"]:
                new = True
        if new:
            groups.append([])
        groups[-1].append(info)
        prev = info
    out = {}
    days: list = []
    for n, g in enumerate(groups):
        t0, t1 = g[0]["t"], g[-1]["end"]
        if t0 is None:
            label = "Videos without a time"
        else:
            if t0.date() not in days:
                days.append(t0.date())
            span = t0.strftime('%H:%M') + ("" if t1.strftime('%H:%M') == t0.strftime('%H:%M') else "–" + t1.strftime('%H:%M'))
            label = f"Day {days.index(t0.date()) + 1} · {t0.strftime('%a')} {t0.day} {t0.strftime('%b')} · {span}"
            alts = [i["alt"] for i in g if i["alt"] is not None]
            if alts:
                label += f" · ~{round(float(np.median(alts)), -1):,.0f} m"
        for i in g:
            out[i["clip"]["id"]] = {"chapter": n, "label": label,
                                    "t": i["t"].isoformat() if i["t"] else None}
    return out


def _scores(home: Path, cid: int, cache: dict):
    if cid not in cache:
        p = home / "scores" / f"{cid}.npz"
        try:
            cache[cid] = np.load(p)["score"] if p.exists() else None
        except Exception:
            cache[cid] = None
    return cache[cid]


def decorate(rows: list[dict], home: Path, settings) -> list[dict]:
    """Fill strength and peak_s for picks scored before v0.4.0 (same rules as the scorer)."""
    share = settings["review"]["strong_share"]
    missing = [r for r in rows if not r.get("strength")]
    by_day: dict = {}
    for r in missing:
        by_day.setdefault((r.get("creation_time") or "")[:10], []).append(r)
    for items in by_day.values():
        items.sort(key=lambda r: -(r.get("score") or 0))
        n_strong = math.ceil(len(items) * share)
        for k, r in enumerate(items):
            event = any(w in (r.get("why") or "") for w in ("HiLight", "airtime"))
            r["strength"] = "strong" if k < n_strong or event else "maybe"
    cache: dict = {}
    for r in rows:
        if r.get("peak_s") is None:
            sc = _scores(home, r["clip_id"], cache)
            a, b = int(r["start_s"]), max(int(r["start_s"]) + 1, int(math.ceil(r["end_s"])))
            if sc is not None and a < len(sc):
                r["peak_s"] = a + int(np.argmax(sc[a:b])) + 0.5
            else:
                r["peak_s"] = round((r["start_s"] + r["end_s"]) / 2, 2)
    return rows


def order(rows: list[dict], how: str, opinion_weight: float = 0.02) -> list[dict]:
    if how == "story":
        return sorted(rows, key=lambda r: (r.get("chapter", 1e9), r.get("t") or "~", r.get("clip_name") or "",
                                           r["start_s"]))

    def nudged(r):   # a second opinion (1-10) breaks near-ties; 5.5 is neutral
        v = r.get("vlm_rating")
        return (r.get("score") or 0) + (opinion_weight * (v - 5.5) if v is not None else 0.0)
    return sorted(rows, key=lambda r: (r.get("strength") != "strong", -nudged(r)))
