import pytest

from app.iid import (
    ERR_EMPTY,
    ERR_INVALID_CHARS,
    ERR_LENGTH,
    ERR_REPETITIVE,
    IIDError,
    extract_candidates,
    hash_iid,
    mask_iid,
    normalize,
    parse_iid,
)
from tests.conftest import VALID_IID, VALID_IID_54, VALID_IID_GROUPS, VALID_IID_SPACED


@pytest.mark.parametrize("raw", [
    VALID_IID,
    VALID_IID_SPACED,
    "-".join(VALID_IID_GROUPS),
    "  " + "\n".join(VALID_IID_GROUPS) + "  ",
    ".".join(VALID_IID_GROUPS),
    " – ".join(VALID_IID_GROUPS),            # en dash
    "IID: " + VALID_IID_SPACED,
    "Installation ID = " + VALID_IID_SPACED,
    "ID de instalação: " + VALID_IID_SPACED,
    "".join(chr(0xFF10 + int(c)) for c in VALID_IID),  # full-width digits
])
def test_valid_63_digit_inputs_are_normalized(raw):
    iid = parse_iid(raw)
    assert iid.digits == VALID_IID
    assert len(iid.groups) == 9
    assert iid.formatted() == "-".join(VALID_IID_GROUPS)


def test_valid_54_digit_iid():
    iid = parse_iid(" ".join(VALID_IID_54[i:i + 6] for i in range(0, 54, 6)))
    assert iid.digits == VALID_IID_54
    assert iid.group_size == 6


@pytest.mark.parametrize("raw,code", [
    ("", ERR_EMPTY),
    ("   ", ERR_EMPTY),
    (None, ERR_EMPTY),
    ("olá, tudo bem?", ERR_INVALID_CHARS),
    (VALID_IID[:-1] + "A", ERR_INVALID_CHARS),
    ("١٢٣" + VALID_IID[3:], ERR_INVALID_CHARS),   # non-ASCII digits
    ("12345", ERR_LENGTH),
    (VALID_IID + "1", ERR_LENGTH),
    (VALID_IID[:-7], ERR_LENGTH),
    ("1" * 63, ERR_REPETITIVE),
])
def test_invalid_inputs(raw, code):
    with pytest.raises(IIDError) as exc:
        parse_iid(raw)
    assert exc.value.code == code


def test_length_error_reports_digit_count():
    with pytest.raises(IIDError) as exc:
        parse_iid(VALID_IID[:56])
    assert exc.value.digits == 56


def test_mask_never_reveals_middle_digits():
    masked = mask_iid(VALID_IID)
    assert masked.startswith(VALID_IID[:3])
    assert VALID_IID[3:-3] not in masked
    assert sum(c.isdigit() for c in masked.split(" ")[0]) == 6


def test_hash_is_keyed_and_stable():
    assert hash_iid(VALID_IID, "a" * 16) == hash_iid(VALID_IID, "a" * 16)
    assert hash_iid(VALID_IID, "a" * 16) != hash_iid(VALID_IID, "b" * 16)
    assert VALID_IID not in hash_iid(VALID_IID, "a" * 16)


def test_normalize_keeps_invalid_chars_for_reporting():
    assert normalize("12 34-ab") == "1234ab"


class TestExtractCandidates:
    def test_grouped_text_with_noise(self):
        text = f"Passo 3\nInforme o ID de instalação:\nA B C\n{VALID_IID_SPACED}\nObrigado 2024"
        assert extract_candidates(text)[0] == VALID_IID

    def test_groups_on_separate_lines(self):
        assert extract_candidates("\n".join(VALID_IID_GROUPS)) == [VALID_IID]

    def test_single_run(self):
        assert extract_candidates(f"xx {VALID_IID} yy") == [VALID_IID]

    def test_split_group_fallback(self):
        groups = VALID_IID_GROUPS.copy()
        broken = groups[:4] + [groups[4][:3], groups[4][3:]] + groups[5:]
        assert extract_candidates(" ".join(broken)) == [VALID_IID]

    def test_54_digits(self):
        text = " ".join(VALID_IID_54[i:i + 6] for i in range(0, 54, 6))
        assert extract_candidates(text) == [VALID_IID_54]

    def test_nothing_found(self):
        assert extract_candidates("Nenhum número aqui 123 4567") == []
        assert extract_candidates("") == []

    def test_two_different_iids(self):
        other = VALID_IID[::-1]
        text = VALID_IID_SPACED + "\n" + " ".join(other[i:i + 7] for i in range(0, 63, 7))
        found = extract_candidates(text)
        assert VALID_IID in found and other in found
