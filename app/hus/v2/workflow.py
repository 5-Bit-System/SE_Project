"""LangGraph wiring of the v2 pipeline; it keeps the v1 state so chat history and the API stay the same."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import asdict
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.graph.nodes import HUSGraphNodes, _extract_message_text, _turn_messages
from app.hus.graph.state import HUSRAGState
from app.hus.text_utils import COURSE_FIELD_TERMS, extract_course_codes, extract_group_keys, tokens
from app.hus.v2.compose import compose
from app.hus.v2.contracts import FlagPart, PipelineAnswer, QuestionFlag
from app.hus.v2.direct import (
    answer_directly,
    plain_compare_question,
    plain_course_question,
    plain_program_question,
)
from app.hus.v2.evidence import answer_from_evidence
from app.hus.v2.f2_answer import answer_f2
from app.hus.v2.flagging import (
    about_referred,
    check_flag,
    flag_question,
    keyword_flag,
    same_question_next_course,
)
from app.hus.v2.greetings import greeting_reply, without_greeting
from app.hus.v2.mentions import named_courses
from app.hus.v2.program_table import ProgramTable
from app.hus.v2.series import expand_short_names
from app.hus.v2.table_answer import BUSY, answer_table_question, table_reply
from app.hus.v2.turns import add_turn, last_pair, points_at_list, referred_courses
from app.schemas.hus import HUSQuestion

LOGGER = logging.getLogger(__name__)
ABILITIES = (
    "Mình trả lời được các câu hỏi về ngành đang chọn:\n\n"
    "- **Ngành học:** giới thiệu, việc làm, học lên cao, mục tiêu đào tạo.\n"
    "- **Chương trình:** khung chương trình, tổng tín chỉ, môn bắt buộc, môn tự chọn.\n"
    "- **Từng môn:** số tín chỉ, môn cần học trước, nội dung, cách học.")
THANKS = "Không có gì. Bạn cần tra cứu thêm về ngành hay môn nào thì cứ hỏi nhé."
OKAY = "Vâng. Bạn muốn hỏi tiếp về môn học hay chương trình nào thì cứ nhắn nhé."
NO_ANSWER_KEY = (
    "Các câu tự kiểm tra chỉ là gợi ý, dữ liệu không có đáp án. Bạn hỏi thẳng về nội dung của câu đó, "
    "mình sẽ trả lời theo phần nội dung môn học.")
NO_SEMESTER = "Dữ liệu không có kế hoạch học theo từng học kỳ. Bạn xem kế hoạch học tập của Khoa hoặc hỏi cố vấn học tập."
OUT_OF_SCOPE = f"Câu hỏi nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo HUS.\n\n{ABILITIES}"
MAYBE_MORE = "Nếu câu hỏi còn ý khác, bạn hỏi riêng ý đó nhé."
KEYWORDS_ONLY = f"Trợ lý AI đang bận nên mình mới trả lời được phần trên. {MAYBE_MORE}"
_ABOUT_BOT_RE = re.compile(
    r"(?:ban|bot|ad) (?:co the |co )?(?:lam|giup|ho tro|tra loi|biet)(?: duoc| cho| minh| em| toi)*"
    r" (?:nhung )?(?:gi|cau hoi nao|cau nao)(?: vay| the| a| nhi| cho minh| cho em| khong)*"
    r"|(?:(?:xin )?(?:chao|hi|hello|alo|hey)(?: (?:ban|ad|bot|em|shop))? )?(?:ban|bot|ad) la (?:ai|gi|bot|nguoi)(?: \w+){0,2}")
_THANKS_RE = re.compile(r"(?:\w+ ){0,3}(?:cam on|cam un|thanks?|thank you|tks|chuc ngu ngon|tam biet|bye)(?: \w+){0,7}")
_OKAY_RE = re.compile(
    r"(?:da |a |uh |um |uhm )*(?:ok|oke|okay|okie|okela|uh|um|uhm|vang|da|hieu roi|duoc roi|ro roi|hay qua|tot qua)"
    r"(?: (?:ban|ad|nha|nhe|roi|a|e|em|minh|hieu|ok|cam on))*")
_ASKS_RE = re.compile(r"\b(?:gi|nao|may|bao nhieu|khong|ko|sao|mon|nganh|hoc|tin)\b")
_SEMESTER_RE = re.compile(r"\b(?:hoc )?k[yi] (?:\d|mot|hai|dau|nay|toi|sau|nao|may)\b|\bhk ?\d\b")
# "học phí kỳ này" asks about money, not about which term a course is in.
_NOT_A_PLAN_RE = re.compile(r"\b(?:hoc phi|hoc bong|diem chuan|lich thi|thoi khoa bieu|dong tien)\b")
_MISSING = {"hoc phi": "học phí", "dong tien": "học phí", "hoc bong": "học bổng", "diem chuan": "điểm chuẩn",
            "lich thi": "lịch thi", "thoi khoa bieu": "thời khóa biểu"}
# The shared review line is worded for data reviewers.
_REVIEW_LINE = re.compile(r"Trạng thái review: verified; chưa xác minh hiệu lực hiện tại\s+hoặc áp dụng cho từng sinh viên\.")
_FOR_STUDENTS = "Số liệu theo quyết định ghi ở phần nguồn; bạn hỏi Khoa nếu cần xác nhận cho khóa của mình."
CLARIFY = "Bạn hãy nói rõ hơn ngành, khối kiến thức hoặc môn học cần tra cứu."
# Not BUSY: asking the same thing again may not help. The sentence itself is not to blame.
UNCLEAR = (
    "Trợ lý AI hiện chưa trả lời được nên mình chưa đọc hiểu được câu này. "
    f"Mình chỉ hỗ trợ tra cứu ngành học và chương trình đào tạo.\n\n{ABILITIES}")
_STUDY_WORDS = re.compile(
    r"\b(?:mon|nganh|hoc|tin|tc|chuong trinh|ctdt|dao tao|khoi|nhom|khoa|tot nghiep|tien quyet|bat buoc|tu chon"
    r"|de thi|lich thi|diem|lop|truong|viec|nghe|de cuong|tai lieu)\b")
# The programmes apply from the 2022 intake (curriculum note: "áp dụng từ khóa tuyển sinh 2022"); K67 entered then.
OLDER_COHORT = (
    "Dữ liệu hiện chỉ có chương trình áp dụng từ khóa tuyển sinh 2022, nên mình chưa xác nhận được cho khóa của bạn.")
# title_norm has removed the accents. A bare "K64" must be written together: "k 64" may mean "không".
_INTAKE_YEAR = re.compile(r"\b(?:khoa|tuyen sinh|nhap hoc|vao truong|qh)(?: tuyen sinh)?(?: nam)? (20[01]\d|202[01])\b")
_INTAKE_K = re.compile(r"\b(?:k|(?:khoa|hoc) k ?|khoa )(?:5\d|6[0-6])\b(?! (?:tin|tc|tiet|gio)\b)")


class HUSV2State(HUSRAGState, total=False):
    flag: dict[str, Any]
    turns: list[dict[str, Any]]  # the last answered turns as data; see app/hus/v2/turns.py
    refers_to: list[str]  # the courses "mấy môn đó" points to in this question
    direct: dict[str, Any] | None  # an answer code settled without an AI call; see app/hus/v2/direct.py
    next_course: str | None  # the course of a "còn môn X" follow-up to a table question
    unflagged: str | None  # the reply to a question nothing could flag
    by_keywords: bool  # the AI did not flag this turn, so part of the question may be missed
    missing: str  # what the question also asks that no table holds, such as "học phí"; only set without the AI


class V2Nodes:
    def __init__(self, base: HUSGraphNodes):
        self.base = base
        self._by_major: dict[str, list[Any]] | None = None

    def guard(self, state: HUSV2State) -> dict[str, Any]:
        """Only greetings and hard scope errors stop here; every other keyword guess is a hint."""
        found = self.base.input_guard(state) | {"flag": {}, "refers_to": [], "next_course": None, "direct": None,
                                               "unflagged": None, "by_keywords": False, "missing": ""}
        req = HUSQuestion.model_validate(state["request"])
        if found.get("route") == "basic":
            return found
        if reply := greeting_reply(req.question):
            return _basic(found | {"status": "answered", "diagnostic": None}, req, reply)
        if found.get("route") == "out_of_scope" and "nang cao" in " ".join(tokens(req.question)):
            courses = self.base.data.f2_courses(major=req.major, version=found["version"])
            titles = {c.course_code: c.course["course_name"].casefold() for c in courses}
            if any("nâng cao" in titles[c] for c in named_courses(req.question, courses)):
                # The shared guard only knows "Giải tích số"; the question also names "Giải tích số nâng cao".
                found |= {"route": None, "status": "answered", "diagnostic": None, "reply": ""}
        plain = " ".join(tokens(req.question))
        last = (state.get("turns") or [{}])[-1].get("flag") or {}
        reply = None
        if _ABOUT_BOT_RE.fullmatch(plain):
            reply = f"Mình là trợ lý tra cứu của Khoa Toán - Cơ - Tin học, HUS. {ABILITIES}"
        elif _THANKS_RE.fullmatch(plain) and not _ASKS_RE.search(plain):
            reply = THANKS
        elif _OKAY_RE.fullmatch(plain):
            reply = OKAY
        elif re.search(r"\bdap an\b", plain) and last.get("intent") == "suggested_assessment":
            reply = NO_ANSWER_KEY
        if reply:
            return _basic(found, req, reply)
        return found

    def _all_courses(self) -> dict[str, list[Any]]:
        """Courses of every programme, read once: the loader copies them on each request."""
        if self._by_major is None:
            self._by_major = {major: list(self.base.data.f2_courses(major=major, version=version))
                              for major, version in self.base.data.program_scopes().values()}
        return self._by_major

    def flag(self, state: HUSV2State) -> dict[str, Any]:
        req = HUSQuestion.model_validate(state["request"])
        version = state["version"]
        asked = without_greeting(req.question)  # only for the rules that must understand every word
        history = _history(state)
        courses = self.base.data.f2_courses(major=req.major, version=version)
        groups = self.base.data.f2_group_rules(major=req.major, version=version)
        turns = state.get("turns") or []
        refers_to = referred_courses(asked, turns)
        last_course = req.course_code or next((t["codes"][0] for t in reversed(turns) if len(t["codes"]) == 1), None)
        direct = None
        if self.base.data.get_f2_program(major=req.major, version=version) is not None:
            table = ProgramTable(self.base.data, req.major, version)
            last = turns[-1] if turns else {}
            if not refers_to and any(last.get("groups") or []) and not last.get("codes") and points_at_list(asked):
                # "trong đó" after a reply about one block means the courses of that block.
                inside = {c.course_code for key in last["groups"] if key for c in table.in_group(key)}
                refers_to = [c for c in table.courses if c in inside]
            direct = answer_directly(asked, turns, table, refers_to)
        if direct:
            second = FlagPart(dataset="f3", intent="course_content", course_codes=direct.named,
                              standalone_question=req.question) if direct.compare_content else None
            flag = QuestionFlag(dataset="f2", intent="table_question", course_codes=direct.named,
                                standalone_question=req.question, second=second)
            return self._flagged(flag, "code", refers_to=refers_to, direct=asdict(direct))
        flag = same_question_next_course(
            asked, turns[-1]["flag"] if turns else None, courses, last_course=last_course)
        next_course = flag.course_codes[0] if flag and flag.intent == "table_question" else None
        source, missing = "same question", ""
        if flag is None and len(refers_to) < 2 and (flag := plain_course_question(
                asked, list(courses), next(iter(refers_to), None) or req.course_code or _just_discussed(turns),
                pointed=bool(refers_to))):
            source = "code"
            flag.standalone_question = flag.standalone_question.replace(asked, req.question)
        if flag is None and (flag := plain_program_question(asked, turns[-1]["flag"] if turns else None)):
            source = "code"
        if flag is None and (flag := plain_compare_question(
                asked, list(courses), refers_to, last_pair(turns))):
            source = "code"
        if flag is None and (elsewhere := _in_other_programmes(self._all_courses(), req.model_copy(update={"question": asked}), courses)):
            flag = QuestionFlag(dataset="clarify", intent="none", standalone_question=req.question, reason=elsewhere)
            return self._flagged(flag, "code", refers_to=refers_to)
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
            missing = _missing_data(req.question)
            # "học máy mấy tín, học phí bao nhiêu": the keywords read only the part some table can answer.
            text = _rest_of_question(asked) if missing else req.question
            guard = self.base.input_guard(
                state | {"request": req.model_copy(update={"question": text}).model_dump()}) if missing and text else state
            flag = check_flag(keyword_flag(guard, text or req.question), question=text or req.question, courses=courses,
                              groups=groups, history=history, last_course=req.course_code)
        flag = about_referred(flag, refers_to, req.question, courses, pair=last_pair(turns))
        if missing and (not text or flag.dataset == "clarify"):
            flag = QuestionFlag(dataset="out_of_scope", intent="none", standalone_question=req.question)
        unflagged = None
        if source == "keywords" and flag.dataset == "clarify":
            unflagged = _unflagged_reply(req.question, courses)
        return self._flagged(
            flag, source, refers_to=refers_to, next_course=next_course, unflagged=unflagged, missing=missing)

    @staticmethod
    def _flagged(flag: QuestionFlag, source: str, **state: Any) -> dict[str, Any]:
        hidden = {"standalone_question", "reason"}
        LOGGER.info("Lookup v2 flag source=%s %s", source, flag.model_dump(exclude={**dict.fromkeys(hidden, True),
                                                                                    "second": hidden}))
        return {
            "flag": flag.model_dump(),
            "by_keywords": source == "keywords",
            **state,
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
                answers = [self._answer_part(req, parts[0], history, state)]
            else:
                # Pool threads start with an empty context, which would drop the turn's time budget.
                contexts = [copy_context() for _ in parts]
                with ThreadPoolExecutor(max_workers=len(parts)) as pool:
                    answers = list(pool.map(
                        lambda context, part: context.run(self._answer_part, req, part, history, state),
                        contexts, parts))
            result = compose(list(zip(parts, answers, strict=True)), has_more=flag.has_more)
            if _older_cohort(req.question) and any(
                    part.dataset == "f2" and answer.status == "answered"
                    for part, answer in zip(parts, answers, strict=True)):
                result.reply = _before_sources(result.reply, OLDER_COHORT)
            if state.get("by_keywords") and result.status == "answered":
                note = MAYBE_MORE if "Trợ lý AI" in result.reply else KEYWORDS_ONLY
                if state.get("missing"):
                    note = f"Mình chưa có dữ liệu về {state['missing']}. {note}"
                result.reply = _before_sources(result.reply, note)
        diagnostic: dict[str, Any] | None = {"code": result.diagnostic} if result.diagnostic else None
        if result.diagnostic == "scope_conflict" and flag.other_major:
            diagnostic["suggested_major"] = flag.other_major
        return {
            "status": result.status,
            "reply": _REVIEW_LINE.sub(_FOR_STUDENTS, result.reply),
            "generation_mode": result.generation_mode,
            "citations": [c.model_dump(mode="json") for c in result.citations],
            "response_facts": result.facts,
            "warnings": result.warnings,
            "diagnostic": diagnostic,
        }

    def _answer_part(
        self, req: HUSQuestion, flag: QuestionFlag, history: list[tuple[str, str]], state: HUSV2State,
    ) -> PipelineAnswer:
        if flag.dataset == "out_of_scope":
            text = " ".join(tokens(req.question))
            if missing := _missing_data(req.question):
                reply = f"Mình chưa có dữ liệu về {missing}.\n\n{ABILITIES}"
            else:
                reply = NO_SEMESTER if _SEMESTER_RE.search(text) else OUT_OF_SCOPE
            return PipelineAnswer(reply, status="no_information", generation_mode=None,
                                  diagnostic="unsupported_operation")
        if flag.dataset == "clarify":
            reply = state.get("unflagged") or flag.reason or CLARIFY
            return PipelineAnswer(reply, status="needs_clarification", generation_mode=None,
                                  diagnostic="clarification_required")
        if flag.intent == "table_question" and (direct := state.get("direct")):
            table = ProgramTable(self.base.data, req.major, state["version"])
            fields = direct["fields"]
            return table_reply(self.base.citation_resolver, table, direct["text"], direct["codes"], facts={
                "field": "table_question", "kind": "direct", "fields": fields, "targets": fields.get("targets") or [],
                "focus": direct["codes"] if direct["focus"] is None else direct["focus"]})
        if flag.intent == "table_question":
            return answer_table_question(
                self.base.data, self.base.citation_resolver, question=req, flag=flag, history=history,
                structured_model=self.base.structured_model, previous=state.get("refers_to"),
                turns=state.get("turns"), next_course=state.get("next_course"))
        if flag.dataset == "f2":
            return answer_f2(self.base.data, self.base.citation_resolver, req, flag)
        return answer_from_evidence(
            self.base.data, self.base.citation_resolver, question=req, flag=flag, history=history,
            structured_model=self.base.structured_model)

    def finish(self, state: HUSV2State) -> dict[str, Any]:
        messages = self.base._record_turn(
            state, state["reply"], citations=state.get("citations") or [],
            generation_mode=state.get("generation_mode"))
        if not state.get("flag"):
            return {"messages": messages}
        question = HUSQuestion.model_validate(state["request"]).question
        turns = add_turn(state.get("turns") or [], state["flag"], state.get("response_facts") or {}, question)
        return {"messages": messages, "turns": turns}


def _basic(found: dict[str, Any], req: HUSQuestion, reply: str) -> dict[str, Any]:
    """A reply that ends the turn in the guard, recorded like any other."""
    return {**found, "mode": "basic_chat", "route": "basic", "reply": reply, "messages": _turn_messages(
        req.question, reply, major=req.major, version=found["version"])}


def _missing_data(question: str) -> str:
    """What the question asks about that no table holds, such as "học phí"; empty when nothing."""
    found = _NOT_A_PLAN_RE.findall(" ".join(tokens(question)))
    return " và ".join(dict.fromkeys(_MISSING[term] for term in found))


_CLAUSE_END = re.compile(r"([,;.?!\n]+|\s(?:và|va|với|voi|rồi|roi|còn|con)\s)", re.IGNORECASE)
_ASKS_SOMETHING = re.compile(r"\b(?:gi|may|bao nhieu|sao|khong|ko|(?<!khi )(?<!luc )nao)\b")


def _rest_of_question(question: str) -> str:
    """The question without its clauses about data no table holds; empty when no other clause asks anything."""
    first, *others = _CLAUSE_END.split(question)
    clauses = [("", first), *zip(others[::2], others[1::2], strict=True)]
    kept = [(end, clause) for end, clause in clauses if not _missing_data(clause)]
    text = "".join(end + clause for end, clause in kept).strip(" ,;.?!\n")
    return text if _ASKS_SOMETHING.search(" ".join(tokens(text))) else ""


def _in_other_programmes(by_major: dict[str, list[Any]], req: HUSQuestion, courses: list[Any]) -> str | None:
    """A plain question about a course this programme does not have, such as "tiếng anh chuyên ngành"."""
    if named_courses(req.question, courses):
        return None
    found: dict[str, tuple[str, list[str]]] = {}
    for major, others in by_major.items():
        if major == req.major or not named_courses(req.question, others):
            continue
        flag = plain_course_question(req.question, others, None)
        for code in flag.course_codes if flag else []:
            name = next(c.course["course_name"] for c in others if c.course_code == code)
            found.setdefault(code, (name, []))[1].append(MAJOR_LABELS[major])
    # The same name in this programme under another code is not missing here.
    here = {title_norm(c.course["course_name"]) for c in courses}
    if not found or any(title_norm(name) in here for name, _ in found.values()):
        return None
    lines = [f"- {name} ({code}): có trong ngành {', '.join(labels)}." for code, (name, labels) in found.items()]
    return "\n\n".join([f"Chương trình {MAJOR_LABELS[req.major]} không có môn này.", "\n".join(lines),
                        "Muốn xem môn đó, bạn chọn lại ngành ở ô phía trên."])


def _unflagged_reply(question: str, courses: list[Any]) -> str:
    """What to say when the AI could not flag a question and the keywords cannot tell what it asks."""
    hints = resolve_course_details(expand_short_names(question, courses), courses,
                                   major_aliases=DEFAULT_MAJOR_ALIASES, field_terms=COURSE_FIELD_TERMS)
    codes = {*named_courses(question, courses), *extract_course_codes(question),
             *(h["course_code"] for h in hints if h["match_type"] != "fuzzy")}
    if not codes and not extract_group_keys(question) and not _STUDY_WORDS.search(title_norm(question)):
        return UNCLEAR
    name = next((c.course["course_name"] for c in courses if codes == {c.course_code}), None)
    if name is None:
        return BUSY
    # Each of these is answered by code, so it works while the AI does not. A few long names are not read
    # by code; their course code is.
    if plain_course_question(f"{name} mấy tín chỉ?", courses, None) is None:
        name = next(iter(codes))
    return (f"Bạn muốn hỏi gì về {name}?\n\n- {name} học những gì?\n- {name} mấy tín chỉ?\n"
            f"- {name} cần học trước môn gì?")


def _older_cohort(question: str) -> bool:
    text = title_norm(question)
    return bool(_INTAKE_YEAR.search(text) or _INTAKE_K.search(text))


def _before_sources(reply: str, note: str) -> str:
    """The page hides source lines only at the very end of a reply, so a note goes above them."""
    body, mark, tail = reply.partition("\n\nNguồn [")
    return f"{body}\n\n{note}{mark}{tail}"


def _just_discussed(turns: list[dict[str, Any]]) -> str | None:
    """The course of the last turn, when it was about one course only."""
    codes = turns[-1]["codes"] if turns else []
    return codes[0] if len(codes) == 1 else None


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
