"""Disconnecting the VNU session asks first."""

import pytest
from playwright.sync_api import expect

from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.test_mobile_layout_ui import DESKTOP, PHONE, open_app

pytestmark = pytest.mark.ui

REPLIES = {
    "/me/profile": {
        "subject": "synthetic-only", "expires_in": 7200,
        "profile": {"program": "Synthetic program", "cohort": "79"},
        "snapshot": {"completeness": "complete", "source_summary": [], "unknown_rows": [], "attempts": [
            {"row_key": "TEST001", "code": "TEST001", "name": "Synthetic course", "credits": "3",
             "grade10": "8,5", "letter": "A", "grade4": "3,7", "term": "HỌC KỲ 1 - 2099-2100"}]},
    },
    "/me/portal-connection": {},
}


def _open_profile(page):
    sent = []
    page.on("request", lambda request: sent.append(request.method)
            if request.url.endswith("/me/portal-connection") and request.method == "DELETE" else None)
    page.locator("#tab-btn-profile").click()
    expect(page.locator("#portal-logout")).to_be_visible()
    return sent


@pytest.mark.parametrize("size", [PHONE, DESKTOP])
def test_disconnect_waits_for_a_confirmation(size):
    with open_app("student", size, replies=REPLIES) as page:
        sent = _open_profile(page)
        logout, form = page.locator("#portal-logout"), page.locator("#portal-disconnect-confirm")
        keep = page.locator("#portal-disconnect-keep")
        expect(form).to_be_hidden()
        logout.click()
        expect(form).to_be_visible()
        expect(form).to_be_in_viewport(ratio=1)
        expect(keep).to_be_focused()
        expect(form).to_contain_text("Bảng điểm đã lưu vẫn được giữ")
        keep.click()
        expect(form).to_be_hidden()
        expect(logout).to_be_focused()
        logout.press("Enter")
        page.keyboard.press("Escape")
        expect(form).to_be_hidden()
        expect(logout).to_be_focused()
        assert sent == []
        logout.click()
        form.get_by_role("button", name="Ngắt phiên", exact=True).click()
        expect(form).to_be_hidden()
        expect(page.locator("#portal-status")).to_contain_text("Đã ngắt phiên VNU")
        expect(logout).to_be_focused()
        assert sent == ["DELETE"]


def test_disconnect_confirmation_language_exclusivity_double_submit_and_reset():
    with open_app("student", DESKTOP, replies=REPLIES) as page:
        sent = _open_profile(page)
        disconnect, delete = page.locator("#portal-disconnect-confirm"), page.locator("#portal-confirm")
        page.locator("#portal-logout").click()
        click_header_control(page, '[data-language-choice="en"]')
        expect(disconnect).to_contain_text("you must connect to VNU again")
        expect(disconnect.get_by_role("button", name="Disconnect", exact=True)).to_be_visible()
        expect(disconnect.get_by_role("button", name="Stay connected")).to_be_visible()
        page.locator("#portal-delete").click()
        expect(delete).to_be_visible()
        expect(disconnect).to_be_hidden()
        page.locator("#portal-logout").click()
        expect(disconnect).to_be_visible()
        expect(delete).to_be_hidden()
        pending = []
        page.route("**/me/portal-connection", lambda route: pending.append(route))
        page.evaluate("""() => { const form = document.getElementById('portal-disconnect-confirm');
            form.requestSubmit(); form.requestSubmit(); }""")
        expect(page.locator("#portal-disconnect-submit")).to_be_disabled()
        expect(page.locator("#portal-disconnect-keep")).to_be_disabled()
        page.keyboard.press("Escape")
        expect(disconnect).to_be_visible()
        assert sent == ["DELETE"]
        page.evaluate("document.dispatchEvent(new Event('workspace:session-expired'))")
        expect(disconnect).to_be_hidden()
        expect(page.locator("#portal-disconnect-submit")).to_be_enabled()
        pending[0].fulfill(json={})
