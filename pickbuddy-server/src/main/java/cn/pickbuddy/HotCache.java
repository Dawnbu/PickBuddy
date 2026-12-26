package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.node.ObjectNode;
import com.github.benmanes.caffeine.cache.*;
import jakarta.annotation.PreDestroy;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.LongAdder;
import java.util.function.Supplier;
import net.rubyeye.xmemcached.*;
import org.springframework.context.annotation.*;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.listener.*;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.*;

@Configuration
class CacheBroadcast {

  @Bean
  RedisMessageListenerContainer invalidations(RedisConnectionFactory redis, HotCache cache) {
    var c = new RedisMessageListenerContainer();
    c.setConnectionFactory(redis);
    c.addMessageListener(
      (m, p) -> cache.evict(new String(m.getBody(), java.nio.charset.StandardCharsets.UTF_8)),
      new ChannelTopic("pb.invalidate")
    );
    return c;
  }
}

@Component
class HotCache {

  final Db db;
  final StringRedisTemplate redis;
  final MemcachedClient mem;
  final Cache<String, String> local = Caffeine.newBuilder()
    .maximumSize(8192)
    .expireAfterWrite(Duration.ofSeconds(3))
    .build();
  final Map<String, LongAdder> counters = new ConcurrentHashMap<>();
  private final Semaphore permits = new Semaphore(12);
  private final Object[] guards = java.util.stream.IntStream.range(0, 128)
    .mapToObj(i -> new Object())
    .toArray();
  private final Map<String, CompletableFuture<String>> inflight = new ConcurrentHashMap<>();

  // A random generation also fences deletion, recreation and resets of the Redis watermark.
  static final DefaultRedisScript<Long> WRITE = new DefaultRedisScript<>(
    """
    if redis.call('get',KEYS[1])~=ARGV[1] then return -1 end
    if redis.call('get',KEYS[2])~=ARGV[2] then return -2 end
    if tonumber(redis.call('get',KEYS[3]) or '0')>tonumber(ARGV[3]) then return -3 end
    redis.call('set',KEYS[4],ARGV[4],'EX',ARGV[5])
    redis.call('del',KEYS[1])
    return 1
    """,
    Long.class
  );
  static final DefaultRedisScript<Long> INVALIDATE = new DefaultRedisScript<>(
    """
    local old=tonumber(redis.call('get',KEYS[2]) or '0')
    local next=tonumber(ARGV[1])
    if next>0 and next<old then return 0 end
    redis.call('set',KEYS[1],ARGV[2],'EX',86400)
    redis.call('set',KEYS[2],ARGV[1],'EX',86400)
    redis.call('publish','pb.invalidate',ARGV[3])
    return 1
    """,
    Long.class
  );
  static final DefaultRedisScript<Long> RELEASE = new DefaultRedisScript<>(
    """
    if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) end
    return 0
    """,
    Long.class
  );

  HotCache(Db db, StringRedisTemplate redis) throws Exception {
    this.db = db;
    this.redis = redis;
    var builder = new XMemcachedClientBuilder(System.getenv().getOrDefault("MEM_HOST", "127.0.0.1:51214"));
    builder.setOpTimeout(120);
    mem = builder.build();
  }

  @PreDestroy
  void close() throws Exception {
    mem.shutdown();
  }

  void count(String key) {
    counters.computeIfAbsent(key, k -> new LongAdder()).increment();
  }

  Object guard(String k) {
    return guards[Math.floorMod(k.hashCode(), guards.length)];
  }

  void evict(String key) {
    synchronized (guard(key)) {
      local.invalidate(key);
      inflight.remove(key);
    }
    count("eviction");
  }

  static String key(String type, long ref) {
    return "pb04:{" + type + ":" + ref + "}:";
  }

  void invalidate(String type, long ref, long version) {
    String k = key(type, ref);
    redis.execute(INVALIDATE, List.of(k + "gen", k + "min"), String.valueOf(version), id(), k);
    evict(k);
  }

  void changed(String type, long ref) {
    if (!Set.of("listing", "campaign", "shop", "discovery").contains(type)) throw new IllegalArgumentException();
    long v = db.num("SELECT version FROM " + type + " WHERE id=?", ref);
    db.event("catalog.changed", obj().put("type", type).put("ref", ref).put("version", v));
  }

  ObjectNode get(String type, long ref, Supplier<ObjectNode> loader) {
    String k = key(type, ref);
    if ("off".equals(System.getenv("PB_CACHE"))) {
      count("database");
      var value = loader.get();
      require(value != null, 404, "记录不存在");
      return value;
    }
    var req = RequestContextHolder.getRequestAttributes();
    String v = req == null ? null : (String) req.getAttribute(k, 0);
    if (v != null) count("request");
    else {
      v = local.getIfPresent(k);
      if (v != null) count("caffeine");
      else v = coalesce(k, loader);
      if (req != null) req.setAttribute(k, v, 0);
    }
    require(!v.equals("-"), 404, "记录不存在");
    return (ObjectNode) db.parse(v);
  }

  String coalesce(String k, Supplier<ObjectNode> loader) {
    var f = new CompletableFuture<String>();
    var other = inflight.putIfAbsent(k, f);
    if (other != null) {
      count("joined");
      try {
        return other.get(3, TimeUnit.SECONDS);
      } catch (Exception e) {
        throw new Problem(503, "重建中，请重试");
      }
    }
    try {
      String v = load(k, loader, f);
      f.complete(v);
      return v;
    } catch (RuntimeException e) {
      f.completeExceptionally(e);
      throw e;
    } finally {
      inflight.remove(k, f);
    }
  }

  private String query(Supplier<ObjectNode> loader) {
    require(permits.tryAcquire(), 503, "回源繁忙");
    try {
      count("database");
      var item = loader.get();
      return item == null ? "-" : item.toString();
    } finally {
      permits.release();
    }
  }

  String load(String k, Supplier<ObjectNode> loader, CompletableFuture<String> f) {
    var strings = redis.opsForValue();
    try {
      for (int n = 0; n < 10; n++) {
        String gen = strings.get(k + "gen");
        if (gen == null) {
          gen = id();
          if (!Boolean.TRUE.equals(strings.setIfAbsent(k + "gen", gen, Duration.ofDays(1)))) continue;
        }
        String addr = k + gen;
        String v = null;
        try {
          if (!"off".equals(System.getenv("PB_MEM"))) v = mem.get(addr);
        } catch (Exception ignored) {
          count("memError");
        }
        if (v != null) count("memcached");
        else {
          v = strings.get(addr);
          if (v != null) count("redis");
          else {
            String token = id();
            if (!Boolean.TRUE.equals(strings.setIfAbsent(k + "lock", token, Duration.ofSeconds(3)))) {
              java.util.concurrent.locks.LockSupport.parkNanos(
                ThreadLocalRandom.current().nextLong(12000000, 60000000)
              );
              continue;
            }
            try {
              v = strings.get(addr);
              if (v == null) {
                v = query(loader);
                String version = v.equals("-") ? "0" : db.parse(v).get("version").asText();
                var wrote = redis.execute(
                  WRITE,
                  List.of(k + "lock", k + "gen", k + "min", addr),
                  token,
                  gen,
                  version,
                  v,
                  v.equals("-") ? "10" : String.valueOf(300 + ThreadLocalRandom.current().nextInt(45))
                );
                if (!Long.valueOf(1).equals(wrote)) {
                  count("rejected");
                  continue;
                }
              }
            } finally {
              redis.execute(RELEASE, List.of(k + "lock"), token);
            }
          }
          try {
            if (!"off".equals(System.getenv("PB_MEM"))) mem.set(
              addr,
              v.equals("-") ? 8 : 60 + ThreadLocalRandom.current().nextInt(15),
              v
            );
          } catch (Exception ignored) {
            count("memError");
          }
        }
        synchronized (guard(k)) {
          if (!gen.equals(strings.get(k + "gen"))) continue;
          if (inflight.get(k) == f) local.put(k, v);
          return v;
        }
      }
    } catch (org.springframework.dao.DataAccessException e) {
      count("degraded");
      return query(loader);
    }
    throw new Problem(503, "热点数据更新中");
  }
}
