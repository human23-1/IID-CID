"""Connectivity check: validates TELEGRAM_BOT_TOKEN against the Telegram API (getMe).

Usage:  python scripts/check_telegram.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import Bot  # noqa: E402
from telegram.error import InvalidToken, TelegramError  # noqa: E402

from app.config import load_settings  # noqa: E402


async def main() -> int:
    settings = load_settings()
    if not settings.telegram_bot_token:
        print("ERRO: TELEGRAM_BOT_TOKEN não configurado no .env")
        return 2
    try:
        async with Bot(settings.telegram_bot_token) as bot:
            me = await bot.get_me()
    except InvalidToken:
        print("ERRO: token recusado pelo Telegram (verifique no BotFather).")
        return 1
    except TelegramError as exc:
        print(f"ERRO ao conectar ao Telegram: {exc}")
        return 1
    print(f"OK: conectado como @{me.username} (id {me.id})")
    print(f"Ambiente: {settings.app_env} | Admins configurados: {len(settings.admin_ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
