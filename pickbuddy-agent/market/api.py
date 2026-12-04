from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from psycopg.types.json import Jsonb

from . import preferences
from .policy import models, replay
from .search import recall
from .storage import authorized, connect, event, read_post
from .worker import start


@asynccontextmanager
async def lifespan(app):
    start(True)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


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

    with connect() as c:
        run = c.execute
        if module == "memory":
            return preferences.manage(c, uid, cmd)
        if module == "profiles":
            if action == "save":
                if cmd.get("model", "local-rules") not in models():
                    raise HTTPException(422)
                preferences.clock(c, uid, True)
                preferences.invalidate(c, uid)
                if not isinstance(cmd.get("memory"), bool):
                    raise HTTPException(422)
                run(
                    "INSERT INTO settings VALUES(%s,%s) ON CONFLICT(uid) DO UPDATE SET options=excluded.options",
                    (
                        uid,
                        Jsonb(
                            dict(
                                memory=cmd["memory"],
                                automatic=cmd.get("automatic") is True,
                                model=cmd.get("model", "local-rules"),
                            )
                        ),
                    ),
                )
            return dict(
                models=models(),
                **(
                    run("SELECT options FROM settings WHERE uid=%s", (uid,)).fetchone()
                    or {"options": {"memory": True, "model": "local-rules"}}
                )["options"],
            )
        if module == "knowledge":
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
            return run("""SELECT id,version,title,category,state,indexed FROM article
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
            if action == "replay":
                row = run(
                    "SELECT steps FROM trace WHERE rid=%s", (field("rid", 32),)
                ).fetchone()
                if not row:
                    raise HTTPException(404)
                return replay(row["steps"])
            return run("SELECT * FROM trace ORDER BY created DESC LIMIT 50").fetchall()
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
            from .research import permissions

            if action == "budget":
                if cmd.get("tools") not in (5, 6, 7, 8):
                    raise HTTPException(422)
                run(
                    "INSERT INTO settings VALUES(0,%s) ON CONFLICT(uid) DO UPDATE SET options=excluded.options",
                    (Jsonb({"tools": cmd["tools"]}),),
                )
            policy = run("SELECT options FROM settings WHERE uid=0").fetchone()
            return dict(
                budget=policy["options"] if policy else {"tools": 8},
                engine="站内规则调度",
                tools={name: sorted(v) for name, v in permissions.items()},
                retrieval="BM25 + Milvus · RRF",
                external=False,
                jobs=run(
                    "SELECT channel,state,count(*) FROM inbox GROUP BY channel,state"
                ).fetchall(),
            )
        raise HTTPException(404)
