"""Administrator password recovery against disposable PostgreSQL only."""

# ruff: noqa: F811

import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import text

from app.auth import mail, password_reset, repository
from app.auth.security import AuthFailure, digest, password_matches
from tests.integrations.test_system_auth import (  # noqa: F401
    PASSWORD,
    runtime_engine,
    system,
    verified_login,
)

pytestmark = pytest.mark.hus_postgres
EMAIL = 'admin@sohoctap.test'
USERNAME = 'RootKeeper'
NEW_PASSWORD = 'Violet harbour lantern 7731!'
INVALID = (400, {'detail': 'reset_code_invalid'})
ACCEPTED = (202, {'accepted': True})
CODE = re.compile(r'[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}')


class Site:
    def __init__(self, client, engine, account_id, sent):
        self.client, self.engine, self.account_id, self.sent = client, engine, account_id, sent

    def sql(self, statement, **params):
        with self.engine.begin() as conn:
            result = conn.execute(text(statement), params)
            return [dict(row) for row in result.mappings()] if result.returns_rows else []

    def account(self, account_id=None):
        return self.sql('SELECT * FROM accounts WHERE id=:id', id=account_id or self.account_id)[0]

    def unthrottle(self):
        # One test makes more reset calls than the per-address windows allow. Only the reset
        # counters go, so the sign-in counters stay for the tests that are about them.
        self.sql("DELETE FROM auth_rate_limits WHERE action LIKE 'password!_reset%' ESCAPE '!'")

    def age(self, seconds):
        self.sql("UPDATE email_verification_tokens SET created_at=created_at-"
                 ":seconds*interval '1 second'", seconds=seconds)

    def ask(self, username=USERNAME):
        """Request a code and return the mails this request produced."""
        self.unthrottle()
        before = len(self.sent)
        response = self.client.post('/auth/password-reset/request', json={'username': username})
        assert (response.status_code, response.json()) == ACCEPTED, response.text
        return self.sent[before:]

    def code(self, username=USERNAME):
        mails = self.ask(username)
        assert len(mails) == 1
        return mails[0][1]

    def confirm(self, code, password=NEW_PASSWORD, username=USERNAME):
        self.unthrottle()
        return self.client.post('/auth/password-reset/confirm', json={
            'username': username, 'code': code, 'new_password': password})

    def login(self, password, username=USERNAME):
        self.client.cookies.clear()
        return self.client.post('/auth/login', json={'username': username, 'password': password})

    def use_cookie(self, value):
        self.client.cookies.clear()
        self.client.cookies.set('study_app_session', value, domain='127.0.0.1', path='/')

    def authenticated(self, cookie):
        self.use_cookie(cookie)
        return self.client.get('/auth/session').json()['authenticated']

    def add_admin(self, email, username):
        account_id = str(uuid.uuid4())
        self.sql("""INSERT INTO accounts(id,username,email,email_normalized,display_name,
            password_hash,role,email_verified_at,must_change_password)
            VALUES(:id,:username,:email,:email,'Second administrator','!unused','admin',
                   now(),false)""", id=account_id, username=username, email=email)
        return account_id


@pytest.fixture
def site(system, monkeypatch):
    """One verified administrator, still signed in, with every reset mail captured."""
    client, engine, messages = system
    sent = []

    def capture(recipient, code, **context):
        sent.append((recipient, code))
        return True
    monkeypatch.setattr(mail, 'send_password_reset', capture)
    account_id = verified_login(client, messages)['account_id']
    value = Site(client, engine, account_id, sent)
    value.sql('UPDATE accounts SET username=:name WHERE id=:id', name=USERNAME, id=account_id)
    return value


def outcome(response):
    return response.status_code, response.json()


def other_code(code):
    return 'BBBB-BBBB' if code == 'AAAA-AAAA' else 'AAAA-AAAA'


def test_full_reset_flow(site):
    old = site.client.cookies.get('study_app_session')
    before = site.account()
    site.client.cookies.clear()
    mails = site.ask()
    assert [recipient for recipient, _ in mails] == [EMAIL]
    code = mails[0][1]
    assert CODE.fullmatch(code)
    done = site.confirm(code)
    assert outcome(done) == (200, {'reset': True})
    assert 'set-cookie' not in done.headers
    after = site.account()
    assert after['auth_version'] == before['auth_version'] + 1
    assert after['password_changed_at'] is not None
    assert not site.authenticated(old)
    assert outcome(site.login(PASSWORD)) == (401, {'detail': 'invalid_login'})
    assert site.login(NEW_PASSWORD).status_code == 200
    assert site.client.get('/auth/session').json()['account']['role'] == 'admin'


@pytest.mark.parametrize('username', [
    USERNAME.lower(), f'  {USERNAME.upper()} ', EMAIL, 'ADMIN@SoHocTap.test'])
def test_identifier_case_and_loose_code_format(site, username):
    code = site.code(username)
    loose = code.lower().replace('-', '')
    assert outcome(site.confirm(loose, username=username)) == (200, {'reset': True})
    assert site.login(NEW_PASSWORD).status_code == 200


def test_every_bad_code_looks_the_same(site):
    second = site.add_admin('second@sohoctap.test', 'other-keeper')
    mine = site.code()
    theirs = site.code('other-keeper')
    assert outcome(site.confirm(other_code(mine))) == INVALID
    assert outcome(site.confirm(theirs)) == INVALID
    assert outcome(site.confirm(mine, username='nobody-here')) == INVALID
    site.sql("UPDATE email_verification_tokens SET expires_at=now()-interval '1 second' "
             'WHERE account_id=:id', id=site.account_id)
    assert outcome(site.confirm(mine)) == INVALID
    assert password_matches(site.account()['password_hash'], PASSWORD)
    # Another administrator's code was refused, not consumed.
    assert site.confirm(theirs, username='other-keeper').status_code == 200
    assert password_matches(site.account(second)['password_hash'], NEW_PASSWORD)


def test_code_works_once(site):
    code = site.code()
    assert site.confirm(code).status_code == 200
    assert outcome(site.confirm(code, 'Copper meadow compass 4482?')) == INVALID
    assert password_matches(site.account()['password_hash'], NEW_PASSWORD)


@pytest.mark.parametrize(('case', 'username'), [
    ('unknown', 'nobody-here'),
    ('student', 'student@sohoctap.test'),
    ('inactive', USERNAME),
    ('unverified', USERNAME),
    ('ambiguous', EMAIL),
])
def test_ineligible_request_sends_nothing(site, case, username):
    if case == 'student':
        repository.register(username, username, 'Synthetic student', '!unused', 'synthetic-nonce')
        site.sql('UPDATE accounts SET email_verified_at=now() WHERE email=:email', email=username)
    elif case == 'inactive':
        site.sql('UPDATE accounts SET is_active=false')
    elif case == 'unverified':
        site.sql('UPDATE accounts SET email_verified_at=NULL')
    elif case == 'ambiguous':
        # One administrator's username equals another administrator's email address.
        site.add_admin('second@sohoctap.test', EMAIL)
    assert site.ask(username) == []
    assert site.sql("SELECT id FROM email_verification_tokens "
                    "WHERE registration_digest='password_reset'") == []


def test_resend_cooldown_keeps_earlier_codes_alive(site):
    first = site.code()
    assert site.ask() == []
    assert site.ask(EMAIL) == []
    site.age(61)
    second = site.code()
    assert first != second
    assert site.confirm(first).status_code == 200
    assert outcome(site.confirm(second, 'Copper meadow compass 4482?')) == INVALID
    site.age(61)
    site.code()
    site.age(61)
    newest = site.code()
    assert site.confirm(newest, 'Copper meadow compass 4482?').status_code == 200


def test_at_most_five_codes_per_hour(site):
    for _ in range(5):
        site.code()
        site.age(61)
    assert site.ask() == []
    site.age(3600)
    site.code()
    assert len(site.sent) == 6


def test_a_stranger_cannot_use_up_the_owners_codes(site):
    for _ in range(5):
        site.code()
        site.age(61)
    assert site.ask() == []
    # All five have expired, yet the hour is not over.
    site.sql('UPDATE email_verification_tokens SET expires_at=now()')
    assert site.confirm(site.code()).status_code == 200


def test_changing_the_password_voids_codes_already_mailed(site):
    code = site.code()
    changed = 'Copper meadow compass 4482?'
    assert site.client.post('/me/password', json={
        'current_password': PASSWORD, 'new_password': changed}).status_code == 200
    assert outcome(site.confirm(code)) == INVALID
    assert site.login(changed).status_code == 200


@pytest.mark.parametrize(('username', 'password'), [
    (USERNAME, 'short'),
    (USERNAME, 'passwordpassword'),
    # Each holds the identifier the person did not type.
    (USERNAME, 'Zebra!admin!River42'),
    (EMAIL, 'Zebra!rootkeeper!River42'),
])
def test_weak_password_leaves_the_code_usable(site, username, password):
    code = site.code(username)
    assert outcome(site.confirm(code, password, username)) == (400, {'detail': 'weak_password'})
    assert password_matches(site.account()['password_hash'], PASSWORD)
    assert site.confirm(code, username=username).status_code == 200


def test_reset_lifts_the_password_lockout(site):
    for username in (USERNAME, EMAIL):
        for _ in range(3):
            assert site.login('wrong-password-123!', username).status_code == 401
    site.sql("UPDATE auth_login_lockouts SET locked_until=now()+interval '1 hour'")
    for username in (USERNAME, EMAIL):
        assert outcome(site.login(PASSWORD, username)) == (429, {'detail': 'account_locked'})
    assert site.confirm(site.code()).status_code == 200
    for username in (USERNAME, EMAIL):
        assert site.login(NEW_PASSWORD, username).status_code == 200


def test_reset_lifts_the_login_rate_limit(site):
    for username in (USERNAME.lower(), EMAIL):
        site.sql("""INSERT INTO auth_rate_limits(action,key_digest,window_start,attempts)
            VALUES('login:account',:key,to_timestamp(floor(extract(epoch from now())/900)*900),1000)
            ON CONFLICT(action,key_digest,window_start) DO UPDATE SET attempts=1000""",
                 key=digest(username, 'rate'))
        assert outcome(site.login(PASSWORD, username)) == (429, {'detail': 'rate_limited'})
    assert site.confirm(site.code()).status_code == 200
    for username in (USERNAME, EMAIL):
        assert site.login(NEW_PASSWORD, username).status_code == 200


def test_reset_clears_the_forced_password_change(site):
    site.sql('UPDATE accounts SET must_change_password=true')
    assert site.confirm(site.code()).status_code == 200
    assert site.account()['must_change_password'] is False
    assert site.login(NEW_PASSWORD).status_code == 200
    assert site.client.get('/admin/users').status_code == 200


def test_audit_trail_has_the_actions_and_no_secrets(site, monkeypatch):
    # The admin API imports its engine by name, so the shared fixture does not redirect it.
    monkeypatch.setattr('app.api.admin.engine', lambda: repository.engine())
    code = site.code()
    assert outcome(site.confirm(other_code(code))) == INVALID
    assert site.confirm(code).status_code == 200
    temporary = password_reset.server_reset(site.account_id)['temporary_password']
    stored = str([site.sql(f'SELECT * FROM {table}') for table in (
        'email_verification_tokens', 'auth_audit_events', 'admin_audit_logs')])
    secrets = (code, code.replace('-', ''), other_code(code), NEW_PASSWORD, temporary)
    for secret in secrets:
        assert secret.lower() not in stored.lower()
    actions = {row['action'] for row in site.sql('SELECT action FROM auth_audit_events')}
    expected = {'password_reset_requested', 'password_reset_completed',
                'password_reset_server', 'password_reset_failed'}
    assert expected <= actions

    assert site.login(temporary).status_code == 200
    site.client.headers['x-csrf-token'] = site.client.get('/auth/session').json()['csrf_token']
    assert site.client.post('/me/password', json={
        'current_password': temporary, 'new_password': PASSWORD}).status_code == 200
    response = site.client.get('/admin/audit-logs', params={'limit': 200})
    assert response.status_code == 200, response.text
    items = response.json()['items']
    assert {'auth.' + action for action in expected} <= {item['action'] for item in items}
    assert all(item['summary'] for item in items if item['action'].startswith('auth.password_'))
    for secret in secrets:
        assert secret.lower() not in response.text.lower()


def test_undelivered_mail_is_audited_as_failed(site, monkeypatch):
    monkeypatch.setattr(mail, 'send_password_reset', lambda recipient, code, **context: False)
    site.ask()
    rows = site.sql("SELECT result,failure_reason FROM auth_audit_events "
                    "WHERE action='password_reset_requested'")
    assert rows == [{'result': 'failed', 'failure_reason': 'smtp_unavailable'}]


def test_server_reset_gives_a_temporary_password(site):
    old = site.client.cookies.get('study_app_session')
    result = password_reset.server_reset(site.account_id)
    temporary = result['temporary_password']
    assert (result['username'], result['email']) == (USERNAME, EMAIL)
    assert len(temporary) == 20
    assert site.account()['must_change_password'] is True
    assert not site.authenticated(old)
    assert site.login(PASSWORD).status_code == 401
    assert site.login(temporary).status_code == 200
    assert site.client.get('/admin/users').json() == {'detail': 'password_change_required'}


def test_server_reset_changes_the_email_and_voids_codes(site):
    code = site.code()
    result = password_reset.server_reset(site.account_id, new_email='moved@sohoctap.test')
    assert result['email'] == 'moved@sohoctap.test'
    account = site.account()
    assert account['email_normalized'] == 'moved@sohoctap.test'
    assert account['email_verified_at'] is not None
    assert outcome(site.confirm(code)) == INVALID
    assert site.login(result['temporary_password'], 'moved@sohoctap.test').status_code == 200
    site.age(61)
    assert [recipient for recipient, _ in site.ask()] == ['moved@sohoctap.test']


def test_server_reset_can_keep_the_password(site):
    old = site.client.cookies.get('study_app_session')
    code = site.code()
    before = site.account()
    result = password_reset.server_reset(
        site.account_id, new_email='moved@sohoctap.test', change_password=False)
    assert result == {'username': USERNAME, 'email': 'moved@sohoctap.test',
                      'temporary_password': None}
    after = site.account()
    for column in ('password_hash', 'must_change_password', 'password_changed_at'):
        assert after[column] == before[column]
    assert site.authenticated(old)
    # A code mailed to the previous address must not outlive the change.
    assert outcome(site.confirm(code)) == INVALID
    assert site.login(PASSWORD).status_code == 200


def test_server_reset_refusals_and_activation(site):
    repository.register('student@sohoctap.test', 'student@sohoctap.test', 'Synthetic student',
                        '!unused', 'synthetic-nonce')
    before = site.account()

    def refused(account_id=None, **options):
        with pytest.raises(AuthFailure) as caught:
            password_reset.server_reset(account_id or site.account_id, **options)
        return caught.value.code, caught.value.status

    assert refused(str(uuid.uuid4())) == ('account_not_found', 404)
    assert refused(new_email='Student@SoHocTap.test') == ('email_already_exists', 409)
    assert refused(new_email='not-an-address') == ('invalid_email', 400)
    assert site.account() == before

    site.sql('UPDATE accounts SET is_active=false WHERE id=:id', id=site.account_id)
    assert refused() == ('account_disabled', 409)
    assert site.account()['password_hash'] == before['password_hash']
    temporary = password_reset.server_reset(site.account_id, activate=True)['temporary_password']
    assert site.account()['is_active'] is True
    assert site.login(temporary).status_code == 200


def test_list_admins_hides_password_hashes(site):
    second = site.add_admin('second@sohoctap.test', 'other-keeper')
    site.sql("UPDATE accounts SET created_at=now()+interval '1 minute' WHERE id=:id", id=second)
    repository.register('student@sohoctap.test', 'student@sohoctap.test', 'Synthetic student',
                        '!unused', 'synthetic-nonce')
    admins = password_reset.list_admins()
    assert [str(row['id']) for row in admins] == [site.account_id, second]
    for row in admins:
        assert set(row) == {'id', 'username', 'email', 'is_active', 'must_change_password',
                            'password_changed_at', 'created_at'}


def test_simultaneous_requests_issue_one_code(site):
    barrier = Barrier(2)

    def issue(identifier):
        barrier.wait(timeout=10)
        return password_reset.issue_code(identifier)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(issue, [USERNAME.lower(), EMAIL]))
    issued = [result for result in results if result is not None]
    assert len(issued) == 1
    assert (issued[0]['account_id'], issued[0]['recipient']) == (site.account_id, EMAIL)
    assert len(site.sql("SELECT id FROM email_verification_tokens "
                        "WHERE registration_digest='password_reset'")) == 1
