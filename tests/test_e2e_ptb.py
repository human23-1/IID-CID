"""End-to-end test through the real python-telegram-bot Application.

A fake HTTP layer replaces api.telegram.org, so real Update JSON goes through the real
filters, handlers, keyboards (serialization) and file download — without network.
"""

from __future__ import annotations

import json
from itertools import count

import pytest
from telegram import Update
from telegram.ext import ApplicationBuilder
from telegram.request import BaseRequest, RequestData

from app.bot import register_handlers
from app.context import BOT_DATA_KEY
from tests.conftest import ADMIN_ID, USER_ID, VALID_IID, VALID_IID_SPACED, make_app_context, make_image_bytes

BOT_ID = 999999


class FakeTelegram(BaseRequest):
    def __init__(self, image: bytes):
        self.calls: list[tuple[str, dict]] = []
        self.image = image
        self._ids = count(100)

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    @property
    def read_timeout(self):
        return 1

    def sent(self, method="sendMessage"):
        return [p for m, p in self.calls if m == method]

    async def do_request(self, url, method, request_data: RequestData | None = None, read_timeout=None,
                         write_timeout=None, connect_timeout=None, pool_timeout=None):
        if "/file/bot" in url:
            return 200, self.image
        api_method = url.rsplit("/", 1)[-1]
        params = request_data.parameters if request_data else {}
        self.calls.append((api_method, params))
        if api_method == "getMe":
            result = {"id": BOT_ID, "is_bot": True, "first_name": "Bot", "username": "test_iid_bot",
                      "can_join_groups": False, "can_read_all_group_messages": False,
                      "supports_inline_queries": False}
        elif api_method == "sendMessage":
            result = {"message_id": next(self._ids), "date": 0, "chat": {"id": params["chat_id"], "type": "private"},
                      "from": {"id": BOT_ID, "is_bot": True, "first_name": "Bot"}, "text": params.get("text", "")}
        elif api_method == "getFile":
            result = {"file_id": params["file_id"], "file_unique_id": "u", "file_size": len(self.image),
                      "file_path": "photos/file_1.png"}
        else:  # deleteMessage, sendChatAction, answerCallbackQuery, editMessageReplyMarkup, ...
            result = True
        return 200, json.dumps({"ok": True, "result": result}).encode()


_update_ids = count(1)


def _user(uid):
    return {"id": uid, "is_bot": False, "first_name": "Ana", "username": f"ana{uid}", "language_code": "pt-br"}


def message_update(uid, text=None, photo=False, msg_id=1):
    message = {"message_id": msg_id, "date": 0, "chat": {"id": uid, "type": "private"}, "from": _user(uid)}
    if text is not None:
        message["text"] = text
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    if photo:
        message["photo"] = [{"file_id": "small", "file_unique_id": "s", "width": 90, "height": 30, "file_size": 100},
                            {"file_id": "big", "file_unique_id": "b", "width": 900, "height": 300,
                             "file_size": 5000}]
    return {"update_id": next(_update_ids), "message": message}


def callback_update(uid, data):
    return {"update_id": next(_update_ids), "callback_query": {
        "id": str(next(_update_ids)), "from": _user(uid), "chat_instance": "ci", "data": data,
        "message": {"message_id": 50, "date": 0, "chat": {"id": uid, "type": "private"},
                    "from": {"id": BOT_ID, "is_bot": True, "first_name": "Bot"}, "text": "x"}}}


@pytest.fixture
async def ptb(settings, db, ocr_engine):
    fake = FakeTelegram(make_image_bytes())
    application = ApplicationBuilder().token(settings.telegram_bot_token).request(fake).get_updates_request(fake).build()
    application.bot_data[BOT_DATA_KEY] = make_app_context(settings, db, ocr_engine=ocr_engine)
    register_handlers(application)
    await application.initialize()
    yield application, fake
    await application.shutdown()


async def feed(application, data):
    await application.process_update(Update.de_json(data, application.bot))


async def test_full_text_flow(ptb):
    application, fake = ptb
    await feed(application, message_update(USER_ID, "/start"))
    start = fake.sent()[-1]
    assert "Modo demonstração" in start["text"]
    keyboard = json.loads(start["reply_markup"]) if isinstance(start["reply_markup"], str) else start["reply_markup"]
    assert "inline_keyboard" in keyboard

    await feed(application, message_update(USER_ID, VALID_IID_SPACED))
    texts = [p["text"] for p in fake.sent()]
    assert any(t.startswith("⏳") for t in texts)
    assert "Resultado simulado" in texts[-1]
    assert fake.sent("deleteMessage"), "progress message should be removed"
    assert fake.sent("sendChatAction")

    await feed(application, message_update(USER_ID, "abc"))
    assert "apenas números" in fake.sent()[-1]["text"]

    await feed(application, message_update(USER_ID, "/naoexiste"))
    assert "Não conheço esse comando" in fake.sent()[-1]["text"]


async def test_full_image_flow_with_confirmation(ptb):
    application, fake = ptb
    await feed(application, message_update(USER_ID, photo=True))
    assert fake.sent("getFile")[-1]["file_id"] == "big"  # largest photo is used
    assert "Os números estão corretos?" in fake.sent()[-1]["text"]

    await feed(application, callback_update(USER_ID, "ocr:confirm"))
    assert fake.sent("answerCallbackQuery")
    assert "Resultado simulado" in fake.sent()[-1]["text"]
    stats = await application.bot_data[BOT_DATA_KEY].db.stats()
    assert stats["by_source"] == {"image": 1}


async def test_admin_flow_and_permissions(ptb):
    application, fake = ptb
    await feed(application, message_update(USER_ID, "/maintenance on"))
    assert "Não conheço esse comando" in fake.sent()[-1]["text"]

    await feed(application, message_update(ADMIN_ID, "/maintenance on"))
    assert "ativado" in fake.sent()[-1]["text"]
    await feed(application, message_update(USER_ID, VALID_IID))
    assert "manutenção" in fake.sent()[-1]["text"]
    await feed(application, message_update(ADMIN_ID, "/maintenance off"))

    await feed(application, message_update(ADMIN_ID, f"/block {USER_ID} spam"))
    await feed(application, message_update(USER_ID, VALID_IID))
    assert "suspenso" in fake.sent()[-1]["text"]

    await feed(application, message_update(ADMIN_ID, "/stats"))
    assert "Estatísticas" in fake.sent()[-1]["text"]
    await feed(application, message_update(ADMIN_ID, "/botstatus"))
    assert "Status do bot" in fake.sent()[-1]["text"]


async def test_group_messages_are_ignored(ptb):
    application, fake = ptb
    data = message_update(USER_ID, VALID_IID)
    data["message"]["chat"] = {"id": -100, "type": "group", "title": "g"}
    await feed(application, data)
    assert not fake.sent()
    assert VALID_IID  # sanity
