"""Local lexical scoring and vector recall. Never use index text without live grant validation."""

import hashlib
import logging
import math
import os
import re
from collections import Counter

import httpx

from .storage import connect, read_post

client = httpx.Client(
    base_url=os.getenv("PB_MILVUS", "http://127.0.0.1:19534") + "/v2/vectordb/",
    trust_env=False,
    timeout=2,
)


def milvus(path, collection="pb_guides", **data):
    r = (
        client.post(path, json={"collectionName": collection, **data})
        .raise_for_status()
        .json()
    )
    if r["code"] != 0:
        raise RuntimeError(r.get("message"))
    return r.get("data")


def tokens(text):
    terms = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text.lower())
    out = []
    for word in terms:
        if word.isascii():
            out.append(word)
        else:
            out.extend(word)
            out.extend(word[i : i + 2] for i in range(len(word) - 1))
    return Counter(out)


def vector(text):
    row = [0.0] * 512
    for term, n in tokens(text).items():
        i = int.from_bytes(hashlib.blake2s(term.encode(), digest_size=4).digest())
        row[i % len(row)] += (1 + math.log(n)) * (1 if i & 512 else -1)
    if not any(row):
        row[0] = 1.0
    return row


def index():
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM article WHERE NOT indexed LIMIT 64 FOR UPDATE SKIP LOCKED"
        ).fetchall()
        if not rows:
            return
        if not milvus("collections/has")["has"]:
            milvus(
                "collections/create", dimension=512, metricType="COSINE", autoId=False
            )
        records = [
            dict(id=r["id"], vector=vector(r["title"] + " " + r["body"]))
            for r in rows
            if r["state"] == "approved"
        ]
        if records:
            milvus("entities/upsert", data=records)
        inactive = [r["id"] for r in rows if r["state"] != "approved"]
        if inactive:
            milvus("entities/delete", filter=f"id in {inactive}")
        c.execute(
            "UPDATE article SET indexed=true where id=ANY(%s)",
            ([r["id"] for r in rows],),
        )


def excerpt(body, query):
    """Overlapping offsets keep the evidence traceable to the authorized edition."""
    if len(body) <= 380:
        return body, 0
    q = tokens(query)
    spans = [(body[start : start + 380], start) for start in range(0, len(body), 310)]
    return max(spans, key=lambda pair: sum((q & tokens(pair[0])).values()))


def recall(query, category, limit=3):
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM article WHERE state='approved' AND (category=%s OR %s='')",
            (category, category),
        ).fetchall()
    if not rows:
        return []
    corpus = {r["id"]: r for r in rows}
    docs = {i: tokens(r["title"] + " " + r["body"]) for i, r in corpus.items()}
    df = Counter(term for freq in docs.values() for term in freq)
    avg = sum(map(Counter.total, docs.values())) / len(rows) or 1
    q = tokens(query)

    def bm25(i):
        f = docs[i]
        return sum(
            math.log(1 + (len(rows) - df[t] + 0.5) / (df[t] + 0.5))
            * 2.2
            * f[t]
            / (f[t] + 1.2 * (0.25 + 0.75 * f.total() / avg))
            for t in q
            if t in f
        )

    rankings = [sorted((i for i in docs if bm25(i) > 0), key=bm25, reverse=True)]
    try:
        hits = milvus(
            "entities/search", data=[vector(query)], limit=60, outputFields=["id"]
        )
        rankings.append([int(d["id"]) for d in hits if int(d["id"]) in corpus])
    except Exception:
        logging.warning("vector recall unavailable, using BM25")
    from .passages import retrieve

    parents, routes = retrieve(query, corpus)
    scores = Counter()
    for ranking in rankings:
        for pos, idx in enumerate(ranking):
            scores[idx] += 1 / (60 + pos)
    for pos, idx in enumerate(parents):
        scores[idx] += 1 / (2 + pos)
    found = []
    for idx in sorted(
        scores,
        key=lambda i: (
            query.casefold() in corpus[i]["title"].casefold(),
            scores[i],
            bm25(i),
        ),
        reverse=True,
    )[:12]:
        r = corpus[idx]
        if bm25(idx) <= 0 and idx not in parents:
            continue
        current = read_post(idx, r["version"])
        if current:
            if idx in parents:
                start, end = parents[idx]
                quote = current["body"][start:end]
            else:
                quote, start = excerpt(current["body"], query)
            found.append(
                dict(
                    id=f"post-{idx}",
                    postId=idx,
                    version=r["version"],
                    title=current["title"],
                    excerpt=quote,
                    offset=start,
                    model=current["model"],
                    relation=current.get("relation"),
                    method=("Milvus RRF · " + " + ".join(routes))
                    if idx in parents
                    else ("BM25 + Milvus RRF" if len(rankings) > 1 else "BM25"),
                )
            )
            if len(found) >= limit:
                break
    return found


def referenced(article, query):
    if not isinstance(article, dict) or not all(
        type(article.get(k)) is int for k in ("id", "version")
    ):
        return
    pid, version = article["id"], article["version"]
    with connect() as c:
        if not c.execute(
            "SELECT 1 FROM article WHERE id=%s AND version=%s AND state='approved'",
            (pid, version),
        ).fetchone():
            return
    post = read_post(pid, version)
    if post:
        quote, offset = excerpt(post["body"], query)
        return dict(
            id=f"post-{pid}",
            postId=pid,
            version=version,
            title=post["title"],
            excerpt=quote,
            offset=offset,
            model=post["model"],
            relation=post.get("relation"),
            method="用户指定的授权笔记",
        )
