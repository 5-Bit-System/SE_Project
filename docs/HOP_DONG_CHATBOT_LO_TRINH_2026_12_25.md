# Hợp đồng giữa các phần: tín chỉ, lộ trình, màn hình câu hỏi (25/12/2026)

Bổ sung cho `THIET_KE_CHATBOT_GOI_Y_MON_HOC_2026_12_25.md`. Mỗi phần có một người giữ tệp. Tên hàm, dữ liệu vào và ra ghi ở đây là cố định; ai thấy sai thì báo, không tự đổi.

Quy tắc chung: thuật toán chọn môn, AI không chọn. Môn cùng kỳ không bao giờ thay được môn tiên quyết. Không bịa quy chế, không viết điều hệ thống không làm. Mọi câu hiện ra có tiếng Việt và tiếng Anh, câu ngắn, xưng "tôi", gọi "bạn". `lang` là `"vi"` hoặc `"en"`.

## A. Tín chỉ: `app/static/recommendation-chat-credits.mjs` (thuần, không DOM, không mạng)

Số tín chỉ đã bấm là **mức tối đa**. Thuật toán nhận độ lệch 0 và tự lấy mức thấp hơn gần nhất khi không ghép đúng. Không đổi trọng số.

- `capCredits(payload)` → bản sao có `credit_tolerance: 0`.
- `creditNote({total, credits, touched, lang})` → `""` khi bằng nhau hoặc `total` là 0. Thấp hơn: "Tổng là 16 tín chỉ, thấp hơn 2 so với mức bạn chọn, vì các môn học được kỳ tới không ghép được đúng 18." Cao hơn (chỉ xảy ra khi sinh viên tự thêm môn): "Tổng là 20 tín chỉ, cao hơn 2 so với mức bạn chọn, vì bạn đã thêm hoặc đổi môn." `touched: false`: thay "mức bạn chọn" bằng "mức mặc định 16".
- `inviteFill({total, max, light})` → số tín chỉ tối đa của môn mời thêm (1–4) hoặc `0` khi không nên mời (`light`, `total` là 0, hoặc đã chạm `max`).
- `pickInvite(candidates, {total, max, listed})` → môn đầu tiên có `requirement_type === "required"`, chưa ở trong `listed` (mảng mã), và `total + credits <= max`; không có thì `null`. `candidates` là kết quả `toCourse()`.
- `inviteText(name, credits, {total, lang})` → "Nếu học được 20 tín chỉ, bạn nên thêm Xác suất thống kê (4 tín chỉ), là môn bắt buộc bạn chưa học."

## B. Lộ trình, phần tính: `app/services/recommendation_roadmap.py`

```python
@dataclass(frozen=True)
class RoadmapTerm:
    year: int; semester: int; courses: tuple[Course, ...]; given: bool
    @property credits -> int
@dataclass(frozen=True)
class Roadmap:
    terms: tuple[RoadmapTerm, ...]; status: Literal["complete", "partial"]
    reason: Literal["", "no_course_fits", "term_limit", "time_limit", "unknown_total"]
    missing_courses: tuple[Course, ...]           # môn bắt buộc hoặc môn của hình thức tốt nghiệp còn thiếu
    missing_groups: tuple[tuple[str, int], ...]   # (tên nhóm, số tín chỉ còn thiếu)
    missing_credits: int | None                   # tổng tín chỉ còn thiếu, None khi chương trình không ghi tổng

def build_roadmap(catalog, request, *, first_term_codes, year, semester, later_credits,
                  cumulative_gpa4=None, max_terms=14, seconds=20.0, clock=time.monotonic) -> Roadmap
def next_main_term(year, semester) -> tuple[int, int]   # bỏ kỳ hè: (2026, 2) -> (2027, 1); (2026, 1) -> (2026, 2)
```

- `request` là `RecommendationRequest` của kỳ tới (môn đã qua, môn đang học, trọng số, định hướng, hình thức tốt nghiệp, `form_input`).
- Kỳ 1 là đúng `first_term_codes`, đúng thứ tự, `given=True`, không tính lại. Mã lạ, trùng, đã qua hoặc đang học: `ValueError`. Danh sách rỗng: `ValueError`.
- Từ kỳ 2: coi mọi môn của các kỳ trước và môn đang học là **đã qua** (đưa vào `passed_course_codes`, bỏ khỏi `failed_course_codes` và `in_progress_course_codes`), rồi gọi `recommend()` có sẵn với `max_credits=later_credits`, `credit_tolerance=0`, `limit=20`, `form_input` đặt `target_credits=later_credits` và `workload=None`, không ghim, không loại trừ, không học cải thiện, không hạn tốt nghiệp, không câu chữ AI. Môn sinh viên bỏ khỏi kỳ tới vì vậy vẫn quay lại ở kỳ sau.
- Dừng khi hết nghĩa vụ: đủ tổng tín chỉ, đủ môn bắt buộc, đủ từng nhóm tự chọn, đủ hình thức tốt nghiệp → `complete`. Kỳ rỗng → `no_course_fits`. Chạm `max_terms` → `term_limit`. Quá `seconds` → `time_limit`, giữ các kỳ đã có.
- Không gọi HTTP, CSDL hay AI.

## C. Lộ trình, đường gọi: `app/api/recommendation_roadmap.py`

`POST /me/recommendation-chat/roadmap`, dùng `_operation_with_saved` của `app/api/academic.py`. Thân: `RoadmapOperation(AcademicOperation)` thêm `course_codes` (1–20 mã, danh sách đang thấy), `academic_year_start`, `semester` (1–2), `later_credits` (1–30). `expected_revision` bắt buộc như các lệnh khác.

```json
{"context_revision": "…", "status": "complete", "reason": "",
 "terms": [{"year": 2026, "semester": 2, "credits": 18, "given": true,
            "courses": [{"code": "MAT2323", "name": "…", "name_en": "…", "credits": 4, "requirement_type": "required"}]}],
 "missing": {"credits": 0, "courses": [{"code","name","name_en","credits"}], "groups": [{"name": "…", "credits": 3}]}}
```

Chạy trong `TurnGate(running=2, waiting=8, wait_seconds=20)` riêng, để không chiếm luồng của phần khác. Bận: 503 `recommendation_roadmap_busy`. Dữ liệu sai: 422 `invalid_academic_request`. Dữ liệu học vụ đổi giữa chừng: 409 như các lệnh khác. Đi qua công tắc module "recommendation", `Cache-Control: private, no-store` (đã có sẵn theo tiền tố đường dẫn). Không ghi môn học vào log.

## D. Câu gõ: `app/recommendation/chat_interpreter.py`

Thêm thao tác `{"type": "roadmap"}`, không có trường khác: hỏi về các kỳ sau kỳ tới, còn mấy kỳ, bao giờ ra trường. "Muốn ra trường sớm" vẫn là `priority`/`graduation`; "đổi hình thức tốt nghiệp" vẫn là `path`.

## E. Lộ trình, dữ liệu cho trang: `app/static/recommendation-chat-roadmap.mjs` (thuần)

- `laterCredits(settings)` → `settings.light ? 16 : settings.credits`.
- `roadmapPayload(listPayload, {list, term, settings})`: từ thân gửi `/me/recommendations/variants` (có `variants`, `primary_variant`) sang thân của mục C: bỏ `variants`, `primary_variant`, `pinned_course_codes`, `excluded_course_codes`, `improvement_course_codes`, `include_improvements`; `ranking_weights` lấy từ `variants[primary_variant]`; thêm `course_codes` (mã trong `list`), `academic_year_start: term.year`, `semester: term.semester`, `later_credits`.
- `roadmapKey(payload)` → chuỗi; đổi khi cần tính lại (bỏ qua `expected_revision` và `language`).
- `readRoadmap(raw)` → đối tượng đã kiểm tra hoặc `null`, không ném lỗi.
- `roadmapView({state, data, lang})`, `state` là `"loading" | "ready" | "failed" | "none"` →
  ```
  {state, title, lead, note, retry,
   terms: [{key: "2027-1", label: "Học kỳ 1, 2027–2028", size: "6 môn · 18 tín chỉ", rows: [{code, name, meta}]}],
   missing: null | {text, items: [str]}}
  ```
  `terms` không gồm kỳ tới (đã có ở danh sách). `lead`: "Dự kiến còn khoảng 4 kỳ, tính cả kỳ tới." `note`: nói rõ giả định qua hết các môn, và chưa biết kỳ nào trường mở môn nào. `partial`: `lead` không hứa số kỳ, `missing` nói rõ còn thiếu gì.
- `roadmapMessage({state, data, lang})` → MESSAGE của bot (`{who:"bot", text, items:[{head, text}], quiet:[…]}`) trả lời câu "bao giờ tôi ra trường", "kỳ sau nữa học gì".

## F. Bước và số liệu: `app/static/recommendation-chat-guide.mjs` (thuần)

- `stepName(kind, lang)`: studying "Đang học", track "Định hướng", path "Tốt nghiệp", priority "Ưu tiên", credits "Tín chỉ", topics "Chủ đề", orientation "Kiểu học".
- `stepsView({order, step, answered, lang})` → `[{kind, label, state: "done" | "now" | "todo", open: bool}]`. `open` là bấm được: chỉ câu đã trả lời và không phải câu đang mở.
- `optionHint(kind, id, {lang, credits, topicCounts, orientationCounts})` → một câu ngắn hoặc `""`. Câu về `priority` phải đúng với `WEIGHTS` trong `recommendation-model.mjs`. `credits`: "Cần khoảng 6 kỳ để đủ tín chỉ" (`remaining` = tín chỉ còn thiếu, đã trừ môn đang học; không đoán số môn vì nhiều môn chỉ 2 tín chỉ). `topics`, `orientation`: "4 môn học được kỳ tới".
- `knownFacts({board, credits, lang})` → `[{id, label, value, part?}]`: `earned` ("34/127 tín chỉ", `part` 0–1), `required` (số môn bắt buộc còn thiếu), `terms` ("Khoảng 6 kỳ nếu học 16 tín chỉ mỗi kỳ", chỉ là phép chia, chưa phải lộ trình). Thiếu dữ liệu thì bỏ mục đó.
- `answersView({answered, labelOf, lang})` → `[{kind, label, value}]`, `labelOf(kind)` do trang đưa vào.

## G. DOM và tên cho kiểm thử

Giữ nguyên mọi `data-t`, `data-q`, `data-v`, `data-code` đang có. Thêm:

| `data-t` | ở đâu |
|---|---|
| `steps`, `step` (`data-v`=kind, `aria-current="step"`) | thanh bước |
| `facts`, `fact` (`data-v`=id) | "Hệ thống đã biết về bạn" |
| `answers`, `answer` (`data-v`=kind) | "Bạn đã trả lời", mỗi dòng có nút sửa |
| `question-actions` | hàng nút cố định dưới màn hình câu hỏi |
| `side` | cột phải của khung chat, từ 1200px |
| `roadmap`, `roadmap-term` (`data-v`="2027-1"), `roadmap-retry` | khối lộ trình |

CSS: màn hình câu hỏi ở `recommendation-chat-intro.css`, cột phải và lộ trình ở `recommendation-chat-side.css`. Lớp có tiền tố `rc-`, mọi bộ chọn bắt đầu bằng `#recommendation-planner`, màu lấy từ `themes.css`.
