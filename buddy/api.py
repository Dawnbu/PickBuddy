import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    accounts,
    admin,
    agent_config,
    agent_trials,
    auth,
    bad_cases,
    business,
    community,
    diagnostics,
    history,
    knowledge,
    memory,
    memory_agent,
    operations,
    personal,
    profiles,
    public,
    rag_eval,
    shopping,
)
from . import store as db
from .accounts import Body, User
from .runtime import Runtime

runtime = Runtime(shopping)


@asynccontextmanager
async def lifespan(app):
    for rid in db.active():
        runtime.launch(rid)
    worker = asyncio.create_task(memory_agent.worker(runtime))
    kb_worker = asyncio.create_task(knowledge.worker())
    evaluation_worker = asyncio.create_task(rag_eval.worker())
    trials = asyncio.create_task(agent_trials.worker())
    yield
    tasks = [trials, worker, kb_worker, evaluation_worker, *runtime.running.values()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="PickBuddy", version="0.3.5", lifespan=lifespan)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)


@app.middleware("http")
async def local_only(request: Request, call_next):
    response = await check_request(request, call_next)
    if request.url.path.startswith("/api/admin/") and (
        request.method == "GET"
        or request.url.path.endswith("/rerun")
        or response.status_code >= 400
        or request.url.path in ("/api/admin/login", "/api/admin/logout")
    ):
        await run_in_threadpool(operations.log_access, request, response.status_code)
    return response


async def check_request(request: Request, call_next):
    origin = request.headers.get("origin")
    private = request.url.path.startswith(
        ("/api/", "/sessions", "/runs/", "/chat/", "/profile", "/saved")
    )
    write = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    if (
        private
        and request.url.scheme == "http"
        and (
            not request.client
            or request.client.host not in {"127.0.0.1", "::1", "testclient"}
        )
    ) or (
        private and (origin or write) and origin != str(request.base_url).rstrip("/")
    ):
        return JSONResponse(
            {"detail": "仅允许同源提交"},
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )
    if (
        private
        and write
        and request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        return JSONResponse(
            {"detail": "需要 JSON"},
            status_code=415,
            headers={"Cache-Control": "no-store"},
        )
    response = await call_next(request)
    if private or request.url.path.startswith("/admin"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(req, exc):
    return JSONResponse({"detail": "请求参数无效"}, status_code=422)


@app.exception_handler(db.Missing)
async def missing(req, exc):
    return JSONResponse({"detail": "记录不存在"}, status_code=404)


@app.exception_handler(db.Conflict)
async def conflict(req, exc):
    return JSONResponse(
        {
            "detail": "请求编号重复"
            if exc.args
            else "会话已更新，请核对最新内容后重新提交",
            "code": "idempotency_conflict" if exc.args else "version_conflict",
        },
        status_code=409,
    )


@app.exception_handler(db.NoConsent)
async def forbidden(req, exc):
    return JSONResponse({"detail": "请先同意云端处理"}, status_code=403)


@app.exception_handler(shopping.EmptyEdit)
async def empty(req, exc):
    return JSONResponse({"detail": "需求没有变化"}, status_code=422)


@app.put("/api/me/consent")
async def consent(body: accounts.Consent, uid: User):
    if body.notice_version != db.NOTICE:
        raise HTTPException(409, "请重新查看授权说明")
    cancelled = []
    with db.engine.begin() as c:
        c.execute(
            text("""UPDATE users SET consent_version=:v,
          consented_at=CASE WHEN :yes THEN now() ELSE consented_at END,
          revoked_at=CASE WHEN :yes THEN NULL ELSE now() END WHERE id=:uid"""),
            {"v": db.NOTICE, "uid": uid, "yes": body.accepted},
        )
        if not body.accepted:
            c.execute(
                text(
                    "UPDATE memory_jobs SET status='discarded' WHERE owner_id=:u AND status IN ('pending','running')"
                ),
                {"u": uid},
            )
            cancelled = operations.stop_research(c, uid, "授权已撤回")
        result = accounts.account(c, uid)
    for rid in cancelled:
        runtime.interrupt(rid)
    return result


class Message(Body):
    text: str = Field("", max_length=1500)
    request_id: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=0)
    reply_to: str | None = None
    target: str | None = None
    kind: Literal[
        "message", "reply", "replace", "skip", "edit_needs", "edit", "regenerate"
    ] = "message"
    article: community.Reference | None = None
    ignore_memory: bool | None = None
    selection: int | None = Field(None, ge=0)
    changes: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_kind(self):
        if (self.kind in {"edit", "regenerate"}) != bool(self.target):
            raise ValueError()
        if self.target and (self.article or self.ignore_memory is not None):
            raise ValueError()
        if (self.kind in {"reply", "skip"}) != bool(self.reply_to):
            raise ValueError()
        if self.kind == "edit_needs":
            if not self.changes or self.text:
                raise ValueError()
            shopping.Needs.model_validate(self.changes, strict=True)
            if any(isinstance(x, str) and not x.strip() for x in self.changes.values()):
                raise ValueError()
        elif self.changes or (
            bool(self.text.strip()) == (self.kind in {"skip", "regenerate"})
        ):
            raise ValueError()
        return self


@app.delete("/sessions/{sid}", status_code=204)
async def delete(sid: str, uid: User, body: history.Delete):
    rid = history.delete(sid, uid, body)
    if rid:
        runtime.interrupt(rid)


@app.post("/sessions/{sid}/messages")
async def submit(sid: str, msg: Message, uid: User):
    rid, old, fresh = db.submit(
        sid,
        msg,
        lambda prev: shopping.initial(prev, os.getenv("SCENARIO", "base")),
        uid,
    )
    if old:
        runtime.interrupt(old)
    if fresh:
        runtime.launch(rid)
    return dict(db.run_view(uid, rid), accepted_version=msg.version + 1)


@app.get("/runs/{rid}")
def snapshot(rid: str, uid: User):
    return db.run_view(uid, rid)


class Stop(Body):
    version: int = Field(ge=0)


@app.post("/runs/{rid}/cancel")
async def cancel(rid: str, body: Stop, uid: User):
    db.stop(rid, owner=uid, version=body.version)
    runtime.interrupt(rid)
    return db.run_view(uid, rid)


@app.get("/runs/{rid}/events")
async def subscribe(rid: str, request: Request, uid: User, after: int = 0):
    db.run_view(uid, rid)
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        raise HTTPException(422, "无效事件序号")

    async def stream():
        nonlocal cursor
        previous = None
        checking = False
        while not await request.is_disconnected():
            try:
                if accounts.current(request) != uid:
                    return
                events = db.events(rid, cursor)
                r = db.read(rid)
            except (db.Missing, HTTPException):
                return
            for e in events:
                cursor = e["seq"]
                checking = checking or e["kind"] == "join"
                event = public.stage(e, checking)
                if previous == event["label"] and not event["refresh"]:
                    continue
                previous = event["label"]
                yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
            if (
                not events
                and r["seq"] <= cursor
                and r["state"] in db.TERMINAL | {"WaitingUser"}
            ):
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/runs/{rid}/trace", include_in_schema=False)
def retired_trace(rid: str):
    raise HTTPException(404)


@admin.router.get("/tool-health")
async def tool_health():
    version, policies = await run_in_threadpool(agent_config.live_policies)
    return {
        name: {**gate.health(agent_config.Policy(**policies[name])), "version": version}
        for name, gate in sorted(runtime.gates.items())
    }


@business.router.get("/system")
def system():
    from sqlalchemy.exc import SQLAlchemyError

    try:
        jobs = admin.query("SELECT status,count(*) n FROM memory_jobs GROUP BY status")
        available = True
    except SQLAlchemyError:
        jobs = []
        available = False
    scenario = os.environ.get("SCENARIO", "base")
    return {
        "version": app.version,
        "database": available,
        "scenario": scenario
        if scenario in {"base", "new", "expired", "missing", "outage"}
        else "unknown",
        "model": diagnostics.clean(os.getenv("MODEL_ID")),
        "limits": runtime.limits,
        "roles": {
            **{role: sorted(tools) for role, tools in shopping.permissions.items()},
            memory_agent.ROLE: ["abstract", "overview", "detail"],
        },
        "memory_jobs": {row["status"]: row["n"] for row in jobs},
    }


@operations.router.post("/users/{uid}/status")
async def status(uid: str, body: operations.Status, session: auth.Owner):
    for rid in operations.set_status(uid, body, session):
        runtime.interrupt(rid)
    return {"ok": True}


app.include_router(profiles.router)
app.include_router(agent_config.router)
app.include_router(agent_trials.router)
app.include_router(bad_cases.router)
app.include_router(operations.router)
app.include_router(operations.inbox)
app.include_router(accounts.router)
app.include_router(community.router)
app.include_router(community.staff)
app.include_router(knowledge.router)
app.include_router(rag_eval.router)
app.include_router(history.router)
app.include_router(personal.router)
app.include_router(memory.router)
app.include_router(business.router)
app.include_router(auth.router)
app.include_router(admin.router)


web = Path(__file__).parents[1] / "web" / "dist"
if web.is_dir():

    @app.get("/community", include_in_schema=False)
    @app.get("/saved", include_in_schema=False)
    @app.get("/admin/community", include_in_schema=False)
    @app.get("/admin/knowledge", include_in_schema=False)
    @app.get("/admin/agent-configs", include_in_schema=False)
    @app.get("/admin/evaluations", include_in_schema=False)
    @app.get("/admin/tickets", include_in_schema=False)
    @app.get("/admin/staff", include_in_schema=False)
    @app.get("/admin/audit", include_in_schema=False)
    @app.get("/admin/feedback", include_in_schema=False)
    @app.get("/profile", include_in_schema=False)
    @app.get("/chat/{sid}", include_in_schema=False)
    @app.get("/admin/users", include_in_schema=False)
    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/login", include_in_schema=False)
    @app.get("/admin/sessions", include_in_schema=False)
    @app.get("/admin/decisions", include_in_schema=False)
    @app.get("/admin/products", include_in_schema=False)
    @app.get("/admin/offers", include_in_schema=False)
    @app.get("/admin/reviews", include_in_schema=False)
    @app.get("/admin/sources", include_in_schema=False)
    @app.get("/admin/runtime", include_in_schema=False)
    @app.get("/admin/system", include_in_schema=False)
    @app.get("/admin/errors", include_in_schema=False)
    @app.get("/admin/runs", include_in_schema=False)
    @app.get("/admin/runs/{rid}", include_in_schema=False)
    def admin_page():
        return FileResponse(web / "index.html")

    app.mount("/", StaticFiles(directory=web, html=True), name="web")
