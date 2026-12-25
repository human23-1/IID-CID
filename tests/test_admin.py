import pytest

from app import admin, handlers
from app import keyboards as kb
from app import messages as msg
from tests.conftest import ADMIN_ID, REJECT_IID, USER_ID, VALID_IID, make_context, make_update

ADMIN_COMMANDS = [
    admin.admin_command, admin.stats_command, admin.users_command, admin.botstatus_command,
    admin.maintenance_command, admin.block_command, admin.unblock_command,
]


@pytest.mark.parametrize("command", ADMIN_COMMANDS)
async def test_non_admin_is_denied(app_ctx, chat, command):
    await command(make_update(chat, user_id=USER_ID), make_context(app_ctx, args=["on"]))
    assert chat.texts == [msg.UNKNOWN_COMMAND]
    assert not await app_ctx.db.is_maintenance()


async def test_non_admin_callback_is_denied(app_ctx, chat):
    update = make_update(chat, user_id=USER_ID, callback_data=kb.CB_ADMIN_MAINT_ON)
    await admin.admin_callback(update, make_context(app_ctx))
    update.callback_query.answer.assert_awaited_with("Acesso restrito.", show_alert=True)
    assert not await app_ctx.db.is_maintenance()


async def test_admin_panel(app_ctx, chat):
    await admin.admin_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx))
    assert "Painel administrativo" in chat.last["text"]
    assert kb.CB_ADMIN_MAINT_ON in [b.callback_data for r in chat.last["reply_markup"].inline_keyboard for b in r]


async def test_stats_counts_demo_success_and_failures(app_ctx, chat):
    ctx = make_context(app_ctx)
    await handlers.text_message(make_update(chat, text=VALID_IID), ctx)
    await handlers.text_message(make_update(chat, user_id=USER_ID + 1, text=REJECT_IID), ctx)
    await admin.stats_command(make_update(chat, user_id=ADMIN_ID), ctx)
    text = chat.last["text"]
    assert "Total de pedidos: <b>2</b>" in text
    assert "sucesso simulado: 1" in text and "rejeição simulada: 1" in text
    assert "Usuários cadastrados: <b>3</b>" in text


async def test_users_listing_and_pagination(app_ctx, chat):
    for i in range(12):
        await app_ctx.db.upsert_user(3000 + i, f"user{i}", f"User {i}")
    await admin.users_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx))
    assert "página 1" in chat.last["text"] and "total: 13" in chat.last["text"]
    assert f"{kb.CB_ADMIN_USERS}1" in [b.callback_data for r in chat.last["reply_markup"].inline_keyboard for b in r]
    await admin.users_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx, args=["2"]))
    assert "página 2" in chat.last["text"]
    await admin.admin_callback(make_update(chat, user_id=ADMIN_ID, callback_data=f"{kb.CB_ADMIN_USERS}1"),
                               make_context(app_ctx))
    assert "página 2" in chat.last["text"]


async def test_botstatus(app_ctx, chat):
    await admin.botstatus_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx))
    text = chat.last["text"]
    assert "demonstração" in text and "mock" in text and "não (pendente)" in text
    assert "OCR: ativo" in text


async def test_maintenance_toggle(app_ctx, chat):
    ctx = make_context(app_ctx, args=["on"])
    await admin.maintenance_command(make_update(chat, user_id=ADMIN_ID), ctx)
    assert await app_ctx.db.is_maintenance()
    await admin.maintenance_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx))
    assert "ativado" in chat.last["text"]
    await admin.admin_callback(make_update(chat, user_id=ADMIN_ID, callback_data=kb.CB_ADMIN_MAINT_OFF),
                               make_context(app_ctx))
    assert not await app_ctx.db.is_maintenance()
    actions = app_ctx.db._fetchall("SELECT action FROM admin_actions ORDER BY id")
    assert [a["action"] for a in actions] == ["maintenance_on", "maintenance_off"]


async def test_block_and_unblock(app_ctx, chat):
    await app_ctx.db.upsert_user(USER_ID, "spammer", "S")
    await admin.block_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx, args=["@spammer", "abuso"]))
    assert await app_ctx.db.is_blocked(USER_ID)
    assert (await app_ctx.db.get_user(USER_ID))["blocked_reason"] == "abuso"

    await handlers.text_message(make_update(chat, text=VALID_IID), make_context(app_ctx))
    assert chat.last["text"] == msg.BLOCKED

    await admin.unblock_command(make_update(chat, user_id=ADMIN_ID), make_context(app_ctx, args=[str(USER_ID)]))
    assert not await app_ctx.db.is_blocked(USER_ID)


async def test_block_validation(app_ctx, chat):
    ctx_admin = make_update(chat, user_id=ADMIN_ID)
    await admin.block_command(ctx_admin, make_context(app_ctx))
    assert chat.last["text"].startswith("Uso:")
    await admin.block_command(ctx_admin, make_context(app_ctx, args=["@ninguem"]))
    assert "não encontrado" in chat.last["text"]
    await admin.block_command(ctx_admin, make_context(app_ctx, args=[str(ADMIN_ID)]))
    assert "administrador" in chat.last["text"]
    assert not await app_ctx.db.is_blocked(ADMIN_ID)


async def test_admin_callbacks_render(app_ctx, chat):
    for data in (kb.CB_ADMIN_PANEL, kb.CB_ADMIN_STATS, kb.CB_ADMIN_BOTSTATUS):
        update = make_update(chat, user_id=ADMIN_ID, callback_data=data)
        await admin.admin_callback(update, make_context(app_ctx))
        update.callback_query.answer.assert_awaited()
    assert len(chat.sent) == 3
