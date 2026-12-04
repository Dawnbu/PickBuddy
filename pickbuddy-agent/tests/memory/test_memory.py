"""Regression tests use temporary PostgreSQL schemas and no paid requests."""

import asyncio
import json

import httpx
import pytest
from sqlalchemy import text

from buddy import main as api
from buddy.agent.harness import diagnostics
from buddy.agent.runtime import Runtime
from buddy.chat import history, runs
from buddy.core import database as db
from buddy.memory import agent, policy
from buddy.memory import long_term as memory
from buddy.shopping import domain as shopping
from tests.support import (
    scripted,
    shopper,
    submit,
    temporary_database,
)


@pytest.fixture()
def account():
    with temporary_database():
        memory.configure(
            memory.Settings(enabled=True, version=0, request_id="start"), "fixture"
        )
        yield "fixture"


def add(fact, **kwargs):
    version = memory.overview("fixture")["version"]
    return memory.add(
        memory.Add(fact=fact, request_id=db.uid(), version=version, **kwargs), "fixture"
    )


async def run(msg, prev=None, model=scripted):
    rid = submit(
        msg, prev["sid"] if prev else None, prev["version"] if prev else 0, key=db.uid()
    )
    await Runtime(shopping, model).run(rid)
    r = runs.read(rid)
    assert r["state"] == "Completed", runs.events(rid)
    return r


async def extract(system, ctx):
    assert "Memory Agent" in system
    return json.dumps({"items": [{"quote": x} for x in ctx["片段"]]}), 42


async def test_categories_and_parallel_research(account):
    add("看重售后")
    add("不接受入耳式", strength="hard")
    add("偏好小屏", scope="手机")
    add("喜欢宽口", category="生活类", scope="水杯")
    add("平时戴眼镜", category="个人画像")
    add("优先降噪", scope="耳机", scene="通勤")
    barrier = asyncio.Barrier(2)

    async def model(system, ctx):
        assert "Memory Agent" not in system
        if shopping.ROOT not in system and not ctx["已执行"]:
            assert "适用偏好" not in ctx
            await asyncio.wait_for(barrier.wait(), 2)
        return await scripted(system, ctx)

    r = await run("给我自己选通勤耳机，预算800", model=model)
    assert r["needs"]["no_in_ear"]
    assert set(r["memory_used"]) == {
        "看重售后",
        "不接受入耳式",
        "平时戴眼镜",
        "优先降噪",
    }
    assert r["batches"] == 1 and r["tools"] == 3
    assert r["tasks"]["memory.1"]["ended"] <= r["tasks"]["1.1"]["started"]
    assert "眼镜" in r["tasks"]["1.2"]["observations"][0]["args"]["query"]
    with db.engine.connect() as c:
        assert (
            c.scalar(
                text("SELECT count(*) FROM memory_overviews WHERE category='电子类'")
            )
            == 1
        )
    assert {x["fact"] for x in agent.read_views(r, "手机", False)[1]} == {
        "看重售后",
        "偏好小屏",
    }
    assert "佩戴" not in json.dumps(
        diagnostics.expanded(r, [], "conversation", 0), ensure_ascii=False
    )
    gift = await run("其实是给爸爸买，他喜欢入耳式", r)
    assert not gift["needs"]["no_in_ear"] and "memory_used" not in gift
    assert not gift["previous"] and not gift["cache"]
    this = await run("这次我想试试入耳式", await run("自己选耳机"))
    assert this["needs"]["no_in_ear"] is False
    assert (await run("自己选耳机"))["needs"]["no_in_ear"]


async def test_background_and_history(account):
    first = await run("我一直不接受入耳式耳机，这次预算800")
    assert not memory.overview(account)["groups"]
    assert await agent.process(extract)
    saved = memory.overview(account)["groups"]["电子类"]
    assert len(saved) == 1 and saved[0]["strength"] == "hard"
    assert (await run("给我自己挑耳机"))["needs"]["no_in_ear"]
    rec = await run("以前为什么排除入耳式")
    assert "我一直不接受入耳式耳机" in rec["result"]["text"]
    assert not rec["models"] and not rec["tools"]
    await run("我一直不接受入耳式耳机")
    assert await agent.process(extract)
    assert len(memory.detail(saved[0]["id"], account)["sources"]) == 2
    history.delete(first["sid"], account, history.Delete(confirm=True, version=1))
    assert len(memory.detail(saved[0]["id"], account)["sources"]) == 1
    await run("以后都能接受入耳式耳机了")
    assert await agent.process(extract)
    assert not (await run("我想选耳机"))["needs"]["no_in_ear"]


async def test_revoke_inflight_and_forget(account):
    add("排除入耳式", strength="hard")
    rid = submit("自己买耳机")

    async def closing(system, ctx):
        memory.configure(
            memory.Settings(enabled=False, version=2, request_id="stop"), account
        )
        return await scripted(system, ctx)

    await Runtime(shopping, closing).run(rid)
    assert runs.read(rid)["state"] == "Cancelled"
    assert not (await run("我想买耳机"))["needs"]["no_in_ear"]
    memory.configure(memory.Settings(enabled=True, version=3, request_id="on"), account)
    await run("我平时戴眼镜")

    async def forget(system, ctx):
        x = await run("请忘掉排除入耳式")
        assert "已删除" in x["result"]["text"]
        return await extract(system, ctx)

    await agent.process(forget)
    assert memory.overview(account)["groups"] == {}


async def test_fault_recovery_and_delete_source(account, monkeypatch):
    r = await run("我一直不接受入耳式耳机")

    async def fail(*args):
        raise TimeoutError

    assert await agent.process(fail)
    with db.engine.begin() as c:
        assert c.scalar(text("SELECT status FROM memory_jobs")) == "pending"
        c.execute(text("UPDATE memory_jobs SET available_at=now()"))
    await agent.process(extract)
    with monkeypatch.context() as m:

        def unavailable(*args):
            raise TimeoutError

        m.setattr(agent, "read_views", unavailable)
        result = await run("给我自己选耳机")
        assert not result["needs"]["no_in_ear"] and result["batches"]
    history.delete(r["sid"], account, history.Delete(confirm=True, version=1))
    assert not memory.overview(account)["groups"]


async def test_api(account):
    url = "/api/me/memory"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app),
        base_url="http://testserver",
        headers={"origin": "http://testserver"},
    ) as c:
        assert (await c.get(url)).status_code == 401
        await shopper(c)
        payload = {"version": 1, "request_id": "1", "fact": "测试偏好"}
        res = await c.post(url + "/items", json=payload)
        assert res.status_code == 200, res.text
        item = res.json()["groups"]["电子类"][0]
        assert (await c.post(url + "/items", json=payload)).json() == res.json()
        assert (
            await c.post(url + "/items", json={**payload, "fact": "其他"})
        ).status_code == 409
        endpoint = url + "/items/" + item["id"]
        with pytest.raises(db.Missing):
            memory.detail(item["id"], "stranger")
        assert (
            await c.patch(
                endpoint, json={"version": 1, "request_id": "2", "enabled": False}
            )
        ).status_code == 409
        assert (
            await c.patch(
                endpoint, json={"version": 2, "request_id": "2", "enabled": False}
            )
        ).status_code == 200
        assert (
            await c.request("DELETE", endpoint, json={"version": 3, "request_id": "3"})
        ).json()["groups"] == {}


async def test_fuzzy_recall_limits_and_source_privacy(account):
    add("我的甲款久戴夹头", scope="耳机", strength="experience")
    add("喜欢小屏", scope="手机")
    attempts = []

    async def choose(system, ctx):
        attempts.append(ctx)
        assert "Memory Agent" in system
        item = next(x for x in ctx["摘要"] if x["scope"] == "耳机")
        return json.dumps({"ids": [item["id"], "untrusted"]}), 66

    r = await run("上次戴久了不舒服的是哪款", model=choose)
    assert (
        len(attempts) == 1
        and r["models"] == 1
        and r["tokens"] == 66
        and not r.get("reserved")
        and any(
            c["role"] == "Memory Agent" and c["tokens"] == 66 for c in r["model_calls"]
        )
    )
    assert "夹头" in r["result"]["text"] and "小屏" not in r["result"]["text"]
    assert "夹头" not in json.dumps(
        diagnostics.expanded(r, [], "conversation", 0), ensure_ascii=False
    )
    assert "夹头" not in json.dumps(runs.events(r["id"]), ensure_ascii=False)
    with db.engine.begin() as c:
        c.execute(
            text("""INSERT INTO purchases(id,owner_id,name,paid_cents,private_note)
          VALUES('p','fixture','测试耳机',34567,'秘密笔记')""")
        )
    view = add("", purchase_id="p", scope="耳机")
    assert "已购 测试耳机" in str(view)
    assert "秘密笔记" not in str(view) and "34567" not in str(view)
    assert "秘密笔记" not in str(await run("自己选耳机"))


async def test_restart_and_preference_conflict(account):
    await run("我一直不接受入耳式")
    assert agent.claim()
    worker = asyncio.create_task(agent.worker(Runtime(shopping, extract)))
    try:
        async with asyncio.timeout(5):
            while not memory.overview(account)["groups"]:
                await asyncio.sleep(0.02)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    await run("我平时可以接受入耳式")
    assert await agent.process(extract)
    assert memory.overview(account)["groups"]["电子类"][0]["status"] == "conflict"
    assert not (await run("我想买耳机"))["needs"]["no_in_ear"]


async def test_ignore_previous_preference_on_recovery(account):
    saved = add("不接受入耳式", strength="hard")["groups"]["电子类"][0]
    r = await run("帮我选耳机")
    assert r["needs"]["no_in_ear"] is True
    follow = await run("刚才两款有什么区别", r)
    assert not any(e["kind"] == "memory_start" for e in runs.events(follow["id"]))
    assert follow["needs"]["no_in_ear"] is True
    memory.delete(saved["id"], memory.Change(request_id="del", version=2), account)
    after = await run("刚才两款有什么区别", follow)
    assert not after["previous"] and not after["needs"]["no_in_ear"]
    assert not after.get("memory_used")
    assert not policy.candidates(
        {
            "delta": {
                "kind": "message",
                "text": "这次预算800，以后给爸爸买耳机，暂时不买入耳式",
            }
        }
    )


async def test_rejected_candidate_and_ordinary_chat_override(account):
    first = await run("请记住我一直不接受入耳式")

    async def fabricated(system, ctx):
        return json.dumps({"items": [{"quote": "我的预算一直是 9999 元"}]}), 20

    await agent.process(fabricated)
    assert not memory.overview(account)["groups"]
    assert first["needs"]["no_in_ear"] is None
    view = add("不接受入耳式", strength="hard")
    active = await run("自己选耳机", first)
    assert active["needs"]["no_in_ear"]
    memory.edit(
        view["groups"]["电子类"][0]["id"],
        memory.Edit(version=view["version"], request_id="change", enabled=False),
        account,
    )
    assert (await run("自己选耳机", active))["needs"]["no_in_ear"] is None
