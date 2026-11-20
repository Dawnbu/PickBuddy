"""Opt-in public copies. No community record links back to a shopping session."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field
from sqlalchemy import text

from buddy.admin import auth, operations
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.rag.knowledge import invalidate_post
from buddy.user import accounts
from buddy.user.accounts import User

router = APIRouter(prefix="/api/community")
staff = APIRouter(prefix="/api/admin/community")

Key = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{1,64}$")]
Reason = Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]


class Reference(Body):
    id: Key
    version: int = Field(ge=1)


class Content(Body):
    type: Literal["购物攻略", "商品推荐", "决策分享"]
    title: str = Field(max_length=80)
    body: str = Field(max_length=8000)
    source: Literal["个人体验", "AI 辅助", "外部引用", "AI 辅助及外部引用"]
    citation: str = Field("", max_length=400)
    relation: Literal["无商业合作", "自费购入", "获赠体验", "付费合作"]


class Post(Body):
    id: Key
    version: int = Field(ge=0)
    status: Literal["draft", "published"]
    content: Content


class Comment(Reference):
    comment_id: Key
    body: Reason


class Reaction(Reference):
    kind: Literal["like", "save"]
    active: bool


class Case(Reference):
    kind: Literal["report", "appeal"]
    reason: Reason


class Review(Reference):
    action: Literal["remove", "restore", "dismiss"]
    reason: Reason


def visitor(request):
    if request.cookies.get(accounts.COOKIE):
        try:
            return accounts.current(request)
        except HTTPException:
            pass
    return None


PUBLIC = """SELECT e.id,e.version,e.author,e.content,e.published_at,e.owner_id IS NULL AS example,
    coalesce(e.owner_id=:uid,false) AS mine,
    EXISTS(SELECT FROM community_reactions WHERE entry_id=e.id AND owner_id=:uid AND kind='save') AS saved,
    EXISTS(SELECT FROM community_reactions WHERE entry_id=e.id AND owner_id=:uid AND kind='like') AS liked,
    (SELECT count(*) FROM community_reactions WHERE entry_id=e.id AND kind='like') AS likes,
    (SELECT count(*) FROM community_entries WHERE parent_id=e.id AND status='published') AS comments
    FROM community_entries e WHERE e.status='published' AND e.parent_id IS NULL"""


@router.get("/posts")
def posts(
    request: Request,
    q: str = Query("", max_length=100),
    category: str = "",
    offset: int = Query(0, ge=0),
):
    uid = visitor(request)
    with db.engine.connect() as c:
        return (
            c.execute(
                text(
                    PUBLIC
                    + """
        AND (:category='' OR content->>'type'=:category)
        AND strpos(lower(concat_ws(' ',author,content->>'title',content->>'body')),lower(:q))>0
        ORDER BY published_at DESC,id LIMIT 20 OFFSET :offset"""
                ),
                {"uid": uid, "category": category, "q": q.strip(), "offset": offset},
            )
            .mappings()
            .all()
        )


@router.get("/posts/{key}")
def detail(key: str, request: Request):
    uid = visitor(request)
    with db.engine.begin() as c:
        post = db.row(c, PUBLIC + " AND e.id=:key FOR SHARE", key=key, uid=uid)
        replies = (
            c.execute(
                text("""SELECT id,version,author,published_at,content,owner_id=:uid AS mine
        FROM community_entries WHERE parent_id=:key AND status='published' ORDER BY published_at,id"""),
                {"key": key, "uid": uid},
            )
            .mappings()
            .all()
        )
        return dict(post, replies=replies)


@router.get("/saved")
def saved(uid: User):
    with db.engine.connect() as c:
        return (
            c.execute(
                text(
                    PUBLIC
                    + """ AND EXISTS(SELECT FROM community_reactions
        WHERE entry_id=e.id AND kind='save' AND owner_id=:uid) ORDER BY published_at DESC"""
                ),
                {"uid": uid},
            )
            .mappings()
            .all()
        )


@router.get("/mine")
def mine(uid: User):
    with db.engine.connect() as c:
        return (
            c.execute(
                text("""SELECT id,version,author,parent_id,content,status,reason,
        (SELECT coalesce(outcome,'申诉处理中') FROM community_cases WHERE entry_id=e.id
        AND version=e.version AND kind='appeal' AND owner_id=:uid) AS appeal
        FROM community_entries e WHERE owner_id=:uid AND status!='withdrawn'
        ORDER BY updated_at DESC"""),
                {"uid": uid},
            )
            .mappings()
            .all()
        )


@router.get("/sources")
def sources(uid: User):
    with db.engine.connect() as c:
        rows = c.execute(
            text("""SELECT m.id,s.title,m.version,m.view_json AS view FROM messages m
        JOIN sessions s ON s.id=m.sid WHERE s.owner_id=:uid AND m.kind='result'
        AND m.view_json->>'status'='Completed' ORDER BY s.last_message_at DESC,m.ordinal DESC"""),
            {"uid": uid},
        )
        result = []
        for item in rows.mappings():
            view = item.view
            specs = (view.get("comparison") or {}).get("specs", [])
            lines = []
            for card in view["cards"]:
                if card["spec"] not in specs:
                    continue
                price = (
                    f"¥{card['total'] / 100:.2f}"
                    if card["total"] is not None
                    else "暂无报价"
                )
                lines.append(
                    f"{card['name']}（{card.get('category') or ('入耳式' if card['in_ear'] else '非入耳式')}） · {price}"
                )
            result.append(
                {
                    "id": item.id,
                    "title": item.title,
                    "version": item.version,
                    "conclusion": (view["result"] or {}).get("text", ""),
                    "comparison": "商品对比（模拟报价）\n" + "\n".join(lines)
                    if len(lines) >= 2
                    else "",
                }
            )
        return result


def reference(c, ref):
    return (
        c.execute(
            text("""SELECT author,published_at::text AS published_at,content->>'title' AS title,
    left(content->>'body',1200) AS excerpt,content->>'relation' AS relation,
    content->>'source' AS source,content->>'citation' AS citation,owner_id IS NULL AS example
    FROM community_entries WHERE id=:id AND version=:version AND status='published'
    AND parent_id IS NULL"""),
            ref,
        )
        .mappings()
        .first()
    )


def validate_reference(c, msg, prev):
    check(not prev and msg.kind == "message")
    if not reference(c, msg.article.model_dump()):
        raise HTTPException(409, "分享已更新或不可用，请移除引用或重新选择")


def check(valid):
    if not valid:
        raise HTTPException(409, "内容已变化，请刷新后重试")


def lock(c, ref, owner=None):
    row = db.row(
        c, "SELECT * FROM community_entries WHERE id=:id FOR UPDATE", id=ref.id
    )
    if owner is not None and owner != row.owner_id:
        raise db.Missing()
    check(row.version == ref.version)
    return row


def active_post(c, ref):
    item = lock(c, ref)
    check(item.status == "published" and not item.parent_id)


def create(c, key, uid, content, status, parent=None):
    check(
        c.scalar(
            text("""INSERT INTO community_entries(id,owner_id,author,parent_id,content,status,published_at)
        SELECT :key,id,nickname,:parent,CAST(:content AS jsonb),:status,
        CASE WHEN :status='published' THEN now() END FROM users WHERE id=:uid AND enabled
        ON CONFLICT DO NOTHING RETURNING id"""),
            {
                "key": key,
                "uid": uid,
                "parent": parent,
                "content": json.dumps(content),
                "status": status,
            },
        )
    )


def resolve(c, item, note):
    c.execute(
        text("""UPDATE community_cases SET outcome=:note WHERE entry_id=:key
        AND version=:version AND outcome IS NULL"""),
        {"key": item.id, "version": item.version, "note": note},
    )


def change(c, item, status, reason=""):

    invalidate_post(c, item.id)
    resolve(c, item, reason or "作者已更新或撤回内容")
    c.execute(
        text("""UPDATE community_entries SET status=:status,reason=:reason,
        version=version+1,updated_at=now(),published_at=CASE WHEN :status='published'
        THEN coalesce(published_at,now()) ELSE published_at END WHERE id=:id"""),
        {"status": status, "reason": reason, "id": item.id},
    )


@router.post("/posts")
def publish(cmd: Post, uid: User):
    data = cmd.content.model_dump()
    if cmd.status == "published":
        if not data["title"].strip() or not data["body"].strip():
            raise HTTPException(422, "请填写标题和正文")
        if ("外部引用" in data["source"]) != bool(data["citation"].strip()):
            raise HTTPException(422, "请核对外部引用和出处")
    with db.engine.begin() as c:
        if cmd.version == 0:
            create(c, cmd.id, uid, data, cmd.status)
        else:
            item = lock(c, cmd, uid)
            check(
                not item.parent_id
                and (item.status == "draft" or item.status == cmd.status == "published")
            )
            c.execute(
                text("""UPDATE community_entries SET content=CAST(:data AS jsonb),
                author=(SELECT nickname FROM users WHERE id=:uid) WHERE id=:id"""),
                {"id": cmd.id, "uid": uid, "data": json.dumps(data)},
            )
            change(c, item, cmd.status)
        return {"id": cmd.id, "version": cmd.version + 1}


@router.post("/withdraw")
def withdraw(cmd: Reference, uid: User):
    with db.engine.begin() as c:
        item = lock(c, cmd, uid)
        check(item.status != "withdrawn")
        change(c, item, "withdrawn")


@router.post("/reaction")
def react(cmd: Reaction, uid: User):
    with db.engine.begin() as c:
        active_post(c, cmd)
        sql = (
            "INSERT INTO community_reactions VALUES(:id,:uid,:kind) ON CONFLICT DO NOTHING"
            if cmd.active
            else "DELETE FROM community_reactions WHERE entry_id=:id AND owner_id=:uid AND kind=:kind"
        )
        c.execute(text(sql), {"id": cmd.id, "uid": uid, "kind": cmd.kind})


@router.post("/comments")
def comment(cmd: Comment, uid: User):
    with db.engine.begin() as c:
        active_post(c, cmd)
        create(
            c,
            cmd.comment_id,
            uid,
            {"body": cmd.body, "type": "评论"},
            "published",
            cmd.id,
        )


@router.post("/cases")
def submit_case(cmd: Case, uid: User):
    with db.engine.begin() as c:
        item = lock(c, cmd)
        if cmd.kind == "appeal":
            check(item.owner_id == uid and item.status == "removed")
        else:
            check(item.status == "published" and item.owner_id != uid)
            if item.parent_id:
                db.row(
                    c,
                    "SELECT id FROM community_entries WHERE id=:id AND status='published' FOR SHARE",
                    id=item.parent_id,
                )
        if not c.scalar(
            text("""INSERT INTO community_cases(entry_id,version,owner_id,kind,reason)
            VALUES(:id,:version,:uid,:kind,:reason) ON CONFLICT DO NOTHING RETURNING entry_id"""),
            dict(uid=uid, **cmd.model_dump()),
        ):
            raise HTTPException(409, "已提交过，请勿重复提交")


@staff.get("")
def queue(session: auth.Admin):
    auth.require(session, "reviewer")
    with db.engine.connect() as c:
        return (
            c.execute(
                text("""SELECT e.id,e.author,e.status,e.content,e.version,e.reason,
        e.parent_id,coalesce(jsonb_agg(jsonb_build_object('kind',a.kind,'reason',a.reason))
        FILTER(WHERE a.kind IS NOT NULL),'[]') AS cases FROM community_entries e
        LEFT JOIN community_cases a ON a.entry_id=e.id AND a.version=e.version AND a.outcome IS NULL
        WHERE e.status IN ('published','removed')
        GROUP BY e.id ORDER BY count(a.kind)>0 DESC,e.updated_at DESC""")
            )
            .mappings()
            .all()
        )


@staff.post("")
def moderate(cmd: Review, session: auth.Admin):
    auth.require(session, "reviewer")
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        item = lock(c, cmd)
        check(item.status in ("published", "removed"))
        status = item.status
        if cmd.action == "dismiss":
            check(
                c.scalar(
                    text("""SELECT 1 FROM community_cases WHERE entry_id=:id
                AND version=:version AND outcome IS NULL"""),
                    {"id": item.id, "version": item.version},
                )
            )
            resolve(c, item, cmd.reason)
        else:
            status = "removed" if cmd.action == "remove" else "published"
            check(item.status != status)
            change(c, item, status, cmd.reason)
        operations.audit(
            c,
            session["username"],
            "community." + cmd.action,
            item.id,
            reason=cmd.reason,
            before={"status": item.status, "version": item.version},
            after={"status": status},
        )
