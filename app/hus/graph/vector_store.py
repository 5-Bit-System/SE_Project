"""PGVector (1024d cosine) store setup and idempotent HUS release indexing."""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable
from typing import Any

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_postgres import PGVector
from langchain_postgres.vectorstores import DistanceStrategy
from sqlalchemy import text

from app.hus.graph.llm import EMBEDDING_DIMENSIONS
from app.hus.rag_loader import MAJOR_CODES, HUSRAGData, RAGChunk
from app.hus.retrieval import _body

LOGGER = logging.getLogger(__name__)
HNSW_INDEX_NAME = "ix_hus_pgvector_embedding_hnsw"
_RETRY_AFTER_RE = re.compile(r"retry\s+in\s+(\d+(?:\.\d+)?)s", re.IGNORECASE)


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).casefold()
    return "429" in msg or "resource_exhausted" in msg or "rate limit" in msg


def _retry_delay_seconds(exc: Exception, attempt: int, base_seconds: float) -> float:
    match = _RETRY_AFTER_RE.search(str(exc))
    if match:
        return min(90.0, max(1.0, float(match.group(1)) + 2.0))
    return min(90.0, base_seconds * (2**attempt))


def ensure_hnsw_cosine_index(
    store: Any,
    *,
    m: int = 16,
    ef_construction: int = 64,
) -> bool:
    """Idempotently create a pgvector HNSW cosine index on langchain_pg_embedding(embedding)."""
    if m < 2 or m > 100 or ef_construction < 4 or ef_construction > 1000:
        raise ValueError("Invalid HNSW index parameters")
    if not hasattr(store, "session_maker"):
        return False
    ddl = text(
        f"CREATE INDEX IF NOT EXISTS {HNSW_INDEX_NAME} "
        f"ON langchain_pg_embedding USING hnsw (embedding vector_cosine_ops) "
        f"WITH (m = {int(m)}, ef_construction = {int(ef_construction)})"
    )
    with store.session_maker() as session:
        session.execute(ddl)
        session.commit()
    return True


def normalize_psycopg_url(url: str, *, sqlalchemy_driver: bool = True) -> str:
    """Convert postgresql+psycopg2:// URLs to psycopg v3 format for LangGraph/PGVector."""
    clean = (url or "").strip()
    if not clean:
        raise ValueError("PostgreSQL database URL is empty")
    for prefix in ("postgresql+psycopg2://", "postgresql+psycopg://", "postgresql://", "postgres://"):
        if clean.startswith(prefix):
            rest = clean[len(prefix) :]
            return f"postgresql+psycopg://{rest}" if sqlalchemy_driver else f"postgresql://{rest}"
    raise ValueError("Database URL must use a PostgreSQL scheme")


def resolve_hus_postgres_url(settings: Any | None = None) -> str:
    """Resolve active HUS PostgreSQL URL (HUS_DATABASE_URL -> DATABASE_URL -> settings.database_url)."""
    for env_name in ("HUS_DATABASE_URL", "DATABASE_URL"):
        val = os.getenv(env_name, "").strip()
        if val:
            return val
    if settings is not None:
        val = getattr(settings, "database_url", "").strip()
        if val:
            return val
    raise ValueError("Neither HUS_DATABASE_URL nor DATABASE_URL is configured")


def chunk_to_document(
    chunk: RAGChunk,
    *,
    embedding_model: str | None = None,
    embedding_dimensions: int = EMBEDDING_DIMENSIONS,
) -> Document:
    """Convert a verified canonical HUS RAGChunk into a LangChain Document."""
    meta = chunk.metadata
    payload: dict[str, Any] = {
        "chunk_id": chunk.chunk_id,
        "dataset": chunk.dataset,
        "major": chunk.major,
        "version": chunk.version,
        "field": meta.get("field"),
        "course_code": meta.get("course_code"),
        "course_name": meta.get("course_name"),
        "title": meta.get("title"),
        "program_variant": meta.get("program_variant"),
        "allow_generated": chunk.dataset == "f3",
        "review_status": meta.get("review_status"),
        "content_origin": meta.get("content_origin"),
        "release_id": meta.get("release_id"),
        "release_sha256": meta.get("release_sha256"),
    }
    if embedding_model:
        payload["embedding_model"] = embedding_model
        payload["embedding_dimensions"] = embedding_dimensions
    return Document(page_content=_body(chunk), metadata=payload)


def build_pgvector_store(
    connection_url: str,
    embeddings: Embeddings,
    *,
    collection_name: str = "hus_rag_chunks_1024",
    embedding_length: int = EMBEDDING_DIMENSIONS,
) -> PGVector:
    """Instantiate a PGVector store locked to 1024d cosine similarity."""
    if embedding_length != EMBEDDING_DIMENSIONS:
        raise ValueError(f"PGVector embedding_length must be {EMBEDDING_DIMENSIONS}, got {embedding_length}")
    return PGVector(
        embeddings=embeddings,
        connection=normalize_psycopg_url(connection_url, sqlalchemy_driver=True),
        collection_name=collection_name,
        embedding_length=EMBEDDING_DIMENSIONS,
        distance_strategy=DistanceStrategy.COSINE,
        use_jsonb=True,
        create_extension=True,
    )


def _existing_marker_counts(store: Any) -> dict[tuple[str, str, int], int]:
    if hasattr(store, "existing_release_counts"):
        return dict(store.existing_release_counts())
    if not hasattr(store, "session_maker"):
        return {}
    sql = text(
        "SELECT e.cmetadata->>'release_sha256', e.cmetadata->>'embedding_model', "
        "COALESCE((e.cmetadata->>'embedding_dimensions')::int, 0), COUNT(*) "
        "FROM langchain_pg_embedding e "
        "JOIN langchain_pg_collection c ON c.uuid = e.collection_id "
        "WHERE c.name = :name "
        "GROUP BY 1, 2, 3"
    )
    with store.session_maker() as session:
        rows = session.execute(sql, {"name": store.collection_name}).all()
    return {(str(r[0] or ""), str(r[1] or ""), int(r[2] or 0)): int(r[3] or 0) for r in rows}


def _purge_stale_releases(store: Any, release_sha256: str, *, keep_ids: list[str] | None = None) -> int:
    if hasattr(store, "delete_non_matching_release"):
        return int(store.delete_non_matching_release(release_sha256))
    if not hasattr(store, "session_maker"):
        return 0
    if keep_ids:
        sql = text(
            "DELETE FROM langchain_pg_embedding e "
            "USING langchain_pg_collection c "
            "WHERE c.uuid = e.collection_id AND c.name = :name "
            "AND (COALESCE(e.cmetadata->>'release_sha256', '') <> :sha OR NOT (e.id = ANY(:keep_ids)))"
        )
        params: dict[str, Any] = {"name": store.collection_name, "sha": release_sha256, "keep_ids": keep_ids}
    else:
        sql = text(
            "DELETE FROM langchain_pg_embedding e "
            "USING langchain_pg_collection c "
            "WHERE c.uuid = e.collection_id AND c.name = :name "
            "AND COALESCE(e.cmetadata->>'release_sha256', '') <> :sha"
        )
        params = {"name": store.collection_name, "sha": release_sha256}
    with store.session_maker() as session:
        res = session.execute(sql, params)
        session.commit()
        return int(res.rowcount or 0)


def _canonical_f1_f3_chunks(data: HUSRAGData) -> list[RAGChunk]:
    """Collect all F1 and F3 chunks from the active release (F2 stays structured, never embedded)."""
    chunks: list[RAGChunk] = []
    seen: set[str] = set()
    for dataset in ("f1", "f3"):
        for major in sorted(MAJOR_CODES.values()):
            for chunk in data.chunks(dataset, major=major, allow_generated=(dataset == "f3")):
                if chunk.chunk_id not in seen:
                    seen.add(chunk.chunk_id)
                    chunks.append(chunk)
    return chunks


def sync_release_to_pgvector(
    data: HUSRAGData,
    store: Any,
    *,
    embedding_model: str,
    batch_size: int = 64,
    force: bool = False,
    max_retries: int = 4,
    retry_base_seconds: float = 10.0,
    max_items_per_minute: int = 0,
    hnsw_m: int = 16,
    hnsw_ef_construction: int = 64,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Idempotently sync canonical F1/F3 chunks to PGVector (1024d cosine + HNSW index)."""
    identity = data.release_identity
    release_sha = str(identity["release_sha256"])
    expected_marker = (release_sha, embedding_model, EMBEDDING_DIMENSIONS)

    window_start = time.monotonic()
    window_items = 0

    def _pace(count: int) -> None:
        nonlocal window_start, window_items
        if max_items_per_minute <= 0:
            return
        now = time.monotonic()
        if now - window_start >= 62.0:
            window_start = now
            window_items = 0
        if window_items > 0 and window_items + count > max_items_per_minute:
            wait_s = max(1.0, 62.0 - (now - window_start))
            LOGGER.info("Pacing pgvector embedding batch (%d items): sleeping %.1fs", count, wait_s)
            sleep_fn(wait_s)
            window_start = time.monotonic()
            window_items = 0

    def _run_with_backoff(fn: Callable[[], Any], *, count: int) -> Any:
        nonlocal window_start, window_items
        for attempt in range(max_retries + 1):
            _pace(count)
            try:
                res = fn()
                window_items += count
                return res
            except Exception as exc:
                if not _is_rate_limit_error(exc) or attempt >= max_retries:
                    raise
                delay = _retry_delay_seconds(exc, attempt, retry_base_seconds)
                LOGGER.warning("Embedding rate-limited (429); retrying %d/%d in %.1fs", attempt + 1, max_retries, delay)
                sleep_fn(delay)
                window_start = time.monotonic()
                window_items = 0

    embeddings = getattr(store, "embeddings", None)
    if embeddings is not None:
        probe = _run_with_backoff(lambda: embeddings.embed_query("dimension probe"), count=1)
        if len(probe) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"Expected {EMBEDDING_DIMENSIONS}d embeddings, got {len(probe)}d")

    chunks = _canonical_f1_f3_chunks(data)
    counts = _existing_marker_counts(store)
    if not force and counts == {expected_marker: len(chunks)}:
        hnsw_ready = ensure_hnsw_cosine_index(store, m=hnsw_m, ef_construction=hnsw_ef_construction)
        return {
            "skipped": True,
            "release_id": identity["release_id"],
            "release_sha256": release_sha,
            "indexed": 0,
            "purged_stale": 0,
            "hnsw_index": hnsw_ready,
        }

    docs = [
        chunk_to_document(c, embedding_model=embedding_model, embedding_dimensions=EMBEDDING_DIMENSIONS)
        for c in chunks
    ]
    collection_prefix = str(getattr(store, "collection_name", "") or "").strip()
    ids = [f"{collection_prefix}:{c.chunk_id}" if collection_prefix else c.chunk_id for c in chunks]
    for start in range(0, len(docs), batch_size):
        batch_docs = docs[start : start + batch_size]
        batch_ids = ids[start : start + batch_size]
        _run_with_backoff(
            lambda bd=batch_docs, bi=batch_ids: store.add_documents(bd, ids=bi),
            count=len(batch_docs),
        )
    purged = _purge_stale_releases(store, release_sha, keep_ids=ids)
    hnsw_ready = ensure_hnsw_cosine_index(store, m=hnsw_m, ef_construction=hnsw_ef_construction)

    LOGGER.info(
        "Synced %d HUS F1/F3 chunks to pgvector (release=%s, purged=%d, hnsw=%s)",
        len(docs),
        identity["release_id"],
        purged,
        hnsw_ready,
    )
    return {
        "skipped": False,
        "release_id": identity["release_id"],
        "release_sha256": release_sha,
        "indexed": len(docs),
        "purged_stale": purged,
        "hnsw_index": hnsw_ready,
    }
