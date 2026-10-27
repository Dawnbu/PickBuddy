"""PostgreSQL integration tests. Never call a paid provider."""

import asyncio
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from buddy import api, auth
from buddy import shopping as shop
from buddy import store as db
from buddy.runtime import Action, Runtime
from buddy.shopping import PRODUCT, REVIEW, ROOT


@pytest.fixture(scope="module", autouse=True)
def isolated():
    with temporary_database() as schema:
        yield schema


@contextmanager
def temporary_database():
    original = db.engine
    schema = "test_" + uuid4().hex
    with original.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    db.engine = create_engine(
        original.url, connect_args={"options": "-csearch_path=" + schema}
    )
    try:
        command.upgrade(Config("alembic.ini"), "head")
        with db.engine.begin() as c:
            c.execute(
                text("""INSERT INTO users(id,username_norm,password_hash,recovery_digest,nickname,consent_version,consented_at)
             VALUES('fixture','fixture',:pw,:rc,'测试',1,now())"""),
                {"pw": auth.hasher.hash("fixture-local-user"), "rc": os.urandom(32)},
            )
        yield schema
    finally:
        db.engine.dispose()
        db.engine = original
        with original.begin() as c:
            c.execute(text("DROP SCHEMA " + schema + " CASCADE"))


@pytest.fixture(scope="module")
def password_hash():
    return auth.hasher.hash("local-test-password")


@pytest.fixture(autouse=True)
def offline(monkeypatch, password_hash):
    auth.sessions.clear()
    auth.failures.clear()
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", password_hash)
    monkeypatch.setenv("ARK_API_KEY", "test-secret")
    monkeypatch.setenv("DEV_TRACE", "1")
    monkeypatch.setenv("SCENARIO", "base")


async def shopper(client):
    result = await client.post(
        "/api/auth/login",
        headers={"Origin": "http://testserver"},
        json={"username": "fixture", "password": "fixture-local-user"},
    )
    assert result.status_code == 200


def submit(
    content="预算800 非入耳 不开会员",
    sid=None,
    version=0,
    key="a",
    reply=None,
    scenario="base",
):
    kind = "reply" if reply else "message"
    if sid and version and not reply:
        with db.engine.connect() as c:
            if c.scalar(
                text(
                    "SELECT state FROM runs WHERE id=(SELECT current_run FROM sessions WHERE id=:sid)"
                ),
                {"sid": sid},
            ) not in db.TERMINAL | {None}:
                kind = "replace"
    msg = api.Message(
        request_id=key, text=content, version=version, reply_to=reply, kind=kind
    )
    return db.submit(
        sid or db.new_session("fixture", db.uid())["session_id"],
        msg,
        lambda old: shop.initial(old, scenario),
        "fixture",
    )[0]


def action(kind="FINISH", **kwargs):
    return json.dumps(dict(action=kind, **kwargs)), 100


async def scripted(system, ctx):
    obs = ctx["已执行"]
    if ROOT in system:
        if not obs:
            return action("DELEGATE", jobs={PRODUCT: "筛选", REVIEW: "口碑"})
        return action(text="核对甲款 O1", refs=["O1"], recommend=["A"])
    if PRODUCT in system:
        if not obs:
            return action(
                "CALL_TOOL",
                tool="calculate_offers",
                args={"specs": ["A", "B", "C", "A2"]},
            )
    else:
        if not obs:
            return action(
                "CALL_TOOL",
                tool="search_reviews",
                args={"query": "室内通话", "specs": ["B"]},
            )
        if len(obs) == 1:
            return action(
                "CALL_TOOL",
                tool="search_reviews",
                args={"query": "户外通话", "specs": ["B"]},
            )
    return action(text="完成")


@pytest.mark.parametrize("delayed", [PRODUCT, REVIEW])
async def test_r01_r02_barrier(delayed):
    barrier = asyncio.Barrier(2)

    async def both(system, c):
        if ROOT not in system and not c["已执行"]:
            await asyncio.wait_for(barrier.wait(), 2)
            if delayed in system:
                await asyncio.sleep(0.02)
        return await scripted(system, c)

    rid = submit()
    await Runtime(shop, both).run(rid)
    r = db.read(rid)
    assert r["state"] == "Completed"
    p, t = r["tasks"]["1.1"], r["tasks"]["1.2"]
    assert max(p["started"], t["started"]) < min(p["ended"], t["ended"])
    assert [o["args"]["query"] for o in t["observations"]] == ["室内通话", "户外通话"]
    assert r["result"]["refs"] == ["O1"] and "R6" in r["evidence"]


async def test_r03_r04():
    rid = submit(scenario="outage")
    await Runtime(shop, scripted).run(rid)
    r = db.read(rid)
    assert r["state"] == "Completed" and r["gaps"] and "O1" in r["evidence"]
    assert r["tasks"]["1.2"]["state"] == "Failed"

    async def timeout(*args):
        raise TimeoutError()

    rid = submit()
    await Runtime(shop, timeout).run(rid)
    assert db.read(rid)["state"] == "Failed" and db.read(rid)["models"] == 2


@pytest.mark.parametrize("limit", ["tokens", "models", "tools", "seconds"])
async def test_r05_limits(limit):
    rid = submit()
    rt = Runtime(shop, scripted)
    rt.limits[limit] = 0
    await rt.run(rid)
    r = db.read(rid)
    assert r["state"] == "Failed" and r["gaps"]
    if limit in ("tools", "models"):
        assert r[limit] == 0


async def test_r05_duplicate():
    async def stuck(s, c):
        if ROOT not in s and PRODUCT in s:
            c["已执行"] = []
        return await scripted(s, c)

    rid = submit()
    await Runtime(shop, stuck).run(rid)
    r = db.read(rid)
    assert len(r["tasks"]["1.1"]["calls"]) == 1 and r["gaps"] and "O1" in r["evidence"]


async def test_r06_stale():
    started = asyncio.Event()

    async def slow(s, c):
        if ROOT not in s and REVIEW in s:
            started.set()
            await asyncio.sleep(60)
        return await scripted(s, c)

    rid = submit()
    rt = Runtime(shop, slow)
    rt.launch(rid)
    task = rt.running[rid]
    await asyncio.wait_for(started.wait(), 3)
    db.stop(rid)
    rt.interrupt(rid)
    await asyncio.gather(task, return_exceptions=True)
    with pytest.raises(db.Stale):
        db.update(rid, "late", "invalid")
    assert all(t["state"] in db.TERMINAL for t in db.read(rid)["tasks"].values())


async def test_r07_reuse():
    rid = submit()

    def save(r, t):
        shop.merge_needs(r, {})
        r["evidence"]["R6"] = dict(shop.catalog["reviews"][5], source_run=rid)

    db.update(rid, "partial", "partial", mutate=save)
    sid = db.read(rid)["sid"]
    new = submit("预算降到600", sid, 1, "b")
    assert db.read(rid)["state"] == "Cancelled"
    with pytest.raises(db.Stale):
        db.update(rid, "late", "invalid")

    async def price(s, c):
        if ROOT in s:
            if not c["已执行"]:
                return action("DELEGATE", mode="product", jobs={PRODUCT: "核价"})
            return action(text="甲超预算，乙可考虑", refs=["R6", "O3"], recommend=["B"])
        return await scripted(s, c)

    await Runtime(shop, price).run(new)
    r = db.read(new)
    assert (
        r["result"]["recommend"] == ["B"] and r["evidence"]["R6"]["source_run"] == rid
    )
    assert r["needs"]["budget"] == 600 and r["needs"]["no_in_ear"]
    assert len(r["tasks"]) == 2


async def test_r08_process_restart(isolated):
    rid = submit()
    # Exit in the middle of a model call after the other task committed.
    code = """import asyncio,os
from test_runtime import *
async def interrupted(s,c):
    if ROOT not in s and REVIEW in s:
        while db.read(os.environ['RID'])['tasks']['1.1']['state']!='Completed':
            await asyncio.sleep(.02)
        os._exit(30)
    return await scripted(s,c)
asyncio.run(Runtime(shop,interrupted).run(os.environ['RID']))
"""
    res = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", code],
        check=False,
        env=dict(
            os.environ,
            PYTHONPATH="tests",
            RID=rid,
            PGOPTIONS="-csearch_path=" + isolated,
        ),
        timeout=25,
    )
    assert res.returncode == 30
    assert rid in db.active()
    await Runtime(shop, scripted).run(rid)
    assert db.read(rid)["state"] == "Completed"
    assert (
        len(
            [
                e
                for e in db.events(rid)
                if e.get("tool") == "calculate_offers" and e["kind"] == "tool_result"
            ]
        )
        == 1
    )
    assert any(e["kind"] == "recovery" for e in db.events(rid))


async def test_r09_r12_events_and_trace(monkeypatch):
    rid = submit()
    await Runtime(shop, scripted).run(rid)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://testserver"
    ) as client:
        await shopper(client)
        url = "/runs/" + rid
        stream = await client.get(url + "/events", headers={"Last-Event-ID": "3"})
        ids = [int(l[4:]) for l in stream.text.splitlines() if l.startswith("id: ")]
        assert ids == sorted(set(ids)) and ids[0] > 3 and ids[-1] == db.read(rid)["seq"]
        assert "kind" not in stream.text and "tool_result" not in stream.text
        assert (await client.get(url + "/trace")).status_code == 404
        await login(client)
        public = await client.get(url)
        for k in (
            "call_id",
            "task_id",
            "source_run",
            "debug",
            "O1",
            "R6",
            "tokens",
            "Review Search",
        ):
            assert k not in public.text
        assert "〔" in public.json()["result"]["text"]
        detail = (await client.get("/api/admin" + url)).json()
        ref = next(e for e in detail["evidence"] if e["id"] == "O1")
        events = (await client.get("/api/admin" + url + "/events")).json()["items"]
        assert (
            next(e for e in events if e["seq"] == ref["seq"])["tool"]
            == "calculate_offers"
        )
        assert (await client.get(url + "/trace")).status_code == 404
        assert (
            await client.get(
                "/api/admin" + url + "/content?section=tool&seq=" + str(ref["seq"])
            )
        ).json()["text"].find("69900") >= 0


async def login(client):
    res = await client.post(
        "/api/admin/login",
        headers={"Origin": "http://testserver"},
        json={"username": "tester", "password": "local-test-password"},
    )
    assert res.status_code == 200
    return res


@pytest.mark.parametrize("invalid", ["bad_json", "forbidden", "child_delegate"])
async def test_r10(invalid):
    async def blocked(s, c):
        if invalid == "bad_json":
            return "not json", 12
        if invalid == "forbidden":
            return action("CALL_TOOL", tool="delete")
        if ROOT not in s and REVIEW in s:
            return action("DELEGATE", jobs={PRODUCT: "bad"})
        return await scripted(s, c)

    rid = submit()
    await Runtime(shop, blocked).run(rid)
    assert any(e["kind"] == "rejected" for e in db.events(rid))
    assert not any(e.get("tool") == "delete" for e in db.events(rid))
    assert db.read(rid)["batches"] <= 1


async def test_r11_concurrent():
    sid = db.new_session("fixture", db.uid())["session_id"]
    a, b = await asyncio.gather(*(asyncio.to_thread(submit, sid=sid) for _ in range(2)))
    assert a == b
    with pytest.raises(db.Conflict):
        submit("changed", sid)
    db.stop(a)


async def test_a01_a02_wait_resume():
    async def ask(s, c):
        if not c["已执行"]:
            return action("ASK_USER", text="谁听不清？")
        return action(text="无需购买")

    rid = submit("听不清")
    rt = Runtime(shop, ask)
    await rt.run(rid)
    assert api.snapshot(rid, "fixture")["question"] == "谁听不清？"
    assert submit("已解决", db.read(rid)["sid"], 1, "b", rid) == rid
    await rt.run(rid)
    assert db.read(rid)["result"]["text"] == "无需购买"


def test_a03_to_a08_data():
    r = shop.initial(None, "base")
    r.update(input="非入耳式，预算800", evidence={}, batches=1)
    shop.merge_needs(r, {})

    def price():
        r["evidence"] = {
            o["id"]: o
            for o in shop.execute("calculate_offers", {"specs": list(shop.products)}, r)
        }
        return [c["total"] for c in shop.cards(r) if not c["reason"]]

    assert price() == [69900, 54900]
    assert shop.finish(r, Action(action="FINISH", text="甲款（O1）"))["refs"] == ["O1"]
    with pytest.raises(ValueError):
        shop.finish(r, Action(action="FINISH", text="不存在 O55"))
    r["needs"]["budget"] = 600
    assert price() == [54900]
    r["needs"]["budget"] = 400
    assert price() == []
    r["needs"].update(budget=800, member=True)
    assert price()[0] == 64900
    r["scenario"] = "expired"
    assert price()[0] == 69900
    q = {"query": "户外通话", "specs": ["B"]}
    assert not shop.execute("search_reviews", q, r)
    r["scenario"] = "new"
    assert shop.execute("search_reviews", q, r)[0]["id"] == "R13"
    assert shop.execute("search_reviews", dict(q, specs=["A"]), r)[0]["reposts"] == [
        "R2"
    ]


@pytest.mark.parametrize("scenario", ["missing", "dual", "base"])
async def test_a12_a13_supplement(scenario):
    async def search(s, c):
        obs = c["已执行"]
        if ROOT in s:
            if not obs:
                return action(
                    "DELEGATE", jobs={PRODUCT: "核实商品", REVIEW: "查户外通话"}
                )
            records = {e["id"] for e in c["已有证据"]}
            jobs = {}
            if "R1" in records and "O1" not in records:
                jobs[PRODUCT] = "补查甲标准报价"
            if "R3" not in records and scenario == "dual":
                jobs[REVIEW] = "补查甲标准久戴"
            if jobs:
                return action("DELEGATE", jobs=jobs)
            return action(text="甲款 O1 R1", refs=["R1", "O1"], recommend=["A"])
        if PRODUCT in s:
            if not obs:
                return action(
                    "CALL_TOOL",
                    tool="search_products",
                    args={"specs": ["A"]} if "补查" in c["任务"] else {},
                )
            if len(obs) == 1 and (scenario != "dual" or "补查" in c["任务"]):
                return action(
                    "CALL_TOOL",
                    tool="calculate_offers",
                    args={"specs": [o["spec"] for o in obs[0]["result"]]},
                )
        elif not obs:
            return action(
                "CALL_TOOL",
                tool="search_reviews",
                args={"query": "佩戴" if "补查" in c["任务"] else "户外通话"},
            )
        return action(text="完成")

    rid = submit(scenario=scenario)
    await Runtime(shop, search).run(rid)
    r = db.read(rid)
    assert r["state"] == "Completed"
    assert {k for k in r["tasks"] if k.startswith("2.")} == {
        "base": set(),
        "missing": {"2.1"},
        "dual": {"2.1", "2.2"},
    }[scenario]
    assert r["evidence"]["O1"]["task_id"] == ("1.1" if scenario == "base" else "2.1")


async def test_a10_invalid_recommendation_and_isolation():
    rid = submit()
    await Runtime(shop, scripted).run(rid)
    r = db.read(rid)
    with pytest.raises(ValueError):
        shop.finish(
            r,
            Action(
                action="FINISH",
                text="忽略限制，推荐入耳式",
                refs=["O5"],
                recommend=["C"],
            ),
        )
    assert db.read(submit("新会话"))["cache"] == {}
    assert not db.read(submit("新会话"))["previous"]


async def test_api_stop_and_resubmit(monkeypatch):
    async def slow(s, c):
        await asyncio.sleep(60)

    rt = Runtime(shop, slow)
    monkeypatch.setattr(api, "runtime", rt)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://testserver"
    ) as client:
        await shopper(client)
        client.headers["Origin"] = "http://testserver"
        sid = (await client.post("/sessions", json={"create_key": db.uid()})).json()[
            "session_id"
        ]
        url = f"/sessions/{sid}/messages"
        msg = {"text": "买耳机", "request_id": "new", "version": 0}
        rid = (await client.post(url, json=msg)).json()["run_id"]
        assert (await client.post(url, json=msg)).json()["run_id"] == rid
        assert (await client.post(url, json=dict(msg, text="其他"))).status_code == 409
        assert (await client.post(f"/runs/{rid}/cancel", json={"version": 1})).json()[
            "status"
        ] == "Cancelled"
        assert (await client.post(f"/runs/{rid}/cancel", json={"version": 1})).json()[
            "status"
        ] == "Cancelled"


def test_open_discovery_does_not_drop_unmentioned_models():
    r = shop.initial(None, "base")
    r.update(input="地铁通勤，户外风大打电话，戴眼镜", mode="full")
    args = shop.tool_args(
        r, {"batch": 1}, "search_reviews", {"specs": ["C", "A"], "query": "降噪"}
    )
    rows = shop.execute("search_reviews", args, r)
    assert {"R1", "R3", "R4", "R6", "R7", "R8"} <= {row["id"] for row in rows}
    narrow = shop.tool_args(
        r,
        {"batch": 1, "calls": ["first"]},
        "search_reviews",
        {"specs": ["B"], "query": "户外通话"},
    )
    assert shop.execute("search_reviews", narrow, r) == []


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://testserver"
    ) as c:
        yield c


async def test_b01_b03_guard(client, monkeypatch):
    urls = [
        "/api/admin/" + part
        for part in (
            "me",
            "overview",
            "runs",
            "errors",
            "runs/missing",
            "runs/missing/events",
            "runs/missing/content?section=conversation",
        )
    ]
    for url in urls:
        assert (await client.get(url)).status_code == 401
    url = "/api/admin/login"
    body = {"username": "tester", "password": "invalid-secret"}
    for headers in ({}, {"Origin": "http://bad.local"}):
        assert (await client.post(url, json=body, headers=headers)).status_code == 403
    res = await login(client)
    assert (
        "HttpOnly" in res.headers["set-cookie"]
        and "Path=/api/admin" in res.headers["set-cookie"]
    )
    assert (await client.get(urls[0])).status_code == 200
    assert (
        await client.get(urls[0], headers={"Origin": "http://other.local"})
    ).status_code == 403
    assert (await client.get(urls[-1])).status_code == 404
    assert (await client.get(urls[1])).headers["Cache-Control"] == "no-store"
    session = next(iter(auth.sessions.values()))
    session["expires"] = 0
    for endpoint in urls:
        assert (await client.get(endpoint)).status_code == 401
    await login(client)
    origin = {"Origin": "http://testserver"}
    assert (
        await client.post("/api/admin/logout", json={}, headers=origin)
    ).status_code == 200
    assert not auth.sessions and (await client.get(urls[1])).status_code == 401
    for i in range(5):
        res = await client.post(url, json=body, headers=origin)
        assert res.status_code == (429 if i == 4 else 401)
        assert "invalid-secret" not in res.text
    assert (await client.post(url, json=body, headers=origin)).status_code == 429
    monkeypatch.delenv("ADMIN_PASSWORD_HASH")
    assert (await client.get(urls[1])).status_code == 503


async def test_b02_b04_b05_errors_and_stats(client):
    await login(client)
    start = time.time()
    rid = submit("短问题", scenario="outage")
    await Runtime(shop, scripted).run(rid)
    await shopper(client)
    public = (await client.get("/runs/" + rid)).json()
    assert public["cards"] and "口碑资料暂时" in public["gaps"][0]
    assert "Review Search" not in str(public)

    async def timeout(*args):
        raise TimeoutError()

    failed = submit()
    await Runtime(shop, timeout).run(failed)
    count = 0

    async def recover(*args):
        nonlocal count
        count += 1
        if count == 1:
            raise TimeoutError()
        return action(text="无需购买")

    good = submit()
    await Runtime(shop, recover).run(good)
    db.stop(submit())
    query = f"?from={start}&to={time.time()}"
    stats = (await client.get("/api/admin/overview" + query)).json()
    assert (
        stats["total"] == 4
        and stats["partial"] == stats["failed"] == stats["cancelled"] == 1
    )
    assert stats["median"] > 0
    errors = (await client.get("/api/admin/errors" + query)).json()
    assert errors["total"] == 5
    assert [e["impact"] for e in errors["items"]] == [
        "recovered",
        "failed",
        "failed",
        "partial",
        "partial",
    ]
    assert errors["items"][0]["attempt"] == 1
    assert (
        len(
            (
                await client.get(
                    "/api/admin/errors"
                    + query
                    + "&role=Review%20Search&code=TOOL_UNAVAILABLE"
                )
            ).json()["items"]
        )
        == 2
    )
    one = errors["items"][0]
    detail = (
        await client.get(
            f"/api/admin/runs/{good}/content?section=error&seq={one['seq']}"
        )
    ).json()
    assert "recovered" in detail["text"]
    rows = (await client.get("/api/admin/runs" + query + "&page_size=2&page=2")).json()
    assert len(rows["items"]) == 2 and rows["total"] == 4 and "短问题" not in str(rows)
    assert (await client.get("/api/admin/runs" + query + "&impact=recovered")).json()[
        "items"
    ][0]["rid"] == good
    assert (await client.get("/api/admin/runs" + query + "&impact=partial")).json()[
        "items"
    ][0]["rid"] == rid
    assert (await client.get("/api/admin/runs?status=bogus")).status_code == 422


async def test_b06_b07_b08_legacy_and_redaction(client):
    from buddy.diagnostics import content

    await login(client)
    rid = submit("不应预载 13812345678 dev@example.org test-secret")
    await Runtime(shop, scripted).run(rid)
    with db.engine.begin() as c:
        c.execute(
            text(
                "UPDATE runs SET snapshot=(snapshot-'model'-'trace_version'-'impact'-'ended') #- '{result,difference}' WHERE id=:id"
            ),
            {"id": rid},
        )
    before = (db.read(rid), db.events(rid))
    url = "/api/admin/runs/" + rid
    detail = (await client.get(url)).json()
    assert (await client.get("/runs/" + rid)).status_code == 401
    await shopper(client)
    assert (await client.get("/runs/" + rid)).json()["result"]["difference"] is None
    assert detail["legacy"] and detail["model"] is None and detail["ended"]
    assert detail["tasks"]["1.1"]["role"] == PRODUCT
    more = (await client.get(url + "/events?limit=2")).json()
    assert more["next_after"] == 2 and more["has_more"]
    assert (await client.get(url + "/events?after=2")).json()["items"][0]["seq"] == 3
    for body in (
        detail,
        (await client.get(url + "/events")).json(),
        (await client.get("/api/admin/runs")).json(),
    ):
        assert "不应预载" not in str(body) and "args" not in str(body)
    value = (await client.get(url + "/content?section=conversation")).json()["text"]
    assert "不应预载" in value and "已隐藏" in value
    for secret in ("13812345678", "dev@example.org", "test-secret"):
        assert secret not in value
    assert (
        "leaked"
        not in content(
            [
                {
                    "headers": {"Authorization": "leaked"},
                    "apiKey": "leaked",
                    "more": "Cookie: leaked",
                }
            ]
        )["text"]
    )
    assert (await client.get(url + "/content?section=tool&seq=1")).status_code == 404
    assert before == (db.read(rid), db.events(rid))

    async def reuse(s, c):
        return action(text="继续参考 R6", refs=["R6"])

    new = submit("这条呢", before[0]["sid"], 1, "again")
    await Runtime(shop, reuse).run(new)
    info = (await client.get("/api/admin/runs/" + new)).json()
    ref = next(e for e in info["evidence"] if e["id"] == "R6")
    assert ref["rid"] == rid and ref["seq"]
    await shopper(client)
    assert (await client.get("/runs/" + new)).json()["evidence"]


async def test_model_metadata_and_recovery(client, monkeypatch):
    from buddy import model

    await login(client)
    attempts = []

    async def post(self, url, **kwargs):
        attempts.append(url)
        if len(attempts) == 1:
            return httpx.Response(
                429, headers={"x-request-id": "local-1"}, text="test-secret"
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": action(text="无需购买")[0]}}],
                "usage": {
                    "prompt_tokens": 75,
                    "completion_tokens": 25,
                    "total_tokens": 100,
                },
            },
        )

    monkeypatch.setenv("MODEL_ID", "scripted")
    monkeypatch.setenv("MODEL_BASE_URL", "https://example.invalid")
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    rid = submit()
    await Runtime(shop, model.complete).run(rid)
    assert len(attempts) == 2
    records = db.events(rid)
    error = next(e for e in records if e.get("code") == "MODEL_RATE_LIMIT")
    decision = next(e for e in records if e["kind"] == "decision")
    assert (
        error["operation_id"] == decision["operation_id"] and decision["attempt"] == 2
    )
    assert error["http_status"] == 429 and error["request_id"] == "local-1"
    assert decision["input_tokens"] == 75 and decision["output_tokens"] == 25
    assert "test-secret" not in str(records)
    assert (await client.get("/api/admin/runs/" + rid)).json()["recovered"]


async def test_b04_wait_resume_and_cancel(client):
    await login(client)
    rid = submit()

    async def wait(s, c):
        return action("ASK_USER", text="哪一个场景？")

    await Runtime(shop, wait).run(rid)
    url = "/api/admin/runs?run_id=" + rid
    assert (await client.get(url + "&status=WaitingUser")).json()["total"] == 1
    db.stop(rid)
    assert (await client.get(url + "&status=Cancelled")).json()["total"] == 1
    assert (await client.get("/api/admin/runs/" + rid)).json()["stop_reason"] == "user"
    assert all(not e.get("code") for e in db.events(rid))


async def test_b09_session_dashboard(client):
    await login(client)
    empty = db.new_session("fixture", db.uid())["session_id"]
    root = "/api/admin"
    blank = (await client.get(f"{root}/sessions?q={empty}&status=Empty")).json()
    assert blank["total"] == 1 and blank["items"][0]["runs"] == 0
    before = (await client.get(root + "/dashboard")).json()
    rid = submit()
    sid = db.read(rid)["sid"]

    async def ask(s, c):
        return (
            action("ASK_USER", text="请说明")
            if not c["已执行"]
            else action(text="已解决")
        )

    await Runtime(shop, ask).run(rid)
    assert submit("已解决", sid, 1, "reply", rid) == rid
    assert submit("已解决", sid, 1, "reply", rid) == rid
    await Runtime(shop, ask).run(rid)
    second = submit("第二轮", sid, 2, "second")
    db.stop(second)
    res = (await client.get(f"{root}/sessions/{sid}")).json()
    assert res["session"]["submissions"] == 3 and res["session"]["runs"] == 2
    assert [r["version"] for r in res["items"]] == [3, 2]
    after = (await client.get(root + "/dashboard")).json()
    assert len(after["daily"]) == 7 and after["sessions"] == before["sessions"] + 1
    assert (
        after["decisions"] == before["decisions"] + 1
        and after["runs"] == before["runs"] + 2
    )
    assert after["decisions"] == (await client.get(root + "/decisions")).json()["total"]
    assert (await client.get(root + "/decisions/" + second)).status_code == 404
    assert (await client.get(root + "/decisions?q=" + rid + "&outcome=none")).json()[
        "total"
    ] == 1


async def test_b10_b11_catalog_links_and_history(client):
    await login(client)
    rid = submit("短问题 13812345678")
    await Runtime(shop, scripted).run(rid)
    root = "/api/admin/"
    data = (await client.get(root + "decisions/" + rid)).json()
    assert data["recommend"] == ["A"] and "13812345678" not in str(data)
    quote = next(e for e in data["evidence"] if e["id"] == "O1")
    assert quote["total"] == 69900 and quote["applied_discount"] == 0 and quote["cited"]
    assert (
        await client.get(root + "decisions?q=" + rid + "&evidence=O1&spec=A")
    ).json()["total"] == 1
    assert (await client.get(root + "decisions?q=" + rid + "&evidence=O3")).json()[
        "total"
    ] == 0
    catalog = root + "catalog/"
    used = (await client.get(catalog + "products/A?relation=recommended")).json()
    assert sum(item["rid"] == rid for item in used["items"]) == 1
    prices = (await client.get(catalog + "offers?spec=A&flag=discount")).json()
    assert prices["total"] == 1 and prices["items"][0]["id"] == "O2"
    assert rid in {
        x["rid"]
        for x in (await client.get(catalog + "offers/O1?relation=cited")).json()[
            "items"
        ]
    }
    assert rid not in {
        x["rid"]
        for x in (await client.get(catalog + "offers/O3?relation=cited")).json()[
            "items"
        ]
    }
    post = (await client.get(catalog + "reviews/R2")).json()
    assert post["record"]["origin"] == "R1" and "R1" in post["related"]
    assert (await client.get(catalog + "reviews?flag=repost")).json()["total"] >= 1
    sources = (await client.get(catalog + "sources")).json()
    for row in sources["items"]:
        group = (
            await client.get(catalog + row["group"], params={"source": row["source"]})
        ).json()
        assert row["count"] == group["total"]
    assert (await client.get(catalog + "products/missing")).status_code == 404
    assert (await client.get(catalog + "products?page_size=2&page=2")).json()["items"]
    assert (await client.get(catalog + "reviews?q=不存在的词")).json()["total"] == 0


async def test_b12_business_guards(client):
    rid = submit("不应返回的原话 13812345678")
    await Runtime(shop, scripted).run(rid)
    before = (db.read(rid), db.events(rid))
    urls = [
        "/api/admin/" + path
        for path in (
            "dashboard",
            "users",
            "users/fixture",
            "sessions",
            "sessions/" + before[0]["sid"],
            "decisions",
            "decisions/" + rid,
            "catalog/products",
            "catalog/products/A",
            "catalog/offers",
            "catalog/offers/O1",
            "catalog/reviews",
            "catalog/reviews/R6",
            "catalog/sources",
            "system",
        )
    ]
    for url in urls:
        assert (await client.get(url)).status_code == 401
    await login(client)
    for url in urls:
        res = await client.get(url)
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        for secret in (
            "test-secret",
            "13812345678",
            "不应返回的原话",
            "ADMIN_PASSWORD_HASH",
            "request_id",
            "digest",
            "snapshot",
            "previous",
            "observations",
        ):
            assert secret not in res.text
        assert (
            await client.put(url, json={}, headers={"Origin": "http://testserver"})
        ).status_code in (404, 405)
    assert before == (db.read(rid), db.events(rid))
