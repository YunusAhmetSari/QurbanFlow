"""
QurbanFlow – Video-Assembly-Pipeline

Baut das fertige Kurban-Video nach festem Schema zusammen:

Videospur:
   1. Flyer (1 oder mehr Bilder → je ein Still-Video)   | Audio: Song A
   2. Afrika-Clip (fest)                                | Audio: Song A
   3. [Optional] Opfertier+Flyer (0 oder mehr Bilder)   | Audio: Song A
   4. Schlachtungsvideos (1 oder mehr)                  | Audio: Original
   5. [Optional] Verteilungsvideos (0 oder mehr)        | Audio: Original
   6. Danke-Clip (fest)                                 | Audio: Song B

Alle Clips werden auf eine einheitliche Zielauflösung normalisiert
(Scale + Pad), damit keine schwarzen Ränder entstehen.
Song A läuft durchgehend über Teil 1-3 und wird genau auf deren Länge
gekürzt (oder wiederholt, falls der Song kürzer ist).
Mehrere Bilder/Videos pro Teil werden in der gesendeten Reihenfolge abgespielt.
"""

import logging
from pathlib import Path
from typing import Sequence


from moviepy.editor import (
    ImageClip,
    VideoFileClip,
    AudioFileClip,
    ColorClip,
    CompositeVideoClip,
    concatenate_videoclips,
)
from moviepy.audio.fx.all import audio_loop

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


def _validate_assets():
    """Prüft ob alle festen Assets vorhanden sind."""
    missing = []
    for asset in [AFRICA_CLIP, THANKS_CLIP, SONG_A, SONG_B]:
        if not asset.exists():
            missing.append(str(asset))

    if missing:
        raise FileNotFoundError(
            "Fehlende Assets:\n" + "\n".join(f"  - {m}" for m in missing)
        )


def _normalize_clip(clip, target_w=TARGET_W, target_h=TARGET_H):
    """Normalisiert einen Clip auf die Zielauflösung (Scale + Pad).
    
    1. Skaliert den Clip so, dass er in die Zielauflösung passt 
       (Aspect Ratio bleibt erhalten).
    2. Zentriert den skalierten Clip auf einem schwarzen Hintergrund
       der Zielauflösung.
    """
    clip_w, clip_h = clip.size

    # Skalierungsfaktor berechnen (fit within target, keep aspect ratio)
    scale = min(target_w / clip_w, target_h / clip_h)
    new_w = int(clip_w * scale)
    new_h = int(clip_h * scale)

    # Skalieren
    scaled = clip.resize(newsize=(new_w, new_h))

    # Auf schwarzem Hintergrund zentrieren (Padding)
    bg = ColorClip(size=(target_w, target_h), color=(0, 0, 0))
    bg = bg.set_duration(clip.duration).set_fps(VIDEO_FPS)

    x_offset = (target_w - new_w) // 2
    y_offset = (target_h - new_h) // 2

    result = CompositeVideoClip(
        [bg, scaled.set_position((x_offset, y_offset))],
        size=(target_w, target_h),
    )
    # Audio übertragen falls vorhanden
    if clip.audio is not None:
        result = result.set_audio(clip.audio)

    return result


def _make_still_clip(image_path: Path, duration: float) -> ImageClip:
    """Erstellt einen normalisierten Still-Video-Clip aus einem Bild."""
    clip = (
        ImageClip(str(image_path))
        .set_duration(duration)
        .set_fps(VIDEO_FPS)
    )
    return _normalize_clip(clip)


def _preprocess_video(input_path: Path, label: str) -> Path:
    """
    Konvertiert Smartphone-Videos (z.B. iPhone 10-bit HEVC) über das System-FFmpeg
    in ein standardisiertes Format (H.264, yuv420p). Behebt MoviePy Lese-Fehler.

    Die Ausgabe ist eine Zwischenkopie (<name>_fixed.mp4), die nach dem Rendern
    wieder gelöscht wird.

    Raises:
        UserFacingError: Wenn die Datei leer ist oder FFmpeg sie nicht lesen kann
    """
    import subprocess

    if not input_path.exists() or input_path.stat().st_size == 0:
        raise UserFacingError(f"{label} ist leer oder fehlt. Bitte sende es erneut.")

    output_path = input_path.with_name(input_path.stem + "_fixed.mp4")

    logger.info(f"Führe Pre-Processing für {input_path.name} durch (Stabilität/H264)...")
    result = subprocess.run([
        "ffmpeg", "-y", "-i", str(input_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-preset", "ultrafast",
        "-crf", "23",
        str(output_path)
    ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    if result.returncode != 0:
        output_path.unlink(missing_ok=True)
        ffmpeg_msg = result.stderr.decode("utf-8", errors="replace").strip().splitlines()[-3:]
        logger.error(f"FFmpeg Pre-Processing fehlgeschlagen für {input_path}: {ffmpeg_msg}")
        raise UserFacingError(
            f"{label} konnte nicht gelesen werden – die Datei ist vermutlich beschädigt "
            f"oder hat ein nicht unterstütztes Format. Bitte sende es erneut "
            f"(am besten als normales Video, nicht als Datei)."
        )
    return output_path

def _load_video_clip(video_path: Path, label: str, clips_to_close: list, temp_files: list):
    """Lädt ein Video (nach FFmpeg-Pre-Processing) und normalisiert es."""
    fixed = _preprocess_video(video_path, label)
    temp_files.append(fixed)
    try:
        raw = VideoFileClip(str(fixed))
    except Exception as e:
        logger.error(f"MoviePy kann {fixed} nicht öffnen: {e}")
        raise UserFacingError(f"{label} konnte nicht geöffnet werden. Bitte sende es erneut.") from e
    clip = _normalize_clip(raw)
    clips_to_close.append(raw)
    clips_to_close.append(clip)
    return clip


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
        FileNotFoundError: Wenn feste Assets (Vorlagen) fehlen
    """
    flyer_images = [Path(p) for p in flyer_images]
    animal_images = [Path(p) for p in animal_images or []]
    slaughter_videos = [Path(p) for p in slaughter_videos]
    distribution_videos = [Path(p) for p in distribution_videos or []]

    if not flyer_images:
        raise UserFacingError("Mindestens ein Flyer-Bild ist erforderlich.")
    if not slaughter_videos:
        raise UserFacingError("Mindestens ein Schlachtungsvideo ist erforderlich.")

    _validate_assets()

    # Eingabedateien prüfen
    for media in [*flyer_images, *animal_images, *slaughter_videos, *distribution_videos]:
        if not media.exists():
            logger.error(f"Mediendatei nicht gefunden: {media}")
            raise UserFacingError(
                f"Die Datei {media.name} wurde nicht gefunden. Bitte starte neu mit /start."
            )

    logger.info("=== Video-Assembly gestartet ===")
    logger.info(f"Zielauflösung: {TARGET_W}x{TARGET_H} @ {VIDEO_FPS}fps")
    logger.info(
        f"Medien: {len(flyer_images)} Flyer, {len(animal_images)} Opfertier-Bilder, "
        f"{len(slaughter_videos)} Schlachtungsvideos, {len(distribution_videos)} Verteilungsvideos"
    )

    clips_to_close = []
    temp_files = []  # Zwischenkopien (*_fixed.mp4), werden am Ende gelöscht

    try:
        # ── Teil 1: Flyer (Still-Bilder) ────────────────────────────────────
        flyer_clips = []
        for i, image in enumerate(flyer_images, start=1):
            logger.info(f"Teil 1: Flyer {i}/{len(flyer_images)} ({FLYER_STILL_DURATION}s)")
            clip = _make_still_clip(image, FLYER_STILL_DURATION)
            clips_to_close.append(clip)
            flyer_clips.append(clip)

        # ── Teil 2: Afrika-Clip (fest) ──────────────────────────────────────
        logger.info("Teil 2: Afrika-Clip")
        africa_raw = VideoFileClip(str(AFRICA_CLIP))
        africa_raw_cut = africa_raw.subclip(0, min(5, africa_raw.duration))
        africa_clip = _normalize_clip(africa_raw_cut)
        clips_to_close.extend([africa_raw, africa_clip])

        # ── Teil 3: Opfertier+Flyer (Still-Bilder, optional) ────────────────
        animal_clips = []
        for i, image in enumerate(animal_images, start=1):
            logger.info(f"Teil 3: Opfertier {i}/{len(animal_images)} ({ANIMAL_STILL_DURATION}s)")
            clip = _make_still_clip(image, ANIMAL_STILL_DURATION)
            clips_to_close.append(clip)
            animal_clips.append(clip)
        if not animal_clips:
            logger.info("Teil 3: Übersprungen (Keine Opfertier-Bilder)")

        # ── Teil 4: Schlachtungsvideos ──────────────────────────────────────
        slaughter_clips = []
        for i, video in enumerate(slaughter_videos, start=1):
            logger.info(f"Teil 4: Schlachtungsvideo {i}/{len(slaughter_videos)}")
            slaughter_clips.append(
                _load_video_clip(video, f"Schlachtungsvideo {i}", clips_to_close, temp_files)
            )

        # ── Teil 5: Verteilungsvideos (optional) ────────────────────────────
        distribution_clips = []
        for i, video in enumerate(distribution_videos, start=1):
            logger.info(f"Teil 5: Verteilungsvideo {i}/{len(distribution_videos)}")
            distribution_clips.append(
                _load_video_clip(video, f"Verteilungsvideo {i}", clips_to_close, temp_files)
            )
        if not distribution_clips:
            logger.info("Teil 5: Übersprungen (Keine Verteilungsvideos)")

        # ── Teil 6: Danke-Clip (fest) ───────────────────────────────────────
        logger.info("Teil 6: Danke-Clip")
        thanks_raw = VideoFileClip(str(THANKS_CLIP))
        thanks_clip = _normalize_clip(thanks_raw)
        clips_to_close.extend([thanks_raw, thanks_clip])

        # ── Audio-Setup ─────────────────────────────────────────────────────

        # Song A: läuft durchgehend über Flyer, Afrika-Clip und Opfertier-Bilder
        intro = concatenate_videoclips(
            flyer_clips + [africa_clip] + animal_clips,
            method="compose",
        )
        clips_to_close.append(intro)
        logger.info(f"Song A Dauer: {intro.duration:.1f}s")

        song_a = AudioFileClip(str(SONG_A))
        clips_to_close.append(song_a)
        if song_a.duration < intro.duration:
            # Song zu kurz (viele Bilder) → wiederholen
            song_a = audio_loop(song_a, duration=intro.duration)
        else:
            song_a = song_a.subclip(0, intro.duration)
        intro = intro.set_audio(song_a)

        # Teil 4 & 5: Original-Audio behalten

        # Song B: läuft über den Danke-Clip
        song_b = AudioFileClip(str(SONG_B))
        clips_to_close.append(song_b)

        if song_b.duration > thanks_clip.duration:
            song_b = song_b.subclip(0, thanks_clip.duration)

        thanks_clip = thanks_clip.set_audio(song_b)

        # ── Zusammenfügen ───────────────────────────────────────────────────
        logger.info("Videos werden zusammengefügt...")

        final_clips = [intro, *slaughter_clips, *distribution_clips, thanks_clip]

        final = concatenate_videoclips(
            final_clips,
            method="compose",
        )
        clips_to_close.append(final)

        total_duration = final.duration
        logger.info(f"Gesamtdauer: {total_duration:.1f}s")

        # ── Rendering ───────────────────────────────────────────────────────
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_file = str(output_path)

        # Thumbnail erstellen (Frame bei 1 Sekunde - meistens der Flyer)
        thumb_path = output_path.with_suffix(".jpg")
        logger.info(f"Thumbnail wird generiert: {thumb_path}")
        
        from PIL import Image
        import numpy as np
        
        frame = final.get_frame(1.0)
        # Falls der Frame tranparent ist (RGBA), Alpha-Kanal entfernen (RGB)
        if isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] == 4:
            frame = frame[:, :, :3]
            
        Image.fromarray(frame).save(str(thumb_path), format="JPEG")

        logger.info(f"Rendering nach: {output_file}")
        final.write_videofile(
            output_file,
            fps=VIDEO_FPS,
            codec="libx264",
            audio_codec="aac",
            bitrate="3000k",
            audio_bitrate="192k",
            preset="ultrafast",
            threads=2,
            ffmpeg_params=["-movflags", "+faststart"],
            logger=None,
        )

        logger.info(f"=== Video fertig: {output_file} ===")
        return output_path, thumb_path, total_duration, TARGET_W, TARGET_H

    finally:
        # Alle Clips sauber schließen
        for clip in clips_to_close:
            try:
                clip.close()
            except Exception:
                pass

        # Zwischenkopien löschen (sparen viel Speicherplatz)
        for temp_file in temp_files:
            try:
                temp_file.unlink(missing_ok=True)
            except OSError as e:
                logger.warning(f"Zwischenkopie konnte nicht gelöscht werden: {temp_file} ({e})")
