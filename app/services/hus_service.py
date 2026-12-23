"""Cached LangGraph HUS RAG runtime (canonical data, PGVector 1024d, PostgresSaver/MemorySaver)."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from app.config import get_settings
from app.hus.citations import CitationResolver
from app.hus.graph.llm import (
    LLMUnavailableError,
    build_chat_model,
    build_embeddings,
    configured_api_keys,
    redact_api_key,
)
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.vector_store import (
    build_pgvector_store,
    normalize_psycopg_url,
    resolve_hus_postgres_url,
)
from app.hus.graph.workflow import (
    build_hus_rag_graph,
    clear_thread_history,
    get_thread_history,
    invoke_chat,
    list_thread_history,
    retrieve_hybrid_bundle,
)
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import (
    HUSChatMessage,
    HUSChatReply,
    HUSChatSessionSummary,
    HUSQuestion,
    HUSRetrievalBundle,
)

LOGGER = logging.getLogger(__name__)
_UNSET: Any = object()
_RUNTIME_LOCK = threading.Lock()
_CACHED_RUNTIME: HUSRAGRuntime | None = None
RETRY_SECONDS = 30.0
_clock = time.monotonic
_FAILURE: tuple[str, float] | None = None  # (error type, earliest retry)
_LOADED_RELEASE: Any = _UNSET


class HUSRuntimeUnavailable(RuntimeError):
    """The HUS runtime could not be loaded. Carries the error type only, never its message."""

    def __init__(self, error_type: str):
        super().__init__(f"HUS runtime unavailable ({error_type})")
        self.error_type = error_type


class HUSRAGRuntime:
    """Single runtime entry point holding canonical release, vector store, checkpointer, and graph."""

    def __init__(
        self,
        data: HUSRAGData,
        *,
        chat_model: Any,
        structured_model: Any = None,
        checkpointer: BaseCheckpointSaver,
        vector_store: Any = None,
        pool: Any = None,
        asset_root: Path | None = None,
        api_key_for_redaction: str | tuple[str, ...] = "",
        degraded_checkpointer: bool = False,
    ):
        self.data = data
        self.programs = data.program_scopes()
        self.citation_resolver = CitationResolver(
            data, **({"asset_root": asset_root} if asset_root is not None else {})
        )
        self.vector_store = vector_store
        self.checkpointer = checkpointer
        self._pool = pool
        self.chat_model = chat_model
        self._api_key = api_key_for_redaction
        self._degraded_checkpointer = degraded_checkpointer
        self._graph = build_hus_rag_graph(
            HUSGraphNodes(
                data,
                self.citation_resolver,
                chat_model=chat_model,
                structured_model=structured_model,
                vector_store=vector_store,
                api_key_for_redaction=api_key_for_redaction,
            ),
            checkpointer=checkpointer,
        )

    def chat(self, request: HUSQuestion, *, account_id: str, conversation_id: UUID | None = None) -> HUSChatReply:
        return invoke_chat(
            self._graph,
            request,
            account_id=account_id,
            conversation_id=conversation_id,
            release_identity=self.data.release_identity,
        )

    def get_history(self, account_id: str, *, major: str, conversation_id: UUID | None = None) -> list[HUSChatMessage]:
        return get_thread_history(self._graph, account_id=account_id, major=major, conversation_id=conversation_id)

    def list_sessions(self, account_id: str, *, major: str) -> list[HUSChatSessionSummary]:
        return list_thread_history(self._graph, self.checkpointer, account_id=account_id, major=major)

    def clear_history(self, account_id: str, *, major: str | None = None, conversation_id: UUID | None = None) -> None:
        clear_thread_history(self.checkpointer, account_id=account_id, major=major, conversation_id=conversation_id)

    def retrieve_context(self, request: HUSQuestion, *, top_k: int = 5) -> HUSRetrievalBundle:
        return retrieve_hybrid_bundle(
            self.data,
            self.citation_resolver,
            request,
            vector_store=self.vector_store,
            top_k=top_k,
        )

    def close(self) -> None:
        if self._pool is not None:
            try:
                self._pool.close()
            except Exception as exc:
                LOGGER.warning("Failed closing PostgresSaver pool cleanly: %s", redact_api_key(str(exc), self._api_key))
            self._pool = None
        engine = getattr(self.vector_store, "_engine", None)
        if engine is not None and hasattr(engine, "dispose"):
            try:
                engine.dispose()
            except Exception as exc:
                LOGGER.warning("Failed disposing PGVector engine cleanly: %s", redact_api_key(str(exc), self._api_key))


def _build_postgres_checkpointer(conn_url: str) -> tuple[BaseCheckpointSaver, Any]:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=normalize_psycopg_url(conn_url, sqlalchemy_driver=False),
        min_size=1,
        max_size=6,
        kwargs={"autocommit": True, "prepare_threshold": 0},
        open=True,
    )
    try:
        saver = PostgresSaver(pool)
        saver.setup()
    except Exception:
        pool.close()
        raise
    return saver, pool


def build_hus_runtime(
    *,
    data: HUSRAGData | None = None,
    chat_model: Any = _UNSET,
    structured_model: Any = _UNSET,
    checkpointer: BaseCheckpointSaver | None = None,
    vector_store: Any = _UNSET,
    settings: Any = None,
    asset_root: Path | None = None,
) -> HUSRAGRuntime:
    """Construct a HUSRAGRuntime with explicit test overrides or environment-driven Postgres/Gemini."""
    resolved_settings = settings or get_settings()
    if data is None:
        root = os.environ.get("HUS_RAG_ROOT")
        data = HUSRAGData.load_current(Path(root)) if root else HUSRAGData.load_current()

    api_keys = configured_api_keys(resolved_settings)
    if chat_model is _UNSET:
        try:
            resolved_chat = build_chat_model(resolved_settings, temperature=0.3)
            resolved_structured = (
                build_chat_model(resolved_settings, temperature=0.0)
                if structured_model is _UNSET
                else structured_model
            )
        except LLMUnavailableError:
            resolved_chat = None
            resolved_structured = None
    else:
        resolved_chat = chat_model
        resolved_structured = chat_model if structured_model is _UNSET else structured_model

    pool = None
    degraded_checkpointer = False
    if checkpointer is not None:
        resolved_cp = checkpointer
    elif getattr(resolved_settings, "storage_backend", "json") == "postgres":
        try:
            conn_url = resolve_hus_postgres_url(resolved_settings)
            resolved_cp, pool = _build_postgres_checkpointer(conn_url)
        except Exception as exc:
            LOGGER.warning(
                "PostgresSaver unavailable (%s); falling back to uncached MemorySaver",
                redact_api_key(str(exc), api_keys),
            )
            resolved_cp = MemorySaver()
            degraded_checkpointer = True
    else:
        resolved_cp = MemorySaver()

    if vector_store is not _UNSET:
        resolved_vs = vector_store
    elif getattr(resolved_settings, "storage_backend", "json") == "postgres" and api_keys:
        try:
            conn_url = resolve_hus_postgres_url(resolved_settings)
            embeddings = build_embeddings(resolved_settings)
            resolved_vs = build_pgvector_store(
                conn_url,
                embeddings,
                collection_name=resolved_settings.hus_pgvector_collection,
                embedding_length=resolved_settings.hus_embedding_dimensions,
            )
        except Exception as exc:
            LOGGER.warning(
                "PGVector store unavailable (%s); continuing with BM25 leg",
                redact_api_key(str(exc), api_keys),
            )
            resolved_vs = None
    else:
        resolved_vs = None

    return HUSRAGRuntime(
        data,
        chat_model=resolved_chat,
        structured_model=resolved_structured,
        checkpointer=resolved_cp,
        vector_store=resolved_vs,
        pool=pool,
        asset_root=asset_root,
        api_key_for_redaction=api_keys,
        degraded_checkpointer=degraded_checkpointer,
    )


def get_hus_runtime() -> HUSRAGRuntime:
    """Return the runtime, loading it on demand and retrying a failed load after RETRY_SECONDS."""
    global _CACHED_RUNTIME, _FAILURE, _LOADED_RELEASE
    if _CACHED_RUNTIME is not None:
        return _CACHED_RUNTIME
    failure = _FAILURE
    if failure is not None and _clock() < failure[1]:
        raise HUSRuntimeUnavailable(failure[0])
    # After a failure, do not queue threads behind the request that is already retrying.
    if not _RUNTIME_LOCK.acquire(blocking=failure is None):
        raise HUSRuntimeUnavailable(failure[0])
    try:
        if _CACHED_RUNTIME is not None:
            return _CACHED_RUNTIME
        if _FAILURE is not None and _clock() < _FAILURE[1]:
            raise HUSRuntimeUnavailable(_FAILURE[0])
        try:
            runtime = build_hus_runtime()
        except Exception as exc:
            _FAILURE = (type(exc).__name__, _clock() + RETRY_SECONDS)
            LOGGER.warning(
                "HUS runtime load failed (%s): %s",
                type(exc).__name__,
                redact_api_key(str(exc), configured_api_keys(get_settings())),
            )
            raise HUSRuntimeUnavailable(type(exc).__name__) from exc
        _FAILURE = None
        _LOADED_RELEASE = runtime.data.release_identity.get("release_id")
        if not runtime._degraded_checkpointer:
            _CACHED_RUNTIME = runtime
        return runtime
    finally:
        _RUNTIME_LOCK.release()


def runtime_status() -> tuple[bool | None, str | None]:
    """(True, release_id) if loaded, (False, error type) if failed, (None, None) if never tried."""
    if _FAILURE is not None:
        return False, _FAILURE[0]
    if _LOADED_RELEASE is not _UNSET:
        return True, _LOADED_RELEASE
    return None, None


def startup_hus_runtime() -> None:
    """Eagerly ensure PostgresSaver tables exist without blocking server boot on corpus I/O."""
    settings = get_settings()
    if settings.storage_backend != "postgres":
        return
    try:
        conn_url = resolve_hus_postgres_url(settings)
        _, pool = _build_postgres_checkpointer(conn_url)
        pool.close()
    except Exception as exc:
        LOGGER.warning(
            "Deferred HUS checkpointer startup warning: %s",
            redact_api_key(str(exc), configured_api_keys(settings)),
        )


def shutdown_hus_runtime() -> None:
    """Close any open PostgresSaver pool/PGVector engine and clear cached runtime."""
    global _CACHED_RUNTIME, _FAILURE, _LOADED_RELEASE
    with _RUNTIME_LOCK:
        runtime = _CACHED_RUNTIME
        _CACHED_RUNTIME = None
        _FAILURE = None
        _LOADED_RELEASE = _UNSET
    if runtime is not None:
        runtime.close()
