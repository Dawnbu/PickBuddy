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
  SELECT p.*,a.nickname,IF(a.kind IN ('ADMIN','SUPER_ADMIN'),a.kind,NULL) author_role,a.sample,l.brand,l.model,l.category,l.spec,o.state order_state,
  (SELECT COUNT(*) FROM reaction WHERE kind='like' AND target=p.id) likes,
  (SELECT COUNT(*) FROM reply WHERE post_id=p.id) comments
  FROM post p JOIN account a ON a.id=p.uid LEFT JOIN listing l ON l.id=p.listing_id
  LEFT JOIN trade_order o ON p.order_id=o.id WHERE p.state='PUBLISHED' """;

  ObjectNode safe(ObjectNode x) {
    x.put("verified", x.hasNonNull("order_id"));
    x.remove("order_id");
    return x;
  }

  @GetMapping({ "/api/community/feed", "/api/community/posts" })
  Object feed(
    @RequestParam(defaultValue = "0") long author,
    @RequestParam(defaultValue = "") String category,
    @RequestParam(defaultValue = "") String q,
    @RequestParam(defaultValue = "0") long listing,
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
        AND (?=0 OR p.id<?) AND (?=0 OR p.listing_id=?) AND (?='' OR l.category=?) AND (?=0 OR p.uid=?)
        AND (?='' OR LOCATE(?,CONCAT(p.title,p.body))>0)
        AND (?=0 OR EXISTS(SELECT 1 FROM reaction WHERE uid=? AND ((kind='author' AND target=p.uid) OR (kind='shop' AND target=l.shop_id))))
        ORDER BY """ +
        " " +
        order +
        "p.id DESC LIMIT 30",
      before,
      before,
      listing,
      listing,
      category,
      category,
      author,
      author,
      q,
      q,
      user,
      user
    );
    posts.forEach(this::safe);
    return posts;
  }

  @GetMapping("/api/community/posts/{id}")
  Object post(@PathVariable long id) {
    var p = safe(db.one(POSTS + " AND p.id=?", id));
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
    long item = b.path("listingId").asLong();
    if (item != 0) db.one("SELECT id FROM listing WHERE id=?", item);
    String title = str(b, "title", 150),
      content = str(b, "body", 12000);
    String state = b.path("draft").asBoolean() ? "DRAFT" : "PUBLISHED";
    String relation = str(b, "relation", 50);
    return db.atomic(() -> {
      long id = b.path("id").asLong();
      if (id == 0) id = db.insert(
        "INSERT INTO post(uid,listing_id,title,body,state,kind,relation) VALUES(?,?,?,?,?,'ARTICLE',?)",
        uid(),
        item == 0 ? null : item,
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

  @PostMapping("/api/order-lines/{item}/reviews")
  Object review(@PathVariable long item, @RequestBody JsonNode b) {
    String oid = str(b, "orderId", 32);
    require(
      db.num(
        """
        SELECT COUNT(*) FROM trade_order t JOIN order_line l ON l.order_id=t.id WHERE t.id=?
         AND t.uid=? AND l.listing_id=? AND t.state='DONE'""",
        oid,
        uid(),
        item
      ) == 1,
      403,
      "仅限已收货订单"
    );
    var old = db.find("SELECT id FROM post WHERE order_id=? AND listing_id=? AND uid=?", oid, item, uid());
    if (old != null) {
      return comment(old.get("id").asLong(), obj().put("body", "追加体验 · " + str(b, "body", 960)));
    }
    return Map.of(
      "id",
      db.insert(
        """
        INSERT INTO post(uid,listing_id,title,body,state,kind,relation,order_id)
        VALUES(?,?,?,?,'PUBLISHED','REVIEW','自费购入',?)""",
        uid(),
        item,
        str(b, "title", 120),
        str(b, "body", 5000),
        oid
      )
    );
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
      case "shop" -> "shop";
      case "author" -> "account";
      case "favorite" -> "listing";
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
      SELECT p.id,p.title,p.body,p.version,p.relation,l.category,l.model FROM post p LEFT JOIN listing l ON p.listing_id=l.id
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
      SELECT p.id,p.title,LEFT(p.body,500) excerpt,p.relation,p.version,l.model,l.category
      FROM post p JOIN listing l ON p.listing_id=l.id
      WHERE p.state='PUBLISHED' AND l.category=? AND p.granted=1
      ORDER BY p.id DESC LIMIT 12""",
      category
    );
  }
}
