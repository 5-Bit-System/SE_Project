"""Unit tests for LangChain BaseRetriever BM25, PGVector cosine, and Hybrid RRF."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.documents import Document

from app.hus.graph.retriever import (
    HUSBM25Retriever,
    HUSHybridRetriever,
    HUSPGVectorRetriever,
    HUSRetrievalScope,
)
from app.hus.rag_loader import HUSRAGData


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


class _FakePGVector:
    def __init__(self, results: list[tuple[Document, float]] | Exception):
        self._results = results
        self.seen_filters: list[dict[str, Any]] = []

    def similarity_search_with_relevance_scores(
        self, query: str, k: int = 15, filter: dict[str, Any] | None = None
    ) -> list[tuple[Document, float]]:
        self.seen_filters.append(filter or {})
        if isinstance(self._results, Exception):
            raise self._results
        return self._results[:k]


def test_bm25_and_hybrid_return_langchain_documents(rag_data: HUSRAGData):
    scope = HUSRetrievalScope(dataset="f1", major="data_science", top_k=5)
    bm25 = HUSBM25Retriever(data=rag_data, scope=scope)
    docs = bm25.invoke("Giới thiệu ngành Khoa học dữ liệu")
    assert len(docs) >= 1
    assert isinstance(docs[0], Document)
    assert docs[0].metadata["dataset"] == "f1"
    assert docs[0].metadata["major"] == "data_science"
    assert docs[0].metadata["chunk_id"]


def test_f3_opt_in_strictly_blocks_retrieval(rag_data: HUSRAGData):
    f3_chunk = rag_data.chunks("f3", major="computer_science", course_code="MAT3533", allow_generated=True)[0]
    fake_store = _FakePGVector(
        [(Document(page_content="leaked", metadata={"chunk_id": f3_chunk.chunk_id, "release_sha256": rag_data.release_identity["release_sha256"]}), 0.99)]
    )
    scope = HUSRetrievalScope(
        dataset="f3", major="computer_science", course_code="MAT3533", allow_generated=False, top_k=5
    )
    retriever = HUSHybridRetriever(data=rag_data, scope=scope, vector_store=fake_store)
    assert retriever.invoke("Nội dung MAT3533") == []
    assert fake_store.seen_filters == []


def test_hybrid_rrf_fusion_and_stale_chunk_rejection(rag_data: HUSRAGData):
    f1_chunks = rag_data.chunks("f1", major="data_science")
    assert len(f1_chunks) >= 2
    target = f1_chunks[-1]
    sha = rag_data.release_identity["release_sha256"]
    fake_store = _FakePGVector(
        [
            (Document(page_content="stale", metadata={"chunk_id": "stale:nonexistent", "release_sha256": "0" * 64}), 0.99),
            (Document(page_content="ok", metadata={"chunk_id": target.chunk_id, "release_sha256": sha}), 0.95),
        ]
    )
    scope = HUSRetrievalScope(dataset="f1", major="data_science", top_k=5)
    vec_ret = HUSPGVectorRetriever(data=rag_data, scope=scope, vector_store=fake_store)
    vec_docs = vec_ret.invoke("Khoa học dữ liệu")
    assert [d.metadata["chunk_id"] for d in vec_docs] == [target.chunk_id]
    assert fake_store.seen_filters[0]["release_sha256"] == sha

    hybrid = HUSHybridRetriever(data=rag_data, scope=scope, vector_store=fake_store)
    fused = hybrid.invoke("Giới thiệu ngành Khoa học dữ liệu")
    assert len(fused) >= 1
    assert any(d.metadata["chunk_id"] == target.chunk_id for d in fused)
    assert all(d.metadata["chunk_id"] != "stale:nonexistent" for d in fused)


def test_hybrid_degrades_gracefully_when_vector_store_fails(rag_data: HUSRAGData):
    failing = _FakePGVector(RuntimeError("pgvector connection refused"))
    scope = HUSRetrievalScope(dataset="f1", major="data_science", top_k=5)
    hybrid = HUSHybridRetriever(data=rag_data, scope=scope, vector_store=failing)
    docs = hybrid.invoke("Giới thiệu ngành Khoa học dữ liệu")
    assert len(docs) >= 1


def test_hybrid_rrf_prioritizes_semantic_leg_for_f1_over_bm25_only(rag_data: HUSRAGData):
    f1_chunks = rag_data.chunks("f1", major="computer_science")
    bm25_only_query = "Giới thiệu ngành Khoa học máy tính"
    scope = HUSRetrievalScope(dataset="f1", major="computer_science", top_k=5)
    bm25_docs = HUSBM25Retriever(data=rag_data, scope=scope).invoke(bm25_only_query)
    bm25_ids = {d.metadata["chunk_id"] for d in bm25_docs}
    semantic_target = next((c for c in f1_chunks if c.chunk_id not in bm25_ids), f1_chunks[-1])
    sha = rag_data.release_identity["release_sha256"]
    fake_store = _FakePGVector(
        [(Document(page_content="sem", metadata={"chunk_id": semantic_target.chunk_id, "release_sha256": sha}), 0.96)]
    )

    fused = HUSHybridRetriever(data=rag_data, scope=scope, vector_store=fake_store).invoke(bm25_only_query)
    assert fused[0].metadata["chunk_id"] == semantic_target.chunk_id

    balanced = HUSHybridRetriever(
        data=rag_data, scope=scope, vector_store=fake_store, vector_weight=1.0
    ).invoke(bm25_only_query)
    assert balanced[0].metadata["chunk_id"] in {bm25_docs[0].metadata["chunk_id"], semantic_target.chunk_id}
    assert fused[0].metadata["score"] > balanced[0].metadata["score"]
