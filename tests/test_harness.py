import asyncio
import json
import logging
import threading

import httpx
import pytest
from test_runtime import login, scripted, submit, temporary_database

from buddy import api, auth, shopping, store
from buddy.runtime import Runtime
from buddy.tool_guard import Gate, Policy, ToolFault
from buddy.trace_replay import replay


def noop(*args):
    return []


def unavailable():
    raise ConnectionError("private upstream response")


async def test_sliding_window_and_budget_reservation():
    gate = Gate(Policy(rate=1), lambda: now)
    now = 0.4
    with pytest.raises(ConnectionError):
        await gate.execute(noop, lambda info: unavailable())
    assert gate.calls == 0
    await gate.execute(noop, noop)
    now = 1.1
    with pytest.raises(ToolFault, match="TOOL_RATE_LIMIT"):
        await gate.execute(noop, noop)
    now = 1.4
    await gate.execute(noop, noop)
    assert gate.health()["blocked"] == 1 and gate.calls == 2 and not gate.failures


@pytest.mark.parametrize("cancel", [True, False])
async def test_thread_retains_slot_until_exit(cancel):
    gate = Gate(Policy(concurrent=1, timeout=0.15))
    release = threading.Event()
    started = threading.Event()

    def work():
        started.set()
        return release.wait(4)

    task = asyncio.create_task(gate.execute(work, noop))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(ToolFault, match="TOOL_TIMEOUT"):
                await task
        assert gate.active == 1
        with pytest.raises(ToolFault, match="TOOL_BUSY"):
            await gate.execute(noop, noop)
    finally:
        release.set()
    async with asyncio.timeout(2):
        while gate.active:
            await asyncio.sleep(0.01)
    assert gate.failures == int(not cancel)
    await gate.execute(noop, noop)
    assert not gate.failures


async def test_old_success_cannot_close_circuit_and_one_probe():
    now = 1
    gate = Gate(Policy(threshold=1, cooldown=10), lambda: now)

    def slow():
        return release.wait(5)

    release = threading.Event()
    previous = asyncio.create_task(gate.execute(slow, noop))
    await asyncio.sleep(0)
    with pytest.raises(ToolFault, match="TOOL_UNAVAILABLE"):
        await gate.execute(unavailable, noop)
    release.set()
    await previous
    assert gate.snapshot()["circuit"] == "open"
    with pytest.raises(ToolFault, match="TOOL_CIRCUIT_OPEN"):
        await gate.execute(noop, noop)
    now += 11
    with pytest.raises(ToolFault, match="TOOL_UNAVAILABLE"):
        await gate.execute(unavailable, noop)
    assert gate.snapshot()["circuit"] == "open"
    now += 11
    release = threading.Event()
    probe = asyncio.create_task(gate.execute(slow, noop))
    await asyncio.sleep(0)
    try:
        with pytest.raises(ToolFault, match="TOOL_CIRCUIT_OPEN"):
            await gate.execute(noop, noop)
    finally:
        release.set()
    assert await probe == (True, "closed")
    assert gate.calls == 4 and gate.blocked == 2 and gate.failures == 0


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hasher.hash("local-test-password"))
    monkeypatch.setenv("MODEL_ID", "scripted")
    monkeypatch.setenv("ARK_API_KEY", "test-secret")
    runtime = Runtime(shopping, scripted)
    monkeypatch.setattr(api, "runtime", runtime)
    with temporary_database():
        yield runtime


async def test_real_runtime_circuit_isolation_replay_and_permissions(
    local, caplog, monkeypatch
):
    now = 42
    monkeypatch.setenv("TOOL_THRESHOLD", "2")
    gate = Gate(Policy(threshold=2), lambda: now)
    local.gates["search_reviews"] = gate
    caplog.set_level(logging.INFO, logger="uvicorn.error.pickbuddy")
    bad = submit("不能进入日志 test-secret", scenario="outage")
    await local.run(bad)
    failed = store.events(bad)
    attempts = [e for e in failed if e.get("code") == "TOOL_UNAVAILABLE"]
    assert [e["attempt"] for e in attempts] == [1, 2]
    assert attempts[0]["operation_id"] == attempts[1]["operation_id"]
    assert attempts[0]["backoff_ms"] > 0 and attempts[1]["circuit_after"] == "open"
    assert "不能进入日志" not in caplog.text and bad in caplog.text
    blocked = submit()
    await local.run(blocked)
    snapshot = store.read(blocked)
    assert snapshot["impact"] == "partial" and snapshot["tools"] == 1
    assert "O1" in snapshot["evidence"] and snapshot["state"] == "Completed"
    assert gate.calls == 2 and gate.blocked == 1
    from buddy import rerun

    blocked_events = store.events(blocked)
    assert (await rerun.execute(snapshot, blocked_events, snapshot["agent"]))["match"]
    assert not any(
        e["kind"] == "tool_start" and e.get("tool") == "search_reviews"
        for e in store.events(blocked)
    )
    now += 31
    good = submit()
    await local.run(good)
    assert store.read(good)["impact"] == "complete"
    assert gate.snapshot()["circuit"] == "closed"
    assert any(e.get("admission") == "probe" for e in store.events(good))
    original = (store.read(bad), store.events(bad))

    def forbid(*args):
        raise AssertionError("no tool calls in replay")

    monkeypatch.setattr(shopping, "execute", forbid)
    monkeypatch.setattr(local, "complete", forbid)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://testserver"
    ) as client:
        url = "/api/admin/runs/" + bad + "/replay"
        assert (await client.get(url)).status_code == 401
        assert (await client.get("/api/admin/tool-health")).status_code == 401
        await login(client)
        assert (await client.get("/api/admin/tool-health")).json()["search_reviews"][
            "blocked"
        ] == 1
        errors = (await client.get("/api/admin/errors?tool=search_reviews")).json()[
            "items"
        ]
        assert any(
            e["code"] == "TOOL_CIRCUIT_OPEN" and e["impact"] == "partial"
            for e in errors
        )
        response = await client.get(url)
        packet = response.json()
        assert packet["checks"] and all(c["match"] for c in replay(packet))
        for secret in [
            "不能进入日志",
            "test-secret",
            "室内通话",
            "args",
            "prompt",
            "query",
            "payload",
        ]:
            assert secret not in response.text
        start = next(e for e in packet["events"] if e["kind"] == "tool_start")
        start["gate"]["active"] = 999
        assert any(not c["match"] for c in replay(packet))
        packet["events"].pop()
        with pytest.raises(ValueError):
            replay(packet)
        session = auth.sessions[auth.digest(client.cookies[auth.COOKIE])]
        monkeypatch.setitem(session, "sensitive", False)
        assert (await client.get(url)).status_code == 403
    assert original == (store.read(bad), store.events(bad))


async def test_transient_tool_error_recovered_and_retrieval_degraded(
    local, monkeypatch
):
    original = shopping.execute
    seen = []

    def once(tool, args, r):
        if tool == "search_reviews":
            if not seen:
                seen.append(True)
                raise TimeoutError()
            r["_retrieval"] = {"degraded": ["dense"], "routes": {"sparse": ["private"]}}
        return original(tool, args, r)

    monkeypatch.setattr(shopping, "execute", once)
    rid = submit()
    await local.run(rid)
    events = store.events(rid)
    error = next(e for e in events if e.get("code") == "TOOL_TIMEOUT")
    recovered = next(
        e
        for e in events
        if e["kind"] == "tool_result" and e["operation_id"] == error["operation_id"]
    )
    assert recovered["attempt"] == 2 and store.read(rid)["impact"] == "partial"
    from buddy.admin import replay_run

    packet = replay_run(rid)
    assert "private" not in json.dumps(packet)
    from buddy import rerun

    r = store.read(rid)
    assert (await rerun.execute(r, events, r["agent"]))["match"]
    assert any(
        e.get("code") == "RETRIEVAL_DEGRADED" and e["degraded"] == ["dense"]
        for e in packet["events"]
    )


async def test_only_dependency_failures_trip_circuit():
    gate = Gate(Policy(threshold=2))

    def invalid():
        raise ValueError("invalid specs")

    def broken():
        raise RuntimeError("private data")

    def rejected():
        httpx.Response(
            403, request=httpx.Request("GET", "https://example.invalid")
        ).raise_for_status()

    with pytest.raises(ValueError):
        await gate.execute(invalid, noop)
    with pytest.raises(ToolFault, match="TOOL_REJECTED") as rejected_error:
        await gate.execute(rejected, noop)
    assert not rejected_error.value.retryable and gate.failures == 0
    for _ in range(2):
        with pytest.raises(ToolFault, match="TOOL_INTERNAL") as fault:
            await gate.execute(broken, noop)
        assert not fault.value.retryable and "private data" not in str(
            fault.value.details
        )
    assert gate.snapshot()["circuit"] == "open"


@pytest.mark.parametrize("scenario", ["base", "outage"])
async def test_isolated_rerun_and_strategy_comparison(local, monkeypatch, scenario):
    from buddy import agent_config

    owner = {"username": "tester", "role": "owner", "sensitive": True}
    rid = submit("耳机预算800 非入耳 不开会员", scenario=scenario)
    await local.run(rid)
    before = store.read(rid), store.events(rid)
    policy = agent_config.defaults()
    policy["tool_policies"]["search_reviews"].update(rate=1, threshold=1)
    key = agent_config.save(agent_config.Settings(**policy), owner)["id"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app),
        base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as client:
        url = "/api/admin/runs/" + rid + "/rerun"
        assert (await client.post(url, json={})).status_code == 401
        await login(client)

        def forbid(*args, **kwargs):
            raise AssertionError("Live path called during replay")

        with monkeypatch.context() as patch:
            patch.setattr(shopping, "execute", forbid)
            patch.setattr(store, "update", forbid)
            patch.setattr(store, "stop", forbid)
            from buddy import model

            patch.setattr(model, "complete", forbid)
            response = await client.post(url, json={"candidate": key})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["baseline"]["match"], result
        assert not result["candidate"]["match"], result
        assert result["candidate"]["tools"] == 2
        assert result["baseline"]["same_references"]
        assert result["baseline"]["same_recommendations"]
        if scenario == "outage":
            change = result["candidate"]["changes"][0]
            assert "继续重试" in change["original"] and "触发熔断" in change["actual"]
        assert "耳机预算800" not in response.text and "室内通话" not in response.text
        assert before == (store.read(rid), store.events(rid))
        session = auth.sessions[auth.digest(client.cookies[auth.COOKIE])]
        monkeypatch.setitem(session, "sensitive", False)
        assert (await client.post(url, json={})).status_code == 403


async def test_frozen_clarification_and_revocation(local):
    from fastapi import HTTPException
    from sqlalchemy import text
    from test_runtime import action

    from buddy import rerun

    async def ask(system, ctx):
        if not ctx["已执行"]:
            return action("ASK_USER", text="偏好什么？")
        return action(text="无需购买")

    local.complete = ask
    rid = submit("听不清")
    await local.run(rid)
    first = store.read(rid)
    assert first["state"] == "WaitingUser"
    assert rerun.unavailable(first)
    submit("已经解决", first["sid"], 1, "follow", rid)
    await local.run(rid)
    r = store.read(rid)
    result = await rerun.execute(r, store.events(rid), r["agent"])
    assert result["match"], result
    with store.engine.begin() as c:
        c.execute(text("UPDATE users SET revoked_at=now() WHERE id='fixture'"))
    with pytest.raises(HTTPException) as exc:
        rerun.compare(rid, rerun.Request(), {"role": "owner", "sensitive": True})
    assert exc.value.status_code == 409


async def test_missing_action_and_unrecorded_retry_stop_replay(local, monkeypatch):
    from copy import deepcopy

    from buddy import rerun

    monkeypatch.setenv("TOOL_THRESHOLD", "1")
    rid = submit(scenario="outage")
    await local.run(rid)
    source, events = store.read(rid), store.events(rid)
    assert (await rerun.execute(source, events, source["agent"]))["match"]
    alternative = deepcopy(source["agent"])
    alternative["tool_policies"]["search_reviews"]["threshold"] = 3
    trial = await rerun.execute(source, events, alternative)
    assert trial["status"] == "incomplete" and "工具调用" in trial["missing"]
    source["frozen"]["actions"]["root"].clear()
    broken = await rerun.execute(source, events, source["agent"])
    assert broken["missing"] and not broken["match"]
    for field, value in [
        ("profile", {"id": "x"}),
        ("memory_epoch", 0),
        ("article", {"id": "x"}),
        ("frozen", None),
    ]:
        assert rerun.unavailable(dict(source, **{field: value}))


def test_bad_policies_rejected_and_legacy_supported(local, monkeypatch):
    monkeypatch.setenv("TOOL_TIMEOUT", "0.75")
    assert Policy.load().timeout == 0.75
    from sqlalchemy import text

    from buddy import agent_config

    owner = {"username": "tester", "role": "owner", "sensitive": True}
    agent_config.listing(owner)
    with store.engine.begin() as c:
        c.execute(text("UPDATE agent_configs SET settings=settings-'tool_policies'"))
    cfg = agent_config.listing(owner)["configs"][0]["settings"]
    assert len(cfg["tool_policies"]) == 5
    with pytest.raises(ValueError):
        agent_config.Settings(**dict(cfg, tool_policies={}))
    cfg["tool_policies"]["search_reviews"]["threshold"] = 0
    with pytest.raises(ValueError):
        agent_config.Settings(**cfg)
