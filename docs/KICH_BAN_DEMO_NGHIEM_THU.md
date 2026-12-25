# Kịch bản demo và nghiệm thu đầu cuối

Dùng để demo và nghiệm thu "Sổ học tập". Cột "Bằng chứng" là test có trong repo. Có test không có nghĩa là test đã đạt ở lần này: hãy chạy và ghi kết quả vào mục cuối.

## 1. Chọn dữ liệu trước khi demo

| Loại | Lấy ở đâu | Lưu ý |
| --- | --- | --- |
| Dữ liệu giả | Fixture trong `tests/support/fixtures/`, `tests/frontend/auth_fixture.py`, `tests/frontend/recommendation_chat_fixture.py`; mục "Thử nghiệm Cố vấn Giả lập" trong trang quản trị; [demo RAG độc lập](HUS_RAG_QUICKSTART.md) | Dùng được tự do. Test chặn request mạng, không gọi VNU hay AI thật |
| Dữ liệu thật | Đăng nhập VNU trên app đang chạy | **Phải xin phép chủ dữ liệu trước.** Chủ tài khoản tự gõ mật khẩu. Không chiếu, chụp, quay, ghi log hay đưa vào Git thông tin của họ khi chưa được đồng ý |

App không có tài khoản sinh viên giả để đăng nhập. Muốn demo luồng sinh viên bằng dữ liệu giả thì chạy các kiểm tra trình duyệt ở cột "Bằng chứng". Ảnh chụp và bản sao lưu nằm trong `backups/`, không đưa vào Git. Bản sao lưu production chứa dữ liệu thật, không dùng để demo.

## 2. Chuẩn bị

1. Cài đặt theo [LOCAL_SETUP.md](LOCAL_SETUP.md), mở `/health` và `/ready`.
2. Muốn demo Tra cứu v3: đặt `HUS_PIPELINE=v3` rồi khởi động lại. Cần lập chỉ mục theo [quickstart](HUS_LOOKUP_QUICKSTART.md). Cần khóa AI để có câu trả lời của AI.
3. Chuẩn bị một tài khoản quản trị. Không ghi mật khẩu vào tài liệu hay ảnh.

Cách chạy bằng chứng (từ thư mục gốc):

- `test_*.py`: `python -m pytest -q <tệp>`. Một số tệp cần PostgreSQL riêng cho test (xem [README](../README.md#kiểm-thử-và-bằng-chứng)).
- `check_*.py`: `python -B -m tests.frontend.<tên>`, cần Google Chrome (xem [hướng dẫn](../tests/frontend/README.md)).

## 3. Luồng chính

| # | Thao tác | Kết quả mong đợi | Bằng chứng |
| --- | --- | --- | --- |
| 1 | Đăng nhập ở biểu mẫu chung bằng tài khoản sinh viên | Vào Dashboard. Sai tài khoản thì báo lỗi, không lộ tài khoản thuộc loại nào | `tests/integrations/test_unified_signin.py`, `tests/frontend/test_single_signin_form.py` |
| 2 | Mở "Hồ sơ của tôi", cập nhật bảng điểm từ VNU | Hồ sơ và bảng điểm nguồn hiện đúng tài khoản. Cập nhật lỗi thì bảng điểm đã lưu còn nguyên | `tests/integrations/test_portal_api.py`, `tests/integrations/test_portal_store.py`, `tests/integrations/test_daotao_parser.py` |
| 3 | Mở Dashboard, bấm vào một biểu đồ | Số liệu khớp bảng điểm; popup chi tiết mở và đóng được; chuông ở đầu trang mở ra có thông báo học vụ nếu đã công bố | `tests/frontend/check_charts.py`, `tests/frontend/check_analytics_drilldown.py`, `tests/frontend/test_student_announcements_ui.py` |
| 4 | Mở "Điều kiện học" | Môn chia theo trạng thái, có lý do; môn thiếu tiên quyết bị khóa; môn học cùng kỳ không thay được tiên quyết | `tests/eligibility/test_course_status.py`, `tests/recommendations/test_prerequisite_term_rule.py`, `tests/frontend/check_course_status.py` |
| 5 | Mở "Gợi ý kỳ tới", trả lời các câu hỏi (môn đang học, ưu tiên, tín chỉ...) | Hiện danh sách môn kèm lý do, không vượt số tín chỉ đã chọn | `tests/frontend/check_recommendation_chat.py`, `tests/frontend/check_chat_questions.py`, `tests/frontend/check_chat_credits.py`, `tests/api/test_recommendation_chat.py` |
| 6 | Đổi một môn, bỏ một môn, hoàn tác; hỏi "sao không có môn X" | Danh sách đổi đúng, hoàn tác được, câu giải thích lấy từ dữ liệu | `tests/frontend/check_recommendation_chat.py`, `tests/recommendations/test_alternatives.py`, `tests/recommendations/test_chat_interpreter.py` |
| 7 | Mở lộ trình các kỳ sau | Lộ trình hiện sau danh sách. Chưa xếp hết thì nói còn thiếu gì. Đây là ước tính, không phải lịch mở lớp | `tests/frontend/check_chat_roadmap.py`, `tests/api/test_recommendation_roadmap.py`, `tests/recommendations/test_roadmap.py` |
| 8 | Bấm "Lưu phương án", tải lại trang | Phương án được lưu một lần; cuộc trò chuyện tiếp tục, không hỏi lại | `tests/integrations/test_semester_plans_api.py`, `tests/integrations/test_recommendation_chat_store.py`, `tests/frontend/check_recommendation_chat.py` |
| 9 | Mở "Tra cứu thông tin", hỏi số tín chỉ, tiên quyết, nội dung một môn | Câu trả lời có nguồn mở được; phần do AI viết có nhãn; số liệu sai của AI được thay bằng dữ liệu | `tests/hus/test_v3_workflow.py`, `tests/hus/test_v3_reply.py`, `tests/hus/test_citations.py` |
| 10 | Đăng xuất, đăng nhập quản trị ở cùng biểu mẫu | Vào trang quản trị; tài khoản dùng mật khẩu tạm phải đổi mật khẩu trước | `tests/frontend/test_single_signin_form.py`, `tests/integrations/test_system_auth.py` |
| 11 | Tab "Tài khoản": tạo quản trị viên mới, xem chi tiết một tài khoản | Mật khẩu tạm hiện một lần; thấy nhật ký hoạt động, không thấy nội dung hỏi đáp hay bảng điểm | `tests/integrations/test_system_auth.py`, `tests/services/test_account_activity.py`, `tests/frontend/check_admin_users.py` |
| 12 | Tab "Nhật ký kiểm toán" và "Thông báo": công bố một thông báo | Thao tác được ghi nhật ký; sinh viên thấy thông báo ở Dashboard | `tests/api/test_admin_audit_log_api.py`, `tests/api/test_admin_announcements_api.py` |
| 13 | Tab "Tổng quan": tắt rồi bật một module | Chỉ module đó ngừng, phần khác vẫn chạy; thay đổi được ghi nhật ký | `tests/api/test_module_switches.py` |

## 4. Ca lỗi

| Ca | Cách tạo | Kết quả mong đợi | Bằng chứng |
| --- | --- | --- | --- |
| Thiếu nguồn bảng điểm | Tài khoản chưa lấy được bảng điểm đầy đủ (dùng fixture) | Không đưa gợi ý cá nhân, không coi là bảng điểm rỗng; trang nói cần kiểm tra gì | `tests/integrations/test_academic_api.py`, `tests/integrations/test_academic_context.py`, `tests/frontend/check_recommendation_chat.py` (`data_states`) |
| Đăng xuất, hết phiên, đổi tài khoản | Đăng xuất rồi bấm quay lại; đăng nhập người khác | API từ chối; dữ liệu người trước bị xóa khỏi màn hình | `tests/integrations/test_portal_api.py`, `tests/integrations/test_vnu_signin.py`, `tests/frontend/check_portal_session.py`, `tests/frontend/test_lookup_persistence.py`, `tests/frontend/check_recommendation_chat.py` (`session_expiry_clears_the_screen`, `account_change_leaves_nothing`) |
| Dịch vụ AI lỗi hoặc tắt (gợi ý) | Test giả lập lỗi; hoặc đặt `RECOMMENDATION_LLM_ENABLED=false` | Nút bấm và câu lệnh rõ ràng vẫn chạy; câu không hiểu thì hỏi lại; dùng lời soạn sẵn, không lỗi 5xx | `tests/api/test_recommendation_chat.py`, `tests/recommendations/test_chat_writer.py`, `tests/frontend/check_chat_reply.py` |
| Dịch vụ AI lỗi (Tra cứu v3) | Test giả lập model lỗi | Vẫn trả lời từ dữ liệu và đề cương; phần AI nếu có được ghi nhãn | `tests/hus/test_v3_workflow.py` |
| Câu trả lời thiếu nguồn | Hỏi điều tài liệu không có; test cho AI trích nguồn không tồn tại | Nói rõ chưa có thông tin; bỏ dấu trích dẫn không có nguồn; không tự bịa | `tests/hus/test_v3_workflow.py` (`test_marker_without_a_source_is_removed`), `tests/hus/test_v3_absent_claims.py` |
| Module bị tắt | Quản trị viên tắt `recommendation`, `lookup` hoặc `vnu_portal` | API trả 503 `<module>_disabled`; phần khác vẫn chạy. `vnu_portal` tắt thì giữ bảng điểm đã lưu | `tests/api/test_module_switches.py` |

Khi một module bị tắt, đăng nhập VNU, trang gợi ý và Tra cứu đều nói rõ là đang tạm tắt hoặc tạm dừng, không báo lỗi mạng (`tests/frontend/check_recommendation_chat.py`, `switched_off_module_is_named`).

## 5. Chưa được bằng chứng tự động bao phủ

- Đăng nhập VNU thật và độ đầy đủ của bảng điểm thật.
- Chất lượng câu trả lời của model AI thật (test dùng model giả).
- Tính đúng học vụ của chương trình: xác nhận hiện có là của người dùng dự án, không phải của trường.

## 6. Ghi kết quả

| Ngày | Commit | Người chạy | Dữ liệu (giả/thật) | Bước đạt | Bước lỗi |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |
