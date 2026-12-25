"""Offline tests of the administrator recovery command; no database, no mail."""

import sys

import pytest
from sqlalchemy.exc import OperationalError

from app.auth.security import AuthFailure
from database.tools import reset_admin_password as cli

TEMPORARY = "Synthetic-Temp-Value-42"


def admin(username="admin", email="admin@sohoctap.test", **extra):
    return {
        "id": f"id-{username}",
        "username": username,
        "email": email,
        "is_active": True,
        "must_change_password": False,
        "password_changed_at": None,
        "created_at": "2026-01-01",
        **extra,
    }


@pytest.fixture
def server(monkeypatch):
    state = {"admins": [admin()], "calls": [], "failure": None, "mail": True, "tty": True}

    def reset(account_id, *, new_email=None, activate=False, change_password=True):
        state["calls"].append((account_id, new_email, activate, change_password))
        if state["failure"]:
            raise AuthFailure(state["failure"], 409)
        return {
            "username": "admin",
            "email": new_email or "admin@sohoctap.test",
            "temporary_password": TEMPORARY if change_password else None,
        }

    monkeypatch.setattr("app.auth.password_reset.list_admins", lambda: state["admins"])
    monkeypatch.setattr("app.auth.password_reset.server_reset", reset)
    monkeypatch.setattr("app.auth.mail.mail_ready", lambda: state["mail"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": "yes")
    return state


@pytest.fixture
def run(server, capsys, monkeypatch):
    def call(*argv):
        monkeypatch.setattr(sys.stdout, "isatty", lambda: server["tty"], raising=False)
        code = cli.main(list(argv))
        output = capsys.readouterr()
        return code, output.out + output.err

    return call


def test_single_admin_gets_temporary_password_printed_once(server, run):
    code, output = run()

    assert code == 0
    assert server["calls"] == [("id-admin", None, False, True)]
    assert output.count(TEMPORARY) == 1
    assert "mọi thiết bị" in output
    assert "bắt buộc đổi" in output


def test_status_changes_nothing(server, run):
    server["mail"] = False
    server["tty"] = False

    code, output = run("--status")

    assert code == 0
    assert server["calls"] == []
    assert "admin@sohoctap.test" in output
    assert "CHƯA cấu hình" in output


def test_no_admin(server, run):
    server["admins"] = []

    code, output = run()

    assert code == 1
    assert server["calls"] == []
    assert "Chưa có tài khoản quản trị" in output


def test_several_admins_need_account(server, run):
    server["admins"] = [admin(), admin("second", "second@sohoctap.test")]

    code, output = run()

    assert code == 1
    assert server["calls"] == []
    assert "--account" in output and "second@sohoctap.test" in output


@pytest.mark.parametrize("name", ["SECOND", "Second@sohoctap.test"])
def test_account_matches_username_or_email(server, run, name):
    server["admins"] = [admin(), admin("second", "second@sohoctap.test")]

    code, _ = run("--account", name)

    assert code == 0
    assert server["calls"][0][0] == "id-second"


def test_unknown_account(server, run):
    code, output = run("--account", "nobody")

    assert code == 1
    assert server["calls"] == []
    assert "Không tìm thấy" in output


@pytest.mark.parametrize("answer", ["", "no", "y", EOFError, KeyboardInterrupt])
def test_anything_but_yes_cancels(server, run, monkeypatch, answer):
    def reply(_prompt=""):
        if isinstance(answer, str):
            return answer
        raise answer

    monkeypatch.setattr("builtins.input", reply)

    code, output = run()

    assert code == 1
    assert server["calls"] == []
    assert "Đã hủy" in output


def test_yes_flag_skips_the_question(server, run, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": pytest.fail("asked"))

    code, _ = run("--yes")

    assert code == 0 and len(server["calls"]) == 1


def test_refuses_before_changing_when_output_is_not_a_terminal(server, run):
    server["tty"] = False

    code, output = run("--yes")

    assert code == 1
    assert server["calls"] == []
    assert TEMPORARY not in output
    assert "--print-anyway" in output


def test_print_anyway_allows_a_pipe(server, run):
    server["tty"] = False

    code, output = run("--yes", "--print-anyway")

    assert code == 0 and TEMPORARY in output


def test_email_only_keeps_the_password(server, run):
    server["tty"] = False

    code, output = run("--email", "owner@sohoctap.test", "--email-only", "--yes")

    assert code == 0
    assert server["calls"] == [("id-admin", "owner@sohoctap.test", False, False)]
    assert TEMPORARY not in output
    assert "Giữ nguyên mật khẩu" in output


def test_email_and_activate_are_passed_on(server, run):
    code, output = run("--email", "owner@sohoctap.test", "--activate")

    assert code == 0
    assert server["calls"] == [("id-admin", "owner@sohoctap.test", True, True)]
    assert "Email mới: owner@sohoctap.test" in output


def test_email_only_requires_email(server, run):
    with pytest.raises(SystemExit) as stopped:
        run("--email-only")

    assert stopped.value.code == 2
    assert server["calls"] == []


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("account_not_found", "Không tìm thấy"),
        ("account_disabled", "--activate"),
        ("email_already_exists", "tài khoản khác"),
        ("invalid_email", "không hợp lệ"),
        ("something_new", "something_new"),
    ],
)
def test_failures_are_plain_sentences(server, run, failure, expected):
    server["failure"] = failure

    code, output = run()

    assert code == 1
    assert expected in output
    assert "Traceback" not in output and TEMPORARY not in output


def test_database_problem_is_a_short_message(monkeypatch, capsys):
    def broken():
        raise OperationalError("SELECT private", {}, Exception("synthetic connection detail"))

    monkeypatch.setattr(cli.password_reset, "list_admins", broken)
    assert cli.main(["--status"]) == 1
    shown = capsys.readouterr().err
    assert "cơ sở dữ liệu (OperationalError)" in shown
    assert "SELECT" not in shown and "synthetic connection detail" not in shown
