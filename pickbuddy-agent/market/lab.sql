CREATE TABLE IF NOT EXISTS audit_log(
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,created_at timestamptz NOT NULL DEFAULT now(),
      actor text NOT NULL, action text NOT NULL, target text NOT NULL, code integer NOT NULL,
      reason text NOT NULL,scope text NOT NULL,prior jsonb NOT NULL,afterward jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS rag_sets(
        id text PRIMARY KEY, name text NOT NULL, cases jsonb NOT NULL, corpus jsonb NOT NULL,
        created_at timestamptz DEFAULT now(), frozen boolean NOT NULL DEFAULT false, author text NOT NULL);
CREATE TABLE IF NOT EXISTS rag_runs(
        id text PRIMARY KEY, dataset text NOT NULL REFERENCES rag_sets(id), config jsonb NOT NULL,
        state text NOT NULL, created_at timestamptz DEFAULT now(), reserved int NOT NULL DEFAULT 0,
        lease text, lease_until timestamptz, error text NOT NULL DEFAULT '', actor text NOT NULL);
CREATE TABLE IF NOT EXISTS rag_results(
        experiment text REFERENCES rag_runs(id), sample text NOT NULL, status text NOT NULL,
        result jsonb NOT NULL, PRIMARY KEY(experiment,sample));
CREATE TABLE IF NOT EXISTS rag_reviews(
        id bigserial PRIMARY KEY, experiment text NOT NULL, sample text NOT NULL, reason text NOT NULL,
        actor text NOT NULL, created_at timestamptz DEFAULT now(),
        FOREIGN KEY(experiment,sample) REFERENCES rag_results(experiment,sample));
CREATE TABLE IF NOT EXISTS rag_eval_vectors(
        digest text PRIMARY KEY, dense real[] NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS rag_grades(
        experiment text NOT NULL, sample text NOT NULL, judge text NOT NULL,
        scores jsonb NOT NULL, actor text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(experiment, sample, judge),
        FOREIGN KEY(experiment, sample) REFERENCES rag_results(experiment,sample));
CREATE TABLE IF NOT EXISTS agent_configs(
        id text PRIMARY KEY, settings jsonb NOT NULL, actor text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), published boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS agent_active(singleton boolean PRIMARY KEY CHECK(singleton),
        config text NOT NULL REFERENCES agent_configs, version int NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS agent_trials(
        id text PRIMARY KEY, actor text NOT NULL, created_at timestamptz DEFAULT now(),
        plan jsonb NOT NULL, state text NOT NULL, results jsonb NOT NULL DEFAULT '{}',
        reviews jsonb NOT NULL DEFAULT '[]', error text NOT NULL DEFAULT '',
        scripts jsonb NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS bad_cases(
            id text PRIMARY KEY, source text UNIQUE NOT NULL, kind text NOT NULL,
            rid text REFERENCES trace(rid) ON DELETE SET NULL,
            category text NOT NULL DEFAULT '', state text NOT NULL DEFAULT 'pending',
            script jsonb, actor text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            outcome text, report text REFERENCES agent_trials(id)
        );

-- Enqueue the next unit in the same transaction as the durable state.
CREATE OR REPLACE FUNCTION enqueue_evaluation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.state='queued' AND (TG_OP='INSERT' OR OLD.state IS DISTINCT FROM 'queued') THEN
    INSERT INTO outgoing(eid,topic,payload) VALUES(replace(gen_random_uuid()::text,'-',''),'job.lab',jsonb_build_object('kind',TG_TABLE_NAME));
 END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER queue_agent AFTER INSERT OR UPDATE OF state ON agent_trials
 FOR EACH ROW EXECUTE FUNCTION enqueue_evaluation();
CREATE OR REPLACE TRIGGER queue_rag AFTER INSERT OR UPDATE OF state ON rag_runs
 FOR EACH ROW EXECUTE FUNCTION enqueue_evaluation();
