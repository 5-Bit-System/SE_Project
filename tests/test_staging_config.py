"""The staging copy must stay separate from production and local development."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tools import staging

ROOT = Path(__file__).resolve().parents[1]


def _compose(name: str) -> dict:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def _rendered() -> dict:
    """Shape of `docker compose config --format json` for the staging file."""

    def environment(host: str) -> dict:
        url = f"postgresql+psycopg2://se_staging:pw@{host}:5432/ai07?sslmode=disable"
        return {
            "APP_ENV": "local",
            "EMAIL_BACKEND": "fake",
            "DATABASE_URL": url,
            "HUS_DATABASE_URL": url,
        }

    return {
        "name": "se_staging",
        "services": {
            "db": {
                "container_name": "se_staging_db",
                "volumes": [{"type": "volume", "source": "se_staging_pgdata"}],
            },
            "app": {
                "container_name": "se_staging_app",
                "image": "se-project-app:staging",
                "environment": environment("db"),
                "ports": [{"host_ip": "127.0.0.1", "published": "8100", "target": 8000}],
            },
            "tools": {
                "image": "se-project-app:staging",
                "network_mode": "service:db",
                "environment": environment("127.0.0.1"),
            },
        },
        "volumes": {"se_staging_pgdata": {"name": "se_staging_pgdata"}},
        "networks": {"staging": {"name": "se_staging_net"}},
    }


def test_staging_shares_no_name_with_other_compose_files():
    def names(data: dict) -> set[str]:
        found = {data.get("name")}
        for service in data["services"].values():
            found.add(service.get("container_name"))
        for volume in data.get("volumes", {}).values():
            found.add((volume or {}).get("name"))
        return found - {None}

    staging_names = names(_compose("docker-compose.staging.yml"))
    for other in ("docker-compose.yml", "docker-compose.prod.yml", "database/docker-compose.yml"):
        assert not staging_names & names(_compose(other)), other
    images = {s["image"] for s in _compose("docker-compose.staging.yml")["services"].values()}
    assert "se-project-app:latest" not in images


def test_staging_compose_reads_only_staging_inputs():
    text = (ROOT / "docker-compose.staging.yml").read_text(encoding="utf-8")
    services = _compose("docker-compose.staging.yml")["services"]
    assert not any("env_file" in service for service in services.values())
    variables = {part.split(":")[0].split("}")[0] for part in text.split("${")[1:]}
    assert variables and all(name.startswith("STAGING_") for name in variables)
    assert services["app"]["ports"] == ["127.0.0.1:${STAGING_PORT:-8100}:8000"]
    environment = services["app"]["environment"]
    assert environment["APP_ENV"] == "local"
    assert environment["EMAIL_BACKEND"] == "fake"
    assert environment["HUS_RAG_LLM_ENABLED"] == "${STAGING_AI_ENABLED:-false}"
    assert environment["RECOMMENDATION_LLM_ENABLED"] == "${STAGING_AI_ENABLED:-false}"
    assert "daotao.vnu.edu.vn:127.0.0.1" in services["app"]["extra_hosts"]


def test_example_env_holds_placeholders_only_and_real_file_is_ignored():
    values = staging.read_env(ROOT / ".env.staging.example")
    assert all(name.startswith("STAGING_") for name in values)
    assert {values[key] for key in staging.SECRET_KEYS} == {"CHANGE_ME"}
    assert values["STAGING_AI_ENABLED"] == "false"
    assert values["STAGING_GEMINI_API_KEY"] == ""
    assert int(values["STAGING_PORT"]) not in staging.RESERVED_PORTS
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env.*" in ignored and "!.env.staging.example" in ignored
    with pytest.raises(staging.Refused):
        staging.check_env_file(values)


def test_init_writes_random_secrets_once(tmp_path):
    target = tmp_path / ".env.staging"
    assert staging.init_env(target) is True
    values = staging.read_env(target)
    staging.check_env_file(values)
    assert len({values[key] for key in staging.SECRET_KEYS}) == 3
    assert staging.init_env(target) is False
    assert staging.read_env(target) == values


def test_env_file_copied_from_the_app_is_refused(tmp_path):
    target = tmp_path / ".env.staging"
    staging.init_env(target)
    values = staging.read_env(target) | {"DATABASE_URL": "postgresql://example/ai07"}
    with pytest.raises(staging.Refused, match="DATABASE_URL"):
        staging.check_env_file(values)


@pytest.mark.parametrize("endpoint", ["ssh://user@example", "tcp://127.0.0.1:2375", ""])
def test_remote_docker_engine_is_refused(endpoint):
    with pytest.raises(staging.Refused):
        staging.check_local_engine(endpoint)


def test_expected_config_is_accepted():
    assert staging.verify_config(_rendered()) == 8100


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c.update(name="se_project"),
        lambda c: c["services"]["db"].update(ports=[{"published": "5432"}]),
        lambda c: c["volumes"]["se_staging_pgdata"].update(name="se_hus_pgdata"),
        lambda c: c["services"]["app"]["environment"].update(
            DATABASE_URL="postgresql+psycopg2://ai07:pw@127.0.0.1:5433/ai07?sslmode=disable"
        ),
        lambda c: c["services"]["tools"]["environment"].update(
            HUS_DATABASE_URL="postgresql+psycopg2://se_staging:pw@example:5432/ai07"
        ),
        lambda c: c["services"]["app"]["environment"].update(EMAIL_BACKEND="smtp"),
        lambda c: c["services"]["app"]["ports"][0].update(host_ip="0.0.0.0"),
        lambda c: c["services"]["app"]["ports"][0].update(published="8000"),
    ],
)
def test_anything_that_is_not_staging_is_refused(change):
    config = _rendered()
    change(config)
    with pytest.raises(staging.Refused):
        staging.verify_config(config)


def test_docker_renders_a_config_the_guard_accepts(tmp_path):
    """Uses the real compose renderer; it needs the CLI but no running engine."""
    if not shutil.which("docker"):
        pytest.skip("Docker CLI is not installed")
    env_file = tmp_path / ".env.staging"
    staging.init_env(env_file)
    result = subprocess.run(
        ["docker", "compose", "-p", staging.PROJECT, "-f", str(staging.COMPOSE_FILE),
         "--env-file", str(env_file), "--profile", "tools", "config", "--format", "json"],
        cwd=ROOT, capture_output=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert staging.verify_config(json.loads(result.stdout)) == 8100
