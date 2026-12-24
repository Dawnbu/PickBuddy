ALTER TABLE personal
 ADD COLUMN rid varchar(32), ADD COLUMN decision varchar(20),
 ADD COLUMN amount int, ADD COLUMN purchased date, ADD COLUMN note text,
 ADD COLUMN version bigint NOT NULL DEFAULT 1, ADD KEY(uid,rid);

ALTER TABLE ticket
 ADD COLUMN rid varchar(32), ADD COLUMN handler bigint, ADD COLUMN reviewer bigint,
 ADD COLUMN publisher bigint, ADD COLUMN draft text, ADD COLUMN appeal text,
 ADD KEY(uid,rid);

CREATE TABLE ticket_revision (
 ticket_id bigint NOT NULL, version bigint NOT NULL, actor bigint NOT NULL,
 action varchar(30) NOT NULL, response text, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
 PRIMARY KEY(ticket_id,version),
 FOREIGN KEY(ticket_id) REFERENCES ticket(id) ON DELETE CASCADE
);
