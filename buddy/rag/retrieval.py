from concurrent.futures import ThreadPoolExecutor, wait

from sqlalchemy import text

from buddy.core import database as db
from buddy.rag import index

pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")


def collection(c):
    return c.scalar(text("SELECT collection FROM kb_index"))


def active_rows(c, specs, ids=None):
    return {
        r.id: r
        for r in c.execute(
            text("""SELECT k.*,d.spec,d.title,d.scene,d.origin,d.revision,d.kind,d.byline,
        d.source_url,d.relation,d.published_on,d.body FROM kb_chunks k JOIN kb_docs d ON k.doc=d.id
        WHERE d.state='live' AND d.revoked_at IS NULL AND d.spec=ANY(:specs)
        AND k.id=ANY(coalesce(CAST(:ids AS bigint[]),ARRAY[k.id])) ORDER BY k.id FOR SHARE OF d"""),
            {"specs": list(specs), "ids": ids},
        ).mappings()
    }


def child(r):
    return r.body[r.child_start : r.child_end]


def retrieve(query, specs, *, exclude=None):
    with db.engine.connect() as c:
        rows = active_rows(c, specs)
        name = collection(c)
    rows = {k: r for k, r in rows.items() if r.origin != exclude}
    chosen, info = rank(query, rows, name, 3)
    return passages(chosen, info, specs)


def rank(query, rows, name, version, *, query_vector=None):
    if version not in (0, 1, 2, 3):
        raise ValueError("仅支持 V0–V3")
    info = {"routes": {}, "degraded": []}
    if not rows:
        return [], info
    ids = list(rows)
    if version == 0:
        terms = {query[i : i + 2] for i in range(len(query) - 1)}
        score = {k: sum(t in child(r) for t in terms) for k, r in rows.items()}
        order = [k for k in sorted(ids, key=lambda k: -score[k]) if score[k]][:2]
    else:
        fields = {1: ["sparse"], 2: ["dense"]}.get(version, ["dense", "sparse"])
        jobs = {
            pool.submit(
                index.search,
                name,
                ids,
                f,
                query_vector if f == "dense" and query_vector is not None else query,
            ): f
            for f in fields
        }
        deadline = 10 if name.startswith("pb_eval_") else 6
        done, _ = wait(jobs, timeout=deadline)
        for job, f in jobs.items():
            if job in done and job.exception() is None:
                info["routes"][f] = [k for k in job.result() if k in rows]
            else:
                job.cancel()
                info["degraded"].append(f)
        if not info["routes"]:
            raise ConnectionError("检索暂不可用")
        order = index.fuse(info["routes"])
        if version == 3:
            info["rrf"] = index.RRF.copy()
    info["fused"] = order[:]
    chosen = []
    seen = set()
    for k in order:
        row = rows[k]
        key = (row.spec, row.origin)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(k)
        if len(chosen) == 6:
            break
    return chosen, info


def passages(chosen, info, specs):
    with db.engine.connect() as c:
        current = active_rows(c, specs, chosen)
    items = []
    remaining = 3000
    for k in chosen:
        if k not in current:
            continue
        d = current[k]
        expand = (
            d.parent_end - d.parent_start
            <= remaining - (len(chosen) - len(items) - 1) * 300
        )
        remaining -= d.parent_end - d.parent_start if expand else len(child(d))
        items.append(
            {
                "id": "Rkb" + str(k),
                "kb": k,
                "doc": d.doc,
                "expand": expand,
                "spec": d.spec,
                "scene": d.scene,
                "excerpt": "展开查看来源",
                "kind": d.kind,
                "commercial": d.relation in ("获赠体验", "付费合作"),
                "source": "共享知识库",
                "date": d.published_on.isoformat(),
                "origin": "Rkb" + str(k),
                "author": "署名见原文",
            }
        )
    return items, info


def resolve(rows, item):
    r = rows.get(item["kb"])
    if not r or r.doc != item["doc"] or r.spec != item["spec"]:
        return None
    a, b = (
        (r.parent_start, r.parent_end)
        if item["expand"]
        else (r.child_start, r.child_end)
    )
    return {
        "excerpt": r.body[a:b],
        "author": r.byline,
        "title": r.title,
        "relation": r.relation,
        "url": r.source_url,
        "version": r.revision,
        "start": a,
        "end": b,
        "match": [r.child_start, r.child_end],
    }


def evidence_rows(c, items):
    return active_rows(c, {x["spec"] for x in items}, [x["kb"] for x in items])


def valid(c, r):
    items = [x for x in r["evidence"].values() if "kb" in x]
    items.extend(r.get("history_docs", {}).values())
    if not items:
        return True
    rows = evidence_rows(c, items)
    return all(resolve(rows, x) for x in items)


def hydrate(context):
    items = [
        x
        for obs in context["已执行"]
        for x in obs.get("result", [])
        if isinstance(x, dict) and "kb" in x
    ]
    items.extend(x for x in context.get("已有证据", []) if "kb" in x)
    if items:
        with db.engine.connect() as c:
            rows = evidence_rows(c, items)
            for item in items:
                item.update(resolve(rows, item) or {"excerpt": "来源已失效"})
