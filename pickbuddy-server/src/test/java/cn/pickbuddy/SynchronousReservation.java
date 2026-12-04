package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.context.annotation.Profile;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

// Test-only control. Never enqueue the same reservation for asynchronous creation.
@Profile("seckill")
@RestController
class SynchronousReservation {

  static final DefaultRedisScript<String> HOLD_ONLY = new DefaultRedisScript<>(
    Claims.HOLD + "return claim", String.class
  );
  final Claims claims;

  SynchronousReservation(Claims claims) {
    this.claims = claims;
  }

  @PostMapping(value = "/api/campaigns/{cid}/claims", headers = "X-PB-Benchmark=B")
  ResponseEntity<?> claim(
    @PathVariable long cid,
    @RequestBody JsonNode b,
    @RequestHeader("Idempotency-Key") String req
  ) {
    requestKey(req);
    long user = Access.uid();
    var c = claims.campaign(cid);
    check(c.path("kind").asText().equals("LIMITED") && !c.hasNonNull("shop_id"), "PLATFORM_COUPONS_ONLY");
    check(c.path("state").asText().equals("ACTIVE"), "INACTIVE");
    int epoch = c.get("epoch").asInt();
    String id = hash(cid + ":" + epoch + ":" + user + ":" + req).substring(0, 32);
    String reserved = claims.reserve(HOLD_ONLY, c, user, req, id, b, 0, 0);
    check(id.equals(reserved), "DUPLICATE");
    claims.db.atomic(() -> {
      claims.db.exec(
        "INSERT INTO claim_intent(id,uid,campaign_id,epoch,req,state) VALUES(?,?,?,?,?,'RECORDED')",
        id, user, cid, epoch, req
      );
      claims.create(obj().put("claimId", id));
      return null;
    });
    return ResponseEntity.status(201).body(claims.status(id));
  }
}
