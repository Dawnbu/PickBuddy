"""Online shopping for normal chat. Persist run metadata, never web evidence."""

import asyncio
from types import SimpleNamespace

from sqlalchemy import text

from buddy.agent.runtime import Runtime
from buddy.agent.transient import Transient
from buddy.chat import runs
from buddy.core import database as db
from buddy.llm import client
from buddy.shopping import domain as shopping
from buddy.shopping.live import engine

# Response hand-off only. Access requires the existing owner-checked run or message view.
_answers = {}


def attach(view):
    if (
        view
        and view.get("batch") == "web"
        and view["status"] in {"Completed", "Failed"}
    ):
        answer = _answers.get(view["run_id"])
        if answer:
            view["web"] = answer
            view["result"] = {"text": answer["answer"], "refs": [], "recommend": []}
    return view


def checkpoint(state):
    # Keep tracking data for diagnostics, not tool payloads, model actions or summaries.
    keys = (
        "state",
        "models",
        "tools",
        "tokens",
        "model_calls",
        "estimated",
        "batches",
        "mode",
        "elapsed",
        "clock",
        "gaps",
        "question",
        "memory_ready",
        "memory_used",
        "memory_refs",
        "memory_candidates",
        "memory_command",
        "summary",
        "summarized_through",
    )
    data = {key: state[key] for key in keys if key in state}
    data["tasks"] = {}
    for key, t in state["tasks"].items():
        item = runs.task(t["role"], state["input"] if key == "root" else t["role"])
        item.update(
            {
                k: t[k]
                for k in (
                    "state",
                    "attempt",
                    "started",
                    "ended",
                    "batch",
                    "parent",
                    "children",
                    "tool_count",
                    "inflight",
                )
                if k in t
            }
        )
        data["tasks"][key] = item
    if state.get("question"):
        data["tasks"]["root"]["observations"] = [{"question": state["question"]}]
    if state["result"]:
        data["result"] = (
            state["result"]
            if state.get("memory_command")
            else {
                "text": "联网结果已过期，请重新生成以获取最新资料。",
                "refs": [],
                "recommend": [],
            }
        )
    return data


class ChatStore(Transient):
    def __init__(self, state):
        self.state = state
        self.trace = []
        self.progress = lambda _: None

    def check(self):
        with db.engine.connect() as c:
            allowed = c.scalar(
                text("""SELECT 1 FROM sessions s JOIN users u ON s.owner_id=u.id
                JOIN runs r ON s.current_run=r.id WHERE r.id=:rid AND s.version=:version
                AND r.state IN ('Running','WaitingChildren') AND u.enabled
                AND u.consent_version=:notice AND u.revoked_at IS NULL"""),
                {
                    "rid": self.state["id"],
                    "version": self.state["version"],
                    "notice": db.NOTICE,
                },
            )
        if not allowed:
            raise db.Stale()

    def update(self, rid, kind, label, tid="root", mutate=None, **details):
        # The same session lock guards cancellation, quota changes and trace publication.
        def project(snapshot, task):
            if mutate:
                mutate(self.state, self.state["tasks"][tid])
            data = checkpoint(self.state)
            for key, item in data["tasks"].items():
                for field in (
                    "serial",
                    "operation",
                    "op_start",
                    "op_attempt",
                    "source",
                    "last_error",
                ):
                    if field in snapshot["tasks"].get(key, {}):
                        item[field] = snapshot["tasks"][key][field]
            snapshot.update(data)
            if "summarize" not in self.state:
                snapshot.pop("summarize", None)

        safe = {k: v for k, v in details.items() if k not in ("args", "request_id")}
        runs.update(rid, kind, label, tid, project, **safe)
        return super().update(rid, kind, label, tid, None, **safe)

    def stop(self, rid, state, reason, **details):
        super().stop(rid, state, reason, **details)
        runs.stop(rid, state, reason, **details)


class ChatRuntime(Runtime):
    def __init__(self, complete=client.complete, *, local_sources=False):
        self.online = not local_sources
        super().__init__(shopping, complete)

    async def run(self, rid):
        try:
            state = runs.read(rid)
            if state["state"] in db.TERMINAL or state["state"] == "WaitingUser":
                return
            if bool(state.get("online")) != self.online:
                runs.stop(rid, "Failed", "服务已切换数据来源，请重新生成")
                return
            if not self.online:
                await super().run(rid)
                return
            if state["state"] != "Pending":
                runs.stop(rid, "Failed", "上次查询已中断，请重新生成以联网核实")
                return
            if state.get("memory_command"):
                await super().run(rid)
                return
            store = ChatStore(state)
            body = SimpleNamespace(
                request_id=rid,
                text=state["input"],
                platforms=[],
                allow_search=state.get("allow_search", True),
            )
            with db.engine.connect() as c:
                owner = c.scalar(
                    text("SELECT owner_id FROM sessions WHERE id=:sid"),
                    {"sid": state["sid"]},
                )
            response = await engine.run_online(
                body, store, self.gates, self.complete, owner=owner
            )
            if state["state"] in ("Completed", "Failed"):
                _answers[rid] = response
                asyncio.get_running_loop().call_later(300, _answers.pop, rid, None)
        except (db.Missing, db.Stale):
            return
        finally:
            if self.running.get(rid) is asyncio.current_task():
                self.running.pop(rid, None)
