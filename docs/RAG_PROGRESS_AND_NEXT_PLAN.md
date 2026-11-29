# Chatbot HUS — Tiến độ và các bước tiếp theo

Cập nhật **30/11/2026** · Phạm vi **đồ án sinh viên**.

PR #189 đã đưa bản HUS RAG trước đó vào `main` tại merge commit `a930588`,
với 6/6 job CI đạt. Các thay đổi hỏi tiếp theo môn, F2/F3 và audit được
đưa lên nhánh `feat/hus-rag-qa-followup`, tạo từ `main` tại `22cbf52`.
Các số liệu ngày 29/11 thuộc checkout local `hus-llm-rag` tại `a859f34`.
Log dưới `.cache` chỉ có trên máy đã chạy.
[PR #189](https://github.com/5-Bit-System/SE_Project/pull/189).

**Audit offline sau sửa đạt 77/77, từ mốc 74/77.** Số này ghép 65 ca API độc
lập với 12 lượt G3 trên Chromium có ngữ cảnh trong tab. Khi chạy cả 77 ca qua
API độc lập, kết quả là **72/77 (93,5%)**. Cả ba ca về độ khó và cách bắt đầu
học đều đạt. Lượt kiểm dùng v4, BM25 và `legacy`, với 0 lời gọi Gemini.
[Tóm tắt audit](#audit-hỏi-đáp-học-vụ-ngày-2911) ·
[Báo cáo đầy đủ](../reports/hus_llm_qa_audit.md#kết-quả-sau-sửa-và-tích-hợp-ngữ-cảnh).

**Demo dùng được Gemini cho F1/F2/F3.** Lượt Gemini trên bộ 100 câu hỏi mơ hồ
trả lời được **19 câu**, so với **6 câu** ở lượt offline cùng bộ. Tại thời điểm
đó, cả 20 câu nối tiếp đều cần làm rõ.
[Kết quả lượt 100 câu](#kiểm-100-câu-hỏi-mơ-hồ-với-gemini--2711).

**Demo đã nhớ học phần trong tab trên checkout local `hus-llm-rag`.** Cả năm
câu nối tiếp G3 dùng đúng mã môn và dẫn chứng F2. Ngữ cảnh được xóa khi đổi
ngành, tra nguồn khác phiên bản hoặc bấm **Chat mới**.
[Ngữ cảnh học phần và cách chạy](#nhớ-học-phần-trong-phiên-chat-của-demo) ·
[Các bước tiếp theo](#5-các-bước-tiếp-theo).

Lượt `focused` trước đó đạt **3/3 câu dùng Gemini**, gồm một câu mỗi nhóm,
với 0 lỗi, 0 fallback 429 và hai ca đối chứng không gọi model.
[Kết quả ngày 19/11](RAG_FOCUSED_LIVE_2026_11_19.md).

| Chế độ | Đã kiểm đến đâu? | Phần còn thiếu |
| --- | --- | --- |
| **Mặc định `legacy`** | Bộ 30 câu ghi nhận 23 câu dùng Gemini thật (F1 8/8, F2 7/8, F3 8/8), 1 fallback và 6 control. Lần kiểm riêng sau khi tách prompt F2 dùng được output Gemini và giữ đúng 4 tín chỉ của MAT2300. [Bộ 30 câu](RAG_STUDENT_CONTENT_30_LIVE_2026_11_14.md), [xác nhận F2](RAG_F2_PROMPT_CONFIRMATION_2026_11_14.md). | Nhóm thử thêm câu hỏi tự viết và đối chiếu đáp án với nguồn. |
| **Tùy chọn `focused`** | F1 giữ đúng nguồn KHMTTT hệ chuẩn 2023, F3 giữ đủ hai đoạn MAT1202 và nhãn AI, backend F2 giữ đủ 90 dòng mã–tên học phần Toán học. Thời gian gọi Gemini khoảng 1,26–2,29 giây/câu trong lượt v4/lexical. [Kết quả live](RAG_FOCUSED_LIVE_2026_11_19.md). | Nhóm cân nhắc dùng khi demo chọn nguồn. Hybrid có kết quả offline riêng. [Báo cáo hybrid](RAG_HYBRID_DEMO_CHECK_2026_11_19.md). |

Chạy từ thư mục gốc dự án bằng PowerShell. Để kiểm và mở bản RAG không cần key:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag
```

Để chạy Gemini cùng dữ liệu v4 bằng BM25, dùng key backend đã lưu trong
`.env` ở thư mục gốc dự án:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_llm --retrieval lexical
```

Mở **http://127.0.0.1:8011/** sau khi server sẵn sàng. Gemini tự động diễn đạt
câu đủ bằng chứng.
F3 cần bật quyền tham khảo AI. Khi nhận
HTTP 429, server chuyển sang RAG offline. Các lỗi dịch vụ hoặc đầu ra khác
được báo trên giao diện.
Thêm `--answer-policy focused` để thử chọn nguồn. Demo Hybrid ngày 29/11 dùng
checkout local `.cache/hus/demo_ctx`. Người tải dự án có thể chạy
`--retrieval hybrid` sau khi chuẩn bị index và model theo quickstart.
[Hướng dẫn cài và chạy](HUS_RAG_QUICKSTART.md).

## 1. Mục tiêu đã thống nhất

Xây dựng chatbot hỏi đáp thông tin bốn ngành của Khoa Toán: **Toán học, Toán tin,
Khoa học máy tính và thông tin, Khoa học dữ liệu**. Người dùng chọn ngành, nhập
câu hỏi; chatbot **lấy bằng chứng từ RAG rồi dùng LLM để trả lời bằng tiếng Việt**,
kèm nguồn để đối chiếu.

| Nhóm | Nội dung hỏi đáp | Yêu cầu chính |
| --- | --- | --- |
| **F1 — Thông tin ngành** | Giới thiệu, định hướng đào tạo, cơ hội nghề nghiệp, học tiếp và thông tin có trong tài liệu ngành. | Trả lời đúng ngành/hệ/phiên bản tài liệu; thiếu căn cứ thì nói rõ. |
| **F2 — Thông tin môn học trong chương trình** | Tên/mã môn, tín chỉ, tiên quyết và các dữ kiện đã lưu. | LLM hỗ trợ diễn đạt; backend giữ nguyên dữ kiện gốc, không tự bổ sung tín chỉ hoặc tiên quyết. |
| **F3 — Nội dung tham khảo AI** | Tổng quan, nội dung/chủ đề và mục tiêu học tập của môn học. | Dùng hồ sơ tham khảo đã lưu, có nhãn **“kiến thức AI”**; không trình bày thành đề cương chính thức. Không cần bài tập/tiêu chí đánh giá. |

Độ phức tạp hướng tới **cơ bản đến trung bình**: ưu tiên hỏi đáp dùng được, dễ chạy,
dễ giải thích trong báo cáo. Tài khoản, bảng điểm, tư vấn chọn môn, triển khai public,
hạ tầng nhiều người dùng và kiểm Linux/macOS nằm ngoài kế hoạch hiện tại.

## 2. Hiện tại đã có gì?

**Câu hỏi tự nhiên — đã sửa và kiểm offline ngày 19/11.** Câu nghề nghiệp Toán
tin có “em” trả lời kèm nguồn. Khi thiếu dữ liệu đánh giá, phản hồi nêu rõ field
còn thiếu. Câu đếm/liệt kê ngắn tra trực tiếp F2 theo phạm vi đã chọn, còn prompt
trình bày F2 có sẵn tập khóa và ID nguồn cần trả. Kết quả v4 là 68 mã Toán tin
và 90 dòng Toán học. Lượt live focused sau đó xác nhận Gemini dùng prompt
F2 mới cho danh mục Toán học. [Kết quả live](RAG_FOCUSED_LIVE_2026_11_19.md).
[Kết quả lượt mới](RAG_NATURAL_QUESTION_FOLLOWUP_2026_11_19.md).

| Thành phần | Trạng thái thực tế |
| --- | --- |
| **Review ý định/F2 — đã đối chiếu12 ca, chờ nhóm** |Sáu đáp án live khớp nguồn/canonical/preflight; hai danh sách68/65 mã-tên đủ từng dòng; bốn control giữ biên.002 bị generation `fact_keys`, bundle cần4 khóa ngoài nhưng không có raw để biết model sai khóa nào;004 chỉ làm rõ, chưa đếm. Lưu nhận xét AI/CSV riêng,19 file cũ giữ hash, Google0; không sửa prompt/runtime.12 review người thật pending. [Review và hướng sửa](RAG_INTENT_F2_CONTENT_REVIEW_2026_11_15.md). |
| **Kiểm nội dung sau router — đã chạy offline, chờ nhóm review** |24 câu nháp AI/bốn ngành:11 answered/7 no-information/6 cần làm rõ.3/4 câu nghề nghiệp,4/4 khái niệm và4/4 tiên quyết có đáp án;31 citation khớp canonical, F2 giữ dòng nguồn/cảnh báo,001/017 được hỏi rõ. Phát hiện câu nghề nghiệp Toán tin chứa “em” bị guard chặn; diagnostic chỉ bỏ xưng hô thì answered, chưa sửa runtime.63 file cũ giữ hash, Google0;24 review người thật pending. [Báo cáo](RAG_ROUTER_CONTENT_REVIEW_2026_11_15.md), [CSV nhóm](../data/hus/review/router_content_dev_20261115_r1/review_group_return.csv). |
| **Dữ liệu và tìm kiếm** | Dữ liệu `hus-data-20261111-v4`. Hybrid dùng E5 CPU, ChromaDB, BM25 và RRF với 1.818 chunk cha và 1.822 passage. Launcher Gemini ở checkout demo riêng mặc định dùng Hybrid. Launcher offline mặc định dùng BM25. F2 tra trực tiếp danh mục. F3 giữ nhãn và quyền tham khảo AI, chờ review chuyên môn. [Báo cáo](RAG_HYBRID_V4_2026_11_14.md). |
| **Backend và giao diện** | Có API/chat UI, chọn ngành, menu, nguồn trích dẫn và lựa chọn dùng AI. Bản RAG cơ bản có thể chạy local trên Windows 64-bit/Python 3.11. |
| **Kết nối LLM** | Có client gọi trực tiếp Google qua API tương thích OpenAI, không cần 9Router. Model cấu hình đang dùng là `gemini-3.5-flash-lite`; key chỉ đặt ở backend. |
| **Tích hợp F1/F2/F3 — đã triển khai, kiểm offline** | F1/F3 chọn bằng chứng rồi gọi LLM trước khi dựng bản trích nguồn; F2 giữ nguyên dữ kiện backend. Đã sửa các cụm hỏi thường gặp, tên chủ đề chứa “kiểm tra”, ngữ cảnh chương trình và chào hỏi.66 test mới cùng các nhóm liên quan đạt; API giả lập kiểm cả bốn ngành, tín chỉ/tiên quyết, nhãn AI và fallback. [Báo cáo](RAG_F1_F2_F3_INTEGRATION_2026_11_14.md). |
| **Test F1 ban đầu — kết quả lịch sử** |Một câu F1 được Gemini trả lời và dùng thật (`used=true`), HTTP200≈1,89s; sửa lỗi tách tiêu đề lồng `## 4. …`,139 test liên quan đạt. Dùng2/3 call của lượt riêng và dừng khi thành công; sau đó đã chạy bộ30 câu bên dưới. [Báo cáo](RAG_F1_LLM_WORKING_2026_11_14.md). |
| **Bộ30 câu — đã chạy Gemini thật, chờ nhóm review** |24 câu nội dung: **F1 dùng8/8, F2 dùng7/8, F3 dùng8/8**;6 control không gọi Google. Đã dùng24/24 call mới được duyệt, tất cả HTTP200;1 câu tín chỉ MAT2300 (`SV30-003`) bị `invalid_output`, fallback giữ dữ kiện4 tín chỉ. Có CSV/đáp án/nguồn, **30 review người thật còn pending**. [Kết quả](RAG_STUDENT_CONTENT_30_LIVE_2026_11_14.md), [CSV nhóm điền](../data/hus/review/student_content_live_20261114_r1/review.csv). |
| **Rà soát sơ bộ30 câu — đã có bản riêng của AI** |Đã đọc từng đáp án/quote, ghi nhận xét Codex(AI) cho cả30 câu.4 câu F3 đúng chủ đề nhưng dư unit (005/011/017/023),2 ví dụ cần làm rõ giả định/wording; F2 giữ đúng dữ kiện nguồn. Có [CSV trả riêng](../data/hus/review/student_content_ai_draft_20261114_r1/review_group_return.csv), các cột xác nhận nhóm vẫn trống/pending. Không thay bảng gốc hoặc điểm cũ. [Nhận xét](RAG_STUDENT30_AI_REVIEW_2026_11_14.md). |
| **Diagnostic F2 — đã sửa offline** |Đã thêm nhãn phân biệt JSON/kind/style/schema/khóa/nguồn/result/credential echo.29 regression cuối và nhómLLM668 test đạt;61 đầu ra giả giữ nguyên quyết định trước–sau. Không nới validator, dữ kiện4 tín chỉ/citation/fallback giữ nguyên. **Nguyên nhân nhánh của call cũ vẫn unknown** vì không có raw output; không gọi Google hoặc đổi kết quả cũ. [Báo cáo](RAG_F2_OUTPUT_DIAGNOSTIC_2026_11_14.md). |
| **Kiểm F2 mới — đã xác định nhánh kind** |Dùng1/1 call riêng sau diagnostic: HTTP200≈2,18s nhưng `used=false`, `output_schema/facts_issue=kind`. Trường `kind` thiếu hoặc không hợp lệ với F2; không lưu giá trị bị từ chối, không suy lỗi này cho call cũ. Fallback giữ4 tín chỉ/citation; ở lượt kiểm đó chưa sửa prompt hoặc nới validator. [Báo cáo](RAG_F2_LIVE_CHECK_2026_11_14.md). |
| **Prompt F2 riêng — đã sửa và có xác nhận live** |Tách hướng dẫn F2, bắt buộc `kind=facts`;13 test mới/nhóm liên quan42 và nhóm LLM rộng680 đạt. Prompt F1/F3, payload/validator/dữ kiện giữ nguyên. Call MAT2300 riêng sau sửa: **HTTP200/used=true≈1,62s**,775 input/53 output token, giữ4 tín chỉ/citation; dùng hết1/1 call được duyệt. Không chấm lại run30 câu hoặc khẳng định mọi F2 đều ổn định. [Sửa offline](RAG_F2_DEDICATED_PROMPT_2026_11_14.md), [xác nhận](RAG_F2_PROMPT_CONFIRMATION_2026_11_14.md). |
| **UI và hướng dẫn Windows — đã chốt/kiểm local** |Làm rõ nhãn dùng AI/fallback và lỗi quyền/hạn mức/503; hướng dẫn RAG không key và Gemini qua biến backend riêng.29 test browser,14 citation,27 wrapper/package đạt. Venv tối thiểu mới + source chuyển thư mục chạy `--check`20 ca/2.124 menu/4 file nguồn và server HTTP5 chat đạt. Không gọi Google; chưa kiểm máy khác/clone remote. [Quickstart](HUS_RAG_QUICKSTART.md), [receipt/báo cáo](RAG_UI_QUICKSTART_2026_11_14.md). |
| **Báo cáo và kịch bản demo — đã chốt, kiểm local** | [Kịch bản 6 phút](HUS_RAG_MANUAL_DEMO.md) dùng v4/lexical/legacy, đã chạy 7 lượt hỏi trên Chromium và kiểm nguồn DOCX/PDF, nhãn F3, đổi ngành. `--check` đạt 20 ca API và 4 hash nguồn. [Báo cáo đồ án](HUS_RAG_PROJECT_REPORT.md) ghi riêng kết quả Gemini, lỗi, fallback và đối chứng. Nhóm còn cài thử trên máy thành viên và xác nhận nội dung. |
| **Chất lượng RAG** |Bộ30 câu đã có phản hồi thật và lỗi còn lại; chưa được nhóm xác nhận đúng/đủ ý hoặc có cải thiện diễn đạt. Vẫn có giới hạn câu hỏi và F3 dài. Nguồn F1 KHDL giữ hệ/edition unknown, F3 giữ nhãn AI. A7B cũ giữ Recall22/24, đủ ý27/36; không chấm lại để nâng điểm. [Review lịch sử](RAG_A7B_FAILURE_REVIEW_2026_11_13.md). |
| **Chẩn đoán bước bị chặn — đã triển khai/kiểm offline** |API gắn mã tại routing/scope/thao tác/retrieval/guard; phân biệt output bị chặn và lỗi dịch vụ trong HTTP502. UI có nhãn/hướng xử lý; sai ngành nêu ngành đang chọn và ngành cần chọn lại, không tự đổi ngành. Log `hus_chat_block code=...` không ghi key/câu hỏi/body lỗi.155 test liên quan đạt, có warning Starlette cũ; rà soát không ghi nhận lỗi quan trọng. Không đổi chính sách offline chỉ sau429; chưa gọi Google thật ở lượt này. |
| **20 câu tự nhiên/latency — đã đo, bản nháp AI cho nhóm** |20 câu/5 mỗi ngành được lưu kỳ vọng/nguồn trước inference, không sao chép nguyên menu. Cùng v4/code/index, lexical và hybrid đều9 answered/6 no-information/5 cần làm rõ.9 câu search có cùng tập top5; chưa thêm câu trả lời nhờ hybrid. Median RAG của9 câu search: lexical0,007s/hybrid6,058s; cold155,333s. Google0. Câu/review do Codex(AI) soạn,20 xác nhận người thật pending; không là điểm chính xác hoặc bộ nhóm đã nghiệm thu. [Báo cáo](RAG_HYBRID_NATURAL20_2026_11_14.md), [đáp án/nguồn](RAG_HYBRID_NATURAL20_RESPONSES_2026_11_14.md), [CSV nhóm điền](../data/hus/review/hybrid_natural20_20261114_r1/review_group_return.csv). |
| **Hiểu ý định + đếm/liệt kê F2 — đã triển khai** |Launcher Gemini gọi bộ hiểu JSON khi luật trả `routing_unknown`; backend kiểm thao tác/mã môn, giữ câu gốc/edition/hệ/quyền F3. Đếm/liệt kê mã môn duy nhất đúng ngành/phiên bản, có nguồn và metadata phép tính; không đếm menu hoặc để model tạo số. Câu hỏi lệch ngành yêu cầu chọn lại; số môn phải học/bắt buộc và lọc có điều kiện chưa hỗ trợ sẽ làm rõ. Một câu có thể cần2 call (ý định + diễn đạt), metadata riêng;429 khóa cả hai bước, lỗi khác báo lỗi.177 test/`--check` là kiểm offline của bước triển khai; đã có lượt Gemini thật riêng ghi ở dòng “Kiểm thực tế ý định/F2” bên dưới. [Hợp đồng/giới hạn](RAG_INTENT_F2_CATALOG_2026_11_14.md). |
| **Cú pháp/router — đã sửa offline** |Phân biệt “thì” có dấu với thi thật trước bỏ dấu; nhận làm việc ở đâu, phải hoàn thành môn nào trước và câu hỏi khái niệm. F2 tiên quyết không cần quyền F3; F3 giữ opt-in/nhãn AI.001/017 hỏi rõ mục tiêu/nghề nghiệp/danh mục môn. Diagnostic code mới:002/004/005/008 trả lời từ đúng nhóm dữ liệu;001/017 cần làm rõ.53 regression mới/reviewer53 ca đạt; lượt rộng cuối636 test, Ruff5 file và `--check` đạt, Google0.30 file pack/run/review cũ giữ nguyên hash; không chấm lại run. [Chi tiết](RAG_ROUTER_GRAMMAR_REPAIR_2026_11_14.md). |
| **Kiểm thực tế ý định/F2 — đã chạy Gemini** |Người dùng duyệt tối đa12 call mới; dùng11, tất cảHTTP200/actual model `gemini-3.5-flash-lite`:6/8 câu F2 có đáp án dùng model,IF2-002 lỗi `output_coverage/fact_keys`,IF2-004 cần làm rõ;4 control0call,0fallback offline.21.316 input/653 output token.74pins/prompt/canonical khớp; review người thật pending. Không retry hoặc dùng1 call còn lại cho việc khác. [Kết quả/CSV](RAG_INTENT_F2_PRACTICAL_LIVE_2026_11_14.md). |
| **Guard/nguồn/context tập trung — đã triển khai opt-in** | Có `--answer-policy focused` để chọn phiên bản, hệ và nguồn trước retrieval. Protocol `focused_rewrite_v1` giữ từ, số, toán tử và điều kiện trong các đoạn được chọn. Lượt offline ban đầu đạt 1.072 test liên quan và 49 test tập trung có giao nhau, cùng 5 search hybrid thật. Lượt Gemini sau đó có 3 câu dùng output, 0 lỗi và 0 fallback 429. [Triển khai và CSV](RAG_FOCUSED_ANSWER_2026_11_15.md), [kết quả live](RAG_FOCUSED_LIVE_2026_11_19.md). |
| **Latency hybrid — đã đo và tối ưu local** |Bỏ lần sao chép metadata đệ quy dư trong fingerprint; vẫn kiểm đầy đủ snapshot/index/inventory/scope. Lượt cặp20 câu,10 có search: median RAG hybrid **6,591→3,327s, giảm49,5%**;10 no-search tách riêng.20/20 response/trace cũ–mới giống nhau,37 file được bảo vệ giữ hash.173 test đạt/1 skip symlink Windows, Ruff và `--check` đạt; Google0. Chưa là đo Gemini/điểm chất lượng,20 review người thật pending. [Báo cáo](RAG_HYBRID_LATENCY_2026_11_15.md), [CSV mới](../data/hus/review/hybrid_latency_paired_20261114_r1/review_group_return.csv). |

**Dữ liệu vẫn v4. Launcher RAG dùng lexical và tắt LLM. Launcher Gemini tự động dùng LLM.** Luồng bằng chứng → LLM
đã triển khai; bộ30 câu đã kiểm24 câu với Google theo budget riêng. Người tải source có thể kiểm RAG không
cần key; muốn dùng Gemini thật thì cần internet và key Google hợp lệ ở backend.
[Hướng dẫn chạy](HUS_RAG_QUICKSTART.md).

Thêm `--answer-policy focused` để thử chọn nguồn và trả lời theo đoạn được chọn.
Launcher mặc định dùng `legacy`. Lượt Gemini ghim v4/lexical đã kiểm một câu
F1 chọn nguồn, một câu F3 có quyền AI và một câu F2 danh mục.
[Chi tiết](RAG_FOCUSED_LIVE_2026_11_19.md).

**Chạy Gemini bằng key đã lưu:** `python -m tools.run_hus_llm` (dùng Python của
`.venv`) tự đọc `HUS_LLM_API_KEY` từ `.env` gốc, không nhập lại key.32 test
launcher/đóng gói offline đạt; chưa gọi Google ở lượt sửa này. Lệnh RAG cũ vẫn
ép LLM tắt, cấu hình lưu trên đĩa không đổi.

**Quyết định mới — Gemini tự động, offline chỉ sau hạn mức:** launcher Gemini
đặt `HUS_LLM_AUTO=true`; UI không cần tick diễn đạt, API tự bật cho câu có bằng
chứng. Quyền F3 vẫn riêng. Khi Google trả429, process chuyển RAG offline và
ngừng gọi tiếp đến khi restart;429 có thể là giới hạn theo phút/ngày, không suy
ra mọi quota đã hết. Lỗi401/403/503/mạng/timeout hoặc output không hợp lệ báo
lỗi, không thay bằng offline. Chào hỏi/thiếu nguồn/mơ hồ vẫn xử lý trước model.
Đây là chính sách dùng LLM đã triển khai. Phần hiểu câu hỏi/đếm môn cũng đã được
bổ sung và có lượt live riêng; riêng lần sửa chính sách này kiểm provider giả lập,
không dùng key thật/call Google.
Nhóm API/UI/launcher/đóng gói đạt **77 test** (warning Starlette cũ), có regression
cho request đang chuẩn bị bằng chứng khi request khác nhận429. Đã rà soát code;
không coi mock là bằng chứng Gemini live hoặc cải thiện nội dung.

**Đã sửa cách hỏi giới thiệu môn:** “Tôi muốn tìm hiểu về môn Thị giác máy tính”
được route F3/content và khớp MAT3562 trong KHDL, thay vì từ chối trước retrieval.
Thêm 18 regression; tổng nhóm liên quan 129 test đạt (có warning Starlette cũ).
Giữ quyền F3, phạm vi ngành/môn, dữ kiện F2 và citation. Chưa gọi Google trong
lượt sửa này; số liệu live30 cũ không thay đổi. Server cần restart để nạp code mới.

**Hiển thị F3 gọn hơn:** theo yêu cầu nhóm, bỏ số dẫn chứng và các thẻ nguồn AI
lặp lại, giữ thông báo “kiến thức AI” cùng trạng thái dùng model/fallback.
F1/F2 vẫn hiện dẫn chứng tài liệu thật. Chỉ đổi giao diện; metadata/validator
và dữ liệu nguồn giữ nguyên.41 test UI/citation liên quan đạt, không gọi Google.

## 3. Vì sao hỏi ngoài menu còn khó?

**Không phải chỉ do BM25. LLM vẫn diễn đạt bằng chứng được backend chấp nhận;
nay đã có thêm bước hiểu JSON cho câu luật chưa hiểu trong launcher Gemini.**
Luồng thực tế: luật nhận diện câu hỏi → kiểm ngành/môn/phiên bản → nếu chưa hiểu,
nhận diện ý định JSON và kiểm lại → lấy dữ liệu/tra hoặc tính từ F2 →
kiểm bằng chứng → gọi Gemini nếu được phép → kiểm output → hiển thị/fallback.
Chế độ tự động không bỏ qua những bước chặn trước model; không còn cần tick
diễn đạt trong profile này. F3 vẫn cần quyền tham khảo riêng.

| Nguyên nhân trong code hiện tại | Tác động và hướng xử lý |
| --- | --- |
| **Menu cung cấp sẵn thông tin định tuyến** | Nút menu gửi kèm dataset/field/mã môn/edition; nhập tự do phải tự nhận diện các thông tin này bằng luật từ khóa. Menu không phải danh sách câu hỏi duy nhất được phép, nhưng các câu có sẵn dễ đi đúng luồng hơn. Cần cải thiện hiểu câu hỏi, thay vì bổ sung vô hạn mẫu câu. |
| **Phạm vi ngành khóa theo ô chọn** | Trong ảnh, đang chọn KHDL nhưng hỏi KHMT. Offline tái hiện đúng lỗi scope. Nên hỏi rõ “Bạn muốn chuyển sang KHMTTT?” và đồng bộ UI trước khi tra cứu; không âm thầm trộn hai ngành. |
| **Thiếu phép toán trong bản chụp ảnh — đã bổ sung** | Lúc chẩn đoán, chọn đúng KHMTTT vẫn chưa có thao tác đếm. Nay đã đếm/liệt kê từ F2 theo ngành/phiên bản; sai ngành cần chọn lại trước. Danh mục không đồng nghĩa mọi sinh viên phải học hết; đếm bắt buộc/tự chọn/điều kiện vẫn cần làm rõ. |
| **Hợp đồng chỉ nhận yêu cầu hẹp** | Backend hiện từ chối nhiều mã môn hoặc nhiều field trong một câu. Các câu so sánh hai môn/hỏi nhiều ý có thể bị chặn dù từng phần có dữ liệu. Cần tách thành các truy vấn nhỏ theo đúng scope, rồi tổng hợp; không đơn giản bỏ guard. |
| **BM25 thiên về từ khóa** | Cách hỏi dùng từ đồng nghĩa hoặc tên môn viết khác có thể không lấy được đoạn đúng. Nhóm đã chọn bổ sung ChromaDB và gộp hybrid để cải thiện bước này; vẫn phải sửa routing/scope/phép toán và kiểm hiệu quả, không coi vector là đã chữa mọi lỗi. |
| **Guard bằng chứng và prompt quá thiên về giữ nguyên văn** | Guard trước model có thể từ chối dù lấy được đoạn liên quan. Prompt F1/F3 yêu cầu giữ mọi đoạn/từ theo thứ tự, kể cả phần ngoài ý hỏi; validator lexical có thể chặn cách diễn đạt tương đương. F2 chỉ trả style/fact_keys/citation_ids. Thiết kế này bảo toàn bản trích nhưng hạn chế tổng hợp, giải thích và suy luận. Cần hợp đồng trả lời theo ý hỏi, giữ facts/điều kiện thiết yếu thay vì bắt giữ từng từ. |
| **Câu hỏi nối tiếp cần xác định ngữ cảnh** | Bản demo local đã dùng môn vừa xác định cho các câu như “môn đó” hoặc “còn môn tiên quyết thì sao?”. Nếu thiếu môn trong phiên, bot hỏi lại mã hoặc tên môn. [Kết quả kiểm offline](#nhớ-học-phần-trong-phiên-chat-của-demo). |

Ca trong ảnh trước sửa đã được kiểm **offline, 0 Google call**: cả hai ngành
đều bị chặn trước model. Sau sửa, regression xác nhận sai ngành vẫn yêu cầu chọn
lại và chọn đúng KHMTTT sẽ tính từ F2. Không sửa kết quả chẩn đoán/run cũ; chưa
đo chất lượng Gemini thật cho luồng mới.

Căn cứ: [menu và hints](../app/hus/question_catalog.py),
[định tuyến](../app/hus/question_routing.py), [scope/tra cứu](../app/hus/answering.py),
[guard bằng chứng](../app/hus/answer_support.py),
[điều kiện gọi model](../app/hus/llm/generation.py),
[prompt](../app/hus/llm/prompts.py), [coverage](../app/hus/llm/coverage.py).

### Đoạn chat Khoa học dữ liệu — nhận xét ngày 27/11

Chatbot trả lời được câu hỏi về nội dung Tiếng Anh B1 và nhận đúng tên môn
Thị giác máy tính. Cách xử lý câu hỏi tự nhiên về Tiếng Anh chuyên ngành vẫn
thiếu nhất quán. Nhận xét dưới đây dựa trên đoạn chat nhóm gửi.

| Câu hỏi | Kết quả quan sát được | Điều cần kiểm |
| --- | --- | --- |
| “tiếng anh chuyên ngành thì sao” | Chatbot báo đã tìm thấy đoạn liên quan nhưng chưa đủ căn cứ và yêu cầu làm rõ chung chung. | Kiểm môn đã nhận diện và lý do guard từ chối. Khi đã xác định đúng môn nhưng còn thiếu ý hỏi, hỏi gọn “Bạn muốn biết môn này học gì hay có bao nhiêu tín chỉ?”. |
| “môn Tiếng Ạnh chuyên ngành gồm những gì” | Câu hỏi đã nêu ý muốn biết nội dung môn. Chatbot vẫn yêu cầu nêu một ý và mã hoặc tên đầy đủ. | So sánh bản gõ nguyên văn, bản sửa thành “Tiếng Anh” và cách hỏi “học những gì” trong cùng ngành. Kiểm tên/mã môn chuẩn và hồ sơ F3 trong snapshot trước khi quyết định sửa. |
| “tiếng anh B1 có những kiến thức gì” | Có câu trả lời chi tiết với nhãn “kiến thức AI · tham khảo”. Tên bốn chủ đề xuất hiện ở danh sách và lặp lại ở từng phần giải thích. | Kiểm cách trình bày gọn hơn, giữ giải thích và ví dụ hữu ích. F3 vẫn hiện nhãn tham khảo và bỏ thẻ nguồn AI. |
| “Thị giác máy tính” | Trả `MAT3562`, 3 tín chỉ, nguồn PDF trang 12 và thêm dòng mã tiên quyết chưa giải quyết `MAT2301`. | Với câu chỉ có tên môn, kiểm cách trả lời ngắn hoặc hỏi người dùng muốn biết nội dung, tín chỉ hay tiên quyết. Giữ dữ kiện và nguồn F2, đưa chi tiết tiên quyết khi câu hỏi cần đến. |
| Câu ngoài phạm vi hỏi đáp HUS | Chatbot chuyển hướng bằng lời nhắc dành cho câu hỏi về học phần. | Kiểm phản hồi ngắn, lịch sự và phù hợp với câu ngoài phạm vi. |

Đoạn chat chưa kèm mã chẩn đoán API, ID snapshot thực chạy, chế độ tìm
kiếm hoặc trạng thái Gemini của từng lượt. Các nguyên nhân như lỗi gõ, cách
nhận diện nội dung, lọc nguồn và guard được đối chiếu riêng trên snapshot v4.

### Nhận diện Tiếng Anh chuyên ngành — đã sửa offline

Trong v4, `MAT1205E` là **Tiếng Anh chuyên ngành khoa học máy tính**, thuộc
Khoa học máy tính và thông tin, phiên bản `QD3568-2023`. Khoa học dữ liệu
`QD3569-2023` có Tiếng Anh B1 (`FLF1107`). Trước khi sửa, từ “ngành” trong
tên rút gọn có thể đẩy câu hỏi về F1 hoặc lấy tổng tín chỉ chương trình. Câu
“gồm những gì” cũng chưa được nhận diện là một cách hỏi nội dung học phần.

| Câu hỏi kiểm lại | Kết quả ở bản local |
| --- | --- |
| Tên đầy đủ, tên rút gọn, “môn Tiếng Ạnh chuyên ngành gồm những gì?” hoặc “Nội dung MAT1205E?” trong KHMTTT | Khớp `MAT1205E`, vào F3 khi đã bật quyền tham khảo AI. Cách hỏi bằng lỗi dấu và cách hỏi bằng mã dùng cùng 5 đoạn của hồ sơ F3 v2. |
| “Tiếng Anh chuyên ngành có bao nhiêu tín chỉ?” trong KHMTTT | F2 trả 2 tín chỉ cho `MAT1205E`, trích PDF Quyết định 3568 ở trang 10. |
| “Tiếng Anh chuyên ngành thì sao?” | Trong KHMTTT, hỏi muốn biết nội dung, tín chỉ hay tiên quyết. Trong Khoa học dữ liệu, hỏi mã hoặc tên đầy đủ trong ngành đang chọn. |
| Tên đầy đủ trong sai ngành, mã không có trong ngành, tên có chuyên môn khác hoặc thiếu môn | Làm rõ theo phạm vi. Tên đầy đủ trong Khoa học dữ liệu gợi ý chọn KHMTTT. Tiếng Anh B1 giữ đúng hồ sơ riêng. |

Bằng chứng F3 được lấy từ hồ sơ `khmtt_7480113qtd_2022:MAT1205E` với nhãn
**kiến thức AI · tham khảo**. Bản sửa nằm ở checkout local `.cache/hus/demo_ctx` trên nhánh
`feat/hus-demo-course-context`. Phiên bản v4/lexical đạt 277 kiểm thử liên
quan và `--check`. Ca mẫu đã đối chiếu thêm ở cả `legacy` và `focused`.
Lượt này dùng 0 lời gọi Gemini. [Bộ kiểm nhận diện học phần](../.cache/hus/demo_ctx/tests/hus/test_specialized_english.py).

### Câu hỏi ngắn và cách trình bày — đã kiểm trên Chromium

| Câu hỏi | Kết quả trên demo local ở ngành Khoa học dữ liệu |
| --- | --- |
| “Tiếng Anh B1 có những kiến thức gì?” | Tra F3 cho `FLF1107` khi đã bật quyền tham khảo AI. Giữ phần tổng quan, giải thích, ví dụ và nhãn **kiến thức AI · tham khảo**. Bỏ danh sách chủ đề lặp khi đã hiện đủ tiêu đề phần chi tiết. Giao diện bỏ thẻ nguồn AI và số dẫn chứng AI. |
| “Thị giác máy tính” hoặc hỏi số tín chỉ | Tra F2 cho `MAT3562`, hiện **3 tín chỉ** và một liên kết PDF Quyết định 3569, trang 12. Chỉ hiện chi tiết `MAT2301` khi hỏi tiên quyết. Dữ kiện F2 và nguồn trong API được giữ nguyên. |
| “Thị giác máy tính thì sao?” | Hỏi lại ngay về học phần đã nhận diện và cho ba lựa chọn nội dung, tín chỉ, tiên quyết. Nếu hỏi tiếp “Còn tín chỉ thì sao?”, demo dùng mã `MAT3562` vừa nhận diện. |
| “Hôm nay thời tiết thế nào?” | Trả một câu hướng người dùng về phạm vi tra cứu HUS. |

Bản sửa nằm ở checkout local `.cache/hus/demo_ctx`. Đã kiểm với v4/lexical,
gồm 308 kiểm thử Python/trình duyệt, 21 kiểm thử JavaScript và `--check`. Ca
Gemini dùng phản hồi giả lập. [Bộ kiểm trình duyệt](../.cache/hus/demo_ctx/tests/hus/test_question_catalog_ui.py).

### Kiểm 100 câu hỏi mơ hồ với Gemini — 27/11

Chạy 100 câu, 25 câu mỗi ngành, qua API demo theo cấu hình
`a859f34 / hus-data-20261111-v4 / lexical / legacy` với `gemini-3.5-flash-lite`.
Có 49 câu tới Gemini và 51 câu được xử lý trước khi gọi model. Đã dùng
**62/92 lượt** được duyệt, gồm 43 lượt hiểu ý định và 19 lượt diễn đạt. Cả
62 lượt nhận HTTP 200 và có 0 fallback 429. Bảng chi tiết nằm trong vùng
`.cache` của workspace. [Kết quả 100 câu](../.cache/hus/ambiguity_100_20261127_r1/results.csv)
· [Tiền kiểm offline](../.cache/hus/ambiguity_100_20261127_r1/preflight.csv).

| Kết quả qua API demo | Số câu |
| --- | ---: |
| Trả lời bằng đầu ra Gemini được bộ kiểm tra chấp nhận | 19 (F1 6, F2 5, F3 8) |
| Yêu cầu làm rõ | 53 |
| Báo thiếu căn cứ | 20 |
| Đầu ra ở bước hiểu ý định bị từ chối | 8 |

- Cả 20 câu nối tiếp trong lượt đã lưu đều cần làm rõ, gồm sáu câu có gọi
  Gemini để hiểu ý định. Câu “Còn môn tiên quyết thì sao?” yêu cầu mã học phần
  ở bước tra F2. [Lượt kiểm offline sau sửa](#nhớ-học-phần-trong-phiên-chat-của-demo)
  được ghi riêng.
- **Nhận diện môn và chọn luồng:** “Thị giác máy tính thì sao?” đi qua bước
  hiểu ý định và trả nội dung F3 cho `MAT3562`. Câu gọi tên Tiếng Anh chuyên
  ngành ở Khoa học dữ liệu và câu gọi tên đầy đủ ở KHMTTT đều đi vào F1, rồi
  bị chặn ở bước kiểm bằng chứng trước Gemini. Trong KHMTTT, câu hỏi nội dung
  bằng mã `MAT1205E` trả được F3. Ca gõ “Tiếng Ạnh” ở Khoa học dữ liệu được
  Gemini nhận diện là cần làm rõ.
- **Kiểm đầu ra ý định:** Đã đối chiếu tám ca `output_rejected` và bổ sung
  nhãn chẩn đoán cho lượt sau. [Chi tiết đối chiếu](#chẩn-đoán-đầu-ra-hiểu-ý-định).

Một số câu đối chứng thực sự thiếu đối tượng, quyền F3 hoặc nằm ngoài phạm vi,
nên hỏi lại hoặc báo thiếu căn cứ là phù hợp. 19 câu được chấp nhận là số đo
qua API. Nhóm còn cần đọc đáp án và đối chiếu với câu hỏi, phạm vi và nguồn.

### Chẩn đoán đầu ra hiểu ý định

**Đã kiểm offline.** Cả tám ca trong lượt Gemini cũ có đúng một lần gọi
ở bước hiểu ý định. Gemini trả HTTP 200, API demo trả HTTP 502 và bản ghi
chỉ có mã `output_rejected`. Bản ghi hiện có không đủ để gán nguyên nhân
cụ thể cho từng ca. Hash của CSV và log JSONL cũ giữ nguyên.

| Ca cũ | Kết quả lượt đối chiếu trước bản sửa câu hỏi ngắn |
| --- | --- |
| `NH037` — ĐSTT 1 mấy tín thế? | Luật tra trực tiếp tín chỉ `MAT2300` qua F2, bỏ qua bước hiểu ý định. |
| `NH026`, `NH029`, `NH040`, `NH084`, `NH085`, `NH089`, `NH090` | Vẫn tới bước hiểu ý định. Khi provider giả lập trả JSON `clarify` hợp lệ, cả bảy nhận yêu cầu làm rõ, không sinh đáp án hoặc trích nguồn. |

Với đầu ra lỗi ở bước hiểu ý định, API giữ mã `output_rejected` và thêm
`intent_issue` từ danh sách cố định. Nhãn phân biệt lỗi phản hồi provider,
vượt giới hạn, JSON/schema, chọn sai thao tác, chọn thao tác trong `clarify`,
mã môn không khớp và đầu ra lặp lại thông tin xác thực. API và log không ghi
raw output, câu hỏi hoặc key bị lặp. Kết quả `clarify` hợp lệ trả HTTP 200.
Kiểm thử cũng xác nhận giữ phạm vi ngành, phiên bản và điều kiện câu hỏi.
Tổng cộng 292 kiểm thử liên quan đạt, gồm 16 ca API giả lập mới. Lượt kiểm
dùng 0 lời gọi Gemini thật. Bản sửa nằm ở checkout local `.cache/hus/demo_ctx`.
[Bộ kiểm](../.cache/hus/demo_ctx/tests/hus/test_question_interpretation.py).

### Audit hỏi đáp học vụ ngày 29/11

Lượt quét gốc đạt **62/77**. Sau sửa F2/F3 và sau tích hợp ngữ cảnh, hai lượt
API độc lập đều đạt **69/77**. Khi tính 12 lượt G3 theo chuỗi trên Chromium,
tổng đạt **74/77**. Sau khi thêm cách trả lời về độ khó và bắt đầu học, cùng
bộ câu hỏi đạt **72/77** qua API độc lập và **77/77** khi tính G3 theo chuỗi.
Bảng dưới đây ghi kết quả của lượt quét gốc. [Báo cáo QA và log](../reports/hus_llm_qa_audit.md).

| Phần kiểm | Kết quả và việc còn lại |
| --- | --- |
| **F2 và metadata** | 11/11 ca sửa định tuyến đạt. Số ca từ chối trong nhóm audit từ chối sai giảm từ 9/18 xuống 2/18. Resolver khớp giá trị và vị trí nguồn cho 290/290 tên Anh và 282/282 bản ghi có số giờ. Tám bản ghi thiếu giờ vẫn để trống. Tại thời điểm audit, câu “MAT2300 không được tính mấy TC?” trả 4 tín chỉ như câu khẳng định. |
| **Hội thoại** | Lượt audit gốc đạt 7/12. Năm câu rút gọn bị hỏi lại môn. Sau tích hợp, kiểm lại đủ 12 lượt trên Chromium với ngữ cảnh trong tab. [Kết quả hội thoại](#nhớ-học-phần-trong-phiên-chat-của-demo). |
| **Truy xuất và guard** | Lexical, vector và Hybrid đều đạt 32/37 câu replay, Recall@5 100% trên 5 câu có gold và 0 fallback truy xuất. G2-05 về sai phân và G2-07 về phép nối bị guard chặn dù Hybrid đưa đoạn đúng lên hạng 1. Trên 5 câu có search, HTTP trung vị khoảng 42 ms với lexical và 1,68 giây với Hybrid. Mẫu nhỏ dùng để chẩn đoán. |
| **LLM và bộ test offline** | 0 lượt Gemini thật. Trong mô phỏng rewrite tường minh, 49/49 ca tới transport dùng được đầu ra hợp lệ. Ba ca thiếu đáp án hoặc quyền dừng trước transport. Bộ offline toàn repo ghi 3.736 đạt, 7 fail, 4 lỗi teardown và 2 skip. Fail và lỗi teardown tập trung ở 9 test ID auto intent/UI quota vì câu kiểm đã được định tuyến F2, chuyển từ bước hiểu ý định sang bước diễn đạt. Ruff và kiểm catalog đạt. |

Lượt Gemini **6/6 rewrite thành công** trong báo cáo diễn ra trước bản sửa
P0. Lượt kiểm ngữ cảnh mới chạy trên server thử riêng với BM25. Phần cấu hình
Hybrid ở cổng 8011 mô tả checkout `.cache/hus/demo_ctx`.
[Chi tiết ngữ cảnh](#nhớ-học-phần-trong-phiên-chat-của-demo).

**Sau audit:** Checkout `hus-llm-rag` đã bổ sung hồi quy cho câu phủ định
“không được tính” và câu xác nhận “đúng không?”. Câu phủ định báo thiếu dữ kiện.
Câu hỏi tín chỉ thông thường và câu xác nhận vẫn trả 4 tín chỉ của MAT2300 kèm
nguồn. Bộ kiểm mô phỏng HTTP 403/429/503 riêng ở bước hiểu ý định và bước diễn
đạt F2. Hai ca UI dùng 429 để kiểm thông báo hạn mức và lượt hỏi offline sau đó.
306 kiểm thử liên quan, Ruff và `--check` 20 ca API đều đạt, dùng 0 lượt Gemini.
Kết quả này thuộc lần kiểm sau sửa trên checkout gốc. Điểm 62/77 thuộc lượt
audit đã lưu.
[Kiểm API F2](../tests/hus/test_scoped_f2_api.py) ·
[Kiểm hai bước gọi](../tests/hus/test_question_interpretation.py) ·
[Kiểm UI](../tests/hus/test_llm_rewrite_ui.py).

**F2 và đối sánh F3 sau sửa:** G4-03/09 trả tín chỉ và nguyên dòng tiên quyết
của cùng học phần, giữ trạng thái chưa rõ hoặc mâu thuẫn. G2-11 kiểm mã được
hỏi trong dòng của môn chính. G1-04/11 liệt kê các môn gắn trực tiếp với nhóm,
kèm loại bắt buộc/tự chọn và vị trí nguồn. G2-05/07 tìm được đoạn giải thích
sai phân và phép nối theo cách hỏi tương đương, với quyền F3 và các điều kiện
bằng chứng vẫn được kiểm. Replay lexical đạt 37/37, từ 32/37. Lượt mới dùng
0 lượt Gemini và giữ nguyên câu hỏi, gold và log audit gốc. Hai ca F3 cũng đạt
trên Hybrid với đúng index v4. Có 533 kiểm thử liên quan đạt, cùng Ruff,
`--check` và 8 kiểm thử JavaScript.
[Kết quả chạy lại](../.cache/hus/qa_audit_local_a859f34/f2_guard_20261129_r2/audit.jsonl).

**Độ khó và cách bắt đầu học:** G1-05 dùng hồ sơ F3 của MAT3305 để nêu chủ đề
tập mở và giải thích độ khó tùy nền tảng. G1-19 dùng dữ kiện F2 của MAT1207
khi quyền F3 tắt, kèm giới hạn của số tín chỉ khi đánh giá độ khó. G1-26 gợi ý
bắt đầu với “Dữ liệu và biểu diễn” từ hồ sơ F3 của MAT3533. Backend khóa ngành,
phiên bản và môn trước khi lấy hồ sơ. F3 vẫn cần quyền tham khảo và có nhãn AI.
485 kiểm thử liên quan đạt, gồm cách hỏi bằng tên, lệch phạm vi, câu ghép,
điều kiện và diễn đạt qua transport giả lập. Ruff và `--check` cũng đạt.
[Đối chiếu với mốc 74/77](../.cache/hus/qa_audit_local_a859f34/study_guidance_20261129_r2/comparison.json).

## 4. Hướng cải thiện phù hợp đồ án — đã triển khai một phần

**Câu hỏi tự nhiên → hiểu ý hỏi/ngành/môn/phép toán → lấy dữ liệu phù hợp →
Gemini tổng hợp/giải thích theo câu hỏi → kiểm dữ kiện → trả lời.**

- **Hiểu câu hỏi — đã làm offline:** luật rõ ràng đi trước; `routing_unknown`
  trong launcher Gemini dùng JSON chọn dataset/field/ngành/mã môn. Backend kiểm
  schema/định danh, giữ câu gốc và scope; không cho model chạy code/SQL hoặc tạo
  dữ kiện. Có thể thêm một call và độ trễ/quota.429 mới dùng đường offline;
  lỗi provider/JSON khác báo lỗi. Câu chưa rõ hỏi lại; chưa thay guard hoặc sửa
  mọi ca luật chọn nhầm field. [Chi tiết](RAG_INTENT_F2_CATALOG_2026_11_14.md).
- **F1/F2:** Gemini được tổng hợp từ dữ liệu đã lấy; tín chỉ, tiên quyết, số môn,
  edition và điều kiện vẫn do backend xác định. Đếm bằng mã môn duy nhất trong
  ngành/phiên bản đã chọn; nói rõ đếm toàn bộ danh mục hay môn bắt buộc/tự chọn.
  Tổng môn trong danh mục không đồng nghĩa mọi sinh viên phải học hết.
- **F3:** cho phép giải thích khái niệm, ví dụ hoặc so sánh dựa trên hồ sơ liên quan;
  phần bổ sung kiến thức chung của model cần được xác định rõ trong hợp đồng mới,
  có quyền F3 và nhãn AI. Không dùng kiến thức chung để tự bổ sung quy định HUS,
  tín chỉ/tiên quyết hoặc khẳng định đề cương chính thức. UI không cần dẫn chứng AI;
  ẩn thẻ nguồn không có nghĩa backend hiện đã cho phép sinh tự do.
- **Kiểm output:** đã có protocol focused chọn đủ phần liên quan trước model,
  giữ chuỗi từ/toán tử và literal số nghiêm; chưa cho paraphrase tự do. Hướng
  diễn đạt tương đương linh hoạt hơn vẫn cần thiết kế/đo riêng. Giữ facts, mã môn, phủ định, điều kiện, scope và nguồn
  thật của F1/F2. Dùng nhóm đọc nội dung để đánh giá đúng/đủ ý; không bỏ mọi kiểm
  tra hoặc coi schema JSON đúng là câu trả lời đúng.
- **Retrieval — đã chọn hybrid:** F1/F3 lấy ứng viên từ BM25 và ChromaDB với
  cùng bộ lọc ngành/phiên bản/môn/quyền F3, gộp bằng RRF rồi đưa bằng chứng cho
  Gemini. F2 tra/tính trực tiếp từ dữ liệu có cấu trúc, không dùng vector để đoán
  tín chỉ/tiên quyết/số môn. Embedding có thể tìm khái niệm gần nhau, không chứng
  minh hai môn/thuật ngữ tương đương. Chỉ gọi LLM khi qua scope/bằng chứng phù hợp.

### Nhớ học phần trong phiên chat của demo

**Đã tích hợp trên checkout gốc `hus-llm-rag` tại `a859f34`**, cùng các
thay đổi F2. Lượt đo dùng v4 / BM25 (`lexical`) / `legacy`, 0 lượt gọi Gemini.

- Demo giữ ngành, phiên bản và mã học phần đã xác định trong bộ nhớ của tab.
  Backend kiểm lại mã theo đúng phạm vi trước khi tra câu nối tiếp. F2 giữ
  dữ kiện và nguồn. F3 vẫn cần bật quyền tham khảo AI.
- Câu nêu rõ môn khác được tra riêng. Khi thiếu ngữ cảnh hợp lệ, bot hỏi lại
  mã hoặc tên môn. Đổi ngành, chọn nguồn khác phiên bản hoặc bấm **Chat mới**
  sẽ xóa học phần đang nhớ.
- Lượt trước trên checkout `.cache/hus/demo_ctx` đạt **20/20 câu nối tiếp**
  của bộ chẩn đoán, khớp dữ kiện và dẫn chứng
  với câu ghi rõ mã môn. 137 test Python và trình duyệt đạt, gồm ca đổi môn,
  thiếu ngữ cảnh, đổi ngành, đổi phiên bản và chat mới. `--check` đạt trên
  v4/lexical với 0 lời gọi Gemini. Lượt này xác nhận luồng offline.
  [Bộ kiểm API](../.cache/hus/demo_ctx/tests/hus/test_demo_course_context.py) ·
  [Bộ kiểm trình duyệt](../.cache/hus/demo_ctx/tests/hus/test_question_catalog_ui.py).

- Lượt mới giữ nguyên câu hỏi và kỳ vọng audit. Chromium đạt **12/12 lượt
  G3**, gồm **5/5 lượt nối tiếp** từng bị hỏi lại. Kiểm thử cũng xác nhận lấy
  được môn mới, bỏ ngữ cảnh khi đổi ngành, tra nguồn khác phiên bản hoặc mở
  chat mới. API độc lập vẫn đạt **69/77**, replay lexical **37/37**. Khi thay
  12 ca G3 của lượt độc lập bằng 12 kết quả trình duyệt, tổng là **74/77**.
  [Log API](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/audit.jsonl) ·
  [Log Chromium](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/g3_browser_r2.jsonl) ·
  [Đối chiếu điểm](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/comparison.json).
- Lượt kiểm rộng có 332 ca đạt và một test UI còn giả định câu sau luôn thiếu
  ngữ cảnh. Sau khi sửa test để bấm **Chat mới** trước ca này, nhóm trình duyệt
  chạy lại đạt 11/11. Ruff, 8 test JavaScript và `--check` 20 ca API đều đạt.

Chạy lệnh sau từ thư mục `SE_Project` và mở **http://127.0.0.1:8011/**.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag
```

Trong ngành Khoa học dữ liệu, hỏi “Môn Thị giác máy tính có bao nhiêu tín chỉ?”
rồi hỏi “Còn môn tiên quyết thì sao?”. Demo sẽ tra tiếp theo mã `MAT3562`.

### Hybrid v4 — đã chuẩn bị và kiểm local

**Cấu hình demo ngày 29/11:** `/hus/config` trên cổng 8011 xác nhận v4/Hybrid và
Gemini tự động đang bật. Launcher `tools.run_hus_llm` ở checkout demo riêng
chọn Hybrid mặc định. Tiền kiểm nhận ứng viên từ cả BM25 và ChromaDB, khớp
index v4 đã ghim. Có 33 kiểm thử liên quan đạt và 0 lượt Gemini ở lần đổi mặc
định. Có thể chọn lại BM25 bằng `--retrieval lexical`.

**Kiểm lại cho demo ngày 19/11:** cùng v4 và 20 câu dev, cả hai chế độ trả lời
13/20. Hybrid chạy đúng index trên 10 câu có search, chưa có thêm câu trả lời
hoặc đoạn tham chiếu dev vào top 5. Median RAG của các lượt có search là
0,0035 giây lexical và 1,522 giây hybrid. [Kết quả đo và CSV](RAG_HYBRID_DEMO_CHECK_2026_11_19.md).

Đã có [HUSHybridRetriever/RRF](../app/hus/hybrid_retrieval.py),
[service chọn retrieval](../app/services/hus_service.py) và
[runtime ChromaDB + E5 local](../app/hus/vector_runtime.py). Policy hiện có lấy
tối đa20 ứng viên mỗi nhánh, bỏ trùng/gộp RRF (hằng số60), trả top5; đây là cấu
hình khởi đầu, chưa chứng minh tốt hơn lexical trên câu hỏi của nhóm.

- Đã tạo contract/passages/index riêng `e5_small_v4_20261114`; giữ13 file bộ cũ/
  CURRENT nguyên hash. Sai pin hoặc contract v3 dùng với v4 bị từ chối.
- `.venv-hybrid` và cache model local đã kiểm112 package/9 file; tái sử dụng
  model cũ, không tải mới. Môi trường seed local, chưa phải cài PyPI sạch/máy khác.
- Cả hai launcher hỗ trợ `--retrieval hybrid`, `--model-cache`, `--check`.
  Profile ghim ba đường dẫn artifact/expected ID ngoài DB, không dùng nhầm v3.
  Check không đọc key, chỉ đạt khi **actual_mode=hybrid**, hai nhánh có ứng viên
  và đúng ID. [Lệnh chạy](HUS_RAG_QUICKSTART.md#chạy-hybrid-bm25--chromadb-với-v4).
- 16 cặp lexical/hybrid cùng snapshot đạt smoke;4F2/4F3 opt-out không gọi vector;
  5 ca HTTP thật trên môi trường mới đạt, rollback lexical20API/2.124menu/4hash đạt.
  Nhóm test104 và44 đạt có giao nhau. Google0, không coi đây là điểm nội dung.
- Số lịch sử: cold local65–156s, warm16ca khoảng3–9,3s. Sau tối ưu fingerprint,
  lượt cặp mới10ca có search đạt median RAG3,327s so với6,591s của hàm cũ,
  cùng runtime/snapshot. Cold mới56,484s được ghi riêng, không suy cải thiện cold
  từ hai thời điểm khác nhau; chưa gồm Gemini. [Số đo](RAG_HYBRID_LATENCY_2026_11_15.md).
- Vector lỗi mà dùng lexical là fallback **retrieval**, không có nghĩa chuyển
  LLM sang offline. Chroma binary/weights local bị ignore; máy nhận source phải
  chuẩn bị thêm theo quickstart. [Bằng chứng/giới hạn](RAG_HYBRID_V4_2026_11_14.md).

**Kết quả lịch sử của lượt20 câu tự nhiên:**002/005/008 bị “thì”→`thi`→assessment trước search;
004 chưa nhận diện cách hỏi khái niệm,001/017 cần làm rõ field/cấp ngành.
006 có target rank1 và019 rank3 nhưng guard vẫn từ chối.012 là đáp án khác duy
nhất: hybrid chọn PDF2015 ít chi tiết hơn DOCX2023 của lexical; cần quy tắc
edition/ý hỏi, không coi hai nguồn tương đương.009/014 có ý được hỏi nhưng dư
unit. Ba F2 trả đúng4/3/3 tín chỉ; hỏi tiên quyết008 chưa vào F2.010/015/020 giữ
đúng biên scope/quyền F3/môn không có. Chưa sửa runtime hoặc gold trong phép đo.
Lượt này **LLM tắt có chủ đích**, không phải Gemini hết lượt/fallback; chưa đo
Google hay cải thiện diễn đạt. Bỏ riêng “thì” trong diagnostic vẫn chưa ra đúng
intent, nên không chữa bằng xóa một token toàn cục. [Chi tiết](RAG_HYBRID_NATURAL20_2026_11_14.md).

**Sau sửa riêng router:** phân biệt trợ từ có dấu trước bỏ dấu, bổ sung cách hỏi
nghề nghiệp/tiên quyết/khái niệm và phép đếm đã có. Kiểm dev mới002/004/005/008
đi đúng nhóm và có nguồn;001/017 hỏi rõ ý cấp ngành. Không sửa kết quả đoạn trên,
không gọi đây là điểm mới hoặc đã sửa guard/edition/đủ ý. Giữ câu hỏi thi thật,
điều kiện/phủ định và kiểm source scope. [Báo cáo sửa](RAG_ROUTER_GRAMMAR_REPAIR_2026_11_14.md).

LLM có thể hiểu và suy luận, nhưng ứng dụng phải cấp đúng dữ liệu và cho phép
loại trả lời đó. Với dữ kiện học vụ của một phiên bản cụ thể, model vẫn không thể
tự biết chính xác chỉ từ kiến thức huấn luyện.

## 5. Các bước tiếp theo

Thành viên khác cài thử bản có sửa F2, ngữ cảnh học phần và gợi ý học từ F3.
Khi cần đo Gemini thật, thống nhất số lượt gọi và lưu kết quả riêng.

| Ưu tiên | Công việc | Hoàn thành khi |
| --- | --- | --- |
| **1 — Thành viên cài thử và đọc đáp án** | Dùng Windows 64-bit/Python 3.11, chạy `--check` rồi thử F1/F2/F3, câu hỏi nối tiếp và câu hỏi cách bắt đầu học. Nhóm đọc thêm kết quả các câu ngoài menu. [Quickstart](HUS_RAG_QUICKSTART.md) · [CSV 30 câu](../data/hus/review/student_content_ai_draft_20261114_r1/review_group_return.csv) · [CSV 100 câu](../.cache/hus/ambiguity_100_20261127_r1/results.csv). | Thành viên khác chạy được từ source đã nhận, ghi nhận đúng ý, đủ ý, dữ kiện, nguồn và nhãn AI. Với câu còn vướng, ghi ngành, phiên bản và nguyên văn câu hỏi. |
| **2 — Diễn tập và ghi kết quả demo** | Chạy kịch bản F1/F2/F3 trên cấu hình trình bày. Chuẩn bị index và cache trước nếu dùng Gemini mặc định Hybrid. [Kịch bản 6 phút](HUS_RAG_MANUAL_DEMO.md) · [Báo cáo đồ án](HUS_RAG_PROJECT_REPORT.md). | Nhóm kiểm được nguồn và nhãn AI. Nếu chạy Gemini, ghi riêng câu dùng model, lỗi, fallback và đối chứng. |

**Cách làm từ đây:** ưu tiên hoàn thiện luồng hỏi đáp trước. Các quy trình A7/L5/L6
chi tiết, A/B nhiều lượt, review chuyên môn toàn bộ dữ liệu và đóng gói nhiều
revision được giữ làm tài liệu tham khảo, **không là điều kiện bắt buộc cho bản đồ
án cơ bản**. Bộ khoảng30 câu ở trên là kiểm thử chức năng của nhóm, không thay thế
hoặc nâng điểm các lượt đánh giá cũ. Báo cáo/run/gold đã lưu giữ nguyên.

**Giới hạn thao tác:** bộ30 câu đã dùng đủ **24/24 Google call**, lượt kiểm F2 sau
diagnostic đã dùng đủ **1/1 call riêng**, xác nhận prompt F2 sau sửa cũng dùng đủ
**1/1 call mới**; không retry/đổi model.1 call chưa dùng của tác vụ trước đã dừng, không chuyển sang
tác vụ này. Đợt live tiếp theo cần thống nhất số call mới. Trước mắt giữ cap
1.024 output token/call; chỉ điều chỉnh sau khi thấy nhu cầu thực tế và được thống
nhất. Key lưu ở backend. Khi đưa thay đổi vào `main`, dùng feature branch, PR và
**Create a merge commit**
theo quy định nhóm.

Lượt ý định/F2 kết thúc với **11/12 lượt**, lượt focused ngày 19/11 dùng đủ
**3/3 lượt**, và lượt 100 câu ngày 27/11 kết thúc với **62/92 lượt**. 30 lượt
còn lại thuộc trần của lượt đã kết thúc. Mỗi lượt mới cần ngân sách riêng và
ghim code, dữ liệu, prompt và model. Trần hiện tại là 1.024 token đầu ra mỗi
lần gọi. Các bộ đã lưu là mốc đối chiếu của từng lượt.
