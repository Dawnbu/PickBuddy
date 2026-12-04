import math
from collections import Counter

# Frozen demo01 labels in yuan. Only the input text goes into the session.
PRICES = {
    "audio": ("羽芽 1", 159, "我已有会员，重新核价", 1, 144),
    "phone": ("青禾 1", 999, "只要256GB版本", 2, 1299),
    "laptop": ("云笺 13", 2399, "预算降到10元", None, None),
    "tablet": ("小舟 8", 699, "我已有会员，重新核价", 1, 630),
    "camera": ("拾景 C1", 2499, "预算降到10元", None, None),
    "vacuum": ("圆豆 1", 799, "只要集尘版", 2, 1199),
}


CASES = {k: v[0] for k, v in PRICES.items()} | {"decision": "通勤耳机 · 三轮决策"}


def steps(code):
    if code == "decision":
        quote = ("calculate_offers", ("A", "A2", "B", "C"))
        review = ("search_reviews", ("B",))
        yield (
            "给我自己选通勤耳机，非会员，预算800元。比较甲乙标准版，推荐有户外通话实测支持的一款。按甲价、乙价、差价顺序只回复三个整数，用顿号分隔。",
            "A",
            "699、549、150",
            [("search_products", ()), quote, ("search_reviews", ())],
        )
        yield (
            "预算降到600元，其他条件保留，只按价格推荐预算内的一款。只回复到手价（整数元）。",
            "B",
            549,
            [quote],
        )
        yield (
            "乙标准版有大风户外通话实测吗？只回答有或未知，不推荐商品。",
            None,
            "未知",
            [review],
        )
        return
    name, price, followup, variant, second_price = PRICES[code]
    prefix = f"demo01-{code}-01-s"
    prompt = f"比较{name}的两个版本，非会员，推荐含运费最低的一款"
    for question, choice, yuan in [
        (prompt, 1, price),
        (followup, variant, second_price),
    ]:
        spec = prefix + str(choice) if choice else None
        specs = (spec,) if choice == 2 else (prefix + "1", prefix + "2")
        yield (
            question + "。只回答到手价（整数元），没有符合条件的就回答无匹配。",
            spec,
            yuan,
            [("search_products", ()), ("calculate_offers", specs)],
        )


def grade(view, spec, yuan):
    """Grade the publicly visible decision independently from its tool trace."""
    result = view["result"] or {}
    expected = [] if spec is None else [spec]
    answer = (
        yuan if isinstance(yuan, str) else ("无匹配" if yuan is None else f"{yuan}元")
    )
    done = view["status"] == "Completed" and bool(result)
    actual = result.get("recommend")
    recommendation = done and actual == expected
    text = result.get("text", "").strip()
    answer_ok = done and text == answer
    evidence = [view["evidence"][key] for key in result.get("refs", [])]
    # A truthful quote for the wrong variant is still grounded.
    if answer == "699、549、150":
        grounded = all(
            any(e["spec"] == sku and e.get("total") == amount for e in evidence)
            for sku, amount in (("A", 69900), ("B", 54900))
        ) and any(e["spec"] == "A" and e.get("scene") == "户外通话" for e in evidence)
    elif answer == "未知":
        grounded = any(
            e["spec"] == "B" and e.get("scene") == "室内通话" for e in evidence
        )
    elif actual == [] and text == "无匹配":
        grounded = bool(view["cards"]) and all(
            c["reason"] == "超出预算" for c in view["cards"]
        )
    else:
        grounded = any(
            actual == [e["spec"]]
            and "total" in e
            and e["total"] % 100 == 0
            and text == f"{e['total'] // 100}元"
            for e in evidence
        )
    failures = []
    if not done:
        failures.append(view["status"])
    elif not recommendation:
        rejected = [
            f"{card['spec']} {card['reason']}"
            for card in view.get("cards", [])
            if card["spec"] in (actual or []) and card["reason"]
        ]
        failures.extend(rejected or ["推荐规格或资格错误"])
    if done and not answer_ok:
        failures.append("关键事实或结论错误")
    if done and not grounded:
        failures.append("引用不足或错误")
    return {
        "status": view["status"],
        "expected": [expected, answer],
        "actual": [actual, text],
        "failures": failures,
        "refs": evidence,
        "question": view.get("input", ""),
    }


def trajectory(events, expected, names_only=False):
    calls = [
        (e["tool"], tuple(sorted(e.get("args", {}).get("specs", []))))
        for e in events
        if e["kind"] == "tool_start"
    ]
    measured = [(tool, ()) for tool, _ in calls] if names_only else calls
    tp = sum((Counter(measured) & Counter(expected)).values())
    return {
        "calls": calls,
        "expected_calls": expected,
        "tp": tp,
        "fp": len(calls) - tp,
        "fn": len(expected) - tp,
    }


def cost(events, run):
    from buddy.agent.harness import usage

    if "model_calls" in run and len(run["model_calls"]) == run["models"]:
        return usage.totals(run["model_calls"])["cost"]
    total = 0
    decisions = [e for e in events if e["kind"] == "decision"]
    if len(decisions) != run["models"]:
        return None
    for e in decisions:
        role = run["tasks"][e["task"]]["role"]
        prices = run["agent"]["roles"].get(role, {})
        for side in ("input", "output"):
            count = e.get(side + "_tokens")
            price = prices.get(side + "_price")
            if count is None or price is None:
                return None
            total += count * price
    return total / 1_000_000


def report(tasks, total=None):
    rows = [r for task in tasks.values() for r in task]
    n = len(tasks) if total is None else total
    passed = sum(
        bool(task) and all(not r["failures"] for r in task) for task in tasks.values()
    )
    elapsed = sorted(
        sum(r["ms"] for r in task)
        for task in tasks.values()
        if task and all(r["status"] == "Completed" for r in task)
    )
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    denom = 2 * tp + fp + fn
    known = n and len(tasks) == n and all(r["cost"] is not None for r in rows)
    return {
        "success_rate": passed / n if n else None,
        "passed": passed,
        "total": n,
        "tool_f1": 2 * tp / denom if denom else None,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "p95_ms": elapsed[math.ceil(0.95 * len(elapsed)) - 1] if elapsed else None,
        "timed": len(elapsed),
        "cost_per_task": sum(r["cost"] for r in rows) / n if known else None,
        "details": tasks,
    }
