"""The sidebar profile box says it is loading instead of "not connected" while the read is open."""

from playwright.sync_api import sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE
from tests.frontend.presentation_fixture import common_route

URL = 'http://127.0.0.1:8000/#dashboard'
LOADING, ABSENT = 'Đang tải…', 'Chưa kết nối VNU'
PROGRAM, COHORT = 'Ngành nguồn thử liên ngành', '79'
PROFILE = {'subject': 'synthetic-only', 'profile': {'name': 'Sinh viên giả lập', 'program': PROGRAM, 'cohort': COHORT},
           'snapshot': {'attempts': [], 'source_summary': [], 'unknown_rows': []},
           'fetched_at': None, 'last_synced_at': None}

# Every text either element is given, including ones replaced before the next paint.
RECORD = """
window.__seen = {program: [], cohort: []};
window.__charts = [];
new MutationObserver(records => records.forEach(record => {
  if (record.target.closest?.('#dashboard-analytics')) record.addedNodes.forEach(node => window.__charts.push(node.textContent));
  const key = {'workspace-program': 'program', 'workspace-cohort': 'cohort'}[record.target.id];
  if (key) record.addedNodes.forEach(node => window.__seen[key].push(node.textContent));
})).observe(document, {childList: true, subtree: true});
"""


def open_page(browser, errors, *, authenticated=True, hold_session=False):
    state = {'authenticated': authenticated, 'hold_session': hold_session, 'session': [], 'profile': []}

    def intercept(route):
        path = route.request.url.split('8000')[-1]
        if path == '/me/profile':
            state['profile'].append(route)
        elif path == '/auth/session' and state['hold_session']:
            state['session'].append(route)
        elif path == '/auth/logout':
            state['authenticated'] = False
            route.fulfill(json={})
        elif not common_route(route, authenticated=state['authenticated']):
            route.abort()

    page = browser.new_context(viewport={'width': 1440, 'height': 1000}).new_page()
    page.set_default_timeout(5000)
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.add_init_script(RECORD)
    page.route('**/*', intercept)
    page.goto(URL)
    return page, state


def shows(page, program, cohort=None):
    page.wait_for_function(
        """([program, cohort]) => document.getElementById('workspace-program').textContent === program
            && document.getElementById('workspace-cohort').textContent === cohort""",
        arg=[program, program if cohort is None else cohort])


def seen(page):
    values = page.evaluate('window.__seen')
    assert values['program'] and values['cohort'], values
    return values['program'] + values['cohort']


def charts_claim_nothing(page):
    """No chart text said "sign in" or "no grades" so far, and loading is what is shown now."""
    texts = page.evaluate('window.__charts')
    assert texts and not [text for text in texts if 'Đăng nhập VNU' in text or 'Chưa có' in text], texts
    assert page.locator('#analytics-status').inner_text() == 'Đang tải bảng điểm…'
    assert page.locator('#analytics-kpi-attempts').inner_text() == '—'


def held(page, state, key):
    for _ in range(100):
        if state[key]:
            # Give a wrong label the time to appear while the answer is still withheld.
            page.wait_for_timeout(200)
            return state[key].pop()
        page.wait_for_timeout(50)
    raise AssertionError(f'no {key} request')


def passed(name):
    print(f'PASS {name}', flush=True)


def main():
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)

        page, state = open_page(browser, errors, hold_session=True)
        session = held(page, state, 'session')
        shows(page, LOADING)
        state['hold_session'] = False
        common_route(session)
        profile = held(page, state, 'profile')
        shows(page, LOADING)
        assert ABSENT not in seen(page), seen(page)
        passed('held session and profile show loading, never "not connected"')
        charts_claim_nothing(page)
        passed('the dashboard charts say loading too')
        profile.fulfill(json=PROFILE)
        shows(page, PROGRAM, COHORT)
        assert ABSENT not in seen(page), seen(page)
        passed('released profile shows programme and cohort')

        page.reload()
        profile = held(page, state, 'profile')
        shows(page, LOADING)
        profile.fulfill(json=PROFILE)
        shows(page, PROGRAM, COHORT)
        assert ABSENT not in seen(page), seen(page)
        passed('reload shows loading, then programme and cohort')

        page.locator('#tab-btn-profile').click()
        page.locator('#system-logout').click()
        shows(page, ABSENT)
        page.wait_for_timeout(200)
        shows(page, ABSENT)
        passed('sign-out shows "not connected"')

        state['authenticated'] = True
        page.evaluate('window.__seen = {program: [], cohort: []}')
        page.evaluate('window.systemAuth.refresh().then(() => null)')
        profile = held(page, state, 'profile')
        shows(page, LOADING)
        assert ABSENT not in seen(page), seen(page)
        profile.fulfill(json=PROFILE)
        shows(page, PROGRAM, COHORT)
        passed('sign-in in the same page shows loading, then programme and cohort')
        page.context.close()

        page, state = open_page(browser, errors)
        held(page, state, 'profile').fulfill(json=EMPTY_PROFILE)
        shows(page, ABSENT)
        passed('no transcript ends in "not connected"')
        assert 'Đăng nhập VNU' in page.locator('#analytics-status').inner_text()
        assert page.locator('#analytics-kpi-attempts').inner_text() == '0'
        assert 'Đang tải' not in page.locator('#dashboard-analytics').inner_text()
        passed('without a transcript the dashboard says so once the read is done')
        page.evaluate('window.__seen = {program: [], cohort: []}')
        page.evaluate('window.systemAuth.refresh().then(() => null)')
        page.wait_for_timeout(200)
        shows(page, ABSENT)
        assert LOADING not in seen(page), seen(page)
        passed('refreshing the same session does not return to loading')
        page.context.close()

        page, state = open_page(browser, errors)
        held(page, state, 'profile').fulfill(status=503, json={'detail': 'storage_unavailable'})
        shows(page, ABSENT)
        assert 'Đang tải' not in page.locator('#dashboard-analytics').inner_text()
        passed('failed profile read ends in "not connected"')
        page.context.close()

        page, state = open_page(browser, errors, authenticated=False)
        shows(page, ABSENT)
        assert not state['profile']
        passed('signed out shows "not connected"')
        page.context.close()

        page, state = open_page(browser, errors)
        profile = held(page, state, 'profile')
        page.locator('[data-language-choice="en"]').click()
        shows(page, 'Loading…')
        profile.fulfill(json=EMPTY_PROFILE)
        shows(page, 'Not connected to VNU')
        passed('English loading and "not connected" texts')

        assert not errors, errors
        passed('no page errors')
        browser.close()


if __name__ == '__main__':
    main()
