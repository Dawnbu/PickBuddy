"""Versioned shopping settings, owner-scoped endpoints and isolated evaluations."""

from alembic import op

revision = "013"
down_revision = "012"


def upgrade():
    op.execute("""CREATE TABLE agent_configs(
        id text PRIMARY KEY, settings jsonb NOT NULL, actor text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), published boolean NOT NULL DEFAULT false);
    CREATE TABLE agent_active(singleton boolean PRIMARY KEY CHECK(singleton),
        config text NOT NULL REFERENCES agent_configs, version int NOT NULL DEFAULT 1);
    CREATE TABLE agent_trials(
        id text PRIMARY KEY, actor text NOT NULL, created_at timestamptz DEFAULT now(),
        plan jsonb NOT NULL, state text NOT NULL, results jsonb NOT NULL DEFAULT '{}',
        reviews jsonb NOT NULL DEFAULT '[]', error text NOT NULL DEFAULT '');
    CREATE TABLE model_profiles(
        id text PRIMARY KEY, owner_id text REFERENCES users ON DELETE CASCADE NOT NULL,
        name text NOT NULL, base text NOT NULL, model text NOT NULL, secret bytea NOT NULL,
        version int NOT NULL DEFAULT 1, tested text NOT NULL DEFAULT '');
    CREATE INDEX profile_owner ON model_profiles(owner_id);
    ALTER TABLE users ADD COLUMN default_profile text REFERENCES model_profiles ON DELETE SET NULL;
    ALTER TABLE sessions ADD COLUMN profile_id text, ADD COLUMN profile_version int,
        ADD COLUMN selection int NOT NULL DEFAULT 0""")


def downgrade():
    op.execute("""ALTER TABLE sessions DROP COLUMN profile_id, DROP COLUMN profile_version, DROP COLUMN selection;
        ALTER TABLE users DROP COLUMN default_profile;
        DROP TABLE model_profiles, agent_trials, agent_active, agent_configs""")
