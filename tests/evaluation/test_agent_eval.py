from functools import partial

import pytest

from buddy.agent import config as agent_config
from buddy.evaluation.agent.runner import run, simulated
from buddy.evaluation.agent.scoring import cost, grade, report, trajectory
from buddy.llm import client as model


def test_wrong_evidence_and_wrong_price_fail_independently():
    view = {
        "status": "Completed",
        "result": {"text": "159元", "recommend": ["A"], "refs": ["1"]},
        "evidence": {"1": {"spec": "B", "total": 15900}},
    }
    assert grade(view, "A", 159)["failures"] == ["引用不足或错误"]
    view["evidence"]["1"]["spec"] = "A"
    assert not grade(view, "A", 159)["failures"]
    view["result"]["text"] = "149元"
    assert "关键事实或结论错误" in grade(view, "A", 159)["failures"]
    view["cards"] = [{"spec": "A", "reason": "超出预算"}]
    assert "A 超出预算" in grade(view, "B", 549)["failures"]


def test_micro_f1_latency_and_cost():
    expected = [("search_products", ()), ("calculate_offers", ("A", "B"))]
    search = {"kind": "tool_start", "tool": "search_products"}
    quote = {
        "kind": "tool_start",
        "tool": "calculate_offers",
        "args": {"specs": ["B", "A"]},
    }
    assert trajectory([quote, search], expected)["tp"] == 2
    assert trajectory([search, dict(quote, args={"specs": ["A"]})], expected)["fn"] == 1
    row = dict(
        trajectory([search, search], expected),
        status="Completed",
        ms=1,
        cost=0.01,
        failures=[],
    )
    tasks = {n: [dict(row, ms=n), row] for n in range(1, 21)}
    metrics = report(tasks)
    assert metrics["tool_f1"] == 0.5 and metrics["success_rate"] == 1
    assert metrics["p95_ms"] == 20 and metrics["cost_per_task"] == pytest.approx(0.02)
    tasks[1][0].update(status="Failed", cost=None, failures=["Failed"])
    metrics = report(tasks)
    assert metrics["success_rate"] == 0.95 and metrics["cost_per_task"] is None
    assert metrics["timed"] == 19
    assert report({})["tool_f1"] is None


def test_usage_for_all_roles_and_missing_calls():
    snapshot = {
        "models": 2,
        "tasks": {"a": {"role": "A"}, "b": {"role": "B"}},
        "agent": {
            "roles": {
                k: {"input_price": i, "output_price": 3} for i, k in enumerate("AB", 1)
            }
        },
    }
    events = [
        {"kind": "decision", "task": k, "input_tokens": 100, "output_tokens": 20}
        for k in "ab"
    ]
    assert cost(events, snapshot) == pytest.approx(0.00042)
    assert cost(events[:1], snapshot) is None
    snapshot["agent"]["roles"]["A"]["input_price"] = None
    assert cost(events, snapshot) is None


async def test_two_turn_price_controls():
    baseline = await run(simulated)
    expensive = await run(partial(simulated, choose=max))
    assert baseline["success_rate"] == 1 and expensive["success_rate"] == 0
    assert baseline["tool_f1"] == expensive["tool_f1"] == 1
    assert baseline["cost_per_task"] == 0 and baseline["timed"] == 6
    assert not expensive["details"]["phone"][1]["failures"]
    assert baseline["details"]["camera"][1]["actual"] == [[], "无匹配"]


async def test_three_turn_decision_and_memory():
    report = await run(simulated, ["decision"])
    assert report["success_rate"] == report["tool_f1"] == 1
    assert [r["actual"][0] for r in report["details"]["decision"]] == [["A"], ["B"], []]


async def test_model_routing_and_usage_without_network(monkeypatch):
    import json

    import httpx

    monkeypatch.setenv("AGENT_PROVIDERS", "alt")
    monkeypatch.setenv("AGENT_alt_URL", "https://mock.invalid/v1")
    monkeypatch.setenv("AGENT_alt_KEY", "test-only")
    config = agent_config.defaults()
    calls = set()
    for role, settings in config["roles"].items():
        settings.update(
            provider="alt",
            model=role.replace(" ", ""),
            prompt="补充规则",
            input_price=2,
            output_price=3,
        )

    async def post(self, url, *, headers, json):
        assert url == "https://mock.invalid/v1/chat/completions"
        assert headers["Authorization"] == "Bearer test-only"
        system, user = (m["content"] for m in json["messages"])
        assert "补充规则" in system
        calls.add(json["model"])
        content, _ = await simulated(system, decode(user))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {
                    "prompt_tokens": 80,
                    "completion_tokens": 20,
                    "total_tokens": 100,
                },
            },
        )

    decode = json.loads
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    result = await run(model.complete, ["decision"], config)
    assert result["success_rate"] == 1
    assert calls == {role.replace(" ", "") for role in config["roles"]}
    count = sum(row["models"] for row in result["details"]["decision"])
    assert result["cost_per_task"] == pytest.approx(count * 220 / 1_000_000)
