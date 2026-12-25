"""Phone layout of the static frontend, measured in a real browser with synthetic data."""

from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

PHONE = (390, 664)
LANDSCAPE = (844, 390)
DESKTOP = (1440, 900)


@contextmanager
def open_app(role=None, size=PHONE, *, replies=None, touch=False):
    state = session_payload(role is not None)
    if role == "admin":
        state["account"].update(role="admin", auth_method="local", email="sample@example.test")

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=state)
        elif path in (replies or {}):
            route.fulfill(json=replies[path])
        elif path == "/me/profile":
            route.fulfill(json=EMPTY_PROFILE)
        elif path == "/me/beta-feedback/config":
            route.fulfill(json={"enabled": True})
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce",
                                has_touch=touch, is_mobile=touch)
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/", wait_until="commit")
        ready = {None: "auth", "student": "workspace", "admin": "admin"}[role]
        page.wait_for_function("state => document.body?.dataset.authState === state", arg=ready)
        yield page
        browser.close()


def box(page, selector):
    return page.locator(selector).evaluate("node => node.getBoundingClientRect().toJSON()")


def open_admin_dialog(page, tab, dialog):
    page.locator(f'[data-admin-tab="{tab}"]').evaluate("button => button.click()")
    page.evaluate("id => document.getElementById(id).showModal()", dialog)


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
@pytest.mark.parametrize("tab,dialog", [("announcements", "admin-ann-modal"), ("curriculum", "admin-import-modal")])
def test_admin_notice_icon_keeps_a_text_size(tab, dialog, size):
    with open_app("admin", size) as page:
        open_admin_dialog(page, tab, dialog)
        icon = box(page, f"#{dialog} .admin-disclaimer-icon")
        text = box(page, f"#{dialog} .admin-disclaimer > div")
        assert 14 <= icon["width"] <= 24
        assert icon["right"] <= text["left"]


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
def test_document_review_stacks_only_on_phones(size):
    with open_app("admin", size) as page:
        open_admin_dialog(page, "crawler", "admin-doc-review-modal")
        preview, form = box(page, "#admin-doc-preview-pane"), box(page, "#admin-doc-meta-form")
        if size == PHONE:
            assert preview["bottom"] <= form["top"]
            assert form["width"] >= 260
        else:
            assert preview["right"] <= form["left"]
            assert preview["width"] > form["width"]


def test_login_introduction_sits_above_the_card():
    with open_app() as page:
        heading, card = box(page, ".auth-intro h2"), box(page, ".auth-card")
        assert heading["bottom"] <= card["top"]
        assert box(page, ".auth-feature-list")["top"] >= card["bottom"]
        # The sign-in button must stay reachable without scrolling.
        assert box(page, "#auth-login-form button[type=submit]")["bottom"] <= PHONE[1]


def test_student_account_controls_use_the_compact_menu():
    with open_app("student") as page:
        toggle, logout = page.locator("#system-menu-toggle"), page.locator("#system-logout")
        expect(toggle).to_be_visible()
        expect(logout).to_be_hidden()
        assert box(page, ".app-header")["height"] <= 80
        toggle.click()
        expect(logout).to_be_visible()
        page.locator('[data-theme-choice="dark"]').click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.keyboard.press("Escape")
        expect(logout).to_be_hidden()

        page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
        expect(toggle).to_be_hidden()
        expect(logout).to_be_visible()


def test_student_tabs_share_one_row_above_the_content():
    with open_app("student") as page:
        for tab in page.locator(".nav-tabs .tab-btn").evaluate_all("nodes => nodes.map(node => node.id)"):
            page.locator(f"#{tab}").click()
            assert box(page, ".nav-tabs")["height"] <= 60, tab
            assert box(page, ".tab-panel.active")["top"] <= PHONE[1] * 0.4, tab
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), tab


def test_deep_link_scrolls_the_active_tab_into_view():
    with open_app("student") as page:
        page.goto("http://127.0.0.1:8000/#lookup")
        page.wait_for_function("""() => {
          const tab = document.getElementById('tab-btn-lookup').getBoundingClientRect();
          const row = document.querySelector('.nav-tabs').getBoundingClientRect();
          return tab.left >= row.left - 1 && tab.right <= row.right + 1;
        }""", timeout=3000)
        assert page.evaluate("scrollY") == 0


def test_beta_button_never_covers_phone_content():
    with open_app("student") as page:
        launch = page.get_by_role("button", name="Báo lỗi beta")
        expect(launch).to_be_visible()
        for tab in ("tab-btn-rules", "tab-btn-lookup"):
            page.locator(f"#{tab}").click()
            page.evaluate("scrollTo(0, 0)")
            button, header = box(page, ".beta-launch"), box(page, ".app-header")
            assert button["bottom"] <= header["bottom"], tab
            assert button["right"] <= box(page, "#system-menu-toggle")["left"], tab
            assert button["left"] >= box(page, ".brand")["right"], tab
        page.locator("#tab-btn-dashboard").click()
        page.evaluate("scrollTo(0, 400)")
        assert box(page, ".beta-launch")["bottom"] <= 0
        page.evaluate("scrollTo(0, 0)")
        launch.click()
        expect(page.get_by_role("dialog", name="Báo lỗi beta")).to_be_visible()


@pytest.mark.parametrize("width", [360, 390, 768])
def test_beta_button_makes_room_for_another_header_button(width):
    with open_app("student", (width, 664)) as page:
        expect(page.locator(".beta-launch")).to_be_visible()
        page.locator("#system-menu-toggle").evaluate("""menu => {
          document.getElementById('announcement-bell')?.remove();
          const bell = document.createElement('button');
          bell.id = 'extra-header-button';
          bell.style.cssText = 'width:40px;height:40px;padding:0;flex-shrink:0';
          menu.parentElement.prepend(bell);
        }""")
        row = [box(page, target) for target in (".brand", "#extra-header-button", ".beta-launch", "#system-menu-toggle")]
        assert all(left["right"] <= right["left"] for left, right in zip(row, row[1:])), row
        assert box(page, ".app-header")["height"] <= 80


def test_beta_button_floats_where_the_page_has_no_account_menu():
    # The React frontend mounts the same module without this header.
    with open_app("student") as page:
        expect(page.locator(".beta-launch")).to_be_visible()
        page.evaluate("""async () => {
          document.querySelector('.app-header').remove();
          const {mountBetaStudent} = await import('/static/beta-feedback.mjs');
          mountBetaStudent(document.body, {lang: 'vi', csrf: () => ''});
        }""")
        expect(page.locator(".beta-launch")).to_be_visible()
        assert page.locator(".beta-launch").evaluate("node => getComputedStyle(node).position") == "fixed"


def test_lookup_conversation_fills_half_the_phone_screen():
    with open_app("student") as page:
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#lookup-question")).to_be_enabled()
        assert box(page, "#lookup-messages")["height"] >= PHONE[1] / 2
        assert box(page, "#lookup-send")["bottom"] <= PHONE[1]
        for control in ("#lookup-major", "#lookup-history-toggle", "#lookup-new-chat"):
            expect(page.locator(control)).to_be_visible()
        expect(page.get_by_role("button", name="+ Đoạn chat mới", exact=True)).to_be_visible()


def test_lookup_picker_shows_the_longest_program_name():
    with open_app("student", touch=True) as page:
        page.locator("#tab-btn-lookup").click()
        picker = page.locator("#lookup-major")
        expect(picker).to_be_enabled()
        picker.select_option("computer_science")
        # A select reports no overflow, so compare it with its own content width.
        assert picker.evaluate("""node => {
          const wanted = node.cloneNode(true);
          wanted.style.cssText = 'position:absolute;width:max-content;min-width:0;max-width:none';
          wanted.replaceChildren(node.selectedOptions[0].cloneNode(true));
          node.after(wanted);
          const width = wanted.offsetWidth;
          wanted.remove();
          return node.offsetWidth >= width;
        }""")


def transcript(terms=7):
    grades = {"credits": "3", "grade10": "8.7", "letter": "A", "grade4": "3.7"}
    attempts = [{"code": f"MAT12{term}{row}E", "name": "Phương trình đạo hàm riêng ứng dụng", "row_key": f"{term}-{row}",
                 "term": f"HỌC KỲ {term % 2 + 1} - {2022 + term // 2}-{2023 + term // 2}", **grades}
                for term in range(terms) for row in range(3)]
    return {"/me/profile": {**EMPTY_PROFILE, "subject": "synthetic-only", "expires_in": 7200,
                            "profile": {"program": "Synthetic program", "cohort": "2022"},
                            "snapshot": {"completeness": "complete", "attempts": attempts}}}


def test_semester_charts_fit_the_phone():
    with open_app("student", replies=transcript()) as page:
        for chart in ("#analytics-trend", "#analytics-trend4"):
            expect(page.locator(f"{chart} .chart-point")).to_have_count(7)
            assert page.locator(chart).evaluate("node => node.scrollWidth <= node.clientWidth"), chart
            labels = page.locator(f"{chart} .chart-term").evaluate_all(
                "nodes => nodes.map(node => node.getBoundingClientRect().toJSON())")
            assert len(labels) == 7
            assert all(left["right"] <= right["left"] for left, right in zip(labels, labels[1:])), chart
        expect(page.locator("#analytics-trend .chart-term").first).to_have_text("HK122–23")


@pytest.mark.parametrize("table", ["analytics-detail-table", "portal-table"])
def test_transcript_grades_show_without_sideways_scrolling(table):
    with open_app("student", replies=transcript()) as page:
        if table == "portal-table":
            page.locator("#tab-btn-profile").click()
        else:
            page.locator("#analytics-trend .chart-point").first.click()
        grade = page.locator(f"#{table} tbody tr:not(.portal-term):not(.analytics-detail-term) td:last-child").first
        expect(grade).to_have_text("3.7")
        scroller = page.locator(f"div:has(> #{table})")
        assert scroller.evaluate("node => node.scrollWidth <= node.clientWidth")
        name = page.locator(f"#{table} td:nth-child(2)").first.bounding_box()
        assert name["width"] >= 100
        expect(page.locator("#analytics-detail-hint")).to_have_count(0)


def course_board():
    def courses(prefix, count, **extra):
        return [{"code": f"{prefix}{n}", "name": f"Môn {prefix}{n}", "name_en": None, "credits": 3,
                 "requirement_type": "required", "counted_in_total": True, "groups": [], "reasons": [],
                 "suggested": False, **extra} for n in range(count)]
    follow_up = {"eligibility_basis": "study_ahead", "prerequisite_clauses": [["DONE39"]]}
    return {**transcript(1), "/me/course-status": {
        "status": "ready", "can_plan": True, "context_revision": "synthetic", "blocking_reasons": [],
        "catalog_status": "verified", "selections": {}, "prerequisite_courses": {},
        "courses": {"completed": courses("DONE", 40), "eligible": courses("OPEN", 20, **follow_up),
                    "blocked": courses("WAIT", 20)},
        "progress": {"total": {"earned_credits": 3, "required_credits": 120, "remaining_credits": 117}},
        "plan": {"max_credits": 20, "suggested_credits": 0, "course_codes": [], "offering_status": "unknown"}}}


def test_course_groups_fold_on_phones():
    with open_app("student", replies=course_board()) as page:
        page.locator("#tab-btn-rules").click()
        cards, groups = page.locator(".course-status-card"), page.locator(".course-status-column summary")
        expect(groups).to_have_count(3)
        expect(cards.first).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollHeight") <= 5 * PHONE[1]
        groups.nth(1).click()
        expect(page.locator("[data-course-code=OPEN0]")).to_be_visible()
        # Tapping a course opens the group that holds its prerequisite.
        page.locator("[data-course-code=OPEN0]").click()
        expect(page.locator("[data-course-code=DONE39]")).to_be_in_viewport()
        # A redraw keeps the opened group; a search shows matches from every group.
        page.evaluate("window.workspaceI18n.setLanguage?.('en')")
        expect(page.locator("[data-course-code=OPEN0]")).to_be_visible()
        page.locator(".course-status-search input").fill("WAIT7")
        expect(page.locator("[data-course-code=WAIT7]")).to_be_visible()


def test_course_groups_stay_open_on_desktop():
    with open_app("student", DESKTOP, replies=course_board()) as page:
        page.locator("#tab-btn-rules").click()
        expect(page.locator("[data-course-code=DONE0]")).to_be_visible()
        expect(page.locator(".course-status-column summary")).to_have_count(0)


def test_course_badges_are_readable_on_phones():
    with open_app("student", replies=course_board()) as page:
        page.locator("#tab-btn-rules").click()
        sizes = page.locator(".course-status-column :is(h3 span, .course-status-badge)").evaluate_all(
            "nodes => nodes.map(node => parseFloat(getComputedStyle(node).fontSize))")
        assert len(sizes) > 80 and min(sizes) >= 12


@pytest.mark.parametrize("role", [None, "student", "admin"])
def test_touch_fields_are_large_enough_to_avoid_ios_zoom(role):
    with open_app(role, touch=True) as page:
        small = page.locator("input:not([type=checkbox], [type=radio], [type=range], [type=file]), select, textarea").evaluate_all(
            "nodes => nodes.filter(node => parseFloat(getComputedStyle(node).fontSize) < 16).map(node => node.id || node.name)")
        assert small == []


def test_account_search_text_clears_its_icon():
    with open_app("admin") as page:
        page.locator('[data-admin-tab="users"]').evaluate("button => button.click()")
        text_start = page.locator("#admin-query").evaluate(
            "node => node.getBoundingClientRect().left + parseFloat(getComputedStyle(node).paddingLeft)")
        assert text_start >= box(page, "#admin-search-form .admin-search-icon")["right"] + 4


def test_announcement_audience_field_is_readable_on_phones():
    with open_app("admin") as page:
        open_admin_dialog(page, "announcements", "admin-ann-modal")
        assert box(page, "#admin-ann-input-audience")["width"] >= 200
        assert box(page, "#admin-ann-input-effective")["right"] <= box(page, "#admin-ann-form")["right"] + 1


def test_admin_tables_say_they_scroll_sideways():
    # Phones show cards instead; the hint is for tablets, where the table still scrolls.
    with open_app("admin", (900, 700)) as page:
        page.locator('[data-admin-tab="curriculum"]').evaluate("button => button.click()")
        frame = page.locator(".admin-table-container:has(#admin-programs-table)")
        hint = "node => getComputedStyle(node, '::before').content"
        assert "Vuốt ngang" in frame.evaluate(hint)
        page.set_viewport_size({"width": DESKTOP[0], "height": DESKTOP[1]})
        assert frame.evaluate(hint) == "none"


def test_landscape_phone_uses_the_compact_header():
    with open_app("student", LANDSCAPE) as page:
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#system-menu-toggle")).to_be_visible()
        assert box(page, ".app-header")["height"] <= 80
        assert box(page, ".beta-launch")["bottom"] <= box(page, ".app-header")["bottom"]


def test_lookup_conversation_stays_on_a_landscape_phone():
    with open_app("student", LANDSCAPE) as page:
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#lookup-question")).to_be_enabled()
        assert box(page, "#lookup-messages")["height"] >= LANDSCAPE[1] / 3
        assert box(page, "#lookup-send")["bottom"] <= LANDSCAPE[1]


def test_lookup_scrolls_to_the_question_box_in_a_wide_short_window():
    with open_app("student", (1024, 400)) as page:
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#lookup-question")).to_be_enabled()
        assert box(page, "#lookup-messages")["height"] >= 120
        page.mouse.move(600, 200)
        page.mouse.wheel(0, 2000)
        page.wait_for_function("document.querySelector('#lookup-send').getBoundingClientRect().bottom <= innerHeight", timeout=5000)
