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
