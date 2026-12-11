"""End-to-end LangGraph workflow, Corrective RAG loop, checkpointer, and zero-LLM retrieve tests."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.schemas import GradeDecision, RewrittenQuery, RouteDecision
from app.hus.graph.workflow import (
    build_hus_rag_graph,
    clear_thread_history,
    get_thread_history,
    invoke_chat,
    retrieve_hybrid_bundle,
    thread_id_for,
)
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion


class _ScriptedLLM:
    def __init__(self, *, routes=None, grades=None, rewrites=None, replies=None):
        self._routes = iter(routes or [])
        self._grades = iter(grades or [])
        self._rewrites = iter(rewrites or [])
        self._replies = iter(replies or [])
        self.calls: list[str] = []
        self.router_histories: list[str] = []

    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(prompt_value: Any) -> Any:
            self.calls.append(schema.__name__)
            if schema is RouteDecision:
                self.router_histories.append(str(prompt_value))
                val = next(self._routes)
            elif schema is GradeDecision:
                val = next(self._grades)
            elif schema is RewrittenQuery:
                val = next(self._rewrites)
            else:
                raise AssertionError(schema)
            if isinstance(val, Exception):
                raise val
            return val

        return RunnableLambda(_call)

    def invoke(self, _prompt_value: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
        self.calls.append("generate")
        val = next(self._replies)
        if isinstance(val, Exception):
            raise val
        return AIMessage(content=val)


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def resolver(rag_data: HUSRAGData) -> CitationResolver:
    return CitationResolver(rag_data)


def test_basic_chat_bypasses_llm_and_persists_turn(rag_data: HUSRAGData, resolver: CitationResolver):
    llm = _ScriptedLLM()
    saver = MemorySaver()
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=saver)

    res = invoke_chat(graph, HUSQuestion(question="Xin chào", major="data_science"), account_id="acc-1")
    assert res.mode == "basic_chat"
    assert llm.calls == []

    history = get_thread_history(graph, account_id="acc-1", major="data_science")
    assert len(history) == 2
    assert history[0].role == "user" and history[0].reply == "Xin chào"
    assert history[1].role == "assistant"


def test_f2_fast_path_uses_zero_llm_calls_and_persists_history(rag_data: HUSRAGData, resolver: CitationResolver):
    llm = _ScriptedLLM()
    saver = MemorySaver()
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=saver)

    res = invoke_chat(
        graph,
        HUSQuestion(question="MAT3507 có bao nhiêu tín chỉ?", major="computer_science", version="QD3568-2023"),
        account_id="acc-fast",
    )
    assert res.mode == "hus_rag" and res.generation_mode == "extractive"
    assert llm.calls == []
    assert "4 tín chỉ" in res.reply
    assert res.hus_answer and res.hus_answer.facts["value"] == 4
    assert res.hus_answer.citations

    history = get_thread_history(graph, account_id="acc-fast", major="computer_science")
    assert len(history) == 2
    assert "MAT3507" in history[0].reply


@pytest.mark.parametrize("with_llm", [False, True])
def test_prerequisite_wording_and_course_followup(rag_data, resolver, with_llm):
    llm = _ScriptedLLM() if with_llm else None
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())

    def ask(question, account_id="student"):
        return invoke_chat(
            graph,
            HUSQuestion(question=question, major="computer_science", version="QD3568-2023"),
            account_id=account_id,
        )

    prerequisites = ask("MAT3507 cần học môn gì trước?")
    assert prerequisites.hus_answer.facts["field"] == "prerequisites"
    assert "MAT2505" in prerequisites.reply
    followup = ask("Môn đó có bao nhiêu tín chỉ?")
    assert followup.hus_answer.facts["course_code"] == "MAT3507"
    assert followup.hus_answer.facts["value"] == 4
    isolated = ask("Môn đó có bao nhiêu tín chỉ?", account_id="other")
    assert isolated.hus_answer.status == "needs_clarification"
    if llm is not None:
        assert llm.calls == []


def test_f2_course_lookup_grounded_generation_and_fallback(rag_data: HUSRAGData, resolver: CitationResolver):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(route="f2", field="course_info", course_code="MAT3507", standalone_query="Thông tin MAT3507"),
            RouteDecision(route="f2", field="course_info", course_code="MAT3507", standalone_query="Thông tin MAT3507"),
        ],
        replies=[
            "Học phần MAT3507 (Cơ sở dữ liệu) có 4 tín chỉ [1].",
            RuntimeError("503 UNAVAILABLE"),
        ],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    req = HUSQuestion(question="Cho mình thông tin về học phần MAT3507?", major="computer_science", version="QD3568-2023")

    res1 = invoke_chat(graph, req, account_id="acc-f2")
    assert res1.mode == "hus_rag" and res1.generation_mode == "grounded_llm"
    assert "4 tín chỉ" in res1.reply
    assert res1.hus_answer and res1.hus_answer.citations

    res2 = invoke_chat(graph, req, account_id="acc-f2")
    assert res2.generation_mode == "extractive"
    assert "4 tín chỉ" in res2.reply


def test_corrective_rag_rewrites_once_and_succeeds(rag_data: HUSRAGData, resolver: CitationResolver):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(
                route="f1",
                field="careers",
                standalone_query="ra trường làm gì ngành Khoa học dữ liệu",
            )
        ],
        grades=[
            GradeDecision(relevant_indices=[], sufficient=False, reason="Thiếu từ khóa nghề nghiệp"),
            GradeDecision(relevant_indices=[1], sufficient=True, reason="Khớp cơ hội việc làm"),
        ],
        rewrites=[RewrittenQuery(rewritten_query="cơ hội nghề nghiệp việc làm ngành Khoa học dữ liệu")],
        replies=["Sinh viên tốt nghiệp Khoa học dữ liệu có thể làm chuyên viên phân tích dữ liệu [1]."],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    res = invoke_chat(
        graph,
        HUSQuestion(question="Học KHDL ra trường làm gì?", major="data_science", version="QD3569-2023"),
        account_id="acc-crag",
    )
    assert res.generation_mode == "grounded_llm"
    assert llm.calls.count("RewrittenQuery") == 1
    assert llm.calls.count("GradeDecision") == 2
    assert res.hus_answer and res.hus_answer.citations


def test_corrective_rag_stops_after_one_rewrite(rag_data: HUSRAGData, resolver: CitationResolver):
    llm = _ScriptedLLM(
        routes=[RouteDecision(route="f1", field="introduction", standalone_query="Giới thiệu ngành Khoa học dữ liệu")],
        grades=[
            GradeDecision(relevant_indices=[], sufficient=False, reason="Lượt 1 chưa đạt"),
            GradeDecision(relevant_indices=[], sufficient=False, reason="Lượt 2 vẫn chưa đạt"),
        ],
        rewrites=[RewrittenQuery(rewritten_query="Tổng quan chương trình Khoa học dữ liệu")],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    res = invoke_chat(
        graph,
        HUSQuestion(question="Giới thiệu KHDL", major="data_science", version="QD3569-2023"),
        account_id="acc-stop",
    )
    assert llm.calls.count("RewrittenQuery") == 1
    assert llm.calls.count("GradeDecision") == 2
    assert res.hus_answer and res.hus_answer.status == "no_information"
    assert res.hus_answer.diagnostic and res.hus_answer.diagnostic.code == "evidence_rejected"


def test_python_guardrails_override_llm_router_f3_and_invalid_course(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(route="f3", field="content", course_code="MAT3533", standalone_query="Nội dung MAT3533"),
            RouteDecision(route="f3", field="content", course_code="ZZZ9999", standalone_query="Nội dung ZZZ9999"),
        ]
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())

    r1 = invoke_chat(
        graph,
        HUSQuestion(
            question="Nội dung MAT3533?",
            major="computer_science",
            version="QD3568-2023",
            allow_generated_reference=False,
        ),
        account_id="acc-guard",
    )
    assert r1.hus_answer and r1.hus_answer.status == "needs_clarification"
    assert r1.hus_answer.diagnostic and r1.hus_answer.diagnostic.code == "permission_required"
    assert r1.hus_answer.citations == []

    r2 = invoke_chat(
        graph,
        HUSQuestion(
            question="Nội dung ZZZ9999?",
            major="computer_science",
            version="QD3568-2023",
            allow_generated_reference=True,
        ),
        account_id="acc-guard",
    )
    assert r2.hus_answer and r2.hus_answer.status == "no_information"
    assert r2.hus_answer.citations == []


def test_ephemeral_state_resets_between_turns_and_isolates_threads(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(route="f1", field="introduction", standalone_query="Giới thiệu ngành Khoa học máy tính"),
        ],
        grades=[GradeDecision(relevant_indices=[1], sufficient=True, reason="khớp")],
        replies=[
            "Ngành Khoa học máy tính và thông tin đào tạo kiến thức nền tảng [1].",
        ],
    )
    saver = MemorySaver()
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=saver)

    t1 = invoke_chat(
        graph,
        HUSQuestion(question="MAT3533 mấy tín?", major="computer_science", version="QD3568-2023"),
        account_id="user-A",
    )
    assert t1.hus_answer and t1.hus_answer.dataset == "f2"
    assert t1.generation_mode == "extractive"  # 0-LLM F2 fast-path

    t2 = invoke_chat(
        graph,
        HUSQuestion(question="Giới thiệu ngành Khoa học máy tính", major="computer_science", version="QD3568-2023"),
        account_id="user-A",
    )
    assert t2.hus_answer and t2.hus_answer.dataset == "f1"
    # Turn 2 router saw Turn 1 history (persisted by fast-path), yet Turn 2 did NOT bleed MAT3533 into F1 state
    assert "MAT3533" in llm.router_histories[0]
    assert all(c.dataset == "f1" for c in t2.hus_answer.citations)

    # Cross-account & cross-major isolation
    assert thread_id_for("user-A", "computer_science") == "hus:user-A:computer_science"
    assert len(get_thread_history(graph, account_id="user-A", major="computer_science")) == 4
    assert get_thread_history(graph, account_id="user-B", major="computer_science") == []
    assert get_thread_history(graph, account_id="user-A", major="data_science") == []

    clear_thread_history(saver, account_id="user-A", major="computer_science")
    assert get_thread_history(graph, account_id="user-A", major="computer_science") == []


def test_retrieve_hybrid_bundle_uses_zero_chat_llm_calls(rag_data: HUSRAGData, resolver: CitationResolver):
    req = HUSQuestion(
        question="Môn CSDL có bao nhiêu tín chỉ?",
        major="computer_science",
        version="QD3568-2023",
        allow_generated_reference=True,
    )
    bundle = retrieve_hybrid_bundle(rag_data, resolver, req, vector_store=None, top_k=5)
    assert bundle.intent_source == "hybrid"
    assert bundle.resolved_course_code == "MAT3507"
    assert bundle.structured_data["course"]["credits"] == 4
    assert len(bundle.top_k_chunks) >= 1


def test_post_generation_guard_rejects_fabricated_citations_and_altered_f2_numbers(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(route="f2", field="course_info", course_code="MAT3507", standalone_query="Thông tin MAT3507"),
            RouteDecision(route="f2", field="course_info", course_code="MAT3507", standalone_query="Thông tin MAT3507"),
            RouteDecision(route="f2", field="course_info", course_code="MAT3507", standalone_query="Thông tin MAT3507"),
        ],
        replies=[
            "MAT3507 có 4 tín chỉ [9].",  # fabricated citation [9] > len(citations)
            "MAT3507 có 9 tín chỉ [1].",  # altered F2 credits (4 -> 9)
            "MAT3507 (Cơ sở dữ liệu) có 4 tín chỉ [1].",  # valid
        ],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    req = HUSQuestion(question="Cho mình thông tin về học phần MAT3507?", major="computer_science", version="QD3568-2023")

    r_bad_cit = invoke_chat(graph, req, account_id="acc-post-1")
    assert r_bad_cit.generation_mode == "extractive"
    assert "4 tín chỉ" in r_bad_cit.reply and "[9]" not in r_bad_cit.reply

    r_bad_num = invoke_chat(graph, req, account_id="acc-post-2")
    assert r_bad_num.generation_mode == "extractive"
    assert "4 tín chỉ" in r_bad_num.reply

    r_ok = invoke_chat(graph, req, account_id="acc-post-3")
    assert r_ok.generation_mode == "grounded_llm"
    assert "4 tín chỉ" in r_ok.reply
