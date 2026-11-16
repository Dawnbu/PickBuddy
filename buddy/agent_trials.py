"""Run one isolated shopping task at a time. Never load personal credentials."""

import asyncio
import json
import logging
import subprocess
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field
from sqlalchemy import text

from . import agent_config, auth, bad_cases, operations
from . import store as db
from .accounts import Body

router = APIRouter(prefix="/api/admin/agent-trials")
SUITE = "shopping-v2"


class Trial(Body):
    baseline: str
    candidate: str = ""
    sample: str = ""
    live: bool = False
    confirm: bool = False
    call_limit: int = Field(0, ge=0, le=12000)


def plan_for(c, body):
    from .agent_eval import CASES

    keys = [body.baseline] + ([body.candidate] if body.candidate else [])
    scripts = (
        bad_cases.scripts(c, body.sample)
        if body.sample == "regression" or body.sample.startswith("bc-")
        else {}
    )
    if len(set(keys)) != len(keys) or (
        body.sample and not scripts and body.sample not in CASES
    ):
        raise HTTPException(422, "请检查题号和配置版本")
    cases = list(scripts) or ([body.sample] if body.sample else list(CASES))
    configs = {
        key: db.row(
            c, "SELECT settings FROM agent_configs WHERE id=:key", key=key
        ).settings
        for key in keys
    }
    if body.live and any(
        not all(agent_config.providers().get(r["provider"], ("", "")))
        for cfg in configs.values()
        for r in cfg["roles"].values()
    ):
        raise HTTPException(409, "有模型服务未配置凭据")
    maximum = sum(cfg["limits"]["models"] for cfg in configs.values()) * sum(
        len(scripts[k]["turns"]) if scripts else 3 if k == "decision" else 2
        for k in cases
    )
    return {
        "keys": keys,
        "cases": cases,
        "live": body.live,
        "suite": bad_cases.SUITE if scripts else SUITE,
        "scripts": scripts,
        "max_calls": maximum if body.live else 0,
        "limit": body.call_limit,
        "used": 0,
    }


@router.post("/estimate")
def estimate(body: Trial, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.connect() as c:
        plan = plan_for(c, body)
        plan.pop("scripts")
        return plan


@router.post("")
def launch(body: Trial, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        plan = plan_for(c, body)
        scripts = plan.pop("scripts")
        if body.live and (not body.confirm or not body.call_limit):
            raise HTTPException(422, "请明确确认云端费用并设置调用上限")
        key = db.uid()
        c.execute(
            text("""INSERT INTO agent_trials(id,actor,plan,state,scripts)
                 VALUES(:key,:actor,:plan,'queued',:scripts)"""),
            {
                "key": key,
                "plan": Jsonb(plan),
                "actor": session["username"],
                "scripts": Jsonb(scripts),
            },
        )
        operations.audit(c, session["username"], "agent.evaluate", key, after=plan)
        return {"id": key}


@router.get("")
def listing(session: auth.Admin):
    from .agent_eval import CASES

    with db.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT id,actor,created_at,state,error,plan
            FROM agent_trials ORDER BY created_at DESC LIMIT 50""")
            )
            .mappings()
            .all()
        )
        regression = (
            {
                "bc-" + item.id: item.category + " · " + item.id[:7]
                for item in c.execute(
                    text(
                        "SELECT id,category FROM bad_cases WHERE script IS NOT NULL ORDER BY created_at"
                    )
                )
            }
            if session["sensitive"] and session["role"] in {"operator", "owner"}
            else {}
        )
    return {"items": rows, "cases": CASES, "regression": regression}


def reports(row):
    from .agent_eval import report

    result = {
        key: report(row.results.get(key, {}), len(row.plan["cases"]))
        for key in row.plan["keys"]
    }
    if row.plan.get("interrupted"):
        for summary in result.values():
            summary["cost_per_task"] = None
    return result


def publishable(row, current, target):
    from .agent_eval import CASES

    return (
        row.state == "done"
        and row.plan["live"]
        and row.plan["suite"] == SUITE
        and row.plan["keys"] == [current, target]
        and row.plan["cases"] == list(CASES)
        and all(
            len(row.results.get(key, {}).get(code, []))
            == (3 if code == "decision" else 2)
            for key in (current, target)
            for code in CASES
        )
        and reports(row)[target]["success_rate"] == 1
    )


@router.get("/{key}")
def detail(key: str, session: auth.Admin):
    with db.engine.connect() as c:
        row = db.row(c, "SELECT * FROM agent_trials WHERE id=:id", id=key)
        results = reports(row)
        private = session["sensitive"] and session["role"] != "viewer"
        if not private:
            for r in results.values():
                r.pop("details")
        return {
            "state": row.state,
            "plan": row.plan,
            "reports": results,
            "error": row.error,
            "reviews": row.reviews if private else [],
        }


class Control(Body):
    action: Literal["pause", "resume", "review"]
    extra: int = Field(0, ge=0, le=12000)
    confirm: bool = False
    reason: str = Field("", max_length=500)
    sample: str = ""


@router.post("/{key}")
def control(key: str, body: Control, session: auth.Admin):
    auth.require(
        session, "reviewer" if body.action == "review" else "operator", sensitive=True
    )
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        row = db.row(c, "SELECT * FROM agent_trials WHERE id=:id FOR UPDATE", id=key)
        plan = row.plan
        state = row.state
        if body.action == "review":
            operations.check(body.sample in plan["cases"] and state == "done")
            row.reviews.append(
                {
                    "sample": body.sample,
                    "actor": session["username"],
                    "reason": operations.required(body.reason),
                }
            )
        elif body.action == "pause":
            operations.check(state in ("queued", "running"))
            state = "pausing" if state == "running" else "paused"
        else:
            operations.check(
                state == "paused" and plan["suite"] in (SUITE, bad_cases.SUITE)
            )
            if body.extra:
                operations.check(body.confirm and plan["limit"] + body.extra <= 12000)
                plan["limit"] += body.extra
            state = "queued"
        c.execute(
            text("""UPDATE agent_trials SET state=:state,plan=:plan,reviews=:reviews,error=''
                    WHERE id=:id"""),
            {
                "id": key,
                "state": state,
                "plan": Jsonb(plan),
                "reviews": Jsonb(row.reviews),
            },
        )
        operations.audit(
            c,
            session["username"],
            "agent." + body.action,
            key,
            reason=body.reason,
            after={"extra": body.extra},
        )
    return {"ok": True}


def process():
    with db.engine.begin() as c:
        row = (
            c.execute(
                text("""SELECT * FROM agent_trials WHERE state='queued'
                   ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if not row:
            return False
        plan = row.plan
        pending = [
            (key, case)
            for key in plan["keys"]
            for case in plan["cases"]
            if case not in row.results.get(key, {})
        ]
        key, case = pending[0]
        config = db.row(
            c, "SELECT settings FROM agent_configs WHERE id=:id", id=key
        ).settings
        script = row.scripts.get(case)
        turns_count = len(script["turns"]) if script else 3 if case == "decision" else 2
        reserve = turns_count * config["limits"]["models"] if plan["live"] else 0
        if (
            plan["suite"] != (bad_cases.SUITE if script else SUITE)
            or plan["used"] + reserve > plan["limit"]
        ):
            c.execute(
                text(
                    "UPDATE agent_trials SET state='paused',error='题集已变更或剩余调用额度不足' WHERE id=:id"
                ),
                {"id": row.id},
            )
            return True
        plan["used"] += reserve
        c.execute(
            text("UPDATE agent_trials SET state='running',plan=:plan WHERE id=:id"),
            {"id": row.id, "plan": Jsonb(plan)},
        )
    error = ""
    try:
        output = subprocess.run(
            [sys.executable, "-m", "buddy.agent_eval", "--case"],
            input=json.dumps(
                {"config": config, "case": case, "live": plan["live"], "script": script}
            ).encode(),
            capture_output=True,
            check=True,
            timeout=turns_count * config["limits"]["seconds"] + 90,
        )
        turns = json.loads(output.stdout)
        row.results.setdefault(key, {})[case] = turns
        if plan["live"]:
            plan["used"] -= reserve - sum(r.get("models", 0) for r in turns)
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        error = type(exc).__name__
        plan["interrupted"] = True
    with db.engine.begin() as c:
        state = db.row(
            c, "SELECT state FROM agent_trials WHERE id=:id FOR UPDATE", id=row.id
        ).state
        final = (
            "paused"
            if error or (state == "pausing" and len(pending) > 1)
            else ("done" if len(pending) == 1 else "queued")
        )
        c.execute(
            text("""UPDATE agent_trials SET state=:state,results=:results,plan=:plan,error=:error
             WHERE id=:id"""),
            {
                "id": row.id,
                "state": final,
                "results": Jsonb(row.results),
                "plan": Jsonb(plan),
                "error": error,
            },
        )
        if (
            final == "done"
            and plan["suite"] == bad_cases.SUITE
            and not plan.get("interrupted")
        ):
            bad_cases.finish(c, row)
    return True


async def worker():
    with db.engine.begin() as c:
        c.execute(
            text("""UPDATE agent_trials SET state='paused',error='进程曾中断，请核对用量后再继续',
             plan=plan || jsonb_build_object('interrupted',true) WHERE state IN ('running','pausing')""")
        )
    while True:
        try:
            if await asyncio.to_thread(process):
                continue
        except Exception as exc:  # noqa: BLE001 - isolate failed jobs without exposing request data.
            logging.getLogger(__name__).warning("agent trial %s", type(exc).__name__)
        await asyncio.sleep(2)
