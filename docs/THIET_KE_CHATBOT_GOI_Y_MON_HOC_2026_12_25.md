# Thiết kế: Gợi ý môn học kiểu chatbot (2026-12-25)

Bản mẫu đã được chủ sản phẩm duyệt nằm trong `backups/chatbot_mockup_20261225` (`SPEC.md`, `index.html`, `mock.js`, `mock.css`; chỉ có trên máy phát triển, không nằm trong Git). Hành vi, câu chữ và bố cục theo `SPEC.md`, trừ những điểm ghi khác dưới đây.

## Nguyên tắc

1. **Thuật toán chọn môn, AI chỉ đọc câu chat.** AI trả về một thao tác trong danh sách đóng. Môn, tín chỉ và lý do lấy từ dữ liệu. Từ bản bổ sung cuối tài liệu, AI viết lại phần lý do thành lời, máy chủ kiểm tra từng câu trước khi hiện.
2. **Hết AI vẫn dùng được.** Nút bấm và câu lệnh rõ ràng chạy bằng luật. AI chỉ được gọi khi luật không hiểu.
3. **Không tự bịa quy chế.** Câu hỏi về quy chế, học phí, đề cương được chuyển sang Tra cứu.
4. Môn học cùng kỳ không bao giờ thay được môn tiên quyết (quyết định cuối của chủ sản phẩm).

## Thay thế

Chatbot thay trang một màn hình (`recommendation-planner.js/.css`) và là mặc định. `?planner=old` vẫn mở trình tự nhiều bước cũ; `?planner=new` quay lại mặc định. `recommendation-planner-model.mjs` (quy tắc môn học dùng chung) được giữ, phần không còn dùng đã bỏ.

## Khác với bản mẫu

- **Thêm câu hỏi đầu tiên: "Kỳ này bạn đang học những môn nào?"** Bảng điểm VNU không ghi môn đang học; thiếu nó hệ thống sẽ gợi ý trùng. Chọn nhiều, có ô tìm, đánh dấu sẵn theo phương án đã lưu của kỳ hiện tại. Có nút "Tôi không học môn nào".
- **Thêm câu định hướng** khi chương trình bắt buộc chọn (`track_required`) và có từ hai định hướng.
- Hình thức tốt nghiệp được chọn sẵn như trang cũ (`recommendedPath`); dòng "Đang tính theo: …" có nút "Đổi" (`data-t="path"`) khi có từ hai lựa chọn.
- Tín chỉ: 14, 16, 18 trong giới hạn `creditRange`; số tự gõ phải nằm trong giới hạn đó. Mặc định 16.
- "Học nhẹ trong kỳ này" = cân bằng + mức tín chỉ thấp nhất + `workload: "light"` (sinh viên đã tự chọn). Khi mức tín chỉ vượt 17 thì bỏ `light`.
- Chủ đề và kiểu học lấy từ `/options`: chỉ hiện lựa chọn khớp ít nhất một môn có thể học kỳ tới, tối đa 6 chủ đề. Không có thì bỏ qua câu đó. Chủ đề sinh viên tự gõ được so với mọi môn học được kỳ tới, không chỉ 6 nút (`possibleWish`).
- Các câu sau câu định hướng phụ thuộc vào định hướng, nên trang tải xong môn của định hướng đó rồi mới hỏi tiếp. Trước đó chỉ ghi "Câu 1", chưa ghi tổng số câu.
- Bỏ một môn rồi bấm "Tìm môn khác bù vào": tìm theo số tín chỉ của môn vừa bỏ. Hỏi "sao không có môn X" mà X học được kỳ tới: có thêm nút "Thêm môn này".
- Khi danh sách mới đẩy ra môn bắt buộc, bot nói rõ: "X là môn bắt buộc, bạn vẫn phải học ở kỳ sau."
- Song ngữ như phần còn lại của trang (`copy(vi, en)`). Tin nhắn cũ giữ ngôn ngữ lúc được viết.
- Nút "Lưu phương án" dùng luồng lưu có sẵn (kiểm tra trùng, phiên bản, không ghi hai lần).

## Lưu cuộc trò chuyện (theo tài khoản, trên máy chủ)

Bảng `recommendation_chats`, khóa chính `(account_id, academic_year_start, semester)`: `program_id text`, `state jsonb` (object), `version int`, `created_at`, `updated_at`; xóa theo tài khoản. Sang kỳ mới là cuộc mới. Migration `hus_20261225_19`, nối sau `hus_20261210_18`.

`state` có hình dạng ghi ở mục "Trạng thái lưu (chi tiết)".

## API

Tất cả cần đăng nhập, đi qua công tắc module "recommendation", `Cache-Control: private, no-store`, lỗi dạng `{"detail": "mã_lỗi"}`, các lệnh ghi cần CSRF như `/me/semester-plans`. Nội dung chat không được ghi vào log.

**`GET /me/recommendation-chat?academic_year_start=2026&semester=2`** → `{"chat": null}` hoặc `{"chat": {"program_id","state","version","updated_at"}}`

**`PUT /me/recommendation-chat`** `{academic_year_start, semester, program_id, state, expected_version}` → `{"version","updated_at"}`. `expected_version: null` là tạo mới. Sai phiên bản: 409 `recommendation_chat_conflict`. Quá 128 KB: 413. Sai dạng: 422 `invalid_recommendation_chat`.

**`DELETE /me/recommendation-chat?academic_year_start=&semester=`** → `{"deleted": true}` (cũng `true` khi không có gì để xóa).

**`POST /me/recommendation-chat/options`** `{program_id, selected_track_id, selected_graduation_path_id, course_codes (≤200)}` →
`{"topics":[{"id","label_vi","label_en","codes":[…]}], "orientations":[{"id","codes":[…]}]}`: chỉ các mã đã gửi, dùng đúng quy tắc khớp của `scoring.fits_direction`/`matched_topics`; bỏ mục rỗng; nhiều môn khớp đứng trước. Không gọi AI.

**`POST /me/recommendation-chat/interpret`** `{program_id, selected_track_id, selected_graduation_path_id, message (1–500), language, list_codes (≤20, đúng thứ tự hiển thị), question: null | {kind, options:[{id,label}] (≤100)}}` → `{"action": {...}, "source": "rules"|"llm"|"none"}`

`action.type`:

| type | trường thêm | nghĩa |
|---|---|---|
| `choose` | `ids:[…]` | trả lời câu hỏi đang mở, bằng id trong `options` |
| `yes`, `no`, `skip`, `stop` | | trả lời câu hỏi đang mở |
| `swap`, `drop`, `keep`, `unkeep`, `add`, `why` | `codes:[…]` (0–5) | rỗng: chưa rõ môn nào |
| `credits` | `value:int` | |
| `lighter`, `heavier` | | |
| `priority` | `value: balanced/graduation/direction` | |
| `prefer` | `topics:[≤2]`, `orientation:""/theory/practice/research` | |
| `undo`, `save`, `ask`, `restart`, `lookup` | | |
| `track`, `path` | | chọn lại định hướng hoặc hình thức tốt nghiệp: bot mở lại câu hỏi đó |
| `unknown` | | không hiểu; bot hỏi lại bằng lựa chọn |

Luật chạy trước (mã môn, "môn 3", tên hoặc một phần tên môn, động từ có dấu đúng: "thấy" không phải "thay", "bố" không phải "bỏ"). AI chỉ chạy khi luật cho `unknown` hoặc nhiều nghĩa. Kết quả AI phải qua kiểm tra: loại ngoài danh sách, mã môn không có trong chương trình, id không có trong `options` đều bị bỏ. AI tối đa 8 giây, chạy trên luồng riêng có giới hạn (`TurnGate`), lỗi hoặc quá giờ trả `unknown` + `source:"none"`, không trả lỗi 5xx. Giới hạn 20 câu mỗi phút mỗi tài khoản: 429 `recommendation_chat_rate_limited`.

## Hợp đồng giao diện (dùng cho kiểm thử)

Trong `#recommendation-planner`: `data-stage="intro"|"chat"`, và các `data-t`, `data-q`, `data-v`, `data-code` đúng như `SPEC.md`. `data-q` thêm `studying`, `track`, `path`. Hội thoại là vùng `role="log"`.

## Tiếp tục, làm mới, xung đột

- Mở trang: tải cuộc của kỳ đang xét. Có thì tiếp tục, không hỏi lại. Dữ liệu học vụ đã đổi (`revision`, lấy từ `plan_basis` nên đăng nhập lại không tính là đổi): giữ hội thoại, tính lại danh sách và nói rõ.
- Không tải được cuộc cũ: báo và cho thử lại, **không** mở câu hỏi đầu (tránh ghi đè cuộc cũ).
- Lưu sau mỗi bước, gộp trong 600 ms, tuần tự. 409: tải bản mới từ nơi khác, báo "Cuộc trò chuyện vừa được cập nhật ở nơi khác, đây là bản mới nhất." Mất mạng: vẫn dùng tiếp, báo chưa lưu được, tự thử lại sau 15 giây và ở bước sau.
- Đổi tài khoản hoặc hết phiên: xóa sạch khỏi màn hình trước khi tải cái mới.
- "Làm mới": hỏi lại, xóa trên máy chủ, rồi về câu hỏi đầu. Phương án đã lưu không bị động tới.

## Mô-đun máy chủ

- `app/recommendation/chat_interpreter.py`: `read_by_rules(catalog, message, *, list_codes, question) -> dict | None` (`None`: để AI thử), `read_by_llm(catalog, message, *, list_codes, question, language) -> dict | None` (`None`: AI không đọc được, quá giờ hoặc kết quả không hợp lệ), `chat_options(catalog, codes) -> dict`. Không đụng tới CSDL hay HTTP của ứng dụng.
- `app/services/recommendation_chat_service.py`: đọc, ghi, xóa cuộc trò chuyện.
- `app/schemas/recommendation_chat.py`, `app/api/recommendation_chat.py`: kiểm tra dữ liệu vào và 5 đường API.

Khi `question` khác `null`: khớp với `options` của câu hỏi trước (`choose`), rồi mới tới thao tác tự do. Một câu có động từ thao tác rõ ("bỏ môn 3") là thao tác, kể cả khi đang có câu hỏi mở. Trang quyết định dùng thao tác đó thế nào.

## Trạng thái lưu (chi tiết)

```
state    = {v:1, stage:"intro"|"chat", step:KIND|"", answered:[KIND], queue:[KIND], settings:SETTINGS, draft:SETTINGS|null,
            studying:[code], list:[COURSE], own:[code], removed:[code], revision:str,
            saved:{id,version,signature}|null, history:[HISTORY] (≤10), messages:[MESSAGE] (≤200)}
KIND     = studying|track|path|priority|credits|topics|orientation
SETTINGS = {priority, credits, creditsTouched, light, topics:[≤2], orientation:""|theory|practice|research, track, path}
COURSE   = kết quả toCourse() của recommendation-planner-model.mjs
HISTORY  = {label, settings, studying, list, own, removed, revision}
MESSAGE  = {who:"bot"|"user", text?, items?:[{head?, text}], quiet?:[str], line?, card?:true, edit?:KIND, q?, link?:"lookup"|"tools"|"profile"|"path"}
```
`q`: tên câu hỏi đã trả lời (chữ nhạt). `card`: vị trí của danh sách sống, đúng một tin có. `line`: dấu vết để lại khi danh sách chuyển chỗ ("Đã đổi A → B"). `edit`: nút "Sửa" cạnh câu trả lời của sinh viên. `own`: môn đang giữ (tự chọn, tự thêm, hoặc bấm giữ); khi tính lại vẫn ở trong danh sách.

## Mô-đun giao diện

Ba tệp chính trong `app/static/`, mỗi tệp một việc (các phần thêm sau ở mục "Màn câu hỏi, lộ trình, trần tín chỉ"):

1. **`recommendation-chat-model.mjs`**: logic thuần và câu chữ, không DOM, không mạng. Dùng lại `recommendation-planner-model.mjs` và `recommendation-model.mjs`. `ctx = {board, settings, studying, list, own, removed, options, lang}` (`options`: kết quả `/options` hoặc `null`; `lang`: `"vi"|"en"`). Hàm xuất:
   - `KINDS`, `defaultSettings()`, `freshState()`, `packState(state)` (chỉ giữ trường được lưu, cắt còn 200 tin, 10 bước hoàn tác, dưới 120 KB), `readState(raw)` (đối tượng đã kiểm tra hoặc `null`, không ném lỗi)
   - `nextTermCodes(board, studying)`: các mã có thể học kỳ tới; `offered(ctx)` → `{topics:[{id,label}], orientations:[{id,label}]}`; `questionOrder(ctx)` → `[KIND]`; `questionSpec(kind, ctx)` → `{kind, title, hint?, options:[{id,label,sub?}], multi?:số tối đa, find?:true, none?:nhãn}`
   - `answerLabel(kind, value, ctx)`; `settingsPhrases(settings, kinds, ctx)` → `["học sát hướng","16 tín chỉ",…]`; `applyAnswer(settings, kind, value, ctx)` → SETTINGS mới (light đặt mức tín chỉ thấp nhất; đổi định hướng thì chỉnh lại hình thức tốt nghiệp)
   - `listPayload(ctx, {removed, cohort, thesisMinGpa4})` cho `/me/recommendations/variants`; `alternativesPayload(ctx, {removed, cohort, thesisMinGpa4}, {replace}|{fill})` (3 môn); `acceptList(result, ctx, {removed, studyingUsed})` → `{list, warnings, alerts, empty}`
   - `whyLine(course, ctx)`, `whyDetails(course, ctx)` → `[str]`, `notListedWhy(code, ctx)` → str (đã học, đang học, thiếu môn tiên quyết nào, không thuộc chương trình…)
   - câu trả lời, trả về `MESSAGE` không có `card`: `firstMessage(ctx, {answered, warnings, alerts, empty})`, `recomputedMessage(ctx, {before, reason, warnings, alerts, empty, notKept})`, `swapped(ctx, a, b)`, `dropped(ctx, a)`, `added(ctx, a)`, `kept(ctx, a, on)`, `undone(ctx, label)`, `explainAll(ctx)`, `explainOne(code, ctx)`, `resumed(ctx)`, `assumptionLine(ctx)`
   - `cardView(ctx, blockerOf)` → `{title, total, empty, rows:[{code,name,meta,why,kept,warn}]}`; `dockSummary(ctx)`
2. **`recommendation-chat-view.mjs`**: chỉ DOM. `createView(host, handlers)` → `{render(vm), scrollToCard(), focusComposer(), revealRoad(), closeDialog()}`. Không gọi mạng, không biết quy tắc môn học. `render` gọi được nhiều lần liên tiếp và giữ nguyên phần tử cũ khi nội dung không đổi (vùng `role="log"` không đọc lại tin cũ, ô đang gõ không mất chữ và con trỏ).
   ```
   vm = {lang, stage, term, notice:null|{title,text,action?:{id,label}},
         messages:[MESSAGE], undoable:bool, card:null|cardView,
         guide:null|{steps, facts, answers, more:bool}, road:null|roadmapView,
         question:null|{...questionSpec, key, checked?:[id], pressed?:id, notice?, skip:bool, stop:bool, back:bool},
         chips:[{id,label}], busy:null|str, error:null|{text}, dock:{summary, saveLabel, saveOff}, toolsOpen:bool}
   handlers = {option(id), done(ids), none(), other(text, checkedIds), skip(), stop(), back(), chip(id), send(text), swap(code), drop(code),
               undo(), edit(kind), save(), reset(), retry(), link(id), notice(id), tools(), step(kind), road()}
   ```
   `question.key` đổi nghĩa là câu hỏi mới (dựng lại ô nhập). `notice` thay toàn bộ khung chat (đang tải, chưa có bảng điểm…). Hộp hỏi "Làm mới gợi ý?" nằm trong view, chỉ gọi `reset()` sau khi bấm "Làm mới".
3. **`recommendation-chat.js`**: điều khiển: tải và lưu cuộc trò chuyện, gọi API, luồng hỏi đáp, đồng bộ với `workspacePlanning`.

Khung `#recommendation-planner` cao hết màn hình như tab Tra cứu. `#academic-plan-tools` (phương án đã lưu) mở bằng nút trên thanh công cụ, khi mở thì thay chỗ khung chat và có đường quay lại.

## Màn câu hỏi, lộ trình, trần tín chỉ (bổ sung 2026-12-25)

Chi tiết từng hàm: `HOP_DONG_CHATBOT_LO_TRINH_2026_12_25.md`.

- **Đổi câu đã trả lời.** Bấm một bước trên thanh rồi trả lời lại thì về đúng câu đang dở. Câu nào mới phát sinh do câu trả lời mới (bỏ "Học nhẹ" thì cần số tín chỉ; đổi định hướng thì hình thức tốt nghiệp cũ không còn) được hỏi trước. Trên điện thoại chỉ có nút "Quay lại", đi lần lượt từng câu.
- **Lời mời thêm môn đến sau.** Danh sách và lộ trình hiện ngay, lời mời hiện khi máy chủ trả lời; sinh viên đã làm việc khác thì bỏ lời mời.
- **Lộ trình tính lại** khi danh sách, lựa chọn hoặc dữ liệu học vụ (`plan_basis`) đổi. Câu gõ có chủ đề khác ("lộ trình học AI", "các kỳ tới mở môn nào") không phải câu hỏi lộ trình.
- **Trần tín chỉ.** Số sinh viên chọn là mức cao nhất: mọi lần tính danh sách gửi `credit_tolerance: 0`. Nếu còn môn bắt buộc vừa trần của chương trình, chatbot mời thêm một môn (nút "Thêm môn này"), không tự thêm. "Học nhẹ" thì không mời. Khi danh sách đã đủ số đã chọn, nút "Thêm môn" không hiện; gõ câu thêm môn vẫn được.
- **Lộ trình các kỳ sau.** `POST /me/recommendation-chat/roadmap` lặp lại đúng thuật toán của kỳ tới, coi như qua hết các môn, không tính kỳ hè, tối đa 14 kỳ hoặc 20 giây. Trang gọi sau khi danh sách đã hiện, không chặn cuộc trò chuyện, không lưu kết quả. Câu trả lời của một danh sách cũ bị bỏ qua (`roadmapKey`). Chưa xếp được hết thì nói còn thiếu gì, không hứa số kỳ.
- **Màn câu hỏi.** Mỗi lần một câu; thanh bước ở trên, hàng nút cố định ở dưới, bên phải là số liệu lấy từ bảng điểm và các câu đã trả lời. Bấm một bước đã trả lời để sửa, trả lời xong thì quay về câu đang dở. Số kỳ ước tính đã trừ các môn đang học. Chưa chọn định hướng thì không ghi tổng số câu.
- **Khung chat.** Từ 1200px: hội thoại bên trái, danh sách và lộ trình bên phải, nút lưu ở chân cột phải. Dưới 1200px: danh sách và lộ trình nằm trong hội thoại, lộ trình đóng sẵn. Mọi kỳ đóng sẵn, chỉ mở khi sinh viên bấm hoặc hỏi "bao giờ tôi ra trường".
- Tệp thêm: `recommendation-chat-credits.mjs`, `-guide.mjs`, `-roadmap.mjs` (logic thuần), `-steps-view.mjs`, `-roadmap-view.mjs` (DOM), `-intro.css`, `-side.css`; máy chủ: `app/services/recommendation_roadmap.py`, `app/api/recommendation_roadmap.py`.

## Thanh trượt, khối "Bạn đã chọn", kỳ khóa luận, lời bot (bổ sung 2026-12-25, lần 2)

Phần này thay các mô tả cũ ở trên khi hai bên khác nhau.

- **Câu tín chỉ là thanh trượt.** Bước 1 tín chỉ trong `creditRange`, mốc 14/16/18 và hai đầu, mở ở 16 hoặc mức đã chọn. Kéo tới đâu thì số lớn, câu "Cần khoảng N kỳ" và cột phải đổi theo. Chỉ tính là trả lời khi bấm "Tiếp tục". Câu này không có ô "Khác"; trong khung chat gõ "18 tín chỉ" vẫn được.
- **Khối "Bạn đã chọn".** Một khối ở đầu khung chat thay cho năm cặp câu hỏi và trả lời, luôn đúng với lựa chọn hiện tại. Mở ra là bảng có nút "Sửa" ở từng dòng, gồm cả hình thức tốt nghiệp. Máy tính: ghim trên cùng; điện thoại: cuộn theo hội thoại. Cuộc trò chuyện cũ: các cặp hỏi đáp đầu cuộc được ẩn khi hiện, dữ liệu lưu không đổi.
- **Kỳ khóa luận.** Trang gửi `solo_thesis`: `keep_terms` khi ưu tiên "Ra trường đúng hạn", `add_term` khi khác. Khóa luận đứng một mình hoặc với một môn. `keep_terms` không làm tăng số kỳ: khi phải xếp chung nhiều môn thì `thesis` trong kết quả lộ trình có mức tín chỉ gợi ý, trang mời bấm, không tự đổi mức. `add_term` có thể thêm một kỳ, nhưng không để kỳ nào trước đó dưới 11 tín chỉ.
- **Môn bắt buộc trước.** `required_first` chỉ gửi khi ưu tiên "Ra trường đúng hạn". Trong các tổ hợp có tổng tín chỉ không kém mức cao nhất quá 2, tổ hợp có nhiều tín chỉ bắt buộc hơn được chọn.
- Hai trường trên mặc định tắt, nên trang từng bước (`?planner=old`) không đổi.
- **Lời bot do AI viết.** `POST /me/recommendation-chat/reply` nhận mã môn và loại lý do, trả `{"text", "source": "llm"|"none"}`. Danh sách hiện ngay, lời đến sau; quá 14 giây, lỗi hoặc không qua kiểm tra thì hiện câu soạn sẵn (`reasonText`). Mỗi lần danh sách đổi gọi tối đa một lần, lời được lưu trong cuộc trò chuyện nên tải lại trang không gọi lại.
  - Gửi cho AI: tên môn, nhóm tự chọn, chủ đề và kiểu học đã chọn, ưu tiên. Không gửi họ tên, mã sinh viên, điểm hay bảng điểm.
  - Mỗi câu AI viết phải khai lý do. Máy chủ tự đọc tên môn trong câu rồi đối chiếu với lý do thật của môn đó; câu sai bị bỏ, từ hai câu sai trở lên thì bỏ cả đoạn. Cấm chữ số, tín chỉ, điểm, lời hứa chắc chắn, đường dẫn. Môn bắt buộc bị đẩy sang kỳ sau phải được nói ra.
- **Tiếng Anh.** `app/curriculum_names.py` dịch tên nhóm tự chọn, định hướng, hình thức tốt nghiệp (`name_en`). Tin nhắn cũ giữ ngôn ngữ lúc được viết.
- Tệp thêm: `recommendation-chat-slider.mjs/.css`, `-choices.mjs`, `-choices-view.mjs`, `-choices.css`, `-reasons.mjs`; máy chủ: `app/recommendation/chat_writer.py`, `app/curriculum_names.py`.
