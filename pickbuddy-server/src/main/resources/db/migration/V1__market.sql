CREATE TABLE IF NOT EXISTS account (
 id bigint PRIMARY KEY AUTO_INCREMENT, username varchar(60) NOT NULL UNIQUE, nickname varchar(60) NOT NULL,
 password_hash varchar(240) NOT NULL, kind varchar(20) NOT NULL DEFAULT 'USER',
 enabled boolean DEFAULT true, consent boolean DEFAULT false, sample boolean DEFAULT false,
 recovery varchar(64), created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3));
CREATE TABLE IF NOT EXISTS login_token (digest char(64) PRIMARY KEY, uid bigint NOT NULL, expires datetime NOT NULL, KEY(uid));
CREATE TABLE IF NOT EXISTS shop (
 id bigint PRIMARY KEY AUTO_INCREMENT, owner bigint NOT NULL, name varchar(100) NOT NULL, description varchar(500) DEFAULT '',
 state varchar(20) DEFAULT 'PENDING', reason varchar(250), version bigint DEFAULT 1, KEY(owner));
CREATE TABLE IF NOT EXISTS shop_member(shop_id bigint, uid bigint, duty varchar(20), PRIMARY KEY(shop_id,uid));
CREATE TABLE IF NOT EXISTS listing (
 id bigint PRIMARY KEY AUTO_INCREMENT, shop_id bigint NOT NULL, category varchar(40) NOT NULL,
 brand varchar(60) NOT NULL, model varchar(120) NOT NULL, spec varchar(120) NOT NULL,
 description varchar(1200) NOT NULL, price int NOT NULL CHECK(price>0), freight int DEFAULT 0 CHECK(freight>=0),
 state varchar(20) DEFAULT 'PENDING', version bigint DEFAULT 1, reason varchar(250),
 UNIQUE(shop_id,brand,model,spec), KEY(state,category,price,id));
CREATE TABLE IF NOT EXISTS stock (
 listing_id bigint PRIMARY KEY, available int NOT NULL CHECK(available>=0), locked int DEFAULT 0 CHECK(locked>=0),
 sold int DEFAULT 0 CHECK(sold>=0), reserved int DEFAULT 0 CHECK(reserved>=0));
CREATE TABLE IF NOT EXISTS ledger (object_id varchar(80), item_id bigint, action varchar(32), qty int, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
 PRIMARY KEY(object_id,item_id,action));
CREATE TABLE IF NOT EXISTS price_history(id bigint AUTO_INCREMENT PRIMARY KEY, listing_id bigint, price int, version bigint,
 changed_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), UNIQUE(listing_id,version));
CREATE TRIGGER IF NOT EXISTS listing_version BEFORE UPDATE ON listing FOR EACH ROW SET NEW.version=OLD.version+1;
CREATE TRIGGER IF NOT EXISTS shop_version BEFORE UPDATE ON shop FOR EACH ROW SET NEW.version=OLD.version+1;
CREATE TRIGGER IF NOT EXISTS listing_history AFTER UPDATE ON listing FOR EACH ROW INSERT INTO price_history(listing_id,price,version) VALUES(NEW.id,NEW.price,NEW.version);

CREATE TABLE IF NOT EXISTS campaign (
 id bigint PRIMARY KEY AUTO_INCREMENT, title varchar(100) NOT NULL, kind varchar(20) NOT NULL,
 shop_id bigint, listing_id bigint, category varchar(40), threshold_cents int NOT NULL, discount int NOT NULL,
 total int NOT NULL, remaining int NOT NULL CHECK(remaining>=0), starts datetime(3) NOT NULL, ends datetime(3) NOT NULL,
 expires datetime(3) NOT NULL, state varchar(20) NOT NULL, version bigint DEFAULT 1, epoch int DEFAULT 1,
 KEY(state,ends));
CREATE TRIGGER IF NOT EXISTS campaign_version BEFORE UPDATE ON campaign FOR EACH ROW SET NEW.version=OLD.version+IF(NEW.state<>OLD.state OR NEW.starts<>OLD.starts OR NEW.ends<>OLD.ends OR NEW.discount<>OLD.discount OR NEW.threshold_cents<>OLD.threshold_cents OR NEW.title<>OLD.title OR NEW.expires<>OLD.expires,1,0);
CREATE TABLE IF NOT EXISTS claim_intent (
 id char(32) PRIMARY KEY, uid bigint NOT NULL, campaign_id bigint NOT NULL, epoch int NOT NULL, req varchar(80) NOT NULL,
 state varchar(20) NOT NULL, reason varchar(150), address_id bigint, result_id varchar(64),
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), updated_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
 UNIQUE(campaign_id,uid,req), KEY(uid,created_at), KEY(state,updated_at));
CREATE TABLE IF NOT EXISTS claim_order(id char(32) PRIMARY KEY, uid bigint, campaign_id bigint, UNIQUE(uid,campaign_id));
CREATE TABLE IF NOT EXISTS coupon (
 id char(32) PRIMARY KEY, uid bigint, campaign_id bigint, state varchar(20) DEFAULT 'AVAILABLE',
 locked_order char(32), UNIQUE(uid,campaign_id), KEY(uid,state));
CREATE TABLE IF NOT EXISTS address (id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, detail varchar(250), version bigint DEFAULT 1, KEY(uid));
CREATE TABLE IF NOT EXISTS cart(uid bigint, listing_id bigint, qty int NOT NULL CHECK(qty>0 AND qty<=99), version bigint DEFAULT 1, PRIMARY KEY(uid,listing_id));
CREATE TABLE IF NOT EXISTS quote (id char(32) PRIMARY KEY, uid bigint, snapshot json, expires datetime(3),used_by char(32));
CREATE TABLE IF NOT EXISTS trade_order (
 id char(32) PRIMARY KEY, uid bigint NOT NULL, shop_id bigint NOT NULL, req varchar(90) NOT NULL, quote_id char(32),
 claim_id char(32) UNIQUE, coupon_id char(32), state varchar(24) NOT NULL, amount int NOT NULL CHECK(amount>=0),
 snapshot json NOT NULL, deadline datetime(3) NOT NULL, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
 completed_at datetime(3), shipment varchar(100), version bigint DEFAULT 1,
 UNIQUE(uid,req), KEY(state,deadline), KEY(uid,created_at), KEY(shop_id,created_at));
CREATE TABLE IF NOT EXISTS order_line(order_id char(32), listing_id bigint, qty int, amount int, PRIMARY KEY(order_id,listing_id));
CREATE TABLE IF NOT EXISTS payment(id char(32) PRIMARY KEY, order_id char(32), req varchar(90), amount int, state varchar(24),
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), UNIQUE(order_id,req));
CREATE TABLE IF NOT EXISTS refund(id char(32) PRIMARY KEY, payment_id char(32) UNIQUE, amount int, reason varchar(400), state varchar(24),
 updated_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3));
CREATE TABLE IF NOT EXISTS audit (id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, action varchar(60), ref varchar(100), detail varchar(500),
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(ref));
CREATE TABLE IF NOT EXISTS outbox (
 event_id varchar(90) PRIMARY KEY, topic varchar(60) NOT NULL, body json NOT NULL, state varchar(20) DEFAULT 'READY',
 attempt int DEFAULT 0, due datetime(3) DEFAULT CURRENT_TIMESTAMP(3), lease char(32), error varchar(200),
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(state,due));
CREATE TABLE IF NOT EXISTS inbox (
 group_id varchar(60), event_id varchar(90), digest char(64), received_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
 PRIMARY KEY(group_id,event_id));
CREATE TABLE IF NOT EXISTS incident (
 id varchar(100) PRIMARY KEY, reason varchar(255), details json, state varchar(24) DEFAULT 'OPEN',
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3));
CREATE TABLE IF NOT EXISTS notice (id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, body varchar(500), ref varchar(90), seen boolean DEFAULT false,
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(uid,id));
CREATE TABLE IF NOT EXISTS post (id bigint PRIMARY KEY AUTO_INCREMENT, uid bigint, listing_id bigint, title varchar(180),
 body text, kind varchar(24), state varchar(20), relation varchar(60), version bigint DEFAULT 1, granted boolean DEFAULT false,
 order_id char(32), created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), UNIQUE(order_id,listing_id), KEY(state,id), KEY(listing_id,state));
CREATE TABLE IF NOT EXISTS reply (id bigint PRIMARY KEY AUTO_INCREMENT, uid bigint, post_id bigint, body varchar(1000),
 created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(post_id));
CREATE TABLE IF NOT EXISTS reaction (uid bigint, kind varchar(24), target bigint, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), PRIMARY KEY(uid,kind,target), KEY(kind,target));
CREATE TABLE IF NOT EXISTS personal (id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, kind varchar(30), body text, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), KEY(uid,id));
CREATE TABLE IF NOT EXISTS ticket(id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, kind varchar(30), ref varchar(80), detail text,
 state varchar(30) DEFAULT 'OPEN', answer text, version bigint DEFAULT 1, KEY(uid,id));
CREATE TABLE IF NOT EXISTS tracking (id bigint AUTO_INCREMENT PRIMARY KEY, uid bigint, listing_id bigint, target int, state varchar(16), expires datetime,
 last_version bigint DEFAULT 0, last_available int DEFAULT -1, KEY(state,expires));
CREATE TABLE IF NOT EXISTS chat_session (id char(32) PRIMARY KEY,uid bigint,title varchar(100),version bigint DEFAULT 0, current_run char(32),
 changed_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),KEY(uid,changed_at));
CREATE TABLE IF NOT EXISTS chat_run (id char(32) PRIMARY KEY,sid char(32),uid bigint,req varchar(90), question text, version bigint,
 state varchar(24), params json, answer json, created_at datetime(3) DEFAULT CURRENT_TIMESTAMP(3), UNIQUE(sid,req), KEY(sid,version));
CREATE TABLE IF NOT EXISTS run_event (seq bigint PRIMARY KEY AUTO_INCREMENT,rid char(32),label varchar(150),state varchar(24),KEY(rid,seq));
