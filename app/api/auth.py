"""Local administrator authentication and shared app-session lifecycle."""

import asyncio
import hmac
import ipaddress
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

from app.auth import mail, repository
from app.auth.dependencies import COOKIE, call, optional_account, require_account
from app.auth.security import csrf, digest, password_hash
from app.auth.settings import settings
from app.auth.turnstile import verify_turnstile
from app.integrations.daotao import runtime

router = APIRouter()
hash_slots = asyncio.Semaphore(4)


async def body(request, allowed, required):
    import json
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 4096:
            raise HTTPException(413, 'invalid_auth_request')
    try:
        value = json.loads(raw)
        if (not isinstance(value, dict) or set(value) - set(allowed) or not set(required) <= set(value)
                or any(not isinstance(v, str) for v in value.values())):
            raise ValueError
        return value
    except (ValueError, UnicodeError):
        raise HTTPException(400, 'invalid_auth_request') from None


async def encode(value, *, identifiers=()):
    async with hash_slots:
        return await call(password_hash, value, identifiers=identifiers)


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.startswith('[') and text.endswith(']'):
        text = text[1:-1].strip()
    if not text:
        return None
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def _is_trusted_proxy(
    peer_ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    cidrs: tuple[str, ...],
) -> bool:
    for cidr in cidrs:
        try:
            if peer_ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def resolve_client_ip(request: Request) -> str:
    """Resolve real client IP safely, trusting forwarding headers only from trusted proxies."""
    peer_raw = request.client.host if request.client and request.client.host else ''
    peer_ip = _parse_ip(peer_raw)
    if peer_ip is None:
        return peer_raw.strip() or 'unknown'

    config = settings()
    if not _is_trusted_proxy(peer_ip, config.trusted_proxy_cidrs):
        return str(peer_ip)

    if config.trust_cf_connecting_ip:
        cf_ip = _parse_ip(request.headers.get('cf-connecting-ip'))
        if cf_ip is not None:
            return str(cf_ip)

    xff = request.headers.get('x-forwarded-for', '')
    if xff:
        hops = [ip for part in xff.split(',') if (ip := _parse_ip(part)) is not None]
        if hops:
            for hop in reversed(hops):
                if not _is_trusted_proxy(hop, config.trusted_proxy_cidrs):
                    return str(hop)
            return str(hops[0])

    return str(peer_ip)


async def throttle(request, action, normalized='', limit=None, window=900):
    if limit is None:
        config = settings()
        if action == 'login':
            limit = config.login_rate_limit
        elif action == 'vnu_login':
            limit = config.vnu_login_rate_limit
        else:
            limit = 10
    ip = getattr(getattr(request, 'state', None), 'client_ip', None) or resolve_client_ip(request)
    await call(repository.rate, action + ':ip', ip, limit * 3, window)
    if normalized:
        await call(repository.rate, action + ':account', normalized, limit, window)


def set_session(response, raw):
    config = settings()
    samesite = getattr(config, 'cookie_samesite', 'lax')
    secure = config.base_url.startswith('https:') or samesite == 'none'
    response.set_cookie(COOKIE, raw, httponly=True, secure=secure,
                        samesite=samesite, max_age=config.absolute_seconds, path='/')
    response.delete_cookie('study_portal_session')


def revoke_connections(session_id=None, account_id=None):
    for value in list(runtime.sessions.values()):
        if ((session_id is not None and value.app_session_id == session_id)
                or (account_id is not None and value.account_id == account_id)):
            runtime.revoke(value)


@router.post('/auth/register')
@router.post('/auth/email/resend')
@router.post('/auth/email/verify')
async def retired_email_auth():
    raise HTTPException(410, 'use_vnu_login')


async def _audit_failure_safely(request: Request, action: str, reason: str, *, target_id=None) -> None:
    try:
        client_ip = getattr(getattr(request, 'state', None), 'client_ip', None) or resolve_client_ip(request)
        await call(
            repository.record_audit_event,
            action,
            target_id=target_id,
            result='failed',
            failure_reason=reason,
            client_ip=client_ip,
            user_agent=request.headers.get('user-agent'),
        )
    except Exception:
        pass


async def _send_login_alert_safely(alert: dict | None) -> None:
    if not alert or not alert.get('recipient'):
        return
    try:
        await asyncio.to_thread(
            mail.send_admin_login_alert,
            alert['recipient'],
            client_ip=alert.get('client_ip'),
            device_label=alert.get('device_label') or 'Unknown device',
            user_agent=alert.get('user_agent'),
            login_time_utc=alert.get('login_time_utc') or '',
            reason=alert.get('reason') or 'new_ip_and_device',
        )
    except Exception:
        pass


def _alert_after_response(response: JSONResponse, alert: dict | None) -> None:
    """Send the alert once the response has gone out, so slow SMTP never delays sign-in."""
    if alert:
        response.background = BackgroundTask(_send_login_alert_safely, alert)


@router.get('/auth/config')
async def auth_config():
    config = settings()
    return {
        'turnstile_enabled': config.turnstile_enabled,
        'turnstile_site_key': config.turnstile_site_key if config.turnstile_enabled else None,
    }


@router.post('/auth/login')
async def login(request: Request):
    value = await body(request, {'email', 'username', 'password', 'turnstile_token'}, {'password'})
    if ('email' in value) == ('username' in value):
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    normalized = repository.normalize_identifier(value.get('username', value.get('email', '')))
    if not 1 <= len(normalized) <= 254:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    if not 1 <= len(value['password']) <= 128:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    return await sign_in_admin(request, value, normalized)


async def sign_in_admin(request, value, normalized, *, extra=None):
    """Complete the local administrator path. Clears the submitted secrets in every case."""
    extra = extra or {}
    turnstile_token = value.get('turnstile_token')
    try:
        try:
            await throttle(request, 'login', normalized)
            await call(repository.check_lockout, 'login', normalized)
            client_ip = getattr(getattr(request, 'state', None), 'client_ip', None) or resolve_client_ip(request)
            await verify_turnstile(turnstile_token, remote_ip=client_ip)
            async with hash_slots:
                result = await call(repository.begin_login, normalized, value['password'])
        except HTTPException as exc:
            reason = str(exc.detail) if exc.detail else f'http_{exc.status_code}'
            if exc.status_code == 401 and exc.detail == 'invalid_login':
                await call(repository.record_auth_failure, 'login', normalized)
            await _audit_failure_safely(request, 'login_failed', reason)
            raise
    finally:
        value.clear()
    await call(repository.clear_auth_failures, 'login', normalized)
    if result.get('requires_2fa'):
        return JSONResponse({
            'authenticated': False,
            'requires_2fa': True,
            'challenge_token': result['challenge_token'],
            'expires_in': result['expires_in'],
            **extra,
        })
    previous = await call(repository.revoke_token, request.cookies.get(COOKIE, ''))
    for session_id in previous:
        revoke_connections(session_id=session_id)
    response = JSONResponse({'authenticated': True, **extra})
    set_session(response, result['session_token'])
    _alert_after_response(response, result.get('login_alert'))
    return response


@router.post('/auth/login/2fa')
async def login_2fa(request: Request):
    value = await body(request, {'challenge_token', 'code'}, {'challenge_token', 'code'})
    challenge_token = value['challenge_token'].strip()
    code = value['code'].strip()
    if not 20 <= len(challenge_token) <= 256 or not 1 <= len(code) <= 32:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    challenge_key = digest(challenge_token, 'challenge_rate')
    try:
        try:
            await throttle(request, 'login_2fa', challenge_key)
            await call(repository.check_lockout, 'login_2fa', challenge_key)
            result = await call(repository.complete_login_2fa, challenge_token, code)
        except HTTPException as exc:
            reason = str(exc.detail) if exc.detail else f'http_{exc.status_code}'
            if exc.status_code == 401 and exc.detail == 'invalid_2fa_code':
                await call(repository.record_auth_failure, 'login_2fa', challenge_key)
            await _audit_failure_safely(request, 'login_2fa_failed', reason)
            raise
    finally:
        value.clear()
    await call(repository.clear_auth_failures, 'login_2fa', challenge_key)
    previous = await call(repository.revoke_token, request.cookies.get(COOKIE, ''))
    for session_id in previous:
        revoke_connections(session_id=session_id)
    response = JSONResponse({
        'authenticated': True,
        'method': result['method'],
        'backup_codes_remaining': result['backup_codes_remaining'],
    })
    set_session(response, result['session_token'])
    _alert_after_response(response, result.get('login_alert'))
    return response


@router.get('/auth/session')
async def session_status(request: Request):
    principal = await optional_account(request)
    if not principal:
        return {'authenticated': False}
    return {'authenticated': True, 'account': principal, 'csrf_token': csrf(request.cookies[COOKIE])}


@router.get('/auth/me')
async def me(request: Request):
    return await require_account(request, allow_password_change=True)


@router.post('/auth/logout')
async def logout(request: Request):
    principal = await optional_account(request)
    if principal:
        await require_account(request, allow_password_change=True)
    elif request.cookies.get(COOKIE) and not hmac.compare_digest(
            request.headers.get('x-csrf-token', ''), csrf(request.cookies[COOKIE])):
        raise HTTPException(403, 'csrf_rejected')
    session_ids = await call(repository.revoke_token, request.cookies.get(COOKIE, ''))
    for session_id in session_ids:
        revoke_connections(session_id=session_id)
    await asyncio.gather(*(job['task'] for job in runtime.jobs.values()
                           if job['state'] == 'saving' and job['session'].app_session_id in session_ids),
                         return_exceptions=True)
    config = settings()
    samesite = getattr(config, 'cookie_samesite', 'lax')
    secure = config.base_url.startswith('https:') or samesite == 'none'
    response = JSONResponse({'logged_out': True})
    response.delete_cookie(COOKIE, path='/', samesite=samesite, secure=secure)
    response.delete_cookie('study_portal_session', path='/')
    return response


@router.post('/me/password')
async def change_password(request: Request):
    principal = await require_account(request, allow_password_change=True)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'use_vnu_password')
    value = await body(request, {'current_password', 'new_password'}, {'current_password', 'new_password'})
    await throttle(request, 'password', principal['account_id'])
    encoded = await encode(
        value['new_password'],
        identifiers=(principal.get('email') or '', principal.get('username') or ''),
    )
    raw = await call(repository.change_password, principal, value['current_password'], encoded)
    value.clear()
    revoke_connections(account_id=principal['account_id'])
    response = JSONResponse({'changed': True})
    set_session(response, raw)
    return response


@router.get('/me/sessions')
async def list_my_sessions(request: Request):
    principal = await require_account(request)
    return await call(repository.list_sessions, principal)


@router.post('/me/sessions/revoke-others')
async def revoke_my_other_sessions(request: Request):
    principal = await require_account(request)
    result = await call(repository.revoke_other_sessions, principal)
    for session_id in result['revoked_session_ids']:
        revoke_connections(session_id=session_id)
    return {'revoked_count': result['revoked_count']}


@router.delete('/me/sessions/{session_id}')
async def revoke_my_session(request: Request, session_id: str):
    principal = await require_account(request)
    try:
        uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(400, 'invalid_auth_request') from None
    result = await call(repository.revoke_session, principal, session_id)
    revoke_connections(session_id=result['session_id'])
    response = JSONResponse({'revoked': True, 'session_id': result['session_id'], 'is_current': result['is_current']})
    if result['is_current']:
        config = settings()
        samesite = getattr(config, 'cookie_samesite', 'lax')
        secure = config.base_url.startswith('https:') or samesite == 'none'
        response.delete_cookie(COOKIE, path='/', samesite=samesite, secure=secure)
        response.delete_cookie('study_portal_session', path='/')
    return response


@router.get('/me/2fa/status')
async def totp_status(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    return await call(repository.totp_status, principal)


@router.post('/me/2fa/setup')
async def totp_setup(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    value = await body(request, {'current_password'}, {'current_password'})
    if not 1 <= len(value['current_password']) <= 128:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    await throttle(request, 'totp_manage', principal['account_id'])
    try:
        async with hash_slots:
            return await call(repository.start_totp_setup, principal, value['current_password'])
    finally:
        value.clear()


@router.post('/me/2fa/confirm')
async def totp_confirm(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    value = await body(request, {'code'}, {'code'})
    code = value['code'].strip()
    if not 1 <= len(code) <= 32:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    await throttle(request, 'totp_manage', principal['account_id'])
    try:
        return await call(repository.confirm_totp_setup, principal, code)
    finally:
        value.clear()


@router.post('/me/2fa/backup-codes/regenerate')
async def totp_regenerate_backup_codes(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    value = await body(request, {'current_password', 'code'}, {'current_password', 'code'})
    code = value['code'].strip()
    if not 1 <= len(value['current_password']) <= 128 or not 1 <= len(code) <= 32:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    await throttle(request, 'totp_manage', principal['account_id'])
    try:
        async with hash_slots:
            return await call(
                repository.regenerate_backup_codes,
                principal,
                value['current_password'],
                code,
            )
    finally:
        value.clear()


@router.post('/me/2fa/disable')
async def totp_disable(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    value = await body(request, {'current_password', 'code'}, {'current_password', 'code'})
    code = value['code'].strip()
    if not 1 <= len(value['current_password']) <= 128 or not 1 <= len(code) <= 32:
        value.clear()
        raise HTTPException(400, 'invalid_auth_request')
    await throttle(request, 'totp_manage', principal['account_id'])
    try:
        async with hash_slots:
            return await call(
                repository.disable_totp,
                principal,
                value['current_password'],
                code,
            )
    finally:
        value.clear()


@router.get('/admin/users')
async def users(request: Request, page: int = 1, q: str = ''):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    if not 1 <= page <= 100000 or len(q) > 100:
        raise HTTPException(400, 'invalid_auth_request')
    return await call(repository.list_users, principal, page, q)


@router.post('/admin/users/admin')
async def create_admin_user(request: Request):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    value = await body(request, {'email', 'display_name', 'username'}, {'email', 'display_name'})
    await throttle(request, 'create_admin', principal['account_id'])
    try:
        async with hash_slots:
            result = await call(
                repository.create_admin_account,
                principal,
                value['email'],
                value['display_name'],
                value.get('username'),
            )
    finally:
        value.clear()
    return JSONResponse(result, status_code=201)


@router.get('/admin/users/{account_id}')
async def user_detail(request: Request, account_id: str):
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    try:
        uuid.UUID(account_id)
    except ValueError:
        raise HTTPException(400, 'invalid_auth_request') from None
    return await call(repository.account_detail, principal, account_id)


@router.patch('/admin/users/{account_id}')
async def update_user(request: Request, account_id: str):
    import json
    import uuid
    principal = await require_account(request)
    if principal['role'] != 'admin':
        raise HTTPException(403, 'forbidden')
    try:
        uuid.UUID(account_id)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 1024:
                raise ValueError
        changes = json.loads(raw)
        if (not isinstance(changes, dict) or not changes or set(changes) - {'role', 'is_active'}
                or ('role' in changes and changes['role'] not in {'student', 'admin'})
                or ('is_active' in changes and not isinstance(changes['is_active'], bool))):
            raise ValueError
    except (ValueError, TypeError, UnicodeError):
        raise HTTPException(400, 'invalid_auth_request') from None
    await call(repository.update_user, principal, account_id, changes)
    revoke_connections(account_id=account_id)
    return {'updated': True}
