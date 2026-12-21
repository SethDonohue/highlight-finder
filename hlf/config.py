"""Settings: built-in defaults, overridden by <home>/settings.json.

Every change made with `hlf set` is appended to <home>/tuning-log.md so
defaults can always be restored and the reason for each change is kept.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
from pathlib import Path

DEFAULT_HOME = Path(os.environ.get("HLF_HOME", Path.home() / "HighlightFinder"))

# What a highlight is made of. Each is 0..1 per second, ranked within the trip.
COMPONENTS = {
    "telemetry": "big motion (GoPro sensors: shake, spin, jumps, speed)",
    "visual_motion": "lots happening on screen",
    "look": "sharp and well lit",
    "sound": "loud moment compared with the surrounding sound",
    "scenery": "colorful, contrasty, open views (sky, horizon)",
    "novelty": "new scenery compared with the last minute or so",
    "steady": "steady, smooth shot",
    "rough": "rough terrain (fast vibration, GoPro)",
    "winding": "winding road or trail (GPS turns, GoPro)",
    "viewpoint": "high viewpoint for the trip, or stopped after moving (GoPro GPS)",
    "content": "what's in the picture matches the activity (needs the picture and sound add-on)",
}


def _w(**kw) -> dict:
    tot = sum(kw.values())
    return {k: round(v / tot, 4) for k, v in kw.items()}


# Weights per activity. A trip can have several; each clip is judged by the one that fits it best.
# Weights are redistributed over the signals a clip actually has (phones have no GoPro sensors).
# "content" only counts when the picture and sound add-on is on; without it, weights spread over the rest as before.
_ACTION = dict(telemetry=35, visual_motion=15, look=10, sound=10, scenery=10, novelty=5, viewpoint=5,
               rough=5, winding=5, content=15)
_SNOW = dict(telemetry=35, visual_motion=15, look=10, sound=10, scenery=15, novelty=5, viewpoint=5, winding=5,
             content=15)

DEFAULTS: dict = {
    "profiles": {
        "mtb": _w(**_ACTION),
        "snowboard": _w(**_SNOW),
        "skiing": _w(**_SNOW),
        "roadtrip": _w(scenery=35, novelty=25, steady=15, look=10, viewpoint=10, winding=5, content=20),
        "offroad": _w(rough=25, scenery=20, winding=15, telemetry=15, novelty=10, look=5, viewpoint=5, sound=5,
                      content=15),
        "hiking": _w(scenery=35, viewpoint=20, steady=15, novelty=15, look=10, sound=5, content=20),
        "water": _w(scenery=30, sound=20, visual_motion=20, look=15, novelty=10, telemetry=5, content=20),
        "city": _w(novelty=30, sound=25, visual_motion=20, look=15, scenery=10, content=25),
        "pickleball": _w(visual_motion=35, sound=30, telemetry=15, look=15, scenery=5, content=10),
        "travel": _w(scenery=25, look=20, sound=20, novelty=15, visual_motion=10, steady=5, viewpoint=5, content=25),
    },
    "profile_notes": {
        "mtb": "mountain biking: GoPro motion, jumps, speed; some scenery",
        "snowboard": "snowboarding: GoPro motion, airtime, speed; some scenery",
        "skiing": "skiing: GoPro motion, airtime, speed; some scenery",
        "roadtrip": "road trip / highway drive: scenery, new views, steady shots",
        "offroad": "off-road driving: rough terrain, winding trails, scenery",
        "hiking": "hiking: scenery, viewpoints, steady shots",
        "water": "beach, kayak, boat: scenery, sound, movement",
        "city": "city / walking: new sights, sound, movement",
        "pickleball": "pickleball: movement on screen and sound",
        "travel": "travel: good-looking shots, scenery and sound",
    },
    "triage": {
        "min_clip_s": 3.0,        # shorter clips are suggested as accidental
        "bad_fraction": 0.8,      # share of dark/frozen/blurry seconds
        "dark_brightness": 20,    # mean luma 0-255
        "freeze_motion": 0.6,     # mean abs frame difference 0-255
        "blur_pct": 0.05,         # sharpness below this trip percentile
        "scenic_rank": 0.5,       # a still shot this scenic (trip rank) isn't "no change on screen" junk
    },
    "dead": {"activity_max": 0.25, "min_run_s": 20},   # calm AND not scenic for this long = dead
    "segments": {
        "peak_pct": 85, "grow_pct": 60, "min_s": 4, "max_s": 20,
        "lead_s": 2.0, "tail_s": 1.5, "merge_gap_s": 3.0, "max_merged_s": 30,
        "max_per_clip": 5, "featured_per_day": 40, "smooth_s": 3,
        "picks_per_min": 0.5,     # long clips earn more picks: at least max_per_clip, else this many per minute
    },
    # A fixed bar beside the trip-relative one: how strong a moment is on fixed scales (not compared with the
    # rest of the trip). Picks below it are labelled "maybe", never hidden. Scales are [nothing, plenty].
    "absolute": {
        "bar": 0.3,
        "sound_db": [4, 12],        # dB louder than the surrounding 30 s
        "colorful": [20, 60],       # Hasler-Suesstrunk colorfulness (15 slightly, 33 moderately, 59 quite colorful)
        "open": [0, 0.4],           # share of the top of the picture that is open sky
        "accel_g": [0.1, 0.5],      # GoPro shake (g)
        "airtime_s": [0, 0.4],
        "subject": [2.5, 12],       # change in the picture after lining frames up (0-255)
        "novelty": [0.04, 0.16],
        "rough_g": [0.08, 0.35],
        "content_prob": [0.02, 0.2],  # picture add-on: how likely the best wanted phrase is
    },
    # Named moments, ranked above general intensity (GoPro sensors; "camera settles" for any camera)
    "events": {
        "bonus": 0.35, "window_s": 3,
        "jump_air_s": 0.3,          # seconds in the air
        "crash_g": 3.5,             # a jolt this hard, then (nearly) stopped
        "stop_drop_ms": 5.0,        # speed falls this much (m/s) within 3 s, to under 1.5 m/s
        "burst_ms": 5.0,            # speed rises this much within 3 s
        "top_speed_ms": 8.0,        # a clip's top speed counts if at least this and the trip's top 5%
        "settle_cam": 1.5,          # camera moving this much (px/frame) for 8 s, then still for 3 s
    },
    "review": {
        "strong_share": 0.35,     # each day's best picks (by score) labelled strong; the rest are maybes
        "chapter_gap_min": 30,    # a gap this long between videos starts a new chapter
        "chapter_move_km": 2.0,   # so does moving this far between videos (GoPro GPS)
        "skim_s": 3.5,            # skim mode plays this much around each pick's best second
        "skim_speed": 1.5,
        "lookalike_dist": 0.05,   # scenery picks this alike (0-1, small stills) are folded under the best one
        "lookalike_cos": 0.93,    # with the picture add-on: this similar (0-1) counts as a look-alike
        "opinion_weight": 0.02,   # how much a second-opinion rating (1-10) moves a pick in the order: a tie-breaker
    },
    # Picture and sound add-on (`hlf ai install`). Phrases are plain descriptions; edit them freely, nothing is re-read.
    "ai": {
        "enabled": True,          # picture and sound add-on, when installed
        "second_opinion": True,   # second opinion on the top picks, when installed (`hlf opinion --install`)
        "opinion_per_day": 50,    # how many of each day's best picks get one
    },
    "content": {
        "picture": {
            "common": ["people smiling", "a group of friends", "a dog", "a beautiful mountain view", "a sunset",
                       "a lake", "a waterfall", "wildlife"],
            "mtb": ["a mountain biker jumping", "a person riding a mountain bike on a forest trail",
                    "a mountain bike trail through trees"],
            "snowboard": ["a snowboarder in the air", "a snowboarder carving down a ski slope", "snowy mountains"],
            "skiing": ["a skier in the air", "a skier on a ski slope", "snowy mountains"],
            "roadtrip": ["a scenic road through mountains", "a winding road", "a coastal road", "a desert highway"],
            "offroad": ["a truck driving off-road on a dirt trail", "a rocky trail", "a vehicle crossing a river"],
            "hiking": ["a hiking trail with a view", "a mountain summit", "hikers on a trail"],
            "water": ["kayaking on a lake", "a boat on the water", "people swimming", "waves on a beach"],
            "city": ["a busy city street", "a city skyline", "a street market"],
            "pickleball": ["people playing pickleball", "a pickleball rally at the net"],
            "travel": ["a famous landmark", "people enjoying a meal together", "a pretty old town"],
        },
        "picture_avoid": ["the inside of a car", "a car dashboard", "the ground", "a blurry photo", "a dark photo",
                          "the inside of a pocket", "a ceiling", "an empty parking lot"],
        "sound": ["people laughing", "people cheering", "people shouting with excitement", "applause",
                  "a dog barking", "an engine revving", "a splash of water", "people talking excitedly"],
        "sound_avoid": ["wind noise", "road noise inside a car", "silence", "a steady background hum", "rain"],
    },
    "airtime": {"low_g": 0.35, "min_s": 0.3},
    "bonus": {"hilight": 0.4, "hilight_window_s": 5},
    "decode": {"proxy_height": 540, "frame_width": 384, "small_fps": 4},
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load(home: Path) -> dict:
    p = home / "settings.json"
    over = json.loads(p.read_text()) if p.exists() else {}
    return _deep_merge(DEFAULTS, over)


def get_key(settings: dict, dotted: str):
    cur = settings
    for part in dotted.split("."):
        cur = cur[part]
    return cur


def _parse_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def set_key(home: Path, dotted: str, raw_value: str, reason: str) -> tuple:
    """Override one setting, log it, and return (old, new)."""
    current = load(home)
    old = get_key(current, dotted)  # raises KeyError for unknown keys
    new = _parse_value(raw_value)
    p = home / "settings.json"
    over = json.loads(p.read_text()) if p.exists() else {}
    cur = over
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = new
    p.write_text(json.dumps(over, indent=2))
    log = home / "tuning-log.md"
    if not log.exists():
        log.write_text("# Tuning log\n\n| When | Setting | Old | New | Reason |\n| --- | --- | --- | --- | --- |\n")
    with log.open("a") as f:
        when = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        f.write(f"| {when} | {dotted} | {json.dumps(old)} | {json.dumps(new)} | {reason} |\n")
    return old, new


def reset(home: Path, reason: str) -> None:
    p = home / "settings.json"
    if p.exists():
        p.rename(home / f"settings.{dt.datetime.now():%Y%m%d-%H%M%S}.bak.json")
    log = home / "tuning-log.md"
    with log.open("a") as f:
        f.write(f"| {dt.datetime.now():%Y-%m-%d %H:%M} | ALL | overrides | defaults | {reason} |\n")


# ---------------------------------------------------------------- activities

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")


def activities(profile: str | None) -> list[str]:
    """A trip's activities, stored as 'roadtrip,offroad'."""
    return [a.strip() for a in (profile or "mtb").split(",") if a.strip()] or ["mtb"]


def label(acts) -> str:
    if isinstance(acts, str):
        acts = activities(acts)
    return " + ".join(acts)


def normalize_name(raw: str) -> str:
    """'Scenic Drive' -> 'scenic-drive'."""
    return re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")


def unknown(home: Path, acts) -> list[str]:
    known = load(home)["profiles"]
    return [a for a in acts if a not in known]


def add_profile(home: Path, name: str, like: str | None, reason: str) -> dict:
    """Save a new activity whose weights start from `like` (or an even mix) and log it."""
    name = normalize_name(name)
    if not NAME_RE.match(name):
        raise ValueError("Use letters, numbers and dashes (up to 30), like scenic-drive.")
    current = load(home)
    if name in current["profiles"]:
        raise ValueError(f"There's already an activity called {name}.")
    if like and like not in current["profiles"]:
        raise ValueError(f"Unknown activity to copy: {like}")
    weights = dict(current["profiles"][like]) if like else _w(**{k: 1 for k in COMPONENTS})
    note = f"your own, started like {like}" if like else "your own, an even mix"
    home.mkdir(parents=True, exist_ok=True)
    p = home / "settings.json"
    over = json.loads(p.read_text()) if p.exists() else {}
    over.setdefault("profiles", {})[name] = weights
    over.setdefault("profile_notes", {})[name] = note
    p.write_text(json.dumps(over, indent=2))
    log = home / "tuning-log.md"
    if not log.exists():
        log.write_text("# Tuning log\n\n| When | Setting | Old | New | Reason |\n| --- | --- | --- | --- | --- |\n")
    with log.open("a") as f:
        f.write(f"| {dt.datetime.now():%Y-%m-%d %H:%M} | profiles.{name} | (new) | like {like or 'even mix'} | {reason} |\n")
    return weights
