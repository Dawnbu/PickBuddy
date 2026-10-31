"""Exercise both agent loops over seeded PostgreSQL without external calls."""

import pytest
from sqlalchemy import text
from test_accounts import browser, consent, create, finish, make, message
from test_personal import record
from test_runtime import action, login, submit, temporary_database

from buddy import api, auth, public, seed_catalog, shopping, store
from buddy.runtime import Runtime

CASES = {
    "耳机": ("羽芽 1", 800, "室内通话 街边通话"),
    "手机": ("青禾 1", 3000, "白天抓拍 夜景抓拍"),
    "笔记本": ("云笺 13", 6000, "课堂续航 移动剪辑"),
    "平板": ("小舟 8", 2000, "近距离阅读 远距离网课"),
    "相机": ("拾景 C1", 8000, "窗边人像 运动追焦"),
    "扫地机器人": ("圆豆 1", 2500, "低门槛 双层门槛"),
}


async def agent(system, ctx):
    obs = ctx["已执行"]
    if shopping.ROOT in system:
        if not obs:
            return action(
                "DELEGATE", jobs={shopping.PRODUCT: "核价", shopping.REVIEW: "核实体验"}
            )
        eligible = [x for x in ctx["已核价"] if x["筛选"] == "符合"]
        if not eligible:
            return action(text="预算内没有匹配的商品")
        spec = eligible[0]["规格"]
        refs = [
            x["id"]
            for x in ctx["已有证据"]
            if x["spec"] == spec and ("total" in x or "excerpt" in x)
        ]
        return action(
            text="建议比较到手价及使用场景 " + refs[0], refs=refs, recommend=[spec]
        )
    if shopping.PRODUCT in system:
        if not obs:
            return action("CALL_TOOL", tool="search_products")
        if len(obs) == 1 and obs[0]["result"]:
            return action(
                "CALL_TOOL",
                tool="calculate_offers",
                args={"specs": [p["spec"] for p in obs[0]["result"]]},
            )
    elif not obs:
        return action(
            "CALL_TOOL", tool="search_reviews", args={"query": CASES[ctx["品类"]][2]}
        )
    return action(text="查询完成")


@pytest.fixture(scope="module", autouse=True)
def seeded():
    with temporary_database():
        seed_catalog.seed()
        yield


@pytest.mark.parametrize("category", CASES)
@pytest.mark.parametrize("scenario", ["budget", "variants", "reviews", "none"])
async def test_study(category, scenario):
    model, budget, topics = CASES[category]
    question = {
        "budget": f"推荐{category}，预算{budget}元",
        "variants": f"对比{model}的两个版本，我已有会员",
        "reviews": f"看看{model}的{topics}表现",
        "none": f"买{category}，预算10元",
    }[scenario]
    rid = submit(question)
    await Runtime(shopping, agent).run(rid)
    run = store.read(rid)
    view = public.snapshot(run)
    assert view["status"] == "Completed" and not run["gaps"]
    assert view["category"] == category and view["batch"] == "demo01"
    cards = view["cards"]
    if scenario == "none":
        assert not cards and not view["result"]["recommend"] and not view["evidence"]
        return
    assert all(
        c["category"] == category and c["attrs"] and c["product_ref"] for c in cards
    )
    assert all(
        c["total"] == min(o["price"] + o["ship"] for o in c["offers"]) for c in cards
    )
    if scenario == "budget":
        assert len(cards) == 3 and all(c["total"] <= budget * 100 for c in cards)
        assert view["result"]["recommend"] and view["comparison"]
        assert all(
            len(c["offers"]) == 2 and not any(o["member_only"] for o in c["offers"])
            for c in cards
        )
    elif scenario == "variants":
        assert len(cards) == 2 and cards[0]["attrs"] != cards[1]["attrs"]
        assert all(model in c["name"] and len(c["offers"]) == 3 for c in cards)
        assert (
            view["result"]["difference"]
            == abs(cards[0]["total"] - cards[1]["total"])
            > 0
        )
    else:
        cited = [view["evidence"][ref] for ref in view["result"]["refs"]]
        reviews = [e for e in cited if "excerpt" in e]
        assert {e["scene"] for e in reviews} == set(topics.split())
        assert sum(e["repost_count"] for e in reviews) == 1
        assert all(e["spec"] == cards[0]["spec"] for e in reviews)
        key = next(k for k in run["evidence"] if k.startswith("R"))
        assert (
            shopping.execute("get_review_detail", {"ids": [key]}, run)[0]["excerpt"]
            == run["evidence"][key]["excerpt"]
        )


async def test_history_and_admin(monkeypatch):
    auth.sessions.clear()
    monkeypatch.setenv("ADMIN_USERNAME", "tester")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hasher.hash("local-test-password"))
    monkeypatch.setattr(api, "runtime", Runtime(shopping, agent))
    async with browser() as c, browser() as other, browser() as admin:
        await create(c)
        await consent(c)
        await create(other)
        url = await make(c)
        view = await finish(
            c, url, message(content="对比青禾 2 和方糖 7 两款手机 256GB 版")
        )
        assert [x["total"] for x in view["cards"]] == [199500, 269500]
        mid = (await c.get(url + "/messages")).json()["items"][-1]["id"]
        spec = view["cards"][0]["spec"]
        await record(c, "favorite", message_id=mid, category="product", target=spec)
        await record(
            other,
            "favorite",
            message_id=mid,
            category="product",
            target=spec,
            status=404,
        )
        assert (await c.get("/api/personal")).json()["favorites"][0]["item"][
            "category"
        ] == "手机"
        await login(admin)
        base = "/api/admin/catalog/"
        assert (await c.get(base + "products")).status_code == 401
        assert (await admin.get(base + "products?category=手机")).json()["total"] == 20
        assert (await admin.get(base + "products/A")).json()["record"][
            "name"
        ] == "甲款标准版"
        for group, key in [
            ("products", spec),
            ("offers", "O" + spec + "-q1"),
            ("reviews", "R" + spec + "-r1"),
        ]:
            result = (await admin.get(base + group + "/" + key)).json()
            assert result["record"]["batch"] == "demo01"
            assert any(
                x["rid"] == view["run_id"] and x["cited"] for x in result["items"]
            )
        changed = await finish(c, url, message(1, "预算改为2000元"))
        assert (
            changed["category"] == "手机"
            and changed["cards"][1]["reason"] == "超出预算"
        )
        with store.engine.connect() as conn:
            original = conn.execute(
                text("SELECT price_cents FROM demo_offers WHERE id=:id"),
                {"id": spec + "-q1"},
            ).scalar_one()
            conn.execute(
                text("UPDATE demo_offers SET price_cents=1 WHERE id=:id"),
                {"id": spec + "-q1"},
            )
            conn.commit()
            try:
                assert (await c.get("/runs/" + view["run_id"])).json() == view
            finally:
                conn.execute(
                    text("UPDATE demo_offers SET price_cents=:price WHERE id=:id"),
                    {"id": spec + "-q1", "price": original},
                )
                conn.commit()
        switched = await finish(c, url, message(2, "改看扫地机器人，预算2500"))
        assert switched["category"] == "扫地机器人"
        assert all(x["category"] == "扫地机器人" for x in switched["cards"])


async def test_variant_switch_and_model_shape():
    async def lists(system, ctx):
        if shopping.ROOT in system and not ctx["已执行"]:
            return action(
                "DELEGATE",
                needs={"required": ["具体型号", "存储"]},
                jobs={shopping.PRODUCT: "核价"},
            )
        return await agent(system, ctx)

    rid = submit("青禾 2 256GB 版手机，预算2500元")
    await Runtime(shopping, lists).run(rid)
    run = store.read(rid)
    assert run["state"] == "Completed" and not run["gaps"]
    assert shopping.cards(run)[0]["attrs"]["存储_GB"] == 256
    second = submit("改为512GB版", run["sid"], 1, "switch")
    await Runtime(shopping, agent).run(second)
    cards = shopping.cards(store.read(second))
    assert len(cards) == 1 and cards[0]["attrs"]["存储_GB"] == 512
    with pytest.raises(ValueError):
        shopping.execute("calculate_offers", {"specs": ["demo01-audio-01-s1"]}, run)


def test_attribute_filters_and_details():
    run = store.read(submit("家里门槛2厘米，预算2500元，想选自动集尘版扫地机器人"))
    choices = shopping.execute("search_products", {}, run)
    assert choices and all(
        p["attrs"]["越障_mm"] >= 20 and p["attrs"]["基站"] == "自动集尘"
        for p in choices
    )
    assert shopping.explicit("机身高度不超过90毫米") == {}
    assert shopping.explicit("预算2500元，重量不超过200克") == {"budget": 2500}
    assert (
        shopping.execute(
            "get_review_detail", {"ids": ["Rdemo01-vacuum-01-s1-copy"]}, run
        )[0]["id"]
        == "Rdemo01-vacuum-01-s1-r1"
    )
    assert (
        shopping.execute(
            "search_reviews", {"specs": [choices[0]["spec"]], "query": "固件升级"}, run
        )
        == []
    )
