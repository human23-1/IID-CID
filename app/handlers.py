"""User-facing Telegram handlers."""

from __future__ import annotations

import logging
import time
from html import escape

from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app import keyboards as kb
from app import messages as msg
from app.context import get_app
from app.iid import IID, IIDError, parse_iid
from app.ocr import (
    STATUS_ENGINE_UNAVAILABLE,
    STATUS_INVALID_IMAGE,
    STATUS_MULTIPLE,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_TOO_LARGE,
    STATUS_TOO_SMALL,
    recognize_async,
)
from app.providers.base import ProviderErrorCode, ProviderResult, ProviderStatus
from app.service import OutcomeKind

logger = logging.getLogger(__name__)

HTML = ParseMode.HTML
MAX_TEXT_LENGTH = 600
OCR_PENDING_TTL = 600  # seconds

K_AWAITING = "awaiting"
K_PENDING_OCR = "pending_ocr"


# ---------------------------------------------------------------- utilities
async def reply(update: Update, text: str, reply_markup=None):
    return await update.effective_message.reply_text(
        text, parse_mode=HTML, reply_markup=reply_markup, disable_web_page_preview=True
    )


async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Register the user and enforce block / maintenance. Returns True if the update may proceed."""
    app = get_app(context)
    user = update.effective_user
    if user is None:
        return False
    is_admin = app.is_admin(user.id)
    record = await app.db.upsert_user(user.id, user.username, user.first_name, user.language_code, is_admin)
    if record.get("is_blocked") and not is_admin:
        if update.callback_query:
            await update.callback_query.answer()
        await reply(update, msg.BLOCKED)
        return False
    if not is_admin and await app.db.is_maintenance():
        if update.callback_query:
            await update.callback_query.answer()
        await reply(update, msg.MAINTENANCE)
        return False
    return True


def result_text(result: ProviderResult, masked: str) -> str:
    if result.status is ProviderStatus.SUCCESS:
        template = msg.RESULT_SUCCESS_DEMO if result.simulated else msg.RESULT_SUCCESS
        return template.format(cid=escape(result.confirmation_id or ""), masked=escape(masked))
    if result.status is ProviderStatus.REJECTED:
        return msg.RESULT_REJECTED_DEMO if result.simulated else msg.RESULT_REJECTED
    if result.status is ProviderStatus.UNAVAILABLE:
        return msg.RESULT_UNAVAILABLE
    if result.error_code is ProviderErrorCode.TIMEOUT:
        return msg.RESULT_TIMEOUT
    return msg.RESULT_FAILED


def invalid_text(error: IIDError) -> str:
    template = msg.INVALID.get(error.code, msg.INVALID["invalid_chars"])
    return template.format(digits=error.digits)


async def process_iid(update: Update, context: ContextTypes.DEFAULT_TYPE, iid: IID, source: str) -> None:
    """Submit an already-validated IID and report progress/completion to the user."""
    app = get_app(context)
    user_id = update.effective_user.id
    context.user_data.pop(K_AWAITING, None)

    # Fast pre-checks so we don't show a "processing" message for nothing.
    if app.service.is_user_busy(user_id):
        await reply(update, msg.USER_BUSY)
        return

    progress = await reply(update, msg.PROCESSING.format(masked=escape(iid.masked())))
    try:
        await update.effective_chat.send_action(ChatAction.TYPING)
    except TelegramError:
        pass

    outcome = await app.service.submit(user_id, iid, source)

    if outcome.kind is OutcomeKind.COMPLETED:
        text, markup = result_text(outcome.result, iid.masked()), kb.after_result()
    elif outcome.kind is OutcomeKind.RATE_LIMITED:
        text, markup = msg.RATE_LIMITED.format(seconds=max(1, int(outcome.retry_after + 0.999))), None
    elif outcome.kind is OutcomeKind.USER_BUSY:
        text, markup = msg.USER_BUSY, None
    elif outcome.kind is OutcomeKind.DUPLICATE:
        text, markup = msg.DUPLICATE, None
    else:
        text, markup = msg.SHUTTING_DOWN, None

    # Completion is sent as a NEW message so the user gets a notification;
    # the progress message is removed to keep the chat clean.
    try:
        await progress.delete()
    except (TelegramError, AttributeError):
        pass
    await reply(update, text, markup)


# ----------------------------------------------------------------- commands
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    app = get_app(context)
    context.user_data.pop(K_AWAITING, None)
    context.user_data.pop(K_PENDING_OCR, None)
    user = update.effective_user
    await reply(update, msg.welcome(user.first_name, app.settings.app_env),
                kb.main_menu(app.is_admin(user.id)))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    await reply(update, msg.HELP, kb.back_to_menu())


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    await reply(update, await build_user_status(update, context), kb.back_to_menu())


async def build_user_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str:
    app = get_app(context)
    user_id = update.effective_user.id
    lines = [msg.STATUS_HEADER, msg.STATUS_SERVICE[await app.service_state()]]
    if app.service.is_user_busy(user_id):
        lines.append(msg.STATUS_PROCESSING)
    history = await app.db.user_history(user_id, limit=5)
    if not history:
        lines.append("\n" + msg.STATUS_EMPTY)
    else:
        counts = await app.db.user_counts(user_id)
        total = sum(counts.values())
        lines.append(f"\nTotal de pedidos: <b>{total}</b> (✅ {counts.get('success', 0)} · "
                     f"❌ {counts.get('rejected', 0)} · ⚠️ {counts.get('failed', 0) + counts.get('unavailable', 0)})")
        lines.append("\n<b>Últimos pedidos</b>")
        for row in history:
            when = row["created_at"][:16].replace("T", " ")
            label = msg.STATUS_LABELS.get(row["status"], row["status"])
            demo = " 🧪" if row["simulated"] else ""
            lines.append(f"• {when} UTC — <code>{escape(row['iid_masked'])}</code> — {label}{demo}")
    return "\n".join(lines)


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    app = get_app(context)
    had_state = bool(context.user_data.pop(K_AWAITING, None)) | bool(context.user_data.pop(K_PENDING_OCR, None))
    if had_state:
        await reply(update, msg.CANCELLED, kb.main_menu(app.is_admin(update.effective_user.id)))
    elif app.service.is_user_busy(update.effective_user.id):
        await reply(update, msg.CANCEL_WHILE_PROCESSING)
    else:
        await reply(update, msg.NOTHING_TO_CANCEL)


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    await reply(update, msg.UNKNOWN_COMMAND)


# ------------------------------------------------------------------- inputs
async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    text = update.effective_message.text or ""
    if len(text) > MAX_TEXT_LENGTH:
        await reply(update, msg.TEXT_TOO_LONG)
        return
    try:
        iid = parse_iid(text)
    except IIDError as exc:
        await reply(update, invalid_text(exc))
        return
    context.user_data.pop(K_PENDING_OCR, None)
    await process_iid(update, context, iid, source="text")


async def image_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    app = get_app(context)
    message = update.effective_message
    user_id = update.effective_user.id

    if message.photo:
        file_ref = message.photo[-1]  # largest size
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file_ref = message.document
    else:
        await reply(update, msg.UNSUPPORTED_MESSAGE)
        return

    max_bytes = app.settings.max_image_bytes
    if file_ref.file_size and file_ref.file_size > max_bytes:
        await reply(update, msg.OCR_TOO_LARGE.format(mb=max_bytes // (1024 * 1024)))
        return

    retry_after = app.ocr_limiter.check(user_id)
    if retry_after > 0:
        await reply(update, msg.OCR_RATE_LIMITED.format(seconds=max(1, int(retry_after + 0.999))))
        return

    if app.ocr_engine is None:
        await reply(update, msg.OCR_ENGINE_UNAVAILABLE)
        return

    progress = await reply(update, msg.READING_IMAGE)
    tg_file = await file_ref.get_file()
    data = bytes(await tg_file.download_as_bytearray())

    async with app.ocr_semaphore:
        result = await recognize_async(data, app.ocr_engine, max_bytes)

    try:
        await progress.delete()
    except (TelegramError, AttributeError):
        pass

    if result.status in (STATUS_OK, STATUS_MULTIPLE):
        context.user_data[K_PENDING_OCR] = {"candidates": result.candidates, "created": time.time()}
        context.user_data.pop(K_AWAITING, None)
        if result.status == STATUS_OK:
            iid = IID(result.candidates[0])
            text = msg.OCR_FOUND.format(formatted=iid.formatted())
            if result.blurry:
                text += msg.OCR_FOUND_BLURRY_NOTE
            await reply(update, text, kb.ocr_confirm())
        else:
            items = [msg.OCR_MULTIPLE_ITEM.format(i=i + 1, formatted=IID(c).formatted())
                     for i, c in enumerate(result.candidates)]
            await reply(update, msg.OCR_MULTIPLE + "\n\n" + "\n".join(items), kb.ocr_pick(result.candidates))
        return

    text = {
        STATUS_NOT_FOUND: msg.OCR_NOT_FOUND_BLURRY if result.blurry else msg.OCR_NOT_FOUND,
        STATUS_INVALID_IMAGE: msg.OCR_INVALID_IMAGE,
        STATUS_TOO_SMALL: msg.OCR_TOO_SMALL,
        STATUS_TOO_LARGE: msg.OCR_TOO_LARGE.format(mb=max_bytes // (1024 * 1024)),
        STATUS_ENGINE_UNAVAILABLE: msg.OCR_ENGINE_UNAVAILABLE,
    }.get(result.status, msg.OCR_ERROR)
    await app.db.log_error(f"ocr_{result.status}", "", user_id)
    await reply(update, text)


async def unsupported_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update, context):
        return
    await reply(update, msg.UNSUPPORTED_MESSAGE)


# ---------------------------------------------------------------- callbacks
async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not await guard(update, context):
        return
    await query.answer()
    app = get_app(context)
    data = query.data
    is_admin = app.is_admin(update.effective_user.id)

    if data == kb.CB_MENU:
        context.user_data.pop(K_AWAITING, None)
        await reply(update, msg.MENU_HINT, kb.main_menu(is_admin))
    elif data == kb.CB_SEND_IID:
        context.user_data[K_AWAITING] = "iid"
        await reply(update, msg.ASK_IID)
    elif data == kb.CB_SEND_IMAGE:
        context.user_data[K_AWAITING] = "image"
        await reply(update, msg.ASK_IMAGE)
    elif data == kb.CB_STATUS:
        await reply(update, await build_user_status(update, context), kb.back_to_menu())
    elif data == kb.CB_HELP:
        await reply(update, msg.HELP, kb.back_to_menu())


async def ocr_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not await guard(update, context):
        return
    await query.answer()
    data = query.data
    pending = context.user_data.get(K_PENDING_OCR)

    async def clear_buttons():
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except TelegramError:
            pass

    if data == kb.CB_OCR_CANCEL:
        context.user_data.pop(K_PENDING_OCR, None)
        await clear_buttons()
        await reply(update, msg.CANCELLED)
        return
    if data == kb.CB_OCR_RETRY:
        context.user_data.pop(K_PENDING_OCR, None)
        context.user_data[K_AWAITING] = "image"
        await clear_buttons()
        await reply(update, msg.OCR_REJECTED_BY_USER)
        return

    if not pending or time.time() - pending["created"] > OCR_PENDING_TTL:
        context.user_data.pop(K_PENDING_OCR, None)
        await clear_buttons()
        await reply(update, msg.OCR_EXPIRED)
        return

    candidates = pending["candidates"]
    if data == kb.CB_OCR_CONFIRM:
        index = 0
    elif data.startswith(kb.CB_OCR_PICK):
        try:
            index = int(data[len(kb.CB_OCR_PICK):])
        except ValueError:
            return
    else:
        return
    if not 0 <= index < len(candidates):
        await reply(update, msg.OCR_EXPIRED)
        return

    context.user_data.pop(K_PENDING_OCR, None)
    await clear_buttons()
    try:
        iid = parse_iid(candidates[index])  # re-validate
    except IIDError as exc:
        await reply(update, invalid_text(exc))
        return
    await process_iid(update, context, iid, source="image")


# ------------------------------------------------------------------- errors
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Erro não tratado ao processar update", exc_info=context.error)
    try:
        app = get_app(context)
        user_id = update.effective_user.id if isinstance(update, Update) and update.effective_user else None
        await app.db.log_error("unhandled_exception", type(context.error).__name__, user_id)
    except Exception:  # pragma: no cover
        logger.exception("Falha ao registrar erro no banco")
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(msg.GENERIC_ERROR, parse_mode=HTML)
        except TelegramError:
            pass
