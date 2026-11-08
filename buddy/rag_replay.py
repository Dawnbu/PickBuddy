"""One end-to-end case in a private process and disposable PostgreSQL schema."""

import asyncio
import json
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from . import api, knowledge, model, seed_catalog, shopping, store
from .runtime import Runtime


@contextmanager
def sandbox(corpus, *, legacy=False):
    original = store.engine
    schema = "replay_" + store.uid()
    with original.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    try:
        store.engine = create_engine(
            original.url, connect_args={"options": "-csearch_path=" + schema}
        )
        command.upgrade(Config("alembic.ini"), "head")
        with store.engine.begin() as c:
            assert c.scalar(text("SELECT current_schema()")) == schema
            c.execute(
                text("""INSERT INTO users(id,username_norm,password_hash,recovery_digest,nickname,consent_version,consented_at)
             VALUES('benchmark','benchmark','disabled',:digest,'模拟评测',:notice,now())"""),
                {"digest": bytes(32), "notice": store.NOTICE},
            )
        if legacy:
            yield
            return
        tables = seed_catalog.generate()
        for doc in corpus:
            if doc["origin"].endswith("-alt"):
                tables["demo_reviews"].append(
                    {
                        "id": doc["origin"],
                        "sku_id": doc["spec"],
                        "title": doc["title"],
                        "body": doc["body"],
                        "scene": doc["scene"],
                        "kind": "使用体验",
                        "author": "模拟补充作者",
                        "sentiment": "负面" if doc["risk"] else "有取舍",
                        "sponsored": False,
                        "published_at": seed_catalog.AS_OF,
                        "origin_id": None,
                    }
                )
        seed_catalog.insert_batch(seed_catalog.BATCH, tables)
        yield
    finally:
        if store.engine is not original:
            store.engine.dispose()
        store.engine = original
        with original.begin() as c:
            c.execute(text("DROP SCHEMA " + schema + " CASCADE"))


async def replay(question, blocked, corpus, name, algorithm, complete=model.complete):
    found = []
    degraded = []
    by_id = {
        r["origin"]: SimpleNamespace(**r, child_start=0, child_end=len(r["body"]))
        for r in corpus
    }
    legacy = shopping.local.review_results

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
            ranks, info = knowledge.rank(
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
        shopping.local.review_results = retrieve
        try:
            sid = store.new_session("benchmark", store.uid())["session_id"]
            msg = api.Message(request_id=store.uid(), version=0, text=question)
            rid = store.submit(
                sid, msg, lambda _: shopping.initial(None, "base"), "benchmark"
            )[0]
            runtime = Runtime(shopping, complete)
            runtime.limits.update(models=24, tools=8, seconds=180, tokens=60000)
            started = time.perf_counter()
            await runtime.run(rid)
            r = store.read(rid)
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
                    for event in store.events(rid)
                ],
            }
        finally:
            shopping.local.review_results = legacy


if __name__ == "__main__":
    payload = json.loads(sys.stdin.buffer.read())
    result = asyncio.run(replay(**payload))
    print(json.dumps(result, ensure_ascii=True))
