"""Account-scoped records. All reply links resolve against frozen message views."""

import hashlib
import json
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import text

from buddy.admin import operations
from buddy.chat import runs
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.evaluation.bad_cases import feedback
from buddy.shopping.decision import has_condition
from buddy.user.accounts import User

router = APIRouter(prefix="/api/personal")
ID = Annotated[str, Field(min_length=1, max_length=100)]
Outcome = Literal["bought", "keep", "defer", "abandon", "unneeded"]


class Command(Body):
    version: int = Field(ge=0)
    request_id: ID


class Linked(Command):
    message_id: ID


class Favorite(Linked):
    kind: Literal["favorite"]
    category: Literal["product", "review"]
    target: ID


class Plan(Linked):
    kind: Literal["plan"]


class Decision(Linked):
    kind: Literal["decision"]
    outcome: Outcome
    reason: str = Field(default="", max_length=500)


class Rating(Linked):
    kind: Literal["rating"]
    helpful: bool | None


class Correction(Linked):
    kind: Literal["correction"]
    category: Literal["price", "spec", "review", "reason"]
    target: str = Field(default="", max_length=100)
    detail: str = Field(min_length=1, max_length=1000)
    id: ID | None = None


class Purchase(Command):
    kind: Literal["purchase"]
    id: ID | None = None
    message_id: ID | None = None
    spec: ID | None = None
    record_decision: bool = False
    name: str = Field(min_length=1, max_length=100)
    paid_cents: int | None = Field(None, ge=0, le=99999999999)
    purchased_on: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    private_note: str = Field(default="", max_length=3000)


class Remove(Command):
    kind: Literal["remove"]
    resource: Literal["favorite", "purchase", "plan", "decisions", "correction"]
    id: ID


Mutation = Annotated[
    Favorite | Plan | Decision | Rating | Correction | Purchase | Remove,
    Field(discriminator="kind"),
]


def require(valid):
    if not valid:
        raise HTTPException(422, "请核对记录内容和来源")


def source(c, uid, mid):
    return db.row(
        c,
        """SELECT m.id,m.sid,m.view_json AS view,m.evidence_ids,r.snapshot->'evidence' AS evidence
        FROM messages m JOIN sessions s ON s.id=m.sid JOIN runs r ON r.id=m.rid
        WHERE m.id=:mid AND s.owner_id=:uid AND m.view_json->>'status' IN ('Completed','WaitingUser')
        FOR UPDATE OF s""",
        mid=mid,
        uid=uid,
    )


def card(msg, spec):
    data = next((p for p in msg.view["cards"] if p["spec"] == spec), None)
    require(data)
    return data


def evidence(msg, target, field):
    # A resumed Run can add evidence after a clarification. Keep that reply's numbering.
    ids = msg.evidence_ids if msg.evidence_ids is not None else sorted(msg.evidence)
    item = msg.view["evidence"].get(target)
    require(
        item and field in item and target.isdecimal() and 1 <= int(target) <= len(ids)
    )
    key = ids[int(target) - 1]
    require(key in msg.evidence)
    require(
        msg.evidence[key]["spec"] == item["spec"]
        and msg.evidence[key].get(field) == item[field]
    )
    return key, item


def save_favorite(c, uid, msg, cmd):
    if cmd.category == "product":
        p = card(msg, cmd.target)
        target = p["spec"]
        item = {
            k: p[k] for k in ("name", "spec", "in_ear", "category", "attrs") if k in p
        }
    else:
        key, item = evidence(msg, cmd.target, "excerpt")
        target = msg.evidence[key].get("origin", key)
    c.execute(
        text("""INSERT INTO favorites(id,owner_id,message_id,category,target,item)
      VALUES(:id,:uid,:mid,:category,:target,CAST(:item AS jsonb))
      ON CONFLICT(owner_id,category,target) DO NOTHING"""),
        {
            "id": db.uid(),
            "uid": uid,
            "mid": msg.id,
            "category": cmd.category,
            "target": target,
            "item": json.dumps(item),
        },
    )


def decide(c, msg, outcome, reason):
    if outcome == "defer" and not has_condition(reason):
        raise HTTPException(422, "请补充等待条件，例如等到价格低于 500 元")
    c.execute(
        text(
            "INSERT INTO decision_revisions(message_id,outcome,reason) VALUES(:mid,:outcome,:reason)"
        ),
        {"mid": msg.id, "outcome": outcome, "reason": reason.strip()},
    )


def purchase(c, uid, cmd):
    name = cmd.name.strip()
    require(name)
    try:
        day = date.fromisoformat(cmd.purchased_on) if cmd.purchased_on else None
    except ValueError as err:
        raise HTTPException(422, "购买日期无效") from err
    values = {
        "name": name,
        "paid": cmd.paid_cents,
        "day": day,
        "note": cmd.private_note.strip(),
        "uid": uid,
    }
    if cmd.id:
        require(not (cmd.message_id or cmd.spec or cmd.record_decision))
        db.row(
            c,
            """UPDATE purchases SET name=:name,paid_cents=:paid,purchased_on=:day,private_note=:note
          WHERE id=:id AND owner_id=:uid RETURNING id""",
            id=cmd.id,
            **values,
        )
        return
    if cmd.message_id:
        msg = source(c, uid, cmd.message_id)
        require(card(msg, cmd.spec)["name"] == name)
        if cmd.record_decision:
            decide(c, msg, "bought", name)
    else:
        require(not (cmd.spec or cmd.record_decision))
    c.execute(
        text("""INSERT INTO purchases(id,owner_id,message_id,name,paid_cents,purchased_on,private_note)
      VALUES(:id,:uid,:mid,:name,:paid,:day,:note)"""),
        {**values, "id": db.uid(), "mid": cmd.message_id},
    )


def correct(c, uid, msg, cmd):
    key = None
    if cmd.category in {"review", "price"}:
        key, _ = evidence(
            msg, cmd.target, "excerpt" if cmd.category == "review" else "total"
        )
    elif cmd.category == "spec":
        product = card(msg, cmd.target)
        ref = product.get("product_ref")
        if ref:
            key, _ = evidence(msg, ref, "name")
        elif product["offers"]:
            key, _ = evidence(msg, product["offers"][0]["id"], "total")
    else:
        require(not cmd.target)
    require(cmd.detail.strip())
    values = {
        "mid": msg.id,
        "category": cmd.category,
        "target": cmd.target,
        "key": key,
        "detail": cmd.detail.strip(),
    }
    fid = cmd.id or db.uid()
    if cmd.id:
        db.row(
            c,
            """UPDATE corrections SET detail=:detail WHERE id=:id AND message_id=:mid
            AND category=:category AND target=:target RETURNING id""",
            id=cmd.id,
            **values,
        )
    else:
        c.execute(
            text("""INSERT INTO corrections(id,message_id,category,target,evidence_key,detail)
          VALUES(:id,:mid,:category,:target,:key,:detail)"""),
            {**values, "id": fid},
        )
    operations.correction(c, uid, fid, not cmd.id)


def remove(c, uid, cmd):
    if cmd.resource in {"favorite", "purchase"}:
        table = "favorites" if cmd.resource == "favorite" else "purchases"
        db.row(
            c,
            f"DELETE FROM {table} WHERE owner_id=:uid AND id=:id RETURNING id",
            uid=uid,
            id=cmd.id,
        )
    elif cmd.resource == "decisions":
        runs.owned(c, uid, cmd.id, True)
        c.execute(
            text("""DELETE FROM decision_revisions WHERE message_id IN
            (SELECT id FROM messages WHERE sid=:sid)"""),
            {"sid": cmd.id},
        )
    else:
        table = "saved_plans" if cmd.resource == "plan" else "corrections"
        removed = db.row(
            c,
            f"""DELETE FROM {table} x USING messages m,sessions s
           WHERE x.id=:id AND x.message_id=m.id AND m.sid=s.id AND s.owner_id=:uid RETURNING x.message_id""",
            uid=uid,
            id=cmd.id,
        )
        if table == "corrections":
            feedback(c, removed.message_id)


def apply(c, uid, cmd):
    if isinstance(cmd, Purchase):
        return purchase(c, uid, cmd)
    if isinstance(cmd, Remove):
        return remove(c, uid, cmd)
    msg = source(c, uid, cmd.message_id)
    if isinstance(cmd, Favorite):
        save_favorite(c, uid, msg, cmd)
    elif isinstance(cmd, Plan):
        require(msg.view.get("result"))
        c.execute(
            text("""INSERT INTO saved_plans(id,message_id) VALUES(:id,:mid)
           ON CONFLICT(message_id) DO NOTHING"""),
            {"id": db.uid(), "mid": msg.id},
        )
    elif isinstance(cmd, Decision):
        decide(c, msg, cmd.outcome, cmd.reason)
    elif isinstance(cmd, Rating):
        if cmd.helpful is None:
            c.execute(
                text("DELETE FROM ratings WHERE message_id=:mid"), {"mid": msg.id}
            )
        else:
            c.execute(
                text("""INSERT INTO ratings(message_id,helpful) VALUES(:mid,:value)
                ON CONFLICT(message_id) DO UPDATE SET helpful=excluded.helpful,created_at=now()"""),
                {"mid": msg.id, "value": cmd.helpful},
            )
    else:
        correct(c, uid, msg, cmd)
    if isinstance(cmd, (Rating, Correction)):
        feedback(c, msg.id)


@router.post("")
def mutate(cmd: Mutation, uid: User):
    digest = hashlib.sha256(
        json.dumps(cmd.model_dump(), sort_keys=True).encode()
    ).hexdigest()
    with db.engine.begin() as c:
        version = db.row(
            c, "SELECT personal_version FROM users WHERE id=:uid FOR UPDATE", uid=uid
        ).personal_version
        prior = c.execute(
            text(
                "SELECT digest,version FROM personal_receipts WHERE owner_id=:uid AND request_id=:key"
            ),
            {"uid": uid, "key": cmd.request_id},
        ).first()
        if prior:
            if prior.digest != digest:
                raise db.Conflict("request_id")
            return {"version": prior.version}
        if version != cmd.version:
            raise db.Conflict()
        apply(c, uid, cmd)
        c.execute(
            text("UPDATE users SET personal_version=personal_version+1 WHERE id=:uid"),
            {"uid": uid},
        )
        c.execute(
            text("""INSERT INTO personal_receipts(owner_id,request_id,digest,version)
           VALUES(:uid,:key,:digest,:version)"""),
            {
                "uid": uid,
                "key": cmd.request_id,
                "digest": digest,
                "version": version + 1,
            },
        )
        return {"version": version + 1}


@router.get("")
def records(uid: User, sid: str | None = None):
    with db.engine.begin() as c:
        version = db.row(
            c, "SELECT personal_version FROM users WHERE id=:uid FOR SHARE", uid=uid
        ).personal_version
        if sid:
            runs.owned(c, uid, sid)

        def rows(sql):
            return c.execute(text(sql), {"uid": uid, "sid": sid}).mappings().all()

        def linked(table, fields, order="x.created_at DESC"):
            return rows(f"""SELECT x.message_id,x.created_at,m.sid,m.version,s.title,{fields}
              FROM {table} x JOIN messages m ON m.id=x.message_id JOIN sessions s ON s.id=m.sid
              WHERE s.owner_id=:uid AND s.id=coalesce(:sid,s.id) ORDER BY {order}""")

        return {
            "version": version,
            "favorites": rows("""SELECT f.id,f.category,f.target,f.item,f.created_at,m.sid,f.message_id
                FROM favorites f LEFT JOIN messages m ON m.id=f.message_id
                WHERE f.owner_id=:uid ORDER BY f.created_at DESC"""),
            "plans": linked("saved_plans", "x.id"),
            "decisions": linked(
                "decision_revisions", "x.revision,x.outcome,x.reason", "x.revision DESC"
            ),
            "ratings": linked("ratings", "x.helpful"),
            "corrections": linked("corrections", "x.id,x.category,x.target,x.detail"),
            "purchases": []
            if sid
            else rows("""SELECT p.id,p.name,p.paid_cents,p.purchased_on,p.private_note,
               p.created_at,m.sid FROM purchases p LEFT JOIN messages m ON m.id=p.message_id
               WHERE p.owner_id=:uid ORDER BY p.purchased_on DESC NULLS LAST,p.created_at DESC"""),
        }


@router.get("/plans/{pid}")
def saved_plan(pid: str, uid: User):
    with db.engine.connect() as c:
        return db.row(
            c,
            """SELECT m.view_json AS view,m.sid,m.id AS message_id,s.title FROM saved_plans p
          JOIN messages m ON m.id=p.message_id JOIN sessions s ON s.id=m.sid
          WHERE p.id=:pid AND s.owner_id=:uid""",
            pid=pid,
            uid=uid,
        )
