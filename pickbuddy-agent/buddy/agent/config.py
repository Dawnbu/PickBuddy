"""Immutable shopping configurations. Provider credentials stay in the environment."""

import os
from dataclasses import asdict

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from sqlalchemy import text

from buddy.agent.harness.guard import Policy
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.llm.providers import providers
from buddy.shopping import domain as shopping

ROLES = shopping.permissions


class Role(Body):
    provider: str = "default"
    model: str = Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_./:-]+$")
    prompt: str = Field("", max_length=4000)
    tools: list[str]
    tool_limit: int | None = Field(None, ge=1)
    input_price: float | None = Field(None, ge=0, allow_inf_nan=False)
    output_price: float | None = Field(None, ge=0, allow_inf_nan=False)
    cached_price: float | None = Field(None, ge=0, allow_inf_nan=False)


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
        self.limits.pop("tokens", None)
        caps = defaults()["limits"]
        if self.limits.keys() != caps.keys() or any(
            not 1 <= self.limits[k] <= v for k, v in caps.items()
        ):
            raise ValueError()
        return self


def tariff(prefix="MODEL"):
    import math

    rates = {}
    for key in ("input_price", "output_price", "cached_price"):
        raw = os.getenv(prefix + "_" + key.upper())
        if raw:
            value = float(raw)
            if value < 0 or not math.isfinite(value):
                raise ValueError("单价应为非负有限数")
            rates[key] = value
    return rates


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
                "tool_limit": None,
                "input_price": None,
                "output_price": None,
                **tariff(),
            }
            for role, tools in ROLES.items()
        },
        "limits": {
            k: int(os.getenv("MAX_" + k.upper(), v))
            for k, v in {
                "models": 24,
                "tools": 8,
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
    row.settings["limits"].pop("tokens", None)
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
