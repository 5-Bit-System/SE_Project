"""Issue #250: beta feedback BL-002, BL-004, BL-006, BL-007 reproduced on production (no LLM)."""

from __future__ import annotations

import pytest
from langchain_core.documents import Document
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.hus.release_text import strip_page_markers
from app.hus.retrieval import _body
from app.schemas.hus import HUSQuestion

F1_GOALS_CHUNK = "a434674194e7e8479130328b923bf7a3"  # QD3568 "2. Mục tiêu của chương trình đào tạo"
F1_DOCX_GOALS_CHUNK = "c7ba6206d0dd89a4366c16fa118134d9"  # docx quote starting "## 2. Mục tiêu của chương trình đào tạo"
F3_TOPICS_CHUNK = "0163387817f3140d8e885cf23f36b4bf"  # F3 reference overview with a topic list


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def nodes(rag_data):
    return HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None)


@pytest.fixture()
def ask(nodes):
    graph = build_hus_rag_graph(nodes, checkpointer=MemorySaver())

    def _ask(question, *, major="computer_science", version="QD3568-2023"):
        return invoke_chat(
            graph,
            HUSQuestion(question=question, major=major, version=version, allow_generated_reference=True),
            account_id="i250",
        ).hus_answer

    return _ask


def _extractive(nodes, chunk_id):
    chunk = nodes._chunk_by_id[chunk_id]
    doc = Document(page_content=strip_page_markers(_body(chunk)), metadata={"chunk_id": chunk_id})
    return doc.page_content, nodes._extractive_reply({"retrieved_docs": [doc]}, [], [])["reply"]


# BL-002: extractive F1 answers keep PDF hard wraps and page numbers
def test_extractive_f1_reply_joins_pdf_wrapped_lines(nodes):
    source, reply = _extractive(nodes, F1_GOALS_CHUNK)
    assert "\n4\n" in source  # page number inside the paragraph, as seen on production
    assert ("Mục tiêu chung của chương trình Máy tính và Khoa học Thông tin chất lượng cao (MT&KHTT CLC) "
            "là đào tạo nguồn nhân lực") in reply
    assert "trong quá trình đào tạo, qua đó" in reply
    assert not any(line.strip().isdigit() for line in reply.splitlines())


def test_extractive_f1_reply_keeps_headings_and_bullets(nodes):
    source, reply = _extractive(nodes, F1_GOALS_CHUNK)
    assert reply.splitlines()[0] == "[1] " + source.splitlines()[0]
    count = lambda text: sum(line.startswith("+ ") for line in text.splitlines())  # noqa: E731
    assert count(reply) == count(source) > 0


def test_extractive_f1_reply_shows_markdown_headings_as_text(nodes):
    source, reply = _extractive(nodes, F1_DOCX_GOALS_CHUNK)
    assert source.startswith("## 2. Mục tiêu của chương trình đào tạo")
    assert reply.startswith("[1] 2. Mục tiêu của chương trình đào tạo\n")
    for chunk_id, chunk in nodes._chunk_by_id.items():
        if chunk.dataset == "f1":
            _, reply = _extractive(nodes, chunk_id)
            assert not any(line.removeprefix("[1] ").startswith("#") for line in reply.splitlines()), chunk_id


def test_extractive_f3_reply_is_unchanged(nodes):
    source, reply = _extractive(nodes, F3_TOPICS_CHUNK)
    assert reply == "[1] " + source.strip()


# BL-004: course context lasts until another course is asked
def test_course_followup_survives_many_unrelated_turns(ask):
    assert ask("Giải tích 3 mấy tín chỉ?").facts["course_code"] == "MAT2503"
    for question in ["Tổng số tín chỉ của chương trình là bao nhiêu?", "Xin chào", "Xin chào", "Xin chào", "Xin chào"]:
        ask(question)
    answer = ask("môn đó có tiên quyết gì?")
    assert answer.status == "answered" and answer.facts["course_code"] == "MAT2503"


def test_course_followup_uses_the_latest_course(ask):
    ask("Giải tích 3 mấy tín chỉ?")
    ask("Đại số tuyến tính mấy tín chỉ?")
    ask("Xin chào")
    assert ask("môn đó có tiên quyết gì?").facts["course_code"] == "MAT2400"


def test_bare_how_to_study_followup_uses_previous_course(ask):
    ask("Giải tích 3 mấy tín chỉ?")
    answer = ask("học như thế nào ?")
    assert answer.status == "answered" and answer.dataset == "f3"
    assert answer.facts["course_code"] == "MAT2503"


def test_bare_how_to_study_without_course_still_asks(ask):
    assert ask("học như thế nào ?").status == "needs_clarification"


# BL-006 regression (fixed by #239): phrasing from the report
def test_named_course_how_to_study_is_f3(ask):
    answer = ask("tôi muốn biết đại số tuyến tính học như thế nào")
    assert answer.status == "answered" and answer.dataset == "f3" and answer.facts["course_code"] == "MAT2400"


# BL-007: prerequisites show the course name next to the code
def test_prerequisite_shows_course_name(ask):
    answer = ask("học phần tiên quyết của giải tích 3")
    assert answer.status == "answered" and "MAT2502 (Giải tích 2)" in answer.reply


def test_prerequisite_names_codes_from_other_programs(ask):
    reply = ask("Học máy cần học môn gì trước?").reply
    assert "MAT2406 (Thống kê ứng dụng)" in reply and "MAT2323 (Xác suất - Thống kê)" in reply
