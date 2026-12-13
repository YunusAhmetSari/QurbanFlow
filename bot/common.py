"""
QurbanFlow – Gemeinsame Bausteine der Bot-Handler

States, Button-Texte, Limits, Zugriffsprüfung, HTML-Escaping,
Fehler-Codes, Admin-Benachrichtigung sowie /cancel und /help.

Hinweis: Andere Module rufen notify_admin als common.notify_admin(...) auf,
damit Tests sie an einer Stelle ersetzen können.
"""

import html
import logging
import uuid

from telegram import Update, ReplyKeyboardRemove
from telegram.error import TelegramError
from telegram.ext import ContextTypes, ConversationHandler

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


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler für /cancel – Bricht den Workflow ab."""
    await update.message.reply_text(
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
