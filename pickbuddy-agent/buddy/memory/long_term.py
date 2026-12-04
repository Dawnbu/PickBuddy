"""Account-scoped facts. Only this layer changes long-term memory."""

import hashlib
import re
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import text

from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.user.accounts import User

router = APIRouter(prefix="/api/me/memory")
Category = Literal["电子类", "生活类", "其他", "个人画像"]
Strength = Literal["soft", "hard", "experience"]
DENY = r"不接受|不能接受|不要|拒绝|排除|不喜欢|不买|不选|不想要|不戴|不考虑|不能戴"
ALLOW = r"(?:可以|能够?|愿意|试试|尝试|想试|接受).{0,5}入耳|入耳式?(?:耳机)?也?(?:行|可以|能接受|可接受)"
FIELDS = "id,category,scope,scene,attribute,fact,strength,status,version,expires_at,updated_at"


class Change(Body):
    version: int = Field(ge=0)
    request_id: str = Field(min_length=1, max_length=100)


class Settings(Change):
    enabled: bool


class Add(Change):
    category: Category = "电子类"
    scope: str = Field("", max_length=24)
    scene: str = Field("", max_length=24)
    fact: str = Field("", max_length=120)
    strength: Strength = "soft"
    purchase_id: str | None = None
    expires_at: str | None = None


class Edit(Change):
    fact: str | None = Field(None, min_length=1, max_length=120)
    enabled: bool | None = None
    strength: Strength | None = None
    expires_at: str | None = None


def settings(c, uid, lock=False):
    if lock:
        c.execute(
            text(
                "INSERT INTO memory_settings(owner_id) VALUES(:u) ON CONFLICT DO NOTHING"
            ),
            {"u": uid},
        )
    return (
        c.execute(
            text(
                "SELECT * FROM memory_settings WHERE owner_id=:u"
                + (" FOR UPDATE" if lock else "")
            ),
            {"u": uid},
        )
        .mappings()
        .first()
    )


def rebuild(c, uid, categories, invalidate=False):
    c.execute(
        text("""UPDATE memory_settings SET version=version+1,epoch=epoch+:n
       WHERE owner_id=:u"""),
        {"u": uid, "n": int(invalidate)},
    )
    if invalidate:
        c.execute(
            text("""UPDATE memory_jobs SET status='discarded' WHERE owner_id=:u
          AND status IN ('pending','running')"""),
            {"u": uid},
        )
    for cat in set(categories):
        p = {"u": uid, "cat": cat}
        c.execute(
            text("DELETE FROM memory_overviews WHERE owner_id=:u AND category=:cat"), p
        )
        c.execute(
            text("""INSERT INTO memory_overviews
            SELECT owner_id,category,jsonb_agg(jsonb_build_object('scope',scope,'scene',scene,'id',id,
              'attribute',attribute,'category',category,'expires_at',expires_at,'version',version) ORDER BY updated_at DESC),
            jsonb_agg(to_jsonb(m) - 'owner_id' - 'manual' ORDER BY updated_at DESC)
            FROM memory_atoms m WHERE owner_id=:u AND category=:cat AND status='active'
            AND (expires_at IS NULL OR expires_at>now()) GROUP BY owner_id,category"""),
            p,
        )


def attribute(fact):
    if "入耳" in fact and re.search(DENY + "|非入耳|" + ALLOW, fact):
        return "入耳限制"
    for key in ("眼镜", "降噪", "售后", "小屏", "续航", "夹头", "舒适", "易清洗"):
        if key in fact:
            return key
    return fact


def upsert(c, uid, values, source=None, replace=False):
    p = dict(values, u=uid, attr=attribute(values["fact"]), manual=source is None)
    if p["strength"] == "experience":
        p["attr"] = p["fact"]
    if p["attr"] == "入耳限制":
        p.update(category="电子类", scope="耳机")
    old = (
        c.execute(
            text("""SELECT * FROM memory_atoms WHERE owner_id=:u AND category=:category
        AND scope=:scope AND scene=:scene AND attribute=:attr FOR UPDATE"""),
            p,
        )
        .mappings()
        .first()
    )
    p.update(id=old.id if old else db.uid(), status="active")
    if old:
        same = old.fact == p["fact"] or (
            p["attr"] == "入耳限制"
            and bool(re.search(DENY + "|非入耳", old.fact))
            == bool(re.search(DENY + "|非入耳", p["fact"]))
        )
        if source and (
            old.status == "disabled"
            or old.expires_at
            and old.expires_at <= datetime.now(UTC)
        ):
            return
        if not same and source and not replace:
            p["status"] = "conflict"
        if not same or not source or (replace and old.status == "conflict"):
            c.execute(text("DELETE FROM memory_sources WHERE atom_id=:id"), p)
            c.execute(
                text("""UPDATE memory_atoms SET fact=:fact,strength=:strength,status=:status,
              manual=:manual,expires_at=:expires_at,version=version+1,updated_at=now() WHERE id=:id"""),
                p,
            )
    else:
        c.execute(
            text("""INSERT INTO memory_atoms(id,owner_id,category,scope,scene,attribute,fact,
          strength,status,manual,expires_at) VALUES(:id,:u,:category,:scope,:scene,:attr,:fact,
          :strength,:status,:manual,:expires_at)"""),
            p,
        )
    if source:
        c.execute(
            text("""INSERT INTO memory_sources VALUES(:id,:mid,:pos,:size)
          ON CONFLICT DO NOTHING"""),
            dict(p, **source),
        )
    return p["category"]


def remove_session(c, uid, sid):
    if not settings(c, uid):
        return
    settings(c, uid, True)
    rows = c.execute(
        text("""SELECT DISTINCT a.id,a.category FROM memory_atoms a
        JOIN memory_sources x ON x.atom_id=a.id JOIN messages m ON m.id=x.message_id
        WHERE a.owner_id=:u AND m.sid=:s"""),
        {"u": uid, "s": sid},
    ).all()
    if not rows:
        return
    c.execute(
        text("""DELETE FROM memory_sources x USING messages m
        WHERE m.sid=:s AND x.message_id=m.id"""),
        {"s": sid},
    )
    c.execute(
        text("""DELETE FROM memory_atoms a WHERE id=ANY(:ids) AND NOT manual
       AND NOT EXISTS(SELECT 1 FROM memory_sources WHERE atom_id=a.id)"""),
        {"ids": [r.id for r in rows]},
    )
    rebuild(c, uid, [r.category for r in rows], True)


def item(c, uid, aid):
    return db.row(
        c,
        f"SELECT {FIELDS} FROM memory_atoms WHERE owner_id=:u AND id=:id",
        u=uid,
        id=aid,
    )


def sources(c, uid, aid):
    return (
        c.execute(
            text("""SELECT m.sid,substring(m.body from x.pos+1 for x.size) AS quote
        FROM memory_sources x JOIN messages m ON m.id=x.message_id JOIN sessions s ON s.id=m.sid
        JOIN memory_atoms a ON a.id=x.atom_id
        WHERE s.owner_id=:u AND a.owner_id=:u AND x.atom_id=:id ORDER BY m.ordinal DESC LIMIT 5"""),
            {"id": aid, "u": uid},
        )
        .mappings()
        .all()
    )


def preferences(c, uid):
    state = settings(c, uid)
    return {
        "enabled": bool(state and state.enabled),
        "version": state.version if state else 0,
        "decided": bool(state and state.version),
    }


@router.get("/settings")
def get_settings(uid: User):
    with db.engine.connect() as c:
        return preferences(c, uid)


def view(c, uid):
    state = preferences(c, uid)
    items = (
        c.execute(
            text(f"""SELECT {FIELDS} FROM memory_atoms WHERE owner_id=:u
        ORDER BY category, updated_at DESC"""),
            {"u": uid},
        )
        .mappings()
        .all()
    )
    groups = {}
    for x in items:
        groups.setdefault(x.category, []).append(x)
    return {**state, "groups": groups}


@router.get("")
def overview(uid: User):
    with db.engine.begin() as c:
        return view(c, uid)


@router.get("/items/{aid}")
def detail(aid: str, uid: User):
    with db.engine.begin() as c:
        return dict(item(c, uid, aid), sources=sources(c, uid, aid))


def expiry(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo and dt > datetime.now(UTC):
            return dt
    except ValueError:
        pass
    raise HTTPException(422, "请选择未来的有效期")


def change(uid, body, aid=None):
    digest = hashlib.sha256(
        (
            type(body).__name__ + str(aid) + body.model_dump_json(exclude_unset=True)
        ).encode()
    ).hexdigest()
    with db.engine.begin() as c:
        db.row(c, "SELECT id FROM users WHERE id=:u FOR UPDATE", u=uid)
        state = settings(c, uid, True)
        p = {"u": uid, "id": aid, "key": body.request_id, "digest": digest}
        prior = c.scalar(
            text(
                "SELECT digest FROM memory_receipts WHERE owner_id=:u AND request_id=:key"
            ),
            p,
        )
        if prior:
            if prior != digest:
                raise db.Conflict("request_id")
            return view(c, uid)
        if body.version != state.version:
            raise db.Conflict()
        cats = []
        if isinstance(body, Settings):
            c.execute(
                text("""UPDATE memory_settings SET enabled=:yes,
                enabled_at=CASE WHEN :yes AND NOT enabled THEN now() ELSE enabled_at END WHERE owner_id=:u"""),
                dict(p, yes=body.enabled),
            )
        elif isinstance(body, Add):
            if not state.enabled:
                raise HTTPException(403, "请先启用记忆")
            values = body.model_dump(exclude={"version", "request_id", "purchase_id"})
            values.update(
                fact=body.fact.strip(),
                scope=body.scope.strip(),
                scene=body.scene.strip(),
                expires_at=expiry(body.expires_at),
            )
            if body.purchase_id:
                name = db.row(
                    c,
                    "SELECT name FROM purchases WHERE owner_id=:u AND id=:id",
                    u=uid,
                    id=body.purchase_id,
                ).name
                values.update(fact="已购 " + name, strength="experience")
            if not values["fact"]:
                raise HTTPException(422, "记忆不能为空")
            cats.append(upsert(c, uid, values))
        else:
            old = item(c, uid, aid)
            cats.append(old.category)
            if isinstance(body, Edit):
                fact = (body.fact or old.fact).strip()
                if not fact:
                    raise HTTPException(422, "记忆不能为空")
                attr = (
                    fact
                    if (body.strength or old.strength) == "experience"
                    else attribute(fact)
                )
                if c.scalar(
                    text("""SELECT 1 FROM memory_atoms WHERE owner_id=:u AND category=:cat
                    AND scope=:scope AND scene=:scene AND attribute=:attr AND id<>:id"""),
                    dict(
                        p, cat=old.category, scope=old.scope, scene=old.scene, attr=attr
                    ),
                ):
                    raise HTTPException(409, "同一偏好已有记录，请直接编辑该条")
                status = (
                    old.status
                    if body.enabled is None
                    else ("active" if body.enabled else "disabled")
                )
                if fact != old.fact:
                    c.execute(text("DELETE FROM memory_sources WHERE atom_id=:id"), p)
                c.execute(
                    text("""UPDATE memory_atoms SET fact=:fact,attribute=:attr,strength=:strength,
                  status=:status,manual=manual OR fact<>:fact,expires_at=:expires,version=version+1,updated_at=now()
                  WHERE id=:id"""),
                    dict(
                        p,
                        fact=fact,
                        attr=attr,
                        strength=body.strength or old.strength,
                        status=status,
                        expires=expiry(body.expires_at)
                        if "expires_at" in body.model_fields_set
                        else old.expires_at,
                    ),
                )
            else:
                c.execute(text("DELETE FROM memory_atoms WHERE id=:id"), p)
        rebuild(c, uid, cats, True)
        c.execute(text("INSERT INTO memory_receipts VALUES(:u,:key,:digest)"), p)
        return view(c, uid)


@router.put("/settings")
def configure(body: Settings, uid: User):
    return change(uid, body)


@router.post("/items")
def add(body: Add, uid: User):
    return change(uid, body)


@router.patch("/items/{aid}")
def edit(aid: str, body: Edit, uid: User):
    return change(uid, body, aid)


@router.delete("/items/{aid}")
def delete(aid: str, body: Change, uid: User):
    return change(uid, body, aid)
