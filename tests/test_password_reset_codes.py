"""Offline checks for password-reset codes; database behaviour is covered by the PostgreSQL tests."""

import pytest

from app.auth import password_reset, repository
from app.auth.security import AuthFailure

ALPHABET = set('ABCDEFGHJKLMNPQRSTUVWXYZ23456789')


def test_generated_codes_use_the_unambiguous_alphabet():
    codes = {password_reset.generate_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(len(code) == 8 and set(code) <= ALPHABET for code in codes)


def test_formatted_code_normalizes_back():
    assert password_reset.format_code('ABCDEFGH') == 'ABCD-EFGH'
    code = password_reset.generate_code()
    assert password_reset.normalize_code(password_reset.format_code(code)) == code


@pytest.mark.parametrize('typed', ['abcd-efgh', ' ABCD EFGH ', 'AbCd - eFgH\n', 'abcdefgh'])
def test_normalize_accepts_case_spaces_and_dashes(typed):
    assert password_reset.normalize_code(typed) == 'ABCDEFGH'


@pytest.mark.parametrize('typed', [
    None, 12345678, b'ABCDEFGH', '', 'ABCDEFG', 'ABCDEFGHJ', 'ABCD_EFGH',
    'ABCDEFG0', 'ABCDEFG1', 'ABCDEFGI', 'ABCDEFGO', 'ABCD-EFGH' + ' ' * 100,
])
def test_normalize_rejects_everything_else(typed):
    assert password_reset.normalize_code(typed) == ''


def test_malformed_code_is_rejected_without_touching_the_database(monkeypatch):
    monkeypatch.setattr(repository, 'engine', lambda: pytest.fail('database used'))
    with pytest.raises(AuthFailure) as caught:
        password_reset.confirm('admin@sohoctap.test', 'nope', 'unused', 'unused')
    assert (caught.value.code, caught.value.status) == ('reset_code_invalid', 400)


def test_server_reset_rejects_bad_input_before_the_database(monkeypatch):
    monkeypatch.setattr(repository, 'engine', lambda: pytest.fail('database used'))
    with pytest.raises(AuthFailure) as caught:
        password_reset.server_reset('not-a-uuid')
    assert caught.value.code == 'account_not_found'
    with pytest.raises(AuthFailure) as caught:
        password_reset.server_reset('00000000-0000-0000-0000-000000000000', new_email='nope')
    assert caught.value.code == 'invalid_email'


@pytest.mark.parametrize(('delivered', 'result', 'reason'),
                         [(True, 'ok', None), (False, 'failed', 'smtp_unavailable')])
def test_record_delivery_audits_the_outcome_only(monkeypatch, delivered, result, reason):
    events = []
    monkeypatch.setattr(repository, 'record_audit_event',
                        lambda action, **kwargs: events.append((action, kwargs)))
    password_reset.record_delivery('account', delivered)
    assert events == [('password_reset_requested',
                       {'target_id': 'account', 'result': result, 'failure_reason': reason})]
