package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
class Trade {

  final Db db;

  Trade(Db db) {
    this.db = db;
  }

  @GetMapping("/me/addresses")
  Object addresses() {
    return db.list("SELECT id,detail,version FROM address WHERE uid=? ORDER BY id DESC", uid());
  }

  @PostMapping("/me/addresses")
  Object address(@RequestBody JsonNode b) {
    return Map.of(
      "id",
      db.insert("INSERT INTO address(uid,detail) VALUES(?,?)", uid(), str(b, "detail", 240))
    );
  }

  @PatchMapping("/me/addresses/{id}")
  void address(@PathVariable long id, @RequestBody JsonNode b) {
    check(
      db.exec(
        "UPDATE address SET detail=?,version=version+1 WHERE id=? AND uid=? AND version=?",
        str(b, "detail", 240),
        id,
        uid(),
        b.path("version").asLong()
      ) == 1,
      "地址已经修改"
    );
  }

  @DeleteMapping("/me/addresses/{id}")
  void removeAddress(@PathVariable long id) {
    db.exec("DELETE FROM address WHERE id=? AND uid=?", id, uid());
  }

  @GetMapping("/cart/items")
  Object cart() {
    return db.list(
      """
      SELECT l.*,s.name shop_name,s.state shop_state,c.qty,c.version cart_version,k.available
      FROM cart c JOIN listing l ON c.listing_id=l.id JOIN shop s ON s.id=l.shop_id JOIN stock k ON k.listing_id=l.id
      WHERE c.uid=? ORDER BY l.shop_id,l.id""",
      uid()
    );
  }

  @PostMapping("/cart/items")
  void add(@RequestBody JsonNode b) {
    long item = b.path("listingId").asLong();
    check(
      db.num(
        "SELECT count(*) FROM listing l JOIN shop s ON s.id=l.shop_id WHERE l.id=? AND l.state='LIVE' AND s.state='OPEN'",
        item
      ) > 0,
      "商品已下架"
    );
    db.exec(
      "INSERT INTO cart VALUES(?,?,?,1) ON DUPLICATE KEY UPDATE qty=LEAST(99,qty+VALUES(qty)),version=version+1",
      uid(),
      item,
      integer(b, "qty", 1, 99)
    );
  }

  @PatchMapping("/cart/items/{id}")
  void edit(@PathVariable long id, @RequestBody JsonNode b) {
    check(
      db.exec(
        "UPDATE cart SET qty=?,version=version+1 WHERE uid=? AND listing_id=? AND version=?",
        integer(b, "qty", 1, 99),
        uid(),
        id,
        b.path("version").asLong()
      ) == 1,
      "STALE_VERSION"
    );
  }

  @DeleteMapping("/cart/items/{id}")
  void remove(@PathVariable long id) {
    db.exec("DELETE FROM cart WHERE uid=? AND listing_id=?", uid(), id);
  }

  static boolean applicable(JsonNode c, JsonNode l) {
    return (
      (!c.hasNonNull("shop_id") || c.path("shop_id").asLong() == l.path("shop_id").asLong()) &&
      (!c.hasNonNull("category") || c.path("category").asText().equals(l.path("category").asText())) &&
      (!c.hasNonNull("listing_id") || c.path("listing_id").asLong() == l.path("id").asLong())
    );
  }

  ObjectNode calculate(JsonNode input, long user, boolean lock) {
    long addressId = input.path("addressId").asLong();
    var address = db.one(
      "SELECT detail,version FROM address WHERE id=? AND uid=?" + (lock ? " FOR UPDATE" : ""),
      addressId,
      user
    );
    TreeMap<Long, JsonNode> selection = new TreeMap<>();
    for (var line : input.path("items"))
      check(selection.put(line.path("id").asLong(), line) == null, "重复商品");
    require(!selection.isEmpty() && selection.size() <= 50, 422, "每次结算 1 到 50 项");
    var quote = obj()
      .put("addressId", addressId)
      .put("address", address.path("detail").asText())
      .put("addressVersion", address.path("version").asLong());
    var items = quote.putArray("items");
    long shop = 0,
      goods = 0,
      freight = 0,
      qualified = 0;
    String coupon = input.path("couponId").asText("");
    var voucher = coupon.isEmpty()
      ? null
      : db.find(
          """
          SELECT c.* FROM coupon u JOIN campaign c ON c.id=u.campaign_id WHERE u.uid=? AND u.id=?
          AND u.state='AVAILABLE' AND COALESCE(c.category,'')<>'AI决策套餐' AND c.expires>NOW(3)""" + (lock ? " FOR UPDATE" : ""),
          user,
          coupon
        );
    check(coupon.isEmpty() || voucher != null, "优惠券已锁定或失效");
    for (var entry : selection.entrySet()) {
      int qty = integer(entry.getValue(), "qty", 1, 99);
      var p = db.one(
        """
        SELECT l.id,l.shop_id,l.price,l.freight,l.brand,l.model,l.spec,l.category,l.version,k.available
        FROM listing l JOIN stock k ON k.listing_id=l.id JOIN shop s ON s.id=l.shop_id
        WHERE l.id=? AND l.state='LIVE' AND s.state='OPEN'""" + (lock ? " FOR UPDATE" : ""),
        entry.getKey()
      );
      check(p.remove("available").asLong() >= qty, "库存不足");
      if (shop == 0) shop = p.get("shop_id").asLong();
      check(shop == p.get("shop_id").asLong(), "请分店结算");
      long subtotal = p.get("price").asLong() * qty;
      goods += subtotal;
      freight += p.get("freight").asLong();
      boolean matches = voucher != null && applicable(voucher, p);
      if (matches) qualified += subtotal;
      items.add(
        p
          .put("qty", qty)
          .put("line", subtotal)
          .put("eligible", matches)
          .put("cartVersion", entry.getValue().path("cartVersion").asLong())
      );
    }
    check(goods + freight <= Integer.MAX_VALUE, "订单金额超限");
    long discount = 0;
    if (voucher != null) {
      check(qualified > 0 && qualified >= voucher.path("threshold_cents").asLong(), "不满足用券条件");
      discount = Math.min(qualified, voucher.get("discount").asLong());
      quote.put("couponId", coupon);
    }
    // Largest remainders make the sum of line discounts exactly equal the voucher value.
    long left = discount;
    var allocations = new ArrayList<ObjectNode>();
    for (JsonNode item : items) {
      if (!item.path("eligible").asBoolean()) continue;
      long raw = discount * item.get("line").asLong();
      var p = (ObjectNode) item;
      p.put("deduct", raw / qualified).put("fraction", raw % qualified);
      left -= raw / qualified;
      allocations.add(p);
    }
    allocations.sort(Comparator.comparingLong(n -> -n.path("fraction").asLong()));
    for (int i = 0; i < left; i++) {
      var line = allocations.get(i);
      line.put("deduct", line.path("deduct").asLong() + 1);
    }
    return quote
      .put("shopId", shop)
      .put("goods", goods)
      .put("discount", discount)
      .put("freight", freight)
      .put("payable", goods + freight - discount);
  }

  @PostMapping("/quotes")
  Object quote(@RequestBody JsonNode input) {
    var q = calculate(input, uid(), false);
    String key = id();
    db.exec(
      "INSERT INTO quote(id,uid,snapshot,expires) VALUES(?,?,?,NOW(3)+INTERVAL 5 MINUTE)",
      key,
      uid(),
      q.toString()
    );
    return q.put("quoteId", key);
  }

  @PostMapping("/orders")
  Object order(@RequestHeader("Idempotency-Key") String req, @RequestBody JsonNode b) {
    long user = uid();
    String qid = str(b, "quoteId", 32);
    requestKey(req);
    return db.atomic(() -> {
      var row = db.one(
        "SELECT *, expires>NOW(3) valid_quote FROM quote WHERE id=? AND uid=? FOR UPDATE",
        qid,
        user
      );
      var prev = db.find("SELECT id,quote_id FROM trade_order WHERE uid=? AND req=?", user, req);
      if (prev != null) {
        check(qid.equals(prev.path("quote_id").asText()), "IDEMPOTENCY_CONFLICT");
        return prev;
      }
      check(!row.hasNonNull("used_by") && row.path("valid_quote").asInt() == 1, "报价失效，请重新结算");
      JsonNode saved = row.get("snapshot");
      var q = calculate(saved, user, true);
      check(db.parse(q.toString()).equals(saved), "QUOTE_CHANGED");
      String id = id(),
        coupon = q.path("couponId").asText(null);
      if (coupon != null) check(
        db.exec(
          "UPDATE coupon SET state='LOCKED',locked_order=? WHERE id=? AND uid=? AND state='AVAILABLE'",
          id,
          coupon,
          user
        ) == 1,
        "COUPON_LOCKED"
      );
      db.exec(
        """
        INSERT INTO trade_order(id,uid,shop_id,req,quote_id,coupon_id,state,amount,snapshot,deadline)
        VALUES(?,?,?,?,?,?,'PENDING',?,?,NOW(3)+INTERVAL 15 MINUTE)""",
        id,
        user,
        q.path("shopId").asLong(),
        req,
        qid,
        coupon,
        q.path("payable").asInt(),
        q.toString()
      );
      for (var p : q.path("items")) {
        int qty = p.get("qty").asInt();
        long item = p.get("id").asLong();
        check(
          db.exec(
            "UPDATE stock SET available=available-?,locked=locked+? WHERE listing_id=? AND available>=?",
            qty,
            qty,
            item,
            qty
          ) == 1,
          "库存不足"
        );
        db.exec(
          "INSERT INTO order_line VALUES(?,?,?,?)",
          id,
          item,
          qty,
          p.get("line").asLong() - p.path("deduct").asLong()
        );
        db.exec("INSERT INTO ledger(object_id,item_id,action,qty) VALUES(?,?,'LOCK',?)", id, item, qty);
        db.exec(
          "DELETE FROM cart WHERE uid=? AND listing_id=? AND version=?",
          user,
          item,
          p.path("cartVersion").asLong()
        );
      }
      db.exec("UPDATE quote SET used_by=? WHERE id=?", id, qid);
      db.notice(user, "下单成功，请在 15 分钟内模拟支付", id);
      return obj().put("id", id);
    });
  }

  @GetMapping("/orders")
  Object orders() {
    return db.list(
      "SELECT o.*,s.name shop_name FROM trade_order o JOIN shop s ON s.id=o.shop_id WHERE uid=? ORDER BY created_at DESC LIMIT 150",
      uid()
    );
  }

  @GetMapping("/orders/{id}")
  Object orderInfo(@PathVariable String id) {
    var order = db.one("SELECT * FROM trade_order WHERE id=? AND uid=?", id, uid());
    order.set("payments", db.json.valueToTree(db.list("SELECT * FROM payment WHERE order_id=?", id)));
    order.set(
      "refunds",
      db.json.valueToTree(
        db.list("SELECT r.* FROM refund r JOIN payment p ON r.payment_id=p.id WHERE p.order_id=?", id)
      )
    );
    order.set(
      "history",
      db.json.valueToTree(db.list("SELECT action,detail,created_at FROM audit WHERE ref=? ORDER BY id", id))
    );
    return order;
  }

  void adjust(ObjectNode order, String action) {
    String id = order.get("id").asText();
    for (var line : db.list("SELECT * FROM order_line WHERE order_id=? ORDER BY listing_id", id)) {
      long item = line.get("listing_id").asLong();
      int qty = line.get("qty").asInt();
      boolean backToSale = action.equals("CLOSE") && order.hasNonNull("claim_id");
      if (backToSale) {
        backToSale =
          db.exec(
            "UPDATE campaign SET remaining=remaining+1 WHERE id=? AND state='ACTIVE'",
            order.at("/snapshot/campaignId").asLong()
          ) == 1;
        if (backToSale) db.event("reserve.return", obj().put("claimId", id));
      }
      String updates = switch (action) {
        case "PAY" -> "locked=locked-?,sold=sold+?";
        case "REFUND" -> "sold=sold-?,available=available+?";
        case "CLOSE" -> backToSale
          ? "locked=locked-?,reserved=reserved+?"
          : "locked=locked-?,available=available+?";
        default -> throw new IllegalArgumentException();
      };
      db.exec("UPDATE stock SET " + updates + " WHERE listing_id=?", qty, qty, item);
      db.exec("INSERT INTO ledger(object_id,item_id,action,qty) VALUES(?,?,?,?)", id, item, action, qty);
    }
    if (order.hasNonNull("coupon_id")) {
      String sql = action.equals("PAY")
        ? "UPDATE coupon SET state='USED' WHERE id=? AND locked_order=? AND state='LOCKED'"
        : "UPDATE coupon SET state='AVAILABLE',locked_order=NULL WHERE id=? AND locked_order=? AND state IN ('LOCKED','USED')";
      check(db.exec(sql, order.get("coupon_id").asText(), id) == 1, "优惠券账目不符");
    }
  }

  void transition(ObjectNode o, String state, String reason) {
    String id = o.get("id").asText();
    db.exec(
      "UPDATE trade_order SET state=?,version=version+1,completed_at=IF(?='DONE',COALESCE(completed_at,NOW()),completed_at) WHERE id=?",
      state,
      state,
      id
    );
    db.audit(o.path("uid").asLong(), "order." + state, id, reason);
    db.notice(o.path("uid").asLong(), reason, id);
  }

  ObjectNode lock(String id) {
    return db.one("SELECT *,deadline<=NOW(3) expired FROM trade_order WHERE id=? FOR UPDATE", id);
  }

  void closeOrder(ObjectNode o) {
    check(o.path("state").asText().equals("PENDING"), "当前订单不可关闭");
    adjust(o, "CLOSE");
    transition(o, "CLOSED", "订单已关闭，已释放库存及优惠券");
  }

  @Scheduled(fixedDelay = 3000)
  void timeout() {
    for (var r : db.list("SELECT id FROM trade_order WHERE state='PENDING' AND deadline<=NOW(3) LIMIT 100")) {
      db.atomic(() -> {
        var o = lock(r.get("id").asText());
        if (o.path("state").asText().equals("PENDING") && o.get("expired").asInt() == 1) closeOrder(o);
        return null;
      });
    }
  }

  @PostMapping("/orders/{id}/payments")
  Object pay(@PathVariable String id, @RequestHeader("Idempotency-Key") String req, @RequestBody JsonNode b) {
    String outcome = str(b, "outcome", 12);
    requestKey(req);
    require(Set.of("SUCCESS", "PROCESSING", "FAILED").contains(outcome), 422, "未知支付结果");
    return db.atomic(() -> {
      var o = lock(id);
      require(o.get("uid").asLong() == uid(), 404, "订单不存在");
      int amount = o.path("amount").asInt();
      check(b.path("amount").isIntegralNumber() && b.path("amount").asLong() == amount, "金额不符");
      var p = db.find("SELECT * FROM payment WHERE order_id=? AND req=?", id, req);
      if (p != null && (!p.get("state").asText().equals("PROCESSING") || outcome.equals("PROCESSING"))) {
        String settled = p.path("state").asText();
        check(
          settled.equals(outcome) || (settled.equals("REVERSED") && outcome.equals("SUCCESS")),
          "IDEMPOTENCY_CONFLICT"
        );
        return p;
      }
      if (p == null) {
        check(o.get("state").asText().equals("PENDING"), "订单不可支付");
        check(
          db.num("SELECT COUNT(*) FROM payment WHERE order_id=? AND state='PROCESSING'", id) == 0,
          "请核对原流水"
        );
      }

      String pid = p == null ? id() : p.get("id").asText();
      boolean expired = o.path("expired").asInt() == 1;
      if (expired && o.get("state").asText().equals("PENDING")) closeOrder(o);
      boolean reverse = outcome.equals("SUCCESS") && (expired || !o.get("state").asText().equals("PENDING"));
      String state = reverse ? "REVERSED" : outcome;
      if (p == null) db.exec(
        "INSERT INTO payment(id,order_id,req,amount,state) VALUES(?,?,?,?,?)",
        pid,
        id,
        req,
        amount,
        state
      );
      else db.exec("UPDATE payment SET state=? WHERE id=?", state, pid);
      if (reverse) {
        db.exec(
          "INSERT INTO refund(id,payment_id,amount,reason,state) VALUES(?,?,?,'关闭后到账','REFUNDED')",
          id(),
          pid,
          amount
        );
        db.notice(uid(), "原订单已关闭，模拟付款已退回", id);
      } else if (outcome.equals("SUCCESS")) {
        adjust(o, "PAY");
        transition(o, "PAID", "模拟支付成功，等待发货");
      }
      return db.one("SELECT * FROM payment WHERE id=?", pid);
    });
  }

  @GetMapping("/payments/{id}")
  Object payment(@PathVariable String id) {
    return db.one(
      "SELECT p.* FROM payment p JOIN trade_order o ON o.id=p.order_id WHERE p.id=? AND o.uid=?",
      id,
      uid()
    );
  }

  @PostMapping({
    "/orders/{id}/{action:cancel|receive|after-sales}",
    "/merchant/orders/{id}/{action:ship|review}",
  })
  Object action(@PathVariable String id, @PathVariable String action, @RequestBody JsonNode b) {
    return db.atomic(() -> {
      var o = lock(id);
      String state = o.get("state").asText();
      if (action.equals("ship") || action.equals("review")) db.manager(
        uid(),
        o.get("shop_id").asLong(),
        "SHIP"
      );
      else require(o.get("uid").asLong() == uid(), 404, "订单不存在");
      check(o.path("version").asLong() == b.path("version").asLong(), "STALE_VERSION");
      switch (action) {
        case "cancel" -> closeOrder(o);
        case "ship" -> {
          check(state.equals("PAID"), "不可发货");
          db.exec("UPDATE trade_order SET shipment=? WHERE id=?", str(b, "shipment", 100), id);
          transition(o, "SHIPPED", "商家已模拟发货");
        }
        case "receive" -> {
          check(state.equals("SHIPPED"), "不可确认收货");
          transition(o, "DONE", "已签收，可撰写评价");
          db.exec(
            "UPDATE tracking SET state='STOPPED' WHERE uid=? AND listing_id IN (SELECT listing_id FROM order_line WHERE order_id=?)",
            uid(),
            id
          );
        }
        case "after-sales" -> {
          check(
            state.equals("PAID") ||
              (state.equals("DONE") &&
                db.num(
                  "SELECT COUNT(*) FROM trade_order WHERE id=? AND completed_at>=NOW()-INTERVAL 7 DAY",
                  id
                ) > 0),
            "不在退款期内"
          );
          var p = db.one("SELECT * FROM payment WHERE order_id=? AND state='SUCCESS'", id);
          db.exec(
            "INSERT INTO refund(id,payment_id,amount,reason,state) VALUES(?,?,?,?,'REVIEW') ON DUPLICATE KEY UPDATE reason=VALUES(reason),state='REVIEW'",
            id(),
            p.get("id").asText(),
            p.get("amount").asInt(),
            str(b, "reason", 300)
          );
          transition(o, "REVIEW", "已提交整单售后申请");
        }
        case "review" -> {
          check(state.equals("REVIEW"), "当前无待审核申请");
          boolean approve = b.path("approve").asBoolean();
          if (approve && o.hasNonNull("completed_at")) check(b.path("received").asBoolean(), "请先验收退货");
          String reason = str(b, "reason", 180);
          db.exec(
            "UPDATE refund r JOIN payment p ON r.payment_id=p.id SET r.state=? WHERE p.order_id=? AND r.state='REVIEW'",
            approve ? "REFUNDED" : "REJECTED",
            id
          );
          if (approve) adjust(o, "REFUND");
          transition(
            o,
            approve ? "REFUNDED" : o.hasNonNull("completed_at") ? "DONE" : "PAID",
            (approve ? "已模拟退款：" : "售后驳回：") + reason
          );
        }
        default -> throw new IllegalArgumentException();
      }
      db.audit(uid(), action, id, "");
      return Map.of("ok", true);
    });
  }
}
