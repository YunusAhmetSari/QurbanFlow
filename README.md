# 🕌 QurbanFlow – Automatische Kurban-Video- & PDF-Produktion

Ein Telegram-Bot der automatisch Kurban-Videos zusammenschneidet und Kurban-Listen als PDF generiert.

## ✨ Features

- 🤖 **Telegram-Bot** — Medien direkt an den Bot senden, auch mehrere pro Schritt oder als Album
- 💾 **Robuste Gespräche** — Angefangene Vorgänge überstehen einen Neustart; nach 30 Minuten ohne Nachricht werden sie beendet
- 📁 **Intelligente Ordnerstruktur** — Automatischer Zähler pro Spender (z.B. Max Mustermann 1, Max Mustermann 2)
- 🎬 **Automatischer Videoschnitt** — Clips werden nach festem Schema direkt mit FFmpeg zusammengebaut (ein 2,5-Minuten-Video in ca. 15 Sekunden)
- 📄 **Kurban-Listen als PDF** — Bis zu 7 Spendernamen pro Seite mit fortlaufender Nummerierung über alle Listen
- 📊 **Statistik-Tracking** — Übersicht über erstellte PDFs und Kurban-Typen
- 📤 **Direkter Versand** — Fertiges Video/PDF wird automatisch zurück an Telegram gesendet

## 📐 Video-Schema

| # | Inhalt | Audio |
|---|--------|-------|
| 1 | Flyer (Vollbild, 1 oder mehr) | 🎵 Song A |
| 2 | Afrika-Clip (fest) | 🎵 Song A |
| 3 | Opfertier + Flyer (optional, 0 oder mehr) | 🎵 Song A |
| 4 | Gebet & Schlachtung (1 oder mehr) | 🔊 Original |
| 5 | Verteilung & Gebete (optional, 0 oder mehr) | 🔊 Original |
| 6 | Dankeschön-Clip (fest) | 🎵 Song B |

Pro Schritt können bis zu 10 Bilder bzw. Videos gesendet werden (auch als Album).
Sie werden in der gesendeten Reihenfolge abgespielt. Song A läuft durchgehend über
Teil 1–3 und passt sich deren Länge an.

## 📄 PDF-Listen

Generiert professionelle Kurban-Listen im PDF-Format:

- Bis zu **7 Einträge** pro Seite
- **Fortlaufende Nummerierung** über alle Listen: „auto“ nimmt die nächste freie Nummer
  (gespeichert in `PDFs/kurban_counter.json`), alternativ eine eigene Startnummer
- Jeder Eintrag enthält: Nummer, Name (UPPERCASE), Kurban-Typ im Badge
- Unterstützte Kurban-Typen: VACİP, ADAK, ŞÜKÜR, AKİKA, NAFİLE
- **Bearbeiten & Löschen** von Einträgen vor der Generierung
- **Statistik** über alle erstellten Listen

## 🚀 Schnellstart

### 1. Voraussetzungen

- Python 3.11+
- FFmpeg installiert und im PATH
- Telegram Bot Token (von [@BotFather](https://t.me/BotFather))

### 2. Installation

```bash
# Repository klonen / in das Projektverzeichnis wechseln
cd QurbanFlow

# Virtual Environment & Abhängigkeiten mit uv (empfohlen)
uv sync
```

### 3. Konfiguration

```bash
# .env-Datei erstellen
copy .env.example .env

# .env bearbeiten und Tokens eintragen
notepad .env
```

### 4. Assets bereitstellen

Die Assets liegen bereits im `Vorlagen/`-Ordner:

```
Vorlagen/
├── Afrika.mp4             # Kurzes Afrika-Video
├── Dankeschön.mp4         # Kurzes Dankeschön-Video
├── SamiYusuf.mp4          # Hintergrundmusik (Video als Audio genutzt)
├── Kurban_Vorlage.jpeg    # PDF-Vorlage für Kurban-Listen
└── fonts/
    └── Montserrat-Bold.ttf  # Schriftart für PDF-Texte
```

Eingehende Medien und fertige Videos werden in `Spender/` gespeichert.
Generierte PDFs werden in `PDFs/` gespeichert.

### 5. Bot starten (lokal)

```bash
uv run python -m bot.telegram_bot
```

Optional: Für Dateien über 20 MB auch lokal einen eigenen Telegram-Bot-API-Server starten
(braucht `TELEGRAM_API_ID` und `TELEGRAM_API_HASH` in der `.env`):

```bash
docker compose -f docker-compose.local.yml up -d
```

### 5b. Bot starten (Cloud/Docker – empfohlen)

Für Dateien bis **2 GB** und ohne laufenden PC:

```bash
# .env konfigurieren (TELEGRAM_API_ID + TELEGRAM_API_HASH von my.telegram.org)
cp .env.example .env
notepad .env

# Mit Docker starten
docker compose up -d --build
```

👉 Siehe [deploy.md](deploy.md) für die vollständige Deployment-Anleitung auf Hetzner Cloud.

### 6. Nutzen

Dem Bot in Telegram schreiben:

**🎬 Video erstellen:**
1. `/start` senden → „Kurban-Video erstellen" wählen
2. Flyer-Bild(er) schicken (auch als Album → eine Sammelbestätigung)
3. Spendername eintippen – direkt nach den Flyern, ohne „✅ Fertig“
4. Opfertier-Bild(er) schicken → „✅ Fertig" (oder „⏩ Überspringen")
5. Schlachtungsvideo(s) schicken → „✅ Fertig"
6. Verteilungsvideo(s) schicken → „✅ Fertig" (oder „⏩ Überspringen")
7. ✅ Fertiges Video wird automatisch zurückgesendet!

**📄 PDF-Liste erstellen:**
1. `/start` senden → „Kurban-Liste (PDF)" wählen
2. Startnummer eingeben oder auf „auto“ tippen
3. Namen eingeben (max. 7)
4. Kurban-Typ wählen
5. Weitere Namen hinzufügen oder fertigstellen
6. Zusammenfassung prüfen/korrigieren
7. ✅ Fertiges PDF wird automatisch zurückgesendet!

## ⚙️ Konfiguration

Alle Einstellungen in `.env`:

| Variable | Standard | Beschreibung |
|----------|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | — | Telegram Bot Token |
| `ALLOWED_USER_IDS` | — | Kommagetrennte Telegram User-IDs (**Pflicht** – leer = Bot gesperrt) |
| `ALLOW_ALL_USERS` | false | Nur zum Testen: Bot für alle freigeben, wenn `ALLOWED_USER_IDS` leer ist |
| `NOTIFY_USER_ID` | — | Telegram User-ID für Benachrichtigungen |
| `ADMIN_USER_ID` | — | Bekommt Fehlermeldungen (mit Fehler-Code) und Speicher-Warnungen |
| `RAW_MEDIA_RETENTION_DAYS` | 0 | Rohvideos nach X Tagen löschen (0 = nie) |
| `DISK_WARN_GB` | 5 | Admin warnen, wenn weniger Speicher frei ist |
| `CONVERSATION_TIMEOUT_MIN` | 30 | Angefangene Vorgänge nach X Minuten ohne Nachricht beenden (0 = nie) |
| `FLYER_STILL_DURATION` | 5 | Sekunden für Flyer-Standbild |
| `ANIMAL_STILL_DURATION` | 5 | Sekunden für Opfertier-Standbild |
| `VIDEO_WIDTH` | 1280 | Ausgabe-Breite (px) |
| `VIDEO_HEIGHT` | 720 | Ausgabe-Höhe (px) |
| `VIDEO_FPS` | 24 | Frames pro Sekunde |
| `TARGET_DBFS` | -20.0 | Ziel-Lautstärke für Audio-Normalisierung |
| `AUDIO_FADE_DURATION` | 1.0 | Audio Fade-Dauer in Sekunden |

## 📁 Projektstruktur

```
QurbanFlow/
├── bot/                    # Telegram-Bot
│   ├── telegram_bot.py     # Bot-Einstiegspunkt (Fehler-Handler, Persistenz)
│   ├── handlers.py         # Hauptmenü + Zusammenbau des Konversations-Handlers
│   ├── video_flow.py       # Ablauf Kurban-Video (Medien sammeln, rendern, senden)
│   ├── pdf_flow.py         # Ablauf Kurban-Liste (PDF)
│   └── common.py           # States, Limits, Zugriff, Fehler-Codes, /cancel, /help
├── core/                   # Kernlogik
│   ├── donor_manager.py    # Spenderverwaltung
│   ├── video_assembler.py  # Video-Assembly (FFmpeg)
│   ├── audio_processor.py  # Audio-Verarbeitung (derzeit ungenutzt)
│   ├── pdf_generator.py    # Kurban-Listen PDF-Generierung + Zähler
│   ├── storage.py          # Aufräumen & Speicherplatz
│   └── errors.py           # Fehlermeldungen für Nutzer
├── tests/                  # pytest-Tests
├── Vorlagen/               # Feste Medien (Afrika, Danke, Song, Vorlage, Fonts)
├── Spender/                # Eingehende Medien + fertige Videos
├── PDFs/                   # Generierte Kurban-Listen
├── data/                   # Bot-Zustand (laufende Gespräche, bot_state.pickle)
├── docker-compose.yml      # Server: Bot + eigener Bot-API-Server
└── docker-compose.local.yml  # Lokal: nur Bot-API-Server (optional)
```

## 🧪 Tests

```bash
uv run pytest            # schnelle Tests (wenige Sekunden)
uv run pytest -m slow    # zusätzlich echte Render-Tests mit FFmpeg (~10 Sekunden)
```

Die Tests arbeiten ausschließlich in temporären Ordnern – echte Daten in `PDFs/`
und `Spender/` werden nie verändert.
