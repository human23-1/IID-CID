"""Inline keyboards."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from app.iid import mask_iid

# Callback data constants
CB_MENU = "menu:main"
CB_SEND_IID = "menu:send_iid"
CB_SEND_IMAGE = "menu:send_image"
CB_STATUS = "menu:status"
CB_HELP = "menu:help"

CB_OCR_CONFIRM = "ocr:confirm"
CB_OCR_PICK = "ocr:pick:"      # + index
CB_OCR_RETRY = "ocr:retry"
CB_OCR_CANCEL = "ocr:cancel"

CB_ADMIN_PANEL = "admin:panel"
CB_ADMIN_STATS = "admin:stats"
CB_ADMIN_USERS = "admin:users:"  # + page
CB_ADMIN_BOTSTATUS = "admin:botstatus"
CB_ADMIN_MAINT_ON = "admin:maint:on"
CB_ADMIN_MAINT_OFF = "admin:maint:off"


def main_menu(is_admin: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("✍️ Enviar IID", callback_data=CB_SEND_IID),
         InlineKeyboardButton("📸 Enviar imagem", callback_data=CB_SEND_IMAGE)],
        [InlineKeyboardButton("📊 Meu status", callback_data=CB_STATUS),
         InlineKeyboardButton("❓ Ajuda", callback_data=CB_HELP)],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton("🛠️ Painel administrativo", callback_data=CB_ADMIN_PANEL)])
    return InlineKeyboardMarkup(rows)


def back_to_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Menu principal", callback_data=CB_MENU)]])


def after_result() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✍️ Enviar outro IID", callback_data=CB_SEND_IID),
         InlineKeyboardButton("⬅️ Menu", callback_data=CB_MENU)],
    ])


def ocr_confirm() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Sim, está correto", callback_data=CB_OCR_CONFIRM)],
        [InlineKeyboardButton("🔁 Não, vou enviar de novo", callback_data=CB_OCR_RETRY)],
        [InlineKeyboardButton("❌ Cancelar", callback_data=CB_OCR_CANCEL)],
    ])


def ocr_pick(candidates: list[str]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(f"{i + 1}. {mask_iid(c)}", callback_data=f"{CB_OCR_PICK}{i}")]
            for i, c in enumerate(candidates)]
    rows.append([InlineKeyboardButton("🔁 Nenhum, vou enviar de novo", callback_data=CB_OCR_RETRY)])
    rows.append([InlineKeyboardButton("❌ Cancelar", callback_data=CB_OCR_CANCEL)])
    return InlineKeyboardMarkup(rows)


def admin_panel(maintenance: bool) -> InlineKeyboardMarkup:
    maint = (InlineKeyboardButton("🟢 Desativar manutenção", callback_data=CB_ADMIN_MAINT_OFF) if maintenance
             else InlineKeyboardButton("🛠️ Ativar manutenção", callback_data=CB_ADMIN_MAINT_ON))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📈 Estatísticas", callback_data=CB_ADMIN_STATS),
         InlineKeyboardButton("👥 Usuários", callback_data=f"{CB_ADMIN_USERS}0")],
        [InlineKeyboardButton("🩺 Status do bot", callback_data=CB_ADMIN_BOTSTATUS)],
        [maint],
        [InlineKeyboardButton("⬅️ Menu principal", callback_data=CB_MENU)],
    ])


def admin_users_nav(page: int, has_next: bool) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ Anterior", callback_data=f"{CB_ADMIN_USERS}{page - 1}"))
    if has_next:
        nav.append(InlineKeyboardButton("Próxima ▶️", callback_data=f"{CB_ADMIN_USERS}{page + 1}"))
    rows = [nav] if nav else []
    rows.append([InlineKeyboardButton("⬅️ Painel", callback_data=CB_ADMIN_PANEL)])
    return InlineKeyboardMarkup(rows)
