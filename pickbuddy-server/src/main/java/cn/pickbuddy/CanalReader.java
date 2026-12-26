package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.alibaba.otter.canal.client.*;
import com.alibaba.otter.canal.protocol.CanalEntry.*;
import jakarta.annotation.PreDestroy;
import java.net.InetSocketAddress;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
class CanalReader {

  final Db db;
  private CanalConnector connector;
  volatile String state = "connecting";
  final AtomicLong changes = new AtomicLong();

  CanalReader(Db db) {
    this.db = db;
  }

  @PreDestroy
  void close() {
    var old = connector;
    connector = null;
    if (old != null) try {
      old.disconnect();
    } catch (Exception ignored) {}
  }

  private long value(List<Column> cols, String key) {
    return cols
      .stream()
      .filter(c -> c.getName().equals(key))
      .mapToLong(c -> Long.parseLong(c.getValue()))
      .findFirst()
      .orElseThrow();
  }

  @Scheduled(fixedDelay = 300)
  void poll() {
    if ("off".equals(System.getenv("PB_CANAL"))) {
      state = "standby";
      return;
    }
    try {
      if (connector == null) {
        var addr = new InetSocketAddress(
          System.getenv().getOrDefault("CANAL_HOST", "127.0.0.1"),
          Integer.parseInt(System.getenv().getOrDefault("CANAL_PORT", "51114"))
        );
        connector = CanalConnectors.newSingleConnector(addr, "example", "", "");
        connector.connect();
        connector.subscribe("pickbuddy\\.(listing|shop|campaign|discovery)");
        connector.rollback();
      }
      var batch = connector.getWithoutAck(256);
      state = "connected";
      if (batch.getId() == -1) return;
      for (var entry : batch.getEntries()) {
        var h = entry.getHeader();
        if (
          entry.getEntryType() != EntryType.ROWDATA ||
          !h.getSchemaName().equals("pickbuddy") ||
          !Set.of("listing", "shop", "campaign", "discovery").contains(h.getTableName())
        ) continue;
        var change = RowChange.parseFrom(entry.getStoreValue());
        boolean deleted = change.getEventType() == EventType.DELETE;
        int seq = 0;
        for (var row : change.getRowDatasList()) {
          var cols = deleted ? row.getBeforeColumnsList() : row.getAfterColumnsList();
          long ref = value(cols, "id"),
            v = deleted ? 0 : value(cols, "version");
          String eid = hash(h.getLogfileName() + ":" + h.getLogfileOffset() + ":" + seq++ + ":" + ref);
          if (
            change.getEventType() == EventType.UPDATE && v == value(row.getBeforeColumnsList(), "version")
          ) continue;
          var payload = obj()
            .put("type", h.getTableName())
            .put("ref", ref)
            .put("version", v)
            .put("source", "canal");
          db.exec(
            "INSERT INTO outbox(event_id,topic,body) VALUES(?,'catalog.changed',?) ON DUPLICATE KEY UPDATE event_id=event_id",
            eid,
            payload.toString()
          );
          changes.incrementAndGet();
        }
      }
      connector.ack(batch.getId());
    } catch (Exception e) {
      state = e.getClass().getSimpleName();
      close();
      java.util.concurrent.locks.LockSupport.parkNanos(3000000000L);
    }
  }
}
