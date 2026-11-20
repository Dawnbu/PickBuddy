"""Only the latest shopping turn has a mutable selection. Individual runs stay immutable."""

from sqlalchemy import text

from buddy.chat import runs
from buddy.community.posts import reference
from buddy.core import database as db


def versions(c, sid, rid):
    return c.scalars(
        text("""
        SELECT id FROM runs WHERE sid=:sid AND coalesce(snapshot->>'turn',id)=
        (SELECT coalesce(snapshot->>'turn',id) FROM runs WHERE id=:rid)
        ORDER BY (snapshot->>'version')::int
    """),
        {"sid": sid, "rid": rid},
    ).all()


def select(c, sid, owner, version, rid):
    s = runs.owned(c, owner, sid, True)
    if s.version != version or rid not in versions(c, sid, s.current_run):
        raise db.Conflict()
    if c.scalar(
        text(
            "SELECT 1 FROM runs WHERE id IN (:a,:b) AND state NOT IN ('Completed','Failed','Cancelled')"
        ),
        {"a": s.current_run, "b": rid},
    ):
        raise db.Conflict()
    c.execute(
        text("UPDATE runs SET selected=(id=:b) WHERE id IN (:a,:b)"),
        {"a": s.current_run, "b": rid},
    )
    c.execute(
        text("UPDATE sessions SET current_run=:rid,version=version+1 WHERE id=:sid"),
        {"sid": sid, "rid": rid},
    )


def revise(c, sid, current, msg):
    if (
        not current
        or current["id"] != msg.target
        or current["state"] not in db.TERMINAL
        or current.get("memory_command")
    ):
        raise db.Conflict()
    if current.get("article") and not reference(c, current["article"]):
        raise db.Conflict()
    last = db.row(
        c,
        """SELECT body,kind FROM messages WHERE rid=:rid AND source_seq IS NULL
                  ORDER BY ordinal DESC LIMIT 1""",
        rid=msg.target,
    )
    delta = current.get("delta", {"kind": last.kind})
    if msg.kind == "regenerate":
        msg.text = last.body
        if delta["kind"] == "edit_needs":
            msg.kind = "edit_needs"
            msg.changes = delta["changes"]
    elif last.kind in ("skip", "edit_needs") or last.body == msg.text:
        raise db.Conflict()
    msg.ignore_memory = current.get("ignore_memory", False)
    c.execute(text("UPDATE runs SET selected=false WHERE id=:rid"), {"rid": msg.target})
    return c.scalar(
        text("""SELECT snapshot FROM runs WHERE sid=:sid AND selected
                     ORDER BY (snapshot->>'version')::int DESC LIMIT 1"""),
        {"sid": sid},
    )
