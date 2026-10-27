"""Account ownership and immutable conversation history."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""CREATE TABLE users (
      id text PRIMARY KEY, username_norm text UNIQUE NOT NULL, password_hash text NOT NULL,
      recovery_digest bytea NOT NULL, nickname text NOT NULL, avatar_id int NOT NULL DEFAULT 0,
      consent_version int, consented_at timestamptz, revoked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE user_sessions (
      token_digest bytea PRIMARY KEY, user_id text NOT NULL REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL,
      revoked_at timestamptz)""")
    op.create_index("user_sessions_user", "user_sessions", ["user_id"])
    op.execute("""ALTER TABLE sessions ADD owner_id text REFERENCES users(id),
      ADD title text NOT NULL DEFAULT '新的选购', ADD title_version int NOT NULL DEFAULT 0,
      ADD created_at timestamptz, ADD last_message_at timestamptz, ADD create_key text,
      ADD UNIQUE(owner_id,create_key)""")
    op.create_index(
        "sessions_recent", "sessions", ["owner_id", "last_message_at", "id"]
    )
    op.create_index("runs_session", "runs", ["sid"])
    op.execute("""CREATE TABLE messages (
      id text PRIMARY KEY, sid text NOT NULL REFERENCES sessions(id), ordinal int NOT NULL,
      rid text NOT NULL REFERENCES runs(id), version int NOT NULL, kind text NOT NULL,
      body text NOT NULL, view_json jsonb, source_seq int, created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(sid, ordinal), UNIQUE(rid,source_seq))""")
    op.execute("""CREATE TABLE need_revisions (
      sid text REFERENCES sessions(id), version int, rid text NOT NULL REFERENCES runs(id),
      input_delta jsonb NOT NULL, effective_json jsonb NOT NULL, pending_json jsonb NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(sid,version))""")
    # Anonymous runs cannot resume after cutover.
    op.execute("""UPDATE runs SET state='Cancelled', snapshot=snapshot ||
       jsonb_build_object('state','Cancelled','progress','升级结束','ended',extract(epoch from now()),
       'impact','cancelled','stop_reason','upgrade')
       WHERE state NOT IN ('Completed','Failed','Cancelled')""")


def downgrade():
    raise RuntimeError("请从升级前备份恢复，禁止将账号数据降级到匿名接口")
