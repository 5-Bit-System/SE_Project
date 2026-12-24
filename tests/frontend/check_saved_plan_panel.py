"""Saved-plan panel beside the one-page planner (?planner=new); invented data, every request intercepted.

Run: python -m tests.frontend.check_saved_plan_panel
"""

import re
import sys
import traceback
from datetime import datetime, timezone
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from tests.frontend.check_recommendation_planner import ROWS, URL, Server, finder, wait_until
from tests.frontend.presentation_fixture import open_plan_tools

DISCARD = 'Bỏ thay đổi chưa lưu?'
NOTHING_OPEN = 'Chưa mở phương án nào'
PLANS_LOADING = 'window.workspacePlanning.snapshot().plansLoading'


def saved_plan(plan_id, title, codes):
    # A later term than the planner's target, so the planner does not adopt the plan itself.
    # Budget and graduation path equal the planner's own, so opening it does not trigger a recompute.
    return {'id': plan_id, 'version': 1, 'title': title, 'academic_year_start': 2027, 'semester': 1,
            'max_credits': 18, 'selected_track_id': None, 'selected_graduation_path_id': 'thesis',
            'course_codes': codes, 'courses': [ROWS[code] for code in codes], 'total_credits': 3 * len(codes),
            'program_id': 'synthetic-program', 'needs_review': False, 'review_reasons': []}


ALPHA = saved_plan('alpha', 'Phương án Alpha', ['H700', 'I800'])
BETA = saved_plan('beta', 'Phương án Beta', ['L110', 'M120', 'N130'])


class PlansServer(Server):
    def __init__(self, plans_mode='ready'):
        super().__init__()
        self.plans = [dict(ALPHA), dict(BETA)]
        self.plans_mode = plans_mode
        self.held_plans, self.failed_reads = [], 0

    def route(self, route):
        request = route.request
        if request.method == 'GET' and urlsplit(request.url).path == '/me/semester-plans':
            if self.plans_mode == 'hold':
                self.held_plans.append(route)
                return
            if self.plans_mode == 'unavailable':
                self.failed_reads += 1
                route.fulfill(status=503, json={'detail': 'temporary'})
                return
        super().route(route)


def passed(message):
    print(f'PASS: {message}', flush=True)


def main():
    errors, failures = [], []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)

        def open_page(server):
            context = browser.new_context(viewport={'width': 1440, 'height': 1000}, reduced_motion='reduce')
            context.set_default_timeout(5000)
            page = context.new_page()
            page.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
            page.on('pageerror', lambda error: errors.append(str(error)))
            dialogs = []
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
            page.route('**/*', server.route)
            page.goto(URL)
            return context, page, dialogs

        def settle(page, server):
            """Wait until no request is being made and the board has stopped changing."""
            planner = page.locator('#recommendation-planner')
            previous, quiet = None, 0
            for _ in range(60):
                page.wait_for_timeout(100)
                busy = planner.locator('.rp-busy').count() or page.evaluate(
                    'window.workspacePlanning.snapshot().loading')
                current = len(server.variants)
                quiet = quiet + 1 if not busy and current == previous else 0
                previous = current
                if quiet >= 5:
                    return
            raise AssertionError('the page never settled')

        def open_planner():
            """A planner with its suggested list, and the academic tools opened; nothing edited."""
            server = PlansServer()
            context, page, dialogs = open_page(server)
            planner = page.locator('#recommendation-planner')
            finder(planner)('none').click()
            expect(planner.locator('[data-course]')).to_have_count(6)
            settle(page, server)
            planner.locator('[data-key^="tools"]:visible').first.click()
            open_plan_tools(page)
            page.wait_for_selector('#semester-plan-picker option[value="beta"]', state='attached')
            return server, context, page, dialogs

        def tile(page):
            return page.locator('#course-planning-panel .course-status-summary > div').filter(
                has_text='Kế hoạch kỳ tới của bạn')

        def expect_loaded(page, plan):
            expect(page.locator('#semester-plan-title')).to_have_value(plan['title'])
            expect(page.locator('#semester-plan-picker')).to_have_value(plan['id'])
            rows = page.locator('#semester-plan-form [data-plan-course]')
            expect(rows).to_have_count(len(plan['course_codes']))
            assert sorted(rows.evaluate_all('nodes => nodes.map(n => n.dataset.planCourse)')) == plan['course_codes']

        def pick(page, server, plan):
            page.locator('#semester-plan-picker').select_option(plan['id'])
            settle(page, server)

        def unedited_picks_and_tile():
            server, context, page, dialogs = open_planner()
            expect(tile(page)).to_contain_text(NOTHING_OPEN)
            expect(tile(page)).not_to_contain_text(re.compile(r'(?<!\d)0 / \d'))
            passed('the plan tile says no plan is open instead of 0 / 18')
            # The second pick follows whatever the planner did in response to the first one.
            for plan in (ALPHA, BETA):
                pick(page, server, plan)
                assert dialogs == [], f'unexpected dialog when opening {plan["id"]}: {dialogs}'
                expect_loaded(page, plan)
            passed('picking saved plans without editing raises no dialog and loads each plan')
            expect(tile(page)).to_contain_text(re.compile(rf'(?<!\d){BETA["total_credits"]}\s*(/|TC)'))
            expect(tile(page)).not_to_contain_text(NOTHING_OPEN)
            passed('the plan tile shows the opened plan credits')
            context.close()

        def typed_title_is_protected():
            server, context, page, dialogs = open_planner()
            title = page.locator('#semester-plan-title')
            title.fill('Tên tôi tự gõ')
            page.locator('#semester-plan-picker').select_option('alpha')
            wait_until(page, lambda: dialogs)
            assert dialogs == [DISCARD], dialogs
            expect(title).to_have_value('Tên tôi tự gõ')
            expect(page.locator('#semester-plan-picker')).to_have_value('')
            passed('a typed title asks before being discarded, and dismissing keeps it')
            context.close()

        def undone_edit_is_no_change():
            server, context, page, dialogs = open_planner()
            title = page.locator('#semester-plan-title')
            pick(page, server, ALPHA)
            title.fill(ALPHA['title'] + ' thử')
            page.locator('#semester-plan-picker').select_option('beta')
            wait_until(page, lambda: dialogs)
            assert dialogs == [DISCARD], dialogs
            title.fill(ALPHA['title'])
            pick(page, server, BETA)
            assert dialogs == [DISCARD], f'asked although the title was put back: {dialogs}'
            expect_loaded(page, BETA)
            passed('a title typed and put back does not ask; a changed one does')
            context.close()

        def removed_course_is_protected():
            server, context, page, dialogs = open_planner()
            pick(page, server, ALPHA)
            assert dialogs == [], f'unexpected dialog when opening alpha: {dialogs}'
            expect_loaded(page, ALPHA)
            rows = page.locator('#semester-plan-form [data-plan-course]')
            page.locator('#semester-plan-form [data-plan-course="H700"] button').click()
            expect(rows).to_have_count(1)
            page.locator('#semester-plan-picker').select_option('beta')
            wait_until(page, lambda: dialogs)
            assert dialogs == [DISCARD], dialogs
            expect(page.locator('#semester-plan-picker')).to_have_value('alpha')
            expect(page.locator('#semester-plan-title')).to_have_value(ALPHA['title'])
            expect(rows).to_have_count(1)
            expect(rows).to_have_attribute('data-plan-course', 'I800')
            passed('a removed course asks before being discarded, and dismissing keeps the form')
            context.close()

        def loading_flag_on_success():
            server = PlansServer(plans_mode='hold')
            context, page, _ = open_page(server)
            wait_until(page, lambda: server.held_plans)
            value = page.evaluate(PLANS_LOADING)
            assert value is True, f'plansLoading while the request is held: {value!r}'
            server.plans_mode = 'ready'
            for route in server.held_plans:
                route.fulfill(json={'plans': server.plans})
            page.wait_for_function(f'{PLANS_LOADING} === false')
            page.wait_for_function('window.workspacePlanning.snapshot().savedPlans.length === 2')
            passed('plansLoading is true while saved plans are read and false after success')
            context.close()

        def loading_flag_on_failure():
            server = PlansServer(plans_mode='unavailable')
            context, page, _ = open_page(server)
            wait_until(page, lambda: server.failed_reads)
            page.wait_for_function(f'{PLANS_LOADING} === false')
            passed('plansLoading is false after a 503')
            context.close()

        try:
            for check in (unedited_picks_and_tile, typed_title_is_protected, undone_edit_is_no_change, removed_course_is_protected,
                          loading_flag_on_success, loading_flag_on_failure):
                try:
                    check()
                except Exception:
                    failures.append(check.__name__)
                    print(f'FAIL: {check.__name__}\n{traceback.format_exc()}', flush=True)
                    for context in browser.contexts:
                        context.close()
        finally:
            browser.close()

    if errors:
        print(f'FAIL: page errors: {errors}', flush=True)
    else:
        passed('no page errors')
    if failures or errors:
        sys.exit(1)


if __name__ == '__main__':
    main()
