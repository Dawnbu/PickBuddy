"""Stop only the local demo broker and always restart it, even if an assertion fails."""

import subprocess
import time

from common import Client, key, sql, until


def broker(op):
    subprocess.run(
        ["docker", "compose", "-f", "deploy/compose.yaml", op, "rabbit"], check=True
    )


u = Client()
uid = u.post(
    "/api/auth/register",
    username="outage" + key()[:9],
    password=key(),
    nickname="消息断连验收",
    consent=True,
)["id"]
sid = u.post("/sessions")["session_id"]
try:
    broker("stop")
    t = time.perf_counter()
    cid = next(c["id"] for c in u.get("/api/campaigns") if c["kind"] == "LIMITED")
    claim = u.post(f"/api/campaigns/{cid}/claims")["claimId"]
    rid = u.post(
        f"/sessions/{sid}/messages", version=0, text="推荐旅行相机", request_id=key()
    )["id"]
    until(
        lambda: sql("SELECT 1 FROM outbox WHERE event_id=%s AND attempt>0", claim), 35
    )
    assert u.get("/api/claims/" + claim)["state"] == "RECORDED"
    assert u.get("/api/health")["db"] == 1
    time.sleep(max(0, 60 - (time.perf_counter() - t)))
    print(
        "broker offline",
        round(time.perf_counter() - t, 2),
        "s, persisted:",
        sql("SELECT state,attempt FROM outbox WHERE event_id=%s", claim),
    )
finally:
    broker("start")
start = time.perf_counter()
until(lambda: u.get("/api/claims/" + claim)["state"] == "CREATED", 230)
until(lambda: u.get("/runs/" + rid)["state"] == "Completed", 230)
until(
    lambda: (
        sql("SELECT COUNT(*) FROM notice WHERE uid=%s AND ref=%s", uid, claim)[0][0]
        == 1
    )
)
assert sql("SELECT COUNT(*) FROM coupon WHERE uid=%s", uid)[0][0] == 1
print(
    "PASS recovery",
    round(time.perf_counter() - start, 2),
    "s, coupon=1, notice=1, chat=Completed",
)
