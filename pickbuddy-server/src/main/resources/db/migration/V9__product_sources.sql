-- Existing snapshots were all captured by the original JD adapter.
ALTER TABLE discovery DROP INDEX sku,
  MODIFY sku varchar(96) COLLATE utf8mb4_bin NOT NULL,
  ADD platform varchar(32) NOT NULL DEFAULT 'jd',
  ADD channel varchar(60) NOT NULL DEFAULT '京东',
  ADD url varchar(1024) NOT NULL DEFAULT '',
  ADD UNIQUE KEY channel_sku(platform,sku);
UPDATE discovery SET url=CONCAT('https://item.jd.com/',sku,'.html');
DROP TRIGGER discovery_version;
CREATE TRIGGER discovery_version BEFORE UPDATE ON discovery FOR EACH ROW
 SET NEW.version=OLD.version+IF(NEW.title<>OLD.title OR NEW.spec<>OLD.spec OR NEW.seller<>OLD.seller
    OR NEW.price<>OLD.price OR NEW.channel<>OLD.channel OR NEW.url<>OLD.url,1,0);
