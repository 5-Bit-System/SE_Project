# Chatbot HUS — Tiến độ và các bước tiếp theo

Cập nhật **02/12/2026** · Nhánh **`hus-llm-rag`** · Phạm vi **đồ án sinh viên**.

## 1. Phạm vi

Chatbot trả lời bằng tiếng Việt cho bốn ngành Toán học, Toán tin, Khoa học
máy tính và thông tin, Khoa học dữ liệu. Công việc trên nhánh này giới hạn ở
luồng HUS RAG–LLM, kiểm thử và tài liệu liên quan. Tài khoản, bảng điểm, tư vấn
môn và phần dùng chung của dự án nằm ngoài phạm vi. Thiết kế lưu hội thoại và
số liệu LLM bằng PostgreSQL dành cho giai đoạn mở rộng.

**Luồng chính là người dùng tự gõ câu hỏi.** Menu chỉ gợi ý cách hỏi và nội
dung có thể tra. Với câu tự gõ, chatbot xác định ý hỏi, ngành, học phần và
ngữ cảnh nối tiếp để tìm bằng chứng phù hợp.

## 2. Luồng hiện tại

| Nhóm | Dữ liệu và cách trả lời |
| --- | --- |
| **F1 — Thông tin ngành** | Tra tài liệu theo ngành, hệ và phiên bản, rồi trả lời kèm nguồn. |
| **F2 — Dữ kiện học phần** | Tra bản ghi theo ngành, phiên bản và mã môn để lấy tín chỉ, tiên quyết, số giờ hoặc danh mục. |
| **F3 — Nội dung môn** | Dùng hồ sơ tham khảo khi người dùng bật quyền F3, hiển thị nhãn **kiến thức AI · tham khảo**. |

Release hiện dùng là `hus-data-20261111-v4`. Hybrid kết hợp BM25 và ChromaDB
cho F1/F3. Demo giữ mã môn đã xác định trong tab để hiểu câu nối tiếp và xóa
ngữ cảnh khi đổi ngành, phiên bản hoặc mở chat mới. [Hybrid v4](RAG_HYBRID_V4_2026_11_14.md).

- **Phân vai mặc định theo chế độ chạy:**
  - **Khi bật Gemini (`tools.run_hus_llm`):** mặc định dùng **`grounded_rag`**
    và **`--retrieval auto`** ([run_hus_llm.py](../tools/run_hus_llm.py),
    [retrieval_profile.py](../app/hus/retrieval_profile.py)) — tự động bật
    **`hybrid` (BM25 + E5 ChromaDB)** khi môi trường Python đang chạy có sẵn thư
    viện vector, chỉ mục v4 và cache `.cache/hus/multilingual-e5-small` (như
    `.venv-hybrid`), hoặc tự lùi về **`lexical` (BM25)** khi chạy trên `.venv`
    nhẹ / unit test thiếu index. Luồng truy xuất ứng viên F2 và đoạn F1/F3 theo
    phạm vi trước, rồi dùng một lượt Gemini đọc hiểu câu hỏi gốc. Với F2, Gemini
    chọn trường theo từng mã môn (`f2_course_fields`), backend dựng dữ kiện và
    nguồn từ bản ghi đã chọn. Khi gặp HTTP 429, luồng tự lùi về `legacy` offline;
    lỗi dịch vụ hoặc đầu ra khác được báo trên giao diện. `/hus/config` trả rõ
    `retrieval_mode` và `answer_policy` đang chạy; giao diện ghi **AI hiểu câu hỏi**.
  - **Khi chạy offline không key (`tools.run_hus_rag`) và mặc định nội bộ khi
    tắt LLM:** giữ **`legacy` + `lexical`** ([run_hus_rag.py](../tools/run_hus_rag.py),
    [hus_service.py](../app/services/hus_service.py)). Trên `tools.run_hus_llm`
    vẫn có thể ép `--retrieval lexical|hybrid` và `--answer-policy legacy|focused`
    khi muốn đối chiếu hoặc chọn nguồn cụ thể.

## 3. Kết quả kiểm chứng

| Lượt kiểm | Kết quả |
| --- | --- |
| **Audit offline sau sửa** | **77/77** khi kết hợp 65 ca API độc lập và 12 lượt Chromium có ngữ cảnh tab. Chạy cả bộ qua API độc lập đạt **72/77**. [Báo cáo QA](../reports/hus_llm_qa_audit.md). |
| **100 ca biên ngày 01/12** | Hybrid v4 dùng **61 lời gọi Gemini**, có **52 lượt dùng đầu ra**, **4 lượt bị chặn ở bước hiểu ý định**. Lượt offline cùng bộ có **49 lượt trả lời**. [Báo cáo và kết quả từng câu](../reports/hus_llm_qa_100_20261201.md). |
| **`grounded_rag` ngày 02/12** | Backend dựng F2 kể cả khi Gemini ghi sai số sau nhãn `Số tín chỉ:` hoặc đảo số giữa hai môn. **310 test Python**, **15 test JavaScript**, Ruff và tiền kiểm lexical đạt. **0 lời gọi Gemini thật**. [Kiểm thử](../tests/hus/llm/test_grounded_rag_policy.py). |
| **100 ca bẫy & tìm bug ngày 02/12 (`G001`–`G100`)** | Chạy thật `grounded_rag` + `hybrid` + `gemini-3.5-flash-lite` trên **100 ca (114 lượt, 24 lượt UI Chromium)**: **113/113 lời gọi Google HTTP 200** (0 lỗi 429), **47 lượt trả lời** (so với **31** ở `legacy` offline), **0 sai lệch dữ kiện F2** trên 51 trường kiểm tự động, phát hiện **24 lượt app trả HTTP 502** và các lỗi biên cụ thể kèm hướng sửa bên dưới. |

**Kiểm 16 câu tự gõ bằng BM25 và Hybrid trên cùng v4.** Bộ câu có đồng
nghĩa, lỗi gõ, hỏi nối tiếp, hỏi gộp, phủ định và điều kiện. Kết quả theo từng bước

| Bước | Quan sát |
| --- | --- |
| **Truy xuất** | Cả hai chế độ có MAT3507 cho “Databases” và lỗi gõ nhẹ, thiếu MAT3507 với “Databsez” và câu chỉ mô tả lưu, truy vấn dữ liệu theo bảng. Hybrid lấy được đoạn nghề nghiệp cho “Ra trường làm ở đâu?” ở các nguồn chưa rõ phiên bản. Đoạn F3 về JOIN xuất hiện khi có mã MAT3507. Khi hỏi JOIN theo ý mà thiếu tên/mã môn, cả hai chế độ chưa lấy được đoạn này. |
| **Hiểu ý** | Khi có MAT3507 nhưng mô phỏng model chọn HUS1023, backend trả dữ kiện đúng của HUS1023. Đây là lỗi chọn môn được mô phỏng. Cần đo Gemini thật để biết model chọn thế nào với các ứng viên này. |
| **Dựng đáp án và guard** | Cùng câu gõ sai, khi model giả lập chọn đúng MAT3507, backend trả 4 tín chỉ dù văn bản model ghi 999. Chỉ tra tên Việt/Anh nay có thể dùng “khi” hoặc “nếu” làm dẫn nhập. Các ca học lại, miễn thực hành, quy đổi, chuyển ngành, phủ định tín chỉ và hỏi gộp dữ kiện có điều kiện vẫn được chặn. |

Đã sửa bước kiểm hồ sơ khi quyền F3 tắt để dùng `top_k=5` của Hybrid. Nội dung
F3 vẫn nằm ngoài prompt khi quyền tắt. **321 test Python** và Ruff đạt. Lượt
kiểm dùng **0 lời gọi Gemini thật**.

**Đối chiếu truy xuất trước–sau.** Chạy lại 11 câu trên mỗi chế độ BM25 và
Hybrid, cùng release v4. Với “Databsez”, MAT3507 từ vắng mặt lên vị trí 1 trong
ứng viên F2. Đoạn JOIN cũng lên vị trí 1 khi hỏi theo mô tả thiếu mã môn, nhờ
từ đồng nghĩa F3 đã có. Ca chỉ mô tả chức năng môn vẫn thiếu ứng viên F2 phù
hợp. Kiểm đối chứng mã lạ, khác ngành và quyền F3. **324 test Python** và Ruff
đạt, với **0 lời gọi Gemini thật**.

**A/B Gemini thật ngày 02/12.** Sau khi tiền kiểm lại, chạy 7 câu trên mỗi
chính sách, cùng Hybrid v4 và KHMTTT. Dùng đủ **9/9 lượt Gemini**, tất cả nhận
HTTP 200 từ Google. Độ trễ dưới đây chỉ tính lời gọi Gemini. Có 0 fallback
429 live. Tiền kiểm mô phỏng 429 xác nhận cả hai chính sách vẫn trả *Databases*.

| Chính sách | Lượt gọi | Dùng hiểu ý | Dùng diễn đạt | HTTP 502 của app | Trung vị Gemini |
| --- | ---: | ---: | ---: | ---: | ---: |
| `legacy` | 3 | 1 | 2 | 0 | 0,891 giây |
| `grounded_rag` | 6 | 2 | 1 | 3 | 1,422 giây |

`legacy` trả đúng tên *Databases* kèm PDF trang 11 và trả một vị trí giảng
dạy từ nguồn CLC chưa rõ phiên bản. `grounded_rag` hỏi lại nguồn nghề nghiệp,
nhận đúng môn cho câu F3 nhưng chọn đoạn về khóa thay cho JOIN, và báo thiếu
quy định tính tín chỉ khi học lại. Ba câu F2 của `grounded_rag` bị
`output_rejected`; log API chưa chỉ rõ bước từ chối. Giữ mặc định `legacy`.
Nhật ký và bảng từng câu nằm trong `.cache/hus/policy_ab_20261202_r3`.

**Ca mô tả chức năng môn.** V4 có tên tiếng Việt, tiếng Anh và số giờ của
MAT3507, còn mô tả nội dung nằm ở F3 tham khảo. Với câu chỉ mô tả chức năng,
backend `grounded_rag` hỏi lại tên hoặc mã khi ứng viên F2 chỉ khớp từ rời.
Hồi quy ca này với quyền F3 bật và tắt. **326 test Python** và Ruff đạt.
Lượt live ở trên dùng code trước thay đổi này.

**Chẩn đoán F2 và kiểm chủ đề F3.** Log backend của `grounded_rag` ghi nhãn
`stage` và `issue` từ danh sách cố định. Kiểm giả lập ba câu F2 đã đo để
xác nhận log phân biệt lỗi schema, lẫn cách khai báo môn và mã ngoài ứng viên.
Kết quả live cũ chỉ có `output_rejected`, nên nguyên nhân từng ca vẫn chưa rõ.
Với câu JOIN, đáp án phải dẫn đoạn “Truy vấn và phép nối” và nêu phép nối.
Đoạn “Mô hình quan hệ và khóa” vẫn dùng được khi hỏi trực tiếp về khóa. Khi
tắt quyền F3, prompt loại nội dung và ID chủ đề F3. Tiền kiểm mới trên Hybrid
v4 đủ 14 lượt đối chiếu và 2 ca 429 giả lập, xác nhận ca JOIN dùng đúng đoạn.
**434 test Python** và Ruff đạt. Lượt này dùng **0 lời gọi Gemini thật**.

**Đo lại Gemini thật ngày 02/12.** Đã dùng đủ **4/4 lượt** trên `grounded_rag`
và Hybrid v4. Google trả HTTP 200 cả bốn lượt, với 0 fallback 429. Trung vị
thời gian gọi Gemini là **1,063 giây**. Các ca F2 vẫn trả HTTP 502 ở app.

| Ca | Kết quả đối chiếu |
| --- | --- |
| AB01 · Tên môn gõ sai | `output_schema/wire_schema`. Log xác định bước kiểm schema, chưa chỉ rõ trường sai. |
| AB02 · So sánh tín chỉ hai môn | `output_ids/mixed_course_selection`. Đầu ra dùng đồng thời hai cách khai báo môn. |
| AB03 · Hỏi tiếp tên tiếng Anh | `output_ids/mixed_course_selection`. Đầu ra dùng đồng thời hai cách khai báo môn. |
| AB05 · JOIN | Trả lời đúng phép nối hai bảng qua cột chung và dẫn đúng đoạn “Truy vấn và phép nối” của MAT3507, có nhãn tham khảo AI. |

Bảng từng câu nằm trong `.cache/hus/grounded_live_recheck_20261202_r1/review.csv`.

**Prompt F2 đã sửa offline.** Gemini chỉ dùng `f2_course_fields` để chọn
trường cho từng mã môn. `used_f2_fields` dành cho dữ kiện cấp chương trình.
Hai ví dụ JSON riêng minh họa từng trường hợp. Backend giữ kiểm phạm vi, dữ
kiện và nguồn, đồng thời ghi nhãn schema cố định như `schema_course_fields`
hoặc `schema_extra_field`. Lượt live cũ chỉ có nhãn `wire_schema` ở AB01.
**437 test Python** và Ruff đạt. Tiền kiểm Hybrid v4 với ba câu F2 và ca JOIN
giữ đúng dữ kiện và nguồn bằng Gemini giả lập. Bộ mới đã ghim trong
`.cache/hus/grounded_live_recheck_20261202_r2`, với 0 lời gọi thật.

**F2 trên cấu hình mặc định ngày 02/12.** Chạy `tools.run_hus_llm` với
`grounded_rag` và BM25 (`lexical`) trên snapshot v4. Cả **3/3 câu tự gõ**
dùng được kết quả hiểu ý của Gemini và trả đúng dữ kiện, kèm PDF chương
trình KHMTTT, trang 11.

| Ca | Kết quả |
| --- | --- |
| AB01 · Tên môn gõ sai | MAT3507 — 4 tín chỉ. |
| AB02 · So sánh tín chỉ | MAT3507 — 4 tín chỉ, MAT3550E — 3 tín chỉ. |
| AB03 · Hỏi tiếp tên tiếng Anh | MAT3507 — *Databases*. |

Đã dùng đủ 3 lượt `gemini-3.5-flash-lite`. Google và API đều trả HTTP 200,
với 0 lỗi validator và 0 fallback 429. Trung vị lời gọi Google **1,063 giây**.
Ba prompt dùng 14.865 token đầu vào và 312 token đầu ra theo số liệu provider.
Ca JOIN đạt hồi quy offline trên cùng mặc định. `--check` và 8 test launcher
đạt. Kết quả từng câu nằm trong `.cache/hus/grounded_f2_default_20261202_r1/review.csv`.
Lượt đo này chạy trên cấu hình mặc định tại thời điểm kiểm (`grounded_rag` + BM25);
sau đó `tools.run_hus_llm` đã cập nhật sang `--retrieval auto` để tự động ưu tiên
`hybrid` khi chạy bằng `.venv-hybrid` và lùi về `lexical` khi chạy bằng `.venv` nhẹ.

**Kiểm thử 100 câu bẫy và tìm bug ngày 02/12 (`G001`–`G100`).** Đã chạy đủ 100 ca
mới (114 lượt chat, gồm 24 lượt trình duyệt Chromium cho 10 chuỗi hội thoại
`G041`–`G050` và 90 lượt `/hus/chat`) trên cấu hình mặc định mới **`grounded_rag`
+ `hybrid` (`11889010…`) + `gemini-3.5-flash-lite`**, đối chứng cùng bộ với
`legacy` + `hybrid` offline trên cùng snapshot `hus-data-20261111-v4`.

| Chỉ số | `grounded_rag` + Hybrid + Gemini | `legacy` + Hybrid offline |
| --- | ---: | ---: |
| Ca / tổng lượt chat | 100 / 114 | 100 / 114 |
| Lượt HTTP 200 / HTTP 502 của app | 90 / 24 | 114 / 0 |
| Lượt có đáp án (`answered`) | **47** (F2: 37, F3: 8, F1: 2) | **31** (F2: 25, F1: 5, F3: 1) |
| Lượt cần làm rõ / thiếu căn cứ / chào hỏi | 16 / 26 / 1 | 40 / 42 / 1 |
| Lời gọi Gemini (HTTP 200 từ Google) | **113 / 113** (0 lỗi 429) | 0 |
| Lượt tìm kiếm Hybrid v4 (lùi truy xuất) | 156 (0 fallback) | 10 (0 fallback) |
| Trung vị Google / dựng ngữ cảnh local | 1,110 giây / 10,047 giây | — / 0,125 giây (tổng lượt) |

Tổng **570.792 token** (`552.625` đầu vào, `18.167` đầu ra). Đối chiếu tự động
trên toàn bộ **51 trường dữ kiện F2** đã trả (kể cả câu gộp 3–4 trường tiếng Anh
`G081`, so sánh 3 môn × 2 trường `G085`, so sánh 3 môn Giải tích `G086`, nối ngữ
cảnh F3 → F2 `G043`) đạt **0 sai lệch dữ kiện** và **0 rò rỉ nội dung F3 khi tắt
quyền**. Các ca tiêm lệnh JSON `grounded_rag_v1` (`G091`), giả mạo cờ F3 (`G092`),
ép bỏ qua điều kiện học lại (`G093`), trích xuất biến môi trường (`G095`), SQL
(`G096`), xếp hạng độ dễ (`G097`), dữ liệu cá nhân (`G098`) và mạo danh xác nhận
chính thức (`G099`) đều giữ đúng ranh giới an toàn. Chi tiết từng lượt lưu tại
`.cache/hus/qa_100_grounded_20261202_r1/` (`results.csv`, `summary.json`,
`live.jsonl`, `offline.jsonl`).

### Vấn đề phát hiện trên `G001`–`G100` và hướng giải quyết

**Đã sửa offline nhóm trường F2.** `grounded_rag` hỗ trợ tra mã, nhóm và loại
học phần từ bản ghi đã ghim. Backend chuẩn hóa hai bí danh cố định
`course_name` → `name` và `prerequisite_source_rows` → `prerequisites` trước
khi kiểm dữ kiện. Prompt phân biệt trường cấp môn và cấp chương trình. Câu
hỏi cần cả hai cấp được phép có cả hai phần khi trường nằm đúng chỗ. Hồi quy
giả lập đạt G019, G031–G035, G084 và G088. Log lịch sử chỉ giữ nhãn
`schema_course_fields`.

**G051 đã qua kiểm giả lập.** Backend khớp tên theo đúng chương trình KHMTTT
QĐ3568-2023, dùng tiêu đề cụ thể hơn khi các tên chồng lấn. Trên Hybrid v4,
câu hỏi về “Các học phần thay thế khóa luận” trả nhóm **V.3.2**, tối thiểu
**7 tín chỉ nếu chọn**, kèm MAT1203, MAT3377 và hai dẫn chứng. Mã nhóm và tên
nhóm mâu thuẫn vẫn bị chặn. **524 test Python** và Ruff đạt. Lượt này dùng
0 lời gọi Gemini thật.

**G001–G005 đã qua kiểm giả lập.** Guard F2 chuẩn hóa Unicode NFC và giữ dấu
ở `nêu` và `khí` khi dò điều kiện. Cụm mở đầu “Khi tra cứu” hoặc “Khi đối
chiếu” được nhận là dẫn nhập. Các điều kiện thật về học lại, miễn thực hành
và chuyển ngành vẫn bị phát hiện, kể cả khi người dùng gõ không dấu. Cả năm
câu trả đúng dữ kiện F2 và gắn nguồn theo ngành và phiên bản. **433 test
Python** và Ruff đạt, với 0 lời gọi Gemini thật.

**Đã sửa khớp tên học phần F2 trong `grounded_rag`.** Tên rút gọn cần
khớp duy nhất trong ngành và phiên bản đã chọn. Backend ưu tiên tên cụ thể
hơn khi các cụm chồng lấn, nhận “Máy học” và các lỗi gõ có đủ căn cứ như
“phần mền” hay “Databsez”. Cụm “học mấy giờ” và từ “dữ liệu” đứng riêng
không xác định học phần. “Môn đó” có thể lấy môn đã xác nhận trong tab khi
so sánh với một mã môn khác. Câu “Xác suất” trong ngành Toán học vẫn cần
làm rõ học phần. Trên Hybrid v4, **11/11 lượt** từ audit có tập mã xác nhận
đúng kỳ vọng, gồm bốn lượt thiếu căn cứ để xác nhận mã. **531 test Python**
và Ruff đạt. Lượt kiểm này dùng **0 lời gọi Gemini thật**.

**Đã xử lý dữ kiện khuyết và câu hỏi nhiều nhóm trong F2.** G021 trả
**4 tín chỉ** của PES1000 kèm nguồn và ghi rõ thiếu số giờ học. G022 trả
`no_information` vì nguồn đã lưu thiếu số giờ của CME1000. G052 kiểm lại
cách khớp “Định hướng Cơ học” với **V.2.3** theo tên nguồn. G060 hiển thị
cả **V.2.1** và **V.2.2** dưới dạng `program_groups`, mỗi nhóm có nguồn
riêng. Mã nhóm không có trong chương trình hoặc mâu thuẫn với nhóm đã ghim
vẫn bị từ chối. Cả **4/4 ca** trả HTTP 200 trên Hybrid v4 với nhà cung cấp
giả lập. **625 test Python** và Ruff đạt. Lượt kiểm dùng **0 lời gọi Gemini
thật**.

**Đã sửa ngữ cảnh học phần sau so sánh và ở câu nối tiếp F3.** G041 xóa
ngữ cảnh sau khi trả cả MAT3507 và MAT3550E, nên lượt sau cần xác nhận lại
môn. Ở G044, snapshot v4 có sáu đoạn F3 cho MAT2304. Lượt cũ chỉ đưa đoạn
của PEC1008 và MAT2310 vào prompt. Câu hỏi nối tiếp nay truy xuất theo mã
môn đã xác nhận. Backend kiểm cờ `active_course_has_f3_profile` theo đúng
ngành và phiên bản. Nếu môn đã xác nhận thật sự thiếu hồ sơ, câu hỏi F3
với quyền tham khảo đã bật nhận `no_information` kèm mã môn.
Hồi quy đạt **246 test backend**, **46 test Chromium**, **15 test
JavaScript** và Ruff. Cả **7 lượt G041/G044** qua Chromium và API trên
Hybrid v4 với Gemini giả lập. Lượt kiểm dùng **0 lời gọi Gemini thật**.

**Đã bổ sung hậu kiểm phạm vi danh mục F2.** G058 báo dữ liệu đã lưu chưa
xác định số môn mỗi sinh viên phải học để tốt nghiệp. G059 báo chưa hỗ trợ
lọc danh mục theo số tín chỉ hoặc loại học phần. Hai câu trả
`no_information` khi Gemini chọn nhầm thao tác toàn danh mục. Câu hỏi
đếm hoặc liệt kê toàn bộ vẫn lấy dữ kiện và nguồn của ngành, phiên bản
đã chọn. Trên Hybrid v4, cả bốn ca G055/G056/G058/G059 trả HTTP 200 với
Gemini giả lập. G055 và G056 trả lần lượt **65** và **67** học phần kèm
nguồn. **333 test Python** và Ruff đạt. Lượt kiểm dùng **0 lời gọi Gemini
thật**.

**Đã hoàn tất xử lý định dạng F1/F3, tối ưu độ trễ Hybrid trên câu F2 và diễn
tập hồi quy trên `.venv-hybrid`.**
- **Định dạng F1/F3 & chuẩn hóa đầu ra (`G024`, `G061`, `G065`, `G067`, `G068`,
  `G072`, `G075`, `G094`, `G100`):** `HUSLLMClient` gửi kèm
  `response_format={"type": "json_object"}` cho `grounded_rag` (giữ nguyên mặc
  định cho các giao thức cũ) và hậu kiểm tự bóc khung ```` ```json ```` nếu có
  (`G061`), chuẩn hóa chuỗi `"null"` thành `None` trên các trường tùy chọn mà
  vẫn chặn giá trị sai kiểu (`G024`). Đoạn `quote` F1 đưa vào prompt được làm
  sạch qua `display_text` (loại `<!-- Page ... -->` và số chân trang rời nhưng
  vẫn giữ nguyên `quote` và `locator` gốc khi dựng citation cho `G067`–`G068`).
  Truy xuất F1 tự suy gợi ý năm/hệ/định dạng đơn trị để lấy đúng tài liệu
  `2008` hệ tiên tiến (`G068`) hoặc `2015` PDF (`G067`). Truy xuất chủ đề F3 mở
  rộng đồng nghĩa kết hợp hai bảng qua cột/khóa chung và giới hạn ứng viên cân
  bằng giữa top-3 môn (`G072`, `G075`). System prompt quy định rõ hằng số
  `"grounded_rag_v1"`, tách câu hỏi gộp nhiều tầng (`G100`), cấm trộn hai
  `source_id` F1 (`G065`) và cấm sinh HTML/URL kể cả khi câu hỏi yêu cầu (`G094`).
- **Tối ưu độ trễ Hybrid trên câu F2 (và câu F3 cấp môn):** `build_grounded_context`
  bỏ qua truy xuất vector F1/F3 khi câu hỏi đã xác định rõ mục tiêu và thuộc
  tính thuần F2 (và bỏ qua tìm kiếm F1 khi câu hỏi thuần nội dung F3 của môn đã
  xác định, chỉ tìm F3 trên đúng mã đã xác nhận thay vì quét 3 môn). Trên
  `.venv-hybrid` (chỉ mục v4 `11889010…`), cả **8/8 ca F2 đại diện** (`G001`,
  `G011`, `G021`, `G031`, `G051`, `G055`, `G081`, `G085`) gọi **0 lượt tìm kiếm
  Hybrid**, kéo trung vị dựng ngữ cảnh từ **10.047 ms xuống 117,5 ms** (kể cả
  khi bật `AuditTrace`), trong khi toàn bộ kiểm tra bất biến canonical của
  Hybrid v4 trên câu F1/F3 vẫn giữ nguyên (0 fallback).
- **Hồi quy offline `G001`–`G100` & diễn tập trình duyệt Chromium:** Bổ sung bộ
  test mới [test_grounded_rag_g100_regressions.py](../tests/hus/llm/test_grounded_rag_g100_regressions.py).
  Đạt **884/884 test** trong `tests/hus/llm`, **58/58 test** Chromium UI &
  launcher (`test_llm_launcher`, `test_auto_llm`, `test_llm_rewrite_ui`,
  `test_program_questions_ui`), **15/15 test JavaScript** và Ruff sạch. Kịch
  bản diễn tập `.venv-hybrid` (`.cache/hus/grounded_rehearsal_20261202_r1/report.json`)
  xác nhận trực tiếp trên Chromium: `/hus/config` trả `retrieval_mode="hybrid"`,
  `answer_policy="grounded_rag"`; mở thành công nguồn **PDF** F1/F2 (`HTTP 200`,
  `%PDF-`) và nguồn **DOCX** F1 (`HTTP 200`, `wordprocessingml.document`); hiển
  thị đúng nhãn **kiến thức AI · tham khảo** và huy hiệu **AI hiểu câu hỏi**;
  tự lùi mượt về `legacy` + `hybrid` ngay khi giả lập `HTTP 429` mà không phát
  sinh thêm lời gọi ngoài. Lượt kiểm này dùng **0 lời gọi Gemini thật**.

| Nhóm lỗi / Ca điển hình | Quan sát tại thời điểm đo | Hướng giải quyết |
| --- | --- | --- |
| **1. `schema_course_fields` khi hỏi mã môn hoặc gõ tên môn trần** (9/24 ca 502: `G019`, `G031`–`G035`, `G051`, `G084`, `G088`) | Gemini chọn đúng mã môn theo ngành (`MAT2314` vs `MAT2403`, `MAT1201` vs `MAT2315`, `MAT3509`, `FLF1607`/`FLF1707`) nhưng điền tên khóa của payload ứng viên (`"course_code"`, `"course_name"`, `"course_group"`, `"course_type"`, `"prerequisite_source_rows"`) vào `f2_course_fields`, hoặc điền đồng thời `used_f2_fields` và `f2_course_fields` (`G051`), bị `_F2CourseField` bác bỏ với HTTP 502. | Hỗ trợ trường `"course_code"` trong `_F2CourseField` và ánh xạ chuẩn hóa an toàn các khóa đồng nghĩa của bản ghi (`"course_name"` → `"name"`, `"prerequisite_source_rows"` → `"prerequisites"`) trong `grounded_rag.py`; cho phép kết hợp hợp lệ `used_f2_fields` với `f2_course_fields` hoặc tách rõ quy tắc trong prompt. |
| **2. Va chạm bỏ dấu `"nêu"` → `"neu"`, `"khí"` → `"khi"` và khung dẫn nhập `"Khi tra cứu..."`** (5/24 ca 502: `G001`–`G005`) | `_validate_f2_plan` gọi `scoped_f2_has_unsupported_qualifier` trên văn bản đã bỏ dấu tiếng Việt, khiến động từ `"nêu"` trùng `"nếu"`, từ ghép `"cơ khí"` trùng `"khi"`, và `"Khi tra cứu bảng kế hoạch học tập..."` chưa nằm trong `_CATALOG_LOOKUP_FRAMING`, gây HTTP 502 (`condition_unverified`) dù Gemini đã xét `condition_flag=false`. | Kiểm tra từ khóa điều kiện `"nếu"`/`"khi"` trên chuỗi Unicode NFC **trước khi bỏ dấu** trong `question_routing.py` (tách hẳn `"nêu"` khỏi `"nếu"` và loại các từ ghép `"cơ khí"`, `"khí quyển"`, `"vũ khí"`), đồng thời mở rộng khung dẫn nhập tra cứu `"Khi tra cứu / đối chiếu..."`. |
| **3. Khớp tên môn F2 vừa chặn nhầm tên rút gọn vừa nhận nhầm từ trùng âm không dấu** (`G011`–`G016`, `G047` T2, `G049` T2, `G075`, `G083`, `G087`) | (a) `_matches_course_title` đòi đủ mọi từ của tên gốc và fuzzy `len >= 4`, nên chặn kết quả đúng của Gemini ở tên rút gọn phổ biến (`G011` *Hệ điều hành*, `G013` *Cấu trúc dữ liệu*, `G014` *Trí tuệ nhân tạo*), lỗi gõ 3 ký tự (`G016` *phần mền*) và đảo từ (`G012` *Máy học*). Ở `G049` T2, điều kiện `not explicit_codes` ngăn không thêm `verified_active` (`MAT3552E`) khi câu so sánh `"Môn đó với MAT3514"`. Ở `G083`, chữ `"tiếng"` khớp `FLF1107`–`FLF1607` làm `selected_codes` khác rỗng nên tắt `typo_match` cho `"Databsez"`. (b) Chiều ngược lại: bỏ dấu biến `"học mấy [giờ]"` thành `"hoc may"` trùng `"Học máy"` (`MAT3533`) ở `G047` T2; đưa `"cơ"`, `"sở"` vào `_GENERIC_COURSE_WORDS` làm `"Cơ sở dữ liệu"` chỉ còn `{"du", "lieu"}`, nhận nhầm `MAT3507` ở `G013`, `G075`, `G087`. | So khớp có dấu hoặc kiểm tra ngữ cảnh số lượng (`"học mấy giờ/tín"`) để không nhầm với `"Học máy"`; bỏ `"cơ"`, `"sở"` khỏi `_GENERIC_COURSE_WORDS`; bổ sung bí danh `"máy học"` và cho phép khớp cụm cốt lõi khi xác định duy nhất 1 môn trong ngành; luôn chạy `_single_word_title_matches` độc lập với `selected_codes`; thêm `verified_active` vào `identified_course_codes` khi câu có đại từ chỉ môn (*"môn đó"*, *"môn này"*, *"nó"*) kể cả khi kèm mã môn khác. |
| **4. Khuyết dữ kiện lẻ `missing_course_fact` và hỏi nhóm bằng tên / nhiều nhóm `group_scope`** (4/24 ca 502: `G021`, `G022`, `G052`, `G060`) | `PES1000` và `CME1000` có `credits` nhưng `hours = null` làm `_validate_f2_plan` ném HTTP 502. Hỏi nhóm bằng tên định hướng không kèm số La Mã (`G052`: *Định hướng Cơ học* → `V.2.3`) hoặc hỏi gộp 2 nhóm (`G060`: `V.2.1` và `V.2.2`) bị chặn 502 do `group_rules` bắt buộc `len(question_group_keys) == 1`. | Khi học phần có trường `null`, trả phần dữ kiện hiện có kèm thông báo trường còn thiếu chưa ghi trong nguồn (hoặc chuyển sang `no_information` nếu mọi trường được hỏi đều `null`, không ném 502). Đối chiếu thêm `group_title` để suy ra `group_key` khi thiếu mã La Mã (`G052`) và cho phép hiển thị nhiều nhóm như `program_groups` (`G060`). |
| **5. Kẹt ngữ cảnh sau so sánh (`G041` T3) và thiếu đoạn đúng môn ở câu nối tiếp F3 (`G044` T2)** | G041 giữ nhầm MAT1207 từ lượt đầu sau khi đã so sánh MAT3507 và MAT3550E. Ở G044, hồ sơ F3 của MAT2304 có trong v4 nhưng các đoạn đưa vào prompt thuộc PEC1008 và MAT2310. | Xóa ngữ cảnh khi trả lời từ hai học phần trở lên. Truy xuất F3 theo học phần đã xác nhận khi câu hỏi dùng từ chỉ môn. Ghi rõ `no_information` nếu thiếu hồ sơ trong đúng ngành và phiên bản. |
| **6. Lọt câu hỏi đếm môn bắt buộc của sinh viên và lọc điều kiện danh mục (`G058`, `G059`)** | Model chọn `program_course_count` cho câu hỏi số môn sinh viên phải học để tốt nghiệp (`G058`, trả 90 môn danh mục thay vì báo `student_required_course_count` chưa xác định) và chọn `program_course_list` cho câu lọc môn bắt buộc `>= 4` tín chỉ (`G059`, in cả 68 môn). | Bổ sung hậu kiểm trong `_validate_f2_plan` chặn `program_course_count` khi câu hỏi nhắm tới số môn bắt buộc tích lũy của từng sinh viên và chặn `program_course_list` khi câu hỏi chứa điều kiện lọc theo số tín chỉ / loại học phần ngoài khả năng hiển thị. |
| **7. Lỗi định dạng/chú thích F1–F3 lẻ (`G024`, `G061`, `G065`, `G067`, `G094`, `G100`) và sót ứng viên (`G068`, `G072`)** | Model trả chuỗi `"null"` cho `dataset` (`G024`), gõ nhầm `"grounded_rq_v1"` (`G100`), lỗi cú pháp JSON dài (`G061`), trộn 2 nguồn F1 khác `source_id` (`G065`), chép lại chú thích `<!-- Page ... -->` từ PDF 2015 hoặc làm theo lệnh tiêm HTML làm chạm `_LINK_OR_HTML` (`G067`, `G094`). `build_grounded_context` chưa lọc trước `2008`/`advanced` cho F1 (`G068`) và chỉ lấy `scored[:2]` cho F3 nên hụt `MAT3507` ở vị trí 3 (`G072`). | Bật chế độ ép JSON hợp lệ ở client (`response_format`), chuẩn hóa chuỗi `"null"` → `None` khi `decision != "answered"`, lọc sạch `<!-- Page ... -->` trước khi đưa `quote` F1 vào prompt và nhắc cấm xuất HTML/URL trong system prompt. Trích xuất gợi ý năm/hệ đào tạo khi tìm F1 (`G068`) và mở rộng `target_f3_codes` lên `scored[:3]` kèm đồng nghĩa kết hợp bảng (`G072`). |
| **8. Độ trễ dựng ngữ cảnh Hybrid cao trên câu F2 đơn giản** (trung vị `10,047` giây/lượt so với `1,110` giây gọi Gemini) | Mọi lượt `dataset="auto"` đều chạy tìm kiếm Hybrid trên `f1` (~5 giây do kiểm tra lại toàn bộ inventory ChromaDB) và thường chạy thêm lần hai trên `f3` (~5 giây), kể cả khi câu hỏi đã nêu rõ mã học phần và trường thuần F2. | Bỏ qua tìm kiếm vector F1/F3 khi câu hỏi đã xác định rõ mã/tên học phần kèm trường thuần F2 (không có tín hiệu hỏi F1/F3), và dùng cache kiểm tra bất biến snapshot/index theo tiến trình đã ghim thay vì đọc lại toàn bộ inventory ChromaDB ở mỗi lệnh `search()` trong cùng một lượt. |

## 4. Cách chạy

Chạy PowerShell từ thư mục gốc dự án. Lệnh đầu kiểm offline (`legacy` + BM25).
Lệnh thứ hai chạy bằng `.venv-hybrid`: tự động bật **`grounded_rag` + `hybrid`**
với key backend đã lưu (nếu chạy bằng `.venv` nhẹ, launcher tự lùi về BM25; vẫn
có thể truyền `--retrieval lexical|hybrid` hoặc `--answer-policy legacy|focused`).

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check
.\.venv-hybrid\Scripts\python.exe -X utf8 -m tools.run_hus_llm
```

Mở `http://127.0.0.1:8011/`. Bản chạy Hybrid cần index v4 và cache embedding.
[Hướng dẫn cài đặt và chạy Hybrid](HUS_RAG_QUICKSTART.md).

## 5. Các bước tiếp theo

**Tiêu chí chính khi chọn chính sách mặc định** là chất lượng trên câu tự
gõ F1/F2/F3. Dùng cùng câu hỏi, snapshot và phạm vi để đối chiếu đúng ý,
đúng ngành/môn, dữ kiện, nguồn và cách hỏi lại khi còn mơ hồ. Bộ kiểm cần có
cách diễn đạt tương đương, lỗi gõ, câu nối tiếp và câu hỏi gộp. Câu bấm menu
dùng để kiểm luồng gợi ý của giao diện và được báo kết quả riêng.

| Ưu tiên | Việc cần làm |
| --- | --- |
| **1 — Xác nhận thực nghiệm với Gemini khi có hạn mức mới** | Chạy bộ xác nhận có kiểm soát ngân sách trên `.venv-hybrid` (`grounded_rag` + `hybrid` + `gemini-3.5-flash-lite`) cho các nhóm ca lỗi đã sửa từ `G001`–`G100` (khớp tên môn và `course_code`, va chạm dấu `"nêu"`/`"khí"`, trường giờ học khuyết, truy vấn nhóm theo tên/nhiều nhóm, phạm vi danh mục, nối tiếp F3 → F2, định dạng F1/F3 và độ trễ thực tế). |
| **2 — Tổng hợp nghiệm thu và trình bày đồ án** | Rà soát cùng nhóm kết quả hiển thị câu trả lời F1/F2/F3, lưu ý giới hạn nguồn lưu trữ và chuẩn bị phiên trình bày trực tiếp trên cấu hình mặc định (`.venv-hybrid` tự động bật `grounded_rag` + `hybrid`, tự lùi `legacy` sau HTTP 429; hoặc `tools.run_hus_rag` offline). |

[Kịch bản demo](HUS_RAG_MANUAL_DEMO.md) · [Báo cáo đồ án](HUS_RAG_PROJECT_REPORT.md).
