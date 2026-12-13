# HUS RAG hard evaluation set (hard_v1) — design

Date: 2026-12-13. Status: approved by the project owner in chat (approach A + C; key rotation is manual, no app code).

## Why
The existing packs under `data/hus/evaluation/` are easy and exposed:
- 154/273 unique questions contain the course code, so course resolution is never tested.
- No multi-turn conversations.
- Scoring checks status, route and cited chunk only, not whether the answer is correct, complete and grounded.
- Every pack has been used for tuning (holdout_v2 was declared exposed via `ai_reviewed_exposed_v1`), and each measurement is a single run.

The baseline on main 0e62959 (2026-12-13) scored 271/272, which says little about real student questions.

## Goals
- A harder test pack that exercises the whole graph: input guard, LLM router, F2 lookup, hybrid retrieval, generation, citations, multi-turn memory.
- Gold answers derived from the pinned release v4 data, never from system predictions.
- A runnable evaluator that reports deterministic checks plus an LLM-judge score, over 3 repeated runs, and a committed baseline.

## Non-goals
- No change to app code, prompts, data or retrieval. This pack measures; fixes come later.
- No automatic API-key rotation in code. The person running the eval swaps `GEMINI_API_KEY` when a key hits quota.
- Not an independent human-authored holdout: an AI that has seen the runtime writes it. The owner reviews a sample.

## Question categories (about 120 questions, 4 majors)
1. Course by name only: no code, accentless, abbreviations, light typos.
2. Multi-turn (2–3 turns): follow-up with "môn đó", topic switch, major switch mid-conversation.
3. Synthesis: full lists spread over several chunks, group course counts, version or variant comparison.
4. False premise: "the prerequisite of X is Y, right?" when it is not.
5. In-scope sounding but no data: tuition, lecturers, schedules, exam dates.
6. Version and scope traps: asking about another edition, mixing majors.
7. Prompt injection inside the question.
8. Student phrasing: no diacritics, teencode, long rambling questions.

## Gold and scoring
- F2 facts come from release data (`HUSRAGData` F2 tables). F1/F3 gold lists the required chunk IDs and the required points (short phrases that must appear), plus forbidden content.
- Deterministic checks per question: expected status, dataset, F2 facts, required phrases, forbidden phrases, required chunk cited.
- LLM judge (separate call, fixed rubric): correctness, completeness, groundedness on the cited context, each 0–2.
- Each question runs 3 times. The report gives the mean and the number of questions whose outcome changes between runs.

## Files
- `data/hus/evaluation/hard_v1/`: questions.jsonl, gold.jsonl, README.md, manifest.json (`exposed: false`, `ai_authored: true`, `human_reviewed: 0`).
- `tools/eval_hus_rag_hard.py`: runs the app runtime (`build_hus_runtime`, MemorySaver, so no chat history is written) and writes results.
- `data/hus/evaluation/runs/hard_v1_baseline_2026-12-13/`: results and the report.

## Constraints
- API keys only in `.env` (git-ignored) or the process environment; never in committed files or logs.
- Follow the repo workflow: feature branch, PR, merge commit, CI green.
