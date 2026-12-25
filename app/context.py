"""Shared runtime objects, stored in `application.bot_data["app"]`."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.config import Settings
from app.db import Database
from app.ocr import OCREngine
from app.rate_limit import RateLimiter
from app.service import RequestService

BOT_DATA_KEY = "app"


@dataclass
class AppContext:
    settings: Settings
    db: Database
    service: RequestService
    ocr_engine: OCREngine | None
    ocr_limiter: RateLimiter
    ocr_semaphore: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(2))

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.settings.admin_ids

    async def service_state(self) -> str:
        if await self.db.is_maintenance():
            return "maintenance"
        if self.settings.is_demo:
            return "demo"
        if not self.service.provider.available:
            return "unavailable"
        return "staging" if self.settings.is_staging else "online"


def get_app(context) -> AppContext:
    return context.bot_data[BOT_DATA_KEY]
