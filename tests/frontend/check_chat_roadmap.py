"""The two-column chat and the estimate of later terms, against intercepted, invented data.

Run: python -B -m tests.frontend.check_chat_roadmap [desktop|phone] [scenario ...]
"""

import re
import sys

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect

from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.recommendation_chat_fixture import (
    CHIP_ADD,
    CHIP_WHY,
    NAMES,
    RETRY,
    Server,
    run,
    wait_until,
)

LATER = ['2027-1', '2027-2']  # after the next term, 2026-2
UNKNOWN_OFFERING = 'chưa biết kỳ nào trường mở môn nào'
PROMISED_TERMS = re.compile(r'còn (khoảng )?\d+ kỳ', re.I)


def wide(chat):
    return chat.size == 'desktop'


def road(chat):
    return chat.t('roadmap')


def term(chat, key):
    return chat.planner.locator(f'[data-t="roadmap-term"][data-v="{key}"]')


def term_keys(chat):
    return chat.t('roadmap-term').evaluate_all('nodes => nodes.map(node => node.dataset.v)')


def is_open(details):
    return details.evaluate('node => node.open')


def open_terms(chat):
    return chat.t('roadmap-term').evaluate_all('nodes => nodes.filter(n => n.open).map(n => n.dataset.v)')


def open_road(chat):
    expect(road(chat)).to_have_count(1)
    if not is_open(road(chat)):
        road(chat).locator(':scope > summary').click()
    assert is_open(road(chat))


def words(locator):
    """All text, also of closed blocks, with plain spaces."""
    return ' '.join(locator.evaluate("""node => {
        const parts = [], walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        while (walk.nextNode()) parts.push(walk.currentNode.textContent);
        return parts.join(' ');
    }""").split())


def messages(chat):
    """The conversation without the two blocks that move between the columns."""
    return ' '.join(chat.log.evaluate("""node => {
        const copy = node.cloneNode(true);
        copy.querySelectorAll('[data-t="list"], [data-t="roadmap"]').forEach(block => block.remove());
        return copy.textContent;
    }""").split())


def started(open_chat, server=None, **options):
    server = server or Server()
    chat = open_chat(server, **options)
    chat.begin()
    return server, chat


def expected_later(server):
    return server.roadmap(server.roads[-1])['terms'][1:]


def answer(server, route):
    route.fulfill(json=server.roadmap(route.request.post_data_json))


def note_under_lead(chat):
    under = road(chat).locator('.rc-road-lead').evaluate(
        "node => node.nextElementSibling?.className || ''")
    assert 'rc-road-note' in under, f'after the lead line comes {under!r}, not the estimate note'


def shows_answer(chat, server):
    """Every later term of the server's answer to the last request, and nothing else."""
    later = expected_later(server)
    keys = [f'{item["year"]}-{item["semester"]}' for item in later]
    wait_until(chat.page, lambda: term_keys(chat) == keys, f'terms {keys} (shown: {term_keys(chat)})')
    for key, item in zip(keys, later):
        text = words(term(chat, key))
        assert f'Học kỳ {item["semester"]}, {item["year"]}–{item["year"] + 1}' in text, text
        assert f'{len(item["courses"])} môn · {item["credits"]} tín chỉ' in text, text
        rows = term(chat, key).locator('li')
        expect(rows).to_have_count(len(item['courses']))
        for index, course in enumerate(item['courses']):
            line = words(rows.nth(index))
            assert course['name'] in line and f'{course["credits"]} tín chỉ' in line, (key, course['code'], line)


# ---------- where the list and the roadmap are ----------

def placement(open_chat):
    server, chat = started(open_chat)
    expect(chat.t('list')).to_have_count(1)
    expect(road(chat)).to_have_count(1)
    expect(chat.planner.locator('[data-t="save"]:visible')).to_have_count(1)
    expect(chat.t('roadmap-term')).to_have_count(len(LATER))
    assert open_terms(chat) == [], 'every term starts closed'
    side = chat.t('side')
    if wide(chat):
        expect(side).to_be_visible()
        expect(side.locator('[data-t="list"]')).to_have_count(1)
        expect(side.locator('[data-t="roadmap"]')).to_have_count(1)
        expect(chat.log.locator('[data-t="list"], [data-t="roadmap"]')).to_have_count(0)
        assert is_open(road(chat)), 'the roadmap is shown open in the side column'
    else:
        expect(chat.planner.locator('[data-t="side"]:visible')).to_have_count(0)
        expect(chat.log.locator('[data-t="list"]')).to_have_count(1)
        expect(chat.log.locator('[data-t="roadmap"]')).to_have_count(1)
        assert not is_open(road(chat)), 'the roadmap starts collapsed'
        expect(term(chat, LATER[0])).not_to_be_visible()


def resize_keeps_everything(open_chat):
    server, chat = started(open_chat, size='desktop')
    codes, said = chat.codes(), messages(chat)
    opened, closed = term(chat, LATER[1]), term(chat, LATER[0])
    expect(opened).to_have_count(1)
    assert open_terms(chat) == [], open_terms(chat)
    opened.locator(':scope > summary').click()
    assert is_open(opened)

    chat.page.set_viewport_size({'width': 1000, 'height': 800})
    wait_until(chat.page, lambda: chat.log.locator('[data-t="list"]').count() == 1, 'the list in the conversation')
    expect(chat.log.locator('[data-t="roadmap"]')).to_have_count(1)
    expect(chat.planner.locator('[data-t="side"]:visible')).to_have_count(0)
    expect(chat.t('list')).to_have_count(1)
    expect(chat.planner.locator('[data-t="save"]:visible')).to_have_count(1)
    assert chat.codes() == codes and messages(chat) == said, (chat.codes(), messages(chat), said)
    open_road(chat)
    assert is_open(opened), 'the term the student opened stays open when narrowed'
    assert not is_open(closed)

    chat.page.set_viewport_size({'width': 1440, 'height': 900})
    wait_until(chat.page, lambda: chat.t('side').locator('[data-t="list"]').count() == 1, 'the list in the side')
    expect(chat.t('side')).to_be_visible()
    expect(chat.t('side').locator('[data-t="roadmap"]')).to_have_count(1)
    expect(chat.t('list')).to_have_count(1)
    expect(chat.planner.locator('[data-t="save"]:visible')).to_have_count(1)
    assert chat.codes() == codes and messages(chat) == said, (chat.codes(), messages(chat), said)
    assert is_open(opened), 'the term the student opened stays open when widened again'
    assert not is_open(closed)
    assert len(server.roads) == 1, 'moving the blocks asks nothing again'


# ---------- the request ----------

def request_body(server, chat):
    body = server.roads[-1]
    assert sorted(body['course_codes']) == sorted(chat.codes()), (body['course_codes'], chat.codes())
    assert (body['academic_year_start'], body['semester']) == (2026, 2), body
    extra = [key for key in body if re.search('pinned|excluded|improvement', key)
             or key in ('variants', 'primary_variant')]
    assert not extra, extra
    return body


def request_carries_the_list(open_chat):
    server, chat = started(open_chat)
    assert request_body(server, chat)['later_credits'] == 16
    chat.drop('J900')  # excluded from now on
    chat.say('thêm pháp luật')  # pinned from now on
    assert 'J900' not in chat.codes() and 'M120' in chat.codes(), chat.codes()
    assert server.state()['removed'] and server.state()['own'], server.state()
    request_body(server, chat)
    chat.say('18 tín chỉ')
    assert request_body(server, chat)['later_credits'] == 18


def request_of_a_light_term(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('light')
    chat.expect_question('topics')
    chat.skip()
    chat.expect_question('orientation')
    chat.skip()
    body = request_body(server, chat)
    assert body['later_credits'] == 16 and body['max_credits'] == 14, body


# ---------- the content ----------

def later_terms_shown(open_chat):
    server, chat = started(open_chat)
    open_road(chat)
    assert term_keys(chat) == LATER, term_keys(chat)  # not the next term
    assert open_terms(chat) == [], open_terms(chat)
    shows_answer(chat, server)
    text = words(road(chat))
    assert re.search('dự kiến|ước tính', text, re.I), text
    assert UNKNOWN_OFFERING in text, text
    note_under_lead(chat)
    first = term(chat, LATER[0])
    expect(first.locator('li').first).not_to_be_visible()
    first.locator(':scope > summary').click()
    expect(first.locator('li').first).to_be_visible()


def recalculated_only_after_a_change(open_chat):
    server, chat = started(open_chat)
    assert len(server.roads) == 1, len(server.roads)
    chat.chip(CHIP_WHY)
    chat.say('vì sao tối ưu hóa')
    assert len(server.roads) == 1, 'asking why changes nothing'
    chat.drop('J900')
    assert len(server.roads) == 2, len(server.roads)
    assert 'J900' not in request_body(server, chat)['course_codes']
    shows_answer(chat, server)
    before = chat.codes()
    chat.swap('H700')
    chat.choose(chat.options()[0])
    assert 'H700' not in chat.codes() and chat.codes() != before, chat.codes()
    assert len(server.roads) == 3, len(server.roads)
    assert 'H700' not in request_body(server, chat)['course_codes']
    shows_answer(chat, server)


def usable_while_calculating(open_chat):
    server, chat = started(open_chat)
    server.road_mode = 'hold'
    chat.drop('J900')
    wait_until(chat.page, lambda: len(server.held_roads) == 1, 'the roadmap request')
    open_road(chat)
    expect(road(chat)).to_contain_text(re.compile('đang tính', re.I))
    expect(chat.t('roadmap-term')).to_have_count(0)
    before = chat.text()
    chat.say('vì sao tối ưu hóa')
    reply = chat.new_text(before).replace('vì sao tối ưu hóa', '')
    assert NAMES['H700'] in reply, reply
    expect(chat.composer).to_be_enabled()
    assert len(server.held_roads) == 1, 'asking why does not ask for the roadmap again'
    answer(server, server.held_roads.pop())
    chat.settle()
    shows_answer(chat, server)


def late_answer_is_ignored(open_chat):
    server = Server()
    server.road_mode = 'hold'
    server, chat = started(open_chat, server)
    wait_until(chat.page, lambda: len(server.held_roads) == 1, 'the first roadmap request')
    chat.drop('J900')
    wait_until(chat.page, lambda: len(server.held_roads) == 2, 'the second roadmap request')
    first, second = server.held_roads
    server.held_roads = []
    answer(server, second)
    chat.settle()
    open_road(chat)
    shows_answer(chat, server)
    shown = words(road(chat))
    assert NAMES['J900'] in shown, shown  # only the second answer has the removed course in a later term
    try:
        answer(server, first)
    except PlaywrightError as error:  # the page may have cancelled the old request
        print(f'  first request was already gone: {error}')
    chat.settle()
    assert words(road(chat)) == shown, words(road(chat))


def failure_and_retry(open_chat):
    server = Server()
    server.road_mode = 'fail'
    server, chat = started(open_chat, server)
    open_road(chat)
    retry = chat.t('roadmap-retry')
    expect(retry).to_be_visible()
    expect(road(chat).locator('[data-t="roadmap-retry"]')).to_have_count(1)
    expect(chat.planner.get_by_role('button', name=RETRY)).to_have_count(1)
    expect(chat.t('roadmap-term')).to_have_count(0)
    codes = chat.codes()
    chat.save()
    method, path, saved = server.writes[-1]
    assert (method, path) == ('POST', '/me/semester-plans'), (method, path)
    assert sorted(saved['course_codes']) == sorted(codes), saved
    server.road_mode = 'ready'
    asked = len(server.roads)
    open_road(chat)
    chat.click(retry)
    assert len(server.roads) == asked + 1, (asked, len(server.roads))
    shows_answer(chat, server)
    expect(chat.planner.locator('[data-t="roadmap-retry"]:visible')).to_have_count(0)


def partial_promises_nothing(open_chat):
    server = Server()
    server.road_mode = 'partial'
    server, chat = started(open_chat, server)
    open_road(chat)
    missing = server.roadmap(server.roads[-1])['missing']
    assert missing['courses'], missing
    text = words(road(chat))
    assert not PROMISED_TERMS.search(text), text
    assert 'chưa nói được còn mấy kỳ' in text, text
    note_under_lead(chat)
    for course in missing['courses']:
        assert course['name'] in text, (course['name'], text)
    for group in missing['groups']:
        assert f'{group["name"]}: thiếu {group["credits"]} tín chỉ' in text, text
    assert f'còn thiếu {missing["credits"]} tín chỉ' in text, text
    before = chat.text()
    chat.say('bao giờ tôi ra trường')
    reply = chat.new_text(before)
    assert not PROMISED_TERMS.search(reply), reply
    assert 'Còn thiếu' in reply and missing['courses'][0]['name'] in reply, reply


def typed_question(open_chat):
    server, chat = started(open_chat)
    codes, variants, roads = chat.codes(), len(server.variants), len(server.roads)
    assert open_terms(chat) == [], open_terms(chat)
    if not wide(chat):
        assert not is_open(road(chat))
    before = chat.text()
    chat.say('bao giờ tôi ra trường')
    reply = chat.new_text(before)
    assert re.search(r'Dự kiến còn khoảng 3 kỳ', reply), reply
    for item in expected_later(server):
        assert f'Học kỳ {item["semester"]}, {item["year"]}–{item["year"] + 1}' in reply, reply
        for course in item['courses']:
            assert course['name'] in reply, (course['name'], reply)
    assert UNKNOWN_OFFERING in reply, reply
    assert is_open(road(chat)), 'the question opens the roadmap'
    assert open_terms(chat) == LATER[:1], f'the question opens the first later term only: {open_terms(chat)}'
    expect(term(chat, LATER[0]).locator('li').first).to_be_visible()
    assert chat.codes() == codes, chat.codes()
    assert (len(server.variants), len(server.roads)) == (variants, roads)


def add_chip_only_below_the_chosen_credits(open_chat):
    server, chat = started(open_chat)
    chip = chat.planner.locator('button:visible').filter(has_text=re.compile(f'^{CHIP_ADD}$'))
    assert 3 * len(chat.codes()) == 15, chat.codes()  # of 16 chosen
    chat.chip(CHIP_WHY)  # the first list may invite one course instead; after this the usual chips are back
    expect(chip).not_to_have_count(0)
    chat.say('18 tín chỉ')
    assert 3 * len(chat.codes()) == 18, chat.codes()
    chat.chip(CHIP_WHY)
    expect(chip).to_have_count(0)


def english(open_chat):
    server, chat = started(open_chat)
    click_header_control(chat.page, '[data-language-choice="en"]')
    chat.settle()
    open_road(chat)
    assert term_keys(chat) == LATER, term_keys(chat)
    text = words(road(chat))
    assert re.search('later terms', text, re.I), text
    assert 'This is an estimate' in text and 'which term offers which course is not known' in text, text
    assert not re.search('tín chỉ|học kỳ|dự kiến|ước tính|lộ trình|còn', text, re.I), text
    note_under_lead(chat)
    for item in expected_later(server):
        shown = words(term(chat, f'{item["year"]}-{item["semester"]}'))
        assert f'Semester {item["semester"]}, {item["year"]}–{item["year"] + 1}' in shown, shown
        assert f'{len(item["courses"])} courses · {item["credits"]} credits' in shown, shown
        for course in item['courses']:
            assert course['name_en'] in shown, (course['name_en'], shown)


# ---------- the thesis term ----------

KEEP_TERMS = {'companions': 3, 'suggested_credits': 20, 'reason': 'keep_terms'}
SMALL_TERM = {'companions': 2, 'suggested_credits': None, 'reason': 'small_term'}
THESIS_WORDS = {
    'vi': {'keep': 'vì tách ra thì bạn ra trường muộn hơn một kỳ', 'small': 'quá ít để mở riêng một kỳ',
           'button': 'Đổi sang 20 tín chỉ mỗi kỳ'},
    'en': {'keep': 'would make you graduate one term later', 'small': 'too few to fill a term of their own',
           'button': 'Switch to 20 credits a term'},
}


class NoThesisField(Server):
    """A server from before the thesis term was described."""

    def roadmap(self, payload):
        body = super().roadmap(payload)
        del body['thesis']
        return body


def with_thesis(open_chat, thesis, lang='vi'):
    server = Server()
    server.road_thesis = thesis
    server, chat = started(open_chat, server)
    if lang == 'en':
        click_header_control(chat.page, '[data-language-choice="en"]')
        chat.settle()
    open_road(chat)
    return server, chat


def thesis_note(chat):
    return road(chat).locator('.rc-road-thesis')


def press_more_credits(chat, server, label):
    button = chat.t('road-credits')
    expect(button).to_be_visible()
    expect(button).to_have_text(label)
    if not wide(chat):
        assert button.bounding_box()['height'] >= 44, button.bounding_box()
    asked, lists = len(server.roads), len(server.variants)
    chat.click(button)
    expect(chat.log.locator('.rc-student').last).to_have_text(label)
    assert len(server.variants) > lists and len(server.roads) > asked, (server.variants[lists:], server.roads[asked:])
    assert server.variants[-1]['max_credits'] == 20, server.variants[-1]
    body = request_body(server, chat)
    assert (body['later_credits'], body['max_credits'], body['max_term_credits']) == (20, 20, 22), body
    settings = server.state()['settings']
    assert (settings['credits'], settings['light']) == (20, False), settings


def thesis_offers_more_credits(open_chat):
    for lang, expected in THESIS_WORDS.items():
        server, chat = with_thesis(open_chat, KEEP_TERMS, lang)
        expect(thesis_note(chat)).to_contain_text(expected['keep'])
        assert server.roads[-1]['max_term_credits'] == 22, server.roads[-1]
        press_more_credits(chat, server, expected['button'])


def thesis_button_leaves_a_light_term(open_chat):
    server = Server()
    server.road_thesis = KEEP_TERMS
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.choose('light')
    chat.expect_question('topics')
    chat.skip()
    chat.expect_question('orientation')
    chat.skip()
    assert server.state()['settings']['light'], server.state()['settings']
    assert server.variants[-1]['max_credits'] == 14, server.variants[-1]
    open_road(chat)
    press_more_credits(chat, server, THESIS_WORDS['vi']['button'])


def thesis_notes_without_a_button(open_chat):
    for thesis, key in ((SMALL_TERM, 'small'), ({**KEEP_TERMS, 'suggested_credits': None}, 'keep')):
        for lang, expected in THESIS_WORDS.items():
            server, chat = with_thesis(open_chat, thesis, lang)
            expect(thesis_note(chat)).to_be_visible()
            expect(thesis_note(chat)).to_contain_text(expected[key])
            expect(chat.t('road-credits')).to_be_hidden()


def thesis_says_nothing(open_chat):
    cases = [(Server, None)] + [(Server, {**KEEP_TERMS, 'companions': count, 'reason': ''}) for count in (0, 1)]
    cases += [(Server, {**KEEP_TERMS, 'companions': 1}), (NoThesisField, None)]
    for kind, thesis in cases:
        server = kind()
        server.road_thesis = thesis
        server, chat = started(open_chat, server)
        open_road(chat)
        shows_answer(chat, server)  # the rest of the answer is still read
        expect(thesis_note(chat)).to_be_hidden()
        expect(chat.t('road-credits')).to_be_hidden()
        before = chat.text()
        chat.say('bao giờ tôi ra trường')
        reply = chat.new_text(before)
        assert 'Dự kiến còn khoảng' in reply and 'khóa luận' not in reply.lower(), (thesis, reply)


def thesis_note_in_the_answer(open_chat):
    for thesis, key in ((KEEP_TERMS, 'keep'), (SMALL_TERM, 'small')):
        server, chat = with_thesis(open_chat, thesis)
        before = chat.text()
        chat.say('bao giờ tôi ra trường')
        reply = chat.new_text(before)
        assert THESIS_WORDS['vi'][key] in reply, reply


SCENARIOS = [placement, resize_keeps_everything, request_carries_the_list, request_of_a_light_term,
             later_terms_shown, recalculated_only_after_a_change, usable_while_calculating,
             late_answer_is_ignored, failure_and_retry, partial_promises_nothing, typed_question,
             add_chip_only_below_the_chosen_credits, english,
             thesis_offers_more_credits, thesis_button_leaves_a_light_term, thesis_notes_without_a_button,
             thesis_says_nothing, thesis_note_in_the_answer]


if __name__ == '__main__':
    run(SCENARIOS, ['desktop', 'phone'], 'chat roadmap', sys.argv[1:])
