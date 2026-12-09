"""Offline tests for ProxyHeadersMiddleware HTTPS boundary and Azure CD config contracts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.auth.settings import settings as auth_settings
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
PROD_HOST = "se-project-hus.eastasia.cloudapp.azure.com"
PROD_ORIGIN = f"https://{PROD_HOST}"
HTTP_BASE_URL = f"http://{PROD_HOST}"


@pytest.fixture
def production_auth_env(monkeypatch: pytest.MonkeyPatch):
    """Configure production HTTPS auth settings cleanly and clear caches before/after."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_BASE_URL", PROD_ORIGIN)
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", PROD_ORIGIN)
    monkeypatch.setenv("EMAIL_BACKEND", "smtp")
    monkeypatch.setenv("SMTP_SECURITY", "starttls")
    monkeypatch.setenv(
        "AUTH_TOKEN_PEPPER",
        "synthetic-production-secret-at-least-32-characters",
    )
    auth_settings.cache_clear()
    try:
        yield auth_settings()
    finally:
        auth_settings.cache_clear()


def test_proxy_headers_allows_https_origin_at_portal_boundary(production_auth_env) -> None:
    """With ProxyHeadersMiddleware, X-Forwarded-Proto: https satisfies portal_boundary."""
    assert production_auth_env.environment == "production"
    assert production_auth_env.allowed_origins == (PROD_ORIGIN,)

    wrapped_app = ProxyHeadersMiddleware(app, trusted_hosts="*")
    client = TestClient(wrapped_app, base_url=HTTP_BASE_URL)
    response = client.post(
        "/auth/login",
        json={},
        headers={
            "Host": PROD_HOST,
            "X-Forwarded-Proto": "https",
            "Origin": PROD_ORIGIN,
        },
    )

    assert response.status_code != 403
    assert response.status_code == 400
    assert response.json() == {"detail": "invalid_auth_request"}
    assert response.headers.get("cache-control") == "no-store"


def test_without_proxy_headers_rejects_forwarded_https_origin(production_auth_env) -> None:
    """Without ProxyHeadersMiddleware, plain HTTP base_url is rejected by portal_boundary."""
    client = TestClient(app, base_url=HTTP_BASE_URL)
    response = client.post(
        "/auth/login",
        json={},
        headers={
            "Host": PROD_HOST,
            "X-Forwarded-Proto": "https",
            "Origin": PROD_ORIGIN,
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "origin_rejected"}


def test_proxy_headers_still_rejects_mismatched_origin(production_auth_env) -> None:
    """Even with ProxyHeadersMiddleware, an untrusted Origin header is rejected with 403."""
    wrapped_app = ProxyHeadersMiddleware(app, trusted_hosts="*")
    client = TestClient(wrapped_app, base_url=HTTP_BASE_URL)
    response = client.post(
        "/auth/login",
        json={},
        headers={
            "Host": PROD_HOST,
            "X-Forwarded-Proto": "https",
            "Origin": "https://evil.example",
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "origin_rejected"}


def _port_matches(entry: Any, expected: str) -> bool:
    if isinstance(entry, str):
        return entry.strip() == expected or entry.strip().endswith(f":{expected}")
    if isinstance(entry, dict):
        parts = expected.split(":")
        if len(parts) == 3:
            host_ip, published, target = parts
            return (
                str(entry.get("host_ip", "")) == host_ip
                and str(entry.get("published", "")) == published
                and str(entry.get("target", "")) == target
            )
        if len(parts) == 2:
            published, target = parts
            return (
                str(entry.get("published", "")) == published
                and str(entry.get("target", "")) == target
            )
    return False


def test_dockerfile_production_contract() -> None:
    dockerfile = ROOT / "Dockerfile"
    assert dockerfile.is_file(), "Expected Dockerfile at repository root"
    text = dockerfile.read_text(encoding="utf-8")

    assert "python:3.11-slim-bookworm" in text
    assert "frontend-builder" in text
    assert "SERVE_REACT_FRONTEND=true" in text
    assert "requirements-portal.txt" in text
    assert "requirements-lock.txt" in text
    assert re.search(r"playwright\s+install\s+--with-deps\s+chrome\b", text)

    user_directives = re.findall(r"(?im)^\s*USER\s+(\S+)", text)
    assert user_directives, "Dockerfile must declare a non-root USER"
    final_user = user_directives[-1].split(":")[0].lower()
    assert final_user not in {"root", "0"}, f"Final USER must be non-root, got {user_directives[-1]}"

    assert "uvicorn" in text
    assert "--proxy-headers" in text


def test_dockerignore_excludes_secrets_and_artifacts() -> None:
    dockerignore = ROOT / ".dockerignore"
    assert dockerignore.is_file(), "Expected .dockerignore at repository root"
    entries = {
        line.strip()
        for line in dockerignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }

    assert ".env" in entries
    assert ".env.*" in entries
    assert "*.pem" in entries
    assert "backups/" in entries or "backups" in entries
    assert ".git" in entries or ".git/" in entries


def test_docker_compose_prod_contract() -> None:
    compose_path = ROOT / "docker-compose.prod.yml"
    assert compose_path.is_file(), "Expected docker-compose.prod.yml at repository root"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)

    services = data.get("services")
    assert isinstance(services, dict)
    for name in ("db", "app", "caddy"):
        assert name in services, f"Missing service '{name}' in docker-compose.prod.yml"

    db_service = services["db"]
    assert db_service.get("image") == "pgvector/pgvector:pg16", (
        "db service must use pgvector/pgvector:pg16 for 1024d HNSW vector search"
    )
    assert not db_service.get("ports"), "db service must not expose host ports"

    app_service = services["app"]
    app_ports = app_service.get("ports") or []
    assert any(_port_matches(p, "127.0.0.1:8000:8000") for p in app_ports), (
        "app service must bind 127.0.0.1:8000:8000"
    )
    assert app_service.get("shm_size"), "app service must configure shm_size for Chromium"
    assert app_service["environment"]["SERVE_REACT_FRONTEND"] == "false"

    caddy_service = services["caddy"]
    caddy_ports = caddy_service.get("ports") or []
    assert any(_port_matches(p, "80:80") for p in caddy_ports), "caddy must expose 80:80"
    assert any(_port_matches(p, "443:443") for p in caddy_ports), "caddy must expose 443:443"


def test_caddyfile_contract() -> None:
    caddyfile = ROOT / "deploy" / "Caddyfile"
    assert caddyfile.is_file(), "Expected deploy/Caddyfile"
    text = caddyfile.read_text(encoding="utf-8")

    assert re.search(r"reverse_proxy\s+app:8000\b", text)
    assert "PUBLIC_DOMAIN" in text


def test_cd_azure_workflow_contract() -> None:
    workflow_path = ROOT / ".github" / "workflows" / "cd-azure.yml"
    assert workflow_path.is_file(), "Expected .github/workflows/cd-azure.yml"
    raw_text = workflow_path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(raw_text)
    assert isinstance(workflow, dict)

    # PyYAML 1.1 parses bare 'on:' as boolean True.
    triggers = workflow.get("on") if "on" in workflow else workflow.get(True)
    if isinstance(triggers, dict):
        assert "workflow_dispatch" in triggers
    elif isinstance(triggers, list):
        assert "workflow_dispatch" in triggers
    else:
        assert triggers == "workflow_dispatch"

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and jobs

    unsafe_interpolation = re.compile(
        r"\$\{\{\s*(?:github\.event\.inputs|inputs|secrets)\.",
        re.IGNORECASE,
    )
    run_blocks: list[str] = []
    env_values: list[str] = []

    def _collect_env(env_obj: Any) -> None:
        if isinstance(env_obj, dict):
            for value in env_obj.values():
                if isinstance(value, str):
                    env_values.append(value)

    _collect_env(workflow.get("env"))

    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        _collect_env(job.get("env"))
        for step in job.get("steps") or []:
            if not isinstance(step, dict):
                continue
            _collect_env(step.get("env"))
            run_script = step.get("run")
            if isinstance(run_script, str):
                assert not unsafe_interpolation.search(run_script), (
                    "cd-azure.yml must pass secrets/inputs via env:, not raw ${{ ... }} in run:"
                )
                run_blocks.append(run_script)

    combined_runs = "\n".join(run_blocks)
    assert any(unsafe_interpolation.search(v) for v in env_values), (
        "cd-azure.yml should pass secrets/inputs through env: mappings"
    )
    assert re.search(r"migrate\b[^\n]*\bupgrade\b", combined_runs), (
        "cd-azure.yml must run migrate upgrade"
    )
    assert "publish_catalogs" in combined_runs, "cd-azure.yml must run publish_catalogs"
    assert "/ready/details" in combined_runs, "cd-azure.yml must verify /ready/details"
    assert "rollback" in raw_text.lower(), "cd-azure.yml must include rollback handling"

    run_compose_lines = [
        line.strip()
        for line in combined_runs.splitlines()
        if re.search(r"\bdocker\s+compose\b[^\n]*\brun\b", line)
    ]
    assert run_compose_lines, "cd-azure.yml must run compose migration/catalog commands"
    for line in run_compose_lines:
        assert re.search(r"(?:^|\s)-T(?:\s|$)", line), (
            f"docker compose run inside SSH heredoc must pass -T: {line}"
        )
        assert "< /dev/null" in line, (
            f"docker compose run inside SSH heredoc must redirect stdin from /dev/null: {line}"
        )


def test_react_frontend_default_unset_serves_legacy_index(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERVE_REACT_FRONTEND", raising=False)
    monkeypatch.delenv("REACT_FRONTEND_DIST", raising=False)

    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert "/static/theme.js" in resp.text

    assert client.get("/assets/app.js").status_code == 404
    assert client.get("/fonts/test.woff2").status_code == 404
    assert client.get("/favicon.svg").status_code == 404


def test_react_frontend_enabled_serves_dist_and_blocks_traversal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "fonts").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><div id='root'>react-spa</div>", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (dist_dir / "fonts" / "test.woff2").write_bytes(b"wOF2test")
    (dist_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    monkeypatch.setenv("SERVE_REACT_FRONTEND", "true")
    monkeypatch.setenv("REACT_FRONTEND_DIST", str(dist_dir))

    client = TestClient(app)

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert index_resp.headers.get("cache-control") == "no-store"
    assert "react-spa" in index_resp.text

    asset_resp = client.get("/assets/app.js")
    assert asset_resp.status_code == 200
    assert "immutable" in (asset_resp.headers.get("cache-control") or "")
    assert "console.log('ok');" in asset_resp.text

    font_resp = client.get("/fonts/test.woff2")
    assert font_resp.status_code == 200
    assert "immutable" in (font_resp.headers.get("cache-control") or "")
    assert font_resp.content == b"wOF2test"

    favicon_resp = client.get("/favicon.svg")
    assert favicon_resp.status_code == 200
    assert "max-age=86400" in (favicon_resp.headers.get("cache-control") or "")

    assert client.get("/assets/%2e%2e/secret.txt").status_code == 404
    assert client.get("/assets/sub/%2e%2e/%2e%2e/%2e%2e/secret.txt").status_code == 404
    assert client.get("/fonts/%2e%2e/%2e%2e/secret.txt").status_code == 404
