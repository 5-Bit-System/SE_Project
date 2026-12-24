"""One-page planner against intercepted, invented data; no VNU, model or DB calls.

Run: python -m tests.frontend.check_recommendation_planner [screenshot-directory]
"""

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.check_course_status import course
from tests.frontend.presentation_fixture import click_header_control, common_route

URL = 'http://127.0.0.1:8000/?planner=new#recommend'
HTML_NAME = '<img src=x onerror=alert(1)>'
GROUP = {'id': 'ai-choice', 'name': 'Tự chọn chuyên sâu', 'required_credits': 3,
         'earned_credits': 0, 'remaining_credits': 3}


def missing(*clauses):
    return [{'kind': 'missing_prerequisites', 'message': 'synthetic',
             'missing_prerequisites': [list(clause) for clause in clauses]}]


def named(code, name, **changes):
    return course(code, name, 3, name_en=f'English {code}', **changes)


ELIGIBLE = [
    named('B200', 'Cơ sở dữ liệu'),
    named('C300', 'Học máy', requirement_type='elective', groups=[GROUP]),
    named('D301', 'Thị giác máy tính', requirement_type='elective', groups=[GROUP]),
    named('E400', HTML_NAME),
    named('H700', 'Tối ưu hóa'),
    named('I800', 'Giải tích số'),
    named('J900', 'Xác suất thống kê'),
    named('L110', 'Tư tưởng Hồ Chí Minh'),
    named('M120', 'Pháp luật đại cương'),
    named('N130', 'Phương pháp nghiên cứu khoa học'),
    named('P140', 'Lập trình song song'),
]
BLOCKED = [
    named('G600', 'Quản trị dữ liệu lớn', reasons=missing(['B200'])),
    named('K100', 'Khai thác dữ liệu', reasons=missing(['E400'])),
]
ROWS = {row['code']: row for row in [*ELIGIBLE, *BLOCKED]}
NAMES = {code: row['name'] for code, row in ROWS.items()}
ORDER = ['C300', 'G600', 'E400', 'H700', 'I800', 'J900', 'L110', 'M120', 'N130', 'P140', 'B200', 'D301']


class Server:
    def __init__(self, track_required=False):
        self.account = session_payload()
        self.track_required = track_required
        self.plans, self.variants, self.alternatives, self.writes, self.held = [], [], [], [], []
        self.mode = 'ready'
        self.board_mode = 'ready'
        self.source = {'subject': 'synthetic-only', 'profile': {'program': 'Chương trình minh họa', 'cohort': '68'},
                       'snapshot': {'digest': 'synthetic-snapshot', 'completeness': 'complete', 'attempts': [],
                                    'source_summary': [['Điểm trung bình tích lũy hệ 4', '3,45']]}}
        self.revision = 'synthetic-revision'

    def recommended(self, code, studying):
        row = ROWS[code]
        return {'code': code, 'name': row['name'], 'name_en': row['name_en'], 'credits': 3,
                'reason': 'VERY LONG TECHNICAL REASON that must never be shown', 'match_score_pct': 80,
                'requirement_type': row['requirement_type'],
                'group_name': GROUP['name'] if row['groups'] else None,
                'needs_in_progress': [{'code': 'B200', 'name': NAMES['B200'], 'name_en': 'English B200'}]
                if code == 'G600' and 'B200' in studying else [],
                'unlocks': [{'code': 'K100', 'name': NAMES['K100'], 'name_en': 'English K100'}] if code == 'E400' else []}

    def pick(self, payload):
        studying = payload.get('in_progress_course_codes', [])
        excluded = payload.get('excluded_course_codes', [])
        chosen, grouped = [], False
        for code in [*payload.get('pinned_course_codes', []), *ORDER]:
            if code in chosen or code in excluded or code in studying:
                continue
            if code == 'G600' and 'B200' not in studying:
                continue
            if ROWS[code]['groups']:
                if grouped:
                    continue
                grouped = True
            if (len(chosen) + 1) * 3 > payload['max_credits']:
                break
            chosen.append(code)
        return chosen

    def variants_response(self, payload, codes=None):
        studying = payload.get('in_progress_course_codes', [])
        (variant,) = payload['variants']
        return {'context_revision': payload['expected_revision'], 'in_progress_course_codes': studying, 'variants': {
            variant: {'context_revision': payload['expected_revision'], 'warnings':
                      ['Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.'],
                      'recommendations': [self.recommended(code, studying)
                                          for code in (self.pick(payload) if codes is None else codes)]}}}

    def board(self, query):
        track_ok = not self.track_required or bool(query.get('selected_track_id'))
        ready = track_ok and bool(query.get('selected_graduation_path_id'))
        board = {
            'status': 'ready' if ready else 'partial', 'can_plan': ready, 'program_id': 'synthetic-program',
            'program_name': 'Chương trình minh họa', 'context_revision': self.revision, 'plan_basis': 'a' * 64,
            'blocking_reasons': [] if ready else ['graduation_selection_required'],
            'selections': {'track_required': self.track_required, 'path_required': True,
                           'tracks': [{'id': 'track-a', 'name': 'Toán ứng dụng tính toán'}],
                           'paths': [{'id': 'thesis', 'name': 'Khóa luận tốt nghiệp', 'allowed_track_ids': []},
                                     {'id': 'courses', 'name': 'Học phần thay thế', 'allowed_track_ids': []}]},
            'courses': {'completed': [named('A100', 'Môn nền tảng')],
                        'eligible': copy.deepcopy(ELIGIBLE), 'blocked': copy.deepcopy(BLOCKED)},
            'progress': {'total': {'earned_credits': 55, 'required_credits': 120, 'remaining_credits': 65}},
            'plan': {'course_codes': [], 'max_credits': int(query.get('max_credits', ['20'])[0])},
        }
        if self.board_mode == 'preview':
            board.update(preview_only=True, can_plan=False, status='partial', blocking_reasons=['catalog_unverified'])
        return board

    def route(self, route):
        request = route.request
        parsed = urlsplit(request.url)
        path, query = parsed.path, parse_qs(parsed.query)
        if path == '/auth/session':
            route.fulfill(json=self.account)
        elif path == '/me/profile':
            route.fulfill(json=self.source if self.board_mode != 'no-source'
                          else {'subject': None, 'profile': {}, 'snapshot': None})
        elif path == '/me/course-status':
            if self.board_mode == 'failed':
                route.fulfill(status=503, json={'detail': 'temporary'})
            else:
                route.fulfill(json=self.board(query))
        elif path == '/courses':
            route.fulfill(json=[])
        elif path == '/me/academic-context':
            route.fulfill(json={'status': 'ready', 'revision': self.revision, 'completed_course_codes': ['A100']})
        elif path == '/me/study-intent':
            route.fulfill(json={'shared_intent': None})
        elif path == '/me/recommendations/variants':
            assert request.headers['x-csrf-token'] == 'synthetic-browser-csrf'
            payload = request.post_data_json
            self.variants.append(payload)
            if self.mode == 'hold':
                self.held.append((route, payload))
            elif self.mode == 'network':
                route.abort('failed')
            elif self.mode == 'empty':
                body = self.variants_response(payload, codes=[])
                next(iter(body['variants'].values()))['warnings'] = ['Không còn môn nào đủ điều kiện trong kỳ này.']
                route.fulfill(json=body)
            else:
                route.fulfill(json=self.variants_response(payload))
        elif path == '/me/recommendations/alternatives':
            payload = request.post_data_json
            self.alternatives.append(payload)
            assert ('replace_code' in payload) != ('fill_credits' in payload)
            taken = {*payload['course_codes'], *payload.get('excluded_course_codes', []),
                     *payload.get('in_progress_course_codes', [])}
            found = [code for code in ORDER if code not in taken and code != 'G600' and not ROWS[code]['groups']]
            studying = payload.get('in_progress_course_codes', [])
            route.fulfill(json={'context_revision': self.revision, 'alternatives':
                                [self.recommended(code, studying) for code in found[:payload['count']]]})
        elif path == '/me/semester-plans' and request.method == 'GET':
            route.fulfill(json={'plans': self.plans})
        elif path.startswith('/me/semester-plans'):
            payload = request.post_data_json
            self.writes.append((request.method, path, payload))
            if request.method == 'POST':
                plan = {**payload, 'id': f'plan-{len(self.plans) + 1}', 'version': 1}
                self.plans.append(plan)
            else:
                plan = next(item for item in self.plans if path.endswith(item['id']))
                if plan['version'] != payload['expected_version']:
                    route.fulfill(status=409, json={'detail': 'semester_plan_conflict'})
                    return
                plan.update(payload, version=plan['version'] + 1)
            plan.update(courses=[ROWS[code] for code in plan['course_codes']], needs_review=False,
                        total_credits=3 * len(plan['course_codes']), program_id='synthetic-program')
            route.fulfill(status=201 if request.method == 'POST' else 200, json=plan)
        elif not common_route(route):
            route.abort()


def wait_until(page, condition):
    # Intercepted requests are only handled while the page is being waited on.
    for _ in range(100):
        if condition():
            return
        page.wait_for_timeout(100)
    raise AssertionError('condition not reached')


def finder(planner):
    def by_key(key):
        return planner.locator(f'[data-key="{key}"]')
    return by_key


def main():
    shots = Path(sys.argv[1] if len(sys.argv) > 1 else 'backups/recommendation_planner_browser')
    shots.mkdir(parents=True, exist_ok=True)
    errors, dialogs = [], []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)

        def open_page(server, width=1440, height=1000, url=URL):
            context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
            page = context.new_page()
            page.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
            page.route('**/*', server.route)
            page.goto(url)
            return context, page

        def shot(page, name, full=True):
            page.screenshot(path=str(shots / f'{name}.png'), full_page=full)

        server = Server()
        # A saved plan of the term being studied now preselects its courses.
        server.plans.append({'id': 'old', 'version': 3, 'title': 'Đang học', 'semester': 1,
                             'academic_year_start': 2026, 'course_codes': ['B200'], 'courses': [],
                             'total_credits': 3, 'program_id': 'synthetic-program', 'max_credits': 18,
                             'needs_review': False})
        context, page = open_page(server)
        planner = page.locator('#recommendation-planner')
        items = planner.locator('[data-course]')

        def codes():
            return items.evaluate_all('nodes => nodes.map(node => node.dataset.course)')

        by_key = finder(planner)
        total = planner.locator('.rp-footer .rp-total')

        def focused():
            return page.evaluate('document.activeElement?.dataset.key || ""')


        # Ask step.
        expect(planner).to_contain_text('Học kỳ này (HK1 2026–2027) bạn đang học dở môn nào?')
        expect(page.locator('#recommendation-workspace')).to_be_hidden()
        expect(by_key('study:B200')).to_have_attribute('aria-pressed', 'true')
        expect(by_key('study:G600')).to_have_count(0)
        assert server.variants == []
        by_key('ask-search').fill('co so du lieu')
        expect(planner.locator('.rp-chip')).to_have_count(1)
        by_key('ask-search').fill('toi uu')
        expect(by_key('study:H700')).to_be_visible()
        by_key('ask-search').fill('')
        shot(page, '1440_light_ask')
        # Selecting a course must not move any other one, or the next click hits the wrong course.
        places = '() => [...document.querySelectorAll(".rp-chip")].map(e => [e.title, e.offsetLeft, e.offsetTop, e.offsetWidth])'
        placed = page.evaluate(places)
        by_key('study:H700').click()
        expect(by_key('study:H700')).to_have_attribute('aria-pressed', 'true')
        assert page.evaluate(places) == placed
        by_key('study:H700').click()
        expect(by_key('study:H700')).to_have_attribute('aria-pressed', 'false')
        by_key('go').click()

        # One variant, in progress, chosen graduation option.
        expect(items).to_have_count(6)
        payload = server.variants[-1]
        assert list(payload['variants']) == ['balanced'] and payload['primary_variant'] == 'balanced'
        assert payload['in_progress_course_codes'] == ['B200']
        assert payload['max_credits'] == 18 and payload['selected_graduation_path_id'] == 'thesis'
        assert 'pinned_course_codes' not in payload and 'excluded_course_codes' not in payload
        first = codes()
        assert first == ['E400', 'G600', 'H700', 'I800', 'J900', 'C300'], first
        expect(total).to_have_text('18 tín chỉ')
        expect(by_key('more')).to_be_hidden()
        by_key('settings').click()
        expect(by_key('priority:direction')).to_be_disabled()
        by_key('add-open').click()
        assert focused() == 'add-search'
        expect(planner.locator('.rp-list-head h3')).to_have_text('6 môn nên đăng ký')
        expect(planner.locator('[data-course="G600"]')).to_contain_text('Giả định bạn qua Cơ sở dữ liệu đang học; nếu trượt thì chưa đăng ký được.')
        expect(planner.locator('[data-course="C300"]')).to_have_count(1)
        expect(planner).not_to_contain_text('VERY LONG TECHNICAL REASON')
        expect(planner).to_contain_text(HTML_NAME)
        assert planner.locator('img').count() == 0
        expect(planner.locator('.rp-footnote')).to_be_visible()
        expect(planner.locator('.rp-footnote')).to_contain_text(
            'Chưa biết môn nào sẽ mở lớp, hãy xem lịch của trường khi đăng ký.')
        shot(page, '1440_light_list')

        by_key('why:E400').click()
        expect(planner.locator('[data-course="E400"] .rp-detail')).to_contain_text('Khai thác dữ liệu')
        by_key('why:E400').click()
        expect(planner.locator('.rp-detail')).to_have_count(0)

        # Locked courses cannot be added; the plan's own courses never unlock others.
        by_key('add-search').fill('khai thac')
        expect(planner.locator('[data-locked="K100"]')).to_contain_text('Cần học xong')
        expect(by_key('add:K100')).to_have_count(0)
        by_key('add-search').fill('')

        # Swap touches one course.
        by_key('swap:H700').click()
        expect(planner.locator('[data-course="H700"] [data-alternative]')).to_have_count(3)
        request = server.alternatives[-1]
        assert request['replace_code'] == 'H700' and sorted(request['course_codes']) == sorted(first) and request['count'] == 3
        assert request['ranking_weights'] and request['in_progress_course_codes'] == ['B200']
        shot(page, '1440_light_swap')
        by_key('choose:L110').click()
        assert sorted(codes()) == ['C300', 'E400', 'G600', 'I800', 'J900', 'L110']
        expect(planner.locator('[data-course="L110"]')).to_contain_text('Bạn chọn')
        assert focused() == 'swap:L110'
        by_key('undo').click()
        assert codes() == first

        # Drop, gap, undo.
        by_key('drop:E400').click()
        assert codes() == ['G600', 'H700', 'I800', 'J900', 'C300']
        assert focused() == 'drop:G600'
        expect(planner.locator('.rp-gap')).to_have_text('Còn thiếu 3 tín chỉ')
        expect(planner.locator('.rp-message')).to_contain_text('1 môn khác sẽ phải chờ môn này')
        expect(planner.locator('.rp-gap [data-option]')).to_have_count(0)
        expect(planner.locator('[data-key^="fill:"]')).to_have_count(2)
        assert server.alternatives[-1]['fill_credits'] == 3
        assert server.alternatives[-1]['excluded_course_codes'] == ['E400']
        shot(page, '1440_light_gap')
        by_key('undo').click()
        assert codes() == first
        expect(planner.locator('.rp-gap')).to_have_count(0)

        # Add past the budget, then keep the chosen course across a settings change.
        by_key('drop:J900').click()
        by_key('add-search').fill('phap luat')
        by_key('add:M120').click()
        assert 'M120' in codes() and focused() == 'add-search'
        by_key('add-search').fill('')
        by_key('priority:graduation').click()
        expect(planner.locator('.rp-message')).to_contain_text('Danh sách')
        expect(by_key('priority:graduation')).to_have_attribute('aria-pressed', 'true')
        payload = server.variants[-1]
        assert list(payload['variants']) == ['graduation']
        assert payload['pinned_course_codes'] == ['M120'] and payload['excluded_course_codes'] == ['J900']
        assert 'M120' in codes()
        assert focused() == 'priority:graduation'

        # Rapid clicks: one request per pause, and only the last answer applies.
        server.mode = 'hold'
        before = len(server.variants)
        for _ in range(3):
            by_key('more').click()
        page.wait_for_function('() => document.querySelector(".rp-step output").textContent === "21"')
        wait_until(page, lambda: len(server.held) >= 1)
        assert len(server.variants) == before + 1
        expect(planner.locator('.rp-busy')).to_be_visible()
        expect(items.first).to_be_visible()
        by_key('more').click()
        wait_until(page, lambda: len(server.held) >= 2)
        stale, latest = server.held[0], server.held[-1]
        assert latest[1]['max_credits'] == 22
        latest[0].fulfill(json=server.variants_response(latest[1], codes=['H700', 'I800']))
        expect(items).to_have_count(2)
        try:
            stale[0].fulfill(json=server.variants_response(stale[1]))
        except Exception:  # The browser already dropped the aborted request.
            pass
        page.wait_for_timeout(300)
        assert codes() == ['H700', 'I800']
        expect(by_key('more')).to_be_disabled()
        server.mode, server.held = 'ready', []
        by_key('undo').click()
        expect(by_key('priority:graduation')).to_have_attribute('aria-pressed', 'true')
        expect(planner.locator('.rp-step output')).to_have_text('18')
        assert 'M120' in codes()

        # Save once, then update the same plan.
        by_key('save').click()
        expect(by_key('save')).to_have_text('Đã lưu')
        method, path, body = server.writes[-1]
        assert method == 'POST' and sorted(body['course_codes']) == sorted(codes()) and body['expected_basis'] == 'a' * 64
        assert body['title'] == 'Kế hoạch HK2 2026–2027' and body['semester'] == 2 and body['academic_year_start'] == 2026
        assert body['in_progress_course_codes'] == ['B200'] and 'expected_version' not in body
        shot(page, '1440_light_saved')
        by_key('drop:I800').click()
        expect(by_key('save')).to_have_text('Lưu danh sách')
        by_key('save').click()
        expect(by_key('save')).to_have_text('Đã lưu')
        method, path, body = server.writes[-1]
        assert method == 'PUT' and path == '/me/semester-plans/plan-2' and body['expected_version'] == 1

        # Reload restores without asking or recomputing.
        kept, calls = codes(), len(server.variants)
        page.reload()
        expect(by_key('save')).to_have_text('Đã lưu')
        assert codes() == kept and len(server.variants) == calls
        by_key('drop:C300').click()
        by_key('save').click()
        expect(by_key('save')).to_have_text('Đã lưu')
        assert server.writes[-1][0] == 'PUT' and server.writes[-1][2]['expected_version'] == 2
        assert len(server.plans) == 2

        # Changed academic data rebuilds the list instead of restoring it.
        server.revision = 'changed-revision'
        calls = len(server.variants)
        page.reload()
        wait_until(page, lambda: len(server.variants) > calls)
        expect(items.first).to_be_visible()

        # Dark and English.
        page.locator('[data-theme-choice="dark"]').click()
        shot(page, '1440_dark_list')
        page.locator('[data-language-choice="en"]').click()
        expect(planner).to_contain_text('What to take in Semester 2, 2026–2027')
        expect(planner.locator('[data-course]').first).to_contain_text('English ')
        expect(by_key('save')).to_be_visible()
        shot(page, '1440_dark_english')
        page.locator('[data-language-choice="vi"]').click()
        page.locator('[data-theme-choice="light"]').click()

        # Another account never sees the first one's list.
        other = copy.deepcopy(server.account)
        other['account'].update(account_id='00000000-0000-4000-8000-000000000009',
                                session_id='00000000-0000-4000-8000-000000000008')
        server.account, server.plans = other, []
        calls = len(server.variants)
        page.evaluate('() => window.systemAuth.refresh()')
        expect(planner).to_contain_text('Học kỳ này (HK1 2026–2027) bạn đang học dở môn nào?')
        expect(items).to_have_count(0)
        expect(planner.locator('.rp-chip[aria-pressed="true"]')).to_have_count(0)
        expect(by_key('go')).to_be_disabled()
        assert len(server.variants) == calls
        context.close()

        # Network error, retry, empty result, track selection.
        server = Server(track_required=True)
        server.mode = 'network'
        context, page = open_page(server)
        planner = page.locator('#recommendation-planner')
        by_key = finder(planner)
        by_key('none').click()
        expect(planner).to_contain_text('Chọn định hướng chuyên ngành ở trên')
        assert server.variants == []
        by_key('track').select_option('track-a')
        expect(planner.locator('.rp-error')).to_contain_text('Không kết nối được máy chủ.')
        assert server.variants[-1]['selected_track_id'] == 'track-a'
        shot(page, '1440_light_error')
        server.mode = 'empty'
        by_key('retry').click()
        expect(planner.locator('.rp-empty')).to_contain_text('Không còn môn nào đủ điều kiện trong kỳ này.')
        expect(by_key('save')).to_be_disabled()
        context.close()

        for mode, text in (('no-source', 'Chưa có bảng điểm'), ('failed', 'Chưa đọc được dữ liệu học vụ'),
                           ('preview', 'Chưa lập kế hoạch được')):
            server = Server()
            server.board_mode = mode
            context, page = open_page(server)
            expect(page.locator('#recommendation-planner')).to_contain_text(text)
            if mode == 'failed':
                server.board_mode = 'ready'
                page.locator('#recommendation-planner [data-key="retry"]').click()
                expect(page.locator('#recommendation-planner')).to_contain_text('bạn đang học dở môn nào?')
            assert server.variants == []
            context.close()

        # This page is the default; ?planner=old opens the previous wizard.
        server = Server()
        context, page = open_page(server, url='http://127.0.0.1:8000/#recommend')
        expect(page.locator('#recommendation-planner .rp-ask')).to_be_visible()
        expect(page.locator('#recommendation-workspace')).to_be_hidden()
        page.goto('http://127.0.0.1:8000/?planner=old#recommend')
        expect(page.locator('#recommendation-workspace .rec-question')).to_be_visible()
        expect(page.locator('#recommendation-planner')).to_be_hidden()
        page.goto(URL)
        expect(page.locator('#recommendation-planner')).to_be_visible()
        context.close()

        # Phone width.
        server = Server()
        context, page = open_page(server, width=390, height=844)
        planner = page.locator('#recommendation-planner')
        by_key = finder(planner)
        fits = 'document.documentElement.scrollWidth <= innerWidth'
        expect(by_key('none')).to_be_visible()
        assert page.evaluate(fits)
        shot(page, '390_light_ask')
        by_key('study:B200').click()
        by_key('go').click()
        expect(planner.locator('[data-course]')).to_have_count(6)
        assert page.evaluate(fits)
        page.evaluate('scrollTo(0, 0)')
        shot(page, '390_light_first_screen', full=False)
        # Every course says why it is suggested without a click.
        reasons = planner.locator('[data-course] .rp-why').all_inner_texts()
        assert len(reasons) == 6 and all(text.strip() for text in reasons), reasons
        name = planner.locator('[data-course] .rp-meta').first.bounding_box()
        footer = planner.locator('.rp-footer').bounding_box()
        print(json.dumps({'first_course_bottom': name['y'] + name['height'], 'footer_top': footer['y']}))
        assert name['y'] + name['height'] <= min(844, footer['y']), 'first course is not on the first screen'
        small = planner.evaluate("""root => [...root.querySelectorAll('button, select, input')]
            .filter(item => !item.matches('.rp-link, .rp-open-name') && item.offsetParent && item.getBoundingClientRect().height < 39.5)
            .map(item => item.dataset.key)""")
        assert small == [], small
        # Course names look like text; an invisible layer gives them the same touch height.
        touch = planner.locator('.rp-open-name').evaluate_all(
            "nodes => nodes.map(node => parseFloat(getComputedStyle(node, '::before').height))")
        assert touch and min(touch) >= 39.5, touch
        shot(page, '390_light_list')
        expect(by_key('more')).to_be_hidden()
        by_key('settings').click()
        expect(by_key('more')).to_be_visible()
        assert page.evaluate(fits)
        shot(page, '390_light_settings')
        by_key('settings').click()
        page.evaluate('scrollTo(0, 700)')
        shot(page, '390_light_scrolled', full=False)
        footer = planner.locator('.rp-footer').bounding_box()
        assert footer['y'] + footer['height'] <= 845, 'save bar is not sticky'
        by_key('add-open').click()
        search, footer = by_key('add-search').bounding_box(), planner.locator('.rp-footer').bounding_box()
        assert 0 <= search['y'] and search['y'] + search['height'] <= footer['y'], 'opened search is hidden'
        by_key('add-open').click()
        by_key('swap:H700').click()
        expect(planner.locator('[data-alternative]')).to_have_count(3)
        assert page.evaluate(fits)
        click_header_control(page, '[data-theme-choice="dark"]')
        shot(page, '390_dark_list')
        page.evaluate('scrollTo(0, 0)')
        shot(page, '390_dark_first_screen', full=False)
        context.close()
        browser.close()

    assert errors == [], errors
    assert dialogs == [], dialogs
    print('recommendation planner checks passed')


if __name__ == '__main__':
    main()
