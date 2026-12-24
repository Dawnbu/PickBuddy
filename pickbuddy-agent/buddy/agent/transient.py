"""Request-scoped run storage for the standard Runtime. No persistence or replay."""

import time

from buddy.agent.harness import usage
from buddy.agent.harness.diagnostics import advice, clean
from buddy.chat.runs import make_event, mark_stopped, task

METER = set(
    "tokens input_tokens output_tokens estimated cost cached_tokens reasoning_tokens usage_source input_price output_price cached_price".split()
)
SAFE = METER | set(
    """gate admission streak stale_generation backoff_ms upstream_status action
    context_chars before_chars deduplicated roles circuit_after retryable http_status source
    code tool ids depth hits summary_status recent_turns summary_chars call error_seq
    evidence_count model_target interrupted duration_ms degraded validation""".split()
)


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
        index = t.get("model_index")
        if mutate:
            mutate(r, t)
        if index is not None and kind in {"retry", "failure", "terminal", "rejected"}:
            usage.settle(r, t, {k: v for k, v in details.items() if k in METER})
        if kind == "model_start":
            index = t.get("model_index")
            details["model_target"] = (
                "system"
                if t["role"] == "Memory Agent"
                else "personal"
                if r.get("personal")
                else r.get("model_target", "system")
            )
        r["seq"] = len(self.trace)
        event = make_event(
            r, kind, label, tid, **{k: v for k, v in details.items() if k in SAFE}
        )
        event.pop("label")
        known = [x for x in r["model_calls"] if not x.get("estimated")]
        for key in ("tokens", "cost", "input_tokens", "output_tokens"):
            values = [x[key] for x in known if x.get(key) is not None]
            event["usage"]["known_" + key] = sum(values) if values else None
            event["usage"]["missing_" + key] = len(r["model_calls"]) - len(values)
        if kind == "tool_start":
            params = details.get("args") or {}
            event["query_length"] = len(str(params.get("query", "")))
            event["requested_count"] = len(params.get("ids") or [])
        if kind == "decision" and t.get("pending"):
            from buddy.shopping.tools import permissions

            proposed = t["pending"].get("tool")
            if proposed in permissions.get(t["role"], ()):
                event["tool"] = proposed
        event.update(
            role=t["role"],
            batch=t.get("batch", r["batches"]),
            message=clean(label),
            advice=advice(details["code"]) if details.get("code") else None,
        )
        if index is not None:
            call = r["model_calls"][index]
            if kind == "model_start":
                call.update(
                    task=tid,
                    operation_id=event.get("operation_id"),
                    start_seq=event["seq"],
                    started=event["at"],
                    target=event["model_target"],
                )
            else:
                call.update(
                    end_seq=event["seq"],
                    duration_ms=event.get("duration_ms"),
                    status=details.get("code") or details.get("action") or kind,
                )
            if details.get("model"):
                call["model"] = clean(details["model"])
            event.update(model=call.get("model"), model_index=index)
        if kind == "tool_result":
            event["count"] = len(details.get("ids", []))
        self.trace.append(event)
        if kind == "model_start":
            role = "Research Agent" if t["role"] == "Review Search" else t["role"]
            self.progress(
                role + " · " + ("正在核对证据" if t["observations"] else "正在规划任务")
            )
        else:
            self.progress(label)
        return r

    def stop(self, rid, state, reason, tid="root", **details):
        mark_stopped(self.state, state, reason)
        details.setdefault("code", "INTERNAL_ERROR")
        Transient.update(self, rid, "terminal", reason, tid, **details)
