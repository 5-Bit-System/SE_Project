"""Tests for shared Vietnamese text normalization utilities in app/hus/text_utils.py."""

from __future__ import annotations

from app.hus.text_utils import (
    COURSE_CODE,
    COURSE_FIELD_TERMS,
    extract_course_codes,
    extract_group_keys,
    requested_text,
    tokens,
)


def test_tokens_normalizes_vietnamese_and_punctuation():
    assert tokens("Giải tích 1 — MAT2400") == ("giai", "tich", "1", "mat2400")
    assert tokens("ĐSTT (Đại số tuyến tính)") == ("dstt", "dai", "so", "tuyen", "tinh")


def test_extract_course_codes_and_group_keys():
    assert COURSE_CODE.fullmatch("mat3533")
    assert extract_course_codes("Học MAT3533 và mat2505A nhé") == {"MAT3533", "MAT2505A"}
    assert extract_group_keys("Nhóm V.2 và khối II.1 của ngành") == {"V.2", "II.1"}


def test_requested_text_drops_negated_clause():
    assert "tin chi" not in requested_text("Không hỏi tín chỉ, cho biết nội dung MAT3533")
    assert "noi dung mat3533" in requested_text("Không hỏi tín chỉ, cho biết nội dung MAT3533")
    assert "credits" in COURSE_FIELD_TERMS and "prerequisites" in COURSE_FIELD_TERMS
