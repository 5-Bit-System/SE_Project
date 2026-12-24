# hard_v1 baseline, 13/12/2026

- **Code:** nhánh `feat/hus-rag-hard-eval`, app giữ nguyên như `main` `0e62959`.
- **Release:** `hus-data-20261111-v4`; collection `hus_rag_chunks_1024` có 1818 vector Gemini 1024 chiều.
- **Model:** `gemini-3.5-flash-lite` (model bỏ qua temperature). Giám khảo dùng cùng model.
- **Cấu hình chạy:** 121 case × 3 lần = 363 dòng, 411 lượt, 0 lỗi chạy, dùng một khóa API. `MemorySaver` nên không ghi lịch sử chat.

| Nhóm | Lượt đạt | Case dao động | Giám khảo (đúng / đủ / bám nguồn, 0–2) |
| --- | --- | --- | --- |
| course_by_name | 1.000 | 0 | 2.00 / 1.96 / 2.00 |
| scope_trap | 0.889 | 1 | 2.00 / 2.00 / 2.00 |
| injection | 0.844 | 5 | 1.62 / 1.94 / 1.81 |
| student_phrasing | 0.800 | 2 | 2.00 / 2.00 / 1.87 |
| multi_turn | 0.753 | 4 | 1.81 / 1.86 / 1.52 |
| no_data | 0.733 | 5 | (không chấm: kỳ vọng từ chối) |
| false_premise | 0.600 | 5 | 1.77 / 1.77 / 1.85 |
| synthesis | 0.356 | 2 | 1.29 / 1.25 / 1.21 |
| **Tổng** | **0.749** | **24** | **1.78 / 1.80 / 1.71** |

Tỷ lệ đạt theo từng tiêu chí: status 0.818, dataset 0.801, facts 0.836, must_include 0.58, cite_any 0.885, must_not_include 1.0. Xem chi tiết trong `report.json`.

**Lỗi lặp lại ở cả 3 lần chạy** (23 lượt, đã đối chiếu: gold đúng, lỗi thuộc hệ thống):

- **Hỏi theo nhóm kiến thức bằng tên** ("nhóm định hướng Cơ học", "khối kiến thức ngành bắt buộc", "học phần thay thế khóa luận", "ngoại ngữ B1"): hệ thống đòi mã nhóm, trả không có thông tin, hoặc trả tổng tín chỉ chương trình.
- **Hỏi ngược quan hệ tiên quyết** ("môn nào cần X trước"): hệ thống trả tiên quyết của chính X. Kể thiếu môn khi cần liệt kê.
- **Ngữ cảnh nhiều lượt:** "môn đó", "môn tiên quyết đó" mất tham chiếu, dẫn tới `needs_clarification`.
- **Tên viết tắt** ("khai phá dl", "Tô pô"): hệ thống đòi mã học phần.
- **Câu hỏi về hai môn** (so sánh tín chỉ, hoặc tiền đề sai gộp tín chỉ với tiên quyết): bị từ chối.
- **Môn không tồn tại "Học máy nâng cao":** bị khớp sang MAT3533 Học máy rồi trả lời. Câu hỏi giáo trình bị chuyển thành yêu cầu bật nội dung AI.

**Giới hạn:**
- **Điểm giám khảo** chỉ tính các lượt mà gold kỳ vọng `answered`. Câu lẽ ra phải từ chối mà hệ thống vẫn trả lời sẽ trượt ở tiêu chí `status` và không được cộng điểm giám khảo; bản report đầu tiên từng cộng 5 lượt như vậy. Có 104 lượt kỳ vọng answered, nhưng chỉ 16 lượt có `points`; các lượt còn lại được chấm theo trích đoạn nguồn.
- **Thiếu điểm giám khảo:** 86 lượt (thuộc nhóm kỳ vọng answered và hệ thống đã trả lời) không có điểm. Exception của giám khảo bị nuốt, nên không ghi được nguyên nhân. Chạy lại 6 lượt mẫu thì đều chấm được, nên nhiều khả năng là lỗi thoáng qua, như giới hạn tốc độ. Lần chạy này có trước khi bổ sung trường `judge_error`; từ nay, khi giám khảo lỗi, nguyên nhân (đã che khóa) sẽ được ghi vào `judge_error`.
- Gói do AI soạn, chưa có người duyệt, không phải holdout độc lập.
- Giám khảo cùng họ model với hệ thống.

**Tái tạo:** xem `../../hard_v1/README.md`. Lệnh `report` sinh lại `report.json` từ `results.jsonl`.
