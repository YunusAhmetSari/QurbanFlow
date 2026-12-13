"""Tests für die Bot-Handler: Video-Ablauf, PDF-Ablauf, Fehlermeldungen, Zugriff."""

import asyncio
from html.parser import HTMLParser
from pathlib import Path

import pytest

import bot.common as common
import bot.handlers as h
import bot.pdf_flow as pf
import bot.video_flow as vf
import core.pdf_generator as pg
from core.errors import UserFacingError
from conftest import FakeMedia

NAME = "Ali_<Kaya> *`x`*"  # Sonderzeichen, die Markdown/HTML kaputt machen könnten


def run(coro):
    return asyncio.run(coro)


class _TagCheck(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.ok = [], True

    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            self.ok = False


def assert_messages_safe(chat):
    """HTML-Nachrichten müssen gültig sein, Namen dürfen nie in Markdown-Nachrichten stehen."""
    for text, mode in chat.replies:
        if mode == "HTML":
            p = _TagCheck()
            p.feed(text)
            p.close()
            assert p.ok and not p.stack, f"ungültiges HTML: {text!r}"
        if mode == "Markdown":
            assert "Ali_" not in text and "ALI_" not in text, f"Name in Markdown: {text!r}"


# ── Zugriff ──────────────────────────────────────────────────────────────────

def test_empty_allow_list_blocks_everyone(monkeypatch):
    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [])
    assert not common.is_authorized(42)
    monkeypatch.setattr(common, "ALLOW_ALL_USERS", True)
    assert common.is_authorized(42)


def test_allow_list_wins(monkeypatch):
    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [1])
    monkeypatch.setattr(common, "ALLOW_ALL_USERS", True)
    assert common.is_authorized(1) and not common.is_authorized(42)


# ── Video-Ablauf: mehrere Dateien pro Schritt ────────────────────────────────

def start_video_flow(chat):
    return run(chat.send(h.choose_automation, "🎬 Kurban-Video erstellen"))


def test_video_flow_collects_multiple_files(chat, isolated_paths):
    assert start_video_flow(chat) == common.AWAITING_FLYER

    assert run(chat.send(vf.finish_flyers, common.BTN_DONE)) == common.AWAITING_FLYER, "ohne Flyer nicht weiter"
    run(chat.send(vf.receive_flyer, photo=True))
    run(chat.send(vf.receive_flyer, photo=True))
    assert run(chat.send(vf.receive_flyer, video=FakeMedia())) == common.AWAITING_FLYER
    assert "erwarte ich ein *Foto*" in chat.last
    assert run(chat.send(vf.finish_flyers, common.BTN_DONE)) == common.CONFIRM_NAME

    assert run(chat.send(vf.confirm_name, "***")) == common.CONFIRM_NAME, "Name ohne Buchstaben abgelehnt"
    assert run(chat.send(vf.confirm_name, NAME)) == common.AWAITING_ANIMAL_PHOTO

    run(chat.send(vf.receive_animal_photo, document=FakeMedia(file_name="tier.png", mime_type="image/png")))
    run(chat.send(vf.receive_animal_photo, document=FakeMedia(file_name="x.mov", mime_type="video/quicktime")))
    assert run(chat.send(vf.finish_animal_photos, common.BTN_DONE)) == common.AWAITING_SLAUGHTER_VIDEO

    for _ in range(3):
        run(chat.send(vf.receive_slaughter_video, video=FakeMedia()))
    assert run(chat.send(vf.finish_slaughter_videos, common.BTN_DONE)) == common.AWAITING_DISTRIBUTION_VIDEO
    assert run(chat.send(vf.finish_distribution_videos, common.BTN_SKIP)) == common.CONFIRM_ASSEMBLY

    media = chat.context.user_data["media_files"]
    folder = Path(chat.context.user_data["donor_path"])
    assert folder.parent == isolated_paths.donors
    assert [Path(p).name for p in media["flyer"]] == ["flyer_1.jpg", "flyer_2.jpg"]
    assert [Path(p).name for p in media["animal"]] == ["animal_1.png"]
    assert [Path(p).name for p in media["slaughter"]] == ["slaughter_1.mp4", "slaughter_2.mp4", "slaughter_3.mp4"]
    assert media["distribution"] == []
    assert all(Path(p).parent == folder and Path(p).exists() for k in media for p in media[k])
    assert_messages_safe(chat)


def test_max_files_per_step(chat, monkeypatch):
    monkeypatch.setattr(vf, "MAX_FILES_PER_STEP", 2)
    start_video_flow(chat)
    for _ in range(3):
        run(chat.send(vf.receive_flyer, photo=True))
    assert len(chat.context.user_data["media_files"]["flyer"]) == 2
    assert "Maximal 2" in chat.last


def test_file_over_download_limit_is_rejected(chat):
    start_video_flow(chat)
    chat.context.user_data["donor_path"] = str(Path(chat.context.user_data.get("donor_path", ".")))
    state = run(chat.send(vf.receive_flyer, document=FakeMedia(file_size=30 * 1024 * 1024, file_name="f.jpg")))
    assert state == common.AWAITING_FLYER
    assert "30 MB" in chat.last
    assert chat.context.user_data["media_files"]["flyer"] == []


def test_text_in_collect_step_gives_hint(chat):
    start_video_flow(chat)
    hint = vf._text_hint(common.AWAITING_FLYER, "ein *Foto*", optional=False)
    assert run(chat.send(hint, "hallo")) == common.AWAITING_FLYER
    assert common.BTN_DONE in chat.last


# ── Video: Rendern und Fehlermeldungen ───────────────────────────────────────

@pytest.fixture
def ready_chat(chat, isolated_paths):
    folder = isolated_paths.donors / "Test 1"
    folder.mkdir()
    chat.context.user_data.update(
        media_files={"flyer": ["f.jpg"], "animal": [], "slaughter": ["s.mp4"], "distribution": []},
        donor_name=NAME, donor_path=str(folder), normalized_name="Test", counter=1,
    )
    chat.folder = folder
    return chat


def fake_result(folder, size):
    video = folder / "Test_1.mp4"
    video.write_bytes(b"0" * size)
    thumb = folder / "Test_1.jpg"
    thumb.write_bytes(b"0")
    return lambda **kwargs: (video, thumb, 10.0, 1280, 720)


def test_user_facing_error_is_shown_plainly(ready_chat, monkeypatch):
    def fail(**kwargs):
        raise UserFacingError("Schlachtungsvideo 1 konnte nicht gelesen werden.")
    monkeypatch.setattr(vf, "assemble_video", fail)

    state = run(ready_chat.send(vf.confirm_assembly, "🎬 Video erstellen!"))
    assert state == vf.ConversationHandler.END
    assert "Schlachtungsvideo 1 konnte nicht gelesen werden" in ready_chat.last


def test_technical_error_shows_code_and_informs_admin(ready_chat, monkeypatch):
    admin = []

    async def fake_admin(bot, text):
        admin.append(text)

    def fail(**kwargs):
        raise RuntimeError("ffmpeg kaputt in C:\\geheimer\\pfad")

    monkeypatch.setattr(common, "notify_admin", fake_admin)
    monkeypatch.setattr(vf, "assemble_video", fail)

    run(ready_chat.send(vf.confirm_assembly, "🎬 Video erstellen!"))
    assert "Fehler-Code" in ready_chat.last
    assert "geheimer" not in ready_chat.last, "keine Pfade an Nutzer"
    assert admin and "ffmpeg kaputt" in admin[0]


def test_too_big_video_is_not_uploaded(ready_chat, monkeypatch):
    monkeypatch.setattr(vf, "assemble_video", fake_result(ready_chat.folder, 51 * 1024 * 1024))
    run(ready_chat.send(vf.confirm_assembly, "🎬 Video erstellen!"))
    assert ready_chat.sent_videos == []
    assert any("bis 50 MB" in t for t, _ in ready_chat.replies)
    assert_messages_safe(ready_chat)


def test_video_is_sent_once_even_if_notify_user_is_requester(ready_chat, monkeypatch):
    monkeypatch.setattr(vf, "assemble_video", fake_result(ready_chat.folder, 1000))
    monkeypatch.setattr(vf, "NOTIFY_USER_ID", ready_chat.user_id)
    run(ready_chat.send(vf.confirm_assembly, "🎬 Video erstellen!"))
    assert len(ready_chat.sent_videos) == 1
    assert ready_chat.sent_videos[0]["caption"].endswith(NAME)
    assert_messages_safe(ready_chat)


# ── PDF-Ablauf ───────────────────────────────────────────────────────────────

def test_pdf_flow_with_auto_numbering(chat):
    pg.KURBAN_COUNTER_FILE.write_text('{"counter": 10}', encoding="utf-8")

    assert run(chat.send(h.choose_automation, "📄 Kurban-Liste (PDF)")) == common.PDF_START_NUMBER
    assert "auto" in chat.last and "11" in chat.last
    assert run(chat.send(pf.pdf_start_number, "quatsch")) == common.PDF_START_NUMBER
    assert run(chat.send(pf.pdf_start_number, "auto (11)")) == common.PDF_ENTER_NAME

    run(chat.send(pf.pdf_enter_name, NAME))
    run(chat.send(pf.pdf_choose_type, "ADAK"))
    run(chat.send(pf.pdf_more_names, "➕ Weiteren Namen hinzufügen"))
    run(chat.send(pf.pdf_enter_name, "Zeynep"))
    run(chat.send(pf.pdf_choose_type, "NAFİLE"))
    assert run(chat.send(pf.pdf_more_names, "✅ Fertig – PDF erstellen")) == common.PDF_CONFIRM
    assert "Nummern: 11–12" in chat.last

    # Bearbeiten-Buttons tragen die echten Nummern
    run(chat.send(pf.pdf_confirm, "✏️ Eintrag bearbeiten"))
    assert run(chat.send(pf.pdf_edit_choice, "12. ZEYNEP – NAFİLE")) == common.PDF_EDIT_NAME
    run(chat.send(pf.pdf_edit_name, "Zeynep_2"))
    run(chat.send(pf.pdf_edit_type, "ADAK"))
    assert "12. <b>ZEYNEP_2</b>" in chat.last

    assert run(chat.send(pf.pdf_confirm, "✅ PDF erstellen")) == vf.ConversationHandler.END
    assert pg.get_next_number() == 13
    doc = chat.sent_documents[0]
    assert "11–12" in doc["caption"] and doc["filename"].startswith("Kurban_Liste_011-012_")
    assert any("&lt;KAYA&gt;" in t for t, _ in chat.replies), "Namen werden HTML-escaped"
    assert_messages_safe(chat)


def test_manual_start_number_below_counter_warns(chat):
    pg.save_last_number(20)
    run(chat.send(h.choose_automation, "📄 Kurban-Liste (PDF)"))
    assert run(chat.send(pf.pdf_start_number, "5")) == common.PDF_ENTER_NAME
    assert "Achtung" in chat.last and chat.context.user_data["pdf_start_number"] == 5


def test_pdf_error_shows_code(chat, monkeypatch):
    def fail(**kwargs):
        raise OSError("Platte voll")
    monkeypatch.setattr(pf, "generate_kurban_pdf", fail)
    chat.context.user_data.update(pdf_entries=[("A", "ADAK")], pdf_start_number=1)
    run(chat.send(pf.pdf_confirm, "✅ PDF erstellen"))
    assert "Fehler-Code" in chat.last and "Platte" not in chat.last
    assert pg.get_last_number() == 0, "Zähler zählt bei Fehler nicht hoch"


# ── Alben: eine Sammelbestätigung ────────────────────────────────────────────

def test_album_gets_one_summary_message(chat, monkeypatch):
    monkeypatch.setattr(vf, "ALBUM_ACK_DELAY", 0.05)

    async def scenario():
        await chat.send(vf.start_video_flow)
        before = len(chat.replies)
        for _ in range(3):
            await chat.send(vf.receive_flyer, photo=True, album="g1")
        await chat.send(vf.receive_flyer, video=FakeMedia(), album="g1")  # falscher Typ im Album
        assert len(chat.replies) == before, "während des Albums keine Einzel-Antworten"
        await asyncio.sleep(0.2)
        return chat.replies[before:]

    new = run(scenario())
    assert len(new) == 1
    assert "3 Flyer aus dem Album erhalten (insgesamt 3)" in new[0][0]
    assert "1 Datei(en) übersprungen" in new[0][0]
    assert len(chat.context.user_data["media_files"]["flyer"]) == 3


def test_album_over_limit_is_reported_once(chat, monkeypatch):
    monkeypatch.setattr(vf, "ALBUM_ACK_DELAY", 0.05)
    monkeypatch.setattr(vf, "MAX_FILES_PER_STEP", 2)

    async def scenario():
        await chat.send(vf.start_video_flow)
        before = len(chat.replies)
        for _ in range(4):
            await chat.send(vf.receive_flyer, photo=True, album="g2")
        await asyncio.sleep(0.2)
        return chat.replies[before:]

    new = run(scenario())
    assert len(new) == 1
    assert "2 Flyer aus dem Album" in new[0][0] and "2 Datei(en) nicht übernommen" in new[0][0]


def test_done_cancels_pending_album_summary(chat, monkeypatch):
    monkeypatch.setattr(vf, "ALBUM_ACK_DELAY", 0.1)

    async def scenario():
        await chat.send(vf.start_video_flow)
        for _ in range(2):
            await chat.send(vf.receive_flyer, photo=True, album="g3")
        state = await chat.send(vf.finish_flyers, common.BTN_DONE)
        await asyncio.sleep(0.3)
        return state

    assert run(scenario()) == common.CONFIRM_NAME
    assert not any("aus dem Album" in t for t, _ in chat.replies), "keine verspätete Album-Nachricht"
    assert "2 Flyer erhalten" in chat.last


# ── Spendername direkt nach den Flyern ───────────────────────────────────────

def test_name_can_be_typed_right_after_flyers(chat):
    run(chat.send(vf.start_video_flow))
    assert run(chat.send(vf.flyer_text, "Max Mustermann")) == common.AWAITING_FLYER, "ohne Flyer kein Name"
    assert "zuerst mindestens" in chat.last

    run(chat.send(vf.receive_flyer, photo=True))
    assert run(chat.send(vf.flyer_text, "Max Mustermann")) == common.AWAITING_ANIMAL_PHOTO
    assert chat.context.user_data["donor_name"] == "Max Mustermann"
    assert Path(chat.context.user_data["media_files"]["flyer"][0]).parent.name == "Max Mustermann 1"


# ── Timeout ──────────────────────────────────────────────────────────────────

def test_timeout_cleans_up_and_informs_user(chat, isolated_paths):
    temp = isolated_paths.donors / "_temp" / str(chat.user_id)
    temp.mkdir(parents=True)
    (temp / "flyer_1.jpg").write_bytes(b"x")
    chat.context.user_data["media_files"] = {"flyer": [str(temp / "flyer_1.jpg")]}
    sent = []

    async def send_message(**kwargs):
        sent.append(kwargs)

    chat.context.bot.send_message = send_message
    run(chat.send(h.conversation_timeout))
    assert not temp.exists(), "Temp-Flyer werden gelöscht"
    assert chat.context.user_data == {}
    assert sent and "ohne Nachricht beendet" in sent[0]["text"]
