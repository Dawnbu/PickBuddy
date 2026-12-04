"""Functional checks with isolated demo accounts through Java, RabbitMQ and the actual Python workers."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pickbuddy-agent"))
from common import Client, key, until
from market import consolidation
from market.memory_index import rank
from market.storage import connect, java

MEM = "/api/ai/memory"
PREF = "/api/ai/profiles"


def account():
    client = Client()
    client.post(
        "/api/auth/register",
        username="memory" + key()[:12],
        password=key(),
        nickname="记忆验收",
        consent=True,
    )
    return client


u = account()
other = account()


def ask(q, sid=None, version=0, client=u, **kw):
    sid = sid or client.post("/sessions")["session_id"]
    run = client.chat(sid, q, version, **kw)
    assert run["state"] == "Completed", (
        q,
        run["state"],
        run.get("answer", {}).get("text"),
    )
    return run


def read(rid):
    with connect() as c:
        return c.execute(
            "SELECT * FROM memory_turn WHERE rid=%s AND processed", (rid,)
        ).fetchone()


def saved(run):
    return until(lambda: read(run["id"]))["snapshot"]


def steps(run):
    with connect() as c:
        return c.execute(
            "SELECT steps FROM trace WHERE rid=%s", (run["id"],)
        ).fetchone()["steps"]


def answer(*args, **kwargs):
    return ask(*args, **kwargs)["answer"]


def remember(query):
    r = ask(query)
    assert "整理" in r["answer"]["text"], r["answer"]
    saved(r)
    assert consolidation.prepare(r["id"]) is None
    return r


def prefs(**opts):
    return u.post(PREF, action="save", model="local-rules", memory=True, **opts)


def clear():
    assert not u.post(MEM, action="clear")


# Purchase experience is an explicit action, based on the owner's order snapshot only.
aid = u.post("/api/me/addresses", detail="功能回归地址")["id"]
quote = u.post("/api/quotes", addressId=aid, items=[{"id": 1, "qty": 1}])
order = u.post("/api/orders", quoteId=quote["quoteId"])["id"]
url = "/api/orders/" + order
purchase = {"action": "purchase", "orderId": order, "listingId": 1}
u.post(MEM, expect=404, **purchase)
u.post(url + "/payments", outcome="SUCCESS", amount=quote["payable"])
Client("merchant").post(
    "/api/merchant/orders/" + order + "/ship",
    version=u.get(url)["version"],
    shipment="模拟物流",
)
u.post(url + "/receive", version=u.get(url)["version"])
other.post(MEM, expect=404, **purchase)
u.post(MEM, expect=404, **{**purchase, "listingId": 2})
assert not u.get(MEM)
exp = u.post(MEM, **purchase)[0]
assert (
    exp["strength"] == "experience"
    and exp["body"].startswith("已购 ")
    and order not in str(exp)
)
clear()
print("PASS own completed order only, explicit purchase memory")
r1 = remember("记住我一直不接受入耳式耳机")
a = u.get(MEM)[0]
assert a["strength"] == "hard" and a["sources"][0]["sid"] == r1["sid"]
assert not other.get(MEM)
other.post(MEM, action="remove", id=a["id"], expect=404)
assert not answer("帮我选耳机", client=other)["usedMemory"]
r = ask("自己买耳机，预算800元")
events = steps(r)
assert any(
    x.get("role") == "Memory Agent" and x.get("depth") == "overview" and x["hits"] == 1
    for x in events
)
assert events.index(
    next(x for x in events if x["kind"] == "memory_result")
) < events.index(next(x for x in events if x["kind"] == "tool_result"))
assert "我一直不接受" not in str(events)
assert r["answer"]["usedMemory"] and r["answer"]["products"]
assert all(
    "入耳" not in p["description"].split("。")[0] for p in r["answer"]["products"]
)
for q in ["给妈妈挑耳机", "这次能接受入耳式耳机", "推荐一本图书"]:
    assert not answer(q)["usedMemory"], q
assert not answer("推荐耳机", ignore_memory=True)["usedMemory"]
assert not answer("记住我喜欢头戴耳机", ignore_memory=True)["usedMemory"]
h = ask("以前为什么排除入耳式")
assert "原话" in h["answer"]["text"]
assert any(x.get("depth") == "detail" for x in steps(h))
until(lambda: rank("入耳耳机", [a["id"]]).get(a["id"]))
print("PASS runtime recall, user/scene/current override, Milvus and private detail")
r2 = remember("记住我一直不接受入耳式耳机")
assert len(u.get(MEM)[0]["sources"]) == 2
independent = ask("推荐50元以内的科幻小说")
u.call("DELETE", "/sessions/" + r1["sid"])
until(lambda: len(u.get(MEM)[0]["sources"]) == 1)
u.call("DELETE", "/sessions/" + r2["sid"])
until(lambda: not u.get(MEM))
until(lambda: not rank("入耳耳机", [a["id"]]))
assert answer("再推荐一本", independent["sid"], 1)["budget"] == 5000
print(
    "PASS removing a source preserves independent corroboration, final source removes atom and vector"
)

remember("记住我喜欢科幻小说")
assert all(p["subcategory"] == "科幻小说" for p in answer("推荐一本图书")["products"])
remember("记住我喜欢推理小说")
conflict = u.get(MEM)[0]
assert conflict["status"] == "conflict" and "科幻" in conflict["previous"]
assert not answer("推荐图书")["usedMemory"]
r = u.post(MEM, action="enable", id=conflict["id"], version=conflict["version"])[0]
u.post(MEM, action="disable", id=r["id"], version=conflict["version"], expect=409)
assert answer("选本书")["products"][0]["subcategory"] == "推理悬疑"
u.post(MEM, action="disable", id=r["id"])
assert not answer("选本书")["usedMemory"]
updated = u.post(
    MEM, action="edit", id=r["id"], body="我喜欢历史书", scope="图书", scene="睡前"
)[0]
assert not answer("推荐图书")["usedMemory"]
assert answer("睡前推荐图书")["products"][0]["subcategory"] == "历史人文"
assert "已删除" in answer("忘记我喜欢历史书")["text"]
assert not u.get(MEM)
u.post(MEM, action="save", body="过期", expires_at="2000-01-01T00:00:00Z", expect=422)
record = u.post(
    MEM,
    action="save",
    body="我喜欢推理小说",
    scope="图书",
    expires_at=(datetime.now(UTC) + timedelta(seconds=3)).isoformat(),
)[0]
assert not record["expired"]
until(lambda: u.get(MEM)[0]["expired"])
assert not answer("推荐图书")["usedMemory"]
until(lambda: not rank("推理小说", [record["id"]]))
clear()
print("PASS conflict, version checks, edit, disable, scene isolation, expiry, forget")

assert not u.get(PREF).get("automatic")
saved(ask("我平时穿L码的短袖"))
assert not u.get(MEM)
prefs(automatic=True)
saved(ask("电子产品我看重售后"))
saved(ask("我平时戴眼镜"))
saved(ask("我自己用，通勤预算800元，以后选耳机都不要入耳式"))
assert {x["scope"] for x in u.get(MEM)} == {"电子类", "个人画像", "耳机"}
assert answer("推荐耳机")["memoryCount"] == 3
assert answer("推荐手机")["memoryCount"] == 1
assert not answer("推荐图书")["usedMemory"]
assert answer("这次我想试试入耳式耳机")["memoryCount"] == 2
saved(ask("以后我能接受入耳式了"))
assert any("能接受" in x["body"] and x["status"] == "active" for x in u.get(MEM))
clear()
print("PASS personal profile, department, product isolation and changed requirement")
saved(ask("我平时穿L码的短袖，这次预算100元"))
size = u.get(MEM)[0]
assert "预算" not in size["body"]
products = answer("我想买短袖")["products"]
assert products and all(p["spec"].endswith("·L") for p in products)
assert all(p["spec"].endswith("·M") for p in answer("这次买M码短袖")["products"])
saved(ask("以后我改穿M码的短袖"))
assert len(u.get(MEM)) == 1 and "M码" in u.get(MEM)[0]["body"]
assert "未找到" in answer("记住我的密码是示例")["text"]
assert len(u.get(MEM)) == 1
u.post(PREF, action="save", memory=False, model="local-rules")
assert not answer("买短袖")["usedMemory"]
prefs(automatic=True)
assert answer("买短袖")["usedMemory"]
clear()
print(
    "PASS opt-in background extraction, replacement, sensitive/temporary exclusions, disable and resume"
)

r = ask("推荐50元以内的科幻小说")
sid = r["sid"]
for v, q in enumerate(
    [
        "换成40元以内",
        "还有其他选择吗",
        "更适合坐地铁看呢",
        "哪个故事短一点",
        "哪个更便宜",
    ],
    1,
):
    last = ask(q, sid, v)
    assert last["answer"]["budget"] == 4000
snap = saved(last)
assert len(snap["recent"]) == 3 and snap["summary"] and not snap["pending_history"]
follow = ask("再推荐一本", sid, 6)
assert follow["answer"]["hasSummary"] and follow["answer"]["recentTurns"] == 3
assert any(x.get("summary_chars", 0) > 0 for x in steps(follow))
assert snap["recent"][-1]["rid"] == last["id"] and "回答" not in snap["recent"][-1]


def history(now, then):
    return (
        java.post(f"runs/{now['id']}/history", json=[then["id"]])
        .raise_for_status()
        .json()
    )


assert history(follow, last)[last["id"]] == last["answer"]["text"]
assert not history(follow, r1)
ask("有更便宜的吗", sid, 7)
second = saved(ask("我想换一本", sid, 8))
assert "换成40元以内" in second["summary"] and "哪个更便宜" in second["summary"]
recap = answer("回顾本次对话", sid, 9)
assert "推荐50元以内的科幻小说" in recap["text"] and "我想换一本" in recap["text"]
u.post("/sessions/" + sid + "/answer", rid=r["id"], version=10)
branch = ask("再推荐一本", sid, 11)
assert branch["answer"]["budget"] == 5000 and branch["answer"]["recentTurns"] == 1
change = answer("换成推荐手机", sid, 12)
assert not change.get("budget") and not change.get("recentTurns")
print(
    "PASS 3-turn window, incremental summary, selected-answer branch and category reset"
)

tag = "站内试听" + key()[:9]
pid = u.post(
    "/api/community/posts",
    title="只看知识 耳机 " + tag + " 试听心得",
    body=tag + "。地铁试听应该先比较佩戴的稳定性。",
    listingId=1,
    relation="自费",
)["id"]
post = "/api/community/posts/" + str(pid)
u.post(post + "/grant", version=1)
admin = Client("owner")
kb = "/api/ai/knowledge"
try:
    until(
        lambda: any(x["id"] == pid and x["state"] == "pending" for x in admin.get(kb))
    )
    admin.post(kb, action="approve", id=pid, version=2)
    until(lambda: any(x["id"] == pid and x["indexed"] for x in admin.get(kb)))
    first = ask("只看知识 耳机 " + tag)
    assert any(x["postId"] == pid for x in first["answer"]["sources"])
    next_run = ask("推荐耳机", first["sid"], 1)
    assert tag in history(next_run, first)[first["id"]]
finally:
    u.post(post + "/withdraw", version=2)
assert history(next_run, first)[first["id"]] == "引用已撤回，请重新研究"
print("PASS original answers only while their sources are authorized")

r = remember("记住我一直不接受入耳式耳机")
u.post(
    "/sessions/" + r["sid"] + "/messages",
    text="",
    request_id=key(),
    version=1,
    kind="regenerate",
    target=r["id"],
    expect=409,
)
with connect() as c:
    snap = c.execute("SELECT * FROM memory_turn WHERE rid=%s", (r["id"],)).fetchone()
u.call("PUT", "/api/me/consent", {"accepted": False})
until(lambda: not u.get(MEM))
with connect() as c:
    consolidation.commit(c, (snap, [("不接受入耳", "耳机", "", "hard", "不接受入耳")]))
assert not u.get(MEM)
u.post(MEM, action="save", body="喜欢科幻小说", expect=403)
other.call("PUT", "/api/me/consent", {"accepted": False})
print("PASS revoke and delayed consolidation")
