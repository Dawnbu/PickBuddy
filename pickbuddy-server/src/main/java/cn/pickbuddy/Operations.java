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

  @GetMapping("/api/me/notices")
  Object notices() {
    return db.list("SELECT * FROM notice WHERE uid=? ORDER BY id DESC LIMIT 100", uid());
  }

  @PostMapping("/api/me/notices/read")
  void read() {
    db.exec("UPDATE notice SET seen=1 WHERE uid=?", uid());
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
      "decisions",db.one("""
        SELECT COUNT(*) completed,COUNT(DISTINCT r.uid) people,COUNT(DISTINCT r.sid) sessions,
          SUM(d.saved) recorded,SUM(d.rated) rated,SUM(d.helpful) helpful,
          COUNT(DISTINCT IF(d.saved AND d.helpful,r.uid,NULL)) helped
        FROM chat_run r LEFT JOIN (SELECT rid,MAX(kind='决定') saved,
          MAX(kind='评价') rated,MAX(kind='评价' AND body='有帮助') helpful
          FROM personal GROUP BY rid) d ON d.rid=r.id
        WHERE r.state='Completed' AND r.created_at>=DATE_FORMAT(NOW(),'%Y-%m-01')"""),
      "distribution", db.list("SELECT decision,COUNT(*) n FROM personal WHERE decision IS NOT NULL GROUP BY decision"),
      "outbox",
      db.list("SELECT topic,state,COUNT(*) n FROM outbox GROUP BY topic,state"),
      "issues",
      db.list("SELECT id,reason,state,created_at FROM incident ORDER BY created_at DESC LIMIT 100")
    );
  }

  @GetMapping("/api/admin/{kind:shops|listings|users|audit|claims|events|campaigns|reconciliation}")
  Object list(@PathVariable String kind, @RequestParam(defaultValue = "") String q) {
    return switch (kind) {
      case "shops" -> db.list("SELECT * FROM shop ORDER BY state='PENDING' DESC,id DESC LIMIT 100");
      case "listings" -> db.list("SELECT * FROM listing ORDER BY state='PENDING' DESC,id DESC LIMIT 100");
      case "users" -> db.list(
        """
        SELECT id,username,nickname,kind,enabled,sample FROM account
        WHERE password_hash NOT IN ('!', 'disabled')
          AND (?='' OR CAST(id AS CHAR)=? OR LOCATE(?,username)>0 OR LOCATE(?,nickname)>0)
        ORDER BY (username=? OR CAST(id AS CHAR)=?) DESC,kind='SUPER_ADMIN' DESC,kind='ADMIN' DESC,id DESC LIMIT 250""",
        q, q, q, q, q, q
      );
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

  @PostMapping("/api/admin/users/{id}/role")
  void grant(@PathVariable long id, @RequestBody JsonNode b) {
    String role = str(b, "role", 20);
    require(Set.of("USER", "ADMIN").contains(role), 422, "仅可任命或撤销管理员");
    long actor = uid();
    require(actor != id, 403, "不能修改自己的权限");
    db.atomic(() -> {
      var operator = db.one("SELECT kind,enabled FROM account WHERE id=? FOR UPDATE", actor);
      require(operator.path("enabled").asBoolean() && operator.path("kind").asText().equals("SUPER_ADMIN"),
        403, "只有超级管理员可以调整权限");
      String previous = role.equals("ADMIN") ? "USER" : "ADMIN";
      check(db.exec("""
        UPDATE account SET kind=? WHERE id=? AND kind=? AND enabled=1
        AND password_hash NOT IN ('!', 'disabled')""", role, id, previous) == 1,
        "账号已停用或身份已变更，请刷新后重试");
      db.exec("DELETE FROM login_token WHERE uid=?", id);
      db.audit(actor, "staff.role", id, previous + " -> " + role);
      return null;
    });
  }

  @PostMapping("/api/admin/users/{id}/status")
  void user(@PathVariable long id, @RequestBody JsonNode b) {
    db.atomic(() -> {
      check(
        db.exec(
          "UPDATE account SET enabled=? WHERE id=? AND kind='USER'",
          b.path("enabled").asBoolean(),
          id
        ) == 1,
        "用户不可修改"
      );
      db.exec("DELETE FROM login_token WHERE uid=?", id);
      if (!b.path("enabled").asBoolean()) db.exec(
        "UPDATE chat_run SET state='Cancelled' WHERE uid=? AND state IN ('Pending','Running','WaitingUser')",id);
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
