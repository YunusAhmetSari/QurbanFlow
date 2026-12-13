"""
QurbanFlow – PDF-Listen-Ablauf im Bot

   1. Startnummer wählen (auto = fortlaufend, oder eigene Zahl)
   2. Name eingeben (max. 7×) → Kurban-Typ wählen
   3. Zusammenfassung + ggf. Korrektur (bearbeiten, löschen, hinzufügen)
   4. PDF generieren & senden, Zähler hochsetzen

Texte mit Nutzereingaben (Namen) werden als HTML mit esc() gesendet,
damit Sonderzeichen wie _ * ` die Formatierung nicht zerstören.
"""

import asyncio
import logging

from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, filters

from bot import common
from bot.common import (
    PDF_CHOOSE_TYPE,
    PDF_CONFIRM,
    PDF_EDIT_CHOICE,
    PDF_EDIT_NAME,
    PDF_EDIT_TYPE,
    PDF_ENTER_NAME,
    PDF_MORE_NAMES,
    PDF_START_NUMBER,
    esc,
    new_error_code,
)
from config import KURBAN_TYPES, NOTIFY_USER_ID
from core.pdf_generator import generate_kurban_pdf, get_next_number, save_last_number

logger = logging.getLogger(__name__)


async def start_pdf_flow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Startet den PDF-Ablauf (aus dem Hauptmenü)."""
    context.user_data["pdf_entries"] = []
    next_number = get_next_number()

    await update.message.reply_text(
        "📄 *Kurban-Liste erstellen*\n\n"
        f"🔢 Mit welcher *Nummer* soll die Liste beginnen?\n"
        f"Tippe auf *auto* (nächste freie Nummer: {next_number}) "
        f"oder gib eine eigene Zahl ein.",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardMarkup(
            [[f"auto ({next_number})"]], one_time_keyboard=True, resize_keyboard=True
        ),
    )
    return PDF_START_NUMBER


def _pdf_start(context: ContextTypes.DEFAULT_TYPE) -> int:
    """Startnummer der aktuellen PDF-Liste."""
    return context.user_data.get("pdf_start_number", 1)


async def pdf_start_number(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Startnummer wählen ('auto' oder eigene Zahl)."""
    text = update.message.text.strip().lower()
    next_number = get_next_number()

    if text.startswith("auto"):
        start = next_number
    elif text.isdigit() and int(text) >= 1:
        start = int(text)
    else:
        await update.message.reply_text(
            f"❌ Bitte tippe auf „auto ({next_number})“ oder gib eine ganze Zahl ab 1 ein.",
            reply_markup=ReplyKeyboardMarkup(
                [[f"auto ({next_number})"]], one_time_keyboard=True, resize_keyboard=True
            ),
        )
        return PDF_START_NUMBER

    context.user_data["pdf_start_number"] = start
    warning = ""
    if start < next_number:
        warning = (
            f"⚠️ Achtung: Nummern bis {next_number - 1} wurden schon vergeben – "
            f"es kann doppelte Nummern geben.\n\n"
        )

    await update.message.reply_text(
        f"{warning}🔢 Die Liste beginnt mit Nummer <b>{start}</b>.\n\n"
        f"✏️ Gib jetzt den <b>1. Namen</b> ein:",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )
    return PDF_ENTER_NAME


async def pdf_enter_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Namen für PDF-Eintrag eingeben."""
    name = update.message.text.strip()

    if not name:
        await update.message.reply_text("❌ Der Name darf nicht leer sein. Bitte erneut eingeben:")
        return PDF_ENTER_NAME

    context.user_data["pdf_current_name"] = name
    entry_num = len(context.user_data["pdf_entries"]) + 1

    # Kurban-Typ Auswahl
    keyboard = ReplyKeyboardMarkup(
        [[t] for t in KURBAN_TYPES],
        one_time_keyboard=True,
        resize_keyboard=True,
    )

    await update.message.reply_text(
        f"👤 Name: <b>{esc(name)}</b>\n\n"
        f"Wähle den <b>Kurban-Typ</b> für Eintrag {entry_num}:",
        parse_mode="HTML",
        reply_markup=keyboard,
    )
    return PDF_CHOOSE_TYPE


async def pdf_choose_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Kurban-Typ auswählen."""
    kurban_type = update.message.text.strip()

    if kurban_type not in KURBAN_TYPES:
        keyboard = ReplyKeyboardMarkup(
            [[t] for t in KURBAN_TYPES],
            one_time_keyboard=True,
            resize_keyboard=True,
        )
        await update.message.reply_text(
            "❌ Ungültiger Typ. Bitte wähle eine der Optionen:",
            reply_markup=keyboard,
        )
        return PDF_CHOOSE_TYPE

    name = context.user_data["pdf_current_name"]
    context.user_data["pdf_entries"].append((name, kurban_type))
    context.user_data.pop("pdf_current_name", None)

    entry_count = len(context.user_data["pdf_entries"])

    await update.message.reply_text(
        f"✅ Eintrag {entry_count} gespeichert:\n"
        f"  {_pdf_start(context) + entry_count - 1}. <b>{esc(name.upper())}</b> — {kurban_type}",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )

    if entry_count >= 7:
        # Max erreicht → direkt zur Zusammenfassung
        await update.message.reply_text(
            "📋 Maximum von 7 Einträgen erreicht!",
        )
        return await _show_pdf_summary(update, context)

    # Weitere Namen?
    keyboard = ReplyKeyboardMarkup(
        [["➕ Weiteren Namen hinzufügen"], ["✅ Fertig – PDF erstellen"]],
        one_time_keyboard=True,
        resize_keyboard=True,
    )

    await update.message.reply_text(
        f"Möchtest du einen weiteren Namen hinzufügen? ({entry_count}/7)",
        reply_markup=keyboard,
    )
    return PDF_MORE_NAMES


async def pdf_more_names(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Weitere Namen oder fertig."""
    text = update.message.text.strip()

    if text == "➕ Weiteren Namen hinzufügen":
        entry_count = len(context.user_data["pdf_entries"])
        await update.message.reply_text(
            f"✏️ Gib den *{entry_count + 1}. Namen* ein:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return PDF_ENTER_NAME

    elif text == "✅ Fertig – PDF erstellen":
        return await _show_pdf_summary(update, context)

    else:
        await update.message.reply_text("Bitte wähle eine der Optionen.")
        return PDF_MORE_NAMES


async def _show_pdf_summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Zeigt die PDF-Zusammenfassung mit Korrekturmöglichkeit."""
    entries = context.user_data["pdf_entries"]

    start = _pdf_start(context)
    lines = ["📋 <b>Zusammenfassung der Kurban-Liste:</b>\n"]
    for i, (name, kurban_type) in enumerate(entries):
        num = start + i
        lines.append(f"  {num}. <b>{esc(name.upper())}</b> — {kurban_type}")

    lines.append(f"\n🔢 Nummern: {start}–{start + len(entries) - 1}")

    buttons = [
        ["✅ PDF erstellen"],
        ["✏️ Eintrag bearbeiten"],
        ["🗑️ Eintrag löschen"],
    ]
    if len(entries) < 7:
        buttons.append(["➕ Eintrag hinzufügen"])
    buttons.append(["❌ Abbrechen"])

    keyboard = ReplyKeyboardMarkup(
        buttons,
        one_time_keyboard=True,
        resize_keyboard=True,
    )

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=keyboard,
    )
    return PDF_CONFIRM


async def pdf_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: PDF-Zusammenfassung bestätigen, bearbeiten oder löschen."""
    text = update.message.text.strip()

    if text == "❌ Abbrechen":
        await update.message.reply_text(
            "❌ Abgebrochen. Sende /start um von vorne zu beginnen.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ConversationHandler.END

    elif text == "✅ PDF erstellen":
        return await _generate_and_send_pdf(update, context)

    elif text == "✏️ Eintrag bearbeiten":
        entries = context.user_data["pdf_entries"]

        buttons = []
        for i, (name, kurban_type) in enumerate(entries):
            num = _pdf_start(context) + i
            buttons.append([f"{num}. {name.upper()} – {kurban_type}"])

        buttons.append(["↩️ Zurück"])

        keyboard = ReplyKeyboardMarkup(
            buttons,
            one_time_keyboard=True,
            resize_keyboard=True,
        )
        await update.message.reply_text(
            "✏️ Welchen Eintrag möchtest du bearbeiten?",
            reply_markup=keyboard,
        )
        return PDF_EDIT_CHOICE

    elif text == "🗑️ Eintrag löschen":
        entries = context.user_data["pdf_entries"]

        if len(entries) <= 1:
            await update.message.reply_text(
                "❌ Du musst mindestens einen Eintrag behalten.\n"
                "Sende /cancel um komplett abzubrechen."
            )
            return await _show_pdf_summary(update, context)

        buttons = []
        for i, (name, kurban_type) in enumerate(entries):
            num = _pdf_start(context) + i
            buttons.append([f"🗑️ {num}. {name.upper()} – {kurban_type}"])

        buttons.append(["↩️ Zurück"])

        keyboard = ReplyKeyboardMarkup(
            buttons,
            one_time_keyboard=True,
            resize_keyboard=True,
        )
        await update.message.reply_text(
            "🗑️ Welchen Eintrag möchtest du löschen?",
            reply_markup=keyboard,
        )
        return PDF_EDIT_CHOICE

    elif text == "➕ Eintrag hinzufügen":
        entries = context.user_data["pdf_entries"]
        if len(entries) >= 7:
            await update.message.reply_text("❌ Maximum von 7 Einträgen bereits erreicht.")
            return await _show_pdf_summary(update, context)
        await update.message.reply_text(
            f"✏️ Gib den *{len(entries) + 1}. Namen* ein:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return PDF_ENTER_NAME

    else:
        await update.message.reply_text("Bitte wähle eine der Optionen.")
        return PDF_CONFIRM


async def pdf_edit_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Eintrag zum Bearbeiten/Löschen auswählen."""
    text = update.message.text.strip()

    if text == "↩️ Zurück":
        return await _show_pdf_summary(update, context)

    entries = context.user_data["pdf_entries"]


    # Löschen?
    if text.startswith("🗑️ "):
        # Index aus der Nummer extrahieren
        for i, (name, kurban_type) in enumerate(entries):
            num = _pdf_start(context) + i
            expected = f"🗑️ {num}. {name.upper()} – {kurban_type}"
            if text == expected:
                removed = entries.pop(i)
                await update.message.reply_text(
                    f"🗑️ Eintrag gelöscht: {removed[0].upper()} – {removed[1]}",
                    reply_markup=ReplyKeyboardRemove(),
                )
                return await _show_pdf_summary(update, context)

    # Bearbeiten
    for i, (name, kurban_type) in enumerate(entries):
        num = _pdf_start(context) + i
        expected = f"{num}. {name.upper()} – {kurban_type}"
        if text == expected:
            context.user_data["pdf_edit_index"] = i
            await update.message.reply_text(
                f"✏️ Eintrag {num}: <b>{esc(name.upper())}</b> – {kurban_type}\n\n"
                f"Gib den <b>neuen Namen</b> ein\n"
                f"<i>(oder sende /keep um den Namen beizubehalten):</i>",
                parse_mode="HTML",
                reply_markup=ReplyKeyboardRemove(),
            )
            return PDF_EDIT_NAME

    await update.message.reply_text("❌ Eintrag nicht gefunden. Bitte wähle erneut.")
    return await _show_pdf_summary(update, context)


async def pdf_edit_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Bearbeiteten Namen eingeben."""
    text = update.message.text.strip()
    idx = context.user_data["pdf_edit_index"]
    entries = context.user_data["pdf_entries"]

    if text == "/keep":
        # Name beibehalten, nur Typ ändern
        context.user_data["pdf_edit_new_name"] = entries[idx][0]
    else:
        context.user_data["pdf_edit_new_name"] = text

    keyboard = ReplyKeyboardMarkup(
        [[t] for t in KURBAN_TYPES],
        one_time_keyboard=True,
        resize_keyboard=True,
    )

    await update.message.reply_text(
        f"Wähle den *neuen Kurban-Typ*\n"
        f"_(aktuell: {entries[idx][1]}):_",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    return PDF_EDIT_TYPE


async def pdf_edit_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Bearbeiteten Kurban-Typ auswählen."""
    kurban_type = update.message.text.strip()

    if kurban_type not in KURBAN_TYPES:
        keyboard = ReplyKeyboardMarkup(
            [[t] for t in KURBAN_TYPES],
            one_time_keyboard=True,
            resize_keyboard=True,
        )
        await update.message.reply_text(
            "❌ Ungültiger Typ. Bitte wähle eine der Optionen:",
            reply_markup=keyboard,
        )
        return PDF_EDIT_TYPE

    idx = context.user_data["pdf_edit_index"]
    new_name = context.user_data["pdf_edit_new_name"]
    entries = context.user_data["pdf_entries"]

    old_name, old_type = entries[idx]
    entries[idx] = (new_name, kurban_type)

    await update.message.reply_text(
        f"✅ Eintrag aktualisiert:\n"
        f"  Alt: {esc(old_name.upper())} – {old_type}\n"
        f"  Neu: <b>{esc(new_name.upper())}</b> – {kurban_type}",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )

    # Aufräumen
    context.user_data.pop("pdf_edit_index", None)
    context.user_data.pop("pdf_edit_new_name", None)

    return await _show_pdf_summary(update, context)


async def _generate_and_send_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Generiert das PDF und sendet es an den User."""
    entries = context.user_data["pdf_entries"]


    await update.message.reply_text(
        "⏳ *PDF wird erstellt...*",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )

    start_num = _pdf_start(context)
    end_num = start_num + len(entries) - 1

    try:
        pdf_path = await asyncio.to_thread(
            generate_kurban_pdf,
            entries=list(entries),
            start_number=start_num,
        )
        save_last_number(end_num)

        file_size = pdf_path.stat().st_size
        file_size_kb = file_size / 1024

        # PDF an User senden
        with open(str(pdf_path), "rb") as pdf_file:
            await context.bot.send_document(
                chat_id=update.effective_chat.id,
                document=pdf_file,
                filename=pdf_path.name,
                caption=(
                    f"📄 Kurban-Liste erstellt!\n"
                    f"🔢 Nummern: {start_num}–{end_num}\n"
                    f"👥 Einträge: {len(entries)}\n"
                    f"📦 Größe: {file_size_kb:.0f} KB"
                ),
            )

        logger.info(f"PDF an User {update.effective_user.id} gesendet: {pdf_path.name}")

        # PDF auch an NOTIFY_USER senden (nicht doppelt an dieselbe Person)
        if NOTIFY_USER_ID and NOTIFY_USER_ID != update.effective_user.id:
            try:
                with open(str(pdf_path), "rb") as pdf_file:
                    await context.bot.send_document(
                        chat_id=NOTIFY_USER_ID,
                        document=pdf_file,
                        filename=pdf_path.name,
                        caption=(
                            f"🔔 Neue Kurban-Liste erstellt!\n"
                            f"🔢 Nummern: {start_num}–{end_num}\n"
                            f"👥 Einträge: {len(entries)}"
                        ),
                    )
            except Exception as e:
                logger.error(f"PDF-Benachrichtigung an NOTIFY_USER fehlgeschlagen: {e}")

        await update.message.reply_text(
            "✨ Fertig! Sende /start um eine neue Automatisierung zu starten.",
            parse_mode="Markdown",
        )

    except Exception as e:
        code = new_error_code()
        logger.error(f"PDF-Generierung fehlgeschlagen [{code}]: {e}", exc_info=True)
        await update.message.reply_text(
            f"❌ Das PDF konnte leider nicht erstellt werden (Fehler-Code {code}).\n"
            "Bitte versuche es erneut mit /start. Wenn es wieder passiert, "
            "gib den Fehler-Code an den Admin weiter."
        )
        await common.notify_admin(
            context.bot,
            f"⚠️ PDF-Fehler {code} bei User {update.effective_user.id}: {type(e).__name__}: {e}",
        )

    return ConversationHandler.END


def pdf_states() -> dict:
    """States des PDF-Ablaufs für den ConversationHandler."""
    text = filters.TEXT & ~filters.COMMAND
    return {
        PDF_START_NUMBER: [MessageHandler(text, pdf_start_number)],
        PDF_ENTER_NAME: [MessageHandler(text, pdf_enter_name)],
        PDF_CHOOSE_TYPE: [MessageHandler(text, pdf_choose_type)],
        PDF_MORE_NAMES: [MessageHandler(text, pdf_more_names)],
        PDF_CONFIRM: [MessageHandler(text, pdf_confirm)],
        PDF_EDIT_CHOICE: [MessageHandler(text, pdf_edit_choice)],
        PDF_EDIT_NAME: [
            MessageHandler(text, pdf_edit_name),
            CommandHandler("keep", pdf_edit_name),
        ],
        PDF_EDIT_TYPE: [MessageHandler(text, pdf_edit_type)],
    }
