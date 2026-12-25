"""Transactional system identity. Provider cookies never enter this repository."""

import uuid
from contextvars import ContextVar, Token
from datetime import datetime, timezone

from sqlalchemy import text

from app.auth.qr import qr_svg_data_url
from app.auth.security import (
    AuthFailure,
    audit_ip_digest,
    backup_code_digest,
    decrypt_totp_secret,
    digest,
    email_address,
    encrypt_totp_secret,
    generate_backup_codes,
    generate_temporary_password,
    generate_totp_secret,
    lockout_backoff_seconds,
    password_hash,
    password_matches,
    sanitize_client_ip,
    sanitize_failure_reason,
    sanitize_user_agent,
    summarize_user_agent,
    token,
    totp_provisioning_uri,
    validate_admin_username,
    verify_totp_code,
)
from app.auth.settings import settings
from app.integrations.daotao.store import engine

PRINCIPAL = """
    SELECT a.id::text AS account_id,a.email,a.username,a.display_name,a.role,
           CASE WHEN a.role='admin' THEN a.must_change_password ELSE false END AS must_change_password,
           CASE WHEN a.role='admin' THEN a.totp_enabled ELSE false END AS totp_enabled,
           a.vnu_subject,s.auth_method,a.auth_version,s.id::text AS session_id,
           EXTRACT(EPOCH FROM LEAST(s.idle_expires_at,s.absolute_expires_at)-now())::integer AS expires_in
    FROM auth_sessions s JOIN accounts a ON a.id=s.account_id
    WHERE s.id=:session_id AND s.revoked_at IS NULL AND s.idle_expires_at>now()
      AND s.absolute_expires_at>now() AND s.auth_version=a.auth_version
      AND a.is_active AND (
        (a.role='admin' AND s.auth_method='local' AND a.email_verified_at IS NOT NULL)
        OR (a.role='student' AND s.auth_method='vnu' AND a.vnu_subject IS NOT NULL))
"""


_audit_ctx: ContextVar[tuple[str | None, str | None]] = ContextVar(
    'auth_audit_context', default=(None, None)
)


def set_audit_context(client_ip: str | None, user_agent: str | None) -> Token:
    return _audit_ctx.set((client_ip, user_agent))


def reset_audit_context(ctx_token: Token) -> None:
    _audit_ctx.reset(ctx_token)


def get_audit_context() -> tuple[str | None, str | None]:
    return _audit_ctx.get()


def audit(
    conn,
    actor,
    target,
    action,
    result='ok',
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
    failure_reason: str | None = None,
):
    ctx_ip, ctx_ua = _audit_ctx.get()
    resolved_ip = sanitize_client_ip(client_ip if client_ip is not None else ctx_ip)
    resolved_digest = audit_ip_digest(resolved_ip) if resolved_ip else None
    resolved_ua = sanitize_user_agent(user_agent if user_agent is not None else ctx_ua)
    resolved_reason = sanitize_failure_reason(failure_reason)
    conn.execute(text("""INSERT INTO auth_audit_events
        (actor_id,target_id,action,result,client_ip,ip_digest,user_agent,failure_reason)
        VALUES(:actor,:target,:action,:result,:client_ip,:ip_digest,:user_agent,:failure_reason)"""),
                 {'actor': actor, 'target': target, 'action': action, 'result': result,
                  'client_ip': resolved_ip, 'ip_digest': resolved_digest,
                  'user_agent': resolved_ua, 'failure_reason': resolved_reason})


def record_audit_event(
    action: str,
    *,
    actor_id=None,
    target_id=None,
    result: str = 'failed',
    failure_reason: str | None = None,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Persist an auth audit event in its own transaction (safe on rejected/failed paths)."""
    with engine().begin() as conn:
        audit(
            conn,
            actor_id,
            target_id,
            action,
            result=result,
            client_ip=client_ip,
            user_agent=user_agent,
            failure_reason=failure_reason,
        )


def rate(action, key, limit, window):
    with engine().begin() as conn:
        count = conn.execute(text("""
            INSERT INTO auth_rate_limits(action,key_digest,window_start,attempts)
            VALUES(:action,:key,to_timestamp(floor(extract(epoch from now())/:window)*:window),1)
            ON CONFLICT(action,key_digest,window_start) DO UPDATE
            SET attempts=auth_rate_limits.attempts+1 RETURNING attempts
        """), {'action': action, 'key': digest(key, 'rate'), 'window': window}).scalar_one()
        conn.execute(text("DELETE FROM auth_rate_limits WHERE window_start<now()-interval '2 days'"))
    if count > limit:
        raise AuthFailure('rate_limited', 429)


def check_lockout(action: str, key: str) -> None:
    if not key:
        return
    with engine().connect() as conn:
        remaining = conn.execute(text("""
            SELECT CEIL(EXTRACT(EPOCH FROM (locked_until - now())))::integer
            FROM auth_login_lockouts
            WHERE action=:action AND key_digest=:key AND locked_until > now()
        """), {'action': action, 'key': digest(key, 'lockout')}).scalar_one_or_none()
    if remaining is not None and remaining > 0:
        raise AuthFailure('account_locked', 429, retry_after=int(remaining))


def record_auth_failure(action: str, key: str) -> dict:
    if not key:
        return {'consecutive_failures': 0, 'retry_after': 0}
    cfg = settings()
    key_hash = digest(key, 'lockout')
    with engine().begin() as conn:
        failures = conn.execute(text("""
            INSERT INTO auth_login_lockouts(action,key_digest,consecutive_failures,locked_until,last_failed_at)
            VALUES(:action,:key,1,NULL,now())
            ON CONFLICT(action,key_digest) DO UPDATE
            SET consecutive_failures = CASE
                    WHEN auth_login_lockouts.last_failed_at < now() - interval '30 minutes' THEN 1
                    ELSE auth_login_lockouts.consecutive_failures + 1
                END,
                last_failed_at = now()
            RETURNING consecutive_failures
        """), {'action': action, 'key': key_hash}).scalar_one()
        delay = lockout_backoff_seconds(
            int(failures),
            threshold=cfg.lockout_threshold,
            max_lockout=cfg.lockout_seconds,
        )
        if delay > 0:
            conn.execute(text("""
                UPDATE auth_login_lockouts
                SET locked_until = now() + :delay * interval '1 second'
                WHERE action=:action AND key_digest=:key
            """), {'action': action, 'key': key_hash, 'delay': delay})
        else:
            conn.execute(text("""
                UPDATE auth_login_lockouts
                SET locked_until = NULL
                WHERE action=:action AND key_digest=:key
            """), {'action': action, 'key': key_hash})
        conn.execute(text("DELETE FROM auth_login_lockouts WHERE last_failed_at < now() - interval '2 days'"))
    return {'consecutive_failures': int(failures), 'retry_after': int(delay)}


def clear_auth_failures(action: str, key: str) -> None:
    if not key:
        return
    with engine().begin() as conn:
        conn.execute(text("""
            DELETE FROM auth_login_lockouts WHERE action=:action AND key_digest=:key
        """), {'action': action, 'key': digest(key, 'lockout')})


def current(conn, session_id, *, allow_password_change=False, lock=False):
    if lock:
        # All writers lock the account before its session rows, including logout.
        conn.execute(text('SELECT a.id FROM accounts a JOIN auth_sessions s ON s.account_id=a.id '
                          'WHERE s.id=:session_id FOR UPDATE OF a'), {'session_id': session_id})
    row = conn.execute(text(PRINCIPAL + (' FOR UPDATE OF s' if lock else '')),
                       {'session_id': session_id}).mappings().one_or_none()
    if row is None:
        raise AuthFailure('session_expired', 401)
    result = dict(row)
    if result['must_change_password'] and not allow_password_change:
        raise AuthFailure('password_change_required', 403)
    return result


def session_from_token(raw):
    if not raw or len(raw) > 256:
        return None
    with engine().begin() as conn:
        session_id = conn.execute(text('SELECT id FROM auth_sessions WHERE token_digest=:digest'),
                                  {'digest': digest(raw)}).scalar_one_or_none()
        if session_id is None:
            return None
        try:
            current(conn, str(session_id), allow_password_change=True)
        except AuthFailure:
            return None
        conn.execute(text("""UPDATE auth_sessions SET last_seen_at=now(),
            idle_expires_at=LEAST(absolute_expires_at,now()+:idle*interval '1 second')
            WHERE id=:id"""), {'id': session_id, 'idle': settings().idle_seconds})
        return current(conn, str(session_id), allow_password_change=True)


def _create_session(conn, account, family_id=None, *, method='local'):
    raw, session_id = token(), str(uuid.uuid4())
    ctx_ip, ctx_ua = _audit_ctx.get()
    resolved_ip = sanitize_client_ip(ctx_ip)
    resolved_digest = audit_ip_digest(resolved_ip) if resolved_ip else None
    resolved_ua = sanitize_user_agent(ctx_ua)
    conn.execute(text("""INSERT INTO auth_sessions
        (id,account_id,token_digest,auth_version,family_id,auth_method,
         idle_expires_at,absolute_expires_at,client_ip,ip_digest,user_agent)
        VALUES(:id,:account,:digest,:version,:family,:method,
               now()+:idle*interval '1 second',now()+:absolute*interval '1 second',
               :client_ip,:ip_digest,:user_agent)"""),
                 {'id': session_id, 'account': account['id'], 'digest': digest(raw),
                  'version': account['auth_version'], 'family': family_id or session_id, 'idle': settings().idle_seconds,
                  'absolute': settings().absolute_seconds, 'method': method,
                  'client_ip': resolved_ip, 'ip_digest': resolved_digest, 'user_agent': resolved_ua})
    return raw


def list_sessions(principal) -> dict:
    with engine().connect() as conn:
        actor = current(conn, principal['session_id'])
        rows = conn.execute(text("""
            SELECT id::text AS session_id, auth_method, created_at, last_seen_at,
                   idle_expires_at, absolute_expires_at, client_ip, user_agent
            FROM auth_sessions
            WHERE account_id=:account_id AND revoked_at IS NULL
              AND idle_expires_at > now() AND absolute_expires_at > now()
              AND auth_version=:auth_version
            ORDER BY (id::text = :current_id) DESC, last_seen_at DESC, created_at DESC
        """), {
            'account_id': actor['account_id'],
            'auth_version': actor['auth_version'],
            'current_id': actor['session_id'],
        }).mappings().all()
    sessions = []
    for row in rows:
        sid = row['session_id']
        sessions.append({
            'session_id': sid,
            'auth_method': row['auth_method'],
            'created_at': row['created_at'].isoformat() if row['created_at'] else None,
            'last_seen_at': row['last_seen_at'].isoformat() if row['last_seen_at'] else None,
            'idle_expires_at': row['idle_expires_at'].isoformat() if row['idle_expires_at'] else None,
            'absolute_expires_at': row['absolute_expires_at'].isoformat() if row['absolute_expires_at'] else None,
            'client_ip': row['client_ip'],
            'user_agent': row['user_agent'],
            'device_label': summarize_user_agent(row['user_agent']),
            'is_current': sid == actor['session_id'],
        })
    return {'sessions': sessions, 'current_session_id': actor['session_id']}


def revoke_session(principal, session_id: str) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        revoked = conn.execute(text("""
            UPDATE auth_sessions SET revoked_at=COALESCE(revoked_at, now())
            WHERE id=:target AND account_id=:account_id AND revoked_at IS NULL
            RETURNING id::text
        """), {'target': session_id, 'account_id': actor['account_id']}).scalar_one_or_none()
        if revoked is None:
            raise AuthFailure('session_not_found', 404)
        audit(conn, actor['account_id'], actor['account_id'], 'revoke_session')
        return {
            'revoked': True,
            'session_id': str(revoked),
            'is_current': str(revoked) == actor['session_id'],
        }


def revoke_other_sessions(principal) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        revoked = conn.execute(text("""
            UPDATE auth_sessions SET revoked_at=COALESCE(revoked_at, now())
            WHERE account_id=:account_id AND id<>:current_id AND revoked_at IS NULL
            RETURNING id::text
        """), {'account_id': actor['account_id'], 'current_id': actor['session_id']}).scalars().all()
        ids = [str(value) for value in revoked]
        if ids:
            audit(conn, actor['account_id'], actor['account_id'], 'revoke_other_sessions')
        return {'revoked_session_ids': ids, 'revoked_count': len(ids)}


def _detect_admin_login_anomaly(conn, account) -> dict | None:
    """Detect whether this successful admin login comes from a new IP or new device vs last 90 days."""
    recipient = account.get('email')
    if not recipient or not settings().admin_login_alerts:
        return None
    ctx_ip, ctx_ua = _audit_ctx.get()
    resolved_ip = sanitize_client_ip(ctx_ip)
    current_digest = audit_ip_digest(resolved_ip) if resolved_ip else None
    resolved_ua = sanitize_user_agent(ctx_ua)
    current_device = summarize_user_agent(resolved_ua)
    if not current_digest and not resolved_ua:
        return None

    prior_rows = conn.execute(text("""
        SELECT ip_digest, user_agent
        FROM auth_audit_events
        WHERE target_id=:id AND action='login' AND result='ok'
          AND created_at >= now() - interval '90 days'
        ORDER BY created_at DESC LIMIT 20
    """), {'id': account['id']}).mappings().all()
    if not prior_rows:
        return None

    prior_ips = {row['ip_digest'] for row in prior_rows if row['ip_digest']}
    prior_devices = {summarize_user_agent(row['user_agent']) for row in prior_rows if row['user_agent']}
    is_new_ip = bool(current_digest and prior_ips and current_digest not in prior_ips)
    is_new_device = bool(resolved_ua and prior_devices and current_device not in prior_devices)
    if not is_new_ip and not is_new_device:
        return None

    if is_new_ip and is_new_device:
        reason = 'new_ip_and_device'
    elif is_new_ip:
        reason = 'new_ip'
    else:
        reason = 'new_device'
    return {
        'recipient': recipient,
        'client_ip': resolved_ip,
        'device_label': current_device,
        'user_agent': resolved_ua,
        'reason': reason,
        'login_time_utc': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),
    }


def _issue_login_challenge(conn, account):
    raw = token()
    ttl = settings().totp_challenge_seconds
    conn.execute(text("DELETE FROM auth_login_challenges WHERE expires_at < now() - interval '1 day'"))
    conn.execute(text("""INSERT INTO auth_login_challenges
        (id,account_id,token_digest,auth_version,expires_at)
        VALUES(:id,:account,:digest,:version,now()+:ttl*interval '1 second')"""),
                 {'id': str(uuid.uuid4()), 'account': account['id'],
                  'digest': digest(raw, 'login_2fa'), 'version': account['auth_version'], 'ttl': ttl})
    return raw, ttl


ADMIN_IDENTIFIER = "role='admin' AND (email_normalized=:email OR lower(username)=:email)"


def normalize_identifier(value):
    return value.strip().lower()


def is_admin_identifier(normalized):
    """True for any administrator row, active or not, so its password never goes to VNU."""
    with engine().connect() as conn:
        return bool(conn.execute(text('SELECT EXISTS(SELECT 1 FROM accounts WHERE ' + ADMIN_IDENTIFIER + ')'),
                                 {'email': normalized}).scalar_one())


def begin_login(normalized, password):
    with engine().connect() as conn:
        rows = conn.execute(text('SELECT * FROM accounts WHERE ' + ADMIN_IDENTIFIER),
                            {'email': normalized}).mappings().all()
        row = rows[0] if len(rows) == 1 else None
    if not password_matches(row['password_hash'] if row else None, password) or row is None:
        raise AuthFailure('invalid_login', 401)
    with engine().begin() as conn:
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': row['id']}).mappings().one()
        if account['password_hash'] != row['password_hash']:
            raise AuthFailure('invalid_login', 401)
        if account['role'] != 'admin':
            raise AuthFailure('invalid_login', 401)
        if not account['is_active']:
            raise AuthFailure('account_disabled', 403)
        if account['email_verified_at'] is None:
            raise AuthFailure('email_not_verified', 403)
        if account['totp_enabled'] and account['totp_secret_encrypted']:
            challenge_raw, ttl = _issue_login_challenge(conn, account)
            audit(conn, account['id'], account['id'], 'login_2fa_challenge')
            return {'authenticated': False, 'requires_2fa': True,
                    'challenge_token': challenge_raw, 'expires_in': ttl}
        alert = _detect_admin_login_anomaly(conn, account)
        raw = _create_session(conn, account)
        audit(conn, account['id'], account['id'], 'login')
        if alert is not None:
            audit(conn, account['id'], account['id'], 'admin_login_alert')
        return {'authenticated': True, 'requires_2fa': False, 'session_token': raw, 'login_alert': alert}


def login(normalized, password):
    result = begin_login(normalized, password)
    if result.get('requires_2fa'):
        raise AuthFailure('totp_required', 403)
    return result['session_token']


def _replace_backup_codes(conn, account_id: str) -> list[str]:
    codes = generate_backup_codes()
    conn.execute(text('DELETE FROM admin_backup_codes WHERE account_id=:id'), {'id': account_id})
    for code in codes:
        code_hash = backup_code_digest(code, account_id=account_id)
        conn.execute(text("""INSERT INTO admin_backup_codes(id,account_id,code_digest)
            VALUES(:id,:account,:digest)"""),
                     {'id': str(uuid.uuid4()), 'account': account_id, 'digest': code_hash})
    return codes


def _count_backup_codes(conn, account_id) -> int:
    return conn.execute(text("""SELECT count(*) FROM admin_backup_codes
        WHERE account_id=:id AND used_at IS NULL"""), {'id': account_id}).scalar_one()


def _verify_admin_2fa_factor(conn, account, code: str, *, allow_backup: bool) -> str | None:
    account_id = str(account['id'])
    secret = decrypt_totp_secret(account['totp_secret_encrypted'], account_id=account_id)
    matched_step = verify_totp_code(secret, code, last_used_step=account['totp_last_used_step'])
    if matched_step is not None:
        conn.execute(text("""UPDATE accounts SET totp_last_used_step=:step,updated_at=now()
            WHERE id=:id"""), {'step': matched_step, 'id': account['id']})
        return 'totp'
    if allow_backup:
        code_hash = backup_code_digest(code, account_id=account_id)
        if code_hash is not None:
            consumed = conn.execute(text("""UPDATE admin_backup_codes SET used_at=now()
                WHERE account_id=:id AND code_digest=:digest AND used_at IS NULL
                RETURNING id"""), {'id': account['id'], 'digest': code_hash}).scalar_one_or_none()
            if consumed is not None:
                return 'backup_code'
    return None


def complete_login_2fa(challenge_token: str, code: str) -> dict:
    if not isinstance(challenge_token, str) or not 20 <= len(challenge_token) <= 256:
        raise AuthFailure('invalid_2fa_challenge', 401)
    if not isinstance(code, str) or not 1 <= len(code.strip()) <= 32:
        raise AuthFailure('invalid_2fa_code', 401)
    token_hash = digest(challenge_token, 'login_2fa')
    with engine().begin() as conn:
        # Lock account first to match global lock order.
        account_id = conn.execute(text("""SELECT a.id FROM auth_login_challenges c
            JOIN accounts a ON a.id=c.account_id
            WHERE c.token_digest=:digest FOR UPDATE OF a"""), {'digest': token_hash}).scalar_one_or_none()
        if account_id is None:
            raise AuthFailure('invalid_2fa_challenge', 401)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': account_id}).mappings().one()
        challenge = conn.execute(text("""SELECT * FROM auth_login_challenges
            WHERE token_digest=:digest AND used_at IS NULL AND expires_at>now() FOR UPDATE"""),
                                 {'digest': token_hash}).mappings().one_or_none()
        if challenge is None or challenge['auth_version'] != account['auth_version']:
            raise AuthFailure('invalid_2fa_challenge', 401)
        if account['role'] != 'admin' or not account['is_active'] or account['email_verified_at'] is None:
            raise AuthFailure('invalid_login', 401)
        if not account['totp_enabled'] or not account['totp_secret_encrypted']:
            raise AuthFailure('invalid_2fa_challenge', 401)
        method = _verify_admin_2fa_factor(conn, account, code, allow_backup=True)
        if method is None:
            raise AuthFailure('invalid_2fa_code', 401)
        alert = _detect_admin_login_anomaly(conn, account)
        conn.execute(text('UPDATE auth_login_challenges SET used_at=now() WHERE id=:id'),
                     {'id': challenge['id']})
        raw = _create_session(conn, account)
        audit(conn, account['id'], account['id'], 'login')
        audit(conn, account['id'], account['id'],
              'login_2fa_backup' if method == 'backup_code' else 'login_2fa_totp')
        if alert is not None:
            audit(conn, account['id'], account['id'], 'admin_login_alert')
        remaining = _count_backup_codes(conn, account['id'])
        return {'session_token': raw, 'method': method, 'backup_codes_remaining': remaining, 'login_alert': alert}


def totp_status(principal) -> dict:
    with engine().connect() as conn:
        actor = current(conn, principal['session_id'])
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('forbidden', 403)
        row = conn.execute(text("""SELECT totp_enabled,totp_pending_secret_encrypted IS NOT NULL AS pending_setup,
            totp_enrolled_at FROM accounts WHERE id=:id"""), {'id': actor['account_id']}).mappings().one()
        remaining = _count_backup_codes(conn, actor['account_id']) if row['totp_enabled'] else 0
        return {
            'enabled': bool(row['totp_enabled']),
            'pending_setup': bool(row['pending_setup']),
            'enrolled_at': row['totp_enrolled_at'].isoformat() if row['totp_enrolled_at'] else None,
            'backup_codes_remaining': int(remaining),
        }


def start_totp_setup(principal, current_password: str) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('forbidden', 403)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': actor['account_id']}).mappings().one()
        if not password_matches(account['password_hash'], current_password):
            raise AuthFailure('invalid_login', 401)
        secret = generate_totp_secret()
        encrypted = encrypt_totp_secret(secret, account_id=str(account['id']))
        conn.execute(text("""UPDATE accounts SET totp_pending_secret_encrypted=:secret,updated_at=now()
            WHERE id=:id"""), {'secret': encrypted, 'id': account['id']})
        audit(conn, account['id'], account['id'], 'totp_setup_started')
        account_name = account['email'] or account['username']
        uri = totp_provisioning_uri(secret, account_name)
        return {
            'secret': secret,
            'otpauth_uri': uri,
            'qr_svg_data_url': qr_svg_data_url(uri),
            'issuer': settings().totp_issuer,
            'account_name': account_name,
        }


def confirm_totp_setup(principal, code: str) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('forbidden', 403)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': actor['account_id']}).mappings().one()
        if not account['totp_pending_secret_encrypted']:
            raise AuthFailure('totp_setup_not_started', 400)
        account_id = str(account['id'])
        secret = decrypt_totp_secret(account['totp_pending_secret_encrypted'], account_id=account_id)
        matched_step = verify_totp_code(secret, code)
        if matched_step is None:
            raise AuthFailure('invalid_2fa_code', 400)
        conn.execute(text("""UPDATE accounts
            SET totp_enabled=true,totp_secret_encrypted=totp_pending_secret_encrypted,
                totp_pending_secret_encrypted=NULL,totp_enrolled_at=now(),
                totp_last_used_step=:step,updated_at=now()
            WHERE id=:id"""), {'step': matched_step, 'id': account['id']})
        codes = _replace_backup_codes(conn, account_id)
        audit(conn, account['id'], account['id'], 'totp_enabled')
        return {'enabled': True, 'backup_codes': codes, 'backup_codes_remaining': len(codes)}


def regenerate_backup_codes(principal, current_password: str, code: str) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('forbidden', 403)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': actor['account_id']}).mappings().one()
        if not account['totp_enabled'] or not account['totp_secret_encrypted']:
            raise AuthFailure('totp_not_enabled', 400)
        if not password_matches(account['password_hash'], current_password):
            raise AuthFailure('invalid_login', 401)
        if _verify_admin_2fa_factor(conn, account, code, allow_backup=False) is None:
            raise AuthFailure('invalid_2fa_code', 401)
        codes = _replace_backup_codes(conn, str(account['id']))
        audit(conn, account['id'], account['id'], 'totp_backup_codes_regenerated')
        return {'backup_codes': codes, 'backup_codes_remaining': len(codes)}


def disable_totp(principal, current_password: str, code: str) -> dict:
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('forbidden', 403)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': actor['account_id']}).mappings().one()
        if not account['totp_enabled'] or not account['totp_secret_encrypted']:
            raise AuthFailure('totp_not_enabled', 400)
        if not password_matches(account['password_hash'], current_password):
            raise AuthFailure('invalid_login', 401)
        if _verify_admin_2fa_factor(conn, account, code, allow_backup=True) is None:
            raise AuthFailure('invalid_2fa_code', 401)
        conn.execute(text("""UPDATE accounts
            SET totp_enabled=false,totp_secret_encrypted=NULL,
                totp_pending_secret_encrypted=NULL,totp_enrolled_at=NULL,
                totp_last_used_step=NULL,updated_at=now()
            WHERE id=:id"""), {'id': account['id']})
        conn.execute(text('DELETE FROM admin_backup_codes WHERE account_id=:id'), {'id': account['id']})
        conn.execute(text('UPDATE auth_login_challenges SET used_at=now() WHERE account_id=:id AND used_at IS NULL'),
                     {'id': account['id']})
        audit(conn, account['id'], account['id'], 'totp_disabled')
        return {'enabled': False}


def revoke_token(raw):
    if not raw or len(raw) > 256:
        return []
    with engine().begin() as conn:
        row = conn.execute(text("""SELECT a.id AS account_id,s.family_id FROM auth_sessions s
            JOIN accounts a ON a.id=s.account_id WHERE s.token_digest=:digest FOR UPDATE OF a"""),
                           {'digest': digest(raw)}).mappings().one_or_none()
        if row:
            revoked = conn.execute(text("""UPDATE auth_sessions SET revoked_at=COALESCE(revoked_at,now())
                WHERE family_id=:family RETURNING id"""), {'family': row['family_id']}).scalars().all()
            audit(conn, row['account_id'], row['account_id'], 'logout')
            return [str(value) for value in revoked]
        return []


def _issue_email(conn, account_id, registration_nonce):
    raw = token()
    conn.execute(text("""INSERT INTO email_verification_tokens
        (id,account_id,token_digest,registration_digest,expires_at)
        VALUES(:id,:account,:digest,:registration,now()+:ttl*interval '1 second')"""),
                 {'id': str(uuid.uuid4()), 'account': account_id, 'digest': digest(raw, 'email'),
                  'registration': digest(registration_nonce, 'registration') if registration_nonce else None,
                  'ttl': settings().verification_seconds})
    return raw


def register(email, normalized, display_name, encoded, nonce):
    with engine().begin() as conn:
        account_id = str(uuid.uuid4())
        created = conn.execute(text("""INSERT INTO accounts
            (username,id,email,email_normalized,display_name,password_hash,role,must_change_password)
            VALUES(:username,:id,:email,:normalized,:name,:password,'student',false)
            ON CONFLICT(email_normalized) WHERE email_normalized IS NOT NULL DO NOTHING RETURNING id"""),
                               {'username': 'local:' + account_id, 'id': account_id, 'email': email,
                                'normalized': normalized, 'name': display_name, 'password': encoded}).scalar_one_or_none()
        if created is None:
            return None
        raw = _issue_email(conn, created, nonce)
        audit(conn, None, created, 'register')
        return raw


def resend(normalized, nonce):
    with engine().begin() as conn:
        account = conn.execute(text("""SELECT * FROM accounts WHERE email_normalized=:email
            FOR UPDATE"""), {'email': normalized}).mappings().one_or_none()
        if not account or account['email_verified_at'] or not account['is_active']:
            return None
        prior = conn.execute(text("""SELECT registration_digest,created_at>now()-interval '60 seconds' AS recent
            FROM email_verification_tokens WHERE account_id=:id AND used_at IS NULL AND expires_at>now()
            ORDER BY created_at DESC"""), {'id': account['id']}).mappings().all()
        if len(prior) >= 3 or any(row['recent'] for row in prior):
            return None
        valid_nonce = nonce if nonce and any(row['registration_digest'] == digest(nonce, 'registration') for row in prior) else None
        return account['email'], _issue_email(conn, account['id'], valid_nonce)


def verify_email(raw, nonce, new_hash=None):
    if not isinstance(raw, str) or not 20 <= len(raw) <= 256:
        raise AuthFailure('verification_invalid')
    with engine().begin() as conn:
        account_id = conn.execute(text("""SELECT account_id FROM email_verification_tokens
            WHERE token_digest=:digest"""), {'digest': digest(raw, 'email')}).scalar_one_or_none()
        if not account_id:
            raise AuthFailure('verification_invalid')
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': account_id}).mappings().one()
        proof = conn.execute(text("""SELECT * FROM email_verification_tokens
            WHERE token_digest=:digest AND used_at IS NULL AND expires_at>now() FOR UPDATE"""),
                             {'digest': digest(raw, 'email')}).mappings().one_or_none()
        if not proof or account['email_verified_at'] or not account['is_active']:
            raise AuthFailure('verification_invalid')
        same_browser = nonce and proof['registration_digest'] == digest(nonce, 'registration')
        if not same_browser and not new_hash:
            raise AuthFailure('verification_password_required', 409)
        conn.execute(text("""UPDATE accounts SET email_verified_at=now(),updated_at=now(),
            password_hash=COALESCE(:password,password_hash),must_change_password=false
            WHERE id=:id"""), {'password': new_hash, 'id': account_id})
        conn.execute(text('UPDATE email_verification_tokens SET used_at=now() WHERE account_id=:id'),
                     {'id': account_id})
        audit(conn, account_id, account_id, 'verify_email')


def change_password(principal, old_password, new_hash):
    with engine().begin() as conn:
        actor = current(conn, principal['session_id'], allow_password_change=True, lock=True)
        if actor['role'] != 'admin' or actor['auth_method'] != 'local':
            raise AuthFailure('use_vnu_password', 403)
        account = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                               {'id': principal['account_id']}).mappings().one()
        if not password_matches(account['password_hash'], old_password):
            raise AuthFailure('invalid_login', 401)
        updated = conn.execute(text("""UPDATE accounts SET password_hash=:password,
            must_change_password=false,auth_version=auth_version+1,password_changed_at=now(),updated_at=now()
            WHERE id=:id RETURNING *"""),
                               {'password': new_hash, 'id': account['id']}).mappings().one()
        conn.execute(text('UPDATE auth_sessions SET revoked_at=now() WHERE account_id=:id'),
                     {'id': account['id']})
        conn.execute(text('UPDATE auth_login_challenges SET used_at=now() WHERE account_id=:id AND used_at IS NULL'),
                     {'id': account['id']})
        audit(conn, account['id'], account['id'], 'change_password')
        family = conn.execute(text('SELECT family_id FROM auth_sessions WHERE id=:id'),
                              {'id': principal['session_id']}).scalar_one()
        return _create_session(conn, updated, family)


def portal_link(account_id, conn=None):
    query = text("""SELECT p.id::text AS owner,p.subject,p.generation
        FROM account_portal_links l JOIN portal_users p ON p.id=l.portal_owner_id
        WHERE l.account_id=:id""")
    if conn is not None:
        row = conn.execute(query, {'id': account_id}).mappings().one_or_none()
    else:
        with engine().connect() as connection:
            row = connection.execute(query, {'id': account_id}).mappings().one_or_none()
    return dict(row) if row else None


def list_users(principal, page, query):
    with engine().connect() as conn:
        actor = current(conn, principal['session_id'])
        if actor['role'] != 'admin':
            raise AuthFailure('forbidden', 403)
        where = "(email ILIKE :query OR display_name ILIKE :query OR vnu_subject ILIKE :query OR username ILIKE :query)"
        params = {'query': '%' + query + '%', 'offset': (page - 1) * 25}
        total = conn.execute(text('SELECT count(*) FROM accounts WHERE ' + where), params).scalar_one()
        rows = conn.execute(text(
            "SELECT id::text,username,email,vnu_subject,display_name,role,is_active,email_verified_at,"
            "(email_verified_at IS NOT NULL AND password_hash LIKE '$argon2id$%') AS has_admin_credentials,"
            "created_at,seeded_for_dev FROM accounts WHERE " + where +
            " ORDER BY created_at,id LIMIT 25 OFFSET :offset"
        ), params).mappings().all()
        return {'items': [dict(row) for row in rows], 'total': total, 'page': page, 'page_size': 25}


def create_admin_account(principal, email: str, display_name: str, username: str | None = None) -> dict:
    """Create a dedicated local administrator account with a one-time strong temporary password."""
    normalized_email, email_lower = email_address(email)
    if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 100:
        raise AuthFailure('invalid_display_name', 400)
    clean_name = display_name.strip()
    custom_username = validate_admin_username(username) if (isinstance(username, str) and username.strip()) else None

    account_id = str(uuid.uuid4())
    resolved_username = custom_username or ('local:' + account_id)
    temp_password = generate_temporary_password(20, identifiers=(email_lower, resolved_username))
    encoded = password_hash(temp_password, identifiers=(email_lower, resolved_username))

    with engine().begin() as conn:
        conn.execute(text('SELECT pg_advisory_xact_lock(18107025)'))
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin':
            raise AuthFailure('forbidden', 403)
        existing_email = conn.execute(
            text('SELECT id FROM accounts WHERE email_normalized=:email'),
            {'email': email_lower},
        ).scalar_one_or_none()
        if existing_email is not None:
            raise AuthFailure('email_already_exists', 409)
        if custom_username is not None:
            existing_user = conn.execute(
                text('SELECT id FROM accounts WHERE lower(username)=:username'),
                {'username': custom_username.lower()},
            ).scalar_one_or_none()
            if existing_user is not None:
                raise AuthFailure('username_already_exists', 409)

        row = conn.execute(text("""
            INSERT INTO accounts
                (username,id,email,email_normalized,display_name,password_hash,role,
                 email_verified_at,seeded_for_dev,must_change_password)
            VALUES
                (:username,:id,:email,:email_normalized,:display_name,:password,'admin',
                 now(),false,true)
            RETURNING id::text,username,email,display_name,role,is_active,
                      email_verified_at,created_at,must_change_password
        """), {
            'username': resolved_username,
            'id': account_id,
            'email': normalized_email,
            'email_normalized': email_lower,
            'display_name': clean_name,
            'password': encoded,
        }).mappings().one()

        audit(conn, actor['account_id'], account_id, 'create_admin')
        from app.audit.service import log_admin_action

        log_admin_action(
            conn,
            actor_id=actor['account_id'],
            actor_email=actor.get('email'),
            action='account.create_admin',
            target_type='account',
            target_id=account_id,
            summary=f'Created admin account {normalized_email}',
            details={
                'target_email': normalized_email,
                'username': resolved_username,
                'display_name': clean_name,
                'must_change_password': True,
            },
        )

    return {
        'account': {
            'id': row['id'],
            'username': row['username'],
            'email': row['email'],
            'display_name': row['display_name'],
            'role': row['role'],
            'is_active': bool(row['is_active']),
            'must_change_password': bool(row['must_change_password']),
            'has_admin_credentials': True,
            'created_at': row['created_at'].isoformat() if row['created_at'] else None,
        },
        'temporary_password': temp_password,
    }


def record_activity(account_id: str, kind: str) -> None:
    if kind not in {'advisor', 'recommendation'}:
        raise ValueError('invalid_activity_kind')
    with engine().begin() as conn:
        conn.execute(text("""INSERT INTO account_activity_events(account_id,kind)
            VALUES(:account_id,:kind)"""), {'account_id': account_id, 'kind': kind})


def account_detail(principal, account_id: str) -> dict:
    with engine().connect() as conn:
        actor = current(conn, principal['session_id'])
        if actor['role'] != 'admin':
            raise AuthFailure('forbidden', 403)
        account = conn.execute(text("""SELECT a.id::text,a.email,a.vnu_subject,a.display_name,
            a.role,a.is_active,a.email_verified_at,a.created_at,
            p.profile->>'name' AS profile_name,
            p.profile->>'program' AS profile_program,
            p.profile->>'cohort' AS profile_cohort
            FROM accounts a
            LEFT JOIN account_portal_links l ON l.account_id=a.id
            LEFT JOIN portal_users p ON p.id=l.portal_owner_id
            WHERE a.id=:account_id"""),
            {'account_id': account_id}).mappings().one_or_none()
        if account is None:
            raise AuthFailure('account_not_found', 404)
        login_times = conn.execute(text("""
            SELECT
              (SELECT created_at FROM auth_audit_events
               WHERE target_id=:account_id AND action IN ('login','login_vnu') AND result='ok'
               ORDER BY created_at DESC LIMIT 1) AS last_login_at,
              (SELECT created_at FROM auth_audit_events
               WHERE target_id=:account_id AND action='logout' AND result='ok'
               ORDER BY created_at DESC LIMIT 1) AS last_logout_at
        """), {'account_id': account_id}).mappings().one()
        events = conn.execute(text("""
            SELECT kind,created_at FROM (
                SELECT action AS kind,created_at FROM auth_audit_events
                WHERE target_id=:account_id AND action IN ('login','login_vnu','logout') AND result='ok'
                UNION ALL
                SELECT kind,created_at FROM account_activity_events
                WHERE account_id=:account_id
            ) activity ORDER BY created_at DESC,kind LIMIT 30
        """), {'account_id': account_id}).mappings().all()
        return {'account': {**dict(account), **dict(login_times)},
                'events': [dict(event) for event in events]}


def update_user(principal, target, changes):
    with engine().begin() as conn:
        conn.execute(text('SELECT pg_advisory_xact_lock(18107025)'))
        actor = current(conn, principal['session_id'], lock=True)
        if actor['role'] != 'admin':
            raise AuthFailure('forbidden', 403)
        row = conn.execute(text('SELECT * FROM accounts WHERE id=:id FOR UPDATE'),
                           {'id': target}).mappings().one_or_none()
        if row is None:
            raise AuthFailure('account_not_found', 404)
        role, active = changes.get('role', row['role']), changes.get('is_active', row['is_active'])
        if role == 'admin' and row['role'] != 'admin' and (not row['email_verified_at'] or not row['password_hash'].startswith('$argon2id$')):
            raise AuthFailure('admin_credentials_required', 409)
        if str(row['id']) == actor['account_id'] and (role != 'admin' or not active):
            raise AuthFailure('cannot_disable_self', 409)
        if row['role'] == 'admin' and row['is_active'] and (role != 'admin' or not active):
            admins = conn.execute(text("SELECT count(*) FROM accounts WHERE role='admin' AND is_active AND email_verified_at IS NOT NULL")).scalar_one()
            if admins <= 1:
                raise AuthFailure('last_admin', 409)
        conn.execute(text("""UPDATE accounts SET role=:role,is_active=:active,
            auth_version=auth_version+1,updated_at=now() WHERE id=:id"""),
                     {'role': role, 'active': active, 'id': target})
        conn.execute(text('UPDATE auth_sessions SET revoked_at=now() WHERE account_id=:id'), {'id': target})
        conn.execute(text('UPDATE auth_login_challenges SET used_at=now() WHERE account_id=:id AND used_at IS NULL'),
                     {'id': target})
        audit(conn, actor['account_id'], target, 'update_user')
        from app.audit.service import log_admin_action

        log_admin_action(
            conn,
            actor_id=actor['account_id'],
            actor_email=actor.get('email'),
            action="account.update_user",
            target_type="account",
            target_id=str(target),
            summary=f"Updated account {row.get('email') or target} (role={role}, is_active={active})",
            details={"changes": changes, "target_email": row.get('email')},
        )


def count_accounts() -> int:
    with engine().connect() as conn:
        return conn.execute(text('SELECT count(*) FROM accounts')).scalar_one()
