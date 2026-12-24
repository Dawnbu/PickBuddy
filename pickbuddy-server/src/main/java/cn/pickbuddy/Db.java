package cn.pickbuddy;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.function.Supplier;
import org.springframework.dao.*;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.*;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@Component
class Db {

  final JdbcTemplate jdbc;
  final ObjectMapper json;
  final TransactionTemplate tx;

  Db(JdbcTemplate jdbc, ObjectMapper json, TransactionTemplate tx) {
    this.jdbc = jdbc;
    this.json = json;
    this.tx = tx;
  }

  <T> T atomic(Supplier<T> work) {
    return tx.execute(status -> work.get());
  }

  int exec(String sql, Object... args) {
    return jdbc.update(sql, args);
  }

  long insert(String sql, Object... args) {
    var key = new GeneratedKeyHolder();
    jdbc.update(c -> {
      var ps = c.prepareStatement(sql, java.sql.Statement.RETURN_GENERATED_KEYS);
      for (int i = 0; i < args.length; i++) ps.setObject(i + 1, args[i]);
      return ps;
    }, key);
    return Objects.requireNonNull(key.getKey()).longValue();
  }

  List<ObjectNode> list(String sql, Object... args) {
    return jdbc.query(
      sql,
      (rs, i) -> {
        var node = json.createObjectNode();
        var meta = rs.getMetaData();
        for (int k = 1; k <= meta.getColumnCount(); k++) {
          String field = meta.getColumnLabel(k);
          Object v = rs.getObject(k);
          if (v != null && meta.getColumnTypeName(k).equals("JSON")) node.set(field, parse(rs.getString(k)));
          else if (v instanceof java.sql.Date day) node.put(field, day.toLocalDate().toString());
          else if (v instanceof java.time.LocalDateTime date) node.put(
            field,
            date.toInstant(java.time.ZoneOffset.UTC).toString()
          );
          else node.set(field, json.valueToTree(v));
        }
        return node;
      },
      args
    );
  }

  ObjectNode find(String sql, Object... args) {
    var rows = list(sql, args);
    return rows.isEmpty() ? null : rows.getFirst();
  }

  ObjectNode one(String sql, Object... args) {
    var row = find(sql, args);
    require(row != null, 404, "记录不存在");
    return row;
  }

  long num(String sql, Object... args) {
    return Optional.ofNullable(jdbc.queryForObject(sql, Long.class, args)).orElse(0L);
  }

  JsonNode parse(String v) {
    try {
      return json.readTree(v);
    } catch (Exception e) {
      throw new IllegalArgumentException("无效数据", e);
    }
  }

  static ObjectNode obj() {
    return com.fasterxml.jackson.databind.node.JsonNodeFactory.instance.objectNode();
  }

  static String id() {
    return UUID.randomUUID().toString().replace("-", "");
  }

  static String hash(String v) {
    try {
      return HexFormat.of().formatHex(
        MessageDigest.getInstance("SHA-256").digest(v.getBytes(StandardCharsets.UTF_8))
      );
    } catch (java.security.NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }

  static void require(boolean ok, int status, String code) {
    if (!ok) throw new Problem(status, code);
  }

  static void check(boolean ok, String code) {
    require(ok, 409, code);
  }

  static String str(JsonNode b, String key, int max) {
    String s = b.path(key).asText("").strip();
    require(!s.isBlank() && s.length() <= max, 422, "请检查字段 " + key);
    return s;
  }

  static int integer(JsonNode b, String key, int min, int max) {
    var n = b.path(key);
    require(
      n.isIntegralNumber() && n.canConvertToInt() && n.asInt() >= min && n.asInt() <= max,
      422,
      "请检查数值 " + key
    );
    return n.asInt();
  }

  static String requestKey(String key) {
    require(key != null && key.matches("[a-zA-Z0-9_-]{6,80}"), 422, "缺少请求编号");
    return key;
  }

  void audit(long uid, String action, Object ref, String detail) {
    exec(
      "INSERT INTO audit(uid,action,ref,detail) VALUES(?,?,?,?)",
      uid,
      action,
      String.valueOf(ref),
      detail
    );
  }

  void event(String topic, JsonNode body) {
    event(id(), topic, body);
  }

  void event(String eid, String topic, JsonNode body) {
    exec("INSERT INTO outbox(event_id,topic,body) VALUES(?,?,?)", eid, topic, body.toString());
  }

  void notice(long uid, String message, String ref) {
    event("user.notice", obj().put("uid", uid).put("message", message).put("ref", ref));
  }

  void manager(long uid, long shop, String duty) {
    require(
      num(
        """
        SELECT count(*) FROM shop s WHERE s.id=? AND (s.owner=? OR EXISTS
        (SELECT 1 FROM shop_member m WHERE m.shop_id=s.id AND m.uid=? AND m.duty IN (?, 'ALL')))
        """,
        shop,
        uid,
        uid,
        duty
      ) > 0,
      403,
      "无店铺操作权限"
    );
  }
}

class Problem extends RuntimeException {

  final int status;

  Problem(int status, String code) {
    super(code);
    this.status = status;
  }
}

@RestControllerAdvice
class Errors {

  @ExceptionHandler(Problem.class)
  ResponseEntity<?> issue(Problem e) {
    return ResponseEntity.status(e.status).body(Map.of("detail", e.getMessage(), "code", e.getMessage()));
  }

  @ExceptionHandler({ DuplicateKeyException.class, DataIntegrityViolationException.class })
  ResponseEntity<?> conflict(Exception e) {
    return ResponseEntity.status(409).body(Map.of("detail", "重复提交或数据冲突"));
  }

  @ExceptionHandler(IllegalArgumentException.class)
  ResponseEntity<?> invalid() {
    return ResponseEntity.unprocessableEntity().body(Map.of("detail", "参数无效"));
  }
}
