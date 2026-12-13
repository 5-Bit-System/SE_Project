# HUS RAG Beta Feedback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Address the reproduced HUS beta defects BL-002–BL-005 in #239, linked to #237 and PR #238.

**Architecture:** Keep the linear graph and add only narrowly scoped deterministic decisions. Reuse the scoped F2 renderer and existing checkpoint isolation. Fix page-marker leakage where retrieved text is prepared, rather than hiding arbitrary HTML in a browser-only patch.

**Tech Stack:** Python, LangGraph, pytest, JavaScript, Node test runner, Playwright, pgvector/PostgresSaver.

**Spec:** [Beta feedback design](../specs/2026-12-10-hus-rag-beta-feedback-design.md)

## Global Constraints

- Baseline `5830fb1`; pinned v4 corpus, `computer_science`, `QD3568-2023` for reproductions. No raw screenshots, credentials, or student identifiers in Git.
- Exclude BL-001. Preserve the explicit request contract, F3 opt-in, citation provenance, and the existing thread isolation. No retrieval loops, new history store, or TTL.
- Commit tests and fixes together after RED → GREEN. Split only where each commit is independently reviewable and green; do not push deliberately red commits.

## Review Focus

- BL-005: scoped title alias vs schedule/assessment phrasing; no-consent and provider failure.
- BL-003: blank versus explicit no-prerequisite source; multiple-course conflict must still be diagnosed.
- BL-004: expired window, unrelated/ambiguous target, and account/conversation/edition changes.
- BL-002: source markers disappear from F1 and F3 prose while source-page citation metadata and normal Markdown remain intact.
- BL-002 LaTeX: check an actual formula independently; plain text screenshots do not establish a math defect.

### 1. BL-005 — route scoped content questions to F3

- [ ] RED in [graph integration tests](../../../tests/hus/test_rag_graph.py): assert the exact `giải tích 3 học như thế nào` query answers MAT2503 on F3 with consent; without consent assert `permission_required`. Add a scripted router that returns F2 and a provider-failure fallback; assert the scoped wording is handled consistently. Controls: actual credit query remains F2; scheduling and official assessment retain current guards.
- [ ] GREEN in [node routing](../../../app/hus/graph/nodes.py): resolve title to the unique scoped code and prioritize narrow content wording for auto requests after hard scope exclusions; run it through the existing F3 validation, never a direct guard bypass. Keep explicit dataset/field unchanged. Reuse `fallback_route_decision` and existing normalization; do not add a model call.
- [ ] Run `pytest -q tests/hus/test_rag_graph.py tests/hus/test_graph_nodes.py tests/hus/test_router_langgraph.py`. Commit `fix(hus-rag): route scoped course content to F3 (#239)`.

### 2. BL-003 — answer credits and prerequisite for the same course

- [ ] RED in [graph integration tests](../../../tests/hus/test_rag_graph.py): exact beta query and equivalent with explicit `MAT2400`; assert credits 5, `prerequisite_status == "unknown"`, both facts are visible and citations match the scoped record. Add an explicit no-prerequisite control, reversed clause order, and a different requested course per clause; preserve diagnostics for unsupported pairs.
- [ ] GREEN in [node routing](../../../app/hus/graph/nodes.py) and [F2 rendering](../../../app/hus/f2_lookup.py): detect only the verified two-field pair after resolving subject, use the existing credit and prerequisite rendering and deduplicate citations. Preserve single-field response shape; keep exact answer deterministic. Change the old unsupported-multifield fixture in [chat contracts UI tests](../../../tests/hus/test_chat_contracts_ui.py) to an unsupported pair only if its current input becomes supported; add a separate browser assertion for the supported pair.
- [ ] Run `pytest -q tests/hus/test_rag_graph.py tests/hus/test_block_diagnostics.py tests/hus/test_chat_contracts_ui.py`. Commit `fix(hus-rag): answer credits and prerequisites together (#239)`.

### 3. BL-004 — resolve a bounded course follow-up

- [ ] RED in [graph integration tests](../../../tests/hus/test_rag_graph.py): run `Đại số tuyến tính có mấy tín chỉ?` then `môn tiên quyết là gì`; assert MAT2400 and the correct unknown state offline. Add plain and pronoun wording, six-message boundary, two different explicit courses, changing major/version, different conversation/account, and no prior target. With an expired or ambiguous target, assert clarification, not program credits or a random course. Exercise clear-history and a persisted checkpoint in the existing PostgreSQL suite.
- [ ] GREEN in [graph state](../../../app/hus/graph/state.py), [node handlers](../../../app/hus/graph/nodes.py) and, if needed, [workflow](../../../app/hus/graph/workflow.py): retain a validated course code with the curriculum edition and a marker tied to bounded message history. Bind only course-specific follow-ups lacking a current target, before fallback routing; explicit/resolved course always takes precedence. Never extract authoritative facts from previous prose. Revalidate against current corpus, keep existing scope/consent rules, and document messages vs TTL.
- [ ] Run `pytest -q tests/hus/test_rag_graph.py tests/frontend/test_follow_up_ui.py` and configured `pytest -q -m hus_postgres`. Commit `fix(hus-rag): resolve course follow-ups within scoped history (#239)`.

### 4. BL-002 — correct the structure answer and remove source markers

- [ ] RED in [graph integration tests](../../../tests/hus/test_rag_graph.py): exact phrase must return F2 program groups with citations; compare at least one visible group against `f2_group_rules` for the pinned edition. Control: `mục tiêu của chương trình đào tạo` stays F1. Use a retrieved chunk containing `<!-- Page 5 -->` and assert the marker reaches neither fallback answer nor generation context, while citation page metadata survives. Verify in browser that answer and citations remain readable.
- [ ] GREEN: route the narrow structure phrasing to the existing `program_groups` F2 path in [node routing](../../../app/hus/graph/nodes.py); independently strip only known ingestion markers at the shared retrieved-text boundary. Preserve raw corpus, chunk identity, and citation metadata. Commit routing and marker filtering separately with their tests (each independently green).
- [ ] Run `pytest -q tests/hus/test_rag_graph.py tests/hus/test_graph_nodes.py tests/hus/test_chat_contracts_ui.py` and `node --test tests/frontend/chat.test.cjs`. Commit `fix(hus-rag): answer curriculum structure from source groups (#239)` and `fix(hus-rag): strip ingestion page markers from answer text (#239)`.
- [ ] Separately verify real math in the HUS UI with synthetic responses containing inline `$x^2$`, block `$$x^2+y^2$$`, and literal dollars/code spans, including a reload. Record expected delimiters and observed DOM. Only if the expected math rendering fails, add a failing Playwright regression, then use a local sanitizer-compatible renderer with an offline fallback; test malformed expressions and plain Markdown. Keep this an independent commit if warranted.

### Final gate

- [ ] Run `git diff --check`, `ruff check .`, relevant HUS/UI tests, all offline shards (use `python -m tools.run_offline_tests --help` to select shards), configured `postgres` and `hus_postgres`, `python -m tools.run_hus_rag --check`, `python -m tools.run_hus_rag_demo --smoke`, and frontend checks from CI. Verify actual outcomes; mocks do not establish live provider behavior.
- [ ] Review commits and test both blocked and answered flows with Playwright. Record exact counts, environments and any gaps. On push, inspect PR #238 checks for the new HEAD and wait for all jobs to pass. Do not merge or deploy as part of this work.
