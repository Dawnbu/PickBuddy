"""Execute the shopping loop against a private in-memory copy and recorded I/O."""

import asyncio
import json
import time
from collections import defaultdict, deque
from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy import text

from buddy.admin import auth
from buddy.agent import config as agent_config
from buddy.agent.harness.guard import ToolFault, admission, should_open
from buddy.agent.runtime import Runtime
from buddy.chat import runs
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.llm import client as model
from buddy.rag import retrieval
from buddy.shopping import domain as shopping


class Request(Body):
    candidate: str = ""


def unavailable(r):
    if r["state"] not in {"Completed", "Failed"}:
        return "仅已完成或失败的研究支持隔离重执行"
    if r.get("profile") or r.get("article") or "memory_epoch" in r:
        return "涉及个人接口、社区或记忆，仅支持事件回放"
    if not r.get("frozen"):
        return "缺少可重执行的历史现场，仅支持事件回放"
    return ""


def signature(events):
    # Compare per task. Parallel branches need not arrive in the same order.
    groups = defaultdict(list)
    for e in events:
        groups[e["task"]].append(e)
    return groups


def describe(event):
    code = event.get("code")
    if event.get("circuit_after") == "open" and not event.get("stale_generation"):
        return f"{code}（触发熔断）"
    if event.get("kind") == "retry":
        return (
            f"{code}（继续重试）" if event.get("retryable") else f"{code}（停止重试）"
        )
    return code or event.get("kind")


def difference(left, right):
    old, new = signature(left), signature(right)
    changes = []
    fields = ("kind", "action", "tool", "code", "attempt", "admission", "circuit_after")
    for tid in sorted(old.keys() | new.keys()):
        for i in range(max(len(old[tid]), len(new[tid]))):
            a = old[tid][i] if i < len(old[tid]) else {}
            b = new[tid][i] if i < len(new[tid]) else {}
            if any(a.get(k) != b.get(k) for k in fields):
                changes.append(
                    {
                        "task": tid,
                        "seq": a.get("seq"),
                        "original": describe(a),
                        "actual": describe(b),
                        "tool": a.get("tool") or b.get("tool"),
                    }
                )
                break
    return sorted(changes, key=lambda c: c["seq"] or float("inf"))


class Sandbox:
    def __init__(self, original, events):
        self.events = []
        self.missing = ""
        self.summary = original["frozen"].get("summary")
        self.models = defaultdict(deque)
        self.tools = defaultdict(deque)
        self.actions = {
            key: deque(rows) for key, rows in original["frozen"]["actions"].items()
        }
        self.outputs = {
            key: deque(o for o in task["observations"] if "tool" in o and "result" in o)
            for key, task in original["tasks"].items()
        }
        pending = {}
        for e in events:
            tid = e["task"]
            kind = e["kind"]
            if kind in {"model_start", "tool_start"}:
                pending[tid] = e
            elif e.get("admission", "").startswith("TOOL_"):
                self.tools[tid].append((e, None))
            elif tid in pending and kind in {
                "decision",
                "tool_result",
                "retry",
                "failure",
                "terminal",
                "rejected",
            }:
                begin = pending.pop(tid)
                if begin["kind"] == "model_start":
                    self.models[tid].append(e)
                else:
                    self.tools[tid].append((begin, e))

    def diverge(self, tid, message):
        if not self.missing:
            self.missing = f"{tid} · {message}"
        raise db.Stale()

    def read(self, rid):
        return deepcopy(self.state)

    def update(self, rid, kind, label, tid="root", mutate=None, **details):
        if self.missing or self.state["state"] in db.TERMINAL:
            raise db.Stale()
        # A rejected mutation must leave the previous checkpoint intact.
        r = self.read(rid)
        if mutate:
            mutate(r, r["tasks"][tid])
        self.events.append(runs.make_event(r, kind, label, tid, **details))
        self.state = r
        return self.read(rid)

    def stop(self, rid, state, reason, **details):
        if not self.missing and self.state["state"] not in db.TERMINAL:
            runs.mark_stopped(self.state, state, reason)
            self.events.append(
                runs.make_event(self.state, "terminal", reason, **details)
            )

    def model(self, tid):
        if not self.models[tid]:
            self.diverge(tid, "新路径缺少录制的模型动作")
        e = self.models[tid].popleft()
        if e["kind"] == "decision":
            if not self.actions.get(tid):
                self.diverge(tid, "模型动作不完整")
            return (
                json.dumps(self.actions[tid].popleft()),
                e.get("tokens"),
                {k: e.get(k) for k in ("input_tokens", "output_tokens")},
            )
        if e["kind"] == "retry":
            error = model.UpstreamError()
        elif e.get("source") == "model":
            error = model.ModelUnavailable("模型请求失败")
        else:
            self.diverge(tid, "模型调用中断，未记录返回")
        error.code = e["code"]
        raise error

    def tool(self, tid, action, r, record, policy):
        if not self.tools[tid]:
            self.diverge(tid, "新路径缺少录制的工具调用")
        start, end = self.tools[tid].popleft()
        if start["tool"] != action.tool or (end and start["args"] != action.args):
            self.diverge(tid, "工具或参数与录制现场不一致")
        gate = start["gate"]
        changed = policy and policy != gate["policy"]
        if changed:
            if policy["cooldown"] != gate["policy"]["cooldown"] and gate["cooldown_ms"]:
                self.diverge(tid, "冷却时间已变化，缺少其他研究的熔断起点")
            gate = dict(gate, policy=policy)
        verdict = admission(gate)
        info = {"gate": gate, "admission": verdict}
        if verdict.startswith("TOOL_"):
            raise ToolFault(verdict, info)
        if not end:
            self.diverge(tid, "原调用被拦截，没有可复用的返回")
        record(info)
        if end["kind"] == "rejected":
            raise ValueError()
        code = end.get("code")
        if (
            code == "TOOL_TIMEOUT"
            and changed
            and policy["timeout"] > start["gate"]["policy"]["timeout"]
            and end["duration_ms"] >= start["gate"]["policy"]["timeout"] * 1000
        ):
            self.diverge(tid, "历史调用已超时，无法推断延长等待后的返回")
        if (
            changed
            and policy["timeout"] < start["gate"]["policy"]["timeout"]
            and end.get("duration_ms", 0) > policy["timeout"] * 1000
        ):
            code = "TOOL_TIMEOUT"
        if code and code != "RETRIEVAL_DEGRADED":
            after = end.get("circuit_after")
            if code != "TOOL_REJECTED":
                streak = end.get("streak", gate["failures"] + 1)
                if changed:
                    after = (
                        "open"
                        if should_open(verdict == "probe", streak, policy["threshold"])
                        else "closed"
                    )
                info.update(streak=streak, circuit_after=after)
            can_retry = (
                code in {"TOOL_TIMEOUT", "TOOL_UNAVAILABLE"} and after == "closed"
            )
            raise ToolFault(code, info, can_retry)
        if end["kind"] != "tool_result" or not self.outputs.get(tid):
            self.diverge(tid, "没有完整的工具返回")
        output = self.outputs[tid].popleft()
        if (
            output["tool"] != action.tool
            or output["args"] != action.args
            or [o["id"] for o in output["result"]] != end["ids"]
        ):
            self.diverge(tid, "工具观察与原始记录不一致")
        if end.get("retrieval"):
            r["_retrieval"] = end["retrieval"]
        return deepcopy(output["result"]), end["circuit_after"]


async def execute(original, events, settings):
    reason = unavailable(original)
    if reason:
        raise HTTPException(409, reason)
    sandbox = Sandbox(original, events)
    runtime = Runtime(shopping, replay=sandbox)
    for i, seed in enumerate(original["frozen"]["inputs"]):
        if i and (sandbox.missing or sandbox.state["state"] != "WaitingUser"):
            break
        if any(
            key in seed for key in ("memory_epoch", "profile", "frozen")
        ) or seed.get("article"):
            raise HTTPException(409, "该现场不允许重执行")
        sandbox.state = deepcopy(seed)
        sandbox.state.update(agent=settings, clock=time.time())
        db_id = original["id"]
        sandbox.update(db_id, "accepted", "重执行输入")
        await runtime.run(db_id)
    result = sandbox.state
    changes = difference(events, sandbox.events)
    saved, replayed = original["result"] or {}, result.get("result") or {}
    same_result = saved == replayed
    same = all(
        original.get(k) == result.get(k) for k in ("state", "impact", "tools", "models")
    )
    return {
        "match": not sandbox.missing and not changes and same_result and same,
        "missing": sandbox.missing,
        "changes": changes,
        "same_result": same_result,
        "same_recommendations": saved.get("recommend") == replayed.get("recommend"),
        "same_references": saved.get("refs") == replayed.get("refs"),
        "status": result["state"] if not sandbox.missing else "incomplete",
        "impact": result.get("impact"),
        "tools": result["tools"],
        "models": result["models"],
        "steps": len(sandbox.events),
        "failures": [
            {"task": e["task"], "code": e["code"]}
            for e in sandbox.events
            if e.get("code")
        ],
    }


def compare(rid, body, session):

    auth.require(session, "operator", sensitive=True)
    with db.engine.connect() as c:
        row = db.row(
            c,
            """SELECT r.snapshot,u.enabled AND u.revoked_at IS NULL AND u.consent_version=:notice AS allowed
            FROM runs r JOIN sessions s ON r.sid=s.id JOIN users u ON u.id=s.owner_id WHERE r.id=:id""",
            id=rid,
            notice=db.NOTICE,
        )
        r = row.snapshot
        if not row.allowed or not retrieval.valid(c, r):
            raise HTTPException(409, "授权或资料状态已变更")
        if reason := unavailable(r):
            raise HTTPException(409, reason)
        for seed in r["frozen"]["inputs"]:
            if not retrieval.valid(c, {"evidence": seed.get("cache", {})}):
                raise HTTPException(409, "引用来源已变更")
        candidate = (
            db.row(
                c,
                "SELECT settings FROM agent_configs WHERE id=:key",
                key=body.candidate,
            ).settings
            if body.candidate
            else None
        )
        events = c.scalars(
            text("SELECT data FROM events WHERE rid=:id ORDER BY seq"), {"id": rid}
        ).all()
    if len(events) != r["seq"] or any(e["kind"] == "recovery" for e in events):
        raise HTTPException(409, "存在中断或缺失事件，仅支持历史回放")
    baseline = asyncio.run(execute(r, events, r["agent"]))
    alternative = None
    if candidate and baseline["match"]:
        candidate.setdefault("tool_policies", agent_config.default_policies())
        alternative = asyncio.run(execute(r, events, candidate))
    return {"baseline": baseline, "candidate": alternative}
