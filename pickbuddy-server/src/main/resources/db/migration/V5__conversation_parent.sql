-- Pin the chosen branch before a new run replaces chat_session.current_run.
ALTER TABLE chat_run ADD parent_run char(32) NULL;
