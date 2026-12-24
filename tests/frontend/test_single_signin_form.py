"""One sign-in form for students and administrators, with synthetic API answers."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

BASE = "http://127.0.0.1:8000"
TURNSTILE_STUB = """window.turnstileRenders = 0;
window.turnstile = {
  render: (slot, options) => {
    window.turnstileRenders += 1; window.issue = options.callback;
    window.issued = 1; options.callback('token-1'); return slot.id;
  },
  reset: () => { window.issued += 1; window.issue('token-' + window.issued); },
};"""


@pytest.mark.parametrize("turnstile", [False, True])
@pytest.mark.parametrize("width,height", [(390, 844), (1440, 900), (800, 450)])
def test_one_form_serves_students_and_administrators(turnstile, width, height):
    submitted, answers = [], []
    session = {"authenticated": False}

    def intercept(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/auth/session":
            route.fulfill(json=session)
        elif path == "/auth/config":
            route.fulfill(json={"turnstile_enabled": turnstile, "turnstile_site_key": "synthetic"})
        elif path == "/turnstile/v0/api.js":
            route.fulfill(body=TURNSTILE_STUB, content_type="text/javascript")
        elif request.method == "POST" and path.startswith("/auth/"):
            submitted.append((path, request.post_data_json))
            status, payload, signed_in = answers.pop(0)
            session.update(signed_in)
            route.fulfill(status=status, json=payload)
        elif path == "/me/profile":
            route.fulfill(json=EMPTY_PROFILE)
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto(BASE + "/", wait_until="commit")
        form, notice = page.locator("#auth-login-form"), page.locator("#auth-notice")
        username, password = page.locator("#auth-login-username"), page.locator("#auth-login-password")

        def sign_in(name, answer):
            answers.append(answer)
            username.fill(name)
            password.fill("synthetic-secret")
            form.locator("button[type=submit]").click()

        def expected(name, attempt):
            body = {"username": name, "password": "synthetic-secret"}
            if turnstile:
                body["turnstile_token"] = f"token-{attempt}"
            return "/auth/signin", body

        expect(form).to_be_visible(timeout=15000)
        if turnstile:
            page.wait_for_function("window.turnstileRenders === 1")
        assert page.locator("#system-auth form:visible").count() == 1
        assert page.locator(".auth-card input:visible").count() == 2
        expect(page.locator(".auth-card nav, .auth-card [aria-pressed]")).to_have_count(0)
        expect(form.get_by_label("Tài khoản", exact=True)).to_be_visible()
        expect(form.locator("button[type=submit]")).to_have_text("Đăng nhập")
        expect(form.locator(".auth-privacy-note")).to_contain_text("không được lưu")
        expect(form.locator(".auth-privacy-note")).to_contain_text("2 phút")
        for theme in ("dark", "light"):
            page.locator(f'[data-theme-choice="{theme}"]').click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if os.environ.get("SIGNIN_SCREENSHOTS"):
                name = f"signin-{theme}-{width}{'-turnstile' if turnstile else ''}.png"
                page.screenshot(path=str(Path(os.environ["SIGNIN_SCREENSHOTS"]) / name), animations="disabled")

        # Same message for both kinds of account, in both languages.
        sign_in("admin", (401, {"detail": "signin_failed"}, {}))
        expect(notice).to_contain_text("Tài khoản hoặc mật khẩu chưa đúng")
        expect(password).to_have_value("")
        page.locator('[data-language-choice="en"]').click()
        expect(notice).to_contain_text("The account or password is incorrect")
        expect(form.locator("button[type=submit]")).to_have_text("Sign in")
        page.locator('[data-language-choice="vi"]').click()

        # The second factor is a separate step; going back returns to the same form.
        sign_in("admin", (200, {"authenticated": False, "requires_2fa": True, "role": "admin",
                                "challenge_token": "c" * 40, "expires_in": 300}, {}))
        expect(page.locator("#auth-totp-code")).to_be_focused()
        expect(form).to_be_hidden()
        page.locator("#auth-totp-back").click()
        expect(form).to_be_visible()

        sign_in("synthetic-student", (200, {"authenticated": True, "role": "student", "warning": None},
                                      session_payload()))
        page.wait_for_function("document.body.dataset.authState === 'workspace'")
        assert submitted == [expected("admin", 1), expected("admin", 2), expected("synthetic-student", 3)]
        if turnstile:
            assert page.evaluate("window.turnstileRenders") == 1
        assert not errors
        browser.close()


@pytest.mark.parametrize("must_change", [False, True])
def test_administrator_lands_on_console_or_password_change(must_change):
    session = {"authenticated": False}

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/auth/session":
            route.fulfill(json=session)
        elif path == "/auth/signin":
            session.update(session_payload())
            session["account"].update(role="admin", auth_method="local", must_change_password=must_change)
            route.fulfill(json={"authenticated": True, "role": "admin"})
        elif not common_route(route):
            route.fulfill(status=404, json={"detail": "fixture"})

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.route("**/*", intercept)
        page.goto(BASE + "/", wait_until="commit")
        page.locator("#auth-login-username").fill("admin")
        page.locator("#auth-login-password").fill("synthetic-secret")
        page.locator("#auth-login-form button[type=submit]").click()
        expect(page.locator("#auth-password-form" if must_change else "#system-admin")).to_be_visible()
        expect(page.locator("#auth-login-form")).to_be_hidden()
        browser.close()
