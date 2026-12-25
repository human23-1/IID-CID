import asyncio
import re
from dataclasses import replace

import httpx
import pytest

from app.providers.authorized_api import CONFIRMATION_PATH, AuthorizedApiProvider
from app.providers.base import ProviderError, ProviderErrorCode, ProviderStatus
from app.providers.factory import build_provider
from app.providers.mock import SIMULATED_PREFIX, MockProvider
from app.providers.unavailable import UnavailableProvider
from tests.conftest import FAIL_IID, REJECT_IID, VALID_IID, production_settings


class TestMockProvider:
    async def test_success_is_clearly_simulated_and_unusable(self):
        result = await MockProvider(delay_seconds=0).get_confirmation_id(VALID_IID)
        assert result.status is ProviderStatus.SUCCESS
        assert result.simulated is True
        cid = result.confirmation_id
        assert cid.startswith(SIMULATED_PREFIX)
        assert re.search(r"[A-Z]", cid.replace(SIMULATED_PREFIX, "")), "must contain letters"
        # A real CID is 48 digits; the simulated value has far fewer digits.
        assert sum(c.isdigit() for c in cid) < 20
        assert "simulado" in result.message.lower()

    async def test_deterministic(self):
        p = MockProvider(delay_seconds=0)
        assert (await p.get_confirmation_id(VALID_IID)).confirmation_id == \
               (await p.get_confirmation_id(VALID_IID)).confirmation_id

    async def test_rejection_scenario(self):
        result = await MockProvider(delay_seconds=0).get_confirmation_id(REJECT_IID)
        assert result.status is ProviderStatus.REJECTED
        assert result.confirmation_id is None
        assert result.simulated

    async def test_failure_scenario_raises_provider_error(self):
        with pytest.raises(ProviderError) as exc:
            await MockProvider(delay_seconds=0).get_confirmation_id(FAIL_IID)
        assert exc.value.code is ProviderErrorCode.UPSTREAM_ERROR

    async def test_delay(self):
        p = MockProvider(delay_seconds=0.05)
        loop = asyncio.get_running_loop()
        t = loop.time()
        await p.get_confirmation_id(VALID_IID)
        assert loop.time() - t >= 0.04


async def test_unavailable_provider():
    p = UnavailableProvider()
    result = await p.get_confirmation_id(VALID_IID)
    assert result.status is ProviderStatus.UNAVAILABLE
    assert result.error_code is ProviderErrorCode.NOT_CONFIGURED
    assert not p.available and not await p.health_check()


class TestFactory:
    def test_demo_uses_mock(self, settings):
        assert isinstance(build_provider(settings), MockProvider)

    def test_demo_never_uses_real_api(self, settings):
        s = replace(settings, activation_provider="authorized_api",
                    authorized_api_base_url="https://api.example.com", authorized_api_key="k" * 20)
        assert isinstance(build_provider(s), MockProvider)

    def test_production_without_config_is_unavailable(self, settings):
        assert isinstance(build_provider(production_settings(settings)), UnavailableProvider)

    def test_production_refuses_mock(self, settings):
        s = replace(production_settings(settings), activation_provider="mock")
        assert isinstance(build_provider(s), UnavailableProvider)

    def test_production_provider_none(self, settings):
        s = replace(production_settings(settings), activation_provider="none")
        assert isinstance(build_provider(s), UnavailableProvider)

    def test_production_with_http_url_is_rejected(self, settings):
        s = production_settings(settings, authorized_api_base_url="http://insecure.example.com",
                                authorized_api_key="k" * 20)
        assert isinstance(build_provider(s), UnavailableProvider)

    async def test_production_configured(self, settings):
        s = production_settings(settings, authorized_api_base_url="https://api.example.com",
                                authorized_api_key="k" * 20)
        provider = build_provider(s)
        assert isinstance(provider, AuthorizedApiProvider)
        await provider.close()


def _api(handler) -> AuthorizedApiProvider:
    return AuthorizedApiProvider("https://api.example.com", "secret-key-123456", timeout_seconds=2,
                                 transport=httpx.MockTransport(handler))


class TestAuthorizedApiTemplate:
    async def test_success_and_request_shape(self):
        seen = {}

        def handler(request: httpx.Request):
            seen["path"] = request.url.path
            seen["auth"] = request.headers["Authorization"]
            seen["body"] = request.content
            return httpx.Response(200, json={"status": "success", "confirmation_id": "TESTE-NAO-REAL"})

        p = _api(handler)
        result = await p.get_confirmation_id(VALID_IID)
        await p.close()
        assert result.status is ProviderStatus.SUCCESS and result.confirmation_id == "TESTE-NAO-REAL"
        assert not result.simulated
        assert seen["path"] == CONFIRMATION_PATH
        assert seen["auth"] == "Bearer secret-key-123456"
        assert VALID_IID.encode() in seen["body"]

    async def test_rejected(self):
        p = _api(lambda r: httpx.Response(200, json={"status": "rejected", "message": "blocked"}))
        result = await p.get_confirmation_id(VALID_IID)
        assert result.status is ProviderStatus.REJECTED

    @pytest.mark.parametrize("status,code", [
        (401, ProviderErrorCode.AUTH_FAILED),
        (403, ProviderErrorCode.AUTH_FAILED),
        (429, ProviderErrorCode.RATE_LIMITED_UPSTREAM),
        (500, ProviderErrorCode.UPSTREAM_ERROR),
        (503, ProviderErrorCode.UPSTREAM_ERROR),
        (404, ProviderErrorCode.UPSTREAM_ERROR),
    ])
    async def test_http_errors(self, status, code):
        p = _api(lambda r: httpx.Response(status))
        with pytest.raises(ProviderError) as exc:
            await p.get_confirmation_id(VALID_IID)
        assert exc.value.code is code

    async def test_timeout(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)

        with pytest.raises(ProviderError) as exc:
            await _api(handler).get_confirmation_id(VALID_IID)
        assert exc.value.code is ProviderErrorCode.TIMEOUT and exc.value.retryable

    async def test_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("down", request=request)

        with pytest.raises(ProviderError) as exc:
            await _api(handler).get_confirmation_id(VALID_IID)
        assert exc.value.code is ProviderErrorCode.UPSTREAM_ERROR

    @pytest.mark.parametrize("response", [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[1, 2]),
        httpx.Response(200, json={"status": "weird"}),
    ])
    async def test_invalid_responses(self, response):
        with pytest.raises(ProviderError) as exc:
            await _api(lambda r: response).get_confirmation_id(VALID_IID)
        assert exc.value.code is ProviderErrorCode.INVALID_RESPONSE

    def test_missing_config(self):
        with pytest.raises(ProviderError) as exc:
            AuthorizedApiProvider("", "")
        assert exc.value.code is ProviderErrorCode.NOT_CONFIGURED
