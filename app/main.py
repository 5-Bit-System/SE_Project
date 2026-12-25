import base64
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.academic import router as academic_router
from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.beta_feedback import router as beta_feedback_router
from app.api.hus import router as hus_router
from app.api.portal import router as portal_router
from app.api.recommendation_chat import router as recommendation_chat_router
from app.api.recommendation_roadmap import router as recommendation_roadmap_router
from app.api.routes import router as api_router
from app.config import get_settings
from app.errors import StorageDataError, StorageUnavailable
from app.services.module_switches import require_module
from app.services.module_switches import reset as reset_module_switches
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
    from app.services.hus_service import runtime_status

    state = deepcopy(_readiness_state)
    # Lookup can fail or recover after startup, so report what the loader last saw.
    loaded, value = runtime_status()
    hus_rag = state["subsystems"]["hus_rag"]
    if loaded is False:
        hus_rag.update(ready=False, warmed=False, skipped=False, release_id=None, detail=value)
    elif loaded and not hus_rag["ready"]:
        hus_rag.update(ready=True, warmed=True, release_id=value, detail=None)
    return state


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
    reset_module_switches()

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
                "detail": getattr(exc, "error_type", type(exc).__name__),
            }
            # Lookup only: the rest of the app must still start.
            logger.error("HUS RAG warmup failed; Lookup is unavailable (%s)", type(exc).__name__)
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


REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_ROOT = Path(__file__).resolve().parent / "static"


def _fastapi_docs_kwargs(environment: str | None = None) -> dict[str, str | None]:
    if environment is None:
        from dotenv import dotenv_values

        env = {**dotenv_values(REPO_ROOT / ".env.auth"), **os.environ}
        resolved = (env.get("APP_ENV") or "local").strip().lower()
    else:
        resolved = environment.strip().lower()
    if resolved == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(
    title="Explainable Course Recommender",
    version="0.2.0",
    lifespan=lifespan,
    **_fastapi_docs_kwargs(),
)


def _react_frontend_dist() -> Path | None:
    if os.environ.get("SERVE_REACT_FRONTEND", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return None
    override = os.environ.get("REACT_FRONTEND_DIST", "").strip()
    dist = Path(override) if override else (REPO_ROOT / "frontend" / "dist")
    if (dist / "index.html").is_file():
        return dist
    return None


def _safe_dist_file(base_dir: Path, rel_path: str) -> Path:
    resolved_base = base_dir.resolve()
    candidate = (resolved_base / rel_path).resolve()
    if not candidate.is_relative_to(resolved_base) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Not Found")
    return candidate


app.mount("/static", StaticFiles(directory=STATIC_ROOT), name="static")
app.include_router(api_router)
app.include_router(auth_router)
app.include_router(beta_feedback_router)
app.include_router(portal_router)
app.include_router(academic_router)
app.include_router(recommendation_chat_router)
app.include_router(recommendation_roadmap_router)
app.include_router(admin_router)
app.include_router(hus_router, dependencies=[Depends(require_module("lookup"))])


@app.middleware("http")
async def portal_boundary(request: Request, call_next):
    legacy = request.url.path.startswith('/profiles') or request.url.path in {
        '/recommendations', '/recommendations/what-if', '/eligibility', '/transcript/summary', '/advisor/chat'}
    hus_mutating = (
        request.url.path in {"/hus/chat", "/hus/chat/history", "/hus/retrieve"}
        and request.method not in {"GET", "HEAD"}
    )
    protected = legacy or hus_mutating or request.url.path.startswith(("/auth/", "/me/", "/admin/"))
    audit_ctx_token = None
    if protected:
        from app.api.auth import resolve_client_ip
        from app.auth.repository import reset_audit_context, set_audit_context
        from app.auth.settings import settings as auth_settings
        client_ip = resolve_client_ip(request)
        request.state.client_ip = client_ip
        allowed = set(auth_settings().allowed_origins)
        origin = request.headers.get("origin")
        if (str(request.base_url).rstrip("/") not in allowed
                or (request.method not in {"GET", "HEAD"} and origin not in allowed)):
            return JSONResponse({"detail": "origin_rejected"}, status_code=403,
                                headers={"Cache-Control": "no-store"})
        audit_ctx_token = set_audit_context(client_ip, request.headers.get("user-agent"))
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        if audit_ctx_token is not None:
            reset_audit_context(audit_ctx_token)
    duration_ms = (time.perf_counter() - t0) * 1000.0

    path = request.url.path
    if not (
        path.startswith(("/static/", "/assets/", "/fonts/"))
        or path in {"/favicon.ico", "/aurora-mesh.webp", "/favicon.svg"}
    ):
        metrics_recorder.record_request(
            route_group=classify_route_group(path),
            path=path,
            method=request.method,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
    if protected:
        private = path.startswith("/me/recommendation-chat")
        response.headers["Cache-Control"] = "private, no-store" if private else "no-store"
        response.headers["Pragma"] = "no-cache"
    elif request.url.path == "/":
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/"):
        if request.query_params.get("v"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
    elif request.url.path.startswith("/hus/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def cors_boundary(request: Request, call_next):
    origin = request.headers.get("origin")
    if not origin:
        return await call_next(request)

    from app.auth.settings import settings as auth_settings

    allowed = set(auth_settings().allowed_origins)
    is_preflight = request.method == "OPTIONS" and bool(
        request.headers.get("access-control-request-method")
    )
    if is_preflight:
        if origin not in allowed:
            return JSONResponse(
                {"detail": "origin_rejected"},
                status_code=403,
                headers={"Cache-Control": "no-store", "Vary": "Origin"},
            )
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS, HEAD",
                "Access-Control-Allow-Headers": "Content-Type, X-CSRF-Token, Authorization, Accept",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            },
        )

    response = await call_next(request)
    if origin in allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        existing_vary = response.headers.get("Vary")
        if not existing_vary:
            response.headers["Vary"] = "Origin"
        elif "origin" not in {item.strip().lower() for item in existing_vary.split(",")}:
            response.headers["Vary"] = f"{existing_vary}, Origin"
    return response


@app.get("/")
def index() -> HTMLResponse:
    react_dist = _react_frontend_dist()
    if react_dist is not None:
        return HTMLResponse((react_dist / "index.html").read_text(encoding="utf-8"))

    template = (STATIC_ROOT / "index.html").read_text(encoding="utf-8")

    def asset_revision(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]

    def version_asset(match: re.Match) -> str:
        name = match[2]
        path = STATIC_ROOT / name
        if not path.is_file():
            return match[0]
        return f'{match[1]}/static/{name}?v={asset_revision(path)}"'

    markup = re.sub(r'(\b(?:src|href)=")/static/([^"?#]+)"', version_asset, template)
    import_entries = {
        f"/static/{path.name}": f"/static/{path.name}?v={asset_revision(path)}"
        for path in sorted(STATIC_ROOT.glob("*.mjs"))
    }
    import_map = json.dumps({"imports": import_entries}, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    markup = markup.replace(
        '  <script src="/static/theme.js',
        f'  <script type="importmap">{import_map}</script>\n  <script src="/static/theme.js',
        1,
    )
    import_map_hash = base64.b64encode(hashlib.sha256(import_map.encode("utf-8")).digest()).decode("ascii")
    return HTMLResponse(markup, headers={"X-CSP-Import-Map": f"'sha256-{import_map_hash}'"})


@app.get("/assets/{file_path:path}", include_in_schema=False)
def react_assets(file_path: str) -> FileResponse:
    dist = _react_frontend_dist()
    if dist is None:
        raise HTTPException(status_code=404, detail="Not Found")
    target = _safe_dist_file(dist / "assets", file_path)
    return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/fonts/{file_path:path}", include_in_schema=False)
def react_fonts(file_path: str) -> FileResponse:
    dist = _react_frontend_dist()
    if dist is None:
        raise HTTPException(status_code=404, detail="Not Found")
    target = _safe_dist_file(dist / "fonts", file_path)
    return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/aurora-mesh.webp", include_in_schema=False)
def react_aurora_mesh() -> FileResponse:
    dist = _react_frontend_dist()
    if dist is None:
        raise HTTPException(status_code=404, detail="Not Found")
    target = _safe_dist_file(dist, "aurora-mesh.webp")
    return FileResponse(target, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/favicon.svg", include_in_schema=False)
def react_favicon_svg() -> FileResponse:
    dist = _react_frontend_dist()
    if dist is None:
        raise HTTPException(status_code=404, detail="Not Found")
    target = _safe_dist_file(dist, "favicon.svg")
    return FileResponse(target, headers={"Cache-Control": "public, max-age=86400"})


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
    # "ready" means the core app can serve; a broken optional module shows up as "degraded".
    degraded = is_ready and not all(item["ready"] for item in state["subsystems"].values())
    return JSONResponse(
        status_code=200 if is_ready else 503,
        headers={"Cache-Control": "no-store"},
        content={
            "status": "degraded" if degraded else "ready" if is_ready else "not_ready",
            "ready": is_ready,
            "degraded": degraded,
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
