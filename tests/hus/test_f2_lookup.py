"""Unit tests for deterministic F2 course and program lookup."""

from __future__ import annotations

import pytest

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import (
    build_f2_extractive_answer,
    lookup_f2_course_facts,
    lookup_f2_program_facts,
    prerequisite_status,
    resolve_f2_citations,
)
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def resolver(rag_data: HUSRAGData) -> CitationResolver:
    return CitationResolver(rag_data)


def test_lookup_f2_course_facts_exact_credits_and_dependents(rag_data: HUSRAGData):
    facts = lookup_f2_course_facts(
        rag_data, course_code="MAT3507", major="computer_science", version="QD3568-2023"
    )
    assert facts is not None
    assert facts["course_code"] == "MAT3507"
    assert facts["credits"] == 4
    assert facts["prerequisite_status"] in {"present", "unknown", "conflict", "unresolved"}
    course = rag_data.get_f2_course("MAT3507", major="computer_science", version="QD3568-2023")
    assert course is not None
    assert prerequisite_status(course) == facts["prerequisite_status"]


def test_lookup_f2_program_facts_and_group_rules(rag_data: HUSRAGData):
    facts = lookup_f2_program_facts(
        rag_data, major="data_science", version="QD3569-2023", field="program_groups"
    )
    assert facts is not None
    assert facts["credits_required"] > 0
    assert len(facts["group_rules"]) > 0


def test_resolve_f2_citations_and_extractive_answers(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    cits = resolve_f2_citations(
        rag_data,
        resolver,
        major="computer_science",
        version="QD3568-2023",
        course_code="MAT3507",
    )
    assert len(cits) >= 1
    assert cits[0].evidence_kind == "pdf"
    assert cits[0].open_url and cits[0].open_url.startswith("/hus/sources/")

    req = HUSQuestion(
        question="MAT3507 có bao nhiêu tín chỉ?",
        major="computer_science",
        version="QD3568-2023",
    )
    ans = build_f2_extractive_answer(
        rag_data, resolver, req, course_code="MAT3507", field="credits"
    )
    assert ans.status == "answered"
    assert ans.dataset == "f2"
    assert "4 tín chỉ" in ans.reply
    assert ans.citations

    count_req = HUSQuestion(
        question="Ngành Khoa học dữ liệu có bao nhiêu môn học?",
        major="data_science",
        version="QD3569-2023",
    )
    count_ans = build_f2_extractive_answer(
        rag_data, resolver, count_req, course_code=None, field="program_course_count"
    )
    assert count_ans.status == "answered"
    assert count_ans.facts["value"]["catalog_course_count"] > 0


def test_group_course_list_with_group_key_and_khoi_kien_thuc_phrase(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    from app.hus.text_utils import extract_group_keys

    assert extract_group_keys("Khối kiến thức V.1 ngành Toán học gồm những môn nào?") == {"V.1"}
    req = HUSQuestion(
        question="Khối kiến thức V.1 ngành Toán học gồm những môn nào?",
        major="mathematics",
        version="QD3565-2023",
    )
    ans = build_f2_extractive_answer(
        rag_data, resolver, req, course_code=None, field="program_course_list", group_key="V.1"
    )
    assert ans.status == "answered"
    assert ans.facts["value"]["group_key"] == "V.1"
    assert ans.facts["value"].get("courses")
