"""Integration: the bot's real HTTP provider against the local mock API server (real sockets)."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import handlers
from app import messages as msg
from app.config import Settings
from app.iid import parse_iid
from app.providers.authorized_api import AuthorizedApiProvider, is_localhost_url
from app.providers.base import ProviderError, ProviderErrorCode, ProviderStatus
from app.providers.factory import build_provider
from app.providers.unavailable import UnavailableProvider
from app.service import OutcomeKind, RequestService
from tests.conftest import USER_ID, VALID_IID, make_app_context, make_context, make_update

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import mock_api_server  # noqa: E402

API_KEY = "integration-test-key"
BASE = VALID_IID[:56]  # first 8 groups


@pytest.fixture(scope="module")
def mock_api():
    server, _ = mock_api_server.start_in_thread(port=0, api_key=API_KEY, slow_seconds=1.0, quiet=True)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def staging(settings, mock_api) -> Settings:
    return replace(settings, app_env="staging", activation_provider="authorized_api",
                   authorized_api_base_url=mock_api, authorized_api_key=API_KEY, provider_timeout_seconds=5)


@pytest.fixture
async def provider(staging):
    p = build_provider(staging)
    assert isinstance(p, AuthorizedApiProvider)
    yield p
    await p.close()


async def test_success_is_flagged_simulated(provider):
    result = await provider.get_confirmation_id(VALID_IID)
    assert result.status is ProviderStatus.SUCCESS
    assert result.simulated is True
    assert result.confirmation_id.startswith(mock_api_server.SIMULATED_PREFIX)
    assert await provider.health_check()


async def test_rejection(provider):
    result = await provider.get_confirmation_id(BASE + "0000000")
    assert result.status is ProviderStatus.REJECTED and result.simulated


@pytest.mark.parametrize("last,code", [
    ("9999999", ProviderErrorCode.UPSTREAM_ERROR),
    ("7777777", ProviderErrorCode.RATE_LIMITED_UPSTREAM),
    ("6666666", ProviderErrorCode.INVALID_RESPONSE),
])
async def test_error_scenarios(provider, last, code):
    with pytest.raises(ProviderError) as exc:
        await provider.get_confirmation_id(BASE + last)
    assert exc.value.code is code


async def test_wrong_api_key(staging):
    p = build_provider(replace(staging, authorized_api_key="wrong-key-123"))
    with pytest.raises(ProviderError) as exc:
        await p.get_confirmation_id(VALID_IID)
    assert exc.value.code is ProviderErrorCode.AUTH_FAILED
    await p.close()


async def test_server_down(staging):
    p = build_provider(replace(staging, authorized_api_base_url="http://127.0.0.1:1"))
    with pytest.raises(ProviderError) as exc:
        await p.get_confirmation_id(VALID_IID)
    assert exc.value.code is ProviderErrorCode.UPSTREAM_ERROR
    assert not await p.health_check()
    await p.close()


async def test_service_timeout_and_db_records(staging, db):
    await db.upsert_user(USER_ID)
    p = build_provider(replace(staging, provider_timeout_seconds=0.3))
    service = RequestService(replace(staging, provider_timeout_seconds=0.3), db, p)
    outcome = await service.submit(USER_ID, parse_iid(BASE + "8888888"), "text")
    assert outcome.kind is OutcomeKind.COMPLETED
    assert outcome.result.status is ProviderStatus.FAILED
    assert outcome.result.error_code in (ProviderErrorCode.TIMEOUT,)
    ok = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    row = await db.get_request(ok.request_id)
    assert row["status"] == "success" and row["simulated"] == 1 and row["environment"] == "staging"
    assert row["provider"] == "authorized_api"
    await p.close()


async def test_full_handler_flow_in_staging(staging, db, chat):
    ctx = make_app_context(staging, db, provider=build_provider(staging))
    context = make_context(ctx)
    await handlers.start_command(make_update(chat), context)
    assert "Ambiente de teste" in chat.last["text"]
    await handlers.text_message(make_update(chat, text=VALID_IID), context)
    assert "Resultado simulado" in chat.last["text"]
    assert mock_api_server.SIMULATED_PREFIX in chat.last["text"]
    await handlers.text_message(make_update(chat, text=BASE + "9999999"), context)
    assert chat.last["text"] == msg.RESULT_FAILED
    await handlers.status_command(make_update(chat), context)
    assert msg.STATUS_SERVICE["staging"] in chat.last["text"]
    await ctx.service.provider.close()


class TestHttpSafetyRules:
    def test_localhost_detection(self):
        assert is_localhost_url("http://127.0.0.1:8765")
        assert is_localhost_url("http://localhost:8765/x")
        assert not is_localhost_url("http://example.com")
        assert not is_localhost_url("http://127.0.0.1.evil.com")

    def test_http_localhost_refused_in_production(self, staging):
        assert isinstance(build_provider(replace(staging, app_env="production")), UnavailableProvider)

    def test_http_remote_refused_in_staging(self, staging):
        s = replace(staging, authorized_api_base_url="http://example.com")
        assert isinstance(build_provider(s), UnavailableProvider)

    def test_internal_mock_refused_in_staging(self, staging):
        assert isinstance(build_provider(replace(staging, activation_provider="mock")), UnavailableProvider)

    def test_staging_env_parses(self):
        s = Settings.from_env({"APP_ENV": "staging"})
        assert s.is_staging and s.activation_provider == "authorized_api"
