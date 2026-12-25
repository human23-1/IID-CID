"""Administrator-only commands. Access is restricted to IDs listed in ADMIN_IDS."""

from __future__ import annotations

import functools
import logging
import platform
import time
from html import escape

from telegram import Update
from telegram.ext import ContextTypes

from app import __version__
from app import keyboards as kb
from app import messages as msg
from app.context import get_app
from app.handlers import reply

logger = logging.getLogger(__name__)

USERS_PAGE_SIZE = 10

ADMIN_HELP = (
    "🛠️ <b>Painel administrativo</b>\n\n"
    "/stats — estatísticas de uso\n"
    "/users [página] — usuários cadastrados\n"
    "/botstatus — status técnico do bot\n"
    "/maintenance on|off — liga/desliga o modo manutenção\n"
    "/block &lt;id ou @usuario&gt; [motivo] — bloqueia um usuário\n"
    "/unblock &lt;id ou @usuario&gt; — desbloqueia um usuário"
)


def admin_only(func):
    """Non-admins get the same answer as for an unknown command (no information leak)."""

    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        app = get_app(context)
        user = update.effective_user
        if user is None or not app.is_admin(user.id):
            if update.callback_query:
                await update.callback_query.answer("Acesso restrito.", show_alert=True)
            else:
                await reply(update, msg.UNKNOWN_COMMAND)
            logger.warning("Tentativa de acesso administrativo negada para usuário %s", user.id if user else None)
            return None
        await app.db.upsert_user(user.id, user.username, user.first_name, user.language_code, True)
        return await func(update, context)

    return wrapper


# -------------------------------------------------------------- formatters
async def stats_text(context) -> str:
    app = get_app(context)
    s = await app.db.stats()
    st = s["by_status"]
    demo = s["demo"]
    return (
        "📈 <b>Estatísticas</b>\n\n"
        f"👥 Usuários cadastrados: <b>{s['users']}</b> (bloqueados: {s['blocked_users']})\n"
        f"📨 Total de pedidos: <b>{s['total_requests']}</b> (hoje: {s['requests_today']})\n"
        f"   ✅ sucesso: {st.get('success', 0)} · ❌ recusados: {st.get('rejected', 0)} · "
        f"⚠️ falhas: {st.get('failed', 0)} · 🚧 indisponível: {st.get('unavailable', 0)}\n"
        f"   ✍️ texto: {s['by_source'].get('text', 0)} · 📸 imagem: {s['by_source'].get('image', 0)}\n\n"
        "🧪 <b>Pedidos de demonstração</b>\n"
        f"   ✅ sucesso simulado: {demo.get('success', 0)} · ❌ rejeição simulada: {demo.get('rejected', 0)} · "
        f"⚠️ falha simulada: {demo.get('failed', 0)}\n\n"
        f"🐞 Erros registrados: {s['errors']}"
    )


async def users_text(context, page: int) -> tuple[str, bool]:
    app = get_app(context)
    total = await app.db.count_users()
    rows = await app.db.list_users(limit=USERS_PAGE_SIZE, offset=page * USERS_PAGE_SIZE)
    if not rows:
        return "👥 Nenhum usuário nesta página.", False
    lines = [f"👥 <b>Usuários</b> — página {page + 1} (total: {total})\n"]
    for u in rows:
        name = escape(u["first_name"] or "—")
        handle = f" @{escape(u['username'])}" if u["username"] else ""
        flags = (" 🛠️" if u["is_admin"] else "") + (" 🚫" if u["is_blocked"] else "")
        lines.append(f"• <code>{u['telegram_id']}</code> {name}{handle}{flags} — {u['request_count']} pedido(s)")
    has_next = (page + 1) * USERS_PAGE_SIZE < total
    return "\n".join(lines), has_next


async def botstatus_text(context) -> str:
    app = get_app(context)
    s = app.settings
    provider = app.service.provider
    uptime = int(time.time() - app.service.started_at)
    h, rem = divmod(uptime, 3600)
    m, sec = divmod(rem, 60)
    maintenance = await app.db.is_maintenance()
    healthy = await provider.health_check()
    ocr = "indisponível"
    if app.ocr_engine is not None:
        available = getattr(app.ocr_engine, "available", None)
        ocr = "ativo" if (available() if callable(available) else True) else "motor não encontrado"
    return (
        "🩺 <b>Status do bot</b>\n\n"
        f"Versão: {__version__} · Python {platform.python_version()}\n"
        f"Ambiente: <b>{ {'demo': '🧪 demonstração', 'staging': '🧪 teste (staging)'}.get(s.app_env, '🏭 produção') }</b>\n"
        f"Provedor: <code>{escape(provider.name)}</code>{' (simulado)' if provider.simulated else ''} — "
        f"{'🟢 ok' if healthy else '🔴 indisponível'}\n"
        f"API configurada: {escape(s.authorized_api_base_url) if s.authorized_api_configured else 'não (pendente)'}\n"
        f"Manutenção: {'🛠️ ATIVADA' if maintenance else 'desativada'}\n"
        f"OCR: {ocr}\n"
        f"Pedidos em andamento: {app.service.active_requests}\n"
        f"Limite por usuário: {s.rate_limit_requests} pedidos / {s.rate_limit_window_seconds}s\n"
        f"Tempo limite do provedor: {s.provider_timeout_seconds:.0f}s\n"
        f"Em execução há: {h}h {m}min {sec}s"
    )


# ---------------------------------------------------------------- commands
@admin_only
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    app = get_app(context)
    await reply(update, ADMIN_HELP, kb.admin_panel(await app.db.is_maintenance()))


@admin_only
async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, await stats_text(context))


@admin_only
async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    page = 0
    if context.args:
        try:
            page = max(0, int(context.args[0]) - 1)
        except ValueError:
            pass
    text, has_next = await users_text(context, page)
    await reply(update, text, kb.admin_users_nav(page, has_next))


@admin_only
async def botstatus_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, await botstatus_text(context))


@admin_only
async def maintenance_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    app = get_app(context)
    arg = (context.args[0].lower() if context.args else "")
    if arg in {"on", "ligar", "ativar", "1"}:
        enabled = True
    elif arg in {"off", "desligar", "desativar", "0"}:
        enabled = False
    else:
        current = await app.db.is_maintenance()
        await reply(update, f"Modo manutenção está <b>{'ativado' if current else 'desativado'}</b>.\n"
                            "Use /maintenance on ou /maintenance off.")
        return
    await set_maintenance(update, context, enabled)


async def set_maintenance(update: Update, context, enabled: bool) -> None:
    app = get_app(context)
    await app.db.set_maintenance(enabled)
    await app.db.log_admin_action(update.effective_user.id, "maintenance_on" if enabled else "maintenance_off")
    logger.info("Manutenção %s por admin %s", "ativada" if enabled else "desativada", update.effective_user.id)
    await reply(update, "🛠️ Modo manutenção <b>ativado</b>. Apenas administradores podem usar o bot."
                if enabled else "🟢 Modo manutenção <b>desativado</b>. O bot está aberto a todos.")


async def _resolve_target(context, raw: str) -> int | None:
    app = get_app(context)
    raw = raw.strip()
    if raw.startswith("@"):
        user = await app.db.find_user_by_username(raw)
        return user["telegram_id"] if user else None
    try:
        return int(raw)
    except ValueError:
        return None


@admin_only
async def block_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _set_block(update, context, True)


@admin_only
async def unblock_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _set_block(update, context, False)


async def _set_block(update: Update, context, blocked: bool) -> None:
    app = get_app(context)
    cmd = "/block" if blocked else "/unblock"
    if not context.args:
        await reply(update, f"Uso: {cmd} &lt;id ou @usuario&gt;" + (" [motivo]" if blocked else ""))
        return
    target = await _resolve_target(context, context.args[0])
    if target is None:
        await reply(update, "Usuário não encontrado. Informe o ID numérico ou um @usuario que já usou o bot.")
        return
    if blocked and app.is_admin(target):
        await reply(update, "Não é possível bloquear um administrador.")
        return
    reason = " ".join(context.args[1:])[:200] or None
    await app.db.set_blocked(target, blocked, reason)
    if not blocked:
        app.service.rate_limiter.reset(target)
    await app.db.log_admin_action(update.effective_user.id, "block" if blocked else "unblock", str(target))
    logger.info("Usuário %s %s por admin %s", target, "bloqueado" if blocked else "desbloqueado",
                update.effective_user.id)
    await reply(update, f"{'🚫 Usuário bloqueado' if blocked else '✅ Usuário desbloqueado'}: <code>{target}</code>")


# --------------------------------------------------------------- callbacks
@admin_only
async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    app = get_app(context)
    data = query.data
    if data == kb.CB_ADMIN_PANEL:
        await reply(update, ADMIN_HELP, kb.admin_panel(await app.db.is_maintenance()))
    elif data == kb.CB_ADMIN_STATS:
        await reply(update, await stats_text(context), kb.admin_panel(await app.db.is_maintenance()))
    elif data.startswith(kb.CB_ADMIN_USERS):
        try:
            page = max(0, int(data[len(kb.CB_ADMIN_USERS):]))
        except ValueError:
            page = 0
        text, has_next = await users_text(context, page)
        await reply(update, text, kb.admin_users_nav(page, has_next))
    elif data == kb.CB_ADMIN_BOTSTATUS:
        await reply(update, await botstatus_text(context), kb.admin_panel(await app.db.is_maintenance()))
    elif data in (kb.CB_ADMIN_MAINT_ON, kb.CB_ADMIN_MAINT_OFF):
        await set_maintenance(update, context, data == kb.CB_ADMIN_MAINT_ON)
