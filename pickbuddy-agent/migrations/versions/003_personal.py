"""Personal records, immutable message links and feedback."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("ALTER TABLE messages ADD evidence_ids text[]")
    op.execute("ALTER TABLE users ADD personal_version bigint NOT NULL DEFAULT 0")
    op.execute("""CREATE TABLE personal_receipts (
        owner_id text REFERENCES users(id), request_id text, digest text NOT NULL,
        version bigint NOT NULL, PRIMARY KEY(owner_id,request_id))""")
    op.execute("""CREATE TABLE favorites (
        id text PRIMARY KEY, owner_id text NOT NULL REFERENCES users(id),
        message_id text REFERENCES messages(id) ON DELETE SET NULL,
        category text NOT NULL, target text NOT NULL, item jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,category,target))""")
    op.execute("""CREATE TABLE purchases (
        id text PRIMARY KEY, owner_id text NOT NULL REFERENCES users(id),
        message_id text REFERENCES messages(id) ON DELETE SET NULL,
        name text NOT NULL, paid_cents bigint CHECK(paid_cents>=0), purchased_on date,
        private_note text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE saved_plans (
        id text PRIMARY KEY, message_id text UNIQUE NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE decision_revisions (
        revision bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        message_id text NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        outcome text NOT NULL, reason text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        CHECK(outcome IN ('bought','keep','defer','abandon','unneeded')),
        CHECK(outcome!='defer' OR length(btrim(reason))>0))""")
    op.execute("""CREATE TABLE ratings (
        message_id text PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
        helpful boolean NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE corrections (
        id text PRIMARY KEY, message_id text NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        category text NOT NULL, target text NOT NULL, evidence_key text,
        detail text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    for table in ("favorites", "purchases", "decision_revisions", "corrections"):
        op.create_index(table + "_message", table, ["message_id"])
    op.create_index("purchases_owner", "purchases", ["owner_id"])


def downgrade():
    for table in (
        "corrections",
        "ratings",
        "decision_revisions",
        "saved_plans",
        "purchases",
        "favorites",
        "personal_receipts",
    ):
        op.drop_table(table)
    op.drop_column("messages", "evidence_ids")
    op.drop_column("users", "personal_version")
