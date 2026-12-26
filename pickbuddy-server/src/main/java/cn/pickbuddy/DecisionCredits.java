package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class DecisionCredits {

  static final boolean ONLINE = "1".equals(System.getenv("PB_LIVE_SEARCH"));

  record Plan(int units, int cents) {}

  static final List<Plan> PLANS = List.of(new Plan(20, 990), new Plan(80, 2990), new Plan(200, 5990));
  private final Db db;

  DecisionCredits(Db db) {
    this.db = db;
  }

  private void ensure(long user) {
    db.exec("INSERT IGNORE INTO decision_balance(uid) VALUES(?)", user);
  }

  @GetMapping("/api/credits")
  Map<String, Object> account() {
    long user = uid();
    require(ONLINE, 404, "当前未开放额度套餐");
    boolean unlimited = Access.admin();
    var result = new LinkedHashMap<String, Object>();
    result.put("unlimited", unlimited);
    result.put("plans", unlimited ? List.of() : PLANS);
    if (!unlimited) {
      ensure(user);
      result.put("available", db.num("SELECT available FROM decision_balance WHERE uid=?", user));
    }
    result.put("orders", db.list(
      "SELECT id,units,amount,state,created_at,deadline FROM decision_order WHERE uid=? ORDER BY created_at DESC LIMIT 50", user
    ));
    result.put("ledger", db.list(
      "SELECT id,units,state,created_at FROM decision_ledger WHERE uid=? ORDER BY created_at DESC LIMIT 50", user
    ));
    return result;
  }

  @PostMapping("/api/credits/orders")
  Object order(@RequestHeader("Idempotency-Key") String key, @RequestBody JsonNode b) {
    long user = uid();
    require(ONLINE, 404, "当前未开放额度套餐");
    var plan = PLANS.stream()
      .filter(p -> p.units() == b.path("units").asInt())
      .findFirst()
      .orElseThrow(() -> new IllegalArgumentException("套餐无效"));
    String coupon = b.hasNonNull("couponId") ? str(b, "couponId", 32) : null;
    return db.atomic(() -> {
      var account = db.one("SELECT kind FROM account WHERE id=? FOR UPDATE", user);
      var prior = db.find("SELECT id,units,amount,coupon_id,state,created_at,deadline FROM decision_order WHERE uid=? AND req=?", user, requestKey(key));
      if (prior != null) {
        check(
          prior.path("units").asInt() == plan.units() &&
            Objects.equals(prior.path("coupon_id").asText(null), coupon),
          "IDEMPOTENCY_CONFLICT"
        );
        return prior;
      }
      check(!Access.adminKind(account.path("kind").asText()), "当前账号不限次数，无需购买套餐");
      String oid = id();
      int amount = plan.cents();
      if (coupon != null) {
        var v = db.find(
          """
          SELECT c.discount FROM coupon u JOIN campaign c ON c.id=u.campaign_id
          WHERE u.id=? AND u.uid=? AND u.state='AVAILABLE' AND c.expires>NOW(3)
          AND c.category='AI决策套餐' AND c.shop_id IS NULL AND c.listing_id IS NULL
          AND c.threshold_cents<=? FOR UPDATE""",
          coupon,
          user,
          amount
        );
        check(v != null, "券不可用或未满足门槛");
        amount = Math.max(0, amount - v.path("discount").asInt());
        db.exec("UPDATE coupon SET state='LOCKED',locked_order=? WHERE id=?", oid, coupon);
      }
      db.exec(
        """
        INSERT INTO decision_order(id,uid,req,units,amount,coupon_id,deadline)
        VALUES(?,?,?,?,?,?,NOW(3)+INTERVAL 15 MINUTE)""",
        oid,
        user,
        key,
        plan.units(),
        amount,
        coupon
      );
      return db.one("SELECT id,units,amount,coupon_id,state,created_at,deadline FROM decision_order WHERE id=?", oid);
    });
  }

  private void finish(JsonNode order, boolean pay) {
    String oid = order.path("id").asText();
    if (order.hasNonNull("coupon_id")) check(
      db.exec(
        "UPDATE coupon SET state=?,locked_order=NULL WHERE id=? AND state='LOCKED' AND locked_order=?",
        pay ? "USED" : "AVAILABLE",
        order.path("coupon_id").asText(),
        oid
      ) == 1,
      "优惠券账目不符"
    );
    if (pay) {
      db.exec("UPDATE decision_order SET state='PAID',paid_at=NOW(3) WHERE id=?", oid);
      db.event("decision.paid", obj().put("order", oid));
    } else db.exec("UPDATE decision_order SET state='CLOSED' WHERE id=?", oid);
  }

  @PostMapping("/api/credits/orders/{id}/simulate-payment")
  Object pay(@PathVariable String id) {
    require(ONLINE, 404, "当前未开放额度套餐");
    return db.atomic(() -> {
      var o = db.one(
        "SELECT *,deadline<=NOW(3) expired FROM decision_order WHERE id=? AND uid=? FOR UPDATE",
        id,
        uid()
      );
      if (o.path("state").asText().equals("PENDING")) finish(o, o.path("expired").asInt() == 0);
      return db.one("SELECT state FROM decision_order WHERE id=?", id);
    });
  }

  @Scheduled(fixedDelay = 3000)
  void closeExpired() {
    db.atomic(() -> {
      for (var order : db.list(
        """
        SELECT * FROM decision_order WHERE state='PENDING' AND deadline<=NOW(3)
        ORDER BY deadline LIMIT 100 FOR UPDATE SKIP LOCKED"""
      ))
        finish(order, false);
      return null;
    });
  }

  void deposit(String oid) {
    var o = db.one("SELECT * FROM decision_order WHERE id=? FOR UPDATE", oid);
    if (!o.path("state").asText().equals("PAID")) return;
    long user = o.path("uid").asLong();
    int units = o.path("units").asInt();
    ensure(user);
    db.exec("INSERT INTO decision_ledger(id,uid,units,state) VALUES(?,?,?,'CREDITED')", oid, user, units);
    db.exec("UPDATE decision_balance SET available=available+? WHERE uid=?", units, user);
    db.exec("UPDATE decision_order SET state='FULFILLED' WHERE id=?", oid);
  }

  // A reply continues the original hold even though the runtime assigns a fresh run ID.
  void reserve(long user, String role, String rid, String old, boolean reply) {
    if (Access.adminKind(role)) {
      settle(old, false);
      return;
    }
    if (
      reply &&
      db.exec("UPDATE decision_ledger SET rid=? WHERE rid=? AND uid=? AND state='HELD'", rid, old, user) == 1
    ) return;
    settle(old, false);
    if (!ONLINE) return;
    ensure(user);
    check(
      db.exec("UPDATE decision_balance SET available=available-1 WHERE uid=? AND available>0", user) == 1,
      "决策额度不足，请先购买套餐"
    );
    db.exec("INSERT INTO decision_ledger(id,uid,units,state,rid) VALUES(?,?,-1,'HELD',?)", rid, user, rid);
  }

  void settle(String rid, boolean used) {
    var hold = db.find("SELECT uid FROM decision_ledger WHERE rid=? AND state='HELD' FOR UPDATE", rid);
    if (hold == null) return;
    db.exec("UPDATE decision_ledger SET state=? WHERE rid=?", used ? "USED" : "RELEASED", rid);
    if (!used) db.exec(
      "UPDATE decision_balance SET available=available+1 WHERE uid=?",
      hold.path("uid").asLong()
    );
  }

  @Scheduled(fixedDelay = 30000)
  void recover() {
    for (var row : db.list(
      """
      SELECT d.rid FROM decision_ledger d LEFT JOIN chat_run r ON d.rid=r.id
      WHERE d.state='HELD' AND (r.id IS NULL OR r.state='Cancelled' OR
      (r.state='WaitingUser' AND r.created_at<NOW(3)-INTERVAL 1 DAY)) LIMIT 100"""
    )) {
      db.atomic(() -> {
        String rid = row.path("rid").asText();
        db.exec(
          "UPDATE chat_run SET state='Cancelled' WHERE id=? AND state='WaitingUser' AND created_at<NOW(3)-INTERVAL 1 DAY",
          rid
        );
        settle(rid, false);
        return null;
      });
    }
  }
}
