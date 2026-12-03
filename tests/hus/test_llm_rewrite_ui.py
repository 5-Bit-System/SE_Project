"""L4 UI -> actual RAG/adapter/client; only provider transport is synthetic."""

import json
import re
from threading import Event

import httpx
import pytest
from playwright.sync_api import expect

from app.hus.llm.capacity import llm_call_slot
from tests.hus.llm.test_pipeline import completion, transport
from tests.hus.test_question_catalog_ui import browser_app  # noqa: F401
from tools.run_hus_rag_demo import check_displayed_reply


@pytest.fixture
def llm_ui(monkeypatch, browser_app):  # noqa: F811 - imported pytest fixture
    monkeypatch.setenv('HUS_LLM_AUTO', 'false')
    monkeypatch.setenv('HUS_LLM_ENABLED', 'true')
    monkeypatch.setenv('HUS_LLM_API_KEY', 'synthetic-ui-key')
    monkeypatch.setenv('HUS_LLM_MODEL', 'gemini-3.5-flash-lite')
    monkeypatch.setenv('HUS_LLM_BASE_URL',
                       'https://generativelanguage.googleapis.com/v1beta/openai')
    mode = {'failure': None}

    def respond(request):
        if mode.get('block'):
            mode['entered'].set()
            assert mode['release'].wait(10), 'Provider test was not released'
        if mode['failure'] == 'timeout':
            raise httpx.ReadTimeout('private-timeout', request=request)
        if mode['failure'] == 'quota':
            return httpx.Response(429, text='private-quota synthetic-ui-key')
        if mode.get('http_status'):
            return httpx.Response(mode['http_status'], text='private-provider synthetic-ui-key')
        if mode['failure'] == 'invalid':
            return httpx.Response(200, json=completion({'kind': 'unknown'}))
        bundle = json.loads(json.loads(request.content)['messages'][1]['content'])
        sources = bundle['sources']
        if bundle['scope']['dataset'] == 'f2':
            output = {'kind': 'facts', 'style': 'explain_source',
                      'fact_keys': list(bundle['facts']),
                      'citation_ids': [source['citation_id'] for source in sources]}
        else:
            output = {'kind': 'rewrite_v3', 'items': [
                {'id': part['id'], 'text': part['text']}
                for source in sources for part in source['segments']]}
        return httpx.Response(200, json=completion(output))

    calls = transport(monkeypatch, respond)
    browser, base = browser_app
    page = browser.new_page(viewport={'width': 1380, 'height': 1000}, base_url=base)
    page.goto(base, wait_until='networkidle')
    expect(page.locator('#rag-catalog-status')).to_contain_text('câu hỏi')
    yield page, calls, mode
    page.close()


def test_wrong_scope_explains_selected_and_requested_major(llm_ui):
    page, calls, _ = llm_ui
    page.locator('#rag-major').select_option('data_science')
    _, result = ask(page, 'Ngành khoa học máy tính có bao nhiêu môn học?')
    answer = page.locator('.rag-message-assistant').last
    assert result['hus_answer']['diagnostic']['code'] == 'scope_conflict'
    expect(answer).to_contain_text('Khoa học dữ liệu')
    expect(answer).to_contain_text('Khoa học máy tính và thông tin')
    expect(page.locator('#rag-status')).to_contain_text('Kiểm tra ngành và phiên bản')
    assert page.locator('#rag-major').input_value() == 'data_science'
    assert calls == []


@pytest.mark.parametrize('failure,code,label', [
    ('invalid', 'output_rejected', 'Phản hồi AI bị chặn'),
    ('timeout', 'provider_error', 'Lỗi dịch vụ AI'),
])
def test_auto_errors_show_correct_block_stage(llm_ui, monkeypatch, failure, code, label):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy
    page, calls, mode = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    mode['failure'] = failure
    page.reload(wait_until='networkidle')
    page.locator('#rag-question').fill('MAT3533 có bao nhiêu tín chỉ?')
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as pending:
        page.locator('#rag-send').click()
    result = pending.value
    assert result.status == 502 and len(calls) == 1
    assert result.json()['detail']['diagnostic']['code'] == code
    answer = page.locator('.rag-message-assistant').last
    expect(page.locator('#rag-status')).to_have_text(label)
    expect(answer.locator('.rag-citations')).to_have_count(0)
    expect(answer).not_to_contain_text('synthetic-ui-key')
    expect(answer).not_to_contain_text('3 tín chỉ')


def test_auto_ui_calls_by_default_and_keeps_auto_across_major_switch(llm_ui, monkeypatch):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy
    page, calls, _ = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    page.reload(wait_until='networkidle')
    expect(page.locator('#rag-auto-note')).to_be_visible()
    expect(page.get_by_label('AI diễn đạt từ nguồn', exact=True)).not_to_be_visible()
    _, result = ask(page)
    assert result['generation']['used'] is True and len(calls) == 1
    page.locator('#rag-major').select_option('mathematics')
    _, result = ask(page, 'MAT2300 có bao nhiêu tín chỉ?')
    assert result['generation']['used'] is True and len(calls) == 2


def test_auto_ui_quota_stops_further_calls(llm_ui, monkeypatch):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy
    page, calls, mode = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    mode['failure'] = 'quota'
    page.reload(wait_until='networkidle')
    _, first = ask(page)
    _, second = ask(page)
    assert len(calls) == 1
    payload = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    assert payload['scope']['dataset'] == 'f2' and 'operations' not in payload
    assert first['generation']['http_status'] == second['generation']['http_status'] == 429
    expect(page.locator('#rag-auto-note')).to_contain_text('offline')


def test_auto_ui_intent_quota_shows_offline_and_stops_calls(llm_ui, monkeypatch):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy
    page, calls, mode = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setenv('HUS_LLM_INTENT_ENABLED', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    mode['failure'] = 'quota'
    page.reload(wait_until='networkidle')
    _, first = ask(page, 'How many credits does MAT3533 have?')
    assert first['interpretation']['http_status'] == 429
    expect(page.locator('#rag-auto-note')).to_contain_text('Gemini đã báo chạm hạn mức (429)')
    _, second = ask(page)
    assert second['generation']['http_status'] == 429
    assert len(calls) == 1
    payload = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    assert 'operations' in payload and 'facts' not in payload


def test_auto_ui_other_error_reports_without_offline_answer(llm_ui, monkeypatch):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy
    page, calls, mode = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    mode['http_status'] = 503
    page.reload(wait_until='networkidle')
    page.locator('#rag-question').fill('MAT3533 có bao nhiêu tín chỉ?')
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as pending:
        page.locator('#rag-send').click()
    assert pending.value.status == 502 and len(calls) == 1
    answer = page.locator('.rag-message-assistant').last
    expect(answer).to_contain_text('Dịch vụ AI chưa kết nối được hoặc tạm thời chưa sẵn sàng')
    expect(answer.locator('.rag-citations')).to_have_count(0)
    expect(answer).not_to_contain_text('3 tín chỉ')


@pytest.mark.parametrize('question', ['Giới thiệu ngành', 'Ra trường làm nghề gì?',
                                     'Tổng tín chỉ của chương trình đào tạo?'])
def test_auto_ui_drops_old_course_when_major_answer_has_provider_error(llm_ui, monkeypatch, question):
    from app.hus import demo
    from app.hus.llm.auto import AutoLLMPolicy

    page, calls, mode = llm_ui
    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setattr(demo, 'auto_policy', AutoLLMPolicy())
    page.reload(wait_until='networkidle')
    ask(page)

    mode['http_status'] = 503
    page.locator('#rag-question').fill(question)
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as pending:
        page.locator('#rag-send').click()
    assert pending.value.status == 502 and len(calls) == 2
    expect(page.locator('#rag-form')).to_have_attribute('aria-busy', 'false')

    del mode['http_status']
    payload, follow_up = ask(page, 'Còn mục tiêu thì sao?')
    assert 'course_context' not in payload
    assert follow_up['hus_answer']['dataset'] == 'f1'


def ask(page, question='MAT3533 có bao nhiêu tín chỉ?'):
    page.locator('#rag-question').fill(question)
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as event:
        page.locator('#rag-send').click()
    result = event.value.json()
    expect(page.locator('#rag-form')).to_have_attribute('aria-busy', 'false')
    check_displayed_reply(page, result)
    return json.loads(event.value.request.post_data), result


def test_default_off_disclosed_and_independent_from_f3(llm_ui):
    page, calls, _ = llm_ui
    expect(page.get_by_label('AI diễn đạt từ nguồn', exact=True)).not_to_be_checked()
    expect(page.locator('#rag-rewrite-disclosure')).to_contain_text('Google')
    expect(page.locator('#rag-rewrite-disclosure')).to_contain_text('câu hỏi và bằng chứng')
    payload, result = ask(page)
    assert 'allow_llm_rewrite' not in payload and 'generation' not in result
    assert calls == []
    page.locator('#rag-generated').check()
    payload, _ = ask(page)
    assert payload['allow_generated_reference'] is True
    assert 'allow_llm_rewrite' not in payload and calls == []
    page.locator('#rag-generated').uncheck()
    page.locator('#rag-rewrite').check()
    payload, result = ask(page)
    assert payload['allow_generated_reference'] is False
    assert payload['allow_llm_rewrite'] is True and result['generation']['used'] is True
    assert len(calls) == 1
    assert result['reply'].endswith(result['hus_answer']['reply'])
    assert result['hus_answer']['facts']['value'] == 3
    expect(page.locator('#rag-status')).to_contain_text('AI diễn đạt từ nguồn')
    answer = page.locator('.rag-message-assistant').last
    expect(answer).not_to_contain_text('Dưới đây là dữ kiện và trạng thái')
    expect(answer).not_to_contain_text('Trạng thái xác minh')
    expect(answer.locator('.rag-citations')).to_contain_text('Trang')


def test_f3_shows_one_ai_notice_without_citation_cards(llm_ui):
    page, calls, _ = llm_ui
    page.locator('#rag-rewrite').check()
    page.locator('#rag-generated').check()
    _, result = ask(page, 'Nội dung MAT3533?')
    assert result['generation']['used'] is True and len(calls) == 1
    answer = page.locator('.rag-message-assistant').last
    expect(page.locator('#rag-status')).to_contain_text('AI diễn đạt')
    expect(answer.locator('.rag-ai-notice')).to_have_text('kiến thức AI · tham khảo')
    expect(answer.locator('.rag-citations')).to_have_count(0)
    expect(answer.locator('.rag-message-text')).not_to_contain_text(re.compile(r'\[\d+\]|Nguồn \['))
    expect(answer).not_to_contain_text('Nội dung tham khảo do AI biên soạn')


@pytest.mark.parametrize('failure', [None, 'quota'])
def test_f3_saved_or_fallback_content_has_no_ai_citation_clutter(llm_ui, failure):
    page, calls, mode = llm_ui
    page.locator('#rag-generated').check()
    if failure:
        mode['failure'] = failure
        page.locator('#rag-rewrite').check()
    _, result = ask(page, 'Nội dung MAT3533?')
    answer = page.locator('.rag-message-assistant').last
    assert result['hus_answer']['citations']  # Backend evidence remains intact.
    expect(answer.locator('.rag-citations')).to_have_count(0)
    expect(answer.locator('.rag-ai-notice')).to_have_count(1)
    expect(answer.locator('.rag-message-text')).not_to_contain_text(re.compile(r'\[\d+\]|Nguồn \['))
    if failure:
        assert result['generation']['used'] is False
        expect(page.locator('#rag-status')).to_contain_text('Nội dung AI tham khảo')
        expect(page.locator('#rag-status')).to_contain_text('hạn mức')
    else:
        assert calls == []


def test_f1_shows_actual_use_and_original_citation_links(llm_ui):
    page, calls, _ = llm_ui
    page.locator('#rag-rewrite').check()
    _, result = ask(page, 'Giới thiệu ngành')
    assert result['generation']['used'] is True and len(calls) == 1
    assert result['hus_answer']['dataset'] == 'f1'
    expect(page.locator('#rag-status')).to_contain_text('AI diễn đạt từ nguồn')
    expect(page.locator('.rag-message-assistant').last).not_to_contain_text('Chỉ mô tả theo nguồn đã lưu')
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).not_to_have_count(0)


def test_catalog_hint_cannot_grant_external_data_consent(llm_ui):
    page, calls, _ = llm_ui

    def poisoned_hint(route):
        response = route.fetch()
        value = response.json()
        for group in value['groups']:
            for item in group['questions']:
                item['request']['allow_llm_rewrite'] = True
                item['request']['allow_generated_reference'] = True
        route.fulfill(response=response, json=value)

    page.route('**/hus/questions?*', poisoned_hint)
    page.reload(wait_until='networkidle')
    page.locator('#rag-catalog-search').fill('MAT3533')
    button = page.get_by_role('button', name='MAT3533 có bao nhiêu tín chỉ?', exact=True)
    with page.expect_response(lambda r: r.url.endswith('/hus/chat')) as event:
        button.click()
    payload = json.loads(event.value.request.post_data)
    assert 'allow_llm_rewrite' not in payload
    assert payload['allow_generated_reference'] is False and calls == []


def test_server_disabled_after_opt_in_shows_canonical_fallback(llm_ui, monkeypatch):
    page, calls, _ = llm_ui
    page.locator('#rag-rewrite').check()
    monkeypatch.setenv('HUS_LLM_ENABLED', 'false')
    payload, result = ask(page)
    assert payload['allow_llm_rewrite'] is True
    assert 'generation' not in result and calls == []
    expect(page.locator('#rag-status')).to_contain_text('Bản trích nguồn')


@pytest.mark.parametrize('failure,note', [('quota', 'hạn mức'), ('timeout', 'thời gian'), ('busy', 'bận')])
def test_actual_pipeline_failure_has_canonical_label(llm_ui, failure, note):
    page, calls, mode = llm_ui
    mode['failure'] = failure
    page.locator('#rag-rewrite').check()
    if failure == 'busy':
        with llm_call_slot():
            _, result = ask(page)
    else:
        _, result = ask(page)
    assert result['generation']['used'] is False
    assert result['reply'] == result['hus_answer']['reply']
    assert len(calls) == (0 if failure == 'busy' else 1)
    expect(page.locator('#rag-status')).to_contain_text('Bản trích nguồn')
    expect(page.locator('#rag-status')).to_contain_text(note)
    expect(page.locator('#rag-messages')).not_to_contain_text('synthetic-ui-key')
    expect(page.locator('#rag-messages')).not_to_contain_text('private-')


@pytest.mark.parametrize('status,note', [(401, 'quyền'), (403, 'quyền'), (503, 'tạm thời')])
def test_provider_http_status_is_explained_without_losing_sources(llm_ui, status, note):
    page, calls, mode = llm_ui
    mode['http_status'] = status
    page.locator('#rag-rewrite').check()
    _, result = ask(page)
    assert len(calls) == 1 and result['generation']['used'] is False
    assert result['generation']['http_status'] == status
    assert result['reply'] == result['hus_answer']['reply']
    expect(page.locator('#rag-status')).to_contain_text('Bản trích nguồn')
    expect(page.locator('#rag-status')).to_contain_text(note)
    expect(page.locator('.rag-message-assistant').last.locator('.rag-citations a')).not_to_have_count(0)
    expect(page.locator('#rag-messages')).not_to_contain_text('private-provider')
    expect(page.locator('#rag-messages')).not_to_contain_text('synthetic-ui-key')


def test_server_off_only_disables_rewrite(llm_ui, monkeypatch):
    page, calls, _ = llm_ui
    monkeypatch.setenv('HUS_LLM_ENABLED', 'false')
    page.reload(wait_until='networkidle')
    expect(page.locator('#rag-rewrite')).to_be_disabled()
    expect(page.locator('#rag-rewrite')).not_to_be_checked()
    expect(page.locator('#rag-rewrite-unavailable')).to_be_visible()
    expect(page.locator('#rag-generated')).to_be_enabled()
    payload, result = ask(page)
    assert 'allow_llm_rewrite' not in payload and 'generation' not in result and calls == []


def test_accessible_description_matches_current_availability(llm_ui, monkeypatch):
    page, _, _ = llm_ui
    checkbox = page.locator('#rag-rewrite')
    expect(checkbox).to_be_enabled()
    expect(checkbox).to_have_accessible_description(re.compile('Google'))
    expect(checkbox).not_to_have_accessible_description(re.compile('chưa được bật'))
    monkeypatch.setenv('HUS_LLM_ENABLED', 'false')
    page.reload(wait_until='networkidle')
    expect(checkbox).to_be_disabled()
    expect(checkbox).to_have_accessible_description(re.compile('chưa được bật'))


@pytest.mark.parametrize('question', ['Xin chào', 'Môn này có bao nhiêu tín chỉ?', 'zzzz_no_course_xyz'])
def test_non_answers_have_no_ai_or_fallback_status(llm_ui, question):
    page, calls, _ = llm_ui
    page.locator('#rag-rewrite').check()
    _, result = ask(page, question)
    assert result['generation']['used'] is False
    assert calls == []
    expect(page.locator('#rag-status')).not_to_contain_text(re.compile(r'AI diễn đạt|Bản trích nguồn'))


def test_major_switch_drops_both_consents_and_late_ai_response(llm_ui):
    page, calls, _ = llm_ui
    page.evaluate("""() => {
        window.lateRead = false;
        window.fetch = ((original) => async (url, options) => {
            const response = await original(url, {...options, signal: undefined});
            if (url === '/hus/chat') {
                const json = response.json.bind(response);
                response.json = async () => {
                    const value = await json();
                    setTimeout(() => { window.lateRead = true; }, 0);
                    return value;
                };
            }
            return response;
        })(window.fetch.bind(window));
    }""")
    held = []
    page.route('**/hus/chat', lambda route: held.append(route))
    page.locator('#rag-rewrite').check()
    page.locator('#rag-generated').check()
    page.locator('#rag-question').fill('MAT3533 có bao nhiêu tín chỉ?')
    with page.expect_request('**/hus/chat'):
        page.locator('#rag-send').click()
    expect(page.locator('#rag-form')).to_have_attribute('aria-busy', 'true')
    expect(page.locator('#rag-rewrite')).to_be_disabled()
    old = held[0].fetch()
    assert old.json()['generation']['used'] is True and len(calls) == 1
    page.locator('#rag-major').select_option('mathematics')
    expect(page.locator('#rag-catalog')).to_have_attribute('data-major', 'mathematics')
    status = page.locator('#rag-status').inner_text()
    held[0].fulfill(response=old)
    page.wait_for_function('window.lateRead === true')
    expect(page.locator('#rag-rewrite')).not_to_be_checked()
    expect(page.locator('#rag-generated')).not_to_be_checked()
    expect(page.locator('.rag-message-user')).to_have_count(0)
    expect(page.locator('.rag-message-assistant')).to_have_count(1)
    expect(page.locator('#rag-status')).to_have_text(status)
    expect(page.locator('#rag-form')).to_have_attribute('aria-busy', 'false')


def test_mobile_checkbox_keyboard_and_no_horizontal_overflow(llm_ui):
    page, _, _ = llm_ui
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('#rag-rewrite').focus()
    page.keyboard.press('Space')
    expect(page.locator('#rag-rewrite')).to_be_checked()
    expect(page.locator('#rag-generated')).not_to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')


def test_major_switch_does_not_free_a_provider_call_still_running(llm_ui):
    page, calls, mode = llm_ui
    mode.update(block=True, entered=Event(), release=Event())
    page.locator('#rag-rewrite').check()
    page.locator('#rag-question').fill('MAT3533 có bao nhiêu tín chỉ?')
    page.locator('#rag-send').click()
    try:
        assert mode['entered'].wait(5)
        page.locator('#rag-major').select_option('mathematics')
        expect(page.locator('#rag-catalog')).to_have_attribute('data-major', 'mathematics')
        expect(page.locator('#rag-rewrite')).not_to_be_checked()
        page.locator('#rag-rewrite').check()
        _, result = ask(page, 'MAT3300 có bao nhiêu tín chỉ?')
        assert result['generation']['fallback_reason'] == 'busy'
        assert len(calls) == 1
        expect(page.locator('#rag-status')).to_contain_text('Bản trích nguồn')
    finally:
        mode['release'].set()
