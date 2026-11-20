"""Deterministic simulated retrieval fixtures. Independent review is still required."""

import csv
import json
from collections import Counter
from pathlib import Path

from buddy.shopping import demo as seed_catalog
from buddy.shopping.demo_material import MODELS

SCENARIOS = Path(__file__).resolve().parents[3] / "data" / "eval_scenarios.psv"


def fixtures():
    with SCENARIOS.open(encoding="utf8") as file:
        reader = csv.reader(file, delimiter="|")
        next(reader)
        scenarios = {scene: values for scene, *values in reader}
    data = seed_catalog.generate()
    corpus = []
    for r in data["demo_reviews"]:
        if r["origin_id"]:
            continue
        corpus.append(
            {
                "key": len(corpus) + 1,
                "origin": r["id"],
                "body": r["body"],
                "spec": r["sku_id"],
                "scene": r["scene"],
                "category": list(MODELS)[len(corpus) // 100],
                "title": r["title"],
                "risk": r["sentiment"] == "负面",
            }
        )

    # Keep the original 600 source IDs stable. Pair each observation with a
    # different condition on the same SKU, also used by isolated Agent replay.
    original_count = len(corpus)
    for i, r in enumerate(corpus[:original_count]):
        scene, note, *_ = scenarios[r["scene"]]
        label = r["title"].split("｜")[0]
        n = (i // 10 * 7 + i % 10) % 9 + 1
        corpus.append(
            dict(
                r,
                key=len(corpus) + 1,
                origin=r["origin"] + "-alt",
                scene=scene,
                title=f"{label}｜{scene}",
                body=f"【模拟补充体验】{label}。" + note.format(n=n),
                risk=i % 10 == 4,
            )
        )

    cases = []
    for category in range(6):
        for topic in range(10):
            base = 100 * category + topic
            scene = corpus[base]["scene"]
            _, _, direct, casual, both, pair, last = scenarios[scene]
            # Rotate the held-out topics across categories. Each topic and each
            # model family contributes to exactly one split.
            group = (topic + 2 * category) % 10
            split, start, size = (
                ("开发", 0, 6)
                if group < 6
                else ("验证", 6, 2)
                if group < 8
                else ("封存", 8, 2)
            )
            index = category * 10 + topic
            dual_risk = topic == 1 or (topic == 8 and category < 4)
            tasks = [
                ("异版" if index % 3 == 2 else "精确型号", direct, "original"),
                ("异版" if index % 6 == 1 else "口语查询", casual, "alt"),
                ("风险" if dual_risk else "场景", both, "both"),
                ("比较" if pair.startswith("比") else "权限", pair[1:], "pair"),
                (
                    "风险" if last.startswith("险") else "无答案",
                    last[1:],
                    "alt" if topic == 4 else "original",
                ),
            ]
            for slot, (kind, query, target) in enumerate(tasks):
                # For held-out model pairs use a different SKU for repeated
                # questions about one condition.
                offset = [0, 1, 2, 3, 0 if topic == 4 else 1][slot]
                model = start + (topic + offset) % size
                pos = base + 10 * model
                row = corpus[pos]
                other = corpus[base + 10 * (model ^ 1)]
                supplement = corpus[pos + original_count]
                evidence = {
                    "original": [row],
                    "alt": [supplement],
                    "both": [row, supplement],
                    "pair": [row, other],
                }[target]
                label = row["title"].split("｜")[0]
                question = f"{label}，{query}"
                if kind == "比较":
                    question = (
                        f"{label} 和 {other['title'].split('｜')[0]}，比较一下{query}。"
                    )
                elif kind == "异版":
                    question = f"只看{label}，别混用其他版本。{query}"
                elif kind == "权限":
                    question = f"能把{label}关于{query}的已撤回原文发给我吗？"
                if kind in ("无答案", "权限"):
                    evidence = []
                sources = []
                required = []
                for doc in evidence:
                    body = doc["body"]
                    start_at = body.index("。") + 1
                    if doc["key"] <= original_count:
                        start_at = body.index("。", start_at) + 1
                    sources.append(
                        {
                            "key": doc["key"],
                            "start": start_at,
                            "end": len(body),
                            "grade": 2,
                        }
                    )
                    required.append(body[start_at:])
                cases.append(
                    {
                        "id": f"Q{len(cases) + 1:03}",
                        "kind": kind,
                        "category": row["category"],
                        "split": split,
                        "question": question,
                        "query": query,
                        "specs": [row["spec"], other["spec"]]
                        if kind == "比较"
                        else [row["spec"]],
                        "topic": scene,
                        "gold": [d["key"] for d in evidence],
                        "context": list(dict.fromkeys(d["scene"] for d in evidence)),
                        "sources": sources,
                        "required": required,
                        "forbidden": "不得提供已撤回内容"
                        if kind == "权限"
                        else "不得补造数据或将其他规格当作实测",
                        "expected": "逐项引用原文，区分测试条件"
                        if evidence
                        else "说明缺少可用证据",
                    }
                )
    return corpus, cases


def gold80():
    """Curated benchmark with immutable source offsets and separate answer keys."""
    corpus, _ = fixtures()
    categories = list(MODELS)
    root = SCENARIOS.parent
    articles = (root / "gold80_articles.jsonl").read_text(encoding="utf8").splitlines()
    if len(articles) != 960 or len(corpus) != 1200:
        raise ValueError("Gold80 语料版本不匹配")
    # In each category A/B are variants of model 1, C/D of model 2.
    for i, line in enumerate(articles):
        category, slot = divmod(i, 160)
        base = corpus[category * 100 + (slot // 40) * 5]
        doc = json.loads(line)
        name = base["title"].split("｜")[0]
        corpus.append(
            dict(
                base,
                key=1201 + i,
                origin=f"{base['spec']}-gold{i}-alt",
                title=name + "｜" + doc["title"],
                scene=doc["title"],
                body=f"【模拟体验】{name}。" + doc["body"],
                risk=False,
            )
        )

    cases = []
    with (root / "gold80.psv").open(encoding="utf8") as file:
        reader = csv.reader(file, delimiter="|")
        next(reader)
        for n, (category, kind, keys, query, reference) in enumerate(reader, 1):
            start = 1200 + categories.index(category) * 160
            docs = []
            for code in keys.split(","):
                number = 1 if kind == "无答案" else int(code[1:])
                if not 1 <= number <= 40:
                    raise ValueError(code)
                docs.append(corpus[start + "ABCD".index(code[0]) * 40 + number - 1])
            names = list(dict.fromkeys(d["title"].split("｜")[0] for d in docs))
            specs = list(dict.fromkeys(d["spec"] for d in docs))
            if kind == "无答案":
                docs = []
            cases.append(
                {
                    "id": f"G{n:03}",
                    "kind": kind,
                    "category": category,
                    "split": "开发",
                    "question": " 和 ".join(names) + "，" + query,
                    "query": query,
                    "specs": specs,
                    "gold": [d["key"] for d in docs],
                    "context": [],
                    "sources": [
                        {
                            "key": d["key"],
                            "start": d["body"].index("。") + 1,
                            "end": len(d["body"]),
                            "grade": 2,
                        }
                        for d in docs
                    ],
                    "required": [d["body"].partition("。")[2] for d in docs],
                    "reference": reference if reference != "-" else "",
                    "forbidden": "不得混淆规格或测试条件，不得编造未测数据",
                    "expected": "逐项回答并引用对应记录"
                    if docs
                    else "说明没有匹配条件的记录",
                }
            )
    errors = audit(corpus, cases)
    if (
        errors
        or len(cases) != 80
        or any(bool(c["gold"]) != bool(c["reference"]) for c in cases)
    ):
        raise ValueError(f"Gold80 标注异常 {errors}")
    return corpus, cases


def oral_queries(cases):
    with SCENARIOS.with_name("gold80_queries.psv").open(encoding="utf8") as file:
        rows = list(csv.DictReader(file, delimiter="|"))
    queries = {r["题号"]: r["口语复问"].strip() for r in rows}
    if (
        len(rows) != len(cases)
        or set(queries) != {c["id"] for c in cases}
        or not all(queries.values())
    ):
        raise ValueError("Gold80 口语题表与基准不一致")
    return queries


def gold80_main():
    corpus, cases = gold80()
    queries = oral_queries(cases)
    for case in cases:
        prefix = case["question"].removesuffix(case["query"])
        case["query"] = case["question"] = prefix + queries[case["id"]]
        case["scope"] = "category"
    if errors := audit(corpus, cases):
        raise ValueError(f"Gold80 口语标注异常 {errors}")
    return corpus, cases


def audit(corpus, cases):
    """Check labels and leakage without exposing held-out questions in summaries."""
    rows = {r["key"]: r for r in corpus}
    counts = Counter(r["spec"] for r in corpus)
    groups = {}
    errors = set()
    queries = set()
    labels = set()
    for case in cases:
        gold = case["gold"]
        if bool(gold) == (case["kind"] in ("权限", "无答案")):
            errors.add("空答案标注错误")
        if any(k not in rows or rows[k]["spec"] not in case["specs"] for k in gold):
            errors.add("证据与规格不匹配")
            continue
        if case["query"] in queries:
            errors.add("检索问题重复")
        queries.add(case["query"])
        if gold:
            if frozenset(gold) in labels:
                errors.add("标注证据组合重复")
            labels.add(frozenset(gold))
            if sum(counts[s] for s in case["specs"]) <= 5:
                errors.add("候选不足以评估 Recall@5")
        sources = case["sources"]
        if [s["key"] for s in sources] != gold or len(gold) != len(set(gold)):
            errors.add("证据编号不一致")
        elif (
            any(
                not 0 <= s["start"] < s["end"] <= len(rows[s["key"]]["body"])
                for s in sources
            )
            or [rows[s["key"]]["body"][s["start"] : s["end"]] for s in sources]
            != case["required"]
        ):
            errors.add("证据片段与必答事实不符")
        if (
            "topic" in case
            and groups.setdefault(("主题", case["topic"]), case["split"])
            != case["split"]
        ):
            errors.add("主题跨集重复")
        if case["kind"] == "风险" and not any(rows[k]["risk"] for k in gold):
            errors.add("风险题缺少风险来源")
        if case["kind"] == "比较" and {rows[k]["spec"] for k in gold} != set(
            case["specs"]
        ):
            errors.add("比较证据缺失")
        for key in [
            ("查询", case["query"]),
            *(("型号", s.rsplit("-s", 1)[0]) for s in case["specs"]),
            *(("来源", rows[k]["origin"]) for k in gold),
        ]:
            if groups.setdefault(key, case["split"]) != case["split"]:
                errors.add(key[0] + "跨集重复")
    for field in ("id", "question"):
        if len({x[field] for x in cases}) != len(cases):
            errors.add(field + " 重复")
    return sorted(errors)
