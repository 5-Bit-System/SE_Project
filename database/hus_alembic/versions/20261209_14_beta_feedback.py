"""Store private beta reports and their sanitized image attachments."""

from alembic import op

revision = "hus_20261209_14"
down_revision = "hus_20261105_13"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS beta_feedback (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            page TEXT NOT NULL CHECK (page IN (
                'dashboard', 'profile', 'gpa', 'rules', 'recommend', 'lookup', 'other'
            )),
            description TEXT NOT NULL CHECK (char_length(description) BETWEEN 1 AND 3000),
            status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'working', 'done')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS ix_beta_feedback_account ON beta_feedback(account_id);
        CREATE TABLE IF NOT EXISTS beta_feedback_images (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            report_id BIGINT NOT NULL REFERENCES beta_feedback(id) ON DELETE CASCADE,
            position SMALLINT NOT NULL CHECK (position BETWEEN 1 AND 3),
            image BYTEA NOT NULL CHECK (octet_length(image) BETWEEN 1 AND 5242880),
            UNIQUE (report_id, position)
        );
    """)


def downgrade():
    # Leave both tables intact so rollback does not discard submitted reports.
    pass
