"""Triage and highlight scoring (spec: "Scoring and segment selection").

Pass 1 sorts clips: suggested reject (accidental), dead stretches, candidates.
Pass 2 scores every second, normalized within the trip, then grows peaks
into segments with a "why" line. Re-scoring keeps your decisions: only
untouched proposals are replaced.
"""
from __future__ import annotations

import json
import time
import warnings
from pathlib import Path

import numpy as np
from PIL import Image

from . import config, content, db, orient


def _load_signals(home: Path, clip_id: int) -> dict | None:
    p = home / "signals" / f"{clip_id}.npz"
    if not p.exists():
        return None
    z = np.load(p)
    return {k: z[k].astype(float) for k in z.files}


class Ranker:
    """Percentile rank of a value within the whole trip (0..1)."""

    def __init__(self, arrays):
        parts = [a[np.isfinite(a)] for a in arrays if a is not None and a.size]
        vals = np.concatenate(parts) if parts else np.zeros(0)
        self.sorted = np.sort(vals)

    def __call__(self, a):
        if a is None:
            return None
        out = np.full(a.shape, np.nan)
        ok = np.isfinite(a)
        if self.sorted.size and ok.any():
            # tied values share the middle rank, so e.g. "no color at all" doesn't rank high
            lo = np.searchsorted(self.sorted, a[ok], side="left")
            hi = np.searchsorted(self.sorted, a[ok], side="right")
            out[ok] = (lo + hi) / 2 / self.sorted.size
        return out


def _runs(mask: np.ndarray):
    i, n = 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            yield i, j + 1
            i = j + 1
        else:
            i += 1


def _smooth(a, w):
    if w <= 1:
        return a
    k = np.ones(w) / w
    filled = np.nan_to_num(a, nan=0.0)
    return np.convolve(filled, k, mode="same")


def score_trip(con, home: Path, trip, settings, log=print) -> dict:
    with warnings.catch_warnings(), np.errstate(invalid="ignore", divide="ignore"):
        warnings.simplefilter("ignore", RuntimeWarning)
        return _score_trip(con, home, trip, settings, log)


def _score_trip(con, home: Path, trip, settings, log=print) -> dict:
    clips = con.execute("SELECT * FROM clips WHERE trip_id=?", (trip["id"],)).fetchall()
    sigs = {c["id"]: _load_signals(home, c["id"]) for c in clips}
    ready = [c for c in clips if sigs[c["id"]] is not None]
    if not ready:
        return {"scored": 0, "segments": 0}
    flipped = orient.detect(con, ready, sigs)
    phrases = _add_content(home, ready, sigs, trip, settings, log)
    clips = con.execute("SELECT * FROM clips WHERE trip_id=?", (trip["id"],)).fetchall()
    ready = [c for c in clips if sigs[c["id"]] is not None]
    for c in ready:  # "open view" means sky at the top of the picture as it should be shown
        sg_ = sigs[c["id"]]
        rot = db.rotation(c)
        if "open" in sg_:
            if rot == 180 and "open_bottom" in sg_:
                sg_["open_eff"] = sg_["open_bottom"]
            elif rot in (90, 270):
                sg_["open_eff"] = np.full(len(sg_["open"]), np.nan)
            else:
                sg_["open_eff"] = sg_["open"]

    def col(name):
        return [sigs[c["id"]].get(name) for c in ready]

    rk = {name: Ranker(col(name)) for name in
          ("motion", "sharpness", "audio_peak", "tel_accel_dev", "tel_gyro", "tel_speed",
           "colorful", "contrast", "open_eff", "novelty", "shake", "tel_rough", "tel_turn", "tel_altitude",
           "subject_motion", "content_margin", "sound_margin")}
    tr, dd, sg, bn = settings["triage"], settings["dead"], settings["segments"], settings["bonus"]
    acts = [a for a in config.activities(trip["profile"]) if a in settings["profiles"]] or ["mtb"]
    alt_vals = rk["tel_altitude"].sorted
    alt_varies = alt_vals.size > 0 and (alt_vals[-1] - alt_vals[0]) >= 50
    spd_vals = rk["tel_speed"].sorted
    top_speed = float(spd_vals[int(0.95 * (spd_vals.size - 1))]) if spd_vals.size else float("inf")

    per_clip = {}
    for c in ready:
        s = sigs[c["id"]]
        n = len(s["motion"])
        p = {
            "motion": rk["motion"](s["motion"]),
            "sharp": rk["sharpness"](s["sharpness"]),
            "audio": rk["audio_peak"](s.get("audio_peak")) if c["has_audio"] else np.zeros(n),
        }
        if "subject_motion" in s and np.isfinite(s["subject_motion"]).any():   # movement in the picture, not the camera
            p["subject"] = rk["subject_motion"](s["subject_motion"])
        if c["has_audio"] and "loudness_db" in s:
            p["audio"] = np.where(np.nan_to_num(s["loudness_db"], nan=-120) < -60, 0.0, p["audio"])  # silence
        if c["has_audio"] and "sound_margin" in s:   # add-on: named sounds (cheering, laughter) count more than loudness
            ev_snd = np.nan_to_num(rk["sound_margin"](s["sound_margin"]))
            p["audio"] = np.where(p["audio"] > 0, 0.7 * ev_snd + 0.3 * p["audio"], 0.0)
        if "content_margin" in s:
            p["content"] = np.nan_to_num(rk["content_margin"](s["content_margin"]))
        bright = s["brightness"]
        exposure_ok = np.where((bright > 25) & (bright < 235), 1.0, 0.3)
        p["look"] = np.nan_to_num(p["sharp"]) * exposure_ok
        if "colorful" in s:  # older signals (before v0.3.0) don't have these until topped up
            sc = np.nanmean(np.vstack([rk["colorful"](s["colorful"]), rk["contrast"](s["contrast"]),
                                       rk["open_eff"](s["open_eff"])]), axis=0)
            p["scenery"] = np.nan_to_num(sc) * exposure_ok
            p["novelty"] = np.nan_to_num(rk["novelty"](s["novelty"]), nan=0.5)
            p["steady"] = 1.0 - np.nan_to_num(rk["shake"](s["shake"]), nan=0.5)
        has_tel = "tel_accel_dev" in s and np.isfinite(s["tel_accel_dev"]).any()
        if has_tel:
            act = np.nanmean(np.vstack([rk["tel_accel_dev"](s["tel_accel_dev"]),
                                        rk["tel_gyro"](s["tel_gyro"])]), axis=0)
            air = np.clip(np.nan_to_num(s.get("tel_airtime", np.zeros(n))) / 0.5, 0, 1)
            spd = np.nan_to_num(rk["tel_speed"](s["tel_speed"])) if "tel_speed" in s else np.zeros(n)
            p["telemetry"] = np.clip(0.7 * np.maximum(np.nan_to_num(act), air) + 0.3 * spd, 0, 1)
            p["air"] = air
            p["act"] = np.nan_to_num(act)
            if "tel_rough" in s and np.isfinite(s["tel_rough"]).any():
                p["rough"] = np.nan_to_num(rk["tel_rough"](s["tel_rough"]))
            if "tel_turn" in s and np.isfinite(s["tel_turn"]).any():
                p["winding"] = _smooth(np.nan_to_num(rk["tel_turn"](s["tel_turn"])), 5)
            if "tel_speed" in s and np.isfinite(s["tel_speed"]).any():
                p["viewpoint"] = _viewpoint(s, rk["tel_altitude"], alt_varies)
        per_clip[c["id"]] = (s, p, has_tel)

    # ---------- pass 1: triage, dead stretches, a score per activity
    opinions: dict = {}   # second opinions on picks about to be replaced, to carry over to the same moments
    for r in con.execute("SELECT clip_id, start_s, end_s, vlm_rating, vlm_caption, caption FROM segments "
                         "WHERE status='proposed' AND vlm_rating IS NOT NULL AND clip_id IN "
                         "(SELECT id FROM clips WHERE trip_id=?)", (trip["id"],)):
        opinions.setdefault(r["clip_id"], []).append(r)
    con.execute("DELETE FROM segments WHERE status='proposed' AND clip_id IN "
                "(SELECT id FROM clips WHERE trip_id=?)", (trip["id"],))
    plans = {}
    flat: dict = {a: [] for a in acts}
    for c in ready:
        s, p, has_tel = per_clip[c["id"]]
        n = len(s["motion"])
        scenic = p.get("scenery", np.zeros(n)) >= tr.get("scenic_rank", 0.5)
        dark = s["brightness"] < tr["dark_brightness"]
        frozen = (s["motion"] < tr["freeze_motion"]) & ~scenic   # a still, scenic view isn't junk
        blurry = np.nan_to_num(p["sharp"], nan=1.0) < tr["blur_pct"]
        bad = dark | frozen | blurry
        reason = None
        if c["duration"] < tr["min_clip_s"]:
            reason = f"{c['duration']:.1f} s long"
        elif bad.mean() >= tr["bad_fraction"]:
            parts = {"dark/lens covered": dark.mean(), "no change on screen": frozen.mean(), "blurry": blurry.mean()}
            k = max(parts, key=parts.get)
            reason = f"{k} {parts[k] * 100:.0f}%"
        if c["bucket"] not in ("rejected", "candidate_confirmed"):
            bucket = "suggested_reject" if reason else "candidate"
            con.execute("UPDATE clips SET bucket=?, bucket_reason=? WHERE id=?", (bucket, reason, c["id"]))
        else:
            bucket = c["bucket"]
        if bucket in ("suggested_reject", "rejected"):
            continue

        # dead = nothing happening AND nothing worth looking at
        activity = np.nanmax(np.vstack([np.nan_to_num(p["motion"]), np.nan_to_num(p["audio"]),
                                        p.get("act", np.zeros(n)), p.get("scenery", np.zeros(n))]), axis=0)
        dead = activity < dd["activity_max"]
        spans = [[a, b] for a, b in _runs(dead) if b - a >= dd["min_run_s"]]
        con.execute("UPDATE clips SET dead_spans=? WHERE id=?", (json.dumps(spans), c["id"]))

        comp = {"telemetry": p.get("telemetry"),
                "visual_motion": np.nan_to_num(p["subject"] if "subject" in p else p["motion"]),
                "look": p["look"], "sound": np.nan_to_num(p["audio"]),
                **{k: p[k] for k in ("scenery", "novelty", "steady", "rough", "winding", "viewpoint", "content")
                   if k in p}}
        hl = json.loads(c["hilights"] or "[]")
        bonus = np.zeros(n)
        for h in hl:
            lo, hi = int(max(0, h - bn["hilight_window_s"])), int(min(n, h + bn["hilight_window_s"] + 1))
            bonus[lo:hi] = bn["hilight"]
        ev_set = settings["events"]
        evs = _events(s, ev_set, top_speed)
        for k, kind, _ in evs:
            w = int(ev_set["window_s"])
            bonus[max(0, k - w):k + w + 1] = np.maximum(bonus[max(0, k - w):k + w + 1],
                                                       ev_set["bonus"] * (0.5 if kind == "settle" else 1.0))
        by_act = {}
        absolute = {}
        for act_name in acts:
            weights = settings["profiles"][act_name]
            avail = {k: w for k, w in weights.items() if comp.get(k) is not None and w > 0}
            tot = sum(avail.values()) or 1.0
            contrib = {k: comp[k] * (w / tot) for k, w in avail.items()}
            S = sum(contrib.values()) if contrib else np.zeros(n)
            S = _smooth(S, int(sg["smooth_s"])) + bonus
            for a, b in spans:
                S[a:b] = 0.0
            by_act[act_name] = (S, contrib)
            absolute[act_name] = _absolute(s, p, weights, settings["absolute"], bool(c["has_audio"]))
            flat[act_name].append(S[S > 0])
        plans[c["id"]] = (by_act, bonus, s, p, evs, absolute)

    # each activity sets its own bar from its own best moments across the trip
    bars = {}
    for act_name, parts in flat.items():
        f = np.concatenate(parts) if parts else np.zeros(0)
        if f.size:
            bars[act_name] = (np.sort(f), np.percentile(f, sg["peak_pct"]), np.percentile(f, sg["grow_pct"]))
    if not bars:
        con.commit()
        return {"scored": len(ready), "segments": 0}

    # ---------- pass 2: judge each clip by the activity that fits it best, then grow segments
    decided = {}
    for r in con.execute("SELECT clip_id, start_s, end_s FROM segments WHERE status!='proposed' "
                         "AND clip_id IN (SELECT id FROM clips WHERE trip_id=?)", (trip["id"],)):
        decided.setdefault(r["clip_id"], []).append((r["start_s"], r["end_s"]))
    made = []
    judged: dict = {}
    clip_by_id = {c["id"]: c for c in ready}
    hl_of = {c["id"]: json.loads(c["hilights"] or "[]") for c in ready}
    for cid, (by_act, bonus, s, p, evs, absolute) in plans.items():
        best, best_q = None, -1.0
        for act_name, (S, _) in by_act.items():
            if act_name not in bars:
                continue
            top = np.sort(S)[-max(1, len(S) // 5):].mean()       # the clip's best fifth
            q = np.searchsorted(bars[act_name][0], top, side="right") / bars[act_name][0].size
            if q > best_q:
                best, best_q = act_name, q
        if best is None:
            continue
        judged[best] = judged.get(best, 0) + 1
        S, contrib = by_act[best]
        _, hi_t, lo_t = bars[best]
        (home / "scores").mkdir(parents=True, exist_ok=True)   # for the review chart's score line
        np.savez_compressed(home / "scores" / f"{cid}.npz", score=S, bar=hi_t, activity=best)
        n = len(S)
        taken = np.zeros(n, bool)
        segs = []
        for peak in np.argsort(-S):
            if S[peak] < hi_t:
                break
            if taken[peak]:
                continue
            a, b = peak, peak + 1
            while a > 0 and S[a - 1] >= lo_t and not taken[a - 1] and b - a < sg["max_s"]:
                a -= 1
            while b < n and S[b] >= lo_t and not taken[b] and b - a < sg["max_s"]:
                b += 1
            while b - a < sg["min_s"] and (a > 0 or b < n):
                if a > 0:
                    a -= 1
                if b < n and b - a < sg["min_s"]:
                    b += 1
            taken[a:b] = True
            segs.append([a, b, int(peak)])
        # pad and merge
        dur = clip_by_id[cid]["duration"]
        padded = sorted([[max(0.0, a - sg["lead_s"]), min(dur, b + sg["tail_s"]), pk] for a, b, pk in segs])
        merged = []
        for seg in padded:
            if merged and seg[0] - merged[-1][1] <= sg["merge_gap_s"] and \
                    seg[1] - merged[-1][0] <= sg["max_merged_s"]:
                prev = merged[-1]
                prev[1] = max(prev[1], seg[1])
                if S[seg[2]] > S[prev[2]]:
                    prev[2] = seg[2]
            else:
                merged.append(list(seg))
        for prev, nxt in zip(merged, merged[1:]):   # too long to join: split any overlap down the middle
            if nxt[0] < prev[1]:
                mid = round((prev[1] + nxt[0]) / 2, 2)
                prev[1] = nxt[0] = mid
        scored = []
        for a, b, pk in merged:
            core = S[int(a):max(int(a) + 1, int(np.ceil(b)))]
            sc = float(0.7 * core.max() + 0.3 * core.mean()) / max(hi_t, 1e-6)   # 1.0 = this activity's bar
            if any(min(b, e) - max(a, st) > 0.5 * (b - a) for st, e in decided.get(cid, [])):
                continue
            scored.append((sc, a, b, pk))
        scored.sort(reverse=True)
        prefix = f"{best}: " if len(acts) > 1 else ""
        cap = max(sg["max_per_clip"], int(np.ceil(dur / 60 * sg.get("picks_per_min", 0))))   # long clips earn more
        A = absolute[best]
        for sc, a, b, pk in scored[:cap]:
            rescued = "rescued · " if clip_by_id[cid]["bucket"] == "candidate_confirmed" else ""
            inside = [e for e in evs if a <= e[0] < b]
            ev = max(inside, key=lambda e: EVENT_RANK[e[1]]) if inside else None
            if ev:
                pk = ev[0]
            hilight = any(a <= h < b for h in hl_of[cid])
            view = max(contrib, key=lambda k: contrib[k][pk]) in VIEW_PARTS if contrib else False
            a_pick = float(np.nanmax(A[int(a):max(int(a) + 1, int(np.ceil(b)))])) if A.size else 0.0
            made.append((cid, a, b, sc, rescued + prefix + _why(pk, contrib, hilight, s, ev[2] if ev else None,
                                                                 _named(s, pk, phrases)),
                         pk + 0.5, bool(ev) or hilight, a_pick, ev[1] if ev else None, view and not ev))
    if len(acts) > 1:
        log("judged as: " + ", ".join(f"{k} {v} clips" for k, v in judged.items()))

    # featured: top N per day
    day_of = {c["id"]: (c["creation_time"] or "")[:10] for c in ready}
    by_day: dict = {}
    for m in made:
        by_day.setdefault(day_of[m[0]], []).append(m)
    now = time.time()
    count = 0
    share = settings["review"]["strong_share"]
    bar = settings["absolute"]["bar"]
    folded = 0
    for day, items in by_day.items():
        items.sort(key=lambda m: -m[3])
        n_strong = int(np.ceil(len(items) * share))
        views = []   # (segment id, still) for scenery picks, best first: look-alikes fold under the best one
        for rank, (cid, a, b, sc, why, peak, event, a_pick, ev_kind, view) in enumerate(items):
            strong = event or (rank < n_strong and a_pick >= bar)
            cur = con.execute(
                "INSERT INTO segments(clip_id, start_s, end_s, score, why, featured, created_at, strength, peak_s,"
                " abs_score, event) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (cid, round(a, 2), round(b, 2), round(sc, 4), why, int(rank < sg["featured_per_day"]), now,
                 "strong" if strong else "maybe", round(peak, 2), round(a_pick, 3), ev_kind))
            count += 1
            for o in opinions.get(cid, []):   # the same moment as before (mostly overlapping both ways)
                ov = min(b, o["end_s"]) - max(a, o["start_s"])
                if ov >= 0.6 * (b - a) and ov >= 0.6 * (o["end_s"] - o["start_s"]):
                    con.execute("UPDATE segments SET vlm_rating=?, vlm_caption=?, caption=? WHERE id=?",
                                (o["vlm_rating"], o["vlm_caption"],
                                 o["caption"] if o["caption"] and o["caption"] != o["vlm_caption"] else o["vlm_caption"],
                                 cur.lastrowid))
                    break
            if view:
                still = _still(home, cid, peak, plans[cid][2].get("img_embeds"))
                if still is not None:
                    leader = next((sid for sid, st in views if _alike(st, still, settings["review"])), None)
                    if leader:
                        con.execute("UPDATE segments SET look_group=? WHERE id=?", (leader, cur.lastrowid))
                        folded += 1
                    else:
                        views.append((cur.lastrowid, still))
    con.commit()
    return {"scored": len(ready), "segments": count, "judged": judged, "upside_down": len(flipped), "folded": folded,
            "suggested_reject": sum(1 for c in con.execute(
                "SELECT 1 FROM clips WHERE trip_id=? AND bucket='suggested_reject'", (trip["id"],)))}


def _viewpoint(s, alt_rank, alt_varies: bool) -> np.ndarray:
    """High for the trip's high places (if the trip climbs at least 50 m) and for stopping after moving
    (pulled over at a view). 0 otherwise."""
    spd = np.nan_to_num(s["tel_speed"])
    n = len(spd)
    out = np.zeros(n)
    if alt_varies and "tel_altitude" in s:
        out = np.maximum(out, np.nan_to_num(alt_rank(s["tel_altitude"])))
    for k in range(n):
        if spd[k] < 1.0 and spd[max(0, k - 60):k].size and spd[max(0, k - 60):k].mean() > 5.0:
            out[k: k + 30] = np.maximum(out[k: k + 30], 1.0)
    return out


EVENT_RANK = {"crash": 6, "jump": 5, "stop": 4, "burst": 3, "top_speed": 2, "pulled_over": 1, "settle": 0}
VIEW_PARTS = {"scenery", "novelty", "viewpoint", "steady", "look", "content"}   # about what's seen, not something happening


def _events(s, ev, top_speed: float) -> list[tuple[int, str, str]]:
    """Named moments, (second, kind, label), from GoPro sensors (jumps, crashes, sudden stops, bursts of speed,
    top speed, stopping after moving) and, for any camera, the camera settling on a view after moving."""
    n = len(s["motion"])
    out: list = []

    def add(k, kind, label, gap=8):
        if not any(kk == kind and abs(k - j) < gap for j, kk, _ in out):
            out.append((int(k), kind, label))

    air = s.get("tel_airtime")
    if air is not None:
        a = np.nan_to_num(air)
        k = 0
        while k < n:
            if a[k] > 0:
                j = k
                while j + 1 < n and a[j + 1] > 0:
                    j += 1
                tot = float(a[k:j + 1].sum())
                if tot >= ev["jump_air_s"]:
                    add(k + int(np.argmax(a[k:j + 1])), "jump", f"jump ({tot:.1f} s in the air)")
                k = j + 1
            else:
                k += 1
    spd = s.get("tel_speed")
    has_spd = spd is not None and np.isfinite(spd).sum() >= 0.5 * n
    peak, dev = s.get("tel_accel_peak"), s.get("tel_accel_dev")
    if peak is not None:
        for k in np.flatnonzero(np.nan_to_num(peak) >= ev["crash_g"]):
            if has_spd:
                before, after = spd[max(0, k - 5):k], spd[k + 1:k + 6]
                stopped = np.isfinite(before).any() and np.isfinite(after).any() and \
                    np.nanmean(before) > 3 and np.nanmean(after) < 1.5
            else:
                after = dev[k + 2:k + 7] if dev is not None else np.zeros(0)
                stopped = np.isfinite(after).sum() >= 3 and np.nanmean(after) < 0.05
            if stopped:
                add(k, "crash", "hard jolt, then stopped (crash?)", gap=10)
    if has_spd:
        for k in range(3, n):
            a, b = spd[k - 3], spd[k]
            if not (np.isfinite(a) and np.isfinite(b)):
                continue
            if a - b >= ev["stop_drop_ms"] and b < 1.5 and not any(kk == "crash" and abs(k - j) < 6 for j, kk, _ in out):
                add(k, "stop", f"sudden stop from {a * 3.6:.0f} km/h")
            elif b - a >= ev["burst_ms"]:
                add(k, "burst", f"burst of speed to {b * 3.6:.0f} km/h")
        k = int(np.nanargmax(spd))
        if spd[k] >= max(ev["top_speed_ms"], top_speed):
            add(k, "top_speed", f"top speed {spd[k] * 3.6:.0f} km/h")
        for k in range(1, n):   # stopping after moving: often "look at this"
            prev = spd[max(0, k - 60):k]
            if np.isfinite(spd[k]) and spd[k] < 1.0 and np.isfinite(prev).sum() >= 20 and np.nanmean(prev) > 5.0 \
                    and not (np.isfinite(spd[k - 1]) and spd[k - 1] < 1.0) \
                    and not any(kk in ("stop", "crash") and abs(k - j) < 6 for j, kk, _ in out):
                add(k, "pulled_over", "stopped after moving (look here)", gap=30)
    else:
        cam = s.get("cam_motion")
        if cam is not None and np.isfinite(cam).sum() >= 12:
            c = np.nan_to_num(cam)
            for k in range(8, n - 3):
                if c[k - 8:k].mean() >= ev["settle_cam"] and c[k:k + 3].mean() < 0.5 and c[k - 1] >= 0.5:
                    add(k, "settle", "camera settles on a view", gap=15)
    return out


def _lin(x, lo_hi) -> np.ndarray:
    lo, hi = lo_hi
    return np.clip((np.nan_to_num(np.asarray(x, dtype=float), nan=lo) - lo) / max(hi - lo, 1e-9), 0, 1)


def _absolute(s, p, weights, ab, has_audio: bool) -> np.ndarray:
    """How strong each second is on fixed scales, using the activity's weights on the parts that say
    something is happening or worth seeing (sharpness and steadiness are quality, not interest)."""
    n = len(s["motion"])
    parts = {}
    if has_audio and "audio_peak" in s:
        snd = _lin(s["audio_peak"], ab["sound_db"])
        if "loudness_db" in s:
            snd = np.where(np.nan_to_num(s["loudness_db"], nan=-120) < -60, 0.0, snd)
        parts["sound"] = snd
    if "colorful" in s:
        ok = np.where((s["brightness"] > 25) & (s["brightness"] < 235), 1.0, 0.3)
        parts["scenery"] = (0.7 * _lin(s["colorful"], ab["colorful"]) + 0.3 * _lin(s.get("open_eff", s.get("open")), ab["open"])) * ok
    if "tel_accel_dev" in s and np.isfinite(s["tel_accel_dev"]).any():
        parts["telemetry"] = np.maximum(_lin(s["tel_accel_dev"], ab["accel_g"]),
                                        _lin(s.get("tel_airtime", np.zeros(n)), ab["airtime_s"]))
        if "tel_rough" in s:
            parts["rough"] = _lin(s["tel_rough"], ab["rough_g"])
    mo = s.get("subject_motion")
    parts["visual_motion"] = _lin(mo if mo is not None and np.isfinite(mo).any() else s["motion"], ab["subject"])
    if "content_prob" in s:
        parts["content"] = _lin(s["content_prob"], ab["content_prob"])
    if "novelty" in s:
        parts["novelty"] = _lin(s["novelty"], ab["novelty"])
    if "viewpoint" in p:
        parts["viewpoint"] = p["viewpoint"]
    w = {k: weights.get(k, 0) for k in parts if weights.get(k, 0) > 0}
    if not w:
        return np.zeros(n)
    tot = sum(w.values())
    return _smooth(sum(parts[k] * (v / tot) for k, v in w.items()), 3)


def _add_content(home: Path, clips, sigs, trip, settings, log) -> dict | None:
    """With the picture and sound add-on: per second, how much the picture looks like what the trip's activities
    are about (rather than a dashboard or the ground), how likely that is, which phrase fit best, and how much
    the sound is like cheering or laughter rather than wind. Returns the phrase lists, or None without the add-on."""
    if not content.enabled(settings):
        return None
    img = {c["id"]: content.load_embeds(home, c["id"], "img") for c in clips}
    aud = {c["id"]: content.load_embeds(home, c["id"], "aud") for c in clips}
    if not any(v is not None for v in (*img.values(), *aud.values())):
        return None
    cs = settings["content"]
    pos = list(cs["picture"].get("common", []))
    for act in config.activities(trip["profile"]):
        for ph in cs["picture"].get(act) or [act.replace("_", " ")]:   # your own activity: its name is the phrase
            if ph not in pos:
                pos.append(ph)
    lib = content.Phrases(home, lambda: content.Models(log=log))
    try:
        P = lib.get("img", [f"a photo of {x}" for x in pos]) if any(v is not None for v in img.values()) else None
        N = lib.get("img", [f"a photo of {x}" for x in cs["picture_avoid"]]) if P is not None else None
        cal = lib.calibration() if P is not None else None
        SP = lib.get("aud", cs["sound"]) if any(v is not None for v in aud.values()) else None
        SN = lib.get("aud", cs["sound_avoid"]) if SP is not None else None
    except Exception as e:   # models missing or broken: score without the add-on
        log(f"picture and sound add-on skipped: {e}")
        return None
    for c in clips:
        s = sigs.get(c["id"])
        if s is None:
            continue
        n = len(s["motion"])
        e = img[c["id"]]
        if P is not None and e is not None and len(e):
            margin, prob, best = content.picture_scores(e[:n], P, N, cal)
            pad = lambda a, fill: np.concatenate([a, np.full(max(0, n - len(a)), fill)])[:n]
            s["content_margin"], s["content_prob"] = pad(margin, np.nan), pad(prob, 0.0)
            s["content_best"] = pad(best.astype(float), -1)
            s["img_embeds"] = e[:n]
        e = aud[c["id"]]
        if SP is not None and e is not None and len(e):
            margin, best = content.sound_scores(e[:n], SP, SN)
            s["sound_margin"] = np.concatenate([margin, np.full(max(0, n - len(margin)), np.nan)])[:n]
            s["sound_best"] = np.concatenate([best.astype(float), np.full(max(0, n - len(best)), -1)])[:n]
    return {"picture": pos, "sound": list(cs["sound"])}


def _named(s, pk: int, phrases) -> dict:
    """Plain words for the add-on's parts of the "why" line: what the picture shows, what the sound is."""
    out = {}
    if phrases:
        b = s.get("content_best")
        if b is not None and pk < len(b) and b[pk] >= 0:
            out["content"] = "shows " + phrases["picture"][int(b[pk])]
        b = s.get("sound_best")
        if b is not None and pk < len(b) and b[pk] >= 0:
            out["sound"] = "sounds like " + phrases["sound"][int(b[pk])]
    return out


def _alike(a, b, rv) -> bool:
    if a.ndim == 1 and b.ndim == 1:     # picture embeddings (add-on)
        return float(a @ b) >= rv.get("lookalike_cos", 0.93)
    if a.shape == b.shape:              # tiny stills
        return float(np.abs(a - b).mean()) < rv["lookalike_dist"]
    return False


def _still(home: Path, cid: int, t: float, embeds=None):
    """The frame at t for spotting look-alike picks: its picture embedding when the add-on is on,
    else a tiny color picture (8x5)."""
    if embeds is not None and int(t) < len(embeds):
        return embeds[int(t)].astype(np.float32)
    f = home / "frames" / str(cid) / f"{int(t) + 1:05d}.jpg"
    if not f.exists():
        return None
    with Image.open(f) as im:
        return np.asarray(im.convert("RGB").resize((8, 5)), dtype=np.float32) / 255.0


LABELS = {"telemetry": "big motion (sensors)", "visual_motion": "lots happening on screen",
          "look": "sharp and well lit", "sound": "loud reaction", "scenery": "colorful, open scenery",
          "novelty": "new scenery", "steady": "steady shot", "rough": "rough terrain",
          "winding": "winding road/trail", "viewpoint": "viewpoint", "content": "looks right for the activity"}


def _why(pk, contrib, hilight: bool, s, event: str | None = None, named: dict | None = None) -> str:
    parts = []
    if event:
        parts.append((9.5, event))
    if hilight:
        parts.append((9.0, "HiLight tag"))
    air = s.get("tel_airtime")
    if not (event and "in the air" in event) and air is not None and np.nan_to_num(air[max(0, pk - 2):pk + 3]).sum() >= 0.3:
        parts.append((8.0, f"airtime {np.nan_to_num(air[max(0, pk - 2):pk + 3]).sum():.1f} s"))
    for k, v in contrib.items():
        parts.append((float(v[pk]), (named or {}).get(k) or LABELS.get(k, k)))
    spd = s.get("tel_speed")
    if spd is not None and np.isfinite(spd[pk]) and spd[pk] > 5:
        parts.append((0.2, f"{spd[pk] * 3.6:.0f} km/h"))
    parts.sort(reverse=True)
    seen, out = set(), []
    for _, label in parts:
        if label not in seen:
            out.append(label)
            seen.add(label)
        if len(out) == 3:
            break
    return " · ".join(out)
