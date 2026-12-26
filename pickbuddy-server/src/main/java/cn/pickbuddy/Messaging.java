package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.rabbitmq.client.Channel;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.springframework.amqp.core.*;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.context.annotation.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Configuration
class Topology {

  @Bean
  Declarables messages() {
    var all = new ArrayList<Declarable>();
    var exchange = new TopicExchange("pb.events", true, false);
    all.add(exchange);
    Map.of(
      "decisions",
      "decision.*",
      "trade.create",
      "claim.accepted",
      "trade.reconcile",
      "reserve.*",
      "cache.invalidate",
      "catalog.changed",
      "notices",
      "user.notice",
      "chat.projection",
      "run.*",
      "ai.online",
      "ai.run",
      "ai.control",
      "ai.revoke",
      "ai.knowledge",
      "knowledge.*",
      "ai.background",
      "job.*"
    ).forEach((group, topic) -> {
      var queue = QueueBuilder.durable("pb." + group).build();
      all.add(queue);
      all.add(BindingBuilder.bind(queue).to(exchange).with(topic));
    });
    return new Declarables(all);
  }
}

@Component
class Messaging {

  private final Db db;
  private final RabbitTemplate rabbit;
  private final HotCache cache;
  private final Claims claims;
  private final Chats chats;
  private final DecisionCredits credits;
  private final Discovery discovery;

  Messaging(Db db, RabbitTemplate rabbit, HotCache cache, Claims claims, Chats chats, DecisionCredits credits, Discovery discovery) {
    this.db = db;
    this.rabbit = rabbit;
    this.cache = cache;
    this.claims = claims;
    this.chats = chats;
    this.discovery = discovery;
    this.credits = credits;
  }

  @Scheduled(fixedDelay = 80)
  void publish() {
    String lease = id();
    var batch = db.atomic(() -> {
      var rows = db.list(
        """
        SELECT event_id,topic,body,attempt FROM outbox WHERE state IN ('READY','SENDING')
        AND due<=NOW(3) ORDER BY due LIMIT 100 FOR UPDATE SKIP LOCKED"""
      );
      if (!rows.isEmpty()) db.jdbc.batchUpdate(
        "UPDATE outbox SET state='SENDING',lease=?,due=NOW(3)+INTERVAL 30 SECOND WHERE event_id=?",
        rows
          .stream()
          .map(r -> new Object[] { lease, r.get("event_id").asText() })
          .toList()
      );
      return rows;
    });
    if (batch.isEmpty()) return;
    record Pending(ObjectNode event, CorrelationData correlation) {}
    List<Pending> sent = new ArrayList<>();
    for (var r : batch) {
      String eid = r.get("event_id").asText(),
        topic = r.get("topic").asText();
      var cd = new CorrelationData(eid + lease);
      var envelope = obj()
        .put("eventId", eid)
        .put("eventType", topic)
        .put("schemaVersion", 1)
        .set("payload", r.get("body"));
      Message message = MessageBuilder.withBody(envelope.toString().getBytes(StandardCharsets.UTF_8))
        .setDeliveryMode(MessageDeliveryMode.PERSISTENT)
        .setContentType("application/json")
        .setMessageId(eid)
        .build();
      try {
        rabbit.send("pb.events", topic, message, cd);
        sent.add(new Pending(r, cd));
      } catch (Exception e) {
        fail(r, lease, "BROKER_UNAVAILABLE");
      }
    }
    long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
    var confirmed = new ArrayList<Object[]>();
    for (var item : sent) {
      var cd = item.correlation();
      try {
        if (
          cd
            .getFuture()
            .get(Math.max(1, until - System.nanoTime()), TimeUnit.NANOSECONDS)
            .isAck() &&
          cd.getReturned() == null
        ) confirmed.add(new Object[] { item.event().get("event_id").asText(), lease });
        else fail(item.event(), lease, "ROUTE_OR_NACK");
      } catch (Exception e) {
        fail(item.event(), lease, "UNKNOWN_CONFIRM");
      }
    }
    if (!confirmed.isEmpty()) db.jdbc.batchUpdate(
      "UPDATE outbox SET state='SENT',error=NULL WHERE event_id=? AND lease=?",
      confirmed
    );
  }

  private void fail(ObjectNode r, String lease, String reason) {
    int attempt = r.path("attempt").asInt();
    db.exec(
      """
      UPDATE outbox SET state=?,attempt=attempt+1,error=?,due=TIMESTAMPADD(SECOND,?,NOW(3))
      WHERE event_id=? AND lease=?""",
      attempt >= 5 ? "DEAD" : "READY",
      reason,
      delay(attempt),
      r.get("event_id").asText(),
      lease
    );
  }

  int delay(int n) {
    return new int[] { 1, 5, 30, 120, 600 }[Math.min(n, 4)];
  }

  @RabbitListener(queues = { "pb.trade.create", "pb.trade.reconcile" }, concurrency = "3")
  void trade(Message msg, Channel channel) throws Exception {
    consume(msg, channel);
  }

  @RabbitListener(queues = { "pb.cache.invalidate", "pb.notices", "pb.chat.projection", "pb.decisions" }, concurrency = "2")
  void projections(Message msg, Channel channel) throws Exception {
    consume(msg, channel);
  }

  private void consume(Message msg, Channel channel) throws Exception {
    var props = msg.getMessageProperties();
    String group = props.getConsumerQueue();
    long tag = props.getDeliveryTag();
    String wire = new String(msg.getBody(), StandardCharsets.UTF_8);
    try {
      JsonNode envelope = db.parse(wire);
      String eid = str(envelope, "eventId", 90),
        topic = str(envelope, "eventType", 60);
      JsonNode payload = envelope.get("payload");
      if (!eid.equals(props.getMessageId())) throw new IllegalArgumentException("event id mismatch");
      String digest = hash(topic + payload);
      db.atomic(() -> {
        if (
          db.exec("INSERT IGNORE INTO inbox(group_id,event_id,digest) VALUES(?,?,?)", group, eid, digest) == 0
        ) {
          check(
            db.num(
              "SELECT COUNT(*) FROM inbox WHERE group_id=? AND event_id=? AND digest=?",
              group,
              eid,
              digest
            ) == 1,
            "EVENT_COLLISION"
          );
          return null;
        }
        check(envelope.path("schemaVersion").asInt() == 1, "协议版本不匹配");
        switch (topic) {
          case "decision.paid" -> credits.deposit(str(payload,"order",32));
          case "decision.observed" -> discovery.observe(payload);
          case "claim.accepted" -> claims.create(payload);
          case "reserve.confirm", "reserve.release", "reserve.return" -> claims.settle(payload, topic);
          case "catalog.changed" -> cache.invalidate(
            payload.get("type").asText(),
            payload.get("ref").asLong(),
            payload.get("version").asLong()
          );
          case "user.notice" -> db.exec(
            "INSERT INTO notice(uid,body,ref) VALUES(?,?,?)",
            payload.get("uid").asLong(),
            payload.get("message").asText(),
            payload.path("ref").asText()
          );
          case "run.progress", "run.finished", "run.failed" -> chats.receive(payload);
          default -> throw new IllegalArgumentException("Unknown event type");
        }
        return null;
      });
    } catch (RuntimeException ex) {
      // Durable retry record before ACK. Keep the original event ID across all retries.
      JsonNode data;
      try {
        data = db.parse(wire);
      } catch (Exception e) {
        data = obj().put("invalid", true);
      }
      var retry = data instanceof ObjectNode o ? o : obj().put("invalid", true);
      int attempt = retry.path("attempt").asInt();
      String event = retry.path("eventId").asText(hash(wire));
      String key = hash(group + event);
      retry.put("attempt", attempt + 1);
      db.exec(
        """
        INSERT INTO incident(id,reason,details,state) VALUES(?,?,?,?)
        ON DUPLICATE KEY UPDATE reason=VALUES(reason),details=VALUES(details),state=VALUES(state),created_at=NOW(3)""",
        key,
        ex.getClass().getSimpleName(),
        retry.toString(),
        attempt >= 5 ? "DEAD" : "RETRY"
      );
    }
    channel.basicAck(tag, false);
  }

  @Scheduled(fixedDelay = 1000)
  void retry() {
    for (var row : db.list(
      "SELECT id,details,TIMESTAMPDIFF(SECOND,created_at,NOW()) AS age FROM incident WHERE state='RETRY' LIMIT 50"
    )) {
      var envelope = row.get("details");
      if (row.path("age").asLong() < delay(Math.max(0, envelope.path("attempt").asInt() - 1))) continue;
      var cd = new CorrelationData(id());
      try {
        rabbit.send(
          "pb.events",
          envelope.path("eventType").asText(),
          MessageBuilder.withBody(envelope.toString().getBytes(StandardCharsets.UTF_8))
            .setDeliveryMode(MessageDeliveryMode.PERSISTENT)
            .setMessageId(envelope.path("eventId").asText())
            .build(),
          cd
        );
        if (cd.getFuture().get(3, TimeUnit.SECONDS).isAck() && cd.getReturned() == null) db.exec(
          "UPDATE incident SET state='RESENT' WHERE id=? AND state='RETRY' AND JSON_EXTRACT(details,'$.attempt')=?",
          row.get("id").asText(),
          envelope.path("attempt").asInt()
        );
      } catch (Exception e) {
        return;
      }
    }
  }
}
