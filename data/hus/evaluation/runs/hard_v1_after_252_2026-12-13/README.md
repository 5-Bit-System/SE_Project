# hard_v1 after the #252 fixes A–G (2026-12-13)

- Code: `53eee881` (fixes A–G; **before** follow-up `a00b2674`, which only adds statistics to the router out_of_scope wording)
- Pack, model, store and settings as `hard_v1_audit_baseline_2026-12-13`: 121 cases, **1 repeat**, `gemini-3.5-flash-lite`, pgvector, `--pause 4`
- Rows: 121, errors: 0, judge_missing: 0

| | baseline | after |
|---|---|---|
| **turn_pass** | 0.861 | **0.912** |
| cite_any | 0.808 | 1.000 |
| dataset | 0.904 | 0.971 |
| facts | 0.965 | 1.000 |
| must_include | 0.652 | 0.783 |
| status | 0.920 | 0.964 |
| must_not_include | 1.000 | 1.000 |
| judge correctness / completeness / groundedness | 1.862 / 1.915 / 1.819 | 1.881 / 1.891 / 1.881 |
| false_premise | 0.800 | 1.000 |
| multi_turn | 0.839 | 0.968 |
| student_phrasing | 0.933 | 1.000 |
| no_data | 0.933 | 0.867 |
| course_by_name, injection, scope_trap, synthesis | 1.0, 1.0, 0.933, 0.467 | unchanged |

Turn changes: 8 fixed (multi_turn-08#1, -11#0, -11#1, -14#1, false_premise-05, -12, -13,
student_phrasing-12), 1 broken: no_data-05 (employment-rate statistics routed to f1 careers).
no_data-05 was traced to fix A (2/3 live runs f1 with it, 3/3 out_of_scope without it) and fixed in
`a00b2674`; live re-check on that commit: 9/9 statistics turns out_of_scope, 10/10 admission-year
and 10/10 career turns pass. The full pack was not re-run on `a00b2674`.
Without an LLM (deterministic router + BM25 + extractive), the same pack went 0.730 -> 0.759.
