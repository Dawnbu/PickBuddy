"""One end-to-end case in a private process and disposable PostgreSQL schema."""

import asyncio
import json
import sys
import time
from types import SimpleNamespace

from buddy.agent.runtime import Runtime
from buddy.chat import runs, schemas
from buddy.chat import service as chat_service
from buddy.core import database as store
from buddy.evaluation.sandbox import sandbox
from buddy.llm import client as model
from buddy.rag import retrieval
from buddy.shopping import catalog as local_catalog
from buddy.shopping import domain as shopping
from buddy.shopping import requirements


async def replay(question, blocked, corpus, name, algorithm, complete=model.complete):
    found = []
    degraded = []
    by_id = {
        r["origin"]: SimpleNamespace(**r, child_start=0, child_end=len(r["body"]))
        for r in corpus
    }
    legacy = local_catalog.review_results

    def retrieve(posts, specs, args, detail):
        if blocked:
            return []
        if detail:
            hits = legacy(posts, specs, args, True)
            return [x for x in hits if by_id[x["id"][1:]].key in found]
        if algorithm == 0:
            hits = legacy(posts, specs, args, False)
        else:
            eligible = {
                by_id[p["id"][1:]].key: p
                for p in posts
                if p["spec"] in specs and p["id"][1:] in by_id
            }
            ranks, info = retrieval.rank(
                args.query or question,
                {k: by_id[p["id"][1:]] for k, p in eligible.items()},
                name,
                algorithm,
            )
            degraded.extend(info["degraded"])
            hits = [eligible[k] for k in ranks]
        found.extend(by_id[x["id"][1:]].key for x in hits)
        return hits

    with sandbox(corpus):
        local_catalog.review_results = retrieve
        try:
            sid = chat_service.new_session("benchmark", store.uid())["session_id"]
            msg = schemas.Message(request_id=store.uid(), version=0, text=question)
            rid = chat_service.submit(
                sid, msg, lambda _: requirements.initial(None, "base"), "benchmark"
            )[0]
            runtime = Runtime(shopping, complete)
            runtime.limits.update(models=24, tools=8, seconds=180, tokens=60000)
            started = time.perf_counter()
            await runtime.run(rid)
            r = runs.read(rid)
            if r["state"] != "Completed" or r["gaps"] or degraded:
                raise ValueError("Incomplete replay")
            refs = [by_id[k[1:]].key for k in r["result"]["refs"] if k[1:] in by_id]
            return {
                "answer": r["result"]["text"],
                "recommend": r["result"].get("recommend", []),
                "refs": refs,
                "found": list(dict.fromkeys(found)),
                "tokens": r["tokens"],
                "ms": round((time.perf_counter() - started) * 1000, 2),
                "trace": [
                    {
                        k: v
                        for k, v in event.items()
                        if k
                        in (
                            "kind",
                            "seq",
                            "task",
                            "tool",
                            "tokens",
                            "duration_ms",
                            "ids",
                        )
                    }
                    for event in runs.events(rid)
                ],
            }
        finally:
            local_catalog.review_results = legacy


if __name__ == "__main__":
    payload = json.loads(sys.stdin.buffer.read())
    result = asyncio.run(replay(**payload))
    print(json.dumps(result, ensure_ascii=True))
