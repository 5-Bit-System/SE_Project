# hard_v1 baseline before the #252 fixes (2026-12-13)

- Code: `origin/main` b8dc000a + #247 + #251 merged locally (before any #252 fix)
- Pack: `data/hus/evaluation/hard_v1/cases.jsonl` (121 cases, 137 turns), **1 repeat**
- Model: `gemini-3.5-flash-lite`, pgvector `hus_rag_chunks_1024` (1818 vectors, release sha matches CURRENT), MemorySaver, `--pause 4`
- Rows: 121, errors: 0, judge_missing: 0

| | turn_pass |
|---|---|
| overall | 0.861 |
| course_by_name | 1.000 |
| false_premise | 0.800 |
| injection | 1.000 |
| multi_turn | 0.839 |
| no_data | 0.933 |
| scope_trap | 0.933 |
| student_phrasing | 0.933 |
| synthesis | 0.467 |

Checks: status 0.920, dataset 0.904, facts 0.965, must_include 0.652, cite_any 0.808, must_not_include 1.0.
Judge (0–2): correctness 1.862, completeness 1.915, groundedness 1.819.
Not directly comparable with `hard_v1_clean_baseline_2026-12-13` (3 repeats, older code).
