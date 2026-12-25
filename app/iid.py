"""Installation ID (IID) normalization, validation, masking and hashing.

Microsoft Installation IDs are shown as 9 numeric groups:
  * 63 digits (9 groups of 7) — Windows/Office modernos
  * 54 digits (9 groups of 6) — versões antigas
Only the structure is validated here; the authorized provider is the final authority.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass

VALID_LENGTHS = (63, 54)
GROUP_COUNT = 9

# Optional label the user may paste together with the code.
_LABEL_RE = re.compile(
    r"^\s*(?:iid|installation\s*id|id\s*de\s*instala[cç][aã]o|c[oó]digo\s*de\s*instala[cç][aã]o)\s*[:=\-]?\s*",
    re.IGNORECASE,
)
# Separators accepted between groups.
_SEPARATORS_RE = re.compile(r"[\s\-‐-―−._/|,;:]+")
_DIGITS_RE = re.compile(r"\d+")


class IIDError(ValueError):
    """Validation error with a machine-readable code."""

    def __init__(self, code: str, detail: str = "", digits: int = 0):
        super().__init__(detail or code)
        self.code = code
        self.digits = digits


ERR_EMPTY = "empty"
ERR_INVALID_CHARS = "invalid_chars"
ERR_LENGTH = "invalid_length"
ERR_REPETITIVE = "repetitive"


@dataclass(frozen=True)
class IID:
    digits: str

    @property
    def group_size(self) -> int:
        return len(self.digits) // GROUP_COUNT

    @property
    def groups(self) -> list[str]:
        size = self.group_size
        return [self.digits[i : i + size] for i in range(0, len(self.digits), size)]

    def formatted(self) -> str:
        return "-".join(self.groups)

    def masked(self) -> str:
        return mask_iid(self.digits)


def normalize(raw: str) -> str:
    """Remove label, whitespace and separators. Returns the remaining text (may still contain invalid chars)."""
    if raw is None:
        return ""
    text = raw.strip()
    text = _LABEL_RE.sub("", text, count=1)
    # Full-width digits -> ASCII
    text = text.translate({0xFF10 + i: ord("0") + i for i in range(10)})
    return _SEPARATORS_RE.sub("", text)


def parse_iid(raw: str) -> IID:
    """Normalize and validate user input. Raises IIDError on failure."""
    cleaned = normalize(raw)
    if not cleaned:
        raise IIDError(ERR_EMPTY)
    if not cleaned.isdigit() or not cleaned.isascii():
        raise IIDError(ERR_INVALID_CHARS, digits=sum(c.isdigit() for c in cleaned))
    if len(cleaned) not in VALID_LENGTHS:
        raise IIDError(ERR_LENGTH, digits=len(cleaned))
    if len(set(cleaned)) == 1:
        raise IIDError(ERR_REPETITIVE, digits=len(cleaned))
    return IID(cleaned)


def mask_iid(digits: str) -> str:
    """Keep only the first and last 3 digits: 123******…***789. Never reversible."""
    digits = re.sub(r"\D", "", digits or "")
    if len(digits) <= 6:
        return "*" * len(digits)
    return f"{digits[:3]}{'*' * 6}{digits[-3:]} ({len(digits)} díg.)"


def hash_iid(digits: str, secret: str) -> str:
    """Keyed hash used for deduplication/statistics without storing the IID itself."""
    return hmac.new(secret.encode("utf-8"), digits.encode("utf-8"), hashlib.sha256).hexdigest()


def extract_candidates(text: str) -> list[str]:
    """Find IID-shaped digit sequences inside free text (e.g. OCR output).

    Considers consecutive numeric chunks (in reading order) whose concatenation has a valid
    length and whose chunks look like groups. Returns unique candidates, best first.
    """
    if not text:
        return []
    chunks = _DIGITS_RE.findall(text)
    found: list[str] = []

    def add(candidate: str) -> None:
        if candidate not in found and len(set(candidate)) > 1:
            found.append(candidate)

    # 1) A single long run of digits (no separators recognized)
    for chunk in chunks:
        if len(chunk) in VALID_LENGTHS:
            add(chunk)

    # 2) Nine consecutive groups of uniform size (6 or 7)
    for size in (7, 6):
        for start in range(0, len(chunks) - GROUP_COUNT + 1):
            window = chunks[start : start + GROUP_COUNT]
            if all(len(c) == size for c in window):
                add("".join(window))

    if found:
        return found

    # 3) Fallback: consecutive chunks that sum to a valid length (OCR split/merged groups)
    for start in range(len(chunks)):
        total = ""
        for chunk in chunks[start:]:
            total += chunk
            if len(total) in VALID_LENGTHS:
                add(total)
            if len(total) >= max(VALID_LENGTHS):
                break
    return found
