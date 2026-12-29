package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.nio.file.*;
import java.util.List;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.stereotype.Component;

@Component
@DependsOnDatabaseInitialization
class AdminBootstrap {

  AdminBootstrap(Db db, @Value("${PB_ADMINS:}") String file) throws Exception {
    if (file.isBlank() || db.num("SELECT COUNT(*) FROM audit WHERE action='admin.bootstrap'") > 0) return;
    JsonNode accounts = db.json.readTree(Files.readString(Path.of(file)));
    db.atomic(() -> {
      for (String role : List.of("SUPER_ADMIN", "ADMIN")) {
        var entry = accounts.path(role);
        String user = str(entry, "username", 60);
        String encoded = str(entry, "passwordHash", 240);
        require(user.matches("[a-z0-9_.-]{3,60}") && encoded.startsWith("$argon2id$"), 500, "管理员配置无效");
        require(db.num("SELECT COUNT(*) FROM account WHERE username=?", user) == 0, 409, "初始化账号已存在，拒绝覆盖");
        long uid = db.insert(
          "INSERT INTO account(username,nickname,password_hash,kind,consent) VALUES(?,?,?,?,0)",
          user, role.equals("ADMIN") ? "管理员" : "超级管理员", encoded, role
        );
        db.audit(uid, "admin.bootstrap", uid, role);
      }
      return null;
    });
  }
}
