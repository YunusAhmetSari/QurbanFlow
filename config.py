"""
QurbanFlow – Zentrale Konfiguration

Alle Pfade, Limits und Einstellungen an einem Ort.
Werte können über .env-Datei überschrieben werden.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


class ConfigError(Exception):
    """Ein Wert in der .env ist ungültig."""


def _env_int(name: str, default: int) -> int:
    """Ganzzahl aus der Umgebung lesen – mit verständlicher Meldung bei Tippfehlern."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name}={raw!r} in der .env ist keine ganze Zahl.") from None


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        raise ConfigError(f"{name}={raw!r} in der .env ist keine Zahl.") from None


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("true", "1", "yes")


# ── Basispfade ──────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "Vorlagen"  # Feste Vorlagen (Clips, Musik, PDF-Vorlage, Schriften)
DONORS_DIR = BASE_DIR / "Spender"   # Ein Ordner pro Spender mit Medien und fertigem Video
PDFS_DIR   = BASE_DIR / "PDFs"      # Ausgabeordner für PDF-Listen
DATA_DIR   = BASE_DIR / "data"      # Bot-Zustand (laufende Gespräche), überlebt Neustarts
FONTS_DIR  = ASSETS_DIR / "fonts"   # Schriftarten

# ── Feste Assets ────────────────────────────────────────────────────────────
AFRICA_CLIP = ASSETS_DIR / "Afrika.mp4"
THANKS_CLIP = ASSETS_DIR / "Dankeschön.mp4"
SONG_A = ASSETS_DIR / "SamiYusuf.mp4"   # Video-Datei, es wird nur die Tonspur genutzt
SONG_B = ASSETS_DIR / "Dankeschön.mp4"  # Ton des Danke-Clips selbst

# ── Kurban-PDF-Einstellungen ────────────────────────────────────────────────
KURBAN_VORLAGE = ASSETS_DIR / "Kurban_Vorlage.jpeg"
KURBAN_COUNTER_FILE = PDFS_DIR / "kurban_counter.json"
KURBAN_HISTORY_FILE = PDFS_DIR / "kurban_history.json"
KURBAN_STATS_FILE = PDFS_DIR / "kurban_stats.json"
KURBAN_TYPES = ["VACİP", "ADAK", "ŞÜKÜR", "AKİKA", "NAFİLE"]

# ── Telegram ────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USER_IDS = [
    int(uid.strip())
    for uid in os.getenv("ALLOWED_USER_IDS", "").split(",")
    if uid.strip().isdigit()
]

# Sicherheit: Ohne ALLOWED_USER_IDS ist der Bot gesperrt – außer ALLOW_ALL_USERS=true ist
# ausdrücklich gesetzt (z.B. für einen kurzen Test).
ALLOW_ALL_USERS = _env_bool("ALLOW_ALL_USERS")

# User-ID, die benachrichtigt wird, wenn ein Video fertig ist (z.B. für manuelles Weiterleiten)
_notify_id = os.getenv("NOTIFY_USER_ID", "").strip()
NOTIFY_USER_ID = int(_notify_id) if _notify_id.isdigit() else None

# User-ID, die bei Fehlern und knappem Speicherplatz eine Nachricht bekommt (optional)
_admin_id = os.getenv("ADMIN_USER_ID", "").strip()
ADMIN_USER_ID = int(_admin_id) if _admin_id.isdigit() else None

# ── Gesprächs-Verhalten ─────────────────────────────────────────────────────
# Laufende Vorgänge (welcher Schritt, welche Dateien) werden hier gespeichert,
# damit ein Neustart des Bots sie nicht löscht
BOT_STATE_FILE = DATA_DIR / "bot_state.pickle"
# Nach so vielen Minuten ohne Nachricht wird ein angefangener Vorgang beendet (0 = nie)
CONVERSATION_TIMEOUT_MIN = _env_int("CONVERSATION_TIMEOUT_MIN", 30)

# ── Speicherplatz & Aufräumen ──────────────────────────────────────────────
# Rohvideos (Schlachtung/Verteilung) in Spender-Ordnern nach X Tagen löschen.
# Fertiges Video, Thumbnail und Bilder bleiben erhalten. 0 = nie löschen (Standard).
RAW_MEDIA_RETENTION_DAYS = _env_int("RAW_MEDIA_RETENTION_DAYS", 0)
# Warnung an ADMIN_USER_ID, wenn weniger als X GB frei sind
DISK_WARN_GB = _env_float("DISK_WARN_GB", 5.0)

# ── Lokaler Telegram Bot API Server (für Dateien bis 2 GB) ─────────────────
# Wenn gesetzt, verbindet sich der Bot mit dem lokalen API-Server statt api.telegram.org
TELEGRAM_API_BASE_URL = os.getenv("TELEGRAM_API_BASE_URL", "").strip() or None
TELEGRAM_API_BASE_FILE_URL = os.getenv("TELEGRAM_API_BASE_FILE_URL", "").strip() or None
TELEGRAM_LOCAL_MODE = _env_bool("TELEGRAM_LOCAL_MODE")

# ── Video-Einstellungen ────────────────────────────────────────────────────
FLYER_STILL_DURATION = _env_int("FLYER_STILL_DURATION", 5)     # Sekunden
ANIMAL_STILL_DURATION = _env_int("ANIMAL_STILL_DURATION", 5)   # Sekunden
VIDEO_WIDTH = _env_int("VIDEO_WIDTH", 1280)
VIDEO_HEIGHT = _env_int("VIDEO_HEIGHT", 720)
VIDEO_FPS = _env_int("VIDEO_FPS", 24)


# ── Start-Prüfung ──────────────────────────────────────────────────────────

def prepare_directories() -> list:
    """
    Legt die Arbeitsordner an (Spender, PDFs, data) und prüft die festen Vorlagen.

    Wird einmal beim Start des Bots aufgerufen – nicht schon beim Import, damit
    Tests und Hilfsskripte keine Ordner im Projekt anlegen.

    Returns:
        Liste fehlender Vorlagen-Dateien (leer = alles da)
    """
    for folder in (DONORS_DIR, PDFS_DIR, DATA_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    required = [AFRICA_CLIP, THANKS_CLIP, SONG_A, SONG_B, KURBAN_VORLAGE]
    return [str(p.relative_to(BASE_DIR)) for p in required if not p.exists()]
