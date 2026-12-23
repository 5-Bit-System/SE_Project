"""Run the staging copy of the web app (docker-compose.staging.yml). Guide: docs/STAGING.md.

Usage:
    python -m tools.staging init    # create .env.staging with random secrets
    python -m tools.staging up      # build, migrate, publish catalogs, start, check
    python -m tools.staging seed    # synthetic administrator account
    python -m tools.staging student # session cookie for a synthetic student
    python -m tools.staging check   # health and readiness
    python -m tools.staging index   # vector index (needs a staging AI key)
    python -m tools.staging stop    # stop the staging containers, keep the data

Standard library only. Every command refuses to run unless the rendered compose
config points at the staging database on a local Docker engine.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker-compose.staging.yml"
ENV_EXAMPLE = ROOT / ".env.staging.example"
ENV_FILE = ROOT / ".env.staging"
ACCOUNTS_FILE = ROOT / "backups" / "staging" / "accounts.private.txt"
STUDENT_FILE = ROOT / "backups" / "staging" / "student-session.private.txt"

PROJECT = "se_staging"
VOLUME = "se_staging_pgdata"
NETWORK = "se_staging_net"
DB_USER = "se_staging"
# Ports of production, local development and public web servers.
RESERVED_PORTS = {80, 443, 5432, 5433, 8000}
SECRET_KEYS = (
    "STAGING_POSTGRES_PASSWORD",
    "STAGING_AUTH_TOKEN_PEPPER",
    "STAGING_TOTP_ENCRYPTION_KEY",
)


class Refused(RuntimeError):
    """The target is not provably staging, so nothing is run."""


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def init_env(target: Path = ENV_FILE, example: Path = ENV_EXAMPLE) -> bool:
    """Write the env file with random secrets; never overwrite an existing one."""
    if target.exists():
        return False
    text = example.read_text(encoding="utf-8")
    for key in SECRET_KEYS:
        text = text.replace(f"{key}=CHANGE_ME", f"{key}={secrets.token_hex(32)}")
    target.write_text(text, encoding="utf-8")
    return True


def check_env_file(values: dict[str, str]) -> None:
    foreign = sorted(key for key in values if not key.startswith("STAGING_"))
    if foreign:
        raise Refused(
            "Env file has non-staging variables (is it a copy of .env?): " + ", ".join(foreign)
        )
    for key in SECRET_KEYS:
        value = values.get(key, "")
        # Hex/URL-safe only, so the password cannot change the meaning of DATABASE_URL.
        if len(value) < 32 or not value.replace("-", "").replace("_", "").isalnum():
            raise Refused(f"{key} must be at least 32 letters, digits, '-' or '_' (run init)")


def check_local_engine(endpoint: str) -> None:
    """A remote Docker context or DOCKER_HOST could be the production server."""
    if not endpoint.startswith(("npipe://", "unix://")):
        raise Refused("Docker points to a remote engine; staging runs on a local engine only")


def verify_config(config: dict) -> int:
    """Check the rendered compose config and return the published app port."""

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise Refused(message)

    services = config.get("services", {})
    require(config.get("name") == PROJECT, "Compose project is not se_staging")
    require(set(services) == {"db", "app", "tools"}, "Unexpected services in staging compose")
    db, app, tools = services["db"], services["app"], services["tools"]
    require(db.get("container_name") == "se_staging_db", "Unexpected database container name")
    require(app.get("container_name") == "se_staging_app", "Unexpected app container name")
    require(
        {app.get("image"), tools.get("image")} == {"se-project-app:staging"},
        "Staging must use its own image tag",
    )
    require(
        [v.get("name") for v in config.get("volumes", {}).values()] == [VOLUME],
        "Unexpected database volume",
    )
    require(
        [(v.get("type"), v.get("source")) for v in db.get("volumes", [])] == [("volume", VOLUME)],
        "Database must use only the staging volume",
    )
    require(
        [n.get("name") for n in config.get("networks", {}).values()] == [NETWORK],
        "Unexpected network",
    )
    require(not db.get("ports"), "The staging database must not publish a port")
    require(tools.get("network_mode") == "service:db", "Tools must reach only the staging db")
    for service, host in ((app, "db"), (tools, "127.0.0.1")):
        environment = service.get("environment", {})
        require(environment.get("APP_ENV") == "local", "APP_ENV must be local")
        require(environment.get("EMAIL_BACKEND") == "fake", "Staging must not send email")
        for key in ("DATABASE_URL", "HUS_DATABASE_URL"):
            url = urlsplit(environment.get(key, ""))
            require(
                (url.username, url.hostname, url.port, url.path)
                == (DB_USER, host, 5432, "/ai07")
                and url.query == "sslmode=disable",
                f"{key} does not point at the staging database",
            )
    ports = app.get("ports", [])
    require(len(ports) == 1 and ports[0].get("host_ip") == "127.0.0.1", "App must be loopback only")
    port = int(ports[0]["published"])
    require(port not in RESERVED_PORTS, f"Port {port} belongs to production or development")
    return port


def compose(*args: str) -> list[str]:
    return [
        "docker", "compose", "-p", PROJECT, "-f", str(COMPOSE_FILE),
        "--env-file", str(ENV_FILE), *args,
    ]


def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(
        compose(*args), cwd=ROOT, check=True, encoding="utf-8",
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout or ""


def guard() -> int:
    """Refuse anything that is not staging; return the app port."""
    if not ENV_FILE.is_file():
        raise Refused("Missing .env.staging; run: python -m tools.staging init")
    check_env_file(read_env(ENV_FILE))
    if os.environ.get("DOCKER_HOST"):
        check_local_engine(os.environ["DOCKER_HOST"])
    check_local_engine(
        subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            encoding="utf-8",
        ).strip()
    )
    rendered = run("--profile", "tools", "config", "--format", "json", capture=True)
    return verify_config(json.loads(rendered))


def tool(*command: str, capture: bool = False) -> str:
    return run("run", "--rm", "-T", "tools", *command, capture=capture)


def check(port: int) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{port}"
    with opener.open(f"{base}/health", timeout=10) as response:
        print(f"/health {response.status}")
    # Raises HTTPError (503) while the app is not ready.
    with opener.open(f"{base}/ready/details", timeout=10) as response:
        state = json.load(response)
    ready = {name: item.get("ready") for name, item in state.get("subsystems", {}).items()}
    print(f"/ready/details ready={state.get('ready')} {ready}")
    if not state.get("ready"):
        raise RuntimeError("Staging is not ready")
    print(f"Open http://localhost:{port}")


def up(port: int) -> None:
    run("build", "app")
    run("up", "-d", "--wait", "db")
    tool("python", "-m", "database.tools.migrate", "upgrade")
    tool("python", "-m", "database.tools.publish_catalogs")
    run("up", "-d", "--wait", "app")
    check(port)


def seed() -> None:
    inside = "/app/backups/staging/accounts.private.txt"
    # The container is removed afterwards, so the generated passwords come back on stdout
    # and are written to the ignored backups/ folder, not shown on screen.
    script = (
        f"python -m database.tools.seed_system_accounts --output {inside} >&2 "
        f"&& if [ -f {inside} ]; then cat {inside}; fi"
    )
    run("up", "-d", "--wait", "db")
    credentials = tool("sh", "-c", script, capture=True)
    if not credentials.strip():
        print("Accounts already exist; the earlier password file still applies.")
        return
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_FILE.write_text(credentials, encoding="utf-8")
    print(f"Synthetic account passwords: {ACCOUNTS_FILE}")


# Students sign in only through VNU, which staging blocks. This calls the same function the
# app runs after a successful VNU check, with a made-up identity and no transcript.
STUDENT_SESSION_CODE = (
    "from app.auth import portal; "
    "print(portal.signin({'authenticated': True, 'subject': 'staging-student-01', "
    "'snapshot': None})[0])"
)


def student() -> None:
    run("up", "-d", "--wait", "db")
    token = tool("python", "-c", STUDENT_SESSION_CODE, capture=True).strip()
    STUDENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    STUDENT_FILE.write_text(token + "\n", encoding="utf-8")
    print(f"Cookie value for study_app_session (staging only): {STUDENT_FILE}")


def index() -> None:
    if not read_env(ENV_FILE).get("STAGING_GEMINI_API_KEY"):
        raise Refused("Set STAGING_GEMINI_API_KEY in .env.staging first")
    run("up", "-d", "--wait", "db")
    tool("python", "-m", "tools.index_hus_pgvector")
    print("Restart the app to use the index: python -m tools.staging up")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the staging copy of the web app")
    parser.add_argument("action", choices=("init", "up", "seed", "student", "check", "index", "stop"))
    action = parser.parse_args(argv).action
    try:
        if action == "init":
            created = init_env()
            print(f"{ENV_FILE.name} {'created' if created else 'already exists; kept'}")
            return 0
        port = guard()
        if action == "up":
            up(port)
        elif action == "seed":
            seed()
        elif action == "student":
            student()
        elif action == "check":
            check(port)
        elif action == "index":
            index()
        else:
            run("stop")
    except Refused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(f"Docker command failed with exit code {exc.returncode}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, RuntimeError, OSError) as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
