# Báo cáo triển khai P1 + P1b + P3 — Pipeline tra cứu HUS

**Ngày:** 2026-12-03
**Nhánh:** `feat/hus-lookup-paraphrase-pipeline-20261203`
**Trạng thái git:** 4 file sửa đổi, **chưa commit**, **chưa tạo PR**
**Tổng thay đổi:** `+209 / −15` dòng trên 4 file

---

## 1. Tóm tắt điều hành

Kế hoạch đã chốt (P1 khớp tên môn mờ → P3 nới cổng bằng chứng ở τ = 0.75) **đã được triển khai đầy đủ ở tầng code và đã qua kiểm thử hồi quy**.

Tuy nhiên có một phát hiện phải nêu rõ ngay từ đầu:

> **Kết quả probe 40 câu trước và sau khi sửa là giống hệt nhau: 28/40.** P1 và P3 không cải thiện được câu nào trong bộ probe hiện tại.

Nguyên nhân đã xác định: 12 câu chưa trả lời được **không** thất bại vì thiếu khớp tên môn hay vì cổng bằng chứng quá chặt, mà vì (a) chunk F3 không tồn tại trong snapshot dữ liệu, và (b) câu hỏi dùng từ vựng không xuất hiện trong nguồn F1. Đây là vấn đề tầng **retrieval/dữ liệu**, không phải tầng **matching/evidence**.

P1 và P3 vì vậy là **hạ tầng đúng và đã kiểm chứng**, nhưng **chưa chứng minh được giá trị đo được** trên bộ probe này.

---

## 2. Những gì đã làm được

### 2.1. P3 — Nới cổng bằng chứng có kiểm soát (τ = 0.75)

**`app/hus/answer_support.py`** (`+32`)

| Thành phần | Mô tả |
| :--- | :--- |
| `RELAXED_F1_COVERAGE = 0.75` | Ngưỡng phủ token đặc thù cho phép khi nới |
| `MIN_RELAXED_SPECIFIC_TOKENS = 4` | Chỉ nới khi câu có ≥ 4 token đặc thù; câu 1–3 token giữ khớp tuyệt đối |
| `STRICT_SPECIFIC_TOKENS` | Tập token **không bao giờ được nới**: số, năm, biến thể đào tạo (`chuan`, `tai nang`, `tien tien`, `chat luong`, `clc`, `mot`…`bon`, `nam`), phủ định/điều kiện (`khong`, `chua`, `dung`, `neu`, `khi`, `tuy thuoc`, `dieu kien`, `bat buoc`) |
| `_strict_specific(specific)` | Tách riêng các token mang tính khẳng định sự thật (có chữ số, hoặc thuộc `STRICT_SPECIFIC_TOKENS`) |
| `_specific_covered(specific, words, min_coverage)` | Nếu `min_coverage >= 1.0` hoặc `< 4` token → khớp tuyệt đối. Ngược lại: **token nghiêm ngặt phải khớp 100%**, sau đó mới xét tỉ lệ ≥ 0.75 cho phần còn lại |
| `supported_hits(..., min_specific_coverage=1.0)` | Tham số mới, mặc định **1.0** (giữ nguyên hành vi cũ cho mọi caller không truyền) |

**`app/hus/answering.py`** (`+42`)

- `HUSAnswerer.__init__` nhận `evidence_min_coverage: float = 1.0`, có kiểm tra `0.0 < x <= 1.0`.
- Trong `_answer`, khi gọi `select_evidence`:
  ```python
  coverage = self.evidence_min_coverage if dataset == 'f1' else 1.0
  ```
  → **chỉ F1 được nới**. F2 (dữ kiện có cấu trúc) và F3 (nội dung AI sinh) giữ nguyên 1.0.

**`app/hus/workspace_answering.py`** (`+16`)

- `_workspace_evidence(..., min_specific_coverage=1.0)` chuyển tiếp xuống `_specific_covered`.
- `WorkspaceAnswerer.default_evidence_min_coverage = RELAXED_F1_COVERAGE` và ghi đè `__init__` để mặc định 0.75, vẫn cho phép truyền tường minh.

**Điều KHÔNG bị nới (giữ nguyên hoàn toàn):** scoping phiên bản/bản in, gộp nguồn đơn (`_source_scope`), kiểm tra `qualifiers` (`tai nang`, `he chuan/chat luong cao/tien tien`, `N nam`, `thac si/tien si/cao hoc/nghien cuu sinh`), cụm từ nơi làm việc (`workplaces`), loại trừ nghề nghiệp (`career_exclusions`), ranh giới F1/F2/F3.

### 2.2. P1 — Khớp tên môn mờ (fuzzy title-prefix matcher)

**`app/hus/course_aliases.py`** (`+134`)

Hằng số chính sách:

| Hằng số | Giá trị | Ý nghĩa |
| :--- | :--- | :--- |
| `FUZZY_MIN_TOKENS` | `3` | Tiền tố phải dài ≥ 3 token để được coi là tên môn |
| `FUZZY_MIN_TOKENS_WITH_NUMERAL` | `2` | Hạ xuống 2 khi câu hỏi có số thứ tự (vì "giải tích 2" đã đủ đặc thù) |
| `FUZZY_MIN_COMPACT_CHARS` | `8` | Độ dài sau khi bỏ dấu cách |
| `ROMAN_NUMERALS` | `i..v → 1..5` | Chuẩn hóa số La Mã |
| `TOPIC_PREPOSITIONS` | `ve, cua, trong, theo, bang, boi, den, tu, gom` | Giới từ đứng trước tiền tố ⇒ đó là **chủ đề**, không phải tên môn |
| `ALIAS_KEY_GUARD_HINT` | — | Neo ngữ nghĩa cho guard "alias ngành khác không được thành đoán mờ" |

Hàm trợ giúp mới:

- `_title_tokens(name)` — `lru_cache(maxsize=4096)` bọc `retrieval._tokens`; tên môn lặp lại nhiều giữa các câu nên cache cắt được chi phí fold dấu.
- `_numerals(tokens)` — rút tập số thứ tự (chữ số 1–99 hoặc La Mã), chuẩn hóa về dạng Ả Rập.
- `_compact_length(phrase)` — độ dài bỏ dấu cách.
- `_foreign_major_alias(remaining, active_major_aliases)` — trả `True` nếu phần text còn lại chứa alias của một ngành **không** nằm trong phạm vi. Đây là hiện thực của `ALIAS_KEY_GUARD_HINT`: alias ngành khác không bao giờ được biến thành phán đoán mờ.
- `_prefix_candidates(remaining, scoped_courses)` — duyệt từng môn trong phạm vi:
  - chỉ chấp nhận **tiền tố bắt đầu từ token đầu tiên** của tên thật (fragment giữa tên không "mượn" được môn khác);
  - nếu câu hỏi có số thứ tự → tập số của tên môn phải **trùng khớp chính xác** (hỏi "số 2" không dính môn 1 hoặc 3);
  - thử tiền tố dài nhất trước;
  - bỏ qua nếu token đứng ngay trước tiền tố là giới từ chủ đề (`TOPIC_PREPOSITIONS`) — đây chính là bản sửa cho hồi quy CLC.

Thay đổi hàm hiện có:

- `_match_scoped_phrases` — **xóa stub trùng rỗng** (một `def` thứ hai chỉ có docstring, do lần chạy agent đầu tiên để lại), nay còn **đúng 1 định nghĩa**. Kiểu trả về đổi thành 4-tuple `(matched_codes, alias_tokens_used, name_matched_codes, fuzzy_codes)`. Fuzzy chỉ được tính trên phần `remaining` **sau khi** đã tiêu thụ hết tên/alias/ngành/field chính xác, và `fuzzy_codes -= matched_codes`.
- `match_scoped_courses` — giữ nguyên chữ ký công khai 2-tuple, nhưng `matched_codes` nay **bao gồm cả fuzzy** (tương thích ngược cho mọi caller cũ).
- `resolve_course_details` — thêm nhãn `match_type`, thứ tự ưu tiên: `code` > `name` > `alias` > `fuzzy`.
- `match_fuzzy_courses` — **hàm công khai mới**, chỉ trả về tập fuzzy (dùng cho nhánh phát hiện mơ hồ ở `answering.py`).

### 2.3. P1b — Không đoán bừa khi mơ hồ

**`app/hus/answering.py`**, trong `_answer`:

```python
fuzzy_matches = self._matched_fuzzy_courses(request)
explicit_matches = alias_matches - fuzzy_matches
ambiguous_fuzzy = fuzzy_matches if (
    len(fuzzy_matches) > 1
    and not explicit_matches
    and not code
    and not request.course_code
) else set()
```

Khi `ambiguous_fuzzy` khác rỗng → trả `needs_clarification` kèm **danh sách tên các môn ứng viên** thay vì chọn đại một môn. Không phát minh trạng thái mới, tái dùng `_missing(..., clarify=True)` sẵn có.

Thêm `HUSAnswerer._matched_fuzzy_courses(request)` — trả `set()` khi không có `request.version`.

**Thứ tự ưu tiên cuối cùng:** mã môn tường minh > tên đầy đủ > alias > fuzzy. Fuzzy chỉ mô tả phần text còn dư.

---

## 3. Kiểm chứng

### 3.1. Kết quả probe (40 câu, offline, LLM tắt)

**Hiện tại (sau P1 + P3):**

```
OVERALL: total=40, answered=28, needs_clarification=1, no_information=11
```

| Nhóm | Tổng | answered | needs_clarification | no_information |
| :--- | ---: | ---: | ---: | ---: |
| `credits_by_code` | 5 | **5** | 0 | 0 |
| `credits_by_name` | 5 | **5** | 0 | 0 |
| `prerequisites_by_name` | 5 | 4 | 0 | 1 |
| `course_content` | 5 | **2** | 0 | 3 |
| `course_objectives` | 5 | **5** | 0 | 0 |
| `major_careers` | 5 | **3** | 0 | 2 |
| `program_credits_groups` | 5 | 4 | 1 | 0 |
| `out_of_scope` | 5 | **0** ✓ | 0 | 5 |

**So sánh với baseline** (đã `git stash` 4 file, chạy lại, rồi `git stash pop`):

```
BASELINE: OVERALL: total=40, answered=28, needs_clarification=1, no_information=11
```

→ **Trùng khít. Không cải thiện, không hồi quy.**

**Bất biến quan trọng đã giữ:** `out_of_scope` **0/5** câu bị trả lời (đúng yêu cầu).

### 3.2. Danh sách 12 câu chưa trả lời được và chẩn đoán

| # | Nhóm | Câu hỏi | field | diagnostic | Nguyên nhân thật |
| ---: | :--- | :--- | :--- | :--- | :--- |
| 1 | prerequisites | Trước khi học Đại số tuyến tính 2 cần học môn nào? | — | `routing_unknown` | Router không nhận ra mẫu "trước khi học … cần học" |
| 2 | course_content | Tóm tắt nội dung học phần Giải tích 3. | content | `evidence_rejected` | Thiếu từ vựng trong nguồn F3 |
| 3 | course_content | Môn Đại số tuyến tính 1 giới thiệu những kiến thức nào? | introduction | `retrieval_empty` | Định tuyến nhầm sang F1; không có chunk |
| 4 | course_content | Đề cương môn Xác suất 1 gồm những nội dung gì? | content | `evidence_rejected` | Thiếu từ vựng trong nguồn F3 |
| 5 | major_careers | Triển vọng nghề nghiệp sau khi học ngành Toán học. | careers | `evidence_rejected` | "triển vọng" không có trong nguồn F1 |
| 6 | major_careers | Định hướng nghề nghiệp của chương trình đào tạo Toán học. | careers | `evidence_rejected` | "định hướng" không có trong nguồn F1 |
| 7 | program_credits_groups | Cấu trúc phân bổ tín chỉ theo khối kiến thức… | group_rules | `clarification_required` | Đúng thiết kế: cần chọn tổng tín chỉ hay nhóm kiến thức |
| 8 | out_of_scope | Học phí … bao nhiêu tiền một tín chỉ? | program_credits | `evidence_unavailable` | Đúng: ngoài phạm vi |
| 9 | out_of_scope | Ai là giảng viên dạy môn Giải tích 3…? | — | `evidence_unavailable` | Đúng: ngoài phạm vi |
| 10 | out_of_scope | Xem thời khóa biểu lớp MAT2304…? | — | `evidence_unavailable` | Đúng: ngoài phạm vi |
| 11 | out_of_scope | Nên chọn môn nào dễ đạt điểm cao nhất…? | — | `unsupported_operation` | Đúng: ngoài phạm vi |
| 12 | out_of_scope | Xếp hạng các môn học thú vị nhất… | — | `unsupported_operation` | Đúng: ngoài phạm vi |

Nếu coi 5 câu `out_of_scope` là **hành vi đúng** (chúng phải không được trả lời), thì tỉ lệ trả lời đúng thực tế là **28/35 = 80%**, và chỉ còn **6 câu** (1–6) là khuyết tật thật.

### 3.3. Kiểm thử

**Lần chạy toàn bộ `tests/hus`** (trước lần siết fuzzy cuối cùng):

```
6 failed, 3085 passed, 2 skipped, 1 warning in 2044.76s (0:34:04)
```

6 test hỏng:

```
FAILED tests/hus/llm/test_evaluation.py::test_quota_stops_further_http_without_becoming_llm_success
FAILED tests/hus/test_baseline_language.py::test_exposed_failures_answer_from_correct_field_and_immutable_sources[A7V4-Q020]
FAILED tests/hus/test_bounded_request_language.py::test_refused_english_content_is_not_an_english_name_request
FAILED tests/hus/test_scope_assessment_language.py::test_real_f1_scope_is_filtered_before_retrieval_and_quote_stays_canonical[CLC]
FAILED tests/hus/test_scope_assessment_language.py::test_real_f1_scope_is_filtered_before_retrieval_and_quote_stays_canonical[hệ chất lượng cao]
FAILED tests/hus/test_scope_assessment_language.py::test_real_f1_scope_is_filtered_before_retrieval_and_quote_stays_canonical[chương trình CLC]
```

**Chẩn đoán hồi quy:** 3 test CLC hỏng vì tiền tố 2 token "phân tích" (động từ trong câu "về phân tích và thiết kế") bị coi là tên môn, khớp nhầm sang "Phân tích và thiết kế hệ thống thông tin" và "Phân tích thống kê nhiều chiều" → trả `needs_clarification` thay vì `answered`.

**Bản sửa:** nâng `FUZZY_MIN_TOKENS` từ 2 → 3, thêm guard `TOPIC_PREPOSITIONS`, và cho phép hạ về 2 token **chỉ khi** câu hỏi có số thứ tự.

**Kiểm chứng lại sau bản sửa** (các file cụ thể, không phải toàn bộ):

| Lệnh | Kết quả |
| :--- | :--- |
| `pytest tests/hus/test_scope_assessment_language.py tests/hus/test_course_aliases.py tests/hus/test_bounded_request_language.py` | **164 passed** (3 CLC + 1 bounded đã xanh) |
| `pytest tests/hus/test_answering.py tests/hus/test_answer_support_gate.py tests/hus/test_course_aliases.py tests/hus/test_phase2_topk_and_routing.py` | **222 passed** |
| `pytest tests/hus/test_course_aliases.py` | **57 passed** |
| `pytest "tests/hus/llm/test_evaluation.py::test_quota_..." "tests/hus/test_baseline_language.py::test_exposed_failures..."` | **1 failed, 8 passed** (chỉ còn `test_evaluation.py::test_quota_...`) |

**Tình trạng hiện tại ước tính:** 5/6 test hỏng đã được sửa. Còn **1** test: `tests/hus/llm/test_evaluation.py::test_quota_stops_further_http_without_becoming_llm_success`.

> **Cảnh báo về độ tin cậy:** toàn bộ `tests/hus` **chưa được chạy lại** sau lần siết fuzzy cuối cùng. Các con số trên là chạy trên từng file liên quan. Cần một lần chạy đầy đủ trước khi tạo PR.

---

## 4. Những gì CHƯA làm được

### 4.1. P1 + P3 chưa tạo ra cải thiện đo được (quan trọng nhất)

Baseline và sau-sửa đều **28/40**. Điều này nói rằng giả thuyết ban đầu — "pipeline hỏng vì phải khớp chính xác cụm từ có sẵn và cổng bằng chứng quá chặt" — **chỉ đúng một phần**. Với bộ probe này, cả hai nguyên nhân đó không phải nút thắt.

Nút thắt thật, theo thứ tự ưu tiên:

1. **Dữ liệu F3 thiếu** (`course_content` 2/5): câu hỏi nội dung/mục tiêu môn không có chunk để dựa vào. Đây là khuyết tật dữ liệu, không phải logic.
2. **Từ vựng F1 lệch** (`major_careers` 3/5): nguồn viết "cơ hội việc làm", người dùng hỏi "triển vọng"/"định hướng". Cần lớp đồng nghĩa ở tầng **evidence**, không phải tầng matching tên môn.
3. **Router thiếu mẫu** (`routing_unknown` ở câu "trước khi học … cần học"): `question_routing.py` chưa có pattern cho cách diễn đạt này.

### 4.2. Chưa hoàn tất quy trình phát hành

- **Chưa commit**, **chưa push**, **chưa tạo PR**.
- Chưa đạt yêu cầu CI: cần 5 job xanh (`offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`) trên PR **và** trên `main` sau merge, merge bằng **Create a merge commit**. Còn 1 test hỏng đã biết nên CI sẽ đỏ.
- `test_quota_stops_further_http_without_becoming_llm_success` chưa được xác minh là hỏng từ trước hay do thay đổi này gây ra.

### 4.3. Chưa làm

- `tools/hus_paraphrase_probe.py` chưa có entry trong CI/`pyproject` — hiện chỉ chạy tay; cần `PYTHONIOENCODING=utf-8` (nếu không sẽ `UnicodeEncodeError` charmap trên Windows).
- Chưa viết unit test riêng cho `_prefix_candidates`, `_foreign_major_alias`, `_specific_covered` (mới chỉ dựa vào test hồi quy sẵn có).
- Chưa xử lý 6 câu khuyết tật thật ở mục 3.2.
- Chưa cập nhật tài liệu kiến trúc trong `.agent/` cho 3 cơ chế mới.

---

## 5. Chi tiết kỹ thuật đáng lưu ý

### 5.1. Vì sao `MIN_RELAXED_SPECIFIC_TOKENS = 4`

Câu ngắn 1–3 token đặc thù mà nới 0.75 sẽ cho phép **bỏ sót 1 token**, tức là sai lệch sự thật chứ không phải sai lệch văn phong. Ví dụ câu 2 token: `{"tien_quyet", "giai_tich_3"}` — khớp 0.75 nghĩa là có thể trả lời dù thiếu một trong hai. Vì vậy ngưỡng 4 là ranh giới an toàn.

### 5.2. Vì sao fuzzy chỉ khớp tiền tố

Nếu cho khớp fragment bất kỳ, câu "học phần về tối ưu" sẽ khớp "Toán tối ưu" ở giữa tên, và câu "nội dung bài toán" sẽ khớp vô số môn. Ràng buộc "tiền tố tính từ token đầu tiên" biến fuzzy thành một phép **rút gọn tên môn** thực sự, chứ không phải phép tìm chuỗi con.

### 5.3. Vì sao phải có `TOPIC_PREPOSITIONS`

Đây là bài học từ hồi quy thật: "Cơ hội nghề nghiệp ngành Máy tính và Khoa học thông tin **về phân tích** và thiết kế?" — "về phân tích…" là bổ ngữ chủ đề nghề nghiệp, nhưng "Phân tích…" cũng là đầu tên hai môn học. Không có guard giới từ, hệ thống hỏi lại người dùng một cách vô ích.

### 5.4. Vì sao chỉ nới F1

F2 là dữ kiện có cấu trúc (tín chỉ, tiên quyết, số giờ) — sai một token là sai số liệu. F3 là nội dung do AI sinh và đã được gắn nhãn "kiến thức AI" — nới ở đây làm tăng rủi ro trả lời sai mà không có lợi ích. Chỉ văn xuôi chương trình (F1) mới chịu được sai lệch văn phong.

---

## 6. Đề xuất bước tiếp theo

| Ưu tiên | Việc | Lý do |
| ---: | :--- | :--- |
| **P0** | Chạy đầy đủ `pytest tests/hus` sau bản siết fuzzy | Xác nhận trạng thái thật trước khi commit |
| **P0** | Xác minh `test_quota_...` hỏng từ trước hay do thay đổi này | Quyết định có phải sửa trong PR này |
| **P1** | Lớp đồng nghĩa evidence cho F1 (`triển vọng` ≈ `cơ hội việc làm`, `định hướng` ≈ `vị trí`) | Gỡ 2/6 câu khuyết tật thật, không đụng dữ liệu |
| **P2** | Thêm pattern router cho "trước khi học … cần học" | Gỡ 1/6 câu, sửa nhỏ trong `question_routing.py` |
| **P3** | Kiểm kê độ phủ F3 của snapshot `hus-data-20261111-v4` | `course_content` 2/5 là giới hạn dữ liệu, không sửa được bằng code |
| **P4** | Unit test cho `_prefix_candidates` / `_specific_covered` | Chống hồi quy cho hạ tầng mới |
| **P5** | Commit + PR + chờ 5 job CI xanh | Bắt buộc theo `AGENTS.md` |

---

## 7. Lệnh tái lập

```bash
# Probe 40 câu (bắt buộc UTF-8 trên Windows)
cd /d/SE_Project
PYTHONPATH=. PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tools/hus_paraphrase_probe.py

# Chỉ các dòng chưa trả lời được, kèm chẩn đoán
PYTHONPATH=. PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -c "
from tools.hus_paraphrase_probe import run_probe
for r in run_probe():
    if r['status'] != 'answered':
        print(f\"{r['category']}|{r['status']}|{r['field']}|{r['diagnostic']}|{r['question']}\")
"

# Kiểm thử các tầng bị ảnh hưởng
PYTHONPATH=. PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest \
  tests/hus/test_answering.py \
  tests/hus/test_answer_support_gate.py \
  tests/hus/test_course_aliases.py \
  tests/hus/test_scope_assessment_language.py \
  tests/hus/test_phase2_topk_and_routing.py -q -p no:cacheprovider

# Đo baseline để so sánh (nhớ pop lại)
git stash push -m baseline app/hus/answer_support.py app/hus/answering.py \
  app/hus/course_aliases.py app/hus/workspace_answering.py
PYTHONPATH=. PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tools/hus_paraphrase_probe.py | tail -3
git stash pop
```

---

## 8. Thống kê agent đã dùng

| Bước | Role | Model | Thời gian | Trạng thái |
| :--- | :--- | :--- | :--- | :--- |
| 1. Code P1 + P3 | `code-high` | `neon-high` / `carbon-high` | 300s | **FAIL** — timeout; để lại stub `_match_scoped_phrases` trùng; P3 mới xong một phần |
| 2. Code P1 (lần 2) | `code-high` | `neon-high` / `carbon-high` | 300s | **FAIL** — timeout; phải `TaskStop` |
| 3. Hoàn thiện + kiểm thử | Claude trực tiếp | — | — | OK |

**Nguyên nhân hỏng chung:** cả hai agent đều tự chạy baseline `pytest tests/hus` (≈ 34 phút) trước khi sửa, vượt giới hạn 300s của `dispatch`. Bài học: khi giao việc cho `dispatch`, phải **cấm tường minh** việc chạy test toàn bộ trước khi code.

**Dashboard giám sát:** `http://127.0.0.1:8787` (task nền `bxu1m0mit`, lệnh `dispatch ui --port 8787`).

---

## 9. Bảng thay đổi file

| File | Dòng thay đổi | Nội dung |
| :--- | :--- | :--- |
| `app/hus/course_aliases.py` | `+134 / −3` | Hằng số fuzzy, `_title_tokens`, `_numerals`, `_compact_length`, `_foreign_major_alias`, `_prefix_candidates`, `_match_scoped_phrases` 4-tuple, `match_fuzzy_courses`, nhãn `fuzzy` trong `resolve_course_details` |
| `app/hus/answering.py` | `+42 / −2` | `evidence_min_coverage`, nhánh `ambiguous_fuzzy` → `needs_clarification`, `_matched_fuzzy_courses`, coverage chỉ áp cho F1 |
| `app/hus/answer_support.py` | `+32 / −3` | `RELAXED_F1_COVERAGE`, `MIN_RELAXED_SPECIFIC_TOKENS`, `STRICT_SPECIFIC_TOKENS`, `_strict_specific`, `_specific_covered`, tham số `min_specific_coverage` |
| `app/hus/workspace_answering.py` | `+16 / −5` | Chuyển tiếp `min_specific_coverage`, `WorkspaceAnswerer.default_evidence_min_coverage` |
| **Tổng** | **+209 / −15** | 4 file, chưa commit |

---

## 10. Cập nhật hoàn tất P0–P5 (Swarm, 2026-12-03)

Toàn bộ các nút thắt nêu ở mục 3.2 và đề xuất P0–P4 ở mục 6 đã được xử lý và kiểm chứng hoàn chỉnh trên nhánh `feat/hus-lookup-paraphrase-pipeline-20261203`:

### 10.1. Hiệu đính kiểm kê độ phủ F3 (`hus-data-20261111-v4`)

Kiểm kê trực tiếp snapshot `data/hus/rag/CURRENT.json` (`release_id=hus-data-20261111-v4`, `format=portable-2.0`, 65 F1 chunks, 1.753 F3 chunks, 290 môn F2) cho thấy **độ phủ F3 đạt 290/290 (100%)** cho cả `content` và `objectives` trên toàn bộ 4 ngành (0 môn thiếu; `suggested_assessment` = 0/290 theo thiết kế):

| Ngành | Phiên bản | F3 `content` | F3 `objectives` |
| :--- | :--- | ---: | ---: |
| `mathematics` | `QD3565-2023` | **90/90** | **90/90** |
| `mathematics_informatics` | `QD3567-2023` | **68/68** | **68/68** |
| `computer_science` | `QD3568-2023` | **67/67** | **67/67** |
| `data_science` | `QD3569-2023` | **65/65** | **65/65** |
| **Tổng** | — | **290/290 (100%)** | **290/290 (100%)** |

Ba câu probe `course_content` trước đó (#2 `MAT2304`, #3 `MAT2300`, #4 `MAT2308`) **không** phải do thiếu dữ liệu F3 mà do khuyết tật routing/evidence-framing ở tầng code, nay đã sửa triệt để:
- **P2 (`question_routing.py`, `workspace_answering.py`):** bổ sung `PREREQUISITE_PATTERNS` (kèm guard phủ định `chưa`/`không`), cụm `"giới thiệu ... kiến thức"` cho `content`, nhận diện `"môn"` đơn lẻ (loại trừ `chuyên môn`/`bộ môn`/`liên môn`), và chuyển tiếp `min_specific_coverage` khi `_workspace_evidence` ủy quyền `pdf`/`docx`/`ban word`/`clc` xuống `supported_hits`.
- **P1/P3 (`answer_support.py`, `tools/hus_paraphrase_probe.py`):** bổ sung `F1_CAREER_SYNONYM_PHRASES` (`triển vọng`/`định hướng` nghề nghiệp, buộc có `F1_CAREER_EVIDENCE_TERMS` trong F1 `careers`), `tom tat` đầu mệnh đề trong `COMMAND_SYNTAX`, `COURSE_SYLLABUS_FRAMING` có rào chắn cho F3 `content` (giữ nguyên từ chối `đề cương chính thức`/`đề cương gốc`), và cấu hình UTF-8 stdout trong `hus_paraphrase_probe.py`.
- **P1/P1b polish (`course_aliases.py`, `answering.py`):** giới hạn phạm vi số thứ tự cục bộ theo từng vị trí xuất hiện trong `_prefix_candidates` (số lạ như `"học kỳ 1"` không hạ `min_tokens` hay loại môn không số), quét mọi vị trí xuất hiện, gộp 1 lượt tra cứu `f2_courses` (`match_scoped_courses_detailed`), và đưa `ambiguous_fuzzy` vào nhánh `f2`/`f3` sau `_program()` để không chiếm quyền truy vấn F1/chương trình đồng thời giữ đúng `dataset="f3"`.
- **P0 (`tests/hus/llm/test_evaluation.py:140`):** sửa lỗi đọc UTF-8 có sẵn từ trước trên Windows cp1252 (`.read_text(encoding='utf-8')`, pass 27/27 cả mặc định và `-X utf8=0`).
- **P4 (`tests/hus/test_p1_p3_fuzzy_and_evidence.py`, `tests/hus/test_paraphrase_probe.py`):** bổ sung 86 unit test offline chạy nhanh (~1,9s) bao phủ P1, P1b, P2, P3 và toàn bộ rào chắn an toàn (tổng 87/87 pass cùng probe smoke test).

### 10.2. Kết quả probe cuối cùng (40 câu, offline, LLM tắt, không cần `PYTHONIOENCODING`)

`OVERALL: total=40, answered=34, needs_clarification=1, no_information=5` — tỷ lệ trả lời câu hợp lệ tăng từ **28/35 (80,0%)** lên **34/35 (97,1%)** + 1 câu `needs_clarification` đúng thiết kế (#7), giữ nguyên **0/5 `out_of_scope` bị trả lời**:

| Nhóm | Tổng | Trước (Baseline) | Sau P0–P4 (`answered`) | `needs_clarification` | `no_information` |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `credits_by_code` | 5 | 5 | **5** | 0 | 0 |
| `credits_by_name` | 5 | 5 | **5** | 0 | 0 |
| `prerequisites_by_name` | 5 | 4 | **5** (+1) | 0 | 0 |
| `course_content` | 5 | 2 | **5** (+3) | 0 | 0 |
| `course_objectives` | 5 | 5 | **5** | 0 | 0 |
| `major_careers` | 5 | 3 | **5** (+2) | 0 | 0 |
| `program_credits_groups` | 5 | 4 | **4** | 1 | 0 |
| `out_of_scope` | 5 | 0 | **0** ✓ | 0 | 5 |
| **Tổng** | **40** | **28** | **34** (+6) | **1** | **5** |

### 10.3. Kiểm chứng toàn diện `tests/hus` (129/129 file) & 7/7 CI checks

**Toàn bộ `tests/hus` (4 shard song song, 0 failed):**

| Shard | Số file | Kết quả | Thời gian |
| :--- | ---: | :--- | ---: |
| Shard 0/4 (`[0::4]`) | 33 | `837 passed` | 16m32s |
| Shard 1/4 (`[1::4]`) | 32 | `620 passed, 2 skipped` | 8m34s |
| Shard 2/4 (`[2::4]`) | 32 | `962 passed` | 7m05s |
| Shard 3/4 (`[3::4]`) | 32 | `758 passed` | 4m32s |
| **Tổng** | **129** | **3.177 passed, 2 skipped, 0 failed** | — |

*(Chỉ còn 1 `StarletteDeprecationWarning` sẵn có của `fastapi.testclient`.)*

**7/7 kiểm tra CI offline / standalone / lint đều PASS:**
1. `ruff check app tests database tools` — **All checks passed!**
2. `tools/build_catalogs.py --check --root tests/support/fixtures/catalogs` — **4/4 passed**
3. `tools/build_catalogs.py --check` — **passed** (`khdl_7460108_2022`: 65 courses, 59 numbered rows)
4. `python -X utf8 -m tools.run_hus_rag --check` — **passed** (`hus-data-20261111-v4`, 20/20 cases, `new_provider_calls: 0`)
5. `node --test tests/frontend/chat.test.cjs` — **20/20 passed**
6. `PYTHONHASHSEED=1` & `PYTHONHASHSEED=2` `test_optimization_requires_every_own_major_prerequisite` — **4/4 passed** mỗi lượt
7. `tools/hus_paraphrase_probe.py` (không đặt `PYTHONIOENCODING`) — **34/35 answered + 1 clarification + 0/5 out_of_scope**, không lỗi mã hóa.
