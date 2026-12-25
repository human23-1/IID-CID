"""Select the provider according to environment, enforcing demo/production separation."""

from __future__ import annotations

import logging

from app.config import PROVIDER_AUTHORIZED_API, PROVIDER_MOCK, Settings
from app.providers.authorized_api import AuthorizedApiProvider
from app.providers.base import ActivationProvider, ProviderError
from app.providers.mock import MockProvider
from app.providers.unavailable import UnavailableProvider

logger = logging.getLogger(__name__)


def build_provider(settings: Settings) -> ActivationProvider:
    if settings.is_demo:
        # Demo never talks to a real backend, whatever ACTIVATION_PROVIDER says.
        if settings.activation_provider != PROVIDER_MOCK:
            logger.warning("APP_ENV=demo: ignorando ACTIVATION_PROVIDER=%s e usando o provedor simulado.",
                           settings.activation_provider)
        return MockProvider(delay_seconds=settings.mock_delay_seconds)

    # Staging and production both use the real HTTP provider code.
    env_label = "staging" if settings.is_staging else "produção"
    if settings.activation_provider == PROVIDER_MOCK:
        logger.error("ACTIVATION_PROVIDER=mock não é permitido em %s (use APP_ENV=demo). Serviço indisponível.",
                     env_label)
        return UnavailableProvider("Provedor simulado interno só é permitido em APP_ENV=demo.")

    if settings.activation_provider == PROVIDER_AUTHORIZED_API:
        if not settings.authorized_api_configured:
            logger.warning("%s sem API configurada: consultas retornarão 'serviço indisponível'.", env_label)
            return UnavailableProvider()
        try:
            return AuthorizedApiProvider(
                base_url=settings.authorized_api_base_url,
                api_key=settings.authorized_api_key,
                timeout_seconds=settings.provider_timeout_seconds,
                client_id=settings.authorized_api_client_id,
                client_secret=settings.authorized_api_client_secret,
                # Plain HTTP is accepted only for a local test API, and only in staging.
                allow_insecure_localhost=settings.is_staging,
            )
        except ProviderError as exc:
            logger.error("Configuração da API autorizada inválida: %s", exc)
            return UnavailableProvider(str(exc))

    return UnavailableProvider()
