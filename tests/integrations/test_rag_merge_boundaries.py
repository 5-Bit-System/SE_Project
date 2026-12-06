"""Main's protected product and authenticated LangGraph HUS RAG boundaries."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.demo import app as demo_app
from app.hus.rag_loader import HUSRAGData
from app.main import app as main_app
from tests.hus.conftest import auth_patch, make_test_runtime


def test_main_advisor_endpoints_still_require_an_account():
    client = TestClient(main_app, base_url="http://127.0.0.1:8000")
    client.headers["Origin"] = "http://127.0.0.1:8000"
    for path in ("/advisor/chat", "/me/advisor/chat"):
        assert client.post(path, json={}).status_code == 401


def test_main_advisor_and_hus_origin_boundaries_are_enforced():
    client = TestClient(main_app, base_url="http://127.0.0.1:8000")
    assert client.post("/advisor/chat", json={}, headers={"Origin": "https://other.example.test"}).status_code == 403
    assert (
        client.post(
            "/hus/chat",
            json={"question": "Xin chào", "major": "data_science"},
            headers={"Origin": "https://other.example.test"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            "/hus/chat/history",
            params={"major": "data_science"},
            headers={"Origin": "https://other.example.test"},
        ).status_code
        == 403
    )


def test_hus_chat_and_retrieve_require_authentication():
    client = TestClient(main_app, base_url="http://127.0.0.1:8000")
    headers = {"Origin": "http://127.0.0.1:8000"}
    assert client.post("/hus/chat", headers=headers, json={"question": "Xin chào", "major": "data_science"}).status_code == 401
    assert client.post("/hus/retrieve", headers=headers, json={"question": "CSDL", "major": "computer_science"}).status_code == 401


def test_demo_app_is_isolated_from_main_auth_and_recommendations():
    demo = TestClient(demo_app)
    res = demo.post("/hus/chat", json={"question": "Xin chào", "major": "data_science"})
    assert res.status_code == 200 and res.json()["mode"] == "basic_chat"
    assert demo.post("/me/recommendations", json={}).status_code == 404


def test_main_app_exposes_all_hus_rag_endpoints_with_cache_control_no_store(monkeypatch):
    runtime = make_test_runtime(HUSRAGData.load_current())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    headers = {"Origin": "http://127.0.0.1:8000"}

    with auth_patch("boundary-user"), TestClient(main_app, base_url="http://127.0.0.1:8000") as client:
        # 1. GET /hus/config
        cfg = client.get("/hus/config")
        assert cfg.status_code == 200
        assert cfg.headers.get("cache-control") == "no-store"
        assert len(cfg.json()["majors"]) == 4
        assert "llm_rewrite_available" not in cfg.json()

        # 2. POST /hus/chat
        chat_res = client.post("/hus/chat", headers=headers, json={"question": "Xin chào", "major": "data_science"})
        assert chat_res.status_code == 200
        assert chat_res.headers.get("cache-control") == "no-store"
        assert chat_res.json()["mode"] == "basic_chat"

        credit_res = client.post(
            "/hus/chat",
            headers=headers,
            json={"question": "Môn CSDL bao nhiêu tín?", "major": "computer_science", "version": "QD3568-2023"},
        )
        assert credit_res.status_code == 200
        credit_answer = credit_res.json()["hus_answer"]
        assert credit_answer["status"] == "answered"
        assert credit_answer["facts"]["course_code"] == "MAT3507"

        # 3. POST /hus/retrieve (zero chat-LLM hybrid + F2)
        ret_res = client.post("/hus/retrieve", headers=headers, json={"question": "MAT3533 tín chỉ", "major": "data_science"})
        assert ret_res.status_code == 200
        assert ret_res.headers.get("cache-control") == "no-store"
        assert "top_k_chunks" in ret_res.json()

        # 4. GET /hus/questions
        q_res = client.get("/hus/questions", params={"major": "data_science", "version": "QD3569-2023"})
        assert q_res.status_code == 200
        assert "groups" in q_res.json()
        assert client.get("/hus/questions", params={"major": "data_science", "version": "non-existent"}).status_code == 404

        # 5. GET /hus/sources/{source_id}
        assert client.get("/hus/sources/invalid_source_id").status_code == 404
