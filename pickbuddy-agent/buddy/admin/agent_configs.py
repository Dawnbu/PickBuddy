from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field
from sqlalchemy import text

from buddy.admin import auth, operations
from buddy.agent.config import (
    ROLES,
    Settings,
    active,
    default_policies,
    defaults,
)
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.evaluation.agent.publication import publishable
from buddy.llm.providers import providers
from buddy.shopping import domain as shopping

router = APIRouter(prefix="/api/admin/agent-configs")


@router.get("")
def listing(session: auth.Admin):
    with db.engine.begin() as c:
        current = active(c)
        configs = [
            dict(row)
            for row in c.execute(
                text("SELECT * FROM agent_configs ORDER BY created_at DESC")
            ).mappings()
        ]
    editable = session["sensitive"] and session["role"] != "viewer"
    for item in configs:
        if editable:
            item["settings"]["limits"].pop("tokens", None)
            item["settings"].setdefault("tool_policies", default_policies())
        else:
            item["settings"] = {"name": item["settings"]["name"]}

    def instruction(role):
        if isinstance(session, auth.GatewayAdmin):
            from market import planning

            return planning.instruction(role)
        return shopping.instruction(role, {"catalog": {"batch": "demo01"}})

    return {
        "active": current.config,
        "version": current.version,
        "configs": configs,
        "providers": {k: bool(url and key) for k, (url, key) in providers().items()},
        "limits": defaults()["limits"],
        "tools": {k: sorted(v) for k, v in ROLES.items()},
        "instructions": {k: instruction(k) for k in ROLES} if editable else {},
    }


@router.post("")
def save(body: Settings, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    key = db.uid()
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        c.execute(
            text(
                "INSERT INTO agent_configs(id,settings,actor) VALUES(:id,:settings,:actor)"
            ),
            {
                "id": key,
                "settings": Jsonb(body.model_dump()),
                "actor": session["username"],
            },
        )
        operations.audit(c, session["username"], "agent.draft", key)
    return {"id": key}


class Release(Body):
    version: int
    reason: str = Field(min_length=1, max_length=500)
    trial: str = ""


@router.post("/{key}/{action}")
def release(
    key: str, action: Literal["publish", "rollback"], body: Release, session: auth.Admin
):
    auth.require(session, "publisher", sensitive=True)
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        old = db.row(c, "SELECT * FROM agent_active FOR UPDATE")
        operations.check(old.version == body.version and old.config != key)
        target = db.row(c, "SELECT * FROM agent_configs WHERE id=:id", id=key)
        if any(
            not all(providers().get(role["provider"], ("", "")))
            for role in target.settings["roles"].values()
        ):
            raise HTTPException(409, "服务凭据未就绪")
        if action == "rollback":
            operations.check(target.published)
        else:
            trial = db.row(c, "SELECT * FROM agent_trials WHERE id=:id", id=body.trial)
            if not publishable(trial, old.config, key):
                raise HTTPException(409, "需要当前版与候选版完整且无阻断的真实模型对照")
        c.execute(
            text("UPDATE agent_configs SET published=true WHERE id=:id"), {"id": key}
        )
        c.execute(
            text("UPDATE agent_active SET config=:id,version=version+1"), {"id": key}
        )
        operations.audit(
            c,
            session["username"],
            "agent." + action,
            key,
            reason=operations.required(body.reason),
            before={"config": old.config},
            after={"config": key, "trial": body.trial},
        )
    return {"ok": True}
