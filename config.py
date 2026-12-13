"""
QurbanFlow – Zentrale Konfiguration

Alle Pfade, Limits und Einstellungen an einem Ort.
Werte können über .env-Datei überschrieben werden.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ── Basispfade ──────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "Vorlagen"  # War vorher "assets"
DONORS_DIR = BASE_DIR / "Spender"   # War vorher "donors"
PDFS_DIR   = BASE_DIR / "PDFs"      # Ausgabeordner für PDF-Listen
DATA_DIR   = BASE_DIR / "data"      # Bot-Zustand (laufende Gespräche), überlebt Neustarts
FONTS_DIR  = ASSETS_DIR / "fonts"   # Schriftarten

# Verzeichnisse erstellen, falls nicht vorhanden
DONORS_DIR.mkdir(exist_ok=True)
ASSETS_DIR.mkdir(exist_ok=True)
PDFS_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)
FONTS_DIR.mkdir(parents=True, exist_ok=True)

# ── Feste Assets ────────────────────────────────────────────────────────────
# Dateinamen basierend auf `ls Vorlagen` angepasst
AFRICA_CLIP = ASSETS_DIR / "Afrika.mp4"
THANKS_CLIP = ASSETS_DIR / "Dankeschön.mp4"
SONG_A = ASSETS_DIR / "SamiYusuf.mp4" # Das ist eigentlich ein Video, wird als Audio genutzt
SONG_B = ASSETS_DIR / "Dankeschön.mp4" # Fallback: Nutze Audio vom Thanks-Clip, falls kein song_b.mp3 da ist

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
ALLOW_ALL_USERS = os.getenv("ALLOW_ALL_USERS", "").strip().lower() in ("true", "1", "yes")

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
CONVERSATION_TIMEOUT_MIN = int(os.getenv("CONVERSATION_TIMEOUT_MIN", "30"))

# ── Speicherplatz & Aufräumen ──────────────────────────────────────────────
# Rohvideos (Schlachtung/Verteilung) in Spender-Ordnern nach X Tagen löschen.
# Fertiges Video, Thumbnail und Bilder bleiben erhalten. 0 = nie löschen (Standard).
RAW_MEDIA_RETENTION_DAYS = int(os.getenv("RAW_MEDIA_RETENTION_DAYS", "0"))
# Warnung an ADMIN_USER_ID, wenn weniger als X GB frei sind
DISK_WARN_GB = float(os.getenv("DISK_WARN_GB", "5"))

# ── Lokaler Telegram Bot API Server (für Dateien bis 2 GB) ─────────────────
# Wenn gesetzt, verbindet sich der Bot mit dem lokalen API-Server statt api.telegram.org
TELEGRAM_API_BASE_URL = os.getenv("TELEGRAM_API_BASE_URL", "").strip() or None
TELEGRAM_API_BASE_FILE_URL = os.getenv("TELEGRAM_API_BASE_FILE_URL", "").strip() or None
TELEGRAM_LOCAL_MODE = os.getenv("TELEGRAM_LOCAL_MODE", "").strip().lower() in ("true", "1", "yes")
# ── Video-Einstellungen ────────────────────────────────────────────────────
FLYER_STILL_DURATION = int(os.getenv("FLYER_STILL_DURATION", "5"))       # Sekunden
ANIMAL_STILL_DURATION = int(os.getenv("ANIMAL_STILL_DURATION", "5"))     # Sekunden
VIDEO_WIDTH = int(os.getenv("VIDEO_WIDTH", "1280"))
VIDEO_HEIGHT = int(os.getenv("VIDEO_HEIGHT", "720"))
VIDEO_FPS = int(os.getenv("VIDEO_FPS", "24"))

# ── Audio-Einstellungen ────────────────────────────────────────────────────
TARGET_DBFS = float(os.getenv("TARGET_DBFS", "-20.0"))          # Ziel-Lautstärke in dBFS
AUDIO_FADE_DURATION = float(os.getenv("AUDIO_FADE_DURATION", "1.0"))  # Fade-Dauer in Sekunden
