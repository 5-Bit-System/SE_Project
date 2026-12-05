# Thực trạng phần trích xuất nhu cầu của Trung và kế hoạch sửa chi tiết

Ngày rà soát: **08/11/2026, Asia/Saigon**. GitHub được đọc lại khoảng 01:27.

Phạm vi: PR #97, PR #100 trong lịch sử GitHub; đối chiếu với main hiện tại
`0bf2acedb65a7c706b972f8e0066543c4b4fe0a1`. Đây là báo cáo review, chưa sửa tính năng.

## 1. Kết luận để giao việc

**Chưa đủ điều kiện đưa nguyên phần extraction cũ trở lại sản phẩm.** Backend có
khung schema, vocabulary và kiểm tra đầu ra hữu ích, nhưng luồng từ giao diện đến
kết quả còn bỏ qua extraction và có thể không giữ giới hạn người dùng đã nói.

Các việc cần ưu tiên:

1. Nối đúng câu nhập tự do với lựa chọn biểu mẫu; quy định cách xử lý mâu thuẫn.
2. Bảo vệ giới hạn tín chỉ/số môn bằng backend, kể cả khi LLM trả JSON hợp lệ nhưng sai ý.
3. Sửa parser số để không xóa giới hạn hợp lệ khi gặp số tích lũy hoặc tổng chương trình.
4. Giữ hoặc yêu cầu xác nhận lại giới hạn hội thoại khi provider lỗi/tắt.
5. Sửa alias, tiếng Việt, số âm/thập phân và câu đổi ý trong fallback.
6. Đối chiếu lại trọng số UI, metadata môn và bộ kiểm thử trước khi nghiệm thu.

**Không quy toàn bộ vấn đề cho Trung.** Có lỗi phát sinh ở PR #100; có lỗi đã tồn
tại trong mã cũ; có khoảng trống tích hợp với UI; có phụ thuộc dữ liệu của cả nhóm.
Bảng mục 5 ghi riêng nguồn gốc để giao việc đúng người.

**Trạng thái hiện tại:** hai phần PR #97/#100 đã được revert trong main ngày
07/11. Review này đánh giá bản lịch sử và điều kiện sửa để phục hồi tính năng.
Một số vấn đề nền vẫn còn ở main sau revert; xem mục 9.

## 2. Xác định chính xác commit trong ảnh

Ảnh hiển thị merge PR #100 và các commit documentation/test của ngày 04/11.
Không có một commit duy nhất chứa toàn bộ chức năng Trung làm.

| Mốc | Branch / SHA | Chức năng và trạng thái đã đối chiếu |
| --- | --- | --- |
| [PR #97](https://github.com/5-Bit-System/SE_Project/pull/97) | `feat/llm-feature-extraction`, head `41d3783`, merge `86479f4` | Extraction dùng catalog, schema strict, preference dùng chung với advisor, score theo metadata và giới hạn bundle. GitHub: MERGED lúc 15:00:23 ngày 03/11. |
| [PR #100](https://github.com/5-Bit-System/SE_Project/pull/100) | `feat/metadata-intent-fallback-20261104`, head `8a7f78e`, merge `e9e5828` | Vocabulary ý định dùng chung, alias, nâng cấp fallback, công cụ thử provider. GitHub: MERGED lúc 16:19:49 ngày 04/11. |
| [Commit `8a7f78e` trong ảnh](https://github.com/5-Bit-System/SE_Project/commit/8a7f78ebaf8ffc826ce10d54e6d629dffafa2ee8) | `docs(memory): record authorized publication and fallback verification` | Chỉ thêm 48 dòng memory; không chứa implementation extractor. Cần xem cả PR #100 và nền PR #97. |
| [Revert PR #100](https://github.com/5-Bit-System/SE_Project/commit/de48f5f663d59e8e8b31b4497e20caf56013efaa) | `de48f5f` | Gỡ phần metadata intent normalization của PR #100. |
| [Revert PR #97](https://github.com/5-Bit-System/SE_Project/commit/15a8ecdbcbbaa1f968e85ab2b993269c97e41af4) | `15a8ecd` | Gỡ catalog-scoped extractor và phần tích hợp tương ứng của PR #97. |
| [Main hiện tại](https://github.com/5-Bit-System/SE_Project/commit/0bf2acedb65a7c706b972f8e0066543c4b4fe0a1) | `0bf2ace` | Local HEAD và GitHub main khớp tại lúc kiểm tra; hai revert nằm trong ancestry. |

Author account của hai PR được GitHub trả về là `23172c43`. Báo cáo dùng tên Trung
theo ngữ cảnh dự án/yêu cầu; không thay đổi author hoặc gán công việc của người khác
cho Trung. Việc revert giữ nguyên các commit gốc trong lịch sử.

Quy mô delta so với parent đầu của mỗi merge:

- PR #97: 14 file, 449 dòng thêm / 55 dòng xóa, bao gồm memory và tài liệu.
- PR #100: 9 file, 415 dòng thêm / 28 dòng xóa, bao gồm memory và tài liệu.
- Số dòng hoặc số commit không phải thước đo chất lượng/nghiệm thu tính năng.

## 3. Báo cáo cũ và cách thực hiện review mới

Báo cáo ngày 06/11 từng nằm ở `backups/review_main_metadata_20261106/REVIEW.md`.
Sau đợt dọn backup, nó nằm trong `backups/_archive/evidence-2026-11.zip`; không bị mất.
Bản được phục hồi nguyên nội dung để tham chiếu tại
[previous_review/REVIEW.md](../backups/review_trung_extraction_20261108/previous_review/REVIEW.md).

Báo cáo cũ xác định bốn lỗi: UI bỏ qua extractor, mất nhãn dữ liệu, nhầm “để” với
“dễ”, đọc sai số âm/thập phân; đồng thời ghi nhận năm trường metadata môn trống.
Bản này tái hiện lại và bổ sung giới hạn từ JSON hợp lệ, mất history, số ngoài
ngữ cảnh, đổi ý và tác động trọng số.

Cách kiểm tra:

- Dựng hai snapshot từ Git archive đúng `86479f4` và `e9e5828`, không checkout đè
  mã lịch sử lên app đang dùng.
- Chạy bằng `.venv` dự án, Pydantic **2.14.1**, thay cho môi trường Pydantic 2.7.4
  có hạn chế dependency được ghi ở báo cáo cũ.
- Dùng catalog fixture tổng hợp `demo`: A và E đủ điều kiện, mỗi môn 3 tín chỉ;
  các môn còn lại bị prerequisite chặn. A/E chỉ là mã test.
- Tạo payload bằng **hàm JavaScript thật** rồi đưa vào Pydantic request và service
  Python thật. Không gọi đó là test trình duyệt hay nghiệm thu HTTP toàn luồng.
- Provider trả dữ liệu do probe cung cấp hoặc ném `TimeoutError`; không gọi LLM thật.
- Chạy builder trên `hus_source.json` trong snapshot; không kết nối DB runtime.
- Đọc lại GitHub bằng CLI sẵn có, chỉ lấy metadata PR/main; không thay đổi remote.

Các dòng code lịch sử trong báo cáo đều chỉ tới commit `e9e5828`, trừ chỗ ghi khác.
File đã bị revert không còn ở đường dẫn tương ứng trên main hiện tại.

## 4. Phần đã làm được và nên giữ lại khi thiết kế bản sửa

| Thành phần | Kết quả kiểm tra | Giới hạn cần hiểu |
| --- | --- | --- |
| `ChatFeatures` strict, cấm trường lạ | Có kiểm tra enum, kiểu dữ liệu, giới hạn số, field ngoài schema. | Không chứng minh JSON đúng nghĩa câu người dùng. `{}` vẫn hợp lệ vì các field có default. |
| Vocabulary PR #100 | Có nhãn chuẩn dùng chung và extension riêng của catalog đang chọn. | Không tự tạo metadata tương ứng cho học phần. |
| Alias phần mềm | “phát triển phần mềm” được chuẩn hóa thành `software_engineering` trong fallback PR #100. | Alias của các chủ đề khác còn thiếu/lệch. |
| Fallback khi provider hỏng | Sai JSON, label không hợp lệ, exception chuyển sang deterministic fallback. | Fallback còn lỗi và chỉ đọc câu hiện tại. |
| Eligibility trước ranking | Recommendation lấy candidate từ engine deterministic, lọc mã ranking sau đó. | Không sửa được nhu cầu bị bỏ qua hoặc hiểu sai. |
| Giới hạn request | PR #97 lấy min giữa request và target đã trích xuất. | Nếu target bị mất/sai thì vẫn có thể vượt mức nói trong câu chat. |
| Advisor | Dùng chung preference/facts; kiểm tổng tín chỉ/số môn từ preference và mã đủ điều kiện. | Giới hạn đó chỉ đáng tin khi preference còn đúng. |
| Log fallback | Extractor log loại exception, không log nguyên chat/key trong nhánh này. | Không được suy ra toàn bộ hệ thống đã có kiểm toán privacy. |

Tài liệu lịch sử cũng đã nói rõ fallback chỉ xét câu hiện tại và validation chưa
chứng minh ngữ nghĩa. Vì vậy các hạn chế này không được trình bày như việc che giấu
khả năng; vấn đề là chúng chưa đáp ứng hành vi sản phẩm cần nghiệm thu.
[Hướng dẫn tại đúng bản PR #100](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/docs/LLM_FEATURE_EXTRACTION.md).

## 5. Danh sách cần sửa, mức độ và nguồn gốc

P1: ảnh hưởng luồng chính hoặc giới hạn đã nêu; cần xử lý trước khi phục hồi tính năng.
P2: sai diễn giải/tác động xếp hạng trong tình huống cụ thể; cần sửa và có regression.
Các mục có quan hệ với nhau; không cộng thành số sự cố độc lập của sản phẩm.

| ID | Mức | Vấn đề | Nguồn gốc / phạm vi giao việc |
| --- | --- | --- | --- |
| T01 | P1 | Payload UI làm service bỏ qua extractor. | UI `9a4225a` và điều kiện service đã có trước; PR #97/#100 chưa hoàn thiện tích hợp. Trung phối hợp frontend. |
| T02 | P1 | JSON hợp lệ nhưng thiếu/sai giới hạn vẫn được tin. | Biên validation/merge của extractor và service PR #97/#100; có nền service cũ. Trung xử lý phần bảo vệ preference. |
| T03 | P1 | Số tích lũy/tổng chương trình làm mất trần tín chỉ hợp lệ. | `_numeric_limit` được thêm ở `163a5f4`, PR #100. Trung sửa parser. |
| T04 | P1 | Fallback hội thoại mất trần tín chỉ/số môn của lượt trước. | Shared extraction PR #97 chỉ fallback câu hiện tại; PR #100 giữ thiết kế này. Trung + người phụ trách state/context. |
| T05 | P2 | Alias “khoa học dữ liệu” sinh `data` rồi bị loại. | Alias `data` cũ không được đồng bộ với vocabulary PR #100. Trung sửa normalization. |
| T06 | P2 | “để” thành `easy`, “nhé” thành `light`. | `đ → d` ở `1303851` làm phát sinh ca “để”; ca “nhé” thuộc matcher cũ. Không quy cả hai là lỗi mới. |
| T07 | P2 | Lấy đuôi số thập phân hoặc bỏ dấu âm. | Parser PR #100 chưa khắc phục lỗi đã có ở regex trước. Trung sửa khi phục hồi fallback. |
| T08 | P2 | Đổi chủ đề/loại môn vẫn giữ lựa chọn cũ. | Fallback/matcher hiện có; PR #100 chỉ sửa đổi ý cho số, chưa cho field khác. Trung bổ sung quy tắc. |
| T09 | P2 | `orientation`/`difficulty` bị UI đặt weight 0. | UI đã có trước PR #97; backend thêm khả năng chấm điểm nhưng chưa nối chính sách UI. Trung phối hợp frontend/product. |
| T10 | P1 phụ thuộc | Năm trường metadata tư vấn trống trên 290 membership. | Dữ liệu/builder hiện có; không phải extractor tự làm mất. Nhóm dữ liệu phụ trách, Trung công khai giới hạn. |

## 6. Phân tích từng mục và tiêu chí sửa

### T01 — Giao diện gửi preference khác null nên extractor không chạy

Vị trí: `recommendation-model.mjs:28`, `recommendation_service.py:53–73`,
`academic.py:365–374` ở bản lịch sử.
[Payload UI](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/static/recommendation-model.mjs#L28),
[service](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/services/recommendation_service.py#L53).

**Tái hiện:** form có `credits=20`, `workload=moderate`, directionLabel là nhãn
hiển thị. Câu nhập:

> Tôi muốn học phát triển phần mềm, thực hành, tối đa 3 tín chỉ và 1 môn tự chọn

| Quan sát | Payload UI nguyên trạng | Bỏ field `preference` để đối chứng |
| --- | --- | --- |
| Số lần spy extractor chạy | **0** | **1** |
| `interest_topics` sau service | `[]` | `[software_engineering]` |
| `orientation` | `null` | `practice` |
| `target_credits` | `20` | `3` |
| `target_course_count` | `null` | `1` |
| `course_type` | `required` | `elective` |
| Bundle fixture | **2 môn / 6 tín chỉ** | **1 môn / 3 tín chỉ** |

UI luôn tạo `preference`, còn service chỉ extract khi field đó là `None`.
`interest_topics` UI lấy nhãn hiển thị, ví dụ “Định hướng của mình”, thay vì ID chuẩn;
`validate_labels(..., reject=False)` loại nó. UI còn gán `course_type=required`
và đưa toàn bộ câu tự do vào `career_goal` kể cả câu không nói về nghề.

**Cần sửa:** phân biệt field do người dùng chọn rõ, default của form và câu tự do.
Thống nhất contract hợp nhất tại backend; UI gửi ID ổn định thay cho label dịch.
Không chỉ xóa `preference` vì sẽ mất workload/track/path người dùng đã chọn.

Nếu form và câu nói mâu thuẫn, quy định rõ cách ưu tiên hoặc trả yêu cầu xác nhận.
Ví dụ workload hiện tại có khoảng tín chỉ tối thiểu; câu yêu cầu 3 tín chỉ không
được âm thầm ghi đè policy hoặc bị âm thầm bỏ qua. Ca 3 tín chỉ ở trên dùng bản
UI lịch sử vốn chấp nhận 1–30; đối chứng main chỉ xác nhận xung đột vẫn chưa được xử lý.

**Đạt khi:** test từ hàm payload thật qua service/API chứng minh free text được xét,
ID giữ nguyên khi đổi ngôn ngữ, default không ghi đè câu nói, lựa chọn explicit
không mất, xung đột được xử lý công khai và budget sau hợp nhất được thực thi.

### T02 — Schema đúng chưa bảo vệ giới hạn hoặc phủ định trong câu

Vị trí: `feature_extractor.py:17–18,79–84`, `recommendation_service.py:72–73`,
`advisor_service.py:520–523`.
[Nhánh nhận JSON hợp lệ](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/recommendation/feature_extractor.py#L79).

**Tái hiện bằng provider giả:** người dùng nói “Tối đa 3 tín chỉ và 1 môn”.
Provider trả `{}` hoặc `{"target_credits":30,"target_course_count":20}`.
Cả hai đều được schema chấp nhận. Với request `max_credits=20`, service trả
**2 môn / 6 tín chỉ** trên fixture, vượt trần đã nói trong câu.

Một probe PR #100 khác trả thêm `interest_topics=[machine_learning]` trong khi câu
nói “không thích machine learning”. Label hợp lệ trong vocabulary nên vẫn được nhận.
PR #97 với vocabulary fixture rỗng từ chối label đó; không dùng kết quả này để
khẳng định ca label sai đã tái hiện giống nhau trên mọi catalog PR #97.

`min(request.max_credits, extracted.target_credits)` chỉ bảo vệ trần request; nó
không kiểm tra target có được câu người dùng hỗ trợ hay không. Khi provider trả
object rỗng, các giá trị null/default không kích hoạt fallback.

**Đây là kiểm tra biên backend, không phải bằng chứng provider thật thường xuyên
trả sai hoặc prompt injection thành công.** Chưa đo tần suất lỗi của model thật.

**Cần sửa:** tách ràng buộc cứng khỏi sở thích xếp hạng. Số giới hạn nhận diện chắc
chắn phải được đối chiếu với output LLM và policy form; field thiếu không được
tự động làm mất trần đang có. Giữ thông tin nguồn/căn cứ cho field để xử lý xung đột.
Không cố xác thực mọi ngữ nghĩa bằng một bộ regex duy nhất; điểm không chắc cần
yêu cầu xác nhận thay vì bịa giá trị.

**Đạt khi:** provider trả `{}`, bỏ target, tăng target, sai phủ định hoặc sai một
field không làm rộng giới hạn đã được xác nhận. Enum/vocabulary/eligible guard
vẫn hoạt động và output cuối được kiểm tổng tín chỉ/số môn độc lập.

### T03 — Một số ngoài ngữ cảnh xóa giới hạn hợp lệ đã đọc

Vị trí: `preference.py:34–52`, đặc biệt dòng 49–50.
[Parser ở PR #100](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/recommendation/preference.py#L34).

Hai câu đều cho `target_credits=null`:

- “Tối đa 3 tín chỉ; chương trình có tổng 120 tín chỉ”.
- “Tối đa 3 tín chỉ; tôi đã tích lũy 99 tín chỉ”.

Parser đọc được 3 nhưng tiếp tục bắt mọi số có đơn vị tín chỉ. Gặp số ngoài 1–30,
hàm `return None`, làm mất toàn bộ giới hạn vừa nhận. Số tổng chương trình/số đã
tích lũy không phải budget kỳ tới. Bản PR #97 chọn số đầu tiên nên trả 3 trong
các ví dụ này; regression liên quan trực tiếp helper mới `163a5f4` của PR #100.

**Cần sửa:** phân loại vai trò số: trần kỳ tới, mức đã tích lũy, tổng chương trình,
ví dụ, số bị phủ định, câu sửa ý. Số sai/khác ngữ cảnh không được xóa trần hợp lệ.
Nếu câu thực sự sửa thành số không hợp lệ, trả trạng thái invalid/needs clarification;
không biến invalid thành không có giới hạn rồi tiếp tục với budget mặc định.

**Đạt khi:** hai câu trên giữ trần 3; “9 tín chỉ, đổi thành 12 tín chỉ” cho 12;
“12 tín chỉ, đổi thành 99 tín chỉ” bị yêu cầu sửa/xác nhận, không tự dùng lại trần
mặc định. Ca phủ định/giới hạn dưới đang đúng vẫn phải qua regression.

### T04 — Hội thoại mất giới hạn cũ khi LLM tắt hoặc fallback

Vị trí: `advisor_service.py:37–48`, `feature_extractor.py:51–84`.
[Điểm chọn nhánh extraction/fallback](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/services/advisor_service.py#L37).

**Tái hiện:** lượt user trước nói “Tối đa 3 tín chỉ và 1 môn, tôi thích phát triển
phần mềm”. Lượt mới chỉ bổ sung “Ưu tiên thực hành nhé”.

- `extract_conversation()` có history nhưng provider timeout: fallback chỉ nhận
  message mới; target credits/count đều `null`, topic cũ mất.
- Khi LLM bị tắt, `_extract_session_preference()` cũng chỉ xét message mới.
- Gọi **`chat_advisor()` thật** với LLM tắt và history tổng hợp cho kết quả
  `mode=heuristic_fallback`, gợi ý A/E: **2 môn / 6 tín chỉ**.

Tài liệu PR #100 công khai việc fallback không kế thừa history. Đây là hạn chế
thiết kế đã biết, nhưng chưa đáp ứng kỳ vọng hội thoại giữ ràng buộc đang có.

**Cần sửa:** có state preference đã chuẩn hóa gắn đúng account/session/program/
revision hoặc cơ chế replay hữu hạn các lượt user. Câu bổ sung chỉ cập nhật field
liên quan; câu sửa/xóa có semantics rõ. Nếu không thể khôi phục đáng tin cậy, yêu
cầu xác nhận lại trước khi tạo bundle. Không nối thô toàn bộ history vào một regex:
cách đó không phân biệt giá trị cũ bị hủy, và có thể giữ dữ liệu sai ngữ cảnh.

**Đạt khi:** thêm “thực hành” không mất trần 3/1 khi provider timeout/tắt; đổi
thành 6/2 có kiểm chứng; xóa sở thích không xóa giới hạn khác. Logout, đổi ngành,
đổi binding/revision phải reset hoặc từ chối state cũ. Không lưu chat thật ra log/file.

### T05 — “Khoa học dữ liệu” không được chuẩn hóa về `data_science`

Vị trí: `preference.py:83–84`, `vocabulary.py:11–22`, `feature_extractor.py:21–31`.
[Alias fallback](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/recommendation/preference.py#L83).

| Câu | Output PR #100 với catalog fixture không khai báo extension `data` |
| --- | --- |
| `khoa học dữ liệu` | `interest_topics=[]` |
| `data science` | `interest_topics=[]` |
| `data_science` | `interest_topics=[]` |
| `phát triển phần mềm` | `[software_engineering]`, đối chứng đang đúng |

Alias cũ sinh `data`; vocabulary chuẩn có `data_science`, không có `data`.
Validator loại nhãn không hợp lệ, nên người dùng mất chủ đề trong nhánh fallback.
Ở PR #97, vocabulary HUS rỗng còn khiến nhiều nhãn khác bị loại; PR #100 đã cải
thiện điểm đó nhưng chưa sửa hết alias cũ.

**Cần sửa:** dùng một nguồn canonical IDs/alias cho prompt, fallback và validation;
hỗ trợ cụm đầy đủ tiếng Việt/Anh và canonical ID. Không ánh xạ máy móc mọi từ
“data”/“dữ liệu” thành data science vì có thể thuộc “cơ sở dữ liệu”.

**Đạt khi:** các cách gọi rõ ràng ra `data_science`, phủ định không tạo thích,
database vẫn ra `databases`; extension catalog này không lọt sang catalog khác.

### T06 — Bỏ dấu làm từ nối/lịch sự trở thành sở thích

Vị trí: `preference.py:19–21,105–114`.
[Hàm fold](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/recommendation/preference.py#L19).

- “Tôi muốn học lập trình **để** phát triển phần mềm” cho `difficulty=easy`.
- “Ưu tiên thực hành **nhé**” cho `workload=light`.

`để`, `dễ` đều trở thành `de` sau thay đổi `đ → d`; `nhé`, `nhẹ` đều thành `nhe`.
Biên từ không phân biệt được các cặp này. Không thể sửa dứt điểm bằng cách chỉ
thêm boundary cho regex.

**Nguồn gốc:** ca “để” xuất hiện khi ghép thay đổi `1303851` với alias độ khó cũ;
ca “nhé” đã có ở matcher trước đó. PR #97 không tái hiện ca “để” trong probe này.

**Cần sửa:** giữ nguyên token có dấu để phân giải, kết hợp cụm ngữ cảnh như “môn
dễ”, “khối lượng nhẹ”. Xử lý câu không dấu theo ngữ cảnh/độ chắc chắn. Giữ khả năng
hiểu “đổi thành”; không rollback toàn bộ hỗ trợ ký tự đ chỉ để tránh một ví dụ.

**Đạt khi:** “để …” và “nhé” không tự thêm preference; “môn dễ”, “học nhẹ” vẫn
được hiểu đúng; câu không dấu mơ hồ có chính sách rõ và không tự bịa sở thích.

### T07 — Số thập phân/số âm bị nhận thành số nguyên khác

Vị trí: `preference.py:37`; bản trước dùng regex tương tự.

| Câu | Thực tế PR #100 | Hành vi cần có |
| --- | --- | --- |
| `Tối đa 1.5 tín chỉ` | `target_credits=5` | Không lấy đuôi 5; nhận invalid/không hỗ trợ và phản hồi rõ. |
| `Tối đa 1,5 tín chỉ` | `target_credits=5` | Xử lý dấu phẩy thập phân như một token. |
| `Tối đa -2 tín chỉ` | `target_credits=2` | Không bỏ dấu âm để tạo giá trị dương. |

`\b` trước chữ số không ngăn engine bắt phần sau dấu chấm/phẩy/dấu âm.
Đây là lỗi còn tồn tại sau nâng cấp PR #100; probe cũng tái hiện trên PR #97 và
trên main sau revert, không gán nó là lỗi chỉ mới phát sinh ngày 04/11.

**Cần sửa:** tokenize toàn số có dấu/phần thập phân trước khi kiểm kiểu số nguyên
và khoảng hợp lệ. Đồng bộ logic cho tín chỉ và số môn; số không hợp lệ không được
làm rộng giới hạn đã xác nhận.

**Đạt khi:** số âm, thập phân dấu chấm/phẩy, số quá lớn, 0, chữ số nằm trong token
khác không sinh số đuôi hợp lệ; số nguyên hợp lệ và câu sửa ý vẫn đúng.

### T08 — Câu đổi ý chưa thay thế preference ngoài các trường số

Vị trí: `preference.py:24–31,94–103`.

- “Tôi muốn lập trình nhưng giờ chuyển sang học máy” trả cả
  `[machine_learning, programming]`, thay vì chỉ chủ đề mới trong câu đổi ý rõ.
- “Tôi muốn môn tự chọn, đổi thành môn bắt buộc” vẫn trả `course_type=elective`.
- “9 tín chỉ, đổi thành 12 tín chỉ” đã cho 12 đúng ở PR #100.

Topic matcher cộng tất cả từ nhận diện; course type chọn theo thứ tự dictionary.
Cơ chế sửa ý mới chỉ nằm trong `_numeric_limit`, chưa được áp dụng cho field khác.
Prompt yêu cầu current override history nhưng không thay đổi hành vi fallback.

**Cần sửa:** xử lý theo mệnh đề và vị trí; tách bổ sung (“và”), chuyển hướng
(“chuyển sang”), thay thế (“đổi thành”) và xóa (“không còn”). Không dùng quy tắc
“lấy nhãn cuối” cho mọi câu vì sẽ làm mất ý thích đồng thời nhiều chủ đề.

**Đạt khi:** hai câu chuyển hướng trên chỉ giữ ý mới; “thích lập trình và học
máy” vẫn giữ cả hai; loại bỏ một topic không xóa topic khác; provider tắt/hỏng
vẫn theo cùng contract sửa ý có thể kiểm chứng.

### T09 — Extract được soft feature nhưng UI vô hiệu hóa điểm tương ứng

Vị trí: `recommendation-model.mjs:31`, `scoring.py:63–74`.
[Trọng số UI](https://github.com/5-Bit-System/SE_Project/blob/e9e5828a575946c9fa3aa9f43486a5d90d43911a/app/static/recommendation-model.mjs#L31).

Các variant UI đều thêm `orientation:0, difficulty:0`.
Probe dùng course tổng hợp chỉ có orientation=practice và difficulty=easy:

- Preference khớp hai field, dùng weight UI: **score=0**.
- Cùng course/preference, dùng weight mặc định backend: **score=0.1429**.

Do đó sửa T01 để extractor chạy chưa đủ khiến hai field này tác động deterministic
ranking. Đây là chính sách UI có trước; không phải code score của Trung không chạy.
Các đường LLM ranking còn có hành vi riêng; probe không kết luận LLM luôn bỏ qua hai field.

**Cần sửa:** quyết định từng chế độ có xét orientation/difficulty hay không, công
khai trong contract. Nếu xét thì weight có tác dụng; nếu không xét thì không
quảng bá đó là tiêu chí đã cá nhân hóa. Không tăng weight chỉ để che thiếu dữ liệu.

**Đạt khi:** kiểm thứ tự ít nhất hai môn đủ điều kiện có metadata độc lập và khác
nhau; thay một preference làm đổi thứ tự đúng chính sách. Test phải dùng weight
UI thực tế, không chỉ dùng default `RankingWeights()`.

### T10 — Có từ điển ý định nhưng chưa có metadata môn để đối chiếu

Builder trên nguồn Git của đúng bản PR #100 cho:

| Chương trình | Số membership | `topics` có giá trị | `career_paths` | `orientation` | `difficulty` | `workload` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Khoa học dữ liệu — `khdl_7460108_2022` | 65 | 0 | 0 | 0 | 0 | 0 |
| KHMTTT — `khmtt_7480113qtd_2022` | 67 | 0 | 0 | 0 | 0 | 0 |
| Toán học — `toan_hoc_7460101_2022` | 90 | 0 | 0 | 0 | 0 | 0 |
| Toán tin — `toan_tin_7460117_2022` | 68 | 0 | 0 | 0 | 0 | 0 |
| **Tổng** | **290** | **0** | **0** | **0** | **0** | **0** |

Đây là số dòng môn theo từng chương trình, không phải 290 mã môn khác nhau.
Builder source của main hiện tại cũng cho cùng độ phủ trống ở năm trường này.
**Không kiểm tra DB đang chạy**, không suy các số trên thành kết quả audit DB.

PR #100 giúp hiểu `software_engineering` dù vocabulary catalog rỗng, nhưng không
chứng minh môn cụ thể dạy phần mềm, nhẹ hay thực hành. Keyword/name matching và
fact như loại môn vẫn có thể cho điểm; không kết luận toàn bộ ranking bằng 0.
KHMTTT có sign-off cấp dự án cho catalog/prerequisite cũng không có nghĩa năm
trường tư vấn trên đã được bổ sung hoặc trường xác nhận.

**Cần sửa/phối hợp:** nhóm dữ liệu lập danh mục metadata có căn cứ theo từng môn,
ghi evidence/review, giữ unknown khi thiếu; builder và publication riêng theo quy
trình revision. Trung phải trả về thông tin thiếu dữ liệu thay vì biến user intent
hoặc dữ liệu F3 do AI sinh thành fact chính thức.

**Đạt khi:** có báo cáo độ phủ theo field/ngành và test trên metadata được review
độc lập; môn không có evidence không được nhận fit reason khẳng định field đó.
Không cần bịa đầy 100% dữ liệu để demo: có thể nghiệm thu phạm vi nhỏ, công khai.

## 7. Những quyết định phải thống nhất trong bản sửa

Đây là lựa chọn contract, không gọi là lỗi đã tái hiện nếu yêu cầu sản phẩm chưa chốt.

| Câu hỏi | Điểm cần thống nhất và đề xuất |
| --- | --- |
| Form hay câu chat ưu tiên? | Ghi field explicit/default và nguồn cập nhật. Mâu thuẫn với giới hạn workload/cohort thì báo rõ hoặc yêu cầu xác nhận. |
| `course_type` là ưu tiên hay lọc cứng? | Code hiện dùng điểm ưu tiên. “Ưu tiên tự chọn” và “chỉ tự chọn” cần contract khác nếu muốn loại bắt buộc. Probe T01 đối chứng có thể vẫn chọn A: không gọi đó là lỗi filter mới nếu chưa có contract lọc cứng. |
| `prerequisite_tolerance` có tác dụng gì? | Chỉ là sở thích trên tập đủ điều kiện, nếu có scoring được thiết kế. Tuyệt đối không mở khóa prerequisite chưa đạt. |
| `career_goal` và `career_paths` khác nhau thế nào? | Một field văn bản mô tả, một field ID; câu học tập không mặc định thành nghề. UI không được gán nguyên mọi goal vào career. |
| Cách báo fallback? | Terminal tool có source/reason nhưng product response chưa có provenance extraction tương đương. Đề xuất `extraction_source`, field warnings và trạng thái cần xác nhận, không kèm key/chat log. |
| Kiểu dữ liệu invalid xử lý ra sao? | Phân biệt unset, user-cleared, invalid và unavailable; một `null` không đủ để bảo vệ limit khi merge. |

Không cần đổi API công khai chỉ vì đổi tên field nội bộ. Nếu thêm provenance,
thực hiện tương thích ngược và kiểm tra client/service/what-if/saved plan liên quan.

## 8. Đối chiếu commit để Trung biết bắt đầu sửa ở đâu

### 8.1. Các nhóm commit implementation của PR #97

| Commit | Nội dung thực tế | Việc review liên quan |
| --- | --- | --- |
| `2195b18` | Model career paths và soft-feature weights. | T09/T10; bảo đảm field có dữ liệu và weight thật sự dùng. |
| `0647f76` | Keyword boundaries, phủ định, giới hạn số/career. | T06/T07/T08; kiểm số và semantics, không chỉ boundary. |
| `40a775f` | Extractor strict theo vocabulary catalog. | T02/T04; object thiếu, state và fallback. |
| `0989979` | Score topic/career/soft metadata. | T09/T10; kiểm đúng metadata, không biến unknown thành match. |
| `e21b0de` | Factory adapter nhận catalog. | T01; kiểm adapter được tạo và thực sự gọi từ luồng UI. |
| `33f16a5` | Label validation và extracted budget ở recommendation. | T01/T02; min budget chưa đủ nếu target mất/sai. |
| `ddb5802` | Response advisor có preference. | Giữ khả năng quan sát preference; cân nhắc provenance field. |
| `651bdc2` | Advisor dùng chung extraction và budget. | T04; giữ limit/history cả khi tắt/timeout provider. |
| `6846b72` | Bind API adapters với selected catalog. | T01; thêm test request từ UI qua API vào service. |
| `ae6c6f6` | Academic endpoint dùng scoped extraction. | T01; API hiện chuyển preference UI nên service bỏ extraction. |
| `e95b57f`, `66836df` | Test schema, fallback, vocabulary, history, budget. | Mở rộng theo mục 10; provider giả chưa kiểm ngữ nghĩa thực. |
| `598fed0`, `511b048`, `519ab38` | Hướng dẫn, README, memory. | Cập nhật theo contract cuối và bằng chứng mới, không sửa để chỉ đổi số test. |
| `41d3783` | Merge main vào source branch. | Giữ lịch sử; không là nơi sửa thuật toán extraction. |

### 8.2. Hai mươi commit của PR #100

| Commit | Nội dung thực tế | Phải sửa / giữ / bổ sung |
| --- | --- | --- |
| `8898877` | Canonical topic/career IDs. | Giữ nền vocabulary; đồng bộ fallback T05. |
| `f47e697` | Alias phần mềm/thị giác. | Giữ các ca đúng, mở test alias Việt/Anh theo T05. |
| `7a93507` | Extension vocabulary theo selected catalog. | Giữ cách ly ngành; regression cross-catalog. |
| `af6794c` | View preference dưới tên field metadata. | Chỉ là projection; không dùng làm dữ liệu học phần T10. |
| `dc7b499` | Validate nhãn theo vocabulary chung. | Giữ validation; kiểm nhãn hợp lệ nhưng sai ý T02. |
| `e0c7e40` | Prompt có IDs/aliases/schema. | Không dùng prompt thay cho guard giới hạn; T02/T04/T08. |
| `1303851` | Fold ký tự đ thành d. | Sửa va chạm “để/dễ” T06; giữ “đổi thành”. |
| `163a5f4` | Numeric negation, upper bounds, correction. | T03/T07: scope số, token trọn vẹn, không xóa trần. |
| `0e890d2` | Phủ định loại môn. | Giữ ca phủ định; thêm câu sửa ý T08. |
| `ed09757` | Career intent rõ và bounded. | Giữ phân biệt học/nghề; phối hợp sửa UI T01. |
| `567ef5a` | Software fallback aliases. | Giữ software_engineering; bổ sung data_science đúng T05. |
| `536f7bf` | Terminal thử provider thật. | Có công cụ không đồng nghĩa đã đo chất lượng provider. Dùng tập kiểm riêng có nhãn. |
| `d352cad` | Lỗi HTTP terminal không in request URL. | Giữ xử lý này; không in key trong biên bản thử provider. |
| `c30a3ae` | In vocabulary/projection trong terminal. | Bổ sung provenance/expected comparison nếu dùng nghiệm thu. |
| `682e783` | Test shared vocabulary trên catalog rỗng. | Thêm alias dữ liệu bị thiếu T05. |
| `9626633` | Test alias/isolation/missing metadata. | Giữ test không bịa metadata; bổ sung mẫu course có evidence T10. |
| `4334c47` | Test số và sửa ý. | Thêm 1.5, 1,5, -2, cumulative/total và invalid correction T03/T07. |
| `f41d2e3` | Test type negation/career/provider fallback. | Thêm đổi type, state nhiều lượt và provider JSON hợp lệ nhưng sai T02/T04/T08. |
| `82504ab` | Hướng dẫn labels/provider testing. | Viết lại theo contract sửa và giới hạn dữ liệu/provider thực. |
| `8a7f78e` | Memory ghi publication/verification. | Không phải nơi sửa tính năng; giữ làm lịch sử. |

Đối chiếu nguyên commit trong tab Commits của [PR #97](https://github.com/5-Bit-System/SE_Project/pull/97/commits)
và [PR #100](https://github.com/5-Bit-System/SE_Project/pull/100/commits).
Các commit documentation/test không được coi là mười lỗi riêng của implementation.

## 9. Phân biệt bản PR lịch sử với main sau revert

| Hạng mục | Main `0bf2ace` quan sát được trong review này |
| --- | --- |
| `feature_extractor.py`, `vocabulary.py` mới | Không còn sau revert. Không có catalog-scoped extractor để chỉ sửa tại chỗ. |
| `AdvisorResponse.preference`, `career_paths` mới | Phần mở rộng tương ứng đã bị gỡ theo revert. |
| Adapter/ranker/LLM cũ | Vẫn còn. Không nói “đã gỡ toàn bộ LLM”. |
| UI gửi preference khác null | Vẫn còn; probe main thấy spy 0 lần, fixture 2 môn/6 tín chỉ. |
| UI soft-feature weights | Vẫn đặt orientation/difficulty=0 trong source. |
| Số âm/thập phân | Fallback cũ vẫn cho 1.5→5, -2→2. |
| “để” bị nhầm `easy` | Không tái hiện trên câu đối chứng sau revert `đ→d`; chưa chứng minh mọi câu cùng loại đều đúng. |
| “nhé” bị nhầm `light` | Vẫn tái hiện ở matcher cũ. |
| Phủ định topic | Probe main “không thích machine learning” vẫn tạo topic dương; còn nhận `advanced` do substring `kho` trong từ `khong`. Đây là matcher cũ, không phải lỗi mới của PR #100. |
| Metadata nguồn của năm field | Builder source main vẫn 0/290 cho mỗi field. Không có audit runtime DB mới. |

Revert là hành động gỡ tính năng, không phải bản vá hoàn chỉnh cho NLP/gợi ý.
Không dùng báo cáo này để revert thêm ranking/auth/UI/dữ liệu hoặc khôi phục toàn
bộ diff PR cũ mà không kiểm tra tương thích với main hiện tại.

## 10. Kiểm thử đã chạy và kiểm thử còn thiếu

### 10.1. Kết quả mới trong lần review này

| Kiểm tra | Kết quả | Ý nghĩa / phạm vi |
| --- | --- | --- |
| `tests/recommendations` + `tests/advisor` ở PR #97 | **30 passed** | Có test HTTP fixture trong nhóm, không dùng DB runtime. |
| Cùng hai thư mục ở PR #100 | **54 passed** | Test sẵn có chưa bắt các lỗi probe. |
| Node `check_recommendation_model.mjs` ở PR #100 | **Passed** | Kiểm payload/bounds/quota hiện hữu; chưa chứng minh extractor nhận free text. |
| Probe payload Node → Python service | Tái hiện T01; có đối chứng bỏ preference. | Chưa chạy UI trong Chrome thật. |
| Provider `{}` và numeric JSON sai hợp lệ | Tái hiện T02 ở cả hai snapshot. | Provider giả; không đo chất lượng model thật. |
| Provider label hợp lệ nhưng trái phủ định | Tái hiện T02 trên vocabulary PR #100. | Không kết luận model thật sẽ trả cùng JSON. |
| Fallback hội thoại và advisor service | Tái hiện T04 ở snapshot có probe cập nhật. | User history tổng hợp, LLM tắt/timeout. |
| Parser/alias/đổi ý/weights | Có output cụ thể trong JSON. | Không coi probe là toàn bộ bộ đánh giá NLP. |
| Builder source PR #100 và main | Đủ bốn catalog; coverage năm field như mục 6/T10. | Không publish, không kết nối DB. |

Hai lượt pytest đều có một cảnh báo Starlette/httpx deprecation sẵn có; không có
assertion failure. **Không cộng 30 + 54 thành 84 ca độc lập** vì hai tập chồng nhau.
Các probe ghi nhận hành vi sai ngoài các assertion của bộ test sẵn có.

### 10.2. Ma trận cần bổ sung trước khi phục hồi

| Nhóm | Ca kiểm bắt buộc | Điều kiện đạt |
| --- | --- | --- |
| UI/service/API | Form default, explicit field, custom direction, hai ngôn ngữ, payload không/ có preference, mâu thuẫn text/form. | Không bypass nhu cầu; hợp nhất có quy tắc; constraint được thực thi. |
| Budget | Provider bỏ target, `{}`, tăng target, timeout, giảm target, invalid correction. | Không vượt giới hạn đã xác nhận; invalid không trở thành unlimited. |
| Số và vai trò | 1, 30, 0, 31, 112, -2, 1.5, 1,5, số môn, tín chỉ tích lũy/tổng chương trình, học kỳ. | Bắt trọn token và đúng vai trò, không lấy đuôi hoặc nhầm học kỳ thành số môn. |
| Ngôn ngữ | Để/dễ, nhé/nhẹ, có/không dấu, phủ định, “không quá”, “ít nhất”. | Không thêm sở thích do va chạm hoặc ngược phủ định. |
| Alias | Data science, database, software, computer vision, canonical IDs, extension riêng. | IDs chuẩn; không lẫn topic/career và không rò ngành. |
| Đổi ý | Thêm hai topic, thay topic, xóa một topic, elective→required, giữ field không liên quan. | Replacement khác addition; field bị xóa không sống lại. |
| Hội thoại | Provider thành công/tắt/timeout/sai JSON/sai label, một câu bổ sung ngắn sau giới hạn cũ. | Trần/counter còn hiệu lực hoặc buộc xác nhận; không mất âm thầm. |
| Context | Logout, đổi account/ngành/revision, response tới muộn, saved plan/what-if. | Không dùng state/response sai context; eligibility giữ nguyên đúng revision. |
| Ranking | UI weights thật, hai môn metadata khác nhau, metadata null, name-only match. | Field có tác dụng đúng chính sách; unknown không thành fact. |
| Bảo vệ eligibility | Completed, blocked, foreign-major, prerequisite unverified, output mã lặp/ngoài tập. | Không lọt vào output; what-if không mở khóa môn. |
| Provider thực | Bộ câu cố định có nhãn kỳ vọng, field-level accuracy, constraint violations, fallback rate và độ trễ. | Công bố số đo/cấu hình/phạm vi; không dùng vài ảnh terminal thay đánh giá. |

Review này **không** gọi provider thật, đọc tài khoản/bảng điểm VNU thật, chạy
PostgreSQL, chạy browser thật/full suite, kiểm CI mới, restart app, migration hoặc
publish catalog. Các lần CI xanh trong memory là kết quả lịch sử, không rerun ở đây.

## 11. Thứ tự sửa đề xuất và trách nhiệm bàn giao

| Bước | Công việc cụ thể | Đầu ra để review |
| --- | --- | --- |
| 1 | Chốt contract form/text/hard limits/history/type preference và invalid state. | Ví dụ vào/ra, thứ tự ưu tiên, field ownership; giải quyết T01/T02/T04/T09. |
| 2 | Khôi phục có chọn lọc nền extractor trên branch tính năng từ main hiện tại. | Diff tương thích, giữ auth/CSRF/binding/revision và lịch sử gốc; chưa merge main. |
| 3 | Sửa numeric tokenizer và semantic merge hard constraints. | Regression T02/T03/T07, output bundle không vượt giới hạn. |
| 4 | Đồng bộ aliases, sửa ngữ cảnh tiếng Việt và câu đổi ý. | Regression T05/T06/T08, cả provider tắt/hỏng. |
| 5 | Nối UI payload và state hội thoại. | Test T01/T04/T09 từ request thật tới service/API; thêm browser cho thao tác người dùng. |
| 6 | Bàn giao coverage metadata và ví dụ được review. | Nhóm dữ liệu xử lý T10; Trung không tự sinh fact thay nguồn. |
| 7 | Chạy test scoped, regression liên quan và CI đúng SHA. | Lệnh, môi trường, commit, log/JUnit; phân biệt mock và provider thực. |
| 8 | Nếu được yêu cầu thử provider: dùng câu tổng hợp và đo theo field. | Report giá trị kỳ vọng/thực tế, lỗi, latency, model/cấu hình; không đưa key vào báo cáo. |
| 9 | PR và review trước khi phục hồi vào main. | Dùng source branch/PR phù hợp, giữ commit/authorship, Create a merge commit. |

Không cần yêu cầu Trung viết lại toàn bộ hệ thống. Phần trọng tâm của Trung là
extractor, parser, validation/merge và bộ đánh giá. Frontend/state/metadata cần
người phụ trách cùng xác nhận, vì chỉ sửa prompt sẽ không giải quyết T01/T09/T10.

Không cherry-pick/revert hàng loạt chỉ để phục hồi nhanh. Phải xác định commit gốc
đã ở ancestry và phần bị inverse; cách phục hồi cần giữ lịch sử thật và code tương
thích, không nhân bản commit rồi gán thành tác giả khác.

## 12. Bằng chứng và cách chạy lại

Thư mục local ignored:
`backups/review_trung_extraction_20261108/`. Không chứa DB dump, khóa provider
hay hồ sơ sinh viên lấy từ runtime. Snapshot chỉ lấy source đã tracked trong Git.

| Tệp | Nội dung |
| --- | --- |
| [github-readback.json](../backups/review_trung_extraction_20261108/github-readback.json) | Trạng thái PR #97/#100 và main đọc trực tiếp GitHub. |
| [source-manifest.json](../backups/review_trung_extraction_20261108/source-manifest.json) | Commit chính xác và SHA-256 archive hai snapshot. |
| [probe_review.py](../backups/review_trung_extraction_20261108/probe_review.py) | Mã tạo payload thật, provider giả, hội thoại, fallback và coverage. |
| [pr97-probes.json](../backups/review_trung_extraction_20261108/pr97-probes.json) | Kết quả quan sát PR #97. |
| [pr100-probes.json](../backups/review_trung_extraction_20261108/pr100-probes.json) | Kết quả quan sát PR #100, gồm advisor thật và provider giả. |
| [current_probe.py](../backups/review_trung_extraction_20261108/current_probe.py) | Đối chứng read-only trên source main hiện tại. |
| [current-main-probes.json](../backups/review_trung_extraction_20261108/current-main-probes.json) | Hành vi còn lại sau revert; coverage source, không phải DB. |
| [pr97-focused.xml](../backups/review_trung_extraction_20261108/pr97-focused.xml), [pr100-focused.xml](../backups/review_trung_extraction_20261108/pr100-focused.xml) | JUnit của hai lượt test sẵn có. |
| [previous_review/](../backups/review_trung_extraction_20261108/previous_review/) | Báo cáo/probe ngày 06/11 được phục hồi từ ZIP, giữ nguyên bản. |

Chạy lại trên snapshot PR #100 đã chuẩn bị, từ root PowerShell:

```powershell
Set-Location 'D:\SE_Project\backups\review_trung_extraction_20261108\pr100'
& 'D:\SE_Project\.venv\Scripts\python.exe' -X utf8 '../probe_review.py'
& 'D:\SE_Project\.venv\Scripts\python.exe' -X utf8 -m pytest tests/recommendations tests/advisor -q -m 'not postgres and not hus_postgres and not full_catalog_acceptance' --junitxml='../pr100-focused.xml'
node tests/frontend/check_recommendation_model.mjs
```

Đổi thư mục sang `pr97` và tên output XML để đối chiếu bản trước. Probe tự đặt
provider key rỗng/LLM tắt trong process và chỉ truyền provider giả; không sửa `.env`.
Không chạy `read_github.py` nếu chỉ cần tái hiện offline; script đó là bước đọc mạng riêng.

### Điều kiện kết thúc công việc sửa của Trung

- [ ] Đã thống nhất và ghi contract merge form/text/history, hard limit và clear/invalid.
- [ ] T01–T09 có ca regression phù hợp; không để test xanh chỉ vì vẫn bypass extractor.
- [ ] T10 có coverage/phạm vi nghiệm thu công khai; metadata chưa biết giữ unknown.
- [ ] Request UI và API dùng cùng canonical IDs, ràng buộc và policy weights.
- [ ] Provider hỏng/sai output không làm rộng giới hạn đã xác nhận.
- [ ] Completed/blocked/foreign-major/unverified prerequisite không được đề xuất.
- [ ] Có kết quả test/CI của đúng commit phục hồi; mock/provider thực được tách rõ.
- [ ] Bản sửa được review bằng PR, giữ tác giả và merge commit khi có yêu cầu xuất bản.

Hiện chưa đánh dấu các ô này hoàn thành: lần này chỉ tạo lại báo cáo chi tiết,
bằng chứng tái hiện và kế hoạch sửa. Không có commit/push/PR/merge hay thay đổi
chức năng, cấu hình, dữ liệu runtime trong lần review này.
