"""Mock provider for local development and demonstrations.

NEVER returns a usable Confirmation ID: the payload contains letters and the word
SIMULADO, so it cannot be typed into any activation dialog.

Deterministic test scenarios (based on the IID's last group):
  * last group all zeros   -> simulated rejection
  * last group all nines   -> simulated technical failure
  * otherwise              -> simulated success
"""

from __future__ import annotations

import asyncio
import hashlib

from app.providers.base import (
    ActivationProvider,
    ProviderError,
    ProviderErrorCode,
    ProviderResult,
    ProviderStatus,
)

SIMULATED_PREFIX = "DEMO-SIMULADO"


class MockProvider(ActivationProvider):
    name = "mock"
    simulated = True

    def __init__(self, delay_seconds: float = 1.5):
        self.delay_seconds = delay_seconds
        self.calls = 0

    async def get_confirmation_id(self, iid_digits: str) -> ProviderResult:
        self.calls += 1
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)

        group_size = len(iid_digits) // 9 or 1
        last_group = iid_digits[-group_size:]

        if set(last_group) == {"0"}:
            return ProviderResult(
                status=ProviderStatus.REJECTED,
                provider=self.name,
                simulated=True,
                error_code=ProviderErrorCode.REJECTED_BY_PROVIDER,
                message="Rejeição simulada (cenário de teste).",
            )
        if set(last_group) == {"9"}:
            raise ProviderError(ProviderErrorCode.UPSTREAM_ERROR, "Falha técnica simulada (cenário de teste).")

        # Non-usable, clearly-labelled placeholder (letters + fixed marker).
        tag = hashlib.sha256(iid_digits.encode()).hexdigest()[:6].upper()
        fake = f"{SIMULATED_PREFIX}-{tag}-XXXXXX-XXXXXX-XXXXXX"
        return ProviderResult(
            status=ProviderStatus.SUCCESS,
            provider=self.name,
            simulated=True,
            confirmation_id=fake,
            message="Resultado simulado para demonstração. Não é um código de confirmação válido.",
        )
