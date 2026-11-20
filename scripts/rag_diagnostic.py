"""Replay Gold80 retrieval only. No credentials or paid requests needed on cache hits."""

import argparse
import csv
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean
from uuid import uuid4

from sqlalchemy import text

from buddy.core import database
from buddy.evaluation.rag import cases as eval_cases
from buddy.evaluation.rag import runner
from buddy.rag import index as ix


def inputs(cases, rewrites):
    if set(rewrites) != {c["id"] for c in cases}:
        raise ValueError("Gold80 题号不一致")
    for case in cases:
        prefix = case["question"].removesuffix(case["query"])
        for wording, query in (("原问", case["query"]), ("口语", rewrites[case["id"]])):
            yield case, "规格", wording, query
            yield case, "品类", wording, prefix + query


def equal_rrf(dense, sparse):
    """Archived V3 for a paired comparison using exactly the same candidates."""
    scores = defaultdict(float)
    for route in (dense, sparse):
        for rank, key in enumerate(dict.fromkeys(route), 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda k: (-scores[k], k))[:20]


def replay(limit, output):
    corpus, cases = eval_cases.gold80()
    rewrites = eval_cases.oral_queries(cases)
    tasks = list(inputs(cases, rewrites))
    docs = {r["key"]: r["title"] + " " + r["body"] for r in corpus}
    with database.engine.connect() as conn:
        cache = dict(
            conn.execute(text("SELECT digest,dense FROM rag_eval_vectors")).all()
        )
    missing = sorted(
        s
        for s in set(docs.values()) | {x[-1] for x in tasks}
        if runner.digest(s) not in cache
    )
    if len(missing) > limit:
        raise ValueError(f"缺少 {len(missing)} 个向量，超过本次调用限额")

    def add(s):
        cache[runner.digest(s)] = runner.document_vector(None, s, ix.embed(s))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(add, missing))
    name = "pb_eval_check_" + uuid4().hex
    db = ix.client()
    ix.ensure(name)
    records = []
    try:
        items = [
            {"id": k, "passage": s, "dense": cache[runner.digest(s)]}
            for k, s in docs.items()
        ]
        for start in range(0, len(items), 100):
            db.upsert(name, items[start : start + 100], timeout=12)
        for case, scope, wording, query in tasks:
            allowed = [
                x["key"]
                for x in corpus
                if (
                    x["category"] == case["category"]
                    if scope == "品类"
                    else x["spec"] in case["specs"]
                )
            ]
            dense = ix.search(name, allowed, "dense", cache[runner.digest(query)])
            sparse = ix.search(name, allowed, "sparse", query)
            hybrid = ix.fuse({"dense": dense, "sparse": sparse})
            for v, ids in (
                ("V2", dense),
                ("V3-old", equal_rrf(dense, sparse)),
                ("V3", hybrid),
            ):
                records.append(
                    {
                        "id": case["id"],
                        "scope": scope,
                        "wording": wording,
                        "query": query,
                        "pool": len(allowed),
                        "version": v,
                        "top5": " ".join(map(str, ids[:5])),
                        **runner.score(case["gold"], ids),
                    }
                )
    finally:
        db.drop_collection(name, timeout=15)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(dict.fromkeys(k for r in records for k in r)),
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(records)
    groups = defaultdict(list)
    for r in records:
        if "recall" in r:
            groups[r["scope"], r["wording"], r["version"]].append(r)
    for label, rows in groups.items():
        print(
            *label,
            len(rows),
            mean(x["recall"] for x in rows),
            mean(x["ndcg"] for x in rows),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    replay(args.max_calls, args.output)
