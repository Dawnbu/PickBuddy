package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@RestController
class Chats {

  final Db db;
  final RestClient agent;

  Chats(
    Db db,
    @Value("${PB_INTERNAL}") String secret,
    @Value("${PB_AGENT:http://127.0.0.1:8041}") String base
  ) {
    this.db = db;
    var f = new JdkClientHttpRequestFactory(
      HttpClient.newBuilder()
        .version(HttpClient.Version.HTTP_1_1)
        .connectTimeout(Duration.ofSeconds(2))
        .build()
    );
    f.setReadTimeout(Duration.ofSeconds(8));
    agent = RestClient.builder()
      .baseUrl(base)
      .requestFactory(f)
      .defaultHeader("X-PB-Service", secret)
      .build();
  }

  @PostMapping("/sessions")
  Object create(@RequestBody JsonNode b) {
    String sid = id();
    db.exec("INSERT INTO chat_session(id,uid,title) VALUES(?,?,'新选购')", sid, uid());
    return Map.of("session_id", sid, "version", 0);
  }

  @GetMapping("/sessions")
  Object sessions(@RequestParam(defaultValue = "") String q) {
    return db.list(
      "SELECT * FROM chat_session WHERE uid=? AND LOCATE(?,title)>0 ORDER BY changed_at DESC LIMIT 100",
      uid(),
      q
    );
  }

  @GetMapping("/sessions/{sid}")
  ObjectNode session(@PathVariable String sid) {
    return db.one("SELECT * FROM chat_session WHERE id=? AND uid=?", sid, uid());
  }

  @PatchMapping("/sessions/{sid}")
  void rename(@PathVariable String sid, @RequestBody JsonNode b) {
    check(
      db.exec(
        "UPDATE chat_session SET title=? WHERE id=? AND uid=? AND version=?",
        str(b, "title", 80),
        sid,
        uid(),
        b.path("version").asLong()
      ) == 1,
      "STALE_VERSION"
    );
  }

  @DeleteMapping("/sessions/{sid}")
  void delete(@PathVariable String sid) {
    db.atomic(() -> {
      check(db.exec("DELETE FROM chat_session WHERE id=? AND uid=?", sid, uid()) == 1, "会话不存在");
      db.exec("DELETE FROM run_event WHERE rid IN (SELECT id FROM chat_run WHERE sid=?)", sid);
      db.exec("DELETE FROM chat_run WHERE sid=?", sid);
      db.event("ai.revoke", obj().put("sid", sid).put("uid", uid()));
      return null;
    });
  }

  @GetMapping("/sessions/{sid}/messages")
  Object messages(@PathVariable String sid) {
    session(sid);
    var rows = db.list("SELECT * FROM chat_run WHERE sid=? AND uid=? ORDER BY version", sid, uid());
    for (var row : rows) redact(row);
    return rows;
  }

  void redact(ObjectNode row) {
    for (var post : row.at("/answer/sources")) {
      if (
        post.has("postId") &&
        db.num(
          "SELECT COUNT(*) FROM post WHERE id=? AND version=? AND state='PUBLISHED' AND granted=1",
          post.get("postId").asLong(),
          post.path("version").asLong()
        ) == 0
      ) {
        row.set("answer", obj().put("text", "引用已撤回，请重新研究"));
        return;
      }
    }
  }

  @PostMapping("/sessions/{sid}/messages")
  Object send(@PathVariable String sid, @RequestBody JsonNode b) {
    long user = uid();
    String req = requestKey(str(b, "request_id", 80));
    return db.atomic(() -> {
      var a = db.one("SELECT consent FROM account WHERE id=? AND enabled=1 FOR UPDATE", user);
      require(a.get("consent").asBoolean(), 403, "请在个人中心开启站内 AI 研究");
      var session = db.one("SELECT * FROM chat_session WHERE uid=? AND id=? FOR UPDATE", user, sid);
      var prev = db.find("SELECT * FROM chat_run WHERE sid=? AND req=?", sid, req);
      if (prev != null) {
        check(prev.get("params").equals(b), "IDEMPOTENCY_CONFLICT");
        redact(prev);
        return prev;
      }
      long version = session.get("version").asLong();
      check(version == b.path("version").asLong(-1), "STALE_VERSION");
      String kind = b.path("kind").asText("message"),
        old = session.path("current_run").asText("");
      var before = db.find("SELECT * FROM chat_run WHERE id=? FOR UPDATE", old);
      if (Set.of("skip", "reply").contains(kind)) check(
        before != null && before.path("state").asText().equals("WaitingUser"),
        "当前没有待澄清问题"
      );
      if (Set.of("edit", "regenerate").contains(kind)) check(
        before != null && old.equals(b.path("target").asText()),
        "只能修改最近一轮"
      );
      if (kind.equals("regenerate")) check(
        !before.at("/answer/memoryAction").asBoolean(), "记忆操作不能重复执行"
      );
      String q = switch (kind) {
        case "regenerate" -> before.path("question").asText();
        case "skip" -> before.path("question").asText() + " 请按已知条件继续";
        case "reply" -> before.path("question").asText() + " " + str(b, "text", 1000);
        case "edit_needs" -> str(b, "changes", 400);
        case "message", "edit", "replace" -> str(b, "text", 1500);
        default -> throw new IllegalArgumentException();
      };
      if (before != null && before.path("state").asText().matches("Pending|Running|WaitingUser")) {
        db.exec("UPDATE chat_run SET state='Cancelled' WHERE id=?", old);
        db.exec("INSERT INTO run_event(rid,label,state) VALUES(?,'已被新需求替换','Cancelled')", old);
      }
      String parent =
        before == null
          ? null
          : before.path("state").asText().equals("Completed") &&
              !Set.of("edit", "regenerate", "replace").contains(kind)
            ? old
            : before.path("parent_run").asText(null);
      String rid = id();
      long next = version + 1;
      db.exec(
        "INSERT INTO chat_run(id,sid,uid,req,question,version,state,params,parent_run) VALUES(?,?,?,?,?,?,'Pending',?,?)",
        rid,
        sid,
        user,
        req,
        q,
        next,
        b.toString(),
        parent
      );
      db.exec(
        "UPDATE chat_session SET current_run=?,title=IF(version=0,LEFT(?,32),title),version=? WHERE id=?",
        rid,
        q,
        next,
        sid
      );
      db.exec("INSERT INTO run_event(rid,label,state) VALUES(?,'已受理','Pending')", rid);
      db.event("ai.run", obj().put("rid", rid).put("version", next));
      return db.one("SELECT * FROM chat_run WHERE id=?", rid);
    });
  }

  @GetMapping("/internal/runs/{rid}/context")
  Object context(@PathVariable String rid) {
    var r = db.one(
      """
      SELECT r.* FROM chat_run r JOIN chat_session s ON s.current_run=r.id AND s.version=r.version
      JOIN account a ON a.id=r.uid WHERE r.id=? AND r.state IN ('Pending','Running') AND a.enabled=1 AND a.consent=1""",
      rid
    );
    return r;
  }

  @PostMapping("/internal/runs/{rid}/history")
  Object history(@PathVariable String rid, @RequestBody JsonNode ids) {
    require(ids.isArray() && ids.size() <= 6, 422, "对话窗口无效");
    var rows = db.list(
      """
      SELECT h.id,h.answer FROM chat_run r
      JOIN chat_session s ON s.id=r.sid AND s.uid=r.uid JOIN account a ON a.id=r.uid
      JOIN chat_run h ON h.uid=r.uid AND h.sid=r.sid AND h.version<r.version
      WHERE r.id=? AND a.enabled=1 AND a.consent=1 AND h.state='Completed'
      AND JSON_CONTAINS(?, JSON_QUOTE(h.id))""",
      rid,
      ids.toString()
    );
    var answers = obj();
    for (var row : rows) {
      redact(row);
      answers.put(row.get("id").asText(), row.at("/answer/text").asText(""));
    }
    return answers;
  }

  @GetMapping("/internal/runs/{rid}/memory-source")
  Object memorySource(@PathVariable String rid) {
    return db.one(
      """
      SELECT r.uid,r.sid,r.question,r.params FROM chat_run r
      JOIN chat_session s ON s.id=r.sid AND s.uid=r.uid JOIN account a ON a.id=r.uid
      WHERE r.id=? AND a.enabled=1 AND a.consent=1 AND r.state='Completed'""",
      rid
    );
  }

  @GetMapping("/runs/{rid}")
  ObjectNode run(@PathVariable String rid) {
    var row = db.one("SELECT * FROM chat_run WHERE uid=? AND id=?", uid(), rid);
    redact(row);
    return row;
  }

  @PostMapping("/runs/{rid}/cancel")
  Object cancel(@PathVariable String rid, @RequestBody JsonNode b) {
    return db.atomic(() -> {
      check(
        db.exec(
          "UPDATE chat_run SET state='Cancelled' WHERE uid=? AND id=? AND version=? AND state IN ('Pending','Running','WaitingUser')",
          uid(),
          rid,
          b.path("version").asLong()
        ) == 1,
        "STALE_VERSION"
      );
      db.exec("INSERT INTO run_event(rid,label,state) VALUES(?,'已停止','Cancelled')", rid);
      return run(rid);
    });
  }

  @PostMapping("/sessions/{sid}/answer")
  Object select(@PathVariable String sid, @RequestBody JsonNode b) {
    return db.atomic(() -> {
      var current = session(sid);
      var active = db.find("SELECT state FROM chat_run WHERE id=?", current.path("current_run").asText());
      check(
        active == null || !active.path("state").asText().matches("Pending|Running|WaitingUser"),
        "请先停止当前任务"
      );
      String target = str(b, "rid", 32);
      var row = run(target);
      check(
        row.path("sid").asText().equals(sid) && row.path("state").asText().equals("Completed"),
        "回答不可选"
      );
      check(
        db.exec(
          "UPDATE chat_session SET current_run=?,version=version+1 WHERE id=? AND version=? AND uid=?",
          target,
          sid,
          b.path("version").asLong(-1),
          uid()
        ) == 1,
        "STALE_VERSION"
      );
      return row;
    });
  }

  void receive(JsonNode payload) {
    String rid = str(payload, "rid", 32),
      state = str(payload, "state", 24);
    if (!state.matches("Running|Completed|Failed|WaitingUser")) throw new IllegalArgumentException();
    String label = str(payload, "label", 140);
    if (
      db.exec(
        """
        UPDATE chat_run r JOIN chat_session s ON s.current_run=r.id AND s.version=r.version
        JOIN account a ON a.id=r.uid SET r.state=?,r.answer=? WHERE r.id=? AND r.version=?
        AND a.enabled=1 AND a.consent=1 AND r.state IN ('Pending','Running')""",
        state,
        payload.hasNonNull("answer") ? payload.get("answer").toString() : null,
        rid,
        payload.path("version").asLong()
      ) == 1
    ) {
      db.exec("INSERT INTO run_event(rid,label,state) VALUES(?,?,?)", rid, label, state);
      if (state.equals("Completed") && payload.path("consolidate").asBoolean()) db.event(
        "job.memory",
        obj().put("rid", rid)
      );
    }
  }

  @GetMapping(value = "/runs/{rid}/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
  SseEmitter events(
    @PathVariable String rid,
    @RequestParam(defaultValue = "0") long after,
    @RequestHeader(value = "Last-Event-ID", defaultValue = "0") long last,
    jakarta.servlet.http.HttpServletRequest request
  ) {
    long user = uid();
    run(rid);
    String digest = hash(Access.token(request));
    var sink = new SseEmitter(90000L);
    Thread.startVirtualThread(() -> {
      long cursor = Math.max(last, after);
      try {
        for (int i = 0; i < 270; i++) {
          var r = db.find(
            """
            SELECT state FROM chat_run JOIN login_token t ON t.uid=chat_run.uid AND t.digest=?
            WHERE id=? AND chat_run.uid=? AND t.expires>NOW()""",
            digest,
            rid,
            user
          );
          if (r == null) break;
          for (var e : db.list("SELECT * FROM run_event WHERE rid=? AND seq>? ORDER BY seq", rid, cursor)) {
            cursor = e.path("seq").asLong();
            sink.send(
              SseEmitter.event()
                .id("" + cursor)
                .data(e.put("refresh", true))
            );
          }
          if (!r.get("state").asText().matches("Running|Pending")) break;
          Thread.sleep(300);
        }
        sink.complete();
      } catch (Exception e) {
        sink.completeWithError(e);
      }
    });
    return sink;
  }

  @RequestMapping(
    value = "/api/ai/{module:memory|knowledge|runs|evaluation|config|profiles|cases}",
    method = { RequestMethod.GET, RequestMethod.POST }
  )
  Object manage(@PathVariable String module, @RequestBody(required = false) JsonNode body) {
    boolean admin = Access.admin();
    if (!Set.of("memory", "profiles").contains(module)) require(admin, 403, "无 AI 管理权限");
    long user = uid();
    if (
      body != null &&
      Set.of("memory", "profiles").contains(module) &&
      !Set.of("remove", "clear", "disable").contains(body.path("action").asText())
    ) require(
      db.num("SELECT COUNT(*) FROM account WHERE id=? AND consent=1", user) == 1,
      403,
      "请先开启站内 AI 研究"
    );
    if (module.equals("memory") && body != null && body.path("action").asText().equals("purchase")) {
      var order = db.one(
        "SELECT snapshot FROM trade_order WHERE uid=? AND id=? AND state='DONE'",
        user,
        body.path("orderId").asText()
      );
      long listing = body.path("listingId").asLong();
      JsonNode item = null;
      for (var line : order.path("snapshot").path("items")) {
        if (line.path("id").asLong() == listing) item = line;
      }
      require(item != null, 404, "订单中没有该商品");
      body = obj()
        .put("action", "save")
        .put("scope", item.path("category").asText())
        .put("strength", "experience")
        .put("body", "已购 " + item.path("brand").asText() + " " + item.path("model").asText());
    }
    var input = obj().put("uid", user).put("admin", admin);
    if (body != null) input.set("command", body);
    try {
      var result = agent
        .post()
        .uri("/internal/" + module)
        .body(input)
        .retrieve()
        .body(JsonNode.class);
      if (body != null && admin && !Set.of("memory", "profiles").contains(module)) db.audit(
        user,
        "ai." + module,
        body.path("id").asText(""),
        body
          .path("action")
          .asText("")
          .substring(0, Math.min(40, body.path("action").asText("").length()))
      );
      return result;
    } catch (org.springframework.web.client.HttpClientErrorException e) {
      throw new Problem(e.getStatusCode().value(), "操作无效");
    } catch (org.springframework.web.client.RestClientException e) {
      throw new Problem(503, "智能服务暂不可用");
    }
  }
}
