"""Role quotas and per-request metering. Never store prompts or credentials here."""

import json
import os

from buddy.agent.harness.diagnostics import clean


class Limit(Exception):
    pass


def tool_limit(settings, role):
    return (
        settings["roles"].get(role, {}).get("tool_limit") or settings["limits"]["tools"]
    )


def tool_count(run, role):
    return sum(
        t.get("tool_count", len(t.get("calls", [])))
        for t in run["tasks"].values()
        if t["role"] == role
    )


def charge(run, task, limit):
    if tool_count(run, task["role"]) >= limit:
        raise Limit("该角色工具次数已用尽")
    task["tool_count"] = task.get("tool_count", len(task.get("calls", []))) + 1
    run["tools"] += 1


def start(run, task, role=None):
    role = role or task["role"]
    target = run.get("agent", {}).get("roles", {}).get(role, {})
    name = target.get("model") or run.get("model")
    if role == "历史摘要":
        name = run.get("summary_model")
    elif role == "Memory Agent":
        name = os.getenv("MODEL_ID")
    elif run.get("profile"):
        name = "个人 API"
    name = clean(name)
    calls = run.setdefault("model_calls", [])
    task["model_index"] = len(calls)
    calls.append(
        {
            "role": role,
            "model": name,
            "batch": task.get("batch", run.get("batches", 0)),
            "attempt": task.get("attempt", 0) + 1,
        }
    )
    run["models"] += 1


def system_prices(run, model_name):
    # Auxiliary calls use the default provider. Only reuse an unambiguous matching tariff.
    targets = run.get("agent", {}).get("roles", {}).values()
    rates = {
        (cfg["input_price"], cfg["output_price"], cfg.get("cached_price"))
        for cfg in targets
        if cfg.get("model") == model_name
        and cfg.get("provider") == "default"
        and cfg.get("input_price") is not None
        and cfg.get("output_price") is not None
    }
    if len(rates) != 1:
        return {}
    incoming, outgoing, cached = rates.pop()
    return {
        "input_price": incoming,
        "output_price": outgoing,
        **({"cached_price": cached} if cached is not None else {}),
    }


def measure(response, prompt, context, prices):
    raw, total, *extra = response
    meta = (extra[0] or {}) if extra else {}
    incoming = meta.get("input_tokens")
    outgoing = meta.get("output_tokens")
    if not all(
        x is None or type(x) is int and x >= 0 for x in (incoming, outgoing, total)
    ):
        incoming = outgoing = total = None
    fields = {
        k: meta[k]
        for k in ("cached_tokens", "reasoning_tokens")
        if type(meta.get(k)) is int and meta[k] >= 0
    }
    origin = "response" if total is not None else "sum"
    estimated = False
    if total is None:
        if incoming is not None and outgoing is not None:
            total = incoming + outgoing
        elif isinstance(raw, str):
            estimated = True
            if incoming is None:
                incoming = len(prompt) + len(json.dumps(context, ensure_ascii=False))
            if outgoing is None:
                outgoing = len(raw)
            total = incoming + outgoing
    cost = None
    if estimated:
        origin = "estimate"
    elif total is None:
        origin = "missing"
    elif None not in (incoming, outgoing) and total != incoming + outgoing:
        origin = "inconsistent"
    if origin in ("response", "sum") and None not in (
        incoming,
        outgoing,
        prices.get("input_price"),
        prices.get("output_price"),
    ):
        fields.update(
            input_price=prices["input_price"], output_price=prices["output_price"]
        )
        cached = fields.get("cached_tokens", 0)
        rate = prices.get("cached_price")
        if rate is not None:
            fields["cached_price"] = rate
        cost = (
            (incoming - cached) * prices["input_price"]
            + cached * (rate if rate is not None else prices["input_price"])
            + outgoing * prices["output_price"]
        ) / 1_000_000
    return {
        **fields,
        "usage_source": origin,
        "input_tokens": incoming,
        "output_tokens": outgoing,
        "tokens": total,
        "estimated": estimated,
        "cost": cost,
    }


def settle(run, task, measured):
    task.pop("inflight", None)
    index = task.pop("model_index", None)
    if index is None:
        return
    run["model_calls"][index].update(measured)
    run["tokens"] += measured.get("tokens") or 0
    if measured.get("estimated"):
        run["estimated"] = True


def totals(calls):
    result = {"count": len(calls), "estimated": any(c.get("estimated") for c in calls)}
    for key in ("input_tokens", "output_tokens", "tokens", "cost"):
        known = [c[key] for c in calls if c.get(key) is not None]
        result[key] = sum(known) if len(known) == len(calls) else None
        result["known_" + key] = sum(known) if known else None
    return result


def report(calls):
    roles = {}
    for call in calls:
        roles.setdefault(call["role"], []).append(call)
    return {
        **totals(calls),
        "calls": calls,
        "roles": {role: totals(rows) for role, rows in roles.items()},
    }


def details(run, *, show_models=True):
    if "model_calls" not in run or len(run["model_calls"]) != run["models"]:
        return {}
    calls = run["model_calls"]
    if not show_models:
        calls = [{k: v for k, v in call.items() if k != "model"} for call in calls]
    return {
        "model_usage": report(calls),
        "tool_usage": {
            role: {
                "used": tool_count(run, role),
                "limit": tool_limit(run["agent"], role),
            }
            for role, cfg in run.get("agent", {}).get("roles", {}).items()
            if cfg.get("tools")
        },
    }
