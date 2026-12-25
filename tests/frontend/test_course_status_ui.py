"""Eligibility page: default plan term, refresh outcome, pinned prerequisites, credit note."""

import copy
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.presentation_fixture import click_header_control, common_route, open_plan_tools

pytestmark = pytest.mark.ui

BASE = "http://127.0.0.1:8000/"
ZONE = timezone(timedelta(hours=7))
DECEMBER = datetime(2026, 12, 25, 20, 30, tzinfo=ZONE)


def _course(code, name, name_en, **changes):
    return {"code": code, "name": name, "name_en": name_en, "credits": 3, "requirement_type": "required",
            "counted_in_total": True, "groups": [], "reasons": [], **changes}


BOARD = {
    "status": "ready", "context_revision": "one", "plan_basis": "a" * 64, "blocking_reasons": [],
    "selections": {"track_required": False, "tracks": [], "path_required": False, "paths": []},
    "prerequisite_courses": {"OUT1": {"name": "Xác suất", "name_en": "Probability"}},
    "courses": {
        "completed": [_course("CAL1", "Giải tích 1", "Calculus 1"),
                      _course("LIN1", "Đại số tuyến tính", "Linear algebra")],
        "eligible": [_course("ML1", "Học máy", "Machine learning", eligibility_basis="study_ahead",
                             prerequisite_clauses=[["CAL1"], ["LIN1", "OUT1"]])],
        "blocked": [],
    },
    "progress": {"total": {"earned_credits": 6, "required_credits": 120, "remaining_credits": 114},
                 "blocks": [{"id": "b", "name": "Khối nền tảng", "earned_credits": 6,
                             "required_credits": 12, "remaining_credits": 6}], "choice_groups": []},
    "plan": {"max_credits": 20, "suggested_credits": 3, "course_codes": ["ML1"]},
}

SAVED = {"id": "old", "title": "Kế hoạch cũ", "academic_year_start": 2024, "semester": 3, "version": 1,
         "max_credits": 20, "total_credits": 3, "course_codes": ["ML1"], "courses": [], "program_id": "p",
         "needs_review": False, "selected_track_id": None, "selected_graduation_path_id": None}


@contextmanager
def board_page(hash_="rules", now=DECEMBER, size=(1280, 900)):
    state = {"board": copy.deepcopy(BOARD), "status": 200}

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/me/course-status":
            route.fulfill(status=state["status"], json=state["board"])
        elif path == "/me/profile":
            route.fulfill(json={"subject": "synthetic-only", "expires_in": 7200,
                                "profile": {"program": "Synthetic", "cohort": "79"},
                                "snapshot": {"completeness": "complete", "attempts": []}})
        elif path == "/me/semester-plans":
            route.fulfill(json={"plans": [SAVED]})
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce",
                                timezone_id="Asia/Ho_Chi_Minh")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.clock.set_fixed_time(now)
        page.route("**/*", intercept)
        page.goto(f"{BASE}#{hash_}")
        yield page, state
        assert not errors, errors
        browser.close()


def expect_term(page, year, semester):
    expect(page.locator("#semester-plan-year")).to_have_value(str(year))
    expect(page.locator("#semester-plan-term")).to_have_value(str(semester))


@pytest.mark.parametrize("now,year,semester", [
    (datetime(2026, 8, 10, 9, tzinfo=ZONE), 2026, 1),
    (DECEMBER, 2026, 2),
    (datetime(2027, 1, 10, 9, tzinfo=ZONE), 2026, 2),
])
def test_new_plan_uses_the_coming_term(now, year, semester):
    with board_page("recommend", now) as (page, _):
        open_plan_tools(page)
        expect_term(page, year, semester)
        page.locator("#semester-plan-picker").select_option("old")
        expect_term(page, 2024, 3)
        page.locator("#semester-plan-picker").select_option("")
        expect_term(page, year, semester)


def test_restored_draft_keeps_its_own_term():
    with board_page("recommend") as (page, _):
        open_plan_tools(page)
        page.locator("#semester-plan-year").fill("2028")
        page.locator("#semester-plan-term").select_option("3")
        page.reload()
        open_plan_tools(page)
        expect_term(page, 2028, 3)


def test_refresh_says_what_happened():
    with board_page() as (page, state):
        root = page.locator("#course-status-board")
        line = root.locator(".course-status-updated")
        announced = page.locator("#course-status-board + [role=status]")
        refresh = root.get_by_role("button", name="Cập nhật", exact=True)
        expect(root.locator('[data-course-code="ML1"]')).to_be_visible()
        expect(line).to_have_count(0)

        state["board"]["context_revision"] = "two"  # A new mark alone is not a change.
        refresh.click()
        expect(line).to_have_text("Đã cập nhật lúc 20:30, không có thay đổi.")
        expect(announced).to_have_text("Đã cập nhật lúc 20:30, không có thay đổi.")

        click_header_control(page, '[data-language-choice="en"]')
        expect(line).to_have_text("Updated at 20:30, no changes.")

        state["board"]["progress"]["total"]["earned_credits"] = 9
        root.get_by_role("button", name="Refresh", exact=True).click()
        expect(line).to_have_text("Updated at 20:30, the data has changed.")
        expect(announced).to_have_text("Updated at 20:30, the data has changed.")

        state["status"] = 503
        root.get_by_role("button", name="Refresh", exact=True).click()
        expect(root).to_contain_text("Results could not be loaded")
        expect(line).to_have_count(0)
        expect(announced).to_have_text("")

        state["status"] = 200
        root.get_by_role("button", name="Refresh", exact=True).click()
        expect(line).to_have_count(1)
        page.evaluate("document.dispatchEvent(new CustomEvent('workspace:portal-data', {detail: null}))")
        expect(line).to_have_count(0)


@pytest.mark.parametrize("size", [(1280, 900), (390, 700)])
def test_pinned_card_says_what_is_highlighted(size):
    with board_page(size=size) as (page, _):
        root = page.locator("#course-status-board")
        if size[0] < 650:
            root.locator(".course-state-eligible summary").click()
        card = root.locator('[data-course-code="ML1"]')
        bar = root.locator(".course-pin-bar")
        pinned = re.compile("is-pinned")
        card.hover()
        card.focus()
        expect(bar).not_to_have_class(pinned)

        before = card.bounding_box()
        card.click()
        expect(bar.locator("p")).to_have_text(
            "Đang làm nổi môn tiên quyết của Học máy: Giải tích 1 và (Đại số tuyến tính hoặc Xác suất). "
            "Không hiện trên trang này: Xác suất."
            if size[0] >= 650 else re.compile("^Đang làm nổi môn tiên quyết của Học máy"))
        expect(bar).to_be_in_viewport()
        expect(root.locator('[data-course-code="CAL1"]')).to_be_in_viewport()
        if size[0] >= 650:
            assert card.bounding_box() == before
        bar.get_by_role("button", name="Bỏ chọn").click()
        expect(bar).not_to_have_class(pinned)
        expect(card).to_have_attribute("aria-pressed", "false")
        page.mouse.move(0, 0)  # The card may now be under the pointer; hovering highlights as before.
        expect(root.locator(".is-prerequisite-highlight")).to_have_count(0)

        for close in (lambda: card.press("Escape"), lambda: card.click(),
                      lambda: bar.get_by_role("button").press("Escape")):
            card.click()
            expect(bar).to_have_class(pinned)
            close()
            expect(bar).not_to_have_class(pinned)

        click_header_control(page, '[data-language-choice="en"]')
        card.click()
        expect(bar.locator("p")).to_contain_text("Highlighting the prerequisites of Machine learning: Calculus 1")
        expect(bar.get_by_role("button", name="Clear")).to_be_visible()


@pytest.mark.parametrize("language,note", [
    ("vi", "Số tín chỉ ở đây chỉ tính môn đã hoàn thành, chưa tính môn đang học."),
    ("en", "These credits count completed courses only, not courses in progress."),
])
def test_breakdown_says_courses_in_progress_are_not_counted(language, note):
    with board_page("recommend") as (page, _):
        click_header_control(page, f'[data-language-choice="{language}"]')
        open_plan_tools(page)
        section = page.locator(".course-status-progress-breakdown")
        expect(section.get_by_text(note, exact=True)).to_be_visible()
