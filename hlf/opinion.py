"""Optional: a second opinion on the top picks from a local vision-language model.

Qwen2.5-VL (3B, 4-bit) runs through MLX-VLM on Apple-chip Macs, on the Mac itself. It looks at
three stills from each of the best picks per day, rates the pick 1-10 as a highlight and writes a
short caption. The rating nudges the order of picks (it breaks ties; it doesn't decide anything),
and the caption becomes the pick's title unless you've written one.

Turn it on with `hlf opinion --install` (MLX-VLM and the model, about 3 GB). The model is free for
personal, non-commercial use (Qwen research license).
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

from . import config, db

MODEL = "mlx-community/Qwen2.5-VL-3B-Instruct-4bit"
PROMPT = ("These are {n} stills, in order, from a {sec:.0f}-second clip filmed on a {activity} trip. "
          "How good would this clip be as a highlight in the trip's edited video? "
          "Dull clips show a dashboard, the ground, a blurry view or nothing happening; "
          "great clips show something exciting, beautiful or funny. "
          'Answer only with JSON like {{"rating": 7, "caption": "two riders jump a log"}}: '
          "a rating from 1 to 10 and a caption of at most 8 words saying what happens.")


def supported() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def available() -> bool:
    return supported() and importlib.util.find_spec("mlx_vlm") is not None


def enabled(settings) -> bool:
    return available() and os.environ.get("HLF_AI", "1") != "0" and settings.get("ai", {}).get("second_opinion", True)


class Judge:
    """Loads the model once; rate() returns the model's raw answer for a few stills."""

    def __init__(self, model_id: str = MODEL, log=print):
        from mlx_vlm import generate, load
        from mlx_vlm.prompt_utils import apply_chat_template
        from mlx_vlm.utils import load_config
        log(f"  loading {model_id} (the first time downloads about 3 GB)")
        self.model, self.processor = load(model_id)
        self.config = load_config(model_id)
        self._generate, self._template = generate, apply_chat_template

    def rate(self, images: list[str], prompt: str) -> str:
        formatted = self._template(self.processor, self.config, prompt, num_images=len(images))
        out = self._generate(self.model, self.processor, formatted, images, max_tokens=60, verbose=False)
        return str(getattr(out, "text", out))


def parse(text: str) -> tuple[int | None, str | None]:
    """(rating 1-10, caption) from the model's answer: JSON if it gave JSON, else the first number and words."""
    rating = caption = None
    m = re.search(r"\{.*?\}", text, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            rating, caption = d.get("rating"), d.get("caption")
        except (ValueError, AttributeError):
            pass
    if rating is None:
        m = re.search(r"rating\W{0,4}(\d{1,2})", text, re.I) or re.search(r"\b(\d{1,2})\s*/\s*10\b", text)
        rating = m.group(1) if m else None
    if caption is None:
        m = re.search(r'caption\W{0,4}"?([^"\n}]+)', text, re.I)
        caption = m.group(1) if m else None
    try:
        rating = int(round(float(rating))) if rating is not None else None
    except (TypeError, ValueError):
        rating = None
    if rating is not None and not 1 <= rating <= 10:
        rating = None
    if caption:
        caption = " ".join(str(caption).split()[:10]).strip(" .\"'")[:80] or None
    return rating, caption


def _stills(home: Path, seg) -> list[str]:
    """Three stills spread over the pick (its best second in the middle)."""
    a, b = seg["start_s"], seg["end_s"]
    mid = seg["peak_s"] if seg["peak_s"] is not None else (a + b) / 2
    out = []
    for t in (a + 0.15 * (b - a), mid, b - 0.15 * (b - a)):
        f = home / "frames" / str(seg["clip_id"]) / f"{int(max(0, t)) + 1:05d}.jpg"
        if f.exists() and str(f) not in out:
            out.append(str(f))
    return out


def run(con, home: Path, trip, settings, judge=None, per_day: int | None = None, redo: bool = False, log=print) -> dict:
    """Rate the best picks of each day that haven't been rated yet (resumable: stop any time)."""
    per_day = per_day or settings.get("ai", {}).get("opinion_per_day", 50)
    acts = config.activities(trip["profile"])
    rows = con.execute(
        "SELECT s.*, c.creation_time, c.name clip_name FROM segments s JOIN clips c ON c.id=s.clip_id "
        "WHERE c.trip_id=? AND s.status='proposed' AND c.bucket NOT IN ('rejected','suggested_reject') "
        "ORDER BY (s.strength='strong') DESC, s.score DESC", (trip["id"],)).fetchall()
    by_day: dict = {}
    for r in rows:
        by_day.setdefault((r["creation_time"] or "")[:10], []).append(r)
    todo = [r for items in by_day.values() for r in items[:per_day] if redo or r["vlm_rating"] is None]
    done = failed = 0
    if not todo:
        return {"rated": 0, "failed": 0, "left": 0}
    judge = judge or Judge(log=log)
    for i, r in enumerate(todo, 1):
        imgs = _stills(home, r)
        if not imgs:
            continue
        why = r["why"] or ""
        act = why.split(":", 1)[0] if ":" in why and why.split(":", 1)[0] in acts else " and ".join(acts)
        try:
            rating, caption = parse(judge.rate(imgs, PROMPT.format(n=len(imgs), sec=r["end_s"] - r["start_s"],
                                                                  activity=act.replace("_", " "))))
        except Exception as e:
            log(f"  [{i}/{len(todo)}] {r['clip_name']}: failed ({e})")
            failed += 1
            continue
        if rating is None:
            failed += 1
            continue
        con.execute("UPDATE segments SET vlm_rating=?, vlm_caption=?, "
                    "caption=CASE WHEN caption IS NULL OR caption='' OR caption=vlm_caption THEN ? ELSE caption END "
                    "WHERE id=?", (rating, caption, caption, r["id"]))
        con.commit()
        done += 1
        log(f"  [{i}/{len(todo)}] {r['clip_name']} {r['start_s']:.0f}-{r['end_s']:.0f}s: {rating}/10"
            + (f" · {caption}" if caption else ""))
    return {"rated": done, "failed": failed, "left": len(todo) - done - failed}


def install(log=print) -> bool:
    if not supported():
        log("The second opinion needs a Mac with an Apple chip (M1 or newer).")
        return False
    log("Installing MLX-VLM...")
    if subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "mlx-vlm"]).returncode != 0:
        log("Install failed; see the messages above.")
        return False
    importlib.invalidate_caches()
    Judge(log=log)
    log("Done. Run: hlf opinion --trip NAME")
    return True
