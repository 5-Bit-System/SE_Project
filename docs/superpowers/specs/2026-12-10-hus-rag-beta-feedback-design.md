# HUS RAG beta feedback — design (#239)

Baseline: `5830fb1`, PR #238, related issue #237. Browser attachments and offline graph replay confirmed the following symptoms. Use the pinned v4 release, `computer_science`, `QD3568-2023` for the regression cases. Keep student data and attachments out of commits.

| Report | Observed | Acceptance |
|---|---|---|
| BL-002 | `cho tôi biết khung chương trình gồm những gì` returned an objectives heading plus `<!-- Page 5 -->`. The attachment contains no math. | A curriculum-structure answer names source-backed groups; broad F1 answers never expose ingestion page markers in fallback/context. Actual math rendering is a separate gated investigation. |
| BL-003 | `môn đại số tuyến tính bao nhiêu tín chỉ, môn tiên quyết là gì` returned only 5 credits. The single-field prerequisite query returns unknown. | Both name and code resolve MAT2400 to one scoped F2 record; answer includes 5 credits and explicitly says the official prerequisite is undetermined, with citations. |
| BL-004 | `môn tiên quyết là gì` immediately after an answered MAT2400 credit query requested the course again. No evidence of elapsed-time expiry. | An unambiguous follow-up in the same account, conversation, major, and curriculum edition reuses the last validated course within a bounded window. A new course, incompatible scope, or stale/ambiguous context never inherits it. Document window in messages, not elapsed time. |
| BL-005 | `giải tích 3 học như thế nào` returned F2 credits; explicit MAT2503 content query returns F3. | Course-scoped learning-content phrasing reaches F3, only with generated-reference consent and clear source labeling; credit, schedule, and explicit-field requests retain their current contracts. |

## Approach

Prefer narrowly scoped changes to routing, deterministic F2 lookup, and extracted text in the existing linear graph. A general query fan-out would add cross-course aggregation and citation contracts that the reproduced case does not need. Relying entirely on the router LLM would leave offline/provider-failure cases broken and make exact F2 values less deterministic. Do not reintroduce corrective grading, retrieval loops, or a new history store. Preserve the v4 corpus and explicit request overrides; no BL-001 or production changes.

BL-003 is limited to the verified same-course credits + prerequisite pair, not arbitrary multi-question or multi-course queries. BL-004 policy proposal: allow a validated target within the existing six-message context window, clear it on a different explicit target (including unresolved targets), ambiguous turn, or conversation reset, and validate the stored course against the current curriculum; no TTL or change to the 100-message state cap. BL-002 math work requires a browser reproduction with an actual answer containing a defined math delimiter; no rendering dependency is justified by the page marker alone.
