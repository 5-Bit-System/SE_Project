# HUS RAG Simplification (Remove Corrective RAG Loop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the `grade_documents` + `rewrite_query` Corrective RAG loop from `app/hus/graph/` so F1/F3 retrieval flows directly from `hybrid_retrieve` to `generate_answer` (or `no_information` when empty), and update the 6 dependent test files.

**Architecture:** `StateGraph(HUSRAGState)` keeps `input_guard`, `llm_router` (history-aware `standalone_query`), `f2_lookup`, `hybrid_retrieve`, `generate_answer`, and `finalize_citations`, deleting `grade_documents`, `rewrite_query`, `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT`, `MAX_REWRITES`, and `graded_docs`/`grade_reason`/`rewrite_count`. `_build_citations_and_context`, `_extractive_reply`, and `finalize_citations` read `retrieved_docs` directly.

**Tech Stack:** Python 3.12, LangGraph (`StateGraph`), LangChain (`ChatPromptTemplate`), Pydantic v2, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-10-hus-rag-simplify-design.md`

## Global Constraints

- Do not alter `pgvector` 1024d indexing, `HUSHybridRetriever` (PGVector + BM25 RRF `k=60`, `top_k=5`), `PostgresSaver`, `f2_lookup`, `llm_router` (`standalone_query`), `ANSWER_PROMPT`, `_validate_generated_reply`, `retrieve_hybrid_bundle`, `app/schemas/hus.py`, or the React frontend.
- Preserve `'evidence_rejected'` in `app/schemas/hus.py` and `app/static/hus-rag-demo.js`.
- Non-empty `retrieved_docs` always routes to `generate_answer` (`status="answered"` with retrieved citations; Hướng A).
- Empty `retrieved_docs` routes to `no_information` (`status="no_information"`, `diagnostic={"code": "retrieval_empty"}`, `citations=[]`).
- Delete all dead Corrective RAG code (`grade_documents`, `rewrite_query`, `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT`, `MAX_REWRITES`, `graded_docs`, `grade_reason`, `rewrite_count`).

## Review Focus

- **Empty F1/F3 retrieval after field broadening:** When `hybrid_retrieve` returns `[]` even after clearing `scoped_field`, `_after_retrieve` routes to `no_information` returning `status="no_information"`, `diagnostic={"code": "retrieval_empty"}`, `citations=[]`.
- **Offline / `chat_model=None` extractive path:** When `retrieved_docs` is non-empty and `chat_model is None` (or `chat_model.invoke` raises), `generate_answer` falls back to `_extractive_reply`, which must read `retrieved_docs[:3]` and populate citations.
- **Ephemeral state cleanup across turns:** `finalize_citations` and `no_information` must clear `retrieved_docs` so stale chunks never leak into the next turn's checkpointer snapshot.
- **Multi-turn `standalone_query` in `llm_router`:** Removing `rewrite_query` must not affect `ROUTER_PROMPT`'s `{history}` pronoun resolution or `RouteDecision.standalone_query`.
- **F2 direct & LLM-formatted paths:** Fast-path F2 (0-LLM) and `f2_lookup -> generate_answer` must remain completely unaffected.

---

### Task 1: Remove Corrective RAG symbols and rewire `app/hus/graph/`

**Files:**
- Modify: `app/hus/graph/state.py:11-46`
- Modify: `app/hus/graph/schemas.py:1-68`
- Modify: `app/hus/graph/llm.py:130-165`
- Modify: `app/hus/graph/nodes.py:1-40,224-227,354-360,733-820,934-987,1051-1070`
- Modify: `app/hus/graph/workflow.py:17,44-115`

**Interfaces:**
- Consumes: Existing `HUSHybridRetriever`, `ROUTER_PROMPT`, `ANSWER_PROMPT`, `RouteDecision`, `HUSGraphNodes.input_guard`, `llm_router`, `f2_lookup`, `hybrid_retrieve`, `generate_answer`, `finalize_citations`, `no_information`, `blocked_or_clarify`.
- Produces:
  - `HUSRAGState` without `graded_docs`, `grade_reason`, `rewrite_count` (and no `MAX_REWRITES` in `app/hus/graph/state.py`).
  - `app/hus/graph/schemas.py` exporting only `RouteType` and `RouteDecision`.
  - `app/hus/graph/llm.py` exporting `ROUTER_PROMPT` and `ANSWER_PROMPT` (no `GRADER_PROMPT` / `REWRITER_PROMPT`).
  - `HUSGraphNodes` reading `state.get("retrieved_docs")` in `_build_citations_and_context`, `_extractive_reply`, and `finalize_citations`; `no_information` always emitting `diagnostic={"code": "retrieval_empty"}`.
  - `build_hus_rag_graph` routing `hybrid_retrieve` via `_after_retrieve(state)` to `"generate_answer"` if `state.get("retrieved_docs")` else `"no_information"`.

- [ ] **Step 1: Update tests first (TDD red phase) or run baseline check**

First write the updated expectations in `tests/hus/test_rag_graph.py` (see Task 2) OR run `pytest -q tests/hus/test_rag_graph.py tests/hus/test_graph_nodes.py tests/hus/test_graph_llm.py tests/hus/test_block_diagnostics.py tests/hus/test_router_langgraph.py` after updating test files in Task 2 to confirm expected failures before editing `app/hus/graph/` — wait: because deleting symbols breaks imports in Task 2's test files simultaneously, edit Task 2 tests first to assert the simplified linear flow (`retrieved_docs`, no `GradeDecision`/`RewrittenQuery`), run `pytest` to confirm FAIL (`ImportError` / graph still calls `GradeDecision`), then apply Task 1 edits to `app/hus/graph/` and verify PASS.

- [ ] **Step 2: Clean `app/hus/graph/state.py`, `schemas.py`, and `llm.py`**
  - In `app/hus/graph/state.py`: remove `MAX_REWRITES = 1` and remove `graded_docs`, `grade_reason`, `rewrite_count` from `HUSRAGState`.
  - In `app/hus/graph/schemas.py`: remove `GradeDecision` and `RewrittenQuery` (update module docstring).
  - In `app/hus/graph/llm.py`: remove `GRADER_PROMPT` and `REWRITER_PROMPT`.

- [ ] **Step 3: Clean `app/hus/graph/nodes.py`**
  - Remove imports `GRADER_PROMPT`, `REWRITER_PROMPT`, `GradeDecision`, `RewrittenQuery`.
  - In `_clear_ephemeral()` and `input_guard`: remove `graded_docs`, `grade_reason`, `rewrite_count`.
  - Delete `HUSGraphNodes.grade_documents` and `HUSGraphNodes.rewrite_query`.
  - In `no_information`: always set `code = "retrieval_empty"` and `reply = "Chưa tìm thấy đoạn dữ liệu phù hợp trong phạm vi ngành/phiên bản đã chọn."`.
  - Replace `state.get("graded_docs")` with `state.get("retrieved_docs")` in `_build_citations_and_context`, `_extractive_reply`, and `finalize_citations`.

- [ ] **Step 4: Rewire `build_hus_rag_graph` in `app/hus/graph/workflow.py`**
  - Remove `MAX_REWRITES` import.
  - Remove `builder.add_node("grade_documents", ...)` and `builder.add_node("rewrite_query", ...)`.
  - Replace `hybrid_retrieve -> grade_documents` + `_after_grade` + `rewrite_query -> hybrid_retrieve` with:
    - `def _after_retrieve(state: HUSRAGState) -> str: return "generate_answer" if state.get("retrieved_docs") else "no_information"`
    - `builder.add_conditional_edges("hybrid_retrieve", _after_retrieve, ["generate_answer", "no_information"])`

- [ ] **Step 5: Verify `app/hus/graph/` compiles and has zero stale references**
  - Run: `git grep -n "grade_documents\|rewrite_query\|MAX_REWRITES\|REWRITER_PROMPT\|GRADER_PROMPT\|GradeDecision\|RewrittenQuery\|graded_docs\|grade_reason\|rewrite_count" app/ tests/ tools/`
  - Expected: zero matches.

---

### Task 2: Update the 6 `tests/hus/` test files for the linear flow

**Files:**
- Modify: `tests/hus/conftest.py:17-36`
- Modify: `tests/hus/test_router_langgraph.py:16-32`
- Modify: `tests/hus/test_graph_llm.py:14-25,107-112`
- Modify: `tests/hus/test_graph_nodes.py:1,14,23-45,84-92,150-216,296`
- Modify: `tests/hus/test_rag_graph.py:1,14,28-52,132-180,220-232`
- Modify: `tests/hus/test_block_diagnostics.py:13,56-75`

**Interfaces:**
- Consumes: Simplified `HUSRAGState`, `RouteDecision`, `ROUTER_PROMPT`, `ANSWER_PROMPT`, `HUSGraphNodes`, and `build_hus_rag_graph` from Task 1.
- Produces: Clean test doubles (`_ScriptedModel`, `_ScriptedLLM`, `FakeHUSChatModel`, `_FakeModel`) with only `RouteDecision` + `invoke()`, plus tests pinning all 5 Review Focus cases.

- [ ] **Step 1: Remove `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT` from test doubles & prompt tests**
  - `tests/hus/conftest.py`: drop `GradeDecision`, `RewrittenQuery` import and branches in `FakeHUSChatModel.with_structured_output`.
  - `tests/hus/test_router_langgraph.py`: drop `GradeDecision` import and branch in `_FakeModel.with_structured_output`.
  - `tests/hus/test_graph_llm.py`: drop `GRADER_PROMPT`, `REWRITER_PROMPT`, `GradeDecision`, `RewrittenQuery` assertions in `test_structured_schemas_and_prompt_templates`.

- [ ] **Step 2: Update `tests/hus/test_graph_nodes.py`**
  - Remove `GradeDecision`, `RewrittenQuery` from `_ScriptedModel` and imports.
  - In `test_input_guard_resets_ephemeral_handles_basic_chat_and_scope_conflict`: remove `rewrite_count` key/assertion; keep `retrieved_docs` reset check.
  - Replace `test_grade_rewrite_and_finalize_citations_clean_ephemeral` with `test_generate_answer_and_finalize_citations_clean_ephemeral` passing `"retrieved_docs": [doc]`, asserting `generate_answer` produces `generation_mode == "grounded_llm"` and `finalize_citations` clears `retrieved_docs == []` and `structured_facts == {}`.
  - Update `"graded_docs"` -> `"retrieved_docs"` in `test_generate_answer_extracts_list_content_blocks` and `test_generate_answer_separates_f1_prose_from_f2_course_format`.
  - Add/verify offline extractive test case: when `chat_model=None` and `retrieved_docs=[doc]`, `generate_answer` returns `generation_mode == "extractive"` with `citations`.

- [ ] **Step 3: Update `tests/hus/test_rag_graph.py` & `tests/hus/test_block_diagnostics.py`**
  - In `tests/hus/test_rag_graph.py`:
    - Remove `grades`/`rewrites` from `_ScriptedLLM`.
    - Replace `test_corrective_rag_rewrites_once_and_succeeds` with `test_f1_retrieves_and_generates_directly_without_grading_or_rewrite`: invoke `"Học KHDL ra trường làm gì?"`, assert `res.generation_mode == "grounded_llm"`, `llm.calls == ["RouteDecision", "generate"]`, and `res.hus_answer.citations`.
    - Replace `test_corrective_rag_stops_after_one_rewrite` with `test_empty_retrieval_routes_directly_to_no_information`: mock `HUSHybridRetriever.invoke` returning `[]` for `"Giới thiệu KHDL"`, assert `llm.calls == ["RouteDecision"]`, `res.hus_answer.status == "no_information"`, `res.hus_answer.diagnostic.code == "retrieval_empty"`, and `res.hus_answer.citations == []`.
    - Update `test_ephemeral_state_resets_between_turns_and_isolates_threads`: drop `grades=[...]` argument.
  - In `tests/hus/test_block_diagnostics.py`:
    - Remove `GradeDecision`, `RewrittenQuery` import.
    - Replace `test_evidence_rejected_diagnostic_after_corrective_rag_exhausted` with `test_retrieval_empty_diagnostic_when_hybrid_retrieve_returns_empty` (monkeypatching `HUSHybridRetriever.invoke` to return `[]`, asserting `ans.status == "no_information"` and `ans.diagnostic.code == "retrieval_empty"`).

- [ ] **Step 4: Run focused lint and test verification**
  - Run: `ruff check app/hus tests/hus`
  - Run: `pytest -q tests/hus/test_rag_graph.py tests/hus/test_graph_nodes.py tests/hus/test_graph_llm.py tests/hus/test_block_diagnostics.py tests/hus/test_router_langgraph.py`
  - Expected: `All checks passed!` and 100% pytest pass.

- [ ] **Step 5: Run full offline HUS verification & commit**
  - Run: `pytest -q tests/hus -m "not hus_postgres and not ui"`
  - Run: `python -X utf8 -m tools.run_hus_rag --check`
  - Commit spec + implementation cleanly (only if user requests commit/push).
