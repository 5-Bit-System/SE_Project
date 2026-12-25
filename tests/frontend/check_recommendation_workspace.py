"""Recommendation UI against intercepted, invented data; no VNU, model or DB calls."""

import copy
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from tests.frontend.auth_fixture import session_payload
from tests.frontend.check_course_status import course
from tests.frontend.presentation_fixture import click_header_control, common_route


def main():
    evidence = Path('backups/recommendation_refinement_20261104/browser')
    evidence.mkdir(parents=True, exist_ok=True)
    auth = session_payload()
    group = {'id': 'ai-choice', 'name': 'Synthetic choice', 'required_credits': 3,
             'earned_credits': 0, 'remaining_credits': 3}
    rows = [course('B200', 'Môn bắt buộc minh họa', 3, requirement_type='required'),
            course('C300', 'Học máy minh họa', 3, requirement_type='elective', groups=[group]),
            course('D301', 'Môn tự chọn minh họa', 3, requirement_type='elective', groups=[group]),
            course('E400', '<img src=x onerror=alert(1)>', 4),
            course('F500', 'Môn nối tiếp không được lưu', 3, planning_eligible=False,
                   eligibility_basis='study_ahead', prerequisite_clauses=[['B200']]),
            course('G600', 'Môn nối tiếp của B200', 3, requirement_type='required',
                   planning_eligible=False, eligibility_basis='study_ahead',
                   prerequisite_clauses=[['B200']])]
    metadata = {row['code']: {**row, 'prerequisites': [['A100']],
                'prerequisite_status': 'verified', 'source_status': 'verified'} for row in rows}
    metadata['G600']['prerequisites'] = [['B200']]
    metadata['A100'] = {**course('A100', 'Môn nền tảng đã hoàn thành', 3), 'prerequisites': []}
    source = {'subject': 'synthetic-only', 'profile': {'program': 'Chương trình minh họa', 'cohort': '68'},
              'snapshot': {'digest': 'synthetic-snapshot', 'completeness': 'complete', 'attempts': [],
                           'source_summary': [
                               ['Điểm trung bình tích lũy hệ 4', '3,45'],
                               ['Tổng tín chỉ tích lũy', '90'],
                           ]}}
    plans, requests, errors, pending, variants_payloads, explain_payloads = [], [], [], [], [], []
    mode = 'ready'
    save_mode = 'saved'
    enhance_mode = 'llm'
    required_track = required_path = True
    blocked_path_alert = {
        'severity': 'blocked',
        'root_code': 'MAT3423',
        'root_name': 'Giải tích hàm <img src=x onerror=alert(1)>',
        'root_name_en': 'Functional Analysis <img src=x onerror=alert(1)>',
        'reason': 'prerequisite_unknown',
        'chain': ['MAT3423', 'MAT3407', 'MAT3362'],
        'affected': [
            {
                'code': 'MAT3362',
                'name': 'Cơ học giải tích',
                'name_en': 'Analytical Mechanics',
                'requirement': 'graduation',
            },
        ],
        'alternative_path_ids': ['thesis'],
    }
    extra_course_alert = {
        'severity': 'extra_course',
        'root_code': 'FLF1107',
        'root_name': 'Tiếng Anh B1',
        'root_name_en': 'English B1',
        'reason': 'choice_group_full',
        'chain': ['FLF1107', 'MAT1205E'],
        'affected': [
            {
                'code': 'MAT1205E',
                'name': 'Tiếng Anh chuyên ngành',
                'name_en': 'English for Specific Purposes',
                'requirement': 'required',
            },
        ],
        'alternative_path_ids': [],
    }

    def revision(query):
        return 'synthetic-' + query.get('selected_track_id', ['none'])[0] + '-' + query.get('selected_graduation_path_id', ['none'])[0]

    def build_plan_explanation(variant_id, selected_codes, *, use_llm=False):
        strategy_label = {'graduation': 'Ưu tiên tốt nghiệp', 'direction': 'Sát định hướng'}.get(variant_id, 'Cân bằng')
        if use_llm:
            return {
                'headline': f'Phương án {strategy_label.lower()} với B200 và C300 <img src=x onerror=alert(1)>',
                'bundle_rationale': 'Tổ hợp ưu tiên môn bắt buộc B200 cùng hướng Học máy để giữ cân bằng tiến độ.',
                'highlights': [
                    'Ưu tiên hoàn thành B200 trước các học phần tiếp theo.',
                    'Giữ tổng tín chỉ ở mức hợp lý cho kỳ tới.',
                ],
                'caveats': ['Trạng thái mở lớp kỳ tới chưa được xác minh; hãy đối chiếu thời khóa biểu chính thức khi đăng ký.'],
                'explanation_source': 'llm_grounded',
            }
        return {
            'headline': f'Đề xuất {len(selected_codes)} môn (10 TC) — {strategy_label}',
            'bundle_rationale': f'Tổ hợp gồm {len(selected_codes)} học phần với tổng 10 TC (mục tiêu 20 TC, biên ±2 TC) theo chiến lược {strategy_label}. Nội dung gắn với chủ đề: Học máy.',
            'highlights': [
                'Học lại điểm F: B200 được ưu tiên đưa vào kế hoạch kỳ này.',
                'Cân đối tải học kỳ ở mức 10/20 TC (cần thêm ít nhất 117 TC để đủ yêu cầu CTĐT).',
            ],
            'caveats': ['Trạng thái mở lớp kỳ tới chưa được xác minh; hãy đối chiếu thời khóa biểu chính thức khi đăng ký.'],
            'explanation_source': 'deterministic_fallback',
        }

    def build_variant_response(variant_id, expected_revision, *, use_llm=False):
        # G600 requires B200: the client must drop it even if a response lists both.
        selected_codes = (
            ['G600', 'B200', 'E400'] if variant_id == 'graduation'
            else ['C300', 'D301', 'F500'] if variant_id == 'direction'
            else ['B200', 'C300', 'E400']
        )
        return {
            'context_revision': expected_revision,
            'catalog_status': 'verified',
            'recommendations': [{**next(row for row in rows if row['code'] == code),
                'fit_probability': 0.42,
                'match_score_pct': 88,
                'eligibility_reason': (
                    ['Đủ điều kiện học cùng kỳ với học phần tiên quyết B200.']
                    if code == 'G600'
                    else ['Chưa hoàn thành môn này và đã thỏa các prerequisite trong catalog.']
                ),
                'transcript_signals': (
                    ['Học phần bắt buộc còn thiếu trong chương trình đào tạo.',
                     'Học song hành cùng học phần tiên quyết B200 trong học kỳ này.']
                    if code == 'G600'
                    else ['Học phần bắt buộc còn thiếu trong chương trình đào tạo.']
                ),
                'fit_reason': 'Phù hợp chủ đề bạn quan tâm: Học máy.',
                'reason': (
                    'Đủ điều kiện: Đủ điều kiện học cùng kỳ với học phần tiên quyết B200. Phù hợp: Phù hợp chủ đề bạn quan tâm: Học máy. Tiến độ bảng điểm: Học song hành cùng học phần tiên quyết B200 trong học kỳ này.'
                    if code == 'G600'
                    else 'Đủ điều kiện: Chưa hoàn thành môn này và đã thỏa các prerequisite trong catalog. Phù hợp: Phù hợp chủ đề bạn quan tâm: Học máy. Tiến độ bảng điểm: Học phần bắt buộc còn thiếu trong chương trình đào tạo.'
                )} for code in selected_codes],
            'warnings': [
                'Phương án có 10 tín chỉ, ít hơn mức 18–22 tín chỉ bạn chọn. Lý do: giới hạn 3 môn.',
                'Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.',
            ],
            'plan_explanation': build_plan_explanation(variant_id, selected_codes, use_llm=use_llm),
        }

    def intercept(route):
        nonlocal mode
        request = route.request
        parsed = urlsplit(request.url)
        path, query = parsed.path, parse_qs(parsed.query)
        requests.append((path, request.method))
        if path == '/auth/session':
            route.fulfill(json=auth)
        elif path == '/me/profile':
            route.fulfill(json=source)
        elif path == '/me/course-status':
            ready = ((not required_track or bool(query.get('selected_track_id')))
                     and (not required_path or bool(query.get('selected_graduation_path_id'))))
            route.fulfill(json={
                'status': 'ready' if ready else 'partial', 'can_plan': ready,
                'program_id': 'synthetic-program', 'program_name': 'Chương trình minh họa',
                'catalog_status': 'verified', 'context_revision': revision(query), 'plan_basis': 'a' * 64,
                'blocking_reasons': [] if ready else ['track_selection_required', 'graduation_selection_required'],
                'selections': {'track_required': required_track, 'path_required': required_path,
                    'tracks': [{'id': 'track-ai', 'name': 'Trí tuệ nhân tạo'}, {'id': 'track-software', 'name': 'Phần mềm'}],
                    'paths': [{'id': 'thesis', 'name': 'Khóa luận tốt nghiệp', 'allowed_track_ids': ['track-ai', 'track-software']},
                              {'id': 'courses', 'name': 'Học phần thay thế', 'allowed_track_ids': ['track-ai', 'track-software'],
                               'prerequisite_alerts': [blocked_path_alert]}] if required_path else []},
                'courses': {'completed': [metadata['A100']], 'eligible': copy.deepcopy(rows), 'blocked': []},
                'progress': {'total': {'earned_credits': 3, 'required_credits': 120, 'remaining_credits': 117}},
                'plan': {'course_codes': ['B200', 'C300'] if ready else [],
                         'max_credits': int(query.get('max_credits', ['20'])[0]), 'suggested_credits': 6 if ready else 0},
            })
        elif path == '/courses':
            route.fulfill(json=list(metadata.values()))
        elif path == '/me/academic-context':
            route.fulfill(json={'status': 'needs_policy_review' if mode == 'unready' else 'ready',
                'revision': revision(query), 'completed_course_codes': ['A100']})
        elif path == '/me/study-intent':
            route.fulfill(json={'context_revision': revision(query), 'shared_intent': None})
        elif path == '/me/recommendations/variants':
            payload = request.post_data_json
            assert request.headers['x-csrf-token'] == 'synthetic-browser-csrf'
            assert payload['max_credits'] == 20
            assert payload['selected_track_id'] == 'track-ai'
            assert payload['selected_graduation_path_id'] == 'thesis'
            assert 'preference' not in payload
            assert payload['form_input']['values']['workload'] == 'moderate'
            assert payload.get('language') in {'vi', 'en'}
            assert set(payload['variants'].keys()) == {'balanced', 'graduation', 'direction'}
            for variant_weights in payload['variants'].values():
                assert variant_weights['workload'] > 0
            assert 'passed_course_codes' not in payload and 'owner' not in payload
            assert isinstance(payload['include_narrative'], bool)
            variants_payloads.append(payload)
            if mode == 'clarification':
                route.fulfill(json={
                    'context_revision': payload['expected_revision'],
                    'intent': {'status': 'needs_clarification',
                               'questions': ['interest_topics: câu nhập bổ sung lựa chọn khác biểu mẫu; hãy xác nhận lại.']},
                    'variants': {},
                })
                return
            if mode == 'pending':
                pending.append(route)
                return
            if mode == 'failed':
                route.fulfill(status=503, json={'detail': 'temporary_failure'})
                return
            if mode == 'partial':
                route.fulfill(json={
                    'context_revision': payload['expected_revision'],
                    'variants': {
                        'balanced': build_variant_response('balanced', payload['expected_revision']),
                        'graduation': build_variant_response('graduation', payload['expected_revision']),
                        'direction': {'status': 'error', 'status_code': 503, 'error': 'temporary_failure'},
                    },
                })
                return
            if mode == 'prereq_alerts':
                route.fulfill(json={
                    'context_revision': payload['expected_revision'],
                    'variants': {
                        'balanced': {
                            **build_variant_response('balanced', payload['expected_revision']),
                            'prerequisite_alerts': [blocked_path_alert],
                        },
                        'graduation': {
                            **build_variant_response('graduation', payload['expected_revision']),
                            'prerequisite_alerts': [extra_course_alert],
                        },
                        'direction': {
                            'context_revision': payload['expected_revision'],
                            'catalog_status': 'verified',
                            'recommendations': [],
                            'warnings': [],
                            'plan_explanation': None,
                            'prerequisite_alerts': [blocked_path_alert, extra_course_alert],
                        },
                    },
                })
                return
            if 'B200' in payload.get('in_progress_course_codes', []):
                # B200 is being studied: its follow-up G600 is recommended without it.
                follow_up = build_variant_response('graduation', payload['expected_revision'])
                follow_up['recommendations'] = [row for row in follow_up['recommendations']
                                                if row['code'] != 'B200']
                route.fulfill(json={
                    'context_revision': payload['expected_revision'],
                    'in_progress_course_codes': ['B200'],
                    'variants': {variant_id: follow_up
                                 for variant_id in ('balanced', 'graduation', 'direction')},
                })
                return
            primary = payload.get('primary_variant', 'balanced')
            route.fulfill(json={
                'context_revision': payload['expected_revision'],
                'variants': {
                    variant_id: build_variant_response(
                        variant_id,
                        payload['expected_revision'],
                        use_llm=(payload['include_narrative'] and enhance_mode == 'llm' and variant_id == primary),
                    )
                    for variant_id in ('balanced', 'graduation', 'direction')
                },
            })
        elif path == '/me/recommendations/explain':
            payload = request.post_data_json
            assert request.headers['x-csrf-token'] == 'synthetic-browser-csrf'
            assert isinstance(payload.get('course_codes'), list) and len(payload['course_codes']) > 0
            assert payload.get('language') in {'vi', 'en'}
            explain_payloads.append(payload)
            if enhance_mode == 'error':
                route.fulfill(status=503, json={'detail': 'narrative_temporarily_unavailable'})
                return
            weights = payload['ranking_weights']
            variant_id = 'graduation' if weights['course_type'] > .4 else 'direction' if weights['topic'] > .4 else 'balanced'
            route.fulfill(json={
                'context_revision': payload['expected_revision'],
                'plan_explanation': build_plan_explanation(variant_id, payload['course_codes'], use_llm=(enhance_mode == 'llm')),
            })
        elif path == '/me/recommendations':
            payload = request.post_data_json
            weights = payload['ranking_weights']
            variant_id = 'graduation' if weights['course_type'] > .4 else 'direction' if weights['topic'] > .4 else 'balanced'
            route.fulfill(json=build_variant_response(
                variant_id,
                payload['expected_revision'],
                use_llm=(bool(payload.get('include_narrative')) and enhance_mode == 'llm'),
            ))
        elif path == '/me/semester-plans' and request.method == 'GET':
            route.fulfill(json={'plans': plans})
        elif path == '/me/semester-plans' and request.method == 'POST':
            assert request.headers['x-csrf-token'] == 'synthetic-browser-csrf'
            if save_mode == 'failed':
                route.fulfill(status=409, json={'detail': 'context_changed'})
                return
            payload = request.post_data_json
            assert payload['expected_basis'] == 'a' * 64
            assert 'F500' not in payload['course_codes']
            if 'G600' in payload['course_codes']:
                assert payload['in_progress_course_codes'] == ['B200']
                assert 'B200' not in payload['course_codes']
            else:
                assert 'in_progress_course_codes' not in payload
            saved_rows = [row for row in rows if row['code'] in payload['course_codes']]
            result = {**payload, 'id': str(len(plans) + 1), 'version': 1, 'courses': saved_rows,
                'program_id': 'synthetic-program', 'total_credits': sum(row['credits'] for row in saved_rows),
                'needs_review': False, 'review_reasons': []}
            plans.append(result)
            if save_mode == 'uncertain':
                route.abort('failed')  # The server committed, but the response was lost.
                return
            route.fulfill(status=201, json=result)
        elif not common_route(route):
            route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, reduced_motion='no-preference',
            record_video_dir=str(evidence / 'recording'), record_video_size={'width': 1440, 'height': 1000})
        page = context.new_page()
        page.clock.set_fixed_time(datetime(2026, 11, 4, 1, tzinfo=timezone.utc))
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', intercept)
        page.goto('http://127.0.0.1:8000/?planner=old#recommend')
        expect(page.locator('[data-rec-direction="track-ai"]')).to_be_visible()
        expect(page.locator('.rec-source-status')).to_have_count(0)
        expect(page.locator('.rec-algorithm-guide')).to_have_count(0)
        expect(page.locator('#academic-plan-tools')).to_be_hidden()
        results_modal = page.locator('#rec-results-modal')
        course_subview = results_modal.locator('[data-rec-subview="course"]')
        compare_subview = results_modal.locator('[data-rec-subview="compare"]')
        save_subview = results_modal.locator('[data-rec-subview="save"]')
        reopen_btn = page.locator('#rec-reopen-results')

        def close_results_modal():
            if results_modal.count() > 0 and results_modal.is_visible():
                results_modal.locator('#rec-results-close').click()
                expect(results_modal).not_to_be_visible()
        page.screenshot(path=str(evidence / 'landing-light-1440.png'), full_page=True)
        expect(page.locator('#rec-goal')).to_have_count(0)
        expect(page.locator('#rec-step-next')).to_be_disabled()
        page.locator('[data-rec-direction="track-ai"]').click()
        expect(page.locator('[data-rec-direction="track-ai"]')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('.rec-question')).to_have_attribute('data-step', 'direction')
        expect(page.locator('#rec-step-next')).to_be_enabled()
        page.locator('[data-rec-direction="custom"]').click()
        expect(page.locator('#rec-custom-direction')).to_be_focused()
        expect(page.locator('#rec-goal')).to_have_count(0)
        page.locator('#rec-custom-direction').fill('An toàn thông tin')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-custom-direction')).to_be_visible()  # Required curriculum track is still missing.
        page.locator('#rec-custom-track').select_option('track-ai')
        page.locator('#rec-custom-direction').fill('   ')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-custom-direction')).to_be_visible()
        page.locator('#rec-custom-direction').fill('An toàn thông tin')
        page.locator('#rec-step-next').click()
        assert page.locator('.rec-flying-chip').count() == 1
        expect(page.locator('.rec-answer').first).to_contain_text('An toàn thông tin')
        expect(page.locator('#rec-goal')).to_have_count(0)
        expect(page.locator('#rec-credit-budget')).to_have_value('20')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('min', '18')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('max', '20')
        page.locator('#rec-credit-budget').fill('0')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-credit-budget')).to_be_visible()
        page.locator('[data-rec-load="light"]').click()
        expect(page.locator('#rec-credit-budget')).to_have_value('17')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('min', '14')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('max', '17')
        slider = page.locator('.rec-budget input[type=range]')
        slider.focus()
        page.keyboard.press('Home')
        expect(page.locator('#rec-credit-budget')).to_have_value('14')
        page.locator('#rec-credit-budget').fill('13')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-credit-budget')).to_be_visible()
        page.locator('[data-rec-load="heavy"]').click()
        expect(page.locator('#rec-credit-budget')).to_have_value('21')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('min', '21')
        expect(page.locator('#rec-credit-budget')).to_have_attribute('max', '22')  # 120-credit programme: floor(3/2 * 120/8)
        slider.focus()
        page.keyboard.press('End')
        expect(page.locator('#rec-credit-budget')).to_have_value('22')
        page.locator('[data-rec-load="moderate"]').click()
        expect(page.locator('#rec-credit-budget')).to_have_value('20')
        slider.focus()
        page.keyboard.press('Home')
        expect(page.locator('#rec-credit-budget')).to_have_value('18')
        slider.focus()
        page.keyboard.press('End')
        expect(page.locator('#rec-credit-budget')).to_have_value('20')
        page.screenshot(path=str(evidence / 'credit-ranges.png'))
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_have_count(0)
        assert page.locator('#rec-target-semester option').evaluate_all('nodes => nodes.map(node => node.value)') == ['1', '2']
        assert page.locator('#rec-target-year option').evaluate_all('nodes => nodes.map(node => node.value)') == ['2026', '2027', '2028']
        expect(page.locator('.rec-question')).to_contain_text('K68 vào học năm 2023')
        page.screenshot(path=str(evidence / 'cohort-window.png'))
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_have_count(0)
        thesis_option = page.locator('[data-rec-path="thesis"]')
        courses_option = page.locator('[data-rec-path="courses"]')
        assert 'is-recommended' in (thesis_option.get_attribute('class') or '')
        expect(thesis_option.locator('.rec-choice-badge.is-recommended')).to_contain_text('Đề xuất')
        expect(thesis_option.locator('.rec-choice-badge.is-recommended')).to_contain_text('3,45')
        expect(thesis_option.locator('[data-rec-prereq-badge]')).to_have_count(0)
        expect(courses_option).to_be_enabled()
        expect(courses_option.locator('[data-rec-prereq-badge="blocked"]')).to_be_visible()
        expect(page.locator('.rec-question [role="note"]')).to_have_count(0)
        expect(page.locator('#rec-step-next')).to_be_disabled()
        courses_option.click()
        expect(courses_option).to_have_attribute('aria-pressed', 'true')
        wizard_notice = page.locator('.rec-question [role="note"][data-rec-prereq-notice="true"]')
        expect(wizard_notice).to_be_visible()
        choices_box = page.locator('.rec-question .rec-choices').bounding_box()
        notice_box = wizard_notice.bounding_box()
        assert choices_box is not None and notice_box is not None
        assert notice_box['y'] >= choices_box['y'] + choices_box['height'] - 2
        wizard_notice_text = wizard_notice.inner_text()
        assert 'Giải tích hàm' in wizard_notice_text and 'MAT3423' in wizard_notice_text
        assert 'Cơ học giải tích' in wizard_notice_text and 'MAT3362' in wizard_notice_text
        assert 'Khóa luận tốt nghiệp' in wizard_notice_text
        assert 'Khoa' in wizard_notice_text
        assert wizard_notice.locator('img').count() == 0
        page.set_viewport_size({'width': 375, 'height': 812})
        click_header_control(page, '[data-theme-choice="dark"]')
        page.wait_for_timeout(150)
        expect(wizard_notice).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        click_header_control(page, '[data-theme-choice="light"]')
        page.set_viewport_size({'width': 1440, 'height': 1000})
        thesis_option.click()
        expect(thesis_option).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('.rec-question [role="note"]')).to_have_count(0)
        expect(page.locator('#rec-goal')).to_have_count(0)
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_be_visible()
        page.locator('#rec-step-back').click()
        expect(page.locator('#rec-goal')).to_have_count(0)
        expect(page.locator('[data-rec-path="thesis"]')).to_have_attribute('aria-pressed', 'true')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_be_visible()
        assert plans == []
        expect(page.locator('#rec-include-narrative')).not_to_be_checked()
        page.locator('#rec-goal').fill('Mình muốn ưu tiên học máy.')
        page.locator('.rec-send').click()
        expect(page.locator('.rec-free-goal')).to_contain_text('ưu tiên học máy')
        page.locator('#rec-generate').click()
        expect(results_modal).to_be_visible(timeout=15000)
        expect(results_modal.locator('#rec-save')).to_be_visible()
        expect(results_modal.locator('#rec-save')).to_be_enabled(timeout=15000)
        expect(results_modal.locator('#rec-compare')).to_be_visible()
        expect(results_modal.locator('#rec-compare')).to_be_enabled()
        expect(results_modal.locator('#rec-results-close')).to_be_visible()
        assert page.locator('.rec-dialog').count() == 1
        assert page.locator('.rec-course').first.evaluate("element => element.getAnimations().some(animation => animation.playState === 'running')")
        assert len([item for item in requests if item == ('/me/recommendations/variants', 'POST')]) == 1
        assert ('/me/recommendations', 'POST') not in requests
        assert len(variants_payloads) == 1 and variants_payloads[0]['include_narrative'] is False
        expect(page.locator('.rec-course')).to_have_count(3)
        expect(results_modal.locator('[data-rec-prereq-notice]')).to_have_count(0)
        expect(page.locator('.rec-course').first).to_contain_text('Phù hợp 88%')
        assert page.locator('.rec-course img').count() == 0
        assert '10 / 20 tín chỉ' in page.locator('.rec-plan-caption').inner_text()
        # What concerns this request is shown at once; the standing note stays collapsed.
        expect(page.locator('.rec-request-notice li')).to_have_count(1)
        expect(page.locator('.rec-request-notice')).to_contain_text('ít hơn mức 18–22 tín chỉ')
        expect(page.locator('.rec-result-warnings li')).to_have_count(1)
        expect(page.locator('.rec-result-warnings li')).to_be_hidden()
        page.screenshot(path=str(evidence / 'request-notice.png'))
        expect(page.locator('.rec-plan-explanation')).to_be_visible()
        expect(page.locator('.rec-plan-explanation')).to_have_attribute('data-explanation-source', 'deterministic_fallback')
        expect(page.locator('.rec-plan-source-badge')).to_contain_text('Tổng hợp từ dữ liệu chương trình')
        expect(page.locator('.rec-plan-headline')).to_contain_text('Đề xuất 3 môn (10 TC) — Cân bằng')
        expect(page.locator('#rec-enhance-explanation')).to_be_visible()
        enhance_mode = 'error'
        page.locator('#rec-enhance-explanation').click()
        expect(page.locator('.rec-plan-enhance-notice')).to_contain_text('Không kết nối được dịch vụ AI lúc này')
        expect(page.locator('.rec-course')).to_have_count(3)
        expect(results_modal.locator('[data-rec-prereq-notice]')).to_have_count(0)
        expect(page.locator('.rec-plan-explanation')).to_have_attribute('data-explanation-source', 'deterministic_fallback')
        enhance_mode = 'llm'
        page.locator('#rec-enhance-explanation').click()
        expect(page.locator('.rec-plan-explanation')).to_have_attribute('data-explanation-source', 'llm_grounded')
        expect(page.locator('.rec-plan-explanation.is-llm')).to_be_visible()
        expect(page.locator('.rec-plan-source-badge')).to_contain_text('Tổng hợp AI · bám sát dữ liệu')
        expect(page.locator('.rec-plan-headline')).to_contain_text('Phương án cân bằng với B200 và C300')
        expect(page.locator('#rec-enhance-explanation')).to_have_count(0)
        expect(page.locator('.rec-plan-enhance-notice')).to_have_count(0)
        assert page.locator('.rec-plan-explanation img').count() == 0
        expect(page.locator('.rec-algorithm-guide')).to_have_count(0)
        page.screenshot(path=str(evidence / 'results-light-1440.png'), full_page=True)
        assert len(explain_payloads) == 2
        modal_body = results_modal.locator('.rec-results-modal-body')
        modal_header = results_modal.locator('.rec-results-modal-header')
        last_course = results_modal.locator('.rec-course').last
        last_why_btn = last_course.get_by_role('button', name='Vì sao môn này?', exact=True)
        edit_plan_btn = results_modal.get_by_role('button', name='Chỉnh sửa phương án', exact=True)
        for viewport_label, viewport_size in (
            ('desktop', {'width': 1366, 'height': 640}),
            ('mobile', {'width': 390, 'height': 640}),
        ):
            page.set_viewport_size(viewport_size)
            modal_body.evaluate('el => { el.scrollTop = 0; }')
            page.wait_for_timeout(100)
            metrics_before = modal_body.evaluate('el => ({ scrollHeight: el.scrollHeight, clientHeight: el.clientHeight })')
            assert metrics_before['scrollHeight'] > metrics_before['clientHeight'], (viewport_label, metrics_before)
            header_top_before = modal_header.evaluate('el => el.getBoundingClientRect().top')
            page_scroll_before = page.evaluate('window.scrollY')
            body_box = modal_body.bounding_box()
            assert body_box is not None, viewport_label
            page.mouse.move(body_box['x'] + body_box['width'] / 2, body_box['y'] + body_box['height'] / 2)
            page.mouse.wheel(0, 600)
            page.wait_for_timeout(150)
            last_course.scroll_into_view_if_needed()
            page.wait_for_timeout(100)
            scroll_top_after = modal_body.evaluate('el => el.scrollTop')
            assert scroll_top_after > 0, (viewport_label, scroll_top_after)
            body_box_after = modal_body.bounding_box()
            assert body_box_after is not None, viewport_label
            body_top = body_box_after['y']
            body_bottom = body_box_after['y'] + body_box_after['height']
            for target_label, target_locator in (
                ('last_course', last_course),
                ('last_why_btn', last_why_btn),
            ):
                target_box = target_locator.bounding_box()
                assert target_box is not None, (viewport_label, target_label)
                assert target_box['y'] >= body_top - 2 and target_box['y'] + target_box['height'] <= body_bottom + 2, (
                    viewport_label,
                    target_label,
                    target_box,
                    body_box_after,
                )
            edit_plan_btn.scroll_into_view_if_needed()
            page.wait_for_timeout(100)
            edit_box = edit_plan_btn.bounding_box()
            assert edit_box is not None, (viewport_label, 'edit_plan_btn')
            assert edit_box['y'] >= body_top - 2 and edit_box['y'] + edit_box['height'] <= body_bottom + 2, (
                viewport_label,
                'edit_plan_btn',
                edit_box,
                body_box_after,
            )
            header_top_after = modal_header.evaluate('el => el.getBoundingClientRect().top')
            assert abs(header_top_after - header_top_before) < 2, (viewport_label, header_top_before, header_top_after)
            assert page.evaluate('window.scrollY') == page_scroll_before, (viewport_label, page_scroll_before)
        page.set_viewport_size({'width': 1440, 'height': 1000})
        modal_body.evaluate('el => { el.scrollTop = 0; }')
        page.wait_for_timeout(100)
        page.locator('[data-rec-pin="B200"]').click()
        expect(page.locator('.rec-constraint-bar')).to_be_visible()
        expect(page.locator('.rec-constraint-bar')).to_contain_text('Ghim: B200')
        expect(page.locator('.rec-stale-banner')).to_be_visible()
        expect(page.locator('.rec-course')).to_have_count(3)
        expect(results_modal.locator('[data-rec-prereq-notice]')).to_have_count(0)
        page.locator('[data-rec-pin="B200"]').click()
        expect(page.locator('.rec-constraint-bar')).to_have_count(0)
        results_modal.locator('.rec-course').first.get_by_role('button', name='Vì sao môn này?', exact=True).click()
        expect(results_modal).to_be_visible()
        expect(course_subview).to_be_visible()
        assert page.locator('.rec-dialog').count() == 1
        dialog_text = course_subview.inner_text()
        assert 'A100: Môn nền tảng đã hoàn thành' in dialog_text
        assert dialog_text.count('Phù hợp chủ đề bạn quan tâm: Học máy.') == 1
        assert dialog_text.count('Học phần bắt buộc còn thiếu trong chương trình đào tạo.') == 1
        page.keyboard.press('Escape')
        expect(course_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant]')).to_have_count(3)
        results_modal.locator('[data-rec-variant="direction"]').click()
        expect(page.locator('.rec-course')).to_have_count(1)
        assert 'C300' in page.locator('.rec-course').inner_text()
        expect(page.locator('.rec-plan-explanation')).to_have_attribute('data-explanation-source', 'deterministic_fallback')
        expect(page.locator('#rec-enhance-explanation')).to_be_visible()
        results_modal.locator('#rec-compare').click()
        expect(results_modal).to_be_visible()
        expect(compare_subview).to_be_visible()
        assert page.locator('.rec-dialog').count() == 1
        expect(compare_subview.locator('table')).to_be_visible()
        assert 'E400' in compare_subview.locator('table').inner_text()
        page.keyboard.press('Escape')
        expect(compare_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant]')).to_have_count(3)
        results_modal.locator('[data-rec-variant="balanced"]').click()
        expect(page.locator('.rec-plan-explanation')).to_have_attribute('data-explanation-source', 'llm_grounded')
        # G600 requires B200, so it is dropped from a bundle that lists both.
        results_modal.locator('[data-rec-variant="graduation"]').click()
        expect(page.locator('.rec-course')).to_have_count(2)
        expect(results_modal.locator('[data-rec-course="G600"]')).to_have_count(0)
        results_modal.locator('[data-rec-course="B200"]').get_by_role('button', name='Vì sao môn này?', exact=True).click()
        expect(course_subview).to_be_visible()
        assert page.locator('.rec-dialog').count() == 1
        assert 'học cùng kỳ' not in course_subview.inner_text()
        page.keyboard.press('Escape')
        expect(course_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant]')).to_have_count(3)
        results_modal.get_by_role('button', name='Chỉnh sửa phương án', exact=True).click()
        expect(page.locator('#academic-plan-tools')).to_have_attribute('open', '')
        expect(page.locator('#semester-plans [data-plan-course="B200"]')).to_be_visible()
        expect(page.locator('#semester-plans [data-plan-course="G600"]')).to_have_count(0)
        expect(results_modal).not_to_be_visible()
        variants_req_count = requests.count(('/me/recommendations/variants', 'POST'))
        if not results_modal.is_visible():
            reopen_btn.click()
            expect(results_modal).to_be_visible()
            assert requests.count(('/me/recommendations/variants', 'POST')) == variants_req_count
        results_modal.locator('[data-rec-variant="graduation"]').click()
        save_mode = 'saved'
        results_modal.locator('#rec-save').click()
        expect(save_subview).to_be_visible()
        assert page.locator('.rec-dialog').count() == 1
        save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).click()
        expect(page.locator('.rec-save-success')).to_contain_text('Đã lưu phương án')
        assert set(plans[-1]['course_codes']) == {'B200', 'E400'}
        page.keyboard.press('Escape')
        expect(save_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant]')).to_have_count(3)
        plans.clear()
        results_modal.locator('[data-rec-variant="balanced"]').click()
        save_mode = 'failed'
        results_modal.locator('#rec-save').click()
        expect(save_subview).to_be_visible()
        save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).click()
        expect(page.locator('#rec-save-status')).to_contain_text('đã thay đổi')
        assert not plans and page.locator('.rec-save-success').count() == 0
        page.keyboard.press('Escape')
        expect(save_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        save_mode = 'saved'
        results_modal.locator('#rec-save').click()
        expect(save_subview).to_be_visible()
        save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).click()
        expect(page.locator('.rec-save-success')).to_contain_text('Đã lưu phương án')
        assert len(plans) == 1
        page.screenshot(path=str(evidence / 'saved.png'))
        page.keyboard.press('Escape')
        expect(save_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        save_mode = 'uncertain'
        results_modal.locator('[data-rec-variant="direction"]').click()
        results_modal.locator('#rec-save').click()
        expect(save_subview).to_be_visible()
        save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).click()
        expect(page.locator('#rec-save-status')).to_contain_text('Chưa xác nhận được kết quả lưu')
        assert len(plans) == 2 and page.locator('.rec-save-success').count() == 0
        assert save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).is_disabled()
        page.keyboard.press('Escape')
        expect(save_subview).not_to_be_visible()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('#rec-save')).to_have_text('Kiểm tra kết quả lưu')
        post_count = requests.count(('/me/semester-plans', 'POST'))
        results_modal.locator('#rec-save').click()
        assert page.locator('#academic-plan-tools').evaluate('element => element.open')
        assert requests.count(('/me/semester-plans', 'POST')) == post_count
        page.locator('#academic-plan-tools > summary').click()
        variants_req_count = requests.count(('/me/recommendations/variants', 'POST'))
        if results_modal.is_visible():
            results_modal.locator('#rec-results-close').click()
            expect(results_modal).not_to_be_visible()
        expect(reopen_btn).to_be_visible()
        expect(reopen_btn).to_contain_text('Xem lại 3 phương án vừa tạo')
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant]')).to_have_count(3)
        assert requests.count(('/me/recommendations/variants', 'POST')) == variants_req_count
        results_modal.locator('[data-rec-variant="balanced"]').click()
        results_modal.locator('#rec-results-close').click()
        expect(results_modal).not_to_be_visible()
        expect(reopen_btn).to_be_visible()
        expect(reopen_btn).to_contain_text('Xem lại 3 phương án vừa tạo')
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        assert requests.count(('/me/recommendations/variants', 'POST')) == variants_req_count
        page.keyboard.press('Escape')
        expect(results_modal).not_to_be_visible()
        expect(reopen_btn).to_be_visible()
        expect(reopen_btn).to_contain_text('Xem lại 3 phương án vừa tạo')
        assert requests.count(('/me/recommendations/variants', 'POST')) == variants_req_count
        save_mode = 'saved'
        for width in (1440, 1024, 390):
            page.set_viewport_size({'width': width, 'height': 1000})
            for theme in ('light', 'dark'):
                close_results_modal()
                click_header_control(page, f'[data-theme-choice="{theme}"]')
                page.wait_for_timeout(300)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, theme, 'closed')
                reopen_btn.click()
                expect(results_modal).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, theme, 'open')
                assert results_modal.evaluate('element => element.scrollWidth <= element.clientWidth + 1'), (width, theme, 'modal')
                heading, close = (page.locator(target).bounding_box() for target in ('#rec-results-modal-title', '#rec-results-close'))
                assert close['y'] < heading['y'] + heading['height'] and close['x'] >= heading['x'] + heading['width'], (width, 'close')
                page.screenshot(path=str(evidence / f'results-{theme}-{width}.png'), full_page=True)
                close_results_modal()
        page.locator('.rec-mobile-roadmap').click()
        expect(page.locator('.rec-roadmap-sheet')).to_be_visible()
        page.keyboard.press('Escape')
        click_header_control(page, '[data-language-choice=en]')
        expect(page.get_by_role('heading', name='Next-term suggestions', exact=True)).to_be_visible()
        expect(page.locator('.rec-algorithm-guide')).to_have_count(0)
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        expect(page.locator('.rec-plan-source-badge')).to_contain_text('AI summary · data-grounded (EN)')
        expect(page.locator('.rec-plan-headline')).to_contain_text('Phương án cân bằng với B200 và C300')
        expect(page.locator('.rec-plan-caveats')).to_contain_text('Next-term course offerings are not verified; check the official timetable when registering.')
        expect(page.locator('.rec-course-reason').first).to_contain_text('Matches your focus topics: Machine Learning.')
        results_modal.locator('.rec-course').first.get_by_role('button', name='Why this course?', exact=True).click()
        expect(course_subview).to_be_visible()
        expect(course_subview).to_contain_text('Goal alignment:')
        expect(course_subview).to_contain_text('Remaining required course in your curriculum.')
        page.keyboard.press('Escape')
        expect(course_subview).not_to_be_visible()
        results_modal.locator('[data-rec-variant="graduation"]').click()
        expect(results_modal.locator('[data-rec-course="G600"]')).to_have_count(0)
        page.emulate_media(reduced_motion='reduce')
        results_modal.locator('[data-rec-variant="direction"]').click()
        expect(page.locator('.rec-plan-source-badge')).to_contain_text('Curriculum & transcript summary')
        expect(page.locator('.rec-plan-headline')).to_contain_text('Suggested 3 courses (10 cr) — Interest focus')
        expect(page.locator('.rec-plan-rationale')).to_contain_text('Bundle of 3 courses totaling 10 cr (target 20 cr, ±2 cr band) under the Interest focus strategy.')
        expect(page.locator('.rec-plan-highlights')).to_contain_text('F-grade retake: B200 prioritized in this term plan.')
        assert page.locator('.rec-flying-chip').count() == 0
        results_modal.locator('[data-rec-variant="balanced"]').click()
        close_results_modal()
        click_header_control(page, '[data-language-choice=vi]')
        page.set_viewport_size({'width': 1440, 'height': 1000})
        variants_payloads.clear()
        page.locator('#rec-include-narrative').check()
        page.locator('#rec-generate').click()
        expect(results_modal).to_be_visible(timeout=15000)
        expect(page.locator('.rec-plan-explanation.is-llm')).to_be_visible(timeout=15000)
        assert len(variants_payloads) == 1
        assert variants_payloads[0]['include_narrative'] is True
        assert variants_payloads[0]['primary_variant'] == 'balanced'
        close_results_modal()
        page.locator('#rec-include-narrative').uncheck()
        # A cohort refresh in the same session must invalidate the old graduation goal.
        page.evaluate("""() => {
          const value = window.workspacePlanning.snapshot(); value.profile.cohort = '69';
          document.dispatchEvent(new CustomEvent('workspace:planning-state', {detail: value}));
        }""")
        expect(page.locator('#rec-goal')).to_have_count(0)
        expect(page.locator('#rec-target-year option')).to_have_count(4)
        assert page.locator('#rec-target-year option').last.get_attribute('value') == '2029'
        page.evaluate("""() => {
          const value = window.workspacePlanning.snapshot(); value.profile.cohort = '68';
          document.dispatchEvent(new CustomEvent('workspace:planning-state', {detail: value}));
        }""")
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_be_visible()
        mode = 'unready'
        page.locator('#rec-generate').click()
        expect(page.locator('.rec-error')).to_contain_text('chưa đủ xác minh')
        assert page.locator('.rec-course').count() == 0
        close_results_modal()
        mode = 'partial'
        page.locator('#rec-generate').click()
        expect(results_modal).to_be_visible()
        expect(results_modal.locator('[data-rec-variant="balanced"]')).to_be_visible()
        results_modal.locator('[data-rec-variant="balanced"]').click()
        expect(results_modal.locator('#rec-save')).to_be_enabled()
        results_modal.locator('[data-rec-variant="direction"]').click()
        expect(page.locator('#rec-plan-content .rec-error')).to_be_visible()
        assert page.locator('.rec-course').count() == 0
        assert results_modal.locator('#rec-compare').is_enabled()
        close_results_modal()
        mode = 'failed'
        page.locator('#rec-generate').click()
        expect(page.locator('#rec-plan-content .rec-error')).to_be_visible()
        assert page.locator('.rec-course').count() == 0
        close_results_modal()
        mode = 'clarification'
        page.locator('#rec-generate').click()
        expect(page.locator('#rec-plan-content .rec-error')).to_contain_text('Chủ đề quan tâm: câu nhập bổ sung lựa chọn khác biểu mẫu; hãy xác nhận lại.')
        expect(page.locator('#rec-plan-content .rec-error')).to_contain_text('Gợi ý:')
        expect(page.locator('#rec-plan-content .rec-error #rec-resolve-combine')).to_be_visible()
        expect(page.locator('#rec-plan-content .rec-error #rec-resolve-note')).to_be_visible()
        assert page.locator('.rec-course').count() == 0
        assert not page.locator('#rec-save').count() or not page.locator('#rec-save').is_enabled()
        close_results_modal()
        expect(page.locator('#rec-roadmap')).to_contain_text('Cần xác nhận lại trong cửa sổ kết quả')
        page.locator('#rec-roadmap .rec-roadmap-empty-status.is-action').click()
        expect(results_modal).to_be_visible()
        mode = 'ready'
        variants_payloads.clear()
        results_modal.locator('#rec-resolve-combine').click()
        expect(results_modal.locator('.rec-course').first).to_be_visible(timeout=15000)
        assert len(variants_payloads) == 1
        assert 'Thêm' in variants_payloads[0]['goal']
        close_results_modal()
        # A follow-up of an in-progress course is kept, explained, saved and reloaded.
        def toggle_studying_b200():
            panel = page.locator('.rec-advanced-panel')
            if panel.get_attribute('open') is None:
                panel.locator('summary').click()
            panel.locator('input[value="B200"]').click()

        toggle_studying_b200()
        page.locator('#rec-generate').click()
        expect(results_modal).to_be_visible(timeout=15000)
        results_modal.locator('[data-rec-variant="graduation"]').click()
        expect(results_modal.locator('.rec-course')).to_have_count(2)
        expect(results_modal.locator('[data-rec-course="B200"]')).to_have_count(0)
        results_modal.locator('[data-rec-course="G600"]').get_by_role('button', name='Vì sao môn này?', exact=True).click()
        expect(course_subview).to_contain_text('B200: Môn bắt buộc minh họa (Đang học)')
        page.keyboard.press('Escape')
        expect(course_subview).not_to_be_visible()
        save_mode = 'saved'
        results_modal.locator('#rec-save').click()
        save_subview.get_by_role('button', name='Xác nhận lưu', exact=True).click()
        expect(page.locator('.rec-save-success')).to_contain_text('Đã lưu phương án')
        assert plans[-1]['in_progress_course_codes'] == ['B200']
        page.keyboard.press('Escape')
        expect(save_subview).not_to_be_visible()
        results_modal.get_by_role('button', name='Chỉnh sửa phương án', exact=True).click()
        expect(results_modal).not_to_be_visible()
        follow_up_row = page.locator('#semester-plans [data-plan-course="G600"]')
        expect(follow_up_row).to_contain_text('giả định đạt môn đang học B200')
        assert 'Cần kiểm tra' not in follow_up_row.inner_text()
        saved_count = len(plans)
        page.locator('#semester-plan-form button[type=submit]').click()
        expect(page.locator('#semester-plans')).to_contain_text('Đã lưu kế hoạch.')
        assert len(plans) == saved_count + 1
        page.locator('#semester-plan-picker').select_option('')
        expect(follow_up_row).to_have_count(0)
        page.locator('#semester-plan-picker').select_option(plans[-1]['id'])
        expect(follow_up_row).to_contain_text('giả định đạt môn đang học B200')
        assert 'Cần kiểm tra' not in follow_up_row.inner_text()
        page.locator('#semester-plan-picker').select_option('')
        toggle_studying_b200()
        mode = 'prereq_alerts'
        page.locator('#rec-generate').click()
        expect(results_modal).to_be_visible(timeout=15000)
        results_modal.locator('[data-rec-variant="balanced"]').click()
        results_notice = results_modal.locator('#rec-plan-content [role="note"][data-rec-prereq-notice="true"]')
        expect(results_notice).to_be_visible()
        expect(results_modal.locator('.rec-course')).to_have_count(3)
        res_notice_box = results_notice.bounding_box()
        res_grid_box = results_modal.locator('.rec-course-grid').bounding_box()
        assert res_notice_box is not None and res_grid_box is not None
        assert res_notice_box['y'] + res_notice_box['height'] <= res_grid_box['y'] + 2
        blocked_text = results_notice.inner_text()
        assert 'Giải tích hàm' in blocked_text and 'MAT3423' in blocked_text
        assert 'Cơ học giải tích' in blocked_text and 'MAT3362' in blocked_text
        assert 'Khóa luận tốt nghiệp' in blocked_text and 'Khoa' in blocked_text
        assert results_notice.locator('img').count() == 0
        results_modal.locator('[data-rec-variant="graduation"]').click()
        expect(results_notice).to_be_visible()
        expect(results_modal.locator('.rec-course')).to_have_count(2)
        extra_vi = results_notice.inner_text()
        assert 'FLF1107' in extra_vi and 'Tiếng Anh B1' in extra_vi and 'MAT1205E' in extra_vi
        assert 'học thêm' in extra_vi and 'nhóm tự chọn đã tích lũy đủ' in extra_vi and 'Khoa' in extra_vi
        assert 'được phép' not in extra_vi.lower() and 'allowed' not in extra_vi.lower() and 'permitted' not in extra_vi.lower()
        close_results_modal()
        click_header_control(page, '[data-language-choice=en]')
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        extra_en = results_notice.inner_text()
        assert 'FLF1107' in extra_en and 'English B1' in extra_en and 'MAT1205E' in extra_en
        assert 'in addition to an elective group you have already completed' in extra_en and 'Faculty' in extra_en
        assert 'allowed' not in extra_en.lower() and 'permitted' not in extra_en.lower()
        close_results_modal()
        click_header_control(page, '[data-language-choice=vi]')
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        results_modal.locator('[data-rec-variant="direction"]').click()
        expect(results_notice).to_be_visible()
        expect(results_modal.locator('.rec-empty')).to_be_visible()
        expect(results_modal.locator('.rec-empty')).to_contain_text('Chưa tìm được môn phù hợp')
        assert results_modal.locator('.rec-course').count() == 0
        close_results_modal()
        page.set_viewport_size({'width': 375, 'height': 812})
        click_header_control(page, '[data-theme-choice="dark"]')
        page.wait_for_timeout(150)
        reopen_btn.click()
        expect(results_modal).to_be_visible()
        expect(results_notice).to_be_visible()
        expect(results_modal.locator('.rec-empty')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert results_modal.evaluate('element => element.scrollWidth <= element.clientWidth + 1')
        close_results_modal()
        click_header_control(page, '[data-theme-choice="light"]')
        page.set_viewport_size({'width': 1440, 'height': 1000})
        expect(page.locator('.rec-algorithm-guide')).to_have_count(0)
        page.emulate_media(reduced_motion='no-preference')
        mode = 'pending'
        with page.expect_request('**/me/recommendations/variants'):
            page.locator('#rec-generate').click()
        page.wait_for_function("document.querySelector('.rec-loading') !== null")
        assert pending
        before_motion = page.locator('.rec-loading-papers i').first.evaluate('element => getComputedStyle(element).transform')
        page.wait_for_timeout(180)
        after_motion = page.locator('.rec-loading-papers i').first.evaluate('element => getComputedStyle(element).transform')
        assert before_motion != after_motion
        page.evaluate("document.getElementById('tab-btn-dashboard').click()")
        if page.locator('.rec-loading-papers i').count() > 0:
            assert page.locator('.rec-loading-papers i').first.evaluate("element => getComputedStyle(element).animationPlayState === 'paused'")
        else:
            assert page.locator('#recommendation-workspace').get_attribute('data-paused') == 'true'
        page.evaluate("document.getElementById('tab-btn-recommend').click()")
        page.evaluate("document.dispatchEvent(new Event('workspace:session-expired'))")
        for route in pending:
            try:
                route.fulfill(json={'context_revision': 'old', 'variants': {'balanced': {'context_revision': 'old', 'recommendations': [{'code': 'PRIVATE-OLD'}]}}})
            except Exception:
                pass  # Browser cancellation may already have closed this route.
        page.wait_for_timeout(150)
        assert page.locator('.rec-course').count() == 0
        assert 'PRIVATE-OLD' not in page.locator('#recommendation-workspace').inner_text()
        assert not results_modal.is_visible()
        assert page.locator('.rec-dialog').count() == 1
        # Ordinary curricula have exactly the three requested intake stages.
        mode = 'ready'
        required_track = required_path = False
        page.reload()
        expect(page.locator('[data-rec-direction="custom"]')).to_be_visible()
        expect(page.locator('[data-rec-direction]')).to_have_count(4)
        expect(page.locator('#rec-goal')).to_have_count(0)
        page.locator('[data-rec-direction="custom"]').click()
        expect(page.locator('#rec-custom-track')).to_have_count(0)
        page.locator('#rec-custom-direction').fill('Thiết kế sản phẩm số')
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_have_count(0)
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_have_count(0)
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-goal')).to_be_visible()
        expect(page.locator('.rec-step-dot')).to_have_count(3)
        page.screenshot(path=str(evidence / 'final-chat-three-stages.png'), full_page=True)
        page.locator('#rec-roadmap [data-rec-answer="direction"]').click()
        page.locator('#rec-custom-direction').fill('A' * 120)
        page.locator('#rec-step-next').click()
        page.set_viewport_size({'width': 390, 'height': 1000})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('.rec-mobile-roadmap').click()
        expect(page.locator('.rec-roadmap-sheet')).to_be_visible()
        assert page.locator('.rec-roadmap-sheet').evaluate('element => element.scrollWidth <= element.clientWidth')
        page.keyboard.press('Escape')
        source['profile']['cohort'] = ''
        page.reload()
        page.locator('[data-rec-direction="ai"]').click()
        page.locator('#rec-step-next').click()
        page.locator('#rec-step-next').click()
        expect(page.locator('#rec-step-next')).to_be_disabled()
        expect(page.locator('.rec-question')).to_contain_text('Chưa đọc được khóa tuyển sinh')
        expect(page.locator('#rec-goal')).to_have_count(0)
        assert not errors, errors
        assert not {path for path, _ in requests} & {'/recommendations', '/advisor/chat', '/me/recommendations/what-if', '/me/recommendations'}
        assert ('/me/study-intent', 'GET') in requests
        (evidence / 'verification.json').write_text(json.dumps({
            'passed': True,
            'api_intercepted': True,
            'viewports': [1440, 1024, 390],
            'themes': ['light', 'dark'],
            'overflow_states': ['closed', 'open'],
            'modal_subflows': ['course', 'compare', 'save'],
            'no_real_personal_data': True,
        }, indent=2), encoding='utf-8')
        video = page.video
        context.close()
        shutil.copyfile(video.path(), evidence / 'recommendation-preview.webm')
        browser.close()
    print('Recommendation workspace: wizard, three API fixtures, quotas, details, compare, save/error/lost response, VI/EN, mobile/themes/reduced and logout race passed')


if __name__ == '__main__':
    main()
