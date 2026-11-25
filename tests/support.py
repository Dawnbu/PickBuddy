"""Shared test database, model responses and HTTP helpers."""

import asyncio
import json
import os
from contextlib import asynccontextmanager, contextmanager
from uuid import uuid4

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from starlette.datastructures import State

from buddy import main as api
from buddy.admin import auth
from buddy.chat import schemas
from buddy.chat import service as chat_service
from buddy.core import database as db
from buddy.shopping import requirements
from buddy.shopping.domain import PRODUCT, REVIEW, ROOT


def use_runtime(monkeypatch, runtime):
    monkeypatch.setattr(api.app, "state", State({"runtime": runtime}))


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
    msg = schemas.Message(
        request_id=key, text=content, version=version, reply_to=reply, kind=kind
    )
    return chat_service.submit(
        sid or chat_service.new_session("fixture", db.uid())["session_id"],
        msg,
        lambda old: requirements.initial(old, scenario),
        "fixture",
    )[0]


async def live_model(system, ctx, **kwargs):
    if "联网选购 Coordinator" in system:
        if not ctx["已执行"]:
            return action(
                "DELEGATE",
                needs={"category": "手机"},
                jobs={"Product Search": "核实价格"},
            )
        return action(
            decision=[
                {"text": "需要确认运费", "refs": ["P1"]},
                {"text": "错误引用", "refs": ["P9"]},
            ]
        )
    if ctx["已执行"]:
        return action(text="完成商品查询")
    return action(
        "CALL_TOOL",
        tool="search_products",
        args={"sites": ["京东"], "query": "手机", "terms": ["手机"]},
    )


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


async def login(client):
    res = await client.post(
        "/api/admin/login",
        headers={"Origin": "http://testserver"},
        json={"username": "tester", "password": "local-test-password"},
    )
    assert res.status_code == 200
    return res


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
    if rid in api.app.state.runtime.running:
        await api.app.state.runtime.running[rid]
    return (await c.get("/runs/" + rid)).json()


async def record(c, kind, *, status=200, **kwargs):
    v = (await c.get("/api/personal")).json()["version"]
    r = await c.post(
        "/api/personal",
        json={"kind": kind, "request_id": db.uid(), "version": v, **kwargs},
    )
    assert r.status_code == status, r.text
    return r.json()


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
