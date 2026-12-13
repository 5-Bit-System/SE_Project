"""Add Admin TOTP 2FA (RFC 6238), one-time backup codes, and login challenge tokens."""

from alembic import op

revision = "hus_20261210_15"
down_revision = "hus_20261209_14"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE accounts ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE accounts ADD COLUMN IF NOT EXISTS totp_secret_encrypted TEXT;
        ALTER TABLE accounts ADD COLUMN IF NOT EXISTS totp_pending_secret_encrypted TEXT;
        ALTER TABLE accounts ADD COLUMN IF NOT EXISTS totp_enrolled_at TIMESTAMPTZ;
        ALTER TABLE accounts ADD COLUMN IF NOT EXISTS totp_last_used_step BIGINT;

        CREATE TABLE IF NOT EXISTS admin_backup_codes (
            id UUID PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            code_digest TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            used_at TIMESTAMPTZ,
            UNIQUE (account_id, code_digest)
        );
        CREATE INDEX IF NOT EXISTS ix_admin_backup_codes_account ON admin_backup_codes(account_id);

        CREATE TABLE IF NOT EXISTS auth_login_challenges (
            id UUID PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            token_digest TEXT NOT NULL UNIQUE,
            auth_version BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS ix_auth_login_challenges_account ON auth_login_challenges(account_id);
        CREATE INDEX IF NOT EXISTS ix_auth_login_challenges_expiry ON auth_login_challenges(expires_at);
    """)


def downgrade():
    # Leave additive 2FA columns/tables intact so rollback does not discard enrollment state.
    pass
