# Kết quả review bản sửa mới của Thắng — PR #141

Ngày kiểm tra: **09/11/2026**.

Nhánh: `feat/document-review-remediation-20261108`.

Commit đã lấy từ GitHub và kiểm tra: `72d291ed5aab7f2d201b314963e5db4fb56eaf49`.

PR: [#141](https://github.com/5-Bit-System/SE_Project/pull/141). Nền main tại lần đọc: `cd9de3c33988b5016d00582155592c9e0be0a590`.

## Kết luận

**Chưa nên merge.** Bản mới đã sửa một số điểm quan trọng, nhưng còn ba vấn đề P1 trong chuỗi export → seed → sync. Chúng có thể làm mất quyết định review hoặc đưa tài liệu chưa được duyệt về trạng thái `approved`.

Một điểm P2 về cập nhật phân loại cho dữ liệu đã nhập từ trước cũng chưa được giải quyết. Các kết quả kiểm thử đạt bên dưới không bao phủ hết những tình huống này.

## Phần đã cải thiện

So với bản `f0bce64`, nhánh có thêm bốn commit:

| Commit | Thay đổi |
|---|---|
| `2f81494` | Approve yêu cầu reviewer tồn tại; sync chặn approval thiếu reviewer và nội dung marker |
| `c4162ab` | Export xây lại JSON từ DB, bỏ giữ mục cũ; thêm khóa giữa các exporter trong cùng process |
| `0e7d65d` | Bổ sung test reviewer/content, seed-sync và rollback |
| `72d291e` | Cập nhật script chụp bằng chứng và bổ sung bốn ảnh vào repository |

Các sửa này xử lý đúng một phần nhận xét trước: đường approve không còn chấp nhận reviewer không tồn tại; sync đã gọi kiểm tra nội dung cho approval; export không giữ approval rác chỉ có trong JSON cũ. Khóa `threading.Lock()` bảo vệ các lần export trong cùng process, phù hợp với giới hạn chạy một worker của dự án; không phải khóa giữa nhiều process.

## P1.1 — Export ít bản ghi làm initializer ghi đè review thật

Vị trí:

- [`document_review_service.py:96`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/crawler/document_review_service.py#L96): export bắt đầu từ dict rỗng, chỉ chọn approved/rejected theo điều kiện truy vấn.
- [`seed_real_crawled_documents.py:39`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/tools/seed_real_crawled_documents.py#L39): chỉ giữ file có ít nhất 30 mục; file ít hơn bị tạo lại.
- [`seed_real_crawled_documents.py:105`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/tools/seed_real_crawled_documents.py#L105): CLI gọi initializer trước khi sync.

### Tình huống

1. DB có ít hơn 30 quyết định approved/rejected đủ điều kiện export.
2. API export thành công, tạo JSON chỉ chứa những quyết định đó. Đây là kết quả hợp lệ của exporter mới.
3. Chạy CLI seed/sync thông thường.
4. Initializer coi file ít mục là cần khởi tạo lại, ghi đè các review thành `pending` với reviewer/thời điểm rỗng.
5. Sync nhận các mục pending mới này và có thể đưa tài liệu chưa published từ `approved` về `pending`.

### Kết quả kiểm tra

Đã gọi exporter và initializer thật với file tạm thật; hàng trả về từ truy vấn DB được mock bằng một approval tổng hợp. Sau export có một mục `approved`. Sau initializer, cùng ID và hash trở thành `pending`, reviewer và thời điểm bị xóa trong JSON.

Đã lấy chính JSON đầu ra đó cho hàm sync/SQL gốc chạy trên SQLite fixture: bản ghi DB từ `approved` thành `pending`, reviewer thành null. Sync còn gán `reviewed_at = now()` cho mục pending thiếu thời điểm, nên thời gian cũ không được giữ.

Đây là bằng chứng về hành vi file và điều kiện SQL hiện tại; không phải một lần chạy toàn bộ CLI trên PostgreSQL thật.

### Đề nghị sửa và nghiệm thu

- Không dùng số lượng mục để quyết định ghi đè một file review hiện có.
- Tách rõ khởi tạo dữ liệu ban đầu và phục hồi/nhập quyết định review.
- Thêm regression với file có 1, 3 và 29 review hợp lệ: export → initializer → sync không được làm mất quyết định đã lưu.
- Quyết định pending không được tạo ra thời điểm có vẻ như một hành động duyệt mới.

## P1.2 — Review của bản cũ duyệt luôn draft thay thế đã đổi metadata

Vị trí:

- [`document_review_service.py:434`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/crawler/document_review_service.py#L434): sửa metadata của bản approved/published tạo draft ID mới, cùng URL và markdown.
- [`document_review_service.py:711`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/crawler/document_review_service.py#L711): sync tìm theo `(id = :id OR url = :url)` và hash nội dung.

### Tình huống

1. Tài liệu A đã được duyệt hoặc xuất bản.
2. Admin đổi title, major hoặc loại tài liệu; service tạo draft B ở trạng thái pending để yêu cầu duyệt lại.
3. B giữ URL và nội dung Markdown của A, nên hash nội dung giống nhau.
4. Sync JSON approval của A.
5. B khớp URL/hash và chưa published, nên nhận approval của A dù metadata mới chưa được duyệt.

Điều kiện `is_published = false` bảo vệ A nếu A đã published, nhưng không bảo vệ draft B. Reviewer và nội dung hợp lệ cũng không phân biệt được hai phiên bản này.

### Kết quả kiểm tra

Đã đọc đường tạo draft trong service và chạy hàm sync/SQL gốc với SQLite fixture gồm A published và B pending, cùng URL/hash, B mang major `data_science`. Sau sync review của A, B trở thành `approved`.

Fixture được tạo trực tiếp để kiểm điều kiện SQL; lần này chưa chạy metadata-edit API hoặc PostgreSQL thật. Một lần review trước đã có bằng chứng PostgreSQL cho lỗi tương tự ở bản cũ; lần hiện tại không dùng bằng chứng đó để thay thế nghiệm thu bản mới.

### Đề nghị sửa và nghiệm thu

- Gắn review với đúng ID/phiên bản bất biến đã duyệt; không áp quyết định lên mọi bản ghi cùng URL.
- Fingerprint hoặc hợp đồng review cần bao phủ các metadata có ý nghĩa đối với quyết định duyệt.
- Nếu cần tương thích ID giữa môi trường, phải resolve phiên bản tường minh và xử lý trường hợp mơ hồ.
- Thêm test approved/published A → sửa metadata tạo B pending → export/sync approval A → B vẫn pending và không nhận attribution của A.

## P1.3 — JSON cũ có thể đảo quyết định mới đã commit trong DB

Vị trí:

- [`admin.py:916`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/api/admin.py#L916): export lỗi sau commit chỉ ghi warning; quyết định DB vẫn đã được lưu.
- [`document_review_service.py:703`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/crawler/document_review_service.py#L703): sync cập nhật trạng thái từ JSON, không kiểm quyết định DB mới hơn hoặc version của review.

### Tình huống

1. Tài liệu chưa published được approved và export thành công.
2. Admin từ chối tài liệu; DB commit `rejected`.
3. Export sau commit thất bại, chẳng hạn do quyền ghi hoặc file lock; JSON vẫn chứa approval cũ.
4. Lần chạy sync sau đọc JSON đó. Hash còn khớp, reviewer còn tồn tại, nội dung đạt ngưỡng.
5. DB bị đổi từ `rejected` về `approved`.

Tình huống này không cần hai worker hoặc exporter chạy đồng thời. Khóa export trong một process không ngăn được việc replay file cũ sau một lần ghi thất bại.

### Kết quả kiểm tra

Đã gọi sync/SQL gốc trên SQLite fixture có DB `rejected` và JSON `approved` với hash/reviewer hợp lệ. Kết quả DB trở lại `approved`.

Lần này không gây lỗi filesystem trên API với PostgreSQL thật; fixture mô hình hóa trạng thái DB/JSON sau lỗi export được API cho phép. Hành vi overwrite được kiểm bằng chính hàm sync và câu UPDATE hiện tại.

### Đề nghị sửa và nghiệm thu

- Định nghĩa DB là nguồn chính cả ở chiều import, thay vì chỉ khi export.
- Sync không được ghi đè quyết định mới bằng snapshot cũ. Có thể tách bootstrap/import khỏi runtime sync hoặc dùng review revision/sequence được kiểm tra tường minh.
- Không dùng riêng thời gian từ JSON bên ngoài làm bằng chứng đủ mạnh nếu chưa có hợp đồng tin cậy.
- Thêm test approve/export → reject commit → ép export thất bại → sync lại file cũ: DB vẫn rejected.
- Có cách retry/reconcile export mà không đưa quyết định cũ quay lại DB.

## P2 — Phân loại mới chưa cập nhật dữ liệu đã nhập trước đây

Vị trí: [`document_review_service.py:617`](https://github.com/5-Bit-System/SE_Project/blob/72d291ed5aab7f2d201b314963e5db4fb56eaf49/app/crawler/document_review_service.py#L617).

Seed bỏ qua file ngay khi URL đã tồn tại. Vì vậy frontmatter và resolver mới chỉ có tác dụng khi import mới; các tài liệu đã nhập sai thành `mathematics` vẫn giữ nhãn cũ sau seed/sync.

Probe dùng file thật `hoa-duoc--7c2a184e.md` trong snapshot, với DB SQLite tổng hợp có hàng cũ cùng URL:

| Giá trị | Kết quả |
|---|---|
| Frontmatter hiện tại | `general` |
| Resolver hiện tại | `general` |
| Số tài liệu được seed | `0` |
| Nhãn trong DB sau seed | `mathematics` |

Cần quy trình remediation có kiểm soát cho dữ liệu cũ, có audit; với bản approved/published phải giữ policy tạo phiên bản thay thế và duyệt lại. Không sửa bytes corpus đã ghim để xử lý lỗi runtime.

Nếu phạm vi PR chỉ cam kết phân loại đúng cho lần import mới, cần ghi rõ giới hạn đó và có công việc riêng cho dữ liệu đã nhập.

## Kiểm thử và bằng chứng

| Kiểm tra | Kết quả trong lần này |
|---|---|
| GitHub PR read-back | OPEN, mergeable/clean, 15 commit, 45 file thay đổi tại SHA đã kiểm tra |
| GitHub check runs tại SHA | 10/10 completed/success |
| Toàn bộ test offline của snapshot | **1.341 passed, 140 deselected**, 127,96 giây |
| Ruff các file nguồn/test liên quan | Đạt |
| `node --check app/static/admin.js` | Đạt |
| Export → initializer, file thật, DB rows mock | Tái hiện approval bị ghi lại thành pending |
| Sync gốc trên SQLite tổng hợp | Tái hiện ba trường hợp overwrite nêu trên; chặn marker và reviewer thiếu đúng như bản sửa |
| Seed gốc với file Hóa dược thật và DB SQLite tổng hợp | Tái hiện nhãn cũ không được cập nhật |
| PostgreSQL và trình duyệt chạy lại tại máy review | **Chưa chạy**; Docker daemon đang tắt, không khởi động DB ứng dụng để thử |

Có một warning Starlette/httpx đã biết. Các test PostgreSQL được deselect trong lệnh offline; kết quả GitHub CI được ghi riêng, không gọi là PostgreSQL local đã đạt.

SQLite fixture dùng hàm sync và SQL nguyên bản, chỉ đăng ký hàm `now()` để chạy. Nó không xác minh kiểu dữ liệu, khóa, FK, giao dịch PostgreSQL, hay luồng API đầy đủ. Các phát hiện dựa trên cả đường code và kết quả fixture, với giới hạn này được giữ rõ.

Test mới `test_seed_sync_pipeline_when_file_content_hash_diverges` vẫn UPDATE DB trực tiếp sang nội dung B trước sync. Ca đó kiểm tra từ chối review lệch hash, chưa chứng minh seed tự nạp thay đổi trên đĩa. Test bảo vệ published mới dùng thư mục seed trống. Các ca này cũng chưa bao phủ draft thay metadata, initializer dưới 30 mục hoặc file export cũ hơn DB.

Bằng chứng cục bộ được giữ tại `backups/review_thang_72d291e_20261109/`:

- `remote-readback.json`: PR và check runs.
- `offline.xml`: kết quả test offline.
- `initializer-probe.json`, `probe_export_initializer.py`: kiểm tra export/initializer.
- `sync-sqlite-probes.json`, `probe_sync_sqlite.py`: kiểm tra sync/seed với fixture SQLite.
- `source.zip`, `source/`: snapshot mã nguồn đã kiểm tra.

## Đề nghị trước khi merge

1. Sửa ba P1, bổ sung regression đúng các chuỗi hành động đã nêu.
2. Chốt phạm vi xử lý dữ liệu phân loại cũ và cách triển khai có kiểm soát.
3. Chạy lại các ca trên PostgreSQL test riêng, có test xuyên qua API cho lỗi export sau commit và draft metadata.
4. Ghi kết quả trên SHA cuối, phân biệt offline, PostgreSQL, browser và GitHub CI.
5. Tiếp tục dùng PR của Thắng và **Create a merge commit**, giữ lịch sử/tác giả gốc khi được người dùng cho phép merge.

Review này không sửa implementation, không commit/push, không comment PR và không thao tác merge. Bản merge thử của Trung tại root được giữ nguyên. Không khởi động lại app/Docker, không seed/sync vào DB thật và không dùng hồ sơ cá nhân hay API LLM.
