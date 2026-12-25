"""Apply the separate HUS migration history: python -m database.tools.migrate upgrade."""

from __future__ import annotations

import argparse
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from dotenv import load_dotenv

from alembic import command
from database.hus_db.connection import connect


def config() -> Config:
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "database" / "hus_alembic.ini"))
    cfg.set_main_option("script_location", str(root / "database" / "hus_alembic"))
    return cfg


def rollback_beta(config: Config) -> None:
    """Rewind only the beta revision marker; the additive tables keep their data."""
    _rewind(config, "hus_20261105_13", "hus_20261209_14")


def rollback_chat(config: Config) -> None:
    """Undo the conversation table after a failed deploy; the migration refuses when a chat is saved."""
    _rewind(config, "hus_20261210_18", "hus_20261225_19")


def _rewind(config: Config, previous: str, expected: str) -> None:
    engine = connect()
    try:
        with engine.begin() as conn:
            current = MigrationContext.configure(
                conn, opts={"version_table": "hus_alembic_version"}
            ).get_current_revision()
            if current == previous:
                return
            if current != expected:
                raise RuntimeError(f"Refusing to rewind {current}: expected {expected}")
            config.attributes["connection"] = conn
            command.downgrade(config, previous)
    finally:
        config.attributes.pop("connection", None)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate the HUS database")
    parser.add_argument("action", choices=("upgrade", "current", "heads", "rollback-beta", "rollback-chat"))
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    cfg = config()
    if args.action == "upgrade":
        command.upgrade(cfg, "head")
    elif args.action == "rollback-beta":
        rollback_beta(cfg)
    elif args.action == "rollback-chat":
        rollback_chat(cfg)
    elif args.action == "current":
        command.current(cfg)
    else:
        command.heads(cfg)


if __name__ == "__main__":
    main()
