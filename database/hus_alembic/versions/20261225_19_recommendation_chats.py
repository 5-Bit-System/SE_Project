"""Account-owned course-suggestion conversation, one per account and term."""

from alembic import op

revision = "hus_20261225_19"
down_revision = "hus_20261210_18"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE recommendation_chats (
          account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
          academic_year_start INTEGER NOT NULL CHECK (academic_year_start BETWEEN 2000 AND 2100),
          semester SMALLINT NOT NULL CHECK (semester BETWEEN 1 AND 3),
          program_id TEXT NOT NULL CHECK (length(program_id) BETWEEN 1 AND 100),
          state JSONB NOT NULL CHECK (jsonb_typeof(state) = 'object'
                                      AND octet_length(state::text) <= 131072),
          version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          PRIMARY KEY (account_id, academic_year_start, semester)
        );
    """)


def downgrade():
    # Saved conversations are never discarded; only an unused table is removed, so a rewind still works.
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM recommendation_chats) THEN
            RAISE EXCEPTION 'Restore a reviewed backup rather than discard saved recommendation chats';
          END IF;
          DROP TABLE recommendation_chats;
        END $$;
    """)
