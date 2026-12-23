"""Fixed inputs and outputs of every step in the v2 Lookup pipeline.

question -> [AI 1] QuestionFlag -> F2: code answers from the tables
                                -> F1/F3: [AI 2] EvidenceAnswer over candidates picked by code
                                          -> F3 without data only: [AI 3] KnowledgeAnswer
Every step ends in a PipelineAnswer. Models never state credits, course lists or prerequisites.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.hus import HUSCitation, HUSMajor

Dataset = Literal["f1", "f2", "f3", "clarify", "out_of_scope"]
Intent = Literal[
    # F1: the program as described by the faculty
    "introduction", "careers", "further_study", "program_objectives",
    # F2: facts in the curriculum tables
    "course_info", "credits", "prerequisites", "dependents", "hours",
    "program_credits", "program_structure", "course_list", "course_count",
    # F3: what one course teaches
    "course_content", "course_objectives", "how_to_study", "suggested_assessment",
    # Never answered from data or AI knowledge
    "official_assessment", "none",
]

INTENT_DATASET: dict[str, str] = {
    **dict.fromkeys(("introduction", "careers", "further_study", "program_objectives"), "f1"),
    **dict.fromkeys(("course_info", "credits", "prerequisites", "dependents", "hours", "program_credits",
                     "program_structure", "course_list", "course_count"), "f2"),
    **dict.fromkeys(("course_content", "course_objectives", "how_to_study", "suggested_assessment",
                     "official_assessment"), "f3"),
}

F3_NOTICE = "Nội dung tham khảo do AI soạn, chưa đối chiếu đề cương chính thức."
AI_KNOWLEDGE_NOTICE = (
    "Dữ liệu của trường chưa có phần này. Câu trả lời dưới đây dùng kiến thức chung của AI, "
    "chưa đối chiếu đề cương chính thức."
)


class QuestionFlag(BaseModel):
    """Output of AI call 1. The intent decides the dataset, so the two can never disagree."""

    model_config = ConfigDict(extra="ignore")

    dataset: Dataset = Field(description="f1, f2, f3, clarify hoặc out_of_scope.")
    intent: Intent = Field(description="Ý định chính của câu hỏi; none khi clarify hoặc out_of_scope.")
    course_codes: list[str] = Field(default_factory=list, max_length=2, description="Mã học phần được hỏi.")
    group_key: str | None = Field(default=None, description="Khối kiến thức, ví dụ V.1.")
    course_type: Literal["all", "required", "elective"] = Field(
        default="all", description="Lọc môn bắt buộc hoặc tự chọn.")
    detail: Literal["brief", "full"] = Field(default="brief", description="full khi muốn chi tiết hoặc đầy đủ.")
    standalone_question: str = Field(min_length=1, max_length=1000, description="Câu hỏi viết lại cho đủ ý.")
    other_major: HUSMajor | None = Field(default=None, description="Chỉ điền khi hỏi về ngành khác.")
    reason: str | None = Field(default=None, max_length=300, description="Câu hỏi lại khi clarify.")

    @field_validator("course_codes", mode="before")
    @classmethod
    def _codes(cls, value: Any) -> Any:
        return list(dict.fromkeys(str(v).strip().upper() for v in value or [] if str(v).strip()))

    @field_validator("group_key", mode="before")
    @classmethod
    def _group(cls, value: Any) -> Any:
        return (str(value).strip().upper() or None) if value else None

    @model_validator(mode="after")
    def _one_dataset(self) -> "QuestionFlag":
        if self.dataset in {"clarify", "out_of_scope"}:
            self.intent = "none"
        elif self.intent == "none":
            raise ValueError("f1, f2 and f3 need an intent")
        else:
            self.dataset = INTENT_DATASET[self.intent]  # type: ignore[assignment]
        return self


class Point(BaseModel):
    """One bullet or step. Plain text only: `app.hus.v2.layout` adds all Markdown."""

    title: str = Field(default="", max_length=120, description="Tiêu đề 2-7 từ, không đánh số, không Markdown.")
    text: str = Field(min_length=1, max_length=700, description="1-2 câu, MỘT ý, không đánh số, không Markdown.")
    sources: list[int] = Field(default_factory=list, max_length=5, description="Số của các đoạn đã dùng.")


class AnswerParts(BaseModel):
    """The answer as fields to fill in; code decides line breaks, numbering and indentation."""

    summary: str = Field(default="", max_length=700, description="Trả lời thẳng trong 1-2 câu, không liệt kê ở đây.")
    summary_sources: list[int] = Field(default_factory=list, max_length=5)
    points: list[Point] = Field(default_factory=list, max_length=8, description="Mỗi ý hoặc mỗi bước một phần tử.")
    ordered: bool = Field(default=False, description="true chỉ khi các ý là các bước phải làm theo thứ tự.")


# The model fills fields in schema order, so it must decide before it writes. Pydantic takes the fields
# of the last base class first: keep these two bases last.
class _Verdict(BaseModel):
    verdict: Literal["enough", "partial", "none"]


class _CanAnswer(BaseModel):
    can_answer: bool


class EvidenceAnswer(AnswerParts, _Verdict):
    """Output of AI call 2. Source numbers refer to the numbered candidates the code supplied."""

    missing: str = Field(default="", max_length=300, description="Phần còn thiếu khi verdict=partial.")

    @property
    def used(self) -> list[int]:
        return list(dict.fromkeys([*self.summary_sources, *(n for p in self.points for n in p.sources)]))

    @model_validator(mode="after")
    def _consistent(self) -> "EvidenceAnswer":
        if self.verdict != "none" and not (self.summary.strip() and self.used):
            raise ValueError("an answer needs a summary and at least one source")
        return self


class KnowledgeAnswer(AnswerParts, _CanAnswer):
    """Output of AI call 3, only for F3 course content that the data does not cover."""


@dataclass
class PipelineAnswer:
    """What each answering step hands back to the graph."""

    reply: str
    status: Literal["answered", "no_information", "needs_clarification"] = "answered"
    generation_mode: Literal["extractive", "grounded_llm", "ai_knowledge"] | None = "extractive"
    citations: list[HUSCitation] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    diagnostic: str | None = None  # a HUSDiagnostic code
