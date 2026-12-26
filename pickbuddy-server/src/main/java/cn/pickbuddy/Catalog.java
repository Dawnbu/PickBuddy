package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.baomidou.mybatisplus.annotation.TableName;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.time.*;
import java.util.*;
import org.apache.ibatis.annotations.Mapper;
import org.springframework.web.bind.annotation.*;

@TableName("shop")
class Shop {

  public Long id;
  public String name, description, state;
  public Long version;
}

@Mapper
interface ShopMapper extends BaseMapper<Shop> {}

@RestController
class Catalog {

  private final Db db;
  private final HotCache cache;
  private final ShopMapper shops;

  Catalog(Db db, HotCache cache, ShopMapper shops) {
    this.db = db;
    this.cache = cache;
    this.shops = shops;
  }

  static final String COLUMNS = """
  SELECT l.id,l.brand,l.model,l.spec,l.category,l.subcategory,l.description,l.shop_id,s.name shop_name,l.price,l.freight,l.version,
  k.available,k.sold FROM listing l JOIN shop s ON s.id=l.shop_id JOIN stock k ON k.listing_id=l.id
  LEFT JOIN catalog_topic c ON c.category=l.category AND c.subcategory=''
  LEFT JOIN catalog_topic t ON t.category=l.category AND t.subcategory=l.subcategory
  WHERE l.state='LIVE' AND s.state='OPEN' """;

  @GetMapping("/api/listings/categories")
  Object topics() {
    return db.list("SELECT category,subcategory FROM catalog_topic ORDER BY id");
  }

  @GetMapping("/api/listings")
  public Object listings(
    @RequestParam(defaultValue = "") String q,
    @RequestParam(defaultValue = "") String category,
    @RequestParam(defaultValue = "") String subcategory,
    @RequestParam(defaultValue = "0") long shop,
    @RequestParam(defaultValue = "popular") String sort,
    @RequestParam(defaultValue = "0") int page,
    @RequestParam(defaultValue = "0") int max,
    @RequestParam(defaultValue = "false") boolean stocked
  ) {
    require(q.length() <= 120 && page >= 0 && page <= 20000, 422, "参数错误");
    var args = new ArrayList<Object>(
      List.of(category, category, subcategory, subcategory, shop, shop, max, max, stocked)
    );
    String filtered =
      COLUMNS +
      """
      AND (?='' OR l.category=?) AND (?='' OR l.subcategory=?)
      AND (?=0 OR l.shop_id=?) AND (?=0 OR l.price<=?) AND (?=0 OR k.available>0)
      """;
    // Separate common qualifiers from names, e.g. 纯棉短袖, L码, 双人冬被.
    String terms = q
      .replaceAll("(单人|双人)被(?![套芯])", "$1 被子")
      .replaceAll("(纯棉|单人|双人|男装|女装)", " $1 ")
      .replaceAll("(?i)(?<![a-z])(xxl|xl|l|m|s)码", " ·$1 ");
    for (String token : terms.strip().split("\\s+")) {
      if (token.equals("双人") || token.equals("单人")) {
        filtered +=
          " AND ((l.category='床上用品' AND l.spec REGEXP ?) OR (l.category<>'床上用品' AND LOCATE(?,l.description)>0)) ";
        args.add(token.equals("双人") ? "^(200|220)×" : "^150×");
        args.add(token);
        continue;
      }
      if (token.isEmpty()) continue;
      filtered += """
      AND LOCATE(?,REPLACE(CONCAT_WS(' ',l.brand,l.model,l.category,l.subcategory,l.spec,s.name,l.description,c.aliases,t.aliases),'×','x'))>0
      """;
      args.add(token.replace('×', 'x').replace('*', 'x'));
    }
    // Filter before merging, so a query for a particular size keeps the correct offer.
    String sql = switch (sort) {
      case "price" -> filtered + " ORDER BY l.price,l.id";
      case "new" -> filtered + " ORDER BY l.id DESC";
      default -> """
      WITH filtered AS (%s), offers AS (
        SELECT id,category,subcategory,sold,ROW_NUMBER() OVER(PARTITION BY category,brand,model ORDER BY sold DESC,id) AS pos
        FROM filtered
      ), topics AS (
        SELECT id,category,sold,ROW_NUMBER() OVER(PARTITION BY category,subcategory ORDER BY sold DESC,id) AS topic_no FROM offers WHERE pos=1
      ), ranked AS (
        SELECT id,ROW_NUMBER() OVER(PARTITION BY category ORDER BY topic_no,sold DESC,id) AS seq FROM topics
      )
      SELECT f.* FROM filtered f JOIN ranked r ON f.id=r.id
      LEFT JOIN catalog_topic c ON c.category=f.category AND c.subcategory=''
      ORDER BY r.seq,COALESCE(c.id,999999),f.id
      """.formatted(filtered);
    };
    args.add(page * 24);
    return db.list(sql + " LIMIT 24 OFFSET ?", args.toArray());
  }

  @GetMapping("/api/shops")
  Object shops() {
    return db.list("SELECT id,name,description,version FROM shop WHERE state='OPEN' ORDER BY id LIMIT 200");
  }

  @GetMapping("/api/shops/{id}")
  Object shop(@PathVariable long id) {
    var value = cache.get("shop", id, () -> {
      Shop s = shops.selectById(id);
      return s == null ? null : db.json.valueToTree(s);
    });
    require("OPEN".equals(value.path("state").asText()), 404, "门店未开放");
    return value;
  }

  @GetMapping("/api/listings/compare")
  Object compare(@RequestParam List<Long> ids) {
    require(ids.size() >= 2 && ids.size() <= 6, 422, "请选 2 至 6 个商品");
    return ids
      .stream()
      .map(id -> {
        var item = detail(id);
        item.set("shop", db.json.valueToTree(shop(item.path("shop_id").asLong())));
        return item;
      })
      .toList();
  }

  private ObjectNode loadListing(long id) {
    return cache.get("listing", id, () -> {
      return db.find(
        "SELECT id,shop_id,brand,model,spec,description,price,freight,category,subcategory,version,state FROM listing WHERE id=?",
        id
      );
    });
  }

  @GetMapping("/api/listings/{id}")
  ObjectNode detail(@PathVariable long id) {
    var item = loadListing(id);
    require("LIVE".equals(item.remove("state").asText()), 404, "商品已下架");

    var live = db.one(
      """
      SELECT s.name shop_name,k.available,k.sold FROM listing l JOIN stock k ON k.listing_id=l.id
      JOIN shop s ON l.shop_id=s.id WHERE l.id=? AND s.state='OPEN' AND l.state='LIVE'""",
      id
    );
    item.setAll(live);
    item.set(
      "variants",
      db.json.valueToTree(
        db.list(
          """
          SELECT l.id,l.spec,l.price,l.freight,s.name shop_name FROM listing l JOIN shop s ON s.id=l.shop_id
          WHERE l.model=? AND l.brand=? AND s.state='OPEN' AND l.state='LIVE' ORDER BY l.price,l.id""",
          item.path("model").asText(),
          item.path("brand").asText()
        )
      )
    );
    item.set(
      "history",
      db.json.valueToTree(
        db.list("SELECT price,changed_at FROM price_history WHERE listing_id=? ORDER BY id DESC LIMIT 30", id)
      )
    );
    return item;
  }

  @GetMapping("/api/campaigns")
  Object campaigns() {
    return db.list(
      """
      SELECT c.*,l.model,l.price,l.freight,CAST(UNIX_TIMESTAMP(NOW(3))*1000 AS UNSIGNED) server_ms FROM campaign c
      LEFT JOIN listing l ON l.id=c.listing_id LEFT JOIN shop s ON s.id=c.shop_id
      WHERE c.state='ACTIVE' AND c.ends>NOW(3) AND (c.shop_id IS NULL OR s.state='OPEN')
      AND (c.listing_id IS NULL OR l.state='LIVE') ORDER BY c.starts DESC LIMIT 100"""
    );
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

  @GetMapping("/api/merchant/shops")
  Object mine() {
    return db.list(
      "SELECT * FROM shop WHERE owner=? OR id IN(SELECT shop_id FROM shop_member WHERE uid=?)",
      uid(),
      uid()
    );
  }

  @PatchMapping("/api/merchant/shops/{id}")
  void submitAgain(@PathVariable long id, @RequestBody JsonNode b) {
    db.atomic(() -> {
      check(
        db.exec(
          "UPDATE shop SET name=?,description=?,state='PENDING',reason=NULL WHERE id=? AND owner=? AND state='HIDDEN' AND version=?",
          str(b, "name", 80),
          str(b, "description", 480),
          id,
          uid(),
          b.path("version").asLong()
        ) == 1,
        "无法重新提交"
      );
      cache.changed("shop", id);
      db.audit(uid(), "shop.reapply", id, "重新提审");
      return null;
    });
  }

  @PostMapping("/api/merchant/applications")
  Object apply(@RequestBody JsonNode b) {
    return Map.of(
      "id",
      db.insert(
        "INSERT INTO shop(owner,name,description) VALUES(?,?,?)",
        uid(),
        str(b, "name", 80),
        str(b, "description", 480)
      )
    );
  }

  @PutMapping("/api/merchant/shops/{id}/members/{member}")
  void assign(@PathVariable long id, @PathVariable long member, @RequestBody JsonNode b) {
    require(db.num("SELECT COUNT(*) FROM shop WHERE id=? AND owner=?", id, uid()) > 0, 403, "仅店主可操作");
    var duty = str(b, "duty", 12);
    check(Set.of("ALL", "SHIP", "PRODUCT", "PROMOTION", "REMOVE").contains(duty), "权限无效");
    if (duty.equals("REMOVE")) db.exec("DELETE FROM shop_member WHERE shop_id=? AND uid=?", id, member);
    else db.exec(
      "INSERT INTO shop_member VALUES(?,?,?) ON DUPLICATE KEY UPDATE duty=VALUES(duty)",
      id,
      member,
      duty
    );
    db.audit(uid(), "member." + duty, id, "" + member);
  }

  @GetMapping("/api/merchant/shops/{id}/{part:listings|orders|campaigns|stats}")
  Object desk(@PathVariable long id, @PathVariable String part) {
    db.manager(
      uid(),
      id,
      switch (part) {
        case "orders" -> "SHIP";
        case "campaigns" -> "PROMOTION";
        default -> "PRODUCT";
      }
    );
    return switch (part) {
      case "listings" -> db.list(
        "SELECT l.*,k.available,k.locked,k.sold,k.reserved FROM listing l JOIN stock k ON l.id=k.listing_id WHERE shop_id=? ORDER BY l.id DESC",
        id
      );
      case "orders" -> db.list(
        "SELECT * FROM trade_order WHERE shop_id=? ORDER BY created_at DESC LIMIT 150",
        id
      );
      case "campaigns" -> db.list("SELECT * FROM campaign WHERE shop_id=? ORDER BY id DESC", id);
      default -> db.list(
        "SELECT state,COUNT(*) n,SUM(amount) value_cents FROM trade_order WHERE shop_id=? GROUP BY state",
        id
      );
    };
  }

  @PostMapping("/api/merchant/shops/{id}/listings")
  Object add(@PathVariable long id, @RequestBody JsonNode b) {
    db.manager(uid(), id, "PRODUCT");
    return db.atomic(() -> {
      check(db.num("SELECT COUNT(*) FROM shop WHERE id=? AND state='OPEN'", id) == 1, "店铺未营业");
      String category = str(b, "category", 40),
        sub = b.path("subcategory").asText("").strip();
      require(
        sub.isEmpty() ||
          db.num("SELECT COUNT(*) FROM catalog_topic WHERE category=? AND subcategory=?", category, sub) == 1,
        422,
        "细分类目与品类不匹配"
      );
      long item = db.insert(
        "INSERT INTO listing(shop_id,category,subcategory,brand,model,spec,description,price,freight) VALUES(?,?,?,?,?,?,?,?,?)",
        id,
        category,
        sub,
        str(b, "brand", 60),
        str(b, "model", 120),
        str(b, "spec", 120),
        str(b, "description", 1200),
        integer(b, "price", 1, 100000000),
        integer(b, "freight", 0, 1000000)
      );
      db.exec("INSERT INTO stock(listing_id,available) VALUES(?,?)", item, integer(b, "qty", 0, 1000000));
      cache.changed("listing", item);
      db.audit(uid(), "listing.submit", item, "新商品");
      return Map.of("id", item);
    });
  }

  @PatchMapping("/api/merchant/listings/{id}")
  void edit(@PathVariable long id, @RequestBody JsonNode b) {
    db.atomic(() -> {
      var p = db.one("SELECT * FROM listing WHERE id=? FOR UPDATE", id);
      db.manager(uid(), p.get("shop_id").asLong(), "PRODUCT");
      String state = b.path("state").asText(p.get("state").asText());
      check(
        state.equals(p.get("state").asText()) || state.equals("HIDDEN") || state.equals("PENDING"),
        "需要平台审核"
      );
      check(
        db.exec(
          "UPDATE listing SET price=?,state=? WHERE id=? AND version=?",
          integer(b, "price", 1, 100000000),
          state,
          id,
          b.path("version").asLong()
        ) == 1,
        "STALE_VERSION"
      );
      if (b.has("qty")) db.exec(
        "UPDATE stock SET available=? WHERE listing_id=?",
        integer(b, "qty", 0, 1000000),
        id
      );
      db.audit(
        uid(),
        "listing.update",
        id,
        p.get("price") + " → " + b.get("price") + " " + str(b, "reason", 250)
      );
      cache.changed("listing", id);
      return null;
    });
  }

  @PostMapping("/api/admin/{resource:shops|listings}/{id}/review")
  void review(@PathVariable String resource, @PathVariable long id, @RequestBody JsonNode b) {
    boolean store = resource.equals("shops");
    var table = store ? "shop" : "listing";
    db.atomic(() -> {
      long owner = db.num(
        store
          ? "SELECT owner FROM shop WHERE id=?"
          : "SELECT s.owner FROM shop s JOIN listing l ON s.id=l.shop_id WHERE l.id=?",
        id
      );
      require(owner != uid(), 403, "不能审核自己的商品或店铺");
      String reason = str(b, "reason", 240);
      check(
        db.exec(
          "UPDATE " + table + " SET state=?,reason=? WHERE id=? AND version=?",
          b.path("approve").asBoolean() ? (store ? "OPEN" : "LIVE") : "HIDDEN",
          reason,
          id,
          b.path("version").asLong()
        ) == 1,
        "STALE_VERSION"
      );
      db.audit(uid(), table + ".review", id, reason);
      cache.changed(table, id);
      return null;
    });
  }

  @PostMapping("/api/admin/campaigns")
  Object platform(@RequestBody JsonNode b) {
    return launch(null, b);
  }

  @PostMapping("/api/merchant/shops/{id}/campaigns")
  Object merchant(@PathVariable long id, @RequestBody JsonNode b) {
    db.manager(uid(), id, "PROMOTION");
    return launch(id, b);
  }

  private Object launch(Long shop, JsonNode b) {
    String kind = str(b, "kind", 20);
    int n = integer(b, "total", 1, 1000000),
      discount = integer(b, "discount", 1, 10000000);
    int days = integer(b, "days", 1, 365),
      threshold = integer(b, "threshold", 0, 10000000);
    int delay = b.has("delay") ? integer(b, "delay", 0, 86400) : 0;
    Long item = b.path("listingId").asLong() > 0 ? b.path("listingId").asLong() : null;
    boolean flash = kind.equals("ITEM");
    if ("AI决策套餐".equals(b.path("category").asText().strip()))
      require(shop==null && item==null && !flash,422,"决策套餐券只能由平台发行");
    require(
      Set.of("NORMAL", "LIMITED", "ITEM").contains(kind) && (!flash || item != null),
      422,
      "活动类型无效"
    );
    return db.atomic(() -> {
      Long actualShop = shop;
      if (item != null) {
        var listing = db.one("SELECT * FROM listing WHERE id=? AND state='LIVE' FOR UPDATE", item);
        actualShop = listing.get("shop_id").asLong();
        require(shop == null || shop.equals(actualShop), 403, "跨店活动");
        if (flash) {
          check(listing.get("price").asInt() > discount, "折扣超过售价");
          check(
            db.exec(
              "UPDATE stock SET available=available-?,reserved=reserved+? WHERE listing_id=? AND available>=?",
              n,
              n,
              item,
              n
            ) == 1,
            "库存不足"
          );
        }
      }
      long id = db.insert(
        """
        INSERT INTO campaign(title,kind,shop_id,listing_id,category,threshold_cents,discount,total,remaining,starts,ends,expires,state)
        VALUES(?,?,?,?,?,?,?,?,?,TIMESTAMPADD(SECOND,?,NOW(3)),TIMESTAMPADD(DAY,?,NOW(3)),TIMESTAMPADD(DAY,?,NOW(3)),'PREPARING')""",
        str(b, "title", 90),
        kind,
        actualShop,
        item,
        b.path("category").asText("").isBlank() ? null : str(b, "category", 40),
        threshold,
        discount,
        n,
        n,
        delay,
        days,
        days + 7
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

  @GetMapping("/internal/catalog/models")
  Object models() {
    return db.list(
      """
      SELECT DISTINCT l.brand,l.model,l.category,l.subcategory,c.aliases AS categoryTerms,t.aliases AS topicTerms
      FROM listing l JOIN shop s ON l.shop_id=s.id
      LEFT JOIN catalog_topic c ON c.category=l.category AND c.subcategory=''
      LEFT JOIN catalog_topic t ON t.category=l.category AND t.subcategory=l.subcategory
      WHERE l.state='LIVE' AND s.state='OPEN' ORDER BY l.category,l.brand,l.model LIMIT 5000"""
    );
  }

  @PostMapping("/internal/catalog/search")
  Object internal(@RequestBody JsonNode b) {
    String cat = b.path("category").asText(""),
      term = b.path("model").asText("");
    long ref = b.path("listingId").asLong(),
      user = b.path("uid").asLong();
    var rows = db.list(
      COLUMNS +
        """
        AND (?=0 OR l.id=?) AND (?='' OR l.category=?) AND (?='' OR LOCATE(?,l.model)>0)
        AND k.available>0 ORDER BY l.price+l.freight,l.id LIMIT 1000""",
      ref,
      ref,
      cat,
      cat,
      term,
      term
    );
    var coupons = db.list(
      """
      SELECT c.* FROM coupon u JOIN campaign c ON c.id=u.campaign_id WHERE u.uid=?
      AND u.state='AVAILABLE' AND c.expires>NOW(3)""",
      user
    );
    for (var r : rows) {
      int price = r.get("price").asInt();
      int discount = coupons
        .stream()
        .filter(c -> Trade.applicable(c, r) && price >= c.path("threshold_cents").asInt())
        .mapToInt(c -> c.get("discount").asInt())
        .max()
        .orElse(0);
      r.put("total", Math.max(0, price - discount) + r.get("freight").asInt()).put(
        "discount",
        Math.min(price, discount)
      );
    }
    return rows;
  }
}
