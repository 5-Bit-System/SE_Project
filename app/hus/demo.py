"""Loopback RAG demo: only chat, pinned package metadata, static UI and source bytes.

Production account/context integration is separate; this app never imports its stack.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.hus.chat import HUSChatReply, chat
from app.hus.demo_course_context import DemoQuestion, explicit_course_question, follow_up_field
from app.hus.diagnostics import generation_diagnostic, log_block, model_error_message
from app.hus.llm.auto import AutoLLMPolicy, AutoLLMUnavailable, auto_enabled
from app.hus.llm.config import llm_rewrite_available
from app.hus.llm.generation import generate_reply
from app.hus.question_catalog import question_catalog
from app.hus.rag_loader import RAGDataError
from app.hus.retrieval_config import HUSRetrievalSettings
from app.hus.router import LABELS, support_router
from app.hus.source_response import source_response
from app.schemas.hus import HUSMajor, HUSQuestion
from app.services.hus_service import get_hus_answerer

app = FastAPI(title="HUS RAG — demo local", docs_url=None, redoc_url=None)
auto_policy = AutoLLMPolicy()
STATIC = Path(__file__).resolve().parents[1] / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(support_router, prefix="/hus", tags=["hus"])


def current_answerer():
    try:
        return get_hus_answerer()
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
    answerer = current_answerer()
    scopes = sorted(set(answerer.programs.values()))
    if len({major for major, _ in scopes}) != len(scopes):
        raise HTTPException(503, "Phiên bản chương trình chưa xác định duy nhất.")
    return {"majors": [{"id": major, "label": LABELS[major], "version": version} for major, version in scopes],
            **answerer.data.release_identity, 'llm_rewrite_available': llm_rewrite_available(),
            'retrieval_mode': HUSRetrievalSettings.from_env().mode,
            'llm_auto': auto_enabled(),
            'llm_quota_exhausted': auto_enabled() and auto_policy.quota_exhausted}


@app.post("/hus/chat", response_model=HUSChatReply)
def reply(payload: DemoQuestion):
    try:
        answerer = current_answerer()
        context = payload.course_context
        request = HUSQuestion.model_validate(payload.model_dump(exclude={'course_context'}))
        automatic = auto_enabled()
        field = follow_up_field(request, has_course_context=context is not None)
        if field and (context is None or (context.major, context.version) != (request.major, request.version)
                      or answerer.data.get_f2_course(context.course_code, major=context.major,
                                                     version=context.version) is None):
            answer = answerer._missing(request, None, 'Bạn đang hỏi môn nào? Hãy ghi mã hoặc tên học phần.',
                                       clarify=True)
            if automatic:
                request = request.model_copy(update={'allow_llm_rewrite': not auto_policy.quota_exhausted})
            reply_text, generation = generate_reply(request, answer, answer.reply)
            result = HUSChatReply(mode='hus_rag', reply=reply_text, hus_answer=answer, generation=generation)
        else:
            if field and context:
                request = explicit_course_question(request, context, field)
            result = auto_policy.reply(request, answerer) if automatic else chat(request, answerer)
        log_block((result.hus_answer.diagnostic if result.hus_answer else None)
                  or generation_diagnostic(result.generation))
        return result
    except AutoLLMUnavailable as error:
        log_block(error.diagnostic)
        raise HTTPException(502, {'diagnostic': error.diagnostic.model_dump(mode='json'),
                                 'message': model_error_message(error.diagnostic)}) from None
    except RAGDataError:
        raise HTTPException(503, "Dữ liệu hỏi đáp chưa sẵn sàng.") from None


@app.get("/hus/questions")
def questions(major: HUSMajor, version: str = Query(min_length=1, max_length=80)):
    answerer = current_answerer()
    if (major, version) not in set(answerer.programs.values()):
        raise HTTPException(404, "Không có ngành và phiên bản chương trình này.")
    try:
        return question_catalog(answerer.data, major=major, version=version)
    except RAGDataError:
        raise HTTPException(503, "Danh mục câu hỏi chưa sẵn sàng.") from None


@app.api_route("/hus/sources/{source_id}", methods=["GET", "HEAD"])
def source(request: Request, source_id: str, page: int | None = Query(default=None, ge=1)) -> Response:
    return source_response(request, current_answerer().citation_resolver.assets, source_id, page)
