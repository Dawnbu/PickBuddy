"""Explicitly opt in to one billable run through Java, RabbitMQ and Python."""

import sys

from common import Client, key, until


def main():
    if sys.argv[1:] != ["--confirm-system-api"]:
        raise SystemExit("Use --confirm-system-api only with isolated demo data")
    u = Client()
    u.post(
        "/api/auth/register",
        username="verify" + key()[:12],
        password=key(),
        nickname="选购验收",
        consent=True,
    )
    opts = u.get("/api/ai/profiles")
    assert "system" in opts["models"]
    u.post("/sessions", model="system", expect=422)
    sid = u.post("/sessions", model="system", confirm=True)["session_id"]
    msg = u.post(
        f"/sessions/{sid}/messages",
        request_id=key(),
        version=0,
        model="system",
        text="预算800元，地铁通勤想买降噪耳机，请对比站内商品到手价，结合授权文章分析，直接给出建议。",
    )
    result = until(
        lambda: (
            x
            if (x := u.get("/runs/" + msg["id"]))["state"] not in ("Pending", "Running")
            else None
        ),
        210,
    )
    answer = result["answer"]
    usage = answer.get("model_usage", {})
    print(
        result["state"],
        "calls",
        len(usage.get("calls", [])),
        "tokens",
        usage.get("tokens"),
        "roles",
        list(usage.get("roles", {})),
        "tools",
        answer.get("tool_usage"),
        "products",
        len(answer.get("products", [])),
        "sources",
        len(answer.get("sources", [])),
    )
    print(answer["text"][:180])
    assert result["state"] == "Completed"
    assert set(usage["roles"]) == {"Coordinator", "Product Search", "Review Search"}
    assert usage["known_tokens"] > 0 and answer["products"] and answer["sources"]
    assert all(p["total"] <= 80000 for p in answer["products"])
    admin = Client("PB_TEST_ADMIN")
    path = "/api/ai/runs"
    u.post(path, action="detail", rid=msg["id"], expect=403)
    details = admin.post(path, action="detail", rid=msg["id"])
    steps = details["steps"]
    calls = details["metrics"]["model_usage"]["calls"]
    assert calls == usage["calls"]
    for index, call in enumerate(calls):
        start, end = steps[call["start_seq"] - 1], steps[call["end_seq"] - 1]
        assert start["model_index"] == end["model_index"] == index
        assert start["operation_id"] == end["operation_id"] == call["operation_id"]
        if call.get("tokens") is None:
            assert end["kind"] in {"retry", "failure", "terminal"} and end.get("code")
        else:
            assert (
                call["tokens"]
                == end["tokens"]
                == call["input_tokens"] + call["output_tokens"]
            )
            assert call["usage_source"] in {"response", "sum"}
    known = sum(x.get("tokens") or 0 for x in calls)
    assert known == usage["known_tokens"]
    assert details["bill"]["missing_tokens"] == sum(
        x.get("tokens") is None for x in calls + details["extras"]
    )
    assert details["bill"]["known_tokens"] == known + sum(
        x.get("tokens") or 0 for x in details["extras"]
    )
    print(
        "PASS usage reconciliation",
        len(calls),
        "events",
        len(steps),
        "cache fields",
        sum("cached_tokens" in x for x in calls),
    )


if __name__ == "__main__":
    main()
