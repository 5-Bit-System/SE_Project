"""Administrator password recovery: emailed one-time codes and the server command's reset.

Codes live in email_verification_tokens, marked by registration_digest='password_reset'.
Students sign in through VNU and are never touched here.
"""

import hmac
import re
import secrets
import uuid

from sqlalchemy import text

from app.auth import repository
from app.auth.security import (
    AuthFailure,
    digest,
    email_address,
    generate_temporary_password,
    password_hash,
    validate_password_strength,
)

CODE_SECONDS = 900
_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_CODE_LENGTH = 8
_PURPOSE = 'password_reset'
_RESEND_SECONDS = 60
_HOURLY_LIMIT = 5

_ELIGIBLE = (repository.ADMIN_IDENTIFIER
             + ' AND is_active AND email IS NOT NULL AND email_verified_at IS NOT NULL')


def generate_code() -> str:
    return ''.join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


def format_code(code: str) -> str:
    return code[:4] + '-' + code[4:]


def normalize_code(value) -> str:
    if not isinstance(value, str) or len(value) > 64:
        return ''
    cleaned = re.sub(r'[\s-]+', '', value).upper()
    if len(cleaned) != _CODE_LENGTH or any(ch not in _ALPHABET for ch in cleaned):
        return ''
    return cleaned


def _token_digest(row_id, code: str) -> str:
    return digest(f'{row_id}:{code}', _PURPOSE)


def _eligible_accounts(conn, normalized: str):
    # Locks in id order so two callers cannot deadlock.
    return conn.execute(text('SELECT * FROM accounts WHERE ' + _ELIGIBLE + ' ORDER BY id FOR UPDATE'),
                        {'email': normalized}).mappings().all()


def _void_codes(conn, account_id) -> None:
    conn.execute(text("""UPDATE email_verification_tokens SET used_at=now()
        WHERE account_id=:id AND registration_digest=:purpose AND used_at IS NULL"""),
                 {'id': account_id, 'purpose': _PURPOSE})


def _clear_sign_in_blocks(conn, identifiers) -> None:
    for key in {value.strip().lower() for value in identifiers if value}:
        conn.execute(text("""DELETE FROM auth_login_lockouts
            WHERE action='login' AND key_digest=:key"""), {'key': digest(key, 'lockout')})
        conn.execute(text("""DELETE FROM auth_rate_limits
            WHERE action='login:account' AND key_digest=:key"""), {'key': digest(key, 'rate')})


def _revoke_sessions(conn, account_id) -> None:
    conn.execute(text("""UPDATE auth_sessions SET revoked_at=now()
        WHERE account_id=:id AND revoked_at IS NULL"""), {'id': account_id})


def issue_code(normalized: str) -> dict | None:
    with repository.engine().begin() as conn:
        rows = _eligible_accounts(conn, normalized)
        if len(rows) != 1:
            return None
        account = rows[0]
        conn.execute(text("""DELETE FROM email_verification_tokens
            WHERE account_id=:id AND registration_digest=:purpose
              AND created_at<now()-interval '2 days'"""),
                     {'id': account['id'], 'purpose': _PURPOSE})
        issued = conn.execute(text("""
            SELECT count(*) AS hourly,
                   count(*) FILTER (WHERE created_at>now()-:resend*interval '1 second') AS recent,
                   count(*) FILTER (WHERE used_at IS NULL AND expires_at>now()) AS live
            FROM email_verification_tokens
            WHERE account_id=:id AND registration_digest=:purpose
              AND created_at>now()-interval '1 hour'
        """), {'id': account['id'], 'purpose': _PURPOSE,
               'resend': _RESEND_SECONDS}).mappings().one()
        # Past the hourly limit the owner still gets a code once none is usable, so a stranger
        # who spends the limit cannot lock the owner out.
        if issued['recent'] or (issued['hourly'] >= _HOURLY_LIMIT and issued['live']):
            return None
        row_id, code = str(uuid.uuid4()), generate_code()
        conn.execute(text("""INSERT INTO email_verification_tokens
            (id,account_id,token_digest,registration_digest,expires_at)
            VALUES(:id,:account,:digest,:purpose,now()+:ttl*interval '1 second')"""),
                     {'id': row_id, 'account': account['id'],
                      'digest': _token_digest(row_id, code), 'purpose': _PURPOSE,
                      'ttl': CODE_SECONDS})
        return {'account_id': str(account['id']), 'recipient': account['email'], 'code': code}


def record_delivery(account_id: str, delivered: bool) -> None:
    repository.record_audit_event(
        'password_reset_requested',
        target_id=account_id,
        result='ok' if delivered else 'failed',
        failure_reason=None if delivered else 'smtp_unavailable',
    )


def confirm(normalized: str, code: str, new_password: str, new_hash: str) -> str:
    code = normalize_code(code)
    if not code:
        raise AuthFailure('reset_code_invalid', 400)
    with repository.engine().begin() as conn:
        rows = _eligible_accounts(conn, normalized)
        if len(rows) != 1:
            raise AuthFailure('reset_code_invalid', 400)
        account = rows[0]
        proofs = conn.execute(text("""SELECT id,token_digest FROM email_verification_tokens
            WHERE account_id=:id AND registration_digest=:purpose
              AND used_at IS NULL AND expires_at>now() FOR UPDATE"""),
                              {'id': account['id'], 'purpose': _PURPOSE}).mappings().all()
        matches = [hmac.compare_digest(row['token_digest'], _token_digest(row['id'], code))
                   for row in proofs]
        if not any(matches):
            raise AuthFailure('reset_code_invalid', 400)
        # Raising here rolls back, so the code stays usable for a stronger password.
        validate_password_strength(new_password,
                                   identifiers=(account['email'], account['username']))
        conn.execute(text("""UPDATE accounts SET password_hash=:password,
            must_change_password=false,auth_version=auth_version+1,password_changed_at=now(),
            updated_at=now() WHERE id=:id"""), {'password': new_hash, 'id': account['id']})
        _revoke_sessions(conn, account['id'])
        _void_codes(conn, account['id'])
        _clear_sign_in_blocks(conn, (account['email'], account['username']))
        repository.audit(conn, account['id'], account['id'], 'password_reset_completed')
        return str(account['id'])


def list_admins() -> list[dict]:
    with repository.engine().connect() as conn:
        rows = conn.execute(text("""SELECT id::text AS id,username,email,is_active,
            must_change_password,password_changed_at,created_at
            FROM accounts WHERE role='admin' ORDER BY created_at,id""")).mappings().all()
    return [dict(row) for row in rows]


def server_reset(account_id: str, *, new_email: str | None = None, activate: bool = False,
                 change_password: bool = True) -> dict:
    try:
        account_id = str(uuid.UUID(str(account_id)))
    except ValueError:
        raise AuthFailure('account_not_found', 404) from None
    address = email_address(new_email) if new_email is not None else None

    with repository.engine().begin() as conn:
        # Same lock as create_admin_account, so the email check cannot race it.
        conn.execute(text('SELECT pg_advisory_xact_lock(18107025)'))
        account = conn.execute(text("""SELECT * FROM accounts WHERE id=:id AND role='admin'
            FOR UPDATE"""), {'id': account_id}).mappings().one_or_none()
        if account is None:
            raise AuthFailure('account_not_found', 404)
        if not account['is_active'] and not activate:
            raise AuthFailure('account_disabled', 409)

        email, email_lower = account['email'], account['email_normalized']
        if address is not None:
            email, email_lower = address
            taken = conn.execute(
                text('SELECT id FROM accounts WHERE email_normalized=:email AND id<>:id'),
                {'email': email_lower, 'id': account_id},
            ).scalar_one_or_none()
            if taken is not None:
                raise AuthFailure('email_already_exists', 409)

        temporary, encoded = None, None
        if change_password:
            identifiers = tuple(value for value in (email_lower, account['username']) if value)
            temporary = generate_temporary_password(20, identifiers=identifiers)
            encoded = password_hash(temporary, identifiers=identifiers)

        conn.execute(text("""UPDATE accounts SET
            email=:email,
            email_normalized=:email_normalized,
            email_verified_at=CASE WHEN :verify THEN COALESCE(email_verified_at,now())
                                   ELSE email_verified_at END,
            is_active=is_active OR :activate,
            password_hash=COALESCE(:password,password_hash),
            must_change_password=must_change_password OR :changed,
            auth_version=auth_version+CASE WHEN :changed THEN 1 ELSE 0 END,
            password_changed_at=CASE WHEN :changed THEN now() ELSE password_changed_at END,
            updated_at=now()
            WHERE id=:id"""), {
            'email': email,
            'email_normalized': email_lower,
            'verify': change_password or address is not None,
            'activate': activate,
            'password': encoded,
            'changed': change_password,
            'id': account_id,
        })
        email_changed = email_lower != account['email_normalized']
        if change_password or email_changed:
            _void_codes(conn, account_id)
        if change_password:
            _revoke_sessions(conn, account_id)
            _clear_sign_in_blocks(conn, (account['email_normalized'], email_lower,
                                         account['username']))
        repository.audit(conn, None, account_id, 'password_reset_server')

    return {'username': account['username'], 'email': email, 'temporary_password': temporary}
