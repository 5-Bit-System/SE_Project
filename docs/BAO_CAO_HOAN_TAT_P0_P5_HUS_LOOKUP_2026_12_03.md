# Báo cáo hoàn tất triển khai P0–P5 — Pipeline tra cứu HUS (Paraphrase, Routing & Evidence)

**Ngày:** 2026-12-03
**Nhánh:** `feat/hus-lookup-paraphrase-pipeline-20261203`
**Commit:** `1e29ef91186875a04046eefb92da242751ec1212`
**Pull Request:** https://github.com/5-Bit-System/SE_Project/pull/199 (đang mở chờ review, **chưa merge vào `main`**)
**Tổng thay đổi đã commit:** `10 files changed, +1.754 / −29` dòng
**Trạng thái CI:** **11/11 job GitHub Actions PASS (xanh 100%)**

---

## 1. Tóm tắt điều hành

Toàn bộ các hạng mục còn lại từ **P0 đến P5** (nối tiếp báo cáo trung gian `docs/BAO_CAO_TRIEN_KHAI_P1_P3_HUS_LOOKUP_2026_12_03.md`) đã được hoàn tất bằng quy trình **Swarm song song không trùng file**, kiểm chứng đầy đủ trên toàn bộ suite kiểm thử và mở PR xanh CI 100%.

Các chỉ số kết quả chính:

| Chỉ số | Trước (báo cáo cũ) | Sau khi hoàn tất P0–P5 |
| :--- | :--- | :--- |
| **Probe hợp lệ (35 câu trong phạm vi)** | `28/35` (**80,0%**) | **`34/35` (97,1%) `answered`** + `1` `needs_clarification` đúng thiết kế |
| **Khuyết tật thật còn lại (câu #1–#6)** | `6/6` chưa xử lý | **`0/6`** (gỡ trọn 100%) |
| **Chống lọt `out_of_scope` (5 câu)** | `0/5` trả lời ✓ | **`0/5` trả lời ✓** (bảo toàn 100%) |
| **Toàn bộ `tests/hus` (129 file)** | Chưa chạy lại (còn 1 fail chưa rõ nguyên nhân) | **`3.177 passed, 2 skipped, 0 failed`** |
| **Unit test riêng cho P1 / P1b / P3** | Chưa có | **86 unit test** (`test_p1_p3_fuzzy_and_evidence.py`) + 1 smoke test |
| **Ruff / Catalog / Standalone RAG / Frontend** | Chưa kiểm đủ (1 lỗi `I001`) | **7/7 kiểm tra local PASS** |
| **GitHub Actions CI (PR #199)** | Chưa commit / chưa mở PR | **11/11 job PASS (100% xanh)** |

---

## 2. Đính chính quan trọng so với báo cáo trung gian

Quá trình điều tra độc lập ở bước **P0** và **P3** đã làm rõ hai giả thuyết cũ trong báo cáo trước:

1. **Đính chính về độ phủ dữ liệu F3 (P3 — `hus-data-20261111-v4`):**
   - Báo cáo cũ nhận định 3 câu `course_content` (#2, #3, #4) hỏng vì *"dữ liệu F3 thiếu chunk, không sửa được bằng code"*.
   - **Kết quả kiểm kê thực tế trên snapshot `hus-data-20261111-v4`** (`release_sha256=ed4c1ccb...`, `65` F1 chunks, `1.753` F3 chunks, `290` môn F2):
     - Độ phủ F3 đạt **290/290 môn (100%)** cho cả `content` lẫn `objectives` trên toàn bộ 4 ngành:
       - `mathematics` (`QD3565-2023`): **90/90** `content`, **90/90** `objectives`
       - `mathematics_informatics` (`QD3567-2023`): **68/68** `content`, **68/68** `objectives`
       - `computer_science` (`QD3568-2023`): **67/67** `content`, **67/67** `objectives`
       - `data_science` (`QD3569-2023`): **65/65** `content`, **65/65** `objectives`
     - Cả 3 môn trong probe đều có đầy đủ chunk F3 (`MAT2304` Giải tích 3: 5 content + 1 objectives; `MAT2300` Đại số tuyến tính 1: 6 content + 1 objectives; `MAT2308` Xác suất 1: 5 content + 1 objectives).
   - **Kết luận thật:** Cả 3 câu #2, #3, #4 đều là **khuyết tật tầng code** (routing ở `workspace_answering.py`/`question_routing.py` và từ khóa dẫn nhập ở `answer_support.py`), đã được xử lý triệt để mà không cần sửa snapshot dữ liệu.

2. **Xác minh lỗi `test_quota_stops_further_http_without_becoming_llm_success` (P0):**
   - Lỗi **có sẵn trên HEAD `b91bd7c`** (phát sinh từ commit `d9dd658` ngày 2026-11-11), hoàn toàn không do thay đổi P1/P3 gây ra.
   - Nguyên nhân: `tests/hus/llm/test_evaluation.py:140` gọi `.read_text()` không truyền `encoding="utf-8"` khi đọc `observations.json` chứa tiếng Việt UTF-8, gây `UnicodeDecodeError` trên Windows default locale (`cp1252`).
   - Đã sửa gọn 1 dòng thành `.read_text(encoding="utf-8")`; kiểm chứng **27/27 passed** cả ở chế độ mặc định lẫn `-X utf8=0`.

---

## 3. Chi tiết triển khai theo từng hạng mục (P0 → P5)

### 3.1. P1 & P1b — Hoàn thiện khớp tên môn mờ và xử lý mơ hồ an toàn

- **`app/hus/course_aliases.py` (`+161 / −9`):**
  - Sửa lỗi lint `I001` ở phần import.
  - Chuẩn hóa `_prefix_candidates`: thay `query_numerals` toàn câu bằng `local_numerals` cục bộ theo từng vị trí xuất hiện (`phrase_numerals | next_token`), duyệt toàn bộ vị trí xuất hiện thay vì chỉ vị trí đầu (`remaining.find(needle, start)`), và dùng `seen_positions` để chặn fallback xuống tiền tố ngắn hơn tại cùng vị trí khi sai số thứ tự.
  - Kết quả: số thứ tự lạc chỗ như `"học kỳ 1"` không còn hạ ngưỡng `min_tokens` xuống 2 hay loại nhầm các môn không đánh số, trong khi `"giải tích 2"` và số La Mã `I..V` vẫn khớp chặt.
  - Bổ sung hàm một lượt `match_scoped_courses_detailed()` (được tái sử dụng bởi `match_scoped_courses()`).
  - Giữ nguyên guard `TOPIC_PREPOSITIONS` (chặn hồi quy CLC `"về phân tích và thiết kế"`) và `_foreign_major_alias`.
- **`app/hus/answering.py` (`+57 / −6`):**
  - Gộp truy vấn `self.data.f2_courses(...)` + `match_scoped_courses_detailed(...)` thành **1 lượt duy nhất** trong `_answer()`, khắc phục hồi quy gọi lặp từng làm fail `tests/hus/test_routing_guards.py:146`.
  - Di chuyển nhánh `ambiguous_fuzzy` (`needs_clarification` kèm danh sách môn ứng viên) vào bên trong `if dataset in {"f2", "f3"} and request.version:` sau `_program()` và nhánh `PROGRAM_FIELDS`/`group_key`, đảm bảo không bao giờ chiếm quyền câu hỏi F1/chương trình và giữ đúng `dataset="f3"` khi auto-route sang F3 thay vì hardcode `"f2"`.

### 3.2. P2 & Routing câu giới thiệu kiến thức môn

- **`app/hus/question_routing.py` (`+11 / −4`):**
  - Bổ sung `PREREQUISITE_PATTERNS` cho các mẫu *"trước khi học/đăng ký … cần/phải học/hoàn thành/qua"* và *"cần/phải hoàn thành/học/qua … trước"* kèm negative lookbehind `(?<!khong )(?<!chua )` để không bắt nhầm câu phủ định (`"chưa cần học"`, `"không cần học"`), chuẩn hóa trong `_prerequisite_text()`.
  - Bổ sung cụm giới thiệu kiến thức học phần (`"gioi thieu [ve] [nhung|cac] kien thuc"`) vào `COURSE_FIELD_TERMS["content"]` mà không xung đột với giới thiệu ngành F1.
- **`app/hus/workspace_answering.py` (`+20 / −3`):**
  - Đồng bộ nhận diện từ khóa học phần trong `_workspace_rule()` với `question_routing.py`: nhận bare `"mon"` sau khi loại bỏ các từ ghép chương trình (`"chuyen mon"`, `"bo mon"`, `"lien mon"`), khắc phục triệt để câu #3 bị định tuyến nhầm sang `f1/introduction`.
  - Chuyển tiếp `min_specific_coverage=min_specific_coverage` khi `_workspace_evidence()` ủy quyền các câu chứa `"pdf"`, `"docx"`, `"ban word"`, `"clc"` xuống `supported_hits()`.

### 3.3. P1 & P3 — Lớp đồng nghĩa F1, framing có kiểm soát và UTF-8 probe

- **`app/hus/answer_support.py` (`+92 / −6`):**
  - Giữ nguyên cơ chế nới F1 có kiểm soát (`RELAXED_F1_COVERAGE = 0.75`, `MIN_RELAXED_SPECIFIC_TOKENS = 4`, `STRICT_SPECIFIC_TOKENS` khớp 100%, F2/F3 giữ nguyên `1.0`).
  - Thêm `F1_CAREER_SYNONYM_PHRASES` (`trien vong {nghe nghiep, viec lam, cong viec, sau [khi] tot nghiep}`, `dinh huong {nghe nghiep, viec lam, cong viec}`) và `F1_CAREER_EVIDENCE_TERMS`: chỉ có hiệu lực khi nhóm bằng chứng là `f1 / careers` và thân văn bản có bằng chứng nghề nghiệp thật; không vô hiệu hóa các từ đơn như `"định"`, `"triển"`, `"vọng"` (giữ chặt `"định lý"`, `"quy định"`).
  - Thêm `tom tat` vào `COMMAND_SYNTAX` đầu mệnh đề (xử lý *"Tóm tắt nội dung…"* trong khi vẫn giữ chặt cụm giữa câu như *"năng lực tóm tắt"*).
  - Thêm `COURSE_SYLLABUS_FRAMING` cho mẫu *"đề cương môn / học phần / `<mã môn>`"* chỉ áp dụng trên `f3 / content`, với lookahead loại trừ hoàn toàn các biến thể yêu cầu văn bản gốc (`"đề cương chính thức"`, `"đề cương gốc"`, `"hiện hành"`, `"đã xác minh"`).
- **`tools/hus_paraphrase_probe.py` (`+205`):**
  - Thêm `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` trong `main()` để chạy trực tiếp trên Windows PowerShell mà không cần đặt biến môi trường `PYTHONIOENCODING=utf-8`.

### 3.4. P4 — Bộ unit test độc lập & cập nhật tài liệu kiến trúc

- **`tests/hus/test_p1_p3_fuzzy_and_evidence.py` (`+1.161`, 86 test offline chạy ~1,9s):**
  - Phủ toàn diện P1 (`_prefix_candidates`, `local_numerals`, Roman `I..V`, `seen_positions`, multi-occurrence scan, `TOPIC_PREPOSITIONS`, `_foreign_major_alias`, `resolve_course_details` precedence `code > name > alias > fuzzy`), P1b (`ambiguous_fuzzy`, F1/program non-hijack, F3 auto-route, single-pass `f2_courses`), P2 (`PREREQUISITE_PATTERNS` + guard phủ định, bare `"môn"` loại trừ `"chuyên môn"/"bộ môn"/"liên môn"`), và P3 (`_specific_covered`, `STRICT_SPECIFIC_TOKENS`, F1-only relaxation, `F1_CAREER_SYNONYM_PHRASES`, clause-initial `tom tat`, guarded `COURSE_SYLLABUS_FRAMING`, `_workspace_evidence` forwarding).
- **`tests/hus/test_paraphrase_probe.py` (`+26`):** Smoke test cho harness đo paraphrase offline.
- **`.agent/AGENTS.md` (`+20`):** Ghi nhận kiến trúc và số liệu kiểm chứng P0–P5 vào project memory.

---

## 4. Kết quả Probe 40 câu (trước vs sau)

Chạy offline (`HUS_RAG_LLM_ENABLED=false`), **không đặt `PYTHONIOENCODING`** trên Windows:

```text
OVERALL: total=40, answered=34, needs_clarification=1, no_information=5
```

### 4.1. Bảng so sánh theo 8 nhóm

| Nhóm | Tổng | Trước (`answered`) | Sau (`answered`) | `needs_clarification` | `no_information` |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `credits_by_code` | 5 | 5 | **5** | 0 | 0 |
| `credits_by_name` | 5 | 5 | **5** | 0 | 0 |
| `prerequisites_by_name` | 5 | 4 | **5** | 0 | 0 |
| `course_content` | 5 | 2 | **5** | 0 | 0 |
| `course_objectives` | 5 | 5 | **5** | 0 | 0 |
| `major_careers` | 5 | 3 | **5** | 0 | 0 |
| `program_credits_groups` | 5 | 4 | **4** | 1 (đúng thiết kế) | 0 |
| `out_of_scope` (phải từ chối) | 5 | 0 ✓ | **0 ✓** | 0 | 5 |

### 4.2. Chi tiết 6/6 khuyết tật thật đã được gỡ

| # | Nhóm | Câu hỏi | Trước | Sau |
| ---: | :--- | :--- | :--- | :--- |
| 1 | `prerequisites_by_name` | Trước khi học Đại số tuyến tính 2 cần học môn nào? | `no_information` (`routing_unknown`) | **`answered` (`f2 / prerequisites`)** |
| 2 | `course_content` | Tóm tắt nội dung học phần Giải tích 3. | `no_information` (`evidence_rejected`) | **`answered` (`f3 / content`)** |
| 3 | `course_content` | Môn Đại số tuyến tính 1 giới thiệu những kiến thức nào? | `no_information` (`f1 / introduction`, `retrieval_empty`) | **`answered` (`f3 / content`)** |
| 4 | `course_content` | Đề cương môn Xác suất 1 gồm những nội dung gì? | `no_information` (`evidence_rejected`) | **`answered` (`f3 / content`)** |
| 5 | `major_careers` | Triển vọng nghề nghiệp sau khi học ngành Toán học. | `no_information` (`evidence_rejected`) | **`answered` (`f1 / careers`)** |
| 6 | `major_careers` | Định hướng nghề nghiệp của chương trình đào tạo Toán học. | `no_information` (`evidence_rejected`) | **`answered` (`f1 / careers`)** |

---

## 5. Kết quả kiểm thử toàn diện (Local & GitHub Actions CI)

### 5.1. Kiểm thử toàn bộ `tests/hus` (129/129 file, 4 shard song song)

| Shard | Worker | Số file | Kết quả | Thời gian |
| :--- | :--- | ---: | :--- | ---: |
| Shard 0/4 (`[0::4]`) | `verifier` | 33 | **837 passed, 0 failed** | 16m32s |
| Shard 1/4 (`[1::4]`) | `investigator` | 32 | **620 passed, 2 skipped, 0 failed** | 8m34s |
| Shard 2/4 (`[2::4]`) | `router-fixer` | 32 | **962 passed, 0 failed** | 7m05s |
| Shard 3/4 (`[3::4]`) | `evidence-fixer` | 32 | **758 passed, 0 failed** | 4m32s |
| **Tổng `tests/hus`** | — | **129/129** | **3.177 passed, 2 skipped, 0 failed** | **~16m32s tường** |

*(Chỉ có 1 `StarletteDeprecationWarning` đã tồn tại sẵn trong dự án.)*

### 5.2. Các cổng kiểm tra Local bổ sung (7/7 PASS)

| # | Lệnh kiểm tra | Kết quả |
| ---: | :--- | :--- |
| 1 | `python -m ruff check app tests database tools` | **PASS** (`All checks passed!`) |
| 2 | `python -X utf8 tools/build_catalogs.py --check --root tests/support/fixtures/catalogs` | **PASS** (4/4 ngành) |
| 3 | `python -X utf8 tools/build_catalogs.py --check` | **PASS** (`khdl_7460108_2022`: 65 courses) |
| 4 | `python -X utf8 -m tools.run_hus_rag --check` (`hus-rag.yml`) | **PASS** (20/20 ca, `new_provider_calls: 0`) |
| 5 | `node --test tests/frontend/chat.test.cjs` | **PASS** (20/20) |
| 6 | `PYTHONHASHSEED=1` & `PYTHONHASHSEED=2` (`test_optimization_requires_every_own_major_prerequisite`) | **PASS** (4/4 mỗi lần) |
| 7 | `tools/hus_paraphrase_probe.py` (không đặt `PYTHONIOENCODING`) | **PASS** (0 lỗi mã hóa, 34/35 + 1 clarify) |

### 5.3. Kết quả GitHub Actions CI trên PR #199 (11/11 PASS — 100% xanh)

| Workflow & Event | Run ID | Job | Trạng thái | Thời lượng |
| :--- | :--- | :--- | :--- | ---: |
| `Codebase checks` (`pull_request`) | `47124932716` | `offline` | **PASS** | 17m39s |
| `Codebase checks` (`pull_request`) | `47124932716` | `postgres` | **PASS** | 50s |
| `Codebase checks` (`pull_request`) | `47124932716` | `hus_postgres` | **PASS** | 1m37s |
| `Codebase checks` (`pull_request`) | `47124932716` | `rag_demo` | **PASS** | 1m16s |
| `Codebase checks` (`pull_request`) | `47124932716` | `admin_console` | **PASS** | 2m06s |
| `Standalone HUS RAG` (`pull_request`) | `47124932751` | `standalone-check` | **PASS** | 49s |
| `Codebase checks` (`push`) | `47124805815` | `offline` | **PASS** | 19m04s |
| `Codebase checks` (`push`) | `47124805815` | `postgres` | **PASS** | 50s |
| `Codebase checks` (`push`) | `47124805815` | `hus_postgres` | **PASS** | 1m27s |
| `Codebase checks` (`push`) | `47124805815` | `rag_demo` | **PASS** | 1m16s |
| `Codebase checks` (`push`) | `47124805815` | `admin_console` | **PASS** | 2m39s |

---

## 6. Bất biến an toàn được bảo toàn & lưu ý kỹ thuật

- **Bất biến giữ vững:**
  - `min_specific_coverage` cho **F2** và **F3** luôn giữ chặt ở `1.0`.
  - `STRICT_SPECIFIC_TOKENS` (chữ số, năm, biến thể chương trình `chuan`/`tai nang`/`clc`, từ phủ định/điều kiện) luôn bắt buộc khớp `100%` ngay cả khi F1 nới `0.75`.
  - Mọi guard phiên bản/bản in, qualifiers, nơi làm việc (`workplaces`), loại trừ nghề nghiệp (`career_exclusions`), đồng ý kiến thức AI (`allow_generated_reference`), và từ chối đề cương gốc (`"đề cương chính thức"`, `"đề cương gốc"`) hoạt động nguyên vẹn (đã kiểm 24/24 ca đối kháng).
  - `out_of_scope` giữ vững `0/5` câu bị trả lời.
- **Ghi chú kỹ thuật không chặn (non-blocking) từ bước review độc lập:**
  - `_workspace_evidence` (`app/hus/workspace_answering.py:153`) tái sử dụng `REQUEST_SYNTAX` từ `answer_support.py` mà không lặp lại cặp guard `career_synonym_used` / `syllabus_framing_used` của `supported_hits`. Dưới đường auto-routing chuẩn điều này hoàn toàn vô hại; chỉ có thể chạm tới nếu caller nội bộ gọi trực tiếp `WorkspaceAnswerer` với `field` cố tình lệch ngữ cảnh (ví dụ truyền thẳng `field="introduction"` kèm `"triển vọng nghề nghiệp"`). Có thể đồng bộ guard này trong một PR dọn dẹp nhỏ về sau nếu cần.

---

## 7. Bảng thay đổi file chính xác (`commit 1e29ef9`)

| File | Thêm | Xóa | Vai trò |
| :--- | ---: | ---: | :--- |
| `.agent/AGENTS.md` | `+20` | `0` | Cập nhật project memory & kiến trúc P0–P5 |
| `app/hus/answer_support.py` | `+92` | `−6` | P3 nới F1 `0.75`, `F1_CAREER_SYNONYM_PHRASES`, `tom tat`, `COURSE_SYLLABUS_FRAMING` |
| `app/hus/answering.py` | `+57` | `−6` | P1b `ambiguous_fuzzy`, single-pass `f2_courses`, bảo vệ F1/program & F3 dataset |
| `app/hus/course_aliases.py` | `+161` | `−9` | P1 fuzzy prefix, `local_numerals`, `seen_positions`, `TOPIC_PREPOSITIONS`, `match_scoped_courses_detailed` |
| `app/hus/question_routing.py` | `+11` | `−4` | P2 `PREREQUISITE_PATTERNS` + guard phủ định, `"gioi thieu … kien thuc"` |
| `app/hus/workspace_answering.py` | `+20` | `−3` | Bare `"mon"` loại trừ từ ghép chương trình + chuyển tiếp `min_specific_coverage` |
| `tests/hus/llm/test_evaluation.py` | `+1` | `−1` | P0 sửa `encoding="utf-8"` trên Windows |
| `tests/hus/test_p1_p3_fuzzy_and_evidence.py` | `+1.161` | `0` | P4 86 unit test offline cho P1/P1b/P2/P3 |
| `tests/hus/test_paraphrase_probe.py` | `+26` | `0` | Smoke test cho `tools/hus_paraphrase_probe.py` |
| `tools/hus_paraphrase_probe.py` | `+205` | `0` | Harness đo 40 câu paraphrase offline + UTF-8 stdout Windows |
| **Tổng cộng (10 file)** | **+1.754** | **−29** | Sạch, tách biệt hoàn toàn với các file untracked local |

*(Các file local không thuộc Git như `.vscode/`, `previews/`, `uv.lock` và các báo cáo `docs/BAO_CAO_*.md`, `docs/KET_QUA_*.md`, `docs/THUC_TRANG_*.md` được giữ nguyên ngoài commit.)*

---

## 8. Thống kê điều phối Swarm

| Worker | Vai trò | Kết quả |
| :--- | :--- | :--- |
| `investigator` | Điều tra P0 (`test_quota_...`), kiểm kê F3 100%, đọc CI workflows, chạy Shard 1/4 (`tests/hus`) | **PASS** (620 passed, 2 skipped) |
| `router-fixer` | Sửa `question_routing.py` + `workspace_answering.py`, phát hiện lỗi gọi lặp `f2_courses`, chạy Shard 2/4 | **PASS** (962 passed) |
| `evidence-fixer` | Sửa `answer_support.py` + `tools/hus_paraphrase_probe.py`, chạy Shard 3/4 | **PASS** (758 passed) |
| `p1-polisher` | Siết `course_aliases.py` + `answering.py`, chạy 7/7 CI offline checks, thực hiện P5 Commit/Push/PR #199 & theo dõi CI 11/11 xanh | **PASS** (7/7 local + 11/11 CI) |
| `unit-tester` | Viết 86 unit test P4, sửa P0 `test_evaluation.py:140`, cập nhật `.agent/AGENTS.md` & mục 10 báo cáo cũ | **PASS** (87 + 27 passed) |
| `verifier` | Audit diff P1/P1b/P3 độc lập, rà soát diff cuối, chạy Shard 0/4 (`tests/hus`) | **PASS** (837 passed) |
| `monitor` | Giám sát stall tự động trên toàn bộ phiên Swarm | **OK** (0 timeout chết tiến trình) |

---

## 9. Lệnh tái lập & bước phát hành cuối

```powershell
# 1. Chạy probe 40 câu (không cần PYTHONIOENCODING trên Windows)
$env:PYTHONPATH="."; $env:HUS_RAG_LLM_ENABLED="false"
.venv\Scripts\python.exe tools/hus_paraphrase_probe.py

# 2. Chạy bộ 86 unit test P1/P1b/P2/P3 + smoke test + test_evaluation (-X utf8=0)
.venv\Scripts\python.exe -m pytest tests/hus/test_p1_p3_fuzzy_and_evidence.py tests/hus/test_paraphrase_probe.py -q -p no:cacheprovider
.venv\Scripts\python.exe -X utf8=0 -m pytest tests/hus/llm/test_evaluation.py -q -p no:cacheprovider

# 3. Kiểm tra lint & standalone HUS RAG
.venv\Scripts\python.exe -m ruff check app tests database tools
.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check
```

**Bước cuối để đưa vào `main` (khi bạn duyệt xong PR #199):**
- Merge **PR #199** (`https://github.com/5-Bit-System/SE_Project/pull/199`) bằng **Create a merge commit** (theo đúng `AGENTS.md`, không squash/rebase).
- Theo dõi workflow CI `push` trên nhánh `main` sau merge đảm bảo đủ 5/5 job (`offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`) đạt xanh.
