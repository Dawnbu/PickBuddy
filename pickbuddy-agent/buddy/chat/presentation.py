"""Shopping responses are projections, never runtime snapshots or raw event labels."""

import re

from buddy.shopping import catalog as local_catalog
from buddy.shopping import decision, requirements
from buddy.shopping import domain as shopping
from buddy.shopping import tools as shopping_tools

STAGES = {
    "Pending": "正在理解你的需求",
    "WaitingChildren": "正在查找商品和口碑",
    "WaitingUser": "有一个问题需要确认",
    "Failed": "研究未完成",
    "Completed": "研究完成",
    "Cancelled": "已停止研究",
    "Recovering": "正在恢复研究",
}
FIELDS = {
    "O": "member_only platform title seller price ship total member_discount applied_discount day valid_until",
    "R": "kind author source date scene commercial excerpt",
    "P": "name in_ear category attrs source_url locator checked_on",
}
MARKER = decision.MARKER


def progress(status, checking=False):
    return STAGES.get(status, "正在核对结果" if checking else "正在理解你的需求")


def stage(event, checking):
    return {
        "seq": event["seq"],
        "status": event["status"],
        "label": progress(event["status"], checking),
        "refresh": event["kind"]
        in {
            "tool_result",
            "delegate",
            "join",
            "failure",
            "question",
            "terminal",
            "finish",
            "recovery",
        },
    }


def gaps(r):
    if r["state"] == "Cancelled":
        return []
    messages = []
    if r.get("retrieval_degraded"):
        messages.append("部分口碑检索暂时不可用，已保留能核实的资料。")
    if r.get("memory_degraded"):
        messages.append("暂时无法核对偏好，请确认本次选购条件。")
    for g in r["gaps"]:
        if r.get("profile") and g.startswith("个人 API"):
            messages.append(g)
        elif g.startswith(shopping.REVIEW + " · "):
            messages.append(
                "部分口碑查询未完成，请以已列出的来源为准。"
                if r.get("online")
                else "口碑资料暂时无法获取，你可以稍后再查。"
            )
        elif g.startswith(shopping.PRODUCT + " · "):
            messages.append("部分商品或报价暂时无法核实，请稍后再查。")
        elif g.startswith("上次调用结果未保存"):
            messages.append("研究曾中断，已尝试重新核实资料。")
        else:
            messages.append("研究暂时中断，请稍后重试。")
    return list(dict.fromkeys(messages))


def snapshot(r):
    # Stable for a given set of evidence. Both link targets and prose use this map.
    ids = {key: str(i) for i, key in enumerate(sorted(r["evidence"]), 1)}
    evidence = {}
    for key, e in r["evidence"].items():
        item = {k: e[k] for k in FIELDS[key[0]].split() if k in e}
        evidence[ids[key]] = dict(
            item,
            **({"citation": key} if "kb" in e else {}),
            spec=e["spec"],
            id=ids[key],
            reused=e.get("source_run", r["id"]) != r["id"],
            repost_count=len(e.get("reposts", [])),
        )
    cards = []
    for card in shopping_tools.cards(r):
        cards.append(
            dict(
                **{k: card[k] for k in ("spec", "name", "total", "reason")},
                offers=[evidence[ids[o["id"]]] for o in card["offers"]],
                in_ear=card["in_ear"],
                **{
                    k: card[k]
                    for k in ("category", "attrs", "source_url", "checked_on")
                    if k in card
                },
                product_ref=ids.get("P" + card["spec"]),
            )
        )
    result = r["result"]
    if result:
        result = {
            "text": (
                decision.REAL_MARKER
                if r.get("catalog", {}).get("batch") == local_catalog.REAL
                else MARKER
            ).sub(
                lambda m: "〔" + ids[m[0]] + "〕" if m[0] in ids else "", result["text"]
            ),
            "refs": [ids[key] for key in result["refs"] if key in ids],
            "recommend": result["recommend"],
            "difference": result.get("difference"),
        }
    label = progress(r["state"], r["batches"] > 0)
    if r["state"] == "Cancelled" and "已由新的需求替换" in r["gaps"]:
        label = "条件已更新"
    if r["state"] == "Cancelled" and "记忆已更改，请重新提交需求" in r["gaps"]:
        label = "记忆已更改，请重新提交需求"
    if r["state"] == "Cancelled" and "依据已撤回，请重新提交需求" in r["gaps"]:
        label = "依据已撤回，请重新提交需求"
    compare = [c for c in cards if not c["reason"]]
    if r.get("catalog") and re.search("对比|比较|差多少", r["input"]):
        compare = cards
    elif re.search("对比|比较|差多少", r["input"]):
        named = [
            c
            for c in cards
            if c["name"][:1] in r["input"]
            and ("运动" in r["input"] or c["spec"] != "A2")
        ]
        if len(named) >= 2:
            compare = named
    scenes = list(
        dict.fromkeys(e["scene"] for e in evidence.values() if e.get("excerpt"))
    )
    if (
        not r.get("catalog")
        and re.search("户外|室外", str(r["needs"]) + r["input"])
        and "户外通话" not in scenes
    ):
        scenes.insert(0, "户外通话")
    comparison = None
    if len(compare) >= 2:
        comparison = {
            "specs": [p["spec"] for p in compare],
            "rows": [
                {
                    "scene": scene,
                    "refs": [
                        [
                            k
                            for k, e in evidence.items()
                            if e["spec"] == p["spec"] and e.get("scene") == scene
                        ]
                        for p in compare
                    ],
                }
                for scene in scenes
            ],
        }
    return {
        "schema": 1,
        **({"batch": "web"} if r.get("online") and not r.get("memory_command") else {}),
        "model_name": r.get("model") if r.get("agent_version") else None,
        "personal_model": bool(r.get("profile")),
        **(
            {"category": r["catalog"]["category"], "batch": r["catalog"]["batch"]}
            if r.get("catalog")
            else {}
        ),
        "article": r.get("article"),
        "memory_used": r.get("memory_used", []),
        "ignore_memory": r.get("ignore_memory", False),
        "comparison": comparison,
        "pending": {
            k: v for k, v in r.get("pending_needs", {}).items() if k != "skipped"
        },
        "run_id": r["id"],
        "status": r["state"],
        "version": r["version"],
        "seq": r["seq"],
        "session_id": r["sid"],
        "input": r["input"],
        "progress": label,
        "needs": {k: r["needs"].get(k) for k in requirements.Needs.model_fields},
        "question": r["question"],
        "result": result,
        "decision_hint": r.get("decision_hint"),
        "evidence": evidence,
        "cards": cards,
        "gaps": gaps(r),
    }
