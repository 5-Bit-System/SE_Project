# HUS RAG hard_v1 evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a harder, multi-turn, gold-validated test pack and an evaluator that scores the real HUS RAG graph with deterministic checks plus an LLM judge over 3 runs, then commit a baseline.

**Architecture:** One tool module `tools/eval_hus_rag_hard.py` holds pure functions (pack loading, pack validation against release v4, per-turn checks, report aggregation) plus a thin CLI that drives `build_hus_runtime(checkpointer=MemorySaver())`. The pack is one JSONL file of cases; each case has 1–3 turns sharing one conversation. Offline tests cover the pure functions and validate the committed pack against the release, so gold drift fails CI.

**Tech Stack:** Python 3.11, pytest, LangGraph runtime of the app, langchain-google-genai (judge), release data via `HUSRAGData`.

**Spec:** `docs/superpowers/specs/2026-12-13-hus-rag-hard-eval-design.md`

## Global Constraints
- No change to `app/` code, prompts, data or retrieval.
- API keys only in `.env` or the process environment; results, logs and committed files must never contain a key (use `redact_api_key`).
- Key rotation is manual: on quota errors the operator swaps `GEMINI_API_KEY` and resumes the run.
- Eval must not write chat history: always `MemorySaver`.
- Pack manifest flags: `exposed: false`, `ai_authored: true`, `human_reviewed: 0`.
- Branch `feat/hus-rag-hard-eval`, PR, merge commit, CI green; `ruff check .` clean.

## Review Focus
- A runtime exception or Gemini 429 inside a turn must be recorded on that turn (`error`), never abort the run, and never be counted as a wrong answer.
- A judge failure gives `judge: null`, reported separately from low scores.
- Phrase checks are accent- and case-insensitive (`tokens()` normalisation), so "Giai tich 1" matches "Giải tích 1".
- Resuming after a stop must skip completed (case, repeat) pairs and not duplicate rows.
- Gold that no longer matches release v4 (unknown chunk id, wrong F2 credits or prerequisites) must fail `validate_pack`.

---

### Task 1: Pack model, validation and per-turn checks

**Files:**
- Create: `tools/eval_hus_rag_hard.py`
- Test: `tests/hus/test_eval_hus_rag_hard.py`

**Interfaces:**
- Produces:
  - `load_pack(path: Path) -> list[dict]`: one case per JSONL line. Case keys: `case_id`, `category`, `major`, `version`, `allow_generated_reference` (bool), `turns` (list of `{"question": str, "expect": dict}`). Expect keys, all optional except `status`: `status`, `dataset`, `facts` (dict field -> value), `must_include` (list of lists: every inner list is "any of these phrases"), `must_not_include` (list of phrases), `cite_any` (list of chunk ids), `points` (list of short required points given to the judge).
  - `validate_pack(cases: list[dict], data: HUSRAGData) -> list[str]`: error strings. Rules: unique `case_id`; major and version in `data.program_scopes()`; every `cite_any` id is an F1/F3 chunk of that major; `facts.credits` and `facts.prerequisites` equal `lookup_f2_course_facts` for `facts.course_code`; status in {answered, no_information, needs_clarification}.
  - `check_turn(expect: dict, answer: dict) -> dict[str, bool]`: `answer` is the stored turn row (`status`, `dataset`, `reply`, `facts`, `cited_chunk_ids`). Returns only the checks the expectation defines: `status`, `dataset`, `facts`, `must_include`, `must_not_include`, `cite_any`.

- [ ] **Step 1: Write failing tests**
  - `test_check_turn_accent_insensitive_include`: expect `must_include=[["Giải tích 1", "MAT2302"]]`, reply "tiên quyết là giai tich 1" gives `{"must_include": True}`.
  - `test_check_turn_forbidden_phrase`: `must_not_include=["MAT9999"]` and a reply containing it gives `False`.
  - `test_check_turn_only_defined_checks`: expect `{"status": "no_information"}` returns exactly the key `status`.
  - `test_check_turn_cite_any`: `cite_any=["a","b"]`, cited `["c","b"]` gives `True`.
  - `test_validate_pack_rejects_unknown_chunk_and_wrong_credits`: a case with `cite_any=["nope"]` and wrong credits for a real course yields 2 errors.
  - `test_committed_pack_is_valid` (skips until the pack file exists): `validate_pack(load_pack(PACK), HUSRAGData.load_current()) == []` and `len(cases) >= 100`.
- [ ] **Step 2: Run** `python -m pytest -q tests/hus/test_eval_hus_rag_hard.py`. Expected: FAIL with ImportError.
- [ ] **Step 3: Implement** the three functions. Normalise with `" ".join(tokens(text))` from `app.hus.text_utils`, matching on padded strings.
- [ ] **Step 4: Run** the same command. Expected: all pass, pack test skipped.
- [ ] **Step 5: Commit** `test(eval): add hard_v1 pack checks` and `feat(eval): add hard_v1 pack validation and turn checks`, in that order (RED commit, then GREEN).

### Task 2: Runner, judge and report

**Files:**
- Modify: `tools/eval_hus_rag_hard.py`
- Test: `tests/hus/test_eval_hus_rag_hard.py`

**Interfaces:**
- Consumes: `load_pack`, `check_turn` (Task 1).
- Produces:
  - `run_pack(cases, chat: Callable[[HUSQuestion, str, UUID], HUSChatReply], judge: Callable[[str, str, list[str], str], dict | None], out: Path, repeats: int = 3) -> None`. Appends one JSON line per (case, repeat) to `out` with `case_id`, `repeat`, `turns: [{question, status, dataset, reply, facts, cited_chunk_ids, checks, judge, error, sec}]`. Skips (case_id, repeat) pairs already in `out`. Each repeat uses a fresh `account_id` and `conversation_id`, shared by that case's turns.
  - `judge` returns `{"correctness": 0-2, "completeness": 0-2, "groundedness": 0-2}` or None on failure. Called only when the turn status is `answered`; inputs are question, reply, expected points and the cited quotes.
  - `report(rows: list[dict], cases: list[dict]) -> dict`: per category and overall: pass rate of each deterministic check, `turn_pass` (all checks true), mean judge scores, `judge_missing`, `errors`, `unstable_cases` (turn_pass differs across repeats).
  - CLI: `python -m tools.eval_hus_rag_hard run --pack P --out O --repeats 3` and `python -m tools.eval_hus_rag_hard report --pack P --results O`, which writes `report.json` next to the results.
- [ ] **Step 1: Write failing tests** using a fake `chat` and a fake `judge`:
  - `test_run_pack_shares_conversation_within_case`: a 2-turn case calls `chat` twice with the same conversation_id; a different repeat uses a different one.
  - `test_run_pack_records_error_and_continues`: a `chat` raising `RuntimeError("429 key=SECRET")` on case 1 produces `error` with no "SECRET" (redacted), and case 2 still runs.
  - `test_run_pack_resumes`: running twice yields each (case, repeat) row once.
  - `test_report_counts_unstable_and_judge_missing`: rows with a turn passing in repeat 0 and failing in repeat 1 give `unstable_cases == 1`; a None judge increments `judge_missing`.
- [ ] **Step 2: Run** the tests. Expected: FAIL (`run_pack` and `report` not defined).
- [ ] **Step 3: Implement.**
  - The CLI builds `rt = build_hus_runtime(checkpointer=MemorySaver())`, asserts `rt.vector_store` and `rt.chat_model` are not None, and passes `chat=lambda q, acc, conv: rt.chat(q, account_id=acc, conversation_id=conv)`.
  - The judge is `build_chat_model(get_settings(), temperature=0.0).with_structured_output(JudgeScore)`, with a short Vietnamese rubric prompt and a pydantic `JudgeScore` defined in the module.
  - Cited quotes come from `citation.quote`. Errors pass through `redact_api_key(str(e), os.environ.get("GEMINI_API_KEY", ""))`.
- [ ] **Step 4: Run** the tests, then `python -m ruff check tools/eval_hus_rag_hard.py tests/hus/test_eval_hus_rag_hard.py`. Expected: all pass and ruff clean.
- [ ] **Step 5: Commit** RED, then GREEN: `feat(eval): run hard_v1 pack with judge and report`.

### Task 3: Author the hard_v1 pack

**Files:**
- Create: `data/hus/evaluation/hard_v1/cases.jsonl`, `data/hus/evaluation/hard_v1/README.md`, `data/hus/evaluation/hard_v1/manifest.json`
- Modify: `data/hus/evaluation/README.md` (one table row)

- [ ] **Step 1:** Write about 120 cases covering the 8 spec categories, about 15 each, spread over the 4 majors. Look up gold values in release v4 (F2 tables, F1/F3 chunk ids and text). Never copy system outputs.
- [ ] **Step 2: Run** `python -m pytest -q tests/hus/test_eval_hus_rag_hard.py::test_committed_pack_is_valid`. Expected: PASS (no longer skipped).
- [ ] **Step 3:** In the manifest, record counts by category and major, the flags from Global Constraints, the release sha and the sha256 of `cases.jsonl`. The README states what the pack is not: AI-authored, not an independent holdout.
- [ ] **Step 4: Commit** `test(eval): add hard_v1 evaluation pack`.

### Task 4: Baseline run and report

**Files:**
- Create: `data/hus/evaluation/runs/hard_v1_baseline_2026-12-13/{results.jsonl,report.json,README.md}`

- [ ] **Step 1: Run** `python -X utf8 -m tools.eval_hus_rag_hard run --pack data/hus/evaluation/hard_v1/cases.jsonl --out data/hus/evaluation/runs/hard_v1_baseline_2026-12-13/results.jsonl --repeats 3`. When a turn error contains 429 or quota, stop, set `GEMINI_API_KEY` to the next key, and rerun the same command (it resumes). First delete the rows that contain errors, so they are re-run.
- [ ] **Step 2: Run** the `report` command. Then `grep -c "AQ\.\|AIza" results.jsonl` must print 0.
- [ ] **Step 3:** In the README, record the git head, release, model, date, the headline numbers and the known limits. Add a row to `data/hus/evaluation/README.md`.
- [ ] **Step 4:** Run the full offline suite (`python -X utf8 tools/run_offline_tests.py -m "not postgres and not hus_postgres and not full_catalog_acceptance and not ui and not historical_eval"`) and `python -m ruff check .`. Expected: all green.
- [ ] **Step 5: Commit** `test(eval): record hard_v1 baseline`, push the branch, open a PR, and wait for CI to be green.
