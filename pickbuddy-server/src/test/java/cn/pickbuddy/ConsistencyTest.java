package cn.pickbuddy;

import static org.junit.jupiter.api.Assertions.*;

import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.data.redis.connection.RedisStandaloneConfiguration;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;

class ConsistencyTest {

  @Test
  void badRequestKey() {
    assertThrows(Problem.class, () -> Db.requestKey("x"));
    assertThrows(Problem.class, () -> Db.requestKey("space key"));
    assertEquals("a-b_123", Db.requestKey("a-b_123"));
  }

  @Test
  @EnabledIfEnvironmentVariable(named = "PB_DB", matches = ".+")
  void rejectLateWriterAndOldLock() {
    var cfg = new RedisStandaloneConfiguration("127.0.0.1", Integer.getInteger("test.redis.port", 56384));
    cfg.setPassword(System.getenv("PB_DB"));
    var factory = new LettuceConnectionFactory(cfg);
    factory.afterPropertiesSet();
    String k = "test:{" + UUID.randomUUID() + "}:";
    var keys = List.of(k + "lock", k + "gen", k + "min", k + "data");
    var redis = new StringRedisTemplate(factory);
    try {
      var strings = redis.opsForValue();
      strings.set(k + "lock", "owner1");
      strings.set(k + "gen", "g40");
      redis.execute(HotCache.INVALIDATE, List.of(k + "gen", k + "min"), "41", "g41", k);
      assertEquals(-2L, redis.execute(HotCache.WRITE, keys, "owner1", "g40", "40", "old", "10"));
      assertEquals(-3L, redis.execute(HotCache.WRITE, keys, "owner1", "g41", "40", "old", "10"));
      strings.set(k + "lock", "owner2");
      assertEquals(-1L, redis.execute(HotCache.WRITE, keys, "owner1", "g41", "41", "old", "10"));
      assertEquals(0L, redis.execute(HotCache.RELEASE, List.of(k + "lock"), "owner1"));
      assertEquals("owner2", strings.get(k + "lock"));
      assertNull(strings.get(k + "data"));
      assertEquals(1L, redis.execute(HotCache.WRITE, keys, "owner2", "g41", "41", "new", "10"));
      assertEquals(0L, redis.execute(HotCache.INVALIDATE, List.of(k + "gen", k + "min"), "40", "older", k));
      assertEquals("new", strings.get(k + "data"));
    } finally {
      redis.delete(keys);
      factory.destroy();
    }
  }
}
