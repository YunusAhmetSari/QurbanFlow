"""
Echter Render-Test mit FFmpeg (langsam, einige Sekunden bis 1 Minute).
Läuft nur mit:  uv run pytest -m slow
"""

import json
import shutil
import subprocess

import pytest

from core.errors import UserFacingError
from core.video_assembler import assemble_video

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg nicht installiert"),
]


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height,duration:format=duration", "-of", "json", str(path)],
        capture_output=True, check=True,
    ).stdout
    return json.loads(out)


@pytest.fixture
def media(tmp_path):
    for name in ("slaughter_1", "slaughter_2", "distribution_1"):
        ffmpeg("-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
               "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
               "-c:v", "libx264", "-c:a", "aac", str(tmp_path / f"{name}.mp4"))
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=800x600", "-frames:v", "1", str(tmp_path / "flyer_1.jpg"))
    # Hochkant-Video ohne Ton (wie manche Handy-Videos)
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=2:size=360x640:rate=30",
           "-c:v", "libx264", str(tmp_path / "portrait_silent.mp4"))
    ffmpeg("-f", "lavfi", "-i", "color=c=green:s=600x900", "-frames:v", "1", str(tmp_path / "animal_1.png"))
    (tmp_path / "broken_1.mp4").write_text("kein Video")
    return tmp_path


def test_render_with_multiple_files(media):
    out, thumb, duration, w, h = assemble_video(
        [media / "flyer_1.jpg", media / "flyer_1.jpg"],
        [],
        [media / "slaughter_1.mp4", media / "slaughter_2.mp4"],
        [media / "distribution_1.mp4"],
        media / "out.mp4",
    )
    assert out.exists() and thumb.exists()
    assert (w, h) == (1280, 720)
    # 2 Flyer à 5 s + Afrika 5 s + 3 Clips à 2 s + Danke-Clip (~5 s)
    assert 25 < duration < 28, duration
    info = probe(out)
    kinds = [s["codec_type"] for s in info["streams"]]
    assert kinds.count("video") == 1 and kinds.count("audio") == 1
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (video["width"], video["height"]) == (1280, 720)
    # Ton und Bild gleich lang → kein Versatz am Ende
    assert abs(float(video["duration"]) - float(audio["duration"])) < 0.25
    assert not [p for p in media.iterdir() if p.name.startswith(".render_")], "Arbeitsordner wird gelöscht"


def test_render_with_animal_photo_and_silent_portrait_video(media):
    out, thumb, duration, w, h = assemble_video(
        [media / "flyer_1.jpg"], [media / "animal_1.png"],
        [media / "portrait_silent.mp4"], [], media / "out2.mp4",
    )
    assert out.exists() and thumb.exists()
    # Flyer 5 + Afrika 5 + Tier 5 + Video 2 + Danke ~5
    assert 21 < duration < 24, duration
    kinds = [s["codec_type"] for s in probe(out)["streams"]]
    assert "audio" in kinds, "Video ohne Ton bekommt eine stille Tonspur"


def test_broken_video_gives_clear_error(media):
    with pytest.raises(UserFacingError, match="Schlachtungsvideo 2 konnte nicht gelesen werden"):
        assemble_video([media / "flyer_1.jpg"], [],
                       [media / "slaughter_1.mp4", media / "broken_1.mp4"], [], media / "out.mp4")
    assert not [p for p in media.iterdir() if p.name.startswith(".render_")], "auch nach Fehler aufgeräumt"
    assert not (media / "out.mp4").exists()


def test_missing_required_media():
    with pytest.raises(UserFacingError, match="Flyer"):
        assemble_video([], [], [], [], None)
