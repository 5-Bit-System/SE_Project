/* UI copy only. Source course names, personal input and chat replies are preserved. */
(() => {
  const en = {
    // Sign-in page, elective groups and graduation options (the English names match app/curriculum_names.py).
    "Tính năng": "Features",
    "Bảng điểm & GPA": "Transcript & GPA",
    "Thống kê theo từng học kỳ": "Figures for each semester",
    "Điều kiện tiên quyết": "Prerequisites",
    "Lọc môn đủ điều kiện học tiếp": "Filter the courses you can take next",
    "CTĐT": "CURRICULUM",
    "Gợi ý & Trợ lý HUS": "Suggestions & HUS assistant",
    "Xếp hạng môn và giải thích nguồn": "Ranked courses with their sources",
    "4 ngành HUS": "4 HUS majors",
    "Đóng bảng điểm": "Close transcript",
    "Bảng điểm theo lựa chọn": "Transcript for the selection",
    "Tóm tắt số liệu bảng điểm": "Transcript summary",
    "Đóng thông báo": "Close announcement",
    "Ngoại ngữ B1": "Foreign language (B1)",
    "Ngoại ngữ B1: chọn một trong bảy": "Foreign language (B1): choose one of seven",
    "Kiến thức theo lĩnh vực": "Knowledge of the field",
    "Kỹ năng phần mềm": "Software skills",
    "Kĩ năng phần mềm": "Software skills",
    "Thống kê và Khai phá dữ liệu": "Statistics and data mining",
    "Ứng dụng Khoa học dữ liệu": "Data science applications",
    "Tự chọn về kỹ năng phần mềm": "Electives in software skills",
    "Tự chọn về kĩ năng phần mềm": "Electives in software skills",
    "Tự chọn về Khoa học máy tính": "Electives in computer science",
    "Tự chọn về Thống kê và Khai phá dữ liệu": "Electives in statistics and data mining",
    "Tự chọn về ứng dụng Khoa học dữ liệu": "Electives in data science applications",
    "Tự chọn về trí tuệ nhân tạo và phát triển phần mềm": "Electives in artificial intelligence and software development",
    "Nhóm ngành tự chọn; chọn 1 trong 4 học phần lập trình": "Major-group electives: choose one of four programming courses",
    "Định hướng Toán lý thuyết": "Theoretical mathematics track",
    "Định hướng Toán ứng dụng": "Applied mathematics track",
    "Định hướng Cơ học": "Mechanics track",
    "Học phần tự chọn định hướng Tin học": "Electives for the informatics track",
    "Các học phần chuyên sâu và bổ trợ định hướng Tính toán khoa học": "Advanced and supporting courses for the scientific computing track",
    "Khóa luận tốt nghiệp": "Graduation thesis",
    "Các học phần thay thế khóa luận": "Courses replacing the thesis",
    "Hai học phần thay thế khóa luận": "Two courses replacing the thesis",
    "Hai học phần thay thế khóa luận định hướng Toán": "Two courses replacing the thesis (mathematics tracks)",
    "Hai học phần thay thế khóa luận định hướng Cơ học": "Two courses replacing the thesis (mechanics track)",
    "Hỏi đáp chương trình & môn học": "Programme & course Q&A",
    "ⓘ Dữ liệu trích xuất từ QĐ ban hành CTĐT ĐHKHTN (QĐ 3565, 3567, 3568, 3569). Đối chiếu PDF gốc trong phần dẫn chứng.": "ⓘ Data extracted from the HUS curriculum decisions (QĐ 3565, 3567, 3568, 3569). Check the original PDF in the sources.",
    "Ngành đang tra cứu": "Programme being looked up",
    // Official English names, as printed in the programme decisions.
    "Khoa học máy tính và thông tin": "Computer and Information Science",
    "Khoa học dữ liệu": "Data Science",
    "Toán học": "Mathematics",
    "Toán tin": "Mathematics and Computer Science",
    "Phiên bản dữ liệu": "Data version",
    "Đang tải danh sách ngành…": "Loading programmes…",
    "Đang tải…": "Loading…",
    "Hội thoại tra cứu": "Lookup conversation",
    "Câu hỏi của bạn": "Your question",
    "Gửi câu hỏi": "Send question",
    "Đang trả lời": "Answering",
    "Đang kiểm tra dữ liệu HUS…": "Checking HUS data…",
    "Hỗ trợ tra cứu mã môn, tên môn viết tắt (GT1, ĐSTT, CSDL, TTNT…), tín chỉ, tiên quyết và tài liệu PDF quyết định gốc.": "Look up course codes, abbreviated course names (GT1, ĐSTT, CSDL, TTNT…), credits, prerequisites and the original decision PDFs.",
    "Chưa có đoạn chat": "No chats yet",
    "Xóa đoạn chat": "Delete chat",
    "Xóa đoạn chat này?": "Delete this chat?",
    "Xóa": "Delete",
    "Giữ lại": "Keep",
    "Đang xóa…": "Deleting…",
    "Không xóa được đoạn chat. Bạn thử lại sau.": "Could not delete the chat. Please try again later.",
    "Không tải được lịch sử.": "Could not load history.",
    "Chưa có dữ liệu": "No data yet",
    "Vui lòng đăng nhập để sử dụng trợ lý tra cứu HUS.": "Please sign in to use the HUS lookup assistant.",
    "Vui lòng đăng nhập lại để sử dụng trợ lý tra cứu HUS.": "Please sign in again to use the HUS lookup assistant.",
    "Đang tìm thông tin trong dữ liệu của ngành đã chọn…": "Searching the data of the selected programme…",
    "Đã phản hồi hội thoại.": "Replied.",
    "Cần làm rõ câu hỏi; xem hướng dẫn trong phản hồi.": "Your question needs clarifying; see the reply.",
    "Trợ lý đang bận. Bạn gửi lại câu hỏi sau ít phút.": "The assistant is busy. Please send your question again in a few minutes.",
    "Chưa có thông tin đủ căn cứ trong phạm vi đã chọn.": "Not enough grounded information in the selected scope.",
    "Đã đối chiếu nguồn. Điều kiện tiên quyết vẫn chưa rõ.": "Sources checked. The prerequisite is still unclear.",
    "Đã trả lời từng ý; xem ghi chú nguồn trong mỗi phần.": "Each part was answered; see the source notes in each.",
    "AI trả lời bằng kiến thức chung, chưa có trong dữ liệu tra cứu.": "Answered from AI general knowledge, not from the lookup data.",
    "Đã trả lời theo đề cương, tài liệu của Khoa.": "Answered from Faculty syllabi and documents.",
    "Kiến thức tham khảo từ AI.": "AI reference knowledge.",
    "Đã trả lời theo bảng chương trình đào tạo của ngành đã chọn.": "Answered from the curriculum table of the selected programme.",
    "Trợ lý AI HUS đã trả lời dựa trên nguồn đã kiểm chứng.": "The HUS AI assistant answered from verified sources.",
    "Đã trả lời theo phạm vi dữ liệu đã chọn.": "Answered within the selected data scope.",
    "Tra cứu HUS đang tạm dừng. Các chức năng khác vẫn dùng bình thường. Vui lòng thử lại sau.": "HUS lookup is paused. Other features work as usual. Please try again later.",
    "Tra cứu HUS đang tạm dừng. Các chức năng khác vẫn dùng bình thường. Vui lòng tải lại trang sau ít phút.": "HUS lookup is paused. Other features work as usual. Please reload in a few minutes.",
    "Không nhận được câu trả lời. Bạn có thể nhập và gửi lại câu hỏi.": "No answer received. You can type and send the question again.",
    "Không tải được cấu hình dữ liệu HUS. Kiểm tra máy chủ rồi tải lại trang.": "Could not load the HUS data configuration. Check the server and reload.",
    "Dữ liệu chưa sẵn sàng": "Data not ready",
    "Không tải được": "Could not load",
    "Bạn": "You",
    "Dẫn chứng": "Sources",
    "kiến thức AI": "AI knowledge",
    "Nguồn dữ liệu": "Data source",
    "TỆP": "FILE",
    "NGUỒN": "SOURCE",
    "Nội dung tham khảo do AI sinh; không phải nguồn chính thức.": "AI-generated reference content; not an official source.",
    "Chưa có liên kết nguồn khả dụng.": "No source link available.",
    "Trang chương trình trên website Khoa": "Programme page on the Faculty website",
    "đã kiểm duyệt": "reviewed",
    "đã kiểm duyệt nội dung": "content reviewed",
    "đã kiểm duyệt bản văn bản": "text version reviewed",
    "chưa xác minh": "not verified",
    "tài liệu chính thức của Khoa": "official Faculty document",
    "Hồ sơ VNU": "VNU profile",
    "Chương trình tham khảo": "Reference program",
    "Bảng điểm được lấy từ VNU và lưu theo tài khoản của bạn.": "Your transcript is retrieved from VNU and saved under your account.",
    "Đăng nhập VNU để xem hồ sơ và bảng điểm qua từng học kỳ.": "Sign in with VNU to view your profile and transcript by semester.",
    "Hồ sơ và bảng điểm VNU được lưu theo tài khoản. Bạn có thể cập nhật hoặc xóa trong Hồ sơ của tôi.": "Your VNU profile and transcript are saved under your account. Update or delete them in My profile.",
    "Xem bảng điểm VNU": "View VNU transcript",
    "Lập kế hoạch GPA": "Plan your GPA",
    "Mở tệp bảng điểm": "Open transcript file",
    "Bản xem trước từ tệp. Điểm được giữ nguyên theo nguồn; chưa áp dụng vào tiến độ hoặc gợi ý môn. Dữ liệu chỉ ở trong phiên này.": "File preview. Source grades are preserved and have not been applied to progress or recommendations. Data stays in this session.",
    "Chưa có bảng điểm nhập tay. Tạo học kỳ rồi thêm môn, hoặc mở tệp bảng điểm của bạn.": "No manual transcript. Create a semester and add courses, or open your transcript file.",
    "Không gian học tập": "Study workspace",
    "Thống kê bảng điểm VNU": "VNU transcript statistics",
    "Năm học": "Academic year",
    "Điểm qua từng học kỳ": "Grades across semesters",
    "Hệ 10": "10-point scale",
    "Hệ 4": "4-point scale",
    "Trung bình gia quyền theo tín chỉ của các lượt có điểm hệ 10 và tín chỉ hợp lệ; không phải GPA tích lũy chính thức.": "Credit-weighted mean of attempts with valid 10-point grades and credits; not the official cumulative GPA.",
    "Trung bình gia quyền theo tín chỉ của các lượt có điểm hệ 4 và tín chỉ hợp lệ; không phải GPA tích lũy chính thức.": "Credit-weighted mean of attempts with valid 4-point grades and credits; not the official cumulative GPA.",
    "Phân bố điểm chữ": "Letter grade distribution",
    "Theo lượt học": "By attempt",
    "Giữ nguyên ký hiệu điểm từ nguồn, kể cả trạng thái chưa có điểm.": "Original grade labels are preserved, including missing grades.",
    "Tín chỉ theo học kỳ": "Credits by semester",
    "Tổng tín chỉ ghi trên các lượt học, có thể gồm học lại; không phải tín chỉ tích lũy.": "Credits on source attempts, including possible retakes; not earned credits.",
    "Xem số liệu và cách tính": "View data and calculation method",
    "Kế hoạch học tập từ dữ liệu nhập tay": "Study plan from manual data",
    "Chỉ số và điều kiện học dưới đây dùng dữ liệu nhập tay của chương trình đang chọn.": "The following metrics and eligibility results use manually entered data for the selected program.",
    "Dashboard học tập": "Study dashboard",
    "Tổng quan học tập": "Your study overview",
    "Hồ sơ của tôi": "My profile",
    "Tài khoản và bảng điểm VNU": "Account and VNU transcript",
    "Lập kế hoạch GPA": "GPA planner",
    "Dự tính GPA mục tiêu": "Plan your target GPA",
    "Nhập điểm": "Enter grades",
    "Dữ liệu cho kế hoạch": "Data for your study plan",
    "Dữ liệu nhập tay và hội thoại chỉ dùng trong phiên. Hồ sơ VNU được lưu riêng theo tài khoản.": "Manual data and chat stay in this session. Your VNU profile is saved separately under your account.",
    "Dữ liệu nhập tay chỉ giữ trong phiên. Hồ sơ VNU được quản lý riêng.": "Manual data stays in this session. Your VNU profile is managed separately.",
    "Ghi nhận học phần": "Record courses",
    "Các chỉ số kế hoạch sử dụng dữ liệu nhập tay của chương trình đang chọn.": "Planning metrics use manually entered data for your selected program.",
    "Xem hồ sơ VNU": "View VNU profile",
    "Hành trình tích lũy": "Your credit journey",
    "Dữ liệu nhập tay": "Manual data",
    "Đang tải chương trình…": "Loading program…",
    "Tín chỉ đã ghi nhận": "Recorded credits",
    "Đối chiếu với tổng tín chỉ chương trình; chưa phải kết luận đủ điều kiện tốt nghiệp.": "Compared with the program credit total; this does not establish graduation eligibility.",
    "Xem và cập nhật bảng điểm nhập tay": "View and edit manual transcript",
    "Có thể học tiếp": "Courses you can take next",
    "Xem tất cả": "View all",
    "Theo điều kiện tiên quyết của chương trình đang chọn.": "Based on prerequisites in your selected program.",
    "Lên kế hoạch kỳ tới": "Plan next semester",
    "Hồ sơ của bạn, có một nơi riêng.": "A dedicated place for your profile.",
    "Xem bảng điểm gốc từ VNU, kiểm tra lần cập nhật và quản lý dữ liệu đã lưu.": "View your original VNU transcript, check its update time and manage saved data.",
    "Mở hồ sơ của tôi": "Open my profile",
    "Sổ học tập": "Study workspace",
    "Sổ học tập | Kế hoạch học tập cá nhân": "Study workspace | Personal study plan",
    "Đi tới nội dung chính": "Skip to main content",
    "Ngôn ngữ": "Language",
    "Chương trình của bạn": "Your program",
    "Dữ liệu minh họa": "Demo data",
    "Không dùng profile demo": "No demo profile",
    "Giao diện": "Appearance",
    "Giao diện sáng": "Light appearance",
    "Giao diện tối": "Dark appearance",
    "Sáng": "Light",
    "Tối": "Dark",
    "Đang tải dữ liệu CTĐT...": "Loading curriculum…",
    "Bảng điểm chỉ giữ trong phiên. Đổi ngành sẽ xóa dữ liệu đã nhập.": "Your transcript stays in this session. Switching programs clears entered data.",
    "Lộ trình của bạn": "Your study journey",
    "Các bước lập kế hoạch học tập": "Study planning steps",
    "Bảng điểm": "Transcript",
    "Ghi lại những gì đã học": "Record completed courses",
    "Điều kiện học": "Eligibility",
    "Xem môn có thể học tiếp": "See available next steps",
    "Gợi ý kỳ tới": "Next semester",
    "Chọn môn theo mục tiêu": "Choose courses for your goals",
    "Tra cứu thông tin": "Information lookup",
    "Hỏi đáp học vụ HUS": "HUS academic Q&A",
    "Danh mục câu hỏi gợi ý": "Suggested questions",
    "Câu hỏi gợi ý": "Suggested questions",
    "Trợ lý HUS": "HUS Assistant",
    "Nhắn tin cho Trợ lý HUS": "Message HUS Assistant",
    "Hỏi đáp HUS": "HUS Q&A",
    "Trợ lý AI HUS": "HUS AI assistant",
    "Chào bạn! Mình là trợ lý Hỏi đáp HUS. Mình giúp bạn tra cứu thông tin về ngành học, chương trình đào tạo và học phần.": "Hi! I'm the HUS Q&A assistant. I can help you look up information about majors, curricula, and courses.",
    "Tìm hiểu ngành học.": "Explore a major.",
    "Bạn có thể hỏi về mục tiêu đào tạo, chuẩn đầu ra và định hướng nghề nghiệp. Chẳng hạn, “Sinh viên ngành này có thể làm công việc gì sau khi tốt nghiệp?”": "Ask about program goals, learning outcomes, and career paths. For example, “What kinds of jobs can graduates of this major pursue?”",
    "Xem khung chương trình.": "Review the curriculum.",
    "Mình có thể tra tổng số tín chỉ, các nhóm kiến thức và danh mục học phần. Bạn có thể hỏi “Chương trình gồm những nhóm kiến thức nào?”": "I can look up the total credits, curriculum groups, and course catalog. Try asking, “What groups of courses are included in the curriculum?”",
    "Tra thông tin học phần.": "Look up a course.",
    "Hãy nhập mã hoặc tên đầy đủ của môn để hỏi về số tín chỉ và môn tiên quyết. Ví dụ, “MAT3507 có môn tiên quyết nào?”": "Enter the course code or full name to ask about credits and prerequisites. For example, “What are the prerequisites for MAT3507?”",
    "Tìm hiểu nội dung môn học.": "Explore course content.",
    "Bạn có thể hỏi môn học gồm những chủ đề nào và sẽ học được gì. Nội dung AI tham khảo được đánh dấu riêng trong câu trả lời.": "Ask what topics a course covers and what you will learn. AI-generated reference material is labeled in the answer.",
    "Trước khi hỏi, hãy chọn ngành ở phía trên và xem phiên bản chương trình hiển thị bên cạnh. Khi câu trả lời có dẫn chứng, bạn có thể mở nguồn ở cuối tin nhắn để đối chiếu.": "Before asking, choose a major above and check the curriculum version next to it. When an answer includes citations, open the sources at the end of the message to check the details.",
    "Lịch sử": "History",
    "Lịch sử phiên chat": "Chat history",
    "Đóng lịch sử phiên chat": "Close chat history",
    "Đóng câu hỏi gợi ý": "Close suggested questions",
    "+ Đoạn chat mới": "+ New chat",
    "Bắt đầu đoạn chat mới": "Start a new chat",
    "Đoạn chat mới": "New chat",
    "Chưa có phiên nào": "No sessions yet",
    "Xóa tất cả": "Clear all",
    "Xác nhận xóa?": "Confirm clear?",
    "Chưa có đoạn chat nào được lưu cho ngành này. Gửi câu hỏi để bắt đầu phiên mới.": "No saved chats for this major yet. Send a question to start a new session.",
    "Tìm câu hỏi, mã môn…": "Search questions, course code…",
    "Tải lại danh mục": "Reload catalog",
    "Một kế hoạch phù hợp bắt đầu từ bảng điểm của bạn.": "A useful plan starts with your transcript.",
    "Nhập môn đã đạt, kiểm tra điều kiện rồi khám phá những lựa chọn tiếp theo.": "Enter completed courses, check prerequisites and explore your next options.",
    "Đồng hành qua từng học kỳ": "With you through every semester",
    "Kế hoạch học tập cá nhân": "Your personal study plan",
    "Từng học kỳ, một bước tiến.": "A step forward, every semester.",
    "Theo dõi kết quả đã học và chuẩn bị những lựa chọn cho kỳ tiếp theo.": "Track your results and prepare your choices for next semester.",
    "Dữ liệu điều kiện học có thể thay đổi; kết quả là thông tin tham khảo. Hãy xác nhận lịch mở lớp với nhà trường.": "Eligibility requirements may change; results are for reference. Confirm current course offerings with your university.",
    "Môn đã hoàn thành": "Completed courses",
    "Điểm ≥ 5.0": "Grade ≥ 5.0",
    "Tín chỉ tích lũy": "Earned credits",
    "GPA hệ 4": "GPA (4-point scale)",
    "Quy đổi từ điểm hệ 10": "Converted from 10-point grades",
    "Môn đủ điều kiện": "Eligible courses",
    "Theo dữ liệu chương trình": "Based on curriculum data",
    "Bảng điểm của bạn": "Your transcript",
    "Kết quả theo học kỳ và năm học, sắp xếp từ mới nhất về trước.": "Results by semester and academic year, newest first.",
    "Mở bảng điểm mẫu": "Open sample transcript",
    "Về bảng điểm nhập tay": "Back to manual transcript",
    "Mẫu năm 1": "Year 1 sample",
    "Mẫu năm 2": "Year 2 sample",
    "Mẫu năm 3": "Year 3 sample",
    "Xóa bảng điểm": "Clear transcript",
    "Học kỳ đang nhập": "Current semester",
    "Chưa xếp học kỳ": "Unassigned semester",
    "Chưa xếp": "Unassigned",
    "Thêm học kỳ / năm học": "Add semester / academic year",
    "Năm bắt đầu": "Start year",
    "Học kỳ": "Semester",
    "Hè": "Summer",
    "Thêm học kỳ": "Add semester",
    "Thêm học phần vào bảng điểm": "Add courses to your transcript",
    "Chọn từ chương trình của bạn": "Choose from your curriculum",
    "Tìm môn theo mã hoặc tên": "Search courses by code or name",
    "Tìm theo mã hoặc tên môn học…": "Search by course code or name…",
    "Lọc khối kiến thức": "Filter knowledge block",
    "Tất cả khối kiến thức": "All knowledge blocks",
    "Khối kiến thức chung": "General education",
    "Khối theo lĩnh vực": "Field knowledge",
    "Khối theo khối ngành": "Discipline knowledge",
    "Khối theo nhóm ngành": "Program group knowledge",
    "Khối kiến thức ngành": "Major knowledge",
    "Đang nạp danh sách học phần...": "Loading courses…",
    "Tên môn chưa có bản tiếng Anh được giữ nguyên theo nguồn.": "Course names without an English version are shown in their source language.",
    "Những môn bạn có thể học tiếp": "Courses you can take next",
    "Xem các môn đủ điều kiện và lý do những môn khác chưa thể học theo dữ liệu chương trình.": "See eligible courses and why other courses are currently blocked by curriculum rules.",
    "Môn Đủ điều kiện": "Eligible courses",
    "Môn Bị chặn": "Blocked courses",
    "Môn Đã học": "Completed courses",
    "Đủ điều kiện học": "Eligible to take",
    "Theo điều kiện đã ghi trong chương trình": "Based on recorded curriculum requirements",
    "Chưa đủ điều kiện": "Not yet eligible",
    "Chưa đủ điều kiện tiên quyết hoặc hạn mức": "Prerequisites or limits are not yet satisfied",
    "Bạn muốn học gì kỳ tới?": "What would you like to study next?",
    "Mục tiêu học tập & định hướng chuyên môn:": "Study goals and career interests:",
    "Ví dụ: Em muốn theo hướng AI Engineer, tập trung vào học máy và xử lý dữ liệu lớn...": "For example: I want to become an AI engineer, focusing on machine learning and big data…",
    "Tín chỉ tối đa kỳ này:": "Maximum credits this semester:",
    "Số môn đề xuất tối đa:": "Maximum recommended courses:",
    "What-if: điều chỉnh trọng số xếp hạng": "What-if: adjust ranking weights",
    "Giữ nguyên eligibility, chỉ xếp hạng lại các môn đủ điều kiện.": "Keep eligibility unchanged and rerank eligible courses.",
    "Chủ đề": "Topics",
    "Từ khóa mục tiêu": "Goal keywords",
    "Loại môn": "Course type",
    "Chạy what-if": "Run what-if",
    "Tìm môn phù hợp": "Find suitable courses",
    "Các lựa chọn dành cho bạn": "Your course options",
    "Xếp hạng bám sát mục tiêu cá nhân và giải thích minh bạch.": "Ranked for your goals, with clear explanations.",
    "Nhập bảng điểm, mô tả mục tiêu rồi chọn “Tìm môn phù hợp” để nhận gợi ý có giải thích.": "Enter your transcript and goals, then choose “Find suitable courses” to get explained recommendations.",
    "Tư vấn môn học": "Course advisor",
    "Mở khung tư vấn môn học": "Open course advisor",
    "Cùng bạn chọn môn học": "Helping you choose courses",
    "Phóng to / Thu nhỏ": "Maximize / Restore",
    "Phóng to": "Maximize",
    "Thu nhỏ": "Restore",
    "Thu gọn": "Minimize",
    "Đóng": "Close",
    "Phạm vi tư vấn:": "Advising scope:",
    "Định hướng môn học & CTĐT. Không xếp lịch học hoặc chấm điểm giảng viên.": "Courses and curriculum planning. No timetabling or lecturer ratings.",
    "Chọn hướng học cùng AI Advisor": "Explore study paths with AI Advisor",
    "Nhánh chuyên sâu": "Specialization",
    "Không chọn nhánh": "No specialization selected",
    "Hướng tốt nghiệp": "Graduation path",
    "Không chọn hướng": "No path selected",
    "AI Advisor sẽ dùng lựa chọn này để giải thích điều kiện và gợi ý môn học.": "AI Advisor uses these choices to explain requirements and suggest courses.",
    "Xin chào! Tôi là": "Hello! I am",
    "hỗ trợ học vụ cho bạn.": "here to help with your studies.",
    "Tôi có thể giúp bạn giải đáp định hướng nghề nghiệp, gợi ý môn học phù hợp theo từng track và giải thích lộ trình học tập dựa trên bảng điểm thực tế của bạn.": "I can help explore career interests, suggest courses for your specialization and explain study paths using your transcript.",
    "(Tôi chỉ tư vấn môn học & CTĐT; không xếp lịch học hay đánh giá giảng viên).": "(I advise on courses and curricula; I do not create timetables or rate lecturers.)",
    "🤖 Hướng AI": "🤖 AI track",
    "📊 Data Analyst": "📊 Data Analyst",
    "📚 Môn kỳ tới": "📚 Next semester",
    "🔒 Môn bị chặn": "🔒 Blocked courses",
    "Em muốn theo hướng Trí tuệ nhân tạo (AI), kỳ tới nên học những môn gì?": "I want to specialize in AI. Which courses should I take next semester?",
    "Em muốn làm Data Analyst, lộ trình học môn nào quan trọng nhất?": "I want to become a data analyst. Which courses matter most for this path?",
    "Kỳ tới em có đủ điều kiện học các môn chuyên ngành bắt buộc nào?": "Which required major courses am I eligible for next semester?",
    "Tại sao có môn của em đang bị chặn?": "Why are some of my courses blocked?",
    "Câu hỏi tư vấn môn học": "Question for the course advisor",
    "Hỏi AI Advisor về môn học, định hướng...": "Ask AI Advisor about courses and study paths…",
    "Gửi": "Send",
    "Sổ học tập · Gợi ý học phần có giải thích · Chương trình ĐHKHTN - ĐHQG Hà Nội, khóa 2022.": "Study workspace · Explained course recommendations · HUS, VNU Hanoi curriculum, cohort 2022.",
    "Bảng điểm và hội thoại chỉ dùng trong phiên hiện tại. Gợi ý không xác nhận môn sẽ mở lớp.": "Transcripts and chats are used only in this session. Recommendations do not confirm course offerings.",
    "STT": "No.",
    "Mã MH": "Course code",
    "Môn học": "Course",
    "Số TC": "Credits",
    "Tín chỉ": "Credits",
    "Điểm hệ 10": "Grade / 10",
    "Điểm / 10": "Grade / 10",
    "Điểm chữ": "Letter grade",
    "Điểm hệ 4": "Grade / 4",
    "Đã đạt": "Passed",
    "Học phần": "Course",
    "Thao tác": "Actions",
    "Thêm môn": "Add course",
    "Danh sách học phần để thêm": "Courses available to add",
    "Bảng điểm học kỳ": "Semester transcript",
    "Bảng điểm theo năm học và học kỳ, mới nhất trước": "Transcript by academic year and semester, newest first",
    "Bảng điểm từ nguồn, giữ nguyên điểm hệ 10, điểm chữ và điểm hệ 4": "Source transcript with original 10-point, letter and 4-point grades",
    "Bản xem trước từ tệp mẫu. Điểm được giữ nguyên theo nguồn; chưa áp dụng vào tiến độ hoặc gợi ý môn. Dữ liệu chỉ ở trong phiên này.": "Sample file preview. Source grades are preserved and have not been applied to progress or recommendations. Data stays in this session.",
    "Chưa có bảng điểm. Tạo học kỳ theo năm học thực tế rồi thêm môn, hoặc mở tệp bảng điểm mẫu.": "No transcript yet. Create an actual academic semester and add courses, or open a sample transcript file.",
    "Chưa có học phần. Thêm môn từ danh sách bên dưới để bắt đầu học kỳ này.": "No courses yet. Add courses from the list below to start this semester.",
    "Không còn học phần phù hợp với bộ lọc. Thử đổi từ khóa hoặc khối kiến thức.": "No courses match these filters. Try another keyword or knowledge block.",
    "Không thể kết nối tới máy chủ. Hãy kiểm tra backend rồi thử lại.": "Cannot connect to the server. Check the connection and try again.",
    "API trả về dữ liệu không hợp lệ.": "The server returned invalid data.",
    "Chưa có profile demo · nhập bảng điểm thủ công": "No demo profiles · enter your transcript manually",
    "Không nạp được profile demo": "Could not load demo profiles",
    "Chưa chọn nhánh": "Select a specialization",
    "Ngành này không chia nhánh": "This program has no specializations",
    "Chưa chọn hướng": "Select a path",
    "Chưa có dữ liệu hướng tốt nghiệp": "No graduation path data available",
    "Đã xác minh": "Verified",
    "Đang rà soát": "Under review",
    "Chưa rõ trạng thái": "Status unknown",
    "Nguồn CTĐT chưa được xác minh đầy đủ": "Curriculum source has not been fully verified",
    "Chưa rõ năm học": "Academic year unknown",
    "✓ Sẵn sàng": "✓ Ready",
    "Bị chặn": "Blocked",
    "Không có môn nào bị chặn.": "No blocked courses.",
    "Chưa có môn đủ điều kiện. Hãy hoàn thành các môn tiên quyết cơ sở.": "No eligible courses yet. Complete the foundation prerequisites first.",
    "Đã đổi ngành. Hãy chạy lại đề xuất theo catalog mới.": "Program changed. Run recommendations for the new curriculum.",
    "Hồ sơ học tập đã thay đổi. Hãy chạy lại đề xuất.": "Study profile changed. Run recommendations again.",
    "Bảng điểm đã thay đổi. Hãy chạy lại đề xuất.": "Transcript changed. Run recommendations again.",
    "Bảng điểm đã xóa. Hãy chạy lại đề xuất.": "Transcript cleared. Run recommendations again.",
    "Bảng điểm mẫu đã thay đổi. Hãy chạy lại đề xuất.": "Sample transcript changed. Run recommendations again.",
    "Nhánh chuyên sâu đã thay đổi. Hãy chạy lại đề xuất.": "Specialization changed. Run recommendations again.",
    "Hướng tốt nghiệp đã thay đổi. Hãy chạy lại đề xuất.": "Graduation path changed. Run recommendations again.",
    "Thiếu môn tiên quyết": "Missing prerequisites",
    "Đã đủ số môn trong nhóm lựa chọn": "Choice group limit reached",
    "Vượt ngân sách tín chỉ": "Credit budget exceeded",
    "Xung đột nguồn dữ liệu": "Conflicting source data",
    "Không thuộc nhánh đã chọn": "Outside the selected specialization",
    "Không thuộc hướng tốt nghiệp đã chọn": "Outside the selected graduation path",
    "Tập môn đủ điều kiện": "Eligible course pool",
    "Bộ xếp hạng": "Ranking method",
    "Chế độ": "Mode",
    "What-if trên cùng tập đủ điều kiện": "What-if using the same eligible pool",
    "Tóm tắt môn bị chặn": "Blocked course summary",
    "Không có môn bị chặn.": "No blocked courses.",
    "Cảnh báo của hệ thống": "System notices",
    "Chưa xác minh đầy đủ": "Not fully verified",
    "Chưa xác định": "Unknown",
    "Có thể mở": "May be offered",
    "Chưa mở": "Not offered",
    "Chưa xác minh mở lớp": "Offering not verified",
    "Lý do đủ điều kiện": "Why this course is eligible",
    "Mức độ phù hợp": "How it fits your goals",
    "Đã vượt qua kiểm tra eligibility của hệ thống.": "Passed the system eligibility checks.",
    "Chưa có dữ liệu phù hợp chi tiết.": "No detailed fit information available.",
    "Chưa có giải thích tổng hợp.": "No combined explanation available.",
    "Chưa có dữ liệu.": "No data available.",
    "Chưa có kết quả đề xuất.": "No recommendations yet.",
    "Không có môn phù hợp trong giới hạn tín chỉ đã chọn.": "No matching courses within the selected credit limit.",
    "Đang phân tích và xếp hạng...": "Analyzing and ranking…",
    "Đang chạy what-if trên cùng tập môn đủ điều kiện...": "Running what-if on the same eligible course pool…",
    "Hãy giữ ít nhất một trọng số lớn hơn 0.": "Keep at least one weight above zero.",
    "Lỗi": "Error",
    "Catalog chưa được xác minh đầy đủ; kết quả chỉ dùng thử, không phải tư vấn học vụ.": "The curriculum is not fully verified; results are for demonstration and are not official academic advice.",
    "Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.": "Semester course offerings have not been verified from the available data.",
    "Chưa hoàn thành môn này và đã thỏa các prerequisite trong catalog.": "Not completed yet; recorded curriculum prerequisites are satisfied.",
    "Môn có một phần từ khóa trùng với mục tiêu đã nhập.": "This course matches some keywords in your goal.",
    "Catalog hiện chưa có metadata đủ để xác định điểm phù hợp cụ thể cho preference này.": "The curriculum does not yet contain enough metadata to determine a specific fit for this preference.",
    "Catalog hiện chưa có metadata đủ để xác định mức độ phù hợp cụ thể cho lựa chọn này.": "The curriculum does not yet contain enough metadata to determine a specific fit for these preferences.",
    "Bạn chưa nêu sở thích; môn này được chọn theo tiến độ chương trình.": "You have not stated any preference; this course was chosen for curriculum progress.",
    "Môn này không trùng sở thích bạn đã nêu; được chọn theo tiến độ chương trình.": "This course does not match your stated preferences; it was chosen for curriculum progress.",
    "Có nội dung liên quan một phần tới mục tiêu và cấu trúc chương trình.": "Partially aligns with your goals and curriculum structure.",
    "Đã qua kiểm tra điều kiện tiên quyết và quy tắc chương trình.": "Satisfies recorded prerequisites and curriculum rules.",
    "Ưu tiên học lại học phần chưa đạt ở lần học trước (điểm F).": "Retake priority: previous attempt did not pass (grade F).",
    "Thuộc nhóm học phần tốt nghiệp của nhánh bạn đã chọn.": "Part of your selected graduation path.",
    "Là môn tiên quyết giúp mở đường cho học phần tốt nghiệp bạn đã chọn.": "Prerequisite unlocking courses in your selected graduation path.",
    "Học phần bắt buộc còn thiếu trong chương trình đào tạo.": "Remaining required course in your curriculum.",
    "Môn học có xung đột điều kiện tiên quyết trong tài liệu nguồn PDF.": "The source PDF contains conflicting prerequisites for this course.",
    "Điều kiện tiên quyết của môn học chưa được xác định từ tài liệu nguồn.": "This course's prerequisites have not been established from the source documents.",
    "Đã qua kiểm tra eligibility của backend.": "Passed the backend eligibility checks.",
    "Phóng to khung chat": "Maximize chat",
    "Thu nhỏ về 1/4 màn hình": "Restore chat window",
    "Trạng thái mở lớp kỳ tới chưa được xác minh; hãy đối chiếu thời khóa biểu chính thức khi đăng ký.": "Next-term course offerings are not verified; check the official timetable when registering.",
    "Dữ liệu chương trình đào tạo chưa được xác minh đầy đủ; kết quả chỉ mang tính tham khảo học vụ.": "Curriculum data is not fully verified; results are for academic reference only.",
    "câu nhập bổ sung lựa chọn khác biểu mẫu; hãy xác nhận lại.": "your note adds an option different from the form selection; please confirm.",
    "câu nhập và lựa chọn biểu mẫu khác nhau; hãy chọn lại.": "your note differs from the form selection; please choose again.",
    "lựa chọn biểu mẫu mâu thuẫn câu nhập; hãy xác nhận lại.": "form selection conflicts with your note; please confirm."
  };

  const storageKey = "study-workspace-language";
  let language = "vi";
  try { if (localStorage.getItem(storageKey) === "en") language = "en"; } catch { /* Optional preference. */ }
  const originals = new WeakMap();
  const attributes = new WeakMap();
  const skip = 'script,style,textarea,[data-course-code],.course-code-name,.table-course-code,#portal-dialog,#tab-gpa,[data-gpa-en],#curriculum-reference,.portal-source,.portal-transcript-table td,.source-profile-value,#catalog-name-text,.chat-message:not([data-ui-copy]),.rag-message-text:not([data-ui-copy]),.lookup-session-title,[data-llm-narrative]';
  // The admin console's copy and the places that hold typed or stored text (i18n-admin.js).
  const extra = window.workspaceI18nAdmin || {en: {}, rules: () => [], userContent: [], ownText: [], byId: {}};
  for (const [key, value] of Object.entries(extra.en)) if (!Object.hasOwn(en, key)) en[key] = value;
  const userContent = extra.userContent.join(',');
  const untouched = node => {
    const record = originals.get(node);
    const written = record && record.output === node.textContent ? record.source : node.textContent;
    return node.parentElement.closest(skip)
      || (userContent && node.parentElement.closest(userContent) && !extra.ownText.includes(written.trim()));
  };
  // Course names by code and by Vietnamese name, from the curriculum board the eligibility page shows.
  const courseByCode = new Map(), courseByName = new Map();
  // Preference words the suggestion assistant echoes back in one sentence.
  const preferenceEn = {
    'ra trường đúng hạn hoặc sớm': 'graduate on time or early', 'ra trường đúng hạn': 'graduate on time',
    'cấu trúc dữ liệu & thuật toán': 'data structures & algorithms', 'trí tuệ nhân tạo': 'artificial intelligence',
    'thực hành': 'practice', 'lý thuyết': 'theory'
  };

  const topicEn = {
    "Trí tuệ nhân tạo": "Artificial Intelligence",
    "Học máy": "Machine Learning",
    "Học sâu": "Deep Learning",
    "Thị giác máy tính": "Computer Vision",
    "Xử lý ảnh": "Image Processing",
    "Xử lý ngôn ngữ tự nhiên": "Natural Language Processing",
    "Khoa học dữ liệu": "Data Science",
    "Dữ liệu lớn": "Big Data",
    "Cơ sở dữ liệu": "Databases",
    "Toán học": "Mathematics",
    "Giải tích": "Calculus",
    "Đại số": "Algebra",
    "Toán rời rạc": "Discrete Mathematics",
    "Xác suất": "Probability",
    "Thống kê": "Statistics",
    "Tối ưu hóa": "Optimization",
    "Giải tích số": "Numerical Analysis",
    "Phương trình vi phân": "Differential Equations",
    "Hình học & Tôpô": "Geometry & Topology",
    "Cơ học": "Mechanics",
    "Mô hình toán học": "Mathematical Modeling",
    "Lập trình": "Programming",
    "Cấu trúc dữ liệu & Thuật toán": "Data Structures & Algorithms",
    "Công nghệ phần mềm": "Software Engineering",
    "Phát triển Web": "Web Development",
    "Hệ điều hành": "Operating Systems",
    "Mạng máy tính": "Computer Networks",
    "An toàn thông tin": "Cybersecurity",
    "Kiến trúc máy tính & Hệ thống nhúng": "Computer Architecture & Embedded",
    "Phương pháp nghiên cứu": "Research Methodology",
    "Giáo dục đại cương": "General Education",
    "Ngoại ngữ": "Foreign Language",
  };
  const careerEn = {
    "Kỹ sư Trí tuệ nhân tạo": "AI Engineer",
    "Kỹ sư Thị giác máy tính": "Computer Vision Engineer",
    "Nhà khoa học dữ liệu": "Data Scientist",
    "Chuyên viên phân tích dữ liệu": "Data Analyst",
    "Kỹ sư phần mềm": "Software Engineer",
    "Nghiên cứu viên định lượng": "Quantitative Researcher",
    "Chuyên gia Toán ứng dụng": "Applied Mathematician",
    "Nghiên cứu học thuật": "Academic Researcher",
    "Kỹ sư An toàn thông tin": "Security Engineer",
    "Kỹ sư Hệ thống nhúng": "Embedded Systems Engineer",
  };
  const styleEn = {
    "thiên về lý thuyết": "theory-oriented",
    "thiên về thực hành": "practice-oriented",
    "định hướng nghiên cứu": "research-oriented",
    "nội dung cơ bản": "introductory content",
    "mức độ trung bình": "moderate content",
    "nội dung chuyên sâu": "advanced content",
    "khối lượng học nhẹ nhàng": "light workload",
    "khối lượng học vừa phải": "moderate workload",
    "khối lượng học tập trung": "heavy workload",
  };
  const reqEn = {
    "bắt buộc": "required",
    "tự chọn": "elective",
    "bắt buộc không tính tổng tín chỉ": "non-credit-total required",
    "tốt nghiệp": "graduation",
  };
  const strategyEn = {
    "Cân bằng": "Balanced",
    "Sát định hướng": "Interest focus",
    "Ưu tiên tốt nghiệp": "Graduation focus",
  };
  const translateTerms = (list, map) => list.split(',').map(s => {
    const t = s.trim();
    return Object.hasOwn(map, t) ? map[t] : t;
  }).join(', ');
  const translateStyleList = list => list.split(',').map(part => {
    const t = part.trim();
    const m = /^(.+?) \(gần với (.+?)\)$/.exec(t);
    if (m) return `${styleEn[m[1]] || m[1]} (close to ${styleEn[m[2]] || m[2]})`;
    return styleEn[t] || t;
  }).join(', ');

  function translate(source) {
    if (language !== "en") return source;
    const value = source.trim();
    if (Object.hasOwn(en, value)) return source.replace(value, en[value]);
    for (const [pattern, replacement] of extra.rules(translate)) {
      if (pattern.test(value)) return source.replace(value, value.replace(pattern, replacement));
    }
    const rules = [
      [/^(?:HỌC KỲ|HỌC KÌ|Học kỳ) (\d+) ?- ?(\d{4}) ?- ?(\d{4})$/i, 'Semester $1, $2-$3'],
      [/^Đã tạm hoãn (.+) \(Khóa luận tốt nghiệp\) khỏi gợi ý kỳ tới do bảng điểm hiện chưa ở giai đoạn tốt nghiệp cuối khóa\.$/, '$1 (graduation thesis) is left out of next term: your transcript has not reached the final graduation stage.'],
      [/^Đã tạm hoãn (.+) \(Khóa luận tốt nghiệp\) khỏi gợi ý kỳ tới vì mục tiêu tốt nghiệp còn (\d+) học kỳ\.$/, '$1 (graduation thesis) is left out of next term: your graduation goal is still $2 terms away.'],
      [/^Đang tính theo: (.+?); giả định bạn qua (\d+) môn đang học\.$/, (_, choice, n) => `Based on: ${translate(choice)}; assuming you pass the ${n} course(s) you are taking.`],
      [/^Nếu học được (\d+) tín chỉ, bạn nên thêm (.+) \((\d+) tín chỉ\), là môn bắt buộc bạn chưa học\.$/, (_, total, name, n) => `If you can take ${total} credits, add ${courseByName.get(name) || name} (${n} credits), a required course you have not taken.`],
      [/^Theo câu trả lời của bạn \((.+)\), kỳ tới bạn nên học (\d+) môn, (\d+) tín chỉ, trong đó có (\d+) môn bắt buộc\.$/, (_, said, courses, total, required) => `Based on your answers (${said.split(', ').map(item => preferenceEn[item.toLowerCase()] || translate(item)).join(', ')}), next term take ${courses} courses, ${total} credits, ${required} of them required.`],
      [/^(\d+) đoạn chat$/, '$1 chats'],
      [/^Xóa đoạn chat: (.+)$/, 'Delete chat: $1'],
      [/^ngành (.+)\.$/, (_, name) => `programme ${translate(name)}.`],
      [/^Đã tải lịch sử hội thoại (.+)\.$/, (_, name) => `Loaded chat history for ${translate(name)}.`],
      [/^Trạng thái nguồn: (.+)$/, (_, state) => 'Source status: ' + translate(state)],
      [/^Trang (\d+)$/, 'Page $1'],
      [/^Trích dẫn nguồn (\[\d+\])$/, 'Source citation $1'],
      [/^(\d+) (?:môn|học phần)$/, '$1 courses'],
      [/^(\d+) Đề xuất$/, '$1 recommendations'],
      [/^(\d+) (?:TC|Tín chỉ|tín chỉ)$/, '$1 credits'],
      [/^\/ (.+) (?:Tín chỉ|tín chỉ)$/, '/ $1 credits'],
      [/^Hạng #(\d+)$/, 'Rank #$1'],
      [/^Năm (\d+)$/, 'Year $1'],
      [/^Mã học kỳ (.+)$/, 'Term code $1'],
      [/^Học kỳ (.+)$/, (_, term) => 'Semester ' + term.replace('Hè', 'Summer')],
      [/^(\d+) tín chỉ đã đạt$/, '$1 credits passed'],
      [/^Tổng tín chỉ trong bảng: (.+)$/, 'Total credits in transcript: $1'],
      [/^Điểm phù hợp: (.+)$/, 'Fit score: $1'],
      [/^Tên hoặc metadata môn có chứa chủ đề người học nêu: (.+)$/, 'The course name or metadata contains your topic: $1'],
      [/^Môn có loại (.+) đúng với preference đã chuẩn hóa\.$/, 'The course type $1 matches your normalized preference.'],
      [/^Phù hợp chủ đề bạn quan tâm: (.+)\.$/, (_, list) => `Matches your focus topics: ${translateTerms(list, topicEn)}.`],
      [/^Gắn với định hướng nghề nghiệp: (.+)\.$/, (_, list) => `Supports career direction: ${translateTerms(list, careerEn)}.`],
      [/^Phù hợp phong cách học tập bạn chọn: (.+)\.$/, (_, list) => `Matches your study style preferences: ${translateStyleList(list)}.`],
      [/^Thuộc nhóm học phần (.+) đúng theo ưu tiên của bạn\.$/, (_, req) => `In your preferred course category (${reqEn[req] || req}).`],
      [/^Giúp mở khóa (\d+) học phần tiếp theo trong chương trình\.$/, 'Unlocks $1 downstream courses in your curriculum.'],
      [/^Bổ sung tín chỉ cho nhóm tự chọn (.+)\.$/, (_, list) => `Contributes credits to unmet elective group(s): ${list.replaceAll('còn thiếu', 'remaining').replaceAll(' TC)', ' cr)')}.`],
      [/^Học phần khóa luận tốt nghiệp thường đăng ký ở kỳ cuối; đang bị giảm ưu tiên mạnh vì mục tiêu tốt nghiệp còn (\d+) học kỳ\.$/, 'Graduation thesis is typically taken in the final semester; heavily down-weighted because your graduation goal is still $1 semester(s) away.'],
      [/^Học phần khóa luận tốt nghiệp thường đăng ký ở kỳ cuối khi đã tích lũy phần lớn học phần; bảng điểm hiện chưa ghi nhận tín chỉ tích lũy\.$/, 'Graduation thesis is typically taken in the final semester after completing most coursework; your transcript shows no earned credits yet.'],
      [/^Học phần khóa luận tốt nghiệp thường đăng ký ở kỳ cuối khi gần hoàn tất chương trình; bảng điểm hiện còn (\d+) tín chỉ học phần khác chưa hoàn thành\.$/, 'Graduation thesis is typically taken in the final semester near degree completion; your transcript still has $1 non-thesis credits remaining.'],
      [/^Học phần khóa luận tốt nghiệp thường đăng ký ở kỳ cuối; hiện còn (\d+) tín chỉ học phần bắt buộc chưa hoàn thành\.$/, 'Graduation thesis is typically taken in the final semester; $1 required course credits still remain uncompleted.'],
      [/^Học phần khóa luận tốt nghiệp thường đăng ký ở kỳ cuối; hiện còn chuỗi học phần bắt buộc tiên quyết cần hoàn thành trước\.$/, 'Graduation thesis is typically taken in the final semester; required prerequisite chains still remain to be completed first.'],
      [/^Đã tạm ho[ãa]n ([^()]+) \(Khóa luận tốt nghiệp\) khỏi gợi ý kỳ tới vì mục tiêu tốt nghiệp còn (\d+) học kỳ\.$/, 'Deferred $1 (Graduation Thesis) from next-term suggestions because your graduation goal is still $2 semester(s) away.'],
      [/^Đã tạm ho[ãa]n ([^()]+) \(Khóa luận tốt nghiệp\) khỏi gợi ý kỳ tới do bảng điểm hiện chưa ở giai đoạn tốt nghiệp cuối khóa\.$/, 'Deferred $1 (Graduation Thesis) from next-term suggestions because your transcript profile is not yet at the final graduation stage.'],
      [/^Đang giả định hoàn thành (\d+) học phần đang học kỳ này \(([^)]+)\) để mở khóa môn nối tiếp; nếu không đạt môn tiên quyết, cần điều chỉnh lại kế hoạch\.$/, 'Assuming completion of $1 in-progress course(s) this term ($2) to unlock follow-up courses; adjust the plan if any prerequisite is not passed.'],
      [/^Tổ hợp có học phần gợi ý học song hành cùng môn tiên quyết \(([^)]+)\); hãy kiểm tra quy định đăng ký song hành của Khoa và Cổng ĐKMH trước khi đăng ký\.$/, 'This bundle includes courses suggested for co-enrollment with prerequisites ($1); verify Faculty and registration portal co-enrollment rules before enrolling.'],
      [/^Các học phần ([^.]+?) vừa nằm trong danh sách ghim vừa nằm trong danh sách loại trừ; hệ thống ưu tiên loại trừ\.$/, 'Courses $1 appear in both pinned and excluded lists; exclusion takes precedence.'],
      [/^(⚠️\s*)?GPA tích lũy (\d+(?:[.,]\d+)?) thấp hơn ngưỡng tham khảo (\d+(?:[.,]\d+)?) cho học phần khóa luận tốt nghiệp;\s*hãy kiểm tra quy định chính thức của nhà trường\.$/, (_, icon, gpa, minGpa) => `${icon || ''}Cumulative GPA ${gpa.replace(',', '.')} is below the reference threshold ${minGpa.replace(',', '.')} for the graduation thesis course; please check the official university regulations.`],
      [/^(⚠️\s*)?(?=.*khóa luận)GPA tích lũy (\d+(?:[.,]\d+)?) thấp hơn ngưỡng (?:tham khảo |mặc định |khóa luận )*(?:\([^)]*\)\s*)?(\d+(?:[.,]\d+)?).*$/i, (full, icon, gpa, minGpa) => {
        const suffix = /3585|Khoa/i.test(full)
          ? 'the thesis threshold is announced annually by the Faculty (3585/HD-HUS); please check the latest Faculty notice.'
          : 'please check the official university regulations.';
        return `${icon || ''}Cumulative GPA ${gpa.replace(',', '.')} is below the reference threshold ${minGpa.replace(',', '.')} for the graduation thesis course; ${suffix}`;
      }],
      [/^Đề xuất (\d+) môn \((\d+) TC\) — ([^·]+)$/, (_, count, cr, strategy) => `Suggested ${count} courses (${cr} cr) — ${strategyEn[strategy.trim()] || strategy.trim()}`],
      [/^ưu tiên học lại (\d+) môn$/, 'prioritizing $1 retake(s)'],
      [/^Chưa tìm thấy tổ hợp môn phù hợp \(([^,]+), mục tiêu (\d+) TC\)$/, (_, strategy, target) => `No matching bundle found (${strategyEn[strategy] || strategy}, target ${target} cr)`],
      [/^Tổ hợp gồm (\d+) học phần với tổng (\d+) TC \(mục tiêu (\d+) TC, biên ±(\d+) TC\) theo chiến lược ([^.]+)\.$/, (_, count, cr, target, tol, strategy) => `Bundle of ${count} courses totaling ${cr} cr (target ${target} cr, ±${tol} cr band) under the ${strategyEn[strategy] || strategy} strategy.`],
      [/^Ưu tiên học lại ([^.]+?) để khắc phục điểm F và giữ nhịp tiến độ\.$/, 'Prioritizes retaking $1 to recover from grade F and stay on track.'],
      [/^Kết hợp học cải thiện ([^.]+?) để nâng GPA tích lũy\.$/, 'Combines grade-improvement course(s) $1 to raise cumulative GPA.'],
      [/^Giữ các học phần đã ghim theo lựa chọn: ([^.]+)\.$/, 'Honors pinned course selection: $1.'],
      [/^Xếp học cùng kỳ (.+?) để giữ mạch tiến độ liên tục trong học kỳ này\.$/, (_, pairs) => `Schedules same-term co-enrollment for ${pairs.replaceAll('(cùng ', '(with ')} to keep progress moving without delay.`],
      [/^Học phần ([^.]+?) giúp mở khóa (\d+) môn tiếp theo trong sơ đồ tiên quyết\.$/, 'Course $1 unlocks $2 downstream courses in the prerequisite graph.'],
      [/^Bổ sung tín chỉ cho các nhóm tự chọn còn thiếu: ([^.]+)\.$/, 'Adds credits to unmet elective groups: $1.'],
      [/^Nội dung gắn với chủ đề: ([^.]+)\.$/, (_, list) => `Aligned with topics: ${translateTerms(list, topicEn)}.`],
      [/^Hỗ trợ định hướng nghề nghiệp: ([^.]+)\.$/, (_, list) => `Supports career paths: ${translateTerms(list, careerEn)}.`],
      [/^Đã lọc bớt (\d+) môn đủ điều kiện khác để vừa khung tín chỉ học kỳ\.$/, 'Filtered out $1 other eligible courses to fit the semester credit band.'],
      [/^Không thể ghép tổ hợp học phần đạt mục tiêu (\d+) TC \(±(\d+) TC\) theo chiến lược ([^.]+)\.$/, (_, target, tol, strategy) => `Could not assemble a bundle matching the ${target} cr target (±${tol} cr) under the ${strategyEn[strategy] || strategy} strategy.`],
      [/^Chương trình hiện còn (\d+) tín chỉ chưa tích lũy\.$/, 'Your curriculum still has $1 remaining credits.'],
      [/^Cần thêm ít nhất (\d+) tín chỉ để đủ yêu cầu CTĐT\.$/, 'At least $1 more credits are needed to meet all requirements.'],
      [/^Có (\d+) môn đủ điều kiện nhưng không khớp ngưỡng tín chỉ hoặc ràng buộc lọc hiện tại\.$/, '$1 eligible courses did not fit the current credit band or filter constraints.'],
      [/^Hiện chưa có học phần đủ điều kiện đáp ứng bộ lọc hiện tại\.$/, 'No eligible courses match the current filter.'],
      [/^Hãy thử nới giới hạn tín chỉ, bỏ bộ lọc loại môn hoặc kiểm tra lại nhánh tốt nghiệp\.$/, 'Try widening your credit target, clearing course-type filters, or checking your graduation path.'],
      [/^Chiến lược đang áp dụng: ([^.]+?) với mục tiêu (\d+) TC \(±(\d+) TC\)\.$/, (_, strategy, target, tol) => `Active strategy: ${strategyEn[strategy] || strategy} with a ${target} cr target (±${tol} cr).`],
      [/^Số tín chỉ còn thiếu theo khung chương trình: (\d+) TC\.$/, 'Remaining credits in curriculum: $1 cr.'],
      [/^Bạn cần thêm ít nhất (\d+) tín chỉ để đủ yêu cầu CTĐT; hệ thống đã điều chỉnh mục tiêu gợi ý sát mức này\.$/, 'At least $1 more credits are needed to meet all requirements; the target recommendation credits have been adjusted to match.'],
      [/^Nhóm "(.+)" không thể đạt yêu cầu tín chỉ với các học phần còn lại trong danh mục\.$/, 'Choice group "$1" cannot meet its credit requirement with the remaining courses in the catalog.'],
      [/^Đã đủ tín chỉ theo CTĐT( nếu hoàn thành các học phần đang học)?\. Đây là thông tin tư vấn\. Việc xét tốt nghiệp cần quyết định riêng\.$/, (_, condition) => `All curriculum credit obligations are met${condition ? ' if the in-progress courses are passed' : ''}. This is advisory. Graduation eligibility requires a separate decision.`],
      [/^Số tín chỉ cần học thêm để đủ yêu cầu CTĐT: (\d+) TC\.$/, 'Credits still needed to meet all requirements: $1.'],
      [/^Các học phần chưa đạt cần lưu ý học lại: ([^.]+)\.$/, 'Unpassed courses to consider retaking: $1.'],
      [/^Học lại điểm F: ([^.]+?) được ưu tiên đưa vào kế hoạch kỳ này\.$/, 'F-grade retake: $1 prioritized in this term plan.'],
      [/^Học cải thiện điểm \(D\/D\+\): ([^.]+?) giúp nâng GPA tích lũy\.$/, 'Grade improvement (D/D+): $1 helps raise cumulative GPA.'],
      [/^Học song hành tiên quyết trong kỳ: (.+)\.$/, (_, pairs) => `Same-term prerequisite co-enrollment: ${pairs.replaceAll(' cùng ', ' with ')}.`],
      [/^Mở đường tiên quyết cho các kỳ sau: ([^.]+)\.$/, (_, list) => `Unlocks prerequisites for upcoming terms: ${list.replace(/\(mở khóa (\d+) môn\)/g, '(unlocks $1 courses)')}.`],
      [/^Lấp khoảng trống nhóm tự chọn còn thiếu: ([^.]+)\.$/, 'Closes gaps in unmet elective groups: $1.'],
      [/^Bám sát mục tiêu học tập về ([^.]+)\.$/, (_, bits) => `Aligns with your study focus on ${bits.replace(/chủ đề ([^.]+?)(?= và nghề nghiệp |$)/, (_, t) => `topics ${translateTerms(t, topicEn)}`).replace(/nghề nghiệp (.+)$/, (_, c) => `career focus ${translateTerms(c, careerEn)}`).replace(' và ', ' and ')}.`],
      [/^Cân đối tải học kỳ ở mức (\d+)\/(\d+) TC \(còn thiếu (\d+) TC theo CTĐT\)\.$/, 'Balances semester load at $1/$2 cr ($3 cr remaining in curriculum).'],
      [/^Cân đối tải học kỳ ở mức (\d+)\/(\d+) TC \(cần thêm ít nhất (\d+) TC để đủ yêu cầu CTĐT\)\.$/, 'Balances semester load at $1/$2 cr (at least $3 more credits needed to meet all requirements).'],
      [/^Cân đối tải học kỳ ở mức (\d+)\/(\d+) TC\.$/, 'Balances semester load at $1/$2 cr.'],
      [/^Đủ điều kiện: (.+) Phù hợp: (.+?) Tiến độ bảng điểm: (.+)$/, (_, eligible, fit, signals) => `Eligibility: ${translate(eligible)} Fit: ${translate(fit)} Progress impact: ${signals.split('. ').filter(Boolean).map(s => translate(s.endsWith('.') ? s : s + '.')).join(' ')}`],
      [/^Đủ điều kiện: (.+) Phù hợp: (.+)$/, (_, eligible, fit) => `Eligibility: ${translate(eligible)} Fit: ${translate(fit)}`],
      [/^Mục tiêu (\d+) tín chỉ vượt mức tối đa (\d+) tín chỉ của một học kỳ chính \(Điều 21\.1 Quy chế 3626\/QĐ-ĐHQGHN\); hệ thống đã giảm mục tiêu còn \d+ tín chỉ\.$/, 'Your target of $1 credits exceeds the maximum of $2 credits for a main term (Article 21.1, Regulation 3626/QĐ-ĐHQGHN); it has been lowered to $2 credits.'],
      [/^Còn ít nhất (\d+) tín chỉ trong (\d+) học kỳ tới hạn tốt nghiệp bạn đặt, tức khoảng (\d+) tín chỉ mỗi kỳ, vượt mức tối đa (\d+) tín chỉ của một học kỳ chính\. Hạn này không kịp; cần ít nhất (\d+) học kỳ\. Hãy chọn hạn tốt nghiệp muộn hơn\.$/, 'At least $1 credits remain with $2 term(s) before your graduation goal, about $3 credits per term, above the maximum of $4 credits for a main term. This goal cannot be met; at least $5 terms are needed. Choose a later graduation term.'],
      [/^Còn ít nhất (\d+) tín chỉ trong (\d+) học kỳ tới hạn tốt nghiệp bạn đặt, tức khoảng (\d+) tín chỉ mỗi kỳ, cao hơn mức (\d+) tín chỉ bạn chọn\. Hãy tăng lên \d+ tín chỉ mỗi kỳ, hoặc chọn hạn tốt nghiệp còn ít nhất (\d+) học kỳ\.$/, 'At least $1 credits remain with $2 term(s) before your graduation goal, about $3 credits per term, above your chosen $4 credits. Raise the term load to $3 credits, or allow at least $5 terms.'],
      [/^Cần học (\S+) \(.+\) ngay kỳ tới mới kịp hạn tốt nghiệp bạn đặt, vì đây là lối duy nhất mở khóa một môn bắt buộc\. Môn này nằm ngoài nhóm tự chọn bạn đã đủ tín chỉ nên hệ thống không tự xếp; hãy hỏi Khoa cách đăng ký\.$/, '$1 must be taken next term to keep your graduation goal: it is the only way to unlock a required course. It is outside an elective group you have already completed, so it is not added automatically; ask your Faculty how to register.'],
      [/^Chuỗi môn tiên quyết bắt đầu từ (\S+) cần (\d+) học kỳ liên tiếp, trong khi hạn tốt nghiệp bạn đặt còn (\d+) học kỳ\. Hạn này không kịp\. Hãy chọn hạn tốt nghiệp muộn hơn\.$/, 'The prerequisite chain starting at $1 needs $2 consecutive terms, but your graduation goal leaves $3. This goal cannot be met. Choose a later graduation term.'],
      [/^Phương án có (\d+) tín chỉ, ít hơn mức (\d+)–(\d+) tín chỉ bạn chọn\. Lý do: (.+)\.$/, (_, total, low, high, causes) => `This plan has ${total} credits, below the ${low}–${high} credits you chose, because ${causes.split('; ').map(cause => cause
        .replace(/^khóa luận (.+) chưa được xếp trong kỳ này$/, 'the graduation thesis $1 is not scheduled this term')
        .replace(/^bạn đã loại (.+)$/, 'you excluded $1')
        .replace(/^bạn chỉ chọn một loại học phần$/, 'only one course type is allowed')
        .replace(/^giới hạn (\d+) môn$/, 'the plan is limited to $1 courses')
        .replace(/^chỉ có (\d+) môn đủ điều kiện.*$/, 'only $1 courses can be taken and still count toward the curriculum')).join('; ')}.`],
      [/^Hệ thống hiểu bạn quan tâm (.+) nhưng chưa chắc bạn muốn học hay bỏ môn này; hãy kiểm tra lại lựa chọn\.$/, 'Your note mentions $1, but it is unclear whether you want to take or skip it; please check your selection.'],
      [/^Chưa áp dụng số (\d+) (tín chỉ|môn) trong ghi chú; hãy nhập giới hạn ở biểu mẫu nếu bạn muốn đặt (?:mức|số môn) tối đa\.$/, (_, value, unit) => `The figure ${value} ${unit === 'môn' ? 'courses' : 'credits'} in your note was not applied; enter a limit in the form if you want a maximum.`],
      [/^Hệ thống chưa có dữ liệu về (.+) nên chưa xét được yêu cầu này; hãy kiểm tra trên cổng đăng ký\.$/, (_, topics) => `The system has no data on ${topics
        .replace('giờ học', 'class times').replace('thời khóa biểu', 'timetable clashes').replace('giảng viên', 'lecturers')
        .replace('phòng học', 'classrooms').replace('lịch thi', 'exam schedules').replace('sĩ số', 'class sizes')}, so this request was not considered; check the registration portal.`],
      [/^Phương án có (\d+) tín chỉ tính vào khung học kỳ, thấp hơn mức tối thiểu (\d+) tín chỉ của một học kỳ chính \(Điều 21\.1 Quy chế 3626\/QĐ-ĐHQGHN\); đăng ký dưới mức này cần được đơn vị đào tạo đồng ý\.( Nguyên nhân là hiện chỉ có ít học phần đủ điều kiện học trong kỳ\.)?$/, (_, count, low, cause) => `This plan has ${count} credits toward the term load, below the regulatory minimum of ${low} credits for a main term (Article 21.1, Regulation 3626/QĐ-ĐHQGHN); registering below it requires approval from the training unit.${cause ? ' The cause is that only a few courses can currently be taken this term.' : ''}`],
      [/^Đủ điều kiện học cùng kỳ với học phần tiên quyết (.+)\.$/, 'Eligible to co-enroll in the same term with prerequisite(s) $1.'],
      [/^Học song hành cùng học phần tiên quyết (.+) trong học kỳ này\.$/, 'Co-enrolled in the same term alongside prerequisite(s) $1.'],
      [/^(⚠️\s*)?Chưa hoàn thành môn tiên quyết: (.+)$/, (_, icon, codes) => `${icon || ''}Missing prerequisites: ${codes.replaceAll(' hoặc ', ' or ')}`],
      [/^(⚠️\s*)?Môn thuộc hướng khác với track đã chọn: (.+)$/, (_, icon, track) => `${icon || ''}Outside the selected specialization: ${track}`],
      [/^(⚠️\s*)?Môn thuộc nhánh tốt nghiệp khác với nhánh đã chọn: (.+)$/, (_, icon, path) => `${icon || ''}Outside the selected graduation path: ${path}`],
      [/^(⚠️\s*)?Nhóm môn tự chọn \((.+)\) đã hoàn thành đủ số tín chỉ yêu cầu\.$/, (_, icon, group) => `${icon || ''}Required credits already completed for elective group (${group}).`],
      [/^(⚠️\s*)?Số tín chỉ môn học \((.+) TC\) vượt quá ngân sách recommendation \((.+) TC\)\.$/, (_, icon, credits, budget) => `${icon || ''}Course credits (${credits}) exceed the recommendation budget (${budget}).`],
      [/^Nguồn: (.+)$/, (_, status) => 'Source: ' + translate(status)],
      [/^Mở lớp: (.+)$/, (_, status) => 'Offering: ' + translate(status)],
      [/^Đã hoàn thành (.+)$/, 'Completed $1'],
      [/^Điểm hệ 10 của (.+)$/, '10-point grade for $1'],
      [/^Học kỳ của (.+)$/, 'Semester for $1'],
      [/^Xóa (.+) khỏi bảng điểm$/, 'Remove $1 from transcript'],
      [/^Thêm (.+) vào (.+)$/, (_, code, term) => `Add ${code} to ${translate(term)}`],
      [/^Không mở được bảng điểm: (.+)$/, 'Cannot open transcript: $1'],
      [/^Lỗi khi lấy đề xuất: (.+)$/, 'Could not get recommendations: $1'],
      [/^Lỗi what-if: (.+)$/, 'What-if failed: $1'],
      [/^Không thể cập nhật điều kiện học vụ: (.+)$/, 'Could not update eligibility: $1'],
      [/^Không thể nạp dữ liệu môn học: (.+)$/, 'Could not load courses: $1'],
      [/^Lỗi nạp chương trình: (.+)$/, 'Could not load programs: $1']
    ];
    // Translate UI segments independently while leaving source names untouched.
    if (value.includes(' · ')) return source.replace(value, value.split(' · ').map(translate).join(' · '));
    if (value.startsWith('⚠️ ') && Object.hasOwn(en, value.slice(3))) return source.replace(value, '⚠️ ' + en[value.slice(3)]);
    for (const [pattern, replacement] of rules) {
      if (pattern.test(value)) return source.replace(value, value.replace(pattern, replacement));
    }
    if (value.includes('. ')) {
      const parts = value.split(/(?<=\.)\s+/).filter(Boolean);
      if (parts.length > 1) {
        const translatedParts = parts.map(translate);
        if (translatedParts.some((part, index) => part !== parts[index])) {
          return source.replace(value, translatedParts.join(' '));
        }
      }
    }
    const summary = /^(.*): (\d+)$/.exec(value);
    if (summary && Object.hasOwn(en, summary[1])) return source.replace(value, `${en[summary[1]]}: ${summary[2]}`);
    return source;
  }

  function updateValue(node, current, records, key, write) {
    const previous = records.get(key);
    const source = previous && current === previous.output ? previous.source : current;
    const output = translate(source);
    records.set(key, {source, output});
    if (current !== output) write(output);
  }

  let observer;
  function localize() {
    observer?.disconnect();
    document.documentElement.lang = language;
    const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!node.parentElement || untouched(node) || !node.textContent.trim()) continue;
      const record = originals.get(node);
      const source = record && node.textContent === record.output ? record.source : node.textContent;
      const output = (language === 'en' && extra.byId[node.parentElement.id]?.[source.trim()]) || translate(source);
      originals.set(node, {source, output});
      if (node.textContent !== output) node.textContent = output;
    }
    document.querySelectorAll('[placeholder],[aria-label],[title],[data-prompt],[data-label]').forEach(node => {
      if (node.closest('[data-course-code],#tab-gpa,.portal-transcript-table td,.chat-message:not([data-ui-copy])')) return;
      if (!attributes.has(node)) attributes.set(node, new Map());
      for (const key of ['placeholder', 'aria-label', 'title', 'data-prompt', 'data-label']) {
        if (node.hasAttribute(key)) updateValue(node, node.getAttribute(key), attributes.get(node), key, value => node.setAttribute(key, value));
      }
    });
    observer?.observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['placeholder', 'aria-label', 'title', 'data-prompt', 'data-label']});
  }

  const sourceSummaryLabels = {
    'Tổng tín chỉ': 'Total credits',
    'Tổng tín chỉ tích lũy': 'Accumulated credits',
    'Điểm trung bình tích lũy hệ 4': 'Cumulative GPA (4-point scale)',
    'Điểm trung bình tích lũy hệ 10': 'Cumulative average (10-point scale)',
    'Điểm trung bình học kỳ hệ 4': 'Semester GPA (4-point scale)',
    'Điểm trung bình học kỳ hệ 10': 'Semester average (10-point scale)'
  };
  function formatSourceSummary(row) {
    // Translate known labels at the start of a cell. Preserve every source
    // value, separator and unknown label; never recalculate or mutate rows.
    return row.map(cell => {
      const text = String(cell ?? '');
      if (language !== 'en') return text;
      const label = Object.keys(sourceSummaryLabels).find(label => {
        const trimmed = text.trimStart();
        return trimmed.startsWith(label) && /^\s*(?:[:：]|$)/.test(trimmed.slice(label.length));
      });
      return label ? text.replace(label, sourceSummaryLabels[label]) : text;
    }).join(' | ');
  }

  function collectionReviewMessages(report) {
    if (!report) return [];
    const copy = (vi, en) => language === 'en' ? en : vi;
    const messages = [];
    if (report.save_status === 'retained') messages.push(copy('Lần cập nhật mới chưa được chấp nhận; hệ thống đang giữ bảng điểm trước đó.', 'The latest update was not accepted; the previous transcript is still in use.'));
    if (report.save_status === 'failed') messages.push(copy('Lần cập nhật mới gặp lỗi lưu dữ liệu.', 'The latest update could not be saved.'));
    const proof = report.evidence;
    if (report.completeness === 'complete') return messages;
    if (!proof) return [...messages, copy('Lần đọc này chưa có đủ thông tin kiểm tra toàn bộ bảng điểm.', 'This collection did not provide proof that the full transcript was read.')];
    const checks = [
      [!proof.source_host_valid || !proof.source_path_valid, copy('Vị trí trang bảng điểm chưa được hỗ trợ.', 'The transcript page location is not supported.')],
      [!proof.transcript_container_valid || proof.data_table_count !== 1, copy('Chưa nhận diện được đúng một bảng điểm đầy đủ.', 'A single complete transcript table could not be identified.')],
      [!proof.filters_absent, copy('Phát hiện điều khiển lọc cần được kiểm tra.', 'Detected filter controls need review.')],
      [!proof.pagination_absent, copy('Phát hiện dấu hiệu phân trang.', 'Pagination controls were detected.')],
      [!proof.hidden_records_absent || !proof.virtualization_absent, copy('Có dấu hiệu hàng ẩn hoặc dữ liệu chưa được tải hết.', 'Hidden or virtualized records may not have been collected.')],
      [!proof.network_idle || proof.stable_reads < 3 || !proof.loading_absent, copy('Bảng điểm chưa tải ổn định khi kiểm tra.', 'The transcript was not stable when checked.')],
      [report.unparsed_rows > 0, copy('Có hàng nguồn chưa phân tích được.', 'Some source rows could not be parsed.')]
    ];
    checks.forEach(([failed, message]) => { if (failed) messages.push(message); });
    return messages;
  }

  const fold = text => String(text).normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd')
    .toLowerCase().replace(/\s+/g, ' ').trim();
  // "thi giac" finds "Thị giác"; "mat 3562" finds the code MAT3562E.
  function courseMatches(query, code, names) {
    const wanted = fold(query);
    if (fold(`${code} ${names}`).includes(wanted)) return true;
    // Spaces are ignored only for a code being typed: it has a digit ("ma t" is not one)
    // and starts where the code starts ("t 3" does not), unless it starts with the number.
    const typed = wanted.replaceAll(' ', '');
    if (!/\d/.test(typed)) return false;
    return /^\d/.test(typed) ? fold(code).includes(typed) : fold(code).startsWith(typed);
  }

  document.addEventListener('workspace:planning-state', event => {
    for (const course of Object.values(event.detail?.board?.courses || {}).flat()) {
      if (!course?.name_en) continue;
      courseByCode.set(course.code, course.name_en);
      courseByName.set(course.name, course.name_en);
    }
  });

  window.workspaceI18n = {
    courseName: (code, name) => (language === 'en' && courseByCode.get(code)) || name,
    courseMatches,
    collectionReviewMessages,
    formatSourceSummary,
    get language() { return language; },
    setLanguage(value) {
      language = value === 'en' ? 'en' : 'vi';
      try { localStorage.setItem(storageKey, language); } catch { /* Keep session language. */ }
      localize();
    },
    translate,
    refresh: localize
  };
  document.addEventListener('DOMContentLoaded', () => {
    observer = new MutationObserver(localize);
    localize();
  });
})();
