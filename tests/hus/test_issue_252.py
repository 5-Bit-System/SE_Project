"""Regression tests for #252 (HUS RAG pipeline audit)."""

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.course_aliases import resolve_course_details
from app.hus.f2_lookup import lookup_f2_program_facts
from app.hus.graph.llm import ROUTER_PROMPT
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.vector_store import chunk_to_document
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion


@pytest.fixture(scope="module")
def rag_data():
    return HUSRAGData.load_current()


def _ask(graph, question, account="a", major="computer_science", version="QD3568-2023", **extra):
    return invoke_chat(graph, HUSQuestion(question=question, major=major, version=version, **extra), account_id=account)


# C: the post-check must catch a generated total that differs from the F2 program total
def test_generated_program_total_must_match_f2(rag_data):
    nodes = HUSGraphNodes(rag_data, CitationResolver(rag_data),
                          chat_model=FakeListChatModel(responses=["Chương trình yêu cầu tổng cộng 999 tín chỉ [1]."]))
    reply = _ask(build_hus_rag_graph(nodes, checkpointer=MemorySaver()), "CTĐT có bao nhiêu tín chỉ?")
    assert reply.generation_mode != "grounded_llm"
    assert "999" not in reply.reply


def test_generated_program_total_matching_f2_is_kept(rag_data):
    total = lookup_f2_program_facts(rag_data, major="computer_science", version="QD3568-2023")["credits_required"]
    nodes = HUSGraphNodes(rag_data, CitationResolver(rag_data),
                          chat_model=FakeListChatModel(responses=[f"Chương trình yêu cầu tổng cộng {total} tín chỉ [1]."]))
    reply = _ask(build_hus_rag_graph(nodes, checkpointer=MemorySaver()), "CTĐT có bao nhiêu tín chỉ?")
    assert reply.generation_mode == "grounded_llm" and f"{total} tín chỉ" in reply.reply


# B: chunks of one source document were merged into one citation that showed only the first chunk
KHDL_CAREER_CHUNKS = ["940a3740794040de84617af7e9aa78fd", "251ab61e0d6a58faa68914d59fa45516", "52b2b2acd330744f909bc2ea49cf5fb7"]


def test_each_retrieved_chunk_gets_its_own_citation(rag_data):
    nodes = HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None)
    state = {
        "request": HUSQuestion(question="nganh khdl ra truong lam gi duoc", major="data_science",
                               version="QD3569-2023").model_dump(mode="json"),
        "route": "f1", "field": "careers", "structured_facts": {},
        "retrieved_docs": [chunk_to_document(nodes._chunk_by_id[cid]) for cid in KHDL_CAREER_CHUNKS],
    }
    citations, context, _ = nodes._build_citations_and_context(state)
    assert [c.metadata["chunk_id"] for c in citations] == KHDL_CAREER_CHUNKS
    assert [c.citation_id for c in citations] == ["1", "2", "3"]
    assert all(f"[{n}] (f1/careers" in context for n in (1, 2, 3))
    assert any("Lập trình viên" in c.quote for c in citations)


# A: the LLM router sent "ngành bắt đầu tuyển sinh từ năm nào?" to out_of_scope (15/15 live runs)
def test_router_prompt_puts_program_history_in_f1_introduction():
    system = ROUTER_PROMPT.messages[0].prompt.template
    f1_line = next(line for line in system.splitlines() if line.startswith("- f1:"))
    assert "năm bắt đầu tuyển sinh" in f1_line and "introduction" in f1_line


# D: a clarification turn that already identified one course must keep it for the follow-up
def test_followup_after_clarification_keeps_the_course(rag_data):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None),
                                checkpointer=MemorySaver())
    ask = lambda q: _ask(graph, q, major="mathematics_informatics", version="QD3567-2023").hus_answer  # noqa: E731
    assert ask("Môn Phương trình đạo hàm riêng học những nội dung gì?").status == "needs_clarification"
    answer = ask("Vậy môn đó mấy tín chỉ?")
    assert answer.status == "answered" and answer.facts["course_code"] == "MAT3365"
    assert answer.facts["field"] == "credits" and answer.facts["value"] == 3


# E: a course named after "tiên quyết" is the premise to check, not a second subject course
@pytest.fixture(scope="module")
def offline_graph(rag_data):
    return build_hus_rag_graph(HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None),
                               checkpointer=MemorySaver())


def test_credits_and_prerequisite_premise_names_a_second_course(offline_graph):
    answer = _ask(offline_graph, "Tìm kiếm thông tin 4 tín chỉ và tiên quyết là Cơ sở dữ liệu đúng không?",
                  account="e1").hus_answer
    assert answer.status == "answered" and answer.dataset == "f2"
    assert answer.facts["course_code"] == "MAT3535"
    assert "3 tín chỉ" in answer.reply and "MAT3514" in answer.reply and "MAT2323" in answer.reply


def test_two_subject_courses_with_credits_and_prerequisites_still_refused(offline_graph):
    answer = _ask(offline_graph, "Tìm kiếm thông tin và Cơ sở dữ liệu có mấy tín chỉ và tiên quyết gì?",
                  account="e2").hus_answer
    assert answer.status == "needs_clarification"


# F: "nó" refers to the previous course, so "Những môn nào cần học nó trước?" asks for its dependents
def test_dependents_followup_with_pronoun(offline_graph):
    kw = {"account": "f1", "major": "mathematics_informatics", "version": "QD3567-2023"}
    _ask(offline_graph, "Cấu trúc dữ liệu và thuật toán mấy tín chỉ?", **kw)
    answer = _ask(offline_graph, "Những môn nào cần học nó trước?", **kw).hus_answer
    assert answer.status == "answered" and answer.dataset == "f2"
    assert "MAT3148" in answer.reply and "MAT3504" in answer.reply


def test_content_followup_with_pronoun(offline_graph):
    kw = {"account": "f2", "allow_generated_reference": True}
    _ask(offline_graph, "Cơ sở dữ liệu mấy tín chỉ?", **kw)
    answer = _ask(offline_graph, "Nó học những nội dung gì?", **kw).hus_answer
    assert answer.status == "answered" and answer.dataset == "f3" and answer.facts["course_code"] == "MAT3507"


def test_no_debt_question_is_not_a_pronoun_followup(offline_graph):
    _ask(offline_graph, "Cơ sở dữ liệu mấy tín chỉ?", account="f3")
    answer = _ask(offline_graph, "Nợ môn thì có được xét tốt nghiệp không?", account="f3").hus_answer
    assert answer.facts.get("course_code") is None and "MAT3507" not in answer.reply


# G: "Tin học có bao nhiêu" folds to "tin hoc co", the prefix of "Tin học cơ sở"
@pytest.mark.parametrize(("question", "expected"), [
    ("Khoa Toán - Cơ - Tin học có bao nhiêu giáo sư?", []),
    ("Tin học cơ sở mấy tín chỉ?", ["HUS1011"]),
    ("tin hoc co so may tin chi", ["HUS1011"]),
])
def test_fuzzy_title_prefix_respects_typed_accents(rag_data, question, expected):
    courses = rag_data.f2_courses(major="mathematics", version="QD3565-2023")
    assert [c["course_code"] for c in resolve_course_details(question, courses)] == expected


def test_router_prompt_keeps_program_statistics_out_of_scope():
    system = ROUTER_PROMPT.messages[0].prompt.template
    out_line = next(line for line in system.splitlines() if line.startswith("- out_of_scope:"))
    assert "tỷ lệ việc làm" in out_line and "số sinh viên" in out_line


# "So sánh vị trí việc làm…" went out_of_scope in 10/10 live runs once "tỷ lệ việc làm" was listed there
def test_router_prompt_keeps_career_positions_in_f1():
    system = ROUTER_PROMPT.messages[0].prompt.template
    f1_line = next(line for line in system.splitlines() if line.startswith("- f1:"))
    assert "vị trí việc làm" in f1_line and "so sánh" in f1_line


# The 2008 objectives chunk was retrieved, but its label had no year, so the LLM said "no information"
def test_f1_context_label_names_the_curriculum_year():
    rag_data = HUSRAGData.load_current(include_superseded=True)
    nodes = HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None)
    ids = ["ba1b006436207d86df58106033a3edf4", "f8458f2c9484aa0823f83faaa575004c"]  # 2008 advanced, unknown year
    state = {
        "request": HUSQuestion(question="Theo chương trình năm 2008, mục tiêu đào tạo ngành Toán học là gì?",
                               major="mathematics", version="QD3565-2023").model_dump(mode="json"),
        "route": "f1", "field": "objectives", "structured_facts": {},
        "retrieved_docs": [chunk_to_document(nodes._chunk_by_id[cid]) for cid in ids],
    }
    _, context, _ = nodes._build_citations_and_context(state)
    assert "[1] (f1/objectives - Chương trình tiên tiến 2008)" in context
    assert "[2] (f1/objectives - Chương trình chuẩn)" in context
