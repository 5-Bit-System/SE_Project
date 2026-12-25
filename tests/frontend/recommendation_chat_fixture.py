"""Shared fake server and page helpers for the course-suggestion chat checks.

Every request is intercepted and all data is invented: no VNU, model or database call.
The fake checks what the page sends with the real API schemas, so a body the server
would reject fails the check that caused it.
"""

import copy
import hashlib
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from app.api.recommendation_roadmap import RoadmapOperation
from app.schemas.recommendation_chat import (
    MAX_STATE_BYTES,
    InterpretRequest,
    OptionsRequest,
    ReplyRequest,
    SaveChat,
)
from tests.frontend.auth_fixture import session_payload
from tests.frontend.check_course_status import course
from tests.frontend.presentation_fixture import common_route

URL = 'http://127.0.0.1:8000/?planner=new#recommend'
NOW = datetime(2026, 11, 4, 1, tzinfo=timezone.utc)
SIZES = {'desktop': (1440, 900), 'phone': (390, 844), 'small': (360, 740)}
HTML_NAME = '<img src=x onerror=alert(1)>'
TECHNICAL = 'VERY LONG TECHNICAL REASON that must never be shown'
OFFERING_WARNING = 'Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.'
ELSEWHERE = 'Cuộc trò chuyện vừa được cập nhật ở nơi khác'
NOT_LINKED = 'Tôi chưa nối được ý này'
NOT_UNDERSTOOD = 'Tôi chưa hiểu câu này. Bạn muốn làm gì?'
STUDYING_UNKNOWN = 'Bạn chưa cho biết các môn đang học, nên danh sách có thể có môn trùng.'
RESET_TITLE = 'Làm mới gợi ý?'
NOT_TAKING = re.compile(r'Tôi không học môn nào|not taking', re.I)
RETRY = re.compile(r'^(Thử lại|Retry)$')
CHIP_ASK = 'Hỏi tôi vài câu để gợi ý sát hơn'
CHIP_LIGHTER = 'Học nhẹ hơn'
CHIP_ADD = 'Thêm môn'
CHIP_WHY = 'Vì sao chọn các môn này?'
CHIP_FILL = 'Tìm môn khác bù vào'
GROUP = {'id': 'ai-choice', 'name': 'Tự chọn chuyên sâu', 'required_credits': 3,
         'earned_credits': 0, 'remaining_credits': 3}
PATHS = {'thesis': 'Khóa luận tốt nghiệp', 'courses': 'Học phần thay thế'}
TOPICS = {'databases': ('Cơ sở dữ liệu', 'Databases', ('B200', 'G600', 'K100')),
          'artificial_intelligence': ('Trí tuệ nhân tạo', 'Artificial intelligence', ('C300', 'D301')),
          # Only the course taken now and a blocked one, so it is not a choice while B200 is being taken.
          # Most next-term courses have it, so it is never offered as a choice, yet a typed wish for it counts.
          'programming': ('Lập trình', 'Programming', ('C300', 'D301', 'E400', 'H700', 'I800', 'J900', 'L110', 'M120', 'N130', 'P140')),
          'probability': ('Xác suất', 'Probability', ('B200', 'K100'))}
ORIENTATIONS = {'theory': ('I800', 'J900'), 'practice': ('C300', 'P140')}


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
    named('K100', 'Khai thác dữ liệu', reasons=missing(['H700'])),
]
ROWS = {row['code']: row for row in [*ELIGIBLE, *BLOCKED]}
NAMES = {code: row['name'] for code, row in ROWS.items()}
# With the 16 credits of a new chat: C300 G600 E400 H700 I800 while B200 is being taken,
# C300 E400 H700 I800 J900 otherwise.
ORDER = ['C300', 'G600', 'E400', 'H700', 'I800', 'J900', 'L110', 'M120', 'N130', 'P140', 'B200', 'D301']
WITH_B200 = ['C300', 'E400', 'G600', 'H700', 'I800']
WITHOUT_STUDYING = ['C300', 'E400', 'H700', 'I800', 'J900']


def act(kind, **extra):
    return {'type': kind, **extra}


# What the fake /interpret reads. Anything else is unknown.
SENTENCES = {
    'tôi thích cơ sở dữ liệu': act('choose', ids=['databases']),
    'mình muốn ra trường sớm': act('choose', ids=['graduation']),
    'làm dự án thật': act('choose', ids=['practice']),
    'muốn lập trình nhiều': act('prefer', topics=['programming'], orientation=''),
    'tôi theo toán ứng dụng': act('choose', ids=['track-a']),
    'tối ưu hóa và giải tích số': act('choose', ids=['H700', 'I800']),
    'đổi tối ưu hóa': act('swap', codes=['H700']),
    'đổi giải tích số': act('swap', codes=['I800']),
    'đổi học máy': act('swap', codes=['C300']),
    'đổi môn đi': act('swap', codes=[]),
    'bỏ tối ưu hóa': act('drop', codes=['H700']),
    'bỏ học máy': act('drop', codes=['C300']),
    'bỏ xác suất thống kê': act('drop', codes=['J900']),
    'giữ giải tích số': act('keep', codes=['I800']),
    'giữ học máy': act('keep', codes=['C300']),
    'thôi giữ giải tích số': act('unkeep', codes=['I800']),
    'thêm môn': act('add'),
    'thêm pháp luật': act('add', codes=['M120']),
    'thêm lập trình song song': act('add', codes=['P140']),
    'thêm khai thác dữ liệu': act('add', codes=['K100']),
    'thêm thực tập': act('add', codes=['R150']),
    'mình đang học cơ sở dữ liệu và quản trị dữ liệu lớn': act('choose', ids=['B200', 'G600']),
    'vì sao tối ưu hóa': act('why', codes=['H700']),
    'vì sao quản trị dữ liệu lớn': act('why', codes=['G600']),
    'vì sao khai thác dữ liệu': act('why', codes=['K100']),
    '18 tín chỉ': act('credits', value=18),
    'học nhiều hơn': act('heavier'),
    '17': act('credits', value=17),  # the server's rules read a bare number while credits are asked
    'học phí thế nào': act('lookup'),
    'đổi hình thức tốt nghiệp': act('path'),
    'đổi định hướng': act('track'),
    'lưu lại giúp tôi': act('save'),
    'bao giờ tôi ra trường': act('roadmap'),
}


class Server:
    def __init__(self, track_required=False):
        self.account = session_payload()
        self.track_required = track_required
        self.sentences = dict(SENTENCES)
        self.chats = {}  # (account id, year, semester) -> stored record
        self.plans, self.variants, self.alternatives, self.writes = [], [], [], []
        self.chat_reads, self.chat_writes, self.chat_deletes, self.messages, self.choice_requests = [], [], [], [], []
        self.held, self.held_messages, self.held_chat, self.held_board = [], [], [], []
        self.roads, self.held_roads = [], []
        self.replies, self.held_replies = [], []
        self.reply_mode = 'none'     # the model's reasons: none (prepared words stay) | text | hold | fail
        self.reply_text = 'Lời giải thích do mô hình viết.\n\nĐoạn thứ hai của lời giải thích.'
        self.road_thesis = None      # what the later terms say about the thesis
        self.road_mode = 'ready'     # later terms: ready | hold | fail | conflict | partial
        self.problems = []
        self.requests = 0
        self.mode = 'ready'          # variants: ready | hold | network | empty
        self.board_mode = 'ready'    # ready | preview | no-source | failed | hold
        self.chat_mode = 'ready'     # load of the saved chat: ready | fail | abort | hold
        self.put_mode = 'ready'      # ready | fail | abort
        self.message_mode = 'ready'  # ready | hold | limited | offline | expired
        self.no_alternatives = False
        self.save_lost = False       # the next plan write arrives but its answer does not
        self.options_fail = False
        self.source = {'subject': 'synthetic-only', 'profile': {'program': 'Chương trình minh họa', 'cohort': '68'},
                       'snapshot': {'digest': 'synthetic-snapshot', 'completeness': 'complete', 'attempts': [],
                                    'source_summary': [['Điểm trung bình tích lũy hệ 4', '3,45']]}}
        self.revision = 'synthetic-revision'  # context revision: also new with every sign-in
        self.academic = 'synthetic-academic'  # transcript, programme and policy

    # ---------- saved chat ----------
    def chat_key(self, year=2026, semester=2):
        return self.account['account']['account_id'], int(year), int(semester)

    def chat(self):
        return self.chats.get(self.chat_key())

    def state(self):
        record = self.chat()
        return record['state'] if record else None

    def chat_route(self, route, query):
        request = route.request
        if request.method == 'GET':
            self.chat_reads.append(dict(query))
            if self.chat_mode == 'hold':
                self.held_chat.append(route)
            elif self.chat_mode in ('fail', 'off'):
                route.fulfill(status=503, json={'detail': 'temporary' if self.chat_mode == 'fail' else 'recommendation_disabled'})
            elif self.chat_mode == 'abort':
                route.abort('failed')
            else:
                key = self.chat_key(query['academic_year_start'][0], query['semester'][0])
                route.fulfill(json={'chat': copy.deepcopy(self.chats.get(key))})
            return
        self.check_csrf(request)
        if request.method == 'DELETE':
            self.chat_deletes.append(dict(query))
            self.chats.pop(self.chat_key(query['academic_year_start'][0], query['semester'][0]), None)
            route.fulfill(json={'deleted': True})
            return
        if self.put_mode == 'fail':
            route.fulfill(status=503, json={'detail': 'temporary'})
            return
        if self.put_mode == 'abort':
            route.abort('failed')
            return
        raw = request.post_data
        try:
            body = SaveChat.model_validate_json(raw)
            if len(body.stored_state().encode()) > MAX_STATE_BYTES:
                raise ValueError('state over 128 KB')
        except ValueError as error:
            self.problems.append(f'the server would reject this chat save: {str(error)[:600]}')
            route.fulfill(status=422, json={'detail': 'invalid_recommendation_chat'})
            return
        payload = json.loads(raw)
        key = self.chat_key(payload['academic_year_start'], payload['semester'])
        stored = self.chats.get(key)
        if payload['expected_version'] != (stored and stored['version']):
            route.fulfill(status=409, json={'detail': 'recommendation_chat_conflict'})
            return
        version = (stored['version'] if stored else 0) + 1
        self.chats[key] = {'program_id': payload['program_id'], 'state': payload['state'], 'version': version,
                           'updated_at': '2026-11-04T01:00:00+00:00'}
        self.chat_writes.append(payload)
        route.fulfill(json={'version': version, 'updated_at': '2026-11-04T01:00:00+00:00'})

    def choices(self, codes):
        topics = [{'id': key, 'label_vi': vi, 'label_en': en, 'codes': [code for code in codes if code in found]}
                  for key, (vi, en, found) in TOPICS.items()]
        orientations = [{'id': key, 'codes': [code for code in codes if code in found]}
                        for key, found in ORIENTATIONS.items()]
        return {'topics': [item for item in topics if item['codes']],
                'orientations': [item for item in orientations if item['codes']]}

    def message_route(self, route):
        self.messages.append(route.request.post_data_json)
        if self.message_mode == 'hold':
            self.held_messages.append(route)
        elif self.message_mode == 'limited':
            route.fulfill(status=429, json={'detail': 'recommendation_chat_rate_limited'})
        elif self.message_mode == 'offline':
            route.abort('failed')
        elif self.message_mode == 'expired':
            route.fulfill(status=401, json={'detail': 'session_expired'})
        else:
            self.answer_message(route)

    def answer_message(self, route):
        payload = route.request.post_data_json
        action = self.sentences.get(payload['message'].strip().lower())
        route.fulfill(json={'action': action or act('unknown'), 'source': 'rules' if action else 'none'})

    def answer_reply(self, route):
        written = self.reply_mode != 'none'
        route.fulfill(json={'text': self.reply_text if written else None, 'source': 'llm' if written else 'none'})

    # ---------- courses ----------
    def context_revision(self, query):
        return self.revision

    def plan_basis(self, track='', path=''):
        """What the list was made from. Unlike the context revision it survives a new sign-in."""
        return hashlib.sha256(f'{self.academic}|{track}|{path}'.encode()).hexdigest()

    def recommended(self, code, studying, payload=None):
        row = ROWS[code]
        topics = ((payload or {}).get('form_input') or {}).get('values', {}).get('interest_topics') or []
        return {'code': code, 'name': row['name'], 'name_en': row['name_en'], 'credits': 3,
                'reason': TECHNICAL, 'match_score_pct': 80,
                'is_pinned': code in (payload or {}).get('pinned_course_codes', []),
                'requirement_type': row['requirement_type'],
                'group_name': GROUP['name'] if row['groups'] else None,
                'fits_direction': any(code in TOPICS.get(topic, ('', '', ()))[2] for topic in topics) if topics else None,
                'needs_in_progress': [{'code': 'B200', 'name': NAMES['B200'], 'name_en': 'English B200'}]
                if code == 'G600' and 'B200' in studying else [],
                'unlocks': [{'code': 'K100', 'name': NAMES['K100'], 'name_en': 'English K100'}] if code == 'H700' else []}

    def pick(self, payload):
        studying = payload.get('in_progress_course_codes', [])
        excluded = payload.get('excluded_course_codes', [])
        chosen, grouped = [], False
        for code in [*payload.get('pinned_course_codes', []), *ORDER]:
            if code in chosen or code in excluded or code in studying:
                continue
            if code == 'G600' and 'B200' not in studying and code not in payload.get('pinned_course_codes', []):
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
            variant: {'context_revision': payload['expected_revision'], 'warnings': [OFFERING_WARNING],
                      'recommendations': [self.recommended(code, studying, payload)
                                          for code in (self.pick(payload) if codes is None else codes)]}}}

    def alternative_codes(self, payload):
        taken = {*payload['course_codes'], *payload.get('excluded_course_codes', []),
                 *payload.get('in_progress_course_codes', [])}
        if self.no_alternatives:
            return []
        return [code for code in ORDER if code not in taken and code != 'G600' and not ROWS[code]['groups']]

    def board(self, query):
        track_ok = not self.track_required or bool(query.get('selected_track_id'))
        ready = track_ok and bool(query.get('selected_graduation_path_id'))
        board = {
            'status': 'ready' if ready else 'partial', 'can_plan': ready, 'program_id': 'synthetic-program',
            'program_name': 'Chương trình minh họa', 'context_revision': self.context_revision(query),
            'plan_basis': self.plan_basis(query.get('selected_track_id', [''])[0],
                                          query.get('selected_graduation_path_id', [''])[0]),
            'blocking_reasons': [] if ready else ['graduation_selection_required'],
            'selections': {'track_required': self.track_required, 'path_required': True,
                           'tracks': [{'id': 'track-a', 'name': 'Toán ứng dụng tính toán'},
                                      {'id': 'track-b', 'name': 'Thống kê ứng dụng'}],
                           'paths': [{'id': key, 'name': name, 'allowed_track_ids': []}
                                     for key, name in PATHS.items()]},
            'courses': {'completed': [named('A100', 'Môn nền tảng')],
                        'eligible': copy.deepcopy(ELIGIBLE), 'blocked': copy.deepcopy(BLOCKED)},
            'progress': {'total': {'earned_credits': 55, 'required_credits': 120, 'remaining_credits': 65}},
            'plan': {'course_codes': [], 'max_credits': int(query.get('max_credits', ['20'])[0])},
        }
        if self.board_mode == 'preview':
            board.update(preview_only=True, can_plan=False, status='partial', blocking_reasons=['catalog_unverified'])
        return board

    def check_csrf(self, request):
        if request.headers.get('x-csrf-token') != 'synthetic-browser-csrf':
            self.problems.append(f'{request.method} {urlsplit(request.url).path} without the CSRF token')

    def check_body(self, model, request):
        try:
            model.model_validate_json(request.post_data)
        except ValueError as error:
            self.problems.append(f'the server would reject {urlsplit(request.url).path}: {str(error)[:600]}')

    def plan_write(self, route, path):
        request = route.request
        self.check_csrf(request)
        payload = request.post_data_json
        self.writes.append((request.method, path, payload))
        if request.method == 'POST':
            plan = {**payload, 'id': f'plan-{len(self.plans) + 1}', 'version': 1}
            self.plans.append(plan)
        else:
            plan = next((item for item in self.plans if path.endswith(item['id'])), None)
            if plan is None:
                route.fulfill(status=404, json={'detail': 'semester_plan_not_found'})
                return
            if plan['version'] != payload['expected_version']:
                route.fulfill(status=409, json={'detail': 'semester_plan_conflict'})
                return
            plan.update(payload, version=plan['version'] + 1)
        plan.update(courses=[ROWS[code] for code in plan['course_codes']], needs_review=False,
                    total_credits=3 * len(plan['course_codes']), program_id='synthetic-program')
        if self.save_lost:
            self.save_lost = False
            route.abort('failed')
            return
        route.fulfill(status=201 if request.method == 'POST' else 200, json=plan)

    def roadmap(self, payload):
        """The list of the page, then the other courses of the programme in terms of `later_credits`."""
        listed = payload['course_codes']
        left = [code for code in ROWS if code not in {*listed, *payload.get('in_progress_course_codes', [])}]
        size = max(1, payload['later_credits'] // 3)
        groups = [listed, *(left[at:at + size] for at in range(0, len(left), size))]
        partial = self.road_mode == 'partial'
        if partial:
            groups = groups[:2]
        year, semester, terms = payload['academic_year_start'], payload['semester'], []
        for index, codes in enumerate(groups):
            terms.append({'year': year, 'semester': semester, 'credits': 3 * len(codes), 'given': index == 0,
                          'courses': [{'code': code, 'name': ROWS[code]['name'], 'name_en': ROWS[code]['name_en'],
                                       'credits': 3, 'requirement_type': ROWS[code]['requirement_type']} for code in codes]})
            year, semester = (year, 2) if semester == 1 else (year + 1, 1)
        rest = [code for code in ROWS if code not in {code for codes in groups for code in codes}] if partial else []
        return {'context_revision': payload.get('expected_revision', self.revision),
                'status': 'partial' if partial else 'complete', 'reason': 'no_course_fits' if partial else '',
                'terms': terms, 'thesis': self.road_thesis,
                'missing': {'credits': 3 * len(rest), 'groups': [{'name': GROUP['name'], 'credits': 3}] if partial else [],
                            'courses': [{'code': code, 'name': ROWS[code]['name'], 'name_en': ROWS[code]['name_en'],
                                         'credits': 3} for code in rest]}}

    def route(self, route):
        request = route.request
        parsed = urlsplit(request.url)
        path, query = parsed.path, parse_qs(parsed.query)
        if not path.startswith('/static/'):
            self.requests += 1
        if path == '/auth/session':
            route.fulfill(json=self.account)
        elif path == '/me/profile':
            route.fulfill(json=self.source if self.board_mode != 'no-source'
                          else {'subject': None, 'profile': {}, 'snapshot': None})
        elif path == '/me/course-status':
            if self.board_mode == 'failed':
                route.fulfill(status=503, json={'detail': 'temporary'})
            elif self.board_mode == 'hold':
                self.held_board.append(route)
            else:
                route.fulfill(json=self.board(query))
        elif path == '/courses':
            route.fulfill(json=[])
        elif path == '/me/academic-context':
            route.fulfill(json={'status': 'ready', 'revision': self.context_revision(query),
                                'completed_course_codes': ['A100']})
        elif path == '/me/study-intent':
            route.fulfill(json={'shared_intent': None})
        elif path == '/me/recommendation-chat':
            self.chat_route(route, query)
        elif path == '/me/recommendation-chat/options':
            self.check_csrf(request)
            self.check_body(OptionsRequest, request)
            self.choice_requests.append(request.post_data_json)
            if self.options_fail:
                route.fulfill(status=503, json={'detail': 'temporary'})
            else:
                route.fulfill(json=self.choices(request.post_data_json['course_codes']))
        elif path == '/me/recommendation-chat/interpret':
            self.check_csrf(request)
            self.check_body(InterpretRequest, request)
            self.message_route(route)
        elif path == '/me/recommendation-chat/reply':
            self.check_csrf(request)
            self.check_body(ReplyRequest, request)
            self.replies.append(request.post_data_json)
            if self.reply_mode == 'hold':
                self.held_replies.append(route)
            elif self.reply_mode == 'fail':
                route.fulfill(status=503, json={'detail': 'temporary'})
            else:
                self.answer_reply(route)
        elif path == '/me/recommendation-chat/roadmap':
            self.check_csrf(request)
            self.check_body(RoadmapOperation, request)
            payload = request.post_data_json
            self.roads.append(payload)
            if self.road_mode == 'hold':
                self.held_roads.append(route)
            elif self.road_mode in ('fail', 'conflict'):
                route.fulfill(status=503 if self.road_mode == 'fail' else 409, json={'detail': 'temporary'})
            else:
                route.fulfill(json=self.roadmap(payload))
        elif path == '/me/recommendations/variants':
            self.check_csrf(request)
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
            self.check_csrf(request)
            payload = request.post_data_json
            self.alternatives.append(payload)
            if ('replace_code' in payload) == ('fill_credits' in payload):
                self.problems.append(f'alternatives needs one of replace_code and fill_credits: {payload}')
            studying = payload.get('in_progress_course_codes', [])
            route.fulfill(json={'context_revision': payload.get('expected_revision', self.revision), 'alternatives':
                                [self.recommended(code, studying)
                                 for code in self.alternative_codes(payload)[:payload.get('count', 3)]]})
        elif path == '/me/semester-plans' and request.method == 'GET':
            route.fulfill(json={'plans': self.plans})
        elif path.startswith('/me/semester-plans'):
            self.plan_write(route, path)
        elif path == '/me/beta-feedback/config':
            route.fulfill(json={'enabled': True})
        elif not common_route(route):
            route.abort()


def studying_server(server=None):
    """A saved plan of the term being studied now preselects its course."""
    server = server or Server()
    server.plans.append({'id': 'old', 'version': 3, 'title': 'Đang học', 'semester': 1,
                         'academic_year_start': 2026, 'course_codes': ['B200'], 'courses': [],
                         'total_credits': 3, 'program_id': 'synthetic-program', 'max_credits': 18,
                         'needs_review': False})
    return server


def wait_until(page, condition, what='condition'):
    # Intercepted requests are only handled while the page is being waited on.
    for _ in range(100):
        if condition():
            return
        page.wait_for_timeout(100)
    raise AssertionError(f'{what} not reached')


def release(server, held, handle=None):
    while held:
        try:
            (handle or server.route)(held.pop(0))
        except PlaywrightError:  # The browser already dropped the aborted request.
            pass


def checked(option):
    return option.evaluate("""node => {
        const box = node.matches('input') ? node : node.querySelector('input[type=checkbox], input[type=radio]');
        return box ? box.checked : node.getAttribute('aria-pressed') === 'true' || node.getAttribute('aria-checked') === 'true';
    }""")


OPEN_QUESTION = """root => {
  const shown = node => node.getClientRects().length > 0 && getComputedStyle(node).visibility !== 'hidden';
  const open = [...root.querySelectorAll('[data-t="question"]')]
    .filter(question => [...question.querySelectorAll('[data-t="other"], [data-t="credits-slider"]')].some(shown)).pop();
  return open ? open.dataset.q : null;
}"""


class Chat:
    """One page on the chat, and what a student can do there."""

    def __init__(self, browser, server, errors, size='desktop', init_script=None, url=URL):
        width, height = SIZES[size]
        self.server, self.size = server, size
        self.context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce')
        self.context.set_default_timeout(6000)
        if init_script:
            self.context.add_init_script(init_script)
        self.errors = errors
        self.open(url)

    def open(self, url=URL):
        """A new tab of the same browser context."""
        page = self.page = self.context.new_page()
        page.clock.set_fixed_time(NOW)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.on('dialog', lambda dialog: (self.errors.append(f'dialog: {dialog.message}'), dialog.dismiss()))
        page.route('**/*', self.server.route)
        page.goto(url)
        self.planner = page.locator('#recommendation-planner')
        self.log = self.planner.locator('[role="log"]')
        self.composer = self.planner.locator('#composer')
        self.panel = page.locator('#course-planning-panel')

    # ---------- reading ----------
    def t(self, name):
        return self.planner.locator(f'[data-t="{name}"]')

    def link(self, value):
        """A link inside a message; the path one may also carry data-t="path"."""
        mark = f'[data-t="link"][data-v="{value}"]'
        extra = ', button[data-t="path"]' if value == 'path' else ''
        return self.planner.locator(f'{mark} button, button{mark}{extra}')

    def stage(self):
        return self.planner.evaluate(
            "root => root.dataset.stage || root.querySelector('[data-stage]')?.dataset.stage || ''")

    def asking(self):
        return self.planner.evaluate(OPEN_QUESTION)

    def question(self):
        return self.t('question').filter(has=self.page.locator('[data-t="other"]:visible, [data-t="credits-slider"]:visible')).last

    def expect_question(self, kind):
        wait_until(self.page, lambda: self.asking() == kind, f'question {kind!r} (open: {self.asking()!r})')
        return self.question()

    def option(self, value):
        return self.question().locator(f'[data-t="option"][data-v="{value}"]')

    def options(self):
        return self.question().locator('[data-t="option"]').evaluate_all('nodes => nodes.map(n => n.dataset.v)')

    def codes(self):
        return self.planner.locator('[data-t="list"] [data-t="row"]').evaluate_all(
            'nodes => nodes.map(node => node.dataset.code)')

    def row(self, code):
        return self.planner.locator(f'[data-t="list"] [data-t="row"][data-code="{code}"]')

    def text(self):
        return self.log.inner_text() if self.log.count() and self.log.is_visible() else self.planner.inner_text()

    def said(self, pattern):
        expect(self.planner).to_contain_text(re.compile(pattern, re.I) if isinstance(pattern, str) else pattern)

    def new_text(self, before):
        """Lines that were not there in the snapshot `before`."""
        seen = {}
        for line in before.split('\n'):
            seen[line] = seen.get(line, 0) + 1
        out = []
        for line in self.text().split('\n'):
            if seen.get(line, 0):
                seen[line] -= 1
            elif line.strip():
                out.append(line)
        return '\n'.join(out)

    def settle(self):
        """Wait until nothing is requested or redrawn for longer than the save delay, then check the frame."""
        previous, quiet = None, 0
        for _ in range(120):
            self.page.wait_for_timeout(100)
            loading = self.page.evaluate('Boolean(window.workspacePlanning?.snapshot().loading)')
            current = (self.server.requests, self.planner.inner_html())
            quiet = quiet + 1 if not loading and current == previous else 0
            previous = current
            if quiet >= 9:
                self.check_frame()
                return
        raise AssertionError('the page never settled')

    def check_frame(self):
        """Holds after every step: one live list in the chat, none before it, one Undo, a dock that agrees."""
        if not self.planner.is_visible():
            return
        stage, lists = self.stage(), self.t('list').count()
        if stage == 'intro':
            assert lists == 0, f'{lists} list cards before the chat'
        elif stage == 'chat':
            assert lists <= 1, f'{lists} list cards'
            assert self.planner.locator('[data-t="undo"]:visible').count() <= 1, 'more than one Undo'
            assert self.planner.locator('[data-t="other"]:visible, [data-t="credits-slider"]:visible').count() <= 1, 'more than one open question'
            assert self.t('choices').count() == 1, 'the chat shows the choices of the student once'
            save = self.planner.locator('[data-t="save"]:visible')
            if lists and save.count():
                dock = save.evaluate("""node => { let at = node;
                    while (at && !/tín chỉ|credits/.test(at.innerText)) at = at.parentElement;
                    return at ? at.innerText.replace(/\\s+/g, ' ') : ''; }""")
                count = len(self.codes())
                assert re.search(rf'\b{count} (môn|courses?)\D+{3 * count} (tín chỉ|credits)', dock), (count, dock)

    # ---------- doing ----------
    def click(self, locator, settle=True):
        locator.click()
        if settle:
            self.settle()

    def choose(self, value, settle=True):
        self.click(self.option(value), settle)

    def credits(self, value, settle=True):
        """Answers the credits question: the slider, then the button that goes on."""
        slider = self.question().locator('[data-t="credits-slider"]')
        slider.fill(str(value))
        expect(slider).to_have_value(str(value))
        self.click(self.question().locator('[data-t="done"]'), settle)

    def edit(self, kind):
        """Opens the block at the top of the chat and changes one of the choices in it."""
        toggle = self.t('choices-toggle')
        if toggle.get_attribute('aria-expanded') != 'true':
            toggle.click()
        self.click(self.planner.locator(f'[data-t="choices"] [data-t="edit"][data-v="{kind}"]'))

    def choices(self):
        """What the block says, kind by kind."""
        return self.planner.locator('[data-t="choices"] [data-t="edit"]').evaluate_all(
            "nodes => Object.fromEntries(nodes.map(node => [node.dataset.v, node.parentElement.querySelector('.rc-choices-value').textContent]))")

    def done(self):
        self.click(self.question().locator('[data-t="done"]'))

    def skip(self):
        self.click(self.question().locator('[data-t="skip"]'))

    def stop(self):
        self.click(self.question().locator('[data-t="stop"]'))

    def not_taking(self):
        self.click(self.question().get_by_role('button', name=NOT_TAKING))

    def other(self, text):
        self.question().locator('[data-t="other"]').fill(text)
        self.click(self.question().locator('[data-t="other-send"]'))

    def say(self, text, settle=True):
        self.composer.fill(text)
        self.composer.press('Enter')
        if settle:
            self.settle()

    def chip(self, name):
        self.click(self.planner.get_by_role('button', name=name, exact=True).last)

    def swap(self, code):
        self.click(self.row(code).locator('[data-t="swap"]'))
        return self.expect_question('swap')

    def drop(self, code):
        self.click(self.row(code).locator('[data-t="drop"]'))

    def undo(self):
        self.click(self.planner.locator('[data-t="undo"]:visible'))

    def save(self):
        self.click(self.t('save'))

    def answer_studying(self, studying):
        self.expect_question('studying')
        if not studying:
            self.not_taking()
            self.pass_path()
            return
        for value in self.options():
            if checked(self.option(value)) != (value in studying):
                self.option(value).click()
        self.done()
        self.pass_path()

    def pass_path(self):
        """Skips the graduation-option question, which keeps the option already in use."""
        if self.asking() == 'path':
            self.skip()

    def begin(self, studying=()):
        """From the first question to the first list, with no preference answered."""
        self.settle()
        self.answer_studying(studying)
        if self.asking() == 'track':
            self.choose('track-a')
            self.pass_path()
        self.expect_question('priority')
        self.stop()
        expect(self.t('list')).to_have_count(1)
        assert self.stage() == 'chat', self.stage()

    def reload(self):
        self.page.reload()
        self.settle()

    def open_tools(self):
        if self.page.locator('#academic-plan-tools').get_attribute('open') is None:
            button = self.planner.locator('[data-t="tools"]:visible').or_(
                self.planner.get_by_role('button', name=re.compile('Phương án đã lưu|Saved plans')))
            button.first.click()
        self.page.wait_for_function("document.querySelector('#academic-plan-tools').open")
        expect(self.panel).to_be_visible()

    def close_tools(self):
        if self.page.locator('#academic-plan-tools').get_attribute('open') is None:
            return
        back = self.page.locator('#tab-recommend').get_by_role('button', name=re.compile('Quay lại|Back to'))
        if back.count():
            back.first.click()
        else:
            self.page.locator('#recommendation-planner [data-t="tools"]:visible').first.click()
        expect(self.log).to_be_visible()


def run(scenarios, sizes, label, argv=()):
    """One browser and one page at a time, to keep memory low. `argv` may name scenarios to run."""
    wanted = [item for item in argv if item not in SIZES]
    sizes = [item for item in argv if item in SIZES] or sizes
    errors, failed = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        for size in sizes:
            for scenario in scenarios:
                name = scenario.__name__
                if wanted and name not in wanted:
                    continue
                screens, servers = [], []

                def open_chat(server, **options):
                    while screens:
                        screens.pop().context.close()
                    options.setdefault('size', size)
                    servers.append(server)
                    screens.append(Chat(browser, server, errors, **options))
                    return screens[-1]

                seen = len(errors)
                try:
                    scenario(open_chat)
                    problems = [problem for server in servers for problem in server.problems]
                    assert not problems, problems
                    assert len(errors) == seen, f'page errors: {errors[seen:]}'
                    print(f'passed: [{size}] {name}', flush=True)
                except Exception:
                    failed.append(f'{size}/{name}')
                    print(f'FAILED: [{size}] {name}', flush=True)
                    traceback.print_exc()
                    for problem in [problem for server in servers for problem in server.problems]:
                        print(f'  server: {problem}', flush=True)
                    print(f'  page errors: {errors[seen:]}', flush=True)
                finally:
                    for screen in screens:
                        screen.context.close()
        browser.close()
    if failed:
        print(f'{len(failed)} scenario(s) failed: {", ".join(failed)}')
        sys.exit(1)
    print(f'{label} passed')
