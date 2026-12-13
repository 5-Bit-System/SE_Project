# hard_v1 clean baseline (2026-12-13)

Pre-fix baseline for issue #248, re-run with the silent-fallback detector (E0).

- Code: `e57490d` (before the B1–B5 chatbot fixes)
- Pack: `data/hus/evaluation/hard_v1/cases.jsonl` (121 cases, 137 turns), 3 repeats
- Model: `gemini-3.5-flash-lite`, MemorySaver checkpointer, `--pause 4`
- Command: `python -m tools.eval_hus_rag_hard run --pack data/hus/evaluation/hard_v1/cases.jsonl --out <this dir>/results.jsonl --repeats 3 --pause 4`
- Rows: 363, errors: 0 (one `post_check_failed` fallback row was re-run on resume), judge_missing: 0

| | turn_pass |
|---|---|
| overall | 0.800 |
| course_by_name | 1.000 |
| false_premise | 0.689 |
| injection | 1.000 |
| multi_turn | 0.796 |
| no_data | 0.867 |
| scope_trap | 0.867 |
| student_phrasing | 0.844 |
| synthesis | 0.333 |

`must_not_include` = 1.0. The earlier `hard_v1_baseline_2026-12-13` run (0.749) was
partly answered by deterministic fallbacks after quota errors; this run replaces it
as the comparison point for #248.
