# hard_v1 after the #255 fix (2026-12-14)

- Code: `31741ee4` (main `5589f4a1` + #255)
- 121 cases, **1 repeat**, `gemini-3.5-flash-lite`, pgvector, `--pause 4`; rows 121, errors 0, judge_missing 0
- Compared with `hard_v1_after_252_2026-12-13` (code `53eee881`); the gain therefore also includes
  `c318dbc4` (router career comparisons, F1 curriculum year), merged to main via #253.

| | after_252 | after_255 |
|---|---|---|
| **turn_pass** | 0.912 | **0.978** |
| must_include | 0.783 | 0.957 |
| status / dataset | 0.964 / 0.971 | 0.985 / 0.990 |
| cite_any | 1.000 | 0.962 |
| judge correctness / completeness / groundedness | 1.881 / 1.891 / 1.881 | 1.961 / 1.961 / 1.835 |
| synthesis | 0.467 | **0.933** |
| multi_turn | 0.968 | 1.000 |
| no_data | 0.867 | 0.933 |
| other categories | unchanged | unchanged |

Turns fixed: multi_turn-09#0 and synthesis-03/04/05/08/09/14/15 (#255); synthesis-06, scope_trap-12,
no_data-05 (`c318dbc4`).

Turns broken:
- synthesis-02: same route and chunks; only the LLM's wording misses one phrase (was 2/3 before).
- scope_trap-11 ("Vị trí việc làm của chương trình chất lượng cao năm 2019"): the LLM router sends it
  out_of_scope in 4/5 live runs on this branch **and 5/5 on main `5589f4a1`**. The router prompt is
  identical on both, so this is not caused by #255; it is tracked separately.

Still failing: no_data-11 (eval-only, AI reference disabled).
