"""
Echter Render-Test mit FFmpeg (langsam, ca. 1 Minute).
Läuft nur mit:  uv run pytest -m slow
"""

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


@pytest.fixture
def media(tmp_path):
    for name in ("slaughter_1", "slaughter_2", "distribution_1"):
        ffmpeg("-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
               "-f", "lavfi", "-i", "sine=duration=2", "-shortest",
               "-c:v", "libx264", "-c:a", "aac", str(tmp_path / f"{name}.mp4"))
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=800x600", "-frames:v", "1", str(tmp_path / "flyer_1.jpg"))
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
    assert duration > 6  # 2 Flyer + Afrika + 3 Clips + Danke
    assert not list(media.glob("*_fixed*")), "Zwischenkopien werden gelöscht"


def test_broken_video_gives_clear_error(media):
    with pytest.raises(UserFacingError, match="Schlachtungsvideo 2 konnte nicht gelesen werden"):
        assemble_video([media / "flyer_1.jpg"], [],
                       [media / "slaughter_1.mp4", media / "broken_1.mp4"], [], media / "out.mp4")
    assert not list(media.glob("*_fixed*")), "auch nach Fehler keine Zwischenkopien"


def test_missing_required_media():
    with pytest.raises(UserFacingError, match="Flyer"):
        assemble_video([], [], [], [], None)
