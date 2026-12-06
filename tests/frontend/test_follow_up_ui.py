"""End-to-end Playwright tests verifying follow-up pronoun resolution in HUS lookup tab."""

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


@pytest.mark.parametrize("provider", ["gemini", "ofm", None])
def test_follow_up_pronoun_resolution_in_ui(provider):
    provider_available = provider is not None
    chat_requests = []
    server_history = {}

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
                server_history[major] = []
                route.fulfill(json={"status": "cleared"})
            elif route.request.method == "POST":
                data = json.loads(route.request.post_data)
                server_history.setdefault(major, []).append(data)
                route.fulfill(json={"status": "saved", "count": len(server_history[major])})
            else:
                route.fulfill(
                    json={
                        "account_id": "synthetic-student",
                        "major": major,
                        "messages": server_history.get(major, []),
                    }
                )
        elif path == "/hus/chat":
            req_data = json.loads(route.request.post_data)
            chat_requests.append(req_data)
            code = req_data.get("course_code")
            if code == "CME1000":
                route.fulfill(
                    json={
                        "mode": "hus_rag",
                        "reply": "### Thông tin học phần\n- **Mã học phần:** CME1000\n- **Điều kiện tiên quyết:** Không",
                        "generation": {"used": provider_available},
                        "hus_answer": {
                            "status": "answered",
                            "facts": {"course_code": "CME1000", "field": "prerequisites"},
                            "citations": [],
                        },
                    }
                )
            else:
                route.fulfill(
                    json={
                        "mode": "hus_rag",
                        "reply": "### Thông tin học phần\n- **Mã học phần:** CME1000\n- **Số tín chỉ:** 3",
                        "generation": {"used": False, "fallback_reason": "provider_error"}
                        if provider_available else None,
                        "hus_answer": {
                            "status": "answered",
                            "facts": {"course_code": "CME1000", "credits": 3},
                            "citations": [],
                        },
                    }
                )
        else:
            assert common_route(route, llm_rewrite_available=provider_available, llm_rewrite_provider=provider), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)
        page.goto("http://localhost:8000/")

        # Open lookup tab
        lookup_tab_btn = page.locator("#tab-btn-lookup")
        expect(lookup_tab_btn).to_be_visible()
        lookup_tab_btn.click()

        # Step 1: First query explicitly naming course
        question_input = page.locator("#lookup-question")
        send_btn = page.locator("#lookup-send")
        expect(question_input).to_be_visible()
        expect(page.locator("#lookup-rewrite")).to_have_count(0)

        page.locator("#lookup-form").evaluate("""form => {
            const observer = new MutationObserver(records => {
                if (form.getAttribute('aria-busy') !== 'true'
                    && !records.some(record => record.oldValue === 'true')) return;
                const button = form.querySelector('#lookup-send');
                window.lookupSendFit = {
                    text: button.textContent.trim(),
                    width: button.getBoundingClientRect().width,
                    scrollWidth: button.scrollWidth,
                    height: button.getBoundingClientRect().height,
                    scrollHeight: button.scrollHeight,
                };
                observer.disconnect();
            });
            observer.observe(form, {attributeFilter: ['aria-busy'], attributeOldValue: true});
        }""")

        question_input.fill("môn CME1000 có mấy tín chỉ")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()

        # Wait for reply
        expect(page.locator(".rag-message-assistant").last).to_contain_text("CME1000")
        fit = page.evaluate("window.lookupSendFit")
        assert fit["text"] == ""
        assert fit["scrollWidth"] <= fit["width"] and fit["scrollHeight"] <= fit["height"]
        assert len(chat_requests) == 1
        assert chat_requests[0]["allow_llm_rewrite"] is provider_available
        assert "course_code" not in chat_requests[0] or chat_requests[0]["course_code"] is None
        expect(page.locator("#lookup-status")).to_have_text("")

        # Step 2: Follow-up query using pronoun "môn đó"
        question_input.fill("môn đó có điều kiện tiên quyết không?")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()

        # Wait for second reply
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Điều kiện tiên quyết")
        assert len(chat_requests) == 2
        assert chat_requests[1]["allow_llm_rewrite"] is provider_available
        # Assert client resolved pronoun and injected course_code="CME1000"
        assert chat_requests[1].get("course_code") == "CME1000"

        question_input.fill("môn này có khó k")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        assert chat_requests[2]["question"] == "môn này có khó k"
        assert chat_requests[2]["course_code"] == "CME1000"
        assert chat_requests[2]["allow_llm_rewrite"] is provider_available

        question_input.fill("tôi có thể học môn này như thế nào")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        assert chat_requests[3]["course_code"] == "CME1000"
        assert chat_requests[3]["allow_llm_rewrite"] is provider_available

        # Step 3: Click "+ Đoạn chat mới" to clear session context
        new_chat_btn = page.locator("#lookup-new-chat")
        new_chat_btn.click()
        expect(page.locator(".rag-message")).to_have_count(1)

        # Step 4: After clearing, asking "môn đó học như thế nào?" does not carry stale course code
        question_input.fill("môn đó học như thế nào?")
        with page.expect_response(lambda r: "/hus/chat" in r.url):
            send_btn.click()

        expect(page.locator(".rag-message-assistant").last).to_be_visible()
        assert len(chat_requests) == 5
        assert chat_requests[4]["allow_llm_rewrite"] is provider_available
        assert "course_code" not in chat_requests[4] or chat_requests[4]["course_code"] is None

        browser.close()


def test_grounded_rag_recent_turns_payload_and_session_reset():
    """Verify two-turn recent_turns snapshot, persisted assistant context, F1 version/reset, and session isolation."""
    chat_requests = []
    saved_session_messages = []
    turn_index = 0

    sample = {
        "subject": "synthetic-only",
        "fetched_at": "2026-10-23T00:00:00+00:00",
        "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
        "snapshot": {"source_summary": [["Tổng tín chỉ: 6"]], "unknown_rows": [], "attempts": []},
    }

    def intercept(route):
        nonlocal turn_index
        url = route.request.url
        path = urlsplit(url).path
        if path == "/auth/session":
            route.fulfill(json=session_payload())
        elif path.startswith("/me/"):
            route.fulfill(json=sample)
        elif path == "/hus/config":
            route.fulfill(
                json={
                    "release_id": "hus-rel-2026",
                    "release_sha256": "synthetic-sha256",
                    "answer_policy": "grounded_rag",
                    "llm_rewrite_available": True,
                    "llm_rewrite_provider": "gemini",
                    "majors": [
                        {"id": "computer_science", "label": "Khoa học máy tính và thông tin", "version": "QD3568-2023"},
                        {"id": "data_science", "label": "Khoa học dữ liệu", "version": "QD3569-2023"},
                        {"id": "mathematics", "label": "Toán học", "version": "QD3565-2023"},
                        {"id": "mathematics_informatics", "label": "Toán tin", "version": "QD3567-2023"},
                    ],
                }
            )
        elif path.startswith("/hus/chat/sessions/") and path.endswith("/messages") and route.request.method == "POST":
            body = json.loads(route.request.post_data)
            saved_session_messages.append(body)
            session_id = path.removeprefix("/hus/chat/sessions/").split("/", 1)[0]
            route.fulfill(
                json={
                    "status": "saved",
                    "session_id": session_id,
                    "title": "MAT3507",
                    "count": len(saved_session_messages),
                }
            )
        elif path == "/hus/chat":
            req_data = json.loads(route.request.post_data)
            chat_requests.append(req_data)
            turn_index += 1
            if turn_index == 1:
                route.fulfill(
                    json={
                        "mode": "hus_rag",
                        "reply": "MAT3507 có 4 tín chỉ [1].",
                        "generation": {"used": True},
                        "hus_answer": {
                            "status": "answered",
                            "major": "data_science",
                            "version": "QD3569-2023",
                            "dataset": "f2",
                            "release_id": "hus-rel-2026",
                            "facts": {"course_code": "MAT3507", "credits": 4},
                            "citations": [
                                {"citation_id": "1", "metadata": {"course_code": "MAT3507", "chunk_id": "f3_1"}},
                                {"citation_id": "2", "metadata": {"course_code": "MAT3507", "chunk_id": "f2:ds:MAT3507"}},
                            ],
                        },
                    }
                )
            elif turn_index == 2:
                route.fulfill(
                    headers={"X-HUS-Reset-Course-Context": "1"},
                    json={
                        "mode": "hus_rag",
                        "reply": "Sinh viên ngành Khoa học dữ liệu có thể làm kỹ sư dữ liệu [1].",
                        "generation": {"used": True},
                        "hus_answer": {
                            "status": "answered",
                            "major": "data_science",
                            "version": "2015",
                            "dataset": "f1",
                            "release_id": "hus-rel-2026",
                            "facts": {},
                            "citations": [
                                {"citation_id": "1", "metadata": {"chunk_id": "f1:ds:careers:1"}},
                                {"citation_id": "2", "metadata": {"chunk_id": "f1:ds:careers:1"}},
                            ],
                        },
                    },
                )
            elif turn_index == 3:
                route.fulfill(json={
                    "mode": "hus_rag",
                    "reply": "Bạn đang hỏi môn nào? Hãy ghi mã hoặc tên học phần.",
                    "hus_answer": {
                        "status": "needs_clarification",
                        "major": "data_science",
                        "version": "QD3569-2023",
                        "release_id": "hus-rel-2026",
                        "facts": {},
                        "citations": [],
                    },
                })
            else:
                route.fulfill(
                    json={
                        "mode": "hus_rag",
                        "reply": "Đã ghi nhận câu hỏi tiếp theo.",
                        "generation": {"used": True},
                        "hus_answer": {
                            "status": "answered",
                            "major": "data_science",
                            "version": "QD3569-2023",
                            "dataset": "f1",
                            "release_id": "hus-rel-2026",
                            "facts": {},
                            "citations": [],
                        },
                    }
                )
        else:
            assert common_route(route, llm_rewrite_available=True, llm_rewrite_provider="gemini"), url

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", intercept)
        page.goto("http://localhost:8000/")

        page.locator("#tab-btn-lookup").click()
        question_input = page.locator("#lookup-question")
        send_btn = page.locator("#lookup-send")
        expect(question_input).to_be_visible()

        # Turn 1: F2 course query -> no recent_turns
        question_input.fill("MAT3507 có mấy tín chỉ?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_contain_text("MAT3507")
        assert "recent_turns" not in chat_requests[0]

        # Turn 2: F1 career query (triggers X-HUS-Reset-Course-Context)
        question_input.fill("Ngành này ra trường làm gì?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_contain_text("kỹ sư dữ liệu")
        assert len(chat_requests[1]["recent_turns"]) == 1
        assert chat_requests[1]["recent_turns"][0]["question"] == "MAT3507 có mấy tín chỉ?"
        assert chat_requests[1]["recent_turns"][0]["context"] == {
            "major": "data_science",
            "version": "QD3569-2023",
            "release_id": "hus-rel-2026",
            "dataset": "f2",
            "course_code": "MAT3507",
            "evidence_ids": ["f2:ds:MAT3507"],
        }
        assert chat_requests[1]["course_context"]["course_code"] == "MAT3507"

        # Turn 3: Two-turn chronological snapshot, F1 stored with selected curriculum version, no stale course_context
        question_input.fill("Môn này có bao nhiêu tín chỉ?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        expect(page.locator(".rag-message-assistant").last).to_contain_text("Hãy ghi mã hoặc tên học phần")
        assert len(chat_requests[2]["recent_turns"]) == 2
        assert [t["question"] for t in chat_requests[2]["recent_turns"]] == [
            "MAT3507 có mấy tín chỉ?",
            "Ngành này ra trường làm gì?",
        ]
        assert chat_requests[2]["recent_turns"][1]["context"] == {
            "major": "data_science",
            "version": "QD3569-2023",
            "release_id": "hus-rel-2026",
            "dataset": "f1",
            "course_code": None,
            "evidence_ids": ["f1:ds:careers:1"],
        }
        assert "course_context" not in chat_requests[2]

        # Verify persisted session messages: user omits context, assistant includes context
        user_saved = [m for m in saved_session_messages if m["role"] == "user"]
        assistant_saved = [m for m in saved_session_messages if m["role"] == "assistant"]
        assert user_saved and all("context" not in m for m in user_saved)
        assert len(assistant_saved) >= 2
        assert assistant_saved[0]["context"]["course_code"] == "MAT3507"
        assert assistant_saved[1]["context"]["version"] == "QD3569-2023"
        assert assistant_saved[1]["context"]["course_code"] is None

        # Turn 4: New chat resets session -> no recent_turns, no course_context
        page.locator("#lookup-new-chat").click()
        expect(page.locator(".rag-message")).to_have_count(1)
        question_input.fill("Môn đó học kỳ mấy?")
        with page.expect_response(lambda r: urlsplit(r.url).path == "/hus/chat"):
            send_btn.click()
        assert "recent_turns" not in chat_requests[3]
        assert "course_context" not in chat_requests[3]

        browser.close()
