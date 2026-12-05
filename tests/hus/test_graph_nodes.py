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
