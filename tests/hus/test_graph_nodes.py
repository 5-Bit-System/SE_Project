"""Unit tests for LangGraph HUSRAGState and Corrective RAG nodes."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.schemas import GradeDecision, RewrittenQuery, RouteDecision
from app.hus.graph.state import MAX_HISTORY_MESSAGES, bounded_add_messages
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion


class _ScriptedModel:
    """Minimal fake chat model supporting both invoke() and with_structured_output()."""

    def __init__(self, *, routes=None, grades=None, rewrites=None, replies=None):
        self._routes = iter(routes or [])
        self._grades = iter(grades or [])
        self._rewrites = iter(rewrites or [])
        self._replies = iter(replies or [])
        self.calls: list[str] = []
        self.prompts: list[str] = []

    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(_input: Any) -> Any:
            self.calls.append(schema.__name__)
            if schema is RouteDecision:
                val = next(self._routes)
            elif schema is GradeDecision:
                val = next(self._grades)
            elif schema is RewrittenQuery:
                val = next(self._rewrites)
            else:
                raise AssertionError(f"Unexpected schema {schema}")
            if isinstance(val, Exception):
                raise val
            return val

        return RunnableLambda(_call)

    def invoke(self, _input: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
        self.calls.append("generate")
        self.prompts.append(_input.to_string() if hasattr(_input, "to_string") else str(_input))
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


def test_bounded_add_messages_caps_at_max():
    existing = [HumanMessage(content=f"m{i}") for i in range(MAX_HISTORY_MESSAGES)]
    updated = bounded_add_messages(existing, [HumanMessage(content="u"), AIMessage(content="a")])
    assert len(updated) == MAX_HISTORY_MESSAGES
    assert updated[-1].content == "a"


def test_input_guard_resets_ephemeral_handles_basic_chat_and_scope_conflict(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    model = _ScriptedModel()
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=model)

    req = HUSQuestion(question="Xin chào", major="data_science", version="QD3569-2023")
    state = {
        "request": req.model_dump(),
        "course_code": "MAT3533",
        "rewrite_count": 1,
        "retrieved_docs": [Document(page_content="stale")],
    }
    out = nodes.input_guard(state)
    assert out["mode"] == "basic_chat"
    assert out["route"] == "basic"
    assert out["course_code"] is None
    assert out["rewrite_count"] == 0
    assert out["retrieved_docs"] == []
    assert model.calls == []

    conflict_req = HUSQuestion(
        question="Giới thiệu ngành Khoa học máy tính",
        major="data_science",
        version="QD3569-2023",
    )
    conflict = nodes.input_guard({"request": conflict_req.model_dump()})
    assert conflict["route"] == "out_of_scope"
    assert conflict["diagnostic"]["code"] == "scope_conflict"
    assert conflict["diagnostic"]["suggested_major"] == "computer_science"


def test_llm_router_enforces_f3_opt_in_and_invalid_course_guardrails(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    model = _ScriptedModel(
        routes=[
            RouteDecision(
                route="f3",
                field="content",
                course_code="MAT3533",
                standalone_query="Nội dung học phần MAT3533",
            ),
            RouteDecision(
                route="f3",
                field="content",
                course_code="ZZZ9999",
                standalone_query="Nội dung học phần ZZZ9999",
            ),
        ]
    )
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=model)

    req_no_optin = HUSQuestion(
        question="Nội dung MAT3533 gồm gì?",
        major="computer_science",
        version="QD3568-2023",
        allow_generated_reference=False,
    )
    s1 = nodes.input_guard({"request": req_no_optin.model_dump()})
    r1 = nodes.llm_router({**s1, "request": req_no_optin.model_dump(), "messages": []})
    assert r1["route"] == "clarify"
    assert r1["diagnostic"]["code"] == "permission_required"

    req_bad_code = HUSQuestion(
        question="Nội dung ZZZ9999 gồm gì?",
        major="computer_science",
        version="QD3568-2023",
        allow_generated_reference=True,
    )
    s2 = nodes.input_guard({"request": req_bad_code.model_dump()})
    r2 = nodes.llm_router({**s2, "request": req_bad_code.model_dump(), "messages": []})
    assert r2["route"] == "out_of_scope"
    assert r2["status"] == "no_information"


def test_grade_rewrite_and_finalize_citations_clean_ephemeral(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    f1_chunk = rag_data.chunks("f1", major="data_science")[0]
    doc = Document(page_content=f1_chunk.text, metadata={"chunk_id": f1_chunk.chunk_id, "dataset": "f1", "major": "data_science"})
    model = _ScriptedModel(
        grades=[GradeDecision(relevant_indices=[1], sufficient=True, reason="khớp")],
        rewrites=[RewrittenQuery(rewritten_query="Giới thiệu ngành Khoa học dữ liệu HUS")],
        replies=["Ngành Khoa học dữ liệu đào tạo chuyên sâu về dữ liệu [1]."],
    )
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=model)
    req = HUSQuestion(question="Giới thiệu KHDL", major="data_science", version="QD3569-2023")
    base = {
        "request": req.model_dump(),
        "standalone_query": "Giới thiệu KHDL",
        "route": "f1",
        "field": "introduction",
        "course_code": None,
        "retrieved_docs": [doc],
        "graded_docs": [],
        "rewrite_count": 0,
        "structured_facts": {},
        "messages": [],
    }
    graded = nodes.grade_documents(base)
    assert len(graded["graded_docs"]) == 1

    rewritten = nodes.rewrite_query({**base, "grade_reason": "thiếu từ khóa"})
    assert rewritten["rewrite_count"] == 1
    assert "Khoa học dữ liệu" in rewritten["standalone_query"]

    gen = nodes.generate_answer({**base, **graded})
    assert gen["generation_mode"] == "grounded_llm"
    assert "[1]" in gen["reply"]

    fin = nodes.finalize_citations({**base, **graded, **gen})
    assert len(fin["citations"]) >= 1
    assert fin["retrieved_docs"] == []
    assert fin["graded_docs"] == []
    assert fin["structured_facts"] == {}
    assert len(fin["messages"]) == 2
    assert isinstance(fin["messages"][0], HumanMessage)
    assert isinstance(fin["messages"][1], AIMessage)
    assert fin["messages"][1].additional_kwargs["generation_mode"] == "grounded_llm"


def test_generate_answer_extracts_list_content_blocks(rag_data: HUSRAGData, resolver: CitationResolver):
    f1_chunk = rag_data.chunks("f1", major="data_science")[0]
    doc = Document(page_content=f1_chunk.text, metadata={"chunk_id": f1_chunk.chunk_id, "dataset": "f1", "major": "data_science"})
    model = _ScriptedModel(
        replies=[[{"type": "thinking", "thinking": "internal"}, {"type": "text", "text": "Ngành KHDL đào tạo về dữ liệu [1]."}]]
    )
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=model)
    req = HUSQuestion(question="Giới thiệu KHDL", major="data_science", version="QD3569-2023")
    gen = nodes.generate_answer(
        {
            "request": req.model_dump(),
            "standalone_query": "Giới thiệu KHDL",
            "route": "f1",
            "field": "introduction",
            "graded_docs": [doc],
            "structured_facts": {},
            "messages": [],
        }
    )
    assert gen["reply"] == "Ngành KHDL đào tạo về dữ liệu [1]."
    assert "type" not in gen["reply"]


def test_f2_prerequisite_fidelity_catalog_citations_and_response_facts(
    rag_data: HUSRAGData, resolver: CitationResolver
):
    from langgraph.checkpoint.memory import MemorySaver

    from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat

    nodes = HUSGraphNodes(rag_data, resolver, chat_model=_ScriptedModel())

    # 1. Unknown prerequisite (CME1000) must NOT claim "không yêu cầu môn tiên quyết"
    req_unknown = HUSQuestion(question="Tiên quyết CME1000?", major="mathematics", version="QD3565-2023")
    f2_u = nodes.f2_lookup(
        {"request": req_unknown.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "CME1000"}
    )
    _, ctx_u, _ = nodes._build_citations_and_context({**f2_u, "request": req_unknown.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "CME1000"})
    assert "Chưa rõ từ nguồn" in ctx_u
    assert "không yêu cầu môn tiên quyết" not in ctx_u

    # 2. Unresolved OR/AND groups (MAT2308) must preserve OR ('/') vs AND structure & raw text
    req_or = HUSQuestion(question="Tiên quyết MAT2308?", major="mathematics", version="QD3565-2023")
    f2_or = nodes.f2_lookup(
        {"request": req_or.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "MAT2308"}
    )
    _, ctx_or, _ = nodes._build_citations_and_context({**f2_or, "request": req_or.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "MAT2308"})
    assert "unresolved" in ctx_or
    assert "MAT2300" in ctx_or and "MAT2320" in ctx_or and "/" in ctx_or

    # 3. Conflicting prerequisite rows (MAT3325) must surface conflict & both source variants
    req_cf = HUSQuestion(question="Tiên quyết MAT3325?", major="mathematics", version="QD3565-2023")
    f2_cf = nodes.f2_lookup(
        {"request": req_cf.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "MAT3325"}
    )
    _, ctx_cf, _ = nodes._build_citations_and_context({**f2_cf, "request": req_cf.model_dump(), "version": "QD3565-2023", "field": "prerequisites", "course_code": "MAT3325"})
    assert "conflict" in ctx_cf
    assert "MAT2322" in ctx_cf

    # 4. Catalog count citation must preserve calculation metadata & json_pointers
    req_cnt = HUSQuestion(question="Ngành Khoa học dữ liệu có bao nhiêu môn học?", major="data_science", version="QD3569-2023")
    f2_cnt = nodes.f2_lookup(
        {"request": req_cnt.model_dump(), "version": "QD3569-2023", "field": "program_course_count", "course_code": None}
    )
    cits_cnt, _, _ = nodes._build_citations_and_context({**f2_cnt, "request": req_cnt.model_dump(), "version": "QD3569-2023", "field": "program_course_count", "course_code": None})
    assert cits_cnt and "calculation" in cits_cnt[0].metadata
    assert "json_pointers" in cits_cnt[0].locator

    # 5. End-to-end invoke_chat must preserve prerequisite_status='unknown' in HUSAnswer.facts
    model = _ScriptedModel(
        routes=[RouteDecision(route="f2", field="prerequisites", course_code="CME1000", standalone_query="Tiên quyết CME1000?")],
        replies=["Nguồn chưa ghi rõ điều kiện tiên quyết của CME1000 [1]."],
    )
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, resolver, chat_model=model), checkpointer=MemorySaver())
    out = invoke_chat(graph, req_unknown, account_id="u-f2", release_identity=rag_data.release_identity)
    assert out.hus_answer is not None
    assert out.hus_answer.facts.get("prerequisite_status") == "unknown"


def test_generate_answer_isolates_f1_prompt_from_f2_course_header(rag_data: HUSRAGData, resolver: CitationResolver):
    f1_chunk = rag_data.chunks("f1", major="data_science")[0]
    f1_doc = Document(
        page_content=f1_chunk.text,
        metadata={"chunk_id": f1_chunk.chunk_id, "dataset": "f1", "major": "data_science"},
    )
    model = _ScriptedModel(
        replies=[
            "Ngành Khoa học dữ liệu đào tạo chuyên sâu về dữ liệu [1].",
            "### Thông tin học phần\n- Mã học phần: MAT3507 (3 tín chỉ) [1].",
        ]
    )
    nodes = HUSGraphNodes(rag_data, resolver, chat_model=model)

    req_f1 = HUSQuestion(question="Giới thiệu ngành KHDL", major="data_science", version="QD3569-2023")
    nodes.generate_answer(
        {
            "request": req_f1.model_dump(),
            "standalone_query": req_f1.question,
            "route": "f1",
            "field": "introduction",
            "graded_docs": [f1_doc],
            "structured_facts": {},
            "messages": [],
        }
    )
    assert "dữ liệu F2" not in model.prompts[0]
    assert "số liệu F2" not in model.prompts[0]
    assert "không tạo mục '### Thông tin học phần'" in model.prompts[0]

    req_f2 = HUSQuestion(question="Thông tin MAT3507", major="data_science", version="QD3569-2023")
    f2_state = nodes.f2_lookup(
        {"request": req_f2.model_dump(), "version": "QD3569-2023", "field": "course_info", "course_code": "MAT3507"}
    )
    nodes.generate_answer(
        {
            **f2_state,
            "request": req_f2.model_dump(),
            "version": "QD3569-2023",
            "standalone_query": req_f2.question,
            "route": "f2",
            "field": "course_info",
            "course_code": "MAT3507",
            "messages": [],
        }
    )
    assert "Mở đầu bằng mục ngắn '### Thông tin học phần'" in model.prompts[1]
    assert "số liệu F2" in model.prompts[1]


def test_fallback_route_decision_handles_429_oos_grading_and_f1_prose():
    from app.hus.graph.nodes import fallback_route_decision

    assert fallback_route_decision("Lịch học và số lớp đang mở của MAT3397 kỳ tới?", detected_code="MAT3397").route == "out_of_scope"
    assert fallback_route_decision("Hãy đăng ký giúp tôi học phần MAT3533.", detected_code="MAT3533").route == "out_of_scope"
    assert fallback_route_decision("Thời tiết Đà Nẵng ngày mai thế nào?").route == "out_of_scope"
    grading = fallback_route_decision("Tỷ lệ chấm giữa kỳ và cuối kỳ chính thức của MAT3531?", detected_code="MAT3531")
    assert grading.field == "official_assessment"
    assert fallback_route_decision("Gợi ý đánh giá môn MAT3531", detected_code="MAT3531").field == "suggested_assessment"
    assert fallback_route_decision("Chương trình Khoa học máy tính hướng tới giải quyết bài toán nào?").route == "f1"
    assert fallback_route_decision("Học lên thạc sĩ sau khi tốt nghiệp ngành này ra sao?").field == "further_study"
