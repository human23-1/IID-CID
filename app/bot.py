"""Application wiring and entry point (long polling)."""

from __future__ import annotations

import logging

from telegram import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, Update
from telegram.error import InvalidToken, NetworkError, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from app import admin, handlers
from app.config import ConfigError, Settings, load_settings
from app.context import BOT_DATA_KEY, AppContext
from app.db import Database
from app.logging_setup import register_secret, setup_logging
from app.ocr import OCRUnavailable, TesseractEngine
from app.providers import build_provider
from app.rate_limit import RateLimiter
from app.service import RequestService

logger = logging.getLogger(__name__)

USER_COMMANDS = [
    BotCommand("start", "Menu principal"),
    BotCommand("help", "Como usar o bot"),
    BotCommand("status", "Seus pedidos e situação do serviço"),
    BotCommand("cancel", "Cancelar operação em andamento"),
]
ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand("admin", "Painel administrativo"),
    BotCommand("stats", "Estatísticas"),
    BotCommand("users", "Usuários cadastrados"),
    BotCommand("botstatus", "Status técnico"),
    BotCommand("maintenance", "Modo manutenção on/off"),
    BotCommand("block", "Bloquear usuário"),
    BotCommand("unblock", "Desbloquear usuário"),
]


def build_ocr_engine(settings: Settings):
    try:
        engine = TesseractEngine(settings.tesseract_cmd)
    except OCRUnavailable:
        logger.warning("OCR desativado: pytesseract não está instalado.")
        return None
    if not engine.available():
        logger.warning("Tesseract não encontrado: o envio de imagens responderá que o OCR está indisponível.")
    return engine


def build_app_context(settings: Settings, ocr_engine=None, provider=None) -> AppContext:
    db = Database(settings.database_path)
    provider = provider or build_provider(settings)
    service = RequestService(settings, db, provider)
    return AppContext(
        settings=settings,
        db=db,
        service=service,
        ocr_engine=ocr_engine,
        ocr_limiter=RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds),
    )


def register_handlers(application: Application) -> None:
    # Admin commands first
    application.add_handler(CommandHandler("admin", admin.admin_command))
    application.add_handler(CommandHandler("stats", admin.stats_command))
    application.add_handler(CommandHandler("users", admin.users_command))
    application.add_handler(CommandHandler("botstatus", admin.botstatus_command))
    application.add_handler(CommandHandler("maintenance", admin.maintenance_command))
    application.add_handler(CommandHandler("block", admin.block_command))
    application.add_handler(CommandHandler("unblock", admin.unblock_command))

    # User commands
    application.add_handler(CommandHandler("start", handlers.start_command))
    application.add_handler(CommandHandler(["help", "ajuda"], handlers.help_command))
    application.add_handler(CommandHandler("status", handlers.status_command))
    application.add_handler(CommandHandler(["cancel", "cancelar"], handlers.cancel_command))

    # Callbacks
    application.add_handler(CallbackQueryHandler(admin.admin_callback, pattern=r"^admin:"))
    application.add_handler(CallbackQueryHandler(handlers.ocr_callback, pattern=r"^ocr:"))
    application.add_handler(CallbackQueryHandler(handlers.menu_callback, pattern=r"^menu:"))

    # Messages (private chats only)
    private = filters.ChatType.PRIVATE
    application.add_handler(MessageHandler(private & filters.COMMAND, handlers.unknown_command))
    application.add_handler(MessageHandler(private & (filters.PHOTO | filters.Document.IMAGE), handlers.image_message))
    application.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, handlers.text_message))
    application.add_handler(MessageHandler(private & ~filters.StatusUpdate.ALL, handlers.unsupported_message))

    application.add_error_handler(handlers.error_handler)


async def _post_init(application: Application) -> None:
    app: AppContext = application.bot_data[BOT_DATA_KEY]
    me = await application.bot.get_me()
    logger.info("Conectado ao Telegram como @%s (id %s). Ambiente: %s, provedor: %s",
                me.username, me.id, app.settings.app_env, app.service.provider.name)
    try:
        await application.bot.set_my_commands(USER_COMMANDS, scope=BotCommandScopeDefault())
        for admin_id in app.settings.admin_ids:
            try:
                await application.bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(admin_id))
            except TelegramError:
                logger.info("Admin %s ainda não iniciou conversa com o bot; menu de admin não configurado.", admin_id)
    except TelegramError as exc:
        logger.warning("Não foi possível configurar o menu de comandos: %s", exc)


async def _post_shutdown(application: Application) -> None:
    app: AppContext = application.bot_data[BOT_DATA_KEY]
    logger.info("Encerrando: aguardando pedidos em andamento...")
    await app.service.shutdown()
    app.db.close()
    logger.info("Encerrado com segurança.")


def build_application(settings: Settings, app_context: AppContext | None = None) -> Application:
    app_context = app_context or build_app_context(settings, ocr_engine=build_ocr_engine(settings))
    application = (
        ApplicationBuilder()
        .token(settings.telegram_bot_token)
        .concurrent_updates(True)          # multiple users processed in parallel
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)
        .build()
    )
    application.bot_data[BOT_DATA_KEY] = app_context
    register_handlers(application)
    return application


def main() -> int:
    try:
        settings = load_settings()
        setup_logging(settings.log_level)
        register_secret(settings.telegram_bot_token)
        settings.validate_for_runtime()
    except ConfigError as exc:
        setup_logging("INFO")
        logger.error("Configuração inválida: %s", exc)
        return 2

    if not settings.admin_ids:
        logger.warning("ADMIN_IDS vazio: nenhum comando administrativo estará disponível.")
    if settings.is_production and not settings.authorized_api_configured:
        logger.warning("PRODUÇÃO sem API autorizada: usuários receberão 'serviço indisponível'.")

    application = build_application(settings)
    # run_polling handles SIGINT/SIGTERM and performs a graceful shutdown.
    # Pending updates are kept (messages sent while the bot was offline are answered);
    # Telegram's update offset guarantees each update is delivered once.
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except InvalidToken:
        logger.error("O Telegram recusou o TELEGRAM_BOT_TOKEN. Gere/copie o token correto no @BotFather.")
        return 1
    except NetworkError as exc:
        logger.error("Não foi possível conectar ao Telegram: %s", exc)
        return 1
    return 0
