"""Store client_ip, ip_digest, and sanitized user_agent on auth_sessions for multi-device management."""

from alembic import op

revision = "hus_20261210_18"
down_revision = "hus_20261210_17"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS client_ip TEXT;
        ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS ip_digest TEXT;
        ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS user_agent TEXT;

        CREATE INDEX IF NOT EXISTS ix_auth_sessions_active
            ON auth_sessions(account_id, last_seen_at DESC)
            WHERE revoked_at IS NULL;
    """)


def downgrade():
    # Preserve session metadata columns safely across additive rollback.
    pass
