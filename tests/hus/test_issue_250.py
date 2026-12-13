"""Issue #250: beta feedback BL-002, BL-004, BL-006, BL-007 reproduced on production (no LLM)."""

from __future__ import annotations

import pytest
from langchain_core.documents import Document
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion

# Chunk text as returned on production for "Mục tiêu của chương trình đào tạo là gì?" (QD3568-2023).
PDF_CHUNK = """2. Mục tiêu của chương trình đào tạo
Mục tiêu chung của chương trình Máy tính và Khoa học Thông tin chất lượng
cao (MT&KHTT CLC) là đào tạo nguồn nhân lực chất lượng cao, có tính cạnh tranh
cao trên thị trường lao động trong thời kì hội nhập kinh tế khu vực và thế giới.
Chương trình MT&KHTT CLC là chương trình đào tạo được đầu tư ưu tiên với
môi trường quản lý, giảng dạy, học tập hiện đại tiên tiến hiệu quả, cùng với đội ngũ
tham gia của các chuyên gia và doanh nghiệp thuộc lĩnh vực MT&KHTT trong quá
4

trình đào tạo, qua đó nâng cao khả năng làm việc thực tế và cơ hội tuyển dụng cho
sinh viên sau tốt nghiệp. Từ đó, đảm bảo được mục tiêu
đào tạo cụ thể như sau:
+ Chương trình đào tạo MT&KHTT CLC trang bị cho sinh viên kiến thức, trình
độ chuyên môn tốt, các kiến thức và kỹ năng sâu về MT&KHTT.
+ Nâng cao trình độ tiếng Anh, đặc biệt là tiếng Anh sử dụng trong chuyên môn
cho sinh viên."""

# Short-line list as stored for F3 reference overviews: each topic must stay on its own line.
TOPIC_LIST = """Các chủ đề tham khảo:

Dãy và tổng vô hạn
Tiêu chuẩn hội tụ và phần đuôi
Chuỗi hàm và hội tụ đều"""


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


def _extractive(nodes, text):
    return nodes._extractive_reply({"retrieved_docs": [Document(page_content=text, metadata={})]}, [], [])["reply"]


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
