"""Header announcements panel must paint above the page at every auth state.

The header carries a backdrop-filter (its own stacking context). Without a
positive z-index the page body, isolated in motion.css, paints over the open
announcement panel even though `.announcement-panel` itself sets `z-index: 60`.
"""

import os

from playwright.sync_api import sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.presentation_fixture import click_header_control, common_route

ANNOUNCEMENTS = [
    {
        "id": "ann-1",
        "title": "Lịch đăng ký học phần",
        "content": "Sinh viên đăng ký học phần trước 17h ngày 30/12/2026.",
        "effective_date": "2026-12-20T08:00:00+07:00",
        "source_url": "https://hus.vnu.edu.vn/",
    },
    {
        "id": "ann-2",
        "title": "Thông báo thi cuối kỳ",
        "content": "Xem lịch thi chính thức trên cổng đào tạo VNU.",
        "effective_date": "2026-12-18T08:00:00+07:00",
        "source_url": None,
    },
]


def _session(role):
    payload = session_payload()
    payload["account"]["role"] = role
    if role == "admin":
        payload["account"]["email"] = "synthetic-admin@example.test"
    return payload


def _top_is_panel(page):
    """Return True when the visual topmost node inside the panel is the panel."""
    return page.evaluate("""() => {
      const panel = document.getElementById('announcement-panel');
      const rect = panel.getBoundingClientRect();
      const points = [
        [rect.left + rect.width / 2, rect.top + rect.height / 2],
        [rect.left + 16, rect.top + 16],
        [rect.right - 16, rect.bottom - 16],
      ];
      return points.every(([x, y]) => {
        const hit = document.elementFromPoint(x, y);
        return Boolean(hit) && (hit === panel || panel.contains(hit));
      });
    }""")


def _check_state(browser, role, viewport, theme):
    context = browser.new_context(viewport=viewport, color_scheme=theme)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def intercept(route):
        path = route.request.url.split("://", 1)[-1].split("/", 1)[-1].split("?", 1)[0]
        if path == "academic/announcements":
            route.fulfill(json=ANNOUNCEMENTS)
        elif path == "auth/session":
            route.fulfill(json=_session(role))
        elif common_route(route):
            pass
        else:
            route.fulfill(status=404, json={"detail": "not_found"})

    page.route("**/*", intercept)
    page.goto("http://127.0.0.1:8000/")
    page.wait_for_function(
        "state => document.body.dataset.authState === state",
        arg="admin" if role == "admin" else "workspace",
    )
    bell = page.locator("#announcement-bell-btn")
    bell.wait_for(state="visible")
    bell.click()
    page.locator("#announcement-panel").wait_for(state="visible")
    page.wait_for_function("document.querySelectorAll('#announcement-list .announcement-item').length === 2")

    # The panel opens directly below the bell, right-aligned to it, never under the
    # page content and always fully inside the viewport (clamped on narrow screens).
    bell_box = bell.bounding_box()
    box = page.locator("#announcement-panel").bounding_box()
    assert bell_box and box, (bell_box, box)
    bell_bottom = bell_box["y"] + bell_box["height"]
    assert bell_bottom + 7 <= box["y"] <= bell_bottom + 9.5, f"panel is not under the bell: bell={bell_box} panel={box}"
    assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 0.5, box
    panel_right = box["x"] + box["width"]
    bell_right = bell_box["x"] + bell_box["width"]
    if box["x"] > 12.5 and panel_right < viewport["width"] - 11.5:
        assert abs(panel_right - bell_right) <= 1, f"panel is not aligned with the bell: bell={bell_box} panel={box}"
    else:
        assert abs(box["x"] - 12) <= 1, f"clamped panel left the viewport margin: {box}"
    assert _top_is_panel(page), f"panel covered for {role}/{viewport}/{theme}"
    assert page.locator("#announcement-list .announcement-item").first.is_visible()
    folder = os.environ.get("ANNOUNCEMENT_SHOTS")
    if folder:
        page.screenshot(path=f"{folder}/bell_{role}_{viewport['width']}_{theme}.png")
    assert not errors, errors
    context.close()


def _check_reading(browser):
    """Unread count, reading, English, a failed load, and a notice published while the page is open."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    answer = {"status": 200, "json": ANNOUNCEMENTS}

    def intercept(route):
        path = route.request.url.split("://", 1)[-1].split("/", 1)[-1].split("?", 1)[0]
        if path == "academic/announcements":
            route.fulfill(**answer)
        elif path == "auth/session":
            route.fulfill(json=_session("student"))
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "not_found"})

    page.route("**/*", intercept)
    page.goto("http://127.0.0.1:8000/")
    count = page.locator("#announcement-bell-count")
    count.wait_for(state="visible")
    assert count.inner_text() == "2"

    bell = page.locator("#announcement-bell-btn")
    bell.click()
    page.locator("#announcement-mark-read").click()
    count.wait_for(state="hidden")
    assert page.locator("#announcement-mark-read").is_hidden()
    assert page.locator("#announcement-list .is-unread").count() == 0

    # Read notices stay read after a reload; a new one is counted alone.
    answer["json"] = [{**ANNOUNCEMENTS[0], "id": "ann-3", "title": "Tin mới"}, *ANNOUNCEMENTS]
    page.reload()
    count.wait_for(state="visible")
    assert count.inner_text() == "1"

    click_header_control(page, '[data-language-choice="en"]')
    assert bell.get_attribute("aria-label") == "Academic announcements (1 unread)"
    bell.click()
    assert page.locator("#announcement-panel-title").inner_text() == "Academic announcements"
    assert page.locator("#announcement-mark-read").inner_text() == "Mark as read"
    assert page.locator("#announcement-list a").first.inner_text() == "Source document"
    page.keyboard.press("Escape")
    page.locator("#announcement-panel").wait_for(state="hidden")

    # A failed refresh keeps the list and says so; it never claims that there is nothing.
    answer.update(status=503, json={"detail": "unavailable"})
    bell.click()
    page.wait_for_function(
        "document.getElementById('announcement-empty').textContent.startsWith('Could not load')")
    assert page.locator("#announcement-empty").is_visible()
    assert page.locator("#announcement-list .announcement-item").count() == 3
    page.keyboard.press("Escape")

    # A page change later than a minute after the last load asks again.
    answer.update(status=200, json=[{**ANNOUNCEMENTS[1], "id": f"new-{n}"} for n in range(12)])
    page.evaluate("""() => {
        const now = Date.now(); Date.now = () => now + 61000;
        document.dispatchEvent(new CustomEvent('workspace:navigate', {detail: 'tab-gpa'}));
    }""")
    page.wait_for_function("document.getElementById('announcement-bell-count').textContent === '9+'")
    assert not errors, errors
    context.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            for role in ("student", "admin"):
                for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
                    for theme in ("light", "dark"):
                        _check_state(browser, role, viewport, theme)
            _check_reading(browser)
        finally:
            browser.close()
    print("Announcements: panel stays above page content for workspace/admin, desktop/mobile, light/dark; "
          "read, unread, English, failed load and refresh work")


if __name__ == "__main__":
    main()
