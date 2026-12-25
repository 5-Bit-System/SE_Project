"""With English on, no Vietnamese is left in the interface's own words; Vietnamese returns unchanged."""

import re
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

VIETNAMESE = re.compile("[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)
# What people typed or stored: it must reach the English page untouched.
TYPED = {
    "announcement": "Lịch đăng ký học phần", "body": "Sinh viên đăng ký trước 17h.", "document": "Quy định đăng ký",
    "summary": "Đã đổi tên hiển thị", "revision": "Khóa luận tốt nghiệp", "person": "Nguyễn Thị Sinh Viên",
    "reason": "Bảo trì", "report": "Không mở được PDF",
}
# Vietnamese that is right on an English page: a language's own name, course abbreviations, decision numbers, and
# the catalogue course name the admin tables show above its English name.
ALLOWED = ("Tiếng Việt", "ĐSTT", "QĐ 3565", "Giải tích 1")

# Every text node and readable attribute, closed dialogs and hidden panels included.
COLLECT = """() => {
  const found = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.parentElement.closest('script,style,noscript') && node.textContent.trim()) found.push(node.textContent.trim());
  }
  for (const node of document.querySelectorAll('[placeholder],[aria-label],[title],[data-label]'))
    for (const name of ['placeholder', 'aria-label', 'title', 'data-label'])
      if (node.getAttribute(name)) found.push(node.getAttribute(name));
  return found;
}"""

NOW = "2026-12-25T01:00:00+00:00"


def _value(value):
    return {"status": "available", "value": value}


def _course(code, name, name_en, **changes):
    return {"code": code, "name": name, "name_en": name_en, "credits": 3, "requirement_type": "required",
            "counted_in_total": True, "groups": [], "reasons": [], "prerequisites": [], "block": "M1",
            "suggested_term": 2, "prerequisite_status": "verified", **changes}


PROGRAM = {"program_id": "khdl_test", "name": "Khoa học dữ liệu", "cohort": "2022", "total_credits": 127,
           "course_count": 2, "catalog_status": "draft_unverified", "source_file": "data/QD3569.pdf"}

ADMIN = {
    "/admin/overview": {"accounts_count": _value(3), "programs_count": _value(4), "courses_count": _value(174),
                        "catalog_status": _value("draft_unverified"), "system_readiness": _value("operational"),
                        "document_review_status": {"status": "available", "value": 1,
                                                   "details": {"total": 1, "approved": 0, "pending": 1}}},
    "/admin/modules": {"modules": [
        {"id": "lookup", "enabled": True, "health": "ok"},
        {"id": "recommendation", "enabled": False, "health": "paused", "reason": TYPED["reason"]},
        {"id": "vnu_portal", "enabled": True, "health": "not_loaded"}]},
    "/admin/insights": {
        "students": {"status": "available", "data": {
            "students_total": 3, "gpa4_average": 3.1, "gpa4_sample_count": 2, "credits_average": 60,
            "credits_sample_count": 2, "progress_average_pct": None, "progress_sample_count": 0,
            "by_cohort": [{"label": "Chưa rõ", "count": 1}],
            "by_program": [{"label": "Chưa xác nhận ngành", "count": 1}]}},
        "courses": {"status": "available", "data": {
            "course_memberships": 10, "elective_count": 2, "with_prerequisites": 3,
            "by_program": [{"label": "Khoa học dữ liệu", "count": 10}],
            "by_suggested_term": [{"label": "Kỳ dự kiến 2", "count": 4}, {"label": "Chưa gắn kỳ", "count": 1}]}}},
    "/admin/metrics/health": {
        "window": "24h", "sample_count": 2, "note": "Số liệu giới hạn trong phiên chạy hiện tại, được đặt lại khi khởi động ứng dụng.",
        "overall_health": {"status": "available", "total_requests": 5, "success_rate_pct": 100,
                           "server_error_rate_pct": 0, "p50_duration_ms": 4, "p95_duration_ms": 9},
        "route_groups": {"academic": {"status": "available", "total_requests": 5, "success_rate_pct": 100,
                                      "error_rate_pct": 0, "p50_duration_ms": 4, "p95_duration_ms": 9},
                         "portal": {"status": "unavailable"}},
        "consultation_health": {"status": "available", "total_consultations": 2, "successful_consultations": 1,
                                "failed_consultations": 1, "avg_duration_ms": 5,
                                "recommendation_success_rate_pct": 50,
                                "top_failure_reasons": [{"reason": "HTTP_500", "count": 1}]},
        "feedback_signals": {"status": "unavailable"}},
    "/admin/programs": [PROGRAM],
    "/admin/courses": [_course("CAL1", "Giải tích 1", "Calculus 1")],
    "/admin/catalog-revisions": [{"revision_id": "rev-1", "program_id": "khdl_test", "cohort": "2022",
                                  "version_title": TYPED["revision"], "status": "draft", "is_active": False,
                                  "created_at": NOW}],
    "/admin/crawler/documents": {"total": 1, "documents": [{
        "id": "doc-1", "title": TYPED["document"], "url": "https://example.test/a", "major": "math",
        "doc_type": "regulation", "content_length": 10, "review_status": "pending"}]},
    "/admin/audit-logs/metrics": {"total_events": 1, "events_last_24h": 1, "failed_or_warn_count": 0},
    "/admin/audit-logs": {"total": 1, "items": [{
        "id": "1", "created_at": NOW, "actor_email": "a@example.test", "action": "account.update",
        "target_type": "account", "target_id": "x", "summary": TYPED["summary"], "result": "ok", "details": {}}]},
    "/admin/announcements/summary": {"total": 1, "published": 1, "draft": 0, "expired": 0},
    "/admin/announcements": {"total": 1, "items": [{
        "id": "n1", "title": TYPED["announcement"], "content": TYPED["body"], "audience": "students",
        "source_url": "https://hus.vnu.edu.vn/a", "status": "published", "effective_date": NOW}]},
    "/admin/users": {"total": 1, "page": 1, "items": [{
        "id": "u1", "email": "a@example.test", "display_name": TYPED["person"], "role": "student",
        "is_active": True, "email_verified_at": NOW}]},
    "/admin/beta-feedback": {"has_more": False, "reports": [{
        "id": "00000000-0000-4000-8000-000000000009", "status": "new", "page": "gpa", "image_count": 0,
        "preview": TYPED["report"], "created_at": NOW}]},
}

TRANSCRIPT = {"subject": "synthetic-only", "expires_in": 7200, "fetched_at": NOW, "last_synced_at": NOW,
              "profile": {"name": TYPED["person"], "program": "Khoa học dữ liệu", "cohort": "79"},
              "snapshot": {"completeness": "complete", "source_summary": [], "attempts": [
                  {"row_key": "1", "term": "HỌC KỲ 2 - 2025-2026", "code": "CAL1", "name": "Giải tích 1",
                   "credits": 3, "grade10": 8, "letter": "B+", "grade4": 3.5}]}}

BOARD = {
    "status": "ready", "context_revision": "one", "plan_basis": "a" * 64, "blocking_reasons": [],
    "selections": {"track_required": False, "tracks": [], "path_required": False, "paths": []},
    "prerequisite_courses": {},
    "courses": {"completed": [_course("CAL1", "Giải tích 1", "Calculus 1")], "blocked": [],
                "eligible": [_course("ML1", "Học máy", "Machine learning", eligibility_basis="no_prerequisites",
                                     requirement_type="elective", groups=[{
                                         "name": "Tự chọn về kĩ năng phần mềm", "remaining_credits": 3}])]},
    "progress": {"total": {"earned_credits": 3, "required_credits": 120, "remaining_credits": 117},
                 "blocks": [], "choice_groups": []},
    "plan": {"max_credits": 20, "suggested_credits": 3, "course_codes": ["ML1"]},
}


@contextmanager
def open_app(role):
    state = session_payload(role is not None)
    if role == "admin":
        state["account"].update(role="admin", auth_method="local", vnu_subject=None, email="sample@example.test")
    replies = ADMIN if role == "admin" else {"/me/profile": TRANSCRIPT if role else EMPTY_PROFILE,
                                             "/me/course-status": BOARD}

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=state)
        elif path in replies:
            route.fulfill(json=replies[path])
        elif path == "/me/beta-feedback/config":
            route.fulfill(json={"enabled": True})
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/", wait_until="load")
        ready = {None: "auth", "student": "workspace", "admin": "admin"}[role]
        page.wait_for_function("state => document.body?.dataset.authState === state", arg=ready)
        yield page
        browser.close()


def switch(page, language):
    page.locator(f"[data-language-choice={language}]").first.evaluate("button => button.click()")
    page.wait_for_timeout(400)


def leftovers(texts):
    found = []
    for text in texts:
        for value in TYPED.values():
            text = text.replace(value, "")
        for value in ALLOWED:
            text = text.replace(value, "")
        if VIETNAMESE.search(text):
            found.append(text)
    return sorted(set(found))


def visit(page, role):
    """Open every section and return the text seen there; some sections only exist while they are open."""
    seen = []
    if role == "admin":
        for tab in ("curriculum", "crawler", "users", "audit", "beta-feedback", "announcements", "overview"):
            page.locator(f'[data-admin-tab="{tab}"]').evaluate("button => button.click()")
            page.wait_for_timeout(300)
            if tab == "curriculum":
                page.locator(".admin-view-courses-btn").evaluate("button => button.click()")
                page.locator("#admin-curriculum-subtab-revisions").evaluate("button => button.click()")
                page.wait_for_timeout(300)
            seen += page.evaluate(COLLECT)
    elif role == "student":
        for tab in ("profile", "rules", "profile"):
            page.locator(f"#tab-btn-{tab}").evaluate("button => button.click()")
            page.wait_for_timeout(400)
            seen += page.evaluate(COLLECT)
    return seen or page.evaluate(COLLECT)


@pytest.mark.parametrize("role", [None, "student", "admin"])
def test_english_leaves_no_vietnamese_and_vietnamese_returns(role):
    with open_app(role) as page:
        visit(page, role)
        original = visit(page, role)
        for _ in range(2):
            switch(page, "en")
            found = leftovers(visit(page, role))
            assert found == [], "\n".join(found)
            switch(page, "vi")
            # Modules may add text when they draw again, but none of the first text may be lost.
            assert set(original) - set(visit(page, role)) == set()
        assert page.errors == []


def test_english_shows_typed_text_as_written_and_names_courses():
    with open_app("admin") as page:
        switch(page, "en")
        text = "\n".join(visit(page, "admin"))
        for key in ("announcement", "body", "document", "summary", "revision", "person", "reason", "report"):
            assert TYPED[key] in text, key
    with open_app("student") as page:
        switch(page, "en")
        visit(page, "student")
        expect(page.locator("#portal-table")).to_contain_text("Semester 2, 2025-2026")
        expect(page.locator("#portal-table")).to_contain_text("Calculus 1")
        expect(page.locator("#portal-program")).to_have_text("Data Science")


RUN_TIME = [
    ("Hiển thị 1 - 5 trên tổng số 5 sự kiện", "Showing 1–5 of 5 events"),
    ("Hiển thị 1–20 trên tổng số 24 tài liệu", "Showing 1–20 of 24 documents"),
    ("Trang 2 / 3", "Page 2 / 3"),
    ("Mã: khdl_7460108_2022", "ID: khdl_7460108_2022"),
    ("Tổng tín chỉ: 127", "Total credits: 127"),
    ("65 học phần", "65 courses"),
    ("Bắt buộc", "Required"),
    ("Tự chọn", "Elective"),
    ("Sửa quy tắc", "Edit rules"),
    ("Sửa điều kiện tiên quyết môn MAT1001", "Edit the prerequisites of MAT1001"),
    ("Xem học phần chương trình Toán tin", "View the courses of Mathematics and Computer Science"),
    ("6 sinh viên", "6 students"),
    ("1 bảng điểm đầy đủ", "1 complete transcript"),
    ("Đang tắt: Bảo trì", "Off: Bảo trì"),
    ("Tắt Tra cứu HUS", "Turn off HUS lookup"),
    ("Không thể tải danh sách tài liệu: Lỗi kết nối", "Could not load documents: Connection error"),
    ("Lỗi tải nhật ký: HTTP 500", "Could not load the log: HTTP 500"),
    ("Mã sự kiện: #12", "Event ID: #12"),
    ("Dòng 3: Mã học phần không hợp lệ", "Row 3: Invalid course code"),
    ("Danh sách lỗi (2):", "Errors (2):"),
    ("+ [MAT1] Giải tích 1 (4 tín chỉ)", "+ [MAT1] Giải tích 1 (4 credits)"),
    ("Kiểm duyệt tài liệu Quy định đăng ký", "Review document Quy định đăng ký"),
    ("HỌC KỲ 1 - 2024-2025", "Semester 1, 2024-2025"),
    ("Đang tính theo: Khóa luận tốt nghiệp; giả định bạn qua 5 môn đang học.",
     "Based on: Graduation thesis; assuming you pass the 5 course(s) you are taking."),
    ("Đã tạm hoãn MAT4083 (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới do bảng điểm hiện chưa ở giai đoạn tốt nghiệp cuối khóa.",
     "MAT4083 (graduation thesis) is left out of next term: your transcript has not reached the final graduation stage."),
    ("Nếu học được 22 tín chỉ, bạn nên thêm Toán rời rạc (4 tín chỉ), là môn bắt buộc bạn chưa học.",
     "If you can take 22 credits, add Toán rời rạc (4 credits), a required course you have not taken."),
    ("Theo câu trả lời của bạn (ra trường đúng hạn, 18 tín chỉ, thực hành), kỳ tới bạn nên học 7 môn, 18 tín chỉ, trong đó có 4 môn bắt buộc.",
     "Based on your answers (graduate on time, 18 credits, practice), next term take 7 courses, 18 credits, 4 of them required."),
    # The in-page questions and notices.
    ("Phát hành phiên bản", "Publish version"),
    ("Sử dụng phiên bản [rev_1] làm catalog hiện tại?", "Use version [rev_1] as the current catalog?"),
    ("Bạn có chắc chắn muốn khôi phục phiên bản [rev_1] thành bản chạy chính thức thay thế phiên bản hiện tại?",
     "Restore version [rev_1] as the live version, replacing the current one?"),
    ("Quy tắc của môn MAT3507 chưa được lưu.", "The rules of MAT3507 have not been saved."),
    ("Bật lại Kết nối cổng VNU", "Turn on VNU portal connection"),
    ("Lý do (bắt buộc)", "Reason (required)"),
    ("Lỗi từ chối: HTTP 409", "Rejection failed: HTTP 409"),
    # The draft import's checks.
    ("Mã MAT1205E không có trong ngành Toán tin. Môn này thuộc ngành Khoa học máy tính và thông tin.",
     "Code MAT1205E is not in the Mathematics and Computer Science programme. The course belongs to: Computer and Information Science."),
    ("Dòng 4: Mã MAT1205E không có trong ngành Toán tin. Môn này thuộc ngành Toán học, Khoa học dữ liệu.",
     "Row 4: Code MAT1205E is not in the Mathematics and Computer Science programme. The course belongs to: Mathematics, Data Science."),
    ("Mã ABC9999 không có trong ngành Toán tin. Muốn thêm môn mới, hãy nhập gói nguồn HUS JSON đầy đủ.",
     "Code ABC9999 is not in the Mathematics and Computer Science programme. To add a new course, import a complete HUS JSON source package."),
    ("FLF1107 đổi tên: Tiếng Anh B1 → Tiếng Anh B2", "FLF1107 renamed: Tiếng Anh B1 → Tiếng Anh B2"),
    ("FLF1107 đổi số tín chỉ: 5 → 3", "FLF1107 credits changed: 5 → 3"),
    ("FLF1107 đổi môn tiên quyết: MAT1001; MAT1002 | MAT1003 → không có",
     "FLF1107 prerequisites changed: MAT1001; MAT1002 | MAT1003 → none"),
    ("FLF1107 đổi môn tiên quyết: không có → MAT1001", "FLF1107 prerequisites changed: none → MAT1001"),
    ("Chu trình tiên quyết: ['đồ thị vượt giới hạn độ sâu']", "Prerequisite cycle: ['the graph is deeper than the limit']"),
    ("Môn MAT1 tham chiếu mã chưa có: ['MAT9']", "Course MAT1 refers to unknown codes: ['MAT9']"),
    *[(vietnamese, english) for vietnamese, english in (
        ("Cần từ 1 đến 1000 học phần", "Between 1 and 1000 courses are required"),
        ("Học phần phải là một đối tượng", "Each course must be an object"),
        ("Mã học phần không hợp lệ", "Invalid course code"),
        ("Trùng mã học phần: MAT1", "Repeated course code: MAT1"),
        ("Tên học phần không được để trống", "The course name cannot be empty"),
        ("Tín chỉ không hợp lệ: phải là số nguyên từ 1 đến 20", "Invalid credits: a whole number from 1 to 20 is required"),
        ("Điều kiện tiên quyết phải là danh sách", "Prerequisites must be a list"),
        ("Nhóm điều kiện tiên quyết không hợp lệ", "Invalid prerequisite group"),
        ("Mã trùng trong nhóm OR", "Repeated code in an OR group"),
        ("Tệp vượt giới hạn 1 MB", "The file exceeds 1 MB"),
        ("Thiếu cột bắt buộc hoặc trùng tiêu đề cột", "A required column is missing or a column title is repeated"),
        ("Tệp vượt giới hạn 1000 dòng", "The file exceeds 1000 rows"),
        ("Cấu trúc CSV không hợp lệ", "Invalid CSV structure"))],
]


def test_run_time_sentences_translate():
    with open_app(None) as page:
        switch(page, "en")
        for source, english in RUN_TIME:
            assert page.evaluate("text => window.workspaceI18n.translate(text)", source) == english
        # In-page notices share a word with the Announcements tab but mean something else there.
        page.evaluate("""() => document.body.insertAdjacentHTML('beforeend', '<h4 id="admin-ask-title">Thông báo</h4>')""")
        expect(page.locator("#admin-ask-title")).to_have_text("Notice")
        switch(page, "vi")
        for source, _ in RUN_TIME:
            assert page.evaluate("text => window.workspaceI18n.translate(text)", source) == source
