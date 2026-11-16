"""Short, synchronous PostgreSQL transactions. No network/model work inside a transaction."""

import hashlib
import json
import logging
import os
import time
from uuid import uuid4

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

from . import local_catalog, public, shopping

NOTICE = 1
load_dotenv()
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username="buddy",
        password=os.getenv("PG_PASSWORD"),
        host="127.0.0.1",
        port=55438,
        database="pickbuddy",
    ),
    pool_pre_ping=True,
)

TERMINAL = {"Completed", "Failed", "Cancelled"}


class Conflict(Exception):
    pass


class Stale(Exception):
    pass


class Missing(Exception):
    pass


def uid():
    return uuid4().hex


def row(c, sql, **kwargs):
    data = c.execute(text(sql), kwargs).mappings().first()
    if data is None:
        raise Missing()
    return data


def new_session(owner, key, choice=None):
    with engine.begin() as c:
        from . import profiles

        user = profiles.lock(c, owner)
        selected = user.default_profile if choice is None else choice.id
        if choice and selected:
            profiles.owned(c, owner, selected, choice.version)
            if not choice.confirm:
                raise Conflict()
        return dict(
            row(
                c,
                """INSERT INTO sessions(id,owner_id,create_key,created_at,profile_id,profile_version)
            SELECT :sid,u.id,:key,now(),p.id,p.version FROM users u LEFT JOIN model_profiles p
            ON p.id=:selected AND p.owner_id=u.id WHERE u.id=:owner ON CONFLICT(owner_id,create_key)
            DO UPDATE SET create_key=excluded.create_key RETURNING id AS session_id,version""",
                sid=uid(),
                selected=selected,
                owner=owner,
                key=key,
            )
        )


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
    with engine.connect() as c:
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
    with engine.connect() as c:
        return row(c, "SELECT snapshot FROM runs WHERE id=:rid", rid=rid)["snapshot"]


def events(rid, after=0):
    with engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT data FROM events WHERE rid=:rid AND seq>:seq ORDER BY seq"
                ),
                {"rid": rid, "seq": after},
            ).scalars()
        )


def active():
    with engine.connect() as c:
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
        usage={k: r[k] for k in ("tools", "models", "tokens")},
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
            from .memory_agent import enqueue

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
    with engine.begin() as c:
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
        from .knowledge import valid as knowledge_valid
        from .memory_agent import valid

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
    with engine.begin() as c:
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


class NoConsent(Exception):
    pass


def submit(sid, msg, initial, owner):
    digest = hashlib.sha256(
        json.dumps(
            msg.model_dump(
                exclude={
                    k
                    for k in ("ignore_memory", "article", "selection", "target")
                    if getattr(msg, k, None) is None
                }
            ),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with engine.begin() as c:
        user = row(c, "SELECT * FROM users WHERE id=:uid FOR UPDATE", uid=owner)
        s = owned(c, owner, sid, True)
        receipt = (
            c.execute(
                text("SELECT * FROM receipts WHERE sid=:sid AND key=:key"),
                {"sid": sid, "key": msg.request_id},
            )
            .mappings()
            .first()
        )
        if receipt:
            if receipt["digest"] != digest:
                raise Conflict("request_id")
            return receipt["rid"], None, False
        if not user.enabled or user.revoked_at or user.consent_version != NOTICE:
            raise NoConsent()
        if msg.version != s["version"]:
            raise Conflict()
        if getattr(msg, "selection", None) != s.selection and not (
            getattr(msg, "selection", None) is None
            and not s.profile_id
            and not s.selection
        ):
            raise Conflict()
        ver = s["version"] + 1
        prev = s["current_run"]
        if msg.article:
            from . import community

            community.validate_reference(c, msg, prev)
        old = (
            row(c, "SELECT snapshot FROM runs WHERE id=:rid FOR UPDATE", rid=prev)[
                "snapshot"
            ]
            if prev
            else None
        )
        original = None
        regenerate = msg.kind == "regenerate"
        if msg.target:
            from .answers import revise

            original = old
            old = revise(c, sid, original, msg)
        cancel = None
        waiting = old and old["state"] not in TERMINAL
        if (msg.kind == "replace" and not waiting) or (
            msg.kind == "message" and waiting
        ):
            raise Conflict()
        if msg.kind == "edit_needs" and not old:
            raise Conflict()
        if msg.kind == "skip":
            msg.text = "跳过本次追问，未知条件保持未知，请直接继续。"
        if msg.kind == "edit_needs":
            msg.text = shopping.describe(msg.changes)

        if msg.reply_to:
            if prev != msg.reply_to or old["state"] != "WaitingUser":
                raise Conflict()
            r = old
            r.pop("regenerated", None)
            r.setdefault("dialogue", []).append(
                [r.get("delta", {}).get("text", r["input"]), r["question"]]
            )
            if msg.kind == "skip":
                r["skipped"] = old["question"]
            r["input"] += "\n" + msg.text
            r.update(state="Pending", version=ver, question=None, clock=time.time())
            r["tasks"]["root"].update(state="Running", goal=r["input"])
        else:
            if old and old["state"] not in TERMINAL:
                terminate(c, old, "Cancelled", "已由新的需求替换")
                cancel = prev
            r = dict(
                id=uid(),
                sid=sid,
                version=ver,
                state="Pending",
                seq=0,
                input=msg.text,
                article=msg.article.model_dump() if msg.article else None,
                tasks={"root": task("Coordinator", msg.text)},
                batches=0,
                tools=0,
                models=0,
                tokens=0,
                reserved=0,
                elapsed=0,
                clock=time.time(),
                created=time.time(),
                trace_version=3,
                model=os.getenv("MODEL_ID"),
                question=None,
                gaps=[],
                result=None,
                evidence={},
                **initial(old),
            )
            c.execute(
                text("INSERT INTO runs VALUES(:rid,:sid,'Pending','{}')"),
                {"rid": r["id"], "sid": sid},
            )
        if not msg.reply_to:
            from .agent_config import active

            if original:
                r["turn"] = original.get("turn", original["id"])
                r["article"] = original.get("article")
                r["dialogue"] = original.get("dialogue", [])
                r["regenerated"] = regenerate
                if r["dialogue"]:
                    r["input"] = "\n".join([q for q, _ in r["dialogue"]] + [msg.text])
                    r["tasks"]["root"]["goal"] = r["input"]
                    r["tasks"]["root"]["observations"] = [
                        {"question": answer} for _, answer in r["dialogue"]
                    ]
                if original.get("skipped") and regenerate:
                    r["skipped"] = original["skipped"]

            config = active(c)
            r.update(
                agent=config.settings,
                agent_version=config.config,
                model=config.settings["roles"][shopping.ROOT]["model"],
            )
            if s.profile_id:
                from .profiles import owned as profile

                chosen = profile(c, owner, s.profile_id, s.profile_version)
                r.update(
                    profile={
                        "id": chosen.id,
                        "owner": owner,
                        "version": chosen.version,
                    },
                    model=chosen.model,
                )
                r["cache"] = {}
                if old and (
                    old.get("article")
                    or any("kb" in v for v in old["evidence"].values())
                ):
                    r["previous"] = ""
        from .memory_agent import prepare

        local_catalog.bind(c, r, old, r["input"] if original else msg.text)
        prepare(c, owner, r, old, msg)
        if r.get("memory_command"):
            r["delta"] = {"kind": msg.kind, "text": msg.text, "changes": {}}
            r["locked"] = False
        else:
            if original:
                for question, _ in r["dialogue"]:
                    shopping.apply_input(
                        r, msg.model_copy(update={"kind": "message", "text": question})
                    )
            shopping.apply_input(r, msg)
        from .conversation import inherit

        if not msg.reply_to:
            inherit(c, owner, r, old, original)
        append(c, r, msg.kind, msg.text)
        c.execute(
            text("""UPDATE sessions SET current_run=:rid,version=:v,last_message_at=now(),
            title=CASE WHEN version=0 AND title_version=0 THEN :title ELSE title END WHERE id=:sid"""),
            {"rid": r["id"], "v": ver, "sid": sid, "title": shopping.title(msg.text)},
        )
        c.execute(
            text("INSERT INTO receipts VALUES(:sid,:k,:d,:rid,:v)"),
            {"sid": sid, "k": msg.request_id, "d": digest, "rid": r["id"], "v": ver},
        )
        # Internal checkpoints live only in the run snapshot. No raw model response or credentials.
        if (
            r.get("profile")
            or "memory_epoch" in r
            or r.get("article")
            or r.get("memory_command")
        ):
            r.pop("frozen", None)
        elif not msg.reply_to or "frozen" in r:
            frozen = r.setdefault("frozen", {"inputs": [], "actions": {}})
            frozen["inputs"].append(
                {k: v for k, v in r.items() if k not in {"agent", "frozen", "profile"}}
            )
        save(c, r, "accepted", "正在理解你的需求")
        return r["id"], cancel, True
