"""Optional add-on: see and hear what's in the footage, all on this Mac.

Pictures: SigLIP turns each second's still into an embedding that can be compared with phrases
("a mountain view", "a dog"). Sounds: CLAP does the same for 3-second stretches of audio
("people cheering", "an engine revving"). Embeddings are stored per clip, so phrases can change
without re-reading anything; they also power search and look-alike folding.

Turn it on with `hlf ai install` (PyTorch + Hugging Face Transformers + two free models, about 2 GB).
Without it, everything else works as before.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

IMAGE_MODEL = "google/siglip-base-patch16-224"
AUDIO_MODEL = "laion/clap-htsat-fused"
CONTENT_V = "v1"
PACKAGES = ["torch", "transformers", "sentencepiece", "protobuf"]
AUDIO_SR = 48000          # what CLAP was trained on
WINDOW_S = 3              # each second's sound is judged from the 3 s around it


def available() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


def enabled(settings) -> bool:
    """Installed, switched on in settings (ai.enabled), and not turned off with HLF_AI=0."""
    return available() and settings.get("ai", {}).get("enabled", True) and os.environ.get("HLF_AI", "1") != "0"


def embed_dir(home: Path) -> Path:
    d = home / "embeds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_embeds(home: Path, cid: int, kind: str) -> np.ndarray | None:
    """kind: "img" (one row per second) or "aud" (one row per second)."""
    p = home / "embeds" / f"{cid}.{kind}.npy"
    if not p.exists():
        return None
    try:
        return np.load(p).astype(np.float32)
    except Exception:
        return None


def _features(out):
    """Transformers versions differ: a tensor, or an output object holding the pooled embedding."""
    for k in ("image_embeds", "text_embeds", "audio_embeds", "pooler_output"):
        v = getattr(out, k, None)
        if v is not None:
            return v
    return out


class Models:
    """Loads each model the first time it is needed and keeps it. Runs on the Mac's GPU (MPS) when it can."""

    def __init__(self, image_id: str = IMAGE_MODEL, audio_id: str = AUDIO_MODEL, device: str | None = None,
                 log=print):
        import torch
        self.torch = torch
        self.image_id, self.audio_id = image_id, audio_id
        self.device = device or ("mps" if torch.backends.mps.is_available() else "cpu")
        self.log = log
        self._im = self._ip = self._am = self._ap = None

    @staticmethod
    def _load(cls_model, cls_proc, model_id):
        try:
            return cls_model.from_pretrained(model_id, local_files_only=True), \
                cls_proc.from_pretrained(model_id, local_files_only=True)
        except Exception:   # not downloaded yet
            return cls_model.from_pretrained(model_id), cls_proc.from_pretrained(model_id)

    def image_model(self):
        if self._im is None:
            from transformers import AutoModel, AutoProcessor
            self.log(f"  loading picture model ({self.image_id})")
            m, p = self._load(AutoModel, AutoProcessor, self.image_id)
            self._im, self._ip = m.to(self.device).eval(), p
        return self._im, self._ip

    def audio_model(self):
        if self._am is None:
            from transformers import ClapModel, ClapProcessor
            self.log(f"  loading sound model ({self.audio_id})")
            m, p = self._load(ClapModel, ClapProcessor, self.audio_id)
            self._am, self._ap = m.to(self.device).eval(), p
        return self._am, self._ap

    def _norm(self, t) -> np.ndarray:
        t = _features(t)
        t = t / t.norm(dim=-1, keepdim=True).clamp_min(1e-8)
        return t.detach().float().cpu().numpy()

    def images(self, pictures, batch: int = 32) -> np.ndarray:
        m, p = self.image_model()
        out = []
        with self.torch.no_grad():
            for i in range(0, len(pictures), batch):
                inp = p(images=pictures[i:i + batch], return_tensors="pt").to(self.device)
                out.append(self._norm(m.get_image_features(pixel_values=inp["pixel_values"])))
        return np.concatenate(out) if out else np.zeros((0, 0), np.float32)

    def image_texts(self, phrases: list[str]) -> np.ndarray:
        m, p = self.image_model()
        with self.torch.no_grad():
            inp = p(text=phrases, padding="max_length", return_tensors="pt").to(self.device)
            return self._norm(m.get_text_features(input_ids=inp["input_ids"]))

    def image_calibration(self) -> tuple[float, float]:
        """SigLIP's own scale and bias, so similarity becomes a 0..1 "how likely" per phrase."""
        m, _ = self.image_model()
        scale = float(m.logit_scale.exp().item()) if hasattr(m, "logit_scale") else 10.0
        bias = float(m.logit_bias.item()) if hasattr(m, "logit_bias") else -10.0
        return scale, bias

    def sounds(self, windows: list[np.ndarray], batch: int = 16) -> np.ndarray:
        m, p = self.audio_model()
        out = []
        with self.torch.no_grad():
            for i in range(0, len(windows), batch):
                chunk = windows[i:i + batch]
                try:
                    inp = p(audio=chunk, sampling_rate=AUDIO_SR, return_tensors="pt")
                except (TypeError, ValueError):
                    inp = p(audios=chunk, sampling_rate=AUDIO_SR, return_tensors="pt")
                inp = {k: v.to(self.device) for k, v in inp.items() if k in ("input_features", "is_longer")}
                out.append(self._norm(m.get_audio_features(**inp)))
        return np.concatenate(out) if out else np.zeros((0, 0), np.float32)

    def sound_texts(self, phrases: list[str]) -> np.ndarray:
        m, p = self.audio_model()
        with self.torch.no_grad():
            inp = p(text=phrases, padding=True, return_tensors="pt")
            inp = {k: v.to(self.device) for k, v in inp.items() if k in ("input_ids", "attention_mask")}
            return self._norm(m.get_text_features(**inp))


# ---------------------------------------------------------------- per clip: embeddings for every second

def _windows(wav: Path, n: int) -> list[np.ndarray]:
    """The WINDOW_S seconds around each second, at 48 kHz (CLAP's rate)."""
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return []
    t_new = np.arange(int(len(x) / sr * AUDIO_SR)) / AUDIO_SR
    x = np.interp(t_new, np.arange(len(x)) / sr, x).astype(np.float32)
    half = WINDOW_S * AUDIO_SR // 2
    out = []
    for s in range(n):
        c = int((s + 0.5) * AUDIO_SR)
        seg = x[max(0, c - half):c + half]
        out.append(seg if seg.size >= AUDIO_SR // 4 else np.zeros(AUDIO_SR, np.float32))
    return out


def wanted(image_id: str = IMAGE_MODEL, audio_id: str = AUDIO_MODEL) -> str:
    return f"{CONTENT_V}:{image_id}:{audio_id}"


def is_current(con, cid: int, want: str | None = None) -> bool:
    r = con.execute("SELECT status, detail FROM signal_runs WHERE clip_id=? AND stage='content'", (cid,)).fetchone()
    return bool(r and r["status"] == "done" and r["detail"] == (want or wanted()))


def run_content(con, home: Path, clip, models: Models, log=print) -> None:
    """Picture embeddings for each second's still and sound embeddings for each second's audio."""
    from PIL import Image
    from . import analyze, db
    cid = clip["id"]
    want = wanted(models.image_id, models.audio_id)
    if is_current(con, cid, want):
        return
    d = analyze.work_dirs(home, cid)
    n = max(1, math.ceil(clip["duration"]))
    jpgs = sorted(d["frames_clip"].glob("*.jpg"))[:n]
    if jpgs:
        pics = []
        for j in jpgs:
            with Image.open(j) as im:
                pics.append(im.convert("RGB"))
        np.save(embed_dir(home) / f"{cid}.img.npy", models.images(pics).astype(np.float16))
    wav = d["audio"] / f"{cid}.wav"
    if clip["has_audio"] and wav.exists():
        win = _windows(wav, n)
        if win:
            np.save(embed_dir(home) / f"{cid}.aud.npy", models.sounds(win).astype(np.float16))
    db.set_stage(con, cid, "content", "done", want)


# ---------------------------------------------------------------- phrases: cached text embeddings

class Phrases:
    """Text embeddings for phrases, cached on disk so scoring doesn't need to load a model when nothing changed."""

    def __init__(self, home: Path, models_factory):
        self.path = embed_dir(home) / "phrases.json"
        self.factory = models_factory
        self._models = None
        try:
            self.cache = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cache = {}

    def _m(self):
        if self._models is None:
            self._models = self.factory()
        return self._models

    def get(self, kind: str, phrases: list[str]) -> np.ndarray:
        """kind: "img" (SigLIP text side) or "aud" (CLAP text side)."""
        key = f"{kind}:{IMAGE_MODEL if kind == 'img' else AUDIO_MODEL}"
        bucket = self.cache.setdefault(key, {})
        todo = [p for p in phrases if p not in bucket]
        if todo:
            m = self._m()
            vecs = m.image_texts(todo) if kind == "img" else m.sound_texts(todo)
            for p, v in zip(todo, vecs):
                bucket[p] = [round(float(x), 5) for x in v]
            if kind == "img" and "_calibration" not in self.cache:
                self.cache["_calibration"] = list(m.image_calibration())
            self.path.write_text(json.dumps(self.cache))
        return np.array([bucket[p] for p in phrases], dtype=np.float32)

    def calibration(self) -> tuple[float, float]:
        if "_calibration" not in self.cache:
            self.cache["_calibration"] = list(self._m().image_calibration())
            self.path.write_text(json.dumps(self.cache))
        return tuple(self.cache["_calibration"])


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def picture_scores(img: np.ndarray, pos: np.ndarray, neg: np.ndarray, cal) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per second: how much it looks like the wanted phrases rather than the unwanted ones (a margin),
    how likely the best wanted phrase is (0..1, SigLIP's own calibration), and which phrase that was."""
    scale, bias = cal
    lp = img @ pos.T * scale + bias
    best = lp.argmax(axis=1)
    top = lp.max(axis=1)
    margin = top - ((img @ neg.T * scale + bias).max(axis=1) if len(neg) else 0.0)
    return margin, _sigmoid(top), best


def sound_scores(aud: np.ndarray, pos: np.ndarray, neg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per second: how much the sound is like the wanted phrases rather than wind, road noise or hum."""
    sp = aud @ pos.T
    best = sp.argmax(axis=1)
    margin = sp.max(axis=1) - (aud @ neg.T).max(axis=1) if len(neg) else sp.max(axis=1)
    return margin, best


def search(home: Path, clips, query_vec: np.ndarray, kind: str, limit: int = 30, gap_s: int = 6) -> list[dict]:
    """The best-matching seconds across the clips, one per moment (nothing within gap_s of a better one)."""
    hits = []
    for c in clips:
        e = load_embeds(home, c["id"], kind)
        if e is None or not len(e):
            continue
        sim = e @ query_vec
        for k in np.argsort(-sim)[: limit * 2]:
            hits.append((float(sim[k]), c, int(k)))
    hits.sort(key=lambda h: -h[0])
    out: list[dict] = []
    for sim, c, k in hits:
        if any(o["clip_id"] == c["id"] and abs(o["t"] - k) < gap_s for o in out):
            continue
        out.append({"clip_id": c["id"], "t": k, "sim": round(sim, 4)})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- install

def install(log=print) -> bool:
    """Install the packages into this Python, then download both models (about 2 GB in all)."""
    log("Installing PyTorch and Hugging Face Transformers (a few hundred MB)...")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", *PACKAGES])
    if r.returncode != 0:
        log("Install failed; see the messages above.")
        return False
    importlib.invalidate_caches()
    log("Downloading the picture model (SigLIP, about 800 MB) and the sound model (CLAP, about 600 MB)...")
    m = Models(log=log)
    m.image_model()
    m.audio_model()
    log(f"Done. Models run on: {m.device}.")
    return True
