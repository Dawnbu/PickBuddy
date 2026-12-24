package cn.pickbuddy;

import static cn.pickbuddy.Access.uid;
import static cn.pickbuddy.Db.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import org.springframework.web.bind.annotation.*;

@RestController
class Tickets {
  final Db db;

  Tickets(Db db) { this.db = db; }

  @GetMapping("/api/me/tickets")
  Object mine() {
    return db.list("SELECT id,kind,ref,detail,state,answer,appeal,version FROM ticket WHERE uid=? ORDER BY id DESC", uid());
  }

  @PostMapping("/api/me/tickets")
  Object submit(@RequestBody JsonNode b) {
    return db.atomic(() -> {
      String rid=b.path("rid").asText(null);
      if(rid!=null) db.one("SELECT id FROM chat_run WHERE id=? AND uid=? AND state='Completed' FOR UPDATE",rid,uid());
      if(rid!=null)db.event("job.feedback",obj().put("uid",uid()).put("rid",rid).put("kind","correction"));
      String ref=b.path("ref").asText("");
      require(ref.length()<=80,422,"关联编号过长");
      return Map.of("id",db.insert("INSERT INTO ticket(uid,kind,ref,detail,rid) VALUES(?,?,?,?,?)",
        uid(),str(b,"kind",30),ref,str(b,"detail",2000),rid));
    });
  }

  @PostMapping("/api/me/tickets/{id}")
  void change(@PathVariable long id,@RequestBody JsonNode b){
    db.atomic(()->{
      var t=db.one("SELECT * FROM ticket WHERE uid=? AND id=? FOR UPDATE",uid(),id);
      check(t.get("version").asLong()==b.path("version").asLong(),"STALE_VERSION");
      String action=str(b,"action",20);
      switch(action){
        case "withdraw" -> db.exec("DELETE FROM ticket WHERE id=?",id);
        case "edit" -> {
          db.exec("DELETE FROM ticket_revision WHERE ticket_id=?",id);
          db.exec("""
            UPDATE ticket SET detail=?,version=version+1,state='OPEN',answer=NULL,draft=NULL,appeal=NULL,
              handler=NULL,reviewer=NULL,publisher=NULL WHERE id=?""",str(b,"detail",2000),id);
        }
        case "appeal" -> {
          check(t.get("state").asText().equals("ANSWERED"),"尚未发布答复");
          db.exec("UPDATE ticket SET appeal=?,state='OPEN',version=version+1,handler=NULL,reviewer=NULL,draft=NULL WHERE id=?",
                  str(b,"detail",2000),id);
        }
        default -> throw new Problem(422,"操作无效");
      }
      if(!action.equals("appeal"))db.exec("DELETE FROM notice WHERE uid=? AND ref=?",uid(),"ticket:"+id);
      return null;
    });
  }

  @PostMapping("/api/admin/users/{id}/role")
  void grant(@PathVariable long id,@RequestBody JsonNode b) {
    String role=str(b,"role",20);
    require(Set.of("USER","SUPPORT","REVIEWER","PUBLISHER","AUDITOR").contains(role),422,"角色无效");
    db.atomic(()->{
      check(db.exec("UPDATE account SET kind=? WHERE id=? AND kind<>'ADMIN' AND enabled=1",role,id)==1,"不能调整此账号");
      db.exec("DELETE FROM login_token WHERE uid=?",id);
      db.audit(uid(),"staff.role",id,role);
      return null;
    });
  }

  @GetMapping("/api/admin/tickets")
  Object list(){
    var role=db.one("SELECT kind FROM account WHERE id=?",uid()).get("kind").asText();
    if(role.equals("AUDITOR"))return db.list("SELECT id,kind,state,version FROM ticket ORDER BY id DESC LIMIT 100");
    var rows=db.list("SELECT * FROM ticket ORDER BY id DESC LIMIT 100");
    for(var row:rows){
      row.set("changes",db.json.valueToTree(db.list("SELECT version,actor,action,response,created_at FROM ticket_revision WHERE ticket_id=? ORDER BY version",row.get("id").asLong())));
      if(row.hasNonNull("rid")){
        var run=db.find("SELECT answer FROM chat_run WHERE id=? AND uid=?",row.get("rid").asText(),row.get("uid").asLong());
        if(run!=null)row.set("quotes",run.at("/answer/products"));
      }
    }
    return rows;
  }

  @PostMapping("/api/admin/tickets/{id}")
  void process(@PathVariable long id,@RequestBody JsonNode b){
    db.atomic(()->{
      long actor=uid();
      var t=db.one("SELECT * FROM ticket WHERE id=? AND uid<>? FOR UPDATE",id,actor);
      String role=db.one("SELECT kind FROM account WHERE id=? AND enabled=1 FOR UPDATE",actor).get("kind").asText();
      String action=str(b,"action",20), state=t.get("state").asText();
      long version=t.get("version").asLong(), owner=t.get("uid").asLong();
      check(version==b.path("version").asLong(),"STALE_VERSION");
      String needed=switch(action){
        case "claim","draft" -> "SUPPORT";
        case "approve","reject" -> "REVIEWER";
        case "publish","retract" -> "PUBLISHER";
        case "assign" -> "ADMIN";
        default -> throw new Problem(422,"操作无效");
      };
      require(role.equals("ADMIN")||role.equals(needed),403,"权限不足");
      String response=null;
      switch(action){
        case "claim","assign" -> {
          check(state.equals("OPEN")||action.equals("assign")&&state.equals("ASSIGNED"),"不可分派");
          long handler=action.equals("assign")?b.path("handler").asLong():actor;
          check(handler!=owner && db.num("SELECT COUNT(*) FROM account WHERE id=? AND enabled=1 AND kind IN ('ADMIN','SUPPORT')",handler)==1,"受理人无效");
          db.exec("UPDATE ticket SET handler=?,state='ASSIGNED' WHERE id=?",handler,id);
        }
        case "draft" -> {
          check(state.equals("ASSIGNED") && t.path("handler").asLong()==actor,"请先认领");
          response=str(b,"answer",1000)+"\n原因："+str(b,"reason",500)+"\n影响范围："+str(b,"impact",300);
          db.exec("UPDATE ticket SET draft=?,state='REVIEW' WHERE id=?",response,id);
        }
        case "approve","reject" -> {
          check(state.equals("REVIEW") && t.path("handler").asLong()!=actor,"需要另一人复核");
          if(action.equals("reject"))response=str(b,"reason",500);
          db.exec("UPDATE ticket SET reviewer=?,state=? WHERE id=?",actor,action.equals("approve")?"APPROVED":"ASSIGNED",id);
        }
        case "publish" -> {
          check(state.equals("APPROVED"),"尚未复核");
          response=t.get("draft").asText();
          db.exec("UPDATE ticket SET answer=draft,publisher=?,state='ANSWERED' WHERE id=?",actor,id);
          db.exec("INSERT INTO notice(uid,body,ref) VALUES(?,?,?)",owner,"工单 #"+id+" 已答复，请前往反馈与工单查看。","ticket:"+id);
        }
        case "retract" -> {
          check(state.equals("ANSWERED")&&t.path("publisher").asLong()==actor,"仅发布人可撤回");
          response=str(b,"reason",500);
          db.exec("UPDATE ticket SET state='OPEN',answer=NULL,handler=NULL,draft=NULL,reviewer=NULL,publisher=NULL WHERE id=?",id);
          db.exec("DELETE FROM notice WHERE uid=? AND ref=?",owner,"ticket:"+id);
        }
      }
      db.exec("UPDATE ticket SET version=version+1 WHERE id=?",id);
      db.exec("INSERT INTO ticket_revision(ticket_id,version,actor,action,response) VALUES(?,?,?,?,?)",id,version,actor,action,response);
      db.audit(actor,"ticket."+action,id,action);
      return null;
    });
  }
}
