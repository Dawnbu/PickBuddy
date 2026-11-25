import json
import logging
import time

from sqlalchemy import text

from buddy.chat import presentation as public
from buddy.core import database as db
from buddy.core.database import NOTICE, TERMINAL, Conflict, Missing, Stale, row, uid
from buddy.memory.policy import enqueue, valid
from buddy.rag.retrieval import valid as knowledge_valid


def append(c, r, kind, body, view=None):
    c.execute(
        text("""INSERT INTO messages(id,sid,ordinal,rid,version,kind,body,view_json,source_seq,evidence_ids)
        VALUES(:id,:sid,(SELECT coalesce(max(ordinal),0)+1 FROM messages WHERE sid=:sid),
        :rid,:version,:kind,:body,CAST(:view AS jsonb),:seq,:evidence_ids)"""),
        {
            "id": uid(),
            "sid": r["sid"],
            "rid": r["id"],
            "version": r["version"],
            "kind": kind,
            "body": body,
            "view": json.dumps(view) if view else None,
            "seq": r["seq"] if view else None,
            "evidence_ids": sorted(r["evidence"]) if view else None,
        },
    )


def revision(c, r):
    c.execute(
        text("""INSERT INTO need_revisions(sid,version,rid,input_delta,effective_json,pending_json)
        VALUES(:sid,:v,:rid,CAST(:delta AS jsonb),CAST(:effective AS jsonb),CAST(:pending AS jsonb))
        ON CONFLICT(sid,version) DO UPDATE SET effective_json=excluded.effective_json,
        pending_json=excluded.pending_json"""),
        {
            "sid": r["sid"],
            "v": r["version"],
            "rid": r["id"],
            "delta": json.dumps(r["delta"]),
            "effective": json.dumps({"values": r["needs"], "sources": r["sources"]}),
            "pending": json.dumps(r["pending_needs"]),
        },
    )


def owned(c, owner, sid, lock=False):
    return row(
        c,
        "SELECT * FROM sessions WHERE id=:sid AND owner_id=:owner"
        + (" FOR UPDATE" if lock else ""),
        sid=sid,
        owner=owner,
    )


def run_view(owner, rid):
    with db.engine.connect() as c:
        data = row(
            c,
            """SELECT snapshot,(SELECT view_json FROM messages WHERE rid=r.id AND
          source_seq=cast(snapshot->>'seq' AS int)) AS frozen FROM runs r JOIN sessions s
          ON s.id=r.sid WHERE r.id=:rid AND s.owner_id=:owner""",
            owner=owner,
            rid=rid,
        )
        return data.frozen or public.snapshot(data.snapshot)


def read(rid):
    with db.engine.connect() as c:
        return row(c, "SELECT snapshot FROM runs WHERE id=:rid", rid=rid)["snapshot"]


def events(rid, after=0):
    with db.engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT data FROM events WHERE rid=:rid AND seq>:seq ORDER BY seq"
                ),
                {"rid": rid, "seq": after},
            ).scalars()
        )


def active():
    with db.engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT r.id FROM runs r JOIN sessions s ON s.current_run=r.id JOIN users u ON u.id=s.owner_id WHERE u.enabled AND u.revoked_at IS NULL AND u.consent_version=:notice AND state IN ('Pending','Running','WaitingChildren','Recovering')"
                ),
                {"notice": NOTICE},
            ).scalars()
        )


def task(role, goal):
    return {
        "role": role,
        "goal": goal,
        "state": "Pending",
        "observations": [],
        "pending": None,
        "attempt": 0,
    }


def make_event(r, kind, label, tid="root", **details):
    r["seq"] += 1
    r["progress"] = label
    now = time.time()
    t = r["tasks"][tid]
    blocked = kind == "failure" and details.get("admission", "").startswith("TOOL_")
    if kind in {"model_start", "tool_start"} or blocked:
        if not t.get("attempt") or "operation" not in t:
            t["serial"] = t.get("serial", 0) + 1
            t["operation"] = f"{tid}:{t['serial']}"
        t["op_start"] = now
        t["source"] = "model" if kind == "model_start" else "tool"
    if (
        kind
        in {
            "model_start",
            "tool_start",
            "decision",
            "tool_result",
            "memory_result",
            "retry",
            "rejected",
            "failure",
            "terminal",
        }
        and t.get("operation")
        and ("op_start" in t or kind == "rejected")
    ):
        if kind.endswith("_start") or blocked:
            t["op_attempt"] = t["attempt"] + 1
        details.update(operation_id=t["operation"], attempt=t.get("op_attempt", 1))
        details.setdefault("source", t["source"])
        if not kind.endswith("_start") and "op_start" in t:
            details.setdefault(
                "duration_ms", max(0, round(1000 * (now - t.pop("op_start"))))
            )
    if details.get("code") in {"RETRIEVAL_DEGRADED", "MEMORY_UNAVAILABLE"}:
        r["degraded"] = True
        if details["code"] == "RETRIEVAL_DEGRADED":
            r["retrieval_degraded"] = True
        else:
            r["memory_degraded"] = True
    if details.get("code"):
        t["last_error"] = r["seq"]
    if r["state"] in TERMINAL:
        partial = r.get("degraded") or any(
            sub["state"] == "Failed" for sub in r["tasks"].values()
        )
        r.update(
            ended=now,
            impact={"Failed": "failed", "Cancelled": "cancelled"}.get(
                r["state"], "partial" if partial else "complete"
            ),
        )
        if r["state"] == "Cancelled":
            r["stop_reason"] = {
                "已由新的需求替换": "replaced",
                "账号已停用": "suspended",
                "授权已撤回": "revoked",
            }.get(label, "user")
    event = dict(
        seq=r["seq"],
        kind=kind,
        label=label,
        task=tid,
        at=now,
        status=r["state"],
        task_state=t["state"],
        usage={
            "tools": r["tools"],
            "models": r["models"],
            "tokens": None
            if any(c.get("tokens") is None for c in r.get("model_calls", []))
            else r["tokens"],
        },
        **details,
    )
    return event


def save(c, r, kind, label, tid="root", **details):
    event = make_event(r, kind, label, tid, **details)
    now = event["at"]
    c.execute(
        text(
            "UPDATE runs SET state=:state,snapshot=CAST(:data AS jsonb) WHERE id=:rid"
        ),
        {"rid": r["id"], "state": r["state"], "data": json.dumps(r)},
    )
    c.execute(
        text("INSERT INTO events VALUES(:rid,:seq,CAST(:data AS jsonb))"),
        {"rid": r["id"], "seq": r["seq"], "data": json.dumps(event)},
    )

    # Keep service logs correlatable with events without serializing payloads or prompts.
    metadata = {
        key: event[key]
        for key in (
            "seq",
            "kind",
            "task",
            "status",
            "operation_id",
            "attempt",
            "tool",
            "duration_ms",
            "code",
            "error_seq",
            "backoff_ms",
            "circuit_after",
            "exception",
            "upstream_status",
            "http_status",
            "usage",
        )
        if key in event
    }
    logging.getLogger("uvicorn.error.pickbuddy").info(
        "%s", json.dumps(dict(run_id=r["id"], event_time=now, **metadata))
    )
    if kind in {"accepted", "delegate", "question"} or r["state"] in TERMINAL:
        revision(c, r)
    if kind == "question" or r["state"] in TERMINAL:
        if (
            not r.get("regenerated")
            and "memory_epoch" in r
            and (kind == "question" or r["state"] == "Completed")
        ):
            enqueue(c, r)
        view = public.snapshot(r)
        body = (
            view["question"] or (view["result"] or {}).get("text") or view["progress"]
        )
        append(c, r, "question" if kind == "question" else "result", body, view)


def lock_run(c, rid, owner=None):
    s = row(
        c,
        """SELECT s.* FROM sessions s JOIN runs r ON r.sid=s.id WHERE r.id=:rid"""
        + (" AND s.owner_id=:owner" if owner is not None else "")
        + " FOR UPDATE OF s",
        rid=rid,
        owner=owner,
    )
    r = row(c, "SELECT snapshot FROM runs WHERE id=:rid FOR UPDATE", rid=rid).snapshot
    return s, r


def update(rid, kind, label, tid="root", mutate=None, **details):
    with db.engine.begin() as c:
        s, r = lock_run(c, rid)
        if kind in ("model_start", "summary_start") and not c.scalar(
            text("""SELECT 1 FROM users
            WHERE id=:id AND enabled AND consent_version=:v AND revoked_at IS NULL"""),
            {"id": s.owner_id, "v": NOTICE},
        ):
            raise Stale()
        if (
            r["state"] in TERMINAL
            or s["current_run"] != rid
            or s["version"] != r["version"]
        ):
            raise Stale()

        if not valid(c, s.owner_id, r):
            terminate(c, r, "Cancelled", "记忆已更改，请重新提交需求")
        else:
            if mutate:
                mutate(r, r["tasks"][tid])
            if knowledge_valid(c, r):
                save(c, r, kind, label, tid, **details)
                return r
            r["result"] = None
            r["decision_hint"] = None
            terminate(c, r, "Cancelled", "依据已撤回，请重新提交需求")
    raise Stale()


def terminate(c, r, state, reason, **details):
    mark_stopped(r, state, reason)
    save(c, r, "terminal", reason, **details)


def mark_stopped(r, state, reason):
    r["state"] = state
    r["question"] = None
    for tid, t in r["tasks"].items():
        if t["state"] not in TERMINAL:
            t.update(state=state if tid == "root" else "Cancelled", ended=time.time())
    r["gaps"].append(reason)


def stop(
    rid, state="Cancelled", reason="已停止研究", *, owner=None, version=None, **details
):
    with db.engine.begin() as c:
        try:
            s, r = lock_run(c, rid, owner)
        except Missing:
            if owner is not None:
                raise
            return
        if r["state"] not in TERMINAL:
            if owner is not None and (s.current_run != rid or version != s.version):
                raise Conflict()
            terminate(c, r, state, reason, **details)
        return r
