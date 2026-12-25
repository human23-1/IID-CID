"""OCR for images that contain an Installation ID.

The OCR engine is abstracted (`OCREngine`) so it can be mocked in tests or replaced.
The default engine uses Tesseract through pytesseract (installed in the Docker image).
"""

from __future__ import annotations

import asyncio
import io
import logging
from dataclasses import dataclass, field
from typing import Protocol

from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

from app.iid import extract_candidates

logger = logging.getLogger(__name__)

MIN_SIDE = 300           # images smaller than this are rejected
UPSCALE_TARGET = 1800    # small screenshots are enlarged to help Tesseract
BLUR_THRESHOLD = 120.0   # Laplacian variance below this => probably blurry (only used for hints)

STATUS_OK = "ok"
STATUS_NOT_FOUND = "not_found"
STATUS_MULTIPLE = "multiple"
STATUS_INVALID_IMAGE = "invalid_image"
STATUS_TOO_SMALL = "too_small"
STATUS_TOO_LARGE = "too_large"
STATUS_ENGINE_UNAVAILABLE = "engine_unavailable"
STATUS_ERROR = "error"


class OCREngine(Protocol):
    def image_to_text(self, image: Image.Image) -> str: ...


class OCRUnavailable(RuntimeError):
    pass


class TesseractEngine:
    """Tesseract via pytesseract. Several page-segmentation modes are tried."""

    CONFIGS = (
        "--oem 1 --psm 6",
        "--oem 1 --psm 4",
        "--oem 1 --psm 11",
    )

    def __init__(self, tesseract_cmd: str = ""):
        try:
            import pytesseract
        except ImportError as exc:  # pragma: no cover
            raise OCRUnavailable("pytesseract não instalado") from exc
        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        self._pt = pytesseract

    def available(self) -> bool:
        try:
            self._pt.get_tesseract_version()
            return True
        except Exception:
            return False

    def image_to_text(self, image: Image.Image) -> str:
        texts = []
        try:
            for cfg in self.CONFIGS:
                text = self._pt.image_to_string(image, config=cfg)
                texts.append(text)
                if extract_candidates(text):
                    break
        except self._pt.TesseractNotFoundError as exc:
            raise OCRUnavailable("Tesseract não encontrado no sistema") from exc
        return "\n".join(texts)


@dataclass
class OCRResult:
    status: str
    candidates: list[str] = field(default_factory=list)
    blurry: bool = False

    @property
    def iid(self) -> str | None:
        return self.candidates[0] if self.status == STATUS_OK and self.candidates else None


def load_image(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return ImageOps.exif_transpose(image)


_LAPLACIAN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)


def blur_score(image: Image.Image) -> float:
    """Higher = sharper. Variance of the Laplacian (classic focus measure)."""
    gray = image.convert("L")
    if max(gray.size) > 1000:
        gray.thumbnail((1000, 1000))
    return ImageStat.Stat(gray.filter(_LAPLACIAN)).var[0]


def preprocess(image: Image.Image) -> Image.Image:
    gray = image.convert("L")
    w, h = gray.size
    longest = max(w, h)
    if longest < UPSCALE_TARGET:
        factor = UPSCALE_TARGET / longest
        gray = gray.resize((int(w * factor), int(h * factor)), Image.LANCZOS)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    # Dark mode screenshots: invert so text is dark on light background.
    if ImageStat.Stat(gray).mean[0] < 110:
        gray = ImageOps.invert(gray)
    return gray.filter(ImageFilter.SHARPEN)


def recognize(data: bytes, engine: OCREngine, max_bytes: int = 10 * 1024 * 1024) -> OCRResult:
    """Synchronous OCR pipeline. Never raises for user-caused problems."""
    if len(data) > max_bytes:
        return OCRResult(STATUS_TOO_LARGE)
    try:
        image = load_image(data)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return OCRResult(STATUS_INVALID_IMAGE)

    if min(image.size) < MIN_SIDE // 3 or max(image.size) < MIN_SIDE:
        return OCRResult(STATUS_TOO_SMALL)

    blurry = blur_score(image) < BLUR_THRESHOLD
    try:
        text = engine.image_to_text(preprocess(image))
    except OCRUnavailable:
        return OCRResult(STATUS_ENGINE_UNAVAILABLE)
    except Exception:
        logger.exception("Falha inesperada no OCR")
        return OCRResult(STATUS_ERROR, blurry=blurry)

    candidates = extract_candidates(text)
    if not candidates:
        return OCRResult(STATUS_NOT_FOUND, blurry=blurry)
    # Prefer 63-digit candidates; if several distinct full-length ones exist, ask the user.
    full = [c for c in candidates if len(c) == 63] or candidates
    distinct = list(dict.fromkeys(full))
    if len(distinct) > 1:
        # Ambiguous: several different sequences were read. The user picks one.
        return OCRResult(STATUS_MULTIPLE, candidates=distinct[:3], blurry=blurry)
    return OCRResult(STATUS_OK, candidates=distinct[:1], blurry=blurry)


async def recognize_async(data: bytes, engine: OCREngine, max_bytes: int = 10 * 1024 * 1024,
                          timeout: float = 60.0) -> OCRResult:
    try:
        return await asyncio.wait_for(asyncio.to_thread(recognize, data, engine, max_bytes), timeout)
    except asyncio.TimeoutError:
        return OCRResult(STATUS_ERROR)
