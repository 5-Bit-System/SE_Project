"""End-to-end LangGraph workflow, linear retrieve-to-answer, checkpointer, and zero-LLM retrieve tests."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.retriever import HUSHybridRetriever
from app.hus.graph.schemas import RouteDecision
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
    def __init__(self, *, routes=None, replies=None):
        self._routes = iter(routes or [])
        self._replies = iter(replies or [])
        self.calls: list[str] = []
        self.router_histories: list[str] = []

    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(prompt_value: Any) -> Any:
            self.calls.append(schema.__name__)
            if schema is RouteDecision:
                self.router_histories.append(str(prompt_value))
                val = next(self._routes)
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


def test_f1_retrieves_and_generates_directly_without_grading_or_rewrite(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    llm = _ScriptedLLM(
        routes=[
            RouteDecision(
                route="f1",
                field="careers",
                standalone_query="cơ hội nghề nghiệp ngành Khoa học dữ liệu",
            )
        ],
        replies=["Sinh viên tốt nghiệp Khoa học dữ liệu có thể làm chuyên viên phân tích dữ liệu [1]."],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    res = invoke_chat(
        graph,
        HUSQuestion(question="Học KHDL ra trường làm gì?", major="data_science", version="QD3569-2023"),
        account_id="acc-linear",
    )
    assert res.generation_mode == "grounded_llm"
    assert llm.calls == ["RouteDecision", "generate"]
    assert res.hus_answer and res.hus_answer.citations


def test_empty_retrieval_routes_directly_to_no_information(
    rag_data: HUSRAGData, resolver: CitationResolver, monkeypatch
):
    monkeypatch.setattr(HUSHybridRetriever, "invoke", lambda self, _query: [])
    llm = _ScriptedLLM(
        routes=[RouteDecision(route="f1", field="introduction", standalone_query="Giới thiệu ngành Khoa học dữ liệu")],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    res = invoke_chat(
        graph,
        HUSQuestion(question="Giới thiệu KHDL", major="data_science", version="QD3569-2023"),
        account_id="acc-empty",
    )
    assert llm.calls == ["RouteDecision"]
    assert res.hus_answer and res.hus_answer.status == "no_information"
    assert res.hus_answer.diagnostic and res.hus_answer.diagnostic.code == "retrieval_empty"
    assert res.hus_answer.citations == []


@pytest.mark.parametrize(
    ("question", "consent", "dataset", "diagnostic"),
    [
        ("giải tích 3 học như thế nào", True, "f3", None),
        ("giải tích 3 học như thế nào", False, None, "permission_required"),
        ("Giải tích 3 có bao nhiêu tín chỉ?", True, "f2", None),
        ("Lịch học Giải tích 3 như thế nào?", True, None, "unsupported_operation"),
        ("Tỷ lệ điểm Giải tích 3 như thế nào?", True, None, "evidence_unavailable"),
    ],
)
def test_scoped_course_content_routing(rag_data, resolver, question, consent, dataset, diagnostic):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=None), checkpointer=MemorySaver())
    answer = invoke_chat(
        graph,
        HUSQuestion(question=question, major="computer_science", version="QD3568-2023",
                    allow_generated_reference=consent),
        account_id="beta",
    ).hus_answer
    assert answer and answer.dataset == dataset
    if diagnostic:
        assert answer.diagnostic and answer.diagnostic.code == diagnostic
    else:
        assert answer.status == "answered" and answer.facts["course_code"] == "MAT2503"
        assert answer.citations


@pytest.mark.parametrize("route", [
    RouteDecision(route="f2", field="course_info", course_code="MAT2503", standalone_query="Giải tích 3"),
    RuntimeError("provider unavailable"),
])
def test_scoped_content_does_not_depend_on_router(rag_data, resolver, route):
    llm = _ScriptedLLM(routes=[route], replies=[RuntimeError("provider unavailable")])
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    answer = invoke_chat(
        graph,
        HUSQuestion(question="giải tích 3 học như thế nào", major="computer_science", version="QD3568-2023",
                    allow_generated_reference=True),
        account_id="beta",
    ).hus_answer
    assert answer and answer.dataset == "f3" and answer.status == "answered"
    assert answer.facts["course_code"] == "MAT2503" and answer.citations
    assert llm.calls == ["generate"]


@pytest.mark.parametrize("question", [
    "môn đại số tuyến tính bao nhiêu tín chỉ, môn tiên quyết là gì",
    "MAT2400 bao nhiêu tín chỉ, môn tiên quyết là gì?",
    "Tiên quyết của MAT2400 là gì, và có bao nhiêu tín chỉ?",
])
def test_credits_and_prerequisite_on_one_course(rag_data, resolver, question):
    llm = _ScriptedLLM()
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=llm), checkpointer=MemorySaver())
    answer = invoke_chat(
        graph, HUSQuestion(question=question, major="computer_science", version="QD3568-2023"), account_id="beta"
    ).hus_answer
    assert answer and answer.dataset == "f2" and answer.status == "answered"
    assert answer.facts["course_code"] == "MAT2400"
    assert answer.facts["value"] == {"credits": 5, "prerequisites": [None]}
    assert answer.facts["prerequisite_status"] == "unknown"
    assert "5 tín chỉ" in answer.reply and "Chưa rõ từ nguồn" in answer.reply
    assert len(answer.citations) == 1 and "MAT2400" in answer.citations[0].quote
    assert llm.calls == []


@pytest.mark.parametrize("question", [
    "MAT2400 bao nhiêu tín chỉ, MAT3507 tiên quyết gì?",
    "Đại số tuyến tính bao nhiêu tín chỉ, tiên quyết của Cơ sở dữ liệu là gì?",
    "MAT2400 bao nhiêu tín chỉ, tiên quyết của Cơ sở dữ liệu là gì?",
    "MAT2400 có tên gì, bao nhiêu tín chỉ và tiên quyết gì?",
])
def test_course_pair_must_have_one_subject_and_only_two_fields(rag_data, resolver, question):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=None), checkpointer=MemorySaver())
    answer = invoke_chat(
        graph, HUSQuestion(question=question, major="computer_science", version="QD3568-2023"), account_id="beta"
    ).hus_answer
    assert answer and answer.status == "needs_clarification" and not answer.citations
    assert answer.diagnostic and answer.diagnostic.code == "unsupported_operation"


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


@pytest.mark.parametrize("question", [
    "môn tiên quyết là gì",
    "môn đó có điều kiện tiên quyết không?",
    "môn này có bao nhiêu tín chỉ?",
])
def test_course_followup_at_history_boundary(rag_data, resolver, question):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=None), checkpointer=MemorySaver())

    def ask(text, account):
        return invoke_chat(graph, HUSQuestion(
            question=text, major="computer_science", version="QD3568-2023",
        ), account_id=account).hus_answer

    for account, intervening_turns in [("recent", 2), ("expired", 3)]:
        ask("Đại số tuyến tính có mấy tín chỉ?", account)
        for _ in range(intervening_turns):
            ask("Xin chào", account)
        answer = ask(question, account)
        assert answer
        if account == "recent":
            assert answer.dataset == "f2" and answer.facts["course_code"] == "MAT2400"
            assert answer.facts["prerequisite_status"] == "unknown"
        else:
            assert answer.status == "needs_clarification" and not answer.citations


def test_course_followup_does_not_cross_context(rag_data, resolver):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=None), checkpointer=MemorySaver())

    def ask(text, *, version="QD3568-2023", major="computer_science", account="beta", conversation_id=None):
        return invoke_chat(graph, HUSQuestion(question=text, major=major, version=version),
                           account_id=account, conversation_id=conversation_id).hus_answer

    assert ask("Đại số tuyến tính có mấy tín chỉ?").facts["course_code"] == "MAT2400"
    for options in [
        {"account": "other"}, {"conversation_id": UUID(int=1)},
        {"major": "data_science", "version": "QD3569-2023"}, {"version": "QD3568-2022"},
    ]:
        answer = ask("môn tiên quyết là gì", **options)
        assert answer and answer.status == "needs_clarification" and not answer.citations

    assert ask("MAT3507 bao nhiêu tín chỉ?").facts["course_code"] == "MAT3507"
    assert ask("môn tiên quyết là gì").facts["course_code"] == "MAT3507"
    ask("MAT2400 và MAT3507 bao nhiêu tín chỉ?")
    answer = ask("môn tiên quyết là gì")
    assert answer and answer.status == "needs_clarification" and not answer.citations


def test_curriculum_structure_uses_source_groups(rag_data, resolver):
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=None), checkpointer=MemorySaver())
    scope = {"major": "computer_science", "version": "QD3568-2023"}
    req = HUSQuestion(question="cho tôi biết khung chương trình gồm những gì", **scope)
    result = invoke_chat(graph, req, account_id="beta")
    answer = result.hus_answer
    assert answer and answer.dataset == "f2" and answer.facts["field"] == "program_groups"
    source = rag_data.f2_group_rules(**scope)[0]
    assert answer.facts["value"][0]["group_key"] == source["group_key"]
    assert source["group_title"] in answer.reply
    assert answer.citations and all(c.dataset == "f2" for c in answer.citations)

    objectives = invoke_chat(graph, req.model_copy(update={"question": "Mục tiêu của chương trình đào tạo"}),
                             account_id="beta").hus_answer
    assert objectives and objectives.dataset == "f1"


def test_f1_page_markers_stay_out_of_answer_and_context(rag_data, resolver):
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=None)
    req = HUSQuestion(question="Mục tiêu của chương trình đào tạo", major="computer_science", version="QD3568-2023")
    state = {"request": req.model_dump(), "route": "f1", "version": req.version, "field": "objectives"}
    state.update(nodes.hybrid_retrieve(state))
    citations, context, _ = nodes._build_citations_and_context(state)
    reply = nodes.generate_answer(state)["reply"]
    assert "<!-- Page " not in context and "<!-- Page " not in reply
    assert "Mục tiêu" in reply and citations
    assert all(c.locator for c in citations)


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
