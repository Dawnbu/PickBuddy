package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.*;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.http.ResponseEntity;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class Claims {

  final Db db;
  final StringRedisTemplate redis;
  private final String consumer = id();

  Claims(Db db, StringRedisTemplate redis) {
    this.db = db;
    this.redis = redis;
  }

  static String key(long campaign, int epoch) {
    return "sale:{" + campaign + ":" + epoch + "}:";
  }

  static final DefaultRedisScript<Long> INIT = new DefaultRedisScript<>(
    """
    if redis.call('exists',KEYS[1])==1 then return 0 end
    if redis.call('exists',KEYS[2])==1 then return -1 end
    redis.call('xgroup','create',KEYS[2],'bridge','0','MKSTREAM')
    redis.call('set',KEYS[1],ARGV[1])
    return 1
    """,
    Long.class
  );
  static final String HOLD = """
    local me,req,claim,digest=ARGV[1],ARGV[2],ARGV[3],ARGV[4]
    local known=redis.call('hget',KEYS[2],me..':'..req)
    if known then
      if string.sub(known,34)~=digest then return 'CONFLICT' end
      return string.sub(known,1,32)
    end
    local old=redis.call('hget',KEYS[3],me)
    if old then return old end
    local tm=redis.call('time')
    local now=tm[1]*1000+math.floor(tm[2]/1000)
    if now<tonumber(ARGV[5]) or now>=tonumber(ARGV[6]) then return 'INACTIVE' end
    if redis.call('type',KEYS[5]).ok~='stream' or redis.call('exists',KEYS[1])==0 then return 'UNAVAILABLE' end
    local state=redis.call('type',KEYS[4]).ok
    if state~='hash' and state~='none' then return 'UNAVAILABLE' end
    if tonumber(redis.call('get',KEYS[1]))<=0 then return 'SOLD_OUT' end
    redis.call('decr',KEYS[1])
    redis.call('hset',KEYS[2],me..':'..req,claim..':'..digest)
    redis.call('hset',KEYS[3],me,claim)
    redis.call('hset',KEYS[4],claim,'HELD')
    """;
  static final DefaultRedisScript<String> RESERVE = new DefaultRedisScript<>(
    HOLD + """
    redis.call('xadd',KEYS[5],'*','claim',claim,'uid',me,'req',req,'address',ARGV[7],'price',ARGV[8])
    return claim
    """,
    String.class
  );

  static final DefaultRedisScript<Long> SETTLE = new DefaultRedisScript<>(
    """
    local status=redis.call('hget',KEYS[3],ARGV[2])
    if status==ARGV[3] or status=='RETURNED' or status=='RELEASED' then return 0 end
    if redis.call('hget',KEYS[2],ARGV[1])~=ARGV[2] then return -1 end
    if status~='HELD' and not (ARGV[3]=='RETURNED' and status=='CREATED') then return -1 end
    if ARGV[3]~='CREATED' then
      if not redis.call('get',KEYS[1]) then return -1 end
      redis.call('incr',KEYS[1])
      if ARGV[3]=='RELEASED' then redis.call('hdel',KEYS[2],ARGV[1]) end
    end
    redis.call('hset',KEYS[3],ARGV[2],ARGV[3])
    return 1
    """,
    Long.class
  );

  // Read new records and reclaim idle pending entries. XACK is issued only after MySQL commit.
  static final DefaultRedisScript<String> READ = new DefaultRedisScript<>(
    """
    if redis.call('exists',KEYS[1])==0 then return '[]' end
    local p=redis.call('xautoclaim',KEYS[1],'bridge',ARGV[1],30000,'0-0','COUNT',40)
    if #p[2]>0 then return cjson.encode(p[2]) end
    local x=redis.call('xreadgroup','GROUP','bridge',ARGV[1],'COUNT',60,'STREAMS',KEYS[1],'>')
    if not x then return '[]' end
    return cjson.encode(x[1][2])
    """,
    String.class
  );

  @Scheduled(fixedDelay = 1000)
  void prepare() {
    for (var row : db.list(
      "SELECT id FROM campaign WHERE (state='ACTIVE' AND ends<=NOW(3)) OR state='STOPPED'"
    )) {
      long cid = row.path("id").asLong();
      db.atomic(() -> {
        var c = db.find(
          "SELECT * FROM campaign WHERE id=? AND (state='STOPPED' OR state='ACTIVE' AND ends<=NOW(3)) FOR UPDATE",
          cid
        );
        if (c == null) return null;
        if (c.path("kind").asText().equals("ITEM")) {
          int n = c.path("remaining").asInt();
          long item = c.path("listing_id").asLong();
          if (n > 0) {
            check(
              db.exec(
                "UPDATE stock SET available=available+?,reserved=reserved-? WHERE listing_id=? AND reserved>=?",
                n,
                n,
                item,
                n
              ) == 1,
              "活动库存需核查"
            );
            db.exec(
              "INSERT INTO ledger(object_id,item_id,action,qty) VALUES(?,?,'END_SALE',?)",
              "sale:" + cid,
              item,
              n
            );
          }
        }
        db.exec("UPDATE campaign SET state='ENDED' WHERE id=?", cid);
        db.event(
          "catalog.changed",
          obj()
            .put("type", "campaign")
            .put("ref", cid)
            .put("version", c.get("version").asLong() + 1)
        );
        return null;
      });
    }
    for (var c : db.list("SELECT * FROM campaign WHERE state='PREPARING'")) {
      long cid = c.get("id").asLong();
      if (!c.get("kind").asText().equals("NORMAL")) {
        String k = key(cid, c.get("epoch").asInt());
        var res = redis.execute(INIT, List.of(k + "stock", k + "stream"), c.get("remaining").asText());
        if (res == null || res < 0) continue;
      }
      db.atomic(() -> {
        if (db.exec("UPDATE campaign SET state='ACTIVE' WHERE id=? AND state='PREPARING'", cid) > 0) db.event(
          "catalog.changed",
          obj()
            .put("type", "campaign")
            .put("ref", cid)
            .put("version", c.get("version").asLong() + 1)
        );
        return null;
      });
    }
  }

  ObjectNode campaign(long cid) {
    return db.one(
      """
      SELECT c.*,CAST(UNIX_TIMESTAMP(starts)*1000 AS UNSIGNED) start_ms,
        CAST(UNIX_TIMESTAMP(ends)*1000 AS UNSIGNED) end_ms FROM campaign c WHERE id=?""",
      cid
    );
  }

  String reserve(
    DefaultRedisScript<String> script, ObjectNode c, long user, String req, String claim,
    JsonNode b, long address, long price
  ) {
    String k = key(c.get("id").asLong(), c.get("epoch").asInt());
    String result = redis.execute(
      script,
      List.of(k + "stock", k + "requests", k + "owners", k + "holds", k + "stream"),
      "" + user,
      req,
      claim,
      hash(b.toString()),
      c.get("start_ms").asText(),
      c.get("end_ms").asText(),
      "" + address,
      "" + price
    );
    require(result != null && !result.equals("UNAVAILABLE"), 503, "库存核对中");
    check(result.length() == 32, result);
    return result;
  }

  @PostMapping("/api/campaigns/{cid}/claims")
  ResponseEntity<?> claim(
    @PathVariable long cid,
    @RequestBody JsonNode b,
    @RequestHeader("Idempotency-Key") String req
  ) {
    requestKey(req);
    long user = uid();
    var c = campaign(cid);
    int epoch = c.path("epoch").asInt();
    String kind = c.get("kind").asText(),
      claim = hash(cid + ":" + epoch + ":" + user + ":" + req).substring(0, 32);
    var past =
      !kind.equals("NORMAL") && c.path("state").asText().equals("ACTIVE")
        ? null
        : db.find("SELECT id FROM claim_intent WHERE uid=? AND campaign_id=? AND req=?", user, cid, req);
    if (past != null) return ResponseEntity.ok(status(past.get("id").asText()));
    check(c.path("state").asText().equals("ACTIVE"), "INACTIVE");
    if (c.hasNonNull("shop_id")) check(
      db.num("SELECT COUNT(*) FROM shop WHERE id=? AND state='OPEN'", c.get("shop_id").asLong()) > 0,
      "暂停营业"
    );
    if (kind.equals("NORMAL")) {
      db.atomic(() -> {
        var existing = db.find("SELECT id FROM claim_order WHERE uid=? AND campaign_id=?", user, cid);
        check(existing == null, "已领取");
        db.exec(
          "INSERT INTO claim_intent(id,uid,campaign_id,epoch,req,state) VALUES(?,?,?,?,?,'RECORDED')",
          claim,
          user,
          cid,
          epoch,
          req
        );
        create(obj().put("claimId", claim).put("normal", true));
        return null;
      });
      return ResponseEntity.status(201).body(status(claim));
    }
    long address = 0,
      price = 0;
    if (kind.equals("ITEM")) {
      long addressId = b.path("addressId").asLong();
      address = db.one("SELECT id FROM address WHERE id=? AND uid=?", addressId, user).get("id").asLong();
      price = b.path("amount").asLong();
      check(price > 0, "请确认活动价");
    }
    String result = reserve(RESERVE, c, user, req, claim, b, address, price);
    return ResponseEntity.accepted().body(Map.of("claimId", result, "state", "HELD", "retryAfterMs", 800));
  }

  @GetMapping("/api/claims/{claim}")
  Object status(@PathVariable String claim) {
    var r = db.find(
      "SELECT id claimId,state,reason,result_id resultId,campaign_id FROM claim_intent WHERE id=? AND uid=?",
      claim,
      uid()
    );
    if (r == null) {
      for (var c : db.list("SELECT id,epoch FROM campaign WHERE kind<>'NORMAL'")) {
        String k = key(c.get("id").asLong(), c.get("epoch").asInt());
        if (claim.equals(redis.opsForHash().get(k + "owners", "" + uid()))) return Map.of(
          "claimId",
          claim,
          "state",
          "HELD"
        );
      }
      throw new Problem(404, "受理记录不存在");
    }
    return r;
  }

  @GetMapping("/api/me/claims")
  Object history(@RequestParam(defaultValue = "") String requestId) {
    return db.list(
      """
      SELECT i.id claimId,i.campaign_id,i.state,i.reason,i.result_id resultId,c.title,c.kind,c.category,i.created_at
      FROM claim_intent i JOIN campaign c ON c.id=i.campaign_id WHERE uid=? AND (?='' OR req=?)
      ORDER BY created_at DESC LIMIT 100""",
      uid(),
      requestId,
      requestId
    );
  }

  @GetMapping("/api/me/coupons")
  Object coupons() {
    return db.list(
      """
      SELECT u.id,u.campaign_id,c.shop_id,c.listing_id,c.category,c.title,c.discount,c.threshold_cents,c.expires,
      IF(u.state='AVAILABLE' AND c.expires<=NOW(),'EXPIRED',u.state) state FROM coupon u
      JOIN campaign c ON c.id=u.campaign_id WHERE u.uid=? ORDER BY c.expires""",
      uid()
    );
  }

  @Scheduled(fixedDelay = 120)
  void bridge() {
    for (var c : db.list(
      "SELECT id,epoch FROM campaign WHERE kind<>'NORMAL' AND state IN ('ACTIVE','STOPPED','ENDED')"
    )) {
      long cid = c.get("id").asLong();
      int epoch = c.get("epoch").asInt();
      String stream = key(cid, epoch) + "stream";
      var entries = db.parse(redis.execute(READ, List.of(stream), consumer));
      if (entries.isEmpty()) continue;
      var acks = new ArrayList<String>();
      db.atomic(() -> {
        for (var entry : entries) {
          var data = entry.get(1);
          String claim = data.get(1).asText();
          if (
            db.exec(
              """
              INSERT INTO claim_intent(id,uid,campaign_id,epoch,req,state,address_id)
              VALUES(?,?,?,?,?,'RECORDED',?) ON DUPLICATE KEY UPDATE id=id""",
              claim,
              data.get(3).asLong(),
              cid,
              epoch,
              data.get(5).asText(),
              data.get(7).asLong()
            ) == 1 &&
            db.num("SELECT COUNT(*) FROM outbox WHERE event_id=?", claim) == 0
          ) {
            db.event(
              claim,
              "claim.accepted",
              obj().put("claimId", claim).put("amount", data.get(9).asLong())
            );
          }
          acks.add(entry.get(0).asText());
        }
        return null;
      });
      redis.opsForStream().acknowledge(stream, "bridge", acks.toArray(String[]::new));
    }
  }

  void create(JsonNode payload) {
    String id = str(payload, "claimId", 32);
    var r = db.one("SELECT * FROM claim_intent WHERE id=? FOR UPDATE", id);
    if (!r.path("state").asText().equals("RECORDED")) return;
    long cid = r.path("campaign_id").asLong(),
      user = r.path("uid").asLong();
    var c = db.one(
      "SELECT *,NOW(3)>=starts AND NOW(3)<ends valid_time FROM campaign WHERE id=? FOR UPDATE",
      cid
    );
    boolean normal = c.get("kind").asText().equals("NORMAL");
    boolean item = c.get("kind").asText().equals("ITEM");
    boolean valid =
      c.path("state").asText().equals("ACTIVE") &&
      c.path("epoch").equals(r.path("epoch")) &&
      c.get("remaining").asInt() > 0 &&
      (!normal || c.get("valid_time").asInt() == 1) &&
      db.num("SELECT COUNT(*) FROM claim_order WHERE uid=? AND campaign_id=?", user, cid) == 0;
    if (c.hasNonNull("shop_id")) valid &=
      db.num("SELECT COUNT(*) FROM shop WHERE id=? AND state='OPEN'", c.get("shop_id").asLong()) == 1;
    ObjectNode product = null,
      addr = null;
    long listing = c.path("listing_id").asLong();
    if (item) {
      product = db.find("SELECT * FROM listing WHERE id=? AND state='LIVE' FOR UPDATE", listing);
      addr = db.find("SELECT detail FROM address WHERE uid=? AND id=?", user, r.path("address_id").asLong());
      valid &=
        product != null &&
        addr != null &&
        product.path("price").asLong() + product.path("freight").asLong() - c.get("discount").asLong() ==
          payload.path("amount").asLong();
    }
    if (!valid) {
      if (normal) throw new Problem(409, "活动不可用或已领取");
      failLocked(id, "活动状态、资格或报价已变化");
      return;
    }
    check(
      db.exec("UPDATE campaign SET remaining=remaining-1 WHERE id=? AND remaining>0", cid) == 1,
      "SOLD_OUT"
    );
    db.exec("INSERT INTO claim_order VALUES(?,?,?)", id, user, cid);
    if (item) {
      int amount = payload.path("amount").asInt();
      check(
        db.exec(
          "UPDATE stock SET reserved=reserved-1,locked=locked+1 WHERE listing_id=? AND reserved>0",
          listing
        ) == 1,
        "活动库存待核对"
      );
      var snapshot = obj()
        .put("address", addr.path("detail").asText())
        .put("campaignId", cid)
        .put("payable", amount);
      snapshot.putArray("items").add(product.put("qty", 1));
      db.exec(
        """
        INSERT INTO trade_order(id,uid,shop_id,req,claim_id,state,amount,snapshot,deadline)
        VALUES(?,?,?,?,?,'PENDING',?,?,NOW(3)+INTERVAL 15 MINUTE)""",
        id,
        user,
        product.get("shop_id").asLong(),
        "sale:" + id,
        id,
        amount,
        snapshot.toString()
      );
      db.exec("INSERT INTO order_line VALUES(?,?,1,?)", id, listing, amount);
      db.exec("INSERT INTO ledger(object_id,item_id,action,qty) VALUES(?,?,'SALE_LOCK',1)", id, listing);
    } else db.exec("INSERT INTO coupon(id,uid,campaign_id) VALUES(?,?,?)", id, user, cid);
    db.exec("UPDATE claim_intent SET state='CREATED',result_id=? WHERE id=?", id, id);
    if (!normal) db.event("reserve.confirm", obj().put("claimId", id));
    db.notice(user, item ? "抢购成功，请在 15 分钟内支付" : "优惠券已到账", id);
  }

  private void failLocked(String id, String reason) {
    check(db.num("SELECT COUNT(*) FROM claim_order WHERE id=?", id) == 0, "原单已成交");
    check(
      db.exec(
        "UPDATE claim_intent SET state='FAILED',reason=? WHERE id=? AND state='RECORDED'",
        reason,
        id
      ) == 1,
      "原单已处理"
    );
    db.event("reserve.release", obj().put("claimId", id));
  }

  @PostMapping("/api/admin/claims/{id}/resolve")
  Object reconcile(@PathVariable String id, @RequestBody JsonNode body) {
    return db.atomic(() -> {
      var row = db.one("SELECT * FROM claim_intent WHERE id=? FOR UPDATE", id);
      check(
        row.path("state").asText().equals("RECORDED") &&
          db.num("SELECT COUNT(*) FROM trade_order WHERE claim_id=?", id) == 0,
        "当前记录不可补偿"
      );
      String reason = str(body, "reason", 120);
      failLocked(id, reason);
      db.audit(uid(), "claim.release", id, reason);
      return Map.of("ok", true);
    });
  }

  void settle(JsonNode b, String topic) {
    String id = str(b, "claimId", 32);
    var r = db.one("SELECT * FROM claim_intent WHERE id=? FOR UPDATE", id);
    String target = switch (topic) {
      case "reserve.confirm" -> "CREATED";
      case "reserve.release" -> "RELEASED";
      default -> "RETURNED";
    };
    if (target.equals("RELEASED")) check(
      r.path("state").asText().matches("FAILED|RELEASED"),
      "原单尚未确认失败"
    );
    else check(r.path("state").asText().equals("CREATED"), "缺少有效成交单");
    if (target.equals("RETURNED")) check(
      db.num("SELECT COUNT(*) FROM trade_order WHERE claim_id=? AND state='CLOSED'", id) == 1,
      "订单未关闭"
    );
    String k = key(r.get("campaign_id").asLong(), r.get("epoch").asInt());
    var result = redis.execute(
      SETTLE,
      List.of(k + "stock", k + "owners", k + "holds"),
      r.get("uid").asText(),
      id,
      target
    );
    check(result != null && result >= 0, "预扣记录需人工核对");
    if (target.equals("RELEASED")) db.exec("UPDATE claim_intent SET state='RELEASED' WHERE id=?", id);
  }
}
