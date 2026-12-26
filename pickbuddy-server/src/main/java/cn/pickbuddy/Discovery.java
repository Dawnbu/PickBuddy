package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.time.Duration;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class Discovery {

  final Db db;
  final HotCache cache;
  private final Cache<Long, Boolean> recent = Caffeine.newBuilder()
    .maximumSize(10000)
    .expireAfterWrite(Duration.ofHours(1))
    .build();

  Discovery(Db db, HotCache cache) {
    this.db = db;
    this.cache = cache;
  }

  // Called inside the Inbox transaction. An old search may arrive after a newer quote.
  void observe(JsonNode event) {
    long user = event.path("uid").asLong();
    for (var p : event.path("items")) {
      String sku = str(p, "sku", 96),
        platform = str(p, "platform", 32),
        channel = str(p, "channel", 60);
      String url = str(p, "url", 1024);
      long ms = p.path("observed").asLong();
      if (!url.startsWith("https://") || ms < System.currentTimeMillis() - 30L * 86400000) continue;
      String title = str(p, "model", 240),
        spec = p.path("spec").asText(""),
        seller = p.path("shop_name").asText("");
      int price = integer(p, "price", 1, Integer.MAX_VALUE);
      int added = db.exec(
        "INSERT IGNORE INTO discovery(platform,channel,url,sku,title,spec,seller,price,observed_ms) VALUES(?,?,?,?,?,?,?,?,?)",
        platform,
        channel,
        url,
        sku,
        title,
        spec,
        seller,
        price,
        ms
      );
      var old = db.one(
        "SELECT id,version,observed_ms FROM discovery WHERE platform=? AND sku=? FOR UPDATE",
        platform,
        sku
      );
      long ref = old.path("id").asLong();
      if (ms > old.path("observed_ms").asLong()) {
        db.exec(
          "UPDATE discovery SET channel=?,url=?,title=?,spec=?,seller=?,price=?,observed_ms=?,touched=NOW(3) WHERE id=?",
          channel,
          url,
          title,
          spec,
          seller,
          price,
          ms,
          ref
        );
      }
      if (
        added == 1 || old.path("version").asLong() != db.num("SELECT version FROM discovery WHERE id=?", ref)
      ) cache.changed("discovery", ref);
      if (p.path("studied").asBoolean()) db.exec(
        """
        INSERT INTO discovery_interest(product_id,uid,seen_ms) VALUES(?,?,?)
        ON DUPLICATE KEY UPDATE seen_ms=GREATEST(seen_ms,?)""",
        ref,
        user,
        ms,
        ms
      );
    }
  }

  @GetMapping("/api/community/hot")
  Object hot() {
    return db.list(
      """
      SELECT d.id,d.title,d.channel,d.price,h.people FROM discovery d JOIN
      (SELECT product_id,COUNT(*) people,MAX(seen_ms) latest FROM discovery_interest
       WHERE seen_ms>=? GROUP BY product_id ORDER BY people DESC,latest DESC,product_id LIMIT 10) h
      ON d.id=h.product_id ORDER BY people DESC,latest DESC,d.id""",
      System.currentTimeMillis() - 86400000L
    );
  }

  @GetMapping("/api/community/hot/{id}")
  Object detail(@PathVariable long id) {
    var item = cache.get("discovery", id, () ->
      db.find(
        "SELECT id,sku,platform,channel,url,title,spec,seller,price,observed_ms,version FROM discovery WHERE id=?",
        id
      )
    );
    // Keep the last access even on a cache hit. At most one touch per product per hour.
    recent.get(id, ref -> {
      require(db.exec("UPDATE discovery SET touched=NOW(3) WHERE id=?", ref) == 1, 404, "商品已过期");
      return true;
    });
    return item;
  }

  // Posts and sessions store independent snapshots, never a foreign key to this disposable catalogue.
  @Scheduled(cron = "0 0 3 * * *")
  void cleanup() {
    long cutoff = System.currentTimeMillis() - 86400000L;
    while (db.exec("DELETE FROM discovery_interest WHERE seen_ms<? LIMIT 500", cutoff) == 500) {
      /* bounded deletes */
    }
    while (
      db.atomic(() -> {
        var rows = db.list(
          """
          SELECT id FROM discovery d WHERE touched<NOW(3)-INTERVAL 30 DAY
          AND NOT EXISTS (SELECT 1 FROM discovery_interest i WHERE i.product_id=d.id)
          ORDER BY touched LIMIT 500 FOR UPDATE SKIP LOCKED"""
        );
        for (var row : rows) {
          long ref = row.path("id").asLong();
          db.exec("DELETE FROM discovery WHERE id=?", ref);
          db.event("catalog.changed", obj().put("type", "discovery").put("ref", ref).put("version", 0));
        }
        return rows.size();
      }) == 500
    ) {
      /* release locks between batches */
    }
  }
}
