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
