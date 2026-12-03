"""Standalone Gemini launcher, tested with temporary fake credentials only."""
import os
from unittest.mock import patch

import pytest


def launcher():
    from tools import run_hus_llm
    return run_hus_llm


def test_loads_saved_hus_key_and_enables_only_this_process(tmp_path):
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY="fake-key"\nHUS_LLM_ENABLED=false\nDB_PASSWORD=private\n', encoding='utf-8')
    with patch.dict(os.environ, {}, clear=True):
        launcher().configure(tmp_path / '.env', root=tmp_path)
        assert os.environ['HUS_LLM_API_KEY'] == 'fake-key'
        assert os.environ['HUS_LLM_ENABLED'] == 'true'
        assert os.environ['HUS_ANSWER_POLICY'] == 'grounded_rag'
        assert os.environ['HUS_RETRIEVAL_MODE'] == 'lexical'
        assert os.environ['HUS_RAG_ROOT'] == str(tmp_path / 'data/hus/rag')
        assert 'DB_PASSWORD' not in os.environ
        assert 'generativelanguage.googleapis.com' in os.environ['HUS_LLM_BASE_URL']


def test_existing_process_key_takes_precedence(tmp_path):
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY=fake-file-key\n', encoding='utf-8')
    with patch.dict(os.environ, {'HUS_LLM_API_KEY': 'fake-process-key'}, clear=True):
        launcher().configure(tmp_path / '.env', root=tmp_path)
        assert os.environ['HUS_LLM_API_KEY'] == 'fake-process-key'


def test_missing_key_fails_without_provider(tmp_path):
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError, match='HUS_LLM_API_KEY'):
            launcher().configure(tmp_path / '.env', root=tmp_path)


def test_main_starts_loopback_server_without_printing_key(tmp_path, monkeypatch, capsys):
    import uvicorn
    module = launcher()
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY=fake-key\n', encoding='utf-8')
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    calls = []
    monkeypatch.setattr(uvicorn, 'run', lambda *args, **kwargs: calls.append((args, kwargs)))
    with patch.dict(os.environ, {}, clear=True):
        module.main([])
    assert calls[0][0] == ('app.hus.demo:app',)
    assert calls[0][1]['host'] == '127.0.0.1'
    assert calls[0][1]['port'] == 8011
    assert 'fake-key' not in capsys.readouterr().out


def test_invalid_configuration_error_does_not_echo_key(tmp_path, capsys, monkeypatch):
    module = launcher()
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY="fake secret"\n', encoding='utf-8')
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    with patch.dict(os.environ, {}, clear=True), pytest.raises(SystemExit):
        module.main([])
    assert 'fake secret' not in capsys.readouterr().err


@pytest.mark.parametrize('policy', ['legacy', 'focused', 'grounded_rag'])
def test_explicit_answer_policy_flag_overrides_grounded_default(tmp_path, monkeypatch, policy):
    import uvicorn
    module = launcher()
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY=fake-key\n', encoding='utf-8')
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    monkeypatch.setattr(uvicorn, 'run', lambda *args, **kwargs: None)
    with patch.dict(os.environ, {}, clear=True):
        module.main(['--answer-policy', policy])
        assert os.environ['HUS_ANSWER_POLICY'] == policy


def test_auto_retrieval_promotes_to_hybrid_when_artifacts_and_libs_exist(tmp_path, monkeypatch):
    import json

    import uvicorn

    from app.hus import retrieval_profile
    module = launcher()
    raw = {
        'schema_version': 'hus-retrieval-profile-1.0',
        'release_id': 'hus-data-20261111-v4',
        'release_sha256': 'b' * 64,
        'contract_path': 'data/hus/vector_contracts/v4',
        'passage_path': 'data/hus/vector_passages/v4',
        'index_path': 'data/hus/vector_indexes/v4',
        'expected_index_id': 'a' * 64,
    }
    (tmp_path / 'data/hus/vector_profiles').mkdir(parents=True)
    (tmp_path / 'data/hus/vector_profiles/hybrid_v4_20261114.json').write_text(json.dumps(raw), encoding='utf-8')
    (tmp_path / raw['contract_path']).mkdir(parents=True)
    (tmp_path / raw['passage_path']).mkdir(parents=True)
    (tmp_path / raw['passage_path'] / 'passages.jsonl').write_bytes(b'{}')
    (tmp_path / raw['index_path'] / 'chroma').mkdir(parents=True)
    for name in ('manifest.json', 'vectors.jsonl', 'chroma/chroma.sqlite3'):
        (tmp_path / raw['index_path'] / name).write_bytes(b'{}')
    (tmp_path / '.cache/hus/multilingual-e5-small').mkdir(parents=True)
    (tmp_path / '.cache/hus/multilingual-e5-small/config.json').write_text('{}', encoding='utf-8')
    (tmp_path / '.env').write_text('HUS_LLM_API_KEY=fake-key\n', encoding='utf-8')

    monkeypatch.setattr(module, 'ROOT', tmp_path)
    monkeypatch.setattr('importlib.util.find_spec', lambda name: object())
    warmed = []
    monkeypatch.setattr(retrieval_profile, 'require_hybrid', lambda **kw: warmed.append(kw))
    monkeypatch.setattr(uvicorn, 'run', lambda *a, **kw: None)
    with patch.dict(os.environ, {}, clear=True):
        module.main([])
        assert os.environ['HUS_RETRIEVAL_MODE'] == 'hybrid'
        assert os.environ['HUS_ANSWER_POLICY'] == 'grounded_rag'
        assert len(warmed) == 1
