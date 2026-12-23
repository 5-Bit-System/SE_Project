"""LangGraph wiring of the v2 pipeline; it keeps the v1 state so chat history and the API stay the same."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.hus.diagnostics import MAJOR_LABELS
from app.hus.graph.nodes import HUSGraphNodes, _extract_message_text
from app.hus.graph.state import HUSRAGState
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.evidence import answer_from_evidence
from app.hus.v2.f2_answer import answer_f2
from app.hus.v2.flagging import flag_question, keyword_flag
from app.schemas.hus import HUSQuestion

LOGGER = logging.getLogger(__name__)
OUT_OF_SCOPE = "Câu hỏi nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo HUS."
CLARIFY = "Bạn hãy nói rõ hơn ngành, khối kiến thức hoặc môn học cần tra cứu."


class HUSV2State(HUSRAGState, total=False):
    flag: dict[str, Any]


class V2Nodes:
    def __init__(self, base: HUSGraphNodes):
        self.base = base

    def guard(self, state: HUSV2State) -> dict[str, Any]:
        """Only greetings and hard scope errors stop here; every other keyword guess is a hint."""
        found = self.base.input_guard(state)
        return {**found, "flag": {}}

    def flag(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        version = state["version"]
        history = _history(state)
        if self.base.structured_model is None:
            flag, source = keyword_flag(state, req.question), "keywords"
        else:
            try:
                flag = flag_question(
                    self.base.structured_model, question=req.question, major=req.major, version=version,
                    history=history, last_course=req.course_code,
                    courses=self.base.data.f2_courses(major=req.major, version=version),
                    groups=self.base.data.f2_group_rules(major=req.major, version=version))
                source = "ai"
            except Exception as exc:
                LOGGER.warning("Lookup v2 flag step failed (%s); using keywords", type(exc).__name__)
                flag, source = keyword_flag(state, req.question), "keywords"
        LOGGER.info("Lookup v2 flag source=%s %s", source, flag.model_dump(exclude={"standalone_question", "reason"}))
        return {
            "flag": flag.model_dump(),
            "route": flag.dataset,
            "field": flag.intent if flag.intent != "none" else None,
            "course_code": flag.course_codes[0] if len(flag.course_codes) == 1 else None,
            "group_key": flag.group_key,
            "detected_courses": [],
            "standalone_query": flag.standalone_question,
            "fast_path": False,
            "diagnostic": None,
        }

    def answer(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        flag = QuestionFlag.model_validate(state["flag"])
        if flag.other_major and flag.other_major != req.major:
            label = MAJOR_LABELS[flag.other_major]
            result = PipelineAnswer(
                f"Bạn đang chọn {MAJOR_LABELS[req.major]} nhưng câu hỏi nhắc đến {label}. "
                f"Hãy chọn {label} ở ô ngành rồi hỏi lại.",
                status="no_information", generation_mode=None, diagnostic="scope_conflict")
        elif flag.dataset == "out_of_scope":
            result = PipelineAnswer(OUT_OF_SCOPE, status="no_information", generation_mode=None,
                                    diagnostic="unsupported_operation")
        elif flag.dataset == "clarify":
            result = PipelineAnswer(flag.reason or CLARIFY, status="needs_clarification", generation_mode=None,
                                    diagnostic="clarification_required")
        elif flag.dataset == "f2":
            result = answer_f2(self.base.data, self.base.citation_resolver, req, flag)
        else:
            result = answer_from_evidence(
                self.base.data, self.base.citation_resolver, question=req, flag=flag, history=_history(state),
                structured_model=self.base.structured_model, vector_store=self.base.vector_store)
        diagnostic: dict[str, Any] | None = {"code": result.diagnostic} if result.diagnostic else None
        if result.diagnostic == "scope_conflict" and flag.other_major:
            diagnostic["suggested_major"] = flag.other_major
        return {
            "status": result.status,
            "reply": result.reply,
            "generation_mode": result.generation_mode,
            "citations": [c.model_dump(mode="json") for c in result.citations],
            "response_facts": result.facts,
            "warnings": result.warnings,
            "diagnostic": diagnostic,
        }

    def finish(self, state: HUSV2State) -> dict[str, Any]:
        return {"messages": self.base._record_turn(
            state, state["reply"], citations=state.get("citations") or [],
            generation_mode=state.get("generation_mode"))}


def _history(state: HUSV2State) -> list[tuple[str, str]]:
    turns = []
    for msg in state.get("messages") or []:
        text = _extract_message_text(msg)
        if not isinstance(msg, HumanMessage) and (code := msg.additional_kwargs.get("course_target")):
            text = f"(môn đang nói tới: {code}) {text}"
        turns.append(("user" if isinstance(msg, HumanMessage) else "assistant", text))
    return turns


def build_v2_graph(base: HUSGraphNodes, *, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    nodes = V2Nodes(base)
    builder = StateGraph(HUSV2State)
    for name in ("guard", "flag", "answer", "finish"):
        builder.add_node(f"v2_{name}", getattr(nodes, name))
    builder.add_edge(START, "v2_guard")

    def after_guard(state: HUSV2State) -> str:
        if state.get("route") == "basic":
            return END
        return "v2_finish" if state.get("route") == "out_of_scope" else "v2_flag"

    builder.add_conditional_edges("v2_guard", after_guard, [END, "v2_finish", "v2_flag"])
    builder.add_edge("v2_flag", "v2_answer")
    builder.add_edge("v2_answer", "v2_finish")
    builder.add_edge("v2_finish", END)
    return builder.compile(checkpointer=checkpointer)
