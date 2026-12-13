"""Add client_ip, ip_digest, truncated user_agent, and failure_reason to auth_audit_events."""

from alembic import op

revision = "hus_20261210_17"
down_revision = "hus_20261210_16"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE auth_audit_events ADD COLUMN IF NOT EXISTS client_ip TEXT;
        ALTER TABLE auth_audit_events ADD COLUMN IF NOT EXISTS ip_digest TEXT;
        ALTER TABLE auth_audit_events ADD COLUMN IF NOT EXISTS user_agent TEXT;
        ALTER TABLE auth_audit_events ADD COLUMN IF NOT EXISTS failure_reason TEXT;

        CREATE INDEX IF NOT EXISTS ix_auth_audit_events_target_created
            ON auth_audit_events(target_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_auth_audit_events_ip_digest
            ON auth_audit_events(ip_digest) WHERE ip_digest IS NOT NULL;
    """)


def downgrade():
    # Preserve audit trail columns and data safely across additive rollback.
    pass
