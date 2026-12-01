"""Offline unit tests for database.tools.setup_local_db."""

from __future__ import annotations

from pathlib import Path

from database.tools import setup_local_db as tool


def test_build_local_urls_match_postgres_and_hus_schemes() -> None:
    db_url, hus_url = tool.build_local_urls("ai07", "secret123", port=5433)
    assert db_url == "postgresql+psycopg2://ai07:secret123@127.0.0.1:5433/ai07?sslmode=disable"
    assert hus_url == "postgresql://ai07:secret123@127.0.0.1:5433/ai07?sslmode=disable"


def test_ensure_docker_env_creates_once_and_never_overwrites(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.docker"
    values, created = tool.ensure_docker_env(env_file)
    assert created is True
    assert env_file.is_file()
    assert values["HUS_POSTGRES_USER"] == "ai07"
    assert values["HUS_POSTGRES_PORT"] == "5433"
    assert len(values["HUS_POSTGRES_PASSWORD"]) == 32
    assert values["HUS_POSTGRES_PASSWORD"] in values["HUS_DATABASE_URL"]

    second_values, second_created = tool.ensure_docker_env(env_file)
    assert second_created is False
    assert second_values == values


def test_sync_root_env_updates_db_urls_and_preserves_other_keys(tmp_path: Path) -> None:
    root_env = tmp_path / ".env"
    root_env.write_text(
        "# Keep comment\n"
        "GEMINI_API_KEY=keep-my-key\n"
        "DATABASE_URL=postgresql://neon-old/ai07?sslmode=require\n"
        "HUS_DATABASE_URL=postgresql://neon-old/ai07?sslmode=require\n",
        encoding="utf-8",
    )
    db_url, hus_url = tool.build_local_urls("ai07", "localpw")
    changed = tool.sync_root_env(root_env, database_url=db_url, hus_database_url=hus_url)
    assert changed is True

    parsed = tool.parse_env_file(root_env)
    assert parsed["GEMINI_API_KEY"] == "keep-my-key"
    assert parsed["STORAGE_BACKEND"] == "postgres"
    assert parsed["DATABASE_MODEL"] == "hus"
    assert parsed["DATABASE_URL"] == db_url
    assert parsed["HUS_DATABASE_URL"] == hus_url
    assert "# Keep comment" in root_env.read_text(encoding="utf-8")

    assert tool.sync_root_env(root_env, database_url=db_url, hus_database_url=hus_url) is False


def test_main_dry_run_writes_nothing_and_does_not_invoke_subprocess(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    missing_docker_env = tmp_path / ".env.docker"
    monkeypatch.setattr(tool, "DEFAULT_DOCKER_ENV", missing_docker_env)
    called = []
    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **kw: called.append((a, kw)))

    rc = tool.main(["--dry-run", "--sync-env", "--seed-admin"])
    assert rc == 0
    assert not missing_docker_env.exists()
    assert called == []
    out = capsys.readouterr().out
    assert "dry-run:" in out
    assert "sync_env=True" in out


def test_main_orchestrates_steps_without_leaking_password(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    docker_env = tmp_path / ".env.docker"
    root_env = tmp_path / ".env"
    monkeypatch.setattr(tool, "DEFAULT_DOCKER_ENV", docker_env)
    monkeypatch.setattr(tool, "DEFAULT_ROOT_ENV", root_env)
    monkeypatch.setattr(tool, "DEFAULT_ROOT_ENV_EXAMPLE", None)

    recorded: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(cmd, *, cwd, env, check):
        assert check is True
        recorded.append((list(cmd), dict(env)))

    monkeypatch.setattr(tool.subprocess, "run", fake_run)

    rc = tool.main(["--sync-env", "--seed-admin"])
    assert rc == 0
    assert len(recorded) == 4
    assert recorded[0][0][:2] == ["docker", "compose"]
    assert recorded[1][0][-3:] == ["-m", "database.tools.migrate", "upgrade"]
    assert recorded[2][0][-2:] == ["-m", "database.tools.publish_catalogs"]
    assert recorded[3][0][-2:] == ["-m", "database.tools.seed_system_accounts"]

    secret = tool.parse_env_file(docker_env)["HUS_POSTGRES_PASSWORD"]
    stdout = capsys.readouterr().out
    assert secret not in stdout
