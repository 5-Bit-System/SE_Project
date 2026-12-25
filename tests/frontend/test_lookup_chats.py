"""Delete one saved chat, and which chat Lookup opens after a sign-in or a reload."""

from __future__ import annotations

import json
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.presentation_fixture import common_route
from tests.frontend.test_lookup_persistence import _launch_browser

pytestmark = pytest.mark.ui

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
THIRD = "33333333-3333-4333-8333-333333333333"


class Server:
    """Chats of one account. The id None is the legacy default thread of a programme."""

    def __init__(self, chats):
        self.chats = {"data_science": dict(chats)}
        self.sign_in = "aaaaaaaa-0000-4000-8000-000000000001"
        self.signed_in = True
        self.deletes = []
        self.delete_status = 200
        self.hold = None  # a list collects DELETE routes instead of answering them

    def route(self, route):
        request = route.request
        url = urlsplit(request.url)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        chats = self.chats.setdefault(query.get("major", "data_science"), {})
        conversation = query.get("conversation_id")
        if url.path == "/auth/session":
            payload = session_payload(self.signed_in)
            if self.signed_in:
                payload["account"]["session_id"] = self.sign_in
            route.fulfill(json=payload)
        elif url.path == "/hus/chat/sessions":
            route.fulfill(json=[{"id": key, "title": value} for key, value in chats.items()])
        elif url.path == "/hus/chat/history" and request.method == "DELETE":
            self.deletes.append((query, request.headers.get("x-csrf-token")))
            if self.hold is not None:
                self.hold.append(route)
            elif self.delete_status != 200:
                route.fulfill(status=self.delete_status, json={"detail": "synthetic"})
            else:
                chats.pop(conversation, None)
                route.fulfill(json={"status": "cleared"})
        elif url.path == "/hus/chat/history":
            title = chats.get(conversation)
            route.fulfill(json={"messages": [{"role": "user", "reply": f"{title} [{conversation}]"}] if title else []})
        elif url.path == "/hus/chat":
            body = json.loads(request.post_data)
            self.chats.setdefault(body["major"], {})[conversation] = body["question"]
            route.fulfill(json={"mode": "basic_chat", "reply": "Đã trả lời."})
        elif url.path.startswith("/me/") and url.path not in {"/me/sessions", "/me/semester-plans"}:
            route.fulfill(json={})
        else:
            assert common_route(route), request.url


@contextmanager
def lookup(server, width=1280, init_script=None):
    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": width, "height": 800}, reduced_motion="reduce",
                                has_touch=width < 500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        if init_script:
            page.add_init_script(init_script)
        page.route("**/*", server.route)
        page.goto("http://127.0.0.1:8000/#lookup", wait_until="domcontentloaded")
        ready(page)
        yield page
        assert errors == []
        browser.close()


def ready(page):
    expect(page.locator("#lookup-question")).to_be_enabled()


def reload(page):
    page.reload(wait_until="domcontentloaded")
    page.locator("#tab-btn-lookup").click()
    ready(page)


def open_history(page):
    page.locator("#lookup-history-toggle").click()
    expect(page.locator("#lookup-history")).to_be_visible()


def open_chat(page, index):
    open_history(page)
    page.locator(".lookup-session-select").nth(index).click()
    ready(page)
    if page.locator("#lookup-history").is_visible():
        page.locator("#lookup-history-close").click()


def expect_blank(page):
    expect(page.locator(".rag-message")).to_have_count(1)
    expect(page.locator(".rag-message-assistant")).to_contain_text("Chào bạn!")


def shown(page):
    return page.locator(".rag-message-user")


@pytest.mark.parametrize("width", [1280, 390])
def test_delete_asks_in_the_row_and_removes_exactly_that_chat(width):
    server = Server({FIRST: "alo", SECOND: "alo", THIRD: "alo"})
    with lookup(server, width) as page:
        open_history(page)
        rows = page.locator(".lookup-session-item")
        cross = rows.nth(1).get_by_role("button", name="Xóa đoạn chat: alo")
        expect(cross).to_be_visible()
        if width < 500:
            box = cross.bounding_box()
            assert box["width"] >= 40 and box["height"] >= 40

        cross.click()
        expect(rows.nth(1)).to_contain_text("Xóa đoạn chat này?")
        expect(rows.nth(1).get_by_role("button", name="Giữ lại")).to_be_focused()
        expect_blank(page)  # asking does not open the chat
        page.keyboard.press("Escape")
        expect(page.locator("#lookup-history")).to_be_visible()
        expect(cross).to_be_focused()
        cross.press("Enter")
        rows.nth(1).get_by_role("button", name="Giữ lại").click()
        expect(cross).to_be_focused()
        assert server.deletes == []

        cross.click()
        rows.nth(1).get_by_role("button", name="Xóa", exact=True).click()
        expect(rows).to_have_count(2)
        expect(page.locator("#lookup-history-count")).to_have_text("2")
        expect(page.locator("#lookup-history-status")).to_have_text("2 đoạn chat")
        expect(page.locator(".lookup-session-select").nth(1)).to_be_focused()
        assert server.deletes == [({"major": "data_science", "conversation_id": SECOND}, "synthetic-browser-csrf")]
        assert list(server.chats["data_science"]) == [FIRST, THIRD]
        reload(page)
        expect(page.locator("#lookup-history-count")).to_have_text("2")


def test_failed_delete_keeps_the_row_and_can_be_retried():
    server = Server({FIRST: "Một"})
    server.delete_status = 500
    with lookup(server) as page:
        open_history(page)
        page.get_by_role("button", name="Xóa đoạn chat: Một").click()
        page.get_by_role("button", name="Xóa", exact=True).click()
        expect(page.get_by_role("alert")).to_have_text("Không xóa được đoạn chat. Bạn thử lại sau.")
        expect(page.locator(".lookup-session-item")).to_have_count(1)
        expect(page.locator("#lookup-history-count")).to_have_text("1")
        server.delete_status = 200
        page.get_by_role("button", name="Xóa", exact=True).click()
        expect(page.locator(".lookup-session-item")).to_have_count(0)
        expect(page.locator("#lookup-history-count")).to_be_hidden()
        expect(page.locator("#lookup-history-new")).to_be_focused()


def test_only_the_legacy_row_is_deleted_without_a_conversation_id():
    server = Server({FIRST: "Mới", None: "Đời cũ"})
    with lookup(server) as page:
        open_history(page)
        page.get_by_role("button", name="Xóa đoạn chat: Đời cũ").click()
        page.get_by_role("button", name="Xóa", exact=True).click()
        expect(page.locator(".lookup-session-item")).to_have_count(1)
        assert server.deletes[0][0] == {"major": "data_science"}
        page.get_by_role("button", name="Xóa đoạn chat: Mới").click()
        page.get_by_role("button", name="Xóa", exact=True).click()
        expect(page.locator(".lookup-session-item")).to_have_count(0)
        assert server.deletes[1][0] == {"major": "data_science", "conversation_id": FIRST}


def test_deleting_the_open_chat_opens_a_blank_one_and_sends_once():
    server = Server({FIRST: "Đang mở", SECOND: "Còn lại"})
    with lookup(server) as page:
        open_chat(page, 0)
        expect(shown(page)).to_contain_text(FIRST)
        open_history(page)
        page.get_by_role("button", name="Xóa đoạn chat: Đang mở").click()
        server.hold = []
        page.locator("#lookup-question").fill("Câu đang gõ")
        remove = page.get_by_role("button", name="Xóa", exact=True)
        remove.click()
        expect(page.locator(".lookup-session-confirm")).to_contain_text("Đang xóa…")
        remove.click(force=True)  # a second press must not send a second request
        expect(page.locator("#lookup-question")).to_be_disabled()
        assert len(server.deletes) == 1
        server.chats["data_science"].pop(FIRST)
        server.hold.pop().fulfill(json={"status": "cleared"})
        expect(page.locator(".lookup-session-item")).to_have_count(1)
        expect_blank(page)
        ready(page)
        expect(page.locator(".lookup-session-select")).to_be_focused()
        reload(page)
        expect_blank(page)


def test_new_sign_in_is_blank_and_reload_keeps_the_open_chat():
    server = Server({FIRST: "Cũ nhất", SECOND: "Cũ nhì"})
    with lookup(server) as page:
        expect_blank(page)  # first visit
        reload(page)
        expect_blank(page)
        expect(page.locator("#lookup-history-count")).to_have_text("2")  # no empty entry

        open_chat(page, 1)
        reload(page)
        expect(shown(page)).to_contain_text(SECOND)
        saved = page.evaluate("sessionStorage.getItem('hus-lookup-open-chat')")
        assert json.loads(saved) == {"signIn": server.sign_in, "chats": {"data_science": SECOND}}

        # Each programme keeps its own open chat within the sign-in.
        page.locator("#lookup-major").select_option("mathematics")
        ready(page)
        expect_blank(page)
        page.locator("#lookup-major").select_option("data_science")
        expect(shown(page)).to_contain_text(SECOND)

        server.chats["data_science"].pop(SECOND)  # deleted in another tab
        reload(page)
        expect_blank(page)

        open_chat(page, 0)
        server.sign_in = "aaaaaaaa-0000-4000-8000-000000000002"
        reload(page)
        expect_blank(page)
        expect(page.locator("#lookup-history-count")).to_have_text("1")


def test_signing_in_again_without_reload_opens_a_blank_chat():
    server = Server({FIRST: "Cũ"})
    with lookup(server) as page:
        open_chat(page, 0)
        expect(shown(page)).to_contain_text(FIRST)
        server.signed_in = False
        page.evaluate("window.systemAuth.refresh()")
        expect(page.locator("body")).to_have_attribute("data-auth-state", "auth")
        assert page.evaluate("sessionStorage.getItem('hus-lookup-open-chat')") is None
        server.signed_in = True
        server.sign_in = "aaaaaaaa-0000-4000-8000-000000000002"
        page.evaluate("window.systemAuth.refresh()")
        ready(page)
        expect_blank(page)
        expect(page.locator("#lookup-history-count")).to_have_text("1")


def test_another_sign_in_seen_by_the_open_page_opens_a_blank_chat():
    server = Server({FIRST: "Cũ"})
    with lookup(server) as page:
        open_chat(page, 0)
        page.evaluate("window.systemAuth.refresh()")  # same sign-in: nothing changes
        expect(shown(page)).to_contain_text(FIRST)
        server.sign_in = "aaaaaaaa-0000-4000-8000-000000000002"
        page.evaluate("window.systemAuth.refresh()")
        expect_blank(page)


def test_blocked_storage_starts_blank():
    server = Server({FIRST: "Cũ"})
    blocked = "Object.defineProperty(window, 'sessionStorage', {get() { throw new Error('blocked'); }})"
    with lookup(server, init_script=blocked) as page:
        expect_blank(page)
        open_chat(page, 0)
        reload(page)
        expect_blank(page)


def test_delete_texts_in_english():
    server = Server({FIRST: "alo"})
    with lookup(server) as page:
        page.evaluate("window.workspaceI18n.setLanguage('en')")
        open_history(page)
        page.get_by_role("button", name="Delete chat: alo").click()
        expect(page.locator(".lookup-session-confirm")).to_contain_text("Delete this chat?")
        expect(page.get_by_role("button", name="Keep", exact=True)).to_be_focused()
        expect(page.get_by_role("button", name="Delete", exact=True)).to_be_visible()
