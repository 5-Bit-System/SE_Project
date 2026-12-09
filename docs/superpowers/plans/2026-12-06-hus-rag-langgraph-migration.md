# HUS RAG Full Migration to LangGraph & LangChain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the entire pure-Python HUS RAG runtime, routing, vector, LLM, and JSON history stack with a clean, dead-code-free LangGraph + LangChain Corrective RAG pipeline backed by Google AI Studio (chat + 1024d embeddings), `pgvector` (cosine + BM25 hybrid), and `PostgresSaver` with mandatory authentication — executed under **1 GitHub Issue** across **16 atomic, clean commits**.

**Architecture:** A single `langgraph.graph.StateGraph(HUSRAGState)` orchestrates `input_guard` → `llm_router` (`with_structured_output`) → deterministic `f2_lookup` OR hybrid `BM25 + PGVector(1024d cosine)` retrieval with a bounded 1-rewrite Corrective RAG loop (`grade_documents` → `rewrite_query` → `hybrid_retrieve`) → `generate_answer` (`ChatGoogleGenerativeAI` + `.with_fallbacks()`) → `finalize_citations` (`CitationResolver` PDF page + SHA-256). Authenticated `(account_id, major)` threads persist solely in `PostgresSaver` (`MemorySaver` in offline tests), while crawler and `prepare_hus_corpus` modules stay untouched.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, LangGraph, `langgraph-checkpoint-postgres`, `langchain-core`, `langchain-google-genai`, `langchain-postgres`, `psycopg[binary,pool]`, PostgreSQL `pgvector/pgvector:pg16-alpine`, Playwright, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-05-hus-rag-langgraph-design.md`

---

## Global Constraints

- **1 GitHub Issue, maximum clean atomic commits:** Create one GitHub Issue (`#<ISSUE>`) on a new feature branch (e.g. `feat/hus-rag-langgraph`) and tag every commit message with `(#<ISSUE>)`. Never squash; every commit must be self-contained and leave `ruff` clean on touched files.
- **Direct Google AI Studio only:** Use `langchain-google-genai` (`ChatGoogleGenerativeAI` + `GoogleGenerativeAIEmbeddings`) with `GEMINI_API_KEY`. Do **not** install `langchain-openai` or retain any OpenAI-compatible proxy branch in HUS RAG.
- **Vector dimensions & distance:** `1024` dimensions (`output_dimensionality=1024`), cosine distance (`DistanceStrategy.COSINE`), collection `hus_rag_chunks_1024`, hosted on `pgvector/pgvector:pg16-alpine` (binary-compatible with existing `postgres:16-alpine` volumes).
- **Mandatory authentication & security:** `/hus/chat`, `/hus/retrieve`, and `/hus/chat/history` require `require_account`. Mutating `/hus/` routes (`POST /hus/chat`, `DELETE /hus/chat/history`) enforce session cookie + `X-CSRF-Token` + `portal_boundary` Origin check. Delete `POST /hus/chat/history`, `#lookup-rewrite`, and `allow_llm_rewrite`.
- **Zero-LLM `/hus/retrieve`:** `POST /hus/retrieve` runs hybrid Cosine `pgvector` + Vietnamese BM25 + deterministic F2 lookup with **zero chat-LLM calls**.
- **Deterministic invariants:** F2 facts come strictly from `HUSRAGData` + `program_catalog.py`; F3 chunks are strictly blocked when `allow_generated_reference=False`; PDF/file citations must pass `HUSCitation.evidence_contract` (`/hus/sources/{sha256}?page=N#page=N`).
- **Keep corpus/crawler untouched:** Do not delete or break `tools/prepare_hus_corpus.py`, `app/hus/extractors/*`, `app/hus/corpus.py`, `crawler.py`, `pipeline.py`, `quality.py`, `review.py`, `data_release.py`, `release_validation.py`.
- **Mandatory All-Green CI:** All 5 GitHub Actions jobs (`offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`) must pass 100% before merge.

---

## Review Focus

1. **Stale ephemeral state bleed across `PostgresSaver` turns:** Turn 1 asks about `MAT3533`, Turn 2 asks a general F1 major overview (`"Giới thiệu ngành Khoa học dữ liệu"`) — Turn 2 must NOT inherit `course_code="MAT3533"`, `retrieved_docs`, or `structured_facts` from Turn 1. *(Pinned in Task 9.)*
2. **Unbounded Corrective RAG loop:** If `grade_documents_node` rejects documents repeatedly, the graph must stop after **at most 1 rewrite** (`rewrite_count == 1`, max 2 retrievals) and return `status="no_information"` with `diagnostic.code` in `{"retrieval_empty", "evidence_rejected"}`. *(Pinned in Task 9.)*
3. **LLM Router hallucinating F3 access or invalid course code:** Even if the LLM returns `route="f3"` when `allow_generated_reference=False`, or returns a non-existent `course_code="ZZZ9999"`, Python guardrails must override and return `permission_required` or `no_information` with zero F3 chunks leaked. *(Pinned in Task 9.)*
4. **Stale-release / non-1024d vectors in `pgvector`:** Chunks from an old `release_sha256` must never be returned after `CURRENT.json` updates, and mismatched embedding dimensions must raise a clear `ValueError`. *(Pinned in Task 6 & Task 7.)*
5. **Auth / CSRF / Origin enforcement on `/hus/chat` and `DELETE /hus/chat/history`:** Unauthenticated requests return `401`; cross-origin or missing-CSRF mutations return `403` without mutating checkpoint state. *(Pinned in Task 10 & Task 14.)*

---

## File Structure Map

- **Create (New Clean LangGraph Core):** `app/hus/text_utils.py`, `app/hus/f2_lookup.py`, `app/hus/graph/{__init__,state,schemas,llm,vector_store,retriever,nodes,workflow}.py`, `tools/index_hus_pgvector.py`, `tests/hus/{test_f2_lookup,test_rag_graph,test_pgvector_and_checkpointer}.py`.
- **Modify:** `requirements.txt`, `requirements-lock.txt`, `pyproject.toml`, `database/docker-compose.yml`, `docker-compose.yml`, `.github/workflows/checks.yml`, `app/config.py`, `app/schemas/hus.py`, `app/hus/{retrieval,course_aliases,program_catalog,router}.py`, `app/api/hus.py`, `app/services/hus_service.py`, `app/main.py`, `tools/inspect_hus_topk.py`, `app/static/{index.html,hus-lookup.js,hus-lookup.css}`, and retained HUS/integration/Playwright tests.
- **Delete (Zero Dead Code):** 16 legacy modules in `app/hus/`, 11 scripts + `tools/hus_encoder_benchmark/` + `requirements-rag.txt`, and 18 obsolete vector/rule tests in `tests/hus/`.

---

### Task 1: Issue & Branch Setup, `pgvector` Alpine Images, Dependencies & Config

**Files:**
- Modify: `requirements.txt`, `requirements-lock.txt`, `database/docker-compose.yml`, `docker-compose.yml`, `.github/workflows/checks.yml`, `app/config.py`
- Test: `tests/services/test_config.py` (or create `tests/hus/test_hus_config.py`)

**Interfaces:**
- Produces: `Settings` fields `hus_embedding_model: str = "models/gemini-embedding-001"`, `hus_embedding_dimensions: int = 1024`, `hus_pgvector_collection: str = "hus_rag_chunks_1024"` via `app.config.get_settings()`.

- [ ] **Step 1: Create 1 GitHub Issue and feature branch**

Run:
```bash
gh issue create --title "feat(hus): migrate HUS RAG to LangGraph, LangChain, pgvector 1024d, and PostgresSaver" --body "Implements docs/superpowers/specs/2026-12-05-hus-rag-langgraph-design.md"
git checkout -b feat/hus-rag-langgraph
```
Record the returned issue number as `<ISSUE>` for all subsequent commits.

- [ ] **Step 2: Write failing config test in `tests/hus/test_hus_config.py`**

```python
def test_hus_rag_vector_settings_defaults_and_dim_validation(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    get_settings.cache_clear()
    s = get_settings()
    assert s.hus_embedding_model == "models/gemini-embedding-001"
    assert s.hus_embedding_dimensions == 1024
    assert s.hus_pgvector_collection == "hus_rag_chunks_1024"
    monkeypatch.setenv("HUS_EMBEDDING_DIMENSIONS", "768")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="1024"):
        get_settings()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `pytest tests/hus/test_hus_config.py -v`
Expected: FAIL with `AttributeError: 'Settings' object has no attribute 'hus_embedding_model'`.

- [ ] **Step 4: Update `requirements.txt`, `requirements-lock.txt`, Docker/CI Postgres images, and `app/config.py`**

- Add `langgraph`, `langgraph-checkpoint-postgres`, `langchain-core`, `langchain-google-genai`, `langchain-postgres`, `psycopg[binary,pool]` to `requirements.txt` (do **not** add `langchain-openai`). Install into `.venv` and update `requirements-lock.txt` cleanly (`pip check` must pass).
- Replace `image: postgres:16-alpine` with `image: pgvector/pgvector:pg16-alpine` in `database/docker-compose.yml`, `docker-compose.yml`, and `.github/workflows/checks.yml` (`postgres`, `hus_postgres`, `admin_console`).
- Add `hus_embedding_model`, `hus_embedding_dimensions` (validate `== 1024`), and `hus_pgvector_collection` to `Settings` and `get_settings()` in `app/config.py`.

- [ ] **Step 5: Run tests and pip check**

Run: `python -m pip check` and `pytest tests/hus/test_hus_config.py -v` and `ruff check app/config.py tests/hus/test_hus_config.py`
Expected: All PASS.

- [ ] **Step 6: Commit (Commit 1)**

```bash
git add docs/superpowers/specs/2026-12-05-hus-rag-langgraph-design.md docs/superpowers/plans/2026-12-06-hus-rag-langgraph-migration.md requirements.txt requirements-lock.txt database/docker-compose.yml docker-compose.yml .github/workflows/checks.yml app/config.py tests/hus/test_hus_config.py
git commit -m "build(hus): add LangGraph/pgvector dependencies, pg16-alpine images, and 1024d config (#<ISSUE>)"
```

---

### Task 2: Extract Shared Vietnamese Text Utilities & Decouple Kept Modules

**Files:**
- Create: `app/hus/text_utils.py`
- Modify: `app/hus/retrieval.py:1-40`, `app/hus/course_aliases.py:1-20`, `app/hus/program_catalog.py:1-15`
- Test: `tests/hus/test_retrieval.py`, `tests/hus/test_course_aliases.py`, `tests/hus/test_program_catalog.py`

**Interfaces:**
- Produces in `app/hus/text_utils.py`:
  - `COURSE_CODE: re.Pattern[str]` (`re.compile(r"[a-z]{3}\d{4}[a-z]?")`)
  - `COURSE_FIELD_TERMS: dict[str, tuple[str, ...]]`
  - `tokens(value: str) -> tuple[str, ...]` (and alias `_tokens = tokens`)
  - `requested_text(question: str) -> str`
  - `extract_course_codes(question: str) -> set[str]`
  - `extract_group_keys(question: str) -> set[str]`

- [ ] **Step 1: Write failing unit test `tests/hus/test_text_utils.py`**

Assert `tokens("Giải tích 1 — MAT2400")` equals `("giai", "tich", "1", "mat2400")`, `extract_course_codes("Học MAT3533 và mat2505")` equals `{"MAT3533", "MAT2505"}`, `extract_group_keys("Nhóm V.2 và II.1")` equals `{"V.2", "II.1"}`, and `requested_text("Không hỏi tín chỉ, cho biết nội dung MAT3533")` drops negated clauses cleanly.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_text_utils.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.hus.text_utils'`.

- [ ] **Step 3: Implement `app/hus/text_utils.py` and re-point `retrieval.py`, `course_aliases.py`, `program_catalog.py`**

Move accent-insensitive Vietnamese tokenization, course-code regex, group-key regex, `COURSE_FIELD_TERMS`, and `requested_text` into `app/hus/text_utils.py`. Re-export `_tokens` and `COURSE_CODE` in `app/hus/retrieval.py` for compatibility. Remove `question_routing` imports from `course_aliases.py` and `program_catalog.py`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_text_utils.py tests/hus/test_retrieval.py tests/hus/test_course_aliases.py tests/hus/test_program_catalog.py -v` and `ruff check app/hus/text_utils.py app/hus/retrieval.py app/hus/course_aliases.py app/hus/program_catalog.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 2)**

```bash
git add app/hus/text_utils.py app/hus/retrieval.py app/hus/course_aliases.py app/hus/program_catalog.py tests/hus/test_text_utils.py
git commit -m "refactor(hus): extract shared text_utils and decouple retrieval, aliases, and catalog (#<ISSUE>)"
```

---

### Task 3: Deterministic F2 Lookup & Formatting Module (`app/hus/f2_lookup.py`)

**Files:**
- Create: `app/hus/f2_lookup.py`
- Test: `tests/hus/test_f2_lookup.py`

**Interfaces:**
- Consumes: `HUSRAGData`, `F2Course`, `CitationResolver`, `program_catalog.catalog_answer`, `app.hus.text_utils`.
- Produces in `app/hus/f2_lookup.py`:
  - `prerequisite_status(course: F2Course) -> F2PrerequisiteStatus`
  - `lookup_f2_course_facts(data: HUSRAGData, *, course_code: str, major: str, version: str) -> dict[str, Any] | None` (returns exact `course_code`, `course_name`, `credits`, `hours`, `prerequisites_raw`, `prerequisite_groups`, `prerequisites_named`, `prerequisite_status`, `dependent_courses`, `review_status`)
  - `lookup_f2_program_facts(data: HUSRAGData, *, major: str, version: str, group_key: str | None = None, field: str | None = None) -> dict[str, Any] | None`
  - `resolve_f2_citations(data: HUSRAGData, resolver: CitationResolver, *, major: str, version: str, course_code: str | None = None, group_key: str | None = None, field: str | None = None) -> list[HUSCitation]`
  - `build_f2_extractive_answer(data: HUSRAGData, resolver: CitationResolver, request: HUSQuestion, *, course_code: str | None, field: str, group_key: str | None = None) -> HUSAnswer`

- [ ] **Step 1: Write failing tests in `tests/hus/test_f2_lookup.py`**

Test exact credits (`MAT3507` = 4 TC), prerequisite status (`present`, `unknown`, `conflict`, `unresolved`), `dependent_courses`, `program_credits`, `program_groups`, `group_rules`, `program_course_count`, `program_course_list`, and PDF citation validity (`HUSCitation.evidence_contract` + `/hus/sources/{sha}?page=`).

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_f2_lookup.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/f2_lookup.py`**

Port the deterministic F2 course, program, group-rule, and `catalog_answer` logic cleanly out of `app/hus/answering.py` and `_resolve_f2_pdf_citation` out of `app/hus/llm_answerer.py`, with zero dependency on `answering.py` or `question_routing.py`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_f2_lookup.py tests/hus/test_f2_group_courses.py tests/hus/test_program_questions.py -v` and `ruff check app/hus/f2_lookup.py tests/hus/test_f2_lookup.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 3)**

```bash
git add app/hus/f2_lookup.py tests/hus/test_f2_lookup.py
git commit -m "feat(hus): extract deterministic F2 curriculum lookup and citation module (#<ISSUE>)"
```

---

### Task 4: Clean Public Schemas (`app/schemas/hus.py`)

**Files:**
- Modify: `app/schemas/hus.py`
- Test: `tests/hus/test_schemas_hus.py`

**Interfaces:**
- Produces in `app/schemas/hus.py`:
  - `HUSQuestion` (**without** `allow_llm_rewrite`)
  - `HUSAnswer` (**without** `_retrieved_hits`/`_retrieved_dataset` `PrivateAttr`)
  - `HUSChatReply` (moved here from `app/hus/chat.py`)
  - `HUSRetrievedChunk` (**without** `passed_support_gate`)
  - `HUSRetrievalBundle` (`intent_source: Literal["explicit", "hybrid", "none"]`)
  - `HUSChatMessage`, `HUSChatHistoryResponse` (`HUSChatHistoryAppend` deleted)

- [ ] **Step 1: Write failing schema tests in `tests/hus/test_schemas_hus.py`**

Assert `HUSQuestion(question="...", major="data_science", allow_llm_rewrite=True)` raises `ValidationError` (`extra_forbidden`), `HUSChatReply` imports from `app.schemas.hus`, `HUSRetrievalBundle` accepts `intent_source="hybrid"` and rejects `"semantic"`, and `hasattr(hus_schemas, "HUSChatHistoryAppend") is False`.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_schemas_hus.py -v`
Expected: FAIL.

- [ ] **Step 3: Update `app/schemas/hus.py`**

Apply the exact schema updates above (keep `HUSCitation.evidence_contract` untouched). Temporarily re-export `HUSChatReply` in `app/hus/chat.py` until Task 12 deletes `chat.py`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_schemas_hus.py tests/hus/test_citations.py -v` and `ruff check app/schemas/hus.py tests/hus/test_schemas_hus.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 4)**

```bash
git add app/schemas/hus.py app/hus/chat.py tests/hus/test_schemas_hus.py
git commit -m "refactor(hus): clean HUS schemas removing allow_llm_rewrite, PrivateAttr, and append model (#<ISSUE>)"
```

---

### Task 5: Direct Google AI Studio LLM & 1024d Embedding Layer (`app/hus/graph/llm.py` & `schemas.py`)

**Files:**
- Create: `app/hus/graph/__init__.py`, `app/hus/graph/schemas.py`, `app/hus/graph/llm.py`
- Test: `tests/hus/test_graph_llm.py`

**Interfaces:**
- Produces in `app/hus/graph/schemas.py`:
  - `RouteDecision(BaseModel)`: `route: Literal["f1", "f2", "f3", "out_of_scope", "clarify"]`, `field: str | None`, `course_code: str | None`, `group_key: str | None`, `standalone_query: str`, `mentioned_other_major: HUSMajor | None`, `clarification_reason: str | None`.
  - `GradeDecision(BaseModel)`: `relevant_indices: list[int]`, `sufficient: bool`, `reason: str`.
  - `RewrittenQuery(BaseModel)`: `rewritten_query: str`.
- Produces in `app/hus/graph/llm.py`:
  - `redact_api_key(text: str, api_key: str) -> str`
  - `build_chat_model(settings: Any, *, temperature: float = 0.3) -> BaseChatModel` (`ChatGoogleGenerativeAI` + `.with_fallbacks(...)`, direct Google AI Studio only; raises `LLMUnavailableError` when `gemini_api_key` is empty or `hus_rag_llm_enabled` is False)
  - `build_embeddings(settings: Any) -> GoogleGenerativeAIEmbeddings` (`model=settings.hus_embedding_model`, `output_dimensionality=1024`, direct Google AI Studio only)
  - `ROUTER_PROMPT: ChatPromptTemplate`, `GRADER_PROMPT: ChatPromptTemplate`, `REWRITER_PROMPT: ChatPromptTemplate`, `ANSWER_PROMPT: ChatPromptTemplate`

- [ ] **Step 1: Write failing tests in `tests/hus/test_graph_llm.py`**

Test:
1. `build_chat_model` raises `LLMUnavailableError` when `gemini_api_key=""` and ignores `gemini_base_url` (never builds `ChatOpenAI`).
2. Fallback chain switches to secondary model when primary raises a transient error (using a failing fake `BaseChatModel` + `GenericFakeChatModel`).
3. `redact_api_key` scrubs secret keys from exception strings.
4. `build_embeddings` enforces `output_dimensionality=1024`.
5. `RouteDecision`, `GradeDecision`, `RewrittenQuery` validate structured fields strictly.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_graph_llm.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/graph/__init__.py`, `app/hus/graph/schemas.py`, and `app/hus/graph/llm.py`**

Build ordered fallback model list matching tier (`lite` vs standard) and attach via `.with_fallbacks([...])`. Define Vietnamese academic `ChatPromptTemplate` objects preserving answer-first style, strict F2 numerical accuracy, explicit "Không yêu cầu môn tiên quyết" wording, and `[1], [2]` inline citation markers.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_graph_llm.py -v` and `ruff check app/hus/graph/ tests/hus/test_graph_llm.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 5)**

```bash
git add app/hus/graph/__init__.py app/hus/graph/schemas.py app/hus/graph/llm.py tests/hus/test_graph_llm.py
git commit -m "feat(hus): add Google AI Studio LangChain LLM, 1024d embeddings, and structured schemas (#<ISSUE>)"
```

---

### Task 6: `pgvector` 1024d Vector Store & Release Sync CLI (`app/hus/graph/vector_store.py` & `tools/index_hus_pgvector.py`)

**Files:**
- Create: `app/hus/graph/vector_store.py`, `tools/index_hus_pgvector.py`
- Test: `tests/hus/test_pgvector_store.py`

**Interfaces:**
- Consumes: `HUSRAGData`, `RAGChunk`, `app.hus.retrieval._body`, `app.hus.graph.llm.build_embeddings`.
- Produces in `app/hus/graph/vector_store.py`:
  - `EMBEDDING_DIMENSIONS = 1024`
  - `normalize_psycopg_url(url: str, *, sqlalchemy_driver: bool = True) -> str` (`postgresql+psycopg2://` → `postgresql+psycopg://` when `sqlalchemy_driver=True`, else `postgresql://`)
  - `chunk_to_document(chunk: RAGChunk) -> Document` (populates `page_content=_body(chunk)` and metadata `chunk_id`, `dataset`, `major`, `version`, `field`, `course_code`, `program_variant`, `allow_generated`, `review_status`, `content_origin`, `release_id`, `release_sha256`)
  - `build_pgvector_store(connection_url: str, embeddings: Embeddings, *, collection_name: str = "hus_rag_chunks_1024") -> PGVector` (`distance_strategy=DistanceStrategy.COSINE`, `vector_length=1024`, ensures `CREATE EXTENSION IF NOT EXISTS vector`)
  - `sync_release_to_pgvector(data: HUSRAGData, store: Any, *, embedding_model: str, batch_size: int = 64, force: bool = False) -> dict[str, Any]` (indexes F1 + F3 only, never F2; validates vector dim == `1024`; deletes stale `release_sha256` docs; skips when already synced unless `force=True`)

- [ ] **Step 1: Write failing tests in `tests/hus/test_pgvector_store.py`**

Include Review Focus #4 test `test_pgvector_filters_by_active_release_and_enforces_1024d`:
1. `normalize_psycopg_url` converts `postgresql+psycopg2://...` to both `postgresql+psycopg://...` and `postgresql://...`.
2. `chunk_to_document` populates exact metadata keys and sets `allow_generated=(dataset == "f3")`.
3. `sync_release_to_pgvector` indexes F1/F3 chunks (0 F2 chunks), rejects embeddings whose length != `1024` with `ValueError`, skips re-indexing when `release_sha256` already matches, and purges stale releases on update.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_pgvector_store.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/graph/vector_store.py` and `tools/index_hus_pgvector.py`**

Implement `PGVector` store factory with `DistanceStrategy.COSINE`, idempotent release sync helper, and CLI entry point `python -m tools.index_hus_pgvector [--force] [--batch-size 64]`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_pgvector_store.py -v` and `ruff check app/hus/graph/vector_store.py tools/index_hus_pgvector.py tests/hus/test_pgvector_store.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 6)**

```bash
git add app/hus/graph/vector_store.py tools/index_hus_pgvector.py tests/hus/test_pgvector_store.py
git commit -m "feat(hus): add pgvector 1024d cosine store and idempotent release indexing CLI (#<ISSUE>)"
```

---

### Task 7: LangChain Hybrid Retriever — Cosine `pgvector` + Vietnamese BM25 + RRF (`app/hus/graph/retriever.py`)

**Files:**
- Create: `app/hus/graph/retriever.py`
- Test: `tests/hus/test_graph_retriever.py`

**Interfaces:**
- Consumes: `HUSRAGData`, `HUSRAGRetriever`, `chunk_to_document`, `PGVector` (optional/injectable).
- Produces in `app/hus/graph/retriever.py`:
  - `HUSRetrievalScope(BaseModel)`: `dataset: Literal["f1", "f3"]`, `major: HUSMajor`, `version: str | None = None`, `course_code: str | None = None`, `field: str | None = None`, `program_variant: str | None = None`, `allow_generated: bool = False`, `top_k: int = 5`.
  - `HUSBM25Retriever(BaseRetriever)`
  - `HUSPGVectorRetriever(BaseRetriever)` (filters by `dataset`, `major`, `release_sha256`, `allow_generated`, optional `version`/`course_code`/`field`/`program_variant`; re-resolves every `chunk_id` against canonical `HUSRAGData` so stale/unverified chunks are discarded)
  - `HUSHybridRetriever(BaseRetriever)`: runs BM25 + `PGVector` cosine legs (top 15 each), fuses via RRF `1/(60+rank)` with deterministic `chunk_id` tie-break, returns `list[Document]` (`<= top_k`); degrades cleanly to BM25 if `vector_store is None` or raises runtime error; hard-returns `[]` if `dataset == "f3" and not allow_generated`.

- [ ] **Step 1: Write failing tests in `tests/hus/test_graph_retriever.py`**

Test:
1. `HUSHybridRetriever.invoke(query)` returns `list[Document]` with `chunk_id`, `score`, `dataset`, `major` metadata.
2. F3 query with `allow_generated=False` returns `[]` even if fake vector store returns F3 docs.
3. RRF fusion promotes a document ranked in both BM25 and cosine vector legs above single-leg hits.
4. Stale `release_sha256` or unknown `chunk_id` from vector store is discarded during canonical re-resolution.
5. Vector store exception gracefully degrades to BM25 leg.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_graph_retriever.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/graph/retriever.py`**

Implement the 3 `BaseRetriever` subclasses cleanly using `langchain_core.retrievers.BaseRetriever` and `langchain_core.documents.Document`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_graph_retriever.py -v` and `ruff check app/hus/graph/retriever.py tests/hus/test_graph_retriever.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 7)**

```bash
git add app/hus/graph/retriever.py tests/hus/test_graph_retriever.py
git commit -m "feat(hus): add LangChain BaseRetriever for BM25, pgvector cosine, and RRF hybrid search (#<ISSUE>)"
```

---

### Task 8: LangGraph State & Nodes (`app/hus/graph/state.py` & `app/hus/graph/nodes.py`)

**Files:**
- Create: `app/hus/graph/state.py`, `app/hus/graph/nodes.py`
- Test: `tests/hus/test_graph_nodes.py`

**Interfaces:**
- Consumes: `HUSRAGData`, `CitationResolver`, `f2_lookup`, `course_aliases`, `HUSHybridRetriever`, `app.hus.graph.llm`, `app.hus.graph.schemas`.
- Produces in `app/hus/graph/state.py`:
  - `MAX_HISTORY_MESSAGES = 100`, `PROMPT_HISTORY_WINDOW = 6`, `MAX_REWRITES = 1`
  - `HUSRAGState(TypedDict)` with `messages: Annotated[list[AnyMessage], _bounded_add_messages]` and explicit per-turn ephemeral keys (`request`, `standalone_query`, `mode`, `route`, `field`, `course_code`, `group_key`, `structured_facts`, `retrieved_docs`, `graded_docs`, `rewrite_count`, `status`, `diagnostic`, `warnings`, `citations`, `reply`, `generation_mode`).
- Produces in `app/hus/graph/nodes.py`:
  - `HUSGraphNodes(data, citation_resolver, hybrid_retriever, chat_model)` providing node methods: `input_guard`, `llm_router`, `blocked_or_clarify`, `f2_lookup`, `hybrid_retrieve`, `grade_documents`, `rewrite_query`, `no_information`, `generate_answer`, `finalize_citations`.

- [ ] **Step 1: Write failing node tests in `tests/hus/test_graph_nodes.py`**

Test:
1. `input_guard` resets all ephemeral fields (`course_code=None`, `retrieved_docs=[]`, `rewrite_count=0`, `structured_facts={}`), handles basic greetings (`"xin chào"`) with 0 LLM calls, detects explicit cross-major/QD scope conflicts, and resolves scoped course aliases (`"CSDL"` → `MAT3507`).
2. `llm_router` applies Python guardrails on top of `RouteDecision` (blocks `route="f3"` when `allow_generated_reference=False` → `permission_required`, blocks `official_assessment`, blocks unknown `course_code="ZZZ9999"`).
3. `grade_documents` filters `retrieved_docs` by `GradeDecision.relevant_indices` in 1 batched LLM call.
4. `rewrite_query` updates `standalone_query` and increments `rewrite_count`.
5. `finalize_citations` builds verified `HUSCitation` list via `CitationResolver`, appends `HumanMessage` + `AIMessage` (with `additional_kwargs={"citations": ..., "generation_mode": ..., "timestamp": ...}`), and clears heavy ephemeral `retrieved_docs`/`graded_docs`/`structured_facts` before checkpoint save.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_graph_nodes.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/graph/state.py` and `app/hus/graph/nodes.py`**

Implement bounded message reducer (`MAX_HISTORY_MESSAGES = 100`) and all nodes with graceful extractive degradation in `generate_answer` if the chat model raises after F2 facts or graded docs are already ready.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_graph_nodes.py -v` and `ruff check app/hus/graph/state.py app/hus/graph/nodes.py tests/hus/test_graph_nodes.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 8)**

```bash
git add app/hus/graph/state.py app/hus/graph/nodes.py tests/hus/test_graph_nodes.py
git commit -m "feat(hus): implement LangGraph HUSRAGState and Corrective RAG nodes (#<ISSUE>)"
```

---

### Task 9: Compiled LangGraph Workflow, Checkpointer Operations & Zero-LLM Retrieve Helper (`app/hus/graph/workflow.py`)

**Files:**
- Create: `app/hus/graph/workflow.py`
- Test: `tests/hus/test_rag_graph.py`

**Interfaces:**
- Consumes: `HUSRAGState`, `HUSGraphNodes`, `HUSHybridRetriever`, `f2_lookup`, `BaseCheckpointSaver`.
- Produces in `app/hus/graph/workflow.py`:
  - `thread_id_for(account_id: str, major: str) -> str` (`f"hus:{account_id}:{major}"`)
  - `build_hus_rag_graph(nodes: HUSGraphNodes, *, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph`
  - `invoke_chat(graph: CompiledStateGraph, request: HUSQuestion, *, account_id: str) -> HUSChatReply`
  - `get_thread_history(graph: CompiledStateGraph, *, account_id: str, major: str) -> list[HUSChatMessage]`
  - `clear_thread_history(checkpointer: BaseCheckpointSaver, *, account_id: str, major: str | None = None) -> None`
  - `retrieve_hybrid_bundle(data: HUSRAGData, resolver: CitationResolver, retriever: HUSHybridRetriever, request: HUSQuestion, *, top_k: int = 5) -> HUSRetrievalBundle` (zero chat-LLM calls)

- [ ] **Step 1: Write failing end-to-end graph tests in `tests/hus/test_rag_graph.py`**

Include Review Focus #1, #2, #3 tests:
- `test_basic_chat_bypasses_llm_and_persists_turn`
- `test_f2_course_lookup_and_grounded_generation`
- `test_corrective_rag_rewrites_once_and_succeeds`
- `test_corrective_rag_stops_after_one_rewrite` (Review Focus #2: grader always returns `sufficient=False` → retriever called exactly 2 times, returns `status="no_information"` with `diagnostic.code="evidence_rejected"`)
- `test_python_guardrails_override_llm_router_f3_and_invalid_course` (Review Focus #3: F3 blocked with `permission_required`; unknown `ZZZ9999` blocked with `no_information`)
- `test_ephemeral_state_resets_between_turns` (Review Focus #1: Turn 1 `MAT3533`, Turn 2 general F1 question → Turn 2 has no stale `course_code`/`structured_facts`)
- `test_multi_turn_followup_and_account_major_isolation` (`MemorySaver` persists per `(account_id, major)`; `clear_thread_history` wipes only target major or all 4 majors)
- `test_retrieve_hybrid_bundle_uses_zero_chat_llm_calls`

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_rag_graph.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `app/hus/graph/workflow.py`**

Wire all nodes and conditional edges on `StateGraph(HUSRAGState)` matching Section 4.1 of the spec, compile with `checkpointer=checkpointer`, and implement `invoke_chat`, `get_thread_history`, `clear_thread_history`, and zero-LLM `retrieve_hybrid_bundle`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_rag_graph.py -v` and `ruff check app/hus/graph/workflow.py tests/hus/test_rag_graph.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 9)**

```bash
git add app/hus/graph/workflow.py tests/hus/test_rag_graph.py
git commit -m "feat(hus): compile LangGraph workflow with Corrective RAG loop and checkpointer history (#<ISSUE>)"
```

---

### Task 10: Service Runtime, FastAPI Lifespan, `portal_boundary` & Router Wiring

**Files:**
- Modify: `app/services/hus_service.py`, `app/hus/router.py`, `app/api/hus.py`, `app/main.py`, `tools/inspect_hus_topk.py`
- Test: `tests/hus/test_router_langgraph.py`

**Interfaces:**
- Produces in `app/services/hus_service.py`:
  - `HUSRAGRuntime` (holds `data`, `programs`, `citation_resolver`, `hybrid_retriever`, `checkpointer`, `graph`, `close()`)
  - `get_hus_runtime() -> HUSRAGRuntime` (cached; supports `MemorySaver` when `STORAGE_BACKEND=json` or test override, and `PostgresSaver` over `psycopg_pool.ConnectionPool` when `STORAGE_BACKEND=postgres`)
  - `startup_hus_runtime()` / `shutdown_hus_runtime()` called from `app/main.py` lifespan.

- [ ] **Step 1: Write failing router & security tests in `tests/hus/test_router_langgraph.py`**

Include Review Focus #5 test `test_hus_chat_requires_auth_csrf_and_origin`:
- Unauthenticated `POST /hus/chat`, `POST /hus/retrieve`, `GET /hus/chat/history`, `DELETE /hus/chat/history` all return `401`.
- `POST /hus/chat/history` returns `405` (endpoint deleted).
- `GET /hus/config` omits `llm_rewrite_available`.
- Authenticated `POST /hus/chat` invokes LangGraph, persists turn, `GET /hus/chat/history?major=...` returns both user & assistant messages, and `DELETE /hus/chat/history?major=...` clears them.
- `POST /hus/chat` with foreign `Origin` header through `app.main.app` returns `403 origin_rejected`.
- `POST /hus/chat` returns `503` when `GEMINI_API_KEY` is missing (no fake model injected).

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/hus/test_router_langgraph.py -v`
Expected: FAIL.

- [ ] **Step 3: Wire `app/services/hus_service.py`, `app/hus/router.py`, `app/api/hus.py`, `app/main.py`, and `tools/inspect_hus_topk.py`**

- Update `app/services/hus_service.py` to build `HUSRAGRuntime` (`PostgresSaver` + `PGVector` on Postgres backend; `MemorySaver` + BM25 on JSON/offline backend).
- Update `app/main.py`: call `startup_hus_runtime()` / `shutdown_hus_runtime()` in `lifespan`, and extend `portal_boundary` `protected` check to include mutating `/hus/` endpoints (`request.url.path in {"/hus/chat", "/hus/chat/history"} and request.method not in {"GET", "HEAD"}`).
- Update `app/hus/router.py`: require `require_account` on `/hus/chat`, `/hus/retrieve`, `/hus/chat/history`; delete `POST /hus/chat/history`; remove `llm_rewrite_available` from `/hus/config`.
- Update `tools/inspect_hus_topk.py` to call `get_hus_runtime()` + `retrieve_hybrid_bundle(...)` (remove `passed_support_gate` output).

- [ ] **Step 4: Run tests**

Run: `pytest tests/hus/test_router_langgraph.py -v` and `ruff check app/services/hus_service.py app/hus/router.py app/api/hus.py app/main.py tools/inspect_hus_topk.py tests/hus/test_router_langgraph.py`
Expected: All PASS.

- [ ] **Step 5: Commit (Commit 10)**

```bash
git add app/services/hus_service.py app/hus/router.py app/api/hus.py app/main.py tools/inspect_hus_topk.py tests/hus/test_router_langgraph.py
git commit -m "feat(hus): wire LangGraph runtime, PostgresSaver lifespan, auth, and portal_boundary (#<ISSUE>)"
```

---

### Task 11: Frontend Migration — Remove Gemini Checkbox, Enforce Login, Single-Source History

**Files:**
- Modify: `app/static/index.html:1758-1772`, `app/static/hus-lookup.js`, `app/static/hus-lookup.css`
- Test: `tests/frontend/chat.test.cjs`

**Interfaces:**
- Frontend sends `POST /hus/chat` with `credentials: 'same-origin'`, `'X-CSRF-Token': window.systemAuth?.csrf || ''`, and **no** `allow_llm_rewrite` field.
- Frontend never calls `POST /hus/chat/history` and never stores guest conversations in `localStorage`.

- [ ] **Step 1: Verify JS unit test baseline and inspect `#lookup-rewrite` references**

Run: `node --test tests/frontend/chat.test.cjs`
Expected: PASS (baseline).

- [ ] **Step 2: Update `app/static/index.html`, `app/static/hus-lookup.js`, and `app/static/hus-lookup.css`**

- Delete `<label class="lookup-rewrite-label">`, `<input id="lookup-rewrite">`, `<span id="lookup-rewrite-label">` from `index.html` and unused `.lookup-rewrite-label` rules from `hus-lookup.css`.
- In `hus-lookup.js`:
  - Remove `rewrite`, `rewriteLabel`, `allow_llm_rewrite`, `llm_rewrite_available`, `POST /hus/chat/history` calls, and guest `localStorage` history fallback.
  - Disable `#lookup-question` and `#lookup-send` when `!activeAccountId`, showing status `"Vui lòng đăng nhập để sử dụng trợ lý tra cứu HUS."` (and handle `401` on `/hus/chat` gracefully).
  - Include `credentials: 'same-origin'` and `'X-CSRF-Token': window.systemAuth?.csrf || ''` on `POST /hus/chat`.
  - Keep `GET /hus/chat/history?major=...` on restore/major-change/account-change and `DELETE /hus/chat/history?major=...` on **"+ Đoạn chat mới"**.

- [ ] **Step 3: Run JS syntax check and unit tests**

Run: `node --check app/static/hus-lookup.js` and `node --test tests/frontend/chat.test.cjs`
Expected: All PASS; grep confirms 0 occurrences of `lookup-rewrite` or `allow_llm_rewrite` in `app/static/`.

- [ ] **Step 4: Commit (Commit 11)**

```bash
git add app/static/index.html app/static/hus-lookup.js app/static/hus-lookup.css
git commit -m "feat(frontend): remove Gemini toggle, require login, and drop client history POST in hus-lookup (#<ISSUE>)"
```

---

### Task 12: Delete All 16 Legacy Runtime, Routing, Vector, LLM & History Modules in `app/hus/`

**Files:**
- Delete: `app/hus/chat.py`, `app/hus/answering.py`, `app/hus/llm_answerer.py`, `app/hus/semantic_routing.py`, `app/hus/question_routing.py`, `app/hus/answer_support.py`, `app/hus/chat_history_repository.py`, `app/hus/hybrid_retrieval.py`, `app/hus/vector_query.py`, `app/hus/vector_runtime.py`, `app/hus/vector_index.py`, `app/hus/vector_contract.py`, `app/hus/embedding.py`, `app/hus/passages.py`, `app/hus/passage_tokenizer.py`, `app/hus/retrieval_config.py`
- Modify: `pyproject.toml` (remove deleted paths from `[tool.ruff.lint.per-file-ignores]`)

- [ ] **Step 1: Verify zero callers remain inside `app/`**

Run: PowerShell `Select-String` across `app/` for every module name in the deletion list.
Expected: 0 matches in `app/`.

- [ ] **Step 2: Delete the 16 legacy modules and clean `pyproject.toml`**

```bash
git rm app/hus/chat.py app/hus/answering.py app/hus/llm_answerer.py app/hus/semantic_routing.py app/hus/question_routing.py app/hus/answer_support.py app/hus/chat_history_repository.py app/hus/hybrid_retrieval.py app/hus/vector_query.py app/hus/vector_runtime.py app/hus/vector_index.py app/hus/vector_contract.py app/hus/embedding.py app/hus/passages.py app/hus/passage_tokenizer.py app/hus/retrieval_config.py
```
Remove deleted entries from `pyproject.toml`.

- [ ] **Step 3: Verify `app/` lint and core imports pass cleanly**

Run: `ruff check app` and `python -c "import app.main; import app.hus.router; import app.services.hus_service"`
Expected: Exit code 0, zero lint errors.

- [ ] **Step 4: Commit (Commit 12)**

```bash
git add pyproject.toml
git commit -m "refactor(hus): delete 16 superseded pure-Python RAG, routing, vector, and history modules (#<ISSUE>)"
```

---

### Task 13: Delete Obsolete Benchmark, Vector & Standalone Scripts in `tools/` & `requirements-rag.txt`

**Files:**
- Delete: `tools/build_hus_vector_index.py`, `tools/prepare_hus_passages.py`, `tools/prepare_hus_vector_contract.py`, `tools/compare_hus_hybrid.py`, `tools/evaluate_hus_hybrid.py`, `tools/evaluate_hus_chatbot.py`, `tools/evaluate_hus_diagnostic.py`, `tools/evaluate_hus_rag.py`, `tools/hus_rag_metrics_v3.py`, `tools/run_final_holdout_a7.py`, `tools/verify_hus_e2e.py`, `tools/hus_encoder_benchmark/` (all files), `requirements-rag.txt`

- [ ] **Step 1: Remove obsolete scripts & standalone requirements**

```bash
git rm tools/build_hus_vector_index.py tools/prepare_hus_passages.py tools/prepare_hus_vector_contract.py tools/compare_hus_hybrid.py tools/evaluate_hus_hybrid.py tools/evaluate_hus_chatbot.py tools/evaluate_hus_diagnostic.py tools/evaluate_hus_rag.py tools/hus_rag_metrics_v3.py tools/run_final_holdout_a7.py tools/verify_hus_e2e.py requirements-rag.txt
git rm -r tools/hus_encoder_benchmark
```

- [ ] **Step 2: Verify zero remaining broken imports in `tools/` and `prepare_hus_corpus` stays green**

Run: `ruff check app tools database` and `python -X utf8 -m tools.prepare_hus_corpus build --out .tmp-corpus-check` and `python -X utf8 -m tools.prepare_hus_corpus verify --out .tmp-corpus-check` (clean up `.tmp-corpus-check` after).
Expected: All PASS, 120 files byte-identical.

- [ ] **Step 3: Commit (Commit 13)**

```bash
git commit -m "chore(tools): remove obsolete vector benchmark, legacy eval scripts, and standalone requirements-rag (#<ISSUE>)"
```

---

### Task 14: Delete Obsolete Legacy Tests & Migrate Retained HUS/Integration Tests

**Files:**
- Delete (18 files): `tests/hus/test_embedding.py`, `test_encoder_benchmark.py`, `test_hybrid_comparison.py`, `test_hybrid_evaluation.py`, `test_hybrid_retrieval.py`, `test_passage_artifact.py`, `test_passage_tokenizer.py`, `test_passages.py`, `test_retrieval_configuration.py`, `test_vector_index_build.py`, `test_vector_index_contract.py`, `test_vector_query.py`, `test_vector_runtime.py`, `test_semantic_routing.py`, `test_routing_and_language.py`, `test_evidence_support_and_guards.py`, `test_phase2_topk_and_routing.py`, `test_answering.py`
- Modify: `tests/hus/conftest.py`, `tests/hus/test_chat_history.py`, `tests/hus/test_history_authorization.py`, `tests/hus/test_chat_scope.py`, `tests/hus/test_llm_answering.py`, `tests/hus/test_grounded_citations_and_schema.py`, `tests/hus/test_workspace_llm_integration.py`, `tests/hus/test_block_diagnostics.py`, `tests/integrations/test_rag_merge_boundaries.py`

- [ ] **Step 1: Delete the 18 obsolete legacy tests**

```bash
git rm tests/hus/test_embedding.py tests/hus/test_encoder_benchmark.py tests/hus/test_hybrid_comparison.py tests/hus/test_hybrid_evaluation.py tests/hus/test_hybrid_retrieval.py tests/hus/test_passage_artifact.py tests/hus/test_passage_tokenizer.py tests/hus/test_passages.py tests/hus/test_retrieval_configuration.py tests/hus/test_vector_index_build.py tests/hus/test_vector_index_contract.py tests/hus/test_vector_query.py tests/hus/test_vector_runtime.py tests/hus/test_semantic_routing.py tests/hus/test_routing_and_language.py tests/hus/test_evidence_support_and_guards.py tests/hus/test_phase2_topk_and_routing.py tests/hus/test_answering.py
```

- [ ] **Step 2: Update `tests/hus/conftest.py` and the 8 retained test modules**

- `conftest.py`: provide `hus_test_app(fake_chat_model=..., auth_account=...)` with `MemorySaver` + injectable `GenericFakeChatModel` + optional mock `require_account`.
- `test_chat_scope.py`: keep strict isolation from `app.recommendation`, allow `app.auth` (mandatory login).
- `test_chat_history.py` & `test_history_authorization.py`: test `GET`/`DELETE /hus/chat/history` + `POST /hus/chat` backed by `MemorySaver` checkpointer (401 without session, 405 on `POST /hus/chat/history`, isolation between accounts & majors).
- `test_llm_answering.py`, `test_grounded_citations_and_schema.py`, `test_workspace_llm_integration.py`, `test_block_diagnostics.py`: migrate mocks from `httpx` to LangChain `BaseChatModel` and remove `allow_llm_rewrite`.
- `tests/integrations/test_rag_merge_boundaries.py`: verify `/hus/chat` & `/hus/retrieve` auth (`401` unauthenticated), `portal_boundary` Origin check (`403` on foreign Origin), zero-LLM `/hus/retrieve`, and PDF SHA-256 streaming.

- [ ] **Step 3: Run all HUS & integration tests**

Run: `ruff check tests` and `pytest -q tests/hus/ tests/integrations/test_rag_merge_boundaries.py`
Expected: 100% PASS, 0 failures.

- [ ] **Step 4: Commit (Commit 14)**

```bash
git add tests/
git commit -m "test(hus): delete obsolete legacy tests and migrate HUS API, auth, and graph test suite (#<ISSUE>)"
```

---

### Task 15: Update Playwright Frontend Tests & Add Real `pgvector` + `PostgresSaver` Integration Tests

**Files:**
- Modify: `tests/frontend/presentation_fixture.py`, `tests/frontend/test_follow_up_ui.py`, `tests/frontend/test_lookup_persistence.py`
- Create: `tests/hus/test_pgvector_and_checkpointer.py`

- [ ] **Step 1: Update Playwright fixtures & UI tests**

- `tests/frontend/presentation_fixture.py`: remove `llm_rewrite_available` parameter/field from `common_route` `/hus/config` mock and remove `POST /hus/chat/history` handling.
- `tests/frontend/test_follow_up_ui.py`: verify `#lookup-rewrite` does **not** exist in DOM, `POST /hus/chat` sends `X-CSRF-Token` and omits `allow_llm_rewrite`, multi-turn follow-up works and resets cleanly on **"+ Đoạn chat mới"**, and unauthenticated state disables chat input with login prompt.
- `tests/frontend/test_lookup_persistence.py`: remove `POST /hus/chat/history` route handler (store turns inside `/hus/chat` mock handler to mirror real `PostgresSaver`), verify F5 reload restores from `GET /hus/chat/history`, "+ Đoạn chat mới" calls `DELETE /hus/chat/history` with CSRF, and account switching (reload & in-page `workspace:account-change`) isolates histories.

- [ ] **Step 2: Write `@pytest.mark.hus_postgres` integration tests in `tests/hus/test_pgvector_and_checkpointer.py`**

Using `HUS_TEST_DATABASE_URL` against `pgvector/pgvector:pg16-alpine`:
1. `test_pgvector_1024d_sync_and_cosine_search`: syncs subset of canonical F1/F3 chunks using deterministic 1024d fake embeddings into `PGVector`, verifies cosine search + metadata filter (`dataset`, `major`, `release_sha256`, `allow_generated`), verifies stale `release_sha256` cleanup.
2. `test_postgres_saver_persists_isolates_and_deletes_threads`: compiles real `StateGraph` with `PostgresSaver(pool)` + `GenericFakeChatModel`, invokes multi-turn chat for User A and User B across majors, asserts history persistence across fresh graph instance, asserts User B cannot see User A, and asserts `clear_thread_history` deletes checkpoint rows cleanly.

- [ ] **Step 3: Run Playwright UI tests & (if local `ai07` upgraded to `pg16-alpine`) `hus_postgres` test**

Run: `pytest -q tests/frontend/test_follow_up_ui.py tests/frontend/test_lookup_persistence.py` and `ruff check tests/frontend/ tests/hus/test_pgvector_and_checkpointer.py`
Expected: All PASS.

- [ ] **Step 4: Commit (Commit 15)**

```bash
git add tests/frontend/test_follow_up_ui.py tests/frontend/test_lookup_persistence.py tests/hus/test_pgvector_and_checkpointer.py
git commit -m "test(hus): update Playwright lookup tests and add pgvector 1024d + PostgresSaver integration tests (#<ISSUE>)"
```

---

### Task 16: Full End-to-End Verification, Dead-Code Audit, Live Smoke Test & Memory Update

**Files:**
- Modify: `.agent/AGENTS.md` (append concise migration milestone entry)

- [ ] **Step 1: Dead-code & static quality audit**

Run:
- `ruff check .` → Expected: `All checks passed!`
- Repo-wide scan across `app/`, `tools/`, `tests/` for any removed symbol (`semantic_routing`, `question_routing`, `answer_support`, `chat_history_repository`, `vector_query`, `vector_runtime`, `llm_answerer`, `allow_llm_rewrite`, `lookup-rewrite`) → Expected: 0 matches.

- [ ] **Step 2: Run full offline suite & corpus verification**

Run:
- `node --test tests/frontend/chat.test.cjs`
- `python -X utf8 tools/build_catalogs.py --check --root tests/support/fixtures/catalogs`
- `python -X utf8 tools/build_catalogs.py --check`
- `python -X utf8 -m tools.prepare_hus_corpus build --out .tmp-corpus-verify` & `verify` (then delete `.tmp-corpus-verify`)
- `pytest -q -m "not postgres and not hus_postgres and not full_catalog_acceptance"`
Expected: 100% PASS, 0 failures.

- [ ] **Step 3: Run local `pgvector/pgvector:pg16-alpine` integration & live Gemini E2E smoke test**

- Recreate/restart `database/docker-compose.yml` (`pgvector/pgvector:pg16-alpine`) without losing volume data, run `pytest -q -m hus_postgres`.
- Run `python -m tools.index_hus_pgvector` against live Google AI Studio key (via temporary env var, never committed) and verify live authenticated `/hus/chat` on F1, F2, F3, multi-turn follow-up, Corrective RAG rewrite, `GET`/`DELETE /hus/chat/history`, and PDF SHA-256 citations.

- [ ] **Step 4: Update `.agent/AGENTS.md` and commit (Commit 16)**

```bash
git add .agent/AGENTS.md
git commit -m "docs(agent): record HUS RAG LangGraph, pgvector 1024d, and PostgresSaver migration (#<ISSUE>)"
```

- [ ] **Step 5: Push branch, open PR (`Closes #<ISSUE>`), and confirm 5/5 GitHub Actions CI jobs pass 100%**

Verify `offline`, `postgres`, `hus_postgres`, `rag_demo`, and `admin_console` all reach `success`.
