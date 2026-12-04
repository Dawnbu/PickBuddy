"""Durable session, run, message receipts and ordered events."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""CREATE TABLE sessions (
      id text PRIMARY KEY, version int NOT NULL DEFAULT 0, current_run text)""")
    op.execute("""CREATE TABLE runs (
      id text PRIMARY KEY, sid text NOT NULL REFERENCES sessions(id),
      state text NOT NULL, snapshot jsonb NOT NULL)""")
    op.execute("""CREATE TABLE receipts (
      sid text REFERENCES sessions(id), key text, digest text NOT NULL,
      rid text NOT NULL REFERENCES runs(id), version int NOT NULL,
      PRIMARY KEY(sid,key))""")
    op.execute("""CREATE TABLE events (
      rid text REFERENCES runs(id), seq int, data jsonb NOT NULL,
      PRIMARY KEY(rid,seq))""")


def downgrade():
    for name in ("events", "receipts", "runs", "sessions"):
        op.drop_table(name)
