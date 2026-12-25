"""Business logic between Telegram handlers and the activation provider.

Responsibilities: rate limiting, duplicate-request prevention, provider timeout,
standardized error mapping, persistence of (masked) request history.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import time
from dataclasses import dataclass

from app.config import Settings
from app.db import Database
from app.iid import IID, hash_iid
from app.providers.base import (
    ActivationProvider,
    ProviderError,
    ProviderErrorCode,
    ProviderResult,
    ProviderStatus,
)
from app.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


class OutcomeKind(str, enum.Enum):
    COMPLETED = "completed"
    RATE_LIMITED = "rate_limited"
    USER_BUSY = "user_busy"
    DUPLICATE = "duplicate"
    SHUTTING_DOWN = "shutting_down"


@dataclass
class Outcome:
    kind: OutcomeKind
    result: ProviderResult | None = None
    request_id: int | None = None
    retry_after: float = 0.0


class RequestService:
    def __init__(self, settings: Settings, db: Database, provider: ActivationProvider,
                 rate_limiter: RateLimiter | None = None, max_concurrent: int = 20):
        self.settings = settings
        self.db = db
        self.provider = provider
        self.rate_limiter = rate_limiter or RateLimiter(
            settings.rate_limit_requests, settings.rate_limit_window_seconds
        )
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._inflight_users: set[int] = set()
        self._inflight_hashes: set[str] = set()
        self._active = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._closing = False
        self.started_at = time.time()

    # ------------------------------------------------------------------ status
    @property
    def active_requests(self) -> int:
        return self._active

    def is_user_busy(self, user_id: int) -> bool:
        return user_id in self._inflight_users

    # ------------------------------------------------------------------ submit
    async def submit(self, user_id: int, iid: IID, source: str) -> Outcome:
        if self._closing:
            return Outcome(OutcomeKind.SHUTTING_DOWN)

        iid_hash = hash_iid(iid.digits, self.settings.hash_secret)

        # Check-and-reserve is synchronous (no await) => atomic within the event loop.
        if user_id in self._inflight_users:
            return Outcome(OutcomeKind.USER_BUSY)
        if iid_hash in self._inflight_hashes:
            return Outcome(OutcomeKind.DUPLICATE)
        retry_after = self.rate_limiter.check(user_id)
        if retry_after > 0:
            return Outcome(OutcomeKind.RATE_LIMITED, retry_after=retry_after)

        self._inflight_users.add(user_id)
        self._inflight_hashes.add(iid_hash)
        self._active += 1
        self._idle.clear()
        try:
            return await self._process(user_id, iid, iid_hash, source)
        finally:
            self._inflight_users.discard(user_id)
            self._inflight_hashes.discard(iid_hash)
            self._active -= 1
            if self._active == 0:
                self._idle.set()

    async def _process(self, user_id: int, iid: IID, iid_hash: str, source: str) -> Outcome:
        request_id = await self.db.create_request(
            user_id=user_id,
            iid_hash=iid_hash,
            iid_masked=iid.masked(),
            source=source,
            provider=self.provider.name,
            environment=self.settings.app_env,
            simulated=self.provider.simulated,
        )
        started = time.monotonic()
        result = await self._call_provider(iid)
        duration_ms = int((time.monotonic() - started) * 1000)

        error_code = result.error_code.value if result.error_code else None
        await self.db.finish_request(request_id, result.status.value, error_code, duration_ms,
                                     simulated=result.simulated or self.provider.simulated)
        if result.status in (ProviderStatus.FAILED, ProviderStatus.UNAVAILABLE):
            await self.db.log_error(error_code or "unknown", result.message, user_id, request_id)
        logger.info("Pedido %s usuário %s: %s (%s ms, provedor=%s)",
                    request_id, user_id, result.status.value, duration_ms, result.provider)
        return Outcome(OutcomeKind.COMPLETED, result=result, request_id=request_id)

    async def _call_provider(self, iid: IID) -> ProviderResult:
        name = self.provider.name
        simulated = self.provider.simulated
        try:
            async with self._semaphore:
                return await asyncio.wait_for(
                    self.provider.get_confirmation_id(iid.digits),
                    timeout=self.settings.provider_timeout_seconds,
                )
        except asyncio.TimeoutError:
            return ProviderResult(ProviderStatus.FAILED, name, simulated,
                                  error_code=ProviderErrorCode.TIMEOUT, message="Tempo limite excedido.")
        except ProviderError as exc:
            status = ProviderStatus.UNAVAILABLE if exc.code is ProviderErrorCode.NOT_CONFIGURED else ProviderStatus.FAILED
            return ProviderResult(status, name, simulated, error_code=exc.code, message=str(exc))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # unexpected bug in provider
            logger.exception("Erro inesperado no provedor %s", name)
            return ProviderResult(ProviderStatus.FAILED, name, simulated,
                                  error_code=ProviderErrorCode.UNKNOWN, message=type(exc).__name__)

    # ---------------------------------------------------------------- shutdown
    async def shutdown(self, timeout: float = 20.0) -> None:
        """Stop accepting new requests and wait for in-flight ones to finish."""
        self._closing = True
        if self._active:
            logger.info("Aguardando %s pedido(s) em andamento...", self._active)
            try:
                await asyncio.wait_for(self._idle.wait(), timeout)
            except asyncio.TimeoutError:
                logger.warning("Encerrando com %s pedido(s) ainda em andamento.", self._active)
        await self.provider.close()
