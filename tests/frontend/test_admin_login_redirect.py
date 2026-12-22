"""The administrator username typed on the VNU tab must never reach the VNU portal."""

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

BASE = "http://127.0.0.1:8000"
TURNSTILE_STUB = """window.turnstile = {
  render: (slot, options) => { options.callback('token-' + slot.id); return slot.id; },
  reset: () => {},
};"""


@pytest.mark.parametrize("turnstile", [False, True])
def test_admin_username_on_student_tab_switches_to_admin_form(turnstile):
    logins = []

    def intercept(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/auth/session":
            route.fulfill(json={"authenticated": False})
        elif path == "/auth/config":
            route.fulfill(json={"turnstile_enabled": turnstile, "turnstile_site_key": "synthetic"})
        elif path == "/turnstile/v0/api.js":
            route.fulfill(body=TURNSTILE_STUB, content_type="text/javascript")
        elif path in ("/auth/vnu", "/auth/login"):
            logins.append((path, request.post_data_json))
            route.fulfill(status=401, json={"detail": "invalid_login"})
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto(BASE + "/", wait_until="commit")
        notice = page.locator("#auth-notice")

        def submit_student(username):
            page.locator("#auth-student-tab").click()
            page.locator("#auth-vnu-username").fill(username)
            page.locator("#auth-vnu-password").fill("synthetic-secret")
            page.locator("#auth-student-form button[type=submit]").click()

        expect(page.locator("#auth-student-form")).to_be_visible(timeout=15000)
        if turnstile:
            page.wait_for_function("window.turnstile")
        submit_student("  Admin ")
        expect(page.locator("#auth-login-form")).to_be_visible()
        expect(page.locator("#auth-student-form")).to_be_hidden()
        expect(page.locator("#auth-login-tab")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#auth-login-email")).to_have_value("Admin")
        expect(page.locator("#auth-login-password")).to_be_focused()
        expect(page.locator("#auth-login-password")).to_have_value("")
        expect(page.locator("#auth-vnu-password")).to_have_value("")
        expect(notice).to_contain_text("Đây là tài khoản quản trị")
        page.locator('[data-language-choice="en"]').click()
        expect(notice).to_contain_text("This is an administrator account")
        assert logins == []

        page.locator("#auth-login-password").fill("synthetic-admin-secret")
        page.locator("#auth-login-form button[type=submit]").click()
        expect(notice).to_contain_text("administrator account or password is incorrect")
        expected = {"username": "Admin", "password": "synthetic-admin-secret"}
        if turnstile:
            expected["turnstile_token"] = "token-auth-login-turnstile"
        assert logins == [("/auth/login", expected)]

        # Only the exact name is redirected; every other account still goes to VNU.
        submit_student("admin2")
        expect(notice).to_contain_text("administrator account or password is incorrect")
        assert [path for path, _ in logins] == ["/auth/login", "/auth/vnu"]
        if turnstile:
            assert logins[1][1]["turnstile_token"] == "token-auth-vnu-turnstile"
        assert not errors
        browser.close()
