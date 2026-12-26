"""Two Java instances, real Canal / Redis / Memcached / RabbitMQ and MySQL. No test doubles."""

import json
import socket
import time

import pika
import redis
from common import Client, key, secret, sql, until

a = Client("PB_TEST_ADMIN")
one = Client()
two = Client()
two.http.base_url = "http://127.0.0.1:8028"
r = redis.Redis(host="127.0.0.1", port=56384, password=secret, decode_responses=True)


def stats():
    return a.get("/api/admin/dashboard")["cache"]


def change(k, before):
    return stats().get(k, 0) - before.get(k, 0)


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


# H1. Select a dedicated shop and verify cold, warm, and cross-node paths.
name = "pb-" + key()[:12]
sql("INSERT INTO shop(owner,name,state) VALUES(2,%s,'OPEN')", name)
shop = sql("SELECT id FROM shop WHERE name=%s", name)[0][0]
path = "/api/shops/" + str(shop)
prefix = f"pb04:{{shop:{shop}}}:"
try:
    until(lambda: r.get(prefix + "min") == "1")
    before = stats()
    assert two.get(path)["name"] == name
    one.get(path)
    assert change("memcached", before) >= 1
    one.get(path)
    assert change("caffeine", before) >= 1
    with socket.create_connection(("127.0.0.1", 51214)) as m:
        m.sendall(("delete " + prefix + r.get(prefix + "gen") + "\r\n").encode())
        assert b"DELETED" in m.recv(100)
    time.sleep(3.25)
    one.get(path)
    assert change("redis", before) >= 1
    one.get("/api/listings/compare?ids=1,2")
    assert change("request", before) >= 1
    old = stats()
    for _ in range(6):
        one.get("/api/shops/987654321", 404)
    assert change("database", old) <= 1
    print("PASS request caffeine memcached redis + negative", stats())
    # H2: bypass application, verify both nodes; old version must not roll watermark back.
    for i in range(2, 9):
        t = time.perf_counter()
        sql("UPDATE shop SET description=%s WHERE id=%s", str(i), shop)
        until(lambda: all(x.get(path)["description"] == str(i) for x in (one, two)))
        print("CDC", i, round((time.perf_counter() - t) * 1000), "ms")
    assert r.get(prefix + "min") == "8"
    payload = dict(type="shop", ref=shop, version=3)
    eid = emit("catalog.changed", payload)
    until(lambda: sql("SELECT 1 FROM inbox WHERE event_id=%s", eid))
    assert r.get(prefix + "min") == "8"
finally:
    sql("DELETE FROM shop WHERE name=%s AND id=%s", name, shop)
until(
    lambda: (
        one.http.get(path).status_code == 404 and two.http.get(path).status_code == 404
    )
)
print("PASS CDC direct UPDATE, old event and DELETE")
# H3: force a rejected price, retry with fresh request; replay the prior release.
u = Client()
uid = u.post(
    "/api/auth/register",
    username="check" + key()[:10],
    password=key(),
    nickname="故障演练",
)["id"]
address = u.post("/api/me/addresses", detail="活动测试地址")["id"]
cid = a.post(
    "/api/admin/campaigns",
    title="库存核对 " + key()[:6],
    kind="ITEM",
    listingId=1,
    total=2,
    threshold=0,
    discount=10000,
    days=1,
)["id"]
until(lambda: sql("SELECT id FROM campaign WHERE id=%s AND state='ACTIVE'", cid))
k = f"sale:{{{cid}:1}}:"


def claim(price):
    return u.post(f"/api/campaigns/{cid}/claims", amount=price, addressId=address)[
        "claimId"
    ]


def status(claim_id):
    return u.get("/api/claims/" + claim_id)["state"]


try:
    bad = claim(1)
    until(lambda: status(bad) == "RELEASED")
    assert r.get(k + "stock") == "2"
    good = claim(60900)
    until(lambda: status(good) == "CREATED" and r.hget(k + "holds", good) == "CREATED")
    eid = emit("reserve.release", dict(claimId=bad))
    until(lambda: sql("SELECT 1 FROM inbox WHERE event_id=%s", eid))
    assert r.get(k + "stock") == "1" and r.hget(k + "owners", uid) == good
    a.post("/api/admin/claims/" + good + "/resolve", expect=409, reason="必须拒绝")
    print("PASS failed order compensated once, old release cannot clear new owner")
finally:
    a.post(f"/api/admin/campaigns/{cid}/stop")
until(lambda: sql("SELECT id FROM campaign WHERE id=%s AND state='ENDED'", cid))
o = "/api/orders/" + good
pay = key()
u.post(o + "/payments", req=pay, amount=60900, outcome="PROCESSING")
sql("UPDATE trade_order SET deadline=NOW()-INTERVAL 1 SECOND WHERE id=%s", good)
until(lambda: u.get(o)["state"] == "CLOSED")
for i in range(2):
    assert (
        u.post(o + "/payments", req=pay, amount=60900, outcome="SUCCESS")["state"]
        == "REVERSED"
    )
assert len(u.get(o)["refunds"]) == 1
print("PASS timeout after campaign end and late payment reversed once")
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
send(eid, "catalog.changed", dict(type="listing", ref=1, version=1))
until(lambda: sql("SELECT COUNT(*) FROM inbox WHERE event_id=%s", eid)[0][0] == 2)
assert sql("SELECT COUNT(*) FROM notice WHERE uid=%s AND ref=%s", uid, ref)[0][0] == 1
assert not sql("SELECT id FROM incident WHERE details->>'$.eventId'=%s", eid)
print("PASS mandatory return / retry / 10 duplicates / 2 independent consumer groups")
