"""PostgreSQL integration tests for PGVector 1024d cosine search and LangGraph PostgresSaver."""

from __future__ import annotations

import hashlib
import os
import uuid

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.retriever import HUSHybridRetriever, HUSRetrievalScope
from app.hus.graph.vector_store import (
    EMBEDDING_DIMENSIONS,
    build_pgvector_store,
    normalize_psycopg_url,
    sync_release_to_pgvector,
)
from app.hus.graph.workflow import (
    build_hus_rag_graph,
    clear_thread_history,
    get_thread_history,
    invoke_chat,
    list_thread_history,
)
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import FakeHUSChatModel

pytestmark = pytest.mark.hus_postgres


class _Deterministic1024Embeddings(Embeddings):
    """Hash-based deterministic 1024d unit-norm embeddings for offline PostgreSQL pgvector CI."""

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * EMBEDDING_DIMENSIONS
        for token in text.casefold().split():
            h = int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest(), "big")
            vec[h % EMBEDDING_DIMENSIONS] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def _hus_db_url() -> str:
    url = os.getenv("HUS_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("HUS_TEST_DATABASE_URL not configured")
    return url


def test_pgvector_1024d_cosine_search_and_hybrid_rrf():
    conn_url = _hus_db_url()
    data = HUSRAGData.load_current()
    collection = f"hus_test_1024_{uuid.uuid4().hex[:8]}"
    store = build_pgvector_store(
        conn_url,
        _Deterministic1024Embeddings(),
        collection_name=collection,
        embedding_length=1024,
    )
    try:
        # Insert a stale-release vector first; sync_release_to_pgvector must purge it after full indexing
        store.add_documents(
            [Document(page_content="stale old release", metadata={"chunk_id": "stale:1", "release_sha256": "0" * 64})],
            ids=["stale:1"],
        )
        res1 = sync_release_to_pgvector(data, store, embedding_model="test-1024", batch_size=128)
        assert res1["skipped"] is False
        assert res1["indexed"] > 0
        assert res1["purged_stale"] == 1

        # Second call with identical release/model/dim/count must be an idempotent skip
        res2 = sync_release_to_pgvector(data, store, embedding_model="test-1024", batch_size=128)
        assert res2["skipped"] is True

        scope = HUSRetrievalScope(dataset="f1", major="data_science", top_k=5)
        hybrid = HUSHybridRetriever(data=data, scope=scope, vector_store=store)
        hits = hybrid.invoke("Giới thiệu ngành Khoa học dữ liệu")
        assert len(hits) >= 1
        assert all(d.metadata["major"] == "data_science" for d in hits)
        assert all(d.metadata["release_sha256"] == data.release_identity["release_sha256"] for d in hits)
    finally:
        store.delete_collection()


def test_postgres_saver_persists_isolates_and_deletes_threads():
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    conn_url = _hus_db_url()
    data = HUSRAGData.load_current()
    resolver = CitationResolver(data)
    acc_a = f"pg-user-a-{uuid.uuid4().hex[:8]}"
    acc_b = f"pg-user-b-{uuid.uuid4().hex[:8]}"
    conversation_id = uuid.uuid4()

    with ConnectionPool(
        conninfo=normalize_psycopg_url(conn_url, sqlalchemy_driver=False),
        min_size=1,
        max_size=4,
        kwargs={"autocommit": True, "prepare_threshold": 0},
    ) as pool:
        saver = PostgresSaver(pool)
        saver.setup()
        try:
            g1 = build_hus_rag_graph(HUSGraphNodes(data, resolver, chat_model=FakeHUSChatModel()), checkpointer=saver)
            invoke_chat(
                g1,
                HUSQuestion(question="MAT3507 có bao nhiêu tín chỉ?", major="computer_science", version="QD3568-2023"),
                account_id=acc_a,
                release_identity=data.release_identity,
            )

            # Fresh graph instance against the same PostgresSaver must read persisted thread
            g2 = build_hus_rag_graph(HUSGraphNodes(data, resolver, chat_model=FakeHUSChatModel()), checkpointer=saver)
            hist_a = get_thread_history(g2, account_id=acc_a, major="computer_science")
            assert len(hist_a) == 2
            assert hist_a[0].role == "user" and "MAT3507" in hist_a[0].reply
            assert hist_a[1].role == "assistant" and hist_a[1].citations

            # Turn 2 F1 overview on same thread must NOT inherit MAT3507 from Turn 1 (Review Focus #1)
            turn2 = invoke_chat(
                g2,
                HUSQuestion(
                    question="Giới thiệu ngành Khoa học máy tính và thông tin",
                    major="computer_science",
                    version="QD3568-2023",
                ),
                account_id=acc_a,
                release_identity=data.release_identity,
            )
            assert turn2.hus_answer is not None
            assert turn2.hus_answer.dataset == "f1"
            assert "course_code" not in turn2.hus_answer.facts
            assert len(get_thread_history(g2, account_id=acc_a, major="computer_science")) == 4

            followup = HUSQuestion(
                question="môn tiên quyết là gì", major="computer_science", version="QD3568-2023",
            )
            persisted = invoke_chat(g2, followup, account_id=acc_a).hus_answer
            assert persisted and persisted.facts["course_code"] == "MAT3507"

            # Strict cross-account and cross-major isolation
            assert get_thread_history(g2, account_id=acc_b, major="computer_science") == []
            assert get_thread_history(g2, account_id=acc_a, major="data_science") == []

            invoke_chat(
                g1,
                HUSQuestion(question="Xin chào", major="computer_science"),
                account_id=acc_a,
                conversation_id=conversation_id,
            )
            sessions = list_thread_history(g2, saver, account_id=acc_a, major="computer_science")
            assert [session.id for session in sessions] == [conversation_id, None]
            assert sessions[0].title == "Xin chào"
            assert not list_thread_history(g2, saver, account_id=acc_b, major="computer_science")
            clear_thread_history(saver, account_id=acc_a, major="computer_science")
            assert get_thread_history(g2, account_id=acc_a, major="computer_science") == []
            cleared = invoke_chat(g2, followup, account_id=acc_a).hus_answer
            assert cleared and cleared.status == "needs_clarification" and not cleared.citations
            assert len(get_thread_history(
                g2, account_id=acc_a, major="computer_science", conversation_id=conversation_id
            )) == 2
        finally:
            clear_thread_history(saver, account_id=acc_a, major="computer_science", conversation_id=conversation_id)
            clear_thread_history(saver, account_id=acc_a, major=None)
            clear_thread_history(saver, account_id=acc_b, major=None)
