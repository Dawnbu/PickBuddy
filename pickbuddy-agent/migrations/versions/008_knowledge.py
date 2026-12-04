"""Immutable submissions, child offsets, durable index work and evaluation results."""

from alembic import op

revision = "008"
down_revision = "007"


def upgrade():
    op.execute("""CREATE TABLE kb_docs(
        id text PRIMARY KEY, owner_id text REFERENCES users(id),
        submitted_by text NOT NULL, origin text NOT NULL, revision int NOT NULL,
        kind text NOT NULL, title text NOT NULL, body text NOT NULL, byline text NOT NULL,
        relation text NOT NULL, published_on date NOT NULL, source_url text NOT NULL DEFAULT '',
        spec text NOT NULL REFERENCES demo_skus(id), scene text NOT NULL, risk boolean NOT NULL,
        consent_at timestamptz NOT NULL DEFAULT now(), revoked_at timestamptz,
        state text NOT NULL DEFAULT 'pending', version int NOT NULL DEFAULT 1,
        reviewer text, reason text NOT NULL DEFAULT '', fingerprint text NOT NULL,
        UNIQUE(submitted_by,kind,origin,revision))""")
    op.execute(
        """CREATE UNIQUE INDEX kb_import_origin ON kb_docs(origin,revision,spec) WHERE kind='测评'"""
    )
    op.execute(
        """CREATE UNIQUE INDEX kb_import_live ON kb_docs(origin,spec) WHERE kind='测评' AND state='live'"""
    )
    op.execute("CREATE INDEX kb_live ON kb_docs(spec,state)")
    op.execute("""CREATE TABLE kb_chunks(
        id bigserial PRIMARY KEY, doc text NOT NULL REFERENCES kb_docs(id),
        parent_start int NOT NULL,parent_end int NOT NULL,child_start int NOT NULL,child_end int NOT NULL,
        UNIQUE(doc,child_start))""")
    op.execute("""CREATE TABLE kb_jobs(
        doc text PRIMARY KEY REFERENCES kb_docs(id), action text NOT NULL, status text NOT NULL,
        attempt int NOT NULL DEFAULT 0, lease_until timestamptz, lease text,
        error text NOT NULL DEFAULT '', updated_at timestamptz NOT NULL DEFAULT now())""")
    op.execute(
        """CREATE TABLE kb_index(id int PRIMARY KEY CHECK (id=1), collection text NOT NULL)"""
    )
    op.execute(
        "INSERT INTO kb_index VALUES(1,'pb_'||replace(gen_random_uuid()::text,'-',''))"
    )


def downgrade():
    for t in ("kb_index", "kb_jobs", "kb_chunks", "kb_docs"):
        op.drop_table(t)
