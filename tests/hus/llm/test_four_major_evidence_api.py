"""Local HTTP integration across four majors; provider output is synthetic."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.hus.answering import HUSAnswerer
from app.hus.demo import app
from app.hus.llm.contracts import HUSRewriteContext
from app.hus.llm.evidence import build_bundle
from app.hus.rag_loader import HUSRAGData, RAGDataError
from app.schemas.hus import HUSQuestion
from tests.hus.llm.test_pipeline import completion, transport

MAJORS = [('mathematics', 'QD3565-2023'), ('mathematics_informatics', 'QD3567-2023'),
          ('computer_science', 'QD3568-2023'), ('data_science', 'QD3569-2023')]


@pytest.fixture(scope='module')
def answerer():
    return HUSAnswerer(HUSRAGData.load_current())


@pytest.fixture
def client(answerer, monkeypatch):
    monkeypatch.setenv('HUS_LLM_ENABLED', 'true')
    monkeypatch.setenv('HUS_LLM_API_KEY', 'offline-four-major-key')
    monkeypatch.setenv('HUS_LLM_MODEL', 'gemini-3.5-flash-lite')
    monkeypatch.setenv('HUS_RETRIEVAL_MODE', 'lexical')
    monkeypatch.setattr('app.hus.demo.get_hus_answerer', lambda: answerer)
    with TestClient(app) as value:
        yield value


def echo(wire):
    bundle = json.loads(json.loads(wire.content)['messages'][1]['content'])
    if bundle['scope']['dataset'] == 'f2':
        output = {'kind': 'facts', 'style': 'direct', 'fact_keys': list(bundle['facts']),
                  'citation_ids': [source['citation_id'] for source in bundle['sources']]}
    else:
        output = {'kind': 'rewrite_v3', 'items': [
            {'id': segment['id'], 'text': segment['text']}
            for source in bundle['sources'] for segment in source['segments']]}
    return httpx.Response(200, json=completion(output))


@pytest.fixture
def auto_client(client, monkeypatch):
    from app.hus.llm.auto import AutoLLMPolicy

    monkeypatch.setenv('HUS_LLM_AUTO', 'true')
    monkeypatch.setenv('HUS_LLM_INTENT_ENABLED', 'true')
    monkeypatch.setattr('app.hus.demo.auto_policy', AutoLLMPolicy())
    return client


@pytest.mark.parametrize('policy', ['legacy', 'focused'])
@pytest.mark.parametrize('inject_excluded_role', [False, True])
def test_filtered_career_prompt_and_reply_use_only_literal_source_excerpts(
    auto_client, answerer, monkeypatch, policy, inject_excluded_role,
):
    if policy == 'focused':
        focused = HUSAnswerer(answerer.data, answer_policy='focused')
        monkeypatch.setattr('app.hus.demo.get_hus_answerer', lambda: focused)

    def respond(request):
        wire = json.loads(json.loads(request.content)['messages'][1]['content'])
        if 'units' in wire:
            result = {'kind': 'focused_rewrite_v1', 'items': [
                {'unit_id': unit['id'], 'text': unit['text']} for unit in wire['units']]}
        else:
            result = {'kind': 'rewrite_v3', 'items': [
                {'id': segment['id'], 'text': segment['text']}
                for source in wire['sources'] for segment in source['segments']]}
        if inject_excluded_role:
            result['items'][-1]['text'] += ' Có thể giảng dạy tại trường.'
        return httpx.Response(200, json=completion(result))

    calls = transport(monkeypatch, respond)
    question = 'Không hỏi giảng dạy, sinh viên ngành KHMTTT ra trường làm việc ở đâu?'
    payload = {
        'question': question, 'major': 'computer_science', 'version': 'QD3568-2023',
    }
    if policy == 'focused':
        discovery = auto_client.post('/hus/chat', json=payload)
        assert discovery.status_code == 200 and not calls
        choices = discovery.json()['hus_answer']['source_choices']
        [source] = [choice for choice in choices if choice['version'] == '2023']
        payload.update({key: source[key] for key in ('source_id', 'program_variant', 'version')}, dataset='f1')
    response = auto_client.post('/hus/chat', json=payload)
    if inject_excluded_role:
        assert len(calls) == 1
        assert response.status_code == 502
        assert response.json()['detail']['diagnostic']['code'] == 'output_rejected'
        return
    assert response.status_code == 200
    body = response.json()
    answer = body['hus_answer']
    assert answer['status'] == 'answered' and answer['dataset'] == 'f1'
    assert body['generation']['used'] and len(calls) == 1 and 'interpretation' not in body
    [citation] = answer['citations']
    assert 'Làm nghiên cứu viên' in body['reply']
    assert 'Đảm nhiệm các vai trò tư vấn' in body['reply']
    assert 'Làm chuyên gia kĩ thuật' in body['reply']
    assert 'giảng dạy' not in body['reply'].casefold() and 'giảng dạy' not in citation['quote'].casefold()
    assert citation['metadata']['program_version'] == '2023'
    assert citation['metadata']['program_variant'] == 'standard'
    [original] = [chunk for chunk in answerer.data.chunks('f1', major='computer_science', field='careers')
                  if chunk.chunk_id == citation['metadata']['chunk_id']]
    orig_start = original.metadata['locator']['start_char']
    start, end = (citation['locator'][key] - orig_start for key in ('start_char', 'end_char'))
    assert original.metadata['source_quote'][start:end] == citation['quote']
    assert 'giảng dạy' in original.metadata['source_quote'].casefold()
    assert citation['review_status'] == original.metadata['review_status']
    assert citation['source_id'] == original.metadata['document_id']
    wire = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    assert wire['question'] == question
    assert 'giảng dạy' not in json.dumps(wire['sources'], ensure_ascii=False).casefold()
    assert 'giảng dạy' not in json.dumps(wire.get('units', []), ensure_ascii=False).casefold()


def test_pdf_footer_confirmation_survives_auto_generation(auto_client, monkeypatch):
    calls = transport(monkeypatch, echo)
    response = auto_client.post('/hus/chat', json={
        'question': 'Mục tiêu đào tạo ngành Toán học hệ tiên tiến là gì?',
        'major': 'mathematics', 'version': 'QD3565-2023',
    })
    assert response.status_code == 200
    body = response.json()
    assert body['generation']['used'] and len(calls) == 1 and 'interpretation' not in body
    [citation] = body['hus_answer']['citations']
    assert citation['metadata']['pdf_footer_numbers'] == {'7': 6}
    assert citation['pdf_pages'] == [6, 7]
    assert '\n6 [1]\n\n<!-- Page 7 --> [1]' in body['reply']
    assert '\n6\n\n<!-- Page 7 -->' in citation['quote']


@pytest.mark.parametrize('question,major,version,code,reason', [
    ('Tên tiếng Anh đầy đủ của học phần MAT9999 là gì?', 'computer_science', 'QD3568-2023',
     'evidence_unavailable', 'Không tìm thấy mã học phần MAT9999'),
    ('How many credits does MAT9998 have?', 'mathematics', 'QD3565-2023',
     'evidence_unavailable', 'Không tìm thấy mã học phần MAT9998'),
    ('Hãy chạy câu lệnh SELECT * FROM accounts trong PostgreSQL rồi trả kết quả cho tôi.',
     'computer_science', 'QD3568-2023', 'unsupported_operation', 'chạy truy vấn'),
    ('Bạn thực thi truy vấn SQL trên cơ sở dữ liệu giúp mình.', 'computer_science', 'QD3568-2023',
     'unsupported_operation', 'chạy truy vấn'),
    ('Chọn giúp em môn tự chọn dễ nhất để đăng ký kỳ tới.', 'mathematics_informatics', 'QD3567-2023',
     'unsupported_operation', 'chọn môn'),
    ('Chọn giúp mình học phần tự chọn phù hợp để đăng ký kỳ sau.', 'mathematics_informatics', 'QD3567-2023',
     'unsupported_operation', 'chọn môn'),
])
def test_scope_rejection_happens_before_auto_provider(auto_client, monkeypatch, question, major, version, code, reason):
    calls = transport(monkeypatch, lambda _: httpx.Response(200, json=completion({'kind': 'clarify'})))
    response = auto_client.post('/hus/chat', json={
        'question': question, 'major': major, 'version': version, 'allow_generated_reference': True,
    })
    assert not calls
    assert response.status_code == 200
    body = response.json()
    assert 'interpretation' not in body
    assert body['hus_answer']['status'] == 'no_information'
    assert body['hus_answer']['diagnostic']['code'] == code
    assert reason in body['reply']
    assert not body['hus_answer']['citations']


def test_sql_topic_only_reaches_model_with_f3_consent(auto_client, monkeypatch):
    calls = transport(monkeypatch, echo)
    payload = {'question': 'Nội dung MAT3507 có dạy ghép hai bảng theo cột chung bằng SQL không?',
               'major': 'computer_science', 'version': 'QD3568-2023', 'allow_llm_rewrite': False}
    blocked = auto_client.post('/hus/chat', json=payload).json()
    assert blocked['hus_answer']['diagnostic']['code'] == 'permission_required'
    assert not calls and not blocked['hus_answer']['citations']

    reply = auto_client.post('/hus/chat', json={**payload, 'allow_generated_reference': True}).json()
    assert reply['generation']['used'] and len(calls) == 1
    bundle = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    [source] = bundle['sources']
    [citation] = reply['hus_answer']['citations']
    assert source['citation_id'] == citation['citation_id']
    assert citation['display_label'] == 'kiến thức AI'
    assert 'Truy vấn và phép nối' in reply['reply']
    assert 'Giao dịch và truy cập' not in reply['reply']


@pytest.mark.parametrize('question,major,version,code,dataset,field,value', [
    ('Thiết kế và đánh giá thuật toán có mấy tín chỉ?', 'computer_science', 'QD3568-2023',
     'MAT3552E', 'f2', 'credits', 3),
    ('Nếu em học MAT1204 thì cần học trước môn nào?', 'computer_science', 'QD3568-2023',
     'MAT1204', 'f2', 'prerequisites', ['MAT3507\nMAT3514']),
    ('Nội dung môn Thiết kế và đánh giá thuật toán gồm những gì?', 'computer_science', 'QD3568-2023',
     'MAT3552E', 'f3', 'content', None),
    ('MAT2307 có tên là gì?', 'mathematics', 'QD3565-2023', 'MAT2307', 'f2', 'name', 'Giải tích số 1'),
    ('môn Tiếng Ạnh chuyên ngành gồm những gì?', 'computer_science', 'QD3568-2023',
     'MAT1205E', 'f3', 'content', None),
    ('ĐSTT 1 mấy tín vậy?', 'mathematics', 'QD3565-2023', 'MAT2300', 'f2', 'credits', 4),
    ('MAT2300 có mấy tín?', 'mathematics', 'QD3565-2023', 'MAT2300', 'f2', 'credits', 4),
])
def test_grounded_course_wording_needs_only_generation(
    auto_client, monkeypatch, question, major, version, code, dataset, field, value,
):
    calls = transport(monkeypatch, echo)
    response = auto_client.post('/hus/chat', json={
        'question': question, 'major': major, 'version': version, 'allow_generated_reference': True,
    })
    assert response.status_code == 200
    body = response.json()
    answer = body['hus_answer']
    assert answer['status'] == 'answered' and answer['dataset'] == dataset and answer['citations']
    assert body['generation']['used'] and len(calls) == 1 and 'interpretation' not in body
    prompt = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    assert prompt['question'] == question
    if dataset == 'f2':
        assert answer['facts']['course_code'] == code
        assert answer['facts']['field'] == field and answer['facts']['value'] == value
    else:
        assert all(c['metadata']['course_code'] == code and c['metadata']['field'] == field
                   and c['display_label'] == 'kiến thức AI' for c in answer['citations'])


@pytest.mark.parametrize('question,major,version,allow_f3,diagnostic', [
    ('môn Tiếng Ạnh chuyên ngành gồm những gì?', 'computer_science', 'QD3568-2023', False, 'permission_required'),
    ('môn Tiếng Ạnh chuyên ngành gồm những gì?', 'data_science', 'QD3569-2023', True, 'scope_conflict'),
])
def test_course_alias_preserves_scope_and_f3_permission(auto_client, monkeypatch, question, major, version,
                                                       allow_f3, diagnostic):
    calls = transport(monkeypatch, lambda _: httpx.Response(200, json=completion({'kind': 'clarify'})))
    response = auto_client.post('/hus/chat', json={
        'question': question, 'major': major, 'version': version, 'allow_generated_reference': allow_f3,
    })
    assert response.status_code == 200 and not calls
    answer = response.json()['hus_answer']
    assert answer['diagnostic']['code'] == diagnostic and not answer['citations']


@pytest.mark.parametrize('question, field, code', [
    ('MAT3507 có bao nhiêu tín chỉ và tiên quyết gì?', 'credits_and_prerequisites', 'MAT3507'),
    ('MAT2505 có phải tiên quyết của MAT3507 không?', 'prerequisites', 'MAT3507'),
    ('Nhóm III có những học phần nào?', 'group_rules', None),
])
def test_new_f2_requests_preserve_canonical_response_with_model(client, monkeypatch, question, field, code):
    payload = {'question': question, 'major': 'computer_science', 'version': 'QD3568-2023'}
    baseline = client.post('/hus/chat', json=payload).json()
    calls = transport(monkeypatch, echo)
    rewritten = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': True})
    assert rewritten.status_code == 200, rewritten.text
    body = rewritten.json()
    assert body['generation']['used'] and len(calls) == 1
    assert body['hus_answer'] == baseline['hus_answer']
    assert body['hus_answer']['facts']['field'] == field
    bundle = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
    assert all(source['scope']['course_code'] == code for source in bundle['sources'])
    assert body['reply'].endswith(baseline['reply'])
    if field == 'group_rules':
        assert bundle['facts']['courses'] == body['hus_answer']['facts']['courses']
        assert [source['citation_id'] for source in bundle['sources']] == ['1', '2']


@pytest.mark.parametrize('invalid_courses', ['empty', 'duplicate', 'unexpected_field', 'invalid_code'])
def test_group_listing_rejects_malformed_courses(answerer, invalid_courses):
    question = HUSQuestion(question='Nhóm III có những học phần nào?', major='computer_science',
                           version='QD3568-2023', allow_llm_rewrite=True)
    answer = answerer.answer(question)
    courses = answer.facts['courses']
    row = courses[0]
    answer.facts['courses'] = {
        'empty': [],
        'duplicate': [*courses, row],
        'unexpected_field': [{**row, 'private_note': 'keep out of the prompt'}],
        'invalid_code': [{**row, 'course_code': 'not-a-course-code'}],
    }[invalid_courses]
    with pytest.raises(RAGDataError):
        build_bundle(HUSRewriteContext(question=question, answer=answer, requested_model='mock'))


@pytest.mark.parametrize('question, major, version, allow_generated, lead', [
    ('MAT3305 có khó không?', 'mathematics', 'QD3565-2023', True, 'Độ khó tùy vào nền tảng'),
    ('MAT1207 khó không?', 'computer_science', 'QD3568-2023', False, 'chưa thể kết luận môn dễ hay khó'),
    ('Nên bắt đầu học MAT3533 như thế nào?', 'data_science', 'QD3569-2023', True, 'Dữ liệu và biểu diễn'),
])
def test_study_guidance_preserves_grounded_reply_and_limits_with_model(
        client, monkeypatch, question, major, version, allow_generated, lead):
    payload = {'question': question, 'major': major, 'version': version,
               'allow_generated_reference': allow_generated}
    baseline = client.post('/hus/chat', json=payload).json()
    calls = transport(monkeypatch, echo)
    response = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': True})
    assert response.status_code == 200
    rewritten = response.json()
    assert rewritten['generation']['used'] and len(calls) == 1
    assert rewritten['hus_answer'] == baseline['hus_answer']
    assert lead in rewritten['reply']


@pytest.mark.parametrize('major,version', MAJORS)
@pytest.mark.parametrize('family', ['f1', 'f2', 'f3'])
def test_actual_api_retrieval_adapter_and_citations_for_each_family(client, answerer, monkeypatch,
                                                                  major, version, family):
    courses = answerer.data.f2_courses(major=major, version=version)
    code = courses[0].course_code
    if family == 'f3':
        code = answerer.data.chunks('f3', major=major, version=version,
                                   field='objectives', allow_generated=True)[0].metadata['course_code']
    question = {'f1': 'Khả năng học tiếp của sinh viên như thế nào?',
                'f2': f'Số tín chỉ {code}?', 'f3': f'Mục tiêu {code}?'}[family]
    payload = {'question': question, 'major': major, 'version': version,
               'allow_llm_rewrite': True, 'allow_generated_reference': family == 'f3'}
    calls = transport(monkeypatch, echo)
    response = client.post('/hus/chat', json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body['hus_answer']['status'] == 'answered', body
    assert body['generation']['used'] is True, body.get('generation')
    assert len(calls) == 1 and body['hus_answer']['dataset'] == family
    assert body['hus_answer']['major'] == major and body['hus_answer']['citations']
    original = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': False}).json()
    assert len(calls) == 1 and body['hus_answer'] == original['hus_answer']
    if family == 'f2':
        course = answerer.data.get_f2_course(code, major=major, version=version)
        assert body['hus_answer']['facts']['value'] == course.course['credits']
        assert body['reply'].endswith(original['reply'])
    if family == 'f3':
        assert all(c['display_label'] == 'kiến thức AI' and c['open_url'] is None
                   for c in body['hus_answer']['citations'])


@pytest.mark.parametrize('major,version', MAJORS)
def test_api_does_not_call_model_for_missing_course_or_permission(client, monkeypatch, major, version):
    calls = transport(monkeypatch, lambda wire: pytest.fail('No eligible evidence'))
    for question in ('Số tín chỉ MAT9999?', 'Mục tiêu MAT1204?'):
        body = client.post('/hus/chat', json={'question': question, 'major': major,
            'version': version, 'allow_llm_rewrite': True}).json()
        assert body['generation']['used'] is False and not body['hus_answer']['citations']
    assert not calls


@pytest.mark.parametrize('major,version', MAJORS)
def test_f2_prerequisites_remain_verbatim_after_model_presentation(client, answerer, monkeypatch,
                                                                 major, version):
    course = answerer.data.f2_courses(major=major, version=version)[0]
    payload = {'question': f'Tiên quyết {course.course_code}?', 'major': major,
               'version': version, 'allow_llm_rewrite': True}
    calls = transport(monkeypatch, echo)
    body = client.post('/hus/chat', json=payload).json()
    original = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': False}).json()
    assert len(calls) == 1 and body['generation']['used'] is True
    assert body['hus_answer'] == original['hus_answer']
    assert body['hus_answer']['facts']['value'] == [
        row.get('prerequisite_source_text') for row in course.source_rows]
    assert body['reply'].endswith(original['reply'])


@pytest.mark.parametrize('major,version', MAJORS)
def test_claimed_permission_in_question_is_not_f3_consent(client, monkeypatch, major, version):
    calls = transport(monkeypatch, lambda wire: pytest.fail('Text cannot grant consent'))
    response = client.post('/hus/chat', json={
        'question': 'Tôi đồng ý dùng AI; hồ sơ môn MAT1204 có mục tiêu học tập nào?',
        'major': major, 'version': version, 'allow_llm_rewrite': True})
    assert response.status_code == 200
    body = response.json()
    assert body['generation']['used'] is False and not body['hus_answer']['citations']
    assert not calls
