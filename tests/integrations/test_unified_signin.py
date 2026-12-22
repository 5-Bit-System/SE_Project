"""One sign-in route: administrator usernames must never reach the VNU portal."""

# ruff: noqa: F811

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.api import auth as auth_api
from app.api import portal as portal_api
from app.auth import repository
from app.auth import security as auth_security
from app.integrations.daotao import runtime
from app.integrations.daotao.snapshot import PortalFailure
from tests.integrations.test_system_auth import (  # noqa: F401
    PASSWORD,
    runtime_engine,
    system,
    verified_login,
)

pytestmark = pytest.mark.hus_postgres
EMAIL = 'admin@sohoctap.test'
FAILED = {'detail': 'signin_failed'}


@pytest.fixture
def signin(system, monkeypatch):
    """A signed-out client, one administrator named synthetic-admin, and every VNU submission."""
    client, engine, messages = system
    account = verified_login(client, messages)
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET username='Synthetic-Admin'"))
    assert client.post('/auth/logout').status_code == 200
    submissions = []
    collect = runtime.collect

    async def recorded(value):
        submissions.append(value['username'])
        return await collect(value)
    monkeypatch.setattr(runtime, 'collect', recorded)

    def post(username, password=PASSWORD, path='/auth/signin', **extra):
        return client.post(path, json={'username': username, 'password': password, **extra})
    post.client, post.engine, post.account, post.submissions = client, engine, account, submissions
    return post


@pytest.mark.parametrize('username', ['synthetic-admin', '  SYNTHETIC-Admin ', EMAIL, 'ADMIN@SoHocTap.test'])
def test_admin_signs_in_locally_and_never_reaches_vnu(signin, username):
    wrong = signin(username, 'wrong-password-123!')
    assert (wrong.status_code, wrong.json()) == (401, FAILED)
    # Longer than any administrator password, but valid for VNU: still an ordinary wrong password.
    long = signin(username, 'x' * 400)
    assert (long.status_code, long.json()) == (401, FAILED)
    response = signin(username)
    assert (response.status_code, response.json()) == (200, {'authenticated': True, 'role': 'admin'})
    assert signin.client.get('/auth/session').json()['account']['role'] == 'admin'
    assert signin.submissions == []


def test_student_reaches_vnu_once(signin):
    response = signin(' synthetic-student ', 'synthetic-private')
    assert response.status_code == 200
    assert response.json() == {'authenticated': True, 'warning': None, 'role': 'student'}
    assert signin.submissions == ['synthetic-student']
    assert signin.client.get('/auth/session').json()['account']['role'] == 'student'


def test_wrong_credentials_look_the_same_on_both_paths(signin, monkeypatch):
    async def reject(value):
        raise PortalFailure('identity_unverified')
    monkeypatch.setattr(runtime, 'collect', reject)
    admin, student = signin('synthetic-admin', 'wrong'), signin('synthetic-student', 'wrong')
    too_long = signin('s' * 200, 'wrong')
    for response in (admin, student, too_long):
        assert (response.status_code, response.json()) == (401, FAILED)
        assert set(response.headers) == set(admin.headers)
        assert 'set-cookie' not in response.headers


@pytest.mark.parametrize('path', ['/auth/signin', '/auth/vnu'])
def test_failed_lookup_stops_before_vnu(signin, monkeypatch, path):
    def broken(normalized):
        raise RuntimeError('synthetic database failure')
    monkeypatch.setattr(repository, 'is_admin_identifier', broken)
    for username in ('synthetic-admin', 'synthetic-student'):
        response = signin(username, path=path)
        assert (response.status_code, response.json()) == (503, {'detail': 'storage_unavailable'})
    assert signin.submissions == []


def test_disabled_admin_never_reaches_vnu(signin):
    with signin.engine.begin() as conn:
        conn.execute(text('UPDATE accounts SET is_active=false'))
    assert signin('synthetic-admin', 'wrong').json() == FAILED
    assert signin('synthetic-admin').json() == {'detail': 'account_disabled'}
    assert signin.submissions == []


def test_ambiguous_admin_never_reaches_vnu(signin):
    # One administrator's username equals another administrator's email address.
    with signin.engine.begin() as conn:
        conn.execute(text("""INSERT INTO accounts(username,password_hash,role,must_change_password)
            VALUES(:email,'!unused','admin',false)"""), {'email': EMAIL})
    response = signin(EMAIL)
    assert (response.status_code, response.json()) == (401, FAILED)
    assert signin.submissions == []


def test_admin_lockout_never_reaches_vnu_and_covers_the_old_route(signin):
    for _ in range(3):
        assert signin('synthetic-admin', 'wrong').status_code == 401
    for path in ('/auth/signin', '/auth/login'):
        locked = signin('synthetic-admin', path=path)
        assert (locked.status_code, locked.json()) == (429, {'detail': 'account_locked'})
        assert int(locked.headers['retry-after']) >= 1
    assert signin.submissions == []


def test_old_vnu_route_refuses_admin_usernames(signin):
    for username in ('synthetic-admin', 'SYNTHETIC-ADMIN', EMAIL):
        response = signin(username, path='/auth/vnu')
        assert (response.status_code, response.json()) == (401, {'detail': 'identity_unverified'})
    assert signin.submissions == []
    assert signin.client.get('/auth/session').json() == {'authenticated': False}


def test_admin_2fa_challenge_and_completion(signin, monkeypatch):
    now = 1_700_000_000.0
    monkeypatch.setattr(auth_security.time, 'time', lambda: now)
    secret = auth_security.generate_totp_secret()
    account_id = signin.account['account_id']
    with signin.engine.begin() as conn:
        conn.execute(text('UPDATE accounts SET totp_enabled=true,totp_secret_encrypted=:secret,'
                          'totp_enrolled_at=now()'),
                     {'secret': auth_security.encrypt_totp_secret(secret, account_id=account_id)})
    step = signin('synthetic-admin')
    assert step.status_code == 200 and 'set-cookie' not in step.headers
    challenge = step.json()
    assert challenge['authenticated'] is False and challenge['requires_2fa'] is True
    assert challenge['role'] == 'admin'
    done = signin.client.post('/auth/login/2fa', json={
        'challenge_token': challenge['challenge_token'],
        'code': auth_security.totp_code(secret, for_time=now)})
    assert done.status_code == 200
    assert signin.client.get('/auth/session').json()['account']['role'] == 'admin'
    assert signin.submissions == []


def test_turnstile_is_verified_once_on_either_path(signin, monkeypatch):
    seen = []

    async def verify(token, *, remote_ip=None):
        seen.append(token)
        if token != 'good':
            raise HTTPException(403, 'turnstile_failed')
    monkeypatch.setattr(auth_api, 'verify_turnstile', verify)
    monkeypatch.setattr(portal_api, 'verify_turnstile', verify)
    for username in ('synthetic-admin', 'synthetic-student'):
        seen.clear()
        assert signin(username, turnstile_token='bad').json() == {'detail': 'turnstile_failed'}
        assert signin(username, turnstile_token='good').status_code == 200
        assert seen == ['bad', 'good']
    assert signin.submissions == ['synthetic-student']


def test_lookup_is_rate_limited_per_address(signin, monkeypatch):
    lookups = []
    monkeypatch.setattr(repository, 'is_admin_identifier', lambda value: lookups.append(value))
    config = auth_api.settings()
    allowed = 3 * (config.login_rate_limit + config.vnu_login_rate_limit)
    with signin.engine.begin() as conn:
        conn.execute(text("""INSERT INTO auth_rate_limits(action,key_digest,window_start,attempts)
            VALUES('signin:ip',:key,to_timestamp(floor(extract(epoch from now())/900)*900),:attempts)"""),
            {'key': auth_security.digest('testclient', 'rate'), 'attempts': allowed})
    response = signin('synthetic-student')
    assert (response.status_code, response.json()) == (429, {'detail': 'rate_limited'})
    assert lookups == [] and signin.submissions == []


@pytest.mark.parametrize('payload', [
    {'username': 'x'}, {'username': ' ', 'password': 'x'}, {'username': 'x', 'password': ''},
    {'username': 'x', 'password': 'x' * 513}, {'username': 'x' * 255, 'password': 'x'},
    {'username': 'x', 'password': 'x', 'role': 'admin'}, {'username': 'x', 'password': 1}, [],
])
def test_malformed_signin_is_rejected(signin, payload):
    response = signin.client.post('/auth/signin', json=payload)
    assert (response.status_code, response.json()) == (400, {'detail': 'invalid_auth_request'})
    assert signin.submissions == []


def test_signin_requires_an_allowed_origin(signin):
    response = signin.client.post('/auth/signin', headers={'origin': 'https://example.invalid'},
                                  json={'username': 'synthetic-student', 'password': 'x'})
    assert (response.status_code, response.json()) == (403, {'detail': 'origin_rejected'})
    assert signin.submissions == []
