"""Keep the rights statement with its revision and allow multi-model source URLs."""

from alembic import op

revision = "011"
down_revision = "010"


def upgrade():
    op.execute("ALTER TABLE kb_docs ADD COLUMN rights text NOT NULL DEFAULT ''")
    op.execute(
        "ALTER TABLE kb_docs DROP CONSTRAINT kb_docs_submitted_by_kind_origin_revision_key"
    )
    op.execute("""CREATE UNIQUE INDEX kb_submission ON kb_docs(submitted_by,kind,origin,revision)
                  WHERE owner_id IS NOT NULL""")
    op.execute(
        """CREATE UNIQUE INDEX kb_guide_origin ON kb_docs(origin,revision,spec) WHERE kind='选购指南'"""
    )
    op.execute(
        """CREATE UNIQUE INDEX kb_guide_live ON kb_docs(origin,spec) WHERE kind='选购指南' AND state='live'"""
    )


def downgrade():
    op.execute("ALTER TABLE kb_docs ADD UNIQUE(submitted_by,kind,origin,revision)")
    for idx in ("kb_submission", "kb_guide_origin", "kb_guide_live"):
        op.execute("DROP INDEX " + idx)
    op.execute("ALTER TABLE kb_docs DROP COLUMN rights")
