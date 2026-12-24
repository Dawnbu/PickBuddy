"""Versioned prompts and isolated benchmark suites. No legacy application or user routes."""

import os

from fastapi import Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine

from buddy.admin import agent_configs, auth
from buddy.agent import config
from buddy.core import database as db
from buddy.evaluation import bad_cases
from buddy.evaluation.agent import trials
from buddy.evaluation.rag import routes, runner

from .storage import authorized, connect


def bind():
    # The benchmark subprocess creates its own disposable schema on the Agent DB.
    os.environ["PB_EVAL_PORT"] = os.getenv("PGPORT", "55439")
    os.environ["PG_PASSWORD"] = os.getenv("PB_PG", os.environ["PB_DB"])
    db.engine = create_engine(
        db.engine.url.set(
            port=int(os.environ["PB_EVAL_PORT"]),
            host=os.getenv("PGHOST", "127.0.0.1"),
            password=os.environ["PG_PASSWORD"],
        ),
        pool_pre_ping=True,
    )
    with db.engine.begin() as c:
        config.active(c)
        from psycopg.types.json import Jsonb
        from sqlalchemy import text

        c.execute(
            text("""UPDATE agent_configs SET settings=:cfg WHERE id='initial' AND
            EXISTS (SELECT 1 FROM agent_active WHERE version=1) AND
            settings->'roles'->'Coordinator'->>'model'='unconfigured'"""),
            {"cfg": Jsonb(config.defaults())},
        )


def gateway(x_pb_service: str = Header(""), x_pb_admin: int = Header(0)):
    if not authorized(x_pb_service) or x_pb_admin <= 0:
        raise HTTPException(403)
    return auth.GatewayAdmin(username=str(x_pb_admin), role="owner", sensitive=True)


def mount(app):
    app.dependency_overrides[auth.current] = gateway
    for router in (
        agent_configs.router,
        trials.router,
        routes.router,
        bad_cases.router,
    ):
        app.include_router(router, prefix="/internal/lab")

    @app.exception_handler(db.Missing)
    def missing(request, exc):
        return JSONResponse({"detail": "记录不存在"}, status_code=404)


def execute(kind):
    # Hold a session advisory lock across the child process. A replacement worker
    # must never automatically resend an interrupted billable experiment.
    with connect() as c:
        c.autocommit = True
        if kind == "agent_trials":
            c.execute("SELECT pg_advisory_lock(40431)")
            c.execute("""UPDATE agent_trials SET state='paused',error='请先核对中断时的模型用量',
                plan=plan||'{"interrupted":true}'::jsonb WHERE state IN ('running','pausing')""")
            trials.process()
        elif kind == "rag_runs":
            c.execute("SELECT pg_advisory_lock(40432)")
            c.execute(
                "UPDATE rag_runs SET state='paused',error='请先核对中断时的用量' WHERE state='running'"
            )
            runner.process()
        else:
            raise ValueError("unknown experiment")
