"""Saved-plan picker labels; synthetic data, every request is intercepted, no VNU/DB."""

from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from tests.frontend.check_course_status import course
from tests.frontend.presentation_fixture import common_route, open_plan_tools

TITLE = 'Kế hoạch kỳ tới'
TERM = 'HK1 2026–2027'
COURSES = [course('TEST-A', 'Môn giả lập A', 3), course('TEST-B', 'Môn giả lập B', 4)]


def saved_plan(plan_id, title, codes, **fields):
    return {'id': plan_id, 'version': 1, 'title': title, 'academic_year_start': 2026, 'semester': 1,
            'max_credits': 20, 'selected_track_id': None, 'selected_graduation_path_id': None,
            'course_codes': codes, 'courses': [row for row in COURSES if row['code'] in codes],
            'program_id': 'synthetic-program', 'needs_review': False, 'review_reasons': [], **fields}


def passed(message):
    print(f'PASS: {message}', flush=True)


def main():
    plans = [
        # 17:30 UTC is already the next day in Asia/Ho_Chi_Minh.
        saved_plan('night', TITLE, ['TEST-A', 'TEST-B'], total_credits=20,
                   selected_track_id='synthetic-track', selected_graduation_path_id='path-thesis',
                   updated_at='2026-12-15T17:30:12.345678+00:00'),
        saved_plan('morning', TITLE, ['TEST-B'], total_credits=17,
                   selected_track_id='synthetic-track', selected_graduation_path_id='path-courses',
                   updated_at='2026-12-10T02:05:00+00:00'),
        saved_plan('review', 'Cần xem lại', ['TEST-A'], total_credits=3, needs_review=True,
                   selected_graduation_path_id='retired-path', updated_at='2026-12-01T05:00:00+00:00'),
        saved_plan('bare', 'Thiếu dữ liệu', ['TEST-A']),
        saved_plan('invalid', 'Dữ liệu sai', ['TEST-A'], total_credits=None, updated_at='not-a-date'),
        # Titles that already name the plan's own term, and one that names another term.
        saved_plan('titled', 'Kế hoạch HK2 2026–2027', ['TEST-A'], total_credits=18, semester=2),
        saved_plan('titled-en', 'Plan Sem 2 2026–2027', ['TEST-A'], total_credits=18, semester=2),
        saved_plan('titled-hyphen', 'Phương án HK2 2026-2027', ['TEST-A'], total_credits=18, semester=2),
        saved_plan('other-term', 'Kế hoạch HK2 2026–2027', ['TEST-A'], total_credits=18),
        saved_plan('titled-review', 'Ôn lại HK1 2026–2027', ['TEST-A'], total_credits=3, needs_review=True,
                   selected_track_id='retired-track', selected_graduation_path_id='retired-path'),
    ]
    data = {'status': 'ready', 'context_revision': 'fake-session', 'plan_basis': 'a' * 64,
            'blocking_reasons': [], 'program_id': 'synthetic-program',
            'selections': {
                'track_required': True, 'tracks': [{'id': 'synthetic-track', 'name': 'Synthetic track'}],
                'path_required': True, 'paths': [
                    {'id': 'path-thesis', 'name': 'Synthetic thesis path', 'allowed_track_ids': []},
                    {'id': 'path-courses', 'name': 'Synthetic course path', 'allowed_track_ids': []}]},
            'courses': {'completed': [], 'blocked': [], 'eligible': COURSES},
            'progress': {'total': {'earned_credits': 3, 'required_credits': 120, 'remaining_credits': 117}},
            'plan': {'course_codes': ['TEST-A'], 'max_credits': 20, 'suggested_credits': 3}}
    source = {'subject': 'synthetic-only', 'profile': {'program': 'Synthetic', 'cohort': '79'},
              'snapshot': {'completeness': 'complete', 'attempts': []}}
    errors = []

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == '/me/profile':
            route.fulfill(json=source)
        elif path == '/me/course-status':
            route.fulfill(json=data)
        elif path == '/me/semester-plans' and route.request.method == 'GET':
            route.fulfill(json={'plans': plans})
        elif not common_route(route):
            route.fulfill(status=404, json={'detail': 'not_found'})

    expected = {
        'vi': {
            'night': [TITLE, TERM, '20 TC', 'Synthetic track', 'Synthetic thesis path', 'lưu 00:30 16/12/2026'],
            'morning': [TITLE, TERM, '17 TC', 'Synthetic track', 'Synthetic course path', 'lưu 09:05 10/12/2026'],
            'review': ['Cần xem lại', TERM, '3 TC', 'retired-path', 'lưu 12:00 01/12/2026'],
            'bare': ['Thiếu dữ liệu', TERM],
            'invalid': ['Dữ liệu sai', TERM],
            'titled': ['Kế hoạch HK2 2026–2027', '18 TC'],
            'titled-en': ['Plan Sem 2 2026–2027', '18 TC'],
            'titled-hyphen': ['Phương án HK2 2026-2027', '18 TC'],
            'other-term': ['Kế hoạch HK2 2026–2027', TERM, '18 TC'],
            'titled-review': ['Ôn lại HK1 2026–2027', '3 TC', 'retired-track', 'retired-path'],
        },
        'en': {
            'night': [TITLE, TERM, '20 credits', 'Synthetic track', 'Synthetic thesis path', 'saved 00:30 16/12/2026'],
            'morning': [TITLE, TERM, '17 credits', 'Synthetic track', 'Synthetic course path', 'saved 09:05 10/12/2026'],
            'review': ['Cần xem lại', TERM, '3 credits', 'retired-path', 'saved 12:00 01/12/2026'],
            'bare': ['Thiếu dữ liệu', TERM],
            'invalid': ['Dữ liệu sai', TERM],
            'titled': ['Kế hoạch HK2 2026–2027', '18 credits'],
            'titled-en': ['Plan Sem 2 2026–2027', '18 credits'],
            'titled-hyphen': ['Phương án HK2 2026-2027', '18 credits'],
            'other-term': ['Kế hoạch HK2 2026–2027', TERM, '18 credits'],
            'titled-review': ['Ôn lại HK1 2026–2027', '3 credits', 'retired-track', 'retired-path'],
        },
    }

    def option_texts(page):
        return page.locator('#semester-plan-picker option').evaluate_all(
            'nodes => Object.fromEntries(nodes.filter(n => n.value).map(n => [n.value, n.textContent]))')

    def parts(text):
        return [part.strip() for part in text.replace('⚠', '').strip().removesuffix('·').strip().split(' · ')]

    def check_labels(page, language):
        texts = option_texts(page)
        assert set(texts) == set(expected[language]), texts
        for plan_id, wanted in expected[language].items():
            assert parts(texts[plan_id]) == wanted, (language, plan_id, texts[plan_id], wanted)
        assert [key for key, text in texts.items() if '⚠' in text] == ['review', 'titled-review'], texts
        for text in texts.values():
            for junk in ('undefined', 'null', 'NaN', 'Invalid Date'):
                assert junk not in text, (language, junk, text)
        return texts

    def check_loaded(page, plan_id, title, codes):
        page.locator('#semester-plan-picker').select_option(plan_id)
        expect(page.locator('#semester-plan-title')).to_have_value(title)
        expect(page.locator('#semester-plan-term')).to_have_value('1')
        expect(page.locator('#semester-plan-year')).to_have_value('2026')
        expect(page.locator('#semester-plan-picker')).to_have_value(plan_id)
        rows = page.locator('#semester-plan-form [data-plan-course]')
        expect(rows).to_have_count(len(codes))
        assert sorted(rows.evaluate_all('nodes => nodes.map(n => n.dataset.planCourse)')) == codes

    def check_selection_line(page, plan_id, wanted):
        page.locator('#semester-plan-picker').select_option(plan_id)
        expect(page.locator('#semester-plan-picker')).to_have_value(plan_id)
        section = page.locator('#semester-plans')
        labels = ('Hình thức tốt nghiệp:', 'Graduation option:')
        line = section.locator('p').filter(has_text=labels[0]).or_(section.locator('p').filter(has_text=labels[1]))
        if wanted:
            expect(line).to_have_text(wanted)
        else:
            expect(line).to_have_count(0)
        for old in ('Hướng/nhánh đã lưu', 'Saved track/path', '—'):
            expect(section.locator('p').filter(has_text=old)).to_have_count(0)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            context = browser.new_context(viewport={'width': 1440, 'height': 1000},
                                          timezone_id='Asia/Ho_Chi_Minh', reduced_motion='reduce')
            context.set_default_timeout(8000)
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/*', intercept)
            page.goto('http://127.0.0.1:8000/#recommend')
            open_plan_tools(page)
            page.wait_for_selector('#course-planning-panel .course-status-summary')
            page.wait_for_selector('#semester-plan-picker option[value="invalid"]', state='attached')

            texts = check_labels(page, 'vi')
            assert texts['night'] != texts['morning'], texts
            passed('same title and term stay distinct by credits, path name and local save time')
            passed('UTC save time is shown in viewer local time, across midnight')
            passed('unknown path id falls back to the id and needs_review keeps its warning mark')
            passed('missing or invalid total and save time are left out')
            passed('a term already named in the title is not repeated; another term and the warning mark stay')

            check_loaded(page, 'night', TITLE, ['TEST-A', 'TEST-B'])
            check_loaded(page, 'morning', TITLE, ['TEST-B'])
            passed('choosing an option loads that plan title and courses into the form')

            check_selection_line(page, 'night', 'Định hướng chuyên ngành: Synthetic track · '
                                                'Hình thức tốt nghiệp: Synthetic thesis path')
            check_selection_line(page, 'review', 'Hình thức tốt nghiệp: retired-path')
            check_selection_line(page, 'titled-review', 'Định hướng chuyên ngành: retired-track · '
                                                        'Hình thức tốt nghiệp: retired-path')
            check_selection_line(page, 'bare', None)
            passed('the line under the picker names only the saved track and graduation option')

            page.locator('[data-language-choice=en]').click()
            expect(page.locator('#semester-plans').get_by_text('Saved semester plans', exact=True)).to_be_visible()
            check_labels(page, 'en')
            passed('English labels after switching language')

            check_selection_line(page, 'night', 'Track: Synthetic track · Graduation option: Synthetic thesis path')
            check_selection_line(page, 'review', 'Graduation option: retired-path')
            passed('English track and graduation option line')

            assert not errors, errors
            passed('no page errors')
        finally:
            browser.close()


if __name__ == '__main__':
    main()
