package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class Tracking {

  private final Db db;

  Tracking(Db db) {
    this.db = db;
  }

  @GetMapping("/api/me/tracking")
  Object tracking() {
    return db.list(
      "SELECT t.*,l.model,l.price,l.freight FROM tracking t LEFT JOIN listing l ON t.listing_id=l.id WHERE t.uid=? ORDER BY t.id DESC",
      uid()
    );
  }

  @PostMapping("/api/me/tracking")
  Object track(@RequestBody JsonNode b) {
    long listing = b.path("listingId").asLong();
    String signal = b.path("signal").asText("PRICE"),
      scope = b.path("scope").asText("SKU");
    require(Set.of("PRICE", "RESTOCK", "RISK", "REVIEW", "NEW").contains(signal), 422, "订阅类型无效");
    require(Set.of("SKU", "SAME", "CATEGORY").contains(scope), 422, "追踪范围无效");
    if (signal.equals("NEW")) scope = "CATEGORY";
    int period = b.has("period") ? integer(b, "period", 5, 86400) : 60;
    db.one("SELECT id FROM listing WHERE id=?", listing);
    return Map.of(
      "id",
      db.insert(
        """
        INSERT INTO tracking(uid,listing_id,target,state,expires,signal_name,scope_name,keyword,period_seconds)
        VALUES(?,?,?,'ACTIVE',TIMESTAMPADD(DAY,?,NOW()),?,?,?,?)""",
        uid(),
        listing,
        signal.equals("PRICE") ? integer(b, "target", 1, 100000000) : 0,
        integer(b, "days", 1, 365),
        signal,
        scope,
        b.path("keyword").asText("").isBlank() ? "" : str(b, "keyword", 90),
        period
      )
    );
  }

  @PatchMapping("/api/me/tracking/{id}")
  void pause(@PathVariable long id, @RequestBody JsonNode b) {
    String state = str(b, "state", 16);
    require(Set.of("PAUSED", "STOPPED", "ACTIVE", "ADVANCE").contains(state), 422, "状态无效");
    if (state.equals("ADVANCE")) {
      check(
        db.exec(
          "UPDATE tracking SET offset_seconds=LEAST(31622400,offset_seconds+?),next_check=NOW() WHERE id=? AND uid=? AND state='ACTIVE'",
          integer(b, "seconds", 1, 31622400),
          id,
          uid()
        ) == 1,
        "仅可模拟自己的活动订阅"
      );
    } else check(
      db.exec(
        "UPDATE tracking SET state=?,next_check=NOW() WHERE id=? AND uid=? AND state<>'STOPPED' AND expires>TIMESTAMPADD(SECOND,offset_seconds,NOW())",
        state,
        id,
        uid()
      ) == 1,
      "订阅已停止"
    );
  }

  @Scheduled(fixedDelay = 4000)
  void tick() {
    db.exec(
      "UPDATE tracking SET state='STOPPED' WHERE state<>'STOPPED' AND expires<=TIMESTAMPADD(SECOND,offset_seconds,NOW())"
    );
    for (var row : db.list(
      "SELECT id FROM tracking WHERE state='ACTIVE' AND next_check<=NOW() ORDER BY next_check LIMIT 200"
    )) {
      long id = row.path("id").asLong();
      try {
        db.atomic(() -> {
          evaluate(id);
          return null;
        });
      } catch (org.springframework.dao.DataAccessException ex) {
        db.exec(
          "UPDATE tracking SET last_result='本次查询失败',next_check=NOW()+INTERVAL 30 SECOND WHERE id=?",
          id
        );
      }
    }
  }

  void evaluate(long id) {
    var t = db.find(
      """
      SELECT * FROM tracking WHERE id=? AND state='ACTIVE' AND next_check<=NOW()
      AND expires>TIMESTAMPADD(SECOND,offset_seconds,NOW()) FOR UPDATE""",
      id
    );
    if (t == null) return;
    String signal = t.path("signal_name").asText();
    String selection = switch (t.path("scope_name").asText()) {
      case "SAME" -> "l.brand=x.brand AND l.model=x.model AND l.spec=x.spec";
      case "CATEGORY" -> "l.category=x.category";
      default -> "l.id=x.id";
    };
    var data = db.one(
      """
      SELECT COALESCE(MIN(IF(k.available>0,l.price+l.freight,NULL)),0) price,
      COALESCE(MAX(l.id),0) newest,COUNT(*) live,
      COALESCE(MAX((SELECT MAX(p.id) FROM post p WHERE p.listing_id=l.id AND p.state='PUBLISHED')),0) latest
      FROM listing x JOIN listing l ON """ +
        " " +
        selection +
        " " +
        """
        JOIN shop s ON s.id=l.shop_id JOIN stock k ON k.listing_id=l.id
        WHERE x.id=? AND s.state='OPEN' AND l.state='LIVE' AND LOCATE(?,CONCAT(l.brand,l.model,l.description))>0""",
      t.path("listing_id").asLong(),
      t.path("keyword").asText()
    );
    long old = t.path("last_observed").asLong(),
      price = data.path("price").asLong();
    long value = switch (signal) {
      case "NEW" -> data.path("newest").asLong();
      case "REVIEW" -> data.path("latest").asLong();
      case "RISK" -> data.path("live").asLong();
      default -> price;
    };
    boolean hit = switch (signal) {
      case "PRICE" -> price > 0 && price <= t.path("target").asLong() && (old <= 0 || price < old);
      case "RESTOCK" -> old == 0 && price > 0;
      case "RISK" -> old > 0 && value == 0;
      default -> old >= 0 && value > old;
    };
    String note = switch (signal) {
      case "NEW" -> "发现新上架的同类商品 #" + value;
      case "REVIEW" -> "有新测评或笔记 #" + value;
      case "RISK" -> "已没有匹配的在售商品";
      case "RESTOCK" -> "已恢复供货";
      default -> "达到目标价，含运费 ¥" + price / 100.0;
    };
    if (hit) db.notice(
      t.path("uid").asLong(),
      "关注商品 #" + t.path("listing_id").asText() + " · " + note,
      t.path("listing_id").asText()
    );
    if (signal.equals("NEW") || signal.equals("REVIEW")) value = Math.max(value, old);
    db.exec(
      "UPDATE tracking SET last_observed=?,last_result=?,next_check=TIMESTAMPADD(SECOND,period_seconds,NOW()) WHERE id=?",
      value,
      hit ? note : old < 0 ? "已记录初始状态" : "暂无变化",
      id
    );
  }
}
