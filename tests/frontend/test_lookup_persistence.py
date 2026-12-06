"""Test multi-session chat history persistence, collapsible panels, fresh chat on re-login, and account isolation."""

import json
import os
from datetime import datetime, timezone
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


def _derive_title(text: str) -> str:
    clean = " ".join((text or "").split()).strip()
    if not clean:
        return "Đoạn chat mới"
    return clean if len(clean) <= 60 else clean[:57].rstrip() + "…"


class _MockSessionStore:
    """In-memory mock matching the /hus/chat/sessions backend contract."""

    def __init__(self):
        self.data = {}

    def handle(self, route, account_id: str, expected_csrf: str | None = None) -> bool:
        url = route.request.url
        path = urlsplit(url).path
        if path != "/hus/chat/sessions" and not path.startswith("/hus/chat/sessions/"):
            return False

        if expected_csrf and route.request.method in {"POST", "DELETE"}:
            assert route.request.headers.get("x-csrf-token") == expected_csrf

        qs = parse_qs(urlsplit(url).query)
        major = qs.get("major", ["data_science"])[0]
        user_store = self.data.setdefault(account_id, {})
        major_sessions = user_store.setdefault(major, {})

        if path == "/hus/chat/sessions":
            if route.request.method == "GET":
                summaries = [
                    {
                        "session_id": sid,
                        "major": major,
                        "title": item["title"],
                        "message_count": len(item["messages"]),
                        "created_at": item["created_at"],
                        "updated_at": item["updated_at"],
                        "preview": item["preview"],
                    }
                    for sid, item in sorted(
                        major_sessions.items(),
                        key=lambda kv: kv[1]["updated_at"],
                        reverse=True,
                    )
                ]
                route.fulfill(json={"account_id": account_id, "major": major, "sessions": summaries})
                return True
            if route.request.method == "POST":
                body = json.loads(route.request.post_data or "{}")
                major = body.get("major", major)
                major_sessions = user_store.setdefault(major, {})
                sid = body.get("session_id") or f"s-{len(major_sessions) + 1}"
                now = datetime.now(timezone.utc).isoformat()
                item = major_sessions.setdefault(
                    sid,
                    {
                        "session_id": sid,
                        "major": major,
                        "title": body.get("title") or "Đoạn chat mới",
                        "created_at": now,
                        "updated_at": now,
                        "preview": "",
                        "messages": [],
                    },
                )
                route.fulfill(
                    json={
                        "session": {
                            "session_id": sid,
                            "major": major,
                            "title": item["title"],
                            "message_count": len(item["messages"]),
                            "created_at": item["created_at"],
                            "updated_at": item["updated_at"],
                            "preview": item["preview"],
                        }
                    }
                )
                return True
            if route.request.method == "DELETE":
                user_store[major] = {}
                route.fulfill(json={"status": "cleared"})
                return True

        suffix = path.removeprefix("/hus/chat/sessions/")
        if suffix.endswith("/messages") and route.request.method == "POST":
            sid = suffix[: -len("/messages")]
            body = json.loads(route.request.post_data or "{}")
            major = body.get("major", major)
            major_sessions = user_store.setdefault(major, {})
            now = body.get("timestamp") or datetime.now(timezone.utc).isoformat()
            item = major_sessions.setdefault(
                sid,
                {
                    "session_id": sid,
                    "major": major,
                    "title": "Đoạn chat mới",
                    "created_at": now,
                    "updated_at": now,
                    "preview": "",
                    "messages": [],
                },
            )
            text = body.get("text", "")
            item["messages"].append(
                {
                    "role": body["role"],
                    "text": text,
                    "citations": body.get("citations", []),
                    "generation_mode": body.get("generation_mode"),
                    "timestamp": now,
                }
            )
            if body["role"] == "user" and (not item["title"] or item["title"] == "Đoạn chat mới"):
                item["title"] = _derive_title(text)
            item["updated_at"] = now
            item["preview"] = _derive_title(text)
            route.fulfill(
                json={
                    "status": "saved",
                    "session_id": sid,
                    "title": item["title"],
                    "count": len(item["messages"]),
                }
            )
            return True

        sid = suffix.split("/", 1)[0]
        if route.request.method == "GET":
            item = major_sessions.get(sid)
            if not item:
                route.fulfill(status=404, json={"detail": "session_not_found"})
                return True
            route.fulfill(
                json={
                    "account_id": account_id,
                    "session_id": sid,
                    "major": major,
                    "title": item["title"],
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "messages": item["messages"],
                }
            )
            return True

        if route.request.method == "DELETE":
            if sid not in major_sessions:
                route.fulfill(status=404, json={"detail": "session_not_found"})
                return True
            del major_sessions[sid]
            route.fulfill(json={"status": "deleted", "session_id": sid})
            return True

        return False


def test_lookup_history_persists_across_f5_reload():
    store = _MockSessionStore()
    account_id = session_payload()["account"]["account_id"]
    catalog_requests = []
    chat_requests = []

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
        elif store.handle(route, account_id, expected_csrf="synthetic-browser-csrf"):
            return
        elif path == "/hus/questions":
            catalog_requests.append(url)
            assert common_route(route), url
        elif path == "/hus/chat":
            chat_requests.append(url)
            route.fulfill(
                json={
                    "mode": "hus_rag",
                    "reply": "### Thông tin học phần\n- **Mã học phần:** MAT2400 [1]\n- **Tên:** Giải tích 1",
                    "generation_mode": "grounded_llm",
                    "hus_answer": {
                        "status": "answered",
                        "citations": [
                            {
                                "citation_id": 1,
                                "label": "QĐ 3569",
                                "evidence_kind": "pdf",
                                "availability": "available",
                                "open_url": "/hus/sources/b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2?page=10#page=10",
                                "document_sha256": "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2",
                                "pdf_page": 10,
                            }
                        ],
                    },
                }
            )
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        # 1. Open workspace with hash #lookup
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")

        # 2. The introduction appears once and makes no request of its own.
        expect(page.locator("#lookup-major")).to_be_visible()
        expect(page.locator("#lookup-question")).to_be_visible()
        expect(page.locator("#lookup-catalog-toggle")).to_have_count(0)
        expect(page.locator(".rag-message")).to_have_count(1)
        welcome = page.locator(".rag-message-assistant")
        expect(welcome).to_contain_text("trợ lý")
        expect(welcome).to_contain_text("khung chương trình")
        expect(welcome.locator(".rag-content-list li")).to_have_count(4)
        expect(welcome).to_contain_text("MAT3507 có môn tiên quyết nào?")
        expect(welcome).to_contain_text("phiên bản chương trình hiển thị bên cạnh")
        expect(welcome.locator(".rag-avatar")).to_have_count(0)
        expect(welcome.locator(".rag-message-speaker:not(.sr-only)")).to_have_count(0)
        assert not catalog_requests and not chat_requests and not store.data.get(account_id, {}).get("data_science")
        page.locator('[data-language-choice="en"]').click()
        expect(welcome).to_contain_text("HUS Q&A assistant")
        expect(welcome).to_contain_text("What are the prerequisites for MAT3507?")
        expect(welcome).to_contain_text("check the curriculum version next to it")
        page.locator('[data-language-choice="vi"]').click()
        expect(welcome).to_contain_text("khung chương trình")

        # 3. Ask question -> creates named session in Session History
        page.locator("#lookup-question").fill("giải tích 1 học gì?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message")).to_have_count(3)
        expect(page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Thông tin học phần")

        page.wait_for_function("""async () => {
            const res = await fetch('/hus/chat/sessions?major=data_science');
            const body = await res.json();
            return body.sessions?.length === 1 && body.sessions[0].message_count === 2;
        }""")

        # 4. Trigger F5 Reload within same login tab
        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()
        expect(page.locator("#tab-lookup")).to_be_visible()

        # 5. Active session persists across F5 in the same login tab
        expect(page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Thông tin học phần")
        expect(page.locator(".rag-course-card")).to_be_visible()
        expect(page.locator(".rag-message-assistant")).to_have_count(1)
        expect(page.locator(".rag-message-assistant .rag-avatar")).to_have_count(0)
        expect(page.locator(".rag-message-user .rag-avatar")).to_have_count(0)
        expect(page.locator(".rag-message-user .rag-message-speaker:not(.sr-only)")).to_have_count(0)
        evidence_dir = os.environ.get("HUS_SECURITY_SCREENSHOTS")
        if evidence_dir:
            Path(evidence_dir).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(evidence_dir) / "history-restored.png"), full_page=True)

        # 6. Click "+ Đoạn chat mới" -> blank chat, while past session stays in Session History
        expect(page.locator("#lookup-new-chat")).to_be_visible()
        page.locator("#lookup-new-chat").click()
        expect(page.locator(".rag-message")).to_have_count(1)
        expect(page.locator(".rag-message-user")).to_have_count(0)
        expect(page.locator(".rag-message-assistant").first).to_contain_text("khung chương trình")

        # 7. Open Session History and click past session -> restores previous chat
        page.locator("#lookup-history-toggle").click()
        expect(page.locator("#lookup-history")).to_be_visible()
        expect(page.locator("#lookup-history-list .lookup-session-select")).to_have_count(1)
        expect(page.locator("#lookup-history-list .lookup-session-title").first).to_contain_text("giải tích 1 học gì?")
        page.locator("#lookup-history-list .lookup-session-select").first.click()
        expect(page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")

        # 8. Fresh login (new browser context / cleared sessionStorage) MUST auto-open a NEW blank chat
        fresh_context = browser.new_context(viewport={"width": 1440, "height": 900})
        fresh_page = fresh_context.new_page()
        fresh_page.route("**/*", intercept)
        fresh_page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")
        expect(fresh_page.locator(".rag-message")).to_have_count(1)
        expect(fresh_page.locator(".rag-message-user")).to_have_count(0)
        expect(fresh_page.locator(".rag-message-assistant").first).to_contain_text("khung chương trình")
        assert not catalog_requests and len(chat_requests) == 1
        # Past session is still safely listed in Session History
        fresh_page.locator("#lookup-history-toggle").click()
        expect(fresh_page.locator("#lookup-history-list .lookup-session-select")).to_have_count(1)
        fresh_page.locator("#lookup-history-list .lookup-session-select").first.click()
        expect(fresh_page.locator(".rag-message-user")).to_contain_text("giải tích 1 học gì?")
        fresh_context.close()

        if evidence_dir:
            page.screenshot(path=str(Path(evidence_dir) / "history-cleared.png"), full_page=True)
        browser.close()


def test_lookup_history_isolated_between_accounts():
    """Verify User B cannot see User A's sessions, and re-login opens a fresh blank chat while preserving history."""
    store = _MockSessionStore()
    current_account = ["student-user-A"]
    current_auth_session = ["auth-session-A1"]

    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(
                json={
                    "authenticated": True,
                    "account": {
                        "account_id": current_account[0],
                        "session_id": current_auth_session[0],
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
        elif store.handle(route, current_account[0], expected_csrf="fake-csrf-token"):
            return
        elif path == "/hus/chat":
            route.fulfill(
                json={
                    "mode": "basic_chat",
                    "reply": f"Trả lời cho {current_account[0]}",
                    "hus_answer": None,
                }
            )
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        # 1. Login as User A and chat
        current_account[0] = "student-user-A"
        current_auth_session[0] = "auth-session-A1"
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")

        page.locator("#lookup-question").fill("Câu hỏi bí mật của User A")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message-user")).to_contain_text("Câu hỏi bí mật của User A")

        page.wait_for_function("""async () => {
            const response = await fetch('/hus/chat/sessions?major=data_science');
            const body = await response.json();
            return body.sessions?.length === 1 && body.sessions[0].message_count === 2;
        }""")

        # 2. Switch session to User B and reload
        current_account[0] = "student-user-B"
        current_auth_session[0] = "auth-session-B1"
        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()

        # User B sees blank chat AND zero sessions from User A
        expect(page.locator(".rag-message-user")).to_have_count(0)
        expect(page.locator("#lookup-messages")).not_to_contain_text("Câu hỏi bí mật của User A")
        expect(page.locator(".rag-message-assistant").first).to_contain_text("khung chương trình")
        page.locator("#lookup-history-toggle").click()
        expect(page.locator("#lookup-history-list .lookup-session-item")).to_have_count(0)

        # 3. Re-login as User A (new auth session_id!) -> opens NEW blank chat automatically,
        # while User A's previous session remains accessible in Session History!
        current_account[0] = "student-user-A"
        current_auth_session[0] = "auth-session-A2"
        page.reload(wait_until="networkidle")
        page.locator("#tab-btn-lookup").click()

        expect(page.locator(".rag-message-user")).to_have_count(0)
        expect(page.locator(".rag-message-assistant").first).to_contain_text("khung chương trình")
        if not page.locator("#lookup-history").is_visible():
            page.locator("#lookup-history-toggle").click()
        expect(page.locator("#lookup-history-list .lookup-session-select")).to_have_count(1)
        page.locator("#lookup-history-list .lookup-session-select").first.click()
        expect(page.locator(".rag-message-user")).to_contain_text("Câu hỏi bí mật của User A")

        browser.close()


def test_in_page_account_switch_isolation_without_reload():
    """Verify that in-page account transitions via workspace:account-change isolate history without reload."""
    store = _MockSessionStore()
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
                        "session_id": f"sess-{current_account[0]}",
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
        elif store.handle(route, current_account[0]):
            return
        elif path == "/hus/chat":
            route.fulfill(
                json={
                    "mode": "basic_chat",
                    "reply": f"Tin nhắn riêng của {current_account[0]}",
                    "hus_answer": None,
                }
            )
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        current_account[0] = "user-1"
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")

        # User 1 sends message
        page.locator("#lookup-question").fill("Tin mật User 1")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message-user")).to_contain_text("Tin mật User 1")

        # Ensure User 1's async session writes finish before the mock switches identities.
        page.wait_for_function("""async () => {
            const response = await fetch('/hus/chat/sessions?major=data_science');
            const body = await response.json();
            return body.sessions?.length === 1 && body.sessions[0].message_count === 2;
        }""")

        # In-page account switch to user-2 without reload
        current_account[0] = "user-2"
        page.evaluate("""() => {
            window.systemAuth = {
                authenticated: true,
                csrf: 'fake-csrf-token',
                account: {
                    account_id: 'user-2',
                    session_id: 'sess-user-2',
                    vnu_subject: 'user-2',
                    role: 'student',
                    display_name: 'Student 2'
                }
            };
            document.dispatchEvent(new CustomEvent('workspace:account-change'));
        }""")

        # User 2 should NOT see User 1's secret message or sessions
        expect(page.locator("#lookup-messages")).not_to_contain_text("Tin mật User 1")
        expect(page.locator(".rag-message-assistant").first).to_contain_text("khung chương trình")
        page.locator("#lookup-history-toggle").click()
        expect(page.locator("#lookup-history-list .lookup-session-item")).to_have_count(0)

        browser.close()


def test_lookup_ai_badge_matches_generation_mode():
    """Verify local welcome and deterministic F2 markdown/citations never show AI badge, while real LLM turns do."""
    store = _MockSessionStore()
    account_id = session_payload()["account"]["account_id"]
    responses = [
        {
            "mode": "hus_rag",
            "reply": "### Thông tin học phần\n- **Mã học phần:** MAT2400 [1]\n- **Tên:** Giải tích 1",
            "generation": {"used": False},
            "hus_answer": {
                "status": "answered",
                "citations": [
                    {
                        "citation_id": 1,
                        "label": "QĐ 3569",
                        "evidence_kind": "pdf",
                        "availability": "available",
                        "open_url": "/hus/sources/b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2?page=10#page=10",
                        "document_sha256": "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2",
                        "pdf_page": 10,
                    }
                ],
            },
        },
        {
            "mode": "hus_rag",
            "reply": "Giải tích 1 gồm giới hạn, đạo hàm và tích phân [1].",
            "generation": {"used": True},
            "hus_answer": {
                "status": "answered",
                "citations": [
                    {
                        "citation_id": 1,
                        "label": "QĐ 3569",
                        "evidence_kind": "pdf",
                        "availability": "available",
                        "open_url": "/hus/sources/b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2?page=10#page=10",
                        "document_sha256": "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2",
                        "pdf_page": 10,
                    }
                ],
            },
        },
    ]

    def intercept(route):
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path.startswith("/me/"):
            route.fulfill(
                json={
                    "subject": "synthetic-only",
                    "fetched_at": "2026-10-23T00:00:00+00:00",
                    "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
                    "snapshot": {"source_summary": [], "unknown_rows": [], "attempts": []},
                }
            )
        elif store.handle(route, account_id, expected_csrf="synthetic-browser-csrf"):
            return
        elif path == "/hus/chat":
            route.fulfill(json=responses.pop(0))
        else:
            assert common_route(route), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)

        page.goto("http://127.0.0.1:8000/#lookup", wait_until="networkidle")

        # 1. Local welcome message never shows AI badge
        expect(page.locator(".rag-message-assistant")).to_have_count(1)
        expect(page.locator(".rag-message-assistant .rag-badge-llm")).to_have_count(0)

        # 2. Deterministic F2 response with ### / ** / [1] never falsely shows AI badge
        page.locator("#lookup-question").fill("MAT2400 có mấy tín chỉ?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message-assistant")).to_have_count(2)
        expect(page.locator(".rag-message-assistant").nth(1)).to_contain_text("MAT2400")
        expect(page.locator(".rag-message-assistant").nth(1).locator(".rag-badge-llm")).to_have_count(0)

        # 3. Real model response (generation.used === true) shows AI badge
        page.locator("#lookup-question").fill("Giải tích 1 học gì?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            page.locator("#lookup-send").click()

        expect(page.locator(".rag-message-assistant")).to_have_count(3)
        expect(page.locator(".rag-message-assistant").nth(2).locator(".rag-badge-llm")).to_have_count(1)

        browser.close()
