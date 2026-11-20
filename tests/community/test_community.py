import pytest
from sqlalchemy import text

from buddy import main as api
from buddy.admin import auth
from buddy.agent.harness import diagnostics
from buddy.agent.runtime import Runtime
from buddy.core import database as db
from buddy.shopping import domain as shopping
from buddy.user import accounts
from tests.support import (
    browser,
    consent,
    create,
    finish,
    login,
    make,
    message,
    scripted,
    temporary_database,
    use_runtime,
)

base = "/api/community/"
staff = "/api/admin/community"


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
    use_runtime(monkeypatch, Runtime(shopping, scripted))


def article(body="书桌空间很小", status="published"):
    return {
        "id": db.uid(),
        "version": 0,
        "status": status,
        "content": {
            "type": "决策分享",
            "title": "小户型台灯",
            "body": body,
            "relation": "自费购入",
            "source": "个人体验",
        },
    }


async def send(client, path, data, status=200):
    response = await client.post(
        path if path.startswith("/") else base + path, json=data
    )
    assert response.status_code == status, response.text
    return response.json()


async def test_private_draft_publishing_and_reactions():
    async with browser() as a, browser() as b, browser() as guest:
        await create(a)
        await create(b)
        data = article(status="draft")
        url = base + "posts/" + data["id"]
        assert (
            len((await guest.get(base + "posts?category=购物攻略&q=徒步")).json()) == 1
        )
        await send(guest, "posts", data, 401)
        draft = await send(a, "posts", data)
        assert (await b.get(url)).status_code == 404
        assert data["id"] not in (await b.get(base + "mine")).text
        publish = {**data, **draft, "status": "published"}
        await send(b, "posts", publish, 404)
        await send(a, "posts", dict(publish, sid="private"), 422)
        await send(
            a,
            "posts",
            dict(publish, content=dict(data["content"], source="外部引用")),
            422,
        )
        ref = await send(a, "posts", publish)
        await send(a, "posts", publish, 409)
        await send(b, "withdraw", ref, 404)
        for kind in ("like", "save"):
            for _ in range(2):
                await send(b, "reaction", dict(ref, kind=kind, active=True))
        comment = dict(ref, comment_id=db.uid(), body="试过落地灯吗")
        await send(b, "comments", comment)
        await send(b, "comments", comment, 409)
        post = (await b.get(url)).json()
        assert (
            post["likes"] == post["comments"] == 1 and post["saved"] and post["liked"]
        )
        assert post["replies"][0]["mine"]
        assert not (await guest.get(url)).json()["saved"]
        assert len((await b.get(base + "saved")).json()) == 1
        edited = await send(a, "posts", {**publish, **ref})
        await send(a, "withdraw", edited)
        assert (await guest.get(url)).status_code == 404
        assert not (await b.get(base + "saved")).json()
        await send(b, "comments", dict(comment, **edited, comment_id=db.uid()), 409)


async def test_review_and_appeal():
    async with browser() as a, browser() as b, browser() as admin:
        await create(a)
        await create(b)
        await login(admin)
        draft = await send(a, "posts", article(status="draft"))
        ref = await send(a, "posts", article())
        url = base + "posts/" + ref["id"]
        assert (await a.get(staff)).status_code == 401
        assert draft["id"] not in (await admin.get(staff)).text
        report = dict(ref, reason="广告未标注", kind="report")
        await send(b, "cases", report)
        await send(b, "cases", report, 409)
        assert (await admin.get(staff)).json()[0]["cases"][0]["reason"] == report[
            "reason"
        ]
        remove = dict(ref, action="remove", reason="请标注")
        await send(admin, staff, remove)
        await send(admin, staff, remove, 409)
        assert (await b.get(url)).status_code == 404
        appeal = dict(ref, version=2, kind="appeal", reason="自购")
        await send(b, "cases", appeal, 409)
        await send(a, "cases", appeal)
        await send(
            admin, staff, dict(ref, version=2, action="restore", reason="核实通过")
        )
        assert (await b.get(url)).status_code == 200
        with db.engine.connect() as c:
            assert (
                c.scalar(
                    text(
                        "SELECT count(*) FROM audit_log WHERE target=:id AND action LIKE 'community.%'"
                    ),
                    ref,
                )
                == 2
            )


async def test_comparison_copy_and_reader_context():
    async with browser() as a, browser() as b:
        await create(a)
        await create(b)
        await consent(a)
        await consent(b)
        url = await make(a)
        await finish(
            a, url, message(content="私有场景 通勤 预算800元 对比甲款和乙款 不开会员")
        )
        src = (await a.get(base + "sources")).json()[0]
        assert src["comparison"] and "私有场景" not in src["comparison"]
        assert not (await b.get(base + "sources")).json()
        data = article(src["comparison"])
        data["content"]["source"] = "AI 辅助"
        ref = await send(a, "posts", data)
        public = (await b.get(base + "posts/" + ref["id"])).text
        for secret in (src["id"], "私有场景", "owner_id", "session_id", "memory_used"):
            assert secret not in public
        contexts = []

        async def record(system, ctx):
            contexts.append((system, ctx))
            return await scripted(system, ctx)

        api.app.state.runtime.complete = record
        reader = await make(b)
        query = message(content="通勤预算500元 不接受入耳式 不开会员", article=ref)
        view = await finish(b, reader, query)
        assert view["input"] == query["text"] and view["article"] == ref
        assert contexts[0][1]["社区参考"]["excerpt"] == src["comparison"]
        assert all(
            "社区参考" not in ctx
            for system, ctx in contexts
            if shopping.ROOT not in system
        )
        await send(a, "withdraw", ref)
        assert (await send(b, reader + "/messages", query))["run_id"] == view["run_id"]
        await send(b, (await make(b)) + "/messages", message(article=ref), 409)
        assert "私有场景" in (await a.get(url + "/messages")).text


def test_audit_identifiers_and_free_text():
    key = "26061297171349279897c3c8177b5fea"
    assert diagnostics.clean_identifier(key) == key
    assert diagnostics.clean({"rid": key, "body": key}) == {
        "rid": key,
        "body": "26061297[已隐藏]7c3c8177b5fea",
    }
    assert diagnostics.clean_identifier("13812345678") == "[已隐藏]"


async def test_comment_moderation_roles():
    from tests.support import add_member

    async with (
        browser() as owner,
        browser() as reviewer,
        browser() as viewer,
        browser() as a,
        browser() as b,
    ):
        await create(a)
        await create(b)
        await login(owner)
        await add_member(owner, viewer, "viewer", False)
        await add_member(owner, reviewer, "reviewer", False)
        post = await send(a, "posts", article())
        ref = {"id": db.uid(), "version": 1}
        await send(b, "comments", dict(post, comment_id=ref["id"], body="这款不错"))
        await send(a, "cases", dict(ref, kind="report", reason="广告"))
        op = dict(ref, action="dismiss", reason="正常交流")
        assert (await viewer.get(staff)).status_code == 403
        await send(viewer, staff, op, 403)
        await send(reviewer, staff, op)
        await send(reviewer, staff, op, 409)
        await send(reviewer, staff, dict(op, action="remove", reason="重复信息"))
        detail = (await a.get(base + "posts/" + post["id"])).json()
        assert detail["comments"] == 0 and not detail["replies"]
        await send(b, "cases", dict(ref, kind="appeal", version=2, reason="实际体验"))
        await send(reviewer, staff, dict(op, version=2, reason="维持下架"))
        assert (await b.get(base + "mine")).json()[0]["appeal"] == "维持下架"
