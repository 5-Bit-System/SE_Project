"""Unit and API tests for multi-session HUS chat history and legacy migration."""

from __future__ import annotations

import concurrent.futures
import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import repository as auth_repository
from app.auth.security import AuthFailure
from app.hus import chat_history_repository as repo
from app.hus.router import router


@pytest.fixture(autouse=True)
def isolated_history_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HUS_CHAT_HISTORY_DIR", str(tmp_path))
    yield tmp_path


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.auth.dependencies.csrf", lambda raw: f"csrf-{raw}")

    def session_from_token(raw: str):
        if raw == "broken":
            raise AuthFailure("storage_unavailable", 503)
        if raw not in {"alice", "bob", "password-change"}:
            return None
        return {
            "account_id": raw,
            "must_change_password": raw == "password-change",
        }

    monkeypatch.setattr(auth_repository, "session_from_token", session_from_token)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        yield test_client


def _auth_headers(user: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"X-CSRF-Token": f"csrf-{user}"}
    if extra:
        headers.update(extra)
    return headers


# --- Repository unit tests ---


def test_session_crud_and_ordering():
    s1 = repo.create_session("alice", "data_science", session_id="sess_1")
    assert s1["session_id"] == "sess_1"
    assert s1["major"] == "data_science"
    assert s1["title"] == repo.DEFAULT_SESSION_TITLE
    assert s1["message_count"] == 0
    assert s1["preview"] == ""

    s2 = repo.create_session("alice", "data_science", title="Tư vấn môn học", session_id="sess-2")
    assert s2["title"] == "Tư vấn môn học"

    saved1 = repo.append_session_message(
        "alice",
        "sess_1",
        "data_science",
        {
            "role": "user",
            "text": "Học phần MAT2400 có mấy tín chỉ?",
            "timestamp": "2026-12-01T10:00:00+00:00",
        },
    )
    assert saved1 == {
        "status": "saved",
        "session_id": "sess_1",
        "title": "Học phần MAT2400 có mấy tín chỉ?",
        "count": 1,
    }

    saved2 = repo.append_session_message(
        "alice",
        "sess-2",
        "data_science",
        {
            "role": "user",
            "text": "Câu hỏi mới hơn ở phiên 2",
            "timestamp": "2026-12-02T12:00:00+00:00",
        },
    )
    # Explicit non-default title must NOT be overwritten by first user message
    assert saved2["title"] == "Tư vấn môn học"
    assert saved2["count"] == 1

    # Listing must be ordered by updated_at descending
    sessions = repo.list_sessions("alice", "data_science")
    assert [s["session_id"] for s in sessions] == ["sess-2", "sess_1"]
    assert sessions[0]["preview"] == "Câu hỏi mới hơn ở phiên 2"
    assert sessions[1]["preview"] == "Học phần MAT2400 có mấy tín chỉ?"

    # Updating sess_1 with a newer timestamp moves it to the top
    repo.append_session_message(
        "alice",
        "sess_1",
        "data_science",
        {
            "role": "assistant",
            "text": "MAT2400 có 4 tín chỉ.",
            "citations": [{"citation_id": "1", "label": "QĐ 3569"}],
            "generation_mode": "extractive",
            "timestamp": "2026-12-03T15:00:00+00:00",
        },
    )
    sessions_after = repo.list_sessions("alice", "data_science")
    assert [s["session_id"] for s in sessions_after] == ["sess_1", "sess-2"]
    assert sessions_after[0]["message_count"] == 2
    assert sessions_after[0]["preview"] == "MAT2400 có 4 tín chỉ."

    detail = repo.get_session("alice", "sess_1", "data_science")
    assert detail is not None
    assert detail["account_id"] == "alice"
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["citations"] == [{"citation_id": "1", "label": "QĐ 3569"}]
    assert detail["messages"][1]["generation_mode"] == "extractive"

    # Delete one session
    assert repo.delete_session("alice", "sess_1", "data_science") is True
    assert repo.delete_session("alice", "sess_1", "data_science") is False
    assert repo.get_session("alice", "sess_1", "data_science") is None
    assert [s["session_id"] for s in repo.list_sessions("alice", "data_science")] == ["sess-2"]

    # Clear all sessions for major
    assert repo.clear_sessions("alice", "data_science") is True
    assert repo.list_sessions("alice", "data_science") == []


def test_auto_titling_truncates_cleanly_to_60_chars():
    # Leading assistant message keeps default title
    r0 = repo.append_session_message(
        "alice",
        "auto-title-sess",
        "computer_science",
        {"role": "assistant", "text": "Xin chào! Bạn muốn hỏi gì?"},
    )
    assert r0["title"] == repo.DEFAULT_SESSION_TITLE

    long_question = (
        "Cho em hỏi chi tiết về môn Cấu trúc dữ liệu và giải thuật cùng toàn bộ điều kiện tiên quyết "
        "và số tín chỉ trong chương trình đào tạo"
    )
    r1 = repo.append_session_message(
        "alice",
        "auto-title-sess",
        "computer_science",
        {"role": "user", "text": long_question},
    )
    assert len(r1["title"]) <= 60
    assert r1["title"].endswith("...")
    assert r1["title"].startswith("Cho em hỏi")

    # Subsequent user message does NOT overwrite established title
    r2 = repo.append_session_message(
        "alice",
        "auto-title-sess",
        "computer_science",
        {"role": "user", "text": "Câu hỏi thứ hai hoàn toàn khác"},
    )
    assert r2["title"] == r1["title"]
    assert r2["count"] == 3


def test_legacy_flat_history_auto_migrates_to_session(tmp_path):
    legacy_payload = {
        "account_id": "legacy_user",
        "updated_at": "2026-11-01T08:30:00+00:00",
        "majors": {
            "data_science": [
                {
                    "role": "user",
                    "reply": "Giới thiệu ngành Khoa học dữ liệu",
                    "citations": [],
                    "generation_mode": None,
                    "timestamp": "2026-11-01T08:00:00+00:00",
                },
                {
                    "role": "assistant",
                    "reply": "Ngành Khoa học dữ liệu đào tạo về phân tích dữ liệu.",
                    "citations": [{"label": "F1"}],
                    "generation_mode": "grounded_llm",
                    "timestamp": "2026-11-01T08:01:00+00:00",
                },
            ],
            "mathematics": [],
        },
    }
    account_file = tmp_path / "legacy_user.json"
    account_file.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")

    # Listing sessions triggers auto-migration
    sessions = repo.list_sessions("legacy_user", "data_science")
    assert len(sessions) == 1
    migrated = sessions[0]
    assert migrated["session_id"] == repo.LEGACY_SESSION_ID
    assert migrated["title"] == "Giới thiệu ngành Khoa học dữ liệu"
    assert migrated["message_count"] == 2
    assert migrated["created_at"] == "2026-11-01T08:00:00+00:00"
    assert migrated["updated_at"] == "2026-11-01T08:01:00+00:00"

    detail = repo.get_session("legacy_user", repo.LEGACY_SESSION_ID, "data_science")
    assert detail is not None
    assert detail["messages"][0]["text"] == "Giới thiệu ngành Khoa học dữ liệu"
    assert detail["messages"][1]["text"] == "Ngành Khoa học dữ liệu đào tạo về phân tích dữ liệu."
    assert detail["messages"][1]["citations"] == [{"label": "F1"}]

    # Empty legacy major list should not create an empty session
    assert repo.list_sessions("legacy_user", "mathematics") == []

    # Persisted on disk in schema_version=2 format without legacy "majors"
    on_disk = json.loads(account_file.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == 2
    assert "majors" not in on_disk
    assert repo.LEGACY_SESSION_ID in on_disk["sessions"]["data_science"]

    # Legacy get_history still returns the exact same messages with "reply" key
    legacy_msgs = repo.get_history("legacy_user", major="data_science")
    assert len(legacy_msgs) == 2
    assert legacy_msgs[0]["reply"] == "Giới thiệu ngành Khoa học dữ liệu"
    assert legacy_msgs[1]["reply"] == "Ngành Khoa học dữ liệu đào tạo về phân tích dữ liệu."


@pytest.mark.parametrize(
    "bad_sid",
    [
        "",
        "../evil",
        "a/b",
        "a\\b",
        "has space",
        "bad$char",
        "a" * 65,
        None,
    ],
)
def test_repository_rejects_invalid_session_id(bad_sid: Any):
    with pytest.raises(ValueError, match="invalid_session_id"):
        repo.get_session("alice", bad_sid, "data_science")
    with pytest.raises(ValueError, match="invalid_session_id"):
        repo.append_session_message("alice", bad_sid, "data_science", {"role": "user", "text": "hi"})
    with pytest.raises(ValueError, match="invalid_session_id"):
        repo.delete_session("alice", bad_sid, "data_science")


def test_repository_concurrent_session_writes():
    def worker(idx: int):
        sid = f"worker_{idx}"
        for step in range(8):
            repo.append_session_message(
                "concurrent_user",
                sid,
                "data_science",
                {"role": "user", "text": f"w{idx}-m{step}"},
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(worker, i) for i in range(4)]
        for fut in concurrent.futures.as_completed(futures):
            fut.result()

    sessions = repo.list_sessions("concurrent_user", "data_science")
    assert len(sessions) == 4
    assert all(s["message_count"] == 8 for s in sessions)


# --- REST API endpoint tests ---


def test_api_sessions_full_lifecycle(client):
    client.cookies.set("study_app_session", "alice")
    headers = _auth_headers("alice")

    # 1. Initially empty
    res = client.get("/hus/chat/sessions", params={"major": "data_science"})
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    assert res.json() == {"account_id": "alice", "major": "data_science", "sessions": []}

    # 2. Create session without explicit session_id (auto-UUID) or title
    res_create = client.post("/hus/chat/sessions", json={"major": "data_science"}, headers=headers)
    assert res_create.status_code == 200
    created = res_create.json()["session"]
    sid_1 = created["session_id"]
    assert len(sid_1) <= 64
    assert created["major"] == "data_science"
    assert created["title"] == "Đoạn chat mới"
    assert created["message_count"] == 0

    # 3. Append first user message -> auto-titles session
    res_msg1 = client.post(
        f"/hus/chat/sessions/{sid_1}/messages",
        json={
            "major": "data_science",
            "role": "user",
            "text": "Giải tích 1 học gì?",
            "citations": None,
            "timestamp": "2026-12-03T10:00:00+00:00",
        },
        headers=headers,
    )
    assert res_msg1.status_code == 200
    assert res_msg1.json() == {
        "status": "saved",
        "session_id": sid_1,
        "title": "Giải tích 1 học gì?",
        "count": 1,
    }

    # 4. Append assistant message
    context = {
        "major": "data_science",
        "version": "QD3569-2023",
        "release_id": "hus-data-20261111-v4",
        "dataset": "f3",
        "course_code": "MAT2501",
        "evidence_ids": ["chunk-abc"],
    }
    res_msg2 = client.post(
        f"/hus/chat/sessions/{sid_1}/messages",
        json={
            "major": "data_science",
            "role": "assistant",
            "text": "Giải tích 1 trình bày giới hạn, đạo hàm, tích phân.",
            "citations": [{"citation_id": "1", "label": "QĐ 3569"}],
            "generation_mode": "grounded_llm",
            "timestamp": "2026-12-03T10:00:05+00:00",
            "context": context,
        },
        headers=headers,
    )
    assert res_msg2.status_code == 200
    assert res_msg2.json()["count"] == 2
    assert res_msg2.json()["title"] == "Giải tích 1 học gì?"

    # 5. Auto-create session when posting message to a new session_id directly
    res_auto = client.post(
        "/hus/chat/sessions/quick-sess-02/messages",
        json={
            "major": "data_science",
            "role": "user",
            "text": "Tiên quyết của MAT2300 là gì?",
            "timestamp": "2026-12-03T11:00:00+00:00",
        },
        headers=headers,
    )
    assert res_auto.status_code == 200
    assert res_auto.json() == {
        "status": "saved",
        "session_id": "quick-sess-02",
        "title": "Tiên quyết của MAT2300 là gì?",
        "count": 1,
    }

    # 6. List sessions -> ordered by updated_at desc
    res_list = client.get("/hus/chat/sessions", params={"major": "data_science"})
    assert res_list.status_code == 200
    items = res_list.json()["sessions"]
    assert [item["session_id"] for item in items] == ["quick-sess-02", sid_1]
    assert items[1]["message_count"] == 2

    # 7. Get detail of sid_1
    res_detail = client.get(f"/hus/chat/sessions/{sid_1}", params={"major": "data_science"})
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["account_id"] == "alice"
    assert detail["session_id"] == sid_1
    assert detail["title"] == "Giải tích 1 học gì?"
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["text"] == "Giải tích 1 học gì?"
    assert "context" not in detail["messages"][0]
    assert detail["messages"][1]["generation_mode"] == "grounded_llm"
    assert detail["messages"][1]["context"] == context

    # 8. Delete sid_1 -> 200, then 404 on second delete & get
    res_del = client.delete(
        f"/hus/chat/sessions/{sid_1}",
        params={"major": "data_science"},
        headers=headers,
    )
    assert res_del.status_code == 200
    assert res_del.json() == {"status": "deleted", "session_id": sid_1}

    assert (
        client.delete(
            f"/hus/chat/sessions/{sid_1}",
            params={"major": "data_science"},
            headers=headers,
        ).status_code
        == 404
    )
    assert client.get(f"/hus/chat/sessions/{sid_1}", params={"major": "data_science"}).status_code == 404

    # 9. Clear all sessions for data_science
    res_clear = client.delete(
        "/hus/chat/sessions",
        params={"major": "data_science"},
        headers=headers,
    )
    assert res_clear.status_code == 200
    assert res_clear.json() == {"status": "cleared"}
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).json()["sessions"] == []


def test_api_cross_account_isolation_and_spoof_header_ignored(client):
    # Alice creates a private session
    client.cookies.set("study_app_session", "alice")
    res_create = client.post(
        "/hus/chat/sessions",
        json={"major": "data_science", "session_id": "alice-secret-1"},
        headers=_auth_headers("alice"),
    )
    assert res_create.status_code == 200
    client.post(
        "/hus/chat/sessions/alice-secret-1/messages",
        json={"major": "data_science", "role": "user", "text": "Bí mật của Alice"},
        headers=_auth_headers("alice"),
    )

    # Bob authenticates and tries to read, spoof X-Account-ID, append, or delete Alice's session
    client.cookies.set("study_app_session", "bob")
    spoof_headers = _auth_headers("bob", {"X-Account-ID": "alice"})

    res_bob_list = client.get(
        "/hus/chat/sessions",
        params={"major": "data_science"},
        headers=spoof_headers,
    )
    assert res_bob_list.status_code == 200
    assert res_bob_list.json()["account_id"] == "bob"
    assert res_bob_list.json()["sessions"] == []

    assert (
        client.get(
            "/hus/chat/sessions/alice-secret-1",
            params={"major": "data_science"},
            headers=spoof_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            "/hus/chat/sessions/alice-secret-1",
            params={"major": "data_science"},
            headers=spoof_headers,
        ).status_code
        == 404
    )

    # Clearing Bob's sessions does NOT affect Alice
    assert (
        client.delete(
            "/hus/chat/sessions",
            params={"major": "data_science"},
            headers=spoof_headers,
        ).status_code
        == 200
    )

    # Alice's session is completely intact
    alice_detail = repo.get_session("alice", "alice-secret-1", "data_science")
    assert alice_detail is not None
    assert alice_detail["messages"][0]["text"] == "Bí mật của Alice"


def test_api_major_isolation(client):
    client.cookies.set("study_app_session", "alice")
    headers = _auth_headers("alice")

    client.post(
        "/hus/chat/sessions/shared-id-name/messages",
        json={"major": "data_science", "role": "user", "text": "Câu hỏi KHDL"},
        headers=headers,
    )
    client.post(
        "/hus/chat/sessions/math-sess/messages",
        json={"major": "mathematics", "role": "user", "text": "Câu hỏi Toán học"},
        headers=headers,
    )

    # Querying data_science session under computer_science returns 404
    assert (
        client.get("/hus/chat/sessions/shared-id-name", params={"major": "computer_science"}).status_code
        == 404
    )
    assert (
        client.delete(
            "/hus/chat/sessions/shared-id-name",
            params={"major": "computer_science"},
            headers=headers,
        ).status_code
        == 404
    )

    # Clearing data_science leaves mathematics untouched
    assert (
        client.delete("/hus/chat/sessions", params={"major": "data_science"}, headers=headers).status_code
        == 200
    )
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).json()["sessions"] == []
    math_sessions = client.get("/hus/chat/sessions", params={"major": "mathematics"}).json()["sessions"]
    assert len(math_sessions) == 1
    assert math_sessions[0]["session_id"] == "math-sess"


def test_api_auth_csrf_and_validation(client):
    # Unauthenticated -> 401
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).status_code == 401
    assert client.post("/hus/chat/sessions", json={"major": "data_science"}).status_code == 401
    assert client.delete("/hus/chat/sessions", params={"major": "data_science"}).status_code == 401

    # Broken auth backend -> 503
    client.cookies.set("study_app_session", "broken")
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).status_code == 503

    # Must change password -> 403
    client.cookies.set("study_app_session", "password-change")
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).status_code == 403

    # Valid session but missing/wrong CSRF on POST/DELETE -> 403
    client.cookies.set("study_app_session", "alice")
    assert client.post("/hus/chat/sessions", json={"major": "data_science"}).status_code == 403
    assert (
        client.post(
            "/hus/chat/sessions/s1/messages",
            json={"major": "data_science", "role": "user", "text": "hi"},
            headers={"X-CSRF-Token": "wrong"},
        ).status_code
        == 403
    )
    assert (
        client.delete("/hus/chat/sessions", params={"major": "data_science"}).status_code
        == 403
    )

    # Validation errors: invalid major -> 422
    headers = _auth_headers("alice")
    assert client.get("/hus/chat/sessions", params={"major": "invalid_major"}).status_code == 422
    assert client.post("/hus/chat/sessions", json={"major": "invalid_major"}, headers=headers).status_code == 422

    # Validation errors: invalid session_id -> 400 (path) / 422 (body)
    assert client.get("/hus/chat/sessions/bad$id", params={"major": "data_science"}).status_code == 400
    assert client.get(f"/hus/chat/sessions/{'x' * 65}", params={"major": "data_science"}).status_code == 400
    assert (
        client.post(
            "/hus/chat/sessions",
            json={"major": "data_science", "session_id": "bad id!"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/hus/chat/sessions/bad$id/messages",
            json={"major": "data_science", "role": "user", "text": "hi"},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        client.delete(
            "/hus/chat/sessions/bad$id",
            params={"major": "data_science"},
            headers=headers,
        ).status_code
        == 400
    )


def test_api_legacy_chat_history_backwards_compatibility(client, tmp_path):
    # Pre-seed a legacy flat file on disk
    legacy_file = tmp_path / "alice.json"
    legacy_file.write_text(
        json.dumps(
            {
                "account_id": "alice",
                "majors": {
                    "data_science": [
                        {
                            "role": "user",
                            "reply": "Tin nhắn cũ",
                            "citations": [],
                            "generation_mode": None,
                            "timestamp": "2026-10-01T00:00:00+00:00",
                        }
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    client.cookies.set("study_app_session", "alice")
    headers = _auth_headers("alice")

    # Legacy GET sees migrated message
    res_get = client.get("/hus/chat/history", params={"major": "data_science"})
    assert res_get.status_code == 200
    assert len(res_get.json()["messages"]) == 1
    assert res_get.json()["messages"][0]["reply"] == "Tin nhắn cũ"

    # New sessions GET ALSO sees the migrated legacy-default session
    res_sess = client.get("/hus/chat/sessions", params={"major": "data_science"})
    assert res_sess.status_code == 200
    assert len(res_sess.json()["sessions"]) == 1
    assert res_sess.json()["sessions"][0]["session_id"] == repo.LEGACY_SESSION_ID
    assert res_sess.json()["sessions"][0]["title"] == "Tin nhắn cũ"

    # Legacy POST appends cleanly
    res_post = client.post(
        "/hus/chat/history",
        json={"major": "data_science", "role": "assistant", "reply": "Phản hồi cũ"},
        headers=headers,
    )
    assert res_post.status_code == 200
    assert res_post.json() == {"status": "saved", "count": 2}

    # Legacy DELETE clears cleanly
    res_del = client.delete(
        "/hus/chat/history",
        params={"major": "data_science"},
        headers=headers,
    )
    assert res_del.status_code == 200
    assert res_del.json() == {"status": "cleared"}
    assert client.get("/hus/chat/history", params={"major": "data_science"}).json()["messages"] == []
    assert client.get("/hus/chat/sessions", params={"major": "data_science"}).json()["sessions"] == []
