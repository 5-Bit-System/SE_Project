"""LangGraph wiring of the v3 pipeline; it keeps the v1 state so chat history and the API stay the same."""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.hus.graph.nodes import HUSGraphNodes
from app.hus.v2.contracts import FlagPart, PipelineAnswer
from app.hus.v2.mentions import named_courses
from app.hus.v2.model_call import turn_budget
from app.hus.v2.workflow import (
    OLDER_COHORT,
    OUT_OF_SCOPE,
    HUSV2State,
    V2Nodes,
    _before_sources,
    _history,
    _older_cohort,
)
from app.hus.v3 import tools_courses, tools_program, tools_text
from app.hus.v3.agent import AgentOutcome, run_agent, write_again
from app.hus.v3.comparison import without_two_curricula
from app.hus.v3.contracts import (
    COURSE_INFO,
    COURSE_TEXT,
    PREREQUISITES,
    PROGRAM,
    PROGRAM_TEXT,
    Scope,
    ToolResult,
)
from app.hus.v3.course_sources import source_for
from app.hus.v3.reply import (
    build,
    prepared,
    problems,
    with_school_site,
    with_slips_mended,
    without_absent_claims,
    without_markers,
    without_model,
    without_small_talk,
)
from app.schemas.hus import HUSQuestion

LOGGER = logging.getLogger(__name__)
# The backup model is slow, so it gets its own time after Gemini has used up some of the turn.
BACKUP_TURN_SECONDS = 40.0
BACKUP_LIMITS = (18.0, 22.0)
_ASKS_CONTENT = re.compile(
    r"^\s*(?:môn|học phần)\s(?!nào|gì)(?!.*(?:để (?:được )?học|(?:phải|cần|nên) học|học trước|tiên quyết))"
    r".*\b(?:học|dạy) (?:những |về )?(?:gì|cái gì)\s*(?:(?:vậy|thế|ạ|nhỉ|bạn|ad)\s*)*[\s?.!]*$", re.IGNORECASE)
_ASKS_SYLLABUS = re.compile(
    r"(?:tính|chấm|cách|cơ cấu) điểm|điểm (?:quá trình|thành phần|giữa|cuối)|trọng số|(?:giữa|cuối) k[ỳì]|hình thức thi"
    r"|giáo trình|tài liệu|sách", re.IGNORECASE)
_ASKS_TABLE = re.compile(r"tín(?!\w)|(?<!\w)tc(?!\w)|học trước|tiên quyết|bắt buộc|tự chọn|khối|số tiết", re.IGNORECASE)
_REFUSES = re.compile(r"(?:không|chưa) (?:có|thể|hỗ trợ)|ngoài phạm vi|xin lỗi", re.IGNORECASE)
RUNNERS: dict[str, Callable[[dict[str, Any], Scope], ToolResult]] = {
    COURSE_INFO: tools_courses.course_info,
    PREREQUISITES: tools_courses.prerequisites,
    PROGRAM: tools_program.program,
    PROGRAM_TEXT: tools_text.program_text,
    COURSE_TEXT: tools_text.course_text,
}


class _ByCode(V2Nodes):
    """v2 without a model, except that a course with a document of the faculty is told from that document."""

    def _answer_part(self, req: HUSQuestion, part: FlagPart, history: list[tuple[str, str]],
                     state: HUSV2State) -> PipelineAnswer:
        if part.dataset == "f3" and any(source_for(code, req.major) for code in part.course_codes):
            scope = Scope(self.base.data, self.base.citation_resolver, req.major, state["version"], req.question,
                          req.allow_generated_reference)
            result = tools_text.course_text({"mon": part.course_codes}, scope)
            if result.found:
                return prepared(result, scope)
        return super()._answer_part(req, part, history, state)


class V3Nodes:
    def __init__(self, base: HUSGraphNodes, backup_model: Any = None):
        self.base = base
        self.backup_model = backup_model
        offline = copy.copy(base)
        offline.structured_model = None
        # Without a model, v2 still answers simple questions from the tables by code and says what it cannot do.
        self.by_code = _ByCode(offline)

    def guard(self, state: HUSV2State) -> dict[str, Any]:
        """Only greetings, thanks and "bạn là ai" stop here; the model judges the scope of everything else."""
        found = self.by_code.guard(state)
        if found.get("route") == "basic":
            return found
        return found | {"route": None, "status": "answered", "diagnostic": None, "reply": "", "turns": [],
                        "field": None, "course_code": None, "group_key": None, "detected_courses": []}

    def answer(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        scope = Scope(self.base.data, self.base.citation_resolver, req.major, state["version"], req.question,
                      req.allow_generated_reference)

        def run_tool(name: str, args: dict[str, Any]) -> ToolResult:
            result = RUNNERS[name](args, scope)
            # "Môn triết học gì?" is read as "which course is triết học": one course found, so its content is meant.
            # Grading and books are only in the syllabus, though the model may look in the programme table.
            meant = (name in (PROGRAM, COURSE_INFO) and len(result.course_codes) == 1
                     and (_ASKS_CONTENT.search(req.question)
                          or _ASKS_SYLLABUS.search(req.question) and not _ASKS_TABLE.search(req.question)))
            if meant:
                content = tools_text.course_text({"mon": result.course_codes, "nganh": args.get("nganh")}, scope)
                return content if content.found else result
            return result

        if self.base.structured_model is None and self.backup_model is None:
            return self._by_code(state)
        outcome = AgentOutcome("", [], 0, "choose")
        if self.base.structured_model is not None:
            outcome = run_agent(self.base.structured_model, scope=scope, history=_history(state), run_tool=run_tool)
        if outcome.failed and self.backup_model is not None:
            outcome = self._ask_backup(outcome, scope, _history(state), run_tool)
        LOGGER.info("Lookup v3 tools=%s calls=%s failed=%s", [r.tool for r in outcome.results],
                    outcome.model_calls, outcome.failed)
        if outcome.failed and not outcome.results:
            return self._by_code(state)
        without_two_curricula(outcome.results, scope)
        shown = [i for i, r in enumerate(outcome.results, 1) if r.found and (r.block or not r.course_codes)]
        if outcome.text and shown and all(outcome.results[i - 1].complete for i in shown):
            outcome.text = "\n\n".join(f"{{{{KQ{i}}}}}" for i in shown)
        result = settle(outcome, scope)
        if _older_cohort(req.question) and any(r.dataset == "f2" and r.found for r in outcome.results):
            result.reply = _before_sources(result.reply, OLDER_COHORT)
        return _state_of(result, outcome.results)

    def _ask_backup(self, failed: AgentOutcome, scope: Scope, history: list[tuple[str, str]],
                    run_tool: Callable[[str, dict[str, Any]], ToolResult]) -> AgentOutcome:
        """The second model, which only writes when the tools have already run."""
        with turn_budget(BACKUP_TURN_SECONDS):
            if failed.results:
                second = write_again(self.backup_model, scope=scope, history=history, results=failed.results,
                                     seconds=BACKUP_LIMITS[1])
            else:
                second = run_agent(self.backup_model, scope=scope, history=history, run_tool=run_tool,
                                   limits=BACKUP_LIMITS)
        LOGGER.warning("Lookup v3 used the backup model after step=%s failed; backup failed=%s",
                       failed.failed, second.failed)
        return second

    def _by_code(self, state: HUSV2State) -> dict[str, Any]:
        flagged = self.by_code.flag(state)
        answered = flagged | self.by_code.answer(state | flagged)
        if answered["status"] == "needs_clarification" and (known := self._syllabus_part(state)):
            return flagged | known
        return answered

    def _syllabus_part(self, state: HUSV2State) -> dict[str, Any] | None:
        """Grading or books of one named course: v2 has no such question, so it asks back."""
        req = HUSQuestion.model_validate(state["request"])
        scope = Scope(self.base.data, self.base.citation_resolver, req.major, state["version"], req.question,
                      req.allow_generated_reference)
        named = named_courses(req.question, list(scope.table.courses.values()))
        source = source_for(named[0], req.major) if len(named) == 1 else None
        if not source or not tools_text.asked_fields(req.question, source):
            return None
        result = tools_text.course_text({"mon": named}, scope)
        return _state_of(prepared(result, scope), [result])

    def finish(self, state: HUSV2State) -> dict[str, Any]:
        return {"messages": self.base._record_turn(
            state, state["reply"], citations=state.get("citations") or [],
            generation_mode=state.get("generation_mode"))}


def settle(outcome: AgentOutcome, scope: Scope) -> PipelineAnswer:
    """The model's text when it agrees with the data, else the looked-up data itself."""
    found = [r for r in outcome.results if r.found]
    if outcome.failed:
        return without_model(outcome.results, scope)
    outcome.text = with_slips_mended(outcome.text)
    outcome.text = without_absent_claims(outcome.text, outcome.results, scope.question)
    if found or _REFUSES.search(outcome.text):  # otherwise a closing question asks what the student meant
        outcome.text = without_small_talk(outcome.text)
    outcome.text = with_school_site(outcome.text, scope.question)
    if wrong := problems(outcome.text, outcome.results, scope):
        LOGGER.warning("Lookup v3 text rejected: %s", "; ".join(wrong)[:300])
        if found:
            return without_model(outcome.results, scope, busy=False)
        return PipelineAnswer(OUT_OF_SCOPE, status="no_information", generation_mode=None, diagnostic="output_rejected")
    if found:
        return build(outcome.text, outcome.results, scope)
    # A refusal may end with "bạn cần mình giúp gì không?"; that is no question about what the student meant.
    asks = outcome.text.rstrip().endswith("?") and not _REFUSES.search(outcome.text)
    return PipelineAnswer(without_markers(outcome.text), status="needs_clarification" if asks else "no_information",
                          generation_mode=None,
                          diagnostic="clarification_required" if asks else "unsupported_operation")


def _state_of(result: PipelineAnswer, results: list[ToolResult]) -> dict[str, Any]:
    datasets = [r.dataset for r in results if r.found]
    codes = result.facts.get("course_code")
    route = datasets[0] if datasets else "clarify" if result.status == "needs_clarification" else "out_of_scope"
    return {
        "route": route,
        "course_code": codes,
        "status": result.status,
        "reply": result.reply,
        "generation_mode": result.generation_mode,
        "citations": [c.model_dump(mode="json") for c in result.citations],
        "response_facts": result.facts,
        "warnings": result.warnings,
        "diagnostic": {"code": result.diagnostic} if result.diagnostic else None,
    }


def build_v3_graph(base: HUSGraphNodes, *, checkpointer: BaseCheckpointSaver,
                   backup_model: Any = None) -> CompiledStateGraph:
    nodes = V3Nodes(base, backup_model)
    builder = StateGraph(HUSV2State)
    for name in ("guard", "answer", "finish"):
        builder.add_node(f"v3_{name}", getattr(nodes, name))
    builder.add_edge(START, "v3_guard")
    builder.add_conditional_edges(
        "v3_guard", lambda state: END if state.get("route") == "basic" else "v3_answer", [END, "v3_answer"])
    builder.add_edge("v3_answer", "v3_finish")
    builder.add_edge("v3_finish", END)
    return builder.compile(checkpointer=checkpointer)
