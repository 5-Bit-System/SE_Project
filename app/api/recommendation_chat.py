"""Course-suggestion chat: the saved conversation, the choices it can offer and message reading.

Chat text is private: it is never logged and never echoed in an error.
"""

import asyncio
import logging
from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.auth import repository as auth_repository
from app.auth.dependencies import call as auth_call
from app.auth.dependencies import require_account
from app.catalog import load_catalog
from app.config import get_settings
from app.recommendation import chat_interpreter, chat_writer
from app.rules import _prepare_selection_context
from app.schemas.recommendation_chat import (
    MAX_STATE_BYTES,
    CatalogRequest,
    InterpretRequest,
    OptionsRequest,
    ReplyRequest,
    SaveChat,
    TermQuery,
)
from app.services import recommendation_chat_service as chats
from app.services.lookup_turns import TurnGate
from app.services.module_switches import require_module

router = APIRouter(dependencies=[Depends(require_module("recommendation"))])
logger = logging.getLogger(__name__)

INVALID = "invalid_recommendation_chat"
MAX_SAVE_BYTES = MAX_STATE_BYTES + 1024  # the state and its few sibling fields
MAX_REQUEST_BYTES = 65536
MESSAGES_PER_MINUTE = 20
LLM_SECONDS = 9.0
# Threads of its own, so a slow model cannot hold up the rest of the site.
llm_gate = TurnGate(running=4, waiting=12, wait_seconds=4)

Model = TypeVar("Model", bound=BaseModel)


async def read_body(request: Request, model: type[Model], limit: int) -> Model:
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > limit:
            raise HTTPException(413, INVALID)
    try:
        return model.model_validate_json(raw)
    except ValueError:
        raise HTTPException(422, INVALID) from None


def read_term(request: Request) -> TermQuery:
    try:
        return TermQuery.model_validate(dict(request.query_params))
    except ValueError:
        raise HTTPException(422, INVALID) from None


async def read_catalog(body: CatalogRequest):
    """The same program and selection checks as resolve_context, without a transcript."""
    try:
        catalog = await asyncio.to_thread(load_catalog, body.program_id)
        _prepare_selection_context(catalog, body.selected_track_id, body.selected_graduation_path_id)
    except ValueError:
        raise HTTPException(422, "academic_program_invalid") from None
    return catalog


@router.get("/me/recommendation-chat")
async def chat_load(request: Request):
    principal = await require_account(request)
    term = read_term(request)
    return {"chat": await auth_call(chats.load_chat, principal, term.academic_year_start, term.semester)}


@router.put("/me/recommendation-chat")
async def chat_save(request: Request):
    principal = await require_account(request)
    body = await read_body(request, SaveChat, MAX_SAVE_BYTES)
    try:
        state = body.stored_state()
    except ValueError:
        raise HTTPException(422, INVALID) from None
    if len(state.encode()) > MAX_STATE_BYTES:
        raise HTTPException(413, INVALID)
    return await auth_call(chats.save_chat, principal, body.academic_year_start, body.semester,
                           body.program_id, state, body.expected_version)


@router.delete("/me/recommendation-chat")
async def chat_delete(request: Request):
    principal = await require_account(request)
    term = read_term(request)
    await auth_call(chats.delete_chat, principal, term.academic_year_start, term.semester)
    return {"deleted": True}


@router.post("/me/recommendation-chat/options")
async def chat_choices(request: Request):
    await require_account(request)
    body = await read_body(request, OptionsRequest, MAX_REQUEST_BYTES)
    catalog = await read_catalog(body)
    return await asyncio.to_thread(chat_interpreter.chat_options, catalog, body.course_codes)


async def limit_messages(account_id: str) -> None:
    try:
        await auth_call(auth_repository.rate, "recommendation_chat", account_id, MESSAGES_PER_MINUTE, 60)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        raise HTTPException(429, "recommendation_chat_rate_limited") from None


async def read_message(catalog, body: InterpretRequest) -> tuple[dict | None, str]:
    context = {"list_codes": body.list_codes,
               "question": body.question.model_dump() if body.question else None}
    action = await asyncio.to_thread(chat_interpreter.read_by_rules, catalog, body.message, **context)
    if isinstance(action, dict):
        return action, "rules"
    settings = get_settings()
    if not settings.recommendation_llm_enabled or not (settings.gemini_api_key or settings.gemini_api_keys):
        return None, "none"
    action = await asyncio.wait_for(
        llm_gate.run(chat_interpreter.read_by_llm, catalog, body.message,
                     language=body.language, **context),
        LLM_SECONDS)
    return action, "llm"


@router.post("/me/recommendation-chat/interpret")
async def chat_interpret(request: Request):
    principal = await require_account(request)
    body = await read_body(request, InterpretRequest, MAX_REQUEST_BYTES)
    await limit_messages(principal["account_id"])
    catalog = await read_catalog(body)
    try:
        action, source = await read_message(catalog, body)
    except Exception as exc:  # Busy, too slow or broken: the page asks again with choices.
        logger.warning("Recommendation chat message was not read (%s)", type(exc).__name__)
        action = None
    if not isinstance(action, dict):
        return {"action": {"type": "unknown"}, "source": "none"}
    return {"action": action, "source": source}


NO_REPLY = {"text": None, "source": "none"}


@router.post("/me/recommendation-chat/reply")
async def chat_reply(request: Request):
    """Words for a list that is already chosen. The page has its own text, so failure is not an error."""
    principal = await require_account(request)
    body = await read_body(request, ReplyRequest, MAX_REQUEST_BYTES)
    try:
        await auth_call(auth_repository.rate, "recommendation_chat_reply", principal["account_id"],
                        MESSAGES_PER_MINUTE, 60)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        return NO_REPLY
    catalog = await read_catalog(body)
    try:
        facts = chat_writer.build_facts(catalog, body)
    except ValueError:
        raise HTTPException(422, INVALID) from None
    settings = get_settings()
    if not settings.recommendation_llm_enabled or not (settings.gemini_api_key or settings.gemini_api_keys):
        return NO_REPLY
    try:
        text = await asyncio.wait_for(llm_gate.run(chat_writer.write_reply, facts), LLM_SECONDS)
    except Exception as exc:  # Busy, too slow or broken.
        logger.warning("Recommendation chat reply was not written (%s)", type(exc).__name__)
        return NO_REPLY
    return {"text": text, "source": "llm"} if text else NO_REPLY
