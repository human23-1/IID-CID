"""Application configuration loaded exclusively from environment variables.

No credential is ever hardcoded. See `.env.example` for the full list.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ENV_DEMO = "demo"            # built-in mock provider, no network
ENV_STAGING = "staging"      # real HTTP provider code against a TEST API (e.g. local mock API)
ENV_PRODUCTION = "production"
VALID_ENVIRONMENTS = {ENV_DEMO, ENV_STAGING, ENV_PRODUCTION}

PROVIDER_MOCK = "mock"
PROVIDER_AUTHORIZED_API = "authorized_api"
PROVIDER_NONE = "none"
VALID_PROVIDERS = {PROVIDER_MOCK, PROVIDER_AUTHORIZED_API, PROVIDER_NONE}


class ConfigError(ValueError):
    """Raised when the configuration is invalid."""


def _get_bool(env: dict, key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "sim"}


def _get_int(env: dict, key: str, default: int, minimum: int | None = None) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{key} deve ser um número inteiro") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{key} deve ser >= {minimum}")
    return value


def _get_float(env: dict, key: str, default: float, minimum: float | None = None) -> float:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{key} deve ser um número") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{key} deve ser >= {minimum}")
    return value


def _parse_admin_ids(raw: str | None) -> frozenset[int]:
    if not raw:
        return frozenset()
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError as exc:
            raise ConfigError(f"ADMIN_IDS contém um valor inválido: {part!r}") from exc
    return frozenset(ids)


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str = ""
    admin_ids: frozenset[int] = field(default_factory=frozenset)

    app_env: str = ENV_DEMO
    activation_provider: str = PROVIDER_MOCK

    database_path: str = "data/bot.sqlite3"
    hash_secret: str = ""

    log_level: str = "INFO"

    rate_limit_requests: int = 5
    rate_limit_window_seconds: int = 60

    provider_timeout_seconds: float = 30.0

    # Mock provider (demonstração)
    mock_delay_seconds: float = 1.5

    # Futuro provedor autorizado (placeholders — preencher quando o cliente fornecer)
    authorized_api_base_url: str = ""
    authorized_api_key: str = ""
    authorized_api_client_id: str = ""
    authorized_api_client_secret: str = ""

    # OCR
    tesseract_cmd: str = ""
    max_image_bytes: int = 10 * 1024 * 1024

    @property
    def is_demo(self) -> bool:
        return self.app_env == ENV_DEMO

    @property
    def is_staging(self) -> bool:
        return self.app_env == ENV_STAGING

    @property
    def is_production(self) -> bool:
        return self.app_env == ENV_PRODUCTION

    @property
    def authorized_api_configured(self) -> bool:
        return bool(self.authorized_api_base_url and self.authorized_api_key)

    def validate_for_runtime(self) -> None:
        """Validation required only to actually start the bot."""
        if not self.telegram_bot_token:
            raise ConfigError(
                "TELEGRAM_BOT_TOKEN não configurado. Copie .env.example para .env e informe o token do BotFather."
            )
        if ":" not in self.telegram_bot_token:
            raise ConfigError("TELEGRAM_BOT_TOKEN parece inválido (formato esperado: 123456:ABC...).")
        if not self.hash_secret or len(self.hash_secret) < 16:
            raise ConfigError("HASH_SECRET deve ter pelo menos 16 caracteres aleatórios.")

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Settings":
        env = dict(os.environ if env is None else env)

        app_env = (env.get("APP_ENV") or ENV_DEMO).strip().lower()
        if app_env not in VALID_ENVIRONMENTS:
            raise ConfigError(f"APP_ENV deve ser um de {sorted(VALID_ENVIRONMENTS)}")

        default_provider = PROVIDER_MOCK if app_env == ENV_DEMO else PROVIDER_AUTHORIZED_API
        provider = (env.get("ACTIVATION_PROVIDER") or default_provider).strip().lower()
        if provider not in VALID_PROVIDERS:
            raise ConfigError(f"ACTIVATION_PROVIDER deve ser um de {sorted(VALID_PROVIDERS)}")

        return cls(
            telegram_bot_token=(env.get("TELEGRAM_BOT_TOKEN") or "").strip(),
            admin_ids=_parse_admin_ids(env.get("ADMIN_IDS")),
            app_env=app_env,
            activation_provider=provider,
            database_path=(env.get("DATABASE_PATH") or "data/bot.sqlite3").strip(),
            hash_secret=(env.get("HASH_SECRET") or "").strip(),
            log_level=(env.get("LOG_LEVEL") or "INFO").strip().upper(),
            rate_limit_requests=_get_int(env, "RATE_LIMIT_REQUESTS", 5, minimum=1),
            rate_limit_window_seconds=_get_int(env, "RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1),
            provider_timeout_seconds=_get_float(env, "PROVIDER_TIMEOUT_SECONDS", 30.0, minimum=1.0),
            mock_delay_seconds=_get_float(env, "MOCK_DELAY_SECONDS", 1.5, minimum=0.0),
            authorized_api_base_url=(env.get("AUTHORIZED_API_BASE_URL") or "").strip(),
            authorized_api_key=(env.get("AUTHORIZED_API_KEY") or "").strip(),
            authorized_api_client_id=(env.get("AUTHORIZED_API_CLIENT_ID") or "").strip(),
            authorized_api_client_secret=(env.get("AUTHORIZED_API_CLIENT_SECRET") or "").strip(),
            tesseract_cmd=(env.get("TESSERACT_CMD") or "").strip(),
            max_image_bytes=_get_int(env, "MAX_IMAGE_BYTES", 10 * 1024 * 1024, minimum=1024),
        )


def load_settings() -> Settings:
    """Load `.env` (if present, without overriding real env vars) and build Settings."""
    try:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
    except ImportError:  # pragma: no cover
        pass
    return Settings.from_env()
