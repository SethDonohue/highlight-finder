"""Second opinion on the top picks, with a stand-in for the vision-language model (it only runs on Apple chips)."""
import shutil
import sqlite3

import pytest

from hlf import config, db, opinion, review
from hlf.cli import main

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def test_parse_answers():
    assert opinion.parse('{"rating": 8, "caption": "two riders jump a log"}') == (8, "two riders jump a log")
    assert opinion.parse('Sure! ```json\n{"rating": "6", "caption": "A calm lake."}\n```') == (6, "A calm lake")
    assert opinion.parse("Rating: 9\nCaption: sunset over the mountains") == (9, "sunset over the mountains")
    assert opinion.parse("I'd give it 3/10, nothing happens.")[0] == 3
    assert opinion.parse('{"rating": 42}') == (None, None)
    assert opinion.parse("no idea") == (None, None)


class FakeJudge:
    def __init__(self):
        self.calls = []

    def rate(self, images, prompt):
        self.calls.append((images, prompt))
        loud = "120000" in images[0] or "/3/" in images[0]
        return '{"rating": %d, "caption": "%s"}' % ((9, "busy pattern with noise") if loud else (4, "colorful fractal"))


@needs_ffmpeg
def test_opinions_rate_nudge_survive_rescoring(drive_footage, tmp_path):
    home = tmp_path / "home"
    main(["--home", str(home), "run", "--trip", "Drive", "--profile", "roadtrip,pickleball", str(drive_footage)])
    con = db.connect(home)
    trip = db.get_trip(con, "Drive")
    st = config.load(home)
    j = FakeJudge()
    r = opinion.run(con, home, trip, st, judge=j, per_day=2)
    assert r["rated"] == 2 and len(j.calls) == 2                            # only each day's best 2
    assert all(1 <= len(imgs) <= 3 and all(i.endswith(".jpg") for i in imgs) for imgs, _ in j.calls)
    assert any("pickleball" in p or "roadtrip" in p for _, p in j.calls)
    rated = con.execute("SELECT id, vlm_rating, vlm_caption, caption FROM segments WHERE vlm_rating IS NOT NULL").fetchall()
    assert len(rated) == 2 and all(x["caption"] == x["vlm_caption"] for x in rated)
    assert opinion.run(con, home, trip, st, judge=j, per_day=2)["rated"] == 0   # resumable: nothing left

    # your own caption wins over the model's, and both survive re-scoring
    con.execute("UPDATE segments SET caption='my title' WHERE id=?", (rated[0]["id"],))
    con.commit()
    main(["--home", str(home), "score", "--trip", "Drive"])
    after = con.execute("SELECT vlm_rating, vlm_caption, caption FROM segments WHERE vlm_rating IS NOT NULL").fetchall()
    assert len(after) == 2 and "my title" in [x["caption"] for x in after]


def test_rating_breaks_near_ties_only():
    rows = [{"id": 1, "strength": "strong", "score": 1.10, "vlm_rating": 2},
            {"id": 2, "strength": "strong", "score": 1.09, "vlm_rating": 9},
            {"id": 3, "strength": "strong", "score": 1.40, "vlm_rating": 1},
            {"id": 4, "strength": "maybe", "score": 2.00, "vlm_rating": 10}]
    assert [r["id"] for r in review.order(rows, "best")] == [3, 2, 1, 4]


def test_opinion_needs_apple_chip(monkeypatch):
    monkeypatch.setattr(opinion.sys, "platform", "linux")
    assert not opinion.supported() and not opinion.available()
    assert opinion.install(log=lambda *_: None) is False
