"""RabbitMQ delivery and replay against the local database."""

import json

import pika
from common import Client, key, secret, sql, until


def emit(topic, body, eid=None):
    eid = eid or key()
    sql(
        "insert into outbox(event_id,topic,body) values(%s,%s,%s)",
        eid,
        topic,
        json.dumps(body),
    )
    return eid


def send(eid, topic, body, n=1):
    with pika.BlockingConnection(
        pika.ConnectionParameters(
            "127.0.0.1", 55674, credentials=pika.PlainCredentials("buddy", secret)
        )
    ) as conn:
        ch = conn.channel()
        ch.confirm_delivery()
        raw = json.dumps(
            dict(eventId=eid, eventType=topic, schemaVersion=1, payload=body)
        )
        for i in range(n):
            ch.basic_publish(
                "pb.events",
                topic,
                raw,
                pika.BasicProperties(message_id=eid, delivery_mode=2),
                mandatory=True,
            )


u = Client()
uid = u.post(
    "/api/auth/register",
    username="check" + key()[:10],
    password=key(),
    nickname="故障演练",
)["id"]
# H4: mandatory return and retried delivery with original ID.
ref = key()
payload = dict(uid=uid, ref=ref, message="delivery check")
eid = emit("test.unroutable", payload)
until(
    lambda: sql(
        "SELECT error FROM outbox WHERE event_id=%s AND state='READY' AND error='ROUTE_OR_NACK'",
        eid,
    )
)
sql("UPDATE outbox SET topic='user.notice' WHERE event_id=%s", eid)
until(lambda: sql("SELECT 1 FROM inbox WHERE event_id=%s", eid))
body = json.loads(sql("SELECT body FROM outbox WHERE event_id=%s", eid)[0][0])
send(eid, "user.notice", body, 10)
send(eid, "catalog.changed", dict(type="campaign", ref=1, version=1))
until(lambda: sql("SELECT COUNT(*) FROM inbox WHERE event_id=%s", eid)[0][0] == 2)
assert sql("SELECT COUNT(*) FROM notice WHERE uid=%s AND ref=%s", uid, ref)[0][0] == 1
assert not sql("SELECT id FROM incident WHERE details->>'$.eventId'=%s", eid)
print("PASS mandatory return / retry / 10 duplicates / 2 independent consumer groups")
