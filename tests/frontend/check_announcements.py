"""Header announcements panel must paint above the page at every auth state.

The header carries a backdrop-filter (its own stacking context). Without a
positive z-index the page body, isolated in motion.css, paints over the open
announcement panel even though `.announcement-panel` itself sets `z-index: 60`.
"""

from playwright.sync_api import sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.presentation_fixture import common_route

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
        path = route.request.url.split("://", 1)[-1].split("/", 1)[-1]
        if route.request.url.endswith("/academic/announcements"):
            route.fulfill(json=ANNOUNCEMENTS)
        elif route.request.url.endswith("/auth/session"):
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

    # The panel opens below the header, over the page body content, fully inside the viewport.
    box = page.locator("#announcement-panel").bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 0.5, box
    assert _top_is_panel(page), f"panel covered for {role}/{viewport}/{theme}"
    assert page.locator("#announcement-list .announcement-item").first.is_visible()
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
        finally:
            browser.close()
    print("Announcements: panel stays above page content for workspace/admin, desktop/mobile, light/dark")


if __name__ == "__main__":
    main()
