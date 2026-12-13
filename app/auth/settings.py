"""Explicit local/production auth and mail configuration; secrets never appear in repr."""

import ipaddress
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TRUSTED_PROXY_CIDRS = (
    '127.0.0.1/32',
    '::1/128',
    '10.0.0.0/8',
    '172.16.0.0/12',
    '192.168.0.0/16',
)


@dataclass(frozen=True, repr=False)
class AuthSettings:
    environment: str
    secret: str
    base_url: str
    allowed_origins: tuple[str, ...]
    mail_backend: str
    mail_host: str
    mail_port: int
    mail_user: str
    mail_password: str
    mail_security: str
    mail_from: str
    idle_seconds: int = 7200
    absolute_seconds: int = 43200
    verification_seconds: int = 1800
    cookie_samesite: str = 'lax'
    trusted_proxy_cidrs: tuple[str, ...] = DEFAULT_TRUSTED_PROXY_CIDRS
    trust_cf_connecting_ip: bool = True
    login_rate_limit: int = 8
    vnu_login_rate_limit: int = 8
    totp_encryption_key: str = ''
    totp_issuer: str = 'So hoc tap HUS'
    totp_challenge_seconds: int = 300
    turnstile_site_key: str = ''
    turnstile_secret_key: str = ''
    turnstile_verify_url: str = 'https://challenges.cloudflare.com/turnstile/v0/siteverify'
    lockout_threshold: int = 5
    lockout_seconds: int = 900
    admin_login_alerts: bool = True

    @property
    def turnstile_enabled(self) -> bool:
        return bool(self.turnstile_site_key and self.turnstile_secret_key)


def _parse_bool_env(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {'1', 'true', 'yes', 'on'}:
        return True
    if value in {'0', 'false', 'no', 'off'}:
        return False
    raise RuntimeError(f'Invalid boolean auth setting: {raw!r}')


def _parse_positive_int(
    raw: str | None, default: int, *, name: str, minimum: int = 1, maximum: int = 1000
) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        parsed = int(raw.strip())
    except ValueError:
        raise RuntimeError(f'{name} must be an integer') from None
    if not minimum <= parsed <= maximum:
        raise RuntimeError(f'{name} must be between {minimum} and {maximum}')
    return parsed


def _parse_trusted_proxies(env: dict[str, str | None]) -> tuple[str, ...]:
    if 'AUTH_TRUSTED_PROXIES' not in env or env['AUTH_TRUSTED_PROXIES'] is None:
        return DEFAULT_TRUSTED_PROXY_CIDRS
    raw = env['AUTH_TRUSTED_PROXIES'].strip()
    if not raw:
        return ()
    cidrs: list[str] = []
    for item in raw.split(','):
        entry = item.strip()
        if not entry:
            continue
        try:
            cidrs.append(str(ipaddress.ip_network(entry, strict=False)))
        except ValueError:
            raise RuntimeError(f'Invalid AUTH_TRUSTED_PROXIES entry: {entry!r}') from None
    return tuple(dict.fromkeys(cidrs))


@lru_cache
def settings():
    env = {**dotenv_values(ROOT / '.env.auth'), **os.environ}
    environment = env.get('APP_ENV', 'local')
    if environment not in {'local', 'test', 'production'}:
        raise RuntimeError('APP_ENV must be local, test or production')
    secret = env.get('AUTH_TOKEN_PEPPER', '')
    if len(secret) < 32:
        raise RuntimeError('Auth configuration requires a server secret')
    base = env.get('PUBLIC_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
    url = urlsplit(base)
    if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.query or url.fragment or url.path:
        raise RuntimeError('Invalid public application origin')
    backend = env.get('EMAIL_BACKEND', 'smtp')
    security = env.get('SMTP_SECURITY', 'none')
    if security not in {'none', 'starttls', 'tls'} or backend not in {'smtp', 'fake'}:
        raise RuntimeError('Invalid mail configuration')
    if environment == 'production' and (url.scheme != 'https' or security == 'none' or backend != 'smtp'):
        raise RuntimeError('Production requires HTTPS and secure SMTP')
    default_origins = (
        base
        if environment == 'production'
        else f'{base},http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173'
    )
    raw_origins = [item.strip() for item in env.get('AUTH_ALLOWED_ORIGINS', default_origins).split(',') if item.strip()]
    extra_cors = [item.strip() for item in env.get('CORS_ALLOWED_ORIGINS', '').split(',') if item.strip()]
    origins = tuple(dict.fromkeys([*raw_origins, *extra_cors]))
    if not origins:
        raise RuntimeError('Invalid allowed application origin')
    for origin in origins:
        allowed = urlsplit(origin)
        if (allowed.scheme not in {'http', 'https'} or not allowed.netloc or allowed.username
                or allowed.path or allowed.query or allowed.fragment
                or (environment == 'production' and allowed.scheme != 'https')):
            raise RuntimeError('Invalid allowed application origin')
    cookie_samesite = env.get('AUTH_COOKIE_SAMESITE', 'lax').strip().lower()
    if cookie_samesite not in {'lax', 'strict', 'none'}:
        raise RuntimeError('AUTH_COOKIE_SAMESITE must be lax, strict, or none')
    if cookie_samesite == 'none' and url.scheme != 'https':
        raise RuntimeError('AUTH_COOKIE_SAMESITE=none requires HTTPS PUBLIC_BASE_URL')
    trusted_proxy_cidrs = _parse_trusted_proxies(env)
    trust_cf_connecting_ip = _parse_bool_env(env.get('AUTH_TRUST_CF_CONNECTING_IP'), True)
    login_rate_limit = _parse_positive_int(env.get('AUTH_LOGIN_RATE_LIMIT'), 8, name='AUTH_LOGIN_RATE_LIMIT')
    vnu_login_rate_limit = _parse_positive_int(
        env.get('AUTH_VNU_LOGIN_RATE_LIMIT'), 8, name='AUTH_VNU_LOGIN_RATE_LIMIT'
    )
    totp_encryption_key = (env.get('AUTH_TOTP_ENCRYPTION_KEY') or '').strip()
    if totp_encryption_key and len(totp_encryption_key) < 32:
        raise RuntimeError('AUTH_TOTP_ENCRYPTION_KEY must be at least 32 characters when set')
    totp_issuer = (env.get('AUTH_TOTP_ISSUER') or 'So hoc tap HUS').strip() or 'So hoc tap HUS'
    turnstile_site_key = (env.get('CLOUDFLARE_TURNSTILE_SITE_KEY') or '').strip()
    turnstile_secret_key = (env.get('CLOUDFLARE_TURNSTILE_SECRET_KEY') or '').strip()
    if bool(turnstile_site_key) != bool(turnstile_secret_key):
        raise RuntimeError(
            'Both CLOUDFLARE_TURNSTILE_SITE_KEY and CLOUDFLARE_TURNSTILE_SECRET_KEY must be set together'
        )
    turnstile_verify_url = (
        (env.get('CLOUDFLARE_TURNSTILE_VERIFY_URL') or '').strip()
        or 'https://challenges.cloudflare.com/turnstile/v0/siteverify'
    )
    verify_parts = urlsplit(turnstile_verify_url)
    if verify_parts.scheme not in {'http', 'https'} or not verify_parts.netloc or (
        environment == 'production' and verify_parts.scheme != 'https'
    ):
        raise RuntimeError('Invalid CLOUDFLARE_TURNSTILE_VERIFY_URL')
    lockout_threshold = _parse_positive_int(
        env.get('AUTH_LOCKOUT_THRESHOLD'), 5, name='AUTH_LOCKOUT_THRESHOLD', minimum=3, maximum=50
    )
    lockout_seconds = _parse_positive_int(
        env.get('AUTH_LOCKOUT_SECONDS'), 900, name='AUTH_LOCKOUT_SECONDS', minimum=30, maximum=86400
    )
    admin_login_alerts = _parse_bool_env(env.get('AUTH_ADMIN_LOGIN_ALERTS'), True)
    return AuthSettings(environment, secret, base,
                        origins,
                        backend, env.get('SMTP_HOST', '127.0.0.1'), int(env.get('SMTP_PORT', '1025')),
                        env.get('SMTP_USERNAME', ''), env.get('SMTP_PASSWORD', ''), security,
                        env.get('MAIL_FROM', 'So hoc tap <noreply@sohoctap.test>'),
                        cookie_samesite=cookie_samesite,
                        trusted_proxy_cidrs=trusted_proxy_cidrs,
                        trust_cf_connecting_ip=trust_cf_connecting_ip,
                        login_rate_limit=login_rate_limit,
                        vnu_login_rate_limit=vnu_login_rate_limit,
                        totp_encryption_key=totp_encryption_key,
                        totp_issuer=totp_issuer,
                        turnstile_site_key=turnstile_site_key,
                        turnstile_secret_key=turnstile_secret_key,
                        turnstile_verify_url=turnstile_verify_url,
                        lockout_threshold=lockout_threshold,
                        lockout_seconds=lockout_seconds,
                        admin_login_alerts=admin_login_alerts)
