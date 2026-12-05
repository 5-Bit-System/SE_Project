"""Unit tests for pgvector 1024d store helpers and idempotent release sync."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.documents import Document

from app.hus.graph.vector_store import (
    EMBEDDING_DIMENSIONS,
    chunk_to_document,
    normalize_psycopg_url,
    sync_release_to_pgvector,
)
from app.hus.rag_loader import HUSRAGData, RAGChunk


class _FakeEmbeddings:
    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[0.01] * self.dim for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.01] * self.dim


class _FakeStore:
    def __init__(self, embeddings: _FakeEmbeddings):
        self.embeddings = embeddings
        self.docs: dict[str, Document] = {}
        self.deleted_filters: list[dict[str, Any]] = []

    def existing_release_counts(self) -> dict[tuple[str, str, int], int]:
        counts: dict[tuple[str, str, int], int] = {}
        for d in self.docs.values():
            key = (
                str(d.metadata.get("release_sha256", "")),
                str(d.metadata.get("embedding_model", "")),
                int(d.metadata.get("embedding_dimensions", 0)),
            )
            counts[key] = counts.get(key, 0) + 1
        return counts

    def existing_release_markers(self) -> set[tuple[str, str, int]]:
        return set(self.existing_release_counts())

    def delete_non_matching_release(self, release_sha256: str) -> int:
        stale = [k for k, d in self.docs.items() if d.metadata.get("release_sha256") != release_sha256]
        for k in stale:
            del self.docs[k]
        self.deleted_filters.append({"stale_not": release_sha256, "removed": len(stale)})
        return len(stale)

    def add_documents(self, documents: list[Document], *, ids: list[str] | None = None) -> list[str]:
        vectors = self.embeddings.embed_documents([d.page_content for d in documents])
        for v in vectors:
            if len(v) != EMBEDDING_DIMENSIONS:
                raise ValueError(f"Expected {EMBEDDING_DIMENSIONS}d vector, got {len(v)}")
        assigned = ids or [d.metadata["chunk_id"] for d in documents]
        for doc_id, doc in zip(assigned, documents, strict=True):
            self.docs[doc_id] = doc
        return assigned


def test_normalize_psycopg_url():
    src = "postgresql+psycopg2://ai07:secret@127.0.0.1:5433/ai07?sslmode=disable"
    assert normalize_psycopg_url(src, sqlalchemy_driver=True) == (
        "postgresql+psycopg://ai07:secret@127.0.0.1:5433/ai07?sslmode=disable"
    )
    assert normalize_psycopg_url(src, sqlalchemy_driver=False) == (
        "postgresql://ai07:secret@127.0.0.1:5433/ai07?sslmode=disable"
    )


def test_chunk_to_document_metadata_and_allow_generated():
    chunk = RAGChunk(
        dataset="f3",
        chunk_id="f3:test:1",
        text="Nội dung học máy",
        major="computer_science",
        version="QD3568-2023",
        metadata={
            "field": "content",
            "course_code": "MAT3533",
            "program_variant": "standard",
            "review_status": "needs_review",
            "content_origin": "generated",
            "release_id": "rel-1",
            "release_sha256": "a" * 64,
        },
        package_path="f3_chunks.jsonl",
        package_sha256="b" * 64,
    )
    doc = chunk_to_document(chunk)
    assert doc.page_content == "Nội dung học máy"
    assert doc.metadata["chunk_id"] == "f3:test:1"
    assert doc.metadata["dataset"] == "f3"
    assert doc.metadata["allow_generated"] is True
    assert doc.metadata["course_code"] == "MAT3533"


def test_pgvector_filters_by_active_release_and_enforces_1024d():
    data = HUSRAGData.load_current()
    bad_store = _FakeStore(_FakeEmbeddings(dim=768))
    with pytest.raises(ValueError, match="1024"):
        sync_release_to_pgvector(data, bad_store, embedding_model="models/gemini-embedding-001", batch_size=32)

    good_emb = _FakeEmbeddings(dim=1024)
    store = _FakeStore(good_emb)
    store.docs["stale:chunk"] = Document(
        page_content="old",
        metadata={"chunk_id": "stale:chunk", "release_sha256": "0" * 64},
    )
    res1 = sync_release_to_pgvector(data, store, embedding_model="models/gemini-embedding-001", batch_size=64)
    assert res1["skipped"] is False
    assert res1["indexed"] > 0
    assert res1["purged_stale"] == 1
    assert "stale:chunk" not in store.docs
    assert all(d.metadata["dataset"] in {"f1", "f3"} for d in store.docs.values())

    calls_after_first = good_emb.calls
    res2 = sync_release_to_pgvector(data, store, embedding_model="models/gemini-embedding-001", batch_size=64)
    assert res2["skipped"] is True
    assert good_emb.calls == calls_after_first


def test_sync_release_preserves_stale_on_batch_failure_and_recovers_partial_index():
    data = HUSRAGData.load_current()

    class _FailOnSecondBatchStore(_FakeStore):
        def __init__(self, embeddings: _FakeEmbeddings):
            super().__init__(embeddings)
            self.batches = 0
            self.fail_on_batch = 2

        def add_documents(self, documents: list[Document], *, ids: list[str] | None = None) -> list[str]:
            self.batches += 1
            if self.batches == self.fail_on_batch:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return super().add_documents(documents, ids=ids)

    store = _FailOnSecondBatchStore(_FakeEmbeddings(dim=1024))
    store.docs["stale:chunk"] = Document(
        page_content="old",
        metadata={"chunk_id": "stale:chunk", "release_sha256": "0" * 64},
    )
    with pytest.raises(RuntimeError, match="429"):
        sync_release_to_pgvector(data, store, embedding_model="models/gemini-embedding-001", batch_size=16)

    # Stale release must NOT be purged before all new batches succeed
    assert "stale:chunk" in store.docs
    assert len(store.docs) > 1  # batch 1 committed

    # Retry without force=True must NOT skip on partial batch-1 state, and must purge stale after full success
    store.fail_on_batch = -1
    res = sync_release_to_pgvector(data, store, embedding_model="models/gemini-embedding-001", batch_size=64)
    assert res["skipped"] is False
    assert res["purged_stale"] == 1
    assert "stale:chunk" not in store.docs
