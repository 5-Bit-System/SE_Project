"""Exercise GPA planning with synthetic student data and no VNU requests."""

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import click_header_control, common_route
from tests.frontend.test_mobile_layout_ui import DESKTOP, open_app

pytestmark = pytest.mark.ui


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
        # Staying on Dashboard never triggers /me/academic-program, and no GPA shortcut card is shown there.
        assert not requests
        assert page.locator("#tab-dashboard .gpa-shortcut").count() == 0

        page.locator("#tab-btn-gpa").click()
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


def _launch_browser(p):
    try:
        return p.chromium.launch(headless=True)
    except PlaywrightError:
        return p.chromium.launch(channel="chrome", headless=True)


def test_gpa_draft_gate_banner_thresholds():
    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path == "/me/profile":
            route.fulfill(json=EMPTY_PROFILE)
        elif not common_route(route):
            route.fulfill(status=404)

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/#gpa")

        gates = page.locator("#gpa-gates")
        grad = page.locator("#gpa-gate-graduation")
        thesis = page.locator("#gpa-gate-thesis")
        thesis_input = page.locator("#gpa-thesis-threshold")
        current = page.locator("#gpa-current")

        expect(gates).to_be_hidden()

        current.fill("1,95")
        expect(gates).to_be_visible()
        expect(page.locator("#gpa-gates-label")).to_have_text(
            "Ngưỡng GPA (Tốt nghiệp 2,00 · Khóa luận tùy chỉnh)"
        )
        expect(grad).to_have_attribute("data-status", "below")
        expect(grad).to_contain_text("2,00")
        expect(thesis).to_have_attribute("data-status", "below")
        expect(thesis).to_contain_text("2,70")

        current.fill("2,60")
        expect(grad).to_have_attribute("data-status", "ok")
        expect(thesis).to_have_attribute("data-status", "below")

        current.fill("2,70")
        expect(grad).to_have_attribute("data-status", "ok")
        expect(thesis).to_have_attribute("data-status", "ok")

        current.fill("2,80")
        expect(thesis).to_have_attribute("data-status", "ok")
        thesis_input.fill("3,00")
        expect(thesis).to_contain_text("3,00")
        expect(thesis).to_have_attribute("data-status", "below")

        # A bad threshold gives no verdict; it says what to type instead.
        for bad in ("9", "0", "abc", "3,555"):
            thesis_input.fill(bad)
            expect(thesis).to_have_text("Khóa luận: nhập ngưỡng từ 0,01 đến 4,00, tối đa 2 chữ số lẻ")
            expect(thesis).to_have_attribute("data-status", "invalid")
            expect(thesis_input).to_have_accessible_description(thesis.inner_text())
        click_header_control(page, 'button[data-language-choice="en"]')
        expect(thesis).to_have_text("Thesis: enter a threshold from 0.01 to 4.00, up to 2 decimals")
        click_header_control(page, 'button[data-language-choice="vi"]')
        thesis_input.fill("2,50")
        expect(thesis).to_have_text("Khóa luận ≥ 2,50 · Đạt ngưỡng")
        expect(thesis).to_have_attribute("data-status", "ok")

        page.locator("#gpa-form button[type=reset]").click()
        expect(gates).to_be_hidden()
        expect(thesis_input).to_have_value("2,70")
        assert not errors
        browser.close()


@pytest.mark.parametrize("responsive", [False, True], ids=["existing-flow", "responsive"])
def test_gpa_improvement_three_states_what_if_and_i18n(responsive):
    xss_name = 'Giải tích <img src=x onerror="window.__gpaXss=1">'
    profile = {
        "subject": "synthetic-improvement",
        "profile": {"program": "Khoa học máy tính", "cohort": "67"},
        "snapshot": {
            "digest": "imp-digest-1",
            "source_summary": [
                ["Điểm trung bình tích lũy hệ 4: 2.89", "Tổng tín chỉ tích lũy", "106"],
            ],
            "attempts": [
                {
                    "row_key": "1",
                    "code": "BULK",
                    "name": "Học phần tổng hợp",
                    "credits": "100",
                    "grade10": "7.5",
                    "letter": "B",
                    "grade4": "3.0",
                    "term": "HỌC KỲ 1 - 2023-2024",
                },
                {
                    "row_key": "2",
                    "code": "MAT1001",
                    "name": xss_name,
                    "credits": "3",
                    "grade10": "4.2",
                    "letter": "D",
                    "grade4": "1.0",
                    "term": "HỌC KỲ 2 - 2023-2024",
                },
                {
                    "row_key": "3",
                    "code": "MAT1002",
                    "name": "Đại số tuyến tính",
                    "credits": "3",
                    "grade10": "4.5",
                    "letter": "D",
                    "grade4": "1.0",
                    "term": "HỌC KỲ 2 - 2023-2024",
                },
                {
                    "row_key": "4",
                    "code": "MAT1099",
                    "name": "Xác suất thống kê",
                    "credits": "3",
                    "grade10": "3.0",
                    "letter": "F",
                    "grade4": "0.0",
                    "term": "HỌC KỲ 1 - 2024-2025",
                },
            ],
            "unknown_rows": [],
        },
    }
    catalog = {
        "program_id": "test-imp-program",
        "name": "Khoa học máy tính",
        "catalog_revision": "rev-1",
        "catalog_status": "verified",
        "total_credits": 128,
    }
    resolved_binding = {
        **catalog,
        "verified": True,
        "confirmation_method": "portal_source_enrollment",
    }

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path == "/me/profile":
            route.fulfill(json=profile)
        elif path == "/me/academic-program":
            route.fulfill(json={
                "binding": None,
                "resolved_binding": resolved_binding,
                "programs": [catalog],
                "snapshot_digest": "imp-digest-1",
            })
        elif not common_route(route):
            route.fulfill(status=404)

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/#gpa")

        # Auto-imports VNU data + total=128 (futureCredits=22). Default target is 3.60 -> unreachable.
        panel = page.locator("#gpa-improvement")
        expect(panel).to_be_visible()
        expect(panel).to_have_attribute("data-state", "unreachable")
        expect(page.locator("#gpa-improvement-badge")).to_have_text("Chưa thể đạt mục tiêu")
        expect(page.locator("#gpa-imp-max-all")).to_have_text("3,24")

        # XSS payload rendered as literal text and never executed.
        row_m1 = page.locator('#gpa-improvement-tbody tr[data-course-code="MAT1001"]')
        expect(row_m1).to_contain_text(xss_name)
        assert page.evaluate("() => window.__gpaXss === undefined")

        # Switch target to 3.20 -> needs_improvement (both D courses need >= B+).
        page.get_by_role("button", name="Giỏi · 3,20").click()
        expect(panel).to_have_attribute("data-state", "needs_improvement")
        expect(page.locator("#gpa-improvement-badge")).to_have_text("Cần cải thiện điểm")
        row_m2 = page.locator('#gpa-improvement-tbody tr[data-course-code="MAT1002"]')
        row_f = page.locator('#gpa-improvement-tbody tr[data-course-code="MAT1099"]')
        expect(row_m1).to_contain_text("≥ B+")
        expect(row_m2).to_contain_text("≥ B+")
        expect(row_f).to_be_visible()
        reset_btn = page.locator("#gpa-whatif-reset")
        expect(reset_btn).to_be_hidden()

        # What-if: pin MAT1001 to C, then B, then A+ -> impact & max-with-what-if change while A+ ceiling stays 3,24.
        select_m1 = page.locator('select.gpa-whatif-select[data-course-code="MAT1001"]')
        if responsive:
            assert row_m1.evaluate("(el) => getComputedStyle(el).display") == "table-row"
            expect(row_m1.locator(".gpa-course-field-label").last).to_be_hidden()
            for width in (320, 390, 680):
                page.set_viewport_size({"width": width, "height": 844})
                table = page.get_by_role("table").filter(has=select_m1)
                expect(table).to_be_visible()
                expect(table.get_by_role("columnheader", name="Ghim giả định")).to_have_count(1)
                expect(row_m1.locator(".gpa-course-field-label").last).to_be_visible()
                expect(row_m1.locator(".gpa-course-field-label").last).to_have_text("Ghim giả định")
                assert row_m1.evaluate("(el) => getComputedStyle(el).display") == "grid"
                assert table.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
                assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                assert select_m1.evaluate("(el) => el.getBoundingClientRect().height >= 44")

            select_m1.focus()
            select_m1.select_option("C")
            expect(select_m1).to_be_focused()
            expect(row_m1).to_contain_text("Đã ghim: C")
            click_header_control(page, 'button[data-language-choice="en"]')
            expect(row_m1.locator(".gpa-course-field-label").last).to_have_text("What-if grade")
            assert not errors
            browser.close()
            return

        select_m1.select_option("C")
        impact_c = row_m1.locator(".gpa-impact-cell").text_content()
        max_c = page.locator("#gpa-imp-max").text_content()
        expect(page.locator("#gpa-imp-max-all")).to_have_text("3,24")
        select_m1.select_option("A+")
        impact_ap = row_m1.locator(".gpa-impact-cell").text_content()
        max_ap = page.locator("#gpa-imp-max").text_content()
        assert impact_c != impact_ap
        assert max_c != max_ap
        expect(page.locator("#gpa-imp-max-all")).to_have_text("3,24")

        # Pin MAT1001 to B; assert only the required-grade cell, not the adjacent +0,07 impact.
        select_m1.select_option("B")
        expect(reset_btn).to_be_visible()
        expect(row_m1).to_contain_text("Đã ghim: B")
        assert row_m2.locator("td").nth(3).inner_text() == "≥ A"
        expect(page.locator("#gpa-imp-current")).to_have_text("2,94")
        expect(page.locator("#gpa-imp-max-all")).to_have_text("3,24")

        # Switch language to English and verify all new labels translate cleanly.
        page.locator('button[data-language-choice="en"]').click()
        expect(page.locator("#gpa-gates-label")).to_have_text(
            "GPA thresholds (Graduation 2.00 · Custom thesis)"
        )
        expect(page.locator("#gpa-gate-graduation")).to_contain_text("Graduation ≥ 2.00")
        expect(page.locator("#gpa-gate-thesis")).to_contain_text("Thesis ≥ 2.70")
        expect(page.locator("#gpa-improvement-heading")).to_have_text("Grade improvement & what-if analysis")
        expect(page.locator("#gpa-improvement-badge")).to_have_text("Improvement needed")
        expect(reset_btn).to_have_text("Reset what-if")
        expect(row_m1).to_contain_text("Pinned: B")
        expect(page.locator("#gpa-improvement-table thead")).to_contain_text("What-if grade")

        # Reset what-if clears assumption and restores B+ on both courses.
        reset_btn.click()
        expect(reset_btn).to_be_hidden()
        expect(row_m1).to_contain_text("≥ B+")
        expect(row_m2).to_contain_text("≥ B+")

        # Switch target to 2.50 -> reachable without retakes.
        page.get_by_role("button", name="Good · 2.50").click()
        expect(panel).to_have_attribute("data-state", "reachable")
        expect(page.locator("#gpa-improvement-badge")).to_have_text("Reachable without retakes")

        page.emulate_media(reduced_motion="no-preference")
        page.get_by_role("button", name="Very good · 3.20").click()
        expect(page.locator('.ambient-firework')).to_have_count(0)
        select_m1.select_option('A+')
        expect(page.locator('.ambient-firework')).to_have_count(0)
        page.locator('select.gpa-whatif-select[data-course-code="MAT1002"]').select_option('A+')
        expect(page.locator('.ambient-background')).to_have_attribute('data-celebrating', 'good')
        expect(page.locator('#gpa-milestone-notice')).to_contain_text('Based on your pinned grades')

        assert not errors
        browser.close()


def test_more_earned_than_program_credits_asks_to_check_both_fields():
    with open_app("student", DESKTOP) as page:
        page.locator("#tab-btn-gpa").click()
        label = page.locator("#gpa-progress-label")
        page.locator("#gpa-current").fill("3,00")
        page.locator("#gpa-total").fill("129")

        page.locator("#gpa-earned").fill("140")
        expect(label).to_have_text(
            "Đã tích lũy 140 tín chỉ, nhiều hơn tổng 129 của chương trình. Hãy kiểm tra lại hai ô tín chỉ.")
        click_header_control(page, 'button[data-language-choice="en"]')
        expect(label).to_have_text(
            "140 credits earned is more than the 129 program credits. Please check both credit fields.")
        click_header_control(page, 'button[data-language-choice="vi"]')

        page.locator("#gpa-earned").fill("129")
        expect(label).to_have_text("Đã tích lũy 129/129 tín chỉ · còn 0")


def test_remaining_credits_say_courses_in_progress_are_not_counted():
    with open_app("student", DESKTOP) as page:
        page.locator("#tab-btn-gpa").click()
        label = page.locator("#gpa-progress-label")
        page.locator("#gpa-current").fill("3,00")
        page.locator("#gpa-total").fill("129")

        page.locator("#gpa-earned").fill("107")
        expect(label).to_have_text("Đã tích lũy 107/129 tín chỉ · còn 22 (chưa tính môn đang học)")
        click_header_control(page, 'button[data-language-choice="en"]')
        expect(label).to_have_text("107/129 credits earned · 22 remaining (courses in progress not counted)")
