"""Saved conversations through real HTTP and disposable PostgreSQL."""

import json

import pytest
from sqlalchemy import text

from app.api import recommendation_chat as api
from tests.integrations.test_system_auth import runtime_engine, system  # noqa: F401
from tests.integrations.test_vnu_signin import login
from tests.support.recommendation_chat import chat_state, save_body, state_of_size

pytestmark = pytest.mark.hus_postgres
BASE = "/me/recommendation-chat"
TERM = BASE + "?academic_year_start=2026&semester=2"


@pytest.fixture
def chat(system):  # noqa: F811
    client, engine, _ = system
    login(client, "synthetic-chat-a")
    return client, engine


def rows(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM recommendation_chats")).scalar_one()


def conflict(response):
    return (response.status_code, response.json()) == (409, {"detail": "recommendation_chat_conflict"})


def test_lifecycle_and_versions(chat):
    client, engine = chat
    assert client.get(TERM).json() == {"chat": None}
    assert conflict(client.put(BASE, json=save_body(version=1)))
    created = client.put(BASE, json=save_body())
    assert created.status_code == 200 and created.json()["version"] == 1, created.text
    loaded = client.get(TERM).json()["chat"]
    assert loaded == {"program_id": "khdl", "state": chat_state(), "version": 1,
                      "updated_at": created.json()["updated_at"]}
    assert conflict(client.put(BASE, json=save_body()))
    changed = chat_state(stage="intro", step="topics")
    assert client.put(BASE, json=save_body(changed, version=1, program_id="khmtt")).json()["version"] == 2
    assert conflict(client.put(BASE, json=save_body(version=1)))
    assert conflict(client.put(BASE, json=save_body(version=3)))
    loaded = client.get(TERM).json()["chat"]
    assert (loaded["program_id"], loaded["state"], loaded["version"]) == ("khmtt", changed, 2)

    # Another term is another conversation.
    other = BASE + "?academic_year_start=2026&semester=1"
    assert client.get(other).json() == {"chat": None}
    assert client.put(BASE, json=save_body(semester=1)).json()["version"] == 1
    assert client.delete(other).json() == {"deleted": True}
    assert client.get(TERM).json()["chat"]["version"] == 2

    assert client.delete(TERM).json() == {"deleted": True}
    assert client.delete(TERM).json() == {"deleted": True}
    assert client.get(TERM).json() == {"chat": None} and rows(engine) == 0


def test_another_account_sees_nothing_and_account_deletion_cascades(chat):
    client, engine = chat
    assert client.put(BASE, json=save_body()).status_code == 200
    other = login(client, "synthetic-chat-b")
    assert client.get(TERM).json() == {"chat": None}
    assert conflict(client.put(BASE, json=save_body(version=1)))
    assert client.delete(TERM).status_code == 200
    assert rows(engine) == 1
    assert client.put(BASE, json=save_body()).json()["version"] == 1
    assert rows(engine) == 2
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM account_portal_links WHERE account_id=:id"), {"id": other["account_id"]})
        conn.execute(text("DELETE FROM accounts WHERE id=:id"), {"id": other["account_id"]})
    assert rows(engine) == 1
    login(client, "synthetic-chat-a")
    assert client.get(TERM).json()["chat"]["version"] == 1


def test_the_size_limit_matches_the_database(chat):
    client, engine = chat
    state = state_of_size(131072)
    body = json.dumps(save_body(state), ensure_ascii=False, separators=(",", ":")).encode()
    response = client.put(BASE, content=body)
    assert response.status_code == 200, response.text
    with engine.connect() as conn:
        size = conn.execute(text("SELECT octet_length(state::text) FROM recommendation_chats")).scalar_one()
    assert size == 131072
    assert client.get(TERM).json()["chat"]["state"] == state
    assert client.put(BASE, json=save_body(state_of_size(131073), version=1)).status_code == 413


def test_twenty_messages_a_minute_for_each_account(chat, monkeypatch):
    client, engine = chat
    monkeypatch.setattr(api.chat_interpreter, "read_by_rules", lambda *a, **k: {"type": "undo"})
    body = {"program_id": "khdl", "message": "hoàn tác"}

    def send():
        return client.post(BASE + "/interpret", json=body)

    with engine.connect() as conn:  # Start early in a fresh minute so the window cannot turn over.
        conn.execute(text("SELECT pg_sleep(CASE WHEN extract(second FROM now()) > 40 "
                          "THEN 60.5 - extract(second FROM now()) ELSE 0 END)"))
    assert [send().status_code for _ in range(20)] == [200] * 20
    assert send().json() == {"detail": "recommendation_chat_rate_limited"}
    login(client, "synthetic-chat-b")
    assert send().status_code == 200
