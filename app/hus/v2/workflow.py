"""LangGraph wiring of the v2 pipeline; it keeps the v1 state so chat history and the API stay the same."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.hus.diagnostics import MAJOR_LABELS
from app.hus.graph.nodes import HUSGraphNodes, _extract_message_text, _turn_messages
from app.hus.graph.state import HUSRAGState
from app.hus.text_utils import tokens
from app.hus.v2.compose import compose
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.evidence import answer_from_evidence
from app.hus.v2.f2_answer import answer_f2
from app.hus.v2.flagging import check_flag, flag_question, keyword_flag, same_question_next_course
from app.hus.v2.table_answer import answer_table_question
from app.schemas.hus import HUSQuestion

LOGGER = logging.getLogger(__name__)
ABILITIES = (
    "Mình trả lời được các câu hỏi về ngành đang chọn:\n\n"
    "- **Ngành học:** giới thiệu, việc làm, học lên cao, mục tiêu đào tạo.\n"
    "- **Chương trình:** khung chương trình, tổng tín chỉ, môn bắt buộc, môn tự chọn.\n"
    "- **Từng môn:** số tín chỉ, môn cần học trước, nội dung, cách học.")
OUT_OF_SCOPE = f"Câu hỏi nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo HUS.\n\n{ABILITIES}"
_ABOUT_BOT_RE = re.compile(
    r"(?:ban|bot|ad) (?:co the |co )?(?:lam|giup|ho tro|tra loi|biet)(?: duoc| cho| minh| em| toi)*"
    r" (?:nhung )?(?:gi|cau hoi nao|cau nao)(?: vay| the| a| nhi| cho minh| cho em| khong)*|ban la ai|bot la ai")
CLARIFY = "Bạn hãy nói rõ hơn ngành, khối kiến thức hoặc môn học cần tra cứu."


class HUSV2State(HUSRAGState, total=False):
    flag: dict[str, Any]
    last_flag: dict[str, Any]  # of the previous answered turn, for "còn môn X"


class V2Nodes:
    def __init__(self, base: HUSGraphNodes):
        self.base = base

    def guard(self, state: HUSV2State) -> dict[str, Any]:
        """Only greetings and hard scope errors stop here; every other keyword guess is a hint."""
        found = self.base.input_guard(state) | {"last_flag": state.get("flag") or state.get("last_flag") or {}}
        req = HUSQuestion.model_validate(state["request"])
        if _ABOUT_BOT_RE.fullmatch(" ".join(tokens(req.question))):
            return {**found, "flag": {}, "mode": "basic_chat", "route": "basic", "reply": ABILITIES, "messages": _turn_messages(
                req.question, ABILITIES, major=req.major, version=found["version"])}
        return {**found, "flag": {}}

    def flag(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        version = state["version"]
        history = _history(state)
        courses = self.base.data.f2_courses(major=req.major, version=version)
        groups = self.base.data.f2_group_rules(major=req.major, version=version)
        flag = same_question_next_course(req.question, state.get("last_flag"), courses)
        source = "same question"
        if flag is None and self.base.structured_model is not None:
            try:
                flag = flag_question(
                    self.base.structured_model, question=req.question, major=req.major, version=version,
                    history=history, last_course=req.course_code, courses=courses, groups=groups)
                source = "ai"
            except Exception as exc:
                LOGGER.warning("Lookup v2 flag step failed (%s); using keywords", type(exc).__name__)
        if flag is None:
            source = "keywords"
            flag = check_flag(keyword_flag(state, req.question), question=req.question, courses=courses,
                              groups=groups, history=history, last_course=req.course_code)
        hidden = {"standalone_question", "reason"}
        LOGGER.info("Lookup v2 flag source=%s %s", source, flag.model_dump(exclude={**dict.fromkeys(hidden, True),
                                                                                    "second": hidden}))
        return {
            "flag": flag.model_dump(),
            "route": flag.dataset,
            "field": flag.intent if flag.intent != "none" else None,
            "course_code": _only_course(flag),
            "group_key": flag.group_key,
            "detected_courses": [],
            "standalone_query": flag.standalone_question,
            "fast_path": False,
            "diagnostic": None,
        }

    def answer(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        flag = QuestionFlag.model_validate(state["flag"])
        parts = flag.parts()
        if flag.other_major and flag.other_major != req.major:
            label = MAJOR_LABELS[flag.other_major]
            result = PipelineAnswer(
                f"Bạn đang chọn {MAJOR_LABELS[req.major]} nhưng câu hỏi nhắc đến {label}. "
                f"Hãy chọn {label} ở ô ngành rồi hỏi lại.",
                status="no_information", generation_mode=None, diagnostic="scope_conflict")
        else:
            history = _history(state)
            if len(parts) == 1:
                answers = [self._answer_part(req, parts[0], history)]
            else:
                with ThreadPoolExecutor(max_workers=len(parts)) as pool:
                    answers = list(pool.map(lambda part: self._answer_part(req, part, history), parts))
            result = compose(list(zip(parts, answers, strict=True)), has_more=flag.has_more)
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

    def _answer_part(self, req: HUSQuestion, flag: QuestionFlag, history: list[tuple[str, str]]) -> PipelineAnswer:
        if flag.dataset == "out_of_scope":
            return PipelineAnswer(OUT_OF_SCOPE, status="no_information", generation_mode=None,
                                  diagnostic="unsupported_operation")
        if flag.dataset == "clarify":
            return PipelineAnswer(flag.reason or CLARIFY, status="needs_clarification", generation_mode=None,
                                  diagnostic="clarification_required")
        if flag.intent == "table_question":
            return answer_table_question(
                self.base.data, self.base.citation_resolver, question=req, flag=flag, history=history,
                structured_model=self.base.structured_model)
        if flag.dataset == "f2":
            return answer_f2(self.base.data, self.base.citation_resolver, req, flag)
        return answer_from_evidence(
            self.base.data, self.base.citation_resolver, question=req, flag=flag, history=history,
            structured_model=self.base.structured_model, vector_store=self.base.vector_store)

    def finish(self, state: HUSV2State) -> dict[str, Any]:
        return {"messages": self.base._record_turn(
            state, state["reply"], citations=state.get("citations") or [],
            generation_mode=state.get("generation_mode"))}


def _only_course(flag: QuestionFlag) -> str | None:
    """The course the turn is about, kept for follow-up questions; None when there are several."""
    codes = {code for part in flag.parts() for code in part.course_codes}
    return codes.pop() if len(codes) == 1 else None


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
