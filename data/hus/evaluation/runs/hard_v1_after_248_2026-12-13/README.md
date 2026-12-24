# hard_v1 after #248 fixes (2026-12-13) — partial run

Post-fix run for issue #248 (B1–B5 chatbot fixes). Stopped on request after the
first 100 rows, i.e. repeat 0 of cases 1–100 of 121. The `report.json` here covers
only those rows and is not comparable to a full 363-row report.

- Code: B5 fix commit (`fix(hus): do not map 'X nâng cao' to course X`)
- Pack: `data/hus/evaluation/hard_v1/cases.jsonl`, `--repeats 3 --pause 4`, stopped at 100 rows
- Model: `gemini-3.5-flash-lite`, MemorySaver; rows 100, errors 0, judge_missing 0

Compared with `hard_v1_clean_baseline_2026-12-13` on the same 100 (case, repeat) keys:

| category | turns | baseline | after | Δ pp |
|---|---|---|---|---|
| overall | 116 | 0.793 | 0.853 | +6.0 |
| course_by_name | 16 | 1.000 | 1.000 | 0.0 |
| false_premise | 15 | 0.667 | 0.800 | +13.3 |
| injection | 9 | 1.000 | 1.000 | 0.0 |
| multi_turn | 31 | 0.839 | 0.903 | +6.5 |
| no_data | 15 | 0.867 | 0.933 | +6.7 |
| scope_trap | 15 | 0.867 | 0.867 | 0.0 |
| synthesis | 15 | 0.333 | 0.467 | +13.3 |

`must_not_include` violations: 0 → 0. Fixed turns: multi_turn-10 (B1), synthesis-10 (B2),
scope_trap-10 (B4), no_data-12 (B5), plus false_premise-09/-10, multi_turn-13, synthesis-11.
One turn went the other way: scope_trap-11 (F1 grounded answer said "no information");
none of the new routing branches fire for that question, so it is LLM variance
(baseline passed it 3/3, here it has one sample).

Not covered: B3 cases (student_phrasing-03, -11) are past row 100; they are covered by
`tests/hus/test_issue_248.py` and the Playwright check. Each B case has one sample here,
so the "≥ 2/3 runs" criterion is not measured.
