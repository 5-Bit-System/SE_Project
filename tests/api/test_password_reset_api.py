"""Administrator password recovery endpoints. Offline: storage and mail are stubbed."""

import asyncio
import json
import logging
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.auth import mail, password_reset, repository, turnstile
from app.auth.dependencies import COOKIE
from app.auth.security import AuthFailure
from app.auth.settings import settings
from app.integrations.daotao import runtime
from app.main import app

ORIGIN = 'http://127.0.0.1:8000'
ADMIN = 'admin@sohoctap.test'
ACCOUNT_ID = 'synthetic-account:admin'
CODE = 'ABCDEFGH'
TYPED_CODE = 'abcd-efgh'
NEW_PASSWORD = 'Synthetic-New-Pass-42'
REQUEST = '/auth/password-reset/request'
CONFIRM = '/auth/password-reset/confirm'
CONFIRM_BODY = {'username': ADMIN, 'code': TYPED_CODE, 'new_password': NEW_PASSWORD}
REVOKE_CONNECTIONS = auth_api.revoke_connections


@pytest.fixture
def stub(monkeypatch):
    calls = {name: [] for name in ('rate', 'issue', 'send', 'delivery', 'confirm', 'audit', 'revoke')}

    def issue_code(normalized):
        calls['issue'].append(normalized)
        if normalized != ADMIN:
            return None
        return {'account_id': ACCOUNT_ID, 'recipient': ADMIN, 'code': CODE}

    def send(recipient, code, **kwargs):
        calls['send'].append((recipient, code, kwargs))
        return True

    def confirm(normalized, code, new_password, new_hash):
        calls['confirm'].append((normalized, code, new_password, new_hash))
        if normalized != ADMIN or code != CODE:
            raise AuthFailure('reset_code_invalid', 400)
        return ACCOUNT_ID

    monkeypatch.setattr(repository, 'rate', lambda *args: calls['rate'].append(args))
    monkeypatch.setattr(repository, 'record_audit_event',
                        lambda action, **kwargs: calls['audit'].append((action, kwargs)))
    monkeypatch.setattr(password_reset, 'issue_code', issue_code)
    monkeypatch.setattr(password_reset, 'record_delivery',
                        lambda *args: calls['delivery'].append(args))
    monkeypatch.setattr(password_reset, 'confirm', confirm)
    monkeypatch.setattr(mail, 'mail_ready', lambda: True)
    monkeypatch.setattr(mail, 'send_password_reset', send)
    monkeypatch.setattr(auth_api, 'revoke_connections',
                        lambda **kwargs: calls['revoke'].append(kwargs))
    return calls


@pytest.fixture
def client(stub):
    # No lifespan: these endpoints need no startup work.
    client = TestClient(app, base_url=ORIGIN)
    client.headers['origin'] = ORIGIN
    return client


def request_code(client, username=ADMIN, **extra):
    return client.post(REQUEST, json={'username': username, **extra})


def test_config_only_adds_the_flag(client, monkeypatch):
    payload = client.get('/auth/config').json()
    assert set(payload) == {'turnstile_enabled', 'turnstile_site_key', 'password_reset_enabled'}
    assert payload['password_reset_enabled'] is True
    monkeypatch.setattr(mail, 'mail_ready', lambda: False)
    assert client.get('/auth/config').json()['password_reset_enabled'] is False


def test_known_and_unknown_accounts_get_the_same_answer(client, stub):
    known = request_code(client, '  Admin@SoHocTap.test ')
    assert stub['issue'] == [ADMIN]
    assert stub['delivery'] == [(ACCOUNT_ID, True)]
    unknown = request_code(client, 'nobody@sohoctap.test')
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert known.json() == {'accepted': True}
    assert dict(known.headers) == dict(unknown.headers)
    assert 'set-cookie' not in known.headers
    assert len(stub['send']) == len(stub['delivery']) == 1


def test_code_is_formatted_before_it_goes_to_mail(client, stub):
    client.headers['user-agent'] = 'Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36'
    request_code(client)
    [(recipient, code, kwargs)] = stub['send']
    assert (recipient, code) == (ADMIN, 'ABCD-EFGH')
    assert kwargs == {'client_ip': 'testclient', 'device_label': 'Chrome · Windows'}


def test_account_lookup_happens_after_the_response(stub, monkeypatch):
    events = []
    monkeypatch.setattr(password_reset, 'issue_code', lambda normalized: events.append('lookup'))
    raw = json.dumps({'username': ADMIN}).encode()
    scope = {
        'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST',
        'scheme': 'http', 'path': REQUEST, 'raw_path': REQUEST.encode(), 'root_path': '',
        'query_string': b'', 'client': ('127.0.0.1', 50000), 'server': ('127.0.0.1', 8000),
        'headers': [(b'host', b'127.0.0.1:8000'), (b'origin', ORIGIN.encode()),
                    (b'content-type', b'application/json')],
    }
    incoming = [{'type': 'http.request', 'body': raw, 'more_body': False}]

    async def receive():
        if incoming:
            return incoming.pop()
        await asyncio.Event().wait()

    async def send(message):
        if message['type'] == 'http.response.body' and not message.get('more_body'):
            events.append('sent')

    asyncio.run(app(scope, receive, send))
    assert events == ['sent', 'lookup']


def test_mail_failure_does_not_change_the_answer(client, stub, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError(f'synthetic failure {args}')

    monkeypatch.setattr(mail, 'send_password_reset', broken)
    with caplog.at_level(logging.DEBUG):
        response = request_code(client)
    assert (response.status_code, response.json()) == (202, {'accepted': True})
    assert stub['delivery'] == [(ACCOUNT_ID, False)]
    assert CODE not in caplog.text and 'ABCD-EFGH' not in caplog.text


@pytest.mark.parametrize('name', ['issue_code', 'record_delivery'])
def test_storage_failure_after_the_response_is_swallowed(client, monkeypatch, name):
    def broken(*args):
        raise RuntimeError('synthetic storage failure')

    monkeypatch.setattr(password_reset, name, broken)
    assert request_code(client).status_code == 202


def test_unavailable_when_mail_is_not_ready(client, stub, monkeypatch):
    monkeypatch.setattr(mail, 'mail_ready', lambda: False)
    response = request_code(client)
    assert (response.status_code, response.json()) == (503, {'detail': 'password_reset_unavailable'})
    assert stub['issue'] == stub['rate'] == []


@pytest.mark.parametrize('path, payload', [
    (REQUEST, b'not json'),
    (REQUEST, []),
    (REQUEST, {}),
    (REQUEST, {'username': 7}),
    (REQUEST, {'username': '   '}),
    (REQUEST, {'username': 'a' * 255}),
    (REQUEST, {'username': ADMIN, 'extra': 'x'}),
    (CONFIRM, b'not json'),
    (CONFIRM, {'username': ADMIN, 'code': TYPED_CODE}),
    (CONFIRM, {**CONFIRM_BODY, 'extra': 'x'}),
    (CONFIRM, {**CONFIRM_BODY, 'username': ''}),
    (CONFIRM, {**CONFIRM_BODY, 'username': 'a' * 255}),
    (CONFIRM, {**CONFIRM_BODY, 'code': ''}),
    (CONFIRM, {**CONFIRM_BODY, 'code': 'A' * 33}),
    (CONFIRM, {**CONFIRM_BODY, 'new_password': ''}),
    (CONFIRM, {**CONFIRM_BODY, 'new_password': 'Aa1!' * 33}),
    (CONFIRM, {**CONFIRM_BODY, 'new_password': None}),
])
def test_malformed_requests_are_rejected(client, stub, path, payload):
    content = payload if isinstance(payload, bytes) else json.dumps(payload)
    response = client.post(path, content=content)
    assert (response.status_code, response.json()) == (400, {'detail': 'invalid_auth_request'})
    assert stub['issue'] == stub['confirm'] == []


def test_foreign_origin_is_rejected(client, stub):
    response = client.post(REQUEST, json={'username': ADMIN},
                           headers={'origin': 'https://evil.sohoctap.test'})
    assert response.status_code == 403
    assert stub['issue'] == []


def test_throttle_budgets(client, stub):
    request_code(client)
    # No per-account budget: a stranger could spend it and block the owner.
    assert stub['rate'] == [('password_reset:ip', 'testclient', 15, 900)]
    stub['rate'].clear()
    client.post(CONFIRM, json=CONFIRM_BODY)
    assert stub['rate'] == [('password_reset_confirm:ip', 'testclient', 12, 900),
                            ('password_reset_confirm:account', ADMIN, 100, 900)]


@pytest.mark.parametrize('path, payload', [(REQUEST, {'username': ADMIN}), (CONFIRM, CONFIRM_BODY)])
def test_rate_limit(client, stub, monkeypatch, path, payload):
    def limited(*args):
        raise AuthFailure('rate_limited', 429)

    monkeypatch.setattr(repository, 'rate', limited)
    response = client.post(path, json=payload)
    assert (response.status_code, response.json()) == (429, {'detail': 'rate_limited'})
    assert stub['issue'] == stub['confirm'] == []
    assert stub['audit'] == []  # throttled requests must not keep filling the audit table


def test_turnstile_is_required_when_enabled(client, stub, monkeypatch):
    config = replace(settings(), turnstile_site_key='synthetic-site',
                     turnstile_secret_key='synthetic-secret')
    monkeypatch.setattr(turnstile, 'settings', lambda: config)
    response = request_code(client)
    assert (response.status_code, response.json()) == (400, {'detail': 'turnstile_required'})
    assert stub['issue'] == []
    assert stub['rate']  # throttled before verification


def test_turnstile_token_and_address_are_verified(client, monkeypatch):
    seen = []

    async def verify(token, *, remote_ip=None):
        seen.append((token, remote_ip))

    monkeypatch.setattr(auth_api, 'verify_turnstile', verify)
    assert request_code(client, turnstile_token='synthetic-token').status_code == 202
    assert seen == [('synthetic-token', 'testclient')]


def test_confirm_success_revokes_and_sets_no_cookie(client, stub, caplog):
    client.cookies.set(COOKIE, 'synthetic-session', domain='127.0.0.1', path='/')
    with caplog.at_level(logging.DEBUG):
        response = client.post(CONFIRM, json=CONFIRM_BODY)
    assert (response.status_code, response.json()) == (200, {'reset': True})
    assert 'set-cookie' not in response.headers
    [(normalized, code, password, encoded)] = stub['confirm']
    assert (normalized, code, password) == (ADMIN, CODE, NEW_PASSWORD)
    assert encoded.startswith('$argon2id$')
    assert stub['revoke'] == [{'account_id': ACCOUNT_ID}]
    assert stub['audit'] == []
    assert NEW_PASSWORD not in caplog.text and CODE not in caplog.text
    assert TYPED_CODE not in caplog.text


def test_revoking_uses_the_live_portal_sessions(client, stub, monkeypatch):
    # The fixture replaces revoke_connections; check the real one is keyed by account.
    monkeypatch.setattr(auth_api, 'revoke_connections', REVOKE_CONNECTIONS)
    revoked = []
    session = type('Session', (), {'app_session_id': 'other', 'account_id': ACCOUNT_ID})()
    monkeypatch.setattr(runtime, 'sessions', {'key': session})
    monkeypatch.setattr(runtime, 'revoke', revoked.append)
    assert client.post(CONFIRM, json=CONFIRM_BODY).status_code == 200
    assert revoked == [session]


@pytest.mark.parametrize('change, detail, looked_up', [
    ({'code': 'ZZZZ-ZZZZ'}, 'reset_code_invalid', True),
    ({'username': 'nobody@sohoctap.test'}, 'reset_code_invalid', True),
    ({'new_password': 'short'}, 'weak_password', False),
    ({'new_password': 'Admin@Sohoctap.Test-1'}, 'weak_password', False),
])
def test_confirm_failures_are_audited_without_secrets(client, stub, caplog, change, detail,
                                                      looked_up):
    payload = {**CONFIRM_BODY, **change}
    with caplog.at_level(logging.DEBUG):
        response = client.post(CONFIRM, json=payload)
    assert (response.status_code, response.json()) == (400, {'detail': detail})
    assert 'set-cookie' not in response.headers
    assert bool(stub['confirm']) is looked_up
    assert stub['revoke'] == []
    [(action, kwargs)] = stub['audit']
    assert action == 'password_reset_failed' and kwargs['failure_reason'] == detail
    for secret in (payload['code'], payload['new_password']):
        assert secret not in response.text
        assert secret not in caplog.text
        assert secret not in str(stub['audit'])


def test_weak_password_answers_the_same_for_every_account(client):
    answers = [client.post(CONFIRM, json={**CONFIRM_BODY, 'username': name, 'new_password': 'short'})
               for name in (ADMIN, 'nobody@sohoctap.test')]
    assert answers[0].status_code == answers[1].status_code == 400
    assert answers[0].content == answers[1].content
