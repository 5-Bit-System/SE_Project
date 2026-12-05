"""Cached LangGraph HUS RAG runtime (canonical data, PGVector 1024d, PostgresSaver/MemorySaver)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from app.config import get_settings
from app.hus.citations import CitationResolver
from app.hus.graph.llm import LLMUnavailableError, build_chat_model, build_embeddings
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
    retrieve_hybrid_bundle,
)
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSChatMessage, HUSChatReply, HUSQuestion, HUSRetrievalBundle

LOGGER = logging.getLogger(__name__)
_UNSET: Any = object()


class HUSRAGRuntime:
    """Single runtime entry point holding canonical release, vector store, checkpointer, and graph."""

    def __init__(
        self,
        data: HUSRAGData,
        *,
        chat_model: Any,
        checkpointer: BaseCheckpointSaver,
        vector_store: Any = None,
        pool: Any = None,
        asset_root: Path | None = None,
        api_key_for_redaction: str = "",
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
        self._graph = (
            build_hus_rag_graph(
                HUSGraphNodes(
                    data,
                    self.citation_resolver,
                    chat_model=chat_model,
                    vector_store=vector_store,
                    api_key_for_redaction=api_key_for_redaction,
                ),
                checkpointer=checkpointer,
            )
            if chat_model is not None
            else build_hus_rag_graph(
                HUSGraphNodes(
                    data,
                    self.citation_resolver,
                    chat_model=None,
                    vector_store=vector_store,
                    api_key_for_redaction=api_key_for_redaction,
                ),
                checkpointer=checkpointer,
            )
        )

    def chat(self, request: HUSQuestion, *, account_id: str) -> HUSChatReply:
        if self.chat_model is None:
            raise LLMUnavailableError("Trợ lý AI HUS chưa được cấu hình khóa API.")
        return invoke_chat(
            self._graph,
            request,
            account_id=account_id,
            release_identity=self.data.release_identity,
        )

    def get_history(self, account_id: str, *, major: str) -> list[HUSChatMessage]:
        return get_thread_history(self._graph, account_id=account_id, major=major)

    def clear_history(self, account_id: str, *, major: str | None = None) -> None:
        clear_thread_history(self.checkpointer, account_id=account_id, major=major)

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
                LOGGER.warning("Failed closing PostgresSaver pool cleanly: %s", exc)
            self._pool = None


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
    saver = PostgresSaver(pool)
    saver.setup()
    return saver, pool


def build_hus_runtime(
    *,
    data: HUSRAGData | None = None,
    chat_model: Any = _UNSET,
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

    api_key = getattr(resolved_settings, "gemini_api_key", "").strip()
    if chat_model is _UNSET:
        try:
            resolved_chat = build_chat_model(resolved_settings)
        except LLMUnavailableError:
            resolved_chat = None
    else:
        resolved_chat = chat_model

    pool = None
    if checkpointer is not None:
        resolved_cp = checkpointer
    elif getattr(resolved_settings, "storage_backend", "json") == "postgres":
        try:
            conn_url = resolve_hus_postgres_url(resolved_settings)
            resolved_cp, pool = _build_postgres_checkpointer(conn_url)
        except Exception as exc:
            LOGGER.warning("PostgresSaver unavailable (%s); falling back to MemorySaver", exc)
            resolved_cp = MemorySaver()
    else:
        resolved_cp = MemorySaver()

    if vector_store is not _UNSET:
        resolved_vs = vector_store
    elif getattr(resolved_settings, "storage_backend", "json") == "postgres" and api_key:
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
            LOGGER.warning("PGVector store unavailable (%s); continuing with BM25 leg", exc)
            resolved_vs = None
    else:
        resolved_vs = None

    return HUSRAGRuntime(
        data,
        chat_model=resolved_chat,
        checkpointer=resolved_cp,
        vector_store=resolved_vs,
        pool=pool,
        asset_root=asset_root,
        api_key_for_redaction=api_key,
    )


@lru_cache(maxsize=1)
def get_hus_runtime() -> HUSRAGRuntime:
    return build_hus_runtime()


def startup_hus_runtime() -> None:
    """Eagerly initialize PostgresSaver tables when running on PostgreSQL backend."""
    if get_settings().storage_backend == "postgres":
        try:
            get_hus_runtime()
        except Exception as exc:
            LOGGER.warning("Deferred HUS runtime startup warning: %s", exc)


def shutdown_hus_runtime() -> None:
    """Close any open PostgresSaver pool and clear cached runtime."""
    if get_hus_runtime.cache_info().currsize > 0:
        try:
            get_hus_runtime().close()
        finally:
            get_hus_runtime.cache_clear()
