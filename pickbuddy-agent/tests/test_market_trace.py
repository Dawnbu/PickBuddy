import pytest

from buddy.agent.harness import usage
from buddy.agent.transient import Transient
from buddy.chat.runs import task
from buddy.llm import client


def test_billed_details_are_subsets_not_additional_tokens():
    data = {
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
            "prompt_tokens_details": {"cached_tokens": 100},
            "completion_tokens_details": {"reasoning_tokens": 10},
            "api_key": "should-never-escape",
        },
        "choices": [{"message": {"content": "{}"}}],
    }
    result = usage.measure(
        client.parse(data),
        "",
        {},
        dict(input_price=2, output_price=4, cached_price=0.5),
    )
    assert (result["tokens"], result["cached_tokens"], result["reasoning_tokens"]) == (
        150,
        100,
        10,
    )
    assert result["cost"] == pytest.approx(0.00021)
    assert "should-never-escape" not in str(result)
    assert client.counts({"usage": {"input_tokens": 0, "output_tokens": 0}}) == (
        None,
        dict(input_tokens=0, output_tokens=0),
    )
    assert client.counts(
        {"usage": {"prompt_tokens": True, "completion_tokens": -1}}
    ) == (None, dict(input_tokens=None, output_tokens=None))
    with pytest.raises(client.ModelUnavailable) as failure:
        client.parse({"usage": data["usage"]})
    assert failure.value.counters[0] == 150


def test_unknown_is_not_zero(monkeypatch):
    monkeypatch.setenv("PB_INTERNAL", "local")
    from market.tracing import bill

    known = usage.measure(
        ("ok", None, dict(input_tokens=5, output_tokens=6)), "", {}, {}
    )
    assert known["usage_source"] == "sum" and known["cost"] is None
    partial = usage.measure(("ok", None), "a", {}, dict(input_price=1, output_price=2))
    invalid = usage.measure(
        ("ok", 97, dict(input_tokens=5, output_tokens=6)),
        "",
        {},
        dict(input_price=1, output_price=2),
    )
    assert invalid["cost"] is None
    result = bill([known, partial, {}])
    assert result["known_tokens"] == 11 and result["missing_tokens"] == 2
    assert result["tokens"] is result["known_cost"] is None


def test_interleaved_attempts_and_no_raw_parameters():
    store = Transient("r", "private", "Coordinator", {}, lambda: None, lambda _: None)
    r = store.state
    for i in ("a", "b"):
        r["tasks"][i] = task("Review Search", "private")
        store.update(
            "r", "model_start", "请求", i, usage.start, args={"prompt": "private"}
        )
    store.update(
        "r",
        "retry",
        "超时",
        "a",
        lambda r, t: t.update(attempt=1),
        code="MODEL_TIMEOUT",
    )
    store.update("r", "model_start", "重试", "a", usage.start)
    for i, n in (("b", 6), ("a", 10)):
        store.update(
            "r",
            "decision",
            "完成",
            i,
            lambda r, t: usage.settle(r, t, {"tokens": n}),
            tokens=n,
        )
    first, other, fail, retry, done, last = store.trace
    assert (
        first["operation_id"]
        == fail["operation_id"]
        == retry["operation_id"]
        == last["operation_id"]
    )
    assert other["operation_id"] == done["operation_id"] != last["operation_id"]
    assert [x["attempt"] for x in (fail, done, last)] == [1, 1, 2]
    assert [x.get("tokens") for x in r["model_calls"]] == [None, 6, 10]
    assert last["duration_ms"] >= 0 and last["usage"]["models"] == 3
    assert "private" not in str(store.trace)
