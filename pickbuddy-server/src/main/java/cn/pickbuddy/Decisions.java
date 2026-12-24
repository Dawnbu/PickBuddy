package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.time.LocalDate;
import java.util.*;
import org.springframework.web.bind.annotation.*;

@RestController
class Decisions {
  final Db db;
  final Chats chats;

  Decisions(Db db, Chats chats) {
    this.db = db;
    this.chats = chats;
  }

  @GetMapping("/api/personal")
  Object records() {
    var rows = db.list("""
      SELECT p.*,r.sid FROM personal p LEFT JOIN chat_run r ON r.id=p.rid AND r.uid=p.uid
      WHERE p.uid=? ORDER BY p.id DESC""",uid());
    Set<String> latest = new HashSet<>();
    for (var row : rows) {
      String kind = row.path("kind").asText();
      if (kind.equals("选购方案") && row.hasNonNull("rid")) {
        var run = db.one("SELECT question,answer FROM chat_run WHERE uid=? AND id=?",uid(),row.get("rid").asText());
        chats.redact(run);
        row.set("snapshot", run);
      }
      if (kind.equals("决定") && row.hasNonNull("sid")) row.put("current", latest.add(row.get("sid").asText()));
    }
    return rows;
  }

  @PostMapping("/api/personal")
  Object note(@RequestBody JsonNode b) {
    String kind = str(b, "kind", 25);
    long user=uid();
    if (kind.equals("remove")) return db.exec("DELETE FROM personal WHERE id=? AND uid=?",b.path("id").asLong(),user);
    return db.atomic(() -> {
      String rid=b.path("rid").asText(null);
      ObjectNode run=null;
      if(rid!=null){
        run=db.one("SELECT * FROM chat_run WHERE id=? AND uid=? AND state='Completed' FOR UPDATE",rid,user);
        chats.redact(run);
      }
      if(kind.equals("评价") || kind.equals("选购方案")){
        require(run!=null,422,"请选择已完成的回答");
        String text=kind.equals("评价") ? b.path("body").asText() : run.path("question").asText();
        if(kind.equals("评价")) require(Set.of("有帮助","无帮助","撤销").contains(text),422,"请选择评价");
        db.exec("DELETE FROM personal WHERE uid=? AND rid=? AND kind=?",user,rid,kind);
        if(kind.equals("评价")&&text.equals("无帮助"))db.event("job.feedback",obj().put("uid",user).put("rid",rid).put("kind","rating"));
        if(text.equals("撤销") && kind.equals("评价")) return Map.of("removed",true);
        return Map.of("id",db.insert("INSERT INTO personal(uid,rid,kind,body) VALUES(?,?,?,?)",user,rid,kind,text));
      }
      if(kind.equals("物品") || kind.equals("私人笔记")){
        String name=str(b,"body",500);
        Integer amount=b.hasNonNull("amount") ? integer(b,"amount",0,1000000000) : null;
        String date=b.path("purchased").asText("");
        if(!date.isEmpty()) {
          try { require(!LocalDate.parse(date).isAfter(LocalDate.now()),422,"购买日期不能在未来"); }
          catch(java.time.format.DateTimeParseException e){throw new Problem(422,"日期格式无效");}
        }
        String notes=b.path("note").asText("");
        require(notes.length()<=4000,422,"笔记过长");
        if(b.hasNonNull("id")){
          check(db.exec("""
            UPDATE personal SET body=?,amount=?,purchased=?,note=?,version=version+1
            WHERE uid=? AND kind=? AND id=? AND version=?""",name,amount,date.isEmpty()?null:date,notes,user,kind,
            b.path("id").asLong(),b.path("version").asLong())==1,"记录已变更");
          return Map.of("saved",true);
        }
        long item=db.insert("INSERT INTO personal(uid,rid,kind,body,amount,purchased,note) VALUES(?,?,?,?,?,?,?)",
          user,rid,kind,name,amount,date.isEmpty()?null:date,notes);
        if(kind.equals("物品") && run!=null && b.path("link").asBoolean())
          db.insert("INSERT INTO personal(uid,rid,kind,body,decision) VALUES(?,?,'决定',?,'已购买')",user,rid,name);
        return Map.of("id",item);
      }
      require(kind.equals("决定"),422,"未知记录类型");
      String choice=b.path("decision").asText(null);
      if(choice!=null) require(Set.of("已购买","继续使用","暂缓","放弃","无需购买").contains(choice),422,"决定无效");
      String reason=str(b,"body",4000);
      if("暂缓".equals(choice)) reason+=" · 等待"+str(b,"condition",300);
      return Map.of("id",db.insert("INSERT INTO personal(uid,rid,kind,body,decision) VALUES(?,?,'决定',?,?)",user,rid,reason,choice));
    });
  }
}
