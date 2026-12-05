"""Structured-output Pydantic schemas for LangGraph LLM Router and Corrective RAG."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.hus import HUSMajor

RouteType = Literal["f1", "f2", "f3", "out_of_scope", "clarify"]


class RouteDecision(BaseModel):
    """Structured routing output produced by llm_router_node."""

    route: RouteType = Field(description="Target pipeline route: f1, f2, f3, out_of_scope, or clarify.")
    field: str | None = Field(
        default=None,
        description=(
            "Target field: F1 (introduction, careers, further_study, objectives), "
            "F2 (credits, prerequisites, hours, name, course_info, program_credits, "
            "program_groups, group_rules, program_course_count, program_course_list), "
            "F3 (content, objectives, suggested_assessment, official_assessment)."
        ),
    )
    course_code: str | None = Field(
        default=None,
        description="Course code in uppercase (e.g. MAT3507) if the question targets a specific course.",
    )
    group_key: str | None = Field(
        default=None,
        description="Curriculum group key (e.g. I, II, V.2) if the question targets a knowledge block.",
    )
    standalone_query: str = Field(
        min_length=1,
        description="Self-contained Vietnamese query resolving pronouns from recent conversation turns.",
    )
    mentioned_other_major: HUSMajor | None = Field(
        default=None,
        description="Populated only if the question explicitly asks about a major other than the selected major.",
    )
    clarification_reason: str | None = Field(
        default=None,
        description="Concise Vietnamese explanation when route is clarify or out_of_scope.",
    )


class GradeDecision(BaseModel):
    """Batched relevance grade over retrieved documents."""

    relevant_indices: list[int] = Field(
        default_factory=list,
        description="1-based indices of retrieved documents that genuinely support answering the query.",
    )
    sufficient: bool = Field(
        description="True if at least one selected document provides grounded evidence for the query."
    )
    reason: str = Field(default="", description="Short reason for keeping or rejecting documents.")


class RewrittenQuery(BaseModel):
    """Focused Vietnamese search query produced by rewrite_query_node."""

    rewritten_query: str = Field(
        min_length=1,
        description="Concise Vietnamese search query preserving course codes, course titles, and key terms.",
    )
