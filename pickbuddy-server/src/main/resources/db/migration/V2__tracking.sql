ALTER TABLE tracking
  ADD signal_name varchar(16) NOT NULL DEFAULT 'PRICE',
  ADD scope_name varchar(16) NOT NULL DEFAULT 'SKU',
  ADD keyword varchar(90) DEFAULT '',
  ADD last_observed bigint DEFAULT -1,
  ADD period_seconds int DEFAULT 60,
  ADD next_check datetime DEFAULT CURRENT_TIMESTAMP,
  ADD offset_seconds int DEFAULT 0,
  ADD last_result varchar(150),
  ADD INDEX(state,next_check);
CREATE INDEX variants ON listing(brand,model,spec);
CREATE INDEX order_trace ON audit(uid,created_at);
