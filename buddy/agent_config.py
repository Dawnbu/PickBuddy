"""Immutable shopping configurations. Provider credentials stay in the environment."""

import os
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from sqlalchemy import text

from . import auth, operations, shopping
from . import store as db
from .accounts import Body
from .tool_guard import Policy

router = APIRouter(prefix="/api/admin/agent-configs")
ROLES = shopping.permissions


def providers():
    return {
        "default": (os.getenv("MODEL_BASE_URL", ""), os.getenv("ARK_API_KEY", "")),
        **{
            name: (
                os.getenv(f"AGENT_{name}_URL", ""),
                os.getenv(f"AGENT_{name}_KEY", ""),
            )
            for name in os.getenv("AGENT_PROVIDERS", "").split(",")
            if name.isidentifier() and name != "default"
        },
    }


class Role(Body):
    provider: str = "default"
    model: str = Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_./:-]+$")
    prompt: str = Field("", max_length=4000)
    tools: list[str]
    input_price: float | None = Field(None, ge=0, allow_inf_nan=False)
    output_price: float | None = Field(None, ge=0, allow_inf_nan=False)


TOOLS = sorted(set().union(*ROLES.values()))


def default_policies():
    policy = Policy.load()
    return {name: asdict(policy) for name in TOOLS}


class ToolPolicy(Body):
    rate: int = Field(ge=1, le=10000)
    concurrent: int = Field(ge=1, le=256)
    threshold: int = Field(ge=1, le=1000)
    cooldown: int = Field(ge=1, le=3600)
    timeout: float = Field(ge=0.01, le=300, allow_inf_nan=False)


class Settings(Body):
    tool_policies: dict[str, ToolPolicy]
    name: str = Field(min_length=1, max_length=60)
    roles: dict[str, Role]
    limits: dict[str, int]
    followups: int = Field(ge=0, le=2)

    @model_validator(mode="after")
    def valid(self):
        if self.roles.keys() != ROLES.keys() or not self.name.strip():
            raise ValueError()
        if set(self.tool_policies) != set(TOOLS):
            raise ValueError()
        for role, cfg in self.roles.items():
            if cfg.provider not in providers() or not set(cfg.tools) <= ROLES[role]:
                raise ValueError()
            if not {t for t in ROLES[role] if not t.startswith("get_")} <= set(
                cfg.tools
            ):
                raise ValueError()
            if "{" in cfg.prompt or "}" in cfg.prompt:
                raise ValueError()
        caps = defaults()["limits"]
        if self.limits.keys() != caps.keys() or any(
            not 1 <= self.limits[k] <= v for k, v in caps.items()
        ):
            raise ValueError()
        return self


def defaults():
    return {
        "name": "系统初始配置",
        "tool_policies": default_policies(),
        "roles": {
            role: {
                "model": os.getenv("MODEL_ID") or "unconfigured",
                "provider": "default",
                "prompt": "",
                "tools": sorted(tools),
                "input_price": None,
                "output_price": None,
            }
            for role, tools in ROLES.items()
        },
        "limits": {
            k: int(os.getenv("MAX_" + k.upper(), v))
            for k, v in {
                "models": 24,
                "tools": 8,
                "tokens": 60000,
                "seconds": 180,
            }.items()
        },
        "followups": 2,
    }


def active(c):
    if not c.scalar(text("SELECT 1 FROM agent_active")):
        c.execute(
            text("""INSERT INTO agent_configs(id,settings,actor,published)
            VALUES('initial',:settings,'system',true) ON CONFLICT DO NOTHING"""),
            {"settings": Jsonb(defaults())},
        )
        c.execute(
            text(
                "INSERT INTO agent_active(singleton,config) VALUES(true,'initial') ON CONFLICT DO NOTHING"
            )
        )
    row = db.row(
        c,
        "SELECT config, version, settings FROM agent_active JOIN agent_configs ON config=id",
    )
    row.settings.setdefault("tool_policies", default_policies())
    return row


def live_policies():
    with db.engine.connect() as c:
        row = c.execute(
            text(
                "SELECT config,settings->'tool_policies' AS policies FROM agent_active JOIN agent_configs ON config=id"
            )
        ).first()
    return (
        (row.config, row.policies or default_policies())
        if row
        else ("initial", default_policies())
    )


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
            item["settings"].setdefault("tool_policies", default_policies())
        else:
            item["settings"] = {"name": item["settings"]["name"]}
    return {
        "active": current.config,
        "version": current.version,
        "configs": configs,
        "providers": {k: bool(url and key) for k, (url, key) in providers().items()},
        "limits": defaults()["limits"],
        "tools": {k: sorted(v) for k, v in ROLES.items()},
        "instructions": {
            k: shopping.instruction(k, {"catalog": {"batch": "demo01"}}) for k in ROLES
        }
        if editable
        else {},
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
            from .agent_trials import publishable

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
