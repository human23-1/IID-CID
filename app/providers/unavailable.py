"""Provider used in production when no authorized API is configured."""

from __future__ import annotations

from app.providers.base import ActivationProvider, ProviderErrorCode, ProviderResult, ProviderStatus


class UnavailableProvider(ActivationProvider):
    name = "unavailable"
    simulated = False

    def __init__(self, reason: str = "Nenhum provedor autorizado configurado."):
        self.reason = reason

    @property
    def available(self) -> bool:
        return False

    async def health_check(self) -> bool:
        return False

    async def get_confirmation_id(self, iid_digits: str) -> ProviderResult:
        return ProviderResult(
            status=ProviderStatus.UNAVAILABLE,
            provider=self.name,
            simulated=False,
            error_code=ProviderErrorCode.NOT_CONFIGURED,
            message=self.reason,
        )
