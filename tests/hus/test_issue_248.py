"""Issue #248: chatbot failures reproduced in the UI with Playwright (deterministic graph path, no LLM)."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion

VERSION = {"mathematics": "QD3565-2023", "mathematics_informatics": "QD3567-2023",
           "computer_science": "QD3568-2023", "data_science": "QD3569-2023"}


@pytest.fixture(scope="module")
def graph():
    data = HUSRAGData.load_current()
    return build_hus_rag_graph(HUSGraphNodes(data, CitationResolver(data), chat_model=None), checkpointer=MemorySaver())


def ask(graph, question, major):
    res = invoke_chat(graph, HUSQuestion(question=question, major=major, version=VERSION[major]), account_id="i248")
    return res.hus_answer


# B1: knowledge group named by title, not by key
@pytest.mark.parametrize("question,major,key,minimum", [
    ("Nhóm định hướng Cơ học yêu cầu tối thiểu bao nhiêu tín chỉ?", "mathematics", "V.2.3", "15 tín chỉ"),
    ("Nhóm tự chọn về kĩ năng phần mềm yêu cầu tối thiểu bao nhiêu tín chỉ?", "computer_science", "V.2.1", "4 tín chỉ"),
    ("Nhóm định hướng Toán lý thuyết yêu cầu tối thiểu bao nhiêu tín chỉ?", "mathematics", "V.2.1", "15 tín chỉ"),
])
def test_group_resolved_from_its_title(graph, question, major, key, minimum):
    ans = ask(graph, question, major)
    assert ans.status == "answered" and ans.dataset == "f2"
    assert f"Nhóm {key}" in ans.reply and minimum in ans.reply


def test_group_title_lists_its_courses(graph):
    ans = ask(graph, "Nhóm tự chọn về Thống kê và Khai phá dữ liệu có những môn nào?", "data_science")
    assert ans.status == "answered" and "Nhóm V.2.3" in ans.reply
    assert all(code in ans.reply for code in ("MAT3386", "MAT3387", "MAT3388", "MAT3389", "MAT3534"))


def test_program_total_is_not_mistaken_for_a_group(graph):
    ans = ask(graph, "Tổng số tín chỉ của chương trình là bao nhiêu?", "mathematics")
    assert ans.status == "answered" and "135" in ans.reply and "Nhóm" not in ans.reply


# B2: which courses require X (reverse prerequisite)
def test_courses_requiring_a_named_course(graph):
    ans = ask(graph, "Những học phần nào có tiên quyết là Lập trình hướng đối tượng?", "mathematics_informatics")
    assert ans.status == "answered" and ans.facts["field"] == "dependents"
    assert all(code in ans.reply for code in ("MAT3359", "MAT3371", "MAT3508", "MAT3531", "MAT3565"))


def test_courses_that_must_be_taken_after(graph):
    ans = ask(graph, "Những môn nào phải học Xác suất - Thống kê trước?", "data_science")
    assert ans.status == "answered" and ans.facts["field"] == "dependents"
    expected = ("MAT3379", "MAT3386", "MAT3387", "MAT3388", "MAT3389", "MAT3392", "MAT3395", "MAT3533", "MAT3534", "MAT3535")
    assert all(code in ans.reply for code in expected)


@pytest.mark.parametrize("question", ["MAT3514 cần học môn nào trước?", "Môn nào là tiên quyết của MAT3514?"])
def test_forward_prerequisite_questions_are_unchanged(graph, question):
    ans = ask(graph, question, "mathematics_informatics")
    assert ans.status == "answered" and ans.facts["field"] == "prerequisites" and "MAT2505" in ans.reply


# B3: abbreviated or differently spaced course names
@pytest.mark.parametrize("question,major,code,prereq", [
    ("mk muốn hỏi môn khai phá dl có tiên quyết k ạ", "data_science", "MAT3534", ("MAT3507", "MAT2323")),
    ("Học phần Tô pô đại cương cần học trước j", "mathematics", "MAT3305", ("MAT2302",)),
])
def test_abbreviated_course_names_resolve(graph, question, major, code, prereq):
    ans = ask(graph, question, major)
    assert ans.status == "answered" and ans.facts["course_code"] == code
    assert all(p in ans.reply for p in prereq)


# B4: compare the credits of two courses
def test_two_course_credit_comparison(graph):
    ans = ask(graph, "MAT3514 và MAT3504 môn nào nhiều tín chỉ hơn?", "mathematics_informatics")
    assert ans.status == "answered" and ans.dataset == "f2"
    assert "MAT3514" in ans.reply and "4 tín chỉ" in ans.reply
    assert "MAT3504" in ans.reply and "3 tín chỉ" in ans.reply


def test_two_course_prerequisites_still_unsupported(graph):
    ans = ask(graph, "MAT3514 và MAT3504 có tiên quyết gì?", "mathematics_informatics")
    assert ans.status == "needs_clarification"


# B5: a qualified name that is not a course in the program
def test_unknown_qualified_course_is_not_mapped_to_base_course(graph):
    ans = ask(graph, "Môn Học máy nâng cao có mã học phần gì, mấy tín chỉ?", "computer_science")
    assert ans.status == "no_information" and "MAT3533" not in ans.reply


@pytest.mark.parametrize("question,major,code", [
    ("Tối ưu hóa nâng cao mấy tín chỉ?", "mathematics", "MAT3360"),
    ("Học máy mấy tín chỉ?", "computer_science", "MAT3533"),
])
def test_real_course_names_still_resolve(graph, question, major, code):
    ans = ask(graph, question, major)
    assert ans.status == "answered" and ans.facts["course_code"] == code
