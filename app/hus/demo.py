"""Loopback LangGraph HUS RAG demo: chat, pinned package metadata, static UI and source bytes.

Production account/context integration is separate; this app never imports the auth/product DB stack.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.hus.diagnostics import log_block
from app.hus.graph.llm import LLMUnavailableError
from app.hus.question_catalog import question_catalog
from app.hus.rag_loader import HUSRAGData, RAGDataError
from app.hus.router import LABELS
from app.hus.source_response import source_response
from app.hus.text_utils import extract_course_codes, tokens
from app.schemas.hus import HUSAnswer, HUSChatReply, HUSMajor, HUSQuestion
from app.services.hus_service import HUSRAGRuntime, build_hus_runtime

app = FastAPI(title="HUS RAG — demo local (LangGraph)", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = Path(__file__).resolve().parents[1] / "static"
RESET_COURSE_CONTEXT = "X-HUS-Reset-Course-Context"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class DemoCourseContext(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    major: HUSMajor
    version: str = Field(min_length=1, max_length=80)
    course_code: str = Field(pattern=r"^[A-Z]{3}\d{4}[A-Z]?$")


class DemoQuestion(HUSQuestion):
    course_context: DemoCourseContext | None = None


def _demo_llm_enabled() -> bool:
    # Standalone demo never requires DATABASE_URL or the product DB settings stack.
    if os.environ.get("HUS_RAG_LLM_ENABLED", "").strip().lower() in {"0", "false", "no", "off"}:
        return False
    if os.environ.get("HUS_LLM_ENABLED", "").strip().lower() in {"0", "false", "no", "off"}:
        return False
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


@lru_cache(maxsize=1)
def get_demo_runtime() -> HUSRAGRuntime:
    root = os.environ.get("HUS_RAG_ROOT")
    data = HUSRAGData.load_current(Path(root)) if root else HUSRAGData.load_current()
    llm_on = _demo_llm_enabled()
    demo_settings = Settings(
        storage_backend="json",
        database_model="hus",
        database_url="",
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        gemini_base_url="",
        gemini_model="",
        recommendation_llm_enabled=False,
        hus_rag_llm_enabled=llm_on,
        hus_rag_llm_model=os.environ.get("HUS_RAG_LLM_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
    )
    if llm_on:
        return build_hus_runtime(
            data=data,
            settings=demo_settings,
            checkpointer=MemorySaver(),
            vector_store=None,
        )
    return build_hus_runtime(
        data=data,
        settings=demo_settings,
        chat_model=None,
        checkpointer=MemorySaver(),
        vector_store=None,
    )


def current_runtime() -> HUSRAGRuntime:
    try:
        return get_demo_runtime()
    except (RAGDataError, OSError, ValueError):
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return FileResponse(STATIC / "hus-rag-demo.html")


@app.get("/hus/config")
def config():
    runtime = current_runtime()
    scopes = sorted(set(runtime.programs.values()))
    if len({major for major, _ in scopes}) != len(scopes):
        raise HTTPException(503, "Phiên bản chương trình chưa xác định duy nhất.")
    return {
        "majors": [{"id": major, "label": LABELS[major], "version": version} for major, version in scopes],
        **runtime.data.release_identity,
        "pipeline": "langgraph",
        "llm_enabled": runtime.chat_model is not None,
    }


def _resets_course_context(answer: HUSAnswer | None) -> bool:
    return answer is not None and (
        answer.dataset == "f1"
        or (answer.dataset == "f2" and not answer.facts.get("course_code"))
    )


@app.post("/hus/chat", response_model=HUSChatReply)
async def reply(payload: DemoQuestion, response: Response) -> HUSChatReply:
    runtime = current_runtime()
    context = payload.course_context
    request = HUSQuestion.model_validate(payload.model_dump(exclude={"course_context"}))
    if (
        request.course_code is None
        and not extract_course_codes(request.question)
        and context is not None
        and (context.major, context.version) == (request.major, request.version)
        and any(p in " ".join(tokens(request.question)) for p in ("mon do", "hoc phan do", "mon nay"))
        and runtime.data.get_f2_course(context.course_code, major=context.major, version=context.version) is not None
    ):
        request = request.model_copy(update={"course_code": context.course_code})
    try:
        # Standalone demo has no login; isolate each request thread (follow-ups pass course_context explicitly).
        result = await asyncio.to_thread(runtime.chat, request, account_id=f"standalone-demo-{uuid.uuid4().hex}")
        if result.hus_answer is not None:
            if result.hus_answer.diagnostic:
                log_block(result.hus_answer.diagnostic)
            if result.hus_answer.status != "answered" and result.hus_answer.facts:
                result = result.model_copy(
                    update={"hus_answer": result.hus_answer.model_copy(update={"facts": {}})}
                )
            if _resets_course_context(result.hus_answer):
                response.headers[RESET_COURSE_CONTEXT] = "1"
        return result
    except LLMUnavailableError as exc:
        raise HTTPException(503, str(exc)) from None
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@app.get("/hus/questions")
def questions(major: HUSMajor, version: str = Query(min_length=1, max_length=80)):
    runtime = current_runtime()
    if (major, version) not in set(runtime.programs.values()):
        raise HTTPException(404, "Không có ngành và phiên bản chương trình này.")
    try:
        return question_catalog(runtime.data, major=major, version=version)
    except RAGDataError:
        raise HTTPException(503, "Danh mục câu hỏi chưa sẵn sàng.") from None


@app.api_route("/hus/sources/{source_id}", methods=["GET", "HEAD"])
def source(request: Request, source_id: str, page: int | None = Query(default=None, ge=1)) -> Response:
    return source_response(request, current_runtime().citation_resolver.assets, source_id, page)
