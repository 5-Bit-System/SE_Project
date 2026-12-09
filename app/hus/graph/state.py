"""LangGraph state schema and bounded message reducer for HUS RAG."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from langchain_core.documents import Document
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

MAX_HISTORY_MESSAGES = 100
PROMPT_HISTORY_WINDOW = 6
MAX_REWRITES = 1


def bounded_add_messages(left: list[AnyMessage], right: list[AnyMessage]) -> list[AnyMessage]:
    """Append messages via LangGraph add_messages and cap total thread history at 100 entries."""
    merged = list(add_messages(left, right))
    if len(merged) > MAX_HISTORY_MESSAGES:
        return merged[-MAX_HISTORY_MESSAGES:]
    return merged


class HUSRAGState(TypedDict, total=False):
    # Persisted across turns by PostgresSaver / MemorySaver
    messages: Annotated[list[AnyMessage], bounded_add_messages]

    # Per-turn ephemeral fields (reset by input_guard_node on every turn)
    request: dict[str, Any]
    version: str | None
    standalone_query: str
    detected_courses: list[dict[str, str]]
    mode: Literal["basic_chat", "hus_rag"]
    route: Literal["basic", "f1", "f2", "f3", "out_of_scope", "clarify"] | None
    fast_path: bool
    field: str | None
    course_code: str | None
    group_key: str | None
    structured_facts: dict[str, Any]
    response_facts: dict[str, Any]
    extractive_fallback: dict[str, Any] | None
    retrieved_docs: list[Document]
    graded_docs: list[Document]
    grade_reason: str
    rewrite_count: int
    status: Literal["answered", "no_information", "needs_clarification"]
    diagnostic: dict[str, Any] | None
    warnings: list[str]
    citations: list[dict[str, Any]]
    reply: str
    generation_mode: Literal["grounded_llm", "extractive"] | None
