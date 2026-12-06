import hashlib
import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.academic import router as academic_router
from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.hus import router as hus_router
from app.api.portal import router as portal_router
from app.api.routes import router as api_router
from app.config import get_settings
from app.errors import StorageDataError, StorageUnavailable
from app.services.operational_metrics import classify_route_group, metrics_recorder

logger = logging.getLogger(__name__)


def _initial_readiness_state() -> dict[str, Any]:
    return {
        "ready": False,
        "startup_ms": 0.0,
        "subsystems": {
            "storage": {"ready": False, "detail": None},
            "auth": {"ready": False, "detail": None},
            "hus_rag": {
                "ready": False,
                "warmed": False,
                "skipped": False,
                "warmup_ms": 0.0,
                "release_id": None,
                "detail": None,
            },
            "llm": {
                "ready": False,
                "provider": None,
                "answer_policy": None,
                "llm_auto": False,
            },
        },
    }


_readiness_state: dict[str, Any] = _initial_readiness_state()


def get_readiness_state() -> dict[str, Any]:
    return deepcopy(_readiness_state)


def warmup_hus_rag() -> dict[str, Any]:
    from app.services.hus_service import get_hus_runtime

    started = time.perf_counter()
    runtime = get_hus_runtime()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {
        "ready": True,
        "warmed": True,
        "skipped": False,
        "warmup_ms": round(elapsed_ms, 2),
        "release_id": runtime.data.release_identity.get("release_id"),
        "detail": None,
    }


def check_storage_ready() -> None:
    if get_settings().storage_backend == "postgres":
        from app.infrastructure.repositories import postgres_repository

        postgres_repository().ready()
    else:
        from app.catalog import list_catalogs

        if len(list_catalogs()) != 4:
            raise StorageDataError("Chưa có đủ bốn catalog")


def check_auth_ready():
    from sqlalchemy import text

    from app.auth import repository
    from app.auth.settings import settings as auth_settings

    config = auth_settings()
    if config.environment == 'production':
        if get_settings().storage_backend != 'postgres':
            raise StorageDataError('Production authentication requires PostgreSQL')
        with repository.engine().connect() as conn:
            if conn.execute(text('SELECT count(*) FROM accounts WHERE seeded_for_dev AND is_active')).scalar_one():
                raise StorageDataError('Production cannot run with active development seed accounts')


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    _readiness_state.clear()
    _readiness_state.update(_initial_readiness_state())
    startup_t0 = time.perf_counter()

    check_storage_ready()
    _readiness_state["subsystems"]["storage"]["ready"] = True

    check_auth_ready()
    _readiness_state["subsystems"]["auth"]["ready"] = True

    from app.integrations.daotao.runtime import startup
    from app.services.hus_service import shutdown_hus_runtime, startup_hus_runtime

    startup()
    settings = get_settings()
    if not settings.hus_warmup_on_startup:
        startup_hus_runtime()
    if settings.auto_sync_document_reviews and settings.storage_backend == "postgres":
        try:
            from app.api.admin import engine as admin_engine
            from app.crawler.document_review_service import sync_crawled_documents_and_reviews

            with admin_engine().begin() as conn:
                sync_res = sync_crawled_documents_and_reviews(conn)
                logger.info("Startup document review sync completed: %s", sync_res)
        except Exception as exc:
            logger.warning("Startup document review sync failed: %s", exc)

    if settings.hus_warmup_on_startup:
        try:
            hus_rag_state = warmup_hus_rag()
            _readiness_state["subsystems"]["hus_rag"] = hus_rag_state
            logger.info(
                "HUS RAG warmup completed in %.2f ms (release_id=%s)",
                hus_rag_state["warmup_ms"],
                hus_rag_state.get("release_id"),
            )
        except Exception as exc:
            _readiness_state["subsystems"]["hus_rag"] = {
                "ready": False,
                "warmed": False,
                "skipped": False,
                "warmup_ms": 0.0,
                "release_id": None,
                "detail": type(exc).__name__,
            }
            raise
    else:
        _readiness_state["subsystems"]["hus_rag"] = {
            "ready": True,
            "warmed": False,
            "skipped": True,
            "warmup_ms": 0.0,
            "release_id": None,
            "detail": "skipped_by_config",
        }

    llm_configured = bool(settings.hus_rag_llm_enabled and settings.gemini_api_key)
    _readiness_state["subsystems"]["llm"] = {
        "ready": True,
        "provider": "google_ai_studio" if llm_configured else None,
        "answer_policy": "langgraph",
        "llm_auto": llm_configured,
    }
    _readiness_state["startup_ms"] = round((time.perf_counter() - startup_t0) * 1000.0, 2)
    _readiness_state["ready"] = True
    try:
        yield
    finally:
        _readiness_state["ready"] = False
        shutdown_hus_runtime()
        from app.integrations.daotao.runtime import shutdown

        await shutdown()


app = FastAPI(title="Explainable Course Recommender", version="0.2.0", lifespan=lifespan)
STATIC_ROOT = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_ROOT), name="static")
app.include_router(api_router)
app.include_router(auth_router)
app.include_router(portal_router)
app.include_router(academic_router)
app.include_router(admin_router)
app.include_router(hus_router)


@app.middleware("http")
async def portal_boundary(request: Request, call_next):
    legacy = request.url.path.startswith('/profiles') or request.url.path in {
        '/recommendations', '/recommendations/what-if', '/eligibility', '/transcript/summary', '/advisor/chat'}
    hus_mutating = (
        request.url.path in {"/hus/chat", "/hus/chat/history", "/hus/retrieve"}
        and request.method not in {"GET", "HEAD"}
    )
    protected = legacy or hus_mutating or request.url.path.startswith(("/auth/", "/me/", "/admin/"))
    if protected:
        from app.auth.settings import settings as auth_settings
        allowed = set(auth_settings().allowed_origins)
        origin = request.headers.get("origin")
        if (str(request.base_url).rstrip("/") not in allowed
                or (request.method not in {"GET", "HEAD"} and origin not in allowed)):
            return JSONResponse({"detail": "origin_rejected"}, status_code=403,
                                headers={"Cache-Control": "no-store"})
    t0 = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - t0) * 1000.0

    path = request.url.path
    if not (path.startswith("/static/") or path == "/favicon.ico"):
        metrics_recorder.record_request(
            route_group=classify_route_group(path),
            path=path,
            method=request.method,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
    if protected:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    elif request.url.path == "/":
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    elif request.url.path.startswith("/hus/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index() -> HTMLResponse:
    template = (STATIC_ROOT / "index.html").read_text(encoding="utf-8")

    def version_asset(match: re.Match) -> str:
        name = match[2]
        path = STATIC_ROOT / name
        if not path.is_file():
            return match[0]
        revision = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        return f'{match[1]}/static/{name}?v={revision}"'

    markup = re.sub(r'(\b(?:src|href)=")/static/([^"?#]+)"', version_asset, template)
    return HTMLResponse(markup)


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    check_storage_ready()
    check_auth_ready()
    return {"status": "ok", "storage": get_settings().storage_backend}


@app.get("/ready/details")
def ready_details() -> JSONResponse:
    state = get_readiness_state()
    is_ready = bool(state.get("ready"))
    return JSONResponse(
        status_code=200 if is_ready else 503,
        headers={"Cache-Control": "no-store"},
        content={
            "status": "ready" if is_ready else "not_ready",
            "ready": is_ready,
            "startup_ms": state.get("startup_ms", 0.0),
            "subsystems": state.get("subsystems", {}),
        },
    )


@app.exception_handler(StorageUnavailable)
async def storage_unavailable_handler(request: Request, exc: StorageUnavailable) -> JSONResponse:
    logger.error("Storage unavailable for %s", request.url.path)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(StorageDataError)
async def storage_data_error_handler(request: Request, exc: StorageDataError) -> JSONResponse:
    logger.error("Stored data invalid for %s", request.url.path)
    return JSONResponse(
        status_code=500, content={"detail": "Dữ liệu máy chủ chưa hợp lệ; kiểm tra migration/seed"}
    )
