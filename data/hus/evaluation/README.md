# Đánh giá HUS RAG

**Bộ chuẩn hiện hành:** [hard_v1](hard_v1/README.md) (từ 13/12/2026).
- Gồm 121 hội thoại / 137 lượt, chia 8 nhóm khó.
- Đáp án lấy từ release `hus-data-20261111-v4` và được kiểm tra trong test.
- Chấm bằng kiểm tra cố định kết hợp LLM giám khảo; mỗi case chạy 3 lần.

| Lần chạy | Kết quả |
| --- | --- |
| [hard_v1 baseline, 13/12/2026](runs/hard_v1_baseline_2026-12-13/README.md) | 363 lần chạy / 411 lượt, 0 lỗi. Tỷ lệ lượt đạt 74,9% (tổng hợp 35,6%, tiền đề sai 60%). Giám khảo 1,78 / 1,80 / 1,71 (chỉ chấm lượt kỳ vọng trả lời). 86 lượt thiếu điểm giám khảo |

Mỗi lần sửa RAG thì chạy lại hard_v1 vào một thư mục mới trong `runs/`, rồi so với baseline. Lệnh chạy xem trong [hard_v1/README.md](hard_v1/README.md).

Các gói eval cũ (P1-1, holdout v2, diagnostic/dev v1–v7, A2/A7, ...) đã bị xóa khỏi repo từ commit này. Các gói đó đã bị dùng để tuning, nên không còn giá trị đánh giá độc lập. Nếu cần xem lại, lấy từ lịch sử git (`git log -- data/hus/evaluation`). Tài liệu cũ trong `docs/` và `.agent/` vẫn còn nhắc tới các đường dẫn này như ghi chép lịch sử.

Thư mục `evaluation/` không được runtime nạp; dữ liệu trả lời nằm trong release đã ghim ở `data/hus/rag/`.

**Giới hạn của hard_v1:**
- Do AI soạn, chưa có người duyệt, nên chưa phải holdout độc lập.
- Giám khảo dùng cùng họ model với hệ thống.
