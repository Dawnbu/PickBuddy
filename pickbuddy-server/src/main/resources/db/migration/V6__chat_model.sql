ALTER TABLE chat_session ADD COLUMN model_ref varchar(180) NOT NULL DEFAULT '',
    ADD COLUMN selection bigint NOT NULL DEFAULT 0;
ALTER TABLE chat_run ADD COLUMN model_ref varchar(180) NOT NULL DEFAULT '';
