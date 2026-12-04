import asyncio
import base64
import json
import os
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from sqlalchemy import text

from buddy import main as api
from buddy.admin import agent_configs, auth
from buddy.agent import config
from buddy.agent.runtime import Runtime
from buddy.chat import runs
from buddy.core import database as store
from buddy.evaluation.agent import trials
from buddy.evaluation.agent.scoring import CASES
from buddy.llm import profiles
from buddy.shopping import domain as shopping
from tests.support import (
    action,
    browser,
    consent,
    create,
    finish,
    make,
    message,
    scripted,
    temporary_database,
    use_runtime,
)

OWNER = {"username": "tester", "role": "owner", "sensitive": True}
BASE = profiles.BASE
PROFILE = {
    "name": "我的模型",
    "base": "https://example.invalid/v1",
    "model": "my-model",
    "key": "private-api-secret",
}


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("PROFILE_MASTER_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hasher.hash("test-local-account"))
    monkeypatch.setenv("MODEL_ID", "system-model")
    monkeypatch.setenv("MODEL_BASE_URL", "https://system.invalid")
    monkeypatch.setenv("ARK_API_KEY", "system-test-key")
    use_runtime(monkeypatch, Runtime(shopping, scripted))
    with temporary_database():
        yield


async def test_profile_scope_selection_consent_and_deletion(monkeypatch):
    async with browser() as a, browser() as b:
        await create(a)
        await create(b)
        await consent(a)
        await consent(b)
        old = await make(a)
        pid = (await a.post(BASE, json=PROFILE)).json()["id"]
        url = BASE + "/" + pid
        pick = {"id": pid, "version": 1, "confirm": True}
        assert PROFILE["key"] not in (await a.get(BASE)).text
        assert (await b.get(BASE)).json()["items"] == []
        assert (await b.put(url, json=dict(PROFILE, version=1))).status_code == 404
        assert (await b.post(url + "/test", json=pick)).status_code == 404
        assert (await b.request("DELETE", url, json={"version": 1})).status_code == 404
        assert (
            await b.put((await make(b)) + "/model-profile", json=pick)
        ).status_code == 404
        assert (await a.post(BASE + "/default", json=pick)).status_code == 200
        assert (await a.get(old)).json()["profile_id"] is None
        chat = await make(a)
        assert (await a.get(chat)).json()["profile_id"] == pid
        with store.engine.connect() as c:
            assert PROFILE["key"].encode() not in c.scalar(
                text("SELECT secret FROM model_profiles")
            )
        calls = []

        async def stub(owner, id, version, system, ctx):
            calls.append(id)
            return await scripted(system, ctx)

        monkeypatch.setattr(profiles, "complete", stub)
        body = message(selection=0)
        first = await finish(a, chat, body)
        assert first["status"] == "Completed" and first["model_name"] == "my-model"
        assert set(calls) == {pid} and len(calls) > 3
        assert (
            await a.put(chat + "/model-profile", json={"selection": 0})
        ).status_code == 200
        assert (
            await a.post(chat + "/messages", json=message(1, selection=0))
        ).status_code == 409
        assert (await a.post(chat + "/messages", json=body)).json()["run_id"] == first[
            "run_id"
        ]
        assert (await finish(a, chat, message(1, selection=1)))[
            "model_name"
        ] == "system-model"
        assert (
            await a.put(chat + "/model-profile", json=dict(pick, selection=1))
        ).status_code == 200
        assert (
            await a.put(
                url, json=dict(PROFILE, key="", base="https://new.invalid", version=1)
            )
        ).status_code == 422
        waiting = asyncio.Event()

        async def slow(*args):
            await waiting.wait()
            return action(text="迟到")

        monkeypatch.setattr(profiles, "complete", slow)
        rid = (await a.post(chat + "/messages", json=message(2, selection=2))).json()[
            "run_id"
        ]
        assert (
            await a.put(chat + "/model-profile", json={"selection": 2})
        ).status_code == 409
        assert (await a.request("DELETE", url, json={"version": 1})).status_code == 200
        waiting.set()
        if rid in api.app.state.runtime.running:
            await api.app.state.runtime.running[rid]
        assert runs.read(rid)["state"] == "Cancelled"
        assert (await a.get(BASE)).json()["default"] is None
        assert (
            await a.post(chat + "/messages", json=message(3, selection=2))
        ).status_code == 404
        assert (
            await a.put(chat + "/model-profile", json={"selection": 2})
        ).status_code == 200


async def test_pinned_endpoint_and_fixed_probe(monkeypatch):
    for endpoint in [
        "http://example.com",
        "https://user@host",
        "https://host/path?secret",
        "https://host:8888",
    ]:
        with pytest.raises(HTTPException):
            profiles.address(endpoint)
    for ip in ("127.0.0.1", "::1", "169.254.169.254", "192.168.1.1"):
        with pytest.raises(profiles.model.ModelUnavailable):
            await profiles.resolve(ip)
    async with browser() as a:
        await create(a)
        await consent(a)
        pid = (await a.post(BASE, json=PROFILE)).json()["id"]
        calls = []
        status = 200

        async def resolve(host):
            assert host == "example.invalid"
            return "93.184.216.34"

        @asynccontextmanager
        async def stream(self, method, url, **kw):
            calls.append(kw)
            if status == "timeout":
                raise httpx.ReadTimeout("private error")
            if status == "invalid":
                yield httpx.Response(200, stream=httpx.ByteStream(b"invalid"))
                return
            assert str(url) == "https://93.184.216.34/v1/chat/completions"
            assert (
                kw["extensions"]["sni_hostname"]
                == kw["headers"]["Host"]
                == "example.invalid"
            )
            assert kw["headers"]["Authorization"] == "Bearer " + PROFILE["key"]
            assert not self.follow_redirects
            content = json.dumps(
                {"choices": [{"message": {"content": action(text="OK")[0]}}]}
            )
            yield httpx.Response(status, stream=httpx.ByteStream(content.encode()))

        monkeypatch.setattr(profiles, "resolve", resolve)
        monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
        url = BASE + "/" + pid + "/test"
        body = {"version": 1, "confirm": True}
        assert (await a.post(url, json=body)).json()["status"] == "连接正常"
        assert json.loads(calls[0]["json"]["messages"][1]["content"]) == {"test": True}
        for status in (302, 401, 404, 429, "invalid", "timeout"):
            assert (await a.post(url, json=body)).json()["status"] != "连接正常"
        await consent(a, False)
        assert (await a.post(url, json=body)).json()["status"] != "连接正常"
        assert len(calls) == 7


def test_versions_trial_policy_and_release():
    initial = agent_configs.listing(OWNER)
    draft = config.defaults()
    draft["name"] = "测试版"
    draft["roles"]["Coordinator"]["prompt"] = "先解释差价"
    with pytest.raises(HTTPException):
        agent_configs.save(config.Settings(**draft), dict(OWNER, role="viewer"))
    key = agent_configs.save(config.Settings(**draft), OWNER)["id"]
    draft["roles"]["Coordinator"]["tools"] = ["search_products"]
    with pytest.raises(ValueError):
        config.Settings(**draft)
    trial = trials.Trial(baseline=initial["active"], candidate=key, sample="phone")
    with pytest.raises(HTTPException):
        trials.launch(trial.model_copy(update={"live": True}), OWNER)
    token = trials.launch(trial, OWNER)["id"]
    trials.control(token, trials.Control(action="pause"), OWNER)
    assert not trials.process()
    trials.control(token, trials.Control(action="resume"), OWNER)
    assert trials.process() and trials.process()
    report = trials.detail(token, OWNER)
    assert report["state"] == "done" and report["reports"][key]["success_rate"] == 1
    assert (
        "details"
        not in trials.detail(token, dict(OWNER, role="viewer"))["reports"][key]
    )
    trials.control(
        token, trials.Control(action="review", sample="phone", reason="已检查"), OWNER
    )
    with pytest.raises(HTTPException):
        agent_configs.release(
            key,
            "publish",
            agent_configs.Release(version=1, reason="试跑", trial=token),
            OWNER,
        )
    assert agent_configs.listing(OWNER)["active"] == initial["active"]


async def test_release_pins_waiting_run_then_rolls_back(monkeypatch):
    # Construct a passing report inside the disposable test schema only.

    initial = agent_configs.listing(OWNER)
    draft = config.defaults()
    draft["roles"]["Coordinator"].update(model="v2", prompt="简洁解释")
    original = draft["tool_policies"]["search_reviews"]["threshold"]
    draft["tool_policies"]["search_reviews"]["threshold"] = 7
    key = agent_configs.save(config.Settings(**draft), OWNER)["id"]
    plan = trials.Trial(
        baseline=initial["active"],
        candidate=key,
        live=True,
        call_limit=1000,
        confirm=True,
    )
    trial = trials.launch(plan, OWNER)["id"]
    row = {
        "status": "Completed",
        "ms": 4,
        "failures": [],
        "tp": 1,
        "fp": 0,
        "fn": 0,
        "cost": 0.1,
    }
    results = {
        k: {code: [row] * (3 if code == "decision" else 2) for code in CASES}
        for k in ("initial", key)
    }
    with store.engine.begin() as c:
        c.execute(
            text("UPDATE agent_trials SET results=:data,state='done' WHERE id=:id"),
            {"id": trial, "data": Jsonb(results)},
        )

    async def ask(system, ctx):
        if not ctx["已执行"] and "简洁解释" not in system:
            return action("ASK_USER", text="谁听不清？")
        return action(text="无需购买")

    use_runtime(monkeypatch, Runtime(shopping, ask))
    async with browser() as client:
        await create(client)
        await consent(client)
        url = await make(client)
        first = await finish(client, url, message(content="听不清"))
        assert first["status"] == "WaitingUser"
        change = agent_configs.Release(version=1, reason="隔离测试", trial=trial)
        agent_configs.release(key, "publish", change, OWNER)
        with pytest.raises(HTTPException):
            agent_configs.release("initial", "rollback", change, OWNER)
        old = await finish(
            client, url, message(1, "已解决", kind="reply", reply_to=first["run_id"])
        )
        assert old["model_name"] == "system-model" and old["status"] == "Completed"
        new = await finish(client, url, message(2, "已解决"))
        assert new["model_name"] == "v2" and new["status"] == "Completed"
        for rid, threshold in [(first["run_id"], original), (new["run_id"], 7)]:
            policy = runs.read(rid)["agent"]["tool_policies"]["search_reviews"]
            assert policy["threshold"] == threshold
        agent_configs.release(
            "initial",
            "rollback",
            agent_configs.Release(version=2, reason="回滚"),
            OWNER,
        )
        assert agent_configs.listing(OWNER)["active"] == "initial"
        assert (await client.get("/runs/" + new["run_id"])).json()["model_name"] == "v2"
        with store.engine.connect() as c:
            assert (
                c.scalar(
                    text(
                        "SELECT count(*) FROM audit_log WHERE action IN ('agent.publish','agent.rollback')"
                    )
                )
                == 2
            )


async def test_personal_failure_never_falls_back(monkeypatch):
    calls = []

    async def fail(*args):
        calls.append(1)
        raise profiles.model.ModelUnavailable("个人 API 鉴权失败")

    monkeypatch.setattr(profiles, "complete", fail)
    async with browser() as client:
        await create(client)
        await consent(client)
        pid = (await client.post(BASE, json=PROFILE)).json()["id"]
        url = await make(client)
        choice = {"id": pid, "version": 1, "confirm": True}
        await client.put(url + "/model-profile", json=choice)
        res = await finish(client, url, message(selection=1))
        assert len(calls) == 1 and res["status"] == "Failed"
        assert res["gaps"] == ["个人 API 鉴权失败"]
        assert PROFILE["key"] not in str(runs.read(res["run_id"]))
