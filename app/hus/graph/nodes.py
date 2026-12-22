"""LangGraph nodes implementing guardrails, LLM routing, F2 lookup, and RAG answering."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from app.hus.citations import CitationResolver, citation_line
from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import (
    CATALOG_FIELDS,
    PROGRAM_FIELDS,
    THESIS_ALTERNATIVE_TERMS,
    asked_groups,
    build_f2_extractive_answer,
    lookup_f2_course_facts,
    lookup_f2_program_facts,
    resolve_f2_citations,
    title_norm,
)
from app.hus.graph.llm import (
    ANSWER_PROMPT,
    ROUTER_PROMPT,
    redact_api_key,
)
from app.hus.graph.retriever import HUSHybridRetriever, HUSRetrievalScope
from app.hus.graph.schemas import RouteDecision
from app.hus.graph.state import PROMPT_HISTORY_WINDOW, HUSRAGState
from app.hus.program_catalog import render_notes
from app.hus.rag_loader import HUSRAGData, RAGChunk
from app.hus.release_text import strip_page_markers
from app.hus.retrieval import _body
from app.hus.text_utils import (
    COURSE_CODE,
    COURSE_FIELD_TERMS,
    extract_course_codes,
    extract_group_keys,
    requested_text,
    tokens,
)
from app.schemas.hus import HUSCitation, HUSQuestion

LOGGER = logging.getLogger(__name__)

_F1_FIELDS = frozenset({"introduction", "careers", "further_study", "objectives"})
_F3_FIELDS = frozenset({"content", "objectives", "suggested_assessment"})
_FAST_PATH_F2_FIELDS = frozenset({"credits", "prerequisites", "hours", "name", "program_credits", "group_rules"})
_COURSE_FOLLOWUP_TERMS = (
    " mon do ", " hoc phan do ", " mon nay ", " hoc phan nay ", " mon ay ", " hoc phan ay ",
)
_PREREQUISITE_TERMS = (
    " tien quyet ", " hoc truoc ", " hoc gi truoc ", " hoc mon gi truoc ",
    " hoc mon nao truoc ", " hoc nhung mon nao truoc ", " hoc hoc phan gi truoc ",
    " hoc hoc phan nao truoc ",
)
# "môn nào có tiên quyết là X", "môn nào phải học X trước", "X là tiên quyết của môn nào"
_DEPENDENTS_RE = re.compile(
    r"(?:mon|hoc phan)(?: hoc)? nao (?:co (?:dieu kien )?tien quyet la|(?:can|phai) (?:hoc )?\S.* truoc)"
    r"|la (?:dieu kien )?tien quyet cua (?:nhung |cac )?(?:mon|hoc phan)"
)
_FAST_PATH_BLOCK_TERMS = (
    " noi dung ", " hoc gi ", " muc tieu ", " de cuong ", " thi cuoi ky ",
    " phan tram ", " goi y danh gia ", " nen hoc ", " thoi khoa bieu ",
    " de tinh ", " goi y mon ", " hoc phi ", " diem chuan ",
    " nghe nghiep ", " viec lam ", " ra truong ", " gioi thieu ", " tong quan ",
    " so sanh ", " giai thich ", " tai sao ", " vi sao ",
)


def _detect_unambiguous_f2_fast_path(
    req: HUSQuestion,
    norm: str,
    *,
    detected_code: str | None,
    group_key: str | None,
    ambiguous_course: bool,
    has_followup_reference: bool,
) -> str | None:
    """Return F2 field for 0-LLM deterministic fast-path when query intent is unambiguous."""
    if req.dataset not in {"auto", "f2"}:
        return None
    if req.field is not None:
        return req.field if (req.dataset == "f2" and req.field in _FAST_PATH_F2_FIELDS) else None
    padded = f" {norm} "
    # Remove prerequisite phrases from the blocker check so "hoc gi truoc"
    # does not look like a syllabus-content question.
    blocker_text = padded
    for term in _PREREQUISITE_TERMS:
        blocker_text = blocker_text.replace(term, " ")
    if (has_followup_reference and not detected_code) or any(
        term in blocker_text for term in _FAST_PATH_BLOCK_TERMS
    ):
        return None
    if detected_code is not None:
        if any(t in padded for t in (" tin chi ", " may tin ", " bao nhieu tin ")):
            return "credits"
        if any(t in padded for t in _PREREQUISITE_TERMS):
            return "prerequisites"
        if any(t in padded for t in (" so tiet ", " so gio ", " bao nhieu gio ", " bao nhieu tiet ")):
            return "hours"
        return None
    if ambiguous_course:
        return None
    if group_key is not None:
        return "group_rules"
    if any(t in padded for t in (" tong tin chi ", " tong so tin chi ", " tong cong bao nhieu tin ")):
        return "program_credits"
    return None

# Only inherit for short F2 questions that do not name another subject.
_FOLLOWUP_FIELDS = {
    "prerequisites": re.compile(
        r"(?:mon |hoc phan )?(?:(?:do|nay|ay|day) (?:co )?)?(?:dieu kien )?tien quyet(?: la gi| gi| khong)?"
    ),
    "credits": re.compile(r"(?:mon|hoc phan) (?:do|nay|ay|day) (?:co )?(?:bao nhieu|may) (?:tin chi|tin|tc)"),
}
_GREETING_RE = re.compile(
    r"(?:xin )?chao(?: ban)? chuc (?:ban )?(?:mot )?ngay (?:tot lanh|vui ve)"
)
_QD_RE = re.compile(r"\b(?:qd\s*|quyet dinh\s+)(\d{3,6})\s+(\d{4})\b")
_CIT_INDEX_RE = re.compile(r"\[(\d+)\]")


def _validate_generated_reply(
    text: str,
    *,
    citations: list[HUSCitation],
    structured_facts: dict[str, Any],
    field: str | None,
) -> str | None:
    """Return failure reason if generated text invents out-of-range [N] citations or corrupts core F2 numbers."""
    max_cit = len(citations)
    for raw_idx in _CIT_INDEX_RE.findall(text):
        idx = int(raw_idx)
        if idx < 1 or idx > max_cit:
            return f"out_of_range_citation:{idx}>{max_cit}"

    course = structured_facts.get("course") if isinstance(structured_facts, dict) else None
    if isinstance(course, dict):
        code = str(course.get("course_code") or "").strip()
        if code and code.casefold() not in text.casefold():
            return f"missing_course_code:{code}"
        credits = course.get("credits")
        if field in {"credits", "course_info"} and credits is not None:
            if not re.search(rf"(?<!\d){int(credits)}(?!\d)", text):
                return f"missing_or_altered_credits:{credits}"

    program = structured_facts.get("program") if isinstance(structured_facts, dict) else None
    if isinstance(program, dict) and field == "program_credits":
        total = program.get("credits_required")
        if total is not None and not re.search(rf"(?<!\d){int(total)}(?!\d)", text):
            return f"missing_or_altered_total_credits:{total}"
    return None


def basic_reply(question: str) -> str | None:
    """Fast-path deterministic reply for greetings and built-in usage help."""
    text = " ".join(tokens(question))
    if text == "cach doc nguon":
        return (
            "Với câu trả lời dựa trên dữ liệu, đọc nội dung và phiên bản nguồn kèm theo. "
            "Các thẻ dẫn chứng bên dưới ghi tên nguồn và trạng thái review. "
            "Bấm tên nguồn để mở tài liệu khi có liên kết đã kiểm tra; "
            "nhãn “kiến thức AI” là nội dung tham khảo do AI sinh, không phải nguồn chính thức."
        )
    if text == "cach bat noi dung ai":
        return (
            "Đánh dấu “Cho phép kiến thức AI tham khảo” bên dưới ô nhập câu hỏi để xem nội dung học phần AI tham khảo. "
            "Nội dung AI không phải đề cương hay quy định đánh giá chính thức."
        )
    if text in {"chao", "xin chao", "chao ban", "xin chao ban", "hi", "hello", "alo"} or _GREETING_RE.fullmatch(text):
        return "Chào bạn! Bạn muốn tìm hiểu về ngành học, chương trình đào tạo hay một học phần?"
    if text in {"cam on", "cam on ban", "thanks", "thank you", "ok cam on"}:
        return "Rất vui được giúp bạn. Bạn có thể hỏi tiếp về ngành học hoặc học phần."
    if text in {"tam biet", "bye", "hen gap lai", "goodbye"}:
        return "Hẹn gặp lại bạn!"
    if text in {"ban la ai", "ban co the lam gi", "ban giup duoc gi", "toi co the hoi gi", "huong dan su dung"}:
        return (
            "Tôi là Trợ lý học vụ HUS. Tôi hỗ trợ thông tin ngành học, dữ kiện chương trình (tín chỉ, tiên quyết, giờ học, nhóm kiến thức) "
            "và nội dung học phần tham khảo cho 4 ngành của Khoa Toán - Cơ - Tin học."
        )
    return None


def _extract_message_text(msg: Any) -> str:
    """Extract plain text from LangChain AIMessage/str/content-block lists (Gemini v4 blocks)."""
    content = getattr(msg, "content", msg)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text" and block.get("text"):
                parts.append(str(block["text"]))
        return "\n".join(parts).strip()
    return str(content or "").strip()


def _format_history(messages: list[AnyMessage]) -> str:
    recent = messages[-PROMPT_HISTORY_WINDOW:] if messages else []
    if not recent:
        return "(Chưa có lịch sử hội thoại)"
    lines = []
    for msg in recent:
        role = "Sinh viên" if isinstance(msg, HumanMessage) else "Trợ lý"
        snippet = " ".join(_extract_message_text(msg).split())[:350]
        lines.append(f"- {role}: {snippet}")
    return "\n".join(lines)


def _mentioned_majors(norm_text: str) -> set[str]:
    named, found = f" {norm_text} ", set()
    aliases = sorted(
        ((name, major) for major, names in DEFAULT_MAJOR_ALIASES.items() for name in names),
        key=lambda item: (item[0].startswith("nganh "), -len(item[0])),
    )
    for name, major in aliases:
        if f" {name} " in named:
            found.add(major)
            named = named.replace(f" {name} ", " ")
    return found


_LIST_START = re.compile(r"(?:[+\-•*]|\d+(?:\.\d+)*[.)])\s")


def _reflow_pdf_text(text: str) -> str:
    """Join PDF hard-wrapped lines into paragraphs, drop page-number lines and show
    markdown headings from docx quotes ("## 2. Mục tiêu") as plain lines (F1 source quotes)."""
    out: list[str] = []
    wrapped = False  # the previous line filled the PDF width (60–110 chars in the F1 sources)
    for raw in text.splitlines():
        line = raw.strip()
        heading = re.match(r"#{1,6}\s+", line)
        if heading:
            line = line[heading.end():]
        if line.isdigit():
            continue
        if not line:
            if not wrapped:  # a blank after a full-width line is a page break inside the paragraph
                out.append("")
            continue
        if wrapped and out and out[-1] and not heading and not _LIST_START.match(line):
            out[-1] += " " + line
        else:
            out.append(line)
        wrapped = not heading and 60 <= len(line) <= 110
    return "\n".join(out).strip()


# F1 sources also describe the high-quality / talent / advanced programs of a major; untagged
# major pages count as the standard program (#250).
_OTHER_PROGRAMS = {"high_quality": "Chương trình chất lượng cao", "talent": "Chương trình tài năng",
                   "advanced": "Chương trình tiên tiến"}
_PROGRAM_ORDER = ["Chương trình chuẩn", *_OTHER_PROGRAMS.values()]


def _program_type(metadata: dict[str, Any]) -> str:
    return _OTHER_PROGRAMS.get(metadata.get("program_variant"), "Chương trình chuẩn")


def _order_by_program_type(docs: list[Document]) -> list[Document]:
    """Keep the best standard and the best other-program passage in the top 3, grouped by program type."""
    kinds = [_PROGRAM_ORDER.index(_program_type(d.metadata)) for d in docs]
    best: dict[bool, int] = {}
    for i, kind in enumerate(kinds):
        best.setdefault(kind > 0, i)
    top = sorted(best.values())
    top += [i for i in range(len(docs)) if i not in top][: 3 - len(top)]
    rest = [i for i in range(len(docs)) if i not in top]
    return [docs[i] for i in sorted(top, key=kinds.__getitem__) + sorted(rest, key=kinds.__getitem__)]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _history_course(
    messages: list[AnyMessage],
    *,
    major: str | None,
    version: str | None,
) -> str | None:
    # The latest course in the thread stays the target until another course is asked (#250, BL-004).
    for message in reversed(messages):
        if not isinstance(message, AIMessage):
            continue
        meta = message.additional_kwargs or {}
        nested = meta.get("course_context")
        if isinstance(nested, dict):
            if nested.get("major") != major or nested.get("version") != version:
                break
            code = nested.get("code")
            return code if isinstance(code, str) and code else None
        msg_major = meta.get("major")
        if msg_major is not None and msg_major != major:
            break
        if "curriculum_version" in meta and meta.get("curriculum_version") != version:
            break
        if "course_target" in meta:
            if meta.get("curriculum_version") != version:
                break
            return meta["course_target"]
    return None


def _turn_messages(
    question: str,
    reply: str,
    *,
    major: str | None = None,
    version: str | None = None,
    course_context: dict[str, Any] | None = None,
    citations: list[dict[str, Any]] | None = None,
    generation_mode: str | None = None,
) -> list[AnyMessage]:
    ts = _now_iso()
    extra: dict[str, Any] = {
        "citations": citations or [],
        "generation_mode": generation_mode,
        "timestamp": ts,
        "major": major,
        "curriculum_version": version,
    }
    if course_context:
        extra.update(course_context)
    return [
        HumanMessage(content=question, additional_kwargs={"timestamp": ts}),
        AIMessage(content=reply, additional_kwargs=extra),
    ]


def _clear_ephemeral() -> dict[str, Any]:
    return {"retrieved_docs": [], "structured_facts": {}, "extractive_fallback": None}


_CAREER_TERMS = ("lam viec", "cong viec", "dam nhiem", "vi tri")
_FURTHER_STUDY_TERMS = ("hoc tiep", "hoc cao hon", "hoc tap nang cao")
_CAREER_STAT_TERMS = (" ty le ", " phan tram ", " luong ", " thu nhap ", " bao nhieu ", " so luong ")


# "chương trình chất lượng cao", "CTĐT chuẩn năm 2015", "hệ tiên tiến". Only programme words may stand in
# between, so "đào tạo nhân lực chất lượng cao" or "tuyển sinh từ năm 2012" are not requests for an old one.
# 2022 is allowed: the current programmes apply from the 2022 intake.
_SUPERSEDED_PROGRAM_RE = re.compile(
    r"\b(?:clc|(?:chuong trinh|ctdt|khung|he|lop|edition|phien ban)"
    r"(?: (?:chuong trinh|dao tao|cu nhan|dai hoc|nganh|chuan|tai nang|toan|tin|hoc|ung dung|may tinh|khoa hoc"
    r"|thong tin|du lieu|va|khmttt|khmt tt|khdl|ban|phien ban|ban hanh|ap dung|cua|nam|cu))*"
    r" (?:chat luong cao|tien tien|20[01]\d|202[01]))\b"
)
_SUPERSEDED_PROGRAM_REPLY = (
    "Tra cứu chỉ dùng chương trình đào tạo ban hành năm 2023, không có dữ liệu về các chương trình cũ, "
    "hệ chất lượng cao hoặc hệ tiên tiến."
)


def _asks_careers(question: str) -> bool:
    """Career positions of a program (f1), not employment statistics such as rates, salaries or counts."""
    padded = f" {' '.join(tokens(question))} ".replace(" chat luong ", " ")
    return any(p in padded for p in (" viec lam ", " nghe nghiep ")) and not any(
        p in padded for p in _CAREER_STAT_TERMS
    )


def fallback_route_decision(
    question: str,
    *,
    detected_code: str | None = None,
    group_key: str | None = None,
    scoped_content: bool = False,
) -> RouteDecision:
    """Deterministic fallback router used when LLM is disabled, unconfigured, or rate-limited (429)."""
    norm = " ".join(tokens(question))
    code = detected_code or next(iter(extract_course_codes(question)), None)
    gkey = group_key or next(iter(extract_group_keys(question)), None)

    if any(
        p in norm
        for p in (
            "nen hoc",
            "thoi khoa bieu",
            "lich hoc",
            "lop dang mo",
            "so lop",
            "de tinh",
            "goi y mon",
            "hoc phi",
            "diem chuan",
            "dang ky giup",
            "dang ky hoc phan",
            "thoi tiet",
        )
    ):
        return RouteDecision(route="out_of_scope", standalone_query=question)
    if not code and any(term in f" {norm} " for term in _COURSE_FOLLOWUP_TERMS):
        return RouteDecision(
            route="clarify",
            standalone_query=question,
            clarification_reason="Hãy nêu rõ mã hoặc tên học phần cần hỏi.",
        )
    if "goi y danh gia" in norm:
        return RouteDecision(route="f3", field="suggested_assessment", course_code=code, standalone_query=question)
    # Student statistics ("tỷ lệ/phần trăm sinh viên…") are out of scope, as in the LLM router prompt.
    if not code and "sinh vien" in norm and ("phan tram" in norm or "ty le" in norm):
        return RouteDecision(route="out_of_scope", standalone_query=question)
    if any(p in norm for p in ("phan tram", "ty le diem", "ty le cham", "quy dinh danh gia", "giua ky", "cuoi ky")):
        return RouteDecision(route="f3", field="official_assessment", course_code=code, standalone_query=question)
    if any(term in f" {norm} " for term in _PREREQUISITE_TERMS):
        return RouteDecision(route="f2", field="prerequisites", course_code=code, standalone_query=question)
    if any(p in norm for p in ("noi dung", "hoc gi")):
        return RouteDecision(route="f3", field="content", course_code=code, standalone_query=question)
    if "muc tieu" in norm and code:
        return RouteDecision(route="f3", field="objectives", course_code=code, standalone_query=question)
    if ("tin chi" in norm or "may tin" in norm or "bao nhieu tin" in norm) and code:
        return RouteDecision(route="f2", field="credits", course_code=code, standalone_query=question)
    if ("so tiet" in norm or "so gio" in norm) and code:
        return RouteDecision(route="f2", field="hours", course_code=code, standalone_query=question)
    if gkey:
        return RouteDecision(route="f2", field="group_rules", group_key=gkey, standalone_query=question)
    if any(p in norm for p in ("tong tin chi", "bao nhieu tin chi")) and not code:
        return RouteDecision(route="f2", field="program_credits", standalone_query=question)
    if any(p in norm for p in ("nhom kien thuc", "cac nhom")):
        return RouteDecision(route="f2", field="program_groups", standalone_query=question)
    # Career / further-study phrasings without a course code: "làm việc ở đâu", "học tiếp lên trình độ nào" (#250).
    padded = f" {norm} "
    if any(p in norm for p in ("nghe nghiep", "viec lam", "ra truong")) or (
        not code and any(f" {p} " in padded for p in _CAREER_TERMS)
    ):
        return RouteDecision(route="f1", field="careers", standalone_query=question)
    if any(p in norm for p in ("hoc len", "sau dai hoc", "thac si", "tien si")) or (
        not code and any(f" {p} " in padded for p in _FURTHER_STUDY_TERMS)
    ):
        return RouteDecision(route="f1", field="further_study", standalone_query=question)
    if any(p in norm for p in ("bao nhieu mon", "dem so mon", "liet ke")):
        fld = "program_course_list" if "liet ke" in norm else "program_course_count"
        return RouteDecision(route="f2", field=fld, standalone_query=question)
    if any(p in norm for p in ("gioi thieu", "tong quan")):
        return RouteDecision(route="f1", field="introduction", standalone_query=question)
    if "muc tieu" in norm:
        return RouteDecision(route="f1", field="objectives", standalone_query=question)
    if not code and any(p in norm for p in ("chuong trinh", "nganh", "dao tao", "huong toi")):
        return RouteDecision(route="f1", field=None, standalone_query=question)
    if code:
        if scoped_content:
            return RouteDecision(route="f3", field="content", course_code=code, standalone_query=question)
        return RouteDecision(route="f2", field="course_info", course_code=code, standalone_query=question)
    return RouteDecision(
        route="clarify",
        standalone_query=question,
        clarification_reason="Hãy nêu rõ ngành, khối kiến thức hoặc mã học phần cần tra cứu.",
    )


class HUSGraphNodes:
    """Node handlers bound to verified HUSRAGData, CitationResolver, optional PGVector, and ChatModel."""

    def __init__(
        self,
        data: HUSRAGData,
        citation_resolver: CitationResolver,
        *,
        chat_model: Any,
        structured_model: Any = None,
        vector_store: Any = None,
        api_key_for_redaction: str = "",
    ):
        self.data = data
        self.citation_resolver = citation_resolver
        self.chat_model = chat_model
        self.structured_model = structured_model if structured_model is not None else chat_model
        self.vector_store = vector_store
        self._api_key = api_key_for_redaction
        self._programs = data.program_scopes()
        self._chunk_by_id: dict[str, RAGChunk] = {}
        for ds in ("f1", "f3"):
            for major in {m for m, _ in self._programs.values()}:
                for chunk in data.chunks(ds, major=major, allow_generated=(ds == "f3")):
                    self._chunk_by_id[chunk.chunk_id] = chunk

    def _default_version(self, major: str) -> str | None:
        return next((v for m, v in self._programs.values() if m == major), None)

    def _safe_err(self, exc: Exception) -> str:
        return redact_api_key(str(exc), self._api_key)

    def input_guard(self, state: HUSRAGState) -> dict[str, Any]:
        """Reset all per-turn ephemeral fields, run basic fast-path, and enforce hard scope checks."""
        req = HUSQuestion.model_validate(state["request"])
        version = req.version or self._default_version(req.major)
        base: dict[str, Any] = {
            "version": version,
            "standalone_query": req.question,
            "detected_courses": [],
            "mode": "hus_rag",
            "route": None,
            "fast_path": False,
            "field": req.field,
            "course_code": req.course_code,
            "group_key": req.group_key,
            "structured_facts": {},
            "response_facts": {},
            "extractive_fallback": None,
            "retrieved_docs": [],
            "status": "answered",
            "diagnostic": None,
            "warnings": [],
            "citations": [],
            "reply": "",
            "generation_mode": None,
        }

        if req.dataset == "auto" and req.course_code is None and req.field is None and req.group_key is None:
            greeting = basic_reply(req.question)
            if greeting is not None:
                return {
                    **base,
                    "mode": "basic_chat",
                    "route": "basic",
                    "reply": greeting,
                    "messages": _turn_messages(req.question, greeting, major=req.major, version=version),
                }

        norm = " ".join(tokens(req.question))
        editions = {f"qd{num} {yr}" for num, yr in _QD_RE.findall(norm)}
        if editions and (len(editions) > 1 or (version and editions != {" ".join(tokens(version))})):
            msg = "Phiên bản trong câu hỏi không khớp phiên bản đã chọn."
            return {
                **base,
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "scope_conflict"},
                "reply": msg,
            }

        if _SUPERSEDED_PROGRAM_RE.search(norm):
            return {
                **base,
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "evidence_unavailable"},
                "reply": _SUPERSEDED_PROGRAM_REPLY,
            }

        mentioned = _mentioned_majors(norm)
        if mentioned and mentioned != {req.major}:
            target = next(iter(mentioned)) if len(mentioned) == 1 else None
            msg = (
                f"Bạn đang chọn {MAJOR_LABELS[req.major]} nhưng câu hỏi nhắc đến "
                f"{MAJOR_LABELS[target]}. Hãy chọn {MAJOR_LABELS[target]} ở ô ngành rồi hỏi lại."
                if target
                else "Câu hỏi nhắc đến nhiều ngành. Hãy chọn và hỏi một ngành mỗi lượt."
            )
            diag: dict[str, Any] = {"code": "scope_conflict"}
            if target:
                diag["suggested_major"] = target
            return {
                **base,
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": diag,
                "reply": msg,
            }

        codes = extract_course_codes(req.question)
        padded_q = f" {norm} "
        if (
            len(codes) == 2 and req.course_code is None and req.field is None and req.dataset in {"auto", "f2"}
            and any(t in padded_q for t in (" tin chi ", " may tin ", " bao nhieu tin "))
            and not any(t in padded_q for t in _PREREQUISITE_TERMS)
        ):  # "MAT3514 và MAT3504 môn nào nhiều tín chỉ hơn?"
            ordered = sorted(codes, key=lambda c: norm.index(c.lower()))
            return {
                **base,
                "route": "f2",
                "fast_path": True,
                "field": "credits",
                "course_code": None,  # two targets: a follow-up "môn đó" must stay ambiguous
                "detected_courses": [{"course_code": c, "course_name": "", "match_type": "code"} for c in ordered],
            }
        if len(codes) > 1 or (codes and req.course_code and req.course_code not in codes):
            return {
                **base,
                "route": "clarify",
                "status": "needs_clarification",
                "diagnostic": {"code": "unsupported_operation"},
                "reply": "Cần một mã học phần thống nhất cho mỗi câu hỏi.",
            }

        scoped_courses = self.data.f2_courses(major=req.major, version=version) if version else ()
        resolved = resolve_course_details(
            req.question,
            scoped_courses,
            major_aliases=DEFAULT_MAJOR_ALIASES,
            field_terms=COURSE_FIELD_TERMS,
        )
        # "Học máy nâng cao" is not "Học máy": a real "… nâng cao" title would have matched whole.
        if not (codes or req.course_code) and any(
            f" {' '.join(tokens(c['course_name']))} nang cao " in f" {norm} " for c in resolved
        ):
            return {
                **base,
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "evidence_unavailable"},
                "reply": "Không có môn này trong ngành và phiên bản đã chọn.",
            }
        detected_code = req.course_code or next(iter(codes), None)
        if detected_code is None and len(resolved) == 1:
            detected_code = resolved[0]["course_code"]
        group_key = req.group_key or next(iter(extract_group_keys(req.question)), None)
        if group_key is None and version and not (req.course_code or codes):
            groups = asked_groups(req.question, self.data.f2_group_rules(major=req.major, version=version))
            group = groups[0] if groups else None
            # A course name inside the group title ("Thống kê và Khai phá dữ liệu") still means the group,
            # and thesis-replacement questions mean the replacement groups, not the course "Khóa luận" (#255).
            if group and (
                all(title_norm(c["course_name"]) in title_norm(group["group_title"]) for c in resolved)
                or any(t in f" {norm} " for t in THESIS_ALTERNATIVE_TERMS)
            ):
                group_key, detected_code, resolved = group["group_key"], None, []
        has_followup_reference = (
            any(term in f" {norm} " for term in _COURSE_FOLLOWUP_TERMS) or norm == "hoc nhu the nao"
            # "nó" only with its accent: unaccented "no" is also "nợ" ("nợ môn").
            or re.search(r"(?<!\w)nó(?!\w)", unicodedata.normalize("NFC", req.question).casefold()) is not None
        )
        followup_field = (
            next((key for key, pattern in _FOLLOWUP_FIELDS.items() if pattern.fullmatch(norm)), None)
            if not (detected_code or resolved or group_key or req.field) and req.dataset in {"auto", "f2"}
            else None
        )
        if not (detected_code or resolved or group_key) and (has_followup_reference or followup_field):
            target = _history_course(state.get("messages") or [], major=req.major, version=version)
            if target and any(course.course_code == target for course in scoped_courses):
                detected_code = target
            if not detected_code:
                return {
                    **base,
                    "route": "clarify",
                    "status": "needs_clarification",
                    "diagnostic": {"code": "clarification_required"},
                    "reply": "Hãy nêu rõ mã hoặc tên học phần cần hỏi.",
                }
            if followup_field:
                return {
                    **base,
                    "route": "f2",
                    "fast_path": True,
                    "field": followup_field,
                    "course_code": detected_code,
                }
        fast_field = _detect_unambiguous_f2_fast_path(
            req,
            norm,
            detected_code=detected_code,
            group_key=group_key,
            ambiguous_course=len(resolved) > 1,
            has_followup_reference=has_followup_reference,
        )
        if req.field is None and (detected_code or resolved):
            padded = f" {requested_text(req.question)} "
            asked_fields = {
                field
                for field in ("name", "credits", "prerequisites", "hours")
                if any(f" {term} " in padded for term in COURSE_FIELD_TERMS[field])
            }
            if any(term in padded for term in (" ten gi ", " ten la gi ")):
                asked_fields.add("name")
            if any(term in padded for term in _PREREQUISITE_TERMS):
                asked_fields.add("prerequisites")
            if len(asked_fields) >= 2:
                # "X 4 tín chỉ và tiên quyết là Y?": Y is the premise to check, X the only subject (#252, E).
                cut = padded.find(" tien quyet la ")
                subject = resolve_course_details(padded[:cut], scoped_courses, major_aliases=DEFAULT_MAJOR_ALIASES,
                                                 field_terms=COURSE_FIELD_TERMS) if cut > 0 and len(resolved) > 1 else []
                if len(subject) == 1 and not codes:
                    resolved, detected_code = subject, subject[0]["course_code"]
                blocker_text = padded
                for term in _PREREQUISITE_TERMS:
                    blocker_text = blocker_text.replace(term, " ")
                if (
                    req.dataset in {"auto", "f2"} and not group_key
                    and asked_fields == {"credits", "prerequisites"}
                    and detected_code and (not resolved or {c["course_code"] for c in resolved} == {detected_code})
                    and not any(term in blocker_text for term in _FAST_PATH_BLOCK_TERMS)
                ):
                    fast_field = "credits_and_prerequisites"
                else:
                    return {
                        **base,
                        "route": "clarify",
                        "status": "needs_clarification",
                        "diagnostic": {"code": "unsupported_operation"},
                        "reply": "Chỉ hỗ trợ hỏi chung số tín chỉ và điều kiện tiên quyết của cùng một học phần.",
                    }
        if (
            req.dataset == "auto" and not (req.field or detected_code or resolved or group_key)
            and re.fullmatch(r"(?:(?:cho (?:toi |minh )?)?biet )?(?:khung|cau truc) chuong trinh(?: dao tao)? gom nhung gi", norm)
        ):
            fast_field = "program_groups"
        if detected_code and req.field is None and req.dataset in {"auto", "f2"} and _DEPENDENTS_RE.search(norm):
            fast_field = "dependents"
        if fast_field is not None:
            return {
                **base,
                "route": "f2",
                "fast_path": True,
                "field": fast_field,
                "course_code": detected_code,
                "group_key": group_key,
                "detected_courses": resolved,
            }
        return {
            **base,
            "course_code": detected_code,
            "group_key": group_key,
            "detected_courses": resolved,
        }

    def llm_router(self, state: HUSRAGState) -> dict[str, Any]:
        """Classify F1/F2/F3/out_of_scope/clarify via structured output and apply hard Python guardrails."""
        req = HUSQuestion.model_validate(state["request"])
        version = state.get("version") or self._default_version(req.major)
        detected_code = state.get("course_code")
        group_key = state.get("group_key")
        standalone_query = req.question
        clarification_reason: str | None = None

        # Explicit dataset + field (e.g. catalog button) bypasses router LLM call
        if req.dataset != "auto" and req.field is not None:
            route = req.dataset
            field = req.field
            mentioned_other = None
        else:
            scoped_content = (
                req.dataset == "auto" and req.field is None and detected_code and version
                and len(state.get("detected_courses") or []) <= 1
                and f" {' '.join(tokens(req.question))}".endswith(" hoc nhu the nao")
                and self.data.get_f2_course(detected_code, major=req.major, version=version) is not None
            )
            if self.structured_model is None or scoped_content:
                decision = fallback_route_decision(
                    req.question, detected_code=detected_code, group_key=group_key,
                    scoped_content=bool(scoped_content),
                )
                if scoped_content and not state.get("detected_courses") and not extract_course_codes(req.question):
                    # Follow-up such as "học như thế nào ?": the course came from history, so name it for retrieval.
                    course = self.data.get_f2_course(detected_code, major=req.major, version=version)
                    decision.standalone_query = f"{course.course['course_name']} {req.question}"
            else:
                detected_desc = (
                    ", ".join(f"{c['course_code']} ({c['course_name']})" for c in (state.get("detected_courses") or []))
                    or (detected_code or "Không có")
                )
                try:
                    chain = ROUTER_PROMPT | self.structured_model.with_structured_output(RouteDecision)
                    decision = chain.invoke(
                        {
                            "major": req.major,
                            "major_label": MAJOR_LABELS[req.major],
                            "version": version or "chưa rõ",
                            "detected_courses": detected_desc,
                            "history": _format_history(state.get("messages") or []),
                            "question": req.question,
                        }
                    )
                except Exception as exc:
                    LOGGER.warning(
                        "LLM router failed (%s); falling back to deterministic routing",
                        self._safe_err(exc),
                    )
                    decision = fallback_route_decision(
                        req.question, detected_code=detected_code, group_key=group_key
                    )
            route = req.dataset if req.dataset != "auto" else decision.route
            field = req.field or decision.field
            standalone_query = decision.standalone_query.strip() or req.question
            mentioned_other = decision.mentioned_other_major
            clarification_reason = decision.clarification_reason
            if not detected_code and decision.course_code:
                cand = decision.course_code.strip().upper()
                if COURSE_CODE.fullmatch(cand.lower()):
                    detected_code = cand
            if not group_key and decision.group_key:
                group_key = decision.group_key.strip().upper()

        # Post-router hard Python guardrails (never delegated to LLM probability)
        if mentioned_other and mentioned_other != req.major:
            return {
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "scope_conflict", "suggested_major": mentioned_other},
                "reply": (
                    f"Bạn đang chọn {MAJOR_LABELS[req.major]} nhưng câu hỏi nhắc đến "
                    f"{MAJOR_LABELS[mentioned_other]}. Hãy chọn {MAJOR_LABELS[mentioned_other]} ở ô ngành rồi hỏi lại."
                ),
            }

        if field == "official_assessment":
            return {
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "evidence_unavailable"},
                "reply": (
                    "Chưa có thông tin đã xác minh về tỷ lệ điểm hay quy định đánh giá chính thức. "
                    "Bạn hãy đối chiếu đề cương học phần chính thức của khoa."
                ),
            }

        # The router LLM reads "việc làm … năm 2019" as an employment statistic (#257); careers text is f1 data.
        if route == "out_of_scope" and req.dataset == "auto" and not detected_code and _asks_careers(req.question):
            route, field, standalone_query = "f1", "careers", req.question

        if route == "out_of_scope":
            return {
                "route": "out_of_scope",
                "status": "no_information",
                "diagnostic": {"code": "unsupported_operation"},
                "reply": clarification_reason
                or "Câu hỏi nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo HUS.",
            }

        if route == "clarify":
            return {
                "route": "clarify",
                "status": "needs_clarification",
                "diagnostic": {"code": "clarification_required"},
                "reply": clarification_reason
                or "Bạn hãy nêu rõ hơn ngành, khối kiến thức hoặc mã học phần cần tra cứu.",
            }

        if route == "f3":
            if not detected_code:
                return {
                    "route": "clarify",
                    "status": "needs_clarification",
                    "diagnostic": {"code": "clarification_required"},
                    "reply": "Cần mã hoặc tên đầy đủ của học phần để tránh nhầm nội dung giữa các môn.",
                }
            if version and self.data.get_f2_course(detected_code, major=req.major, version=version) is None:
                return {
                    "route": "out_of_scope",
                    "status": "no_information",
                    "diagnostic": {"code": "evidence_unavailable"},
                    "reply": f"Không có học phần {detected_code} trong ngành và phiên bản đã chọn.",
                }
            if not req.allow_generated_reference:
                return {
                    "route": "clarify",
                    "status": "needs_clarification",
                    "diagnostic": {"code": "permission_required"},
                    "reply": "Cần bật “Cho phép kiến thức AI tham khảo” để xem nội dung học phần F3 do AI sinh.",
                }

        if route == "f2" and detected_code and version:
            if self.data.get_f2_course(detected_code, major=req.major, version=version) is None:
                return {
                    "route": "out_of_scope",
                    "status": "no_information",
                    "diagnostic": {"code": "evidence_unavailable"},
                    "reply": f"Không có học phần {detected_code} trong ngành và phiên bản đã chọn.",
                }

        if route == "f1":
            detected_code = None

        return {
            "route": route,
            "field": field,
            "course_code": detected_code,
            "group_key": group_key,
            "standalone_query": standalone_query,
        }

    def _record_turn(self, state: HUSRAGState, reply: str, **kwargs: Any) -> list[AnyMessage]:
        req = HUSQuestion.model_validate(state["request"])
        version = state.get("version")
        target = state.get("course_code") or ((state.get("structured_facts") or {}).get("course") or {}).get(
            "course_code"
        )
        course_context: dict[str, Any] | None = None
        if (
            # A clarification that already resolved one course keeps it for the follow-up (#252, D).
            (state.get("route") in {"f2", "f3"} and state.get("status") == "answered"
             or state.get("status") == "needs_clarification")
            and state.get("field") not in PROGRAM_FIELDS
            and target
        ):
            if version and self.data.get_f2_course(target, major=req.major, version=version):
                course_context = {"course_target": target}
        if course_context is None and (target or state.get("detected_courses") or extract_course_codes(req.question)):
            course_context = {"course_target": None}
        return _turn_messages(
            req.question,
            reply,
            major=req.major,
            version=version,
            course_context=course_context,
            **kwargs,
        )

    def blocked_or_clarify(self, state: HUSRAGState) -> dict[str, Any]:
        """Finalize blocked/clarify turns and persist turn messages cleanly."""
        reply = state.get("reply") or "Chưa đủ thông tin để trả lời câu hỏi này."
        return {
            **_clear_ephemeral(),
            "reply": reply,
            "citations": [],
            "messages": self._record_turn(state, reply),
        }

    def f2_lookup(self, state: HUSRAGState) -> dict[str, Any]:
        """Deterministic F2 table lookup for course & program curriculum facts."""
        req = HUSQuestion.model_validate(state["request"])
        version = state.get("version") or self._default_version(req.major)
        field = state.get("field") or ("course_info" if state.get("course_code") else "program_credits")
        course_code = state.get("course_code")
        group_key = state.get("group_key")

        pair = [c["course_code"] for c in state.get("detected_courses") or [] if c.get("match_type") == "code"]
        if field == "credits" and len(pair) == 2 and state.get("fast_path"):
            return self._compare_credits(req.model_copy(update={"version": version}), pair)
        extractive = build_f2_extractive_answer(
            self.data,
            self.citation_resolver,
            req.model_copy(update={"version": version}),
            course_code=course_code,
            field=field,
            group_key=group_key,
        )
        if extractive.status != "answered":
            return {
                "status": extractive.status,
                "diagnostic": extractive.diagnostic.model_dump() if extractive.diagnostic else None,
                "reply": extractive.reply,
                "route": "clarify" if extractive.status == "needs_clarification" else "out_of_scope",
            }

        structured: dict[str, Any] = {}
        if course_code and version:
            c_facts = lookup_f2_course_facts(self.data, course_code=course_code, major=req.major, version=version)
            if c_facts:
                structured["course"] = c_facts
        if (field in PROGRAM_FIELDS or group_key is not None or not course_code) and version:
            p_facts = lookup_f2_program_facts(
                self.data,
                major=req.major,
                version=version,
                group_key=group_key,
                field=field,
                include_group_courses=bool(group_key),
            )
            if p_facts:
                structured["program"] = p_facts
        if extractive.facts:
            structured["extractive_facts"] = extractive.facts

        response_facts: dict[str, Any] = dict(extractive.facts or {})
        if course_code:
            response_facts.setdefault("course_code", course_code)
        response_facts.setdefault("field", field)
        if "course" in structured and structured["course"].get("prerequisite_status"):
            response_facts["prerequisite_status"] = structured["course"]["prerequisite_status"]

        if state.get("fast_path"):
            return {
                "status": "answered",
                "structured_facts": structured,
                "response_facts": response_facts,
                "extractive_fallback": extractive.model_dump(mode="json"),
                "reply": extractive.reply,
                "generation_mode": "extractive",
                "citations": [c.model_dump(mode="json") for c in extractive.citations],
                "warnings": list(extractive.warnings),
            }
        return {
            "status": "answered",
            "structured_facts": structured,
            "response_facts": response_facts,
            "extractive_fallback": extractive.model_dump(mode="json"),
            "warnings": list(extractive.warnings),
        }

    def _compare_credits(self, req: HUSQuestion, pair: list[str]) -> dict[str, Any]:
        """Answer a two-course credit comparison from the F2 rows of both courses."""
        parts = [
            build_f2_extractive_answer(self.data, self.citation_resolver, req, course_code=code, field="credits")
            for code in pair
        ]
        missing = next((p for p in parts if p.status != "answered"), None)
        if missing is not None:
            return {
                "status": missing.status,
                "diagnostic": missing.diagnostic.model_dump() if missing.diagnostic else None,
                "reply": missing.reply,
                "route": "clarify" if missing.status == "needs_clarification" else "out_of_scope",
            }
        facts = [p.facts for p in parts]
        lines = [f"- **{f['course_code']}** — {f['course_name']}: **{f['value']} tín chỉ**" for f in facts]
        try:
            a, b = (int(f["value"]) for f in facts)
            lines.insert(0, "Hai học phần có cùng số tín chỉ." if a == b
                         else f"**{facts[0 if a > b else 1]['course_code']}** nhiều tín chỉ hơn.")
        except (TypeError, ValueError):
            pass  # non-numeric source value: show both, do not compare
        citations: list = []
        for part in parts:
            citations += [c for c in part.citations if c not in citations]
        warnings = list(dict.fromkeys(w for p in parts for w in p.warnings))
        reply = "\n\n".join(["\n".join(lines), *render_notes(warnings), *(citation_line(c) for c in citations)])
        return {
            "status": "answered",
            "structured_facts": {"courses": facts},
            "response_facts": {"field": "credits_comparison", "courses": [
                {"course_code": f["course_code"], "credits": f["value"]} for f in facts]},
            "reply": reply,
            "generation_mode": "extractive",
            "citations": [c.model_dump(mode="json") for c in citations],
            "warnings": warnings,
        }

    def hybrid_retrieve(self, state: HUSRAGState) -> dict[str, Any]:
        """Run Hybrid BM25 + PGVector (1024d cosine) retrieval with strict scope pre-filtering."""
        req = HUSQuestion.model_validate(state["request"])
        route = state["route"]
        if route not in {"f1", "f3"}:
            raise ValueError(f"hybrid_retrieve requires route 'f1' or 'f3', got {route!r}")
        version = state.get("version") or self._default_version(req.major)
        default_versions = {v for m, v in self._programs.values() if m == req.major}
        search_version = None if (route == "f1" and version in default_versions) else version
        field = state.get("field")
        valid_fields = _F1_FIELDS if route == "f1" else _F3_FIELDS
        scoped_field = field if field in valid_fields else None
        course_code = state.get("course_code") if route == "f3" else None
        query = state.get("standalone_query") or req.question

        scope = HUSRetrievalScope(
            dataset=route,
            major=req.major,
            version=search_version,
            course_code=course_code,
            field=scoped_field,
            program_variant=req.program_variant,
            allow_generated=req.allow_generated_reference,
            top_k=5,
        )
        docs = HUSHybridRetriever(data=self.data, scope=scope, vector_store=self.vector_store).invoke(query)
        if not docs and scoped_field is not None:
            broader = scope.model_copy(update={"field": None})
            docs = HUSHybridRetriever(data=self.data, scope=broader, vector_store=self.vector_store).invoke(query)
        if route == "f1" and req.program_variant is None and docs:
            if all(d.metadata.get("program_variant") in _OTHER_PROGRAMS for d in docs):
                standard = scope.model_copy(update={"program_variant": "standard", "top_k": 1})
                docs += HUSHybridRetriever(data=self.data, scope=standard, vector_store=self.vector_store).invoke(query)
            docs = _order_by_program_type(docs)

        structured = dict(state.get("structured_facts") or {})
        if route == "f3" and course_code and version and "course" not in structured:
            c_facts = lookup_f2_course_facts(self.data, course_code=course_code, major=req.major, version=version)
            if c_facts:
                structured["course"] = c_facts
        return {
            "retrieved_docs": [
                doc.model_copy(update={"page_content": strip_page_markers(doc.page_content)}) for doc in docs
            ],
            "structured_facts": structured,
        }

    def no_information(self, state: HUSRAGState) -> dict[str, Any]:
        """Emit structured no_information reply when retrieval returns no documents."""
        reply = "Chưa tìm thấy đoạn dữ liệu phù hợp trong phạm vi ngành/phiên bản đã chọn."
        return {
            **_clear_ephemeral(),
            "status": "no_information",
            "diagnostic": {"code": "retrieval_empty"},
            "reply": reply,
            "citations": [],
            "messages": self._record_turn({**state, "status": "no_information"}, reply),
        }

    def _build_citations_and_context(self, state: HUSRAGState) -> tuple[list[HUSCitation], str, list[str]]:
        req = HUSQuestion.model_validate(state["request"])
        version = state.get("version") or self._default_version(req.major)
        structured = state.get("structured_facts") or {}
        retrieved_docs = list(state.get("retrieved_docs") or [])
        citations: list[HUSCitation] = []
        sig_to_idx: dict[tuple[Any, ...], int] = {}
        warnings = list(state.get("warnings") or [])

        def _add_cit(cit: HUSCitation) -> int:
            # One [n] per chunk: merging chunks of one document hid every quote but the first (#252).
            sig = (cit.dataset, cit.source_id, cit.open_url, cit.metadata.get("chunk_id"))
            if sig in sig_to_idx:
                return sig_to_idx[sig]
            citations.append(cit)
            idx = len(citations)
            sig_to_idx[sig] = idx
            return idx

        sections: list[str] = []
        f2_cit_num: int | None = None
        fallback = state.get("extractive_fallback")
        if (
            state.get("field") in CATALOG_FIELDS
            and not state.get("group_key")
            and isinstance(fallback, dict)
            and fallback.get("citations")
        ):
            for raw_cit in fallback["citations"]:
                num = _add_cit(HUSCitation.model_validate(raw_cit))
                if f2_cit_num is None:
                    f2_cit_num = num
        elif ("course" in structured or "program" in structured) and version:
            f2_cits = resolve_f2_citations(
                self.data,
                self.citation_resolver,
                major=req.major,
                version=version,
                course_code=state.get("course_code"),
                group_key=state.get("group_key"),
                field=state.get("field"),
            )
            for cit in f2_cits:
                num = _add_cit(cit)
                if f2_cit_num is None:
                    f2_cit_num = num

        if "course" in structured:
            c = structured["course"]
            prereq_status = c.get("prerequisite_status") or "unknown"
            name_by_code = {
                p["course_code"]: p.get("course_name")
                for p in (c.get("prerequisites_named") or [])
                if p.get("course_code")
            }
            raw_variants = [
                " ".join(str(p).split()) for p in (c.get("prerequisites_raw") or []) if p and str(p).strip()
            ]
            groups_by_no: dict[int, list[str]] = {}
            for entry in c.get("prerequisite_groups") or []:
                if isinstance(entry, dict) and entry.get("prerequisite_course_code"):
                    code = str(entry["prerequisite_course_code"])
                    label = f"{code} ({name_by_code[code]})" if name_by_code.get(code) else code
                    gno = int(entry.get("group_no") or 1)
                    if label not in groups_by_no.setdefault(gno, []):
                        groups_by_no[gno].append(label)

            if prereq_status == "unknown":
                prereq_str = "Chưa rõ từ nguồn (dòng nguồn không ghi điều kiện tiên quyết)"
            elif groups_by_no:
                group_exprs = [" / ".join(groups_by_no[g]) for g in sorted(groups_by_no)]
                prereq_str = " VÀ ".join(f"({expr})" if " / " in expr and len(group_exprs) > 1 else expr for expr in group_exprs)
            elif raw_variants:
                prereq_str = "; ".join(dict.fromkeys(raw_variants))
            else:
                prereq_str = "Chưa rõ từ nguồn (dòng nguồn không ghi điều kiện tiên quyết)"

            lines = [
                f"### Dữ kiện học phần chính thức (F2){f' [{f2_cit_num}]' if f2_cit_num else ''}:",
                f"- Mã học phần: {c.get('course_code')}",
                f"- Tên học phần: {c.get('course_name')}",
                f"- Số tín chỉ: {c.get('credits')}",
                f"- Trạng thái tiên quyết: {prereq_status}",
                f"- Điều kiện tiên quyết: {prereq_str}",
            ]
            if raw_variants and prereq_status in {"unresolved", "conflict"}:
                lines.append(f"- Văn bản gốc cột tiên quyết: {' | '.join(dict.fromkeys(raw_variants))}")
            if c.get("has_prerequisite_conflict") or prereq_status == "conflict":
                lines.append("- Cảnh báo mâu thuẫn: Các dòng nguồn ghi điều kiện tiên quyết khác nhau; cần nêu rõ mâu thuẫn.")
            if c.get("unresolved_prerequisites"):
                lines.append(f"- Mã tiên quyết chưa chuẩn hóa hết: {', '.join(c['unresolved_prerequisites'])}")
            if c.get("hours"):
                lines.append(f"- Phân bổ giờ học: {json.dumps(c['hours'], ensure_ascii=False)}")
            deps = c.get("dependent_courses") or []
            if deps:
                dep_str = ", ".join(
                    f"{d['course_code']} ({d['course_name']})" if d.get("course_name") else d["course_code"]
                    for d in deps[:5]
                )
                lines.append(f"- Là học phần tiên quyết cho: {dep_str}")
            sections.append("\n".join(lines))

        if "program" in structured:
            p = structured["program"]
            p_lines = [
                f"### Dữ kiện chương trình đào tạo (F2){f' [{f2_cit_num}]' if f2_cit_num else ''}:",
                f"- Ngành: {p.get('major_name')}",
                f"- Phiên bản CTĐT: {p.get('version')}",
                f"- Tổng tín chỉ yêu cầu: {p.get('credits_required')}",
            ]
            for grp in (p.get("group_rules") or [])[:12]:
                p_lines.append(
                    f"  * Nhóm {grp.get('group_key')}: {grp.get('group_title')} "
                    f"(Tối thiểu: {grp.get('min_credits_if_selected')} tín chỉ)"
                )
            for gc in (p.get("group_courses") or [])[:30]:
                p_lines.append(f"  - {gc.get('course_code')}: {gc.get('course_name')} ({gc.get('credits')} tín chỉ)")
            sections.append("\n".join(p_lines))

        if "extractive_facts" in structured and isinstance(structured["extractive_facts"].get("value"), dict):
            val = structured["extractive_facts"]["value"]
            if "catalog_course_count" in val:
                sections.append(f"### Danh mục học phần F2:\n{json.dumps(val, ensure_ascii=False)}")

        if retrieved_docs:
            doc_lines = []
            for doc in retrieved_docs:
                cid = doc.metadata.get("chunk_id")
                chunk = self._chunk_by_id.get(cid) if isinstance(cid, str) else None
                if chunk is not None:
                    cit = self.citation_resolver.chunk(chunk, _body(chunk), len(citations) + 1)
                    num = _add_cit(cit)
                    if chunk.dataset == "f3" and chunk.metadata.get("warning"):
                        warnings.append(chunk.metadata["warning"])
                    elif chunk.dataset == "f1" and chunk.metadata.get("review_status") == "include_markdown":
                        warnings.append("Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.")
                else:
                    num = len(citations) + 1
                tag = f"[{num}] ({doc.metadata.get('dataset')}/{doc.metadata.get('field') or 'info'}"
                if doc.metadata.get("course_code"):
                    tag += f" - {doc.metadata['course_code']}"
                if doc.metadata.get("dataset") == "f1":
                    tag += f" - {_program_type(doc.metadata)}"
                    if doc.metadata.get("version") not in (None, "", "unknown"):
                        tag += f" {doc.metadata['version']}"  # lets the LLM tell a 2008 chunk from 2023
                tag += ")"
                doc_lines.append(f"{tag}:\n{doc.page_content.strip()}")
            sections.append("### Trích đoạn tài liệu đã kiểm chứng:\n" + "\n\n".join(doc_lines))

        numbered = [cit.model_copy(update={"citation_id": str(i)}) for i, cit in enumerate(citations, 1)]
        return numbered, "\n\n".join(sections), list(dict.fromkeys(warnings))

    def _extractive_reply(
        self,
        state: HUSRAGState,
        citations: list[HUSCitation],
        warnings: list[str],
    ) -> dict[str, Any]:
        fallback = state.get("extractive_fallback")
        if isinstance(fallback, dict) and fallback.get("reply"):
            return {
                "status": "answered",
                "reply": str(fallback["reply"]),
                "generation_mode": "extractive",
                "citations": fallback.get("citations") or [c.model_dump(mode="json") for c in citations],
                "warnings": fallback.get("warnings") or warnings,
            }
        docs = (state.get("retrieved_docs") or [])[:3]
        ext_cits: list[HUSCitation] = []
        parts: list[str] = []
        program = None
        for idx, d in enumerate(docs, 1):
            cid = d.metadata.get("chunk_id")
            chunk = self._chunk_by_id.get(cid) if isinstance(cid, str) else None
            if chunk is not None:
                ext_cits.append(self.citation_resolver.chunk(chunk, _body(chunk), idx))
            text = d.page_content.strip()
            if chunk is not None and chunk.dataset == "f1":
                part = f"[{idx}] {_reflow_pdf_text(text)}"
                if _program_type(chunk.metadata) != program:
                    program = _program_type(chunk.metadata)
                    part = f"{program}:\n{part}"
                parts.append(part)
            else:
                parts.append(f"[{idx}] {text}")
        snippet = "\n\n".join(parts)
        return {
            "status": "answered",
            "reply": snippet or "Chưa thể diễn đạt câu trả lời lúc này.",
            "generation_mode": "extractive",
            "citations": [c.model_dump(mode="json") for c in (ext_cits or citations)],
            "warnings": warnings,
        }

    def generate_answer(self, state: HUSRAGState) -> dict[str, Any]:
        """Generate natural grounded Vietnamese answer via LangChain prompt | chat_model with extractive fallback."""
        req = HUSQuestion.model_validate(state["request"])
        version = state.get("version") or self._default_version(req.major) or "chính thức"
        citations, context_text, warnings = self._build_citations_and_context(state)
        if not context_text.strip():
            return {"status": "no_information", "reply": "Chưa có đủ ngữ cảnh để trả lời.", "citations": []}

        if self.chat_model is None:
            return self._extractive_reply(state, citations, warnings)

        structured_facts = state.get("structured_facts") or {}
        if "course" in structured_facts:
            format_instruction = (
                "4. Tuyệt đối giữ nguyên số liệu F2 đã cung cấp (mã môn, tên môn, số tín chỉ, số tiết, tiên quyết); "
                "nếu nguồn ghi chưa rõ hoặc mâu thuẫn tiên quyết thì nêu đúng trạng thái. "
                "Mở đầu bằng mục ngắn '### Thông tin học phần' gồm gạch đầu dòng các trường F2, sau đó giải thích nội dung được hỏi."
            )
        elif "program" in structured_facts:
            format_instruction = (
                "4. Tuyệt đối giữ nguyên số liệu CTĐT F2 đã cung cấp (tổng tín chỉ, nhóm kiến thức, số lượng học phần). "
                "Không tạo mục '### Thông tin học phần'."
            )
        else:
            format_instruction = (
                "4. Trình bày mạch lạc, ngắn gọn bằng tiếng Việt theo đúng các trích đoạn tài liệu của ngành; "
                "không tạo mục '### Thông tin học phần'."
            )
        try:
            prompt_value = ANSWER_PROMPT.invoke(
                {
                    "major_label": MAJOR_LABELS[req.major],
                    "version": version,
                    "history": _format_history(state.get("messages") or []),
                    "question": state.get("standalone_query") or req.question,
                    "context": context_text,
                    "format_instruction": format_instruction,
                }
            )
            ai_msg = self.chat_model.invoke(prompt_value)
            text = _extract_message_text(ai_msg)
            if not text:
                raise ValueError("Empty LLM response")
            post_err = _validate_generated_reply(
                text,
                citations=citations,
                structured_facts=state.get("structured_facts") or {},
                field=state.get("field"),
            )
            if post_err:
                raise ValueError(f"post_check_failed:{post_err}")
            return {
                "status": "answered",
                "reply": text,
                "generation_mode": "grounded_llm",
                "citations": [c.model_dump(mode="json") for c in citations],
                "warnings": warnings,
            }
        except Exception as exc:
            LOGGER.warning("Answer generation failed; falling back to extractive: %s", self._safe_err(exc))
            return self._extractive_reply(state, citations, warnings)

    def finalize_citations(self, state: HUSRAGState) -> dict[str, Any]:
        """Validate citations, append compact turn messages, and clear heavy ephemeral fields."""
        raw_cits = list(state.get("citations") or [])
        if not raw_cits and (state.get("retrieved_docs") or state.get("structured_facts")):
            cits, _, warnings = self._build_citations_and_context(state)
            raw_cits = [c.model_dump(mode="json") for c in cits]
        else:
            warnings = list(state.get("warnings") or [])
            # Validate every citation through HUSCitation.evidence_contract
            raw_cits = [HUSCitation.model_validate(c).model_dump(mode="json") for c in raw_cits]

        reply = state.get("reply") or ""
        gen_mode = (state.get("generation_mode") or "extractive") if state.get("status") == "answered" else None
        return {
            **_clear_ephemeral(),
            "citations": raw_cits,
            "warnings": warnings,
            "messages": self._record_turn(state, reply, citations=raw_cits, generation_mode=gen_mode),
        }
