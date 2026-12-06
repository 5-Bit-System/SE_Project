"""Test checkpointer-backed chat history persistence across F5 reload, New Chat, and account switch."""

from __future__ import annotations

import json
import os
from pathlib import Path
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


def test_lookup_history_persists_across_f5_reload():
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
            if route.request.method == "POST":
                raise AssertionError("Client must not POST /hus/chat/history")
            qs = parse_qs(urlsplit(url).query)
            major = qs.get("major", ["data_science"])[0]
            if route.request.method == "DELETE":
                assert route.request.headers.get("x-csrf-token") == "synthetic-browser-csrf"
                server_history[major] = []
                route.fulfill(json={"status": "cleared"})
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
            major = req_data.get("major", "data_science")
            citations = [
                {
                    "citation_id": "1",
                    "label": "QĐ 3569",
                    "evidence_kind": "pdf",
                    "availability": "available",
                    "open_url": "/hus/sources/b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2?page=10#page=10",
                    "document_sha256": "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2",
                    "pdf_page": 10,
                }
            ]
            reply = "### Thông tin học phần\n- **Mã học phần:** MAT2400 [1]\n- **Tên:** Giải tích 1"
            server_history.setdefault(major, []).extend(
                [
                    {"role": "user", "reply": req_data["question"], "citations": []},
                    {"role": "assistant", "reply": reply, "citations": citations, "generation_mode": "grounded_llm"},
                ]
            )
            route.fulfill(
                json={
                    "mode": "hus_rag",
                    "reply": reply,
                    "generation_mode": "grounded_llm",
                    "hus_answer": {"status": "answered", "citations": citations},
                }
            )
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")
        expect(page.locator("#lookup-major")).to_be_visible()
        expect(page.locator(".rag-message")).to_have_count(1)

        page.locator("#lookup-question").fill("giải tích 1 học gì?")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message")).to_have_count(3)
        expect(page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Thông tin học phần")

        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#tab-lookup")).to_be_visible()
        expect(page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")
        expect(page.locator(".rag-course-card")).to_be_visible()

        evidence_dir = os.environ.get("HUS_SECURITY_SCREENSHOTS")
        if evidence_dir:
            Path(evidence_dir).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(evidence_dir) / "history-restored.png"), full_page=True)

        page.locator("#lookup-new-chat").click()
        expect(page.locator(".rag-message")).to_have_count(1)
        expect(page.locator(".rag-message-user")).to_have_count(0)
        browser.close()


def test_lookup_history_isolated_between_accounts():
    server_histories: dict[str, dict[str, list[dict]]] = {}
    current_account = ["student-user-A"]

    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(
                json={
                    "authenticated": True,
                    "account": {
                        "account_id": current_account[0],
                        "vnu_subject": current_account[0],
                        "role": "student",
                        "display_name": f"Student {current_account[0]}",
                    },
                    "csrf_token": "fake-csrf-token",
                }
            )
        elif path.startswith("/me/"):
            route.fulfill(
                json={
                    "subject": current_account[0],
                    "fetched_at": "2026-10-23T00:00:00+00:00",
                    "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
                    "snapshot": {"source_summary": [], "unknown_rows": [], "attempts": []},
                }
            )
        elif path == "/hus/chat/history":
            qs = parse_qs(urlsplit(url).query)
            major = qs.get("major", ["data_science"])[0]
            user_store = server_histories.setdefault(current_account[0], {})
            if route.request.method == "DELETE":
                user_store[major] = []
                route.fulfill(json={"status": "cleared"})
            else:
                route.fulfill(
                    json={
                        "account_id": current_account[0],
                        "major": major,
                        "messages": user_store.get(major, []),
                    }
                )
        elif path == "/hus/chat":
            req_data = json.loads(route.request.post_data)
            major = req_data.get("major", "data_science")
            reply = f"Trả lời cho {current_account[0]}"
            user_store = server_histories.setdefault(current_account[0], {})
            user_store.setdefault(major, []).extend(
                [
                    {"role": "user", "reply": req_data["question"], "citations": []},
                    {"role": "assistant", "reply": reply, "citations": []},
                ]
            )
            route.fulfill(json={"mode": "basic_chat", "reply": reply, "hus_answer": None})
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        current_account[0] = "student-user-A"
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")
        page.locator("#lookup-question").fill("Câu hỏi bí mật của User A")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            page.locator("#lookup-send").click()
        expect(page.locator(".rag-message-user")).to_contain_text("Câu hỏi bí mật của User A")

        current_account[0] = "student-user-B"
        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()
        expect(page.locator(".rag-message-user")).to_have_count(0)
        expect(page.locator("#lookup-messages")).not_to_contain_text("Câu hỏi bí mật của User A")

        current_account[0] = "student-user-A"
        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()
        expect(page.locator(".rag-message-user")).to_contain_text("Câu hỏi bí mật của User A")
        browser.close()


def test_in_page_account_switch_isolation_without_reload():
    server_histories: dict[str, dict[str, list[dict]]] = {}
    current_account = ["user-1"]

    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(
                json={
                    "authenticated": True,
                    "account": {
                        "account_id": current_account[0],
                        "vnu_subject": current_account[0],
                        "role": "student",
                        "display_name": f"Student {current_account[0]}",
                    },
                    "csrf_token": "fake-csrf-token",
                }
            )
        elif path.startswith("/me/"):
            route.fulfill(
                json={
                    "subject": current_account[0],
                    "fetched_at": "2026-10-23T00:00:00+00:00",
                    "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
                    "snapshot": {"source_summary": [], "unknown_rows": [], "attempts": []},
                }
            )
        elif path == "/hus/chat/history":
            qs = parse_qs(urlsplit(url).query)
            major = qs.get("major", ["data_science"])[0]
            user_store = server_histories.setdefault(current_account[0], {})
            route.fulfill(
                json={
                    "account_id": current_account[0],
                    "major": major,
                    "messages": user_store.get(major, []),
                }
            )
        elif path == "/hus/chat":
            req_data = json.loads(route.request.post_data)
            major = req_data.get("major", "data_science")
            reply = f"Tin nhắn riêng của {current_account[0]}"
            user_store = server_histories.setdefault(current_account[0], {})
            user_store.setdefault(major, []).extend(
                [
                    {"role": "user", "reply": req_data["question"], "citations": []},
                    {"role": "assistant", "reply": reply, "citations": []},
                ]
            )
            route.fulfill(json={"mode": "basic_chat", "reply": reply, "hus_answer": None})
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        current_account[0] = "user-1"
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")
        page.locator("#lookup-question").fill("Tin mật User 1")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            page.locator("#lookup-send").click()
        expect(page.locator(".rag-message-user")).to_contain_text("Tin mật User 1")

        current_account[0] = "user-2"
        page.evaluate(
            """() => {
            window.systemAuth = {
                authenticated: true,
                csrf: 'fake-csrf-token',
                account: {
                    account_id: 'user-2',
                    vnu_subject: 'user-2',
                    role: 'student',
                    display_name: 'Student 2'
                }
            };
            document.dispatchEvent(new CustomEvent('workspace:account-change'));
        }"""
        )
        expect(page.locator("#lookup-messages")).not_to_contain_text("Tin mật User 1")
        expect(page.locator(".rag-message-assistant").first).to_contain_text("Xin chào!")
        browser.close()
