"""Logging configuration with redaction of tokens, IIDs and confirmation-like numbers."""

from __future__ import annotations

import logging
import re
import sys

# Telegram bot token: <digits>:<35 url-safe chars>
_TOKEN_RE = re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}")  # also inside URLs ("/bot<token>/")
# Long numeric codes, possibly grouped (IID / CID-like): >= 30 digits total with separators
_GROUPED_DIGITS_RE = re.compile(r"\d{5,8}(?:[\s-]\d{5,8}){4,}")
_LONG_DIGITS_RE = re.compile(r"\d{30,}")
_BEARER_RE = re.compile(r"(?i)(bearer\s+|api[_-]?key[\"']?\s*[:=]\s*[\"']?)[A-Za-z0-9._~+/=-]{8,}")

REDACTED = "[REDACTED]"
_extra_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    """Register a literal secret (e.g. API key) to always be redacted from logs."""
    if value and len(value) >= 6:
        _extra_secrets.add(value)


def redact(text: str) -> str:
    if not text:
        return text
    for secret in _extra_secrets:
        text = text.replace(secret, REDACTED)
    text = _TOKEN_RE.sub(REDACTED, text)
    text = _BEARER_RE.sub(lambda m: m.group(1) + REDACTED, text)
    text = _GROUPED_DIGITS_RE.sub(REDACTED, text)
    text = _LONG_DIGITS_RE.sub(REDACTED, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed log call
            return True
        record.msg = redact(message)
        record.args = ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # httpx logs full request URLs (which include the bot token) at INFO.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram.ext").setLevel(logging.INFO)
