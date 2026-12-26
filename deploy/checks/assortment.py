"""Run against the local v0.4 demo with the worker and approved articles ready."""

from common import Client, key

user = Client()
api = "/api/listings"
topics = user.get(api + "/categories")
cats = {t["category"] for t in topics if not t["subcategory"]}
assert len(cats) == 24 and len(topics) - len(cats) == 64
assert {p["category"] for p in user.get(api)} == cats
pages = []
for page in range(20):
    batch = user.get(f"{api}?page={page}")
    pages.extend((p["category"], p["brand"], p["model"]) for p in batch)
    if len(batch) < 24:
        break
assert len(pages) == len(set(pages)) and len(pages) >= 273
models = set()
for t in topics:
    cat, sub = t["category"], t["subcategory"]
    if not sub and cat in {
        "图书",
        "服饰",
        "纸品湿巾",
        "床上用品",
        "美妆个护",
        "母婴用品",
    }:
        posts = user.get(f"/api/community/feed?category={cat}")
        assert posts and all(p["category"] == cat for p in posts)
    rows = user.get(f"{api}?category={cat}&subcategory={sub}")
    assert rows and all(
        p["category"] == cat and (not sub or p["subcategory"] == sub) for p in rows
    ), t
    assert len({(r["brand"], r["model"]) for r in rows}) == len(rows), t
    models.update((p["brand"], p["model"]) for p in rows)
assert len(models) >= 273
print("PASS", len(cats), "categories and", len(topics) - len(cats), "topics")
assert len(user.get(api + "?q=刘慈欣 科幻")) == 3
assert {p["subcategory"] for p in user.get(api + "?q=小说")} == {
    "科幻小说",
    "推理悬疑",
    "文学经典",
    "武侠小说",
}
shirts = user.get(api + "?q=纯棉短袖 L码")
assert len(shirts) == 2 and all(p["spec"].endswith("·L") for p in shirts)
assert len(user.get(api + "?q=双人冬被")) == 4
assert len(user.get(api + "?q=纸巾 卷纸&max=1000")) == 0
tissue = user.get(api + "?q=卫生纸 140g")[0]
assert tissue["price"] == 1890
assert len(user.get(f"{api}/{tissue['id']}")["variants"]) == 6
assert len(user.get(api + "?q=卫生纸 140g&sort=price")) == 6

user.post(
    "/api/auth/register",
    username="multi" + key()[:10],
    password=key(),
    nickname="多品类回归",
    consent=True,
)
for question, sub, spec, cap in [
    ("50元内适合通勤读的科幻小说", "科幻小说", "", 5000),
    ("推荐东野圭吾的推理小说", "推理悬疑", "", 5000),
    ("200元内的双人冬被，200x230", "冬被", "200×230", 20000),
    ("想买20元内的卫生纸 140g", "卷筒卫生纸", "140g", 2000),
    ("推荐100元内的纯棉短袖 L码", "短袖T恤", "·L", 10000),
    ("推荐30元以内的抽纸", "抽纸", "", 3000),
    ("预算800元，通勤降噪耳机", "", "", 80000),
]:
    sid = user.post("/sessions")["session_id"]
    answer = user.chat(sid, question)["answer"]
    products = answer.get("products", [])
    print(
        question,
        [p["model"] for p in products],
        [s["title"] for s in answer.get("sources", [])][:1],
    )
    assert products and all(
        (p.get("subcategory") or "") == sub and spec in p["spec"] and p["total"] <= cap
        for p in products
    ), answer["text"]
    assert answer["sources"] and sub in answer["sources"][0]["title"]
    if "纯棉" in question:
        assert all("纯棉" in p["model"] for p in products)
    if "东野圭吾" in question:
        assert all(p["brand"] == "东野圭吾" for p in products)
sid = user.post("/sessions")["session_id"]
assert not user.chat(sid, "5元以内的科幻小说")["answer"]["products"]
sid = user.post("/sessions")["session_id"]
assert not user.chat(sid, "240×260cm冬被")["answer"]["products"]
print("PASS assistant and approved evidence")

aid = user.post("/api/me/addresses", detail="多品类站内演示地址")["id"]
deal = next(c for c in user.get("/api/campaigns") if c.get("category") == "图书")
claim = user.post(f"/api/campaigns/{deal['id']}/claims")
for other in [shirts[0], user.get(api + "?q=三体")[0]]:
    user.post(
        "/api/quotes",
        expect=409,
        addressId=aid,
        couponId=claim["resultId"],
        items=[{"id": other["id"], "qty": 1}],
    )
sid = user.post("/sessions")["session_id"]
after = user.chat(sid, "28元内想买嫌疑人X的献身")["answer"]["products"]
assert after and after[0]["total"] == 2780
book = user.get(api + "?q=嫌疑人X的献身")[0]
user.post("/api/cart/items", listingId=book["id"], qty=1)
cart = user.get("/api/cart/items")
quote = user.post(
    "/api/quotes",
    addressId=aid,
    couponId=claim["resultId"],
    items=[{"id": book["id"], "qty": 1, "cartVersion": cart[0]["cart_version"]}],
)
assert quote["payable"] == 2780, quote
order = user.post("/api/orders", quoteId=quote["quoteId"])["id"]
url = "/api/orders/" + order
assert (
    user.post(url + "/payments", outcome="SUCCESS", amount=2780)["state"] == "SUCCESS"
)
Client("PB_TEST_STORE").post(
    "/api/merchant/orders/" + order + "/ship",
    version=user.get(url)["version"],
    shipment="站内模拟物流",
)
user.post(url + "/receive", version=user.get(url)["version"])
print("PASS book coupon, checkout, simulated payment and delivery")
