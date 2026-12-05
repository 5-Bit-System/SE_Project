# HUS RAG — Full Migration to LangGraph & LangChain Design Spec

- **Date:** 2026-12-05
- **Target Scope:** HUS Academic Q&A (`app/hus/`, `app/services/hus_service.py`, `app/schemas/hus.py`, `app/static/hus-lookup.js`, `app/static/index.html`, `tools/`, `tests/hus/`, `tests/frontend/`, Docker & CI)
- **Status:** Ready for User Approval (Builder-Check Passed & Updated)

---

## 1. Intent & Why

The current HUS RAG runtime (`app/hus/`) is ~3,900 lines of hand-rolled Python: custom `httpx` REST wrappers for Gemini/OpenAI with manual model-fallback loops, string-concatenated prompts, nested `if/else` routing with a 1,500-line hand-written Vietnamese regex/TF-IDF routing & evidence-support stack, custom ChromaDB/E5 vector verification code, and a flat-file JSON chat history repository (`data/hus_chat_history/{account_id}.json`).

This redesign replaces the entire RAG orchestration, routing, retrieval, LLM generation, and conversation-persistence stack cleanly with **LangGraph + LangChain**, adopting:
1. **LLM-first Corrective RAG** (`LLM Router` via `with_structured_output` + bounded `Grade → Rewrite → Retry` loop).
2. **Unified PostgreSQL infrastructure** using **`pgvector` (`1024`-dim via Gemini Embeddings)** for semantic search and **LangGraph `PostgresSaver`** as the single source of truth for authenticated chat history.
3. **Aggressive, clean deletion** of all superseded pure-Python runtime, routing, vector, history, and benchmark modules so zero dead code or unused shims remain.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- Replace the pure-Python RAG pipeline with a clean **`langgraph.graph.StateGraph`** using `langchain-core`, `langchain-google-genai`, `langchain-postgres` (`PGVector`), and `langgraph-checkpoint-postgres` (`PostgresSaver`).
- Make the RAG pipeline **LLM-first** using **direct Google AI Studio API** (`GEMINI_API_KEY` only; remove the OpenAI-compatible proxy branch from HUS RAG) and remove the frontend/backend Gemini opt-in checkbox (`#lookup-rewrite` / `allow_llm_rewrite`) entirely.
- Require **authenticated sessions** on `/hus/chat`, `/hus/chat/history`, and `/hus/retrieve` so every conversation thread is strictly scoped to `(account_id, major)`.
- Use **`pgvector` (1024 dimensions, cosine similarity)** powered by **Gemini Embedding API** combined with Vietnamese accent-insensitive **BM25** (`BaseRetriever`) for F1/F3 hybrid retrieval.
- Preserve **100% deterministic accuracy** for **F2 structured curriculum facts** (credits, prerequisites, hours, program totals, choice-group rules, catalog counts/lists), **F3 AI opt-in enforcement**, and **PDF physical-page + SHA-256 citation verification**.
- Leave **zero dead code, zero unused modules, and zero dangling imports** across `app/`, `tools/`, and `tests/`.

### Non-Goals
- Do **not** touch or delete the offline crawler / document extractor / corpus-build subsystem (`tools/prepare_hus_corpus.py`, `app/hus/extractors/`, `corpus.py`, `quality.py`, `review.py`, `crawler.py`, `pipeline.py`, etc.) — CI `prepare_hus_corpus build/verify` must remain intact.
- Do **not** redesign non-HUS subsystems (`app/recommendation/`, VNU transcript sync, GPA planner, semester plan builder, Admin Console). *(Unifying `app/recommendation/llm.py` onto LangChain is explicitly out of scope for this migration.)*
- Do **not** migrate the source F1/F2/F3 canonical release format (`data/hus/rag/CURRENT.json` / `portable-2.0`). `pgvector` indexes chunks **from** the verified canonical release rather than replacing it.

### Anti-Goals (Failure Conditions Even If Code Runs)
- **Hallucinated F2 facts:** Never answer credits, hours, prerequisites, or group credit rules from vector similarity alone; F2 must come from deterministic `HUSRAGData` lookups.
- **Cross-account or cross-major state bleed:** User B must never observe User A's messages or context, and switching majors or clicking "+ Đoạn chat mới" must never carry stale `course_code`, `dataset`, or retrieved chunks.
- **Bypassing F3 AI opt-in:** When `allow_generated_reference=False`, F3 chunks must never be retrieved, graded, or cited.
- **Broken or forged citations:** Every PDF/file citation must continue passing `HUSCitation.evidence_contract` (`/hus/sources/{sha256}?page=N#page=N`), and generated F3 evidence must retain the `"kiến thức AI"` label with no `open_url`.
- **Dead-code leftovers:** Leaving legacy files (`semantic_routing.py`, `answer_support.py`, `vector_query.py`, `chat_history_repository.py`, etc.) or unused `allow_llm_rewrite` fields behind as "just-in-case" shims.

---

## 3. Hard Constraints & User-Locked Decisions

| Area | Decision (User-Locked) |
|---|---|
| **Framework** | Full **LangGraph (`StateGraph`) + LangChain** (`langchain-core`, `langchain-google-genai`, `langchain-postgres`, `langgraph-checkpoint-postgres`). No `langchain-openai` needed. |
| **LLM Provider** | **Direct Google AI Studio only** for HUS RAG (drop OpenAI-compatible proxy / `GEMINI_BASE_URL` branch from HUS RAG). Both chat models and `1024d` embeddings use `GEMINI_API_KEY` directly. |
| **LLM-First / UI Toggle** | **Delete** the Gemini toggle checkbox (`#lookup-rewrite`, `#lookup-rewrite-label`) and `allow_llm_rewrite` field completely from HTML, JS, schemas, and `/hus/config`. |
| **Authentication** | **Mandatory login** for HUS lookup (`/hus/chat`, `/hus/chat/history`, `/hus/retrieve`). Unauthenticated requests return `401` via existing `require_account`. Mutating endpoints (`/hus/chat`, `DELETE /hus/chat/history`) enforce session cookie + CSRF token + `portal_boundary` Origin validation. Standalone unauthenticated HUS packaging is retired. |
| **Chat History & Memory** | **LangGraph `PostgresSaver`** is the single source of truth (delete `chat_history_repository.py` and client-side `POST /hus/chat/history`). Thread ID format: `hus:{account_id}:{major}`. Offline unit tests inject `MemorySaver`. |
| **Vector Store & Embeddings** | **`pgvector`** (cosine distance) on PostgreSQL (`pgvector/pgvector:pg16-alpine` across `database/docker-compose.yml` (`ai07`), root `docker-compose.yml`, and `.github/workflows/checks.yml`) with **Gemini Embedding API (`GoogleGenerativeAIEmbeddings`) configured to `1024` dimensions** (`output_dimensionality=1024`). |
| **Hybrid Retrieval & `/hus/retrieve`** | F1/F3 retrieval uses **Hybrid Cosine (`pgvector` 1024d) + Vietnamese BM25** fused via RRF (`k=60`). `POST /hus/retrieve` runs pure Hybrid + deterministic F2 lookup with **zero chat-LLM calls** (no LLM Router/Grader). |
| **Routing & Retrieval Quality** | **LLM Router (`with_structured_output`)** + **Corrective RAG loop** (`Grade → Rewrite → Retry`) inside `/hus/chat`, replacing `semantic_routing.py`, `answer_support.py`, and legacy rule-routing. |
| **Corpus / Crawler Retention** | **Keep** crawler, extractors, and `tools/prepare_hus_corpus.py` untouched so CI corpus verification stays green. |
| **Cleanliness** | Cleanly delete all replaced runtime/routing/vector/history/benchmark files and update/rewrite affected tests & CI so 5/5 CI jobs (`offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`) pass 100%. |

---

## 4. Target Architecture

### 4.1 High-Level LangGraph Flow

```mermaid
flowchart TD
    START(["POST /hus/chat (Authenticated)"]) --> G1["1. input_guard_node\n- Reset ephemeral per-turn fields\n- Validate major/version/scope & course_code format\n- Fast-path basic greetings / help\n- Resolve explicit course codes & scoped aliases"]
    G1 -->|"basic_chat or hard scope/auth block"| END_NODE(["END -> HUSChatReply"])
    G1 -->|"domain query"| R1["2. llm_router_node\n- ChatModel.with_structured_output(RouteDecision)\n- Uses recent conversation messages for follow-ups\n- Outputs: route (f1/f2/f3/out_of_scope/clarify),\n  field, course_code, group_key, standalone_query"]
    R1 -->|"out_of_scope / clarify /\nF3 with allow_generated_reference=False"| B1["blocked_or_clarify_node\n- Set HUSDiagnostic code\n- Record assistant turn in messages"] --> END_NODE
    R1 -->|"f2 (course or program facts)"| F2["3a. f2_lookup_node\n- Deterministic HUSRAGData lookup\n  (credits, prereqs, hours, dependents, groups, catalog)\n- Optional F3 supplement if guidance & opt-in enabled"] --> GEN
    R1 -->|"f1 or f3 (opt-in verified)"| RET["3b. hybrid_retrieve_node\n- Scoped pre-filter (dataset, major, version, opt-in)\n- Vietnamese BM25 BaseRetriever +\n  PGVector 1024d BaseRetriever (Gemini Embeddings)\n- Deterministic RRF fusion (top_k=5) -> list[Document]"]
    RET --> GRD["4. grade_documents_node\n- ChatModel.with_structured_output(GradeDecision)\n- Keeps only documents supporting standalone_query\n- Rejects off-scope/wrong-course evidence"]
    GRD -->|"no relevant docs AND rewrite_count < 1"| REW["5. rewrite_query_node\n- ChatModel.with_structured_output(RewrittenQuery)\n- Reformulates query using major/course context\n- Increments rewrite_count"]
    REW --> RET
    GRD -->|"no relevant docs AND rewrite_count >= 1"| NOINFO["no_information_node\n- Diagnostic: retrieval_empty or evidence_rejected\n- Record assistant turn"] --> END_NODE
    GRD -->|"relevant docs >= 1"| GEN["6. generate_answer_node\n- ChatPromptTemplate (system + history + F2 facts + graded docs)\n- ChatGoogleGenerativeAI + .with_fallbacks()\n- Grounded answer with [1], [2] inline citations"]
    GEN --> CIT["7. finalize_citations_node\n- CitationResolver: PDF page match + SHA-256 + AI label\n- Deduplicate & renumber [1..N]\n- Append HumanMessage + AIMessage (with citations metadata)\n  to state.messages (persisted by PostgresSaver)"]
    CIT --> END_NODE
```

### 4.2 Graph State Design (`app/hus/graph/state.py`)

Because `PostgresSaver` persists the graph state across turns on `thread_id = f"hus:{account_id}:{major}"`, **strict separation between persisted history and per-turn ephemeral fields is mandatory** to prevent state bleed:

- **Persisted across turns (`messages`):**
  - `messages: Annotated[list[AnyMessage], add_messages]` — stores only compact conversational turns (`HumanMessage`, `AIMessage`) with `additional_kwargs` carrying UI rendering metadata (`citations: list[dict]`, `generation_mode: str`, `timestamp: str`).
  - **History bounding (Our call — configurable):** Retain at most the last `100` messages (`50` user/assistant pairs) in checkpoint state (trimmed before persisting or via a reducer) matching the previous `max_messages_per_major=100` cap, and pass only the most recent **6 messages (3 turns)** into `llm_router_node` and `generate_answer_node` to keep prompt token budgets bounded and prevent stale course confusion.
- **Per-turn ephemeral fields (EXPLICITLY reset in `input_guard_node` at the start of every invocation):**
  - `request: dict[str, Any]` (serialized `HUSQuestion`)
  - `standalone_query: str`
  - `mode: Literal["basic_chat", "hus_rag"]`
  - `route: Literal["f1", "f2", "f3", "out_of_scope", "clarify", "basic"] | None`
  - `field: str | None`
  - `course_code: str | None`
  - `group_key: str | None`
  - `structured_facts: dict[str, Any]`
  - `retrieved_docs: list[Document]`
  - `graded_docs: list[Document]`
  - `rewrite_count: int` (reset to `0` each turn; max `1` rewrite = at most 2 retrieval passes)
  - `status: Literal["answered", "no_information", "needs_clarification"]`
  - `diagnostic: dict[str, Any] | None`
  - `warnings: list[str]`
  - `citations: list[dict[str, Any]]`
  - `reply: str`
  - `generation_mode: Literal["grounded_llm", "extractive"] | None`

*Why this matters:* `Document` objects and intermediate `structured_facts` are cleared at turn start (or overwritten with empty lists/dicts at `finalize_citations_node` before checkpoint save) so PostgreSQL checkpoint rows stay small and never leak last turn's chunks into the next turn.

### 4.3 Structured Output Contracts (`app/hus/graph/schemas.py`)

Three Pydantic v2 models bound via `llm.with_structured_output(...)`:

1. **`RouteDecision`** (used by `llm_router_node`):
   - `route: Literal["f1", "f2", "f3", "out_of_scope", "clarify"]`
   - `field: str | None` (constrained to valid F1/F2/F3 fields: `introduction`, `careers`, `further_study`, `objectives`, `credits`, `prerequisites`, `hours`, `name`, `course_info`, `program_credits`, `program_groups`, `group_rules`, `program_course_count`, `program_course_list`, `content`, `suggested_assessment`, `official_assessment`)
   - `course_code: str | None` (must match `[A-Z]{3}\d{4}[A-Z]?` if present; validated against scoped `HUSRAGData` courses)
   - `group_key: str | None` (Roman numeral group key e.g. `I`, `II.1`, `V.2`)
   - `standalone_query: str` (rewritten self-contained Vietnamese query resolving pronouns like *"môn đó"*, *"nó"*, *"học phần trên"* using recent `messages`)
   - `mentioned_other_major: HUSMajor | None` (detects cross-major scope conflicts)
   - `clarification_reason: str | None`

2. **`GradeDecision`** (used by `grade_documents_node`):
   - `relevant_indices: list[int]` (1-based indices of documents in `retrieved_docs` that genuinely answer `standalone_query` without contradicting scope/course/conditions)
   - `sufficient: bool`
   - `reason: str`
   *(Single batched LLM call grades all top-5 documents together rather than 5 serial LLM calls, minimizing latency and API cost — our call.)*

3. **`RewrittenQuery`** (used by `rewrite_query_node`):
   - `rewritten_query: str` (focused Vietnamese academic search query preserving course codes/names and key curriculum terms)

### 4.4 Hard Guardrails Retained in Python (Non-Negotiable)

Even with an LLM Router, deterministic Python checks in `input_guard_node` and post-router validation enforce safety invariants:
1. **Authentication & CSRF:** Enforced at FastAPI router boundary (`require_account`) on `/hus/chat`, `/hus/chat/history`, and `/hus/retrieve`.
2. **Basic chat fast-path:** Simple greetings/thanks/help phrases (`xin chào`, `cảm ơn`, `tạm biệt`, `bạn là ai`, `cách đọc nguồn`, `cách bật nội dung ai`) return immediately at `input_guard_node` with `0` LLM calls and `0` retrieval calls.
3. **Explicit scope & course validation:**
   - If the question explicitly mentions a different `QD` decision version or different major than the selected scope → `scope_conflict` (`suggested_major` populated when unambiguous).
   - If `route == "f3"` and `request.allow_generated_reference is False` → hard block with `status="needs_clarification"`, `diagnostic.code="permission_required"`.
   - If `field == "official_assessment"` (official grading weights/exam policy) → hard block (`no_information`, explaining that official assessment must be verified in the official syllabus).
   - If `route == "f3"` and resolved `course_code` does not exist in `(major, version)` → hard block (`no_information`).
   - Deterministic course alias resolution (`course_aliases.py`) runs before/alongside `llm_router_node` so exact Vietnamese course names & abbreviations (`GT1`, `ĐSTT`, `CSDL`, `XSTK`, `Học máy`...) reliably map to the exact scoped `course_code`.
4. **F2 deterministic answers:** `f2_lookup_node` computes all numeric/relational facts (`credits`, `hours`, `prerequisites`, `prerequisite_status`, `dependent_courses`, `program_credits`, `group_rules`, `program_course_count`, `program_course_list`) strictly from `HUSRAGData` + `program_catalog.py`. `generate_answer_node` formats those verified facts naturally and may **never** invent or alter them.
5. **Citation verification:** `finalize_citations_node` runs `CitationResolver` on the exact selected F2 rows / graded F1/F3 chunks to build verified `HUSCitation` objects (SHA-256 hash-bound `/hus/sources/{sha}?page=N#page=N` for PDFs, `kiến thức AI` with `open_url=None` for F3).

### 4.5 LLM Layer & Fallbacks (`app/hus/graph/llm.py`)

- **Model Factory (`build_chat_model(settings)`):**
  - Direct Google AI Studio only (no OpenAI proxy / `GEMINI_BASE_URL` branch in HUS RAG).
  - Builds primary `ChatGoogleGenerativeAI(model=primary_model, google_api_key=settings.gemini_api_key, timeout=15.0)` chained via `.with_fallbacks([...])` across ordered Gemini fallback models (respecting lite vs standard tiers, e.g. `gemini-3.5-flash-lite` → `gemini-flash-lite-latest` → `gemini-2.5-flash-lite`).
  - Uses `temperature=0.0` for structured-output nodes (`llm_router`, `grade_documents`, `rewrite_query`) and `temperature=0.3` for `generate_answer`.
  - Redacts `gemini_api_key` from any logged exception message.
- **Runtime failure handling (when live API key is missing or all fallback models fail):**
  - **When API key is missing/disabled at runtime:** `POST /hus/chat` returns HTTP `503` with clear message `"Trợ lý AI HUS chưa được cấu hình khóa API."` (our call — while unit tests inject a fake chat model via dependency override, and `/hus/config`, `/hus/questions`, `/hus/sources/{id}`, `/hus/retrieve` remain unaffected by chat LLM availability).
  - **When an individual LLM call fails transiently mid-request:**
    - If `f2_lookup_node` already produced verified deterministic F2 facts, `generate_answer_node` gracefully degrades to a concise deterministic F2 summary (`generation_mode="extractive"`) with verified citations instead of failing the request.
    - For F1/F3 when generation fails after all fallbacks, return a concise extractive rendering of the top graded documents (`generation_mode="extractive"`) with verified citations, or `diagnostic.code="provider_error"` if routing itself failed.

---

## 5. Hybrid Retrieval: Vietnamese BM25 + `pgvector` (1024d Gemini Embeddings)

### 5.1 Embedding Configuration
- **Provider:** `GoogleGenerativeAIEmbeddings` from `langchain-google-genai`, calling **Google AI Studio directly** via `GEMINI_API_KEY` (no proxy).
- **Model:** `models/gemini-embedding-001` (configurable via env `HUS_EMBEDDING_MODEL`, default `models/gemini-embedding-001`).
- **Dimensions:** **`1024`** (`output_dimensionality=1024`, enforced at `1024` to match `vector(1024)` in PostgreSQL with cosine distance `DistanceStrategy.COSINE`).
- **Task types:** `task_type="RETRIEVAL_DOCUMENT"` during indexing, `task_type="RETRIEVAL_QUERY"` during query embedding.

### 5.2 `pgvector` Storage & Indexing (`app/hus/graph/vector_store.py` & `tools/index_hus_pgvector.py`)
- **Host Database:** Hosted in the active **`ai07` HUS PostgreSQL database** (`database/docker-compose.yml` `se_hus_db` on port `5433` locally, resolved via `HUS_DATABASE_URL` or fallback `DATABASE_URL`).
- **Library:** `langchain-postgres` (`PGVector`, `distance_strategy=DistanceStrategy.COSINE`) using a `psycopg` (v3) connection string normalized internally from `postgresql+psycopg2://` → `postgresql+psycopg://` (so existing SQLAlchemy `psycopg2` repositories and env vars require zero breaking changes).
- **Collection name:** `hus_rag_chunks_1024` (vector dimension `1024`, cosine distance).
- **What gets indexed:** All F1 and F3 chunks from the active verified `HUSRAGData` release (`CURRENT.json`). **F2 is NOT indexed into `pgvector`** (F2 remains exact structured lookup).
- **Document metadata stored per vector row:**
  - `chunk_id`, `dataset` (`"f1"` | `"f3"`), `major`, `version`, `field`, `course_code`, `program_variant`, `allow_generated` (`dataset == "f3"`), `review_status`, `content_origin`, `release_id`, `release_sha256`.
- **Idempotent indexing CLI:** `python -m tools.index_hus_pgvector`
  - Checks stored `release_sha256` + `embedding_model` + `embedding_dim=1024` marker; skips re-embedding when already up-to-date unless `--force` is passed.
  - Deletes stale rows from older `release_sha256` values before upserting new release chunks so the vector store stays 100% synchronized with `CURRENT.json`.
  - Runs in batches to respect Gemini Embedding rate limits.

### 5.3 Hybrid Retriever (`app/hus/graph/retriever.py`)
Implements two `langchain_core.retrievers.BaseRetriever` legs combined via **Reciprocal Rank Fusion (`k=60`)**:
1. **`HUSBM25Retriever(BaseRetriever)`**: Accent-insensitive Vietnamese BM25 over `HUSRAGData.chunks(...)` with strict pre-filtering (`dataset`, `major`, `version`, `course_code`, `field`, `program_variant`, `allow_generated`). Zero external I/O, deterministic tie-breaking.
2. **`HUSPGVectorRetriever(BaseRetriever)`**: Wraps `PGVector.as_retriever(...)` with strict metadata `filter` (`dataset`, `major`, `release_sha256`, `allow_generated=False` when `dataset == "f1"`, plus optional `version`, `course_code`, `field`, `program_variant`). Post-resolves every returned `chunk_id` back against canonical `HUSRAGData` so citation provenance always matches the verified snapshot.
3. **`HUSHybridRetriever(BaseRetriever)`**: Runs both legs (top 15 each), fuses by RRF (`1/(60+rank)`), and returns top `k` (`default=5`) `langchain_core.documents.Document` objects. If `pgvector` is unconfigured or unavailable (e.g., offline unit tests without Postgres), cleanly degrades to the BM25 leg and logs a warning without crashing.

---

## 6. Authentication, `PostgresSaver` Checkpointer & Frontend Changes

### 6.1 Mandatory Authentication & Endpoint Contracts
| Endpoint | Auth Requirement | Behavior |
|---|---|---|
| `GET /hus/config` | Public (or authenticated) | Returns `majors`, `release_id`, `release_sha256`, `format`, `source_state`. **Removes** `llm_rewrite_available`. |
| `GET /hus/questions` | Public (or authenticated) | Unchanged (returns suggested questions catalog for major/version). |
| `GET/HEAD /hus/sources/{source_id}` | Public (or authenticated) | Unchanged (hash-bound PDF/DOCX streaming). |
| `POST /hus/chat` | **Required (`require_account` + CSRF + `portal_boundary` Origin)** | Resolves `account_id` from session cookie, constructs `thread_id = f"hus:{account_id}:{request.major}"`, invokes compiled LangGraph with `config={"configurable": {"thread_id": thread_id}}`. Returns `HUSChatReply`. Automatically persists user + assistant turn inside `PostgresSaver`. |
| `POST /hus/retrieve` | **Required (`require_account`)** | **Zero chat-LLM calls.** Runs scoped **Hybrid Retrieval (Cosine `pgvector` 1024d + Vietnamese BM25 fused via RRF `k=60`)** over allowed datasets (`f1`, and `f3` if `allow_generated_reference=True`, or the explicit `request.dataset`) plus deterministic F2 course/program lookup (`course_aliases.py` + `f2_lookup.py`), returning `HUSRetrievalBundle` (`intent_source` updated to `"explicit" | "hybrid" | "none"`). |
| `GET /hus/chat/history?major=...` | **Required (`require_account`)** | Reads `graph.get_state({"configurable": {"thread_id": f"hus:{account_id}:{major}"}})`, extracts `state.values["messages"]`, and serializes into `HUSChatHistoryResponse` (`role`, `reply`, `citations`, `generation_mode`, `timestamp`). |
| `DELETE /hus/chat/history` | **Required (`require_account` + CSRF + `portal_boundary` Origin)** | If `major` is provided: calls `checkpointer.delete_thread(f"hus:{account_id}:{major}")`. If `major` is omitted: deletes all 4 major threads for `account_id`. |
| `POST /hus/chat/history` | **Removed** | Deleted completely because `POST /hus/chat` persists turns atomically via `PostgresSaver` (eliminates dual-write & client/server drift). |

### 6.2 `PostgresSaver` Lifecycle & Offline Test Support
- **Production / Postgres runtime:** FastAPI lifespan initializes a `psycopg_pool.ConnectionPool` (using `HUS_DATABASE_URL` or `DATABASE_URL` converted to standard `postgresql://`), constructs `PostgresSaver(pool)`, calls `checkpointer.setup()` once on startup to ensure LangGraph checkpoint tables exist, and closes the pool cleanly on shutdown.
- **Offline / Unit Tests:** `app/services/hus_service.py` accepts injectable `checkpointer` (defaulting to `MemorySaver` when `STORAGE_BACKEND=json` or in test app fixtures), `chat_model`, and `vector_store` so offline tests run in milliseconds with zero network or Postgres dependency.

### 6.3 Frontend Updates (`app/static/index.html`, `app/static/hus-lookup.js`, `app/static/hus-lookup.css`)
1. **Remove Gemini checkbox completely:** Delete `<label class="lookup-rewrite-label">`, `<input id="lookup-rewrite">`, `<span id="lookup-rewrite-label">` in `app/static/index.html` and all `rewrite`/`rewriteLabel`/`allow_llm_rewrite` references in `app/static/hus-lookup.js`.
2. **Enforce login UX in Lookup tab:** If the user is not authenticated (`!activeAccountId`), disable the chat input/send button and display a clear inline prompt asking the user to sign in before using HUS lookup (and if `/hus/chat` returns `401`, show a sign-in required message).
3. **Send auth credentials + CSRF on `/hus/chat`:** Update `fetch('/hus/chat', ...)` in `hus-lookup.js` to include `credentials: 'same-origin'` and `'X-CSRF-Token': window.systemAuth?.csrf || ''`.
4. **Remove client-side `POST /hus/chat/history` and `localStorage` guest history:**
   - Remove `POST /hus/chat/history` calls in `recordTurn()` (backend `PostgresSaver` now saves every turn during `POST /hus/chat`).
   - Keep `GET /hus/chat/history?major=...` on tab load / major switch / account switch and `DELETE /hus/chat/history?major=...` on **"+ Đoạn chat mới"**.
   - Keep client-side `isFollowUpCourseQuery` optional/lightweight or remove duplicate pronoun regex once backend multi-turn `llm_router_node` handles follow-ups naturally from `PostgresSaver` `messages` *(builder can simplify `hus-lookup.js` to rely on server-side `PostgresSaver` memory for follow-ups while keeping `course_code` field supported for catalog question clicks)*.

---

## 7. Complete Cleanup & Modification Manifest (Zero Dead Code)

### 7.1 Files to DELETE Cleanly

**Old Runtime / Routing / Vector / LLM / History Modules in `app/hus/` (16 files):**
1. `app/hus/chat.py` *(replaced by `app/hus/graph/workflow.py` + thin schema export)*
2. `app/hus/answering.py` *(replaced by `app/hus/graph/nodes.py` + `app/hus/f2_lookup.py`)*
3. `app/hus/llm_answerer.py` *(replaced by `app/hus/graph/llm.py`)*
4. `app/hus/semantic_routing.py` *(replaced by `llm_router_node`)*
5. `app/hus/question_routing.py` *(replaced by `llm_router_node` + small `app/hus/text_utils.py` helper for `_tokens` / `requested_text`)*
6. `app/hus/answer_support.py` *(replaced by `grade_documents_node`)*
7. `app/hus/chat_history_repository.py` *(replaced by `PostgresSaver`)*
8. `app/hus/hybrid_retrieval.py` *(replaced by `app/hus/graph/retriever.py`)*
9. `app/hus/vector_query.py` *(replaced by `app/hus/graph/vector_store.py`)*
10. `app/hus/vector_runtime.py` *(replaced by `PGVector` + `GoogleGenerativeAIEmbeddings`)*
11. `app/hus/vector_index.py` *(legacy Chroma/E5 builder)*
12. `app/hus/vector_contract.py` *(legacy E5 contract)*
13. `app/hus/embedding.py` *(legacy LocalE5Encoder)*
14. `app/hus/passages.py` *(legacy E5 passage slicer)*
15. `app/hus/passage_tokenizer.py` *(legacy E5 tokenizer)*
16. `app/hus/retrieval_config.py` *(replaced by unified settings in `app/config.py`)*

**Obsolete Benchmark / Legacy Vector / Standalone Scripts in `tools/` & Packaging (~13 files + 1 directory):**
1. `tools/build_hus_vector_index.py`
2. `tools/prepare_hus_passages.py`
3. `tools/prepare_hus_vector_contract.py`
4. `tools/compare_hus_hybrid.py`
5. `tools/evaluate_hus_hybrid.py`
6. `tools/evaluate_hus_chatbot.py`
7. `tools/evaluate_hus_diagnostic.py`
8. `tools/evaluate_hus_rag.py`
9. `tools/hus_rag_metrics_v3.py`
10. `tools/run_final_holdout_a7.py`
11. `tools/verify_hus_e2e.py` *(legacy unauthenticated standalone HUS server script — retired along with standalone auth-free HUS mode)*
12. `tools/hus_encoder_benchmark/` (entire directory: `run.py`, `runtime.py`, etc.)
13. `requirements-rag.txt` *(retired standalone auth-free HUS packaging; HUS RAG now runs exclusively inside the authenticated main FastAPI app using `requirements.txt`)*
*(Verify via repo-wide import scan during implementation that no remaining tool/CI script imports any deleted module. Update `tools/inspect_hus_topk.py` to call the zero-LLM hybrid retriever / `HUSRAGRuntime` directly.)*

**Obsolete Tests in `tests/hus/` (~16 files replaced by new LangGraph test suite):**
- Legacy vector/E5/Chroma/passage tests: `test_embedding.py`, `test_encoder_benchmark.py`, `test_hybrid_comparison.py`, `test_hybrid_evaluation.py`, `test_hybrid_retrieval.py`, `test_passage_artifact.py`, `test_passage_tokenizer.py`, `test_passages.py`, `test_retrieval_configuration.py`, `test_vector_index_build.py`, `test_vector_index_contract.py`, `test_vector_query.py`, `test_vector_runtime.py`.
- Legacy rule-only routing/support tests: `test_semantic_routing.py`, `test_routing_and_language.py`, `test_evidence_support_and_guards.py`, `test_phase2_topk_and_routing.py`, `test_answering.py` *(replaced by targeted LangGraph workflow, guardrail, F2 lookup, corrective RAG, pgvector, and PostgresSaver tests)*.

### 7.2 New Files to CREATE
1. `app/hus/text_utils.py` — Minimal Vietnamese text normalization (`_tokens`, `COURSE_CODE`, `requested_text`) shared cleanly by `retrieval.py`, `course_aliases.py`, `program_catalog.py`, and `graph/`.
2. `app/hus/f2_lookup.py` — Pure deterministic F2 lookup & formatting (extracted cleanly from `answering.py`: `lookup_f2_course`, `lookup_f2_program`, `prerequisite_status`, `dependent_courses`).
3. `app/hus/graph/__init__.py`
4. `app/hus/graph/state.py` — `HUSRAGState` TypedDict & message-trimming helper.
5. `app/hus/graph/schemas.py` — `RouteDecision`, `GradeDecision`, `RewrittenQuery` structured-output models.
6. `app/hus/graph/llm.py` — `build_chat_model()`, `build_embeddings()` (`1024d`), prompt templates, API key redaction.
7. `app/hus/graph/vector_store.py` — `PGVector` (`langchain-postgres`) setup, metadata filtering, canonical chunk resolution, and idempotent release sync helper.
8. `app/hus/graph/retriever.py` — `HUSBM25Retriever(BaseRetriever)`, `HUSPGVectorRetriever(BaseRetriever)`, `HUSHybridRetriever(BaseRetriever)` with RRF fusion.
9. `app/hus/graph/nodes.py` — All 7 graph nodes (`input_guard`, `llm_router`, `f2_lookup`, `hybrid_retrieve`, `grade_documents`, `rewrite_query`, `generate_answer`, `finalize_citations`).
10. `app/hus/graph/workflow.py` — `build_hus_rag_graph(runtime, checkpointer)` compiling `StateGraph(HUSRAGState)` + helper functions `invoke_chat(...)`, `get_thread_history(...)`, `clear_thread_history(...)`.
11. `tools/index_hus_pgvector.py` — CLI to index/refresh F1 & F3 chunks from `CURRENT.json` into `pgvector` (`1024d` Gemini embeddings).
12. New focused test modules:
    - `tests/hus/test_rag_graph.py` (full LangGraph unit & Corrective RAG loop tests using `GenericFakeChatModel` + `MemorySaver` + `FakeEmbeddings(size=1024)`)
    - `tests/hus/test_f2_lookup.py` (deterministic F2 course/program/prereq/catalog tests)
    - `tests/hus/test_pgvector_and_checkpointer.py` (`@pytest.mark.hus_postgres` integration tests verifying real `pgvector` 1024d round-trip + real `PostgresSaver` persistence, account isolation & `delete_thread`)

### 7.3 Existing Files to MODIFY
- `app/hus/router.py` — Require `require_account` on `/hus/chat` and `/hus/retrieve`; wire `/hus/chat`, `GET /hus/chat/history`, `DELETE /hus/chat/history` to LangGraph + `PostgresSaver`; delete `POST /hus/chat/history`; remove `llm_rewrite_available` from `/hus/config`.
- `app/api/hus.py` — Export updated runtime dependency symbols cleanly.
- `app/services/hus_service.py` — Construct/cache `HUSRAGRuntime` (canonical `HUSRAGData`, `CitationResolver`, `HUSHybridRetriever`, `PostgresSaver` or `MemorySaver`, compiled LangGraph).
- `app/main.py` — Hook `PostgresSaver` connection pool init/teardown into FastAPI lifespan, and extend `portal_boundary` Origin validation to mutating `/hus/` endpoints (`POST /hus/chat`, `DELETE /hus/chat/history`) alongside `/auth/`, `/me/`, and `/admin/` (our security call).
- `app/config.py` — Add `hus_embedding_model` (default `models/gemini-embedding-001`), `hus_embedding_dimensions` (default `1024`), `hus_pgvector_collection` (default `hus_rag_chunks_1024`).
- `app/schemas/hus.py` — Remove `allow_llm_rewrite` from `HUSQuestion`, remove `_retrieved_hits`/`_retrieved_dataset` `PrivateAttr` from `HUSAnswer`, remove `HUSChatHistoryAppend`, update `HUSRetrievalBundle.intent_source` to `Literal["explicit", "hybrid", "none"]`, remove legacy `passed_support_gate` from `HUSRetrievedChunk`, and define `HUSChatReply` (moved from deleted `chat.py`).
- `app/hus/retrieval.py`, `app/hus/course_aliases.py`, `app/hus/program_catalog.py` — Update imports from deleted `question_routing.py` to `app/hus/text_utils.py`.
- `app/static/index.html`, `app/static/hus-lookup.js`, `app/static/hus-lookup.css` — Remove Gemini checkbox, enforce login prompt when unauthenticated, send CSRF + credentials on `/hus/chat`, remove `POST /hus/chat/history` client writes.
- `database/docker-compose.yml`, `docker-compose.yml`, & `.github/workflows/checks.yml` — Switch Postgres image from `postgres:16-alpine` to **`pgvector/pgvector:pg16-alpine`** across the active `ai07` HUS DB (`database/docker-compose.yml`), root `docker-compose.yml`, and CI jobs (`postgres`, `hus_postgres`, `admin_console`) to stay binary/collation compatible with existing local Alpine volumes; update `rag_demo` job tests.
- `requirements.txt`, `requirements-lock.txt`, `pyproject.toml` — Add LangGraph/LangChain/pgvector/`psycopg[binary,pool]` dependencies; clean deleted paths from `[tool.ruff.lint.per-file-ignores]`.
- Retained tests to update: `tests/hus/conftest.py`, `tests/hus/test_chat_history.py`, `tests/hus/test_history_authorization.py`, `tests/hus/test_chat_scope.py` (keep isolation from `app.recommendation`, allow `app.auth` for mandatory login), `tests/hus/test_llm_answering.py`, `tests/hus/test_grounded_citations_and_schema.py`, `tests/hus/test_workspace_llm_integration.py`, `tests/hus/test_block_diagnostics.py`, `tests/integrations/test_rag_merge_boundaries.py` (reflect `/hus/` auth + `portal_boundary` Origin check + zero-LLM `/hus/retrieve`), `tests/frontend/test_follow_up_ui.py`, `tests/frontend/test_lookup_persistence.py`.

### 7.4 Existing Files KEPT UNTOUCHED
- Offline corpus/crawler/extractor suite: `app/hus/corpus.py`, `app/hus/crawler.py`, `app/hus/pipeline.py`, `app/hus/allowlist.py`, `app/hus/state.py`, `app/hus/storage.py`, `app/hus/urls.py`, `app/hus/cleaning.py`, `app/hus/metadata.py`, `app/hus/models.py`, `app/hus/provenance.py`, `app/hus/quality.py`, `app/hus/quality_models.py`, `app/hus/review.py`, `app/hus/f1_corpus.py`, `app/hus/f1_markdown_review.py`, `app/hus/f3_detail.py`, `app/hus/f3_reference.py`, `app/hus/f3_runtime_release.py`, `app/hus/scope_audit.py`, `app/hus/index.py`, `app/hus/data_release.py`, `app/hus/release_text.py`, `app/hus/release_validation.py`, `app/hus/extractors/*`, and `tools/prepare_hus_corpus.py` (+ `tests/hus/test_corpus.py`, `test_quality.py`, `test_review_gate.py`, `test_applicability.py`, `test_f3_runtime_api.py`, `test_f3_runtime_release.py`).
- Canonical data & citation verification core: `app/hus/rag_loader.py`, `app/hus/portable_adapter.py`, `app/hus/citations.py`, `app/hus/citation_assets.py`, `app/hus/source_response.py`, `app/hus/question_catalog.py`, `app/hus/diagnostics.py`.

---

## 8. Dependencies & Infrastructure Changes

Add to `requirements.txt` (locked in `requirements-lock.txt`; retire `requirements-rag.txt`):
- `langgraph`
- `langgraph-checkpoint-postgres`
- `langchain-core`
- `langchain-google-genai`
- `langchain-postgres`
- `psycopg[binary,pool]` *(v3 driver required by `langgraph-checkpoint-postgres` and `langchain-postgres`; coexists cleanly with existing `psycopg2-binary` used by SQLAlchemy models)*

Database image change:
- `database/docker-compose.yml` (active `se_hus_db` / `ai07` DB on port `5433`): `postgres:16-alpine` → **`pgvector/pgvector:pg16-alpine`**
- `docker-compose.yml` (legacy `se_recommender_db` on port `5432`): `postgres:16-alpine` → **`pgvector/pgvector:pg16-alpine`**
- `.github/workflows/checks.yml`: `postgres:16-alpine` → **`pgvector/pgvector:pg16-alpine`** in `postgres`, `hus_postgres`, and `admin_console`.
- Using `pg16-alpine` preserves musl libc binary/collation compatibility with existing local Docker volumes (`se_hus_pgdata` / `se_recommender_pgdata`) so developers do not need to wipe local databases.
- Ensure `CREATE EXTENSION IF NOT EXISTS vector;` runs automatically during `PGVector` / index initialization (and/or Alembic migration in `database/`).

---

## 9. Verification & Acceptance Criteria

1. **Zero dead code check:** `ruff check .` passes with 0 errors; repo-wide import scan confirms zero remaining references to any deleted module or `allow_llm_rewrite` / `lookup-rewrite`.
2. **Offline CI (`pytest -m "not postgres and not hus_postgres and not full_catalog_acceptance"`):** 100% pass using `MemorySaver` + `GenericFakeChatModel` + `FakeEmbeddings(size=1024)` (covering LLM Router, F2 deterministic lookup, F3 opt-in gating, Corrective RAG Grade → Rewrite → Retry loop bounded at 1 rewrite, citation verification, auth `401` enforcement, and `prepare_hus_corpus build/verify`).
3. **PostgreSQL + `pgvector` + `PostgresSaver` CI (`hus_postgres`):** 100% pass against real `pgvector/pgvector:pg16`:
   - Indexes synthetic/canonical F1 & F3 chunks at `1024d` into `PGVector`, executes filtered similarity search + RRF hybrid fusion.
   - Persists multi-turn conversations in `PostgresSaver`, verifies cross-account isolation (`User A` vs `User B`), verifies follow-up resolution across turns, and verifies `DELETE /hus/chat/history` removes thread state cleanly.
4. **Frontend Playwright (`rag_demo`):** `node --test tests/frontend/chat.test.cjs` + Playwright tests pass (no Gemini checkbox in DOM, unauthenticated prompt shown when logged out, follow-up works via backend checkpointer, F5 reload restores from `GET /hus/chat/history`, "+ Đoạn chat mới" clears thread, account switch isolates histories).
5. **Live Gemini End-to-End Smoke Test:** Verified against live Gemini API + local `pgvector/pgvector:pg16` (1024d Gemini embeddings + F1, F2, F3, multi-turn follow-up, Corrective RAG rewrite, and PDF SHA-256 citation links).
6. **All 5 GitHub Actions CI jobs green:** `offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`.

---

## 10. Explicit Decisions Left to the Builder

The builder may decide the following implementation details without coming back to the user:
- Exact internal prompt phrasing for `llm_router_node`, `grade_documents_node`, `rewrite_query_node`, and `generate_answer_node` (so long as Vietnamese academic style, answer-first formatting, F2 numerical fidelity, and `[1]` inline citations are preserved).
- Whether `CREATE EXTENSION IF NOT EXISTS vector` is executed inside `PGVector` initialization, an Alembic migration, or both (both idempotent is preferred).
- Exact structure of test fixtures/fakes for `GenericFakeChatModel` and `FakeEmbeddings(size=1024)`.
- Whether `hus-lookup.js` retains `isFollowUpCourseQuery` or removes it entirely in favor of server-side `PostgresSaver` multi-turn resolution (provided follow-up Playwright tests pass cleanly).

### Defaults Chosen by Designer (For User Review)
- **PostgreSQL Alpine `pgvector` image (`pgvector/pgvector:pg16-alpine`):** Selected for both `database/docker-compose.yml` (`ai07` primary DB), root `docker-compose.yml`, and CI to keep binary/collation compatibility with existing `postgres:16-alpine` local volumes without requiring volume recreation.
- **Standalone HUS retirement & `portal_boundary` hardening:** Since `/hus/chat` and `/hus/chat/history` now require authentication, standalone auth-free packaging (`requirements-rag.txt`, `tools/verify_hus_e2e.py`) is retired, `test_chat_scope.py` keeps `app.recommendation` isolation while permitting `app.auth`, and `app/main.py` extends `portal_boundary` Origin checks to mutating `/hus/` routes.
- **Batched document grading:** `grade_documents_node` grades all top-5 retrieved documents in a single structured-output LLM call (rather than 5 separate calls) to cut latency and API quota usage.
- **Max 1 Corrective RAG rewrite:** Bounded at `rewrite_count < 1` (at most 2 retrieval passes per user question) to prevent runaway latency.
- **History window:** Persist up to `100` messages per `(account_id, major)` thread in `PostgresSaver`; feed the last `6` messages (3 turns) into router/generation prompts.
- **Missing API key behavior:** Return HTTP `503` on `/hus/chat` when live `GEMINI_API_KEY` is missing (while unit tests inject `GenericFakeChatModel`); if a live LLM call fails *after* F2 facts or graded chunks are already retrieved, degrade gracefully to an extractive summary with verified citations.
- **Connection string bridging:** Normalize `postgresql+psycopg2://` → `postgresql://` / `postgresql+psycopg://` internally for `PostgresSaver` and `PGVector` so existing SQLAlchemy `psycopg2` code and env vars (`HUS_DATABASE_URL` / `DATABASE_URL`) keep working unchanged.
