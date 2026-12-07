"""Shared static-only fixture for UI checks; no HTTP request reaches a server."""

import mimetypes
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tests.frontend.auth_fixture import session_payload


def open_plan_tools(page):
    """Open the retained academic/saved-plan tools through their visible control."""
    tools = page.locator('#academic-plan-tools')
    if tools.get_attribute('open') is None:
        trigger = page.locator('[data-rec-open-tools]:visible')
        summary = page.locator('#academic-plan-tools > summary:visible')
        trigger.or_(summary).first.wait_for(state='visible')
        if trigger.count() > 0:
            trigger.first.click()
        else:
            summary.first.click()
    page.wait_for_function("""() => {
        const element = document.querySelector('#academic-plan-tools');
        if (!element || !element.open) return false;
        if (!CSS.supports('interpolate-size: allow-keywords')) return true;
        const content = getComputedStyle(element, '::details-content');
        return content.contentVisibility !== 'hidden' && Number(content.opacity) >= .99;
    }""")


def common_route(route, *, authenticated=True, llm_rewrite_available=False, llm_rewrite_provider='gemini'):
    path = urlsplit(route.request.url).path
    if path == '/auth/session':
        route.fulfill(json=session_payload(authenticated))
    elif path == '/me/semester-plans':
        route.fulfill(json={'plans': []})
    elif path == '/hus/config':
        route.fulfill(json={
            'release_sha256': 'synthetic-sha256',
            'llm_rewrite_available': llm_rewrite_available,
            'llm_rewrite_provider': llm_rewrite_provider if llm_rewrite_available else None,
            'majors': [
                {'id': 'computer_science', 'label': 'Khoa học máy tính và thông tin', 'version': 'QD3568-2023'},
                {'id': 'data_science', 'label': 'Khoa học dữ liệu', 'version': 'QD3569-2023'},
                {'id': 'mathematics', 'label': 'Toán học', 'version': 'QD3565-2023'},
                {'id': 'mathematics_informatics', 'label': 'Toán tin', 'version': 'QD3567-2023'},
            ],
        })
    elif path == '/hus/questions':
        qs = parse_qs(urlsplit(route.request.url).query)
        major = qs.get('major', ['data_science'])[0]
        version = qs.get('version', ['QD3569-2023'])[0]
        route.fulfill(json={
            'major': major,
            'version': version,
            'release_sha256': 'synthetic-sha256',
            'groups': [],
        })
    elif path == '/hus/chat/sessions' or path.startswith('/hus/chat/sessions/'):
        qs = parse_qs(urlsplit(route.request.url).query)
        major = qs.get('major', ['data_science'])[0]
        if route.request.method == 'DELETE':
            if path == '/hus/chat/sessions':
                route.fulfill(json={'status': 'cleared'})
            else:
                session_id = path.rsplit('/', 1)[-1]
                route.fulfill(json={'status': 'deleted', 'session_id': session_id})
        elif route.request.method == 'POST':
            if path == '/hus/chat/sessions':
                route.fulfill(json={'session': {
                    'session_id': 'synthetic-session',
                    'major': major,
                    'title': 'Đoạn chat mới',
                    'message_count': 0,
                    'created_at': '2026-12-04T00:00:00Z',
                    'updated_at': '2026-12-04T00:00:00Z',
                    'preview': '',
                }})
            else:
                session_id = path.removeprefix('/hus/chat/sessions/').split('/', 1)[0]
                route.fulfill(json={'status': 'saved', 'session_id': session_id, 'title': 'Đoạn chat mới', 'count': 1})
        elif path == '/hus/chat/sessions':
            route.fulfill(json={'account_id': 'synthetic-student', 'major': major, 'sessions': []})
        else:
            session_id = path.removeprefix('/hus/chat/sessions/').split('/', 1)[0]
            route.fulfill(json={
                'account_id': 'synthetic-student',
                'session_id': session_id,
                'major': major,
                'title': 'Đoạn chat mới',
                'created_at': '2026-12-04T00:00:00Z',
                'updated_at': '2026-12-04T00:00:00Z',
                'messages': [],
            })
    elif path == '/hus/chat/history':
        qs = parse_qs(urlsplit(route.request.url).query)
        major = qs.get('major', ['data_science'])[0]
        if route.request.method == 'DELETE':
            route.fulfill(json={'status': 'cleared'})
        elif route.request.method == 'POST':
            route.fulfill(json={'status': 'saved', 'count': 1})
        else:
            route.fulfill(json={
                'account_id': 'synthetic-student',
                'major': major,
                'messages': [],
            })
    elif path == '/hus/chat':
        route.fulfill(json={
            'mode': 'basic_chat',
            'reply': 'Xin chào bạn!',
            'hus_answer': None,
        })
    elif path == '/' or path.startswith('/static/'):
        static = Path(__file__).resolve().parents[2] / 'app/static'
        file = static / ('index.html' if path == '/' else path.removeprefix('/static/'))
        if file.is_file():
            route.fulfill(body=file.read_bytes(),
                          content_type=mimetypes.guess_type(file)[0] or 'text/plain')
        else:
            route.fulfill(status=404)
    else:
        return False
    return True
