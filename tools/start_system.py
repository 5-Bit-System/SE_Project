"""7-Gate Startup & Preflight Launcher for the HUS Academic Advising system.

Usage:
    python -m tools.start_system [--host 127.0.0.1] [--port 8000]
                                 [--check-only] [--with-tests]
                                 [--check-vnu] [--no-docker] [--reload]
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

VALID_ANSWER_POLICIES = frozenset({"legacy", "focused", "grounded_rag"})
PROGRAM_ID_TO_MAJOR: dict[str, str] = {
    "toan_hoc_7460101_2022": "mathematics",
    "toan_tin_7460117_2022": "mathematics_informatics",
    "khmtt_7480113qtd_2022": "computer_science",
    "khdl_7460108_2022": "data_science",
}
EXPECTED_MAJORS = frozenset(PROGRAM_ID_TO_MAJOR.values())
DOCKER_CONTAINER_NAME = "se_hus_db"
DOCKER_POSTGRES_PORT = 5433


@dataclass(frozen=True)
class GateResult:
    index: int
    name: str
    passed: bool
    duration_s: float
    detail: str


@dataclass
class LauncherState:
    args: argparse.Namespace
    settings: Any = None
    server_proc: subprocess.Popen[Any] | None = None


def configure_utf8_streams() -> None:
    """Safely reconfigure stdout/stderr to UTF-8 on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.start_system",
        description="7-Gate Startup & Preflight Launcher for HUS Academic Advising.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Run all 7 gates in-process without starting a persistent server.",
    )
    parser.add_argument(
        "--with-tests",
        action="store_true",
        help="Run offline HUS RAG and frontend chat test suites in Gate 7.",
    )
    parser.add_argument(
        "--check-vnu",
        action="store_true",
        help="Verify public VNU portal reachability in Gate 6.",
    )
    parser.add_argument(
        "--no-docker",
        action="store_true",
        help="Do not attempt to start Docker Desktop or se_hus_db in Gate 2.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Pass --reload to uvicorn in server mode.",
    )
    return parser


def _probe_host(host: str) -> str:
    return "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host


def is_port_listening(host: str, port: int, timeout: float = 0.5) -> bool:
    """Return True if a TCP service is accepting connections on host:port."""
    target = _probe_host(host)
    try:
        with socket.create_connection((target, port), timeout=timeout):
            return True
    except OSError:
        return False


def is_port_free(host: str, port: int) -> bool:
    """Check whether host:port is free without killing any existing listener."""
    if is_port_listening(host, port):
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _run_cmd(
    cmd: list[str],
    *,
    timeout: float = 60.0,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd or PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _terminate_process(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    except OSError:
        pass


def _ensure_local_postgres_docker(
    *,
    docker_timeout_s: float = 60.0,
    pg_timeout_s: float = 30.0,
    poll_interval_s: float = 1.0,
) -> str:
    """Ensure Docker Desktop and se_hus_db container are up and accepting connections."""
    ps_res = _run_cmd(["docker", "ps"], timeout=15.0)
    if ps_res.returncode != 0:
        _run_cmd(["docker", "desktop", "start"], timeout=30.0)
        deadline = time.monotonic() + docker_timeout_s
        ready = False
        while time.monotonic() < deadline:
            if _run_cmd(["docker", "ps"], timeout=10.0).returncode == 0:
                ready = True
                break
            time.sleep(poll_interval_s)
        if not ready:
            raise RuntimeError("Docker daemon did not become ready in time")

    start_res = _run_cmd(["docker", "start", DOCKER_CONTAINER_NAME], timeout=30.0)
    if start_res.returncode != 0:
        compose_res = _run_cmd(
            [
                "docker",
                "compose",
                "--env-file",
                "database/.env.docker",
                "-f",
                "database/docker-compose.yml",
                "up",
                "-d",
            ],
            timeout=120.0,
        )
        if compose_res.returncode != 0:
            err = (compose_res.stderr or compose_res.stdout or "").strip().splitlines()
            msg = err[-1] if err else f"exit={compose_res.returncode}"
            raise RuntimeError(f"Failed to start {DOCKER_CONTAINER_NAME}: {msg}")

    deadline = time.monotonic() + pg_timeout_s
    while time.monotonic() < deadline:
        pg_res = _run_cmd(
            ["docker", "exec", DOCKER_CONTAINER_NAME, "pg_isready", "-U", "ai07", "-d", "ai07"],
            timeout=10.0,
        )
        if pg_res.returncode == 0:
            return f"started {DOCKER_CONTAINER_NAME} via Docker"
        time.sleep(poll_interval_s)
    raise RuntimeError(f"PostgreSQL in {DOCKER_CONTAINER_NAME} did not pass pg_isready")


def _extract_major_id(catalog: Any) -> str | None:
    program = getattr(catalog, "program", None)
    if program is None:
        return None
    program_id = getattr(program, "program_id", None)
    if isinstance(program_id, str):
        if program_id in PROGRAM_ID_TO_MAJOR:
            return PROGRAM_ID_TO_MAJOR[program_id]
        if program_id in EXPECTED_MAJORS:
            return program_id
    major = getattr(program, "major", None)
    if isinstance(major, str) and major in EXPECTED_MAJORS:
        return major
    return None


def _spawn_uvicorn(host: str, port: int, reload: bool) -> subprocess.Popen[Any]:
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        host,
        "--port",
        str(port),
    ]
    if reload:
        cmd.append("--reload")
    env = {**os.environ, "HUS_WARMUP_ON_STARTUP": "true"}
    return subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), env=env)


def _http_get_json(client: httpx.Client, url: str) -> tuple[int, Any, float]:
    t0 = time.perf_counter()
    resp = client.get(url)
    latency_ms = (time.perf_counter() - t0) * 1000.0
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    return resp.status_code, payload, latency_ms


def _poll_ready_until_warmed(
    proc: subprocess.Popen[Any],
    host: str,
    port: int,
    *,
    timeout_s: float = 90.0,
    poll_interval_s: float = 0.5,
) -> dict[str, Any]:
    url = f"http://{_probe_host(host)}:{port}/ready/details"
    deadline = time.monotonic() + timeout_s
    last_status: str = "no response yet"
    with httpx.Client(timeout=5.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            exit_code = proc.poll()
            if exit_code is not None:
                raise RuntimeError(f"uvicorn exited prematurely with code {exit_code}")
            try:
                status_code, payload, _ = _http_get_json(client, url)
                if status_code == 200 and isinstance(payload, dict):
                    hus_rag = (payload.get("subsystems") or {}).get("hus_rag") or {}
                    if payload.get("status") == "ready" and hus_rag.get("warmed") is True:
                        return payload
                    last_status = (
                        f"HTTP 200 (status={payload.get('status')!r}, warmed={hus_rag.get('warmed')!r})"
                    )
                else:
                    last_status = f"HTTP {status_code}"
            except httpx.HTTPError as exc:
                last_status = type(exc).__name__
            time.sleep(poll_interval_s)
    raise RuntimeError(
        f"Timed out waiting for {url} status=ready & warmed=true after {timeout_s:.0f}s ({last_status})"
    )


# ---------------------------------------------------------------------------
# Gate implementations
# ---------------------------------------------------------------------------


def gate_1_environment(state: LauncherState) -> tuple[bool, str]:
    from app.config import get_settings
    from app.hus.llm.config import HUSLLMSettings

    settings = get_settings()
    if settings.storage_backend not in {"postgres", "json"}:
        return False, f"Invalid STORAGE_BACKEND={settings.storage_backend!r}"
    if settings.database_model not in {"hus", "legacy"}:
        return False, f"Invalid DATABASE_MODEL={settings.database_model!r}"
    if settings.storage_backend == "postgres":
        try:
            url = make_url(settings.database_url)
            if url.get_backend_name() != "postgresql" or not url.database:
                return False, "DATABASE_URL must target a PostgreSQL database"
        except (ArgumentError, ValueError):
            return False, "DATABASE_URL syntax is invalid"

    policy = os.environ.get("HUS_ANSWER_POLICY", "legacy").strip()
    if policy not in VALID_ANSWER_POLICIES:
        return False, f"Invalid HUS_ANSWER_POLICY={policy!r}"

    llm_enabled = HUSLLMSettings.read_enabled()
    if llm_enabled:
        llm_cfg = HUSLLMSettings.from_env()
        llm_summary = f"enabled(model={llm_cfg.model})"
    else:
        llm_summary = "disabled"

    state.settings = settings
    return (
        True,
        f"backend={settings.storage_backend}, model={settings.database_model}, "
        f"policy={policy}, hus_llm={llm_summary}",
    )


def gate_2_database(state: LauncherState) -> tuple[bool, str]:
    from app.main import check_storage_ready

    settings = state.settings
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
        state.settings = settings

    docker_note = ""
    if settings.storage_backend == "postgres":
        url = make_url(settings.database_url)
        db_host = url.host or "127.0.0.1"
        db_port = url.port or 5432
        is_local_5433 = db_host in {"127.0.0.1", "localhost"} and db_port == DOCKER_POSTGRES_PORT
        if is_local_5433 and not is_port_listening("127.0.0.1", DOCKER_POSTGRES_PORT):
            if state.args.no_docker:
                return (
                    False,
                    f"PostgreSQL not listening on 127.0.0.1:{DOCKER_POSTGRES_PORT} (--no-docker set)",
                )
            docker_note = _ensure_local_postgres_docker() + "; "
        check_storage_ready()
        return True, f"{docker_note}postgres storage ready ({db_host}:{db_port}/{url.database})"

    check_storage_ready()
    return True, "json storage ready"


def gate_3_auth(state: LauncherState) -> tuple[bool, str]:
    from app.auth.settings import settings as auth_settings
    from app.main import check_auth_ready

    check_auth_ready()
    cfg = auth_settings()
    public_url = getattr(cfg, "public_base_url", None) or getattr(cfg, "base_url", "")
    allowed_origins = getattr(cfg, "allowed_origins", ())
    if not public_url:
        return False, "Auth public_base_url is empty"
    if not allowed_origins:
        return False, "Auth allowed_origins is empty"
    return (
        True,
        f"env={cfg.environment}, public_base_url={public_url}, origins={len(allowed_origins)}",
    )


def gate_4_catalogs(state: LauncherState) -> tuple[bool, str]:
    settings = state.settings
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
        state.settings = settings

    if settings.storage_backend == "postgres":
        from app.infrastructure.repositories import postgres_repository

        catalogs = postgres_repository().list_catalogs()
    else:
        from app.catalog import list_catalogs

        catalogs = list_catalogs()

    found_majors = {major for cat in catalogs if (major := _extract_major_id(cat)) is not None}
    missing = sorted(EXPECTED_MAJORS - found_majors)
    if missing:
        return False, f"Missing HUS major catalogs: {', '.join(missing)}"
    return True, f"4/4 majors loaded ({', '.join(sorted(found_majors))})"


def gate_5_hus_rag(state: LauncherState) -> tuple[bool, str]:
    if state.args.check_only:
        from app.services.hus_service import get_hus_answerer, workspace_answerer

        answerer = get_hus_answerer()
        ws = workspace_answerer(answerer)
        release = getattr(getattr(answerer, "data", None), "release_identity", {}) or {}
        release_id = release.get("release_id") or release.get("dataset_version") or "loaded"
        return (
            True,
            f"in-process warm-up ready (release={release_id}, workspace={type(ws).__name__})",
        )

    host = state.args.host
    port = state.args.port
    if not is_port_free(host, port):
        return (
            False,
            f"Port {host}:{port} is already in use; stop the existing process or pass --port <other>",
        )

    proc = _spawn_uvicorn(host, port, state.args.reload)
    state.server_proc = proc
    payload = _poll_ready_until_warmed(proc, host, port, timeout_s=90.0)
    startup_ms = payload.get("startup_ms")
    ms_text = f", startup_ms={startup_ms}" if startup_ms is not None else ""
    return True, f"uvicorn pid={proc.pid} warmed on http://{_probe_host(host)}:{port}{ms_text}"


def gate_6_llm_and_integrations(state: LauncherState) -> tuple[bool, str]:
    from app.hus.llm.auto import auto_enabled
    from app.hus.llm.config import llm_rewrite_provider

    provider = llm_rewrite_provider(allow_local_ofm=True)
    policy = os.environ.get("HUS_ANSWER_POLICY", "legacy").strip()
    is_auto = auto_enabled()
    parts = [f"provider={provider or 'none'}", f"policy={policy}", f"auto={is_auto}"]

    if state.args.check_vnu:
        from tools.run_local import check_portal

        vnu_err = check_portal()
        if vnu_err:
            return False, f"{', '.join(parts)}; VNU portal check failed: {vnu_err}"
        parts.append("vnu=reachable")

    return True, ", ".join(parts)


def _verify_smoke_endpoints(
    fetch: Callable[[str], tuple[int, Any, float]],
) -> tuple[bool, str]:
    status_details, payload_details, _ = fetch("/ready/details")
    hus_rag = (
        ((payload_details.get("subsystems") or {}).get("hus_rag") or {})
        if isinstance(payload_details, dict)
        else {}
    )
    if (
        status_details != 200
        or not isinstance(payload_details, dict)
        or payload_details.get("status") != "ready"
        or hus_rag.get("warmed") is not True
    ):
        return (
            False,
            f"GET /ready/details failed (status={status_details}, payload={payload_details!r})",
        )

    status_ready, payload_ready, _ = fetch("/ready")
    if (
        status_ready != 200
        or not isinstance(payload_ready, dict)
        or payload_ready.get("status") != "ok"
    ):
        return False, f"GET /ready failed (status={status_ready}, payload={payload_ready!r})"

    status_health, payload_health, _ = fetch("/health")
    if status_health != 200 or payload_health != {"status": "ok"}:
        return False, f"GET /health failed (status={status_health}, payload={payload_health!r})"

    status_root, _, _ = fetch("/")
    if status_root != 200:
        return False, f"GET / failed (status={status_root})"

    status_cfg, payload_cfg, cfg_ms = fetch("/hus/config")
    majors = payload_cfg.get("majors") if isinstance(payload_cfg, dict) else None
    if status_cfg != 200 or not isinstance(majors, list) or len(majors) != 4:
        return False, f"GET /hus/config failed (status={status_cfg}, majors={len(majors) if isinstance(majors, list) else 'invalid'})"

    return (
        True,
        f"/ready/details+/ready+/health+/+/hus/config OK (4 majors, config_latency_ms={cfg_ms:.1f})",
    )


def _create_test_client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _run_with_tests_suite() -> tuple[bool, str]:
    commands = [
        ("hus_rag_check", [sys.executable, "-X", "utf8", "-m", "tools.run_hus_rag", "--check"]),
        ("frontend_chat", ["node", "--test", "tests/frontend/chat.test.cjs"]),
    ]
    for label, cmd in commands:
        res = _run_cmd(cmd, timeout=180.0)
        if res.returncode != 0:
            lines = (res.stderr or res.stdout or "").strip().splitlines()
            tail = lines[-1] if lines else f"exit={res.returncode}"
            return False, f"{label} failed (rc={res.returncode}): {tail}"
    return True, "tests=PASS (tools.run_hus_rag --check, chat.test.cjs)"


def gate_7_live_smoke(state: LauncherState) -> tuple[bool, str]:
    if state.args.check_only:
        from app.config import get_settings

        cache_clear = getattr(get_settings, "cache_clear", None)
        prev_warmup = os.environ.get("HUS_WARMUP_ON_STARTUP")
        os.environ["HUS_WARMUP_ON_STARTUP"] = "true"
        if callable(cache_clear):
            cache_clear()
        try:
            with _create_test_client() as client:
                def fetch(path: str) -> tuple[int, Any, float]:
                    t0 = time.perf_counter()
                    resp = client.get(path)
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    try:
                        payload = resp.json()
                    except ValueError:
                        payload = None
                    return resp.status_code, payload, latency_ms

                ok, smoke_detail = _verify_smoke_endpoints(fetch)
        finally:
            if prev_warmup is None:
                os.environ.pop("HUS_WARMUP_ON_STARTUP", None)
            else:
                os.environ["HUS_WARMUP_ON_STARTUP"] = prev_warmup
            if callable(cache_clear):
                cache_clear()
    else:
        if state.server_proc is not None and state.server_proc.poll() is not None:
            return False, f"uvicorn exited before smoke checks (code={state.server_proc.returncode})"
        base_url = f"http://{_probe_host(state.args.host)}:{state.args.port}"
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            ok, smoke_detail = _verify_smoke_endpoints(
                lambda path: _http_get_json(client, f"{base_url}{path}")
            )

    if not ok:
        return False, smoke_detail

    if state.args.with_tests:
        tests_ok, tests_detail = _run_with_tests_suite()
        if not tests_ok:
            return False, f"{smoke_detail}; {tests_detail}"
        return True, f"{smoke_detail}; {tests_detail}"

    return True, smoke_detail


# ---------------------------------------------------------------------------
# Runner & CLI entrypoint
# ---------------------------------------------------------------------------

GATES: tuple[tuple[int, str, Callable[[LauncherState], tuple[bool, str]]], ...] = (
    (1, "Environment & Config", gate_1_environment),
    (2, "Database & Schema", gate_2_database),
    (3, "Auth & Security Boundary", gate_3_auth),
    (4, "Academic Catalogs", gate_4_catalogs),
    (5, "HUS RAG Integrity & Eager Warm-up", gate_5_hus_rag),
    (6, "LLM & External Integrations", gate_6_llm_and_integrations),
    (7, "Live Readiness & HTTP Smoke", gate_7_live_smoke),
)


def _run_gate(
    index: int,
    name: str,
    fn: Callable[[LauncherState], tuple[bool, str]],
    state: LauncherState,
) -> GateResult:
    t0 = time.perf_counter()
    try:
        passed, detail = fn(state)
    except Exception as exc:
        passed = False
        detail = f"{type(exc).__name__}: {exc}"
    duration_s = time.perf_counter() - t0
    status = "PASS" if passed else "FAIL"
    print(f"[{index}/7] {name}: {status} ({duration_s:.2f}s) — {detail}", flush=True)
    return GateResult(index=index, name=name, passed=passed, duration_s=duration_s, detail=detail)


def _print_summary_table(results: list[GateResult]) -> None:
    print("\n--- Startup Gate Summary ---", flush=True)
    print(f"{'Gate':<6} {'Status':<6} {'Time':>7}  {'Name':<35} Detail", flush=True)
    for item in results:
        status = "PASS" if item.passed else "FAIL"
        print(
            f"[{item.index}/7]  {status:<6} {item.duration_s:>6.2f}s  {item.name:<35} {item.detail}",
            flush=True,
        )
    print("----------------------------", flush=True)


def run_launcher(args: argparse.Namespace) -> int:
    state = LauncherState(args=args)
    results: list[GateResult] = []
    try:
        for index, name, fn in GATES:
            result = _run_gate(index, name, fn, state)
            results.append(result)
            if not result.passed:
                _print_summary_table(results)
                _terminate_process(state.server_proc)
                return 1
    except KeyboardInterrupt:
        _terminate_process(state.server_proc)
        return 130

    _print_summary_table(results)

    if args.check_only:
        return 0

    display_host = _probe_host(args.host)
    print(
        f"\n=== HE THONG DA SAN SANG (7/7 GATES PASS) -> http://{display_host}:{args.port}/ ===\n",
        flush=True,
    )
    if state.server_proc is not None:
        try:
            return state.server_proc.wait()
        except KeyboardInterrupt:
            print("\nStopping server gracefully...", flush=True)
            _terminate_process(state.server_proc)
            return 0
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_launcher(args)


if __name__ == "__main__":
    raise SystemExit(main())
