"""Functional checks across catalog, authority, checkout, memory and reminder boundaries."""

import time
from concurrent.futures import ThreadPoolExecutor
from common import Client, key, until, sql


def signup():
    c = Client()
    c.post(
        "/api/auth/register",
        username="probe" + key()[:10],
        nickname="场景测试",
        password=key(),
        consent=True,
    )
    return c


buyer = signup()
seller = signup()
ops = Client("PB_TEST_ADMIN")
other = Client("PB_TEST_STORE")
name = "测试门店" + key()[:6]
shop = seller.post("/api/merchant/applications", name=name, description="端到端验收")[
    "id"
]
shop_url = f"/api/merchant/shops/{shop}"
ops.post(f"/api/admin/shops/{shop}/review", approve=True, version=1, reason="通过")
item = seller.post(
    shop_url + "/listings",
    model="WH-CH720N",
    brand="Sony",
    spec="标准装",
    category="耳机",
    description="站内结算测试",
    price=69900,
    freight=1000,
    qty=12,
)["id"]
ops.post(f"/api/admin/listings/{item}/review", approve=True, version=1, reason="通过")
try:
    address = buyer.post("/api/me/addresses", detail="模拟地址")["id"]
    coupon = buyer.post("/api/campaigns/1/claims")["resultId"]

    def quote():
        return buyer.post(
            "/api/quotes",
            items=[dict(id=item, qty=1)],
            addressId=address,
            couponId=coupon,
        )

    q = quote()
    assert q["payable"] == 58900
    other.call(
        "PATCH",
        f"/api/merchant/listings/{item}",
        dict(price=50000, reason="跨店", version=2),
        403,
    )
    seller.call(
        "PATCH",
        f"/api/merchant/listings/{item}",
        dict(price=71900, reason="调价演练", version=2),
    )
    buyer.post("/api/orders", quoteId=q["quoteId"], expect=409)
    assert quote()["payable"] == 60900
    print("PASS cross-shop deny and stale 589 -> 609 requires confirmation")
    track = buyer.post(
        "/api/me/tracking", listingId=item, days=1, target=70900, period=5
    )["id"]
    until(lambda: buyer.get("/api/me/tracking")[0]["last_observed"] == 72900)
    seller.call(
        "PATCH",
        f"/api/merchant/listings/{item}",
        dict(price=69900, reason="恢复", version=3),
    )

    def notices():
        return [n for n in buyer.get("/api/me/notices") if n["ref"] == str(item)]

    until(notices)
    buyer.call("PATCH", f"/api/me/tracking/{track}", dict(state="ADVANCE", seconds=5))
    until(lambda: buyer.get("/api/me/tracking")[0]["last_result"] == "暂无变化")
    assert len(notices()) == 1
    buyer.call("PATCH", f"/api/me/tracking/{track}", dict(state="STOPPED"))
    qids = [quote()["quoteId"], quote()["quoteId"]]

    def submit(qid):
        return buyer.http.post(
            "/api/orders", json=dict(quoteId=qid), headers={"Idempotency-Key": key()}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, qids))
    assert sorted(r.status_code for r in results) == [200, 409], [
        (r.status_code, r.text[:80]) for r in results
    ]
    oid = next(r.json()["id"] for r in results if r.status_code == 200)
    path = "/api/orders/" + oid
    buyer.post(path + "/cancel", version=1)
    assert buyer.get("/api/me/coupons")[0]["state"] == "AVAILABLE"
    print("PASS reminder once, competing quotes once, coupon returned")
finally:
    v = sql("SELECT version FROM shop WHERE id=%s", shop)[0][0]
    ops.post(
        f"/api/admin/shops/{shop}/review", approve=False, version=v, reason="验收结束"
    )

sid = buyer.post("/sessions")["session_id"]
buyer.post("/api/ai/memory", action="save", body="预算800元")
r1 = buyer.chat(sid, "推荐一款通勤耳机")
assert r1["answer"]["usedMemory"] and r1["answer"]["budget"] == 80000
r2 = buyer.chat(sid, "只看知识，耳机怎么试戴", 1, ignore_memory=True)
assert r2["answer"]["sources"] and not r2["answer"].get("products")
buyer.post(f"/sessions/{sid}/answer", rid=r1["id"], version=2)
r3 = buyer.chat(sid, "", 3, kind="regenerate", target=r1["id"])
assert r3["state"] == "Completed"
r4 = buyer.chat(sid, "WH-CH720N", 4, ignore_memory=True)
assert (
    r4["answer"]["products"][0]["model"] == "WH-CH720N"
    and not r4["answer"]["usedMemory"]
)
assert ops.post("/api/ai/runs", action="replay", rid=r4["id"])["passed"]
v = ops.post(
    "/api/ai/evaluation",
    action="evaluate",
    query="WH-CH720N 试听",
    expected="WH-CH720N",
)[0]
result = until(
    lambda: next(i for i in ops.get("/api/ai/evaluation") if i["id"] == v["id"])[
        "result"
    ]
)
assert result["passed"], result
print(
    "PASS memory toggle, knowledge-only, answer switch, regenerate, exact model, trace replay and worker evaluation"
)
start = buyer.post(
    f"/sessions/{sid}/messages", version=5, request_id=key(), text="推荐手机"
)
buyer.post("/runs/" + start["id"] + "/cancel", version=6)
time.sleep(1)
assert buyer.get("/runs/" + start["id"])["state"] == "Cancelled"
print("PASS cancellation fence")
