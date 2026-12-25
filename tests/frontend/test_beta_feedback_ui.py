"""Browser behavior for the shared beta UI, with synthetic sessions."""

import base64
import json
import os
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.api.test_beta_feedback import attachment
from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload
from tests.frontend.presentation_fixture import common_route
from tests.frontend.test_mobile_layout_ui import DESKTOP, open_app

pytestmark = pytest.mark.ui


@pytest.mark.parametrize("width", [390, 1440])
def test_student_and_admin_beta_layout(width):
    report = {
        "id": 24, "page": "gpa", "description": "Synthetic report details", "status": "new",
        "created_at": "2026-12-09T00:00:00Z", "images": [{"id": 1, "position": 1, "size": 100}],
    }
    base = os.environ.get("BETA_UI_TEST_BASE", "http://127.0.0.1:8000")
    live = bool(os.environ.get("BETA_UI_TEST_BASE"))
    submitted = []
    is_admin = False

    def intercept(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/auth/session":
            state = session_payload()
            if is_admin:
                state["account"].update(role="admin", auth_method="local", email="sample@example.test")
            route.fulfill(json=state)
        elif path == "/me/profile":
            route.fulfill(json=EMPTY_PROFILE)
        elif path == "/me/beta-feedback/config":
            route.fulfill(json={"enabled": True})
        elif path == "/me/beta-feedback":
            submitted.append((request.post_data_json, request.headers["x-csrf-token"]))
            route.fulfill(status=201, json={"id": 24})
        elif path == "/admin/beta-feedback":
            route.fulfill(json={"reports": [{
                **report, "preview": report["description"], "image_count": 1,
            }], "has_more": False})
        elif path == "/admin/beta-feedback/24":
            if request.method == "PATCH":
                report["status"] = request.post_data_json["status"]
            route.fulfill(json=report)
        elif path == "/admin/beta-feedback/24/images/1":
            route.fulfill(body=base64.b64decode(attachment()), content_type="image/png")
        elif live and request.url.startswith(base + "/") and (path == "/" or path.startswith(("/static/", "/assets/"))):
            route.continue_()
        elif not common_route(route):
            route.fulfill(status=404, body=json.dumps({"detail": "fixture"}))

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Error:
            browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": width, "height": 850})
        page.on("pageerror", lambda error: print("Page error:", error))
        page.on("requestfailed", lambda request: print("Request failed:", request.url, request.failure))
        if live:
            page.route(re.compile(r"^" + re.escape(base) + r"/(?:auth/|me/|admin/|hus/)"), intercept)
        else:
            page.route("**/*", intercept)
        page.goto(base + "/?beta-ui=student#gpa", wait_until="commit", timeout=12000)
        launch = page.get_by_role("button", name="Báo lỗi beta")
        expect(launch).to_be_visible(timeout=15000)
        expect(page.locator(".beta-dialog")).not_to_be_visible()
        launch.click()
        modal = page.get_by_role("dialog", name="Báo lỗi beta")
        expect(modal).to_be_visible()
        box = modal.bounding_box()
        assert box and abs(box["x"] + box["width"] / 2 - width / 2) < 3
        assert abs(box["y"] + box["height"] / 2 - 850 / 2) < 3
        modal.locator("textarea").fill("Synthetic report details")
        modal.locator('input[type="file"]').set_input_files({
            "name": "sample.png", "mimeType": "image/png", "buffer": base64.b64decode(attachment()),
        })
        expect(modal.locator(".beta-picked img")).to_be_visible()
        modal.get_by_role("button", name="Gửi báo cáo").click()
        expect(modal.get_by_role("status")).to_contain_text("#BL-024")
        assert submitted[0][0]["page"] == "gpa"
        assert len(submitted[0][0]["images"]) == 1
        assert submitted[0][1] == "synthetic-browser-csrf"
        modal.get_by_role("button", name="Đóng").click()
        expect(launch).to_be_focused()

        is_admin = True
        page.goto(base + "/?beta-ui=admin#admin/beta-feedback", wait_until="commit", timeout=12000)
        expect(page.locator("#admin-panel-beta-feedback")).to_be_visible()
        expect(page.get_by_text("Ảnh đính kèm (1)", exact=True)).to_be_visible()
        expect(page.locator(".beta-gallery img")).to_be_visible()
        page.get_by_role("button", name="Xem ảnh", exact=True).click()
        expect(page.locator(".beta-viewer")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(".beta-viewer")).not_to_be_visible()
        page.get_by_label("Trạng thái", exact=True).select_option("working")
        expect(page.get_by_text("Đã lưu trạng thái.")).to_be_visible()
        assert report["status"] == "working"
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()


@pytest.mark.parametrize("lang,message", [("vi", "Hãy nhập mô tả lỗi."), ("en", "Please describe the problem.")])
def test_blank_description_asks_for_text_and_sends_nothing(lang, message):
    with open_app("student", DESKTOP) as page:
        sent = []
        page.on("request", lambda request: sent.append(request.url) if request.method == "POST" else None)
        page.evaluate("lang => window.workspaceI18n.setLanguage(lang)", lang)
        page.get_by_role("button", name={"vi": "Báo lỗi beta", "en": "Beta feedback"}[lang]).click()
        modal = page.locator(".beta-dialog")
        modal.locator("textarea").fill("   \n ")
        modal.locator("button[type=submit]").click()
        expect(modal.get_by_role("status")).to_have_text(message)
        expect(modal.locator("textarea")).to_be_focused()
        assert not [url for url in sent if url.endswith("/me/beta-feedback")]


def test_blank_description_message_goes_once_answered_or_closed():
    with open_app("student", DESKTOP) as page:
        page.get_by_role("button", name="Báo lỗi beta").click()
        modal = page.locator(".beta-dialog")
        field, status = modal.locator("textarea"), modal.locator(".beta-message")

        def send_blank():
            field.fill("  ")
            modal.locator("button[type=submit]").click()
            expect(status).to_have_text("Hãy nhập mô tả lỗi.")

        send_blank()
        field.fill("    ")
        expect(status).to_have_text("Hãy nhập mô tả lỗi.")
        field.fill("Synthetic report details")
        expect(status).to_have_text("")
        for close in (lambda: modal.get_by_role("button", name="Đóng").click(), lambda: page.keyboard.press("Escape")):
            send_blank()
            close()
            expect(modal).not_to_be_visible()
            page.get_by_role("button", name="Báo lỗi beta").click()
            expect(status).to_have_text("")
