"""Language and hours facts must cite the exact scoped transcription."""

import json
from dataclasses import replace

import httpx
import pytest

from app.hus.answering import HUSAnswerer
from app.hus.chat import chat
from app.hus.llm.adapter import HUSGroundedAdapter
from app.hus.llm.client import HUSLLMClient
from app.hus.llm.config import HUSLLMSettings
from app.schemas.hus import HUSQuestion


@pytest.fixture(scope="module")
def answerer(historical_v3_data):
    return HUSAnswerer(historical_v3_data)


def _question(text, major="mathematics_informatics", version="QD3567-2023", **kwargs):
    return HUSQuestion(question=text, major=major, version=version, **kwargs)


@pytest.mark.parametrize(("major", "version", "document", "page", "row"), [
    ("mathematics_informatics", "QD3567-2023", "103. Toán tin-chuẩn final QD 3567 Scan.pdf", 10, 36),
    ("computer_science", "QD3568-2023", "104.-KHMTTT-chuẩn final QD 3568 Scan final.pdf", 11, 30),
    ("data_science", "QD3569-2023", "105.-Khoa-học-dữ-liệu-chuẩn final QĐ 3569 Scan.pdf", 11, 31),
])
def test_shared_course_preserves_scoped_english_name_evidence(answerer, major, version, document, page, row):
    result = answerer.answer(_question("Tên tiếng Anh của MAT3507?", major, version))

    assert result.status == "answered"
    assert result.facts["field"] == "name"
    assert result.facts["value"] == "Databases"
    assert result.facts["review_status"] == "draft_unverified"
    assert "Tên tiếng Anh: Databases" in result.reply
    citation, = result.citations
    assert citation.label == document
    assert citation.review_status == "draft_unverified"
    assert citation.pdf_page == page
    assert json.loads(citation.quote) == {"name_en": "Databases"}
    assert citation.locator["source_ref"] == document
    assert citation.locator["source_row_number"] == row
    assert citation.locator["field"] == "name_en"


def test_hours_keep_field_locator_even_when_source_row_has_no_number(answerer):
    result = answerer.answer(_question("Số giờ của MAT4070?", "mathematics", "QD3565-2023"))

    assert result.status == "answered"
    assert result.facts["field"] == "hours"
    assert result.facts["value"] == {"lecture": 75, "practice": 60, "self_study": 215}
    assert "Lý thuyết: 75 giờ" in result.reply
    assert "Thực hành: 60 giờ" in result.reply
    assert "Tự học: 215 giờ" in result.reply
    assert '"lecture"' not in result.reply
    citation, = result.citations
    assert json.loads(citation.quote) == {"hours": result.facts["value"]}
    assert citation.locator["source_row_number"] is None
    assert citation.locator["field"] == "hours"
    assert citation.pdf_page == 14


def test_missing_hours_stay_unknown(answerer):
    result = answerer.answer(_question("Số giờ của CME1000?"))

    assert result.status == "no_information"
    assert not result.facts and not result.citations


def test_two_languages_require_a_choice_in_single_name_field(answerer):
    result = answerer.answer(_question(
        "Tên tiếng Anh của MAT3507 là gì? Tên tiếng Việt của MAT3507 là gì?"
    ))

    assert result.status == "needs_clarification"
    assert not result.facts and not result.citations


def test_english_name_cannot_override_an_explicit_course_information_field(answerer):
    result = answerer.answer(_question("Tên tiếng Anh của MAT3507?", field="course_info"))

    assert result.status == "needs_clarification"
    assert not result.facts and not result.citations


@pytest.mark.parametrize(("field", "change"), [
    ("name_en", "blank"),
    ("name_en", "mismatched_value"),
    ("hours", "empty"),
    ("hours", "invalid_value"),
    ("hours", "missing_evidence"),
    ("hours", "foreign_course"),
    ("hours", "foreign_source"),
    ("hours", "invalid_page"),
    ("hours", "wrong_field"),
    ("hours", "conflict"),
    ("hours", "foreign_program"),
    ("hours", "foreign_variant"),
    ("hours", "malformed_metadata"),
])
def test_nonmatching_or_invalid_field_evidence_cannot_ground_a_fact(answerer, monkeypatch, field, change):
    key = ("MAT3507", "mathematics_informatics", "QD3567-2023")
    course = answerer.data.get_f2_course(key[0], major=key[1], version=key[2])
    metadata = course.course_metadata
    evidence = metadata["field_evidence"][field][0]
    if change == "blank":
        metadata["values"][field] = "   "
    elif change == "mismatched_value":
        metadata["values"][field] = "Data Structures and Algorithms"
    elif change == "empty":
        metadata["values"][field] = {"lecture": None, "practice": None, "self_study": None}
    elif change == "invalid_value":
        metadata["values"][field]["lecture"] = True
    elif change == "missing_evidence":
        metadata["field_evidence"].pop(field)
    elif change == "foreign_course":
        evidence["locator"] = evidence["locator"].replace("MAT3507", "MAT3514")
    elif change == "foreign_source":
        evidence["source_ref"] = "104.-KHMTTT-chuẩn final QD 3568 Scan final.pdf"
    elif change == "invalid_page":
        evidence["locator"] = evidence["locator"].replace("page=10", "page=11")
    elif change == "wrong_field":
        evidence["locator"] = evidence["locator"].replace("column=hours", "column=name_en")
    elif change == "conflict":
        evidence["status"] = "conflict"
    elif change == "foreign_program":
        metadata["program_id"] = "khmtt_7480113qtd_2022"
    elif change == "foreign_variant":
        course.provenance["portable_record"]["scope"]["program_variant"] = "talent"
    else:
        metadata = None
    monkeypatch.setitem(answerer.data._courses, key, replace(course, course_metadata=metadata))

    text = "Tên tiếng Anh của MAT3507?" if field == "name_en" else "Số giờ của MAT3507?"
    result = answerer.answer(_question(text, program_variant="standard"))

    assert result.status == "no_information"
    assert not result.facts and not result.citations


@pytest.mark.parametrize(("text", "field", "value", "quote_field"), [
    ("Tên tiếng Anh của MAT3507?", "name", "Databases", "name_en"),
    ("Số giờ của MAT3507?", "hours", {"lecture": 40, "practice": 40, "self_study": 120}, "hours"),
])
def test_rewrite_accepts_metadata_facts_and_preserves_canonical_value(
    answerer, monkeypatch, text, field, value, quote_field,
):
    monkeypatch.setenv("HUS_LLM_ENABLED", "true")
    monkeypatch.setenv("HUS_LLM_API_KEY", "synthetic-local-only")
    monkeypatch.setenv("HUS_LLM_MODEL", "qa-test-model")
    settings = HUSLLMSettings.from_env()
    payloads = []

    def respond(request):
        evidence = json.loads(json.loads(request.content)["messages"][1]["content"])
        payloads.append(evidence)
        content = json.dumps({
            "kind": "facts", "style": "direct", "fact_keys": list(evidence["facts"]),
            "citation_ids": ["1"],
        })
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "model": settings.model,
        })

    rewriter = HUSGroundedAdapter(HUSLLMClient(settings, transport=httpx.MockTransport(respond)))
    request = _question(text, program_variant="standard", allow_llm_rewrite=True)
    reply = chat(request, answerer, rewriter=rewriter)

    assert reply.generation.used
    assert reply.hus_answer.facts["field"] == field
    assert reply.hus_answer.facts["value"] == value
    assert "[1]" in reply.reply
    payload, = payloads
    assert payload["facts"]["value"] == value
    source, = payload["sources"]
    assert json.loads(source["quote"]) == {quote_field: value}
    assert source["scope"]["program_variant"] == "standard"
    assert source["scope"]["course_code"] == "MAT3507"
    assert source["scope"]["field"] == field
