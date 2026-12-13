"""
QurbanFlow – Speicherplatz & Aufräumen

- Alte Temp-Dateien (abgebrochene Uploads) löschen
- Übrig gebliebene Render-Reste (.render_*/ und alte *_fixed.*) löschen
- Optional: Rohvideos (Schlachtung/Verteilung) nach X Tagen löschen
- Freien Speicherplatz prüfen
"""

import logging
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from config import DONORS_DIR, RAW_MEDIA_RETENTION_DAYS

logger = logging.getLogger(__name__)

TEMP_MAX_AGE_HOURS = 24
# Dateinamen-Anfänge der Rohvideos (alt: slaughter.mp4, neu: slaughter_1.mp4)
RAW_VIDEO_PREFIXES = ("slaughter", "distribution")
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}


@dataclass
class CleanupResult:
    deleted: List[Path] = field(default_factory=list)
    freed_bytes: int = 0

    def add(self, path: Path) -> None:
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError as e:
            logger.warning(f"Konnte {path} nicht löschen: {e}")
            return
        self.deleted.append(path)
        self.freed_bytes += size

    @property
    def freed_gb(self) -> float:
        return self.freed_bytes / 1024 ** 3


def _older_than(path: Path, seconds: float, now: float) -> bool:
    try:
        return now - path.stat().st_mtime > seconds
    except OSError:
        return False


def cleanup_storage(
    donors_dir: Path = DONORS_DIR,
    retention_days: int = RAW_MEDIA_RETENTION_DAYS,
) -> CleanupResult:
    """
    Räumt den Spender-Ordner auf.

    1. Dateien in _temp/, die älter als 24 Stunden sind
    2. Render-Reste älter als 24 Stunden: Arbeitsordner .render_*/ und alte
       Zwischenkopien *_fixed.* (z.B. wenn der Bot beim Rendern abgestürzt ist)
    3. Nur wenn retention_days > 0: Rohvideos (slaughter*/distribution*) älter als
       retention_days – aber nur in Ordnern, in denen das fertige Video existiert.
       Bilder, fertiges Video und Thumbnail bleiben immer erhalten.
    """
    result = CleanupResult()
    if not donors_dir.exists():
        return result

    now = time.time()
    temp_age = TEMP_MAX_AGE_HOURS * 3600

    temp_dir = donors_dir / "_temp"
    if temp_dir.exists():
        for path in temp_dir.rglob("*"):
            if path.is_file() and _older_than(path, temp_age, now):
                result.add(path)

    for path in donors_dir.rglob("*_fixed.*"):
        if path.is_file() and _older_than(path, temp_age, now):
            result.add(path)

    for work_dir in donors_dir.rglob(".render_*"):
        if work_dir.is_dir():
            for path in work_dir.rglob("*"):
                if path.is_file() and _older_than(path, temp_age, now):
                    result.add(path)
            try:
                work_dir.rmdir()  # nur wenn jetzt leer
            except OSError:
                pass

    if retention_days > 0:
        raw_age = retention_days * 86400
        for path in donors_dir.rglob("*"):
            if (
                path.is_file()
                and path.suffix.lower() in VIDEO_SUFFIXES
                and path.stem.lower().startswith(RAW_VIDEO_PREFIXES)
                and "_temp" not in path.parts
                and _has_final_video(path.parent)
                and _older_than(path, raw_age, now)
            ):
                result.add(path)

    if result.deleted:
        logger.info(
            f"Aufräumen: {len(result.deleted)} Dateien gelöscht, "
            f"{result.freed_gb:.2f} GB frei geworden"
        )
    return result


def _has_final_video(folder: Path) -> bool:
    """True, wenn im Ordner ein fertiges Video liegt (alles, was kein Rohvideo ist)."""
    for path in folder.iterdir():
        if (
            path.is_file()
            and path.suffix.lower() == ".mp4"
            and not path.stem.lower().startswith(RAW_VIDEO_PREFIXES)
        ):
            return True
    return False


def free_space_gb(path: Path = DONORS_DIR) -> float:
    """Freier Speicherplatz auf dem Laufwerk von path in GB."""
    return shutil.disk_usage(path).free / 1024 ** 3
