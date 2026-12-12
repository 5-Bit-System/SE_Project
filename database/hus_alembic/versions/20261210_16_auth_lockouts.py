"""Add database-backed exponential backoff and temporary login lockouts."""

from alembic import op

revision = "hus_20261210_16"
down_revision = "hus_20261210_15"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS auth_login_lockouts (
            action TEXT NOT NULL,
            key_digest TEXT NOT NULL,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            locked_until TIMESTAMPTZ,
            last_failed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (action, key_digest)
        );
        CREATE INDEX IF NOT EXISTS ix_auth_login_lockouts_until ON auth_login_lockouts(locked_until);
    """)


def downgrade():
    # Preserve lockout history safely across additive rollback.
    pass
