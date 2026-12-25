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


CLOUDFLARE_IPV4_CIDRS = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
)
CLOUDFLARE_IPV6_CIDRS = (
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)


def test_caddyfile_contract() -> None:
    caddyfile = ROOT / "deploy" / "Caddyfile"
    assert caddyfile.is_file(), "Expected deploy/Caddyfile"
    text = caddyfile.read_text(encoding="utf-8")

    assert re.search(r"reverse_proxy\s+app:8000\b", text)
    assert "PUBLIC_DOMAIN" in text

    # Cloudflare-only origin enforcement
    non_cf_match = re.search(r"@non_cloudflare\s+not\s+remote_ip\s+([^\n]+)", text)
    assert non_cf_match is not None, "Caddyfile must define @non_cloudflare not remote_ip matcher"
    cf_tokens = set(non_cf_match.group(1).split())
    for cidr in (*CLOUDFLARE_IPV4_CIDRS, *CLOUDFLARE_IPV6_CIDRS):
        assert cidr in cf_tokens, f"Missing Cloudflare CIDR {cidr!r} in @non_cloudflare"
    assert re.search(r"^\s*abort\s+@non_cloudflare\b", text, re.MULTILINE)

    # Public blocking of API docs and internal readiness details
    blocked_match = re.search(r"@blocked_public\s+path\s+([^\n]+)", text)
    assert blocked_match is not None, "Caddyfile must define @blocked_public path matcher"
    blocked_paths = set(blocked_match.group(1).split())
    for endpoint in ("/docs", "/docs/*", "/redoc", "/redoc/*", "/openapi.json", "/ready/details"):
        assert endpoint in blocked_paths, f"Missing {endpoint!r} in @blocked_public"
    assert re.search(r"^\s*respond\s+@blocked_public\s+404\b", text, re.MULTILINE)

    # Obsolete @api_docs matcher must be removed
    assert "@api_docs" not in text, "Caddyfile must not define obsolete @api_docs matcher"

    # Security headers contract (HSTS, clickjacking, MIME sniffing, referrer)
    assert 'Strict-Transport-Security "max-age=31536000; includeSubDomains"' in text
    assert "X-Content-Type-Options nosniff" in text
    assert "Referrer-Policy strict-origin-when-cross-origin" in text
    assert "X-Frame-Options DENY" in text

    # Internal import-map hash header must be stripped after CSP interpolation in route{}
    strip_pos = text.find("header -X-CSP-Import-Map")
    app_csp_match = re.search(r'header\s+@app_pages\s+>Content-Security-Policy\s+"([^"]+)"', text)
    pdf_csp_match = re.search(r'header\s+@pdf_docs\s+>Content-Security-Policy\s+"([^"]+)"', text)
    assert strip_pos != -1, "Caddyfile must strip internal X-CSP-Import-Map response header"
    assert app_csp_match is not None, "Caddyfile must define @app_pages Content-Security-Policy"
    assert pdf_csp_match is not None, "Caddyfile must define @pdf_docs Content-Security-Policy"
    assert strip_pos < app_csp_match.start(), (
        "header -X-CSP-Import-Map must wrap @app_pages CSP so Caddy defers deletion after interpolation"
    )

    # Inline PDF routes must be matched by @pdf_docs and excluded from @app_pages
    assert re.search(r"@pdf_docs\s+path\b[^\n]*/hus/sources/\*", text)
    assert re.search(r"@pdf_docs\s+path\b[^\n]*/academic-policy/vnu-3626-2022", text)
    assert re.search(r"@app_pages\s+not\s+path\s+/hus/sources/\*\s+/academic-policy/vnu-3626-2022\b", text)

    # Exact policies: any added or loosened source must be reviewed here.
    # Cloudflare injects its analytics beacon, which reports to same-origin /cdn-cgi/rum.
    assert app_csp_match.group(1).split("; ") == [
        "default-src 'self'",
        "script-src 'self' https://challenges.cloudflare.com https://static.cloudflareinsights.com "
        "{http.response.header.X-CSP-Import-Map}",
        "style-src 'self'",
        "style-src-attr 'unsafe-inline'",
        "font-src 'self'",
        "img-src 'self' data: blob:",
        "connect-src 'self' https://challenges.cloudflare.com",
        "worker-src 'none'",
        "object-src 'none'",
        "frame-src https://challenges.cloudflare.com",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    ]
    assert pdf_csp_match.group(1).split("; ") == [
        "default-src 'none'",
        "style-src 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "object-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ]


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

    exec_compose_lines = [
        line.strip()
        for line in combined_runs.splitlines()
        if re.search(r"\bdocker\s+compose\b[^\n]*\bexec\b", line)
    ]
    assert exec_compose_lines, "cd-azure.yml must exec Caddy verification/reload commands"
    for line in exec_compose_lines:
        assert re.search(r"(?:^|\s)-T(?:\s|$)", line), (
            f"docker compose exec inside SSH heredoc must pass -T: {line}"
        )
        assert "< /dev/null" in line, (
            f"docker compose exec inside SSH heredoc must redirect stdin from /dev/null: {line}"
        )


def test_cd_azure_caddy_validation_reload_and_rollback_contract() -> None:
    """Issue #245: Validate host Caddyfile, verify container sha256, recreate stale bind --no-deps, reload on deploy & rollback."""
    workflow_path = ROOT / ".github" / "workflows" / "cd-azure.yml"
    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    deploy_steps = workflow["jobs"]["deploy-azure"]["steps"]
    deploy_script = next(
        step["run"]
        for step in deploy_steps
        if isinstance(step, dict) and isinstance(step.get("run"), str) and "REMOTE_EOF" in step["run"]
    )

    # Prerequisite check includes sha256sum
    assert re.search(r"for\s+cmd\s+in\b[^\n]*\bsha256sum\b", deploy_script)

    # Helper function exists and validates host Caddyfile, checks sha256, recreates only caddy --no-deps on stale bind, and reloads
    sync_match = re.search(
        r"^(?P<indent>[ \t]*)sync_caddy_config\(\)\s*\{(?P<body>.*?)\n(?P=indent)\}",
        deploy_script,
        re.DOTALL | re.MULTILINE,
    )
    assert sync_match is not None, "cd-azure.yml must define sync_caddy_config()"
    sync_body = sync_match.group("body")

    assert 'host_caddyfile="deploy/Caddyfile"' in sync_body
    assert 'container_caddyfile="/etc/caddy/Caddyfile"' in sync_body
    assert re.search(
        r"docker\s+compose\s+-f\s+docker-compose\.prod\.yml\s+run\s+--rm\s+-T\s+--no-deps\s+caddy\s+caddy\s+validate\s+--config\s+\"\$container_caddyfile\"\s+--adapter\s+caddyfile\s+<\s*/dev/null",
        sync_body,
    ), "sync_caddy_config must validate host Caddyfile in an ephemeral --no-deps caddy container"
    assert 'sha256sum "$host_caddyfile"' in sync_body
    assert re.search(
        r"docker\s+compose\s+-f\s+docker-compose\.prod\.yml\s+exec\s+-T\s+caddy\s+sha256sum\s+\"\$container_caddyfile\"\s+<\s*/dev/null",
        sync_body,
    ), "sync_caddy_config must read sha256 of /etc/caddy/Caddyfile inside running caddy container"

    recreate_matches = re.findall(
        r"docker\s+compose\s+-f\s+docker-compose\.prod\.yml\s+up\s+-d\s+--force-recreate\s+--no-deps\s+([^\n<]+)",
        sync_body,
    )
    assert recreate_matches, "sync_caddy_config must recreate caddy with --force-recreate --no-deps when bind is stale"
    for services_arg in recreate_matches:
        assert services_arg.strip() == "caddy", (
            f"Stale-bind recreate must target only caddy, got: {services_arg!r}"
        )

    assert sync_body.count('"$container_sha" != "$host_sha"') >= 2, (
        "sync_caddy_config must check sha256 before recreate and re-verify after recreate"
    )
    assert re.search(
        r"docker\s+compose\s+-f\s+docker-compose\.prod\.yml\s+exec\s+-T\s+caddy\s+caddy\s+validate\s+--config\s+\"\$container_caddyfile\"\s+--adapter\s+caddyfile\s+<\s*/dev/null",
        sync_body,
    ), "sync_caddy_config must validate /etc/caddy/Caddyfile inside caddy before reload"
    assert re.search(
        r"docker\s+compose\s+-f\s+docker-compose\.prod\.yml\s+exec\s+-T\s+caddy\s+caddy\s+reload\s+--config\s+\"\$container_caddyfile\"\s+--adapter\s+caddyfile\s+<\s*/dev/null",
        sync_body,
    ), "sync_caddy_config must reload validated configuration inside caddy"
    assert "ERROR:" in sync_body and "return 1" in sync_body

    # Rollback path must also validate/verify/reload Caddyfile and fail visibly
    rollback_match = re.search(
        r"^(?P<indent>[ \t]*)rollback_deploy\(\)\s*\{(?P<body>.*?)\n(?P=indent)\}",
        deploy_script,
        re.DOTALL | re.MULTILINE,
    )
    assert rollback_match is not None, "cd-azure.yml must define rollback_deploy()"
    assert sync_match.end() < rollback_match.start(), (
        "sync_caddy_config() must be defined before rollback_deploy()"
    )
    rollback_body = rollback_match.group("body")
    assert re.search(r"(?m)^\s*exit\s+1\s*$", rollback_body), "rollback_deploy() must exit 1"
    up_pos_rb = rollback_body.find("up -d --remove-orphans app caddy")
    sync_pos_rb = rollback_body.find('sync_caddy_config "rollback"')
    assert up_pos_rb != -1 and sync_pos_rb > up_pos_rb, (
        "rollback_deploy() must invoke sync_caddy_config after restarting app and caddy"
    )
    assert "ERROR:" in rollback_body[sync_pos_rb:], (
        "rollback_deploy() must log a visible ERROR if post-rollback Caddy sync fails"
    )

    # Deploy path must invoke sync_caddy_config with rollback on failure before HTTPS healthcheck
    post_rollback_script = deploy_script[rollback_match.end() :]
    up_pos_deploy = post_rollback_script.find("up -d --remove-orphans app caddy")
    sync_pos_deploy = post_rollback_script.find('sync_caddy_config "deploy" || rollback_deploy')
    https_pos_deploy = post_rollback_script.find("HTTPS_HEALTHY=0")
    assert up_pos_deploy != -1
    assert sync_pos_deploy > up_pos_deploy, (
        "deploy path must run sync_caddy_config 'deploy' || rollback_deploy after up -d app caddy"
    )
    assert https_pos_deploy > sync_pos_deploy, (
        "deploy path must complete Caddy validation/reload before HTTPS healthcheck"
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


def test_admin_password_strength_policy_vd3() -> None:
    """VĐ3: Admin password policy enforces >=12 chars, complexity/passphrase, denylist, and identifier check."""
    from app.auth.security import AuthFailure, password_hash, validate_password_strength

    weak_samples = [
        "",
        "Ab9!xy",  # < 12 chars (old boundary)
        "Ab9!xy12345",  # 11 chars
        "   Ab9!xy12   ",  # trimmed < 12 chars
        "Password1234",  # common denylist
        "Admin@123456",  # common denylist
        "123456789012",  # sequential digits
        "abcdefghijkl",  # sequential lowercase
        "qwertyuiopas",  # keyboard run
        "Aa1!Aa1!Aa1!",  # repeated pattern / low unique chars
        "onlylowercaseletters",  # single class
        "A" * 129,  # > 128 chars
    ]
    for sample in weak_samples:
        with pytest.raises(AuthFailure) as exc:
            validate_password_strength(sample)
        assert exc.value.code == "weak_password", f"Expected weak_password for {sample!r}"

    # Must reject passwords containing username or email / email local-part
    with pytest.raises(AuthFailure) as exc:
        validate_password_strength("Super-Admin2099!", identifiers=("admin@sohoctap.test",))
    assert exc.value.code == "weak_password"

    with pytest.raises(AuthFailure) as exc:
        validate_password_strength("My_sysadmin_99!", identifiers=("sysadmin",))
    assert exc.value.code == "weak_password"

    # Strong 12-char password (>= 3 character classes) and strong >= 16-char passphrase are accepted
    validate_password_strength("Ab9!xyZ7#qLm", identifiers=("admin@sohoctap.test", "sysadmin"))
    validate_password_strength("Another strong synthetic password phrase!", identifiers=("admin@sohoctap.test",))
    encoded = password_hash("Ab9!xyZ7#qLm", identifiers=("admin@sohoctap.test",))
    assert encoded.startswith("$argon2id$")


def test_resolve_client_ip_and_throttle_trusted_proxy_vd2(
    production_auth_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VĐ2: Trust CF-Connecting-IP / X-Forwarded-For only from trusted proxies; ignore direct spoofing."""
    import asyncio
    from types import SimpleNamespace

    from app.api import auth as auth_api

    def _fake_request(peer_host: str, headers: dict[str, str] | None = None):
        lowered = {k.lower(): v for k, v in (headers or {}).items()}
        return SimpleNamespace(
            client=SimpleNamespace(host=peer_host),
            headers=lowered,
            state=SimpleNamespace(),
        )

    # 1. Trusted proxy (Caddy Docker private IP) + CF-Connecting-IP -> uses CF-Connecting-IP
    req_cf = _fake_request(
        "172.18.0.3",
        {"CF-Connecting-IP": "198.51.100.42", "X-Forwarded-For": "203.0.113.9, 172.18.0.3"},
    )
    assert auth_api.resolve_client_ip(req_cf) == "198.51.100.42"

    # 2. Trusted proxy + X-Forwarded-For only -> rightmost untrusted hop
    req_xff = _fake_request(
        "10.0.0.5",
        {"X-Forwarded-For": "203.0.113.1, 198.51.100.77, 172.18.0.3"},
    )
    assert auth_api.resolve_client_ip(req_xff) == "198.51.100.77"

    # 3. Direct untrusted client spoofing CF-Connecting-IP & X-Forwarded-For -> ignored!
    req_spoof = _fake_request(
        "203.0.113.55",
        {"CF-Connecting-IP": "198.51.100.1", "X-Forwarded-For": "198.51.100.2"},
    )
    assert auth_api.resolve_client_ip(req_spoof) == "203.0.113.55"

    # 4. Trusted proxy sending malformed CF-Connecting-IP -> falls back safely to XFF
    req_bad_cf = _fake_request(
        "127.0.0.1",
        {"CF-Connecting-IP": "not-an-ip", "X-Forwarded-For": "198.51.100.88"},
    )
    assert auth_api.resolve_client_ip(req_bad_cf) == "198.51.100.88"

    # 5. throttle() applies tightened login/vnu_login defaults and passes resolved IP
    calls: list[tuple[str, str, int, int]] = []
    monkeypatch.setattr(
        auth_api.repository,
        "rate",
        lambda scope, key, limit, window: calls.append((scope, key, limit, window)),
    )
    asyncio.run(auth_api.throttle(req_cf, "login", "admin@sohoctap.test"))
    assert calls == [
        ("login:ip", "198.51.100.42", 24, 900),
        ("login:account", "admin@sohoctap.test", 8, 900),
    ]

    calls.clear()
    asyncio.run(auth_api.throttle(req_spoof, "vnu_login", "23001234"))
    assert calls == [
        ("vnu_login:ip", "203.0.113.55", 24, 900),
        ("vnu_login:account", "23001234", 8, 900),
    ]


def test_auth_settings_validates_trusted_proxies_and_rate_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VĐ2: Invalid AUTH_TRUSTED_PROXIES CIDR or rate-limit values fail fast at config load."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "synthetic-test-secret-at-least-32-characters")
    monkeypatch.setenv("AUTH_TRUSTED_PROXIES", "127.0.0.1/32, 173.245.48.0/20")
    monkeypatch.setenv("AUTH_LOGIN_RATE_LIMIT", "6")
    monkeypatch.setenv("AUTH_VNU_LOGIN_RATE_LIMIT", "5")
    auth_settings.cache_clear()
    try:
        cfg = auth_settings()
        assert cfg.trusted_proxy_cidrs == ("127.0.0.1/32", "173.245.48.0/20")
        assert cfg.login_rate_limit == 6
        assert cfg.vnu_login_rate_limit == 5

        monkeypatch.setenv("AUTH_TRUSTED_PROXIES", "not-a-cidr")
        auth_settings.cache_clear()
        with pytest.raises(RuntimeError, match="AUTH_TRUSTED_PROXIES"):
            auth_settings()
    finally:
        auth_settings.cache_clear()


def test_admin_totp_rfc6238_vectors_encryption_backup_codes_and_qr_vd1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VĐ1: RFC 6238 Appendix B test vectors, replay check, AES-256-GCM AAD, backup codes, and local QR SVG."""
    import base64

    from app.auth.qr import qr_svg_data_url
    from app.auth.security import (
        AuthFailure,
        backup_code_digest,
        decrypt_totp_secret,
        encrypt_totp_secret,
        generate_backup_codes,
        generate_totp_secret,
        totp_code,
        totp_provisioning_uri,
        verify_totp_code,
    )

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "synthetic-test-secret-at-least-32-characters")
    monkeypatch.setenv("AUTH_TOTP_ENCRYPTION_KEY", "synthetic-totp-aes-gcm-key-at-least-32-chars")
    auth_settings.cache_clear()
    try:
        # Official RFC 6238 Appendix B SHA-1 vectors (secret = b"12345678901234567890")
        rfc_secret = base64.b32encode(b"12345678901234567890").decode("ascii").rstrip("=")
        vectors = [
            (59, "287082"),
            (1111111109, "081804"),
            (1111111111, "050471"),
            (1234567890, "005924"),
            (2000000000, "279037"),
        ]
        for timestamp, expected in vectors:
            assert totp_code(rfc_secret, for_time=timestamp) == expected

        # Verify drift window (+/- 1 step) and anti-replay protection
        step = verify_totp_code(rfc_secret, "005924", for_time=1234567890)
        assert step == 1234567890 // 30
        assert verify_totp_code(rfc_secret, "005924", for_time=1234567890 + 30) == step
        assert verify_totp_code(rfc_secret, "005924", for_time=1234567890, last_used_step=step) is None
        assert verify_totp_code(rfc_secret, "000000", for_time=1234567890) is None

        # Secret generation + AES-256-GCM encryption bound to account_id via AAD
        secret = generate_totp_secret()
        assert len(secret) == 32
        encrypted = encrypt_totp_secret(secret, account_id="acct-1")
        assert encrypted.startswith("v1:") and secret not in encrypted
        assert decrypt_totp_secret(encrypted, account_id="acct-1") == secret
        with pytest.raises(AuthFailure) as wrong_aad:
            decrypt_totp_secret(encrypted, account_id="acct-2")
        assert wrong_aad.value.code == "totp_invalid_state"

        # Backup codes: 10 unique XXXX-XXXX codes, case/hyphen insensitive digest bound to account
        codes = generate_backup_codes()
        assert len(codes) == 10 and len(set(codes)) == 10
        assert all(re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", c) for c in codes)
        d1 = backup_code_digest(codes[0], account_id="acct-1")
        d2 = backup_code_digest(codes[0].replace("-", "").lower(), account_id="acct-1")
        d_other = backup_code_digest(codes[0], account_id="acct-2")
        assert d1 is not None and d1 == d2 and d1 != d_other

        # Provisioning URI + local CSP-safe SVG QR data URL
        uri = totp_provisioning_uri(secret, "admin@sohoctap.test")
        assert uri.startswith("otpauth://totp/") and f"secret={secret}" in uri
        data_url = qr_svg_data_url(uri)
        assert data_url.startswith("data:image/svg+xml;base64,")
        svg = base64.b64decode(data_url.split(",", 1)[1]).decode("utf-8")
        assert svg.startswith("<svg ") and svg.endswith("</svg>")
    finally:
        auth_settings.cache_clear()


def test_lockout_backoff_schedule_and_turnstile_verification_vd5(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VĐ5: Progressive backoff/lockout schedule, Turnstile config guard, and offline mocked siteverify."""
    import asyncio
    from types import SimpleNamespace

    import httpx
    from fastapi import HTTPException

    from app.auth import turnstile
    from app.auth.security import lockout_backoff_seconds

    assert [lockout_backoff_seconds(n) for n in (0, 1, 2, 3, 4, 5, 6)] == [0, 0, 0, 5, 15, 900, 900]
    assert lockout_backoff_seconds(5, threshold=6, max_lockout=600) == 45
    assert lockout_backoff_seconds(6, threshold=6, max_lockout=600) == 600

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "synthetic-test-secret-at-least-32-characters")
    monkeypatch.delenv("CLOUDFLARE_TURNSTILE_SITE_KEY", raising=False)
    monkeypatch.delenv("CLOUDFLARE_TURNSTILE_SECRET_KEY", raising=False)
    auth_settings.cache_clear()
    try:
        # Disabled by default -> verify_turnstile is a no-op
        assert auth_settings().turnstile_enabled is False
        asyncio.run(turnstile.verify_turnstile(None, remote_ip="198.51.100.10"))

        # Partial config must fail fast
        monkeypatch.setenv("CLOUDFLARE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA")
        auth_settings.cache_clear()
        with pytest.raises(RuntimeError, match="CLOUDFLARE_TURNSTILE"):
            auth_settings()

        # Enabled with both keys
        monkeypatch.setenv("CLOUDFLARE_TURNSTILE_SECRET_KEY", "1x0000000000000000000000000000000AA")
        auth_settings.cache_clear()
        assert auth_settings().turnstile_enabled is True

        # Missing token -> 400 turnstile_required
        with pytest.raises(HTTPException) as missing:
            asyncio.run(turnstile.verify_turnstile("", remote_ip="198.51.100.10"))
        assert missing.value.status_code == 400 and missing.value.detail == "turnstile_required"

        # Mocked httpx.AsyncClient for pass / fail / transport error
        outcome = {"status": 200, "json": {"success": True}, "raise": False}
        captured = {}

        class _FakeClient:
            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, url, data=None):
                captured["url"] = url
                captured["data"] = data
                if outcome["raise"]:
                    raise httpx.ConnectTimeout("timeout")
                return SimpleNamespace(status_code=outcome["status"], json=lambda: outcome["json"])

        monkeypatch.setattr(turnstile.httpx, "AsyncClient", _FakeClient)

        asyncio.run(turnstile.verify_turnstile("valid-token", remote_ip="198.51.100.10"))
        assert captured["data"]["response"] == "valid-token"
        assert captured["data"]["remoteip"] == "198.51.100.10"

        outcome["json"] = {"success": False, "error-codes": ["invalid-input-response"]}
        with pytest.raises(HTTPException) as failed:
            asyncio.run(turnstile.verify_turnstile("bad-token", remote_ip="198.51.100.10"))
        assert failed.value.status_code == 403 and failed.value.detail == "turnstile_failed"

        outcome["raise"] = True
        with pytest.raises(HTTPException) as unavailable:
            asyncio.run(turnstile.verify_turnstile("any-token", remote_ip="198.51.100.10"))
        assert unavailable.value.status_code == 503 and unavailable.value.detail == "turnstile_unavailable"
    finally:
        auth_settings.cache_clear()


def test_audit_event_sanitizers_and_ip_digest_vd6(monkeypatch: pytest.MonkeyPatch) -> None:
    """VĐ6: Audit IP/UA/failure_reason sanitizers normalize inputs safely and bind HMAC ip_digest."""
    from app.auth.security import (
        audit_ip_digest,
        sanitize_client_ip,
        sanitize_failure_reason,
        sanitize_user_agent,
    )

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "synthetic-test-secret-at-least-32-characters")
    auth_settings.cache_clear()
    try:
        assert sanitize_client_ip("198.51.100.42") == "198.51.100.42"
        assert sanitize_client_ip("[2001:0db8::1]") == "2001:db8::1"
        assert sanitize_client_ip("unknown") is None
        assert sanitize_client_ip("   ") is None

        d1 = audit_ip_digest("[::1]")
        d2 = audit_ip_digest("::1")
        assert d1 is not None and len(d1) == 64 and d1 == d2
        assert audit_ip_digest("unknown") is None

        ua = sanitize_user_agent("Mozilla/5.0\r\nInjected: bad\t  " + "x" * 300)
        assert ua is not None and len(ua) == 256
        assert "\r" not in ua and "\n" not in ua and "\t" not in ua
        assert sanitize_user_agent("   \x00\n  ") is None

        assert sanitize_failure_reason("Invalid_Login!!") == "invalid_login"
        assert sanitize_failure_reason("account_locked") == "account_locked"
        assert sanitize_failure_reason("   ") is None
    finally:
        auth_settings.cache_clear()


def test_summarize_user_agent_for_session_devices_vd6() -> None:
    """VĐ6 (P2): Device summary helper produces concise Browser · OS labels cleanly."""
    from app.auth.security import summarize_user_agent

    assert summarize_user_agent(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"
    ) == "Chrome · Windows"
    assert summarize_user_agent(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0"
    ) == "Edge · Windows"
    assert summarize_user_agent(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
    ) == "Safari · iOS"
    assert summarize_user_agent(
        "Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0"
    ) == "Firefox · Linux"
    assert summarize_user_agent(None) == "Unknown device"


def test_admin_login_alert_email_builder_escapes_html_and_respects_fake_backend_vd6(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VĐ6 (P2): Admin login alert message escapes untrusted UA in HTML and stays offline-safe on fake backend."""
    from app.auth.mail import build_admin_login_alert_message, send_admin_login_alert

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", "synthetic-test-secret-at-least-32-characters")
    monkeypatch.setenv("EMAIL_BACKEND", "fake")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://se-project-hus.app")
    auth_settings.cache_clear()
    try:
        msg = build_admin_login_alert_message(
            "admin@sohoctap.test",
            client_ip="198.51.100.77",
            device_label="Safari · iOS",
            user_agent="Safari <script>alert(1)</script>",
            login_time_utc="2026-12-10 11:20:00 UTC",
            reason="new_ip_and_device",
        )
        assert msg["To"] == "admin@sohoctap.test"
        assert "admin" in msg["Subject"].lower()
        plain = msg.get_body(preferencelist=("plain",)).get_content()
        html = msg.get_body(preferencelist=("html",)).get_content()
        assert "198.51.100.77" in plain and "Safari · iOS" in plain
        assert "https://se-project-hus.app/#admin/users" in plain
        assert "<script>" not in html and "&lt;script&gt;" in html

        # Fake backend returns cleanly without touching SMTP
        send_admin_login_alert(
            "admin@sohoctap.test",
            client_ip="198.51.100.77",
            device_label="Safari · iOS",
            user_agent="Safari",
            login_time_utc="2026-12-10 11:20:00 UTC",
            reason="new_ip",
        )
    finally:
        auth_settings.cache_clear()


def test_security_scan_workflow_contract() -> None:
    """P2 #9: Automated CI security scan workflow defines Bandit SAST and dependency CVE auditing."""
    workflow_path = ROOT / ".github" / "workflows" / "security-scan.yml"
    assert workflow_path.is_file(), "Expected .github/workflows/security-scan.yml"
    raw = workflow_path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(raw)
    assert isinstance(workflow, dict)

    assert workflow.get("permissions") == {"contents": "read"}
    triggers = workflow.get("on") if "on" in workflow else workflow.get(True)
    assert isinstance(triggers, dict)
    assert {"push", "pull_request", "schedule", "workflow_dispatch"} <= set(triggers)

    jobs = workflow.get("jobs") or {}
    assert {"bandit_sast", "dependency_audit"} <= set(jobs)
    assert "python -m bandit -r app --severity-level high --confidence-level high" in raw
    assert "python -m pip_audit -r requirements-lock.txt" in raw
    assert "npm --prefix frontend audit" in raw


def test_generate_temporary_password_and_admin_username_validation() -> None:
    """Admin creation helpers generate strong >=16-char passwords and validate optional usernames."""
    from app.auth.security import (
        AuthFailure,
        generate_temporary_password,
        validate_admin_username,
        validate_password_strength,
    )

    temp = generate_temporary_password(20, identifiers=("newadmin@sohoctap.test", "new-admin"))
    assert len(temp) == 20
    validate_password_strength(temp, identifiers=("newadmin@sohoctap.test", "new-admin"))

    assert validate_admin_username("admin-ctdt") == "admin-ctdt"
    assert validate_admin_username("  ops_01.hus  ") == "ops_01.hus"
    for bad in ("ab", "has space", "vnu:12345", "local:abc", "bad@name", "23001234", "2300-1234"):
        with pytest.raises(AuthFailure) as exc:
            validate_admin_username(bad)
        assert exc.value.code == "invalid_username"


def test_fastapi_docs_kwargs_and_production_docs_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production disables Swagger UI, ReDoc, and OpenAPI JSON; local/test keep defaults."""
    from fastapi import FastAPI

    from app.main import _fastapi_docs_kwargs

    assert _fastapi_docs_kwargs("production") == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }
    assert _fastapi_docs_kwargs("local") == {}
    assert _fastapi_docs_kwargs("test") == {}

    monkeypatch.setenv("APP_ENV", "production")
    assert _fastapi_docs_kwargs() == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }

    monkeypatch.setenv("APP_ENV", "test")
    assert _fastapi_docs_kwargs() == {}

    prod_app = FastAPI(**_fastapi_docs_kwargs("production"))
    client = TestClient(prod_app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, f"Expected 404 for {path} in production"


def test_hus_demo_disables_openapi_and_docs() -> None:
    """Standalone HUS demo app disables /docs, /redoc, and /openapi.json."""
    from app.hus.demo import app as demo_app

    assert demo_app.docs_url is None
    assert demo_app.redoc_url is None
    assert demo_app.openapi_url is None

    client = TestClient(demo_app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, f"Expected 404 for {path} on HUS demo"


def test_apply_cloudflare_firewall_script_contract() -> None:
    """Cloudflare origin firewall script uses LF, DOCKER-USER/CF-ORIGIN-GUARD, and never touches INPUT."""
    script_path = ROOT / "scripts" / "apply_cloudflare_firewall.sh"
    assert script_path.is_file(), "Expected scripts/apply_cloudflare_firewall.sh"

    raw_bytes = script_path.read_bytes()
    assert b"\r\n" not in raw_bytes, "scripts/apply_cloudflare_firewall.sh must use LF line endings"

    text = raw_bytes.decode("utf-8")
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in text
    assert "DOCKER-USER" in text
    assert "CF-ORIGIN-GUARD" in text
    assert "--install-systemd" in text
    assert "/usr/local/sbin/apply_cloudflare_firewall.sh" in text
    assert "/etc/systemd/system/cloudflare-origin-firewall.service" in text

    for cidr in CLOUDFLARE_IPV4_CIDRS:
        assert cidr in text, f"Missing Cloudflare IPv4 CIDR {cidr!r} in firewall script"

    assert not re.search(r"\biptables\b[^\n]*\bINPUT\b", text), (
        "Firewall script must never modify the host INPUT chain"
    )


def test_cd_azure_can_print_llm_diagnostics_without_deploying() -> None:
    raw_text = (ROOT / ".github" / "workflows" / "cd-azure.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(raw_text)
    triggers = workflow.get("on") if "on" in workflow else workflow.get(True)
    diag_input = triggers["workflow_dispatch"]["inputs"]["diagnose_only"]
    assert diag_input["type"] == "boolean" and diag_input["default"] is False

    deploy = next(s for s in workflow["jobs"]["deploy-azure"]["steps"] if s["name"].startswith("Deploy to Azure VM"))
    script = deploy["run"]
    assert deploy["env"]["DIAGNOSE_ONLY"] == "${{ github.event.inputs.diagnose_only }}"
    # Diagnose mode must stop before the VM checkout changes, and never print the key itself.
    assert script.index('if [[ "$DIAGNOSE_ONLY" == "true" ]]') < script.index('git -C "$APP_DIR" fetch')
    assert "redact_api_key" in script and "/ready/details" in script
    assert "LLM router failed|Answer generation failed" in script
