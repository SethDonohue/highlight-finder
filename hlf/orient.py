"""Find upside-down clips.

Three clues, strongest first:
1. The file says how to rotate it (phones and some GoPros write this). Players, ffmpeg and Resolve
   already apply it, so nothing more is needed.
2. GoPro gravity: which way the accelerometer feels "down". Clips whose gravity points the opposite way
   from the trip's upright clips were filmed with the camera flipped. Which way is upright is learned
   from clips where the sky is clearly at the top.
3. Sky at the bottom of the frame and ground at the top.

Only 180 degrees is detected; 90/270 (and any wrong guess) are fixed with the rotate button in review.
The owner's choice is stored separately and always wins.
"""
from __future__ import annotations

import json
import subprocess
from collections import Counter

import numpy as np

from . import db


def file_rotation(path: str) -> int:
    """Rotation the file itself asks for (0 if none or unknown)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream_side_data=rotation:stream_tags=rotate", "-of", "json", path],
                           capture_output=True, text=True, timeout=30)
        st = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0
    for sd in st.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(round(float(sd["rotation"]))) % 360
    try:
        return int(st.get("tags", {}).get("rotate", 0)) % 360
    except ValueError:
        return 0


def sky_verdict(sig) -> int:
    """+1 sky clearly at the top, -1 clearly at the bottom, 0 can't tell."""
    if "open" not in sig or "open_bottom" not in sig:
        return 0
    top, bot = np.nanmedian(sig["open"]), np.nanmedian(sig["open_bottom"])
    if not (np.isfinite(top) and np.isfinite(bot)):
        return 0
    if top >= 0.2 and top > bot + 0.15:
        return 1
    if bot >= 0.2 and bot > top + 0.15:
        return -1
    return 0


def gravity(sig):
    """(axis, sign) of gravity in the camera's own axes, or None if the camera wasn't held steady
    enough to tell (pointing straight up or down, or tumbling)."""
    if "tel_grav0" not in sig:
        return None
    g = np.array([np.nanmedian(sig.get(f"tel_grav{k}", np.array([np.nan]))) for k in range(3)])
    if not np.isfinite(g).all():
        return None
    k = int(np.argmax(np.abs(g)))
    if abs(g[k]) < 6.0 or abs(g[k]) < 2 * np.sort(np.abs(g))[-2]:
        return None
    return k, int(np.sign(g[k]))


def detect(con, clips, sigs) -> dict:
    """Set rotation_auto/rotation_why for these clips. Returns {clip_id: degrees} for flipped ones."""
    info = {}
    for c in clips:
        s = sigs.get(c["id"])
        if s is None:
            continue
        first = db.clip_files(con, c["id"])
        rot_file = file_rotation(first[0]["path"]) if first else 0
        info[c["id"]] = {"file": rot_file, "sky": sky_verdict(s), "grav": gravity(s)}

    # learn which gravity direction is upright on this trip
    grav = [v["grav"] for v in info.values() if v["grav"] and not v["file"]]
    upright = None
    if grav:
        axis = Counter(a for a, _ in grav).most_common(1)[0][0]
        vote = sum(v["sky"] * v["grav"][1] for v in info.values()
                   if v["grav"] and not v["file"] and v["grav"][0] == axis)
        if vote:
            upright = (axis, int(np.sign(vote)))
        else:
            signs = Counter(sg for a, sg in grav if a == axis).most_common()
            if len(signs) == 1 or signs[0][1] > signs[1][1]:
                upright = (axis, signs[0][0])

    flipped = {}
    for cid, v in info.items():
        rot, why = 0, None
        if v["file"]:
            why = f"the camera marked it rotated {v['file']}°; already applied"
        elif v["grav"] and upright and v["grav"][0] == upright[0] and v["grav"][1] != upright[1] and v["sky"] != 1:
            rot = 180
            why = "GoPro sensors say the camera was upside down" + (" and the sky is at the bottom" if v["sky"] == -1 else "")
        elif v["sky"] == -1 and not (v["grav"] and upright and v["grav"] == upright):
            rot = 180
            why = "the sky is at the bottom of the frame"
        con.execute("UPDATE clips SET rotation_auto=?, rotation_why=? WHERE id=?", (rot, why, cid))
        if rot:
            flipped[cid] = rot
    con.commit()
    return flipped
