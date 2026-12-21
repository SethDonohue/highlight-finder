"""Scoring rules on made-up signals: named events, the fixed bar, and camera vs. picture movement."""
import numpy as np

from hlf import config, score
from hlf.analyze import _camera_motion

EV = config.DEFAULTS["events"]
AB = config.DEFAULTS["absolute"]


def sig(n=120, **kw):
    s = {"motion": np.full(n, 5.0), "brightness": np.full(n, 120.0)}
    s.update({k: np.asarray(v, dtype=float) for k, v in kw.items()})
    return s


def kinds(evs):
    out = {}
    for k, kind, _ in evs:
        out.setdefault(kind, k)    # the first one of each kind
    return out


def seconds(evs, kind):
    return [k for k, kk, _ in evs if kk == kind]


def test_jump_crash_stop_burst_and_top_speed():
    n = 120
    spd = np.full(n, 6.0)
    spd[30:33] = [6, 9, 12]          # burst: +6 m/s in 3 s
    spd[33:60] = 12.0
    spd[60:63] = [10, 5, 0.5]        # sudden stop
    spd[63:80] = 0.5
    spd[80:100] = 6.0
    spd[100:] = 0.2                  # crash at 100: big jolt, then stopped
    air = np.zeros(n); air[45] = 0.4; air[46] = 0.3
    peak = np.full(n, 1.2); peak[100] = 5.0
    evs = score._events(sig(n, tel_speed=spd, tel_airtime=air, tel_accel_peak=peak, tel_accel_dev=np.full(n, 0.2)), EV, 10.0)
    k = kinds(evs)
    assert abs(k["jump"] - 45) <= 1 and "0.7 s in the air" in dict((kk, l) for _, kk, l in evs)["jump"]
    assert [abs(b - 32) <= 1 or abs(b - 80) <= 1 for b in seconds(evs, "burst")] == [True, True]
    assert abs(k["stop"] - 62) <= 1
    assert k["crash"] == 100
    assert "top_speed" in k and 32 <= k["top_speed"] < 60
    assert "pulled_over" not in k                            # that stop is already a "sudden stop"


def test_easing_to_a_stop_after_driving_is_look_here():
    n = 120
    spd = np.full(n, 15.0)
    spd[70:80] = np.linspace(14, 1.5, 10)
    spd[80:] = 0.3
    k = kinds(score._events(sig(n, tel_speed=spd), EV, 99))
    assert abs(k["pulled_over"] - 80) <= 1 and "stop" not in k


def test_jolt_without_stopping_is_not_a_crash():
    n = 60
    peak = np.full(n, 1.2); peak[30] = 5.0                   # a hard landing, riding on
    evs = score._events(sig(n, tel_speed=np.full(n, 8.0), tel_accel_peak=peak, tel_accel_dev=np.full(n, 0.3)), EV, 99)
    assert "crash" not in kinds(evs)


def test_camera_settles_on_a_view_without_gps():
    n = 40
    cam = np.zeros(n); cam[5:20] = 3.0                       # walking and panning, then holding still
    evs = score._events(sig(n, cam_motion=cam), EV, float("inf"))
    assert abs(kinds(evs)["settle"] - 20) <= 1


def test_fixed_bar_follows_the_activity():
    n = 30
    loud = np.zeros(n); loud[10:15] = 14.0                   # a cheer 14 dB over the surroundings
    s = sig(n, audio_peak=loud, loudness_db=np.full(n, -30.0), colorful=np.full(n, 10.0), novelty=np.zeros(n))
    pb = score._absolute(s, {}, config.DEFAULTS["profiles"]["pickleball"], AB, True)
    assert pb[12] > AB["bar"] > pb[25]
    quiet = score._absolute(s, {}, config.DEFAULTS["profiles"]["pickleball"], AB, False)
    assert quiet[12] < pb[12]                                # no sound track: the cheer can't count
    vivid = sig(n, colorful=np.full(n, 70.0), open=np.full(n, 0.5), novelty=np.full(n, 0.1))
    assert score._absolute(vivid, {}, config.DEFAULTS["profiles"]["roadtrip"], AB, False).min() > AB["bar"]
    dull = sig(n, colorful=np.full(n, 12.0), open=np.zeros(n), novelty=np.zeros(n), motion=np.full(n, 1.0))
    assert score._absolute(dull, {}, config.DEFAULTS["profiles"]["roadtrip"], AB, False).max() < AB["bar"]


def test_camera_motion_vs_movement_in_the_picture():
    rng = np.random.default_rng(1)
    base = (rng.random((60, 120)) * 255).astype(np.float32)
    pan = np.stack([base[10:46, 30 - 2 * k:94 - 2 * k] for k in range(12)])
    cam, subj, jit = _camera_motion(pan, 3, 4)
    assert np.allclose(cam, 2.0) and subj.max() < 1.0 and jit[1:].max() < 0.1   # smooth pan: camera only
    bg = np.repeat(np.repeat(rng.random((9, 16)) * 120 + 40, 4, axis=0), 4, axis=1).astype(np.float32)
    st = np.stack([bg.copy() for _ in range(12)])
    for k in range(12):
        st[k, 10:22, 5 + 4 * k:17 + 4 * k] = 250           # something crossing a still shot
    cam, subj, _ = _camera_motion(st, 3, 4)
    assert cam.max() == 0 and subj.min() > 3
    sh = np.stack([base[12 + d[1]:48 + d[1], 28 + d[0]:92 + d[0]] for d in rng.integers(-3, 4, (12, 2))])
    assert _camera_motion(sh, 3, 4)[2].min() > 0.5           # shaky: the shift keeps changing direction


def test_lookalike_scenery_picks_fold_and_fixed_bar(lookalike_footage, tmp_path):
    import shutil
    import sqlite3
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("needs ffmpeg")
    from hlf.cli import main
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "LA", "--profile", "roadtrip", str(lookalike_footage)])
    con = sqlite3.connect(home / "index.db")
    con.row_factory = sqlite3.Row
    rows = {r["id"]: r for r in con.execute(
        "SELECT s.*, c.name FROM segments s JOIN clips c ON c.id=s.clip_id")}
    bars = [r for r in rows.values() if r["name"] == "20261006_100000"]
    gray = [r for r in rows.values() if r["name"] == "20261006_100200"]
    assert len(bars) >= 2
    followers = [r for r in bars if r["look_group"]]
    assert followers and all(rows[r["look_group"]]["look_group"] is None for r in followers)
    assert all(rows[r["look_group"]]["score"] >= r["score"] for r in followers)   # folded under the best one
    assert all(r["abs_score"] >= config.DEFAULTS["absolute"]["bar"] for r in bars)
    assert all(r["strength"] == "maybe" and r["abs_score"] < config.DEFAULTS["absolute"]["bar"] for r in gray)
