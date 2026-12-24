"""Where the Lookup page stops scrolling after an answer, and how it names an official source."""

import json
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.frontend.presentation_fixture import common_route

pytestmark = pytest.mark.ui

NOTICE = 'Mình chưa có đề cương chi tiết riêng của ngành này.'
LONG_REPLY = '\n\n'.join([NOTICE, *(f'Đoạn nội dung số {n} của đề cương.' for n in range(60))])
CITATION = {'citation_id': '1', 'label': 'Đề cương học phần', 'evidence_kind': 'web',
            'review_status': 'official_document'}


@pytest.fixture(params=[1440, 390])
def lookup(request, browser_app):
    """The real Lookup page over synthetic routes; the test sets the next reply."""
    browser, _ = browser_app
    page = browser.new_page(viewport={'width': request.param, 'height': 900}, reduced_motion='reduce')
    answer = {}
    history = []

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == '/hus/chat':
            route.fulfill(json=answer['value'])
        elif path == '/hus/chat/history':
            route.fulfill(json={'messages': history})
        elif path == '/hus/chat/sessions':
            route.fulfill(json=[{'id': 'f753d267-e923-4e84-ba20-fdcfc71220f1', 'title': 'Đoạn chat cũ'}]
                          if history else [])
        elif path.startswith('/me/') and path not in ('/me/sessions', '/me/2fa/status', '/me/semester-plans'):
            route.fulfill(json={})
        else:
            assert common_route(route), route.request.url

    page.route('**/*', intercept)

    def open_page():
        page.goto('http://127.0.0.1:8000/#lookup', wait_until='networkidle')
        expect(page.locator('#lookup-send')).to_be_visible()

    def send(reply, citations=()):
        answer['value'] = {'mode': 'hus_rag', 'reply': reply,
                           'hus_answer': {'status': 'answered', 'citations': list(citations)}}
        page.locator('#lookup-question').fill('Môn này học gì?')
        with page.expect_response(lambda r: urlsplit(r.url).path == '/hus/chat'):
            page.locator('#lookup-send').click()
        expect(page.locator('.rag-message-assistant').last).to_contain_text(reply.split('\n')[0])

    yield page, open_page, send, history
    page.close()


def positions(page):
    """Pixels relative to the top of the message list."""
    return json.loads(page.evaluate("""() => {
        const list = document.querySelector('#lookup-messages');
        const top = list.getBoundingClientRect().top;
        const answer = [...list.querySelectorAll('.rag-message-assistant')].at(-1).getBoundingClientRect();
        const question = [...list.querySelectorAll('.rag-message-user')].at(-1).getBoundingClientRect();
        return JSON.stringify({view: list.clientHeight, height: answer.height, answerTop: answer.top - top,
            questionBottom: question.bottom - top,
            fromBottom: list.scrollHeight - list.clientHeight - list.scrollTop, pageY: window.scrollY});
    }"""))


def test_tall_answer_starts_at_the_top_of_the_list(lookup):
    page, open_page, send, _ = lookup
    open_page()
    page_y = page.evaluate('window.scrollY')
    send(LONG_REPLY, [CITATION])
    at = positions(page)
    assert at['height'] > at['view']
    assert 0 <= at['answerTop'] <= 57, at
    assert at['questionBottom'] > 0, at
    assert at['fromBottom'] > 1 and at['pageY'] == page_y, at


def test_short_answer_stays_at_the_bottom(lookup):
    page, open_page, send, _ = lookup
    open_page()
    send(LONG_REPLY)
    send('Môn này có 3 tín chỉ.')
    at = positions(page)
    assert at['height'] < at['view']
    assert at['fromBottom'] <= 1 and at['answerTop'] >= 0, at


def test_opening_an_old_conversation_stays_at_the_bottom(lookup):
    page, open_page, _, history = lookup
    history.extend([{'role': 'user', 'reply': 'Môn này học gì?'},
                    {'role': 'assistant', 'reply': LONG_REPLY, 'citations': []}])
    open_page()
    expect(page.locator('.rag-message-assistant')).to_contain_text(NOTICE)
    at = positions(page)
    assert at['height'] > at['view']
    assert at['fromBottom'] <= 1 and at['answerTop'] < 0, at


def test_official_document_source_has_a_vietnamese_label(lookup):
    page, open_page, send, _ = lookup
    open_page()
    send('Môn này có 3 tín chỉ.', [CITATION])
    card = page.locator('.rag-citation')
    expect(card).to_contain_text('Trạng thái nguồn: tài liệu chính thức của Khoa')
    expect(card).not_to_contain_text('official_document')
