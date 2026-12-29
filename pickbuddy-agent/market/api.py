from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from psycopg.types.json import Jsonb

from . import lab, models, preferences, tracing
from .policy import replay
from .providers_env import reload_providers
from .search import recall
from .storage import authorized, connect, event, read_post
from .worker import start


@asynccontextmanager
async def lifespan(app):
    start(True)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


lab.mount(app)


@app.middleware("http")
async def refresh_credentials(request, call_next):
    reload_providers()
    return await call_next(request)


@app.get("/health")
def health():
    with connect() as c:
        return c.execute(
            "SELECT count(*) docs FROM article WHERE state='approved' AND indexed"
        ).fetchone()


@app.post("/internal/{module}")
def manage(module: str, data: dict, x_pb_service: str = Header("")):
    if not authorized(x_pb_service):
        raise HTTPException(403)
    if module not in {"memory", "profiles"} and not data.get("admin"):
        raise HTTPException(403)
    uid = data["uid"]
    cmd = data.get("command") or {}
    action = cmd.get("action")

    def field(name, limit):
        s = str(cmd.get(name, "")).strip()
        if not 0 < len(s) <= limit:
            raise HTTPException(422)
        return s

    if module == "profiles" and action == "test":
        return models.test_connection(uid, cmd)
    with connect() as c:
        run = c.execute
        if module == "memory":
            return preferences.manage(c, uid, cmd)
        if module == "profiles":
            if action == "check":
                models.check(c, uid, cmd.get("model"), cmd.get("confirm"))
                return {"ok": True}
            if action:
                models.update(c, uid, cmd)
            return models.choices(c, uid)
        if module == "knowledge":
            if action == "embed":
                from .passages import enqueue

                enqueue(c, cmd)
            if action == "search":
                return recall(field("query", 200), cmd.get("category", ""))
            if action in ("approve", "reject"):
                if action == "approve" and not read_post(cmd["id"], cmd["version"]):
                    raise HTTPException(409)
                if not run(
                    """UPDATE article SET state=%s,indexed=false WHERE id=%s AND version=%s AND state<>'removed'""",
                    (
                        "approved" if action == "approve" else "rejected",
                        cmd["id"],
                        cmd["version"],
                    ),
                ).rowcount:
                    raise HTTPException(409)
            return run("""SELECT id,version,title,category,state,indexed,
                (SELECT count(*) FROM market_passage p WHERE p.article=article.id AND p.version=article.version AND p.indexed) AS chunks,
                (SELECT count(*) FROM market_passage p WHERE p.article=article.id AND p.version=article.version) AS requested
                FROM article
                WHERE state<>'removed' ORDER BY state='pending' DESC,id DESC LIMIT 500""").fetchall()
        if module == "evaluation":
            if action == "evaluate":
                rid = run(
                    "INSERT INTO evaluation(query,expected) VALUES(%s,%s) RETURNING id",
                    (field("query", 300), field("expected", 100)),
                ).fetchone()
                event(c, "job.evaluate", rid)
            return run("SELECT * FROM evaluation ORDER BY id DESC LIMIT 100").fetchall()
        if module == "runs":
            if action == "overview":
                return tracing.overview(c, cmd)
            if action in {"detail", "events"}:
                result = tracing.read_trace(c, field("rid", 32))
                steps = result["steps"]
                result["seq"] = len(steps)
                if action == "events":
                    after, limit = cmd.get("after", 0), cmd.get("limit", 100)
                    if (
                        type(after) is not int
                        or type(limit) is not int
                        or after < 0
                        or not 1 <= limit <= 200
                    ):
                        raise HTTPException(422)
                    batch = steps[after : after + limit]
                    return dict(
                        items=batch,
                        next_after=after + len(batch),
                        has_more=after + limit < len(steps),
                    )
                return result
            if action == "inspect":
                rid = field("rid", 32)
                row = run(
                    """SELECT steps FROM trace WHERE rid=%s
                    UNION ALL SELECT snapshot->'trace' FROM agent_checkpoint WHERE rid=%s
                    LIMIT 1""",
                    (rid, rid),
                ).fetchone()
                return row["steps"] if row else []
            if action == "replay":
                row = run(
                    "SELECT steps FROM trace WHERE rid=%s", (field("rid", 32),)
                ).fetchone()
                if not row:
                    raise HTTPException(404)
                return replay(row["steps"])
            if action == "packet":
                row = run(
                    "SELECT steps FROM trace WHERE rid=%s", (field("rid", 32),)
                ).fetchone()
                if not row:
                    raise HTTPException(404)
                events = [{"seq": i, **e} for i, e in enumerate(row["steps"], 1)]
                return {
                    "format": "pickbuddy.trace.v1",
                    "seq": len(events),
                    "events": events,
                    "usage": tracing.read_trace(c, cmd["rid"])["bill"],
                    "auxiliary": [
                        x["entry"]
                        for x in run(
                            "SELECT entry FROM trace_aux WHERE rid=%s ORDER BY id",
                            (cmd["rid"],),
                        )
                    ],
                }
            return run("""SELECT t.*,m.snapshot->'summary_usage' AS summary_usage FROM trace t
                LEFT JOIN memory_turn m ON m.rid=t.rid ORDER BY t.created DESC LIMIT 100""").fetchall()
        if module == "cases":
            if action == "retry":
                run(
                    "UPDATE inbox SET state='ready',attempt=0,due=now() WHERE eid=%s AND state='dead'",
                    (cmd["eid"],),
                )
                run(
                    "UPDATE outgoing SET attempt=0,due=now() WHERE eid=%s AND NOT sent AND attempt>=6",
                    (cmd["eid"],),
                )
            return run("""SELECT eid,topic,reason,attempt FROM inbox WHERE state='dead'
                UNION ALL SELECT eid,topic,error,attempt FROM outgoing WHERE NOT sent AND attempt>=6""").fetchall()
        if module == "config":
            from buddy.agent.harness.guard import Policy

            from . import discovery, product_sources
            from .research import GATES, active, permissions

            version = active(c)
            if action == "source":
                product_sources.update(c, cmd)
            elif action == "technical":
                if type(cmd.get("enabled")) is not bool:
                    raise HTTPException(422, "请指定专业搜索开关")
                run(
                    """INSERT INTO tool_source(id,enabled,max_results) VALUES('web.technical',%s,4)
                    ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled""",
                    (cmd["enabled"],),
                )
            elif action:
                if (
                    action != "budget"
                    or cmd.get("tools") not in (5, 6, 7, 8)
                    or version["id"] != 1
                ):
                    raise HTTPException(409, "请通过角色配置发布新预算")
                run(
                    "INSERT INTO settings VALUES(0,%s) ON CONFLICT(uid) DO UPDATE SET options=excluded.options",
                    (Jsonb({"tools": cmd["tools"]}),),
                )
                version = active(c)
            cfg = version["config"]
            return dict(
                budget=cfg["limits"],
                engine="Agent Runtime",
                revision=version["id"],
                gates={
                    name: g.health(Policy(**cfg["tool_policies"][name]))
                    for name, g in GATES.items()
                },
                tools={name: sorted(v) for name, v in permissions.items()},
                retrieval="BM25 + Milvus · RRF",
                sources=product_sources.settings(c),
                technical=discovery.web_enabled(c),
                jobs=run(
                    "SELECT channel,state,count(*) FROM inbox GROUP BY channel,state"
                ).fetchall(),
            )
        raise HTTPException(404)
