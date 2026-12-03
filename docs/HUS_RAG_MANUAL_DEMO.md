# Kịch bản demo chatbot HUS — 6 phút

Phạm vi đồ án sinh viên, cập nhật **03/12/2026**. Kịch bản Gemini dùng
snapshot **`hus-data-20261111-v4`**, `grounded_rag` và Hybrid trên Windows
64-bit/Python 3.11. Kịch bản offline dùng cùng snapshot với `legacy` và BM25.
[Báo cáo phân hệ](HUS_RAG_PROJECT_REPORT.md) · [Quickstart](HUS_RAG_QUICKSTART.md).

## 1. Chuẩn bị trước buổi trình bày

Cài theo quickstart. Tại thư mục gốc dự án, tiền kiểm Hybrid trước buổi
trình bày. Lệnh `--check` dùng tài nguyên local và chạy được khi chưa có key.

```powershell
.\.venv-hybrid\Scripts\python.exe -X utf8 -m tools.run_hus_llm --retrieval hybrid --check
```

Khi `actual_mode` là `hybrid` và nhóm đã chuẩn bị key backend, mạng cùng hạn
mức demo, khởi động cấu hình mặc định:

```powershell
.\.venv-hybrid\Scripts\python.exe -X utf8 -m tools.run_hus_llm
```

Kiểm `/hus/config` có `answer_policy="grounded_rag"`, `retrieval_mode="hybrid"`
và `llm_auto=true`. Launcher tự dùng key đã lưu trên backend. Bảng ở mục 3
có bốn câu có thể gửi lên Gemini, tối đa một lời gọi cho mỗi lượt đã định.

Để diễn tập offline hoặc trình bày ở máy chưa có Hybrid, chạy bằng `.venv`:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag
```

Mở **http://127.0.0.1:8011/**. Nếu đổi cổng bằng `--port 8012`, mở cổng8012.
Giữ terminal, Ctrl+C để dừng. Không mở file HTML trực tiếp.

Launcher offline tắt LLM. **F3 hiển thị hồ sơ AI tham khảo đã lưu** khi người dùng bật
quyền F3. Thành viên có thể dùng trình duyệt đang có trên máy.

Trong **Danh mục câu hỏi**, mở một nhóm F1, F2, F3 hoặc Hướng dẫn, rồi bấm câu hỏi để gửi.
Có thể tìm theo tên, mã môn hoặc nội dung câu hỏi bằng tiếng Việt không dấu.
F1 ghi phiên bản và hệ của nguồn. F2 và F3 dùng chương trình đã chọn.

Bản chạy trong Workspace mở qua tab **Tra cứu thông tin** của ứng dụng chính.
Các bước và số liệu trong kịch bản này được ghi trên demo độc lập.

Chuẩn bị sẵn [bộ 30 câu](RAG_STUDENT_CONTENT_30_LIVE_2026_11_14.md) và
[lượt Gemini focused](RAG_FOCUSED_LIVE_2026_11_19.md) để mở ở phút cuối.

## 2. Trình bày RAG và giao diện — không tiêu call Google

| Thời gian | Thao tác | Nội dung giải thích/kỳ vọng |
| --- | --- | --- |
| 0:00–0:40 |Giới thiệu bốn ngành và chọn KHMTTT |“Chatbot tra thông tin ngành, dữ kiện chương trình và nội dung môn từ dữ liệu đã lưu.” Chỉ rõ ngành/phiên bản đang chọn. |
| 0:40–1:30 | Hỏi “Cho em hỏi cơ hội nghề nghiệp ngành KHMTTT như thế nào?” | F1 trả về các hướng nghề nghiệp. Mở nguồn DOCX, chỉ rõ phiên bản/hệ của tài liệu và trạng thái xác minh. |
| 1:30–2:20 | Đổi sang Toán học, hỏi “MAT2300 có bao nhiêu tín chỉ?” | F2 hiển thị **4 tín chỉ**. Mở PDF trang 9 và đối chiếu mã môn, tên môn, tín chỉ. |
| 2:20–2:50 | Hỏi “Tiên quyết MAT2300 là gì?” | Ô nguồn trống. Hệ thống trả **chưa rõ từ nguồn**. |
| 2:50–3:40 | Đổi KHMTTT, hỏi “Mục tiêu MAT1204?” khi quyền F3 đang tắt. Bật “Cho phép kiến thức AI tham khảo” rồi hỏi lại. | Lần đầu nhắc bật quyền. Lần sau hiện mục tiêu tham khảo và nhãn **kiến thức AI**. |
| 3:40–4:20 | Bấm **Chat mới** rồi hỏi “Môn đó có bao nhiêu tín chỉ?” | Chatbot hỏi lại môn vì phiên mới chưa có ngữ cảnh học phần. |
| 4:20–4:50 | Đổi sang KHDL | Hội thoại và nguồn của ngành cũ được xóa, quyền F3 tắt lại. |
| 4:50–6:00 | Mở kết quả Gemini đã lưu | Giải thích bảng dưới và phân biệt lượt demo offline, câu dùng Gemini, lỗi, fallback và đối chứng. |

| Lượt đã lưu | Dùng đầu ra Gemini | Lỗi | Fallback | Đối chứng không gọi model |
| --- | ---: | --- | ---: | ---: |
| Bộ 30 câu | 23/24 call | 1 đầu ra F2 bị từ chối, chính là ca fallback | 1 | 6 |
| `focused` ngày 19/11 | 3/3 call | 0 | 0 | 2 |

Giữ phần trả lời gọn. Nếu câu trả lời dài hoặc dữ liệu khác kỳ vọng, ghi nguyên
câu hỏi/ngành/phiên bản/kết quả, dùng mục lỗi thực tế bên dưới; không chỉnh đáp
án tại chỗ để khớp kịch bản.

## 3. Kịch bản trên cấu hình Gemini mặc định

Đây là đoạn **tùy chọn**, không tự chạy khi đọc tài liệu. Trong phiên làm việc
với trợ lý, mọi budget test trước đã dùng hết; trợ lý chỉ thực hiện call mới sau
khi thống nhất số call. Thành viên sử dụng app trực tiếp chịu quota/chi phí của
project Google đã cấu hình, cần dự trù trước buổi demo.

| Thời gian | Câu hỏi hoặc thao tác | Điều cần đối chiếu |
| --- | --- | --- |
| 0:00–0:45 | Mở trang, chỉ ngành và phiên bản, xem chế độ tự động | Hybrid kết hợp BM25 và ChromaDB. Mỗi lượt gửi câu hỏi cùng bằng chứng phù hợp. |
| 0:45–2:00 | Chọn Toán học và hỏi “Chương trình hệ tiên tiến năm 2008 của ngành Toán học đặt mục tiêu đào tạo ra sao?” | F1 dùng PDF đúng năm và hệ. Mở nguồn và đối chiếu một ý. Thông tin mô tả bản tài liệu lưu. |
| 2:00–2:50 | Đổi KHMTTT và hỏi “Mục tiêu đào tạo hệ chuẩn năm 2023 theo tệp DOCX của ngành KHMTTT như thế nào?” | F1 mở đúng DOCX hệ chuẩn 2023. Ghi nhận nếu giao diện yêu cầu chọn nguồn trước. |
| 2:50–4:10 | Bật quyền F3. Hỏi “Môn nào trong ngành dạy cách kết hợp các bản ghi từ hai bảng dữ liệu dựa trên cột khóa chung, và cơ chế đó hoạt động thế nào?” | F3 giải thích JOIN của MAT3507 và hiện **kiến thức AI · tham khảo**. Nội dung này dùng để tìm hiểu môn. |
| 4:10–5:10 | Hỏi tiếp “Thế môn đó có mấy tín chỉ và cần học trước môn nào?” | F2 dùng ngữ cảnh MAT3507. Đối chiếu **4 tín chỉ**, mã tiên quyết **MAT2505** và dòng nguồn **PDF trang 11** của KHMTTT 2023. |
| 5:10–6:00 | Mở kết quả diễn tập 429 và tổng kết giới hạn | F1 theo bản lưu, F2 theo hồ sơ chương trình đã chọn, F3 là kiến thức AI tham khảo. Trình bày trạng thái của mỗi lượt đã chạy. |

**AI hiểu câu hỏi** ở F2 nghĩa là Gemini chọn cách tra và backend dựng
dữ kiện từ nguồn. **AI diễn đạt từ nguồn** hoặc **AI diễn đạt** cho biết
hệ thống dùng văn bản sinh của F1/F3. Nếu gặp **429**, hệ thống chuyển sang
`legacy` offline trên cùng chế độ truy xuất và ngừng gọi Gemini trong
process đang chạy. Có thể tiếp tục phần offline trong mục 2. Kịch bản chạy
thật chỉ cần một trong hai ví dụ F1 nếu muốn giảm số lượt gọi.

### Minh họa chọn nguồn với focused

Để làm thêm một ca offline, khởi động lại bằng launcher RAG và thêm
`--answer-policy focused`. Chọn KHMTTT và hỏi “Ngành KHMTTT có thể học tiếp
sau đại học như thế nào?”. Chọn tài liệu hệ chuẩn **2023** trong danh sách rồi
kiểm tra câu trả lời giữ đúng nguồn đã chọn. Có thể dùng ca này thay phần
câu ngoài phạm vi trong kịch bản chính. [Đáp án đã lưu](RAG_FOCUSED_LIVE_2026_11_19.md).

## 4. Giải thích khi lỗi hoặc không có mạng

| Hiện tượng | Cách trình bày |
| --- | --- |
| Không có key/backend Gemini |Dùng phần RAG offline và kết quả live đã lưu, nói rõ đâu là trực tiếp/đâu là bằng chứng lịch sử. |
| Checkbox AI bị khóa |Launcher offline luôn tắt LLM. Chỉ đổi sang profile Gemini nếu buổi demo cần và đã chuẩn bị key/quota. |
| Quyền401/403 |Profile tự động báo lỗi, không thay bằng offline; không công khai key hoặc tự đổi billing. |
| Hạn mức429 |Chuyển RAG offline và ngừng gọi đến khi restart; thử lại Gemini sau khi hạn mức hồi phục. |
| Timeout/mạng/503 |Profile tự động báo lỗi, không tự chuyển offline. Có thể chủ động dừng rồi chọn launcher RAG cho buổi demo offline. |
| Model output bị validator chặn |Báo lỗi, không trả output bị chặn hoặc thay bằng offline trong profile tự động. |
| Thiếu bằng chứng |Hỏi lại/làm rõ hoặc báo chưa có thông tin, không tự dựng citation. |

Không cần cố tình gọi Google bằng key sai để minh họa lỗi. Có thể mở dòng
`SV30-003` trong [run cũ](RAG_STUDENT_CONTENT_30_LIVE_2026_11_14.md): fallback vẫn
trả4 tín chỉ. Sau đó mở [xác nhận riêng sau sửa](RAG_F2_PROMPT_CONFIRMATION_2026_11_14.md)
để giải thích thay đổi; không gộp thành24/24 của lượt đo cũ.

## 5. Checklist nhóm điền sau khi thực hiện

Các ô dưới đang để trống/chưa kiểm. Người thật điền tên/ngày/kết quả; tài liệu
không tự xác nhận nhóm hoặc máy khác đã chạy thành công.

| Nội dung | Kết quả thực tế | Người/ngày | Ghi chú lỗi |
| --- | --- | --- | --- |
| Nhận đủ source và cài đúng Python3.11/venv |Chưa điền | | |
| Cài dependency và chạy `--check` |Chưa điền | | |
| Thử F1, đối chiếu đúng năm/hệ và mở PDF/DOCX |Chưa điền | | |
| Thử F2, đối chiếu tín chỉ và tiên quyết với dòng nguồn |Chưa điền | | |
| Thử F3 bật/tắt quyền, kiểm nhãn AI và hỏi tiếp F2 |Chưa điền | | |
| Review30 câu đúng/đủ ý/dữ kiện/citation |Chưa điền | | |
| Nếu có demo Gemini: key/backend, quota và số call dự kiến |Chưa điền | | |
| Xử lý lỗi/fallback và dừng server sau demo |Chưa điền | | |

Nếu thành viên khác gặp lỗi, ghi: hệ điều hành/kiến trúc, phiên bản Python,
lệnh đã chạy, mã lỗi an toàn và câu hỏi/ngành/phiên bản. Không đính kèm key,
file secret hoặc bảng điểm.

Khi rà soát, mỗi bạn ghi một nhận xét cho từng loại F1/F2/F3. Đánh dấu
**đúng ý**, **đủ ý**, **đúng dữ kiện** và **đúng nguồn hoặc nhãn AI**.
Với F1, ghi năm, hệ và tài liệu đã đối chiếu. Với F2, kiểm số, mã và dòng
nguồn. Với F3, kiểm nội dung đúng môn và giữ nhãn tham khảo. Ghi riêng
`used`, lỗi và fallback cho các lượt đã bật Gemini.

## 6. Kết quả chạy thử local

**Diễn tập 03/12/2026 trên `b29689d`.** Chromium chạy đủ sáu lượt trên
`grounded_rag` + Hybrid v4 với Gemini giả lập. F1 mở PDF hệ tiên tiến
2008 và DOCX hệ chuẩn 2023. F3 giải thích JOIN với nhãn tham khảo. Câu F2
nối tiếp trả MAT3507, 4 tín chỉ và mã tiên quyết MAT2505, kèm PDF trang
11. Ba liên kết nguồn kiểm trong lượt này đều trả HTTP 200. Sau phản hồi
429 ở lượt thứ năm, lượt thứ sáu dùng dữ kiện offline và số lần gọi
provider giả lập giữ nguyên ở 5.

Phương án offline qua **50 ca Chromium** gồm kiểm cách ly khi đổi ngành.
`--check` đạt **20 ca API, 2.124 mục gợi ý và 4 hash nguồn**. Hai phương
án dùng **0 lời gọi Gemini thật**. Trong lần diễn tập Hybrid chạy song
song với bộ kiểm offline, ca JOIN ngoài menu mất khoảng 48 giây để dựng
ngữ cảnh. Câu kiểm theo mã môn trong mục 2 hoặc kết quả đã ghi có thể dùng
khi cần giữ thời lượng.

Ngày 19/11, kịch bản chính chạy **7 lượt hỏi trên Chromium**. Đã kiểm hash
nguồn DOCX/PDF trả qua API, nhãn AI của F3 và thao tác đổi ngành. `--check`
đạt **20 ca API, 2.124 câu menu và 4 hash nguồn**. Lượt chạy thử có 0 lời
gọi Google.

Sáu test Chromium liên quan đạt, gồm chọn nguồn `focused`, chế độ Gemini tự
động, lỗi dịch vụ, lỗi kiểm đầu ra và fallback 429. Các test gọi Gemini dùng
provider giả lập. Có cảnh báo deprecation từ dependency.

Nhóm điền checklist khi chạy trên máy thành viên và đối chiếu đáp án với
nguồn. [Bằng chứng cài đặt trước đây](RAG_UI_QUICKSTART_2026_11_14.md) ·
[Bảng 12 câu ngoài menu](RAG_STUDENT_CONTENT_FOLLOWUP_2026_11_19.md).
