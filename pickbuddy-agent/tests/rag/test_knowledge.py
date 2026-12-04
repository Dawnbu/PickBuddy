import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from buddy.agent.runtime import Runtime
from buddy.chat import presentation as public
from buddy.chat import runs
from buddy.community import posts as community
from buddy.core import database as store
from buddy.rag import index as ix
from buddy.rag import knowledge as kb
from buddy.rag import retrieval
from buddy.shopping import domain as shopping
from scripts import seed_real
from tests.support import action, browser, create, submit, temporary_database

staff = {"username": "owner", "role": "owner", "sensitive": True}
spec = "real01-google-pixel-7"


def submit_doc(uid="fixture", key="first"):
    cmd = kb.Grant(
        request_id=key,
        spec=spec,
        title="试用",
        scene="室外",
        body="有点反光。" * 80 + "晚上亮度很合适。",
        consent=True,
    )
    a = kb.grant(cmd, uid)
    assert a == kb.grant(cmd, uid)
    return a["id"]


def change(key, action, v):
    return kb.transition(
        key, kb.Transition(action=action, version=v, reason="核验"), staff
    )


@pytest.fixture
def knowledge(monkeypatch):
    with temporary_database():
        seed_real.seed()
        fake = {}
        monkeypatch.setattr(
            ix,
            "client",
            lambda: SimpleNamespace(
                upsert=lambda name, values, **kw: fake.update(
                    {v["id"]: v for v in values}
                ),
                get=lambda name, ids, **kw: [fake[i] for i in ids],
                has_collection=lambda *a, **kw: True,
                delete=lambda name, ids, **kw: [fake.pop(i, None) for i in ids],
            ),
        )
        monkeypatch.setattr(ix, "ensure", lambda name: None)
        monkeypatch.setattr(ix, "embed", lambda q: [1.0] * 1024)
        monkeypatch.setattr(
            ix, "search", lambda name, ids, field, q: list(reversed(ids))
        )
        yield fake


def publish():
    key = submit_doc()
    assert not retrieval.retrieve("晚上", [spec])[0]
    change(key, "approve", 1)
    change(key, "publish", 2)
    assert kb.process()
    return key


def test_revoke(knowledge):
    key = publish()
    items, info = retrieval.retrieve("晚上", [spec])
    assert info["degraded"] == []
    assert len(items) == 1 and "反光" not in str(items)
    with store.engine.connect() as c:
        result = retrieval.resolve(retrieval.evidence_rows(c, items), items[0])
        assert result["excerpt"].startswith("有点反光") and result["match"][0] > 0
    assert not retrieval.retrieve("晚上", [spec + "-pro"])[0]
    kb.withdraw(key, "fixture")
    assert not retrieval.retrieve("晚上", [spec])[0] and knowledge
    assert kb.process() and not knowledge


async def test_grant_isolation(knowledge):
    async with browser() as a, browser() as b:
        await create(a)
        await create(b)
        path = "/api/knowledge/grants"
        data = {
            "request_id": "k",
            "spec": spec,
            "title": "屏幕",
            "body": "反光",
            "scene": "室外",
            "consent": False,
        }
        assert (await a.post(path, json=data)).status_code == 422
        res = await a.post(path, json=dict(data, consent=True))
        key = res.json()["id"]
        assert not (await b.get(path)).json()["items"]
        assert (await b.post(path + "/" + key + "/revoke", json={})).status_code == 404
        assert (await a.post(path + "/" + key + "/revoke", json={})).status_code == 200
        assert (await a.get("/api/admin/knowledge/documents")).status_code == 401


@pytest.mark.parametrize("withdraw", [True, False])
async def test_runtime(knowledge, withdraw):
    key = publish()

    async def agent(system, ctx):
        obs = ctx["已执行"]
        if shopping.ROOT in system:
            if not obs:
                return action(
                    "DELEGATE",
                    jobs={shopping.PRODUCT: "查商品", shopping.REVIEW: "查体验"},
                )
            r = next(x for x in ctx["已有证据"] if "kb" in x)
            assert "反光" in r["excerpt"]
            if withdraw:
                kb.withdraw(key, "fixture")
            return action(text="晚上使用反馈较好", refs=[r["id"]])
        if not obs:
            return action(
                "CALL_TOOL",
                tool="search_products"
                if shopping.PRODUCT in system
                else "search_reviews",
                args={"query": "晚上"},
            )
        return action(text="已查")

    rid = submit("Pixel 7 晚上怎么样")
    await Runtime(shopping, agent).run(rid)
    run = runs.read(rid)
    assert "有点反光" not in str(run)
    if withdraw:
        assert run["state"] == "Cancelled" and not run["result"]
    else:
        assert run["state"] == "Completed"
        e = next(
            x for x in public.snapshot(run)["evidence"].values() if "citation" in x
        )
        assert "反光" in kb.citation(rid, e["citation"], "fixture")["excerpt"]
        kb.withdraw(key, "fixture")
        assert kb.citation(rid, e["citation"], "fixture") == {"unavailable": True}


def test_failed_job(knowledge, monkeypatch):
    key = submit_doc()
    change(key, "approve", 1)
    change(key, "publish", 2)
    with monkeypatch.context() as patch:
        patch.setattr(ix, "embed", lambda q: 1 / 0)
        kb.process()
    assert not retrieval.retrieve("室外", [spec])[0]
    change(key, "retry", 3)
    kb.process()
    with store.engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM kb_docs WHERE state='live'")) == 1


def test_failed_cleanup_cannot_restore_withdrawn_evidence(knowledge, monkeypatch):
    key = publish()
    items, _ = retrieval.retrieve("反光", [spec])
    kb.withdraw(key, "fixture")
    with monkeypatch.context() as patch:
        patch.setattr(ix, "client", lambda: (_ for _ in ()).throw(ConnectionError()))
        assert kb.process()
    assert knowledge and not retrieval.retrieve("反光", [spec])[0]
    with store.engine.connect() as c:
        assert not retrieval.evidence_rows(c, items)
    doc = next(x for x in kb.documents(staff)["items"] if x.id == key)
    assert doc.job == "failed"
    change(key, "retry", doc.version)
    assert kb.process() and not knowledge
    assert not retrieval.retrieve("反光", [spec])[0]


def test_conflicting_reports_keep_both_origins(knowledge, monkeypatch):
    operator = dict(staff, username="editor", role="operator")
    for i, (source, body) in enumerate(
        [
            ("https://example.org/1", "细框眼镜戴了一小时，耳后没有压痕。"),
            ("https://example.org/2", "粗框眼镜戴到半小时，耳后开始疼。"),
        ]
    ):
        cmd = kb.Import(
            request_id=f"pair{i}",
            spec="real01-sony-wh-1000xm5",
            scene="眼镜",
            title="对照记录",
            body=body,
            consent=True,
            url=source,
            byline="作者",
            relation="获赠体验" if i else "自费购入",
            rights="模拟测试",
            published_on="2026-12-01",
        )
        key = kb.ingest(cmd, operator)["id"]
        change(key, "approve", 1)
        change(key, "publish", 2)
        assert kb.process()
    monkeypatch.setattr(
        ix, "search", lambda name, ids, field, q: [ids[0]] * 3 + [ids[1]]
    )
    items, _ = retrieval.retrieve("眼镜", ["real01-sony-wh-1000xm5"])
    assert len(items) == 2 and sum(x["commercial"] for x in items) == 1
    with store.engine.connect() as c:
        rows = retrieval.evidence_rows(c, items)
        assert {retrieval.resolve(rows, x)["excerpt"][:2] for x in items} == {
            "粗框",
            "细框",
        }


def test_split():
    body = "第一段。" * 400 + "\n## 测试\n续航还好。"
    spans = list(ix.split(body))
    assert all(
        0 < x["child_end"] - x["child_start"] <= 300
        and x["parent_end"] - x["parent_start"] <= 1000
        for x in spans
    )
    assert "".join(body[x["child_start"] : x["child_end"]] for x in spans).replace(
        "\n", ""
    ) == body.replace("\n", "")
    assert ix.fuse({"dense": [2, 1], "sparse": [1, 3]})[0] == 1


def test_revision_switch(knowledge):
    keys = []
    for version in (1, 2):
        cmd = kb.Import(
            request_id=str(version),
            spec=spec,
            scene="户外",
            title="资料",
            body="版本" + str(version),
            consent=True,
            url="https://example.org/review",
            byline="作者",
            relation="样品",
            rights="仅测试",
            published_on="2026-12-01",
            revision=version,
        )
        operator = dict(staff, username="operator", role="operator")
        key = kb.ingest(cmd, operator)["id"]
        keys.append(key)
        assert kb.ingest(cmd, operator)["id"] == key
        change(key, "approve", 1)
        change(key, "publish", 2)
        assert kb.process()
        items, _ = retrieval.retrieve("户外", [spec])
        assert [x["doc"] for x in items] == [key]
    change(keys[0], "rollback", 5)
    assert kb.process()
    assert retrieval.retrieve("户外", [spec])[0][0]["doc"] == keys[0]


def test_editorial_guides_and_roles(knowledge):
    operator = dict(staff, role="operator", username="author")
    reviewer = dict(staff, role="reviewer", username="reviewer")
    viewer = dict(staff, role="viewer")
    lines = Path("data/knowledge_guides.jsonl").read_text(encoding="utf8").splitlines()
    for line in lines:
        item = kb.Import(**json.loads(line), consent=True)
        key = kb.ingest(item, operator)["id"]
        assert kb.detail(key, reviewer)["rights"] == item.rights
        assert kb.ingest(item, operator)["id"] == key
    assert len(kb.documents(viewer)["items"]) == 6
    assert not retrieval.retrieve("验机", [spec])[0]
    with pytest.raises(HTTPException):
        kb.detail(key, viewer)
    cmd = kb.Transition(action="approve", version=1, reason="核验")
    for actor in (
        operator,
        viewer,
        dict(staff, username="author"),
        dict(reviewer, sensitive=False),
    ):
        with pytest.raises(HTTPException) as exc:
            kb.transition(key, cmd, actor)
        assert exc.value.status_code == 403
    kb.transition(key, cmd, reviewer)
    with pytest.raises(HTTPException):
        kb.transition(
            key, kb.Transition(action="publish", version=2, reason="核验"), reviewer
        )
    same_url = item.model_copy(update={"spec": spec})
    assert kb.ingest(same_url, operator)["id"] != key


def test_fallback(knowledge, monkeypatch):
    publish()

    def route(name, ids, field, q):
        if field == "dense":
            raise TimeoutError()
        return ids

    monkeypatch.setattr(ix, "search", route)
    items, info = retrieval.retrieve("晚上", [spec])
    assert items and "dense" in info["degraded"]
    monkeypatch.setattr(ix, "search", lambda *a: 1 / 0)
    with pytest.raises(ConnectionError):
        retrieval.retrieve("晚上", [spec])


def test_post_update_stops_retrieval(knowledge):

    content = community.Content(
        title="室外",
        body="屏幕",
        relation="自费购入",
        source="个人体验",
        type="购物攻略",
    )
    post = community.Post(id="sample", version=0, status="published", content=content)
    community.publish(post, "fixture")
    assert not retrieval.retrieve("屏幕", [spec])[0]
    key = kb.grant(
        kb.Grant(
            request_id="test",
            post=post.id,
            spec=spec,
            scene="可读性",
            title=content.title,
            body=content.body,
            consent=True,
        ),
        "fixture",
    )["id"]
    change(key, "approve", 1)
    change(key, "publish", 2)
    kb.process()
    assert retrieval.retrieve("屏幕", [spec])[0]
    assert not retrieval.retrieve("屏幕", [spec], exclude=post.id)[0]
    post.content.body = "重新核对"
    post.version = 1
    community.publish(post, "fixture")
    assert not retrieval.retrieve("屏幕", [spec])[0]
    assert kb.mine("fixture")["items"][0]["state"] == "withdrawn"


def test_default_retrieval_uses_rrf(knowledge):
    publish()
    items, info = retrieval.retrieve("晚上", [spec])
    assert set(info["routes"]) == {"dense", "sparse"}
    assert items[0]["kb"] == ix.fuse(info["routes"])[0]
