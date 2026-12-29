package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import org.springframework.web.bind.annotation.*;

@RestController
class Campaigns {
  private final Db db;
  private final HotCache cache;

  Campaigns(Db db, HotCache cache) {
    this.db = db;
    this.cache = cache;
  }

  @GetMapping("/api/campaigns")
  Object campaigns() {
    return db.list("""
      SELECT c.*,CAST(UNIX_TIMESTAMP(NOW(3))*1000 AS UNSIGNED) server_ms FROM campaign c
      WHERE c.state='ACTIVE' AND c.ends>NOW(3) ORDER BY c.starts DESC LIMIT 100""");
  }

  @GetMapping("/api/campaigns/{id}")
  Object campaign(@PathVariable long id) {
    var value = cache.get("campaign", id, () ->
      db.find(
        "SELECT id,title,kind,discount,threshold_cents,starts,ends,expires,version FROM campaign WHERE id=?",
        id
      )
    );
    return value.setAll(db.one("SELECT remaining,state FROM campaign WHERE id=?", id));
  }

  @PostMapping("/api/admin/campaigns")
  Object platform(@RequestBody JsonNode b) {
    String kind = str(b, "kind", 20);
    require(Set.of("NORMAL", "LIMITED").contains(kind), 422, "活动类型无效");
    int n = integer(b, "total", 1, 1000000),
      discount = integer(b, "discount", 1, 10000000);
    int days = integer(b, "days", 1, 365),
      threshold = integer(b, "threshold", 0, 10000000);
    int delay = b.has("delay") ? integer(b, "delay", 0, 86400) : 0;
    return db.atomic(() -> {
      long id = db.insert(
        """
        INSERT INTO campaign(title,kind,category,threshold_cents,discount,total,remaining,starts,ends,expires,state)
        VALUES(?,?,'AI决策套餐',?,?,?,?,TIMESTAMPADD(SECOND,?,NOW(3)),TIMESTAMPADD(DAY,?,NOW(3)),TIMESTAMPADD(DAY,?,NOW(3)),'PREPARING')""",
        str(b, "title", 90), kind, threshold, discount, n, n, delay, days, days + 7
      );
      db.audit(uid(), "campaign.launch", id, kind);
      return Map.of("id", id);
    });
  }

  @PostMapping("/api/admin/campaigns/{id}/stop")
  void stop(@PathVariable long id) {
    db.atomic(() -> {
      check(
        db.exec("UPDATE campaign SET state='STOPPED' WHERE id=? AND state='ACTIVE'", id) == 1,
        "活动未启用"
      );
      cache.changed("campaign", id);
      db.audit(uid(), "campaign.stop", id, "停止发放");
      return null;
    });
  }
}
