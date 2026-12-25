"""The step-by-step wizard is what a student gets without asking; ?planner=new opens the one-page planner."""

from datetime import datetime, timezone

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Error, expect, sync_playwright  # noqa: E402

from tests.frontend.check_recommendation_planner import Server  # noqa: E402

pytestmark = pytest.mark.ui
BASE = "http://127.0.0.1:8000/"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch(headless=True)
        except Error:
            instance = playwright.chromium.launch(channel="chrome", headless=True)
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page = context.new_page()
    page.server, page.errors = Server(), []
    page.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.route("**/*", page.server.route)
    yield page
    assert page.errors == []
    context.close()


def shows(page, new):
    planner, wizard = page.locator("#recommendation-planner"), page.locator("#recommendation-workspace")
    expect(planner if new else wizard).to_be_visible()
    expect(wizard if new else planner).to_be_hidden()


def test_plain_address_opens_the_wizard(page):
    page.goto(BASE + "#recommend")
    shows(page, new=False)
    expect(page.locator("#recommendation-workspace .rec-question")).to_be_visible()


def test_the_new_planner_builds_a_list_when_asked_for(page):
    page.goto(BASE + "?planner=new#recommend")
    shows(page, new=True)
    page.locator('[data-key="none"]').click()
    expect(page.locator("#recommendation-planner [data-course]")).to_have_count(6)
    assert len(page.server.variants) == 1


def test_new_planner_stays_reachable_and_can_be_left_again(page):
    page.goto(BASE + "?planner=new#recommend")
    shows(page, new=True)
    # The choice lasts for this tab, also without the parameter.
    page.goto(BASE + "?#recommend")
    shows(page, new=True)
    page.goto(BASE + "?planner=old#recommend")
    shows(page, new=False)
    page.goto(BASE + "?x=1#recommend")
    shows(page, new=False)
