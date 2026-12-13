"""
QurbanFlow – Telegram Bot Handlers (Einstieg)

Hauptmenü (/start) und Zusammenbau des ConversationHandlers.
Die eigentlichen Abläufe liegen in:
  - bot/video_flow.py  – Kurban-Video (Medien sammeln, rendern, senden)
  - bot/pdf_flow.py    – Kurban-Liste als PDF
  - bot/common.py      – States, Limits, Zugriff, Fehler-Codes, /cancel, /help
"""

import logging

from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.error import TelegramError
from telegram.helpers import escape_markdown
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
    CommandHandler,
    MessageHandler,
    TypeHandler,
    filters,
)

from bot.common import CHOOSE_AUTOMATION, cancel, is_authorized
from bot.pdf_flow import pdf_states, start_pdf_flow
from bot.video_flow import discard_temp_files, start_video_flow, video_states
from config import CONVERSATION_TIMEOUT_MIN
from core.pdf_generator import get_stats_text

logger = logging.getLogger(__name__)

MAIN_MENU = [["🎬 Kurban-Video erstellen"], ["📄 Kurban-Liste (PDF)"], ["📊 Statistik"]]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler für /start – Zeigt Auswahlmenü."""
    user = update.effective_user

    if not is_authorized(user.id):
        await update.message.reply_text("⛔ Du bist nicht berechtigt, diesen Bot zu nutzen.")
        return ConversationHandler.END

    keyboard = ReplyKeyboardMarkup(MAIN_MENU, one_time_keyboard=True, resize_keyboard=True)

    await update.message.reply_text(
        f"🕌 *Bismillah!* Willkommen, {escape_markdown(user.first_name or '', version=1)}!\n\n"
        "Was möchtest du tun?",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )

    # Temp-Daten für diese Session initialisieren
    context.user_data.clear()

    return CHOOSE_AUTOMATION


async def choose_automation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Auswahl zwischen Video, PDF und Statistik."""
    text = update.message.text.strip()

    if text == "🎬 Kurban-Video erstellen":
        return await start_video_flow(update, context)

    if text == "📄 Kurban-Liste (PDF)":
        return await start_pdf_flow(update, context)

    if text == "📊 Statistik":
        await update.message.reply_text(
            get_stats_text(),
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(MAIN_MENU, one_time_keyboard=True, resize_keyboard=True),
        )
        return CHOOSE_AUTOMATION

    await update.message.reply_text("Bitte wähle eine der Optionen.")
    return CHOOSE_AUTOMATION


async def conversation_timeout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Vorgang nach CONVERSATION_TIMEOUT_MIN Minuten ohne Nachricht beenden und aufräumen."""
    user = getattr(update, "effective_user", None)
    chat = getattr(update, "effective_chat", None)
    if user:
        discard_temp_files(user.id)
    context.user_data.clear()
    logger.info(f"Vorgang wegen Inaktivität beendet (User {user.id if user else '?'})")
    if chat:
        try:
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"⏰ Dein Vorgang wurde nach {CONVERSATION_TIMEOUT_MIN} Minuten ohne Nachricht "
                    "beendet. Sende /start, um neu zu beginnen."
                ),
                reply_markup=ReplyKeyboardRemove(),
            )
        except TelegramError as e:
            logger.warning(f"Timeout-Nachricht konnte nicht gesendet werden: {e}")


def get_conversation_handler(persistent: bool = False) -> ConversationHandler:
    """
    Erstellt den Konversations-Handler aus Hauptmenü, Video- und PDF-Ablauf.

    Args:
        persistent: True im echten Bot (mit PicklePersistence) – laufende Vorgänge
            überstehen dann einen Neustart. In Tests ohne Persistence: False.
    """
    timeout = CONVERSATION_TIMEOUT_MIN * 60 if CONVERSATION_TIMEOUT_MIN > 0 else None
    return ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            CHOOSE_AUTOMATION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, choose_automation),
            ],
            **video_states(),
            **pdf_states(),
            # Läuft, wenn conversation_timeout ohne Nachricht abgelaufen ist
            ConversationHandler.TIMEOUT: [TypeHandler(Update, conversation_timeout)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
        conversation_timeout=timeout,
        name="kurban_flow",
        persistent=persistent,
    )
