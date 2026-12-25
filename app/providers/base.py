"""Provider interface and standardized response/error models.

The Telegram layer depends only on `ActivationProvider` and `ProviderResult`.
To plug in the client's authorized activation API, implement `ActivationProvider`
(see `authorized_api.py`) — no change to handlers is needed.
"""

from __future__ import annotations

import abc
import enum
from dataclasses import dataclass, field


class ProviderStatus(str, enum.Enum):
    SUCCESS = "success"
    REJECTED = "rejected"          # provider answered: IID not accepted (blocked key, invalid, etc.)
    FAILED = "failed"              # technical error (timeout, upstream error)
    UNAVAILABLE = "unavailable"    # no authorized provider configured / service offline


class ProviderErrorCode(str, enum.Enum):
    NOT_CONFIGURED = "not_configured"
    TIMEOUT = "timeout"
    UPSTREAM_ERROR = "upstream_error"
    INVALID_RESPONSE = "invalid_response"
    REJECTED_BY_PROVIDER = "rejected_by_provider"
    AUTH_FAILED = "auth_failed"
    RATE_LIMITED_UPSTREAM = "rate_limited_upstream"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProviderResult:
    status: ProviderStatus
    provider: str
    simulated: bool
    confirmation_id: str | None = None
    error_code: ProviderErrorCode | None = None
    message: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status is ProviderStatus.SUCCESS


class ProviderError(Exception):
    """Raised inside providers; converted to a ProviderResult by the service layer."""

    def __init__(self, code: ProviderErrorCode, message: str = "", retryable: bool = False):
        super().__init__(message or code.value)
        self.code = code
        self.retryable = retryable


class ActivationProvider(abc.ABC):
    """Interface every activation backend must implement."""

    #: short identifier stored in the database
    name: str = "base"
    #: True only for demonstration providers
    simulated: bool = False

    @abc.abstractmethod
    async def get_confirmation_id(self, iid_digits: str) -> ProviderResult:
        """Return a standardized result. May raise ProviderError or asyncio.TimeoutError."""

    async def health_check(self) -> bool:
        return True

    @property
    def available(self) -> bool:
        return True

    async def close(self) -> None:
        """Release resources (HTTP clients, etc.)."""
