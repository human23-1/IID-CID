import logging

import pytest
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

from app.bot import build_app_context, build_application, register_handlers
from app.config import ConfigError, Settings
from app.context import BOT_DATA_KEY
from app.logging_setup import REDACTED, RedactingFilter, redact, register_secret
from tests.conftest import VALID_IID, VALID_IID_SPACED


class TestConfig:
    def test_defaults_are_demo(self):
        s = Settings.from_env({})
        assert s.is_demo and s.activation_provider == "mock"
        assert s.admin_ids == frozenset()
        assert not s.authorized_api_configured

    def test_production_defaults_to_authorized_api(self):
        s = Settings.from_env({"APP_ENV": "production"})
        assert s.is_production and s.activation_provider == "authorized_api"

    def test_parse_values(self):
        s = Settings.from_env({
            "ADMIN_IDS": " 1, 2;3 ", "RATE_LIMIT_REQUESTS": "9", "PROVIDER_TIMEOUT_SECONDS": "12.5",
            "AUTHORIZED_API_BASE_URL": "https://x", "AUTHORIZED_API_KEY": "k",
        })
        assert s.admin_ids == {1, 2, 3}
        assert s.rate_limit_requests == 9 and s.provider_timeout_seconds == 12.5
        assert s.authorized_api_configured

    @pytest.mark.parametrize("env", [
        {"APP_ENV": "qa"},
        {"ACTIVATION_PROVIDER": "scraper"},
        {"ADMIN_IDS": "abc"},
        {"RATE_LIMIT_REQUESTS": "0"},
        {"PROVIDER_TIMEOUT_SECONDS": "x"},
    ])
    def test_invalid_values(self, env):
        with pytest.raises(ConfigError):
            Settings.from_env(env)

    def test_runtime_validation(self):
        with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
            Settings.from_env({}).validate_for_runtime()
        with pytest.raises(ConfigError, match="HASH_SECRET"):
            Settings.from_env({"TELEGRAM_BOT_TOKEN": "1:abc"}).validate_for_runtime()
        Settings.from_env({"TELEGRAM_BOT_TOKEN": "1:abc", "HASH_SECRET": "x" * 32}).validate_for_runtime()


class TestRedaction:
    def test_token(self):
        token = "1234567890:AAH" + "x" * 32
        assert token not in redact(f"GET https://api.telegram.org/bot{token}/getMe")

    def test_iid_formats(self):
        assert VALID_IID not in redact(f"iid={VALID_IID}")
        out = redact(f"recebido {VALID_IID_SPACED} ok")
        assert "0123456 1234567" not in out and REDACTED in out
        dashed = VALID_IID_SPACED.replace(" ", "-")
        assert dashed not in redact(dashed)

    def test_api_key_and_registered_secret(self):
        assert "supersecretvalue" not in redact("Authorization: Bearer supersecretvalue")
        register_secret("my-registered-secret")
        assert "my-registered-secret" not in redact("value my-registered-secret here")

    def test_short_numbers_kept(self):
        assert redact("pedido 42 do usuário 123456789") == "pedido 42 do usuário 123456789"

    def test_filter_on_record(self):
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "iid %s", (VALID_IID,), None)
        RedactingFilter().filter(record)
        assert VALID_IID not in record.getMessage()


def test_build_application_registers_all_handlers(settings):
    application = build_application(settings, build_app_context(settings))
    try:
        handlers = application.handlers[0]
        commands = set()
        for h in handlers:
            if isinstance(h, CommandHandler):
                commands |= set(h.commands)
        assert {"start", "help", "status", "cancel", "admin", "stats", "users", "botstatus",
                "maintenance", "block", "unblock"} <= commands
        assert sum(isinstance(h, CallbackQueryHandler) for h in handlers) == 3
        assert sum(isinstance(h, MessageHandler) for h in handlers) == 4
        assert application.bot_data[BOT_DATA_KEY].settings is settings
        assert application.error_handlers
    finally:
        application.bot_data[BOT_DATA_KEY].db.close()


def test_register_handlers_is_idempotent_structure(settings):
    from telegram.ext import ApplicationBuilder
    application = ApplicationBuilder().token(settings.telegram_bot_token).build()
    register_handlers(application)
    assert len(application.handlers[0]) == 18
