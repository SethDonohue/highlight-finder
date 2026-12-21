"""Shared made-up footage for the tests. Needs ffmpeg. No real footage ever goes in this repo."""
import os
import subprocess
from pathlib import Path

os.environ.setdefault("HLF_AI", "0")   # the picture and sound add-on is tested with stand-in models only

import pytest


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def footage(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("footage") / "day1"
    d.mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    # one GoPro recording split into two chapter files, with a loud moment at 25-28 s
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=40", "-f", "lavfi",
       "-i", "sine=frequency=300:duration=40", "-filter_complex",
       "[1:a]volume='if(between(t,25,28),8,0.05)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
       *x264, "-c:a", "aac", str(d / "GX010042.MP4"))
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=15", "-f", "lavfi",
       "-i", "anoisesrc=d=15:a=0.02", *x264, "-c:a", "aac", str(d / "GX020042.MP4"))
    # lens covered
    ff("-f", "lavfi", "-i", "color=c=black:size=640x360:rate=30:duration=10", *x264, str(d / "GX010043.MP4"))
    # accidental tap
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2", *x264, str(d / "GX010044.MP4"))
    # phone clip: static, then action with a yell
    ff("-f", "lavfi", "-i", "color=c=gray:size=360x640:rate=30:duration=20", "-f", "lavfi",
       "-i", "testsrc2=size=360x640:rate=30:duration=15", "-f", "lavfi", "-i", "anoisesrc=d=35:a=0.01",
       "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v];[2:a]volume='if(between(t,27,29),30,1)':eval=frame[a]",
       "-map", "[v]", "-map", "[a]", *x264, "-c:a", "aac", str(d / "20261001_141500.mp4"))
    return d.parent


@pytest.fixture(scope="session")
def drive_footage(tmp_path_factory) -> Path:
    """A made-up trip mixing a calm scenic drive with a busy, loud, colorless action clip.
    Scenic: a sky band over a slowly changing colorful fractal, no sound, little motion.
    Action: a moving black-and-white test pattern with loud bursts."""
    d = tmp_path_factory.mktemp("drive") / "day1"
    d.mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    ff("-f", "lavfi", "-i", "color=c=0x8EC9F0:size=640x140:rate=30:duration=45",
       "-f", "lavfi", "-i", "mandelbrot=size=640x220:rate=30:end_scale=0.6", "-f", "lavfi",
       "-i", "anullsrc=r=48000:cl=mono", "-filter_complex", "[1:v]trim=duration=45,setpts=PTS-STARTPTS[m];[0:v][m]vstack[v]",
       "-map", "[v]", "-map", "2:a", "-t", "45", *x264, "-c:a", "aac", str(d / "20261005_101000.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=45",
       "-f", "lavfi", "-i", "anoisesrc=d=45:a=0.02", "-filter_complex",
       "[0:v]hue=s=0[v];[1:a]volume='if(lt(mod(t,9),2),25,1)':eval=frame[a]", "-map", "[v]", "-map", "[a]",
       "-t", "45", *x264, "-c:a", "aac", str(d / "20261005_120000.mp4"))
    # a dull, unchanging gray shot: still junk (frozen and not scenic)
    ff("-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=30:duration=30", *x264, str(d / "20261005_130000.mp4"))
    return d.parent


@pytest.fixture(scope="session")
def upside_down_footage(tmp_path_factory) -> Path:
    """Two made-up outdoor shots, one filmed upside down (sky at the bottom)."""
    d = tmp_path_factory.mktemp("flip") / "day1"
    d.mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    scene = ("color=c=0x8EC9F0:size=640x140:rate=30:duration=20[sky];"
             "mandelbrot=size=640x220:rate=30:end_scale=0.6,trim=duration=20,setpts=PTS-STARTPTS[ground];"
             "[sky][ground]vstack")
    ff("-filter_complex", scene, "-t", "20", *x264, str(d / "20261006_090000.mp4"))
    ff("-filter_complex", scene + ",hflip,vflip", "-t", "20", *x264, str(d / "20261006_093000.mp4"))
    return d.parent


@pytest.fixture(scope="session")
def lookalike_footage(tmp_path_factory) -> Path:
    """One colorful view held for 40 s (its picks look alike) and a gray, busy test pattern."""
    d = tmp_path_factory.mktemp("lookalike") / "day1"
    d.mkdir()
    x264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    ff("-f", "lavfi", "-i", "smptehdbars=size=640x360:rate=30:duration=40", "-vf", "noise=alls=6:allf=t",
       *x264, str(d / "20261006_100000.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=40", "-vf", "hue=s=0", *x264,
       str(d / "20261006_100200.mp4"))
    return d.parent
