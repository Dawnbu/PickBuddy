package cn.pickbuddy;

import static cn.pickbuddy.Db.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.*;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.*;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.transaction.support.TransactionTemplate;

@EnabledIfEnvironmentVariable(named = "PB_LIVE_SEARCH", matches = "1")
@EnabledIfEnvironmentVariable(named = "PB_DB", matches = ".+")
class DecisionFlowTest {

  // Run against the migrated local schema. Keep every fixture and Outbox row uncommitted.
  @Test
  void ordersAndResearch() {
    var source = new DriverManagerDataSource(
      "jdbc:mysql://127.0.0.1:53304/pickbuddy?useSSL=false&allowPublicKeyRetrieval=true",
      "buddy",
      System.getenv("PB_DB")
    );
    var tx = new TransactionTemplate(new DataSourceTransactionManager(source));
    var db = new Db(new JdbcTemplate(source), new ObjectMapper(), tx);
    var credits = new DecisionCredits(db);
    try {
      tx.executeWithoutResult(status -> {
        status.setRollbackOnly();
        long user = db.insert(
          "INSERT INTO account(username,nickname,password_hash,recovery,consent) VALUES(?,'test','disabled',?,1)",
          id(),
          id()
        );
        SecurityContextHolder.getContext().setAuthentication(
          new UsernamePasswordAuthenticationToken(user, null, List.of())
        );
        long cid = db.insert(
          """
          INSERT INTO campaign(title,kind,category,threshold_cents,discount,total,remaining,starts,ends,expires,state)
          VALUES('test','LIMITED','AI决策套餐',990,500,1,1,NOW(),NOW()+INTERVAL 1 DAY,NOW()+INTERVAL 1 DAY,'ACTIVE')"""
        );
        String coupon = id(),
          req = id();
        db.exec("INSERT INTO coupon(id,uid,campaign_id) VALUES(?,?,?)", coupon, user, cid);
        var body = obj().put("units", 20).put("couponId", coupon);
        var order = (JsonNode) credits.order(req, body);
        assertEquals(490, order.path("amount").asInt());
        assertEquals(order, credits.order(req, body));
        String oid = order.path("id").asText();
        db.exec("UPDATE decision_order SET deadline=NOW()-INTERVAL 1 SECOND WHERE id=?", oid);
        credits.pay(oid);
        assertEquals(
          "CLOSED",
          db.one("SELECT state FROM decision_order WHERE id=?", oid).path("state").asText()
        );
        var next = (JsonNode) credits.order(id(), body);
        oid = next.path("id").asText();
        var context = SecurityContextHolder.getContext();
        var original = context.getAuthentication();
        String target = oid;
        context.setAuthentication(new UsernamePasswordAuthenticationToken(user + 1, null, List.of()));
        assertEquals(404, assertThrows(Problem.class, () -> credits.pay(target)).status);
        context.setAuthentication(original);
        assertEquals("PENDING", db.one("SELECT state FROM decision_order WHERE id=?", oid).path("state").asText());
        credits.pay(oid);
        credits.pay(oid);
        credits.deposit(oid);
        credits.deposit(oid);
        assertEquals(23, db.num("SELECT available FROM decision_balance WHERE uid=?", user));
        String first = id(),
          reply = id();
        credits.reserve(user, "USER", first, "", false);
        credits.reserve(user, "USER", reply, first, true);
        credits.settle(first, false);
        credits.settle(reply, true);
        credits.settle(reply, false);
        assertEquals(22, db.num("SELECT available FROM decision_balance WHERE uid=?", user));
        String failed = id();
        credits.reserve(user, "USER", failed, reply, false);
        credits.settle(failed, false);
        credits.settle(failed, false);
        assertEquals(22, db.num("SELECT available FROM decision_balance WHERE uid=?", user));
        // Promotion during clarification releases the prior hold, even at zero balance.
        db.exec("UPDATE decision_balance SET available=1 WHERE uid=?", user);
        String waiting = id();
        credits.reserve(user, "USER", waiting, "", false);
        String continued = id();
        credits.reserve(user, "ADMIN", continued, waiting, true);
        credits.settle(continued, true);
        assertEquals(1, db.num("SELECT available FROM decision_balance WHERE uid=?", user));
        String last = id();
        credits.reserve(user, "USER", last, "", false);
        credits.settle(last, true);
        for (String role : List.of("ADMIN", "SUPER_ADMIN")) {
          String free = id();
          credits.reserve(user, role, free, "", false);
          credits.settle(free, true);
          assertEquals(0, db.num("SELECT COUNT(*) FROM decision_ledger WHERE rid=?", free));
        }
        assertEquals(0, db.num("SELECT available FROM decision_balance WHERE uid=?", user));
        assertEquals(409, assertThrows(Problem.class, () -> credits.reserve(user, "USER", id(), "", false)).status);
        var cache = mock(HotCache.class);
        var discovery = new Discovery(db, cache);
        String sku = String.valueOf(900000000000L + user);
        var item = obj()
          .put("sku", sku)
          .put("platform", "fixture")
          .put("channel", "测试")
          .put("url", "https://example.org/item")
          .put("model", "test")
          .put("price", 1300)
          .put("studied", true);
        var event = obj().put("uid", user);
        event.putArray("items").add(item);
        long now = System.currentTimeMillis();
        discovery.observe(eventWith(item, event, now, 1300));
        discovery.observe(eventWith(item, event, now + 1, 1100));
        discovery.observe(eventWith(item, event, now, 1200));
        long ref = db.num("SELECT id FROM discovery WHERE platform='fixture' AND sku=?", sku);
        verify(cache, times(2)).changed("discovery", ref);
        assertEquals(1100, db.num("SELECT price FROM discovery WHERE id=?", ref));
        assertEquals(1, db.num("SELECT COUNT(*) FROM discovery_interest WHERE product_id=?", ref));
        assertFalse(((List<?>) discovery.hot()).isEmpty());
      });
    } finally {
      SecurityContextHolder.clearContext();
    }
  }

  private JsonNode eventWith(
    com.fasterxml.jackson.databind.node.ObjectNode item,
    JsonNode event,
    long ms,
    int price
  ) {
    item.put("observed", ms).put("price", price);
    return event;
  }
}
