"""System identity and VNU ownership against disposable PostgreSQL only."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth import mail, repository
from app.auth.security import csrf, password_hash, password_matches
from app.auth.settings import settings
from app.integrations.daotao import runtime, store
from app.integrations.daotao.snapshot import snapshot
from app.main import app
from tests.database.test_hus_migration_runtime import runtime_engine  # noqa: F401

pytestmark = pytest.mark.hus_postgres
PASSWORD = 'A synthetic password phrase 2099!'




@pytest.fixture
def system(runtime_engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('AUTH_TOKEN_PEPPER', 'synthetic-auth-secret-with-more-than-32-characters')
    monkeypatch.setenv('EMAIL_BACKEND', 'fake')
    settings.cache_clear()
    monkeypatch.setattr(repository, 'engine', lambda: runtime_engine)
    monkeypatch.setattr(store, 'engine', lambda: runtime_engine)
    messages = []
    monkeypatch.setattr(mail, 'send_verification', lambda email, value: messages.append((email, value)))

    async def collect(value):
        subject = value.get('subject', value.get('username'))
        return {'authenticated': True, 'subject': subject, 'snapshot': snapshot([['1', 'TEST001', 'Synthetic course', '3', '8', 'B', '3']]),
                'profile': {'name': 'Synthetic student', 'program': None, 'cohort': None},
                'cookies': [{'name': 'synthetic', 'value': 'private-test-cookie',
                             'domain': 'daotao.vnu.edu.vn', 'path': '/dkmh/', 'expires': -1}]}

    monkeypatch.setattr(runtime, 'collect', collect)
    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        client.headers['origin'] = 'http://127.0.0.1:8000'
        yield client, runtime_engine, messages
    settings.cache_clear()


def register(client, messages, email='admin@sohoctap.test'):
    value = repository.register(email,email,'Synthetic administrator',password_hash(PASSWORD),'synthetic-nonce')
    messages.append((email,value))
    return value


def verified_login(client, messages, email='admin@sohoctap.test'):
    raw = register(client, messages, email)
    repository.verify_email(raw,'synthetic-nonce')
    with repository.engine().begin() as conn:
        conn.execute(text("UPDATE accounts SET role='admin' WHERE email=:email"),{'email':email})
    result=client.post('/auth/login',json={'email':email,'password':PASSWORD})
    assert result.status_code==200,result.text
    state=client.get('/auth/session').json()
    client.headers['x-csrf-token']=state['csrf_token']
    return state['account']


def test_admin_account_detail_reads_login_and_consultation_metadata(system):
    client, db, messages = system
    principal = verified_login(client, messages)
    account_id = principal['account_id']
    with db.begin() as conn:
        conn.execute(text("""INSERT INTO portal_users(id,subject,profile)
            VALUES('00000000-0000-4000-8000-000000000456','synthetic-student',
                   '{"name":"Student from VNU","program":"Computer science","cohort":"K68"}'::jsonb)"""))
        conn.execute(text("""INSERT INTO account_portal_links(account_id,portal_owner_id)
            VALUES(:account_id,'00000000-0000-4000-8000-000000000456')"""),
            {'account_id': account_id})
    repository.record_activity(account_id, 'advisor')
    repository.record_activity(account_id, 'recommendation')
    assert client.post('/auth/logout').status_code == 200
    assert client.post('/auth/login', json={'email': 'admin@sohoctap.test',
                                            'password': PASSWORD}).status_code == 200

    response = client.get(f'/admin/users/{account_id}')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['account']['id'] == account_id
    assert data['account']['profile_name'] == 'Student from VNU'
    assert data['account']['profile_program'] == 'Computer science'
    assert data['account']['profile_cohort'] == 'K68'
    assert data['account']['last_login_at'] is not None
    assert data['account']['last_logout_at'] is not None
    assert {event['kind'] for event in data['events']} == {'login', 'logout', 'advisor', 'recommendation'}
    assert len(data['events']) == 5
    assert 'password_hash' not in data['account']
    assert all(set(event) == {'kind', 'created_at'} for event in data['events'])


def test_admin_account_detail_without_vnu_profile_or_logout(system):
    client, _, messages = system
    principal = verified_login(client, messages)

    response = client.get(f"/admin/users/{principal['account_id']}")
    assert response.status_code == 200, response.text
    account = response.json()['account']
    assert account['email'] == 'admin@sohoctap.test'
    assert account['profile_name'] is None
    assert account['profile_program'] is None
    assert account['profile_cohort'] is None
    assert account['last_login_at'] is not None
    assert account['last_logout_at'] is None


def test_password_change_rotates_and_revokes_old_session(system):
    client, _, messages = system
    verified_login(client, messages)
    old = client.cookies.get('study_app_session')
    replacement = 'Another strong synthetic password phrase!'
    assert client.post('/me/password', json={'current_password': PASSWORD, 'new_password': replacement}).status_code == 200
    assert client.get('/auth/session').json()['authenticated']
    client.cookies.clear()
    client.cookies.set('study_app_session', old)
    assert client.get('/auth/session').json() == {'authenticated': False}


def test_seed_is_persisted_idempotent_and_requires_password_change(system, monkeypatch, tmp_path):
    import uuid
    from pathlib import Path

    from database.tools import seed_system_accounts as seeder
    client, engine, _ = system
    monkeypatch.setattr(seeder, 'engine', lambda: engine)
    handoff = Path('backups/system_auth_20261025') / (tmp_path.name + '-' + uuid.uuid4().hex + '-seed.private.txt')
    assert seeder.seed(handoff) == 2
    original = handoff.read_bytes()
    assert seeder.seed(handoff) == 0
    assert handoff.read_bytes() == original
    with engine.connect() as conn:
        rows = conn.execute(text('SELECT email,role,password_hash,must_change_password,seeded_for_dev FROM accounts')).mappings().all()
        assert {row['role'] for row in rows} == {'admin', 'student'}
        assert all(row['must_change_password'] and row['seeded_for_dev'] and row['password_hash'].startswith('$argon2id$') for row in rows)
        assert conn.execute(text('SELECT count(*) FROM portal_users')).scalar_one() == 0
    temporary = original.decode().split('Temporary password: ')[1].splitlines()[0]
    assert client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': temporary}).status_code == 200
    state = client.get('/auth/session').json()
    client.headers['x-csrf-token'] = state['csrf_token']
    assert client.get('/admin/users').json() == {'detail': 'password_change_required'}
    assert client.post('/me/portal-connection', json={'username': 'x', 'password': 'x'}).status_code == 403
    assert client.post('/me/password', json={'current_password': temporary, 'new_password': PASSWORD}).status_code == 200
    assert client.get('/admin/users').status_code == 200


def test_seed_collision_does_not_reset_an_existing_user(system, monkeypatch, tmp_path):
    from pathlib import Path

    from database.tools import seed_system_accounts as seeder
    client, engine, messages = system
    verified_login(client, messages, 'admin@sohoctap.test')
    monkeypatch.setattr(seeder, 'engine', lambda: engine)
    with pytest.raises(RuntimeError, match='conflicts'):
        seeder.seed(Path('backups/system_auth_20261025') / (tmp_path.name + '-collision.private.txt'))
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM accounts')).scalar_one() == 1
        assert password_matches(conn.execute(text('SELECT password_hash FROM accounts')).scalar_one(), PASSWORD)






def test_logout_of_a_rotated_token_also_revokes_its_replacement(system):
    client, _, messages = system
    verified_login(client, messages)
    old = client.cookies.get('study_app_session')
    assert client.post('/me/password', json={'current_password': PASSWORD, 'new_password': 'A fresh synthetic replacement phrase!'}).status_code == 200
    replacement = client.cookies.get('study_app_session')
    client.cookies.clear()
    client.cookies.set('study_app_session', old, domain='127.0.0.1', path='/')
    client.headers['x-csrf-token'] = csrf(old)
    assert client.post('/auth/logout').status_code == 200
    client.cookies.set('study_app_session', replacement, domain='127.0.0.1', path='/')
    assert client.get('/auth/session').json() == {'authenticated': False}










def test_concurrent_password_rotation_and_logout_cannot_leave_a_live_session(system):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.auth.security import AuthFailure, password_hash
    client, _, messages = system
    principal = verified_login(client, messages)
    old = client.cookies.get('study_app_session')
    encoded = password_hash('Concurrent synthetic replacement phrase!')
    barrier = Barrier(2)
    def change():
        barrier.wait()
        try:
            return repository.change_password(principal, PASSWORD, encoded)
        except AuthFailure as error:
            assert error.code == 'session_expired'
            return None
    def logout():
        barrier.wait()
        repository.revoke_token(old)
    with ThreadPoolExecutor(max_workers=2) as workers:
        changing = workers.submit(change)
        leaving = workers.submit(logout)
        replacement = changing.result(timeout=10)
        leaving.result(timeout=10)
    assert repository.session_from_token(old) is None
    if replacement:
        assert repository.session_from_token(replacement) is None


def test_two_admins_cannot_concurrently_remove_all_admins(system):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.auth.security import AuthFailure
    client, engine, messages = system
    first = verified_login(client, messages, 'first-admin@sohoctap.test')
    proof = register(client, messages, 'second-admin@sohoctap.test')
    repository.verify_email(proof, 'synthetic-nonce')
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET role='admin'"))
    second = repository.session_from_token(repository.login('second-admin@sohoctap.test', PASSWORD))
    barrier = Barrier(2)
    def demote(actor, target):
        barrier.wait()
        try:
            repository.update_user(actor, target, {'role':'student'})
            return 'updated'
        except AuthFailure as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as workers:
        tasks = [workers.submit(demote, first, second['account_id']), workers.submit(demote, second, first['account_id'])]
        results = [task.result(timeout=10) for task in tasks]
    assert results.count('updated') == 1
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM accounts WHERE role='admin' AND is_active")).scalar_one() == 1


def test_production_readiness_rejects_active_development_accounts(system, monkeypatch, tmp_path):
    import uuid
    from pathlib import Path
    from types import SimpleNamespace

    from app.errors import StorageDataError
    from app.main import check_auth_ready
    from database.tools import seed_system_accounts as seeder
    _, engine, _ = system
    monkeypatch.setattr(seeder, 'engine', lambda: engine)
    seeder.seed(Path('backups/system_auth_20261025') / (uuid.uuid4().hex + '-production-gate.private.txt'))
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setenv('EMAIL_BACKEND', 'smtp')
    monkeypatch.setenv('SMTP_SECURITY', 'starttls')
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://study.example.com')
    monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'https://study.example.com')
    monkeypatch.setattr('app.main.get_settings', lambda: SimpleNamespace(storage_backend='postgres'))
    settings.cache_clear()
    with pytest.raises(StorageDataError, match='seed'):
        check_auth_ready()


def test_admin_totp_2fa_enrollment_login_replay_backup_codes_and_disable(system, monkeypatch):
    from app.auth import security as auth_security

    client, _, messages = system
    verified_login(client, messages)

    # 1. Initially disabled
    status_resp = client.get('/me/2fa/status')
    assert status_resp.status_code == 200
    assert status_resp.json()['enabled'] is False

    # 2. Setup requires valid current password
    assert client.post('/me/2fa/setup', json={'current_password': 'wrong-password'}).status_code == 401
    setup_resp = client.post('/me/2fa/setup', json={'current_password': PASSWORD})
    assert setup_resp.status_code == 200
    setup = setup_resp.json()
    secret = setup['secret']
    assert setup['otpauth_uri'].startswith('otpauth://totp/')
    assert setup['qr_svg_data_url'].startswith('data:image/svg+xml;base64,')

    # 3. Confirm requires valid TOTP code; activates 2FA and returns 10 one-time backup codes
    base_time = 1_700_000_000.0
    monkeypatch.setattr(auth_security.time, 'time', lambda: base_time)
    assert client.post('/me/2fa/confirm', json={'code': '000000'}).status_code == 400
    first_otp = auth_security.totp_code(secret, for_time=base_time)
    confirm_resp = client.post('/me/2fa/confirm', json={'code': first_otp})
    assert confirm_resp.status_code == 200
    confirm = confirm_resp.json()
    assert confirm['enabled'] is True
    backup_codes = confirm['backup_codes']
    assert len(backup_codes) == 10

    # 4. Logout -> next password login returns challenge token (no session granted yet)
    assert client.post('/auth/logout').status_code == 200
    step1 = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD})
    assert step1.status_code == 200
    step1_data = step1.json()
    assert step1_data['authenticated'] is False and step1_data['requires_2fa'] is True
    challenge = step1_data['challenge_token']
    assert client.get('/auth/session').json() == {'authenticated': False}

    # 5. Replaying the same 30s TOTP code must be rejected
    replay = client.post('/auth/login/2fa', json={'challenge_token': challenge, 'code': first_otp})
    assert replay.status_code == 401 and replay.json() == {'detail': 'invalid_2fa_code'}

    # 6. Next 30s TOTP step succeeds and issues session
    next_time = base_time + 30.0
    monkeypatch.setattr(auth_security.time, 'time', lambda: next_time)
    next_otp = auth_security.totp_code(secret, for_time=next_time)
    step2 = client.post('/auth/login/2fa', json={'challenge_token': challenge, 'code': next_otp})
    assert step2.status_code == 200
    assert step2.json()['method'] == 'totp'
    state = client.get('/auth/session').json()
    assert state['authenticated'] is True and state['account']['totp_enabled'] is True
    client.headers['x-csrf-token'] = state['csrf_token']

    # 7. Challenge token is single-use
    assert client.post('/auth/login/2fa', json={'challenge_token': challenge, 'code': next_otp}).status_code == 401

    # 8. Login using one-time backup code succeeds once, fails on reuse
    assert client.post('/auth/logout').status_code == 200
    c2 = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD}).json()['challenge_token']
    bk_login = client.post('/auth/login/2fa', json={'challenge_token': c2, 'code': backup_codes[0]})
    assert bk_login.status_code == 200
    assert bk_login.json()['method'] == 'backup_code'
    assert bk_login.json()['backup_codes_remaining'] == 9
    client.headers['x-csrf-token'] = client.get('/auth/session').json()['csrf_token']
    assert client.post('/auth/logout').status_code == 200
    c3 = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD}).json()['challenge_token']
    assert client.post('/auth/login/2fa', json={'challenge_token': c3, 'code': backup_codes[0]}).status_code == 401

    # 9. Complete login with fresh OTP, regenerate backup codes, and disable 2FA
    third_time = base_time + 60.0
    monkeypatch.setattr(auth_security.time, 'time', lambda: third_time)
    assert client.post('/auth/login/2fa', json={
        'challenge_token': c3, 'code': auth_security.totp_code(secret, for_time=third_time)
    }).status_code == 200
    client.headers['x-csrf-token'] = client.get('/auth/session').json()['csrf_token']

    fourth_time = base_time + 90.0
    monkeypatch.setattr(auth_security.time, 'time', lambda: fourth_time)
    regen = client.post('/me/2fa/backup-codes/regenerate', json={
        'current_password': PASSWORD, 'code': auth_security.totp_code(secret, for_time=fourth_time)
    })
    assert regen.status_code == 200 and len(regen.json()['backup_codes']) == 10
    new_backup = regen.json()['backup_codes'][0]

    disable = client.post('/me/2fa/disable', json={'current_password': PASSWORD, 'code': new_backup})
    assert disable.status_code == 200 and disable.json()['enabled'] is False
    assert client.post('/auth/logout').status_code == 200

    # 10. After disable, direct 1-step login works again
    direct = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD})
    assert direct.status_code == 200 and direct.json() == {'authenticated': True}


def test_login_lockout_auto_recovers_and_turnstile_enforced_when_enabled(system, monkeypatch):
    from app.api import auth as auth_api
    from app.api import portal as portal_api

    client, engine, messages = system
    verified_login(client, messages)
    assert client.post('/auth/logout').status_code == 200

    # 1. /auth/config defaults to Turnstile disabled offline
    cfg = client.get('/auth/config')
    assert cfg.status_code == 200
    assert cfg.json() == {'turnstile_enabled': False, 'turnstile_site_key': None}

    # 2. 3 consecutive wrong passwords trigger exponential backoff (429 account_locked + Retry-After)
    for _ in range(3):
        resp = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': 'wrong-password-123!'})
        assert resp.status_code == 401
    locked = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD})
    assert locked.status_code == 429
    assert locked.json() == {'detail': 'account_locked'}
    assert int(locked.headers['retry-after']) >= 1

    # 3. Once locked_until expires, account automatically unlocks and successful login clears failure counter
    with engine.begin() as conn:
        conn.execute(text("UPDATE auth_login_lockouts SET locked_until=now()-interval '1 second'"))
    ok = client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD})
    assert ok.status_code == 200
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM auth_login_lockouts')).scalar_one() == 0

    # 4. With Turnstile enabled + mocked verifier, /auth/config exposes only site key and login/vnu verify token
    client.headers['x-csrf-token'] = client.get('/auth/session').json()['csrf_token']
    assert client.post('/auth/logout').status_code == 200
    # Reset rate-limit window before the Turnstile sub-phase (lockout phase already consumed 6 login slots).
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM auth_rate_limits'))
    monkeypatch.setenv('CLOUDFLARE_TURNSTILE_SITE_KEY', '1x00000000000000000000AA')
    monkeypatch.setenv('CLOUDFLARE_TURNSTILE_SECRET_KEY', '1x0000000000000000000000000000000AA')
    settings.cache_clear()
    cfg2 = client.get('/auth/config').json()
    assert cfg2 == {'turnstile_enabled': True, 'turnstile_site_key': '1x00000000000000000000AA'}

    seen_tokens = []

    async def fake_verify(token, *, remote_ip=None):
        seen_tokens.append((token, remote_ip))
        if not token:
            from fastapi import HTTPException
            raise HTTPException(400, 'turnstile_required')
        if token != 'good-turnstile-token':
            from fastapi import HTTPException
            raise HTTPException(403, 'turnstile_failed')

    monkeypatch.setattr(auth_api, 'verify_turnstile', fake_verify)
    monkeypatch.setattr(portal_api, 'verify_turnstile', fake_verify)

    assert client.post('/auth/login', json={'email': 'admin@sohoctap.test', 'password': PASSWORD}).status_code == 400
    assert client.post('/auth/login', json={
        'email': 'admin@sohoctap.test', 'password': PASSWORD, 'turnstile_token': 'bad'
    }).status_code == 403
    assert client.post('/auth/login', json={
        'email': 'admin@sohoctap.test', 'password': PASSWORD, 'turnstile_token': 'good-turnstile-token'
    }).status_code == 200
    assert client.post('/auth/vnu', json={'username': 'synthetic-ts', 'password': 'private'}).status_code == 400
    assert client.post('/auth/vnu', json={
        'username': 'synthetic-ts', 'password': 'private', 'turnstile_token': 'good-turnstile-token'
    }).status_code == 200
    assert len(seen_tokens) == 5


def test_auth_audit_events_capture_client_ip_user_agent_and_failure_reason(system):
    from app.auth.security import audit_ip_digest

    client, engine, messages = system
    principal = verified_login(client, messages)
    assert client.post('/auth/logout').status_code == 200

    # 1. Failed login records durable audit row with client_ip, ip_digest, sanitized UA, failure_reason
    bad = client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': 'wrong-password-123!'},
        headers={'User-Agent': 'TestBrowser/1.0\r\nFakeHeader'},
    )
    assert bad.status_code == 401

    # 2. Successful login records ok audit row with client_ip, ip_digest, UA and no failure_reason
    ok = client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': 'TestBrowser/2.0 (Windows)'},
    )
    assert ok.status_code == 200

    with engine.connect() as conn:
        failed_row = conn.execute(text("""
            SELECT action, result, client_ip, ip_digest, user_agent, failure_reason
            FROM auth_audit_events WHERE action='login_failed'
            ORDER BY id DESC LIMIT 1
        """)).mappings().one()
        assert failed_row['result'] == 'failed'
        assert failed_row['failure_reason'] == 'invalid_login'
        assert failed_row['client_ip'] == 'testclient'
        assert failed_row['ip_digest'] == audit_ip_digest('testclient')
        assert failed_row['user_agent'] == 'TestBrowser/1.0 FakeHeader'

        ok_row = conn.execute(text("""
            SELECT action, result, client_ip, ip_digest, user_agent, failure_reason
            FROM auth_audit_events WHERE action='login' AND target_id=:id
            ORDER BY id DESC LIMIT 1
        """), {'id': principal['account_id']}).mappings().one()
        assert ok_row['result'] == 'ok'
        assert ok_row['failure_reason'] is None
        assert ok_row['client_ip'] == 'testclient'
        assert ok_row['ip_digest'] == audit_ip_digest('testclient')
        assert ok_row['user_agent'] == 'TestBrowser/2.0 (Windows)'

    # 3. account_detail timeline remains clean (result='ok' only, exact keys preserved)
    client.headers['x-csrf-token'] = client.get('/auth/session').json()['csrf_token']
    detail = client.get(f"/admin/users/{principal['account_id']}").json()
    assert all(event['kind'] != 'login_failed' for event in detail['events'])
    assert all(set(event) == {'kind', 'created_at'} for event in detail['events'])


def test_multi_device_session_list_and_remote_revocation(system):
    client, _, messages = system
    verified_login(client, messages)
    cookie_a = client.cookies.get('study_app_session')
    assert cookie_a

    # Second device signs in without sending Device A's cookie -> two concurrent active sessions
    client.cookies.clear()
    login_b = client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1'},
    )
    assert login_b.status_code == 200
    cookie_b = client.cookies.get('study_app_session')
    state_b = client.get('/auth/session').json()
    client.headers['x-csrf-token'] = state_b['csrf_token']

    listed = client.get('/me/sessions')
    assert listed.status_code == 200
    sessions = listed.json()['sessions']
    assert len(sessions) == 2
    assert sessions[0]['is_current'] is True
    assert sessions[0]['device_label'] == 'Safari · iOS'
    other_session_id = sessions[1]['session_id']
    assert sessions[1]['is_current'] is False

    # Revoke Device A remotely
    revoked = client.delete(f'/me/sessions/{other_session_id}')
    assert revoked.status_code == 200
    assert revoked.json() == {'revoked': True, 'session_id': other_session_id, 'is_current': False}
    assert repository.session_from_token(cookie_a) is None
    assert repository.session_from_token(cookie_b) is not None

    # Create a 3rd device, then revoke all other sessions in one action
    client.cookies.clear()
    assert client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Firefox/131.0'},
    ).status_code == 200
    cookie_c = client.cookies.get('study_app_session')

    client.cookies.clear()
    client.cookies.set('study_app_session', cookie_b)
    client.headers['x-csrf-token'] = csrf(cookie_b)
    revoke_others = client.post('/me/sessions/revoke-others')
    assert revoke_others.status_code == 200
    assert revoke_others.json() == {'revoked_count': 1}
    assert repository.session_from_token(cookie_c) is None
    assert len(client.get('/me/sessions').json()['sessions']) == 1

    # Cross-account isolation: another user cannot revoke Device B's session
    client.cookies.clear()
    assert client.post('/auth/vnu', json={'username': 'other-student', 'password': 'private'}).status_code == 200
    client.headers['x-csrf-token'] = client.get('/auth/session').json()['csrf_token']
    assert client.delete(f"/me/sessions/{state_b['account']['session_id']}").status_code == 404


def test_admin_login_alert_triggered_on_new_device_and_silent_on_known_device(system, monkeypatch):
    client, engine, messages = system
    alerts = []
    monkeypatch.setattr(mail, 'send_admin_login_alert', lambda recipient, **kw: alerts.append((recipient, kw)))

    # 1. Baseline login (Chrome · Windows) -> no prior history, no alert
    raw = register(client, messages)
    repository.verify_email(raw, 'synthetic-nonce')
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET role='admin' WHERE email='admin@sohoctap.test'"))
    chrome_ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36'
    assert client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': chrome_ua},
    ).status_code == 200
    assert alerts == []

    # 2. Repeat login from same IP and same device family -> still silent
    client.cookies.clear()
    assert client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': chrome_ua},
    ).status_code == 200
    assert alerts == []

    # 3. Login from a new device (Safari · iOS) -> triggers alert & audit row
    client.cookies.clear()
    safari_ua = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1'
    assert client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': safari_ua},
    ).status_code == 200
    assert len(alerts) == 1
    assert alerts[0][0] == 'admin@sohoctap.test'
    assert alerts[0][1]['device_label'] == 'Safari · iOS'
    assert alerts[0][1]['reason'] == 'new_device'
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM auth_audit_events WHERE action='admin_login_alert'")).scalar_one() == 1

    # 4. Mail delivery failure never breaks admin sign-in
    monkeypatch.setattr(mail, 'send_admin_login_alert', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('smtp down')))
    client.cookies.clear()
    assert client.post(
        '/auth/login',
        json={'email': 'admin@sohoctap.test', 'password': PASSWORD},
        headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Firefox/131.0'},
    ).status_code == 200


def test_account_change_rolls_back_when_audit_write_fails(system, monkeypatch):
    client, db, messages = system
    actor = verified_login(client, messages)
    register(client, messages, 'second@sohoctap.test')
    with db.connect() as conn:
        target = conn.execute(text("SELECT id::text FROM accounts WHERE email='second@sohoctap.test'")).scalar_one()

    def failed_audit(*args, **kwargs):
        raise RuntimeError('synthetic audit failure')

    monkeypatch.setattr('app.audit.service.log_admin_action', failed_audit)
    with pytest.raises(RuntimeError):
        repository.update_user(actor, target, {'is_active': False})
    with db.connect() as conn:
        assert conn.execute(text('SELECT is_active FROM accounts WHERE id=:id'), {'id': target}).scalar_one() is True


def test_list_users_admin_credentials_flag_and_create_admin_flow(system):
    client, engine, messages = system

    # 1. Create a VNU student account (VNU-only, no local admin credentials)
    assert client.post('/auth/vnu', json={'username': '23009999', 'password': 'private'}).status_code == 200
    student_state = client.get('/auth/session').json()
    client.headers['x-csrf-token'] = student_state['csrf_token']
    # Student cannot create admin account
    assert client.post('/admin/users/admin', json={
        'email': 'nope@sohoctap.test', 'display_name': 'Nope'
    }).status_code == 403
    assert client.post('/auth/logout').status_code == 200

    # 2. Sign in as existing admin and check has_admin_credentials flags in GET /admin/users
    verified_login(client, messages)
    rows = client.get('/admin/users').json()['items']
    admin_row = next(r for r in rows if r['email'] == 'admin@sohoctap.test')
    student_row = next(r for r in rows if r['vnu_subject'] == '23009999')
    assert admin_row['has_admin_credentials'] is True
    assert student_row['has_admin_credentials'] is False
    # VNU student still cannot be directly promoted to admin
    assert client.patch(f"/admin/users/{student_row['id']}", json={'role': 'admin'}).json() == {
        'detail': 'admin_credentials_required'
    }

    # 3. Create a new dedicated admin via POST /admin/users/admin
    created = client.post('/admin/users/admin', json={
        'email': 'newadmin@sohoctap.test',
        'display_name': 'New Administrator',
        'username': 'new-admin',
    })
    assert created.status_code == 201, created.text
    payload = created.json()
    temp_pwd = payload['temporary_password']
    assert len(temp_pwd) >= 16
    new_acct = payload['account']
    assert new_acct['role'] == 'admin'
    assert new_acct['must_change_password'] is True
    assert new_acct['has_admin_credentials'] is True
    assert new_acct['username'] == 'new-admin'

    # Duplicate email and duplicate username rejected with 409
    dup_email = client.post('/admin/users/admin', json={'email': 'NEWADMIN@sohoctap.test', 'display_name': 'Dup'})
    assert dup_email.status_code == 409 and dup_email.json() == {'detail': 'email_already_exists'}
    dup_user = client.post('/admin/users/admin', json={
        'email': 'another@sohoctap.test', 'display_name': 'Dup2', 'username': 'NEW-ADMIN'
    })
    assert dup_user.status_code == 409 and dup_user.json() == {'detail': 'username_already_exists'}

    # Audit log recorded account.create_admin without leaking the temporary password
    with engine.connect() as conn:
        audit_row = conn.execute(text(
            "SELECT action, summary, details::text FROM admin_audit_logs WHERE action='account.create_admin'"
        )).mappings().one()
        assert 'newadmin@sohoctap.test' in audit_row['summary']
        assert temp_pwd not in audit_row['details']
        assert conn.execute(text("SELECT count(*) FROM auth_audit_events WHERE action='create_admin'")).scalar_one() == 1

    # 4. New admin can be demoted and re-promoted via PATCH /admin/users/{id} because it has local credentials
    assert client.patch(f"/admin/users/{new_acct['id']}", json={'role': 'student'}).status_code == 200
    assert client.patch(f"/admin/users/{new_acct['id']}", json={'role': 'admin'}).status_code == 200

    # 5. New admin signs in with temporary password -> must change password -> then accesses admin & 2FA
    assert client.post('/auth/logout').status_code == 200
    assert client.post('/auth/login', json={'username': 'new-admin', 'password': temp_pwd}).status_code == 200
    state = client.get('/auth/session').json()
    assert state['account']['must_change_password'] is True
    client.headers['x-csrf-token'] = state['csrf_token']
    assert client.get('/admin/users').json() == {'detail': 'password_change_required'}

    new_strong = 'FreshAdminPassphrase!2099'
    assert client.post('/me/password', json={'current_password': temp_pwd, 'new_password': new_strong}).status_code == 200
    state2 = client.get('/auth/session').json()
    assert state2['account']['must_change_password'] is False
    client.headers['x-csrf-token'] = state2['csrf_token']
    assert client.get('/admin/users').status_code == 200
    assert client.get('/me/2fa/status').status_code == 200
