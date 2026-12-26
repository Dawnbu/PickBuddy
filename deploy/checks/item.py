"""100-unit flash pool using local load users only. Close pending fixture orders and check physical stock."""

import asyncio
from collections import Counter

import aiohttp
from common import Client, base, key, sample_sessions, sql, until

tokens = [token for _, token in sample_sessions(200)]
admin = Client("PB_TEST_ADMIN")
listing = 99
price, freight = sql("select price,freight from listing where id=%s", listing)[0]


def stock():
    return sql(
        "select available,reserved,locked,sold from stock where listing_id=%s", listing
    )[0]


before = stock()
assert before[0] >= 100
sql("""INSERT INTO address(uid,detail) SELECT id,'压测地址' FROM account WHERE sample=1 AND password_hash='!'
    AND username LIKE 'pb-load-%%' AND NOT EXISTS(SELECT 1 FROM address WHERE uid=account.id) ORDER BY id LIMIT 200""")
addresses = sql("""SELECT MIN(address.id) FROM address JOIN account ON account.id=uid WHERE sample=1 AND password_hash='!'
    AND username LIKE 'pb-load-%%' GROUP BY uid ORDER BY uid LIMIT 200""")
cid = admin.post(
    "/api/admin/campaigns",
    title="100 件并发验收 " + key()[:5],
    kind="ITEM",
    listingId=listing,
    total=100,
    threshold=0,
    discount=1,
    days=1,
)["id"]
until(lambda: sql("select 1 from campaign where id=%s AND state='ACTIVE'", cid))


async def run():
    async with aiohttp.ClientSession() as client:

        async def send(i):
            resp = await client.post(
                base + f"/api/campaigns/{cid}/claims",
                headers={
                    "Cookie": "pb_session=" + tokens[i],
                    "X-PB-Request": "1",
                    "Idempotency-Key": key(),
                },
                json={"addressId": addresses[i][0], "amount": price + freight - 1},
            )
            b = await resp.json()
            return b.get("code", resp.status)

        return Counter(await asyncio.gather(*(send(i) for i in range(200))))


def orders():
    return sql(
        """SELECT o.state,count(*),count(distinct o.uid) FROM trade_order o
      JOIN claim_intent i ON i.id=o.claim_id WHERE i.campaign_id=%s GROUP BY o.state""",
        cid,
    )


try:
    counts = asyncio.run(run())
    print("outcome", counts)
    assert counts == {202: 100, "SOLD_OUT": 100}
    until(lambda: orders() == (("PENDING", 100, 100),), 50)
    print("created", orders(), stock())
    assert stock() == (before[0] - 100, before[1], before[2] + 100, before[3])
finally:
    admin.post(f"/api/admin/campaigns/{cid}/stop")
    until(lambda: sql("select 1 from campaign where id=%s AND state='ENDED'", cid))
    sql(
        """UPDATE trade_order o JOIN claim_intent i ON i.id=o.claim_id SET deadline=NOW()-INTERVAL 1 SECOND
        WHERE i.campaign_id=%s AND o.state='PENDING'""",
        cid,
    )
until(lambda: orders() == (("CLOSED", 100, 100),), 45)
assert stock() == before
print("PASS 100 closed, before=after", before)
