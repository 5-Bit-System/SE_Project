"""Offline unit tests for database.tools.publish_catalogs CLI and batching."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import Column, MetaData, String, Table
from sqlalchemy.dialects import postgresql

from database.tools import publish_catalogs as tool


def test_chunked_splits_rows_and_rejects_invalid_size() -> None:
    rows = [{"id": i} for i in range(5)]
    assert [len(batch) for batch in tool._chunked(rows, size=2)] == [2, 2, 1]
    assert tool._chunked([], size=2) == []
    with pytest.raises(ValueError, match="at least 1"):
        tool._chunked(rows, size=0)


def test_upsert_many_batches_and_uses_on_conflict_clauses() -> None:
    metadata = MetaData()
    table_with_value = Table(
        "sample_courses",
        metadata,
        Column("code", String, primary_key=True),
        Column("name", String),
    )
    table_keys_only = Table(
        "sample_links",
        metadata,
        Column("a", String, primary_key=True),
        Column("b", String, primary_key=True),
    )

    executed: list[str] = []

    class FakeConn:
        def execute(self, statement):
            compiled = str(
                statement.compile(dialect=postgresql.dialect())
            )
            executed.append(compiled)

    conn = FakeConn()
    tool._upsert_many(conn, table_with_value, [], ("code",))
    assert executed == []

    rows = [{"code": f"M{i}", "name": f"Course {i}"} for i in range(5)]
    tool._upsert_many(conn, table_with_value, rows, ("code",), batch_size=2)
    assert len(executed) == 3
    assert all("ON CONFLICT (code) DO UPDATE SET" in sql for sql in executed)

    executed.clear()
    link_rows = [{"a": "A1", "b": "B1"}, {"a": "A2", "b": "B2"}]
    tool._upsert_many(conn, table_keys_only, link_rows, ("a", "b"), batch_size=10)
    assert len(executed) == 1
    assert "ON CONFLICT (a, b) DO NOTHING" in executed[0]


def test_upsert_many_delegates_when_upsert_is_monkeypatched(monkeypatch) -> None:
    metadata = MetaData()
    table = Table("curriculum_courses", metadata, Column("code", String, primary_key=True))
    seen: list[str] = []

    def fake_upsert(conn, target_table, row, keys):
        seen.append(f"{target_table.name}:{row['code']}")

    monkeypatch.setattr(tool, "_upsert", fake_upsert)
    tool._upsert_many(None, table, [{"code": "MAT1001"}, {"code": "MAT1002"}], ("code",))
    assert seen == ["curriculum_courses:MAT1001", "curriculum_courses:MAT1002"]


def test_main_loads_root_dotenv_with_override_false(monkeypatch, tmp_path: Path) -> None:
    seen_dotenv: list[tuple[Path, bool]] = []
    activated: list[tuple[str, str]] = []

    class DummyEngine:
        def dispose(self) -> None:
            pass

    def fake_load_dotenv(path, *, override=True):
        seen_dotenv.append((Path(path), override))

    monkeypatch.setattr(tool, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(tool, "load_dotenv", fake_load_dotenv)
    monkeypatch.setattr(tool, "connect", lambda: DummyEngine())
    monkeypatch.setattr(
        tool,
        "activate_revision",
        lambda engine, program_id, revision_id: activated.append((program_id, revision_id)),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["publish_catalogs", "--activate", "khmtt_7480113qtd_2022", "rev123"],
    )

    tool.main()
    assert seen_dotenv == [(tmp_path / ".env", False)]
    assert activated == [("khmtt_7480113qtd_2022", "rev123")]
