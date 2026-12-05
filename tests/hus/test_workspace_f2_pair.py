"""Workspace's bounded same-course catalog pair; no provider/network required."""

import json
from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.hus.answering import HUSAnswerer
from app.hus.llm.evidence import _facts
from app.hus.rag_loader import HUSRAGData, RAGDataError
from app.hus.workspace_answering import WorkspaceAnswerer
from app.main import app
from app.schemas.hus import HUSQuestion
from app.services.hus_service import get_hus_answerer
from tests.hus.llm.test_pipeline import transport
from tests.hus.llm.test_rollback import reply_from_bundle


@pytest.fixture(scope='module')
def workspace():
    return WorkspaceAnswerer(HUSRAGData.load_current())


def request(code='MAT3533', **updates):
    return HUSQuestion(**{'question': f'{code} có bao nhiêu tín chỉ và tiên quyết là gì?',
                          'major': 'data_science', 'version': 'QD3569-2023', **updates})


@pytest.mark.parametrize('major,version,code', [
    ('data_science', 'QD3569-2023', 'MAT3533'),
    ('computer_science', 'QD3568-2023', 'MAT1202'),
    ('mathematics', 'QD3565-2023', 'MAT3325'),
    ('mathematics', 'QD3565-2023', 'MAT3423'),
])
def test_pair_reuses_exact_scoped_source_rows_and_prerequisite_warnings(workspace, major, version, code):
    query = request(code, major=major, version=version)
    answer = workspace.answer(query)
    course = workspace.data.get_f2_course(code, major=major, version=version)
    prerequisite = workspace.answer(query.model_copy(update={'question': f'Tiên quyết {code}?'}))
    assert answer.status == 'answered'
    assert answer.facts['field'] == 'credits_and_prerequisites'
    assert 'value' not in answer.facts
    assert answer.facts['credits'] == course.source_rows[0]['credits_in_source']
    assert answer.facts['prerequisites'] == [r.get('prerequisite_source_text') for r in course.source_rows]
    assert answer.citations == prerequisite.citations
    assert answer.warnings == prerequisite.warnings
    assert answer.facts['prerequisite_status'] == prerequisite.facts['prerequisite_status']
    assert answer.facts['prerequisite_groups'] == prerequisite.facts['prerequisite_groups']
    assert 'Số tín chỉ:' in answer.reply and 'Điều kiện tiên quyết theo dòng nguồn:' in answer.reply
    assert 'không kết luận bạn đủ điều kiện' in answer.reply
    base_answer = HUSAnswerer(workspace.data).answer(query)
    assert base_answer.status == 'answered'
    assert base_answer.facts == answer.facts


@pytest.mark.parametrize('question,updates', [
    ('MAT3533 có bao nhiêu tín chỉ, tiên quyết và nội dung gì?', {}),
    ('MAT3533 và MAT3508 có bao nhiêu tín chỉ và tiên quyết?', {}),
    ('Giải tích có bao nhiêu tín chỉ và tiên quyết?', {}),
    ('MAT3533 có bao nhiêu tín chỉ và tiên quyết?', {'field': 'credits'}),
    ('MAT3533 có bao nhiêu tín chỉ và tiên quyết?', {'dataset': 'f3'}),
    ('MAT3533 có bao nhiêu tín chỉ và tiên quyết chính thức?', {}),
    ('MAT3533 có bao nhiêu tín chỉ và tiên quyết?', {'version': 'QD3565-2023'}),
    ('Ngành Toán học: MAT3533 có bao nhiêu tín chỉ và tiên quyết?', {}),
    ('Nếu học lại MAT3533 thì có bao nhiêu tín chỉ và tiên quyết?', {}),
    ('Khi chuyển ngành MAT3533 có bao nhiêu tín chỉ và tiên quyết?', {}),
    ('MAT3533 không có 3 tín chỉ và không có tiên quyết đúng không?', {}),
    ('MAT3533 miễn thực hành thì có bao nhiêu tín chỉ và tiên quyết?', {}),
])
def test_pair_does_not_bypass_existing_guards(workspace, question, updates):
    answer = workspace.answer(request(question=question, **updates))
    assert answer.status != 'answered'
    assert not answer.citations and not answer.facts


def test_excluded_prerequisites_do_not_become_an_affirmative_pair(workspace):
    answer = workspace.answer(request(question='MAT3533 có bao nhiêu tín chỉ, không hỏi tiên quyết'))
    assert answer.status == 'answered' and answer.facts['field'] == 'credits'


def test_exact_scoped_title_does_not_create_an_assessment_request(workspace):
    question = 'Cho mình số tín chỉ và điều kiện tiên quyết của học phần Thị giác máy tính.'
    query = request(question=question, major='computer_science', version='QD3568-2023')
    answer = workspace.answer(query)
    assert answer.status == 'answered'
    assert answer.facts['course_code'] == 'MAT3562E'
    assert answer.facts['field'] == 'credits_and_prerequisites'
    mixed = workspace.answer(query.model_copy(update={'question': question + ' Và thi thế nào?'}))
    assert mixed.status == 'needs_clarification' and not mixed.citations


def test_exact_title_condition_homograph_is_masked_without_masking_real_conditions(workspace, monkeypatch):
    course = workspace.data.get_f2_course('MAT3533', major='data_science', version='QD3569-2023')
    changed = replace(course, course={**course.course, 'course_name': 'Khí tượng học'})
    monkeypatch.setattr(workspace.data, 'f2_courses', lambda **kwargs: (changed,))
    monkeypatch.setattr(workspace.data, 'get_f2_course', lambda *args, **kwargs: changed)
    question = 'Khí tượng học có bao nhiêu tín chỉ và tiên quyết?'
    answer = workspace.answer(request(question=question))
    assert answer.status == 'answered' and answer.facts['field'] == 'credits_and_prerequisites'
    conditional = workspace.answer(request(question='Khi học lại ' + question))
    assert conditional.status != 'answered' and not conditional.citations


@pytest.mark.parametrize('credits', [(None,), (3, 4), ()])
def test_combined_response_requires_consistent_nonempty_source_credits(workspace, monkeypatch, credits):
    course = workspace.data.get_f2_course('MAT3533', major='data_science', version='QD3569-2023')
    rows = tuple({**course.source_rows[0], 'credits_in_source': credit} for credit in credits)
    monkeypatch.setattr(workspace.data, 'get_f2_course', lambda *args, **kwargs: replace(course, source_rows=rows))
    answer = workspace.answer(request())
    assert answer.status == 'no_information' and not answer.citations


def test_unknown_prerequisites_remain_unknown_and_verified_remains_project_signoff(workspace, monkeypatch):
    course = workspace.data.get_f2_course('MAT3533', major='data_science', version='QD3569-2023')
    rows = tuple({**row, 'prerequisite_source_text': None} for row in course.source_rows)
    changed = replace(course, source_rows=rows, prerequisites=(), unresolved_prerequisites=(),
                      has_prerequisite_conflict=False, review_status='verified')
    monkeypatch.setattr(workspace.data, 'get_f2_course', lambda *args, **kwargs: changed)
    answer = workspace.answer(request())
    assert answer.status == 'answered' and answer.facts['prerequisite_status'] == 'unknown'
    assert 'ô nguồn trống vẫn là chưa rõ' in answer.reply
    assert 'không phải chứng nhận của trường' in answer.reply


@pytest.mark.parametrize('payload', [
    {'credits': True, 'prerequisites': ['MAT1001']},
    {'credits': 3, 'prerequisites': 'none'},
    {'credits': 3, 'prerequisites': []},
    {'credits': 3, 'prerequisites': [False]},
    {'credits': 3, 'prerequisites': ['MAT1001'], 'value': {'credits': 3, 'prerequisites': ['MAT1001']}},
])
def test_combined_rewrite_facts_reject_unsupported_shapes(payload):
    with pytest.raises(RAGDataError):
        _facts({'field': 'credits_and_prerequisites', **payload})


def test_normal_workspace_api_pair_uses_validated_rewrite_and_preserves_sources(monkeypatch):
    monkeypatch.setenv('HUS_LLM_ENABLED', 'true')
    monkeypatch.setenv('HUS_LLM_API_KEY', 'synthetic-f2-pair-key')
    monkeypatch.setenv('HUS_LLM_MODEL', 'gemini-3.5-flash-lite')
    monkeypatch.setenv('HUS_LLM_BASE_URL', 'https://generativelanguage.googleapis.com/v1beta/openai')
    monkeypatch.setenv('HUS_RETRIEVAL_MODE', 'lexical')
    monkeypatch.setenv('HUS_ANSWER_POLICY', 'legacy')
    monkeypatch.delenv('HUS_RAG_ROOT', raising=False)
    calls = transport(monkeypatch, reply_from_bundle)
    get_hus_answerer.cache_clear()
    try:
        with closing(TestClient(app)) as client:
            payload = request().model_dump(mode='json')
            original = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': False}).json()
            rewritten = client.post('/hus/chat', json={**payload, 'allow_llm_rewrite': True}).json()
        assert original['hus_answer']['status'] == 'answered'
        assert rewritten['generation']['used'] is True and len(calls) == 1
        assert rewritten['hus_answer'] == original['hus_answer']
        bundle = json.loads(json.loads(calls[0].content)['messages'][1]['content'])
        assert bundle['facts']['field'] == 'credits_and_prerequisites'
        assert 'value' not in bundle['facts']
        assert bundle['facts']['credits'] == original['hus_answer']['facts']['credits']
        assert bundle['facts']['prerequisites'] == original['hus_answer']['facts']['prerequisites']
    finally:
        get_hus_answerer.cache_clear()
