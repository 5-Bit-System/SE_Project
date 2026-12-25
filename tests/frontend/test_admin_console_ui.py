"""Admin console layout: hidden titles, phone table cards, badges, the warning icon and source PDF links."""

import pytest
from playwright.sync_api import expect

from tests.frontend.test_mobile_layout_ui import DESKTOP, PHONE, box, open_app

pytestmark = pytest.mark.ui

PROGRAMS = [{"program_id": program, "name": "Chương trình thử nghiệm " + program, "cohort": "2022",
             "total_credits": 127, "course_count": 1, "catalog_status": status, "source_file": "x/sample.pdf"}
            for program, status in (("khdl_7460108_2022", "verified"), ("khmtt_7480113qtd_2022", "draft_unverified"),
                                    ("toan_hoc_7460101_2022", "verified"), ("toan_tin_7460117_2022", "verified"))]
COURSES = [{"code": "SYN1000", "name": "Học phần thử nghiệm", "credits": 3, "block": "general",
            "requirement_type": "required", "suggested_term": 1, "prerequisites": [["SYN0001"]],
            "prerequisite_status": "verified"}]
REPLIES = {
    "/admin/programs": PROGRAMS,
    "/admin/courses": COURSES,
    "/admin/announcements": {"total": 1, "items": [{
        "id": 1, "title": "Thông báo thử nghiệm", "content": "Nội dung", "source_url": "https://example.invalid/a",
        "audience": "students", "effective_date": "2026-12-01", "expiry_date": None, "status": "published"}]},
    "/admin/audit-logs": {"total": 1, "items": [{
        "id": "a1", "created_at": "2026-12-25T10:00:00Z", "actor_email": "sample@example.test",
        "action": "admin:announcement:publish", "target_type": "announcement", "target_id": "1",
        "summary": "Synthetic", "result": "ok"}]},
}
SOURCES = {
    "khdl_7460108_2022": "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2",
    "khmtt_7480113qtd_2022": "bc070d7ae3713f77c36817d960b73dec53dcdeacda5e25e557c37a732abe09ab",
    "toan_hoc_7460101_2022": "e6e33a8a489f7ab77f3db0c727cc4c837ba86f8f17a7eae17c9da08d3c066bd0",
    "toan_tin_7460117_2022": "6c19e390ba61c1766e2826b055fe39b3987db25ef707263f60ce337347d87df8",
}
TABS = ("overview", "curriculum", "crawler", "users", "audit", "beta-feedback", "announcements")


def show(page, tab):
    page.locator(f'[data-admin-tab="{tab}"]').evaluate("button => button.click()")


def hidden_from_sight(locator):
    size = locator.evaluate("node => node.closest('.sr-only, .beta-admin-heading')?.getBoundingClientRect().toJSON()")
    return size is not None and size["width"] <= 1 and size["height"] <= 1


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
def test_section_titles_are_only_for_screen_readers_and_buttons_stay(size):
    with open_app("admin", size, replies=REPLIES) as page:
        assert hidden_from_sight(page.locator("#admin-heading"))
        assert hidden_from_sight(page.locator(".admin-header-desc"))
        expect(page.locator(".app-header .admin-status-pill")).to_be_visible()
        for tab in TABS:
            show(page, tab)
            for title in page.locator(f"#admin-panel-{tab} > .sr-only h3, #admin-curriculum-list-view:visible > .sr-only h3").all():
                assert hidden_from_sight(title), tab
        for tab, button in (("overview", "#admin-overview-refresh"), ("crawler", "#admin-docs-refresh-btn"),
                            ("users", "#admin-create-admin-btn"), ("audit", "#admin-audit-refresh-btn"),
                            ("announcements", "#admin-ann-create-btn")):
            show(page, tab)
            expect(page.locator(button)).to_be_visible()
        show(page, "crawler")
        expect(page.locator("#admin-panel-crawler").get_by_role("button", name="Làm mới danh sách tài liệu")).to_have_count(1)
        page.locator("#admin-heading").focus()
        expect(page.locator("#admin-heading")).to_be_focused()


def test_phone_header_is_one_row():
    with open_app("admin", PHONE) as page:
        assert box(page, ".app-header")["height"] <= 80


@pytest.mark.parametrize("size", [(360, 740), PHONE])
def test_phone_tables_are_labelled_cards(size):
    with open_app("admin", size, replies=REPLIES) as page:
        for tab, table, action in (("curriculum", "#admin-programs-table", ".admin-view-courses-btn"),
                                   ("audit", "#admin-audit-table", "button[data-audit-id]"),
                                   ("announcements", "#admin-ann-table", ".admin-ann-btn-delete")):
            show(page, tab)
            button = page.locator(f"{table} {action}").first
            expect(button).to_be_visible()
            frame = page.locator(f".admin-table-container:has({table})")
            assert frame.evaluate("node => node.scrollWidth <= node.clientWidth + 1"), table
            assert button.bounding_box()["height"] >= 40, table
            badge = page.locator(f"{table} .admin-status-badge").first
            assert badge.bounding_box()["height"] <= 40, table
            assert page.locator(f"{table} tbody td").first.evaluate("node => getComputedStyle(node, '::before').content") != "none"
            expect(page.locator(table)).to_have_attribute("role", "table")
        show(page, "curriculum")
        cell = page.locator("#admin-programs-table tbody tr").first.locator("td").nth(3)
        expect(cell).to_have_attribute("data-label", "Tín chỉ")
        page.evaluate("document.querySelector('[data-language-choice=en]').click()")
        header = page.locator("#admin-programs-table thead th").nth(3)
        expect(header).not_to_have_text("Tín chỉ")
        expect(cell).to_have_attribute("data-label", header.text_content().strip())


@pytest.mark.parametrize("size", [(768, 1024), (1024, 768), DESKTOP])
def test_wide_tables_keep_badges_on_one_line_and_actions_in_view(size):
    with open_app("admin", size, replies=REPLIES) as page:
        show(page, "announcements")
        assert page.locator("#admin-ann-table .admin-status-badge").bounding_box()["height"] <= 40
        frame = page.locator(".admin-table-container:has(#admin-ann-table)").bounding_box()
        action = page.locator("#admin-ann-table .admin-ann-btn-delete").bounding_box()
        assert action["x"] + action["width"] <= frame["x"] + frame["width"] + 1


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
def test_programme_detail_icon_notice_and_source_pdf(size):
    with open_app("admin", size, replies=REPLIES) as page:
        show(page, "curriculum")
        for index, program in enumerate(PROGRAMS):
            page.locator(".admin-view-courses-btn").nth(index).click()
            expect(page.locator("#admin-detail-source-file")).to_have_attribute(
                "href", "/hus/sources/" + SOURCES[program["program_id"]])
            notice = page.locator(".provenance-disclaimer")
            if program["catalog_status"] == "draft_unverified":
                expect(notice).to_be_visible()
                icon = notice.locator(".badge-icon").bounding_box()
                assert icon["width"] == 16 and icon["height"] == 16
            else:
                expect(notice).to_be_hidden()
            page.locator("#admin-curriculum-detail-back").click()
