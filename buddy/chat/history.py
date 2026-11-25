"""Owner-scoped queries. All mutations serialize on the shopping session."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import text

from buddy.chat import answers, runs
from buddy.chat import service as chat_service
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.llm.profiles import Choice
from buddy.memory.long_term import remove_session
from buddy.shopping.live.chat import attach
from buddy.user.accounts import User

router = APIRouter(prefix="/sessions")


class Create(Body):
    choice: Choice | None = None
    create_key: str = Field(min_length=1, max_length=100)


class Rename(Body):
    title: str = Field(min_length=1, max_length=40)
    title_version: int = Field(ge=0)


class Delete(Body):
    version: int = Field(ge=0)
    confirm: bool


@router.post("")
def create(body: Create, uid: User):
    return chat_service.new_session(uid, body.create_key, body.choice)


@router.get("")
def sessions(
    uid: User,
    q: str = Query("", max_length=100),
    cursor: str = "",
    limit: int = Query(20, ge=1, le=100),
):
    when = None
    key = ""
    if cursor:
        try:
            stamp, key = cursor.split("|")
            when = datetime.fromisoformat(stamp)
        except ValueError:
            raise HTTPException(422, "无效游标") from None
    with db.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT s.id,s.title,s.title_version,s.version,s.last_message_at,r.state AS status
           FROM sessions s JOIN runs r ON r.id=s.current_run
           WHERE s.owner_id=:uid AND (CAST(:when AS timestamptz) IS NULL OR (s.last_message_at,s.id)<(:when,:key))
           AND (:q='' OR strpos(lower(s.title),lower(:q))>0 OR EXISTS (
             SELECT 1 FROM messages m WHERE m.sid=s.id AND m.source_seq IS NULL AND strpos(lower(m.body),lower(:q))>0))
           ORDER BY s.last_message_at DESC,s.id DESC LIMIT :n"""),
                {"uid": uid, "when": when, "key": key, "q": q.strip(), "n": limit + 1},
            )
            .mappings()
            .all()
        )
        last = rows[limit - 1] if len(rows) > limit else None
        return {
            "items": rows[:limit],
            "cursor": last.last_message_at.isoformat() + "|" + last.id
            if last
            else None,
        }


@router.get("/{sid}")
def get(sid: str, uid: User):
    with db.engine.connect() as c:
        return db.row(
            c,
            """SELECT s.id,s.version,s.title,s.title_version,s.current_run,s.profile_id,s.profile_version,s.selection,r.state AS status,
          r.snapshot->'needs' AS needs,(SELECT max(ordinal) FROM messages WHERE sid=s.id) AS last_ordinal
          FROM sessions s LEFT JOIN runs r ON r.id=s.current_run WHERE s.id=:sid AND s.owner_id=:uid""",
            sid=sid,
            uid=uid,
        )


class Selection(Body):
    version: int = Field(ge=0)
    rid: str


@router.post("/{sid}/answer")
def switch_answer(sid: str, body: Selection, uid: User):
    with db.engine.begin() as c:
        answers.select(c, sid, uid, body.version, body.rid)
    return {"ok": True}


@router.get("/{sid}/messages")
def messages(
    sid: str,
    uid: User,
    before: int | None = None,
    after: int | None = None,
    limit: int = Query(20, ge=1, le=100),
):
    if before is not None and after is not None:
        raise HTTPException(422, "只能指定一个方向")
    with db.engine.connect() as c:
        session = runs.owned(c, uid, sid)
        order = "DESC" if after is None else "ASC"
        rows = (
            c.execute(
                text(
                    """SELECT m.id,m.ordinal,m.rid,m.version,m.kind,m.body,m.view_json AS view,m.created_at,
          CASE WHEN m.kind='result' THEN ARRAY(
              SELECT other.id FROM runs other WHERE other.sid=m.sid AND NOT other.selected
                AND coalesce(other.snapshot->>'turn',other.id)=coalesce(r.snapshot->>'turn',r.id)
              ORDER BY (other.snapshot->>'version')::int) END AS alternatives,
          CASE WHEN m.kind IN ('regenerate','edit') THEN r.snapshot->'dialogue' END AS prefix
          FROM messages m JOIN runs r ON r.id=m.rid
          WHERE m.sid=:sid AND r.selected AND m.ordinal>:after AND m.ordinal<:before
          ORDER BY m.ordinal """
                    + order
                    + " LIMIT :n"
                ),
                {
                    "sid": sid,
                    "after": after or 0,
                    "before": before if before is not None else 2147483647,
                    "n": limit + 1,
                },
            )
            .mappings()
            .all()
        )
        for row in rows:
            attach(row.view)
        return {
            "variants": answers.versions(c, sid, session.current_run),
            "can_revise": bool(
                c.scalar(
                    text(
                        "SELECT NOT (snapshot ? 'memory_command') FROM runs WHERE id=:id"
                    ),
                    {"id": session.current_run},
                )
            ),
            "items": rows[:limit][::-1] if after is None else rows[:limit],
            "has_more": len(rows) > limit,
        }


@router.patch("/{sid}")
def rename(sid: str, uid: User, body: Rename):
    if not body.title.strip():
        raise HTTPException(422, "请输入会话标题")
    with db.engine.begin() as c:
        if runs.owned(c, uid, sid, True).title_version != body.title_version:
            raise db.Conflict()
        return db.row(
            c,
            """UPDATE sessions SET title=:title,title_version=title_version+1
          WHERE id=:sid RETURNING title,title_version""",
            sid=sid,
            title=body.title.strip(),
        )


def delete(sid, uid, body):
    with db.engine.begin() as c:
        c.execute(
            text("UPDATE users SET personal_version=personal_version+1 WHERE id=:uid"),
            {"uid": uid},
        )
        s = runs.owned(c, uid, sid, True)
        if not body.confirm or s.version != body.version:
            raise db.Conflict()
        c.execute(
            text("UPDATE sessions SET current_run=NULL WHERE id=:sid"), {"sid": sid}
        )

        remove_session(c, uid, sid)
        for table in ("messages", "receipts", "need_revisions"):
            c.execute(text(f"DELETE FROM {table} WHERE sid=:sid"), {"sid": sid})
        c.execute(
            text(
                "DELETE FROM events WHERE rid IN (SELECT id FROM runs WHERE sid=:sid)"
            ),
            {"sid": sid},
        )
        c.execute(text("DELETE FROM runs WHERE sid=:sid"), {"sid": sid})
        c.execute(text("DELETE FROM sessions WHERE id=:sid"), {"sid": sid})
        return s.current_run
