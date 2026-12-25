"""Router, authentication, CSRF/Origin boundary, and checkpointer history integration tests."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus import router as hus_router_mod
from app.hus.graph.schemas import RouteDecision
from app.hus.rag_loader import HUSRAGData
from app.services.hus_service import build_hus_runtime


class _FakeModel:
    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(_val: Any) -> Any:
            if schema is RouteDecision:
                return RouteDecision(
                    route="f2",
                    field="credits",
                    course_code="MAT3507",
                    standalone_query="MAT3507 có bao nhiêu tín chỉ?",
                )
            raise AssertionError(f"Unexpected schema {schema}")

        return RunnableLambda(_call)

    def invoke(self, _val: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
        return AIMessage(content="MAT3507 (Cơ sở dữ liệu) có 4 tín chỉ [1].")


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def _test_app_with_runtime(runtime):
    app = FastAPI()
    app.include_router(hus_router_mod.router)
    return app


def test_hus_chat_requires_auth_and_drops_legacy_fields(rag_data: HUSRAGData, monkeypatch):
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    app = _test_app_with_runtime(runtime)

    with TestClient(app) as client:
        cfg = client.get("/hus/config")
        assert cfg.status_code == 200
        assert "llm_rewrite_available" not in cfg.json()

        # Unauthenticated calls must return 401
        assert client.post("/hus/chat", json={"question": "Xin chào", "major": "data_science"}).status_code == 401
        assert client.post("/hus/retrieve", json={"question": "CSDL", "major": "computer_science"}).status_code == 401
        assert client.get("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        assert client.delete("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        # Deleted POST /hus/chat/history returns 405
        assert client.post("/hus/chat/history", json={"major": "data_science", "role": "user", "reply": "hi"}).status_code == 405


def test_authenticated_chat_persists_and_clears_via_checkpointer(rag_data: HUSRAGData, monkeypatch):
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    app = _test_app_with_runtime(runtime)

    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "acc-42", "role": "student"})
    with patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}):
        with TestClient(app) as client:
            res = client.post(
                "/hus/chat",
                json={"question": "MAT3507 mấy tín?", "major": "computer_science", "version": "QD3568-2023"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["generation_mode"] == "extractive"
            assert "4 tín chỉ" in body["reply"]

            res_llm = client.post(
                "/hus/chat",
                json={"question": "Cho mình thông tin về môn MAT3507?", "major": "computer_science", "version": "QD3568-2023"},
            )
            assert res_llm.status_code == 200
            assert res_llm.json()["generation_mode"] == "grounded_llm"

            hist = client.get("/hus/chat/history", params={"major": "computer_science"})
            assert hist.status_code == 200
            assert len(hist.json()["messages"]) == 4

            ret = client.post(
                "/hus/retrieve",
                json={"question": "CSDL mấy tín?", "major": "computer_science", "version": "QD3568-2023"},
            )
            assert ret.status_code == 200
            assert ret.json()["resolved_course_code"] == "MAT3507"

            cleared = client.delete("/hus/chat/history", params={"major": "computer_science"})
            assert cleared.status_code == 200
            assert client.get("/hus/chat/history", params={"major": "computer_science"}).json()["messages"] == []


def test_named_conversations_remain_separate_after_new_chat(rag_data: HUSRAGData, monkeypatch):
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    first = UUID(int=1)
    second = UUID(int=2)
    major = "computer_science"
    owner = {"account_id": "acc-owner", "role": "student"}
    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value=owner)
    with (
        patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}),
        TestClient(_test_app_with_runtime(runtime)) as client,
    ):
        for text, conversation in (("Xin chào", None), ("MAT3507 mấy tín?", first),
                                   ("Chào bạn", second), ("Xin chào", second)):
            assert client.post(
                "/hus/chat", params={"conversation_id": str(conversation)} if conversation else {},
                json={"question": text, "major": major},
            ).status_code == 200
        listed = client.get("/hus/chat/sessions", params={"major": major})
        assert listed.headers["cache-control"] == "no-store"
        assert {item["id"]: item["title"] for item in listed.json()} == {
            str(second): "Chào bạn", str(first): "MAT3507 mấy tín?", None: "Xin chào",
        }
        first_params = {"major": major, "conversation_id": str(first)}
        second_params = {"major": major, "conversation_id": str(second)}
        assert len(client.get("/hus/chat/history", params=first_params).json()["messages"]) == 2
        assert len(client.get("/hus/chat/history", params=second_params).json()["messages"]) == 4
        assert client.get("/hus/chat/sessions", params={"major": "mathematics"}).json() == []
        mock_auth.require_account.return_value = {"account_id": "another-account", "role": "student"}
        assert client.get("/hus/chat/history", params=first_params).json()["messages"] == []
        assert client.get("/hus/chat/sessions", params={"major": major}).json() == []
        assert client.delete("/hus/chat/history", params=first_params).status_code == 200
        mock_auth.require_account.return_value = owner
        assert len(client.get("/hus/chat/history", params=first_params).json()["messages"]) == 2
        assert client.delete("/hus/chat/history", params=first_params).status_code == 200
        assert len(client.get("/hus/chat/history", params=second_params).json()["messages"]) == 4


def test_hus_chat_falls_back_when_api_key_missing_or_router_429_and_403_on_foreign_origin(
    rag_data: HUSRAGData, monkeypatch
):
    runtime_no_llm = build_hus_runtime(data=rag_data, chat_model=None, checkpointer=MemorySaver())
    app = _test_app_with_runtime(runtime_no_llm)

    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "acc-fallback", "role": "student"})
    with (
        patch.object(hus_router_mod, "get_hus_runtime", lambda: runtime_no_llm),
        patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}),
    ):
        with TestClient(app) as client:
            hi = client.post("/hus/chat", json={"question": "Xin chào", "major": "data_science"})
            assert hi.status_code == 200 and hi.json()["mode"] == "basic_chat"

            f2 = client.post("/hus/chat", json={"question": "MAT3507 mấy tín?", "major": "computer_science"})
            assert f2.status_code == 200
            f2_body = f2.json()
            assert f2_body["generation_mode"] == "extractive"
            assert f2_body["hus_answer"]["status"] == "answered"
            assert f2_body["hus_answer"]["facts"]["value"] == 4
            assert f2_body["hus_answer"]["citations"]

            f1 = client.post("/hus/chat", json={"question": "Giới thiệu ngành", "major": "data_science"})
            assert f1.status_code == 200
            assert f1.json()["hus_answer"]["status"] == "answered"
            assert f1.json()["generation_mode"] == "extractive"

    # Simulated 429 RESOURCE_EXHAUSTED on llm_router must fall back cleanly instead of returning provider_error
    class _RateLimitedModel:
        def with_structured_output(self, _schema: type[Any]) -> RunnableLambda:
            def _boom(_val: Any) -> Any:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")

            return RunnableLambda(_boom)

        def invoke(self, _val: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    runtime_429 = build_hus_runtime(data=rag_data, chat_model=_RateLimitedModel(), checkpointer=MemorySaver())
    app_429 = _test_app_with_runtime(runtime_429)
    with (
        patch.object(hus_router_mod, "get_hus_runtime", lambda: runtime_429),
        patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}),
    ):
        with TestClient(app_429) as client:
            res = client.post("/hus/chat", json={"question": "MAT3507 mấy tín?", "major": "computer_science"})
            assert res.status_code == 200
            assert res.json()["hus_answer"]["status"] == "answered"
            assert res.json()["hus_answer"]["facts"]["value"] == 4
            assert res.json()["generation_mode"] == "extractive"

    # Foreign Origin rejected by portal_boundary middleware in app.main.app
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    from app.config import get_settings
    from app.main import app as main_app

    get_settings.cache_clear()
    try:
        with TestClient(main_app) as client:
            resp = client.post(
                "/hus/chat",
                headers={"Origin": "https://evil.example"},
                json={"question": "Xin chào", "major": "data_science"},
            )
            assert resp.status_code == 403
            assert resp.json()["detail"] == "origin_rejected"
    finally:
        get_settings.cache_clear()


def test_router_offloads_blocking_runtime_to_worker_thread_and_closes_engine(
    rag_data: HUSRAGData, monkeypatch
):
    import asyncio
    import threading
    from types import SimpleNamespace

    from app.services import hus_service

    offloaded: list[str] = []
    real_to_thread = asyncio.to_thread

    async def _spy_to_thread(fn, *args, **kwargs):
        offloaded.append(getattr(fn, "__name__", str(fn)))
        return await real_to_thread(fn, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", _spy_to_thread)
    fake_engine = MagicMock()
    fake_vs = SimpleNamespace(_engine=fake_engine)
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver(), vector_store=fake_vs)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    chat_threads: list[str] = []
    real_chat = runtime.chat

    def _spy_chat(*args, **kwargs):
        chat_threads.append(threading.current_thread().name)
        return real_chat(*args, **kwargs)

    monkeypatch.setattr(runtime, "chat", _spy_chat)
    app = _test_app_with_runtime(runtime)

    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "acc-thread", "role": "student"})
    with patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}):
        with TestClient(app) as client:
            assert client.post("/hus/chat", json={"question": "MAT3507?", "major": "computer_science"}).status_code == 200
            assert client.get("/hus/chat/history", params={"major": "computer_science"}).status_code == 200
            assert client.post("/hus/retrieve", json={"question": "MAT3507?", "major": "computer_science"}).status_code == 200
            assert client.delete("/hus/chat/history", params={"major": "computer_science"}).status_code == 200

    assert {"get_history", "retrieve_context", "clear_history"}.issubset(set(offloaded))
    # A turn may last over 20 seconds, so it runs on Lookup's own threads, not on the pool every page shares.
    assert len(chat_threads) == 1 and chat_threads[0].startswith("hus-turn"), chat_threads
    assert not {"chat", "_spy_chat"} & set(offloaded)

    runtime.close()
    fake_engine.dispose.assert_called_once()

    # Degraded MemorySaver fallback in postgres mode must NOT be cached permanently
    hus_service.shutdown_hus_runtime()
    pg_settings = SimpleNamespace(
        storage_backend="postgres",
        gemini_api_key="",
        hus_rag_llm_enabled=False,
        hus_pgvector_collection="hus_rag_chunks_1024",
        hus_embedding_dimensions=1024,
        database_url="postgresql://user:secretpass@127.0.0.1:1/bad",
    )
    monkeypatch.setattr(hus_service, "get_settings", lambda: pg_settings)
    monkeypatch.setattr(
        hus_service,
        "_build_postgres_checkpointer",
        lambda _url: (_ for _ in ()).throw(RuntimeError("db down")),
    )
    r1 = hus_service.get_hus_runtime()
    r2 = hus_service.get_hus_runtime()
    assert r1 is not r2
    hus_service.shutdown_hus_runtime()


def test_startup_hus_runtime_sets_up_checkpointer_without_blocking_on_corpus_load(monkeypatch):
    from types import SimpleNamespace

    from app.services import hus_service

    pg_settings = SimpleNamespace(
        storage_backend="postgres",
        gemini_api_key="secret-key",
        database_url="postgresql://user:pass@127.0.0.1:5433/ai07",
    )
    monkeypatch.setattr(hus_service, "get_settings", lambda: pg_settings)
    monkeypatch.setattr(
        HUSRAGData,
        "load_current",
        classmethod(lambda cls, *a, **kw: (_ for _ in ()).throw(AssertionError("corpus must stay lazy at boot"))),
    )
    fake_pool = MagicMock()
    called_urls: list[str] = []
    monkeypatch.setattr(
        hus_service,
        "_build_postgres_checkpointer",
        lambda url: (called_urls.append(url), (MagicMock(), fake_pool))[1],
    )
    hus_service.shutdown_hus_runtime()
    hus_service.startup_hus_runtime()
    assert len(called_urls) == 1
    fake_pool.close.assert_called_once()
