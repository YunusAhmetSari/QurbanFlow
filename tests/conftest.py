"""
Gemeinsame Test-Hilfen.

WICHTIG: Die autouse-Fixture `isolated_paths` biegt ALLE Datenpfade (PDFs, Zähler,
Statistik, Verlauf, Spender) auf einen temporären Ordner um. Kein Test kann damit
die echten Daten in PDFs/ oder Spender/ verändern.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bot.common as common  # noqa: E402
import bot.pdf_flow as pdf_flow  # noqa: E402
import bot.video_flow as video_flow  # noqa: E402
import core.donor_manager as donor_manager  # noqa: E402
import core.pdf_generator as pdf_generator  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    """Alle Datenpfade zeigen in einen Temp-Ordner; Benachrichtigungen sind aus."""
    pdfs = tmp_path / "PDFs"
    donors = tmp_path / "Spender"
    pdfs.mkdir()
    donors.mkdir()

    monkeypatch.setattr(pdf_generator, "PDFS_DIR", pdfs)
    monkeypatch.setattr(pdf_generator, "KURBAN_COUNTER_FILE", pdfs / "kurban_counter.json")
    monkeypatch.setattr(pdf_generator, "KURBAN_HISTORY_FILE", pdfs / "kurban_history.json")
    monkeypatch.setattr(pdf_generator, "KURBAN_STATS_FILE", pdfs / "kurban_stats.json")
    monkeypatch.setattr(donor_manager, "DONORS_DIR", donors)
    monkeypatch.setattr(video_flow, "DONORS_DIR", donors)

    # Echte .env-Werte dürfen die Tests nicht beeinflussen
    monkeypatch.setattr(video_flow, "NOTIFY_USER_ID", None)
    monkeypatch.setattr(pdf_flow, "NOTIFY_USER_ID", None)
    monkeypatch.setattr(common, "ADMIN_USER_ID", None)
    monkeypatch.setattr(common, "ALLOWED_USER_IDS", [42])
    monkeypatch.setattr(common, "ALLOW_ALL_USERS", False)
    monkeypatch.setattr(video_flow, "TELEGRAM_LOCAL_MODE", False)

    # Speicher-Prüfung nach dem Rendern würde sonst den echten Spender-Ordner aufräumen
    async def no_storage_check(bot):
        return None
    monkeypatch.setattr(video_flow, "_check_storage", no_storage_check)

    return SimpleNamespace(root=tmp_path, pdfs=pdfs, donors=donors)


class Chat:
    """Sammelt die Antworten des Bots für einen simulierten Nutzer."""

    def __init__(self, user_id: int = 42):
        self.user_id = user_id
        self.replies = []  # (text, parse_mode)
        self.context = SimpleNamespace(user_data={}, bot=MagicMock())
        self.sent_videos = []
        self.sent_documents = []
        self.admin_messages = []

        async def send_video(**kwargs):
            self.sent_videos.append(kwargs)

        async def send_document(**kwargs):
            self.sent_documents.append(kwargs)

        async def noop(**kwargs):
            return None

        self.context.bot.send_video = send_video
        self.context.bot.send_document = send_document
        self.context.bot.send_message = noop
        self.context.bot.send_chat_action = noop

    def message(self, text=None, photo=False, video=None, document=None, album=None):
        """Baut eine Fake-Nachricht. album: media_group_id (Teil eines Albums) oder None."""
        msg = MagicMock()
        msg.text = text
        msg.media_group_id = album
        msg.photo = [FakeMedia()] if photo else []
        msg.video = video
        msg.document = document

        async def reply_text(text, **kwargs):
            self.replies.append((text, kwargs.get("parse_mode")))

        msg.reply_text = reply_text
        return msg

    def update(self, msg):
        return SimpleNamespace(
            message=msg,
            effective_message=msg,
            effective_user=SimpleNamespace(id=self.user_id, first_name="Test_*User"),
            effective_chat=SimpleNamespace(id=self.user_id),
        )

    async def send(self, handler, text=None, **kwargs):
        """Ruft einen Handler mit einer Fake-Nachricht auf und gibt den neuen State zurück."""
        return await handler(self.update(self.message(text, **kwargs)), self.context)

    @property
    def last(self) -> str:
        return self.replies[-1][0]


class FakeFile:
    async def download_to_drive(self, path):
        Path(path).write_bytes(b"x")


class FakeMedia:
    """Telegram-Medium (Foto/Video/Dokument) mit get_file()."""

    def __init__(self, file_size=1000, file_name=None, mime_type=None):
        self.file_size = file_size
        self.file_name = file_name
        self.mime_type = mime_type

    async def get_file(self):
        return FakeFile()


@pytest.fixture
def chat():
    return Chat()
