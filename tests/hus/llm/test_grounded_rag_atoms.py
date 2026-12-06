"""Unit tests for P2 numeric & course-code atom grounding in grounded_rag_v1."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.hus.grounded_context import GroundedChunkItem, GroundedEvidenceContext
from app.hus.llm.client import HUSLLMError
from app.hus.llm.grounded_rag import validate_grounded_output
from app.hus.rag_loader import RAGChunk
from app.hus.retrieval import RetrievalHit
from app.schemas.hus import HUSCitation, HUSQuestion


class _FakeCitationResolver:
    def chunk(self, chunk: RAGChunk, quote: str, number: int, quote_span=None) -> HUSCitation:
        is_f3 = chunk.dataset == "f3"
        return HUSCitation(
            citation_id=str(number),
            dataset=chunk.dataset,
            label=chunk.metadata.get("title") or chunk.metadata.get("course_name") or "HUS source",
            quote=quote,
            locator={"chunk_id": chunk.chunk_id},
            review_status=chunk.metadata.get("review_status", "include"),
            content_origin="generated" if is_f3 else "source",
            metadata={"chunk_id": chunk.chunk_id, **chunk.metadata},
            evidence_kind="ai" if is_f3 else "file",
            display_label="kiến thức AI" if is_f3 else "nguồn HUS",
            availability="available",
        )


def _fake_answerer():
    return SimpleNamespace(
        data=SimpleNamespace(
            release_identity={"release_id": "test-release", "release_sha256": "a" * 64},
        ),
        citation_resolver=_FakeCitationResolver(),
    )


def _make_chunk_item(
    ref_id: str,
    *,
    dataset: str,
    text: str,
    version: str = "2023",
    metadata: dict | None = None,
    source_id: str = "src_1",
) -> GroundedChunkItem:
    meta = {"review_status": "include", "program_variant": "standard", **(metadata or {})}
    chunk = RAGChunk(
        dataset=dataset,
        chunk_id=f"chunk_{ref_id}",
        text=text,
        major="computer_science",
        version=version,
        metadata=meta,
        package_path=f"chunks/{ref_id}.json",
        package_sha256="b" * 64,
    )
    hit = RetrievalHit(chunk=chunk, score=1.0, matched_terms=())
    scope_key = (version, meta.get("program_variant"), source_id, meta["review_status"])
    return GroundedChunkItem(ref_id=ref_id, hit=hit, source_id=source_id, scope_key=scope_key)


def _make_ctx(
    chunks: dict[str, GroundedChunkItem],
    *,
    dataset: str = "auto",
    question: str = "Hỏi về chương trình học",
    allow_generated_reference: bool = True,
) -> GroundedEvidenceContext:
    request = HUSQuestion(
        question=question,
        major="computer_science",
        dataset=dataset,
        allow_generated_reference=allow_generated_reference,
    )
    return GroundedEvidenceContext(
        request=request,
        curriculum_version="QD3568-2023",
        active_course_code=None,
        active_course_has_f3_profile=None,
        program=None,
        group_records={},
        requested_group_keys=frozenset(),
        all_courses={},
        candidate_courses={},
        identified_course_codes=frozenset(),
        course_payloads={},
        chunks=chunks,
        f3_topic_evidence={},
        f1_choices=(),
        unmatched_codes=(),
        f3_locked_courses=(),
        has_locked_f3_hits=False,
        wire_payload={},
    )


def _wire_reply(*, dataset: str, used_chunk_ids: list[str], reply_vi: str) -> str:
    return json.dumps(
        {
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": dataset,
            "condition_audit": {
                "has_unverified_condition_or_negation": False,
                "note": "",
            },
            "used_chunk_ids": used_chunk_ids,
            "reply_vi": reply_vi,
        },
        ensure_ascii=False,
    )


def _validate(raw: str, ctx: GroundedEvidenceContext):
    return validate_grounded_output(
        raw,
        ctx,
        _fake_answerer(),
        model="gemini-test",
        prompt_sha256="c" * 64,
    )


def test_f1_accepts_grounded_numbers_and_metadata_atoms() -> None:
    chunks = {
        "f1_1": _make_chunk_item(
            "f1_1",
            dataset="f1",
            version="2023",
            text="Chương trình đào tạo chuẩn yêu cầu 129 tín chỉ trong thời gian 4 năm.",
            metadata={"title": "Giới thiệu ngành 7480113QTD", "heading": "Mục 2.1 Quy mô đào tạo"},
        ),
    }
    ctx = _make_ctx(chunks, dataset="f1")
    raw = _wire_reply(
        dataset="f1",
        used_chunk_ids=["f1_1"],
        reply_vi="Theo nguồn 2023 (Mục 2.1), ngành 7480113QTD yêu cầu 129 tín chỉ trong 4 năm.",
    )
    result = _validate(raw, ctx)
    assert result.hus_answer is not None
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.dataset == "f1"
    assert "129 tín chỉ" in result.reply


def test_f3_accepts_grounded_course_code_and_numbers() -> None:
    chunks = {
        "f3_1": _make_chunk_item(
            "f3_1",
            dataset="f3",
            version="QD3568-2023",
            text="Học phần trình bày 3 mô hình dữ liệu và các dạng chuẩn 1NF, 2NF, 3NF.",
            metadata={"course_code": "MAT1204", "course_name": "Nhập môn cơ sở dữ liệu", "heading": "Nội dung"},
        ),
    }
    ctx = _make_ctx(chunks, dataset="f3", allow_generated_reference=True)
    raw = _wire_reply(
        dataset="f3",
        used_chunk_ids=["f3_1"],
        reply_vi="Môn MAT1204 giới thiệu 3 mô hình dữ liệu cùng chuẩn hóa 1NF, 2NF và 3NF.",
    )
    result = _validate(raw, ctx)
    assert result.hus_answer is not None
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.dataset == "f3"
    assert "MAT1204" in result.reply


def test_f1_rejects_hallucinated_course_code() -> None:
    chunks = {
        "f1_1": _make_chunk_item(
            "f1_1",
            dataset="f1",
            text="Sinh viên tốt nghiệp có thể làm kỹ sư phần mềm hoặc chuyên viên phân tích dữ liệu.",
        ),
    }
    ctx = _make_ctx(chunks, dataset="f1")
    raw = _wire_reply(
        dataset="f1",
        used_chunk_ids=["f1_1"],
        reply_vi="Sinh viên cần học môn MAT9999 để làm kỹ sư phần mềm.",
    )
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"


@pytest.mark.parametrize("bad_code", ["MAT9999", "MAT 9999"])
def test_f3_rejects_hallucinated_course_code(bad_code: str) -> None:
    chunks = {
        "f3_1": _make_chunk_item(
            "f3_1",
            dataset="f3",
            version="QD3568-2023",
            text="Học phần tập trung vào đại số quan hệ và ngôn ngữ truy vấn SQL.",
            metadata={"course_code": "MAT1204", "course_name": "Nhập môn cơ sở dữ liệu"},
        ),
    }
    ctx = _make_ctx(chunks, dataset="f3", allow_generated_reference=True)
    raw = _wire_reply(
        dataset="f3",
        used_chunk_ids=["f3_1"],
        reply_vi=f"Môn MAT1204 liên quan trực tiếp đến {bad_code} về truy vấn SQL.",
    )
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"


def test_f1_rejects_hallucinated_number_even_when_in_question() -> None:
    chunks = {
        "f1_1": _make_chunk_item(
            "f1_1",
            dataset="f1",
            text="Chương trình đào tạo chuẩn yêu cầu 129 tín chỉ.",
        ),
    }
    ctx = _make_ctx(chunks, dataset="f1", question="Chương trình có phải 140 tín chỉ không?")
    raw = _wire_reply(
        dataset="f1",
        used_chunk_ids=["f1_1"],
        reply_vi="Chương trình yêu cầu 140 tín chỉ để tốt nghiệp.",
    )
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"


def test_f3_rejects_hallucinated_number() -> None:
    chunks = {
        "f3_1": _make_chunk_item(
            "f3_1",
            dataset="f3",
            version="QD3568-2023",
            text="Học phần giới thiệu cấu trúc cây nhị phân và đồ thị cơ bản.",
            metadata={"course_code": "MAT3507", "course_name": "Cấu trúc dữ liệu"},
        ),
    }
    ctx = _make_ctx(chunks, dataset="f3", allow_generated_reference=True)
    raw = _wire_reply(
        dataset="f3",
        used_chunk_ids=["f3_1"],
        reply_vi="Môn MAT3507 gồm 45 giờ lý thuyết về cây nhị phân và đồ thị.",
    )
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"


@pytest.mark.parametrize("dataset", ["f1", "f3"])
def test_allows_markdown_numbered_bullets_without_false_positive(dataset: str) -> None:
    ref_id = f"{dataset}_1"
    meta = {"course_code": "MAT1204", "course_name": "Cơ sở dữ liệu"} if dataset == "f3" else {}
    chunks = {
        ref_id: _make_chunk_item(
            ref_id,
            dataset=dataset,
            text="Các hướng chính gồm kỹ sư phần mềm, phân tích dữ liệu và nghiên cứu khoa học.",
            version="QD3568-2023" if dataset == "f3" else "2023",
            metadata=meta,
        ),
    }
    ctx = _make_ctx(chunks, dataset=dataset, allow_generated_reference=True)
    reply_vi = (
        "Các nội dung chính gồm:\n"
        "1. Kỹ sư phần mềm\n"
        "2. Phân tích dữ liệu\n"
        "  3) Nghiên cứu khoa học"
    )
    raw = _wire_reply(dataset=dataset, used_chunk_ids=[ref_id], reply_vi=reply_vi)
    result = _validate(raw, ctx)
    assert result.hus_answer is not None
    assert result.hus_answer.status == "answered"


def test_rejects_hallucinated_number_inside_markdown_numbered_bullet() -> None:
    chunks = {
        "f1_1": _make_chunk_item(
            "f1_1",
            dataset="f1",
            text="Cơ hội việc làm gồm kỹ sư phần mềm và chuyên viên dữ liệu.",
        ),
    }
    ctx = _make_ctx(chunks, dataset="f1")
    reply_vi = (
        "Các vị trí việc làm:\n"
        "1. Kỹ sư phần mềm với thu nhập 50 triệu\n"
        "2. Chuyên viên dữ liệu"
    )
    raw = _wire_reply(dataset="f1", used_chunk_ids=["f1_1"], reply_vi=reply_vi)
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"


def test_rejects_atoms_from_uncited_chunk() -> None:
    chunks = {
        "f1_1": _make_chunk_item(
            "f1_1",
            dataset="f1",
            text="Sinh viên tốt nghiệp có thể làm kỹ sư phần mềm.",
        ),
        "f1_2": _make_chunk_item(
            "f1_2",
            dataset="f1",
            text="Tổng số tín chỉ toàn khóa là 129 tín chỉ.",
        ),
    }
    ctx = _make_ctx(chunks, dataset="f1")
    raw = _wire_reply(
        dataset="f1",
        used_chunk_ids=["f1_1"],
        reply_vi="Sinh viên học 129 tín chỉ để làm kỹ sư phần mềm.",
    )
    with pytest.raises(HUSLLMError) as exc_info:
        _validate(raw, ctx)
    assert exc_info.value.code == "evidence_coverage"
    assert exc_info.value.diagnostic is not None
    assert exc_info.value.diagnostic.stage == "output_atoms"
