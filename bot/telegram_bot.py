"""
QurbanFlow – Telegram Bot

Einstiegspunkt für den Telegram-Bot.
Startet den Bot und registriert alle Handler.

Nutzung:
    python -m bot.telegram_bot
"""

import asyncio
import logging
import sys
from pathlib import Path

# Projektverzeichnis zum Python-Pfad hinzufügen
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import BotCommand, Update
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, PicklePersistence

from config import (
    prepare_directories,
    ALLOW_ALL_USERS,
    ALLOWED_USER_IDS,
    BOT_STATE_FILE,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_API_BASE_URL,
    TELEGRAM_API_BASE_FILE_URL,
    TELEGRAM_LOCAL_MODE,
)
from bot.common import cancel, help_command, new_error_code, notify_admin, stale_button
from bot.handlers import get_conversation_handler
from core.storage import cleanup_storage, free_space_gb

# ── Logging einrichten ──────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# Telegram-eigene Logs reduzieren
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


async def post_init(application: Application):
    """Setzt das Bot-Menü (Befehle unten links in Telegram)."""
    commands = [
        BotCommand("start", "Neues Kurban-Video oder PDF erstellen"),
        BotCommand("fertig", "Aktuellen Schritt abschließen (alle Dateien gesendet)"),
        BotCommand("cancel", "Aktuellen Vorgang abbrechen"),
        BotCommand("help", "Hilfe zum Ablauf anzeigen"),
    ]
    await application.bot.set_my_commands(commands)

    # Beim Start Reste aufräumen (Temp-Dateien, Zwischenkopien, ggf. alte Rohvideos)
    try:
        result = await asyncio.to_thread(cleanup_storage)
        free_gb = await asyncio.to_thread(free_space_gb)
        logger.info(
            f"💾 Freier Speicher: {free_gb:.1f} GB "
            f"(beim Start aufgeräumt: {len(result.deleted)} Dateien, {result.freed_gb:.2f} GB)"
        )
    except OSError as e:
        logger.error(f"Aufräumen beim Start fehlgeschlagen: {e}")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Fängt alle nicht behandelten Fehler ab: Log mit Fehler-Code, kurze Nachricht
    an den Nutzer (damit er nie ohne Antwort bleibt) und Info an den Admin.
    """
    code = new_error_code()
    logger.error(f"Unbehandelter Fehler [{code}]", exc_info=context.error)

    user_id = None
    if isinstance(update, Update):
        if update.effective_user:
            user_id = update.effective_user.id
        if update.effective_message:
            try:
                await update.effective_message.reply_text(
                    f"❌ Da ist leider etwas schiefgelaufen (Fehler-Code {code}).\n"
                    "Bitte versuche es noch einmal oder starte neu mit /start."
                )
            except TelegramError:
                pass

    await notify_admin(
        context.bot,
        f"⚠️ Unbehandelter Fehler {code} (User {user_id}): "
        f"{type(context.error).__name__}: {context.error}",
    )


def main():
    """Bot starten."""
    if not TELEGRAM_BOT_TOKEN:
        logger.error(
            "TELEGRAM_BOT_TOKEN ist nicht gesetzt!\n"
            "Bitte erstelle eine .env-Datei (siehe .env.example)."
        )
        sys.exit(1)

    logger.info("🕌 QurbanFlow Bot wird gestartet...")

    missing = prepare_directories()
    if missing:
        logger.warning(
            "⚠️ Fehlende Vorlagen – Videos/PDFs schlagen fehl, bis sie da sind: "
            + ", ".join(missing)
        )

    if not ALLOWED_USER_IDS:
        if ALLOW_ALL_USERS:
            logger.warning("⚠️ ALLOW_ALL_USERS=true – JEDER Telegram-Nutzer kann den Bot verwenden!")
        else:
            logger.warning(
                "⚠️ ALLOWED_USER_IDS ist leer – der Bot lehnt alle Nutzer ab. "
                "Trage deine Telegram-User-ID in die .env ein."
            )

    # Application erstellen
    builder = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .post_init(post_init)
        # Laufende Vorgänge (Schritt + gesendete Dateien) überstehen einen Neustart.
        # Gespeichert wird alle 10 s (und beim sauberen Beenden)
        .persistence(PicklePersistence(filepath=BOT_STATE_FILE, update_interval=10))
        .read_timeout(300)
        .write_timeout(300)
        .connect_timeout(300)
        .pool_timeout(300)
    )

    # Lokalen Bot API Server verwenden (hebt Dateilimits auf: bis 2 GB)
    if TELEGRAM_API_BASE_URL:
        logger.info(f"🔗 Lokaler API-Server: {TELEGRAM_API_BASE_URL}")
        builder = builder.base_url(TELEGRAM_API_BASE_URL)
    if TELEGRAM_API_BASE_FILE_URL:
        builder = builder.base_file_url(TELEGRAM_API_BASE_FILE_URL)
    if TELEGRAM_LOCAL_MODE:
        logger.info("📂 Lokaler Modus aktiv – Dateien werden als lokale Pfade bereitgestellt")
        builder = builder.local_mode(True)

    application = builder.build()

    # Handler registrieren
    application.add_handler(get_conversation_handler(persistent=True))
    # Klicks auf Buttons, die zu keinem laufenden Schritt passen (alte Nachrichten)
    application.add_handler(CallbackQueryHandler(stale_button))
    # Globaler Cancel-Handler, falls der Nutzer gerade nicht in der Konversation ist
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CommandHandler("help", help_command))
    application.add_error_handler(error_handler)

    # Bot starten (Polling-Modus)
    logger.info("Bot läuft! Drücke Strg+C zum Beenden.")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
