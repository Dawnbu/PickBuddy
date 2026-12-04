"""Private secondary index. No text, sources or account identifiers in Milvus."""

import httpx

from .search import milvus, vector
from .storage import connect

COLLECTION = "pb_memory"


def sync():
    with connect() as c:
        obsolete = c.execute(
            "SELECT id FROM memory_cleanup LIMIT 100 FOR UPDATE SKIP LOCKED"
        ).fetchall()
        c.execute("""UPDATE preference SET indexed=false, status='expired'
            WHERE indexed AND status='active' AND expires_at<=now()""")
        rows = c.execute("""SELECT id,scope,scene,body,status,expires_at<=now() AS expired FROM preference
            WHERE NOT indexed LIMIT 100 FOR UPDATE SKIP LOCKED""").fetchall()
        if not obsolete and not rows:
            return
        if not milvus("collections/has", COLLECTION)["has"]:
            milvus(
                "collections/create",
                COLLECTION,
                dimension=512,
                metricType="COSINE",
                autoId=False,
            )
        active = [
            {
                "id": r["id"],
                "vector": vector(" ".join([r["scope"], r["scene"], r["body"]])),
            }
            for r in rows
            if r["status"] == "active" and not r["expired"]
        ]
        remove = [r["id"] for r in obsolete] + [
            r["id"] for r in rows if r["status"] != "active" or r["expired"]
        ]
        if active:
            milvus("entities/upsert", COLLECTION, data=active)
        if remove:
            milvus("entities/delete", COLLECTION, filter=f"id in {remove}")
        c.execute(
            "DELETE FROM memory_cleanup WHERE id=ANY(%s)",
            ([r["id"] for r in obsolete],),
        )
        c.execute(
            "UPDATE preference SET indexed=true WHERE id=ANY(%s)",
            ([r["id"] for r in rows],),
        )


def rank(query, ids):
    if not ids:
        return {}
    try:
        hits = milvus(
            "entities/search",
            COLLECTION,
            data=[vector(query)],
            limit=min(len(ids), 40),
            filter=f"id in {ids}",
            outputFields=["id"],
        )
        return {int(hit["id"]): float(hit["distance"]) for hit in hits}
    except (ValueError, KeyError, RuntimeError, TypeError, OSError, httpx.HTTPError):
        return {}
