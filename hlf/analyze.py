"""Per-clip analysis: telemetry (no decode) and one ffmpeg decode pass.

The decode pass reads each original once and writes everything later stages
need: a 540p review proxy, 1 frame per second for AI/look checks, a tiny
4 fps grayscale stream for motion/exposure, and 16 kHz mono audio.
Each stage is recorded in signal_runs so an interrupted run resumes.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from . import content, db, gpmf
from .media import IS_MAC


# Bump when a stage starts producing new fields; older results are topped up on the next run.
TELEMETRY_V = "v4"   # v2: rough terrain, GPS turns; v3: gravity direction (upside-down check); v4: position, jolts
SIGNALS_V = "v4"     # v2: scenery, new scenery, steadiness; v3: open view at the bottom (upside-down check);
                     # v4: camera movement vs movement in the picture, shake from camera jitter


def is_current(con, clip_id: int, stage: str) -> bool:
    r = con.execute("SELECT status, detail FROM signal_runs WHERE clip_id=? AND stage=?", (clip_id, stage)).fetchone()
    if not r or r["status"] != "done":
        return False
    want = {"telemetry": TELEMETRY_V, "signals": SIGNALS_V}.get(stage)
    return want is None or (r["detail"] or "").endswith(want)


def work_dirs(home: Path, clip_id: int) -> dict:
    d = {k: home / k for k in ("proxies", "frames", "signals", "audio", "small", "telemetry")}
    for p in d.values():
        p.mkdir(parents=True, exist_ok=True)
    d["frames_clip"] = d["frames"] / str(clip_id)
    return d


# ---------------------------------------------------------------- telemetry

def run_telemetry(con, home: Path, clip, settings) -> None:
    if is_current(con, clip["id"], "telemetry"):
        return
    files = db.clip_files(con, clip["id"])
    if db.stage_status(con, clip["id"], "telemetry") == "done" and \
            not all(Path(f["path"]).exists() for f in files):
        return  # older telemetry is kept until the drive is back; the top-up is retried next run
    n = max(1, math.ceil(clip["duration"]))
    series = None
    hl: list[float] = []
    if clip["has_gpmf"]:
        packs = []
        for f in files:
            if f["gpmf_stream"] is not None:
                packs.append((f["offset_s"], gpmf.read_packets(Path(f["path"]), f["gpmf_stream"])))
            hl += [f["offset_s"] + t for t in gpmf.hilights(Path(f["path"]))]
        a = settings["airtime"]
        series = gpmf.telemetry_series(packs, n, a["low_g"], a["min_s"])
    else:
        for f in files:
            if f["camera"] == "gopro":
                hl += [f["offset_s"] + t for t in gpmf.hilights(Path(f["path"]))]
    out = work_dirs(home, clip["id"])["telemetry"] / f"{clip['id']}.npz"
    if series is not None:
        np.savez_compressed(out, **series)
        import csv
        with (out.with_suffix(".csv")).open("w", newline="") as fh:
            w = csv.writer(fh)
            keys = list(series)
            w.writerow(["second"] + keys)
            for s in range(n):
                w.writerow([s] + [("" if np.isnan(series[k][s]) else round(float(series[k][s]), 4)) for k in keys])
    con.execute("UPDATE clips SET hilights=? WHERE id=?", (json.dumps(sorted(hl)), clip["id"]))
    db.set_stage(con, clip["id"], "telemetry", "done",
                 ("gpmf " if series is not None else "none ") + TELEMETRY_V)


# ---------------------------------------------------------------- decode pass

def _decode_inputs(files, tmpdir: Path) -> list[str]:
    srcs = []
    for f in files:
        lrv = f["lrv_path"]
        srcs.append(lrv if lrv and Path(lrv).exists() else f["path"])
    if len(srcs) == 1:
        return ["-i", srcs[0]]
    lst = tmpdir / "concat.txt"
    lst.write_text("".join("file '" + s.replace("'", "'\\''") + "'\n" for s in srcs))
    return ["-f", "concat", "-safe", "0", "-i", str(lst)]


def _ffmpeg_cmd(inputs, out, has_audio, settings, hw: bool) -> list[str]:
    dec = settings["decode"]
    ph, fw, sf = dec["proxy_height"], dec["frame_width"], dec["small_fps"]
    fc = (f"[0:v]split=3[a][b][c];"
          f"[a]scale=-2:'min({ph},ih)',format=yuv420p[proxy];"
          f"[b]fps=1,scale={fw}:-2[frames];"
          f"[c]fps={sf},scale=64:36,format=gray[small]")
    enc = (["-c:v", "h264_videotoolbox", "-b:v", "3M", "-allow_sw", "1"] if IS_MAC
           else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"])
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error"]
    if hw and IS_MAC:
        cmd += ["-hwaccel", "videotoolbox"]
    cmd += inputs + ["-filter_complex", fc,
                     "-map", "[proxy]"] + (["-map", "0:a:0"] if has_audio else []) + enc + \
        (["-c:a", "aac", "-b:a", "96k"] if has_audio else []) + \
        ["-movflags", "+faststart", str(out["proxy"]),
         "-map", "[frames]", "-q:v", "4", str(out["frames"] / "%05d.jpg"),
         "-map", "[small]", "-f", "rawvideo", "-pix_fmt", "gray", str(out["small"])]
    if has_audio:
        cmd += ["-map", "0:a:0", "-ac", "1", "-ar", "16000", str(out["audio"])]
    return cmd


def run_decode(con, home: Path, clip, settings, log=print) -> None:
    if db.stage_status(con, clip["id"], "decode") == "done":
        return
    d = work_dirs(home, clip["id"])
    cid = clip["id"]
    if d["frames_clip"].exists():
        shutil.rmtree(d["frames_clip"])
    d["frames_clip"].mkdir(parents=True)
    out = {"proxy": d["proxies"] / f"{cid}.mp4", "frames": d["frames_clip"],
           "small": d["small"] / f"{cid}.gray", "audio": d["audio"] / f"{cid}.wav"}
    files = db.clip_files(con, cid)
    with tempfile.TemporaryDirectory() as td:
        inputs = _decode_inputs(files, Path(td))
        for hw in (True, False):
            r = subprocess.run(_ffmpeg_cmd(inputs, out, bool(clip["has_audio"]), settings, hw),
                               capture_output=True)
            if r.returncode == 0:
                break
            if not (hw and IS_MAC):
                break
            log(f"  hardware decode failed for {clip['name']}, retrying in software")
    if r.returncode != 0:
        db.set_stage(con, cid, "decode", "failed", r.stderr.decode(errors="replace")[-500:])
        raise RuntimeError(f"decode failed for {clip['name']}: {r.stderr.decode(errors='replace')[-300:]}")
    db.set_stage(con, cid, "decode", "done")


# ---------------------------------------------------------------- signals

def _laplacian_var(img: np.ndarray) -> float:
    c = img[1:-1, 1:-1]
    lap = img[:-2, 1:-1] + img[2:, 1:-1] + img[1:-1, :-2] + img[1:-1, 2:] - 4 * c
    return float(lap.var())


def _open_view(y: np.ndarray, contrast: float) -> float:
    """Share of this band that is bright and smooth, like sky. A flat gray wall doesn't count."""
    grad = np.abs(np.diff(y, axis=0))[:, :-1] + np.abs(np.diff(y, axis=1))[:-1, :]
    return float(((grad < 6) & (y[:-1, :-1] > 110)).mean()) * min(1.0, contrast / 0.25)


def _scenery(rgb: np.ndarray) -> tuple[float, float, float, float]:
    """Colorfulness (Hasler-Suesstrunk), contrast (luma spread 0..1), open view at the top
    (sky, horizon) and the same at the bottom (sky at the bottom = probably upside down)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    rg, yb = r - g, 0.5 * (r + g) - b
    colorful = float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean()))
    y = 0.299 * r + 0.587 * g + 0.114 * b
    lo, hi = np.percentile(y, [5, 95])
    top = y[: max(2, int(y.shape[0] * 0.35))]
    contrast = float((hi - lo) / 255.0)
    band = max(2, int(y.shape[0] * 0.35))
    return colorful, contrast, _open_view(top, contrast), _open_view(y[-band:][::-1], contrast)


def _shifts(a: np.ndarray, b: np.ndarray, win: np.ndarray, k: int = 3) -> list[tuple[int, int]]:
    """Candidate whole-picture shifts (dx, dy) lining frame a up with frame b: the strongest phase-correlation
    peaks, plus "the camera didn't move"."""
    fa, fb = np.fft.rfft2((a - a.mean()) * win), np.fft.rfft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    r = np.fft.irfft2(r / (np.abs(r) + 1e-6), s=a.shape)
    h, w = a.shape
    out = [(0, 0)]
    for idx in np.argsort(r, axis=None)[::-1][:k]:
        dy, dx = np.unravel_index(int(idx), r.shape)
        d = (int(dx - w if dx > w // 2 else dx), int(dy - h if dy > h // 2 else dy))
        if abs(d[0]) <= 16 and abs(d[1]) <= 9 and d not in out:   # further than that: a cut or a whip
            out.append(d)
    return out


def _residual(a: np.ndarray, b: np.ndarray, dx: int, dy: int) -> float:
    """How different the frames still are once a is shifted by (dx, dy); overall brightness ignored."""
    h, w = a.shape
    ya, yb = slice(max(0, -dy), h - max(0, dy)), slice(max(0, dy), h - max(0, -dy))
    xa, xb = slice(max(0, -dx), w - max(0, dx)), slice(max(0, dx), w - max(0, -dx))
    oa, ob = a[ya, xa], b[yb, xb]
    if oa.size < 200:
        return float("inf")
    return float(np.abs((ob - ob.mean()) - (oa - oa.mean())).mean())


def _camera_motion(frames: np.ndarray, n: int, sf: int):
    """Per second: how far the camera moves (pixels per frame at 64 px wide), how much is still changing
    after lining the frames up (things moving in the picture), and camera jitter (shake: the shift
    changing direction from frame to frame, unlike a smooth pan or drive)."""
    cam, subj, jit = (np.full(n, np.nan) for _ in range(3))
    if len(frames) < 2:
        return cam, subj, jit
    win = np.outer(np.hanning(frames.shape[1]), np.hanning(frames.shape[2])).astype(np.float32)
    shifts = np.zeros((len(frames), 2))
    resid = np.full(len(frames), np.nan)
    for k in range(1, len(frames)):
        a, b = frames[k - 1], frames[k]
        best = min(((_residual(a, b, dx, dy), (dx, dy)) for dx, dy in _shifts(a, b, win)), key=lambda t: t[0])
        shifts[k] = best[1]
        if np.isfinite(best[0]):
            resid[k] = best[0]
    mag = np.hypot(shifts[:, 0], shifts[:, 1])
    dv = np.concatenate([[0.0], np.hypot(*np.diff(shifts, axis=0).T)])
    for s in range(n):
        sl = slice(max(1, s * sf), (s + 1) * sf)
        if mag[sl].size:
            cam[s] = mag[sl].mean()
            r = resid[sl]
            subj[s] = np.nanmean(r) if np.isfinite(r).any() else np.nan
            jit[s] = dv[sl].mean() / (mag[sl].mean() + 1.0)
    return cam, subj, jit


def _novelty(thumbs: np.ndarray, near: int = 8, far: int = 60) -> np.ndarray:
    """How unlike anything in the previous minute each second looks (0 = seen it, higher = new).
    Seconds just before are skipped so steady driving through the same view doesn't count as new."""
    n = len(thumbs)
    out = np.full(n, np.nan)
    for k in range(near, n):
        past = thumbs[max(0, k - far): k - near + 1]
        out[k] = float(np.abs(past - thumbs[k]).mean(axis=(1, 2, 3)).min())
    return out


def run_signals(con, home: Path, clip, settings) -> None:
    if is_current(con, clip["id"], "signals"):
        return
    cid = clip["id"]
    d = work_dirs(home, cid)
    n = max(1, math.ceil(clip["duration"]))
    sf = settings["decode"]["small_fps"]
    sig = {}

    raw = np.fromfile(d["small"] / f"{cid}.gray", dtype=np.uint8)
    frames = raw[: (raw.size // (64 * 36)) * 64 * 36].reshape(-1, 36, 64).astype(np.float32)
    bright = np.full(n, np.nan)
    motion = np.full(n, np.nan)
    shake = np.full(n, np.nan)
    if len(frames):
        diffs = np.concatenate([[0.0], np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))])
        means = frames.mean(axis=(1, 2))
        for s in range(n):
            sl = slice(s * sf, (s + 1) * sf)
            if means[sl].size:
                bright[s] = means[sl].mean()
                motion[s] = diffs[sl][1:].mean() if diffs[sl].size > 1 else diffs[sl].mean()
            # jumpy change from frame to frame = shaky; steady change (a smooth drive or pan) isn't
            w = diffs[max(1, s * sf - 1):(s + 1) * sf + 1]
            if w.size >= 3:
                shake[s] = float(np.abs(np.diff(w)).mean() / (w.mean() + 2.0))
    cam, subj, jit = _camera_motion(frames, n, sf)
    if np.isfinite(jit).any():
        shake = np.where(np.isfinite(jit), jit, shake)
    sig["brightness"], sig["motion"], sig["shake"] = bright, motion, shake
    sig["cam_motion"], sig["subject_motion"] = cam, subj

    sharp, colorful, contrast, open_, open_bottom = (np.full(n, np.nan) for _ in range(5))
    jpgs = sorted(d["frames_clip"].glob("*.jpg"))
    thumbs = []
    for k, j in enumerate(jpgs[:n]):
        with Image.open(j) as im:
            sharp[k] = math.log1p(_laplacian_var(np.asarray(im.convert("L"), dtype=np.float32)))
            rgb = im.convert("RGB")
            small = np.asarray(rgb.resize((96, 54)), dtype=np.float32)
            colorful[k], contrast[k], open_[k], open_bottom[k] = _scenery(small)
            thumbs.append(np.asarray(rgb.resize((16, 9)), dtype=np.float32) / 255.0)
    novelty = np.full(n, np.nan)
    if thumbs:
        novelty[: len(thumbs)] = _novelty(np.stack(thumbs))
    sig["sharpness"], sig["colorful"], sig["contrast"], sig["open"], sig["open_bottom"], sig["novelty"] = \
        sharp, colorful, contrast, open_, open_bottom, novelty

    loud = np.full(n, np.nan)
    peak = np.full(n, np.nan)
    wav = d["audio"] / f"{cid}.wav"
    if clip["has_audio"] and wav.exists():
        with wave.open(str(wav)) as w:
            sr = w.getframerate()
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        blk = sr // 10
        nb = len(x) // blk
        if nb:
            rms = np.sqrt((x[: nb * blk].reshape(nb, blk) ** 2).mean(axis=1) + 1e-12)
            db_blk = 20 * np.log10(rms + 1e-9)
            # loudness relative to the surrounding 30 s: reactions stand out, steady wind doesn't
            med = np.array([np.median(db_blk[max(0, i - 150): i + 150]) for i in range(0, nb, 10)])
            for s in range(n):
                b = db_blk[s * 10:(s + 1) * 10]
                if b.size:
                    loud[s] = b.mean()
                    peak[s] = b.max() - med[min(s, len(med) - 1)]
    sig["loudness_db"], sig["audio_peak"] = loud, peak

    tel = d["telemetry"] / f"{cid}.npz"
    if tel.exists():
        t = np.load(tel)
        for k in t.files:
            sig["tel_" + k] = t[k][:n]
    np.savez_compressed(d["signals"] / f"{cid}.npz", **sig)
    db.set_stage(con, cid, "signals", "done", SIGNALS_V)


def analyze_trip(con, home: Path, trip, settings, log=print, progress=None) -> dict:
    """Read every clip once. `progress(i, n, clip, done_seconds, total_seconds)` is called before each
    clip still to do, and once more at the end with clip=None."""
    clips = con.execute("SELECT * FROM clips WHERE trip_id=? ORDER BY creation_time, name",
                        (trip["id"],)).fetchall()
    total_s = sum(c["duration"] or 0 for c in clips)
    done_s = 0.0
    done = failed = 0
    use_ai = content.enabled(settings)
    models = None
    for i, c in enumerate(clips, 1):
        try:
            if db.stage_status(con, c["id"], "decode") == "done" and \
                    all(is_current(con, c["id"], s) for s in ("telemetry", "signals")) and \
                    (not use_ai or content.is_current(con, c["id"])):
                done += 1
                done_s += c["duration"] or 0
                continue
            if progress:
                progress(i, len(clips), c, done_s, total_s)
            log(f"[{i}/{len(clips)}] {c['name']} ({c['duration']:.0f}s, {c['camera']})")
            run_telemetry(con, home, c, settings)
            run_decode(con, home, c, settings, log)
            run_signals(con, home, c, settings)
            if use_ai:   # picture and sound add-on: never stops the rest from working
                try:
                    if models is None:
                        models = content.Models(log=log)
                    content.run_content(con, home, c, models, log)
                except Exception as e:
                    log(f"  picture/sound recognition skipped: {e}")
                    if models is None or models._im is None:   # the models didn't load: don't retry every clip
                        use_ai = False
            done += 1
        except Exception as e:  # keep going; the clip can be retried
            failed += 1
            log(f"  failed: {e}")
        done_s += c["duration"] or 0
    if progress:
        progress(len(clips), len(clips), None, total_s, total_s)
    return {"clips": len(clips), "analyzed": done, "failed": failed}
