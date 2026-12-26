-- Upgrade only the single administrator of an existing seeded installation.
SET @initial_admin = (
  SELECT IF(COUNT(*)=1 AND MAX(sample)=1 AND MAX(enabled)=1, MAX(id), NULL)
  FROM account WHERE kind IN ('ADMIN','SUPER_ADMIN')
);
DELETE t FROM login_token t JOIN account a ON a.id=t.uid
WHERE a.id=@initial_admin OR a.kind IN ('SUPPORT','REVIEWER','PUBLISHER','AUDITOR');
UPDATE account SET kind='SUPER_ADMIN' WHERE id=@initial_admin AND kind='ADMIN';
UPDATE account SET kind='USER' WHERE kind IN ('SUPPORT','REVIEWER','PUBLISHER','AUDITOR');
ALTER TABLE account ADD CONSTRAINT account_kind CHECK (kind IN ('USER','ADMIN','SUPER_ADMIN'));
