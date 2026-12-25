"""Password and purpose-separated random-token primitives."""

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import struct
import time
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from email_validator import EmailNotValidError, validate_email

from app.auth.settings import settings

hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY = hasher.hash(secrets.token_urlsafe(32))


class AuthFailure(Exception):
    def __init__(self, code, status=400, *, retry_after=None):
        self.code, self.status, self.retry_after = code, status, retry_after
        super().__init__(code)


def lockout_backoff_seconds(
    consecutive_failures: int, *, threshold: int = 5, max_lockout: int = 900
) -> int:
    """Compute progressive backoff delay (seconds) and temporary lockout at threshold."""
    if consecutive_failures < 3:
        return 0
    if consecutive_failures >= threshold:
        return max_lockout
    return min(max_lockout, 5 * (3 ** (consecutive_failures - 3)))


def email_address(value):
    if not isinstance(value, str) or len(value) > 254:
        raise AuthFailure('invalid_email')
    try:
        parsed = validate_email(value.strip(), check_deliverability=False,
                                test_environment=settings().environment in {'test', 'local'})
        return parsed.normalized, parsed.normalized.lower()
    except EmailNotValidError:
        raise AuthFailure('invalid_email') from None


MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
MIN_PASSPHRASE_LENGTH = 16

COMMON_PASSWORDS = frozenset({
    'passwordpassword',
    'password1234',
    'password12345',
    'password123456',
    'password@123',
    'password@1234',
    'p@ssw0rd1234',
    '123456789012',
    '123456789012345',
    'qwertyuiopas',
    'qwertyuiopasdfgh',
    'admin1234567',
    'admin@123456',
    'administrator',
    'administrator1',
    'administrator123',
    'letmein12345',
    'welcome12345',
    'iloveyou1234',
    'sohoctap1234',
    'husvnu123456',
})

_SEQUENTIAL_RUNS = (
    '01234567890123456789',
    'abcdefghijklmnopqrstuvwxyz',
    'qwertyuiopasdfghjklzxcvbnm',
)


def _is_repeated_pattern(text: str) -> bool:
    length = len(text)
    for size in range(1, length // 2 + 1):
        if length % size == 0 and text[:size] * (length // size) == text:
            return True
    return False


def validate_password_strength(value, *, identifiers=()):
    """Enforce admin password policy (>= 12 chars, complexity/passphrase, denylist, identifier check)."""
    if not isinstance(value, str) or not (MIN_PASSWORD_LENGTH <= len(value) <= MAX_PASSWORD_LENGTH):
        raise AuthFailure('weak_password')
    if len(value.strip()) < MIN_PASSWORD_LENGTH:
        raise AuthFailure('weak_password')

    lowered = value.lower()
    if lowered in COMMON_PASSWORDS or _is_repeated_pattern(lowered):
        raise AuthFailure('weak_password')
    if any(lowered in run or lowered in run[::-1] for run in _SEQUENTIAL_RUNS):
        raise AuthFailure('weak_password')
    if len(set(value)) < 6:
        raise AuthFailure('weak_password')

    classes = sum((
        any(ch.islower() for ch in value),
        any(ch.isupper() for ch in value),
        any(ch.isdigit() for ch in value),
        any(not ch.isalnum() for ch in value),
    ))
    if len(value) < MIN_PASSPHRASE_LENGTH:
        if classes < 3:
            raise AuthFailure('weak_password')
    elif classes < 2 or len(set(lowered)) < 8:
        raise AuthFailure('weak_password')

    for raw_ident in identifiers or ():
        if not isinstance(raw_ident, str):
            continue
        ident = raw_ident.strip().lower()
        if not ident:
            continue
        candidates = [ident]
        if '@' in ident:
            candidates.append(ident.split('@', 1)[0])
        if any(len(cand) >= 3 and cand in lowered for cand in candidates):
            raise AuthFailure('weak_password')


def password_hash(value, *, identifiers=()):
    validate_password_strength(value, identifiers=identifiers)
    return hasher.hash(value)


_ADMIN_USERNAME_RE = re.compile(r'^[A-Za-z0-9._-]{3,64}$')
_TEMP_PWD_UPPER = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
_TEMP_PWD_LOWER = 'abcdefghijkmnopqrstuvwxyz'
_TEMP_PWD_DIGITS = '23456789'
_TEMP_PWD_SYMBOLS = '!@#$%^&*-_'
_TEMP_PWD_ALL = _TEMP_PWD_UPPER + _TEMP_PWD_LOWER + _TEMP_PWD_DIGITS + _TEMP_PWD_SYMBOLS


def validate_admin_username(value: str) -> str:
    """Validate an optional administrator login username.

    Sign-in sends an administrator username to the local password check and never to VNU, so a
    username made of digits could lock out the student who has that number.
    """
    if not isinstance(value, str):
        raise AuthFailure('invalid_username', 400)
    cleaned = value.strip()
    lowered = cleaned.lower()
    if (not _ADMIN_USERNAME_RE.fullmatch(cleaned)
            or not any(ch.isalpha() for ch in cleaned)
            or lowered.startswith(('vnu:', 'local:'))):
        raise AuthFailure('invalid_username', 400)
    return cleaned


def generate_temporary_password(length: int = 20, *, identifiers=()) -> str:
    """Generate a cryptographically random temporary admin password (>= 16 chars) meeting VĐ3."""
    target_len = max(16, int(length))
    rng = secrets.SystemRandom()
    for _ in range(20):
        chars = [
            *(secrets.choice(_TEMP_PWD_UPPER) for _ in range(2)),
            *(secrets.choice(_TEMP_PWD_LOWER) for _ in range(2)),
            *(secrets.choice(_TEMP_PWD_DIGITS) for _ in range(2)),
            *(secrets.choice(_TEMP_PWD_SYMBOLS) for _ in range(2)),
            *(secrets.choice(_TEMP_PWD_ALL) for _ in range(target_len - 8)),
        ]
        rng.shuffle(chars)
        candidate = ''.join(chars)
        try:
            validate_password_strength(candidate, identifiers=identifiers)
            return candidate
        except AuthFailure:
            continue
    raise RuntimeError('Failed to generate compliant temporary password')


def password_matches(encoded, value):
    try:
        return hasher.verify(encoded or DUMMY, value)
    except (VerificationError, InvalidHashError, TypeError):
        return False


def digest(value, purpose='session'):
    return hmac.new(settings().secret.encode(), (purpose + ':' + value).encode(), hashlib.sha256).hexdigest()


def token():
    return secrets.token_urlsafe(32)


def csrf(value):
    return digest(value, 'csrf')


TOTP_PERIOD = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1
BACKUP_CODE_COUNT = 10
_BACKUP_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def generate_totp_secret() -> str:
    """Generate a 160-bit RFC 4226/6238 Base32 secret (unpadded)."""
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def _decode_totp_secret(secret: str) -> bytes:
    cleaned = ''.join(ch for ch in secret.strip().upper() if ch not in {' ', '-'})
    if not cleaned:
        raise AuthFailure('totp_invalid_state', 500)
    pad = (-len(cleaned)) % 8
    try:
        return base64.b32decode(cleaned + '=' * pad, casefold=True)
    except ValueError:
        raise AuthFailure('totp_invalid_state', 500) from None


def totp_code(secret: str, *, for_time: float | None = None, step: int | None = None) -> str:
    """Compute a 6-digit RFC 6238 TOTP code (HMAC-SHA1, 30-second period)."""
    counter = step if step is not None else int((time.time() if for_time is None else for_time) // TOTP_PERIOD)
    key = _decode_totp_secret(secret)
    msg = struct.pack('>Q', counter)
    mac = hmac.new(key, msg, hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    binary = (
        ((mac[offset] & 0x7F) << 24)
        | (mac[offset + 1] << 16)
        | (mac[offset + 2] << 8)
        | mac[offset + 3]
    )
    return str(binary % (10 ** TOTP_DIGITS)).zfill(TOTP_DIGITS)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    for_time: float | None = None,
    window: int = TOTP_WINDOW,
    last_used_step: int | None = None,
) -> int | None:
    """Verify a 6-digit TOTP code with drift window and anti-replay step check.

    Returns the matched 30s time-step integer on success, or None if invalid or replayed.
    """
    if not isinstance(code, str):
        return None
    normalized = ''.join(ch for ch in code.strip() if ch not in {' ', '-'})
    if len(normalized) != TOTP_DIGITS or not normalized.isdigit() or not normalized.isascii():
        return None
    current_step = int((time.time() if for_time is None else for_time) // TOTP_PERIOD)
    matched: int | None = None
    for delta in range(-window, window + 1):
        candidate_step = current_step + delta
        if candidate_step < 0:
            continue
        expected = totp_code(secret, step=candidate_step)
        if hmac.compare_digest(normalized, expected) and matched is None:
            matched = candidate_step
    if matched is None:
        return None
    if last_used_step is not None and matched <= last_used_step:
        return None
    return matched


def totp_provisioning_uri(secret: str, account_name: str, *, issuer: str | None = None) -> str:
    """Build standard otpauth://totp URI compatible with Google/Microsoft Authenticator."""
    resolved_issuer = (issuer or settings().totp_issuer).strip() or 'So hoc tap HUS'
    label = f'{quote(resolved_issuer, safe="")}:{quote(account_name.strip(), safe="")}'
    return (
        f'otpauth://totp/{label}'
        f'?secret={secret}&issuer={quote(resolved_issuer, safe="")}'
        f'&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}'
    )


def _totp_aes_key() -> bytes:
    config = settings()
    material = config.totp_encryption_key or config.secret
    return hmac.new(material.encode('utf-8'), b'totp-secret-aes256gcm-v1', hashlib.sha256).digest()


def encrypt_totp_secret(secret: str, *, account_id: str) -> str:
    """Encrypt a Base32 TOTP secret with AES-256-GCM bound to account_id via AAD."""
    nonce = secrets.token_bytes(12)
    aad = f'totp:{account_id}'.encode()
    ciphertext = AESGCM(_totp_aes_key()).encrypt(nonce, secret.encode('utf-8'), aad)
    return 'v1:' + base64.urlsafe_b64encode(nonce + ciphertext).decode('ascii')


def decrypt_totp_secret(encoded: str, *, account_id: str) -> str:
    """Decrypt and authenticate an AES-256-GCM TOTP secret bound to account_id."""
    if not isinstance(encoded, str) or not encoded.startswith('v1:'):
        raise AuthFailure('totp_invalid_state', 500)
    try:
        raw = base64.urlsafe_b64decode(encoded[3:].encode('ascii'))
        if len(raw) <= 28:
            raise ValueError('ciphertext too short')
        nonce, ciphertext = raw[:12], raw[12:]
        aad = f'totp:{account_id}'.encode()
        return AESGCM(_totp_aes_key()).decrypt(nonce, ciphertext, aad).decode('utf-8')
    except (ValueError, InvalidTag, UnicodeError):
        raise AuthFailure('totp_invalid_state', 500) from None


def generate_backup_codes(count: int = BACKUP_CODE_COUNT) -> list[str]:
    """Generate one-time recovery codes in readable XXXX-XXXX format."""
    codes: list[str] = []
    seen: set[str] = set()
    while len(codes) < count:
        raw = ''.join(secrets.choice(_BACKUP_ALPHABET) for _ in range(8))
        if raw in seen:
            continue
        seen.add(raw)
        codes.append(f'{raw[:4]}-{raw[4:]}')
    return codes


def normalize_backup_code(code: str) -> str | None:
    if not isinstance(code, str):
        return None
    cleaned = ''.join(ch for ch in code.strip().upper() if ch not in {' ', '-'})
    if len(cleaned) != 8 or not cleaned.isalnum() or not cleaned.isascii():
        return None
    return cleaned


def backup_code_digest(code: str, *, account_id: str) -> str | None:
    normalized = normalize_backup_code(code)
    if normalized is None:
        return None
    return digest(f'{account_id}:{normalized}', 'backup_code')


_SAFE_REASON_RE = re.compile(r'[^a-z0-9_:-]+')


def sanitize_client_ip(raw: str | None) -> str | None:
    """Normalize a resolved client IP (or bounded test peer) for audit storage."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.startswith('[') and text.endswith(']'):
        text = text[1:-1].strip()
    if not text or text.lower() == 'unknown':
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        cleaned = ''.join(ch for ch in text if 32 < ord(ch) < 127)[:64]
        return cleaned or None


def audit_ip_digest(client_ip: str | None) -> str | None:
    normalized = sanitize_client_ip(client_ip)
    if normalized is None:
        return None
    return digest(normalized, 'audit_ip')


def sanitize_user_agent(raw: str | None, *, max_length: int = 256) -> str | None:
    """Strip control characters, collapse whitespace, and bound User-Agent length."""
    if not isinstance(raw, str):
        return None
    cleaned = ''.join(' ' if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in raw)
    collapsed = ' '.join(cleaned.split())
    if not collapsed:
        return None
    return collapsed[:max_length]


def sanitize_failure_reason(raw: str | None, *, max_length: int = 64) -> str | None:
    """Normalize a short machine-readable auth failure code without leaking secrets."""
    if not isinstance(raw, str):
        return None
    cleaned = _SAFE_REASON_RE.sub('_', raw.strip().lower()).strip('_')
    if not cleaned:
        return None
    return cleaned[:max_length]


def summarize_user_agent(raw: str | None) -> str:
    """Produce a concise human-readable 'Browser · OS' label from a User-Agent string."""
    ua = sanitize_user_agent(raw)
    if not ua:
        return 'Unknown device'
    lower = ua.lower()
    if 'edg/' in lower or 'edge/' in lower:
        browser = 'Edge'
    elif 'opr/' in lower or 'opera' in lower:
        browser = 'Opera'
    elif 'firefox/' in lower or 'fxios/' in lower:
        browser = 'Firefox'
    elif 'chrome/' in lower or 'crios/' in lower:
        browser = 'Chrome'
    elif 'safari/' in lower:
        browser = 'Safari'
    else:
        browser = ua.split(' ', 1)[0][:32]

    if 'iphone' in lower or 'ipad' in lower or 'ios' in lower:
        os_name = 'iOS'
    elif 'android' in lower:
        os_name = 'Android'
    elif 'windows' in lower:
        os_name = 'Windows'
    elif 'mac os x' in lower or 'macintosh' in lower:
        os_name = 'macOS'
    elif 'linux' in lower:
        os_name = 'Linux'
    else:
        os_name = ''
    return f'{browser} · {os_name}' if os_name else browser
