"""Beta feedback storage, session boundary and attachment contract."""

import base64
import io

import pytest
from PIL import Image, PngImagePlugin

from app.api.beta_feedback import MAX_IMAGE, normalize_image
from tests.database.test_hus_migration_runtime import runtime_engine  # noqa: F401
from tests.integrations.test_system_auth import system, verified_login  # noqa: F401


def attachment():
    stream = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("test-private-metadata", "should not be retained")
    Image.new("RGB", (32, 24), "#7755ff").save(stream, "PNG", pnginfo=info)
    return base64.b64encode(stream.getvalue()).decode("ascii")


def test_feedback_reencodes_image_without_metadata():
    clean = normalize_image(attachment())
    assert 0 < len(clean) <= MAX_IMAGE
    with Image.open(io.BytesIO(clean)) as image:
        assert image.format == "WEBP"
        assert image.size == (32, 24)
        assert "test-private-metadata" not in image.info


def test_beta_disabled_for_student(verified_client, monkeypatch):
    monkeypatch.setenv("BETA_FEEDBACK_ENABLED", "false")
    assert verified_client.get("/me/beta-feedback/config").json() == {"enabled": False}
    assert verified_client.post("/me/beta-feedback", json={}).status_code == 404


@pytest.mark.hus_postgres
def test_beta_report_roundtrip_and_admin_boundary(system):  # noqa: F811
    from app.audit.service import get_audit_trail

    client, engine, messages = system
    admin_path = "/admin/beta-feedback"
    student_path = "/me/beta-feedback"
    assert client.get(admin_path).status_code == 401
    assert client.post("/auth/vnu", json={
        "username": "synthetic-beta-student", "password": "local-test-placeholder"
    }).status_code == 200
    state = client.get("/auth/session").json()
    client.headers["x-csrf-token"] = state["csrf_token"]
    payload = {"description": "Synthetic simulation feedback", "page": "gpa", "images": [attachment()]}
    result = client.post(student_path, json=payload)
    assert result.status_code == 201, result.text
    report_id = result.json()["id"]
    report_path = f"{admin_path}/{report_id}"
    assert client.get(admin_path).status_code == 403
    assert client.get(report_path).status_code == 403
    assert client.patch(report_path, json={"status": "done"}).status_code == 403

    verified_login(client, messages)
    assert client.post(student_path, json=payload).status_code == 403
    inbox = client.get(admin_path, params={"q": f"#BL-{report_id:03}", "page": "gpa"})
    assert inbox.status_code == 200, inbox.text
    assert [(row["id"], row["image_count"]) for row in inbox.json()["reports"]] == [(report_id, 1)]
    detail = client.get(report_path).json()
    assert detail["description"] == payload["description"]
    image_path = f"{report_path}/images/{detail['images'][0]['id']}"
    image = client.get(image_path)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/webp"
    assert image.headers["cache-control"] == "no-store"
    assert image.content.startswith(b"RIFF")
    assert client.patch(report_path, json={"status": "working"}).json()["status"] == "working"
    assert client.get(report_path).json()["status"] == "working"
    # Repeating the same status or naming a missing report changes nothing to audit.
    assert client.patch(report_path, json={"status": "working"}).status_code == 200
    assert client.patch(f"{admin_path}/999999", json={"status": "done"}).status_code == 404
    with engine.connect() as conn:
        items, total = get_audit_trail(conn, action_group="feedback")
    assert total == 1
    assert items[0]["target_type"] == "beta_feedback"
    assert items[0]["target_id"] == str(report_id)
    assert items[0]["actor_email"] == "admin@sohoctap.test"
    assert items[0]["details"] == {"old_status": "new", "new_status": "working"}
    assert payload["description"] not in str(items)
    assert "synthetic-beta-student" not in str(items)
    assert client.post("/auth/logout").status_code == 200
    assert client.get(image_path).status_code == 401

    assert client.post("/auth/vnu", json={
        "username": "synthetic-beta-student", "password": "local-test-placeholder"
    }).status_code == 200
    assert client.get(image_path).status_code == 403

@pytest.mark.hus_postgres
def test_beta_revision_rewind_preserves_feedback(system):  # noqa: F811
    from sqlalchemy import text

    from alembic import command
    from database.tools.migrate import config

    client, engine, _ = system
    assert client.post("/auth/vnu", json={
        "username": "synthetic-beta-student", "password": "local-test-placeholder"
    }).status_code == 200
    client.headers["x-csrf-token"] = client.get("/auth/session").json()["csrf_token"]
    item = client.post("/me/beta-feedback", json={
        "description": "Preserve this report across rollback", "page": "lookup", "images": [attachment()],
    })
    assert item.status_code == 201
    config_file = config()
    with engine.begin() as conn:
        config_file.attributes["connection"] = conn
        command.downgrade(config_file, "hus_20261105_13")
        assert conn.execute(text("SELECT version_num FROM hus_alembic_version")).scalar_one() == "hus_20261105_13"
        command.upgrade(config_file, "head")
        assert conn.execute(text("SELECT version_num FROM hus_alembic_version")).scalar_one() == "hus_20261225_19"
        assert conn.execute(text("SELECT count(*) FROM beta_feedback")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM beta_feedback_images")).scalar_one() == 1


@pytest.mark.hus_postgres
def test_status_change_rolls_back_when_audit_write_fails(system, monkeypatch):  # noqa: F811
    from sqlalchemy import text

    from app.api import beta_feedback

    client, engine, messages = system
    account = verified_login(client, messages)
    with engine.begin() as conn:
        report_id = conn.execute(text("""INSERT INTO beta_feedback(account_id,page,description)
            VALUES(:id,'gpa','Synthetic') RETURNING id"""), {"id": account["account_id"]}).scalar_one()

    def failed_audit(*args, **kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(beta_feedback, "log_admin_action", failed_audit)
    with pytest.raises(RuntimeError):
        beta_feedback.change_status(account, report_id, "done")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM beta_feedback WHERE id=:id"),
                            {"id": report_id}).scalar_one() == "new"
