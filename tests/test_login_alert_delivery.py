"""Admin sign-in alerts: sent after the response, and honest about missing SMTP settings.

Offline: the repository is stubbed and no mail server is contacted.
"""

import http.client
import json
import logging
import smtplib
import threading
import time
from dataclasses import replace

import pytest
import uvicorn

from app.api import auth as auth_api
from app.auth import mail, repository
from app.auth.dependencies import COOKIE
from app.auth.settings import settings
from app.main import app

ORIGIN = 'http://127.0.0.1:8000'
RECIPIENT = 'admin@sohoctap.test'
ALERT = {
    'recipient': RECIPIENT,
    'client_ip': '198.51.100.77',
    'device_label': 'Safari - iOS',
    'user_agent': 'Safari',
    'login_time_utc': '2026-12-22 03:00:00 UTC',
    'reason': 'new_ip_and_device',
}
LOGIN = ('/auth/login', {'email': RECIPIENT, 'password': 'synthetic password'})
SIGNIN = ('/auth/signin', {'username': RECIPIENT, 'password': 'synthetic password'})
LOGIN_2FA = ('/auth/login/2fa', {'challenge_token': 'c' * 40, 'code': '123456'})
both_logins = pytest.mark.parametrize('path, payload', [LOGIN, SIGNIN, LOGIN_2FA], ids=['login', 'signin', '2fa'])


@pytest.fixture
def stub_repository(monkeypatch):
    async def no_turnstile(*args, **kwargs):
        return None

    result = {'session_token': 'synthetic-session', 'login_alert': dict(ALERT)}
    monkeypatch.setattr(auth_api, 'verify_turnstile', no_turnstile)
    for name in ('rate', 'check_lockout', 'clear_auth_failures', 'record_auth_failure'):
        monkeypatch.setattr(repository, name, lambda *a, **kw: None)
    monkeypatch.setattr(repository, 'revoke_token', lambda raw: [])
    monkeypatch.setattr(repository, 'is_admin_identifier', lambda normalized: True)
    monkeypatch.setattr(repository, 'begin_login', lambda *a: dict(result))
    monkeypatch.setattr(
        repository, 'complete_login_2fa',
        lambda *a: {**result, 'method': 'totp', 'backup_codes_remaining': 8},
    )
    return result


@pytest.fixture
def server(stub_repository):
    """A real HTTP server: TestClient waits for background work, so it cannot prove ordering."""
    instance = uvicorn.Server(
        uvicorn.Config(app, host='127.0.0.1', port=0, lifespan='off', log_config=None)
    )
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not instance.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert instance.started
    yield instance.servers[0].sockets[0].getsockname()[1]
    instance.should_exit = True
    thread.join(10)


def post(port, path, payload):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        connection.request('POST', path, json.dumps(payload), {
            'Host': '127.0.0.1:8000', 'Origin': ORIGIN, 'Content-Type': 'application/json',
        })
        response = connection.getresponse()
        return response.status, response.headers.get_all('Set-Cookie') or [], json.load(response)
    finally:
        connection.close()


def assert_signed_in(result):
    status, cookies, payload = result
    assert status == 200 and payload['authenticated'] is True
    session = [value for value in cookies if value.startswith(f'{COOKIE}=synthetic-session;')]
    assert len(session) == 1 and 'httponly' in session[0].lower()


@both_logins
def test_response_does_not_wait_for_blocked_mail(server, monkeypatch, path, payload):
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    sent = []

    def blocked(recipient, **kwargs):
        started.set()
        release.wait(20)
        sent.append((recipient, kwargs))
        finished.set()

    monkeypatch.setattr(mail, 'send_admin_login_alert', blocked)
    try:
        assert_signed_in(post(server, path, payload))
        assert started.wait(5)
        assert not finished.is_set()
    finally:
        release.set()
    assert finished.wait(5)
    assert sent == [(RECIPIENT, {k: v for k, v in ALERT.items() if k != 'recipient'})]


@both_logins
def test_sender_exception_does_not_break_login(server, monkeypatch, path, payload):
    called = threading.Event()

    def broken(*args, **kwargs):
        called.set()
        raise RuntimeError('synthetic sender failure')

    monkeypatch.setattr(mail, 'send_admin_login_alert', broken)
    assert_signed_in(post(server, path, payload))
    assert called.wait(5)
    assert_signed_in(post(server, path, payload))


@both_logins
def test_no_alert_sends_nothing(server, stub_repository, monkeypatch, path, payload):
    calls = []
    stub_repository['login_alert'] = None
    monkeypatch.setattr(auth_api, 'BackgroundTask', lambda *a: calls.append(a))
    assert_signed_in(post(server, path, payload))
    assert calls == []


def use_mail_host(monkeypatch, host):
    config = replace(settings(), mail_backend='smtp', mail_host=host, mail_security='starttls')
    monkeypatch.setattr(mail, 'settings', lambda: config)


def send_alert():
    mail.send_admin_login_alert(RECIPIENT, **{k: v for k, v in ALERT.items() if k != 'recipient'})


@pytest.mark.parametrize('host', ['smtp.example.invalid', 'SMTP.Example.INVALID.', 'invalid', ''])
@pytest.mark.parametrize('stage', ['admin_login_alert', 'verification'])
def test_placeholder_host_is_reported_without_connecting(monkeypatch, caplog, host, stage):
    use_mail_host(monkeypatch, host)
    connections = []
    monkeypatch.setattr(smtplib, 'SMTP', lambda *a, **kw: connections.append(a))
    with caplog.at_level(logging.WARNING, logger=mail.__name__):
        if stage == 'verification':
            mail.send_verification(RECIPIENT, 'synthetic-token')
        else:
            send_alert()
    assert connections == []
    assert [r.getMessage() for r in caplog.records] == [
        f'Auth mail stage={stage} code=smtp_not_configured'
    ]


@pytest.mark.parametrize('error', [
    OSError('synthetic outage'),
    smtplib.SMTPAuthenticationError(535, b'synthetic rejection'),
])
@pytest.mark.parametrize('host', ['smtp.sohoctap.test', 'smtp.invalid.example.com'])
def test_real_smtp_failure_is_still_unavailable(monkeypatch, caplog, host, error):
    use_mail_host(monkeypatch, host)
    connections = []

    def failing(*args, **kwargs):
        connections.append(args)
        raise error

    monkeypatch.setattr(smtplib, 'SMTP', failing)
    with caplog.at_level(logging.WARNING, logger=mail.__name__):
        send_alert()
    assert len(connections) == 1
    assert [r.getMessage() for r in caplog.records] == [
        'Auth mail stage=admin_login_alert code=smtp_unavailable'
    ]
