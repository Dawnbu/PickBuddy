"""Selected answers and reviewed regression scenarios."""

from alembic import op

revision = "014"
down_revision = "013"


def upgrade():
    op.execute("""
        ALTER TABLE runs ADD COLUMN selected boolean NOT NULL DEFAULT true;
        ALTER TABLE agent_trials ADD COLUMN scripts jsonb NOT NULL DEFAULT '{}';
        CREATE TABLE bad_cases(
            id text PRIMARY KEY, source text UNIQUE NOT NULL, kind text NOT NULL,
            rid text REFERENCES runs(id) ON DELETE SET NULL,
            category text NOT NULL DEFAULT '', state text NOT NULL DEFAULT 'pending',
            script jsonb, actor text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            outcome text, report text REFERENCES agent_trials(id)
        );
    """)


def downgrade():
    op.drop_table("bad_cases")
    op.drop_column("agent_trials", "scripts")
    op.drop_column("runs", "selected")
