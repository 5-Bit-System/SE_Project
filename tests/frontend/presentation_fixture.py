"""Shared static-only fixture for UI checks; no HTTP request reaches a server."""

import mimetypes
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tests.frontend.auth_fixture import session_payload


def open_plan_tools(page):
    """Open the retained academic/saved-plan tools through their visible control."""
    tools = page.locator('#academic-plan-tools')
    if tools.get_attribute('open') is None:
        # The chat page and the previous wizard each have their own button for it.
        trigger = page.locator('[data-rec-open-tools]:visible, #recommendation-planner [data-t="tools"]:visible').or_(
            page.locator('#recommendation-planner').get_by_role('button', name=re.compile('Phương án đã lưu|Saved plans')))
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


def click_header_control(page, selector):
    """Phones keep the language, theme and sign-out controls inside the account menu."""
    menu = page.locator('#system-menu-toggle')
    in_menu = menu.is_visible()
    if in_menu:
        menu.click()
    page.locator(selector).click()
    if in_menu:
        page.keyboard.press('Escape')


def empty_chat_route(route):
    """The suggestion chat of a student who has none yet, for checks that are about something else."""
    path = urlsplit(route.request.url).path
    if path == '/me/recommendation-chat':
        route.fulfill(json={'GET': {'chat': None}, 'DELETE': {'deleted': True}}.get(
            route.request.method, {'version': 1, 'updated_at': '2026-11-04T01:00:00+00:00'}))
    elif path == '/me/recommendation-chat/options':
        route.fulfill(json={'topics': [], 'orientations': []})
    elif path == '/me/recommendation-chat/interpret':
        route.fulfill(json={'action': {'type': 'unknown'}, 'source': 'none'})
    else:
        return False
    return True


def common_route(route, *, authenticated=True):
    path = urlsplit(route.request.url).path
    if authenticated and empty_chat_route(route):
        return True
    if path == '/auth/session':
        route.fulfill(json=session_payload(authenticated))
    elif path == '/auth/config':
        route.fulfill(json={'turnstile_enabled': False, 'turnstile_site_key': None})
    elif path == '/academic/announcements':
        route.fulfill(json=[])
    elif path == '/me/sessions':
        route.fulfill(json={'sessions': [], 'current_session_id': None})
    elif path == '/me/2fa/status':
        route.fulfill(json={'enabled': False, 'pending_setup': False, 'enrolled_at': None, 'backup_codes_remaining': 0})
    elif path == '/me/semester-plans':
        route.fulfill(json={'plans': []})
    elif path == '/hus/config':
        route.fulfill(json={
            'release_sha256': 'synthetic-sha256',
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
    elif path == '/hus/chat/sessions':
        route.fulfill(json=[])
    elif path == '/hus/chat/history':
        qs = parse_qs(urlsplit(route.request.url).query)
        major = qs.get('major', ['data_science'])[0]
        if route.request.method == 'DELETE':
            route.fulfill(json={'status': 'cleared'})
        elif route.request.method == 'POST':
            route.fulfill(status=405, json={'detail': 'Method Not Allowed'})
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
