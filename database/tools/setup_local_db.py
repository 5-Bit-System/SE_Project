"""Bootstrap the local Docker HUS PostgreSQL database in one command.

Usage:
    python -m database.tools.setup_local_db --sync-env
    python -m database.tools.setup_local_db --sync-env --seed-admin
    python -m database.tools.setup_local_db --dry-run
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOCKER_ENV = PROJECT_ROOT / "database" / ".env.docker"
DEFAULT_COMPOSE_FILE = PROJECT_ROOT / "database" / "docker-compose.yml"
DEFAULT_ROOT_ENV = PROJECT_ROOT / ".env"
DEFAULT_ROOT_ENV_EXAMPLE = PROJECT_ROOT / ".env.example"


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE entries from a dotenv file."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def build_local_urls(
    user: str,
    password: str,
    *,
    host: str = "127.0.0.1",
    port: int = 5433,
    database: str = "ai07",
) -> tuple[str, str]:
    """Build matching runtime DATABASE_URL and HUS_DATABASE_URL for local PostgreSQL."""
    suffix = f"{user}:{password}@{host}:{port}/{database}?sslmode=disable"
    return f"postgresql+psycopg2://{suffix}", f"postgresql://{suffix}"


def ensure_docker_env(
    path: Path = DEFAULT_DOCKER_ENV,
    *,
    user: str = "ai07",
    port: int = 5433,
    password: str | None = None,
) -> tuple[dict[str, str], bool]:
    """Create database/.env.docker with a random local password if missing."""
    if path.is_file():
        existing = parse_env_file(path)
        if existing.get("HUS_POSTGRES_PASSWORD") and existing.get("HUS_DATABASE_URL"):
            return existing, False
    generated_password = password or secrets.token_hex(16)
    _, hus_url = build_local_urls(user, generated_password, port=port)
    values = {
        "HUS_POSTGRES_USER": user,
        "HUS_POSTGRES_PASSWORD": generated_password,
        "HUS_POSTGRES_PORT": str(port),
        "HUS_DATABASE_URL": hus_url,
    }
    content = (
        "# Local Docker PostgreSQL configuration (gitignored)\n"
        f"HUS_POSTGRES_USER={values['HUS_POSTGRES_USER']}\n"
        f"HUS_POSTGRES_PASSWORD={values['HUS_POSTGRES_PASSWORD']}\n"
        f"HUS_POSTGRES_PORT={values['HUS_POSTGRES_PORT']}\n"
        f"HUS_DATABASE_URL={values['HUS_DATABASE_URL']}\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return values, True


def sync_root_env(
    root_env: Path = DEFAULT_ROOT_ENV,
    *,
    database_url: str,
    hus_database_url: str,
    example_env: Path | None = DEFAULT_ROOT_ENV_EXAMPLE,
) -> bool:
    """Update root .env database settings to local PostgreSQL while preserving other keys."""
    updates = {
        "STORAGE_BACKEND": "postgres",
        "DATABASE_MODEL": "hus",
        "DATABASE_URL": database_url,
        "HUS_DATABASE_URL": hus_database_url,
    }
    if root_env.is_file():
        lines = root_env.read_text(encoding="utf-8").splitlines()
    elif example_env is not None and example_env.is_file():
        lines = example_env.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            output.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in updates:
            output.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            output.append(line)

    for key, value in updates.items():
        if key not in seen:
            output.append(f"{key}={value}")

    new_text = "\n".join(output) + "\n"
    old_text = root_env.read_text(encoding="utf-8") if root_env.is_file() else ""
    if new_text == old_text:
        return False
    root_env.write_text(new_text, encoding="utf-8")
    return True


def _run_step(cmd: list[str], *, env: dict[str, str], label: str) -> None:
    print(f"[setup_local_db] {label}...", flush=True)
    subprocess.run(cmd, cwd=PROJECT_ROOT, env=env, check=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bootstrap local Docker HUS PostgreSQL (se_hus_db on 127.0.0.1:5433)."
    )
    parser.add_argument(
        "--sync-env",
        action="store_true",
        help="Update DATABASE_URL and HUS_DATABASE_URL in root .env to local Docker PostgreSQL.",
    )
    parser.add_argument(
        "--skip-docker",
        action="store_true",
        help="Skip starting the Docker container (assume local PostgreSQL is already running).",
    )
    parser.add_argument(
        "--skip-publish",
        action="store_true",
        help="Skip publishing the four HUS catalogs after running migrations.",
    )
    parser.add_argument(
        "--seed-admin",
        action="store_true",
        help="Seed local dev admin account via database.tools.seed_system_accounts.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without writing files or running commands.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry_run:
        has_docker_env = DEFAULT_DOCKER_ENV.is_file()
        print(
            "[setup_local_db] dry-run:"
            f" docker_env={'exists' if has_docker_env else 'would_create'},"
            f" sync_env={args.sync_env},"
            f" docker={not args.skip_docker},"
            f" migrate=True,"
            f" publish={not args.skip_publish},"
            f" seed_admin={args.seed_admin}"
        )
        return 0

    docker_values, created = ensure_docker_env(DEFAULT_DOCKER_ENV)
    user = docker_values.get("HUS_POSTGRES_USER", "ai07")
    password = docker_values["HUS_POSTGRES_PASSWORD"]
    port = int(docker_values.get("HUS_POSTGRES_PORT", "5433"))
    database_url, hus_url = build_local_urls(user, password, port=port)
    print(
        f"[setup_local_db] database/.env.docker {'created' if created else 'reused'}"
        f" (127.0.0.1:{port}/ai07, user={user}).",
        flush=True,
    )

    if args.sync_env:
        changed = sync_root_env(
            DEFAULT_ROOT_ENV,
            database_url=database_url,
            hus_database_url=hus_url,
        )
        print(
            f"[setup_local_db] root .env {'updated' if changed else 'already aligned'}.",
            flush=True,
        )

    child_env = {
        **os.environ,
        "STORAGE_BACKEND": "postgres",
        "DATABASE_MODEL": "hus",
        "DATABASE_URL": database_url,
        "HUS_DATABASE_URL": hus_url,
    }

    if not args.skip_docker:
        _run_step(
            [
                "docker",
                "compose",
                "--env-file",
                str(DEFAULT_DOCKER_ENV),
                "-f",
                str(DEFAULT_COMPOSE_FILE),
                "up",
                "-d",
                "--wait",
            ],
            env=child_env,
            label="Starting local PostgreSQL container (se_hus_db)",
        )

    _run_step(
        [sys.executable, "-m", "database.tools.migrate", "upgrade"],
        env=child_env,
        label="Applying HUS database migrations",
    )

    if not args.skip_publish:
        _run_step(
            [sys.executable, "-m", "database.tools.publish_catalogs"],
            env=child_env,
            label="Publishing four HUS curriculum catalogs",
        )

    if args.seed_admin:
        _run_step(
            [sys.executable, "-m", "database.tools.seed_system_accounts"],
            env=child_env,
            label="Seeding local dev admin account",
        )

    print("[setup_local_db] Local PostgreSQL is ready.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
