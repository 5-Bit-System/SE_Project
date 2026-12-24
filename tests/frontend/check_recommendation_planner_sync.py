"""The one-page planner stays in step with the academic-data panel, loading states and the save bar.

Intercepted, invented data only. Run: python -m tests.frontend.check_recommendation_planner_sync
"""

import sys
import traceback
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from tests.frontend.check_recommendation_planner import ROWS, URL, Server, finder, wait_until
from tests.frontend.presentation_fixture import open_plan_tools

LOADING = 'Đang đọc chương trình và bảng điểm'
NO_TRANSCRIPT = 'Chưa có bảng điểm'
UNREADABLE = 'Chưa đọc được dữ liệu học vụ'
ASK = 'bạn đang học dở môn nào?'
SNAPSHOT_PATH = 'window.workspacePlanning.snapshot().path'
# Keeps every notice heading ever inserted, even one replaced within the same task.
RECORD_NOTICES = """
window.__noticeHeadings = [];
new MutationObserver(records => {
  for (const record of records) for (const added of record.addedNodes) {
    if (added.nodeType !== 1) continue;
    const found = added.matches('.rp-notice') ? [added] : [...added.querySelectorAll('.rp-notice')];
    for (const notice of found) window.__noticeHeadings.push(notice.querySelector('h3')?.textContent || '');
  }
}).observe(document, {childList: true, subtree: true});
"""
# Keeps the selected chips of every ask step ever inserted or changed.
RECORD_ASKS = """
window.__askStates = [];
new MutationObserver(records => {
  const asks = new Set();
  for (const record of records) {
    const touched = record.type === 'attributes' ? [record.target] : [record.target, ...record.addedNodes];
    for (const node of touched) {
      if (node.nodeType !== 1) continue;
      const around = node.closest('.rp-ask');
      if (around) asks.add(around);
      if (record.type === 'childList' && node !== record.target) {
        node.querySelectorAll('.rp-ask').forEach(ask => asks.add(ask));
      }
    }
  }
  for (const ask of asks) window.__askStates.push(
    [...ask.querySelectorAll('.rp-chip[aria-pressed="true"]')].map(chip => chip.dataset.key));
}).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['aria-pressed']});
"""
# Installed just before an action: notes every unsavable-course warning or disabled Save that appears.
RECORD_BLOCKED = """
() => {
  window.__blocked = [];
  const note = () => {
    if (document.querySelector('#recommendation-planner .rp-invalid')) window.__blocked.push('invalid course');
    if (document.querySelector('#recommendation-planner [data-key="save"][aria-disabled="true"]')) {
      window.__blocked.push('save disabled');
    }
  };
  new MutationObserver(note).observe(document.getElementById('recommendation-planner'),
    {childList: true, subtree: true, attributes: true, attributeFilter: ['aria-disabled']});
}
"""


class SyncServer(Server):
    """Like the real API, the context revision follows the selections, and the path changes the result."""

    def __init__(self):
        super().__init__()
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

    def board(self, query):
        board = super().board(query)
        board['context_revision'] = self.context_revision(query)
        return board

    def pick(self, payload):
        if payload.get('selected_graduation_path_id') == 'courses':
            payload = {**payload, 'excluded_course_codes': [*payload.get('excluded_course_codes', []), 'J900']}
        return super().pick(payload)

    def route(self, route):
        parsed = urlsplit(route.request.url)
        if parsed.path == '/me/profile' and self.profile_mode == 'hold':
            self.held_profile.append(route)
        elif parsed.path == '/me/profile' and self.profile_mode == 'unavailable':
            route.fulfill(status=503, json={'detail': 'temporary'})
        elif parsed.path == '/me/profile' and self.profile_mode == 'abort':
            route.abort('failed')
        elif parsed.path == '/me/semester-plans' and route.request.method == 'GET' and self.plans_mode == 'hold':
            self.held_plans.append(route)
        elif parsed.path == '/me/semester-plans' and route.request.method == 'GET' and self.plans_mode == 'unavailable':
            route.fulfill(status=503, json={'detail': 'temporary'})
        elif (parsed.path == '/me/course-status' and self.hold_board
              and self.hold_board(parse_qs(parsed.query).get('selected_graduation_path_id', [''])[0])):
            self.held_boards.append(route)
        elif parsed.path == '/me/academic-context':
            route.fulfill(json={'status': 'ready', 'revision': self.context_revision(parse_qs(parsed.query)),
                                'completed_course_codes': ['A100']})
        elif parsed.path == '/me/beta-feedback/config':
            route.fulfill(json={'enabled': True})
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

    def route(self, route):
        if urlsplit(route.request.url).path != '/me/recommendations/alternatives':
            super().route(route)
            return
        payload = route.request.post_data_json
        self.alternatives.append(payload)
        taken = {*payload['course_codes'], *payload.get('excluded_course_codes', [])}
        found = [code for code in ('D301', 'M120', 'N130', 'P140') if code not in taken]
        route.fulfill(json={'context_revision': payload.get('expected_revision', self.revision), 'alternatives':
                            [self.recommended(code, []) for code in found[:payload['count']]]})


def release(server, held):
    while held:
        try:
            server.route(held.pop(0))
        except PlaywrightError:  # The browser already dropped the aborted request.
            pass


def studying_server():
    """A saved plan of the term being studied now, as in check_recommendation_planner."""
    server = SyncServer()
    server.plans.append({'id': 'old', 'version': 3, 'title': 'Đang học', 'semester': 1,
                         'academic_year_start': 2026, 'course_codes': ['B200'], 'courses': [],
                         'total_credits': 3, 'program_id': 'synthetic-program', 'max_credits': 18,
                         'needs_review': False})
    return server


class Screen:
    def __init__(self, browser, server, errors, width=1440, height=1000, init_script=None):
        self.server = server
        self.context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
        self.context.set_default_timeout(8000)
        page = self.page = self.context.new_page()
        page.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('dialog', lambda dialog: dialog.dismiss())
        if init_script:
            page.add_init_script(init_script)
        page.route('**/*', server.route)
        page.goto(URL)
        self.planner = page.locator('#recommendation-planner')
        self.panel = page.locator('#course-planning-panel')
        self.by_key = finder(self.planner)
        self.message = self.planner.locator('.rp-message')

    def codes(self):
        return sorted(self.planner.locator('[data-course]').evaluate_all(
            'nodes => nodes.map(node => node.dataset.course)'))

    def settle(self):
        """Wait until no request is being made and the board and list have stopped changing."""
        previous, quiet = None, 0
        for _ in range(100):
            self.page.wait_for_timeout(100)
            busy = self.planner.locator('.rp-busy').count() or self.page.evaluate(
                'window.workspacePlanning.snapshot().loading')
            current = (len(self.server.variants), self.codes())
            quiet = quiet + 1 if not busy and current == previous else 0
            previous = current
            if quiet >= 7:
                return
        raise AssertionError('the page never settled')

    def start(self):
        self.by_key('none').click()
        expect(self.planner.locator('[data-course]')).to_have_count(6)
        self.settle()

    def open_tools(self):
        if self.page.locator('#academic-plan-tools').get_attribute('open') is None:
            self.planner.locator('[data-key^="tools"]:visible').first.click()
        open_plan_tools(self.page)

    def panel_path(self):
        return self.panel.get_by_label('Nhánh tốt nghiệp', exact=True)

    def apply_panel(self):
        self.panel.get_by_role('button', name='Áp dụng', exact=True).click()

    def apply_path(self, path):
        self.open_tools()
        self.panel_path().select_option(path)
        self.apply_panel()

    def expect_path(self, path):
        actual = {'snapshot': self.page.evaluate(SNAPSHOT_PATH),
                  'planner select': self.planner.locator('#rp-path').input_value(),
                  'panel select': self.panel_path().input_value()}
        assert set(actual.values()) == {path}, f'expected path {path!r} everywhere, got {actual}'

    def wait_request(self, before, **expected):
        def arrived():
            latest = self.server.variants[-1] if len(self.server.variants) > before else {}
            return all(latest.get(key) == value for key, value in expected.items())
        try:
            wait_until(self.page, arrived)
        except AssertionError:
            raise AssertionError(f'no new variants request with {expected}; new requests: '
                                 f'{self.server.variants[before:]}') from None


def panel_path_updates_list(open_screen):
    screen = open_screen(SyncServer())
    screen.start()
    original = screen.codes()
    assert 'J900' in original, original
    for path in ('courses', 'thesis', 'courses'):
        before = len(screen.server.variants)
        screen.apply_path(path)
        screen.wait_request(before, selected_graduation_path_id=path)
        screen.settle()
        assert screen.server.variants[-1]['selected_graduation_path_id'] == path
        screen.expect_path(path)
        assert ('J900' in screen.codes()) == (path == 'thesis'), (path, screen.codes())
        expect(screen.message).to_contain_text('Dữ liệu học vụ')


def panel_path_keeps_manual_edit(open_screen):
    screen = open_screen(SyncServer())
    screen.start()
    screen.by_key('swap:H700').click()
    option = screen.planner.locator('[data-alternative]').first
    expect(option).to_be_visible()
    chosen = option.get_attribute('data-alternative')
    assert chosen in ROWS
    option.locator('button').click()
    screen.settle()
    edited = screen.codes()
    assert chosen in edited and 'H700' not in edited, edited

    before = len(screen.server.variants)
    screen.apply_path('courses')
    screen.wait_request(before, selected_graduation_path_id='courses')
    screen.settle()
    payload = screen.server.variants[-1]
    assert payload.get('pinned_course_codes') == [chosen], payload
    assert payload.get('excluded_course_codes') == ['H700'], payload
    after = screen.codes()
    assert chosen in after and 'H700' not in after and after != edited, (edited, after)
    screen.expect_path('courses')

    screen.message.locator('[data-key="undo"]').click()
    screen.settle()
    assert screen.codes() == edited, (edited, screen.codes())
    screen.expect_path('thesis')


def panel_credits_reach_planner(open_screen):
    screen = open_screen(SyncServer())
    screen.start()
    for typed, applied in (('16', 16), ('5', 14)):
        before = len(screen.server.variants)
        screen.open_tools()
        screen.panel.locator('#course-credit-budget').fill(typed)
        screen.apply_panel()
        screen.wait_request(before, max_credits=applied)
        screen.settle()
        assert screen.server.variants[-1]['max_credits'] == applied
        expect(screen.planner.locator('.rp-step output')).to_have_text(str(applied))
    expect(screen.message).to_contain_text('14')
    assert all(payload['max_credits'] >= 14 for payload in screen.server.variants), screen.server.variants


def untouched_panel_budget_is_no_choice(open_screen):
    screen = open_screen(SyncServer())
    screen.start()
    # A new tab restores the list; pressing Apply there without editing anything must change nothing.
    tab = screen.context.new_page()
    tab.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
    tab.route('**/*', screen.server.route)
    tab.goto(URL)
    screen.page, screen.planner = tab, tab.locator('#recommendation-planner')
    screen.panel, screen.by_key = tab.locator('#course-planning-panel'), finder(screen.planner)
    expect(screen.planner.locator('[data-course]')).to_have_count(6)
    screen.settle()
    screen.open_tools()
    screen.apply_panel()
    screen.settle()
    expect(screen.planner.locator('.rp-step output')).to_have_text('18')
    assert all(payload['max_credits'] == 18 for payload in screen.server.variants), screen.server.variants


def reasons_are_specific_and_name_assumptions(open_screen):
    server = SyncServer()
    recommended = server.recommended
    server.recommended = lambda code, studying: {
        **recommended(code, studying),
        'fits_direction': (code == 'C300') if server.variants[-1]['form_input']['values']['interest_topics'] else None}
    screen = open_screen(server)
    screen.by_key('study:B200').click()
    screen.by_key('go').click()
    expect(screen.planner.locator('[data-course]')).to_have_count(6)
    screen.settle()

    def why(code):
        return screen.planner.locator(f'[data-course="{code}"] .rp-why').inner_text()
    assert 'Phải qua môn này mới học được Khai thác dữ liệu.' in why('E400'), why('E400')
    assert 'Chưa môn nào phải chờ môn này.' in why('H700'), why('H700')
    assert 'còn thiếu 3 tín chỉ, danh sách này bù đủ.' in why('C300') and 'Bạn chưa chọn hướng học, nên 1 môn khác cùng nhóm cũng thay được' in why('C300'), why('C300')
    note, foot = screen.planner.locator('.rp-note'), screen.planner.locator('.rp-footnote')
    expect(note).to_contain_text('1/6 môn trong danh sách chỉ học được nếu bạn qua Cơ sở dữ liệu kỳ này')
    expect(foot).to_contain_text('nếu qua hết môn đang học và học đều 18 tín chỉ mỗi kỳ')
    screen.by_key('why:G600').click()
    expect(screen.planner.locator('[data-course="G600"] .rp-detail')).to_contain_text('còn chờ điểm Cơ sở dữ liệu')
    expect(screen.planner).not_to_contain_text('%')

    before = len(server.variants)
    screen.by_key('settings').click()
    screen.by_key('direction').select_option('ai')
    wait_until(screen.page, lambda: len(server.variants) > before)
    screen.settle()
    assert 'Đúng hướng Trí tuệ nhân tạo.' in why('C300') and 'chưa chọn hướng' not in why('C300'), why('C300')

    # Without the course that rests on it, nothing is assumed any more.
    screen.by_key('drop:G600').click()
    screen.settle()
    expect(screen.planner).not_to_contain_text('chỉ học được nếu bạn qua')


def panel_path_on_ask_step(open_screen):
    screen = open_screen(SyncServer())
    expect(screen.planner).to_contain_text(ASK)
    screen.apply_path('courses')
    screen.page.wait_for_timeout(1000)
    assert screen.server.variants == [], screen.server.variants
    screen.by_key('none').click()
    wait_until(screen.page, lambda: screen.server.variants)
    assert screen.server.variants[0]['selected_graduation_path_id'] == 'courses', screen.server.variants[0]
    screen.settle()
    screen.expect_path('courses')


def planner_path_still_works(open_screen):
    screen = open_screen(SyncServer())
    screen.start()
    screen.open_tools()
    screen.by_key('settings').click()
    before = len(screen.server.variants)
    screen.by_key('path').select_option('courses')
    screen.wait_request(before, selected_graduation_path_id='courses')
    screen.settle()
    screen.expect_path('courses')
    assert 'J900' not in screen.codes(), screen.codes()
    # Quick changes without waiting; the last one differs from where they started.
    for path in ('thesis', 'courses', 'thesis'):
        screen.by_key('path').select_option(path)
    screen.settle()
    assert screen.server.variants[-1]['selected_graduation_path_id'] == 'thesis', screen.server.variants[-1]
    screen.expect_path('thesis')
    assert 'J900' in screen.codes(), screen.codes()


def loading_is_not_missing_transcript(open_screen):
    server = SyncServer()
    server.profile_mode = 'hold'
    screen = open_screen(server, init_script=RECORD_NOTICES)
    wait_until(screen.page, lambda: server.held_profile)
    expect(screen.planner).to_contain_text(LOADING)
    screen.page.wait_for_timeout(500)
    expect(screen.planner).not_to_contain_text(NO_TRANSCRIPT)
    server.profile_mode = None
    while server.held_profile:
        server.route(server.held_profile.pop(0))
    expect(screen.planner).to_contain_text(ASK)
    headings = screen.page.evaluate('window.__noticeHeadings')
    assert any(LOADING in text for text in headings), headings
    assert not any(NO_TRANSCRIPT in text for text in headings), headings


def missing_transcript_is_said(open_screen):
    server = SyncServer()
    server.board_mode = 'no-source'
    screen = open_screen(server)
    expect(screen.planner).to_contain_text(NO_TRANSCRIPT)
    assert server.variants == []


def profile_failure_can_be_retried(open_screen):
    for mode in ('unavailable', 'abort'):
        server = SyncServer()
        server.profile_mode = mode
        screen = open_screen(server, init_script=RECORD_NOTICES)
        expect(screen.planner).to_contain_text(UNREADABLE)
        headings = screen.page.evaluate('window.__noticeHeadings')
        assert not any(NO_TRANSCRIPT in text for text in headings), (mode, headings)
        server.profile_mode = None
        screen.by_key('retry').click()
        expect(screen.planner).to_contain_text(ASK)


def report_button_clear_of_save(open_screen):
    screen = open_screen(SyncServer(), height=600)
    screen.start()
    page = screen.page
    launch = page.locator('.beta-launch')
    failures = []
    for width in (390, 700, 860, 1024, 1211, 1440):
        page.set_viewport_size({'width': width, 'height': 600})
        page.wait_for_timeout(300)
        screen.planner.locator('.rp-list-head').evaluate("node => node.scrollIntoView({block: 'start'})")
        page.wait_for_timeout(100)
        expect(launch).to_be_visible()
        card = screen.planner.locator('.rp-list').bounding_box()
        footer = screen.planner.locator('.rp-footer').bounding_box()
        if not (card['y'] + card['height'] > 600 and footer['y'] + footer['height'] <= 601):
            failures.append(f'{width}: save bar is not stuck (card {card}, footer {footer})')
            continue
        save, button = screen.by_key('save').bounding_box(), launch.bounding_box()
        if (save['x'] < button['x'] + button['width'] and button['x'] < save['x'] + save['width']
                and save['y'] < button['y'] + button['height'] and button['y'] < save['y'] + save['height']):
            failures.append(f'{width}: report button {button} covers Save {save}')
        overflow = page.evaluate('document.documentElement.scrollWidth - innerWidth')
        if overflow > 0:
            failures.append(f'{width}: horizontal overflow of {overflow}px')
    assert not failures, '\n'.join(failures)


def ask_states(screen):
    return screen.page.evaluate('window.__askStates')


def pressed(screen):
    return screen.planner.locator('.rp-chip[aria-pressed="true"]').evaluate_all(
        'nodes => nodes.map(node => node.dataset.key)')


def ask_waits_for_saved_plan(open_screen):
    for slow in ('boards', 'plans'):
        server = studying_server()
        if slow == 'boards':
            server.hold_board, held = bool, server.held_boards
        else:
            server.plans_mode, held = 'hold', server.held_plans
        screen = open_screen(server, init_script=RECORD_ASKS)
        wait_until(screen.page, lambda: held)
        expect(screen.planner).to_contain_text(LOADING)
        screen.page.wait_for_timeout(1000)
        expect(screen.planner).to_contain_text(LOADING)
        assert ask_states(screen) == [], (slow, 'asked while held', ask_states(screen))
        server.hold_board, server.plans_mode = None, None
        release(server, held)
        expect(screen.by_key('study:B200')).to_have_attribute('aria-pressed', 'true')
        screen.page.wait_for_timeout(500)
        states = ask_states(screen)
        assert states and all(state == ['study:B200'] for state in states), (slow, states)


def failed_plans_still_ask(open_screen):
    server = studying_server()
    server.plans_mode = 'unavailable'
    screen = open_screen(server, init_script=RECORD_ASKS)
    expect(screen.planner).to_contain_text(ASK)
    screen.page.wait_for_timeout(500)
    assert pressed(screen) == [], pressed(screen)
    states = ask_states(screen)
    assert states and all(state == [] for state in states), states


def later_events_keep_the_ask_step(open_screen):
    server = studying_server()
    screen = open_screen(server, init_script=RECORD_NOTICES + RECORD_ASKS)
    page = screen.page
    expect(screen.by_key('study:B200')).to_have_attribute('aria-pressed', 'true')
    screen.by_key('study:B200').click()
    screen.by_key('study:H700').click()
    expect(screen.by_key('study:H700')).to_have_attribute('aria-pressed', 'true')
    page.wait_for_timeout(500)
    page.evaluate('window.__noticeHeadings = []; window.__askStates = []')

    server.plans[0]['course_codes'] = ['B200', 'I800']
    server.plans_mode = 'hold'
    page.evaluate("document.dispatchEvent(new Event('workspace:plans-changed'))")
    wait_until(page, lambda: server.held_plans)
    page.wait_for_timeout(500)
    expect(screen.planner.locator('.rp-ask')).to_be_visible()
    server.plans_mode = None
    release(server, server.held_plans)
    page.wait_for_timeout(500)
    assert pressed(screen) == ['study:H700'], pressed(screen)

    page.locator('[data-language-choice="en"]').click()
    expect(screen.planner.locator('.rp-ask')).to_contain_text('Which courses are you taking now')
    assert pressed(screen) == ['study:H700'], pressed(screen)
    page.locator('[data-language-choice="vi"]').click()
    expect(screen.planner).to_contain_text(ASK)
    page.wait_for_timeout(500)
    assert pressed(screen) == ['study:H700'], pressed(screen)
    headings = page.evaluate('window.__noticeHeadings')
    assert not any(LOADING in text or 'Loading your curriculum' in text for text in headings), headings
    states = ask_states(screen)
    assert all(state == ['study:H700'] for state in states), states


def undo_across_paths_never_marks_courses(open_screen):
    server = AvailabilityServer()
    server.locked['courses'] = ('J900', 'graduation_path_mismatch')
    screen = open_screen(server)
    screen.start()
    original = screen.codes()
    assert 'J900' in original, original
    screen.by_key('settings').click()
    before = len(server.variants)
    screen.by_key('path').select_option('courses')
    screen.wait_request(before, selected_graduation_path_id='courses')
    screen.settle()
    assert 'J900' not in screen.codes(), screen.codes()

    calls = len(server.variants)
    server.hold_board = lambda path: path == 'thesis'
    screen.page.evaluate(RECORD_BLOCKED)
    screen.message.locator('[data-key="undo"]').click()
    wait_until(screen.page, lambda: server.held_boards)
    screen.page.wait_for_timeout(1000)
    assert screen.codes() == original, (original, screen.codes())
    expect(screen.planner.locator('.rp-invalid')).to_have_count(0)
    expect(screen.by_key('save')).not_to_have_attribute('aria-disabled', 'true')
    server.hold_board = None
    release(server, server.held_boards)
    screen.settle()
    assert screen.codes() == original, (original, screen.codes())
    screen.expect_path('thesis')
    expect(screen.planner.locator('.rp-invalid')).to_have_count(0)
    expect(screen.by_key('save')).not_to_have_attribute('aria-disabled', 'true')
    blocked = screen.page.evaluate('window.__blocked')
    assert not blocked, sorted(set(blocked))
    assert len(server.variants) == calls, server.variants[calls:]


def unavailable_course_is_still_marked(open_screen):
    server = AvailabilityServer()
    screen = open_screen(server)
    screen.start()
    original, calls = screen.codes(), len(server.variants)
    # Same revision, so the stored list is put back and checked against the board of its own path.
    server.locked['thesis'] = ('J900', 'academic_review_required')
    screen.page.reload()
    expect(screen.planner.locator('[data-course="J900"] .rp-invalid')).to_be_visible()
    screen.settle()
    assert screen.codes() == original, (original, screen.codes())
    expect(screen.planner.locator('.rp-invalid')).to_have_count(1)
    expect(screen.by_key('save')).to_have_attribute('aria-disabled', 'true')
    assert len(server.variants) == calls, server.variants[calls:]


def elective_wording_and_other_group_note(open_screen):
    server = GroupPeerServer()
    screen = open_screen(server)
    screen.start()
    titles = screen.planner.locator('.rp-section').all_text_contents()
    assert 'Tự chọn' in titles and not any(title.startswith('Tự chọn,') for title in titles), titles

    note = 'Khác nhóm: sau khi đổi, nhóm “Tự chọn chuyên sâu” vẫn còn thiếu 3 tín chỉ.'
    screen.by_key('swap:C300').click()
    course = screen.planner.locator('[data-course="C300"]')
    expect(course.locator('[data-alternative]')).to_have_count(3)
    for code in ('M120', 'N130'):
        expect(course.locator(f'[data-alternative="{code}"]')).to_contain_text(note)
    expect(course.locator('[data-alternative="D301"]')).to_be_visible()
    expect(course.locator('[data-alternative="D301"]')).not_to_contain_text('Khác nhóm')

    screen.by_key('swap:H700').click()
    required = screen.planner.locator('[data-course="H700"]')
    expect(required.locator('[data-alternative="M120"]')).to_be_visible()
    expect(required).not_to_contain_text('Khác nhóm')


SCENARIOS = (
    ('graduation path applied in the academic-data panel updates the list, both ways', panel_path_updates_list),
    ('applying a path keeps a manual swap, and Undo restores list and path', panel_path_keeps_manual_edit),
    ('credit budget from the panel reaches the planner and is clamped with a message', panel_credits_reach_planner),
    ('an untouched panel budget does not change the target', untouched_panel_budget_is_no_choice),
    ('reasons are specific and name what they assume', reasons_are_specific_and_name_assumptions),
    ('path applied on the ask step is used by the first request', panel_path_on_ask_step),
    ('path chosen in the planner settings, including quick changes', planner_path_still_works),
    ('loading never says the transcript is missing', loading_is_not_missing_transcript),
    ('a missing transcript is still reported', missing_transcript_is_said),
    ('a failed profile read says so and can be retried', profile_failure_can_be_retried),
    ('the report button never covers Save and nothing overflows', report_button_clear_of_save),
    ('the ask step is never shown before the saved plan preselects its courses', ask_waits_for_saved_plan),
    ('failed saved plans still lead to the ask step, with nothing selected', failed_plans_still_ask),
    ('later plan and language events keep the ask step and the selection', later_events_keep_the_ask_step),
    ('Undo across graduation options never marks a course while the board catches up',
     undo_across_paths_never_marks_courses),
    ('a course unavailable on the matching board is still marked', unavailable_course_is_still_marked),
    ('elective wording, and leaving an elective group is said when swapping', elective_wording_and_other_group_note),
)


def main():
    errors, failed = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        for title, scenario in SCENARIOS:
            screens = []

            def open_screen(server, **options):
                # One context at a time keeps memory low.
                while screens:
                    screens.pop().context.close()
                screens.append(Screen(browser, server, errors, **options))
                return screens[-1]

            seen = len(errors)
            try:
                scenario(open_screen)
                assert len(errors) == seen, f'page errors: {errors[seen:]}'
                print(f'passed: {title}', flush=True)
            except Exception:
                failed.append(title)
                print(f'FAILED: {title}', flush=True)
                traceback.print_exc()
            finally:
                for screen in screens:
                    screen.context.close()
        browser.close()

    if failed or errors:
        print(f'{len(failed)} scenario(s) failed; page errors: {errors}')
        sys.exit(1)
    print('recommendation planner sync checks passed')


if __name__ == '__main__':
    main()
