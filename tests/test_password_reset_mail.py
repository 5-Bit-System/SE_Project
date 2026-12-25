"""Password reset code mail. Offline: smtplib is stubbed and no mail server is contacted."""

import logging
import smtplib
from dataclasses import replace

import pytest

from app.auth import mail
from app.auth.settings import settings

RECIPIENT = 'admin@sohoctap.test'
CODE = 'ABCD-EFGH'


def use_config(monkeypatch, host, backend='smtp'):
    config = replace(settings(), mail_backend=backend, mail_host=host, mail_security='starttls',
                     mail_user='')
    monkeypatch.setattr(mail, 'settings', lambda: config)


class FakeSMTP:
    sent: list = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, **kwargs):
        pass

    def send_message(self, message):
        self.sent.append(message)


def parts(message):
    return (message.get_body(('plain',)).get_content(),
            message.get_body(('html',)).get_content())


def test_code_is_in_both_parts_and_not_in_subject():
    message = mail.build_password_reset_message(
        RECIPIENT, CODE, client_ip='198.51.100.77', device_label='Safari - iOS'
    )
    text, html = parts(message)
    assert message['To'] == RECIPIENT
    assert CODE not in message['Subject'] and 'ABCDEFGH' not in message['Subject']
    assert f'\n{CODE}\n' in text
    for body in (text, html):
        assert CODE in body
        assert '15' in body
        assert '198.51.100.77' in body and 'Safari - iOS' in body
        assert 'http' not in body


def test_device_and_ip_are_omitted_when_not_given():
    for body in parts(mail.build_password_reset_message(RECIPIENT, CODE)):
        assert 'Requesting device' not in body and 'IP address' not in body


def test_hostile_device_label_is_escaped_in_html():
    hostile = '<script>alert("x")</script><a href=//evil.test>'
    _, html = parts(mail.build_password_reset_message(RECIPIENT, CODE, device_label=hostile))
    assert '<script>' not in html and '<a ' not in html
    assert '&lt;script&gt;' in html


@pytest.mark.parametrize('field', ['device_label', 'client_ip'])
def test_line_breaks_cannot_add_headers_or_lines(field):
    message = mail.build_password_reset_message(
        RECIPIENT, CODE, **{field: 'Safari\r\nBcc: other@sohoctap.test\r\n\r\nWXYZ-2345'}
    )
    assert message['Bcc'] is None
    assert sorted(message.keys()) == ['Content-Type', 'From', 'MIME-Version', 'Subject', 'To']
    text, _ = parts(message)
    assert not any(line.startswith(('Bcc:', 'WXYZ-2345')) for line in text.splitlines())


@pytest.mark.parametrize('host', ['smtp.example.invalid', 'invalid', ''])
def test_placeholder_host_returns_false_without_connecting(monkeypatch, caplog, host):
    use_config(monkeypatch, host)
    connections = []
    monkeypatch.setattr(smtplib, 'SMTP', lambda *a, **kw: connections.append(a))
    with caplog.at_level(logging.WARNING, logger=mail.__name__):
        assert mail.send_password_reset(RECIPIENT, CODE) is False
    assert connections == []
    assert [r.getMessage() for r in caplog.records] == [
        'Auth mail stage=password_reset code=smtp_not_configured'
    ]


@pytest.mark.parametrize('error', [
    OSError(f'synthetic outage {RECIPIENT} {CODE}'),
    smtplib.SMTPRecipientsRefused({RECIPIENT: (550, CODE.encode())}),
])
def test_smtp_failure_returns_false_and_logs_no_secret(monkeypatch, caplog, error):
    use_config(monkeypatch, 'smtp.sohoctap.test')

    def failing(*args, **kwargs):
        raise error

    monkeypatch.setattr(smtplib, 'SMTP', failing)
    with caplog.at_level(logging.DEBUG, logger=mail.__name__):
        assert mail.send_password_reset(RECIPIENT, CODE) is False
    assert [r.getMessage() for r in caplog.records] == [
        'Auth mail stage=password_reset code=smtp_unavailable'
    ]
    assert CODE not in caplog.text and RECIPIENT not in caplog.text


def test_success_returns_true(monkeypatch):
    use_config(monkeypatch, 'smtp.sohoctap.test')
    monkeypatch.setattr(FakeSMTP, 'sent', [])
    monkeypatch.setattr(smtplib, 'SMTP', FakeSMTP)
    assert mail.send_password_reset(RECIPIENT, CODE) is True
    assert [message['To'] for message in FakeSMTP.sent] == [RECIPIENT]


def test_fake_backend_returns_true_without_connecting(monkeypatch):
    use_config(monkeypatch, '', backend='fake')
    connections = []
    monkeypatch.setattr(smtplib, 'SMTP', lambda *a, **kw: connections.append(a))
    assert mail.send_password_reset(RECIPIENT, CODE) is True
    assert connections == []


@pytest.mark.parametrize('backend, host, ready', [
    ('fake', '', True),
    ('fake', 'smtp.example.invalid', True),
    ('smtp', '', False),
    ('smtp', 'smtp.example.invalid', False),
    ('smtp', 'smtp.sohoctap.test', True),
    ('smtp', 'smtp.invalid.example.com', True),
])
def test_mail_ready(monkeypatch, backend, host, ready):
    use_config(monkeypatch, host, backend=backend)
    assert mail.mail_ready() is ready
