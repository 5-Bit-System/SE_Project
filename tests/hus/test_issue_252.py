"""Regression tests for #252 (HUS RAG pipeline audit)."""

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import lookup_f2_program_facts
from app.hus.graph.nodes import HUSGraphNodes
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
