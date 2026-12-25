"""Template for the client's AUTHORIZED activation API.

STATUS: PENDING — the client has not yet provided the API documentation or credentials.

The HTTP request/response contract below is a PLACEHOLDER. When the documentation arrives,
adjust only `_build_request` and `_parse_response` (and the auth headers). Timeouts,
error mapping and the standardized `ProviderResult` are already handled.

This module must only ever talk to an endpoint that the client is authorized to use.
It must not scrape or automate Microsoft web pages, solve CAPTCHAs, or bypass licensing controls.
"""

from __future__ import annotations

import logging

import httpx

from app.logging_setup import register_secret
from app.providers.base import (
    ActivationProvider,
    ProviderError,
    ProviderErrorCode,
    ProviderResult,
    ProviderStatus,
)

logger = logging.getLogger(__name__)

# PLACEHOLDER path — replace with the documented endpoint.
CONFIRMATION_PATH = "/v1/confirmation-ids"

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def is_localhost_url(url: str) -> bool:
    try:
        return httpx.URL(url).host in _LOCAL_HOSTS
    except Exception:
        return False


class AuthorizedApiProvider(ActivationProvider):
    name = "authorized_api"
    simulated = False

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 30.0,
        client_id: str = "",
        client_secret: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        allow_insecure_localhost: bool = False,
    ):
        if not base_url or not api_key:
            raise ProviderError(ProviderErrorCode.NOT_CONFIGURED, "URL base ou chave da API autorizada ausente.")
        if not base_url.lower().startswith("https://"):
            if not (allow_insecure_localhost and is_localhost_url(base_url)):
                raise ProviderError(ProviderErrorCode.NOT_CONFIGURED, "A URL da API autorizada deve usar HTTPS.")
        register_secret(api_key)
        register_secret(client_secret)
        self.base_url = base_url.rstrip("/")
        self.client_id = client_id
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_seconds),
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            transport=transport,
        )

    # --- contract placeholders -------------------------------------------------
    def _build_request(self, iid_digits: str) -> dict:
        body = {"installation_id": iid_digits}
        if self.client_id:
            body["client_id"] = self.client_id
        return body

    def _parse_response(self, data: dict) -> ProviderResult:
        status = str(data.get("status", "")).lower()
        # A test/sandbox API may flag its answers as simulated; they are then shown as such.
        simulated = data.get("simulated") is True
        if status == "success" and data.get("confirmation_id"):
            return ProviderResult(
                status=ProviderStatus.SUCCESS,
                provider=self.name,
                simulated=simulated,
                confirmation_id=str(data["confirmation_id"]),
            )
        if status in {"rejected", "blocked", "invalid"}:
            return ProviderResult(
                status=ProviderStatus.REJECTED,
                provider=self.name,
                simulated=simulated,
                error_code=ProviderErrorCode.REJECTED_BY_PROVIDER,
                message=str(data.get("message", ""))[:200],
            )
        raise ProviderError(ProviderErrorCode.INVALID_RESPONSE, "Resposta inesperada do provedor.")

    # --- generic transport/error handling --------------------------------------
    async def get_confirmation_id(self, iid_digits: str) -> ProviderResult:
        try:
            response = await self._client.post(CONFIRMATION_PATH, json=self._build_request(iid_digits))
        except httpx.TimeoutException as exc:
            raise ProviderError(ProviderErrorCode.TIMEOUT, "Tempo limite excedido.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ProviderErrorCode.UPSTREAM_ERROR, "Erro de conexão com o provedor.", retryable=True) from exc

        if response.status_code in (401, 403):
            raise ProviderError(ProviderErrorCode.AUTH_FAILED, "Credenciais da API recusadas.")
        if response.status_code == 429:
            raise ProviderError(ProviderErrorCode.RATE_LIMITED_UPSTREAM, "Limite do provedor atingido.", retryable=True)
        if response.status_code >= 500:
            raise ProviderError(ProviderErrorCode.UPSTREAM_ERROR, f"Provedor respondeu {response.status_code}.", retryable=True)
        if response.status_code >= 400 and response.status_code != 422:
            raise ProviderError(ProviderErrorCode.UPSTREAM_ERROR, f"Provedor respondeu {response.status_code}.")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(ProviderErrorCode.INVALID_RESPONSE, "Resposta não é JSON.") from exc
        if not isinstance(data, dict):
            raise ProviderError(ProviderErrorCode.INVALID_RESPONSE, "Formato de resposta inválido.")
        return self._parse_response(data)

    async def health_check(self) -> bool:
        try:
            response = await self._client.get("/health", timeout=5)
            return response.status_code < 500
        except httpx.HTTPError:
            return False

    async def close(self) -> None:
        await self._client.aclose()
