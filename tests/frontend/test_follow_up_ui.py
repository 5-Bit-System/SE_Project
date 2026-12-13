"""End-to-end Playwright tests verifying lookup auth guard, no Gemini checkbox, and follow-up flow."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui


def _launch_browser(p):
    try:
        return p.chromium.launch(headless=True)
    except PlaywrightError:
        return p.chromium.launch(channel="chrome", headless=True)


def test_follow_up_pronoun_resolution_in_ui():
    chat_requests = []
    server_history: dict[str, list[dict]] = {}

    sample = {
        "subject": "synthetic-only",
        "fetched_at": "2026-10-23T00:00:00+00:00",
        "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
        "snapshot": {"source_summary": [["Tổng tín chỉ: 6"]], "unknown_rows": [], "attempts": []},
    }

    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path.startswith("/me/"):
            route.fulfill(json=sample)
        elif path == "/hus/chat/history":
            qs = parse_qs(urlsplit(url).query)
            major = qs.get("major", ["data_science"])[0]
            if route.request.method == "DELETE":
                assert route.request.headers.get("x-csrf-token") == "synthetic-browser-csrf"
                server_history[major] = []
                route.fulfill(json={"status": "cleared"})
            elif route.request.method == "POST":
                raise AssertionError("Client must not POST /hus/chat/history")
            else:
                route.fulfill(
                    json={
                        "account_id": "synthetic-student",
                        "major": major,
                        "messages": server_history.get(major, []),
                    }
                )
        elif path == "/hus/chat":
            assert route.request.headers.get("x-csrf-token") == "synthetic-browser-csrf"
            req_data = json.loads(route.request.post_data)
            assert "allow_llm_rewrite" not in req_data
            chat_requests.append(req_data)
            major = req_data.get("major", "data_science")
            code = req_data.get("course_code")
            if req_data["question"] == "môn đó có điều kiện tiên quyết không?" or code == "CME1000":
                reply_text = "### Thông tin học phần\n- **Mã học phần:** CME1000\n- **Điều kiện tiên quyết:** Không"
                facts = {"course_code": "CME1000", "field": "prerequisites"}
            else:
                reply_text = "### Thông tin học phần\n- **Mã học phần:** CME1000\n- **Số tín chỉ:** 3"
                facts = {"course_code": "CME1000", "credits": 3}
            server_history.setdefault(major, []).extend(
                [
                    {"role": "user", "reply": req_data["question"], "citations": []},
                    {"role": "assistant", "reply": reply_text, "citations": [], "generation_mode": "grounded_llm"},
                ]
            )
            route.fulfill(
                json={
                    "mode": "hus_rag",
                    "reply": reply_text,
                    "generation_mode": "grounded_llm",
                    "hus_answer": {"status": "answered", "facts": facts, "citations": []},
                }
            )
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)
        page.goto("http://localhost:8000/")

        page.locator("#tab-btn-lookup").click()
        question_input = page.locator("#lookup-question")
        send_btn = page.locator("#lookup-send")
        expect(question_input).to_be_visible()
        # Gemini toggle checkbox must be completely removed
        expect(page.locator("#lookup-rewrite")).to_have_count(0)

        question_input.fill("môn CME1000 có mấy tín chỉ")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_contain_text("CME1000")
        assert len(chat_requests) == 1
        assert "course_code" not in chat_requests[0] or chat_requests[0]["course_code"] is None

        question_input.fill("môn đó có điều kiện tiên quyết không?")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Điều kiện tiên quyết")
        assert chat_requests[1].get("course_code") is None

        question_input.fill("môn này có khó k")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        assert chat_requests[2]["course_code"] == "CME1000"

        page.locator("#lookup-new-chat").click()
        expect(page.locator(".rag-message")).to_have_count(1)

        question_input.fill("môn đó học như thế nào?")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_be_visible()
        assert "course_code" not in chat_requests[3] or chat_requests[3]["course_code"] is None
        browser.close()


def test_unauthenticated_lookup_prompts_login_and_disables_input():
    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload(authenticated=False))
        else:
            assert common_route(route, authenticated=False), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)
        page.goto("http://localhost:8000/#lookup", wait_until="networkidle")
        expect(page.locator("#lookup-status")).to_contain_text("đăng nhập")
        expect(page.locator("#lookup-question")).to_be_disabled()
        expect(page.locator("#lookup-send")).to_be_disabled()
        browser.close()
