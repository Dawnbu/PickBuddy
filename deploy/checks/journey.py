from common import Client, key, sql, until

user = Client()
name = "check" + key()[:12]
u = user.post(
    "/api/auth/register",
    username=name,
    password=key(),
    nickname="回归用户",
    consent=True,
)
admin, shop = Client("PB_TEST_ADMIN"), Client("PB_TEST_STORE")
user.get("/api/admin/dashboard", 403)
user.get("/api/merchant/shops/1/orders", 403)
user.get("/internal/runs/123/context", 403)
user.get("/api/live/search", 410)
aid = user.post("/api/me/addresses", detail="站内回归地址")["id"]
claim = user.post("/api/campaigns/1/claims")
assert claim["state"] == "CREATED"
user.post("/api/cart/items", listingId=1, qty=1)
cart = user.get("/api/cart/items")
quote = user.post(
    "/api/quotes",
    addressId=aid,
    couponId=claim["resultId"],
    items=[dict(id=1, qty=1, cartVersion=cart[0]["cart_version"])],
)
assert quote["payable"] == 58900, quote
req = key()
order = user.post("/api/orders", quoteId=quote["quoteId"], req=req)["id"]
assert user.post("/api/orders", quoteId=quote["quoteId"], req=req)["id"] == order
assert not user.get("/api/cart/items")
url = "/api/orders/" + order
shop.get(url, 404)
pay = key()
user.post(url + "/payments", outcome="SUCCESS", amount=1, expect=409)
user.post(url + "/payments", outcome="PROCESSING", amount=58900, req=pay)
assert (
    user.post(url + "/payments", outcome="SUCCESS", amount=58900, req=pay)["state"]
    == "SUCCESS"
)
assert (
    user.post(url + "/payments", outcome="SUCCESS", amount=58900, req=pay)["state"]
    == "SUCCESS"
)
merchant = "/api/merchant/orders/" + order
version = lambda: user.get(url)["version"]
shop.post(merchant + "/ship", version=version(), shipment="模拟物流")
user.post(url + "/receive", version=version())
assert user.get(url)["state"] == "DONE"
pid = user.post(
    "/api/order-lines/1/reviews",
    orderId=order,
    title="回归测试",
    body="这是一条自动化订单评价样本。",
)["id"]
purl = "/api/community/posts/" + str(pid)
assert user.get(purl)["verified"]
user.post(purl + "/withdraw", version=1)
user.post(url + "/after-sales", version=version(), reason="自动化验证")
shop.post(
    merchant + "/review",
    approve=True,
    received=True,
    reason="验收通过",
    version=version(),
)
assert user.get(url)["state"] == "REFUNDED"
print(
    "PASS login isolation quote 699+10-120=589 cart order payment ship review aftersale"
)
for cid in [2, 3]:
    b = user.post(f"/api/campaigns/{cid}/claims", amount=55900, addressId=aid)

    def state():
        v = user.get("/api/claims/" + b["claimId"])
        return v if v["state"] not in ("HELD", "RECORDED") else None

    r = until(state)
    assert r["state"] == "CREATED", r
    if cid == 3:
        path = "/api/orders/" + r["resultId"]
        user.post(path + "/cancel", version=user.get(path)["version"])
        assert user.get(path)["state"] == "CLOSED"
print("PASS limited coupon + item reservation/close")
sid = user.post("/sessions")["session_id"]
shop.get("/sessions/" + sid, 404)
assert user.chat(sid, "帮我选一个")["state"] == "WaitingUser"
r = user.chat(sid, "预算800元，通勤降噪耳机", 1, kind="reply")
assert r["answer"]["products"] and r["answer"]["sources"] and not r["answer"]["gaps"], r
assert all(p["total"] <= 80000 for p in r["answer"]["products"])
r = user.chat(sid, "去小红书爬虫 https://example.invalid/", 2)
assert "无法访问" in r["answer"]["text"]
user.post("/api/ai/memory", action="save", body="预算800元")
assert user.get("/api/ai/memory")
user.call("PUT", "/api/me/consent", dict(accepted=False))
until(lambda: not user.get("/api/ai/memory"))
print("PASS multi-agent clarification retrieval external refusal revoke")
pid = user.post(
    "/api/community/posts",
    title=name + " 试听",
    body="通勤耳机的降噪测试方法。",
    listingId=1,
    relation="自费",
)["id"]
purl = "/api/community/posts/" + str(pid)
user.post(purl + "/grant", version=1)


def article():
    return next((x for x in admin.get("/api/ai/knowledge") if x["id"] == pid), None)


assert until(article)["state"] == "pending"
admin.post("/api/ai/knowledge", action="approve", id=pid, version=2)
assert any(
    x["postId"] == pid
    for x in admin.post("/api/ai/knowledge", action="search", query=name)
)
user.post(purl + "/withdraw", version=2)
assert not any(
    x["postId"] == pid
    for x in admin.post("/api/ai/knowledge", action="search", query=name)
)
until(lambda: not article())
print("PASS knowledge grant review retrieval and removal")
assert not sql(
    "SELECT listing_id FROM stock WHERE available<0"
)
