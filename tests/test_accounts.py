"""v0.2 account boundaries and durable conversation tests. No external requests."""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from test_runtime import action, login, scripted, temporary_database

from buddy import accounts, api, auth
from buddy import shopping as shop
from buddy import store as db
from buddy.runtime import Action, Runtime


@pytest.fixture(scope="module", autouse=True)
def isolated():
    with temporary_database():
        yield


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    accounts.failures.clear()
    auth.sessions.clear()
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hasher.hash("local-test-password"))
    monkeypatch.setenv("SCENARIO", "base")
    monkeypatch.setattr(api, "runtime", Runtime(shop, scripted))


@asynccontextmanager
async def browser():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app),
        base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as c:
        yield c


async def create(c):
    body = {"username": "u" + uuid4().hex[:12], "password": uuid4().hex}
    res = await c.post("/api/auth/register", json=body)
    assert res.status_code == 200 and "HttpOnly" in res.headers["set-cookie"]
    assert not res.json()["consent"]
    return body, res.json()


async def consent(c, yes=True):
    res = await c.put("/api/me/consent", json={"accepted": yes, "notice_version": 1})
    assert res.json()["consent"] is yes


async def make(c):
    key = {"create_key": db.uid()}
    a, b = await asyncio.gather(
        c.post("/sessions", json=key), c.post("/sessions", json=key)
    )
    assert a.json() == b.json()
    return "/sessions/" + a.json()["session_id"]


def message(version=0, content="通勤 预算800元 不接受入耳式 不开会员", **kwargs):
    return {"text": content, "version": version, "request_id": db.uid(), **kwargs}


async def finish(c, url, data):
    res = await c.post(url + "/messages", json=data)
    assert res.status_code == 200, res.text
    rid = res.json()["run_id"]
    if rid in api.runtime.running:
        await api.runtime.running[rid]
    return (await c.get("/runs/" + rid)).json()


async def test_auth_recovery_profile_and_logout():
    async with browser() as a, browser() as b:
        assert (await a.get("/sessions")).status_code == 401
        credentials, user = await create(a)
        assert (await b.post("/api/auth/login", json=credentials)).status_code == 200
        assert (
            await a.patch("/api/me", json={"nickname": "小林", "avatar_id": 3})
        ).status_code == 200
        assert (await b.get("/api/me")).json()["nickname"] == "小林"
        assert (await a.post("/api/auth/logout", json={})).status_code == 200
        assert (await a.get("/api/me")).status_code == 401
        assert (await b.get("/api/me")).status_code == 200
        reset = {
            "username": credentials["username"],
            "recovery_code": user["recovery_code"],
            "new_password": db.uid(),
        }
        results = await asyncio.gather(
            *(a.post("/api/auth/recover", json=reset) for _ in range(2))
        )
        assert sorted(r.status_code for r in results) == [200, 401]
        assert (await b.get("/api/me")).status_code == 401
        assert (await a.post("/api/auth/login", json=credentials)).status_code == 401
        credentials["password"] = reset["new_password"]
        assert (await b.post("/api/auth/login", json=credentials)).status_code == 200
        pw = {"password": credentials["password"]}
        assert (await b.post("/api/auth/recovery-code", json=pw)).json()[
            "recovery_code"
        ] != reset["recovery_code"]
        assert (
            await b.post("/api/auth/password", json={**pw, "new_password": db.uid()})
        ).status_code == 200
        assert (await b.get("/api/me")).status_code == 401
        with db.engine.connect() as conn:
            row = db.row(conn, "SELECT * FROM users WHERE id=:uid", uid=user["id"])
            assert (
                row.password_hash.startswith("$argon2id$")
                and len(row.recovery_digest) == 32
            )


async def test_boundaries_and_delete():
    async with browser() as a, browser() as b, browser() as admin:
        _, user = await create(a)
        await create(b)
        await consent(b)
        url = await make(a)
        body = message()
        assert (await a.post(url + "/messages", json=body)).status_code == 403
        assert not (await a.get("/sessions")).json()["items"]
        await consent(a)
        r = await finish(a, url, body)
        run = "/runs/" + r["run_id"]
        assert (await b.get("/sessions?q=通勤")).json()["items"] == []
        for path in [url, url + "/messages", run, run + "/events?after=1"]:
            assert (await b.get(path)).status_code == 404
        assert (await b.post(url + "/messages", json=body)).status_code == 404
        assert (await b.post(run + "/cancel", json={"version": 1})).status_code == 404
        rename = {"title": "耳机记录", "title_version": 0}
        assert (await b.patch(url, json=rename)).status_code == 404
        assert (
            await a.patch(url, json=rename, headers={"Origin": "https://invalid.local"})
        ).status_code == 403
        assert (await a.patch(url, json=rename)).status_code == 200
        assert (await a.patch(url, json=rename)).status_code == 409
        assert (await a.get("/sessions?q=通勤")).json()["items"][0][
            "title"
        ] == "耳机记录"
        assert (await a.get("/api/admin/users")).status_code == 401
        await login(admin)
        assert (await admin.get(run)).status_code == 401
        detail = (await admin.get("/api/admin/users/" + user["id"])).json()
        assert detail["items"][0]["id"] == r["session_id"] and user[
            "username"
        ] not in str(detail)
        assert (await admin.get("/api/admin" + url)).json()["revisions"][0][
            "kind"
        ] == "message"
        confirm = {"confirm": True, "version": 1}
        assert (await b.request("DELETE", url, json=confirm)).status_code == 404
        assert (
            await a.request("DELETE", url, json={**confirm, "confirm": False})
        ).status_code == 409
        assert (await a.request("DELETE", url, json=confirm)).status_code == 204
        assert (await a.post(url + "/messages", json=body)).status_code == 404
        assert (await admin.get("/api/admin" + url)).status_code == 404
        with db.engine.connect() as c:
            for table in ("messages", "runs", "need_revisions", "receipts"):
                assert not c.scalar(
                    text(f"SELECT 1 FROM {table} WHERE sid=:sid"),
                    {"sid": r["session_id"]},
                )
            assert not c.scalar(
                text("SELECT 1 FROM events WHERE rid=:rid"), {"rid": r["run_id"]}
            )


async def test_revision_race_and_frozen_history(monkeypatch):
    async def model(s, c):
        if shop.ROOT in s and c["已执行"] and c["需求"]["budget"] == 600:
            return action(text="乙款 O3", refs=["O3"], recommend=["B"])
        return await scripted(s, c)

    monkeypatch.setattr(api, "runtime", Runtime(shop, model))
    async with browser() as a, browser() as b:
        credentials, _ = await create(a)
        await consent(a)
        await b.post("/api/auth/login", json=credentials)
        url = await make(a)
        first = message()
        r = await finish(a, url, first)
        assert r["result"]["difference"] == 15000 and r["comparison"]["specs"] == [
            "A",
            "B",
        ]
        assert (await b.post(url + "/messages", json=first)).json()["run_id"] == r[
            "run_id"
        ]
        edit = message(1, "", kind="edit_needs", changes={"budget": 600})
        res = await asyncio.gather(
            a.post(url + "/messages", json=edit),
            b.post(url + "/messages", json=message(1, "预算改为600元")),
        )
        assert sorted(x.status_code for x in res) == [200, 409]
        second = next(x.json() for x in res if x.status_code == 200)
        if second["run_id"] in api.runtime.running:
            await api.runtime.running[second["run_id"]]
        rows = (await b.get(url + "/messages")).json()["items"]
        assert len(rows) == 4 and rows[3]["view"]["needs"]["budget"] == 600
        assert (
            rows[3]["view"]["comparison"] is None
            and rows[3]["view"]["needs"]["member"] is False
        )
        monkeypatch.setitem(shop.products["A"], "name", "已变更")
        assert (await b.get("/runs/" + r["run_id"])).json()["cards"][0][
            "name"
        ] == "甲款标准版"
        assert (await a.get(url + "/messages?before=3&limit=2")).json()[
            "items"
        ] == rows[:2]
        assert (await a.get(url + "/messages?after=2")).json()["items"] == rows[2:]
        assert (
            await a.post(
                url + "/messages",
                json=message(2, "", kind="edit_needs", changes={"budget": 600}),
            )
        ).status_code == 422
        cleared = await finish(
            b,
            url,
            message(
                2, "", kind="edit_needs", changes={"budget": None, "no_in_ear": False}
            ),
        )
        assert (
            cleared["needs"]["budget"] is None
            and cleared["needs"]["no_in_ear"] is False
        )


async def test_question_and_skip(monkeypatch):
    async def ask(s, c):
        return (
            action("ASK_USER", text="还有其他条件吗？")
            if not c["已执行"]
            else action(text="不必购买")
        )

    monkeypatch.setattr(api, "runtime", Runtime(shop, ask))
    async with browser() as a:
        await create(a)
        await consent(a)
        url = await make(a)
        r = await finish(a, url, message())
        assert r["status"] == "WaitingUser"
        result = await finish(a, url, message(1, "", kind="skip", reply_to=r["run_id"]))
        rows = (await a.get(url + "/messages")).json()["items"]
        assert result["run_id"] == r["run_id"] and result["status"] == "Completed"
        assert [m["kind"] for m in rows] == ["message", "question", "skip", "result"]
        assert rows[1]["body"] == "还有其他条件吗？" and rows[1]["version"] == 1
        assert rows[-1]["version"] == 2 and rows[-1]["body"] == "不必购买"


@pytest.mark.parametrize("remove", [True, False])
async def test_inflight_cancel(monkeypatch, remove):
    started = asyncio.Event()

    async def slow(*args):
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            return action(text="迟到结果")

    monkeypatch.setattr(api, "runtime", Runtime(shop, slow))
    async with browser() as a:
        await create(a)
        await consent(a)
        url = await make(a)
        rid = (await a.post(url + "/messages", json=message())).json()["run_id"]
        await asyncio.wait_for(started.wait(), 3)
        task = api.runtime.running[rid]
        if remove:
            assert (
                await a.request("DELETE", url, json={"confirm": True, "version": 1})
            ).status_code == 204
        else:
            await consent(a, False)
            assert (await a.post(url + "/messages", json=message(1))).status_code == 403
        await asyncio.wait_for(task, 3)
        assert rid not in db.active()
        result = await a.get("/runs/" + rid)
        assert (
            result.status_code == 404
            if remove
            else result.json()["status"] == "Cancelled"
        )
        assert "迟到结果" not in result.text


def test_unconfirmed_hard_constraints():
    r = shop.initial(None, "base")
    r.update(input="通勤用", version=1)
    shop.apply_input(r, api.Message(**message(content="通勤用")))
    shop.merge_needs(r, {"budget": 300, "member": True, "no_in_ear": True})
    assert r["needs"]["budget"] is None and r["needs"]["no_in_ear"] is None
    assert r["pending_needs"]["budget"] == 300


async def test_legacy_rows_are_not_claimable():
    with db.engine.begin() as conn:
        conn.execute(text("INSERT INTO sessions(id) VALUES('legacy')"))
    async with browser() as a:
        await create(a)
        await consent(a)
        assert (await a.get("/sessions/legacy")).status_code == 404
        assert (
            await a.post("/sessions/legacy/messages", json=message())
        ).status_code == 404
        await login(a)
        assert (await a.get("/api/admin/sessions/legacy")).json()["session"][
            "owner_id"
        ] is None
        assert (await a.get("/api/admin/dashboard")).json()["legacy_sessions"] == 1


def test_session_title_does_not_infer_headphones_from_use_case():
    assert shop.title("通勤想买个背包") == "通勤选购"
    assert shop.title("通勤想换副耳机") == "通勤耳机选购"


async def test_domain_boundary_and_repeated_questions(monkeypatch):
    async def redundant(s, c):
        if shop.ROOT in s and not c["已执行"]:
            return action("ASK_USER", text="请问谁听不清？")
        return await scripted(s, c)

    monkeypatch.setattr(api, "runtime", Runtime(shop, redundant))
    async with browser() as a:
        await create(a)
        await consent(a)
        item = await finish(a, await make(a), message(content="帮我挑个电饭煲"))
        assert (
            "仅提供耳机" in item["result"]["text"]
            and not db.read(item["run_id"])["models"]
        )
        full = await finish(
            a,
            await make(a),
            message(content="预算800元，户外开会对方听不清我，戴眼镜，不接受入耳式"),
        )
        assert full["result"]["difference"] == 15000
        r = db.read(full["run_id"])
        for answer in ("甲款标准版为入耳式", "两款差价200元"):
            with pytest.raises(ValueError):
                shop.finish(r, Action(action="FINISH", text=answer, refs=["O1"]))


def test_missing_evidence_uses_remaining_budget():
    r = {
        "mode": "full",
        "batches": 1,
        "gaps": [],
        "input": "甲标准版平台会员及久戴问题",
        "evidence": {
            "O1": {"spec": "A", "total": 69900},
            "R1": {"spec": "A", "excerpt": "户外"},
        },
    }
    assert set(shop.missing_jobs(r, 2)) == {shop.PRODUCT, shop.REVIEW}
    assert set(shop.missing_jobs(r, 1)) == {shop.PRODUCT}
    assert not shop.missing_jobs(r, 0)
    r["batches"] = 2
    assert not shop.missing_jobs(r, 2)


async def test_first_batch_leaves_room_for_two_targeted_checks(monkeypatch):
    execute = shop.execute

    def partial(tool, args, r):
        rows = execute(tool, args, r)
        if r["batches"] == 1:
            rows = [x for x in rows if x["id"] != "O2" and x.get("scene") != "佩戴"]
        return rows

    monkeypatch.setattr(shop, "execute", partial)

    async def model(system, ctx):
        obs = ctx["已执行"]
        if shop.ROOT in system:
            if not obs:
                return action(
                    "DELEGATE", jobs={shop.PRODUCT: "查价", shop.REVIEW: "查口碑"}
                )
            return action(text="甲款 O1", refs=["O1"], recommend=["A"])
        product = shop.PRODUCT in system
        if "仅一次" in ctx["任务"]:
            if obs:
                return action(text="补查完成")
            if product:
                return action(
                    "CALL_TOOL", tool="calculate_offers", args={"specs": ["A"]}
                )
            return action(
                "CALL_TOOL",
                tool="search_reviews",
                args={"specs": ["A"], "query": "佩戴"},
            )
        if product:
            if not obs:
                return action(
                    "CALL_TOOL", tool="calculate_offers", args={"specs": ["A", "B"]}
                )
            return action(
                "CALL_TOOL",
                tool="get_product_detail",
                args={"specs": [["A", "B", "C"][len(obs) - 1]]},
            )
        return action(
            "CALL_TOOL",
            tool="search_reviews",
            args={"specs": ["A"], "query": ["户外", "佩戴", "室内", "眼镜"][len(obs)]},
        )

    monkeypatch.setattr(api, "runtime", Runtime(shop, model))
    async with browser() as a:
        await create(a)
        await consent(a)
        result = await finish(
            a, await make(a), message(content="甲标准版B平台会员和久戴反馈")
        )
        r = db.read(result["run_id"])
        assert r["state"] == "Completed" and r["tools"] == 8
        assert (
            r["evidence"]["O2"]["task_id"] == "2.1"
            and r["evidence"]["R3"]["task_id"] == "2.2"
        )


async def test_six_character_user_password():
    async with browser() as c:
        user = "u" + uuid4().hex[:12]

        async def auth_request(route, **values):
            return await c.post("/api/auth/" + route, json=values)

        assert (
            await auth_request("register", username=user, password="12345")
        ).status_code == 422
        created = await auth_request("register", username=user, password="123456")
        assert created.status_code == 200
        assert (
            await auth_request("password", password="123456", new_password="12345")
        ).status_code == 422
        assert (
            await auth_request("password", password="123456", new_password="654321")
        ).status_code == 200
        assert (
            await auth_request("login", username=user, password="654321")
        ).status_code == 200
        recovery = {"username": user, "recovery_code": created.json()["recovery_code"]}
        assert (
            await auth_request("recover", **recovery, new_password="short")
        ).status_code == 422
        assert (
            await auth_request("recover", **recovery, new_password="abc123")
        ).status_code == 200
        assert (
            await auth_request("login", username=user, password="abc123")
        ).status_code == 200
