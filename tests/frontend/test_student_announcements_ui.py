"""Exercise the real announcement APIs through the static student dashboard."""

from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from app.main import app
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui


def test_student_dashboard_displays_published_announcements(verified_client, fake_accounts, monkeypatch):
    monkeypatch.setattr("app.announcements.service._mem_announcements", {})
    admin = verified_client
    for session in fake_accounts.sessions.values():
        session["role"] = "admin"

    source_url = "https://hus.vnu.edu.vn/"

    def create(title, audience):
        response = admin.post("/admin/announcements", json={
            "title": title, "content": "Lịch học mới\nThông tin chi tiết",
            "source_url": source_url, "audience": audience,
        })
        assert response.status_code == 201
        return response.json()["id"]

    def publish(announcement_id):
        response = admin.post(f"/admin/announcements/{announcement_id}/publish")
        assert response.status_code == 200

    student_title = "Thông báo học bổng"
    student_announcement = create(student_title, "students")
    publish(create("Thông báo giảng viên", "faculty"))
    calls = []
    fail_once = False
    with TestClient(app, base_url="http://127.0.0.1:8000") as student, sync_playwright() as playwright:
        fake_accounts.issue(student, owner="announcements-student")

        def intercept(route):
            nonlocal fail_once
            url = urlsplit(route.request.url)
            if url.path == "/academic/announcements":
                calls.append(url.query)
                if fail_once:
                    fail_once = False
                    route.fulfill(status=503, json={"detail": "storage_unavailable"})
                    return
                response = student.get(f"{url.path}?{url.query}")
                assert response.headers["cache-control"] == "private, no-store"
                route.fulfill(status=response.status_code, json=response.json())
            elif url.path == "/auth/session":
                response = student.get(url.path)
                route.fulfill(status=response.status_code, json=response.json())
            elif url.path.startswith("/me/") and url.path != "/me/sessions":
                route.fulfill(json={})
            elif not common_route(route):
                route.abort()

        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
        with browser:
            page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            page.route("**/*", intercept)
            with page.expect_response("**/academic/announcements?audience=students"):
                page.goto("http://127.0.0.1:8000/#dashboard")
            panel = page.locator("#student-announcements")
            expect(panel).to_be_hidden()

            publish(student_announcement)
            publish(create("Thông báo toàn trường", "all"))
            page.locator("#tab-btn-profile").click()
            page.locator("#tab-btn-dashboard").click()
            expect(panel.get_by_role("heading", name=student_title)).to_be_visible()
            expect(panel.get_by_role("heading", name="Thông báo toàn trường")).to_be_visible()
            expect(panel.get_by_text("Thông báo giảng viên", exact=True)).to_have_count(0)
            expect(panel.get_by_text("Lịch học mới Thông tin chi tiết").first).to_be_visible()
            expect(panel.get_by_role("link", name="Xem nguồn").first).to_have_attribute("href", source_url)

            fail_once = True
            page.locator("#tab-btn-profile").click()
            page.locator("#tab-btn-dashboard").click()
            expect(panel.get_by_role("status")).to_have_text("Không tải được thông báo.")
            retry = panel.get_by_role("button", name="Thử lại")
            retry.click()
            expect(retry).to_be_hidden()
            expect(panel.get_by_role("heading", name=student_title)).to_be_visible()
            assert calls and set(calls) == {"audience=students"}

            page.evaluate("window.systemAuth.expire()")
            expect(panel).to_be_hidden()
            expect(panel.locator("li")).to_have_count(0)
