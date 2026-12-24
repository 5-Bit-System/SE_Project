"""HUS RAG FastAPI router backed by LangGraph, PGVector 1024d, and PostgresSaver."""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.hus.diagnostics import log_block
from app.hus.graph.llm import LLMUnavailableError, redact_api_key
from app.hus.question_catalog import question_catalog
from app.hus.rag_loader import RAGDataError
from app.hus.source_response import source_response
from app.schemas.hus import (
    HUSChatHistoryResponse,
    HUSChatReply,
    HUSChatSessionSummary,
    HUSMajor,
    HUSQuestion,
    HUSRetrievalBundle,
)
from app.services import hus_service
from app.services.hus_service import HUSRAGRuntime, HUSRuntimeUnavailable, get_hus_runtime
from app.services.lookup_turns import LookupBusy

LOGGER = logging.getLogger(__name__)
router = APIRouter(prefix="/hus", tags=["hus"])

LABELS: dict[str, str] = {
    "mathematics": "Toán học",
    "mathematics_informatics": "Toán tin",
    "computer_science": "Khoa học máy tính và thông tin",
    "data_science": "Khoa học dữ liệu",
}

_DEFAULT_GET_HUS_RUNTIME = get_hus_runtime


def current_runtime() -> HUSRAGRuntime:
    try:
        if get_hus_runtime is not _DEFAULT_GET_HUS_RUNTIME:
            return get_hus_runtime()
        hus_api_mod = sys.modules.get("app.api.hus")
        if hus_api_mod and getattr(hus_api_mod, "get_hus_runtime", None) not in (
            None,
            _DEFAULT_GET_HUS_RUNTIME,
        ):
            return hus_api_mod.get_hus_runtime()
        return hus_service.get_hus_runtime()
    except HUSRuntimeUnavailable:
        # Already logged once by the loader; do not log every request during the retry delay.
        raise HTTPException(503, "hus_unavailable") from None
    except (RAGDataError, OSError, ValueError) as exc:
        LOGGER.warning("HUS runtime unavailable: %s", redact_api_key(str(exc), ""))
        raise HTTPException(503, "hus_unavailable") from None


async def _resolve_account_id(request: Request) -> str:
    from app.auth.dependencies import require_account

    principal = await require_account(request)
    return str(principal["account_id"])


@router.get("/config")
def config(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    runtime = current_runtime()
    scopes = sorted(set(runtime.programs.values()))
    if len({major for major, _ in scopes}) != len(scopes):
        raise HTTPException(503, "Phiên bản chương trình chưa xác định duy nhất.")
    return {
        "majors": [{"id": major, "label": LABELS[major], "version": version} for major, version in scopes],
        **runtime.data.release_identity,
    }


@router.post("/chat", response_model=HUSChatReply)
async def reply(
    payload: HUSQuestion,
    request: Request,
    response: Response,
    conversation_id: UUID | None = Query(default=None),
) -> HUSChatReply:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        runtime = await asyncio.to_thread(current_runtime)
        try:
            result = await hus_service.TURNS.run(
                runtime.chat, payload, account_id=account_id, conversation_id=conversation_id
            )
        except LookupBusy as exc:
            LOGGER.warning("Lookup turned a question away: %s", exc)
            return hus_service.busy_reply(payload)
        if result.hus_answer and result.hus_answer.diagnostic:
            log_block(result.hus_answer.diagnostic)
        return result
    except LLMUnavailableError as exc:
        raise HTTPException(503, str(exc)) from None
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@router.get("/chat/sessions", response_model=list[HUSChatSessionSummary])
async def list_chat_sessions(
    request: Request, response: Response, major: HUSMajor = Query(...)
) -> list[HUSChatSessionSummary]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    runtime = await asyncio.to_thread(current_runtime)
    return await asyncio.to_thread(runtime.list_sessions, account_id, major=major)


@router.get("/chat/history", response_model=HUSChatHistoryResponse)
async def get_chat_history(
    request: Request,
    response: Response,
    major: HUSMajor = Query(...),
    conversation_id: UUID | None = Query(default=None),
) -> HUSChatHistoryResponse:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        runtime = await asyncio.to_thread(current_runtime)
        messages = await asyncio.to_thread(
            runtime.get_history, account_id, major=major, conversation_id=conversation_id
        )
        return HUSChatHistoryResponse(account_id=account_id, major=major, messages=messages)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.delete("/chat/history")
async def delete_chat_history(
    request: Request,
    response: Response,
    major: HUSMajor | None = Query(default=None),
    conversation_id: UUID | None = Query(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    account_id = await _resolve_account_id(request)
    try:
        runtime = await asyncio.to_thread(current_runtime)
        await asyncio.to_thread(runtime.clear_history, account_id, major=major, conversation_id=conversation_id)
        return {"status": "cleared"}
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.post("/retrieve", response_model=HUSRetrievalBundle)
async def retrieve(
    payload: HUSQuestion,
    request: Request,
    response: Response,
    top_k: int = Query(default=5, ge=1, le=20),
) -> HUSRetrievalBundle:
    response.headers["Cache-Control"] = "no-store"
    await _resolve_account_id(request)
    try:
        runtime = await asyncio.to_thread(current_runtime)
        return await asyncio.to_thread(runtime.retrieve_context, payload, top_k=top_k)
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@router.get("/questions")
def questions(
    major: HUSMajor,
    response: Response,
    version: str = Query(min_length=1, max_length=80),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    runtime = current_runtime()
    if (major, version) not in set(runtime.programs.values()):
        raise HTTPException(404, "Không có ngành và phiên bản chương trình này.")
    try:
        return question_catalog(runtime.data, major=major, version=version)
    except RAGDataError:
        raise HTTPException(503, "Danh mục câu hỏi chưa sẵn sàng.") from None


@router.api_route("/sources/{source_id}", methods=["GET", "HEAD"])
def source(
    request: Request,
    source_id: str,
    page: int | None = Query(default=None, ge=1),
) -> Response:
    return source_response(request, current_runtime().citation_resolver.assets, source_id, page)
