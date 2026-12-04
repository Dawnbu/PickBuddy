"""Offline decision checks. Run python -m buddy.evaluation.agent.runner in a separate process."""

import asyncio
import json
import sys
import time
from functools import partial

from psycopg.types.json import Jsonb
from sqlalchemy import text

from buddy.agent.runtime import Runtime
from buddy.chat import presentation as public
from buddy.chat import runs, schemas
from buddy.chat import service as chat_service
from buddy.core import database as store
from buddy.evaluation import bad_cases
from buddy.evaluation.agent.scoring import (
    PRICES,
    cost,
    grade,
    report,
    steps,
    trajectory,
)
from buddy.evaluation.sandbox import sandbox
from buddy.llm import client as model
from buddy.memory import long_term as memory
from buddy.shopping import domain as shopping
from buddy.shopping import requirements


async def run(complete, codes=None, config=None, script=None):
    tasks = {}
    with sandbox(
        [], legacy=script["catalog"] == "legacy" if script else codes == ["decision"]
    ):
        if config:
            with store.engine.begin() as c:
                c.execute(
                    text(
                        "INSERT INTO agent_configs(id,settings,actor) VALUES('trial',:config,'benchmark')"
                    ),
                    {"config": Jsonb(config)},
                )
                c.execute(
                    text(
                        "INSERT INTO agent_active(singleton,config) VALUES(true,'trial')"
                    )
                )
        runtime = Runtime(shopping, complete)
        for code in codes or PRICES:
            if code == "decision":
                memory.configure(
                    memory.Settings(enabled=True, version=0, request_id="enable"),
                    "benchmark",
                )
                memory.add(
                    memory.Add(
                        version=memory.overview("benchmark")["version"],
                        request_id="add",
                        fact="不接受入耳式",
                        strength="hard",
                    ),
                    "benchmark",
                )
            sid = chat_service.new_session("benchmark", store.uid())["session_id"]
            tasks[code] = []
            inputs = (
                (
                    (s["question"], None, None, [(tool, ()) for tool in s["tools"]])
                    for s in script["turns"]
                )
                if script
                else steps(code)
            )
            for version, (question, spec, yuan, expected) in enumerate(inputs):
                if version and tasks[code][-1]["status"] != "Completed":
                    tasks[code].append(
                        dict(
                            status="Skipped",
                            failures=["前轮未完成"],
                            ms=0,
                            cost=0,
                            question=question,
                            **trajectory([], expected),
                        )
                    )
                    continue
                msg = schemas.Message(
                    request_id=store.uid(),
                    version=version,
                    text=question,
                )
                started = time.perf_counter()
                rid = chat_service.submit(
                    sid, msg, lambda old: requirements.initial(old, "base"), "benchmark"
                )[0]
                await runtime.run(rid)
                snapshot = runs.read(rid)
                view = public.snapshot(snapshot)
                ms = round((time.perf_counter() - started) * 1000)
                events = runs.events(rid)
                row = (
                    bad_cases.grade(view, script["turns"][version], events)
                    if script
                    else grade(view, spec, yuan)
                )
                if code == "decision" and (
                    not view["needs"]["no_in_ear"]
                    or (version == 0 and not view["memory_used"])
                ):
                    row["failures"].append("未保留本人非入耳偏好")
                row.update(
                    trajectory(events, expected, names_only=bool(script)),
                    question=question,
                    ms=ms,
                    models=snapshot["models"],
                    cost=cost(events, snapshot) if complete is model.complete else 0,
                )
                tasks[code].append(row)
    return report(tasks)


async def simulated(system, ctx, *, choose=min):
    """Two controls share all tool actions. Only the final price preference changes."""

    def action(kind="FINISH", **data):
        return json.dumps({"action": kind, **data}), 100

    if "移出窗口" in ctx:
        return json.dumps({"summary": "模拟选购历史，沿用本次最新条件"}), 100

    history = ctx["已执行"]
    if "品类" not in ctx:
        if shopping.ROOT in system:
            if not history:
                if "大风" in ctx["任务"]:
                    return action(
                        "DELEGATE", mode="review", jobs={shopping.REVIEW: "大风"}
                    )
                if ctx["需求"]["budget"] == 600:
                    return action(
                        "DELEGATE", mode="product", jobs={shopping.PRODUCT: "核价"}
                    )
                return action(
                    "DELEGATE", jobs={shopping.PRODUCT: "核价", shopping.REVIEW: "通话"}
                )
            evidence = ctx["已有证据"]
            reviews = [e for e in evidence if "scene" in e]
            if "大风" in ctx["任务"]:
                found = any(
                    e["scene"] == "户外通话" and e["spec"] == "B" for e in reviews
                )
                return action(
                    text="有" if found else "未知", refs=[e["id"] for e in reviews]
                )
            cards = [c for c in ctx["已核价"] if c["筛选"] == "符合"]
            prices = [c["到手价分"] // 100 for c in cards]
            if not prices:
                return action(
                    text="无匹配", refs=[e["id"] for e in evidence if "total" in e]
                )
            if len(prices) == 2:
                prices.append(abs(prices[0] - prices[1]))
                reply = "、".join(map(str, prices))
            else:
                reply = f"{prices[0]}元"
            supported = {e["spec"] for e in reviews if e["scene"] == "户外通话"}
            pick = next((c for c in cards if c["规格"] in supported), cards[0])
            return action(
                text=reply,
                refs=[e["id"] for e in evidence if "total" in e or "scene" in e],
                recommend=[pick["规格"]],
            )
        if shopping.REVIEW in system:
            if history:
                return action(text="已核对")
            args = (
                {"query": "室内通话 户外通话", "specs": ["B"]}
                if "大风" in ctx["任务"]
                else {"query": "通话"}
            )
            return action("CALL_TOOL", tool="search_reviews", args=args)
        if ctx["需求"]["budget"] == 600 and not history:
            return action(
                "CALL_TOOL",
                tool="calculate_offers",
                args={"specs": ["A", "A2", "B", "C"]},
            )
        if history and history[0]["tool"] == "calculate_offers":
            return action(text="已核价")
    if shopping.ROOT in system:
        if not history:
            return action("DELEGATE", mode="product", jobs={shopping.PRODUCT: "核价"})
        offers = [e for e in ctx["已有证据"] if "total" in e]
        eligible = {
            c["规格"]: c["到手价分"] for c in ctx["已核价"] if c["筛选"] == "符合"
        }
        if not eligible:
            return action(text="无匹配", refs=[e["id"] for e in offers])
        spec = choose(eligible, key=eligible.get)
        best = min((e for e in offers if e["spec"] == spec), key=lambda e: e["total"])
        return action(
            text=f"{best['total'] // 100}元", recommend=[spec], refs=[best["id"]]
        )
    if not history:
        return action("CALL_TOOL", tool="search_products")
    if len(history) == 1:
        specs = [p["spec"] for p in history[0]["result"]]
        return action("CALL_TOOL", tool="calculate_offers", args={"specs": specs})
    return action(text="查询完成")


if __name__ == "__main__" and "--case" in sys.argv:
    data = json.load(sys.stdin.buffer)
    fn = model.complete if data["live"] else simulated
    result = asyncio.run(run(fn, [data["case"]], data["config"], data.get("script")))
    print(json.dumps(result["details"][data["case"]]))
elif __name__ == "__main__":
    for label, choose in (("lowest", min), ("highest_control", max)):
        result = asyncio.run(run(partial(simulated, choose=choose)))
        print(json.dumps({"policy": label, **result}, ensure_ascii=False))
