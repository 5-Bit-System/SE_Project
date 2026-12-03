# Xác nhận Grounded RAG với Gemini — 03/12/2026

Đã dùng **16/17 lượt được duyệt** trên `.venv-hybrid`, với
`grounded_rag`, `gemini-3.5-flash-lite` và snapshot
`hus-data-20261111-v4`. Mã chạy như bản `b29689d`. Checkout
`1273f7a` chỉ khác bản đó ở ba tài liệu. Hybrid dùng index
`1188901040ec83539b3c0ffe72991bd6feb8cf2737610d9ece922ebaa60d43c6`.

Mỗi prompt gửi đi được đối chiếu hash đã ghim. Lượt chạy giữ trần 1.024
token đầu ra và khoảng cách tối thiểu 5 giây giữa các lời gọi. Google
trả **16 HTTP 200**, app trả **15 HTTP 200** và **1 HTTP 502**. Trong
15 lượt app trả thành công, **12** có đáp án và **3** báo thiếu dữ liệu
hoặc thao tác chưa hỗ trợ đúng kỳ vọng. Có **4** lượt dùng văn bản sinh
F1/F3 và **11** lượt dùng kết quả hiểu câu hỏi. Không có 429 hoặc fallback.

| Ca | Kết quả và đối chiếu |
| --- | --- |
| G001 · “nêu” | MAT2300 có **4 tín chỉ**, PDF trang 9. |
| G004 · “cơ khí” | MAT1076 có **3 tín chỉ**, PDF trang 9. |
| G011 · tên rút gọn | “Hệ điều hành” khớp MAT3550E, **3 tín chỉ**, PDF trang 11. |
| G019 · tên chứa “đánh giá” | Khớp MAT3552E. Có mã môn, **3 tín chỉ** và dữ kiện chương trình kèm PDF trang 11. Câu trả lời khá dài với câu chỉ nêu tên môn. |
| G021 · thiếu một trường | PES1000 có **4 tín chỉ** và báo thiếu số giờ. Gắn nguồn tín chỉ. |
| G022 · thiếu toàn bộ trường hỏi | CME1000 báo thiếu dữ kiện giờ học. App trả `no_information`. |
| G044 lượt 1 | MAT2304 có tên tiếng Anh *Analysis 3*, PDF trang 9. |
| G044 lượt 2 | Câu nối tiếp về chủ đề giữ đúng MAT2304 và dùng hồ sơ AI tham khảo. |
| G044 lượt 3 | Google trả 200. Bộ kiểm ứng dụng từ chối đầu ra với `output_rejected` (HTTP 502), nên lượt thật chưa trả tổng tín chỉ. Ledger không có nguyên nhân validator chi tiết. |
| G044 lượt 4 | Bỏ qua vì ngữ cảnh bộ chạy ghi nhận không khớp ngữ cảnh ghim. Chưa có kết quả live cho lượt này. |
| G052 · tên nhóm | Chọn V.2.3, tối thiểu **15 tín chỉ nếu chọn**, nguồn liệt kê **36**. |
| G058 · số môn để tốt nghiệp | Báo chưa xác định số môn cá nhân phải học. Câu trả lời vẫn nhắc **90** như quy mô danh mục, không dùng số đó làm yêu cầu tốt nghiệp. Số này xuất hiện trong lời giải thích của model mà không kèm nguồn. |
| G059 · danh mục có lọc | Báo chưa hỗ trợ lọc môn bắt buộc theo tín chỉ. Không in cả danh mục. |
| G060 · hai nhóm | V.2.1 và V.2.2 đều yêu cầu tối thiểu **15 tín chỉ nếu chọn**. Giữ riêng quy mô liệt kê **39** và **48**. |
| G067 · F1 PDF năm 2015 | Dùng bản Toán tin hệ chuẩn 2015, trang PDF 4–5. Văn bản trả lời sạch, trích dẫn API giữ nguyên đoạn gốc. |
| G068 · F1 hệ tiên tiến | Dùng đúng PDF Toán học **2008**, hệ tiên tiến, trang 6–7. |
| G072 · JOIN không nêu mã môn | Xác định MAT3507. Dẫn đúng đoạn “Truy vấn và phép nối” và giữ nhãn AI tham khảo. |

Google báo **77.413 token đầu vào**, **2.681 token đầu ra** và **80.094
token tổng**. Trung vị thời gian lời gọi provider là **2,195 giây**.
Trung vị thời gian đo qua `/hus/chat` là **5,4065 giây**, gồm truy xuất,
kiểm đầu ra và bất kỳ thời gian chờ để giữ nhịp gửi. G072 mất **18,016
giây** qua API. Đây là số đo cục bộ của bộ ca đã chọn.

Chuỗi G044 mới xác nhận được hai lượt đầu bằng Gemini thật. Bộ chạy chỉ
ghi header xóa ngữ cảnh khi app trả 200, nên chưa biết header của phản hồi
502 thật. Lượt giả lập riêng cho G044 lượt 3 trả đúng **135 tín chỉ** khi
đầu ra hợp lệ. App gửi header xóa ngữ cảnh cả trong ca giả lập hợp lệ và
ca giả lập bị từ chối. Hai ca giả lập dùng 0 lời gọi thật và không xác
định nguyên nhân cụ thể của lần từ chối live.

Đối chiếu trên là kiểm chức năng, dữ kiện và nguồn của các lượt đã chạy.
Phần đọc nội dung của nhóm vẫn thực hiện theo
[kịch bản nghiệm thu](HUS_RAG_MANUAL_DEMO.md).

## Chẩn đoán offline G044 trước lượt đo tiếp theo

Đã dựng lại đúng prompt ghim cho lượt 3 và lượt 4 trên Hybrid v4. Đầu ra
F2 hợp lệ chọn `program_credits` trả **135 tín chỉ** và nguồn chương
trình. Bốn đầu ra giả lập sau đều bị từ chối qua API:

| Đầu ra giả lập | Giai đoạn | Nhãn |
| --- | --- | --- |
| Mang theo mã MAT2304 trong `used_course_codes` mà thiếu trường cấp môn | `output_ids` | `selection_shape` |
| Dùng tên trường tổng tín chỉ ngoài danh sách schema | `output_schema` | `schema_f2_fields` |
| Đặt `program_credits` trong `f2_course_fields` | `output_schema` | `schema_course_fields` |
| JSON thiếu phần kết thúc | `output_json` | Không có nhãn con |

API gửi header xóa ngữ cảnh cho cả năm biến thể. Bộ chạy đã đọc header
trên cả HTTP 200 và 502. Với ngữ cảnh đã xóa, lượt 4 dùng đúng prompt
ghim và trả lời làm rõ. Bộ chạy chỉ lưu giai đoạn và nhãn validator,
không lưu đầu ra bị từ chối. Các kết quả đều dùng **0 lời gọi Gemini
thật**. **162 test Python** và Ruff đạt. Lượt live cũ thiếu nhãn chi tiết
nên nguyên nhân cụ thể của G044 lượt 3 vẫn chưa xác định.

## Xác nhận lại G044 lượt 3 bằng Gemini

Ngày 03/12/2026, đã dùng **1/1 lời gọi** với `gemini-3.5-flash-lite`,
`grounded_rag` và Hybrid v4. Bộ chạy dựng lại ngữ cảnh MAT2304 đã xác
nhận từ lượt trước và đối chiếu hash trước khi gửi.

| Hạng mục | Kết quả |
| --- | --- |
| Google / ứng dụng | HTTP 200 / HTTP 200, `interpretation.used=true`, không fallback, không có nhãn từ chối. |
| Đáp án F2 | **135 tín chỉ** theo chương trình Toán học hệ chuẩn `QD3565-2023`, áp dụng từ khóa 2022 theo bản ghi nguồn. |
| Nguồn | `canonical_f2`, `evidence/canonical_f2.json`, `/tables/curricula/3`, trạng thái `draft_unverified`. |
| Ngữ cảnh | API gửi `X-HUS-Reset-Course-Context: 1`; bộ chạy ghi ngữ cảnh môn tiếp theo là `null`. |
| Độ trễ và token | Google 5,110 giây, API cục bộ 5,204 giây; 4.454 token đầu vào và 97 token đầu ra, tổng 4.551. |

- Checkout `1273f7acae77d78686bc665816d69bbe00b4c020`, snapshot `hus-data-20261111-v4`.
- Index `1188901040ec83539b3c0ffe72991bd6feb8cf2737610d9ece922ebaa60d43c6`.
- Prompt 14.541 ký tự, SHA-256 `189799e6cfb2594f2c24c2707f85e8cf75599a623ac55b9eefebffa1d3ab640b`, trần 1.024 token đầu ra.

Lượt chạy lại không tái hiện HTTP 502. Nguyên nhân của lỗi cũ vẫn chưa
xác định.

## Xác nhận G044 lượt 4 bằng Gemini

Ngày 03/12/2026, dùng **1/1 lời gọi mới** để hỏi “Còn tiên quyết của nó?”
với ngữ cảnh môn đã xóa theo phản hồi thật của lượt 3. Giữ nguyên checkout,
snapshot, index, `grounded_rag` và model của lượt 3. Prompt 19.802 ký tự có
SHA-256 `3e27d50dd64e81ddf02cdd9943920a65ccf75241e7d5cf8a4debb3e0d3bb84f0`,
với trần 1.024 token đầu ra.

| Hạng mục | Kết quả |
| --- | --- |
| Google / ứng dụng | HTTP 200 / HTTP 200, `interpretation.used=true`, không fallback, không có nhãn từ chối. |
| Phản hồi | `needs_clarification`. Chatbot hỏi học phần nào và đề nghị cung cấp mã hoặc tên môn để tra tiên quyết. |
| Ngữ cảnh và nguồn | Ngữ cảnh trước và sau lượt 4 đều là `null`. Phản hồi làm rõ không có dữ kiện hoặc trích dẫn. |
| Độ trễ và token | Google 5,50 giây, API cục bộ 15,75 giây. 6.057 token đầu vào và 142 token đầu ra, tổng 6.199. |

Kết quả G044 hiện có đủ bốn lượt thật qua ba lần chạy. Lượt 1–2 thuộc
bộ ban đầu, lượt 3–4 được xác nhận bằng hai phép kiểm riêng.
