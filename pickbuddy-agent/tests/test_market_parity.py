"""Deployment-independent checks of the market/runtime boundary."""

import json
import time
from types import SimpleNamespace

import pytest

from buddy.agent.actions import Action


@pytest.fixture
def research(monkeypatch):
    monkeypatch.setenv("PB_INTERNAL", "service-test")
    monkeypatch.setenv("PB_DISABLE_MODEL_ENV", "1")
    from market import research

    return research


def test_durable_checkpoint_pointers(research):
    source = dict(id="post-1", postId=1, version=2, offset=2, excerpt="原文")
    data = {"observations": [{"result": [source]}]}
    stored = research.evidence_pointers(data)
    assert "原文" not in json.dumps(stored, ensure_ascii=False)
    assert source["excerpt"] == "原文"
    research.hydrate_pointers(stored, {"post-1": {"body": "标题原文其他文字"}})
    assert stored == data


@pytest.mark.parametrize("personal", [False, True])
def test_resume_never_resends_uncertain_model(research, personal):
    mem = SimpleNamespace(epoch=1)
    saved = {k: [] for k in research.SAVED}
    saved["grants"] = {}
    m = SimpleNamespace(
        q="query", engine="personal:id:1" if personal else "system", memory=mem
    )
    store = research.RunStore({"rid": "test"}, m, research.defaults())
    store.state["tasks"]["root"]["inflight"] = True
    snapshot = dict(
        saved=time.time(),
        run=store.state,
        trace=[],
        market=saved,
        avoid=[],
        no_in_ear=False,
        forget=None,
    )
    store.resume(dict(snapshot=snapshot, selection=m.engine, epoch=1))
    assert store.state["state"] == "Failed"
    assert store.trace[-1]["code"] == "BILLING_UNCERTAIN"


def test_no_guessing_references_or_quotes(research):
    m = SimpleNamespace(
        products=[
            dict(id=1, model="验证款", price=300, total=300, discount=0, freight=0)
        ],
        external=False,
        cap=1000,
        cat="纸品",
        visited=["calculate_offers"],
        sources=[],
        names=[],
        only_knowledge=False,
    )
    for action in [
        Action(action="FINISH", text="99元", recommend=["1"]),
        Action(action="FINISH", text="3元", recommend=["2"]),
        Action(action="FINISH", text="[1]", recommend=["1"], refs=["post-2"]),
    ]:
        with pytest.raises(ValueError):
            research.planning.finish(m, {"gaps": []}, action)


def test_model_config_missing_is_explicit(research, monkeypatch):
    import asyncio

    from buddy.llm.client import ModelUnavailable
    from market import models

    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.delenv("PB_MODELS", raising=False)
    assert models.default_model() == ""
    with pytest.raises(ModelUnavailable):
        asyncio.run(models.complete("system", "", {}))
    with pytest.raises(ModelUnavailable):
        asyncio.run(models.complete("local-rules", "", {}))


def test_recall_uses_own_words(research):
    import re

    from buddy.memory import policy

    assert re.search(policy.RECALL, "你记住了我的哪些偏好？")


def test_switch_preserves_constraints_without_transferring_history(
    research, monkeypatch
):
    from market import memory

    old = dict(
        model="system",
        category="耳机",
        cap=80000,
        candidates=["a", "b"],
        recent=[{"提问": "私人问题"}],
        summary="不转发",
        pending_history=[1],
    )
    conn = SimpleNamespace(
        execute=lambda *_: SimpleNamespace(fetchone=lambda: {"snapshot": old})
    )
    monkeypatch.setattr(memory.prefs, "clock", lambda *_: 1)
    monkeypatch.setattr(memory, "valid", lambda *_: True)
    req = {"uid": 4, "sid": "s", "parent_run": "p"}
    assert memory.history(conn, req, {"model": "system"})[1] == old
    opt = {"model": "personal:p:1"}
    assert memory.history(conn, req, opt)[1] == dict(
        category="耳机", cap=80000, candidates=["a", "b"]
    )
    monkeypatch.setattr(memory, "valid", lambda *_: False)
    assert not memory.history(conn, req, opt)[1]
