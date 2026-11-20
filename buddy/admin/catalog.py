"""Read-only projections of business data for the authenticated console."""

from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Depends, HTTPException, Query

from buddy.admin import auth
from buddy.admin import runs as admin
from buddy.agent.harness import diagnostics as diag
from buddy.chat import runs
from buddy.core import database as db
from buddy.shopping import catalog as local_catalog
from buddy.shopping import tools as shopping_tools

router = APIRouter(prefix=auth.PREFIX, dependencies=[Depends(auth.current)])
Paginate = Annotated[Callable, Depends(admin.pagination)]
Kind = Literal["products", "offers", "reviews"]
CST = timezone(timedelta(hours=8))


def session_rows(sid=None):
    return [
        dict(row)
        for row in db.query(
            """
        SELECT s.id,s.owner_id,s.version,s.current_run,COALESCE(r.state,'Empty') AS status,
          (SELECT count(*) FROM receipts WHERE sid=s.id) AS submissions,
          (SELECT count(*) FROM runs WHERE sid=s.id) AS runs,
          (SELECT count(*) FROM runs WHERE sid=s.id AND state='Completed'
            AND snapshot->'result'->>'text' IS NOT NULL) AS decisions,
          cast(r.snapshot->>'created' as float8) AS latest
        FROM sessions s LEFT JOIN runs r ON s.current_run=r.id
        WHERE s.id=coalesce(:sid,s.id) ORDER BY latest DESC NULLS LAST,s.id
    """,
            sid=sid,
        )
    ]


def studies(sid=None, rid=None, completed=False):
    # Only the evidence-to-spec map is needed to compute reverse links.
    return db.query(
        """
        SELECT id AS rid,sid AS session_id,state AS status,snapshot->'created' AS created,
          snapshot->'version' AS version,snapshot->'mode' AS mode,
          CASE WHEN snapshot->'sources'->'no_in_ear'->>'source'='memory' THEN (snapshot->'needs')-'no_in_ear' ELSE snapshot->'needs' END AS needs,snapshot->'result'->'refs' AS refs,
          snapshot->'result'->'recommend' AS recommend,
          (SELECT jsonb_object_agg(key,value->>'spec')
           FROM jsonb_each(snapshot->'evidence')) AS specs
        FROM runs WHERE id=coalesce(:rid,id) AND sid=coalesce(:sid,sid)
          AND (NOT :completed OR (state='Completed' AND snapshot->'result'->>'text' IS NOT NULL))
        ORDER BY cast(snapshot->>'created' AS float8) DESC,id DESC
    """,
        sid=sid,
        rid=rid,
        completed=completed,
    )


def study(row):
    return {
        **diag.pick(row, "rid session_id status version created"),
        "summary": diag.title(row),
        "recommend": row["recommend"] or [],
        "references": len(row["refs"] or []),
        "records": len(row["specs"] or {}),
    }


def accounts(uid=None, q=""):
    rows = db.query(
        """SELECT u.id,u.username_norm,u.enabled,u.status_version,extract(epoch from u.created_at)::float AS created,
        count(s.id) AS sessions,extract(epoch from max(s.last_message_at))::float AS latest
        FROM users u LEFT JOIN sessions s ON s.owner_id=u.id AND s.version>0
        WHERE u.id=coalesce(:uid,u.id) AND (:q='' OR u.id=:q OR u.username_norm=:q)
        GROUP BY u.id ORDER BY u.created_at DESC""",
        uid=uid,
        q=q.strip().lower(),
    )
    return [
        {
            "id": r["id"],
            "enabled": r.enabled,
            "status_version": r.status_version,
            "login": r["username_norm"][:2] + "***",
            "created": r["created"],
            "sessions": r["sessions"],
            "latest": r["latest"],
        }
        for r in rows
    ]


@router.get("/users")
def users(paginate: Paginate, q: str = Query("", max_length=64)):
    return paginate(accounts(q=q))


@router.get("/users/{uid}")
def user(uid: str, paginate: Paginate):
    matches = accounts(uid)
    if not matches:
        raise db.Missing()
    return {
        **paginate(
            [s for s in session_rows() if s["owner_id"] == uid and s["version"]]
        ),
        "user": matches[0],
    }


@router.get("/sessions")
def sessions(
    paginate: Paginate,
    q: str = Query("", max_length=64),
    status: str = "",
    user_id: str = "",
    ownership: Literal["account", "legacy", ""] = "",
):
    if status and status not in {*get_args(admin.Status), "Empty"}:
        raise HTTPException(422, "无效状态")
    return paginate(
        [
            s
            for s in session_rows()
            if (not user_id or s["owner_id"] == user_id)
            and (not ownership or bool(s["owner_id"]) == (ownership == "account"))
            and q.strip().lower() in s["id"]
            and (not status or s["status"] == status)
        ]
    )


@router.get("/sessions/{sid}")
def session(sid: str, paginate: Paginate):
    rows = session_rows(sid)
    if not rows:
        raise db.Missing()
    revisions = db.query(
        """SELECT version,rid,input_delta->>'kind' AS kind,
       ARRAY(SELECT jsonb_object_keys(input_delta->'changes')) AS fields FROM need_revisions
       WHERE sid=:sid ORDER BY version DESC""",
        sid=sid,
    )
    return {
        **paginate([study(r) for r in studies(sid=sid)]),
        "session": rows[0],
        "revisions": revisions,
    }


@router.get("/decisions")
def decisions(
    paginate: Paginate,
    q: str = Query("", max_length=64),
    spec: str = "",
    evidence: str = "",
    outcome: Literal["recommended", "none"] | None = None,
):
    rows = []
    for r in studies(completed=True):
        if (
            q.strip().lower() not in r["rid"]
            and q.strip().lower() not in r["session_id"]
        ):
            continue
        if spec and spec not in (r["specs"] or {}).values():
            continue
        if evidence and evidence not in (r["refs"] or []):
            continue
        if outcome and bool(r["recommend"]) != (outcome == "recommended"):
            continue
        rows.append(study(r))
    return {**paginate(rows), "products": product_names()}


@router.get("/decisions/{rid}")
def decision(rid: str, session: auth.Admin):
    rows = studies(rid=rid, completed=True)
    if not rows:
        raise db.Missing()
    r = runs.read(rid)
    refs = r["result"]["refs"]
    records = []
    for key, e in r["evidence"].items():
        item = diag.pick(
            e,
            "spec name in_ear category attrs member_only platform title seller price ship total member_discount applied_discount day valid_until over scene source kind date commercial origin",
        )
        records.append(
            {
                **diag.clean(item),
                "id": key,
                "cited": key in refs,
                "reused": e.get("source_run", rid) != rid,
            }
        )
    return {
        **study(rows[0]),
        "needs": diag.clean(
            diag.pick(
                {
                    k: v
                    for k, v in r["needs"].items()
                    if r["sources"].get(k, {}).get("source") != "memory"
                },
                "budget member no_in_ear scene"
                if session["sensitive"]
                else "budget member no_in_ear",
            )
        ),
        "scenario": r.get("scenario"),
        "batch": r.get("catalog", {}).get("batch"),
        "difference": r["result"].get("difference"),
        "evidence": records,
        "sources": admin.detail(rid)["evidence"],
    }


def directory():
    data = local_catalog.read()
    return data if data["products"] else shopping_tools.catalog


def product_names(data=None):
    return {p["spec"]: diag.clean(p["name"]) for p in (data or directory())["products"]}


def catalog_rows(kind, data):
    if kind == "sources":
        rows = []
        for group, field in (("offers", "platform"), ("reviews", "source")):
            counts = Counter(e[field] for e in data[group])
            for source, count in counts.items():
                specs = {e["spec"] for e in data[group] if e[field] == source}
                rows.append(
                    {
                        "group": group,
                        "source": diag.clean(source),
                        "count": count,
                        "specs": sorted(specs),
                    }
                )
        return rows
    categories = {p["spec"]: p.get("category", "耳机") for p in data["products"]}
    batches = {p["spec"]: p.get("batch") for p in data["products"]}
    fields = {
        "products": "spec name in_ear attrs tier source_url locator checked_on",
        "offers": "active member_only id spec platform seller title price ship member_discount stock valid_until",
        "reviews": "id spec scene excerpt kind origin source author date commercial",
    }
    rows = []
    for e in data[kind]:
        row = diag.clean(diag.pick(e, fields[kind]))
        if data is not shopping_tools.catalog:
            row.update(category=categories[e["spec"]], batch=batches[e["spec"]])
        if kind == "products":
            row["id"] = row["spec"]
            for group in ("offers", "reviews"):
                row[group] = sum(x["spec"] == row["spec"] for x in data[group])
        rows.append(row)
    return rows


def usage(kind, key, history):
    for run in history:
        specs = run["specs"] or {}
        keys = (
            {k for k, s in specs.items() if s == key}
            if kind == "products"
            else {key}.intersection(specs)
        )
        if keys:
            yield {
                **study(run),
                "cited": bool(keys.intersection(run["refs"] or [])),
                "recommended": kind == "products" and key in (run["recommend"] or []),
            }


@router.get("/catalog/{kind}")
def catalog(
    kind: Literal["products", "offers", "reviews", "sources"],
    paginate: Paginate,
    q: str = Query("", max_length=120),
    spec: str = "",
    source: str = "",
    category: str = "",
    flag: Literal[
        "stock", "unavailable", "commercial", "repost", "in_ear", "open", "discount"
    ]
    | None = None,
):
    data = directory()
    names = product_names(data)
    rows = catalog_rows(kind, data)
    history = studies() if kind != "sources" else []
    items = []
    for row in rows:
        if (
            category
            and row.get("category") != category
            or spec
            and row.get("spec") != spec
            or source
            and row.get("source", row.get("platform")) != source
        ):
            continue
        if (
            q.strip().casefold()
            not in (
                " ".join(map(str, row.values())) + " " + names.get(row.get("spec"), "")
            ).casefold()
        ):
            continue
        if (
            flag
            and not {
                "stock": row.get("stock"),
                "unavailable": row.get("stock") is False,
                "commercial": row.get("commercial"),
                "repost": row.get("kind") == "转载",
                "in_ear": row.get("in_ear"),
                "open": row.get("in_ear") is False,
                "discount": row.get("member_discount") or row.get("member_only"),
            }[flag]
        ):
            continue
        if kind != "sources":
            matches = list(usage(kind, row["id"], history))
            row.update(retrieved=len(matches), cited=sum(m["cited"] for m in matches))
        items.append(row)
    return {
        **paginate(items),
        "products": names,
        "sources": sorted(
            {
                r.get("source") or r.get("platform")
                for r in rows
                if r.get("source") or r.get("platform")
            }
        ),
    }


@router.get("/catalog/{kind}/{key}")
def catalog_item(
    kind: Kind,
    key: str,
    paginate: Paginate,
    relation: Literal["cited", "recommended"] | None = None,
):
    batch = key.removeprefix("O").removeprefix("R").split("-")[0]
    data = (
        local_catalog.read(
            {"batch": batch, "category": "", "as_of": local_catalog.AS_OF}
        )
        if batch in (local_catalog.BATCH, local_catalog.REAL)
        else shopping_tools.catalog
    )
    record = next((r for r in catalog_rows(kind, data) if r["id"] == key), None)
    if not record:
        raise db.Missing()
    matches = list(usage(kind, key, studies()))
    related = [
        r["id"]
        for r in catalog_rows("reviews", data)
        if r["origin"] == record.get("origin") and r["id"] != key
    ]
    return {
        **paginate([m for m in matches if not relation or m[relation]]),
        "record": record,
        "products": product_names(data),
        "related": related,
        "retrieved": len(matches),
        "cited": sum(m["cited"] for m in matches),
        "recommended": sum(m["recommended"] for m in matches),
    }


@router.get("/dashboard")
def dashboard():
    data = directory()
    today = datetime.now(CST).date()
    dates = [today - timedelta(days=i) for i in reversed(range(7))]
    rows = [s for s in session_rows() if not s["owner_id"] or s["version"]]
    daily = Counter(
        datetime.fromtimestamp(row["created"], CST).date()
        for row in db.query(
            "SELECT cast(snapshot->>'created' AS float8) AS created FROM runs WHERE cast(snapshot->>'created' AS float8)>=:since",
            since=datetime.combine(dates[0], datetime.min.time(), CST).timestamp(),
        )
    )
    return {
        "sessions": len(rows),
        "users": db.query("SELECT count(*) AS total FROM users")[0]["total"],
        "account_sessions": sum(bool(r["owner_id"]) for r in rows),
        "legacy_sessions": sum(not r["owner_id"] for r in rows),
        "completed": db.query(
            "SELECT count(*) AS total FROM runs WHERE state='Completed'"
        )[0]["total"],
        "decisions": sum(r["decisions"] for r in rows),
        "runs": sum(r["runs"] for r in rows),
        **{k: len(data[k]) for k in ("products", "offers", "reviews")},
        "daily": [{"day": d.isoformat(), "count": daily[d]} for d in dates],
        "recent": rows[:5],
        "errors": admin.errors({"start": 0, "end": float("inf")})[:4],
    }


@router.get("/feedback")
def feedback(
    paginate: Paginate,
    month: str = Query("", pattern=r"^(?:[1-9][0-9]{3}-(?:0[1-9]|1[0-2]))?$"),
    category: Literal[
        "", "helpful", "unhelpful", "price", "review", "spec", "reason"
    ] = "",
    q: str = Query("", max_length=100),
):
    month = month or datetime.now(CST).strftime("%Y-%m")
    # Only count actual replies (including clarifications), never cancelled steps.
    replies = """WITH replies AS (
       SELECT m.id,m.sid,m.rid,m.version,s.owner_id FROM messages m JOIN sessions s ON s.id=m.sid
       WHERE s.owner_id IS NOT NULL AND m.view_json->>'status' IN ('Completed','WaitingUser')
    ) """
    metrics = db.query(
        replies
        + """
        SELECT count(DISTINCT m.sid) AS sessions,count(*) AS replies,
          count(v.message_id) AS rated,count(*) FILTER (WHERE v.helpful) AS helpful,
          (SELECT count(DISTINCT r.sid) FROM decision_revisions d JOIN replies r ON d.message_id=r.id) AS decided,
          (SELECT count(DISTINCT r.owner_id) FROM decision_revisions d JOIN replies r ON d.message_id=r.id
             JOIN ratings t ON t.message_id=d.message_id AND t.helpful
             WHERE to_char(d.created_at AT TIME ZONE 'Asia/Shanghai','YYYY-MM')=:month
             AND (d.outcome!='defer' OR length(btrim(d.reason))>0)) AS monthly_users
        FROM replies m LEFT JOIN ratings v ON v.message_id=m.id""",
        month=month,
    )[0]
    outcomes = db.query(
        replies
        + """SELECT DISTINCT ON (m.sid) d.outcome FROM decision_revisions d
        JOIN replies m ON m.id=d.message_id ORDER BY m.sid,d.revision DESC"""
    )
    entries = db.query(
        replies
        + """
        SELECT m.owner_id,m.sid,m.rid,m.id AS message_id,m.version,f.category,f.id,f.created_at
        FROM replies m JOIN (
          SELECT id,message_id,category,created_at FROM corrections UNION ALL
          SELECT message_id,message_id,CASE WHEN helpful THEN 'helpful' ELSE 'unhelpful' END,created_at FROM ratings
        ) f ON f.message_id=m.id ORDER BY f.created_at DESC,f.id DESC"""
    )
    rows = [
        r
        for r in entries
        if (not category or r.category == category)
        and (not q or q in r.rid or q in r.owner_id or q in r.sid or q in r.id)
    ]
    rates = {}
    for name, num, den in (
        ("decision_rate", "decided", "sessions"),
        ("coverage", "rated", "replies"),
        ("helpful_rate", "helpful", "rated"),
    ):
        rates[name] = (
            round(metrics[num] * 100 / metrics[den], 1) if metrics[den] else None
        )
    return {
        **paginate(rows),
        "month": month,
        "metrics": {**metrics, **rates},
        "outcomes": Counter(r.outcome for r in outcomes),
        "corrections": Counter(
            r.category for r in entries if r.category not in {"helpful", "unhelpful"}
        ),
    }


@router.get("/feedback/{fid}", dependencies=[Depends(auth.sensitive)])
def feedback_detail(fid: str):
    rows = db.query(
        """SELECT m.id AS message_id,m.rid,m.version,m.sid,CASE WHEN
        EXISTS (SELECT 1 FROM runs r WHERE r.id=m.rid AND r.snapshot ? 'memory_epoch')
        THEN '涉及个人记忆，正文不可见' ELSE m.body END AS body,m.view_json AS view,
      f.category,f.target,f.detail,f.evidence_key AS evidence_id FROM messages m JOIN sessions s ON s.id=m.sid
      JOIN (SELECT id,message_id,category,target,detail,evidence_key FROM corrections UNION ALL
        SELECT message_id,message_id,CASE WHEN helpful THEN 'helpful' ELSE 'unhelpful' END,'','','' FROM ratings
      ) f ON f.message_id=m.id WHERE s.owner_id IS NOT NULL AND f.id=:id""",
        id=fid,
    )
    if not rows:
        raise db.Missing()
    row = rows[0]
    view = row.view
    if row.category == "spec":
        item = next((x for x in view["cards"] if x["spec"] == row.target), None)
    else:
        item = view["evidence"].get(row.target)
    source = (
        next(
            (
                e
                for e in admin.detail(row.rid)["evidence"]
                if e["id"] == row.evidence_id
            ),
            None,
        )
        if row.evidence_id
        else None
    )
    return diag.clean(
        {
            "source": source,
            **diag.pick(
                row,
                "message_id rid version sid body category target detail evidence_id",
            ),
            "completed": view["status"] == "Completed",
            "evidence": item,
            "refs": [
                view["evidence"][i]
                for i in (view.get("result") or {}).get("refs", [])
                if i in view["evidence"]
            ],
        }
    )
