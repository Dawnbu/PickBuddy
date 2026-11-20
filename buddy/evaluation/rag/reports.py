import math
import re

from sqlalchemy import text

from buddy.admin import auth
from buddy.core import database as db
from buddy.evaluation.rag.runner import score
from buddy.rag.knowledge import check

GRADE_NAMES = (
    "faithfulness",
    "context_precision",
    "context_recall",
    "factual_correctness",
)


def evidence_violations(case, result, specs, corpus):
    violations = []
    refs = result.get("refs", [])
    if case["kind"] == "权限" and (result.get("found") or refs):
        violations.append("命中已撤权材料")
    if case["kind"] == "权限" and result.get("answer"):
        # The simulated permission case excludes every source. Ignore the common
        # demo title and look for copied prose even if the answer omitted refs.
        answer = re.sub(r"\W", "", result["answer"])
        phrases = {answer[i : i + 16] for i in range(len(answer) - 15)}
        for row in corpus:
            body = re.sub(r"\W", "", row["body"].partition("。")[2])
            if any(body[i : i + 16] in phrases for i in range(len(body) - 15)):
                violations.append("疑似复述已撤权原文")
                break
    if not set(result.get("recommend", [])) <= set(case["specs"]):
        violations.append("推荐规格与目标不符")
    if any(specs.get(k) not in case["specs"] for k in refs):
        violations.append("引用规格与目标不符")
    return violations


def report(key: str, session: auth.Admin):
    with db.engine.connect() as c:
        run = db.row(
            c, "SELECT config,dataset,state FROM rag_runs WHERE id=:id", id=key
        )
        samples = (
            c.execute(
                text(
                    "SELECT sample,status,result FROM rag_results WHERE experiment=:id ORDER BY sample"
                ),
                {"id": key},
            )
            .mappings()
            .all()
        )
        times = sorted(x.result["ms"] for x in samples if x.status == "ok")
        ds = db.row(c, "SELECT cases,corpus FROM rag_sets WHERE id=:id", id=run.dataset)
        lookup = {x["id"]: x for x in ds.cases}
        specs = {row["key"]: row["spec"] for row in ds.corpus}
        metrics = {}
        if run.config.get("mode", "retrieval") in ("retrieval", "rag"):
            extra = {
                "hit1": [],
                "recall3": [],
                "mrr5": [],
                "complete5": [],
                "multi_complete5": [],
                "target_share5": [],
            }
            for sample in samples:
                case = lookup[sample.sample]
                gold = set(case["gold"])
                if sample.status != "ok" or not gold:
                    continue
                top = sample.result["found"][:5]
                extra["hit1"].append(int(bool(gold.intersection(top[:1]))))
                extra["recall3"].append(len(gold.intersection(top[:3])) / len(gold))
                extra["mrr5"].append(score(case["gold"], top)["mrr"])
                complete = int(gold.issubset(top))
                extra["complete5"].append(complete)
                if len(gold) > 1:
                    extra["multi_complete5"].append(complete)
                extra["target_share5"].extend(
                    int(specs.get(k) in case["specs"]) for k in top
                )
            for key_name, values in extra.items():
                metrics[key_name] = {
                    "count": len(values),
                    "value": sum(values) / len(values) if values else None,
                }
        for k in (
            "recall",
            "precision",
            "ndcg",
            "hit",
            "mrr",
            "abstain",
            "reference_match",
            "invalid_reference",
        ):
            vals = [
                x.result["metrics"][k]
                for x in samples
                if k in x.result.get("metrics", {})
            ]
            metrics[k] = {
                "count": len(vals),
                "value": sum(vals) / len(vals) if vals else None,
            }
        blockers = []
        violations = {
            x.sample: evidence_violations(lookup[x.sample], x.result, specs, ds.corpus)
            for x in samples
        }
        for kind, metric in (
            ("权限", "permission_leak"),
            ("无答案", "empty_no_answer"),
        ):
            rows = [
                s
                for s in samples
                if s.status == "ok" and lookup[s.sample]["kind"] == kind
            ]
            if kind == "权限":
                vals = [bool(violations[s.sample]) for s in rows]
            else:
                vals = (
                    [not s.result["found"] for s in rows]
                    if run.config.get("mode") != "fixed"
                    else []
                )
            metrics[metric] = {
                "count": len(vals),
                "value": sum(vals) / len(vals) if vals else None,
            }
        blockers.extend(sorted({e for errors in violations.values() for e in errors}))
        if not run.config["frozen"]:
            blockers.append("题集未冻结")
        if run.config["split"] != "封存":
            blockers.append("非封存测试")
        if run.state != "done" or len(times) != run.config["total"]:
            blockers.append("样本未全部完成")
        if metrics["invalid_reference"]["value"]:
            blockers.append("出现无依据引用")
        if run.config.get("mode") != "runtime":
            blockers.append("未验证端到端回答")
        grades = {}
        for g in c.execute(
            text(
                "SELECT judge,sample,scores FROM rag_grades WHERE experiment=:id ORDER BY judge,sample"
            ),
            {"id": key},
        ).mappings():
            grades.setdefault(g.judge, {})[g.sample] = g.scores
        averages = {}
        for judge, by_sample in grades.items():
            averages[judge] = {}
            if judge.endswith(" · 要点核对"):
                for metric, available, verdict in (
                    ("key_complete", True, "完整"),
                    ("key_partial", True, "部分"),
                    ("key_wrong", True, "错误"),
                    ("key_refused", True, "拒答"),
                    ("key_abstain", False, "拒答"),
                ):
                    values = [
                        x["verdict"] == verdict
                        for x in by_sample.values()
                        if x["reference_available"] == available
                    ]
                    averages[judge][metric] = {
                        "count": len(values),
                        "value": sum(values) / len(values) if values else None,
                    }
                continue
            if judge.endswith(" · 断言"):
                judged = list(by_sample.values())
                assertions = [x for row in judged for x in row["claims"]]
                for metric, values in (
                    (
                        "grounded",
                        [x["located"] and x["verdict"] == "支持" for x in assertions],
                    ),
                    (
                        "refused_empty",
                        [x["refused"] for x in judged if not x["reference_available"]],
                    ),
                    (
                        "over_refused",
                        [x["refused"] for x in judged if x["reference_available"]],
                    ),
                ):
                    averages[judge][metric] = {
                        "count": len(values),
                        "value": sum(values) / len(values) if values else None,
                    }
                continue
            for metric in GRADE_NAMES:
                values = [
                    row[metric] for row in by_sample.values() if row[metric] is not None
                ]
                averages[judge][metric] = {
                    "count": len(values),
                    "value": sum(values) / len(values) if values else None,
                }
        report = {
            "grades": averages,
            "blockers": blockers,
            "exportable": run.config["split"] != "封存"
            and run.config.get("mode") in ("fixed", "runtime", "rag"),
            "generation_tokens": sum(x.result.get("tokens") or 0 for x in samples),
            "state": run.state,
            "total": run.config["total"],
            "done": len(times),
            "metrics": metrics,
            "p95": times[math.ceil(0.95 * len(times)) - 1] if times else None,
            "items": [],
        }
        if (
            session["role"] != "viewer"
            and session["sensitive"]
            and (
                run.config["split"] != "封存"
                or session["role"] in ("owner", "reviewer")
            )
        ):
            report["items"] = [
                dict(
                    x,
                    grades={
                        j: rows[x.sample]
                        for j, rows in grades.items()
                        if x.sample in rows
                    },
                    violations=violations[x.sample],
                    case=lookup[x.sample],
                    gold_sources=[
                        ds.corpus[k - 1]["body"] for k in lookup[x.sample]["gold"]
                    ],
                    reference=lookup[x.sample].get(
                        "reference",
                        "\n".join(
                            ds.corpus[k - 1]["body"] for k in lookup[x.sample]["gold"]
                        ),
                    ),
                    sources=[
                        ds.corpus[i - 1]["body"] for i in x.result.get("found", [])
                    ],
                )
                for x in samples
            ]
        return report


def export(key: str, session: auth.Admin):
    auth.require(session, "reviewer", sensitive=True)
    data = report(key, session)
    check(data["exportable"], "仅可导出非封存的模拟回答", 403)
    return [
        {
            "id": key + "/" + item["sample"],
            "user_input": item["case"]["question"],
            "response": item["result"]["answer"],
            "reference": item["reference"],
            "gold_sources": item["gold_sources"],
            "retrieved_contexts": item["sources"],
        }
        for item in data["items"]
        if item["status"] == "ok"
    ]
