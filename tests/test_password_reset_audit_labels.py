"""Every password-reset audit event is listed for the administrator and has a label."""

import re
from pathlib import Path

from app.audit import repository

ADMIN_JS = Path(__file__).resolve().parents[1] / "app" / "static" / "admin.js"


def test_password_reset_events_are_listed_and_labelled():
    known = {a for a in repository._ADMIN_SECURITY_EVENTS if a.startswith("password_reset")}
    unknown = {a for a in repository._ADMIN_LOGIN_FAILURES if a.startswith("password_reset")}
    assert known == {
        "password_reset_requested", "password_reset_completed", "password_reset_server",
    }
    assert unknown == {"password_reset_failed"}

    script = ADMIN_JS.read_text(encoding="utf-8")
    for action in known | unknown:
        assert re.search(rf"'auth\.{action}': \['[^']+', '[^']+'\]", script), action
