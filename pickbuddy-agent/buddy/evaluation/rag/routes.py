"""Offline retrieval benchmarks. Never write user history, memory or shared knowledge."""

import hashlib
import json
import os
import re
from typing import Literal

from fastapi import APIRouter
from psycopg.types.json import Jsonb
from pydantic import Field
from sqlalchemy import text

from buddy.admin import auth, operations
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.evaluation.rag import cases as eval_cases
from buddy.evaluation.rag.judge import verify_claims, verify_keypoints
from buddy.evaluation.rag.reports import GRADE_NAMES, export, report
from buddy.evaluation.rag.runner import estimate
from buddy.rag import index
from buddy.rag.knowledge import check

router = APIRouter(prefix="/api/admin/rag")


class Experiment(Body):
    mode: Literal["retrieval", "fixed", "runtime", "rag"] = "retrieval"
    dataset: str
    algorithm: int = Field(ge=0, le=3)
    precompute: bool = Field(
        default_factory=lambda data: (
            data.get("mode") in ("retrieval", "rag") and data.get("algorithm", 0) >= 2
        )
    )
    sample_by_kind: bool = False
    split: Literal["开发", "验证", "封存", "回归"] = "开发"
    confirm: bool = False
    call_limit: int = Field(ge=0, le=12000, default=0)


class Review(Body):
    reason: str = Field(min_length=1, max_length=500)


Score = float | None


class GradeKey(Body):
    id: str = Field(pattern=r"^[a-f0-9]{32}/[QG][0-9]+$")
    judge: str = Field(pattern=r"^[a-zA-Z0-9._/-]{1,120}$")


class Grade(GradeKey):
    protocol: Literal["legacy", "gold-v2", "gold-v2-factual"] = "legacy"
    faithfulness: Score = Field(ge=0, le=1)
    context_precision: Score = Field(ge=0, le=1)
    context_recall: Score = Field(ge=0, le=1)
    factual_correctness: Score = Field(ge=0, le=1)
    unscored: dict[str, str]
    calls: int = Field(ge=0)
    tokens_so_far: int = Field(ge=0, default=0)


class Claim(Body):
    text: str = Field(min_length=1, max_length=1000)
    quote: str = Field(max_length=1000)
    source: int = Field(strict=False)
    verdict: Literal["支持", "矛盾", "证据不足"]
    located: bool


class ClaimGrade(GradeKey):
    claims: list[Claim] = Field(max_length=100)
    refused: bool
    reference_available: bool
    tokens: int | None = None


class KeypointGrade(GradeKey):
    verdict: Literal["完整", "部分", "错误", "拒答"]
    quote: str = Field(min_length=1, max_length=4000)
    reference_available: bool
    tokens: int | None = None


class Grades(Body):
    items: list[Grade | ClaimGrade | KeypointGrade] = Field(
        min_length=1, max_length=300
    )


@router.post("/scores")
def upload_scores(cmd: Grades, session: auth.Admin):
    auth.require(session, "reviewer", sensitive=True)
    evidence = {}
    with db.engine.begin() as c:
        for item in cmd.items:
            key, sample = item.id.split("/")
            config = db.row(
                c,
                """SELECT config FROM rag_runs r JOIN rag_results t ON r.id=t.experiment
                WHERE r.id=:id AND t.sample=:sample AND t.status='ok'""",
                id=key,
                sample=sample,
            ).config
            check(
                config["split"] != "封存"
                and config.get("mode") in ("fixed", "runtime", "rag"),
                "仅接受非封存回答评分",
                403,
            )
            check(config["generator"] != item.judge, "评审与生成模型必须不同", 422)
            if isinstance(item, (ClaimGrade, KeypointGrade)):
                if key not in evidence:
                    evidence[key] = {e["id"]: e for e in export(key, session)}

                verify, suffix = (
                    (verify_keypoints, " · 要点核对")
                    if isinstance(item, KeypointGrade)
                    else (verify_claims, " · 断言")
                )

                try:
                    record = verify(evidence[key][item.id], item.model_dump())
                except ValueError:
                    check(False, "评分引文或判定无效", 422)
            else:
                suffix = {
                    "legacy": "",
                    "gold-v2": " · 标注原文 v2",
                    "gold-v2-factual": " · 标注原文 v2 事实复测",
                }[item.protocol]
                scores = {k: getattr(item, k) for k in GRADE_NAMES}
                check(
                    set(item.unscored) == {k for k, v in scores.items() if v is None}
                    and all(
                        re.fullmatch(r"[\w-]{1,60}", v) for v in item.unscored.values()
                    ),
                    "未评分原因不完整",
                    422,
                )
                record = dict(scores, unscored=item.unscored)
            params = {
                "experiment": key,
                "sample": sample,
                "judge": item.judge + suffix,
                "actor": session["username"],
            }
            added = c.scalar(
                text("""INSERT INTO rag_grades(experiment,sample,judge,scores,actor)
                VALUES(:experiment,:sample,:judge,:scores,:actor) ON CONFLICT DO NOTHING RETURNING sample"""),
                dict(params, scores=Jsonb(record)),
            )
            if not added:
                saved = db.row(
                    c,
                    """SELECT scores FROM rag_grades WHERE experiment=:experiment
                    AND sample=:sample AND judge=:judge""",
                    **params,
                )
                check(saved.scores == record, "已有评分不可覆盖")
            else:
                operations.audit(
                    c, session["username"], "rag_grade", item.id, reason=item.judge
                )
    return {"count": len(cmd.items)}


def add_set(c, actor, name, corpus, cases):
    digest = hashlib.sha256(
        json.dumps([corpus, cases], sort_keys=True).encode()
    ).hexdigest()[:32]
    c.execute(
        text("""INSERT INTO rag_sets(id,name,corpus,cases,author) VALUES(:id,:name,:corpus,:cases,:actor)
        ON CONFLICT DO NOTHING"""),
        {
            "id": digest,
            "name": name,
            "corpus": Jsonb(corpus),
            "cases": Jsonb(cases),
            "actor": actor,
        },
    )
    operations.audit(c, actor, "rag_dataset", digest)
    return {"id": digest}


@router.post("/datasets")
def generate(session: auth.Admin, gold80: bool = False):
    auth.require(session, "operator", sensitive=True)
    corpus, cases = eval_cases.gold80_main() if gold80 else eval_cases.fixtures()
    with db.engine.begin() as c:
        name = "Gold80 · 同品类口语 360 篇" if gold80 else "demo01 · 多条件对照草案 3"
        return add_set(c, session["username"], name, corpus, cases)


@router.post("/datasets/{key}/freeze")
def freeze(key: str, session: auth.Admin):
    auth.require(session, "reviewer", sensitive=True)
    with db.engine.begin() as c:
        ds = db.row(c, "SELECT * FROM rag_sets WHERE id=:key FOR UPDATE", key=key)
        check(ds.author != session["username"], "请另一位审核员独立确认题集", 403)
        errors = eval_cases.audit(ds.corpus, ds.cases)
        check(not errors, "题集检查未通过，" + "、".join(errors), 422)
        c.execute(text("UPDATE rag_sets SET frozen=true WHERE id=:key"), {"key": key})
        operations.audit(c, session["username"], "rag_freeze", key)
    return {"ok": True}


@router.get("/datasets/{key}")
def labels(key: str, session: auth.Admin):
    auth.require(session, "reviewer", sensitive=True)
    with db.engine.connect() as c:
        ds = db.row(c, "SELECT cases,corpus FROM rag_sets WHERE id=:key", key=key)
        return {
            "checks": eval_cases.audit(ds.corpus, ds.cases),
            "cases": ds.cases,
            "corpus": ds.corpus,
        }


@router.get("/experiments")
def listing(session: auth.Admin):
    with db.engine.connect() as c:
        return {
            "sets": c.execute(
                text(
                    "SELECT id,name,jsonb_array_length(cases) AS size,frozen FROM rag_sets ORDER BY created_at DESC"
                )
            )
            .mappings()
            .all(),
            "runs": c.execute(
                text("""SELECT r.id,dataset,config,state,error,reserved,
                count(t.sample) FILTER (WHERE t.status='ok') AS done,count(t.sample) FILTER (WHERE t.status='failed') AS failed
                FROM rag_runs r LEFT JOIN rag_results t ON t.experiment=r.id
                WHERE (r.config->>'algorithm')::int BETWEEN 0 AND 3 GROUP BY r.id ORDER BY r.created_at DESC""")
            )
            .mappings()
            .all(),
        }


@router.post("/estimates")
def preview(cmd: Experiment, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.connect() as c:
        return estimate(c, cmd)


@router.post("/experiments")
def launch(cmd: Experiment, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.begin() as c:
        cost = estimate(c, cmd)
        if cost["max_calls"]:
            check(
                cmd.confirm and cmd.call_limit >= cost["max_calls"],
                "需核对模型费用并确认调用上限",
                422,
            )
            check(os.getenv("ARK_API_KEY"), "缺少方舟配置", 422)
        key = db.uid()
        c.execute(
            text(
                "INSERT INTO rag_runs(id,dataset,config,state,actor) VALUES(:key,:ds,:config,'queued',:actor)"
            ),
            {
                "key": key,
                "ds": cmd.dataset,
                "config": Jsonb(dict(cmd.model_dump(), **cost)),
                "actor": session["username"],
            },
        )
        operations.audit(c, session["username"], "rag_launch", key)
        return {"id": key}


class Resume(Body):
    extra_calls: int = Field(ge=0, le=12000, default=0)
    confirm: bool = False


@router.post("/experiments/{key}/{action}")
def control(
    key: str,
    action: Literal["cancel", "resume", "retry_failed"],
    session: auth.Admin,
    cmd: Resume | None = None,
):
    auth.require(session, "operator", sensitive=True)
    with db.engine.begin() as c:
        if action != "cancel":
            config = db.row(
                c, "SELECT config FROM rag_runs WHERE id=:key", key=key
            ).config
            check(
                config["algorithm"] != 3 or config.get("rrf") == index.RRF,
                "RRF 配置已更新，请新建实验以免混用结果",
            )
        if cmd and cmd.extra_calls:
            check(action != "cancel" and cmd.confirm, "请确认追加调用上限", 422)
            check(
                c.scalar(
                    text("""UPDATE rag_runs SET config=jsonb_set(config,'{call_limit}',
                to_jsonb((config->>'call_limit')::int + :n)) WHERE id=:key
                AND (config->>'call_limit')::int + :n <= 12000 RETURNING id"""),
                    {"n": cmd.extra_calls, "key": key},
                ),
                "实验最多预留 12000 次调用",
                422,
            )
            operations.audit(
                c,
                session["username"],
                "rag_budget",
                key,
                reason=f"追加 {cmd.extra_calls} 次",
            )
        states = (
            ["running", "queued"]
            if action == "cancel"
            else ["cancelled", "failed", "partial", "paused"]
        )
        check(
            c.scalar(
                text(
                    """UPDATE rag_runs SET state=:state,error='',lease=NULL WHERE id=:key AND state=ANY(:states) AND (config->>'algorithm')::int BETWEEN 0 AND 3 RETURNING id"""
                ),
                {
                    "key": key,
                    "states": states,
                    "state": "cancelled" if action == "cancel" else "queued",
                },
            )
        )
        operations.audit(c, session["username"], "rag_" + action, key)
    return {"ok": True}


@router.post("/results/{key}/{sample}/reviews")
def review(key: str, sample: str, cmd: Review, session: auth.Admin):
    auth.require(session, "reviewer", sensitive=True)
    with db.engine.begin() as c:
        ds = db.row(
            c,
            """SELECT s.* FROM rag_sets s JOIN rag_runs r ON s.id=r.dataset JOIN rag_results t ON t.experiment=r.id
           WHERE r.id=:key AND t.sample=:sample AND r.config->>'split'<>'封存'""",
            key=key,
            sample=sample,
        )
        c.execute(
            text(
                "INSERT INTO rag_reviews(experiment,sample,actor,reason) VALUES(:key,:sample,:actor,:reason)"
            ),
            {
                "key": key,
                "sample": sample,
                "actor": session["username"],
                "reason": cmd.reason,
            },
        )
        case = next(x for x in ds.cases if x["id"] == sample)
        return add_set(
            c,
            session["username"],
            "回归 · " + sample,
            ds.corpus,
            [dict(case, split="回归")],
        )


router.get("/experiments/{key}")(report)
router.get("/experiments/{key}/export")(export)
