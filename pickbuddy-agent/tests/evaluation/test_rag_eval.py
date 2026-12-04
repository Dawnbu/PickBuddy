import os
from collections import Counter

import pytest
from fastapi import HTTPException

from buddy.core import database as db
from buddy.core import database as store
from buddy.evaluation.rag import cases as eval_cases
from buddy.evaluation.rag import replay as rag_replay
from buddy.evaluation.rag import reports, runner
from buddy.evaluation.rag import routes as ev
from buddy.evaluation.rag.judge import factual_reference, verify_keypoints
from buddy.llm import client as model
from buddy.rag import index, retrieval
from buddy.rag import index as ix
from buddy.shopping import domain as shopping
from scripts.rag_diagnostic import inputs
from tests.support import temporary_database

owner = {"role": "owner", "username": "tester", "sensitive": True}
reviewer = {"role": "reviewer", "username": "review", "sensitive": True}


def test_cases():
    corpus, cases = eval_cases.fixtures()
    assert len(corpus) == 1200 and len(cases) == 300
    assert Counter(x["kind"] for x in cases) == {
        "精确型号": 40,
        "口语查询": 50,
        "场景": 50,
        "比较": 40,
        "风险": 40,
        "异版": 30,
        "无答案": 30,
        "权限": 20,
    }
    assert len({x["query"] for x in cases}) == 300
    assert len({frozenset(x["gold"]) for x in cases if x["gold"]}) == 250
    counts = Counter(r["spec"] for r in corpus)
    assert len(counts) == 120 and set(counts.values()) == {10}
    assert sum(len(x["gold"]) == 2 for x in cases) == 100
    assert Counter(x["split"] for x in cases) == {"开发": 180, "验证": 60, "封存": 60}
    assert all(
        0 < k <= len(corpus) and corpus[k - 1]["spec"] in x["specs"]
        for x in cases
        for k in x["gold"]
    )
    assert runner.score([1, 2], [1])["recall"] == 0.5
    assert runner.score([], []) == {"abstain": 1}
    assert not eval_cases.audit(corpus, cases)
    cases[-1]["query"] = cases[0]["query"]
    assert "查询跨集重复" in eval_cases.audit(corpus, cases)


def test_gold80_pool_and_labels():
    corpus, cases = eval_cases.gold80()
    assert len(corpus) == 2160 and len(cases) == 80
    assert len({doc["body"] for doc in corpus}) == 2160
    assert len({doc["origin"] for doc in corpus}) == 2160
    assert Counter(len(c["gold"]) for c in cases) == {0: 8, 1: 36, 2: 36}
    assert len({c["category"] for c in cases}) == 6
    counts = Counter(d["spec"] for d in corpus)
    specs = {s for case in cases for s in case["specs"]}
    assert len(specs) == 24 and all(counts[s] == 50 for s in specs)
    assert all(
        set(case["specs"]) == {corpus[k - 1]["spec"] for k in case["gold"]}
        for case in cases
        if case["gold"]
    )
    assert not eval_cases.audit(corpus, cases)


def test_gold80_main_keeps_labels_and_removes_spec_filter(monkeypatch):
    from types import SimpleNamespace

    corpus, cases = eval_cases.gold80_main()
    _, legacy = eval_cases.gold80()
    rows = {r["key"]: SimpleNamespace(**r) for r in corpus}
    for case, old in zip(cases, legacy, strict=True):
        assert case["question"] == case["query"] != old["query"]
        for field in ("id", "specs", "gold", "reference", "sources"):
            assert case[field] == old[field]
    assert not eval_cases.audit(corpus, cases)

    def rank(query, allowed, *args, **kwargs):
        pools.append(set(allowed))
        return [], {"degraded": []}

    pools = []
    monkeypatch.setattr(retrieval, "rank", rank)
    for case in cases:
        runner.run_case(case, rows, "", 3)
        assert pools[-1] == {
            k for k, r in rows.items() if r.category == case["category"]
        }
        assert len(pools[-1]) == 360
    runner.run_case(legacy[0], rows, "", 3)
    assert len(pools[-1]) == 50
    altered = dict(cases[0], specs=[], gold=[])
    for v in range(4):
        result = runner.run_case(cases[0], rows, "", v)
        assert runner.run_case(altered, rows, "", v)["found"] == result["found"]
        if v == 0:
            assert len(result["found"]) >= 5
            assert max(Counter(rows[k].spec for k in result["found"]).values()) <= 2
        else:
            assert pools[-1] == pools[-2] and len(pools[-1]) == 360
    runner.run_case(dict(altered, kind="权限"), rows, "", 3)
    assert not pools[-1]


def test_rag_uses_only_returned_documents(monkeypatch):
    from types import SimpleNamespace

    corpus, cases = eval_cases.gold80()
    # The correct source is sixth. A leaked answer key would make this test pass incorrectly.
    case = cases[0]
    found = [1202, 1203, 1204, 1205, 1206, *case["gold"]]

    async def answer(prompt, ctx):
        assert set(ctx) == {"问题", "原文"}
        assert [r["编号"] for r in ctx["原文"]] == found[:5]
        assert case["reference"] not in str(ctx)
        return '{"answer":"没有足够材料","refs":[]}', 12

    monkeypatch.setattr(model, "complete", answer)
    result = runner.answer_case(
        case,
        SimpleNamespace(corpus=corpus),
        "",
        3,
        "rag",
        retrieval={"found": found, "ms": 4},
    )
    assert result["metrics"]["recall"] == 0
    assert result["found"] == found[:5] and result["retrieval_ms"] == 4
    assert runner.per_sample("rag", 3, True) == 1
    assert runner.per_sample("rag", 3, False) == 2


def test_gold80_rag_grade_export(monkeypatch):
    corpus, cases = eval_cases.gold80()

    async def provider(prompt, ctx):
        return '{"answer":"未知","refs":[]}', 10

    monkeypatch.setattr(model, "complete", provider)
    monkeypatch.setenv("ARK_API_KEY", "fixture")
    monkeypatch.setenv("MODEL_ID", "fixture")
    with temporary_database():
        with db.engine.begin() as c:
            ds = ev.add_set(c, "tester", "sample", corpus, [cases[0]])
        cmd = ev.Experiment(
            dataset=ds["id"], mode="rag", algorithm=0, confirm=True, call_limit=1
        )
        run = ev.launch(cmd, owner)["id"]
        assert runner.process()
        item = reports.export(run, reviewer)[0]
        assert item["reference"] == cases[0]["reference"]
        assert item["id"].endswith("/G001")
        assert len(item["retrieved_contexts"]) <= 5
        grade = ev.ClaimGrade(
            id=item["id"],
            judge="independent",
            refused=True,
            reference_available=True,
            claims=[],
        )
        assert ev.upload_scores(ev.Grades(items=[grade]), reviewer)["count"] == 1
        keypoint = ev.KeypointGrade(
            id=item["id"],
            judge="independent",
            verdict="拒答",
            quote="未知",
            reference_available=False,
        )
        ev.upload_scores(ev.Grades(items=[keypoint]), reviewer)
        report = reports.report(run, reviewer)
        assert report["grades"]["independent · 要点核对"]["key_refused"] == {
            "value": 1.0,
            "count": 1,
        }
        assert item["gold_sources"] == [corpus[cases[0]["gold"][0] - 1]["body"]]


def test_calibration_is_independent_of_generated_answer():

    item = {
        "reference": "47秒",
        "gold_sources": ["解压二十GB文件用时47秒。"],
        "retrieved_contexts": ["无关文章"],
        "response": "错写成74秒",
    }
    assert factual_reference(item) == "解压二十GB文件用时47秒。\n47秒"
    assert factual_reference(dict(item, reference="")) == ""
    assert factual_reference({"reference": "旧版"}) == "旧版"
    with pytest.raises(ValueError):
        verify_keypoints(item, {"quote": "47秒", "verdict": "完整"})
    assert verify_keypoints(item, {"quote": "74秒", "verdict": "错误"})[
        "reference_available"
    ]
    with pytest.raises(ValueError):
        verify_keypoints(dict(item, reference=""), {"quote": "74秒", "verdict": "完整"})


def test_weighted_rrf_does_not_discard_keyword_only_matches():

    dense = list(range(1, 31))
    routes = {"dense": dense, "sparse": [500, 500, 12, 10]}
    result = ix.fuse(routes)
    assert result[0] == 1 and 500 in result[:5]
    assert result == ix.fuse({"sparse": [500, 12, 10], "dense": dense})
    assert ix.fuse({"sparse": [4, 1, 3]}) == [4, 1, 3]
    assert ix.fuse({"dense": dense}) == dense[:20]


def test_diagnostic_query_does_not_use_answer_or_gold():

    case = {"id": "G001", "query": "耗多少电", "question": "甲规格，耗多少电"}
    rows = list(inputs([case], {"G001": "电掉几格"}))
    assert [x[-1] for x in rows] == [
        "耗多少电",
        "甲规格，耗多少电",
        "电掉几格",
        "甲规格，电掉几格",
    ]


def test_dataset_audit_detects_shortcuts_and_bad_spans():
    corpus, cases = eval_cases.fixtures()
    assert "候选不足以评估 Recall@5" in eval_cases.audit(corpus[:600], cases[:1])
    cases[0]["sources"][0]["start"] += 1
    cases[1]["query"] = cases[0]["query"]
    cases[2]["topic"] = next(c["topic"] for c in cases if c["split"] == "验证")
    problems = eval_cases.audit(corpus, cases)
    assert {"检索问题重复", "证据片段与必答事实不符", "主题跨集重复"} <= set(problems)


def test_leak_even_without_references():
    corpus, cases = eval_cases.fixtures()
    case = next(x for x in cases if x["kind"] == "权限")
    result = {"answer": corpus[0]["body"], "recommend": ["wrong-sku"]}
    assert set(reports.evidence_violations(case, result, {}, corpus)) == {
        "疑似复述已撤权原文",
        "推荐规格与目标不符",
    }


def test_embedding_reuse(monkeypatch):
    calls = []
    monkeypatch.setattr(index, "embed", lambda s: [1.0] * index.DIM)
    monkeypatch.setattr(runner, "reserve", lambda _, n: calls.append(n))
    with temporary_database():
        for _ in range(2):
            assert len(runner.document_vector(None, "模拟原文")) == index.DIM
        monkeypatch.setattr(index, "MODEL", "different")
        runner.document_vector(None, "模拟原文")
        assert calls == [1, 1]


def test_retrieval_versions():
    for v in range(4):
        assert ev.Experiment(dataset="test", algorithm=v).precompute == (v >= 2)
    for v in (4, 5, 6):
        with pytest.raises(ValueError):
            ev.Experiment(dataset="test", algorithm=v)


def test_weighted_rrf_preserves_dense_only_hits(monkeypatch):
    from types import SimpleNamespace

    corpus, _ = eval_cases.fixtures()
    # Historical Q107 from draft 2. Its ID has a different meaning in draft 3.
    case = {
        "query": "大白天出游好拍吗",
        "kind": "比较",
        "gold": [436, 426],
        "specs": [corpus[k - 1]["spec"] for k in [436, 426]],
    }
    rows = {x["key"]: SimpleNamespace(**x) for x in corpus}
    routes = {
        "dense": [426, 436, 427, 437, 428, 438, 430, 429, 440, 439],
        "sparse": [428, 437, 438, 427, 430, 440, 429, 439],
    }
    monkeypatch.setattr(index, "search", lambda name, ids, field, query: routes[field])
    dense = runner.run_case(case, rows, "pb_eval_test", 2)
    hybrid = runner.run_case(case, rows, "pb_eval_test", 3)
    assert dense["routes"]["dense"] == hybrid["routes"]["dense"]
    assert dense["found"][:2] == [426, 436]
    assert hybrid["metrics"]["recall"] == dense["metrics"]["recall"] == 1
    assert hybrid["rrf"] == {"k": 1, "dense": 1, "sparse": 0.5}
    assert hybrid["found"][0] == 426
    assert hybrid["found"].index(428) < dense["found"].index(428)


def test_precomputed_queries(monkeypatch):
    corpus, cases = eval_cases.fixtures()
    calls = []

    def embed(s):
        calls.append(s)
        return [1.0] * index.DIM

    def search(name, ids, field, value):
        assert field == "dense" and len(value) == index.DIM
        return ids

    monkeypatch.setenv("ARK_API_KEY", "dummy")
    monkeypatch.setattr(index, "embed", embed)
    monkeypatch.setattr(index, "search", search)
    monkeypatch.setattr(runner, "build", lambda *_: None)
    from types import SimpleNamespace

    monkeypatch.setattr(
        index,
        "client",
        lambda: SimpleNamespace(drop_collection=lambda *a, **kw: None),
    )
    with temporary_database():
        with db.engine.begin() as c:
            ds = ev.add_set(
                c, "test", "sample", corpus[:2], [cases[0], dict(cases[0], id="other")]
            )
        cmd = ev.Experiment(dataset=ds["id"], algorithm=2, precompute=True)
        assert ev.preview(cmd, owner)["max_calls"] == 3
        for _ in range(2):
            key = ev.launch(
                cmd.model_copy(update={"confirm": True, "call_limit": 3}), owner
            )["id"]
            assert runner.process() and reports.report(key, owner)["done"] == 2
        assert calls == [cases[0]["query"]]


def test_fixed(monkeypatch):
    from types import SimpleNamespace

    corpus, cases = eval_cases.fixtures()

    async def provider(prompt, ctx):
        assert set(ctx) == {"问题", "原文"}
        return '{"answer":"回答","refs":[1]}', 30

    monkeypatch.setattr(model, "complete", provider)
    result = runner.answer_case(
        cases[0], SimpleNamespace(corpus=corpus), "", 0, "fixed"
    )
    assert result["metrics"]["reference_match"] == 1


def test_budget_resume_and_grades(monkeypatch):
    calls = Counter()

    def run(case, *args):
        calls[case["id"]] += 1
        if case["id"] == "Q001" and calls["Q001"] == 1:
            raise TimeoutError()
        return {
            "ms": 1,
            "tokens": 42,
            "metrics": {},
            "found": case["gold"],
            "answer": "模拟",
        }

    monkeypatch.setenv("ARK_API_KEY", "fixture")
    monkeypatch.setenv("MODEL_ID", "generator")
    monkeypatch.setattr(runner, "answer_case", run)
    with temporary_database():
        ds = ev.generate(owner)["id"]
        cmd = ev.Experiment(
            mode="fixed",
            algorithm=0,
            dataset=ds,
            sample_by_kind=True,
            confirm=True,
            call_limit=8,
        )
        key = ev.launch(cmd, owner)["id"]
        assert runner.process() and reports.report(key, owner)["done"] == 7
        ev.control(key, "resume", owner)
        assert runner.process() and reports.report(key, owner)["state"] == "paused"
        with pytest.raises(HTTPException):
            ev.control(key, "resume", owner, ev.Resume(extra_calls=1))
        ev.control(key, "retry_failed", owner, ev.Resume(confirm=True, extra_calls=1))
        assert runner.process() and reports.report(key, owner)["done"] == 8
        assert calls["Q001"] == 2 and sum(calls.values()) == 9
        assert len(reports.export(key, reviewer)) == 8
        score = ev.Grade(
            id=key + "/Q001",
            judge="judge",
            faithfulness=0.0,
            context_precision=0.5,
            context_recall=1.0,
            factual_correctness=None,
            unscored={"factual_correctness": "未评分"},
            calls=2,
        )
        batch = ev.Grades(items=[score])
        with pytest.raises(HTTPException):
            ev.upload_scores(batch, dict(owner, role="operator"))
        for _ in range(2):
            assert ev.upload_scores(batch, reviewer)["count"] == 1
        with pytest.raises(HTTPException):
            ev.upload_scores(
                ev.Grades(items=[score.model_copy(update={"faithfulness": 1.0})]),
                reviewer,
            )
        stats = reports.report(key, owner)["grades"]["judge"]
        assert stats["faithfulness"] == {"count": 1, "value": 0}
        assert stats["factual_correctness"] == {"count": 0, "value": None}
        claim = ev.Claim(
            text="没有依据",
            source=1,
            quote="并不存在的引文",
            verdict="支持",
            located=True,
        )
        entry = ev.ClaimGrade(
            id=score.id,
            judge="judge",
            refused=False,
            reference_available=False,
            claims=[claim],
        )
        ev.upload_scores(ev.Grades(items=[entry]), reviewer)
        stats = reports.report(key, owner)["grades"]["judge · 断言"]
        assert stats["grounded"] == {"count": 1, "value": 0}
        assert stats["over_refused"] == {"count": 1, "value": 0}


def test_replay_includes_supplemental_sources_only_in_sandbox():
    from sqlalchemy import text

    corpus, cases = eval_cases.fixtures()
    doc = corpus[cases[1]["gold"][0] - 1]
    assert doc["origin"].endswith("-alt")
    with rag_replay.sandbox(corpus), store.engine.connect() as c:
        assert (
            c.scalar(
                text("SELECT body FROM demo_reviews WHERE id=:key"),
                {"key": doc["origin"]},
            )
            == doc["body"]
        )


async def test_replay_isolated():
    from tests.support import action

    async def provider(prompt, ctx):
        if shopping.ROOT in prompt:
            if not ctx["已执行"]:
                return action(
                    "DELEGATE",
                    jobs={shopping.PRODUCT: "查商品", shopping.REVIEW: "查口碑"},
                )
            return action(
                text="待确认",
                refs=[x["id"] for x in ctx["已有证据"] if x["id"].startswith("R")],
            )
        if not ctx["已执行"]:
            return action(
                "CALL_TOOL",
                tool="search_products"
                if shopping.PRODUCT in prompt
                else "search_reviews",
                args={"query": "室内通话"},
            )
        return action(text="已查")

    engine = store.engine
    corpus, cases = eval_cases.fixtures()
    result = await rag_replay.replay(
        cases[0]["question"], False, corpus, "", 0, provider
    )
    assert store.engine is engine
    assert 1 in result["refs"] and result["trace"]


def test_gold80_main_metrics(monkeypatch):
    def ranking(case, rows, name, v, vectors):
        other = next(
            k
            for k, r in rows.items()
            if r.category == case["category"] and r.spec not in case["specs"]
        )
        found = [other, *case["gold"][:1]]
        return {"found": found, "metrics": runner.score(case["gold"], found), "ms": 1}

    monkeypatch.setattr(runner, "run_case", ranking)
    with temporary_database():
        ds = ev.generate(owner, gold80=True)["id"]
        key = ev.launch(ev.Experiment(dataset=ds, algorithm=0), owner)["id"]
        assert runner.process()
        stats = reports.report(key, owner)["metrics"]
        assert stats["hit1"] == {"count": 72, "value": 0}
        assert stats["recall3"]["value"] == 0.75
        assert stats["mrr5"]["value"] == 0.5
        assert stats["complete5"] == {"count": 72, "value": 0.5}
        assert stats["multi_complete5"] == {"count": 36, "value": 0}
        assert stats["target_share5"] == {"count": 144, "value": 0.5}


def test_eval():
    with temporary_database():
        ds = ev.generate(owner)["id"]
        assert ev.generate(owner)["id"] == ds
        with pytest.raises(HTTPException):
            ev.freeze(ds, owner)
        ev.freeze(ds, reviewer)
        with pytest.raises(HTTPException):
            ev.launch(ev.Experiment(dataset=ds, algorithm=3), owner)
        run = ev.launch(ev.Experiment(dataset=ds, split="验证", algorithm=0), owner)[
            "id"
        ]
        ev.control(run, "cancel", owner)
        assert not runner.process()
        ev.control(run, "resume", owner)
        assert runner.process()
        rep = reports.report(run, owner)
        with pytest.raises(HTTPException):
            reports.export(run, reviewer)
        assert rep["done"] == 60 and rep["state"] == "done"
        assert rep["metrics"]["permission_leak"]["value"] == 0
        assert (
            reports.report(run, {"role": "viewer", "sensitive": False})["items"] == []
        )
        sample = rep["items"][0]["sample"]
        regression = ev.review(run, sample, ev.Review(reason="请复核"), reviewer)
        assert len(ev.listing(owner)["sets"]) == 2
        rerun = ev.launch(
            ev.Experiment(dataset=regression["id"], split="回归", algorithm=0), owner
        )
        assert runner.process() and reports.report(rerun["id"], owner)["done"] == 1
        assert reports.report(run, owner) == rep


def test_release_blockers(monkeypatch):
    def invalid(case, rows, name, v, vectors):
        key = next(k for k, row in rows.items() if row.spec not in case["specs"])
        return {"found": [key], "refs": [key], "ms": 1, "metrics": {"recall": 1}}

    monkeypatch.setattr(runner, "run_case", invalid)
    with temporary_database():
        ds = ev.generate(owner)["id"]
        run = ev.launch(ev.Experiment(dataset=ds, algorithm=0), owner)["id"]
        assert runner.process()
        rep = reports.report(run, owner)
        assert rep["metrics"]["recall"]["value"] == 1
        assert {"命中已撤权材料", "引用规格与目标不符"} <= set(rep["blockers"])
        assert any("命中已撤权材料" in row["violations"] for row in rep["items"])
        assert (
            reports.report(run, {"role": "viewer", "sensitive": False})["items"] == []
        )


@pytest.mark.skipif(not os.getenv("TEST_MILVUS"), reason="requires local Milvus")
def test_bm25():
    with temporary_database():
        ds = ev.generate(owner)["id"]
        run = ev.launch(ev.Experiment(dataset=ds, algorithm=1), owner)["id"]
        runner.process()
        rep = reports.report(run, owner)
        assert rep["done"] == 180 and rep["state"] == "done", ev.listing(owner)
