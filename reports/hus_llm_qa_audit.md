# Audit hỏi đáp học vụ HUS trên checkout local

**Cập nhật ngày 29/11/2026 · `hus-llm-rag` · HEAD `a859f346c6435cf45fa168c1135ad19009a8a946`**

Lượt quét gốc đo working tree có bản sửa định tuyến F2 chưa commit. Bản kiểm kê ghi nhận **2.713 tệp được Git theo dõi** và mã băm của **85 đầu vào audit**. Các lượt kiểm sau dùng cùng HEAD với thay đổi local bổ sung. Lượt tích hợp ngữ cảnh dùng policy `legacy`, BM25 (`lexical`) và tắt Gemini trên server thử riêng. [Bản kiểm kê lượt gốc](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/checkout_manifest.json)

Demo HUS dùng `app.hus.demo:app` và `POST /hus/chat`. `app.main:app` chạy các router sản phẩm riêng cho API, xác thực, portal và học vụ. Trong lượt quét gốc, cả 3 ca kiểm thử biên chạy riêng đạt, gồm HUS chat trả 200 ở demo và 404 ở app chính. Tính năng nhớ học phần trong tab đã được tích hợp vào checkout `hus-llm-rag` dùng cho lượt kiểm mới. [Kiểm thử biên hai ứng dụng](../tests/integrations/test_rag_merge_boundaries.py) · [Ghi chú tiến độ](../docs/RAG_PROGRESS_AND_NEXT_PLAN.md)

Các phép đo dùng **`hus-data-20261111-v4`**, SHA-256 `ed4c1ccb93da50829c6b6b960f22d1a077c433ed0a55c3a1e1bed832c1baf463`. Gold F2 lấy độc lập từ `database/data/hus_source.json`, SHA-256 `4be6e1ae4d4d5635f95628453de2bf138c62701cd7d4d5bf688d58611effaf16`. Qrels F1 lấy từ đoạn nguồn và qrels F3 từ hồ sơ có nhãn AI của release. [Dữ liệu nguồn](../database/data/hus_source.json) · [Release đã ghim](../data/hus/rag/CURRENT.json)

## Kết quả sau sửa và tích hợp ngữ cảnh

| Lượt kiểm cùng bộ 77 câu | Kết quả | Cách chạy |
|---|---:|---|
| Mốc quét gốc | 62/77 (80,5%) | Từng câu qua API, Gemini tắt |
| Sau sửa F2 và đối sánh F3 | 69/77 (89,6%) | Từng câu qua API, cùng gold và dữ liệu v4 |
| Sau tích hợp, chạy lại mọi câu qua API độc lập | 69/77 (89,6%) | Mỗi request chỉ có câu hỏi hiện tại |
| Sau tích hợp, tính G3 theo hội thoại | 74/77 (96,1%) | 65 ca API ngoài G3 và 12 lượt G3 chạy theo chuỗi trên Chromium |
| Sau bổ sung câu hỏi độ khó và cách bắt đầu học | 72/77 (93,5%) | Chạy lại API độc lập với cùng bộ câu hỏi và kỳ vọng |
| Sau bổ sung, tính G3 theo hội thoại | **77/77** | 65 ca API ngoài G3 và 12 lượt G3 chạy theo chuỗi trên Chromium |

**Cả bảy ca sửa F2/F3 đạt.** F2 trả được tín chỉ cùng dòng tiên quyết (G4-03/09), kiểm quan hệ giữa hai mã theo dòng nguồn (G2-11) và liệt kê học phần theo đúng nhóm, kèm loại bắt buộc hoặc tự chọn (G1-04/11). F3 lấy đúng đoạn về sai phân và phép nối SQL (G2-05/07). Hai ca F3 cũng đạt khi kiểm riêng trên Hybrid với index v4 đã ghim. Replay toàn bộ 37 câu của lượt mới chỉ chạy lexical và đạt **37/37**, từ 32/37 ở mốc gốc. [Log sau sửa F2/F3](../.cache/hus/qa_audit_local_a859f34/f2_guard_20261129_r2/audit.jsonl) · [Log API sau tích hợp](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/audit.jsonl)

**Hội thoại G3 đạt 12/12 trên Chromium**, từ 7/12 ở lượt API độc lập. Trình duyệt lấy mã đã xác nhận từ phản hồi trước và gửi mã, ngành, phiên bản ở lượt sau. Backend đối chiếu lại với danh mục. Cả năm câu nối tiếp khớp dữ kiện và dẫn chứng F2. G3-03 vẫn yêu cầu chọn đúng ngành và G3-04 trả lời sau khi người dùng đổi ngành.

| Ca | Học phần trong ngữ cảnh | Kết quả theo nguồn |
|---|---|---|
| G3-02 | MAT3507, Toán tin | 4 tín chỉ, trang 10 |
| G3-06 | MAT2303, Toán học | Tiên quyết MAT2302, trang 9 |
| G3-07 | MAT2303, Toán học | 5 tín chỉ, trang 9 |
| G3-10 | MAT1204, KHMTTT | Dòng nguồn gồm MAT3507 và MAT3514, trang 10 |
| G3-11 | MAT1204, KHMTTT | 3 tín chỉ, trang 10 |

Kiểm thử trình duyệt xác nhận câu nêu môn mới cập nhật ngữ cảnh, còn đổi ngành, tra nguồn khác phiên bản hoặc bấm **Chat mới** sẽ xóa môn đang nhớ. Khi thiếu ngữ cảnh, chatbot hỏi lại. Trạng thái chỉ nằm trong tab, còn API lịch sử vẫn trả 404. [Log Chromium và mã băm của các tệp đã kiểm](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/g3_browser_r2.jsonl) · [Đối chiếu điểm](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/comparison.json)

**Ba ca cuối đều đạt khi kiểm lại.** G1-05 dùng hồ sơ F3 của MAT3305 về tập mở và nêu độ khó tùy nền tảng. G1-19 giữ dữ kiện F2 có PDF của MAT1207 khi quyền F3 tắt và nêu rằng số tín chỉ chưa đủ để kết luận độ khó. G1-26 lấy đúng hồ sơ F3 của MAT3533 và gợi ý bắt đầu với “Dữ liệu và biểu diễn”. Hai ca F3 lấy đúng đoạn đã ghim. Replay lexical vẫn đạt 37/37. Lượt mới kiểm lại G3 qua Chromium, dùng v4/lexical/`legacy` và **0 lượt Gemini thật**. [Đối chiếu 74/77 và 77/77](../.cache/hus/qa_audit_local_a859f34/study_guidance_20261129_r2/comparison.json)

Lượt bổ sung câu hỏi độ khó và cách bắt đầu học có **485 kiểm thử liên quan đạt**, gồm diễn đạt qua transport giả lập. Ruff và `--check` 20 ca API cũng đạt. Ở lượt tích hợp ngữ cảnh trước đó, bộ kiểm rộng có 332 ca đạt và một test UI còn giả định thiếu ngữ cảnh. Sau khi chỉnh ca đó để bấm **Chat mới** trước lượt hỏi, nhóm trình duyệt chạy lại đạt 11/11. Tám test JavaScript đạt ở lượt đó. [Kiểm hồi quy API](../tests/hus/test_scoped_f2_api.py) · [Kiểm giao diện](../tests/hus/test_question_catalog_ui.py)

## 1. Kết quả chạy lại

Phần 1–3 ghi lại hiện trạng và số liệu ở lượt quét gốc, trước các bản sửa được xác nhận ở trên.

| Nhóm | Số lượt | Pass | Fail | False Refusal | Fallback LLM |
|---|---:|---:|---:|---:|---:|
| 1. Bốn ngành và thuộc tính | 28 | 23 (82,1%) | 5 (17,9%) | 5 (17,9%) | 0 |
| 2. Mơ hồ và bẫy ngữ nghĩa | 19 | 16 (84,2%) | 3 (15,8%) | 3 (15,8%) | 0 |
| 3. Hội thoại nhiều lượt | 12 | 7 (58,3%) | 5 (41,7%) | 5 (41,7%) | 0 |
| 4. False Refusal Audit | 18 | 16 (88,9%) | 2 (11,1%) | 2 (11,1%) | 0 |
| 5. Replay nhóm 2/4 qua ba mode | 111 | 96 (86,5%) | 15 (13,5%) | 15 (13,5%) | 0 |

**62/77 lượt hỏi đạt (80,5%).** Có 76 cách hỏi khác nhau và một cặp đối chứng F3 dùng cùng câu, chỉ đổi quyền dùng kiến thức AI. Cột False Refusal tính lượt test mong có câu trả lời hữu ích nhưng nhận `no_information` hoặc `needs_clarification`. Ba ca G1-05/19/26 nằm trong chỉ số này theo gold và phản ánh thiếu tính năng hướng dẫn học hoặc giải thích độ khó. Khi tách chúng ra, còn 12 lượt không đạt ở các nhóm 1–4. Nhóm 5 lặp lại 37 câu đã có và được tính riêng. Cấu hình baseline và replay tắt LLM có chủ đích.

**P0 định tuyến F2 đã đạt 11/11 ca mục tiêu.** Mười ca dùng lại đúng câu hỏi trong audit đầu. G2-04 chuyển sang cách hỏi tiếng Việt “HĐH mấy tc vậy?” và trả đúng 3 tín chỉ của MAT3550E trong KHMTTT. CSDL nối đúng tới MAT3507 và trả 4 tín chỉ ở Toán tin. Các quy tắc mới phục vụ câu hỏi tiếng Việt. Tên tiếng Anh của môn vẫn là dữ kiện danh mục mà sinh viên có thể hỏi bằng tiếng Việt. Nhóm 4 giảm từ 9/18 xuống 2/18 ca từ chối. Cả hai hỏi hai thuộc tính. [Bộ hồi quy qua API](../tests/hus/test_scoped_f2_api.py)

**Độ chính xác F2.** Trong nhóm câu một trường, tín chỉ đạt 16/19, tiên quyết 9/12, số giờ 2/2 và tên học phần 8/8. MAT3325 giữ hai dòng tiên quyết mâu thuẫn và dẫn cả `[1]` và `[2]`. Gold có 179 dòng master, **174 mã thuộc 290 membership** của Toán học (90), Toán tin (68), KHMTTT (67) và KHDL (65). Có 60 mã dùng chung. Metadata trả đúng giá trị và đúng locator cho **290/290 tên Anh** và **282/282 bản ghi có giờ** khi gọi resolver trên toàn bộ membership. Tám bản ghi thiếu giờ đều được giữ ở trạng thái chưa có dữ kiện. Tất cả 290 giá trị `suggested_semester` là null. Dữ liệu tiên quyết chưa tách rõ loại quan hệ học trước, tiên quyết và song hành. [Kết quả kiểm metadata](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/metadata_check.json)

**Hội thoại và history.** Cả sáu tổ hợp GET/POST/DELETE trên `/chat/history` và `/hus/chat/history` trả 404 ở demo local. Vì vậy bộ QA chỉ đo được hành vi hội thoại qua các request liên tiếp. Ba chuỗi bốn lượt cho cùng kết quả khi gửi lại từng câu bằng client mới. Năm lượt dùng “môn đó”, “môn này” hoặc bỏ mã môn đều yêu cầu làm rõ. G3-03 nhận đúng cảnh báo lệch ngành và G3-04 trả đúng sau khi chọn ngành rồi ghi lại mã.

### Retrieval lexical, vector và hybrid

Python 3.11.9 trong `.venv-hybrid`, ChromaDB 1.5.9, Torch 2.15.0 và Transformers 5.22.1. Vector dùng cache E5 `intfloat/multilingual-e5-small` revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` và bản sao Chroma `hus-e5-passages-v3` có 1.822 passage, 1.818 chunk cha. Index ID `1188901040ec83539b3c0ffe72991bd6feb8cf2737610d9ece922ebaa60d43c6`.

Probe dùng câu tiếng Việt gốc cùng family, ngành, phiên bản và quyền F3. Gold Recall@5 là trung bình tỷ lệ chunk gold trong Top‑5. Hit@5 là số câu có ít nhất một chunk gold. Có **5/37 ca** replay có qrels F1/F3. Các ca F2 tra catalog có cấu trúc. Probe và search thật có thể khác bộ lọc field, nên xếp hạng chỉ so trong cùng đường đo.

| Mode thực chạy | Pass / Fail | Recall@5 · Hit@5 | HTTP p50 / p95 trên 37 câu | HTTP p50 / p95 trên 5 câu có search | Probe p50 / p95 |
|---|---:|---:|---:|---:|---:|
| lexical | 32 / 5 | 100% · 5/5 | 36,69 / 125,55 ms | 42,24 / 62,41 ms | 84,12 / 90,35 ms |
| vector | 32 / 5 | 100% · 5/5 | 14,04 / 1.062,27 ms | 1.058,70 / 1.236,43 ms | 1.071,40 / 1.273,56 ms |
| hybrid | 32 / 5 | 100% · 5/5 | 14,36 / 1.699,55 ms | 1.681,31 / 1.704,56 ms | 1.798,90 / 1.954,46 ms |

Cả 15 lượt search trong API và 15 probe thực thi đúng mode yêu cầu, **0 fallback retrieval**. HTTP được đo riêng ở lượt tắt trace và sau preflight. p95 dùng phương pháp nearest-rank, với 5 mẫu thì bằng giá trị lớn nhất. Preflight mất 0,71 ms lexical, 41,81 s vector và 9,86 s hybrid. Một phần phép đo độ trễ chạy đồng thời với bộ kiểm thử offline toàn repo. Mẫu 5 câu dùng để tìm lỗi, chưa đủ đại diện cho toàn corpus.

| Ca có gold nhưng bị guard loại | Chunk gold | Xếp hạng lexical / vector / hybrid trong search của API | Lý do |
|---|---|---:|---|
| G2-05 · MAT3388 và sai phân | `b6869846492961b467691559797af726` | 3 / 1 / 1 | Thiếu `tru`. |
| G2-07 · MAT3507 và phép nối | `ebfe23b305b5d91a9394d40acd961dcb` | 4 / 1 / 1 | Thiếu `cot`. |

### LLM và kiểm duyệt đầu ra

Đợt quét này thực hiện **0 cuộc gọi Gemini thật**. Bốn đối chứng dùng transport giả lập và bật rewrite tường minh. Mỗi lượt qua adapter dùng quy trình kiểm envelope, schema và độ bao phủ của bản local.

| Đối chứng | Lượt | Tới transport | Rewrite dùng | Fallback sau transport | Dừng trước transport |
|---|---:|---:|---:|---:|---:|
| JSON đúng và đủ bằng chứng | 52 | 49 | 49 (100%) | 0 | 3 `not_answered` |
| JSON sai cú pháp | 52 | 49 | 0 | 49 `invalid_output` | 3 `not_answered` |
| Thiếu coverage | 52 | 49 | 0 | 49 `evidence_coverage` | 3 `not_answered` |
| Timeout | 52 | 49 | 0 | 49 `timeout` | 3 `not_answered` |

Cả 208 response HTTP 200 giữ facts và danh sách nguồn canonical. Bản trích xuất được giữ khi fallback. Ba ca dừng trước transport gồm hai câu ghép G4 và một F3 opt-out. Cổng trả lời nằm ở `llm/generation.py:generate_reply:59`. Lỗi JSON xuất hiện tại `_validate_facts` của F2 hoặc `validate_compact_output` của F1/F3. Giới hạn 49/49 trong mô phỏng chỉ đo các phản hồi biết trước.

**Bằng chứng Gemini lịch sử.** Lượt trước P0 có 6/6 rewrite thành công, gồm 4 F2, 1 F1 và 1 F3. Facts và danh sách citation giữ nguyên. Fallback 0/6. Độ trễ HTTP trung vị 1,38 s, khoảng 0,95–2,68 s. Số liệu này thuộc lượt đo trước các thay đổi P0 hiện có. [Log Gemini lịch sử](../.cache/hus/qa_audit_local_a859f34/audit_live01.jsonl)

### Kiểm tra ngoài luồng chat HUS

Bộ offline toàn repo đã chạy hết **3.745 ca được chọn** theo bộ lọc CI. Pytest ghi **3.736 pass, 7 fail, 4 lỗi teardown, 2 skipped và 90 deselected** trong 29 phút 22 giây. Các fail và lỗi teardown thuộc **9 test ID** trong hai tệp kiểm auto intent và UI quota, xem mục 2. Các lỗi teardown ghi nhận lần thử đi vào HTTP transport đã bị fixture chặn. Hai ca skipped cần quyền tạo symlink trên Windows. Bộ lọc loại các ca `postgres`, `hus_postgres` và `full_catalog_acceptance` cần cấu hình riêng. [JUnit offline toàn repo](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/pytest_offline.xml)

Hai cảnh báo giải mã xuất hiện do subprocess của test metadata ghi theo encoding mặc định của Windows và tiến trình đọc dùng UTF-8. Chạy lại đúng hai ca với `PYTHONUTF8=1` cho kết quả **2/2 đạt**, không còn cảnh báo giải mã.

Ruff qua toàn repo. Hai lệnh kiểm tra catalog của CI đều đạt, gồm 4 fixture tổng hợp độc lập và mẫu metadata KHDL 65 môn. Quá trình quét đọc mã, chạy test và ghi log cục bộ. Báo cáo Markdown là tệp duy nhất được cập nhật trong lần quét này.

## 2. Chẩn đoán ca lỗi còn lại

Bảng dưới đây bao phủ **15 lượt** chưa đạt trong nhóm 1–4 ở lượt quét gốc. Đường dẫn bắt đầu từ `app/hus/`. Số dòng trỏ đến phiên bản code của lượt quét đó.

| ID và input | Kỳ vọng | Thực tế | Điểm chặn | Nguyên nhân |
|---|---|---|---|---|
| G1-04/11 · Danh sách học phần nhóm IV.2 Toán học và nhóm III Toán tin | Có MAT2505 ở nhóm tương ứng và phân biệt tự chọn với bắt buộc | `evidence_unavailable` | `answering.py:_program:481` | F2 có quy định nhóm nhưng nhánh này chưa xuất danh sách membership. |
| G1-05/19 · MAT3305 và MAT1207 có khó không? | Giải thích giới hạn của dữ liệu và chỉ dùng nguồn được phép | `routing_unknown` | `answering.py:_answer:294` | Chưa có ý định độ khó. Không thể suy độ khó tương đối từ giá trị đồng nhất trong catalog. |
| G1-26 · Bắt đầu học MAT3533 thế nào? | Chỉ dẫn chủ đề học từ F3 khi đã cho phép | `routing_unknown` | `answering.py:_answer:294` | Mẫu hỏi hướng dẫn học chưa ra family/field. |
| G2-05 · MAT3388, “trừ đi kỳ trước” | Đoạn giải thích sai phân | `evidence_rejected` | `answer_support.py:supported_hits:439` | Chunk đúng có trong Top‑5. Từ đặc hiệu `tru` thiếu trong thân đoạn nguồn. |
| G2-07 · MAT3507, “ghép hai bảng theo cột chung bằng SQL” | Đoạn về phép nối | `evidence_rejected` | `answer_support.py:supported_hits:439` | Exact-token guard thiếu `cot` dù retriever tìm đúng chủ đề. |
| G2-11 · MAT2505 có phải tiên quyết của MAT3507? | Xác minh mã MAT2505 trong dòng của MAT3507 cùng scope | `unsupported_operation` | `answering.py:_answer:187` | Hai mã bị chặn trước khi phân vai môn chính và môn tiên quyết. |
| G3-02/06/07/10/11 · “Môn đó mấy tín chỉ?”, “Học trước nó cần môn nào?” và lượt rút gọn tương tự | Áp mã từ lượt trước trong đúng phạm vi | `clarification_required` | `answering.py:_f2:545` | Request chỉ chứa nội dung hiện tại, nên khóa tra cứu thiếu mã. |
| G4-03 · MAT2307 có mấy tín chỉ và tiên quyết gì? | 4 tín chỉ và nguyên dòng tiên quyết | `unsupported_operation` | `answering.py:_answer:281` | Cổng một trường chặn câu ghép. |
| G4-09 · MAT2405 có mấy tín chỉ và học trước môn nào? | 3 tín chỉ và dòng MAT2303, MAT2301 | `unsupported_operation` | `answering.py:_answer:281` | Hai thuộc tính đã có trong cùng membership nhưng nhánh trả lời chỉ nhận một trường. |

Đối chứng scope hoạt động đúng. G2-12 có hai quyết định và bị chặn tại `answering.py:_answer:184`. W01 đưa hai phiên bản F1 vào guard và kích hoạt `answer_support.py:supported_hits:342`. G2-19 kích hoạt `CAREER_EXCLUSION` tại `question_routing.py:_requested_clauses:78`, loại vế “không hỏi giảng dạy” và trả thông tin doanh nghiệp. G1-12 dừng vì `permission_required` ở `answering.py:_answer:307`. W02 đổi riêng `allow_generated` trước retrieval và xác nhận shortlist rỗng khi tắt, có 5 chunk content khi bật.

### Lỗi và đối chứng bổ sung ngoài 77 lượt

| Đối chứng | Kỳ vọng | Kết quả chạy lại | Điểm liên quan |
|---|---|---|---|
| “MAT2300 không được tính mấy TC?” | Hỏi lại ý phủ định, hoặc báo thiếu dữ kiện về tín chỉ không được tính | HTTP 200, trả 4 tín chỉ như câu khẳng định. Hai đối chứng học lại và miễn thực hành được chặn đúng. | `question_routing.py:scoped_f2_has_unsupported_qualifier:285`, `answering.py:_answer:234`. Bộ kiểm điều kiện chưa nhận ra “không được tính”. |
| Test UI quota dùng “MAT3533 được tính mấy TC?” | Ca kiểm được lỗi 429 ở bước diễn giải ý định | `KeyError: interpretation`. Ca này đã vào F2 và nhận 429 ở `generation`. Backend giữ 3 tín chỉ và không gọi lại sau khi chạm quota. | `tests/hus/test_llm_rewrite_ui.py:139`, `llm/auto.py:AutoLLMPolicy._interpret:47`. |
| Các test auto intent dùng “MAT2300 được tính mấy TC?” làm input chung | Câu hỏi kích hoạt diễn giải intent để kiểm mock, HTTP status và số lần gọi | Chạy riêng thu được 41 pass, 6 fail và 4 lỗi teardown. Input đã có đáp án F2 sau P0 nên mock intent bị bỏ qua. Cơ chế chặn HTTP của bộ test bắt các lần thử đi sang transport viết lại. | `tests/hus/test_question_interpretation.py:26`, `llm/auto.py:AutoLLMPolicy._interpret:47`, `tests/conftest.py:67`. |

Đối chứng API dùng câu chưa ra intent “MAT3533 được quy sang đơn vị học trình thế nào?” vẫn nhận 429 ở `interpretation`. Cả đường intent và đường rewrite chỉ chạm transport giả lập một lần và dùng trạng thái quota cho lượt sau. Các kết quả phụ không tính vào 77 lượt chính. [Kiểm câu phủ định](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/scoped_credit_controls.json) · [Đối chứng quota](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/intent_quota_control.json) · [Test UI quota](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/intent_quota_ui_recheck.xml) · [Test auto intent](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/intent_unit_recheck.xml)

## 3. Phân tích nguyên nhân gốc rễ

1. **Định tuyến F2 có phạm vi rõ hơn sau P0.** `scoped_f2_fields` nhận cách hỏi tiếng Việt về tên, giờ, tín chỉ viết tắt và tiên quyết. `HUSAnswerer.scoped_f2_match` khóa mã theo ngành và phiên bản trước khi dùng tín hiệu này. `CitationResolver.course_metadata` kiểm mã, kỳ, trang, dòng, cột và hash nguồn. Câu ghép, danh sách nhóm và phép so sánh hai mã vẫn đi qua các cổng F2 hiện tại. Nhánh mới còn cần phân biệt phủ định gắn với dữ kiện, ví dụ “không được tính”, với câu hỏi xác nhận có từ “không” ở cuối.
2. **Bộ lọc từ nguyên văn chặn sau truy xuất.** `supported_hits` gom đoạn theo phạm vi nguồn rồi kiểm các từ đặc hiệu. Cách đó giúp bảo vệ phiên bản và điều kiện, nhưng bỏ sót “sai phân” và “phép nối” khi truy vấn dùng diễn đạt tương đương. Việc đổi thứ hạng qua vector không sửa lỗi tại bước này.
3. **Request chỉ có một lượt.** `demo.py:reply:69` đưa một `HUSQuestion` vào `chat.py`. UI hiện gửi câu, ngành, phiên bản và tùy chọn nguồn ở `app/static/hus-rag-demo.js:411`. Tầng suy luận và tra cứu chưa nhận mã môn đã xác nhận ở lượt trước.
4. **Phần lớn ca hỏi dữ kiện đi qua catalog.** 32/37 câu replay không có qrels F1/F3. P0 làm tăng độ trả lời F2 nhờ định tuyến và nguồn metadata. Retrieval chỉ tác động đến các câu tới bước search, với 5 ca đủ nhãn trong mẫu này.
5. **Rewrite dùng bằng chứng sau cổng trả lời.** Đối chứng cho thấy validator chặn JSON sai, thiếu coverage và timeout, rồi giữ bản trích xuất ở chế độ rewrite tường minh. Nếu backend chưa tạo answer có căn cứ, cổng `not_answered` dừng trước transport. Đường auto intent có logic riêng và thuộc các test offline với provider giả lập.

## 4. Trạng thái xử lý và việc còn lại

| Hạng mục | Trạng thái | Bằng chứng hoặc tiêu chí còn lại |
|---|---|---|
| P0 · Định tuyến và metadata F2 | Đã kiểm offline | 11/11 ca định tuyến mục tiêu đạt. Tên Anh và số giờ dùng vị trí nguồn đã kiểm theo phạm vi. |
| P0 · Phủ định tín chỉ và quota | Đã kiểm offline | “Không được tính mấy TC?” báo thiếu dữ kiện. Câu xác nhận có “đúng không?” vẫn giữ 4 tín chỉ và nguồn. HTTP 403/429/503 đã được mô phỏng riêng ở bước hiểu ý định và bước diễn đạt. |
| P0 · Câu F2 hai trường, quan hệ hai mã và danh sách nhóm | Đã kiểm offline | G4-03/09, G2-11 và G1-04/11 đạt. Kiểm hồi quy giữ dòng tiên quyết trống hoặc mâu thuẫn và chặn phạm vi xung đột. |
| P0 · Cách hỏi tương đương trong F3 | Đã kiểm offline | G2-05/07 đạt với đoạn nguồn đúng trên lexical và Hybrid. Giữ kiểm điều kiện số, phủ định và quyền F3. |
| P1 · Ngữ cảnh học phần trong tab | Đã tích hợp và kiểm Chromium | Năm câu nối tiếp đạt. Môn mới được nhận diện riêng. Đổi ngành, đổi phiên bản hoặc mở chat mới xóa ngữ cảnh. |
| G1-05/19/26 · Độ khó và cách bắt đầu học | Đã kiểm offline | Cả ba ca đạt. F3 dùng đúng hồ sơ và quyền tham khảo. Khi quyền F3 tắt, câu hỏi độ khó ở G1-19 dùng dữ kiện F2 và nêu giới hạn. |
| Retrieval và dữ liệu bổ sung | Còn mở | Mở rộng qrels F1/F3 trước khi so lại chất lượng và độ trễ ba chế độ. Chỉ bổ sung học kỳ hoặc loại quan hệ tiên quyết khi có nguồn. |

## Chạy lại và bằng chứng

**Kiểm lại ngày 30/11 trên nhánh tích hợp từ `main`.** Với v4/BM25/`legacy`,
API độc lập đạt **72/77**, replay đạt **37/37** và đối chứng truy xuất đạt
**3/3**. Lượt này dùng 0 cuộc gọi Gemini. Điểm có ngữ cảnh trong tab ngày
29/11 thuộc lượt Chromium ghi ở trên.

Các log dưới `.cache` chỉ có trên máy đã chạy. Dùng các script trong nhánh
`feat/hus-rag-qa-followup` để tạo log mới trên checkout khác.

- [Log lượt gốc gồm audit, replay ba chế độ và đối chứng LLM](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/audit.jsonl) · [Manifest mã nguồn lượt gốc](../.cache/hus/qa_audit_local_a859f34/rescan_20261129_01/checkout_manifest.json)
- [Audit API sau tích hợp](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/audit.jsonl) · [Hội thoại Chromium](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/g3_browser_r2.jsonl) · [Kết quả đối chiếu](../.cache/hus/qa_audit_local_a859f34/course_context_20261129_r1/comparison.json)
- [Audit API sau bổ sung câu hỏi độ khó và bắt đầu học](../.cache/hus/qa_audit_local_a859f34/study_guidance_20261129_r2/audit.jsonl) · [Hội thoại Chromium lượt mới](../.cache/hus/qa_audit_local_a859f34/study_guidance_20261129_r2/g3_browser.jsonl)
- [Script kiểm thử](../tools/audit_hus_llm_qa.py) · [Gold](../tools/hus_llm_qa_cases.py) · [Trace white-box](../tools/hus_llm_qa_trace.py)

```powershell
.venv-hybrid/Scripts/python.exe -X utf8 tools/audit_hus_llm_qa.py `
  --vector-index .cache/hus/llm_qa_audit_20261128/e5_small_v4_20261114 `
  --output .cache/hus/qa_audit_local_a859f34/audit_rescan_reproduction.jsonl
```

Dùng đường dẫn output mới để giữ log cũ. Lệnh trên mặc định chạy offline. Để
chạy lại audit API sau tích hợp, thêm `--modes lexical --skip-synthetic-provider`.
Riêng kết quả G3 có ngữ cảnh được đo qua Chromium và lưu trong log hội thoại.
