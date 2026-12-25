"""Administrator password recovery on the sign-in card, with synthetic API answers."""

import os
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

BASE = "http://127.0.0.1:8000"
SIZES = [(1440, 900), (390, 844)]
EMAIL = "admin@sohoctap.test"
NEW_PASSWORD = "synthetic-new-passphrase"
SENT = "Nếu đúng tài khoản quản trị, mã đã được gửi về email. Mã có hiệu lực 15 phút."
TURNSTILE_STUB = """window.turnstileRenders = [];
window.turnstileCallbacks = {}; window.turnstileIssued = {};
window.turnstile = {
  render: (slot, options) => {
    window.turnstileRenders.push(slot.id);
    window.turnstileCallbacks[slot.id] = options.callback;
    window.turnstileIssued[slot.id] = 1; options.callback(slot.id + '-1'); return slot.id;
  },
  reset: id => {
    window.turnstileIssued[id] += 1;
    window.turnstileCallbacks[id](id + '-' + window.turnstileIssued[id]);
  },
};"""


@contextmanager
def sign_in_page(width, height, *, enabled=True, turnstile=False):
    submitted, answers = [], []

    def intercept(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/auth/session":
            route.fulfill(json={"authenticated": False})
        elif path == "/auth/config":
            route.fulfill(json={
                "turnstile_enabled": turnstile,
                "turnstile_site_key": "synthetic",
                "password_reset_enabled": enabled,
            })
        elif path == "/turnstile/v0/api.js":
            route.fulfill(body=TURNSTILE_STUB, content_type="text/javascript")
        elif request.method == "POST" and path.startswith("/auth/"):
            submitted.append((path, request.post_data_json))
            status, payload = answers.pop(0)
            route.fulfill(status=status, json=payload)
        elif not common_route(route, authenticated=False):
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
        with page.expect_response("**/auth/config"):
            page.goto(BASE + "/", wait_until="commit")
        expect(page.locator("#auth-login-form")).to_be_visible(timeout=15000)
        yield page, submitted, answers
        assert not errors
        browser.close()


def fill_confirm(page, code="abcd efgh", password=NEW_PASSWORD, repeat=NEW_PASSWORD):
    page.locator("#auth-reset-code").fill(code)
    page.locator("#auth-reset-password").fill(password)
    page.locator("#auth-reset-password-confirm").fill(repeat)
    page.locator("#auth-reset-confirm-form button[type=submit]").click()


def screenshots(page, name):
    """Both themes: nothing scrolls sideways; pictures are kept when a folder is named."""
    for theme in ("dark", "light"):
        page.locator(f'[data-theme-choice="{theme}"]').click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        folder = os.environ.get("RESET_SCREENSHOTS")
        if folder:
            width = page.viewport_size["width"]
            page.screenshot(path=str(Path(folder) / f"{name}-{theme}-{width}.png"),
                            animations="disabled", full_page=True)


@pytest.mark.parametrize("width,height", SIZES)
def test_link_is_hidden_when_recovery_is_disabled(width, height):
    with sign_in_page(width, height, enabled=False) as (page, submitted, _):
        expect(page.locator("#auth-forgot-password")).to_be_hidden()
        expect(page.locator("#auth-reset-request-form")).to_be_hidden()
        expect(page.locator("#auth-reset-confirm-form")).to_be_hidden()
        assert not submitted


@pytest.mark.parametrize("width,height", [*SIZES, (800, 450)])
def test_request_code_and_set_a_new_password(width, height):
    with sign_in_page(width, height) as (page, submitted, answers):
        link, notice = page.locator("#auth-forgot-password"), page.locator("#auth-notice")
        expect(link).to_have_text("Quên mật khẩu?")
        screenshots(page, "signin")

        page.locator("#auth-login-username").fill(EMAIL)
        page.locator("#auth-login-password").fill("synthetic-secret")
        link.focus()
        page.keyboard.press("Enter")
        name = page.locator("#auth-reset-username")
        expect(name).to_be_focused()
        expect(name).to_have_value(EMAIL)
        expect(page.locator("#auth-login-password")).to_have_value("")
        expect(page.locator("#auth-reset-request-form")).to_contain_text("cổng đào tạo VNU")
        assert page.locator("#system-auth form:visible").count() == 1
        screenshots(page, "request")

        answers.append((202, {"accepted": True}))
        page.locator("#auth-reset-request-form button[type=submit]").click()
        expect(notice).to_have_text(SENT)
        expect(page.locator("#auth-reset-code")).to_be_focused()
        expect(page.locator("#auth-reset-confirm-username")).to_have_value(EMAIL)
        expect(page.locator("#auth-reset-code")).to_have_attribute("autocomplete", "one-time-code")
        for field in ("#auth-reset-password", "#auth-reset-password-confirm"):
            expect(page.locator(field)).to_have_attribute("autocomplete", "new-password")
            expect(page.locator(field)).to_have_attribute("minlength", "12")
            expect(page.locator(field)).to_have_attribute("maxlength", "128")
        screenshots(page, "confirm")

        answers.append((200, {"reset": True}))
        fill_confirm(page, code="abcd-efgh ")
        expect(notice).to_contain_text("đăng nhập bằng mật khẩu mới")
        expect(page.locator("#auth-login-form")).to_be_visible()
        expect(page.locator("#auth-login-username")).to_have_value(EMAIL)
        expect(page.locator("#auth-login-password")).to_have_value("")
        expect(page.locator("#auth-login-password")).to_be_focused()
        expect(page.locator("#auth-reset-code")).to_have_value("")
        screenshots(page, "done")
        assert submitted == [
            ("/auth/password-reset/request", {"username": EMAIL}),
            ("/auth/password-reset/confirm",
             {"username": EMAIL, "code": "abcd-efgh ", "new_password": NEW_PASSWORD}),
        ]
        assert EMAIL not in page.url
        assert page.evaluate(
            "secret => !JSON.stringify([localStorage, sessionStorage]).includes(secret)",
            NEW_PASSWORD)


@pytest.mark.parametrize("width,height", SIZES)
def test_wrong_code_mismatch_have_code_and_back(width, height):
    with sign_in_page(width, height) as (page, submitted, answers):
        notice = page.locator("#auth-notice")
        code = page.locator("#auth-reset-code")
        passwords = page.locator("#auth-reset-confirm-form input[type=password]")
        page.locator("#auth-forgot-password").click()
        page.locator("#auth-reset-username").fill("admin")
        page.locator("#auth-reset-have-code").click()
        expect(page.locator("#auth-reset-confirm-username")).to_have_value("admin")
        expect(code).to_be_focused()
        expect(notice).to_have_text("")

        fill_confirm(page, repeat=NEW_PASSWORD + "-other")
        expect(notice).to_have_text("Hai mật khẩu chưa khớp.")
        assert not submitted
        expect(code).to_have_value("abcd efgh")

        answers.append((400, {"detail": "reset_code_invalid"}))
        fill_confirm(page)
        expect(notice).to_contain_text("Mã không đúng")
        expect(page.locator("#auth-reset-confirm-username")).to_have_value("admin")
        expect(code).to_have_value("abcd efgh")
        for index in range(2):
            expect(passwords.nth(index)).to_have_value("")

        page.locator("#auth-reset-send-again").click()
        expect(page.locator("#auth-reset-username")).to_have_value("admin")
        answers.append((503, {"detail": "password_reset_unavailable"}))
        page.locator("#auth-reset-request-form button[type=submit]").click()
        expect(notice).to_contain_text("đang không khả dụng")
        page.locator("#auth-reset-request-back").click()
        expect(page.locator("#auth-login-form")).to_be_visible()
        expect(page.locator("#auth-login-username")).to_have_value("admin")
        expect(page.locator("#auth-login-password")).to_be_focused()
        expect(notice).to_have_text("")

        page.locator("#auth-forgot-password").click()
        page.locator("#auth-reset-have-code").click()
        expect(code).to_have_value("")  # leaving the flow forgets the code
        code.fill("abcd efgh")
        page.locator("#auth-reset-confirm-back").click()
        expect(page.locator("#auth-login-form")).to_be_visible()
        expect(code).to_have_value("")
        assert [path for path, _ in submitted] == [
            "/auth/password-reset/confirm", "/auth/password-reset/request"]


@pytest.mark.parametrize("width,height", SIZES)
def test_turnstile_has_its_own_widget_for_the_request(width, height):
    with sign_in_page(width, height, turnstile=True) as (page, submitted, answers):
        page.wait_for_function("window.turnstileRenders?.length === 1")
        page.locator("#auth-forgot-password").click()
        page.wait_for_function("window.turnstileRenders.length === 2")
        page.locator("#auth-reset-username").fill("admin")
        send = page.locator("#auth-reset-request-form button[type=submit]")

        answers.append((429, {"detail": "rate_limited"}))
        send.click()
        expect(page.locator("#auth-notice")).to_contain_text("quá nhiều lần")
        answers.append((202, {"accepted": True}))
        send.click()
        expect(page.locator("#auth-notice")).to_have_text(SENT)
        answers.append((200, {"reset": True}))
        fill_confirm(page)
        expect(page.locator("#auth-login-form")).to_be_visible()
        answers.append((401, {"detail": "signin_failed"}))
        page.locator("#auth-login-password").fill("synthetic-secret")
        page.locator("#auth-login-form button[type=submit]").click()
        expect(page.locator("#auth-notice")).to_contain_text("chưa đúng")

        assert [body.get("turnstile_token") for _, body in submitted] == [
            "auth-reset-turnstile-1", "auth-reset-turnstile-2", None, "auth-login-turnstile-1"]
        assert page.evaluate("window.turnstileRenders") == [
            "auth-login-turnstile", "auth-reset-turnstile"]


@pytest.mark.parametrize("width,height", SIZES)
def test_english_copy_and_language_switch(width, height):
    with sign_in_page(width, height) as (page, _, answers):
        page.locator('[data-language-choice="en"]').click()
        link = page.locator("#auth-forgot-password")
        expect(link).to_have_text("Forgot password?")
        link.click()
        expect(page.locator("#auth-card-title")).to_have_text("Reset password")
        form = page.locator("#auth-reset-request-form")
        expect(form).to_contain_text("Students reset their password at the VNU student portal")
        expect(form.get_by_label("Administrator username or email")).to_be_visible()
        expect(form.locator("button[type=submit]")).to_have_text("Send code")
        expect(page.locator("#auth-reset-have-code")).to_have_text("I already have a code")
        page.locator("#auth-reset-username").fill("admin")
        answers.append((202, {"accepted": True}))
        form.locator("button[type=submit]").click()
        notice = page.locator("#auth-notice")
        expect(notice).to_contain_text("a code has been sent")
        page.locator('[data-language-choice="vi"]').click()
        expect(notice).to_have_text(SENT)
        page.locator('[data-language-choice="en"]').click()
        answers.append((400, {"detail": "reset_code_invalid"}))
        fill_confirm(page)
        expect(notice).to_contain_text("The code is wrong")
        screenshots(page, "wrong-code-en")
