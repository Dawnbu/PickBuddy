"""Scoped administrators, operational tickets and durable inbox."""

from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.execute(
        "ALTER TABLE users ADD enabled boolean NOT NULL DEFAULT true, ADD status_version integer NOT NULL DEFAULT 0"
    )
    op.execute("""CREATE TABLE staff(
      username text PRIMARY KEY,password_hash text NOT NULL,role text NOT NULL CHECK(role IN ('viewer','operator','reviewer','publisher')),
      sensitive boolean NOT NULL, enabled boolean NOT NULL, version integer NOT NULL DEFAULT 1)""")
    op.execute("""CREATE TABLE tickets(
      id text PRIMARY KEY,owner_id text NOT NULL REFERENCES users(id),
      correction_id text UNIQUE REFERENCES corrections(id) ON DELETE CASCADE,
      topic text NOT NULL,description text NOT NULL DEFAULT '',request_id text,
      status text NOT NULL DEFAULT 'open',assignee text, draft text NOT NULL DEFAULT '',scope text NOT NULL DEFAULT '',
      version integer NOT NULL DEFAULT 1,updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(owner_id,request_id), CHECK ((topic='correction')=(correction_id IS NOT NULL)))""")
    op.execute("""INSERT INTO tickets(id,owner_id,correction_id,topic,updated_at)
      SELECT f.id,s.owner_id,f.id,'correction',f.created_at FROM corrections f
      JOIN messages m ON m.id=f.message_id JOIN sessions s ON s.id=m.sid""")
    op.execute("""CREATE TABLE ticket_history(
      ticket_id text REFERENCES tickets(id) ON DELETE CASCADE, version integer, actor text NOT NULL,
      action text NOT NULL,reason text NOT NULL,scope text NOT NULL,answer text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(ticket_id,version))""")
    op.execute("""CREATE TABLE notices(
      ticket_id text REFERENCES tickets(id) ON DELETE CASCADE,version integer,body text NOT NULL,
      withdrawn boolean NOT NULL DEFAULT false, seen boolean NOT NULL DEFAULT false,created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(ticket_id,version))""")
    op.execute("""CREATE TABLE audit_log(
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,created_at timestamptz NOT NULL DEFAULT now(),
      actor text NOT NULL, action text NOT NULL, target text NOT NULL, code integer NOT NULL,
      reason text NOT NULL,scope text NOT NULL,prior jsonb NOT NULL,afterward jsonb NOT NULL)""")
    op.create_index("tickets_owner", "tickets", ["owner_id"])
    op.create_index("tickets_updated", "tickets", ["updated_at"])


def downgrade():
    for table in ("audit_log", "notices", "ticket_history", "tickets", "staff"):
        op.drop_table(table)
    op.execute("ALTER TABLE users DROP COLUMN enabled, DROP COLUMN status_version")
