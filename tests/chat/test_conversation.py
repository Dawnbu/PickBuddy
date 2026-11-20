import json
from copy import deepcopy

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from buddy.admin import agent_configs, auth
from buddy.agent import config as agent_config
from buddy.agent import context as projection
from buddy.agent.harness import rerun
from buddy.agent.runtime import Runtime
from buddy.chat import history, runs, schemas
from buddy.chat import service as chat_service
from buddy.core import database as store
from buddy.evaluation import bad_cases
from buddy.evaluation.agent import publication
from buddy.evaluation.agent import trials as agent_trials
from buddy.llm import client as model
from buddy.memory import short_term as conversation
from buddy.shopping import domain as shopping
from buddy.shopping import requirements
from buddy.user import personal
from tests.support import action, submit, temporary_database

OWNER = {"username": "tester", "role": "owner", "sensitive": True}


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hasher.hash("test-operator"))
    monkeypatch.setenv("MODEL_ID", "test-model")
    monkeypatch.setenv("ARK_API_KEY", "")
    with temporary_database():
        yield


async def simple(system, ctx):
    return action(text="答" + ctx["任务"])


def request(sid, **kwargs):
    return chat_service.submit(
        sid,
        schemas.Message(**kwargs),
        lambda old: requirements.initial(old, "base"),
        "fixture",
    )[0]


@pytest.mark.parametrize("fail", [False, True])
async def test_window_batch_and_isolated_replay(fail):
    batches = []
    calls = []

    async def fake(system, ctx):
        if system == conversation.PROMPT:
            batches.append(ctx)
            if fail:
                raise TimeoutError()
            return json.dumps({"summary": "首要考虑便携"}), 40
        calls.append(ctx)
        return await simple(system, ctx)

    runtime = Runtime(shopping, fake)
    sid = chat_service.new_session("fixture", "session")["session_id"]
    for i in range(10):
        rid = submit(f"第{i + 1}次", sid, i, str(i))
        await runtime.run(rid)
        assert len(batches) == i // 3 - 1 if i >= 6 else not batches
        assert len(calls[-1].get("近期对话", [])) == min(i, 3)
        if i >= 3:
            assert calls[-1]["近期对话"][0]["提问"] == f"第{i - 2}次"
        if i == 5:
            assert len(calls[-1]["待归纳对话"]) == 2
    assert len(batches) == 2
    assert [x["提问"] for x in batches[1]["移出窗口"]] == ["第4次", "第5次", "第6次"]
    assert batches[1]["旧摘要"] == ("" if fail else "首要考虑便携")
    r = runs.read(rid)
    assert r["models"] == 2 and r["state"] == "Completed"
    events = runs.events(rid)
    assert any(e.get("summary_status") == ("timeout" if fail else "ok") for e in events)
    assert "首要考虑便携" not in str(events)
    assert (await rerun.execute(r, events, r["agent"]))["match"]
    assert len(batches) == 2
    if not fail:
        retry = request(
            sid, kind="regenerate", target=rid, version=10, request_id="retry"
        )
        await runtime.run(retry)
        assert len(batches) == 2 and runs.read(retry)["summary"] == "首要考虑便携"


async def test_revision_switch_and_continue():
    runtime = Runtime(shopping, simple)
    first = submit("预算800元")
    await runtime.run(first)
    sid = runs.read(first)["sid"]
    second = submit("预算500元", sid, 1, "b")
    await runtime.run(second)
    old = runs.read(second)
    with pytest.raises(store.Conflict):
        request(
            sid, kind="edit", target=first, version=2, text="预算400", request_id="z"
        )
    edit = {
        "kind": "edit",
        "target": second,
        "version": 2,
        "text": "改为通勤",
        "request_id": "c",
    }
    third = request(sid, **edit)
    assert third == request(sid, **edit)
    await runtime.run(third)
    assert runs.read(third)["needs"]["budget"] == 800
    fourth = request(sid, kind="regenerate", target=third, version=3, request_id="d")
    await runtime.run(fourth)
    assert runs.read(fourth)["input"] == "改为通勤"
    assert runs.read(second) == old
    select = history.Selection(version=4, rid=second)
    with pytest.raises(store.Missing):
        history.switch_answer(sid, select, "other")
    history.switch_answer(sid, select, "fixture")
    with pytest.raises(store.Conflict):
        history.switch_answer(sid, select, "fixture")
    items = history.messages(sid, "fixture", limit=20)
    assert items["variants"] == [second, third, fourth]
    assert {m.rid for m in items["items"]} == {first, second}
    follow = submit("继续比较", sid, 5, "e")
    assert runs.read(follow)["needs"]["budget"] == 500
    assert "改为通勤" not in str(runs.read(follow)["recent"])
    with pytest.raises(store.Conflict):
        history.switch_answer(sid, history.Selection(version=6, rid=third), "fixture")


def test_projection_preserves_conflicting_evidence():
    a = {"id": "r1", "spec": "A", "excerpt": "通话清晰", "image": "long url"}
    b = dict(a, id="r2", excerpt="户外不清楚")
    obs = [{"result": [a, b, a]}]
    original = deepcopy(obs)
    ctx = {"已执行": obs}
    info = projection.project(ctx, {}, False)
    assert info["deduplicated"] == 1 and obs == original
    rows = ctx["已执行"][0]["result"]
    assert rows[1]["excerpt"] == "户外不清楚" and "excerpt" not in rows[2]


async def test_bad_case_feedback_privacy_regression_and_comparison():
    rid = submit("私人内容13812345678")
    await Runtime(shopping, simple).run(rid)
    with store.engine.connect() as c:
        mid = c.scalar(
            text("SELECT id FROM messages WHERE rid=:rid AND kind='result'"),
            {"rid": rid},
        )

    def vote(value, version):
        personal.mutate(
            personal.Rating(
                kind="rating",
                version=version,
                request_id=store.uid(),
                message_id=mid,
                helpful=value,
            ),
            "fixture",
        )

    vote(False, 0)
    assert len(bad_cases.listing(OWNER)["items"]) == 1
    vote(None, 1)
    assert not bad_cases.listing(OWNER)["items"]
    collect = bad_cases.Change(action="trace", key=rid)
    with pytest.raises(HTTPException):
        bad_cases.change(collect, dict(OWNER, role="viewer"))
    key = bad_cases.change(collect, OWNER)["id"]
    assert bad_cases.change(collect, OWNER)["id"] == key
    assert "私人内容" not in str(bad_cases.listing(OWNER))
    with pytest.raises(ValueError):
        bad_cases.Step(question="私人内容13812345678", fact="a")
    script = bad_cases.Script(
        catalog="demo01",
        turns=[
            bad_cases.Step(
                question="比较青禾 1的两个版本，非会员，推荐含运费最低的一款。",
                fact="999元",
                tools=["search_products", "calculate_offers"],
            ),
            bad_cases.Step(
                question="只要256GB版本",
                recommend="demo01-phone-01-s2",
                evidence="demo01-phone-01-s2",
                forbid="demo01-phone-01-s1",
                fact="1299元",
            ),
        ],
    )
    approve = bad_cases.Change(
        action="approve", key=key, category="推荐决策", script=script
    )
    with pytest.raises(HTTPException):
        bad_cases.change(approve, OWNER)
    bad_cases.change(approve.model_copy(update={"reviewed": True}), OWNER)
    active = agent_configs.listing(OWNER)["active"]
    cfg = agent_config.defaults()
    cfg["limits"]["tools"] = 1
    candidate = agent_configs.save(agent_config.Settings(**cfg), OWNER)["id"]
    trial = agent_trials.Trial(
        baseline=active, candidate=candidate, sample="regression"
    )
    assert agent_trials.estimate(trial, OWNER)["cases"] == ["bc-" + key]
    tid = agent_trials.launch(trial, OWNER)["id"]
    assert agent_trials.process() and agent_trials.process()
    detail = agent_trials.detail(tid, OWNER)
    assert detail["state"] == "done", detail
    assert detail["reports"][active]["passed"] == 1, detail
    assert detail["reports"][candidate]["passed"] == 0
    item = bad_cases.listing(OWNER)["items"][0]
    assert item.state == "ready" and item.outcome == "模拟失败"
    with store.engine.begin() as c:
        row = store.row(c, "SELECT * FROM agent_trials WHERE id=:id", id=tid)
        row.plan.update(live=True, keys=[active])
        assert not publication.publishable(row, active, candidate)
        for config, state in [(active, "fixed"), (candidate, "regressed")]:
            row.plan["keys"] = [config]
            bad_cases.finish(c, row)
            assert (
                c.scalar(text("SELECT state FROM bad_cases WHERE id=:id"), {"id": key})
                == state
            )
    bad_cases.change(
        bad_cases.Change(action="trial", key=tid, sample="bc-" + key), OWNER
    )
    assert len(bad_cases.listing(OWNER)["items"]) == 2


async def test_clarification_preserved_on_last_edit():
    async def ask(system, ctx):
        return (
            action(text="已解决")
            if ctx["已执行"]
            else action("ASK_USER", text="谁在用？")
        )

    runtime = Runtime(shopping, ask)
    rid = submit("听不清")
    await runtime.run(rid)
    sid = runs.read(rid)["sid"]
    submit("我自己", sid, 1, "reply", reply=rid)
    await runtime.run(rid)
    new = request(
        sid,
        version=2,
        kind="edit",
        text="我自己，已解决",
        target=rid,
        request_id="edit",
    )
    await runtime.run(new)
    current = runs.read(new)
    assert current["state"] == "Completed" and current["dialogue"] == [
        ["听不清", "谁在用？"]
    ]
    assert current["input"] == "听不清\n我自己，已解决"
    selected = history.messages(sid, "fixture", limit=20)["items"]
    assert selected[0].prefix == current["dialogue"]
    assert selected[-1].alternatives == [rid]


async def test_summary_model_target_and_gift_isolation(monkeypatch):

    requests = []

    async def complete(system, ctx, *, target):
        if system == conversation.PROMPT:
            requests.append(target)
            return json.dumps({"summary": "偏好舒适"}), 50
        return await simple(system, ctx)

    monkeypatch.setenv("SUMMARY_MODEL_ID", "compact")
    monkeypatch.setattr(model, "complete", complete)
    runtime = Runtime(shopping, complete)
    sid = chat_service.new_session("fixture", "s")["session_id"]
    for i in range(7):
        rid = submit(f"我自己第{i}次", sid, i, str(i))
        await runtime.run(rid)
    assert requests == [{"provider": "default", "model": "compact"}]
    assert runs.read(rid)["summary"] == "偏好舒适"
    gift = submit("帮爸爸买耳机", sid, 7, "gift")
    assert not runs.read(gift).get("recent") and not runs.read(gift).get("summary")


def test_price_match_and_tool_failure():
    step = bad_cases.Step(
        question="青禾价格", fact="999元", tools=["calculate_offers"]
    ).model_dump()
    view = {"result": {"text": "1999元"}, "status": "Completed", "cards": []}
    outcome = bad_cases.grade(
        view, step, [{"kind": "tool_start", "tool": "calculate_offers"}]
    )
    assert len(outcome["failures"]) == 2
