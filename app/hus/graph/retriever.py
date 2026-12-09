"""LangChain BaseRetriever adapters for Vietnamese BM25, PGVector cosine, and Hybrid RRF."""

from __future__ import annotations

import logging
from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import BaseModel, ConfigDict, Field

from app.hus.graph.vector_store import chunk_to_document
from app.hus.rag_loader import HUSRAGData, RAGChunk
from app.hus.retrieval import HUSRAGRetriever
from app.hus.text_utils import extract_course_codes
from app.schemas.hus import HUSMajor

LOGGER = logging.getLogger(__name__)
RRF_K = 60
F1_VECTOR_WEIGHT = 1.8
LEG_CANDIDATE_K = 15


class HUSRetrievalScope(BaseModel):
    """Explicit retrieval scope enforced before scoring on every leg."""

    model_config = ConfigDict(extra="forbid")
    dataset: Literal["f1", "f3"]
    major: HUSMajor
    version: str | None = None
    course_code: str | None = None
    field: str | None = None
    program_variant: str | None = None
    allow_generated: bool = False
    top_k: int = Field(default=5, ge=1, le=20)


def _allowed_chunks(data: HUSRAGData, scope: HUSRetrievalScope, query: str) -> dict[str, RAGChunk]:
    if scope.dataset == "f3" and not scope.allow_generated:
        return {}
    candidates = data.chunks(
        scope.dataset,
        major=scope.major,
        version=scope.version,
        course_code=scope.course_code,
        field=scope.field,
        program_variant=scope.program_variant,
        allow_generated=scope.allow_generated,
    )
    codes = extract_course_codes(query)
    if codes:
        candidates = tuple(c for c in candidates if c.metadata.get("course_code") in codes)
    return {c.chunk_id: c for c in candidates}


class HUSBM25Retriever(BaseRetriever):
    """Accent-insensitive Vietnamese BM25 LangChain retriever over HUSRAGData."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    data: HUSRAGData
    scope: HUSRetrievalScope
    leg_k: int = LEG_CANDIDATE_K

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        if self.scope.dataset == "f3" and not self.scope.allow_generated:
            return []
        hits = HUSRAGRetriever(self.data).search(
            query,
            dataset=self.scope.dataset,
            major=self.scope.major,
            version=self.scope.version,
            course_code=self.scope.course_code,
            field=self.scope.field,
            program_variant=self.scope.program_variant,
            top_k=min(max(self.leg_k, self.scope.top_k), 50),
            allow_generated=self.scope.allow_generated,
        )
        docs: list[Document] = []
        for hit in hits:
            doc = chunk_to_document(hit.chunk)
            doc.metadata["score"] = round(float(hit.score), 6)
            doc.metadata["matched_terms"] = list(hit.matched_terms)
            docs.append(doc)
        return docs


class HUSPGVectorRetriever(BaseRetriever):
    """Cosine PGVector LangChain retriever with strict scope pre-filtering & canonical re-resolution."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    data: HUSRAGData
    scope: HUSRetrievalScope
    vector_store: Any
    leg_k: int = LEG_CANDIDATE_K

    def _build_filter(self) -> dict[str, Any]:
        flt: dict[str, Any] = {
            "dataset": self.scope.dataset,
            "major": self.scope.major,
            "release_sha256": self.data.release_identity["release_sha256"],
            "allow_generated": self.scope.dataset == "f3",
        }
        if self.scope.version:
            flt["version"] = self.scope.version
        if self.scope.course_code:
            flt["course_code"] = self.scope.course_code.strip().upper()
        if self.scope.field:
            flt["field"] = self.scope.field
        if self.scope.program_variant:
            flt["program_variant"] = self.scope.program_variant
        return flt

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        allowed = _allowed_chunks(self.data, self.scope, query)
        if not allowed or not query.strip() or self.vector_store is None:
            return []
        raw = self.vector_store.similarity_search_with_relevance_scores(
            query, k=max(self.leg_k, self.scope.top_k), filter=self._build_filter()
        )
        seen: set[str] = set()
        docs: list[Document] = []
        for doc, score in raw:
            cid = doc.metadata.get("chunk_id")
            if not isinstance(cid, str) or cid not in allowed or cid in seen:
                continue
            seen.add(cid)
            canonical = chunk_to_document(allowed[cid])
            canonical.metadata["score"] = round(float(score), 6)
            canonical.metadata["matched_terms"] = []
            docs.append(canonical)
        return docs


class HUSHybridRetriever(BaseRetriever):
    """Reciprocal Rank Fusion (k=60) combining Vietnamese BM25 + PGVector cosine search."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    data: HUSRAGData
    scope: HUSRetrievalScope
    vector_store: Any = None
    bm25_weight: float = 1.0
    vector_weight: float | None = None

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        if (self.scope.dataset == "f3" and not self.scope.allow_generated) or not query.strip():
            return []
        bm25_docs = HUSBM25Retriever(data=self.data, scope=self.scope).invoke(query)
        vec_docs: list[Document] = []
        if self.vector_store is not None:
            try:
                vec_docs = HUSPGVectorRetriever(
                    data=self.data, scope=self.scope, vector_store=self.vector_store
                ).invoke(query)
            except Exception as exc:
                LOGGER.warning("PGVector cosine retrieval failed; degrading to BM25: %s", exc)

        if not vec_docs:
            return bm25_docs[: self.scope.top_k]

        vec_weight = (
            self.vector_weight
            if self.vector_weight is not None
            else (F1_VECTOR_WEIGHT if self.scope.dataset == "f1" else 1.0)
        )
        by_id: dict[str, Document] = {}
        scores: dict[str, float] = {}
        terms: dict[str, list[str]] = {}
        for rank, doc in enumerate(bm25_docs, 1):
            cid = doc.metadata["chunk_id"]
            by_id.setdefault(cid, doc)
            scores[cid] = scores.get(cid, 0.0) + self.bm25_weight / (RRF_K + rank)
            terms[cid] = list(doc.metadata.get("matched_terms") or [])
        for rank, doc in enumerate(vec_docs, 1):
            cid = doc.metadata["chunk_id"]
            by_id.setdefault(cid, doc)
            scores[cid] = scores.get(cid, 0.0) + vec_weight / (RRF_K + rank)
            terms.setdefault(cid, [])

        ranked_ids = sorted(scores, key=lambda cid: (-scores[cid], cid))[: self.scope.top_k]
        fused: list[Document] = []
        for cid in ranked_ids:
            doc = Document(
                page_content=by_id[cid].page_content,
                metadata={
                    **by_id[cid].metadata,
                    "score": round(scores[cid], 6),
                    "matched_terms": terms[cid],
                },
            )
            fused.append(doc)
        return fused
