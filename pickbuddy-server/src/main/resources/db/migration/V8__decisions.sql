CREATE TABLE discovery (
 id bigint AUTO_INCREMENT PRIMARY KEY, sku varchar(16) NOT NULL UNIQUE, title varchar(240) NOT NULL,
 spec varchar(240) NOT NULL, seller varchar(100) NOT NULL, price int NOT NULL, observed_ms bigint NOT NULL,
 version bigint NOT NULL DEFAULT 1, touched datetime(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3), KEY(touched)
);
CREATE TRIGGER discovery_version BEFORE UPDATE ON discovery FOR EACH ROW
 SET NEW.version=OLD.version+IF(NEW.title<>OLD.title OR NEW.spec<>OLD.spec OR NEW.seller<>OLD.seller OR NEW.price<>OLD.price,1,0);
CREATE TABLE discovery_interest (
 product_id bigint NOT NULL, uid bigint NOT NULL, seen_ms bigint NOT NULL, PRIMARY KEY(product_id,uid),
 KEY(seen_ms), FOREIGN KEY(product_id) REFERENCES discovery(id) ON DELETE CASCADE
);
CREATE TABLE decision_order (
 id char(32) PRIMARY KEY, uid bigint NOT NULL, req varchar(80) NOT NULL, units int NOT NULL,
 amount int NOT NULL, coupon_id char(32), state varchar(16) NOT NULL DEFAULT 'PENDING',
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), deadline datetime(3) NOT NULL, paid_at datetime(3),
 UNIQUE(uid,req), KEY(state,deadline), KEY(uid,created_at)
);
CREATE TABLE decision_balance (
 uid bigint PRIMARY KEY, available int NOT NULL DEFAULT 3 CHECK (available>=0)
);
CREATE TABLE decision_ledger (
 id char(32) PRIMARY KEY, uid bigint NOT NULL, units int NOT NULL, state varchar(16) NOT NULL,
 rid char(32) UNIQUE, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(uid,created_at), KEY(state,created_at)
);
INSERT INTO campaign(title,kind,category,threshold_cents,discount,total,remaining,starts,ends,expires,state)
VALUES('AI 决策套餐满 9.9 减 5','LIMITED','AI决策套餐',990,500,1000,1000,NOW(3),NOW(3)+INTERVAL 30 DAY,NOW(3)+INTERVAL 37 DAY,'PREPARING');
