"""Rabbit consumer, PostgreSQL inbox with leased execution, confirmed outbox."""

import asyncio
import hashlib
import json
import logging
import os
import threading
import time
import uuid

import pika
from psycopg.types.json import Jsonb

from . import consolidation, memory_index, passages, preferences
from .providers_env import reload_providers
from .search import index, recall
from .storage import connect, event, java, read_post, setup
from .tracing import snapshot


def broker():
    return pika.BlockingConnection(
        pika.ConnectionParameters(
            os.getenv("PB_RABBIT", "127.0.0.1"),
            int(os.getenv("PB_RABBIT_PORT", "55674")),
            credentials=pika.PlainCredentials("buddy", os.environ["PB_DB"]),
            heartbeat=40,
        )
    )


def receive(channels):
    while True:
        try:
            with broker() as conn:
                ch = conn.channel()
                ch.basic_qos(prefetch_count=8)

                def enqueue(ch, method, props, body):
                    digest = hashlib.sha256(body).hexdigest()
                    try:
                        msg = json.loads(body)
                        if not (
                            props.message_id
                            and msg["eventId"] == props.message_id
                            and msg["eventType"] == method.routing_key
                            and msg["schemaVersion"] == 1
                            and isinstance(msg["payload"], dict)
                        ):
                            raise ValueError("invalid message envelope")
                        data = msg["payload"]
                        state = "ready"
                    except Exception:
                        state, data = "dead", {}
                    with connect() as c:
                        c.execute(
                            """INSERT INTO inbox(channel,eid,topic,payload,digest,state) VALUES(%s,%s,%s,%s,%s,%s)
                            ON CONFLICT(channel,eid) DO UPDATE SET reason='collision' WHERE inbox.digest<>excluded.digest""",
                            (
                                method.consumer_tag,
                                props.message_id or digest,
                                method.routing_key,
                                Jsonb(data),
                                digest,
                                state,
                            ),
                        )
                    ch.basic_ack(method.delivery_tag)

                for name in channels:
                    ch.basic_consume("pb.ai." + name, enqueue, consumer_tag=name)
                ch.start_consuming()
        except Exception:
            logging.exception("consumer reconnect")
            time.sleep(3)


def publish():
    while True:
        try:
            with broker() as conn:
                channel = conn.channel()
                channel.confirm_delivery()
                while True:
                    with connect() as c:
                        batch = c.execute("""SELECT * FROM outgoing WHERE NOT sent AND attempt<6 AND due<=now()
                            ORDER BY id LIMIT 40 FOR UPDATE SKIP LOCKED""").fetchall()
                        for row in batch:
                            msg = dict(
                                eventId=row["eid"],
                                eventType=row["topic"],
                                payload=row["payload"],
                                schemaVersion=1,
                            )
                            try:
                                channel.basic_publish(
                                    "pb.events",
                                    row["topic"],
                                    json.dumps(msg).encode(),
                                    pika.BasicProperties(
                                        content_type="application/json",
                                        delivery_mode=2,
                                        message_id=row["eid"],
                                    ),
                                    mandatory=True,
                                )
                                c.execute(
                                    """UPDATE outgoing SET sent=true,error=null,
                                    payload=CASE WHEN topic='decision.observed' THEN '{}'::jsonb ELSE payload END
                                    WHERE id=%s""",
                                    (row["id"],),
                                )
                            except Exception as e:
                                c.execute(
                                    """UPDATE outgoing SET attempt=attempt+1,due=now()+power(3,attempt)*interval '1 second',
                                    error=%s where id=%s""",
                                    (type(e).__name__, row["id"]),
                                )
                                break
                    conn.sleep(0.03 if batch else 0.28)
                    if channel.is_closed:
                        break
        except Exception:
            logging.exception("publisher reconnect")
            time.sleep(3)


def apply(c, topic, b, result):
    if topic == "ai.revoke":
        preferences.revoke(c, b["uid"], b.get("sid"))
        c.execute(
            """DELETE FROM trace_aux WHERE rid IN (SELECT rid FROM (
          SELECT rid,uid,sid FROM trace UNION ALL SELECT rid,uid,sid FROM agent_checkpoint
        ) owners WHERE uid=%s AND (%s::text IS NULL OR sid=%s))""",
            (b["uid"], b.get("sid"), b.get("sid")),
        )
        c.execute(
            "DELETE FROM agent_checkpoint WHERE uid=%s AND (%s::text IS NULL OR sid=%s)",
            (b["uid"], b.get("sid"), b.get("sid")),
        )
        c.execute(
            "DELETE FROM trace WHERE uid=%s AND (%s::text IS NULL OR sid=%s)",
            (b["uid"], b.get("sid"), b.get("sid")),
        )
        if not b.get("sid"):
            c.execute("DELETE FROM settings WHERE uid=%s", (b["uid"],))
            c.execute("DELETE FROM personal_model WHERE uid=%s", (b["uid"],))
    elif topic.startswith("knowledge."):
        p = (
            read_post(b["postId"], b["version"])
            if topic == "knowledge.review"
            else None
        )
        if not p:
            p = {}
        c.execute(
            """INSERT INTO article(id,version,category,title,body,model,state)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET version=excluded.version,title=excluded.title,body=excluded.body,
        model=excluded.model,category=excluded.category,state=excluded.state,indexed=false WHERE article.version<excluded.version""",
            (
                b["postId"],
                b["version"],
                p.get("category"),
                p.get("title"),
                p.get("body"),
                p.get("model"),
                ("approved" if b.get("seed") is True else "pending")
                if p
                else "removed",
            ),
        )
    elif topic == "ai.run":
        c.execute("DELETE FROM agent_checkpoint WHERE rid=%s", (b["rid"],))
        if result is None:
            return
        r, state, answer, steps, memory, run = result
        response = java.get(f"runs/{r['id']}/context")
        cancelled = response.status_code == 404
        if cancelled:
            status = java.get(f"runs/{r['id']}/cancelled")
            if status.status_code == 404:
                return
            status.raise_for_status()
            state = "Cancelled"
            run["impact"] = "cancelled"
            steps.append(
                dict(
                    kind="terminal",
                    task="root",
                    role="Coordinator",
                    status=state,
                    at=time.time(),
                    seq=len(steps) + 1,
                    message="已取消，迟到结果未写入会话",
                )
            )
        else:
            response.raise_for_status()
        c.execute(
            "INSERT INTO trace(rid,uid,sid,steps,state,created,metrics) VALUES(%s,%s,%s,%s,%s,now(),%s) ON CONFLICT DO NOTHING",
            (
                r["id"],
                r["uid"],
                r["sid"],
                Jsonb(steps),
                state,
                Jsonb(snapshot(run)),
            ),
        )
        if cancelled:
            return
        items = answer.pop("_observed", [])
        ok = memory.save(c, run, state)
        if items and ok and state == "Completed":
            event(c, "decision.observed", {"uid": r["uid"], "items": items})
        if not ok:
            state = "Failed"
            c.execute("UPDATE trace SET state='Failed' WHERE rid=%s", (b["rid"],))
            answer = {"text": "记忆或授权已更新，请重新提问。"}
        event(
            c,
            "run.finished",
            dict(
                **b,
                state=state,
                answer=answer,
                consolidate=ok and memory.pending,
                label={
                    "Completed": "选购报告已生成",
                    "WaitingUser": "等待补充",
                    "Failed": "研究中断",
                }[state],
            ),
        )
    elif topic == "job.feedback":
        c.execute(
            """INSERT INTO bad_cases(id,source,kind,rid,actor)
          SELECT %s,'run:'||rid,%s,rid,'system' FROM trace WHERE rid=%s AND uid=%s
          ON CONFLICT(source) DO NOTHING""",
            (uuid.uuid4().hex, b["kind"], b["rid"], b["uid"]),
        )
    elif topic in ("job.embed", "job.lab"):
        return
    elif topic == "job.memory":
        consolidation.commit(c, result)
    elif topic == "job.evaluate":
        v = c.execute("SELECT * FROM evaluation WHERE id=%s", (b["id"],)).fetchone()
        hits = recall(v["query"], "")
        c.execute(
            "UPDATE evaluation SET result=%s WHERE id=%s",
            (
                Jsonb(
                    dict(
                        hits=[h["postId"] for h in hits],
                        passed=any(v["expected"] in h["title"] for h in hits),
                        mode="local-retrieval",
                    )
                ),
                v["id"],
            ),
        )
    else:
        raise ValueError("unknown topic")


def work(channels, experiments=False):
    while True:
        try:
            with connect() as c:
                row = c.execute(
                    """UPDATE inbox SET resumed=(state='running'),state='running',due=now()+interval '240 seconds',lease=%s
                    WHERE (channel,eid)=(SELECT channel,eid FROM inbox WHERE channel=ANY(%s) AND state IN ('ready','running')
                    AND (topic='job.lab')=%s AND due<=now() ORDER BY channel='control' DESC,due LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *""",
                    (uuid.uuid4().hex, channels, experiments),
                ).fetchone()
            if not row:
                time.sleep(0.18 if "online" in channels else 0.5)
                continue
            try:
                reload_providers()
                topic, b = row["topic"], row["payload"]
                result = None
                if topic == "ai.run":
                    from .research import research

                    result = asyncio.run(
                        research(b, interrupted=bool(row["attempt"] or row["resumed"]))
                    )
                elif topic == "job.lab":
                    from . import lab

                    lab.execute(b["kind"])
                elif topic == "job.embed":
                    passages.build(b["id"])
                elif topic == "job.memory":
                    result = consolidation.prepare(b["rid"])
                with connect() as c:
                    if c.execute(
                        "UPDATE inbox SET state='done',payload='{}' WHERE lease=%s AND state='running'",
                        (row["lease"],),
                    ).rowcount:
                        apply(c, topic, b, result)
            except Exception as e:
                logging.exception("job failed")
                with connect() as c:
                    dead = row["attempt"] >= 4
                    changed = c.execute(
                        """UPDATE inbox SET state=%s,due=now()+interval '1 second'*power(3,attempt),attempt=attempt+1,reason=%s
                        WHERE lease=%s AND state='running'""",
                        ("dead" if dead else "ready", type(e).__name__, row["lease"]),
                    ).rowcount
                    if changed and dead and topic == "ai.run":
                        c.execute(
                            "DELETE FROM agent_checkpoint WHERE rid=%s", (b["rid"],)
                        )
                        event(
                            c,
                            "run.failed",
                            dict(
                                **b,
                                state="Failed",
                                label="执行失败",
                                answer=dict(text="服务暂不可用，请稍后重试"),
                            ),
                        )
        except Exception:
            logging.exception("job poll")
            time.sleep(3)


def indexing():
    while True:
        try:
            reload_providers()
            passages.cleanup()
            index()
        except Exception:
            logging.exception("index retry")
        try:
            memory_index.sync()
        except Exception:
            logging.exception("memory index retry")
        time.sleep(2)


def launch(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def start(online):
    reload_providers()
    setup()
    channels = ["online"] if online else ["control", "knowledge", "background"]
    launch(receive, channels)
    launch(work, channels)
    if online:
        launch(publish)
    else:
        launch(indexing)
        launch(work, channels, True)


if __name__ == "__main__":
    start(False)
    while True:
        time.sleep(30)
