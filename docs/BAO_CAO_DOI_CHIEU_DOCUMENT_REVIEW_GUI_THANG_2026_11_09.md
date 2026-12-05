# Đối chiếu các vấn đề trong phần kiểm duyệt tài liệu — gửi Thắng

Ngày tổng hợp: **09/11/2026**.

Nhánh: `feat/document-review-remediation-20261108`.

PR: [#141](https://github.com/5-Bit-System/SE_Project/pull/141).

Snapshot đã đọc: `f0bce64c905e44eb86838c8445fac619959f18d7`, trùng commit hiển thị trong ảnh người dùng cung cấp. So với nền `cd9de3c`, snapshot local có 11 commit và 39 file thay đổi.

## 1. Mục đích và phạm vi kết luận

Báo cáo này nhắc lại các vấn đề được ghi nhận ngày 08/11, đối chiếu với thay đổi trong nhánh sửa của Thắng và đề xuất tiêu chí kiểm tra trước khi merge.

**Nhánh đã có code nhằm xử lý cả sáu nhóm vấn đề bên dưới. Không nên tiếp tục mô tả toàn bộ chúng là lỗi chưa được sửa trên PR #141. Tuy nhiên, đọc được code sửa và test không đủ để kết luận đã nghiệm thu hoàn toàn.**

Bằng chứng dùng trong báo cáo:

- Ghi nhận review ngày 08/11 được lưu trong memory dự án.
- Lịch sử commit, diff mã nguồn và nội dung test tại snapshot nêu trên, đọc bằng `git show`, `git diff` và `git grep`.
- Ảnh nhánh GitHub do người dùng cung cấp.

Giới hạn của lần đối chiếu này:

- Chưa chạy lại pytest, PostgreSQL, trình duyệt hoặc quy trình seed/sync.
- Chưa kiểm tra dữ liệu runtime, hồ sơ người dùng hoặc tài khoản thật.
- Kết nối GitHub không thành công; chưa xác nhận lại trạng thái PR, CI hoặc tip remote hiện tại.
- Các nhận xét về đường đi trong code là kết quả đọc tĩnh; những tình huống đề xuất kiểm tra thêm chưa được tái hiện trong lần này.
- Các số 179 tài liệu và 21 file chỉ có marker là mốc kiểm kê trước đây; test trong nhánh cũng có kiểm tra nhóm 21 file. Đây không phải kết quả đếm lại DB đang chạy.

## 2. Tổng quan sáu nhóm vấn đề

| Nhóm | Vấn đề ghi nhận ngày 08/11 | Thay đổi đã thấy trong nhánh | Trạng thái đối chiếu |
|---|---|---|---|
| P1.1 | Seed tự gán `approved` theo tên/loại tài liệu, thiếu bằng chứng người duyệt | Bỏ heuristic tự duyệt; tài liệu mới không trùng mặc định `pending`; cập nhật review JSON | Có code và test; cần xác minh tính hợp lệ của review qua toàn bộ các đường nhập |
| P1.2 | Sync áp quyết định cũ mà không kiểm hash và trạng thái published | Chỉ cập nhật khi hash khớp và `is_published = false` | Có điều kiện SQL và test; cần kiểm tra cả chuỗi seed → sync |
| P1.3 | JSON bị ghi trước commit, không quay lại khi DB rollback | Bỏ ghi file trong `review_document`; API export sau commit; thay file bằng `os.replace` | Có thay đổi và test; cần kiểm chứng với giao dịch DB thật và tình huống export lỗi |
| Nội dung | Có file chỉ chứa marker trang nhưng thiếu chặn phê duyệt | Thêm kiểm tra nội dung, `needs_ocr`, chặn approve và hiển thị cảnh báo | Có code và test; cần kiểm tra đường sync có cùng điều kiện bảo vệ |
| Phân loại | Tài liệu ngành khác bị xếp vào Toán học | Resolver phân loại; sửa metadata của 16 file; xử lý thêm 2 file ghim corpus qua resolver | Có code và test cho nhóm 18 tài liệu; cần xác nhận các nơi đọc dùng cùng quy tắc |
| Vận hành | Chưa nối sync vào startup nhưng dễ bị hiểu là tự đồng bộ | Thêm `AUTO_SYNC_DOCUMENT_REVIEWS`, mặc định tắt; gọi sync trong lifespan khi bật và dùng PostgreSQL | Có code và test lifecycle; cần mô tả đúng điều kiện hoạt động |

## 3. P1.1 — Tự phê duyệt khi seed, không có bằng chứng review

### Vấn đề trước đây

Trong công cụ tạo review ban đầu, code dựa vào `doc_type` và từ khóa trong tên file như `chuong-trinh`, `chuan`, `ctdt`, `nganh-`, `clc` để gán một số tài liệu thành `approved`.

Các bản ghi này có thể không có `reviewer_id`, nhưng lại mang lý do như đã đối chiếu và thời gian duyệt gán sẵn. Tên file có vẻ chính thức chỉ cho biết loại tài liệu, không chứng minh một người đã kiểm tra đúng nội dung và phiên bản.

Ví dụ: một file có tên chứa `ctdt-chuan` được đưa vào hệ thống. Nếu code tự đánh dấu đã duyệt, giao diện và bước công bố có thể hiểu rằng tài liệu đã qua kiểm định dù chưa có hành động đó.

### Thay đổi đã thấy

- Commit `2eccf78` bỏ nhánh tự duyệt theo từ khóa và cập nhật các review mồ côi.
- `create_initial_git_reviews_if_empty()` cho tài liệu mới không trùng trạng thái `pending`, `reviewer_id = null`, `reviewed_at = null`.
- Công cụ vẫn có nhánh tự từ chối tài liệu được xác định trùng nội dung; đây là quy tắc xử lý trùng, cần phân biệt với quyết định duyệt của người dùng.
- Export có điều kiện không xuất bản ghi `approved` thiếu reviewer từ DB.

Nguồn: [công cụ seed tại snapshot](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/tools/seed_real_crawled_documents.py#L35).

### Cần kiểm tra trước khi chốt

- [ ] Tên file hoặc loại `curriculum` không tự tạo ra `approved`.
- [ ] Review hợp lệ phải truy được người thực hiện, thời điểm, lý do và hash nội dung được duyệt.
- [ ] Phân biệt kiểm tra UUID đúng định dạng với bằng chứng người đó thực sự đã duyệt; UUID hợp lệ không tự chứng minh hành động review.
- [ ] JSON nhập vào thiếu reviewer hoặc thiếu bằng chứng không được tự nâng tài liệu thành đã duyệt.
- [ ] Có quy tắc rõ cho reviewer cũ không tồn tại trong DB đích; không tạo người duyệt giả hoặc âm thầm coi là review hợp lệ.

Test đã đọc: `tests/services/test_document_seed_heuristics.py`. Test có kiểm UUID và thời điểm; việc xác minh hành động duyệt thực tế vẫn cần bằng chứng riêng.

## 4. P1.2 — Áp lại review cũ lên nội dung thay đổi hoặc tài liệu đã xuất bản

### Vấn đề trước đây

Đường sync tìm tài liệu theo ID hoặc URL rồi áp trạng thái lưu trong JSON. Nếu cùng URL đã đổi nội dung, quyết định duyệt phiên bản cũ vẫn có thể được dùng cho phiên bản mới. Sync cũng thiếu điều kiện bảo vệ tài liệu đã xuất bản.

Hai tình huống cần ngăn:

1. Nội dung A đã được duyệt; nội dung B thay A tại cùng URL; sync đưa B thành `approved` theo review của A.
2. Tài liệu đang published; JSON cũ chứa `pending` hoặc `rejected`; sync sửa trạng thái của bản đã công bố.

### Thay đổi đã thấy

Commit `aee796d` thêm điều kiện vào câu `UPDATE`:

```sql
WHERE (id = :id OR url = :url)
  AND content_hash = :content_hash
  AND is_published = false
```

Review thiếu hash bị bỏ qua. Kết quả sync có thêm `hash_mismatches` và `protected_published` để ghi nhận những trường hợp không áp dụng.

Nguồn: [hàm sync tại snapshot](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/crawler/document_review_service.py#L631).

### Cần kiểm tra trước khi chốt

- [ ] Hash khớp và bản chưa published: áp review hợp lệ theo policy.
- [ ] Hash thiếu hoặc khác: không áp review cũ; giữ tài liệu chờ kiểm định đúng phiên bản.
- [ ] Bản published không bị đổi nội dung, hash, trạng thái hoặc thông tin review qua toàn bộ chuỗi seed → sync.
- [ ] Khi ID và URL không cùng chỉ tới một bản ghi, hệ thống không vô tình áp quyết định lên nhiều tài liệu.
- [ ] Sync nhiều lần cho cùng đầu vào có kết quả ổn định.

Test đã đọc: `tests/services/test_document_review_git_sync.py`, gồm ca khác hash và ca bảo vệ published. Hai ca này dùng thư mục seed trống; vì vậy cần thêm bằng chứng khi bước seed thực sự gặp file cùng URL nhưng nội dung đã thay đổi.

## 5. P1.3 — JSON và DB lệch nhau khi giao dịch thất bại

### Vấn đề trước đây

`review_document()` cập nhật DB rồi ghi ngay quyết định ra JSON, trong khi giao dịch DB của caller chưa commit.

Ví dụ:

1. Admin duyệt tài liệu; DB nhận lệnh cập nhật.
2. File JSON đã được ghi `approved`.
3. Ghi audit log hoặc commit thất bại; DB rollback.
4. DB giữ trạng thái cũ, JSON lại chứa quyết định chưa từng được commit.

Nếu lần sau sync đọc JSON này, quyết định không thành công có thể quay lại DB.

### Thay đổi đã thấy

Commit `e650b58` chuyển PostgreSQL thành nguồn trạng thái review chính:

- `review_document()` chỉ cập nhật DB.
- API approve/reject thoát thành công khỏi `with engine().begin()` rồi mới export.
- Export ghi file tạm có tên riêng và dùng `os.replace()`; có retry khi thao tác file lỗi.
- Nếu export sau commit thất bại, API ghi warning và vẫn trả kết quả review đã commit.

Nguồn: [API approve/reject](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/api/admin.py#L844) và [export JSON](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/crawler/document_review_service.py#L72).

**Ghi file bằng atomic replace giúp tránh file bị ghi dở; không đồng nghĩa DB và filesystem cùng nằm trong một giao dịch atomic.** Sau commit vẫn có khoảng thời gian DB mới hơn JSON, cần có cách phục hồi rõ ràng.

### Cần kiểm tra trước khi chốt

- [ ] Audit lỗi hoặc commit lỗi: DB rollback và JSON không đổi.
- [ ] Commit thành công: lần đọc bằng kết nối DB khác nhìn thấy quyết định trước khi export.
- [ ] Export thất bại: quyết định DB vẫn đúng, file cũ còn đọc được, có log và cách export lại.
- [ ] Chạy lại export tạo snapshot theo policy đã định, không khôi phục quyết định đã bị hủy hoặc chuyển về pending.
- [ ] Hai request cùng export không để snapshot cũ ghi đè snapshot mới.
- [ ] Sau lỗi không còn file tạm bị bỏ lại ngoài dự kiến.

Test đã đọc: `tests/services/test_document_review_dual_write_atomicity.py`. File có test dùng mock cho rollback, lỗi ghi file và API export sau giao dịch. Một test trong `test_document_review_git_sync.py` export trực tiếp từ connection còn trong transaction rồi gọi đó là mô phỏng post-commit; ca này chưa chứng minh tính hiển thị sau commit giữa hai kết nối PostgreSQL thật.

## 6. Nội dung rỗng hoặc chỉ có marker trang

### Vấn đề trước đây

Mốc kiểm kê ngày 08/11 ghi nhận 21/179 file Markdown chỉ có comment hoặc marker trang. Có file và có tiêu đề không có nghĩa đã trích được nội dung để duyệt hoặc phục vụ hỏi đáp.

Ví dụ nội dung chỉ gồm:

```html
<!-- page 1 -->
<!-- page 2 -->
```

Nếu được đánh dấu đã duyệt, người dùng có thể hiểu hệ thống đã kiểm tra một tài liệu thực tế chưa đọc được.

### Thay đổi đã thấy

Commit `0f927e0` thêm `is_meaningful_content()`:

- Loại frontmatter và HTML comment trước khi xét nội dung.
- Yêu cầu tối thiểu 50 ký tự còn lại.
- `review_document()` từ chối approve nội dung không đạt.
- Chi tiết tài liệu có `needs_ocr`; giao diện bổ sung cảnh báo và tooltip.
- Test kiểm tra 21 file tương ứng trong review JSON ở trạng thái pending với lý do chờ OCR.

Nguồn: [kiểm tra nội dung](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/crawler/document_review_service.py#L203).

### Cần kiểm tra trước khi chốt

- [ ] File rỗng, chỉ frontmatter, chỉ marker hoặc dưới ngưỡng đều bị chặn approve qua API.
- [ ] Đường sync/import không đưa chúng thành `approved` bằng cách bỏ qua kiểm tra trong `review_document()`.
- [ ] UI báo rõ chờ OCR hoặc cần bổ sung nội dung; trạng thái phải phù hợp với dữ liệu backend.
- [ ] Phân biệt “vượt ngưỡng ký tự” với “nội dung OCR đúng, đủ và được người duyệt xác minh”.
- [ ] Không công bố đã OCR xong chỉ vì có cờ `needs_ocr = false`.

Test đã đọc: `tests/services/test_document_quality_gate.py`, có các biên 49/50 ký tự, marker, frontmatter, service và API. Bộ kiểm tra này là bước chặn nội dung thiếu, không phải bộ đánh giá độ chính xác OCR hay nội dung học thuật.

## 7. Phân loại sai tài liệu vào Toán học

### Vấn đề trước đây

Một số tài liệu thuộc Hóa học, Sinh học, Địa chất, Vật lý, Môi trường… mang nhãn Toán học. Nhãn sai ảnh hưởng bộ lọc, số liệu admin và phạm vi dữ liệu nếu được dùng tiếp cho tìm kiếm/hỏi đáp.

### Thay đổi đã thấy

Commit `fc15aba` thêm `resolve_document_major()` để chuyển các tiêu đề/tên file có từ khóa ngành ngoài Toán sang `general`.

Nhóm được test gồm 18 tài liệu:

- 16 file được sửa frontmatter.
- 2 file thuộc corpus đã ghim được giữ nguyên bytes và phân loại lại qua resolver lúc seed.

Hai ngoại lệ được ghi trong test là `dia-ly-quan-ly-dat-dai-va-gisc--741abe80.md` và `quan-ly-cong-nghe-tai-nguyen-moi-truong-va-dia-chat--d73edbb5.md`.

Nguồn: [resolver phân loại](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/crawler/document_review_service.py#L542).

### Cần kiểm tra trước khi chốt

- [ ] Cả 18 tài liệu đều được seed thành phạm vi dự kiến; hai file ghim không bị sửa bytes.
- [ ] Các tài liệu Toán học thật không bị chuyển nhầm vì một từ khóa xuất hiện trong tiêu đề.
- [ ] Nơi đọc trực tiếp frontmatter hoặc dùng dữ liệu đã build có policy rõ cho hai file ngoại lệ; sửa resolver seed không tự cập nhật mọi artifact khác.
- [ ] UI và bộ lọc hiển thị đúng phạm vi sau khi dữ liệu được cập nhật có kiểm soát.

Test đã đọc: `tests/services/test_document_taxonomy.py`. Đây là quy tắc phân loại phục vụ quản lý tài liệu; không phải xác nhận tài liệu đó thuộc một chương trình đào tạo hoặc đủ điều kiện dùng làm nguồn học vụ chính thức.

## 8. Cơ chế sync khi khởi động

### Vấn đề trước đây

Có hàm sync và CLI nhưng chưa được gọi trong startup app. Vì vậy, việc hàm tồn tại hoặc chạy CLI thành công không chứng minh app tự đồng bộ khi khởi động.

### Thay đổi đã thấy

Commit `ddf6c12` thêm cấu hình:

```text
AUTO_SYNC_DOCUMENT_REVIEWS=false
```

Mặc định tắt. Lifespan chỉ gọi sync khi cờ bật và `storage_backend == "postgres"`. Sync chạy trong giao dịch DB. Nếu lỗi, code ghi warning rồi tiếp tục cho app khởi động.

Nguồn: [lifespan](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/main.py#L53) và [cấu hình](https://github.com/5-Bit-System/SE_Project/blob/f0bce64c905e44eb86838c8445fac619959f18d7/app/config.py#L24).

### Cần kiểm tra trước khi chốt

- [ ] Cờ tắt: startup không chạy seed/sync.
- [ ] Cờ bật với PostgreSQL: sync được gọi trong đúng lifecycle.
- [ ] Backend khác: không chạy đường sync PostgreSQL.
- [ ] Sync lỗi: rollback thay đổi và có thông tin vận hành phân biệt app chạy được với sync thành công.
- [ ] Tài liệu hướng dẫn nêu đúng mặc định và tác động; không tự bật cờ trên DB đang sử dụng chỉ để chứng minh tính năng.
- [ ] Có hướng dẫn chạy lại hoặc xử lý lỗi nếu startup tiếp tục sau một lần sync thất bại.

Test đã đọc: `tests/services/test_sync_lifecycle.py`, kiểm cờ mặc định, cách parse biến môi trường, bật/tắt theo backend và log khi sync lỗi bằng mock.

## 9. Những điểm cần xác minh thêm từ code hiện tại

Các mục dưới đây là nhận xét khi đọc snapshot, chưa phải kết quả tái hiện lỗi trong lần đối chiếu này. Nên kiểm tra trước khi tuyên bố các đường xử lý đã thống nhất.

### 9.1. Sync có thể đi vòng qua điều kiện phê duyệt của service

`sync_crawled_documents_and_reviews()` cập nhật trạng thái bằng SQL trực tiếp. Đường này có kiểm hash và published, nhưng chưa thấy gọi `is_meaningful_content()` hoặc từ chối `approved` khi không có reviewer hợp lệ. Reviewer không tìm thấy có thể trở thành `null` trong khi trạng thái vẫn lấy từ JSON.

Ca cần bổ sung: JSON chứa `approved`, hash khớp một tài liệu chỉ có marker và reviewer thiếu/không tồn tại. Kỳ vọng nên được chốt rõ: không áp approval thiếu điều kiện, có thống kê/log và giữ trạng thái an toàn.

### 9.2. Export đang giữ các mục có sẵn trong JSON

`_do_export_git_reviews()` bắt đầu bằng `load_git_reviews(path)` rồi bổ sung các hàng DB được chọn. Vì vậy, bộ lọc không xuất approval thiếu reviewer từ DB không tự xóa một approval lỗi đã tồn tại trong file cũ.

Cần quyết định JSON là snapshot đầy đủ từ DB hay bản tổng hợp giữ dữ liệu của nhiều môi trường. Sau đó test ít nhất các ca: DB chuyển review về pending, DB xóa bản ghi, file cũ chứa approval thiếu reviewer. Không nên gọi file là bản phản ánh hoàn toàn DB nếu vẫn chủ động giữ quyết định ngoài DB mà chưa có quy tắc.

### 9.3. Kiểm tra reviewer chưa thay thế yêu cầu giữ dấu vết người duyệt

Trong `review_document()`, reviewer UUID không tồn tại được chuyển thành `null`, nhưng code vẫn thực hiện quyết định. API bình thường lấy principal đã xác thực; cần kiểm tra thêm các caller và trường hợp dữ liệu không nhất quán.

Kỳ vọng cần thống nhất: review thành công phải có dấu vết hợp lệ, hoặc bị từ chối rõ ràng. Không nên chỉ sửa để tránh lỗi foreign key rồi chấp nhận approval không truy được người thực hiện.

### 9.4. Atomic replace chưa giải quyết thứ tự của hai exporter

Tên file tạm riêng giúp tránh hai request ghi cùng file tạm. Tuy nhiên, hai exporter vẫn có thể đọc hai snapshot DB khác thời điểm và hoàn tất theo thứ tự ngược nhau. Cần kiểm tra chính sách khóa, version hoặc cách tái export bảo đảm file cuối không lùi về trạng thái cũ.

## 10. Bằng chứng nên gửi kèm trước khi đề nghị merge

### Kiểm thử và môi trường

- [ ] Commit SHA được kiểm tra trùng tip PR đề nghị merge.
- [ ] Kết quả test ghi rõ số pass/fail/skip và phần nào chưa chạy; không chỉ ghi “all passed”.
- [ ] Test PostgreSQL dùng đích test được chỉ định tường minh và dữ liệu tổng hợp; không lấy DB ứng dụng làm chỗ thử seed/sync.
- [ ] Kiểm chứng rollback và post-commit bằng PostgreSQL thật, gồm lỗi audit/commit, export lỗi và đọc qua kết nối khác.
- [ ] Kiểm tra toàn chuỗi seed → sync với nội dung đổi hash, published, reviewer thiếu và nội dung marker.
- [ ] Test không sửa `data/hus/document_reviews.json` thật hoặc để dữ liệu fixture lẫn vào bản xuất.

### Giao diện và vận hành

- [ ] Trình duyệt thể hiện rõ tài liệu chờ OCR và phản hồi khi approve bị chặn.
- [ ] Kiểm tra approve/reject, bộ lọc ngành và reload dữ liệu bằng API tương ứng.
- [ ] Nếu dùng request giả lập, ghi rõ đó là kiểm tra UI với fixture; không gọi là nghiệm thu DB end-to-end.
- [ ] Có cách nhận biết và khắc phục export lỗi hoặc startup sync lỗi.

### Công bố

- [ ] Cập nhật mô tả PR theo đúng hành vi cuối: DB giữ trạng thái chính, JSON xuất sau commit, startup sync mặc định tắt.
- [ ] CI trên SHA cuối hoàn tất; ghi riêng kết quả local và GitHub CI.
- [ ] Giữ nhánh/PR và commit gốc của Thắng; merge bằng **Create a merge commit** theo quy tắc dự án.
- [ ] Việc merge code không tự đồng nghĩa đã chạy seed/sync, sửa DB hiện tại hoặc xác minh học thuật các tài liệu.

## 11. Kết luận gửi Thắng

Các vấn đề ngày 08/11 tập trung vào tính tin cậy của trạng thái kiểm duyệt: ai duyệt, duyệt nội dung nào, bản published có bất biến hay không và DB/JSON có phản ánh đúng quyết định đã lưu hay không.

Nhánh PR #141 đã có thay đổi theo hướng xử lý cả sáu nhóm. Đề nghị hoàn tất kiểm chứng các đường sync/export và gửi bằng chứng trên SHA cuối, đặc biệt cho approval thiếu reviewer, nội dung chỉ có marker, JSON cũ và giao dịch DB thật. Sau đó mới chốt các mục đã sửa và phần còn giới hạn trong mô tả PR.

Báo cáo này chỉ đối chiếu tài liệu/code. Trong lượt lập báo cáo không sửa implementation, chạy test, seed/sync, thay cấu hình, commit/push, thao tác PR hoặc gửi nội dung cho người khác.
