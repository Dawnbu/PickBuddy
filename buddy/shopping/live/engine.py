"""Run an online shopping request with the supplied state store."""

from buddy.agent.harness import usage
from buddy.agent.runtime import Runtime
from buddy.agent.transient import Transient
from buddy.llm import client
from buddy.shopping.sources import ToolManager

from .domain import LiveShopping


async def execute(uid, body, settings, gates, check, progress, *, complete=None):
    rid = body.request_id
    store = Transient(rid, body.text, LiveShopping.ROOT, settings, check, progress)
    state = store.state
    if body.profile.id:
        state["profile"] = {
            "owner": uid,
            "id": body.profile.id,
            "version": body.profile.version,
        }
    result = await run_online(
        body, store, gates, complete or client.complete, owner=uid
    )
    check()
    return result


async def run_online(body, store, gates, complete, *, owner=None):
    state = store.state
    rid = state["id"]
    manager = ToolManager.for_run(body, store, gates, owner)
    domain = LiveShopping(body, manager)
    runtime = Runtime(domain, complete or client.complete, store=store, gates=gates)
    await runtime.run(rid)
    answer = state["result"] or state.get("question")
    if not answer:
        if any(event.get("code") == "INVALID_REFERENCE" for event in store.trace):
            answer = "模型结论没有通过引用核验。请核对下方来源，暂时无法给出可靠推荐。"
        elif state.get("batches") and not state["evidence"]:
            answer = "未取得可核实的资料，暂时无法给出可靠结论。请查看各站点查询状态。"
        else:
            answer = "所选模型或工具未能完成判断，请核对授权、配置和来源。"
    return {
        "answer": answer,
        "clarify": state["state"] == "WaitingUser",
        "sources": list(state["evidence"].values()),
        "coverage": manager.coverage,
        "trace": store.trace,
        **usage.details(state),
    }
