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
        facts = body['hus_answer']['facts']
        assert bundle['facts']['courses'] == facts['courses'] == facts['value']['courses']
        assert 'courses' not in bundle['facts']['value']
        assert facts['value']['course_count'] == len(facts['courses'])
        assert [source['citation_id'] for source in bundle['sources']] == ['1', '2']


@pytest.mark.parametrize('invalid_courses', ['empty', 'duplicate', 'unexpected_field', 'invalid_code', 'invalid_credits'])
def test_group_listing_rejects_malformed_courses(answerer, invalid_courses):
    question = HUSQuestion(question='Nhóm III có những học phần nào?', major='computer_science',
                           version='QD3568-2023', allow_llm_rewrite=True)
    answer = answerer.answer(question)
    courses = answer.facts['courses']
    row = courses[0]
    invalid = {
        'empty': [],
        'duplicate': [*courses, row],
        'unexpected_field': [{**row, 'private_note': 'keep out of the prompt'}],
        'invalid_code': [{**row, 'course_code': 'not-a-course-code'}],
        'invalid_credits': [{**row, 'credits': True}],
    }[invalid_courses]
    answer.facts['courses'] = invalid
    answer.facts['value'].update(courses=invalid, course_count=len(invalid))
    with pytest.raises(RAGDataError):
        build_bundle(HUSRewriteContext(question=question, answer=answer, requested_model='mock'))


def test_group_listing_rejects_conflicting_membership_snapshots(answerer):
    question = HUSQuestion(question='Nhóm III có những học phần nào?', major='computer_science',
                           version='QD3568-2023', allow_llm_rewrite=True)
    answer = answerer.answer(question)
    answer.facts['courses'] = answer.facts['courses'][1:]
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
