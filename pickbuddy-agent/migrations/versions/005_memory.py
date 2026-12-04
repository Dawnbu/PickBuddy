"""Account memory, source links, derived category views and durable jobs."""

from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.execute("""CREATE TABLE memory_settings (
        owner_id text PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        enabled boolean NOT NULL DEFAULT false, epoch bigint NOT NULL DEFAULT 0,
        version bigint NOT NULL DEFAULT 0, enabled_at timestamptz)""")
    op.execute("""CREATE TABLE memory_receipts (
        owner_id text REFERENCES memory_settings ON DELETE CASCADE,
        request_id text, digest text NOT NULL, PRIMARY KEY(owner_id,request_id))""")
    op.execute("""CREATE TABLE memory_atoms (
        id text PRIMARY KEY, owner_id text NOT NULL REFERENCES memory_settings ON DELETE CASCADE,
        category text NOT NULL, scope text NOT NULL, scene text NOT NULL, attribute text NOT NULL,
        fact text NOT NULL, strength text NOT NULL, status text NOT NULL, manual boolean NOT NULL,
        version bigint NOT NULL DEFAULT 1, updated_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz, UNIQUE(owner_id,category,scope,scene,attribute))""")
    op.execute("""CREATE TABLE memory_sources (
        atom_id text REFERENCES memory_atoms ON DELETE CASCADE,
        message_id text REFERENCES messages ON DELETE CASCADE,
        pos int NOT NULL, size int NOT NULL, PRIMARY KEY(atom_id,message_id))""")
    op.execute("CREATE INDEX memory_sources_message ON memory_sources(message_id)")
    op.execute("""CREATE TABLE memory_overviews (
        owner_id text REFERENCES memory_settings ON DELETE CASCADE, category text,
        abstract jsonb NOT NULL, items jsonb NOT NULL, PRIMARY KEY(owner_id,category))""")
    op.execute("""CREATE TABLE memory_jobs (
        message_id text PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
        owner_id text NOT NULL REFERENCES memory_settings ON DELETE CASCADE,
        epoch bigint NOT NULL, spans jsonb NOT NULL, status text NOT NULL DEFAULT 'pending',
        attempts int NOT NULL DEFAULT 0, available_at timestamptz NOT NULL DEFAULT now(),
        created_at timestamptz NOT NULL DEFAULT now(), tokens int, duration_ms int)""")
    op.execute("CREATE INDEX memory_ready ON memory_jobs(status,available_at)")


def downgrade():
    for table in ("jobs", "overviews", "sources", "atoms", "receipts", "settings"):
        op.drop_table("memory_" + table)
