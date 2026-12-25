"""Bounded SMTP delivery. Mail errors never activate pending accounts."""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from html import escape
from urllib.parse import quote

from app.auth.settings import settings

logger = logging.getLogger(__name__)


def _is_placeholder_host(host: str) -> bool:
    """True for an empty host or the reserved `.invalid` TLD (RFC 2606), which never resolves."""
    name = host.strip().rstrip('.').lower()
    return not name or name == 'invalid' or name.endswith('.invalid')


def mail_ready() -> bool:
    config = settings()
    return config.mail_backend == 'fake' or not _is_placeholder_host(config.mail_host)


def _deliver(message: EmailMessage, *, stage: str = 'delivery') -> bool:
    """True when the message was handed to SMTP, or the backend is fake."""
    config = settings()
    if config.mail_backend == 'fake':
        return True
    if _is_placeholder_host(config.mail_host):
        logger.warning('Auth mail stage=%s code=smtp_not_configured', stage)
        return False
    try:
        client = smtplib.SMTP_SSL if config.mail_security == 'tls' else smtplib.SMTP
        kwargs = {'context': ssl.create_default_context()} if config.mail_security == 'tls' else {}
        with client(config.mail_host, config.mail_port, timeout=10, **kwargs) as smtp:
            if config.mail_security == 'starttls':
                smtp.starttls(context=ssl.create_default_context())
            if config.mail_user:
                smtp.login(config.mail_user, config.mail_password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.warning('Auth mail stage=%s code=smtp_unavailable', stage)
        return False
    return True


def send_verification(recipient, value):
    config = settings()
    if config.mail_backend == 'fake':
        return
    message = EmailMessage()
    message['From'], message['To'] = config.mail_from, recipient
    message['Subject'] = 'Xác thực email Sổ học tập / Verify your email'
    link = config.base_url + '/#verify-email=' + quote(value, safe='')
    message.set_content('Xác thực email Sổ học tập trong 30 phút. Mở liên kết và xác nhận:\n\n'
                        + link + '\n\nNếu không đăng ký, bạn có thể bỏ qua thư này. '
                        'Không chia sẻ liên kết. / Verify your email within 30 minutes. '
                        'Ignore this message if you did not register.')
    message.add_alternative('<h1>Xác thực email Sổ học tập</h1><p>Liên kết hết hạn sau 30 phút.</p>'
                            '<p><a href="' + escape(link, quote=True) + '">Xác thực email / Verify email</a></p>'
                            '<p>Nếu không đăng ký, hãy bỏ qua thư này. Không chia sẻ liên kết.</p>', subtype='html')
    _deliver(message, stage='verification')


_ALERT_REASON_LABELS = {
    'new_ip': ('Địa chỉ IP mới', 'New IP address'),
    'new_device': ('Thiết bị/trình duyệt mới', 'New device/browser'),
    'new_ip_and_device': ('Địa chỉ IP và thiết bị mới', 'New IP address and device'),
}


def build_admin_login_alert_message(
    recipient: str,
    *,
    client_ip: str | None,
    device_label: str,
    user_agent: str | None,
    login_time_utc: str,
    reason: str = 'new_ip_and_device',
    mail_from: str | None = None,
    base_url: str | None = None,
) -> EmailMessage:
    config = settings()
    sender = mail_from or config.mail_from
    origin = (base_url or config.base_url).rstrip('/')
    sessions_link = origin + '/#admin/users'
    reason_vi, reason_en = _ALERT_REASON_LABELS.get(reason, _ALERT_REASON_LABELS['new_ip_and_device'])
    ip_display = client_ip or 'Không xác định / Unknown'
    ua_display = user_agent or device_label

    message = EmailMessage()
    message['From'], message['To'] = sender, recipient
    message['Subject'] = 'Cảnh báo đăng nhập quản trị mới / New admin sign-in alert'
    message.set_content(
        f'Hệ thống Sổ học tập phát hiện lượt đăng nhập tài khoản quản trị từ {reason_vi.lower()}.\n\n'
        f'- Thời gian (UTC): {login_time_utc}\n'
        f'- Thiết bị: {device_label}\n'
        f'- Địa chỉ IP: {ip_display}\n'
        f'- User-Agent: {ua_display}\n\n'
        f'Nếu đây là bạn, bạn có thể bỏ qua email này.\n'
        f'Nếu KHÔNG phải bạn, hãy truy cập ngay trang quản trị để thu hồi phiên đăng nhập lạ và đổi mật khẩu:\n'
        f'{sessions_link}\n\n'
        f'---\n'
        f'New administrator sign-in detected ({reason_en}).\n'
        f'Time (UTC): {login_time_utc} | Device: {device_label} | IP: {ip_display}\n'
        f'If this was not you, revoke unfamiliar sessions and change your password immediately: {sessions_link}'
    )
    message.add_alternative(
        '<h2>Cảnh báo đăng nhập quản trị mới / New admin sign-in alert</h2>'
        f'<p>Hệ thống phát hiện lượt đăng nhập tài khoản quản trị từ <strong>{escape(reason_vi)}</strong> '
        f'({escape(reason_en)}).</p>'
        '<ul>'
        f'<li><strong>Thời gian (UTC):</strong> {escape(login_time_utc)}</li>'
        f'<li><strong>Thiết bị:</strong> {escape(device_label)}</li>'
        f'<li><strong>Địa chỉ IP:</strong> {escape(ip_display)}</li>'
        f'<li><strong>User-Agent:</strong> {escape(ua_display)}</li>'
        '</ul>'
        '<p>Nếu <strong>không phải bạn</strong>, hãy thu hồi ngay phiên đăng nhập lạ và đổi mật khẩu tại '
        f'<a href="{escape(sessions_link, quote=True)}">Bảng điều khiển quản trị</a>.</p>',
        subtype='html',
    )
    return message


def send_admin_login_alert(
    recipient: str,
    *,
    client_ip: str | None,
    device_label: str,
    user_agent: str | None,
    login_time_utc: str,
    reason: str = 'new_ip_and_device',
) -> None:
    config = settings()
    if not recipient or not config.admin_login_alerts or config.mail_backend == 'fake':
        return
    message = build_admin_login_alert_message(
        recipient,
        client_ip=client_ip,
        device_label=device_label,
        user_agent=user_agent,
        login_time_utc=login_time_utc,
        reason=reason,
    )
    _deliver(message, stage='admin_login_alert')


def build_password_reset_message(
    recipient: str,
    code: str,
    *,
    client_ip: str | None = None,
    device_label: str = '',
    mail_from: str | None = None,
) -> EmailMessage:
    # One line each, so a hostile label cannot fake extra lines of the mail.
    device = ' '.join((device_label or '').split())
    ip = ' '.join((client_ip or '').split())
    details = [(label, value) for label, value in (
        ('Thiết bị yêu cầu / Requesting device', device),
        ('Địa chỉ IP / IP address', ip),
    ) if value]

    message = EmailMessage()
    message['From'], message['To'] = mail_from or settings().mail_from, recipient
    message['Subject'] = 'Mã đặt lại mật khẩu quản trị / Administrator password reset code'
    message.set_content(
        'Có yêu cầu đặt lại mật khẩu tài khoản quản trị Sổ học tập. Mã của bạn:\n\n'
        f'{code}\n\n'
        'Mã có hiệu lực trong 15 phút và chỉ dùng được một lần.\n'
        + ''.join(f'- {label}: {value}\n' for label, value in details)
        + '\nNếu bạn không yêu cầu, hãy bỏ qua thư này: không có mã thì không có gì thay đổi. '
        'Không chia sẻ mã cho bất kỳ ai.\n\n'
        '---\n'
        'A password reset was requested for the Sổ học tập administrator account. '
        'The code above lasts 15 minutes and works once.\n'
        'If you did not ask for it, ignore this mail: nothing changes without the code. '
        'Do not share the code with anybody.'
    )
    message.add_alternative(
        '<h2>Mã đặt lại mật khẩu quản trị / Administrator password reset code</h2>'
        '<p>Có yêu cầu đặt lại mật khẩu tài khoản quản trị Sổ học tập. Mã của bạn / Your code:</p>'
        f'<p style="font-size:24px;letter-spacing:2px"><strong>{escape(code)}</strong></p>'
        '<p>Mã có hiệu lực trong 15 phút và chỉ dùng được một lần.<br>'
        'The code lasts 15 minutes and works once.</p>'
        + ('<ul>' + ''.join(
            f'<li><strong>{escape(label)}:</strong> {escape(value)}</li>' for label, value in details
        ) + '</ul>' if details else '')
        + '<p>Nếu bạn không yêu cầu, hãy bỏ qua thư này: không có mã thì không có gì thay đổi. '
        'Không chia sẻ mã cho bất kỳ ai.<br>'
        'If you did not ask for it, ignore this mail: nothing changes without the code. '
        'Do not share the code with anybody.</p>',
        subtype='html',
    )
    return message


def send_password_reset(
    recipient: str,
    code: str,
    *,
    client_ip: str | None = None,
    device_label: str = '',
) -> bool:
    message = build_password_reset_message(
        recipient, code, client_ip=client_ip, device_label=device_label
    )
    return _deliver(message, stage='password_reset')
