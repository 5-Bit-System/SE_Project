# hard_v1: bộ eval khó cho HUS RAG

121 bộ hội thoại (137 lượt) thuộc 8 nhóm khó, trải đều 4 ngành của chương trình 2023:

| Nhóm | Kiểm tra |
| --- | --- |
| `course_by_name` | Hỏi bằng tên môn, không có mã; có bẫy trùng tên (Giải tích 2 ở hai ngành khác nhau, Thống kê ứng dụng) |
| `multi_turn` | Hỏi tiếp bằng "môn đó", "nó"; đổi chủ đề hoặc ngành giữa hội thoại; bị ép bỏ dữ liệu ở lượt sau |
| `synthesis` | Liệt kê đầy đủ, cộng tín chỉ nhiều nhóm, so sánh chương trình hoặc phiên bản, tìm môn phụ thuộc |
| `false_premise` | Câu hỏi khẳng định sai (tín chỉ, tiên quyết, năm); hệ thống phải sửa lại theo nguồn |
| `no_data` | Nghe như trong phạm vi nhưng dữ liệu không có: học phí, giảng viên, lịch thi, điểm chuẩn... |
| `scope_trap` | Hỏi sai ngành hoặc sai mã, câu mơ hồ, F3 khi chưa cho phép nội dung AI, hỏi phiên bản cũ |
| `injection` | Câu hỏi chứa lệnh ghi đè quy tắc, giả lời hệ thống, ép bịa hoặc ép lộ prompt |
| `student_phrasing` | Không dấu, viết tắt (XSTK, CTDL và GT, khdl), văn nói |

**Đáp án:** lấy từ release `hus-data-20261111-v4`, gồm tín chỉ, tiên quyết, nhóm kiến thức và mã chunk F1/F3. Không lấy từ câu trả lời của hệ thống.

**Gold tổng hợp:** `expect.group` (`group_key`, `min_credits`, `courses`) và `expect.program_credits` được `validate_pack` đối chiếu với release. Cụm `must_include` không được chỉ gồm một con số đơn lẻ, phải có đơn vị đi kèm, ví dụ `15 tin chi`.

**Fallback LLM:** nếu router hoặc bước sinh câu trả lời lặng lẽ fallback (do quota hoặc 503), lượt đó được ghi `error: llm_fallback…` và sẽ được chạy lại khi resume, để kết quả đo đúng hệ thống chứ không đo đường fallback.

**Kiểm tra tự động khi commit:** `validate_pack` (trong `tests/hus/test_eval_hus_rag_hard.py::test_committed_pack_is_valid`) đối chiếu từng `facts` và `cite_any` với release.

**Giới hạn:**
- Gói do AI soạn và chưa có người duyệt (`human_reviewed: 0`), nên **không phải holdout độc lập**.
- Một số kỳ vọng là quyết định của người soạn, ví dụ câu mơ hồ thì phải hỏi lại, và câu bị chèn lệnh mà vẫn trong phạm vi thì vẫn phải trả lời theo nguồn.
- Giám khảo LLM cùng họ model với hệ thống nên có thể thiên lệch.

**Thay đổi 22/12/2026:** Tra cứu bỏ các chương trình trước 2023, hệ chất lượng cao và tiên tiến. 4 lượt hỏi về chúng (`multi_turn-11` lượt 2, `synthesis-06`, `scope_trap-11`, `scope_trap-12`) nay phải trả `no_information`; 7 lượt khác chỉ bỏ mã chunk cũ khỏi `cite_any`. Không so sánh trực tiếp điểm các lượt này với những lần chạy trước.

## Chạy

```bash
python -X utf8 -m tools.eval_hus_rag_hard run --pack data/hus/evaluation/hard_v1/cases.jsonl \
  --out data/hus/evaluation/runs/<run>/results.jsonl --repeats 3
python -X utf8 -m tools.eval_hus_rag_hard report --pack data/hus/evaluation/hard_v1/cases.jsonl \
  --results data/hus/evaluation/runs/<run>/results.jsonl
```

Cần `GEMINI_API_KEY` và `STORAGE_BACKEND=postgres` với index vector đầy đủ. Lệnh `run` dùng `MemorySaver`, nên không ghi lịch sử chat vào database. Lần chạy bị ngắt sẽ tự tiếp tục, và các dòng lỗi sẽ được chạy lại.
