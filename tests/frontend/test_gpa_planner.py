"""Exercise GPA planning with synthetic student data and no VNU requests."""

from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route


def test_gpa_shortcut_import_manual_override_and_source_removal():
    profile = {
        "subject": "synthetic-only",
        "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
        "snapshot": {
            "digest": "synthetic-digest",
            "source_summary": [
                ["Điểm trung bình tích lũy hệ 4: 3.42", "Tổng tín chỉ tích lũy", "92"],
            ],
            "attempts": [
                {"row_key": "1", "code": "MAT3533", "name": "Học máy", "credits": "3",
                 "grade10": "3.0", "letter": "F", "grade4": "0.0", "term": "HỌC KỲ 1 - 2024-2025"},
            ],
            "unknown_rows": [],
        },
    }
    catalog = {
        "program_id": "test-program", "name": "Khoa học dữ liệu",
        "catalog_revision": "reviewed-revision",
        "catalog_status": "draft_unverified", "total_credits": 132,
    }
    binding = None
    resolved_binding = None
    requests = []

    def intercept(route):
        nonlocal profile
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path == "/me/profile":
            route.fulfill(json=profile)
        elif path == "/me/portal-data" and route.request.method == "DELETE":
            profile = EMPTY_PROFILE
            route.fulfill(json={"deleted": True})
        elif path == "/me/academic-program":
            requests.append(route.request.method)
            route.fulfill(json={
                "binding": binding, "resolved_binding": resolved_binding,
                "programs": [catalog], "snapshot_digest": "synthetic-digest",
            })
        elif not common_route(route):
            route.fulfill(status=404)

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except PlaywrightError:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 850})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/#dashboard")
        # Staying on Dashboard never triggers /me/academic-program.
        assert not requests

        page.get_by_role("link", name="Lập kế hoạch GPA").click()
        expect(page).to_have_url("http://127.0.0.1:8000/#gpa")
        expect(page.locator("#gpa-heading")).to_be_focused()
        expect(page.locator("#tab-btn-gpa")).to_have_attribute("aria-selected", "true")
        expect(page.locator("#tab-btn-profile")).to_have_attribute("aria-selected", "false")
        expect(page.locator("#tab-gpa")).to_be_visible()
        expect(page.locator("#portal-dialog")).to_be_hidden()
        # Verify #tab-btn-gpa sits directly below #tab-btn-profile in the sidebar.
        tabs = page.locator(".nav-tabs .tab-btn").evaluate_all("els => els.map(e => e.id)")
        assert tabs.index("tab-btn-gpa") == tabs.index("tab-btn-profile") + 1
        assert page.locator("#gpa-counted, #gpa-remaining, #gpa-points").count() == 0

        import_button = page.get_by_role("button", name="Dùng bảng điểm VNU")
        current, total = page.locator("#gpa-current"), page.locator("#gpa-total")
        # Auto-imports VNU GPA & earned credits on #gpa; leaves total empty without resolved/confirmed binding.
        expect(current).to_have_value("3,42")
        expect(total).to_have_value("")
        expect(import_button).to_be_enabled()
        assert requests == ["GET"]

        # Automatic resolved_binding fills program total credits without legacy manual binding.
        resolved_binding = {**catalog, "verified": True, "confirmation_method": "portal_source_enrollment"}
        import_button.click()
        expect(total).to_have_value("132")
        expect(page.locator("#gpa-progress-label")).to_contain_text("92/132")
        expect(page.locator("#gpa-message")).to_contain_text("Sát ngưỡng")
        expect(page.locator("#gpa-maximum")).to_have_text("3,60")
        expect(page.locator("#gpa-estimate")).to_be_visible()
        expect(page.locator("#gpa-transcript-note")).to_be_visible()
        expect(page.locator("#gpa-transcript-note")).to_contain_text("1 học phần điểm F")
        warning = page.locator("#gpa-warning")
        expect(warning).to_be_hidden()
        assert requests == ["GET", "GET"]
        assert page.locator("#gpa-planner").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")

        # Tight borderline case never shows required > 4,00.
        current.fill("3,51")
        page.locator("#gpa-earned").fill("100")
        total.fill("120")
        expect(page.locator("#gpa-message")).to_contain_text("Sát ngưỡng")
        expect(page.locator("#gpa-needed")).to_have_text("4,00")
        expect(page.locator("#gpa-assumptions")).to_contain_text("4,00")

        # Unreachable warning appears and clears cleanly.
        current.fill("3,40")
        page.locator("#gpa-earned").fill("92")
        total.fill("132")
        expect(warning).to_be_visible()
        expect(warning).to_contain_text("kể cả khi tất cả học phần còn tính GPA đều đạt A+")
        expect(warning).to_contain_text("3,58 · Giỏi theo GPA")
        expect(page.locator("#gpa-metrics")).to_be_hidden()

        page.get_by_role("button", name="Giỏi · 3,20").click()
        expect(page.locator("#gpa-message")).to_contain_text("Có thể đạt")
        expect(warning).to_be_hidden()

        # Edits to an imported scenario must still clear the source data when removed on #profile.
        total.fill("130")
        page.locator("#tab-btn-profile").click()
        expect(page).to_have_url("http://127.0.0.1:8000/#profile")
        expect(page.locator("#portal-profile")).to_be_visible()
        expect(page.locator("#gpa-planner")).to_be_hidden()
        page.locator("#portal-delete").click()
        page.locator("#portal-confirm button[type=submit]").click()
        page.locator("#tab-btn-gpa").click()
        expect(page).to_have_url("http://127.0.0.1:8000/#gpa")
        expect(page.locator("#tab-gpa")).to_be_visible()
        expect(page.locator("#gpa-planner")).to_be_visible()
        expect(current).to_have_value("")
        expect(import_button).to_be_disabled()
        current.fill("3.1")
        page.locator("#gpa-earned").fill("50")
        total.fill("120")
        expect(page.locator("#gpa-progress-label")).to_contain_text("50/120")
        expect(page.locator("#gpa-metrics")).to_be_visible()
        page.locator("#gpa-earned").fill("120")
        expect(warning).to_contain_text("không còn tín chỉ tính GPA")
        expect(warning).not_to_contain_text("A+")
        assert not errors
        browser.close()
