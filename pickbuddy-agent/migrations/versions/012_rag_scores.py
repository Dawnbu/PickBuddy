"""Append-only independent grades, separate from the original answers."""

from alembic import op

revision = "012"
down_revision = "011"


def upgrade():
    op.execute("""CREATE TABLE rag_grades(
        experiment text NOT NULL, sample text NOT NULL, judge text NOT NULL,
        scores jsonb NOT NULL, actor text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(experiment, sample, judge),
        FOREIGN KEY(experiment, sample) REFERENCES rag_results(experiment,sample))""")


def downgrade():
    op.drop_table("rag_grades")
