import io
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from app import ocr
from app.ocr import (
    STATUS_ENGINE_UNAVAILABLE,
    STATUS_ERROR,
    STATUS_INVALID_IMAGE,
    STATUS_MULTIPLE,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_TOO_LARGE,
    STATUS_TOO_SMALL,
    OCRUnavailable,
    TesseractEngine,
    blur_score,
    recognize,
    recognize_async,
)
from tests.conftest import VALID_IID, VALID_IID_GROUPS, VALID_IID_SPACED, FakeOCREngine, make_image_bytes


def test_recognizes_iid_from_ocr_text():
    engine = FakeOCREngine("Etapa 2: digite\n" + VALID_IID_SPACED + "\n")
    result = recognize(make_image_bytes(), engine)
    assert result.status == STATUS_OK
    assert result.iid == VALID_IID
    assert engine.calls == 1


def test_groups_split_across_lines():
    engine = FakeOCREngine("A B C D\n" + " ".join(VALID_IID_GROUPS[:4]) + "\n" + " ".join(VALID_IID_GROUPS[4:]))
    assert recognize(make_image_bytes(), engine).iid == VALID_IID


def test_multiple_candidates_require_user_choice():
    other = VALID_IID[::-1]
    engine = FakeOCREngine(f"{VALID_IID}\n{other}")
    result = recognize(make_image_bytes(), engine)
    assert result.status == STATUS_MULTIPLE
    assert result.iid is None
    assert set(result.candidates) == {VALID_IID, other}


def test_no_iid_found():
    result = recognize(make_image_bytes(), FakeOCREngine("foto de um gato 123"))
    assert result.status == STATUS_NOT_FOUND


def test_blurry_image_is_flagged():
    sharp = recognize(make_image_bytes(blur=False), FakeOCREngine(""))
    blurry = recognize(make_image_bytes(blur=True), FakeOCREngine(""))
    assert sharp.status == blurry.status == STATUS_NOT_FOUND
    assert not sharp.blurry
    assert blurry.blurry


def test_blur_score_orders_images():
    sharp = Image.open(io.BytesIO(make_image_bytes()))
    blurry = Image.open(io.BytesIO(make_image_bytes(blur=True)))
    assert blur_score(sharp) > blur_score(blurry)


def test_invalid_image_bytes():
    assert recognize(b"not an image at all", FakeOCREngine()).status == STATUS_INVALID_IMAGE


def test_too_small_image():
    assert recognize(make_image_bytes(size=(120, 40)), FakeOCREngine(VALID_IID)).status == STATUS_TOO_SMALL


def test_too_large_image():
    assert recognize(make_image_bytes(), FakeOCREngine(VALID_IID), max_bytes=100).status == STATUS_TOO_LARGE


def test_engine_unavailable():
    class Missing:
        def image_to_text(self, image):
            raise OCRUnavailable("no tesseract")

    assert recognize(make_image_bytes(), Missing()).status == STATUS_ENGINE_UNAVAILABLE


def test_engine_crash_is_contained():
    class Crash:
        def image_to_text(self, image):
            raise RuntimeError("boom")

    assert recognize(make_image_bytes(), Crash()).status == STATUS_ERROR


def test_preprocess_upscales_and_inverts_dark_mode():
    dark = Image.new("RGB", (600, 200), "black")
    ImageDraw.Draw(dark).text((10, 10), "1234567", fill="white")
    out = ocr.preprocess(dark)
    assert out.mode == "L"
    assert max(out.size) >= ocr.UPSCALE_TARGET
    from PIL import ImageStat
    assert ImageStat.Stat(out).mean[0] > 128  # now mostly light


async def test_recognize_async_runs_in_thread():
    result = await recognize_async(make_image_bytes(), FakeOCREngine(VALID_IID_SPACED))
    assert result.iid == VALID_IID


async def test_recognize_async_timeout():
    import time

    class Slow:
        def image_to_text(self, image):
            time.sleep(0.5)
            return VALID_IID

    result = await recognize_async(make_image_bytes(), Slow(), timeout=0.05)
    assert result.status == STATUS_ERROR


def test_tesseract_engine_reports_missing_binary(tmp_path):
    engine = TesseractEngine(str(tmp_path / "no-tesseract.exe"))
    assert engine.available() is False
    with pytest.raises(OCRUnavailable):
        engine.image_to_text(Image.new("L", (400, 400), "white"))


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract não instalado nesta máquina")
def test_real_tesseract_end_to_end():  # pragma: no cover - runs in Docker / Linux CI
    img = Image.new("RGB", (1800, 260), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSansMono.ttf", 40)
    except OSError:
        font = ImageFont.load_default(size=40)
    draw.text((20, 40), " ".join(VALID_IID_GROUPS[:5]), fill="black", font=font)
    draw.text((20, 140), " ".join(VALID_IID_GROUPS[5:]), fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    result = recognize(buf.getvalue(), TesseractEngine())
    assert result.iid == VALID_IID
