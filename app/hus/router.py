"""HUS RAG router.

Exposes question answering, retrieval context, catalog discovery, and source
document streaming for HUS curriculum data.
"""

from __future__ import annotations

import re
import sys
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import Field

from app.hus import chat_history_repository
from app.hus.answering import _f2_course_names
from app.hus.chat import HUSChatReply, basic_reply, program_overview_reply, workspace_chat
from app.hus.demo_course_context import (
    DemoCourseContext,
    DemoQuestion,
    course_reference_requested,
    explicit_course_question,
    explicit_major_question,
    follow_up_field,
)
from app.hus.diagnostics import generation_diagnostic, log_block
from app.hus.llm.auto import AutoLLMPolicy, AutoLLMUnavailable, auto_enabled
from app.hus.llm.config import llm_rewrite_provider
from app.hus.question_catalog import question_catalog
from app.hus.question_routing import (
    PROGRAM_FIELDS,
    credit_count_negated,
    out_of_scope,
    prerequisite_pair,
    question_intent,
    requested_program_fields,
    scoped_f2_has_unsupported_qualifier,
    unsupported_request,
)
from app.hus.rag_loader import RAGDataError
from app.hus.retrieval import COURSE_CODE, _tokens
from app.hus.source_response import source_response
from app.schemas.hus import (
    HUSAnswer,
    HUSChatHistoryAppend,
    HUSChatHistoryResponse,
    HUSChatMessage,
    HUSChatSessionCreate,
    HUSChatSessionCreateResponse,
    HUSChatSessionDetailResponse,
    HUSChatSessionListResponse,
    HUSChatSessionMessageAppend,
    HUSChatSessionMessageSavedResponse,
    HUSChatSessionSummary,
    HUSConversationTurn,
    HUSDiagnostic,
    HUSMajor,
    HUSQuestion,
    HUSRetrievalBundle,
)
from app.services import hus_service
from app.services.hus_service import get_hus_answerer, workspace_answerer

router = APIRouter(prefix="/hus", tags=["hus"])
support_router = APIRouter()
auto_policy = AutoLLMPolicy()
RESET_COURSE_CONTEXT = "X-HUS-Reset-Course-Context"

LABELS: dict[str, str] = {
    "mathematics": "Toán học",
    "mathematics_informatics": "Toán tin",
    "computer_science": "Khoa học máy tính và thông tin",
    "data_science": "Khoa học dữ liệu",
}


def current_answerer():
    try:
        demo_mod = sys.modules.get("app.hus.demo")
        if demo_mod and getattr(demo_mod, "get_hus_answerer", None) not in (None, get_hus_answerer):
            return demo_mod.get_hus_answerer()
        hus_api_mod = sys.modules.get("app.api.hus")
        if hus_api_mod and getattr(hus_api_mod, "get_hus_answerer", None) not in (None, get_hus_answerer):
            return hus_api_mod.get_hus_answerer()
        hus_router_mod = sys.modules.get("app.hus.router")
        if hus_router_mod and getattr(hus_router_mod, "get_hus_answerer", None) not in (None, get_hus_answerer):
            return hus_router_mod.get_hus_answerer()
        return hus_service.get_hus_answerer()
    except (RAGDataError, OSError, ValueError):
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@router.get("/config")
def config(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    answerer = current_answerer()
    scopes = sorted(set(answerer.programs.values()))
    if len({major for major, _ in scopes}) != len(scopes):
        raise HTTPException(503, "Phiên bản chương trình chưa xác định duy nhất.")
    rewrite_provider = llm_rewrite_provider(allow_local_ofm=True)
    return {
        "majors": [{"id": major, "label": LABELS[major], "version": version} for major, version in scopes],
        **answerer.data.release_identity,
        "llm_rewrite_available": rewrite_provider is not None,
        "llm_rewrite_provider": rewrite_provider,
        "answer_policy": getattr(answerer, "answer_policy", "legacy"),
        "llm_auto": auto_enabled(),
        "llm_quota_exhausted": auto_enabled() and auto_policy.quota_exhausted,
    }


def _program_question(request: HUSQuestion) -> bool:
    return (
        request.dataset in {"auto", "f2"}
        and request.course_code is None
        and (
            request.field in PROGRAM_FIELDS
            or request.group_key is not None
            or bool(requested_program_fields(request.question))
        )
    )


def _resets_course_context(request: HUSQuestion, answer: HUSAnswer | None) -> bool:
    if answer is not None and answer.status == "answered":
        if answer.dataset == "f2":
            codes = answer.facts.get("used_course_codes") or answer.facts.get("course_values") or ()
            if len(set(codes)) > 1:
                return True
        elif answer.dataset == "f3":
            codes = {c.metadata.get("course_code") for c in answer.citations}
            if len(codes - {None}) > 1:
                return True
    return answer is not None and (
        answer.dataset == "f1"
        or (
            answer.dataset == "f2"
            and not answer.facts.get("course_code")
            and bool(answer.facts.get("program_id") or _program_question(request))
        )
    )


def _changes_course_scope(request: HUSQuestion) -> bool:
    codes = {token for token in _tokens(request.question) if COURSE_CODE.fullmatch(token)}
    if request.dataset == "f1" or _program_question(request):
        return True
    if len(codes) > 1 and not prerequisite_pair(request.question):
        return True
    return (request.dataset == "auto" and request.course_code is None and not codes
            and not course_reference_requested(request) and question_intent(request.question)[0] == "f1")


class WorkspaceChatQuestion(DemoQuestion):
    recent_turns: tuple[HUSConversationTurn, ...] = Field(default=(), max_length=2)


_POLITE_PREFIX = r"(?:(?:cho (?:em|minh|toi) (?:hoi|biet|xem)|xin hoi) )?"
_COURSE_LABEL = r"(?:(?:mon(?: hoc)?|hoc phan) )?"
_CODE = r"(?P<code>[a-z]{3}\d{4}[a-z]?)"
_CREDIT_UNIT = r"(?:tin(?: chi)?|tc)"
_PROGRAM_SUBJECT = r"(?:chuong trinh(?: dao tao)?|ctdt|toan khoa)"
_EXACT_COURSE_CREDITS = (
    re.compile(
        rf"{_POLITE_PREFIX}{_COURSE_LABEL}{_CODE} "
        rf"(?:co )?(?:bao nhieu|may) {_CREDIT_UNIT}(?: vay| nhi| a)?"
    ),
    re.compile(
        rf"{_POLITE_PREFIX}(?:so )?{_CREDIT_UNIT} (?:cua )?{_COURSE_LABEL}{_CODE}"
        rf"(?: la (?:bao nhieu|may)(?: {_CREDIT_UNIT})?)?(?: vay| nhi| a)?"
    ),
)
_EXACT_PROGRAM_CREDITS = (
    re.compile(
        rf"{_POLITE_PREFIX}{_PROGRAM_SUBJECT} "
        rf"(?:co |can |yeu cau )?(?:tong (?:so |cong )?)?(?:bao nhieu|may) {_CREDIT_UNIT}"
        rf"(?: de tot nghiep)?(?: vay| nhi| a)?"
    ),
    re.compile(
        rf"{_POLITE_PREFIX}tong (?:so )?{_CREDIT_UNIT} (?:cua )?{_PROGRAM_SUBJECT}"
        rf"(?: la (?:bao nhieu|may)(?: {_CREDIT_UNIT})?)?(?: vay| nhi| a)?"
    ),
)
_EXACT_COURSE_F3 = (
    re.compile(
        rf"{_POLITE_PREFIX}(?:noi dung|muc tieu(?: hoc tap)?|chu de|tom tat(?: noi dung)?) "
        rf"(?:cua )?{_COURSE_LABEL}{_CODE}(?: la gi| gom nhung gi| gom gi| nhu the nao)?(?: vay| nhi| a)?"
    ),
    re.compile(
        rf"{_POLITE_PREFIX}{_COURSE_LABEL}{_CODE} "
        rf"(?:hoc|gom|co) (?:nhung |cac )?(?:(?:noi dung|chu de|kien thuc) )?(?:gi|nao)(?: vay| nhi| a)?"
    ),
)
_STANDALONE_OUT_OF_SCOPE = (
    re.compile(
        rf"{_POLITE_PREFIX}(?:hoc phi|diem chuan)(?: (?:nganh|truong|nam nay|hien tai|mot tin chi|1 tin chi))?"
        r" (?:la )?(?:bao nhieu|may)(?: tien)?(?: vay| nhi| a)?"
    ),
    re.compile(
        rf"{_POLITE_PREFIX}(?:thoi tiet(?: hom nay)?|lich hoc|thoi khoa bieu|hoc bong)"
        r"(?: (?:nhu the nao|the nao|ra sao|la gi|khi nao))?(?: vay| nhi| a)?"
    ),
)


def _filter_recent_turns(
    turns: tuple[HUSConversationTurn, ...],
    request: HUSQuestion,
    answerer,
) -> tuple[HUSConversationTurn, ...]:
    if not turns:
        return ()
    valid_versions = {version for major, version in answerer.programs.values() if major == request.major}
    if request.version is not None:
        if request.version not in valid_versions:
            return ()
        expected_version = request.version
    elif len(valid_versions) == 1:
        expected_version = next(iter(valid_versions))
    else:
        return ()
    release_id = answerer.data.release_identity.get("release_id")
    if not release_id:
        return ()
    filtered: list[HUSConversationTurn] = []
    for turn in turns:
        ctx = turn.context
        if (
            ctx.major != request.major
            or ctx.version != expected_version
            or ctx.release_id != release_id
        ):
            continue
        if not request.allow_generated_reference and ctx.dataset == "f3":
            continue
        if (
            ctx.course_code is not None
            and answerer.data.get_f2_course(ctx.course_code, major=request.major, version=expected_version) is None
        ):
            continue
        filtered.append(turn)
    return tuple(filtered)


def _workspace_fast_reply(request: HUSQuestion, answerer) -> HUSChatReply | None:
    if overview := program_overview_reply(request, answerer):
        return overview
    if (
        request.dataset == "auto"
        and request.course_code is None
        and request.field is None
        and (greeting := basic_reply(request.question)) is not None
    ):
        return HUSChatReply(mode="basic_chat", reply=greeting)

    text = " ".join(_tokens(request.question))

    # Strict definite blocker 1: explicit F3 without permission.
    if not request.allow_generated_reference:
        explicit_api_f3 = (
            request.dataset == "f3"
            or request.field in {"content", "suggested_assessment"}
            or (request.field == "objectives" and request.course_code is not None)
        )
        exact_course_f3 = False
        if (
            not explicit_api_f3
            and request.dataset == "auto"
            and request.field is None
            and request.group_key is None
            and request.source_id is None
            and request.program_variant is None
        ):
            f3_match = next((m for p in _EXACT_COURSE_F3 if (m := p.fullmatch(text))), None)
            if f3_match is not None:
                code = f3_match.group("code").upper()
                exact_course_f3 = request.course_code in {None, code}
        if explicit_api_f3 or exact_course_f3:
            answer = answerer.answer(request)
            if answer.diagnostic is not None and answer.diagnostic.code == "permission_required":
                return HUSChatReply(mode="hus_rag", reply=answer.reply, hus_answer=answer)

    # Strict definite blocker 2: standalone clear out-of-scope question.
    if (
        request.dataset == "auto"
        and request.course_code is None
        and request.field is None
        and request.group_key is None
        and request.source_id is None
        and request.program_variant is None
        and any(p.fullmatch(text) for p in _STANDALONE_OUT_OF_SCOPE)
        and (out_of_scope(request.question) or unsupported_request(request.question))
    ):
        answer = answerer.answer(request)
        if answer.status == "no_information" and not answer.citations:
            reply = "Nội dung này nằm ngoài phạm vi tra cứu của HUS Lookup."
            answer = answer.model_copy(update={
                "reply": reply,
                "dataset": None,
                "diagnostic": HUSDiagnostic(code="unsupported_operation"),
            })
            return HUSChatReply(mode="hus_rag", reply=reply, hus_answer=answer)

    # Narrow deterministically safe F2: whole-question exact clear course credits.
    if (
        request.dataset in {"auto", "f2"}
        and request.field in {None, "credits"}
        and request.group_key is None
        and request.source_id is None
        and request.program_variant is None
        and request.version is not None
    ):
        credit_match = next((m for p in _EXACT_COURSE_CREDITS if (m := p.fullmatch(text))), None)
        if credit_match is not None:
            code = credit_match.group("code").upper()
            course = (
                answerer.data.get_f2_course(code, major=request.major, version=request.version)
                if request.course_code in {None, code}
                else None
            )
            if (
                course is not None
                and not out_of_scope(request.question)
                and not unsupported_request(request.question)
                and not credit_count_negated(request.question)
                and not scoped_f2_has_unsupported_qualifier(
                    request.question, None, course_names=_f2_course_names(course) | {code.lower()}
                )
            ):
                answer = answerer.answer(request)
                if (
                    answer.status == "answered"
                    and answer.dataset == "f2"
                    and answer.facts.get("field") == "credits"
                    and answer.facts.get("course_code") == code
                ):
                    return HUSChatReply(mode="hus_rag", reply=answer.reply, hus_answer=answer)

    # Narrow deterministically safe F2: whole-question exact clear total program credits.
    if (
        request.dataset in {"auto", "f2"}
        and request.field in {None, "program_credits"}
        and request.course_code is None
        and request.group_key is None
        and request.source_id is None
        and request.program_variant is None
        and request.version is not None
        and any(p.fullmatch(text) for p in _EXACT_PROGRAM_CREDITS)
        and requested_program_fields(request.question) == ("program_credits",)
        and not out_of_scope(request.question)
        and not unsupported_request(request.question)
        and not credit_count_negated(request.question)
    ):
        program = answerer.data.get_f2_program(major=request.major, version=request.version)
        if program is not None and program.get("credits_required") is not None:
            answer = answerer.answer(request)
            if (
                answer.status == "answered"
                and answer.dataset == "f2"
                and answer.facts.get("field") == "program_credits"
            ):
                return HUSChatReply(mode="hus_rag", reply=answer.reply, hus_answer=answer)

    return None


@router.post("/chat", response_model=HUSChatReply)
def reply(payload: WorkspaceChatQuestion, response: Response) -> HUSChatReply:
    response.headers["Cache-Control"] = "no-store"
    try:
        answerer = current_answerer()
        context = payload.course_context
        explicit_fields = payload.model_fields_set - {"course_context", "recent_turns"}
        request = HUSQuestion.model_validate({name: getattr(payload, name) for name in explicit_fields})
        changes_scope = _changes_course_scope(request)
        filtered_turns = _filter_recent_turns(payload.recent_turns, request, answerer)
        active_context = None
        if not changes_scope:
            if filtered_turns:
                latest = filtered_turns[-1].context
                if latest.course_code and latest.dataset in {"f2", "f3"}:
                    active_context = DemoCourseContext(
                        course_code=latest.course_code, major=latest.major, version=latest.version,
                    )
            elif (context is not None and (context.major, context.version) == (request.major, request.version)
                    and answerer.data.get_f2_course(
                        context.course_code, major=context.major, version=context.version,
                    ) is not None):
                active_context = context

        field = follow_up_field(request, has_course_context=active_context is not None)
        major_follow_up = explicit_major_question(request, field)
        offline_request = major_follow_up or request
        missing_course = bool(field and not major_follow_up and active_context is None)
        if field and not major_follow_up and active_context:
            offline_request = explicit_course_question(request, active_context, field)

        if missing_course:
            answer = answerer._missing(
                request, None, "Bạn đang hỏi môn nào? Hãy ghi mã hoặc tên học phần.", clarify=True,
            )
            result = HUSChatReply(mode="hus_rag", reply=answer.reply, hus_answer=answer)
        elif getattr(answerer, "answer_policy", "legacy") == "grounded_rag":
            wants_grounded = (
                request.allow_llm_rewrite
                if "allow_llm_rewrite" in explicit_fields
                else auto_enabled()
            )
            fast_result = _workspace_fast_reply(request, answerer)
            if fast_result is not None:
                result = fast_result
            elif wants_grounded and llm_rewrite_provider(allow_local_ofm=True) is not None:
                try:
                    result = auto_policy.reply(
                        request,
                        answerer,
                        active_course_code=active_context.course_code if active_context else None,
                        recent_turns=filtered_turns,
                    )
                except AutoLLMUnavailable as error:
                    log_block(error.diagnostic)
                    fallback = workspace_chat(
                        offline_request.model_copy(update={"allow_llm_rewrite": False}),
                        answerer,
                    )
                    if fallback.hus_answer and fallback.hus_answer.status == "answered":
                        result = fallback.model_copy(update={"generation": error.generation})
                    else:
                        result = fallback
            else:
                result = workspace_chat(
                    offline_request.model_copy(update={"allow_llm_rewrite": False}),
                    answerer,
                )
        else:
            result = workspace_chat(offline_request, workspace_answerer(answerer))
        log_block(
            (result.hus_answer.diagnostic if result.hus_answer else None)
            or generation_diagnostic(result.generation)
        )
        if changes_scope or missing_course or _resets_course_context(offline_request, result.hus_answer):
            response.headers[RESET_COURSE_CONTEXT] = "1"
        return result
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


async def _resolve_account_id(request: Request) -> str:
    from app.auth.dependencies import require_account

    principal = await require_account(request)
    return str(principal["account_id"])


def _refresh_saved_program_links(messages: list[dict], major: str) -> list[dict]:
    resolver = None
    updated = []
    for message in messages:
        citations = []
        for citation in message.get("citations") or ():
            if (isinstance(citation, dict) and citation.get("dataset") == "f2"
                    and citation.get("source_id") == "canonical_f2" and citation.get("evidence_kind") == "web"):
                if resolver is None:
                    try:
                        resolver = current_answerer().citation_resolver
                    except HTTPException:
                        return messages
                citation = resolver.refresh_program_link(citation, major)
            citations.append(citation)
        updated.append({**message, "citations": citations})
    return updated


@support_router.get("/chat/history", response_model=HUSChatHistoryResponse)
async def get_chat_history(
    request: Request,
    response: Response,
    major: str = Query(...),
) -> HUSChatHistoryResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        raw_messages = chat_history_repository.get_history(account_id, major=major)
        messages = [HUSChatMessage(**msg) for msg in _refresh_saved_program_links(raw_messages, major)]
        return HUSChatHistoryResponse(account_id=account_id, major=major, messages=messages)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.post("/chat/history")
async def append_chat_history(
    payload: HUSChatHistoryAppend,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        messages = chat_history_repository.append_message(
            account_id=account_id,
            major=payload.major,
            message=payload.model_dump(),
        )
        return {"status": "saved", "count": len(messages)}
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.delete("/chat/history")
async def delete_chat_history(
    request: Request,
    response: Response,
    major: str | None = Query(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        chat_history_repository.clear_history(account_id=account_id, major=major)
        return {"status": "cleared"}
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.get("/chat/sessions", response_model=HUSChatSessionListResponse)
async def list_chat_sessions(
    request: Request,
    response: Response,
    major: HUSMajor = Query(...),
) -> HUSChatSessionListResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        raw_sessions = chat_history_repository.list_sessions(account_id=account_id, major=major)
        sessions = [HUSChatSessionSummary(**item) for item in raw_sessions]
        return HUSChatSessionListResponse(account_id=account_id, major=major, sessions=sessions)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.get("/chat/sessions/{session_id}", response_model=HUSChatSessionDetailResponse)
async def get_chat_session(
    session_id: str,
    request: Request,
    response: Response,
    major: HUSMajor = Query(...),
) -> HUSChatSessionDetailResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        detail = chat_history_repository.get_session(
            account_id=account_id,
            session_id=session_id,
            major=major,
        )
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(404, detail="session_not_found")
    messages = _refresh_saved_program_links(detail["messages"], major)
    return HUSChatSessionDetailResponse(**{**detail, "messages": messages})


@support_router.post("/chat/sessions", response_model=HUSChatSessionCreateResponse)
async def create_chat_session(
    payload: HUSChatSessionCreate,
    request: Request,
    response: Response,
) -> HUSChatSessionCreateResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        summary = chat_history_repository.create_session(
            account_id=account_id,
            major=payload.major,
            title=payload.title,
            session_id=payload.session_id,
        )
        return HUSChatSessionCreateResponse(session=HUSChatSessionSummary(**summary))
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.post(
    "/chat/sessions/{session_id}/messages",
    response_model=HUSChatSessionMessageSavedResponse,
)
async def append_chat_session_message(
    session_id: str,
    payload: HUSChatSessionMessageAppend,
    request: Request,
    response: Response,
) -> HUSChatSessionMessageSavedResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        saved = chat_history_repository.append_session_message(
            account_id=account_id,
            session_id=session_id,
            major=payload.major,
            message=payload.model_dump(),
        )
        return HUSChatSessionMessageSavedResponse(**saved)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@support_router.delete("/chat/sessions/{session_id}")
async def delete_chat_session(
    session_id: str,
    request: Request,
    response: Response,
    major: HUSMajor = Query(...),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        deleted = chat_history_repository.delete_session(
            account_id=account_id,
            session_id=session_id,
            major=major,
        )
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(404, detail="session_not_found")
    return {"status": "deleted", "session_id": session_id}


@support_router.delete("/chat/sessions")
async def clear_chat_sessions(
    request: Request,
    response: Response,
    major: HUSMajor = Query(...),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        chat_history_repository.clear_sessions(account_id=account_id, major=major)
        return {"status": "cleared"}
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc



@support_router.post("/retrieve", response_model=HUSRetrievalBundle)
def retrieve(
    request: HUSQuestion,
    response: Response,
    top_k: int = Query(default=5, ge=1, le=20),
) -> HUSRetrievalBundle:
    response.headers["Cache-Control"] = "no-store"
    try:
        return current_answerer().retrieve_context(request, top_k=top_k)
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@router.get("/questions")
def questions(
    major: HUSMajor,
    response: Response,
    version: str = Query(min_length=1, max_length=80),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    answerer = current_answerer()
    if (major, version) not in set(answerer.programs.values()):
        raise HTTPException(404, "Không có ngành và phiên bản chương trình này.")
    try:
        return question_catalog(answerer.data, major=major, version=version)
    except RAGDataError:
        raise HTTPException(503, "Danh mục câu hỏi chưa sẵn sàng.") from None


@router.api_route("/sources/{source_id}", methods=["GET", "HEAD"])
def source(
    request: Request,
    source_id: str,
    page: int | None = Query(default=None, ge=1),
) -> Response:
    return source_response(request, current_answerer().citation_resolver.assets, source_id, page)


router.include_router(support_router)
