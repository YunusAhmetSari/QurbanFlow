"""
QurbanFlow – Gemeinsame Bausteine der Bot-Handler

States, Button-Texte, Inline-Buttons, Limits, Zugriffsprüfung, HTML-Escaping,
Fehler-Codes, Admin-Benachrichtigung sowie /cancel und /help.

Hinweis: Andere Module rufen notify_admin als common.notify_admin(...) auf,
damit Tests sie an einer Stelle ersetzen können.
"""

import html
import logging
import re
import uuid
from typing import Iterable, Union

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, ReplyKeyboardRemove
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, ContextTypes, ConversationHandler

from config import ADMIN_USER_ID, ALLOW_ALL_USERS, ALLOWED_USER_IDS

logger = logging.getLogger(__name__)

# ── Konversations-States ────────────────────────────────────────────────────
# Gemeinsam
CHOOSE_AUTOMATION = 0

# Video-Flow
AWAITING_FLYER = 1
CONFIRM_NAME = 2
AWAITING_ANIMAL_PHOTO = 3
AWAITING_SLAUGHTER_VIDEO = 4
AWAITING_DISTRIBUTION_VIDEO = 5
CONFIRM_ASSEMBLY = 6

# PDF-Flow
PDF_START_NUMBER = 10
PDF_ENTER_NAME = 11
PDF_CHOOSE_TYPE = 12
PDF_MORE_NAMES = 13
PDF_CONFIRM = 14
PDF_EDIT_CHOICE = 15
PDF_EDIT_NAME = 16
PDF_EDIT_TYPE = 17

# ── Medien-Sammelschritte ───────────────────────────────────────────────────
BTN_DONE = "✅ Fertig"
BTN_SKIP = "⏩ Überspringen"
MAX_FILES_PER_STEP = 10  # Obergrenze pro Schritt, damit das Video nicht ausufert

# Telegram-Limits ohne eigenen Bot-API-Server (mit lokalem Server: 2 GB)
DOWNLOAD_LIMIT_MB = 20
UPLOAD_LIMIT_MB = 50


def is_authorized(user_id: int) -> bool:
    """
    Prüft ob der User berechtigt ist.

    Ohne ALLOWED_USER_IDS ist der Bot gesperrt, außer ALLOW_ALL_USERS=true
    ist ausdrücklich gesetzt.
    """
    if ALLOWED_USER_IDS:
        return user_id in ALLOWED_USER_IDS
    return ALLOW_ALL_USERS


def esc(value) -> str:
    """Escaped einen Wert für parse_mode="HTML" (Namen, Pfade, ...)."""
    return html.escape(str(value), quote=False)


def new_error_code() -> str:
    """Kurzer Fehler-Code, den der Nutzer nennen kann und der im Log steht."""
    return uuid.uuid4().hex[:6].upper()


async def notify_admin(bot, text: str) -> None:
    """Schickt dem Admin (ADMIN_USER_ID) eine Nachricht – Fehler beim Senden werden nur geloggt."""
    if not ADMIN_USER_ID:
        return
    try:
        await bot.send_message(chat_id=ADMIN_USER_ID, text=text[:3500])
    except TelegramError as e:
        logger.error(f"Admin-Benachrichtigung fehlgeschlagen: {e}")


# ── Inline-Buttons ──────────────────────────────────────────────────────────
# Buttons hängen direkt unter der Nachricht (statt einer Tastatur unten).
# Ein Button schickt dem Bot seinen "data"-Wert. Meist ist das einfach der
# Button-Text – so verarbeiten die Handler Klick und getippten Text gleich.

Button = Union[str, tuple]  # "Text"  oder  ("Text", "data")


def inline_keyboard(rows: Iterable[Iterable[Button]]) -> InlineKeyboardMarkup:
    """
    Baut Inline-Buttons aus Zeilen.
    Jeder Button ist "Text" (data = Text) oder ("Text", "data").
    """
    keyboard = []
    for row in rows:
        line = []
        for button in row:
            text, data = button if isinstance(button, tuple) else (button, button)
            line.append(InlineKeyboardButton(text, callback_data=data))
        keyboard.append(line)
    return InlineKeyboardMarkup(keyboard)


def user_input(update: Update) -> str:
    """Eingabe des Nutzers: Daten des geklickten Buttons oder getippter Text."""
    query = getattr(update, "callback_query", None)
    if query is not None:
        return (query.data or "").strip()
    message = getattr(update, "message", None)
    return ((message.text if message else "") or "").strip()


def button_pattern(*values: str) -> str:
    """Regex, die genau diese Button-Daten erkennt (für CallbackQueryHandler)."""
    return "^(" + "|".join(re.escape(v) for v in values) + ")$"


async def _mark_choice(query) -> None:
    """Buttons unter der Nachricht entfernen und die Auswahl darunter vermerken."""
    chosen = query.data
    markup = query.message.reply_markup if query.message else None
    if markup:
        for row in markup.inline_keyboard:
            for button in row:
                if button.callback_data == query.data:
                    chosen = button.text
    try:
        if query.message and query.message.text:
            await query.edit_message_text(
                f"{query.message.text_html}\n\n➡️ <b>{esc(chosen)}</b>",
                parse_mode="HTML",
            )
        else:
            await query.edit_message_reply_markup(reply_markup=None)
    except TelegramError as e:
        # z.B. Nachricht zu alt oder schon bearbeitet – nicht schlimm
        logger.debug(f"Buttons konnten nicht entfernt werden: {e}")


def on_button(handler, *values: str, pattern: str = None, block: bool = True) -> CallbackQueryHandler:
    """
    CallbackQueryHandler für einen bestehenden Handler: bestätigt den Klick,
    entfernt die Buttons (kein Doppelklick) und ruft dann den Handler auf.
    """
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
        await _mark_choice(query)
        return await handler(update, context)

    wrapper.__name__ = f"button_{getattr(handler, '__name__', 'handler')}"
    return CallbackQueryHandler(wrapper, pattern=pattern or button_pattern(*values), block=block)


async def stale_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Klick auf einen Button aus einem früheren Schritt/Vorgang."""
    query = update.callback_query
    await query.answer("Dieser Button ist nicht mehr aktiv.", show_alert=False)
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except TelegramError:
        pass


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler für /cancel – Bricht den Workflow ab."""
    await update.effective_message.reply_text(
        "❌ Abgebrochen. Sende /start um von vorne zu beginnen.",
        reply_markup=ReplyKeyboardRemove(),
    )
    context.user_data.clear()
    return ConversationHandler.END


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler für /help."""
    await update.message.reply_text(
        "🕌 *QurbanFlow – Hilfe*\n\n"
        "*Befehle:*\n"
        "/start – Neues Kurban-Video oder PDF erstellen\n"
        "/cancel – Aktuellen Vorgang abbrechen\n"
        "/fertig – Aktuellen Schritt abschließen\n"
        "/help – Diese Hilfe anzeigen\n\n"
        "*🎬 Video-Flow:*\n"
        "1️⃣ Flyer-Bild(er) senden\n"
        "2️⃣ Spendername eingeben (geht auch direkt nach den Flyern)\n"
        "3️⃣ Opfertier-Bild(er) senden (oder überspringen)\n"
        "4️⃣ Schlachtungsvideo(s) senden\n"
        "5️⃣ Verteilungsvideo(s) senden (oder überspringen)\n"
        "6️⃣ Video wird automatisch erstellt! 🎬\n"
        f"_Pro Schritt sind bis zu {MAX_FILES_PER_STEP} Dateien möglich – "
        f"danach auf {BTN_DONE} tippen oder /fertig senden._\n\n"
        "*📄 PDF-Listen-Flow:*\n"
        "1️⃣ Startnummer wählen (auto = fortlaufend)\n"
        "2️⃣ Namen eingeben (max. 7)\n"
        "3️⃣ Kurban-Typ wählen\n"
        "4️⃣ Zusammenfassung prüfen/korrigieren\n"
        "5️⃣ PDF wird automatisch erstellt! 📄",
        parse_mode="Markdown",
    )
