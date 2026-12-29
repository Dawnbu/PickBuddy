-- Keep article metadata independently of the retired store catalogue.
ALTER TABLE post ADD category varchar(100), ADD model varchar(255);
UPDATE post p JOIN listing l ON p.listing_id=l.id SET p.category=l.category,p.model=l.model;
DELETE r FROM reply r JOIN post p ON p.id=r.post_id WHERE p.kind='REVIEW';
DELETE r FROM reaction r LEFT JOIN post p ON p.id=r.target
 WHERE r.kind IN ('shop','favorite') OR (r.kind IN ('like','save') AND p.kind='REVIEW');
INSERT INTO outbox(event_id,topic,body)
 SELECT REPLACE(UUID(),'-',''),'knowledge.purge',JSON_OBJECT('postId',id,'version',version+1)
 FROM post WHERE kind='REVIEW' AND granted=1;
DELETE FROM post WHERE kind='REVIEW';
ALTER TABLE post DROP INDEX order_id, DROP INDEX listing_id, DROP listing_id, DROP order_id;

-- Only seeded merchant accounts are disposable. Registered users lose shop membership only.
DELETE t FROM login_token t JOIN account a ON a.id=t.uid JOIN shop s ON s.owner=a.id
 WHERE a.sample=1 AND a.kind='USER';
DELETE a FROM account a JOIN shop s ON s.owner=a.id WHERE a.sample=1 AND a.kind='USER'
 AND NOT EXISTS(SELECT 1 FROM post p WHERE p.uid=a.id)
 AND NOT EXISTS(SELECT 1 FROM chat_session c WHERE c.uid=a.id)
 AND NOT EXISTS(SELECT 1 FROM decision_order d WHERE d.uid=a.id);
CREATE TEMPORARY TABLE old_campaign AS SELECT id FROM campaign
 WHERE NOT(category <=> 'AI决策套餐') OR kind='ITEM' OR shop_id IS NOT NULL OR listing_id IS NOT NULL;
CREATE TEMPORARY TABLE old_ref(id varchar(90) PRIMARY KEY);
INSERT IGNORE INTO old_ref SELECT id FROM trade_order;
INSERT IGNORE INTO old_ref SELECT i.id FROM claim_intent i JOIN old_campaign c ON i.campaign_id=c.id;
INSERT IGNORE INTO old_ref SELECT id FROM payment;
INSERT IGNORE INTO old_ref SELECT id FROM refund;
DELETE n FROM notice n JOIN old_ref r ON n.ref=r.id;
DELETE FROM audit WHERE action LIKE 'shop.%' OR action LIKE 'listing.%' OR action LIKE 'order.%'
 OR action IN ('ship','receive','after-sales','review','cancel','member.ALL','member.PRODUCT','member.PROMOTION','member.SHIPPING');
DELETE a FROM audit a JOIN old_campaign c ON a.ref=CAST(c.id AS CHAR) WHERE a.action LIKE 'campaign.%';
DELETE FROM outbox WHERE topic='catalog.changed' AND body->>'$.type' IN ('shop','listing');
DELETE e FROM outbox e JOIN old_ref r ON COALESCE(e.body->>'$.claimId',e.body->>'$.ref')=r.id
 WHERE e.topic IN ('claim.accepted','reserve.confirm','reserve.release','reserve.return','user.notice');
DELETE i FROM claim_intent i JOIN old_campaign c ON i.campaign_id=c.id;
DELETE i FROM claim_order i JOIN old_campaign c ON i.campaign_id=c.id;
DELETE i FROM coupon i JOIN old_campaign c ON i.campaign_id=c.id;
DELETE i FROM campaign i JOIN old_campaign c ON i.id=c.id;
DROP TEMPORARY TABLE old_ref, old_campaign;
ALTER TABLE campaign DROP shop_id, DROP listing_id;
ALTER TABLE claim_intent DROP address_id;
DROP TABLE tracking, cart, address, quote, payment, refund, order_line, trade_order,
 ledger, stock, price_history, listing, shop_member, shop, demo_batch, catalog_topic;
