CREATE TABLE IF NOT EXISTS memory_clock (
    uid bigint PRIMARY KEY, epoch bigint NOT NULL DEFAULT 1
);
ALTER TABLE preference
    ADD COLUMN IF NOT EXISTS scope text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS scene text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS attribute text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS strength text NOT NULL DEFAULT 'soft',
    ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS expires_at timestamptz,
    ADD COLUMN IF NOT EXISTS changed timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS manual boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS indexed boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS previous text,
    ADD COLUMN IF NOT EXISTS last_seq bigint NOT NULL DEFAULT 0,
    DROP CONSTRAINT IF EXISTS preference_uid_body_key;
UPDATE preference SET attribute=body, manual=(sid IS NULL) WHERE attribute='';
CREATE UNIQUE INDEX IF NOT EXISTS memory_feature ON preference(uid,scope,scene,attribute);
CREATE TABLE IF NOT EXISTS memory_source(
    atom bigint REFERENCES preference(id) ON DELETE CASCADE,
    sid text NOT NULL,rid text NOT NULL,quote text NOT NULL,
    PRIMARY KEY(atom,rid)
);
CREATE INDEX IF NOT EXISTS memory_sessions ON memory_source(sid);
INSERT INTO memory_source(atom,sid,rid,quote)
    SELECT id,sid,'legacy',body FROM preference WHERE sid IS NOT NULL ON CONFLICT DO NOTHING;
UPDATE preference SET sid=NULL WHERE sid IS NOT NULL;
CREATE TABLE IF NOT EXISTS memory_turn(
    rid text PRIMARY KEY,uid bigint NOT NULL, sid text NOT NULL, epoch bigint NOT NULL,
    snapshot jsonb NOT NULL, processed boolean NOT NULL DEFAULT false,
    seq bigserial UNIQUE
);
CREATE INDEX IF NOT EXISTS memory_turn_owner ON memory_turn(uid,sid);
CREATE TABLE IF NOT EXISTS memory_cleanup(id bigint PRIMARY KEY);
CREATE OR REPLACE FUNCTION forget_vector() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO memory_cleanup VALUES(OLD.id) ON CONFLICT DO NOTHING;
    RETURN OLD;
END $$;
CREATE OR REPLACE TRIGGER remove_vector AFTER DELETE ON preference
    FOR EACH ROW EXECUTE FUNCTION forget_vector();
CREATE OR REPLACE VIEW memory_active AS
    SELECT * FROM preference WHERE status='active' AND (expires_at IS NULL OR expires_at>now());
CREATE OR REPLACE VIEW memory_overview AS
    SELECT uid,scope,jsonb_agg(jsonb_build_object(
        'id',id,'version',version,'attribute',attribute,'scene',scene)
        ORDER BY changed DESC,id DESC) AS items
    FROM memory_active GROUP BY uid,scope;
CREATE INDEX IF NOT EXISTS memory_expiry ON preference(expires_at) WHERE indexed AND status='active';
