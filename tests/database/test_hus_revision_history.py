"""Offline regression for databases with previously published revision IDs."""

from pathlib import Path
from unittest.mock import patch

import pytest
from alembic.script import ScriptDirectory

from app.infrastructure.hus_repository import HEAD
from database.tools.migrate import config


def test_runtime_head_matches_migration_head():
    assert HEAD == ScriptDirectory.from_config(config()).get_heads()[0]


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        (
            "hus_20261023_04",
            {
                "hus_20261025_04",
                "hus_20261025_05",
                "hus_20261025_06",
                "hus_20261028_07",
                "hus_20261028_08",
                "hus_20261101_09",
                "hus_20261101_10",
                "hus_20261101_11",
                "hus_20261101_12",
                "hus_20261105_13",
                "hus_20261209_14",
                "hus_20261210_15",
                "hus_20261210_16",
                "hus_20261210_17",
                "hus_20261210_18",
                "hus_20261225_19",
            },
        ),
        (
            "hus_20261025_06",
            {
                "hus_20261023_01",
                "hus_20261023_04",
                "hus_20261028_07",
                "hus_20261028_08",
                "hus_20261101_09",
                "hus_20261101_10",
                "hus_20261101_11",
                "hus_20261101_12",
                "hus_20261105_13",
                "hus_20261209_14",
                "hus_20261210_15",
                "hus_20261210_16",
                "hus_20261210_17",
                "hus_20261210_18",
                "hus_20261225_19",
            },
        ),
    ],
)
def test_upgrade_from_deployed_heads_does_not_replay_applied_ddl(current, expected):
    scripts = ScriptDirectory.from_config(config())
    assert scripts.get_heads() == ["hus_20261225_19"]
    plan = scripts._upgrade_revs("head", current)
    assert {step.revision.revision for step in plan} == expected


def test_fresh_database_has_one_merged_upgrade_path():
    scripts = ScriptDirectory.from_config(config())
    plan = scripts._upgrade_revs("head", "base")
    revisions = [step.revision.revision for step in plan]
    assert len(revisions) == len(set(revisions))
    assert revisions[-1] == "hus_20261225_19"
    assert {"hus_20261023_01", "hus_20261023_03", "hus_20261025_06"} <= set(revisions)


def test_failed_deploy_rewinds_the_newest_migration():
    """The previous image refuses a newer schema, so the deploy workflow must be able to go back one step."""
    from database.tools import migrate

    root = Path(__file__).resolve().parents[2]
    scripts = ScriptDirectory.from_config(config())
    head = scripts.get_heads()[0]
    previous = scripts.get_revision(head).down_revision
    workflow = (root / ".github/workflows/cd-azure.yml").read_text(encoding="utf-8")
    body = workflow[workflow.index("rollback_deploy() {"):]
    rewind = body.index("database.tools.migrate rollback-chat")
    assert f"HEAD = \"{previous}\"" in body[:rewind] and f"HEAD = \"{head}\"" in body[:rewind]
    assert rewind < body.index("docker tag se-project-app:rollback se-project-app:latest")
    called = []
    with patch.object(migrate, "_rewind", lambda cfg, *revisions: called.append(revisions)):
        migrate.rollback_chat(None)
    assert called == [(previous, head)]
