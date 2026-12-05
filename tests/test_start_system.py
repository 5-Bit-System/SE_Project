"""Fast offline unit tests for tools.start_system (7-Gate Startup Launcher)."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools import start_system


def _fake_settings(
    backend: str = "postgres",
    model: str = "hus",
    database_url: str = "postgresql+psycopg://ai07:secret@127.0.0.1:5433/ai07",
):
    return SimpleNamespace(
        storage_backend=backend,
        database_model=model,
        database_url=database_url,
    )


def _fake_catalogs(program_ids: list[str] | None = None):
    ids = program_ids or [
        "toan_hoc_7460101_2022",
        "toan_tin_7460117_2022",
        "khmtt_7480113qtd_2022",
        "khdl_7460108_2022",
    ]
    return [SimpleNamespace(program=SimpleNamespace(program_id=pid)) for pid in ids]


class _FakeResponse:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeTestClient:
    def __init__(self, responses: dict[str, _FakeResponse]):
        self._responses = responses
        self.requested: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, path: str) -> _FakeResponse:
        self.requested.append(path)
        return self._responses[path]


def _default_smoke_responses() -> dict[str, _FakeResponse]:
    return {
        "/ready/details": _FakeResponse(
            200,
            {
                "status": "ready",
                "ready": True,
                "startup_ms": 120,
                "subsystems": {"hus_rag": {"ready": True, "warmed": True}},
            },
        ),
        "/ready": _FakeResponse(200, {"status": "ok", "storage": "postgres"}),
        "/health": _FakeResponse(200, {"status": "ok"}),
        "/": _FakeResponse(200, None),
        "/hus/config": _FakeResponse(
            200,
            {
                "majors": [
                    {"id": "mathematics"},
                    {"id": "mathematics_informatics"},
                    {"id": "computer_science"},
                    {"id": "data_science"},
                ]
            },
        ),
    }


def _patch_happy_path(monkeypatch: pytest.MonkeyPatch, *, backend: str = "postgres") -> dict[str, object]:
    """Patch all external boundaries for fast offline execution."""
    monkeypatch.setenv("HUS_ANSWER_POLICY", "grounded_rag")
    monkeypatch.setenv("HUS_LLM_ENABLED", "false")

    fake_cfg = _fake_settings(backend=backend)
    monkeypatch.setattr("app.config.get_settings", lambda: fake_cfg)
    monkeypatch.setattr("app.main.check_storage_ready", lambda: None)
    monkeypatch.setattr("app.main.check_auth_ready", lambda: None)
    monkeypatch.setattr(
        "app.auth.settings.settings",
        lambda: SimpleNamespace(
            environment="local",
            base_url="http://127.0.0.1:8000",
            allowed_origins=("http://127.0.0.1:8000", "http://localhost:8000"),
        ),
    )

    fake_repo = SimpleNamespace(list_catalogs=lambda: _fake_catalogs())
    monkeypatch.setattr("app.infrastructure.repositories.postgres_repository", lambda: fake_repo)
    monkeypatch.setattr("app.catalog.list_catalogs", lambda: _fake_catalogs())

    fake_answerer = SimpleNamespace(data=SimpleNamespace(release_identity={"release_id": "v4-test"}))
    monkeypatch.setattr("app.services.hus_service.get_hus_answerer", lambda: fake_answerer)
    monkeypatch.setattr("app.services.hus_service.workspace_answerer", lambda ans: ans)

    monkeypatch.setattr("app.hus.llm.config.llm_rewrite_provider", lambda **kwargs: "gemini")
    monkeypatch.setattr("app.hus.llm.auto.auto_enabled", lambda: False)

    monkeypatch.setattr(start_system, "is_port_listening", lambda host, port, timeout=0.5: True)

    test_client = _FakeTestClient(_default_smoke_responses())
    monkeypatch.setattr(start_system, "_create_test_client", lambda: test_client)
    return {"test_client": test_client, "settings": fake_cfg}


def test_check_only_all_seven_gates_pass(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    refs = _patch_happy_path(monkeypatch)
    spawn_mock = MagicMock()
    monkeypatch.setattr(start_system, "_spawn_uvicorn", spawn_mock)

    rc = start_system.main(["--check-only"])

    assert rc == 0
    spawn_mock.assert_not_called()
    assert refs["test_client"].requested == ["/ready/details", "/ready", "/health", "/", "/hus/config"]

    out = capsys.readouterr().out
    for idx in range(1, 8):
        assert f"[{idx}/7]" in out
        assert "PASS" in out
    assert "Startup Gate Summary" in out
    assert "secret" not in out


def test_fail_fast_on_gate_2_skips_remaining_gates(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)

    def _boom():
        raise RuntimeError("postgres unreachable")

    monkeypatch.setattr("app.main.check_storage_ready", _boom)

    gate_3_called = False

    def _spy_auth():
        nonlocal gate_3_called
        gate_3_called = True

    monkeypatch.setattr("app.main.check_auth_ready", _spy_auth)

    rc = start_system.main(["--check-only"])

    assert rc == 1
    assert gate_3_called is False
    out = capsys.readouterr().out
    assert "[1/7] Environment & Config: PASS" in out
    assert "[2/7] Database & Schema: FAIL" in out
    assert "[3/7]" not in out
    assert "[7/7]" not in out


def test_port_in_use_detected_before_launching_uvicorn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)
    monkeypatch.setattr(start_system, "is_port_free", lambda host, port: False)
    spawn_mock = MagicMock()
    monkeypatch.setattr(start_system, "_spawn_uvicorn", spawn_mock)

    rc = start_system.main(["--host", "127.0.0.1", "--port", "8000"])

    assert rc == 1
    spawn_mock.assert_not_called()
    out = capsys.readouterr().out
    assert "[5/7] HUS RAG Integrity & Eager Warm-up: FAIL" in out
    assert "already in use" in out
    assert "[6/7]" not in out


def test_gate_5_failure_cleans_up_spawned_uvicorn_child(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)
    monkeypatch.setattr(start_system, "is_port_free", lambda host, port: True)

    fake_proc = MagicMock()
    fake_proc.pid = 43210
    fake_proc.poll.return_value = None  # still running when timeout occurs
    monkeypatch.setattr(start_system, "_spawn_uvicorn", lambda host, port, reload: fake_proc)
    monkeypatch.setattr(
        start_system,
        "_poll_ready_until_warmed",
        MagicMock(side_effect=RuntimeError("Timed out waiting for /ready warmed=true")),
    )

    rc = start_system.main(["--host", "127.0.0.1", "--port", "8010"])

    assert rc == 1
    fake_proc.terminate.assert_called_once()
    fake_proc.wait.assert_called()
    out = capsys.readouterr().out
    assert "[5/7] HUS RAG Integrity & Eager Warm-up: FAIL" in out
    assert "[6/7]" not in out


def test_gate_7_failure_in_server_mode_cleans_up_child(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)
    monkeypatch.setattr(start_system, "is_port_free", lambda host, port: True)

    fake_proc = MagicMock()
    fake_proc.pid = 54321
    fake_proc.poll.return_value = None
    monkeypatch.setattr(start_system, "_spawn_uvicorn", lambda host, port, reload: fake_proc)
    monkeypatch.setattr(
        start_system,
        "_poll_ready_until_warmed",
        lambda proc, host, port, timeout_s=90.0: {
            "status": "ready",
            "startup_ms": 95,
            "subsystems": {"hus_rag": {"ready": True, "warmed": True}},
        },
    )

    def _failing_get(client, url: str):
        if url.endswith("/ready/details"):
            return (
                200,
                {
                    "status": "ready",
                    "ready": True,
                    "subsystems": {"hus_rag": {"ready": True, "warmed": True}},
                },
                5.0,
            )
        if url.endswith("/ready"):
            return 200, {"status": "ok", "storage": "postgres"}, 5.0
        if url.endswith("/health"):
            return 503, {"status": "degraded"}, 5.0
        return 200, None, 5.0

    monkeypatch.setattr(start_system, "_http_get_json", _failing_get)

    rc = start_system.main(["--host", "127.0.0.1", "--port", "8011"])

    assert rc == 1
    fake_proc.terminate.assert_called_once()
    out = capsys.readouterr().out
    assert "[6/7] LLM & External Integrations: PASS" in out
    assert "[7/7] Live Readiness & HTTP Smoke: FAIL" in out
    assert "GET /health failed" in out


def test_check_vnu_hook_pass_and_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)

    calls: list[str] = []

    def _portal_ok():
        calls.append("ok")
        return None

    monkeypatch.setattr("tools.run_local.check_portal", _portal_ok)
    rc_ok = start_system.main(["--check-only", "--check-vnu"])
    assert rc_ok == 0
    assert calls == ["ok"]
    assert "vnu=reachable" in capsys.readouterr().out

    monkeypatch.setattr("tools.run_local.check_portal", lambda: "portal_unavailable")
    rc_fail = start_system.main(["--check-only", "--check-vnu"])
    assert rc_fail == 1
    out_fail = capsys.readouterr().out
    assert "[6/7] LLM & External Integrations: FAIL" in out_fail
    assert "portal_unavailable" in out_fail
    assert "[7/7]" not in out_fail


def test_with_tests_runs_expected_commands_and_handles_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)

    executed: list[list[str]] = []

    def _run_ok(cmd: list[str], *, timeout: float = 60.0, cwd=None):
        executed.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(start_system, "_run_cmd", _run_ok)
    rc_ok = start_system.main(["--check-only", "--with-tests"])
    assert rc_ok == 0
    assert executed == [
        [sys.executable, "-X", "utf8", "-m", "tools.run_hus_rag", "--check"],
        ["node", "--test", "tests/frontend/chat.test.cjs"],
    ]
    assert "tests=PASS" in capsys.readouterr().out

    def _run_fail(cmd: list[str], *, timeout: float = 60.0, cwd=None):
        if "node" in cmd[0]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="1 failing test")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(start_system, "_run_cmd", _run_fail)
    rc_fail = start_system.main(["--check-only", "--with-tests"])
    assert rc_fail == 1
    out_fail = capsys.readouterr().out
    assert "[7/7] Live Readiness & HTTP Smoke: FAIL" in out_fail
    assert "frontend_chat failed" in out_fail


def test_server_mode_all_pass_banner_and_ctrl_c_shutdown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _patch_happy_path(monkeypatch)
    monkeypatch.setattr(start_system, "is_port_free", lambda host, port: True)

    fake_proc = MagicMock()
    fake_proc.pid = 77777
    fake_proc.poll.return_value = None
    fake_proc.wait.side_effect = [KeyboardInterrupt, 0]
    monkeypatch.setattr(start_system, "_spawn_uvicorn", lambda host, port, reload: fake_proc)
    monkeypatch.setattr(
        start_system,
        "_poll_ready_until_warmed",
        lambda proc, host, port, timeout_s=90.0: {
            "status": "ready",
            "startup_ms": 80,
            "subsystems": {"hus_rag": {"ready": True, "warmed": True}},
        },
    )

    def _ok_get(client, url: str):
        if url.endswith("/ready/details"):
            return (
                200,
                {
                    "status": "ready",
                    "ready": True,
                    "subsystems": {"hus_rag": {"ready": True, "warmed": True}},
                },
                3.0,
            )
        if url.endswith("/ready"):
            return 200, {"status": "ok", "storage": "postgres"}, 3.0
        if url.endswith("/health"):
            return 200, {"status": "ok"}, 2.0
        if url.endswith("/hus/config"):
            return 200, {"majors": [{"id": "a"}, {"id": "b"}, {"id": "c"}, {"id": "d"}]}, 4.5
        return 200, None, 2.0

    monkeypatch.setattr(start_system, "_http_get_json", _ok_get)

    rc = start_system.main(["--host", "127.0.0.1", "--port", "8020"])

    assert rc == 0
    fake_proc.terminate.assert_called_once()
    out = capsys.readouterr().out
    assert "=== HE THONG DA SAN SANG (7/7 GATES PASS) -> http://127.0.0.1:8020/ ===" in out


def test_gate_7_check_only_clears_settings_cache_for_warmup_override(
    monkeypatch: pytest.MonkeyPatch,
):
    from app.config import get_settings

    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    get_settings.cache_clear()
    assert get_settings().hus_warmup_on_startup is False

    observed_inside: list[bool] = []

    class _InspectingClient(_FakeTestClient):
        def __enter__(self):
            observed_inside.append(get_settings().hus_warmup_on_startup)
            return super().__enter__()

    client = _InspectingClient(_default_smoke_responses())
    monkeypatch.setattr(start_system, "_create_test_client", lambda: client)

    args = start_system.build_parser().parse_args(["--check-only"])
    state = start_system.LauncherState(args=args)

    ok, detail = start_system.gate_7_live_smoke(state)

    assert ok is True
    assert "/ready/details+/ready" in detail
    assert observed_inside == [True]
    assert get_settings().hus_warmup_on_startup is False
