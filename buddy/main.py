import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from buddy.admin import agent_configs, auth, operations
from buddy.admin import catalog as business
from buddy.admin import runs as admin
from buddy.agent import config as agent_config
from buddy.agent.harness import diagnostics
from buddy.chat import history, runs
from buddy.chat import router as chat_router
from buddy.chat import service as chat_service
from buddy.community import posts as community
from buddy.core import database as db
from buddy.evaluation import bad_cases
from buddy.evaluation.agent import trials as agent_trials
from buddy.evaluation.rag import routes as rag_eval
from buddy.evaluation.rag import runner as rag_runner
from buddy.llm import profiles
from buddy.memory import agent as memory_agent
from buddy.memory import long_term as memory
from buddy.rag import knowledge
from buddy.shopping import domain as shopping
from buddy.shopping import requirements
from buddy.shopping.live import router as live_router
from buddy.shopping.live.chat import ChatRuntime
from buddy.shopping.sources import connections
from buddy.user import accounts, personal
from buddy.user.accounts import User


@asynccontextmanager
async def lifespan(app):
    for rid in runs.active():
        app.state.runtime.launch(rid)
    worker = asyncio.create_task(memory_agent.worker(app.state.runtime))
    kb_worker = asyncio.create_task(knowledge.worker())
    evaluation_worker = asyncio.create_task(rag_runner.worker())
    trials = asyncio.create_task(agent_trials.worker())
    yield
    tasks = [
        trials,
        worker,
        kb_worker,
        evaluation_worker,
        *app.state.runtime.running.values(),
    ]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await connections.shutdown()


app = FastAPI(title="PickBuddy", version="0.3.7", lifespan=lifespan)
app.state.runtime = ChatRuntime()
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


@app.exception_handler(chat_service.NoConsent)
async def forbidden(req, exc):
    return JSONResponse({"detail": "请先同意云端处理"}, status_code=403)


@app.exception_handler(requirements.EmptyEdit)
async def empty(req, exc):
    return JSONResponse({"detail": "需求没有变化"}, status_code=422)


@app.get("/api/shopping-mode")
async def shopping_mode(request: Request):
    return {"local_sources": not getattr(request.app.state.runtime, "online", False)}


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
    if not body.accepted:
        live_router.cancel_user(uid)
        await connections.revoke(uid)
    for rid in cancelled:
        app.state.runtime.interrupt(rid)
    return result


@admin.router.get("/tool-health")
async def tool_health():
    version, policies = await run_in_threadpool(agent_config.live_policies)
    return {
        name: {**gate.health(agent_config.Policy(**policies[name])), "version": version}
        for name, gate in sorted(app.state.runtime.gates.items())
    }


@business.router.get("/system")
def system():
    from sqlalchemy.exc import SQLAlchemyError

    try:
        jobs = db.query("SELECT status,count(*) n FROM memory_jobs GROUP BY status")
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
        "limits": app.state.runtime.limits,
        "roles": {
            **{role: sorted(tools) for role, tools in shopping.permissions.items()},
            memory_agent.ROLE: ["abstract", "overview", "detail"],
        },
        "memory_jobs": {row["status"]: row["n"] for row in jobs},
    }


@operations.router.post("/users/{uid}/status")
async def status(uid: str, body: operations.Status, session: auth.Owner):
    for rid in operations.set_status(uid, body, session):
        app.state.runtime.interrupt(rid)
    return {"ok": True}


app.include_router(chat_router.router)
app.include_router(live_router.router)
app.include_router(connections.router)
app.include_router(profiles.router)
app.include_router(agent_configs.router)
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


def serve(argv=None):
    import uvicorn

    parser = argparse.ArgumentParser(description="启动 PickBuddy")
    parser.add_argument(
        "--local-sources",
        action="store_true",
        help="使用本地商品和内容库，默认联网检索",
    )
    parser.add_argument("--port", type=int, default=8027)
    args = parser.parse_args(argv)
    app.state.runtime = ChatRuntime(local_sources=args.local_sources)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    serve()
