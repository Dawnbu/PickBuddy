"""Version-bound consent and publication. Only live child ids can enter searches."""

import asyncio
import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, HttpUrl
from sqlalchemy import text

from . import auth, diagnostics, operations
from . import rag_index as index
from . import store as db
from .accounts import Body, User

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)
pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag")


class Submission(Body):
    request_id: str = Field(pattern=r"^[\w-]{1,64}$")
    spec: str = Field(max_length=80)
    scene: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=8000)
    title: str = Field(min_length=1, max_length=100)
    consent: bool


class Grant(Submission):
    post: str = ""
    revision: int = Field(1, ge=1)


class Import(Submission):
    kind: Literal["测评", "选购指南"] = "测评"
    url: HttpUrl
    byline: str = Field(min_length=1, max_length=80)
    relation: str = Field(min_length=1, max_length=80)
    published_on: str
    revision: int = Field(1, ge=1)
    rights: str = Field(min_length=3, max_length=250)


class Transition(Body):
    version: int
    action: Literal["approve", "return", "publish", "rollback", "withdraw", "retry"]
    reason: str = Field(min_length=1, max_length=250)


class Query(Body):
    query: str = Field(min_length=1, max_length=150)
    specs: list[str] = Field(min_length=1, max_length=4)


def check(value, reason="内容或版本已变更，请刷新", status=409):
    if not value:
        raise HTTPException(status, reason)


def catalog(c):
    return (
        c.execute(
            text("""SELECT p.id,p.brand||' '||p.model AS name,p.category
      FROM demo_products p WHERE p.batch='real01' ORDER BY p.category,p.model""")
        )
        .mappings()
        .all()
    )


@router.get("/knowledge/grants")
def mine(uid: User):
    with db.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT id,title,state,reason,version,origin FROM kb_docs
            WHERE owner_id=:uid ORDER BY consent_at DESC"""),
                {"uid": uid},
            )
            .mappings()
            .all()
        )
        return {"items": rows, "products": catalog(c)}


def register(c, cmd, actor, uid=None):
    check(cmd.consent, "请单独确认允许展示、云端检索和选购处理", 422)
    check(cmd.spec in {p.id for p in catalog(c)}, "请选择真实目录中的型号", 422)
    for v in [cmd.title, cmd.body, cmd.scene]:
        check(v.strip() and diagnostics.clean(v) == v, "请删除个人信息或空白内容", 422)
    values = cmd.model_dump(mode="json")
    values["risk"] = False  # Keep the existing schema and submission fingerprints.
    if values.get("kind") == "测评":
        del values["kind"]  # Preserve fingerprints for existing imports.
    fingerprint = hashlib.sha256(
        json.dumps(
            {k: v for k, v in values.items() if k != "request_id"}, sort_keys=True
        ).encode()
    ).hexdigest()
    values.update(
        id=db.uid(),
        actor=actor,
        uid=uid,
        fingerprint=fingerprint,
        kind="反馈",
        rights="作者同意本版本展示、云端检索与选购处理",
        origin=cmd.request_id,
        byline="匿名用户",
        relation="未披露",
        published_on=date.today(),
        url="",
    )
    if isinstance(cmd, Import):
        try:
            published = date.fromisoformat(cmd.published_on)
        except ValueError:
            raise HTTPException(422, "日期无效") from None
        check(
            cmd.url.scheme == "https" and not cmd.url.username and not cmd.url.password,
            "请提供 HTTPS 出处",
            422,
        )
        values.update(
            origin=str(cmd.url).split("#")[0].split("?")[0],
            url=str(cmd.url),
            kind=cmd.kind,
            rights=cmd.rights,
            byline=cmd.byline,
            published_on=published,
            relation=cmd.relation,
        )
    elif cmd.post:
        post = db.row(
            c,
            """SELECT content,author,published_at FROM community_entries
        WHERE id=:id AND version=:v AND owner_id=:uid AND status='published' AND parent_id IS NULL FOR UPDATE""",
            id=cmd.post,
            v=cmd.revision,
            uid=uid,
        )
        check(cmd.body == post.content["body"] and cmd.title == post.content["title"])
        values.update(
            origin=cmd.post,
            kind="社区",
            byline=post.author,
            relation=post.content["relation"],
            published_on=post.published_at.date(),
        )
    else:
        check(cmd.revision == 1)
    added = c.scalar(
        text("""INSERT INTO kb_docs(id,owner_id,submitted_by,origin,revision,kind,title,body,byline,relation,published_on,
          source_url,spec,scene,risk,fingerprint,rights)
          VALUES(:id,:uid,:actor,:origin,:revision,:kind,:title,:body,:byline,:relation,:published_on,:url,:spec,:scene,:risk,:fingerprint,:rights)
          ON CONFLICT DO NOTHING RETURNING id"""),
        values,
    )
    if not added:
        prior = db.row(
            c,
            """SELECT id,fingerprint FROM kb_docs WHERE (submitted_by=:actor OR owner_id IS NULL)
            AND kind=:kind AND origin=:origin AND revision=:revision AND spec=:spec""",
            **values,
        )
        check(prior.fingerprint == fingerprint)
        return {"id": prior.id}
    c.execute(
        text("""INSERT INTO kb_chunks(doc,parent_start,parent_end,child_start,child_end)
        VALUES(:doc,:parent_start,:parent_end,:child_start,:child_end)"""),
        [dict(s, doc=added) for s in index.split(cmd.body)],
    )
    if not uid:
        operations.audit(c, actor, "kb_import", added, reason=cmd.rights)
    return {"id": added}


@router.post("/knowledge/grants")
def grant(cmd: Grant, uid: User):
    with db.engine.begin() as c:
        return register(c, cmd, "user/" + uid, uid)


@router.post("/admin/knowledge/imports")
def ingest(cmd: Import, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    with db.engine.begin() as c:
        return register(c, cmd, session["username"])


def enqueue(c, key, action):
    c.execute(
        text("""INSERT INTO kb_jobs(doc,action,status) VALUES(:key,:action,'queued')
      ON CONFLICT(doc) DO UPDATE SET status='queued',action=excluded.action,attempt=0,error='',lease=NULL,updated_at=now()"""),
        {"key": key, "action": action},
    )


def revoke(c, key):
    updated = c.scalar(
        text("""UPDATE kb_docs SET revoked_at=now(),state='withdrawn',version=version+1,
        body='',title='已撤回',scene='',byline='',source_url='' WHERE id=:key AND revoked_at IS NULL RETURNING id"""),
        {"key": key},
    )
    if updated:
        enqueue(c, key, "purge")


def invalidate_post(c, post):
    for key in c.scalars(
        text(
            "SELECT id FROM kb_docs WHERE kind='社区' AND origin=:post AND revoked_at IS NULL FOR UPDATE"
        ),
        {"post": post},
    ).all():
        revoke(c, key)


@router.post("/knowledge/grants/{key}/revoke")
def withdraw(key: str, uid: User):
    with db.engine.begin() as c:
        db.row(
            c,
            "SELECT id FROM kb_docs WHERE id=:key AND owner_id=:uid FOR UPDATE",
            key=key,
            uid=uid,
        )
        revoke(c, key)
    return {"state": "withdrawn"}


@router.get("/admin/knowledge/documents")
def documents(session: auth.Admin):
    with db.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT d.id,d.state,d.kind,d.spec,d.version,d.consent_at,
         CASE WHEN :detail THEN d.title END AS title,CASE WHEN :detail THEN d.scene END AS scene,
         CASE WHEN :detail THEN d.reason END AS reason,j.status AS job,j.attempt,j.error,
         (SELECT count(*) FROM kb_chunks k WHERE k.doc=d.id) AS chunks FROM kb_docs d LEFT JOIN kb_jobs j ON j.doc=d.id
         ORDER BY d.consent_at DESC"""),
                {"detail": session["sensitive"] and session["role"] != "viewer"},
            )
            .mappings()
            .all()
        )
        return {
            "items": rows,
            "products": catalog(c),
        }


@router.get("/admin/knowledge/documents/{key}")
def detail(key: str, session: auth.Admin):
    auth.require(session, sensitive=True)
    check(session["role"] != "viewer", "仅可查看概览", 403)
    with db.engine.connect() as c:
        doc = db.row(
            c,
            """SELECT title,body,byline,relation,published_on,revision,source_url,reason,reviewer,rights,submitted_by FROM kb_docs
            WHERE id=:key AND revoked_at IS NULL""",
            key=key,
        )
        return dict(
            doc,
            chunks=c.execute(
                text("SELECT * FROM kb_chunks WHERE doc=:key ORDER BY id"), {"key": key}
            )
            .mappings()
            .all(),
        )


@router.post("/admin/knowledge/documents/{key}")
def transition(key: str, cmd: Transition, session: auth.Admin):
    action = cmd.action
    role = {"publish": "publisher", "rollback": "publisher", "retry": "operator"}.get(
        action, "reviewer"
    )
    auth.require(session, role, sensitive=True)
    actor = session["username"]
    with db.engine.begin() as c:
        d = db.row(c, "SELECT * FROM kb_docs WHERE id=:key FOR UPDATE", key=key)
        check(d.version == cmd.version and cmd.reason.strip())
        if action == "withdraw":
            revoke(c, key)
        elif action == "retry":
            j = db.row(
                c, "SELECT * FROM kb_jobs WHERE doc=:key AND status='failed'", key=key
            )
            enqueue(c, key, j.action)
        else:
            review = action not in ("publish", "rollback")
            expected = {"publish": "approved", "rollback": "archived"}.get(
                action, "pending"
            )
            check(d.state == expected and not d.revoked_at)
            if action == "rollback":
                check(d.kind in ("测评", "选购指南") and d.reviewer and d.source_url)
            check(not review or d.submitted_by != actor, "不能复核本人导入的资料", 403)
            state = {
                "approve": "approved",
                "return": "returned",
                "publish": "building",
                "rollback": "building",
            }[action]
            c.execute(
                text("""UPDATE kb_docs SET state=:state,version=version+1,reason=:reason,
             reviewer=coalesce(reviewer,:actor) WHERE id=:id"""),
                {"id": key, "state": state, "reason": cmd.reason, "actor": actor},
            )
            if not review:
                enqueue(c, key, "rollback" if action == "rollback" else "index")
        operations.audit(c, actor, "kb_" + action, key, reason=cmd.reason)
    return {"ok": True}


def collection(c):
    return c.scalar(text("SELECT collection FROM kb_index"))


def process():
    with db.engine.begin() as c:
        job = (
            c.execute(
                text("""UPDATE kb_jobs SET status='running',lease=:lease,lease_until=now()+interval '5 minutes',
          updated_at=now(),attempt=attempt+1 WHERE doc=(SELECT doc FROM kb_jobs WHERE status='queued'
          OR (status='running' AND lease_until<now()) ORDER BY updated_at FOR UPDATE SKIP LOCKED LIMIT 1)
          RETURNING *"""),
                {"lease": db.uid()},
            )
            .mappings()
            .first()
        )
        if not job:
            return False
        name = collection(c)
        ids = c.scalars(
            text("SELECT id FROM kb_chunks WHERE doc=:doc ORDER BY id"),
            {"doc": job.doc},
        ).all()
    error = ""
    try:
        if job.action == "purge":
            if ids and index.client().has_collection(name, timeout=4):
                index.client().delete(name, ids=ids, timeout=8)
        else:
            index.ensure(name)
            for key in ids:
                with db.engine.connect() as c:
                    doc = db.row(
                        c,
                        """SELECT d.title,d.scene,d.spec,substring(d.body,k.child_start+1,k.child_end-k.child_start) AS chunk
                     FROM kb_docs d JOIN kb_chunks k ON k.doc=d.id JOIN kb_jobs j ON j.doc=d.id
                     WHERE k.id=:key AND d.state='building' AND j.lease=:lease""",
                        key=key,
                        lease=job.lease,
                    )
                passage = f"{doc.spec} {doc.title} {doc.scene}\n{doc.chunk}"
                index.client().upsert(
                    name,
                    [{"id": key, "passage": passage, "dense": index.embed(passage)}],
                    timeout=5,
                )
            actual = index.client().get(name, ids=ids, output_fields=["id"], timeout=6)
            if not ids or {x["id"] for x in actual} != set(ids):
                raise ValueError("index incomplete")
    except Exception as exc:  # noqa: BLE001 - isolate worker failures without logging provider payloads.
        error = type(exc).__name__
    with db.engine.begin() as c:
        d = db.row(
            c,
            "SELECT state,kind,origin,spec,revision FROM kb_docs WHERE id=:doc FOR UPDATE",
            doc=job.doc,
        )
        if job.action != "purge" and d.state == "withdrawn":
            enqueue(c, job.doc, "purge")
            return True
        ok = c.scalar(
            text("""UPDATE kb_jobs SET status=:state,error=:error,updated_at=now()
           WHERE doc=:doc AND lease=:lease RETURNING doc"""),
            {
                "doc": job.doc,
                "lease": job.lease,
                "error": error,
                "state": "failed" if error else "done",
            },
        )
        if ok and not error:
            if job.action == "purge":
                c.execute(
                    text("DELETE FROM kb_chunks WHERE doc=:doc"), {"doc": job.doc}
                )
            else:
                if d.kind in ("测评", "选购指南"):
                    c.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(:origin))"),
                        {"origin": d.origin},
                    )
                    live = c.execute(
                        text("""SELECT id,revision FROM kb_docs WHERE origin=:origin AND spec=:spec
                        AND kind=:kind AND state='live' FOR UPDATE"""),
                        {"kind": d.kind, "origin": d.origin, "spec": d.spec},
                    ).first()
                    if live and live.revision > d.revision and job.action != "rollback":
                        c.execute(
                            text(
                                "UPDATE kb_docs SET state='archived',version=version+1 WHERE id=:id"
                            ),
                            {"id": job.doc},
                        )
                        return True
                    if live:
                        c.execute(
                            text(
                                "UPDATE kb_docs SET state='archived',version=version+1 WHERE id=:id"
                            ),
                            {"id": live.id},
                        )
                c.execute(
                    text(
                        "UPDATE kb_docs SET state='live',version=version+1 WHERE id=:doc AND state='building'"
                    ),
                    {"doc": job.doc},
                )
    return True


async def worker():
    while True:
        try:
            if await asyncio.to_thread(process):
                continue
        except Exception as exc:  # noqa: BLE001 - isolate worker failures without logging provider payloads.
            logger.warning("knowledge job %s", type(exc).__name__)
        await asyncio.sleep(2)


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
    items.extend(r.get("history_docs",{}).values())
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


@router.get("/runs/{rid}/citations/{ref}")
def citation(rid: str, ref: str, uid: User):
    with db.engine.connect() as c:
        item = db.row(
            c,
            """SELECT r.snapshot->'evidence'->CAST(:ref AS text) AS item
          FROM runs r JOIN sessions s ON r.sid=s.id WHERE r.id=:rid AND s.owner_id=:uid""",
            rid=rid,
            ref=ref,
            uid=uid,
        ).item
        if not item or "kb" not in item:
            raise db.Missing()
        return resolve(evidence_rows(c, [item]), item) or {"unavailable": True}


@router.post("/admin/knowledge/search")
def debug(cmd: Query, session: auth.Admin):
    auth.require(session, "operator", sensitive=True)
    try:
        items, info = retrieve(cmd.query, cmd.specs)
    except ConnectionError:
        raise HTTPException(503, "检索服务暂不可用") from None
    with db.engine.connect() as c:
        rows = evidence_rows(c, items)
        return {
            **info,
            "items": [
                dict(i, **resolved) for i in items if (resolved := resolve(rows, i))
            ],
        }
