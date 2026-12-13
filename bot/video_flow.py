"""
QurbanFlow – Video-Ablauf im Bot

Pro Schritt beliebig viele Dateien (bis MAX_FILES_PER_STEP), abschließen mit "✅ Fertig":
   1. Flyer-Bilder (mind. 1) → Spendername eingeben
   2. Opfertier-Bilder (optional)
   3. Schlachtungsvideos (mind. 1)
   4. Verteilungsvideos (optional)
   5. Zusammenfassung → Rendern im Hintergrund → Video zurücksenden
"""

import asyncio
import logging
import re
import shutil
from pathlib import Path

from telegram import Update, ReplyKeyboardRemove
from telegram.constants import ChatAction
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    CallbackQueryHandler,
    ContextTypes,
    ConversationHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from bot import common
from bot.common import (
    AWAITING_ANIMAL_PHOTO,
    AWAITING_DISTRIBUTION_VIDEO,
    AWAITING_FLYER,
    AWAITING_SLAUGHTER_VIDEO,
    BTN_DONE,
    BTN_SKIP,
    CONFIRM_ASSEMBLY,
    CONFIRM_NAME,
    DOWNLOAD_LIMIT_MB,
    MAX_FILES_PER_STEP,
    UPLOAD_LIMIT_MB,
    button_pattern,
    inline_keyboard,
    on_button,
    user_input,
    esc,
    new_error_code,
)
from config import DISK_WARN_GB, DONORS_DIR, NOTIFY_USER_ID, TELEGRAM_LOCAL_MODE
from core.donor_manager import create_donor_folder, normalize_name
from core.errors import UserFacingError
from core.storage import cleanup_storage, free_space_gb
from core.video_assembler import assemble_video

logger = logging.getLogger(__name__)


def discard_temp_files(user_id: int) -> None:
    """Löscht Flyer, die noch im Temp-Ordner liegen (Vorgang abgebrochen/abgelaufen)."""
    temp_dir = DONORS_DIR / "_temp" / str(user_id)
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)


async def start_video_flow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Startet den Video-Ablauf (aus dem Hauptmenü)."""
    context.user_data["media_files"] = {key: [] for key in MEDIA_STEPS}
    await update.effective_message.reply_text(
        "📸 *Schritt 1:* Sende mir bitte den *Flyer* (Vollbild) als Foto.\n"
        "Du kannst auch *mehrere Flyer* schicken (auch als Album).\n"
        f"Danach tippe auf *{BTN_DONE}* – oder schreib direkt den *Spendernamen*.",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    return AWAITING_FLYER


# Schlüssel in media_files → (Dateiname-Präfix, Anzeige-Name, Mehrzahl, Medientyp)
MEDIA_STEPS = {
    "flyer": ("flyer", "Flyer", "Flyer", "image"),
    "animal": ("animal", "Opfertier-Bild", "Opfertier-Bilder", "image"),
    "slaughter": ("slaughter", "Schlachtungsvideo", "Schlachtungsvideos", "video"),
    "distribution": ("distribution", "Verteilungsvideo", "Verteilungsvideos", "video"),
}

# Wartezeit nach der letzten Datei eines Albums, bevor die Sammelbestätigung kommt
ALBUM_ACK_DELAY = 1.5


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}


def _collect_data(state: int) -> str:
    """Button-Daten für "Fertig/Überspringen" – je Schritt verschieden, damit ein
    alter Fertig-Button aus einem früheren Schritt nicht den aktuellen beendet."""
    return f"collect:{state}"


def _keyboard(state: int, count: int, optional: bool):
    """Button für Sammelschritte: 'Überspringen' solange leer (optional), danach 'Fertig'."""
    if count > 0:
        return inline_keyboard([[(BTN_DONE, _collect_data(state))]])
    if optional:
        return inline_keyboard([[(BTN_SKIP, _collect_data(state))]])
    return None


def _extract_media(message, kind: str):
    """
    Holt das passende Telegram-Medienobjekt aus einer Nachricht.

    Args:
        message: Telegram-Nachricht
        kind: "image" oder "video"

    Returns:
        (Medienobjekt, Dateiendung) oder (None, None), wenn der Typ nicht passt
    """
    document = message.document
    doc_ext = Path(document.file_name).suffix.lower() if document and document.file_name else ""
    doc_mime = (document.mime_type or "").lower() if document else ""

    if kind == "image":
        if message.photo:
            return message.photo[-1], ".jpg"
        if document and (doc_ext in IMAGE_EXTENSIONS or
                         (doc_mime.startswith("image/") and "hei" not in doc_mime)):
            return document, doc_ext if doc_ext in IMAGE_EXTENSIONS else ".jpg"
    else:
        if message.video:
            return message.video, ".mp4"
        if document and (doc_ext in VIDEO_EXTENSIONS or doc_mime.startswith("video/")):
            return document, doc_ext if doc_ext in VIDEO_EXTENSIONS else ".mp4"
    return None, None


async def _receive_media(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    key: str,
    target_dir: Path,
    state: int,
    optional: bool,
) -> int:
    """Gemeinsamer Ablauf: eine Datei für einen Sammelschritt empfangen und speichern."""
    prefix, label, _, kind = MEDIA_STEPS[key]
    files = context.user_data["media_files"][key]
    in_album = bool(getattr(update.message, "media_group_id", None))

    if len(files) >= MAX_FILES_PER_STEP:
        if in_album:
            _album_note(update, context, key, state, optional, "skipped")
            return state
        await update.effective_message.reply_text(
            f"⚠️ Maximal {MAX_FILES_PER_STEP} Dateien pro Schritt. "
            f"Diese Datei wurde nicht übernommen – tippe auf *{BTN_DONE}*.",
            parse_mode="Markdown",
            reply_markup=_keyboard(state, len(files), optional),
        )
        return state

    media, ext = _extract_media(update.message, kind)
    if media is None:
        if in_album:
            _album_note(update, context, key, state, optional, "wrong")
            return state
        wanted = "ein *Foto*" if kind == "image" else "ein *Video*"
        await update.effective_message.reply_text(
            f"❌ Hier erwarte ich {wanted} ({label}).\n"
            f"Wenn du alles gesendet hast, tippe auf *{BTN_DONE}*.",
            parse_mode="Markdown",
            reply_markup=_keyboard(state, len(files), optional),
        )
        return state

    # Ohne eigenen Bot-API-Server dürfen Bots nur Dateien bis 20 MB herunterladen
    size_mb = (getattr(media, "file_size", 0) or 0) / 1024 / 1024
    if not TELEGRAM_LOCAL_MODE and size_mb > DOWNLOAD_LIMIT_MB:
        await update.effective_message.reply_text(
            f"❌ Diese Datei ist {size_mb:.0f} MB groß. Ohne eigenen Telegram-Server kann ich "
            f"nur Dateien bis {DOWNLOAD_LIMIT_MB} MB annehmen.\n"
            "Bitte kürze oder komprimiere das Video und sende es erneut.",
            reply_markup=_keyboard(state, len(files), optional),
        )
        return state

    number = len(files) + 1
    target_dir.mkdir(parents=True, exist_ok=True)
    file_path = target_dir / f"{prefix}_{number}{ext}"
    try:
        file = await media.get_file()
        await file.download_to_drive(str(file_path))
    except BadRequest as e:
        logger.warning(f"Download abgelehnt ({label} {number}): {e}")
        if "too big" in str(e).lower():
            text = (
                f"❌ Die Datei ist zu groß für Telegram-Bots (max. {DOWNLOAD_LIMIT_MB} MB). "
                "Bitte kürze oder komprimiere sie und sende sie erneut."
            )
        else:
            text = "❌ Telegram hat die Datei nicht herausgegeben. Bitte sende sie erneut."
        await update.effective_message.reply_text(text, reply_markup=_keyboard(state, len(files), optional))
        return state
    except (TelegramError, OSError) as e:
        logger.error(f"Download fehlgeschlagen ({label} {number}): {e}")
        file_path.unlink(missing_ok=True)
        await update.effective_message.reply_text(
            "❌ Die Datei konnte nicht heruntergeladen werden (Verbindungsproblem). "
            "Bitte sende sie erneut.",
            reply_markup=_keyboard(state, len(files), optional),
        )
        return state
    files.append(str(file_path))

    if in_album:
        # Album: eine Sammelbestätigung statt einer Nachricht pro Datei
        _album_note(update, context, key, state, optional, "ok")
        return state

    await update.effective_message.reply_text(
        f"✅ {label} {number} erhalten.\n"
        f"_Weitere senden oder auf {BTN_DONE} tippen._",
        parse_mode="Markdown",
        reply_markup=_keyboard(state, len(files), optional),
    )
    return state


# ── Alben: Sammelbestätigung ────────────────────────────────────────────────
# Telegram schickt ein Album als einzelne Nachrichten mit gleicher media_group_id.
# Wir zählen mit und antworten erst, wenn ALBUM_ACK_DELAY Sekunden nichts mehr kam.
# (Bewusst nicht in user_data: das wird gespeichert und muss "picklebar" bleiben.)
_album_acks: dict = {}  # (chat_id, media_group_id) → dict mit Zählern und Task


def _album_note(update: Update, context, key: str, state: int, optional: bool, kind: str) -> None:
    """Merkt sich eine Datei eines Albums und (re)startet den Timer für die Sammelbestätigung."""
    chat_id = update.effective_chat.id
    album_key = (chat_id, update.message.media_group_id)
    entry = _album_acks.get(album_key)
    if entry is None:
        entry = {"ok": 0, "skipped": 0, "wrong": 0, "key": key, "state": state, "optional": optional}
        _album_acks[album_key] = entry
    entry[kind] += 1
    entry["message"] = update.message
    if entry.get("task"):
        entry["task"].cancel()
    entry["task"] = asyncio.create_task(_send_album_ack(album_key, context))


async def _send_album_ack(album_key, context) -> None:
    try:
        await asyncio.sleep(ALBUM_ACK_DELAY)
    except asyncio.CancelledError:
        return
    entry = _album_acks.pop(album_key, None)
    if entry is None:
        return
    key, optional = entry["key"], entry["optional"]
    _, label, plural, kind = MEDIA_STEPS[key]
    total = len(context.user_data.get("media_files", {}).get(key, []))

    lines = []
    if entry["ok"]:
        lines.append(f"✅ {entry['ok']} {plural if entry['ok'] > 1 else label} aus dem Album erhalten "
                     f"(insgesamt {total}).")
    if entry["skipped"]:
        lines.append(f"⚠️ {entry['skipped']} Datei(en) nicht übernommen – "
                     f"maximal {MAX_FILES_PER_STEP} pro Schritt.")
    if entry["wrong"]:
        wanted = "Fotos" if kind == "image" else "Videos"
        lines.append(f"❌ {entry['wrong']} Datei(en) übersprungen – hier erwarte ich {wanted}.")
    lines.append(f"Weitere senden oder auf {BTN_DONE} tippen.")
    try:
        await entry["message"].reply_text("\n".join(lines), reply_markup=_keyboard(entry["state"], total, optional))
    except TelegramError as e:
        logger.warning(f"Album-Bestätigung fehlgeschlagen: {e}")


def _cancel_album_acks(chat_id: int) -> None:
    """Offene Sammelbestätigungen verwerfen (z.B. wenn der Nutzer schon auf Fertig getippt hat)."""
    for album_key in [k for k in _album_acks if k[0] == chat_id]:
        entry = _album_acks.pop(album_key)
        if entry.get("task"):
            entry["task"].cancel()


def _text_hint(state: int, label: str, optional: bool):
    """Erzeugt einen Handler für Text, der in einem Sammelschritt nicht passt."""
    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        count = len(context.user_data["media_files"][_STATE_KEYS[state]])
        extra = f" oder *{BTN_SKIP}*" if optional and count == 0 else ""
        await update.effective_message.reply_text(
            f"Bitte sende {label} oder tippe auf *{BTN_DONE}*{extra}.",
            parse_mode="Markdown",
            reply_markup=_keyboard(state, count, optional),
        )
        return state
    return handler


async def receive_flyer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Flyer-Bild empfangen (beliebig viele, temporär gespeichert)."""
    temp_dir = DONORS_DIR / "_temp" / str(update.effective_user.id)
    return await _receive_media(update, context, "flyer", temp_dir, AWAITING_FLYER, optional=False)


async def flyer_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """
    Text im Flyer-Schritt: Sind schon Flyer da, gilt der Text direkt als Spendername
    (spart das Tippen auf "Fertig"). Ohne Flyer → Hinweis.
    """
    if not context.user_data["media_files"]["flyer"]:
        await update.effective_message.reply_text(
            "📸 Bitte sende zuerst mindestens *einen Flyer* als Foto. "
            "Danach kannst du direkt den Spendernamen eingeben.",
            parse_mode="Markdown",
        )
        return AWAITING_FLYER
    _cancel_album_acks(update.effective_chat.id)
    return await confirm_name(update, context)


async def finish_flyers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Flyer abgeschlossen → Spendername abfragen."""
    _cancel_album_acks(update.effective_chat.id)
    count = len(context.user_data["media_files"]["flyer"])
    if count == 0:
        await update.effective_message.reply_text(
            "❌ Bitte sende zuerst mindestens *einen Flyer*.", parse_mode="Markdown"
        )
        return AWAITING_FLYER

    await update.effective_message.reply_text(
        f"✅ {count} Flyer erhalten!\n\n"
        "✏️ Bitte gib jetzt den *Spendernamen* ein:",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    return CONFIRM_NAME


async def confirm_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Spendernamen entgegennehmen und Spender-Ordner anlegen."""
    donor_name = user_input(update)

    # Name muss nach dem Bereinigen (nur Buchstaben, Zahlen, Leerzeichen, -) übrig bleiben,
    # sonst entstünde ein Ordner ohne Namen
    if not normalize_name(donor_name):
        await update.effective_message.reply_text(
            "❌ Der Name muss mindestens einen Buchstaben oder eine Zahl enthalten. "
            "Bitte gib den Spendernamen erneut ein:"
        )
        return CONFIRM_NAME

    # Ordner anlegen
    donor_path, normalized_name, counter = create_donor_folder(donor_name)
    context.user_data["donor_name"] = donor_name
    context.user_data["normalized_name"] = normalized_name
    context.user_data["counter"] = counter
    context.user_data["donor_path"] = str(donor_path)

    # Flyer aus dem Temp-Ordner in den Spender-Ordner verschieben
    moved = []
    for flyer in context.user_data["media_files"]["flyer"]:
        src = Path(flyer)
        dst = donor_path / src.name
        src.replace(dst)
        moved.append(str(dst))
    context.user_data["media_files"]["flyer"] = moved

    await update.effective_message.reply_text(
        f"✅ <b>Spender:</b> <code>{esc(donor_name)}</code>\n"
        f"📁 <b>Ordner:</b> <code>{esc(donor_path.name)}</code>\n\n"
        f"📸 <b>Schritt 2:</b> Sende jetzt die Bilder vom <b>Opfertier mit Flyer</b> "
        f"(eins oder mehrere).\n"
        f"<i>Oder tippe auf {BTN_SKIP}, um diesen Schritt zu überspringen.</i>",
        parse_mode="HTML",
        reply_markup=_keyboard(AWAITING_ANIMAL_PHOTO, 0, optional=True),
    )
    return AWAITING_ANIMAL_PHOTO


async def receive_animal_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Opfertier-Bild empfangen (beliebig viele)."""
    donor_path = Path(context.user_data["donor_path"])
    return await _receive_media(
        update, context, "animal", donor_path, AWAITING_ANIMAL_PHOTO, optional=True
    )


async def finish_animal_photos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Opfertier-Bilder abgeschlossen (oder übersprungen)."""
    _cancel_album_acks(update.effective_chat.id)
    count = len(context.user_data["media_files"]["animal"])
    status = f"✅ {count} Opfertier-Bild(er) erhalten!" if count else "⏩ Opfertier-Bilder übersprungen."

    await update.effective_message.reply_text(
        f"{status}\n\n"
        "🎥 *Schritt 3:* Sende das *Schlachtungsvideo* (Gebet & Schlachtung).\n"
        "Du kannst auch *mehrere Videos* schicken.",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    return AWAITING_SLAUGHTER_VIDEO


async def receive_slaughter_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Schlachtungsvideo empfangen (beliebig viele)."""
    donor_path = Path(context.user_data["donor_path"])
    return await _receive_media(
        update, context, "slaughter", donor_path, AWAITING_SLAUGHTER_VIDEO, optional=False
    )


async def finish_slaughter_videos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Schlachtungsvideos abgeschlossen → Verteilungsvideos abfragen."""
    _cancel_album_acks(update.effective_chat.id)
    count = len(context.user_data["media_files"]["slaughter"])
    if count == 0:
        await update.effective_message.reply_text(
            "❌ Bitte sende mindestens *ein Schlachtungsvideo*.", parse_mode="Markdown"
        )
        return AWAITING_SLAUGHTER_VIDEO

    await update.effective_message.reply_text(
        f"✅ {count} Schlachtungsvideo(s) erhalten!\n\n"
        "🎥 *Schritt 4:* Sende das *Verteilungsvideo* (Fleisch & Gebete) – "
        "eins oder mehrere.\n"
        f"_Oder tippe auf {BTN_SKIP}, um diesen Schritt zu überspringen._",
        parse_mode="Markdown",
        reply_markup=_keyboard(AWAITING_DISTRIBUTION_VIDEO, 0, optional=True),
    )
    return AWAITING_DISTRIBUTION_VIDEO


async def receive_distribution_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Verteilungsvideo empfangen (beliebig viele)."""
    donor_path = Path(context.user_data["donor_path"])
    return await _receive_media(
        update, context, "distribution", donor_path, AWAITING_DISTRIBUTION_VIDEO, optional=True
    )


async def finish_distribution_videos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handler: Verteilungsvideos abgeschlossen (oder übersprungen) → Zusammenfassung."""
    _cancel_album_acks(update.effective_chat.id)
    if not context.user_data["media_files"]["distribution"]:
        await update.effective_message.reply_text("⏩ Verteilungsvideos übersprungen.")
    return await _show_video_summary(update, context)


ASSEMBLY_BUTTONS = [["🎬 Video erstellen!"], ["❌ Abbrechen"]]

# State → Schlüssel in media_files (für die Text-Hinweise)
_STATE_KEYS = {
    AWAITING_FLYER: "flyer",
    AWAITING_ANIMAL_PHOTO: "animal",
    AWAITING_SLAUGHTER_VIDEO: "slaughter",
    AWAITING_DISTRIBUTION_VIDEO: "distribution",
}


async def _show_video_summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Zeigt die Zusammenfassung und fragt nach Bestätigung."""
    donor_name = context.user_data["donor_name"]
    media = context.user_data["media_files"]

    def status(key: str) -> str:
        count = len(media[key])
        return f"✅ {count}" if count else "❌ (übersprungen)"

    keyboard = inline_keyboard(ASSEMBLY_BUTTONS)

    await update.effective_message.reply_text(
        f"✅ Alle Medien erhalten!\n\n"
        f"📋 <b>Zusammenfassung:</b>\n"
        f"👤 Spender: <code>{esc(donor_name)}</code>\n"
        f"📸 Flyer: {status('flyer')}\n"
        f"📸 Opfertier: {status('animal')}\n"
        f"🎥 Schlachtung: {status('slaughter')}\n"
        f"🎥 Verteilung: {status('distribution')}\n\n"
        f"Soll ich das Video jetzt erstellen?",
        parse_mode="HTML",
        reply_markup=keyboard,
    )
    return CONFIRM_ASSEMBLY


# Es wird immer nur ein Video gleichzeitig gerendert (Server hat wenig CPU/RAM).
# Weitere Anfragen warten in einer Schlange.
_render_lock = asyncio.Lock()


async def _keep_chat_action(bot, chat_id: int, action: str, stop: asyncio.Event) -> None:
    """Zeigt oben im Chat "nimmt Video auf…", bis stop gesetzt wird."""
    while not stop.is_set():
        try:
            await bot.send_chat_action(chat_id=chat_id, action=action)
        except TelegramError:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=4.5)
        except asyncio.TimeoutError:
            pass


async def still_rendering(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Antwort auf Nachrichten/Klicks, während das eigene Video noch gerendert wird."""
    query = getattr(update, "callback_query", None)
    if query is not None:
        await query.answer("⏳ Dein Video wird gerade erstellt – bitte warten.")
        return
    if update.effective_message:
        await update.effective_message.reply_text(
            "⏳ Dein Video wird gerade erstellt – bitte warte, bis ich es dir schicke. "
            "Danach kannst du mit /start weitermachen."
        )


async def _check_storage(bot) -> None:
    """Räumt Reste auf und warnt den Admin, wenn der Speicher knapp wird."""
    try:
        await asyncio.to_thread(cleanup_storage)
        free_gb = await asyncio.to_thread(free_space_gb)
    except OSError as e:
        logger.error(f"Speicher-Prüfung fehlgeschlagen: {e}")
        return
    if free_gb < DISK_WARN_GB:
        logger.warning(f"Wenig Speicherplatz: nur noch {free_gb:.1f} GB frei")
        await common.notify_admin(
            bot,
            f"⚠️ QurbanFlow: Nur noch {free_gb:.1f} GB Speicherplatz frei! "
            f"Bitte alte Spender-Ordner archivieren oder RAW_MEDIA_RETENTION_DAYS setzen.",
        )


async def confirm_assembly(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """
    Handler: Assembly bestätigen und Pipeline starten.

    Läuft als block=False-Handler: Das Rendern passiert in einem eigenen Thread,
    der Bot bleibt währenddessen für alle anderen Nachrichten ansprechbar.
    """
    text = user_input(update)

    if text == "❌ Abbrechen":
        await update.effective_message.reply_text(
            "❌ Abgebrochen. Sende /start um von vorne zu beginnen.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ConversationHandler.END

    if text != "🎬 Video erstellen!":
        await update.effective_message.reply_text(
            "Bitte wähle eine Option.",
            reply_markup=inline_keyboard(ASSEMBLY_BUTTONS),
        )
        return CONFIRM_ASSEMBLY

    media = context.user_data["media_files"]
    donor_name = context.user_data["donor_name"]
    output_dir = Path(context.user_data["donor_path"])
    normalized_name = context.user_data["normalized_name"]
    counter = context.user_data["counter"]
    output_file = output_dir / f"{normalized_name}_{counter}.mp4"
    chat_id = update.effective_chat.id

    if _render_lock.locked():
        await update.effective_message.reply_text(
            "⏳ Gerade wird ein anderes Video erstellt. Deins ist danach dran – "
            "ich melde mich automatisch.",
            reply_markup=ReplyKeyboardRemove(),
        )

    async with _render_lock:
        await update.effective_message.reply_text(
            "⏳ *Video wird erstellt...*\n\n"
            "Das dauert meist weniger als eine Minute. Ich melde mich, wenn es fertig ist! 🎬",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )

        stop_action = asyncio.Event()
        action_task = asyncio.create_task(
            _keep_chat_action(context.bot, chat_id, ChatAction.RECORD_VIDEO, stop_action)
        )
        try:
            result_path, thumb_path, duration, width, height = await asyncio.to_thread(
                assemble_video,
                flyer_images=[Path(p) for p in media["flyer"]],
                animal_images=[Path(p) for p in media["animal"]],
                slaughter_videos=[Path(p) for p in media["slaughter"]],
                distribution_videos=[Path(p) for p in media["distribution"]],
                output_path=output_file,
            )
        except UserFacingError as e:
            logger.warning(f"Video-Assembly abgebrochen: {e}")
            await update.effective_message.reply_text(
                f"❌ Das Video konnte nicht erstellt werden:\n{e}\n\n"
                "Sende /start, um es noch einmal zu versuchen."
            )
            return ConversationHandler.END
        except Exception as e:
            code = new_error_code()
            logger.error(f"Video-Assembly fehlgeschlagen [{code}]: {e}", exc_info=True)
            await update.effective_message.reply_text(
                f"❌ Beim Erstellen des Videos ist ein technischer Fehler aufgetreten "
                f"(Fehler-Code {code}).\n\n"
                "Deine Dateien sind gespeichert. Sende /start, um es noch einmal zu versuchen. "
                "Wenn es wieder passiert, gib den Fehler-Code an den Admin weiter."
            )
            await common.notify_admin(
                context.bot,
                f"⚠️ Video-Fehler {code} für '{donor_name}' ({output_dir.name}): "
                f"{type(e).__name__}: {e}",
            )
            return ConversationHandler.END
        finally:
            stop_action.set()
            await action_task

    # ── Versand (außerhalb der Sperre: das nächste Video kann schon rendern) ──
    file_size_mb = result_path.stat().st_size / 1024 / 1024
    logger.info(f"Video erstellt: {result_path} ({file_size_mb:.1f} MB)")

    await update.effective_message.reply_text(
        f"✅ <b>Kurban-Video wurde erfolgreich erstellt!</b>\n\n"
        f"👤 Spender: <code>{esc(donor_name)}</code>\n"
        f"📦 Größe: {file_size_mb:.1f} MB\n\n"
        f"⏳ Video wird gesendet...",
        parse_mode="HTML",
    )

    video_kwargs = dict(
        video=str(result_path),
        thumbnail=str(thumb_path),
        filename=result_path.name,
        caption=f"🎬 Kurban-Video: {donor_name}",
        supports_streaming=True,
        duration=int(duration),
        width=width,
        height=height,
    )

    too_big = not TELEGRAM_LOCAL_MODE and file_size_mb > UPLOAD_LIMIT_MB
    if too_big:
        logger.warning(f"Video zu groß für Telegram ohne lokalen API-Server: {file_size_mb:.1f} MB")
        await update.effective_message.reply_text(
            f"⚠️ Das Video ist {file_size_mb:.0f} MB groß. Ohne eigenen Telegram-Server "
            f"können Bots nur Dateien bis {UPLOAD_LIMIT_MB} MB verschicken.\n"
            f"Das Video liegt im Ordner <code>{esc(output_dir.name)}</code> "
            f"als <code>{esc(result_path.name)}</code>.",
            parse_mode="HTML",
        )
    else:
        try:
            await context.bot.send_video(chat_id=chat_id, **video_kwargs)
            logger.info(f"Video an User {update.effective_user.id} gesendet")
            await update.effective_message.reply_text("✨ Fertig! Sende /start um ein neues Video zu erstellen.")
        except TelegramError as send_err:
            logger.error(f"Video-Versand an User fehlgeschlagen: {send_err}")
            # Fallback: Als Dokument versuchen
            try:
                with open(str(result_path), "rb") as video_file:
                    await context.bot.send_document(
                        chat_id=chat_id,
                        document=video_file,
                        filename=result_path.name,
                        caption=f"🎬 Kurban-Video: {donor_name} (als Datei)",
                    )
            except (TelegramError, OSError) as doc_err:
                logger.error(f"Video-Versand als Dokument fehlgeschlagen: {doc_err}")
                await update.effective_message.reply_text(
                    "⚠️ Das Video wurde erstellt, konnte aber nicht gesendet werden.\n"
                    f"Es liegt im Ordner <code>{esc(output_dir.name)}</code> "
                    f"als <code>{esc(result_path.name)}</code>.",
                    parse_mode="HTML",
                )

    # Video auch an den Weiterleitenden (NOTIFY_USER_ID) senden – nicht doppelt
    if NOTIFY_USER_ID and NOTIFY_USER_ID != update.effective_user.id:
        try:
            await context.bot.send_message(
                chat_id=NOTIFY_USER_ID,
                text=(
                    f"🔔 <b>Neues Kurban-Video fertig!</b>\n\n"
                    f"👤 Spender: <code>{esc(donor_name)}</code>\n"
                    f"📁 Ordner: <code>{esc(output_dir.name)}</code>\n"
                    f"📦 Größe: {file_size_mb:.1f} MB"
                ),
                parse_mode="HTML",
            )
            if not too_big:
                await context.bot.send_video(chat_id=NOTIFY_USER_ID, **video_kwargs)
                logger.info(f"Video an NOTIFY_USER {NOTIFY_USER_ID} gesendet")
        except TelegramError as notify_err:
            logger.error(f"Benachrichtigung/Versand an NOTIFY_USER fehlgeschlagen: {notify_err}")

    await _check_storage(context.bot)
    return ConversationHandler.END


def _collect_handlers(state: int, receive, finish, label: str, optional: bool, text_handler=None) -> list:
    """
    Handler-Liste für einen Sammelschritt:
    /fertig, /skip, "✅ Fertig", "⏩ Überspringen" → abschließen,
    sonstiger Text → Hinweis, Foto/Video/Datei → empfangen.
    """
    done_buttons = filters.Regex(f"^({re.escape(BTN_DONE)}|{re.escape(BTN_SKIP)})$")
    return [
        on_button(finish, _collect_data(state)),
        CommandHandler(["fertig", "skip"], finish),
        MessageHandler(filters.TEXT & done_buttons, finish),
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler or _text_hint(state, label, optional)),
        MessageHandler(filters.PHOTO | filters.VIDEO | filters.Document.ALL, receive),
    ]


def video_states() -> dict:
    """States des Video-Ablaufs für den ConversationHandler."""
    return {
        AWAITING_FLYER: _collect_handlers(
            AWAITING_FLYER, receive_flyer, finish_flyers,
            "ein *Foto* des Flyers", optional=False, text_handler=flyer_text,
        ),
        CONFIRM_NAME: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_name),
        ],
        AWAITING_ANIMAL_PHOTO: _collect_handlers(
            AWAITING_ANIMAL_PHOTO, receive_animal_photo, finish_animal_photos,
            "ein *Foto* vom Opfertier", optional=True,
        ),
        AWAITING_SLAUGHTER_VIDEO: _collect_handlers(
            AWAITING_SLAUGHTER_VIDEO, receive_slaughter_video, finish_slaughter_videos,
            "ein *Schlachtungsvideo*", optional=False,
        ),
        AWAITING_DISTRIBUTION_VIDEO: _collect_handlers(
            AWAITING_DISTRIBUTION_VIDEO, receive_distribution_video, finish_distribution_videos,
            "ein *Verteilungsvideo*", optional=True,
        ),
        CONFIRM_ASSEMBLY: [
            # block=False: Das Rendern läuft im Hintergrund, der Bot bleibt
            # für alle anderen Nachrichten und Nutzer ansprechbar.
            MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_assembly, block=False),
            on_button(confirm_assembly, pattern=button_pattern("🎬 Video erstellen!", "❌ Abbrechen"),
                      block=False),
        ],
        # Nachrichten, während das eigene Video noch gerendert wird
        ConversationHandler.WAITING: [
            MessageHandler(filters.ALL, still_rendering),
            CallbackQueryHandler(still_rendering),
        ],
    }
