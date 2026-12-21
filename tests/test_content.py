"""The picture and sound add-on, with stand-in models (the real ones are a 2 GB download).

Stand-ins: a picture's embedding comes from its colors, a sound's from its loudness, and phrases map
to vectors the test chooses. The real Transformers code paths are checked with tiny random models
when PyTorch is installed."""
import hashlib
import shutil
import sqlite3
import threading
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from hlf import config, content, server
from hlf.cli import main

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-8)


def _seeded(text, d):
    rng = np.random.default_rng(int(hashlib.md5(text.encode()).hexdigest()[:8], 16))
    return _unit(rng.normal(size=d))


class FakeModels:
    image_id, audio_id, device = content.IMAGE_MODEL, content.AUDIO_MODEL, "cpu"
    _im = True
    texts: dict = {}
    loaded = 0

    def __init__(self, *a, **kw):
        FakeModels.loaded += 1

    def images(self, pics):
        return np.stack([_unit(np.asarray(p.convert("RGB").resize((4, 3)), dtype=np.float32).reshape(-1) / 255 + 0.01)
                         for p in pics])

    def image_texts(self, phrases):
        return np.stack([self.texts.get(p, _seeded(p, 36)) for p in phrases])

    def image_calibration(self):
        return 10.0, -5.0

    def sounds(self, windows):
        return np.stack([_unit([np.sqrt((w ** 2).mean()) * 20, np.abs(w).max(), 0.05, 0.05]) for w in windows])

    def sound_texts(self, phrases):
        return np.stack([self.texts.get(p, _seeded(p, 4)) for p in phrases])


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setenv("HLF_AI", "1")
    monkeypatch.setattr(content, "available", lambda: True)
    monkeypatch.setattr(content, "Models", FakeModels)
    FakeModels.texts = {}
    return FakeModels


def _serve(home):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.App(home, None)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _get(base, path):
    import json
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(base + path) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


@needs_ffmpeg
def test_embeddings_scoring_and_search(fake_ai, drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Drive", "--profile", "roadtrip,pickleball", str(drive_footage)])
    con = sqlite3.connect(home / "index.db")
    con.row_factory = sqlite3.Row
    clips = {r["name"]: r for r in con.execute("SELECT * FROM clips")}
    scenic, action = clips["20261005_101000"], clips["20261005_120000"]
    img = content.load_embeds(home, scenic["id"], "img")
    assert img is not None and len(img) == 45 and np.allclose(np.linalg.norm(img, axis=1), 1, atol=1e-2)
    assert content.load_embeds(home, action["id"], "aud") is not None   # it has a sound track
    assert all(content.is_current(con, c["id"]) for c in clips.values())
    assert FakeModels.loaded <= 2                  # once for the clips, once for the phrases (each loads lazily)
    assert (home / "embeds" / "phrases.json").exists()                     # phrases were scored and cached
    assert con.execute("SELECT COUNT(*) FROM segments").fetchone()[0] > 0

    # a second run reuses everything: no models needed
    FakeModels.loaded = 0
    main(["--home", str(home), "run", "--trip", "Drive"])
    assert FakeModels.loaded == 0

    # search: a phrase that means "this sky-over-fractal picture", and one that means "loud"
    FakeModels.texts["a photo of the colorful fractal"] = img[20]
    FakeModels.texts["a loud burst"] = _unit([20 * 0.3, 1.0, 0.05, 0.05])
    httpd, base = _serve(home)
    try:
        hits = _get(base, "/api/search?trip=Drive&q=the%20colorful%20fractal")
        assert hits and hits[0]["clip_id"] == scenic["id"] and hits[0]["found"]
        assert abs(hits[0]["peak_s"] - 20.5) <= 6 and hits[0]["start_s"] <= hits[0]["peak_s"] <= hits[0]["end_s"]
        snd = _get(base, "/api/search?trip=Drive&q=a%20loud%20burst&kind=sound")
        assert snd and snd[0]["clip_id"] == action["id"]
        st = _get(base, "/api/ai?trip=Drive")
        assert st["enabled"] and st["ready"] == st["clips"] == 3
    finally:
        httpd.shutdown(); httpd.server_close()


@needs_ffmpeg
def test_lookalikes_use_picture_embeddings(fake_ai, lookalike_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "LA", "--profile", "roadtrip", str(lookalike_footage)])
    con = sqlite3.connect(home / "index.db")
    con.row_factory = sqlite3.Row
    segs = {r["id"]: r for r in con.execute("SELECT * FROM segments")}
    for r in segs.values():   # every fold joins two picks whose pictures are alike by embedding
        if r["look_group"]:
            lead = segs[r["look_group"]]
            a = content.load_embeds(home, r["clip_id"], "img")[int(r["peak_s"])]
            b = content.load_embeds(home, lead["clip_id"], "img")[int(lead["peak_s"])]
            assert float(a @ b) >= config.DEFAULTS["review"]["lookalike_cos"]


def test_alike_and_named_parts():
    from hlf import score
    rv = config.DEFAULTS["review"]
    a, b, c = _unit([1, 0.02, 0]), _unit([1, 0, 0.02]), _unit([0, 1, 0])
    assert score._alike(a, b, rv) and not score._alike(a, c, rv)               # embeddings: cosine
    still = np.full((5, 8, 3), 0.5, np.float32)
    assert score._alike(still, still + 0.01, rv) and not score._alike(still, still + 0.2, rv)
    assert not score._alike(a, still, rv)                                      # never mix the two kinds
    s = {"content_best": np.array([0.0, 1.0]), "sound_best": np.array([-1.0, 2.0])}
    ph = {"picture": ["a dog", "a lake"], "sound": ["people laughing", "applause", "people cheering"]}
    assert score._named(s, 1, ph) == {"content": "shows a lake", "sound": "sounds like people cheering"}
    assert score._named(s, 0, ph) == {"content": "shows a dog"}
    assert score._named(s, 0, None) == {}


def test_search_needs_the_add_on(tmp_path, monkeypatch):
    monkeypatch.setenv("HLF_AI", "0")
    home = tmp_path / "home"
    from hlf import db
    con = db.connect(home)
    con.execute("INSERT INTO trips(name, profile) VALUES ('T','mtb')")
    con.commit()
    httpd, base = _serve(home)
    try:
        r = _get(base, "/api/search?trip=T&q=dog")
        assert r["setup"] and "hlf ai install" in r["error"]
        assert _get(base, "/api/ai?trip=T")["enabled"] is False
    finally:
        httpd.shutdown(); httpd.server_close()


def test_without_the_add_on_scores_are_unchanged():
    # "content" has a weight, but without the add-on it is simply unavailable and the rest keep their balance
    w = config.DEFAULTS["profiles"]["roadtrip"]
    rest = {k: v for k, v in w.items() if k != "content"}
    tot = sum(rest.values())
    assert abs(rest["scenery"] / tot - 35 / 100) < 1e-3 and abs(rest["novelty"] / tot - 25 / 100) < 1e-3


def test_picture_and_sound_scores():
    pos = np.stack([_unit([1, 0, 0]), _unit([0, 1, 0])])
    neg = np.stack([_unit([0, 0, 1])])
    img = np.stack([_unit([1, 0.1, 0]), _unit([0, 0.1, 1]), _unit([0.1, 1, 0])])
    margin, prob, best = content.picture_scores(img, pos, neg, (10.0, -5.0))
    assert margin[0] > 0 > margin[1] and list(best) == [0, 1, 1] and prob[0] > prob[1]
    m2, b2 = content.sound_scores(img, pos, neg)
    assert m2[0] > m2[1] and list(b2) == [0, 1, 1]


# ---------------------------------------------------------------- the real Transformers code paths, tiny models



@pytest.mark.skipif(not content.available(), reason="PyTorch and Transformers not installed")
def test_real_model_code_paths_with_tiny_models(monkeypatch):
    import torch
    from PIL import Image
    from transformers import (BatchFeature, ClapConfig, ClapFeatureExtractor, ClapModel, SiglipConfig, SiglipModel)
    try:
        from transformers import SiglipImageProcessorPil as ImageProc
    except ImportError:
        from transformers import SiglipImageProcessor as ImageProc

    siglip = SiglipModel(SiglipConfig(
        text_config=dict(hidden_size=32, intermediate_size=64, num_hidden_layers=1, num_attention_heads=2,
                         vocab_size=100, max_position_embeddings=16, projection_size=24),
        vision_config=dict(hidden_size=24, intermediate_size=64, num_hidden_layers=1, num_attention_heads=2,
                           image_size=32, patch_size=8)))
    clap = ClapModel(ClapConfig(
        text_config=dict(hidden_size=32, intermediate_size=64, num_hidden_layers=1, num_attention_heads=2,
                         vocab_size=100, max_position_embeddings=40),
        audio_config=dict(hidden_size=32, depths=[1, 1], num_attention_heads=[2, 2], patch_embeds_hidden_size=16,
                          enable_fusion=True, num_mel_bins=64, spec_size=256, window_size=8), projection_dim=16))

    class SigProc:   # the real image processor; a stand-in tokenizer (the real one is a download)
        ip = ImageProc(size={"height": 32, "width": 32})

        def __call__(self, images=None, text=None, padding=None, return_tensors=None):
            if images is not None:
                return self.ip(images=images, return_tensors="pt")
            return BatchFeature({"input_ids": torch.randint(0, 100, (len(text), 16))})

    class ClapProc:
        fe = ClapFeatureExtractor()

        def __call__(self, audio=None, text=None, sampling_rate=None, padding=None, return_tensors=None):
            if audio is not None:
                return self.fe(audio, sampling_rate=sampling_rate, return_tensors="pt")
            return BatchFeature({"input_ids": torch.randint(0, 100, (len(text), 8)),
                                 "attention_mask": torch.ones(len(text), 8, dtype=torch.long)})

    m = content.Models(device="cpu", log=lambda *_: None)
    m._im, m._ip, m._am, m._ap = siglip.eval(), SigProc(), clap.eval(), ClapProc()
    pics = [Image.new("RGB", (64, 36), (40 * i, 120, 60)) for i in range(3)]
    e = m.images(pics)
    t = m.image_texts(["a photo of a dog", "a photo of a lake"])
    assert e.shape == (3, 24) and t.shape == (2, 24)
    assert np.allclose(np.linalg.norm(e, axis=1), 1, atol=1e-4) and np.allclose(np.linalg.norm(t, axis=1), 1, atol=1e-4)
    scale, bias = m.image_calibration()
    assert scale > 0
    s = m.sounds([np.zeros(content.AUDIO_SR * 3, np.float32), np.random.randn(content.AUDIO_SR * 3).astype(np.float32) * .1])
    st = m.sound_texts(["people cheering"])
    assert s.shape == (2, 16) and st.shape == (1, 16)
