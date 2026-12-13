"""
QurbanFlow – Video-Assembly-Pipeline (direkt mit FFmpeg)

Baut das fertige Kurban-Video nach festem Schema zusammen:

Videospur:
   1. Flyer (1 oder mehr Bilder → je ein Standbild)     | Audio: Song A
   2. Afrika-Clip (fest, max. 5 s)                      | Audio: Song A
   3. [Optional] Opfertier+Flyer (0 oder mehr Bilder)   | Audio: Song A
   4. Schlachtungsvideos (1 oder mehr)                  | Audio: Original
   5. [Optional] Verteilungsvideos (0 oder mehr)        | Audio: Original
   6. Danke-Clip (fest)                                 | Audio: Song B

Ablauf:
  - Jeder Teil wird mit FFmpeg einzeln in ein einheitliches Format gebracht
    (Auflösung, Bildrate, Codec, Tonformat). Bilder/Videos werden dabei
    eingepasst und mit schwarzen Rändern zentriert (Scale + Pad).
  - Teil 1-3 bilden zusammen das "Intro": Song A läuft durchgehend darüber und
    wird genau auf dessen Länge gekürzt (oder wiederholt, falls er zu kurz ist).
  - Am Ende werden alle Teile ohne erneutes Kodieren aneinandergehängt.

Das ist um ein Vielfaches schneller als das frühere Rendern Bild für Bild in
Python (MoviePy) und braucht kaum Arbeitsspeicher.
"""

import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

from core.errors import UserFacingError

from config import (
    AFRICA_CLIP,
    THANKS_CLIP,
    SONG_A,
    SONG_B,
    FLYER_STILL_DURATION,
    ANIMAL_STILL_DURATION,
    VIDEO_WIDTH,
    VIDEO_HEIGHT,
    VIDEO_FPS,
)

logger = logging.getLogger(__name__)

# Zielauflösung für alle Clips
TARGET_W = VIDEO_WIDTH
TARGET_H = VIDEO_HEIGHT

# Länge des Afrika-Clips im Video (Sekunden)
AFRICA_MAX_DURATION = 5.0

# Einheitliches Ausgabeformat aller Teile – muss überall gleich sein,
# damit die Teile am Ende ohne erneutes Kodieren verbunden werden können
AUDIO_RATE = 48000
VIDEO_ENCODE_ARGS = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
    "-maxrate", "3000k", "-bufsize", "6000k",
    "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
    "-video_track_timescale", str(VIDEO_FPS * 1000),
]
AUDIO_ENCODE_ARGS = ["-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_RATE), "-ac", "2"]

# Einpassen in die Zielgröße, zentriert auf Schwarz, quadratische Pixel, feste Bildrate
FIT_FILTER = (
    f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=decrease,"
    f"pad={TARGET_W}:{TARGET_H}:(ow-iw)/2:(oh-ih)/2:color=black,"
    f"setsar=1,fps={VIDEO_FPS},format=yuv420p"
)


class FFmpegError(Exception):
    """FFmpeg ist mit einem Fehler beendet worden."""

    def __init__(self, message: str, stderr: str = ""):
        super().__init__(message)
        self.stderr = stderr


def _run_ffmpeg(args: list, what: str) -> None:
    """Führt FFmpeg aus; wirft FFmpegError mit den letzten Fehlerzeilen."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args]
    result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if result.returncode != 0:
        tail = "\n".join(result.stderr.decode("utf-8", errors="replace").strip().splitlines()[-5:])
        logger.error(f"FFmpeg fehlgeschlagen ({what}): {tail}")
        raise FFmpegError(f"FFmpeg fehlgeschlagen: {what}", tail)


def _probe(path: Path) -> dict:
    """Liest Dauer und vorhandene Spuren einer Mediendatei (über ffprobe)."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
         "-of", "json", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise FFmpegError(f"ffprobe fehlgeschlagen: {path.name}",
                          result.stderr.decode("utf-8", errors="replace"))
    info = json.loads(result.stdout or b"{}")
    types = {s.get("codec_type") for s in info.get("streams", [])}
    try:
        duration = float(info.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0.0
    return {"duration": duration, "has_video": "video" in types, "has_audio": "audio" in types}


def _validate_assets():
    """Prüft ob alle festen Assets vorhanden sind."""
    missing = [str(a) for a in (AFRICA_CLIP, THANKS_CLIP, SONG_A, SONG_B) if not a.exists()]
    if missing:
        raise FileNotFoundError(
            "Fehlende Assets:\n" + "\n".join(f"  - {m}" for m in missing)
        )


def _check_ffmpeg():
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise FileNotFoundError("FFmpeg/ffprobe ist nicht installiert oder nicht im PATH.")


# ── Teile erzeugen ──────────────────────────────────────────────────────────

def _render_intro(images_before: Sequence[Path], images_after: Sequence[Path], out: Path) -> float:
    """
    Teil 1-3: Flyer-Standbilder, Afrika-Clip, Opfertier-Standbilder – mit Song A.

    Returns:
        Länge des Intros in Sekunden
    """
    africa = _probe(AFRICA_CLIP)
    africa_dur = min(AFRICA_MAX_DURATION, africa["duration"] or AFRICA_MAX_DURATION)

    inputs, parts, durations = [], [], []
    for image in images_before:
        inputs += ["-loop", "1", "-framerate", str(VIDEO_FPS), "-t", str(FLYER_STILL_DURATION), "-i", str(image)]
        durations.append(FLYER_STILL_DURATION)
    inputs += ["-t", f"{africa_dur:.3f}", "-i", str(AFRICA_CLIP)]
    durations.append(africa_dur)
    for image in images_after:
        inputs += ["-loop", "1", "-framerate", str(VIDEO_FPS), "-t", str(ANIMAL_STILL_DURATION), "-i", str(image)]
        durations.append(ANIMAL_STILL_DURATION)

    n = len(durations)
    total = sum(durations)
    for i in range(n):
        parts.append(f"[{i}:v:0]{FIT_FILTER}[v{i}]")
    concat_in = "".join(f"[v{i}]" for i in range(n))
    graph = ";".join(parts) + f";{concat_in}concat=n={n}:v=1:a=0[vout]"

    # Song A endlos wiederholen und genau auf die Intro-Länge schneiden
    inputs += ["-stream_loop", "-1", "-i", str(SONG_A)]
    _run_ffmpeg(
        [*inputs, "-filter_complex", graph,
         "-map", "[vout]", "-map", f"{n}:a:0",
         *VIDEO_ENCODE_ARGS, *AUDIO_ENCODE_ARGS,
         "-t", f"{total:.3f}", str(out)],
        "Intro (Flyer, Afrika-Clip, Opfertier)",
    )
    return total


def _render_video_part(src: Path, out: Path, label: str) -> float:
    """
    Teil 4/5: Ein Nutzer-Video ins Einheitsformat bringen, Original-Ton behalten.

    Raises:
        UserFacingError: Datei leer, beschädigt oder ohne Bildspur
    """
    if not src.exists() or src.stat().st_size == 0:
        raise UserFacingError(f"{label} ist leer oder fehlt. Bitte sende es erneut.")

    unreadable = UserFacingError(
        f"{label} konnte nicht gelesen werden – die Datei ist vermutlich beschädigt "
        f"oder hat ein nicht unterstütztes Format. Bitte sende es erneut "
        f"(am besten als normales Video, nicht als Datei)."
    )
    try:
        info = _probe(src)
    except FFmpegError:
        raise unreadable
    if not info["has_video"] or info["duration"] <= 0:
        raise unreadable

    duration = info["duration"]
    if info["has_audio"]:
        audio_in = []
        audio_map = "0:a:0"
    else:
        # Video ohne Ton → Stille einfügen, damit alle Teile eine Tonspur haben
        audio_in = ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo"]
        audio_map = "1:a:0"

    try:
        _run_ffmpeg(
            ["-i", str(src), *audio_in,
             "-map", "0:v:0", "-map", audio_map,
             "-vf", FIT_FILTER,
             # Ton auf genau die Videolänge bringen (sonst verschiebt sich später der Ton)
             "-af", "apad",
             *VIDEO_ENCODE_ARGS, *AUDIO_ENCODE_ARGS,
             "-t", f"{duration:.3f}", str(out)],
            label,
        )
    except FFmpegError:
        out.unlink(missing_ok=True)
        raise unreadable
    return duration


def _render_thanks(out: Path) -> float:
    """Teil 6: Danke-Clip mit Song B (auf die Clip-Länge gekürzt)."""
    duration = _probe(THANKS_CLIP)["duration"]
    _run_ffmpeg(
        ["-i", str(THANKS_CLIP), "-i", str(SONG_B),
         "-map", "0:v:0", "-map", "1:a:0",
         "-vf", FIT_FILTER, "-af", "apad",
         *VIDEO_ENCODE_ARGS, *AUDIO_ENCODE_ARGS,
         "-t", f"{duration:.3f}", str(out)],
        "Danke-Clip",
    )
    return duration


def _concat(parts: Sequence[Path], out: Path, work_dir: Path) -> None:
    """Hängt alle Teile ohne erneutes Kodieren aneinander."""
    list_file = work_dir / "parts.txt"
    # Nur Dateinamen (alle im work_dir) → keine Probleme mit Sonderzeichen im Pfad
    list_file.write_text(
        "".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8"
    )
    _run_ffmpeg(
        ["-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", "-movflags", "+faststart", str(out)],
        "Zusammenfügen",
    )


def _make_thumbnail(video: Path, thumb: Path, at: float = 1.0) -> None:
    """Vorschaubild aus dem fertigen Video (bei 1 s – meistens der Flyer)."""
    _run_ffmpeg(
        ["-ss", str(at), "-i", str(video), "-frames:v", "1", "-q:v", "3", str(thumb)],
        "Vorschaubild",
    )


# ── Hauptfunktion ───────────────────────────────────────────────────────────

def assemble_video(
    flyer_images: Sequence[Path],
    animal_images: Sequence[Path],
    slaughter_videos: Sequence[Path],
    distribution_videos: Sequence[Path],
    output_path: Path,
):
    """
    Baut das komplette Kurban-Video zusammen.

    Alle Clips werden auf VIDEO_WIDTH x VIDEO_HEIGHT normalisiert
    (Scale + Pad mit schwarzem Hintergrund). Mehrere Dateien pro Teil
    werden in der übergebenen Reihenfolge hintereinander gesetzt.

    Args:
        flyer_images: Flyer-Bilder (mindestens 1)
        animal_images: Opfertier+Flyer-Bilder (leer = Teil übersprungen)
        slaughter_videos: Schlachtungsvideos (mindestens 1)
        distribution_videos: Verteilungsvideos (leer = Teil übersprungen)
        output_path: Pfad für das fertige Video

    Returns:
        Tuple (video_path, thumbnail_path, dauer_sekunden, breite, höhe)

    Raises:
        UserFacingError: Wenn Pflicht-Medien fehlen oder ein Video unlesbar ist
        FileNotFoundError: Wenn feste Assets (Vorlagen) oder FFmpeg fehlen
        FFmpegError: Bei technischen Fehlern mit den festen Vorlagen
    """
    flyer_images = [Path(p) for p in flyer_images]
    animal_images = [Path(p) for p in animal_images or []]
    slaughter_videos = [Path(p) for p in slaughter_videos]
    distribution_videos = [Path(p) for p in distribution_videos or []]

    if not flyer_images:
        raise UserFacingError("Mindestens ein Flyer-Bild ist erforderlich.")
    if not slaughter_videos:
        raise UserFacingError("Mindestens ein Schlachtungsvideo ist erforderlich.")

    _check_ffmpeg()
    _validate_assets()

    for media in [*flyer_images, *animal_images, *slaughter_videos, *distribution_videos]:
        if not media.exists():
            logger.error(f"Mediendatei nicht gefunden: {media}")
            raise UserFacingError(
                f"Die Datei {media.name} wurde nicht gefunden. Bitte starte neu mit /start."
            )

    output_path = Path(output_path)
    logger.info("=== Video-Assembly gestartet ===")
    logger.info(f"Zielauflösung: {TARGET_W}x{TARGET_H} @ {VIDEO_FPS}fps")
    logger.info(
        f"Medien: {len(flyer_images)} Flyer, {len(animal_images)} Opfertier-Bilder, "
        f"{len(slaughter_videos)} Schlachtungsvideos, {len(distribution_videos)} Verteilungsvideos"
    )

    # Arbeitsordner neben dem Ziel (gleiche Platte); wird am Ende immer gelöscht
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_dir = output_path.parent / f".render_{output_path.stem}"
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir()

    try:
        parts = []

        logger.info("Teil 1-3: Flyer, Afrika-Clip, Opfertier-Bilder mit Song A")
        intro = work_dir / "00_intro.mp4"
        intro_dur = _render_intro(flyer_images, animal_images, intro)
        logger.info(f"Intro-Länge (Song A): {intro_dur:.1f}s")
        parts.append(intro)

        for i, video in enumerate(slaughter_videos, start=1):
            logger.info(f"Teil 4: Schlachtungsvideo {i}/{len(slaughter_videos)}")
            part = work_dir / f"10_slaughter_{i:02d}.mp4"
            _render_video_part(video, part, f"Schlachtungsvideo {i}")
            parts.append(part)

        for i, video in enumerate(distribution_videos, start=1):
            logger.info(f"Teil 5: Verteilungsvideo {i}/{len(distribution_videos)}")
            part = work_dir / f"20_distribution_{i:02d}.mp4"
            _render_video_part(video, part, f"Verteilungsvideo {i}")
            parts.append(part)
        if not distribution_videos:
            logger.info("Teil 5: Übersprungen (Keine Verteilungsvideos)")

        logger.info("Teil 6: Danke-Clip mit Song B")
        thanks = work_dir / "30_thanks.mp4"
        _render_thanks(thanks)
        parts.append(thanks)

        logger.info("Teile werden zusammengefügt...")
        tmp_out = work_dir / "final.mp4"
        _concat(parts, tmp_out, work_dir)
        tmp_out.replace(output_path)

        total_duration = _probe(output_path)["duration"]
        logger.info(f"Gesamtdauer: {total_duration:.1f}s")

        thumb_path = output_path.with_suffix(".jpg")
        _make_thumbnail(output_path, thumb_path)

        logger.info(f"=== Video fertig: {output_path} ===")
        return output_path, thumb_path, total_duration, TARGET_W, TARGET_H

    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
