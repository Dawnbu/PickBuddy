"""Frozen offline datasets and recoverable evaluation runs."""

from alembic import op

revision = "009"
down_revision = "008"


def upgrade():
    op.execute("""CREATE TABLE rag_sets(
        id text PRIMARY KEY, name text NOT NULL, cases jsonb NOT NULL, corpus jsonb NOT NULL,
        created_at timestamptz DEFAULT now(), frozen boolean NOT NULL DEFAULT false, author text NOT NULL)""")
    op.execute("""CREATE TABLE rag_runs(
        id text PRIMARY KEY, dataset text NOT NULL REFERENCES rag_sets(id), config jsonb NOT NULL,
        state text NOT NULL, created_at timestamptz DEFAULT now(), reserved int NOT NULL DEFAULT 0,
        lease text, lease_until timestamptz, error text NOT NULL DEFAULT '', actor text NOT NULL)""")
    op.execute("""CREATE TABLE rag_results(
        experiment text REFERENCES rag_runs(id), sample text NOT NULL, status text NOT NULL,
        result jsonb NOT NULL, PRIMARY KEY(experiment,sample))""")
    op.execute("""CREATE TABLE rag_reviews(
        id bigserial PRIMARY KEY, experiment text NOT NULL, sample text NOT NULL, reason text NOT NULL,
        actor text NOT NULL, created_at timestamptz DEFAULT now(),
        FOREIGN KEY(experiment,sample) REFERENCES rag_results(experiment,sample))""")


def downgrade():
    for table in ("rag_reviews", "rag_results", "rag_runs", "rag_sets"):
        op.drop_table(table)
