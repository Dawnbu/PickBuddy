"""Use the original parent/child and Ark + Milvus retrieval code for approved editions."""

import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from fastapi import HTTPException

from buddy.rag import index as ix

from .storage import connect, event, read_post
from .tracing import auxiliary, tool_context

COLLECTION = "pb_market_ark_1024_v1"
os.environ.setdefault("MILVUS_URI", os.getenv("PB_MILVUS", "http://127.0.0.1:19534"))


def ready():
    return urlsplit(
        os.getenv("MODEL_BASE_URL", "")
    ).hostname == "ark.cn-beijing.volces.com" and bool(os.getenv("ARK_API_KEY"))


def enqueue(c, cmd):
    if not ready() or cmd.get("confirm") is not True:
        raise HTTPException(422, "请配置方舟服务并确认向量化费用")
    pid = cmd.get("id")
    if type(pid) is not int:
        raise HTTPException(422)
    rows = c.execute(
        """SELECT id,version,body FROM article WHERE state='approved'
        AND (%s=0 OR (id=%s AND version=%s)) FOR UPDATE""",
        (pid, pid, cmd.get("version", 0)),
    ).fetchall()
    if not rows:
        raise HTTPException(409, "未找到可用版本")
    for row in rows:
        for span in ix.split(row["body"]):
            job = c.execute(
                """INSERT INTO market_passage(article,version,a,b,i,j)
                VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                (
                    row["id"],
                    row["version"],
                    span["parent_start"],
                    span["parent_end"],
                    span["child_start"],
                    span["child_end"],
                ),
            ).fetchone()
            if job:
                event(c, "job.embed", job)


def build(pid):
    with connect() as c:
        row = c.execute(
            """SELECT p.* FROM market_passage p JOIN article a ON a.id=p.article AND a.version=p.version
            WHERE p.id=%s AND a.state='approved' AND NOT p.indexed""",
            (pid,),
        ).fetchone()
    if not row:
        return
    if not ready():
        raise RuntimeError("embedding unavailable")
    ix.ensure(COLLECTION)
    post = read_post(row["article"], row["version"])
    if not post:
        return
    text = post["title"] + " " + post["body"][row["i"] : row["j"]]
    vector = ix.embed(text)
    with connect() as c:
        if not c.execute(
            """SELECT 1 FROM article WHERE id=%s AND version=%s AND state='approved'
                FOR UPDATE""",
            (row["article"], row["version"]),
        ).fetchone() or not read_post(row["article"], row["version"]):
            return
        ix.client().upsert(
            COLLECTION, [dict(id=pid, passage=text, dense=vector)], timeout=10
        )
        c.execute("UPDATE market_passage SET indexed=true WHERE id=%s", (pid,))


def cleanup():
    with connect() as c:
        stale = c.execute("""SELECT p.id,p.indexed FROM market_passage p WHERE NOT EXISTS
        (SELECT 1 FROM article a WHERE a.id=p.article AND a.version=p.version AND a.state='approved')
        LIMIT 100 FOR UPDATE SKIP LOCKED""").fetchall()
        if not stale:
            return
        ids = [r["id"] for r in stale if r["indexed"]]
        if ids:
            ix.client().delete(COLLECTION, ids=ids, timeout=8)
        c.execute(
            "DELETE FROM market_passage WHERE id=ANY(%s)", ([r["id"] for r in stale],)
        )


_pool = ThreadPoolExecutor(max_workers=4)


def retrieve(query, corpus):
    with connect() as c:
        rows = c.execute(
            """SELECT p.* FROM market_passage p JOIN article a ON a.id=p.article AND a.version=p.version
            WHERE p.indexed AND p.article=ANY(%s) AND a.state='approved'""",
            (list(corpus),),
        ).fetchall()
    parts = {
        p["id"]: p for p in rows if p["version"] == corpus[p["article"]]["version"]
    }
    if not parts:
        return {}, []
    context = tool_context.get()

    def route(field):
        value = query
        if field == "dense" and context:
            from buddy.agent.config import tariff

            rid, origin = context
            with auxiliary(
                rid, "检索向量", ix.MODEL, target="embedding", **origin
            ) as entry:
                value = ix.embed(query, meter=entry)
                rate = tariff("EMBED").get("input_price")
                if rate is not None and entry.get("input_tokens") is not None:
                    entry.update(
                        input_price=rate, cost=entry["input_tokens"] * rate / 1_000_000
                    )
        return ix.search(COLLECTION, list(parts), field, value)

    futures = {
        field: _pool.submit(route, field)
        for field in ("sparse", "dense")
        if field == "sparse" or ready()
    }
    from concurrent.futures import wait

    wait(futures.values(), timeout=5)
    routes = {
        k: f.result() for k, f in futures.items() if f.done() and not f.exception()
    }
    chosen = {}
    for idx in ix.fuse(routes):
        p = parts[idx]
        chosen.setdefault(p["article"], (p["a"], p["b"]))
    return chosen, list(routes)
