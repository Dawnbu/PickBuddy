"""Request-scoped run storage for the standard Runtime. No persistence or replay."""

import time

from buddy.chat.runs import task


class Transient:
    def __init__(self, rid, goal, role, settings, check, progress):
        self.check = check
        self.progress = progress
        self.trace = []
        self.state = {
            "id": rid,
            "input": goal,
            "agent": settings,
            "state": "Pending",
            "elapsed": 0,
            "clock": time.time(),
            "tasks": {"root": task(role, goal)},
            "gaps": [],
            "tools": 0,
            "tokens": 0,
            "models": 0,
            "batches": 0,
            "model_calls": [],
            "evidence": {},
            "needs": {},
            "result": None,
        }

    def read(self, rid):
        return self.state

    def update(self, rid, kind, label, tid="root", mutate=None, **details):
        if kind in {"model_start", "tool_start"}:
            self.check()
        r = self.state
        t = r["tasks"][tid]
        if mutate:
            mutate(r, t)
        self.trace.append(
            {
                "kind": kind,
                "task": tid,
                "role": t["role"],
                "batch": r["batches"],
                **{
                    k: details[k]
                    for k in (
                        "action",
                        "code",
                        "tool",
                        "ids",
                        "depth",
                        "hits",
                        "summary_status",
                        "recent_turns",
                        "summary_chars",
                    )
                    if k in details
                },
            }
        )
        if kind == "model_start":
            role = "Research Agent" if t["role"] == "Review Search" else t["role"]
            self.progress(
                role + " · " + ("正在核对证据" if t["observations"] else "正在规划任务")
            )
        else:
            self.progress(label)
        return r

    def stop(self, rid, state, reason, **details):
        self.state["state"] = state
        self.state["gaps"].append(reason)
        self.trace.append({"kind": "stop", "code": details.get("code")})
