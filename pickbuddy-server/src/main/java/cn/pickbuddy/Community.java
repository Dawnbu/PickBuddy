package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;

@RestController
class Community {

  final Db db;

  Community(Db db) {
    this.db = db;
  }

  static final String POSTS = """
  SELECT p.*,a.nickname,IF(a.kind IN ('ADMIN','SUPER_ADMIN'),a.kind,NULL) author_role,a.sample,
  (SELECT COUNT(*) FROM reaction WHERE kind='like' AND target=p.id) likes,
  (SELECT COUNT(*) FROM reply WHERE post_id=p.id) comments
  FROM post p JOIN account a ON a.id=p.uid WHERE p.state='PUBLISHED' """;

  @GetMapping("/api/community/categories")
  Object categories() {
    return db.jdbc.queryForList(
      "SELECT DISTINCT category FROM post WHERE state='PUBLISHED' AND category IS NOT NULL ORDER BY category", String.class);
  }

  @GetMapping({ "/api/community/feed", "/api/community/posts" })
  Object feed(
    @RequestParam(defaultValue = "0") long author,
    @RequestParam(defaultValue = "") String category,
    @RequestParam(defaultValue = "") String q,
    @RequestParam(defaultValue = "0") long before,
    @RequestParam(defaultValue = "latest") String sort
  ) {
    long user = sort.equals("following") ? uid() : 0;
    String order = sort.equals("hot")
      ? "(SELECT COUNT(DISTINCT uid) FROM reaction WHERE target=p.id AND kind IN ('like','save') AND created_at>=NOW()-INTERVAL 7 DAY) DESC,"
      : "";
    var posts = db.list(
      POSTS +
        """
        AND (?=0 OR p.id<?) AND (?='' OR p.category=?) AND (?=0 OR p.uid=?)
        AND (?='' OR LOCATE(?,CONCAT(p.title,p.body))>0)
        AND (?=0 OR EXISTS(SELECT 1 FROM reaction WHERE uid=? AND kind='author' AND target=p.uid))
        ORDER BY """ +
        " " +
        order +
        "p.id DESC LIMIT 30",
      before,
      before,
      category,
      category,
      author,
      author,
      q,
      q,
      user,
      user
    );
    return posts;
  }

  @GetMapping("/api/community/posts/{id}")
  Object post(@PathVariable long id) {
    var p = db.one(POSTS + " AND p.id=?", id);
    p.set(
      "replies",
      db.json.valueToTree(
        db.list(
          "SELECT r.*,a.nickname,IF(a.kind IN ('ADMIN','SUPER_ADMIN'),a.kind,NULL) author_role FROM reply r JOIN account a ON a.id=r.uid WHERE post_id=? ORDER BY r.id",
          id
        )
      )
    );
    return p;
  }

  @GetMapping("/api/community/mine")
  Object mine() {
    return db.list("SELECT * FROM post WHERE uid=? ORDER BY id DESC LIMIT 100", uid());
  }

  @PostMapping("/api/community/posts")
  Object write(@RequestBody JsonNode b) {
    String title = str(b, "title", 150),
      content = str(b, "body", 12000);
    String state = b.path("draft").asBoolean() ? "DRAFT" : "PUBLISHED";
    String relation = str(b, "relation", 50);
    return db.atomic(() -> {
      long id = b.path("id").asLong();
      if (id == 0) id = db.insert(
        "INSERT INTO post(uid,title,body,state,kind,relation) VALUES(?,?,?,?,'ARTICLE',?)",
        uid(),
        title,
        content,
        state,
        relation
      );
      else {
        check(
          db.exec(
            """
            UPDATE post SET title=?,body=?,state=?,relation=?,version=version+1,granted=0
            WHERE id=? AND version=? AND uid=? AND state<>'BLOCKED' AND kind='ARTICLE'""",
            title,
            content,
            state,
            relation,
            id,
            b.path("version").asLong(),
            uid()
          ) == 1,
          "STALE_VERSION"
        );
        revoke(id);
      }
      return Map.of("id", id);
    });
  }

  @PostMapping("/api/community/posts/{id}/comments")
  Object comment(@PathVariable long id, @RequestBody JsonNode b) {
    db.one("SELECT id FROM post WHERE id=? AND state='PUBLISHED'", id);
    return Map.of(
      "id",
      db.insert("INSERT INTO reply(uid,post_id,body) VALUES(?,?,?)", uid(), id, str(b, "body", 1000))
    );
  }

  @GetMapping("/api/me/reactions")
  Object reactions() {
    return db.list("SELECT kind,target FROM reaction WHERE uid=?", uid());
  }

  @RequestMapping(value = "/api/follows/{kind}/{id}", method = { RequestMethod.POST, RequestMethod.DELETE })
  void react(
    @PathVariable String kind,
    @PathVariable long id,
    jakarta.servlet.http.HttpServletRequest request
  ) {
    String table = switch (kind) {
      case "like", "save" -> "post";
      case "author" -> "account";
      default -> throw new IllegalArgumentException();
    };
    if (request.getMethod().equals("DELETE")) db.exec(
      "DELETE FROM reaction WHERE uid=? AND kind=? AND target=?",
      uid(),
      kind,
      id
    );
    else {
      db.one(
        "SELECT id FROM " + table + " WHERE id=?" + (table.equals("post") ? " AND state='PUBLISHED'" : ""),
        id
      );
      db.exec("INSERT IGNORE INTO reaction(uid,kind,target) VALUES(?,?,?)", uid(), kind, id);
    }
  }

  private void revoke(long id) {
    var p = db.one("SELECT version FROM post WHERE id=?", id);
    db.event("knowledge.purge", obj().put("postId", id).put("version", p.path("version").asLong()));
  }

  @PostMapping("/api/community/posts/{id}/{action:withdraw|grant|revoke}")
  void manage(@PathVariable long id, @PathVariable String action, @RequestBody JsonNode b) {
    db.atomic(() -> {
      boolean grant = action.equals("grant");
      check(
        db.exec(
          """
          UPDATE post SET granted=?,state=IF(?,'WITHDRAWN',state),version=version+1
          WHERE id=? AND uid=? AND version=? AND state='PUBLISHED'""",
          grant,
          action.equals("withdraw"),
          id,
          uid(),
          b.path("version").asLong()
        ) == 1,
        "请刷新文章"
      );
      if (grant) db.event(
        "knowledge.review",
        obj()
          .put("postId", id)
          .put("version", b.path("version").asLong() + 1)
      );
      else revoke(id);
      return null;
    });
  }

  @PostMapping("/api/admin/posts/{id}/review")
  void moderate(@PathVariable long id, @RequestBody JsonNode body) {
    db.atomic(() -> {
      check(
        db.exec(
          "UPDATE post SET state=?,version=version+1,granted=0 WHERE id=? AND uid<>? AND state IN ('PUBLISHED','BLOCKED') AND version=?",
          body.path("approve").asBoolean() ? "PUBLISHED" : "BLOCKED",
          id,
          uid(),
          body.path("version").asLong()
        ) == 1,
        "不可审核"
      );
      revoke(id);
      db.audit(uid(), "moderate", id, str(body, "reason", 240));
      return null;
    });
  }

  @GetMapping("/internal/content/{id}")
  Object validate(@PathVariable long id, @RequestParam long version) {
    return db.one(
      """
      SELECT p.id,p.title,p.body,p.version,p.relation,p.category,p.model FROM post p
      WHERE p.state='PUBLISHED' AND p.id=? AND p.version=? AND p.granted=1""",
      id,
      version
    );
  }

  @PostMapping("/internal/content/search")
  Object search(@RequestBody JsonNode b) {
    String category = b.path("category").asText();
    return db.list(
      """
      SELECT p.id,p.title,LEFT(p.body,500) excerpt,p.relation,p.version,p.model,p.category
      FROM post p
      WHERE p.state='PUBLISHED' AND p.category=? AND p.granted=1
      ORDER BY p.id DESC LIMIT 12""",
      category
    );
  }
}
