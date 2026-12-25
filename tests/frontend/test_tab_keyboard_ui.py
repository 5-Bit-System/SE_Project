"""Arrow keys walk through every workspace tab without leaving the tab list."""

import pytest
from playwright.sync_api import expect

from tests.frontend.test_mobile_layout_ui import DESKTOP, open_app

pytestmark = pytest.mark.ui


def test_arrow_keys_pass_through_the_gpa_tab():
    with open_app("student", DESKTOP) as page:
        tabs = page.locator(".nav-tabs .tab-btn").evaluate_all("nodes => nodes.map(node => node.id)")
        page.locator(f"#{tabs[0]}").focus()

        def press(key):
            page.keyboard.press(key)
            # The page moves focus in the next frame, so read it after two.
            return page.evaluate("""() => new Promise(done => requestAnimationFrame(() =>
                requestAnimationFrame(() => done(document.activeElement.id))))""")

        assert [press("ArrowDown") for _ in tabs] == [*tabs[1:], tabs[0]]
        assert press("End") == tabs[-1]
        assert press("Home") == tabs[0]
        assert press("ArrowUp") == tabs[-1]

        # Opening the page with a click still moves focus to its heading.
        page.locator("#tab-btn-gpa").click()
        expect(page.locator("#gpa-heading")).to_be_focused()
