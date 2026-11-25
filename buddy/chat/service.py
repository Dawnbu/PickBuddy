import hashlib
import json
import os
import time

from sqlalchemy import text

from buddy.agent.config import active
from buddy.chat.answers import revise
from buddy.chat.runs import append, owned, save, task, terminate
from buddy.community import posts as community
from buddy.core import database as db
from buddy.core.database import NOTICE, TERMINAL, Conflict, row, uid
from buddy.llm import profiles
from buddy.memory.policy import prepare
from buddy.memory.short_term import inherit
from buddy.shopping import catalog as local_catalog
from buddy.shopping import domain as shopping
from buddy.shopping import requirements


def new_session(owner, key, choice=None):
    with db.engine.begin() as c:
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


class NoConsent(Exception):
    pass


def submit(sid, msg, initial, owner, *, online=False):
    digest = hashlib.sha256(
        json.dumps(
            msg.model_dump(
                exclude={
                    k
                    for k in (
                        "ignore_memory",
                        "article",
                        "selection",
                        "target",
                        "allow_search",
                    )
                    if getattr(msg, k, None) is None
                }
            ),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with db.engine.begin() as c:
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
            msg.text = requirements.describe(msg.changes)

        if msg.reply_to:
            if prev != msg.reply_to or old["state"] != "WaitingUser":
                raise Conflict()
            if not online and old.get("online"):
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
                model_calls=[],
                elapsed=0,
                clock=time.time(),
                created=time.time(),
                trace_version=3,
                model=os.getenv("MODEL_ID"),
                question=None,
                gaps=[],
                result=None,
                evidence={},
                **initial(old if not online or (old and old.get("online")) else None),
            )
            c.execute(
                text("INSERT INTO runs VALUES(:rid,:sid,'Pending','{}')"),
                {"rid": r["id"], "sid": sid},
            )
        if not msg.reply_to:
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
                chosen = profiles.owned(c, owner, s.profile_id, s.profile_version)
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

        if online:
            if not r.get("online") and msg.reply_to:
                r.update(initial(None))
                r.pop("catalog", None)
                r.update(
                    tasks={"root": task(shopping.ROOT, r["input"])},
                    evidence={},
                    batches=0,
                )
            r.update(online=True, allow_search=msg.allow_search is not False, cache={})
            if old and not old.get("online"):
                # Preserve the user's question for follow-ups without copying legacy answers.
                r["recent"] = [{"提问": old["input"], "回答": ""}]
                old = None
        else:
            if old and old.get("online"):
                r.update(initial(None))
                old = None
            local_catalog.bind(c, r, old, r["input"] if original else msg.text)
        prepare(c, owner, r, old, msg)
        if r.get("memory_command") or (online and msg.kind != "edit_needs"):
            r["delta"] = {"kind": msg.kind, "text": msg.text, "changes": {}}
            r["locked"] = False
        else:
            if original:
                for question, _ in r["dialogue"]:
                    requirements.apply_input(
                        r, msg.model_copy(update={"kind": "message", "text": question})
                    )
            requirements.apply_input(r, msg)

        if not msg.reply_to:
            inherit(c, owner, r, old, original)
        append(c, r, msg.kind, msg.text)
        c.execute(
            text("""UPDATE sessions SET current_run=:rid,version=:v,last_message_at=now(),
            title=CASE WHEN version=0 AND title_version=0 THEN :title ELSE title END WHERE id=:sid"""),
            {
                "rid": r["id"],
                "v": ver,
                "sid": sid,
                "title": requirements.title(msg.text),
            },
        )
        c.execute(
            text("INSERT INTO receipts VALUES(:sid,:k,:d,:rid,:v)"),
            {"sid": sid, "k": msg.request_id, "d": digest, "rid": r["id"], "v": ver},
        )
        # Internal checkpoints live only in the run snapshot. No raw model response or credentials.
        if (
            online
            or r.get("profile")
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
