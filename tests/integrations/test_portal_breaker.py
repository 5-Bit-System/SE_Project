"""VNU portal circuit breaker: fake worker process and a controllable clock only."""

import asyncio
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.auth import repository
from app.integrations.daotao import runtime
from app.integrations.daotao.breaker import CircuitBreaker
from app.integrations.daotao.snapshot import PortalFailure
from app.main import app

OPEN = "vnu_circuit_open"
OK = {"subject": "synthetic", "snapshot": {"synthetic": True}}
SECRET = "synthetic-private-password"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Worker:
    """Stands in for the browser subprocess; `result` is what the next child reports."""

    def __init__(self):
        self.result = {"error": "portal_unavailable"}
        self.returncode, self.spawned, self.gate = 0, 0, None
        self.spawn_error = self.hang = None

    async def spawn(self, *args, **kwargs):
        if self.spawn_error:
            raise self.spawn_error
        self.spawned += 1
        worker, result, code = self, self.result, self.returncode

        class Process:
            returncode = code

            async def communicate(self, body):
                if worker.hang:
                    raise TimeoutError
                if worker.gate:
                    await worker.gate.wait()
                return (result if isinstance(result, bytes) else json.dumps(result).encode()), b""

        return Process()


@pytest.fixture
def clock(monkeypatch):
    for name in ("VNU_BREAKER_FAILURES", "VNU_BREAKER_PAUSE_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    value = Clock()
    monkeypatch.setattr(runtime, "breaker", CircuitBreaker(clock=value))
    monkeypatch.setattr(runtime, "slots", asyncio.Semaphore(2))
    return value


@pytest.fixture
def worker(monkeypatch, clock):
    value = Worker()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", value.spawn)
    return value


def call():
    return runtime.collect({"username": "synthetic", "password": SECRET})


def attempt():
    """Return the failure code of one collection, or None when it succeeded."""
    try:
        asyncio.run(call())
    except PortalFailure as exc:
        return str(exc)
    return None


def trip(worker, times=3):
    worker.result = {"error": "portal_unavailable"}
    for _ in range(times):
        assert attempt() == "portal_unavailable"


def state():
    return runtime.breaker_status()["state"]


def test_opens_after_three_failures_and_rejects_without_a_browser(worker, clock):
    assert state() == "closed"
    trip(worker)
    clock.now += 59
    assert attempt() == OPEN
    assert worker.spawned == 3
    assert runtime.breaker_status() == {
        "state": "open", "consecutive_failures": 3, "failure_threshold": 3,
        "pause_seconds": 60.0, "retry_after_seconds": 1, "last_failure_code": "portal_unavailable"}


@pytest.mark.parametrize("result", [
    {"error": "portal_unavailable"},
    {"error": "portal_unavailable", "stage": "login_open_form", "kind": "network_error"},
    {"error": "portal_unavailable", "stage": "login_submit", "kind": "source_rejected"},
    {"error": "portal_unavailable", "stage": "transcript", "kind": "network_error"},
    {"error": "timeout", "stage": "login_open_form", "kind": "timeout"},
    {"error": "timeout", "stage": "login_submit", "kind": "timeout"},
    {"error": "timeout", "stage": "resume", "kind": "timeout"},
    {"error": "browser_unavailable", "stage": "browser_start", "kind": "missing_dependency"},
    {"error": "network_access_denied", "stage": "login_open_form", "kind": "network_error"},
    b"not json",
])
def test_system_failures_count(worker, result):
    worker.result = result
    for _ in range(3):
        assert attempt() != OPEN
    assert attempt() == OPEN


@pytest.mark.parametrize("fault", ["exit", "spawn", "hang"])
def test_broken_or_hanging_worker_counts(worker, monkeypatch, fault):
    if fault == "exit":
        worker.returncode = 1
    elif fault == "spawn":
        worker.spawn_error = OSError("synthetic")
    else:
        worker.hang = True
    for _ in range(3):
        with pytest.raises((PortalFailure, OSError)):
            asyncio.run(call())
    assert state() == "open"


@pytest.mark.parametrize("result", [
    {"error": "identity_unverified", "stage": "login_wait_for_workspace"},
    {"error": "interaction_required", "stage": "login_prepare_form"},
    {"error": "vnu_reauth_required", "stage": "resume"},
    {"error": "structure_changed", "stage": "parse"},
    {"error": "portal_state_invalid"},
    # The portal answered the sign-in, so these may be one account's own page.
    {"error": "timeout", "stage": "login_wait_for_workspace", "kind": "timeout"},
    {"error": "timeout", "stage": "profile", "kind": "timeout"},
    {"error": "timeout", "stage": "transcript", "kind": "timeout"},
    {"error": "portal_unavailable", "stage": "parse", "kind": "unexpected_error"},
])
def test_one_account_can_never_open_the_breaker(worker, result):
    worker.result = result
    for _ in range(10):
        assert attempt() == result["error"]
    assert state() == "closed"


def test_success_or_an_answer_from_the_portal_resets_the_count(worker):
    for answer in (OK, {"error": "identity_unverified"}):
        trip(worker, 2)
        worker.result = answer
        attempt()
        assert runtime.breaker_status()["consecutive_failures"] == 0
    trip(worker, 2)
    assert state() == "closed"


@pytest.mark.parametrize("result", [{"error": "portal_state_invalid"}, "busy"])
def test_local_refusals_neither_count_nor_reset(worker, monkeypatch, result):
    trip(worker, 2)
    with monkeypatch.context() as context:
        if result == "busy":
            context.setattr(runtime, "slots", asyncio.Semaphore(0))
        else:
            worker.result = result
        assert attempt() in {"busy", "portal_state_invalid"}
    trip(worker, 1)
    assert state() == "open"


def test_cancelled_collection_does_not_count(worker):
    async def scenario():
        worker.gate = asyncio.Event()
        for _ in range(5):
            task = asyncio.create_task(call())
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    worker.returncode = 0
    asyncio.run(scenario())
    assert state() == "closed" and runtime.breaker_status()["consecutive_failures"] == 0


def test_single_trial_under_concurrency_then_recovery(worker, clock):
    trip(worker)
    clock.now += 60
    assert state() == "half_open"

    async def scenario():
        worker.result, worker.gate = OK, asyncio.Event()
        trial = asyncio.create_task(call())
        await asyncio.sleep(0)
        for _ in range(5):
            with pytest.raises(PortalFailure, match=OPEN):
                await call()
        worker.gate.set()
        assert (await trial)["subject"] == "synthetic"

    asyncio.run(scenario())
    assert worker.spawned == 4 and state() == "closed"
    assert attempt() is None


def test_failed_trial_reopens_for_a_full_pause(worker, clock):
    trip(worker)
    clock.now += 61
    assert attempt() == "portal_unavailable"
    clock.now += 59
    assert attempt() == OPEN
    clock.now += 1
    worker.result = OK
    assert attempt() is None and state() == "closed"


@pytest.mark.parametrize("how", ["cancel", "busy"])
def test_abandoned_trial_is_released(worker, clock, monkeypatch, how):
    trip(worker)
    clock.now += 60

    async def cancel():
        worker.gate = asyncio.Event()
        task = asyncio.create_task(call())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        worker.gate = None

    if how == "cancel":
        worker.returncode = 0
        asyncio.run(cancel())
    else:
        with monkeypatch.context() as context:
            context.setattr(runtime, "slots", asyncio.Semaphore(0))
            assert attempt() == "busy"
    assert state() == "half_open"
    worker.result = OK
    assert attempt() is None and state() == "closed"


@pytest.mark.parametrize("late", [OK, {"error": "portal_unavailable"}])
def test_call_started_before_opening_cannot_change_the_state_later(worker, clock, late):
    async def scenario():
        worker.result, gate = late, asyncio.Event()
        worker.gate = gate
        slow = asyncio.create_task(call())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        worker.gate, worker.result = None, {"error": "portal_unavailable"}
        for _ in range(3):
            with pytest.raises(PortalFailure):
                await call()
        clock.now += 30
        gate.set()
        await asyncio.gather(slow, return_exceptions=True)

    asyncio.run(scenario())
    status = runtime.breaker_status()
    assert (status["state"], status["retry_after_seconds"]) == ("open", 30)


@pytest.mark.parametrize("failures,pause,expected", [
    ("1", "5", (1, 5.0)), ("0", "-1", (3, 60.0)), ("many", "nan", (3, 60.0)),
])
def test_settings_come_from_the_environment(worker, monkeypatch, failures, pause, expected):
    monkeypatch.setenv("VNU_BREAKER_FAILURES", failures)
    monkeypatch.setenv("VNU_BREAKER_PAUSE_SECONDS", pause)
    status = runtime.breaker_status()
    assert (status["failure_threshold"], status["pause_seconds"]) == expected


def test_no_credentials_in_logs_or_status(worker, caplog):
    caplog.set_level(logging.DEBUG)
    trip(worker)
    assert attempt() == OPEN
    assert "VNU breaker opened" in caplog.text
    assert SECRET not in caplog.text + str(runtime.breaker_status())


@pytest.fixture
def api(worker, fake_accounts):
    runtime.sessions.clear()
    runtime.jobs.clear()
    trip(worker)
    with TestClient(app, base_url="http://127.0.0.1:8000") as value:
        value.headers["origin"] = "http://127.0.0.1:8000"
        value.fake_accounts = fake_accounts
        yield value
    runtime.sessions.clear()


@pytest.mark.parametrize("path", ["/auth/vnu", "/auth/signin", "/me/portal-connection"])
def test_open_breaker_is_reported_as_temporarily_unavailable(api, worker, path):
    if path.startswith("/me/"):
        api.fake_accounts.issue(api)
    response = api.post(path, json={"username": "synthetic", "password": SECRET})
    assert (response.status_code, response.json()) == (503, {"detail": OPEN})
    assert worker.spawned == 3


@pytest.mark.parametrize("path", ["/auth/signin", "/auth/login"])
def test_administrator_still_signs_in_locally_while_open(api, worker, monkeypatch, path):
    monkeypatch.setattr(repository, "is_admin_identifier", lambda name: name == "synthetic-admin")
    monkeypatch.setattr(repository, "begin_login",
                        lambda name, password: {"session_token": "synthetic-token"})

    async def forbidden(value):
        pytest.fail("An administrator password must never be sent to VNU")

    monkeypatch.setattr(runtime, "collect", forbidden)
    response = api.post(path, json={"username": "synthetic-admin", "password": SECRET})
    assert response.status_code == 200 and response.json()["authenticated"] is True
    assert state() == "open" and worker.spawned == 3
