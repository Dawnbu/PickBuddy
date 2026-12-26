package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.github.benmanes.caffeine.cache.*;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.crypto.argon2.Argon2PasswordEncoder;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
class Access extends OncePerRequestFilter {

  final Db db;
  final String secret;
  private final Cache<String, AtomicInteger> attempts = Caffeine.newBuilder()
    .maximumSize(10000)
    .expireAfterWrite(Duration.ofMinutes(1))
    .build();

  Access(Db db, @Value("${PB_INTERNAL}") String secret) {
    this.db = db;
    this.secret = secret;
    require(secret.length() >= 24, 500, "内部凭据过短");
  }

  static long uid() {
    Object user = SecurityContextHolder.getContext().getAuthentication().getPrincipal();
    require(user instanceof Long && (Long) user > 0, 401, "请先登录");
    return (long) user;
  }

  static boolean adminKind(String kind) {
    return "ADMIN".equals(kind) || "SUPER_ADMIN".equals(kind);
  }

  static boolean admin() {
    return SecurityContextHolder.getContext()
      .getAuthentication()
      .getAuthorities()
      .contains(new SimpleGrantedAuthority("ROLE_ADMIN"));
  }

  static String token(HttpServletRequest r) {
    if (r.getCookies() != null) for (var c : r.getCookies())
      if (c.getName().equals("pb_session")) return c.getValue();
    return "";
  }

  private void login(long uid, String role) {
    var auth = new UsernamePasswordAuthenticationToken(
      uid,
      null,
      role.equals("SUPER_ADMIN")
        ? List.of(new SimpleGrantedAuthority("ROLE_SUPER_ADMIN"), new SimpleGrantedAuthority("ROLE_ADMIN"))
        : List.of(new SimpleGrantedAuthority("ROLE_" + role))
    );
    SecurityContextHolder.getContext().setAuthentication(auth);
  }

  @Override
  protected void doFilterInternal(HttpServletRequest r, HttpServletResponse s, FilterChain chain)
    throws IOException, ServletException
  {
    String path = r.getRequestURI(),
      origin = r.getHeader("Origin");
    s.setHeader("X-Trace-Id", id());
    if (path.startsWith("/internal/")) {
      String supplied = r.getHeader("X-PB-Service");
      if (
        supplied == null ||
        !MessageDigest.isEqual(
          secret.getBytes(StandardCharsets.UTF_8),
          supplied.getBytes(StandardCharsets.UTF_8)
        )
      ) {
        s.sendError(403);
        return;
      }
      login(-1, "SERVICE");
    } else {
      if (!r.getMethod().equals("GET") && !r.getMethod().equals("HEAD")) {
        String base = r.getScheme() + "://" + r.getHeader("Host");
        if ((origin != null && !base.equals(origin)) || !"1".equals(r.getHeader("X-PB-Request"))) {
          s.sendError(403);
          return;
        }
        if (
          path.startsWith("/api/auth/") &&
          attempts.get(r.getRemoteAddr(), k -> new AtomicInteger()).incrementAndGet() > 35
        ) {
          s.sendError(429);
          return;
        }
      }
      if (path.startsWith("/api/live/") || path.startsWith("/api/me/sources")) {
        s.setStatus(410);
        s.setContentType("application/json");
        s.getWriter().write("{\"code\":\"SOURCE_RETIRED\"}");
        return;
      }
      String t = token(r);
      if (!t.isEmpty()) {
        var u = db.find(
          "SELECT a.id,a.kind FROM login_token t JOIN account a ON a.id=t.uid WHERE digest=? AND expires>NOW() AND a.enabled=1",
          hash(t)
        );
        if (u != null) login(u.get("id").asLong(), u.get("kind").asText());
      }
    }
    chain.doFilter(r, s);
  }
}

@RestController
class Accounts {

  final Db db;
  final Argon2PasswordEncoder passwords;

  Accounts(Db db, Argon2PasswordEncoder passwords) {
    this.db = db;
    this.passwords = passwords;
  }

  @GetMapping("/api/health")
  Object health() {
    return Map.of("service", "pickbuddy", "version", "5.1", "db", db.num("SELECT 1"));
  }

  @GetMapping("/api/shopping-mode")
  Object mode() {
    return Map.of("local_sources", !DecisionCredits.ONLINE, "source_mode", DecisionCredits.ONLINE ? "discovery" : "marketplace");
  }

  @GetMapping("/api/me")
  Object me() {
    if (
      !(SecurityContextHolder.getContext().getAuthentication().getPrincipal() instanceof Long)
    ) return Map.of("guest", true, "online", DecisionCredits.ONLINE);
    long uid = Access.uid();
    var user = db.one("SELECT id,username,nickname,kind,consent,sample FROM account WHERE id=?", uid);
    user.put("online", DecisionCredits.ONLINE);
    user.put("unread", db.num("SELECT count(*) FROM notice WHERE uid=? AND seen=0", uid));
    return user;
  }

  @PostMapping({ "/api/auth/register", "/api/auth/login", "/api/auth/admin-login" })
  Object enter(@RequestBody JsonNode b, HttpServletRequest r, HttpServletResponse s) {
    String name = str(b, "username", 60).toLowerCase(Locale.ROOT),
      password = str(b, "password", 128);
    require(
      name.matches("[a-z0-9_.-]{3,60}") && password.length() >= 8,
      422,
      "用户名至少 3 位，密码至少 8 位"
    );
    boolean register = r.getRequestURI().endsWith("register");
    long uid;
    String recovery = id();
    if (register) uid = db.insert(
      "INSERT INTO account(username,nickname,password_hash,recovery,consent) VALUES(?,?,?,?,?)",
      name,
      str(b, "nickname", 40),
      passwords.encode(password),
      hash(recovery),
      b.path("consent").asBoolean()
    );
    else {
      var u = db.find("SELECT id,kind,password_hash FROM account WHERE username=? AND enabled=1", name);
      require(
        u != null && passwords.matches(password, u.get("password_hash").asText()),
        401,
        "用户名或密码错误"
      );
      if (r.getRequestURI().equals("/api/auth/admin-login")) {
        require(Access.adminKind(u.path("kind").asText()), 403, "此账号无后台访问权限");
      }
      uid = u.path("id").asLong();
    }
    String t = id() + id();
    db.exec("INSERT INTO login_token VALUES(?,?,NOW()+INTERVAL 7 DAY)", hash(t), uid);
    s.addHeader(
      "Set-Cookie",
      ResponseCookie.from("pb_session", t)
        .httpOnly(true)
        .secure(r.isSecure())
        .path("/")
        .sameSite("Strict")
        .maxAge(Duration.ofDays(7))
        .build()
        .toString()
    );
    var response = obj().put("id", uid);
    if (register) response.put("recovery", recovery);
    return response;
  }

  @PostMapping("/api/auth/logout")
  void logout(HttpServletRequest r, HttpServletResponse s) {
    db.exec("DELETE FROM login_token WHERE digest=?", hash(Access.token(r)));
    s.addHeader("Set-Cookie", "pb_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0");
  }

  @PostMapping({ "/api/auth/recover", "/api/auth/password" })
  Object reset(@RequestBody JsonNode b, HttpServletRequest r) {
    String pw = str(b, "newPassword", 128),
      code = id();
    require(pw.length() >= 8, 422, "密码至少 8 位");
    return db.atomic(() -> {
      var u = r.getRequestURI().endsWith("recover")
        ? db.find(
            "SELECT id FROM account WHERE username=? AND recovery=? FOR UPDATE",
            str(b, "username", 60),
            hash(str(b, "recovery", 64))
          )
        : db.find("SELECT id,password_hash FROM account WHERE id=? FOR UPDATE", Access.uid());
      require(
        u != null &&
          (!u.has("password_hash") ||
            passwords.matches(str(b, "password", 128), u.get("password_hash").asText())),
        403,
        "凭证无效"
      );
      long uid = u.get("id").asLong();
      db.exec(
        "UPDATE account SET password_hash=?,recovery=? WHERE id=?",
        passwords.encode(pw),
        hash(code),
        uid
      );
      db.exec("DELETE FROM login_token WHERE uid=?", uid);
      return Map.of("recovery", code);
    });
  }

  @PatchMapping("/api/me")
  Object edit(@RequestBody JsonNode b) {
    db.exec("UPDATE account SET nickname=? WHERE id=?", str(b, "nickname", 40), Access.uid());
    return me();
  }

  @PutMapping("/api/me/consent")
  Object consent(@RequestBody JsonNode b) {
    long uid = Access.uid();
    boolean enabled = b.path("accepted").asBoolean();
    return db.atomic(() -> {
      db.exec("UPDATE account SET consent=? WHERE id=?", enabled, uid);
      if (!enabled) {
        db.exec(
          "UPDATE chat_run SET state='Cancelled' WHERE uid=? AND state IN ('Pending','Running','WaitingUser')",
          uid
        );
        db.event("ai.revoke", obj().put("uid", uid));
      }
      return me();
    });
  }
}
