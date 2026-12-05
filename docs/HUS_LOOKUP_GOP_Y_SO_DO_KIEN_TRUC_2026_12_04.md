# Góp ý sơ đồ kiến trúc HUS Lookup

Ngày 04/12/2026 · Đối chiếu *Sơ đồ kiến trúc.pdf* và trao đổi về tìm kiếm, embedding với bản làm việc của nhánh `feat/hus-lookup-paraphrase-pipeline-20261203`.

Mình đồng ý với hướng gom phần xử lý đang lặp giữa Workspace và demo, đồng thời thử tìm kiếm lai cho các câu hỏi cần tra đoạn nguồn. Repo đã có BM25 kết hợp cosine và RRF, nên có thể dùng ngay luồng đó làm mốc thử. Phần cần ưu tiên sửa là ràng buộc nguồn và lỗi trả lời câu hỏi gộp tín chỉ với tiên quyết.

## So sánh với luồng hiện tại

| Hạng mục | HUS Lookup hiện tại | Hướng trong sơ đồ và điểm cần cân nhắc |
|---|---|---|
| **Tìm kiếm** | BM25 là mặc định. Chế độ hybrid lấy ứng viên từ BM25 và cosine rồi hợp nhất thứ hạng bằng RRF. [Mã hybrid](../app/hus/hybrid_retrieval.py) | PDF ghi `cosine + exact_terms`, lấy 40 đoạn ứng viên rồi dùng RRF chọn 5. Trong chat, hướng thử là dùng BM25 cho nhánh tìm theo từ khóa. Có thể chạy đối chứng trên hybrid hiện có để biết cách tìm nào cải thiện kết quả. |
| **Embedding** | Profile hybrid dùng `multilingual-e5-small` cục bộ, 384 chiều và khoảng 471 MB trọng số. [Profile hybrid](RAG_HYBRID_V4_2026_11_14.md) | Sơ đồ ghi BGE-M3 1024 chiều. Trong chat có đề xuất thử Gemini Embedding để giảm dung lượng cài trên máy. Khi đổi model, cần nhúng lại tài liệu, tạo index mới và dùng cùng model cho truy vấn. Với API, mỗi truy vấn đi qua nhánh vector còn phụ thuộc vào độ trễ và hạn mức của nhà cung cấp. |
| **Điều phối câu hỏi** | Workspace và demo có hai điểm vào, dùng chung dữ liệu và retriever. Hai bên vẫn lặp một phần xử lý ngữ cảnh môn và fallback. [Workspace](../app/hus/router.py) · [Demo](../app/hus/demo.py) | Gom các bước xác định môn, dựng bằng chứng và xử lý fallback sẽ giảm mã lặp. Với dữ kiện như tín chỉ và tiên quyết, tiếp tục tra trực tiếp theo ngành, phiên bản và mã môn. |
| **Tìm lại khi thiếu bằng chứng** | Nhánh `grounded_rag` lấy nguồn trước rồi gọi LLM một lần. Câu hỏi F2 đã xác định đúng môn có thể đọc thẳng từ dữ liệu chương trình. [Luồng grounded](../app/hus/llm/grounded_rag.py) | PDF cho phép viết lại truy vấn và tìm lại tối đa hai vòng. Nên thử trước một vòng cho câu hợp lệ bị bỏ sót bằng chứng, với cùng bộ lọc ngành, môn, phiên bản và định dạng. |
| **Trang và ảnh PDF** | Hệ thống đọc bản dữ liệu đã đóng gói và gắn trích dẫn ở backend. Review ghi nhận ca chọn nhầm phiên bản và ca có trích dẫn nhưng nhận định vượt quá đoạn nguồn. [Báo cáo lỗi](HUS_LOOKUP_VAN_DE_VA_KE_HOACH_KHAC_PHUC_2026_12_04.md) | PDF dùng PyMuPDF và Gemini để xử lý văn bản, bảng và ảnh, rồi gửi trang và ảnh liên quan cho bước sinh câu trả lời. Ảnh có ích khi bảng hoặc hình chứa thông tin mà bản trích văn bản bị thiếu. Mỗi nhận định học vụ vẫn cần được đối chiếu với đoạn nguồn cụ thể. |

Ví dụ, câu **“Giải tích 3 có bao nhiêu tín chỉ?”** với ngành Toán `QD3565-2023` trả về **4 tín chỉ** cho `MAT2304` qua tra cứu F2 trực tiếp. Cùng mã môn tại ngành Khoa học dữ liệu `QD3569-2023` là **2 tín chỉ**. Với loại câu hỏi này, xác định đúng ngành và phiên bản quyết định đáp án. [Dữ liệu F2 của bản v4](../data/hus/rag/releases/hus-data-20261111-v4/f2_records.jsonl)

## Thứ tự đề xuất

1. **Sửa ràng buộc nguồn và 6 ca F2 đang lỗi.** Kiểm tra yêu cầu sai phiên bản, yêu cầu PDF khi chỉ có bản web, và câu hỏi gộp tín chỉ với tiên quyết khi bật hoặc tắt AI.
2. **Gom cách trả lời dùng chung cho Workspace và demo.** Kiểm tra lại câu hỏi nối tiếp, đổi ngành và fallback khi lỗi nhà cung cấp. Hai giao diện có thể dùng chung phần trả lời trong khi Workspace quản lý phiên và lịch sử.
3. **So sánh BM25 và hybrid hiện có trên cùng bộ câu F1/F3 của cả bốn ngành.** Đo tỷ lệ tìm đúng nguồn trong top 5, độ trễ p95 và số câu trả lời sai phạm vi. Lần đo trên bộ phát triển trước đây cho kết quả **55/56 với BM25, 56/56 với hybrid**, cùng với độ trễ tìm kiếm cao hơn ở hybrid. [Kết quả đối chứng](RAG_HYBRID_V5_2026_11_10.md)
4. **Thử từng thay đổi theo lỗi còn lại.** Nếu bỏ sót nguồn, thử một lần tìm lại. Nếu tài liệu quan trọng bị mất thông tin khi trích xuất, thử bổ sung ảnh cho các ca đó. Khi có tên model Gemini Embedding cụ thể, thử trên cùng bộ câu hỏi và đo thêm độ trễ, chi phí.
