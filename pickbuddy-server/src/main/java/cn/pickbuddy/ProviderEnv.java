package cn.pickbuddy;

import static cn.pickbuddy.Db.*;

import java.io.IOException;
import java.nio.file.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;

@RestController
@ConditionalOnProperty(name = "PB_PROVIDER_DIR")
@RequestMapping("/api/admin/providers")
class ProviderEnv {
  private final Path file;
  private final Db db;

  ProviderEnv(Db db, @Value("${PB_PROVIDER_DIR}") String dir) {
    this.db = db;
    file = Path.of(dir, ".env");
  }

  record Document(String text, String version) {}

  static void validate(String text) {
    require(text != null && text.length() <= 32768 && !text.contains("\r") && !text.contains("\0"), 422, "文件过长或含无效字符");
    var seen = new HashSet<String>();
    int n = 0;
    for (String line : text.split("\n")) {
      n++;
      if (line.isBlank() || line.stripLeading().startsWith("#")) continue;
      String[] pair = line.split("=", 2);
      String key = pair[0];
      require(pair.length == 2 && key.matches("(?:MODEL_ID|SUMMARY_MODEL_ID|[A-Z][A-Z0-9_]{0,79}_(?:KEY|TOKEN|SECRET))")
        && !key.startsWith("PB_") && !key.startsWith("PROFILE_") && !key.startsWith("PYTHON")
        && !key.startsWith("LD_") && seen.add(key) && pair[1].equals(pair[1].strip()),
        422, "第 " + n + " 行格式错误、重复或包含非服务商变量");
    }
  }

  @GetMapping
  synchronized Document open() throws IOException {
    String text = Files.readString(file);
    db.audit(Access.uid(), "providers.read", ".env", "查看服务商配置");
    return new Document(text, hash(text));
  }

  @PutMapping
  synchronized Document save(@RequestBody Document doc) throws IOException {
    validate(doc.text());
    check(hash(Files.readString(file)).equals(doc.version()), "文件已被其他人修改，请重新加载后再编辑");
    Path temp = Files.createTempFile(file.getParent(), ".new-", ".tmp");
    try {
      Files.writeString(temp, doc.text());
      db.audit(Access.uid(), "providers.write", ".env", "提交服务商配置");
      Files.move(temp, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    } finally {
      Files.deleteIfExists(temp);
    }
    return new Document(doc.text(), hash(doc.text()));
  }
}
