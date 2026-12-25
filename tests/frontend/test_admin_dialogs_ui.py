"""Admin actions ask inside the page: a browser that switched pop-ups off must not leave a dead button."""

import re

import pytest
from playwright.sync_api import expect

from tests.frontend.test_mobile_layout_ui import DESKTOP, PHONE, box, open_app

pytestmark = pytest.mark.ui

COURSES = [{"code": "SYN1000", "name": "Học phần thử nghiệm A", "credits": 3, "prerequisites": []},
           {"code": "SYN2000", "name": "Học phần thử nghiệm B", "credits": 4, "prerequisites": [["SYN1000"]]}]
DRAFT = {"revision_id": "rev_synthetic", "program_id": "khdl_7460108_2022", "version_title": "Synthetic",
         "cohort": "2026", "status": "validated", "is_active": False, "created_at": "2026-12-25T10:00:00Z"}
APPROVED = {**DRAFT, "revision_id": "rev_approved", "status": "approved"}
OLD = {**DRAFT, "revision_id": "rev_old", "status": "published"}
REPLIES = {
    "/admin/catalog-revisions": [DRAFT, APPROVED, OLD],
    "/admin/catalog-revisions/rev_synthetic": {**DRAFT, "payload": {"courses": COURSES}},
    "/admin/catalog-revisions/rev_synthetic/approve": {"status": "approved"},
    "/admin/catalog-revisions/rev_approved/publish": {"status": "published"},
    "/admin/catalog-revisions/rev_old/rollback": {"status": "published"},
    "/admin/catalog-revisions/rev_synthetic/courses/SYN2000/prerequisites": {
        "revision_id": "rev_synthetic", "course_code": "SYN2000", "prerequisites": [], "branched": False},
}


def open_drafts(page):
    # What a browser does after "do not allow this site to ask again".
    page.evaluate("window.prompt = () => null; window.confirm = () => false; window.alert = () => {}")
    page.sent = []
    page.on("request", lambda request: request.method != "GET" and page.sent.append(
        (request.method, request.url.split("/admin/")[-1], request.post_data_json)))
    page.locator('[data-admin-tab="curriculum"]').evaluate("button => button.click()")
    page.locator("#admin-curriculum-subtab-revisions").evaluate("button => button.click()")
    page.locator("#admin-revisions-tbody tr").nth(2).wait_for()


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
def test_edit_rules_opens_with_every_course_of_the_draft(size):
    with open_app("admin", size, replies=REPLIES) as page:
        open_drafts(page)
        page.locator(".btn-rev-rules").first.click()
        editor = page.locator("#admin-prereq-modal")
        expect(editor).to_be_visible()
        picker = page.get_by_label("Học phần cần sửa")
        expect(picker.locator("option")).to_have_text(["SYN1000 · Học phần thử nghiệm A", "SYN2000 · Học phần thử nghiệm B"])
        assert box(page, "#admin-prereq-course-select")["right"] <= box(page, "#admin-prereq-form")["right"] + 1
        picker.select_option("SYN2000")
        expect(page.locator("#admin-prereq-course-name")).to_have_text("Học phần thử nghiệm B")
        expect(editor.locator(".prereq-code-pill")).to_have_text(re.compile("SYN1000"))
        # Unsaved rules are not dropped without asking.
        editor.locator(".prereq-group-header button").click()
        picker.select_option("SYN1000")
        page.locator(".admin-ask-no").click()
        expect(picker).to_have_value("SYN2000")
        page.locator("#admin-prereq-reason").fill("Synthetic")
        page.locator("#admin-prereq-save-btn").click()
        expect(page.locator(".admin-ask")).to_contain_text("Đã cập nhật quy tắc tiên quyết cho môn SYN2000!")
        page.locator(".admin-ask-yes").click()
        expect(page.locator(".admin-ask")).to_have_count(0)
        assert page.sent == [("PUT", "catalog-revisions/rev_synthetic/courses/SYN2000/prerequisites",
                              {"prerequisites": [], "reason": "Synthetic"})]


@pytest.mark.parametrize("button,path", [
    (".btn-approve", "catalog-revisions/rev_synthetic/approve"),
    (".btn-publish", "catalog-revisions/rev_approved/publish"),
    (".btn-rollback", "catalog-revisions/rev_old/rollback")])
def test_review_actions_ask_for_a_reason_in_the_page(button, path):
    with open_app("admin", DESKTOP, replies=REPLIES) as page:
        open_drafts(page)
        action = page.locator("#admin-revisions-tbody " + button)
        action.click()
        expect(page.get_by_role("dialog")).to_contain_text(path.split("/")[1])
        page.keyboard.press("Escape")
        expect(page.locator(".admin-ask")).to_have_count(0)
        action.click()
        reason = page.get_by_label("Lý do (bắt buộc)")
        expect(reason).to_be_focused()
        reason.fill("  a ")
        reason.press("Enter")
        expect(page.get_by_role("alert").filter(has_text="Vui lòng nhập lý do (tối thiểu 3 ký tự).")).to_be_visible()
        assert page.sent == []
        reason.fill(" Synthetic reason ")
        reason.press("Enter")
        expect(page.locator(".admin-ask")).to_have_count(0)
        assert page.sent == [("POST", path, {"reason": "Synthetic reason"})]


def test_course_names_follow_the_language_and_stay_text():
    program = {"program_id": "khdl_7460108_2022", "name": "Khoa học dữ liệu", "total_credits": 127, "course_count": 1,
               "catalog_status": "verified", "cohort": "2022", "source_file": "synthetic.pdf", "source_pages": "1", "notes": []}
    course = {"code": "SYN1000", "name": "Học phần <b>thử</b>", "name_en": "Synthetic course", "credits": 3,
              "block": "core", "requirement_type": "required", "prerequisites": [], "prerequisite_status": "verified"}
    compared = {"summary": {}, "changes": {"added": [course], "removed": [], "modified": [
        {"code": "SYN2000", "field_changes": [{"label": "Tên", "before": "a", "after": "<img src=x>"}]}]}}
    replies = {**REPLIES, "/admin/programs": [program], "/admin/courses": [course],
               "/admin/catalog-revisions/rev_synthetic/diff": compared}
    with open_app("admin", DESKTOP, replies=replies) as page:
        page.locator('[data-admin-tab="curriculum"]').evaluate("button => button.click()")
        page.locator("#admin-programs-tbody button").first.click()
        name = page.locator("#admin-courses-tbody tr td:nth-child(2)")
        expect(name.locator("strong")).to_have_text("Học phần <b>thử</b>")
        page.evaluate("document.querySelector('[data-language-choice=en]').click()")
        expect(name.locator("strong")).to_have_text("Synthetic course")
        expect(name.locator(".admin-sub-text")).to_have_text("Học phần <b>thử</b>")
        page.evaluate("document.querySelector('[data-language-choice=vi]').click()")
        expect(name.locator("strong")).to_have_text("Học phần <b>thử</b>")
        page.locator("#admin-curriculum-detail-back").click()
        open_drafts(page)
        page.locator("#admin-revisions-tbody tr").first.get_by_role("button", name="So sánh").click()
        expect(page.locator(".diff-item-added")).to_contain_text("[SYN1000] Học phần <b>thử</b>")
        expect(page.locator(".diff-val-after")).to_have_text('"<img src=x>"')
