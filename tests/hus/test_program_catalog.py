"""Catalog operations use source records deterministically, never model arithmetic."""

from __future__ import annotations

import pytest

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import build_f2_extractive_answer
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import FakeHUSChatModel


@pytest.fixture(scope="module")
def ctx():
    data = HUSRAGData.load_current()
    return data, CitationResolver(data)


def _ask(ctx, text: str, field: str = "program_course_count", **kwargs):
    data, resolver = ctx
    req = HUSQuestion(
        question=text,
        major=kwargs.pop("major", "mathematics"),
        version=kwargs.pop("version", "QD3565-2023"),
        **kwargs,
    )
    return build_f2_extractive_answer(data, resolver, req, course_code=None, field=field)


@pytest.mark.parametrize(
    "text",
    [
        "Ngành Toán học có bao nhiêu môn học?",
        "Nếu tra chương trình Toán học thì có bao nhiêu học phần trong danh mục?",
        "Đếm số môn trong chương trình Toán học",
    ],
)
def test_count_unique_catalog(ctx, text):
    result = _ask(ctx, text, field="program_course_count")
    assert result.status == "answered"
    assert result.facts["field"] == "program_course_count"
    assert result.facts["value"] == {"catalog_course_count": 90, "student_required_course_count": None}
    assert "không có nghĩa" in result.reply.lower()
    assert result.citations[0].metadata["calculation"]["operation"] == "count_unique_course_code"
    assert len(result.citations[0].metadata["calculation"]["course_codes"]) == 90


@pytest.mark.parametrize(
    "major,version",
    [
        ("mathematics", "QD3565-2023"),
        ("mathematics_informatics", "QD3567-2023"),
        ("computer_science", "QD3568-2023"),
        ("data_science", "QD3569-2023"),
    ],
)
def test_list_exact_scoped_codes(ctx, major, version):
    data, _ = ctx
    result = _ask(ctx, "Liệt kê các môn trong chương trình", field="program_course_list", major=major, version=version)
    assert result.status == "answered"
    rows = result.facts["value"]["courses"]
    expected = {c.course_code: c.course["course_name"] for c in data.f2_courses(major=major, version=version)}
    assert rows == [{"course_code": code, "course_name": expected[code]} for code in sorted(expected)]
    assert result.facts["value"]["catalog_course_count"] == len(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Ngành Toán học phải học bao nhiêu môn?",
        "Chương trình có bao nhiêu môn bắt buộc?",
        "Liệt kê môn tự chọn của chương trình",
        "Chương trình có bao nhiêu môn ở học kỳ 1?",
        "Có bao nhiêu môn trong nhóm V.2?",
    ],
)
def test_filtered_or_required_never_means_entire_catalog(ctx, text):
    field = "program_course_list" if "Liệt kê" in text else "program_course_count"
    result = _ask(ctx, text, field=field)
    assert result.status != "answered" and not result.facts


def test_wrong_major_suggests_selector_before_count(ctx):
    data, resolver = ctx
    nodes = HUSGraphNodes(data, resolver, chat_model=FakeHUSChatModel())
    req = HUSQuestion(
        question="Ngành khoa học máy tính có bao nhiêu môn học?",
        major="mathematics",
        version="QD3565-2023",
    )
    out = nodes.input_guard({"request": req.model_dump()})
    assert out["diagnostic"]["code"] == "scope_conflict"
    assert out["diagnostic"]["suggested_major"] == "computer_science"
