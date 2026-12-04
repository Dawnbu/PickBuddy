"""Cache synthetic benchmark embeddings separately from live knowledge."""

from alembic import op

revision = "010"
down_revision = "009"


def upgrade():
    op.execute("""CREATE TABLE rag_eval_vectors(
        digest text PRIMARY KEY, dense real[] NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""")


def downgrade():
    op.drop_table("rag_eval_vectors")
