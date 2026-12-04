import json


def project(context, r, coordinator):
    """Keep each distinct evidence item once in a tool trail; IDs remain addressable."""
    if coordinator:
        if r.get("recent"):
            context["近期对话"] = r["recent"]
        if r.get("pending_history"):
            context["待归纳对话"] = r["pending_history"]
        if r.get("summary"):
            context["历史摘要"] = r["summary"]
    before = len(json.dumps(context, ensure_ascii=False))
    duplicates = 0
    if coordinator and r.get("recent") and context.get("上轮"):
        context.pop("上轮")
        duplicates += 1
    seen = set()
    observations = []
    for obs in context["已执行"]:
        if "result" not in obs:
            observations.append({k: v for k, v in obs.items() if k != "tools"})
            continue
        output = []
        for item in obs["result"]:
            clean = {
                k: v
                for k, v in item.items()
                if k
                not in {
                    "product",
                    "source_run",
                    "task_id",
                    "call_id",
                    "image",
                    "embedding",
                    "vector",
                    "aliases",
                    "source_url",
                    "product_id",
                }
                and v is not None
            }
            signature = json.dumps(clean, ensure_ascii=False, sort_keys=True)
            if signature in seen and clean.get("id"):
                output.append({"id": clean["id"], "spec": clean.get("spec")})
                duplicates += 1
            else:
                seen.add(signature)
                output.append(clean)
        observations.append({**obs, "result": output})
    context["已执行"] = observations
    if coordinator:
        # Product attributes and names are already in the verified offer cards.
        cards = {card["规格"]: card for card in context.get("已核价", [])}
        for item in context.get("已有证据", []):
            card = cards.get(item.get("spec"))
            if not card:
                continue
            if "attrs" in item and item["attrs"] == card.get("属性"):
                item.pop("attrs")
                duplicates += 1
            for key in (
                "product_id",
                "aliases",
                "image",
                "source_url",
                "reposts",
                "vector",
                "embedding",
            ):
                item.pop(key, None)
        ids = {item["id"] for item in context.get("已有证据", [])}
        cached = context.get("上轮资料", [])
        context["上轮资料"] = [item for item in cached if item.get("id") not in ids]
        duplicates += len(cached) - len(context["上轮资料"])
    return {
        "before_chars": before,
        "deduplicated": duplicates,
        "recent_turns": len(context.get("近期对话", [])),
        "summary_chars": len(context.get("历史摘要", "")),
    }
