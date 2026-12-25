"""Shared fixtures. No real Telegram, activation API, or OCR engine is ever contacted."""

from __future__ import annotations

import io
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image, ImageDraw
from telegram import Update

from app.config import Settings
from app.context import BOT_DATA_KEY, AppContext
from app.db import Database
from app.providers.mock import MockProvider
from app.rate_limit import RateLimiter
from app.service import RequestService

ADMIN_ID = 1000
USER_ID = 2000

VALID_IID_GROUPS = ["0123456", "1234567", "2345678", "3456789", "4567890",
                    "5678901", "6789012", "7890123", "8901234"]
VALID_IID = "".join(VALID_IID_GROUPS)                  # 63 digits
VALID_IID_SPACED = " ".join(VALID_IID_GROUPS)
REJECT_IID = "".join(VALID_IID_GROUPS[:8]) + "0000000"  # mock: simulated rejection
FAIL_IID = "".join(VALID_IID_GROUPS[:8]) + "9999999"    # mock: simulated technical failure
VALID_IID_54 = "".join(g[:6] for g in VALID_IID_GROUPS)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        telegram_bot_token="123456:TEST_TOKEN_NOT_REAL_xxxxxxxxxxxxxxxxxxxx",
        admin_ids=frozenset({ADMIN_ID}),
        app_env="demo",
        activation_provider="mock",
        database_path=str(tmp_path / "test.sqlite3"),
        hash_secret="test-secret-0123456789abcdef",
        rate_limit_requests=5,
        rate_limit_window_seconds=60,
        provider_timeout_seconds=5,
        mock_delay_seconds=0,
    )


@pytest.fixture
def db(settings):
    database = Database(settings.database_path)
    yield database
    database.close()


class FakeOCREngine:
    """Returns a predefined text instead of running Tesseract."""

    def __init__(self, text: str = ""):
        self.text = text
        self.calls = 0

    def available(self) -> bool:
        return True

    def image_to_text(self, image) -> str:
        self.calls += 1
        return self.text


@pytest.fixture
def ocr_engine():
    return FakeOCREngine(f"ID de instalação:\n{VALID_IID_SPACED}\n")


def make_app_context(settings, db, provider=None, ocr_engine=None) -> AppContext:
    provider = provider or MockProvider(delay_seconds=0)
    return AppContext(
        settings=settings,
        db=db,
        service=RequestService(settings, db, provider),
        ocr_engine=ocr_engine,
        ocr_limiter=RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds),
    )


@pytest.fixture
def app_ctx(settings, db, ocr_engine) -> AppContext:
    return make_app_context(settings, db, ocr_engine=ocr_engine)


# -------------------------------------------------------------- telegram fakes
class Chat:
    """Collects every message the bot sends."""

    def __init__(self):
        self.sent: list[dict] = []

    @property
    def texts(self) -> list[str]:
        return [m["text"] for m in self.sent]

    @property
    def last(self) -> dict:
        return self.sent[-1]


def _sent_message():
    m = MagicMock()
    m.delete = AsyncMock()
    return m


def make_update(chat: Chat, user_id: int = USER_ID, text: str | None = None, callback_data: str | None = None,
                photo_bytes: bytes | None = None, first_name: str = "Maria", username: str | None = "maria"):
    update = MagicMock(spec=Update)
    user = MagicMock()
    user.id = user_id
    user.first_name = first_name
    user.username = username
    user.language_code = "pt-br"
    update.effective_user = user

    async def reply_text(text, parse_mode=None, reply_markup=None, **kwargs):
        chat.sent.append({"text": text, "reply_markup": reply_markup})
        return _sent_message()

    message = MagicMock()
    message.text = text
    message.reply_text = AsyncMock(side_effect=reply_text)
    message.photo = []
    message.document = None
    if photo_bytes is not None:
        photo = MagicMock()
        photo.file_size = len(photo_bytes)
        tg_file = MagicMock()
        tg_file.download_as_bytearray = AsyncMock(return_value=bytearray(photo_bytes))
        photo.get_file = AsyncMock(return_value=tg_file)
        message.photo = [photo]
    update.effective_message = message
    update.message = message

    tg_chat = MagicMock()
    tg_chat.id = user_id
    tg_chat.send_action = AsyncMock()
    update.effective_chat = tg_chat

    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_reply_markup = AsyncMock()
        query.message = message
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context(app_ctx: AppContext, user_data: dict | None = None, args: list[str] | None = None):
    context = MagicMock()
    context.bot_data = {BOT_DATA_KEY: app_ctx}
    context.user_data = {} if user_data is None else user_data
    context.args = args or []
    context.error = None
    return context


@pytest.fixture
def chat():
    return Chat()


def keyboard_callbacks(markup) -> list[str]:
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def make_image_bytes(text: str = "1234567 1234567", size=(900, 300), blur: bool = False) -> bytes:
    from PIL import ImageFilter

    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    for i in range(6):
        draw.text((20, 20 + i * 40), text, fill="black")
    draw.rectangle((10, 10, size[0] - 10, size[1] - 10), outline="black", width=3)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(8))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def production_settings(settings: Settings, **overrides) -> Settings:
    return replace(settings, app_env="production", activation_provider="authorized_api", **overrides)
