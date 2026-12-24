"""A lead is a reference, not a copy of someone's conversation. Only reviewed fixtures run."""

import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from sqlalchemy import text

from buddy.admin import auth, operations
from buddy.agent import config as agent_config
from buddy.agent.harness import diagnostics
from buddy.core import database as db
from buddy.core.schemas import Body

router = APIRouter(prefix="/api/admin/bad-cases")
SUITE = "regression-v1"
CATEGORIES = [
    "需求理解",
    "上下文丢失",
    "记忆使用",
    "工具调用",
    "检索与证据",
    "推荐决策",
    "事实错误",
    "其他",
]


class Step(Body):
    question: str = Field(min_length=1, max_length=600)
    recommend: str = Field("", max_length=100)
    forbid: str = Field("", max_length=100)
    budget: int | None = Field(None, ge=0, le=10000000)
    fact: str = Field("", max_length=100)
    evidence: str = Field("", max_length=100)
    tools: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def valid(self):
        if not self.question.strip() or any(
            x.strip() != x
            for x in (self.recommend, self.forbid, self.evidence, self.fact)
        ):
            raise ValueError()
        if not any(
            [
                self.recommend,
                self.forbid,
                self.budget is not None,
                self.fact,
                self.evidence,
                self.tools,
            ]
        ):
            raise ValueError()
        if (
            self.forbid
            and self.recommend == self.forbid
            or not set(self.tools) <= set(agent_config.TOOLS)
        ):
            raise ValueError()
        for v in (self.question, self.fact, self.recommend, self.forbid, self.evidence):
            if diagnostics.clean(v) != v or "://" in v:
                raise ValueError()
        return self


class Script(Body):
    catalog: Literal["demo01", "legacy"]
    turns: list[Step] = Field(min_length=1, max_length=12)


class Change(Body):
    action: Literal["trace", "trial", "dismiss", "approve"]
    key: str = Field(min_length=1, max_length=64)
    sample: str = ""
    category: str = ""
    script: Script | None = None
    reviewed: bool = False


def collect(c, kind, actor, rid=None, source=None):
    return db.row(
        c,
        """INSERT INTO bad_cases(id,source,kind,rid,actor)
         VALUES(:id,:source,:kind,:rid,:actor) ON CONFLICT(source) DO UPDATE SET
         kind=CASE WHEN excluded.kind='trace' THEN 'trace' ELSE bad_cases.kind END RETURNING id""",
        id=db.uid(),
        source=source or "run:" + rid,
        kind=kind,
        rid=rid,
        actor=actor,
    ).id


def feedback(c, mid):
    rid = c.scalar(text("SELECT rid FROM messages WHERE id=:id"), {"id": mid})
    if c.scalar(
        text("""SELECT 1 FROM messages m WHERE rid=:rid AND (
        EXISTS(SELECT 1 FROM ratings WHERE message_id=m.id AND NOT helpful)
        OR EXISTS(SELECT 1 FROM corrections WHERE message_id=m.id))"""),
        {"rid": rid},
    ):
        collect(c, "feedback", "system", rid)
    else:
        c.execute(
            text(
                "DELETE FROM bad_cases WHERE rid=:rid AND kind='feedback' AND state='pending'"
            ),
            {"rid": rid},
        )


@router.get("")
def listing(session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT id,kind,rid,category,state,script,outcome,report,created_at,
              CASE WHEN kind='trial' THEN source END AS trial_source FROM bad_cases
              WHERE rid IS NOT NULL OR kind='trial' OR script IS NOT NULL ORDER BY created_at DESC""")
            )
            .mappings()
            .all()
        )
    return {"items": rows, "categories": CATEGORIES}


@router.post("")
def change(body: Change, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    actor = session["username"]
    with db.engine.begin() as c:
        auth.validate(c, session, writing=True)
        if body.action == "trace":
            sql = (
                "SELECT state FROM trace WHERE rid=:id"
                if isinstance(session, auth.GatewayAdmin)
                else "SELECT state FROM runs WHERE id=:id"
            )
            run = db.row(c, sql, id=body.key)
            operations.check(run.state in db.TERMINAL)
            key = collect(c, "trace", actor, body.key)
        elif body.action == "trial":
            trial = db.row(
                c, "SELECT state,results FROM agent_trials WHERE id=:id", id=body.key
            )
            operations.check(
                trial.state == "done"
                and any(
                    t["failures"]
                    for result in trial.results.values()
                    for t in result.get(body.sample, [])
                )
            )
            key = collect(c, "trial", actor, source=body.key + ":" + body.sample)
        else:
            key = body.key
            row = db.row(c, "SELECT * FROM bad_cases WHERE id=:id FOR UPDATE", id=key)
            operations.check(
                row.state == "pending" and (row.rid or row.kind == "trial")
            )
            script = None
            if body.action == "approve":
                if (
                    not body.reviewed
                    or not body.script
                    or body.category not in CATEGORIES
                ):
                    raise HTTPException(422, "请核对分类、模拟题目并确认已脱敏")
                script = Jsonb(body.script.model_dump())
            c.execute(
                text(
                    """UPDATE bad_cases SET state=:state,category=:category,script=:script, actor=:actor WHERE id=:id"""
                ),
                {
                    "id": key,
                    "state": "ready" if script else "dismissed",
                    "category": body.category if script else "",
                    "script": script,
                    "actor": actor,
                },
            )
        operations.audit(
            c, actor, "badcase." + body.action, key, after={"action": body.action}
        )
    return {"id": key}


def scripts(c, sample):
    rows = c.execute(
        text("""SELECT id,script FROM bad_cases WHERE script IS NOT NULL
        AND (:sample='regression' OR 'bc-'||id=:sample) ORDER BY created_at"""),
        {"sample": sample},
    ).all()
    if not rows:
        raise HTTPException(422, "没有可执行的回归题")
    return {"bc-" + row.id: row.script for row in rows}


def finish(c, row):
    plan = row.plan
    for code in plan["cases"]:
        turns = row.results[plan["keys"][-1]][code]
        passed = bool(turns) and all(not t["failures"] for t in turns)
        c.execute(
            text("""UPDATE bad_cases SET
            outcome=:outcome,report=:report,
            state=CASE WHEN NOT :live THEN state WHEN :passed THEN 'fixed'
                  WHEN state IN ('fixed','regressed') THEN 'regressed' ELSE 'failing' END
            WHERE id=:id AND (report IS NULL OR
                 (SELECT created_at FROM agent_trials WHERE id=report)<=:created)"""),
            {
                "outcome": ("真实" if plan["live"] else "模拟")
                + ("通过" if passed else "失败"),
                "report": row.id,
                "id": code[3:],
                "live": plan["live"],
                "passed": passed,
                "created": row.created_at,
            },
        )


def grade(view, step, events):
    result = view.get("result") or {}
    picks = result.get("recommend", [])
    answer = result.get("text", "")
    evidence = [view["evidence"][key] for key in result.get("refs", [])]
    cards = {c["spec"]: c for c in view["cards"]}
    expected = step["recommend"]
    failures = []
    if view["status"] != "Completed" or not result:
        failures.append("未完成")
    if expected and picks != ([] if expected == "-" else [expected]):
        failures.append("推荐不符合预期")
    if step["forbid"] in picks:
        failures.append("命中禁止推荐规格")
    budget = step["budget"]
    if budget is not None and (
        view["needs"].get("budget") != budget
        or any(
            cards.get(s, {}).get("total") is None or cards[s]["total"] > budget * 100
            for s in picks
        )
    ):
        failures.append("预算未保留或推荐超预算")
    fact = step["fact"]
    # Do not accept a quoted 1999元 when the expected price is 999元.
    if fact and not re.search(
        (r"(?<![\d.])" if fact[0].isdigit() else "")
        + re.escape(fact)
        + (r"(?![\d.])" if fact[-1].isdigit() else ""),
        answer,
    ):
        failures.append("缺少预期事实")
    if step["evidence"] and not any(e["spec"] == step["evidence"] for e in evidence):
        failures.append("缺少指定规格引用")
    used = {e["tool"] for e in events if e["kind"] == "tool_result"}
    if set(step["tools"]) - used:
        failures.append("缺少必要工具返回")
    labels = [step["fact"]]
    if budget is not None:
        labels.append(f"预算 {budget} 元")
    if step["forbid"]:
        labels.append("排除 " + step["forbid"])
    if step["evidence"]:
        labels.append("引用 " + step["evidence"])
    return {
        "status": view["status"],
        "question": step["question"],
        "expected": [[expected] if expected else [], " ".join(labels)],
        "actual": [picks, answer],
        "refs": evidence,
        "failures": failures,
    }
