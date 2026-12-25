"""Administrator switches: one module off must not affect the others."""

import asyncio

import pytest

from app.integrations.daotao import runtime, store
from app.integrations.daotao.snapshot import PortalFailure
from app.services import module_switches as switches


@pytest.fixture(autouse=True)
def fresh_switches():
    switches.reset()
    yield
    switches.reset()


def turn_off(monkeypatch, module):
    state = switches._default()
    state[module]["enabled"] = False
    monkeypatch.setattr(switches, "_state", state)


def as_admin(fake_accounts):
    for account in fake_accounts.sessions.values():
        account["role"] = "admin"
        account["account_id"] = "57e9a52b-7365-4fe2-b9ce-1320ef48dc02"


def test_lookup_off_leaves_the_rest_running(verified_client, monkeypatch):
    turn_off(monkeypatch, "lookup")
    for path in ("/hus/config", "/hus/questions?major=x", "/hus/chat/sessions?major=x"):
        response = verified_client.get(path)
        assert (response.status_code, response.json()["detail"]) == (503, "lookup_disabled")
    assert verified_client.get("/programs").status_code == 200
    details = verified_client.get("/ready/details").json()
    assert details["ready"] is True and details["degraded"] is False


@pytest.mark.parametrize("path", [
    "/recommendations", "/recommendations/what-if", "/advisor/chat", "/me/recommendations",
    "/me/recommendations/variants", "/me/recommendations/explain", "/me/recommendations/what-if",
    "/me/advisor/chat", "/me/recommendation-chat/roadmap", "/me/recommendation-chat/reply",
])
def test_recommendation_off_covers_every_entry_point(verified_client, monkeypatch, path):
    turn_off(monkeypatch, "recommendation")
    response = verified_client.post(path, json={})
    assert (response.status_code, response.json()["detail"]) == (503, "recommendation_disabled")
    assert verified_client.get("/hus/config").status_code == 200


def test_vnu_off_rejects_before_starting_a_worker(verified_client, monkeypatch):
    turn_off(monkeypatch, "vnu_portal")

    async def worker(_):
        pytest.fail("worker started")

    monkeypatch.setattr(runtime, "_run_worker", worker)
    with pytest.raises(PortalFailure, match="vnu_portal_disabled"):
        asyncio.run(runtime.collect({"mode": "signin"}))
    assert runtime.breaker_status()["consecutive_failures"] == 0
    response = verified_client.post(
        "/auth/vnu", json={"username": "synthetic", "password": "synthetic-only"})
    assert (response.status_code, response.json()["detail"]) == (503, "vnu_portal_disabled")


def test_only_administrators_can_see_or_change_switches(verified_client):
    body = {"enabled": False, "reason": "maintenance"}
    assert verified_client.get("/admin/modules").status_code == 403
    assert verified_client.put("/admin/modules/lookup", json=body).status_code == 403


def test_invalid_changes_are_rejected(verified_client, fake_accounts, monkeypatch):
    as_admin(fake_accounts)
    monkeypatch.setattr(switches, "set_enabled", lambda *a, **k: pytest.fail("applied"))
    put = verified_client.put
    assert put("/admin/modules/auth", json={"enabled": False, "reason": "abc"}).status_code == 404
    for body in ({"enabled": False}, {"enabled": False, "reason": "   "},
                 {"enabled": "no", "reason": "abc"}):
        assert put("/admin/modules/lookup", json=body).status_code == 422


def test_failed_storage_changes_nothing(verified_client, fake_accounts, monkeypatch):
    as_admin(fake_accounts)

    def broken():
        raise RuntimeError("secret-dsn")

    monkeypatch.setattr(store, "engine", broken)
    response = verified_client.put(
        "/admin/modules/lookup", json={"enabled": False, "reason": "maintenance"})
    assert (response.status_code, response.json()["detail"]) == (503, "module_switch_failed")
    assert switches.is_enabled("lookup")


def test_unreadable_switches_keep_modules_on_and_are_not_retried_at_once(monkeypatch):
    calls = []

    def broken():
        calls.append(1)
        raise RuntimeError("down")

    monkeypatch.setattr(store, "engine", broken)
    monkeypatch.setattr(switches, "get_settings",
                        lambda: type("S", (), {"storage_backend": "postgres"})())
    assert switches.is_enabled("lookup") and switches.is_enabled("lookup")
    assert len(calls) == 1


@pytest.mark.hus_postgres
def test_switch_is_audited_and_survives_a_restart(verified_client, fake_accounts, monkeypatch):
    from sqlalchemy import create_engine, text

    from tests.support import admin_database

    as_admin(fake_accounts)
    monkeypatch.setattr(switches, "get_settings",
                        lambda: type("S", (), {"storage_backend": "postgres"})())
    engine = create_engine(admin_database.admin_test_url())
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            admin_database.ensure_test_admin_account(conn)
            monkeypatch.setattr(store, "engine", lambda: admin_database.TransactionEngine(conn))

            def switch(enabled, reason):
                response = verified_client.put(
                    "/admin/modules/lookup", json={"enabled": enabled, "reason": reason})
                assert response.status_code == 200
                return {item["id"]: item for item in response.json()["modules"]}

            off = switch(False, "Bảo trì")
            assert off["lookup"]["enabled"] is False and off["lookup"]["reason"] == "Bảo trì"
            assert off["recommendation"]["enabled"] and off["vnu_portal"]["enabled"]
            switches.reset()  # A restart keeps only what the database holds.
            assert not switches.is_enabled("lookup")
            assert verified_client.get("/hus/config").status_code == 503

            assert switch(True, "Đã sửa xong")["lookup"]["enabled"] is True
            switches.reset()
            assert switches.is_enabled("lookup")
            assert verified_client.get("/hus/config").status_code == 200

            rows = conn.execute(text("""
                SELECT actor_id, details FROM admin_audit_logs
                WHERE action = :action AND target_id = 'lookup' ORDER BY id DESC LIMIT 2
            """), {"action": switches.ACTION}).mappings().all()
            assert [row["details"]["enabled"] for row in rows] == [True, False]
            assert all(row["actor_id"] for row in rows)
        finally:
            transaction.rollback()
    engine.dispose()
