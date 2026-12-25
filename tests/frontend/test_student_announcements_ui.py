"""Exercise the header announcements bell through the real announcement APIs."""

from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from app.main import app
from tests.frontend.presentation_fixture import click_header_control, common_route

pytestmark = pytest.mark.ui

SOURCE_URL = "https://hus.vnu.edu.vn/"
ORIGIN = "http://127.0.0.1:8000/"
DESKTOP = {"width": 1280, "height": 800}
PHONE = {"width": 360, "height": 740}
LONG_TITLE = "Quy định đăng ký học phần học kỳ II dành cho sinh viên toàn trường " * 3
LONG_CONTENT = "\n\n".join(
    f"Đoạn {number}. " + "Sinh viên đọc kỹ hướng dẫn trước khi đăng ký. " * 8 for number in range(1, 13))
UNBROKEN = "https://hus.vnu.edu.vn/" + "a" * 200


@pytest.fixture
def notices(verified_client, fake_accounts, monkeypatch):
    """Create notices through the admin API; return (create, publish, sign in a student)."""
    monkeypatch.setattr("app.announcements.service._mem_announcements", {})
    for session in fake_accounts.sessions.values():
        session["role"] = "admin"

    def publish(announcement_id):
        assert verified_client.post(f"/admin/announcements/{announcement_id}/publish").status_code == 200

    def create(title, content="Lịch học mới", *, audience="students", published=True):
        response = verified_client.post("/admin/announcements", json={
            "title": title, "content": content, "source_url": SOURCE_URL, "audience": audience,
        })
        assert response.status_code == 201, response.text
        if published:
            publish(response.json()["id"])
        return response.json()["id"]

    with TestClient(app, base_url=ORIGIN) as student:
        fake_accounts.issue(student, owner="announcements-student")
        yield create, publish, student


@pytest.fixture
def open_dashboard(notices):
    """Open the static dashboard; `state` counts calls and can fail the next one."""
    student = notices[2]
    state = {"calls": [], "fail_once": False, "errors": []}

    def intercept(route):
        url = urlsplit(route.request.url)
        if url.path == "/academic/announcements":
            state["calls"].append(url.query)
            if state["fail_once"]:
                state["fail_once"] = False
                route.fulfill(status=503, json={"detail": "storage_unavailable"})
                return
            response = student.get(f"{url.path}?{url.query}")
            assert response.headers["cache-control"] == "private, no-store"
            route.fulfill(status=response.status_code, json=response.json())
        elif url.path == "/auth/session":
            response = student.get(url.path)
            route.fulfill(status=response.status_code, json=response.json())
        elif url.path.startswith("/me/") and url.path != "/me/sessions":
            route.fulfill(json={})
        elif not common_route(route):
            route.abort()

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError:
            browser = playwright.chromium.launch(channel="chrome", headless=True)

        def open_page(viewport=DESKTOP):
            page = browser.new_page(viewport=viewport, reduced_motion="reduce")
            page.on("pageerror", lambda error: state["errors"].append(str(error)))
            page.route("**/*", intercept)
            with page.expect_response("**/academic/announcements?audience=students"):
                page.goto(f"{ORIGIN}#dashboard")
            return page

        with browser:
            yield open_page, state
    assert not state["errors"], state["errors"]


def open_bell(page):
    with page.expect_response("**/academic/announcements?audience=students"):
        page.locator("#announcement-bell-btn").click()
    expect(page.locator("#announcement-panel")).to_be_visible()


def row(page, title):
    return page.locator("#announcement-list .announcement-item").filter(has_text=title.strip())


def test_bell_shows_published_student_notices(notices, open_dashboard):
    create, publish, _ = notices
    open_page, state = open_dashboard
    title = "Thông báo học bổng"
    draft = create(title, "Lịch học mới\nThông tin chi tiết", published=False)
    create("Thông báo giảng viên", audience="faculty")
    page = open_page(PHONE)
    panel = page.locator("#announcement-panel")
    items = page.locator("#announcement-list .announcement-item")
    expect(page.locator("#student-announcements")).to_have_count(0)
    expect(panel).to_be_hidden()
    expect(items).to_have_count(0)

    publish(draft)
    create("Thông báo toàn trường", audience="all")
    open_bell(page)
    expect(items).to_have_count(2)
    expect(row(page, title)).to_contain_text("Thông tin chi tiết")
    expect(row(page, "Thông báo toàn trường")).to_be_visible()
    expect(panel.get_by_text("Thông báo giảng viên")).to_have_count(0)
    expect(panel.get_by_role("link", name="Nguồn văn bản").first).to_have_attribute("href", SOURCE_URL)
    expect(page.locator("#student-announcements")).to_have_count(0)
    expect(page.locator("#announcement-list")).not_to_have_attribute("aria-live", "polite")

    page.keyboard.press("Escape")
    state["fail_once"] = True
    open_bell(page)
    failure = page.locator("#announcement-empty")
    expect(failure).to_contain_text("Không tải được thông báo.")
    expect(items).to_have_count(2)
    page.keyboard.press("Escape")
    open_bell(page)
    expect(failure).to_be_hidden()
    assert set(state["calls"]) == {"audience=students"}

    page.evaluate("window.systemAuth.expire()")
    expect(page.locator("#announcement-bell")).to_be_hidden()
    expect(items).to_have_count(0)


def test_long_notice_is_shortened_and_opens_in_a_reading_window(notices, open_dashboard):
    create, _, _ = notices
    open_page, _ = open_dashboard
    markup = "<img src=x onerror=alert(1)>"
    create("Tin một dòng", "Nghỉ học ngày mai.")
    create("Tin nhiều đoạn ngắn", "Một\nHai\nBa")
    create("Tin thứ tư", "Một\nHai\nBa\nBốn")
    create(LONG_TITLE.strip(), f"{markup}\n\n{LONG_CONTENT}")
    assert len(LONG_CONTENT) > 4000
    page = open_page()
    count = page.locator("#announcement-bell-count")
    expect(count).to_have_text("4")
    open_bell(page)

    long_row, fourth = row(page, LONG_TITLE), row(page, "Tin thứ tư")
    more = long_row.get_by_role("button", name=f"Xem thêm: {LONG_TITLE.strip()}")
    expect(more).to_be_visible()
    expect(more).to_have_attribute("aria-haspopup", "dialog")
    expect(fourth.locator(".announcement-more")).to_be_visible()
    for short in ("Tin một dòng", "Tin nhiều đoạn ngắn"):
        expect(row(page, short).locator(".announcement-more")).to_be_hidden()
    lines = long_row.locator("strong, p").evaluate_all(
        "nodes => nodes.map(n => Math.round(n.clientHeight / parseFloat(getComputedStyle(n).lineHeight)))")
    assert lines == [2, 3]

    # The head stays while only the list scrolls.
    head = page.locator(".announcement-panel-head")
    before = head.bounding_box()
    scrolled = page.locator("#announcement-list").evaluate("list => (list.scrollTop = list.scrollHeight)")
    assert scrolled > 0
    assert head.bounding_box() == before
    assert page.locator("#announcement-panel").evaluate("panel => panel.scrollTop") == 0

    reader = page.locator("#announcement-reader")
    more.click()
    expect(reader).to_be_visible()
    expect(page.get_by_role("dialog", name=LONG_TITLE.strip())).to_be_visible()
    expect(count).to_have_text("3")
    expect(long_row).not_to_have_class("announcement-item is-unread")
    expect(page.locator("#announcement-list .is-unread")).to_have_count(3)
    text = page.locator("#announcement-reader-text")
    assert text.text_content() == f"{markup}\n\n{LONG_CONTENT}".strip()
    expect(reader.locator("img")).to_have_count(0)
    expect(reader.get_by_role("link", name="Nguồn văn bản")).to_have_attribute("href", SOURCE_URL)
    box = reader.bounding_box()
    assert box["width"] == 680 and box["height"] <= DESKTOP["height"] * 0.8 + 1, box
    close = page.locator("#announcement-reader-close")
    close_box = close.bounding_box()
    assert reader.locator(".announcement-reader-body").evaluate(
        "body => (body.scrollTop = body.scrollHeight)") > 0
    assert close.bounding_box() == close_box

    # A reload of the list and a language change leave the window open and translated.
    with page.expect_response("**/academic/announcements?audience=students"):
        page.evaluate("""() => {
            const now = Date.now(); Date.now = () => now + 61000;
            document.dispatchEvent(new CustomEvent('workspace:navigate', {detail: 'tab-dashboard'}));
        }""")
    page.evaluate("window.workspaceI18n.setLanguage('en'); "
                  "document.dispatchEvent(new CustomEvent('workspace:language-change'))")
    expect(reader).to_be_visible()
    expect(close).to_have_attribute("aria-label", "Close announcement")
    expect(reader.get_by_role("link", name="Source document")).to_be_visible()

    # A click inside keeps everything; one Escape closes only the reading window.
    text.click()
    expect(reader).to_be_visible()
    page.keyboard.press("Escape")
    expect(reader).to_be_hidden()
    expect(page.locator("#announcement-panel")).to_be_visible()
    english_more = long_row.get_by_role("button", name=f"Read more: {LONG_TITLE.strip()}")
    expect(english_more).to_be_focused()

    english_more.press("Enter")
    expect(reader).to_be_visible()
    page.mouse.click(10, DESKTOP["height"] - 10)  # The backdrop.
    expect(reader).to_be_hidden()
    expect(page.locator("#announcement-panel")).to_be_visible()
    expect(english_more).to_be_focused()

    english_more.click()
    close.click()
    expect(reader).to_be_hidden()
    expect(english_more).to_be_focused()
    expect(count).to_have_text("3")
    page.keyboard.press("Escape")
    expect(page.locator("#announcement-panel")).to_be_hidden()

    # Read state survives a reload; "Mark as read" still marks all.
    page.reload()
    expect(count).to_have_text("3")
    open_bell(page)
    page.locator("#announcement-mark-read").click()
    expect(count).to_be_hidden()

    # Sign-out closes the window and empties it.
    row(page, LONG_TITLE).locator(".announcement-more").click()
    expect(reader).to_be_visible()
    page.evaluate("window.systemAuth.expire()")
    expect(reader).to_be_hidden()
    expect(page.locator("#announcement-reader-title")).to_have_text("")
    expect(text).to_have_text("")


def test_bell_and_reading_window_fit_a_phone(notices, open_dashboard):
    create, _, _ = notices
    open_page, _ = open_dashboard
    create(UNBROKEN[:250], f"{UNBROKEN}\n{LONG_CONTENT}")
    create("Tin vừa một dòng trên máy tính", "Sinh viên nộp hồ sơ tại phòng đào tạo trong giờ hành chính. " * 2)
    page = open_page()
    open_bell(page)
    wide = row(page, "Tin vừa").locator(".announcement-more")
    expect(wide).to_be_hidden()

    # Narrowing the window cuts the text, so the button appears.
    page.set_viewport_size({"width": 260, "height": 700})
    expect(wide).to_be_visible()
    page.set_viewport_size(PHONE)
    click_header_control(page, '[data-language-choice="en"]')
    open_bell(page)

    def fits(selector):
        return page.locator(selector).evaluate("""node => {
            const box = node.getBoundingClientRect();
            return box.left >= 0 && box.right <= innerWidth && box.bottom <= innerHeight
              && [node, ...node.querySelectorAll('ul, div')].every(n => n.scrollWidth <= n.clientWidth);
        }""")

    assert fits("#announcement-panel")
    expect(page.locator("#announcement-panel-title")).to_have_text("Academic announcements")
    expect(page.locator("#announcement-mark-read")).to_have_text("Mark as read")
    row(page, UNBROKEN[:60]).get_by_role("button", name="Read more").click()
    expect(page.locator("#announcement-reader")).to_be_visible()
    assert fits("#announcement-reader")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
