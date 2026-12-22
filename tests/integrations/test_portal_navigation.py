"""A portal iframe can navigate without being detached; never keep partial reads."""

import sys
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from app.integrations.daotao.client import (
    LOGIN_REJECTION_GRACE_SECONDS,
    LOGIN_URL,
    PROFILE_URL,
    STUDENT_TRANSCRIPT_MENU,
    DaotaoClient,
)
from app.integrations.daotao.snapshot import PortalFailure


@pytest.fixture
def browser_errors(monkeypatch):
    class BrowserError(Exception):
        pass

    class BrowserTimeout(BrowserError):
        pass

    monkeypatch.setitem(sys.modules, 'playwright.sync_api', SimpleNamespace(
        Error=BrowserError, TimeoutError=BrowserTimeout))
    monkeypatch.setattr('app.integrations.daotao.client.sleep', lambda _: None)
    return BrowserError, BrowserTimeout


@pytest.mark.parametrize('message', [
    'Execution context was destroyed, most likely because of a navigation',
    'Frame was detached',
    'Cannot find context with specified id',
])
def test_profile_restarts_whole_read_when_frame_navigates(browser_errors, message):
    error, _ = browser_errors
    calls = []

    class Frame:
        def __init__(self, index):
            self.index = index

        def is_detached(self):
            return False

        def locator(self, selector):
            assert selector == 'body'
            return self

        def evaluate(self, script, labels, **kwargs):
            calls.append(self.index)
            if calls == [0, 1]:
                raise error(message)
            return ['Họ và tên\tOld document' if calls == [0]
                    else 'Họ và tên\tCurrent document']

    page = SimpleNamespace(frames=[Frame(0), Frame(1)], is_closed=lambda: False)
    client = object.__new__(DaotaoClient)
    client.context = SimpleNamespace(pages=[page])
    texts = client._profile_cell_texts()
    assert calls == [0, 1, 0, 1]
    assert texts == ['Họ và tên\tCurrent document'] * 2
    assert 'Họ và tên\tOld document' not in texts


def test_profile_does_not_hide_other_browser_errors(browser_errors):
    error, _ = browser_errors

    def fail(*args, **kwargs):
        raise error('net::ERR_CONNECTION_REFUSED')

    frame = SimpleNamespace(locator=lambda _: SimpleNamespace(evaluate=fail),
                            is_detached=lambda: False)
    client = object.__new__(DaotaoClient)
    client.context = SimpleNamespace(pages=[SimpleNamespace(
        frames=[frame], is_closed=lambda: False)])
    with pytest.raises(error, match='ERR_CONNECTION_REFUSED'):
        client._profile_cell_texts()


def test_continuous_navigation_has_a_bounded_timeout(browser_errors, monkeypatch):
    error, timeout = browser_errors
    ticks = iter([0, 0, 1])
    monkeypatch.setattr('app.integrations.daotao.client.monotonic', lambda: next(ticks))

    def fail(*args, **kwargs):
        raise error('Execution context was destroyed: private-provider-content')

    client = object.__new__(DaotaoClient)
    client.context = SimpleNamespace(pages=[SimpleNamespace(frames=[SimpleNamespace(
        locator=lambda _: SimpleNamespace(evaluate=fail))])])
    with pytest.raises(timeout, match='did not finish navigating') as captured:
        client._profile_cell_texts(timeout_ms=500)
    assert 'private-provider-content' not in str(captured.value)


class FakePortal:
    """Synthetic login page on a fake clock; events are (seconds after POST, action)."""

    def __init__(self, error, timeout, events=()):
        self.error, self.timeout = error, timeout
        self.events = sorted(events, key=lambda event: event[0])
        self.now = 0.0
        self.submitted_at = None
        self.form = True
        self.menu = self.captcha = self.interrupt = False
        self.handlers = {}
        self.main = SimpleNamespace(parent_frame=None, is_detached=lambda: False,
                                    locator=self.locator)
        self.child = SimpleNamespace(parent_frame=self.main, is_detached=lambda: False,
                                     locator=self.locator)
        self.page = SimpleNamespace(
            frames=[self.main], is_closed=lambda: False, on=self.on, locator=self.locator,
            goto=lambda *args, **kwargs: None, expect_response=self.expect_response,
            wait_for_load_state=lambda *args, **kwargs: None)
        self.pages = [self.page]

    def on(self, name, handler):
        self.handlers.setdefault(name, []).append(handler)

    def emit(self, name, value):
        for handler in self.handlers.get(name, []):
            handler(value)

    def new_page(self):
        return self.page

    def cookies(self, url):
        return []

    def navigate(self, url=LOGIN_URL, form=True, menu=False):
        self.page.url, self.form, self.menu = url, form, menu
        self.emit("framenavigated", self.main)

    def sleep(self, seconds):
        self.now += seconds
        while self.events and self.now - self.submitted_at >= self.events[0][0]:
            self.events.pop(0)[1](self)

    def expect_response(self, predicate, timeout):
        portal = self

        class Accepted:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                portal.submitted_at = portal.now
                request = SimpleNamespace(method="POST", post_data=urlencode({"user": "synthetic"}))
                self.value = SimpleNamespace(url=LOGIN_URL, status=200, request=request)
                assert predicate(self.value)
                portal.sleep(0)

        return Accepted()

    def locator(self, selector):
        def visible():
            if selector == "#frmLogin":
                if self.interrupt:
                    self.interrupt = False
                    raise self.error("Execution context was destroyed")
                return self.form
            return self.menu if selector == STUDENT_TRANSCRIPT_MENU else self.captcha

        def wait_for(state, timeout):
            assert state == "hidden"
            if self.form:
                raise self.timeout("form still visible")

        node = SimpleNamespace(is_visible=visible)
        return SimpleNamespace(
            is_visible=visible, all=lambda: [node], wait_for=wait_for,
            evaluate=lambda script: {"action": LOGIN_URL, "method": "post"},
            get_attribute=lambda name: "user", fill=lambda value: None,
            locator=lambda child: SimpleNamespace(click=lambda timeout: None))


@pytest.fixture
def attempt_login(browser_errors, monkeypatch):
    def attempt(*events):
        portal = FakePortal(*browser_errors, events)
        portal.page.url = LOGIN_URL
        monkeypatch.setattr('app.integrations.daotao.client.monotonic', lambda: portal.now)
        monkeypatch.setattr('app.integrations.daotao.client.sleep', portal.sleep)
        try:
            result = DaotaoClient(portal).login("synthetic", "synthetic-password")
        except (PortalFailure, browser_errors[1]) as exc:
            result = exc
        return result, portal.now - portal.submitted_at

    return attempt


def rerender(portal):
    portal.navigate()


def workspace(portal):
    portal.navigate(PROFILE_URL, form=False, menu=True)


def test_settled_login_form_is_rejected_soon_after_the_grace_period(attempt_login):
    result, elapsed = attempt_login((0, rerender))
    assert isinstance(result, PortalFailure) and str(result) == "identity_unverified"
    assert LOGIN_REJECTION_GRACE_SECONDS <= elapsed < LOGIN_REJECTION_GRACE_SECONDS + 1


def test_slow_valid_login_survives_a_lingering_form(attempt_login):
    def hide_form(portal):
        portal.form = False

    def show_menu(portal):
        portal.menu = True

    result, elapsed = attempt_login(
        (0, rerender), (LOGIN_REJECTION_GRACE_SECONDS - 1, hide_form), (30, show_menu))
    assert result == "synthetic" and elapsed >= 30


def test_submitted_document_still_on_screen_is_not_a_rejection(attempt_login):
    result, elapsed = attempt_login((30, workspace))
    assert result == "synthetic" and elapsed >= 30


def test_pending_workspace_request_blocks_early_rejection(attempt_login):
    class Request:
        resource_type = "document"

    request = Request()
    result, elapsed = attempt_login(
        (0, rerender), (1, lambda portal: portal.emit("request", request)), (30, workspace))
    assert result == "synthetic" and elapsed >= 30


@pytest.mark.parametrize("kind", ["main", "child", "destroyed_context"])
def test_navigation_restarts_the_grace_period(attempt_login, kind):
    def interrupt(portal):
        if kind == "main":
            rerender(portal)
        elif kind == "child":
            portal.emit("framenavigated", portal.child)
        else:
            portal.interrupt = True

    at = LOGIN_REJECTION_GRACE_SECONDS - 1
    result, _ = attempt_login((0, rerender), (at, interrupt), (at + 3, workspace))
    assert result == "synthetic"
    result, elapsed = attempt_login((0, rerender), (at, interrupt))
    assert str(result) == "identity_unverified"
    assert at + LOGIN_REJECTION_GRACE_SECONDS <= elapsed < at + LOGIN_REJECTION_GRACE_SECONDS + 1


@pytest.mark.parametrize("at", [0, LOGIN_REJECTION_GRACE_SECONDS - 0.5])
def test_captcha_wins_over_rejection(attempt_login, at):
    def challenge(portal):
        portal.captcha = True

    result, _ = attempt_login((0, rerender), (at, challenge))
    assert str(result) == "interaction_required"


def test_final_timeout_is_unchanged(browser_errors, attempt_login):
    result, elapsed = attempt_login((0, lambda portal: portal.navigate(form=False)))
    assert isinstance(result, browser_errors[1]) and elapsed >= 45
    result, elapsed = attempt_login()  # Never settled: the old timeout fallback decides.
    assert str(result) == "identity_unverified" and elapsed >= 45
