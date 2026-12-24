"""Phone layout of the static frontend, measured in a real browser with synthetic data."""

from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

PHONE = (390, 664)
DESKTOP = (1440, 900)


@contextmanager
def open_app(role=None, size=PHONE):
    state = session_payload(role is not None)
    if role == "admin":
        state["account"].update(role="admin", auth_method="local", email="sample@example.test")

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=state)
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
        page = browser.new_page(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce")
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
