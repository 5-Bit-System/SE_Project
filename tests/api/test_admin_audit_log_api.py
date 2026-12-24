"""API and integration tests for admin action audit logs."""

import uuid

import pytest

from tests.support.admin_database import admin_test_engine, admin_test_url

pytestmark = pytest.mark.hus_postgres



@pytest.fixture(autouse=True)
def setup_engine(monkeypatch):
    eng = admin_test_engine()
    monkeypatch.setattr("app.api.admin.engine", lambda: eng)


def test_audit_log_access_forbidden_for_non_admin(verified_client, fake_accounts):
    for session in fake_accounts.sessions.values():
        session["role"] = "student"

    resp = verified_client.get("/admin/audit-logs")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "forbidden"


def test_audit_log_lifecycle_and_actions(verified_client, fake_accounts):
    from app.crawler.document_review_service import create_document

    for session in fake_accounts.sessions.values():
        session["role"] = "admin"
        session["account_id"] = "57e9a52b-7365-4fe2-b9ce-1320ef48dc02"

    admin_test_url()
    eng = admin_test_engine()

    # 1. Trigger an administrative action: approve a document
    doc_id = f"doc_audit_{uuid.uuid4().hex[:6]}"
    with eng.begin() as conn:
        create_document(
            conn,
            url=f"https://hus.vnu.edu.vn/doc-{doc_id}",
            title="Audit Test Document",
            markdown_content="# Test Content: Nội dung chi tiết tài liệu phục vụ kiểm toán hệ thống đạt chuẩn",
            doc_id=doc_id,
        )

    approve_resp = verified_client.post(
        f"/admin/crawler/documents/{doc_id}/approve",
        json={"reason": "Phê duyệt kiểm toán"},
    )
    assert approve_resp.status_code == 200

    # 2. Query audit logs
    logs_resp = verified_client.get("/admin/audit-logs?action=document&limit=20")
    assert logs_resp.status_code == 200
    data = logs_resp.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 1

    # Find the approved document action
    item = next((it for it in data["items"] if it["target_id"] == doc_id), None)
    assert item is not None
    assert item["action"] == "document.approve"
    assert item["target_type"] == "document"
    assert "Phê duyệt kiểm toán" in item["summary"]
    assert item["result"] == "ok"

    # 3. Test text search with query parameter
    search_resp = verified_client.get(f"/admin/audit-logs?q={doc_id}")
    assert search_resp.status_code == 200
    search_data = search_resp.json()
    assert search_data["total"] >= 1
    assert any(it["target_id"] == doc_id for it in search_data["items"])

    # 4. Test summary metrics
    metrics_resp = verified_client.get("/admin/audit-logs/metrics")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert "total_events" in metrics
    assert "events_last_24h" in metrics
    assert metrics["total_events"] >= 1


ADMIN_ID = "57e9a52b-7365-4fe2-b9ce-1320ef48dc02"


@pytest.fixture
def security_events(verified_client, fake_accounts):
    """One administrator and one student, each with events in both audit tables."""
    from sqlalchemy import text

    from app.audit.service import log_admin_action

    for session in fake_accounts.sessions.values():
        session["role"] = "admin"
        session["account_id"] = ADMIN_ID
    marker = uuid.uuid4().hex[:10]
    admin, student = str(uuid.uuid4()), str(uuid.uuid4())
    email = f"admin-{marker}@sohoctap.test"
    with admin_test_engine().begin() as conn:
        baseline = verified_client.get("/admin/audit-logs/metrics").json()
        for account, role, address in ((admin, "admin", email),
                                       (student, "student", f"student-{marker}@sohoctap.test")):
            conn.execute(text("""INSERT INTO accounts(id,username,password_hash,role,email)
                VALUES(:id,:name,'hash_test',:role,:email)"""),
                {"id": account, "name": f"{role}-{marker}", "role": role, "email": address})
        events = [
            (admin, admin, "login", "ok"), (admin, admin, "logout", "ok"),
            (admin, admin, "totp_enabled", "ok"), (admin, admin, "revoke_session", "ok"),
            (admin, admin, "admin_login_alert", "ok"),
            (None, None, "login_failed", "failed"), (None, None, "login_2fa_failed", "failed"),
            # Never shown: duplicated, student, or not a security event.
            (admin, student, "update_user", "ok"), (admin, admin, "save_semester_plan", "ok"),
            (student, student, "login", "ok"), (student, student, "logout", "ok"),
            (student, student, "revoke_session", "ok"), (student, student, "login_vnu", "ok"),
            (student, student, "save_semester_plan", "ok"), (None, None, "login_vnu_failed", "failed"),
        ]
        for age, (actor, target, action, result) in enumerate(events):
            conn.execute(text("""INSERT INTO auth_audit_events
                (actor_id,target_id,action,result,client_ip,user_agent,failure_reason,created_at)
                VALUES(:actor,:target,:action,:result,'203.0.113.9','private-agent',:reason,
                       now() + interval '1 hour' - :age * interval '1 minute')"""),
                {"actor": actor, "target": target, "action": action, "result": result, "age": age,
                 "reason": "invalid_login" if result == "failed" else None})
        log_admin_action(conn, actor_id=admin, actor_email=email, action="feedback.update_status",
                         target_type="beta_feedback", target_id="7", summary=f"Synthetic {marker}")
    return {"admin": admin, "student": student, "email": email, "baseline": baseline}


def test_admin_security_events_are_listed_without_student_events(verified_client, security_events):
    response = verified_client.get("/admin/audit-logs", params={"limit": 200})
    assert response.status_code == 200, response.text
    data = response.json()
    newest = data["items"][:7]
    assert [item["action"] for item in newest] == [
        "auth.login", "auth.logout", "auth.totp_enabled", "auth.revoke_session",
        "auth.admin_login_alert", "auth.login_failed", "auth.login_2fa_failed",
    ]
    assert [item["result"] for item in newest] == ["ok"] * 4 + ["warn", "failed", "failed"]
    assert newest[5]["details"] == {"failure_reason": "invalid_login"}
    assert newest[5]["target_id"] == "unknown"
    assert newest[0]["actor_email"] == security_events["email"]
    assert all(item["summary"] and item["ip_address"] is None for item in newest)
    assert set(newest[0]) == set(next(i for i in data["items"] if not i["action"].startswith("auth.")))
    assert security_events["student"] not in response.text
    for hidden in ("student-", "semester_plan", "login_vnu", "auth.update_user",
                   "203.0.113.9", "private-agent"):
        assert hidden not in response.text
    ids = [str(item["id"]) for item in data["items"]]
    assert len(set(ids)) == len(ids)


def test_security_event_filters_totals_pages_and_metrics_agree(verified_client, security_events):
    def fetch(**params):
        response = verified_client.get("/admin/audit-logs", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    mine = {"actor_id": security_events["admin"]}
    everything = fetch(**mine, limit=200)
    assert everything["total"] == len(everything["items"]) == 6
    assert fetch(**mine, action="auth")["total"] == 5
    assert fetch(**mine, action="feedback")["total"] == 1
    assert fetch(**mine, target_type="account")["total"] == 5
    assert fetch(**mine, target_type="beta_feedback")["total"] == 1
    assert fetch(q=security_events["email"])["total"] == 6
    assert fetch(**mine, q="auth.totp_enabled")["total"] == 1
    first = everything["items"][0]
    assert str(first["id"]).startswith("auth-")
    assert [item["id"] for item in fetch(q=f"#{first['id']}")["items"]] == [first["id"]]

    paged = [item["id"] for offset in range(0, 6, 2)
             for item in fetch(**mine, limit=2, offset=offset)["items"]]
    assert paged == [item["id"] for item in everything["items"]]

    metrics = verified_client.get("/admin/audit-logs/metrics").json()
    baseline = security_events["baseline"]
    assert metrics["total_events"] == fetch(limit=1)["total"] == baseline["total_events"] + 8
    assert metrics["events_last_24h"] == baseline["events_last_24h"] + 8
    assert metrics["failed_or_warn_count"] == baseline["failed_or_warn_count"] + 3


def test_announcement_group_matches_stored_action_names(verified_client, security_events):
    from app.audit.service import log_admin_action

    with admin_test_engine().begin() as conn:
        log_admin_action(conn, actor_id=security_events["admin"], action="admin:announcement:create",
                         target_type="announcement", target_id="synthetic")
    data = verified_client.get("/admin/audit-logs", params={
        "action": "announcement", "actor_id": security_events["admin"]}).json()
    assert [item["action"] for item in data["items"]] == ["admin:announcement:create"]
