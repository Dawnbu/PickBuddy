"""Personal records use a disposable PostgreSQL schema and synthetic replies."""

import asyncio
import json

import pytest
from test_accounts import browser, consent, create, finish, make, message
from test_runtime import action, login, scripted, temporary_database

from buddy import accounts, api, auth
from buddy import shopping as shop
from buddy import store as db
from buddy.runtime import Runtime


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


async def start(c):
    await create(c)
    await consent(c)
    url = await make(c)
    await finish(c, url, message())
    return url, (await c.get(url + "/messages")).json()["items"][-1]


async def record(c, kind, *, status=200, **kwargs):
    v = (await c.get("/api/personal")).json()["version"]
    r = await c.post(
        "/api/personal",
        json={"kind": kind, "request_id": db.uid(), "version": v, **kwargs},
    )
    assert r.status_code == status, r.text
    return r.json()


async def test_private_snapshots_and_delete():
    async with browser() as c, browser() as other, browser() as admin:
        url, m = await start(c)
        mid = m["id"]
        await create(other)
        await login(admin)
        assert (await admin.get("/api/personal")).status_code == 401
        assert (await c.get("/api/admin/feedback")).status_code == 401
        for kind, extra in (
            ("plan", {}),
            ("favorite", {"category": "product", "target": "A"}),
            ("decision", {"outcome": "keep"}),
            ("rating", {"helpful": True}),
            ("correction", {"category": "reason", "detail": "bad"}),
        ):
            await record(other, kind, status=404, message_id=mid, **extra)
        for _ in range(2):
            await record(c, "plan", message_id=mid)
            await record(c, "favorite", message_id=mid, category="product", target="A")
        reviews = m["view"]["evidence"]
        review = next(k for k, v in reviews.items() if v.get("excerpt"))
        await record(c, "favorite", message_id=mid, category="review", target=review)
        await record(
            c, "favorite", message_id=mid, category="review", target="999", status=422
        )
        await record(
            c,
            "purchase",
            name="甲款标准版",
            spec="A",
            message_id=mid,
            record_decision=True,
            private_note="private-only-123",
            paid_cents=61234,
            purchased_on="2026-12-17",
        )
        await record(c, "purchase", name="旧电饭煲")
        data = (await c.get("/api/personal")).json()
        assert len(data["favorites"]) == 2 and len(data["plans"]) == 1
        assert (
            len(data["purchases"]) == 2 and data["decisions"][0]["outcome"] == "bought"
        )
        item = data["purchases"][0]
        await record(other, "purchase", id=item["id"], name="越权", status=404)
        await record(other, "remove", id=item["id"], resource="purchase", status=404)
        await record(
            c,
            "purchase",
            id=item["id"],
            name="甲款标准版",
            private_note="private-only-123",
            paid_cents=61100,
        )
        plan = "/api/personal/plans/" + data["plans"][0]["id"]
        assert (await other.get(plan)).status_code == 404
        await finish(c, url, message(1, "预算修改为900，继续研究"))
        assert (await c.get(plan)).json()["view"] == m["view"]
        for path in (
            "/api/admin/feedback",
            "/api/admin" + url,
            "/api/admin/runs/" + m["rid"],
            "/api/personal?sid=" + url.split("/")[-1],
        ):
            res = await (admin if "admin" in path else c).get(path)
            assert res.status_code == 200 and "private-only-123" not in res.text
        r = db.read(m["rid"])
        assert "private-only-123" not in json.dumps(shop.context(r, r["tasks"]["root"]))
        await record(c, "rating", message_id=mid, helpful=True)
        await record(
            c, "correction", message_id=mid, category="reason", detail="不准确"
        )
        await consent(c, False)
        assert (
            await c.request("DELETE", url, json={"version": 2, "confirm": True})
        ).status_code == 204
        assert (await c.get(plan)).status_code == 404
        after = (await c.get("/api/personal")).json()
        assert not any(
            after[k] for k in ["ratings", "decisions", "corrections", "plans"]
        )
        assert len(after["favorites"]) == 2 and all(
            x["sid"] is None for x in after["favorites"] + after["purchases"]
        )
        assert any(
            x["paid_cents"] == 61100 and x["private_note"] == "private-only-123"
            for x in after["purchases"]
        )
        for name in ["favorites", "purchases"]:
            await record(c, "remove", resource=name[:-1], id=after[name][0]["id"])


async def test_atomic_purchase_and_races():
    async with browser() as c:
        _, m = await start(c)
        cmd = {
            "kind": "purchase",
            "version": 0,
            "request_id": db.uid(),
            "message_id": m["id"],
            "spec": "B",
            "name": "乙款标准版",
            "record_decision": True,
        }
        a, b = await asyncio.gather(
            *(c.post("/api/personal", json=cmd) for _ in range(2))
        )
        assert a.status_code == b.status_code == 200 and a.json() == b.json()
        assert (
            await c.post("/api/personal", json={**cmd, "name": "变更"})
        ).status_code == 409
        assert (
            await c.post("/api/personal", json={**cmd, "request_id": db.uid()})
        ).status_code == 409
        data = (await c.get("/api/personal")).json()
        assert len(data["purchases"]) == len(data["decisions"]) == 1
        assert data["purchases"][0]["paid_cents"] is None
        await record(
            c,
            "purchase",
            name="冒充名称",
            message_id=m["id"],
            spec="B",
            record_decision=True,
            status=422,
        )
        await record(c, "purchase", name="乙款标准版", message_id=m["id"], spec="B")
        await record(
            c, "purchase", name="旧耳机", purchased_on="2026-02-30", status=422
        )
        assert len((await c.get("/api/personal")).json()["decisions"]) == 1


async def test_feedback_attribution_and_history():
    async with browser() as c, browser() as admin:
        await login(admin)
        url, m = await start(c)

        async def stats():
            return (await admin.get("/api/admin/feedback")).json()

        before = await stats()
        start_count = before["metrics"]["monthly_users"]
        await record(
            c, "decision", message_id=m["id"], outcome="defer", reason="   ", status=422
        )
        await record(
            c,
            "decision",
            message_id=m["id"],
            outcome="defer",
            reason="先不买了。",
            status=422,
        )
        await record(
            c, "decision", message_id=m["id"], outcome="defer", reason="等降价"
        )
        await finish(c, url, message(1, "继续比较"))
        second = (await c.get(url + "/messages")).json()["items"][-1]
        await record(c, "rating", message_id=second["id"], helpful=True)
        assert (await stats())["metrics"]["monthly_users"] == start_count
        await record(
            c,
            "decision",
            message_id=second["id"],
            outcome="bought",
            reason="private-reason",
        )
        await record(c, "rating", message_id=m["id"], helpful=True)
        now = await stats()
        assert now["metrics"]["monthly_users"] == start_count + 1
        assert now["outcomes"].get("defer", 0) == before["outcomes"].get("defer", 0)
        assert now["metrics"]["rated"] == before["metrics"]["rated"] + 2
        metrics = now["metrics"]
        assert metrics["decision_rate"] == round(
            metrics["decided"] * 100 / metrics["sessions"], 1
        )
        assert metrics["coverage"] == round(
            metrics["rated"] * 100 / metrics["replies"], 1
        )
        assert metrics["helpful_rate"] == round(
            metrics["helpful"] * 100 / metrics["rated"], 1
        )
        assert (await admin.get("/api/admin/feedback?month=2000-01")).json()["metrics"][
            "monthly_users"
        ] == 0
        assert "private-reason" not in str(now)
        await record(c, "rating", message_id=m["id"], helpful=False)
        await record(c, "rating", message_id=second["id"], helpful=None)
        assert (await stats())["metrics"]["monthly_users"] == start_count
        ev = m["view"]["evidence"]
        price = next(k for k, v in ev.items() if v.get("total") == 69900)
        review = next(k for k, v in ev.items() if v.get("excerpt"))
        for category, target in (
            ("price", price),
            ("spec", "A"),
            ("review", review),
            ("reason", ""),
        ):
            await record(
                c,
                "correction",
                message_id=m["id"],
                category=category,
                target=target,
                detail="有误 13812345678",
            )
        await record(
            c,
            "correction",
            message_id=m["id"],
            category="review",
            target=price,
            detail="错",
            status=422,
        )
        data = (await c.get("/api/personal")).json()
        assert [x["outcome"] for x in data["decisions"]] == ["bought", "defer"]
        assert len(data["corrections"]) == 4
        for x in data["corrections"]:
            path = "/api/admin/feedback/" + x["id"]
            result = await admin.get(path)
            assert result.status_code == 200 and "13812345678" not in result.text
            assert result.json()["version"] == 1 and result.json()["rid"] == m["rid"]
            if x["category"] == "price":
                assert (
                    result.json()["evidence"]["total"] == 69900
                    and result.json()["evidence_id"] == "O1"
                )
            await record(
                c,
                "correction",
                id=x["id"],
                message_id=m["id"],
                category=x["category"],
                target=x["target"],
                detail="修改",
            )
            await record(c, "remove", resource="correction", id=x["id"])
            assert (await admin.get(path)).status_code == 404
        await record(c, "remove", resource="decisions", id=m["view"]["session_id"])
        assert not (await c.get("/api/personal")).json()["decisions"]


async def test_hint_requires_confirmation(monkeypatch):
    calls = []

    async def model(system, ctx):
        calls.append(ctx)
        return action(
            text="继续使用即可",
            decision={"outcome": "unneeded", "reason": "耳机修好了"},
        )

    monkeypatch.setattr(api, "runtime", Runtime(shop, model))
    async with browser() as c:
        await create(c)
        await consent(c)
        url = await make(c)
        r = await finish(c, url, message(content="耳机修好了，暂时不用买了"))
        assert r["decision_hint"] == {"outcome": "unneeded", "reason": "耳机修好了"}
        assert (
            len(calls) == 1 and not (await c.get("/api/personal")).json()["decisions"]
        )
        r = await finish(c, url, message(1, "如果修好了就不买了吗？"))
        assert r["decision_hint"] is None


async def add_member(root, client, role, sensitive=True):
    body = {
        "username": role,
        "password": db.uid(),
        "role": role,
        "enabled": True,
        "sensitive": sensitive,
        "reason": "值班",
        "version": 0,
    }
    res = await root.post("/api/admin/staff", json=body)
    assert res.status_code == 200 and body["password"] not in res.text
    res = await client.post(
        "/api/admin/login", json={"username": role, "password": body["password"]}
    )
    assert res.json()["role"] == role
    return body


async def test_ticket_workflow_permissions_and_evidence():
    async with (
        browser() as c,
        browser() as owner,
        browser() as op,
        browser() as reviewer,
        browser() as publisher,
        browser() as viewer,
        browser() as other,
    ):
        await login(owner)
        url, m = await start(c)
        await create(other)
        view = await add_member(owner, viewer, "viewer", False)
        await add_member(owner, op, "operator")
        await add_member(owner, reviewer, "reviewer")
        await add_member(owner, publisher, "publisher")
        price = next(
            k for k, v in m["view"]["evidence"].items() if v.get("total") == 69900
        )
        await record(
            c,
            "correction",
            category="price",
            message_id=m["id"],
            target=price,
            detail="会员价算错 13812345678",
        )
        inbox = "/api/me/tickets"
        tid = (await c.get(inbox)).json()[0]["id"]
        path = "/api/admin/tickets/" + tid
        assert (await c.get(path)).status_code == 401
        assert (await other.get(inbox)).json() == []
        assert (
            await other.post(
                inbox + "/" + tid, json={"action": "withdraw", "version": 1}
            )
        ).status_code == 404
        assert "会员价" not in (await viewer.get("/api/admin/tickets")).text
        for target in (
            path,
            "/api/admin/feedback/" + tid,
            "/api/admin/runs/" + m["rid"] + "/content?section=conversation",
            "/api/admin/staff",
            "/api/admin/audit",
        ):
            assert (await viewer.get(target)).status_code == 403
        ref = (await op.get("/api/admin/feedback/" + tid)).json()
        assert ref["source"]["seq"] and ref["source"]["rid"] == m["rid"]
        assert "13812345678" not in (await op.get(path)).text

        async def move(client, action, version, code=200, **kw):
            res = await client.post(
                path,
                json=dict(
                    action=action, version=version, reason="核实 13812345678", **kw
                ),
            )
            assert res.status_code == code, res.text

        await move(viewer, "assign", 1, 403, assignee="operator")
        await move(op, "assign", 1, assignee="operator")
        await move(owner, "submit", 2, 409, answer="a", scope="b")
        await move(op, "submit", 2, answer="会员价应为649元", scope="甲标准版")
        await move(op, "approve", 3, 403)
        await move(publisher, "publish", 3, 409)
        await move(reviewer, "return", 3)
        await move(op, "submit", 4, answer="核对后为649元", scope="本次报价")
        await move(reviewer, "approve", 5)
        sends = await asyncio.gather(
            *(
                publisher.post(
                    path, json={"version": 6, "action": "publish", "reason": "已复核"}
                )
                for _ in range(2)
            )
        )
        assert sorted(r.status_code for r in sends) == [200, 409]
        notice = (await c.get(inbox)).json()[0]
        assert len(notice["notices"]) == 1 and "649" in notice["notices"][0]["body"]
        assert "核实" not in str(notice)
        assert (await c.get("/api/me")).json()["unread"]
        assert (
            await c.post(inbox + "/" + tid, json={"action": "seen", "version": 7})
        ).status_code == 200
        assert (
            await c.post(
                inbox + "/" + tid,
                json={"action": "appeal", "version": 7, "reason": "没有会员"},
            )
        ).status_code == 200
        assert (await reviewer.get(path)).json()["history"][0]["reason"] == "没有会员"
        await move(owner, "assign", 8, assignee="tester")
        await move(owner, "submit", 9, answer="无会员为699元", scope="本次报价")
        await move(owner, "approve", 10, 403)
        await move(reviewer, "approve", 10)
        await move(owner, "publish", 11)
        await move(owner, "rollback", 12)
        assert all(n["withdrawn"] for n in (await c.get(inbox)).json()[0]["notices"])
        assert (await c.get(url + "/messages")).json()["items"][-1]["view"] == m["view"]
        logs = await owner.get("/api/admin/audit?mode=changes&q=" + tid)
        assert len(logs.json()["items"]) == 12 and "13812345678" not in logs.text
        assert view["password"] not in (await owner.get("/api/admin/audit")).text
        assert (await owner.get("/api/admin/audit?mode=denied&q=viewer")).json()[
            "total"
        ] >= 6
        view.update(version=1, enabled=False)
        assert (await owner.post("/api/admin/staff", json=view)).status_code == 200
        assert (await viewer.get("/api/admin/me")).status_code == 401
        await record(c, "remove", resource="correction", id=tid)
        assert (await owner.get(path)).status_code == 404 and (
            await c.get(inbox)
        ).json() == []


async def test_privacy_and_account_suspension(monkeypatch):
    async with browser() as c, browser() as owner:
        await login(owner)
        credentials, user = await create(c)
        await consent(c)
        url = await make(c)

        async def ask(system, ctx):
            return action("ASK_USER", text="补充一下？")

        monkeypatch.setattr(api, "runtime", Runtime(shop, ask))
        r = await finish(c, url, message(content="想买耳机"))
        assert r["status"] == "WaitingUser"
        inbox = "/api/me/tickets"
        body = {"request_id": db.uid(), "topic": "access", "detail": "查看我的数据"}
        first = await c.post(inbox, json=body)
        assert (
            first.status_code == 200
            and first.json() == (await c.post(inbox, json=body)).json()
        )
        assert (
            await c.post(inbox, json={**body, "topic": "erasure"})
        ).status_code == 409
        tid = first.json()["id"]
        assert (
            await c.post(inbox + "/" + tid, json={"action": "withdraw", "version": 1})
        ).status_code == 200
        assert (await owner.get("/api/admin/tickets/" + tid)).status_code == 404
        path = "/api/admin/users/" + user["id"] + "/status"
        cmd = {"version": 0, "enabled": False, "reason": "异常行为"}
        assert (await owner.post(path, json=cmd)).status_code == 200
        assert db.read(r["run_id"])["state"] == "Cancelled"
        assert (await c.get("/api/me")).status_code == 401
        assert (await c.post("/api/auth/login", json=credentials)).status_code == 401
        assert (await owner.post(path, json=cmd)).status_code == 409
        assert (
            await owner.post(
                path, json={"version": 1, "enabled": True, "reason": "核验完毕"}
            )
        ).status_code == 200
        assert (await c.get("/api/me")).status_code == 401
        assert (await c.post("/api/auth/login", json=credentials)).status_code == 200
