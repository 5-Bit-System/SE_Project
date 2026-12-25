"""Course-suggestion chat against intercepted, invented data; no VNU, model or DB calls.

Run: python -B -m tests.frontend.check_recommendation_chat [desktop|phone] [scenario ...]
Screenshots go to backups/recommendation_chat_browser/.
"""

import copy
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect

from app.recommendation.chat_interpreter import read_by_rules
from tests.frontend.check_presentation import contrast
from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.recommendation_chat_fixture import (
    BLOCKED,
    CHIP_ADD,
    CHIP_ASK,
    CHIP_FILL,
    CHIP_LIGHTER,
    CHIP_WHY,
    ELSEWHERE,
    HTML_NAME,
    NAMES,
    NOT_LINKED,
    NOT_UNDERSTOOD,
    ORDER,
    PATHS,
    RESET_TITLE,
    RETRY,
    ROWS,
    STUDYING_UNKNOWN,
    TECHNICAL,
    URL,
    WITH_B200,
    WITHOUT_STUDYING,
    Server,
    act,
    checked,
    missing,
    named,
    release,
    run,
    studying_server,
    wait_until,
)
from tests.recommendations.test_chat_interpreter import catalog as interpreter_catalog

SHOTS = Path('backups/recommendation_chat_browser')


def shot(chat, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    chat.page.screenshot(path=str(SHOTS / f'{chat.size}_{name}.png'))


def intro_is_clean(chat):
    assert chat.stage() == 'intro', chat.stage()
    expect(chat.t('list')).to_have_count(0)
    for name in ('save', 'view', 'new', 'send'):
        expect(chat.planner.locator(f'[data-t="{name}"]:visible')).to_have_count(0)
    expect(chat.planner.locator('#composer:visible')).to_have_count(0)


def explicit(payload):
    return set(payload['form_input']['explicit_fields'])


def totals(chat, courses, credits):
    """The list card states the credits; check_frame holds the dock to the same numbers."""
    assert len(chat.codes()) == courses, chat.codes()
    expect(chat.t('list')).to_contain_text(f'{credits} tín chỉ')


def required_rows(chat):
    return sum(chat.row(code).locator('.rc-why').inner_text().startswith('Bắt buộc') for code in chat.codes())


def unchosen(chat):
    """The kinds in the choices block that the student has not chosen."""
    return set(chat.planner.locator('[data-t="choices"] [data-muted] [data-t="edit"]').evaluate_all(
        'nodes => nodes.map(n => n.dataset.v)'))


# ---------- the first visit ----------

def questions_in_order_and_payload(open_chat):
    server = studying_server()
    chat = open_chat(server)
    chat.settle()
    intro_is_clean(chat)
    chat.said('Vài câu hỏi trước khi gợi ý')

    question = chat.expect_question('studying')
    assert checked(chat.option('B200')), 'the saved plan of the running term is preselected'
    # A course with an unmet prerequisite can be declared too; it comes after the others.
    assert chat.options()[-2:] == ['G600', 'K100'] and 'A100' not in chat.options(), chat.options()
    assert server.variants == [] and server.chat_writes == [], 'nothing is written before the first answer'
    search = question.locator('[data-t="other"]')
    search.fill('toi uu')  # without diacritics
    expect(chat.option('H700')).to_be_visible()
    search.fill('')
    # Choosing a course must not move any other one, or the next click hits the wrong course.
    places = """root => [...root.querySelectorAll('[data-t="option"]')]
        .map(e => [e.dataset.v, e.offsetLeft, e.offsetTop, e.offsetWidth])"""
    placed = question.evaluate(places)
    chat.option('H700').click()
    assert checked(chat.option('H700'))
    assert question.evaluate(places) == placed
    chat.option('H700').click()
    assert not checked(chat.option('H700'))
    shot(chat, 'studying')
    chat.done()
    chat.expect_question('path')
    chat.choose('thesis')

    chat.expect_question('priority')
    intro_is_clean(chat)
    assert server.chat_writes and server.chat_writes[0]['expected_version'] is None
    assert chat.options() == ['graduation', 'direction', 'light', 'balanced'], chat.options()
    steps = chat.t('step').evaluate_all('nodes => nodes.map(n => [n.dataset.v, n.getAttribute("aria-current")])')
    assert steps == [['studying', None], ['path', None], ['priority', 'step'], ['credits', None], ['topics', None], ['orientation', None]], steps
    expect(chat.t('steps')).to_contain_text('Câu 3/6')
    shot(chat, 'priority')
    chat.choose('direction')

    chat.expect_question('credits')
    assert chat.options() == [], chat.options()
    marks = chat.question().locator('[data-t="credits-mark"]').evaluate_all('nodes => nodes.map(n => n.dataset.v)')
    assert marks == ['10', '15', '20', '25', '30'], marks
    # Back keeps the earlier answer marked.
    chat.click(chat.question().locator('[data-t="back"]'))
    chat.expect_question('priority')
    assert checked(chat.option('direction')) and not checked(chat.option('balanced'))
    chat.choose('direction')
    chat.expect_question('credits')
    chat.credits(16)

    chat.expect_question('topics')
    assert sorted(chat.options()) == ['artificial_intelligence', 'databases'], chat.options()
    assert server.choice_requests, 'topics come from /options'
    # 'probability' matches only the course taken now and a blocked one: it could not change the list.
    chat.option('databases').click()
    chat.option('artificial_intelligence').click()
    assert sum(checked(chat.option(value)) for value in chat.options()) == 2
    chat.option('artificial_intelligence').click()
    chat.done()

    chat.expect_question('orientation')
    assert sorted(chat.options()) == ['practice', 'theory'], 'only choices that can change the list'
    assert server.variants == [], 'nothing is computed before the last answer'
    chat.choose('practice')

    assert chat.stage() == 'chat'
    payload = server.variants[-1]
    assert list(payload['variants']) == ['direction'] and payload['primary_variant'] == 'direction'
    assert payload['max_credits'] == 16
    assert payload['in_progress_course_codes'] == ['B200']
    assert payload['selected_graduation_path_id'] == 'thesis'
    assert 'pinned_course_codes' not in payload and 'excluded_course_codes' not in payload
    values = payload['form_input']['values']
    assert values['interest_topics'] == ['databases'] and values['orientation'] == 'practice', values
    assert values['workload'] is None and values['target_credits'] == 16, values
    assert explicit(payload) == {'interest_topics', 'orientation', 'target_credits'}, explicit(payload)

    assert sorted(chat.codes()) == WITH_B200, chat.codes()
    totals(chat, 5, 15)
    assert required_rows(chat) == 4
    assert chat.choices()['path'] == PATHS['thesis'], chat.choices()
    chat.said('thường học sau Cơ sở dữ liệu, môn bạn đang học')  # the usual order, not a condition
    chat.said('mở lớp')
    expect(chat.planner).not_to_contain_text(STUDYING_UNKNOWN)
    # One request for the reasons of the first list.
    assert [reply['event'] for reply in server.replies] == ['first'], server.replies
    # The answers stay in one block with a way to change each of them.
    expect(chat.t('edit')).to_have_count(6)
    choices = chat.choices()
    assert sorted(choices) == ['credits', 'orientation', 'path', 'priority', 'studying', 'topics'], choices
    for kind, text in (('priority', 'Học sát hướng mình thích'), ('credits', '16 tín chỉ'),
                       ('topics', 'Cơ sở dữ liệu'), ('orientation', 'Thực hành'), ('studying', NAMES['B200'])):
        assert text in choices[kind], choices
    expect(chat.planner.locator('[data-t="undo"]')).to_have_count(0)

    expect(chat.t('list')).to_contain_text('15 tín chỉ')
    for code in chat.codes():
        row = chat.row(code)
        expect(row).to_contain_text(NAMES[code])
        expect(row).to_contain_text(f'{code} · 3 tín chỉ')
        expect(row).to_contain_text(re.compile('bắt buộc|tự chọn', re.I))
        expect(row).not_to_contain_text('Đang giữ')
        expect(row.locator('[data-t="swap"]')).to_be_visible()
        expect(row.locator('[data-t="drop"]')).to_be_visible()
    expect(chat.planner).to_contain_text(HTML_NAME)
    expect(chat.planner.locator('img')).to_have_count(0)
    expect(chat.planner).not_to_contain_text(TECHNICAL)
    expect(chat.planner).not_to_contain_text('%')
    for name in (CHIP_LIGHTER, CHIP_ADD, CHIP_WHY):
        expect(chat.planner.get_by_role('button', name=name, exact=True)).not_to_have_count(0)
    expect(chat.t('new')).to_be_visible()
    expect(chat.log).to_be_visible()
    state = server.state()
    assert state['stage'] == 'chat' and state['studying'] == ['B200'], state
    assert state['settings']['priority'] == 'direction' and state['settings']['topics'] == ['databases']
    shot(chat, 'first_list')


def nothing_answered(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    assert sorted(chat.codes()) == WITHOUT_STUDYING, chat.codes()
    totals(chat, 5, 15)
    assert required_rows(chat) == 4
    chat.said('môn bắt buộc bạn còn thiếu')
    assert {'priority', 'credits', 'topics', 'orientation'} <= unchosen(chat), unchosen(chat)
    assert server.replies[-1]['priority'] == '', server.replies[-1]
    payload = server.variants[-1]
    assert list(payload['variants']) == ['balanced'] and payload['max_credits'] == 16
    assert 'in_progress_course_codes' not in payload
    assert explicit(payload) == set(), explicit(payload)
    assert len(server.variants) == 1
    expect(chat.planner).not_to_contain_text(STUDYING_UNKNOWN)  # "none" is an answer


def skipped_studying_is_said(open_chat):
    server = studying_server()
    chat = open_chat(server)
    chat.settle()
    chat.expect_question('studying')
    chat.skip()
    chat.pass_path()
    chat.expect_question('priority')
    chat.stop()
    assert 'in_progress_course_codes' not in server.variants[-1], server.variants[-1]
    chat.said(re.escape(STUDYING_UNKNOWN))


def skip_light_and_track(open_chat):
    server = Server(track_required=True)
    chat = open_chat(server)
    chat.settle()
    chat.expect_question('studying')
    stop = chat.question().locator('[data-t="stop"]')
    if stop.count():  # "Dừng hỏi" cannot pass over the required track.
        chat.click(stop)
    else:
        chat.not_taking()
    chat.expect_question('track')
    assert chat.options() == ['track-a', 'track-b'], chat.options()
    expect(chat.question().locator('[data-t="skip"]')).to_have_count(0)
    expect(chat.question().locator('[data-t="stop"]')).to_have_count(0)
    assert server.variants == []
    # The number of questions depends on the track, so no total yet.
    expect(chat.t('steps')).to_contain_text(re.compile(r'Câu \d'))
    expect(chat.t('steps')).not_to_contain_text(re.compile(r'Câu \d+/\d+'))
    assert chat.t('step').evaluate_all('nodes => nodes.at(-1).dataset.v') == 'track'
    server.board_mode = 'hold'
    chat.other('tôi theo toán ứng dụng')
    chat.expect_question('confirm')
    chat.choose('yes', settle=False)
    chat.said('Đang tải các môn theo định hướng này')
    assert chat.asking() is None, 'no next question before the courses of the track are known'
    server.board_mode = 'ready'
    release(server, server.held_board)
    chat.settle()
    assert server.choice_requests[-1]['selected_track_id'] == 'track-a', server.choice_requests[-1]
    if chat.stage() == 'intro':
        expect(chat.t('steps')).to_contain_text(re.compile(r'Câu \d+/\d+'))
        chat.pass_path()
        chat.expect_question('priority')
        chat.choose('light')
        chat.expect_question('topics')  # light already fixes the credits
        chat.skip()
        chat.expect_question('orientation')
        chat.skip()
    else:  # "Dừng hỏi" already stopped the preference questions.
        chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True))
        chat.pass_path()
        chat.expect_question('priority')
        chat.choose('light')
        chat.expect_question('topics')
        chat.skip()
        chat.expect_question('orientation')
        chat.skip()
    payload = server.variants[-1]
    assert payload['selected_track_id'] == 'track-a'
    assert list(payload['variants']) == ['balanced'] and payload['max_credits'] == 14
    assert payload['form_input']['values']['workload'] == 'light'
    assert 'workload' in explicit(payload) and not {'interest_topics', 'orientation'} & explicit(payload)
    assert server.state()['settings']['light'] is True
    assert len(chat.codes()) == 4, chat.codes()
    # Asking for more leaves the light mode: two above the higher of the target (14) and the list (12).
    chat.say('học nhiều hơn')
    payload = server.variants[-1]
    assert payload['max_credits'] == 16 and payload['form_input']['values']['workload'] is None, payload
    assert server.state()['settings']['light'] is False
    # Above 17 credits there is no light workload either.
    chat.say('18 tín chỉ')
    payload = server.variants[-1]
    assert payload['max_credits'] == 18 and payload['form_input']['values']['workload'] is None, payload
    assert server.state()['settings']['light'] is False


def other_confirm_and_no_match(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.expect_question('studying')
    # Typed names tick the courses; the student still presses "Xong".
    chat.other('tối ưu hóa và giải tích số')
    chat.expect_question('studying')
    assert checked(chat.option('H700')) and checked(chat.option('I800'))
    chat.done()
    chat.pass_path()
    chat.expect_question('priority')
    chat.other('zzz không rõ')
    chat.said(NOT_LINKED)
    chat.expect_question('priority')
    chat.other('mình muốn ra trường sớm')
    chat.expect_question('confirm')
    chat.said('đúng không')
    chat.choose('no')
    chat.expect_question('priority')
    chat.other('mình muốn ra trường sớm')
    chat.expect_question('confirm')
    assert server.messages[-1]['question']['kind'] == 'priority'
    assert 'graduation' in [item['id'] for item in server.messages[-1]['question']['options']]
    chat.choose('yes')
    chat.expect_question('credits')
    chat.credits(17)  # any number inside the range, not only the marked ones
    chat.expect_question('topics')
    chat.other('tôi thích cơ sở dữ liệu')
    chat.expect_question('confirm')
    chat.said('Cơ sở dữ liệu')
    chat.choose('yes')
    chat.expect_question('orientation')
    chat.other('làm dự án thật')
    chat.expect_question('confirm')
    chat.choose('yes')
    assert chat.stage() == 'chat'
    settings = server.state()['settings']
    assert settings['priority'] == 'graduation' and settings['credits'] == 17, settings
    assert settings['topics'] == ['databases'] and settings['orientation'] == 'practice', settings
    assert sorted(server.variants[-1]['in_progress_course_codes']) == ['H700', 'I800']


def typed_topic_counts_beyond_the_offered_ones(open_chat):
    for failing in (False, True):
        server = Server()
        server.options_fail = failing
        chat = open_chat(server)
        chat.settle()
        chat.answer_studying(())
        chat.choose('balanced')
        chat.credits(16)
        if not failing:
            chat.expect_question('topics')
            assert 'programming' not in chat.options(), chat.options()
        else:
            # Without /options there is no topic question; the wish is typed at the next open one.
            assert chat.asking() in (None, 'topics', 'orientation'), chat.asking()
        if chat.asking() is None:
            chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True))
            chat.pass_path()
            chat.expect_question('priority')
        (chat.say if chat.stage() == 'chat' else chat.other)('muốn lập trình nhiều')
        chat.expect_question('confirm')
        chat.choose('yes')
        values = server.variants[-1]['form_input']['values'] if server.variants else None
        if chat.asking() is not None:
            chat.stop()
            values = server.variants[-1]['form_input']['values']
        assert values['interest_topics'] == ['programming'], values
        expect(chat.planner).not_to_contain_text('chưa có môn nào khớp')


def stop_keeps_earlier_answers(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.choose('graduation')
    chat.expect_question('credits')
    chat.stop()
    assert chat.stage() == 'chat'
    assert list(server.variants[-1]['variants']) == ['graduation'] and server.variants[-1]['max_credits'] == 16
    assert 'Ra trường' in chat.choices()['priority'], chat.choices()
    assert 'priority' not in unchosen(chat) and 'credits' in unchosen(chat), unchosen(chat)
    assert server.replies[-1]['priority'] == 'graduation', server.replies[-1]


def leaving_the_questions_resumes_them(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.choose('direction')
    chat.expect_question('credits')
    chat.reload()
    chat.expect_question('credits')
    intro_is_clean(chat)
    assert server.variants == []
    chat.click(chat.question().locator('[data-t="back"]'))
    chat.expect_question('priority')
    assert checked(chat.option('direction'))


# ---------- changing the list ----------

def swap_with_alternatives(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    calls = len(server.variants)
    question = chat.swap('H700')
    request = server.alternatives[-1]
    assert request['replace_code'] == 'H700' and sorted(request['course_codes']) == sorted(first)
    assert request['count'] == 3 and request['ranking_weights']
    assert chat.options() == ['L110', 'M120', 'N130', 'keep'], chat.options()
    expect(question).to_contain_text('3 tín chỉ')
    expect(chat.option('keep')).to_contain_text('Giữ môn cũ')
    shot(chat, 'swap')
    chat.choose('keep')
    assert chat.codes() == first
    expect(chat.planner.locator('[data-t="undo"]')).to_have_count(0)

    chat.swap('H700')
    chat.choose('L110')
    assert 'L110' in chat.codes() and 'H700' not in chat.codes(), chat.codes()
    expect(chat.row('L110')).to_contain_text('Đang giữ')
    expect(chat.t('old')).to_have_count(1)
    expect(chat.t('old')).to_contain_text(f'{NAMES["H700"]} → {NAMES["L110"]}')
    chat.said('môn bắt buộc, nên bạn vẫn phải học ở một kỳ sau')
    assert 'H700' in server.state()['removed'] and 'L110' in server.state()['own']
    assert len(server.variants) == calls, 'a swap does not recompute'

    # Typed, and only the newest step can be undone.
    chat.say('đổi giải tích số')
    chat.expect_question('swap')
    chat.choose('M120')
    expect(chat.t('old')).to_have_count(2)
    expect(chat.planner.locator('[data-t="undo"]')).to_have_count(1)
    expect(chat.t('old').last.locator('[data-t="undo"]')).to_be_visible()
    chat.undo()
    assert 'I800' in chat.codes() and 'M120' not in chat.codes() and 'L110' in chat.codes(), chat.codes()
    expect(chat.planner.locator('[data-t="undo"]')).to_have_count(1)
    chat.undo()
    assert chat.codes() == first and server.state()['removed'] == [], (chat.codes(), server.state()['removed'])
    expect(chat.planner.locator('[data-t="undo"]')).to_have_count(0)


def swap_without_alternatives_and_which(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    server.no_alternatives = True
    before = chat.text()
    chat.click(chat.row('H700').locator('[data-t="swap"]'))
    assert chat.asking() in (None, 'swap') and not set(chat.options() if chat.asking() else []) - {'keep'}
    assert re.search(r'(chưa|không) (còn |có )?môn nào', chat.new_text(before), re.I), chat.new_text(before)
    assert chat.codes() == first
    server.no_alternatives = False
    chat.say('đổi môn đi')
    chat.expect_question('which')
    assert chat.options() == first, chat.options()
    chat.choose('H700')
    chat.expect_question('swap')


def drop_fill_and_undo(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    chat.drop('H700')
    assert chat.codes() == [code for code in first if code != 'H700']
    chat.said('môn bắt buộc, nên bạn vẫn phải học ở một kỳ sau')
    totals(chat, 4, 12)
    assert server.state()['removed'] == ['H700']
    expect(chat.planner.get_by_role('button', name=CHIP_FILL, exact=True)).to_be_visible()
    chat.chip(CHIP_FILL)
    chat.expect_question('which')
    offered = [value for value in chat.options() if value != 'none']
    assert 0 < len(offered) <= 3 and 'H700' not in offered and not set(offered) & set(chat.codes()), offered
    assert 'H700' in server.alternatives[-1].get('excluded_course_codes', []), server.alternatives[-1]
    assert server.alternatives[-1]['fill_credits'] == 3, 'the credits of the dropped course, not the whole gap'
    chat.choose(offered[0])
    assert offered[0] in chat.codes() and len(chat.codes()) == 5
    chat.undo()
    assert len(chat.codes()) == 4 and offered[0] not in chat.codes(), chat.codes()
    chat.undo()
    assert chat.codes() == first and server.state()['removed'] == [], chat.codes()
    # An elective carries no "you still have to take it" sentence.
    before = chat.text()
    chat.say('bỏ học máy')
    assert 'bạn vẫn phải học' not in chat.new_text(before), chat.new_text(before)


def kept_course_survives_recompute(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.say('giữ giải tích số')
    expect(chat.row('I800')).to_contain_text('Đang giữ')
    assert server.state()['own'] == ['I800']
    chat.drop('J900')
    before = chat.codes()
    chat.say('18 tín chỉ')
    payload = server.variants[-1]
    assert payload['pinned_course_codes'] == ['I800'] and payload['excluded_course_codes'] == ['J900'], payload
    assert 'I800' in chat.codes() and 'J900' not in chat.codes(), chat.codes()
    expect(chat.row('I800')).to_contain_text('Đang giữ')
    assert chat.choices()['credits'] == '18 tín chỉ', chat.choices()
    added = [code for code in chat.codes() if code not in before]
    assert added and server.replies[-1]['event'] == 'recomputed' and server.replies[-1]['added'] == added, server.replies[-1]
    reasons = chat.planner.locator('.rc-said').filter(has_text='Bạn muốn học nhiều hơn').last  # an invitation may follow
    expect(reasons).to_be_visible()
    for code in added:
        expect(reasons).to_contain_text(NAMES[code])
    chat.say('thôi giữ giải tích số')
    expect(chat.row('I800')).not_to_contain_text('Đang giữ')
    assert server.state()['own'] == []


def add_by_chip_and_by_name(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.chip(CHIP_ADD)
    chat.expect_question('which')
    offered = [value for value in chat.options() if value != 'none']
    assert 0 < len(offered) <= 3 and not set(offered) & set(chat.codes()), offered
    assert not set(offered) & {row['code'] for row in BLOCKED}, offered
    chat.choose(offered[0])
    assert offered[0] in chat.codes() and offered[0] in server.state()['own']
    expect(chat.row(offered[0])).to_contain_text('Đang giữ')
    chat.undo()
    chat.say('thêm pháp luật')
    assert 'M120' in chat.codes() and server.state()['own'] == ['M120'], chat.codes()
    totals(chat, 6, 18)
    # The chosen credits are reached, so the page no longer suggests adding; the student can still ask for it.
    expect(chat.planner.get_by_role('button', name=CHIP_ADD, exact=True)).to_have_count(0)
    chat.say('thêm môn')
    chat.expect_question('which')
    extra = chat.options()[0]
    chat.choose(extra)
    totals(chat, 7, 21)
    full = chat.codes()
    server.no_alternatives = True
    chat.say('thêm môn')
    assert chat.asking() is None, chat.options()
    chat.said('chưa tìm được môn nào để thêm')
    server.no_alternatives = False
    # By hand the list may grow to 30 credits, whatever the programme's usual frame is.
    for total in (24, 27, 30):
        if total == 27:
            chat.say('thêm khai thác dữ liệu')  # a course ahead of its prerequisite, added by name
        else:
            chat.say('thêm môn')
            chat.expect_question('which')
            chat.choose(next(value for value in chat.options() if value not in ('none', 'P140')))
        totals(chat, total // 3, total)
    assert 'K100' in chat.codes(), chat.codes()
    full = chat.codes()
    chat.say('thêm môn')
    assert chat.asking() is None, chat.options()
    chat.said('mức tối đa 30')
    chat.say('thêm lập trình song song')
    chat.said('vượt 30 tín chỉ')
    assert chat.codes() == full
    # The added courses are pinned in the next calculation.
    chat.chip(CHIP_LIGHTER)
    assert {'M120', extra} <= set(server.variants[-1]['pinned_course_codes']), server.variants[-1]
    assert {'M120', extra} <= set(chat.codes()), chat.codes()


def undo_restores_settings_and_edit_recomputes(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.choose('balanced')
    chat.credits(16)
    chat.skip()
    chat.skip()
    first = chat.codes()
    chat.chip(CHIP_LIGHTER)
    assert server.variants[-1]['max_credits'] == 14 and len(chat.codes()) == 4
    assert server.state()['settings']['light'] is True
    chat.undo()
    assert chat.codes() == first
    settings = server.state()['settings']
    assert settings['credits'] == 16 and settings['light'] is False, settings

    # "Sửa" asks that one question again and recomputes.
    calls = len(server.variants)
    chat.edit('credits')
    chat.expect_question('credits')
    assert len(server.variants) == calls
    chat.credits(18)
    assert chat.asking() is None, chat.asking()
    assert server.variants[-1]['max_credits'] == 18 and len(chat.codes()) == 6, chat.codes()
    assert chat.choices()['credits'] == '18 tín chỉ', chat.choices()
    chat.said('Bạn muốn học nhiều hơn')
    # The studying answer can be changed too: the course taken now leaves the list.
    taken = chat.codes()[2]
    chat.edit('studying')
    chat.answer_studying((taken,))
    assert server.variants[-1]['in_progress_course_codes'] == [taken]
    assert taken not in chat.codes(), chat.codes()


def explanations_lookup_and_unknown(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin(('B200',))
    before = chat.text()
    chat.chip(CHIP_WHY)
    reasons = chat.new_text(before)
    assert all(NAMES[code] in reasons for code in chat.codes()), reasons
    before = chat.text()
    chat.say('vì sao tối ưu hóa')
    one = chat.new_text(before)
    assert NAMES['H700'] in one and NAMES['K100'] in one, one  # the course that waits for it
    before = chat.text()
    chat.say('vì sao quản trị dữ liệu lớn')
    assert NAMES['B200'] in chat.new_text(before), chat.new_text(before)
    before = chat.text()
    chat.say('vì sao khai thác dữ liệu')  # a blocked course says why it is not listed
    assert NAMES['H700'] in chat.new_text(before), chat.new_text(before)
    expect(chat.planner).not_to_contain_text(TECHNICAL)

    first = chat.codes()
    chat.say('abc xyz không ai hiểu')
    chat.expect_question('intent')
    expect(chat.question()).to_contain_text(NOT_UNDERSTOOD)
    assert chat.options() == ['swap', 'drop', 'add', 'ask'], chat.options()
    assert chat.codes() == first
    chat.choose('drop')
    chat.expect_question('which')
    assert chat.options() == first

    # A clear action typed while an action question is open is that action.
    chat.say('bỏ tối ưu hóa')
    assert 'H700' not in chat.codes()

    chat.say('học phí thế nào')
    chat.said('Câu này thuộc phần Tra cứu thông tin')
    chat.link('lookup').last.click()
    expect(chat.page.locator('#tab-lookup')).to_be_visible()


def a_course_left_out_can_be_added(open_chat):
    server = Server()
    server.sentences[f'vì sao {NAMES["L110"]}'.lower()] = act('why', codes=['L110'])
    server.sentences[f'bỏ {NAMES["L110"]}'.lower()] = act('drop', codes=['L110'])
    chat = open_chat(server)
    chat.begin()
    assert 'L110' not in chat.codes()
    before = chat.text()
    chat.say(f'vì sao {NAMES["L110"]}')
    said = chat.new_text(before)
    assert 'học được kỳ tới. Tôi chưa đưa vào vì khi chấm điểm' in said, said
    chip = chat.planner.locator('[data-v="this"]')
    expect(chip).to_have_text('Thêm môn này')
    chat.click(chip)
    assert 'L110' in chat.codes() and server.state()['own'] == ['L110'], chat.codes()
    chat.say(f'bỏ {NAMES["L110"]}')
    before = chat.text()
    chat.say(f'vì sao {NAMES["L110"]}')
    assert 'nhưng bạn đã bỏ môn này khỏi danh sách' in chat.new_text(before), chat.new_text(before)


def all_required_list_says_so(open_chat):
    server = Server()
    server.pick = lambda payload: ['H700', 'I800']
    chat = open_chat(server)
    chat.begin()
    totals(chat, 2, 6)
    assert required_rows(chat) == 2
    assert [course['kind'] for course in server.replies[-1]['courses']] == ['required'] * 2, server.replies[-1]
    chat.said('môn bắt buộc bạn còn thiếu')


def graduation_option_is_asked_and_shown(open_chat):
    server = studying_server()
    chat = open_chat(server)
    chat.settle()
    chat.expect_question('studying')
    chat.done()
    chat.expect_question('path')
    assert chat.options() == ['thesis', 'courses'], chat.options()
    assert checked(chat.option('thesis')) and not checked(chat.option('courses')), 'the option in use is marked'
    chat.skip()
    chat.expect_question('priority')
    chat.stop()
    assert server.variants[-1]['selected_graduation_path_id'] == 'thesis'
    assert chat.choices()['path'] == f"{PATHS['thesis']} (mặc định)", chat.choices()
    expect(chat.t('choices')).to_contain_text(f"{PATHS['thesis']} (mặc định)")
    chat.edit('path')
    chat.expect_question('path')
    chat.choose('courses')
    assert server.variants[-1]['selected_graduation_path_id'] == 'courses'
    assert chat.choices()['path'] == PATHS['courses'], chat.choices()


def named_course_answers_the_swap_question(open_chat):
    server = Server()
    server.sentences.update({
        'lập trình song song': act('choose', ids=['P140']),
        'thị giác máy tính': act('choose', ids=['D301']),
        'đổi tối ưu hóa bằng lập trình song song': act('swap', codes=['H700'], **{'with': 'P140'}),
    })
    chat = open_chat(server)
    chat.begin()
    # A name that is not among the buttons is that course.
    chat.swap('H700')
    assert 'P140' not in chat.options(), chat.options()
    chat.other('lập trình song song')
    assert 'P140' in chat.codes() and 'H700' not in chat.codes(), chat.codes()
    chat.undo()
    # A topic word is asked about; saying no brings the question back.
    before = server.state()['settings']
    chat.swap('H700')
    chat.other('muốn lập trình nhiều')
    chat.expect_question('confirm')
    assert server.state()['settings'] == before
    chat.choose('no')
    chat.expect_question('swap')
    # A course that cannot come in says why, and the question stays.
    chat.other('thị giác máy tính')
    chat.said('Chưa đổi được Tối ưu hóa sang Thị giác máy tính. Nhóm tự chọn')
    chat.expect_question('swap')
    assert 'H700' in chat.codes() and server.state()['settings'] == before
    chat.stop() if chat.question().locator('[data-t="stop"]').count() else chat.skip()
    chat.say('đổi tối ưu hóa bằng lập trình song song')
    assert 'P140' in chat.codes() and 'H700' not in chat.codes(), chat.codes()


def production_swap_for_a_course_named_like_a_topic(open_chat):
    """MAT3563 out, MAT1207 in, typed as a bare name; the real rules read the message."""
    catalog = interpreter_catalog('cs')
    extra = {'MAT3563': named('MAT3563', 'Một số vấn đề chọn lọc về thị giác máy tính'),
             'MAT1207': named('MAT1207', 'Công nghệ phần mềm', reasons=missing(['MAT3374']))}
    ROWS.update(extra)
    ORDER.insert(0, 'MAT3563')
    try:
        server = Server()
        board = server.board

        def with_both(query):
            reply = board(query)
            reply['courses']['eligible'].append(extra['MAT3563'])
            reply['courses']['blocked'].append(extra['MAT1207'])
            return reply

        def by_rules(route):
            sent = route.request.post_data_json
            action = read_by_rules(catalog, sent['message'], list_codes=sent['list_codes'], question=sent['question'])
            route.fulfill(json={'action': action or act('unknown'), 'source': 'rules'})

        server.board, server.answer_message = with_both, by_rules
        chat = open_chat(server)
        chat.begin()
        before = server.state()['settings']
        chat.swap('MAT3563')
        assert 'MAT1207' not in chat.options(), chat.options()
        chat.other('công nghệ phần mềm')
        assert 'MAT1207' in chat.codes() and 'MAT3563' not in chat.codes(), chat.codes()
        assert server.state()['settings'] == before, server.state()['settings']
        chat.said('Công nghệ phần mềm thường học sau')
    finally:
        ORDER.remove('MAT3563')
        for code in extra:
            del ROWS[code]


def typed_path_change_reopens_the_question(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    calls = len(server.variants)
    chat.say('đổi hình thức tốt nghiệp')
    chat.expect_question('path')
    assert chat.options() == list(PATHS), chat.options()
    assert len(server.variants) == calls, 'asking changes nothing yet'
    chat.choose('courses')
    assert server.variants[-1]['selected_graduation_path_id'] == 'courses'
    assert server.state()['settings']['path'] == 'courses'


def typed_track_change_without_tracks_is_answered(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    listed, calls, before = chat.codes(), len(server.variants), chat.text()
    chat.say('đổi định hướng')
    assert 'Chương trình của bạn không có định hướng nào để đổi.' in chat.new_text(before), chat.new_text(before)
    assert chat.asking() is None, chat.asking()
    assert chat.codes() == listed and len(server.variants) == calls


def chip_asks_the_questions_in_the_chat(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    calls = len(server.variants)
    chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True))
    chat.pass_path()
    chat.expect_question('priority')
    assert chat.stage() == 'chat'
    # Typed text while a question is open counts as its "Khác" answer.
    chat.say('abc xyz')
    chat.said(NOT_LINKED)
    chat.expect_question('priority')
    chat.say('mình muốn ra trường sớm')
    chat.expect_question('confirm')
    assert server.messages[-1]['question']['kind'] == 'priority'
    chat.choose('yes')
    chat.expect_question('credits')
    assert len(server.variants) == calls
    chat.stop()
    assert list(server.variants[-1]['variants']) == ['graduation']


def command_during_a_preference_question(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True))
    chat.pass_path()
    chat.expect_question('priority')
    chat.say('bỏ tối ưu hóa')  # typed
    assert 'H700' not in chat.codes()
    chat.expect_question('priority')
    chat.drop('I800')  # clicked
    assert 'I800' not in chat.codes()
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')


# ---------- failures, races, saving ----------

def message_failures_keep_the_page_usable(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    for mode in ('limited', 'offline'):
        server.message_mode = mode
        before = chat.text()
        chat.say(f'câu hỏi {mode}')
        added = chat.new_text(before).replace(f'câu hỏi {mode}', '').strip()
        assert added or chat.planner.get_by_role('alert').count(), (mode, 'nothing said about the failure')
        assert chat.codes() == first
        expect(chat.composer).to_be_editable()

    server.message_mode = 'hold'
    sent = len(server.messages)
    chat.say('bỏ tối ưu hóa', settle=False)
    wait_until(chat.page, lambda: server.held_messages)
    # Slow reading: the page waits and a second send does nothing.
    chat.composer.fill('bỏ tối ưu hóa')
    chat.composer.press('Enter')
    chat.page.wait_for_timeout(800)
    assert len(server.messages) == sent + 1, server.messages[sent:]
    assert chat.codes() == first
    server.message_mode = 'ready'
    release(server, server.held_messages, server.answer_message)
    chat.settle()
    assert chat.codes() == [code for code in first if code != 'H700']


def double_clicks_act_once(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.expect_question('priority')
    chat.option('balanced').dblclick()
    chat.settle()
    chat.expect_question('credits')
    chat.question().locator('[data-t="stop"]').dblclick()
    chat.settle()
    assert len(server.variants) == 1, len(server.variants)
    # Two answers were given: studying and priority.
    expect(chat.planner.locator('[data-t="choices"] .rc-choices-row:not([data-muted])')).to_have_count(2)

    chat.row('H700').locator('[data-t="swap"]').dblclick()
    chat.settle()
    assert [item.get('replace_code') for item in server.alternatives if 'replace_code' in item] == ['H700'], server.alternatives
    # The one other request looks for a required course to invite after the first list.
    assert len(server.alternatives) == 2 and 'fill_credits' in server.alternatives[0], server.alternatives
    chat.expect_question('swap')
    chat.option('L110').dblclick()
    chat.settle()
    expect(chat.t('old')).to_have_count(1)
    assert len(chat.codes()) == 5

    server.mode = 'hold'
    calls = len(server.variants)
    chat.planner.get_by_role('button', name=CHIP_LIGHTER, exact=True).last.dblclick()
    wait_until(chat.page, lambda: server.held)
    chat.page.wait_for_timeout(800)
    assert len(server.variants) == calls + 1
    server.mode = 'ready'
    release(server, server.held, lambda held: held[0].fulfill(json=server.variants_response(held[1])))
    chat.settle()

    chat.t('save').dblclick()
    chat.settle()
    assert [method for method, _, _ in server.writes] == ['POST'], server.writes


def failed_calculation_changes_nothing(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first, settings = chat.codes(), dict(server.state()['settings'])
    server.mode = 'network'
    chat.chip(CHIP_LIGHTER)
    retry = chat.planner.get_by_role('button', name=RETRY)
    expect(retry).to_be_visible()
    assert chat.codes() == first
    assert server.state()['settings'] == settings, server.state()['settings']
    expect(chat.t('old')).to_have_count(0)
    server.mode = 'ready'
    chat.click(retry)
    assert len(chat.codes()) == 4 and server.state()['settings']['light'] is True
    expect(retry).to_have_count(0)
    # Nothing lighter is left to offer, while the other suggestions stay.
    expect(chat.planner.get_by_role('button', name=CHIP_LIGHTER, exact=True)).to_have_count(0)
    expect(chat.planner.get_by_role('button', name=CHIP_WHY, exact=True)).to_be_visible()


def save_update_conflict_and_unconfirmed(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin(('B200',))
    chat.save()
    method, path, body = server.writes[-1]
    assert method == 'POST' and sorted(body['course_codes']) == sorted(chat.codes())
    settings = server.state()['settings']
    assert body['expected_basis'] == server.plan_basis(settings['track'], settings['path']), body
    assert 'expected_version' not in body
    assert body['title'] == 'Kế hoạch HK2 2026–2027' and body['semester'] == 2 and body['academic_year_start'] == 2026
    assert body['in_progress_course_codes'] == ['B200']
    assert server.state()['saved']['id'] == 'plan-1'
    shot(chat, 'saved')

    chat.drop('I800')
    chat.save()
    method, path, body = server.writes[-1]
    assert method == 'PUT' and path == '/me/semester-plans/plan-1' and body['expected_version'] == 1

    # After a reload the same plan is updated, not duplicated.
    chat.reload()
    chat.drop('E400')
    chat.save()
    assert server.writes[-1][0] == 'PUT' and server.writes[-1][2]['expected_version'] == 2
    assert len(server.plans) == 1

    # The write arrives but its answer does not: it is not written twice.
    lost = Server()
    lost.save_lost = True
    chat = open_chat(lost)
    chat.begin()
    chat.save()
    chat.said('Chưa biết .{0,30}đã lưu hay chưa')
    assert len(lost.plans) == 1
    chat.save()
    assert len(lost.plans) == 1 and len(lost.writes) == 1, lost.writes

    # Last: changed somewhere else between the read and the write: say so, then overwrite on a second press.
    chat = open_chat(server)
    chat.settle()
    version = server.plans[0]['version']
    chat.drop('H700')
    original = server.plan_write

    def changed_first(route, path):
        server.plan_write = original
        server.plans[0]['version'] += 1
        original(route, path)

    server.plan_write = changed_first
    chat.save()
    chat.said('sửa ở nơi khác')
    assert server.plans[0]['version'] == version + 1
    chat.save()
    assert server.writes[-1][2]['expected_version'] == version + 1
    assert sorted(server.plans[0]['course_codes']) == sorted(chat.codes())


def save_from_the_chat_box(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.say('lưu lại giúp tôi')
    assert [method for method, _, _ in server.writes] == ['POST'], server.writes


# ---------- the saved conversation ----------

def resume_after_reload(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.choose('balanced')
    chat.stop()
    chat.swap('H700')
    chat.choose('L110')
    codes, calls, reads = chat.codes(), len(server.variants), len(server.alternatives)
    choices = chat.choices()
    for _ in range(2):
        chat.reload()
        assert chat.stage() == 'chat' and chat.asking() is None, (chat.stage(), chat.asking())
        assert chat.codes() == codes
        assert (len(server.variants), len(server.alternatives)) == (calls, reads), 'nothing is asked again'
        expect(chat.t('resumed')).to_have_count(1)
        expect(chat.t('resumed')).to_contain_text('Tiếp tục cuộc trò chuyện trước. Danh sách đang có 5 môn, 15 tín chỉ.')
        expect(chat.t('old')).to_have_count(1)
        assert chat.choices() == choices, chat.choices()
        expect(chat.t('list')).to_have_count(1)
    assert 'Tiếp tục cuộc trò chuyện' not in json.dumps(server.state(), ensure_ascii=False), 'the resume line is not stored'
    shot(chat, 'resumed')
    chat.undo()
    assert 'H700' in chat.codes()


def resume_restores_only_preference_questions(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    codes = chat.codes()
    chat.swap('H700')
    chat.reload()
    assert chat.asking() is None and chat.codes() == codes, chat.asking()
    chat.say('abc xyz')
    chat.expect_question('intent')
    chat.reload()
    assert chat.asking() is None, chat.asking()
    chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True).last)
    chat.expect_question('path')
    chat.choose('thesis')
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')
    chat.reload()
    chat.expect_question('credits')
    assert chat.stage() == 'chat'
    expect(chat.t('resumed')).to_have_count(1)


def changed_transcript_recomputes(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.swap('H700')
    chat.choose('L110')
    calls = len(server.variants)
    before = server.state()['revision']
    server.academic, server.revision = 'changed-transcript', 'changed-revision'
    chat.reload()
    wait_until(chat.page, lambda: len(server.variants) > calls)
    chat.settle()
    chat.said('(Bảng điểm|Dữ liệu học vụ).{0,20}(đã|vừa) (đổi|thay đổi)')
    assert server.variants[-1]['expected_revision'] == 'changed-revision'
    settings = server.state()['settings']
    assert server.state()['revision'] == server.plan_basis(settings['track'], settings['path']) != before
    assert 'L110' in chat.codes() and 'H700' not in chat.codes(), chat.codes()
    expect(chat.t('old').first).to_be_visible()


def new_data_recalculates_the_later_terms(open_chat):
    """The same list can still leave other courses for later once the transcript changes."""
    server = Server()
    chat = open_chat(server)
    chat.begin()
    codes, asked = chat.codes(), len(server.roads)
    assert asked == 1, server.roads
    server.academic, server.revision = 'changed-transcript', 'changed-revision'
    chat.reload()
    wait_until(chat.page, lambda: len(server.roads) > asked)
    chat.settle()
    assert chat.codes() == codes
    assert server.roads[-1]['expected_revision'] == 'changed-revision', server.roads[-1]


def going_back_asks_what_became_new(open_chat):
    """A light term leaves the credits out; taking that back asks for them before going on."""
    server = Server()
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.choose('light')
    chat.expect_question('topics')
    chat.click(chat.t('step').and_(chat.page.locator('[data-v="priority"]')))
    chat.expect_question('priority')
    chat.choose('balanced')
    chat.expect_question('credits')
    chat.credits(18)
    chat.expect_question('topics')
    chat.skip()
    chat.expect_question('orientation')
    # Changing one answer comes straight back when nothing new applies.
    chat.click(chat.t('step').and_(chat.page.locator('[data-v="studying"]')))
    chat.expect_question('studying')
    chat.answer_studying(())
    chat.expect_question('orientation')
    chat.skip()
    assert server.variants[-1]['max_credits'] == 18 and server.variants[-1]['credit_tolerance'] == 0


def new_sign_in_keeps_the_conversation(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    chat.swap('H700')
    chat.choose('L110')
    listed, stored, calls = chat.codes(), server.state()['revision'], len(server.variants)
    settings = server.state()['settings']
    assert stored == server.plan_basis(settings['track'], settings['path']), stored
    server.revision = 'another-sign-in'  # the same academic data
    chat.reload()
    expect(chat.t('resumed')).to_have_count(1)
    assert chat.codes() == listed and len(server.variants) == calls, chat.codes()
    expect(chat.planner).not_to_contain_text('vừa thay đổi')
    chat.undo()
    assert chat.codes() == first, chat.codes()
    assert server.state()['revision'] == stored


def start_over(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    chat.save()
    plans = copy.deepcopy(server.plans)
    codes = chat.codes()
    dialog = chat.page.locator('[data-t="reset-dialog"]')
    for keep in ('button', 'Escape'):
        chat.click(chat.t('new'))
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text(RESET_TITLE)
        expect(dialog).to_contain_text('Phương án đã lưu vẫn còn')
        expect(dialog.locator('[data-t="reset-no"]')).to_be_focused()
        if keep == 'Escape':
            chat.page.keyboard.press('Escape')
        else:
            dialog.locator('[data-t="reset-no"]').click()
        expect(dialog).to_be_hidden()
        chat.settle()
        assert chat.codes() == codes and server.chat_deletes == []
    chat.click(chat.t('new'))
    chat.click(dialog.locator('[data-t="reset-yes"]'))
    assert server.chat_deletes == [{'academic_year_start': ['2026'], 'semester': ['2']}], server.chat_deletes
    chat.expect_question('studying')
    intro_is_clean(chat)
    assert server.plans == plans
    chat.reload()
    chat.expect_question('studying')


def load_failure_never_starts_over(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    codes, stored = chat.codes(), copy.deepcopy(server.chat())
    for mode in ('fail', 'abort'):
        server.chat_mode = mode
        writes = len(server.chat_writes)
        chat.reload()
        retry = chat.planner.get_by_role('button', name=RETRY)
        expect(retry).to_be_visible()
        expect(chat.t('question')).to_have_count(0)
        expect(chat.t('list')).to_have_count(0)
        assert len(server.chat_writes) == writes and server.chat() == stored, mode
        server.chat_mode = 'ready'
        chat.click(retry)
        assert chat.codes() == codes


def switched_off_module_is_named(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    codes = chat.codes()
    server.chat_mode = 'off'
    chat.reload()
    notice = chat.planner.locator('.rc-notice')
    expect(notice).to_contain_text('Gợi ý môn học đang tạm tắt')
    expect(notice).not_to_contain_text('Kiểm tra mạng')
    server.chat_mode = 'ready'
    chat.click(chat.planner.get_by_role('button', name=RETRY))
    assert chat.codes() == codes


def conflict_loads_the_newer_chat(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    newer = copy.deepcopy(server.chat())
    newer['state']['messages'].append({'who': 'bot', 'text': 'Tin nhắn từ thiết bị khác.'})
    newer['version'] += 5
    server.chats[server.chat_key()] = newer
    chat.drop('H700')
    chat.said(ELSEWHERE)
    chat.said('Tin nhắn từ thiết bị khác')
    assert 'H700' in chat.codes(), 'the newer conversation replaces this one'
    assert server.chat()['version'] >= newer['version']
    chat.drop('I800')
    assert server.state()['removed'] == ['I800'], server.state()['removed']


def save_failure_retries_later(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.begin()
    for mode, code, after in (('fail', 'H700', 'giữ học máy'), ('abort', 'I800', 'thêm pháp luật')):
        server.put_mode = mode
        chat.drop(code)
        assert code not in chat.codes()
        chat.said('[Cc]hưa lưu được')
        server.put_mode = 'ready'
        chat.say(after)
        assert code in server.state()['removed'], server.state()['removed']


# ---------- account, data states, language ----------

def account_change_leaves_nothing(open_chat):
    server = studying_server()
    chat = open_chat(server)
    chat.begin(('B200',))
    chat.say('thêm pháp luật')
    other = copy.deepcopy(server.account)
    other['account'].update(account_id='00000000-0000-4000-8000-000000000009',
                            session_id='00000000-0000-4000-8000-000000000008')
    server.account, server.plans = other, []
    calls, writes = len(server.variants), len(server.chat_writes)
    chat.page.evaluate('() => window.systemAuth.refresh()')
    chat.settle()
    chat.expect_question('studying')
    intro_is_clean(chat)
    expect(chat.t('edit')).to_have_count(0)
    expect(chat.t('old')).to_have_count(0)
    assert not any(checked(chat.option(value)) for value in chat.options())
    assert len(server.variants) == calls and len(server.chat_writes) == writes and server.chat() is None


def session_expiry_clears_the_screen(open_chat):
    for how in ('event', 'response'):
        server = Server()
        chat = open_chat(server)
        chat.begin()
        chat.say('thêm pháp luật')
        if how == 'event':
            chat.page.evaluate("document.dispatchEvent(new Event('workspace:session-expired'))")
        else:
            server.message_mode = 'expired'
            chat.say('câu bất kỳ', settle=False)
        expect(chat.page.locator('#recommendation-planner [data-t="row"]')).to_have_count(0)
        expect(chat.page.locator('#recommendation-planner')).not_to_contain_text(NAMES['M120'])


def data_states(open_chat):
    for mode, text in (('no-source', 'Chưa có bảng điểm'), ('failed', 'Chưa đọc được dữ liệu học vụ'),
                       ('preview', 'Chưa lập kế hoạch được')):
        server = Server()
        server.board_mode = mode
        chat = open_chat(server)
        expect(chat.planner).to_contain_text(text)
        expect(chat.t('question')).to_have_count(0)
        assert server.variants == []
        if mode == 'failed':
            server.board_mode = 'ready'
            chat.planner.get_by_role('button', name=RETRY).click()
            chat.expect_question('studying')


def list_failure_and_empty_list(open_chat):
    server = Server()
    server.mode = 'network'
    chat = open_chat(server)
    chat.settle()
    chat.answer_studying(())
    chat.stop()
    chat.said('Không kết nối được máy chủ')
    server.mode = 'empty'
    chat.click(chat.planner.get_by_role('button', name=RETRY))
    chat.said('Không còn môn nào đủ điều kiện trong kỳ này')
    assert chat.codes() == []
    save = chat.planner.locator('[data-t="save"]:visible')
    if save.count():
        assert save.is_disabled() or save.get_attribute('aria-disabled') == 'true'
    assert server.writes == []


def english(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    click_header_control(chat.page, '[data-language-choice="en"]')
    chat.settle()
    chat.expect_question('studying')
    expect(chat.question()).to_contain_text(re.compile('taking', re.I))
    expect(chat.option('H700')).to_contain_text('English H700')
    chat.not_taking()
    chat.expect_question('path')
    chat.choose('thesis')
    chat.expect_question('priority')
    expect(chat.question().locator('[data-t="skip"]')).to_contain_text('Skip')
    chat.stop()
    expect(chat.row('H700')).to_contain_text('English H700')
    expect(chat.row('H700')).to_contain_text('3 credits')
    expect(chat.row('H700').locator('[data-t="swap"]')).not_to_contain_text('Đổi')
    expect(chat.t('save')).not_to_contain_text('Lưu')
    expect(chat.planner).to_contain_text('Semester 2')
    shot(chat, 'english')
    # Switching back shows the list in Vietnamese; earlier messages keep their language.
    click_header_control(chat.page, '[data-language-choice="vi"]')
    chat.settle()
    expect(chat.row('H700')).to_contain_text(NAMES['H700'])


# ---------- layout, contrast, keyboard ----------

SMALL_CONTROLS = """root => [...root.querySelectorAll('button, input:not([type=checkbox]):not([type=radio]), select, [data-t="option"]')]
  .filter(node => node.getClientRects().length && getComputedStyle(node).visibility !== 'hidden')
  .map(node => [node.dataset.t || node.textContent.trim().slice(0, 40) || node.tagName, node.getBoundingClientRect().height])
  .filter(([, height]) => height < 43.5)"""
TEXT_MARKS = """root => { let n = 0; for (const node of root.querySelectorAll('*')) {
  const own = [...node.childNodes].some(child => child.nodeType === 3 && child.textContent.trim());
  if (own && node.getClientRects().length && !node.closest('[disabled], [aria-disabled="true"], .sr-only, option')) {
    node.dataset.contrast = String(n++); } } return n; }"""


# ---------- studying ahead, the credits slider, one box for each course ----------

INTERNSHIP = named('R150', 'Thực tập thực tế', reasons=missing(['B200']), strict_prerequisites=True)


class InternshipServer(Server):
    def board(self, query):
        board = super().board(query)
        board['courses']['blocked'].append(copy.deepcopy(INTERNSHIP))
        return board


class AlmostDoneServer(Server):
    """22 credits left: 15 next term, then the thesis alone in the last one."""

    def board(self, query):
        board = super().board(query)
        board['progress'] = {'total': {'earned_credits': 98, 'required_credits': 120, 'remaining_credits': 22}}
        board['courses']['eligible'].append({**named('KL99', 'Khóa luận tốt nghiệp', requirement_type='graduation'), 'credits': 7})
        for path in board['selections']['paths']:
            path['course_codes'] = ['KL99']
        return board

    def variants_response(self, payload, codes=None):
        return super().variants_response(payload, WITHOUT_STUDYING if codes is None else codes)


def studying_with_prerequisite_together(open_chat):
    """G600 rests on B200 and both are being taken: by click, by search and by a typed sentence."""
    for way in ('click', 'search', 'typed'):
        server = Server()
        chat = open_chat(server)
        chat.settle()
        question = chat.expect_question('studying')
        if way == 'typed':
            chat.other('mình đang học cơ sở dữ liệu và quản trị dữ liệu lớn')
        else:
            for code, words in (('B200', 'co so du lieu'), ('G600', 'quan tri du lieu lon')):
                if way == 'search':
                    question.locator('[data-t="other"]').fill(words)
                    expect(chat.option(code)).to_be_visible()
                chat.option(code).click()
        assert checked(chat.option('B200')) and checked(chat.option('G600')), way
        chat.done()
        chat.expect_question('path')
        chat.choose('thesis')
        chat.expect_question('priority')
        chat.stop()
        assert server.variants[-1]['in_progress_course_codes'] == ['B200', 'G600'], server.variants[-1]
        assert not {'B200', 'G600'} & set(chat.codes()), (way, chat.codes())


def courses_ahead_and_the_internship(open_chat):
    server = InternshipServer()
    chat = open_chat(server)
    chat.begin()
    first = chat.codes()
    before = chat.text()
    chat.say('thêm thực tập')
    assert chat.codes() == first and NAMES['B200'] in chat.new_text(before), chat.new_text(before)
    before = chat.text()
    chat.say('thêm khai thác dữ liệu')  # rests on H700, which is only in the list
    assert 'K100' in chat.codes(), chat.codes()
    said = [line for line in chat.new_text(before).split('\n') if NAMES['H700'] in line]
    assert len(said) == 1, chat.new_text(before)
    chat.undo()
    assert chat.codes() == first, chat.codes()
    chat.say('thêm khai thác dữ liệu')
    chat.say('18 tín chỉ')
    assert 'K100' in server.variants[-1]['pinned_course_codes'] and 'K100' in chat.codes(), chat.codes()
    chat.save()
    assert 'K100' in server.writes[-1][2]['course_codes'], server.writes[-1]
    chat.reload()
    assert 'K100' in chat.codes(), chat.codes()
    expect(chat.row('K100')).not_to_contain_text('chưa lưu được')
    listed = chat.codes()
    chat.swap('K100')
    chosen = next(value for value in chat.options() if value != 'keep')
    chat.choose(chosen)
    assert 'K100' not in chat.codes() and chosen in chat.codes(), chat.codes()
    chat.undo()
    assert chat.codes() == listed, chat.codes()


BOXES = """nodes => nodes.map(node => { const style = getComputedStyle(node), box = node.getBoundingClientRect();
    return {top: box.top, bottom: box.bottom, style: style.borderTopStyle, color: style.borderTopColor,
        widths: ['Top', 'Right', 'Bottom', 'Left'].map(side => parseFloat(style[`border${side}Width`])),
        radius: parseFloat(style.borderTopLeftRadius),
        cut: [node, ...node.querySelectorAll('*')].some(part => part.clientWidth && part.scrollWidth > part.clientWidth + 1)};
    })"""
MARKS = """root => { const input = root.querySelector('input[type=range]').getBoundingClientRect();
    return [...root.querySelectorAll('[data-t="credits-mark"]')].filter(mark => !mark.hidden).map(mark => {
        const box = mark.getBoundingClientRect();
        return [mark.dataset.v, (box.left + box.width / 2 - input.left - 15) / (input.width - 30)]; }); }"""


def boxed(chat):
    boxes = chat.planner.locator('[data-t="list"] [data-t="row"]').evaluate_all(BOXES)
    assert len(boxes) == len(chat.codes()) and boxes, boxes
    for box in boxes:
        assert box['style'] == 'solid' and min(box['widths']) >= 1 and box['radius'] >= 6, box
        assert not box['color'].endswith(' 0)') and not box['cut'], box
    assert all(8 <= after['top'] - before['bottom'] <= 12 for before, after in zip(boxes, boxes[1:])), boxes


def slider_geometry(chat):
    question = chat.question()
    return [round(question.locator(part).bounding_box()[edge]) for part, edge in
            (('[data-t="credits-slider"]', 'y'), ('[data-t="done"]', 'y'), ('[data-t="credits-frame"]', 'height'))]


def to_credits(chat):
    chat.settle()
    chat.answer_studying(())
    chat.choose('balanced')
    chat.expect_question('credits')
    return chat.question().locator('[data-t="credits-slider"]')


def to_list(chat):
    chat.skip()
    chat.skip()
    expect(chat.t('list')).to_have_count(1)


def credits_from_10_to_30_in_boxes(open_chat):
    for size in (None, 'phone'):
        server = Server()
        chat = open_chat(server, **({'size': size} if size else {}))
        slider = to_credits(chat)
        expect(slider).to_have_attribute('min', '10')
        expect(slider).to_have_attribute('max', '30')
        marks = chat.question().evaluate(MARKS)
        assert [value for value, _ in marks] == ['10', '15', '20', '25', '30'], marks
        assert all(abs(at - (int(value) - 10) / 20) < 0.01 for value, at in marks), marks
        places = []
        for value in (10, 16, 30):
            slider.fill(str(value))
            expect(slider).to_have_value(str(value))
            places.append(slider_geometry(chat))
        assert places[0] == places[1] == places[2], places
        expect(chat.question().locator('[data-t="credits-frame"]')).to_contain_text('22')
        shot(chat, 'slider_30')
        chat.credits(30)
        to_list(chat)
        assert server.variants[-1]['max_credits'] == 30, server.variants[-1]
        totals(chat, 10, 30)
        boxed(chat)
        if not size:
            expect(chat.t('save')).to_be_in_viewport()
            shot(chat, 'boxes_light')
            click_header_control(chat.page, '[data-theme-choice="dark"]')
            boxed(chat)
            shot(chat, 'boxes_dark')
            later = chat.planner.locator('.rc-road-term > summary').first
            if later.count():
                later.click()
                later.scroll_into_view_if_needed()
                shot(chat, 'boxes_later_terms')
        else:
            fits(chat, 'phone boxes')
            expect(chat.t('save')).to_be_in_viewport()
            chat.click(chat.t('view'))
            shot(chat, 'boxes')


def slider_says_what_is_left(open_chat):
    for size in (None, 'phone'):
        server = AlmostDoneServer()
        chat = open_chat(server, **({'size': size} if size else {}))
        slider = to_credits(chat)
        places = []
        for value in (10, 16, 30):
            slider.fill(str(value))
            places.append(slider_geometry(chat))
        assert places[0] == places[1] == places[2], places
        hint = chat.question().locator('.rc-slider-hint')
        expect(hint).to_be_visible()
        expect(hint).to_contain_text('15')
        assert hint.evaluate('node => node.scrollHeight <= parseFloat(getComputedStyle(node).minHeight) + 1'), hint.inner_text()
        shot(chat, 'almost_done_30')
        chat.credits(30)
        to_list(chat)
        assert chat.codes() == WITHOUT_STUDYING, chat.codes()
        # The list does not move, so no sentence may claim that it had to change.
        before = chat.text()
        chat.say('18 tín chỉ')
        assert chat.codes() == WITHOUT_STUDYING and 'phải gọn lại' not in chat.new_text(before), chat.new_text(before)


def fits(chat, where):
    over = chat.page.evaluate('document.documentElement.scrollWidth - innerWidth')
    assert over <= 0, f'{where}: sideways scroll of {over}px'
    small = chat.planner.evaluate(SMALL_CONTROLS)
    assert not small, f'{where}: controls under 44 px: {small}'


def phone_layout(open_chat):
    for size in ('phone', 'small'):
        server = Server()
        chat = open_chat(server, size=size)
        chat.settle()
        fits(chat, f'{size} studying')
        chat.answer_studying(())
        fits(chat, f'{size} priority')
        chat.choose('balanced')
        chat.credits(16)
        fits(chat, f'{size} topics')
        chat.stop()
        fits(chat, f'{size} list')
        expect(chat.t('new')).to_contain_text('Làm mới')
        height = chat.page.viewport_size['height']
        for name in ('save', 'view', 'send'):
            box = chat.t(name).bounding_box()
            assert box and box['y'] >= 0 and box['y'] + box['height'] <= height + 1, (size, name, box)
        box = chat.composer.bounding_box()
        assert box['y'] + box['height'] <= height + 1, (size, box)
        shot(chat, f'{size}_list')
        chat.click(chat.t('choices-toggle'))
        fits(chat, f'{size} choices')
        chat.click(chat.t('choices-toggle'))
        chat.swap('H700')
        fits(chat, f'{size} swap')
        chat.click(chat.t('new'))
        fits(chat, f'{size} reset dialog')
        chat.page.keyboard.press('Escape')
        chat.log.evaluate('node => { node.scrollTop = 0; }')
        chat.click(chat.t('view'))
        seen = chat.log.evaluate("""log => { const a = log.getBoundingClientRect(),
            b = log.querySelector('[data-t="list"]').getBoundingClientRect();
            return Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); }""")
        assert seen > 80, (size, 'the list is not brought into view', seen)


def dark_contrast(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    click_header_control(chat.page, '[data-theme-choice="dark"]')

    def readable(where):
        total = chat.planner.evaluate(TEXT_MARKS)
        assert total > 3, (where, total)
        low = []
        for number in range(total):
            selector = f'#recommendation-planner [data-contrast="{number}"]'
            value = contrast(chat.page, selector)
            if value < 4.5:
                low.append((chat.page.locator(selector).inner_text()[:50], value))
        assert not low, f'{where}: {low}'
        chat.planner.evaluate("root => root.querySelectorAll('[data-contrast]').forEach(n => delete n.dataset.contrast)")

    readable('intro')
    shot(chat, 'dark_intro')
    chat.answer_studying(())
    chat.stop()
    readable('chat')
    shot(chat, 'dark_list')
    chat.swap('H700')
    readable('swap')


def keyboard_only(open_chat):
    server = Server()
    chat = open_chat(server)
    chat.settle()
    page = chat.page

    def reach(locator):
        for _ in range(120):
            if locator.evaluate("""node => { const at = document.activeElement;
                    return at === node || (node.contains(at) && at !== document.body); }"""):
                assert page.evaluate("""() => { const at = document.activeElement, style = getComputedStyle(at);
                    const around = getComputedStyle(at.closest('[data-t="option"], .rc-composer') || at);
                    return style.outlineStyle !== 'none' || style.boxShadow !== 'none' || around.outlineStyle !== 'none'
                      || around.boxShadow !== 'none'; }"""), f'focus is not visible on {locator}'
                return
            page.keyboard.press('Tab')
        raise AssertionError(f'Tab never reaches {locator}')

    def press(locator, key='Enter'):
        reach(locator)
        page.keyboard.press(key)
        chat.settle()

    press(chat.question().get_by_role('button', name=re.compile('Tôi không học môn nào')))
    chat.expect_question('path')
    press(chat.option('thesis'))
    chat.expect_question('priority')
    press(chat.option('balanced'))
    chat.expect_question('credits')
    press(chat.question().locator('[data-t="stop"]'))
    assert chat.stage() == 'chat'
    press(chat.row('H700').locator('[data-t="swap"]'))
    chat.expect_question('swap')
    press(chat.option('L110'))
    assert 'L110' in chat.codes()
    reach(chat.composer)
    page.keyboard.type('bỏ học máy')
    page.keyboard.press('Enter')
    chat.settle()
    assert 'C300' not in chat.codes()
    press(chat.planner.locator('[data-t="undo"]:visible'))
    assert 'C300' in chat.codes()
    press(chat.t('new'))
    expect(page.locator('[data-t="reset-no"]')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('[data-t="reset-dialog"]')).to_be_hidden()


def old_wizard_switch(open_chat):
    server = Server()
    chat = open_chat(server, url='http://127.0.0.1:8000/#recommend')
    chat.expect_question('studying')
    expect(chat.page.locator('#recommendation-workspace')).to_be_hidden()
    chat.page.goto('http://127.0.0.1:8000/?planner=old#recommend')
    expect(chat.page.locator('#recommendation-workspace .rec-question')).to_be_visible()
    expect(chat.planner).to_be_hidden()
    chat.page.goto(URL)
    expect(chat.planner).to_be_visible()


DESKTOP = (
    questions_in_order_and_payload, nothing_answered, skipped_studying_is_said, skip_light_and_track,
    graduation_option_is_asked_and_shown, named_course_answers_the_swap_question,
    production_swap_for_a_course_named_like_a_topic,
    other_confirm_and_no_match, stop_keeps_earlier_answers, leaving_the_questions_resumes_them,
    typed_topic_counts_beyond_the_offered_ones, a_course_left_out_can_be_added, all_required_list_says_so,
    swap_with_alternatives, swap_without_alternatives_and_which, drop_fill_and_undo, kept_course_survives_recompute,
    add_by_chip_and_by_name, undo_restores_settings_and_edit_recomputes, explanations_lookup_and_unknown,
    typed_path_change_reopens_the_question, typed_track_change_without_tracks_is_answered,
    chip_asks_the_questions_in_the_chat, command_during_a_preference_question, message_failures_keep_the_page_usable,
    double_clicks_act_once, failed_calculation_changes_nothing, save_update_conflict_and_unconfirmed,
    save_from_the_chat_box, resume_after_reload, resume_restores_only_preference_questions,
    changed_transcript_recomputes, new_data_recalculates_the_later_terms, going_back_asks_what_became_new,
    new_sign_in_keeps_the_conversation, start_over, load_failure_never_starts_over, switched_off_module_is_named, conflict_loads_the_newer_chat,
    studying_with_prerequisite_together, courses_ahead_and_the_internship, credits_from_10_to_30_in_boxes,
    slider_says_what_is_left,
    save_failure_retries_later, account_change_leaves_nothing, session_expiry_clears_the_screen, data_states,
    list_failure_and_empty_list, english, dark_contrast, keyboard_only, old_wizard_switch,
)
# The phone run repeats the main journeys and adds the layout checks (390 and 360 px).
PHONE = (
    questions_in_order_and_payload, swap_with_alternatives, drop_fill_and_undo, resume_after_reload, start_over,
    english, dark_contrast, phone_layout,
)


def main():
    argv = sys.argv[1:]
    chosen = [item for item in argv if item in ('desktop', 'phone')] or ['desktop', 'phone']
    names = [item for item in argv if item not in chosen]
    for size in chosen:
        run(DESKTOP if size == 'desktop' else PHONE, [size], f'recommendation chat checks ({size})', names)


if __name__ == '__main__':
    main()
