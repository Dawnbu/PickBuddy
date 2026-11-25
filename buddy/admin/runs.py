"""Read-only local operations console."""

import time
from collections.abc import Callable
from statistics import median
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from buddy.admin import auth
from buddy.agent.harness import diagnostics as diag
from buddy.agent.harness import rerun, usage
from buddy.agent.harness.replay import replay
from buddy.chat import runs as run_store
from buddy.core import database as db

router = APIRouter(prefix=auth.PREFIX, dependencies=[Depends(auth.current)])
Status = Literal[
    "Pending",
    "Running",
    "WaitingChildren",
    "Recovering",
    "WaitingUser",
    "Completed",
    "Failed",
    "Cancelled",
]
Impact = Literal[
    "complete", "partial", "failed", "cancelled", "pending", "recovered", "unknown"
]


def window(
    start: float = Query(0, alias="from", ge=0, allow_inf_nan=False),
    end: float | None = Query(None, alias="to", ge=0, allow_inf_nan=False),
):
    end = end if end is not None else time.time()
    if start >= end:
        raise HTTPException(422, "时间范围无效")
    return {"start": start, "end": end}


def pagination(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    def respond(rows):
        return {
            "items": rows[(page - 1) * page_size : page * page_size],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }

    return respond


# Project only compact metadata for in-process aggregation on the single-user demo.
def runs(period, run_id=None, session_id=None, status=None):
    rows = db.query(
        """
        SELECT id,sid,state,snapshot->'created' AS created,snapshot->'ended' AS ended,
        snapshot->'tasks'->'root'->'ended' AS legacy_end,
        snapshot->>'mode' AS mode,CASE WHEN snapshot->'sources'->'no_in_ear'->>'source'='memory' THEN (snapshot->'needs')-'no_in_ear' ELSE snapshot->'needs' END AS needs,
        CASE WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(snapshot->'model_calls') c WHERE c->>'tokens' IS NULL) THEN NULL ELSE snapshot->'tokens' END AS tokens,snapshot->'tools' AS tools,snapshot->'models' AS models,
        snapshot->'estimated' AS estimated,snapshot->'trace_version' AS trace_version,
        coalesce(snapshot->>'impact', CASE WHEN state='Failed' THEN 'failed'
          WHEN state='Cancelled' THEN 'cancelled' WHEN state!='Completed' THEN 'pending'
          WHEN EXISTS (SELECT 1 FROM jsonb_each(snapshot->'tasks') t WHERE t.value->>'state'='Failed') THEN 'partial'
          ELSE 'complete' END) AS impact,
        EXISTS (SELECT 1 FROM events e JOIN events later ON later.rid=e.rid AND later.seq>e.seq
          AND later.data->>'operation_id'=e.data->>'operation_id'
          WHERE e.rid=r.id AND e.data->>'kind'='retry' AND later.data->>'kind' IN ('decision','tool_result')) AS recovered
        FROM runs r WHERE CAST(snapshot->>'created' AS float8)>=:start
        AND CAST(snapshot->>'created' AS float8)<:end
        AND id=coalesce(:rid,id) AND sid=coalesce(:sid,sid) AND state=coalesce(:status,state)
        ORDER BY CAST(snapshot->>'created' AS float8) DESC,id DESC
    """,
        **period,
        rid=run_id,
        sid=session_id,
        status=status,
    )
    return [dict(diag.summary(row), recovered=row["recovered"]) for row in rows]


def errors(period, code=None, role=None, impact=None, tool=None):
    rows = db.query(
        """
        SELECT e.rid,e.data,r.state,r.snapshot->'tasks'->(e.data->>'task')->>'role' AS role,
          r.snapshot->'tasks'->(e.data->>'task')->>'state' AS task_state,
          EXISTS(SELECT 1 FROM events later WHERE later.rid=e.rid AND later.seq>e.seq
            AND later.data->>'operation_id'=e.data->>'operation_id'
            AND later.data->>'kind' IN ('decision','tool_result')) AS recovered
        FROM events e JOIN runs r ON r.id=e.rid
        WHERE CAST(e.data->>'at' AS float8)>=:start AND CAST(e.data->>'at' AS float8)<:end
          AND (e.data ? 'code' OR e.data->>'kind' IN ('retry','rejected','failure','terminal'))
        ORDER BY CAST(e.data->>'at' AS float8) DESC,e.rid DESC,e.seq DESC
    """,
        **period,
    )
    result = []
    for row in rows:
        e = row["data"]
        error = diag.event_code(e)
        if tool and tool != e.get("tool"):
            continue
        if not error or (code and error != code) or (role and role != row["role"]):
            continue
        outcome = (
            diag.impact(
                row["state"],
                row["recovered"]
                or (
                    row["task_state"] == "Completed"
                    and error not in {"MEMORY_UNAVAILABLE", "RETRIEVAL_DEGRADED"}
                ),
            )
            if error != "UNKNOWN"
            else "unknown"
        )
        if not impact or impact == outcome:
            result.append(
                dict(
                    diag.event_summary(e),
                    rid=row["rid"],
                    role=row["role"],
                    impact=outcome,
                )
            )
    return result


@router.get("/overview")
def overview(period: Annotated[dict, Depends(window)]):
    rows = runs(period)
    durations = [
        r["ended"] - r["created"]
        for r in rows
        if r["ended"] and r["status"] in ("Completed", "Failed")
    ]
    return dict(
        total=len(rows),
        failed=sum(r["status"] == "Failed" for r in rows),
        partial=sum(r["impact"] == "partial" for r in rows),
        cancelled=sum(r["status"] == "Cancelled" for r in rows),
        median=median(durations) if durations else None,
        estimated=any(r["estimated"] for r in rows),
        missing=any(r["tokens"] is None for r in rows),
        **{
            key: sum(r[key] or 0 for r in rows) for key in ("tools", "models", "tokens")
        },
        errors=errors(period)[:10],
    )


@router.get("/runs")
def list_runs(
    period: Annotated[dict, Depends(window)],
    paginate: Annotated[Callable, Depends(pagination)],
    run_id: str | None = None,
    session_id: str | None = None,
    status: Status | None = None,
    impact: Impact | None = None,
):
    rows = runs(period, run_id, session_id, status)
    if impact:
        rows = [
            r
            for r in rows
            if (r["recovered"] if impact == "recovered" else r["impact"] == impact)
        ]
    return paginate(rows)


@router.get("/errors")
def list_errors(
    period: Annotated[dict, Depends(window)],
    paginate: Annotated[Callable, Depends(pagination)],
    code: str | None = None,
    role: Literal["Coordinator", "Product Search", "Review Search", "Memory Agent"]
    | None = None,
    tool: str | None = None,
    impact: Impact | None = None,
):
    if code and code not in diag.CODES:
        raise HTTPException(422, "未知错误类型")
    return dict(paginate(errors(period, code, role, impact, tool)), codes=diag.CODES)


@router.get("/runs/{rid}")
def run_detail(rid: str, session: auth.Admin):
    return detail(rid, include_goals=session["sensitive"])


def detail(rid: str, *, include_goals=False):
    r = run_store.read(rid)
    tasks = {}
    for tid, t in r["tasks"].items():
        tasks[tid] = diag.pick(t, "role state parent batch started ended")
        if include_goals and tid != "root" and "memory_epoch" not in r:
            goal = t["goal"].replace(r["input"], "用户选购需求")
            tasks[tid]["goal"] = diag.clean(goal)[:130]
    sources = {e.get("source_run") for e in r["evidence"].values()}
    calls = {}
    if sources:
        for row in db.query(
            """
            SELECT rid,seq,data->>'call' AS call,data->'ids' AS ids FROM events JOIN runs ON runs.id=events.rid
            WHERE runs.sid=:sid AND events.rid=ANY(:ids) AND data->>'kind'='tool_result'
        """,
            sid=r["sid"],
            ids=list(sources),
        ):
            for key in row["ids"]:
                calls[row["rid"], row["call"], key] = row["seq"]
    evidence = []
    for key, e in r["evidence"].items():
        source = e.get("source_run")
        seq = calls.get((source, e.get("call_id"), key))
        evidence.append(
            {
                "id": key,
                "rid": source if seq else None,
                "seq": seq,
                "cited": key in (r["result"] or {}).get("refs", []),
            }
        )
    data = dict(r, legacy_end=tasks["root"].get("ended"))
    meta = runs({"start": 0, "end": float("inf")}, rid)[0]
    data["impact"] = meta["impact"]
    data["tokens"] = meta["tokens"]
    return dict(
        diag.summary(data),
        recovered=meta["recovered"],
        tasks=tasks,
        seq=r["seq"],
        trace_version=r.get("trace_version"),
        rerun_blocked=rerun.unavailable(r),
        agent_version=r.get("agent_version"),
        limits={
            k: v
            for k, v in r.get("agent", {}).get("limits", {}).items()
            if k != "tokens"
        },
        **usage.details(r, show_models=include_goals),
        role_models={}
        if r.get("profile") or not include_goals
        else {
            name: diag.clean(item["model"])
            for name, item in r.get("agent", {}).get("roles", {}).items()
        },
        model=diag.clean(r.get("model")),
        evidence=evidence,
        stop_reason=r.get("stop_reason"),
    )


@router.get("/runs/{rid}/events")
def events(
    rid: str, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)
):
    with db.engine.connect() as c:
        db.row(c, "SELECT id FROM runs WHERE id=:rid", rid=rid)
        items = [
            diag.event_summary(e)
            for e in c.execute(
                text(
                    "SELECT data FROM events WHERE rid=:rid AND seq>:after ORDER BY seq LIMIT :size"
                ),
                {"rid": rid, "after": after, "size": limit + 1},
            ).scalars()
        ]
    return {
        "items": items[:limit],
        "next_after": items[:limit][-1]["seq"] if items else after,
        "has_more": len(items) > limit,
    }


@router.get("/runs/{rid}/content", dependencies=[Depends(auth.sensitive)])
def content(
    rid: str, section: Literal["conversation", "tool", "error"], seq: int | None = None
):
    if section != "conversation" and seq is None:
        raise HTTPException(422, "请选择事件")
    r = run_store.read(rid)
    return diag.expanded(
        r, run_store.events(rid)[: r["seq"]] if seq else [], section, seq
    )


@router.post("/runs/{rid}/rerun")
def rerun_run(rid: str, body: rerun.Request, session: auth.Admin):
    return rerun.compare(rid, body, session)


@router.get("/runs/{rid}/replay", dependencies=[Depends(auth.sensitive)])
def replay_run(rid: str):

    r = run_store.read(rid)
    if r["state"] not in db.TERMINAL:
        raise HTTPException(409, "研究结束后才能导出完整诊断包")
    packet = {
        "format": "pickbuddy.trace.v1",
        "rid": r["id"],
        "seq": r["seq"],
        "status": r["state"],
        "agent_version": r.get("agent_version"),
        "trace_version": r.get("trace_version"),
        "limits": r.get("agent", {}).get("limits"),
        "tasks": {
            tid: diag.pick(t, "role state parent batch")
            for tid, t in r["tasks"].items()
        },
        "events": [diag.event_summary(e) for e in run_store.events(rid)[: r["seq"]]],
    }
    try:
        packet["checks"] = replay(packet)
    except ValueError as exc:
        raise HTTPException(409, "事件记录不完整，无法导出") from exc
    return packet
