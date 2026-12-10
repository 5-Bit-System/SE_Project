# Thiết kế tối giản luồng HUS RAG (bỏ Corrective RAG loop)

**Ngày:** 2026-12-10  
**Nhánh hiện tại:** `feat/hus-rag-langgraph`  
**Quy mô:** Thay đổi nhỏ (chỉ đơn giản hóa đồ thị `app/hus/graph/` và cập nhật test tương ứng)

---

## 1. Mục đích & Lý do (Intent & Why)
Giảm độ phức tạp và số lần gọi LLM cho mỗi câu hỏi F1/F3 bằng cách bỏ vòng lặp Corrective RAG (`grade_documents` + `rewrite_query`), đưa luồng xử lý F1/F3 về dạng tuyến tính (`llm_router -> hybrid_retrieve -> generate_answer`), đồng thời vẫn giữ nguyên:
- `input_guard` (fast-path chào hỏi + F2 0-LLM + kiểm tra phạm vi),
- `llm_router` (phân loại `f1`/`f2`/`f3`/`out_of_scope`/`clarify` và viết lại `standalone_query` theo lịch sử hội thoại),
- `f2_lookup` (tra bảng dữ liệu cấu trúc F2).

Lợi ích trực tiếp: bỏ 1–2 lần gọi Gemini mỗi lượt F1/F3, giảm độ trễ và giảm nguy cơ chạm giới hạn `429`.

---

## 2. Mục tiêu, Ngoài phạm vi & Anti-goals
- **Mục tiêu (Goals):**
  - Bỏ hoàn toàn `grade_documents`, `rewrite_query`, vòng lặp `MAX_REWRITES` và mọi schema/prompt/state field chỉ phục vụ 2 node này.
  - Khi `hybrid_retrieve` có kết quả (`retrieved_docs` khác rỗng) → đi thẳng `generate_answer` → `finalize_citations`.
  - Khi `hybrid_retrieve` rỗng (`retrieved_docs == []`) → đi thẳng `no_information` (`status="no_information"`, `diagnostic={"code": "retrieval_empty"}`, `citations=[]`).
- **Ngoài phạm vi (Non-goals):**
  - Không thay đổi cơ chế index `pgvector` 1024d, `HUSHybridRetriever` (PGVector + BM25 RRF `k=60`, `top_k=5`), `PostgresSaver`, `f2_lookup`, `llm_router` (`standalone_query`), `ANSWER_PROMPT`, `_validate_generated_reply`, API schema `app/schemas/hus.py`, hay React frontend.
  - Không thêm cơ chế phân loại/structured output mới ở `generate_answer` (theo **Hướng A** đã chốt: cứ có `retrieved_docs` thì `generate_answer` trả `status="answered"` kèm trích dẫn từ `retrieved_docs`; nếu tài liệu chưa đề cập thì LLM tự nêu rõ trong `reply`).
- **Anti-goals:**
  - Không đưa dữ liệu bảng `F2` vào vector index.
  - Không để lại code chết (`grade_documents`, `rewrite_query`, `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT`).

---

## 3. Ràng buộc (Constraints)
- Tuân thủ hợp đồng kiểm thử và giữ nguyên behavior của `input_guard`, `llm_router`, `f2_lookup`, `finalize_citations`, và `retrieve_hybrid_bundle` (`/hus/retrieve`).
- Không xóa `'evidence_rejected'` khỏi `HUSDiagnostic` trong `app/schemas/hus.py` để tránh phá vỡ tương thích schema API hiện có.

---

## 4. Phương án đã cân nhắc (Approaches)
1. **Cách 1 — Xóa sạch nhánh Corrective RAG & cập nhật test (Đã chọn):**
   - Xóa `grade_documents`, `rewrite_query`, `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT`, `MAX_REWRITES`, `graded_docs`, `grade_reason`, `rewrite_count`; chuyển các hàm đọc `graded_docs` sang `retrieved_docs`; cập nhật 6 file test đang phụ thuộc các ký hiệu này.
   - *Lý do chọn:* Triệt tiêu code chết, giữ code gọn nhất theo `ponytail` ("Deletion beats addition"), đúng mục tiêu đơn giản hóa.
2. **Cách 2 — Chỉ ngắt cạnh trong `workflow.py`, giữ nguyên code node/schema cũ (Bị loại):**
   - Ít dòng sửa ban đầu nhưng để lại dead code và test mồ côi không chạy trên luồng thật.

---

## 5. Thiết kế chi tiết (Các phần tối thiểu cần sửa)

### 5.1. Đồ thị LangGraph (`app/hus/graph/workflow.py`)
```text
hybrid_retrieve
  |-- retrieved_docs khác rỗng --> generate_answer --> finalize_citations --> END
  '-- retrieved_docs rỗng      --> no_information  --> END
```
- Bỏ đăng ký node `grade_documents`, `rewrite_query`, bỏ `_after_grade` và cạnh `rewrite_query -> hybrid_retrieve`.
- Thêm hàm điều kiện `_after_retrieve(state)`: trả `"generate_answer"` nếu `state.get("retrieved_docs")`, ngược lại trả `"no_information"`.

### 5.2. State, Schema, LLM & Nodes
- `app/hus/graph/state.py`: xóa `MAX_REWRITES`, `graded_docs`, `grade_reason`, `rewrite_count` khỏi `HUSRAGState`.
- `app/hus/graph/schemas.py`: xóa `GradeDecision` và `RewrittenQuery` (chỉ giữ `RouteType`, `RouteDecision`).
- `app/hus/graph/llm.py`: xóa `GRADER_PROMPT` và `REWRITER_PROMPT` (giữ `ROUTER_PROMPT` với `{history}` + `standalone_query`, và `ANSWER_PROMPT`).
- `app/hus/graph/nodes.py`:
  - Xóa method `grade_documents`, `rewrite_query` và các import `GRADER_PROMPT`, `REWRITER_PROMPT`, `GradeDecision`, `RewrittenQuery`.
  - `_clear_ephemeral()` và `input_guard` bỏ reset `graded_docs`, `grade_reason`, `rewrite_count`.
  - `_build_citations_and_context()`, `_extractive_reply()`, `finalize_citations()` đọc `state.get("retrieved_docs")` thay cho `state.get("graded_docs")`.
  - `no_information()` trả `diagnostic={"code": "retrieval_empty"}` và câu thông báo khi không tìm thấy đoạn phù hợp.

### 5.3. Cập nhật kiểm thử liên quan (6 file)
- `tests/hus/conftest.py`, `tests/hus/test_router_langgraph.py`, `tests/hus/test_graph_llm.py`: bỏ import/mock `GradeDecision`, `RewrittenQuery`, `GRADER_PROMPT`, `REWRITER_PROMPT`.
- `tests/hus/test_graph_nodes.py`: bỏ test `grade_documents`/`rewrite_query`; kiểm tra `retrieved_docs` đi qua `generate_answer` và `finalize_citations` xóa sạch `retrieved_docs`.
- `tests/hus/test_rag_graph.py`: thay 2 test `test_corrective_rag_*` bằng test xác nhận F1/F3 gọi thẳng `hybrid_retrieve -> generate_answer` (không có `GradeDecision`/`RewrittenQuery`, chỉ 1 lần `RouteDecision` + 1 lần `generate`) và rẽ sang `no_information` (`retrieval_empty`) khi `retrieved_docs` rỗng.
- `tests/hus/test_block_diagnostics.py`: cập nhật `test_evidence_rejected_diagnostic_after_corrective_rag_exhausted` thành test `retrieval_empty` khi `hybrid_retrieve` trả rỗng.

---

## 6. Việc còn lại cho người triển khai (Verification)
Sau khi spec được duyệt và chuyển sang bước lập kế hoạch (`writing-plans`) rồi sửa code:
- Chạy `ruff check app/hus tests/hus`.
- Chạy `pytest -q tests/hus/test_rag_graph.py tests/hus/test_graph_nodes.py tests/hus/test_graph_llm.py tests/hus/test_block_diagnostics.py tests/hus/test_router_langgraph.py`.
- Chạy lại toàn bộ `tests/hus` offline (`-m "not hus_postgres and not ui"`) và kiểm tra luồng thực tế khi có thể.
