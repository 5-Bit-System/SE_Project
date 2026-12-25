"""The chat stays in step with the academic-data panel, loading states and the dock.

Intercepted, invented data only.
Run: python -B -m tests.frontend.check_recommendation_chat_sync [desktop] [scenario ...]

Carried over from the check of the replaced one-page planner. Old assertions with no meaning
in the chat:
- the "Tùy chỉnh" settings bar and its selects: the graduation option is changed with "Sửa" in the
  "Bạn đã chọn" block at the top of the chat, the other settings by chat;
- the credit stepper output (`.rp-step output`): the stored settings and the request are read instead;
- the study direction select (ai/software/data): replaced by topics and orientation from /options;
- list section titles ("Tự chọn", "Nên học sớm"): the chat list is one flat list;
- the estimate of terms left under the list: the chat has no such line;
- the save bar being sticky while the page scrolls: the chat panel does not scroll the page; the dock
  is checked to stay on screen instead.
"""

import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

from tests.frontend.presentation_fixture import click_header_control
from tests.frontend.recommendation_chat_fixture import (
    CHIP_ASK,
    NAMES,
    PATHS,
    RETRY,
    TECHNICAL,
    Server,
    checked,
    release,
    run,
    studying_server,
    wait_until,
)

LOADING = re.compile('Đang đọc|Đang tải|Loading', re.I)
NO_TRANSCRIPT = 'Chưa có bảng điểm'
UNREADABLE = 'Chưa đọc được dữ liệu học vụ'
UNSAVABLE = re.compile('chưa lưu được môn này|không lưu được môn này', re.I)
# Keeps every text the planner ever showed, even one replaced within the same task.
RECORD_TEXT = """
window.__shown = [];
new MutationObserver(() => {
  const host = document.getElementById('recommendation-planner');
  if (host) window.__shown.push(host.innerText);
}).observe(document, {childList: true, subtree: true, characterData: true});
"""
# Keeps the ticked courses of every studying question ever shown.
RECORD_ASKS = """
window.__askStates = [];
const note = () => {
  const ask = document.querySelector('#recommendation-planner [data-t="question"][data-q="studying"]');
  if (!ask || !ask.querySelector('[data-t="option"]')) return;
  window.__askStates.push([...ask.querySelectorAll('[data-t="option"]')].filter(option => {
    const box = option.querySelector('input[type=checkbox]');
    return box ? box.checked : option.getAttribute('aria-pressed') === 'true';
  }).map(option => option.dataset.v));
};
new MutationObserver(note).observe(document, {childList: true, subtree: true, attributes: true});
"""
# Installed just before an action: notes every unsavable-course warning or disabled Save that appears.
RECORD_BLOCKED = """
() => {
  window.__blocked = [];
  const host = document.getElementById('recommendation-planner');
  const note = () => {
    if (/(chưa|không) lưu được môn này/i.test(host.innerText)) window.__blocked.push('invalid course');
    if (host.querySelector('[data-t="save"]:disabled, [data-t="save"][aria-disabled="true"]')) {
      window.__blocked.push('save disabled');
    }
  };
  new MutationObserver(note).observe(host,
    {childList: true, subtree: true, attributes: true, attributeFilter: ['aria-disabled', 'disabled']});
}
"""


class SyncServer(Server):
    """Like the real API, the context revision follows the selections, and the path changes the result."""

    def __init__(self, track_required=False):
        super().__init__(track_required)
        self.profile_mode = None
        self.held_profile = []
        self.plans_mode = None
        self.held_plans = []
        self.hold_board = None  # Given the graduation path of a board request, says whether to hold it.
        self.held_boards = []

    def context_revision(self, query):
        track = query.get('selected_track_id', [''])[0]
        path = query.get('selected_graduation_path_id', [''])[0]
        return f'{self.revision}-{track}-{path}'

    def pick(self, payload):
        if payload.get('selected_graduation_path_id') == 'courses':
            payload = {**payload, 'excluded_course_codes': [*payload.get('excluded_course_codes', []), 'J900']}
        return super().pick(payload)

    def route(self, route):
        parsed = urlsplit(route.request.url)
        plans = parsed.path == '/me/semester-plans' and route.request.method == 'GET'
        if parsed.path == '/me/profile' and self.profile_mode == 'hold':
            self.held_profile.append(route)
        elif parsed.path == '/me/profile' and self.profile_mode == 'unavailable':
            route.fulfill(status=503, json={'detail': 'temporary'})
        elif parsed.path == '/me/profile' and self.profile_mode == 'abort':
            route.abort('failed')
        elif plans and self.plans_mode == 'hold':
            self.held_plans.append(route)
        elif plans and self.plans_mode == 'unavailable':
            route.fulfill(status=503, json={'detail': 'temporary'})
        elif (parsed.path == '/me/course-status' and self.hold_board
              and self.hold_board(parse_qs(parsed.query).get('selected_graduation_path_id', [''])[0])):
            self.held_boards.append(route)
        else:
            super().route(route)


class AvailabilityServer(SyncServer):
    """Boards can lock a course for one graduation path; the context revision does not change with it."""

    def __init__(self):
        super().__init__()
        self.locked = {}  # graduation path -> (course code, reason kind)

    def board(self, query):
        board = super().board(query)
        path = query.get('selected_graduation_path_id', [''])[0]
        if path in self.locked:
            code, kind = self.locked[path]
            courses = board['courses']
            row = next(item for item in courses['eligible'] if item['code'] == code)
            courses['eligible'].remove(row)
            courses['blocked'].append({**row, 'reasons': [{'kind': kind, 'message': 'synthetic'}]})
        return board


class GroupPeerServer(SyncServer):
    """Offers the other course of C300's elective group beside courses from outside it."""

    def alternative_codes(self, payload):
        taken = {*payload['course_codes'], *payload.get('excluded_course_codes', [])}
        return [code for code in ('D301', 'M120', 'N130', 'P140') if code not in taken]


# ---------- helpers on the page ----------

def panel_path(chat):
    return chat.panel.get_by_label('Nhánh tốt nghiệp', exact=True)


def apply_panel(chat):
    chat.panel.get_by_role('button', name='Áp dụng', exact=True).click()


def apply_path(chat, path):
    chat.open_tools()
    panel_path(chat).select_option(path)
    apply_panel(chat)
    chat.close_tools()


def expect_path(chat, path):
    chat.open_tools()
    actual = {'snapshot': chat.page.evaluate('window.workspacePlanning.snapshot().path'),
              'panel select': panel_path(chat).input_value(),
              'chat state': chat.server.state()['settings']['path']}
    assert set(actual.values()) == {path}, f'expected path {path!r} everywhere, got {actual}'
    # What the chat says its list was made from follows the same selections.
    assert PATHS[path] in chat.choices()['path'], chat.choices()
    state = chat.server.state()
    settings = state['settings']
    assert state['revision'] == chat.server.plan_basis(settings['track'], settings['path']), (settings, state['revision'])
    chat.close_tools()


def chat_path(chat, path):
    """The "Sửa" button of the graduation option in the block of choices."""
    chat.edit('path')
    chat.expect_question('path')
    chat.choose(path)


def wait_request(chat, before, **expected):
    def arrived():
        latest = chat.server.variants[-1] if len(chat.server.variants) > before else {}
        return all(latest.get(key) == value for key, value in expected.items())
    try:
        wait_until(chat.page, arrived)
    except AssertionError:
        raise AssertionError(f'no new variants request with {expected}; new requests: '
                             f'{chat.server.variants[before:]}') from None


def studying_ticks(chat):
    return [value for value in chat.options() if checked(chat.option(value))]


# ---------- scenarios ----------

def panel_path_updates_list(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    assert 'J900' in chat.codes(), chat.codes()
    for path in ('courses', 'thesis', 'courses'):
        before, text = len(server.variants), chat.text()
        apply_path(chat, path)
        wait_request(chat, before, selected_graduation_path_id=path)
        chat.settle()
        assert ('J900' in chat.codes()) == (path == 'thesis'), (path, chat.codes())
        assert chat.new_text(text).strip(), 'the change is said'
        assert 'Tôi lấy lựa chọn từ Dữ liệu học vụ' in chat.new_text(text), chat.new_text(text)
        expect_path(chat, path)


def panel_path_keeps_manual_edit(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    chat.swap('H700')
    chosen = chat.options()[0]
    chat.choose(chosen)
    edited = chat.codes()
    assert chosen in edited and 'H700' not in edited, edited

    before = len(server.variants)
    apply_path(chat, 'courses')
    wait_request(chat, before, selected_graduation_path_id='courses')
    chat.settle()
    payload = server.variants[-1]
    assert payload.get('pinned_course_codes') == [chosen], payload
    assert payload.get('excluded_course_codes') == ['H700'], payload
    after = chat.codes()
    assert chosen in after and 'H700' not in after and after != edited, (edited, after)

    chat.undo()
    assert sorted(chat.codes()) == sorted(edited), (edited, chat.codes())
    expect_path(chat, 'thesis')


def panel_credits_reach_the_chat(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    for typed, applied in (('18', 18), ('5', 10)):
        before = len(server.variants)
        chat.open_tools()
        chat.panel.locator('#course-credit-budget').fill(typed)
        apply_panel(chat)
        chat.close_tools()
        wait_request(chat, before, max_credits=applied)
        chat.settle()
        assert server.state()['settings']['credits'] == applied
    chat.said('từ 10 đến')  # out of range is said, with the number used
    assert all(payload['max_credits'] >= 10 for payload in server.variants), server.variants


def credits_out_of_range_in_the_chat(open_chat):
    server = SyncServer()
    server.sentences['40 tín chỉ'] = {'type': 'credits', 'value': 40}
    chat = open_chat(server)
    chat.begin()
    codes, calls = chat.codes(), len(server.variants)
    chat.say('40 tín chỉ')
    chat.said('10.{0,20}30')  # the range a student may choose
    assert chat.codes() == codes and len(server.variants) == calls
    assert server.state()['settings']['credits'] == 16


def untouched_panel_budget_is_no_choice(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    # A new tab restores the chat; pressing Apply there without editing anything must change nothing.
    chat.page.close()
    chat.open()
    chat.settle()
    codes, calls = chat.codes(), len(server.variants)
    chat.open_tools()
    apply_panel(chat)
    chat.close_tools()
    chat.settle()
    assert chat.codes() == codes and len(server.variants) == calls
    assert server.state()['settings']['credits'] == 16
    assert all(payload['max_credits'] == 16 for payload in server.variants), server.variants


def reasons_are_specific_and_name_assumptions(open_chat):
    chat = open_chat(SyncServer())
    chat.begin(('B200',))
    server = chat.server
    chat.said(f'thường học sau {NAMES["B200"]}, môn bạn đang học')  # the usual order, not a condition
    assert [row['needs'] for row in server.replies[0]['courses'] if row['code'] == 'G600'] == [['B200']], server.replies
    before = chat.text()
    chat.say('vì sao tối ưu hóa')
    assert NAMES['K100'] in chat.new_text(before), chat.new_text(before)
    before = chat.text()
    chat.say('vì sao quản trị dữ liệu lớn')
    assert NAMES['B200'] in chat.new_text(before), chat.new_text(before)
    expect(chat.planner).not_to_contain_text('%')
    expect(chat.planner).not_to_contain_text(TECHNICAL)
    expect(chat.row('G600')).to_contain_text(NAMES['B200'])

    chat.click(chat.planner.get_by_role('button', name=CHIP_ASK, exact=True).last)
    chat.expect_question('path')
    chat.choose('thesis')
    chat.expect_question('priority')
    chat.choose('direction')
    chat.expect_question('credits')
    chat.credits(16)
    chat.option('artificial_intelligence').click()
    chat.done()
    chat.skip()
    assert server.variants[-1]['form_input']['values']['interest_topics'] == ['artificial_intelligence']
    expect(chat.row('C300')).to_contain_text(re.compile('trí tuệ nhân tạo', re.I))
    expect(chat.row('H700')).not_to_contain_text(re.compile('trí tuệ nhân tạo', re.I))

    # Without the course that rests on it, nothing is assumed any more.
    chat.drop('G600')
    before = chat.text()
    chat.say('18 tín chỉ')
    assert 'G600' not in chat.codes()
    after = chat.new_text(before).lower()
    assert 'giả định bạn qua' not in after and 'bạn cần qua' not in after, after
    assert f'thường học sau {NAMES["B200"]}'.lower() not in after, after
    assert not any(row['needs'] for row in server.replies[-1]['courses']), server.replies[-1]


def panel_path_during_the_questions(open_chat):
    chat = open_chat(SyncServer())
    chat.settle()
    chat.expect_question('studying')
    # The panel is opened from the toolbar; if the first visit has none, the panel is still on the page.
    if chat.planner.locator('[data-t="tools"]:visible').count():
        apply_path(chat, 'courses')
    else:
        chat.page.locator('#academic-plan-tools > summary').click()
        panel_path(chat).select_option('courses')
        apply_panel(chat)
    chat.settle()
    assert chat.server.variants == [], chat.server.variants
    chat.expect_question('studying')
    chat.answer_studying(())
    chat.stop()
    assert chat.server.variants[0]['selected_graduation_path_id'] == 'courses', chat.server.variants[0]
    expect_path(chat, 'courses')


def chat_path_button_works(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    before = len(server.variants)
    chat_path(chat, 'courses')
    wait_request(chat, before, selected_graduation_path_id='courses')
    chat.settle()
    assert 'J900' not in chat.codes(), chat.codes()
    expect_path(chat, 'courses')
    for path in ('thesis', 'courses', 'thesis'):
        chat_path(chat, path)
    assert server.variants[-1]['selected_graduation_path_id'] == 'thesis', server.variants[-1]
    assert 'J900' in chat.codes(), chat.codes()
    expect_path(chat, 'thesis')


def track_changed_in_the_panel(open_chat):
    chat = open_chat(SyncServer(track_required=True))
    chat.begin()
    server = chat.server
    before = len(server.variants)
    chat.open_tools()
    chat.panel.locator('.course-status-toolbar select').nth(0).select_option('track-b')
    chat.page.wait_for_timeout(500)
    apply_panel(chat)
    chat.close_tools()
    wait_request(chat, before, selected_track_id='track-b')
    chat.settle()
    assert server.state()['settings']['track'] == 'track-b'
    expect(chat.t('list')).to_have_count(1)


def loading_is_not_missing_transcript(open_chat):
    server = SyncServer()
    server.profile_mode = 'hold'
    chat = open_chat(server, init_script=RECORD_TEXT)
    wait_until(chat.page, lambda: server.held_profile)
    expect(chat.planner).to_contain_text(LOADING)
    chat.page.wait_for_timeout(500)
    expect(chat.planner).not_to_contain_text(NO_TRANSCRIPT)
    server.profile_mode = None
    release(server, server.held_profile)
    chat.expect_question('studying')
    shown = chat.page.evaluate('window.__shown')
    assert any(LOADING.search(text) for text in shown), shown[:3]
    assert not any(NO_TRANSCRIPT in text for text in shown), shown[:3]


def loading_saved_chat_asks_nothing(open_chat):
    server = SyncServer()
    server.chat_mode = 'hold'
    chat = open_chat(server)
    wait_until(chat.page, lambda: server.held_chat)
    chat.page.wait_for_timeout(1000)
    expect(chat.planner).to_contain_text(LOADING)
    expect(chat.t('question')).to_have_count(0)
    assert server.chat_writes == []
    server.chat_mode = 'ready'
    release(server, server.held_chat)
    chat.expect_question('studying')


def missing_transcript_is_said(open_chat):
    server = SyncServer()
    server.board_mode = 'no-source'
    chat = open_chat(server)
    expect(chat.planner).to_contain_text(NO_TRANSCRIPT)
    assert server.variants == []


def profile_failure_can_be_retried(open_chat):
    for mode in ('unavailable', 'abort'):
        server = SyncServer()
        server.profile_mode = mode
        chat = open_chat(server, init_script=RECORD_TEXT)
        expect(chat.planner).to_contain_text(UNREADABLE)
        shown = chat.page.evaluate('window.__shown')
        assert not any(NO_TRANSCRIPT in text for text in shown), (mode, shown[:3])
        server.profile_mode = None
        chat.planner.get_by_role('button', name=RETRY).click()
        chat.expect_question('studying')


def report_button_clear_of_the_dock(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    page = chat.page
    launch = page.locator('.beta-launch')
    failures = []
    for width in (390, 700, 860, 1024, 1211, 1440):
        page.set_viewport_size({'width': width, 'height': 600})
        page.wait_for_timeout(300)
        page.evaluate('scrollTo(0, document.body.scrollHeight)')
        expect(launch).to_be_visible()
        button = launch.bounding_box()
        # From 1200px the list stands beside the chat, so there is nothing to scroll to and no "view" button.
        wide = width >= 1200
        expect(chat.t('view')).to_be_visible(visible=not wide)
        expect(chat.t('side')).to_be_visible(visible=wide)
        for name in ('save', 'send') if wide else ('save', 'view', 'send'):
            box = chat.t(name).bounding_box()
            if not (box['y'] >= 0 and box['y'] + box['height'] <= 601):
                failures.append(f'{width}: {name} is off screen {box}')
            if (box['x'] < button['x'] + button['width'] and button['x'] < box['x'] + box['width']
                    and box['y'] < button['y'] + button['height'] and button['y'] < box['y'] + box['height']):
                failures.append(f'{width}: report button {button} covers {name} {box}')
        overflow = page.evaluate('document.documentElement.scrollWidth - innerWidth')
        if overflow > 0:
            failures.append(f'{width}: horizontal overflow of {overflow}px')
    assert not failures, '\n'.join(failures)


def questions_wait_for_the_saved_plan(open_chat):
    for slow in ('boards', 'plans'):
        server = studying_server(SyncServer())
        if slow == 'boards':
            server.hold_board, held = bool, server.held_boards
        else:
            server.plans_mode, held = 'hold', server.held_plans
        chat = open_chat(server, init_script=RECORD_ASKS)
        wait_until(chat.page, lambda: held)
        chat.page.wait_for_timeout(1000)
        expect(chat.planner).to_contain_text(LOADING)
        states = chat.page.evaluate('window.__askStates')
        assert states == [], (slow, 'asked while held', states)
        server.hold_board, server.plans_mode = None, None
        release(server, held)
        chat.expect_question('studying')
        assert studying_ticks(chat) == ['B200'], (slow, studying_ticks(chat))
        chat.page.wait_for_timeout(500)
        states = chat.page.evaluate('window.__askStates')
        assert states and all(state == ['B200'] for state in states), (slow, states)


def failed_plans_still_ask(open_chat):
    server = studying_server(SyncServer())
    server.plans_mode = 'unavailable'
    chat = open_chat(server, init_script=RECORD_ASKS)
    chat.expect_question('studying')
    chat.page.wait_for_timeout(500)
    assert studying_ticks(chat) == [], studying_ticks(chat)
    states = chat.page.evaluate('window.__askStates')
    assert states and all(state == [] for state in states), states


def later_events_keep_the_question_and_selection(open_chat):
    server = studying_server(SyncServer())
    chat = open_chat(server, init_script=RECORD_TEXT + RECORD_ASKS)
    page = chat.page
    chat.expect_question('studying')
    assert studying_ticks(chat) == ['B200']
    chat.option('B200').click()
    chat.option('H700').click()
    page.wait_for_timeout(500)
    page.evaluate('window.__shown = []; window.__askStates = []')

    server.plans[0]['course_codes'] = ['B200', 'I800']
    server.plans_mode = 'hold'
    page.evaluate("document.dispatchEvent(new Event('workspace:plans-changed'))")
    wait_until(page, lambda: server.held_plans)
    page.wait_for_timeout(500)
    expect(chat.question()).to_be_visible()
    server.plans_mode = None
    release(server, server.held_plans)
    page.wait_for_timeout(500)
    assert studying_ticks(chat) == ['H700'], studying_ticks(chat)

    click_header_control(page, '[data-language-choice="en"]')
    expect(chat.question()).to_contain_text(re.compile('taking', re.I))
    assert studying_ticks(chat) == ['H700'], studying_ticks(chat)
    click_header_control(page, '[data-language-choice="vi"]')
    page.wait_for_timeout(500)
    assert studying_ticks(chat) == ['H700'], studying_ticks(chat)
    shown = page.evaluate('window.__shown')
    assert not any(LOADING.search(text) for text in shown), 'a later event showed the loading notice again'
    states = page.evaluate('window.__askStates')
    assert all(state == ['H700'] for state in states), states


def undo_across_paths_never_marks_courses(open_chat):
    server = AvailabilityServer()
    server.locked['courses'] = ('J900', 'graduation_path_mismatch')
    chat = open_chat(server)
    chat.begin()
    original = chat.codes()
    assert 'J900' in original, original
    before = len(server.variants)
    chat_path(chat, 'courses')
    wait_request(chat, before, selected_graduation_path_id='courses')
    chat.settle()
    assert 'J900' not in chat.codes(), chat.codes()

    calls = len(server.variants)
    server.hold_board = lambda path: path == 'thesis'
    chat.page.evaluate(RECORD_BLOCKED)
    chat.planner.locator('[data-t="undo"]:visible').click()
    wait_until(chat.page, lambda: server.held_boards)
    chat.page.wait_for_timeout(1000)
    assert chat.codes() == original, (original, chat.codes())
    expect(chat.t('list')).not_to_contain_text(UNSAVABLE)
    server.hold_board = None
    release(server, server.held_boards)
    chat.settle()
    assert chat.codes() == original, (original, chat.codes())
    expect_path(chat, 'thesis')
    expect(chat.t('list')).not_to_contain_text(UNSAVABLE)
    blocked = chat.page.evaluate('window.__blocked')
    assert not blocked, sorted(set(blocked))
    assert len(server.variants) == calls, server.variants[calls:]


def new_data_under_another_path_drops_the_steps(open_chat):
    server = SyncServer()
    chat = open_chat(server)
    chat.begin()
    chat.swap('H700')
    chat.choose(chat.options()[0])
    before = len(server.variants)
    chat_path(chat, 'courses')
    wait_request(chat, before, selected_graduation_path_id='courses')
    chat.settle()

    # New academic data arrives while the other option is selected; Undo goes back to the first one.
    server.academic, server.revision = 'changed-transcript', 'changed-revision'
    before, text = len(server.variants), chat.text()
    chat.planner.locator('[data-t="undo"]:visible').click()
    wait_request(chat, before, selected_graduation_path_id='thesis', expected_revision='changed-revision-track-a-thesis'
                 if server.track_required else 'changed-revision--thesis')
    chat.settle()
    assert 'Dữ liệu học vụ của bạn vừa thay đổi' in chat.new_text(text), chat.new_text(text)
    assert len(server.variants) == before + 1, server.variants[before:]
    expect_path(chat, 'thesis')
    expect(chat.planner.locator('[data-t="undo"]:visible')).to_have_count(0)
    assert server.state()['history'] == [], server.state()['history']


def unavailable_course_is_still_marked(open_chat):
    server = AvailabilityServer()
    chat = open_chat(server)
    chat.begin()
    original, calls = chat.codes(), len(server.variants)
    # Same revision, so the stored list is put back and checked against the board of its own path.
    server.locked['thesis'] = ('J900', 'academic_review_required')
    chat.reload()
    expect(chat.row('J900')).to_contain_text(UNSAVABLE)
    assert chat.codes() == original, (original, chat.codes())
    expect(chat.row('H700')).not_to_contain_text(UNSAVABLE)
    assert len(server.variants) == calls, server.variants[calls:]
    save = chat.t('save')
    assert save.is_disabled() or save.get_attribute('aria-disabled') == 'true'


def leaving_an_elective_group_is_said(open_chat):
    chat = open_chat(GroupPeerServer())
    chat.begin()
    note = re.compile('nhóm .{0,3}Tự chọn chuyên sâu.{0,3} (vẫn|còn) thiếu 3 tín chỉ', re.I)
    chat.swap('C300')
    for code in ('M120', 'N130'):
        expect(chat.option(code)).to_contain_text(note)
    expect(chat.option('D301')).to_be_visible()
    expect(chat.option('D301')).not_to_contain_text(note)
    chat.choose('keep')
    chat.swap('H700')
    expect(chat.option('M120')).to_be_visible()
    expect(chat.question()).not_to_contain_text(note)


def saved_plan_deleted_elsewhere(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    chat.save()
    assert server.writes[-1][0] == 'POST'
    server.plans.clear()
    chat.page.evaluate("document.dispatchEvent(new Event('workspace:plans-changed'))")
    chat.settle()
    chat.save()
    if not server.plans:  # The page may first say that the old copy is gone.
        chat.said('không còn')
        chat.save()
    assert len(server.plans) == 1 and server.writes[-1][0] == 'POST', server.writes
    assert 'expected_version' not in server.writes[-1][2]


def saved_plan_opened_in_the_panel_keeps_the_chat(open_chat):
    chat = open_chat(SyncServer())
    chat.begin()
    server = chat.server
    server.plans.append({'id': 'beta', 'version': 1, 'title': 'Phương án Beta', 'academic_year_start': 2027,
                         'semester': 1, 'max_credits': 18, 'selected_track_id': None,
                         'selected_graduation_path_id': 'courses', 'course_codes': ['L110'],
                         'courses': [], 'total_credits': 3, 'program_id': 'synthetic-program',
                         'needs_review': False, 'review_reasons': []})
    chat.reload()
    before = len(server.variants)
    chat.open_tools()
    chat.page.locator('#semester-plan-picker').select_option('beta')
    wait_request(chat, before, selected_graduation_path_id='courses')
    chat.close_tools()
    chat.settle()
    assert server.state()['settings']['path'] == 'courses'
    assert server.state()['settings']['credits'] == 16, "a saved plan's budget is not a target"
    expect(chat.t('list')).to_have_count(1)


SCENARIOS = (
    panel_path_updates_list, panel_path_keeps_manual_edit, panel_credits_reach_the_chat,
    credits_out_of_range_in_the_chat, untouched_panel_budget_is_no_choice,
    reasons_are_specific_and_name_assumptions, panel_path_during_the_questions, chat_path_button_works,
    track_changed_in_the_panel, loading_is_not_missing_transcript, loading_saved_chat_asks_nothing,
    missing_transcript_is_said, profile_failure_can_be_retried, report_button_clear_of_the_dock,
    questions_wait_for_the_saved_plan, failed_plans_still_ask, later_events_keep_the_question_and_selection,
    undo_across_paths_never_marks_courses, new_data_under_another_path_drops_the_steps,
    unavailable_course_is_still_marked, leaving_an_elective_group_is_said,
    saved_plan_deleted_elsewhere, saved_plan_opened_in_the_panel_keeps_the_chat,
)


if __name__ == '__main__':
    run(SCENARIOS, ['desktop'], 'recommendation chat sync checks', sys.argv[1:])
