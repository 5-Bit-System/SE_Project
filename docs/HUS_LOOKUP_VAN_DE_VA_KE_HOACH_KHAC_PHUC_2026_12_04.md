# Tra cứu thông tin HUS — Vấn đề hiện tại và kế hoạch khắc phục

**Ngày đánh giá:** 04/12/2026. **Phạm vi:** phiên bản làm việc của nhánh `feat/hus-lookup-paraphrase-pipeline-20261203`, gồm cả thay đổi cục bộ tại thời điểm review.

Codex và ba reviewer Gemini đã rà soát luồng từ giao diện tra cứu đến API, dữ liệu và lịch sử hội thoại. Trong báo cáo này, F1 là thông tin ngành, F2 là dữ kiện chương trình và học phần, F3 là nội dung tham khảo về học phần. Ưu tiên cao nhất là ngăn một câu trả lời mang đúng hình thức trích dẫn nhưng sai phiên bản, sai môn hoặc vượt quá nội dung nguồn.

## 1. Bằng chứng từ lượt review

- Trong 138 ca kiểm thử có trọng điểm, **132 ca đạt, 6 ca thất bại**. Cả 6 thất bại đều tái hiện khi chạy riêng nhóm câu hỏi gộp tín chỉ và tiên quyết. Bốn ca lệch cấu trúc dữ kiện, một ca bỏ qua trường thông tin người gọi đã chọn và một ca hỏng khi bật diễn đạt AI.
- Với 40 câu mẫu ngành Toán học, luồng Workspace trả lời 33/35 câu trong phạm vi, yêu cầu làm rõ 2 câu và từ chối cả 5 câu ngoài phạm vi. Đây là số đếm trạng thái trả lời trên một bộ mẫu của một ngành. Độ chính xác học vụ của từng câu cần được đánh giá riêng. [Bộ câu hỏi mẫu](../tools/hus_paraphrase_probe.py)
- Các kiểm tra về nội dung AI dùng đầu ra mô phỏng để xác định máy chủ chấp nhận điều gì. Các kiểm tra trình duyệt dùng phiên giả lập để kiểm soát thứ tự phản hồi. Hai phương pháp này tái hiện được lỗi nhưng chưa đo tần suất xuất hiện trong sử dụng thực tế.

## 2. Những vấn đề hiện có

| Vấn đề | Bằng chứng và ảnh hưởng |
|---|---|
| **1. Phạm vi nguồn và nội dung trích dẫn** | **Đã tái hiện.** Yêu cầu F3 cho MAT3533, ngành Khoa học dữ liệu, phiên bản `QD3565-2023` được nhánh AI chấp nhận với dữ liệu `QD3569-2023`. Trong một phép thử riêng, một nhận định về đánh giá học phần không có trong đoạn nguồn vẫn nhận trạng thái `answered` kèm trích dẫn. **Gemini phát hiện khi đọc mã** rằng F1 có thể mở rộng tìm kiếm khi bộ lọc PDF/DOCX không khớp nguồn nào. Sinh viên có thể dùng thông tin của tài liệu khác với tài liệu mình hỏi. [Chọn nguồn](../app/hus/grounded_context.py) · [Kiểm tra đầu ra](../app/hus/llm/grounded_rag.py) |
| **2. Câu hỏi gộp tín chỉ và tiên quyết** | **Đã tái hiện qua API.** Hỏi “MAT3533 có bao nhiêu tín chỉ và tiên quyết là gì?” ở chế độ `legacy` với diễn đạt AI bật trả HTTP 503 trước khi gọi nhà cung cấp. Backend ghi hai giá trị ở cấp ngoài của `facts`, còn bộ đọc yêu cầu cả hai nằm trong `facts.value`. Ngoài ra, yêu cầu đã chọn riêng `field=credits` vẫn có thể nhận cả hai trường. Gemini cũng chỉ ra nhánh gộp có thể bỏ qua điều kiện phủ định trong câu hỏi. [Tạo dữ kiện](../app/hus/answering.py) · [Đọc dữ kiện](../app/hus/llm/evidence.py) |
| **3. Mất hoặc giữ nhầm môn ở câu hỏi nối tiếp** | **Đã tái hiện.** Sau khi xác định MAT3533, hỏi “Môn này có bao nhiêu tín chỉ?” trong chế độ `grounded_rag` với diễn đạt AI tắt khiến API hỏi lại mã môn dù giao diện đã gửi ngữ cảnh. **Gemini phát hiện khi đọc mã** rằng chế độ `legacy` và thao tác mở lại phiên còn có thể khôi phục mã cũ sau khi đã chuyển sang hỏi về ngành, hoặc lấy mã đầu tiên trong câu trả lời liệt kê nhiều môn. [API hội thoại](../app/hus/router.py) · [Ngữ cảnh trên giao diện](../app/static/hus-lookup.js) |
| **4. Lịch sử hội thoại lệch với thao tác của người dùng** | **Đã tái hiện trên trình duyệt.** Khi người dùng chọn phiên B và gửi ngay lúc B còn tải, câu hỏi được lưu vào phiên A. Khi máy chủ trả HTTP 500 cho yêu cầu xóa, giao diện vẫn báo đã xóa. **Gemini phát hiện khi đọc mã** rằng lượt ghi đến muộn có thể tạo lại phiên vừa xóa, và một số đường xử lý 404 khi mở phiên có thể để ô nhập bị khóa. [Quản lý phiên trên giao diện](../app/static/hus-lookup.js) · [Ghi lịch sử](../app/hus/chat_history_repository.py) |
| **5. Câu tiếng Việt hợp lệ bị định tuyến sai** | **Đã tái hiện.** “Thị giác máy tính có bao nhiêu tín chỉ?” bị coi là hỏi nhiều loại thông tin vì “thị” trong tên môn được xử lý như “thi”. “Tên tiếng Anh của MAT3533 là gì?” nhận kết quả chưa có thông tin. Câu “Chương trình đào tạo Toán học được chia thành các nhóm học phần nào?” chuyển từ yêu cầu liệt kê nhóm sang yêu cầu quy định của một nhóm và đòi mã nhóm. Dữ liệu có sẵn nhưng người học phải đoán cách diễn đạt khác. [Quy tắc Workspace](../app/hus/workspace_answering.py) · [Định tuyến chương trình](../app/hus/question_routing.py) |

## 3. Kế hoạch giải quyết và tiêu chí nghiệm thu

### Đợt 1 — Ràng buộc nguồn và sửa lỗi HTTP 503

1. Giữ riêng phiên bản quyết định đào tạo của F2/F3 và ấn bản tài liệu của F1. Chỉ suy ra phiên bản mặc định khi người gọi bỏ trống. Dùng cùng điều kiện lọc khi tìm nguồn và khi kiểm tra trích dẫn cuối cùng. Nếu người dùng chỉ rõ phiên bản, môn, trường dữ kiện hoặc định dạng tài liệu mà nguồn không đáp ứng, trả thông báo nêu rõ phần chưa tìm thấy.
2. Với F2, dựng tín chỉ và tiên quyết trực tiếp từ dòng dữ liệu chương trình. Với F1/F3, yêu cầu mỗi nhận định học vụ dựa vào đoạn nguồn cụ thể. Khi chưa xác nhận được phần diễn đạt của AI, trả đoạn trích phù hợp hoặc yêu cầu làm rõ. Riêng các nhận định về thi, đánh giá và tiên quyết phải có nguồn nói trực tiếp về nội dung đó.
3. Thống nhất cấu trúc dữ kiện gộp giữa API và bộ diễn đạt, đối chiếu các nơi đang đọc cấu trúc cũ trước khi thay đổi. Gộp hai nhánh kiểm tra trùng nhau. Kiểm tra trường đã chọn, phủ định và điều kiện của người hỏi trước khi chọn câu trả lời gộp.

**Nghiệm thu.** Tái chạy ví dụ sai phiên bản và ví dụ nhận định không có trong nguồn. Cả hai phải từ chối phần sai và vẫn trả lời được ca đối chứng có nguồn đúng. Bổ sung ca yêu cầu PDF khi chỉ có bản web. Chạy lại 6 ca đỏ và kiểm tra cùng câu hỏi MAT3533 qua `/hus/chat` với tùy chọn AI bật và tắt. [Kiểm thử F2 hiện có](../tests/hus/test_workspace_f2_pair.py)

### Đợt 2 — Giữ đúng môn và đúng phiên qua nhiều lượt

1. Xác thực ngữ cảnh môn ở API trước khi chọn nhánh AI, tra cứu trực tiếp hoặc trả lời dự phòng. Ưu tiên mã môn được nêu trong câu hỏi mới. Chỉ dùng môn của lượt trước khi câu hỏi thực sự tham chiếu lại môn đó.
2. Lưu môn đã xác nhận hoặc dấu xóa ngữ cảnh cùng lượt trả lời. Khi người dùng chuyển sang hỏi về ngành, chương trình hoặc nhiều môn, xóa môn đang được tham chiếu. Với lịch sử cũ thiếu dữ kiện để xác định duy nhất một môn, yêu cầu người dùng chọn lại.
3. Gắn mỗi lượt gửi với tài khoản, ngành và ID phiên ngay từ đầu. Trong lúc tải phiên khác, khóa thao tác gửi cho đến khi phiên đích sẵn sàng. Khi tải lỗi, khôi phục điều khiển. Tuần tự hóa thao tác ghi và xóa của cùng phiên, chỉ xác nhận xóa sau khi máy chủ báo thành công.

**Nghiệm thu.** Kiểm tra chuỗi “MAT3533 → môn này → thông tin ngành → môn này” khi bật AI, tắt AI, gặp lỗi nhà cung cấp và sau khi tải lại trang. Trên trình duyệt, chủ động làm chậm yêu cầu mở phiên B, trả 404 khi mở, trả 500 khi xóa và cho một lượt ghi đến sau thao tác xóa. Kiểm tra cả thông báo trên màn hình lẫn dữ liệu đọc lại từ máy chủ. [Kiểm thử hội thoại nối tiếp](../tests/frontend/test_follow_up_ui.py) · [Kiểm thử lịch sử](../tests/frontend/test_lookup_persistence.py)

### Đợt 3 — Thống nhất định tuyến tiếng Việt

Dùng chung quy tắc nhận diện tên môn và loại thông tin giữa Workspace và bộ trả lời cơ sở. Xác định tên môn trong đúng ngành trước khi dò từ khóa như “thi”. Phân biệt câu hỏi liệt kê **các nhóm của chương trình** với câu hỏi về **quy định của một nhóm cụ thể**.

**Nghiệm thu.** Bổ sung các câu đã tái hiện về “Thị giác máy tính”, tên tiếng Anh của MAT3533 và danh sách nhóm. Dùng câu đối chứng như “Thị giác máy tính thi thế nào?” để bảo đảm hệ thống vẫn nhận ra ý hỏi đánh giá thật. Chạy lại bộ 40 câu và kiểm tra mã môn, trường trả lời, nguồn dẫn cùng với trạng thái. Các câu ngoài phạm vi phải tiếp tục được từ chối.

**Thứ tự triển khai đề xuất.** Bắt đầu từ đợt 1 vì đã có ca tái hiện ổn định qua API và tác động trực tiếp đến độ tin cậy học vụ. Tiếp đến là đợt 2 vì một câu trả lời đúng dữ kiện vẫn có thể thuộc nhầm môn hoặc nhầm phiên. Đợt 3 mở rộng số cách hỏi mà sinh viên có thể dùng trên luồng đã được kiểm chứng.
