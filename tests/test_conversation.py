"""
Integrationstest mit der echten python-telegram-bot-Application (ohne Netzwerk):
- Während ein Video rendert, bleibt der Bot für andere Nutzer ansprechbar
- Eigene Nachrichten während des Renderns → Warte-Hinweis
- Unbehandelte Fehler → Antwort mit Fehler-Code
- Nicht berechtigte Nutzer werden abgelehnt
"""

import asyncio
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from telegram import Bot, Update, User
from telegram.ext import Application, CommandHandler, ExtBot

import bot.common as common
import bot.handlers as h
import bot.video_flow as vf
import bot.telegram_bot as tb


def make_update(app, user_id, text, update_id):
    data = {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": int(time.time()),
            "text": text,
            "chat": {"id": user_id, "type": "private"},
            "from": {"id": user_id, "is_bot": False, "first_name": f"U{user_id}"},
        },
    }
    if text.startswith("/"):
        data["message"]["entities"] = [
            {"type": "bot_command", "offset": 0, "length": len(text.split()[0])}
        ]
    return Update.de_json(data, app.bot)


# Im Test läuft die Application nicht per run_polling → PTB warnt; hier gewollt
@pytest.mark.filterwarnings("ignore:Tasks created via")
@pytest.mark.filterwarnings("ignore:Ignoring `conversation_timeout`")
def test_bot_stays_responsive_while_rendering(isolated_paths, monkeypatch):
    sent = []  # (chat_id, text, zeitpunkt)

    async def fake_send_message(self, chat_id, text, *args, **kwargs):
        sent.append((chat_id, text, time.monotonic()))

    async def fake_ok(self, *args, **kwargs):
        return True

    def slow_assemble(**kwargs):
        time.sleep(2)  # simuliert langes Rendern im Thread
        out = Path(kwargs["output_path"])
        out.write_bytes(b"0" * 100)
        thumb = out.with_suffix(".jpg")
        thumb.write_bytes(b"0")
        return out, thumb, 5.0, 1280, 720

    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1, 2])
    monkeypatch.setattr(vf, "assemble_video", slow_assemble)

    async def scenario():
        with patch.object(Bot, "send_message", fake_send_message), \
             patch.object(Bot, "send_chat_action", fake_ok), \
             patch.object(Bot, "send_video", fake_ok):
            app = Application.builder().token("123:TEST").updater(None).build()
            conv = h.get_conversation_handler()
            app.add_handler(conv)

            async def boom(update, context):
                raise RuntimeError("absichtlicher Testfehler")

            app.add_handler(CommandHandler("boom", boom))
            app.add_error_handler(tb.error_handler)
            app.bot._bot_user = User(id=999, is_bot=True, first_name="B", username="TestBot")
            # Ohne Netzwerk: initialize() würde get_me() bei Telegram aufrufen
            app._initialized = True
            app.bot._initialized = True

            counter = iter(range(1, 1000))

            async def say(user_id, text):
                await app.process_update(make_update(app, user_id, text, next(counter)))

            def texts(chat_id):
                return [t for c, t, _ in sent if c == chat_id]

            # Nutzer 1 bis zur Bestätigung vorbereiten
            await say(1, "/start")
            await say(1, "🎬 Kurban-Video erstellen")
            folder = isolated_paths.donors / "Test 1"
            folder.mkdir()
            app.user_data[1].update(
                media_files={"flyer": ["f.jpg"], "animal": [], "slaughter": ["s.mp4"], "distribution": []},
                donor_name="Test", donor_path=str(folder), normalized_name="Test", counter=1,
            )
            conv._conversations[(1, 1)] = common.CONFIRM_ASSEMBLY

            t0 = time.monotonic()
            await say(1, "🎬 Video erstellen!")  # Rendern startet im Hintergrund
            await asyncio.sleep(0.2)
            await say(1, "hallo?")
            await say(2, "/start")

            menu_user2 = [t for c, txt, t in sent if c == 2 and "Was möchtest du tun" in txt]
            assert menu_user2 and menu_user2[0] - t0 < 1.5, "Nutzer 2 muss sofort antworten bekommen"
            assert any("wird gerade erstellt" in t for t in texts(1)), "Warte-Hinweis für Nutzer 1"

            for _ in range(100):
                if any("erfolgreich erstellt" in t for t in texts(1)):
                    break
                await asyncio.sleep(0.05)
            assert any("erfolgreich erstellt" in t for t in texts(1))

            await asyncio.sleep(0.1)
            await say(1, "/start")
            assert conv._conversations.get((1, 1)) == common.CHOOSE_AUTOMATION

            await say(1, "/boom")
            await asyncio.sleep(0.1)
            assert any("Fehler-Code" in t for t in texts(1)), "Fehler-Handler antwortet"

            await say(3, "/start")
            assert any("nicht berechtigt" in t for t in texts(3))

    asyncio.run(scenario())


async def _fake_initialize(self):
    """Ersetzt Bot.initialize ohne Netzwerk (sonst würde get_me() Telegram fragen)."""
    self._bot_user = User(id=999, is_bot=True, first_name="B", username="TestBot")
    self._initialized = True


async def _fake_shutdown(self):
    self._initialized = False


async def _fake_ok(self, *args, **kwargs):
    return True


@pytest.mark.filterwarnings("ignore:Ignoring `conversation_timeout`")
def test_conversation_survives_restart(isolated_paths, monkeypatch):
    """Mit PicklePersistence ist ein angefangener Vorgang nach einem Neustart noch da."""
    from telegram.ext import PicklePersistence

    state_file = isolated_paths.root / "bot_state.pickle"
    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1])

    async def fake_send_message(self, *args, **kwargs):
        return None

    async def build_app():
        app = (
            Application.builder().token("123:TEST").updater(None)
            .persistence(PicklePersistence(filepath=state_file)).build()
        )
        conv = h.get_conversation_handler(persistent=True)
        app.add_handler(conv)
        await app.initialize()
        return app, conv

    async def scenario():
        with patch.object(ExtBot, "initialize", _fake_initialize), \
             patch.object(ExtBot, "shutdown", _fake_shutdown), \
             patch.object(Bot, "send_message", fake_send_message), \
             patch.object(Bot, "send_chat_action", _fake_ok):
            app, conv = await build_app()
            await app.process_update(make_update(app, 1, "/start", 1))
            await app.process_update(make_update(app, 1, "🎬 Kurban-Video erstellen", 2))
            app.user_data[1]["media_files"]["flyer"].append("flyer_1.jpg")
            await app.update_persistence()
            await app.shutdown()

            app2, conv2 = await build_app()  # "Neustart"
            assert conv2._conversations.get((1, 1)) == vf.AWAITING_FLYER
            assert app2.user_data[1]["media_files"]["flyer"] == ["flyer_1.jpg"]
            await app2.shutdown()

    asyncio.run(scenario())


@pytest.mark.filterwarnings("ignore:Tasks created via")
def test_conversation_times_out(isolated_paths, monkeypatch):
    """Nach conversation_timeout ohne Nachricht endet der Vorgang mit Hinweis."""
    sent = []

    async def fake_send_message(self, chat_id, text, *args, **kwargs):
        sent.append((chat_id, text))

    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1])
    monkeypatch.setattr(h, "CONVERSATION_TIMEOUT_MIN", 0.01)  # 0,6 Sekunden

    async def scenario():
        with patch.object(ExtBot, "initialize", _fake_initialize), \
             patch.object(ExtBot, "shutdown", _fake_shutdown), \
             patch.object(Bot, "send_message", fake_send_message):
            app = Application.builder().token("123:TEST").updater(None).build()
            conv = h.get_conversation_handler()
            app.add_handler(conv)
            await app.initialize()
            await app.start()  # startet die JobQueue
            await app.process_update(make_update(app, 1, "/start", 1))
            await app.process_update(make_update(app, 1, "🎬 Kurban-Video erstellen", 2))
            assert conv._conversations.get((1, 1)) == vf.AWAITING_FLYER
            await asyncio.sleep(1.5)
            assert (1, 1) not in conv._conversations
            assert any("ohne Nachricht beendet" in t for _, t in sent)
            await app.stop()
            await app.shutdown()

    asyncio.run(scenario())


# ── Inline-Buttons ───────────────────────────────────────────────────────────

def make_click(app, user_id, data, update_id, label="Button"):
    """Simuliert den Klick auf einen Inline-Button unter einer Bot-Nachricht."""
    return Update.de_json({
        "update_id": update_id,
        "callback_query": {
            "id": str(update_id),
            "chat_instance": "x",
            "data": data,
            "from": {"id": user_id, "is_bot": False, "first_name": f"U{user_id}"},
            "message": {
                "message_id": 500 + update_id,
                "date": int(time.time()),
                "text": "Frage vom Bot",
                "chat": {"id": user_id, "type": "private"},
                "from": {"id": 999, "is_bot": True, "first_name": "B"},
                "reply_markup": {"inline_keyboard": [[{"text": label, "callback_data": data}]]},
            },
        },
    }, app.bot)


@pytest.mark.filterwarnings("ignore:Ignoring `conversation_timeout`")
def test_pdf_flow_with_inline_buttons(isolated_paths, monkeypatch):
    sent, answers, edits = [], [], []

    async def fake_send_message(self, chat_id, text, *args, **kwargs):
        sent.append((text, kwargs.get("reply_markup")))

    async def fake_answer(self, callback_query_id, text=None, *args, **kwargs):
        answers.append(text)
        return True

    async def fake_edit_text(self, text, *args, **kwargs):
        edits.append(text)
        return True

    async def fake_edit_markup(self, *args, **kwargs):
        edits.append(None)
        return True

    documents = []

    async def fake_send_document(self, *args, **kwargs):
        documents.append(kwargs.get("caption") or "")
        return True

    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1])

    async def scenario():
        with patch.object(Bot, "send_message", fake_send_message), \
             patch.object(Bot, "answer_callback_query", fake_answer), \
             patch.object(Bot, "edit_message_text", fake_edit_text), \
             patch.object(Bot, "edit_message_reply_markup", fake_edit_markup), \
             patch.object(Bot, "send_document", fake_send_document), \
             patch.object(Bot, "send_chat_action", _fake_ok), \
             patch.object(ExtBot, "initialize", _fake_initialize), \
             patch.object(ExtBot, "shutdown", _fake_shutdown):
            app = Application.builder().token("123:TEST").updater(None).build()
            conv = h.get_conversation_handler()
            app.add_handler(conv)
            app.add_handler(tb.CallbackQueryHandler(common.stale_button))
            await app.initialize()
            n = iter(range(1, 1000))

            async def say(text):
                await app.process_update(make_update(app, 1, text, next(n)))

            async def click(data, label="Button"):
                await app.process_update(make_click(app, 1, data, next(n), label))

            def state():
                return conv._conversations.get((1, 1))

            await say("/start")
            menu = sent[-1][1]
            assert menu.inline_keyboard[0][0].callback_data == "🎬 Kurban-Video erstellen"

            await click("📄 Kurban-Liste (PDF)", "📄 Kurban-Liste (PDF)")
            assert state() == common.PDF_START_NUMBER
            assert "➡️ <b>📄 Kurban-Liste (PDF)</b>" in edits[-1], "Auswahl wird unter der Frage vermerkt"

            # Button aus einem anderen Schritt → "nicht mehr aktiv", State bleibt
            await click("VACİP")
            assert state() == common.PDF_START_NUMBER
            assert answers[-1] == "Dieser Button ist nicht mehr aktiv."

            await click("auto")
            assert state() == common.PDF_ENTER_NAME
            await say("Max Mustermann")
            await click("ADAK", "ADAK")
            assert state() == common.PDF_MORE_NAMES
            await click("➕ Weiteren Namen hinzufügen")
            await say("Erika Musterfrau mit einem sehr langen Namen, der länger als 64 Bytes ist")
            await click("VACİP")
            await click("✅ Fertig – PDF erstellen")
            assert state() == common.PDF_CONFIRM

            # Löschen über Button mit kurzer Kennung (lange Namen passen nicht in callback_data)
            await click("🗑️ Eintrag löschen")
            delete_menu = sent[-1][1]
            assert [b[0].callback_data for b in delete_menu.inline_keyboard] == ["del:0", "del:1", "↩️ Zurück"]
            await click("del:1")
            assert state() == common.PDF_CONFIRM
            assert app.user_data[1]["pdf_entries"] == [("Max Mustermann", "ADAK")]

            # Bearbeiten: Namen per Button beibehalten, Typ ändern
            await click("✏️ Eintrag bearbeiten")
            await click("edit:0")
            assert state() == common.PDF_EDIT_NAME
            await click("keep")
            await click("ŞÜKÜR")
            assert app.user_data[1]["pdf_entries"] == [("Max Mustermann", "ŞÜKÜR")]

            await click("✅ PDF erstellen")
            assert state() is None, "Vorgang beendet nach dem PDF"
            assert len(documents) == 1 and "Kurban-Liste erstellt" in documents[0]
            await app.shutdown()

    asyncio.run(scenario())


@pytest.mark.filterwarnings("ignore:Ignoring `conversation_timeout`")
def test_old_done_button_does_not_finish_next_step(isolated_paths, monkeypatch):
    """Ein alter "Fertig"-Button vom Flyer-Schritt beendet nicht den Opfertier-Schritt."""
    answers = []

    async def fake_send_message(self, *args, **kwargs):
        return None

    async def fake_answer(self, callback_query_id, text=None, *args, **kwargs):
        answers.append(text)
        return True

    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1])

    async def scenario():
        with patch.object(Bot, "send_message", fake_send_message), \
             patch.object(Bot, "answer_callback_query", fake_answer), \
             patch.object(Bot, "edit_message_text", _fake_ok), \
             patch.object(Bot, "edit_message_reply_markup", _fake_ok), \
             patch.object(ExtBot, "initialize", _fake_initialize), \
             patch.object(ExtBot, "shutdown", _fake_shutdown):
            app = Application.builder().token("123:TEST").updater(None).build()
            conv = h.get_conversation_handler()
            app.add_handler(conv)
            app.add_handler(tb.CallbackQueryHandler(common.stale_button))
            await app.initialize()
            await app.process_update(make_update(app, 1, "/start", 1))
            await app.process_update(make_click(app, 1, "🎬 Kurban-Video erstellen", 2))
            assert conv._conversations[(1, 1)] == common.AWAITING_FLYER
            conv._conversations[(1, 1)] = common.AWAITING_ANIMAL_PHOTO
            app.user_data[1]["media_files"]["animal"] = []

            await app.process_update(make_click(app, 1, f"collect:{common.AWAITING_FLYER}", 3))
            assert conv._conversations[(1, 1)] == common.AWAITING_ANIMAL_PHOTO
            assert answers[-1] == "Dieser Button ist nicht mehr aktiv."

            await app.process_update(make_click(app, 1, f"collect:{common.AWAITING_ANIMAL_PHOTO}", 4))
            assert conv._conversations[(1, 1)] == common.AWAITING_SLAUGHTER_VIDEO
            await app.shutdown()

    asyncio.run(scenario())
