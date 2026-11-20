"""Staff access control, correction review, privacy requests and local delivery."""

import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field
from sqlalchemy import text

from buddy.admin import auth
from buddy.agent.harness import diagnostics
from buddy.chat import runs
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.user.accounts import User

router = APIRouter(prefix=auth.PREFIX, dependencies=[Depends(auth.current)])
inbox = APIRouter(prefix="/api/me/tickets")


def check(ok):
    if not ok:
        raise HTTPException(409, "状态或权限已变化，请刷新后重试")


def required(value):
    if not value.strip():
        raise HTTPException(422, "请填写完整的处理说明")
    return value.strip()


def audit(
    c, actor, action, target, code=200, reason="", scope="", before=None, after=None
):
    c.execute(
        text("""INSERT INTO audit_log(actor,action,target,code,reason,scope,prior,afterward)
    VALUES(:actor,:action,:target,:code,:reason,:scope,CAST(:prior AS jsonb),CAST(:afterward AS jsonb))"""),
        {
            "actor": actor,
            "action": action,
            "target": diagnostics.clean_identifier(target),
            "code": code,
            "reason": diagnostics.clean(reason),
            "scope": diagnostics.clean(scope),
            "prior": json.dumps(before or {}),
            "afterward": json.dumps(after or {}),
        },
    )


def log_access(request: Request, code):
    route = request.scope.get("route")
    action = request.method + " " + getattr(route, "path", "/api/admin")
    target = next(
        (
            v
            for v in request.path_params.values()
            if re.fullmatch("[a-zA-Z0-9_-]{1,64}", v)
        ),
        "",
    )
    if action.endswith("/content"):
        field = request.query_params.get("section")
        if field in {"conversation", "tool", "error"}:
            action += " " + field
        seq = request.query_params.get("seq", "")
        if re.fullmatch("[0-9]{1,9}", seq):
            target += "#" + seq
    with db.engine.begin() as c:
        audit(c, getattr(request.state, "actor", "anonymous"), action, target, code)


@router.get("/audit", dependencies=[Depends(auth.owner)])
def logs(
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    mode: Literal["", "changes", "denied"] = "",
):
    where = """ FROM audit_log WHERE (:q='' OR strpos(lower(actor||' '||action||' '||target),lower(:q))>0)
    AND (:mode='' OR (:mode='changes' AND prior<>afterward) OR (:mode='denied' AND code>=400))"""
    params = {"q": q.strip(), "mode": mode}
    with db.engine.connect() as c:
        total = c.scalar(text("SELECT count(*)" + where), params)
        items = (
            c.execute(
                text("SELECT *" + where + " ORDER BY id DESC LIMIT 30 OFFSET :offset"),
                {**params, "offset": (page - 1) * 30},
            )
            .mappings()
            .all()
        )
    return {"items": items, "total": total, "page": page, "page_size": 30}


class Change(Body):
    version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)


class Status(Change):
    enabled: bool


class Member(Status):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: str | None = Field(default=None, min_length=15, max_length=128)
    role: Literal["viewer", "operator", "reviewer", "publisher"]
    sensitive: bool


@router.get("/staff", dependencies=[Depends(auth.owner)])
def staff():
    return db.query(
        "SELECT username,role,sensitive,enabled,version FROM staff ORDER BY username"
    )


@router.post("/staff")
def member(body: Member, session: auth.Owner):
    name = body.username.lower()
    check(name != session["username"].lower())
    reason = required(body.reason)
    data = {
        "username": name,
        "role": body.role,
        "sensitive": body.sensitive,
        "enabled": body.enabled,
        "version": body.version + 1,
    }
    if body.password is not None:
        required(body.password)
    hashed = auth.hasher.hash(body.password) if body.password else None
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        old = (
            c.execute(
                text(
                    "SELECT username,role,sensitive,enabled,version FROM staff WHERE username=:username FOR UPDATE"
                ),
                data,
            )
            .mappings()
            .first()
        )
        if old:
            check(old.version == body.version)
            c.execute(
                text("""UPDATE staff SET role=:role,sensitive=:sensitive,enabled=:enabled,version=:version,
                password_hash=coalesce(:password,password_hash) WHERE username=:username"""),
                dict(data, password=hashed),
            )
        else:
            check(body.version == 0 and hashed is not None)
            check(
                c.execute(
                    text("""INSERT INTO staff(username,password_hash,role,sensitive,enabled)
               VALUES(:username,:password,:role,:sensitive,:enabled) ON CONFLICT DO NOTHING"""),
                    dict(data, password=hashed),
                ).rowcount
            )
        audit(
            c,
            session["username"],
            "staff",
            name,
            reason=reason,
            scope="后台账号及登录会话" + (" · 重置密码" if old and hashed else ""),
            before=dict(old or {}),
            after=data,
        )
    return data


def stop_research(c, uid, reason):
    ids = list(
        c.scalars(
            text("""SELECT s.current_run FROM sessions s JOIN runs r ON s.current_run=r.id
        WHERE s.owner_id=:uid AND r.state NOT IN ('Cancelled','Completed','Failed') ORDER BY s.id FOR UPDATE OF s"""),
            {"uid": uid},
        )
    )
    for rid in ids:
        _, r = runs.lock_run(c, rid, uid)
        if r["state"] not in db.TERMINAL:
            runs.terminate(c, r, "Cancelled", reason)
    return ids


def set_status(uid, body, session):
    reason = required(body.reason)
    cancelled = []
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        u = db.row(
            c,
            "SELECT status_version,enabled FROM users WHERE id=:id FOR UPDATE",
            id=uid,
        )
        check(u.status_version == body.version and u.enabled != body.enabled)
        c.execute(
            text(
                "UPDATE users SET enabled=:enabled,status_version=status_version+1 WHERE id=:id"
            ),
            {"id": uid, "enabled": body.enabled},
        )
        if not body.enabled:
            c.execute(
                text(
                    "UPDATE user_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"
                ),
                {"id": uid},
            )
            c.execute(
                text(
                    "UPDATE memory_jobs SET status='discarded' WHERE owner_id=:u AND status IN ('running','pending')"
                ),
                {"u": uid},
            )
            cancelled = stop_research(c, uid, "账号已停用")
        audit(
            c,
            session["username"],
            "status",
            uid,
            reason=reason,
            scope=f"普通账号，停止 {len(cancelled)} 次研究",
            before={"enabled": u.enabled},
            after={"enabled": body.enabled},
        )
    return cancelled


def state(t):
    return {k: t[k] for k in ("status", "assignee", "version")}


def transition(c, t, actor, action, reason, status, assignee=None, draft="", scope=""):
    version = t.version + 1
    c.execute(
        text("""UPDATE tickets SET version=:version,status=:status,assignee=:assignee,draft=:draft,scope=:scope,updated_at=now()
        WHERE id=:id"""),
        {
            "version": version,
            "status": status,
            "assignee": assignee,
            "draft": draft,
            "scope": scope,
            "id": t.id,
        },
    )
    c.execute(
        text("""INSERT INTO ticket_history(ticket_id,version,actor,action,reason,scope,answer)
       VALUES(:id,:version,:actor,:action,:reason,:scope,:draft)"""),
        {
            "id": t.id,
            "version": version,
            "actor": actor,
            "action": action,
            "reason": reason,
            "scope": scope,
            "draft": draft,
        },
    )
    after = {"version": version, "status": status, "assignee": assignee}
    audit(
        c,
        actor,
        action,
        t.id,
        reason=reason if actor != "用户" else "本人操作",
        scope=scope or t.topic,
        before=state(t),
        after=after,
    )
    if action == "publish":
        c.execute(
            text("INSERT INTO notices(ticket_id,version,body) VALUES(:id,:v,:body)"),
            {"id": t.id, "v": version, "body": draft},
        )
    if action in ("rollback", "amend", "appeal"):
        c.execute(
            text(
                "UPDATE notices SET withdrawn=true WHERE ticket_id=:id AND NOT withdrawn"
            ),
            {"id": t.id},
        )
        if action == "rollback":
            c.execute(
                text(
                    "INSERT INTO notices(ticket_id,version,body,withdrawn) VALUES(:id,:v,:body,true)"
                ),
                {"id": t.id, "v": version, "body": "原答复已撤回，正在重新处理。"},
            )
    return after


def correction(c, uid, fid, created):
    if created:
        c.execute(
            text(
                """INSERT INTO tickets(id,owner_id,correction_id,topic) VALUES(:id,:uid,:id,'correction')"""
            ),
            {"id": fid, "uid": uid},
        )
    else:
        t = db.row(c, "SELECT * FROM tickets WHERE id=:id FOR UPDATE", id=fid)
        transition(c, t, "用户", "amend", "用户更正了反馈", "open")


@router.get("/tickets")
def tickets(
    session: auth.Admin,
    status: Literal["", "open", "working", "review", "approved", "published"] = "",
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
):
    where = """ FROM tickets t LEFT JOIN corrections f ON f.id=t.correction_id WHERE (:s='' OR t.status=:s)
      AND (:q='' OR strpos(lower(t.id||' '||t.owner_id||' '||coalesce(t.assignee,'')),lower(:q))>0)"""
    params = {"s": status, "q": q.strip()}
    with db.engine.connect() as c:
        total = c.scalar(text("SELECT count(*)" + where), params)
        items = (
            c.execute(
                text(
                    "SELECT t.id,t.topic,t.status,t.assignee,t.updated_at,f.category"
                    + where
                    + " ORDER BY t.updated_at DESC,t.id LIMIT 20 OFFSET :offset"
                ),
                dict(params, offset=(page - 1) * 20),
            )
            .mappings()
            .all()
        )
    return {"items": items, "total": total, "page": page, "page_size": 20}


@router.get("/tickets/{tid}", dependencies=[Depends(auth.sensitive)])
def ticket(tid: str):
    with db.engine.connect() as c:
        row = db.row(
            c,
            """SELECT t.id,t.topic,t.owner_id,t.correction_id,t.status,t.version,t.assignee,t.draft,t.scope,
          coalesce(f.detail,t.description) AS detail,f.category FROM tickets t LEFT JOIN corrections f ON f.id=t.correction_id WHERE t.id=:id""",
            id=tid,
        )
        history = (
            c.execute(
                text(
                    "SELECT * FROM ticket_history WHERE ticket_id=:id ORDER BY version DESC"
                ),
                {"id": tid},
            )
            .mappings()
            .all()
        )
        operators = list(
            c.scalars(
                text(
                    "SELECT username FROM staff WHERE role='operator' AND enabled AND sensitive ORDER BY username"
                )
            )
        )
    return diagnostics.clean(
        {
            **row,
            "history": [dict(h) for h in history],
            "operators": [auth.settings()[0], *operators],
        }
    )


class Operation(Change):
    action: Literal["assign", "submit", "approve", "return", "publish", "rollback"]
    assignee: str = Field("", max_length=128)
    answer: str = Field("", max_length=1500)
    scope: str = Field("", max_length=300)


@router.post("/tickets/{tid}")
def process(tid: str, body: Operation, session: auth.Admin):
    action = body.action
    role = {
        "assign": "operator",
        "submit": "operator",
        "approve": "reviewer",
        "return": "reviewer",
        "publish": "publisher",
        "rollback": "publisher",
    }[action]
    auth.require(session, role, sensitive=True)
    actor = session["username"]
    reason = required(body.reason)
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        t = db.row(c, "SELECT * FROM tickets WHERE id=:id FOR UPDATE", id=tid)
        check(t.version == body.version)
        if action == "assign":
            check(t.status in {"open", "working"})
            who = required(body.assignee)
            check(
                who == auth.settings()[0]
                or c.scalar(
                    text(
                        "SELECT enabled AND sensitive AND role='operator' FROM staff WHERE username=:name FOR SHARE"
                    ),
                    {"name": who},
                )
            )
            return transition(c, t, actor, action, reason, "working", who)
        if action == "submit":
            check(t.status == "working" and actor == t.assignee)
            return transition(
                c,
                t,
                actor,
                action,
                reason,
                "review",
                actor,
                diagnostics.clean(required(body.answer)),
                required(body.scope),
            )
        if action in {"approve", "return"}:
            check(t.status == "review")
            if actor == t.assignee:
                raise HTTPException(403, "处理人不能复核自己的答复")
        elif action == "publish":
            check(t.status == "approved")
        else:
            check(t.status == "published")
        status = {
            "approve": "approved",
            "return": "working",
            "publish": "published",
            "rollback": "open",
        }[action]
        return transition(
            c,
            t,
            actor,
            action,
            reason,
            status,
            None if status == "open" else t.assignee,
            "" if status == "open" else t.draft,
            t.scope,
        )


@inbox.get("")
def mine(uid: User):
    return db.query(
        """SELECT t.id,t.topic,t.version,t.updated_at,f.category,t.status,coalesce(f.detail,t.description) AS detail,
      coalesce((SELECT jsonb_agg(jsonb_build_object('version',version,'body',body,'withdrawn',withdrawn,'seen',seen,'created_at',created_at) ORDER BY version DESC)
      FROM notices WHERE ticket_id=t.id),'[]'::jsonb) AS notices
      FROM tickets t LEFT JOIN corrections f ON t.correction_id=f.id WHERE t.owner_id=:uid ORDER BY t.updated_at DESC""",
        uid=uid,
    )


class Privacy(Body):
    topic: Literal["access", "amendment", "erasure"]
    detail: str = Field(min_length=1, max_length=1000)
    request_id: str = Field(min_length=1, max_length=100)


@inbox.post("")
def request_privacy(body: Privacy, uid: User):
    details = {
        "id": db.uid(),
        "uid": uid,
        "topic": body.topic,
        "detail": required(body.detail),
        "key": body.request_id,
    }
    with db.engine.begin() as c:
        c.execute(
            text("""INSERT INTO tickets(id,owner_id,topic,description,request_id)
         VALUES(:id,:uid,:topic,:detail,:key) ON CONFLICT(owner_id,request_id) DO NOTHING"""),
            details,
        )
        t = db.row(
            c,
            "SELECT * FROM tickets WHERE owner_id=:uid AND request_id=:key",
            **details,
        )
        check(t.topic == body.topic and t.description == details["detail"])
        return {"id": t.id}


class ResponseAction(Body):
    version: int
    action: Literal["seen", "appeal", "withdraw"]
    reason: str = Field("", max_length=1000)


@inbox.post("/{tid}")
def respond(tid: str, body: ResponseAction, uid: User):
    with db.engine.begin() as c:
        t = db.row(
            c,
            "SELECT * FROM tickets WHERE id=:id AND owner_id=:uid FOR UPDATE",
            id=tid,
            uid=uid,
        )
        check(t.version == body.version)
        if body.action == "seen":
            c.execute(
                text("UPDATE notices SET seen=true WHERE ticket_id=:id"), {"id": tid}
            )
        elif body.action == "withdraw":
            check(not t.correction_id)
            c.execute(text("DELETE FROM tickets WHERE id=:id"), {"id": tid})
            audit(
                c,
                "用户",
                "withdraw",
                tid,
                reason="本人撤回",
                scope=t.topic,
                before=state(t),
            )
        else:
            check(t.status == "published")
            return transition(c, t, "用户", "appeal", required(body.reason), "open")
    return {"ok": True}
