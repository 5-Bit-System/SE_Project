"""Consolidated evidence-support gate, career/format/purpose, and chat-contract tests."""

from __future__ import annotations

import pytest

from app.hus.answer_support import supported_hits, training_purpose_requested
from app.hus.answering import MAJOR_NAMES
from app.hus.chat import chat
from app.hus.rag_loader import RAGChunk
from app.hus.retrieval import RetrievalHit
from app.schemas.hus import HUSQuestion
from app.services.hus_service import get_hus_answerer


@pytest.fixture(scope="module")
def answerer():
    return get_hus_answerer()


def _hit(
    text: str,
    *,
    dataset: str = "f1",
    major: str = "mathematics",
    version: str = "2023",
    field: str = "introduction",
    source_id: str = "src-1",
    chunk_id: str = "one0",
    course_code: str | None = None,
    course_name: str | None = None,
    program_variant: str | None = None,
    review_status: str = "reviewed",
    content_origin: str = "source",
) -> RetrievalHit:
    meta = {
        "field": field,
        "review_status": review_status,
        "content_origin": content_origin,
        "locator": {"start_char": 0, "end_char": len(text)},
        "citation": {"source_id": source_id, "source_sha256": "a" * 64, "evidence_path": "doc.pdf"},
    }
    if course_code:
        meta["course_code"] = course_code
    if course_name:
        meta["course_name"] = course_name
    if program_variant:
        meta["program_variant"] = program_variant
    chunk = RAGChunk(
        dataset=dataset,
        chunk_id=chunk_id,
        text=text,
        major=major,
        version=version,
        metadata=meta,
        package_path="test",
        package_sha256="a" * 64,
    )
    return RetrievalHit(chunk=chunk, score=1.0, matched_terms=())


def _keep(question: str, *hits: RetrievalHit, codes: set[str] | None = None):
    return supported_hits(question, hits, aliases=MAJOR_NAMES, codes=codes or set())


def test_supported_hits_rejects_unknown_topic_and_wrong_year():
    source = _hit("Ngành bắt đầu tuyển từ năm 2018.", field="introduction")
    assert _keep("Ngành tuyển vào năm 2018?", source)
    assert not _keep("Ngành tuyển vào năm 2017?", source)
    assert not _keep("Ngành tuyển vào viện nghiên cứu năm 2018?", source)
    assert not _keep("Ngành có đào tạo vật lý lượng tử không?", source)


def test_supported_hits_respects_edition_and_rejects_conflicting_editions():
    v2022 = _hit("Chương trình chuẩn ngành Toán học.", version="2022", chunk_id="c1")
    v2023 = _hit("Chương trình chuẩn ngành Toán học.", version="2023", chunk_id="c2")
    kept = _keep("Theo phiên bản 2023, giới thiệu ngành Toán học", v2022, v2023)
    assert [h.chunk.version for h in kept] == ["2023"]
    assert not _keep("So sánh phiên bản 2022 và phiên bản 2023", v2022, v2023)


def test_supported_hits_enforces_career_workplace_and_teaching_exclusions():
    teaching = _hit("Cử nhân có thể giảng dạy tại trường đại học.", field="careers", chunk_id="c1")
    industry = _hit(
        "Cử nhân làm việc tại các doanh nghiệp và công ty phần mềm.",
        field="careers",
        chunk_id="c2",
    )
    kept = _keep(
        "Không hỏi giảng dạy, sau tốt nghiệp làm việc ở doanh nghiệp nào?",
        teaching,
        industry,
    )
    assert [h.chunk.chunk_id for h in kept] == ["c2"]
    assert not _keep("Không hỏi giảng dạy, ra trường làm gì?", teaching)


def test_training_purpose_detection_and_support_gate():
    assert training_purpose_requested("Mục đích đào tạo của ngành Toán học là gì?")
    assert not training_purpose_requested("Chuẩn đầu ra và kỹ năng của ngành Toán học?")
    purpose = _hit(
        "Chương trình đào tạo nhằm trang bị nền tảng toán học hiện đại cho người học.",
        field="objectives",
    )
    assert _keep("Mục đích đào tạo của ngành Toán học là gì?", purpose)


def test_source_format_selector_requires_verified_format_callback():
    src = _hit("Giới thiệu ngành Toán học.", field="introduction")
    assert not supported_hits(
        "Theo bản PDF, giới thiệu ngành Toán học",
        (src,),
        aliases=MAJOR_NAMES,
        codes=set(),
        format_supported=lambda hit, kind: False,
    )
    assert supported_hits(
        "Theo bản PDF, giới thiệu ngành Toán học",
        (src,),
        aliases=MAJOR_NAMES,
        codes=set(),
        format_supported=lambda hit, kind: kind == "pdf",
    )


def test_program_framework_and_course_overview_work_end_to_end(answerer):
    framework = chat(
        HUSQuestion(
            question="Tôi cần biết khung chương trình của ngành Khoa học máy tính và thông tin",
            major="computer_science",
            version="QD3568-2023",
        ),
        answerer,
    ).hus_answer
    assert framework.status == "answered"

    overview = chat(
        HUSQuestion(
            question="Tìm hiểu tổng quan về môn MAT3533",
            major="data_science",
            version="QD3569-2023",
            allow_generated_reference=True,
        ),
        answerer,
    ).hus_answer
    assert overview.status == "answered" and overview.dataset == "f3"
    assert all(c.display_label == "kiến thức AI" and c.open_url is None for c in overview.citations)


@pytest.mark.parametrize(
    "question,expected_status",
    [
        ("MAT3533 thi cuối kỳ chiếm bao nhiêu phần trăm?", "no_information"),
        ("Thầy nào chấm điểm dễ nhất ở ngành KHDL?", "no_information"),
        ("Nội dung MAT3533 gồm gì?", "needs_clarification"),
    ],
)
def test_chat_contracts_block_unsupported_and_unconsented_f3(answerer, question, expected_status):
    res = chat(
        HUSQuestion(
            question=question,
            major="data_science",
            version="QD3569-2023",
            allow_generated_reference=False,
        ),
        answerer,
    ).hus_answer
    assert res.status == expected_status and not res.citations
