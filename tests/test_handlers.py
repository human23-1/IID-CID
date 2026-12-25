import asyncio
import time

from app import handlers
from app import keyboards as kb
from app import messages as msg
from app.handlers import K_AWAITING, K_PENDING_OCR
from app.providers.unavailable import UnavailableProvider
from tests.conftest import (
    ADMIN_ID,
    FAIL_IID,
    REJECT_IID,
    USER_ID,
    VALID_IID,
    VALID_IID_SPACED,
    FakeOCREngine,
    keyboard_callbacks,
    make_app_context,
    make_context,
    make_image_bytes,
    make_update,
    production_settings,
)


# ------------------------------------------------------------------ commands
async def test_start_shows_demo_banner_and_menu(app_ctx, chat):
    await handlers.start_command(make_update(chat), make_context(app_ctx))
    assert "Modo demonstração" in chat.last["text"]
    assert "Maria" in chat.last["text"]
    callbacks = keyboard_callbacks(chat.last["reply_markup"])
    assert kb.CB_SEND_IID in callbacks and kb.CB_SEND_IMAGE in callbacks
    assert kb.CB_ADMIN_PANEL not in callbacks
    assert (await app_ctx.db.get_user(USER_ID))["username"] == "maria"


async def test_start_for_admin_has_admin_button(app_ctx, chat):
    await handlers.start_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx))
    assert kb.CB_ADMIN_PANEL in keyboard_callbacks(chat.last["reply_markup"])
    assert (await app_ctx.db.get_user(ADMIN_ID))["is_admin"] == 1


async def test_start_escapes_html_in_name(app_ctx, chat):
    await handlers.start_command(make_update(chat, first_name="<b>x</b>"), make_context(app_ctx))
    assert "<b>x</b>" not in chat.last["text"] and "&lt;b&gt;" in chat.last["text"]


async def test_start_in_production_has_no_demo_banner(settings, db, chat):
    ctx = make_app_context(production_settings(settings), db, provider=UnavailableProvider())
    await handlers.start_command(make_update(chat), make_context(ctx))
    assert "demonstração" not in chat.last["text"]


async def test_help(app_ctx, chat):
    await handlers.help_command(make_update(chat), make_context(app_ctx))
    assert "/status" in chat.last["text"] and "/cancel" in chat.last["text"]


async def test_status_empty_then_with_history(app_ctx, chat):
    context = make_context(app_ctx)
    await handlers.status_command(make_update(chat), context)
    assert msg.STATUS_EMPTY in chat.last["text"]
    assert "demonstração" in chat.last["text"]

    await handlers.text_message(make_update(chat, text=VALID_IID), context)
    await handlers.status_command(make_update(chat), context)
    text = chat.last["text"]
    assert "Total de pedidos: <b>1</b>" in text
    assert VALID_IID[:3] + "******" in text
    assert VALID_IID not in text


async def test_cancel_variants(app_ctx, chat):
    user_data = {}
    context = make_context(app_ctx, user_data)
    await handlers.cancel_command(make_update(chat), context)
    assert chat.last["text"] == msg.NOTHING_TO_CANCEL

    user_data[K_PENDING_OCR] = {"candidates": [VALID_IID], "created": time.time()}
    await handlers.cancel_command(make_update(chat), context)
    assert chat.last["text"] == msg.CANCELLED
    assert K_PENDING_OCR not in user_data

    user_data[K_AWAITING] = "iid"
    await handlers.cancel_command(make_update(chat), context)
    assert chat.last["text"] == msg.CANCELLED


async def test_cancel_while_processing(settings, db, chat):
    from app.providers.mock import MockProvider
    ctx = make_app_context(settings, db, provider=MockProvider(0.2))
    context = make_context(ctx)
    task = asyncio.create_task(handlers.text_message(make_update(chat, text=VALID_IID), context))
    await asyncio.sleep(0.05)
    await handlers.cancel_command(make_update(chat), context)
    assert msg.CANCEL_WHILE_PROCESSING in chat.texts
    await task


async def test_unknown_command(app_ctx, chat):
    await handlers.unknown_command(make_update(chat, text="/xyz"), make_context(app_ctx))
    assert chat.last["text"] == msg.UNKNOWN_COMMAND


# --------------------------------------------------------------- text input
async def test_valid_iid_flow_shows_processing_then_simulated_result(app_ctx, chat):
    update = make_update(chat, text="IID: " + VALID_IID_SPACED)
    await handlers.text_message(update, make_context(app_ctx))
    assert chat.texts[0].startswith("⏳")
    assert VALID_IID not in chat.texts[0]  # masked in progress message
    final = chat.last["text"]
    assert "Resultado simulado" in final and "<b>não é</b> um ID de confirmação válido" in final
    assert kb.CB_SEND_IID in keyboard_callbacks(chat.last["reply_markup"])
    update.effective_chat.send_action.assert_awaited()


async def test_simulated_rejection_and_failure_messages(app_ctx, chat):
    context = make_context(app_ctx)
    await handlers.text_message(make_update(chat, text=REJECT_IID), context)
    assert "Rejeição simulada" in chat.last["text"]
    await handlers.text_message(make_update(chat, text=FAIL_IID), context)
    assert chat.last["text"] == msg.RESULT_FAILED


async def test_invalid_inputs_give_clear_messages(app_ctx, chat):
    context = make_context(app_ctx)
    await handlers.text_message(make_update(chat, text="oi"), context)
    assert "apenas números" in chat.last["text"]
    await handlers.text_message(make_update(chat, text="123 456"), context)
    assert "<b>6 dígitos</b>" in chat.last["text"]
    await handlers.text_message(make_update(chat, text="x" * 700), context)
    assert chat.last["text"] == msg.TEXT_TOO_LONG
    assert (await app_ctx.db.stats())["total_requests"] == 0


async def test_production_without_api_says_unavailable(settings, db, chat):
    ctx = make_app_context(production_settings(settings), db, provider=UnavailableProvider())
    await handlers.text_message(make_update(chat, text=VALID_IID), make_context(ctx))
    assert chat.last["text"] == msg.RESULT_UNAVAILABLE
    await handlers.status_command(make_update(chat), make_context(ctx))
    assert msg.STATUS_SERVICE["unavailable"] in chat.last["text"]


async def test_rate_limit_message(settings, db, chat):
    from dataclasses import replace
    ctx = make_app_context(replace(settings, rate_limit_requests=1), db)
    context = make_context(ctx)
    await handlers.text_message(make_update(chat, text=VALID_IID), context)
    await handlers.text_message(make_update(chat, text=VALID_IID), context)
    assert "muitos pedidos" in chat.last["text"]


async def test_concurrent_users_through_handlers(settings, db):
    from app.providers.mock import MockProvider
    from tests.conftest import Chat
    ctx = make_app_context(settings, db, provider=MockProvider(0.2))
    chats = [Chat() for _ in range(10)]
    start = time.monotonic()
    await asyncio.gather(*(
        handlers.text_message(make_update(c, user_id=7000 + i, text=f"{i:07d}" + VALID_IID[7:]), make_context(ctx))
        for i, c in enumerate(chats)
    ))
    assert time.monotonic() - start < 1.5
    assert all("Resultado simulado" in c.last["text"] for c in chats)


# ------------------------------------------------------------ block / maint.
async def test_blocked_user_is_refused(app_ctx, chat):
    await app_ctx.db.set_blocked(USER_ID, True)
    await handlers.text_message(make_update(chat, text=VALID_IID), make_context(app_ctx))
    assert chat.texts == [msg.BLOCKED]
    assert (await app_ctx.db.stats())["total_requests"] == 0


async def test_maintenance_blocks_users_but_not_admins(app_ctx, chat):
    await app_ctx.db.set_maintenance(True)
    await handlers.text_message(make_update(chat, text=VALID_IID), make_context(app_ctx))
    assert chat.last["text"] == msg.MAINTENANCE
    await handlers.text_message(make_update(chat, user_id=ADMIN_ID, text=VALID_IID), make_context(app_ctx))
    assert "Resultado simulado" in chat.last["text"]


async def test_maintenance_on_callback_answers_query(app_ctx, chat):
    await app_ctx.db.set_maintenance(True)
    update = make_update(chat, callback_data=kb.CB_HELP)
    await handlers.menu_callback(update, make_context(app_ctx))
    update.callback_query.answer.assert_awaited()
    assert chat.last["text"] == msg.MAINTENANCE


# --------------------------------------------------------------- menu & OCR
async def test_menu_callbacks(app_ctx, chat):
    user_data = {}
    context = make_context(app_ctx, user_data)
    await handlers.menu_callback(make_update(chat, callback_data=kb.CB_SEND_IID), context)
    assert chat.last["text"] == msg.ASK_IID and user_data[K_AWAITING] == "iid"
    await handlers.menu_callback(make_update(chat, callback_data=kb.CB_SEND_IMAGE), context)
    assert chat.last["text"] == msg.ASK_IMAGE
    await handlers.menu_callback(make_update(chat, callback_data=kb.CB_HELP), context)
    assert chat.last["text"] == msg.HELP
    await handlers.menu_callback(make_update(chat, callback_data=kb.CB_STATUS), context)
    assert msg.STATUS_HEADER in chat.last["text"]
    await handlers.menu_callback(make_update(chat, callback_data=kb.CB_MENU), context)
    assert chat.last["text"] == msg.MENU_HINT and K_AWAITING not in user_data


async def test_image_flow_requires_confirmation_then_processes(app_ctx, chat):
    user_data = {}
    context = make_context(app_ctx, user_data)
    await handlers.image_message(make_update(chat, photo_bytes=make_image_bytes()), context)
    assert "Os números estão corretos?" in chat.last["text"]
    assert "-".join(VALID_IID_SPACED.split()) in chat.last["text"]
    assert kb.CB_OCR_CONFIRM in keyboard_callbacks(chat.last["reply_markup"])
    assert (await app_ctx.db.stats())["total_requests"] == 0  # nothing sent before confirmation

    confirm = make_update(chat, callback_data=kb.CB_OCR_CONFIRM)
    await handlers.ocr_callback(confirm, context)
    confirm.callback_query.edit_message_reply_markup.assert_awaited()
    assert "Resultado simulado" in chat.last["text"]
    stats = await app_ctx.db.stats()
    assert stats["by_source"] == {"image": 1}
    assert K_PENDING_OCR not in user_data


async def test_image_multiple_candidates_pick(settings, db, chat):
    other = VALID_IID[::-1]
    ctx = make_app_context(settings, db, ocr_engine=FakeOCREngine(f"{VALID_IID}\n{other}"))
    context = make_context(ctx, {})
    await handlers.image_message(make_update(chat, photo_bytes=make_image_bytes()), context)
    callbacks = keyboard_callbacks(chat.last["reply_markup"])
    assert f"{kb.CB_OCR_PICK}0" in callbacks and f"{kb.CB_OCR_PICK}1" in callbacks
    await handlers.ocr_callback(make_update(chat, callback_data=f"{kb.CB_OCR_PICK}1"), context)
    assert "Resultado simulado" in chat.last["text"]


async def test_image_not_found_and_blurry(settings, db, chat):
    ctx = make_app_context(settings, db, ocr_engine=FakeOCREngine("nada"))
    context = make_context(ctx, {})
    await handlers.image_message(make_update(chat, photo_bytes=make_image_bytes()), context)
    assert chat.last["text"] == msg.OCR_NOT_FOUND
    await handlers.image_message(make_update(chat, photo_bytes=make_image_bytes(blur=True)), context)
    assert chat.last["text"] == msg.OCR_NOT_FOUND_BLURRY
    assert await db.count_errors() == 2


async def test_image_invalid_file(app_ctx, chat):
    await handlers.image_message(make_update(chat, photo_bytes=b"garbage"), make_context(app_ctx, {}))
    assert chat.last["text"] == msg.OCR_INVALID_IMAGE


async def test_image_without_ocr_engine(settings, db, chat):
    ctx = make_app_context(settings, db, ocr_engine=None)
    await handlers.image_message(make_update(chat, photo_bytes=make_image_bytes()), make_context(ctx, {}))
    assert chat.last["text"] == msg.OCR_ENGINE_UNAVAILABLE


async def test_ocr_cancel_retry_and_expired(app_ctx, chat):
    user_data = {K_PENDING_OCR: {"candidates": [VALID_IID], "created": time.time()}}
    context = make_context(app_ctx, user_data)
    await handlers.ocr_callback(make_update(chat, callback_data=kb.CB_OCR_RETRY), context)
    assert chat.last["text"] == msg.OCR_REJECTED_BY_USER and user_data[K_AWAITING] == "image"

    user_data[K_PENDING_OCR] = {"candidates": [VALID_IID], "created": time.time()}
    await handlers.ocr_callback(make_update(chat, callback_data=kb.CB_OCR_CANCEL), context)
    assert chat.last["text"] == msg.CANCELLED and K_PENDING_OCR not in user_data

    user_data[K_PENDING_OCR] = {"candidates": [VALID_IID], "created": time.time() - 3600}
    await handlers.ocr_callback(make_update(chat, callback_data=kb.CB_OCR_CONFIRM), context)
    assert chat.last["text"] == msg.OCR_EXPIRED

    await handlers.ocr_callback(make_update(chat, callback_data=kb.CB_OCR_CONFIRM), context)
    assert chat.last["text"] == msg.OCR_EXPIRED
    assert (await app_ctx.db.stats())["total_requests"] == 0


async def test_unsupported_message(app_ctx, chat):
    await handlers.unsupported_message(make_update(chat), make_context(app_ctx))
    assert chat.last["text"] == msg.UNSUPPORTED_MESSAGE


# ------------------------------------------------------------- error handler
async def test_error_handler_notifies_user_and_records(app_ctx, chat):
    update = make_update(chat)
    context = make_context(app_ctx)
    context.error = RuntimeError("boom")
    await handlers.error_handler(update, context)
    assert chat.last["text"] == msg.GENERIC_ERROR
    assert await app_ctx.db.count_errors() == 1


async def test_error_handler_without_update(app_ctx):
    context = make_context(app_ctx)
    context.error = RuntimeError("network")
    await handlers.error_handler(None, context)  # must not raise
