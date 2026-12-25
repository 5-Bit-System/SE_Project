"""A broken HUS Lookup runtime must affect Lookup only (offline)."""

import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import get_settings
from app.hus.rag_loader import RAGDataError
from app.services import hus_service

UNAVAILABLE = {"detail": "hus_unavailable"}


def _runtime():
    return SimpleNamespace(
        _degraded_checkpointer=False,
        programs={},
        data=SimpleNamespace(release_identity={"release_id": "hus-test"}),
        close=lambda: None,
    )


@pytest.fixture
def loader(monkeypatch):
    """Replace the expensive build with a controllable one and freeze the clock."""
    state = SimpleNamespace(calls=0, error=RAGDataError("private/path secret"), now=1000.0)

    def build():
        state.calls += 1
        if state.error is not None:
            raise state.error
        return _runtime()

    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "true")
    get_settings.cache_clear()
    hus_service.shutdown_hus_runtime()
    monkeypatch.setattr(hus_service, "build_hus_runtime", build)
    monkeypatch.setattr(hus_service, "_clock", lambda: state.now)
    yield state
    hus_service.shutdown_hus_runtime()


def test_app_starts_and_only_lookup_is_unavailable(loader):
    with TestClient(main_module.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        response = client.get("/hus/config")
        assert response.status_code == 503
        assert response.json() == UNAVAILABLE
        details = client.get("/ready/details").json()
        assert details["ready"] is True
        assert details["status"] == "degraded"
        assert details["subsystems"]["hus_rag"]["ready"] is False
        assert details["subsystems"]["hus_rag"]["detail"] == "RAGDataError"


@pytest.mark.parametrize("error", [RuntimeError("secret"), ImportError("secret")])
def test_any_load_error_is_a_stable_503(loader, error):
    loader.error = error
    with TestClient(main_module.app) as client:
        response = client.get("/hus/questions", params={"major": "data_science", "version": "v"})
        assert response.status_code == 503
        assert response.json() == UNAVAILABLE


def test_failed_load_is_not_repeated_until_the_retry_delay_passes(loader):
    with TestClient(main_module.app) as client:
        for _ in range(3):
            assert client.get("/hus/config").status_code == 503
        assert loader.calls == 1
        loader.now += hus_service.RETRY_SECONDS
        assert client.get("/hus/config").status_code == 503
        assert loader.calls == 2


def test_lookup_recovers_without_restart(loader):
    with TestClient(main_module.app) as client:
        loader.error = None
        loader.now += hus_service.RETRY_SECONDS
        assert client.get("/hus/config").status_code == 200
        details = client.get("/ready/details").json()
        assert details["status"] == "ready"
        assert details["degraded"] is False
        assert details["subsystems"]["hus_rag"]["ready"] is True
        assert details["subsystems"]["hus_rag"]["release_id"] == "hus-test"
        assert details["subsystems"]["hus_rag"]["detail"] is None


def test_lazy_load_failure_marks_hus_rag_not_ready(loader, monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    get_settings.cache_clear()
    with TestClient(main_module.app) as client:
        assert client.get("/ready/details").json()["status"] == "ready"
        assert client.get("/hus/config").status_code == 503
        assert client.get("/ready/details").json()["status"] == "degraded"


def test_requests_do_not_queue_behind_a_retry_in_progress(loader, monkeypatch):
    with pytest.raises(hus_service.HUSRuntimeUnavailable):
        hus_service.get_hus_runtime()
    loader.now += hus_service.RETRY_SECONDS
    entered, release = threading.Event(), threading.Event()

    def slow_build():
        entered.set()
        release.wait(5)
        return _runtime()

    monkeypatch.setattr(hus_service, "build_hus_runtime", slow_build)
    retry = threading.Thread(target=hus_service.get_hus_runtime)
    retry.start()
    try:
        assert entered.wait(5)
        with pytest.raises(hus_service.HUSRuntimeUnavailable):
            hus_service.get_hus_runtime()
    finally:
        release.set()
        retry.join(5)
    assert hus_service.get_hus_runtime() is not None


def test_async_endpoints_load_the_runtime_off_the_event_loop(monkeypatch):
    import asyncio

    from app.hus import router as hus_router_mod

    on_loop: list[bool] = []

    def runtime():
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        raise hus_service.HUSRuntimeUnavailable("RAGDataError")

    async def account(_request):
        return "u-loop"

    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", runtime)
    monkeypatch.setattr(hus_router_mod, "_resolve_account_id", account)
    headers = {"Origin": "http://testserver"}
    question = {"question": "Giới thiệu ngành", "major": "data_science"}
    with TestClient(main_module.app) as client:
        from app.auth.settings import settings as auth_settings

        monkeypatch.setattr(
            "app.auth.settings.settings",
            lambda real=auth_settings(): SimpleNamespace(
                **{**vars(real), "allowed_origins": ("http://testserver",)}
            ),
        )
        responses = [
            client.post("/hus/chat", json=question, headers=headers),
            client.post("/hus/retrieve", json=question, headers=headers),
            client.get("/hus/chat/sessions", params={"major": "data_science"}),
            client.get("/hus/chat/history", params={"major": "data_science"}),
            client.delete("/hus/chat/history", headers=headers),
        ]
    assert [r.status_code for r in responses] == [503] * 5
    assert on_loop == [False] * 5
