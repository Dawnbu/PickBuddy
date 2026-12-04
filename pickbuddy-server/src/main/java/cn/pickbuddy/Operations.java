package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class Operations {

  final Db db;
  final CanalReader canal;
  final HotCache hot;

  Operations(Db db, CanalReader canal, HotCache hot) {
    this.db = db;
    this.canal = canal;
    this.hot = hot;
  }

  @GetMapping("/api/personal")
  Object records() {
    return db.list("SELECT * FROM personal WHERE uid=? ORDER BY id DESC", uid());
  }

  @PostMapping("/api/personal")
  Object note(@RequestBody JsonNode b) {
    String kind = str(b, "kind", 25);
    if (kind.equals("remove")) return db.exec(
      "DELETE FROM personal WHERE id=? AND uid=?",
      b.path("id").asLong(),
      uid()
    );
    return Map.of(
      "id",
      db.insert("INSERT INTO personal(uid,kind,body) VALUES(?,?,?)", uid(), kind, str(b, "body", 4000))
    );
  }

  @GetMapping("/api/me/notices")
  Object notices() {
    return db.list("SELECT * FROM notice WHERE uid=? ORDER BY id DESC LIMIT 100", uid());
  }

  @PostMapping("/api/me/notices/read")
  void read() {
    db.exec("UPDATE notice SET seen=1 WHERE uid=?", uid());
  }

  @GetMapping("/api/me/tickets")
  Object tickets() {
    return db.list("SELECT * FROM ticket WHERE uid=? ORDER BY id DESC", uid());
  }

  @PostMapping("/api/me/tickets")
  Object ticket(@RequestBody JsonNode b) {
    return Map.of(
      "id",
      db.insert(
        "INSERT INTO ticket(uid,kind,ref,detail) VALUES(?,?,?,?)",
        uid(),
        str(b, "kind", 30),
        b.path("ref").asText(""),
        str(b, "detail", 2000)
      )
    );
  }

  @PostMapping("/api/admin/tickets/{id}")
  void answer(@PathVariable long id, @RequestBody JsonNode b) {
    db.atomic(() -> {
      var t = db.one("SELECT * FROM ticket WHERE id=? AND uid<>? FOR UPDATE", id, uid());
      String answer = str(b, "answer", 1000);
      check(
        db.exec(
          "UPDATE ticket SET answer=?,version=version+1,state='ANSWERED' WHERE id=? AND version=?",
          answer,
          id,
          b.path("version").asLong()
        ) == 1,
        "STALE_VERSION"
      );
      db.notice(
        t.path("uid").asLong(),
        "工单回复：" + answer.substring(0, Math.min(400, answer.length())),
        "" + id
      );
      db.audit(uid(), "ticket.answer", id, "回复");
      return null;
    });
  }

  @GetMapping("/api/admin/dashboard")
  Object dashboard() {
    return Map.of(
      "canal",
      canal.state,
      "cdc",
      canal.changes.get(),
      "cache",
      hot.counters,
      "counts",
      db.one(
        """
        SELECT (SELECT count(*) FROM listing) products,(SELECT count(*) FROM account) users,
        (SELECT count(*) FROM post) posts,(SELECT count(*) FROM trade_order) orders,
        (SELECT count(*) FROM coupon) coupons,(SELECT count(*) FROM inbox) deliveries"""
      ),
      "outbox",
      db.list("SELECT topic,state,COUNT(*) n FROM outbox GROUP BY topic,state"),
      "issues",
      db.list("SELECT id,reason,state,created_at FROM incident ORDER BY created_at DESC LIMIT 100")
    );
  }

  @GetMapping("/api/admin/{kind:shops|listings|users|tickets|audit|claims|events|campaigns|reconciliation}")
  Object list(@PathVariable String kind) {
    return switch (kind) {
      case "shops" -> db.list("SELECT * FROM shop ORDER BY state='PENDING' DESC,id DESC LIMIT 100");
      case "listings" -> db.list("SELECT * FROM listing ORDER BY state='PENDING' DESC,id DESC LIMIT 100");
      case "users" -> db.list(
        "SELECT id,nickname,kind,enabled,sample FROM account WHERE NOT (sample=1 AND password_hash='!') ORDER BY id DESC LIMIT 250"
      );
      case "tickets" -> db.list("SELECT * FROM ticket ORDER BY id DESC LIMIT 100");
      case "audit" -> db.list("SELECT * FROM audit ORDER BY id DESC LIMIT 100");
      case "events" -> db.list(
        "SELECT event_id,topic,state,attempt,error,created_at FROM outbox ORDER BY created_at DESC LIMIT 100"
      );
      case "claims" -> db.list("SELECT * FROM claim_intent ORDER BY created_at DESC LIMIT 100");
      case "campaigns" -> db.list("SELECT * FROM campaign ORDER BY id DESC LIMIT 100");
      default -> db.list(
        """
        SELECT c.id,c.title,c.total,c.remaining,COUNT(o.id) allocated,c.total-c.remaining-COUNT(o.id) discrepancy
        FROM campaign c LEFT JOIN claim_order o ON c.id=o.campaign_id
        WHERE c.kind<>'ITEM' GROUP BY c.id"""
      );
    };
  }

  @PostMapping("/api/admin/users/{id}/status")
  void user(@PathVariable long id, @RequestBody JsonNode b) {
    db.atomic(() -> {
      check(
        db.exec(
          "UPDATE account SET enabled=? WHERE id=? AND kind<>'ADMIN'",
          b.path("enabled").asBoolean(),
          id
        ) == 1,
        "用户不可修改"
      );
      db.exec("DELETE FROM login_token WHERE uid=?", id);
      db.audit(uid(), "user.change", id, str(b, "reason", 200));
      return null;
    });
  }

  @PostMapping("/api/admin/events/{eid}/replay")
  void retry(@PathVariable String eid, @RequestBody JsonNode b) {
    db.atomic(() -> {
      int updated = db.exec(
        "UPDATE outbox SET state='READY',due=NOW(3),attempt=0 WHERE event_id=? AND state='DEAD'",
        eid
      );
      if (updated == 0) updated = db.exec(
        "UPDATE incident SET state='RETRY',details=JSON_SET(details,'$.attempt',0) WHERE id=? AND state='DEAD'",
        eid
      );
      check(updated == 1, "只允许重投已隔离的事件");
      db.audit(uid(), "event.replay", eid, str(b, "reason", 240));
      return null;
    });
  }
}
