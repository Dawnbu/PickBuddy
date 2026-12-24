"""Read-only run diagnostics. Persist usage, never raw prompts, HTTP bodies or credentials."""

import time
from contextlib import contextmanager
from contextvars import ContextVar
from statistics import median

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from buddy.agent.harness import usage

from .storage import connect

tool_context = ContextVar("tool_context", default=None)


@contextmanager
def auxiliary(rid, role, model, **origin):
    """An actual background/embedding attempt may finish after the online checkpoint."""
    entry = dict(
        role=role, model=model, started=time.time(), status="running", **origin
    )
    with connect() as c:
        row = c.execute(
            """INSERT INTO trace_aux(rid,entry) SELECT %s,%s WHERE
            EXISTS(SELECT 1 FROM trace WHERE rid=%s FOR KEY SHARE)
            OR EXISTS(SELECT 1 FROM agent_checkpoint WHERE rid=%s FOR KEY SHARE)
            RETURNING id""",
            (rid, Jsonb(entry), rid, rid),
        ).fetchone()
    if not row:
        raise PermissionError("研究记录已清理")
    try:
        yield entry
        if entry["status"] == "running":
            entry["status"] = entry.get("code", "completed")
    except BaseException:
        entry["status"] = "failed"
        raise
    finally:
        entry["duration_ms"] = round((time.time() - entry["started"]) * 1000)
        with connect() as c:
            c.execute(
                "UPDATE trace_aux SET entry=%s WHERE id=%s", (Jsonb(entry), row["id"])
            )


def snapshot(run):
    tasks = {
        key: {
            k: task[k]
            for k in (
                "role",
                "parent",
                "batch",
                "state",
                "started",
                "ended",
                "tool_count",
            )
            if k in task
        }
        for key, task in run["tasks"].items()
    }
    return dict(
        trace_version=2,
        revision=run.get("revision"),
        tasks=tasks,
        limits=run["agent"].get("limits"),
        impact=run.get("impact"),
        **usage.details(run),
    )


def bill(calls):
    # Estimated text lengths are useful diagnostics, never actual usage.
    actual = []
    for c in calls:
        if c.get("estimated"):
            c = {
                **c,
                "tokens": None,
                "input_tokens": None,
                "output_tokens": None,
                "cost": None,
            }
        actual.append(c)
    totals = usage.totals(actual)
    for k in (
        "tokens",
        "cost",
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "reasoning_tokens",
    ):
        vals = [c[k] for c in actual if c.get(k) is not None]
        totals["missing_" + k] = len(calls) - len(vals)
        totals["known_" + k] = sum(vals) if vals else None
    return totals


def read_trace(c, rid):
    row = c.execute(
        """SELECT steps,state,metrics,sid,rid,NULL AS live FROM trace WHERE rid=%s
        UNION ALL SELECT snapshot->'trace', snapshot->'run'->>'state',NULL,sid,rid,
        snapshot->'run' FROM agent_checkpoint WHERE rid=%s LIMIT 1""",
        (rid, rid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "暂无执行轨迹")
    current = row.pop("live")
    row["metrics"] = snapshot(current) if current else row["metrics"] or {}
    row["pending"] = bool(
        current
        or c.execute(
            "SELECT 1 FROM memory_turn WHERE rid=%s AND NOT processed", (rid,)
        ).fetchone()
    )
    info = row["metrics"]
    calls = info.get("model_usage", {}).get("calls", [])
    extras = [
        x["entry"]
        for x in c.execute(
            "SELECT entry FROM trace_aux WHERE rid=%s ORDER BY id", (rid,)
        )
    ]
    if not info.get("trace_version"):
        mem = c.execute(
            "SELECT snapshot->'summary_usage' AS summary FROM memory_turn WHERE rid=%s",
            (rid,),
        ).fetchone()
        if mem and mem["summary"]:
            extras.append(dict(role="历史摘要", **mem["summary"]))
    row["pending"] |= any(x.get("status") == "running" for x in extras)
    all_calls = calls + extras
    row.update(
        extras=extras,
        bill=bill(all_calls),
        roles={
            role: bill([x for x in all_calls if x["role"] == role])
            for role in dict.fromkeys(x["role"] for x in all_calls)
        },
    )
    return row


def overview(c, cmd):
    try:
        days = int(cmd.get("days", 7))
        page = int(cmd.get("page", 0))
        ref = str(cmd.get("ref", "")).strip()
        if days not in (0, 1, 7, 30) or not 0 <= page <= 1000000 or len(ref) > 64:
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422, "筛选条件无效") from None
    rows = c.execute(
        """
        WITH runs AS (
          SELECT rid,sid,created,state,metrics->'model_usage'->'calls' AS calls,steps,metrics->>'impact' AS impact FROM trace
          UNION ALL
          SELECT rid,sid,created,snapshot->'run'->>'state',snapshot->'run'->'model_calls',snapshot->'trace',NULL
          FROM agent_checkpoint
        )
        SELECT rid,sid,created,state,calls,impact,
          (SELECT jsonb_agg(entry ORDER BY id) FROM trace_aux a WHERE a.rid=r.rid) extras,
          steps->0->>'at' AS started, steps->-1->>'at' AS ended,
          jsonb_path_query_array(steps,'$[*] ? (exists(@.code))') AS errors,
          jsonb_array_length(jsonb_path_query_array(steps,'$[*] ? (@.kind == "tool_start")')) AS tools,
          jsonb_array_length(steps) AS events
        FROM runs r WHERE (%s=0 OR created>=now()-make_interval(days=>%s))
          AND (%s='' OR rid=%s OR sid=%s) ORDER BY created DESC,rid""",
        (days, days, ref, ref, ref),
    )
    result, calls, states, faults = [], [], {}, {}
    n = 0
    durations = []
    tool_count = 0
    retry_count = 0
    for row in rows:
        own = (row.pop("calls") or []) + (row.pop("extras") or [])
        if cmd.get("tool"):
            row["errors"] = [e for e in row["errors"] if e.get("tool") == cmd["tool"]]
        if cmd.get("errors") and not row["errors"]:
            continue
        if cmd.get("state") and cmd["state"] != row["state"]:
            continue
        if cmd.get("code") and not any(e["code"] == cmd["code"] for e in row["errors"]):
            continue
        if cmd.get("role") and not any(x["role"] == cmd["role"] for x in own):
            continue
        for e in row["errors"]:
            faults[e["code"]] = faults.get(e["code"], 0) + 1
            if e["kind"] == "retry":
                retry_count += 1
                e["recovered"] = bool(e.get("operation_id")) and any(
                    call.get("operation_id") == e["operation_id"]
                    and call.get("attempt", 0) > e.get("attempt", 0)
                    and call.get("status")
                    in {"CALL_TOOL", "FINISH", "DELEGATE", "ASK_USER"}
                    for call in own
                )
        if row["state"] in {"Completed", "Failed"} and row["started"] and row["ended"]:
            row["duration_ms"] = round(
                (float(row["ended"]) - float(row["started"])) * 1000
            )
            durations.append(row["duration_ms"])
        tool_count += row["tools"]
        states[row["state"]] = states.get(row["state"], 0) + 1
        calls.extend(own)
        if page * 25 <= n < (page + 1) * 25:
            result.append(dict(**row, bill=bill(own)))
        n += 1
    return dict(
        rows=result,
        count=n,
        states=states,
        faults=faults,
        bill=bill(calls),
        tools=tool_count,
        retries=retry_count,
        median=median(durations) if durations else None,
        roles={
            role: bill([x for x in calls if x["role"] == role])
            for role in dict.fromkeys(x["role"] for x in calls)
        },
    )
